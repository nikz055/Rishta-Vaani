"""Respect follows the person a message is said to, not the person reading a copy.
Ananya's "Nani, did you eat?" must reach her cousin Karthik in respectful Tamil too."""
import pytest

from rishta import message
from rishta.message import Member, addressee_of, process_message
from rishta.sarvam import SarvamClient
from tests.test_client import make_settings

FAM = [
    Member(id="n", name="Meena", gender="female", generation=0, lang="hi-IN", address_as="Nani"),
    Member(id="a", name="Ananya", gender="female", generation=2, lang="en-IN", pet_names=("Annu",)),
    Member(id="k", name="Karthik", gender="male", generation=2, lang="ta-IN"),
    Member(id="r", name="Rahul", gender="male", generation=1, lang="hi-IN"),
]
NANI, ANANYA, KARTHIK, RAHUL = FAM


@pytest.mark.parametrize("text,sender,who", [
    ("Nani, did you eat? Please take your medicine at 8.", ANANYA, "n"),
    ("नानी, आपने खाना खा लिया?", KARTHIK, "n"),
    ("Hi Nani! Coming on Sunday", ANANYA, "n"),
    ("Nani did you eat today", ANANYA, "n"),
    ("Annu, come home soon", NANI, "a"),
    ("Karthik, did you call Nani?", ANANYA, "k"),
])
def test_finds_who_is_spoken_to(text, sender, who):
    assert addressee_of(text, sender, FAM).id == who


@pytest.mark.parametrize("text,sender", [
    ("Coming home on Friday", ANANYA),
    ("I told Nani I would call", ANANYA),       # about Nani, not to her
    ("Ananya, did you eat?", ANANYA),            # the sender is never the addressee
    ("", ANANYA),
])
def test_no_addressee(text, sender):
    assert addressee_of(text, sender, FAM) is None


def test_every_copy_is_checked_as_said_to_nani(monkeypatch, tmp_path):
    seen = {}

    def fake_relate(client, *, listener, translated, **kw):
        seen[translated] = listener.name
        from rishta.relationship import Relation
        return Relation(translated, False, False, [], 0.0, 0.0)

    monkeypatch.setattr(message, "relate", fake_relate)
    client = SarvamClient(make_settings(tmp_path, mock=True, api_key=""))
    process_message(client, ANANYA, FAM, text="Nani, did you eat?")
    assert seen and set(seen.values()) == {"Meena"}   # Karthik's Tamil copy too


def test_without_a_name_the_reader_decides(monkeypatch, tmp_path):
    seen = []

    def fake_relate(client, *, listener, translated, **kw):
        seen.append(listener.name)
        from rishta.relationship import Relation
        return Relation(translated, False, False, [], 0.0, 0.0)

    monkeypatch.setattr(message, "relate", fake_relate)
    process_message(SarvamClient(make_settings(tmp_path, mock=True, api_key="")), ANANYA, FAM, text="Coming home on Friday")
    assert sorted(seen) == ["Karthik", "Meena", "Rahul"]
