from fastapi.testclient import TestClient

from server.main import create_app
from server.qr import qr_svg


def test_own_family_link_gets_a_qr():
    svg = qr_svg("https://example.com/f/SwBjYVZC", "example.com")
    assert svg and svg.lstrip().startswith("<?xml") and "<svg" in svg


def test_call_link_for_elder_is_allowed():
    assert qr_svg("http://localhost:8000/r/ab12?as=elder", "localhost:8000")


def test_other_sites_and_odd_paths_are_refused():
    host = "example.com"
    assert qr_svg("https://evil.test/f/abc", host) is None
    assert qr_svg("https://example.com/api/families", host) is None
    assert qr_svg("https://example.com/f/abc?next=https://evil.test", host) is None
    assert qr_svg("javascript:alert(1)", host) is None
    assert qr_svg("https://example.com/r/abc?as=admin", host) is None


def test_endpoint(monkeypatch):
    monkeypatch.setenv("MOCK", "1")
    c = TestClient(create_app())
    ok = c.get("/api/qr", params={"link": "http://testserver/f/abc123"})
    assert ok.status_code == 200 and ok.headers["content-type"].startswith("image/svg+xml")
    bad = c.get("/api/qr", params={"link": "https://evil.test/f/abc123"})
    assert bad.status_code == 400
