"""What LocalTC parks, and where: "the parked GA aircraft injected is like all that black and red daher turboprop, even
in jetway spots sometimes", and "things will be spawning at a terminal as I'm taxiing to it and I get told my space is
no longer available". With this PC's own models (FSLTL's few GA ones, the sim's own AI aircraft) and Kennedy's stands."""

import json
from collections import Counter
from pathlib import Path

from localtc.airports import load_airport
from localtc.atc_core.airport import gates as stands
from localtc.atc_core.airport.geometry import AirportGeometry
from localtc.sim_api import OwnshipState, SpawnAiAircraft
from localtc.sim_api.geo import advance
from localtc.traffic.manager import GA_ALL, PRELOAD_NM, AtcLink, TrafficManager, TrafficSettings
from localtc.traffic.models import PASSIVE, ModelPicker, parse

FIXTURES = Path(__file__).parent / "fixtures"
KJFK = load_airport(FIXTURES / "airports_real" / "KJFK.json")
MODELS = [tuple(m) for m in json.loads((FIXTURES / "models_msfs2024_sample.json").read_text(encoding="utf-8"))]
AIRLINERS_ONLY = [m for m in MODELS if not m[0].startswith("FSLTL_GA")
                  and m[0] not in {t for titles in PASSIVE.values() for t in titles}]
GA_TITLES = {t for code, titles in PASSIVE.items() if code in GA_ALL or code in ("C172", "C182", "SR22", "DA40", "DA62")
             for t in titles} | {t for t, _ in MODELS if t.startswith("FSLTL_GA")}
NOW = 2_000_000_000.0


def own(lat=40.6413, lon=-73.7781, ground=True, gs=5.0, alt=13.0) -> OwnshipState:
    return OwnshipState(t=0.0, lat=lat, lon=lon, alt_msl_ft=alt, alt_indicated_ft=alt, alt_agl_ft=0.0 if ground else alt,
                        altimeter_inhg=29.92, altimeter_setting_inhg=29.92, hdg_true=0.0, hdg_mag=0.0, ias_kt=gs,
                        gs_kt=gs, vs_fpm=0.0, on_ground=ground, squawk="1200", xpdr_mode="alt", com1_mhz=118.0,
                        com2_mhz=121.5, zulu_s=15 * 3600.0)


def jfk(models=MODELS, atc: AtcLink | None = None) -> TrafficManager:
    m = TrafficManager(TrafficSettings(parked=True, parked_fill="fixed", gates="fixed", max_parked=300, max_gates=300,
                                       live_delay_s=0.0), atc, picker=ModelPicker(list(models)))
    m.on_airport(KJFK)
    return m


def planned(m: TrafficManager) -> dict[int, str]:
    return {p.spot[1]: p.title for p in m.planes.values() if p.spot is not None and p.key.startswith("parked:")}


def test_the_sims_own_ai_models_draw_the_business_jets_fsltl_hasnt_got():
    picker = ModelPicker(MODELS)
    assert picker.pick("C56X") is not None and "Citation XLS" in picker.pick("C56X")[0]
    assert picker.pick("E55P") is not None
    # A TBM in more than one livery, the sim's own among FSLTL's
    assert len({picker.pick("TBM9", seed=str(k)) for k in range(30)}) >= 3
    assert len(picker.light_ones()) >= 10


def test_kennedys_gates_typed_as_ga_ramps_get_airliners_and_the_ga_ramps_a_mix():
    m = jfk()
    m.on_own(own())
    m.tick(NOW)
    m._plan_parked("KJFK", NOW)
    got = planned(m)
    named = {p.index for p in KJFK.parking if p.name.upper().startswith("GATE") and p.kind.startswith("ramp_ga")}
    assert named and named <= m._gate_like("KJFK")
    for i, title in got.items():
        if i in m._gate_like("KJFK"):
            assert title not in GA_TITLES, (KJFK.parking[i].name, title)  # never a GA aircraft at a gate
    ga = Counter(title for i, title in got.items() if title in GA_TITLES)
    assert ga, "no GA at all"
    assert len(ga) >= 3 and max(ga.values()) <= max(3, round(sum(ga.values()) * 0.25) + 1), ga


def test_with_no_ga_models_the_ga_ramps_stay_empty_and_settings_says_so():
    m = jfk(AIRLINERS_ONLY)
    m.on_own(own())
    m.tick(NOW)
    m._plan_parked("KJFK", NOW)
    assert not any(t in GA_TITLES or (parse(t) is not None and parse(t).type in GA_ALL) for t in planned(m).values())
    assert m.status(NOW).light_models == 0
    assert jfk().status(NOW).light_models > 0


def test_a_real_business_jet_is_parked_on_a_ga_ramp_never_a_jetway():
    from localtc.traffic.ground import free_stand

    m = jfk()
    geo = AirportGeometry(KJFK)
    for seed in range(20):
        index = free_stand(geo, [], 16.0, [], seed=str(seed), ga=True, gate_like=m._gate_like("KJFK"))
        assert index is not None and KJFK.parking[index].kind.startswith("ramp_ga")
        assert index not in m._gate_like("KJFK")


def test_the_destinations_gates_are_planned_before_its_in_sight_and_never_the_users():
    dest = AtcLink(destination=lambda: "KJFK")
    m = jfk(atc=dest)
    out = advance(KJFK.lat, KJFK.lon, 270.0, 250.0, 0.0, (PRELOAD_NM - 10) / 250 * 3600)
    m.on_own(own(out[0], out[1], ground=False, gs=250.0, alt=6000.0))
    spawns = []
    for k in range(10):
        spawns += [c for c in m.tick(NOW + k * 3) if isinstance(c, SpawnAiAircraft)]
    assert not spawns and m.planned_spots("KJFK")  # 30 nm out, flying: worked out already, made once the user's down
    far = advance(KJFK.lat, KJFK.lon, 270.0, 250.0, 0.0, (PRELOAD_NM + 20) / 250 * 3600)
    m2 = jfk(atc=dest)
    m2.on_own(own(far[0], far[1], ground=False, gs=250.0, alt=12000.0))
    assert not [c for c in m2.tick(NOW) if isinstance(c, SpawnAiAircraft)]  # (60 nm out: not yet)
    # ATC gives the user a gate: never one LocalTC has planned
    geo = AirportGeometry(KJFK)
    taken = m.planned_spots("KJFK")
    gate = stands.assign(geo, airline=True, aircraft_type="A320", traffic=(), seed="DAL1", exclude=taken)
    assert gate is not None and gate.index not in taken


def test_a_planned_one_on_the_gate_atc_has_since_given_is_never_made():
    reserved: list = []
    m = jfk(atc=AtcLink(destination=lambda: "KJFK", reserved=lambda: reserved))
    out = advance(KJFK.lat, KJFK.lon, 270.0, 250.0, 0.0, 20 / 250 * 3600)
    m.on_own(own(out[0], out[1], ground=False, gs=250.0, alt=6000.0))
    m.tick(NOW)
    waiting = next(p for p in m.planes.values() if p.key.startswith("parked:") and p.request_id == 0)
    reserved.append(m._spot_latlon(waiting.spot))  # ATC gives the user that one before it's made
    made = []
    for k in range(1, 400):
        made += [c for c in m.tick(NOW + k * 3) if isinstance(c, SpawnAiAircraft)]
    spot = KJFK.parking[waiting.spot[1]]
    assert all((c.lat, c.lon) != (spot.lat, spot.lon) for c in made)
    assert waiting.key not in m.planes


def test_static_aircraft_only_once_the_pilots_down():
    """ "Static aircraft shouldn't be loaded in by now, only after we land": flying in, none is made; down, they are."""
    m = jfk(atc=AtcLink(destination=lambda: "KJFK"))
    out = advance(KJFK.lat, KJFK.lon, 270.0, 250.0, 0.0, (PRELOAD_NM - 10) / 250 * 3600)
    m.on_own(own(out[0], out[1], ground=False, gs=250.0, alt=6000.0))
    assert not [c for k in range(100) for c in m.tick(NOW + k * 3) if isinstance(c, SpawnAiAircraft)]
    m.on_own(own(KJFK.lat + 0.02, KJFK.lon + 0.02, ground=True, gs=0.0))
    assert [c for k in range(100, 200) for c in m.tick(NOW + k * 3) if isinstance(c, SpawnAiAircraft)]


def test_a_quiet_cruise_looks_further_for_the_real_flights():
    """ "If there are few people when cruising the traffic should expand the radius ... around 5 or less"."""
    from localtc.traffic.feed import Flight

    def flights(n, nm, start=0):
        return [Flight(hex=f"{start + i:x}", callsign=f"UAE{start + i}", registration="", type="A388", category="A5",
                       lat=40.0 + nm / 60, lon=-40.0, alt_ft=36000.0, on_ground=False, gs_kt=480.0, track=90.0, vs_fpm=0.0,
                       squawk="", t=NOW) for i in range(n)]

    m = jfk()
    m.on_own(own(40.0, -40.0, ground=False, gs=480.0, alt=36000.0))
    m.on_feed(flights(3, 40), "test", NOW)
    assert m.reach_nm() == 80.0 and m.reach_nm() == 105.0 and m.reach_nm() == 105.0  # further, a step at a time
    m.on_feed(flights(12, 40) + flights(4, 90, 50), "test", NOW)
    assert m.reach_nm() == 80.0 and m.reach_nm() == m.s.radius_nm  # filled up: back
    m.on_feed(flights(3, 40), "test", NOW)
    m.reach_nm()
    m.on_own(own(40.0, -40.0, ground=False, gs=250.0, alt=9000.0))
    assert m.reach_nm() == m.s.radius_nm  # on the way down: as before
