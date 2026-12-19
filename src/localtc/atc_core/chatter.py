"""The rest of the frequency: other aircraft being cleared, checking in and reading back.

A frequency with only one aircraft on it is a strange, private place. Real ones carry a steady murmur of
other flights: "Westjet 452, runway 06L, cleared to land, wind 060 at 6" and "cleared to land 06L, Westjet
452". This makes that murmur, and nothing more: there is no traffic behind it, nothing is tracked, and the
engine never waits for, or answers, any of it (``RadioChatter`` events, not transmissions to the pilot).

The words are the same templates ATC uses with the pilot, filled in with the airport's own runway in use,
wind and taxiways. The aircraft are the sim's own: the AI traffic around, by the callsigns it carries, each
told what fits what it's doing (the one at a gate is pushed back, the one low on final is cleared to land).
With none of it around, the frequency is quiet: nobody is made up. The engine decides when (a quiet
frequency, a gap of a minute or two that depends on how busy that kind of controller is) and who is around;
this module decides what is said.
"""

import random
import zlib
from dataclasses import dataclass, field, replace
from typing import Any

from localtc.atc_core import local_words, personality
from localtc.atc_core.phraseology import TemplateLibrary, speech
from localtc.atc_core.values import Callsign, Phrase, Wind

# How often each kind of controller is heard talking to somebody else: (shortest, longest) gap, seconds.
# (Never clearance delivery's, nor the ramp's: a delivery frequency is one aircraft at a time copying a clearance, and
# a ramp's isn't ATC's.)
GAP_S: dict[str, tuple[float, float]] = {
    # (Approach and tower the busiest: "approach is yet again so quiet", twenty arrivals into Fort Lauderdale)
    "ground": (45.0, 110.0), "tower": (30.0, 75.0), "departure": (40.0, 90.0),
    "approach": (28.0, 70.0), "center": (70.0, 170.0),
}


# Sent on to the next controller by these: nothing more from this one.
SENDS_ON = ("common.contact", "approach.handoff_tower", "ground.handoff_tower", "tower.handoff_departure",
            "vfr.service_terminated")
# Traffic is called to another flight once in this many exchanges on a frequency at most: five in a row out of Phoenix was
# "overdoing it, too much traffic alerts for the injected aircraft".
TRAFFIC_EVERY = 8
LOWEST_CLIMB_FT = 4000  # a departure's next level is never under this
SAID_ONCE = ("common.traffic", "approach.sequence", "approach.speed_until")
ARRIVAL_CHECKIN_NM = 18.0  # an arrival nearer the airport than this has been with approach a while: no check-in
TERMINAL_NM = 80.0  # departure's flights come from within this, approach's are going to within it
DESCENT_FROM_NM = 220.0  # a centre brings a flight down only this close to where it's going (FL390 is ~120 miles of it)
STEP_CLIMB_TRIP_NM = 1500.0  # a step climb only on a flight this long ...
STEP_CLIMB_LEFT_NM = 500.0  # ... with this far still to go
DESCENT_FT_PER_NM = 300.0  # the lowest a descending flight is given: about this per mile still to fly (three to one)
APPROACH_FT_PER_NM = 200.0


def _far(nm: float | None, limit: float) -> bool:
    return nm is not None and nm > limit


def _near(nm: float | None, limit: float) -> bool:
    return nm is not None and nm < limit


def cruise_level(other: "Other") -> int:
    """The highest it's climbed to: about a thousand feet for every ten miles of a short trip (a hop levels off low),
    and never above what its type flies."""
    top = other.ceiling_ft
    if other.trip_nm is not None:
        top = min(top, max(10000, int(round(other.trip_nm * 100 / 1000.0)) * 1000))
    return top


def descent_floor(other: "Other", ft_per_nm: float = DESCENT_FT_PER_NM) -> int:
    """The lowest it's brought down to, by the miles it still has to fly (0: not known). Approach's arrivals lower:
    their way in is longer than the straight line (``APPROACH_FT_PER_NM``)."""
    if other.to_nm is None:
        return 0
    return int(other.to_nm * ft_per_nm // 1000 * 1000)


@dataclass(frozen=True)
class Line:
    speaker: str  # "atc" or "pilot"
    callsign: str  # as displayed
    text: str
    spoken: str
    ident: str = ""  # its callsign as filed ("RYR123"): the radio log colours an airline by it


# What another aircraft is doing, as the engine sees it in the sim's traffic.
DOINGS = ("at_gate", "taxiing_out", "taxiing_in", "holding", "landing", "climbing", "descending", "level",
          "pattern", "vfr")  # a light aircraft in the circuit (tower), or going somewhere VFR (radar's flight following)


@dataclass(frozen=True)
class Other:
    """A real aircraft in the sim that this controller could be talking to."""

    object_id: int
    callsign: Callsign
    doing: str  # one of DOINGS
    level_ft: int = 0  # its altitude, to the nearest thousand (airborne)
    # Landing: the runway it's lined up with (not the one in use: Heathrow's A321 was on 27L); departing: the one ATC
    # gave it (``AtcEngine.runway_for``)
    runway: str = ""
    # Arriving, on approach's frequency: the next vector the pilot's own flight would get from where it is
    # (vectors.vector): the leg, the magnetic heading, which way to turn to it. Empty: not an arrival here.
    leg: str = ""
    heading: int = 0
    turn: str = ""
    # Its own way to the runway from where it actually is (at a gate, taxiing out): the taxiways it's on, not a route
    # from some other gate. Empty: not known (a route of the airport's is said then).
    route: tuple[str, ...] = ()
    final_nm: float | None = None  # on the final already, this far out
    # Where it's going, when its route is known (the live traffic's, from adsbdb): the miles flown from its origin, still
    # to fly to its destination, and the whole trip. A climb or descent it's given fits them: a Ryanair to Gatwick comes
    # down, a long-haul climbs on, a short hop levels off low ("it seems like it's just random climbs and descents").
    from_nm: float | None = None
    to_nm: float | None = None
    trip_nm: float | None = None
    ceiling_ft: int = 41000  # its type's usual highest level
    gs_kt: float = 0.0  # its speed over the ground (an arrival going faster than its leg's is slowed)
    out_nm: float | None = None  # from approach's airport (an arrival still well out is held when the pilot's is)
    new: bool = True  # just come into this controller's airspace: it checks in (one already well inside has long done so)
    onward: tuple[str, float] | None = None  # about to leave a centre's airspace: the next one, (station, MHz)
    traffic: Phrase | None = None  # another aircraft close to it ("2 o'clock, 4 miles, opposite direction, ...")
    track_nm: float | None = None  # an arrival's miles still to fly to the runway, round the pattern
    number: int = 0  # its place in the landing order, on approach (1: first)
    gate: str = ""  # taxiing in: the stand the sim's AI was given ("Gate 22E"), its route the way there


@dataclass
class Scene:
    """What the other flights can be told here: the airport's runway in use and taxiways, the wind, altitudes."""

    controller: str
    station: str
    runway: str | None = None
    wind: Wind | None = None
    routes: list[tuple[str, ...]] = field(default_factory=list)  # real taxi routes from gates to the runway in use
    routes_by_runway: dict[str, list[tuple[str, ...]]] = field(default_factory=dict)  # ... to each departure runway
    handoff: tuple[str, float] | None = None  # (station, MHz) the next controller, for "contact ..."
    icao_region: bool = False
    level_ft: int = 35000  # around where the pilot's own flight is: centres work flights near its level
    exclude: str = ""  # the pilot's own callsign: never borrowed
    others: list[Other] = field(default_factory=list)  # the sim's aircraft this controller is working
    approach: Any = None  # approach's arrivals: the approach in use (an Approach), as the pilot's own flight gets it
    approach_alt: int = 3000  # where the final is joined
    atis: str = ""  # the arrival ATIS letter the arrivals check in with
    # The pilot's own flight held for the arrival traffic: {"fix", "heading", "turn", "altitude", "efc", "position"}.
    # The others still well out are held there too, stacked above it, as the pilot's flight was told.
    hold: dict[str, Any] | None = None
    place: str = ""  # where the controller is (an airport's or FIR's identifier): a crew's word in its own language


class Chatter:
    def __init__(self, library: TemplateLibrary, seed: int = 0) -> None:
        self.library = library
        self.rng = random.Random(seed or 1)
        self.last: Other | None = None  # who the last exchange was with
        self.held: dict[str, tuple[int, int, str]] = {}  # others told to hold: ident -> (place in the stack, number said, EFC)
        # Who has checked in with which controller, and who's been sent on from one: a flight checks in once, and once
        # handed on it's gone from that frequency (Air Crete 923 checked in with Madrid Control four times).
        self.checked_in: set[tuple[str, str]] = set()
        self.sent_on: set[tuple[str, str]] = set()
        self.cleared: dict[str, int] = {}  # the level each was last cleared to, by any controller: not said again
        self.traffic_n: dict[str, int] = {}  # exchanges on each frequency since traffic was last called to another flight
        self.said: set[tuple[str, str, str]] = set()  # (station, ident, what): told once each (its number, its speed ...)

    def gap(self, controller: str) -> float:
        low, high = GAP_S.get(controller, (60.0, 150.0))
        return self.rng.uniform(low, high)

    def exchange(self, scene: Scene) -> list[Line]:
        """One exchange between the controller and somebody else: ATC's call and the readback (or the other way
        round, for a check-in). Empty if there's nothing sensible to say here."""
        choices = [(other, option) for other in scene.others if other.callsign.ident != scene.exclude
                   for option in self._options(scene, other)]
        if not choices:
            self.last = None
            return []
        other, (kind, iid, slots) = self.rng.choice(choices)
        self.last = other
        # Spoken to at all, it's checked in: "fly heading 119" to Dilmun 269 twice, then "Dubai Approach, Dilmun 269"
        self.checked_in.add((scene.station, other.callsign.ident))
        if iid in SENDS_ON:  # on the next one's frequency from now ("contact Dubai Tower" was said twice to three of them)
            self.sent_on.add((scene.station, other.callsign.ident))
        if iid in SAID_ONCE:
            self.said.add((scene.station, other.callsign.ident, iid))
        if iid in ("common.climb", "common.descend", "approach.turn_descend", "approach.descend", "approach.intercept_cleared",
                   "approach.intercept_course", "approach.intercept_visual") and "altitude" in slots:
            self.cleared[other.callsign.ident] = int(slots["altitude"])
        self.traffic_n[scene.station] = 0 if iid == "common.traffic" else self.traffic_n.get(scene.station, TRAFFIC_EVERY) + 1
        if iid == "common.hold":
            self.held[other.callsign.ident] = (slots["place"], slots["number"], slots["efc"])
        elif iid == "common.hold_update":
            place, _, efc = self.held[other.callsign.ident]
            self.held[other.callsign.ident] = (place, slots["number"], efc)
        cs = other.callsign
        slots = {**slots, "callsign": cs}
        if iid in SENDS_ON and isinstance(slots.get("station"), str) and not self.library.language:
            # "contact Rhein 120.92": as this controller names the next centre, to the pilot and to everyone
            slots["station"] = personality.short_station(scene.station, slots["station"], icao=scene.icao_region)
        shown = cs.telephony + " " + cs.flight_number if cs.is_airline else cs.ident
        shown = f"{shown} {cs.weight}" if cs.weight else shown  # "American 3184 heavy"
        # In this controller's way, as it speaks to the pilot (personality.wording): its habit, now and then another.
        # (Drawn at random it was every controller sounding like every other, and the same line round and round.)
        atc = self.library.render(iid, slots, choose=lambda n: personality.wording(scene.station, iid, n, rng=self.rng))
        if not self.library.language and iid in SENDS_ON and \
                (local := local_words.goodbye(scene.place, cs.ident, self.rng)) is not None:
            # "Lufthansa 400, contact Rhein 120.92, tschüss": the crew's own language, as European controllers often do
            atc = replace(atc, text=local_words.with_sign_off(atc.text, local[0]),
                          spoken=local_words.with_sign_off(atc.spoken, local[1]))
        lines = []
        if kind == "checkin":  # the aircraft calls first: "Montreal Centre, Westjet 452, flight level 350"
            level = slots["level"] // 100
            text = f"{scene.station}, {shown}, flight level {level}"
            spoken = f"{scene.station}, {speech.callsign(cs)}, flight level {_digit_words(level)}"
            lines.append(Line("pilot", shown, text, spoken))
            lines.append(Line("atc", shown, atc.text, atc.spoken))
            return [replace(line, ident=cs.ident) for line in lines]
        if kind == "arrival_checkin":  # "Detroit Approach, Delta 1529, one one thousand, information Bravo"
            level = other.level_ft
            atis = f", information {scene.atis}" if scene.atis else ""
            said = f", information {speech.letter(scene.atis)}" if scene.atis else ""
            text = f"{scene.station}, {shown}, {speech.altitude_display(level)}{atis}"
            spoken = f"{scene.station}, {speech.callsign(cs)}, {speech.altitude(level)}{said}"
            lines.append(Line("pilot", shown, text, spoken))
            lines.append(Line("atc", shown, atc.text, atc.spoken))
            if self.library.get(iid).pilot_readback:
                lines.append(self._read_back(iid, slots, shown))
            return [replace(line, ident=cs.ident) for line in lines]
        if kind == "request":  # the pilot asks first: "Phoenix Ground, United 709, gate B22, request pushback"
            text, spoken = self._request(scene, other, iid, slots, shown)
            lines.append(Line("pilot", shown, text, spoken))
        lines.append(Line("atc", shown, atc.text, atc.spoken))
        if (said := readback_words(iid, slots, cs, shown, self._habit(cs))) is not None:
            lines.append(Line("pilot", shown, *said))
        elif self.library.get(iid).pilot_readback:
            lines.append(self._read_back(iid, slots, shown))
        return [replace(line, ident=cs.ident) for line in lines]

    def _read_back(self, iid: str, slots: dict[str, Any], shown: str) -> Line:
        """The template's readback: in figures on the screen ("heading 119"), in words for the voice."""
        return Line("pilot", shown, _sentence(self.library.pilot_readback_written(iid, slots)),
                    self.library.pilot_readback(iid, slots))

    def _habit(self, cs: Callsign) -> random.Random:
        """How this crew reads back: each its own way of putting it most of the time (seeded by its callsign), and now
        and then another, so no two crews sound alike and none sounds the same every time."""
        seed = zlib.crc32(cs.ident.encode()) if self.rng.random() < 0.7 else self.rng.randrange(1 << 30)
        return random.Random(seed)

    def _request(self, scene: Scene, other: Other, iid: str, slots: dict[str, Any], shown: str) -> tuple[str, str]:
        """The pilot's call before the instruction it gets: (text, spoken)."""
        cs, rng = other.callsign, self.rng
        station = scene.station if rng.random() < 0.8 else scene.station.split()[-1]  # "Phoenix Ground", "Ground"
        if iid.startswith("ground.pushback"):
            ask = rng.choice(("request pushback", "ready to push", "request push and start", "ready for pushback"))
        elif iid.startswith(("ground.taxi_in", "ground.taxi_to_gate")):
            ask = rng.choice(("clear of the runway", "clear of the runway, taxi to the gate", "with you, clear of the runway"))
        elif iid.startswith("tower."):
            r = slots.get("runway", "")
            asks = (f"holding short runway {r}, ready", "ready for departure", f"ready, runway {r}",
                    f"holding short {r}, ready to go")
            text_ask = rng.choice(asks)
            spoken_ask = text_ask.replace(f"runway {r}", f"runway {speech.runway(r)}").replace(f"short {r}",
                                                                                              f"short {speech.runway(r)}")
            spoken_ask = spoken_ask.replace(f"ready, runway {r}", f"ready, runway {speech.runway(r)}")
            return f"{station}, {shown}, {text_ask}", f"{station}, {speech.callsign(cs)}, {spoken_ask}"
        else:
            ask = rng.choice(("ready to taxi", "ready to taxi with the numbers", "request taxi"))
        return f"{station}, {shown}, {ask}", f"{station}, {speech.callsign(cs)}, {ask}"

    def _options(self, scene: Scene, other: Other) -> list[tuple[str, str, dict[str, Any]]]:
        """What this controller would say to ``other``, given what it's doing."""
        if (scene.station, other.callsign.ident) in self.sent_on:
            return []  # handed on already: it's on the next controller's frequency
        rng = self.rng
        c, doing = scene.controller, other.doing
        out: list[tuple[str, str, dict[str, Any]]] = []
        # Its own runway where ATC has given it one (several in use: not everybody's the pilot's)
        runway, wind = (other.runway if other.doing != "landing" else "") or scene.runway, scene.wind
        routes = scene.routes_by_runway.get(runway) or scene.routes
        route = other.route or (rng.choice(routes) if routes else ())
        if c == "ground":
            # A crew calls ground before it moves: pushed back once it asks, taxied once it says it's ready. One
            # already rolling had its taxi clearance before it moved: what's left to tell it is the hold short, or
            # the tower (a taxi clearance given to one already half way out, unasked, was nothing like a frequency).
            if doing == "at_gate":
                out.append(("request", "ground.pushback", {"turn": rng.choice(("left", "right"))}))
            elif doing == "taxiing_out" and scene.handoff is not None:
                station, mhz = scene.handoff
                out.append(("atc", "ground.handoff_tower", {"station": station, "frequency": mhz}))
            elif doing == "taxiing_out" and runway and route:
                out.append(("request", "ground.taxi_out", {"runway": runway, "taxi_route": route}))
            elif doing == "taxiing_in" and other.gate and other.route:
                out.append(("request", "ground.taxi_to_gate", {"gate": other.gate, "taxi_route": other.route}))
            elif doing == "taxiing_in" and other.gate:
                out.append(("request", "ground.taxi_to_gate_no_route", {"gate": other.gate}))
            elif doing == "taxiing_in" and route:
                out.append(("request", "ground.taxi_in", {"taxi_route": tuple(reversed(route))}))  # the way back in
        elif c == "tower" and runway and doing == "pattern" and wind is not None:
            # Training in the circuit: the touch and go, the option, the next circuit.
            out.append(("atc", "vfr.touch_and_go", {"runway": runway, "wind": wind}))
            out.append(("atc", "vfr.option", {"runway": runway, "wind": wind}))
            out.append(("atc", "vfr.closed_traffic", {"turn": rng.choice(("left", "left", "right")), "runway": runway}))
        elif c in ("departure", "approach", "center") and doing == "vfr":
            # Flight following on a cross-country: picked up once, and let go once at the edge of the airspace (Dubai's
            # helicopters were "identified" and "identification terminated" over and over).
            if (scene.station, other.callsign.ident) not in self.checked_in:
                out.append(("atc", "vfr.radar_contact", {"station": scene.station,
                                                         "message": Phrase("maintain VFR", "maintain VFR")}))
            elif scene.handoff is not None:
                station, mhz = scene.handoff
                out.append(("atc", "vfr.service_terminated", {"station": station, "frequency": mhz}))
        elif c == "tower" and runway:
            if doing == "holding":
                out.append(("request", "tower.takeoff", {"runway": runway}))
                out.append(("request", "tower.luaw", {"runway": runway}))
            elif doing == "landing" and wind is not None:
                out.append(("atc", "tower.land", {"runway": other.runway or runway, "wind": wind}))
        elif c == "approach" and doing in ("descending", "level") and (held := self._held(scene, other)) is not None:
            return held  # (the pilot's flight in the hold: this one held, or told its number)
        elif c == "approach" and other.leg and scene.approach is not None and doing in ("descending", "level"):
            out += self._arrival(scene, other)
        elif c in ("departure", "approach") and doing in ("climbing", "descending", "level"):
            # Departure climbs its departures and approach brings its arrivals down: "American 108, descend 2,000 feet"
            # was Heathrow Departure's, to a flight landing there.
            if c == "departure" and doing == "climbing" and not _far(other.from_nm, TERMINAL_NM):
                top = min(17000, cruise_level(other))
                out.append(("atc", "common.climb", {"altitude": min(top, other.level_ft + rng.choice((2000, 4000, 6000)))}))
            elif c == "approach" and doing == "descending" and not _far(other.to_nm, TERMINAL_NM):
                lowest = max(2000, descent_floor(other, APPROACH_FT_PER_NM))
                out.append(("atc", "common.descend", {"altitude": max(lowest, other.level_ft - rng.choice((2000, 3000, 4000)))}))
            theirs = doing != ("descending" if c == "departure" else "climbing")
            if scene.handoff is not None and theirs and (doing != "climbing" or other.level_ft >= 10000):
                station, mhz = scene.handoff
                out.append(("atc", "common.contact", {"station": station, "frequency": mhz}))
        elif c == "center" and other.level_ft >= 10000:
            level = max(11000, min(41000, other.level_ft))
            top = cruise_level(other)
            if doing == "level":
                # Answered the way the pilot's own check-in is: mostly "roger" (its level known from the last
                # controller), now and then "maintain FL350", and now and then a step climb (only a long flight's, still
                # far from where it's going, and never past what its type flies).
                checkin = "center.checkin_level" if rng.random() < 0.25 else "center.checkin_ack"
                if other.new and (scene.station, other.callsign.ident) not in self.checked_in:
                    return [("checkin", checkin, {"level": level, "station": scene.station, "altitude": level})]
                long_way = (other.trip_nm is None or other.trip_nm >= STEP_CLIMB_TRIP_NM) and not _near(other.to_nm, STEP_CLIMB_LEFT_NM)
                if long_way and level + 2000 <= other.ceiling_ft and rng.random() < 0.4:
                    out.append(("atc", "common.climb", {"altitude": level + 2000}))
            elif doing == "climbing":
                out.append(("atc", "common.climb", {"altitude": min(top, level + rng.choice((2000, 4000)))}))
            elif not _far(other.to_nm, DESCENT_FROM_NM):
                lowest = max(11000, descent_floor(other))
                out.append(("atc", "common.descend", {"altitude": max(lowest, level - rng.choice((2000, 4000, 6000)))}))
            onward = other.onward or scene.handoff
            if onward is not None:
                station, mhz = onward
                out.append(("atc", "common.contact", {"station": station, "frequency": mhz}))
        if c in ("departure", "approach", "center") and other.traffic is not None \
                and self.traffic_n.get(scene.station, TRAFFIC_EVERY) >= TRAFFIC_EVERY \
                and (scene.station, other.callsign.ident, "common.traffic") not in self.said:
            # Traffic called to them as it is to the pilot's own flight ("I don't want it to be special treatment")
            out.append(("atc", "common.traffic", {"message": other.traffic}))
        # Never "climb" to where it is or below, nor "descend" to where it is or above
        def sensible(iid: str, slots: dict[str, Any]) -> bool:
            if slots.get("station") and slots["station"] == scene.station and iid in ("common.contact",):
                return False  # ("Emirates 17K, contact Dubai Approach", said by Dubai Approach)
            if "altitude" not in slots:
                return True
            if slots["altitude"] < 1000:
                return False
            given = self.cleared.get(other.callsign.ident)
            if given is not None and iid in ("common.climb", "common.descend") \
                    and abs(given - other.level_ft) > 1000 and (given > other.level_ft) == (iid == "common.climb"):
                # Still on its way to the level it was cleared to: JetBlue 1190 was told "climb and maintain FL330"
                # eight times in an hour. A new one only past it.
                return False
            if given is not None and iid in ("common.climb", "common.descend") and slots["altitude"] == given:
                return False
            if iid == "common.climb":  # ("Emirates 55V heavy, climb 2,000 feet": nobody's given that off a runway)
                return slots["altitude"] > other.level_ft and slots["altitude"] >= LOWEST_CLIMB_FT
            if iid == "common.descend":
                return slots["altitude"] < other.level_ft
            return True

        return [(kind, iid, slots) for kind, iid, slots in out if sensible(iid, slots)]

    def _arrival(self, scene: Scene, other: Other) -> list[tuple[str, str, dict[str, Any]]]:
        """An arrival on approach's frequency, worked the way the pilot's own flight is: checked in with the approach to
        expect, vectored (the heading the vectors give from where it is), cleared for the approach, sent to tower.
        Before, approach only ever told the others "descend and maintain", and they didn't feel there."""
        approach, floor, level = scene.approach, scene.approach_alt, other.level_ft
        lower = max(floor, level - self.rng.choice((1000, 2000, 3000)))
        if other.final_nm is not None:  # on the final: tower's now
            if scene.handoff is not None:
                station, mhz = scene.handoff
                return [("atc", "approach.handoff_tower", {"station": station, "frequency": mhz})]
            return []
        out: list[tuple[str, str, dict[str, Any]]] = []
        heading = {"heading": other.heading, "turn": other.turn or "left"}
        if other.leg == "intercept":
            kind = getattr(approach, "kind", "")
            iid = "approach.intercept_visual" if kind == "VISUAL" else \
                "approach.intercept_cleared" if kind in ("ILS", "LOC", "LDA", "SDF") else "approach.intercept_course"
            out.append(("atc", iid, {**heading, "altitude": max(floor, min(level, floor + 1000)), "approach": approach}))
            return out
        if level >= floor + 4000 and (scene.station, other.callsign.ident) not in self.checked_in \
                and (other.out_nm is None or other.out_nm >= ARRIVAL_CHECKIN_NM):
            # Its check-in is the first of it: nobody's vectored before they've called
            return [("arrival_checkin", "approach.descend", {"altitude": lower, "approach": approach,
                                                             "station": scene.station})]
        if lower < level:
            out.append(("atc", "approach.turn_descend", {**heading, "altitude": lower}))
        out.append(("atc", "approach.heading" if other.leg in ("base", "downwind") else "approach.turn",
                    {**heading, "approach": approach}))
        # Slowed for the sequence as it comes in, as the pilot's own flight is: 210 on the downwind, 180 on the base.
        speed = {"downwind": 210, "base": 180}.get(other.leg, 250 if level > 10000 else 220)
        if other.gs_kt > speed + 20 and level <= 12000:
            # (Close in, the last speed "until five mile final", as the pilot's own is given)
            out.append(("atc", "approach.speed_until" if speed == 180 else "approach.speed", {"speed": speed}))
        said = (scene.station, other.callsign.ident, "approach.sequence")
        if 2 <= other.number <= 6 and said not in self.said and (runway := getattr(approach, "runway", "")):
            # Its place in the landing order, as the pilot's own flight is told
            out.append(("atc", "approach.sequence", {"message": Phrase(
                f"number {other.number} for runway {runway}",
                f"number {speech.number_words(other.number)} for runway {speech.runway(runway)}")}))
        return out

    def _held(self, scene: Scene, other: Other) -> list[tuple[str, str, dict[str, Any]]] | None:
        """With the pilot's own flight in the hold for the arrival traffic: one still well out held at the same fix, a
        thousand feet above the last one, with a later EFC; one held already told its new number now and then. None:
        not one of these (it's vectored, as before)."""
        hold, ident = scene.hold, other.callsign.ident
        if hold is None:
            return None
        if ident in self.held:
            place, said, efc = self.held[ident]
            number = hold["position"] + place  # behind the pilot's flight, each its place in the stack
            if number >= said - 1:
                return []  # (nothing new enough to tell it: a number told only every second place gained)
            return [("atc", "common.hold_update", {"efc": efc, "number": number,
                                                    "message": Phrase(f"number {number}", f"number {speech.number_words(number)}")})]
        if other.final_nm is not None or other.out_nm is None or other.out_nm < HOLD_OTHERS_NM or other.level_ft < hold["altitude"] \
                or len(self.held) >= HOLD_OTHERS_MAX:
            return None
        k = len(self.held) + 1
        altitude, number = hold["altitude"] + 1000 * k, hold["position"] + k
        efc = _later_clock(hold["efc"], 2 * k)
        delay = max(1, 2 * (number - 1))
        message = Phrase(f"number {number}, delay {delay} minutes due to arrival traffic",
                         f"number {speech.number_words(number)}, delay {speech.number_words(delay)} minutes due to arrival traffic")
        return [("atc", "common.hold", {"fix": hold["fix"], "heading": hold["heading"], "turn": hold["turn"],
                                        "altitude": altitude, "efc": efc, "number": number, "place": k, "message": message})]


HOLD_OTHERS_NM = 25.0  # an arrival still this far out is held with the pilot's flight; nearer, it's vectored in
# ... and no more than this many: the rest slowed and vectored ("this entire frequency is just holding patterns, and
# that's not how it is in Dubai", eleven held in a row)
HOLD_OTHERS_MAX = 3


def _later_clock(efc: str, minutes: int) -> str:
    """An EFC ("0432") so many minutes later ("0436")."""
    if len(efc) != 4 or not efc.isdigit():
        return efc
    total = (int(efc[:2]) * 60 + int(efc[2:]) + minutes) % (24 * 60)
    return f"{total // 60:02d}{total % 60:02d}"


def readback_words(iid: str, slots: dict[str, Any], cs: Callsign, shown: str, rng: random.Random
                   ) -> tuple[str, str] | None:
    """A crew's readback of ``iid`` in one of the ways crews really say it, (text, spoken): "Runway two six, taxi via
    charlie", "Two six via charlie", "Taxi two six, charlie, bravo"; "Down to one one thousand", "Descend and
    maintain one one thousand". None: the template's own. Every readback in the same order and the same words was
    what made the frequency sound made up."""
    family = iid.split(".", 1)[1] if "." in iid else iid
    said_cs = speech.callsign(cs)
    forms: list[tuple[str, str]] = []  # with {cs} for the callsign

    def both(text: str, spoken: str) -> None:
        forms.append((text, spoken))

    if iid in ("ground.taxi_out", "ground.taxi_out_at") and slots.get("taxi_route"):
        r, route = slots["runway"], tuple(slots["taxi_route"])
        rs, ts = speech.runway(r), speech.taxi_route(route)
        rt = ", ".join(route)
        both(f"Runway {r}, taxi via {rt}, {{cs}}", f"Runway {rs}, taxi via {ts}, {{cs}}")
        both(f"Taxi {r} via {rt}, {{cs}}", f"Taxi {rs} via {ts}, {{cs}}")
        both(f"{r} via {rt}, {{cs}}", f"{rs} via {ts}, {{cs}}")
        both(f"Via {rt} to {r}, {{cs}}", f"Via {ts} to {rs}, {{cs}}")
        both(f"{{cs}}, runway {r} via {rt}", f"{{cs}}, runway {rs} via {ts}")
    elif iid == "ground.taxi_in" and slots.get("taxi_route"):
        route = tuple(slots["taxi_route"])
        rt, ts = ", ".join(route), speech.taxi_route(route)
        both(f"Taxi to parking via {rt}, {{cs}}", f"Taxi to parking via {ts}, {{cs}}")
        both(f"{rt} to the gate, {{cs}}", f"{ts} to the gate, {{cs}}")
        both(f"Via {rt}, {{cs}}", f"Via {ts}, {{cs}}")
        both(f"In via {rt}, {{cs}}", f"In via {ts}, {{cs}}")
    elif iid.startswith("ground.pushback") and "turn" in slots:
        t = slots["turn"]
        for text in (f"Push and start, tail {t}, {{cs}}", f"Push approved, tail {t}, {{cs}}",
                     f"Pushing back, tail {t}, {{cs}}", f"Tail {t}, {{cs}}", f"Push and start approved, {{cs}}"):
            both(text, text)
    elif iid == "ground.handoff_tower" or family in ("contact", "handoff_tower", "handoff_departure", "handoff_center"):
        station, mhz = str(slots.get("station", "")), slots.get("frequency")
        if not mhz:
            return None
        f, fs = speech.frequency_display(mhz), speech.frequency(mhz)
        last = station.split()[-1] if station else ""
        both(f"{station} {f}, {{cs}}", f"{station} {fs}, {{cs}}")
        both(f"Over to {last.lower()} {f}, {{cs}}", f"Over to {last.lower()} {fs}, {{cs}}")
        both(f"{f}, good day, {{cs}}", f"{fs}, good day, {{cs}}")
        both(f"Switching to {last.lower()}, {{cs}}", f"Switching to {last.lower()}, {{cs}}")
        both(f"{f}, {{cs}}, see ya", f"{fs}, {{cs}}, see ya")
        both(f"{station} {f}, bye bye, {{cs}}", f"{station} {fs}, bye bye, {{cs}}")
        both(f"{f}, {{cs}}, goodbye", f"{fs}, {{cs}}, goodbye")
    elif iid in ("common.climb", "common.descend") and "altitude" in slots:
        a = int(slots["altitude"])
        ad, as_ = speech.altitude_display(a), speech.altitude(a)
        up = iid == "common.climb"
        verb, short, ing = ("Climb", "Up to", "Climbing") if up else ("Descend", "Down to", "Descending")
        both(f"{verb} and maintain {ad}, {{cs}}", f"{verb} and maintain {as_}, {{cs}}")
        both(f"{short} {ad}, {{cs}}", f"{short} {as_}, {{cs}}")
        both(f"{ing} {ad}, {{cs}}", f"{ing} {as_}, {{cs}}")
        both(f"{ad}, {{cs}}", f"{as_}, {{cs}}")
        both(f"{verb} {ad}, {{cs}}", f"{verb} {as_}, {{cs}}")
    elif iid in ("approach.heading", "approach.turn") and "heading" in slots:
        h, turn = int(slots["heading"]), slots.get("turn", "")
        hd, hs = f"{h:03d}", speech.heading(h)
        both(f"Heading {hd}, {{cs}}", f"Heading {hs}, {{cs}}")
        if turn:
            both(f"{turn.capitalize()} {hd}, {{cs}}", f"{turn.capitalize()} {hs}, {{cs}}")
            both(f"Turn {turn} heading {hd}, {{cs}}", f"Turn {turn} heading {hs}, {{cs}}")
            both(f"{turn.capitalize()} heading {hd}, {{cs}}", f"{turn.capitalize()} heading {hs}, {{cs}}")
    elif iid == "common.traffic":
        for text in ("Looking, {cs}", "Looking for traffic, {cs}", "Traffic in sight, {cs}", "{cs}, looking"):
            both(text, text)
    elif iid == "approach.sequence":
        for text in ("Roger, {cs}", "{cs}", "Copied, {cs}"):
            both(text, text)
    elif iid == "tower.takeoff" and "runway" in slots:
        r = slots["runway"]
        rs = speech.runway(r)
        both(f"Cleared for takeoff runway {r}, {{cs}}", f"Cleared for takeoff runway {rs}, {{cs}}")
        both(f"Runway heading, cleared for takeoff {r}, {{cs}}", f"Runway heading, cleared for takeoff {rs}, {{cs}}")
        both(f"Cleared to go, {r}, {{cs}}", f"Cleared to go, {rs}, {{cs}}")
        both(f"Runway {r}, cleared for takeoff, {{cs}}", f"Runway {rs}, cleared for takeoff, {{cs}}")
    elif iid == "tower.land" and "runway" in slots:
        r = slots["runway"]
        rs = speech.runway(r)
        both(f"Cleared to land runway {r}, {{cs}}", f"Cleared to land runway {rs}, {{cs}}")
        both(f"Cleared to land {r}, {{cs}}", f"Cleared to land {rs}, {{cs}}")
        both("Cleared to land, {cs}", "Cleared to land, {cs}")
        both(f"{{cs}}, cleared to land {r}", f"{{cs}}, cleared to land {rs}")
    elif iid == "tower.luaw" and "runway" in slots:
        r = slots["runway"]
        rs = speech.runway(r)
        both(f"Line up and wait {r}, {{cs}}", f"Line up and wait {rs}, {{cs}}")
        both(f"Runway {r}, line up and wait, {{cs}}", f"Runway {rs}, line up and wait, {{cs}}")
        both(f"Lining up {r}, {{cs}}", f"Lining up {rs}, {{cs}}")
    if not forms:
        return None
    # Each crew its own way of reading back, most of the time (personality.wording, by the callsign as the station)
    text, spoken = forms[personality.wording(cs.ident, iid, len(forms), rng=rng)]
    return text.replace("{cs}", shown), spoken.replace("{cs}", said_cs)


def _digit_words(n: int) -> str:
    names = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "niner")
    return " ".join(names[int(d)] for d in str(n))


def _sentence(spoken: str) -> str:
    return spoken[:1].upper() + spoken[1:] if spoken else spoken


def seed_for(callsign: str, seed: int) -> int:
    return seed or zlib.crc32(("chatter" + callsign).encode())


__all__ = ["DOINGS", "GAP_S", "Chatter", "Line", "Other", "Scene", "seed_for"]
