"""LocalTC's traffic on the ground where the live data has nothing: an arrival the receivers lost on final is landed,
rolled out, turned off at a taxiway ahead and taxied to a free stand its wings fit, along the airport's taxiways, the
way a crew would ("going down the runway painfully slow, not vacating, then it just disappeared").

``taxi_in_path`` works the way out; ``Follower`` moves along it a second at a time.
"""

import math
import random
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, field

from localtc.atc_core.airport.aircraft_size import fits_stand
from localtc.atc_core.airport.geometry import AirportGeometry
from localtc.atc_core.airport.taxi_route import TaxiGraph

EXIT_MIN_M = 350.0  # the first exit taken is at least this far ahead of where it's slowed enough
EXIT_MAX_M = 3500.0
EXIT_BACK_DEG = 100.0  # an exit turning back further than this from the way it's rolling: only if there's no other
# An airliner on a straight taxiway ("make taxi speeds for these aircraft 25 kts": the line at Heathrow at 15 held the
# pilot back); the corners, the stand and the queue slow it as before. A light aircraft or a vehicle (a short
# wheelbase) keeps to the old 15.
TAXI_KT = 25.0
TAXI_SMALL_KT, SMALL_WHEELBASE_M = 15.0, 8.0
TURN_KT = 8.0
STAND_KT = 4.0
TURN_DEG = 35.0  # turning this much over the next ``TURN_LOOK_M``: taken slowly
TURN_LOOK_M = 60.0
NEAR_STAND_M = 80.0
# Each corner of the taxiways' path is flown as a curve of about this radius (a nosewheel's, at taxi speed), not a
# turn on the spot at the node: "airplanes on the ground turn quite unnaturally"
TURN_RADIUS_M = 35.0
ARC_STEP_DEG = 10.0
ACCEL_KT_S, BRAKE_KT_S = 0.8, 2.0  # an airliner on the taxiway: gently up to speed, firmly but not abruptly down
# Turning: no faster than the turn's radius allows (v = sqrt(a * r), a sideways pull a passenger barely notices), and
# slowed down for it in good time ahead (v^2 = v_turn^2 + 2 * a * d). One speed through every corner, and a corner
# taken at full taxi speed, wasn't how an airliner moves. Looked at over the next ``LOOK_AHEAD_M`` only: a few points
# a second per aircraft.
LATERAL_MS2 = 1.2
TAXI_DECEL_MS2 = 0.7
LOOK_AHEAD_M = 150.0
MIN_TURN_KT = 3.5  # a tight corner: at a walking pace
TURN_SAMPLE_M = 4.0  # (the path's points this far apart at least, for that)
# Steered, not slid: it rolls the way its nose points, and its nose wheel is turned (no quicker than ``STEER_DPS``, no
# further than ``MAX_STEER_DEG``) for a point a little way along its path, as a pilot on the tiller looks ahead. The
# nose was swung round after a path followed point by point: it slid sideways through the turns, light as a feather
# ("turning still looks janky, the plane looks lightweight as hell"; "does the traffic's nose gear not turn?").
WHEELBASE_M = 16.0  # nose wheel to the main gear (an A320 12.6 m, a 737-800 15.6 m, a 777-300 31 m)
MAX_STEER_DEG = 65.0
STEER_DPS = 18.0
MAX_YAW_DPS = 15.0  # the nose never swings round faster than this: slowed for it on full lock
STEER_LATERAL_MS2 = 2.0  # at speed, the wheel turned no further than this sideways pull allows
LOOK_MIN_M, LOOK_S, LOOK_MAX_M = 10.0, 1.6, 60.0  # it steers for the path this far ahead (further the faster it goes)
CAPTURE_M = 2.0  # a point of its path this close is passed
SUBSTEPS = 5
# Rolling out: braked to reach the exit at this speed, not down to a crawl at once and then 2 km of runway at 8 knots
# (a 777 that landed the other way sat on Dubai's runway two minutes, with the user on final)
EXIT_KT = 18.0
ROLLOUT_DECEL_MS2 = 1.2


def _short_of_end(points: list[tuple[float, float]], by_m: float) -> list[tuple[float, float]]:
    """The path ending ``by_m`` sooner: the middle of an A380 at Dubai's hold line put its nose 35 m past it. A path no
    longer than that stays as it is."""
    if sum(_metres(*a, *b) for a, b in zip(points, points[1:])) <= by_m + 5.0:
        return points
    out = list(points)
    while len(out) > 2 and (last := _metres(*out[-2], *out[-1])) <= by_m:
        by_m -= last
        out.pop()
    a, b = out[-2], out[-1]
    share = max(0.0, 1.0 - by_m / max(_metres(*a, *b), 0.1))
    out[-1] = (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)
    return out


@dataclass
class Follower:
    """Where one is along its path (lat/lon points), and how fast it's going."""

    points: list[tuple[float, float]]
    index: int = 0  # the point it's heading for
    gs_kt: float = 20.0
    exit_index: int = 1  # the point where it leaves the runway: until then it's still slowing on it
    done: bool = False
    spot: int | None = None  # the stand at the end
    headings: list[float] = field(default_factory=list)
    smooth: bool = True  # its corners rounded (``rounded``); a push back isn't
    last_hdg: float | None = None  # the way its nose pointed a second ago
    turn_dps: float = 0.0  # how fast it's turning now (the bridge carries the turn on between two steps)
    wheelbase_m: float = WHEELBASE_M
    steer_deg: float = 0.0  # its nose wheel, right positive
    nose_m: float = 0.0  # out to a runway's hold line: its nose stops there, this far ahead of where it's placed by
    hold_at: int | None = None  # stopped at this point of its path, not a metre past it (a hold line), until cleared

    @property
    def top_kt(self) -> float:
        """Its taxi speed on the straight."""
        return TAXI_KT if self.wheelbase_m > SMALL_WHEELBASE_M else TAXI_SMALL_KT  # (a light one is given 8 m)

    def __post_init__(self) -> None:
        if self.smooth and len(self.points) > 2:
            keep = max(self.exit_index, 0) + 1  # up to where it leaves the runway, as it was given
            self.points = self.points[:keep] + rounded(self.points[keep - 1:], TURN_RADIUS_M)[1:]
        if self.nose_m > 0 and self.spot is None:
            self.points = _short_of_end(self.points, self.nose_m)

    def step(self, lat: float, lon: float, dt: float = 1.0, *, limit_kt: float | None = None,
             hdg: float | None = None) -> tuple[float, float, float, float]:
        """A second on: (lat, lon, heading, speed). ``limit_kt``: no faster than this (one ahead in line, the user in
        the way: 0 to stop), braked down to it. ``hdg``: the way its nose points, when it's just starting out."""
        self._passed(lat, lon)
        if self.index >= len(self.points):  # there (on its last point)
            self.done, self.turn_dps, self.gs_kt = True, 0.0, 0.0
            last = self.last_hdg if self.last_hdg is not None else (
                _bearing(self.points[-2], self.points[-1]) if len(self.points) > 1 else (hdg or 0.0))
            return self.points[-1][0], self.points[-1][1], last, 0.0
        target = self.points[self.index]
        ahead = _metres(lat, lon, *target)
        rest = ahead + sum(_metres(*a, *b) for a, b in zip(self.points[self.index:], self.points[self.index + 1:]))
        want = self.top_kt
        if self.index <= self.exit_index:
            # Still on the runway: braking to make the exit at its speed (v^2 = v_exit^2 + 2ad), then the turn off
            to_exit = ahead + sum(_metres(*a, *b) for a, b in zip(self.points[self.index:self.exit_index],
                                                                  self.points[self.index + 1:self.exit_index + 1]))
            fits = math.sqrt((EXIT_KT * 0.5144) ** 2 + 2 * ROLLOUT_DECEL_MS2 * to_exit) / 0.5144
            want = max(TURN_KT, min(self.gs_kt, fits))
            if to_exit < LOOK_AHEAD_M:  # and the turn off, at the speed it's taken at (a sharp one slowly)
                want = min(want, max(MIN_TURN_KT, self._turn_limit_kt((lat, lon))))
        else:
            want = min(want, self._turn_limit_kt((lat, lon)))
        if rest < NEAR_STAND_M * 3:  # easing in to the end of the line: slowing all the way, not a crawl from 80 m
            want = min(want, math.sqrt((STAND_KT * 0.5144) ** 2 + 2 * 0.4 * max(rest - 10.0, 0.0)) / 0.5144)
        heading = self.last_hdg if self.last_hdg is not None else hdg if hdg is not None else _bearing((lat, lon), target)
        look = max(LOOK_MIN_M, min(LOOK_MAX_M, LOOK_S * self.gs_kt * 0.5144))
        off_deg = abs((_bearing((lat, lon), self._goal(lat, lon, look)) - heading + 180) % 360 - 180)
        if off_deg > 10.0:  # pointing away from its way (starting off, after the push): round slowly first
            want = min(want, MIN_TURN_KT + (self.top_kt - MIN_TURN_KT) * max(0.0, 1.0 - off_deg / 60.0))
        if abs(self.steer_deg) > 1.0:
            spin = math.radians(MAX_YAW_DPS) * self.wheelbase_m / math.tan(math.radians(abs(self.steer_deg)))
            want = min(want, max(3.0, spin / 0.5144))
        if limit_kt is not None:
            want = min(want, max(0.0, limit_kt))
        if self.hold_at is not None:
            to_line = 0.0 if self.index > self.hold_at else ahead + sum(
                _metres(*a, *b) for a, b in zip(self.points[self.index:self.hold_at],
                                                self.points[self.index + 1:self.hold_at + 1]))
            want = min(want, math.sqrt(2 * TAXI_DECEL_MS2 * max(to_line - 1.0, 0.0)) / 0.5144)
            if to_line < 1.5:
                self.gs_kt = want = 0.0
        braking = 3.0 if self.index <= self.exit_index else BRAKE_KT_S
        self.gs_kt += max(-braking * dt, min(ACCEL_KT_S * dt, want - self.gs_kt))
        v = self.gs_kt * 0.5144
        if v <= 0.0:
            self.turn_dps, self.last_hdg = 0.0, heading
            return lat, lon, heading, self.gs_kt
        if rest <= v * dt + 0.5:  # there this second
            self.index, self.done, self.turn_dps, self.gs_kt = len(self.points), True, 0.0, 0.0
            self.last_hdg = heading
            end = self.points[-1]
            return end[0], end[1], heading, 0.0
        h = dt / SUBSTEPS
        look = max(LOOK_MIN_M, min(LOOK_MAX_M, LOOK_S * v))
        most = min(MAX_STEER_DEG, math.degrees(math.atan(STEER_LATERAL_MS2 / (v * v) * self.wheelbase_m)),
                   math.degrees(math.atan(math.radians(MAX_YAW_DPS) * self.wheelbase_m / v)))
        for _ in range(SUBSTEPS):
            goal = self._goal(lat, lon, look)
            off = math.radians((_bearing((lat, lon), goal) - heading + 180) % 360 - 180)
            if abs(off) > math.pi / 2:  # behind it: round on full lock (straight on, it never turned at all)
                curve = math.copysign(1e3, off or 1.0)
            else:
                curve = 2 * math.sin(off) / max(_metres(lat, lon, *goal), 1.0)  # pure pursuit: the arc that meets it
            wanted = max(-most, min(most, math.degrees(math.atan(curve * self.wheelbase_m))))
            self.steer_deg += max(-STEER_DPS * h, min(STEER_DPS * h, wanted - self.steer_deg))
            yaw = math.degrees(v * math.tan(math.radians(self.steer_deg)) / self.wheelbase_m)
            heading = (heading + yaw * h) % 360
            lat, lon = _toward((lat, lon), heading, v * h)
            self._passed(lat, lon, heading, v)
            if self.index >= len(self.points):
                self.done, self.turn_dps, self.last_hdg, self.gs_kt = True, 0.0, heading, 0.0
                return self.points[-1][0], self.points[-1][1], heading, 0.0
        self.turn_dps = math.degrees(v * math.tan(math.radians(self.steer_deg)) / self.wheelbase_m)
        self.last_hdg = heading
        return lat, lon, heading, self.gs_kt

    def _passed(self, lat: float, lon: float, heading: float | None = None, v: float = 0.0) -> None:
        """On past the points behind it: one close by, one it's gone beyond along its leg, or one inside its turning
        circle, which it can't reach without backing up (it went round and round it)."""
        if heading is not None:
            spin = math.radians(MAX_YAW_DPS)
            radius = max(self.wheelbase_m / math.tan(math.radians(MAX_STEER_DEG)), max(v, 1.0) / spin)
            u = math.radians(heading)
        while self.index < len(self.points):
            b = self.points[self.index]
            if _metres(lat, lon, *b) < CAPTURE_M:
                self.index += 1
                continue
            if self.index > 0 and _along(self.points[self.index - 1], b, (lat, lon)) >= 1.0:
                self.index += 1
                continue
            if heading is not None and self.index < len(self.points) - 1:
                dy = (b[0] - lat) * 111_320.0
                dx = (b[1] - lon) * 111_320.0 * math.cos(math.radians(lat))
                ahead, right = dx * math.sin(u) + dy * math.cos(u), dx * math.cos(u) - dy * math.sin(u)
                if min(math.hypot(right - radius, ahead), math.hypot(right + radius, ahead)) < radius * 0.95:
                    self.index += 1
                    continue
            break

    def _goal(self, lat: float, lon: float, look: float) -> tuple[float, float]:
        """The point of its path ``look`` metres on from where it is (from its foot on the leg it's on)."""
        i = self.index
        if i > 0:
            a, b = self.points[i - 1], self.points[i]
            u = max(0.0, min(1.0, _along(a, b, (lat, lon))))
            here = (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u)
        else:
            here = (lat, lon)
        left = look
        while i < len(self.points):
            leg = _metres(*here, *self.points[i])
            if leg >= left and leg > 0:
                k = left / leg
                return here[0] + (self.points[i][0] - here[0]) * k, here[1] + (self.points[i][1] - here[1]) * k
            left -= leg
            here = self.points[i]
            i += 1
        return self.points[-1]

    def _turn_limit_kt(self, here: tuple[float, float]) -> float:
        """The fastest it can go now and still make every turn in the next ``LOOK_AHEAD_M`` at the speed its radius
        allows, braking at ``TAXI_DECEL_MS2``. The path is looked at a few metres at a time: a tight corner rounded
        into points less than a metre apart is still a tight corner (a turn back of 160 degrees taken at 15 knots)."""
        pts = [here]
        gone = 0.0
        for p in self.points[self.index:]:
            leg = _metres(*pts[-1], *p)
            if leg < TURN_SAMPLE_M:
                continue
            pts.append(p)
            gone += leg
            if gone > LOOK_AHEAD_M:
                break
        best = self.top_kt * 0.5144
        gone = 0.0
        for i in range(1, len(pts) - 1):
            leg_in, leg_out = _metres(*pts[i - 1], *pts[i]), _metres(*pts[i], *pts[i + 1])
            gone += leg_in
            angle = math.radians(abs((_bearing(pts[i], pts[i + 1]) - _bearing(pts[i - 1], pts[i]) + 180) % 360 - 180))
            if angle < math.radians(3):
                continue
            radius = min(leg_in, leg_out) / angle  # a corner of the rounded path: its arc's radius
            v_turn = max(MIN_TURN_KT * 0.5144, math.sqrt(LATERAL_MS2 * radius))
            best = min(best, math.sqrt(v_turn ** 2 + 2 * TAXI_DECEL_MS2 * max(gone - leg_in, 0.0)))
        return best / 0.5144

    def _turning_ahead(self, here: tuple[float, float]) -> float:
        """How much the path turns in the next ``TURN_LOOK_M``, degrees."""
        total, gone, prev = 0.0, 0.0, None
        a = here
        for b in self.points[self.index:]:
            leg = _metres(*a, *b)
            if leg > 0.5:
                hdg = _bearing(a, b)
                if prev is not None:
                    total += abs((hdg - prev + 180) % 360 - 180)
                prev = hdg
            gone += leg
            if gone > TURN_LOOK_M:
                break
            a = b
        return total

    def _turn_at(self, i: int) -> float:
        if i <= 0 or i + 1 >= len(self.points):
            return 0.0
        a, b = _bearing(self.points[i - 1], self.points[i]), _bearing(self.points[i], self.points[i + 1])
        return abs((b - a + 180) % 360 - 180)


def rounded(points: list[tuple[float, float]], radius_m: float) -> list[tuple[float, float]]:
    """The path with each corner turned as a curve of ``radius_m`` (less where the legs either side are too short for
    it), a point every ``ARC_STEP_DEG`` of the turn. The ends stay where they are."""
    if len(points) < 3:
        return list(points)
    out = [points[0]]
    for i in range(1, len(points) - 1):
        a, b, c = out[-1], points[i], points[i + 1]
        h1, h2 = _bearing(a, b), _bearing(b, c)
        turn = (h2 - h1 + 180) % 360 - 180
        la, lc = _metres(*a, *b), _metres(*b, *c)
        if abs(turn) < 5.0 or la < 1.0 or lc < 1.0:
            out.append(b)
            continue
        half = math.radians(abs(turn) / 2)
        cut = min(radius_m * math.tan(half), la * 0.5, lc * 0.5)  # how far before and after the node the curve runs
        r = cut / math.tan(half)
        start = _toward(b, h1 + 180, cut)
        out.append(start)
        steps = max(1, int(abs(turn) // ARC_STEP_DEG))
        side = 1.0 if turn > 0 else -1.0
        centre = _toward(start, h1 + 90 * side, r)
        for k in range(1, steps):
            hdg = h1 + turn * k / steps
            out.append(_toward(centre, hdg - 90 * side, r))
        out.append(_toward(b, h2, cut))
    out.append(points[-1])
    return out


def _toward(p: tuple[float, float], bearing: float, metres: float) -> tuple[float, float]:
    b = math.radians(bearing)
    lat = p[0] + metres * math.cos(b) / 111_320.0
    lon = p[1] + metres * math.sin(b) / (111_320.0 * math.cos(math.radians(p[0])))
    return lat, lon


SNUG_M = 2.0  # stands this much bigger than the smallest are as snug


def free_stand(geo: AirportGeometry, taken: Iterable[tuple[float, float]], span_m: float, near: list[tuple[float, float]],
               seed: str, *, ga: bool = False, gate_like: frozenset[int] | None = None, snug: bool = False) -> int | None:
    """A free gate the wings fit (by the room around it: ``AirportGeometry.stand_radii``), near ``near`` (the airline's
    own aircraft) when there are any, else any. ``ga``: a light aircraft or a business jet: a GA ramp's spot, never a
    gate (a Citation at a jetway). ``gate_like``: the spots that are gates whatever the scenery types them. ``snug``: the smallest
    of them it fits (a Dash 8, which takes no jetway: not on a 777's gate)."""
    taken = list(taken)
    radii = geo.stand_radii

    def is_gate(p) -> bool:
        return p.kind.startswith("gate") or (gate_like is not None and p.index in gate_like)

    def wanted(p) -> bool:
        return p.kind.startswith("ramp_ga") and not is_gate(p) if ga else is_gate(p)

    if span_m > 0 and not any(fits_stand(r, span_m) for p, r in zip(geo.airport.parking, radii) if wanted(p)):
        # The scenery has no gate that big (Bogotá's 787s and A350s, its biggest 23 m): the ones with the room for it.
        radii = tuple(max(r, room) for r, room in zip(radii, geo.stand_rooms))
    stands, sizes = [], {}
    for p, radius in zip(geo.airport.parking, radii):
        if not wanted(p) or not fits_stand(radius, span_m):
            continue
        xy = geo.xy(p.lat, p.lon)
        if any(math.dist(xy, geo.xy(a, b)) < max(p.radius_m, 15.0) for a, b in taken):
            continue
        stands.append(p)
        sizes[p.index] = radius
    if not stands:
        return None
    if snug:
        smallest = min(sizes.values())
        stands = [p for p in stands if sizes[p.index] <= smallest + SNUG_M]
    if near:
        points = [geo.xy(a, b) for a, b in near]
        stands.sort(key=lambda p: min(math.dist(geo.xy(p.lat, p.lon), q) for q in points))
        stands = stands[:6]
    return random.Random(zlib.crc32(seed.encode())).choice(stands).index


def taxi_in_path(geo: AirportGeometry, graph: TaxiGraph, lat: float, lon: float, heading: float,
                 spot: int) -> tuple[list[tuple[float, float]], int] | None:
    """From an aircraft rolling out on a runway to parking spot ``spot``: down the runway to the first taxiway off it
    far enough ahead, off, and along the taxiways to the stand. The points (lat, lon) and the index of the one where
    it leaves the runway; None when there's no way there."""
    here = geo.xy(lat, lon)
    hx, hy = math.sin(math.radians(heading)), math.cos(math.radians(heading))
    exits = []
    for node, edges in graph.edges.items():
        if node[0] != "point" or not _on_runway(graph, node):
            continue
        nx, ny = graph.positions[node]
        along = (nx - here[0]) * hx + (ny - here[1]) * hy
        across = abs((nx - here[0]) * hy - (ny - here[1]) * hx)
        if not EXIT_MIN_M <= along <= EXIT_MAX_M or across > 60.0:
            continue
        for edge in edges:
            if edge.runway or _on_runway(graph, edge.to):
                continue
            (ax, ay), (bx, by) = graph.positions[node], graph.positions[edge.to]
            out_heading = math.degrees(math.atan2(bx - ax, by - ay)) % 360
            back = abs((out_heading - heading + 180) % 360 - 180) > EXIT_BACK_DEG
            exits.append((back, along, node, edge.to, out_heading))
    # Forward or across, never back the way it came (a turn of 162 degrees in 20 m, swung round on the spot). And off
    # it for good: Heathrow's A9W has two arms onto 27R, and the way in went off by the one, round, and back onto the
    # runway by the other to leave it at the next exit, every arrival of them, with the next (the user) on short final.
    mine = next((r for r in geo.runways if r.contains(here, 10.0)), None)
    back_on = None
    for _, _, on, off, out_heading in sorted(exits):
        route = graph.route(off, {("parking", spot)}, heading=out_heading)
        if route is None:
            continue
        xy = [graph.positions[on], *(graph.positions[n] for n in route.nodes)]
        points = [(lat, lon)] + [geo.frame.to_latlon(x, y) for x, y in xy]
        if mine is not None and any(mine.contains(q) for q in xy[1:]):
            back_on = back_on or points
            continue
        return points, 1
    return (back_on, 1) if back_on is not None else None


def _on_runway(graph: TaxiGraph, node) -> bool:
    return any(r.contains(graph.positions[node]) for r in graph.geometry.runways)


def _metres(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat2 - lat1) * 111_320.0
    dx = (lon2 - lon1) * 111_320.0 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def _along(a: tuple[float, float], b: tuple[float, float], p: tuple[float, float]) -> float:
    """How far along the leg a to b the point p's foot is: 0 at a, 1 at b."""
    c = math.cos(math.radians(a[0]))
    bx, by = (b[1] - a[1]) * c, b[0] - a[0]
    px, py = (p[1] - a[1]) * c, p[0] - a[0]
    n = bx * bx + by * by
    return (px * bx + py * by) / n if n > 0 else 1.0


def _bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    dy = (b[0] - a[0]) * 111_320.0
    dx = (b[1] - a[1]) * 111_320.0 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.degrees(math.atan2(dx, dy)) % 360
