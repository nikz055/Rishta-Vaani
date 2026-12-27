"""Small helpers that use what the family already knows, around translation.

kin_spelling   "Mausi" written back in Hindi as the dictionary word मौसी, not a
               letter-by-letter spelling like माउसी
keep_dishes    लड्डू, गुझिया and other family foods kept by name in English
               ("laddoo", not "sweets")
fix_references "उससे कहना…" is "tell him or her"; Hindi does not say which. The last
               few messages usually do ("How is your mummy?"), so a short model call
               picks he or she, and keeps a "tell them to…" the translator dropped.
               Numbers, "don't", names and medicines are checked afterwards; if
               anything changed, the first translation stays.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache

from rishta.rules.check import _read, check_preserved, lang_code
from rishta.sarvam import SarvamError, chat_text

MODEL = "sarvam-105b-conversations"

# Family foods and festival words that have no English equivalent and are said by
# name in English too. Source word -> how it is written in English.
DISHES = {
    "hi": {"लड्डू": "laddoo", "लड्डुओं": "laddoos", "गुझिया": "gujiya", "गुजिया": "gujiya",
           "हलवा": "halwa", "खीर": "kheer", "पराठा": "paratha", "पराठे": "parathas",
           "समोसा": "samosa", "समोसे": "samosas", "जलेबी": "jalebi", "बर्फ़ी": "barfi",
           "बर्फी": "barfi", "पकौड़े": "pakoras", "पकोड़े": "pakoras", "राखी": "rakhi",
           "मठरी": "mathri", "पूरी": "puri", "कचौड़ी": "kachori", "दाल": "dal", "रोटी": "roti"},
}

# Family expressions the translator gets wrong on its own ("शाबाश" came out as
# "good" or "Good bye"); written in English first, so the meaning comes through.
EXPRESSIONS = {"hi": {"शाबाश": "well done", "शाबास": "well done"}}

# Third-person words that do not say he or she.
THEY = {"hi": ("उस", "उसे", "उससे", "उसको", "उसका", "उसकी", "उसके", "वो", "वह",
               "उन्हें", "उनसे", "उनको", "उनका", "उनकी", "उनके")}


@lru_cache(maxsize=None)
def _kin_forms(lang: str) -> dict[str, str]:
    """Romanised kin word -> its form in this language (mausi -> मौसी)."""
    out: dict[str, str] = {}
    try:
        data = json.loads(_read(lang_code(lang)))
    except (ValueError, OSError):
        return out
    import difflib
    from rishta.meaning import _sound_key, romanize
    for e in data.get("kinship", ()):
        forms = e.get("forms") or []
        for t in e.get("translit", ()):
            if not forms:
                continue
            # muthassi -> മുത്തശ്ശി, not the entry's first form അമ്മൂമ്മ
            best = max(forms, key=lambda f: difflib.SequenceMatcher(
                None, _sound_key(romanize(f)), _sound_key(t.lower())).ratio())
            out.setdefault(t.lower(), best)
    return out


def kin_spelling(phrase: str, lang: str) -> tuple[str, str]:
    """Split "Kavita Mausi" into the kin words written as dictionary forms
    ("Kavita मौसी") and the rest, still to be transliterated ("Kavita")."""
    forms = _kin_forms(lang)
    words = phrase.split()
    fixed = [forms.get(w.lower(), w) for w in words]
    return " ".join(fixed), " ".join(w for w, f in zip(words, fixed) if f == w)


def keep_dishes(text: str, source_lang: str, target_lang: str) -> str:
    """Before translating into English, write family foods in English letters, so
    the translator keeps them by name instead of "sweets"."""
    if lang_code(target_lang) != "en":
        return text
    table = {**DISHES.get(lang_code(source_lang), {}), **EXPRESSIONS.get(lang_code(source_lang), {})}
    for word, roman in table.items():
        # Devanagari letters and signs, but not the full stop "।", count as part of a word.
        text = re.sub(rf"(?<![\u0900-\u0963\u0966-\u097F]){re.escape(word)}(?![\u0900-\u0963\u0966-\u097F])",
                      roman, text)
    return text


def needs_reference(source_text: str, source_lang: str, target_lang: str, context) -> bool:
    if not context or lang_code(target_lang) != "en":
        return False
    words = THEY.get(lang_code(source_lang), ())
    toks = re.findall(r"[\u0900-\u097F]+", source_text)
    return any(t in words for t in toks)


def fix_references(client, source_text: str, source_lang: str, translated: str,
                   context: list[tuple[str, str]], names: list[str]) -> tuple[str, float, bool]:
    """Returns (text, cost, changed)."""
    if getattr(getattr(client, "s", None), "mock", False):
        return translated, 0.0, False
    recent = "\n".join(f"{who}: {what}" for who, what in context[-4:])
    messages = [
        {"role": "system", "content": (
            "You check one English translation in a family chat. The original says 'him or her' "
            "without saying which. Using the recent messages, make the smallest change so 'he/she/him/her' "
            "point to the right person, and keep any instruction to pass on (\"tell her to…\", \"ask him "
            "to…\") that the original has. Change nothing else: same numbers, same don't/not, same names "
            "and medicines. If the recent messages do not make it clear, reply with the translation "
            "unchanged. Reply with the English text only.")},
        {"role": "user", "content": (
            f"Recent messages:\n{recent}\n\nNew message: {source_text}\nTranslation: {translated}\n"
            "Checked translation:")},
    ]
    try:
        r = client.chat(messages, model=MODEL, max_tokens=200, temperature=0.1)
    except SarvamError:
        return translated, 0.0, False
    out = (chat_text(r) or "").strip().splitlines()
    out = next((l.strip().strip('"“”') for l in out if l.strip()), "")
    if out.lower().startswith("checked translation:"):
        out = out.split(":", 1)[1].strip()
    if not out or out == translated:
        return translated, r.inr, False
    lost = [f for f in check_preserved(translated, out, lang="en", protected_terms=names) if f.severity == "error"]
    if lost:
        return translated, r.inr, False
    return out, r.inr, True
