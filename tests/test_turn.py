"""Offline tests for one translated turn and the web server: no key, no network."""

import base64
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from rishta.sarvam import BASE_URL, SarvamClient, silent_wav
from rishta.turn import TurnError, translate_turn
from server.main import create_app
from tests.test_client import FakeServer, make_settings


class TurnServer(FakeServer):
    """FakeServer plus text to speech, with a configurable transcript."""

    def __init__(self, transcript="नमस्ते"):
        super().__init__()
        self.transcript = transcript

    def __call__(self, request):
        if request.url.path == "/text-to-speech":
            self.requests.append(request)
            return httpx.Response(200, json={"audios": [base64.b64encode(silent_wav()).decode()]})
        if request.url.path == "/speech-to-text":
            self.requests.append(request)
            return httpx.Response(200, json={"transcript": self.transcript, "language_code": "hi-IN"})
        return super().__call__(request)


def live_client(tmp_path, transcript="नमस्ते"):
    server = TurnServer(transcript)
    http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(server))
    return SarvamClient(make_settings(tmp_path), http=http), server


def test_turn_runs_three_stages_and_logs_numbers_only(tmp_path):
    c, server = live_client(tmp_path)
    t = translate_turn(c, silent_wav(1.0), "hi-IN", "en-IN", speaker_gender="Female")
    assert [r.url.path for r in server.requests] == ["/speech-to-text", "/translate", "/text-to-speech"]
    assert t.heard == "नमस्ते" and t.translated == "नमस्ते" and t.audio_b64
    assert set(t.stages_ms) == {"stt", "translate", "tts"}
    assert t.inr > 0 and not t.mock

    sent = json.loads(server.requests[1].content)
    assert sent["source_language_code"] == "hi-IN" and sent["target_language_code"] == "en-IN"

    log = (tmp_path / "logs" / "turns.jsonl").read_text(encoding="utf-8")
    assert "नमस्ते" not in log and '"heard_chars": 6' in log


def test_english_listeners_get_sarvam_translate_and_others_get_mayura(tmp_path):
    c, server = live_client(tmp_path)
    translate_turn(c, silent_wav(1.0), "hi-IN", "en-IN", speaker_gender="Female")
    to_english = json.loads(server.requests[1].content)
    assert to_english["model"] == "sarvam-translate:v1" and to_english["mode"] == "formal"
    assert "speaker_gender" not in to_english

    c, server = live_client(tmp_path)
    translate_turn(c, silent_wav(1.0), "en-IN", "hi-IN", speaker_gender="Female")
    to_hindi = json.loads(server.requests[1].content)
    assert to_hindi["model"] == "mayura:v1" and to_hindi["mode"] == "classic-colloquial"
    assert to_hindi["speaker_gender"] == "Female"


def test_indian_language_listener_hears_slower_speech(tmp_path):
    c, server = live_client(tmp_path)
    translate_turn(c, silent_wav(1.0), "en-IN", "ta-IN")
    assert json.loads(server.requests[2].content)["pace"] == 0.9


def test_nothing_heard_stops_before_paying_for_translation(tmp_path):
    c, server = live_client(tmp_path, transcript="  ")
    with pytest.raises(TurnError, match="Couldn't hear"):
        translate_turn(c, silent_wav(1.0), "hi-IN", "en-IN")
    assert [r.url.path for r in server.requests] == ["/speech-to-text"]


@pytest.mark.parametrize("source,target", [("hi-IN", "hi-IN"), ("xx-IN", "en-IN"), ("hi-IN", "fr-FR")])
def test_bad_language_pairs_are_rejected(tmp_path, source, target):
    c, server = live_client(tmp_path)
    with pytest.raises(ValueError):
        translate_turn(c, silent_wav(1.0), source, target)
    assert server.requests == []


def app_client(tmp_path):
    c = SarvamClient(make_settings(tmp_path, mock=True, api_key=""))
    return TestClient(create_app(c))


def test_page_and_config_are_served(tmp_path):
    web = app_client(tmp_path)
    assert "Rishta Vaani" in web.get("/").text
    cfg = web.get("/api/config").json()
    assert cfg["mock"] is True and len(cfg["languages"]) == 11 and "en-IN" in cfg["languages"]
    assert web.get("/static/app.js").status_code == 200


def test_turn_endpoint_in_mock_mode(tmp_path):
    web = app_client(tmp_path)
    r = web.post(
        "/api/turn",
        files={"audio": ("turn.wav", silent_wav(1.0), "audio/wav")},
        data={"source": "hi-IN", "target": "en-IN", "gender": "Female"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mock"] is True and body["inr"] == 0 and body["audio_b64"]


def test_visitors_are_rate_limited(tmp_path):
    from server.limits import RateLimiter

    c = SarvamClient(make_settings(tmp_path, mock=True, api_key=""))
    web = TestClient(create_app(c, limiter=RateLimiter(max_turns=2, window_s=600)))
    send = lambda: web.post(
        "/api/turn",
        files={"audio": ("turn.wav", silent_wav(1.0), "audio/wav")},
        data={"source": "hi-IN", "target": "en-IN"},
    )
    assert send().status_code == 200 and send().status_code == 200
    r = send()
    assert r.status_code == 429 and "wait" in r.json()["error"]


def test_rate_limit_window_slides():
    from server.limits import RateLimiter

    lim = RateLimiter(max_turns=1, window_s=10)
    assert lim.allow("a", now=0) and not lim.allow("a", now=5)
    assert lim.allow("b", now=5)  # other visitors are unaffected
    assert lim.allow("a", now=11)


def test_turn_endpoint_rejects_bad_input_with_a_readable_message(tmp_path):
    web = app_client(tmp_path)
    wav = ("turn.wav", silent_wav(1.0), "audio/wav")
    r = web.post("/api/turn", files={"audio": wav}, data={"source": "hi-IN", "target": "hi-IN"})
    assert r.status_code == 400 and "same" in r.json()["error"]
    r = web.post("/api/turn", files={"audio": ("e.wav", b"", "audio/wav")},
                 data={"source": "hi-IN", "target": "en-IN"})
    assert r.status_code == 400 and "empty" in r.json()["error"]


def test_indian_to_indian_uses_sarvam_translate():
    from rishta.turn import translation_settings
    assert translation_settings("ta-IN", "hi-IN")["model"] == "sarvam-translate:v1"
    assert translation_settings("hi-IN", "en-IN")["model"] == "mayura:v1"
    assert translation_settings("en-IN", "hi-IN")["model"] == "sarvam-translate:v1"
