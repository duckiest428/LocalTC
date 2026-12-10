"""LocalTC's traffic where the pilot can see it: nothing made on them when the traffic comes on, nothing vanishing in
front of them (a stand-in on their gate, a duplicate, one stood on the runway with no reports), in line behind the
sim's own aircraft as behind its own, spaced on the ground by each one's size, and a departure held at the holding
point never sent in front of anyone's arrival on short final."""

import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_traffic_ground import NOW, RJTT, manager, own_at, real  # noqa: E402
from test_traffic_right_of_way import _taxiing_out  # noqa: E402

from localtc.atc_core.airport.geometry import AirportGeometry  # noqa: E402
from localtc.sim_api import RemoveAiAircraft, TrafficSnapshot, TrafficTarget  # noqa: E402
from localtc.sim_api.geo import haversine_nm  # noqa: E402
from localtc.traffic.manager import (  # noqa: E402
    FIRST_LOT_S, QUEUE_GAP_M, QUEUE_STUCK_S, RUNWAY_STALE_MAX_S, RUNWAY_STALE_S, Plane)

GEO = AirportGeometry(RJTT)


def along(end, metres: float, side_m: float = 0.0) -> tuple[float, float]:
    """A point ``metres`` down ``end``'s runway from its threshold (``side_m`` to its right)."""
    h = math.radians(end.heading_true)
    x = end.threshold[0] + math.sin(h) * metres + math.cos(h) * side_m
    y = end.threshold[1] + math.cos(h) * metres - math.sin(h) * side_m
    return GEO.frame.to_latlon(x, y)


def south_of(lat: float, lon: float, metres: float) -> tuple[float, float]:
    return lat - metres / 111_320, lon


def removed(out) -> set[int]:
    return {c.object_id for c in out if isinstance(c, RemoveAiAircraft)}


def test_the_first_lot_is_never_made_on_the_pilot():
    m = manager()
    m._first_t = NOW
    lat, lon = 35.55, 139.78
    m.on_own(own_at(lat, lon))
    assert m._pops_in(*south_of(lat, lon, -40), NOW + 5)  # 40 m ahead of them, as the traffic comes on: not there
    assert not m._pops_in(*south_of(lat, lon, -200), NOW + 5)  # 200 m off: made as it is (the first lot)
    assert m._pops_in(*south_of(lat, lon, -200), NOW + FIRST_LOT_S + 5)  # later: not in their sight at all


def _stale_on_runway(track: float, metres: float = 400.0):
    m = manager()
    end = GEO.end("34R")
    lat, lon = along(end, metres)
    f = real("77", "JAL77", lat, lon, gs=0.0, track=track, t=NOW - RUNWAY_STALE_S - 5)
    plane = Plane("live:77", 77, "FSLTL_A320_ZZZZ", "", callsign="JAL77", object_id=777, mode="live", flight=f)
    plane.sent = (lat, lon, 20.0, track, 0.0, 0.0, 0.0, NOW - 60)
    m.flights["77"] = f
    m.planes[plane.key] = plane
    m.by_object[777] = plane
    return m, plane, (lat, lon), end


def test_one_lined_up_with_no_reports_takes_off_instead_of_vanishing():
    m, plane, (lat, lon), end = _stale_on_runway(GEO.end("34R").heading_true)
    m.on_own(own_at(*south_of(lat, lon, 250)))  # the pilot 250 m off, looking at it
    out = m.tick(NOW)
    assert 777 not in removed(out)
    assert plane.mode == "departing" and plane.key in m.planes


def test_one_stood_across_a_runway_goes_only_out_of_the_pilots_sight():
    m, plane, (lat, lon), end = _stale_on_runway((GEO.end("34R").heading_true + 90) % 360)
    m.on_own(own_at(*south_of(lat, lon, 250)))
    assert 777 not in removed(m.tick(NOW))  # in front of them: it stays a while
    assert plane.key in m.planes
    # ... the runway isn't kept blocked for ever
    m.flights["77"] = plane.flight
    assert 777 in removed(m.tick(NOW + RUNWAY_STALE_MAX_S))
    m2, plane2, (lat2, lon2), _ = _stale_on_runway((GEO.end("34R").heading_true + 90) % 360)
    m2.on_own(own_at(*south_of(lat2, lon2, 3000)))  # far off: taken away at once
    assert 777 in removed(m2.tick(NOW))


def _parked_at(m, index: int, key: str, object_id: int) -> Plane:
    plane = Plane(key, object_id, "FSLTL_A320_ZZZZ", "", callsign=key.upper(), object_id=object_id, mode="parked",
                  spot=("RJTT", index))
    m.planes[key] = plane
    m.by_object[object_id] = plane
    return plane


def test_one_on_the_gate_the_pilot_was_given_stays_where_they_can_see_it():
    m = manager()
    stand = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    _parked_at(m, stand.index, "st1", 501)
    m.atc.reserved = lambda: [(stand.lat, stand.lon)]
    m.on_own(own_at(*south_of(stand.lat, stand.lon, 250)))  # taxiing in, looking at it
    assert 501 not in removed(m._clear_reserved())  # ATC gives them another gate (it's anyone's)
    m.on_own(own_at(*south_of(stand.lat, stand.lon, 3000)))  # still far off
    assert 501 in removed(m._clear_reserved())


def test_a_stand_in_shown_twice_waits_out_of_sight_to_go():
    m = manager()
    stands = [p for p in RJTT.parking if p.kind.startswith("gate")]
    a, b = stands[0], next(p for p in stands if haversine_nm(p.lat, p.lon, stands[0].lat, stands[0].lon) * 1852 > 200)
    first = _parked_at(m, a.index, "x1", 601)
    first.callsign = "JAL5"
    second = _parked_at(m, b.index, "x2", 602)
    second.callsign = "JAL5"
    m.on_own(own_at(*south_of(a.lat, a.lon, 150)))
    m.on_own(own_at(*south_of(b.lat, b.lon, 150)))
    assert not removed(m._dedupe())  # both in sight: neither vanishes
    m.on_own(own_at(35.3, 139.5))
    assert len(removed(m._dedupe())) == 1


def test_in_line_behind_the_sims_own_not_taken_for_something_stuck():
    """One of the sim's own stood on the taxiway ahead, the same way (waiting its turn at the holding point): LocalTC's
    stops a queue's gap behind it, and in five minutes doesn't go round it, pull off or back away."""
    m, plane, t = _taxiing_out()
    loc = plane.local
    ahead = loc.follow.points[min(loc.follow.index + 6, len(loc.follow.points) - 1)]
    d0 = haversine_nm(loc.lat, loc.lon, *ahead) * 1852
    assert d0 > QUEUE_GAP_M + 30
    hdg = loc.hdg
    sim_own = TrafficTarget(object_id=9001, atc_id="UAL9", atc_model="B738", lat=ahead[0], lon=ahead[1], alt_ft=20.0,
                            hdg_true=hdg, gs_kt=0.0, on_ground=True)
    closest = math.inf
    for k in range(1, 300):
        target = TrafficTarget(**{**{f: getattr(sim_own, f) for f in sim_own.__struct_fields__},
                                  "hdg_true": plane.local.hdg})
        m.on_snapshot(TrafficSnapshot(t=t + k, targets=(target,)))
        m.tick(t + k)
        closest = min(closest, haversine_nm(plane.local.lat, plane.local.lon, *ahead) * 1852)
        assert plane.local.resolve_step == 0, f"took it for a standoff after {k} s"
        assert plane.key in m.planes
    assert closest >= QUEUE_GAP_M - 15  # a queue's gap behind, not up against it
    assert QUEUE_STUCK_S < 300  # (long past the "stuck" wait for one stood across the way)


def test_spaced_by_size_not_a_flat_thirty_metres():
    m = manager()
    stand = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    big = _parked_at(m, stand.index, "big", 701)
    big.title = "FSLTL_B748_ZZZZ"
    lat, lon = south_of(stand.lat, stand.lon, 40)
    assert m._overlaps(lat, lon, 79.8)  # an A380 40 m from a 747: on top of it
    small = Plane("c1", 702, "FSLTL_GA_C172_ZZZ", "", callsign="N1", object_id=702, mode="parked")
    m2 = manager()
    small.sent = (stand.lat, stand.lon, 20.0, 0.0, 0.0, 0.0, 0.0, NOW)
    m2.planes["c1"] = small
    assert not m2._overlaps(*south_of(stand.lat, stand.lon, 15), 11.0)  # two Cessnas 15 m apart: fine


def test_the_ga_ramps_models_count_across_the_visit():
    m = manager()
    ga = [p for p in RJTT.parking if p.kind.startswith("ramp_ga")]
    assert len(ga) >= 3
    gate_like = m._gate_like("RJTT")
    ramps = [p for p in ga if p.index not in gate_like]
    for i, p in enumerate(ramps[:3]):
        plane = _parked_at(m, p.index, f"ga{i}", 800 + i)
        plane.title, plane.livery = "FSLTL_TBM9_ZZZZ", "black red"
    m._plan_parked("RJTT", NOW)
    assert m._ga_standing[("FSLTL_TBM9_ZZZZ", "black red")] == 3


def test_a_held_departure_waits_for_anyones_arrival_on_short_final():
    m = manager()
    end = GEO.end("34R")
    lat, lon = along(end, -2.0 * 1852)  # 2 nm out on final, 700 ft
    assert not m._arrival_close(GEO, end)
    m.on_snapshot(TrafficSnapshot(t=NOW, targets=(TrafficTarget(
        object_id=9100, atc_id="UAL1", atc_model="B738", lat=lat, lon=lon, alt_ft=RJTT.elev_ft + 700,
        hdg_true=end.heading_true, gs_kt=140.0, on_ground=False),)))
    assert m._arrival_close(GEO, end)  # the sim's own
    m.on_snapshot(TrafficSnapshot(t=NOW, targets=()))
    shown = real("88", "ANA88", lat, lon, gs=140.0, track=end.heading_true, ground=False, alt=RJTT.elev_ft + 700)
    m.planes["live:88"] = Plane("live:88", 88, "FSLTL_A320_ZZZZ", "", callsign="ANA88", object_id=888, mode="live",
                                flight=shown)
    assert m._arrival_close(GEO, end)  # a live one, as the real one flies
    high = real("88", "ANA88", lat, lon, gs=250.0, track=end.heading_true, ground=False, alt=RJTT.elev_ft + 6000)
    m.planes["live:88"].flight = high
    assert not m._arrival_close(GEO, end)  # passing over high: not landing
    random.seed(0)
