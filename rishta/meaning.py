"""Meaning safety: compare each translation with what was actually said.

The relationship layer checks that its own rewrite keeps the meaning. This
module checks the translation itself against the sender's words, before anyone
hears it:

- health words (medicine, doctor, pain, hospital...) said must still be there,
- a "don't" / "not" said must still be there,
- numbers said must still be there,
- a kin word used to call a child must match that child's gender
  (Tamil மகளே, "daughter", said to a grandson becomes மகனே).

Word lists are short and written by hand; entries outside Hindi, Tamil and
English have not yet been checked by a native speaker.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from rishta.rules.check import _load, _negations, _numbers, lang_code, normalize, tokenize

# Health words by concept. Indian-language forms match as word prefixes, so
# inflected forms count (மருந்தை, दवाइयाँ); English forms match whole words.
HEALTH: dict[str, dict[str, tuple[str, ...]]] = {
    "medicine": {
        "en": ("medicine", "medicines", "medication", "medications", "tablet", "tablets", "pill", "pills",
               "dose", "doses", "insulin"),
        "hi": ("दवा", "दवाई", "दवाइ", "दवाओं", "गोली", "गोलियां", "गोलियाँ", "इंसुलिन", "मेडिसिन"),
        "ta": ("மருந்", "மாத்திரை", "இன்சுலின்"),
        "ml": ("മരുന്ന", "ഗുളിക", "ഇൻസുലിൻ"),
        "bn": ("ওষুধ", "ঔষধ", "ট্যাবলেট", "বড়ি"),
        "te": ("మందు", "మందుల", "మాత్ర", "టాబ్లెట్"),
        "kn": ("ಔಷಧ", "ಮಾತ್ರೆ", "ಮದ್ದು"),
        "mr": ("औषध", "गोळी", "गोळ्या"),
        "gu": ("દવા", "ગોળી"),
        "pa": ("ਦਵਾਈ", "ਦਵਾ", "ਗੋਲੀ"),
        "od": ("ଔଷଧ", "ଓଷୁଧ", "ବଟିକା"),
    },
    "doctor": {
        "en": ("doctor", "doctors", "doc", "physician"),
        "hi": ("डॉक्टर", "डाक्टर", "वैद्य"),
        "ta": ("டாக்டர்", "மருத்துவர்", "வைத்தியர்"),
        "ml": ("ഡോക്ടർ", "വൈദ്യ"),
        "bn": ("ডাক্তার", "চিকিৎসক"),
        "te": ("డాక్టర్", "వైద్యుడ", "వైద్యుల"),
        "kn": ("ಡಾಕ್ಟರ್", "ವೈದ್ಯ"),
        "mr": ("डॉक्टर", "डाॅक्टर", "वैद्य"),
        "gu": ("ડૉક્ટર", "ડોક્ટર", "વૈદ્ય"),
        "pa": ("ਡਾਕਟਰ",),
        "od": ("ଡାକ୍ତର",),
    },
    "hospital": {
        "en": ("hospital", "hospitals", "clinic"),
        "hi": ("अस्पताल", "हॉस्पिटल", "दवाखान"),
        "ta": ("மருத்துவமனை", "ஆஸ்பத்திரி", "ஹாஸ்பிடல்"),
        "ml": ("ആശുപത്രി", "ഹോസ്പിറ്റൽ"),
        "bn": ("হাসপাতাল",),
        "te": ("ఆసుపత్రి", "హాస్పిటల్", "దవాఖాన"),
        "kn": ("ಆಸ್ಪತ್ರೆ",),
        "mr": ("रुग्णालय", "दवाखान", "हॉस्पिटल"),
        "gu": ("હોસ્પિટલ", "દવાખાન"),
        "pa": ("ਹਸਪਤਾਲ",),
        "od": ("ଡାକ୍ତରଖାନା", "ହସ୍ପିଟାଲ"),
    },
    "pain": {
        "en": ("pain", "pains", "ache", "aches", "aching", "hurt", "hurts", "hurting", "sore"),
        "hi": ("दर्द", "पीड़ा"),
        "ta": ("வலி",),
        "ml": ("വേദന",),
        "bn": ("ব্যথা", "যন্ত্রণা"),
        "te": ("నొప్పి",),
        "kn": ("ನೋವು", "ನೋವ"),
        "mr": ("दुख", "वेदना"),
        "gu": ("દુખ", "પીડા"),
        "pa": ("ਦਰਦ", "ਪੀੜ"),
        "od": ("ଯନ୍ତ୍ରଣା", "ବିନ୍ଧା"),
    },
    "fever": {
        "en": ("fever", "temperature"),
        "hi": ("बुखार", "ज्वर"),
        "ta": ("காய்ச்சல்", "ஜுரம்"),
        "ml": ("പനി",),
        "bn": ("জ্বর",),
        "te": ("జ్వరం", "జ్వర"),
        "kn": ("ಜ್ವರ",),
        "mr": ("ताप",),
        "gu": ("તાવ",),
        "pa": ("ਬੁਖਾਰ", "ਬੁਖ਼ਾਰ"),
        "od": ("ଜ୍ୱର",),
    },
}

# A kin word used to call a child, by gender: (female form, male form).
VOCATIVE_PAIRS: dict[str, tuple[tuple[str, str], ...]] = {
    "en": (("daughter", "son"), ("granddaughter", "grandson")),
    "hi": (("बेटी", "बेटा"),),
    "ta": (("மகளே", "மகனே"), ("மகள்", "மகன்"), ("பேத்தி", "பேரன்")),
    "ml": (("മോളേ", "മോനേ"), ("മോളെ", "മോനെ"), ("മകളേ", "മകനേ")),
    "te": (("అమ్మాయి", "అబ్బాయి"), ("కూతురా", "కొడుకా")),
    "kn": (("ಮಗಳೇ", "ಮಗನೇ"), ("ಮಗಳು", "ಮಗ")),
    "bn": (("মেয়ে", "ছেলে"),),
    "mr": (("मुली", "मुला"), ("लेकी", "लेका")),
    "gu": (("દીકરી", "દીકરા"),),
    "pa": (("ਧੀਏ", "ਪੁੱਤ"),),
    "od": (("ଝିଅ", "ପୁଅ"),),
}

_SENTENCE_END = re.compile(r"(?<=[.?!।॥])\s+")


@dataclass
class Loss:
    kind: str      # "health" | "negation" | "number"
    what: str      # "medicine", "don't", "5"

    def label(self) -> str:
        return {"negation": "a 'don't' or 'not'"}.get(self.kind, self.what)


@dataclass
class Check:
    losses: list[Loss] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.losses


def _is_latin(lang: str) -> bool:
    return lang == "en"


def health_concepts(text: str, lang: str) -> set[str]:
    code = lang_code(lang)
    toks = [t.norm for t in tokenize(unicodedata.normalize("NFC", text))]
    found = set()
    for concept, by_lang in HEALTH.items():
        forms = by_lang.get(code, ()) + (by_lang["en"] if code != "en" else ())  # code-mixed English counts
        for f in forms:
            nf = normalize(f)
            if _is_latin(code) or f.isascii():
                if nf in toks:
                    found.add(concept)
            elif any(t.startswith(nf) for t in toks):
                found.add(concept)
    return found


def compare(source: str, translated: str, source_lang: str, target_lang: str) -> Check:
    """What was said that the translation no longer says."""
    sl, tl = lang_code(source_lang), lang_code(target_lang)
    losses: list[Loss] = []
    for concept in sorted(health_concepts(source, sl) - health_concepts(translated, tl)):
        losses.append(Loss("health", concept))
    s_langs = [_load(sl)] + ([_load("en")] if sl != "en" else [])
    t_langs = [_load(tl)] + ([_load("en")] if tl != "en" else [])
    if _negations(source, s_langs)[0] and not _negations(translated, t_langs)[0]:
        losses.append(Loss("negation", "don't"))
    missing = _numbers(source, s_langs) - _numbers(translated, t_langs)
    for value in sorted(missing):
        losses.append(Loss("number", value))
    return Check(losses)


def sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_END.split(text.strip()) if p.strip()]
    return parts or [text.strip()]


def fix_vocative_gender(text: str, lang: str, listener_gender: str) -> tuple[str, list[dict]]:
    """Swap a child-calling kin word whose gender contradicts the listener's."""
    code = lang_code(lang)
    pairs = VOCATIVE_PAIRS.get(code, ())
    if not pairs or listener_gender not in ("female", "male"):
        return text, []
    toks = tokenize(text)
    notes, out, last = [], [], 0
    for t in toks:
        new = t.text
        for female, male in pairs:
            wrong, right = (male, female) if listener_gender == "female" else (female, male)
            if code == "hi" and listener_gender == "female":
                continue  # बेटा is said lovingly to girls too
            if t.norm == normalize(wrong):
                new = right[:1].upper() + right[1:] if t.text[:1].isupper() else right
                who = "a granddaughter or girl" if listener_gender == "female" else "a grandson or boy"
                notes.append({"kind": "fixed", "text": f"'{t.text}' → '{new}' (said to {who})"})
                break
        out.append(text[last:t.start] + new)
        last = t.end
    return "".join(out) + text[last:], notes


# ---- names written in another script -----------------------------------------

_VOWEL_SIGNS = {"AA": "a", "I": "i", "II": "i", "U": "u", "UU": "u", "E": "e", "EE": "e", "AI": "ai",
                "O": "o", "OO": "o", "AU": "au", "VOCALIC R": "ri"}


def romanize(word: str) -> str:
    """A rough Latin spelling of an Indic word from Unicode character names
    (நானி -> 'naani' -> compared loosely with 'Nani')."""
    out = []
    for ch in unicodedata.normalize("NFC", word):
        if ch.isascii():
            out.append(ch.lower())
            continue
        try:
            name = unicodedata.name(ch)
        except ValueError:
            continue
        if " VOWEL SIGN " in name:
            if out and out[-1] == "a":
                out.pop()
            out.append(_VOWEL_SIGNS.get(name.split(" VOWEL SIGN ")[1], ""))
        elif " SIGN VIRAMA" in name or name.endswith("SIGN VIRAMA") or "PULLI" in name:
            if out and out[-1] == "a":
                out.pop()
        elif " LETTER " in name:
            sound = name.split(" LETTER ")[1].lower()
            if sound in ("a", "aa", "i", "ii", "u", "uu", "e", "ee", "ai", "o", "oo", "au"):
                out.append(_VOWEL_SIGNS.get(sound.upper(), sound[0]))
            else:
                out.append(sound + "a" if not sound.endswith("a") else sound)
    return "".join(out)


def _skeleton(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[^a-z]", "", s)
    s = s.replace("h", "").replace("w", "v").replace("z", "j").replace("q", "k")
    if not s:
        return s
    # keep the first letter; after it, consonants only, doubled letters merged
    return s[0] + re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiou]+", "", s[1:]))


def sounds_present(name: str, text: str) -> bool:
    """True if the translation contains the name written in another script."""
    target = _skeleton(name)
    if len(target) < 2:
        return False
    for t in tokenize(text):
        if t.text.isascii():
            continue
        sk = _skeleton(romanize(t.text))
        if sk.startswith(target) and sk[0] == target[0]:
            return True
    return False
