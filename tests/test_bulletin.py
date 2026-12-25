"""Nani's daily bulletin, offline: mock mode, no key, no network, no cost."""

from rishta.bulletin import make_bulletin
from tests.test_family import FAMILY, client, members, web  # noqa: F401  (fixtures)


def test_quiet_day_has_no_bulletin(client):
    b = make_bulletin(client, members()[0], [])
    assert b["text"] == "" and b["count"] == 0


def test_offline_bulletin_reads_messages_out_with_names(client):
    items = [{"who": "Ananya", "kind": "text", "text": "नानी, मेरा पेपर अच्छा गया।"},
             {"who": "Karthik", "kind": "voice", "text": "नानी, आज मेरा मैच है।"}]
    b = make_bulletin(client, members()[0], items)
    assert b["how"] == "read out" and "Ananya:" in b["text"] and "Karthik:" in b["text"]


def test_bulletin_endpoint_and_voice(web):
    fam = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY}).json()
    nani, ananya = fam["members"][0], fam["members"][1]
    assert web.get(f"/api/families/{fam['id']}/bulletin/voice", params={"m": nani["id"]}).status_code == 404
    web.post(f"/api/families/{fam['id']}/messages", data={"m": ananya["id"], "text": "My exam went well, Nani!"})
    b = web.get(f"/api/families/{fam['id']}/bulletin", params={"m": nani["id"]}).json()
    assert b["count"] == 1 and b["text"]
    v = web.get(f"/api/families/{fam['id']}/bulletin/voice", params={"m": nani["id"]})
    assert v.status_code == 200 and v.headers["content-type"] == "audio/wav"
    # her own messages are not news to her
    web.post(f"/api/families/{fam['id']}/messages", data={"m": nani["id"], "text": "शाबाश बेटा"})
    assert web.get(f"/api/families/{fam['id']}/bulletin", params={"m": nani["id"]}).json()["count"] == 1


def test_a_retelling_must_keep_every_number():
    from rishta.bulletin import keeps_numbers
    items = [{"who": "Karthik", "kind": "voice", "text": "आज मैच शाम 5 बजे है, 92 नंबर आए।"}]
    assert keeps_numbers(items, "कार्तिक का मैच शाम 5 बजे है, 92 नंबर आए।")
    assert keeps_numbers(items, "मैच ५ बजे, ९२ नंबर।")          # Devanagari digits count
    assert not keeps_numbers(items, "कार्तिक का मैच शाम को है।")
