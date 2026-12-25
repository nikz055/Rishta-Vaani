"""Web server: two-device calls over WebSockets, plus the one-screen page.

Run:  python -m uvicorn server.main:app --reload
Then open http://localhost:8000 to start a call, or /one-screen for both people on one page.
"""

from pathlib import Path

from fastapi import Body, FastAPI, File, Form, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from rishta import cost
from rishta.languages import GENDERS, LANGUAGES
from rishta.sarvam import SarvamClient, SarvamError
from rishta.turn import translate_turn
from server.limits import RateLimiter, visitor_id
from server.rooms import MAX_AUDIO_BYTES, RoomHub

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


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

    @app.get("/")
    def start():
        return FileResponse(WEB_DIR / "start.html")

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
