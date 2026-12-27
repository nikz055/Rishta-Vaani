"""A voice message that fails on the way is kept and can be sent again, never twice."""

from rishta.sarvam import SarvamError, silent_wav
from tests.test_family import FAMILY, client, web  # noqa: F401  (fixtures)


def new_family(web):
    r = web.post("/api/families", json={"name": "Test", "members": FAMILY})
    assert r.status_code == 200, r.text
    fam = r.json()
    return fam["id"], {m["name"]: m["id"] for m in fam["members"]}


def history(web, fid, m):
    return web.get(f"/api/families/{fid}/messages", params={"m": m}).json()["messages"]


def post_voice(web, fid, m, cid):
    return web.post(f"/api/families/{fid}/messages", data={"m": m, "cid": cid},
                    files={"audio": ("m.wav", silent_wav(), "audio/wav")})


def test_same_message_sent_twice_is_one_message(web):
    fid, ids = new_family(web)
    first = post_voice(web, fid, ids["Meena"], "abc123")
    again = post_voice(web, fid, ids["Meena"], "abc123")
    assert first.status_code == again.status_code == 200
    assert first.json()["id"] == again.json()["id"]
    assert len(history(web, fid, ids["Ananya"])) == 1


def test_different_messages_are_kept_apart(web):
    fid, ids = new_family(web)
    a = post_voice(web, fid, ids["Meena"], "one")
    b = post_voice(web, fid, ids["Meena"], "two")
    c = post_voice(web, fid, ids["Ananya"], "one")   # same id from another person
    assert len({a.json()["id"], b.json()["id"], c.json()["id"]}) == 3
    assert len(history(web, fid, ids["Karthik"])) == 3


def test_failed_send_says_so_and_the_retry_goes_through(web, client, monkeypatch):
    fid, ids = new_family(web)
    real = client.stt

    def down(*a, **kw):
        raise SarvamError("stt", 503, "unavailable")

    monkeypatch.setattr(client, "stt", down)
    r = post_voice(web, fid, ids["Meena"], "retry1")
    assert r.status_code == 502            # a failure is never shown as a sent message
    assert history(web, fid, ids["Ananya"]) == []

    monkeypatch.setattr(client, "stt", real)
    r = post_voice(web, fid, ids["Meena"], "retry1")   # the phone kept it and sends again
    assert r.status_code == 200
    assert len(history(web, fid, ids["Ananya"])) == 1
