"""Family days: festivals, fasting days and birthdays coming up, told to each person.

The dates come from a published Hindu calendar (data/festivals.json names its source)
and from the birthdays family members add. Nothing is predicted or calculated here:
it is a calendar, not astrology.

Each person gets the days in their own language. The grandchildren also get the
reason ("Many elders fast on Ekadashi") and, on a festival, a wish they can say to
the elder in the elder's language, with English letters under it.

No web code here, so it runs the same in the server and offline.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "festivals.json"
IST = timezone(timedelta(hours=5, minutes=30))
WINDOW = 10          # days ahead
MAX_ITEMS = 3


def today_ist() -> date:
    return datetime.now(IST).date()


@lru_cache(maxsize=1)
def calendar() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def parse_birthday(text: str) -> str:
    """"MM-DD" from "2008-03-14", "03-14" or "14/03"; "" if it isn't a date."""
    t = (text or "").strip()
    for fmt in ("%Y-%m-%d", "%m-%d", "%d/%m", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            d = datetime.strptime(t, fmt)
            return f"{d.month:02d}-{d.day:02d}"
        except ValueError:
            continue
    return ""


def _next_birthday(mmdd: str, today: date) -> date | None:
    try:
        m, d = (int(x) for x in mmdd.split("-"))
        when = date(today.year, m, d)
    except ValueError:      # 29 Feb in a common year: mark it on 28 Feb
        if mmdd != "02-29":
            return None
        when = date(today.year, 2, 28)
    if when < today:
        try:
            when = when.replace(year=today.year + 1)
        except ValueError:
            when = date(today.year + 1, 2, 28)
    return when


def upcoming(members, today: date | None = None, window: int = WINDOW) -> list[dict]:
    """Festivals, fasts and birthdays from today to `window` days ahead, soonest first."""
    today = today or today_ist()
    end = today + timedelta(days=window)
    out = []
    for row in calendar()["days"]:
        d = date.fromisoformat(row["date"])
        if today <= d <= end:
            out.append({**row, "in_days": (d - today).days})
    for m in members:
        mmdd = getattr(m, "birthday", "")
        when = _next_birthday(mmdd, today) if mmdd else None
        if when and when <= end:
            out.append({"date": when.isoformat(), "key": "birthday", "kind": "birthday",
                        "en": f"{m.name}'s birthday", "who": m.id, "why": "", "wish": "Happy birthday!",
                        "in_days": (when - today).days})
    order = {"birthday": 0, "festival": 1, "fast": 2}
    out.sort(key=lambda e: (e["in_days"], order.get(e["kind"], 3)))
    return out[:MAX_ITEMS]


def _when(e: dict) -> str:
    if e["in_days"] == 0:
        return "today"
    if e["in_days"] == 1:
        return "tomorrow"
    d = date.fromisoformat(e["date"])
    return f"in {e['in_days']} days, on {d.day} {d.strftime('%B')}"


def _name(e: dict) -> str:
    return e["en"].replace("Makara", "Makar")


def line_en(e: dict, reader, members_by_id: dict, elder) -> str:
    """One plain English sentence about the day, as this reader should hear it."""
    when = _when(e)
    if e["kind"] == "birthday":
        who = members_by_id.get(e["who"])
        if who is not None and who.id == reader.id:
            return "Today is your birthday!" if e["in_days"] == 0 else f"Your birthday is {when}."
        name = (who.address_as or who.name) if who is not None else "Someone"
        return f"Today is {name}'s birthday!" if e["in_days"] == 0 else f"{name}'s birthday is {when}."
    head = f"Today is {_name(e)}." if e["in_days"] == 0 else f"{_name(e)} is {when}."
    if reader.is_elder or elder is None:
        return head
    call = elder.address_as or elder.name
    if e["kind"] == "fast" and e["in_days"] == 0:
        return f"{head} {e['why']} {call} may be fasting, so a message from you would mean a lot."
    return f"{head} {e['why']}".strip()


def wish_en(e: dict, reader, elder, members_by_id: dict) -> str:
    """What a younger member could say to the elder today, in English (translated later)."""
    if elder is None or reader.is_elder or e["in_days"] != 0 or not e.get("wish"):
        return ""
    if e["kind"] == "birthday" and e["who"] != elder.id:
        return ""
    call = elder.address_as or elder.name
    return f"{call}, {e['wish'][0].lower()}{e['wish'][1:]}" if e["kind"] == "birthday" else f"{e['wish'][:-1]}, {call}!"
