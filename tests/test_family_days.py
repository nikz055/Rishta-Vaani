"""Family days: published festival dates and the family's birthdays, told to each person."""

from datetime import date

from fastapi.testclient import TestClient

from rishta.family_days import calendar, line_en, parse_birthday, upcoming, wish_en
from rishta.message import Member

NANI = Member(id="n", name="Meena", gender="female", generation=0, lang="hi-IN", address_as="Nani")
ANANYA = Member(id="a", name="Ananya", gender="female", generation=2, lang="en-IN", birthday="01-01")
FAM = {m.id: m for m in (NANI, ANANYA)}


def test_calendar_names_its_source_and_has_real_dates():
    cal = calendar()
    assert "Drik Panchang" in cal["source"]
    days = {(d["date"], d["key"]) for d in cal["days"]}
    assert ("2027-01-15", "sankranti") in days and ("2027-10-29", "diwali") in days
    assert ("2027-01-03", "ekadashi") in days


def test_upcoming_soonest_first_with_birthdays():
    got = upcoming(FAM.values(), today=date(2026, 12, 27))
    assert [(e["key"], e["in_days"]) for e in got] == [("birthday", 5), ("new_year", 5), ("ekadashi", 7)]


def test_lines_for_elder_and_grandchild():
    ek = {"key": "ekadashi", "kind": "fast", "en": "Saphala Ekadashi", "date": "2027-01-03",
          "why": "Many elders fast on Ekadashi.", "wish": "", "in_days": 0}
    assert line_en(ek, NANI, FAM, None) == "Today is Saphala Ekadashi."
    kid = line_en(ek, ANANYA, FAM, NANI)
    assert kid.startswith("Today is Saphala Ekadashi. Many elders fast") and "Nani may be fasting" in kid
    soon = dict(ek, in_days=7)
    assert line_en(soon, ANANYA, FAM, NANI).startswith("Saphala Ekadashi is in 7 days, on 3 January.")


def test_birthday_lines_and_wishes():
    bday = {"key": "birthday", "kind": "birthday", "en": "Ananya's birthday", "who": "a",
            "date": "2027-01-01", "why": "", "wish": "Happy birthday!", "in_days": 5}
    assert line_en(bday, NANI, FAM, None) == "Ananya's birthday is in 5 days, on 1 January."
    assert line_en(bday, ANANYA, FAM, NANI) == "Your birthday is in 5 days, on 1 January."
    holi = {"key": "holi", "kind": "festival", "en": "Holi", "date": "2027-03-22", "why": "Festival of colours.",
            "wish": "Happy Holi!", "in_days": 0}
    assert wish_en(holi, ANANYA, NANI, FAM) == "Happy Holi, Nani!"
    assert wish_en(dict(holi, in_days=1), ANANYA, NANI, FAM) == ""   # only on the day
    assert wish_en(holi, NANI, NANI, FAM) == ""                       # nothing for the elder herself


def test_parse_birthday():
    assert parse_birthday("2008-03-14") == "03-14"
    assert parse_birthday("14/03") == "03-14"
    assert parse_birthday("someday") == ""


def test_days_endpoint_for_the_sample_family(monkeypatch):
    monkeypatch.setenv("MOCK", "1")
    from server.main import create_app
    web = TestClient(create_app())
    fam = web.post("/api/families/sample").json()
    ids = {m["name"]: m["id"] for m in fam["members"]}
    got = web.get(f"/api/families/{fam['id']}/days", params={"m": ids["Meena"]}).json()
    assert any(i["key"] == "birthday" and i["in_days"] == 5 for i in got["items"])
    r = web.post(f"/api/families/{fam['id']}/members/{ids['Karthik']}/birthday", json={"birthday": "nope"})
    assert r.status_code == 400
