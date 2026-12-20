"""Ground vehicles at the airport the user is on the ground at (``[traffic] ground_vehicles``, off unless turned on):
the sim's own vehicles (an ops car, a follow-me, a tug, a fuel truck, a bus ...) driving between stands on the
taxiways, as many as the airport is big. One whose way crosses a runway stops short of it and asks the tower
("Seattle Tower, Ops 2, request to cross runway 16L"), crosses only once the runway is free (never with the user or
one of LocalTC's aircraft landing or taking off on it: "Ops 2, hold short runway 16L, traffic landing"), and says when
it's off ("Ops 2, runway 16L vacated"). What's said is heard on the tower's frequency, as the other flights' calls
are; the vehicle keeps to its runway rules whether or not anyone hears it.

The titles are MSFS 2024's own (``ASO_...``: every one checked in the sim's list of its ground vehicles); a title the
sim doesn't have is simply never made.
"""

import logging
import math
import random
import zlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from localtc.sim_api import AiTrack, RemoveAiAircraft, SpawnVehicle
from localtc.sim_api.geo import haversine_nm
from localtc.traffic.ground import Follower

if TYPE_CHECKING:  # (the manager imports this module)
    from localtc.traffic.manager import TrafficManager

log = logging.getLogger(__name__)

# (kind, how it's called on the radio, the sim's titles, its share of the fleet)
KINDS = (
    ("ops", "Ops", ("ASO_CarFacillity01_White", "ASO_CarFacillity01_Yellow", "ASO_CarUtility01"), 3),
    ("follow", "Follow Me", ("ASO_Operation_Truck_Yellow",), 1),
    ("maintenance", "Maintenance", ("ASO_TruckUtility01", "ASO_TruckFacility01_White"), 2),
    ("tug", "Tug", ("ASO_Tug01_White", "ASO_Tug02_White", "ASO_Pushback_Blue"), 2),
    ("catering", "Catering", ("ASO_Catering_Truck_01",), 1),
    ("bus", "Bus", ("ASO_Shuttle_01", "ASO_Shuttle_01_Gray"), 1),
    ("fire", "Rescue", ("ASO_Firetruck02",), 1),
)
GATES_PER_VEHICLE = 6  # one for every six gates (stands), at least MIN_VEHICLES ...
MIN_VEHICLES = 2
MAX_VEHICLES = 10  # ... and never more (each is a model the sim draws)
SPAWN_EVERY_S = 4.0  # one at a time
NOT_MADE_S = 30.0  # asked for and not made in this long: the sim won't
STEP_M = 10.0  # the route's points: one every 10 m (where a runway starts and ends is found on them)
RUNWAY_MARGIN_M = 45.0  # held this far off a runway's side: its hold line
WAIT_AT_STAND_S = (45.0, 240.0)  # parked a while at the end of each trip
CALL_WAIT_S = 20.0  # waited this long for the radio (the tower's frequency busy) before going on by the rules alone
BUSY_NM = 4.0  # an aircraft of LocalTC's landing or taking off on the runway within this: the runway's busy
USER_GAP_M = 40.0  # stopped short of the user's aircraft
AIRCRAFT_GAP_M = 90.0  # ... and of any aircraft moving on the ground ahead of it (theirs is the right of way)
WAY_AHEAD_M = 450.0  # the pilot's way looked at this far ahead
ON_WAY_M = 24.0  # this close to it is on it (an airliner's wheels, and the engines outside them)
LEAVES_M = 60.0  # on it, its own route off it again within this: on along that
KEEP_OFF_M = 45.0  # ... about to come onto it this near: waits beside it
ASIDE_M = 42.0  # aside: this far off the taxiway's middle
AIRCRAFT_AVOID_M = 120.0  # a trip planned clear of the user's aircraft and LocalTC's taxiing, where there's a way


def _off(p: tuple[float, float], way: list[tuple[float, float]]) -> float:
    """How far ``p`` is from the line ``way``."""
    best = math.inf
    for (ax, ay), (bx, by) in zip(way, way[1:]):
        dx, dy = bx - ax, by - ay
        f = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
        best = min(best, math.dist(p, (ax + dx * f, ay + dy * f)))
    return best


@dataclass
class Crossing:
    runway: Any  # RunwayGeometry
    hold: int  # the point it stops at
    off: int  # the first point off the runway again
    asked: bool = False
    cleared: bool = False
    asked_t: float = 0.0
    held: bool = False  # told to hold short (or kept short, not heard)
    said_vacated: bool = False


@dataclass
class Vehicle:
    key: str
    kind: str
    telephony: str
    number: int
    title: str
    lat: float
    lon: float
    hdg: float
    request_id: int = 0
    object_id: int | None = None
    follow: Follower | None = None
    crossings: list[Crossing] = field(default_factory=list)
    wait_until: float = 0.0
    stand: int = -1
    asked_t: float = 0.0  # when the sim was asked to make it
    aside: bool = False  # off the taxiway, out of the pilot's way

    @property
    def ident(self) -> str:
        """How it's named to ATC: "VEH:Ops:2" (engine.traffic_call makes "Ops 2" of it)."""
        return f"VEH:{self.telephony}:{self.number}"


class VehicleFleet:
    def __init__(self, manager: "TrafficManager") -> None:
        self.m = manager
        self.icao = ""
        self.vehicles: dict[str, Vehicle] = {}
        self.by_request: dict[int, Vehicle] = {}
        self._spawn_next = 0.0
        self._unmade: set[str] = set()  # titles the sim never made: not asked for again

    # --- the sim's answers --------------------------------------------------------------------------------------

    def on_assigned(self, request_id: int, object_id: int) -> list[Any] | None:
        """A vehicle the sim made (None: not one of these)."""
        v = self.by_request.pop(request_id, None)
        if v is None:
            return None
        if self.vehicles.get(v.key) is not v:
            return [RemoveAiAircraft(object_id=object_id)]  # gone while it was being made
        v.object_id = object_id
        log.info("Vehicles: %s %d (%s) made at %s", v.telephony, v.number, v.title, self.icao)
        return [AiTrack(object_id=object_id, lat=v.lat, lon=v.lon, hdg=v.hdg, gs_kt=0.0, on_ground=True)]

    # --- every second -------------------------------------------------------------------------------------------

    def tick(self, now: float, here: str) -> list[Any]:
        """``here``: the airport the user is on the ground at ("" none: they all go)."""
        out: list[Any] = []
        if here != self.icao:
            out += self.clear()
            self.icao = here
        if not here:
            return out
        geo, graph = self.m._geo(here), self._roads(here)
        if geo is None or graph is None:
            return out
        wanted = self._how_many(geo)
        if len(self.vehicles) < wanted and now >= self._spawn_next:
            self._spawn_next = now + SPAWN_EVERY_S
            out += self._make(geo, now)
        for v in list(self.vehicles.values()):
            if v.object_id is not None:
                out += self._drive(v, geo, graph, now)
            elif now - v.asked_t > NOT_MADE_S:
                # Never made: the sim hasn't that vehicle (its title isn't installed), or refused it there. Said in the
                # log (none showed on the map at Montreal, and nothing said why), and another tried in its place.
                log.info("Vehicles: the sim never made %s (%s) at %s", v.key, v.title, self.icao)
                self.vehicles.pop(v.key, None)
                self.by_request.pop(v.request_id, None)
                self._unmade.add(v.title)
        return out

    def clear(self) -> list[Any]:
        out = [RemoveAiAircraft(object_id=v.object_id) for v in self.vehicles.values() if v.object_id is not None]
        self.vehicles.clear()
        self.by_request.clear()
        return out

    # --- the fleet ----------------------------------------------------------------------------------------------

    @staticmethod
    def _how_many(geo) -> int:
        stands = sum(1 for p in geo.airport.parking if p.kind.startswith(("gate", "ramp")))
        if stands == 0:
            return 0
        return max(MIN_VEHICLES, min(MAX_VEHICLES, round(stands / GATES_PER_VEHICLE)))

    def _make(self, geo, now: float) -> list[Any]:
        # Never made in the user's view once the first lot is in (one appearing on the stand just pushed back from was
        # taken for an aircraft popping up there), nor on the user's own stand.
        stands = [p for p in geo.airport.parking if p.kind.startswith(("gate", "ramp"))
                  and not self.m._pops_in(p.lat, p.lon, now) and not self.m._reserved_at(p.lat, p.lon)]
        if not stands:
            return []
        n = len(self.vehicles)
        rng = random.Random(zlib.crc32(f"{self.icao}:{n}:{self.m.seed}".encode()))
        kind, telephony, titles, _ = rng.choices(KINDS, weights=[k[3] for k in KINDS])[0]
        number = 1 + sum(1 for v in self.vehicles.values() if v.telephony == telephony)
        stand = rng.choice(stands)
        # Beside the stand (its nose clear of where an aircraft stands), facing the way it'll drive off
        side = (stand.heading_true + 90) % 360
        lat = stand.lat + math.cos(math.radians(side)) * (stand.radius_m + 6) / 111_320
        lon = stand.lon + math.sin(math.radians(side)) * (stand.radius_m + 6) / (111_320 * math.cos(math.radians(stand.lat)))
        if self.m.own is not None and haversine_nm(lat, lon, self.m.own.lat, self.m.own.lon) * 1852 < 60:
            return []  # not right by the user
        v = Vehicle(key=f"veh:{self.icao}:{n}:{now:.0f}", kind=kind, telephony=telephony, number=number,
                    title=rng.choice([t for t in titles if t not in self._unmade] or titles), lat=lat, lon=lon, hdg=stand.heading_true, stand=stand.index,
                    wait_until=now + rng.uniform(5.0, 60.0))
        v.request_id, v.asked_t = self.m._request(), now
        self.vehicles[v.key] = v
        self.by_request[v.request_id] = v
        log.info("Vehicles: asking the sim for %s %d (%s) at %s, %d of %d", v.telephony, v.number, v.title, self.icao,
                 len(self.vehicles), self._how_many(geo))
        return [SpawnVehicle(request_id=v.request_id, title=v.title, lat=lat, lon=lon, heading=v.hdg)]

    # --- driving ------------------------------------------------------------------------------------------------

    def _roads(self, icao: str):
        """The vehicles' own graph of the airport: its service roads first, the taxiways only where they don't go (Las
        Vegas: vehicles drove the taxiways the aircraft were using, 869 road stretches unused)."""
        cache = self.__dict__.setdefault("_road_graphs", {})
        if icao not in cache:
            from localtc.atc_core.airport.taxi_route import TaxiGraph

            geo = self.m._geo(icao)
            cache[icao] = TaxiGraph(geo, vehicles=True) if geo is not None else None
        return cache[icao]

    def _trip(self, v: Vehicle, geo, graph, now: float) -> None:
        """Off to another stand, on the taxiways: its runway crossings found along the way."""
        rng = random.Random(zlib.crc32(f"{v.key}:{now:.0f}".encode()))
        # Never the user's own stand, nor the gate ATC gave them: a catering truck drove onto Heathrow's 402 as the
        # flight taxied in to it, and parked where the aircraft was to stop.
        stands = [p.index for p in geo.airport.parking if p.kind.startswith(("gate", "ramp")) and p.index != v.stand
                  and not self.m._reserved_at(p.lat, p.lon)]
        if not stands:
            return
        to = rng.choice(stands)
        start = graph.nearest_node(v.lat, v.lon)
        own = self.m.own
        route = None
        if start is not None and own is not None and own.on_ground:
            # (not across the user's way, nor along the taxi route ground gave them)
            with graph.avoiding(geo.xy(own.lat, own.lon), AIRCRAFT_AVOID_M), self.m._round_users_route(geo, graph):
                route = graph.route(start, {("parking", to)})
        elif start is not None:
            route = graph.route(start, {("parking", to)})
        if route is None or len(route.nodes) < 2:
            v.wait_until = now + 60.0
            return
        xy = [graph.positions[n] for n in route.nodes if n in graph.positions]
        dense: list[tuple[float, float]] = []
        for (ax, ay), (bx, by) in zip(xy, xy[1:]):
            steps = max(1, int(math.dist((ax, ay), (bx, by)) // STEP_M))
            dense += [(ax + (bx - ax) * k / steps, ay + (by - ay) * k / steps) for k in range(steps)]
        dense.append(xy[-1])
        # Beside the stand at the end, not on it where an aircraft stops (as it's made: ``_make``).
        stand = next(p for p in geo.airport.parking if p.index == to)
        centre = geo.xy(stand.lat, stand.lon)
        while len(dense) > 2 and math.dist(dense[-1], centre) < stand.radius_m:
            dense.pop()
        side = math.radians((stand.heading_true + 90) % 360)
        dense.append((centre[0] + math.sin(side) * (stand.radius_m + 6), centre[1] + math.cos(side) * (stand.radius_m + 6)))
        v.crossings = []
        i = 0
        while i < len(dense):
            runway = next((r for r in geo.runways if r.contains(dense[i], RUNWAY_MARGIN_M)), None)
            if runway is None:
                i += 1
                continue
            j = i
            while j < len(dense) and runway.contains(dense[j], RUNWAY_MARGIN_M):
                j += 1
            v.crossings.append(Crossing(runway=runway, hold=max(0, i - 1), off=j))
            i = j
        points = [geo.frame.to_latlon(*p) for p in dense]
        v.follow = Follower([(v.lat, v.lon), *points], gs_kt=0.0, exit_index=-1, smooth=False, wheelbase_m=3.5)
        for c in v.crossings:  # (the vehicle's own position is the path's first point)
            c.hold, c.off = c.hold + 1, c.off + 1
        v.stand = to

    def _drive(self, v: Vehicle, geo, graph, now: float) -> list[Any]:
        out: list[Any] = []
        if v.follow is None or v.follow.done:
            if v.follow is not None and v.follow.done:  # there: a while at the stand
                v.follow, v.aside = None, False
                v.wait_until = now + random.Random(v.key).uniform(*WAIT_AT_STAND_S)
            if now < v.wait_until and not self.m._reserved_at(v.lat, v.lon):
                return out  # (at the gate the user's been given since: off it now)
            self._trip(v, geo, graph, now)
            if v.follow is None:
                return out
        limit: float | None = None
        index = v.follow.index
        v.follow.hold_at = None
        for c in v.crossings:
            if c.cleared or index > c.off:
                if c.cleared and index >= c.off and not c.said_vacated:
                    c.said_vacated = True
                    out += self._call(v, "vehicle_vacated", c.runway, now)
                continue
            v.follow.hold_at = c.hold  # slowing for the line in time, never past it until cleared
            if index >= c.hold - 2:  # at its hold line: not on until it's free and cleared
                out += self._ask(v, c, now)
                if c.cleared:
                    v.follow.hold_at = None
            break
        own = self.m.own
        if own is not None and haversine_nm(v.lat, v.lon, own.lat, own.lon) * 1852 < USER_GAP_M + 30:
            ahead = math.degrees(math.atan2(own.lon - v.lon, own.lat - v.lat)) % 360
            if abs((ahead - v.hdg + 180) % 360 - 180) < 60:
                limit = 0.0  # the user's aircraft in front: waits
        way = self._pilots_way(geo)
        here = geo.xy(v.lat, v.lon)
        if way and _off(here, way) < ON_WAY_M:
            # On the taxiway the pilot's coming down: never stopped there. Off it at once, on along its own way if that
            # leaves it soon, else aside onto the grass. (It "gave way" by standing still where it was, in the middle of
            # Heathrow's taxiway: "ground vehicles can't be in the taxi path".)
            if not self._leaves_soon(v, geo, way) and not v.aside:
                self._pull_aside(v, geo, way)
            limit = None
        elif limit is None and way and not v.aside and (ahead := self._meets(v, geo, way)) is not None and ahead < KEEP_OFF_M:
            limit = 0.0  # about to come onto it: waits beside it till they're by
        elif limit is None and self._aircraft_ahead(v, own):
            limit = 0.0  # an aircraft moving on the ground in front of it, or coming its way: it gives way
        lat, lon, hdg, gs = v.follow.step(v.lat, v.lon, 1.0, limit_kt=limit, hdg=v.hdg)
        v.lat, v.lon, v.hdg = lat, lon, hdg
        out.append(AiTrack(object_id=v.object_id, lat=lat, lon=lon, hdg=hdg, gs_kt=gs, on_ground=True,
                           turn_dps=v.follow.turn_dps, steer_deg=v.follow.steer_deg))
        return out

    def _pilots_way(self, geo) -> list[tuple[float, float]]:
        """Where the pilot's about to taxi (local metres, ``WAY_AHEAD_M`` of it): their cleared route, or with none, the way
        they're rolling. [] standing at the gate, or in the air."""
        own, got = self.m.own, self.m.atc.user_taxi()
        if own is None or not own.on_ground:
            return []
        points = [geo.xy(own.lat, own.lon)]
        if got is not None and got[0] == geo.icao and len(got[1]) >= 2:
            points += [geo.xy(lat, lon) for lat, lon in got[1][1:]]
        elif own.gs_kt >= 2:
            h = math.radians(own.hdg_true)
            points.append((points[0][0] + math.sin(h) * 150.0, points[0][1] + math.cos(h) * 150.0))
        else:
            return []
        out, gone = [points[0]], 0.0
        for a, b in zip(points, points[1:]):
            gone += math.dist(a, b)
            out.append(b)
            if gone >= WAY_AHEAD_M:
                break
        return out

    def _leaves_soon(self, v: Vehicle, geo, way: list[tuple[float, float]]) -> bool:
        """Its own route is off the pilot's way within ``LEAVES_M``."""
        return any(_off(p, way) >= ON_WAY_M for p in self._coming(v, geo, LEAVES_M))

    def _meets(self, v: Vehicle, geo, way: list[tuple[float, float]]) -> float | None:
        """How far on its route comes onto the pilot's way; None within ``WAY_AHEAD_M``."""
        here, gone = geo.xy(v.lat, v.lon), 0.0
        for p in self._coming(v, geo, KEEP_OFF_M + 10.0):
            gone += math.dist(here, p)
            here = p
            if _off(p, way) < ON_WAY_M:
                return gone
        return None

    @staticmethod
    def _coming(v: Vehicle, geo, most_m: float) -> list[tuple[float, float]]:
        out, here, gone = [], geo.xy(v.lat, v.lon), 0.0
        for point in v.follow.points[v.follow.index:]:
            p = geo.xy(*point)
            gone += math.dist(here, p)
            out.append(p)
            here = p
            if gone >= most_m:
                break
        return out

    def _pull_aside(self, v: Vehicle, geo, way: list[tuple[float, float]]) -> None:
        """Off the taxiway onto the grass beside it (not onto a runway), on the side it's nearer to: there till its next trip."""
        x, y = geo.xy(v.lat, v.lon)
        h = math.radians(v.hdg)
        for side in (1, -1):  # right, then left
            path = [(x + math.sin(h) * on + math.cos(h) * off * side, y + math.cos(h) * on - math.sin(h) * off * side)
                    for on, off in ((8.0, 4.0), (16.0, 16.0), (24.0, 30.0), (30.0, ASIDE_M))]
            if _off(path[-1], way) >= ASIDE_M * 0.7 and not any(r.contains(p, 20.0) for p in path for r in geo.runways):
                v.follow = Follower([(v.lat, v.lon), *(geo.frame.to_latlon(*p) for p in path)], gs_kt=v.follow.gs_kt,
                                    exit_index=-1, smooth=False, wheelbase_m=3.5)
                v.crossings, v.aside = [], True
                return

    def _aircraft_ahead(self, v: Vehicle, own) -> bool:
        """An aircraft moving on the ground (the user's, or one of LocalTC's taxiing) within ``AIRCRAFT_GAP_M`` ahead of
        the vehicle: aircraft have the right of way on the taxiways."""
        movers = []
        if own is not None and own.on_ground and own.gs_kt >= 2:
            movers.append((own.lat, own.lon))
        for plane in self.m.planes.values():
            loc = plane.local
            if loc is not None and loc.on_ground and loc.gs_kt >= 2:
                movers.append((loc.lat, loc.lon))
        for lat, lon in movers:
            if haversine_nm(v.lat, v.lon, lat, lon) * 1852 >= AIRCRAFT_GAP_M:
                continue
            bearing = math.degrees(math.atan2((lon - v.lon) * math.cos(math.radians(v.lat)), lat - v.lat)) % 360
            if abs((bearing - v.hdg + 180) % 360 - 180) < 70:
                return True
        return False

    def _ask(self, v: Vehicle, c: Crossing, now: float) -> list[Any]:
        """At the hold line: asked, then cleared when the runway is free (and said so on the tower's frequency, or
        not heard: it waits for the radio a while, then keeps to the rules alone)."""
        if c.cleared:
            return []
        if not c.asked:
            c.asked, c.asked_t = True, now
        busy = self._busy(c.runway)
        if busy:  # told to hold short, once (or not heard), then waits, the runway watched, until it's free
            if c.held:
                return []
            said = self._call(v, "vehicle_hold", c.runway, now, reason=busy)
            if said or now - c.asked_t >= CALL_WAIT_S:
                c.held = True
            return said
        said = self._call(v, "vehicle_cross", c.runway, now)
        if said or now - c.asked_t >= CALL_WAIT_S or c.held:
            c.cleared = True
        return said

    def _busy(self, runway) -> str:
        """Why the runway can't be crossed now ("traffic landing", "traffic departing"), or ""."""
        user = self.m.atc.user_runway()
        if user is not None and user[0] == self.icao and user[1] in runway.runway.idents:
            return "traffic landing" if user[2] == "landing" else "traffic departing"
        airport = self.m.airports.get(self.icao)
        for plane in self.m.planes.values():
            if plane.runway is None or plane.runway[0] != self.icao or plane.runway[1] not in runway.runway.idents:
                continue
            if plane.mode not in ("approach", "landing", "takeoff", "go_around") or plane.sent is None or airport is None:
                continue
            if haversine_nm(plane.sent[0], plane.sent[1], airport.lat, airport.lon) <= BUSY_NM:
                return "traffic departing" if plane.mode == "takeoff" else "traffic landing"
        return ""

    def _call(self, v: Vehicle, kind: str, runway, now: float, reason: str = "") -> list[Any]:
        idents = list(runway.runway.idents)
        if (used := self.m.atc.user_departure()) is not None and used[0] == self.icao and used[1][:2].isdigit():
            # By the end in use, as the tower has it ("cross runway 17R" at Calgary, taking off on 35R)
            idents.sort(key=lambda i: abs((int(i[:2]) - int(used[1][:2]) + 54) % 36 - 18) if i[:2].isdigit() else 99)
        ident = idents[0] if idents else ""
        try:
            return self.m.atc.call(callsign=v.ident, kind=kind, icao=self.icao, runway=ident, destination=reason)
        except Exception:  # noqa: BLE001 - the radio's words never stop a vehicle
            log.debug("Vehicle call %s failed", kind, exc_info=True)
            return []
