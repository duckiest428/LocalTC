"""An airport's departure procedures (SIDs) from the sim's navdata: which runways each is flown from and where it goes, so ATC
never clears a flight on a SID that doesn't leave from the runway it's given; and each leg of it, so the tower knows an
RNAV SID ("RNAV to KAYLN", a path from the runway) from one flown by radar vectors (a heading to fly until departure
turns the flight on course), and the altitudes published on it.

The same kind of request as ``arrivals``: the airport, its departures by name, under each its runway transitions (the runways
it's flown from) and enroute transitions, and the legs of each. The replies come as a tree, each item naming its parent.

A leg's ``TYPE`` is the ARINC 424 path and terminator, numbered in the order of their letters (the SDK's ``LegType``):
1 AF, 2 CA, 3 CD, 4 CF, 5 CI, 6 CR, 7 DF, 8 FA, 9 FC, 10 FD, 11 FM, 12 HA, 13 HF, 14 HM, 15 IF, 16 PI, 17 RF, 18 TF,
19 VA, 20 VD, 21 VI, 22 VM, 23 VR.
"""

import struct
from dataclasses import dataclass, field

from localtc.sim_api import DepartureLeg, DepartureProcedure, DeparturesData
from localtc.sim_bridge.arrivals import (
    DESCRIPTORS,
    T_AIRPORT,
    T_ENROUTE_TRANSITION,
    T_RUNWAY_TRANSITION,
    _feet,
    _printable,
    _text,
)
from localtc.sim_bridge.facilities import RUNWAY_DESIGNATORS
from localtc.sim_bridge.protocol import FacilityData

T_DEPARTURE = 10
LEG_TYPES = ("", "AF", "CA", "CD", "CF", "CI", "CR", "DF", "FA", "FC", "FD", "FM", "HA", "HF", "HM", "IF", "PI", "RF", "TF",
             "VA", "VD", "VI", "VM", "VR")
LEG_FIELDS = ("TYPE", "FIX_ICAO", "FIX_LATITUDE", "FIX_LONGITUDE", "APPROACH_ALT_DESC", "ALTITUDE1", "ALTITUDE2", "COURSE")
LEG = struct.Struct("<i8sddifff")  # (the size of an arrival's leg: a request of its own)
LEG_NAME_ONLY = struct.Struct("<i8s")  # TYPE, FIX_ICAO: what was asked for before (a recording's raw messages)
NAME8 = struct.Struct("<8s")
RUNWAY = struct.Struct("<ii")


def definition_lines() -> list[str]:
    """The strings passed to SimConnect_AddToFacilityDefinition, in order."""
    legs = ["OPEN APPROACH_LEG", *LEG_FIELDS, "CLOSE APPROACH_LEG"]
    return ["OPEN AIRPORT", "ICAO",
            "OPEN DEPARTURE", "NAME", *legs,
            "OPEN RUNWAY_TRANSITION", "RUNWAY_NUMBER", "RUNWAY_DESIGNATOR", *legs, "CLOSE RUNWAY_TRANSITION",
            "OPEN ENROUTE_TRANSITION", "NAME", *legs, "CLOSE ENROUTE_TRANSITION",
            "CLOSE DEPARTURE", "CLOSE AIRPORT"]


@dataclass
class _Node:
    kind: str  # airport, departure, runway, enroute, leg
    parent: int
    name: str = ""
    leg: DepartureLeg | None = None


def _leg(payload: bytes) -> DepartureLeg | None:
    if len(payload) == LEG_NAME_ONLY.size:
        kind, fix = LEG_NAME_ONLY.unpack(payload)
        return DepartureLeg(kind=LEG_TYPES[kind] if 0 <= kind < len(LEG_TYPES) else "", fix=_text(fix))
    if len(payload) != LEG.size:
        return None
    kind, fix, lat, lon, desc, alt1, alt2, course = LEG.unpack(payload)
    descriptor = DESCRIPTORS.get(desc, "")
    high, low = (max(alt1, alt2), min(alt1, alt2)) if descriptor == "between" else (alt1, 0.0)
    ok = abs(lat) <= 90 and abs(lon) <= 180 and (lat, lon) != (0.0, 0.0)
    return DepartureLeg(kind=LEG_TYPES[kind] if 0 <= kind < len(LEG_TYPES) else "", fix=_text(fix),
                        lat=round(lat, 6) if ok else None, lon=round(lon, 6) if ok else None, altitude=descriptor,
                        alt1_ft=_feet(high) if descriptor else 0, alt2_ft=_feet(low) if descriptor == "between" else 0,
                        course_deg=round(course % 360.0, 1) if 0.0 <= course <= 360.0 else 0.0)


@dataclass
class DepartureAssembler:
    icao: str
    started_t: float = 0.0
    nodes: dict[int, _Node] = field(default_factory=dict)

    def add(self, msg: FacilityData) -> None:
        for payload in (msg.payload, msg.payload_bool8):
            node = self._read(msg, payload)
            if node is not None:
                self.nodes[msg.unique_id] = node
                return

    def _read(self, msg: FacilityData, payload: bytes) -> _Node | None:
        size = len(payload)
        if size in (LEG.size, LEG_NAME_ONLY.size):
            leg = _leg(payload)
            return _Node("leg", msg.parent_id, name=leg.fix, leg=leg) if leg is not None else None
        if size != NAME8.size:
            return None
        parent = self.nodes.get(msg.parent_id)
        if msg.type == T_RUNWAY_TRANSITION or (msg.type not in (T_ENROUTE_TRANSITION, T_DEPARTURE, T_AIRPORT)
                                               and parent is not None and parent.kind == "departure"
                                               and not _printable(payload)):
            number, designator = RUNWAY.unpack(payload)
            return _Node("runway", msg.parent_id, name=f"{number:02d}{RUNWAY_DESIGNATORS.get(designator, '')}")
        name = _text(payload)
        if msg.type == T_AIRPORT or (msg.type not in (T_DEPARTURE, T_ENROUTE_TRANSITION) and parent is None and not self.nodes):
            return _Node("airport", msg.parent_id, name=name)
        if msg.type == T_DEPARTURE or (parent is not None and parent.kind == "airport"):
            return _Node("departure", msg.parent_id, name=name)
        return _Node("enroute", msg.parent_id, name=name)

    def build(self, t: float) -> DeparturesData:
        out: list[DepartureProcedure] = []
        for uid, node in self.nodes.items():
            if node.kind != "departure":
                continue
            runways, fixes, enroute = [], [], []
            from_runways: list[DepartureLeg] = []
            common: list[DepartureLeg] = []
            onward: list[DepartureLeg] = []
            for child_id, child in self.nodes.items():
                if child.parent != uid:
                    continue
                if child.kind == "runway":
                    runways.append(child.name)
                    own = [leg for leg in self.nodes.values() if leg.kind == "leg" and leg.parent == child_id]
                    fixes += [leg.name for leg in own]
                    from_runways += [_on(leg.leg, f"RW{child.name}") for leg in own if leg.leg is not None]
                elif child.kind == "enroute":
                    enroute.append(child.name)
                    own = [leg for leg in self.nodes.values() if leg.kind == "leg" and leg.parent == child_id]
                    fixes += [leg.name for leg in own]
                    onward += [_on(leg.leg, child.name) for leg in own if leg.leg is not None]
                elif child.kind == "leg":
                    fixes.append(child.name)
                    if child.leg is not None:
                        common.append(child.leg)
            out.append(DepartureProcedure(name=node.name, runways=tuple(runways), enroute=tuple(enroute),
                                          fixes=tuple(dict.fromkeys(f for f in fixes if f)),
                                          legs=(*from_runways, *common, *onward)))
        return DeparturesData(t=t, airport=self.icao, departures=tuple(out))


def _on(leg: DepartureLeg, transition: str) -> DepartureLeg:
    return DepartureLeg(kind=leg.kind, fix=leg.fix, lat=leg.lat, lon=leg.lon, altitude=leg.altitude, alt1_ft=leg.alt1_ft,
                        alt2_ft=leg.alt2_ft, course_deg=leg.course_deg, transition=transition)
