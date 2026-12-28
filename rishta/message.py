"""One family message: spoken or typed, in any language, delivered to everyone in theirs.

    speech  -> Saaras (language detected) ┐
    text    -> text language ID           ┴-> one translation per listening language
            -> meaning check: anything said that the translation lost (health words,
               "don't", numbers, names, kin words) -> one retry sentence by sentence,
               then with the other model; a warning if nothing keeps it all
            -> relationship check per listener (if rishta.relationship is present)
            -> each listener's copy checked again against what was said

Speech for each listener is made later, only when someone plays it (see the server).
No web code here, so the same function serves the live app and offline runs.
"""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from rishta.context import fix_references, keep_dishes, kin_spelling, needs_reference
from rishta.languages import LANGUAGES
from rishta.sarvam import chat_text, wav_duration, SarvamClient, SarvamError
from rishta.turn import MAX_TRANSLATE_CHARS, TurnError, translation_settings

from rishta import meaning
from rishta.second_check import THRESHOLD as SECOND_CHECK_THRESHOLD, same_meaning
from rishta.rules.check import normalize

try:  # the relationship layer is optional: without it, translations pass through unchanged
    from rishta.relationship import Person, relate
except ImportError:  # pragma: no cover - depends on which modules are installed
    Person = None
    relate = None

MAX_TEXT_CHARS = 500
SHORT_CLIP_SECONDS = 29     # longer recordings go through Dictate
MAX_STORY_CHARS = 6000     # about three minutes of speech, or a page from a photo
GENERATIONS = (0, 1, 2)  # grandparent, parent / aunt / uncle, grandchild


@dataclass
class Member:
    id: str
    name: str
    gender: str          # "female" | "male"
    generation: int      # 0 grandparent, 1 parent, 2 grandchild
    lang: str            # the language this person reads and hears in
    address_as: str = "" # what the younger ones call them: "Nani", "Mummy"
    pet_names: tuple[str, ...] = ()
    birthday: str = ""   # "MM-DD", optional; no year is kept

    def __post_init__(self):
        self.name = (self.name or "").strip()[:40]
        if not self.name:
            raise ValueError("Every family member needs a name.")
        if self.gender not in ("female", "male"):
            raise ValueError(f"Unknown gender for {self.name}.")
        if self.generation not in GENERATIONS:
            raise ValueError(f"Unknown generation for {self.name}.")
        if self.lang not in LANGUAGES:
            raise ValueError(f"Unsupported language for {self.name}: {self.lang}")
        self.address_as = (self.address_as or "").strip()[:30]
        self.pet_names = tuple(p.strip()[:30] for p in self.pet_names if p and p.strip())[:3]

    @property
    def is_elder(self) -> bool:
        return self.generation == 0

    def public(self) -> dict:
        d = asdict(self)
        d["pet_names"] = list(self.pet_names)
        d["lang_name"] = LANGUAGES[self.lang]
        d["is_elder"] = self.is_elder
        return d

    def person(self):
        return Person(self.name, self.gender, self.generation, self.address_as, self.pet_names)


@dataclass
class Delivery:
    lang: str
    text: str
    translated: bool              # False when the listener shares the sender's language
    notes: list = field(default_factory=list)
    changed: bool = False         # the relationship rewrite was used
    kept_original: bool = False   # a rewrite was rejected by the safety check
    lost: list = field(default_factory=list)  # what this copy may have lost ("medicine", "Nani")
    model: str = ""               # which model translated it
    same_meaning: float | None = None  # Sarvam Prism's probability that the meaning came through
    checked: list = field(default_factory=list)  # what was checked and came through ("numbers", "names")


@dataclass
class Processed:
    source_lang: str
    source_text: str
    deliveries: dict[str, Delivery]
    stages_ms: dict = field(default_factory=dict)
    total_ms: float = 0.0
    inr: float = 0.0
    mock: bool = False
    heard_by: str = ""            # "Saaras", "Dictate", "Document AI" or "" for typed text


def keyterms_for(members: list[Member]) -> list[str]:
    """Names the speech recogniser should expect: names, how people are addressed, pet names."""
    terms: list[str] = []
    for m in members:
        for t in (m.name, m.address_as, *m.pet_names):
            if t and t not in terms:
                terms.append(t)
    return terms[:50]


def _dedupe(notes: list[dict], limit: int = 4) -> list[dict]:
    """One note per thing said, warnings first, and a warning is never cut off."""
    seen, out = set(), []
    order = {"flag": 0, "fixed": 1, "kept": 2}
    for n in sorted(notes, key=lambda n: order.get(n["kind"], 3)):
        key = re.sub(r"\s+", " ", n["text"]).strip().casefold()
        if key not in seen:
            seen.add(key)
            out.append(n)
    flags = [n for n in out if n["kind"] == "flag"]
    return flags + [n for n in out if n["kind"] != "flag"][:max(0, limit - len(flags))]


LLM_TRANSLATOR = "sarvam-105b-conversations"


SECOND_MODEL = {"model": "sarvam-translate:v1", "mode": "formal"}


def primary_settings(target: str, source: str) -> dict:
    """Sarvam 105B translates first, in every direction. On the same 2,000 family copies
    it kept the full meaning far more often than Mayura or Sarvam Translate, graded by
    two different judges (27 Dec), and it was faster and cheaper per message."""
    return {"model": LLM_TRANSLATOR}


def other_model(settings: dict, target: str) -> dict | None:
    """The second translation model to try when the first one lost something.
    Into English that is Sarvam 105B: Mayura into English sometimes answers in Hindi
    written in English letters, and 105B kept "empty stomach", "Kavita Mausi" and
    "laddoo" where Sarvam Translate lost them (checked 27 Dec)."""
    if settings["model"] == LLM_TRANSLATOR:
        return SECOND_MODEL
    if settings["model"].startswith("mayura"):
        return {"model": "sarvam-translate:v1", "mode": "formal"}
    if target == "en-IN":
        return {"model": LLM_TRANSLATOR}
    return {"model": "mayura:v1", "mode": "classic-colloquial"}


def spelling_hint(text: str, target_lang: str) -> str:
    """Family words said in English letters ("Ammamma"), with their spelling in the
    listener's script (అమ్మమ్మ), so the model neither misspells nor swaps them. Only words
    that are in the message, so there is nothing for it to add."""
    if target_lang == "en-IN":
        return ""
    from rishta.context import _kin_forms
    forms = _kin_forms(target_lang)
    pairs = dict.fromkeys(f"{w} as {forms[w.lower()]}" for w in re.findall(r"[A-Za-z]+", text)
                          if w.lower() in forms)
    return ("Write " + ", ".join(pairs) + ". ") if pairs else ""


def llm_translate(client, text: str, source_lang: str, target_lang: str, speaker,
                  members=None, to_elder: bool = False) -> tuple[str, float, bool]:
    """One message into another language with Sarvam 105B, keeping what families say.
    The first translation in every direction; Sarvam Translate and Mayura are the retries."""
    role = {0: "a grandparent", 1: "a parent", 2: "a grandchild"}.get(speaker.generation, "a family member")
    name = lambda code: LANGUAGES.get(code, code).split('(')[-1].rstrip(')')
    into = "English" if target_lang == "en-IN" else f"everyday spoken {name(target_lang)}, in {name(target_lang)} script"
    system = (
        f"Translate this family-chat message from {name(source_lang)} into natural, "
        f"faithful {into}. It was written by {speaker.name}, {role}. "
        "Spoken messages may lack punctuation. Where the message has punctuation, keep it: "
        "commas, question marks and full stops in the same places. Translate only what is there: never add a name, "
        "a greeting, a sentence or a sign-off. " + spelling_hint(text, target_lang)
        + ("It is said to an elder of the family: use the respectful 'you' and its respectful verb "
           "forms throughout (आप with दीजिए, not दो), warm and everyday, never stiff. " if to_elder else "") +
        "Keep every name, every number, "
        "every 'don't' or 'not', and every medicine or health word. Keep words for relatives as the "
        "family says them (Nani, Dadi, Mausi, Bua, Chacha, Mama) and foods by their own names "
        "(laddoo, paratha, kheer). Do not add or explain anything. Reply with the translation only."
    )
    r = client.chat([{"role": "system", "content": system}, {"role": "user", "content": text}],
                    model=LLM_TRANSLATOR, max_tokens=300, temperature=0.1)
    if r.mock:
        return "", r.inr, True
    return strip_chatter(chat_text(r).strip().strip('"')), r.inr, False


def too_long(source_text: str, out: str) -> bool:
    """The copy says much more than the speaker did: a model that added sentences of its own.
    Scripts differ in length, so only a big gap counts (letters only, no spaces or marks)."""
    n = lambda t: sum(c.isalnum() for c in t)
    return n(source_text) >= 12 and n(out) > 2.4 * n(source_text) + 10


def wrong_script(text: str, target: str) -> bool:
    """The copy is not in the listener's script: an English copy that came back in Odia,
    or a Tamil copy in English letters."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    latin = sum(c.isascii() for c in letters) / len(letters)
    if target == "en-IN":
        return latin < 0.5
    return latin > 0.6


def repeats(source_text: str, out: str) -> bool:
    """The translation says the same sentence twice though the speaker did not
    ("कैसे है बेटा? ठीक है?" came out as "How are you son? How are you?")."""
    def norm(xs):
        return [re.sub(r"[^\w]+", " ", x).strip().casefold() for x in xs]
    said, got = norm(meaning.sentences(source_text)), norm(meaning.sentences(out))
    if len(said) != len(set(said)):
        return False
    words = [set(g.split()) for g in got if g]
    # a later sentence that only repeats words of an earlier one ("How are you?")
    return any(len(b) >= 2 and b <= a for i, a in enumerate(words) for b in words[i + 1:])


def _lost_note(check: meaning.Check) -> dict:
    return {"kind": "flag", "text": f"May have lost: {', '.join(check.labels())}. Check the original"}


GREETINGS = {"hi", "hello", "hey", "dear", "namaste", "नमस्ते", "vanakkam", "வணக்கம்", "namaskaram", "നമസ്കാരം"}


def addressee_of(text: str, sender: Member, members: list[Member]) -> Member | None:
    """The family member a message calls by name at its start ("Nani, did you eat?",
    "नानी, ...", "Hi Annu!"), or None. Respect follows the person spoken to, so every
    copy of a message to Nani stays respectful, whoever reads it."""
    head = re.split(r"[,!?।.:;\n]", (text or "").strip(), maxsplit=1)[0]
    words = [w for w in head.split() if w.lower().strip("'\"") not in GREETINGS]
    if len(words) > 3:  # "Nani did you eat": a name with no comma comes first
        words = words[:1]
    head = " ".join(words)
    if not head:
        return None
    hits = [m for m in members if m.id != sender.id
            and any(w and meaning.spelled_in(w, head) for w in (m.address_as, m.name, *m.pet_names))]
    return hits[0] if len(hits) == 1 else None


def process_message(
    client: SarvamClient,
    sender: Member,
    members: list[Member],
    audio: bytes | None = None,
    text: str | None = None,
    from_photo: bool = False,
    context: list[tuple[str, str]] | None = None,
) -> Processed:
    """context: the last few messages as (speaker name, text), used only to tell
    "him" from "her" when the message itself does not say."""
    if (audio is None) == (text is None):
        raise TurnError("Send either a voice message or text.")
    t0 = time.perf_counter()
    stages: dict[str, float] = {}
    inr = 0.0
    mock = False

    if audio is not None and (wav_duration(audio) or 0) > SHORT_CLIP_SECONDS:
        # A long story: Dictate takes recordings far past the 30 s speech-to-text limit.
        r = client.dictate_long(audio)
        source_text = (r.data.get("text") or r.data.get("transcript") or "").strip()
        detected = r.data.get("language_code")
        stages["dictate"] = r.latency_ms
        if not source_text:
            raise TurnError("Couldn't hear any words. Please try again, a little closer to the phone.")
    elif audio is not None:
        r = client.stt(audio, filename="message.wav", mode="transcribe",
                       language_code="unknown", keyterms=keyterms_for(members))
        source_text = (r.data.get("transcript") or "").strip()
        detected = r.data.get("language_code")
        stages["speech_to_text"] = r.latency_ms
        if not source_text:
            raise TurnError("Couldn't hear any words. Please try again, a little closer to the phone.")
    else:
        source_text = (text or "").strip()
        if not source_text:
            raise TurnError("The message is empty.")
        if len(source_text) > MAX_TEXT_CHARS and not from_photo:
            raise TurnError(f"Please keep a message under {MAX_TEXT_CHARS} characters.")
        r = client.text_lid(source_text)
        detected = r.data.get("language_code")
        stages["detect_language"] = r.latency_ms
    inr += r.inr
    mock |= r.mock
    if len(source_text) > MAX_STORY_CHARS:
        raise TurnError("That was too long to translate in one go. Please send it in shorter parts.")
    long_text = len(source_text) > MAX_TRANSLATE_CHARS   # translated sentence by sentence

    # Detection can miss on very short messages; the sender's own language is the fallback.
    source_lang = detected if detected in LANGUAGES else sender.lang

    listeners = [m for m in members if m.id != sender.id]
    targets = sorted({m.lang for m in listeners if m.lang != source_lang})
    addressee = addressee_of(source_text, sender, members)
    to_elder_said = addressee is not None and addressee.generation < sender.generation

    # Names that must come through if said; address words are checked as kin words.
    names = list(dict.fromkeys(w for m in members for w in (m.name, *m.pet_names) if w))
    keep = meaning.must_keep(source_text, source_lang, names)

    def check(text: str, target: str, ok_words) -> meaning.Check:
        return meaning.compare(source_text, text, source_lang, target, names, ok_words)

    def attempt(target: str, settings: dict, split: bool):
        gender = sender.gender.title() if settings["model"].startswith("mayura") else None
        parts = meaning.sentences(source_text) if split else [source_text]
        pieces, cost, was_mock = [], 0.0, False
        for part in parts:
            if settings["model"] == LLM_TRANSLATOR:
                # said to someone by name: their place in the family decides; else the readers do
                to_elder = to_elder_said if addressee else any(
                    m.lang == target and m.generation < sender.generation for m in listeners)
                text, c, m = llm_translate(client, part, source_lang, target, sender, members, to_elder)
                cost += c
                was_mock |= m
                pieces.append(text)
                continue
            r = client.translate(keep_dishes(part, source_lang, target), source_lang, target,
                                 speaker_gender=gender, **settings)
            cost += r.inr
            was_mock |= r.mock
            pieces.append(strip_chatter(r.data.get("translated_text") or ""))
        return " ".join(x for x in pieces if x), cost, was_mock

    def translate(target: str):
        """Translate, then compare with what was said. If anything said went
        missing (a health word, a "don't", a number, a name, a kin word), try
        again: sentence by sentence, then with the other model. A retry is used
        as soon as one keeps everything; if none does, the version that loses
        least is kept (the first one on a tie) and each listener is warned below."""
        # Mock mode has no canned 105B translations, so it keeps the older routing.
        settings = (translation_settings(target, source_lang) if getattr(client.s, "mock", False)
                    else primary_settings(target, source_lang))
        ok_words = [p for m in listeners if m.lang == target for p in m.pet_names]
        out, cost, was_mock = attempt(target, settings, split=long_text)
        if not out:
            return target, out, [], cost, was_mock, settings["model"], None
        first = best = check(out, target, ok_words)
        mock_mode = getattr(client.s, "mock", False)   # mock copies are placeholder English
        score = lambda c, t: (len(c.losses) + repeats(source_text, t)
                              + (0 if mock_mode else 3 * wrong_script(t, target) + 3 * too_long(source_text, t)))
        best_score = score(first, out)
        retries = []
        if len(meaning.sentences(source_text)) > 1:
            retries.append(("sentence by sentence", settings, True))
        alt = other_model(settings, target)
        if alt:
            retries.append(("with a second model", alt, long_text))
        if (alt or {}).get("model") != LLM_TRANSLATOR and settings["model"] != LLM_TRANSLATOR:
            retries.append(("with Sarvam 105B", {"model": LLM_TRANSLATOR}, False))
        elif settings["model"] == LLM_TRANSLATOR and source_lang == "en-IN":
            retries.append(("with Mayura", {"model": "mayura:v1", "mode": "classic-colloquial"}, long_text))
        notes: list[dict] = []
        used, model = "", settings["model"]
        for how, s, split in retries if best_score else ():
            text, c, m = attempt(target, s, split)
            cost += c
            was_mock |= m
            if not text:
                continue
            again = check(text, target, ok_words)
            if score(again, text) < best_score:
                out, best, used, model = text, again, how, s["model"]
                best_score = score(again, text)
            if not best_score:
                break
        if used and best is not first and first.labels() != best.labels():
            kept = ", ".join(l for l in first.labels() if l not in best.labels()) or "more of what was said"
            notes.append({"kind": "fixed", "text": f"Translated again {used} to keep {kept}"})
        if needs_reference(source_text, source_lang, target, context):
            out, c, changed = fix_references(client, source_text, source_lang, out, context, names)
            cost += c
            if changed:
                notes.append({"kind": "fixed", "text": "Used the last few messages to tell 'him' from 'her'"})
        # A second opinion on the translation itself, before family words and pet names
        # are adjusted (those changes are checked by rules, and would only confuse it).
        p, c = same_meaning(client, source_text, source_lang, out, target)
        cost += c
        return target, out, notes, cost, was_mock, model, p

    t_tr = time.perf_counter()
    translations: dict[str, str] = {}
    meaning_notes: dict[str, list[dict]] = {}
    models: dict[str, str] = {}
    prism: dict[str, float | None] = {}
    if targets:
        with ThreadPoolExecutor(max_workers=min(4, len(targets))) as pool:
            for target, out, notes, cost, was_mock, model, p in pool.map(translate, targets):
                if not out:
                    raise TurnError("A translation came back empty. Please try again.")
                translations[target] = out
                meaning_notes[target] = notes
                models[target], prism[target] = model, p
                inr += cost
                mock |= was_mock
        stages["translate"] = (time.perf_counter() - t_tr) * 1000

    t_rel = time.perf_counter()
    family = [m.person() for m in members] if relate else []
    deliveries: dict[str, Delivery] = {
        sender.id: Delivery(lang=source_lang, text=source_text, translated=False)
    }
    for m in listeners:
        if m.lang == source_lang:
            deliveries[m.id] = Delivery(lang=m.lang, text=source_text, translated=False)
            continue
        out = translations[m.lang]
        notes = list(meaning_notes.get(m.lang, []))
        to = addressee or m   # the person the words are said to, which may not be the reader
        if relate is None:
            text, changed, kept = out, False, False
        else:
            rel = relate(client, source_text=source_text, source_lang=source_lang,
                         translated=out, target_lang=m.lang, speaker=sender.person(),
                         listener=to.person(), family=family)
            inr += rel.inr
            text, changed, kept = rel.text, rel.changed, rel.kept_original
            # "'Nani' was dropped" is decided by the meaning check below, which
            # also knows a name kept in the listener's own script (நானி)
            notes += [n for n in rel.notes if not n["text"].endswith("was dropped")]
        if sender.generation < to.generation:  # calling a child: the kin word must fit them
            text, fixes = meaning.fix_vocative_gender(text, m.lang, to.gender)
            if sender.generation == 0 and m.lang == "en-IN":
                text, more = meaning.fix_elder_endearment(text)
                fixes = fixes + more
            if fixes:
                changed = True
                notes = fixes + notes
        text, fixes = meaning.fix_miss_you(text, m.lang)
        if fixes:
            changed = True
            notes = fixes + notes
        if m.lang != "en-IN":                 # names an elder can read: Nani -> नानी
            text, c = native_names(client, text, m.lang)
            inr += c
        # The copy this listener gets, compared once more with what was said.
        final = check(text, m.lang, m.pet_names)
        family_words = {w for x in members for w in (x.address_as, *x.pet_names) if w}
        for word in [w for w in final.labels() if w in family_words][:2]:
            text, c, fixed = restore_family_word(client, text, m.lang, word,
                                                 lambda t, ml=m: check(t, ml.lang, ml.pet_names))
            inr += c
            if fixed:
                changed = True
                notes.append({"kind": "fixed", "text": f"Kept '{word}' as the family says it"})
                final = check(text, m.lang, m.pet_names)
        if not final.ok:
            lost = {normalize(x) for x in final.labels()}
            notes = [n for n in notes if not (n["kind"] == "kept" and
                                              normalize(n["text"].removeprefix("Kept ").strip("'")) in lost)]
            notes.append(_lost_note(final))
        else:
            p = prism.get(m.lang)
            if p is not None and p < SECOND_CHECK_THRESHOLD and not mock:
                notes.append({"kind": "flag", "text": "A second check wasn't sure the meaning came through. Check the original"})
        deliveries[m.id] = Delivery(lang=m.lang, text=text, translated=True, notes=_dedupe(notes),
                                    changed=changed or text != out, kept_original=kept,
                                    lost=final.labels(), model=models.get(m.lang, ""),
                                    same_meaning=prism.get(m.lang),
                                    checked=[] if not final.ok else keep)
    if relate is not None and listeners:
        stages["relationship"] = (time.perf_counter() - t_rel) * 1000

    heard_by = "Dictate" if "dictate" in stages else "Saaras" if "speech_to_text" in stages else ""
    return Processed(
        heard_by=heard_by,
        source_lang=source_lang,
        source_text=source_text,
        deliveries=deliveries,
        stages_ms={k: round(v, 1) for k, v in stages.items()},
        total_ms=round((time.perf_counter() - t0) * 1000, 1),
        inr=round(inr, 4),
        mock=mock,
    )


def photo_text(markdown: str) -> str:
    """Plain lines from Document AI's Markdown: no tags, table markup or heading marks."""
    t = re.sub(r"<[^>]+>", " ", markdown or "")
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)          # image links
    t = re.sub(r"^[#>*\-\s|]+", "", t, flags=re.M)        # heading, quote, bullet, table marks
    t = re.sub(r"[*_`|]+", "", t)
    lines = [ln.strip() for ln in t.splitlines()]
    return "\n".join(ln for ln in lines if ln)[:MAX_STORY_CHARS]


_PREAMBLE = re.compile(r"^\s*(here('|\u2019)?s|here is|below is|sure|certainly|the translation|translation)\b[^\n]*:\s*$",
                       re.I)
_NOTE = re.compile(r"^\s*\(?\s*(note|translator('|\u2019)s note)\s*:.*$", re.I)


def strip_chatter(text: str) -> str:
    """A translation model sometimes wraps its answer: "Here's the translation ...:" and quotes,
    or a trailing "Note: ...". Keep only the translation."""
    lines = (text or "").strip().splitlines()
    while lines and (_PREAMBLE.match(lines[0]) or not lines[0].strip()):
        lines.pop(0)
    while lines and (_NOTE.match(lines[-1]) or not lines[-1].strip()):
        lines.pop()
    out = "\n".join(lines).strip()
    if len(out) > 1 and out[0] in "\"\u201c" and out[-1] in "\"\u201d" and out.count('"') <= 2:
        out = out[1:-1].strip()
    return out


_NAME = re.compile(r"(?<![A-Za-z])[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*(?![A-Za-z])")


_SCRIPTS = {"hi-IN": (0x0900, 0x097F), "bn-IN": (0x0980, 0x09FF), "pa-IN": (0x0A00, 0x0A7F),
            "gu-IN": (0x0A80, 0x0AFF), "od-IN": (0x0B00, 0x0B7F), "ta-IN": (0x0B80, 0x0BFF),
            "te-IN": (0x0C00, 0x0C7F), "kn-IN": (0x0C80, 0x0CFF), "ml-IN": (0x0D00, 0x0D7F)}


def script_lang(word: str) -> str:
    """The language whose script a word is written in (Devanagari counts as Hindi)."""
    for ch in word:
        for lang, (lo, hi) in _SCRIPTS.items():
            if lo <= ord(ch) <= hi:
                return lang
    return ""


def restore_family_word(client: SarvamClient, text: str, lang: str, word: str,
                        check) -> tuple[str, float, bool]:
    """A translation that turned the family's word for someone into another relation
    ("Ammamma", grandmother, became அம்மா, mother): put the family's own word back, in
    the listener's script, and change nothing else. Kept only if the check then passes
    for that word and nothing new went missing. Returns (text, ₹, repaired)."""
    if getattr(client.s, "mock", False):
        return text, 0.0, False
    native, rest, inr = word, word, 0.0
    if lang == "en-IN" and not word.isascii():
        # an English copy gets the word in English letters: गुड़िया -> Gudiya
        src = script_lang(word)
        if not src:
            return text, inr, False
        try:
            r = client.transliterate(word, src, "en-IN")
            inr += r.inr
            native = (r.data.get("transliterated_text") or "").strip().title()
        except SarvamError:
            return text, inr, False
        if not native or not native.isascii():
            return text, inr, False
    elif lang != "en-IN":
        native, rest = kin_spelling(word, lang)
        if rest:
            try:
                r = client.transliterate(word, "en-IN", lang)
                inr += r.inr
                spelt = (r.data.get("transliterated_text") or "").strip()
                if spelt and not re.search(r"[A-Za-z]", spelt):
                    native = spelt
            except SarvamError:
                pass
    before = check(text)
    lang_name = LANGUAGES.get(lang, lang).split("(")[-1].rstrip(")")
    system = (f"You correct one word in a {lang_name} family message. The family calls a person "
              f"\"{word}\" (in {lang_name}: \"{native}\"). The translation used a different relation "
              f"or a misspelling for that person. Put \"{native}\" back wherever that person is addressed "
              f"or mentioned, with the right grammatical ending. Change nothing else. "
              f"Reply with the corrected message only.")
    try:
        r = client.chat([{"role": "system", "content": system}, {"role": "user", "content": text}],
                        model="sarvam-105b-conversations", max_tokens=300, temperature=0.0)
    except SarvamError:
        return text, inr, False
    inr += r.inr
    fixed = strip_chatter(chat_text(r)).strip().strip('"“”').strip()
    after = check(fixed) if fixed else None
    if (not fixed or after is None or word in after.labels()
            or not set(after.labels()) <= set(before.labels())
            or not 0.6 <= len(fixed) / max(1, len(text)) <= 1.6):
        return text, inr, False
    return fixed, inr, True


def native_names(client: SarvamClient, text: str, lang: str) -> tuple[str, float]:
    """In an Indian-language message, names and family words the translator left in
    English letters ("Nani", "Dadaji", "Kavita Mausi") are written in the listener's own
    script, so an elder who reads only that script can read them. Ordinary English words
    in small letters ("job", "office") stay, as families mix them when they talk."""
    if not re.search(r"[^\x00-\x7f]", text):
        return text, 0.0
    inr = 0.0
    for phrase in dict.fromkeys(_NAME.findall(text)):
        # Kin words take their dictionary spelling (Mausi -> मौसी); only names are transliterated.
        native, rest = kin_spelling(phrase, lang)
        if rest:
            try:
                r = client.transliterate(rest, "en-IN", lang)
            except Exception:
                r = None
            spelt = (r.data.get("transliterated_text") or "").strip() if r else ""
            if r:
                inr += r.inr
            if not spelt or r.mock or re.search(r"[A-Za-z]", spelt):
                if native == phrase:
                    continue
            else:
                native = native.replace(rest, spelt) if rest in native else native
        text = re.sub(rf"(?<![A-Za-z]){re.escape(phrase)}(?![A-Za-z])", native, text)
    return text, inr
