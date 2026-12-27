import asyncio

from rishta.message import Member
from rishta.sample_reply import pick_replier
from server.family import FamilyHub, SAMPLE_REPLIES_PER_DAY
from rishta.sarvam import SarvamClient

ANANYA = Member(id="a", name="Ananya", gender="female", generation=2, lang="en-IN", pet_names=("Annu",))
NANI = Member(id="n", name="Meena", gender="female", generation=0, lang="hi-IN", address_as="Nani")
KARTHIK = Member(id="k", name="Karthik", gender="male", generation=2, lang="ta-IN")
MAMA = Member(id="r", name="Rahul", gender="male", generation=1, lang="en-IN", address_as="Mama")
ALL = [ANANYA, NANI, KARTHIK, MAMA]


def test_nani_answers_the_grandchild_by_default():
    assert pick_replier(ANANYA, ALL, "Did you eat?").id == "n"


def test_whoever_is_named_answers():
    assert pick_replier(ANANYA, ALL, "Mama, are you coming on Sunday?").id == "r"
    assert pick_replier(NANI, ALL, "कार्तिक कैसे हो?", "Karthik, how are you?").id == "k"


def test_a_grandchild_answers_nani():
    assert pick_replier(NANI, ALL, "खाना खाया?", "Did you eat?").generation == 2


def _hub():
    return FamilyHub(lambda: SarvamClient())


def test_sample_family_replies_once_and_marks_it(monkeypatch):
    monkeypatch.setenv("MOCK", "1")
    hub = _hub()
    fam = hub.create_sample()
    me = next(m for m in fam.members.values() if m.name == "Ananya")
    asyncio.run(hub.send(fam, me.id, text="Nani, did you eat?"))
    assert len(fam.messages) == 2
    reply = fam.messages[1]
    assert reply.simulated and fam.members[reply.sender_id].name == "Meena"
    assert reply.view_for(fam, me.id)["sample_reply"] is True
    assert fam.messages[0].view_for(fam, me.id)["sample_reply"] is False


def test_a_real_family_gets_no_sample_replies(monkeypatch):
    monkeypatch.setenv("MOCK", "1")
    hub = _hub()
    fam = hub.create("Ours", [{"name": "Ananya", "gender": "female", "generation": 2, "lang": "en-IN"},
                              {"name": "Meena", "gender": "female", "generation": 0, "lang": "hi-IN"}])
    me = next(m for m in fam.members.values() if m.name == "Ananya")
    asyncio.run(hub.send(fam, me.id, text="Nani, did you eat?"))
    assert len(fam.messages) == 1


def test_daily_cap(monkeypatch):
    monkeypatch.setenv("MOCK", "1")
    hub = _hub()
    fam = hub.create_sample()
    assert all(hub._may_reply(fam) for _ in range(SAMPLE_REPLIES_PER_DAY))
    assert not hub._may_reply(fam)


def test_checked_line_lists_what_came_through(monkeypatch):
    monkeypatch.setenv("MOCK", "1")
    from rishta.meaning import must_keep
    assert must_keep("Annu, don't forget your 2 tablets", "en-IN", ["Annu"]) == \
        ["numbers", "\u201cdon't\u201d", "medicine and health", "names"]
    assert must_keep("Hello, how are you?", "en-IN", []) == []


def test_nudge_after_three_quiet_days(monkeypatch):
    import time as _t
    monkeypatch.setenv("MOCK", "1")
    hub = _hub()
    fam = hub.create("Ours", [{"name": "Ananya", "gender": "female", "generation": 2, "lang": "en-IN"},
                              {"name": "Meena", "gender": "female", "generation": 0, "lang": "hi-IN",
                               "address_as": "Nani"}])
    ana = next(m for m in fam.members.values() if m.name == "Ananya")
    nani = next(m for m in fam.members.values() if m.name == "Meena")
    now = _t.time()
    assert hub.nudge(fam, ana.id, now) is None                     # just joined
    n = hub.nudge(fam, ana.id, now + 4 * 86400)
    assert n["elder"] == "Nani" and n["days"] == 4
    assert hub.nudge(fam, nani.id, now + 9 * 86400) is None        # never nudge Nani herself
    asyncio.run(hub.send(fam, ana.id, text="Hi Nani"))
    assert hub.nudge(fam, ana.id, _t.time() + 86400) is None       # wrote recently
