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
HEAD_ON_NEAR_M = 900.0  # ... coming head on, this far: there's still a junction to turn off at
TRAFFIC_NEAR_M = 1300.0  # ... two of LocalTC's own: this far (taxiing fast, the one to wait has to know in time)
STEP_M = 5.0
MARGIN_M = 7.5  # wing tip to wing tip, besides half of each span
GAP_M = 20.0  # in line: this far behind the one ahead's tail, nose to tail
SOON_S = 60.0  # ways crossing: both there within this long, or it isn't a conflict yet
FIRST_BY_S = 5.0  # the traffic there first by less than this: still first (it's moving, the pilot can stop)
PILOT_WAIT_MAX_S = 90.0  # the pilot holding for traffic this long at most: then the traffic waits
REPLAN_EVERY_S = 30.0  # the traffic waiting for the pilot: another way round looked for this often
GO_BY_ROOM_M = 10.0  # the pilot holds short for one going by first with this much room left to stop in, at least ...
GO_BY_CLEAR_M = 25.0  # ... and by the pilot with this much more than their wing tips between them
GO_BY_OFF_M = 60.0  # ... its way this long clear of theirs: off it
PILOT_BRAKES_MS2 = 0.8  # ... braking gently
SAME_WAY_DEG = 50.0
HEAD_ON_DEG = 130.0
STOP_BEFORE_M = 20.0  # stopping short of a crossing: this far short of the other's wing tip
HOLD_SHORT_M = 25.0  # head on, a stop this far ahead of it at least: it holds there, short of the pilot's way
INTO_BY_M = 10.0  # further into a stretch than the other by this much: it's the one going on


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
    departing: bool = False  # taxiing out (it goes before one taxiing in, the rest equal)
    into_m: float = 0.0  # how far it is past the last junction behind it: into the stretch it's on
    resolving: str = ""  # getting out of a standoff: "reroute", "stand" (pulling into one), "push" (pushed back clear)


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
    resolving: str = ""  # the traffic getting out of the pilot's way: "reroute", "stand", "push" (``Mover.resolving``)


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


def _near(way: list[tuple[float, float, float]], xy: tuple[float, float], within: float) -> tuple[int | None, float]:
    """The first point of ``way`` within ``within`` of ``xy`` (None: none is), and how near any looked at came. Its
    points are ``2 * STEP_M`` apart at most, so after one 300 m off the next ones can't be near either: they're passed
    over. (Looked at one by one, for every two aircraft on the ground, every second, ten of them taxiing took most of a
    processor: 16 ms a pair.)"""
    px, py = xy
    i, n, nearest = 0, len(way), math.inf
    while i < n:
        d = math.hypot(way[i][0] - px, way[i][1] - py)
        if d < within:
            return i, d
        nearest = min(nearest, d)
        i += max(1, int((d - within) / (2 * STEP_M)))
    return None, nearest


def _first_near(way: list[tuple[float, float, float]], xy: tuple[float, float], within: float) -> int | None:
    return _near(way, xy, within)[0]


def _first_near_way(way: list[tuple[float, float, float]], other: list[tuple[float, float, float]],
                    within: float) -> int | None:
    """The first point of ``way`` that comes within ``within`` of any point of ``other``."""
    i, n = 0, len(way)
    while i < n:
        j, near = _near(other, way[i][:2], within)
        if j is not None:
            return i
        i += max(1, int((near - within) / (4 * STEP_M))) if near < math.inf else 1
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


def assess(pilot: Pilot, mover: Mover, *, pilot_first: bool = True, gap_m: float = GAP_M,
           pilot_into_m: float | None = None, near_m: float = NEAR_M,
           ahead_m: float = AHEAD_M) -> tuple[str, str, int | None, float | None, str] | None:
    """What the geometry says right now, before anything's kept: (kind, reason, the meeting point's index along the
    traffic's way, where it stops along its way, the side), or None with nothing between them. ``pilot_first``: head
    on, the traffic always gives way to the pilot; without it, one further into the stretch than the pilot (who hasn't
    started down it) goes first, as long as its way leaves the stretch before it reaches them. ``gap_m``: nose to tail
    in a line. ``pilot_into_m``: the "pilot" is another of LocalTC's (``between``), this far into its stretch."""
    frame = _Frame(pilot.lat, pilot.lon)
    p0 = (0.0, 0.0)
    m0 = frame.xy(mover.lat, mover.lon)
    if math.dist(p0, m0) > near_m:
        return None
    clear = (pilot.span_m + mover.span_m) / 2 + MARGIN_M
    nose_to_tail = (pilot.span_m + mover.span_m) / 2 * 1.1 + gap_m  # (an airliner's length is about its span)
    mway = _way(m0, [frame.xy(*p) for p in mover.path], ahead_m)
    if pilot.path:
        pway = _way(p0, [frame.xy(*p) for p in pilot.path], ahead_m)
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
        to_pilot = math.degrees(math.atan2(p0[0] - m0[0], p0[1] - m0[1])) % 360
        if mover.gs_kt >= 1 and mway[at][2] <= STEP_M and _diff(to_pilot, hdg_m) > 110.0:
            # Close up behind it, and it taxiing away: nothing of its way ahead is the pilot's. (Hong Kong: told to
            # follow an A321, the pilot closed up on it in a turn, and it stopped dead to "give way" to them.)
            return "pilot_follows", "line", 0, None, ""
        if turned <= SAME_WAY_DEG or pilot.gs_kt < 2 and turned < 90:
            return "traffic_follows", "line", at, max(0.0, mway[at][2] - nose_to_tail), ""
        if turned >= HEAD_ON_DEG:
            # Short of where its way first meets the pilot's (a junction before the stretch they'd share), holding
            # there while the pilot comes by, as ground has one of two coming head on hold: never both down the one
            # taxiway to meet nose to nose and one turn round ("they should usually go the same way but someone holds")
            join = _first_near_way(mway, pway, clear)
            if join is not None and join < at:
                return "traffic_gives_way", "head_on", join, max(0.0, mway[join][2] - clear - STOP_BEFORE_M), ""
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
    on_theirs, i = pway[1:], 0
    while (i := i + 1) < len(mway):
        j, near = _near(on_theirs, mway[i][:2], clear)
        if j is None:
            i += max(0, int((near - clear) / (4 * STEP_M)) - 1)  # (nowhere near it yet: on to where it could be)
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
            if not pilot_first and moving_m and mover.into_m > (pilot_into_m or 0.0) + INTO_BY_M \
                    and pway[j][2] > clear and (pilot_into_m is not None or pilot.gs_kt < 2):
                # Further down the stretch than the pilot, who hasn't started down it: it comes on through, the pilot
                # holds short of the stretch (its way leaves it before them: ``pilot on its way`` above otherwise)
                return "pilot_gives_way", "head_on", i, None, ""
            return "traffic_gives_way", "head_on", i, max(0.0, mway[i][2] - clear - STOP_BEFORE_M), ""
        if turned <= SAME_WAY_DEG:  # joining one taxiway: the one there first leads
            if tm <= tp + FIRST_BY_S:
                return "pilot_follows", "merge", i, None, ""
            return "traffic_follows", "merge", i, max(0.0, mway[i][2] - clear - STOP_BEFORE_M), ""
        if tm <= tp + FIRST_BY_S:
            return "pilot_gives_way", "crossing", i, None, _side(hdg_p, hdg_m)
        return "traffic_gives_way", "crossing", i, max(0.0, mway[i][2] - clear - STOP_BEFORE_M), _side(hdg_p, hdg_m)
    return None


def goes_by(pilot: Pilot, mover: Mover, *, going: bool = False) -> tuple[int, str] | None:
    """Head on with the pilot, on the taxiway they're about to turn onto and not yet on it themselves, and its way
    leaves theirs without coming to where they are: it goes by first, the pilot holding short, and turns off beyond
    (the index along its way where it's off the pilot's, and the side it passes to). None: it can't, or there's no
    room left for the pilot to stop. ``going``: it's doing so already (the pilot need only still be short of it)."""
    frame = _Frame(pilot.lat, pilot.lon)
    m0 = frame.xy(mover.lat, mover.lon)
    if len(mover.path) < 1 or not pilot.path:
        return None
    clear = (pilot.span_m + mover.span_m) / 2 + MARGIN_M
    mway = _way(m0, [frame.xy(*p) for p in mover.path], HEAD_ON_NEAR_M)
    pway = _way((0.0, 0.0), [frame.xy(*p) for p in pilot.path], HEAD_ON_NEAR_M)
    if _first_near(pway, m0, clear) is None:
        return None  # not on their way: it can hold where it is
    # The stretch they share, from where it is to where it's off it (not their ways meeting again further on: that's
    # decided once it's there)
    last = 0
    for i, p in enumerate(mway):
        if p[2] - mway[last][2] > GO_BY_OFF_M:
            break
        if _near(pway, p[:2], clear)[0] is not None:
            last = i
    if mway[-1][2] - mway[last][2] <= GO_BY_OFF_M and mway[-1][2] >= HEAD_ON_NEAR_M - 2 * STEP_M:
        return None  # their ways the same all along
    off = min(last + 1, len(mway) - 1)
    mway = mway[:off + 1]
    if _first_near(mway, (0.0, 0.0), clear if going else clear + GO_BY_CLEAR_M) is not None:
        return None  # over where the pilot is, or close by them down the taxiway they're coming out of
    entry = _first_near_way(pway, mway, clear)
    if entry is None:
        return None
    speed = pilot.gs_kt * KT_MPS
    if pway[entry][2] < (0.0 if going else GO_BY_ROOM_M + speed * speed / (2 * PILOT_BRAKES_MS2)):
        return None
    at = _closest(mway, pway[entry][:2])
    return off, _side(_heading_at(pway, entry, pilot.hdg), _heading_at(mway, at, mover.hdg))


class Arbiter:
    """The decisions between the pilot and each of LocalTC's aircraft around them, kept from one second to the next:
    who goes first isn't decided again while they're still in each other's way (two near-equal times would swap it
    back and forth), only where the waiting one stops, as both move."""

    def __init__(self, *, yield_to_me: bool = True, gap_m: float = GAP_M) -> None:
        self.yield_to_me = yield_to_me  # (Settings: "Traffic gives way to me")
        self.gap_m = gap_m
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
            got = assess(pilot, mover, pilot_first=self.yield_to_me, gap_m=self.gap_m)
            if got is None and (far := assess(pilot, mover, pilot_first=self.yield_to_me, gap_m=self.gap_m,
                                              near_m=HEAD_ON_NEAR_M, ahead_m=HEAD_ON_NEAR_M)) is not None \
                    and far[:2] == ("traffic_gives_way", "head_on"):
                got = far  # (400 m apart and closing at 30 knots, there was nowhere left for it to go)
            before = self.decisions.get(mover.object_id)
            if got is not None and got[0] == "traffic_gives_way" and mover.object_id not in self._swapped \
                    and mover.resolving in ("", "reroute") \
                    and (by := goes_by(pilot, mover, going=before is not None and before.reason == "by")) is not None:
                # On the taxiway the pilot's about to turn onto, with its way off it: by first, the pilot waiting short
                # of it. It stopped there instead, "taking another way round" that led past them, until the pilot was
                # nose to nose with it (Calgary, J and JR: "for this I give way to it ... it just passes, then goes
                # around").
                got = ("pilot_gives_way", "by", by[0], None, by[1])
            elif mover.resolving and got is not None and got[0] not in ("traffic_gives_way", "traffic_follows"):
                # Getting out of their way (round another way, into a stand, pushed back): the pilot's to wait, and the
                # traffic goes on doing it, never stopped where it is. Stopped (its stop "here"), Los Angeles' A319
                # "taking another way round" stood on the pilot's taxiway a minute and a half.
                got = ("traffic_gives_way", "head_on", got[2], None, got[4])
            elif mover.resolving == "reroute" and got is not None and got[:2] == ("traffic_gives_way", "head_on") \
                    and got[2] == 0:
                # Standing on the pilot's way with its way off it found: on along that now. (Told to stop "here" every
                # second, Calgary's Dash 8 stood on B until the pilot had taxied through it.)
                got = (*got[:3], None, got[4])
            prev = self.decisions.get(mover.object_id)
            if got is None:
                self._swapped.discard(mover.object_id)
                continue
            kind, reason, at, stop_m, side = got
            mway = _way(frame.xy(mover.lat, mover.lon), [frame.xy(*p) for p in mover.path], HEAD_ON_NEAR_M)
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
                # Head on, it holds short of the pilot's way where it can; another way round at once only when it's on
                # the pilot's way already, with nowhere short of it to hold (Madrid's A330 turned round on the taxiway
                # and went off across 14R the moment it saw the pilot coming)
                holds = stop_m is not None and stop_m >= HOLD_SHORT_M
                due = reason == "head_on" and not holds or now - since >= REPLAN_EVERY_S
                if due and (last is None or now - last >= REPLAN_EVERY_S):
                    replan, self._replanned[mover.object_id] = True, now
            elif kind == "traffic_follows" and pilot.gs_kt < 2 and now - since >= 4 * REPLAN_EVERY_S:
                # Behind a pilot standing still a long while, off any line for a runway: another way round, if any.
                last = self._replanned.get(mover.object_id)
                if last is None or now - last >= REPLAN_EVERY_S:
                    replan, self._replanned[mover.object_id] = True, now
            out[mover.object_id] = Decision(kind, mover.object_id, since, reason, meet, stop_m, side, replan,
                                            mover.callsign, mover.kind, mover.resolving)
        self.decisions = out
        return dict(out)


def _as_pilot(m: Mover) -> Pilot:
    return Pilot(m.lat, m.lon, m.hdg, m.gs_kt, m.path, span_m=m.span_m)


def goes_first(a: Mover, b: Mover) -> bool:
    """Between two of LocalTC's, which one goes on (the other gives way), always one: (b) the one further into the
    stretch they're on; (c) one taxiing out before one taxiing in, then the bigger; (d) the callsign earlier in the
    alphabet, then the lower object id. Never both, never neither."""
    if abs(a.into_m - b.into_m) > INTO_BY_M:
        return a.into_m > b.into_m
    if a.departing != b.departing:
        return a.departing
    if abs(a.span_m - b.span_m) > 3.0:
        return a.span_m > b.span_m
    return (a.callsign or "~", a.object_id) < (b.callsign or "~", b.object_id)


def _boxes_meet(a: Mover, b: Mover, reach_m: float) -> bool:
    """Whether where they are and where they're going (``reach_m`` of it) could come near each other at all: a glance
    before the whole comparison, for every two of them every second."""
    lon_m = 60 * M_PER_NM * math.cos(math.radians(a.lat))
    boxes = []
    for m in (a, b):
        lats, lons, gone, here = [m.lat], [m.lon], 0.0, (m.lat, m.lon)
        for p in m.path:
            lats.append(p[0])
            lons.append(p[1])
            gone += math.hypot((p[0] - here[0]) * 60 * M_PER_NM, (p[1] - here[1]) * lon_m)
            here = p
            if gone > reach_m:
                break
        boxes.append((min(lats), max(lats), min(lons), max(lons)))
    (a0, a1, a2, a3), (b0, b1, b2, b3) = boxes
    room = (a.span_m + b.span_m) / 2 * 1.1 + MARGIN_M + GAP_M + 60.0
    return (max(a0, b0) - min(a1, b1)) * 60 * M_PER_NM < room and (max(a2, b2) - min(a3, b3)) * lon_m < room


def between(a: Mover, b: Mover, *, gap_m: float = GAP_M, near_m: float = TRAFFIC_NEAR_M) -> tuple[int, str, str, float] | None:
    """Two of LocalTC's own on the ground: (which one waits, "follows" or "gives_way", why, where it stops along its
    way), or None with nothing between them. In a line, the one behind follows; head on or crossing, the one that
    doesn't go first (``goes_first``, or there later) gives way short of the other's way."""
    # (Looked at from further off than the pilot is: two of them at 24 knots each, head on, met nose to nose at
    # Madrid, the one to wait decided 500 m apart, too late to stop short of the stretch the other was on)
    if not _boxes_meet(a, b, near_m):
        return None
    ra = assess(_as_pilot(b), a, pilot_first=False, gap_m=gap_m, pilot_into_m=b.into_m, near_m=near_m, ahead_m=near_m)
    rb = assess(_as_pilot(a), b, pilot_first=False, gap_m=gap_m, pilot_into_m=a.into_m, near_m=near_m, ahead_m=near_m)
    for r, m in ((ra, a), (rb, b)):
        if r is not None and r[0] == "traffic_follows":
            return m.object_id, "follows", r[1], r[3] if r[3] is not None else 0.0
    # Who each view says waits: "traffic_*" the one looked at, "pilot_*" the other.
    waits = set()
    for r, me, other in ((ra, a, b), (rb, b, a)):
        if r is not None:
            waits.add(me.object_id if r[0].startswith("traffic") else other.object_id)
    if not waits:
        return None
    head_on = any(r is not None and r[1] == "head_on" for r in (ra, rb))
    if len(waits) == 2 or head_on:
        loser = b if goes_first(a, b) else a
    else:
        loser = a if a.object_id in waits else b
    mine = ra if loser is a else rb
    if mine is not None and mine[0] == "pilot_follows" or mine is not None and mine[0].startswith("pilot"):
        mine = None
    stop = mine[3] if mine is not None and mine[3] is not None else 0.0
    return loser.object_id, "gives_way", "head_on" if head_on else (mine[1] if mine else "crossing"), stop


def stop_speed_kt(stop_m: float | None, decel_ms2: float) -> float | None:
    """The most it may be doing to stop by ``stop_m`` on (braking at ``decel_ms2``): None for no limit."""
    if stop_m is None:
        return None
    return math.sqrt(2 * decel_ms2 * max(stop_m, 0.0)) / KT_MPS


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    return haversine_nm(a[0], a[1], b[0], b[1]) * M_PER_NM


__all__ = ["Arbiter", "Decision", "Mover", "Pilot", "assess", "between", "goes_first", "stop_speed_kt"]
