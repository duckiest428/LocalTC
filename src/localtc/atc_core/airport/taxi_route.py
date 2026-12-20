"""Taxi routing over the airport's taxi path graph."""

import contextlib
import heapq
import itertools
import math
import re
from dataclasses import dataclass, replace

from localtc.atc_core.airport.aircraft_size import taxiway_width_m
from localtc.atc_core.airport.geometry import AirportGeometry, RunwayEndGeometry

ROUTABLE = {"taxi", "path", "runway", "parking"}
VEHICLE_ROADS = {"vehicle", "road"}  # the service roads, for the ground vehicles' graph (``TaxiGraph(vehicles=True)``)
VEHICLE_ON_TAXIWAY = 6.0  # what a stretch of the aircraft's taxiways costs a vehicle: its own roads first
RUNWAY_EDGE_PENALTY = 4.0  # prefer taxiways over rolling along runways
ENTRY_NEARER_M = 300.0  # a way onto the runway with no hold line, this much nearer its threshold than the nearest hold line
ENTRY_OFF_M = 60.0  # ... a point this close to the runway's edge, with a way onto it
FULL_LENGTH_SLACK_M = 150.0  # hold points this much further from the threshold still give a full-length departure

Node = tuple[str, int]  # ("point", index) or ("parking", index)


@dataclass(frozen=True)
class TaxiRoute:
    taxiways: tuple[str, ...]  # compressed names, e.g. ("C", "A", "A1")
    crossings: tuple[str, ...]  # runways crossed on the way (idents)
    hold_short: str | None  # runway to hold short of at the end
    length_m: float
    nodes: tuple[Node, ...]
    hold_point: str = ""  # the taxiway the hold-short point is on ("D", "C7"), "" when it has no name

    @property
    def via(self) -> str:
        return ", ".join(self.taxiways)


@dataclass(frozen=True)
class _Edge:
    to: Node
    cost: float
    length: float
    name: str
    runway: str


TURN_AROUND_M = 1500.0  # what starting behind the aircraft costs: a long way round is better than a U-turn
SHARP_TURN_DEG = 120.0  # a turn sharper than this from one stretch onto the next: as good as a U-turn (it costs one)
START_FREE_M = 100.0  # the way it faces unknown: turns this near the start aren't counted
TURN_MEASURE_M = 3.0  # a stretch shorter than this (a join's stub) keeps the way it was facing
CLOSED_PENALTY = 100.0  # a closed taxiway (the ATIS's notice) is used only where there's no other way
# Another taxiway's name to read back is worth this many metres more: Madrid's route out was 20 taxiways, the shortest by a
# little ("minimize having taxipath turns so that readbacks are shorter and it's less complicated").
NAME_CHANGE_M = 150.0
AGAINST_FLOW = 4.0  # a stretch somebody's taxiing down the other way: its length this many times over, on top
FLOW_CELL_M = 10.0  # ... looked for this near
AVOID_PENALTY_M = 3000.0  # a stretch passing the place to keep clear of (``avoiding``): a long way round is better
ISLAND_JOIN_M = 400.0  # a stand's lane the scenery left unjoined: joined to the nearest taxiway this far off at most


class TaxiGraph:
    def __init__(self, geometry: AirportGeometry, *, closed: frozenset[str] = frozenset(), wingspan_m: float = 0.0,
                 closed_paths: frozenset[int] = frozenset(), vehicles: bool = False,
                 runway_penalty: float = RUNWAY_EDGE_PENALTY, turn_cost_m: float = TURN_AROUND_M,
                 name_change_m: float = NAME_CHANGE_M) -> None:
        """``closed``: taxiways closed along their length; ``closed_paths``: the pieces of one closed between two
        points (``closures.closed_paths``); ``runway_penalty``: what rolling along a runway costs, a taxiway's times this
        (LocalTC's own traffic: as good as never, an Air China rolled 2 km down Madrid's 14R going round another);
        ``turn_cost_m``: what a turn round on a taxiway costs (the traffic's: as good as never); ``name_change_m``: what
        going from one taxiway onto another costs, so a route keeps to a few of them where it can."""
        self.geometry = geometry
        self.name_change_m = name_change_m
        self.turn_cost_m = turn_cost_m
        airport = geometry.airport
        self.positions: dict[Node, tuple[float, float]] = {
            ("point", p.index): geometry.xy(p.lat, p.lon) for p in airport.taxi_points
        }
        self.positions.update({("parking", s.index): geometry.xy(s.lat, s.lon) for s in airport.parking})
        self.edges: dict[Node, list[_Edge]] = {node: [] for node in self.positions}
        need_m = taxiway_width_m(wingspan_m)  # the width its wings need (Haneda's lanes had an A350 hitting things)
        for index, path in enumerate(airport.taxi_paths):
            if path.kind not in ROUTABLE and not (vehicles and path.kind in VEHICLE_ROADS):
                continue
            a: Node = ("point", path.start)
            b: Node = ("parking", path.end) if path.kind == "parking" else ("point", path.end)
            if a not in self.positions or b not in self.positions:
                continue
            length = math.dist(self.positions[a], self.positions[b])
            # (An unnamed lane costs more than a named taxiway: Montreal's route to 06R was 99 unnamed scenery lanes, and
            # ground could only say "taxi to the runway".)
            unnamed = UNNAMED_PENALTY if path.kind == "path" and not path.name else 1.0
            cost = length * unnamed * (runway_penalty if path.kind == "runway" else 1.0) * (
                CLOSED_PENALTY if path.name and path.name in closed or index in closed_paths else 1.0) * _narrow(path, need_m)
            if vehicles and path.kind in ("taxi", "path", "runway"):
                cost *= VEHICLE_ON_TAXIWAY  # (a vehicle on the aircraft's taxiways only where its roads don't go)
            runway = path.runway if path.kind == "runway" else ""
            name = sayable(path.name)
            self.edges[a].append(_Edge(b, cost, length, name, runway))
            self.edges[b].append(_Edge(a, cost, length, name, runway))
        if not vehicles:
            self._join_islands()
        self._hold_short_runway = {("point", h.point.index): h.runway for h in geometry.hold_shorts}
        # What routes keep clear of meanwhile (``avoiding``): each with its points, how near, and what passing one costs
        self._flow: tuple[dict[tuple[int, int], list[float]], float] | None = None  # the others' ways (``flowing``)
        self._avoid: list[tuple[list[tuple[float, float]], float, float, tuple[float, float, float, float]]] = []

    def _join_islands(self) -> None:
        """A stand whose lane the scenery left short of the taxiways, joined to the nearest of them: Calgary's gate 74
        leads to a point 29 m off the taxilane with no path between, so no route out of it was ever found ("no taxi
        instructions??"). Half the airports here have a stand or two like that."""
        left = {n for n, edges in self.edges.items() if edges}
        groups: list[set[Node]] = []
        while left:
            group, queue = set(), [left.pop()]
            while queue:
                node = queue.pop()
                if node not in group:
                    group.add(node)
                    queue += [e.to for e in self.edges[node] if e.to not in group]
            left -= group
            groups.append(group)
        if len(groups) < 2:
            return
        groups.sort(key=lambda g: (-len(g), min(g)))
        network = [(a, e) for a in sorted(groups[0]) for e in self.edges[a]
                   if a < e.to and not e.runway and a[0] == e.to[0] == "point"]
        fresh = max((n[1] for n in self.positions if n[0] == "point"), default=0) + 1
        for group in groups[1:]:
            stands = [n for n in group if n[0] == "parking"]
            if not stands:
                continue
            # From the lane's loose end (the stand itself only when there's no lane)
            ends = [n for n in sorted(group) if n[0] == "point" and not self._on_runway(n)] or stands
            best = None
            for node in ends:
                px, py = self.positions[node]
                for a, edge in network:
                    (ax, ay), (bx, by) = self.positions[a], self.positions[edge.to]
                    if min(ax, bx) - px > ISLAND_JOIN_M or px - max(ax, bx) > ISLAND_JOIN_M \
                            or min(ay, by) - py > ISLAND_JOIN_M or py - max(ay, by) > ISLAND_JOIN_M:
                        continue
                    dx, dy = bx - ax, by - ay
                    f = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
                    at = (ax + dx * f, ay + dy * f)
                    d = math.dist((px, py), at)
                    if d <= ISLAND_JOIN_M and (best is None or d < best[0]) and not self._crosses_runway((px, py), at):
                        best = (d, node, a, edge, at)
            if best is None:
                continue
            d, node, a, edge, at = best
            near = min((a, edge.to), key=lambda n: math.dist(self.positions[n], at))
            if math.dist(self.positions[near], at) < TURN_MEASURE_M:
                joint = near
            else:  # part way along the taxiway: a point of its own there
                joint = ("point", fresh)
                fresh += 1
                self.positions[joint] = at
                self.edges[joint] = []
                for end in (a, edge.to):
                    part = math.dist(self.positions[end], at)
                    share = part / edge.length if edge.length else 0.0
                    self._link(joint, end, edge.cost * share, part, edge.name)
            self._link(node, joint, d * UNNAMED_PENALTY, d, "")

    def _link(self, a: Node, b: Node, cost: float, length: float, name: str) -> None:
        self.edges[a].append(_Edge(b, cost, length, name, ""))
        self.edges[b].append(_Edge(a, cost, length, name, ""))

    def _crosses_runway(self, a: tuple[float, float], b: tuple[float, float]) -> bool:
        steps = max(1, int(math.dist(a, b) // 10))
        return any(r.contains((a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps))
                   for k in range(steps + 1) for r in self.geometry.runways)

    @contextlib.contextmanager
    def avoiding(self, xy, radius_m: float, *, penalty_m: float = AVOID_PENALTY_M):
        """Routes planned meanwhile keep clear of ``xy`` (an aircraft standing in the way), or of each of a list of
        points (the user's own cleared route, sampled along it), where there's another way: each stretch passing one
        costs ``penalty_m`` more. One inside another: clear of both."""
        points = [tuple(xy)] if xy and isinstance(xy[0], (int, float)) else [tuple(p) for p in xy]
        if not points:
            yield self
            return
        box = (min(p[0] for p in points) - radius_m, min(p[1] for p in points) - radius_m,
               max(p[0] for p in points) + radius_m, max(p[1] for p in points) + radius_m)
        before, self._avoid = self._avoid, [*self._avoid, (points, radius_m, penalty_m, box)]
        try:
            yield self
        finally:
            self._avoid = before

    @contextlib.contextmanager
    def flowing(self, ways: list[list[tuple[float, float]]], *, times: float = AGAINST_FLOW):
        """Routes planned meanwhile go with the others, not against them: each of ``ways`` (points in local metres) is
        somebody's taxi route, and a stretch of one taken the other way costs ``times`` its length more. An airport's
        taxiways run one way each, as its ground controllers have them; planned by length alone, Madrid's arrivals and
        departures met nose to nose on the same ones."""
        cells: dict[tuple[int, int], list[float]] = {}
        for way in ways:
            for (ax, ay), (bx, by) in itertools.pairwise(way):
                far = math.hypot(bx - ax, by - ay)
                if far < 0.5:
                    continue
                heading = math.degrees(math.atan2(bx - ax, by - ay)) % 360
                n = max(1, int(far // FLOW_CELL_M))
                for k in range(n + 1):
                    key = (int((ax + (bx - ax) * k / n) // FLOW_CELL_M), int((ay + (by - ay) * k / n) // FLOW_CELL_M))
                    cells.setdefault(key, []).append(heading)
        before, self._flow = self._flow, (cells, times) if cells else None
        try:
            yield self
        finally:
            self._flow = before

    def _against_cost(self, a: Node, b: Node) -> float:
        """What the stretch from ``a`` to ``b`` costs more for going against the others' (``flowing``)."""
        cells, times = self._flow
        (ax, ay), (bx, by) = self.positions[a], self.positions[b]
        far = math.hypot(bx - ax, by - ay)
        if far < 0.5:
            return 0.0
        heading = math.degrees(math.atan2(bx - ax, by - ay)) % 360
        n = max(1, int(far // (2 * FLOW_CELL_M)))
        against = 0
        for k in range(n):
            x, y = ax + (bx - ax) * (k + 0.5) / n, ay + (by - ay) * (k + 0.5) / n
            cx, cy = int(x // FLOW_CELL_M), int(y // FLOW_CELL_M)
            against += any(abs((h - heading + 540) % 360 - 180) > 135.0
                           for ix in (-1, 0, 1) for iy in (-1, 0, 1) for h in cells.get((cx + ix, cy + iy), ()))
        return far * against / n * times

    def _avoided_cost(self, a: Node, b: Node) -> float:
        """What the stretch from ``a`` to ``b`` costs more for passing what's to be kept clear of."""
        (ax, ay), (bx, by) = self.positions[a], self.positions[b]
        dx, dy = bx - ax, by - ay
        more = 0.0
        for points, r, penalty_m, (x0, y0, x1, y1) in self._avoid:
            if max(ax, bx) < x0 or min(ax, bx) > x1 or max(ay, by) < y0 or min(ay, by) > y1:
                continue
            for px, py in points:
                f = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
                if math.dist((ax + dx * f, ay + dy * f), (px, py)) < r:
                    more += penalty_m
                    break
        return more

    def nearest_node(self, lat: float, lon: float, *, kinds: tuple[str, ...] = ("point",)) -> Node | None:
        xy = self.geometry.xy(lat, lon)
        candidates = [
            n for n in self.positions
            if n[0] in kinds and self.edges[n] and not self._on_runway(n)
        ]
        return min(candidates, key=lambda n: math.dist(self.positions[n], xy), default=None)

    def _on_runway(self, node: Node) -> bool:
        known = self.__dict__.setdefault("_runway_nodes", {})
        if (on := known.get(node)) is None:
            on = known[node] = any(r.contains(self.positions[node]) for r in self.geometry.runways)
        return on

    def shortest_path(self, start: Node, goals: set[Node], *, heading: float | None = None
                      ) -> list[tuple[Node, _Edge | None]] | None:
        """``heading``: the way the aircraft faces at ``start``; the first stretch taken back the other way costs a
        turn-around (Haneda's taxi in began on T9, behind the aircraft: a U-turn on a taxiway). Along the way, a turn
        sharper than ``SHARP_TURN_DEG`` from one stretch onto the next costs as much: Lisbon's way in turned 173 degrees
        off H1 onto U ("right on uniform is an illegal turn"). Each place is reached by a way in, the turn onto the next
        stretch measured from it."""
        State = tuple[Node, Node | None]
        first: State = (start, None)
        dist: dict[State, float] = {first: 0.0}
        prev: dict[State, tuple[State, _Edge]] = {}
        came: dict[State, float | None] = {first: heading}  # the way it's facing there (None: any)
        on: dict[State, str] = {first: ""}  # the taxiway it's been on (its root: "G1" is "G", said as one)
        queue: list[tuple[float, int, State]] = [(0.0, 0, first)]
        counter = 0
        while queue:
            d, _, state = heapq.heappop(queue)
            node = state[0]
            if node in goals:
                steps: list[tuple[Node, _Edge | None]] = [(node, None)]
                while state in prev:
                    state, edge = prev[state]
                    steps.append((state[0], edge))
                steps.reverse()  # each step carries the edge used to leave it
                return steps
            if d > dist.get(state, math.inf):
                continue
            facing = came[state]
            for edge in self.edges.get(node, ()):
                if edge.to == state[1]:
                    continue  # (straight back the way it came)
                nd = d + edge.cost
                if self._avoid:
                    nd += self._avoided_cost(node, edge.to)
                if self._flow is not None:
                    nd += self._against_cost(node, edge.to)
                (ax, ay), (bx, by) = self.positions[node], self.positions[edge.to]
                short = abs(bx - ax) < TURN_MEASURE_M and abs(by - ay) < TURN_MEASURE_M \
                    and math.hypot(bx - ax, by - ay) < TURN_MEASURE_M
                bearing = facing if short else math.degrees(math.atan2(bx - ax, by - ay)) % 360
                # (Where it faces isn't known: near where it starts, a turn is only the way it sets off. Montreal's
                # route began 168 degrees round, 60 m from the aircraft, as it can.)
                near_start = heading is None and math.dist(self.positions[node], self.positions[start]) < START_FREE_M
                if facing is not None and not short and edge.to[0] != "parking" and not near_start:
                    limit = 100.0 if node == start else SHARP_TURN_DEG
                    if abs((bearing - facing + 180) % 360 - 180) > limit:
                        nd += self.turn_cost_m
                name = on[state]
                if edge.name and not edge.runway and (root := _root(edge.name)) != name:
                    nd += self.name_change_m if name else 0.0
                    name = root
                nxt: State = (edge.to, node)
                if nd < dist.get(nxt, math.inf):
                    dist[nxt] = nd
                    prev[nxt] = (state, edge)
                    came[nxt] = bearing
                    on[nxt] = name
                    counter += 1
                    heapq.heappush(queue, (nd, counter, nxt))
        return None

    def _along(self, path: list) -> list[tuple[float, float]]:
        """Points every ~15 m along the route's inner stretch (not the stand it starts from nor the hold line
        it ends at): a straight segment can cross a runway without a node on it."""
        nodes = [node for node, _ in path]
        points: list[tuple[float, float]] = []
        for a, b in itertools.pairwise(nodes):
            (ax, ay), (bx, by) = self.positions[a], self.positions[b]
            steps = max(1, int(((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5 // 15))
            points += [(ax + (bx - ax) * k / steps, ay + (by - ay) * k / steps) for k in range(steps + 1)]
        return points[1:-1]

    def route(self, start: Node, goals: set[Node], *, hold_short: str | None = None,
              heading: float | None = None) -> TaxiRoute | None:
        path = self.shortest_path(start, goals, heading=heading)
        if path is None:
            return None
        edges = [edge for _, edge in path if edge is not None]
        names = _simplified(_named_runs(edges))
        target = self.geometry.end(hold_short).runway if hold_short and self.geometry.end(hold_short) else None
        crossed = [self._hold_short_runway.get(node) for node, _ in path[1:-1]]
        crossed += [
            next((r for r in self.geometry.runways if edge.runway in r.runway.idents), None) for edge in edges if edge.runway
        ]
        # A taxiway laid over a runway without the sim marking it as one (Denver's WB over the end of 16L/34R)
        # is crossed all the same: any point of the route on a runway's surface counts.
        crossed += [r for r in self.geometry.runways if r is not target
                    and any(r.contains(p) for p in self._along(path))]
        crossings: list[str] = []
        points = [self.positions[node] for node, _ in path]
        along_runways = {r.name for edge in edges if edge.runway for r in self.geometry.runways if edge.runway in r.runway.idents}
        for runway in crossed:
            # A runway taxied along is in the way; one passed by (a hold line on the way, a corner clipped) only
            # when the route goes to its far side.
            if runway is not None and runway is not target and runway.name not in crossings                     and (runway.name in along_runways or _both_sides(runway, points)):
                crossings.append(runway.name)
        # The runway being taxied to is crossed too when the route goes over it to reach a taxiway on the
        # far side: San Diego's B to C1 crosses 09/27 at B6/C6 before lining up on it. Passing over its
        # surface on the way, not stopping at its hold line, is what makes it a crossing.
        if target is not None and target.name not in crossings and any(
                target.contains(self.positions[node]) for node, _ in path[1:-1]):
            crossings.append(target.name)
        return TaxiRoute(
            taxiways=tuple(names),
            crossings=tuple(crossings),
            hold_short=hold_short,
            hold_point=edges[-1].name if edges and hold_short else "",
            length_m=round(sum(e.length for e in edges), 1),
            nodes=tuple(node for node, _ in path),
        )

    def departure_route(self, lat: float, lon: float, end: RunwayEndGeometry, *, heading: float | None = None) -> TaxiRoute | None:
        """Route to the full-length hold-short point for a runway end. ``heading``: the way the aircraft faces (a route
        starting back the other way costs a turn-around)."""
        candidates = [h for h in self.geometry.hold_shorts if h.runway is end.runway]
        if not candidates:
            return None
        start = self.nearest_node(lat, lon, kinds=("point", "parking"))
        if start is None:
            return None
        # A correction says which taxiway the holding point is on (Montreal's 06L: C): that one, if it's there.
        wanted = self.geometry.hold_taxiways.get(end.ident)
        on = [h for h in candidates if any(e.name == wanted for e in self.edges.get(("point", h.point.index), ()))] if wanted else []
        if on:
            candidates = on
        # A runway usually has a hold line on each side of its threshold. The one nearest the threshold
        # is not the one to use if reaching it means crossing the runway first: San Diego's C1 is a few
        # metres closer to 27 than B1, and choosing it sent a south-side departure across 09/27 to line
        # up on the runway it had just crossed. Every hold point near the threshold is tried: one this side
        # of the runway wins, and among those the one nearest the threshold, for the full length.
        nearest = min(math.dist(h.xy, end.threshold) for h in candidates)
        near = [h for h in candidates if math.dist(h.xy, end.threshold) <= nearest + FULL_LENGTH_SLACK_M]
        routes = [(r, math.dist(h.xy, end.threshold)) for h in near
                  if (r := self.route(start, {("point", h.point.index)}, hold_short=end.ident, heading=heading))]
        if not routes:
            return None

        def across(route: TaxiRoute) -> bool:
            # Over the departure runway itself on the way to a hold line on its far side: Phoenix's F13 line south of
            # 25R, 7 m nearer the threshold than E's, had the flight from the terminal cross 25R to stop beyond it.
            return any(end.runway.distance_to(self.positions[n]) <= end.runway.half_width
                       for n in route.nodes[:-1] if n in self.positions)

        best, best_d = min(routes, key=lambda rd: (end.runway.name in rd[0].crossings or across(rd[0]), len(rd[0].crossings),
                                                   rd[1], rd[0].length_m))
        # The way onto the runway at its end, where the scenery has no hold line on it: Princess Juliana's A runs to
        # 10's threshold with no hold line, and the only one on that side was D's, 880 m in ("taxi to the middle of the
        # runway?"). Taken when it's that much nearer the threshold, as from this side.
        entries = [(r, d) for node, d in (self._entries(end) if not on else ()) if d + ENTRY_NEARER_M < best_d
                   and (r := self.route(start, {node}, hold_short=end.ident)) is not None and r.taxiways
                   and end.runway.name not in r.crossings and not across(r)]
        if entries:
            entry, _ = min(entries, key=lambda rd: (len(rd[0].crossings), rd[1], rd[0].length_m))
            return replace(entry, hold_point="")  # (its own hold line has no name: "via A", not "at A, via A")
        return best

    def _entries(self, end: RunwayEndGeometry) -> list[tuple[Node, float]]:
        """The points just off ``end``'s runway with a way onto it (its hold lines or not), each with its distance from
        the threshold."""
        out = []
        for node, edges in self.edges.items():
            if node[0] != "point" or node not in self.positions or self._on_runway(node) \
                    or end.runway.distance_to(self.positions[node]) > ENTRY_OFF_M:
                continue
            if any(self._on_runway(e.to) and e.to in self.positions and end.runway.contains(self.positions[e.to], 5.0)
                   for e in edges):
                out.append((node, math.dist(self.positions[node], end.threshold)))
        return out

    def runway_exit(self, lat: float, lon: float, heading_true: float, *, ahead_m: float = 2500.0,
                    toward: tuple[float, float] | None = None, extra_m: float = 1200.0,
                    min_ahead_m: float = 0.0, gs_kt: float = 0.0) -> tuple[str, str] | None:
        """The next taxiway off the runway ahead of an aircraft rolling out: (side, taxiway), "left"/"right" as the
        pilot sees it ("vacate left onto E4"), or None when none is named ahead. ``toward`` (lat, lon): where the
        aircraft goes next (its gate, the terminal): an exit on that side is taken over the very next one, when it's
        not much further down the runway (``extra_m``). Vacating left with every gate to the right only made a long
        taxi back across. ``min_ahead_m``: still rolling, not one it can't slow down for. ``gs_kt``: the speed it's
        rolling at, each exit as far ahead as it takes to slow for that one: a high-speed exit is taken at
        ``FAST_EXIT_KT``, a square one at ``SQUARE_EXIT_KT``. Denver's M4, a high-speed exit 650 m on at 90 knots, was
        passed over for M2 a kilometre further on."""
        here = self.geometry.xy(lat, lon)
        hx, hy = math.sin(math.radians(heading_true)), math.cos(math.radians(heading_true))
        found: list[tuple[float, str, str]] = []
        for node, edges in self.edges.items():
            if node[0] != "point" or not self._on_runway(node):
                continue
            nx, ny = self.positions[node]
            along = (nx - here[0]) * hx + (ny - here[1]) * hy
            if not min_ahead_m <= along <= ahead_m or abs((nx - here[0]) * hy - (ny - here[1]) * hx) > 60.0:
                continue  # behind, too far on, or not on this runway (beside the aircraft's line)
            for edge in edges:
                if edge.runway or not edge.name or self._on_runway(edge.to):
                    continue
                vx, vy = self.positions[edge.to][0] - nx, self.positions[edge.to][1] - ny
                cos = (vx * hx + vy * hy) / (math.hypot(vx, vy) or 1.0)
                if cos < math.cos(math.radians(BACK_EXIT_DEG)) and not 0.0 < gs_kt < SQUARE_EXIT_KT:
                    # Turning back against the landing (the other way's high-speed exit): Fiumicino's AF, 163 degrees
                    # round from 16R at 90 knots, was given beside AG, the high-speed exit off the same point.
                    continue
                if gs_kt:
                    turn_kt = FAST_EXIT_KT if cos > math.cos(math.radians(FAST_EXIT_DEG)) else SQUARE_EXIT_KT
                    v, v_exit = gs_kt * 0.5144, turn_kt * 0.5144
                    if along < max(0.0, v * v - v_exit * v_exit) / (2 * ROLLOUT_DECEL_MS2):
                        continue  # too fast to make this one
                side = "left" if hx * vy - hy * vx > 0 else "right"
                found.append((along, side, edge.name))
        if not found:
            return None
        found.sort()
        first = found[0]
        if toward is not None:
            tx, ty = self.geometry.xy(*toward)
            want = "left" if hx * (ty - here[1]) - hy * (tx - here[0]) > 0 else "right"
            on_side = next((f for f in found if f[1] == want), None)
            if on_side is not None and on_side[0] - first[0] <= extra_m:
                return on_side[1], on_side[2]
        return first[1], first[2]

    def taxiway_at(self, lat: float, lon: float, within_m: float = 60.0) -> str:
        """The named taxiway at ``lat, lon`` (the nearest there, off the runways), "" for none."""
        p = self.geometry.xy(lat, lon)
        best = (within_m, "")
        for node, edges in self.edges.items():
            a = self.positions[node]
            if abs(a[0] - p[0]) > 400 or abs(a[1] - p[1]) > 400:
                continue
            for edge in edges:
                if edge.runway or not edge.name:
                    continue
                b = self.positions[edge.to]
                dx, dy = b[0] - a[0], b[1] - a[1]
                f = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
                best = min(best, (math.dist(p, (a[0] + dx * f, a[1] + dy * f)), edge.name))
        return best[1]

    def parking_route(self, lat: float, lon: float, spot: int | None = None, *, kind: str = "",
                      heading: float | None = None, span_m: float = 0.0) -> TaxiRoute | None:
        """To the nearest parking, or to parking spot ``spot`` (a gate ATC assigned). ``kind``: only spots whose
        kind starts with it ("ramp_ga": a GA flight's), when the airport has any. ``heading``: the way the aircraft
        faces, a route ahead of it preferred to one behind."""
        goals = {n for n in self.positions if n[0] == "parking" and (spot is None or n[1] == spot)}
        if kind and spot is None:
            kinds = {s.index: s.kind for s in self.geometry.airport.parking}
            wanted = {n for n in goals if kinds.get(n[1], "").startswith(kind)}
            goals = wanted or goals
        if span_m and spot is None:
            # Big enough for it: a Citation Latitude's 22 m on a light aircraft's tie-down, the nearest GA spot, wasn't.
            radius = {s.index: s.radius_m for s in self.geometry.airport.parking}
            fits = {n for n in goals if radius.get(n[1], 0.0) * 2 >= span_m * FIT}
            goals = fits or goals
        start = self.nearest_node(lat, lon)
        if start is None or not goals:
            return None
        return self.route(start, goals, heading=heading)


BACK_EXIT_DEG = 100.0  # an exit turning further round than this leads back the way the aircraft came
FAST_EXIT_DEG = 45.0  # an exit leaving the runway at less than this: a high-speed one
FAST_EXIT_KT = 55.0  # ... taken at this speed (one landing at Denver turned off M4 at 54 knots)
SQUARE_EXIT_KT = 15.0  # a square one at this
ROLLOUT_DECEL_MS2 = 2.5  # an airliner slowing for the exit it wants (autobrake medium, or the pedals)


def _both_sides(runway, points: list[tuple[float, float]]) -> bool:
    """The route goes from one side of ``runway`` to the other. One that starts beside it (just vacated) and only
    clips its edge doesn't: "hold short 09L" to an aircraft that had just turned off 27R towards its stand, and
    Haneda's "hold short runway 22" the same."""
    across = [runway.along_across(p)[1] for p in points]
    side = runway.half_width
    return min(across) < -side and max(across) > side


# A taxiway narrower than the aircraft needs: used only where there's no other way (lenient: the sim's widths are
# rough, so a little under is a little dearer, well under a long way round).
NARROW_PENALTY, TOO_NARROW_PENALTY, TOO_NARROW = 2.0, 30.0, 0.65
FIT = 0.9  # a parking spot this much of the wingspan across at least (the scenery's radii are generous)


def _narrow(path, need_m: float) -> float:
    if need_m <= 0 or path.width_m <= 0 or path.kind in ("runway", "parking") or path.width_m >= need_m:
        return 1.0
    return TOO_NARROW_PENALTY if path.width_m < need_m * TOO_NARROW else NARROW_PENALTY


UNNAMED_PENALTY = 3.0  # an unnamed lane's length counts this much more than a named taxiway's
STUB_M = 80.0  # a piece of another taxiway this short between two of the same is that taxiway (a link's stub)


TAXIWAY_NAME = re.compile(r"[A-Z]{1,3}\d{0,3}[A-Z]?")  # "B", "M10", "AZ2", "WI6", "B3A": a taxiway's designator


def sayable(name: str) -> str:
    """A scenery's taxiway name as ground says it ("c7" is "C7", "A-1" is "A1"), or "" when it isn't a taxiway's
    designator: Madrid's apron lanes are "GATE1" to "GATE14", and ground said "via I, GATE4, M10" ("gate4??"). A link is
    one, and said as one: "LINK3" is "LINK 3" (Zurich's, left out of the route to A9, and it's the way there)."""
    name = re.sub(r"^TWY\s*", "", (name or "").upper().replace("-", "").replace(" ", ""))
    if (link := re.fullmatch(r"LINK(\d{1,3}[A-Z]?)", name)) is not None:
        return f"LINK {link.group(1)}"
    return name if TAXIWAY_NAME.fullmatch(name) else ""


NUMBERED = re.compile(r"([A-Z]{1,2})(\d{1,3}[A-Z]?)?")  # "G", "G1", "GE", "A12", "B3A": a letter and its numbers


def _root(name: str) -> str:
    """The taxiway a numbered piece is of, as ``_simplified`` says several together: "G1" is "G"."""
    found = NUMBERED.fullmatch(name.upper())
    return found.group(1) if found else name


def _simplified(names: list[str]) -> list[str]:
    """Numbered pieces of one taxiway one after another said as that taxiway: "G1, G2, G3" is "G" (and "G, G1, G2"
    is "G"), as a controller says it. A link on its own stays: "C3, C, C1" leaves the stand on C3, follows C and
    turns off onto C1."""

    def root(name: str) -> str | None:
        found = NUMBERED.fullmatch(name.upper())
        return found.group(1) if found and found.group(2) else None  # numbered ones only

    out: list[str] = []
    i = 0
    while i < len(names):
        j = i
        while j + 1 < len(names) and root(names[i]) is not None and root(names[j + 1]) == root(names[i]):
            j += 1
        name = root(names[i]) if j > i else names[i]
        if not out or out[-1] != name:
            out.append(name)
        i = j + 1
    return out


def _named_runs(edges) -> list[str]:
    """The taxiways a route follows, in order: each once per stretch. A short piece named for a link between two
    stretches of the same taxiway is that taxiway (Heathrow's "A, A6, A, A5, A, A3, A1" is "A, A1")."""
    runs: list[list] = []  # [name, length]
    for edge in edges:
        if not edge.name:
            continue
        if runs and runs[-1][0] == edge.name:
            runs[-1][1] += edge.length
        else:
            runs.append([edge.name, edge.length])
    i = 1
    while i < len(runs) - 1:
        if runs[i][1] < STUB_M and runs[i - 1][0] == runs[i + 1][0]:
            runs[i - 1][1] += runs[i][1] + runs[i + 1][1]
            del runs[i:i + 2]
        else:
            i += 1
    return [name for name, _ in runs]
