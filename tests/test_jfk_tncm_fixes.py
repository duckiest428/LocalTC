"""Kennedy to Princess Juliana: a taxi readback run together by speech-to-text, the A330 lifting off that wasn't landing,
"ready for departure" said once, the ULUBA1 joining 10's final (no loop out west), the backtrack after landing, the
ramp's words kept to its own, its goodbye, and the cards of aircraft other add-ons fly."""

import math

from test_us_procedures import END, GEO, _at, _fix

from localtc.atc_core import procedures, sim_flights, vectors
from localtc.atc_core.phraseology import TemplateLibrary
from localtc.atc_core.readback import GrammarInterpreter, InterpretContext, PendingReadback
from localtc.atc_core.values import Callsign
from localtc.ground.lines import Words
from localtc.ground.model import ATC_WORDS, NAMES_KEPT
from localtc.sim_api import TrafficFlight

JETBLUE = Callsign("JBU1587", telephony="JetBlue", flight_number="1587")
LIBRARY = TemplateLibrary.load()


def _taxi_pending():
    slots = {"callsign": JETBLUE, "runway": "31L", "taxi_route": ("F", "A", "G", "Z"), "hold_short": "22R"}
    r = LIBRARY.render("ground.taxi_out_hold_short", slots)
    return PendingReadback("ground.taxi_out_hold_short", r.controller, r.expected, r.required, r.optional)


def test_taxiways_run_together_are_split_again():
    got = GrammarInterpreter().interpret("Taxi runway 31L via FA, G, Z, Hold short runway 22R, JetBlue 1587.",
                                         _taxi_pending(), InterpretContext(callsign=JETBLUE))
    assert got.status == "correct", got


def test_foxtrot_misheard_is_still_foxtrot():
    got = GrammarInterpreter().interpret("Runway 31L, taxi via Foxtra Alpha Golf Zulu, hold short 22R, JetBlue 1587.",
                                         _taxi_pending(), InterpretContext(callsign=JETBLUE))
    assert got.status == "correct" and got.values["taxi_route"] == ("F", "A", "G", "Z"), got


def test_a_route_missing_taxiways_is_still_wrong():
    got = GrammarInterpreter().interpret("Taxi via F, Z, JetBlue 1587.", _taxi_pending(), InterpretContext(callsign=JETBLUE))
    assert got.status != "correct"


def test_an_aircraft_another_add_on_flies_is_not_parked():
    """MSFS gives every aircraft an add-on created "STATE_WAIT_INIT_CONFIRM": LocalTC's airliners in the cruise were
    "parked" on their cards."""
    assert sim_flights.stage(TrafficFlight(object_id=1, state="STATE_WAIT_INIT_CONFIRM")) == ""
    assert sim_flights.stage(TrafficFlight(object_id=1, state="STATE_SLEEP")) == "parked"


def test_a_star_that_goes_on_down_the_final_joins_it():
    """The ULUBA1: in at 53 degrees to ULUBA, 10 miles out on the final, then on to the field's VOR."""
    star = (_fix("SLUGO", 25.0, -20.0), _fix("ULUBA", 10.0, -0.5), _fix("PJM", 0.5, 0.0))
    assert procedures.star_join(GEO, END, star) is star[1]
    lat, lon = _at(15.0, -8.0)
    assert procedures.shortcut_nm(GEO, END, star, star[-1], lat, lon, END.heading_true + 40.0) >= 0.0  # (not used: it joins)


def test_a_jet_19_miles_out_at_8400_feet_isnt_sent_round():
    lat, lon = _at(19.0, -2.0)
    leg = vectors.vector(GEO, END, lat, lon, heading_true=(END.heading_true + 45) % 360)
    assert not vectors.too_high(leg, 8375.0 + GEO.airport.elev_ft, GEO.airport.elev_ft)


def test_the_ramp_never_adds_atc_words_or_loses_the_controller():
    draft, reply = "Tug's ready when you are. We just need you cleared by ground first.", \
        "Push is ready, just need you to line up on the ramp."
    assert {w.lower() for w in ATC_WORDS.findall(reply)} - {w.lower() for w in ATC_WORDS.findall(draft)}
    assert any(n in draft.lower() and n not in reply.lower() for n in NAMES_KEPT)


def test_the_ramp_says_goodbye_with_the_destination():
    words = Words(seed=1)
    assert "Sint Maarten" in words.line("farewell", place="Sint Maarten")
    assert words.line("farewell_no_place")
    german = Words(seed=1, language="de")
    assert "Sint Maarten" in german.line("farewell", place="Sint Maarten") and "nach X" in german.line("farewell", place="X")  # (in German, one of its ways)


def test_the_backtrack_is_said_in_every_language():
    for code in ("", "de", "fr", "zh"):
        library = TemplateLibrary.load(style="icao", language=code) if code else TemplateLibrary.load(style="icao")
        assert "10" in library.say("backtrack_lead", runway="10").display
    assert "back-taxi" in LIBRARY.say("backtrack_lead", runway="10").display


def test_the_backtrack_check_sees_the_way_in_behind():
    from types import SimpleNamespace

    from localtc.atc_core.engine import AtcEngine

    runway = END.runway
    tx, ty = END.threshold
    c = math.radians(END.heading_true)
    far = (tx + math.sin(c) * 2500, ty + math.cos(c) * 2500)  # rolled out 2.5 km down the runway
    lat, lon = GEO.frame.to_latlon(*far)
    own = SimpleNamespace(lat=lat, lon=lon, hdg_true=END.heading_true)
    back = [far, (far[0] - math.sin(c) * 300, far[1] - math.cos(c) * 300)]  # the way in: back towards the threshold
    on = [far, (far[0] + math.sin(c) * 300, far[1] + math.cos(c) * 300)]
    assert AtcEngine._backtracks(GEO, runway, own, back)
    assert not AtcEngine._backtracks(GEO, runway, own, on)
