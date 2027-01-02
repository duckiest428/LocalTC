"""On course from Walla Walla to YKM, the route's first fix, 72 miles ahead: "you appear to be off course, 72 miles from your
route". And the copilot's answer to it, "we're following the route in our flight management", was "say again"."""

import msgspec
import pytest

from localtc.atc_core.route import RouteFix
from localtc.atc_core.session import IssuedInstruction
from localtc.sim_api import Transcript
from test_kalw_ktiw_fixes import KTCM, Flight
from test_tncm_panc_fixes import CENTER

# Walla Walla Regional's place (the fixture has no airport there: KTCM's, moved)
KALW = msgspec.structs.replace(KTCM, icao="KALW", lat=46.0949, lon=-118.288)
ROUTE = (RouteFix("TOC", 46.295573, -119.17545, via="DCT"), RouteFix("YKM", 46.570244, -120.444636, via="DCT"),
         RouteFix("WHYTE", 46.578453, -121.643669, via="WHYTE7"), RouteFix("ALDER", 46.821561, -122.414219, via="WHYTE7"))


def _cruise(lat: float, lon: float, hdg_true: float = 286.0, route=ROUTE):
    from localtc.sim_api import AirportData

    flight = Flight(90, 60)
    engine = flight.engine
    engine.handle(AirportData(t=1.0, airport=KALW))
    engine.diversion.target = engine.diversion.original = None
    engine.state.flight.origin, engine.state.flight.destination = "KALW", "KTCM"
    engine.route = type(engine.route)(route)
    engine._route_reached = 0
    engine.state.phase, engine.state.pending = "CRUISE", None
    engine._assign(heading=None)
    engine._checked_in.add(CENTER.station)
    engine._scheduled.clear()
    own = msgspec.structs.replace(flight.own, t=100.0, lat=lat, lon=lon, hdg_true=hdg_true, com1_mhz=CENTER.mhz)
    engine.state.aircraft = own
    return engine, own


def test_on_the_way_to_the_first_fix_is_on_course():
    engine, own = _cruise(46.173669, -118.815522)
    assert engine._off_route_nm(own) < 4
    assert not engine._off_course(own, CENTER)


def test_well_off_the_way_to_the_first_fix_is_still_asked_about():
    engine, own = _cruise(46.9, -118.8)  # 40 miles north of it
    assert engine._off_course(own, CENTER)
    assert 35 < engine._scheduled[-1].slots["distance"] < 45  # (the miles off it, not those to the fix)


def test_a_direct_that_cuts_a_corner_is_on_course():
    """Given direct to a fix past a long way round: the line it was given is the route now."""
    route = (RouteFix("AAA", 46.1, -119.0, via="DCT"), RouteFix("BBB", 48.0, -119.5, via="DCT"),
             RouteFix("CCC", 46.6, -122.0, via="DCT"))
    engine, start = _cruise(46.1, -119.0, route=route)
    engine._schedule(start.t, "common.direct", {"fix": "CCC"}, CENTER, delay=False)
    engine._flush(start.t + 5)
    assert "common.direct" in engine.state.issued
    engine.state.pending = None
    own = msgspec.structs.replace(start, t=900.0, lat=46.35, lon=-120.5)
    assert engine._off_route_nm(own) < 4
    assert not engine._off_course(own, CENTER)
    engine._direct_from = None  # (without it: far from both legs)
    assert engine._off_course(own, CENTER)


@pytest.mark.parametrize("said", ("We're following the route in our flight management, N149B", "We're on course, N149B"))
def test_the_answer_to_off_course_is_taken(said):
    engine, own = _cruise(46.9, -118.8)
    engine.state.issued["center.off_course"] = IssuedInstruction("center.off_course", {}, CENTER, own.t)
    engine._off_course_t = own.t
    engine.state.comms.tuned = CENTER
    engine._sector, engine._sector_since = CENTER, own.t
    engine.handle(own)
    engine._scheduled.clear()
    out = engine.handle(Transcript(t=own.t + 10, text=said, radio=1, confidence=None, source="copilot"))
    said_back = [getattr(o, "instruction_id", "") for o in out] + [s.instruction_id for s in engine._scheduled]
    assert "common.roger" in said_back and "common.say_again" not in said_back
    assert not engine._off_course(msgspec.structs.replace(own, t=own.t + 700), CENTER)  # (nor asked again)
