"""Who gives way on the ground between the pilot and LocalTC's own aircraft (atc_core/ground_priority.py): one decision,
ATC's, that the traffic obeys and ground says to the pilot. A tester: "injected, I am told caution and the aircraft
just blocks my path and doesn't move along ... going around I get scolded by the copilot for being off taxi route ...
I have the line of planes taxiing through me as I wait for takeoff clearance"."""

import math
import sys
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import msgspec

sys.path.insert(0, str(Path(__file__).parent))

from test_traffic_ground import NOW, RJTT, manager, own_at, real  # noqa: E402
from test_traffic_sequencing import crossing_ahead, ground_engine, said, taxiing  # noqa: E402

from localtc.atc_core.ground_priority import PILOT_WAIT_MAX_S, Arbiter, Mover, Pilot, assess  # noqa: E402
from localtc.sim_api import AiObjectAssigned, SpawnAiAircraft, TrafficSnapshot  # noqa: E402
from localtc.sim_api.geo import advance, haversine_nm  # noqa: E402
from localtc.traffic.feed import Route  # noqa: E402

LAT, LON = 47.5300, -122.3020
M_LAT = 1 / 111_320
M_LON = 1 / (111_320 * math.cos(math.radians(LAT)))


def at(east_m: float, north_m: float) -> tuple[float, float]:
    return LAT + north_m * M_LAT, LON + east_m * M_LON


def mover(east_m: float, north_m: float, hdg: float, to: list[tuple[float, float]], gs: float = 10.0, **kw) -> Mover:
    return Mover(7, "ASA55", "A320", *at(east_m, north_m), hdg, gs, tuple(at(*p) for p in to), **kw)


# --- the rules ---------------------------------------------------------------------------------------------------


def test_crossing_the_one_there_first_goes_and_the_other_waits_short_of_it():
    pilot = Pilot(LAT, LON, 90.0, 12.0)  # taxiing east
    # 100 m ahead, 60 m to the left, going south across the pilot's way: there first.
    first = assess(pilot, mover(100, 60, 180.0, [(100, -200)]))
    assert first[0] == "pilot_gives_way" and first[4] == "left to right"
    # ... 250 m to the left, slow: the pilot's across long before it gets there. It stops short of their way.
    late = assess(pilot, mover(100, 250, 180.0, [(100, -200)], gs=6.0))
    assert late[0] == "traffic_gives_way" and late[3] is not None and 0 < late[3] < 250 - 30


def test_head_on_the_traffic_always_gives_way_and_looks_for_another_way_round():
    pilot = Pilot(LAT, LON, 90.0, 10.0, path=(at(300, 0),))
    m = mover(200, 0, 270.0, [(-200, 0)])
    got = assess(pilot, m)
    assert got[0] == "traffic_gives_way" and got[1] == "head_on"
    decisions = Arbiter().update(pilot, [m], 0.0)
    assert decisions[7].replan  # at once, not after standing there


def test_behind_the_pilot_it_waits_in_line_a_gap_behind():
    pilot = Pilot(LAT, LON, 90.0, 0.0)  # waiting at the holding point, facing east
    got = assess(pilot, mover(-150, 0, 90.0, [(10, 0)]))
    assert got[0] == "traffic_follows"
    # Its stop: well short of the pilot (36 m spans: 60 m centre to centre, about 20 m nose to tail).
    assert 150 - got[3] >= 55


def test_the_pilot_waits_no_longer_than_a_minute_and_a_half_then_the_traffic_does():
    pilot = Pilot(LAT, LON, 90.0, 12.0)
    m = mover(100, 60, 180.0, [(100, -200)])
    arbiter = Arbiter()
    assert arbiter.update(pilot, [m], 0.0)[7].kind == "pilot_gives_way"
    assert arbiter.update(pilot, [m], PILOT_WAIT_MAX_S / 2)[7].kind == "pilot_gives_way"
    assert arbiter.update(pilot, [m], PILOT_WAIT_MAX_S + 1)[7].kind == "traffic_gives_way"


def test_who_goes_first_isnt_decided_again_each_second():
    pilot = Pilot(LAT, LON, 90.0, 12.0)
    arbiter = Arbiter()
    assert arbiter.update(pilot, [mover(100, 60, 180.0, [(100, -200)])], 0.0)[7].kind == "pilot_gives_way"
    # The traffic slowed: on times alone the pilot would now be first. It stays as decided.
    slower = mover(100, 60, 180.0, [(100, -200)], gs=3.0)
    assert arbiter.update(pilot, [slower], 1.0)[7].kind == "pilot_gives_way"


def test_nothing_between_them_beside_the_way_or_far_off():
    pilot = Pilot(LAT, LON, 90.0, 0.0)
    assert assess(pilot, mover(0, 120, 90.0, [(300, 120)])) is None  # a parallel taxiway, 120 m north
    assert assess(pilot, mover(900, 0, 270.0, [(0, 0)])) is None  # too far yet


# --- LocalTC's traffic goes by it -------------------------------------------------------------------------------


def _taxiing_out():
    m = manager()
    m.atc.runway_in_use = lambda icao: "34R"
    m.routes = lambda cs: Route("RJTT", "RJCC")
    m.on_own(own_at(35.58, 139.80))
    gate = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    m.on_feed([real("06", "ANA6", gate.lat, gate.lon)], "test", NOW)
    for c in [c for c in m.tick(NOW) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=701), NOW)
    plane = m.planes["live:06"]
    t = NOW
    while plane.mode != "taxi_out" or plane.local.stage != "taxi" or plane.local.follow.gs_kt < 10:
        t += 1
        m.on_feed([real("06", "ANA6", gate.lat - 0.0003, gate.lon, gs=4.0, t=t)], "test", t)
        m.tick(t)
        assert t < NOW + 600
    return m, plane, t


def test_at_the_holding_point_it_waits_behind_the_pilot_and_never_drives_through_or_vanishes():
    m, plane, t = _taxiing_out()
    hold = plane.local.follow.points[-1]
    m.on_own(own_at(*hold))  # the pilot waiting at its holding point
    closest = math.inf
    for k in range(1, 1500):  # 25 minutes
        m.tick(t + k)
        assert "live:06" in m.planes, f"taken away after {k} s"
        loc = plane.local
        closest = min(closest, haversine_nm(loc.lat, loc.lon, *hold) * 1852)
    assert closest >= 45  # its nose a gap behind the pilot's tail, never into them
    assert plane.local.stage == "taxi"  # still waiting in line
    # The pilot gone (cleared for takeoff, off the ground): it moves up.
    flying = msgspec.structs.replace(own_at(*hold, ground=False), alt_msl_ft=3000.0)
    m.on_own(flying)
    for k in range(1500, 1800):
        m.tick(t + k)
        if plane.local is None or plane.local.stage != "taxi":
            break
    assert "live:06" in m.planes and (plane.mode != "taxi_out" or plane.local.stage != "taxi")


def test_head_on_it_finds_another_way_round_at_once():
    m, plane, t = _taxiing_out()
    loc = plane.local
    ahead = advance(loc.lat, loc.lon, loc.hdg, 15.0, 0.0, 12.0)  # the pilot stopped 90 m ahead, facing it
    m.on_own(msgspec.structs.replace(own_at(*ahead[:2]), hdg_true=(loc.hdg + 180) % 360))
    speeds = []
    for k in range(1, 30):
        m.tick(t + k)
        speeds.append(plane.local.follow.gs_kt)
        assert haversine_nm(plane.local.lat, plane.local.lon, *ahead[:2]) * 1852 > 45
    assert max(speeds[-10:]) > 3  # on its way round, not stood there


# --- ground says it to the pilot ----------------------------------------------------------------------------------


def _managed_crossing(engine):
    target = crossing_ahead(47.5309, -122.30067, 180.0)  # 100 m east, a little north, heading south
    engine.handle(TrafficSnapshot(t=1.0, targets=(target,)))
    engine.managed_traffic = {target.object_id}
    return Mover(target.object_id, "ASA55", "A320", target.lat, target.lon, 180.0, 10.0,
                 ((target.lat - 0.002, target.lon),))


def test_ground_holds_the_pilot_for_one_of_ours_crossing_and_lets_them_go_once_its_past():
    engine = ground_engine()
    m = _managed_crossing(engine)
    engine.handle(taxiing(engine))
    decisions = engine.ground_priority([m], 900.0)
    assert decisions[m.object_id].kind == "pilot_gives_way"
    out = engine.handle(msgspec.structs.replace(taxiing(engine), t=901.0))
    assert "ground.give_way" in said(engine, out) and "ground.stopped_ahead" not in said(engine, out)
    assert engine.traffic_detour_until > 901.0  # (the copilot says nothing of the way round it)
    engine._scheduled.clear()
    engine.ground_priority([], 930.0)  # past
    stopped = msgspec.structs.replace(taxiing(engine), t=931.0, gs_kt=0.0, ias_kt=0.0)
    assert "ground.continue_taxi" in said(engine, engine.handle(stopped))


def test_one_of_ours_stopped_for_the_pilot_is_never_a_caution():
    engine = ground_engine()
    target = msgspec.structs.replace(crossing_ahead(47.5300, -122.30067, 270.0), gs_kt=0.0)  # 100 m ahead, facing us
    engine.handle(TrafficSnapshot(t=1.0, targets=(target,)))
    engine.managed_traffic = {target.object_id}
    engine.handle(taxiing(engine))
    m = Mover(target.object_id, "ASA55", "A320", target.lat, target.lon, 270.0, 0.0, ((47.5300, -122.3040),))
    engine.ground_priority([m], 900.0)
    out = []
    for k in range(1, 6):
        out += engine.handle(msgspec.structs.replace(taxiing(engine), t=900.0 + k))
        engine.ground_priority([m], 900.0 + k)
    assert "ground.stopped_ahead" not in said(engine, out)
    assert "ground.traffic_holding" in said(engine, out)


def test_the_copilot_says_nothing_of_the_route_going_round_the_traffic():
    from localtc.crew.watches import WatchMixin

    calls = []
    geo = SimpleNamespace(xy=lambda lat, lon: (500.0, 500.0))  # far off the route
    engine = SimpleNamespace(_taxi_path=("KBFI", [(0.0, 0.0), (100.0, 0.0)]), traffic_detour_until=1e9,
                             state=SimpleNamespace(clearances={}, flight=SimpleNamespace(origin="KBFI", destination=""),
                                                   assignments=SimpleNamespace(taxi_route=("A",))),
                             geometry=lambda icao: geo)
    crew = SimpleNamespace(hdg_hist=deque(), engine=engine, phase="TAXI_OUT", taxi_off_since=0.0, taxi_joined=None,
                           _nag=lambda *a, **k: calls.append(a))
    own = SimpleNamespace(t=10.0, lat=0.0, lon=0.0, hdg_true=90.0, gs_kt=12.0, on_ground=True, on_runway=False)
    WatchMixin._watch_taxi(crew, own, 10.0)
    assert not calls and crew.taxi_off_since is None
