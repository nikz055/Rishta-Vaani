"""Web server: family voice chats, plus live two-device calls and the one-screen page.

Run:  python -m uvicorn server.main:app --reload
Then open http://localhost:8000 to set up a family chat, /call to start a live call,
or /one-screen for both people on one page.
"""

import asyncio
import logging
import os
import secrets
import time
from pathlib import Path

import httpx
from fastapi import Body, FastAPI, File, Form, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from rishta import cost
from rishta.languages import GENDERS, LANGUAGES
from rishta.sarvam import SarvamClient, SarvamError, pdf_pages
from rishta.turn import translate_turn
from rishta.turn import TurnError
from server.family import FamilyHub
from server.store import Store
from rishta.family_days import parse_birthday
from server.qr import qr_svg
from server.limits import RateLimiter, visitor_id
from server.rooms import MAX_AUDIO_BYTES, RoomHub

PHOTO_BYTES = 8 * 1024 * 1024         # a phone photo of a letter or invitation, or a short PDF
MAX_PDF_PAGES = 5
STORY_AUDIO_BYTES = 6 * 1024 * 1024   # about 3 minutes of 16 kHz mono WAV: long stories go through Dictate

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


# The voice helper: an agent built in Sarvam's Voice Agents. These ids are not secret (they
# sit in any page that embeds an agent); the key is, and lives only in the environment.
AGENT_KEY = os.getenv("VOICE_AGENT_API_KEY", "").strip()
AGENT_ORG = os.getenv("VOICE_AGENT_ORG", "01a05682-e2d4-7635-81e9-ab75fb116c83")
AGENT_WORKSPACE = os.getenv("VOICE_AGENT_WORKSPACE", "01a05682-e2da-722a-9541-a10eaaeb77cf")
AGENT_APP = os.getenv("VOICE_AGENT_APP", "Rishta-Vaan-4e7c0a60-9fde")
HELPER_CALLS_PER_FAMILY = int(os.getenv("HELPER_CALLS_PER_FAMILY", "6"))
HELPER_CALLS_PER_DAY = int(os.getenv("HELPER_CALLS_PER_DAY", "30"))


log = logging.getLogger("rishta.server")
STARTED = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())  # when this server process began


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def create_app(
    client: SarvamClient | None = None,
    limiter: RateLimiter | None = None,
    play_grace_s: float = 15.0,
) -> FastAPI:
    app = FastAPI(title="Rishta Vaani", docs_url=None, redoc_url=None)
    state = {"client": client}
    limiter = limiter or RateLimiter.from_env()

    def get_client() -> SarvamClient:
        if state["client"] is None:
            state["client"] = SarvamClient()
        return state["client"]

    hub = RoomHub(get_client, play_grace_s=play_grace_s, limiter=limiter)
    app.state.hub = hub

    try:
        store = Store.from_env()
    except Exception as e:      # the database is away at start: run on memory rather than not at all
        log.warning("Saved chats unavailable at start (%s); running without them.", type(e).__name__)
        store = None
    try:
        families = FamilyHub(get_client, limiter=limiter, store=store)
    except Exception as e:
        log.warning("Couldn't load saved chats (%s); running without them.", type(e).__name__)
        families = FamilyHub(get_client, limiter=limiter)
    app.state.families = families

    @app.on_event("startup")
    async def start_saving():
        if families.store is not None:
            app.state.saver = asyncio.create_task(families.keep_saving())

    @app.on_event("shutdown")
    async def save_before_stopping():
        # a deploy or restart: write everything that changed, so nothing said is lost
        if families.store is not None:
            try:
                await asyncio.to_thread(families.flush, True)
            except Exception:
                pass

    @app.get("/api/health")
    def health():
        return {"ok": True, "saved_chats": families.store is not None, "families": len(families.families),
                "started": STARTED}

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(WEB_DIR / "favicon.svg", media_type="image/svg+xml")

    @app.get("/")
    def home():
        return FileResponse(WEB_DIR / "home.html")

    @app.get("/call")
    def start():
        return FileResponse(WEB_DIR / "start.html")

    # ---- family chats --------------------------------------------------------

    @app.post("/api/families")
    def create_family(name: str = Body(""), members: list[dict] = Body(...)):
        try:
            fam = families.create(name, members)
        except (ValueError, TypeError) as e:
            return _error(400, str(e))
        except OverflowError as e:
            return _error(503, str(e))
        return {**fam.public(),
                "links": {mid: f"/f/{fam.id}?m={mid}" for mid in fam.members}}

    @app.post("/api/families/sample")
    def create_sample_family():
        try:
            fam = families.create_sample()
        except OverflowError as e:
            return _error(503, str(e))
        return {**fam.public(),
                "links": {mid: f"/f/{fam.id}?m={mid}" for mid in fam.members}}

    @app.post("/api/families/{family_id}/members")
    async def family_join(family_id: str, member: dict = Body(...)):
        fam = families.get(family_id)
        if fam is None:
            return _error(404, "This family chat link no longer works. Please set it up again.")
        try:
            m = families.add_member(fam, member)
        except (ValueError, TypeError) as e:
            return _error(400, str(e))
        except OverflowError as e:
            return _error(409, str(e))
        await families.broadcast(fam, {"type": "members", "members": fam.public()["members"]})
        return {"member": m.public(), "link": f"/f/{fam.id}?m={m.id}"}

    @app.get("/api/families/{family_id}")
    def family_info(family_id: str):
        fam = families.get(family_id)
        if fam is None:
            return _error(404, "This family chat link no longer works. Please set it up again.")
        return {**fam.public(), "online": families.online(fam), "mock": get_client().s.mock}

    @app.get("/api/families/{family_id}/messages")
    def family_messages(family_id: str, m: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "This family chat link no longer works.")
        return {"messages": [msg.view_for(fam, m) for msg in fam.messages]}

    @app.post("/api/families/{family_id}/messages")
    async def family_send(
        request: Request,
        family_id: str,
        m: str = Form(...),
        text: str | None = Form(None),
        audio: UploadFile | None = File(None),
        photo: UploadFile | None = File(None),
        q: str = Form(""),
        cid: str = Form(""),
    ):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "This family chat link no longer works.")
        if not limiter.allow(f"{visitor_id(request)}:{family_id}"):
            return _error(429, "Lots of messages in a short time. Please wait a few minutes.")
        data = None
        if audio is not None:
            data = await audio.read(STORY_AUDIO_BYTES + 1)
            if len(data) > STORY_AUDIO_BYTES:
                return _error(413, "That recording is too long. Please keep it under 3 minutes.")
            if not data:
                return _error(400, "The recording was empty.")
        picture = None
        if photo is not None:
            picture = await photo.read(PHOTO_BYTES + 1)
            if len(picture) > PHOTO_BYTES:
                return _error(413, "That file is too large. Please send one under 8 MB.")
            if not picture:
                return _error(400, "The photo was empty.")
            if not picture.startswith(b"%PDF") and picture[:3] != b"\xff\xd8\xff" and picture[:8] != b"\x89PNG\r\n\x1a\n" and picture[8:12] != b"WEBP":
                return _error(400, "Send a photo or a PDF.")
            if pdf_pages(picture) > MAX_PDF_PAGES:
                return _error(400, f"That document is long. Please send up to {MAX_PDF_PAGES} pages.")
        try:
            if picture is not None:
                msg = await families.send(fam, m, photo=picture, cid=cid[:40])
            else:
                msg = await families.send(fam, m, audio=data, text=None if data else (text or ""),
                                          answering=q, cid=cid[:40])
        except (TurnError, ValueError) as e:
            return _error(400, str(e))
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The speech service returned an error ({e.status}). Please try again.")
        except RuntimeError as e:  # missing key
            return _error(500, str(e))
        return msg.view_for(fam, m)

    @app.get("/api/families/{family_id}/messages/{message_id}/original")
    def family_original(family_id: str, message_id: str):
        fam = families.get(family_id)
        msg = families.find(fam, message_id) if fam else None
        if msg is None or not msg.original_audio:
            return _error(404, "No recording for this message.")
        return Response(msg.original_audio, media_type="audio/wav")

    @app.get("/api/families/{family_id}/messages/{message_id}/photo")
    def family_photo(family_id: str, message_id: str):
        fam = families.get(family_id)
        msg = families.find(fam, message_id) if fam else None
        if msg is None or not msg.photo:
            return _error(404, "No photo for this message.")
        pdf = msg.photo.startswith(b"%PDF")
        return Response(msg.photo, media_type="application/pdf" if pdf else "image/jpeg")

    @app.get("/api/families/{family_id}/messages/{message_id}/voice")
    def family_voice(family_id: str, message_id: str, m: str):
        fam = families.get(family_id)
        msg = families.find(fam, message_id) if fam else None
        if msg is None or m not in fam.members:
            return _error(404, "No such message.")
        try:
            wav = families.voice(fam, msg, m)
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The speech service returned an error ({e.status}).")
        return Response(wav, media_type="audio/wav")

    # ---- tools for the voice helper (a Sarvam Voice Agent) --------------------
    # The agent is set up in Sarvam's Voice Agents builder with two API tools that call
    # these. It reads an elder today's family news and posts what she says back into
    # the chat, where everyone gets it in their own language.

    def _helper(family: str, member: str, key: str):
        fam = families.get(family)
        if fam is None or member not in fam.members or not secrets.compare_digest(key, fam.agent_key):
            return None
        return fam

    @app.get("/api/agent/news")
    async def agent_news(family: str, member: str, key: str):
        fam = _helper(family, member, key)
        if fam is None:
            return _error(403, "Unknown family or key.")
        try:
            d = await asyncio.to_thread(families.bulletin, fam, member)
        except Exception as e:
            return _error(502, f"Couldn't get today's news ({type(e).__name__}).")
        return {"news": d.get("text") or "No new messages from the family today."}

    @app.post("/api/agent/reply")
    async def agent_reply(body: dict = Body(...)):
        fam = _helper(str(body.get("family", "")), str(body.get("member", "")), str(body.get("key", "")))
        text = str(body.get("text", "")).strip()
        if fam is None:
            return _error(403, "Unknown family or key.")
        if not text:
            return _error(400, "Nothing to send.")
        msg = await families.send(fam, str(body["member"]), text=text[:500])
        return {"ok": True, "message_id": msg.id}

    @app.get("/api/families/{family_id}/helper")
    def helper_setup(family_id: str, m: str):
        """The values the voice helper needs for one elder (shown to family, not the public)."""
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "No such family.")
        talk = bool(AGENT_KEY) and fam.members[m].is_elder
        return {"family": fam.id, "member": m, "key": fam.agent_key,
                "name": fam.members[m].address_as or fam.members[m].name,
                "talk": talk, "org_id": AGENT_ORG, "workspace_id": AGENT_WORKSPACE, "app_id": AGENT_APP}

    # The browser talks to the helper through Sarvam's Voice Agents SDK. The SDK first asks
    # for a short-lived signed address; it asks us, and we add the key, so the key never
    # reaches the page. Only our own agent, only for an elder of a real family, and a few
    # calls a day per family.
    helper_calls: dict[tuple[str, str], int] = {}

    @app.get("/api/families/{family_id}/rt/{member}/orgs/{org}/workspaces/{ws}/apps/{app_id}/url")
    async def helper_session(family_id: str, member: str, org: str, ws: str, app_id: str, request: Request):
        fam = families.get(family_id)
        if fam is None or member not in fam.members or not fam.members[member].is_elder:
            return _error(404, "No such family.")
        if not AGENT_KEY:
            return _error(503, "The voice helper isn't set up on this server.")
        if (org, ws, app_id) != (AGENT_ORG, AGENT_WORKSPACE, AGENT_APP):
            return _error(403, "Unknown helper.")
        day = time.strftime("%Y-%m-%d")
        used = helper_calls.get((day, fam.id), 0)
        total = sum(v for (d, _), v in helper_calls.items() if d == day)
        if used >= HELPER_CALLS_PER_FAMILY or total >= HELPER_CALLS_PER_DAY:
            return _error(429, "The helper has had enough calls for today. Please try tomorrow.")
        helper_calls[(day, fam.id)] = used + 1
        keep = {k: v for k, v in request.query_params.items()
                if k in {"interaction_type", "version", "user_identifier", "user_identifier_type"}}
        url = f"https://apps.sarvam.ai/api/app-runtime/orgs/{org}/workspaces/{ws}/apps/{app_id}/url"
        try:
            async with httpx.AsyncClient(timeout=20) as http:
                r = await http.get(url, params=keep, headers={"X-API-Key": AGENT_KEY})
        except httpx.HTTPError as e:
            return _error(502, f"Couldn't reach the helper ({type(e).__name__}).")
        if r.status_code != 200:
            return _error(502, f"The helper service said no ({r.status_code}).")
        return Response(r.content, media_type="application/json")

    @app.get("/api/families/{family_id}/days")
    async def family_days(family_id: str, m: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "No such family.")
        try:
            return await asyncio.to_thread(families.family_days, fam, m)
        except Exception as e:
            return _error(502, f"Couldn't get the family's days right now ({type(e).__name__}).")

    @app.get("/api/families/{family_id}/days/voice")
    async def family_days_voice(family_id: str, m: str, k: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "No such family.")
        try:
            audio = await asyncio.to_thread(families.days_voice, fam, m, k)
        except Exception as e:
            return _error(502, f"Couldn't make the voice right now ({type(e).__name__}).")
        if audio is None:
            return _error(404, "Nothing to say for that day.")
        return Response(audio, media_type="audio/wav")

    @app.post("/api/families/{family_id}/pandit")
    async def pandit(family_id: str, m: str = Form(...), text: str = Form(""),
                     audio: UploadFile | None = File(None)):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "No such family.")
        data = await audio.read() if audio is not None else None
        if not (text.strip() or data):
            return _error(400, "Ask a question first.")
        try:
            return await asyncio.to_thread(families.ask_pandit, fam, m, text, data)
        except OverflowError as e:
            return _error(429, str(e))
        except Exception as e:
            return _error(502, f"Pandit ji couldn't answer right now ({type(e).__name__}).")

    @app.get("/api/families/{family_id}/pandit/voice")
    async def pandit_voice(family_id: str, a: str):
        fam = families.get(family_id)
        if fam is None:
            return _error(404, "No such family.")
        try:
            audio = await asyncio.to_thread(families.pandit_voice, fam, a)
        except Exception as e:
            return _error(502, f"Couldn't make the voice right now ({type(e).__name__}).")
        return Response(audio, media_type="audio/wav") if audio else _error(404, "No such answer.")

    @app.post("/api/families/{family_id}/members/{member_id}/birthday")
    def set_birthday(family_id: str, member_id: str, body: dict = Body(...)):
        fam = families.get(family_id)
        if fam is None or member_id not in fam.members:
            return _error(404, "No such family.")
        mmdd = parse_birthday(str(body.get("birthday", "")))
        if body.get("birthday") and not mmdd:
            return _error(400, "That doesn't look like a date.")
        fam.members[member_id].birthday = mmdd
        families._touch(fam)
        return {"ok": True, "birthday": mmdd}

    @app.get("/api/families/{family_id}/letter")
    async def family_letter(family_id: str, m: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "No such family.")
        try:
            return await asyncio.to_thread(families.letter, fam, m)
        except Exception as e:   # the agent service: say so plainly, keep the chat working
            return _error(502, f"The letter couldn't be written right now ({type(e).__name__}). Please try again.")

    @app.post("/api/families/{family_id}/members/{member_id}/own-voice")
    async def own_voice(family_id: str, member_id: str, audio: UploadFile = File(...),
                        consent: str = Form("")):
        fam = families.get(family_id)
        if fam is None or member_id not in fam.members:
            return _error(404, "No such family.")
        if consent != "yes":
            return _error(400, "Please tick the box to agree before saving your voice.")
        data = await audio.read()
        if len(data) > 5 * 1024 * 1024:
            return _error(400, "That recording is too long.")
        try:
            await asyncio.to_thread(families.save_own_voice, fam, member_id, data)
        except ValueError as e:
            return _error(400, str(e))
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The voice service returned an error ({e.status}).")
        return {"own_voice": True}

    @app.delete("/api/families/{family_id}/members/{member_id}/own-voice")
    def own_voice_off(family_id: str, member_id: str):
        fam = families.get(family_id)
        if fam is None or member_id not in fam.members:
            return _error(404, "No such family.")
        families.remove_own_voice(fam, member_id)
        return {"own_voice": False}

    @app.get("/api/families/{family_id}/messages/{message_id}/roman")
    def family_roman(family_id: str, message_id: str, m: str):
        fam = families.get(family_id)
        msg = families.find(fam, message_id) if fam else None
        if msg is None or m not in fam.members:
            return _error(404, "No such message.")
        try:
            return families.english_letters(fam, msg, m)
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The transliteration service returned an error ({e.status}).")

    @app.get("/api/families/{family_id}/prep")
    async def family_prep(request: Request, family_id: str, m: str, about: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members or about not in fam.members or m == about:
            return _error(404, "This family chat link no longer works.")
        if not limiter.allow(f"{visitor_id(request)}:{family_id}"):
            return _error(429, "Lots of requests in a short time. Please wait a few minutes.")
        try:
            return await asyncio.to_thread(families.prep, fam, m, about)
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The language service returned an error ({e.status}). Please try again.")
        except RuntimeError as e:
            return _error(500, str(e))

    @app.get("/api/families/{family_id}/prep/voice")
    def family_prep_voice(family_id: str, m: str, about: str, slow: int = 0):
        fam = families.get(family_id)
        if fam is None or m not in fam.members or about not in fam.members:
            return _error(404, "No such family.")
        try:
            wav = families.prep_voice(fam, m, about, bool(slow))
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The speech service returned an error ({e.status}).")
        if wav is None:
            return _error(404, "Open 'Before you call' first.")
        return Response(wav, media_type="audio/wav")

    @app.get("/api/families/{family_id}/messages/{message_id}/plain")
    async def family_plain(request: Request, family_id: str, message_id: str, m: str):
        fam = families.get(family_id)
        msg = families.find(fam, message_id) if fam else None
        if msg is None or m not in fam.members:
            return _error(404, "No such message.")
        if not limiter.allow(f"{visitor_id(request)}:{family_id}"):
            return _error(429, "Lots of requests in a short time. Please wait a few minutes.")
        try:
            return await asyncio.to_thread(families.plain, fam, msg, m)
        except ValueError as e:
            return _error(400, str(e))
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The language service returned an error ({e.status}).")

    @app.post("/api/families/{family_id}/messages/{message_id}/accept")
    async def family_accept(request: Request, family_id: str, message_id: str, m: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "This family chat link no longer works.")
        if not limiter.allow(f"{visitor_id(request)}:{family_id}"):
            return _error(429, "Lots of messages in a short time. Please wait a few minutes.")
        try:
            msg = await families.accept(fam, message_id, m)
        except KeyError as e:
            return _error(404, str(e).strip("'\""))
        except PermissionError as e:
            return _error(403, str(e))
        except ValueError as e:
            return _error(409, str(e))
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The language service returned an error ({e.status}). Please try again.")
        return msg.view_for(fam, m)

    @app.get("/api/families/{family_id}/question")
    def family_question(family_id: str, m: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "This family chat link no longer works.")
        try:
            q = families.question(fam, m)
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The translation service returned an error ({e.status}).")
        return q or {"id": ""}

    @app.get("/api/families/{family_id}/nudge")
    def family_nudge(family_id: str, m: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "This family chat link no longer works.")
        return families.nudge(fam, m) or {}

    @app.get("/api/families/{family_id}/question/voice")
    def family_question_voice(family_id: str, m: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "No such family.")
        try:
            wav = families.question_voice(fam, m)
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The speech service returned an error ({e.status}).")
        if wav is None:
            return _error(404, "No question today yet.")
        return Response(wav, media_type="audio/wav")

    @app.get("/api/families/{family_id}/bulletin")
    async def family_bulletin(request: Request, family_id: str, m: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "This family chat link no longer works.")
        if not limiter.allow(f"{visitor_id(request)}:{family_id}"):
            return _error(429, "Lots of requests in a short time. Please wait a few minutes.")
        try:
            return await asyncio.to_thread(families.bulletin, fam, m)
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The language service returned an error ({e.status}). Please try again.")
        except RuntimeError as e:
            return _error(500, str(e))

    @app.get("/api/families/{family_id}/bulletin/voice")
    def family_bulletin_voice(family_id: str, m: str):
        fam = families.get(family_id)
        if fam is None or m not in fam.members:
            return _error(404, "No such family.")
        try:
            wav = families.bulletin_voice(fam, m)
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The speech service returned an error ({e.status}).")
        if wav is None:
            return _error(404, "Nothing new today.")
        return Response(wav, media_type="audio/wav")

    @app.get("/api/qr")
    async def qr_code(request: Request, link: str):
        """A QR code (SVG) for one of this site's own family or call links, so a relative can join
        by pointing a phone camera at the screen. Any other address is refused."""
        svg = qr_svg(link, request.headers.get("host", ""))
        if svg is None:
            return _error(400, "Only this site's family and call links can be turned into a QR code.")
        return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})

    @app.get("/f/{family_id}")
    def family_page(family_id: str):
        return FileResponse(WEB_DIR / "chat.html")

    @app.websocket("/ws/families/{family_id}/{member_id}")
    async def family_socket(ws: WebSocket, family_id: str, member_id: str):
        fam = families.get(family_id)
        await ws.accept()
        if fam is None or member_id not in fam.members:
            await ws.send_json({"type": "error", "message": "This family chat link no longer works."})
            await ws.close()
            return
        families.join(fam, member_id, ws)
        await families.broadcast(fam, {"type": "presence", "online": families.online(fam)})
        try:
            while True:
                await ws.receive_text()  # keep-alive pings from the page
        except Exception:
            pass
        finally:
            families.leave(fam, member_id, ws)
            await families.broadcast(fam, {"type": "presence", "online": families.online(fam)})

    @app.get("/one-screen")
    def one_screen():
        return FileResponse(WEB_DIR / "index.html")

    @app.post("/api/rooms")
    def create_room(elder: dict = Body(...), grandchild: dict = Body(...)):
        try:
            room = hub.create(elder, grandchild)
        except ValueError as e:
            return _error(400, str(e))
        except OverflowError as e:
            return _error(503, str(e))
        return {
            "room": room.id,
            "links": {role: f"/r/{room.id}?as={role}" for role in room.sides},
        }

    @app.get("/api/rooms/{room_id}")
    def room_info(room_id: str):
        room = hub.rooms.get(room_id)
        if room is None:
            return _error(404, "This call link no longer works. Please start a new call.")
        info = {role: {**side.public(), "lang_name": LANGUAGES[side.lang]}
                for role, side in room.sides.items()}
        return {"room": room.id, **info, "mock": get_client().s.mock}

    @app.get("/r/{room_id}")
    def call_page(room_id: str):
        # The page itself reports an unknown or finished room once it connects.
        return FileResponse(WEB_DIR / "call.html")

    @app.websocket("/ws/{room_id}")
    async def call_socket(ws: WebSocket, room_id: str):
        await hub.connect(ws, room_id, ws.query_params.get("as"))

    @app.get("/api/config")
    def config():
        c = get_client()
        return {"languages": LANGUAGES, "genders": list(GENDERS), "mock": c.s.mock}

    @app.get("/api/spend")
    def spend():
        c = get_client()
        return {"today_inr": round(c.ledger.spent_today(), 4), "daily_cap_inr": c.s.daily_cap_inr}

    @app.post("/api/turn")
    def turn(
        request: Request,
        audio: UploadFile = File(...),
        source: str = Form(...),
        target: str = Form(...),
        gender: str | None = Form(None),
    ):
        if not limiter.allow(visitor_id(request)):
            return _error(429, "Lots of turns in a short time. Please wait a few minutes and try again.")
        data = audio.file.read(MAX_AUDIO_BYTES + 1)
        if len(data) > MAX_AUDIO_BYTES:
            return _error(413, "That recording is too long. Please keep it under a minute.")
        if not data:
            return _error(400, "The recording was empty.")
        try:
            t = translate_turn(get_client(), data, source, target, speaker_gender=gender or None)
        except ValueError as e:  # bad language, nothing heard, too long
            return _error(400, str(e))
        except cost.BudgetExceeded as e:
            return _error(429, f"Spending cap reached: {e}")
        except SarvamError as e:
            return _error(502, f"The speech service returned an error ({e.status}). Please try again.")
        except RuntimeError as e:  # missing key
            return _error(500, str(e))
        return t.to_dict()

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app


app = create_app()
