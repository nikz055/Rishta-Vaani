"""Meaning safety, offline: translations compared with what was said."""

from rishta import meaning
from rishta.message import process_message
from tests.test_family import client, members  # noqa: F401  (pytest fixture)

NANI_SAYS = "बेटा, पढ़ाई कैसी चल रही है? दवाई मत भूलना।"


def test_lost_medicine_is_caught():
    lost = meaning.compare(NANI_SAYS, "Annu, how are you doing? Don't forget your studies.", "hi-IN", "en-IN")
    assert [l.what for l in lost.losses] == ["medicine"]
    ta = meaning.compare(NANI_SAYS, "மகளே, எப்படி இருக்கிறாய்? உன் படிப்பை மறக்காதே.", "hi-IN", "ta-IN")
    assert [l.what for l in ta.losses] == ["medicine"]


def test_faithful_translations_pass():
    assert meaning.compare(NANI_SAYS, "Beta, how are your studies? Don't forget your medicine.",
                           "hi-IN", "en-IN").ok
    assert meaning.compare(NANI_SAYS, "மகனே, படிப்பு எப்படி? மருந்தை மறக்காதே.", "hi-IN", "ta-IN").ok


def test_lost_negation_and_numbers_are_caught():
    kinds = {l.kind for l in meaning.compare("दवाई मत भूलना, 2 गोली लेना।", "Forget the medicine, take a pill.",
                                              "hi-IN", "en-IN").losses}
    assert kinds == {"negation", "number"}


def test_kin_word_follows_the_listener():
    text, notes = meaning.fix_vocative_gender("மகளே, எப்படி இருக்கிறாய்?", "ta-IN", "male")
    assert text.startswith("மகனே") and notes and notes[0]["kind"] == "fixed"
    same, none = meaning.fix_vocative_gender("बेटा, खाना खाया?", "hi-IN", "female")
    assert same == "बेटा, खाना खाया?" and not none  # beta is said lovingly to girls too


def test_names_in_another_script_count_as_kept():
    assert meaning.sounds_present("Nani", "நானி, சாப்பிட்டீங்களா?")
    assert meaning.sounds_present("Nani", "नानी, खाना खाया?")
    assert not meaning.sounds_present("Nani", "மகனே, எப்படி?")


def test_pipeline_retries_sentence_by_sentence(client, monkeypatch):  # noqa: F811
    fam = members()
    merged = {"en-IN": "Annu, how are you doing? Don't forget your studies.",
              "ta-IN": "மகளே, எப்படி இருக்கிறாய்? உன் படிப்பை மறக்காதே."}
    pieces = {("बेटा, पढ़ाई कैसी चल रही है?", "en-IN"): "Son, how are your studies going?",
              ("दवाई मत भूलना।", "en-IN"): "Don't forget your medicine.",
              ("बेटा, पढ़ाई कैसी चल रही है?", "ta-IN"): "மகளே, படிப்பு எப்படி போகுது?",
              ("दवाई मत भूलना।", "ta-IN"): "மருந்தை மறக்காதே."}
    real = client.translate

    def fake(text, source, target, **kw):
        r = real(text, source, target, **kw)
        r.data["translated_text"] = merged[target] if text == NANI_SAYS else pieces[(text, target)]
        return r

    monkeypatch.setattr(client, "translate", fake)
    p = process_message(client, fam[0], fam, text=NANI_SAYS)
    en, ta = p.deliveries["1"], p.deliveries["2"]
    assert "medicine" in en.text and "Son" not in en.text
    assert any("sentence by sentence" in n["text"] for n in en.notes)
    assert "மருந்" in ta.text and ta.text.startswith("மகனே")
    assert any("மகனே" in n["text"] for n in ta.notes)


def test_pipeline_flags_what_it_cannot_recover(client, monkeypatch):  # noqa: F811
    fam = members()
    real = client.translate

    def fake(text, source, target, **kw):
        r = real(text, source, target, **kw)
        r.data["translated_text"] = "Don't forget your studies." if target == "en-IN" else "உன் படிப்பை மறக்காதே."
        return r

    monkeypatch.setattr(client, "translate", fake)
    p = process_message(client, fam[0], fam, text=NANI_SAYS)
    assert any(n["kind"] == "flag" and "medicine" in n["text"] for n in p.deliveries["1"].notes)


def test_no_false_dropped_warning_for_tamil_nani(client, monkeypatch):  # noqa: F811
    fam = members()
    real = client.translate

    def fake(text, source, target, **kw):
        r = real(text, source, target, **kw)
        if target == "ta-IN":
            r.data["translated_text"] = "நானி, சாப்பிட்டீங்களா? சீக்கிரம் வந்து பாருங்க."
        return r

    monkeypatch.setattr(client, "translate", fake)
    p = process_message(client, fam[1], fam, text="Nani, did you eat? Come visit us soon.")
    assert not any("dropped" in n["text"] for n in p.deliveries["2"].notes)
