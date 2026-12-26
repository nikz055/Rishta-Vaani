"""Ask Pandit ji: answers come only from the family calendar."""

from datetime import date

from fastapi.testclient import TestClient

from rishta.message import Member
from rishta.pandit import relevant

NANI = Member(id="n", name="Meena", gender="female", generation=0, lang="hi-IN", address_as="Nani", birthday="03-02")


def test_the_dates_come_from_code_with_weekdays():
    lines = relevant("When is Deepavali?", [NANI], today=date(2026, 12, 27))
    assert lines[0] == "Today is Sunday, 27 December 2026. The calendar runs to December 2027."
    assert any("Diwali" in l and "Friday, 29 October 2027" in l for l in lines)
    assert any(l.startswith("- Birthday of Nani (Meena), grandparent: next on Tuesday, 2 March 2027") for l in lines)


def test_ekadashi_question_gets_the_next_few_not_all():
    lines = relevant("When is the next ekadashi?", [], today=date(2026, 12, 27))
    ek = [l for l in lines if "Ekadashi" in l]
    assert ek[0].startswith("- Saphala Ekadashi") and "Sunday, 3 January 2027" in ek[0]
    assert len([l for l in ek if "Nirjala" not in l]) <= 3   # Nirjala is named, so it is kept


def test_pandit_endpoint(monkeypatch):
    monkeypatch.setenv("MOCK", "1")
    from server import family
    from server.main import create_app
    monkeypatch.setattr(family, "PANDIT_PER_DAY", 2)
    web = TestClient(create_app())
    fam = web.post("/api/families/sample").json()
    m = {x["name"]: x["id"] for x in fam["members"]}["Ananya"]
    url = f"/api/families/{fam['id']}/pandit"
    assert web.post(url, data={"m": m}).status_code == 400
    r = web.post(url, data={"m": m, "text": "When is Holi?"})
    assert r.status_code == 200 and r.json()["answer"] and r.json()["id"]
    assert web.post(url, data={"m": m, "text": "When is Diwali?"}).status_code == 200
    assert web.post(url, data={"m": m, "text": "When is Onam?"}).status_code == 429
