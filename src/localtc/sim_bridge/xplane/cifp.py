"""X-Plane's procedures and fixes, from its own navdata: the SIDs, STARs and approaches LocalTC gets from MSFS's
facilities, X-Plane keeps one airport a file in ``CIFP/<ICAO>.dat`` (ARINC 424 as X-Plane writes it), the fixes and
navaids in ``earth_fix.dat`` and ``earth_nav.dat``. ``Custom Data`` (a Navigraph or other update) comes first where it
has them, as in the sim.
"""

import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from localtc.sim_api.airport import ApproachProcedure
from localtc.sim_api.events import (
    ApproachFix,
    ApproachRoute,
    ArrivalLeg,
    ArrivalProcedure,
    DepartureProcedure,
)

log = logging.getLogger(__name__)

DEFAULT_DATA = Path("Resources") / "default data"
CUSTOM_DATA = Path("Custom Data")
# The approach's letter in its CIFP name ("I05", "R06LZ", "H23-Y") as LocalTC names the kind
APPROACH_KINDS = {"I": "ils", "L": "localizer", "B": "backcourse", "R": "rnav", "H": "rnav", "P": "gps", "V": "vor",
                  "S": "vor", "D": "vordme", "N": "ndb", "Q": "ndbdme", "X": "lda", "U": "sdf", "J": "gps", "G": "ils"}
ALTITUDES = {"+": "above", "-": "below", "B": "between", "@": "at", " ": "at", "": "at", "J": "above", "H": "above",
             "V": "above", "X": "at", "G": "at", "I": "at", "C": "above"}
SID_RUNWAY_TYPES, SID_ENROUTE_TYPES = {"1", "4", "F", "T"}, {"3", "6", "S", "V"}
STAR_ENROUTE_TYPES, STAR_RUNWAY_TYPES = {"1", "4", "7", "F"}, {"3", "6", "9", "S"}


def _data_file(root: Path, name: str) -> Path | None:
    for base in (root / CUSTOM_DATA, root / DEFAULT_DATA):
        if (base / name).exists():
            return base / name
    return None


class NavData:
    """Fixes and navaids by ident (and region, or the airport a terminal one belongs to), read once when first asked."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = threading.Lock()
        self._fixes: dict[tuple[str, str], tuple[float, float]] | None = None
        self.localizers: dict[tuple[str, str], str] = {}  # (airport, runway) -> its ILS/LOC ident
        self._vors: dict[tuple[int, int], list[tuple[float, float, float]]] = {}  # by degree: lat, lon, variation

    def _load(self) -> dict[tuple[str, str], tuple[float, float]]:
        with self._lock:
            if self._fixes is not None:
                return self._fixes
            fixes: dict[tuple[str, str], tuple[float, float]] = {}
            path = _data_file(self.root, "earth_fix.dat")
            for line in _rows(path):
                p = line.split()
                if len(p) >= 5:
                    try:
                        latlon = (float(p[0]), float(p[1]))
                    except ValueError:
                        continue
                    fixes.setdefault((p[2], p[4]), latlon)  # by region
                    if p[3] != "ENRT":
                        fixes.setdefault((p[2], p[3]), latlon)  # and by the airport it's a terminal fix of
            path = _data_file(self.root, "earth_nav.dat")
            for line in _rows(path):
                p = line.split()
                if len(p) < 10 or not p[0].isdigit():
                    continue
                kind = int(p[0])
                try:
                    latlon = (float(p[1]), float(p[2]))
                except ValueError:
                    continue
                if kind in (2, 3, 12, 13):  # NDB, VOR, DME
                    fixes.setdefault((p[7], p[9]), latlon)
                    if kind == 3:  # a VOR's variation (east positive): the airports' round it
                        try:
                            self._vors.setdefault((int(latlon[0] // 1), int(latlon[1] // 1)), []).append(
                                (latlon[0], latlon[1], float(p[6])))
                        except ValueError:
                            pass
                elif kind in (4, 5) and len(p) >= 11:  # an ILS's localizer, or a localizer alone
                    self.localizers.setdefault((p[8], p[10]), p[7])
            self._fixes = fixes
            log.info("X-Plane: %d fixes and navaids", len(fixes))
            return fixes

    def variation(self, lat: float, lon: float) -> float | None:
        """The magnetic variation round (lat, lon), east positive: the nearest VOR's within a few degrees."""
        self._load()
        near = [v for dy in (-2, -1, 0, 1, 2) for dx in (-2, -1, 0, 1, 2)
                for v in self._vors.get((int(lat // 1) + dy, int(lon // 1) + dx), ())]
        if not near:
            return None
        return min(near, key=lambda v: (v[0] - lat) ** 2 + ((v[1] - lon) * 0.7) ** 2)[2]

    def position(self, ident: str, region: str, airport: str = "") -> tuple[float, float] | None:
        fixes = self._load()
        return fixes.get((ident, airport)) or fixes.get((ident, region))


def _rows(path: Path | None):
    if path is None:
        return
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            yield line


@dataclass
class Procedures:
    departures: list[DepartureProcedure] = field(default_factory=list)
    arrivals: list[ArrivalProcedure] = field(default_factory=list)
    approaches: list[ApproachRoute] = field(default_factory=list)
    published: list[ApproachProcedure] = field(default_factory=list)  # the airport's approaches as ``Airport`` has them
    localizers: dict[str, str] = field(default_factory=dict)  # runway -> ILS ident (the RWY records)


def _runway_of(name: str) -> str:
    """ "RW05" -> "05", "RW24L" -> "24L", "RW06B" (both 06L and 06R) -> "06"."""
    m = re.fullmatch(r"RW(\d{2})([LRC]?)B?", name.strip())
    return f"{m.group(1)}{m.group(2)}" if m else ""


def _approach_name(proc: str) -> tuple[str, str, str]:
    """(kind, runway, suffix) from a CIFP approach id: "I05" (ILS 05), "R06LZ" (RNAV Z 06L), "R23-Y", "VDM-A"."""
    kind = APPROACH_KINDS.get(proc[:1], "other")
    m = re.fullmatch(r"[A-Z](\d{2})([LRC]?)-?([A-Z]?)", proc)
    if m:
        return kind, m.group(1) + m.group(2), m.group(3)
    m = re.fullmatch(r"[A-Z][A-Z]*-?([A-Z])", proc)
    return kind, "", (m.group(1) if m else "")


def procedures(root: Path, icao: str, nav: NavData | None = None) -> Procedures:
    """An airport's SIDs, STARs and approaches (empty where X-Plane has no CIFP file for it)."""
    path = _data_file(root, f"CIFP/{icao.upper()}.dat")
    out = Procedures()
    if path is None:
        return out
    sids: dict[str, dict] = {}
    stars: dict[str, list[ArrivalLeg]] = {}
    apps: dict[str, dict] = {}
    for line in _rows(path):
        kind, _, rest = line.strip().partition(":")
        f = [x.strip() for x in rest.rstrip(";").split(",")]
        if kind == "RWY" and f:
            runway = _runway_of(f[0])
            if runway and len(f) > 5 and f[5]:
                out.localizers[runway] = f[5]
            continue
        if kind not in ("SID", "STAR", "APPCH") or len(f) < 28:
            continue
        route, proc, transition, fix, region = f[1], f[2], f[3], f[4], f[5]
        if kind == "SID":
            s = sids.setdefault(proc, {"runways": [], "enroute": [], "fixes": []})
            if transition.startswith("RW") and route in SID_RUNWAY_TYPES | {"2", "5", "M"}:
                rw = _runway_of(transition)
                if rw and rw not in s["runways"]:
                    s["runways"].append(rw)
            elif route in SID_ENROUTE_TYPES and transition and transition not in s["enroute"]:
                s["enroute"].append(transition)
            if fix and fix not in s["fixes"]:
                s["fixes"].append(fix)
        elif kind == "STAR":
            if not fix:
                continue
            pos = nav.position(fix, region, icao) if nav is not None else None
            alt_kind = ALTITUDES.get(f[22], "at") if f[23] or f[24] else ""
            a1, a2 = _alt(f[23]), _alt(f[24])
            if alt_kind == "between":
                a1, a2 = max(a1, a2), min(a1, a2)
            speed = int(f[27]) if f[27].isdigit() else 0
            trans = "" if route in ("2", "5", "8", "M") else transition
            stars.setdefault(proc, []).append(ArrivalLeg(
                fix=fix, lat=pos[0] if pos else None, lon=pos[1] if pos else None, altitude=alt_kind,
                alt1_ft=a1, alt2_ft=a2 if alt_kind == "between" else 0, speed_kt=speed, transition=trans))
        else:
            a = apps.setdefault(proc, {"transitions": {}, "final": [], "faf": "", "faf_alt": 0.0})
            if not fix:
                continue
            pos = nav.position(fix, region, icao) if nav is not None else None
            point = ApproachFix(ident=fix, lat=pos[0] if pos else None, lon=pos[1] if pos else None)
            if route == "A":
                a["transitions"].setdefault(transition, []).append(point)
            elif not (a["final"] and a["final"][-1].ident.startswith("RW")):  # (the missed approach after it isn't)
                if not a["final"] or a["final"][-1].ident != fix:
                    a["final"].append(point)
                if len(f[8]) >= 4 and f[8][3] == "F" and not a["faf"]:
                    a["faf"], a["faf_alt"] = fix, float(_alt(f[23]))
    for name, s in sids.items():
        out.departures.append(DepartureProcedure(name=name, runways=tuple(s["runways"]), enroute=tuple(s["enroute"]),
                                                 fixes=tuple(s["fixes"])))
    for name, legs in stars.items():
        out.arrivals.append(ArrivalProcedure(name=name, legs=tuple(legs)))
    for name, a in apps.items():
        kind, runway, suffix = _approach_name(name)
        if kind == "other":
            continue
        final = tuple(a["final"])
        transitions = tuple(tuple(t) for t in a["transitions"].values() if t)  # (as MSFS's: the final apart)
        out.approaches.append(ApproachRoute(kind=kind, runway=runway, suffix=suffix, transitions=transitions,
                                            final=final))
        out.published.append(ApproachProcedure(kind=kind, runway=runway, suffix=suffix, rnp_ar=name.startswith("H"),
                                               faf=a["faf"], faf_alt_ft=a["faf_alt"]))
    return out


def _alt(value: str) -> int:
    value = value.strip()
    if value.startswith("FL") and value[2:].isdigit():
        return int(value[2:]) * 100
    return int(value) if value.isdigit() else 0
