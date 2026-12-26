from rishta.context import keep_dishes, kin_spelling, needs_reference
from rishta.rules.check import check_respect


def test_kin_words_take_dictionary_spelling():
    assert kin_spelling("Kavita Mausi", "hi-IN") == ("Kavita मौसी", "Kavita")
    assert kin_spelling("Nani", "hi-IN")[1] == ""


def test_family_foods_kept_by_name_into_english():
    out = keep_dishes("तेरी बुआ आई थी कल, तेरे लिए लड्डू छोड़ गई है।", "hi-IN", "en-IN")
    assert "laddoo" in out and "लड्डू" not in out
    assert keep_dishes("लड्डू", "hi-IN", "ta-IN") == "लड्डू"    # only into English


def test_reference_check_only_with_context_and_pronoun():
    said = "उससे कहना कि मुझे फ़ोन करे।"
    assert needs_reference(said, "hi-IN", "en-IN", [("Meena", "तेरी मम्मी कैसी है?")])
    assert not needs_reference(said, "hi-IN", "en-IN", [])
    assert not needs_reference("मुझे फ़ोन करना।", "hi-IN", "en-IN", [("Meena", "hi")])
    assert not needs_reference(said, "hi-IN", "ta-IN", [("Meena", "hi")])


def test_tum_commands_to_an_elder_are_flagged():
    found = {f.found for f in check_respect("दादाजी, भारी चीजें मत उठाओ, पापा से कहो।", "hi", "to_elder")}
    assert {"उठाओ", "कहो"} <= found
    assert not check_respect("दादाजी, भारी चीज़ें मत उठाइए, पापा से कहिए।", "hi", "to_elder")
