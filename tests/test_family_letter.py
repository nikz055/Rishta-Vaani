"""The weekly letter knows who is who, so "Maa" from the elder's son means the elder."""

from rishta.family_letter import family_roster
from rishta.message import Member
from server.family import Family


def _fam():
    ms = [Member(id="a", name="Ananya", gender="female", generation=2, lang="en-IN"),
          Member(id="n", name="Meena", gender="female", generation=0, lang="hi-IN", address_as="Nani"),
          Member(id="r", name="Rahul", gender="male", generation=1, lang="en-IN", address_as="Mama")]
    return Family(id="f", name="Sharma family", members={m.id: m for m in ms})


def test_roster_names_everyone_with_their_family_word():
    fam = _fam()
    text = family_roster(fam, fam.members["a"])
    assert "- Ananya (the reader): female, grandchild" in text
    assert "- Meena: female, grandparent, called Nani" in text
    assert "- Rahul: male, parent generation, called Mama" in text
    assert "Never treat it as someone new" in text
