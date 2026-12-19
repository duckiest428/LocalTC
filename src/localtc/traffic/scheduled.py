"""Real scheduled flights where the live feed hears next to nobody: its arrivals, its departures and the ones at the gates.

The free ADS-B sources are thin or blind round some of the world's busiest airports: four aircraft within sixty miles of Dubai
at two in the morning, its rush hour, and nobody on its ground. Which flights fly there is public: the Virtual Radar Server
project's list of flight numbers and their routes (github.com/vradarserver/standing-data, CC0, no key, no account), a file an
airline, kept on this PC for a month. When they fly isn't in it, so LocalTC spaces them as busy as an airport that size is at
that hour. Each is a real flight number on its real route, in its airline's colours, on a type the airline has that flies that
far.

Only ever the shortfall: the real flights the feed has are counted first (arrivals on their way in, departures at the gates and
taxiing out), and where they're enough nobody's added. One added is from then on as a live one is: flown in, landed, parked,
pushed back and taken off by LocalTC, spoken to by ATC.
"""

import logging
import math
import random
import re
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from localtc.sim_api.geo import advance, bearing_deg, haversine_nm
from localtc.traffic.airlines import COUNTRY, HUBS, country_airlines
from localtc.traffic.feed import USER_AGENT, Flight, Route
from localtc.traffic.models import size_of
from localtc.traffic.replayed import HEX_PREFIX, REPLAY_S, TAXI_S, Departure

log = logging.getLogger(__name__)

ROUTES_URL = "https://raw.githubusercontent.com/vradarserver/standing-data/main/routes/schema-01/{first}/{airline}-all.csv"
KEPT_S = 30 * 86400.0  # an airline's file on this PC is good for this long
AIRLINES_MOST = 24  # an airport's airlines asked for, its own first
CALLSIGN = re.compile(r"[A-Z]{3}\d{1,4}[A-Z]{0,2}")
HEX = HEX_PREFIX + "s"  # a scheduled arrival's hex: never a real one's
FEED_FIRST_S = 12.0  # the live feed's word first, this long after the traffic comes on
# Movements an hour each way, by its airliner gates; the small hours quieter, except where they're the rush hour
PER_GATE, LEAST, MOST = 0.22, 3.0, 32.0
NIGHT_HOURS, NIGHT_SHARE = (0.0, 5.0), 0.35
NIGHT_HUBS = ("OM", "OT", "OB", "OK", "OE", "OO", "VI", "VA", "VO", "OP")  # the Gulf's and India's: two in the morning is a peak
ARRIVING_MIN = 11.0  # an arrival's on the way in about this long, from 40 miles out
ARRIVALS_MOST, ARRIVALS_FLYING_IN = 7, 3  # in the air at once; the user on the way in themselves: they're in the line too
GATES_OUT, GATES_IN = 10, 8  # waiting to go at the gates, and come in a while ago, at a hub
FIRST_NM = (11.0, 18.0, 25.0, 32.0)  # the first lot of arrivals: somebody lands in a few minutes
FROM_NM = 38.0
FIRST_PUSH_MIN = (1.5, 4.0, 7.0, 10.0, 14.0, 18.0, 23.0, 28.0, 34.0, 40.0)
CLEAR_OF_USER_NM = 7.0
HOME_SHARE = 1.8  # the airport's own airline is seen this much more than its list of numbers says
NARROW_NM, REGIONAL_NM = 3100.0, 1300.0  # as far as a single-aisle (a regional) type is sent
HISTORY_EVERY_S, HISTORY_BACK_S = 5.0, 60.0


@dataclass(frozen=True)
class Scheduled:
    callsign: str
    origin: str  # the leg's: where it comes here from, or here
    destination: str

    @property
    def airline(self) -> str:
        return self.callsign[:3]


def read_routes(text: str, icao: str) -> tuple[list[Scheduled], list[Scheduled]]:
    """(arrivals, departures) at ``icao`` in an airline's file: "UAE107,UAE,107,UAE,OMDB-LCLK-LMML"."""
    came, went = [], []
    for line in text.lstrip("\ufeff").splitlines()[1:]:
        if icao not in line:
            continue
        parts = line.strip().split(",")
        if len(parts) < 5 or not CALLSIGN.fullmatch(parts[0]):
            continue
        stops = parts[4].split("-")
        for a, b in zip(stops, stops[1:]):
            if b == icao and a != icao:
                came.append(Scheduled(parts[0], a, b))
            elif a == icao and b != icao:
                went.append(Scheduled(parts[0], a, b))
    return came, went


def _text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=20.0) as response:
        return response.read().decode("utf-8-sig", "replace")


def airlines_for(icao: str, painted: set[str]) -> list[str]:
    """Whose files to look in for ``icao``'s flights: its based airlines, its country's, then the world's bigger ones nearest
    first (by their hub), those with a livery installed (``painted``; none known: all of them)."""
    from localtc.airports.world import world_airport

    here = world_airport(icao)
    out = [*HUBS.get(icao, ()), *country_airlines(icao)]
    far: dict[str, float] = {}
    for hub, based in HUBS.items():
        there = world_airport(hub)
        miles = haversine_nm(here.lat, here.lon, there.lat, there.lon) if here is not None and there is not None else 5000.0
        for a in based:
            far[a] = min(far.get(a, 1e9), miles)
    for based in COUNTRY.values():
        for a in based:
            far.setdefault(a, 6000.0)
    out += sorted(far, key=lambda a: far[a])
    return [a for a in dict.fromkeys(out) if not painted or a in painted][:AIRLINES_MOST]


class Timetable:
    """The flight numbers at one airport, an airline's file at a time (fetched off the event loop by the service)."""

    def __init__(self, directory: Path | None = None, fetch=_text) -> None:
        self.directory, self._fetch = directory, fetch
        self.icao = ""
        self.todo: list[str] = []
        self.arrivals: list[Scheduled] = []
        self.departures: list[Scheduled] = []

    def at(self, icao: str, painted: set[str]) -> None:
        if icao != self.icao:
            self.icao, self.arrivals, self.departures = icao, [], []
            self.todo = airlines_for(icao, painted)

    def load_next(self) -> None:
        """The next airline's file read (from this PC, or fetched): blocking."""
        if not self.todo:
            return
        icao, airline = self.icao, self.todo.pop(0)
        text = self._file(airline)
        if text and icao == self.icao:
            came, went = read_routes(text, icao)
            self.arrivals = self.arrivals + came
            self.departures = self.departures + went
        if not self.todo:
            log.info("Traffic: %d arriving and %d departing flight numbers known at %s", len(self.arrivals), len(self.departures), icao)

    def _file(self, airline: str) -> str:
        path = self.directory / f"{airline}.csv" if self.directory is not None else None
        try:
            if path is not None and path.is_file() and time.time() - path.stat().st_mtime < KEPT_S:
                return path.read_text(encoding="utf-8")
            text = self._fetch(ROUTES_URL.format(first=airline[0], airline=airline))
            if path is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            return text
        except urllib.error.HTTPError as exc:
            log.info("Traffic: no flight numbers of %s's: HTTP %s", airline, exc.code)
        except (OSError, ValueError) as exc:
            log.info("Traffic: %s's flight numbers didn't come (%s)", airline, exc)
            if path is not None and path.is_file():
                try:
                    return path.read_text(encoding="utf-8")  # (an old one's better than none)
                except OSError:
                    pass
        return ""


class ScheduleFill:
    """The shortfall at the user's airport made up, a second at a time (``TrafficManager.tick``)."""

    def __init__(self, manager: Any, timetable: Timetable | None = None) -> None:
        self.m = manager
        self.timetable = timetable or Timetable()
        self.routes: dict[str, Route] = {}  # the ones added: their legs, over what the route database has
        self.flying: dict[str, Flight] = {}  # arrivals on their way in, until LocalTC flies their approach
        self._icao = ""
        self._since = 0.0
        self._next_in = self._last_push = 0.0
        self._noted = -1e9
        self._started = {"in": False, "out": False}

    # --- how busy it should be ---------------------------------------------------------------------------------------

    def per_hour(self, icao: str) -> float:
        m = self.m
        rate = min(MOST, max(LEAST, len(m._gate_like(icao)) * PER_GATE))
        hour = m._local_hour(m.airports[icao].lon)
        if NIGHT_HOURS[0] <= hour < NIGHT_HOURS[1] and not icao.startswith(NIGHT_HUBS):
            rate *= NIGHT_SHARE
        return rate

    # --- a second ----------------------------------------------------------------------------------------------------

    def tick(self, now: float, icao: str, on_ground_there: bool, arriving: bool) -> None:
        """``icao``: the airport the user's at, or coming in to (``arriving``)."""
        self._carry_on(now)
        m = self.m
        if not icao or not any(p.kind.startswith("gate") for p in m.airports[icao].parking):
            return
        if icao != self._icao:
            self._icao, self._since = icao, now
            self._next_in, self._last_push, self._started = now, 0.0, {"in": False, "out": False}
        self.timetable.at(icao, m.picker.airlines())
        if now - self._since < FEED_FIRST_S or not (on_ground_there or arriving):
            return
        if self.timetable.arrivals:
            self._arrivals(now, icao, arriving)
        if self.timetable.departures:
            self._gates(now, icao)

    def _carry_on(self, now: float) -> None:
        """The arrivals on their way in, until LocalTC has them on its approach: straight for the field, coming down."""
        m = self.m
        for hex_, f in list(self.flying.items()):
            plane = m.planes.get(f"live:{hex_}")
            a = m.airports.get(self.routes[f.callsign].destination) if f.callsign in self.routes else None
            if a is None or (plane is not None and plane.mode != "live") or haversine_nm(f.lat, f.lon, a.lat, a.lon) < 3.0:
                del self.flying[hex_]
                continue
            self.flying[hex_] = f = self._moved(f, a, now - f.t) if now > f.t else f
            m.flights[hex_] = f
            m._moved_t[hex_] = m._reported_t[hex_] = now
            seen = m.history.setdefault(hex_, [])
            if not seen or now - seen[-1].t >= HISTORY_EVERY_S:
                seen.append(f)
                while len(seen) > 2 and now - seen[1].t > HISTORY_BACK_S * 2:
                    seen.pop(0)

    @staticmethod
    def _moved(f: Flight, a: Any, dt: float) -> Flight:
        lat, lon, *_ = advance(f.lat, f.lon, f.track, f.gs_kt, 0.0, dt)
        d = haversine_nm(lat, lon, a.lat, a.lon)
        alt = max(a.elev_ft + 2500.0, min(f.alt_ft or 0.0, _height(d, a.elev_ft))) if dt > 0 else _height(d, a.elev_ft)
        return replace(f, lat=lat, lon=lon, alt_ft=alt, gs_kt=_speed(alt, a.elev_ft), t=f.t + dt,
                       track=bearing_deg(lat, lon, a.lat, a.lon))

    # --- the arrivals --------------------------------------------------------------------------------------------------

    def _arrivals(self, now: float, icao: str, arriving: bool) -> None:
        m = self.m
        if now < self._next_in:
            return
        rate = self.per_hour(icao)
        most = ARRIVALS_FLYING_IN if arriving else ARRIVALS_MOST
        want = max(1, min(most, round(rate / 60.0 * ARRIVING_MIN)))
        here = self.coming_in(icao)
        if here >= want:
            self._next_in = now + 10.0
            return
        first = not self._started["in"]
        k = min(here, len(FIRST_NM) - 1)
        d = FIRST_NM[k] if first else FROM_NM
        if first and here + 1 >= min(want, len(FIRST_NM)):
            self._started["in"] = True
        if self._come_in(now, icao, d, real=here):
            self._next_in = now + (1.0 if not self._started["in"] else 3600.0 / rate * random.uniform(0.5, 1.1))

    def coming_in(self, icao: str) -> int:
        """How many are on their way in to ``icao`` now: the real ones the feed has, the ones LocalTC is landing."""
        m, keys = self.m, {f"live:{h}" for h in self.flying}
        a = m.airports[icao]
        for hex_, f in m.flights.items():
            if f.on_ground or f.hex.startswith(HEX_PREFIX):
                continue
            d = haversine_nm(f.lat, f.lon, a.lat, a.lon)
            if d > 40.0 or not f.airline or f.vs_fpm > 300 or (f.vs_fpm > -300 and (f.alt_ft or 0.0) > 8000.0):
                continue
            # (Its route not looked up yet: pointed this way and no higher than one coming down to here)
            r = m.routes(f.callsign)
            toward = abs(((bearing_deg(f.lat, f.lon, a.lat, a.lon) - f.track + 540) % 360) - 180) < 100
            if r.destination == icao if r is not None and r.destination else \
                    toward and (f.alt_ft or 0.0) - a.elev_ft <= d * 450.0 + 3000.0:
                keys.add(f"live:{hex_}")
        for key, p in m.planes.items():
            if p.local is not None and not p.local.on_ground and p.mode in ("approach", "landing", "go_around") \
                    and p.local.runway is not None and p.local.runway[0] == icao:
                keys.add(key)
        return len(keys)

    def _come_in(self, now: float, icao: str, miles: float, real: int) -> bool:
        m = self.m
        a = m.airports[icao]
        s = self._pick(self.timetable.arrivals, now)
        if s is None:
            return False
        kind = self._type(s.airline, s.origin, icao, s.callsign)
        if not kind:
            return False
        rng = random.Random(zlib.crc32(f"{s.callsign}{int(now // 3600)}".encode()))
        there = _where(s.origin)
        way = (bearing_deg(a.lat, a.lon, *there) if there is not None else rng.uniform(0, 360)) + rng.uniform(-20, 20)
        lat, lon, *_ = advance(a.lat, a.lon, way % 360, miles / 0.1, 0.0, 360.0)  # (that many miles out)
        if m.own is not None and haversine_nm(lat, lon, m.own.lat, m.own.lon) < CLEAR_OF_USER_NM:
            return False
        hex_ = f"{HEX}{s.callsign.lower()}"
        alt = _height(miles, a.elev_ft)
        f = Flight(hex=hex_, callsign=s.callsign, registration="", type=kind, category="A5" if size_of(kind) == "heavy" else "A3",
                   lat=lat, lon=lon, alt_ft=alt, on_ground=False, gs_kt=_speed(alt, a.elev_ft),
                   track=bearing_deg(lat, lon, a.lat, a.lon), vs_fpm=-1300.0, squawk="", t=now)
        self.routes[s.callsign] = Route(s.origin, icao, "")
        self.flying[hex_] = f
        # (Shown some seconds behind what's known of them, as the live ones are: where it's been meanwhile)
        back = []
        for k in range(int(HISTORY_BACK_S / HISTORY_EVERY_S), -1, -1):
            ago = k * HISTORY_EVERY_S
            blat, blon, *_ = advance(lat, lon, (f.track + 180) % 360, f.gs_kt, 0.0, ago)
            back.append(replace(f, lat=blat, lon=blon, alt_ft=alt + 1300.0 * ago / 60.0, t=now - ago))
        m.history[hex_] = back
        m.flights[hex_] = f
        m._moved_t[hex_] = m._reported_t[hex_] = now
        m._heard_t.setdefault(hex_, now)
        m._flew.add(hex_)
        m._did(f"{s.callsign} ({kind}) due in from {s.origin}: its schedule, {real} others on the way in")
        return True

    # --- the gates and the departures -----------------------------------------------------------------------------------

    def _gates(self, now: float, icao: str) -> None:
        """Enough of them at the gates, the first to push in a minute or two and the rest spread out behind it; and some that
        came in a while ago."""
        m, r = self.m, self.m.replays
        if r.mode == "off" or r.watch is None or r.watch.icao != icao:
            return
        rate = self.per_hour(icao)
        size = min(1.0, rate / 20.0)
        want_out, want_in = max(2, round(GATES_OUT * size)), max(1, round(GATES_IN * size))
        ours = [d for d in r.departures.values() if d.state in ("known", "loaded") and d.airport == icao]
        going = [d for d in ours if not d.arrived and (d.source == "schedule" or now >= d.load_t)]
        real = sum(1 for p in m.planes.values() if p.live and p.mode == "parked" and not p.key.startswith(f"live:{HEX_PREFIX}")
                   and p.spot is not None and p.spot[0] == icao)
        out = sum(1 for p in m.planes.values() if p.live and p.mode == "taxi_out")
        n = len(going) + real + max(0, out - 2)
        first = not self._started["out"]
        while n < want_out:
            s = self._pick(self.timetable.departures, now)
            kind = self._type(s.airline, s.destination, icao, s.callsign) if s is not None else ""
            if not kind:
                break
            if first:
                push = now + FIRST_PUSH_MIN[min(n, len(FIRST_PUSH_MIN) - 1)] * 60.0
            else:
                push = max(now + 12 * 60.0, self._last_push + 3600.0 / rate * random.uniform(0.6, 1.4))
            self._last_push = max(self._last_push, push)
            self._add(s, kind, icao, takeoff_t=push - REPLAY_S + TAXI_S)
            n += 1
        self._started["out"] = True
        came = sum(d.arrived for d in ours) + real
        while came < want_in and self.timetable.arrivals:
            s = self._pick(self.timetable.arrivals, now)
            kind = self._type(s.airline, s.origin, icao, s.callsign) if s is not None else ""
            if not kind:
                break
            self._add(s, kind, icao, takeoff_t=now, arrived=True)
            came += 1

    def _add(self, s: Scheduled, kind: str, icao: str, *, takeoff_t: float, arrived: bool = False) -> None:
        hex_ = f"s{s.callsign.lower()}"
        self.routes[s.callsign] = Route(s.origin, s.destination, "")
        self.m.replays.departures[hex_] = Departure(
            hex_, s.callsign, icao, takeoff_t, kind, "", "A5" if size_of(kind) == "heavy" else "A3",
            "" if arrived else s.destination, source="schedule", looked=True, arrived=arrived)

    # --- which flight, on what -----------------------------------------------------------------------------------------

    def _pick(self, rows: list[Scheduled], now: float) -> Scheduled | None:
        """One of them nobody's flying already: the based airlines as often as they fly there, the others now and then."""
        m = self.m
        used = {f.callsign for f in m.flights.values()} | {p.callsign for p in m.planes.values()} \
            | {d.callsign for d in m.replays.departures.values()} | {"".join(m.atc.user_callsign().split()).upper()} | set(self.routes)
        by: dict[str, list[Scheduled]] = {}
        for s in rows:
            if s.callsign not in used:
                by.setdefault(s.airline, []).append(s)
        if not by:
            return None
        airlines = sorted(by)
        home = HUBS.get(self._icao, ("",))[0]
        airline = random.choices(airlines, weights=[len(by[a]) ** 0.7 * (HOME_SHARE if a == home else 1.0) for a in airlines])[0]
        # (Plain flight numbers, "UAE5", before a day's own callsigns, "UAE12JQ": the list keeps years of those)
        plain = [s for s in by[airline] if s.callsign[3:].isdigit()]
        return random.choice(plain if plain and random.random() < 0.8 else by[airline])

    def _type(self, airline: str, other: str, icao: str, seed: str) -> str:
        """An aircraft the airline has, in its colours, that flies that far: "" for none installed."""
        types = self.m.picker.fleet(airline)
        there, here = _where(other), _where(icao)
        miles = haversine_nm(*there, *here) if there is not None and here is not None else 800.0
        fits = [t for t in types if (size_of(t) == "heavy") or (size_of(t) == "medium" and miles <= NARROW_NM)
                or (size_of(t) == "small" and miles <= REGIONAL_NM)]
        if miles < REGIONAL_NM and any(size_of(t) != "heavy" for t in fits):
            fits = [t for t in fits if size_of(t) != "heavy"]  # (an hour away: its single-aisles, where it has any)
        return sorted(fits)[zlib.crc32(seed.encode()) % len(fits)] if fits else ""


def _height(miles: float, elev_ft: float) -> float:
    return elev_ft + min(15000.0, 1500.0 + miles * 300.0)


def _speed(alt_ft: float, elev_ft: float) -> float:
    return 250.0 if alt_ft - elev_ft < 10000 else 290.0


def _where(icao: str) -> tuple[float, float] | None:
    from localtc.airports.world import world_airport

    a = world_airport(icao)
    return (a.lat, a.lon) if a is not None else None


__all__ = ["ScheduleFill", "Scheduled", "Timetable", "airlines_for", "read_routes"]
