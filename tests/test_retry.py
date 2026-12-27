import httpx

from rishta import sarvam
from rishta.config import Settings
from rishta.sarvam import SarvamClient, SarvamError


def _client(tmp_path, statuses, monkeypatch):
    monkeypatch.setattr(sarvam, "RETRY_WAITS", (0.0, 0.0, 0.0))
    calls = []

    def handler(req):
        calls.append(1)
        code = statuses[min(len(calls) - 1, len(statuses) - 1)]
        if code == 200:
            return httpx.Response(200, json={"translated_text": "Hello"})
        return httpx.Response(code, json={"error": {"message": "busy"}})

    s = Settings(api_key="k", mock=False, use_cache=False, daily_cap_inr=10, run_cap_inr=10,
                 log_dir=tmp_path, cache_dir=tmp_path / "c")
    http = httpx.Client(base_url="https://x", transport=httpx.MockTransport(handler))
    return SarvamClient(s, http=http), calls


def test_rate_limit_is_retried(tmp_path, monkeypatch):
    c, calls = _client(tmp_path, [429, 429, 200], monkeypatch)
    assert c.translate("नमस्ते", "hi-IN", "en-IN").data["translated_text"] == "Hello"
    assert len(calls) == 3


def test_gives_up_after_a_few_tries(tmp_path, monkeypatch):
    c, calls = _client(tmp_path, [503], monkeypatch)
    try:
        c.translate("नमस्ते", "hi-IN", "en-IN")
        assert False, "should raise"
    except SarvamError as e:
        assert e.status == 503
    assert len(calls) == 4


def test_a_real_error_is_not_retried(tmp_path, monkeypatch):
    c, calls = _client(tmp_path, [400], monkeypatch)
    try:
        c.translate("नमस्ते", "hi-IN", "en-IN")
    except SarvamError:
        pass
    assert len(calls) == 1



def test_dropped_connection_is_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(sarvam, "RETRY_WAITS", (0.0, 0.0, 0.0))
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ConnectError("getaddrinfo failed")
        return httpx.Response(200, json={"translated_text": "Hello"})

    s = Settings(api_key="k", mock=False, use_cache=False, daily_cap_inr=10, run_cap_inr=10,
                 log_dir=tmp_path, cache_dir=tmp_path / "c")
    c = SarvamClient(s, http=httpx.Client(base_url="https://x", transport=httpx.MockTransport(handler)))
    assert c.translate("नमस्ते", "hi-IN", "en-IN").data["translated_text"] == "Hello"
    assert len(calls) == 3
