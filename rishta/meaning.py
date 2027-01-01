"""Meaning safety: compare each translation with what was actually said.

The relationship layer checks that its own rewrite keeps the meaning. This
module checks the translation itself against the sender's words, before anyone
hears it. Whatever was said must have a counterpart in the translation:

- health words (medicine, doctor, pain, hospital, fever),
- a "don't" / "not", and what it belongs to ("don't forget it" is not "don't take it"),
- numbers,
- family names and pet names (in any script: Annu, अन्नू, அன்னு),
- kin words (नानी may become "Nani", "Grandma", நானி or பாட்டி, but must not vanish).

A kin word used to call a child must also match that child's gender
(Tamil மகளே, "daughter", said to a grandson becomes மகனே).

The word lists live in rishta/rules/*.json ("health", "vocative_gender",
"kinship", "negation", "number_words", "actions"). Entries outside Hindi, Tamil and
English have not yet been checked by a native speaker.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

from rishta.rules.check import (
    _accept,
    _kin_hits,
    _load,
    _negations,
    _numbers,
    lang_code,
    load_rules,
    negation_at,
    normalize,
    tokenize,
)

# Warm English words that stand in for a child's pet name (बेटा -> "dear").
WARM_ENGLISH = ("dear", "sweetheart", "darling", "honey", "sweetie", "child", "kid")

_SENTENCE_END = re.compile(r"(?<=[.?!।॥])\s+")


@dataclass(frozen=True)
class Loss:
    kind: str      # "health" | "negation" | "advice" | "number" | "name" | "kin" | "food"
    what: str      # "medicine", "don't", "5", "Annu", "Nani"

    def label(self) -> str:
        return {"negation": "a 'don't' or 'not'",
                "advice": "the right 'do' or 'don't'"}.get(self.kind, self.what)


@dataclass
class Check:
    losses: list[Loss] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.losses

    def labels(self) -> list[str]:
        return list(dict.fromkeys(l.label() for l in self.losses))


# ---- word lists from the rule files ------------------------------------------


@lru_cache(maxsize=None)
def _health(code: str) -> tuple[tuple[str, str, bool], ...]:
    """(concept, normalised form, whole word only) for one language."""
    out = []
    for e in load_rules(code).get("health", ()):
        for f in e["forms"]:
            out.append((e["concept"], normalize(f), code == "en" or f.isascii()))
    return tuple(out)


@lru_cache(maxsize=None)
def vocative_pairs(code: str) -> tuple[dict, ...]:
    return tuple(load_rules(code).get("vocative_gender", ()))


@lru_cache(maxsize=None)
def _child_words(code: str) -> frozenset:
    """Words used to call a child in this language (மகனே, son, dear)."""
    words = {normalize(w) for e in vocative_pairs(code) for w in (e["female"], e["male"])}
    if code == "en":
        words |= {normalize(w) for w in WARM_ENGLISH}
    return frozenset(words)


def health_concepts(text: str, lang: str) -> set[str]:
    """Health concepts named in `text`. Indian-language forms match as word
    prefixes, so inflected forms count (மருந்தை, दवाइयाँ); English forms, also
    when mixed into Indian-language text, match whole words."""
    code = lang_code(lang)
    toks = [t.norm for t in tokenize(unicodedata.normalize("NFC", text))]
    forms = _health(code) + (_health("en") if code != "en" else ())
    found = set()
    for concept, form, whole in forms:
        if (form in toks) if whole else any(t.startswith(form) for t in toks):
            found.add(concept)
    return found


# ---- what a "don't" belongs to -------------------------------------------------

_CLAUSE_END = re.compile(r"[,.;:!?।॥\n\u2013\u2014]")
# Words that can stand between an English "don't" and its verb: "don't you ever forget".
_BEFORE_VERB = frozenset("""i you we he she they it to ever even please just also always be been so
    really want need have has had going get yet""".split())


@dataclass(frozen=True)
class Advice:
    """What a text says to do ("take it", "don't forget it") and to avoid ("don't take it",
    "stop it"). Counted, because one message can say both."""
    do: int = 0
    avoid: int = 0
    donts: int = 0             # every "don't", whatever verb it belongs to
    kept: int = 0              # the ones that mean "do it": don't forget, don't skip
    remember: bool = False


@lru_cache(maxsize=None)
def _actions(code: str) -> dict[str, dict]:
    """word -> its entry in the "actions" list ({} for a language without one)."""
    return {normalize(f): e for e in load_rules(code).get("actions", ()) for f in e["forms"]}


def _negated_verb(text: str, toks, i: int, verbs: dict[int, dict], english: bool) -> int | None:
    """Which verb the "don't" at toks[i] belongs to, or None if it is not one we know."""
    def joined(a: int, b: int) -> bool:   # both exist, in the same clause
        return 0 <= a and b < len(toks) and not _CLAUSE_END.search(text[toks[a].end:toks[b].start])

    if english:       # the verb follows: "don't ever forget"; "don't worry and eat" is not about eating
        letting = False
        for j in range(i + 1, min(i + 6, len(toks))):
            if not joined(i, j):
                return None
            if j in verbs:
                return j
            letting = letting or toks[j].norm in ("let", "lets")   # "don't let Papa eat"
            if not letting and toks[j].norm not in _BEFORE_VERB:
                return None
        return None
    if joined(i, i + 1) and toks[i + 1].norm == "तो":              # नहीं तो: "or else"
        return None
    for j in (i + 1, i - 1, i - 2, i + 2):    # मत भूलना, भूलना मत, भूल तो नहीं
        if j in verbs and joined(min(i, j), max(i, j)):
            if j == i - 2 and toks[i - 1].norm not in ("तो", "भी", "ही"):
                continue
            return j
    return None


def advice(text: str, lang: str) -> Advice | None:
    """What a message says to do and to avoid, or None for a language without an "actions" list."""
    code = lang_code(lang)
    if not _actions(code):
        return None
    text = unicodedata.normalize("NFC", text)
    toks = tokenize(text)
    words = _actions(code) | (_actions("en") if code != "en" else {})
    health = health_concepts(text, lang)
    donts = [i for i in negation_at(toks, [_load(code)] + ([_load("en")] if code != "en" else []))
             if toks[i].norm not in ("no", "nothing", "nobody", "none", "न")]
    donts += [i for i, t in enumerate(toks[:-1]) if t.norm == "no" and toks[i + 1].norm.endswith("ing")]

    def same_clause(a: int, b: int) -> bool:
        return not _CLAUSE_END.search(text[toks[a].end:toks[b].start])

    verbs, about = {}, {}      # about: "forget" -> the "take" in "forget to take"
    for i, t in enumerate(toks):
        entry = words.get(t.norm)
        after = toks[i + 1].norm if i + 1 < len(toks) else ""
        if (entry and entry.get("only_with", "") in health | {""}
                and not any(after.startswith(normalize(w)) for w in entry.get("except_before", ()))):
            verbs[i] = entry
    for i, t in enumerate(toks):
        entry = words.get(t.norm)
        if entry and entry["action"] == "neglect":
            step = 1 if t.text.isascii() else -1          # "stop eating", "खाना मत छोड़ना"
            j = i + step
            while 0 <= j < len(toks) and (j in donts or toks[j].norm == "to"):
                j += step
            if verbs.get(j, {}).get("action") == "do" and same_clause(min(i, j), max(i, j)):
                verbs[i], about[i] = entry, j
    negated = {_negated_verb(text, toks, i, verbs, toks[i].text.isascii()) for i in donts}

    mentions: list[tuple[str, bool]] = []
    last = None       # the verb before this one
    for i in sorted(set(verbs) - set(about.values())):
        kind, no = verbs[i]["action"], i in negated
        if verbs[i].get("only_negated") and not no:
            continue
        # "खाना मत खाओ", "खा लेना": one thing to do, said with two words
        if (last is not None and verbs[last]["action"] == kind and same_clause(last, i)
                and all(k in donts for k in range(last + 1, i))):
            no = mentions.pop()[1] or no
        mentions.append((kind, no))
        last = i
    do = mentions.count(("do", False)) + mentions.count(("neglect", True))
    avoid = mentions.count(("do", True)) + mentions.count(("neglect", False))
    kept, remember = mentions.count(("neglect", True)), any(kind == "remember" for kind, _ in mentions)
    return Advice(do, avoid, len(donts), kept, remember)


def advice_turned(source: str, translated: str, source_lang: str, target_lang: str) -> bool:
    """True if something to do became something to avoid, or the other way round.

    Careful on purpose: it speaks up only when one side went up and the other went down, so
    "don't forget it" may become "take it", and a part that was left out is not its business."""
    s, t = advice(source, source_lang), advice(translated, target_lang)
    if s is None or t is None:
        return False
    if (t.avoid > s.avoid and t.do < s.do) or (t.avoid < s.avoid and t.do > s.do):
        return True
    # "Don't forget to call" -> "don't call": a verb that is not in the lists
    def only_reminds(a: Advice) -> bool:
        return a.donts > 0 and a.kept == a.donts

    def only_forbids(a: Advice) -> bool:
        return a.donts > 0 and not a.kept and not a.remember
    return (only_reminds(s) and only_forbids(t)) or (only_forbids(s) and only_reminds(t))


# ---- names and kin words written in another script ---------------------------

_VOWELS = {"A": "a", "AA": "aa", "I": "i", "II": "ii", "U": "u", "UU": "uu", "E": "e", "EE": "ee",
           "AI": "ai", "O": "o", "OO": "oo", "AU": "au", "VOCALIC R": "ri"}


def romanize(word: str) -> str:
    """A rough Latin spelling of an Indic word, from Unicode character names
    (நானி -> 'naani', अन्नू -> 'annuu'). Good enough to compare names loosely."""
    out: list[str] = []
    inherent = False  # the last consonant still carries its built-in 'a'
    for ch in unicodedata.normalize("NFC", word):
        if ch.isascii():
            out.append(ch.lower())
            inherent = False
            continue
        try:
            name = unicodedata.name(ch)
        except ValueError:
            continue
        if " VOWEL SIGN " in name:
            if inherent:
                out.pop()
            out.append(_VOWELS.get(name.split(" VOWEL SIGN ")[1].replace("SHORT ", ""), ""))
            inherent = False
        elif "VIRAMA" in name or "PULLI" in name:
            if inherent:
                out.pop()
            inherent = False
        elif any(s in name for s in ("ANUSVARA", "CANDRABINDU", "TIPPI", "BINDI")):
            out.append("n")
            inherent = False
        elif "CHILLU" in name:
            out.append(name.split("CHILLU ")[1].lower()[:1])
            inherent = False
        elif " LETTER " in name:
            sound = name.split(" LETTER ")[1].replace("SHORT ", "")
            if sound in _VOWELS:
                out.append(_VOWELS[sound])
                inherent = False
            else:
                base = sound.lower().split()[-1]
                base = base[:-1] if base.endswith("a") and len(base) > 1 else base
                out.extend([base, "a"])
                inherent = True
        # nukta, visarga and other signs add nothing to the sound here
    if inherent and len(out) > 2:  # a final inherent vowel is not said: कार्तिक = 'kartik'
        out.pop()
    return "".join(out)


def _sound_key(latin: str) -> str:
    """Fold spellings that sound alike: Karthik/कार्तिक/கார்த்திக், Meena/मीना."""
    s = re.sub(r"[^a-z]", "", latin.lower())
    s = s.replace("ee", "i").replace("oo", "u")
    s = s.replace("h", "").replace("w", "v").replace("z", "j").replace("q", "k").replace("x", "ks")
    s = s.translate(str.maketrans("gdbf", "ktpp"))  # Tamil script writes k/g, t/d, p/b alike
    return re.sub(r"(.)\1+", r"\1", s)


def spelled_in(name: str, text: str) -> bool:
    """True if `text` contains `name`, as written or in another script
    (Nani in நானி, नानी, நானியை)."""
    target = _sound_key(name if name.isascii() else romanize(name))
    if not target:
        return False
    for t in tokenize(text):
        if t.norm == normalize(name):
            return True
        key = _sound_key(t.text if t.text.isascii() else romanize(t.text))
        if key == target:
            return True
        # an Indian-language case ending on the name (நானியை)
        if (len(target) >= 3 and not t.text.isascii() and key.startswith(target)
                and len(key) - len(target) <= 3):
            return True
    return False


sounds_present = spelled_in  # the name used by the first version


# ---- the comparison ----------------------------------------------------------


def _kin_losses(source: str, translated: str, sl: str, tl: str, ok_words, names) -> list[Loss]:
    S = _load(sl)
    tgt_concepts = set()
    for h in _kin_hits(translated, tl):
        tgt_concepts |= h.concepts
    tgt_words = {t.norm for t in tokenize(translated)}
    name_keys = {_sound_key(n) for n in names if n.isascii()}
    losses = []
    for hit in _kin_hits(source, sl):
        if hit.confidence == "low":
            continue  # also an everyday word (அண்ணா to any older man); not checked when said
        if hit.text.isascii() and _sound_key(hit.text) in name_keys:
            continue  # a family name that looks like a kin word; checked as a name
        if _accept(hit.concepts) & tgt_concepts:
            continue  # the same relation in the listener's words (नानी -> பாட்டி, Grandma)
        entries = [p.entry for p in S.kinship if p.concepts & hit.concepts]
        translits = [t for e in entries for t in e.get("translit", ())]
        if any(spelled_in(s, translated) for s in [hit.text] + translits):
            continue  # kept as the word itself, in any script (Nani -> நானி)
        if "child_endearment" in hit.concepts:
            child = _child_words(tl) | {normalize(w) for w in ok_words}
            glosses = {normalize(g) for e in entries for g in e.get("english", ())} if tl == "en" else set()
            if tgt_words & (child | glosses) or any(spelled_in(w, translated) for w in ok_words):
                continue  # बेटा -> "dear", "Annu", மகனே
        word = hit.text if hit.text.isascii() else (translits[0].title() if translits else hit.text)
        losses.append(Loss("kin", word))
    return losses


# Words that can stand before a kin word without being a name (मेरी मौसी, बड़ी बुआ).
_NOT_NAMES = {
    "hi": frozenset("""मेरी मेरा मेरे तेरी तेरा तेरे तुम्हारी तुम्हारा तुम्हारे आपकी आपका आपके उसकी उसका
        उसके इसकी इसका इसके अपनी अपना अपने हमारी हमारा हमारे उनकी उनका उनके सबकी बड़ी बड़ा बड़े छोटी
        छोटा छोटे प्यारी प्यारा प्यारे सगी सगा सगे वाली वाला वाले की का के और या से को ने तो भी जी
        अरे हाय हाँ हां हा जी नहीं ना नही अच्छा ओ ओह अजी सुनो देखो चलो ठीक बस वाह शाबाश""".split()),
}


def names_before_kin(source: str, source_lang: str) -> list[str]:
    """A name said just before a kin word: "कविता मौसी" is Kavita, an aunt. Those
    names belong to relatives who are not in the chat, so they are not in the family
    list, and a translator can read them as ordinary words ("poetry")."""
    stop = {normalize(unicodedata.normalize("NFC", w)) for w in _NOT_NAMES.get(lang_code(source_lang), ())}
    if not stop:
        return []
    toks = tokenize(unicodedata.normalize("NFC", source))
    hits = _kin_hits(source, lang_code(source_lang))
    inside = [(h.start, h.end) for h in hits]
    out = []
    for h in hits:
        before = [t for t in toks if t.end <= h.start]
        if not before:
            continue
        t = before[-1]
        between = unicodedata.normalize("NFC", source)[t.end:h.start]
        if (t.norm in stop or len(t.text) < 2 or any(s <= t.start < e for s, e in inside)
                or between.strip() or t.text.isascii()):
            continue
        out.append(t.text)
    return list(dict.fromkeys(out))


def lost_foods(source: str, translated: str, source_lang: str, target_lang: str) -> list[str]:
    """Family foods (लड्डू) that went missing on the way into English ("sweets")."""
    if lang_code(target_lang) != "en":
        return []
    from rishta.context import DISHES   # here, to keep this module free of the translation code
    src = unicodedata.normalize("NFC", source)
    low = translated.casefold()
    out = []
    for word, roman in DISHES.get(lang_code(source_lang), {}).items():
        if re.search(rf"(?<![\u0900-\u097F]){re.escape(word)}(?![\u0900-\u0963\u0966-\u097F])", src) \
                and roman.rstrip("s").casefold()[:5] not in low:
            out.append(roman)
    return list(dict.fromkeys(out))


def must_keep(source: str, source_lang: str, names=()) -> list[str]:
    """What the message said that a translation has to keep, in plain words for the
    "Checked" line: numbers, "don't", medicine and health words, names, family words."""
    sl = lang_code(source_lang)
    langs = [_load(sl)] + ([_load("en")] if sl != "en" else [])
    out = []
    if _numbers(source, langs):
        out.append("numbers")
    if _negations(source, langs)[0]:
        out.append("\u201cdon't\u201d")
    if health_concepts(source, sl):
        out.append("medicine and health")
    if any(n and spelled_in(n, source) for n in names) or names_before_kin(source, source_lang):
        out.append("names")
    if _kin_hits(source, sl):
        out.append("family words")
    return out


def compare(source: str, translated: str, source_lang: str, target_lang: str,
            names=(), ok_words=()) -> Check:
    """What was said that the translation no longer says.

    names: family names and pet names that must survive if said.
    ok_words: words that may stand in for a child's pet name (the listener's pet names).
    """
    sl, tl = lang_code(source_lang), lang_code(target_lang)
    losses: list[Loss] = []
    for concept in sorted(health_concepts(source, sl) - health_concepts(translated, tl)):
        losses.append(Loss("health", concept))
    s_langs = [_load(sl)] + ([_load("en")] if sl != "en" else [])
    t_langs = [_load(tl)] + ([_load("en")] if tl != "en" else [])
    if _negations(source, s_langs)[0] and not _negations(translated, t_langs)[0]:
        losses.append(Loss("negation", "don't"))
    elif advice_turned(source, translated, source_lang, target_lang):
        losses.append(Loss("advice", "don't"))
    lost = _numbers(source, s_langs) - _numbers(translated, t_langs)
    if lost.get("1"):
        # "एक", "ஒரு", "one" also mean "a": "एक लड्डू" is "a laddoo". Only a 1 written
        # as a digit has to come through as a number.
        written = _numbers(source, [])["1"] - _numbers(translated, t_langs)["1"]
        lost["1"] = min(lost["1"], max(0, written))
    for value in sorted(v for v, n in lost.items() if n > 0):
        losses.append(Loss("number", value))
    for name in dict.fromkeys(n for n in names if n):
        if spelled_in(name, source) and not spelled_in(name, translated):
            losses.append(Loss("name", name))
    for name in names_before_kin(source, source_lang):
        if not spelled_in(name, translated):
            losses.append(Loss("name", re.sub(r"aa\b", "a", romanize(name)).title()))
    for food in lost_foods(source, translated, source_lang, target_lang):
        losses.append(Loss("food", food))
    losses += _kin_losses(source, translated, sl, tl, ok_words, names)
    return Check(list(dict.fromkeys(losses)))


def sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_END.split(text.strip()) if p.strip()]
    return parts or [text.strip()]


def _calling(text: str, start: int, end: int) -> bool:
    """Is the word at text[start:end] used to call someone ("Son, eat", "Eat, son!",
    "மகளே, எப்படி?") rather than to talk about them ("My daughter called")?"""
    after = text[end:].lstrip()
    before = text[:start].rstrip()
    if not after or after[0] in ",!?":
        return True
    return after[0] in ".।" and (not before or before[-1] in ",.!?।:;")


# "I miss you" in Hindi is "मुझे आपकी याद आती है". Translators sometimes give
# "आपसे ... याद आती है", which reads as broken Hindi. The person missed takes की.
_YAAD_HI = re.compile(
    r"(?<![\u0900-\u097F])(आप|तुम|तुझ)से(\s+(?:बहुत|बड़ी|इतनी|कितनी|सच में|बहुत ज़्यादा|बहुत ज्यादा)?\s*)याद(?=\s+आ)")
_YAAD_OWNER = {"आप": "आपकी", "तुम": "तुम्हारी", "तुझ": "तेरी"}
# ... and when two things are missed at once: "आपसे और आपके खाने की बहुत याद आती है"
_YAAD_AND_HI = re.compile(
    r"(?<![\u0900-\u097F])(आप|तुम|तुझ)से(?=\s+और\s[^।.!?]{0,40}?याद\s+आ)")


_MOM_WORDS = r"(?:mom|mum|mommy|mummy|mother|ma|maa)"
_MOM_START = re.compile(rf"^(\W*)(?:(?:my|oh)\s+)?(?:(?:dear|little|sweet|golden|darling)\s+)*{_MOM_WORDS}\s*,\s*", re.I)
_MOM_END = re.compile(rf",\s*(?:my\s+)?(?:(?:dear|little|sweet|golden|darling)\s+)*{_MOM_WORDS}(\s*[.!?]*)\s*$", re.I)


def fix_elder_endearment(text: str) -> tuple[str, list[dict]]:
    """A grandparent writing to a grandchild calls her "মা", "తల్లి", "ମୋ ବୋଉ" (mother) as a
    pet word. In English that reads as "Mom, wear a sweater". Only the word used to
    address the child changes ("Mom, ..." or ", my little mother."); "your mom" stays."""
    fixed = _MOM_START.sub(lambda m: m.group(1) + "My dear, ", text, count=1)
    fixed = _MOM_END.sub(lambda m: ", my dear" + (m.group(1) or ""), fixed, count=1)
    if fixed == text:
        return text, []
    return fixed, [{"kind": "fixed", "text": "A grandparent's 'my child' is 'my dear', not 'Mom'"}]


def fix_miss_you(text: str, lang: str) -> tuple[str, list[dict]]:
    """मुझे आपसे बहुत याद आती है -> मुझे आपकी बहुत याद आती है (Hindi only)."""
    if lang_code(lang) != "hi":
        return text, []
    text = unicodedata.normalize("NFC", text)
    out = _YAAD_HI.sub(lambda m: _YAAD_OWNER[m.group(1)] + m.group(2) + "याद", text)
    out = _YAAD_AND_HI.sub(lambda m: _YAAD_OWNER[m.group(1)], out)
    if out == text:
        return text, []
    return out, [{"kind": "fixed", "text": "Fixed the Hindi for 'I miss you'"}]


def fix_vocative_gender(text: str, lang: str, listener_gender: str) -> tuple[str, list[dict]]:
    """Swap a child-calling kin word whose gender contradicts the listener's
    (the pairs are the "vocative_gender" lists in rishta/rules)."""
    code = lang_code(lang)
    pairs = vocative_pairs(code)
    if not pairs or listener_gender not in ("female", "male"):
        return text, []
    notes, out, last = [], [], 0
    for t in tokenize(text):
        new = t.text
        for e in pairs if _calling(text, t.start, t.end) else ():
            if listener_gender not in e.get("fix_for", ("female", "male")):
                continue
            wrong, right = (e["male"], e["female"]) if listener_gender == "female" else (e["female"], e["male"])
            if t.norm == normalize(wrong):
                new = right[:1].upper() + right[1:] if t.text[:1].isupper() else right
                who = "a granddaughter or girl" if listener_gender == "female" else "a grandson or boy"
                notes.append({"kind": "fixed", "text": f"'{t.text}' → '{new}' (said to {who})"})
                break
        out.append(text[last:t.start] + new)
        last = t.end
    return "".join(out) + text[last:], notes


def closest_translit(form: str, translits) -> str:
    """Of a kin word's spellings in English letters, the one that sounds like the form that
    was said: മുത്തശ്ശി gives "muthassi", not the list's first "ammoomma"."""
    import difflib
    translits = list(translits or ())
    if not translits:
        return ""
    key = _sound_key(romanize(form)) if not form.isascii() else _sound_key(form.lower())
    return max(translits, key=lambda t: difflib.SequenceMatcher(None, key, _sound_key(t)).ratio())

