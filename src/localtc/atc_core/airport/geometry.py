"""Airport geometry in local meters: runway polygons, thresholds, hold-short points, final approach alignment."""

import math
import re
from dataclasses import dataclass
from functools import cached_property

import msgspec

from localtc.sim_api import Airport, Runway, TaxiPoint
from localtc.sim_api.geo import METERS_PER_NM, LocalFrame, angle_diff, haversine_nm, unit


# How far off a final's centreline an aircraft can be and still be on it: this much at the threshold, opening out
# along the approach (Montreal's 737 rolling out on 24L, 1,600 m off 24R's centreline at its threshold, held a
# departure short of 24R as "landing").
LATERAL_AT_THRESHOLD_M, LATERAL_SPLAY = 250.0, 0.15
# A gate's room by its neighbours (``AirportGeometry.stand_radii``): its wings this far from the next one's (ICAO's
# stand clearance for an A320 or a 737), and no bigger than an A321's or a 737-9's that way.
WINGTIP_CLEAR_M, ROOM_MAX_M = 4.5, 18.0


@dataclass(frozen=True)
class RunwayEndGeometry:
    """One usable direction of a runway, e.g. 34L: departures roll along ``heading_true`` from the threshold."""

    ident: str
    heading_true: float
    threshold: tuple[float, float]  # local east/north meters
    ils_ident: str
    runway: "RunwayGeometry"

    @property
    def has_ils(self) -> bool:
        return bool(self.ils_ident)


class RunwayGeometry:
    def __init__(self, runway: Runway, frame: LocalFrame) -> None:
        self.runway = runway
        self.center = frame.to_xy(runway.lat, runway.lon)
        self.half_length = runway.length_m / 2
        self.half_width = runway.width_m / 2
        # Runway.heading_true is the primary end's direction.
        primary_heading = runway.heading_true % 360
        self.ends = (
            self._end(runway.primary.ident, primary_heading, runway.primary.ils_ident),
            self._end(runway.secondary.ident, (primary_heading + 180) % 360, runway.secondary.ils_ident),
        )

    def _end(self, ident: str, heading: float, ils: str) -> RunwayEndGeometry:
        ux, uy = unit(heading)
        threshold = (self.center[0] - ux * self.half_length, self.center[1] - uy * self.half_length)
        return RunwayEndGeometry(ident=ident, heading_true=heading, threshold=threshold, ils_ident=ils, runway=self)

    @property
    def name(self) -> str:
        return self.runway.name

    def along_across(self, xy: tuple[float, float]) -> tuple[float, float]:
        """Meters along the primary heading from the center, and across (right positive)."""
        ux, uy = unit(self.ends[0].heading_true)
        dx, dy = xy[0] - self.center[0], xy[1] - self.center[1]
        return dx * ux + dy * uy, dx * uy - dy * ux

    def contains(self, xy: tuple[float, float], margin_m: float = 0.0) -> bool:
        along, across = self.along_across(xy)
        return abs(along) <= self.half_length + margin_m and abs(across) <= self.half_width + margin_m

    def distance_to(self, xy: tuple[float, float]) -> float:
        """Meters from the runway rectangle (0 inside)."""
        along, across = self.along_across(xy)
        da = max(0.0, abs(along) - self.half_length)
        dc = max(0.0, abs(across) - self.half_width)
        return math.hypot(da, dc)

    def end_for_heading(self, heading_true: float, tolerance: float = 20.0) -> RunwayEndGeometry | None:
        best = min(self.ends, key=lambda e: angle_diff(e.heading_true, heading_true))
        return best if angle_diff(best.heading_true, heading_true) <= tolerance else None


@dataclass(frozen=True)
class HoldShort:
    point: TaxiPoint
    xy: tuple[float, float]
    runway: RunwayGeometry
    end: RunwayEndGeometry  # the runway end this hold-short point is closest to


@dataclass(frozen=True)
class FinalApproach:
    end: RunwayEndGeometry
    distance_nm: float  # along the extended centerline to the threshold
    lateral_m: float


PHONETIC = {"alpha": "A", "bravo": "B", "charlie": "C", "delta": "D", "echo": "E", "foxtrot": "F", "golf": "G",
            "hotel": "H", "india": "I", "juliet": "J", "kilo": "K", "lima": "L", "mike": "M", "november": "N",
            "oscar": "O", "papa": "P", "quebec": "Q", "romeo": "R", "sierra": "S", "tango": "T", "uniform": "U",
            "victor": "V", "whiskey": "W", "xray": "X", "x-ray": "X", "yankee": "Y", "zulu": "Z"}


def taxiway_name(raw: str) -> str:
    """A scenery's taxiway name as ATC says it: "Charlie" -> "C", "Delta3" -> "D3", "Kelo" -> "K" (a typo of Kilo),
    "Charlie1vDelta" -> "C1". Joplin's scenery spells its taxiways out, and ATC said "vacate right Charlie1vDelta"
    and "taxi via Charlie, Delta, Bravo", read back letter by letter. Names already like "A", "B12", "RA" and the
    ones that aren't a spelled letter stay as they are."""
    name = raw.strip()
    if re.fullmatch(r"[A-Z]{1,2}\d{0,2}", name) or not name:
        return name
    m = re.match(r"([A-Za-z-]+)\s*(\d{0,2})", name)
    if m is None:
        return name
    word, digits = m.group(1).lower(), m.group(2)
    letter = PHONETIC.get(word) or _near_phonetic(word)
    return letter + digits if letter else name


def _near_phonetic(word: str) -> str:
    """The letter of a phonetic word misspelled by a letter, or cut short ("kelo", "lim"); "" for other words."""
    if len(word) < 3:
        return ""
    for spelled, letter in PHONETIC.items():
        if spelled.startswith(word):
            return letter
        if len(spelled) == len(word) and sum(a != b for a, b in zip(spelled, word)) == 1:
            return letter
    return ""


class AirportGeometry:
    def __init__(self, airport: Airport) -> None:
        if any(p.name and taxiway_name(p.name) != p.name for p in airport.taxi_paths):
            airport = msgspec.structs.replace(airport, taxi_paths=tuple(
                msgspec.structs.replace(p, name=taxiway_name(p.name)) if p.name else p for p in airport.taxi_paths))
        self.airport = airport
        self.frame = LocalFrame(airport.lat, airport.lon)
        # The runways ATC uses: a seaplane base's water ones only where it has nothing else. (Honolulu's in the
        # lagoon, which the sim names "08/26", was the runway in use: "expect visual approach runway 08", in the water.)
        land = [r for r in airport.runways if not r.water] or list(airport.runways)
        self.runways = tuple(RunwayGeometry(r, self.frame) for r in land)
        self.hold_taxiways: dict[str, str] = {}  # runway end -> the taxiway its holding point is on (airport_fixes.toml)

    @property
    def icao(self) -> str:
        return self.airport.icao

    def xy(self, lat: float, lon: float) -> tuple[float, float]:
        return self.frame.to_xy(lat, lon)

    def distance_nm(self, lat: float, lon: float) -> float:
        return haversine_nm(lat, lon, self.airport.lat, self.airport.lon)

    @cached_property
    def ends(self) -> tuple[RunwayEndGeometry, ...]:
        return tuple(end for rwy in self.runways for end in rwy.ends)

    def end(self, ident: str) -> RunwayEndGeometry | None:
        return next((e for e in self.ends if e.ident == ident), None)

    @cached_property
    def hold_shorts(self) -> tuple[HoldShort, ...]:
        result = []
        for point in self.airport.taxi_points:
            if not point.is_hold_short or not self.runways:
                continue
            xy = self.xy(point.lat, point.lon)
            runway = min(self.runways, key=lambda r: r.distance_to(xy))
            end = min(runway.ends, key=lambda e: math.dist(e.threshold, xy))
            result.append(HoldShort(point=point, xy=xy, runway=runway, end=end))
        return tuple(result)

    @cached_property
    def stand_radii(self) -> tuple[float, ...]:
        """Each parking spot's radius as the room around it says, by its index: a gate the scenery calls small, its
        neighbours far enough apart for an A320's or a 737's wings, takes one (Bogotá's airline gates are "small", 9 to
        15 m, and 39 to 84 m apart: every Avianca A320 was turned away from them). Never bigger than ``ROOM_MAX_M``
        that way: a heavy needs the scenery's own say-so. The rest as the scenery has them."""
        return tuple(p.radius_m if not p.kind.startswith("gate") or p.radius_m <= 0 or p.radius_m >= ROOM_MAX_M
                     else max(p.radius_m, min(ROOM_MAX_M, room))
                     for p, room in zip(self.airport.parking, self.stand_rooms))

    @cached_property
    def stand_rooms(self) -> tuple[float, ...]:
        """Each parking spot's room, as a radius, by its index: half the way to the nearest other spot, its wings
        ``WINGTIP_CLEAR_M`` from the next one's (0: none near it to say)."""
        spots = [(p, self.xy(p.lat, p.lon)) for p in self.airport.parking]
        around = [xy for p, xy in spots if p.kind.startswith(("gate", "ramp", "dock"))]
        out = []
        for _, xy in spots:
            gap = min((math.dist(xy, q) for q in around if q is not xy), default=0.0)
            out.append(max(0.0, (gap - WINGTIP_CLEAR_M) / 2.0))
        return tuple(out)

    def runway_at(self, lat: float, lon: float, margin_m: float = 5.0) -> RunwayGeometry | None:
        xy = self.xy(lat, lon)
        return next((r for r in self.runways if r.contains(xy, margin_m)), None)

    def nearest_hold_short(self, lat: float, lon: float) -> tuple[HoldShort, float] | None:
        if not self.hold_shorts:
            return None
        xy = self.xy(lat, lon)
        # The runway's own hold lines: not the ILS critical area's further back (stopped in the queue there, Seattle's
        # ground took it for the holding point and said "contact tower").
        lines = [h for h in self.hold_shorts if not h.point.kind.startswith("ils")] or self.hold_shorts
        best = min(lines, key=lambda h: math.dist(h.xy, xy))
        return best, math.dist(best.xy, xy)

    def final_approach(
        self,
        lat: float,
        lon: float,
        heading_true: float,
        *,
        max_distance_nm: float = 15.0,
        max_lateral_m: float = METERS_PER_NM,
        heading_tolerance: float = 30.0,
    ) -> FinalApproach | None:
        """The runway end the aircraft is lined up to land on, if any. Off to the side by ``max_lateral_m`` at most,
        less close in (``LATERAL_AT_THRESHOLD_M``, splaying out ``LATERAL_SPLAY`` a metre along): one over the
        threshold of the parallel 1,600 m away isn't on this one's final."""
        xy = self.xy(lat, lon)
        best: FinalApproach | None = None
        for end in self.ends:
            if angle_diff(end.heading_true, heading_true) > heading_tolerance:
                continue
            ux, uy = unit(end.heading_true)
            dx, dy = xy[0] - end.threshold[0], xy[1] - end.threshold[1]
            before = -(dx * ux + dy * uy)  # meters before the threshold, along the approach
            lateral = dx * uy - dy * ux
            distance_nm = before / METERS_PER_NM
            if abs(lateral) > min(max_lateral_m, LATERAL_AT_THRESHOLD_M + before * LATERAL_SPLAY)                     or not (0.0 <= distance_nm <= max_distance_nm):
                continue
            candidate = FinalApproach(end=end, distance_nm=distance_nm, lateral_m=lateral)
            if best is None or abs(candidate.lateral_m) < abs(best.lateral_m):
                best = candidate
        return best


def select_runway(
    airport: AirportGeometry, wind_dir_true: float, wind_kt: float, *, calm_kt: float = 5.0,
    exclude: frozenset[str] = frozenset(),
) -> RunwayEndGeometry | None:
    """Best runway end for the wind: most headwind, then ILS-equipped, then longest. Never one in ``exclude``
    (closed).

    Below ``calm_kt`` wind direction is ignored (calm-wind runway: ILS, then longest).
    """
    ends = [e for e in airport.ends if e.ident not in exclude]
    if not ends:
        return None

    def score(end: RunwayEndGeometry) -> tuple[float, int, float]:
        headwind = 0.0 if wind_kt < calm_kt else wind_kt * math.cos(math.radians(wind_dir_true - end.heading_true))
        return round(headwind), int(end.has_ils), end.runway.runway.length_m

    return max(ends, key=score)
