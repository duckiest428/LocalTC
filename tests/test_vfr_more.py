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
    engine._assign(altitude_ft=5000, heading=90, speed_kt=180)
    engine._cancel_ifr(SimpleNamespace(intent="cancel_ifr", values={}, text="cancel IFR"), APPROACH, 10.0, up)
    assert engine.state.flight.rules == "VFR" and engine.vfr.following
    a = engine.state.assignments
    assert a.altitude_ft is a.heading is a.speed_kt is None  # the IFR clearance's: over with it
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
    engine._assign(altitude_ft=3500, heading=90)
    engine._vfr_request(SimpleNamespace(intent="cancel_following", values={}, text="cancel flight following"), APPROACH, 10.0, up)
    assert engine.state.assignments.altitude_ft is engine.state.assignments.heading is None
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


# --- the airspace ---------------------------------------------------------------------------------------------------


def test_class_c_is_a_core_and_a_shelf():
    from localtc.atc_core.airport import classes

    engine, own = parked_engine(destination="KPAE", rules="VFR", callsign="N172LT")
    geo = engine.geometry("KPAE")
    c = classes.zone_for("KFLL", towered=True, approach=True, icao_region=False)
    lat, lon, elev = geo.airport.lat, geo.airport.lon, geo.airport.elev_ft
    seven_out = lat + 7 / 60.0
    assert classes.inside_zone(c, geo, lat, lon, elev + 500)  # the core, from the surface
    assert not classes.inside_zone(c, geo, seven_out, lon, elev + 800)  # under the shelf
    assert classes.inside_zone(c, geo, seven_out, lon, elev + 2500)  # in the shelf
    assert not classes.inside_zone(c, geo, lat, lon, elev + 4500)  # over the top


def _at(own, lat, lon, alt, hdg):
    return msgspec.structs.replace(own, lat=lat, lon=lon, alt_msl_ft=alt, alt_indicated_ft=alt, hdg_true=hdg, hdg_mag=hdg,
                                   on_ground=False, gs_kt=100.0)


def test_a_class_d_ahead_says_who_to_call_and_going_in_without_it_is_said():
    engine, own = parked_engine(destination="KBFI", origin="KBFI", rules="VFR", callsign="N172LT")
    engine.state.comms.tuned = None
    geo = engine.geometry("KPAE")
    lat, lon = geo.airport.lat, geo.airport.lon
    assert engine._vfr_airspace_watch(_at(own, lat + 20 / 60.0, lon, 1500.0, 180.0)) == []  # (the first look, far out)
    north = _at(own, lat + 5.5 / 60.0, lon, 1500.0, 180.0)  # 5.5 nm north, heading for it
    engine.state.aircraft = north
    kinds = [(a.kind, a.detail) for a in engine._vfr_airspace_watch(north)]
    assert kinds and kinds[0][0] == "vfr_zone_ahead" and "Paine Tower" in kinds[0][1], kinds
    inside = _at(own, lat + 2 / 60.0, lon, 1500.0, 180.0)
    assert [a.kind for a in engine._vfr_airspace_watch(inside)] == ["vfr_zone_entry"]
    assert engine._vfr_airspace_watch(inside) == []  # said once


def test_talking_to_the_tower_first_is_the_contact_it_needs():
    engine, own = parked_engine(destination="KBFI", origin="KBFI", rules="VFR", callsign="N172LT")
    engine.vfr.talked.add("KPAE")
    geo = engine.geometry("KPAE")
    inside = _at(own, geo.airport.lat + 2 / 60.0, geo.airport.lon, 1500.0, 180.0)
    assert not [a for a in engine._vfr_airspace_watch(inside) if a.kind.startswith("vfr_zone")]


def test_vfr_up_into_class_a_is_said():
    engine, own = parked_engine(destination="KBFI", rules="VFR", callsign="N172LT")
    high = _at(own, 40.0, -100.0, 18200.0, 90.0)
    assert [a.kind for a in engine._vfr_airspace_watch(high)] == ["vfr_class_a"]


def test_the_copilot_says_the_vfr_altitude_for_the_way_were_going():
    from localtc.crew.pm import PilotMonitoring

    engine, own = parked_engine(destination="KBFI", rules="VFR", callsign="N172LT")
    pm = PilotMonitoring(engine)
    east = _at(own, 40.0, -100.0, 4500.0, 90.0)
    east = msgspec.structs.replace(east, alt_agl_ft=3800.0, vs_fpm=0.0)
    pm.monitor._vfr_watch(east, 100.0)
    pm.monitor._vfr_watch(east, 170.0)
    said = [q.text for q in pm.monitor.queue]
    assert any("3,500 or 5,500" in w for w in said), said
    pm.monitor.queue.clear()
    right = msgspec.structs.replace(east, alt_indicated_ft=5500.0, alt_msl_ft=5500.0)
    pm.monitor._vfr_level_t = None
    pm.monitor._vfr_watch(right, 200.0)
    pm.monitor._vfr_watch(right, 270.0)
    assert not [q for q in pm.monitor.queue if q.key.startswith("vfr:level")]


def test_the_other_flights_are_always_on_without_localtcs_own_traffic():
    """Another injector's traffic (FSLTL's, AIG's) or the sim's own: ATC works it on the frequency (the app's settings
    can't turn it off at all: tests/test_settings_simplified.py; only the developers' file can, with LocalTC's traffic)."""
    from localtc.app import engine_config
    from localtc.config import AtcConfig, FlightConfig

    off = AtcConfig(chatter=False)
    assert engine_config(FlightConfig(), off, own_traffic=False).chatter is True
    assert engine_config(FlightConfig(), off, own_traffic=True).chatter is False


def test_atc_says_no_minimum_altitude_lines():
    """Taken out at the pilot's word: no "caution, mountainous terrain", "low altitude alert" or "unable, terrain, the
    minimum altitude in your area is ..." in any language (the map still shows the minimums)."""
    from pathlib import Path

    import localtc.atc_core.phraseology as phraseology

    root = Path(phraseology.__file__).parent / "templates"
    for f in root.rglob("*.toml"):
        text = f.read_text(encoding="utf-8")
        for gone in ("common.terrain_caution", "common.low_altitude", "common.unable_terrain"):
            assert f'"{gone}"' not in text, (f.name, gone)
