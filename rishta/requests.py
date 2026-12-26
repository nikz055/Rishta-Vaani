"""Request cards: when a message asks someone in the family to do something.

"बेटा, मामा से कहना कि मेरी दवाई लेते आएं" should not get lost in a busy chat. Sarvam 105B
reads the message and, only if it really asks a family member to do something, names who
and what. That person gets a card in their own language; when they tap "I'll do it", the
one who asked hears the promise in theirs.

A quick word check runs first, so ordinary chat ("did you eat?") never calls the model.
No web code here, so it runs the same in the server and offline.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from rishta.message import Member, strip_chatter
from rishta.sarvam import SarvamClient, SarvamError, chat_text
from rishta.turn import translation_settings

MODEL = "sarvam-105b-conversations"

# Words that often come with asking someone to do something. Loose on purpose: the
# model makes the real decision; this only keeps everyday chat away from it.
_ASK = re.compile(
    r"\b(please|pls|can you|could you|tell|ask|bring|call|send|buy|get|pick up|remember|"
    r"don'?t forget|come|visit|book|pay|fix|check)\b|"
    r"कहना|बोलना|बताना|लाना|लाओ|लेते आ|ले आ|भेज|फोन|याद से|ज़रूर|जरूर|कीजिए|करना|करो|"
    r"सोल்ல|வாங்க|கொண்டு|ചെയ്യ|കൊണ്ടു|വിളിക്ക",
    re.I,
)


@dataclass
class Request:
    id: str
    message_id: str
    from_id: str
    to_ids: list[str]               # empty means anyone in the family
    task_en: str                    # "Bring Nani's medicine when you visit on Sunday"
    reply_en: str                   # "I'll bring your medicine when I visit on Sunday."
    task: dict[str, str] = field(default_factory=dict)   # language -> task in it
    status: str = "open"            # "open" | "accepted"
    accepted_by: str = ""
    inr: float = 0.0

    def for_member(self, member_id: str) -> bool:
        return member_id != self.from_id and (not self.to_ids or member_id in self.to_ids)


def looks_like_request(*texts: str) -> bool:
    return any(t and _ASK.search(t) for t in texts)


def _prompt(sender: Member, members: list[Member], text: str) -> list[dict]:
    family = "\n".join(
        f'- id "{m.id}": {m.name}' + (f' (called "{m.address_as}")' if m.address_as else "")
        + (f', pet names {", ".join(m.pet_names)}' if m.pet_names else "")
        for m in members if m.id != sender.id)
    system = (
        "You read one message from a family chat and decide whether it asks a family member to DO "
        "something for someone (bring, buy, call, send, visit, tell someone). Greetings, news, "
        "feelings and simple questions like 'did you eat?' or 'how are you?' are NOT requests. "
        "Care and advice about the listener's own life are NOT requests either: 'take your medicine', "
        "'eat on time', 'sleep early', 'study well', 'wear a sweater'. "
        "If the message only says a general word like beta, बेटा or dear and does not name who should "
        "do it, use [\"anyone\"]. "
        "Reply with JSON only: "
        '{"request": true|false, "to": ["<id>", ...] or ["anyone"], '
        '"task": "<what to do, in English, as an instruction to that person, under 15 words>", '
        '"reply": "<a short first-person English promise from that person to the sender, '
        'under 15 words, speaking to the sender as you, e.g. I\'ll bring your medicine on Sunday.>"}. '
        "'to' is the person who must finally do it: if the sender asks one person to pass a message "
        "to another family member in the list ('tell Mama to bring...'), 'to' is that other member "
        "and the task is what they must do. In 'task' never say 'me' or 'I': name the sender by what "
        f"the family calls them ({sender.address_as or sender.name}). "
        "Use only ids from the list. Keep every name, number, day, time and medicine exactly."
    )
    who = sender.name + (f' (called "{sender.address_as}")' if sender.address_as else "")
    user = f"Family:\n{family}\n\nMessage from {who}:\n{text}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _parse(reply: str, sender: Member, members: list[Member]) -> tuple[list[str], str, str] | None:
    m = re.search(r"\{.*\}", reply or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if d.get("request") is not True:
        return None
    task, promise = str(d.get("task") or "").strip(), str(d.get("reply") or "").strip()
    if not task or not promise or len(task) > 160 or len(promise) > 160:
        return None
    ids = {x.id for x in members if x.id != sender.id}
    to = [str(x) for x in (d.get("to") or [])]
    if "anyone" in to:
        return [], task, promise
    to = [x for x in dict.fromkeys(to) if x in ids]
    return (to, task, promise) if to else None


def _mock_find(sender: Member, members: list[Member], text: str):
    """Offline stand-in for the model: a request word and a family name in the message."""
    if not looks_like_request(text):
        return None
    for m in members:
        if m.id != sender.id and any(w and w.lower() in text.lower()
                                     for w in (m.name, m.address_as, *m.pet_names)):
            return [m.id], text[:120], "I'll do it."
    return None


def named_in(member: Member, text: str, copies: dict[str, str]) -> bool:
    """Is this person actually named in the message, not only guessed from "beta"?

    The original counts when the name is written there. The copies sent to other people count
    too (a name written as राहुल shows as "Rahul" in English), but never the copy sent to the
    person themself: there "बेटा" may already have become their own pet name."""
    words = [w.lower() for w in (member.name, member.address_as, *member.pet_names) if w]
    def has(t: str) -> bool:
        t = (t or "").lower()
        return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", t) for w in words)
    return has(text) or any(has(t) for mid, t in copies.items() if mid != member.id)


def _only_named(found, sender: Member, members: list[Member], text: str, copies: dict[str, str]):
    """Keep a card only for people the message names. With one other person in the family
    there is nobody else it could mean."""
    to, task, promise = found
    others = [m for m in members if m.id != sender.id]
    if not to or len(others) <= 1:
        return found
    by_id = {m.id: m for m in others}
    to = [x for x in to if named_in(by_id[x], text, copies)]
    return (to, task, promise) if to else None


def find_request(client: SarvamClient, sender: Member, members: list[Member], text: str,
                 english: str = "", copies: dict[str, str] | None = None
                 ) -> tuple[list[str], str, str, float] | None:
    """(to_ids, task, reply, cost) if the message asks someone to do something, else None.

    copies: the English copy of the message sent to each listener, by member id."""
    copies = copies or {}
    if not looks_like_request(text, english):
        return None
    if getattr(getattr(client, "s", None), "mock", False):
        found = _mock_find(sender, members, english or text)
        found = found and _only_named(found, sender, members, text, copies)
        return (*found, 0.0) if found else None
    try:
        r = client.chat(_prompt(sender, members, text), model=MODEL, max_tokens=200, temperature=0.1)
    except SarvamError:
        return None
    try:
        found = _parse(chat_text(r), sender, members)
    except SarvamError:
        found = None
    found = found and _only_named(found, sender, members, text, copies)
    return (*found, r.inr) if found else None


def translate_task(client: SarvamClient, task_en: str, langs: set[str],
                   family_words: list[str] = ()) -> tuple[dict[str, str], float]:
    """The task in each language that needs it. Family words the translation left in
    English letters ("Nani") are written in that language's script ("नानी")."""
    out, inr = {"en-IN": task_en}, 0.0
    for lang in sorted(langs - {"en-IN"}):
        try:
            r = client.translate(task_en, "en-IN", lang, **translation_settings(lang, "en-IN"))
            inr += r.inr
            got = strip_chatter(r.data.get("translated_text") or "") or task_en
            for w in family_words:
                if w and re.search(rf"\b{re.escape(w)}\b", got):
                    t = client.transliterate(w, "en-IN", lang)
                    inr += t.inr
                    native = (t.data.get("transliterated_text") or "").strip()
                    if native and not t.mock:
                        got = re.sub(rf"\b{re.escape(w)}\b", native, got)
            out[lang] = got
        except SarvamError:
            out[lang] = out.get(lang) or task_en
    return out, inr
