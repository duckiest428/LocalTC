"""The real aircraft around, from free public sources: ADS-B positions (adsb.fi and adsb.lol: no key, no account)
and each flight's route and type (adsbdb.com), cached on this PC.

Blocking calls (urllib), made off the event loop by the traffic service. Each source is asked no more often than its
fair use allows (one request every few seconds for the whole area).
"""

import json
import logging
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SOURCES = (
    ("adsb.lol", "https://api.adsb.lol/v2/lat/{lat:.4f}/lon/{lon:.4f}/dist/{nm:.0f}"),
    ("adsb.fi", "https://opendata.adsb.fi/api/v2/lat/{lat:.4f}/lon/{lon:.4f}/dist/{nm:.0f}"),
)
ROUTE_URL = "https://api.adsbdb.com/v0/callsign/{callsign}"
AIRCRAFT_URL = "https://api.adsbdb.com/v0/aircraft/{hex}"
TIMEOUT_S = 8.0
MAX_NM = 250  # the most these sources serve at once
ROUTE_TTL_S = 20 * 3600.0  # a flight number flies the same route all day
UNKNOWN_TTL_S = 3 * 3600.0
STALE_S = 30.0  # a position older than this isn't used
USER_AGENT = "LocalTC (https://localtc.tech)"
BUSY_S = 90.0  # a source that says it's busy (HTTP 429) is left alone this long ...
BUSY_MOST_S = 86400.0  # ... or for as long as it says itself
LOL_SOON_S, LOL_LATE_S = 24.0, 120.0  # adsb.lol asked this often: while it has some adsb.fi hasn't, and while it hasn't
CLOCK_SLACK_S = 120.0
DOWN_S, DOWN_MAX_S = 30.0, 600.0  # a source that didn't answer is left alone this long, doubling, up to this


@dataclass(frozen=True)
class Flight:
    """One real aircraft as the sources report it."""

    hex: str  # its ICAO 24-bit address: the same aircraft from one report to the next
    callsign: str  # "UAL1234", "N172SP"; "" when it isn't sending one
    registration: str
    type: str  # ICAO type ("B38M"), "" unknown
    category: str  # ADS-B emitter category ("A3": large)
    lat: float
    lon: float
    alt_ft: float | None  # pressure altitude (29.92); None on the ground
    on_ground: bool
    gs_kt: float
    track: float
    vs_fpm: float
    squawk: str
    t: float  # when it was at that position (time.time())

    @property
    def airline(self) -> str:
        """The airline's ICAO code from the callsign ("UAL1234" -> "UAL"), "" for a registration."""
        cs = self.callsign
        return cs[:3] if len(cs) >= 4 and cs[:3].isalpha() and cs[3].isdigit() else ""


def parse(data: dict, now: float | None = None) -> list[Flight]:
    """A readsb-style answer ({"ac": [...], "now": ms}) as flights; the ones without a position left out. Each
    position's time is the source's own clock less its age: an answer a source kept a few seconds before sending it
    (the two sources' differently) was otherwise that much behind, and the aircraft surged back and forth."""
    if now is None:
        now = time.time()
        server = data.get("now")
        if isinstance(server, (int, float)) and server > 0:
            server_s = server / 1000.0 if server > 1e11 else float(server)
            if abs(server_s - now) < CLOCK_SLACK_S:  # (a clock far off on either side: this one's)
                now = server_s
    out = []
    for a in data.get("ac") or data.get("aircraft") or ():
        if a.get("lat") is None or a.get("lon") is None:
            continue
        seen = float(a.get("seen_pos") or a.get("seen") or 0.0)
        if seen > STALE_S:
            continue
        alt = a.get("alt_baro")
        ground = alt == "ground"
        callsign = str(a.get("flight") or "").strip(" @").upper()  # ("@@@@@@@@": it isn't sending one)
        if not any(c.isalpha() for c in callsign):
            callsign = ""  # "00000000" isn't one either: it was on the radio as "zero zero zero zero zero zero zero zero"
        out.append(Flight(
            hex=str(a.get("hex", "")).lower().lstrip("~"), callsign=callsign,
            registration=str(a.get("r") or "").strip().upper(), type=str(a.get("t") or "").strip().upper(),
            category=str(a.get("category") or ""), lat=float(a["lat"]), lon=float(a["lon"]),
            alt_ft=None if ground or alt is None else float(alt), on_ground=ground,
            gs_kt=float(a.get("gs") or 0.0), track=float(a.get("track") or a.get("true_heading") or 0.0),
            vs_fpm=float(a.get("baro_rate") or a.get("geom_rate") or 0.0), squawk=str(a.get("squawk") or ""),
            t=now - seen))
    return out


# What's left of a source's allowance, as its answers say it: host -> (how many, seconds until it's a new day's)
_QUOTA: dict[str, tuple[float, float]] = {}


def _seconds(headers, *names: str) -> float | None:
    for name in names:
        try:
            return float(str(headers.get(name)).split(",")[0])
        except (TypeError, ValueError, AttributeError):
            continue
    return None


def _pace_s(host: str, eager: bool) -> float:
    """How long to leave between asks so the allowance lasts: spread evenly over the rest of the day in the cruise, seven
    times as often round an airport (until it's down to the last of it)."""
    left, reset_s = _QUOTA.get(host, (math.inf, 0.0))
    return min(LOL_LATE_S * 3, reset_s / max(left, 1.0) / (7.0 if eager and left > 60 else 1.0)) if left < math.inf else 0.0


def _get(url: str, timeout_s: float = TIMEOUT_S, data: bytes | None = None) -> dict:
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        left, reset = _seconds(response.headers, "x-ratelimit-remaining"), _seconds(response.headers, "x-ratelimit-reset")
        if left is not None and reset is not None:
            _QUOTA[urllib.parse.urlsplit(url).netloc] = left, reset
        return json.loads(response.read().decode("utf-8"))


class LiveFeed:
    """The aircraft within ``nm`` of a point, both sources' together (each hears some the other doesn't).

    adsb.fi is asked every time. adsb.lol gives a home some 500 answers a day: asked every other time, it had none left two
    and a half hours into a flight out of Dubai, and for the rest of the day only half the picture was there, with the
    destination's airport in the half without it. So it's asked as often as it helps: every ``LOL_SOON_S`` while it has
    flights adsb.fi hasn't, every ``LOL_LATE_S`` while it hasn't, spread over what's left of its day (sooner round an
    airport, ``eager``: the cruise leaves it some), and not at all once it says it's out until it says it's back. When
    adsb.fi doesn't answer, it's asked at once."""

    def __init__(self, fetch=_get, clock=time.monotonic) -> None:
        self._fetch, self._clock = fetch, clock
        self.source = ""
        self.failures = 0
        self._busy_until: dict[str, float] = {}
        self._down: dict[str, int] = {}  # a source's failures in a row (timing out): left alone longer each time
        self._lol_next = -math.inf

    def around(self, lat: float, lon: float, nm: float, *, eager: bool = True) -> list[Flight] | None:
        """The flights now, or None when no source answered (no internet, all busy)."""
        nm = min(max(nm, 5.0), MAX_NM)
        now = self._clock()
        main, second = (dict(SOURCES)[n] for n in ("adsb.fi", "adsb.lol"))
        got = self._ask("adsb.fi", main, lat, lon, nm, now)
        more = None
        if now >= self._lol_next or got is None:
            more = self._ask("adsb.lol", second, lat, lon, nm, now)
            if more is not None:
                extra = {f.hex for f in more} - {f.hex for f in got or ()}
                self._lol_next = now + max(LOL_SOON_S if extra or got is None else LOL_LATE_S, _pace_s("api.adsb.lol", eager))
        if got is None and more is None:
            self.failures += 1
            return None
        self.failures = 0
        source = " + ".join(n for n, a in (("adsb.fi", got), ("adsb.lol", more)) if a is not None)
        if not self.source:
            log.info("Traffic: live positions from %s", source)
        self.source = source
        out: dict[str, Flight] = {}
        for f in (*(more or ()), *(got or ())):  # (the newer position of one both have)
            if f.hex not in out or f.t > out[f.hex].t:
                out[f.hex] = f
        return list(out.values())

    def _ask(self, name: str, url: str, lat: float, lon: float, nm: float, now: float) -> list[Flight] | None:
        if self._busy_until.get(name, 0.0) > now:
            return None
        try:
            flights = parse(self._fetch(url.format(lat=lat, lon=lon, nm=nm)))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                wait = _seconds(exc.headers, "x-ratelimit-reset", "retry-after")
                wait = min(BUSY_MOST_S, max(BUSY_S, wait)) if wait is not None else BUSY_S
                self._busy_until[name] = now + wait
                log.info("Traffic: %s is busy, asking the others for %.0f s", name, wait)
            else:
                log.info("Traffic: %s didn't answer (%s)", name, exc)
            return None
        except (OSError, ValueError, urllib.error.URLError) as exc:
            # Down (adsb.lol timing out 500 times in a flight, each a wait for nothing): the others meanwhile,
            # this one again after 30 s, then a minute, two ... ten at most.
            n = self._down[name] = self._down.get(name, 0) + 1
            self._busy_until[name] = now + min(DOWN_MAX_S, DOWN_S * 2 ** (n - 1))
            log.info("Traffic: %s didn't answer (%s); asking the others for %.0f s", name, exc, self._busy_until[name] - now)
            return None
        self._down.pop(name, None)
        return flights


@dataclass(frozen=True)
class Route:
    origin: str  # ICAO
    destination: str
    destination_name: str = ""  # its city, as a clearance says it ("Tokyo")


class FlightBook:
    """Each flight's route (by callsign) and type (by hex), from adsbdb.com, kept on this PC: asked once a day at
    most per flight, and a few at a time so the free service isn't hammered."""

    def __init__(self, path: Path | None = None, fetch=_get, per_call: int = 6) -> None:
        self.path, self._fetch, self.per_call = path, fetch, per_call
        self.routes: dict[str, tuple[float, str, str]] = {}  # callsign -> (when asked, origin, destination)
        self.types: dict[str, tuple[float, str]] = {}  # hex -> (when asked, type)
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.routes = {k: tuple(v) for k, v in data.get("routes", {}).items()}
            self.types = {k: tuple(v) for k, v in data.get("types", {}).items()}
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        if self.path is None:
            return
        now = time.time()
        routes = {k: v for k, v in self.routes.items() if now - v[0] < ROUTE_TTL_S}
        types = {k: v for k, v in self.types.items() if now - v[0] < 30 * 86400}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"routes": routes, "types": types}), encoding="utf-8")
        except OSError:
            pass

    def route(self, callsign: str) -> Route | None:
        got = self.routes.get(callsign)
        return Route(got[1], got[2], got[3] if len(got) > 3 else "") if got and got[1] else None

    def type_of(self, hex_: str) -> str:
        got = self.types.get(hex_)
        return got[1] if got else ""

    def look_up(self, flights: list[Flight]) -> int:
        """Ask for what isn't known yet (airline flights' routes, unknown types), a few per call. How many asked."""
        now, asked = time.time(), 0
        for f in flights:
            if asked >= self.per_call:
                break
            got = self.routes.get(f.callsign)
            if f.airline and (got is None or (not got[1] and now - got[0] > UNKNOWN_TTL_S)):
                asked += 1
                self.routes[f.callsign] = (now, *self._ask_route(f.callsign))
            if not f.type and f.hex and f.hex not in self.types:
                asked += 1
                self.types[f.hex] = (now, self._ask_type(f.hex))
        return asked

    def fill(self, departures: list, most: int = 16) -> int:
        """Replayed departures (``replayed.Departure``) given their aircraft (type, registration) and route, ``most``
        asks per call; each asked once. How many asked."""
        now, asked = time.time(), 0
        for d in sorted(departures, key=lambda d: d.push_t):  # (the soonest at their gates first)
            if asked >= most:
                break
            if d.looked:
                continue
            if not d.type:
                asked += 1
                d.type, reg = self._ask_aircraft(d.hex)
                d.registration = d.registration or reg
                self.types[d.hex] = (now, d.type)
            if d.callsign not in self.routes or not self.routes[d.callsign][1]:
                asked += 1
                self.routes[d.callsign] = (now, *self._ask_route(d.callsign))
            route = self.route(d.callsign)
            if route is not None and route.destination:
                d.destination = route.destination
            d.looked = True
        return asked

    def _ask_aircraft(self, hex_: str) -> tuple[str, str]:
        """(ICAO type, registration) of an aircraft by its hex, ("", "") when adsbdb doesn't know it."""
        try:
            a = self._fetch(AIRCRAFT_URL.format(hex=hex_))["response"]["aircraft"]
            return str(a.get("icao_type") or "").upper(), str(a.get("registration") or "").upper()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, urllib.error.URLError):
            return "", ""

    def _ask_route(self, callsign: str) -> tuple[str, str, str]:
        try:
            r = self._fetch(ROUTE_URL.format(callsign=callsign))["response"]["flightroute"]
            dest = r["destination"]
            return (r["origin"]["icao_code"] or "").upper(), (dest["icao_code"] or "").upper(), \
                str(dest.get("municipality") or "")
        except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
            return "", "", ""

    def _ask_type(self, hex_: str) -> str:
        try:
            return str(self._fetch(AIRCRAFT_URL.format(hex=hex_))["response"]["aircraft"]["icao_type"] or "").upper()
        except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
            return ""
