"""FAA speech formatting and template library validation/rendering."""

import pytest

from localtc.atc_core.phraseology import TemplateError, TemplateLibrary
from localtc.atc_core.phraseology import speech
from localtc.atc_core.values import Approach, Callsign, Wind


@pytest.mark.parametrize(("value", "spoken"), [
    ("34L", "three four left"), ("04", "four"), ("16R", "one six right"), ("09C", "niner center"), ("36", "three six"),
])
def test_runway(value, spoken):
    assert speech.runway(value) == spoken


@pytest.mark.parametrize(("value", "spoken"), [
    (121.8, "one two one point eight"), (124.675, "one two four point six seven five"), (120.0, "one two zero point zero"),
    (118.305, "one one eight point three zero five"),
])
def test_frequency(value, spoken):
    assert speech.frequency(value) == spoken


@pytest.mark.parametrize(("value", "spoken", "display"), [
    (5000, "five thousand", "5,000"), (3500, "three thousand five hundred", "3,500"),
    (12000, "one two thousand", "12,000"), (10500, "one zero thousand five hundred", "10,500"),
    (800, "eight hundred", "800"), (18000, "flight level one eight zero", "FL180"), (35000, "flight level three five zero", "FL350"),
])
def test_altitude(value, spoken, display):
    assert speech.altitude(value) == spoken
    assert speech.altitude_display(value) == display


@pytest.mark.parametrize(("callsign", "spoken", "display"), [
    (Callsign("N172LT"), "november one seven two lima tango", "N172LT"),
    (Callsign("N172LT", type_name="Skyhawk", abbreviated=True), "Skyhawk two lima tango", "Skyhawk 2LT"),
    (Callsign("N172LT", abbreviated=True), "november two lima tango", "2LT"),
    (Callsign("ASA123", telephony="Alaska", flight_number="123"), "Alaska one twenty-three", "Alaska 123"),
    (Callsign("DAL1234", telephony="Delta", flight_number="1234"), "Delta twelve thirty-four", "Delta 1234"),
    (Callsign("UAL100", telephony="United", flight_number="100"), "United one hundred", "United 100"),
    (Callsign("SWA5", telephony="Southwest", flight_number="5"), "Southwest five", "Southwest 5"),
])
def test_callsign(callsign, spoken, display):
    assert speech.callsign(callsign) == spoken
    assert speech.callsign_display(callsign) == display


def test_misc_formats():
    assert speech.squawk("4521") == "four five two one"
    assert speech.heading(5) == "zero zero five" and speech.heading(360) == "three six zero"
    assert speech.altimeter(29.92) == "two niner niner two"
    assert speech.taxi_route(("C", "A", "A1")) == "charlie, alpha, alpha one"
    assert speech.wind(Wind(150, 8)) == "one five zero at eight" and speech.wind(Wind(150, 2)) == "calm"
    assert speech.approach(Approach("ILS", "14R")) == "I L S runway one four right"
    assert speech.airport_name("SNOHOMISH CO (PAINE FLD)", "KPAE") == "Paine Field"
    assert speech.airport_name("BOEING FLD/KING CO INTL", "KBFI") == "Boeing Field"
    assert speech.station_name("SEATTLE APPROACH") == "Seattle Approach"


def test_builtin_templates_load_and_render_both_forms():
    library = TemplateLibrary.load()
    rendered = library.render("tower.takeoff", {"callsign": Callsign("N172LT"), "runway": "34L"})
    assert rendered.text == "N172LT, runway 34L, fly runway heading, cleared for takeoff."
    assert rendered.spoken == "november one seven two lima tango, runway three four left, fly runway heading, cleared for takeoff."
    assert rendered.expected == {"runway": "34L", "cleared_for_takeoff": True}
    assert (rendered.required, rendered.controller) == (("runway", "cleared_for_takeoff"), "tower")


def test_render_errors():
    library = TemplateLibrary.load()
    with pytest.raises(TemplateError, match="missing slot"):
        library.render("tower.takeoff", {"callsign": Callsign("N172LT")})
    with pytest.raises(TemplateError, match="expects"):
        library.render("tower.takeoff", {"callsign": Callsign("N172LT"), "runway": 34})
    with pytest.raises(TemplateError, match="no template"):
        library.get("tower.nope")


def test_validation_catches_bad_templates(tmp_path):
    (tmp_path / "bad.toml").write_text(
        '[[template]]\nid = "x.bad"\ncontroller = "tower"\ntext = ["{callsign}, {nonsense}"]\n'
        'readback = { required = ["telepathy"] }\n',
        encoding="utf-8",
    )
    with pytest.raises(TemplateError) as err:
        TemplateLibrary.load(tmp_path)
    message = str(err.value)
    assert "unknown slot {nonsense}" in message
    assert "no readback extractor for 'telepathy'" in message
    assert "no pilot_readback example" in message


def test_extra_template_dirs_override(tmp_path):
    (tmp_path / "custom.toml").write_text(
        '[[template]]\nid = "common.roger"\ncontroller = "any"\ntext = ["{callsign}, copy that."]\n',
        encoding="utf-8",
    )
    library = TemplateLibrary.load(tmp_path)
    assert library.render("common.roger", {"callsign": Callsign("N1")}).text == "N1, copy that."


def test_flight_numbers_with_letters_after():
    """A chatter callsign ending in two letters stopped the ATC engine 15 times over the Atlantic."""
    assert speech.group_form("551A") == "five fifty-one alpha"
    assert speech.group_form("18AB") == "eighteen alpha bravo"
    assert speech.group_form("1A2") == "one alpha two"


def test_other_flights_checking_in_with_a_centre_are_answered_like_the_pilot():
    from localtc.atc_core.chatter import Chatter, Other, Scene

    chatter = Chatter(TemplateLibrary.load(), seed=3)
    cs = Callsign("EZY18AB", telephony="Easy", flight_number="18AB")
    scene = Scene(controller="center", station="Shanwick Oceanic", others=[Other(1, cs, "level", 37000)])
    replies = {line.text for _ in range(30) for line in chatter.exchange(scene) if line.speaker == "atc"}
    # Mostly the acknowledgement (its level known from the last controller), now and then the level, or a climb
    assert all("FL370" in r or "FL390" in r for r in replies if "maintain" in r)
    # (the acknowledgement in this controller's way: "roger", "radar contact", "identified", or the station alone)
    assert any("Shanwick Oceanic" in r or any(w in r for w in ("roger", "radar contact", "identified")) for r in replies)


def test_a_hundred_or_more_said_in_words():
    """A convective SIGMET 120 miles ahead stopped the ATC engine: number_words only went to 99."""
    assert speech.number_words(120) == "one hundred twenty"
    assert speech.number_words(47) == "forty-seven"


def test_arrivals_on_approach_are_worked_like_the_pilot():
    """ "We have to make sure that other aircraft get told what we get told": approach only ever said "descend and
    maintain" to the others. Now they check in, get vectors, the approach clearance, and tower."""
    from localtc.atc_core.chatter import Chatter, Other, Scene

    chatter = Chatter(TemplateLibrary.load(), seed=5)
    cs = Callsign("DAL1529", telephony="Delta", flight_number="1529")
    ils = Approach.parse("ILS RWY 21L")

    def said(other: Other) -> list[str]:
        scene = Scene(controller="approach", station="Detroit Approach", runway="21L", others=[other], approach=ils,
                      approach_alt=3000, atis="B", handoff=("Metro Tower", 127.05))
        return [f"{line.speaker}: {line.text}" for _ in range(30) for line in chatter.exchange(scene)]

    high = said(Other(1, cs, "descending", 11000, leg="base", heading=306, turn="left"))
    assert any("Detroit Approach, Delta 1529, 11,000, information B" in line for line in high)
    assert any("expect ILS runway 21L approach" in line for line in high)
    assert any("turn left heading 306" in line for line in high)
    cutting_in = said(Other(1, cs, "descending", 4000, leg="intercept", heading=240, turn="right"))
    assert all("turn right heading 240, maintain" in line or line.startswith("pilot") for line in cutting_in)
    assert any("cleared ILS runway 21L approach" in line for line in cutting_in)
    final = said(Other(1, cs, "descending", 3000, leg="final", final_nm=8.0))
    assert final and all("Metro Tower" in line for line in final if line.startswith("atc"))
