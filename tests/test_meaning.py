"""Meaning safety, offline: translations compared with what was said.

The canned translations below are the ones a live run returned on 25 Dec for the
family in tests/test_family.py (Meena "Nani", Ananya "Annu", Karthik).
"""

import pytest

from rishta import meaning
from rishta.message import _dedupe, process_message
from rishta.rules.check import LANGS, check_preserved, load_rules
from tests.test_family import client, members  # noqa: F401  (pytest fixture)

NANI_SAYS = "बेटा, पढ़ाई कैसी चल रही है? दवाई मत भूलना।"
NANI_PARTS = ("बेटा, पढ़ाई कैसी चल रही है?", "दवाई मत भूलना।")
ANANYA_SAYS = "Nani, did you eat? Come visit us soon."

# What Sarvam Translate returned live: the two sentences merged, the medicine gone,
# and the Tamil copy for a grandson calling him "daughter" (மகளே).
LIVE_EN = "Annu, how are you doing? Don't forget your studies."
LIVE_TA = "மகளே, எப்படி இருக்கிறாய்? உன் படிப்பை மறக்காதே."
LIVE_TA_NANI = "நானி, சாப்பிட்டீங்களா? சீக்கிரம் வந்து பாருங்க."

NAMES = ["Meena", "Ananya", "Annu", "Karthik"]


class Canned:
    """Stands in for client.translate: answers from a table keyed by
    (text, target, model family); records every call."""

    def __init__(self, client, table):
        self.real, self.table, self.calls = client.translate, table, []

    def __call__(self, text, source, target, **kw):
        model = "mayura" if kw.get("model", "").startswith("mayura") else "translate"
        self.calls.append((text, target, model))
        r = self.real(text, source, target, **kw)
        for key in ((text, target, model), (text, target)):
            if key in self.table:
                r.data["translated_text"] = self.table[key]
                break
        return r


def run(client, monkeypatch, sender, text, table):
    fam = members()
    canned = Canned(client, table)
    monkeypatch.setattr(client, "translate", canned)
    return process_message(client, fam[sender], fam, text=text), canned


def texts(notes):
    return [n["text"] for n in notes]


# ---- the comparison ------------------------------------------------------------


def test_lost_medicine_is_caught():
    en = meaning.compare(NANI_SAYS, LIVE_EN, "hi-IN", "en-IN", NAMES, ["Annu"])
    assert en.labels() == ["medicine"]
    ta = meaning.compare(NANI_SAYS, LIVE_TA, "hi-IN", "ta-IN", NAMES)
    assert ta.labels() == ["medicine"]  # மகளே still calls the child; its gender is fixed separately


def test_faithful_translations_pass():
    assert meaning.compare(NANI_SAYS, "Beta, how are your studies? Don't forget your medicine.",
                           "hi-IN", "en-IN", NAMES).ok
    assert meaning.compare(NANI_SAYS, "மகனே, படிப்பு எப்படி? மருந்தை மறக்காதே.", "hi-IN", "ta-IN", NAMES).ok


def test_lost_negation_and_numbers_are_caught():
    kinds = {l.kind for l in meaning.compare("दवाई मत भूलना, 2 गोली लेना।", "Forget the medicine, take a pill.",
                                              "hi-IN", "en-IN").losses}
    assert kinds == {"negation", "number"}


def test_names_and_kin_words_must_survive():
    lost = meaning.compare("अन्नू, नानी को फोन करना।", "Call Grandma.", "hi-IN", "en-IN", NAMES)
    assert lost.labels() == ["Annu"]  # Grandma keeps the relation; the relationship layer restores 'Nani'
    gone = meaning.compare(ANANYA_SAYS, "சாப்பிட்டீங்களா? சீக்கிரம் வந்து பாருங்க.", "en-IN", "ta-IN", NAMES)
    assert gone.labels() == ["Nani"]
    assert meaning.compare(ANANYA_SAYS, "பாட்டி, சாப்பிட்டீங்களா?", "en-IN", "ta-IN", NAMES).ok


@pytest.mark.parametrize("name,text", [
    ("Nani", "நானி, சாப்பிட்டீங்களா?"), ("Nani", "नानी, खाना खाया?"), ("Nani", "நானியை பாருங்க"),
    ("Annu", "அன்னு, எப்படி இருக்கே?"), ("Annu", "अन्नू, खाना खाया?"),
    ("Karthik", "கார்த்திக், சாப்பிட்டியா?"), ("Karthik", "कार्तिक, खाना खाया?"),
    ("Meena", "मीना जी"), ("Ananya", "அனன்யா வந்தாள்"),
])
def test_names_in_another_script_count_as_kept(name, text):
    assert meaning.spelled_in(name, text)


@pytest.mark.parametrize("name,text", [("Nani", "மகனே, எப்படி?"), ("Annu", "अनाज लाना"), ("Meena", "महीना")])
def test_other_words_are_not_mistaken_for_names(name, text):
    assert not meaning.spelled_in(name, text)


def test_every_language_has_health_words():
    for code in LANGS + ("en",):
        concepts = {e["concept"] for e in load_rules(code)["health"]}
        assert concepts == {"medicine", "doctor", "hospital", "pain", "fever"}, code
    assert meaning.health_concepts("அம்மா மருந்தை சாப்பிட்டாங்க", "ta-IN") == {"medicine"}
    assert meaning.health_concepts("BP की medicine ली?", "hi-IN") == {"medicine"}


# ---- kin word gender -----------------------------------------------------------


def test_kin_word_follows_the_listener():
    text, notes = meaning.fix_vocative_gender(LIVE_TA, "ta-IN", "male")
    assert text.startswith("மகனே,") and texts(notes) == ["'மகளே' → 'மகனே' (said to a grandson or boy)"]
    assert text.replace("மகனே", "மகளே") == LIVE_TA  # nothing else touched
    girl, _ = meaning.fix_vocative_gender("Son, take 2 tablets, not 3.", "en-IN", "female")
    assert girl == "Daughter, take 2 tablets, not 3."
    assert not [f for f in check_preserved("Son, take 2 tablets, not 3.", girl) if f.severity == "error"]
    same, none = meaning.fix_vocative_gender("बेटा, खाना खाया?", "hi-IN", "female")
    assert same == "बेटा, खाना खाया?" and not none  # beta is said lovingly to girls too
    boy, fixed = meaning.fix_vocative_gender("बेटी, खाना खाया?", "hi-IN", "male")
    assert boy == "बेटा, खाना खाया?" and fixed
    for about in ("My daughter called today.", "Annu is my daughter.", "உன் மகள் வந்தாள்."):
        lang = "ta-IN" if not about.isascii() else "en-IN"
        assert meaning.fix_vocative_gender(about, lang, "male") == (about, [])  # talked about, not called
    assert meaning.fix_vocative_gender("Eat well, daughter.", "en-IN", "male")[0] == "Eat well, son."


# ---- case 1: the medicine dropped by a merged translation ------------------------


def test_lost_medicine_is_recovered_sentence_by_sentence(client, monkeypatch):  # noqa: F811
    p, canned = run(client, monkeypatch, 0, NANI_SAYS, {
        (NANI_SAYS, "en-IN"): LIVE_EN,
        (NANI_SAYS, "ta-IN"): LIVE_TA,
        (NANI_PARTS[0], "en-IN"): "Son, how are your studies going?",
        (NANI_PARTS[1], "en-IN"): "Don't forget your medicine.",
        (NANI_PARTS[0], "ta-IN"): "மகளே, படிப்பு எப்படி போகுது?",
        (NANI_PARTS[1], "ta-IN"): "மருந்தை மறக்காதே.",
    })
    en, ta = p.deliveries["1"], p.deliveries["2"]
    assert en.text == "Annu, how are your studies going? Don't forget your medicine."
    assert "Translated again sentence by sentence to keep medicine" in texts(en.notes)
    assert ta.text == "மகனே, படிப்பு எப்படி போகுது? மருந்தை மறக்காதே."
    assert "'மகளே' → 'மகனே' (said to a grandson or boy)" in texts(ta.notes)
    assert not en.lost and not ta.lost
    assert not any(n["kind"] == "flag" for n in en.notes + ta.notes)
    assert ("दवाई मत भूलना।", "ta-IN", "mayura") not in canned.calls  # passed, so no second model
    assert all(model == "translate" for _, _, model in canned.calls)


def test_second_model_is_tried_when_splitting_does_not_help(client, monkeypatch):  # noqa: F811
    p, canned = run(client, monkeypatch, 0, NANI_SAYS, {
        (NANI_SAYS, "en-IN"): LIVE_EN, (NANI_SAYS, "ta-IN", "translate"): LIVE_TA,
        (NANI_PARTS[0], "en-IN"): "How are your studies?", (NANI_PARTS[1], "en-IN"): "Don't forget your medicine.",
        (NANI_PARTS[0], "ta-IN"): "படிப்பு எப்படி?", (NANI_PARTS[1], "ta-IN"): "மறக்காதே.",
        (NANI_SAYS, "ta-IN", "mayura"): "கண்ணா, படிப்பு எப்படி இருக்கு? மருந்து சாப்பிட மறக்காதே.",
    })
    ta = p.deliveries["2"]
    assert ta.text.startswith("கண்ணா") and "மருந்" in ta.text and not ta.lost
    assert "Translated again with a second model to keep medicine" in texts(ta.notes)
    assert (NANI_SAYS, "ta-IN", "mayura") in canned.calls
    assert not any(t == "en-IN" and m == "mayura" for _, t, m in canned.calls)  # English stays on Translate


def test_unrecoverable_loss_is_flagged_with_the_original_kept(client, monkeypatch):  # noqa: F811
    p, canned = run(client, monkeypatch, 0, NANI_SAYS, {
        (NANI_SAYS, "en-IN"): LIVE_EN, (NANI_SAYS, "ta-IN"): LIVE_TA,
        (NANI_PARTS[0], "en-IN"): "How are your studies?", (NANI_PARTS[1], "en-IN"): "Don't forget them.",
        (NANI_PARTS[0], "ta-IN"): "மகளே, படிப்பு எப்படி?", (NANI_PARTS[1], "ta-IN"): "மறக்காதே.",
        (NANI_SAYS, "ta-IN", "mayura"): "மகளே, படிப்பை மறக்காதே.",
    })
    en, ta = p.deliveries["1"], p.deliveries["2"]
    assert en.text == LIVE_EN  # nothing better came back: the first translation is delivered
    assert ta.text == LIVE_TA.replace("மகளே", "மகனே")
    for d in (en, ta):
        assert d.lost == ["medicine"]
        assert d.notes[0] == {"kind": "flag", "text": "May have lost: medicine. Check the original"}
    assert p.source_text == NANI_SAYS  # the original stays available to every listener
    assert len(canned.calls) == 2 + 2 * 2 + 1  # first try, two split retries, one second-model retry


# ---- case 3: no false alarm for a name kept in the listener's script -------------


def test_no_false_dropped_warning_for_tamil_nani(client, monkeypatch):  # noqa: F811
    p, _ = run(client, monkeypatch, 1, ANANYA_SAYS, {(ANANYA_SAYS, "ta-IN"): LIVE_TA_NANI})
    ta = p.deliveries["2"]
    assert ta.text == LIVE_TA_NANI
    assert not any(n["kind"] == "flag" for n in ta.notes) and not ta.lost


def test_a_really_dropped_nani_is_flagged_once(client, monkeypatch):  # noqa: F811
    p, _ = run(client, monkeypatch, 1, ANANYA_SAYS, {(ANANYA_SAYS, "ta-IN"): "சாப்பிட்டீங்களா? சீக்கிரம் வாங்க."})
    ta = p.deliveries["2"]
    assert texts(ta.notes).count("May have lost: Nani. Check the original") == 1
    assert not any("dropped" in t for t in texts(ta.notes))


def test_notes_are_deduplicated_and_warnings_kept():
    notes = [{"kind": "kept", "text": "Kept 'Nani'"}, {"kind": "kept", "text": "Kept  'Nani'"},
             *({"kind": "fixed", "text": f"fix {i}"} for i in range(5)),
             {"kind": "flag", "text": "May have lost: medicine. Check the original"}]
    out = _dedupe(notes)
    assert out[0]["kind"] == "flag" and len(out) == 4
    assert len(_dedupe(notes[:2])) == 1


def test_ek_as_a_is_not_a_lost_number():
    # "एक लड्डू" is "a laddoo": the word for one is also the indefinite article
    assert not meaning.compare("मुझे एक लड्डू दिया। 55 साल हो गए।",
                       "He gave me a laddoo. It's been 55 years.", "hi-IN", "en-IN").losses
    # a written 1 still has to come through
    assert [l.what for l in meaning.compare("रोज़ 1 गोली लेनी है।", "Take tablets every day.",
                                    "hi-IN", "en-IN").losses] == ["1"]


# ---- a sentence said twice, and family expressions ------------------------------


def test_repeated_sentence_is_translated_again(client, monkeypatch):  # noqa: F811
    said = "कैसे है बेटा? ठीक है?"
    p, _ = run(client, monkeypatch, 0, said, {
        (said, "en-IN"): "How are you son? How are you?",
        ("कैसे है बेटा?", "en-IN"): "How are you, son?",
        ("ठीक है?", "en-IN"): "Are you okay?",
    })
    assert p.deliveries["1"].text.endswith("Are you okay?")
    assert p.deliveries["1"].text.count("How are you") == 1


def test_repeats_only_when_the_speaker_did_not():
    from rishta.message import repeats
    assert repeats("कैसे है बेटा? ठीक है?", "How are you son? How are you?")
    assert not repeats("कैसे है बेटा? ठीक है?", "How are you son? Okay?")
    assert not repeats("हाँ। हाँ।", "Yes. Yes.")


def test_shabash_is_sent_as_well_done(client, monkeypatch):  # noqa: F811
    p, canned = run(client, monkeypatch, 0, "अनन्या को कहना शाबाश।", {})
    assert canned.calls[0][0] == "अनन्या को कहना well done।"
    from rishta.context import keep_dishes
    assert keep_dishes("शाबाश!", "hi-IN", "ta-IN") == "शाबाश!"  # only on the way into English


# ---- relatives' names and family foods (27 Dec) ------------------------------

def test_a_name_before_a_kin_word_must_survive():
    from rishta.meaning import compare, names_before_kin
    src = "अपनी कविता मौसी से बात हुई? वो पूछ रही थी तेरे बारे में।"
    assert names_before_kin(src, "hi-IN") == ["कविता"]
    assert names_before_kin("तेरी बुआ आई थी कल", "hi-IN") == []
    assert names_before_kin("बड़ी मौसी और छोटे मामा आए", "hi-IN") == []
    assert "Kavita" in compare(src, "Did you talk to your aunt about poetry? She was asking about you.",
                               "hi-IN", "en-IN").labels()
    assert compare(src, "Did you talk to your Mausi Kavita? She was asking about you.", "hi-IN", "en-IN").ok


def test_a_family_food_must_survive_into_english():
    from rishta.meaning import compare
    src = "तेरी बुआ आई थी कल, तेरे लिए लड्डू छोड़ गई है।"
    assert compare(src, "Your aunt came yesterday and left me some sweets.", "hi-IN", "en-IN").labels() == ["laddoo"]
    assert compare(src, "Your Bua came yesterday, she left laddoos for you.", "hi-IN", "en-IN").ok


def test_into_english_the_second_model_is_105b():
    from rishta.message import LLM_TRANSLATOR, other_model
    assert other_model({"model": "sarvam-translate:v1", "mode": "formal"}, "en-IN") == {"model": LLM_TRANSLATOR}
    assert other_model({"model": "mayura:v1"}, "hi-IN")["model"] == "sarvam-translate:v1"


def test_miss_you_takes_ki_not_se():
    from rishta.meaning import fix_miss_you
    out, notes = fix_miss_you("मुझे आपसे बहुत याद आती है, नानी.", "hi-IN")
    assert out == "मुझे आपकी बहुत याद आती है, नानी."
    assert notes and notes[0]["kind"] == "fixed"
    assert fix_miss_you("मुझे तुमसे याद आ रही है", "hi-IN")[0] == "मुझे तुम्हारी याद आ रही है"
    assert fix_miss_you("मुझे आपसे और आपके खाने की बहुत याद आती है, नानी.", "hi-IN")[0] == \
        "मुझे आपकी और आपके खाने की बहुत याद आती है, नानी."


def test_miss_you_leaves_good_hindi_and_other_languages():
    from rishta.meaning import fix_miss_you
    for t in ("मुझे आपकी बहुत याद आती है।", "आपसे बात करके अच्छा लगा।", "मैं आपसे याद से फोन करूँगी।",
              "आपसे और मामा से बात हुई। मुझे घर की याद आती है।"):
        assert fix_miss_you(t, "hi-IN") == (t, [])
    assert fix_miss_you("मुझे आपसे बहुत याद आती है", "mr-IN")[1] == []


def test_yes_before_kin_word_is_not_a_name():
    from rishta.meaning import names_before_kin
    assert names_before_kin("हाँ बेटा, मैंने खाना खा लिया।", "hi-IN") == []
    assert names_before_kin("अच्छा बेटा, ठीक है।", "hi-IN") == []
    assert names_before_kin("कविता मौसी आई थीं।", "hi-IN") == ["कविता"]


def test_grandparents_pet_word_is_not_mom():
    from rishta.meaning import fix_elder_endearment as f
    assert f("Mom, wear a sweater. It is cold outside.")[0] == "My dear, wear a sweater. It is cold outside."
    assert f("May God bless you, my little mother.")[0] == "May God bless you, my dear."
    assert f("Don't tell your mother.")[0] == "Don't tell your mother."
    assert f("Did your Mom call?")[1] == []


def test_brother_turned_sister_is_caught():
    from rishta.meaning import compare
    assert compare("क्या तुम्हारे भाई का एग्जाम पास हुआ?", "உன் அக்கா தேர்வுல பாஸ் பண்ணிட்டாளா?", "hi-IN", "ta-IN").labels()
    assert not compare("क्या तुम्हारे भाई का एग्जाम पास हुआ?", "உன் அண்ணன் தேர்வுல பாஸ் பண்ணிட்டானா?", "hi-IN", "ta-IN").labels()
    assert not compare("ఇక్కడ అక్కడ అన్నం తిన్నావా", "Did you eat rice here and there?", "te-IN", "en-IN").labels()
    assert not compare("ਕੀ ਤੇਰੇ ਭਰਾ ਦਾ ਪੇਪਰ ਪਾਸ ਹੋ ਗਿਆ?", "Has your cousin passed the paper?", "pa-IN", "en-IN").labels()


def test_grandfather_turned_grandmother_is_caught():
    from rishta.meaning import compare
    src = "നിന്റെ മുത്തച്ഛൻ നിന്നെ കണ്ടാൽ ഒരുപാട് സന്തോഷിക്കുമായിരുന്നു."
    assert compare(src, "உன்னைப் பார்த்தால் உன் பாட்டிக்கு ரொம்ப சந்தோஷமா இருக்கும்.", "ml-IN", "ta-IN").labels()
    assert not compare(src, "Your grandfather would have been very happy to see you.", "ml-IN", "en-IN").labels()


def test_wrong_script_copy_is_noticed():
    from rishta.message import wrong_script
    assert wrong_script("ମୋ ପାଇଁ ବ୍ୟସ୍ତ ହୁଅନି, ମୁଁ ଠିକ୍ ଅଛି", "en-IN")
    assert not wrong_script("Don't worry about me, I am fine.", "en-IN")
    assert wrong_script("Nani, aapne khana khaya?", "hi-IN")
    assert not wrong_script("नानी, आपने खाना खाया? miss you", "hi-IN")


def test_105b_translates_first_and_translate_is_the_retry():
    from rishta.message import LLM_TRANSLATOR, SECOND_MODEL, other_model, primary_settings
    for tgt, src in (("en-IN", "hi-IN"), ("ta-IN", "en-IN"), ("ta-IN", "kn-IN")):
        assert primary_settings(tgt, src) == {"model": LLM_TRANSLATOR}
    assert other_model({"model": LLM_TRANSLATOR}, "ta-IN") == SECOND_MODEL


def test_a_copy_that_adds_sentences_is_noticed():
    from rishta.message import too_long
    said = "एनिक्क सुखमाण, विषमिक्केण्ट"
    assert too_long("एनिक्क सुखमाण, विषमिक्केण्ट मत", "I am fine, don't worry. Tell Ananya I love her. Karthik, both of you take care. I will talk after my evening medicine.")
    assert not too_long("बेटा पढ़ाई कैसी चल रही है दवाई मत भूलना", "Child, how are your studies going? Don't forget to take your medicine.")
    assert not too_long("एक", "One")


def test_spelling_hint_only_for_family_words_in_the_message():
    from rishta.message import spelling_hint
    assert spelling_hint("I miss you so much, Ammamma.", "te-IN") == "Write Ammamma as అమ్మమ్మ. "
    assert spelling_hint("I will call you tonight after 9.", "te-IN") == ""
    assert spelling_hint("Ammamma, hi", "en-IN") == ""


def test_karthiks_tamil_copy_of_a_message_to_nani_stays_respectful(client, monkeypatch):  # noqa: F811
    # Ananya writes to Nani, and her cousin Karthik's Tamil copy
    # came out casual (சாப்பிட்டியா). Respect follows the person spoken to, not the reader.
    from rishta import relationship
    casual = "நானி, சாப்பிட்டியா? சீக்கிரம் வந்து பாரு."
    asked = []
    def model_rewrite(text, tl, problems):   # stands in for the 105B rewrite
        asked.append([f.kind for f in problems])
        return LIVE_TA_NANI
    monkeypatch.setattr(relationship, "_mock_rewrite", model_rewrite)
    p, _ = run(client, monkeypatch, 1, ANANYA_SAYS, {(ANANYA_SAYS, "ta-IN"): casual})
    assert asked and "informal_verb" in asked[0]
    ta = p.deliveries["2"]
    assert "சாப்பிட்டியா" not in ta.text and ta.changed
