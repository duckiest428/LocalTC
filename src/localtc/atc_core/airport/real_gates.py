"""Real gate names and international gates, from OpenStreetMap, matched onto the sim's stands.

The sim's parking spots carry only a prefix and a number ("GATE 88"); many sceneries number stands nothing
like the airport does, and none say which gates take international flights. OpenStreetMap maps most large
airports' gates (``aeroway=gate`` with ``ref=E9``) and terminals (``aeroway=terminal``, "Terminal 3",
"International Terminal"). Each OSM gate sits at the terminal's door; the sim's stand is 20-80 m out on the
apron, so each OSM gate is matched to the nearest stand it reaches, nearest pairs first, one to one.

Stands mapped as ``aeroway=parking_position`` (Zurich's) count as gates too. And the taxiways (``aeroway=taxiway``
with a ``ref``) name the sim's taxi paths where the scenery left them unnamed: Zurich's has no taxiway names at all,
and ATC could only say "taxi to the apron".

This module only parses and matches; the fetch and its cache are ``localtc.gate_data``.
"""

import math
import re
from dataclasses import dataclass, field
from typing import Any

import msgspec

from localtc.atc_core.airport.geometry import PHONETIC
from localtc.sim_api import Airport

MATCH_M = 90.0  # an OSM gate this far from a stand's centre names it
LABEL_SAME_M, LABEL_SLACK_M = 30.0, 25.0  # a stand named like an OSM gate keeps it that close, or near as the nearest
TAXIWAY_MATCH_M = 30.0  # an OSM taxiway this close to the middle of an unnamed taxi path names it ...
TAXIWAY_MATCH_DEG = 35.0  # ... if it runs the same way (a taxiway crossing it doesn't)
UNNAMED_SHARE = 0.3  # the scenery leaves this share of its taxi paths unnamed or more: OSM names those
RENAME_M = 12.0  # a path the scenery names lying this close along an OSM taxiway of another name takes OSM's ...
RENAME_MIN_M = 10.0  # ... if it's this long at least (not a point at a junction)
INTERNATIONAL_WORDS = ("international", "intl", "int'l", "tom bradley")

# Gates OSM doesn't mark: the concourses that take international arrivals (customs), by gate letter.
INTERNATIONAL_GATES: dict[str, tuple[str, ...]] = {
    "KLAS": ("E",), "KSEA": ("S",), "KSFO": ("A", "G"), "KDEN": ("A",), "KORD": ("M",), "KATL": ("E", "F"),
    "KIAH": ("D",), "KDFW": ("D",), "KMIA": ("E", "J"), "KBOS": ("E",),
}


@dataclass(frozen=True)
class RealGate:
    ref: str  # "E9"
    lat: float
    lon: float
    international: bool = False


@dataclass(frozen=True)
class RealTaxiway:
    ref: str  # "E4"
    line: tuple[tuple[float, float], ...]  # (lat, lon) along it


class StaleGates(ValueError):
    """A gate cache written by an earlier LocalTC: fetched again (and used meanwhile)."""


@dataclass(frozen=True)
class GateData:
    icao: str
    gates: tuple[RealGate, ...] = ()
    source: str = "OpenStreetMap"
    taxiways: tuple[RealTaxiway, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {"icao": self.icao, "source": self.source, "version": 3,
                "gates": [[g.ref, g.lat, g.lon, int(g.international)] for g in self.gates],
                "taxiways": [[w.ref, [[round(la, 6), round(lo, 6)] for la, lo in w.line]] for w in self.taxiways]}

    @classmethod
    def from_json(cls, data: dict[str, Any], *, older: bool = False) -> "GateData":
        """``older``: one cached by an earlier LocalTC taken as it is (no taxiways, maybe a big airport's gates missed),
        to use until it's fetched again; otherwise such a one is a ``StaleGates`` error."""
        if data.get("version", 1) < 3 and not older:
            raise StaleGates("cached before taxiways were kept, or by a query that missed a big airport's (version 2)")
        return cls(str(data["icao"]), tuple(RealGate(str(r), float(la), float(lo), bool(i)) for r, la, lo, i in data["gates"]),
                   str(data.get("source", "OpenStreetMap")),
                   tuple(RealTaxiway(str(r), tuple((float(a), float(b)) for a, b in line)) for r, line in data.get("taxiways", ())))


@dataclass
class _Terminal:
    international: bool
    ring: list[tuple[float, float]] = field(default_factory=list)  # (lat, lon)


def _taxiway_ref(ref: str) -> str:
    """"E4 (from 2026-11-26)" -> "E4", "Romeo" -> "R"; "" for names that aren't a taxiway's ("Inner", "Turn Pad")."""
    ref = re.sub(r"\(.*?\)", "", ref).strip()
    if ref.lower() in PHONETIC:
        return PHONETIC[ref.lower()]
    ref = ref.upper().replace(" ", "")
    return ref if re.fullmatch(r"[A-Z]{1,2}\d{0,2}", ref) else ""


def _clean_ref(ref: str) -> str:
    """"E 9", "Gate E9", "e9" -> "E9"; "" for refs nobody says ("1;2", too long)."""
    ref = ref.upper().replace("GATE", "").replace(" ", "").replace("-", "")
    return ref if ref and len(ref) <= 5 and ref.isalnum() and any(c.isdigit() for c in ref) else ""


def _inside(lat: float, lon: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    for (a_lat, a_lon), (b_lat, b_lon) in zip(ring, ring[1:] + ring[:1]):
        if (a_lon > lon) != (b_lon > lon) and lat < (b_lat - a_lat) * (lon - a_lon) / (b_lon - a_lon) + a_lat:
            inside = not inside
    return inside


def _near_ring(lat: float, lon: float, ring: list[tuple[float, float]], m: float = 30.0) -> bool:
    k = math.cos(math.radians(lat))
    return _inside(lat, lon, ring) or any(math.hypot((p - lat) * 111_320, (q - lon) * 111_320 * k) <= m for p, q in ring)


def parse_overpass(icao: str, data: dict[str, Any]) -> GateData:
    """Overpass JSON (gate nodes, terminal ways with ``out geom``) -> the airport's gates."""
    icao = icao.upper()
    terminals = []
    for e in data.get("elements", ()):
        tags = e.get("tags", {})
        if e.get("type") == "way" and tags.get("aeroway") == "terminal" and e.get("geometry"):
            words = " ".join(tags.get(k, "") for k in ("name", "long_name", "alt_name", "official_name")).lower()
            terminals.append(_Terminal(any(w in words for w in INTERNATIONAL_WORDS),
                                       [(p["lat"], p["lon"]) for p in e["geometry"]]))
    letters = INTERNATIONAL_GATES.get(icao, ())
    gates: dict[str, RealGate] = {}
    taxiways = []
    for e in data.get("elements", ()):
        tags = e.get("tags", {})
        if e.get("type") == "way" and tags.get("aeroway") == "taxiway" and e.get("geometry"):
            if ref := _taxiway_ref(tags.get("ref", "")):
                taxiways.append(RealTaxiway(ref, tuple((p["lat"], p["lon"]) for p in e["geometry"])))
            continue
        if e.get("type") != "node" or tags.get("aeroway") not in ("gate", "parking_position"):
            continue
        ref = _clean_ref(tags.get("ref", "") or tags.get("name", ""))
        if not ref or ref in gates:
            continue
        lat, lon = float(e["lat"]), float(e["lon"])
        international = (tags.get("international") == "yes" or ref[0] in letters and ref[0].isalpha()
                         or any(t.international and _near_ring(lat, lon, t.ring) for t in terminals))
        gates[ref] = RealGate(ref, lat, lon, international)
    return GateData(icao, tuple(sorted(gates.values(), key=lambda g: g.ref)), taxiways=tuple(taxiways))


def _segment_distance(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    """(metres from p to the segment ab, the segment's bearing in degrees 0-180)."""
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    u = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return math.hypot(px - (ax + u * dx), py - (ay + u * dy)), math.degrees(math.atan2(dx, dy)) % 180


def _letters(name: str) -> str:
    """A taxiway's letters: "Z" for Z10 and Z11. Two names with the same letters are one family, numbered differently:
    the scenery's number is kept, as the signs the pilot sees say it (Dubai's sim and the pilot's tracking software
    said Z10 where OpenStreetMap had Z11)."""
    return "".join(c for c in name.upper() if c.isalpha())


def name_taxiways(airport: Airport, data: GateData, xy) -> Airport | None:
    """The airport with its taxi paths named after the real taxiway (OSM's) each lies along; None when nothing changes
    (OSM has no taxiways here, or they agree with the scenery). ``xy(lat, lon)`` -> metres.

    - An unnamed path gets the name of the OSM taxiway it lies along, when the scenery leaves enough of them unnamed
      (``UNNAMED_SHARE``): Zurich's names none; Des Moines's names only A and B.
    - A named path lying right on an OSM taxiway of another name (``RENAME_M``), with none of its own name near,
      takes the real name: Des Moines's scenery calls taxiway P "A", and ATC sent a flight "via A" where the charts
      say P. Not one of its own family numbered differently (``_letters``): Z10 stays Z10.
    """
    if not data.taxiways:
        return None
    taxi = [p for p in airport.taxi_paths if p.kind in ("taxi", "path")]
    fill = bool(taxi) and sum(1 for p in taxi if not p.name) >= UNNAMED_SHARE * len(taxi)
    points = {p.index: xy(p.lat, p.lon) for p in airport.taxi_points}
    lines = [(w.ref, [xy(la, lo) for la, lo in w.line]) for w in data.taxiways]
    named = []
    changed = False
    for path in airport.taxi_paths:
        a, b = points.get(path.start), points.get(path.end)
        if path.kind not in ("taxi", "path") or a is None or b is None or (path.name and math.dist(a, b) < RENAME_MIN_M) \
                or (not path.name and not fill):
            named.append(path)
            continue
        middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        heading = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 180
        best: tuple[float, str] | None = None
        own_near = False
        for ref, line in lines:
            for p, q in zip(line, line[1:]):
                distance, bearing = _segment_distance(middle, p, q)
                turn = abs(bearing - heading)
                if distance <= TAXIWAY_MATCH_M and ref == path.name:
                    own_near = True
                if distance <= TAXIWAY_MATCH_M and min(turn, 180 - turn) <= TAXIWAY_MATCH_DEG \
                        and (best is None or distance < best[0]):
                    best = (distance, ref)
        if best is not None and not path.name:
            named.append(msgspec.structs.replace(path, name=best[1]))
            changed = True
        elif best is not None and path.name and best[1] != path.name and best[0] <= RENAME_M and not own_near \
                and _letters(best[1]) != _letters(path.name):
            named.append(msgspec.structs.replace(path, name=best[1]))
            changed = True
        else:
            named.append(path)
    return msgspec.structs.replace(airport, taxi_paths=tuple(named)) if changed else None


def match(spots: list[tuple[int, str, float, float]], data: GateData, xy) -> dict[int, RealGate]:
    """Each stand (index, its own label, lat, lon) named by the OSM gate nearest it: a stand already labelled like an
    OSM gate keeps it; the scenery's other lettered names ("Q15") stay its own; the bare numbers ("88") and the
    odd extra positions ("B248") pair up with the OSM gates nearest first, one to one, within MATCH_M.
    ``xy(lat, lon)`` -> metres."""
    by_ref = {g.ref: g for g in data.gates}
    out: dict[int, RealGate] = {}
    used: set[str] = set()
    for index, label, lat, lon in spots:
        if (g := by_ref.get(label.upper().replace(" ", ""))) is not None and g.ref not in used:
            # Its own name only where that real gate is the one at it: Haneda's scenery numbers a row of stands one off
            # (its "148" is the stand OpenStreetMap and the paint call 149, OSM's 148 twice as far), and the pilot was
            # sent to 148 parked at 149.
            here = xy(lat, lon)
            nearest = min(math.dist(here, xy(o.lat, o.lon)) for o in data.gates)
            if math.dist(here, xy(g.lat, g.lon)) <= max(LABEL_SAME_M, nearest + LABEL_SLACK_M):
                out[index], _ = g, used.add(g.ref)
    pairs = []
    for index, label, lat, lon in spots:
        digits = sum(c.isdigit() for c in label)
        if index in out or any(c.isalpha() for c in label) and digits < 3:
            continue
        here = xy(lat, lon)
        for g in data.gates:
            if g.ref not in used and (d := math.dist(here, xy(g.lat, g.lon))) <= MATCH_M:
                pairs.append((d, index, g))
    for _, index, g in sorted(pairs, key=lambda p: (p[0], p[1])):
        if index not in out and g.ref not in used:
            out[index], _ = g, used.add(g.ref)
    return out


def country(icao: str | None) -> str:
    """The country part of an ICAO code: one letter for the US, Canada, Australia, China and Russia; two elsewhere."""
    icao = (icao or "").upper()
    return icao[:1] if icao[:1] in ("K", "C", "Y", "Z", "U") else icao[:2]


def is_international(origin: str | None, destination: str | None) -> bool:
    return bool(origin and destination) and country(origin) != country(destination)
