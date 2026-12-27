"""Offline tests for the relationship layer."""

from types import SimpleNamespace

from rishta.relationship import Person, direction_of, relate
from rishta.sarvam import Result

NANI = Person("Meena", "female", 0, "Nani")
ANNU = Person("Ananya", "female", 2, "", ("Annu",))
COUSIN = Person("Riya", "female", 2)
FAMILY = [NANI, ANNU, COUSIN]


class FakeClient:
    """A live-mode client whose chat reply is fixed; counts calls."""

    def __init__(self, reply="", mock=False):
        self.s = SimpleNamespace(mock=mock)
        self.reply, self.calls = reply, 0

    def chat(self, messages, **kw):
        self.calls += 1
        return Result({"choices": [{"message": {"content": self.reply}}]}, 5.0, 0.01)


def run(client, src, sl, tr, tl, speaker, listener):
    return relate(client, source_text=src, source_lang=sl, translated=tr, target_lang=tl,
                  speaker=speaker, listener=listener, family=FAMILY)


def test_direction():
    assert direction_of(ANNU, NANI) == "to_elder"
    assert direction_of(NANI, ANNU) == "to_younger"
    assert direction_of(ANNU, COUSIN) is None


def test_beta_to_granddaughter_is_not_son():
    c = FakeClient()
    r = run(c, "बेटा, पढ़ाई कैसी चल रही है?", "hi-IN", "Son, how are your studies going?", "en-IN", NANI, ANNU)
    assert r.text == "Annu, how are your studies going?"
    assert r.changed and c.calls == 0
    assert r.notes == [{"kind": "fixed", "text": "'Son' → 'Annu' (said to a granddaughter)"}]


def test_nani_stays_nani_in_english():
    c = FakeClient()
    r = run(c, "नानी, आपने खाना खा लिया?", "hi-IN", "Grandma, did you eat?", "en-IN", ANNU, NANI)
    assert r.text == "Nani, did you eat?" and c.calls == 0
    assert r.notes == [{"kind": "fixed", "text": "'Grandma' → 'Nani'"}]
    kept = run(c, "नानी, आपने खाना खा लिया?", "hi-IN", "Nani, did you eat?", "en-IN", ANNU, NANI)
    assert not kept.changed and kept.notes == [{"kind": "kept", "text": "Kept 'Nani'"}]


def test_tum_becomes_aap_in_mock_mode_deterministically():
    c = FakeClient(mock=True)
    r = run(c, "Nani, will you come tomorrow?", "en-IN", "नानी, तुम कल आओगी?", "hi-IN", ANNU, NANI)
    assert r.text == "नानी, आप कल आएंगी?"
    assert r.changed and not r.kept_original and c.calls == 0
    assert r.notes[0] == {"kind": "fixed", "text": "'tum' → 'aap' (said to Nani)"}


def test_live_rewrite_is_one_call_and_used_when_safe():
    c = FakeClient(reply="नानी, दवा मत भूलिए।")
    r = run(c, "Nani, don't forget the medicine.", "en-IN", "नानी, तुम दवा मत भूलो।", "hi-IN", ANNU, NANI)
    assert c.calls == 1 and r.text == "नानी, दवा मत भूलिए।" and r.inr == 0.01
    assert {"kind": "kept", "text": "Kept 'मत'"} in r.notes


def test_rewrite_that_drops_negation_is_rejected():
    c = FakeClient(reply="नानी, दवा भूलिए।")
    r = run(c, "Nani, don't forget the medicine.", "en-IN", "नानी, तुम दवा मत भूलो।", "hi-IN", ANNU, NANI)
    assert c.calls == 1
    assert r.text == "नानी, तुम दवा मत भूलो।" and r.kept_original and not r.changed
    assert r.notes[0]["kind"] == "flag" and "negation" in r.notes[0]["text"]


def test_peers_untouched():
    c = FakeClient(mock=True)
    r = run(c, "तू कब आएगी?", "hi-IN", "तू कब आएगी?", "hi-IN", ANNU, COUSIN)
    assert r.text == "तू कब आएगी?" and not r.changed and r.notes == [] and c.calls == 0


def test_nothing_notable_means_no_notes():
    r = run(FakeClient(), "Did you eat?", "en-IN", "आपने खाना खाया?", "hi-IN", ANNU, NANI)
    assert not r.changed and r.notes == []


def test_the_word_said_is_the_word_kept():
    """Malayalam has several words for grandmother; the one said comes back, not the first in the list."""
    meena = Person("Meena", "female", 0, "")          # no family word set
    unni = Person("Unni", "male", 2, "")
    c = FakeClient()
    r = relate(c, source_text="മുത്തശ്ശി, ഭക്ഷണം കഴിച്ചോ?", source_lang="ml-IN",
               translated="Grandma, did you eat?", target_lang="en-IN", speaker=unni, listener=meena,
               family=[meena, unni])
    assert r.text == "Muthassi, did you eat?"
