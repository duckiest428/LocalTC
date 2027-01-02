"""Los Angeles to Seattle in a 777: pushed the wrong way for its taxi route, sent direct to another departure's fix,
"roger" to readbacks, R-NAV spelled out, and ground and tower sending a landed flight to each other at 16C, then cleared
for takeoff on it."""

import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import msgspec
import pytest
from test_engine import parked_engine, say, transmissions

from localtc.atc_core.engine import AtcEngine, EngineConfig, _known_fix
from localtc.atc_core.facilities import Facility
from localtc.atc_core.readback import GrammarInterpreter, InterpretContext, PendingReadback
from localtc.atc_core.readback.interpreter import Interpretation
from localtc.atc_core.route import RouteFix
from localtc.atc_core.routing import Offer
from localtc.atc_core.session import Exchange
from localtc.replay import Recording
from localtc.sim_api import AirportData, OwnshipState, TrafficTarget
from localtc.stt.vocabulary import VocabularyHints, build_prompt, echoes_prompt, fixup
from localtc.tts.aviation import speakable

FIXTURES = Path(__file__).parent / "fixtures"
GROUND = Facility("ground", "Seattle Tacoma Ground", 121.7, "KSEA")
TOWER = Facility("tower", "Seattle Tacoma Tower", 119.9, "KSEA")
DEPARTURE = Facility("departure", "Socal Departure", 125.2)


def own_at(lat: float, lon: float, *, hdg: float = 180.0, gs: float = 0.0, ground: bool = True, alt: float = 430.0) -> OwnshipState:
    return OwnshipState(
        t=0, lat=lat, lon=lon, alt_msl_ft=alt, alt_indicated_ft=alt, alt_agl_ft=0 if ground else 9000, altimeter_inhg=29.8,
        hdg_mag=hdg - 15, hdg_true=hdg, ias_kt=gs, gs_kt=gs, vs_fpm=0, on_ground=ground, squawk="6532", xpdr_mode="alt",
        com1_mhz=119.9, com2_mhz=121.5, parking_brake=False, engine_running=True, wind_dir_true=100, wind_kt=3, magvar=15)


# --- the pushback --------------------------------------------------------------------------------------------------------


def test_the_tail_goes_the_way_that_faces_the_route():
    """Terminal 3's gate 34: the lane behind is joined on the west, the route then goes up and east."""
    gate = own_at(33.947029, -118.408262, hdg=147.8)
    path = [(13, -20), (-82, -6), (-89, 53), (-52, 58), (-56, 101), (-60, 149), (172, 178), (410, 206)]
    assert AtcEngine._way_after_push(gate, (0.0, 0.0), path) == "right"
    mirrored = msgspec.structs.replace(gate, hdg_true=360 - 147.8)
    assert AtcEngine._way_after_push(mirrored, (0.0, 0.0), [(-x, y) for x, y in path]) == "left"
    assert AtcEngine._way_after_push(own_at(0, 0, hdg=0.0), (0.0, 0.0), [(0, 50), (0, 300)]) is None  # all of it ahead


@pytest.mark.parametrize("words, said", [
    ("request tail right, N172LT", "tail right"), ("Request tail. Roger. N172LT.", "tail right"),
    ("can we get a tail left instead", "tail left"), ("Request tail N172LT.", "tail left or tail right?"),
])
def test_a_tail_asked_for_at_the_gate(words, said):
    engine, own = parked_engine()
    own = msgspec.structs.replace(own, com1_mhz=engine.facility("ground").mhz)
    engine.handle(msgspec.structs.replace(own, t=2))
    say(engine, own, 10, "N172LT request pushback")
    assert "pushback" in engine.state.clearances
    engine.cleared_tail = "left" if "right" in said else "right"
    assert said in transmissions(say(engine, own, 30, words))[-1].text
    if "?" in said:
        assert "tail right" in transmissions(say(engine, own, 45, "right, N172LT"))[-1].text


# --- direct to a fix ------------------------------------------------------------------------------------------------------


@pytest.fixture
def flying() -> AtcEngine:
    engine = AtcEngine(EngineConfig(callsign="UAL149", origin="KLAX", destination="KSEA", seed=3, route=(
        RouteFix("DLREY", 33.9437, -118.4651, 2800, "CLB"), RouteFix("MLIBU", 33.9927, -118.6773, 9000, "CLB"),
        RouteFix("CSTRO", 34.45, -118.9, 17000, "CLB"), RouteFix("SHIMR", 35.6, -119.2, 34000, "CRZ"))))
    engine.state.comms.tuned = DEPARTURE
    engine.state.aircraft = own_at(33.99, -118.7, hdg=300, gs=280, ground=False, alt=9000)
    engine._checked_in.add(DEPARTURE.station)
    engine._departure_fixes = lambda: {"DTAIL", "SEGAW", "DLREY", "CSTRO"}
    engine.sent = []
    engine._schedule = lambda t, iid, slots, *a, **k: engine.sent.append((iid, slots))
    return engine


@pytest.mark.parametrize("said", ["Cease Trail", "Seastrow", "CSTRO", "Castro"])
def test_a_fix_sounded_out_is_the_flights_own(flying, said):
    assert flying._fix_asked(said, flying._known_fixes(), flying.state.aircraft) == "CSTRO"


def test_never_one_of_a_departure_it_isnt_flying_unless_its_said(flying):
    known = flying._known_fixes()
    assert flying._fix_asked("Detale", known, flying.state.aircraft) is None
    assert flying._fix_asked("DTAIL", known, flying.state.aircraft) == "DTAIL"
    assert _known_fix("knob", {"NOBKE", "CSTRO"}) == "NOBKE"


def owed_direct(engine, fix: str) -> None:
    engine.state.pending = PendingReadback("common.direct", "departure", {"fix": fix}, ("fix",), issued_t=1.0)


def test_the_direct_said_back_with_request_in_it_is_its_readback(flying):
    owed_direct(flying, "CSTRO")
    flying._direct(Interpretation(kind="request", intent="request_direct", text="Request direct. Cease trail", values={"fix": "Cease Trail"}),
                   DEPARTURE, 5.0, flying.state.aircraft)
    assert flying.state.pending is None and flying.sent == []


@pytest.mark.parametrize("words, answer", [
    ("United 149 does not have the point detail", ("common.direct_withdrawn", "DTAIL")),
    ("United 149 unable", ("common.direct_withdrawn", "DTAIL")),
    ("United 149. Unable. Direct. Seastrow.", ("common.direct", "CSTRO")),
])
def test_a_direct_the_pilot_cant_take_is_taken_back(flying, words, answer):
    owed_direct(flying, "DTAIL")
    flying._direct_refused(words, flying.state.pending, DEPARTURE, 5.0, flying.state.aircraft)
    assert flying.state.pending is None and [(i, s["fix"]) for i, s in flying.sent] == [answer]


def test_a_shortcut_the_pilot_cant_take_leaves_the_route_as_it_was(flying):
    """Given, the fixes before it are passed by; refused, they're to be flown after all, and nothing explains being off them."""
    flying._route_reached = 1
    flying._give_shortcut(Offer("SHIMR", 3, 30.0, 35.6, -119.2, 1.0, DEPARTURE.station), DEPARTURE, 2.0, flying.state.aircraft)
    assert flying._route_reached == 2 and flying.amendments[-1].state == "active"
    owed_direct(flying, "SHIMR")
    flying._direct_refused("unable, United 149", flying.state.pending, DEPARTURE, 5.0, flying.state.aircraft)
    assert flying._route_reached == 1 and flying.amendments[-1].state == "cancelled"


def test_the_fixes_of_its_own_departure_are_its_own(flying):
    """A plan can leave the SID's fixes out: misheard, they're still found, and another SID's still aren't."""
    own, other = SimpleNamespace(name="SUMMR2", fixes=("FABRA", "ROSIN")), SimpleNamespace(name="OTHER1", fixes=("DTAIL",))
    flying._departures = {"KLAX": (own, other)}
    del flying._departure_fixes
    flying.cfg.sid, flying.state.flight.origin = "SUMMR2", "KLAX"
    known = flying._known_fixes()
    assert flying._fix_asked("Fabre", known, flying.state.aircraft) == "FABRA"
    assert flying._fix_asked("Detale", known, flying.state.aircraft) is None


# --- ATC's own words said back ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("atc, pilot, echo", [
    ("United 149, expect visual approach runway 16R, information Juliett is current, altimeter 29.80.",
     "Expect visual for 16R 2980 United 149.", True),
    ("United 149, convective SIGMET in your area, when able proceed direct CSTRO.", "Direct CSTRO United 149.", True),
    ("United 149, radar contact, maintain FL340.", "Maintain flight level 340, United 149.", True),
    ("United 149, radar contact, maintain FL340.", "Maintain flight level 360, United 149.", False),  # another level
    ("United 149, radar contact, maintain FL340.", "Request flight level 340, United 149.", False),
    ("United 149, say altitude.", "Flight level 340, United 149.", False),  # an answer, not an echo
    ("United 149, expect visual approach runway 16R.", "Can we get the ILS 16R, United 149?", False),
    ("United 149, radar contact, maintain FL340.", "Thanks, United 149.", False),  # handled as before
])
def test_atcs_words_said_back_need_no_answer(flying, atc, pilot, echo):
    flying.state.exchanges.append(Exchange(10.0, "atc", "departure", atc))
    assert flying._echoes_atc(pilot, DEPARTURE, 20.0) is echo
    assert not flying._echoes_atc(pilot, DEPARTURE, 100.0)  # (long after it: news)


# --- R-NAV ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("spoken", ["expect the R-NAV zulu runway one six right approach", "RNAV to DLREY", "cleared R NAV yankee"])
def test_rnav_is_said_r_nav(spoken):
    assert "ar-nav" in speakable(spoken) and "NAV" not in speakable(spoken)


@pytest.mark.parametrize("heard, meant", [
    ("Expect the RNAB Zulu runway 16R", "Expect the RNAV Zulu runway 16R"), ("But the RNAG runway 16R", "But the RNAV runway 16R"),
    ("Request the RNAV RMP Zulu to runway 16R", "Request the RNAV Zulu to runway 16R"),
    ("Expect individual for 16R", "Expect visual for 16R"), ("hole in short of 16 Center", "holding short of 16 Center"),
    ("holding cell of 16 Center", "holding short of 16 Center"), ("Taxi via D. D10 E06 United 149", "Taxi via D. D10 E6 United 149"),
    ("Maintain by level 260", "Maintain flight level 260"), ("Holding short runway 06L", "Holding short runway 06L"),
])
def test_what_speech_to_text_made_of_it(heard, meant):
    assert fixup(heard) == meant


def test_the_push_line_read_back_by_whisper_is_no_call():
    """A press with no speech in it can come out as the prompt: it would have been a tail asked for."""
    line = "Push and start approved, tail left. Request tail right."
    hints = VocabularyHints(callsign="UAL149", callsign_spoken="United 149", extra=(line,))
    assert echoes_prompt(line, hints) and not echoes_prompt("Request tail right.", hints)


def test_whisper_is_primed_for_rnav():
    assert "RNAV" in build_prompt(VocabularyHints(callsign="UAL149", callsign_spoken="United 149"))


# --- landed, with another runway to cross ------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def ksea():
    return next(e.airport for e in Recording(FIXTURES / "real_cyvr_ksea").events()
                if isinstance(e, AirportData) and e.airport.icao == "KSEA")


@pytest.fixture
def landed(ksea) -> AtcEngine:
    engine = AtcEngine(EngineConfig(callsign="UAL149", origin="KLAX", destination="KSEA", seed=3))
    engine.handle(AirportData(t=0.0, airport=ksea))
    engine.state.assignments.arrival_runway, engine.state.assignments.departure_runway = "16R", "24L"
    return engine


def at(engine, ident: str, along_m: float, side_m: float = 0.0, tuned: Facility = TOWER, **kw) -> OwnshipState:
    """``along_m`` down ``ident`` and ``side_m`` right of it, landed and taxiing in on ``tuned``; what's said goes to ``sent``."""
    geo = engine.geometry("KSEA")
    end = geo.end(ident)
    u = math.radians(end.heading_true)
    lat, lon = geo.frame.to_latlon(end.threshold[0] + along_m * math.sin(u) + side_m * math.cos(u),
                                   end.threshold[1] + along_m * math.cos(u) - side_m * math.sin(u))
    own = own_at(lat, lon, hdg=end.heading_true, **kw)
    engine.handle(own)
    engine._landed, engine.state.phase, engine.state.comms.tuned = True, "TAXI_IN", tuned
    engine.sent = []
    engine._schedule = lambda t, iid, slots, *a, **k: engine.sent.append((iid, slots, k.get("handoff_to")))
    return own


def read(engine, words: str) -> Interpretation:
    return GrammarInterpreter().interpret(words, None, InterpretContext(callsign=engine._callsign()))


def test_tower_keeps_a_flight_with_16c_to_cross(landed):
    landed._vacate(1.0, at(landed, "16R", 1200.0, gs=70.0))
    (iid, slots, handoff), = landed.sent
    assert iid == "tower.exit_hold_short" and slots["hold_short"] == "16C" and handoff is None
    assert "16C" in landed._tower_crosses


def test_nothing_to_cross_from_16l_is_ground_as_before(landed):
    landed.state.assignments.arrival_runway = "16L"
    landed._vacate(1.0, at(landed, "16L", 1200.0, gs=70.0))
    assert landed.sent[0][0] in ("tower.exit_vacate", "tower.exit_vacate_welcome", "tower.exit_contact_ground")


@pytest.mark.parametrize("facility", [TOWER, GROUND])
@pytest.mark.parametrize("words", ["Seattle, United 149, holding short of 16 Center at November", "United 149 holding short runway 16C"])
def test_holding_short_on_the_way_in_is_crossed_by_whoever_hears_it(landed, facility, words):
    own = at(landed, "16C", 1500.0, 100.0, facility)
    interp = read(landed, words)
    assert landed._holding_on_the_way_in(interp, words, own) == "16C"
    landed._crossing_request(replace(interp, kind="request", values={"runway": "16C"}), facility, 5.0, own)
    (iid, slots, handoff), = landed.sent
    assert iid == "ground.cross_runway" and slots["runway"] == "16C"
    assert (handoff is not None) == (facility is TOWER)  # (tower's crossing comes with ground's frequency)


def test_ready_for_departure_is_still_a_departure(landed):
    own, words = at(landed, "16C", 1500.0, 100.0), "holding short 16C, ready for departure"
    assert landed._holding_on_the_way_in(read(landed, words), words, own) is None


def test_the_taxi_in_asked_for_while_holding_short_is_grounds_taxi(landed):
    words = "off 16R, holding short of 16C, request taxi to the gate"
    own = at(landed, "16C", 1500.0, 100.0, GROUND)
    assert landed._holding_on_the_way_in(read(landed, words), words, own) is None
    own = at(landed, "16C", 1500.0, 100.0, TOWER)  # tower has no taxi to give: across first
    assert landed._holding_on_the_way_in(read(landed, words), words, own) == "16C"


def test_asking_whether_to_hold_short_is_no_call_to_cross(landed):
    words = "are we holding short of 16C?"
    assert landed._holding_on_the_way_in(read(landed, words), words, at(landed, "16C", 1500.0, 100.0)) is None


def test_held_for_landing_traffic_first_then_crossed(landed):
    final = at(landed, "16C", -3000.0)
    own = at(landed, "16C", 1500.0, 100.0)
    landed._traffic = {1: TrafficTarget(object_id=1, atc_id="ASA1", atc_model="B738", lat=final.lat, lon=final.lon,
                                        hdg_true=final.hdg_true, alt_ft=950.0, gs_kt=140.0, on_ground=False)}
    landed._crossing_request(Interpretation(kind="request", values={"runway": "16C"}), TOWER, 5.0, own)
    assert landed.sent[0][0] == "ground.hold_short_landing"
    landed._traffic = {}
    assert landed._watch_cross_after(landed.conditions.active("cross_after"), own)
    assert landed.sent[-1][0] == "ground.cross_runway" and landed.sent[-1][2] is not None
