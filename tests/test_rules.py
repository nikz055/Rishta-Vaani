"""Offline tests for the rules-first respect, kinship and meaning checks."""

import json

import pytest

from rishta.languages import LANGUAGES
from rishta.rules.check import (
    CONCEPTS,
    CONFIDENCE,
    LANGS,
    RULES_DIR,
    SEVERITY,
    check_kinship,
    check_preserved,
    check_respect,
    lang_code,
    load_rules,
    normalize,
    review_list,
    tokenize,
)

BLOCKING = {"error", "warning"}


def kinds(findings, blocking_only=False):
    return {f.kind for f in findings if not blocking_only or f.severity in BLOCKING}


def blocking(findings):
    return [f for f in findings if f.severity in BLOCKING]


# ------------------------------------------------------------ rule files

ENTRY_SECTIONS = ("pronouns", "verb_forms", "address_words", "stiff_words", "kinship",
                  "negation", "number_words", "number_suffixes", "health", "actions")


def test_a_rule_file_for_every_app_language():
    app = {lang_code(c) for c in LANGUAGES} - {"en"}
    assert app == set(LANGS)
    for code in LANGS + ("en",):
        assert (RULES_DIR / f"{code}.json").is_file()


@pytest.mark.parametrize("code", LANGS + ("en",))
def test_rule_file_shape(code):
    data = json.loads((RULES_DIR / f"{code}.json").read_text(encoding="utf-8"))
    assert data["language"] == code
    assert data["verified_by_native_speaker"] is False
    for section in ENTRY_SECTIONS:
        for e in data.get(section, []):
            assert e.get("confidence") in CONFIDENCE, (section, e)
            forms = e.get("forms") or [e.get("form")]
            assert forms and all(f and normalize(f) for f in forms), (section, e)
            if "severity" in e:
                assert e["severity"] in SEVERITY, e
            if section in ("pronouns", "verb_forms"):
                assert e["register"] in ("intimate", "familiar", "respectful"), e
            if section == "kinship":
                assert e["concept"] in CONCEPTS, e
                if code != "en":
                    assert "english" in e and "translit" in e, e
    for e in data.get("vocative_gender", []):
        assert e.get("confidence") in CONFIDENCE, e
        assert normalize(e["female"]) and normalize(e["male"]) and e["female"] != e["male"], e
        assert set(e.get("fix_for", ("female", "male"))) <= {"female", "male"}, e


@pytest.mark.parametrize("code", LANGS)
def test_informal_and_respectful_forms_do_not_overlap(code):
    data = load_rules(code)
    by_register = {"informal": set(), "respectful": set()}
    for e in data["pronouns"] + data.get("verb_forms", []):
        key = "respectful" if e["register"] == "respectful" else "informal"
        by_register[key] |= {normalize(f) for f in e["forms"]}
    assert not by_register["informal"] & by_register["respectful"]


def test_review_list_puts_least_sure_first():
    rows = review_list("hi")
    assert rows and rows[0][1] == "low"
    assert all(r[1] in ("low", "medium") for r in rows)


# ------------------------------------------------------------ words

def test_tokenize_keeps_vowel_signs_and_viramas_inside_words():
    assert [t.text for t in tokenize("नानी, आपने खाना खा लिया?")] == ["नानी", "आपने", "खाना", "खा", "लिया"]
    assert [t.text for t in tokenize("சாப்பிட்டீங்களா? வாங்க.")] == ["சாப்பிட்டீங்களா", "வாங்க"]
    assert [t.norm for t in tokenize("Nani's, don't")] == ["nani", "don't"]


def test_normalize_folds_spelling_variants():
    assert normalize("माँ") == normalize("मां")
    assert normalize("बेवकूफ़") == normalize("बेवकूफ")
    assert normalize("ਤੂੰ") == normalize("ਤੂਂ")
    assert normalize("അവന്\u200d") == normalize("അവൻ")  # old chillu spelling


# ------------------------------------------------------------ respect: each language

# (lang, respectful text that must pass, informal text that must be flagged)
EXAMPLES = [
    ("hi", "नानी, आपने खाना खा लिया? आप आराम कीजिए।", "नानी, तूने खाना खाया?"),
    ("bn", "দিদা, আপনি খেয়েছেন? একটু বসুন।", "দিদা, তুই খেয়েছিস?"),
    ("ta", "பாட்டி, நீங்க சாப்பிட்டீங்களா? வாங்க.", "பாட்டி, நீ சாப்பிட்டியா?"),
    ("te", "అమ్మమ్మా, మీరు భోజనం చేశారా? రండి.", "అమ్మమ్మా, నువ్వు తిన్నావా?"),
    ("kn", "ಅಜ್ಜಿ, ನೀವು ಊಟ ಮಾಡಿದ್ರಾ? ಬನ್ನಿ.", "ಅಜ್ಜಿ, ನೀನು ಊಟ ಮಾಡಿದ್ಯಾ?"),
    ("ml", "അമ്മൂമ്മേ, കഴിച്ചോ? ഇവിടെ ഇരിക്കൂ.", "എടീ, നീ കഴിച്ചോ?"),
    ("mr", "आजी, तुम्ही जेवलात का? बसा.", "आजी, तू जेवलीस का?"),
    ("gu", "બા, તમે જમ્યા? બેસો.", "બા, તું જમી?"),
    ("pa", "ਨਾਨੀ ਜੀ, ਤੁਸੀਂ ਖਾਣਾ ਖਾ ਲਿਆ? ਬੈਠੋ.", "ਨਾਨੀ, ਤੂੰ ਖਾਣਾ ਖਾ ਲਿਆ?"),
    ("od", "ଜେଜେମା, ଆପଣ ଖାଇଲେଣି? ବସନ୍ତୁ।", "ଜେଜେମା, ତୁ ଖାଇଲୁ?"),
]


@pytest.mark.parametrize("lang,good,bad", EXAMPLES)
def test_respectful_passes_and_informal_is_flagged(lang, good, bad):
    assert blocking(check_respect(good, f"{lang}-IN", "to_elder")) == []
    flagged = blocking(check_respect(bad, f"{lang}-IN", "to_elder"))
    assert flagged
    assert "informal_pronoun" in kinds(flagged) or "rude_address" in kinds(flagged)
    f = flagged[0]
    assert f.why and f.suggestion and f.confidence in CONFIDENCE
    assert bad[f.start:f.end] == f.found


@pytest.mark.parametrize("lang,good,bad", EXAMPLES)
def test_informal_forms_are_fine_from_an_elder_to_a_child(lang, good, bad):
    assert "informal_pronoun" not in kinds(check_respect(bad, lang, "to_younger"))


# ------------------------------------------------------------ respect: Hindi in depth

def test_hindi_natural_respect_is_not_flagged_and_stiff_is_only_a_note():
    assert check_respect("नानी, आपने खाना खा लिया?", "hi", "to_elder") == []
    stiff = check_respect("नानी जी, क्या आपने भोजन ग्रहण कर लिया है?", "hi", "to_elder")
    assert {f.found for f in stiff} == {"भोजन", "ग्रहण"}
    assert all(f.kind == "stiff" and f.severity == "info" for f in stiff)


def test_hindi_tu_is_an_error_and_tum_a_warning():
    tu = check_respect("तू कब आएगा?", "hi", "to_elder")
    tum = check_respect("तुम कब आओगे?", "hi", "to_elder")
    assert [(f.kind, f.severity) for f in tu] == [("informal_pronoun", "error")]
    assert {(f.kind, f.severity) for f in tum} == {("informal_pronoun", "warning"), ("informal_verb", "warning")}


def test_hindi_aap_with_tum_verb_is_mixed_register():
    found = check_respect("नानी, आप खाना खाओ।", "hi", "to_elder")
    assert {"mixed_register", "informal_verb"} <= kinds(found)


def test_hindi_rude_and_familiar_address():
    found = check_respect("अबे यार, खाना खाया?", "hi", "to_elder")
    assert [(f.found, f.severity) for f in found if f.kind == "rude_address"] == [("अबे", "error"), ("यार", "warning")]


def test_hindi_postposition_lie_is_not_a_respectful_verb():
    # लिए ends like कीजिए but is "for": no mixed-register false alarm
    found = check_respect("यह तुम्हारे लिए है", "hi", "to_elder")
    assert kinds(found) == {"informal_pronoun"}
    assert check_respect("यह आपके लिए है, आपको चाहिए", "hi", "to_elder") == []


def test_hindi_no_false_hits_from_substrings():
    # तूफ़ान starts with तू, आपत्ति with आप, तुमुल with तुम
    assert check_respect("आज तूफ़ान आया, आपत्ति हुई, तुमुल शोर था", "hi", "to_elder") == []


def test_hindi_elder_to_child_keeps_warmth():
    assert check_respect("बेटा, तुमने खाना खाया? जल्दी घर आओ।", "hi", "to_younger") == []
    cold = check_respect("आदरणीय, आप भोजन ग्रहण कीजिए।", "hi", "to_younger")
    assert kinds(cold) == {"cold"}


# ------------------------------------------------------------ respect: other languages

def test_no_false_hits_inside_longer_words_in_other_scripts():
    assert check_respect("ನಿನ್ನೆ ನೀವು ಬಂದಿರಿ", "kn", "to_elder") == []          # ನಿನ್ನೆ = yesterday
    assert check_respect("నీరు తాగండి", "te", "to_elder") == []                # నీరు = water
    assert check_respect("आजी, तूप घ्या", "mr", "to_elder") == []              # तूप = ghee
    assert check_respect("நீலம் அழகு", "ta", "to_elder") == []                 # நீலம் = blue
    assert check_respect("ଆପଣ ଆସନ୍ତୁ କିନ୍ତୁ ବସନ୍ତୁ", "od", "to_elder") == []    # କିନ୍ତୁ = but


def test_bengali_tumi_is_only_a_note():
    found = check_respect("দিদা, তুমি খেয়েছ?", "bn", "to_elder")
    assert found and all(f.severity == "info" for f in found)


def test_malayalam_prefers_kin_word_over_pronoun():
    assert blocking(check_respect("അമ്മൂമ്മ കഴിച്ചോ?", "ml", "to_elder")) == []
    assert kinds(check_respect("താങ്കൾ കഴിച്ചോ?", "ml", "to_elder")) == {"stiff"}


def test_english_is_not_checked_for_register():
    assert check_respect("Hey, did you eat?", "en-IN", "to_elder") == []


def test_bad_direction_and_language_raise():
    with pytest.raises(ValueError):
        check_respect("x", "hi", "sideways")
    with pytest.raises(ValueError):
        check_respect("x", "fr", "to_elder")


# ------------------------------------------------------------ the two real failures

def test_real_failure_nani_lost_in_english():
    missing = check_kinship("नानी, आपने खाना खा लिया?", "Grandma, did you eat?", "hi-IN", "en-IN", [])
    assert len(missing) == 1
    f = missing[0]
    assert f.kind == "missing_kin" and f.found == "नानी"
    assert "Nani" in f.suggestion and "Grandma" in f.suggestion
    assert check_kinship("नानी, आपने खाना खा लिया?", "Nani, did you eat?", "hi-IN", "en-IN", []) == []
    assert check_kinship("नानीजी, आपने खाना खा लिया?", "Naniji, did you eat?", "hi", "en") == []


def test_real_failure_tamil_dey_mixed_with_vaanga():
    source = "Did you eat, beta? Come home soon."
    tamil = "டேய், சாப்பிட்டியா? சீக்கிரம் வீட்டுக்கு வாங்க."

    to_child = check_respect(tamil, "ta-IN", "to_younger")
    assert {"harsh_address", "mixed_register"} <= kinds(to_child)
    assert any(f.found == "டேய்" for f in to_child)

    to_elder = check_respect(tamil, "ta-IN", "to_elder")
    assert {"rude_address", "informal_verb", "mixed_register"} <= kinds(to_elder)

    missing = check_kinship(source, tamil, "en-IN", "ta-IN", [])
    assert [f.found for f in missing] == ["beta"]
    assert "கண்ணா" in missing[0].suggestion

    fixed = "கண்ணா, சாப்பிட்டியா? சீக்கிரம் வீட்டுக்கு வா."
    assert check_respect(fixed, "ta", "to_younger") == []
    assert check_kinship(source, fixed, "en", "ta") == []


# ------------------------------------------------------------ kinship

def test_pet_names_survive_into_english():
    assert [f.found for f in check_kinship("बेटा, खाना खाया?", "Son, did you eat?", "hi", "en")] == ["बेटा"]
    assert check_kinship("बेटा, खाना खाया?", "Beta, did you eat?", "hi", "en") == []


def test_mother_and_father_may_use_the_english_word():
    assert check_kinship("तुम्हारी मां कैसी है?", "How is your mom?", "hi", "en") == []


def test_wrong_grandmother_is_flagged_between_languages():
    assert check_kinship("नानी, आइए", "दादी, आइए", "hi", "hi") != []
    assert check_kinship("नानी, आइए", "பாட்டி, வாங்க", "hi", "ta") == []  # Tamil has one word for both
    assert check_kinship("பாட்டி, வாங்க", "दादी, आइए", "ta", "hi") == []


def test_english_grandma_needs_a_grandmother_word():
    assert check_kinship("Grandma, did you eat?", "आपने खाना खाया?", "en", "hi")[0].found == "Grandma"
    assert check_kinship("Grandma, did you eat?", "नानी, आपने खाना खाया?", "en", "hi") == []


def test_longest_kin_word_wins():
    # అమ్మమ్మ (grandmother) is not read as అమ్మ (mother)
    assert check_kinship("అమ్మమ్మా, రండి", "Ammamma, come", "te", "en") == []
    missing = check_kinship("అమ్మమ్మా, రండి", "Amma, come", "te", "en")
    assert [f.found for f in missing] == ["అమ్మమ్మా"]


def test_kinship_no_false_hits_from_lookalike_words():
    assert check_kinship("ಮಾವಿನಹಣ್ಣು ತಿನ್ನಿ", "Eat the mango", "kn", "en") == []    # mango, not uncle
    assert check_kinship("பாட்டில் எடுங்க", "Take the bottle", "ta", "en") == []    # bottle, not grandmother
    assert check_kinship("আমি মাছ খাই", "I eat fish", "bn", "en") == []            # fish, not mother
    assert check_kinship("आजीवन साथ", "Together for life", "mr", "en") == []         # lifelong, not grandmother


def test_kin_words_with_case_endings_in_agglutinative_languages():
    assert check_kinship("பாட்டிக்கு சொல்லுங்க", "Tell Paati", "ta", "en") == []
    assert check_kinship("आजीला सांगा", "Tell Aaji", "mr", "en") == []


def test_profile_names_must_survive():
    terms = [{"term": "Annu", "forms": ["Annu", "अन्नू"]}, "Chintu"]
    missing = check_kinship("अन्नू, खाना खाया?", "Did you eat?", "hi", "en", terms)
    assert [(f.kind, f.found) for f in missing] == [("missing_name", "Annu")]
    assert check_kinship("अन्नू, खाना खाया?", "Annu, did you eat?", "hi", "en", terms) == []
    assert check_kinship("Annu, come home", "ಅನ್ನುಗೆ ಹೇಳಿ", "en", "kn", [{"term": "Annu", "forms": ["ಅನ್ನು"]}]) == []


# ------------------------------------------------------------ preserved

def test_number_change_is_caught_in_any_script():
    found = check_preserved("रात को 2 गोली लेना", "रात को 3 गोली लीजिए")
    assert kinds(found) == {"number_changed"}
    assert check_preserved("रात को २ गोली लेना", "रात को 2 गोली लीजिए") == []      # Devanagari digit
    assert kinds(check_preserved("दो गोली लेना", "तीन गोली लीजिए", lang="hi")) == {"number_changed"}
    assert check_preserved("5:30 बजे, 1,000 रुपये", "5:30 बजे, 1000 रुपये") == []


def test_hindi_do_as_give_is_not_a_number():
    assert check_preserved("पानी दे दो", "पानी दे दीजिए", lang="hi") == []
    assert check_preserved("मुझे दो गोलियाँ दे दो", "मुझे दो गोलियाँ दे दीजिए", lang="hi") == []


def test_negation_change_is_caught():
    assert kinds(check_preserved("दवा मत भूलो", "दवा भूलिए", lang="hi")) == {"negation_changed"}
    assert check_preserved("दवा मत भूलो", "दवा मत भूलिए", lang="hi") == []
    assert kinds(check_preserved("Don't take two tablets.", "Take two tablets.")) == {"negation_changed"}
    assert check_preserved("Don't take two tablets.", "Please do not take two tablets.") == []
    # Tamil: the to-you and the to-elder "don't" both count
    assert check_preserved("சாப்பிடாதே", "சாப்பிடாதீங்க", lang="ta") == []
    assert kinds(check_preserved("நான் வரவில்லை", "நான் வந்தேன்", lang="ta")) == {"negation_changed"}


def test_names_and_medicines_are_preserved():
    assert check_preserved("Metformin की 2 गोली लेना", "Metformin की 2 गोली लीजिए") == []
    changed = check_preserved("Metformin की 2 गोली लेना", "Metoprolol की 2 गोली लीजिए")
    assert {f.found for f in changed if f.kind == "name_changed"} == {"metformin", "metoprolol"}
    lost = check_preserved("आशा को फ़ोन करना", "फ़ोन कीजिए", protected_terms=["आशा"])
    assert [(f.kind, f.found, f.severity) for f in lost] == [("name_changed", "आशा", "error")]
    assert check_preserved("Tell Asha to call.", "Please tell Asha to call.") == []
    assert kinds(check_preserved("Tell Asha to call.", "Tell her to call.")) == {"name_changed"}


def test_politeness_rewrite_keeps_meaning():
    before = "बेटा नहीं, नानी तुम दो गोली मत भूलना, रात 9 बजे Crocin लेना।"
    after = "नानी, आप दो गोली मत भूलिए, रात 9 बजे Crocin लीजिए। बेटा नहीं।"
    assert check_preserved(before, after, lang="hi") == []
    assert kinds(check_respect(after, "hi", "to_elder"), blocking_only=True) == set()
