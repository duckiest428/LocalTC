"""Who gives way on the ground, the pilot or one of LocalTC's own aircraft: decided here, the same way every time
(ATC's rules, never the language model's), and kept until it's released. Both sides go by the same decision: the
traffic stops short or goes on (traffic/manager.py), and ground tells the pilot what to do (engine).

Before this, each side decided alone: LocalTC's aircraft stopped for the pilot the moment it saw them coming, ground
saw an aircraft stopped ahead and said "caution", and the two stood nose to nose; at the holding point a line of them
waited three minutes behind the pilot and was then taken away in plain sight, or drove on through them.

The rules, between the pilot and one aircraft:

- the pilot standing (or moving) on its way, the same way: it follows the pilot, stopping a gap behind ("traffic
  follows"): the line at the holding point, with the pilot in it;
- on its way head on, or their ways head on along one taxiway: it gives way, and looks for another way round at once
  ("traffic gives way", ``replan``);
- it standing (or moving) on the pilot's way, the same way: the pilot follows it ("pilot follows");
- their ways crossing ahead, both there within a minute: who gets there first goes; the other waits short of the
  crossing ("pilot gives way" with "hold position, give way to ...", or "traffic gives way").

Every decision has a release (the one going first is past, the pilot ahead has gone) and a time limit; the pilot told to
give way for longer than ``PILOT_WAIT_MAX_S`` is let go and the traffic waits instead, so nobody waits for good.
"""

import math
from dataclasses import dataclass, field

from localtc.sim_api.geo import haversine_nm

M_PER_NM = 1852.0
KT_MPS = 0.5144
NEAR_M = 400.0  # one this close to the pilot is looked at
AHEAD_M = 400.0  # each one's way this far ahead
STEP_M = 5.0
MARGIN_M = 7.5  # wing tip to wing tip, besides half of each span
GAP_M = 20.0  # in line: this far behind the one ahead's tail, nose to tail
SOON_S = 60.0  # ways crossing: both there within this long, or it isn't a conflict yet
FIRST_BY_S = 5.0  # the traffic there first by less than this: still first (it's moving, the pilot can stop)
PILOT_WAIT_MAX_S = 90.0  # the pilot holding for traffic this long at most: then the traffic waits
REPLAN_EVERY_S = 30.0  # the traffic waiting for the pilot: another way round looked for this often
SAME_WAY_DEG = 50.0
HEAD_ON_DEG = 130.0
STOP_BEFORE_M = 20.0  # stopping short of a crossing: this far short of the other's wing tip


@dataclass(frozen=True)
class Mover:
    """One of LocalTC's aircraft on the ground, as the traffic tells ATC: where it is, its way ahead (lat, lon points
    from where it is), its size, whether it's waiting at its holding point, and whether it has looked for another way
    round the pilot and found none."""

    object_id: int
    callsign: str
    kind: str  # its ICAO type ("A321"), "" unknown
    lat: float
    lon: float
    hdg: float
    gs_kt: float
    path: tuple[tuple[float, float], ...] = ()
    span_m: float = 36.0
    holding: bool = False
    no_way_round: bool = False


@dataclass(frozen=True)
class Pilot:
    lat: float
    lon: float
    hdg: float
    gs_kt: float
    path: tuple[tuple[float, float], ...] = ()  # the cleared route still ahead (lat, lon), from where they are
    span_m: float = 36.0


@dataclass(frozen=True)
class Decision:
    kind: str  # "pilot_gives_way", "traffic_gives_way", "traffic_follows", "pilot_follows"
    object_id: int
    since: float
    reason: str  # "crossing", "head_on", "line", "merge"
    meet: tuple[float, float] | None = None  # (lat, lon) where their ways meet
    stop_m: float | None = None  # the traffic stops this far on along its way (from where it is now); None: no stop
    side: str = ""  # the traffic crossing "left to right" / "right to left", as the pilot sees it
    replan: bool = False  # the traffic looks for another way round the pilot now
    callsign: str = ""
    aircraft: str = ""  # its type


@dataclass
class _Frame:
    """Metres east and north of a point (flat: everything here is within a few hundred metres)."""

    lat0: float
    lon0: float
    k: float = field(init=False)

    def __post_init__(self) -> None:
        self.k = math.cos(math.radians(self.lat0))

    def xy(self, lat: float, lon: float) -> tuple[float, float]:
        return ((lon - self.lon0) * 60 * M_PER_NM * self.k, (lat - self.lat0) * 60 * M_PER_NM)

    def latlon(self, x: float, y: float) -> tuple[float, float]:
        return (self.lat0 + y / (60 * M_PER_NM), self.lon0 + x / (60 * M_PER_NM * self.k))


def _way(start: tuple[float, float], points: list[tuple[float, float]], most_m: float) -> list[tuple[float, float, float]]:
    """Points every ``STEP_M`` along a polyline from ``start``: (x, y, metres along), ``most_m`` at most."""
    out = [(start[0], start[1], 0.0)]
    here, gone = start, 0.0
    for p in points:
        seg = math.dist(here, p)
        if seg < 0.01:
            continue
        n = max(1, int(seg // STEP_M))
        for k in range(1, n + 1):
            f = k / n
            out.append((here[0] + (p[0] - here[0]) * f, here[1] + (p[1] - here[1]) * f, gone + seg * f))
            if gone + seg * f >= most_m:
                return out
        gone += seg
        here = p
    return out


def _heading_at(way: list[tuple[float, float, float]], i: int, fallback: float) -> float:
    j0, j1 = max(0, i - 2), min(len(way) - 1, i + 2)
    if j1 == j0:
        return fallback
    dx, dy = way[j1][0] - way[j0][0], way[j1][1] - way[j0][1]
    if dx == 0 and dy == 0:
        return fallback
    return math.degrees(math.atan2(dx, dy)) % 360


def _diff(a: float, b: float) -> float:
    return abs(((a - b + 540) % 360) - 180)


def _first_near(way: list[tuple[float, float, float]], xy: tuple[float, float], within: float) -> int | None:
    for i, (x, y, _) in enumerate(way):
        if math.dist((x, y), xy) < within:
            return i
    return None


def _closest(way: list[tuple[float, float, float]], xy: tuple[float, float]) -> int:
    return min(range(len(way)), key=lambda i: math.dist(way[i][:2], xy))


def _side(pilot_hdg: float, mover_hdg: float) -> str:
    """The traffic crossing in front of the pilot: "left to right" when it's heading to the pilot's right."""
    rel = ((mover_hdg - pilot_hdg + 360) % 360)
    if 20 < rel < 160:
        return "left to right"
    if 200 < rel < 340:
        return "right to left"
    return ""


def assess(pilot: Pilot, mover: Mover) -> tuple[str, str, int | None, float | None, str] | None:
    """What the geometry says right now, before anything's kept: (kind, reason, the meeting point's index along the
    traffic's way, where it stops along its way, the side), or None with nothing between them."""
    frame = _Frame(pilot.lat, pilot.lon)
    p0 = (0.0, 0.0)
    m0 = frame.xy(mover.lat, mover.lon)
    if math.dist(p0, m0) > NEAR_M:
        return None
    clear = (pilot.span_m + mover.span_m) / 2 + MARGIN_M
    nose_to_tail = (pilot.span_m + mover.span_m) / 2 * 1.1 + GAP_M  # (an airliner's length is about its span)
    mway = _way(m0, [frame.xy(*p) for p in mover.path], AHEAD_M)
    if pilot.path:
        pway = _way(p0, [frame.xy(*p) for p in pilot.path], AHEAD_M)
    elif pilot.gs_kt >= 2:
        reach = max(60.0, pilot.gs_kt * KT_MPS * 30)
        h = math.radians(pilot.hdg)
        pway = _way(p0, [(math.sin(h) * reach, math.cos(h) * reach)], reach)
    else:
        pway = [(0.0, 0.0, 0.0)]
    moving_m = mover.gs_kt >= 2 or (len(mway) > 1 and not mover.holding)

    # The pilot on its way ahead.
    if len(mway) > 1 and (i := _first_near(mway[1:], p0, clear)) is not None:
        i += 1
        at = _closest(mway, p0)
        hdg_m = _heading_at(mway, at, mover.hdg)
        turned = _diff(hdg_m, pilot.hdg)
        if turned <= SAME_WAY_DEG or pilot.gs_kt < 2 and turned < 90:
            return "traffic_follows", "line", at, max(0.0, mway[at][2] - nose_to_tail), ""
        if turned >= HEAD_ON_DEG:
            return "traffic_gives_way", "head_on", at, max(0.0, mway[at][2] - nose_to_tail - 20), ""
        # Standing (or turning) across its way: it waits short of the pilot.
        return "traffic_gives_way", "crossing", at, max(0.0, mway[i][2] - STOP_BEFORE_M), _side(pilot.hdg, hdg_m)

    # It on the pilot's way ahead.
    if len(pway) > 1 and (j := _first_near(pway[1:], m0, clear)) is not None:
        j += 1
        hdg_p = _heading_at(pway, j, pilot.hdg)
        turned = _diff(mover.hdg, hdg_p)
        if turned >= HEAD_ON_DEG and moving_m:
            return "traffic_gives_way", "head_on", 0, 0.0, ""
        if turned <= SAME_WAY_DEG or mover.holding or not moving_m:
            return "pilot_follows", "line", 0, None, ""
        # Across the pilot's way and moving: it goes on across, the pilot waits for it.
        return "pilot_gives_way", "crossing", 0, None, _side(hdg_p, mover.hdg)

    # Their ways meeting ahead of both.
    if len(mway) < 2 or len(pway) < 2:
        return None
    for i in range(1, len(mway)):
        j = _first_near(pway[1:], mway[i][:2], clear)
        if j is None:
            continue
        j += 1
        hdg_m, hdg_p = _heading_at(mway, i, mover.hdg), _heading_at(pway, j, pilot.hdg)
        turned = _diff(hdg_m, hdg_p)
        vm = max(mover.gs_kt, 8.0 if moving_m else 0.0) * KT_MPS
        vp = max(pilot.gs_kt, 0.0) * KT_MPS
        tm = mway[i][2] / vm if vm > 0 else math.inf
        tp = pway[j][2] / vp if vp > 0.5 else math.inf
        if min(tm, tp) > SOON_S:
            return None
        if turned >= HEAD_ON_DEG:
            return "traffic_gives_way", "head_on", i, max(0.0, mway[i][2] - clear - STOP_BEFORE_M), ""
        if turned <= SAME_WAY_DEG:  # joining one taxiway: the one there first leads
            if tm <= tp + FIRST_BY_S:
                return "pilot_follows", "merge", i, None, ""
            return "traffic_follows", "merge", i, max(0.0, mway[i][2] - clear - STOP_BEFORE_M), ""
        if tm <= tp + FIRST_BY_S:
            return "pilot_gives_way", "crossing", i, None, _side(hdg_p, hdg_m)
        return "traffic_gives_way", "crossing", i, max(0.0, mway[i][2] - clear - STOP_BEFORE_M), _side(hdg_p, hdg_m)
    return None


class Arbiter:
    """The decisions between the pilot and each of LocalTC's aircraft around them, kept from one second to the next:
    who goes first isn't decided again while they're still in each other's way (two near-equal times would swap it
    back and forth), only where the waiting one stops, as both move."""

    def __init__(self) -> None:
        self.decisions: dict[int, Decision] = {}
        self._replanned: dict[int, float] = {}  # when each was last told to look for another way round
        self._swapped: set[int] = set()  # the pilot waited its longest for these: the traffic gives way from now

    def update(self, pilot: Pilot | None, movers: list[Mover], now: float) -> dict[int, Decision]:
        if pilot is None:
            self.decisions.clear()
            return {}
        out: dict[int, Decision] = {}
        frame = _Frame(pilot.lat, pilot.lon)
        for mover in movers:
            got = assess(pilot, mover)
            prev = self.decisions.get(mover.object_id)
            if got is None:
                self._swapped.discard(mover.object_id)
                continue
            kind, reason, at, stop_m, side = got
            mway = _way(frame.xy(mover.lat, mover.lon), [frame.xy(*p) for p in mover.path], AHEAD_M)
            meet = frame.latlon(*mway[at][:2]) if at is not None and at < len(mway) else None
            if prev is not None and prev.reason == "crossing" and reason == "crossing" and prev.kind != kind:
                # Who goes first stays as it was decided: only where the waiting one stops changes.
                kind = prev.kind
                if kind == "traffic_gives_way" and stop_m is None and at is not None:
                    clear = (pilot.span_m + mover.span_m) / 2 + MARGIN_M
                    stop_m = max(0.0, mway[at][2] - clear - STOP_BEFORE_M)
                elif kind == "pilot_gives_way":
                    stop_m = None
            if mover.object_id in self._swapped and kind == "pilot_gives_way":
                clear = (pilot.span_m + mover.span_m) / 2 + MARGIN_M
                kind = "traffic_gives_way"
                stop_m = max(0.0, (mway[at][2] if at is not None and at < len(mway) else 0.0) - clear - STOP_BEFORE_M)
            since = prev.since if prev is not None and prev.kind == kind else now
            if kind == "pilot_gives_way" and now - since > PILOT_WAIT_MAX_S:
                # The pilot has waited long enough (the traffic stuck, or slower than it looked): it waits instead.
                self._swapped.add(mover.object_id)
                kind, since = "traffic_gives_way", now
                clear = (pilot.span_m + mover.span_m) / 2 + MARGIN_M
                stop_m = max(0.0, (mway[at][2] if at is not None and at < len(mway) else 0.0) - clear - STOP_BEFORE_M)
            replan = False
            if kind == "traffic_gives_way":
                last = self._replanned.get(mover.object_id)
                due = reason == "head_on" or now - since >= REPLAN_EVERY_S
                if due and (last is None or now - last >= REPLAN_EVERY_S):
                    replan, self._replanned[mover.object_id] = True, now
            elif kind == "traffic_follows" and pilot.gs_kt < 2 and now - since >= 4 * REPLAN_EVERY_S:
                # Behind a pilot standing still a long while, off any line for a runway: another way round, if any.
                last = self._replanned.get(mover.object_id)
                if last is None or now - last >= REPLAN_EVERY_S:
                    replan, self._replanned[mover.object_id] = True, now
            out[mover.object_id] = Decision(kind, mover.object_id, since, reason, meet, stop_m, side, replan,
                                            mover.callsign, mover.kind)
        self.decisions = out
        return dict(out)


def stop_speed_kt(stop_m: float | None, decel_ms2: float) -> float | None:
    """The most it may be doing to stop by ``stop_m`` on (braking at ``decel_ms2``): None for no limit."""
    if stop_m is None:
        return None
    return math.sqrt(2 * decel_ms2 * max(stop_m, 0.0)) / KT_MPS


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    return haversine_nm(a[0], a[1], b[0], b[1]) * M_PER_NM


__all__ = ["Arbiter", "Decision", "Mover", "Pilot", "assess", "stop_speed_kt"]
