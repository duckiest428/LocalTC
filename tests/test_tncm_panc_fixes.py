"""A flight from St Maarten to Fort Lauderdale (an A321) and one from Beijing to Anchorage (a 747-8F): ATC's directs,
the dateline, a 747's flaps, a gate asked for as "Gulf 8", the cabin, the voices, the copilot's words on the ground."""

import json
import time

from test_atc_operations import CENTER, _own, engine_at_kbfi
from test_tts_providers import Fake, FakeSynth, persona_for

from localtc.atc_core.airport.gates import requested
from localtc.atc_core.readback import Interpretation
from localtc.atc_core.readback.normalize import normalize
from localtc.atc_core.route import RouteFix
from localtc.atc_core.routing import _leg_nm, _nm
from localtc.sim_api import OpsSnapshot
from localtc.sim_api.geo import dlon
from localtc.tts.providers import PiperVoices, VoiceChain

# --- the 180th meridian ------------------------------------------------------------------------------------------------


def test_across_the_dateline_a_leg_is_the_short_way_round():
    """Anchorage Center: "97 miles off your route" over the Bering Sea, on course, its leg from 178E to 175W."""
    assert dlon(179.0, -179.0) == 2.0 and dlon(-179.0, 179.0) == -2.0
    assert _nm(56.9, 179.5, 56.9, -179.5) < 35  # a degree of longitude up there, not 359
    # On the leg from 178E to 175W, a mile or so off it: not a hundred miles.
    assert _leg_nm(56.95, -179.1, 56.9, 178.0, 57.2, -175.0) < 5


# --- directs -------------------------------------------------------------------------------------------------------


def _cruising_toward(kind: str):
    engine = engine_at_kbfi()
    engine.state.flight.destination = "KBFI"
    engine.route = type(engine.route)((RouteFix("ALPHA", 46.0, -121.5), RouteFix("BRAVO", 47.0, -121.5),
                                       RouteFix("CHRLY", 48.5, -121.5)))
    square = [[46.4, -121.7], [46.4, -121.3], [46.6, -121.3], [46.6, -121.7]]
    engine.handle(OpsSnapshot(t=0.0, kind="hazards", data=json.dumps(
        [{"id": "H1", "kind": kind, "name": "RJJJ", "polygon": square, "floor_ft": 0, "ceiling_ft": 35000,
          "hazard": "TS"}])))
    engine.state.phase = "CRUISE"
    own = _own(engine, 50.0, lat=45.8, lon=-121.5, hdg_true=0.0, on_ground=False, alt=37000.0)
    engine.state.aircraft = own
    return engine, own


def _asks_direct(engine, own, fix: str) -> str:
    engine._scheduled.clear()
    engine._direct(Interpretation(kind="request", intent="request_direct", values={"fix": fix},
                                  text=f"request direct {fix}"), CENTER, own.t, own)
    return engine._scheduled[-1].instruction_id if engine._scheduled else ""


def test_a_direct_through_the_storms_is_given_with_the_deviations():
    """Every direct a 747 asked for past the Sea of Japan's storms was "unable", typed or said; the centre gave one of
    them itself ten minutes later."""
    engine, own = _cruising_toward("sigmet")
    assert _asks_direct(engine, own, "BRAVO") == "common.direct_deviations"
    assert any(a.kind == "deviation" and a.state == "active" and a.fix == "BRAVO" for a in engine.amendments)


def test_a_direct_through_restricted_airspace_says_why_it_is_unable():
    engine, own = _cruising_toward("restricted")
    assert _asks_direct(engine, own, "BRAVO") == "common.unable_direct_airspace"


def test_a_fix_sounded_out_is_one_still_ahead_not_one_flown_past():
    """ "Request direct Mao Mu" was taken for MAKNO, 700 miles back, not MAKMU ahead."""
    engine, own = _cruising_toward("sigmet")
    points = [("MAKNO", 40.0, -121.5), ("BOGAN", 44.0, -121.5), ("MAKMU", 47.0, -121.5)]
    engine._route_points = lambda: points
    engine._route_reached = 1  # MAKNO and BOGAN behind
    assert engine._fix_asked("MAO MU", {"MAKNO", "BOGAN", "MAKMU"}, own) == "MAKMU"
    assert engine._fix_asked("MAKNO", {"MAKNO", "BOGAN", "MAKMU"}, own) == "MAKNO"  # said exactly: that one


def test_the_answer_to_say_intentions_gets_a_roger():
    """ "Anchorage Center, I show myself on course" was "say again"."""
    engine, own = _cruising_toward("sigmet")
    from localtc.atc_core.session import IssuedInstruction

    engine.state.issued["center.off_course"] = IssuedInstruction("center.off_course", {}, CENTER, own.t)
    engine._scheduled.clear()
    said = Interpretation(kind="request", intent="checkin", text="Anchorage Center I show myself on course")
    assert engine._course_answer(said, CENTER, own.t + 20)
    assert engine._scheduled[-1].instruction_id == "common.roger"


# --- the copilot --------------------------------------------------------------------------------------------------


def test_the_747_8_has_boeings_flaps():
    """ "Flaps shows 4" for flaps 20 in the 747-8F, and "Unable, there's no flaps 30 on this aircraft"."""
    from localtc.crew.profiles import for_aircraft, load_all

    p = for_aircraft(load_all(), "747-8F", "ATCCOM.AC_MODEL_B748.0.text")
    assert p.name == "Boeing 747-8"
    assert p.detent_name(4, 6) == "20" and p.detent_index("30", 6) == 6 and p.detent_index("25", 6) == 5
    assert for_aircraft(load_all(), "737 MAX 8", "B38M").detent_name(3, 8) == "5"


def test_gulf_eight_is_gate_g8():
    """ "Request taxi to Gulf 8": G8, not a gate ATC picked itself (G6)."""
    assert requested(normalize("JetBlue 2760. Request taxi to Gulf 8. We have information P.")) == "G8"
    assert requested(normalize("taxi to gate Echo 9")) == "E9"


# --- the cabin ----------------------------------------------------------------------------------------------------


def test_deboarding_typed_with_pls_is_deboarding():
    from localtc.crew.cabin import PLEASE_TYPED, START_BOARDING

    assert START_BOARDING.search(PLEASE_TYPED.sub("please", "deboarding pls"))


def test_the_model_never_has_everyone_off_before_they_are():
    """ "We're proceeding with deboarding. All passengers are safely off the aircraft." the moment the engines were off."""
    from localtc.crew.cabin import EVERYONE_OFF, EVERYONE_ON

    assert EVERYONE_OFF.search("We're proceeding with deboarding. All passengers are safely off the aircraft.")
    assert EVERYONE_ON.search("Boarding is complete, Captain.")


# --- the voices ---------------------------------------------------------------------------------------------------


def test_one_slow_line_doesnt_hand_the_voice_to_another():
    """Kokoro ran out of time once beside a busy sim, and Fort Lauderdale Tower spoke in another voice for half a minute:
    "don't have voices switch, it's creepy"."""
    slow, piper = Fake("kokoro", delay=0.3), FakeSynth()
    chain = VoiceChain([slow, PiperVoices(piper)], timeout_s=0.1)
    assert chain.speak("one", persona_for("A Tower")).provider == "piper"  # that line: the other voice
    time.sleep(0.4)  # the slow line finished on its own
    slow.delay = 0.0
    assert chain.speak("two", persona_for("A Tower")).provider == "kokoro"  # not rested for it
