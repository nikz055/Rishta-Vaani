"""Family chats kept across restarts (SQLite here; the live site uses Postgres the same way)."""

import time

from fastapi.testclient import TestClient

from rishta.sarvam import silent_wav
from server.main import create_app
from server.store import Store
from tests.test_family import FAMILY, client  # noqa: F401  (fixture)


def _db(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'chats.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    return url


def test_restart_keeps_family_messages_and_recordings(client, tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    with TestClient(create_app(client)) as web:
        fam = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY}).json()
        nani, ananya = fam["members"][0], fam["members"][1]
        base = f"/api/families/{fam['id']}"
        web.post(f"{base}/messages", data={"m": ananya["id"], "text": "Nani, I got an A today!"})
        web.post(f"{base}/messages", data={"m": nani["id"]},
                 files={"audio": ("m.wav", silent_wav(), "audio/wav")})
        before = web.get(f"{base}/messages", params={"m": ananya["id"]}).json()["messages"]
        key = web.get(f"{base}/helper", params={"m": nani["id"]}).json()["key"]
    # leaving the block stops the server, which saves everything; now start a new one
    with TestClient(create_app(client)) as web:
        after = web.get(f"{base}/messages", params={"m": ananya["id"]}).json()["messages"]
        assert [m["id"] for m in after] == [m["id"] for m in before]
        assert [m["text"] for m in after] == [m["text"] for m in before]
        voice_msg = next(m for m in after if m["kind"] == "voice")
        assert web.get(voice_msg["original_url"]).status_code == 200      # her real voice kept
        assert web.get(f"{base}/helper", params={"m": nani["id"]}).json()["key"] == key
        sent = web.post(f"{base}/messages", data={"m": ananya["id"], "text": "Still here after a restart"})
        assert sent.status_code == 200


def test_only_changed_families_are_written(client, tmp_path, monkeypatch):
    _db(tmp_path, monkeypatch)
    app = create_app(client)
    hub = app.state.families
    fam = hub.create_sample()
    assert hub.flush() == 1
    assert hub.flush() == 0            # nothing changed
    hub.add_member(fam, {"name": "Priya", "gender": "female", "generation": 1, "lang": "en-IN"})
    assert hub.flush() == 1


def test_old_sample_families_are_cleared_on_start(client, tmp_path, monkeypatch):
    url = _db(tmp_path, monkeypatch)
    app = create_app(client)
    hub = app.state.families
    old = hub.create_sample()
    real = hub.create("Rao family", FAMILY)
    hub.flush(everything=True)
    store = Store(url)
    conn = store._connect()
    conn.execute("UPDATE rv_families SET updated = ? WHERE id = ?", (time.time() - 10 * 86400, old.id))
    conn.execute("UPDATE rv_families SET updated = ? WHERE id = ?", (time.time() - 10 * 86400, real.id))
    conn.close()
    ids = {f.id for f in Store(url).load_all()}
    assert real.id in ids and old.id not in ids     # real families stay however old


def test_without_a_database_nothing_changes(client, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    app = create_app(client)
    assert app.state.families.store is None and app.state.families.flush() == 0


def test_unreachable_database_does_not_stop_the_site(client, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:x@127.0.0.1:1/none?connect_timeout=1")
    with TestClient(create_app(client)) as web:
        h = web.get("/api/health").json()
        assert h["ok"] and h["saved_chats"] is False
        assert web.post("/api/families/sample").status_code == 200
