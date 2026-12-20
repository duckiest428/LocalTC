"""Dubai to Sydney in the iniBuilds A380, the marks on it: cleared across 30L with a 777 rolling on it, an airport emptied by
a few slow minutes, no "line up and wait", a descent to 1,900 feet, vectors off an arrival with fixes still to fly, "Walton
Approach", thirteen hours read digit by digit, readbacks as speech-to-text wrote them."""

import math
import sys
from pathlib import Path
from types import SimpleNamespace

import msgspec
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_atc_operations import engine_at_kbfi  # noqa: E402
from test_crew_monitor import PROFILES  # noqa: E402
from test_traffic import APT, NOW, RWY, assign, flight, manager, own  # noqa: E402

from localtc.airports import load_airport  # noqa: E402
from localtc.atc_core.airport.geometry import AirportGeometry  # noqa: E402
from localtc.atc_core.facilities import airport_facilities, known_as  # noqa: E402
from localtc.atc_core.phraseology import speech  # noqa: E402
from localtc.atc_core.readback.written import as_read_back  # noqa: E402
from localtc.atc_core.route import Route, RouteFix  # noqa: E402
from localtc.sim_api import AirportData, ArrivalLeg, ArrivalProcedure, RunwayEnd, TrafficTarget  # noqa: E402
from localtc.traffic.ground import Follower, _metres  # noqa: E402
from localtc.traffic.manager import AtcLink  # noqa: E402
from localtc.tts.aviation import said_thousands, speakable  # noqa: E402

YSSY = load_airport(Path(__file__).parent / "fixtures" / "airports_real" / "YSSY.json")


@pytest.fixture(scope="module")
def geo() -> AirportGeometry:
    return AirportGeometry(YSSY)


def rolling(geo, end_ident: str, along_m: float, gs: float, *, ground: bool = True, oid: int = 1, side_m: float = 0.0):
    """One on (or over) the runway, ``along_m`` down it from ``end_ident``'s threshold."""
    end = geo.end(end_ident)
    u = math.radians(end.heading_true)
    x = end.threshold[0] + along_m * math.sin(u) + side_m * math.cos(u)
    y = end.threshold[1] + along_m * math.cos(u) - side_m * math.sin(u)
    lat, lon = geo.frame.to_latlon(x, y)
    return TrafficTarget(object_id=oid, atc_id="UAE229", atc_model="777", lat=lat, lon=lon, hdg_true=end.heading_true,
                         alt_ft=21.0 if ground else 150.0, gs_kt=gs, on_ground=ground)


# --- crossing a runway ---------------------------------------------------------------------------------------------------


@pytest.fixture
def engine(geo):
    e = engine_at_kbfi()
    e.handle(AirportData(t=0.0, airport=YSSY))
    e.state.flight.origin, e.state.flight.destination = "YSSY", "KBFI"
    return e


def holding_at(geo, end_ident: str, along_m: float, side_m: float = 110.0):
    t = rolling(geo, end_ident, along_m, 0.0, side_m=side_m)
    return msgspec.structs.replace(own(), lat=t.lat, lon=t.lon, alt_msl_ft=21.0)


def test_nobody_crosses_ahead_of_one_rolling_on_the_runway(engine, geo):
    """Only the arrivals on final were looked at: cleared across Dubai's 30L with a 777 at 80 knots on its takeoff roll."""
    name, me = geo.end("25").runway.name, holding_at(geo, "25", 1500.0)
    for along, gs, there in ((300.0, 80.0, True), (1200.0, 130.0, True), (1900.0, 140.0, False), (300.0, 5.0, False)):
        engine._traffic = {1: rolling(geo, "25", along, gs)}
        assert (engine._rolling_toward("YSSY", name, me) is not None) is there, (along, gs)
    engine._traffic = {1: rolling(geo, "25", 900.0, 140.0, ground=False)}  # over it, about to touch down
    assert engine._rolling_toward("YSSY", name, me) is not None


def test_held_for_it_the_crossing_comes_once_its_by_and_nobody_else_is(engine, geo):
    from localtc.atc_core.conditions import Condition

    end, me = geo.end("25"), holding_at(geo, "25", 1500.0)
    engine.state.comms.tuned = SimpleNamespace(controller="ground", station="Sydney Ground", mhz=121.7)
    engine.tracker = SimpleNamespace(context=SimpleNamespace(airport=geo), context_builder=engine.tracker.context_builder)
    sent = []
    engine._schedule = lambda t, iid, slots, *a, **k: sent.append((iid, slots))
    engine._hold_for(10.0, end.runway.name, "25", rolling(geo, "25", 300.0, 80.0), "runway_traffic")
    assert sent[0][0] == "ground.hold_short_landing" and "traffic on the runway" in sent[0][1]["message"].display
    c = next(c for c in engine.conditions.items if c.kind == "cross_after" and isinstance(c, Condition))
    engine._traffic = {1: rolling(geo, "25", 900.0, 120.0)}
    assert not engine._watch_cross_after(c, me) and len(sent) == 1
    engine._traffic = {1: rolling(geo, "25", 2000.0, 130.0)}
    assert engine._watch_cross_after(c, me) and sent[-1][0] == "ground.cross_runway"


# --- the departure -------------------------------------------------------------------------------------------------------


def test_one_still_lined_up_holds_the_line_up_before_one_thats_rolling(engine, geo):
    engine._traffic = {1: rolling(geo, "34L", 60.0, 0.0, oid=1), 2: rolling(geo, "34L", 1500.0, 110.0, oid=2)}
    assert engine._departure_blocked("34L")[1].object_id == 1


def test_at_the_line_themselves_nobody_is_in_front_of_the_pilot(engine, geo):
    """Four minutes at Dubai's line as number two, behind a 737 on the runway's other side waiting out the A380's wake."""
    me = msgspec.structs.replace(holding_at(geo, "34L", 80.0, side_m=-100.0), hdg_true=geo.end("34L").heading_true + 90)
    other = rolling(geo, "34L", 40.0, 0.0, side_m=100.0)
    engine._seen_moving = {1}
    engine._traffic = {1: other}
    context = SimpleNamespace(hold_short=SimpleNamespace(runway=geo.end("34L").runway), hold_short_distance_m=20.0)
    engine.tracker = SimpleNamespace(context=context, context_builder=engine.tracker.context_builder)

    def ahead(t: float) -> int:
        engine.state.aircraft = msgspec.structs.replace(me, t=t)
        return len(engine.departures_ahead("34L"))

    assert ahead(100.0) == 0  # (told "number 2" for one on the far side, and lined up a minute later ahead of it)
    context.hold_short_distance_m = 200.0  # further back in the line: whoever's in front is
    assert ahead(130.0) == 1


def test_an_aircraft_stops_with_its_nose_at_the_line():
    path = [(0.0, 0.0), (0.0, 0.002), (0.0, 0.004)]
    short = Follower(list(path), nose_m=36.0)
    assert _metres(*short.points[-1], *path[-1]) == pytest.approx(36.0, abs=1.0)
    assert Follower(list(path), nose_m=36.0, spot=3).points[-1] == path[-1]  # (a stand is another matter)


# --- the arrival -------------------------------------------------------------------------------------------------------


def test_an_arrival_is_flown_to_the_runway_landing_on_not_the_plans():
    """RIVET4 filed for 16L, over the field; landing 34L it goes on to DUDOK and NASHO. Vectored off it 30 miles out."""
    def leg(fix, transition="", lat=-34.0):
        return ArrivalLeg(fix=fix, lat=lat, lon=151.0, transition=transition)

    star = ArrivalProcedure(name="RIVET4", legs=(leg("BIGEM"), leg("TAMMI"), leg("BOOGI", "RW16L"), leg("TESAT", "RW16L"),
                                                 leg("BOOGI", "RW34L"), leg("DUDOK", "RW34L"), leg("NASHO", "RW34L")))
    engine = engine_at_kbfi()
    engine.cfg.star, engine.state.flight.destination = "RIVET4", "YSSY"
    engine._arrivals_at["YSSY"], engine._star_legs["RIVET4"] = (star,), star.legs
    fixes = [RouteFix("RIVET", -34.28, 150.43, via="Y59"), *(RouteFix(i, -34.0, 151.0, stage="DSC", via="RIVET4")
                                                             for i in ("BIGEM", "TAMMI", "BOOGI", "TESAT", "YSSY"))]
    engine.route = Route(tuple(fixes))
    engine._star_for_runway("34L")
    assert [f.ident for f in engine.route.fixes] == ["RIVET", "BIGEM", "TAMMI", "BOOGI", "DUDOK", "NASHO", "YSSY"]
    engine._star_for_runway("34L")  # again: as it is
    assert len(engine.route.fixes) == 7


def test_one_round_altitude_for_the_whole_way_down():
    """ "Descend 1,900 feet" from FL330, then "climb 3,000 feet now": "it should be either 3000, 4000, 5000, or 6000"."""
    engine = engine_at_kbfi()
    engine.state.flight.destination = "KBFI"
    assert engine._arrival_stop({"arrival_alt": 3000}) == 3000 and engine._arrival_stop({"arrival_alt": 3400}) == 4000
    engine._assign(altitude_ft=4000)
    assert engine._arrival_stop({"arrival_alt": 3000}) == 4000  # given already: it stays
    assert engine._arrival_stop({"arrival_alt": 11000}) is None  # the mountains: in steps


def test_the_descent_is_timed_from_the_level_flown():
    tod = RouteFix("TOD", 1.0, 0.0, alt_ft=39000, stage="CRZ")
    route = Route((RouteFix("AAA", 3.0, 0.0, alt_ft=39000, stage="CRZ"), tod, RouteFix("DDD", 0.0, 0.0, stage="DSC")))
    assert route.descent_distance_nm(0.0, 0.0, 39000, 0.0) == pytest.approx(60.0, abs=0.5)
    assert route.descent_distance_nm(0.0, 0.0, 33000, 0.0) == pytest.approx(42.0, abs=0.5)


def test_sydneys_approach_is_sydneys_and_the_flight_goes_to_sydney():
    stations = {f.controller: f.station for f in airport_facilities(YSSY, role="arrival")}
    assert stations["approach"] == "Sydney Approach"  # "Walton Approach", the sim's first in the list
    assert known_as(YSSY, speech.airport_name(YSSY.name, "YSSY")) == "Sydney"
    from localtc.airports.world import world_airport

    assert world_airport("YSSY").city == "Sydney"  # "enjoy Sydney (Mascot)"


# --- the words -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("said", "spoken"), [
    ("Nice one. 13 hours 32, feels like a long one.", "thirteen hours thirty-two,"),
    ("about 12.8 tonnes under", "twelve point eight tonnes"),
    ("within 150 miles", "one hundred fifty miles"),
    ("wind 360 degrees 5 knots", "three six zero degrees five knots"),
    ("Heading 105, 8 miles final", "one zero five"),
])
def test_the_copilots_everyday_numbers_are_counted(said, spoken):
    assert spoken in speakable(said_thousands(said))


@pytest.mark.parametrize(("heard", "iid", "atc", "route", "shown"), [
    ("Taxi to gate 61 via A2, A Gulf, into 6, cross 195, Emirates 412.", "ground.taxi_to_gate",
     "Emirates 412, taxi to Gate 61 via A2, A, G, INT6, cross runway 25.", ("A2", "A", "G", "INT6"),
     "Taxi to gate 61 via A2, A, G, INT6, cross runway 25, Emirates 412."),
    ("Good for takeoff runway 32, Emirates 412.", "tower.takeoff_sid", "", (), "Cleared for takeoff runway 32, Emirates 412."),
    ("Climb to 5L 380. Emirates 412.", "common.climb", "", (), "Climb to FL380. Emirates 412."),
    ("Holtra of runway 9R Emirates 412.", "ground.x", "Emirates 412, hold short runway 09R.", (),
     "Hold short runway 09R Emirates 412."),
    ("Cross runway 24R, Emirates 412.", "ground.cross_runway", "Emirates 412, cross runway 14R.", (),
     "Cross runway 24R, Emirates 412."),  # another runway's number is what was said
])
def test_a_right_readback_is_shown_as_it_was_meant(heard, iid, atc, route, shown):
    assert as_read_back(heard, iid, atc, route, "Emirates 412", "Emirates") == shown


def test_misheard_words_on_the_ground():
    from localtc.atc_core.readback.normalize import normalize
    from localtc.crew.cabin import DEBOARDING_HEARD
    from localtc.ground.model import by_name

    assert "gate" in [t.text for t in normalize("Request Taxi 2, Gay, 61, please")]
    assert DEBOARDING_HEARD.sub("deboarding", "Let's get a keyboarding please.") == "Let's get a deboarding please."
    assert by_name("UAE four twelve, pushback's ready") == "Emirates four twelve, pushback's ready"


def test_a_taxi_route_is_read_slower_than_a_handoff():
    from localtc.tts.voices import unhurried

    assert unhurried("Emirates four twelve, contact Dubai Tower one one niner decimal zero five") == 1.0
    assert unhurried("Emirates four twelve, taxi runway three zero right via juliett, juliett three, zulu, kilo, kilo one one, "
                     "mike one four bravo, mike, mike one five alpha") < 0.9


def test_the_a380s_knobs_are_turned():
    from localtc.crew.profiles import for_aircraft

    a380 = for_aircraft(PROFILES, "A380-800 RR Cabin", "A380-800")
    assert a380.name == "iniBuilds A380" and {"altitude", "heading", "speed", "apu_start"} <= set(a380.actions)
    assert for_aircraft(PROFILES, "FlyByWire A380X-842", "A380-800").name == "FlyByWire A380"


# --- the traffic ----------------------------------------------------------------------------------------------------------


def test_landing_on_the_parallel_it_isnt_sent_around_for_the_users_runway():
    """Over 30L's threshold at Dubai, 385 m beside the user lined up on 30R: "go around, traffic on the runway"."""
    from localtc.traffic.manager import Local

    beside = msgspec.structs.replace(RWY, lat=385 / 111320, primary=RunwayEnd(number=9, designator="L"),
                                     secondary=RunwayEnd(number=27, designator="R"))
    m = manager(AtcLink(user_runway=lambda: ("KTST", "09", "on")))
    m.on_airport(msgspec.structs.replace(APT, runways=(RWY, beside)))
    m.on_feed([flight()], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    plane = next(p for p in m.planes.values() if p.live)
    ends = m._geo("KTST")
    theirs = ends.runways[1].ends[0]
    lat, lon = ends.frame.to_latlon(theirs.threshold[0] + 100, theirs.threshold[1])
    plane.mode = "landing"
    plane.local = Local(lat, lon, 150.0, 90.0, 135.0, -700.0, False, started=NOW, runway=("KTST", theirs.ident), owned=True)
    m.on_own(own(lat=0.0, lon=0.0))
    assert theirs.ident != "09"
    m._atc(NOW + 1)
    assert plane.mode == "landing"
    plane.local.runway = ("KTST", "09")
    plane.local.lat, plane.local.lon = -0.0, -0.02  # ... for theirs, it is
    m._atc(NOW + 2)
    assert plane.mode == "go_around"


def test_flights_that_came_in_stand_at_the_gates_beside_the_live_ones():
    """A transponder's off at the gate, so the live feed never has anybody there: "barely any live flights at the gates"."""
    from localtc.traffic.replayed import ARRIVED_BACK_S, TOPUP_MOST, Departure

    m = manager(replay_departures="auto")
    m.on_feed([], "adsb.lol", NOW)
    m.tick(NOW)
    r = m.replays
    r.watch.on = False  # the feed has its departures taxiing out
    rows = [{"icao24": "aaa111", "callsign": "QFA12", "lastSeen": NOW - 1200}, {"icao24": "bbb222", "callsign": "N12AB", "lastSeen": NOW},
            {"icao24": "ccc333", "callsign": "VOZ803", "lastSeen": NOW - ARRIVED_BACK_S - 60},
            {"icao24": "ddd444", "callsign": "JST602", "lastSeen": NOW - 600}]
    assert r.add_arrivals(rows, "KTST", NOW, flying={"ddd444"}) == 1  # not a light one, one long gone, nor one flying again
    r.departures["aaa111"].type, r.departures["aaa111"].looked = "B738", True
    out = []
    for k in range(1, 12):
        out += m.tick(NOW + k)
    plane = m.planes["live:~aaa111"]
    assert plane.mode == "parked" and plane.callsign == "QFA12" and not plane.push_due
    assign(m, out, NOW + 12)
    for k in range(4000, 4010):
        m.tick(NOW + k)
    assert m.planes["live:~aaa111"].mode == "parked"  # it isn't going anywhere
    # ... and a few of the departures to come, never all of them
    for i in range(30):
        r.departures[f"f{i}"] = Departure(f"f{i}", f"QFA{i}", "KTST", NOW - 1800 - i, "B738", looked=True)
    assert len([d for d in r.to_load(NOW) if not d.arrived]) == TOPUP_MOST


def test_an_arrival_far_from_the_user_isnt_made_and_taken_away_over_and_over():
    """In the cruise with nobody about, the real flights are taken from 105 miles; the ones LocalTC flew in were taken away
    past 69: two into Sydney were made and removed every two seconds."""
    from localtc.traffic.manager import Local

    m = manager()
    m.on_feed([flight()], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    plane = next(p for p in m.planes.values() if p.live)
    plane.mode = "approach"
    plane.local = Local(100 / 60, 0.0, 8000.0, 180.0, 220.0, -800.0, False, started=NOW, runway=("KTST", "09"), owned=True)
    m._reach = 105.0
    m._local(NOW + 1)
    assert plane.key in m.planes
    m._reach = 60.0
    m._local(NOW + 2)
    assert plane.key not in m.planes
