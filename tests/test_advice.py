"""A "don't" that is still there but belongs to another verb.

"दवाई मत भूलना" (don't forget the medicine) must not pass as "don't take the medicine":
both have a "don't" and a medicine, so counting them is not enough.
"""

import pytest

from rishta import meaning
from tests.test_meaning import client, run  # noqa: F401

TURNED = meaning.Loss("advice", "advice").label()


def lost(source, translated, to_english=True):
    langs = ("hi-IN", "en-IN") if to_english else ("en-IN", "hi-IN")
    return meaning.compare(source, translated, *langs).labels()


@pytest.mark.parametrize("hindi,english", [
    ("बेटा, दवाई मत भूलना।", "Dear, don't take your medicine."),            # the README's example
    ("दवाई लेना भूलना मत।", "Do not take your medicine."),                  # मत after the verb
    ("दवाई मत छोड़ना और मीठा मत खाना।", "Stop your medicine and don't eat sweets."),
    ("रोज़ सुबह दवाई लेना।", "Don't take your medicine in the morning."),     # a "don't" was added
    ("चिंता मत करना, यह गोली मत लेना।", "Don't worry, take this tablet."),    # the other "don't" hides it
    ("मीठा मत खाना।", "Don't forget to eat sweets."),
    ("पापा को फोन करना मत भूलना।", "Don't call Papa."),                       # not only medicine
    ("खाना मत छोड़ना।", "Don't eat."),
    ("दूध मत पीना।", "Don't forget to drink milk."),
])
def test_advice_that_turned_around_is_caught(hindi, english):
    assert TURNED in lost(hindi, english)


@pytest.mark.parametrize("english,hindi", [
    ("Nani, don't forget your medicine.", "नानी, दवाई मत लीजिए।"),
    ("Don\u2019t forget to take your medicine.", "दवाई मत लेना।"),           # a typographic apostrophe
    ("Take your medicine after food.", "खाने के बाद दवाई मत लीजिए।"),
    ("Don't forget to call Papa.", "पापा को फोन मत करना।"),
])
def test_advice_into_hindi(english, hindi):
    assert TURNED in lost(english, hindi, to_english=False)


@pytest.mark.parametrize("hindi,english", [
    ("बेटा, दवाई मत भूलना।", "Dear, don't forget your medicine."),
    ("दवाई मत भूलना।", "Don't miss your medicine."),
    ("दवाई मत छोड़ना।", "Don't skip your medicine."),
    ("दवाई मत छोड़ना।", "Don't stop taking your medicine."),
    ("दवाई मत भूलना और मीठा मत खाना।", "Take your medicine and do not eat sweets."),
    ("खाली पेट दवाई मत लेना।", "Don't take the medicine on an empty stomach."),
    ("खाना खाए बिना मत सोना।", "Don't sleep without eating."),
    ("दवाई ली कि नहीं?", "Did you take your medicine or not?"),
    ("दवाई लेना भूल तो नहीं गए?", "You didn't forget to take your medicine, did you?"),
    ("चिंता मत करो, अच्छे से खाना खा लेना।", "Don't worry, eat well."),
    ("चिंता मत करो, खाना खा लेना।", "Don't worry and eat your food."),
    ("पापा को मीठा मत खाने देना।", "Don't let Papa eat sweets."),
    ("दवाई लेते आना, भूलना मत।", "Bring the medicine, don't forget."),
    ("मैंने आज दवाई नहीं ली।", "I didn't take my medicine today."),
    ("घर में खाना नहीं है, बाहर खा लेना।", "There's no food at home, eat outside."),
    ("फोन करना मत भूलना।", "Please don't forget to call."),
    ("खाना खाया? खाना मत छोड़ना।", "Have you eaten? Don't skip meals."),       # said in most families
    ("खाना खाना मत छोड़ना।", "Don't skip meals."),
    ("बाहर का मत खाना, घर पर बनाओ।", "No eating out, cook at home."),
    ("दवाई याद से लेना।", "Don't forget to take your medicine."),
    ("मैं दवाई लेना भूल गई।", "I didn't take my medicine."),
])
def test_faithful_advice_is_not_flagged(hindi, english):
    assert TURNED not in lost(hindi, english)
    assert TURNED not in lost(english, hindi, to_english=False)


def test_one_lost_dont_is_reported_once():
    assert lost("दवाई मत छोड़ना।", "Stop your medicine.") == ["a 'don't' or 'not'"]


def test_languages_without_a_verb_list_are_left_alone():
    assert meaning.compare("दवाई मत भूलना।", "மருந்தை சாப்பிடாதே.", "hi-IN", "ta-IN").ok


def test_stop_eating_keeps_the_meaning_of_do_not_eat():
    assert not meaning.advice_turned("बाहर का मत खाना।", "Stop eating out.", "hi-IN", "en-IN")
    assert not meaning.advice_turned("Stop eating sweets.", "मीठा मत खाओ।", "en-IN", "hi-IN")


def test_the_family_is_warned_when_no_translation_gets_it_right(client, monkeypatch):  # noqa: F811
    said = "बेटा, दवाई मत भूलना।"
    wrong = "Dear, don't take your medicine."
    p, _ = run(client, monkeypatch, 0, said, {(said, "en-IN"): wrong, (said, "en-IN", "mayura"): wrong,
                                              (said, "ta-IN"): "மருந்தை மறக்காதே."})
    flags = [n["text"] for n in p.deliveries["1"].notes if n["kind"] == "flag"]
    assert any(TURNED in f and "Check the original" in f for f in flags)
