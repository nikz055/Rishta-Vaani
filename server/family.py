"""Family chats: members, messages, voices and live updates. They live in memory and,
when a database is set (server/store.py), are saved there so a restart keeps them.

Each message is processed once (rishta.message), then every member sees it in their
own language. A member's spoken version is made the first time someone plays it,
and kept, so nobody pays for voices that are never heard.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import re
import secrets
import threading
import time
from datetime import datetime, timedelta
from rishta.cost import IST
from dataclasses import dataclass, field

from fastapi import WebSocket

from rishta.languages import LANGUAGES
from rishta.sarvam import SarvamError, wav_duration
from rishta.message import Member, Processed, photo_text, process_message, strip_chatter
from rishta.bulletin import make_bulletin, todays_items
from rishta.family_days import line_en, parse_birthday, upcoming, wish_en
from rishta.family_days import today_ist as today_date
from rishta.pandit import ask as ask_pandit
from rishta.daily_question import make_question, today_ist
from rishta.prep import prepare_call, recent_lines
from rishta.family_letter import week_lines, write_letter
from rishta.requests import Request, find_request, translate_task
from rishta.sample_reply import pick_replier, write_reply

MAX_FAMILIES = 300
SAVE_EVERY_S = 5        # how often changed families are written to the database
RECENT_S = 300          # families used this recently are checked for changes
MAX_MEMBERS = 8
MAX_MESSAGES = 300
VOICE = {"female": "priya", "male": "shubh"}  # Bulbul v3 voices
VOICE_MODEL = "bulbul:v3"
PANDIT_PER_DAY = 20          # questions to Pandit ji per family per day
ROMAN_LANGS = {"hi-IN"}     # languages shown in English letters too


def _id(n: int = 6) -> str:
    return secrets.token_urlsafe(n)


def recent_context(fam: "Family", n: int = 4) -> list[tuple[str, str]]:
    """The last few messages as (sender name, text), in English where an English copy
    exists, so "tell him" or "tell her" can be worked out from what was just said."""
    out = []
    for m in fam.messages[-n:]:
        who = fam.members.get(m.sender_id)
        en = next((d.text for d in m.result.deliveries.values() if d.lang == "en-IN"), None)
        out.append((who.name if who else "Someone", en or m.result.source_text))
    return out


@dataclass
class Message:
    id: str
    sender_id: str
    ts: float
    kind: str                       # "voice" | "text" | "photo"
    result: Processed
    original_audio: bytes | None = None
    photo: bytes | None = None
    request: Request | None = None
    answers: str = ""                           # id of the daily question this answers
    plain: dict = field(default_factory=dict)   # language -> what plain translation gave
    voices: dict = field(default_factory=dict)   # member id -> wav bytes
    roman: dict = field(default_factory=dict)    # (language, text) -> the text in English letters
    simulated: bool = False                      # a sample family's reply, written by AI

    def request_view(self, fam: "Family", member_id: str) -> dict | None:
        q = self.request
        if q is None:
            return None
        me = fam.members[member_id]
        asker = fam.members[q.from_id]
        to = [fam.members[i] for i in q.to_ids if i in fam.members]
        done = fam.members.get(q.accepted_by)
        return {
            "id": q.id,
            "from": asker.address_as or asker.name,
            "to": [m.name for m in to] or ["anyone"],
            "task": q.task.get(me.lang) or q.task_en,
            "for_me": q.for_member(member_id),
            "status": q.status,
            "accepted_by": done.name if done else "",
        }

    def view_for(self, fam: "Family", member_id: str) -> dict:
        sender = fam.members[self.sender_id]
        d = self.result.deliveries.get(member_id) or self.result.deliveries[self.sender_id]
        mine = member_id == self.sender_id
        base = f"/api/families/{fam.id}/messages/{self.id}"
        return {
            "id": self.id,
            "ts": self.ts,
            "kind": self.kind,
            "mine": mine,
            "from": {"id": sender.id, "name": sender.name, "address_as": sender.address_as,
                     "generation": sender.generation, "gender": sender.gender},
            "text": d.text,
            "lang": d.lang,
            "lang_name": LANGUAGES[d.lang],
            "translated": d.translated,
            "original_text": self.result.source_text,
            "original_lang": self.result.source_lang,
            "original_lang_name": LANGUAGES[self.result.source_lang],
            "notes": d.notes,
            "may_have_lost": d.lost,
            "heard_by": self.result.heard_by,
            "model": d.model,
            "same_meaning": d.same_meaning,
            "checked": getattr(d, "checked", []),
            "original_url": f"{base}/original" if self.original_audio else None,
            "photo_url": f"{base}/photo" if self.photo else None,
            "photo_kind": ("pdf" if self.photo.startswith(b"%PDF") else "image") if self.photo else None,
            "request": self.request_view(fam, member_id),
            "answers": fam.question_text(self.answers, member_id),
            "sample_reply": self.simulated,
            "voice_url": f"{base}/voice?m={member_id}",
            "stages_ms": self.result.stages_ms,
            "total_ms": self.result.total_ms,
            "inr": self.result.inr,
        }


@dataclass
class Family:
    id: str
    name: str
    members: dict[str, Member]
    messages: list[Message] = field(default_factory=list)
    sockets: dict[str, set] = field(default_factory=dict)
    preps: dict = field(default_factory=dict)
    bulletins: dict = field(default_factory=dict)  # member id -> {"key", "data", "voice"}
    questions: dict = field(default_factory=dict)  # question id -> the day's question
    sample: bool = False  # made by "Open a sample family", for people trying the app
    own_voices: dict = field(default_factory=dict)  # member id -> {"voice_id", "consented_at"}
    letters: dict = field(default_factory=dict)     # member id -> {"key", "data"}
    agent_key: str = field(default_factory=lambda: secrets.token_urlsafe(9))  # for the voice helper's tools
    joined: dict = field(default_factory=dict)      # member id -> when they joined

    def question_text(self, qid: str, member_id: str) -> str:
        q = self.questions.get(qid) if qid else None
        if not q:
            return ""
        return q["text"].get(member_id) or q["en"]

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "sample": self.sample,
                "members": [{**m.public(), "own_voice": m.id in self.own_voices}
                            for m in self.members.values()]}


def _member(m: dict) -> Member:
    return Member(
        id=_id(4),
        name=str(m.get("name", "")).strip()[:30],
        gender=m.get("gender", ""),
        generation=int(m.get("generation", -1)),
        lang=m.get("lang", ""),
        address_as=str(m.get("address_as", "")).strip()[:20],
        pet_names=tuple(str(x).strip()[:20] for x in (m.get("pet_names") or ()) if str(x).strip())[:3],
        birthday=parse_birthday(str(m.get("birthday", ""))),
    )


SAMPLE_REPLIES_PER_DAY = 25
QUIET_DAYS = 3          # after this many days without a message, a gentle nudge to write to Nani
SAMPLE_MEMBERS = [
    {"name": "Ananya", "gender": "female", "generation": 2, "lang": "en-IN", "pet_names": ["Annu"]},
    {"name": "Meena", "gender": "female", "generation": 0, "lang": "hi-IN", "address_as": "Nani"},
    {"name": "Karthik", "gender": "male", "generation": 2, "lang": "ta-IN"},
    {"name": "Rahul", "gender": "male", "generation": 1, "lang": "en-IN", "address_as": "Mama"},
]


log = logging.getLogger("rishta.family")


class FamilyHub:
    def __init__(self, get_client, limiter=None, store=None):
        self.get_client = get_client
        self.limiter = limiter
        self.families: dict[str, Family] = {}
        self._voice_lock = threading.Lock()
        self.store = store
        self._used: dict[str, float] = {}       # family id -> when it was last used
        self._said: dict = {}                    # (text, lang) -> translated family-day line
        self._pandit_used: dict = {}             # (family id, day) -> questions asked
        self._sample_replies: dict = {}          # (family id, day) -> sample replies written
        self._sent: dict = {}   # (family id, sender id, client id) -> message id, so a resend is not a duplicate
        self._saved: dict[str, str] = {}        # family id -> hash of what the database holds
        if store is not None:
            for fam in store.load_all():
                self.families[fam.id] = fam
                self._used[fam.id] = 0.0
                self._saved[fam.id] = ""
            log.info("Loaded %d family chats from the database", len(self.families))

    # ---- keeping chats across restarts -------------------------------------------

    def _touch(self, fam: Family) -> None:
        self._used[fam.id] = time.time()

    def flush(self, everything: bool = False) -> int:
        """Write families that changed since they were last saved. Returns how many."""
        if self.store is None:
            return 0
        from server.store import snapshot
        since = time.time() - RECENT_S
        rows = []
        for fid, fam in list(self.families.items()):
            if not everything and self._used.get(fid, 0) < since:
                continue
            data = snapshot(fam)
            digest = hashlib.sha256(data).hexdigest()
            if self._saved.get(fid) != digest:
                rows.append((fid, fam.sample, data, digest))
        if rows:
            self.store.save_many([(fid, sample, data) for fid, sample, data, _ in rows])
            for fid, _, _, digest in rows:
                self._saved[fid] = digest
        return len(rows)

    async def keep_saving(self) -> None:
        """Runs for the life of the server: save what changed every few seconds."""
        while True:
            await asyncio.sleep(SAVE_EVERY_S)
            try:
                await asyncio.to_thread(self.flush)
            except Exception as e:      # the database is away: keep the chat working, try again
                log.warning("Couldn't save family chats: %s", type(e).__name__)

    def _make_room(self) -> None:
        """At the limit, the sample family nobody has used for longest makes way."""
        samples = [f for f in self.families.values() if f.sample]
        if len(self.families) < MAX_FAMILIES or not samples:
            return
        oldest = min(samples, key=lambda f: self._used.get(f.id, 0))
        self.families.pop(oldest.id, None)
        self._used.pop(oldest.id, None)
        self._saved.pop(oldest.id, None)
        if self.store is not None:
            try:
                self.store.delete(oldest.id)
            except Exception:
                pass

    # ---- setup -------------------------------------------------------------

    def create(self, name: str, members: list[dict]) -> Family:
        self._make_room()
        if len(self.families) >= MAX_FAMILIES:
            raise OverflowError("Too many family chats on this server right now. Please try later.")
        if not 1 <= len(members) <= MAX_MEMBERS:
            raise ValueError(f"A family chat has 1 to {MAX_MEMBERS} people.")
        built: dict[str, Member] = {}
        for m in members:
            member = _member(m)
            built[member.id] = member
        fam = Family(id=_id(6), name=(name or "Our family").strip()[:40], members=built)
        fam.joined = {mid: time.time() for mid in built}
        self.families[fam.id] = fam
        self._touch(fam)
        return fam

    def create_sample(self) -> Family:
        """A ready-made family, so someone trying the app can start in one tap."""
        soon = today_date() + timedelta(days=5)   # so a new visitor sees a birthday coming up
        members = [dict(m, birthday=f"{soon.month:02d}-{soon.day:02d}") if m["name"] == "Ananya" else m
                   for m in SAMPLE_MEMBERS]
        fam = self.create("Sharma family", members)
        fam.sample = True
        return fam

    def add_member(self, fam: Family, data: dict) -> Member:
        """Someone opened the family link and said who they are."""
        if len(fam.members) >= MAX_MEMBERS:
            raise OverflowError(f"This family chat is full ({MAX_MEMBERS} people).")
        member = _member(data)
        fam.members[member.id] = member
        if not hasattr(fam, "joined"):          # families saved before this field existed
            fam.joined = {}
        fam.joined[member.id] = time.time()
        return member

    def nudge(self, fam: Family, member_id: str, now: float | None = None) -> dict | None:
        """A gentle reminder for a grandchild or parent who hasn't written in a while:
        "You haven't talked to Nani since Tuesday." None when there is nothing to say."""
        me = fam.members.get(member_id)
        if me is None or me.generation == 0:
            return None
        elders = [m for m in fam.members.values() if m.generation == 0 and m.id != member_id]
        if not elders:
            return None
        mine = [msg.ts for msg in fam.messages if msg.sender_id == member_id]
        last = max(mine) if mine else getattr(fam, "joined", {}).get(member_id)
        if last is None:
            return None
        now = time.time() if now is None else now
        days = int((now - last) // 86400)
        if days < QUIET_DAYS:
            return None
        elder = elders[0]
        day = datetime.fromtimestamp(last, IST)
        return {"elder": elder.address_as or elder.name, "days": days,
                "since": day.strftime("%A") if days < 7 else day.strftime("%d %B").lstrip("0")}

    def get(self, family_id: str) -> Family | None:
        fam = self.families.get(family_id)
        if fam is not None:
            self._touch(fam)
        return fam

    # ---- messages ----------------------------------------------------------

    async def send(self, fam: Family, sender_id: str, *, audio: bytes | None = None,
                   text: str | None = None, photo: bytes | None = None,
                   accepting: str | None = None, answering: str = "",
                   simulated: bool = False, cid: str = "") -> Message:
        key = (fam.id, sender_id, cid) if cid else None
        if key in self._sent:   # the phone sent it again after a failed reply: same message
            done = next((x for x in fam.messages if x.id == self._sent[key]), None)
            if done is not None:
                return done
        sender = fam.members[sender_id]
        kind = "photo" if photo else "voice" if audio else "text"
        await self.broadcast(fam, {"type": "composing", "from": sender.name, "kind": kind},
                             skip=sender_id)
        try:
            result = await asyncio.to_thread(self._process, sender, fam, audio, text, photo)
        except Exception:
            await self.broadcast(fam, {"type": "composing_done", "from": sender.name})
            raise
        msg = Message(id=_id(5), sender_id=sender_id, ts=time.time(),
                      kind=kind, result=result, original_audio=audio, photo=photo,
                      answers=answering if answering in fam.questions else "",
                      simulated=simulated)
        fam.messages.append(msg)
        del fam.messages[:-MAX_MESSAGES]
        if key:
            self._sent[key] = msg.id
            if len(self._sent) > 5000:
                for k in list(self._sent)[:1000]:
                    del self._sent[k]
        for mid in fam.members:
            await self.push(fam, mid, {"type": "message", "message": msg.view_for(fam, mid)})
        mock = getattr(self.get_client().s, "mock", False)
        if accepting is None:
            job = self._spot_request(fam, msg)
            if mock:
                await job                       # offline: at once, so tests see it
            else:
                asyncio.create_task(job)        # live: never slows the message down
        if fam.sample and not simulated and accepting is None and self._may_reply(fam):
            job = self._sample_reply(fam, msg)
            if mock:
                await job
            else:
                asyncio.create_task(job)
        return msg

    def _may_reply(self, fam: Family) -> bool:
        """A daily cap on sample replies per family, so a busy tester can't run up costs."""
        key = (fam.id, today_date().isoformat())
        used = self._sample_replies.get(key, 0)
        if used >= SAMPLE_REPLIES_PER_DAY:
            return False
        self._sample_replies[key] = used + 1
        return True

    async def _sample_reply(self, fam: Family, msg: Message) -> None:
        """In the sample family someone answers back, in their own language, so a tester
        sees both sides of the chat without opening a second screen."""
        try:
            client, members = self.get_client(), list(fam.members.values())
            sender = fam.members[msg.sender_id]
            english = next((d.text for d in msg.result.deliveries.values() if d.lang == "en-IN"), "")
            replier = pick_replier(sender, members, msg.result.source_text, english)
            if replier is None:
                return
            said = english or msg.result.source_text
            text, _ = await asyncio.to_thread(write_reply, client, replier, sender, said, recent_context(fam))
            if not getattr(client.s, "mock", False):
                await asyncio.sleep(1.2)        # a moment, as if typing
            await self.send(fam, replier.id, text=text, simulated=True)
        except Exception:
            log.exception("sample reply failed")

    async def _spot_request(self, fam: Family, msg: Message) -> None:
        """If the message asks someone to do something, attach a request card and push it."""
        try:
            await asyncio.to_thread(self._make_request, fam, msg)
        except Exception:
            return
        if msg.request is not None:
            for mid in fam.members:
                await self.push(fam, mid, {"type": "request", "message_id": msg.id,
                                           "request": msg.request_view(fam, mid)})

    def _make_request(self, fam: Family, msg: Message) -> None:
        client = self.get_client()
        sender = fam.members[msg.sender_id]
        members = list(fam.members.values())
        copies = {mid: d.text for mid, d in msg.result.deliveries.items() if d.lang == "en-IN"}
        english = next(iter(copies.values()), "")
        found = find_request(client, sender, members, msg.result.source_text, english, copies)
        if found is None:
            return
        to, task_en, reply_en, inr = found
        words = [w for m in members for w in (m.address_as, m.name, *m.pet_names) if w]
        task, more = translate_task(client, task_en, {m.lang for m in members}, words)
        msg.request = Request(id=_id(5), message_id=msg.id, from_id=sender.id, to_ids=to,
                              task_en=task_en, reply_en=reply_en, task=task, inr=inr + more)

    async def accept(self, fam: Family, message_id: str, member_id: str) -> Message:
        """The asked person taps "I'll do it": the card closes for everyone, and a real
        message goes back to the asker, so they read and hear the promise in their language."""
        msg = self.find(fam, message_id)
        q = msg.request if msg else None
        if q is None:
            raise KeyError("No request on that message.")
        if not q.for_member(member_id):
            raise PermissionError("This request was for someone else.")
        if q.status != "open":
            raise ValueError("Someone already said they'll do it.")
        q.status, q.accepted_by = "accepted", member_id
        for mid in fam.members:
            await self.push(fam, mid, {"type": "request", "message_id": msg.id,
                                       "request": msg.request_view(fam, mid)})
        asker = fam.members[q.from_id]
        text = f"{asker.address_as or asker.name}, {q.reply_en.strip()}"
        return await self.send(fam, member_id, text=text, accepting=q.id)

    def _process(self, sender: Member, fam: Family, audio, text, photo) -> Processed:
        client, members = self.get_client(), list(fam.members.values())
        if photo is None:
            return process_message(client, sender, members, audio=audio, text=text,
                                   context=recent_context(fam))
        # A photo of a letter, invitation or note: Document AI reads it, then it goes
        # to everyone like a message, each in their own language.
        r = client.read_photo(photo, language=sender.lang)
        words = photo_text(r.data.get("markdown", ""))
        if not words:
            raise ValueError("Couldn't read any words in that. Try a closer, brighter picture, or a PDF with text.")
        result = process_message(client, sender, members, text=words, from_photo=True)
        result.stages_ms = {"read_photo": r.latency_ms, **result.stages_ms}
        result.heard_by = "Document AI"
        result.total_ms += r.latency_ms
        result.inr += r.inr
        return result

    def plain(self, fam: Family, msg: Message, member_id: str) -> dict:
        """What one plain translation call (default settings, no family profile, no
        checks) gives for this message, to compare with what this member got."""
        d = msg.result.deliveries.get(member_id)
        if d is None or not d.translated:
            raise ValueError("This message wasn't translated for you.")
        if d.lang not in msg.plain:
            r = self.get_client().translate(msg.result.source_text, msg.result.source_lang, d.lang)
            msg.plain[d.lang] = strip_chatter(r.data.get("translated_text") or "")
        text = msg.plain[d.lang]
        return {"plain": text, "same": text.strip().rstrip(".।") == d.text.strip().rstrip(".।")}

    def english_letters(self, fam: Family, msg: Message, member_id: str) -> dict:
        """The Indian-language text this member sees on a message, written in English
        letters, for family who understand the language but can't read the script:
        what they got ("say") and the original under a translation ("orig")."""
        d = msg.result.deliveries.get(member_id) or msg.result.deliveries[msg.sender_id]
        out = {"say": None, "orig": None}
        wanted = [("say", d.lang, d.text)]
        if d.translated:
            wanted.append(("orig", msg.result.source_lang, msg.result.source_text))
        for slot, lang, text in wanted:
            # Hindi only for now: other languages came back with words dropped or mangled.
            if lang not in ROMAN_LANGS or not text or not re.search(r"[^\x00-\x7f]", text):
                continue
            key = (lang, text)
            if key not in msg.roman:
                r = self.get_client().transliterate(text, lang, "en-IN")
                msg.roman[key] = (r.data.get("transliterated_text") or "").strip()
            out[slot] = msg.roman[key] or None
        return out

    def find(self, fam: Family, message_id: str) -> Message | None:
        return next((m for m in fam.messages if m.id == message_id), None)

    def voice(self, fam: Family, msg: Message, member_id: str) -> bytes:
        """The message spoken in this member's language, in a voice matching the sender."""
        with self._voice_lock:
            if member_id in msg.voices:
                return msg.voices[member_id]
        d = msg.result.deliveries.get(member_id) or msg.result.deliveries[msg.sender_id]
        listener = fam.members.get(member_id)
        slow = listener is not None and listener.is_elder
        sender = fam.members[msg.sender_id]
        wav = None
        own = fam.own_voices.get(sender.id)
        if own:   # the sender recorded their voice, with consent: speak in it
            try:
                r = self.get_client().speak_as(d.text, own["voice_id"], d.lang, pace=0.9 if slow else 1.0)
                wav = base64.b64decode(r.data.get("audio_b64") or r.data.get("audio") or "")
            except SarvamError:
                wav = None
        if not wav:
            r = self.get_client().tts(d.text, d.lang, model=VOICE_MODEL,
                                      speaker=VOICE[sender.gender], pace=0.9 if slow else 1.0)
            wav = base64.b64decode(r.data["audios"][0])
        with self._voice_lock:
            msg.voices[member_id] = wav
        return wav

    # ---- the weekly family letter (a Sarvam agent) -----------------------------

    def letter(self, fam: Family, member_id: str) -> dict:
        """This week's letter for one member, in their language. Kept until a new
        message arrives, so opening it twice costs nothing."""
        reader = fam.members[member_id]
        lines = week_lines(fam, member_id)
        key = (len(fam.messages), fam.messages[-1].id if fam.messages else "")
        cached = fam.letters.get(member_id)
        if cached and cached["key"] == key:
            return cached["data"]
        data = write_letter(self.get_client().s, reader, fam, lines)
        fam.letters[member_id] = {"key": key, "data": data}
        return data

    # ---- your own voice (Content Studio voice cloning) ------------------------

    def save_own_voice(self, fam: Family, member_id: str, audio: bytes) -> None:
        """Clone this member's voice from a short clip they recorded after ticking the
        consent box, so their messages are read to the family in their own voice, in
        each listener's language. Messages already spoken keep their old voice."""
        seconds = wav_duration(audio) or 0
        if not 6 <= seconds <= 20:
            raise ValueError("Please record 10 to 15 seconds of your voice.")
        m = fam.members[member_id]
        r = self.get_client().create_voice(audio, f"rv-{fam.id}-{m.id}", m.lang)
        voice_id = (r.data.get("data") or {}).get("voice_id") or r.data.get("voice_id")
        if not voice_id:
            raise ValueError("Couldn't save your voice. Please try again.")
        fam.own_voices[member_id] = {"voice_id": voice_id, "consented_at": time.time()}

    def remove_own_voice(self, fam: Family, member_id: str) -> None:
        fam.own_voices.pop(member_id, None)

    # ---- before you call ------------------------------------------------------

    def prep(self, fam: Family, viewer_id: str, about_id: str) -> dict:
        """What `about` shared this week, for `viewer`, and a line to open the call with."""
        viewer, about = fam.members[viewer_id], fam.members[about_id]
        lines = recent_lines(fam.messages, about_id, viewer_id)
        prep = prepare_call(self.get_client(), viewer, about, lines)
        fam.preps[(viewer_id, about_id)] = {"prep": prep, "voices": {}}
        return prep

    def prep_voice(self, fam: Family, viewer_id: str, about_id: str, slow: bool) -> bytes | None:
        """The opening line spoken in her language, in a voice like the caller's, normal or slow."""
        entry = fam.preps.get((viewer_id, about_id))
        if not entry:
            return None
        if slow in entry["voices"]:
            return entry["voices"][slow]
        p, viewer = entry["prep"], fam.members[viewer_id]
        r = self.get_client().tts(p["say"], p["lang"], model=VOICE_MODEL,
                                  speaker=VOICE[viewer.gender], pace=0.7 if slow else 0.95)
        wav = base64.b64decode(r.data["audios"][0])
        entry["voices"][slow] = wav
        return wav

    # ---- a question a day for the elder ------------------------------------------

    def question(self, fam: Family, member_id: str) -> dict | None:
        """Today's question for the family's elder, in this member's language. Made once a day
        per family, the first time anyone opens the chat."""
        day = today_ist()
        q = next((v for v in fam.questions.values() if v["day"] == day), None)
        if q is None:
            members = list(fam.members.values())
            made = make_question(self.get_client(), fam.id, members, day)
            if made is None:
                return None
            # members who joined later get it in their language too, on their first look
            q = {**made, "id": _id(4), "voices": {}}
            fam.questions[q["id"]] = q
            for old in sorted(fam.questions.values(), key=lambda v: v["day"])[:-7]:
                fam.questions.pop(old["id"], None)
        if member_id not in q["text"]:
            refreshed = make_question(self.get_client(), fam.id, list(fam.members.values()), day)
            if refreshed:
                q["text"].update(refreshed["text"])
                q["lang"].update(refreshed["lang"])
        answers = [m for m in fam.messages if m.answers == q["id"]]
        elder = fam.members.get(q["elder_id"])
        return {
            "id": q["id"],
            "day": q["day"],
            "text": q["text"].get(member_id) or q["en"],
            "for_me": member_id == q["elder_id"],
            "about": q["about"],
            "elder_name": elder.name if elder else "",
            "answered": bool(answers),
            "answer_ids": [m.id for m in answers],
            "voice_url": f"/api/families/{fam.id}/question/voice?m={member_id}",
        }

    def question_voice(self, fam: Family, member_id: str) -> bytes | None:
        """Today's question read aloud to the elder in her language, gently."""
        day = today_ist()
        q = next((v for v in fam.questions.values() if v["day"] == day), None)
        if q is None or member_id not in q["text"]:
            return None
        cache = q.setdefault("voices", {})
        if member_id not in cache:
            me = fam.members[member_id]
            r = self.get_client().tts(q["text"][member_id], me.lang, model=VOICE_MODEL,
                                      speaker="priya", pace=0.9 if me.is_elder else 1.0)
            cache[member_id] = base64.b64decode(r.data["audios"][0])
        return cache[member_id]

    # ---- family days (festivals, fasts, birthdays) ----------------------------

    def _in(self, text: str, lang: str) -> str:
        """English into a member's language, remembered (the same lines come up all day)."""
        if not text or lang == "en-IN":
            return text
        key = (text, lang)
        if key not in self._said:
            # Sarvam Translate: Mayura kept English words ("Ananya का birthday") and turned
            # kites into butterflies in Tamil on these lines (checked 27 Dec).
            r = self.get_client().translate(text, "en-IN", lang, model="sarvam-translate:v1", mode="formal")
            self._said[key] = str(r.data.get("translated_text") or text).strip()
            if len(self._said) > 2000:
                self._said.pop(next(iter(self._said)))
        return self._said[key]

    def _roman(self, text: str, lang: str) -> str:
        key = ("roman", text, lang)
        if key not in self._said:
            r = self.get_client().transliterate(text, lang)
            self._said[key] = "" if r.mock else str(r.data.get("transliterated_text") or "").strip()
        return self._said[key]

    def _wish(self, wish: str, elder: Member) -> dict:
        """"Happy Holi!" for the elder in her language, ending with what the family calls
        her, written as the family writes it (not "nanny" in English letters)."""
        call = elder.address_as or elder.name
        core = self._in(wish, elder.lang).rstrip("!।. ")
        if elder.lang == "en-IN":
            return {"to": call, "lang": elder.lang, "text": f"{wish[:-1]}, {call}!", "roman": ""}
        k = ("name", call, elder.lang)
        if k not in self._said:
            r = self.get_client().transliterate(call, "en-IN", elder.lang)
            self._said[k] = call if r.mock else str(r.data.get("transliterated_text") or call).strip()
        roman = self._roman(core, elder.lang).rstrip("!. ")
        return {"to": call, "lang": elder.lang, "text": f"{core}, {self._said[k]}!",
                "roman": f"{roman}, {call}!" if roman else ""}

    def family_days(self, fam: Family, member_id: str) -> dict:
        """The next few family days, each in this member's language, with a wish for the
        elder on the day itself."""
        me = fam.members[member_id]
        elder = next((m for m in fam.members.values() if m.is_elder and m.id != member_id), None)
        items = []
        for e in upcoming(fam.members.values()):
            item = {"key": e["key"], "kind": e["kind"], "date": e["date"], "in_days": e["in_days"],
                    "text": self._in(line_en(e, me, fam.members, elder), me.lang)}
            if wish_en(e, me, elder, fam.members):
                item["wish"] = self._wish(e["wish"], elder)
            items.append(item)
        return {"items": items, "source": "Drik Panchang (festivals) and the family's birthdays"}

    def days_voice(self, fam: Family, member_id: str, key: str) -> bytes | None:
        """Today's wish for the elder, spoken in the elder's language, so the grandchild
        can hear how to say it."""
        item = next((i for i in self.family_days(fam, member_id)["items"]
                     if i["key"] == key and i.get("wish")), None)
        if item is None:
            return None
        k = ("voice", item["wish"]["text"], item["wish"]["lang"])
        if k not in self._said:
            r = self.get_client().tts(item["wish"]["text"], item["wish"]["lang"], model=VOICE_MODEL,
                                      speaker="priya", pace=0.85)
            self._said[k] = base64.b64decode(r.data["audios"][0])
        return self._said[k]

    def ask_pandit(self, fam: Family, member_id: str, text: str = "", audio: bytes | None = None) -> dict:
        """A question about festivals or family days, by voice or typed, answered from the
        family calendar in the asker's language."""
        me = fam.members[member_id]
        day = today_ist()
        used = self._pandit_used.get((fam.id, day), 0)
        if used >= PANDIT_PER_DAY:
            raise OverflowError("Pandit ji has answered enough questions for today. Please ask tomorrow.")
        self._pandit_used[(fam.id, day)] = used + 1
        if audio:
            r = self.get_client().stt(audio, filename="question.wav", language_code=me.lang)
            text = str(r.data.get("transcript") or "").strip()
            if not text:
                return {"question": "", "answer": "", "id": ""}
        got = ask_pandit(self.get_client(), text, me, list(fam.members.values()))
        aid = _id(6)
        self._said[("pandit", aid)] = (got["answer"], me.lang, fam.id)
        return {"question": text, "answer": got["answer"], "id": aid}

    def pandit_voice(self, fam: Family, answer_id: str) -> bytes | None:
        saved = self._said.get(("pandit", answer_id))
        if not saved or saved[2] != fam.id or not saved[0]:
            return None
        k = ("pandit-voice", answer_id)
        if k not in self._said:
            r = self.get_client().tts(saved[0], saved[1], model=VOICE_MODEL, speaker="priya", pace=0.9)
            self._said[k] = base64.b64decode(r.data["audios"][0])
        return self._said[k]

    def days_line(self, fam: Family, member_id: str) -> str:
        """The coming week's family days as one short paragraph, for the elder's news."""
        days = self.family_days(fam, member_id)["items"]
        return " ".join([d["text"] for d in days if d["in_days"] <= 7][:2])

    # ---- the daily bulletin ---------------------------------------------------

    def bulletin(self, fam: Family, member_id: str) -> dict:
        """Today's family news for this member, retold in their language. Made again only
        when something new was said."""
        me = fam.members[member_id]
        items = todays_items(fam.messages, me, fam.members)
        key = (today_ist(),) + tuple(m.id for m in fam.messages if m.sender_id != member_id)[-20:]
        cached = fam.bulletins.get(member_id)
        if cached and cached["key"] == key:
            return cached["data"]
        data = make_bulletin(self.get_client(), me, items)
        try:
            days = self.days_line(fam, member_id)
        except Exception:   # a calendar line must never stop the news
            days = ""
        if days:
            data = {**data, "text": (days + "\n" + data["text"]).strip(), "days": days}
        fam.bulletins[member_id] = {"key": key, "data": data, "voice": None}
        return data

    def bulletin_voice(self, fam: Family, member_id: str) -> bytes | None:
        entry = fam.bulletins.get(member_id)
        if not entry or not entry["data"]["text"]:
            return None
        if entry["voice"] is None:
            me = fam.members[member_id]
            r = self.get_client().tts(entry["data"]["text"], me.lang, model=VOICE_MODEL,
                                      speaker="priya", pace=0.9 if me.is_elder else 1.0)
            entry["voice"] = base64.b64decode(r.data["audios"][0])
        return entry["voice"]

    # ---- live updates --------------------------------------------------------

    def join(self, fam: Family, member_id: str, ws: WebSocket) -> None:
        fam.sockets.setdefault(member_id, set()).add(ws)

    def leave(self, fam: Family, member_id: str, ws: WebSocket) -> None:
        fam.sockets.get(member_id, set()).discard(ws)

    def online(self, fam: Family) -> list[str]:
        return [mid for mid, socks in fam.sockets.items() if socks]

    async def push(self, fam: Family, member_id: str, event: dict) -> None:
        for ws in list(fam.sockets.get(member_id, ())):
            try:
                await ws.send_json(event)
            except Exception:
                fam.sockets[member_id].discard(ws)

    async def broadcast(self, fam: Family, event: dict, skip: str | None = None) -> None:
        for mid in fam.members:
            if mid != skip:
                await self.push(fam, mid, event)
