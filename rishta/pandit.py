"""Ask Pandit ji: questions about festivals, fasting days and family birthdays, answered
only from the family calendar (data/festivals.json and the birthdays members added).

Pandit ji is a calendar, not an astrologer. Horoscopes, predictions, lucky times, and
health or money advice are politely declined, and a date that is not in the calendar
is never guessed.

The code finds the dates (with their weekdays) that fit the question; Sarvam 105B
only puts them into a warm sentence, so it never has to work out a date itself.
The question is first put into English and the answer back into the asker's
language with Sarvam Translate. No web code here.
"""

from __future__ import annotations

import re
from datetime import date

from rishta.family_days import _next_birthday, calendar, today_ist
from rishta.prep import in_script
from rishta.sarvam import SarvamClient, SarvamError, chat_text

UPCOMING = 6        # the next few days are always given, for "what's next?"
_REL = {0: "grandparent", 1: "parent", 2: "grandchild"}
# Other names people use for the same day.
ALIASES = {"deepavali": "diwali", "divali": "diwali", "rakhi": "rakhi", "sankranti": "sankranti",
           "lohri": "sankranti", "shivratri": "shivaratri", "janmashtami": "janmashtami",
           "dussehra": "dussehra", "dasara": "dussehra", "navratri": "navratri", "ganpati": "ganesh",
           "vinayaka": "ganesh", "vishu": "solar_new_year", "puthandu": "solar_new_year",
           "baisakhi": "solar_new_year", "ekadasi": "ekadashi", "purnima": "purnima",
           "full moon": "purnima", "new year": "new_year", "karva": "karwa", "bhai dooj": "bhai_dooj"}

SYSTEM = (
    "You are 'Pandit ji', a kind helper in a family chat. You are given the only dates you know: "
    "festivals and fasting days from a published panchang, and the family's birthdays, each with "
    "its weekday. Answer in English, in one or two short, warm sentences, copying dates and weekdays "
    "exactly as written. If the answer is not in the dates given, say you don't have it in the "
    "family calendar; never guess. If asked for a horoscope, a prediction, a lucky or auspicious "
    "time (muhurat), or advice about health, money, marriage or exams, say gently that Pandit ji "
    "here only tells the dates of festivals and family days. Say that only when declining, never "
    "after a normal answer. Reply with the answer only."
)


def _fmt(d: date) -> str:
    return f"{d:%A}, {d.day} {d:%B %Y}"


def relevant(question_en: str, members, today: date | None = None) -> list[str]:
    """The calendar lines that fit the question, plus the next few days and every birthday."""
    today = today or today_ist()
    q = question_en.lower()
    keys = {v for k, v in ALIASES.items() if k in q}
    words = set(re.findall(r"[a-z]{4,}", q))
    future = [d for d in calendar()["days"] if date.fromisoformat(d["date"]) >= today]
    picked, seen = [], set()

    def add(d):
        if (d["date"], d["key"]) not in seen:
            seen.add((d["date"], d["key"]))
            picked.append(d)

    for d in future[:UPCOMING]:
        add(d)
    for d in future:
        name = d["en"].lower()
        if d["key"] in keys or words & set(re.findall(r"[a-z]{4,}", name)):
            if d["key"] in ("ekadashi", "purnima") and sum(x["key"] == d["key"] for x in picked) >= 3:
                continue   # "when is Ekadashi?" needs the next few, not all 26
            add(d)
    lines = [f"Today is {_fmt(today)}. The calendar runs to December 2027."]
    for d in sorted(picked, key=lambda d: d["date"]):
        kind = "fasting day" if d["kind"] == "fast" else "festival"
        lines.append(f"- {d['en']} ({d['hi']}), {kind}: {_fmt(date.fromisoformat(d['date']))}.")
    for m in members:
        when = _next_birthday(m.birthday, today) if getattr(m, "birthday", "") else None
        if when:
            who = f"{m.address_as} ({m.name})" if m.address_as else m.name
            lines.append(f"- Birthday of {who}, {_REL.get(m.generation, 'family')}: next on {_fmt(when)}.")
    return lines


def ask(client: SarvamClient, question: str, asker, members, today: date | None = None) -> dict:
    """Returns {"answer" (in the asker's language), "english", "inr"}."""
    question = (question or "").strip()[:300]
    if not question:
        return {"answer": "", "english": "", "inr": 0.0}
    inr = 0.0
    q_en = question
    if not question.isascii():
        try:
            t = client.translate(question, asker.lang if asker.lang != "en-IN" else "hi-IN", "en-IN",
                                 model="sarvam-translate:v1", mode="formal")
            inr += t.inr
            q_en = str(t.data.get("translated_text") or question)
        except SarvamError:
            pass
    called = asker.address_as or asker.name
    msgs = [{"role": "system", "content": SYSTEM + "\n\nDates you know:\n" + "\n".join(relevant(q_en, members, today))},
            {"role": "user", "content": f"{called} asks: {q_en}\nAnswer in English."}]
    try:
        r = client.chat(msgs, max_tokens=200, temperature=0.1)
        inr += r.inr
        english = "I don't have that in the family calendar." if r.mock else chat_text(r).strip().strip('"')
    except SarvamError:
        english = ""
    english = english or "Pandit ji couldn't answer right now. Please ask again in a little while."
    answer = english
    if asker.lang != "en-IN" and not in_script(english, asker.lang):
        try:
            t = client.translate(english, "en-IN", asker.lang, model="sarvam-translate:v1", mode="formal")
            inr += t.inr
            answer = str(t.data.get("translated_text") or english).strip()
        except SarvamError:
            pass
    return {"answer": answer, "english": english, "question_en": q_en, "inr": round(inr, 4)}
