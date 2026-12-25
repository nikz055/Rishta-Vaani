"""Call rooms: an elder and a grandchild on two devices, one turn at a time.

Everything lives in memory. A room holds the two sides' languages, their open
sockets, a queue of recordings waiting to be translated, and the captions so far.

The floor is turn-aware, not full duplex:
  open         -> either person may start speaking
  translating  -> a recording is being turned into the other language
  playing      -> the listener's device is playing the translation
Both microphones stay paused until the floor is open again, which happens when
the listener's page reports "played" (or a timeout passes, so a lost message
never freezes the call). A recording that arrives while the floor is busy waits
in the queue and goes next.

Protocol (JSON text frames, plus one binary frame per finished recording):
  client -> server   <binary WAV>                 a finished recording
                     {"type": "played", "turn": id}
                     {"type": "speaking", "on": bool}
                     {"type": "ping"}
  server -> client   hello, state, turn, peer, peer_speaking, error, pong
"""

import asyncio
import base64
import binascii
import json
import logging
import re
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

from fastapi import WebSocket, WebSocketDisconnect

from rishta import cost
from rishta.languages import GENDERS, check_language
from rishta.sarvam import SarvamClient, SarvamError, wav_duration
from rishta.turn import translate_turn

log = logging.getLogger(__name__)

ROLES = ("elder", "grandchild")
ROOM_ID = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
MAX_AUDIO_BYTES = 2 * 1024 * 1024   # about 60 s of 16 kHz mono WAV
MAX_QUEUE = 4
HISTORY = 50
ROOM_IDLE_SECONDS = 6 * 3600        # empty rooms older than this are dropped
MAX_ROOMS = 500

# WebSocket close codes the page understands.
CLOSE_REPLACED = 4000    # the same link was opened on another screen
CLOSE_BAD_ROLE = 4400
CLOSE_NO_ROOM = 4404


def other(role: str) -> str:
    return "grandchild" if role == "elder" else "elder"


@dataclass
class Side:
    lang: str
    gender: str
    ws: WebSocket | None = None
    speaking: bool = False

    def public(self) -> dict:
        return {"lang": self.lang, "gender": self.gender}


@dataclass
class Pending:
    """A translated turn waiting for the listener to finish playing it."""

    turn: dict            # the caption plus audio_b64
    listener: str
    seconds: float
    deadline: float
    played: asyncio.Event = field(default_factory=asyncio.Event)


class Room:
    def __init__(self, room_id: str, elder: Side, grandchild: Side):
        self.id = room_id
        self.sides = {"elder": elder, "grandchild": grandchild}
        self.queue: deque[tuple[str, bytes]] = deque()
        self.floor = "open"
        self.speaker: str | None = None
        self.pending: Pending | None = None
        self.history: list[dict] = []
        self.worker: asyncio.Task | None = None
        self.next_turn = 1
        self.inr = 0.0
        self.last_active = time.time()

    def online(self, role: str) -> bool:
        return self.sides[role].ws is not None

    def empty(self) -> bool:
        return not any(self.online(r) for r in ROLES)

    def state(self) -> dict:
        return {"type": "state", "floor": self.floor, "speaker": self.speaker,
                "queued": len(self.queue)}

    async def send(self, role: str, msg: dict) -> None:
        ws = self.sides[role].ws
        if ws is None:
            return
        try:
            await ws.send_json(msg)
        except Exception:  # the socket is closing; its own handler cleans up
            pass

    async def broadcast(self, msg: dict) -> None:
        for role in ROLES:
            await self.send(role, msg)


class RoomHub:
    def __init__(self, get_client: Callable[[], SarvamClient], play_grace_s: float = 15.0,
                 limiter=None):
        self.get_client = get_client
        self.limiter = limiter             # per-speaker turn limit, so a public link can't run up the bill
        self.play_grace_s = play_grace_s   # extra wait for "played" beyond the audio's length
        self.rooms: dict[str, Room] = {}

    # ---- creating rooms ----------------------------------------------------

    def create(self, elder: dict, grandchild: dict) -> Room:
        """elder/grandchild: {"lang": code, "gender": "Female"|"Male"}. Raises ValueError."""
        sides = {}
        for role, spec in (("elder", elder), ("grandchild", grandchild)):
            if not isinstance(spec, dict):
                raise ValueError(f"missing settings for {role}")
            lang = check_language(str(spec.get("lang", "")))
            gender = spec.get("gender") or "Female"
            if gender not in GENDERS:
                raise ValueError(f"unknown gender for {role}: {gender}")
            sides[role] = Side(lang=lang, gender=gender)
        if sides["elder"].lang == sides["grandchild"].lang:
            raise ValueError("The two people need different languages.")
        self._prune()
        if len(self.rooms) >= MAX_ROOMS:
            raise OverflowError("Too many calls are open right now. Please try again later.")
        room_id = secrets.token_urlsafe(6)
        while room_id in self.rooms:
            room_id = secrets.token_urlsafe(6)
        room = Room(room_id, sides["elder"], sides["grandchild"])
        self.rooms[room_id] = room
        return room

    def _prune(self) -> None:
        cutoff = time.time() - ROOM_IDLE_SECONDS
        for rid in [r.id for r in self.rooms.values() if r.empty() and r.last_active < cutoff]:
            del self.rooms[rid]

    # ---- one device's connection ---------------------------------------------

    async def connect(self, ws: WebSocket, room_id: str, role: str | None) -> None:
        await ws.accept()
        room = self.rooms.get(room_id) if ROOM_ID.match(room_id) else None
        if room is None:
            await ws.close(code=CLOSE_NO_ROOM)
            return
        if role not in ROLES:
            await ws.close(code=CLOSE_BAD_ROLE)
            return

        side, peer = room.sides[role], other(role)
        old, side.ws = side.ws, ws
        room.last_active = time.time()
        if old is not None:
            try:
                await old.close(code=CLOSE_REPLACED)
            except Exception:
                pass

        await ws.send_json(self._hello(room, role))
        if old is None:
            await room.send(peer, {"type": "peer", "online": True})
        p = room.pending
        if p is not None and p.listener == role and not p.played.is_set():
            # They dropped before hearing it: play it now and give them time to.
            p.deadline = time.monotonic() + p.seconds + self.play_grace_s
            await room.send(role, {"type": "turn", **p.turn, "replay": True})

        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    await self._on_audio(room, role, msg["bytes"])
                elif msg.get("text") is not None:
                    await self._on_text(room, role, msg["text"])
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            if side.ws is ws:  # not replaced by a newer connection
                side.ws = None
                room.last_active = time.time()
                if side.speaking:
                    side.speaking = False
                    await room.send(peer, {"type": "peer_speaking", "on": False})
                await room.send(peer, {"type": "peer", "online": False})

    def _hello(self, room: Room, role: str) -> dict:
        peer = other(role)
        return {
            "type": "hello",
            "room": room.id,
            "role": role,
            "me": room.sides[role].public(),
            "peer": {"role": peer, **room.sides[peer].public(), "online": room.online(peer),
                     "speaking": room.sides[peer].speaking},
            "mock": self.get_client().s.mock,
            "history": room.history,
            "call_inr": round(room.inr, 4),
            **{k: v for k, v in room.state().items() if k != "type"},
        }

    async def _on_text(self, room: Room, role: str, text: str) -> None:
        try:
            msg = json.loads(text)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        kind = msg.get("type")
        if kind == "ping":
            await room.send(role, {"type": "pong"})
        elif kind == "played":
            p = room.pending
            if p is not None and p.listener == role and msg.get("turn") == p.turn["id"]:
                p.played.set()
        elif kind == "speaking":
            on = bool(msg.get("on"))
            room.sides[role].speaking = on
            await room.send(other(role), {"type": "peer_speaking", "on": on})

    async def _on_audio(self, room: Room, role: str, audio: bytes) -> None:
        room.last_active = time.time()
        if room.sides[role].speaking:
            room.sides[role].speaking = False
            await room.send(other(role), {"type": "peer_speaking", "on": False})
        if not audio:
            await room.send(role, _error(role, "retry", "The recording was empty."))
            return
        if len(audio) > MAX_AUDIO_BYTES:
            await room.send(role, _error(role, "retry",
                                         "That recording is too long. Please keep it under a minute."))
            return
        if self.limiter is not None and not self.limiter.allow(f"{room.id}:{role}"):
            await room.send(role, _error(role, "busy",
                                         "Lots of turns in a short time. Please wait a few minutes."))
            return
        if len(room.queue) >= MAX_QUEUE:
            await room.send(role, _error(role, "busy", "Too many turns are waiting. Please wait a moment."))
            return
        room.queue.append((role, audio))
        if room.worker is None or room.worker.done():
            room.floor, room.speaker = "translating", role  # mics pause from this moment
            room.worker = asyncio.create_task(self._run(room))
        else:
            await room.broadcast(room.state())  # tell both that a turn is waiting

    # ---- the turn worker: one per room, runs while the queue has turns -------

    async def _run(self, room: Room) -> None:
        try:
            while room.queue:
                role, audio = room.queue.popleft()
                await self._one_turn(room, role, audio)
        except Exception:
            log.exception("turn worker failed in room %s", room.id)
            room.queue.clear()
        finally:
            room.floor, room.speaker, room.pending = "open", None, None
            # Free the slot first: a recording that arrives during this last send
            # then starts a new worker instead of waiting for nobody.
            room.worker = None
            await room.broadcast(room.state())

    async def _one_turn(self, room: Room, role: str, audio: bytes) -> None:
        listener = other(role)
        speaker, hearer = room.sides[role], room.sides[listener]
        room.floor, room.speaker = "translating", role
        await room.broadcast(room.state())

        try:
            t = await asyncio.to_thread(
                translate_turn, self.get_client(), audio, speaker.lang, hearer.lang,
                speaker_gender=speaker.gender,
            )
        except ValueError as e:  # nothing heard, too long, empty translation
            await room.broadcast(_error(role, "retry", str(e)))
            return
        except cost.BudgetExceeded as e:
            await room.broadcast(_error(role, "failed", f"Spending cap reached: {e}"))
            return
        except SarvamError as e:
            await room.broadcast(_error(
                role, "failed", f"The speech service returned an error ({e.status}). Please try again."))
            return
        except RuntimeError as e:  # missing key
            await room.broadcast(_error(role, "failed", str(e)))
            return

        caption = {
            "id": room.next_turn,
            "from": role,
            "source": t.source,
            "target": t.target,
            "heard": t.heard,
            "translated": t.translated,
            "stages_ms": t.stages_ms,
            "total_ms": t.total_ms,
            "inr": t.inr,
            "mock": t.mock,
            "cached": t.cached,
        }
        room.next_turn += 1
        room.inr += t.inr
        room.history.append(caption)
        del room.history[:-HISTORY]

        seconds = wav_duration(_b64decode(t.audio_b64)) or 10.0
        p = Pending(turn={**caption, "audio_b64": t.audio_b64}, listener=listener, seconds=seconds,
                    deadline=time.monotonic() + seconds + self.play_grace_s)
        room.pending, room.floor = p, "playing"
        await room.broadcast(room.state())
        call_inr = round(room.inr, 4)
        await room.send(role, {"type": "turn", **caption, "call_inr": call_inr})
        await room.send(listener, {"type": "turn", **p.turn, "call_inr": call_inr})
        await self._wait_played(p)
        room.pending = None

    async def _wait_played(self, p: Pending) -> None:
        # The deadline moves forward if the listener reconnects and hears it again.
        while not p.played.is_set():
            remaining = p.deadline - time.monotonic()
            if remaining <= 0:
                return
            try:
                await asyncio.wait_for(p.played.wait(), remaining)
            except asyncio.TimeoutError:
                pass


def _error(role: str, code: str, message: str) -> dict:
    """code: retry (say it again) | busy | failed. message is plain English for the detailed screen."""
    return {"type": "error", "from": role, "code": code, "message": message}


def _b64decode(s: str) -> bytes:
    try:
        return base64.b64decode(s)
    except (binascii.Error, ValueError):
        return b""
