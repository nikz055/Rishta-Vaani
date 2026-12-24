"""Offline tests: no key, no network, no cost."""

import json

import httpx
import pytest

from rishta import cost
from rishta.config import Settings
from rishta.sarvam import BASE_URL, SarvamClient, SarvamError, silent_wav


def make_settings(tmp_path, **over) -> Settings:
    base = dict(
        api_key="test-key",
        mock=False,
        use_cache=True,
        daily_cap_inr=10.0,
        run_cap_inr=5.0,
        log_dir=tmp_path / "logs",
        cache_dir=tmp_path / "cache",
    )
    base.update(over)
    return Settings(**base)


class FakeServer:
    """Records requests and answers like the real endpoints."""

    def __init__(self, status: int = 200):
        self.requests: list[httpx.Request] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": "boom"}})
        path = request.url.path
        if path == "/translate":
            return httpx.Response(200, json={"request_id": "r", "translated_text": "नमस्ते"})
        if path == "/speech-to-text":
            return httpx.Response(200, json={"request_id": "r", "transcript": "नमस्ते", "language_code": "hi-IN"})
        if path == "/v2/systemone":
            return httpx.Response(200, json={"answers": {"q": {"type": "noul", "noul": 0.8}}, "usage": {"input_tokens": 1000}})
        if path == "/v2/chat/completions":
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 1000}})
        return httpx.Response(404)


def client(tmp_path, server=None, **over) -> tuple[SarvamClient, FakeServer]:
    server = server or FakeServer()
    http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(server))
    return SarvamClient(make_settings(tmp_path, **over), http=http), server


def test_mock_mode_makes_no_requests_and_costs_nothing(tmp_path):
    c, server = client(tmp_path, mock=True, api_key="")
    assert c.translate("hello", "en-IN", "hi-IN").inr == 0
    assert c.stt(silent_wav(), mode="translate").data["transcript"]
    assert c.tts("नमस्ते", "hi-IN").data["audios"]
    assert c.decide("x", {"q": {"type": "noul", "instructions": "?"}}).data["answers"]["q"]["noul"]
    assert c.chat([{"role": "user", "content": "hi"}]).data["choices"]
    assert server.requests == []
    assert not (tmp_path / "logs" / "cost.jsonl").exists()


def test_repeat_request_is_served_from_cache_for_free(tmp_path):
    c, server = client(tmp_path)
    first = c.translate("hello", "en-IN", "hi-IN")
    second = c.translate("hello", "en-IN", "hi-IN")
    assert len(server.requests) == 1
    assert first.inr == pytest.approx(cost.translate_cost("hello"))
    assert second.cached and second.inr == 0
    assert second.latency_ms == pytest.approx(first.latency_ms)
    assert c.ledger.spent_today() == pytest.approx(first.inr)


def test_cache_off_calls_again(tmp_path):
    c, server = client(tmp_path, use_cache=False)
    c.translate("hello", "en-IN", "hi-IN")
    c.translate("hello", "en-IN", "hi-IN")
    assert len(server.requests) == 2


def test_daily_cap_blocks_before_sending(tmp_path):
    c, server = client(tmp_path, daily_cap_inr=0.01)
    c.ledger.record("translate", 0.0099, {})
    with pytest.raises(cost.BudgetExceeded, match="daily cap"):
        c.translate("x" * 100, "en-IN", "hi-IN")
    assert server.requests == []


def test_run_cap_blocks_before_sending(tmp_path):
    c, server = client(tmp_path, run_cap_inr=0.001)
    with pytest.raises(cost.BudgetExceeded, match="run cap"):
        c.translate("x" * 100, "en-IN", "hi-IN")
    assert server.requests == []


def test_failed_call_is_not_billed_or_cached(tmp_path):
    c, _ = client(tmp_path, server=FakeServer(status=500))
    with pytest.raises(SarvamError):
        c.translate("hello", "en-IN", "hi-IN")
    assert c.ledger.spent_today() == 0
    assert not (tmp_path / "cache").exists()


def test_missing_key_is_a_clear_error(tmp_path):
    c, server = client(tmp_path, api_key="")
    with pytest.raises(RuntimeError, match="SARVAM_API_KEY"):
        c.translate("hello", "en-IN", "hi-IN")
    assert server.requests == []


def test_stt_bills_wav_by_duration_and_sends_keyterms(tmp_path):
    c, server = client(tmp_path)
    r = c.stt(silent_wav(seconds=2.0), keyterms=["नानी", "Annu"])
    assert r.inr == pytest.approx(2 * cost.STT_PER_MIN / 60)
    body = server.requests[0].content  # multipart, contains raw audio bytes
    assert json.dumps(["नानी", "Annu"], ensure_ascii=False).encode("utf-8") in body
    assert server.requests[0].headers["api-subscription-key"] == "test-key"


def test_stt_non_wav_is_billed_at_the_30s_upper_bound(tmp_path):
    c, _ = client(tmp_path)
    r = c.stt(b"not a wav file", filename="clip.m4a")
    assert r.inr == pytest.approx(30 * cost.STT_PER_MIN / 60)


def test_empty_chat_reply_is_a_clear_error():
    from rishta.sarvam import Result, chat_text

    r = Result({"choices": [{"message": {"content": None}, "finish_reason": "length"}]}, 0, 0)
    with pytest.raises(SarvamError, match="finish_reason=length"):
        chat_text(r)
    ok = Result({"choices": [{"message": {"content": "  नमस्ते \n"}}]}, 0, 0)
    assert chat_text(ok) == "नमस्ते"


def test_chat_defaults_to_the_no_thinking_model(tmp_path):
    c, server = client(tmp_path)
    c.chat([{"role": "user", "content": "hi"}])
    body = json.loads(server.requests[0].content)
    assert body["model"] == "sarvam-105b-conversations"
    assert "reasoning_effort" not in body


def test_chat_and_prism_bill_by_reported_tokens(tmp_path):
    c, server = client(tmp_path)
    chat = c.chat([{"role": "user", "content": "hi"}], model="sarvam-105b")
    assert chat.inr == pytest.approx(cost.token_cost("sarvam-105b", 1000, 1000))
    prism = c.decide("x", {"q": {"type": "noul", "instructions": "?"}})
    assert prism.inr == pytest.approx(cost.token_cost("sarvam-prism", 1000, 0))
    assert server.requests[-1].headers["authorization"] == "Bearer test-key"
