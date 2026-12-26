"""A question a day for the elder, offline: mock mode, no key, no network, no cost."""

from rishta.daily_question import QUESTIONS, pick
from rishta.message import Member
from tests.test_family import FAMILY, client, members, web  # noqa: F401  (fixtures)


def _elder(gender="female"):
    return Member(id="n", name="Meena", gender=gender, generation=0, lang="hi-IN", address_as="Nani")


def test_same_question_all_day_and_families_differ():
    a = pick("famA", "2026-12-26", _elder())
    assert a == pick("famA", "2026-12-26", _elder())
    assert a.startswith("Nani, ")
    days = {pick("famA", f"2026-12-{d:02d}", _elder()) for d in range(1, 29)}
    assert len(days) > 10                      # it really changes from day to day


def test_grandfather_is_not_asked_how_he_met_nanaji():
    for d in range(1, 29):
        assert "Nanaji" not in pick("famB", f"2026-12-{d:02d}", _elder("male"))


def test_every_question_names_the_elder():
    assert all(q.startswith("{a}, ") for q in QUESTIONS)


def test_question_endpoint_answer_and_voice(web):
    fam = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY}).json()
    base = f"/api/families/{fam['id']}"
    nani, ananya = fam["members"][0], fam["members"][1]
    qn = web.get(f"{base}/question", params={"m": nani["id"]}).json()
    qa = web.get(f"{base}/question", params={"m": ananya["id"]}).json()
    assert qn["id"] == qa["id"] and qn["for_me"] and not qa["for_me"]
    assert qa["text"].startswith("Nani, ") and not qa["answered"]
    v = web.get(f"{base}/question/voice", params={"m": nani["id"]})
    assert v.status_code == 200 and v.headers["content-type"] == "audio/wav"
    # her answer is linked to the question, and everyone sees which question it answers
    sent = web.post(f"{base}/messages", data={"m": nani["id"], "text": "हम गिल्ली-डंडा खेलते थे।",
                                               "q": qn["id"]}).json()
    assert sent["answers"]
    seen = web.get(f"{base}/messages", params={"m": ananya["id"]}).json()["messages"][-1]
    assert seen["answers"] == qa["text"]
    assert web.get(f"{base}/question", params={"m": ananya["id"]}).json()["answered"]


def test_a_made_up_question_id_is_ignored(web):
    fam = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY}).json()
    nani = fam["members"][0]
    sent = web.post(f"/api/families/{fam['id']}/messages",
                    data={"m": nani["id"], "text": "नमस्ते", "q": "nope"}).json()
    assert sent["answers"] == ""


def test_no_elder_no_question(web):
    kids = [m for m in FAMILY if m.get("generation") != 0]
    fam = web.post("/api/families", json={"name": "Cousins", "members": kids}).json()
    q = web.get(f"/api/families/{fam['id']}/question", params={"m": fam["members"][0]["id"]}).json()
    assert q["id"] == ""
