"""Two-device calls over WebSockets, offline: mock mode, no key, no network, no cost."""

import time

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from rishta.sarvam import BASE_URL, SarvamClient, silent_wav
from server.main import create_app
from server.rooms import MAX_AUDIO_BYTES
from tests.test_client import make_settings
from tests.test_turn import TurnServer

ELDER = {"lang": "hi-IN", "gender": "Female"}
CHILD = {"lang": "en-IN", "gender": "Male"}


@pytest.fixture
def web(tmp_path):
    c = SarvamClient(make_settings(tmp_path, mock=True, api_key=""))
    with TestClient(create_app(c)) as client:
        yield client


def new_room(web, elder=ELDER, child=CHILD) -> str:
    r = web.post("/api/rooms", json={"elder": elder, "grandchild": child})
    assert r.status_code == 200, r.text
    return r.json()["room"]


def ws(web, room, role):
    return web.websocket_connect(f"/ws/{room}?as={role}")


def until(sock, kind, **match) -> tuple[dict, list[dict]]:
    """Read messages until one of this type (and matching fields) arrives."""
    seen = []
    while True:
        m = sock.receive_json()
        seen.append(m)
        if m["type"] == kind and all(m.get(k) == v for k, v in match.items()):
            return m, seen


def wait_for(cond, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


# ---- creating rooms ------------------------------------------------------------


def test_create_room_gives_two_links_and_its_page(web):
    r = web.post("/api/rooms", json={"elder": ELDER, "grandchild": CHILD}).json()
    room = r["room"]
    assert r["links"] == {"elder": f"/r/{room}?as=elder", "grandchild": f"/r/{room}?as=grandchild"}
    info = web.get(f"/api/rooms/{room}").json()
    assert info["elder"]["lang"] == "hi-IN" and info["grandchild"]["gender"] == "Male"
    assert info["mock"] is True and "Hindi" in info["elder"]["lang_name"]
    page = web.get(r["links"]["elder"])
    assert page.status_code == 200 and "/static/call.js" in page.text
    assert web.get("/api/rooms/nosuchroom").status_code == 404


@pytest.mark.parametrize("elder,child,why", [
    (ELDER, {"lang": "hi-IN", "gender": "Male"}, "different languages"),
    ({"lang": "xx-IN", "gender": "Female"}, CHILD, "unsupported"),
    ({"lang": "hi-IN", "gender": "Other"}, CHILD, "gender"),
])
def test_bad_room_settings_are_refused(web, elder, child, why):
    r = web.post("/api/rooms", json={"elder": elder, "grandchild": child})
    assert r.status_code == 400 and why in r.json()["error"]


def test_start_page_and_one_screen_mode_are_both_served(web):
    assert "/static/start.js" in web.get("/call").text
    one = web.get("/one-screen").text
    assert "/static/app.js" in one and "/static/wav.js" in one


# ---- joining ---------------------------------------------------------------------


def test_each_side_learns_when_the_other_joins_and_leaves(web):
    room = new_room(web)
    with ws(web, room, "elder") as elder:
        hello = elder.receive_json()
        assert hello["type"] == "hello" and hello["role"] == "elder"
        assert hello["me"] == ELDER and hello["peer"]["online"] is False
        assert hello["floor"] == "open" and hello["mock"] is True
        with ws(web, room, "grandchild") as child:
            assert child.receive_json()["peer"]["online"] is True
            assert elder.receive_json() == {"type": "peer", "online": True}
        assert elder.receive_json() == {"type": "peer", "online": False}


def test_unknown_room_and_bad_role_are_closed_with_a_reason(web):
    with ws(web, "nosuchroom", "elder") as s:
        with pytest.raises(WebSocketDisconnect) as e:
            s.receive_json()
    assert e.value.code == 4404
    room = new_room(web)
    with ws(web, room, "cousin") as s:
        with pytest.raises(WebSocketDisconnect) as e:
            s.receive_json()
    assert e.value.code == 4400


def test_opening_the_same_link_twice_closes_the_older_screen(web):
    room = new_room(web)
    with ws(web, room, "elder") as first:
        first.receive_json()
        with ws(web, room, "elder") as second:
            assert second.receive_json()["type"] == "hello"
            with pytest.raises(WebSocketDisconnect) as e:
                first.receive_json()
            assert e.value.code == 4000


def test_ping_and_speaking_are_relayed(web):
    room = new_room(web)
    with ws(web, room, "elder") as elder, ws(web, room, "grandchild") as child:
        elder.receive_json(); elder.receive_json(); child.receive_json()
        elder.send_json({"type": "ping"})
        assert elder.receive_json() == {"type": "pong"}
        elder.send_json({"type": "speaking", "on": True})
        assert child.receive_json() == {"type": "peer_speaking", "on": True}
        elder.send_text("not json")      # ignored, not fatal
        elder.send_json({"type": "ping"})
        assert elder.receive_json() == {"type": "pong"}


# ---- turns -----------------------------------------------------------------------


def joined(web, room):
    elder = ws(web, room, "elder").__enter__()
    elder.receive_json()
    child = ws(web, room, "grandchild").__enter__()
    child.receive_json()
    elder.receive_json()  # peer online
    return elder, child


def test_a_turn_reaches_the_other_device_and_mics_reopen_after_playback(web):
    room = new_room(web)
    elder, child = joined(web, room)
    elder.send_bytes(silent_wav(1.0))

    turn, seen = until(child, "turn")
    assert {"type": "state", "floor": "translating", "speaker": "elder", "queued": 0} in seen
    assert {"type": "state", "floor": "playing", "speaker": "elder", "queued": 0} in seen
    assert turn["from"] == "elder" and turn["source"] == "hi-IN" and turn["target"] == "en-IN"
    assert turn["heard"] and turn["translated"] and turn["audio_b64"]
    assert set(turn["stages_ms"]) == {"stt", "translate", "tts"}
    assert turn["inr"] == 0 and turn["mock"] is True

    mine, _ = until(elder, "turn")
    assert "audio_b64" not in mine  # the speaker gets captions only
    assert mine["translated"] == turn["translated"] and mine["id"] == turn["id"]

    child.send_json({"type": "played", "turn": turn["id"]})
    for s in (elder, child):
        until(s, "state", floor="open")
    elder.__exit__(None, None, None)
    child.__exit__(None, None, None)


def test_english_to_hindi_turn_uses_the_respectful_mock_reply(web):
    room = new_room(web)
    elder, child = joined(web, room)
    child.send_bytes(silent_wav(1.0))
    turn, _ = until(elder, "turn")
    assert turn["from"] == "grandchild" and turn["target"] == "hi-IN"
    assert "आप" in turn["translated"] and turn["audio_b64"]
    elder.send_json({"type": "played", "turn": turn["id"]})
    until(child, "state", floor="open")
    elder.__exit__(None, None, None)
    child.__exit__(None, None, None)


def test_second_speaker_waits_in_the_queue_until_playback_ends(web):
    room = new_room(web)
    hub = web.app.state.hub
    elder, child = joined(web, room)
    elder.send_bytes(silent_wav(1.0))
    child.send_bytes(silent_wav(1.0))   # finished at the same moment

    first, _ = until(child, "turn", id=1)
    assert first["from"] == "elder"
    until(elder, "turn", id=1)
    r = hub.rooms[room]
    assert wait_for(lambda: len(r.queue) == 1)
    assert r.floor == "playing" and r.queue[0][0] == "grandchild"

    child.send_json({"type": "played", "turn": 99})   # wrong turn: ignored
    child.send_json({"type": "played", "turn": 1})
    second, seen = until(elder, "turn", id=2)
    assert second["from"] == "grandchild" and second["audio_b64"]
    assert {"type": "state", "floor": "translating", "speaker": "grandchild", "queued": 0} in seen
    elder.send_json({"type": "played", "turn": 2})
    until(child, "state", floor="open")
    assert [t["from"] for t in r.history] == ["elder", "grandchild"]
    elder.__exit__(None, None, None)
    child.__exit__(None, None, None)


def test_listener_who_drops_hears_the_turn_after_reconnecting(web):
    room = new_room(web)
    elder, child = joined(web, room)
    elder.send_bytes(silent_wav(1.0))
    turn, _ = until(child, "turn")
    child.__exit__(None, None, None)                  # drops before playing it
    until(elder, "peer", online=False)

    with ws(web, room, "grandchild") as back:
        hello = back.receive_json()
        assert hello["type"] == "hello" and hello["floor"] == "playing"
        assert [t["id"] for t in hello["history"]] == [turn["id"]]
        assert "audio_b64" not in hello["history"][0]
        again = back.receive_json()
        assert again["type"] == "turn" and again["replay"] is True
        assert again["id"] == turn["id"] and again["audio_b64"]
        until(elder, "peer", online=True)
        back.send_json({"type": "played", "turn": turn["id"]})
        until(elder, "state", floor="open")
    elder.__exit__(None, None, None)


def test_mics_reopen_even_if_played_never_arrives(tmp_path):
    c = SarvamClient(make_settings(tmp_path, mock=True, api_key=""))
    with TestClient(create_app(c, play_grace_s=0.1)) as web:
        room = new_room(web)
        with ws(web, room, "elder") as elder:   # the grandchild never joins
            elder.receive_json()
            elder.send_bytes(silent_wav(1.0))
            until(elder, "turn")
            until(elder, "state", floor="open")


def test_nothing_heard_is_reported_and_the_floor_reopens(tmp_path):
    server = TurnServer(transcript="  ")
    http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(server))
    c = SarvamClient(make_settings(tmp_path), http=http)   # fake transport: offline, no cost
    with TestClient(create_app(c)) as web:
        room = new_room(web)
        elder, child = joined(web, room)
        elder.send_bytes(silent_wav(1.0))
        err, _ = until(child, "error")
        assert err["from"] == "elder" and err["code"] == "retry" and "hear" in err["message"]
        until(elder, "error")
        until(elder, "state", floor="open")
        assert [r.url.path for r in server.requests] == ["/speech-to-text"]
        elder.__exit__(None, None, None)
        child.__exit__(None, None, None)


def test_empty_and_oversized_recordings_are_refused_without_a_turn(web):
    room = new_room(web)
    with ws(web, room, "elder") as elder:
        elder.receive_json()
        elder.send_bytes(b"")
        m = elder.receive_json()
        assert m["type"] == "error" and "empty" in m["message"]
        elder.send_bytes(b"\0" * (MAX_AUDIO_BYTES + 1))
        m = elder.receive_json()
        assert m["type"] == "error" and "too long" in m["message"]
    assert web.app.state.hub.rooms[room].history == []
