"""The family letter: once a week, a short letter for each person, in their own
language, about what the rest of the family shared.

It is written by an agent that runs on Sarvam (Managed Agents, the API behind
Cowork). The agent is made once, with fixed instructions, and found again by its
name after a restart. Each letter is one session: the week's messages go in (in
English, with who said what), the letter comes back in the reader's language.

The letter only retells what was said. Nothing is added, and a week with no
messages gets no letter.
"""

from __future__ import annotations

import time
import uuid

import httpx

from rishta.languages import LANGUAGES

BASE = "https://chat.sarvamclaw.sarvam.ai"
AGENT_NAME = "rishta-vaani-family-letter-v2"
INSTRUCTIONS = (
    "You write a short weekly letter for one member of a family chat. You get the week's messages "
    "(who said what) and the reader's name, relationship and language. Write 4 to 6 warm, simple "
    "sentences in the reader's language, like a family member catching them up: who shared what, "
    "any request still waiting, anything to ask about on the next call. Use the family words they "
    "use (Nani, Dadaji, Mausi) and the respectful form for elders. Only retell what the messages "
    "say: never add news, feelings or plans that are not there. Keep medicine names, numbers and "
    "'don't' exactly as said. Do not give advice or reminders of your own, and do not say the letter "
    "was sent. Reply with the letter only, no title, no notes."
)
POLL_SECONDS = 60
MAX_LINES = 40

_agent_id: str | None = None


def _headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}", "X-Panja-Origin": "managed_agents",
            "Content-Type": "application/json"}


def _agent(http: httpx.Client, key: str) -> str:
    """The letter agent's id: found by name, or created, saved and made live once."""
    global _agent_id
    if _agent_id:
        return _agent_id
    r = http.get(f"{BASE}/v2/agents", headers=_headers(key), params={"limit": 100})
    r.raise_for_status()
    body = r.json()
    items = body.get("items") or body.get("data") or (body if isinstance(body, list) else [])
    found = next((a for a in items if a.get("name") == AGENT_NAME), None)
    if found:
        _agent_id = found["id"]
        return _agent_id
    r = http.post(f"{BASE}/v2/agents", headers=_headers(key),
                  json={"name": AGENT_NAME, "instructions": INSTRUCTIONS})
    r.raise_for_status()
    aid = r.json()["id"]
    http.post(f"{BASE}/v2/agents/{aid}/versions", headers=_headers(key),
              json={"note": "Weekly family letter"}).raise_for_status()
    http.post(f"{BASE}/v2/agents/{aid}/deploy", headers=_headers(key),
              json={"version": 1}).raise_for_status()
    _agent_id = aid
    return aid


def week_lines(fam, reader_id: str, now: float | None = None) -> list[str]:
    """The last week's messages from everyone else, in English, as 'Name: text'."""
    now = now or time.time()
    out = []
    for msg in fam.messages:
        if msg.sender_id == reader_id or now - msg.ts > 7 * 86400:
            continue
        who = fam.members.get(msg.sender_id)
        name = (f"{who.name} ({who.address_as})" if who and who.address_as else who.name) if who else "Someone"
        en = next((d.text for d in msg.result.deliveries.values() if d.lang == "en-IN"), None)
        out.append(f"{name}: {en or msg.result.source_text}")
    return out[-MAX_LINES:]


_GEN = {0: "grandparent", 1: "parent generation", 2: "grandchild"}


def family_roster(fam, reader) -> str:
    """Who is who, so a family word is read from the speaker's side: when the elder's son
    writes "Maa", he means the elder, who the reader may call Nani."""
    rows = []
    for m in fam.members.values():
        role = _GEN.get(m.generation, "family")
        called = f", called {m.address_as}" if m.address_as else ""
        you = " (the reader)" if m.id == reader.id else ""
        rows.append(f"- {m.name}{you}: {m.gender}, {role}{called}")
    return ("Family (grandparents are the parents of the parent generation and the grandparents "
            "of the grandchildren):\n" + "\n".join(rows) + "\n"
            "A family word in a message (Maa, Papa, beta, Nani) means a person as seen by whoever "
            "said it: work out who it is from the list, and in the letter call that person by "
            "the name or word the reader would use. Never treat it as someone new.")


def write_letter(settings, reader, fam, lines: list[str]) -> dict:
    """Returns {"text", "ms", "by"}. Raises on service errors."""
    t0 = time.perf_counter()
    if not lines:
        return {"text": "", "ms": 0, "by": "nothing to tell yet"}
    if settings.mock:
        return {"text": f"[mock letter for {reader.name}] " + " ".join(lines[:3]), "ms": 0, "by": "mock"}
    key = settings.api_key
    with httpx.Client(timeout=30) as http:
        aid = _agent(http, key)
        r = http.post(f"{BASE}/v1/conversations", headers=_headers(key), json={"agentId": aid})
        r.raise_for_status()
        sid = r.json()["id"]
        who = f"{reader.name}" + (f", called {reader.address_as}" if reader.address_as else "")
        prompt = (f"Reader: {who}. Generation: {'grandparent' if reader.generation == 0 else 'parent' if reader.generation == 1 else 'grandchild'}. "
                  f"Write in: {LANGUAGES[reader.lang]}.\n{family_roster(fam, reader)}\n"
                  "This week's messages:\n" + "\n".join(lines))
        r = http.post(f"{BASE}/v1/responses", headers=_headers(key), json={
            "id": sid, "stream": False,
            "message": {"id": str(uuid.uuid4()), "role": "user", "parts": [{"type": "text", "text": prompt}]}})
        r.raise_for_status()
        rid = r.json().get("responseId") or r.json().get("id")
        status = "in_progress"
        deadline = time.time() + POLL_SECONDS
        while status == "in_progress" and time.time() < deadline:
            time.sleep(1.5)
            s = http.get(f"{BASE}/v1/conversations/{sid}/responses/{rid}/status", headers=_headers(key))
            s.raise_for_status()
            status = s.json().get("status", "in_progress")
        if status != "completed":
            raise RuntimeError(f"the letter agent did not finish ({status})")
        g = http.get(f"{BASE}/v1/conversations/{sid}/responses/{rid}", headers=_headers(key))
        g.raise_for_status()
        out = g.json().get("output", [])
        mine = [o for o in out if o.get("role") == "assistant"] or out
        parts = [p.get("text", "") for o in mine for p in o.get("parts", []) if p.get("type") == "text"]
        parts = [t.replace(prompt, "").strip() for t in parts]
    text = "\n".join(x for x in parts if x).strip()
    if reader.lang != "en-IN":   # a closing note in English ("The letter has been sent") is not the letter
        text = "\n".join(l for l in text.splitlines() if not l.strip() or not l.isascii()).strip()
    return {"text": text, "ms": round((time.perf_counter() - t0) * 1000), "by": "Sarvam agent"}
