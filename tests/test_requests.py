"""Request cards, offline: mock mode, no key, no network, no cost."""

from rishta.requests import _parse, find_request, looks_like_request
from tests.test_family import FAMILY, client, members, web  # noqa: F401  (fixtures)


def test_everyday_chat_never_reaches_the_model():
    assert not looks_like_request("नानी, आपने खाना खा लिया?", "Nani, did you eat?")
    assert looks_like_request("कार्तिक से कहना कि मुझे फोन करे")
    assert looks_like_request("", "Karthik, please bring my medicine on Sunday.")


def test_parse_keeps_only_family_ids():
    fam = members()
    nani = fam[0]
    good = '{"request": true, "to": ["2"], "task": "Bring Nani\'s medicine on Sunday", "reply": "I\'ll bring your medicine on Sunday."}'
    assert _parse(good, nani, fam) == (["2"], "Bring Nani's medicine on Sunday", "I'll bring your medicine on Sunday.")
    assert _parse('{"request": true, "to": ["99"], "task": "x", "reply": "y"}', nani, fam) is None
    assert _parse('{"request": true, "to": ["0"], "task": "x", "reply": "y"}', nani, fam) is None   # not to herself
    assert _parse('{"request": false}', nani, fam) is None
    assert _parse("not json", nani, fam) is None
    assert _parse('{"request": true, "to": ["anyone"], "task": "Call Nani", "reply": "I\'ll call you."}', nani, fam)[0] == []


def test_offline_finder(client):
    fam = members()
    assert find_request(client, fam[0], fam, "Karthik, please call me tonight.")[0] == ["2"]
    assert find_request(client, fam[0], fam, "How are you all?") is None


def test_card_then_promise_reaches_the_asker(web):
    fam = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY}).json()
    nani, ananya, karthik = fam["members"]
    base = f"/api/families/{fam['id']}"
    m = web.post(f"{base}/messages", data={"m": nani["id"], "text": "Karthik, please bring my medicine on Sunday."}).json()
    hist = lambda who: web.get(f"{base}/messages", params={"m": who["id"]}).json()["messages"]
    card = next(x for x in hist(karthik) if x["id"] == m["id"])["request"]
    assert card and card["for_me"] and card["status"] == "open"
    seen_by_ananya = next(x for x in hist(ananya) if x["id"] == m["id"])["request"]
    assert not seen_by_ananya["for_me"] and seen_by_ananya["to"] == ["Karthik"]
    # someone else can't accept it
    assert web.post(f"{base}/messages/{m['id']}/accept", params={"m": ananya["id"]}).status_code == 403
    r = web.post(f"{base}/messages/{m['id']}/accept", params={"m": karthik["id"]})
    assert r.status_code == 200 and r.json()["from"]["id"] == karthik["id"]
    assert r.json()["original_text"].startswith("Nani, ")
    after = next(x for x in hist(nani) if x["id"] == m["id"])["request"]
    assert after["status"] == "accepted" and after["accepted_by"] == "Karthik"
    # only once
    assert web.post(f"{base}/messages/{m['id']}/accept", params={"m": karthik["id"]}).status_code == 409
    # a promise is not itself a new request
    assert next(x for x in hist(karthik) if x["id"] == r.json()["id"])["request"] is None
