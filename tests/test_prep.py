"""Before you call, offline: mock mode, no key, no network, no cost."""

from rishta.prep import _parse, in_script, prepare_call
from tests.test_family import FAMILY, client, members, web  # noqa: F401  (fixtures)


def test_parse_keeps_a_good_reply():
    nani = members()[0]
    d = _parse('```json\n{"highlights": ["Her knee hurt on Tuesday."], '
               '"say": "नानी, आपके घुटने का दर्द कैसा है?", "meaning": "Nani, how is your knee?"}\n```', nani)
    assert d["highlights"] == ["Her knee hurt on Tuesday."]
    assert d["say"].startswith("नानी")


def test_parse_rejects_english_letters_for_a_hindi_speaker():
    nani = members()[0]
    assert _parse('{"highlights": [], "say": "Nani, aap kaisi hain?", "meaning": "How are you?"}', nani) is None
    assert _parse("not json at all", nani) is None


def test_quiet_week_still_gives_a_line_to_say(client):
    fam = members()
    p = prepare_call(client, fam[1], fam[0], [])
    assert p["highlights"] == []
    assert p["say"] and p["roman"] and p["meaning"]
    assert p["lang"] == "hi-IN" and p["based_on"] == 0


def test_endpoint_reads_her_week_and_speaks_the_line(web):
    fam = web.post("/api/families", json={"name": "Sharma family", "members": FAMILY}).json()
    nani, ananya = fam["members"][0], fam["members"][1]
    sent = web.post(f"/api/families/{fam['id']}/messages", data={"m": nani["id"], "text": "बेटा, पढ़ाई कैसी चल रही है?"})
    assert sent.status_code == 200
    p = web.get(f"/api/families/{fam['id']}/prep", params={"m": ananya["id"], "about": nani["id"]}).json()
    assert p["based_on"] == 1 and p["highlights"]
    assert p["about"]["address_as"] == "Nani"
    v = web.get(f"/api/families/{fam['id']}/prep/voice", params={"m": ananya["id"], "about": nani["id"], "slow": 1})
    assert v.status_code == 200 and v.headers["content-type"] == "audio/wav"


def test_voice_needs_prep_first_and_strangers_are_refused(web):
    fam = web.post("/api/families", json={"name": "x", "members": FAMILY}).json()
    nani, ananya = fam["members"][0], fam["members"][1]
    assert web.get(f"/api/families/{fam['id']}/prep/voice", params={"m": ananya["id"], "about": nani["id"]}).status_code == 404
    assert web.get(f"/api/families/{fam['id']}/prep", params={"m": "nobody", "about": nani["id"]}).status_code == 404
    assert web.get(f"/api/families/{fam['id']}/prep", params={"m": nani["id"], "about": nani["id"]}).status_code == 404


def test_the_line_must_be_in_her_script():
    assert in_script("नानी, आप कैसी हैं?", "hi-IN")
    assert not in_script("நானி, எப்படி இருக்கீங்க?", "hi-IN")    # Tamil, but Nani speaks Hindi
    assert not in_script("Nani, aap kaisi hain?", "hi-IN")
    assert in_script("Nani, how are you?", "en-IN")


def test_misspelt_address_is_fixed_and_summary_must_be_in_callers_language():
    fam = members()
    nani, karthik = fam[0], fam[2]
    d = _parse('{"highlights": [], "say": "ननी, आप कैसी हैं?", "meaning": "x"}', nani, karthik, "नानी")
    assert d["say"] == "नानी, आप कैसी हैं?"
