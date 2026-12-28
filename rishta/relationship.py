"""The relationship layer: every translated message passes through here before
it is shown and spoken.

1. Rules first, no cost: kin words into English stay the family's own word
   ('Grandma' -> 'Nani'), and a pet name said to a child fits that child
   ('Son' -> 'dear' when said to a granddaughter).
2. Only if error-level problems remain: one rewrite call to the chat model,
   asking for the smallest natural fix.
3. The rewrite is used only if numbers, negation and names are unchanged and
   it has fewer problems than before; otherwise the original is kept.

In mock mode the rewrite is a deterministic rule-based one, so tests and
offline runs give the same answer every time.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from rishta.languages import LANGUAGES
from rishta.meaning import closest_translit
from rishta.rules.check import (
    _kin_hits,
    _load,
    _phrase_at,
    _translit_index,
    check_kinship,
    check_preserved,
    check_respect,
    lang_code,
    normalize,
    tokenize,
)
from rishta.sarvam import SarvamError, chat_text

REWRITE_MODEL = "sarvam-105b-conversations"
WARM_ENGLISH = ("dear", "sweetheart", "darling", "honey", "sweetie")
CHILD_GLOSSES = ("son", "daughter", "child", "kid", "boy", "girl")
MAX_NOTES = 3

# How the register of "you" is called in English notes.
ROMAN = {
    "hi": {"intimate": "tu", "familiar": "tum", "respectful": "aap"},
    "bn": {"intimate": "tui", "familiar": "tumi", "respectful": "apni"},
    "ta": {"intimate": "nee", "respectful": "neenga"},
    "te": {"intimate": "nuvvu", "respectful": "meeru"},
    "kn": {"intimate": "neenu", "respectful": "neevu"},
    "ml": {"intimate": "nee", "familiar": "ningal"},
    "mr": {"intimate": "tu", "respectful": "tumhi"},
    "gu": {"intimate": "tu", "respectful": "tame"},
    "pa": {"intimate": "tu", "respectful": "tusi"},
    "od": {"intimate": "tu", "familiar": "tume", "respectful": "apana"},
}

# Deterministic Hindi fix used in mock mode: tu/tum forms -> aap forms.
_HI_TO_AAP = {
    "तू": "आप", "तूने": "आपने", "तुझे": "आपको", "तुझको": "आपको", "तुझसे": "आपसे",
    "तेरा": "आपका", "तेरी": "आपकी", "तेरे": "आपके",
    "तुम": "आप", "तुमने": "आपने", "तुम्हें": "आपको", "तुमको": "आपको", "तुमसे": "आपसे",
    "तुम्हारा": "आपका", "तुम्हारी": "आपकी", "तुम्हारे": "आपके",
    "करो": "कीजिए", "आओ": "आइए", "जाओ": "जाइए", "खाओ": "खाइए", "पियो": "पीजिए",
    "बैठो": "बैठिए", "सुनो": "सुनिए", "देखो": "देखिए", "बोलो": "बोलिए", "बताओ": "बताइए",
    "रखो": "रखिए", "रहो": "रहिए", "खाया": "खाया", "आओगे": "आएंगे", "करोगे": "करेंगे",
    "आओगी": "आएंगी", "करोगी": "करेंगी", "खाओगे": "खाएंगे", "खाओगी": "खाएंगी",
}


@dataclass
class Person:
    name: str
    gender: str  # "female" | "male"
    generation: int  # 0 = grandparent, 1 = parent/aunt/uncle, 2 = grandchild
    address_as: str = ""  # what the younger ones call this person: "Nani", "Dadaji"
    pet_names: tuple[str, ...] = ()


@dataclass
class Relation:
    text: str
    changed: bool
    kept_original: bool
    notes: list[dict] = field(default_factory=list)
    inr: float = 0.0
    ms: float = 0.0


def direction_of(speaker: Person, listener: Person) -> str | None:
    if speaker.generation > listener.generation:
        return "to_elder"
    if speaker.generation < listener.generation:
        return "to_younger"
    return None


def describe(p: Person, other: Person) -> str:
    """p's role relative to other, in plain English."""
    diff = other.generation - p.generation
    f = p.gender == "female"
    roles = {2: ("grandmother", "grandfather"), 1: ("mother or aunt", "father or uncle"),
             -1: ("daughter or niece", "son or nephew"), -2: ("granddaughter", "grandson"),
             0: ("sister or cousin", "brother or cousin")}
    role = roles.get(max(-2, min(2, diff)))[0 if f else 1]
    return f"{p.address_as or p.name} ({role})"


def _said_to(listener: Person, speaker: Person) -> str:
    if listener.generation < speaker.generation:
        return f"said to {listener.address_as or listener.name}"
    return "said to a " + describe(listener, speaker).split("(")[1].rstrip(")")


def _lang_name(code: str) -> str:
    for full, label in LANGUAGES.items():
        if full.startswith(code):
            return label.split("(")[-1].rstrip(")").strip()
    return code


def _replace(text: str, start: int, end: int, new: str) -> str:
    old = text[start:end]
    if old[:1].isupper():
        new = new[:1].upper() + new[1:]
    return text[:start] + new + text[end:]


_OPENERS = ("अरे", "हाँ", "हां", "अच्छा", "सुन", "सुनो", "देख", "जीती रह", "जीता रह", "खुश रह", "ख़ुश रह")


def _calling(source: str, hit) -> bool:
    """Is the kin word said TO someone ("बेटा, खाना खाया?") rather than about someone?
    True at the start of a sentence, after a short opener, or right before a comma."""
    start = getattr(hit, "start", None)
    if start is None or start < 0:
        return True
    before = source[:start].rstrip()
    after = source[start + len(hit.text):].lstrip()
    if after[:1] in (",", "!", "?", "।", ".", "،") or not after:
        return True
    if not before or before[-1] in "।?!.,;:":
        return True
    tail = before.split("।")[-1].split(",")[-1].strip()
    return tail in _OPENERS


def _english_kin_fixes(source, translated, sl, speaker, listener, family, direction, notes):
    """Rule fixes for kin words going into English. Returns the new text."""
    S, E = _load(sl), _load("en")
    text = translated
    seen = set()
    for hit in _kin_hits(source, sl):
        if hit.norm in seen:
            continue
        seen.add(hit.norm)
        entries = [p.entry for p in S.kinship if p.concepts & hit.concepts]
        translits = [t for e in entries for t in e.get("translit", [])]
        glosses = [g for e in entries for g in e.get("english", [])]
        toks = tokenize(text)
        if "child_endearment" in hit.concepts:
            if direction != "to_younger":
                continue  # a child's pet name does not fit an elder or a peer
            if not _calling(source, hit):
                continue  # "बहू को बेटा हुआ है" is a baby boy, not the listener
            ok = translits + list(WARM_ENGLISH) + list(listener.pet_names)
            if any(_phrase_at(toks, w, E, "word") for w in ok):
                continue
            for g in CHILD_GLOSSES:
                found = _phrase_at(toks, g, E, "word")
                if found:
                    t = next(t for t in toks if t.norm == normalize(g))
                    new = listener.pet_names[0] if listener.pet_names else "dear"
                    text = _replace(text, t.start, t.end, new)
                    notes.append({"kind": "fixed", "text": f"'{found}' → '{new}' ({_said_to(listener, speaker)})"})
                    break
            continue
        english_ok = any(e.get("english_ok") for e in entries)
        family_word = next((p.address_as for p in family
                            if p.address_as and normalize(p.address_as) in {normalize(t) for t in translits}), "")
        said_as = closest_translit(hit.text, translits)
        keep = family_word or (said_as.title() if said_as else hit.text)
        present = next((w for w in [family_word] + translits if w and _phrase_at(toks, w, E, "word")), None)
        if present:
            if not english_ok:
                notes.append({"kind": "kept", "text": f"Kept '{_phrase_at(toks, present, E, 'word')}'"})
            continue
        if english_ok and any(_phrase_at(toks, g, E, "word") for g in glosses):
            continue
        for g in dict.fromkeys(glosses):
            found = _phrase_at(toks, g, E, "word")
            if found:
                t = next(t for t in toks if t.text == found.split()[0])
                text = _replace(text, t.start, toks[toks.index(t) + len(found.split()) - 1].end, keep)
                notes.append({"kind": "fixed", "text": f"'{found}' → '{keep}'"})
                break
        else:
            notes.append({"kind": "flag", "text": f"'{keep}' was dropped"})
    return text


def _problems(source, text, sl, tl, direction, speaker, listener, terms):
    """Findings that call for a rewrite (errors), after the family's own policy."""
    out = []
    if direction:
        for f in check_respect(text, tl, direction):
            sev = f.severity
            # to a grandparent, tum-level forms are not enough
            if (direction == "to_elder" and sev == "warning" and speaker.generation - listener.generation >= 2
                    and f.kind in ("informal_pronoun", "informal_verb", "mixed_register")):
                sev = "error"
            if sev == "error":
                out.append(f)
    if tl != "en":
        for f in check_kinship(source, text, sl, tl, terms):
            if f.kind == "missing_kin" and listener.address_as and direction == "to_elder":
                concepts = _translit_index().get(normalize(listener.address_as), (frozenset(), ""))[0]
                if f.found.lower() == listener.address_as.lower() or (concepts and f.found in source):
                    from rishta.meaning import spelled_in   # kept in another script: நானி is Nani
                    if not spelled_in(listener.address_as, text):
                        out.append(f)
    return out


def _prompt(source, translated, sl, tl, speaker, listener, problems):
    issues = "\n".join(f"- {f.why} {f.suggestion}" for f in problems[:5])
    system = (
        "You fix one translated message in a family voice chat. Make the smallest change so it suits "
        "this relationship and sounds like natural, everyday family speech, not stiff or formal. Keep the "
        "meaning exactly: the same numbers, the same negations (do / don't), the same names and medicine "
        f"names. Reply with the corrected {_lang_name(tl)} text only."
    )
    user = (
        f"Speaker: {describe(speaker, listener)}. Listener: {describe(listener, speaker)}"
        + (f", called '{listener.address_as}'" if listener.address_as else "") + ".\n"
        f"Said ({_lang_name(sl)}): {source}\n"
        f"Translation ({_lang_name(tl)}): {translated}\n"
        f"Problems:\n{issues}\n"
        "Corrected translation:"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _clean(reply: str) -> str:
    line = next((ln for ln in reply.strip().splitlines() if ln.strip()), "")
    if ":" in line[:30] and line.lower().startswith(("corrected", "translation")):
        line = line.split(":", 1)[1]
    return line.strip().strip('"“”\'').strip()


def _mock_rewrite(text: str, tl: str, problems) -> str:
    """Deterministic stand-in for the model: Hindi tu/tum -> aap, rude calls dropped."""
    rude = {p.found for p in problems if p.kind == "rude_address"}
    out, last = [], 0
    for t in tokenize(text):
        new = t.text
        if t.text in rude:
            new = ""
        elif tl == "hi":
            new = _HI_TO_AAP.get(t.text, t.text)
        out.append(text[last:t.start] + new)
        last = t.end
    result = "".join(out) + text[last:]
    return result.replace(" ,", ",").lstrip(" ,،").strip()


def _register_note(before, after, tl, direction, speaker, listener):
    if direction != "to_elder":
        return None
    names = ROMAN.get(tl, {})
    was = [f for f in check_respect(before, tl, direction) if f.kind == "informal_pronoun"]
    now = {f.found for f in check_respect(after, tl, direction) if f.kind == "informal_pronoun"}
    if was and not now:
        reg = "intimate" if f"'{was[0].found}' is the intimate" in was[0].why else "familiar"
        if reg in names and "respectful" in names:
            return f"'{names[reg]}' → '{names['respectful']}' ({_said_to(listener, speaker)})"
    return f"Made it respectful ({_said_to(listener, speaker)})"


def relate(client, *, source_text: str, source_lang: str, translated: str,
           target_lang: str, speaker: Person, listener: Person,
           family: list[Person]) -> Relation:
    t0 = time.perf_counter()
    sl, tl = lang_code(source_lang), lang_code(target_lang)
    direction = direction_of(speaker, listener)
    terms = [w for p in family for w in (p.name, p.address_as, *p.pet_names) if w]
    notes: list[dict] = []

    if direction is None:  # peers: no respect rules, nothing changed
        for f in check_kinship(source_text, translated, sl, tl, terms):
            notes.append({"kind": "flag", "text": f"'{f.found}' was dropped"})
        return Relation(translated, False, False, notes[:MAX_NOTES], 0.0, _ms(t0))

    text = translated
    if tl == "en" and sl != "en":
        text = _english_kin_fixes(source_text, translated, sl, speaker, listener, family, direction, notes)

    problems = _problems(source_text, text, sl, tl, direction, speaker, listener, terms)
    inr, kept_original = 0.0, False
    if problems:
        if getattr(getattr(client, "s", None), "mock", False):
            rewrite = _mock_rewrite(text, tl, problems)
        else:
            try:
                r = client.chat(_prompt(source_text, text, sl, tl, speaker, listener, problems),
                                model=REWRITE_MODEL, max_tokens=300, temperature=0.2)
                inr += r.inr
                rewrite = _clean(chat_text(r))
            except SarvamError:
                rewrite = ""
        lost = [f for f in check_preserved(text, rewrite, lang=tl, protected_terms=terms)
                if f.severity == "error"] if rewrite else []
        still = _problems(source_text, rewrite, sl, tl, direction, speaker, listener, terms) if rewrite else problems
        if rewrite and rewrite != text and not lost and len(still) < len(problems):
            note = _register_note(text, rewrite, tl, direction, speaker, listener)
            text = rewrite
            if note:
                notes.append({"kind": "fixed", "text": note})
            neg = _first_negation(rewrite, tl)
            if neg:
                notes.append({"kind": "kept", "text": f"Kept '{neg}'"})
        else:
            kept_original = bool(rewrite)
            why = ("the rewrite changed " + ", ".join(f.kind.replace("_changed", "") for f in lost)
                   if lost else "a fix could not be made safely")
            notes.append({"kind": "flag", "text": f"Kept the original translation: {why}"})

    order = {"fixed": 0, "flag": 1, "kept": 2}
    notes = sorted(notes, key=lambda n: order[n["kind"]])[:MAX_NOTES]
    return Relation(text, text != translated, kept_original, notes, round(inr, 4), _ms(t0))


def _first_negation(text: str, tl: str) -> str | None:
    langs = [_load(tl)] + ([_load("en")] if tl != "en" else [])
    from rishta.rules.check import _find
    toks = tokenize(text)
    for L in langs:
        for pat in L.negation:
            for i, _ in _find(toks, pat, L):
                return toks[i].text
    return None


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)
