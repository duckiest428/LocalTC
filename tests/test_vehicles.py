"""The ground vehicles (traffic/vehicles.py): the sim's own, at the airport the user is on the ground at, as many as it's
big, driving between stands on the taxiways; at a runway they stop, ask the tower, and cross only when it's free."""

from pathlib import Path

import msgspec

from localtc.airports import load_airport
from localtc.sim_api import AiObjectAssigned, AiTrack, OwnshipState, RemoveAiAircraft, SpawnVehicle
from localtc.traffic.manager import AtcLink, TrafficManager, TrafficSettings
from localtc.traffic.models import ModelPicker
from localtc.traffic.vehicles import MAX_VEHICLES, MIN_VEHICLES, KINDS

RJTT = load_airport(Path(__file__).parent / "fixtures" / "airports_real" / "RJTT.json")
NOW = 2_000_000_000.0


def own_at(lat=35.5494, lon=139.7798, ground=True) -> OwnshipState:
    return OwnshipState(t=0.0, lat=lat, lon=lon, alt_msl_ft=20.0, alt_indicated_ft=20.0, alt_agl_ft=0.0,
                        altimeter_inhg=29.92, altimeter_setting_inhg=29.92, hdg_true=0.0, hdg_mag=0.0, ias_kt=0.0,
                        gs_kt=0.0, vs_fpm=0.0, on_ground=ground, squawk="1200", xpdr_mode="alt", com1_mhz=118.0,
                        com2_mhz=121.5, zulu_s=10 * 3600.0)


def manager(calls: list, runway=None, on: bool = True) -> TrafficManager:
    atc = AtcLink(call=lambda **kw: calls.append(kw) or ["said"], user_runway=lambda: runway)
    m = TrafficManager(TrafficSettings(parked=False, live_delay_s=0.0, ground_vehicles=on), atc,
                       picker=ModelPicker([("FSLTL_A320_ZZZZ", "")]))
    m.on_airport(RJTT)
    m.on_own(own_at())
    return m


def run(m: TrafficManager, seconds: int) -> list:
    out: list = []
    for i in range(seconds):
        tick = m.tick(NOW + i)
        out += tick
        for c in tick:
            if isinstance(c, SpawnVehicle):
                out += m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=10_000 + c.request_id),
                                     NOW + i)
    return out


def test_off_unless_turned_on():
    assert not [c for c in run(manager([], on=False), 60) if isinstance(c, SpawnVehicle)]


def test_a_big_airport_gets_its_fleet_one_at_a_time_and_they_drive():
    m = manager([])
    out = run(m, 900)
    made = [c for c in out if isinstance(c, SpawnVehicle)]
    assert MIN_VEHICLES <= len(made) <= MAX_VEHICLES and len(made) == len(m.vehicles.vehicles)
    titles = {t for _, _, ts, _ in KINDS for t in ts}
    assert all(c.title in titles for c in made)
    moved = {c.object_id for c in out if isinstance(c, AiTrack) and c.gs_kt > 1}
    assert len(moved) >= 2  # off to other stands
    assert max(c.gs_kt for c in out if isinstance(c, AiTrack)) <= 16  # at a vehicle's pace


def test_at_a_runway_it_asks_the_tower_and_is_heard_crossing_and_off():
    calls: list = []
    run(manager(calls), 1800)
    kinds = [c["kind"] for c in calls]
    assert "vehicle_cross" in kinds and "vehicle_vacated" in kinds
    cross = next(c for c in calls if c["kind"] == "vehicle_cross")
    assert cross["callsign"].startswith("VEH:") and cross["icao"] == "RJTT" and cross["runway"]


def test_never_across_the_users_runway_while_its_in_use():
    calls: list = []
    m = manager(calls, runway=("RJTT", "34L", "landing"))
    geo = m._geo("RJTT")
    user = next(r for r in geo.runways if "34L" in r.runway.idents)
    out = run(m, 1800)
    held = [c for c in calls if c["kind"] == "vehicle_hold"]
    assert held and all(c["destination"] == "traffic landing" and c["runway"] in user.runway.idents for c in held)
    assert len(held) <= len(m.vehicles.vehicles) * 3  # once at each crossing, not over and over
    crossed = [c for c in calls if c["kind"] == "vehicle_cross" and c["runway"] in user.runway.idents]
    assert not crossed
    on_it = [c for c in out if isinstance(c, AiTrack) and c.object_id >= 10_000 and user.contains(geo.xy(c.lat, c.lon))]
    assert not on_it  # never on the runway the user is landing on


def test_they_go_when_the_user_leaves():
    m = manager([])
    run(m, 120)
    ids = {v.object_id for v in m.vehicles.vehicles.values() if v.object_id is not None}
    m.on_own(msgspec.structs.replace(own_at(), on_ground=False, alt_agl_ft=3000.0))
    out = m.tick(NOW + 200)
    assert ids and {c.object_id for c in out if isinstance(c, RemoveAiAircraft)} >= ids and not m.vehicles.vehicles


def test_the_tower_hears_ops_two_ask_and_answers():
    from localtc.airports import load_airport_dir
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from localtc.replay import Recording
    from localtc.sim_api import AirportData, RadioChatter

    fixtures = Path(__file__).parent / "fixtures"
    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7, unscripted=False))
    for airport in load_airport_dir(fixtures / "airports"):
        engine.handle(AirportData(t=0.0, airport=airport))
    own_ = next(e for e in Recording(fixtures / "ifr_kpae_kbfi").events() if isinstance(e, OwnshipState))
    tower = engine.facility("tower")
    engine.handle(msgspec.structs.replace(own_, com1_mhz=tower.mhz))
    lines = engine.traffic_call("VEH:Ops:2", "vehicle_cross", tower.airport, "16R", own_.t + 1)
    said = [c for c in lines + engine._later if isinstance(c, RadioChatter)]
    assert said[0].speaker == "pilot" and "Ops 2" in said[0].text and "request to cross runway 16R" in said[0].text
    assert said[1].speaker == "atc" and said[1].text.startswith("Ops 2, ") and "cross runway 16R" in said[1].text
