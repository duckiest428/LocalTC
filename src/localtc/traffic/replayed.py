"""Real departures at an airport the live feed doesn't see on the ground: today's flights that really left it, each
loaded at a gate and flown out by LocalTC ``REPLAY_S`` after the real one took off.

Most airports' receivers hear nothing below the rooftops: Montreal's feed had nobody on its ground, so nothing pushed
back, taxied or took off there. No free source without a key lists departures still to come (a schedule needs a paid
key or an account), so LocalTC replays the ones that have gone: their real callsign, aircraft, registration, livery
and destination, in the real order and spacing, an hour and a quarter late. Each is:

- known from OpenSky's public flights by airport (no account: today's, by UTC day) and from the live feed itself, a
  departure first heard climbing out of the airport;
- at a gate ``LOAD_BEFORE_S`` before its push, which is ``TAXI_S`` before its takeoff (``REPLAY_S`` after the real one's);
- pushed back, taxied and taken off as the live traffic is (``TrafficManager``), then flown along the real one's track
  where the feed recorded it, shifted by ``REPLAY_S``;
- the real one itself kept out of the live traffic while it climbs out, so it isn't seen twice.

Whether an airport gets them (``mode`` "auto"): the feed's first ``DETECT_S`` there with nobody moving on its ground.
"""

import logging
import time
import urllib.error
from dataclasses import dataclass, field, replace

from localtc.sim_api.geo import haversine_nm
from localtc.traffic.feed import Flight, _get

log = logging.getLogger(__name__)

REPLAY_S = 75 * 60.0  # a departure takes off this long after the real one did
TAXI_S = 15 * 60.0  # ... pushing back this long before that
LOAD_BEFORE_S = 45 * 60.0  # ... and at its gate this long before its push
LATE_S = 5 * 60.0  # one whose push went by this long ago isn't loaded any more (the app started late)
DETECT_S = 150.0  # the feed's first this long at an airport, nobody moving on its ground: no ground coverage there
GROUND_NM = 3.0  # on its ground: this close to it
MOVING_KT, TAXI_MAX_KT = 3.0, 35.0  # taxiing: this fast, no faster (a landing's rollout or a takeoff roll isn't)
CLIMB_OUT_NM = 12.0  # a departure first heard climbing out this close to the airport ...
CLIMB_OUT_AGL = 6000.0  # ... below this
RECORD_S = 40 * 60.0  # its track recorded this long at most
OPENSKY_URL = "https://opensky-network.org/api/flights/departure?airport={icao}&begin={begin:d}&end={end:d}"
OPENSKY_EVERY_S = 15 * 60.0  # asked again this often (its anonymous use is limited)
OPENSKY_BACK_S = REPLAY_S + 10 * 60.0  # how far back it's asked for
HEX_PREFIX = "~"  # a replay's hex: never a real one's (the feed strips "~" from those)


@dataclass
class Departure:
    hex: str
    callsign: str
    airport: str
    takeoff_t: float  # when the real one took off (epoch seconds)
    type: str = ""
    registration: str = ""
    category: str = ""
    destination: str = ""
    track: list[Flight] = field(default_factory=list)  # the real one's positions after takeoff, as heard
    source: str = ""  # "opensky", "feed"
    state: str = "known"  # "known", "loaded" (at its gate), "pushed", "gone"
    looked: bool = False  # its aircraft and route asked of adsbdb (``FlightBook.fill``)

    @property
    def push_t(self) -> float:
        return self.takeoff_t + REPLAY_S - TAXI_S

    @property
    def load_t(self) -> float:
        return self.push_t - LOAD_BEFORE_S

    @property
    def key(self) -> str:
        return f"live:{HEX_PREFIX}{self.hex}"

    @property
    def airline(self) -> str:
        cs = self.callsign
        return cs[:3] if len(cs) >= 4 and cs[:3].isalpha() and cs[3].isdigit() else ""


@dataclass
class Watch:
    """One airport: whether it gets replays, and what's known of its departures."""

    icao: str
    on: bool | None = None  # decided: None not yet
    since: float | None = None  # the feed fresh there since
    moving: int = 0  # live aircraft seen moving on its ground meanwhile
    asked_t: float = -1e9  # OpenSky last asked


class Replays:
    """The replayed departures of the airport the user is at (see the module's notes). ``mode``: "auto", "on", "off"."""

    def __init__(self, mode: str = "auto") -> None:
        self.mode = mode
        self.watch: Watch | None = None
        self.departures: dict[str, Departure] = {}  # by the real hex
        self.seen: set[str] = set()  # hexes heard before: one first heard on the ground or high isn't a climb-out

    # --- which airport, and whether --------------------------------------------------------------------------

    def at(self, icao: str | None, elev_ft: float, lat: float, lon: float, flights: dict[str, Flight], fresh: bool,
           now: float, arriving=lambda f: False) -> bool:
        """The user at ``icao`` (None: nowhere, or flying): whether its departures are replayed, deciding it once the
        feed has been fresh there ``DETECT_S``: replayed unless a live one was seen taxiing out. ``arriving(f)``: one
        that's landed (heard in the air before, or its route ends here), which says nothing of the departures: Montreal's
        arrivals were heard rolling out on 24R, its departures never."""
        if self.mode == "off" or icao is None:
            if self.watch is not None and icao is None:
                self.leave()
            return False
        if self.watch is None or self.watch.icao != icao:
            self.leave()
            self.watch = Watch(icao)
        w = self.watch
        if w.on is not None:
            return w.on
        if self.mode == "on":
            w.on = True
            log.info("Traffic: real departures replayed at %s (turned on)", icao)
            return True
        if not fresh:
            return False
        w.since = w.since or now
        out = [f for f in flights.values() if f.on_ground and MOVING_KT <= f.gs_kt <= TAXI_MAX_KT
               and not f.hex.startswith(HEX_PREFIX) and haversine_nm(f.lat, f.lon, lat, lon) <= GROUND_NM
               and not arriving(f)]
        w.moving += len(out)
        if w.moving:
            w.on = False
            log.info("Traffic: the live feed has %s's departures taxiing out (%s): its own", icao,
                     ", ".join(f.callsign or f.hex for f in out[:4]))
        elif now - w.since >= DETECT_S:
            w.on = True
            log.info("Traffic: nobody moving on %s's ground in the live feed: its real departures replayed %d min late",
                     icao, REPLAY_S / 60)
        return bool(w.on)

    def leave(self) -> None:
        if self.watch is not None:
            log.info("Traffic: replayed departures at %s over", self.watch.icao)
        self.watch = None
        self.departures.clear()

    @property
    def active(self) -> str:
        """The airport whose departures are replayed now, or ""."""
        return self.watch.icao if self.watch is not None and self.watch.on else ""

    # --- what's known of them --------------------------------------------------------------------------------

    def observe(self, flights: list[Flight], airport: tuple[str, float, float, float] | None, routes, now: float
                ) -> list[Flight]:
        """The live feed's flights: a departure climbing out of the replayed airport (``airport``: icao, lat, lon,
        elevation) noted with its track, and kept out of the live traffic; the rest passed on."""
        out = []
        for f in flights:
            first = f.hex not in self.seen
            self.seen.add(f.hex)
            d = self.departures.get(f.hex)
            if d is not None and d.source == "feed" or (d is not None and d.track):
                if now - d.takeoff_t <= RECORD_S and not f.on_ground:
                    d.track.append(f)
                if not f.on_ground:
                    continue  # (the real one isn't shown: it's the replay's, later)
            elif airport is not None and self.active and not f.on_ground and f.callsign and f.airline:
                icao, lat, lon, elev = airport
                near = haversine_nm(f.lat, f.lon, lat, lon) <= CLIMB_OUT_NM
                low = (f.alt_ft or 0.0) - elev <= CLIMB_OUT_AGL
                route = routes(f.callsign)
                from_here = route.origin == icao if route is not None and route.origin else first
                if near and low and f.vs_fpm > 300 and from_here:
                    if d is None:
                        agl = max(0.0, (f.alt_ft or 0.0) - elev)
                        d = self.departures[f.hex] = Departure(
                            f.hex, f.callsign, icao, f.t - agl / 2500.0 * 60.0, f.type, f.registration, f.category,
                            route.destination if route is not None else "", source="feed")
                        log.info("Traffic: %s climbing out of %s: replayed, off its gate at %s", f.callsign, icao,
                                 time.strftime("%H:%MZ", time.gmtime(d.push_t)))
                    else:
                        d.type, d.registration, d.category = d.type or f.type, d.registration or f.registration, f.category
                    d.track.append(f)
                    continue
            out.append(f)
        return out

    def add_opensky(self, rows: list[dict], icao: str) -> int:
        """OpenSky's departures from ``icao`` (its /flights/departure rows): the ones not known yet. How many new."""
        new = 0
        for r in rows:
            hex_ = str(r.get("icao24") or "").lower()
            callsign = str(r.get("callsign") or "").strip().upper()
            first = r.get("firstSeen")
            if not hex_ or not callsign or not isinstance(first, (int, float)) or hex_ in self.departures:
                continue
            if not (len(callsign) >= 4 and callsign[:3].isalpha() and callsign[3].isdigit()):
                continue  # an airline's flights only (a registration's a light aircraft or a private jet)
            self.departures[hex_] = Departure(hex_, callsign, icao, float(first),
                                              destination=str(r.get("estArrivalAirport") or "").upper(),
                                              source="opensky")
            new += 1
        return new

    def opensky_due(self, now: float) -> tuple[str, int, int] | None:
        """(airport, begin, end) to ask OpenSky for now, or None. Its anonymous use covers the current UTC day only."""
        w = self.watch
        if w is None or not w.on or now - w.asked_t < OPENSKY_EVERY_S:
            return None
        w.asked_t = now
        day = int(now // 86400 * 86400)
        return w.icao, max(day, int(now - OPENSKY_BACK_S)), int(now)

    # --- the gate, the push, the track -----------------------------------------------------------------------

    def to_load(self, now: float) -> list[Departure]:
        """Those due at their gates now, soonest push first (a push long gone by isn't loaded)."""
        due = [d for d in self.departures.values() if d.state == "known" and d.load_t <= now
               and d.push_t >= now - LATE_S and d.airport == self.active]
        return sorted(due, key=lambda d: d.push_t)

    def replayed(self, d: Departure, now: float) -> list[Flight]:
        """The real one's track up to now, shifted ``REPLAY_S`` later, as the replay's own hex."""
        return [replace(f, hex=HEX_PREFIX + d.hex, t=f.t + REPLAY_S) for f in d.track if f.t + REPLAY_S <= now]

    def by_key(self, key: str) -> Departure | None:
        if not key.startswith(f"live:{HEX_PREFIX}"):
            return None
        return self.departures.get(key[len("live:") + len(HEX_PREFIX):])

    def forget(self, now: float) -> None:
        """Those flown and gone, or whose time went by, dropped."""
        for hex_, d in list(self.departures.items()):
            if d.state == "gone" or (d.state == "known" and d.push_t < now - LATE_S) \
                    or now - d.takeoff_t > REPLAY_S + RECORD_S + 1800:
                del self.departures[hex_]


def opensky_departures(icao: str, begin: int, end: int, fetch=_get) -> list[dict] | None:
    """OpenSky's flights that left ``icao`` between ``begin`` and ``end`` (epoch seconds), or None when it didn't
    answer. Public, no account (its anonymous use covers today, UTC)."""
    try:
        rows = fetch(OPENSKY_URL.format(icao=icao, begin=begin, end=end), timeout_s=20.0)
    except urllib.error.HTTPError as exc:
        log.info("Traffic: OpenSky's departures from %s: HTTP %s", icao, exc.code)
        return None
    except (OSError, ValueError, urllib.error.URLError) as exc:
        log.info("Traffic: OpenSky's departures from %s didn't come (%s)", icao, exc)
        return None
    return rows if isinstance(rows, list) else []
