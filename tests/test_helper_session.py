"""The voice helper's signed-address proxy: key stays on the server, only our agent, only elders."""

import importlib

import httpx
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def app_with_key(monkeypatch):
    monkeypatch.setenv("MOCK", "1")
    monkeypatch.setenv("VOICE_AGENT_API_KEY", "va-test-key")
    monkeypatch.setenv("HELPER_CALLS_PER_FAMILY", "2")
    import server.main as main
    main = importlib.reload(main)
    return main


def _family(client):
    r = client.post("/api/families/sample")
    assert r.status_code == 200
    fam = r.json()
    elder = next(m for m in fam["members"] if m.get("generation") == 0)
    child = next(m for m in fam["members"] if m.get("generation") == 2)
    return fam["id"], elder["id"], child["id"]


def _path(main, fid, mid, app=None):
    return (f"/api/families/{fid}/rt/{mid}/orgs/{main.AGENT_ORG}/workspaces/{main.AGENT_WORKSPACE}"
            f"/apps/{app or main.AGENT_APP}/url")


def test_helper_info_says_talk_only_for_elder(app_with_key):
    main = app_with_key
    client = TestClient(main.create_app())
    fid, elder, child = _family(client)
    assert client.get(f"/api/families/{fid}/helper", params={"m": elder}).json()["talk"] is True
    assert client.get(f"/api/families/{fid}/helper", params={"m": child}).json()["talk"] is False


def test_session_adds_key_and_limits(app_with_key, monkeypatch):
    main = app_with_key
    seen = {}

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, params=None, headers=None):
            seen.update(url=url, params=params, headers=headers)
            return httpx.Response(200, json={"url": "wss://example/signed", "reference_id": "r1"})

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)
    client = TestClient(main.create_app())
    fid, elder, child = _family(client)
    r = client.get(_path(main, fid, elder), params={"interaction_type": "call", "evil": "x"})
    assert r.status_code == 200 and r.json()["url"] == "wss://example/signed"
    assert seen["headers"] == {"X-API-Key": "va-test-key"}
    assert seen["params"] == {"interaction_type": "call"}
    assert client.get(_path(main, fid, child)).status_code == 404       # not an elder
    assert client.get(_path(main, fid, elder, app="someone-else")).status_code == 403
    assert client.get(_path(main, fid, elder)).status_code == 200       # second call of the day
    assert client.get(_path(main, fid, elder)).status_code == 429       # limit reached
