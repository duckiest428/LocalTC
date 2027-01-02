"""Emergencies: the nearest suitable airport, and vectors to it.

With an emergency declared far from the destination, ATC looks for somewhere closer to land:

- **Candidates** are the airports the engine has the layout of: the origin, the destination, and the ones
  around the aircraft. The sim lists those (``NearbyAirports``, every minute); the moment an emergency is
  declared, the engine asks for their layouts, nearest first.
- **Suitable** means a hard runway long enough for the aircraft, from its weight (``runway_needed_ft``):
  2,500 ft for a light single, 8,500 ft for a heavy.
- **Best** is the nearest, with an ILS and a tower each counting as a few miles closer. At nearly the same
  distance, the airport that can bring the aircraft in on instruments, with the fire trucks on the field,
  wins.

A few seconds after the emergency, once the layouts are in, ATC offers it: "you are number one. The
nearest suitable airport is Yuma, 38 miles southeast, runway 21R, 13,300 feet, ILS. Say intentions." The
destination still gets "cleared direct" when it's close (``KEEP_DESTINATION_NM``) or nothing suitable is
much closer (``CLOSER_BY_NM``).

The pilot asks for it ("request vectors to the nearest suitable airport"), or names another ("divert to
Blythe"). The diversion airport becomes the destination, and ATC turns the aircraft towards it with a
descent at the pilot's discretion. A new heading follows whenever the aircraft is well off the way there,
until approach clears the approach and tower the landing, as for any arrival (sooner, in an emergency).
"""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from localtc.atc_core.airport import AirportGeometry
from localtc.atc_core.airport.classes import bearing_words
from localtc.atc_core.phraseology import speech
from localtc.sim_api import NearbyAirport, NearbyAirports, OwnshipState
from localtc.sim_api.geo import bearing_deg, haversine_nm

if TYPE_CHECKING:
    from localtc.atc_core.airport.geometry import RunwayEndGeometry
    from localtc.atc_core.facilities import Facility
    from localtc.atc_core.readback import Interpretation
    from localtc.atc_core.values import Phrase

FETCH_AT_ONCE = 8  # airports around the aircraft whose layouts are asked for at a time
SERVED_AT_ONCE = 4  # ... and the airline airports nearest, as well (the sim's nearest eight were strips and an air base)
RANGE_NM = 150.0  # how far ATC looks for a diversion
KEEP_DESTINATION_NM = 40.0  # the destination this close is where the flight goes
CLOSER_BY_NM = 20.0  # somewhere else is offered only when it's at least this much closer than the destination
ILS_BONUS_NM, TOWER_BONUS_NM = 8.0, 5.0  # an ILS, and a tower, each count as this much closer
SERVED_NM = 25.0  # an airport with airline service counts as this much closer (its fire cover, its handling, a way on)
MILITARY_NM = 150.0  # an air base counts as this much further: an airliner goes there only with nowhere else
# (A passenger who'd fainted sent an Azur Air 757 to Kamensk-Uralskiy Air Base: "us diverting to an airbase makes no
# sense"; a civil airport was close by.)
MILITARY = re.compile(r"\b(?:air ?base|AB|AFB|ARB|NAS|NAF|military|air force|naval|army|RAF|RAAF|RCAF|aviabase|"
                      r"airbase)\b", re.I)
# The weather there (its METAR, else the sim's), and a way down through it: an airport under 500 ft or a mile counts
# as this much further, one in cloud with no instrument approach at all as this much (Holley Mountain Airpark, an RNAV
# into zero visibility, was picked with an ILS field in good weather close by); an instrument approach counts as closer.
WEATHER_BAD_NM, NO_APPROACH_IMC_NM, APPROACH_BONUS_NM = 60.0, 80.0, 6.0
# A diversion with no emergency goes on the way: an airport behind counts as this share of its distance further (the
# flight that wanted somewhere east was offered Huntsville, 50 miles west).
BEHIND_SHARE, BEHIND_DEG = 0.6, 100.0
# Words of half the airports' names: never what tells one airport from another ("Batesville Regional" was Millington
# Regional Jetport, "Searcy County" was Ozark-Franklin County).
GENERIC_NAME_WORDS = {"regional", "rgnl", "county", "municipal", "muni", "mun", "international", "intl", "airport",
                      "field", "memorial", "meml", "airpark", "executive", "exec", "national", "city", "air", "park",
                      "airfield", "aerodrome", "airstrip", "jetport", "metropolitan", "metro", "valley", "lake", "new",
                      "north", "south", "east", "west", "saint", "fort", "port", "base", "station", "landing", "strip"}
# The pilot taking the airport ATC offered, in so many words.
ACCEPTS = re.compile(r"\b(?:(?:we|i)(?:'ll| will)? take|we'll go|accept|as you suggested|that one|sounds good)\b", re.I)
# A call that names another airport to land at, in the air: a diversion, whatever else it says ("requesting approach to
# Kilo Bravo Victor X-ray" got "say again").
DIVERT_WORDS = {"divert", "diverting", "diversion", "approach", "land", "landing"}
PHONETIC_LETTERS = {"alpha": "a", "alfa": "a", "bravo": "b", "charlie": "c", "delta": "d", "echo": "e", "foxtrot": "f",
                    "golf": "g", "hotel": "h", "india": "i", "juliet": "j", "juliett": "j", "kilo": "k", "lima": "l",
                    "mike": "m", "november": "n", "oscar": "o", "papa": "p", "quebec": "q", "romeo": "r",
                    "sierra": "s", "tango": "t", "uniform": "u", "victor": "v", "whiskey": "w", "xray": "x",
                    "yankee": "y", "zulu": "z", "zero": "0", "one": "1", "two": "2", "three": "3", "tree": "3",
                    "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "niner": "9"}


def code_candidates(text: str) -> list[str]:
    """Airport codes the words could be: a code as written ("KBVX", "4A5"), or spelled a letter or a digit at a time
    ("Kilo Bravo Victor X-ray", "K4, A5"), with a US code's K left off as well (K4A5: 4A5)."""
    written = re.findall(r"[A-Za-z0-9]+", (text or "").replace("X-ray", "xray").replace("x-ray", "xray").replace("X-Ray", "xray"))
    out: list[str] = []
    run: list[str] = []
    for raw in written + [""]:
        w = raw.lower()
        spelled = len(w) == 1 or (len(w) == 2 and any(c.isdigit() for c in w))  # "k4", "a5"; not "so", "we"
        piece = PHONETIC_LETTERS.get(w, w if spelled else None)
        if piece is not None:
            run.append(piece)
            continue
        joined = "".join(run)
        for i in range(len(joined)):
            for size in (4, 3):
                if i + size <= len(joined):
                    out.append(joined[i:i + size])
        run = []
        # A code as written: letters and digits ("4A5"), or four capitals ("KBVX"; "will" and "take" are words, and
        # airports' codes too, in Indonesia and Papua New Guinea)
        if 3 <= len(w) <= 4 and any(c.isdigit() for c in w) and any(c.isalpha() for c in w) \
                or len(w) == 4 and raw.isalpha() and raw.isupper():
            out.append(w)
    found = []
    for code in out:
        code = code.upper()
        found.append(code)
        if len(code) == 4 and code[0] == "K" and any(c.isdigit() for c in code[1:]):
            found.append(code[1:])
    return list(dict.fromkeys(found))


def spelled_code(text: str) -> str | None:
    """A four-letter code spelled out in the spelling alphabet and nothing else ("Kilo Bravo Victor X-ray"): an airport
    code however few know it."""
    words = re.findall(r"[a-z0-9]+|[.,;]", (text or "").lower().replace("x-ray", "xray"))
    run: list[str] = []
    for w in words + [""]:
        letter = PHONETIC_LETTERS.get(w, "")
        if letter.isalpha():
            run.append(letter)
            continue
        if len(run) == 4:
            return "".join(run).upper()
        run = []  # (a digit, a stop or any other word ends it: "4 Charlie Tango" is the callsign's)
    return None


NEAREST = "*"  # ``DiversionState.waiting`` for the airports around, not one named
OFFER_WAIT_S = 15.0  # waiting this long at most for the layouts before saying what is known
VECTOR_UNTIL_NM = 12.0  # inside this, approach's vectors onto the final, or tower, take over (from FINAL_GATE_NM with approach)
REVECTOR_DEG = 20.0  # this far off the way to the airport, a new heading
REVECTOR_GAP_S = 60.0
FINAL_GATE_NM = 40.0  # inside this, vectors aim for the final of the runway to expect, not the field
DESCENT_FT_PER_NM = 318  # a three degree path down
RADAR = ("departure", "center", "approach")

# MSFS runway SURFACE codes that are no place for an emergency landing: grass, water, snow, ice, dirt, sand, ...
SOFT_SURFACES = {1, 2, 3, 5, 6, 7, 8, 9, 11, 12, 13, 14, 20, 21, 22, 24}
M_TO_FT = 3.28084


def runway_needed_ft(gross_weight_lb: float | None) -> int:
    """The shortest runway worth sending the aircraft to, from its weight (unknown: a mid-size aircraft)."""
    if not gross_weight_lb:
        return 5000
    for heaviest, needed in ((6000, 2500), (12500, 3500), (41000, 5000), (150000, 6000), (300000, 7500)):
        if gross_weight_lb <= heaviest:
            return needed
    return 8500


@dataclass(frozen=True)
class Diversion:
    icao: str
    name: str  # as ATC says it: "Yuma", "Palm Springs"
    distance_nm: float
    bearing: str  # where it is from the aircraft: "southeast"
    runway: str  # the runway end to expect
    runway_ft: int
    ils: bool
    towered: bool
    score: float  # distance, less the bonuses: lower is better


def _end_score(end: "RunwayEndGeometry", wind_dir_true: float, wind_kt: float) -> tuple[float, int, float]:
    headwind = wind_kt * math.cos(math.radians(wind_dir_true - end.heading_true)) if wind_kt >= 5 else 0.0
    return round(headwind), int(end.has_ils), end.runway.runway.length_m


def _weather_nm(geo: AirportGeometry, weather: Any) -> float:
    """What the weather there costs, as miles further (``WEATHER_BAD_NM``, ``NO_APPROACH_IMC_NM``), less the bonus for
    an instrument approach. ``weather``: its METAR or the sim's sample there (``visibility_sm``, ``ceiling_ft``)."""
    approaches = bool(geo.airport.approaches) or any(e.has_ils for e in geo.ends)
    nm = -APPROACH_BONUS_NM if approaches else 0.0
    if weather is None:
        return nm
    vis, ceiling = getattr(weather, "visibility_sm", None), getattr(weather, "ceiling_ft", None)
    if (vis is not None and vis < 1.0) or (ceiling is not None and ceiling < 500):
        nm += WEATHER_BAD_NM
    if not approaches and ((vis is not None and vis < 3.0) or (ceiling is not None and ceiling < 1000)):
        nm += NO_APPROACH_IMC_NM
    return nm


def diversion_at(geo: AirportGeometry, lat: float, lon: float, need_ft: int, wind: tuple[float, float] = (0.0, 0.0),
                 served: bool = False, weather: Any = None, track: float | None = None) -> Diversion | None:
    """``geo`` as a diversion from (lat, lon), or None when no runway there is hard and long enough. ``track``: the way
    the flight's going, for one with no emergency (an airport behind it counts as further)."""
    usable = [e for e in geo.ends if e.runway.runway.surface not in SOFT_SURFACES
              and e.runway.runway.length_m * M_TO_FT >= need_ft]
    if not usable:
        return None
    end = max(usable, key=lambda e: _end_score(e, *wind))
    airport = geo.airport
    ils = any(e.has_ils for e in usable) or any(a.kind == "ils" for a in airport.approaches)
    towered = bool(airport.frequencies_of("tower"))
    distance = haversine_nm(lat, lon, airport.lat, airport.lon)
    behind = 0.0
    if track is not None and distance > 5.0:
        off = abs(((bearing_deg(lat, lon, airport.lat, airport.lon) - track) + 180) % 360 - 180)
        behind = BEHIND_SHARE * distance if off > BEHIND_DEG else 0.0
    return Diversion(icao=airport.icao, name=speech.airport_name(airport.name, airport.icao), distance_nm=distance,
                     bearing=bearing_words(lat, lon, airport.lat, airport.lon), runway=end.ident,
                     runway_ft=round(end.runway.runway.length_m * M_TO_FT), ils=ils, towered=towered,
                     score=distance - (ILS_BONUS_NM if ils else 0.0) - (TOWER_BONUS_NM if towered else 0.0)
                     + (MILITARY_NM if MILITARY.search(airport.name or "") else 0.0) - (SERVED_NM if served else 0.0)
                     + _weather_nm(geo, weather) + behind)


def diversions(airports: Iterable[AirportGeometry], lat: float, lon: float, need_ft: int,
               wind: tuple[float, float] = (0.0, 0.0), *, within_nm: float = RANGE_NM,
               weather: dict[str, Any] | None = None, track: float | None = None) -> list[Diversion]:
    """The suitable airports within range, best first. ``weather``: each airport's (``_weather_nm``)."""
    served = airline_airports()
    weather = weather or {}
    found = [d for geo in airports
             if (d := diversion_at(geo, lat, lon, need_ft, wind, geo.airport.icao in served,
                                   weather.get(geo.airport.icao), track)) is not None
             and d.distance_nm <= within_nm]
    return sorted(found, key=lambda d: (d.score, d.distance_nm))


def airline_airports() -> frozenset[str]:
    """The world's airports with airline service (airports/world.py)."""
    from localtc.airports.world import world

    return frozenset(a.icao for a in world())


@dataclass
class DiversionState:
    nearby: tuple[NearbyAirport, ...] = ()  # the sim's latest list of the airports around
    fetching: set[str] = field(default_factory=set)  # layouts asked for, for a diversion
    offer_due_t: float | None = None  # the offer waits for the layouts until then
    offered: str | None = None  # the airport ATC suggested
    asked: bool = False  # the pilot asked for a diversion along with the emergency
    asked_fix: str | None = None  # ... to this airport (None: the nearest suitable)
    target: str | None = None  # the airport the flight is diverting to
    original: str | None = None  # the destination before the diversion (where a cancelled one goes back to)
    vector_t: float = -math.inf  # when ATC last gave a heading towards it
    waiting: str | None = None  # an airport the pilot named, its layout asked of the sim: diverted to once it comes
    waiting_until: float = -math.inf  # ... or what's known is said then
    asked_nearest: bool = False  # waiting for the airports around, to send the flight to the nearest suitable
    weather: set[str] = field(default_factory=set)  # the airports whose METARs are wanted (``weather_wanted``)


class DiversionMixin:
    """The engine's part of it. Mixed into ``AtcEngine``: ``self`` is the engine."""

    diversion: DiversionState

    # --- the airports around ------------------------------------------------------------------------------

    def _on_nearby(self: Any, event: NearbyAirports) -> None:
        self.diversion.nearby = event.airports
        if "emergency" in self.state.flags and self.diversion.target is None:
            self._fetch_diversions()  # the aircraft has moved on: the next ones around

    def _fetch_diversions(self: Any) -> None:
        """Ask for the layouts of the nearest airports not known yet, a few at a time."""
        own = self.state.aircraft
        if own is None:
            return
        known = self.tracker.context_builder.airports
        from localtc.airports.world import world

        served = airline_airports()
        # The airline airports around first, the sim's list or not: its nearest eight had been strips and an air base,
        # and Yekaterinburg's Koltsovo was never asked for
        wanted = lambda a: a.icao not in known and a.icao not in self._requested  # noqa: E731
        far = lambda a: haversine_nm(own.lat, own.lon, a.lat, a.lon)  # noqa: E731
        around = [a for a in sorted((a for a in self.diversion.nearby if a.icao and wanted(a)), key=far)
                  if far(a) <= RANGE_NM][:FETCH_AT_ONCE]
        listed = {a.icao for a in around}
        extra = sorted((a for a in world() if a.icao in served and a.icao not in listed and wanted(a)
                        and far(a) <= RANGE_NM), key=far)[:SERVED_AT_ONCE]
        for airport in around + extra:
            self._requested.add(airport.icao)
            self.airport_requests.append(airport.icao)
            if airport.icao in listed:  # (the airline airports asked for as well, not waited for: one the sim lacks never comes)
                self.diversion.fetching.add(airport.icao)
        # Their weather as well: an airport in fog is no place to send anyone (``_weather_nm``).
        self.diversion.weather |= {a.icao for a in around + extra}

    def weather_wanted(self: Any) -> tuple[str, ...]:
        """The airports whose METARs ATC wants now, beyond the flight's own: the diversions in play, nearest first."""
        own = self.state.aircraft
        if own is None or not self.diversion.weather:
            return ()
        known = self.tracker.context_builder.airports
        near = sorted((haversine_nm(own.lat, own.lon, g.airport.lat, g.airport.lon), icao) for icao, g in known.items()
                      if icao in self.diversion.weather)
        return tuple(icao for d, icao in near if d <= RANGE_NM)[:12]

    def _diversions_arriving(self: Any) -> bool:
        return bool(self.diversion.fetching - set(self.tracker.context_builder.airports))

    def _diversion_options(self: Any, own: OwnshipState, need_ft: int | None = None) -> list[Diversion]:
        need = runway_needed_ft(own.gross_weight_lb) if need_ft is None else need_ft
        wind = (own.wind_dir_true, own.wind_kt) if own.alt_agl_ft < 3000 else (0.0, 0.0)
        book = self.weather
        weather = {**getattr(book, "samples", {}), **getattr(book, "reports", {})}  # (its METAR over the sim's sample)
        # With no emergency, on the way: an airport behind is no diversion for a flight that's carrying on.
        track = None if "emergency" in self.state.flags or own.gs_kt < 60 or own.on_ground else own.hdg_true
        return diversions(self.tracker.context_builder.airports.values(), own.lat, own.lon, need, wind,
                          weather=weather, track=track)

    def _diversion_offer(self: Any, own: OwnshipState) -> Diversion | None:
        """Somewhere better than the destination to land, or None: the destination it is."""
        options = self._diversion_options(own)
        if not options:
            return None
        best, dest = options[0], self.state.flight.destination
        here = next((o for o in options if o.icao == dest), None)
        if best.icao == dest or (here is not None and (here.distance_nm <= KEEP_DESTINATION_NM
                                                       or here.distance_nm - best.distance_nm < CLOSER_BY_NM)):
            return None
        return best

    # --- an emergency: priority, and where to go -------------------------------------------------------------

    def _emergency_started(self: Any, t: float) -> None:
        """Just declared: start fetching the airports around, so the offer has something to go on."""
        self._fetch_diversions()
        self.diversion.offer_due_t = t + OFFER_WAIT_S

    def _priority_ready(self: Any, t: float) -> bool:
        due = self.diversion.offer_due_t
        return due is None or t >= due or not self._diversions_arriving()

    def _emergency_priority(self: Any, t: float, own: OwnshipState, facility: "Facility") -> None:
        """Number one, and either direct to the destination or the nearest suitable airport, to say intentions."""
        st = self.state
        st.flags.add("emergency_priority")
        st.flags.discard("emergency_priority_due")
        offer = self._diversion_offer(own)
        if offer is None:
            destination = self._airport_name(st.flight.destination)
            # Told, not asked: a crew dealing with an emergency is not chased for a readback.
            self._schedule(t, "common.emergency_priority", {"destination": destination}, facility, delay=True,
                           expects_readback=False)
            return
        self.diversion.offered = offer.icao
        self._schedule(t, "common.emergency_nearest", {"message": self._describe(offer)}, facility, delay=True,
                       expects_readback=False)

    def _describe(self: Any, d: Diversion) -> "Phrase":
        parts: list[tuple[str, dict[str, Any]]] = [
            ("{destination}, {distance} miles {bearing}", {"destination": d.name, "distance": round(d.distance_nm),
                                                           "bearing": d.bearing}),
            ("runway {runway}, {length} feet", {"runway": d.runway, "length": d.runway_ft}),
        ]
        if d.ils:
            parts.append(("ILS available", {}))
        return self._phrases(parts)

    # --- the pilot's intentions ---------------------------------------------------------------------------

    def _divert_asked(self: Any, t: float, own: OwnshipState, facility: "Facility") -> None:
        """The diversion asked for with the emergency call, now that the airports around are known."""
        from localtc.atc_core.readback import Interpretation

        self.diversion.asked = False
        fix = self.diversion.asked_fix
        self._divert(Interpretation(kind="request", intent="request_diversion", text="",
                                    values={"fix": fix} if fix else {}), facility, t, own)

    def _divert(self: Any, interp: "Interpretation", facility: "Facility", t: float, own: OwnshipState | None) -> None:
        """ "Request vectors to the nearest suitable airport", "divert to Yuma": vectors there, and it's the
        destination from now on."""
        if not self._airborne_controller(facility, own):
            self._schedule(t, "common.unable", {}, facility)
            return
        wanted = interp.values.get("fix")
        options = self._diversion_options(own)
        text = interp.text or ""
        if not wanted and self.diversion.target is None:
            # "Diverting to Searcy County, 4A5": the airport named in the words, where the reading had none
            wanted = self._said_icao(text) or None
        if wanted or self._said_icao(text):
            target = self._named_diversion(str(wanted or ""), own, text)
            if target is None and (code := self._said_icao(str(wanted or "")) or self._said_icao(text)) is not None \
                    and self.geometry(code) is None:
                # An airport ATC hasn't the layout of, by its code: asked of the sim, and diverted to when it comes.
                d = self.diversion
                d.waiting, d.waiting_until = code, t + OFFER_WAIT_S
                if code not in self._requested:
                    self._requested.add(code)
                    self.airport_requests.append(code)
                self._schedule(t, "common.stand_by", {}, facility, expects_readback=False)
                return
        elif self.diversion.offered is not None:
            target = next((o for o in options if o.icao == self.diversion.offered), None) or (options[0] if options else None)
        else:
            target = options[0] if options else None
        if target is None and self.diversion.offered is not None and ACCEPTS.search(text):
            # "I will take CRC County, 9 miles north": the one offered, whatever speech-to-text made of its name
            target = next((o for o in options if o.icao == self.diversion.offered), None)
        if self.diversion.offered is None and not (target is not None and wanted):
            # Nothing named or offered yet: the airports around asked of the sim first. ATC had only those around where
            # the copilot first looked, and offered Drake Field 68 miles back the way the flight had come.
            self._fetch_diversions()
            if self._diversions_arriving():
                d = self.diversion
                d.waiting, d.waiting_until = NEAREST, t + OFFER_WAIT_S
                d.asked_nearest = not wanted and not self._said_icao(text)
                self._schedule(t, "common.stand_by", {}, facility, expects_readback=False)
                return
        if target is None:
            if options:  # an airport ATC doesn't know: say what is there
                self._schedule(t, "common.nearest", {"message": self._describe(options[0])}, facility, expects_readback=False)
                self.diversion.offered = options[0].icao
            else:
                self._schedule(t, "common.unable", {}, facility)
            return
        self._divert_to(target, t, own, facility)

    def _diversion_waiting(self: Any, own: OwnshipState) -> bool:
        """The airport the pilot named has come from the sim (or not, in time): diverted there, or told what is known."""
        d, t = self.diversion, own.t
        tuned = self.state.comms.tuned
        if d.waiting is None or tuned is None or tuned.controller not in RADAR:
            return False
        nearest = d.waiting == NEAREST
        geo = None if nearest else self.geometry(d.waiting)
        if (geo is None and not nearest or nearest and self._diversions_arriving()) and t < d.waiting_until:
            return False
        d.waiting = None
        target = diversion_at(geo, own.lat, own.lon, 0) if geo is not None else None
        if target is not None:
            self._divert_to(target, t, own, tuned)
            return True
        options = self._diversion_options(own)
        if options and nearest and self.diversion.asked_nearest:
            self.diversion.asked_nearest = False
            self._divert_to(options[0], t, own, tuned)  # "vectors to the nearest suitable": there, then
        elif options:
            self.diversion.offered = options[0].icao
            self._schedule(t, "common.nearest", {"message": self._describe(options[0])}, tuned, expects_readback=False)
        else:
            self._schedule(t, "common.unable", {}, tuned)
        return True

    def _said_icao(self: Any, text: str) -> str | None:
        """The airport code in the words, if one is an airport's: one ATC has, one the sim lists around, or one of the
        world's airline airports. (Four letters of a word, "take", are no airport.)"""
        candidates = code_candidates(text)
        if not candidates:
            return None
        from localtc.airports.world import world

        known = set(self.tracker.context_builder.airports) | {a.icao for a in self.diversion.nearby}
        own = self.state.aircraft
        if not any(c in known for c in candidates) and own is not None:
            known |= {a.icao for a in world() if haversine_nm(own.lat, own.lon, a.lat, a.lon) <= 2 * RANGE_NM}
        return next((c for c in candidates if c in known), None) or spelled_code(text)

    def _diversion_words(self: Any, interp: "Interpretation", own: OwnshipState | None) -> "Interpretation":
        """A call that asks to divert, whatever it was read as: the airport ATC offered taken ("I will take CRC County, 9
        miles north", "diverting to Searcy County, as you suggested"), or another airport named to land at
        ("requesting approach to Kilo Bravo Victor X-ray")."""
        from localtc.atc_core.readback import Interpretation

        if own is None or own.on_ground or interp.intent in ("request_diversion", "cancel_diversion", "emergency",
                                                               "request_return"):
            return interp
        text, d = interp.text or "", self.diversion
        if d.offered is not None and d.target is None and ACCEPTS.search(text):
            return Interpretation(kind="request", intent="request_diversion", text=text, values={})
        words = set(re.findall(r"[a-z]+", text.lower()))
        if interp.kind != "readback" and words & DIVERT_WORDS and not words & {"cleared", "runway", "ils", "rnav"} \
                and (code := self._said_icao(text)) is not None and code != self.state.flight.destination:
            return Interpretation(kind="request", intent="request_diversion", text=text, values={"fix": code})
        return interp

    def _named_diversion(self: Any, wanted: str, own: OwnshipState, text: str = "") -> Diversion | None:
        """The known airport the pilot named, by its code (said or spelled: "Kilo Bravo Victor X-ray", "K4 A5") or
        a word of its name that isn't one half the airports share ("Regional", "County"). The airport ATC offered
        when the name sounds like it ("Circe County" for Searcy County). The pilot's choice goes, even where ATC
        wouldn't have picked it: only a runway is needed."""
        from difflib import SequenceMatcher

        airports = self.tracker.context_builder.airports
        for code in (self._said_icao(wanted), self._said_icao(text)):
            if code is not None and code in airports:
                return diversion_at(airports[code], own.lat, own.lon, 0)
        said = f"{wanted} {text}"
        wanted_words = {w for w in re.findall(r"[a-z]+", said.lower()) if len(w) > 2 and w not in GENERIC_NAME_WORDS}

        def name_words(icao: str, geo: AirportGeometry) -> set[str]:
            return {w for w in re.findall(r"[a-z]+", speech.airport_name(geo.airport.name or "", icao).lower())
                    if len(w) > 3 and w not in GENERIC_NAME_WORDS}

        def likeness(icao: str, geo: AirportGeometry) -> float:
            return max((SequenceMatcher(None, a, b).ratio() for a in wanted_words for b in name_words(icao, geo)
                        if len(a) > 3), default=0.0)

        offered = self.diversion.offered
        if offered in airports and (wanted_words & name_words(offered, airports[offered])
                                    or likeness(offered, airports[offered]) >= 0.5):
            return diversion_at(airports[offered], own.lat, own.lon, 0)
        close: tuple[float, AirportGeometry] | None = None
        for icao, geo in airports.items():
            if wanted_words & name_words(icao, geo):
                return diversion_at(geo, own.lat, own.lon, 0)
            # As speech-to-text spelled it: "CultSovo" for Koltsovo
            score = likeness(icao, geo)
            if score >= 0.72 and (close is None or score > close[0]):
                close = (score, geo)
        return diversion_at(close[1], own.lat, own.lon, 0) if close is not None else None

    def _divert_to(self: Any, target: Diversion, t: float, own: OwnshipState, facility: "Facility") -> None:
        st, d = self.state, self.diversion
        if d.target is None:
            d.original = st.flight.destination
        self._new_destination(target.icao)
        st.flags.add("emergency_priority")  # the diversion is the priority: no "cleared direct" to the old one
        st.flags.discard("emergency_priority_due")
        d.target, d.offered, d.vector_t = target.icao, None, t
        geo = self.geometry(target.icao)
        plan = self._arrival_plan(own)
        runway = plan["approach"].runway if plan else target.runway
        heading = self._diversion_heading(own, geo, runway)
        altitude = self._diversion_altitude(own, geo)
        turn = self._turn_towards(own.hdg_mag, heading) or ("right" if ((heading - own.hdg_mag) % 360) < 180 else "left")
        template = "common.divert" if own.alt_indicated_ft > altitude + 300 else "common.divert_level"
        if "emergency" not in st.flags:
            template += "_quiet"  # (the fire trucks are for an emergency: a fuel stop isn't one)
        slots = {"turn": turn, "heading": heading, "destination": target.name, "distance": round(target.distance_nm),
                 "altitude": altitude, "runway": runway}
        self._schedule(t, template, slots, facility,
                       on_issue=lambda: self._assign(heading=heading, altitude_ft=altitude, arrival_runway=runway),
                       note=self._altimeter_note(target.icao))
        st.flags.add("descend")  # the diversion clearance is the descent

    def _cancel_diversion(self: Any, interp: "Interpretation", facility: "Facility", t: float,
                          own: OwnshipState | None) -> None:
        """"Cancel the diversion, we're continuing to our destination": back to the one it was going to, from where it
        is (the pilot couldn't: every "cancel diversion" was taken for another request to divert)."""
        st, d = self.state, self.diversion
        d.waiting = None
        if d.target is None or not d.original or own is None:
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return
        back = d.original
        d.target, d.original, d.offered, d.asked, d.asked_fix = None, None, None, False, None
        for flag in ("emergency_priority", "emergency_priority_due"):
            st.flags.discard(flag)
        self._new_destination(back)
        altitude = st.assignments.altitude_ft or int(round(own.alt_indicated_ft / 100.0) * 100)
        self._schedule(t, "common.diversion_cancelled", {"destination": self._airport_name(back), "altitude": altitude},
                       facility, on_issue=lambda: self._assign(heading=None, altitude_ft=altitude))

    def _new_destination(self: Any, icao: str) -> None:
        """Somewhere else to land: the arrival flow starts over for it (a return, or a diversion)."""
        st = self.state
        st.flight.destination = icao
        self.tracker.context_builder.destination = icao
        self._assign(arrival_runway=None, approach=None, arrival_atis=None)
        self._approach_kind = None
        self._vector_leg = None
        for flag in ("descend", "handoff_approach", "handoff_center"):
            st.flags.discard(flag)
        for kind in ("approach", "landing"):
            st.clearances.pop(kind, None)
        self._rebuild_facilities()

    def _diversion_heading(self: Any, own: OwnshipState, geo: AirportGeometry | None, runway: str | None) -> int:
        """A magnetic heading, to the nearest five degrees: for the final of the runway once close and low enough to make
        it, for the field before that (high above it, the crew needs the room to get down however they choose)."""
        if geo is not None and runway and self._low_enough_for_final(own, geo) \
                and (heading := self._vector_heading(own, runway)) is not None:
            return heading
        lat, lon = (geo.airport.lat, geo.airport.lon) if geo is not None else (own.lat, own.lon)
        return self._vector_to(own, bearing_deg(own.lat, own.lon, lat, lon))

    @staticmethod
    def _low_enough_for_final(own: OwnshipState, geo: AirportGeometry) -> bool:
        distance = geo.distance_nm(own.lat, own.lon)
        return distance <= FINAL_GATE_NM \
            and own.alt_indicated_ft - geo.airport.elev_ft <= 1.5 * distance * DESCENT_FT_PER_NM + 3000

    def _diversion_on_vectors(self: Any, own: OwnshipState) -> bool:
        """Approach vectors the diversion onto the final now, as it would any arrival: one pattern flown through, leg after
        leg, with the descents. Left to the headings here until 12 miles out, each one worked out afresh, a flight at 9,500
        was too high to turn in from 18 miles and low enough from 22: 172, 262, 172, 262, 022 in five minutes, never a
        descent, then cleared for the approach as it happened to cross the final."""
        geo, runway = self.geometry(self.diversion.target), self.state.assignments.arrival_runway
        if geo is None:
            return True
        distance = geo.distance_nm(own.lat, own.lon)
        if distance <= VECTOR_UNTIL_NM:
            return True
        if not self._works_approach(own) or (self.state.comms.last_pilot_t or -math.inf) < self._tuned_since:
            return False  # (before the check-in the headings go on as they were)
        if self._vector_leg is not None:
            return distance <= FINAL_GATE_NM + 5.0  # started: carried through
        return bool(runway) and self._low_enough_for_final(own, geo)

    def _diversion_altitude(self: Any, own: OwnshipState, geo: AirportGeometry | None) -> int:
        """Down towards a three degree path to the field, never below 3,000 ft above it (2,000 close in), and
        never a climb: level already low enough, the altitude being flown."""
        flying = int(round(own.alt_indicated_ft / 100.0) * 100)
        if geo is None:
            return flying
        distance = geo.distance_nm(own.lat, own.lon)
        field_ft = geo.airport.elev_ft
        path = field_ft + distance * DESCENT_FT_PER_NM
        floor = field_ft + (3000 if distance > 15 else 2000)
        wanted = int(math.ceil(max(path, floor) / 1000.0) * 1000)
        return wanted if wanted < flying - 300 else flying

    # --- keeping it pointed there -----------------------------------------------------------------------------

    def _diversion_vectors(self: Any, own: OwnshipState) -> bool:
        """A new heading when the aircraft is well off the way to the diversion airport."""
        st, d, t = self.state, self.diversion, own.t
        tuned = st.comms.tuned
        if d.target is None or st.flight.destination != d.target or tuned is None or tuned.controller not in RADAR:
            return False
        if "approach" in st.clearances or st.pending is not None or t - d.vector_t < REVECTOR_GAP_S:
            return False
        geo = self.geometry(d.target)
        if geo is None or self._diversion_on_vectors(own):
            return False
        distance = geo.distance_nm(own.lat, own.lon)
        heading = self._diversion_heading(own, geo, st.assignments.arrival_runway)
        off = abs(((heading - own.hdg_mag + 540) % 360) - 180)
        turn = self._turn_towards(own.hdg_mag, heading)
        if off < REVECTOR_DEG or turn is None:
            return False
        d.vector_t = self._vector_t = t
        self._schedule(t, "common.divert_vector", {"turn": turn, "heading": heading, "destination": self._airport_name(d.target),
                                                   "distance": round(distance)}, tuned, delay=False,
                       on_issue=lambda: self._assign(heading=heading))
        return True
