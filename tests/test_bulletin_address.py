"""Nani's daily news calls her what the family calls her, not the model's own word."""

from rishta.bulletin import keep_family_word
from rishta.message import Member

NANI = Member(id="n", name="Meena", gender="female", generation=0, lang="hi-IN", address_as="Nani")


def test_dadi_maa_becomes_nani():
    items = [{"who": "Ananya", "kind": "text", "text": "मैं ठीक हूँ।"}]
    out = keep_family_word(NANI, items, "दादी माँ, अनन्या ने कहा कि वह ठीक है।")
    assert out.startswith("नानी,") and "दादी" not in out


def test_word_the_family_said_is_kept():
    items = [{"who": "Ananya", "kind": "text", "text": "आज दादी से भी बात हुई।"}]
    text = "नानी, अनन्या ने कहा कि आज दादी से भी बात हुई।"
    assert keep_family_word(NANI, items, text) == text


def test_grandfather_words_untouched_for_nani():
    items = [{"who": "Ravi", "kind": "text", "text": "ठीक हूँ"}]
    assert "नाना" in keep_family_word(NANI, items, "नानी, नाना जी को प्रणाम कहिए।")


def test_other_languages_and_names_unchanged():
    ta = Member(id="t", name="Kamala", gender="female", generation=0, lang="ta-IN", address_as="Paati")
    assert keep_family_word(ta, [], "பாட்டி, வணக்கம்") == "பாட்டி, வணக்கம்"
    named = Member(id="m", name="Meena", gender="female", generation=0, lang="hi-IN")
    assert keep_family_word(named, [], "दादी माँ, नमस्ते") == "दादी माँ, नमस्ते"
