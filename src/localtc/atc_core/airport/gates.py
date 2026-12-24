"""Gates and parking: which stand ATC sends an arrival to, and which one a departure starts from.

The sim's parking spots carry a name ("GATE B 25", "PARKING 3", "S PARKING 2") and a kind (gate_medium,
ramp_ga_small, ramp_cargo, fuel, vehicle). Airliners go to a gate, heavies to a heavy gate, everyone else
to a GA ramp. A spot with an aircraft sitting on it is taken.

With the airport's real gates (``real_gates``, from OpenStreetMap), a stand takes the real gate's name ("Gate E9"
where the scenery says "GATE 88"), and an international flight goes to a gate that takes international arrivals.
"""

import math
import random
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, replace

from localtc.atc_core.airport.aircraft_size import fits_stand, wingspan_m
from localtc.atc_core.airport.geometry import AirportGeometry
from localtc.atc_core.airport.real_gates import GateData, match
from localtc.atc_core.readback.normalize import Token
from localtc.sim_api import ParkingSpot, TrafficTarget

# Types that need a heavy gate. Matched against the start of the sim's model name ("B777", "A350-900").
HEAVY_TYPES = ("B74", "B77", "B78", "A33", "A34", "A35", "A38", "MD11", "DC10", "B747", "B777", "B787",
               "A330", "A340", "A350", "A380", "BOEING 747", "BOEING 777", "BOEING 787", "AIRBUS A3")
OCCUPIED_MIN_M = 15.0  # an aircraft this close to a spot's centre (or within its radius) has it
PARKED_KT = 3.0
OWN_TERMINAL_PICK = 6  # the airline's terminal: one of this many free stands nearest its own aircraft
NEAR_SPOT_M = 60.0  # the departure gate: the spot the aircraft is parked on, if it is on one


@dataclass(frozen=True)
class Gate:
    spot: ParkingSpot
    word: str  # "gate" or "parking"
    label: str  # "B25", "3", "S2": the real gate's ("E9") when the airport's real gates are known
    international: bool = False  # takes international arrivals (the real gates)
    real: bool = False  # named from the airport's real gates

    @property
    def index(self) -> int:
        return self.spot.index

    @property
    def display(self) -> str:
        return f"{self.word.capitalize()} {self.label}".strip()


def parse(spot: ParkingSpot) -> Gate | None:
    """A parking spot as ATC names it; None for spots nobody is sent to (fuel, vehicles)."""
    if spot.kind in ("fuel", "vehicle") or not spot.kind:
        return None
    tokens = spot.name.upper().split()
    word = "gate" if spot.kind.startswith("gate") or "GATE" in tokens else "parking"
    label = "".join(t for t in tokens if t not in ("GATE", "PARKING", "DOCK", "RAMP"))
    return Gate(spot, word, label)


@dataclass(frozen=True)
class Ramp:
    """A whole ramp asked for, the spot on it the pilot's to pick."""

    name: str  # "cargo ramp", "FedEx ramp", "general aviation ramp"
    kind: str  # "cargo" or "ga"


CARGO_RAMPS = {"cargo": "cargo", "freight": "cargo", "freighter": "cargo", "fedex": "FedEx", "ups": "UPS", "dhl": "DHL",
               "amazon": "Amazon"}
GA_RAMPS = {"ga", "fbo", "aviation"}  # ("general aviation")
RAMP_WORDS = {"ramp", "apron"}
CARGO_PLACES = {"area", "terminal", "center", "centre", "side", "stand", "stands", "parking", "ship", "facility"}
CARGO_RAMP_MIN_M = 12.0  # with no cargo stands in the scenery, its biggest others are the cargo ramp, from this radius


def requested_ramp(tokens: list[Token]) -> Ramp | None:
    """The ramp asked for ("the cargo ramp", "parking ramp for cargo", "FedEx Ship Center", "the GA ramp"); None. The
    name has to be the ramp's own, not a callsign's: "FedEx 876, taxi to the ramp" names none."""
    words = [t.text for t in tokens]
    for i, word in enumerate(words):
        cargo = CARGO_RAMPS.get(word)
        if cargo is None and word not in GA_RAMPS:
            continue
        after = words[i + 1] if i + 1 < len(words) else ""
        before = words[max(0, i - 3):i]
        named = after in RAMP_WORDS or (after == "parking" and words[i + 2:i + 3] and words[i + 2] in RAMP_WORDS) \
            or (before[-1:] == ["for"] and before[-2:-1] and before[-2] in RAMP_WORDS)
        if named or (cargo is not None and after in CARGO_PLACES):
            return Ramp(f"{cargo or 'general aviation'} ramp", "cargo" if cargo is not None else "ga")
    return None


def ramp_stands(everything: list[Gate], kind: str, span: float = 0.0) -> list[Gate]:
    """The stands of an airport's cargo or GA ramp, the ones an aircraft of ``span`` fits (none do: its biggest). Many
    sceneries mark no cargo stands at all (Albuquerque's are GA ones 27 m in radius): the biggest that aren't gates."""
    others = [g for g in everything if g.word != "gate" and g.spot.kind.startswith("ramp")]
    pool = [g for g in others if g.spot.kind.startswith("ramp_cargo" if kind == "cargo" else "ramp_ga")]
    if not pool and kind == "cargo":
        pool = [g for g in others if g.spot.radius_m >= CARGO_RAMP_MIN_M and not g.spot.kind.startswith("ramp_mil")]
    if not pool:
        return []
    top = max(g.spot.radius_m for g in pool)
    return ([g for g in pool if fits_stand(g.spot.radius_m, span)] if span else []) \
        or [g for g in pool if g.spot.radius_m >= top - 2.0]


def on_ramp(geometry: AirportGeometry, ramp: Ramp, *, span: float, traffic: Iterable[TrafficTarget],
            real: GateData | None = None, exclude: Iterable[int] = ()) -> Gate | None:
    """Where the taxi to a whole ramp leads: a free stand on it (any of its, when they're all taken); None without one."""
    traffic, skip = list(traffic), set(exclude)
    pool = ramp_stands(gates(geometry, real), ramp.kind, span)
    free = [g for g in pool if g.index not in skip and not occupied(g, geometry, traffic)]
    return min(free or pool, key=lambda g: g.index, default=None)


_MATCHED: dict[tuple[int, str, int], dict] = {}  # the last matching (an airport's stands, its real gates)


def _nose(spot) -> tuple[float, float]:
    """Where an aircraft's nose is on a stand: its middle moved on along its heading most of its radius."""
    radius = float(getattr(spot, "radius_m", 0.0) or 0.0) * 0.9
    heading = math.radians(float(getattr(spot, "heading_true", 0.0) or 0.0))
    lat = spot.lat + radius * math.cos(heading) / 111_320.0
    lon = spot.lon + radius * math.sin(heading) / (111_320.0 * max(0.1, math.cos(math.radians(spot.lat))))
    return lat, lon


def gates(geometry: AirportGeometry, real: GateData | None = None) -> list[Gate]:
    """The airport's stands; with ``real``, the gate stands named after the real gates they match."""
    parsed = [g for s in geometry.airport.parking if (g := parse(s)) is not None]
    if real is None or not real.gates:
        return parsed
    key = (id(geometry), geometry.icao + real.icao, len(real.gates))
    if key not in _MATCHED:
        # Each from its nose, where the aircraft meets the terminal: OpenStreetMap's gate is the door, not the middle of
        # the stand (Haneda's are 70 m from the stands' middles, nearer the next stand's along).
        spots = [(g.index, g.label, *_nose(g.spot)) for g in parsed if g.word == "gate"]
        _MATCHED.clear()
        _MATCHED[key] = match(spots, real, geometry.xy)
    named_by = _MATCHED[key]
    return [Gate(g.spot, g.word, r.ref, r.international, True) if (r := named_by.get(g.index)) is not None else g
            for g in parsed]


def suitable(gate: Gate, *, airline: bool, heavy: bool) -> bool:
    kind = gate.spot.kind
    if heavy:
        return kind == "gate_heavy"
    if airline:
        return kind.startswith("gate")
    return kind.startswith("ramp_ga")


def is_heavy(aircraft_type: str) -> bool:
    model = aircraft_type.upper()
    return any(model.startswith(t) or t in model for t in HEAVY_TYPES)


def occupied(gate: Gate, geometry: AirportGeometry, traffic: Iterable[TrafficTarget]) -> bool:
    here = geometry.xy(gate.spot.lat, gate.spot.lon)
    reach = max(gate.spot.radius_m, OCCUPIED_MIN_M)
    return any(t.on_ground and t.gs_kt < PARKED_KT and math.dist(here, geometry.xy(t.lat, t.lon)) <= reach
               for t in traffic)


def assign(geometry: AirportGeometry, *, airline: bool, aircraft_type: str, traffic: Iterable[TrafficTarget],
           seed: str, real: GateData | None = None, international: bool = False,
           exclude: Iterable[int] = (), near: tuple[float, float] | None = None, operator: str = "",
           area: tuple[frozenset[str], frozenset[str]] | None = None, cargo: bool = False) -> Gate | None:
    """A free stand for this aircraft, picked the same way every time the same flight replays. An airliner
    with no free gate of its size gets any free gate; if the whole field is full, nothing is assigned and
    ground just says "taxi to parking". With the real gates: a stand with a real gate's name over one the
    scenery numbered on its own, an international gate for an international flight, and a domestic one otherwise.
    ``near``: (lat, lon) of a gate that turned out taken: the free one nearest to it instead. A stand the aircraft's
    wings don't fit (the sim's radius against its wingspan) isn't given while one that fits is free (an A330 sent to
    a stand too small for it). ``operator``: the airline's ICAO code ("BAW"): its own aircraft parked around say where
    its terminal is, and a stand near them is picked. ``area``: the gates' letters the pilot asked for and the ones
    they didn't want ("a Bravo or an Alpha gate, not the Sierra gates"): one of those when one's free. ``cargo``: a
    freight airline's flight, to a cargo stand that fits it (a FedEx 757 was sent to passenger gate B1)."""
    traffic = list(traffic)
    heavy = airline and is_heavy(aircraft_type)
    span = wingspan_m(aircraft_type)
    everything = gates(geometry, real)
    skip = set(exclude)  # a gate the pilot said is taken, whatever the sim's traffic shows
    free = [g for g in everything if not occupied(g, geometry, traffic) and g.index not in skip]
    choices = [g for g in free if suitable(g, airline=airline, heavy=heavy)]
    if not choices and airline:
        choices = [g for g in free if g.word == "gate"]
    if not choices and airline and free:
        # No gates at all in the scenery (Krasnoyarsk's: 37 GA spots of 7 and 14 m): the biggest free stands, not
        # nothing and "taxi to the apron" ("calling every spot too small for me")
        top = max(g.spot.radius_m for g in free)
        choices = [g for g in free if g.spot.radius_m >= top - 2.0]
    if span:
        fitting = [g for g in choices if fits_stand(g.spot.radius_m, span)]
        if not fitting and choices and heavy:
            # No heavy gate fits by the scenery's radius (all Dubai's say 32 m, its A380 gates among them): the biggest
            # of them, not a remote stand on a cargo ramp that does (an A380 of Emirates was sent to S5).
            top = max(g.spot.radius_m for g in choices)
            fitting = [g for g in choices if g.spot.radius_m >= top - 2.0]
        if not fitting and airline:
            fitting = [g for g in free if g.word == "gate" and fits_stand(g.spot.radius_m, span)]
        choices = fitting or choices
    freight = [g for g in ramp_stands(everything, "cargo", span) if g in free and (not span or fits_stand(g.spot.radius_m, span))] \
        if cargo and area is None else []
    choices = freight or choices
    if not choices:
        return None
    if area is not None:
        wanted, unwanted = area
        asked = [g for g in choices if _letter(g) not in unwanted and (not wanted or _letter(g) in wanted)]
        if not asked and wanted:  # none of them fits the scenery's radius: the biggest free gates there
            asked = [g for g in free if g.word == "gate" and _letter(g) in wanted]
            top = max((g.spot.radius_m for g in asked), default=0.0)
            asked = [g for g in asked if g.spot.radius_m >= top - 2.0]
        choices = asked or choices
    usual = [g for g in choices if not odd_number(g, everything)]
    choices = usual or choices
    if airline and not freight:  # a real gate (E9), not a stand the real gates didn't name (the scenery's "88")
        choices = [g for g in choices if g.real] or choices
        if any(g.international for g in everything):
            choices = [g for g in choices if g.international == international] or choices
    choices.sort(key=lambda g: g.index)
    if near is not None:  # instead of one that was taken: the closest to it
        there = geometry.xy(*near)
        return min(choices, key=lambda g: (math.dist(there, geometry.xy(g.spot.lat, g.spot.lon)), g.index))
    own = [geometry.xy(t.lat, t.lon) for t in traffic if operator and t.on_ground and t.gs_kt < PARKED_KT
           and ((t.atc_id or "").upper().startswith(operator.upper()) or (t.airline or "").upper() == operator.upper())]
    if own:
        # The airline's terminal: the stands nearest its own parked aircraft (British Airways at Haneda's third
        # terminal, not the second's gate 58).
        def apart(g: Gate) -> float:
            xy = geometry.xy(g.spot.lat, g.spot.lon)
            return min(math.dist(xy, o) for o in own)
        choices = sorted(choices, key=apart)[:OWN_TERMINAL_PICK]
    return random.Random(zlib.crc32(f"gate{geometry.airport.icao}{seed}".encode())).choice(choices)


def _letter(gate: Gate) -> str:
    return "".join(c for c in gate.label if c.isalpha())[:1].upper()


def requested_area(tokens: list[Token]) -> tuple[frozenset[str], frozenset[str]] | None:
    """The gates' letters asked for ("can we get a Bravo gate, an Alpha gate or a Hotel gate, but not the Sierra
    gates", "a gate in the B concourse"), and the ones not wanted: (wanted, unwanted); None when it names none.
    "a gate" is the article: a letter A is one only after "an", "the" or "in" ("an Alpha gate")."""
    wanted: set[str] = set()
    unwanted: set[str] = set()
    for i, token in enumerate(tokens):
        if token.text not in ("gate", "gates", "concourse", "pier", "terminal") or i == 0:
            continue
        letter = tokens[i - 1].text
        if len(letter) != 1 or not letter.isalpha():
            continue
        if letter == "a" and (i < 2 or tokens[i - 2].text not in ("an", "the", "in")):
            continue
        before = {t.text for t in tokens[max(0, i - 4):i - 1]}
        (unwanted if before & {"not", "no", "avoid", "except"} else wanted).add(letter.upper())
    return (frozenset(wanted), frozenset(unwanted)) if wanted or unwanted else None


def odd_number(gate: Gate, everything: list[Gate]) -> bool:
    """A stand numbered unlike the gates around it: Seattle's scenery has "B 241", "B 249", "B 251" among B1-B16,
    extra positions a controller wouldn't send anybody to by that name."""
    letters = "".join(c for c in gate.label if c.isalpha())[:1]
    digits = "".join(c for c in gate.label if c.isdigit())
    group = ["".join(c for c in g.label if c.isdigit()) for g in everything
             if g.word == gate.word and "".join(c for c in g.label if c.isalpha())[:1] == letters]
    short = sum(1 for d in group if 0 < len(d) <= 2)
    return len(digits) >= 3 and short > len(group) / 2


def parked_at(geometry: AirportGeometry, lat: float, lon: float, real: GateData | None = None) -> Gate | None:
    """The stand an aircraft is sitting on, if any."""
    here = geometry.xy(lat, lon)
    near = [(math.dist(here, geometry.xy(g.spot.lat, g.spot.lon)), g) for g in gates(geometry, real)]
    near = [(d, g) for d, g in near if d <= max(g.spot.radius_m, NEAR_SPOT_M)]
    return min(near, key=lambda dg: dg[0])[1] if near else None


# Letters Whisper writes as other words before a gate's number: "request taxi to Gulf 8" was G8 (and got G6).
HEARD_LETTERS = {"gulf": "g"}
SPOT_WORDS = ("space", "spot", "parking")  # a ramp's stands: "space 84 will do", "parking 12"
GATE_CORRECTED = {"sorry", "correction", "no", "actually", "mean", "meant", "rather", "instead"}


def requested(tokens: list[Token]) -> str | None:
    """The gate a pilot asks for ("gate Echo 9", "taxi to B 25", "stand 46", "gate 46B", "can we get Echo 9 as our
    gate"): "E9", "B25", "46", "46B"; None."""
    tokens = [replace(t, kind="letter", text=HEARD_LETTERS[t.text])
              if t.text in HEARD_LETTERS and k + 1 < len(tokens) and tokens[k + 1].text.isdigit() else t
              for k, t in enumerate(tokens)]
    found: list[tuple[int, str]] = []
    for i, token in enumerate(tokens):
        if token.text not in ("gate", "stand", "to", *SPOT_WORDS):
            continue
        rest = [t for t in tokens[i + 1:i + 5] if t.text not in ("at", "number", "the")][:3]  # "gate at Alpha 73"
        # A letter after the number is its own ("gate N60R": Hong Kong has an N60L beside it), not "a" of the next words
        side = rest[2].text.upper() if len(rest) == 3 and len(rest[2].text) == 1 and rest[2].text.isalpha() \
            and rest[2].text not in ("a", "i") else ""
        rest = rest[:2]
        if len(rest) == 2 and len(rest[0].text) == 1 and rest[0].text.isalpha() and rest[1].text.isdigit():
            found.append((i, rest[0].text.upper() + rest[1].text + side))
        elif token.text in ("gate", "stand", *SPOT_WORDS) and rest and rest[0].text.isdigit() \
                and not (token.text in SPOT_WORDS and len(rest) == 2 and rest[1].text in ("minute", "minutes", "miles")):
            if len(rest) == 2 and len(rest[1].text) == 1 and rest[1].text.isalpha():
                found.append((i, rest[0].text + rest[1].text.upper()))  # "gate 46B": its letter after it (Los Angeles's 46B was "46")
            else:
                found.append((i, rest[0].text))
    if found:
        # Corrected on the way ("can we get a gate 9? Sorry. Gate A9, please"): the last one named is the one meant
        first, last = found[0], found[-1]
        if any(t.text in GATE_CORRECTED for t in tokens[first[0]:last[0]]):
            return last[1]
        return first[1]
    for i, token in enumerate(tokens):  # the gate named before the word: "Echo 9 as our gate"
        if token.text not in ("gate", "stand"):
            continue
        before = tokens[max(0, i - 5):i]
        for a, b in zip(before, before[1:]):
            if len(a.text) == 1 and a.text.isalpha() and a.text != "a" and b.text.isdigit():
                return a.text.upper() + b.text
    return None


def nearest_named(geometry: AirportGeometry, label: str, real: GateData | None, taken: set[int],
                  traffic) -> Gate | None:
    """A gate asked for that the scenery hasn't (Las Vegas's E9, between E8 and E10): the free one of its letter
    numbered nearest to it; None without a letter and a number, or none of that letter free."""
    want = label.upper().replace(" ", "")
    if len(want) > 2 and want[-1].isalpha() and want[1:-1].isdigit():
        want = want[:-1]  # no N60R here: N60, or the nearest to it
    letter, digits = want[:1], want[1:]
    if not letter.isalpha() or not digits.isdigit():
        return None
    same = []
    for g in gates(geometry, real):
        name = g.label.upper().replace(" ", "")
        number = "".join(c for c in name[1:] if c.isdigit())
        if g.word != "gate" or name[:1] != letter or not number or g.index in taken or occupied(g, geometry, traffic):
            continue
        same.append((abs(int(number) - int(digits)), int(number), g))
    return min(same, key=lambda x: (x[0], x[1]))[2] if same else None


def named(geometry: AirportGeometry, label: str, real: GateData | None = None) -> Gate | None:
    """The gate called ``label`` ("E9" is "GATE E 9" or "GATE E9", or the stand matched to the real gate E9), else the
    ramp's stand of that number ("PARKING 84"), or None if there's none by that name."""
    want = label.upper().replace(" ", "")
    same = [g for g in gates(geometry, real) if g.label.upper().replace(" ", "") == want]
    return next((g for g in same if g.word == "gate"), same[0] if same else None)
