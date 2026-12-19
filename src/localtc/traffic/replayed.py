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
  (OpenSky's, or the feed's where it heard the climb-out), shifted by ``REPLAY_S``: fed to the traffic as the live
  positions are, so ATC handles it as it does a live flight. Its takeoff waits for the real one's roll, as a live one's;
- with the user not on the airport's ground (just off it, or arriving), not at a gate: it appears once it's flying, as
  a live departure does where the receivers hear nothing on the ground;
- the real one itself kept out of the live traffic while it climbs out, so it isn't seen twice.

Where the feed does hear the departures taxi out, they're shown live, and a few of these stand at the gates as well
(``TOPUP_MOST``: a transponder is off at the gate, so the feed never has anybody there), with the flights that landed in the
last hour and a half and haven't left again (``add_arrivals``), which only stand there.

Whether an airport gets them (``mode`` "auto"): the feed's first ``DETECT_S`` there with nobody moving on its ground.
"""

import json
import logging
import math
import re
import time
import urllib.error
from dataclasses import dataclass, field, replace
from pathlib import Path

from localtc.sim_api.geo import bearing_deg, haversine_nm
from localtc.traffic.feed import Flight, _get

log = logging.getLogger(__name__)

REPLAY_S = 75 * 60.0  # a departure takes off this long after the real one did
TAXI_S = 15 * 60.0  # ... pushing back this long before that
LOAD_BEFORE_S = 45 * 60.0  # ... and at its gate this long before its push
LATE_S = 5 * 60.0  # one whose push went by this long ago isn't loaded any more (the app started late)
DETECT_S = 150.0  # the feed's first this long at an airport, nobody taxiing out: no ground coverage there
# ... and this long with nobody on its ground at all, not even standing: the receivers don't hear it (Helsinki at night,
# the replays came at two and a half minutes: "no live flights on the ground. isn't this due for the replay?")
DETECT_EMPTY_S = 60.0
# Some ground in the feed, but far from all of it (Dubai at night: one taxiing, a dozen climbing out): replayed still, unless
# it has at least this many seen taxiing out, or as many taxiing out as half those climbing out once enough have climbed.
GOOD_GROUND = 6
CLIMBS_TO_JUDGE = 4
JUDGE_MAX_S = 15 * 60.0  # decided by then whatever's been seen
MEMO_DAYS = 30  # ... and decided that way again at once for this long after (``Replays.remember``)
GROUND_NM = 3.0  # on its ground: this close to it
MOVING_KT, TAXI_MAX_KT = 3.0, 35.0  # taxiing: this fast, no faster (a landing's rollout or a takeoff roll isn't)
CLIMB_OUT_NM = 12.0  # a departure first heard climbing out this close to the airport ...
CLIMB_OUT_AGL = 6000.0  # ... below this
RECORD_S = 40 * 60.0  # its track recorded this long at most
OPENSKY_URL = "https://opensky-network.org/api/flights/departure?airport={icao}&begin={begin:d}&end={end:d}"
TRACK_URL = "https://opensky-network.org/api/tracks/all?icao24={hex}&time={t:d}"
TRACK_BEFORE_S = 10 * 60.0  # its real track asked for this long before its push (the real one's flown an hour by then)
TRACK_AGAIN_S = 10 * 60.0  # ... and again after this long if it didn't come
TRACK_BUSY_S = 30 * 60.0  # OpenSky saying it's busy (its anonymous allowance): no tracks asked for this long
TRACK_STEP_S = 5.0  # its track's corners joined up, a position every this often (as the feed gives them)
OPENSKY_EVERY_S = 30 * 60.0  # asked again this often (its anonymous use is limited: some 13 lists a day)
ARRIVALS_URL = "https://opensky-network.org/api/flights/arrival?airport={icao}&begin={begin:d}&end={end:d}"
ARRIVALS_EVERY_S = 60 * 60.0
ARRIVED_BACK_S = 90 * 60.0  # landed this recently and not gone again: at a gate still, turning round
TOPUP_MOST = 12  # departures to come at the gates, where the feed has those taxiing out
ARRIVED_MOST = 12  # ... and flights that came in
OPENSKY_BACK_S = REPLAY_S + 10 * 60.0  # how far back it's asked for
# An aircraft's callsign: an airline's (ASA123, DAL1234AB) or a registration (N123AB, CFABC, G-ABCD, D-EABC).
FLIGHT_LIKE = re.compile(r"[A-Z]{3}[0-9]{1,4}[A-Z]{0,2}|N[0-9][0-9A-Z]{1,4}|[A-Z]{1,2}-?[A-Z]{3,4}|JA[0-9A-Z]{4}|HL[0-9]{4}"
                         r"|B-?[0-9]{4,5}")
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
    source: str = ""  # "opensky", "feed", "schedule" (scheduled.py: no real one's track to follow)
    state: str = "known"  # "known", "loaded" (at its gate), "pushed", "gone"
    looked: bool = False  # its aircraft and route asked of adsbdb (``FlightBook.fill``)
    track_asked: float = -1e9  # OpenSky asked for its track (``Replays.track_due``)
    tracked: bool = False  # ... and gave it
    arrived: bool = False  # one that came in: it stands at its gate, no push to come

    @property
    def push_t(self) -> float:
        return math.inf if self.arrived else self.takeoff_t + REPLAY_S - TAXI_S

    @property
    def load_t(self) -> float:
        return -math.inf if self.arrived else self.push_t - LOAD_BEFORE_S

    @property
    def key(self) -> str:
        return f"live:{HEX_PREFIX}{self.hex}"

    @property
    def airline(self) -> str:
        cs = self.callsign
        return cs[:3] if len(cs) >= 4 and cs[:3].isalpha() and cs[3].isdigit() else ""


def aircraft(f: Flight) -> bool:
    """An aircraft, not one of the airport's vehicles with a transponder of its own (Detroit's "F73", a fire truck or a
    follow-me, kept the replay off: "the feed has the departures taxiing out"): not a surface vehicle's ADS-B category
    (C1-C3), and with a type, or a callsign an aircraft's (an airline's, a registration)."""
    if (f.category or "").upper().startswith("C"):
        return False
    return bool(f.type) or bool(FLIGHT_LIKE.fullmatch((f.callsign or "").strip().upper()))


@dataclass
class Watch:
    """One airport: whether it gets replays, and what's known of its departures."""

    icao: str
    on: bool | None = None  # decided: None not yet
    since: float | None = None  # the feed fresh there since
    moving: int = 0  # live aircraft seen moving on its ground meanwhile
    out: set[str] = field(default_factory=set)  # ... which ones (taxiing out)
    climbs: set[str] = field(default_factory=set)  # live ones seen climbing out of it
    ground: bool = False  # anyone at all seen on its ground in the feed (standing too)
    asked_t: float = -1e9  # OpenSky last asked
    arrivals_t: float = -1e9  # ... for who came in


class Replays:
    """The replayed departures of the airport the user is at (see the module's notes). ``mode``: "auto", "on", "off"."""

    def __init__(self, mode: str = "auto") -> None:
        self.mode = mode
        self.watch: Watch | None = None
        self.departures: dict[str, Departure] = {}  # by the real hex
        self.seen: set[str] = set()  # hexes heard before: one first heard on the ground or high isn't a climb-out
        self.live_out: set[str] = set()  # seen taxiing out in the live feed: shown live, so never replayed as well
        self.tracks_busy_until = 0.0  # OpenSky said it's busy: no tracks asked for until then
        self.memo_path: Path | None = None
        self._memo: dict[str, dict] = {}  # airports decided before: {icao: {"on": bool, "t": unix seconds}}

    def remember(self, path: Path) -> None:
        """Where the airports decided before are kept: one with no live ground there last time gets its replays at once
        (five minutes of nobody at Montreal before they started: "the live flight replay isn't engaging")."""
        self.memo_path = path
        try:
            self._memo = {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            self._memo = {}

    def _remembered(self, icao: str) -> bool:
        memo = self._memo.get(icao)
        return bool(memo and memo.get("on") and time.time() - float(memo.get("t", 0)) <= MEMO_DAYS * 86400)

    def _note(self, icao: str, on: bool) -> None:
        if self.memo_path is None:
            return
        self._memo[icao] = {"on": on, "t": round(time.time())}
        try:
            self.memo_path.parent.mkdir(parents=True, exist_ok=True)
            self.memo_path.write_text(json.dumps(self._memo, indent=0) + "\n", encoding="utf-8")
        except OSError as exc:
            log.info("Traffic: couldn't keep the replayed airports (%s)", exc)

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
        if fresh:
            for f in flights.values():
                if f.on_ground and MOVING_KT <= f.gs_kt <= TAXI_MAX_KT and not f.hex.startswith(HEX_PREFIX) \
                        and haversine_nm(f.lat, f.lon, lat, lon) <= GROUND_NM and not arriving(f) and aircraft(f):
                    self.live_out.add(f.hex)
        if w.on is not None:
            return w.on
        if self.mode == "on":
            w.on = True
            log.info("Traffic: real departures replayed at %s (turned on)", icao)
            return True
        if self._remembered(icao):
            w.on = True
            log.info("Traffic: %s's real departures replayed %d min late, as last time (no ground in the live feed there)",
                     icao, REPLAY_S / 60)
            return True
        if not fresh:
            return False
        w.since = w.since or now
        out = [f for f in flights.values() if f.on_ground and MOVING_KT <= f.gs_kt <= TAXI_MAX_KT
               and not f.hex.startswith(HEX_PREFIX) and haversine_nm(f.lat, f.lon, lat, lon) <= GROUND_NM
               and not arriving(f) and aircraft(f)]
        w.moving += len(out)
        w.out.update(f.hex for f in out)
        w.ground = w.ground or any(f.on_ground and not f.hex.startswith(HEX_PREFIX) and aircraft(f)
                                   and haversine_nm(f.lat, f.lon, lat, lon) <= GROUND_NM for f in flights.values())
        w.climbs.update(f.hex for f in flights.values() if not f.on_ground and f.vs_fpm > 300 and aircraft(f)
                        and not f.hex.startswith(HEX_PREFIX) and haversine_nm(f.lat, f.lon, lat, lon) <= CLIMB_OUT_NM
                        and (f.alt_ft or 0.0) - elev_ft <= CLIMB_OUT_AGL and f.hex not in w.out)
        if w.out:
            judged = len(w.climbs) >= CLIMBS_TO_JUDGE or now - w.since >= JUDGE_MAX_S
            # Its own where the feed hears as many taxiing out as it hears climbing out: Dubai's 2 against 4 was taken
            # for its own ("for how big this airport is, barely any live planes on the ground")
            if len(w.out) >= GOOD_GROUND or (judged and len(w.out) >= len(w.climbs)):
                w.on = False
                self._note(icao, False)
                log.info("Traffic: the live feed has %s's departures taxiing out (%d seen, %d climbing out): its own",
                         icao, len(w.out), len(w.climbs))
            elif judged:
                # A little of its ground in the feed: replayed as well, those seen live left out of it.
                w.on = True
                self._note(icao, True)
                log.info("Traffic: the live feed has only some of %s's ground (%d taxiing out, %d climbing out): its real "
                         "departures replayed %d min late as well", icao, len(w.out), len(w.climbs), REPLAY_S / 60)
        elif now - w.since >= (DETECT_S if w.ground else DETECT_EMPTY_S):
            w.on = True
            self._note(icao, True)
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

    @property
    def loading(self) -> str:
        """The airport with real flights put at its gates now (all its departures replayed, or a few beside the live ones)."""
        return self.watch.icao if self.watch is not None else ""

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
            same = d is not None and f.callsign == d.callsign  # (the same aircraft's next flight is another's)
            if same and (d.source == "feed" or d.track):
                if now - d.takeoff_t <= RECORD_S and not f.on_ground and not d.tracked:
                    d.track.append(f)
                if not f.on_ground:
                    continue  # (the real one isn't shown: it's the replay's, later)
            elif airport is not None and self.active and not f.on_ground and f.callsign and f.airline \
                    and f.hex not in self.live_out:  # (seen taxiing out live: it goes on live)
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
            if not hex_ or not callsign or not isinstance(first, (int, float)) or hex_ in self.departures \
                    or hex_ in self.live_out:
                continue  # (one seen taxiing out live was shown then)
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
        if w is None or now - w.asked_t < OPENSKY_EVERY_S:
            return None
        w.asked_t = now
        day = int(now // 86400 * 86400)
        return w.icao, max(day, int(now - OPENSKY_BACK_S)), int(now)

    def arrivals_due(self, now: float) -> tuple[str, int, int] | None:
        """(airport, begin, end) to ask OpenSky who landed, or None."""
        w = self.watch
        if w is None or now - w.arrivals_t < ARRIVALS_EVERY_S:
            return None
        w.arrivals_t = now
        day = int(now // 86400 * 86400)
        return w.icao, max(day, int(now - ARRIVED_BACK_S)), int(now)

    def add_arrivals(self, rows: list[dict], icao: str, now: float, flying: set[str] = frozenset()) -> int:
        """OpenSky's arrivals at ``icao``: the airline flights landed lately, off again since neither in the live feed
        (``flying``: the hexes it has in the air, or moving) nor among the departures known. How many new."""
        new = 0
        for r in sorted(rows, key=lambda r: -(r.get("lastSeen") or 0)):
            hex_, callsign = str(r.get("icao24") or "").lower(), str(r.get("callsign") or "").strip().upper()
            last = r.get("lastSeen")
            if not hex_ or not isinstance(last, (int, float)) or now - last > ARRIVED_BACK_S or hex_ in self.departures \
                    or hex_ in self.live_out or hex_ in flying:
                continue
            if not (len(callsign) >= 4 and callsign[:3].isalpha() and callsign[3].isdigit()):
                continue
            if sum(d.arrived for d in self.departures.values()) >= ARRIVED_MOST:
                break
            self.departures[hex_] = Departure(hex_, callsign, icao, float(last), source="opensky", arrived=True)
            new += 1
        return new

    # --- the gate, the push, the track -----------------------------------------------------------------------

    def track_due(self, now: float) -> list[Departure]:
        """The ones whose real track to ask OpenSky for now: soon to push (or pushed already: loaded late, or flying
        with nobody at its gates), not given one yet."""
        if now < self.tracks_busy_until:
            return []
        # (Beside the live ones, only those at a gate: the rest are never shown)
        states = ("known", "loaded", "pushed") if self.active else ("loaded", "pushed")
        due = [d for d in self.departures.values() if d.state in states and not d.tracked and d.source != "schedule"
               and not d.arrived and d.airport == self.loading and now >= d.push_t - TRACK_BEFORE_S and now - d.track_asked >= TRACK_AGAIN_S]
        return sorted(due, key=lambda d: d.push_t)

    def set_track(self, d: Departure, path: list) -> bool:
        """OpenSky's track for ``d`` (its "path": [time, lat, lon, metres, track, on the ground]), its corners joined up
        a position every ``TRACK_STEP_S``. Kept over the feed's own when it goes on longer. Whether it was."""
        flights = track_flights(d, path)
        if not flights or (d.track and flights[-1].t - flights[0].t <= d.track[-1].t - d.track[0].t):
            return False
        d.track, d.tracked = flights, True
        return True

    def to_load(self, now: float) -> list[Departure]:
        """Those due at their gates now, soonest push first (a push long gone by isn't loaded)."""
        due = [d for d in self.departures.values() if d.state == "known" and d.load_t <= now
               and d.push_t >= now - LATE_S and d.airport == self.loading]
        if not self.active:  # beside the live ones: not those shown live, and only so many
            there = sum(d.state == "loaded" and not d.arrived for d in self.departures.values())
            due = [d for d in due if d.hex not in self.live_out]
            room = max(0, TOPUP_MOST - there)
            leaving = sorted((d for d in due if not d.arrived), key=lambda d: d.push_t)[:room]
            due = leaving + [d for d in due if d.arrived]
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
                    or (not d.arrived and now - d.takeoff_t > REPLAY_S + RECORD_S + 1800):
                del self.departures[hex_]


def track_flights(d: Departure, path: list) -> list[Flight]:
    """A track's corners (OpenSky's [time, lat, lon, baro metres, true track, on the ground]) as positions every
    ``TRACK_STEP_S``, with the speed, the climb and the way it's going worked out between them, as the feed has them."""
    points = sorted((p for p in path if isinstance(p, list) and len(p) >= 6 and p[1] is not None and p[2] is not None),
                    key=lambda p: p[0])
    out: list[Flight] = []
    for a, b in zip(points, points[1:]):
        dt = b[0] - a[0]
        if dt <= 0:
            continue
        nm = haversine_nm(a[1], a[2], b[1], b[2])
        gs = nm / dt * 3600.0
        alt_a, alt_b = (a[3] or 0.0) * 3.28084, (b[3] or 0.0) * 3.28084
        vs = (alt_b - alt_a) / dt * 60.0
        track = bearing_deg(a[1], a[2], b[1], b[2]) if nm > 0.01 else float(a[4] or 0.0)
        steps = max(1, int(dt // TRACK_STEP_S))
        for i in range(steps):
            k = i / steps
            ground = bool(a[5]) and (bool(b[5]) or k < 0.5)
            out.append(Flight(hex=d.hex, callsign=d.callsign, registration=d.registration, type=d.type,
                              category=d.category or "A3", lat=a[1] + (b[1] - a[1]) * k, lon=a[2] + (b[2] - a[2]) * k,
                              alt_ft=None if ground else alt_a + (alt_b - alt_a) * k, on_ground=ground, gs_kt=gs,
                              track=track, vs_fpm=0.0 if ground else vs, squawk="", t=a[0] + dt * k))
    if out:
        last = points[-1]
        out.append(replace(out[-1], lat=last[1], lon=last[2], t=float(last[0]), on_ground=bool(last[5]),
                           alt_ft=None if last[5] else (last[3] or 0.0) * 3.28084))
    return out


def opensky_track(hex_: str, t: float, fetch=_get) -> list | str | None:
    """OpenSky's track of the flight ``hex_`` was on at ``t`` (its "path"), "busy" when it said so, None when it had
    none or didn't answer. Public, no account."""
    try:
        got = fetch(TRACK_URL.format(hex=hex_, t=int(t)), timeout_s=20.0)
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            return "busy"
        log.info("Traffic: OpenSky's track of %s: HTTP %s", hex_, exc.code)
        return None
    except (OSError, ValueError, urllib.error.URLError) as exc:
        log.info("Traffic: OpenSky's track of %s didn't come (%s)", hex_, exc)
        return None
    path = got.get("path") if isinstance(got, dict) else None
    return path if isinstance(path, list) and path else None


def opensky_arrivals(icao: str, begin: int, end: int, fetch=_get) -> list[dict] | None:
    """OpenSky's flights that landed at ``icao`` between ``begin`` and ``end``, or None when it didn't answer (nobody
    there is "not found"). Public, no account."""
    try:
        rows = fetch(ARRIVALS_URL.format(icao=icao, begin=begin, end=end), timeout_s=20.0)
    except (OSError, ValueError, urllib.error.URLError) as exc:
        log.info("Traffic: OpenSky's arrivals at %s didn't come (%s)", icao, exc)
        return None
    return rows if isinstance(rows, list) else []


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
