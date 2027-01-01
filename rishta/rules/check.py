"""Rules-first checks for one translated turn: respect, kinship and meaning.

Pure functions over text and the JSON rule files in this folder. No network,
no model calls, no web code.

    check_respect(text, lang, direction)
        Flags disrespectful or relationship-breaking wording in `text`, which is
        in `lang`. direction is "to_elder" (a grandchild's words translated for a
        grandparent) or "to_younger" (an elder's words for a child).

    check_kinship(source_text, translated_text, source_lang, target_lang, profile_terms)
        Kin words, pet names and profile names that were in the source but did
        not survive into the translation.

    check_preserved(before, after)
        Compares two translations of the same turn (for example before and after
        a politeness rewrite) and reports changed numbers, negation and names.

Every result is a list of Finding. Severity: "error" means very likely wrong for
this relationship, "warning" means probably wrong, "info" is a style note that
should not by itself trigger a rewrite.

Matching is done on whole words. Indic words are runs of letters plus their
combining vowel signs, viramas and joiners, so "तुम" never matches inside
"तुमुल" and "ನಿನ್ನ" (your) never matches "ನಿನ್ನೆ" (yesterday).
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

RULES_DIR = Path(__file__).resolve().parent
LANGS = ("hi", "bn", "ta", "te", "kn", "ml", "mr", "gu", "pa", "od")
DIRECTIONS = ("to_elder", "to_younger")
CONFIDENCE = ("high", "medium", "low")
SEVERITY = ("error", "warning", "info")
_ALIASES = {"or": "od"}

# Each specific kin concept and the broader one it belongs to. A translation
# keeps a kin word if it uses the same concept, its broader one, or (for a
# broad source word) any narrower one: Tamil பாட்டி (grandmother) may become
# Hindi नानी or दादी, but नानी must not become दादी.
_PARENT = {
    "grandmother_maternal": "grandmother",
    "grandmother_paternal": "grandmother",
    "grandfather_maternal": "grandfather",
    "grandfather_paternal": "grandfather",
    "aunt_mothers_sister": "aunt",
    "aunt_fathers_sister": "aunt",
    "aunt_fathers_brothers_wife": "aunt",
    "aunt_mothers_brothers_wife": "aunt",
    "uncle_mothers_brother": "uncle",
    "uncle_fathers_brother": "uncle",
    "uncle_mothers_sisters_husband": "uncle",
    "uncle_fathers_sisters_husband": "uncle",
    "grandson": "grandchild",
    "granddaughter": "grandchild",
}
CONCEPTS = frozenset(_PARENT) | frozenset(_PARENT.values()) | {"mother", "father", "brother", "sister", "daughter_in_law", "son_in_law", "child_endearment"}

_LABELS = {
    "grandmother_maternal": "maternal grandmother",
    "grandmother_paternal": "paternal grandmother",
    "grandfather_maternal": "maternal grandfather",
    "grandfather_paternal": "paternal grandfather",
    "aunt_mothers_sister": "aunt, mother's sister",
    "aunt_fathers_sister": "aunt, father's sister",
    "aunt_fathers_brothers_wife": "aunt, father's brother's wife",
    "aunt_mothers_brothers_wife": "aunt, mother's brother's wife",
    "uncle_mothers_brother": "uncle, mother's brother",
    "uncle_fathers_brother": "uncle, father's brother",
    "uncle_mothers_sisters_husband": "uncle, mother's sister's husband",
    "uncle_fathers_sisters_husband": "uncle, father's sister's husband",
    "child_endearment": "pet name for a child",
}


@dataclass(frozen=True)
class Finding:
    kind: str
    found: str
    why: str
    suggestion: str
    severity: str = "warning"
    confidence: str = "medium"
    start: int | None = None
    end: int | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def lang_code(lang: str) -> str:
    """'hi-IN', 'hi' or 'HI' -> 'hi'. English is 'en'. Raises on anything else."""
    base = lang.strip().lower().replace("_", "-").split("-")[0]
    base = _ALIASES.get(base, base)
    if base not in LANGS and base != "en":
        raise ValueError(f"no rules for language: {lang}")
    return base


# ---------------------------------------------------------------- words

_JOINERS = frozenset("\u200c\u200d")
_NUKTAS = frozenset("\u093c\u09bc\u0a3c\u0abc\u0b3c\u0c3c\u0cbc")
_FOLD = {
    "\u0901": "\u0902",  # Devanagari chandrabindu -> anusvara: माँ and मां match
    "\u0a70": "\u0a02",  # Gurmukhi tippi -> bindi
    "\u2019": "'",
}
_CHILLU = {  # old Malayalam chillu spelling (consonant + virama + ZWJ) -> atomic chillu
    "\u0d23\u0d4d\u200d": "\u0d7a",
    "\u0d28\u0d4d\u200d": "\u0d7b",
    "\u0d30\u0d4d\u200d": "\u0d7c",
    "\u0d32\u0d4d\u200d": "\u0d7d",
    "\u0d33\u0d4d\u200d": "\u0d7e",
    "\u0d15\u0d4d\u200d": "\u0d7f",
}
_CLAUSE_END = frozenset(".!?,;:।॥\n")


def normalize(word: str) -> str:
    """The form used for matching: NFC, no nukta or joiners, folded case."""
    w = unicodedata.normalize("NFC", word)
    for old, new in _CHILLU.items():
        w = w.replace(old, new)
    w = "".join(_FOLD.get(c, c) for c in w if c not in _NUKTAS and c not in _JOINERS)
    w = w.casefold()
    if w.endswith("'s") and len(w) > 2:
        w = w[:-2]
    return w


@dataclass(frozen=True)
class Token:
    text: str
    norm: str
    start: int
    end: int


def _is_word_char(c: str) -> bool:
    return c in _JOINERS or unicodedata.category(c)[0] in "LMN"


def tokenize(text: str) -> list[Token]:
    """Whole words with their spans. Vowel signs, viramas and joiners stay inside
    the word; an apostrophe stays inside a Latin word (don't, Nani's)."""
    text = unicodedata.normalize("NFC", text)
    out, i, n = [], 0, len(text)
    while i < n:
        if not _is_word_char(text[i]):
            i += 1
            continue
        j = i
        while j < n and (
            _is_word_char(text[j])
            or (text[j] in "'\u2019" and j > i and j + 1 < n and text[j + 1].isalpha())
        ):
            j += 1
        out.append(Token(text[i:j], normalize(text[i:j]), i, j))
        i = j
    return out


def _is_mark(c: str) -> bool:
    return unicodedata.category(c)[0] == "M"


def _is_virama(c: str) -> bool:
    return unicodedata.name(c, "").endswith("VIRAMA")


def _is_latin_word(word: str) -> bool:
    letters = [c for c in word if c.isalpha()]
    return bool(letters) and all(unicodedata.name(c, "").startswith("LATIN") for c in letters)


# ---------------------------------------------------------------- rules


@dataclass(frozen=True)
class _Pattern:
    seqs: tuple  # each form as a tuple of normalized words
    mode: str  # word | prefix | suffix
    entry: dict
    except_words: frozenset = frozenset()
    except_endings: tuple = ()
    except_prefixes: tuple = ()
    min_stem: int = 1
    concepts: frozenset = frozenset()


@dataclass(frozen=True)
class _Lang:
    code: str
    data: dict
    clitics: tuple
    vocatives: tuple
    pronouns: tuple
    verbs: tuple
    address: tuple
    stiff: tuple
    kinship: tuple
    negation: tuple
    numbers: tuple  # (pattern, value)
    number_suffixes: tuple


def _forms(entry: dict) -> list[str]:
    return list(entry.get("forms") or [entry["form"]])


def _compile(entry: dict, mode: str, concepts: frozenset = frozenset()) -> _Pattern:
    seqs = []
    for form in _forms(entry):
        words = tuple(t.norm for t in tokenize(form))
        if words:
            seqs.append(words)
    return _Pattern(
        seqs=tuple(seqs),
        mode=entry.get("match", mode),
        entry=entry,
        except_words=frozenset(normalize(w) for w in entry.get("except", ())),
        except_endings=tuple(normalize(w) for w in entry.get("except_endings", ())),
        except_prefixes=tuple(normalize(w) for w in entry.get("except_prefixes", ())),
        min_stem=entry.get("min_stem", 1),
        concepts=concepts,
    )


def load_rules(lang: str) -> dict:
    """The raw rule file for a language, as a fresh dict."""
    return json.loads(_read(lang_code(lang)))


@lru_cache(maxsize=None)
def _read(code: str) -> str:
    return (RULES_DIR / f"{code}.json").read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def _load(code: str) -> _Lang:
    data = json.loads(_read(code))
    kin_mode = data.get("affix_mode", "word")
    kinship = [_compile(e, kin_mode, frozenset([e["concept"]])) for e in data.get("kinship", ())]
    if code == "en":  # English text may carry kin words from any of the languages
        for form, (concepts, conf) in _translit_index().items():
            kinship.append(_compile({"forms": [form], "confidence": conf}, "word", concepts))
    return _Lang(
        code=code,
        data=data,
        clitics=tuple(normalize(c) for c in data.get("clitics", ())),
        vocatives=tuple(normalize(v) for v in data.get("vocative_endings", ())),
        pronouns=tuple(_compile(e, "word") for e in data.get("pronouns", ())),
        verbs=tuple(_compile(e, "word") for e in data.get("verb_forms", ())),
        address=tuple(_compile(e, "word") for e in data.get("address_words", ())),
        stiff=tuple(_compile(e, "word") for e in data.get("stiff_words", ())),
        kinship=tuple(kinship),
        negation=tuple(_compile(e, "word") for e in data.get("negation", ())),
        numbers=tuple((_compile(e, "word"), e["value"]) for e in data.get("number_words", ())),
        number_suffixes=tuple(
            normalize(s) for e in data.get("number_suffixes", ()) for s in _forms(e)
        ),
    )


@lru_cache(maxsize=None)
def _translit_index() -> dict:
    """Romanised kin word (nani, beta, paati) -> (concepts it names in any of the
    languages, the best confidence among those entries)."""
    index: dict = {}
    for code in LANGS:
        for e in json.loads(_read(code)).get("kinship", ()):
            for t in e.get("translit", ()):
                concepts, confs = index.setdefault(normalize(t), (set(), []))
                concepts.add(e["concept"])
                confs.append(e["confidence"])
    return {k: (frozenset(c), min(f, key=CONFIDENCE.index)) for k, (c, f) in index.items()}


# ---------------------------------------------------------------- matching


def _word_ok(tok: str, form: str, pat: _Pattern, lang: _Lang, last: bool) -> bool:
    mode = pat.mode if last else "word"
    if last and (
        tok in pat.except_words
        or any(tok.startswith(p) for p in pat.except_prefixes)
        or any(tok.endswith(e) for e in pat.except_endings)
    ):
        return False
    if mode == "suffix":
        if not tok.endswith(form):
            return False
        stem = tok[: len(tok) - len(form)]
        # a suffix that starts with a consonant must not split a conjunct
        return len(stem) >= pat.min_stem and not (stem and _is_virama(stem[-1]))
    if tok == form or any(tok == form + c for c in lang.clitics):
        return True
    if mode == "prefix" and len(form) >= 3 and tok.startswith(form):
        rest = tok[len(form):]
        # a vowel sign right after the form changes its last syllable (ಮಾವ uncle,
        # ಮಾವು mango), unless it is a plain vocative ending (అమ్మమ్మా)
        return not _is_mark(rest[0]) or rest in lang.vocatives
    return False


def _seq_at(toks: list[Token], i: int, seq: tuple, pat: _Pattern, lang: _Lang) -> bool:
    return i + len(seq) <= len(toks) and all(
        _word_ok(toks[i + k].norm, form, pat, lang, k == len(seq) - 1) for k, form in enumerate(seq)
    )


def _find(toks: list[Token], pat: _Pattern, lang: _Lang):
    """Yield (first, end) token ranges where the pattern matches."""
    for i in range(len(toks)):
        for seq in pat.seqs:
            if _seq_at(toks, i, seq, pat, lang):
                yield i, i + len(seq)
                break


def _span(toks: list[Token], i: int, j: int) -> tuple[str, int, int]:
    return " ".join(t.text for t in toks[i:j]), toks[i].start, toks[j - 1].end


def _min_conf(*levels: str) -> str:
    return max(levels, key=CONFIDENCE.index) if levels else "medium"


# ---------------------------------------------------------------- respect


def check_respect(text: str, lang: str, direction: str = "to_elder") -> list[Finding]:
    """Wording in `text` that is disrespectful, too familiar, or too stiff for the
    relationship. English text is not checked for register and returns []."""
    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be one of {DIRECTIONS}, not {direction!r}")
    code = lang_code(lang)
    if code == "en":
        return []
    L = _load(code)
    advice = L.data.get("advice", {})
    toks = tokenize(text)
    findings: list[Finding] = []

    informal, respectful = [], []
    for kind, patterns in (("informal_pronoun", L.pronouns), ("informal_verb", L.verbs)):
        for pat in patterns:
            for i, j in _find(toks, pat, L):
                bucket = respectful if pat.entry["register"] == "respectful" else informal
                bucket.append((i, j, pat, kind))
    informal.sort(key=lambda x: x[0])
    taken = {k for i, j, _, _ in informal for k in range(i, j)}
    respectful = sorted((r for r in respectful if not taken & set(range(r[0], r[1]))), key=lambda x: x[0])

    if direction == "to_elder":
        seen = set()
        for i, j, pat, kind in informal:
            if (i, j) in seen:
                continue
            seen.add((i, j))
            e = pat.entry
            found, s, t = _span(toks, i, j)
            what = "form of 'you'" if kind == "informal_pronoun" else "verb form"
            why = f"'{found}' is the {e['register']} {what}, not the respectful one."
            if e.get("note"):
                why += " " + e["note"]
            hint = f"Use {e['suggest']}." if e.get("suggest") else ""
            findings.append(Finding(
                kind, found, why, (hint + " " + advice.get("informal", "")).strip(),
                e.get("severity", "warning"), e["confidence"], s, t,
            ))

    if informal and respectful:
        a, b = informal[0], respectful[0]
        fa, fb = _span(toks, a[0], a[1])[0], _span(toks, b[0], b[1])[0]
        pair = f"{fa} … {fb}" if a[0] < b[0] else f"{fb} … {fa}"
        findings.append(Finding(
            "mixed_register", pair,
            f"Familiar '{fa}' and respectful '{fb}' are mixed in one turn.",
            advice.get("mixed", "Use one register throughout."),
            "warning", _min_conf(a[2].entry["confidence"], b[2].entry["confidence"]),
            toks[min(a[0], b[0])].start, toks[max(a[1], b[1]) - 1].end,
        ))

    for pat in L.address:
        e = pat.entry
        for i, j in _find(toks, pat, L):
            found, s, t = _span(toks, i, j)
            if direction == "to_elder":
                why = f"'{found}' is rude or far too familiar toward an elder."
                if e.get("note"):
                    why += " " + e["note"]
                findings.append(Finding(
                    "rude_address", found, why,
                    e.get("suggest") or advice.get("rude_address", "Address them by the kin word."),
                    e.get("severity", "error"), e["confidence"], s, t,
                ))
            elif e.get("to_younger"):
                findings.append(Finding(
                    "harsh_address", found,
                    f"'{found}' sounds harsh, not warm, from an elder to a child.",
                    advice.get("harsh_address", "Use a pet name instead."),
                    "warning", e["confidence"], s, t,
                ))

    for pat in L.stiff:
        e = pat.entry
        for i, j in _find(toks, pat, L):
            found, s, t = _span(toks, i, j)
            if direction == "to_elder":
                kind, why = "stiff", f"'{found}' is correct but stiff for family talk."
            else:
                kind, why = "cold", f"'{found}' sounds formal and cold from an elder to a child."
            if e.get("note"):
                why += " " + e["note"]
            hint = f"Try {e['suggest']}." if e.get("suggest") else advice.get("stiff", "")
            findings.append(Finding(kind, found, why, hint, "info", e["confidence"], s, t))

    return sorted(findings, key=lambda f: (f.start if f.start is not None else -1, f.kind))


# ---------------------------------------------------------------- kinship


@dataclass(frozen=True)
class _Hit:
    concepts: frozenset
    text: str
    norm: str
    start: int
    end: int
    confidence: str


def _kin_hits(text: str, code: str) -> list[_Hit]:
    """Kin words in `text`, longest match first: అమ్మమ్మ (grandmother) is not
    also read as అమ్మ (mother)."""
    L = _load(code)
    toks = tokenize(text)
    hits, i = [], 0
    while i < len(toks):
        best, best_len, best_end, confs = frozenset(), 0, i, []
        for pat in L.kinship:
            for seq in pat.seqs:
                if not _seq_at(toks, i, seq, pat, L):
                    continue
                size = sum(len(f) for f in seq)
                if size > best_len:
                    best, best_len, best_end, confs = pat.concepts, size, i + len(seq), [pat.entry["confidence"]]
                elif size == best_len:
                    best = best | pat.concepts
                    confs.append(pat.entry["confidence"])
        if best_len:
            found, s, t = _span(toks, i, best_end)
            norm = " ".join(x.norm for x in toks[i:best_end])
            hits.append(_Hit(best, found, norm, s, t, min(confs, key=CONFIDENCE.index)))
            i = best_end
        else:
            i += 1
    return hits


def _accept(concepts: frozenset) -> set:
    out = set()
    for c in concepts:
        out.add(c)
        if c in _PARENT:
            out.add(_PARENT[c])
        out |= {k for k, v in _PARENT.items() if v == c}
    return out


def _phrase_at(toks: list[Token], phrase: str, lang: _Lang, mode: str) -> str | None:
    """The text where `phrase` first occurs as whole words, or None."""
    pat = _compile({"forms": [phrase], "confidence": "high"}, mode)
    hit = next(_find(toks, pat, lang), None)
    return _span(toks, *hit)[0] if hit else None


def _has_phrase(toks: list[Token], phrase: str, lang: _Lang, mode: str) -> bool:
    return _phrase_at(toks, phrase, lang, mode) is not None


def _label(concepts: frozenset) -> str:
    return " or ".join(sorted(_LABELS.get(c, c) for c in concepts))


def _name_mode(form: str, lang: _Lang) -> str:
    if _is_latin_word(form):
        return "word"
    return "prefix" if lang.data.get("affix_mode") == "prefix" else "word"


def _term_forms(term) -> tuple[str, list[str]]:
    if isinstance(term, str):
        return term, [term]
    forms = list(term.get("forms") or [])
    name = term.get("term") or (forms[0] if forms else "")
    if name and name not in forms:
        forms.insert(0, name)
    return name, forms


def check_kinship(
    source_text: str,
    translated_text: str,
    source_lang: str,
    target_lang: str,
    profile_terms=None,
) -> list[Finding]:
    """Kin words, pet names and profile names in the source that the translation
    dropped or replaced.

    Into English the word itself must survive: नानी becomes "Nani", not
    "Grandma" (which loses whose mother she is), and बेटा stays "beta". Only
    mother, father and grandchild words may become their English gloss. Between
    Indian languages any word for the same relation counts.

    profile_terms: names and family words for this call. Each is a string, or a
    dict {"term": "Asha", "forms": ["Asha", "आशा"]} listing its spellings.
    """
    sl, tl = lang_code(source_lang), lang_code(target_lang)
    S, T = _load(sl), _load(tl)
    tgt_toks = tokenize(translated_text)
    findings: list[Finding] = []
    seen = set()

    if tl == "en" and sl != "en":
        for hit in _kin_hits(source_text, sl):
            if (hit.concepts, hit.norm) in seen:
                continue
            seen.add((hit.concepts, hit.norm))
            keep, gloss = [], []
            for pat in S.kinship:
                if pat.concepts & hit.concepts:
                    e = pat.entry
                    keep += e.get("translit", [])
                    gloss += e.get("english", [])
                    if e.get("english_ok"):
                        keep += e.get("english", [])
            if any(_has_phrase(tgt_toks, k, T, "word") for k in keep):
                continue
            instead = [w for w in (_phrase_at(tgt_toks, g, T, "word") for g in dict.fromkeys(gloss)) if w]
            word = keep[0].title() if keep else hit.text
            why = f"'{hit.text}' ({_label(hit.concepts)}) was said but is missing from the English."
            suggestion = f"Keep the word itself: '{word}'"
            if instead:
                why += f" '{instead[0]}' loses which relative this is and the warmth of the word."
                suggestion += f" instead of '{instead[0]}'"
            findings.append(Finding("missing_kin", hit.text, why, suggestion + ".", "warning",
                                    hit.confidence, hit.start, hit.end))
    else:
        tgt_concepts = set()
        for h in _kin_hits(translated_text, tl):
            tgt_concepts |= h.concepts
        for hit in _kin_hits(source_text, sl):
            ok = _accept(hit.concepts)
            if (hit.concepts, hit.norm) in seen or ok & tgt_concepts:
                continue
            seen.add((hit.concepts, hit.norm))
            exact = [_forms(p.entry)[0] for p in T.kinship if p.concepts & hit.concepts]
            close = [_forms(p.entry)[0] for p in T.kinship if p.concepts & ok]
            options = list(dict.fromkeys(exact or close))[:3]
            if "child_endearment" in hit.concepts and T.data.get("advice", {}).get("endearment"):
                suggestion = T.data["advice"]["endearment"]
            elif options:
                suggestion = "Use " + " or ".join(options) + "."
            else:
                suggestion = "Keep the relation word from the source."
            findings.append(Finding(
                "missing_kin", hit.text,
                f"'{hit.text}' ({_label(hit.concepts)}) was said but no matching word is in the translation.",
                suggestion, "warning", hit.confidence, hit.start, hit.end,
            ))

    src_toks = tokenize(source_text)
    for term in profile_terms or ():
        name, forms = _term_forms(term)
        if not forms or not any(_has_phrase(src_toks, f, S, _name_mode(f, S)) for f in forms):
            continue
        if any(_has_phrase(tgt_toks, f, T, _name_mode(f, T)) for f in forms):
            continue
        findings.append(Finding(
            "missing_name", name,
            f"'{name}' is in what was said but not in the translation.",
            f"Keep '{name}' as it is (spellings that count: {', '.join(forms)}).",
            "warning", "high",
        ))
    return findings


# ---------------------------------------------------------------- preserved

_NUMBER_RE = re.compile(r"\d+(?:,\d{2,3})*(?:\.\d+)?")


def _num_key(value) -> str:
    v = float(value)
    return str(int(v)) if v.is_integer() else repr(v)


def _numbers(text: str, langs: list[_Lang]) -> Counter:
    nfc = unicodedata.normalize("NFC", text)
    ascii_digits = "".join(
        str(unicodedata.decimal(c)) if unicodedata.decimal(c, None) is not None else c for c in nfc
    )
    out = Counter(_num_key(m.group().replace(",", "")) for m in _NUMBER_RE.finditer(ascii_digits))
    toks = tokenize(nfc)
    for idx, tok in enumerate(toks):
        if any(unicodedata.decimal(c, None) is not None for c in tok.norm):
            continue
        value = _number_word(toks, idx, nfc, langs)
        if value is not None:
            out[_num_key(value)] += 1
    return out


def _number_word(toks: list[Token], idx: int, text: str, langs: list[_Lang]):
    tok = toks[idx].norm
    for L in langs:
        candidates = {tok} | {tok[: -len(s)] for s in L.number_suffixes if tok.endswith(s) and len(tok) > len(s)}
        for pat, value in L.numbers:
            if not candidates & {seq[0] for seq in pat.seqs}:
                continue
            e = pat.entry
            if e.get("needs_next_word"):
                # Hindi दो is "two" before a noun but "give" at the end of a request
                if idx + 1 >= len(toks):
                    continue
                if any(c in _CLAUSE_END for c in text[toks[idx].end:toks[idx + 1].start]):
                    continue
                if toks[idx + 1].norm in {normalize(w) for w in e.get("not_before", ())}:
                    continue
            return value
    return None


def negation_at(toks: list[Token], langs: list[_Lang]) -> list[int]:
    """Where the negation words are ("मत", "don't"), as positions in `toks`."""
    return sorted({i for L in langs for pat in L.negation for i, _ in _find(toks, pat, L)})


def _negations(text: str, langs: list[_Lang]) -> tuple[int, list[str], list[str]]:
    toks = tokenize(text)
    hit, words, confs = set(), [], []
    for L in langs:
        for pat in L.negation:
            for i, _ in _find(toks, pat, L):
                if i not in hit:
                    hit.add(i)
                    words.append(toks[i].text)
                    confs.append(pat.entry["confidence"])
    return len(hit), words, confs


@lru_cache(maxsize=None)
def _not_names() -> frozenset:
    """Latin words that are never treated as names: kin words, English negation
    and number words."""
    en = _load("en")
    words = set(_translit_index()) | {"i", "ok", "okay"}
    for pat in en.kinship + en.negation + tuple(p for p, _ in en.numbers):
        words |= {s[0] for s in pat.seqs}
    return frozenset(words)


def _auto_names(text: str) -> Counter:
    """Words that look like names or medicine names: Latin-script words inside
    Indic text, or capitalised words inside English text that do not start a
    sentence."""
    nfc = unicodedata.normalize("NFC", text)
    toks = [t for t in tokenize(nfc) if any(c.isalpha() for c in t.text)]
    latin = sum(1 for t in toks if _is_latin_word(t.text))
    indic_text = len(toks) - latin > latin
    skip = _not_names()
    out = Counter()
    for tok in toks:
        if not _is_latin_word(tok.text) or tok.norm in skip or tok.norm.startswith("i'"):
            continue
        if indic_text:
            if len(tok.norm) >= 2:
                out[tok.norm] += 1
            continue
        before = nfc[:tok.start].rstrip(" \t\"'“‘(")
        if tok.text[0].isupper() and before and before[-1] not in ".!?।\n":
            out[tok.norm] += 1
    return out


def _term_count(text: str, forms: list[str], lang: _Lang) -> int:
    toks = tokenize(text)
    best = 0
    for f in forms:
        pat = _compile({"forms": [f], "confidence": "high"}, _name_mode(f, lang))
        best = max(best, sum(1 for _ in _find(toks, pat, lang)))
    return best


def check_preserved(before: str, after: str, lang: str | None = None, protected_terms=None) -> list[Finding]:
    """What changed in meaning between two translations of the same turn.

    Compares numbers (digits in any script and number words), negation words,
    and names: `protected_terms` (person and medicine names, as strings or
    {"term", "forms"} dicts) plus words that look like names. Pass `lang` to use
    only that language's word lists; by default every language's lists are used.
    """
    code = lang_code(lang) if lang else None
    langs = [_load(code)] if code else [_load(c) for c in LANGS]
    if code != "en":
        langs.append(_load("en"))
    findings: list[Finding] = []

    nb, na = _numbers(before, langs), _numbers(after, langs)
    if nb != na:
        lost, added = sorted((nb - na).elements()), sorted((na - nb).elements())
        parts = ([f"lost {', '.join(lost)}"] if lost else []) + ([f"added {', '.join(added)}"] if added else [])
        findings.append(Finding(
            "number_changed", "; ".join(parts),
            f"Numbers differ between the two versions: {'; '.join(parts)}.",
            "Keep every number exactly as in the first translation.", "error", "high",
        ))

    cb, wb, confb = _negations(before, langs)
    ca, wa, confa = _negations(after, langs)
    if cb != ca:
        findings.append(Finding(
            "negation_changed", f"{cb} → {ca}",
            f"Negation words: {cb} before ({', '.join(wb) or 'none'}), {ca} after "
            f"({', '.join(wa) or 'none'}). A 'do' may have become a 'don't', or the reverse.",
            "Keep every negation from the first translation.", "error",
            _min_conf(*(confb + confa)),
        ))

    named = set()
    for term in protected_terms or ():
        name, forms = _term_forms(term)
        named |= {normalize(f) for f in forms}
        b, a = _term_count(before, forms, langs[0]), _term_count(after, forms, langs[0])
        if b != a:
            findings.append(Finding(
                "name_changed", name, f"'{name}' appears {b} time(s) before and {a} after.",
                f"Keep '{name}' exactly as before.", "error" if a < b else "warning", "high",
            ))

    ab, aa = _auto_names(before), _auto_names(after)
    for word in sorted(set(ab) | set(aa)):
        if word in named or ab[word] == aa[word]:
            continue
        findings.append(Finding(
            "name_changed", word,
            f"'{word}' looks like a name and appears {ab[word]} time(s) before, {aa[word]} after.",
            f"Keep '{word}' exactly as before.", "error" if ab[word] > aa[word] else "warning", "medium",
        ))
    return findings


# ---------------------------------------------------------------- review


def review_list(lang: str, levels=("low", "medium")) -> list[tuple[str, str, list[str], str]]:
    """(section, confidence, forms, note) for the entries a native speaker should
    look at first, least sure first."""
    data = load_rules(lang)
    out = []
    for section in ("pronouns", "verb_forms", "address_words", "stiff_words", "kinship",
                    "negation", "number_words", "number_suffixes", "health", "vocative_gender"):
        for e in data.get(section, ()):
            if e.get("confidence") in levels:
                label = section + (f" ({e['concept']})" if "concept" in e else "")
                forms = [e["female"], e["male"]] if section == "vocative_gender" else _forms(e)
                out.append((label, e["confidence"], forms, e.get("note", "")))
    return sorted(out, key=lambda r: CONFIDENCE.index(r[1]), reverse=True)


def print_review(codes=()) -> None:
    """Print the entries to review first, per language (python -m rishta.rules hi)."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    for code in codes or LANGS:
        print(f"== {lang_code(code)}")
        for section, conf, forms, note in review_list(code):
            print(f"  [{conf}] {section}: {', '.join(forms)}" + (f"  ({note})" if note else ""))
