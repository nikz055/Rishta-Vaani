"""Nani's daily bulletin: the family's day, told to her in her language, like a short radio report.

The family chat moves fast and an elder may not scroll or read. One button gives her
everything the others said today, warmly retold in her language, then spoken by Bulbul.
An open-weight model on Sarvam Token Factory writes it; if that fails, the messages are
simply read out one by one, so she always hears something true.

No web code here, so it runs the same in the server and offline.
"""

from __future__ import annotations

import re
import time
import unicodedata

from rishta.languages import LANGUAGES
from rishta.message import Member
from rishta.prep import in_script
from rishta.sarvam import SarvamClient, SarvamError, chat_text

MODEL = "glm5.3-flash"      # Token Factory
DAY = 24 * 3600
MAX_ITEMS = 20
MAX_CHARS = 900             # about a minute of speech


def todays_items(messages, elder: Member, members: dict, now: float | None = None) -> list[dict]:
    """What the others said in the last day, as the elder reads it."""
    now = now or time.time()
    out = []
    for msg in messages:
        if msg.sender_id == elder.id or now - msg.ts > DAY:
            continue
        d = msg.result.deliveries.get(elder.id) or msg.result.deliveries[msg.sender_id]
        out.append({"who": members[msg.sender_id].name, "kind": msg.kind, "text": d.text})
    return out[-MAX_ITEMS:]


def _plain(elder: Member, items: list[dict]) -> str:
    """No model: each message, one after another, with who sent it."""
    return "\n".join(f"{x['who']}: {x['text']}" for x in items)[:MAX_CHARS]


def _prompt(elder: Member, items: list[dict]) -> list[dict]:
    lang = LANGUAGES[elder.lang]
    said = "\n".join(f"- {x['who']}" + (" (photo)" if x["kind"] == "photo" else "") + f": {x['text']}"
                     for x in items)
    system = (
        f"You read today's family news to an elderly grandmother or grandfather in {lang}. "
        f"Write in {lang} only, in its own script, warm and simple, like a loving grandchild telling them, "
        "addressing them respectfully (aap form where the language has one). "
        "Retell ONLY what the family members said below, using their names. Never invent anything, "
        "never add advice. Keep every number, date, time and medicine exactly. "
        f"At most 6 short sentences, under {MAX_CHARS} characters. Reply with the bulletin text only."
    )
    return [{"role": "system", "content": system},
            {"role": "user", "content": f"Today the family said:\n{said}"}]


def _numbers(text: str) -> set[str]:
    """Every number, with Indian-script digits read as 0-9."""
    plain = "".join(str(unicodedata.digit(ch)) if ch.isdigit() else ch for ch in text)
    return set(re.findall(r"\d+", plain))


def keeps_numbers(items: list[dict], text: str) -> bool:
    """A retelling may change words, never a number, a time or a date."""
    said = set().union(*(_numbers(x["text"]) for x in items)) if items else set()
    return said <= _numbers(text)


def make_bulletin(client: SarvamClient, elder: Member, items: list[dict]) -> dict:
    t0 = time.perf_counter()
    inr, how, text = 0.0, "none", ""
    if items:
        try:
            r = client.chat(_prompt(elder, items), model=MODEL, max_tokens=1500,
                            temperature=0.4, reasoning_effort="low")
            inr += r.inr
            if not r.mock:
                got = chat_text(r).strip().strip('"')
                if (got and len(got) <= MAX_CHARS * 1.3 and in_script(got, elder.lang)
                        and keeps_numbers(items, got)):
                    text, how = got[:int(MAX_CHARS * 1.3)], "retold"
        except SarvamError:
            pass
        if not text:
            text, how = _plain(elder, items), "read out"
    return {"text": text, "count": len(items), "how": how, "lang": elder.lang,
            "inr": round(inr, 4), "ms": round((time.perf_counter() - t0) * 1000)}
