"""X-Plane's airports, read from its own files: what MSFS gives through SimConnect's facilities, X-Plane keeps in
``apt.dat`` (format 1200: runways, frequencies, the taxi network ATC routes on, the gates and stands).

Where: the global airports (``Global Scenery/Global Airports/Earth nav data/apt.dat``, about 360 MB) and every custom
scenery pack's own, in ``Custom Scenery/scenery_packs.ini``'s order: a pack listed higher wins, as in the sim. An index
of every airport (its file, where in it, where it is) is made once and kept beside LocalTC's data, made again when a
file changes; an airport is then read alone, in a moment.
"""

import json
import logging
import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from localtc.sim_api.airport import Airport, Frequency, ParkingSpot, Runway, RunwayEnd, TaxiPath, TaxiPoint
from localtc.sim_api.geo import bearing_deg, haversine_nm

log = logging.getLogger(__name__)

INDEX_VERSION = 1
HEADERS = (b"1", b"16", b"17")  # land airport, seaplane base, heliport
GLOBAL_APT = Path("Global Scenery") / "Global Airports" / "Earth nav data" / "apt.dat"
M_PER_NM = 1852.0

# X-Plane's runway surfaces as SimConnect's (the codes the rest of LocalTC knows: water, soft ...)
SURFACES = {1: 4, 2: 0, 3: 1, 4: 12, 5: 14, 12: 21, 13: 2, 14: 8, 15: 4}
FREQUENCY_KINDS = {50: "atis", 51: "unicom", 52: "clearance", 53: "ground", 54: "tower", 55: "approach",
                   56: "departure", 1050: "atis", 1051: "unicom", 1052: "clearance", 1053: "ground", 1054: "tower",
                   1055: "approach", 1056: "departure"}
# A stand's width code (ICAO's aerodrome reference code letter, by wingspan) as a radius, half the span it takes
FREQUENCY_CODES = frozenset(str(c) for c in FREQUENCY_KINDS)
CODE_RADIUS_M = {"A": 7.5, "B": 12.0, "C": 18.0, "D": 26.0, "E": 32.5, "F": 40.0}
PARKING_NEAR_M = 250.0  # a stand is joined to the taxi network's nearest point this close


def install_path() -> Path | None:
    """Where X-Plane 12 is: the path it writes for other programs (Windows, macOS, Linux), the first that's there."""
    if sys.platform == "win32":
        homes = [Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))]
    elif sys.platform == "darwin":
        homes = [Path.home() / "Library" / "Preferences"]
    else:
        homes = [Path.home() / ".x-plane"]
    for home in homes:
        record = home / "x-plane_install_12.txt"
        try:
            for line in record.read_text(encoding="utf-8", errors="replace").splitlines():
                path = Path(line.strip())
                if line.strip() and (path / GLOBAL_APT).exists():
                    return path
        except OSError:
            continue
    return None


MAC_APP = "/X-Plane.app/Contents/MacOS/X-Plane"


def running_path() -> Path | None:
    """macOS: the folder of the X-Plane that's running. With two installed (a release and a beta), the first in X-Plane's
    own list isn't always the one flown, and its airports and procedures were read for the other's."""
    if sys.platform != "darwin":
        return None
    try:
        out = subprocess.run(["ps", "-axo", "comm="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        if line.strip().endswith(MAC_APP):
            path = Path(line.strip().removesuffix(MAC_APP))
            if (path / GLOBAL_APT).exists():
                return path
    return None


def scenery_files(root: Path) -> list[Path]:
    """The apt.dat files in priority order: the custom packs as scenery_packs.ini lists them (the global airports
    where it says, last if it doesn't)."""
    out: list[Path] = []
    ini = root / "Custom Scenery" / "scenery_packs.ini"
    global_apt = root / GLOBAL_APT
    try:
        lines = ini.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for line in lines:
        if line.startswith("SCENERY_PACK ") and not line.startswith("SCENERY_PACK_DISABLED"):
            pack = line[len("SCENERY_PACK "):].strip()
            if pack == "*GLOBAL_AIRPORTS*":
                out.append(global_apt)
                continue
            path = Path(pack)
            path = path if path.is_absolute() else root / path
            apt = path / "Earth nav data" / "apt.dat"
            if apt.exists():
                out.append(apt)
    if global_apt not in out and global_apt.exists():
        out.append(global_apt)
    return out


@dataclass(frozen=True)
class Entry:
    icao: str
    file: int  # its index in the list of files
    offset: int
    lat: float
    lon: float
    elev_ft: float
    name: str


_LINE = re.compile(rb"^(1|16|17|100|101|102|1302) +([^\r\n]*)", re.M)


def _scan(path: Path, file_no: int) -> list[Entry]:
    """Every airport in one apt.dat: its ident (its ICAO code where 1302 gives one), where it starts, and where it is
    (its datum, else its first runway's middle)."""
    data = path.read_bytes()
    out: list[Entry] = []
    current: dict | None = None

    def done() -> None:
        if current is not None and current.get("lat") is not None:
            out.append(Entry(current["icao"], file_no, current["offset"], current["lat"], current["lon"],
                             current["elev"], current["name"]))

    for m in _LINE.finditer(data):
        code, rest = m.group(1), m.group(2).split()
        if code in HEADERS:
            done()
            if len(rest) < 4:
                current = None
                continue
            current = {"icao": rest[3].decode("ascii", "replace").upper(), "offset": m.start(), "lat": None, "lon": None,
                       "elev": float(rest[0]) if rest[0].lstrip(b"-").replace(b".", b"").isdigit() else 0.0,
                       "name": b" ".join(rest[4:]).decode("utf-8", "replace"), "datum": False}
        elif current is None:
            continue
        elif code == b"1302" and len(rest) >= 2:
            key, value = rest[0], rest[1].decode("utf-8", "replace")
            if key == b"icao_code" and re.fullmatch(r"[A-Z0-9]{3,4}", value):
                current["icao"] = value
            elif key == b"datum_lat":
                current["lat"], current["datum"] = _float(value, current["lat"]), True
            elif key == b"datum_lon":
                current["lon"] = _float(value, current["lon"])
        elif code == b"100" and current["lat"] is None and len(rest) >= 18:
            current["lat"] = (_float(rest[8]) + _float(rest[17])) / 2
            current["lon"] = (_float(rest[9]) + _float(rest[18])) / 2
        elif code == b"101" and current["lat"] is None and len(rest) >= 7:
            current["lat"], current["lon"] = (_float(rest[3]) + _float(rest[6])) / 2, (_float(rest[4]) + _float(rest[7])) / 2
        elif code == b"102" and current["lat"] is None and len(rest) >= 3:
            current["lat"], current["lon"] = _float(rest[1]), _float(rest[2])
    done()
    return out


def _float(value, default: float | None = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default  # type: ignore[return-value]


class AptIndex:
    """Every airport in X-Plane's scenery, by ident, and the airports near a point."""

    def __init__(self, root: Path, cache_dir: Path | None = None) -> None:
        self.root = root
        self.files = scenery_files(root)
        self.cache = (cache_dir / "xplane_apt_index.json") if cache_dir is not None else None
        self.by_icao: dict[str, Entry] = {}
        self._grid: dict[tuple[int, int], list[Entry]] = {}
        self._load()

    def _signature(self) -> list:
        out = []
        for f in self.files:
            try:
                st = f.stat()
                out.append([str(f), st.st_size, int(st.st_mtime)])
            except OSError:
                out.append([str(f), 0, 0])
        return out

    def _load(self) -> None:
        sig = self._signature()
        entries: list[Entry] = []
        if self.cache is not None:
            try:
                held = json.loads(self.cache.read_text(encoding="utf-8"))
                if held.get("version") == INDEX_VERSION and held.get("files") == sig:
                    entries = [Entry(*e) for e in held["airports"]]
            except (OSError, ValueError, KeyError, TypeError):
                entries = []
        if not entries:
            log.info("X-Plane: indexing the airports of %d scenery files (once)", len(self.files))
            for i, f in enumerate(self.files):
                try:
                    entries += _scan(f, i)
                except OSError as exc:
                    log.warning("X-Plane: %s not read: %s", f, exc)
            if self.cache is not None:
                try:
                    self.cache.parent.mkdir(parents=True, exist_ok=True)
                    self.cache.write_text(json.dumps({"version": INDEX_VERSION, "files": sig, "airports": [
                        [e.icao, e.file, e.offset, round(e.lat, 6), round(e.lon, 6), e.elev_ft, e.name] for e in entries]}),
                        encoding="utf-8")
                except OSError:
                    log.warning("X-Plane: the airport index wasn't saved")
        for e in entries:  # (the files come highest priority first: the first of an ident wins)
            if e.icao not in self.by_icao:
                self.by_icao[e.icao] = e
        for e in self.by_icao.values():
            self._grid.setdefault((int(math.floor(e.lat)), int(math.floor(e.lon))), []).append(e)
        log.info("X-Plane: %d airports", len(self.by_icao))

    def near(self, lat: float, lon: float, within_nm: float) -> list[tuple[float, Entry]]:
        """(distance, airport) within ``within_nm``, nearest first."""
        span_lat = int(math.ceil(within_nm / 60.0)) + 1
        span_lon = int(math.ceil(within_nm / (60.0 * max(0.05, math.cos(math.radians(lat)))))) + 1
        cy, cx = int(math.floor(lat)), int(math.floor(lon))
        out = []
        for y in range(cy - span_lat, cy + span_lat + 1):
            for x in range(cx - span_lon, cx + span_lon + 1):
                for e in self._grid.get((y, ((x + 180) % 360) - 180), ()):
                    d = haversine_nm(lat, lon, e.lat, e.lon)
                    if d <= within_nm:
                        out.append((d, e))
        return sorted(out, key=lambda x: x[0])

    def lines(self, icao: str) -> list[str]:
        """An airport's rows, its header to the next airport's."""
        e = self.by_icao.get(icao.upper())
        if e is None:
            return []
        out: list[str] = []
        with open(self.files[e.file], "rb") as f:
            f.seek(e.offset)
            first = True
            for raw in f:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                head = line.split(" ", 1)[0]
                if not first and head in ("1", "16", "17", "99"):
                    break
                first = False
                out.append(line)
        return out

    def airport(self, icao: str, magvar: float = 0.0) -> Airport | None:
        lines = self.lines(icao)
        return parse_airport(lines, icao.upper(), magvar) if lines else None


def _ident(value: str) -> RunwayEnd:
    m = re.fullmatch(r"(\d{1,2})([LRCWS]?)", value.strip().upper())
    if m is None:
        return RunwayEnd(number=0, designator=value.strip().upper()[:3])
    return RunwayEnd(number=int(m.group(1)), designator=m.group(2) if m.group(2) != "S" else "")


def _runway(ends: tuple[tuple[str, float, float], tuple[str, float, float]], width_m: float, surface: int,
            elev_ft: float) -> Runway:
    (id1, lat1, lon1), (id2, lat2, lon2) = ends
    return Runway(lat=(lat1 + lat2) / 2, lon=(lon1 + lon2) / 2, elev_ft=elev_ft,
                  heading_true=round(bearing_deg(lat1, lon1, lat2, lon2), 2),
                  length_m=round(haversine_nm(lat1, lon1, lat2, lon2) * M_PER_NM, 1), width_m=width_m,
                  primary=_ident(id1), secondary=_ident(id2), surface=surface)


def _frequency(code: int, value: str, name: str, towered: bool) -> Frequency | None:
    kind = FREQUENCY_KINDS.get(code)
    if kind is None:
        return None
    try:
        raw = int(value)
    except ValueError:
        return None
    mhz = raw / 1000.0 if code >= 1000 else raw / 100.0
    lowered = name.lower()
    if kind == "atis" and "awos" in lowered:
        kind = "awos"
    elif kind == "atis" and "asos" in lowered:
        kind = "asos"
    elif kind == "unicom" and not towered:
        kind = "ctaf"
    elif kind == "approach" and "center" in lowered or kind == "approach" and "centre" in lowered:
        kind = "center"
    return Frequency(kind=kind, mhz=round(mhz, 3), name=name.strip())


def _parking_kind(kind: str, types: str, width: str, operation: str) -> str:
    code = width.upper() if width else ""
    heavy = code in ("D", "E", "F") or "heavy" in types
    if operation == "cargo":
        return "ramp_cargo"
    if operation == "military":
        return "ramp_mil_cargo"
    if kind == "gate" or operation == "airline":
        if heavy:
            return "gate_heavy"
        return "gate_medium" if code == "C" or (not code and "jets" in types) else "gate_small"
    if kind == "hangar" or kind == "tie_down" or operation == "general_aviation":
        return "ramp_ga_large" if heavy or code == "C" else "ramp_ga_medium" if code == "B" else "ramp_ga_small"
    if "helos" in types and "jets" not in types and "props" not in types:
        return "ramp_ga_small"
    return "ramp_ga_medium" if code in ("B", "C") else "ramp_ga_small" if code == "A" else "ramp_ga"


def parse_airport(lines: list[str], icao: str, magvar: float = 0.0) -> Airport | None:
    """An airport's rows (``AptIndex.lines``) as LocalTC's ``Airport``. ``magvar``: east positive, where the caller
    knows it (the aircraft's, near enough round its own airport)."""
    head = lines[0].split()
    if len(head) < 5:
        return None
    elev_ft = _float(head[1])
    name = " ".join(head[5:])
    meta: dict[str, str] = {}
    runways: list[Runway] = []
    freqs: list[tuple[int, str, str]] = []
    nodes: dict[int, tuple[float, float, str]] = {}  # id -> lat, lon, usage
    edges: list[dict] = []
    vehicle_edges: list[tuple[int, int, str]] = []
    stands: list[dict] = []
    for line in lines[1:]:
        parts = line.split()
        if not parts:
            continue
        code = parts[0]
        if code == "1302" and len(parts) >= 3:
            meta[parts[1]] = " ".join(parts[2:])
        elif code == "100" and len(parts) >= 20:
            runways.append(_runway(((parts[8], _float(parts[9]), _float(parts[10])),
                                    (parts[17], _float(parts[18]), _float(parts[19]))),
                                   _float(parts[1]), SURFACES.get(int(_float(parts[2])), 4 if _float(parts[2]) < 50 else 0),
                                   elev_ft))
        elif code == "101" and len(parts) >= 9:
            runways.append(_runway(((parts[3], _float(parts[4]), _float(parts[5])),
                                    (parts[6], _float(parts[7]), _float(parts[8]))), _float(parts[1]), 2, elev_ft))
        elif code in FREQUENCY_CODES and len(parts) >= 2:
            freqs.append((int(code), parts[1], " ".join(parts[2:])))
        elif code == "1201" and len(parts) >= 5:
            nodes[int(parts[4])] = (_float(parts[1]), _float(parts[2]), parts[3])
        elif code == "1202" and len(parts) >= 5:
            edges.append({"a": int(parts[1]), "b": int(parts[2]), "type": parts[4],
                          "name": parts[5] if len(parts) > 5 else "", "zones": []})
        elif code == "1204" and len(parts) >= 3 and edges:
            edges[-1]["zones"].append((parts[1], parts[2]))
        elif code == "1206" and len(parts) >= 3:
            vehicle_edges.append((int(parts[1]), int(parts[2]), parts[4] if len(parts) > 4 else ""))
        elif code == "1300" and len(parts) >= 6:
            stands.append({"lat": _float(parts[1]), "lon": _float(parts[2]), "hdg": _float(parts[3]) % 360,
                           "kind": parts[4], "types": parts[5], "name": " ".join(parts[6:]).strip(),
                           "width": "", "operation": ""})
        elif code == "1301" and len(parts) >= 2 and stands:
            stands[-1]["width"] = parts[1]
            stands[-1]["operation"] = parts[2] if len(parts) > 2 else ""
    icao = meta.get("icao_code", icao) or icao
    towered = meta.get("tower_service_type", "") == "atc" or any(c in (54, 1054) for c, _, _ in freqs)
    frequencies = tuple(f for c, v, n in freqs if (f := _frequency(c, v, n, towered)) is not None)
    lat = _float(meta.get("datum_lat"), None) if meta.get("datum_lat") else None
    lon = _float(meta.get("datum_lon"), None) if meta.get("datum_lon") else None
    if lat is None or lon is None:
        if runways:
            lat, lon = sum(r.lat for r in runways) / len(runways), sum(r.lon for r in runways) / len(runways)
        elif nodes:
            lat, lon = next(iter(nodes.values()))[:2]
        elif stands:
            lat, lon = stands[0]["lat"], stands[0]["lon"]
        else:
            return None
    points, paths = _taxi_network(nodes, edges, vehicle_edges)
    parking = tuple(
        ParkingSpot(index=i, name=s["name"] or f"PARKING {i + 1}", kind=_parking_kind(s["kind"], s["types"], s["width"],
                                                                                      s["operation"]),
                    lat=s["lat"], lon=s["lon"], heading_true=round(s["hdg"], 1),
                    radius_m=CODE_RADIUS_M.get(s["width"].upper(), 0.0) if s["width"] else
                    (26.0 if "heavy" in s["types"] else 18.0 if "jets" in s["types"] else 12.0))
        for i, s in enumerate(stands))
    paths += _parking_paths(points, paths, parking)
    return Airport(icao=icao, name=name, region=meta.get("region_code", ""), lat=lat, lon=lon, elev_ft=elev_ft,
                   magvar=round(magvar, 1), runways=tuple(runways), frequencies=frequencies, taxi_points=tuple(points),
                   taxi_paths=tuple(paths), parking=parking)


def _taxi_network(nodes: dict[int, tuple[float, float, str]], edges: list[dict],
                  vehicle_edges: list[tuple[int, int, str]]) -> tuple[list[TaxiPoint], list[TaxiPath]]:
    """The taxi network as points and paths. A hold-short point is where a taxiway outside a runway's protected area
    (1204: departure, arrival, ILS) meets one inside it, or meets the runway itself."""
    inside: dict[int, set[str]] = {}  # node -> the kinds of zone of the edges inside one it ends
    outside: set[int] = set()
    on_runway: set[int] = set()
    for e in edges:
        ends = (e["a"], e["b"])
        if e["type"] == "runway":
            on_runway.update(ends)
        elif e["zones"]:
            for n in ends:
                inside.setdefault(n, set()).update(kind for kind, _ in e["zones"])
        else:
            outside.update(ends)
    points: list[TaxiPoint] = []
    for node, (lat, lon, _usage) in sorted(nodes.items()):
        kind = "normal"
        if node in outside and node in inside and node not in on_runway:
            kind = "ils_hold_short" if inside[node] == {"ils"} else "hold_short"
        elif node in outside and node in on_runway and node not in inside:
            kind = "hold_short"  # (no protected area given: the runway's edge is the line)
        points.append(TaxiPoint(index=node, kind=kind, lat=lat, lon=lon))
    paths: list[TaxiPath] = []
    for e in edges:
        if e["a"] not in nodes or e["b"] not in nodes:
            continue
        if e["type"] == "runway":
            ident = e["name"].split("/")[0].strip().upper() if e["name"] else ""
            paths.append(TaxiPath(kind="runway", start=e["a"], end=e["b"], runway=ident))
        else:
            letter = e["type"].split("_")[-1].upper() if "_" in e["type"] else ""
            width = {"A": 7.5, "B": 10.5, "C": 15.0, "D": 18.0, "E": 23.0, "F": 25.0}.get(letter, 0.0)
            paths.append(TaxiPath(kind="taxi" if e["name"] else "path", start=e["a"], end=e["b"], name=e["name"],
                                  width_m=width))
    for a, b, name in vehicle_edges:
        if a in nodes and b in nodes:
            paths.append(TaxiPath(kind="vehicle", start=a, end=b, name=name))
    return points, paths


def _parking_paths(points: list[TaxiPoint], paths: list[TaxiPath], parking: tuple[ParkingSpot, ...]) -> list[TaxiPath]:
    """Each stand joined to the nearest point of the taxiways (X-Plane draws its lead-in, but doesn't link it): its
    way in and out."""
    taxi_nodes = {p.start for p in paths if p.kind in ("taxi", "path")} | {p.end for p in paths if p.kind in ("taxi", "path")}
    candidates = [p for p in points if p.index in taxi_nodes and not p.is_hold_short]
    if not candidates:
        return []
    grid: dict[tuple[int, int], list[TaxiPoint]] = {}
    for p in candidates:
        grid.setdefault((int(p.lat * 500), int(p.lon * 500)), []).append(p)
    out = []
    for s in parking:
        key = (int(s.lat * 500), int(s.lon * 500))
        near = [p for dy in (-1, 0, 1) for dx in (-1, 0, 1) for p in grid.get((key[0] + dy, key[1] + dx), ())]
        if not near:
            near = candidates
        best = min(near, key=lambda p: haversine_nm(s.lat, s.lon, p.lat, p.lon))
        if haversine_nm(s.lat, s.lon, best.lat, best.lon) * M_PER_NM <= PARKING_NEAR_M:
            out.append(TaxiPath(kind="parking", start=best.index, end=s.index, name=""))
    return out
