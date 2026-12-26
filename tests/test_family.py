"""Family chats, offline: mock mode, no key, no network, no cost."""

import pytest
from fastapi.testclient import TestClient

from rishta.message import Member, keyterms_for, process_message
from rishta.sarvam import SarvamClient, silent_wav
from rishta.turn import TurnError
from server.main import create_app
from tests.test_client import make_settings

FAMILY = [
    {"name": "Meena", "gender": "female", "generation": 0, "lang": "hi-IN", "address_as": "Nani"},
    {"name": "Ananya", "gender": "female", "generation": 2, "lang": "en-IN", "pet_names": ["Annu"]},
    {"name": "Karthik", "gender": "male", "generation": 2, "lang": "ta-IN"},
]


@pytest.fixture
def client(tmp_path):
    return SarvamClient(make_settings(tmp_path, mock=True, api_key=""))


@pytest.fixture
def web(client):
    with TestClient(create_app(client)) as c:
        yield c


def members():
    return [Member(id=str(i), **{k: (tuple(v) if k == "pet_names" else v) for k, v in m.items()})
            for i, m in enumerate(FAMILY)]


# ---- the message pipeline ------------------------------------------------------


def test_text_reaches_everyone_in_their_language(client):
    fam = members()
    p = process_message(client, fam[1], fam, text="Did you eat, Nani?")
    assert p.source_lang == "en-IN"
    assert p.deliveries["1"].text == "Did you eat, Nani?" and not p.deliveries["1"].translated
    assert p.deliveries["0"].lang == "hi-IN" and p.deliveries["0"].translated
    assert p.deliveries["2"].lang == "ta-IN" and p.deliveries["2"].translated
    assert "detect_language" in p.stages_ms and "translate" in p.stages_ms


def test_speech_is_detected_not_chosen(client, monkeypatch):
    fam = members()
    sent = {}
    real = client.stt

    def spy(audio, **kw):
        sent.update(kw)
        return real(audio, **kw)

    monkeypatch.setattr(client, "stt", spy)
    p = process_message(client, fam[0], fam, audio=silent_wav())
    assert sent["language_code"] == "unknown"
    assert "Nani" in sent["keyterms"] and "Annu" in sent["keyterms"]
    assert p.deliveries["0"].translated is False


def test_same_language_listener_gets_the_original(client):
    fam = members()
    fam.append(Member(id="3", name="Priya", gender="female", generation=1, lang="en-IN"))
    p = process_message(client, fam[1], fam, text="Coming home on Friday")
    assert p.deliveries["3"].text == "Coming home on Friday" and not p.deliveries["3"].translated


def test_one_translation_per_language_not_per_person(client, monkeypatch):
    fam = members() + [Member(id="3", name="Ravi", gender="male", generation=1, lang="hi-IN")]
    calls = []
    real = client.translate
    monkeypatch.setattr(client, "translate", lambda *a, **k: calls.append(a[2]) or real(*a, **k))
    process_message(client, fam[1], fam, text="Hello everyone")
    assert sorted(calls) == ["hi-IN", "ta-IN"]


def test_empty_and_overlong_messages_are_refused(client):
    fam = members()
    with pytest.raises(TurnError):
        process_message(client, fam[1], fam, text="   ")
    with pytest.raises(TurnError):
        process_message(client, fam[1], fam, text="x" * 600)
    with pytest.raises(TurnError):
        process_message(client, fam[1], fam)


def test_member_validation():
    with pytest.raises(ValueError):
        Member(id="x", name="", gender="female", generation=0, lang="hi-IN")
    with pytest.raises(ValueError):
        Member(id="x", name="A", gender="female", generation=5, lang="hi-IN")
    with pytest.raises(ValueError):
        Member(id="x", name="A", gender="female", generation=0, lang="xx-IN")
    assert keyterms_for(members())[:2] == ["Meena", "Nani"]


# ---- the server ----------------------------------------------------------------


def new_family(web):
    r = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY})
    assert r.status_code == 200, r.text
    return r.json()


def test_home_is_the_family_setup_and_call_moved(web):
    assert "home.js" in web.get("/").text
    assert "start.js" in web.get("/call").text


def test_create_family_gives_one_link_each(web):
    fam = new_family(web)
    assert len(fam["links"]) == 3
    elder = next(m for m in fam["members"] if m["name"] == "Meena")
    assert elder["is_elder"] and elder["lang_name"].endswith("(Hindi)")
    assert "chat.js" in web.get(fam["links"][elder["id"]]).text


def test_bad_family_is_refused(web):
    assert web.post("/api/families", json={"members": []}).status_code == 400
    bad = [dict(FAMILY[0], lang="xx"), FAMILY[1]]
    assert web.post("/api/families", json={"members": bad}).status_code == 400


def test_message_flow_with_live_updates_and_voices(web):
    fam = new_family(web)
    ids = {m["name"]: m["id"] for m in fam["members"]}
    fid = fam["id"]
    with web.websocket_connect(f"/ws/families/{fid}/{ids['Meena']}") as nani:
        assert nani.receive_json()["type"] == "presence"
        r = web.post(f"/api/families/{fid}/messages",
                     data={"m": ids["Ananya"]},
                     files={"audio": ("m.wav", silent_wav(), "audio/wav")})
        assert r.status_code == 200, r.text
        mine = r.json()
        assert mine["mine"] and mine["original_url"]
        while True:
            ev = nani.receive_json()
            if ev["type"] == "message":
                break
        got = ev["message"]
        assert not got["mine"] and got["from"]["name"] == "Ananya" and got["lang"] == "hi-IN"

    voice = web.get(got["voice_url"])
    assert voice.status_code == 200 and voice.content[:4] == b"RIFF"
    assert web.get(got["original_url"]).content[:4] == b"RIFF"
    history = web.get(f"/api/families/{fid}/messages", params={"m": ids["Karthik"]}).json()
    assert history["messages"][0]["lang"] == "ta-IN"


def test_text_message_and_unknown_links(web):
    fam = new_family(web)
    fid, mid = fam["id"], fam["members"][1]["id"]
    r = web.post(f"/api/families/{fid}/messages", data={"m": mid, "text": "Good night everyone"})
    assert r.status_code == 200 and r.json()["original_url"] is None
    assert web.post(f"/api/families/{fid}/messages", data={"m": "nobody", "text": "hi"}).status_code == 404
    assert web.get("/api/families/nope").status_code == 404
    assert web.post(f"/api/families/{fid}/messages", data={"m": mid, "text": " "}).status_code == 400


def test_one_person_starts_and_others_join_by_one_link(web):
    me = {"name": "Ananya", "gender": "female", "generation": 2, "lang": "en-IN"}
    fam = web.post("/api/families", json={"name": "", "members": [me]}).json()
    assert len(fam["members"]) == 1
    nani = {"name": "Meena", "gender": "female", "generation": 0, "lang": "hi-IN", "address_as": "Nani"}
    r = web.post(f"/api/families/{fam['id']}/members", json=nani)
    assert r.status_code == 200 and r.json()["link"].startswith(f"/f/{fam['id']}?m=")
    info = web.get(f"/api/families/{fam['id']}").json()
    assert [m["name"] for m in info["members"]] == ["Ananya", "Meena"]
    assert web.post(f"/api/families/{fam['id']}/members", json={"name": "", "gender": "x"}).status_code == 400
    assert web.post("/api/families/nope/members", json=nani).status_code == 404


def test_a_long_story_goes_through_dictate(client):
    fam = members()
    p = process_message(client, fam[0], fam, audio=silent_wav(45))
    assert "dictate" in p.stages_ms and "speech_to_text" not in p.stages_ms
    assert p.source_text.startswith("बेटा")
    assert p.deliveries["1"].translated and p.deliveries["2"].translated


def test_a_short_clip_still_uses_speech_to_text(client):
    fam = members()
    p = process_message(client, fam[0], fam, audio=silent_wav(5))
    assert "speech_to_text" in p.stages_ms and "dictate" not in p.stages_ms


def test_a_photo_is_read_and_reaches_everyone(web):
    fam = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY}).json()
    nani, ananya = fam["members"][0], fam["members"][1]
    jpg = b"\xff\xd8\xff\xe0" + b"0" * 2000
    r = web.post(f"/api/families/{fam['id']}/messages", data={"m": nani["id"]},
                 files={"photo": ("photo.jpg", jpg, "image/jpeg")})
    assert r.status_code == 200
    m = r.json()
    assert m["kind"] == "photo" and m["photo_url"] and "read_photo" in m["stages_ms"]
    got = web.get(f"/api/families/{fam['id']}/messages", params={"m": ananya["id"]}).json()["messages"][-1]
    assert got["translated"] and got["lang"] == "en-IN"
    assert web.get(m["photo_url"]).headers["content-type"] == "image/jpeg"


def test_photo_text_drops_markup():
    from rishta.message import photo_text
    md = "# शुभ विवाह\n\n<table><tr><td>रविवार</td></tr></table>\n**ज़रूर आना**"
    assert photo_text(md) == "शुभ विवाह\nरविवार\nज़रूर आना"


def test_translation_chatter_is_removed():
    from rishta.message import strip_chatter
    raw = ('Here\'s the translation of the given Hindi text into English, following the provided guidelines:\n\n'
           '"Dear Annu,\nPlease do come with your family."')
    assert strip_chatter(raw) == "Dear Annu,\nPlease do come with your family."
    assert strip_chatter("Did you eat?") == "Did you eat?"
    assert strip_chatter('She said "come home" today.') == 'She said "come home" today.'


def test_a_baby_boy_is_not_the_listener():
    from rishta.rules.check import _kin_hits
    from rishta.relationship import _calling
    for s, calling in [("पड़ोस वाली शर्मा आंटी की बहू को बेटा हुआ है।", False), ("मेरा बेटा कल आएगा।", False),
                       ("अरे बेटा, खाना खाया?", True), ("कैसी है बेटा?", True)]:
        h = next(h for h in _kin_hits(s, "hi") if "child_endearment" in h.concepts)
        assert _calling(s, h) is calling


def test_how_it_was_made_and_plain_comparison(web):
    fam = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY}).json()
    nani, ananya = fam["members"][0], fam["members"][1]
    base = f"/api/families/{fam['id']}"
    m = web.post(f"{base}/messages", data={"m": nani["id"], "text": "बेटा, खाना खाया?"}).json()
    got = next(x for x in web.get(f"{base}/messages", params={"m": ananya["id"]}).json()["messages"] if x["id"] == m["id"])
    assert got["model"] and "same_meaning" in got and got["heard_by"] == ""
    r = web.get(f"{base}/messages/{m['id']}/plain", params={"m": ananya["id"]})
    assert r.status_code == 200 and "plain" in r.json()
    # the sender's own copy wasn't translated
    assert web.get(f"{base}/messages/{m['id']}/plain", params={"m": nani["id"]}).status_code == 400


def test_sample_family_is_ready_to_use(web):
    data = web.post("/api/families/sample").json()
    assert data["sample"] is True
    names = [m["name"] for m in data["members"]]
    assert names == ["Ananya", "Meena", "Karthik", "Rahul"]
    nani = next(m for m in data["members"] if m["name"] == "Meena")
    assert nani["is_elder"] and nani["address_as"] == "Nani"
    assert set(data["links"]) == {m["id"] for m in data["members"]}
    got = web.get(f"/api/families/{data['id']}").json()
    assert got["sample"] is True


def test_ordinary_family_is_not_a_sample(web):
    data = web.post("/api/families", json={"name": "Ours", "members": [
        {"name": "Asha", "gender": "female", "generation": 2, "lang": "en-IN"}]}).json()
    assert data["sample"] is False


def test_a_short_pdf_is_read_like_a_photo(web):
    fam = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY}).json()
    nani = fam["members"][0]
    pdf = b"%PDF-1.4\n1 0 obj << /Type /Pages /Count 1 >>\n2 0 obj << /Type /Page >>\n%%EOF"
    r = web.post(f"/api/families/{fam['id']}/messages", data={"m": nani["id"]},
                 files={"photo": ("document.pdf", pdf, "application/pdf")})
    assert r.status_code == 200
    m = r.json()
    assert m["photo_kind"] == "pdf"
    assert web.get(m["photo_url"]).headers["content-type"] == "application/pdf"


def test_long_pdfs_and_other_files_are_refused(web):
    fam = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY}).json()
    nani = fam["members"][0]
    long_pdf = b"%PDF-1.4\n" + b"<< /Type /Page >>\n" * 6
    r = web.post(f"/api/families/{fam['id']}/messages", data={"m": nani["id"]},
                 files={"photo": ("document.pdf", long_pdf, "application/pdf")})
    assert r.status_code == 400 and "5 pages" in r.json()["error"]
    r = web.post(f"/api/families/{fam['id']}/messages", data={"m": nani["id"]},
                 files={"photo": ("notes.txt", b"hello there", "text/plain")})
    assert r.status_code == 400


def test_pdf_page_count():
    from rishta.sarvam import pdf_pages
    assert pdf_pages(b"\xff\xd8\xff") == 0
    assert pdf_pages(b"%PDF-1.7 << /Type /Pages >> << /Type /Page >> << /Type/Page >>") == 2


def test_english_letters_for_indian_scripts(web):
    client = web
    f = client.post("/api/families", json={"name": "T", "members": [
        {"name": "Ananya", "gender": "female", "generation": 2, "lang": "en-IN"},
        {"name": "Meena", "gender": "female", "generation": 0, "lang": "hi-IN", "address_as": "Nani"}]}).json()
    ana, nani = f["members"][0]["id"], f["members"][1]["id"]
    m = client.post(f"/api/families/{f['id']}/messages", data={"m": nani, "text": "बेटा, खाना खाया?"}).json()
    r = client.get(f"/api/families/{f['id']}/messages/{m['id']}/roman", params={"m": ana}).json()
    assert r["say"] is None and r["orig"]           # English copy; the Hindi original in English letters
    r2 = client.get(f"/api/families/{f['id']}/messages/{m['id']}/roman", params={"m": nani}).json()
    assert r2["say"] and r2["orig"] is None         # her own Hindi, not translated
    assert client.get(f"/api/families/{f['id']}/messages/{m['id']}/roman", params={"m": "nobody"}).status_code == 404


def _wav(seconds: float) -> bytes:
    import io, wave
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return b.getvalue()


def test_own_voice_needs_consent_and_a_proper_clip(web):
    client = web
    f = client.post("/api/families", json={"name": "T", "members": [
        {"name": "Ananya", "gender": "female", "generation": 2, "lang": "en-IN"},
        {"name": "Meena", "gender": "female", "generation": 0, "lang": "hi-IN", "address_as": "Nani"}]}).json()
    fid, ana = f["id"], f["members"][0]["id"]
    url = f"/api/families/{fid}/members/{ana}/own-voice"
    clip = {"audio": ("v.wav", _wav(12), "audio/wav")}
    assert client.post(url, files=clip, data={"consent": ""}).status_code == 400          # no consent
    assert client.post(url, files={"audio": ("v.wav", _wav(3), "audio/wav")},
                       data={"consent": "yes"}).status_code == 400                         # too short
    assert client.post(url, files=clip, data={"consent": "yes"}).json() == {"own_voice": True}
    fam = client.get(f"/api/families/{fid}").json()
    assert next(m for m in fam["members"] if m["id"] == ana)["own_voice"] is True
    # her message is spoken to Nani in her saved voice
    m = client.post(f"/api/families/{fid}/messages", data={"m": ana, "text": "I miss you, Nani"}).json()
    nani = f["members"][1]["id"]
    assert client.get(f"/api/families/{fid}/messages/{m['id']}/voice", params={"m": nani}).status_code == 200
    assert client.delete(url).json() == {"own_voice": False}


def test_weekly_letter_retells_the_week(web):
    client = web
    f = client.post("/api/families", json={"name": "T", "members": [
        {"name": "Ananya", "gender": "female", "generation": 2, "lang": "en-IN"},
        {"name": "Meena", "gender": "female", "generation": 0, "lang": "hi-IN", "address_as": "Nani"}]}).json()
    fid, ana, nani = f["id"], f["members"][0]["id"], f["members"][1]["id"]
    empty = client.get(f"/api/families/{fid}/letter", params={"m": nani}).json()
    assert empty["text"] == ""                                   # nothing said, no letter
    client.post(f"/api/families/{fid}/messages", data={"m": ana, "text": "I got an A in maths!"})
    d = client.get(f"/api/families/{fid}/letter", params={"m": nani}).json()
    assert "Ananya" in d["text"]
    mine = client.get(f"/api/families/{fid}/letter", params={"m": ana}).json()
    assert mine["text"] == ""                                    # her own messages are not news to her


def test_voice_helper_tools_need_the_family_key(web):
    client = web
    f = client.post("/api/families", json={"name": "T", "members": [
        {"name": "Ananya", "gender": "female", "generation": 2, "lang": "en-IN"},
        {"name": "Meena", "gender": "female", "generation": 0, "lang": "hi-IN", "address_as": "Nani"}]}).json()
    fid, ana, nani = f["id"], f["members"][0]["id"], f["members"][1]["id"]
    h = client.get(f"/api/families/{fid}/helper", params={"m": nani}).json()
    assert client.get("/api/agent/news", params={"family": fid, "member": nani, "key": "wrong"}).status_code == 403
    client.post(f"/api/families/{fid}/messages", data={"m": ana, "text": "I got an A in maths!"})
    news = client.get("/api/agent/news", params={"family": fid, "member": nani, "key": h["key"]}).json()
    assert news["news"]
    r = client.post("/api/agent/reply", json={"family": fid, "member": nani, "key": h["key"], "text": "शाबाश बेटा!"}).json()
    assert r["ok"]
    msgs = client.get(f"/api/families/{fid}/messages", params={"m": ana}).json()["messages"]
    assert msgs[-1]["from"]["id"] == nani
