"""No standoffs on the ground: two of LocalTC's own (or one and the pilot) never left nose to nose. One waits before the
stretch the other is coming down; one already formed is got out of in a bounded time (round another way, into a stand,
pushed back, at the last taken away); a ring of three waiting on each other is broken; and nothing ever drives into
anything (the last safety net)."""

import math
import random
import sys
from pathlib import Path

import msgspec

sys.path.insert(0, str(Path(__file__).parent))

from test_traffic_right_of_way import _taxiing_out  # noqa: E402
from test_traffic_sequencing import ground_engine, said, taxiing  # noqa: E402

from localtc.atc_core.ground_priority import Decision, Mover, goes_first  # noqa: E402
from localtc.config import FIXED  # noqa: E402
from localtc.sim_api.geo import haversine_nm  # noqa: E402
from localtc.traffic.ground import Follower  # noqa: E402
from localtc.traffic.manager import STANDOFF_SEEN_S, Local, Plane  # noqa: E402

from test_traffic_ground import own_at  # noqa: E402


def m_between(a: Plane, b: Plane) -> float:
    return haversine_nm(a.local.lat, a.local.lon, b.local.lat, b.local.lon) * 1852


def test_the_order_always_has_exactly_one_winner():
    rng = random.Random(4)
    for _ in range(300):
        def one(i: int) -> Mover:
            return Mover(i, rng.choice(["DAL1", "AAL2", "JBU3", ""]), "A320", 0.0, 0.0, 0.0, 10.0,
                         span_m=rng.choice([28.0, 36.0, 60.0]), departing=rng.random() < 0.5,
                         into_m=rng.choice([0.0, 5.0, 40.0, 200.0]))
        a, b = one(1), one(2)
        assert goes_first(a, b) != goes_first(b, a)


def test_these_are_fixed_not_the_pilots():
    assert {("traffic", "yield_to_me"), ("traffic", "standoff_s"), ("traffic", "gap_m")} <= set(FIXED)


def _head_on_pair():
    """One of LocalTC's taxiing out, and another coming straight down the same taxiway at it, 300 m ahead."""
    m, plane, t = _taxiing_out()
    loc = plane.local
    ahead = loc.follow.points[loc.follow.index:]
    gone, here, cut = 0.0, (loc.lat, loc.lon), len(ahead)
    for i, p in enumerate(ahead):
        gone += haversine_nm(*here, *p) * 1852
        here = p
        if gone > 300:
            cut = i
            break
    back = list(reversed([(loc.lat, loc.lon)] + ahead[:cut + 1]))  # its way, the other way round
    other = Local(*back[0], 20.0, (loc.hdg + 180) % 360, 0.0, 0.0, True, started=t, runway=("RJTT", "34R"),
                  owned=True, stage="taxi", push_to=back[0])
    other.follow = Follower(back, gs_kt=10.0, exit_index=-1, wheelbase_m=14.0)
    b = Plane("live:98", 98, "FSLTL_A320_ZZZZ", "", callsign="ANA98", object_id=798, mode="taxi_out", local=other)
    b.runway = ("RJTT", "34R")
    m.planes[b.key] = b
    m.by_object[798] = b
    m.on_own(own_at(35.60, 139.82))  # the pilot well out of it
    return m, plane, b, t


def test_two_of_ours_head_on_never_touch_and_never_stand_there():
    m, a, b, t = _head_on_pair()
    closest, both_stopped, longest = math.inf, 0, 0
    for k in range(1, 300):
        m.tick(t + k)
        if a.key not in m.planes or b.key not in m.planes:
            break
        closest = min(closest, m_between(a, b))
        stopped = m._speed(a.local) < 1 and m._speed(b.local) < 1 and a.local.clear_path is None \
            and b.local.clear_path is None and a.local.stage == "taxi" and b.local.stage == "taxi"
        both_stopped = both_stopped + 1 if stopped else 0
        longest = max(longest, both_stopped)
    assert closest > 30, closest  # wing tips apart, always
    assert longest <= STANDOFF_SEEN_S + m.s.standoff_s + 5, longest  # a standoff, if one forms, is got out of
    resolved = [p for p in (a, b) if p.key in m.planes and p.local is not None and (p.local.resolve_step or p.local.clear_path
                                                                                     or p.local.pull_in)]
    assert resolved or a.key not in m.planes or b.key not in m.planes or m_between(a, b) > 150


def test_nose_to_nose_with_the_pilot_the_traffic_gets_out_of_the_way():
    m, plane, t = _taxiing_out()
    loc = plane.local
    ahead = loc.follow.points[min(loc.follow.index + 3, len(loc.follow.points) - 1)]
    m.on_own(msgspec.structs.replace(own_at(*ahead), hdg_true=(loc.hdg + 180) % 360))  # stopped facing it
    closest, stood, turned = math.inf, 0, 0.0
    last = plane.local.hdg
    for k in range(1, 200):
        m.tick(t + k)
        if plane.key not in m.planes:
            break
        loc = plane.local
        closest = min(closest, haversine_nm(loc.lat, loc.lon, *ahead) * 1852)
        # (pulled into a stand to let them by, it waits there: not in front of them)
        stood = stood + 1 if m._speed(loc) < 1 and not loc.clear_path and loc.stage != "stand_wait" else 0
        assert stood <= STANDOFF_SEEN_S + m.s.standoff_s + 5  # never left standing there in front of them
        if not loc.clear_path:
            turned = max(turned, abs((loc.hdg - last + 540) % 360 - 180) if m._speed(loc) < 3 else 0.0)
        last = loc.hdg
    assert closest > 30
    assert turned < 60  # never turned round on the spot (an A330 did, its wing over the user 14 m away)
    # Another way round at once (prevention), or got out of the way once it stood there
    assert any("taxiing round you" in x or "gives way" in x for x in m.recent), list(m.recent)


def test_a_ring_of_three_waiting_on_each_other_is_broken():
    m, plane, t = _taxiing_out()
    base = plane.local
    ring = []
    for i, cs in enumerate(("DAL1", "AAL2", "JBU3")):
        loc = Local(base.lat + 0.002 * i, base.lon + 0.002 * i, 20.0, 90.0 * i, 0.0, 0.0, True, started=t,
                    runway=("RJTT", "34R"), owned=True, stage="taxi", push_to=(base.lat, base.lon))
        loc.follow = Follower([(loc.lat, loc.lon), (loc.lat + 0.0005, loc.lon)], gs_kt=0.0, exit_index=-1)
        p = Plane(f"live:r{i}", 900 + i, "FSLTL_A320_ZZZZ", "", callsign=cs, object_id=900 + i, mode="taxi_out", local=loc)
        m.planes[p.key] = p
        ring.append(p)
    for i, p in enumerate(ring):
        p.local.waiting_for = ring[(i + 1) % 3].key
        p.local.stopped_t = t
    m._standoffs(t)
    m._standoffs(t + STANDOFF_SEEN_S + 1)
    assert sum(1 for p in ring if p.key not in m.planes or p.local.resolve_step > 0) == 1  # one, only one, gives way


def test_ground_tells_the_pilot_what_the_traffic_is_doing_and_lets_them_go():
    engine = ground_engine()
    own = taxiing(engine)
    engine.handle(own)
    engine.managed_traffic = {7}
    d = Decision("traffic_gives_way", 7, 890.0, "head_on", None, 0.0, "", False, "ASA55", "A320", resolving="stand")
    engine.ground_decisions = {7: d}
    out = engine.handle(msgspec.structs.replace(own, t=901.0, gs_kt=0.0, ias_kt=0.0))
    assert "ground.traffic_pulling_in" in said(engine, out)
    engine._scheduled.clear()
    engine.ground_decisions = {}
    engine._gave_way_t = -math.inf
    out = engine.handle(msgspec.structs.replace(own, t=960.0, gs_kt=0.0, ias_kt=0.0))
    assert "ground.continue_taxi" in said(engine, out)


def test_every_pair_is_decided_one_way_only():
    """Between each two near each other, one waits: never both (two waiting for each other is a standoff)."""
    m, a, b, t = _head_on_pair()
    for k in range(1, 40):
        m.tick(t + k)
        waiting = [x for x in (a, b) if x.object_id in m._traffic_yield
                   and m._traffic_yield[x.object_id][1] in (a.key, b.key)]
        assert len(waiting) <= 1


def _head_on_far(apart_m: float, kt: float):
    """As ``_head_on_pair``, the other ``apart_m`` down the taxiway and both taxiing at ``kt``."""
    m, plane, t = _taxiing_out()
    loc = plane.local
    loc.follow.gs_kt = kt
    ahead = loc.follow.points[loc.follow.index:]
    gone, here, cut = 0.0, (loc.lat, loc.lon), len(ahead) - 1
    for i, p in enumerate(ahead):
        gone += haversine_nm(*here, *p) * 1852
        here = p
        if gone > apart_m:
            cut = i
            break
    back = list(reversed([(loc.lat, loc.lon)] + ahead[:cut + 1]))
    other = Local(*back[0], 20.0, (loc.hdg + 180) % 360, 0.0, 0.0, True, started=t, runway=("RJTT", "34R"),
                  owned=True, stage="taxi", push_to=back[0])
    other.follow = Follower(back, gs_kt=kt, exit_index=-1, wheelbase_m=14.0)
    b = Plane("live:98", 98, "FSLTL_A320_ZZZZ", "", callsign="WMT56W", object_id=798, mode="taxi_out", local=other)
    b.runway = ("RJTT", "34R")
    m.planes[b.key] = b
    m.by_object[798] = b
    m.on_own(own_at(35.60, 139.82))
    return m, plane, b, t


def test_fast_and_far_apart_head_on_one_waits_before_they_meet():
    """Madrid: WMT56W and CCA898 at 24 knots down one taxiway; who waits was decided 500 m apart and they met nose to
    nose, 41 m apart. Decided from further off, one waits short of the other's stretch and they never stand there."""
    for apart, kt in ((1000.0, 24.0), (600.0, 24.0), (400.0, 15.0), (250.0, 10.0)):
        m, a, b, t = _head_on_far(apart, kt)
        closest = math.inf
        for k in range(1, 300):
            m.tick(t + k)
            assert a.key in m.planes and b.key in m.planes, list(m.recent)  # nobody taken away
            closest = min(closest, m_between(a, b))
        assert closest > 40, (apart, closest)  # wing tips apart: passed, one aside or gone round
        assert not any("nose to nose" in x for x in m.recent), list(m.recent)
        assert not b.local.aside and m._speed(b.local) > 1 or b.local.stage != "taxi"  # and on its way again


def test_pushed_back_clear_the_other_holds_and_the_push_goes_off_its_way():
    m, a, b, t = _head_on_far(300.0, 10.0)
    for k in range(1, 400):
        m.tick(t + k)
        pushing = next((p for p in (a, b) if p.key in m.planes and p.local is not None and p.local.clear_path), None)
        if pushing is None:
            continue
        other = b if pushing is a else a
        before = (other.local.lat, other.local.lon)
        m.tick(t + k + 1)
        if pushing.local is not None and pushing.local.clear_path:
            assert haversine_nm(*before, other.local.lat, other.local.lon) * 1852 < 1.0  # it holds meanwhile
        break
