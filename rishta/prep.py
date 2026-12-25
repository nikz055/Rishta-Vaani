"""Before you call: what someone has been sharing lately, and a line to open the call with.

For a grandchild about to call Nani: up to three things she said this week, in the
grandchild's own language, and one warm sentence in Nani's language (with English
letters underneath) that the grandchild can say to her themselves.

No web code here, so it runs the same in the server and offline.
"""

from __future__ import annotations

import json
import re
import time

from rishta.languages import LANGUAGES
from rishta.message import Member
from rishta.sarvam import SarvamClient, SarvamError, chat_text

# Unicode block of each language's own script, so "say" is really in her language.
SCRIPT = {"hi-IN": (0x0900, 0x097F), "mr-IN": (0x0900, 0x097F), "bn-IN": (0x0980, 0x09FF),
          "pa-IN": (0x0A00, 0x0A7F), "gu-IN": (0x0A80, 0x0AFF), "od-IN": (0x0B00, 0x0B7F),
          "ta-IN": (0x0B80, 0x0BFF), "te-IN": (0x0C00, 0x0C7F), "kn-IN": (0x0C80, 0x0CFF),
          "ml-IN": (0x0D00, 0x0D7F)}

MAX_LINES = 12          # her most recent messages that we read
MAX_HIGHLIGHTS = 3
WEEK = 7 * 24 * 3600


def in_script(text: str, lang: str) -> bool:
    """Most letters of `text` are in `lang`'s own script (English always passes)."""
    if lang not in SCRIPT:
        return True
    lo, hi = SCRIPT[lang]
    letters = [ch for ch in text if ch.isalpha()]
    ours = sum(lo <= ord(ch) <= hi for ch in letters)
    return bool(letters) and ours / len(letters) >= 0.7


def address_of(person: Member) -> str:
    return person.address_as or person.name


def _prompt(viewer: Member, about: Member, lines: list[dict], native: str) -> list[dict]:
    addr = address_of(about)
    vl, al = LANGUAGES[viewer.lang], LANGUAGES[about.lang]
    said = "\n".join(f"- {x['original']}" for x in lines) or "- (nothing this week)"
    her = "her" if about.gender == "female" else "him"
    system = (
        "You help a family member get ready to call a relative. Reply with JSON only, no other text.\n"
        'Shape: {"highlights": [string], "say": string, "meaning": string}\n'
        f"- highlights: up to {MAX_HIGHLIGHTS} short lines in English, about things {addr} actually said below. "
        f"Only what was said; never invent, never give advice. Put health, worries and questions {addr} asked first. "
        f"Refer to {her} as {addr}. If nothing was said, return [].\n"
        f"- say: ONE short sentence in {al} ONLY, in the {al} script (not {vl}, not English letters), "
        f"that {viewer.name} ({viewer.gender}) would say to {addr} ({about.gender}) to open the call. "
        f"Start with \"{native}\". Ask {her} something caring about the most important "
        "thing above (health first, then a question they asked); if nothing was said, ask how they are. "
        "Respectful (aap form where the language has one), correct gender in verbs, simple everyday words a learner can say.\n"
        "- meaning: that sentence in English."
    )
    user = f"Caller: {viewer.name}. Calls her: {addr}.\nWhat {addr} said recently:\n{said}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _parse(text: str, about: Member, viewer: Member | None = None, native: str = "") -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    say = str(d.get("say") or "").strip()
    meaning = str(d.get("meaning") or "").strip()
    hl = [str(h).strip()[:160] for h in (d.get("highlights") or []) if str(h).strip()][:MAX_HIGHLIGHTS]
    if not say or not meaning or len(say) > 160:
        return None
    if not in_script(say, about.lang):   # in her language and script, not the caller's
        return None
    head, sep, rest = say.partition(",")
    if native and sep and len(head) <= 15 and head.strip() != native:
        say = f"{native},{rest}"         # the model sometimes misspells the address (ननी for नानी)
    return {"highlights": hl, "say": say, "meaning": meaning}


def recent_lines(messages, about_id: str, viewer_id: str, now: float | None = None) -> list[dict]:
    """Her messages from the last week: her own words, and what the viewer read."""
    now = now or time.time()
    out = []
    for msg in messages:
        if msg.sender_id != about_id or now - msg.ts > WEEK:
            continue
        d = msg.result.deliveries.get(viewer_id) or msg.result.deliveries[msg.sender_id]
        out.append({"original": msg.result.source_text, "for_viewer": d.text})
    return out[-MAX_LINES:]


def prepare_call(client: SarvamClient, viewer: Member, about: Member, lines: list[dict]) -> dict:
    t0 = time.perf_counter()
    inr = 0.0
    got = None
    addr = address_of(about)
    native = addr
    if about.lang != "en-IN" and addr.isascii():
        r = client.transliterate(addr, "en-IN", about.lang)
        inr += r.inr
        native = str(r.data.get("transliterated_text") or "").strip() if not r.mock else addr
        if not in_script(native, about.lang):
            native = addr
    for attempt in range(2):     # a second try if the line came back in the wrong language
        try:
            r = client.chat(_prompt(viewer, about, lines, native), max_tokens=450,
                            temperature=0.3 if attempt == 0 else 0.5)
            inr += r.inr
            if r.mock:   # offline: show her own lines so the screen can be tried
                got = {"highlights": [x["for_viewer"] for x in lines][-MAX_HIGHLIGHTS:],
                       "say": "", "meaning": ""}
                break
            got = _parse(chat_text(r), about, viewer, native)
        except SarvamError:
            got = None
        if got:
            break
    if not got or not got["say"]:
        # Nothing this week, or the reply was unusable: a simple warm opener.
        opener = f"{address_of(about)}, how are you? I miss you."
        if about.lang == "en-IN":
            say = opener
        else:
            r = client.translate(opener, "en-IN", about.lang, mode="classic-colloquial",
                                 speaker_gender=viewer.gender.capitalize())
            inr += r.inr
            say = r.data["translated_text"]
        got = {"highlights": (got or {}).get("highlights", []), "say": say,
               "meaning": opener}
    if viewer.lang != "en-IN" and got["highlights"] + [got["meaning"]]:
        # The summary and meaning were written in English: put them in the caller's language.
        out = []
        for line in got["highlights"] + [got["meaning"]]:
            r = client.translate(line, "en-IN", viewer.lang, mode="classic-colloquial",
                                 speaker_gender=viewer.gender.capitalize())
            inr += r.inr
            out.append(str(r.data.get("translated_text") or line).strip())
        got["highlights"], got["meaning"] = out[:-1], out[-1]
    roman = ""
    if about.lang != "en-IN":
        r = client.transliterate(got["say"], about.lang)
        inr += r.inr
        roman = str(r.data.get("transliterated_text") or "").strip()
    return {
        "about": {"id": about.id, "name": about.name, "address_as": address_of(about)},
        "highlights": got["highlights"],
        "say": got["say"],
        "roman": roman,
        "meaning": got["meaning"],
        "lang": about.lang,
        "lang_name": LANGUAGES[about.lang],
        "based_on": len(lines),
        "inr": round(inr, 4),
        "ms": round((time.perf_counter() - t0) * 1000),
    }
