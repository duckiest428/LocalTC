"""VFR beyond the basics, from the FAA's JO 7110.65 and the UK's CAP 413: cancelling IFR, cancelling flight following,
closing the flight plan, Special VFR, a pop-up IFR clearance, the low approach and the stop and go, and spacing in the
pattern behind traffic on the final."""

from types import SimpleNamespace

import msgspec
import pytest
from test_engine import parked_engine

from localtc.atc_core.facilities import Facility
from localtc.atc_core.readback.intents import match_intents
from localtc.atc_core.readback.normalize import normalize
from localtc.sim_api import TrafficTarget


def intents(text: str) -> list[tuple[str, dict]]:
    return [(m.intent, m.values) for m in match_intents(normalize(text))]


@pytest.mark.parametrize("text,intent", [
    ("Seattle Approach, N172LT, cancel IFR", "cancel_ifr"),
    ("cancelling my IFR flight, proceeding VFR", "cancel_ifr"),
    ("we'd like to cancel I-F-R", "cancel_ifr"),
    ("N172LT, close my flight plan please", "close_flight_plan"),
    ("cancel our VFR flight plan", "close_flight_plan"),
    ("cancel flight following", "cancel_following"),
    ("terminate radar services, request frequency change", "cancel_following"),
    ("cancel VFR", "cancel_following"),
    ("request special VFR into the zone", "request_special_vfr"),
    ("request low approach", "request_option"),
    ("request stop and go", "request_option"),
    ("request flight following to Boeing Field", "request_flight_following"),
    ("cancel the diversion", "cancel_diversion"),
])
def test_the_calls_are_heard(text, intent):
    assert intents(text)[0][0] == intent


def test_low_approach_and_stop_and_go_are_their_own():
    assert intents("request low approach")[0][1]["option"] == "low_approach"
    assert intents("request stop and go")[0][1]["option"] == "stop_and_go"


def _airborne(engine, own, alt=3500.0):
    up = msgspec.structs.replace(own, on_ground=False, alt_indicated_ft=alt, alt_msl_ft=alt, alt_agl_ft=alt - 600, gs_kt=110.0,
                                 zulu_s=14 * 3600 + 32 * 60)
    engine.state.aircraft = up
    engine.state.phase = "CRUISE"
    return up


APPROACH = Facility("approach", "Seattle Approach", 120.1, None)
TOWER = Facility("tower", "Paine Tower", 120.2, "KPAE")


def _said(engine):
    return [(s.instruction_id, s.slots) for s in engine._scheduled]


def test_cancel_ifr_in_the_air_goes_on_vfr_with_the_advisories():
    engine, own = parked_engine(destination="KBFI", callsign="N172LT")
    up = _airborne(engine, own)
    engine._cancel_ifr(SimpleNamespace(intent="cancel_ifr", values={}, text="cancel IFR"), APPROACH, 10.0, up)
    assert engine.state.flight.rules == "VFR" and engine.vfr.following
    assert _said(engine)[-1][0] == "common.ifr_cancelled"
    library = engine.libraries["icao"]
    text = library.render("common.ifr_cancelled", {**_said(engine)[-1][1], "callsign": engine._callsign()}).text
    assert text.endswith("IFR flight cancelled at 1432.")  # (CAP 413 3.37)
    assert engine.libraries["faa"].render("common.ifr_cancelled", {"callsign": engine._callsign()}).text.endswith(
        "IFR cancellation received.")


def test_cancelling_flight_following_ends_the_radar_service():
    engine, own = parked_engine(destination="KBFI", rules="VFR", callsign="N172LT")
    up = _airborne(engine, own)
    engine.vfr.following = engine.vfr.identified = True
    engine._vfr_request(SimpleNamespace(intent="cancel_following", values={}, text="cancel flight following"), APPROACH, 10.0, up)
    assert _said(engine)[-1][0] == "vfr.service_ended" and not engine.vfr.following
    # With none: "cancel VFR" is the flight plan
    engine._scheduled.clear()
    engine._vfr_request(SimpleNamespace(intent="cancel_following", values={}, text="cancel VFR"), APPROACH, 20.0, up)
    assert _said(engine)[-1][0] == "common.flight_plan_closed"


def test_special_vfr_out_of_the_zone_from_the_ground():
    engine, own = parked_engine(destination="KBFI", callsign="N172LT")
    engine._special_vfr(5.0, Facility("ground", "Paine Ground", 121.8, "KPAE"), own, leaving=False)
    iid, slots = _said(engine)[-1]
    assert iid == "vfr.special_vfr_leave" and slots["altitude"] >= 2000 and engine.state.flight.rules == "VFR"
    assert "special VFR conditions at or below" in engine.libraries["faa"].render(iid, {**slots, "callsign": engine._callsign()}).text


def test_asking_for_ifr_in_the_air_gets_a_pop_up_clearance():
    engine, own = parked_engine(destination="KBFI", rules="VFR", callsign="N172LT")
    up = _airborne(engine, own, alt=4500.0)
    engine._vfr_request(SimpleNamespace(intent="request_ifr_clearance", values={}, text="request IFR to Boeing Field"),
                        APPROACH, 10.0, up)
    item = engine._scheduled[-1]
    assert item.instruction_id == "vfr.popup_ifr" and item.slots["altitude"] == 5000 and item.clearance == "ifr"
    item.on_issue()
    assert engine.state.flight.rules == "IFR"


def test_the_low_approach_and_the_stop_and_go_are_cleared_as_asked():
    engine, own = parked_engine(destination="KPAE", rules="VFR", callsign="N172LT")
    engine.vfr.option = "low_approach"
    assert engine._vfr_landing() == "vfr.low_approach" and engine._vfr_in_pattern
    engine.vfr.option = "stop_and_go"
    assert engine._vfr_landing() == "vfr.stop_and_go"


def test_on_the_downwind_with_traffic_on_final_the_downwind_is_extended_then_base_called():
    engine, own = parked_engine(destination="KPAE", rules="VFR", callsign="N172LT")
    geo = engine.geometry("KPAE")
    end = geo.ends[0]
    engine._assign(arrival_runway=end.ident)
    # Traffic 3 miles out on the final
    import math

    c = math.radians(end.heading_true)
    x, y = end.threshold[0] - math.sin(c) * 3 * 1852, end.threshold[1] - math.cos(c) * 3 * 1852
    lat, lon = geo.frame.to_latlon(x, y)
    engine._traffic = {7: TrafficTarget(object_id=7, atc_id="N44G", atc_model="C172", lat=lat, lon=lon, alt_ft=1500.0,
                                        hdg_true=end.heading_true, gs_kt=90.0, on_ground=False)}
    downwind = msgspec.structs.replace(_airborne(engine, own, alt=1600.0), hdg_true=(end.heading_true + 180) % 360)
    assert engine._vfr_spacing(10.0, TOWER, downwind)
    assert _said(engine)[-1][0] == "vfr.extend_downwind" and engine.vfr.extended == 7
    # It lands: base called
    engine._scheduled.clear()
    engine._traffic = {7: msgspec.structs.replace(engine._traffic[7], on_ground=True, gs_kt=30.0)}
    engine.state.comms.tuned = TOWER
    assert engine._vfr_call_base(20.0, downwind)
    assert _said(engine)[-1][0] == "vfr.turn_base" and engine.vfr.extended is None
    # On the base instead: a three-sixty; on the final: number two
    engine._traffic = {7: msgspec.structs.replace(engine._traffic[7], on_ground=False, gs_kt=90.0)}
    base = msgspec.structs.replace(downwind, hdg_true=(end.heading_true + 90) % 360)
    engine._vfr_spacing(30.0, TOWER, base)
    assert _said(engine)[-1][0] == "vfr.orbit"


def test_every_new_call_is_in_every_language():
    from localtc.atc_core.phraseology import TemplateLibrary

    ids = ("vfr.special_vfr_enter", "vfr.special_vfr_leave", "vfr.low_approach", "vfr.stop_and_go", "vfr.follow",
           "vfr.extend_downwind", "vfr.orbit", "vfr.turn_base", "vfr.popup_ifr", "vfr.service_ended",
           "common.ifr_cancelled", "common.ifr_cancelled_terminated", "common.flight_plan_closed")
    for lang in ("", "de", "es", "fr", "it", "nl", "pl", "pt", "ru", "sv", "zh"):
        library = TemplateLibrary.load(language=lang) if lang else TemplateLibrary.load()
        for iid in ids:
            assert library.get(iid).text, (lang, iid)
