"""A question a day for the family's elder: one warm question about her life, the same for
everyone that day, in each person's own language. Her spoken answer reaches everyone in theirs.

The question is written once in English, as a grandchild would ask it, then goes through the
same pipeline as any message (translation, the relationship layer, the meaning check), so the
elder hears it with respect (आप) and her own family word ("Nani"), never a stiff textbook line.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from rishta.message import Member, process_message
from rishta.sarvam import SarvamClient

IST = timezone(timedelta(hours=5, minutes=30))

# "{a}" is how the family addresses her ("Nani", "Dadi", or her name).
QUESTIONS = (
    "{a}, what was your first day of school like?",
    "{a}, what was your favourite food when you were little?",
    "{a}, which festival did you love most as a child, and why?",
    "{a}, what games did you play with your friends as a child?",
    "{a}, which song from your childhood do you still remember?",
    "{a}, what was the house you grew up in like?",
    "{a}, who was your best friend when you were young?",
    "{a}, which recipe of yours should we learn first?",
    "{a}, what did you want to become when you grew up?",
    "{a}, what is the funniest thing that happened at a family wedding?",
    "{a}, what advice would you give us for this year?",
    "{a}, what was your town like when you were young?",
    "{a}, what is something you are very proud of?",
    "{a}, how did you spend your summer holidays as a child?",
    "{a}, what was the first film you saw in a cinema?",
    "{a}, what is a saying your mother often told you?",
    "{a}, what made you laugh the most when you were young?",
    "{a}, which season do you love most, and why?",
    "{a}, can you tell us a story from your childhood that we have never heard?",
    "{a}, what did you cook for the family on special days?",
    "{a}, what was school like in your time?",
    "{a}, what is the best gift you ever received?",
    "{a}, what is one thing you want your grandchildren to always remember?",
    "{a}, how did you and Nanaji first meet?",
)


def today_ist(now: datetime | None = None) -> str:
    return (now or datetime.now(IST)).astimezone(IST).strftime("%Y-%m-%d")


def elder_of(members: list[Member]) -> Member | None:
    return next((m for m in members if m.is_elder), None)


def pick(family_id: str, day: str, elder: Member) -> str:
    """The day's question in English. The same all day for one family; families differ.
    Questions that name a partner are skipped for a grandfather."""
    pool = [q for q in QUESTIONS if "Nanaji" not in q or elder.gender == "female"]
    n = int(hashlib.sha1(f"{family_id}:{day}".encode()).hexdigest(), 16)
    return pool[n % len(pool)].format(a=elder.address_as or elder.name)


def asker(members: list[Member]) -> Member:
    """Who the question is asked as: a grandchild, so the relationship layer gives the
    elder respect. Not a real member; nobody's name is put on it."""
    return Member(id="daily-question", name="Family", gender="female", generation=2, lang="en-IN")


def make_question(client: SarvamClient, family_id: str, members: list[Member],
                  day: str | None = None) -> dict | None:
    """Today's question, translated for every member. None when the family has no elder."""
    elder = elder_of(members)
    if elder is None:
        return None
    day = day or today_ist()
    english = pick(family_id, day, elder)
    result = process_message(client, asker(members), members, text=english)
    return {
        "day": day,
        "en": english,
        "elder_id": elder.id,
        "about": elder.address_as or elder.name,
        "text": {mid: d.text for mid, d in result.deliveries.items()},
        "lang": {mid: d.lang for mid, d in result.deliveries.items()},
        "notes": {mid: d.notes for mid, d in result.deliveries.items()},
        "inr": result.inr,
    }
