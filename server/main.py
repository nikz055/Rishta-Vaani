"""Web server: serves the page and turns one recorded turn into translated speech.

Run:  python -m uvicorn server.main:app --reload
Then open http://localhost:8000
"""

from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from rishta import cost
from rishta.languages import GENDERS, LANGUAGES
from rishta.sarvam import SarvamClient, SarvamError
from rishta.turn import translate_turn
from server.limits import RateLimiter, visitor_id

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MAX_AUDIO_BYTES = 2 * 1024 * 1024  # about 60 s of 16 kHz mono WAV


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def create_app(client: SarvamClient | None = None, limiter: RateLimiter | None = None) -> FastAPI:
    app = FastAPI(title="Rishta Vaani", docs_url=None, redoc_url=None)
    state = {"client": client}
    limiter = limiter or RateLimiter.from_env()

    def get_client() -> SarvamClient:
        if state["client"] is None:
            state["client"] = SarvamClient()
        return state["client"]

    @app.get("/")
    def index():
        return FileResponse(WEB_DIR / "index.html")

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
