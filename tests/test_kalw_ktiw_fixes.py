"""A TBM on its way to McChord, diverting to Tacoma Narrows: sent away from the field, back and away again at 9,500 ft
(172, 262, 172, 262, 022), then cleared for the approach out of nowhere; and brought down out of the flight levels with no
altimeter setting."""

import gzip
import json
import math
import re
from pathlib import Path

import msgspec
import pytest

from localtc.atc_core import vectors
from localtc.atc_core.airport import AirportGeometry
from localtc.atc_core.engine import AtcEngine, EngineConfig
from localtc.sim_api import Airport, AirportData, AtcTransmission, OwnshipState, TerrainGrid, Transcript

with gzip.open(Path(__file__).parent / "fixtures" / "ktiw_diversion.json.gz", "rt", encoding="utf-8") as _f:
    _DATA = json.load(_f)
KTCM, KTIW = (msgspec.convert(a, Airport) for a in _DATA["airports"])
# The ground round the field, and over the Cascades to the east
TERRAIN = [msgspec.convert({k: v for k, v in _DATA[g].items() if k != "type"}, TerrainGrid) for g in ("terrain", "east")]
GEO = AirportGeometry(KTIW)
MAGVAR = 15.0


class Flight:
    """An aircraft that does what ATC says, a second at a time: 250 knots, 200 below 10,000 within 15 miles, 1,800 ft a
    minute. Diverted to Tacoma Narrows from wherever it starts, and with approach."""

    def __init__(self, bearing: float, miles: float, altitude: float = 20000) -> None:
        self.engine = AtcEngine(EngineConfig(destination="KTCM", cruise_ft=20000, callsign="N149B", seed=3))
        for airport in (KTCM, KTIW):
            self.engine.handle(AirportData(t=0.0, airport=airport))
        for grid in TERRAIN:
            self.engine.handle(grid)
        lat = KTIW.lat + miles / 60 * math.cos(math.radians(bearing))
        lon = KTIW.lon + miles / 60 * math.sin(math.radians(bearing)) / math.cos(math.radians(KTIW.lat))
        hdg = (bearing + 180 - MAGVAR) % 360
        self.own = OwnshipState(
            t=1.0, lat=lat, lon=lon, alt_msl_ft=altitude, alt_indicated_ft=altitude, alt_agl_ft=altitude - 1000,
            altimeter_inhg=29.92, hdg_mag=hdg, hdg_true=(hdg + MAGVAR) % 360, ias_kt=220, gs_kt=250, vs_fpm=0,
            on_ground=False, squawk="3206", xpdr_mode="alt", com1_mhz=125.1, com2_mhz=121.5, engine_running=True,
            altimeter_setting_inhg=29.73, wind_dir_true=5, wind_kt=6)
        self.engine._new_destination("KTIW")
        self.engine.diversion.target, self.engine.diversion.original = "KTIW", "KTCM"
        self.own = msgspec.structs.replace(self.own, com1_mhz=self.engine.facility("approach").mhz)
        self.engine.handle(self.own)
        self.engine.state.phase = "ARRIVAL"
        self.engine.state.flags.add("descend")
        self.engine._assign(altitude_ft=int(altitude), heading=round(hdg))
        self.said: list[AtcTransmission] = []
        self.say(f"Seattle Approach, N149B, {int(altitude):,}")
        self.end = None

    def say(self, text: str) -> None:
        self.hear(self.engine.handle(Transcript(t=self.own.t, text=text, source="typed")))

    def hear(self, outputs) -> None:
        for o in outputs:
            if isinstance(o, AtcTransmission):
                self.said.append(o)
                issued = self.engine.state.last_issued
                if self.engine.state.pending is not None and issued is not None:
                    self.say(self.engine.library.pilot_readback(issued.instruction_id, issued.slots))

    def fly(self, seconds: int = 2700) -> "Flight":
        for _ in range(seconds):
            own, a = self.own, self.engine.state.assignments
            self.end = GEO.end(a.arrival_runway) if a.arrival_runway else None
            if "approach" in self.engine.state.clearances:
                break
            hdg, alt = own.hdg_mag, own.alt_indicated_ft
            if a.heading is not None:
                turn = ((a.heading - hdg + 540) % 360) - 180
                hdg = (hdg + max(-3.0, min(3.0, turn))) % 360
            if a.altitude_ft is not None:
                alt += max(-30.0, min(30.0, a.altitude_ft - alt))
            miles = GEO.distance_nm(own.lat, own.lon)
            gs = 200 if alt < 10000 and miles < 15 else 250
            true = math.radians(hdg + MAGVAR)
            self.own = msgspec.structs.replace(
                own, t=own.t + 1, lat=own.lat + gs / 216000 * math.cos(true),
                lon=own.lon + gs / 216000 * math.sin(true) / math.cos(math.radians(own.lat)), hdg_mag=hdg,
                hdg_true=(hdg + MAGVAR) % 360, alt_indicated_ft=alt, alt_msl_ft=alt, gs_kt=gs,
                vs_fpm=(alt - own.alt_indicated_ft) * 60)
            self.hear(self.engine.handle(self.own))
        return self

    def texts(self) -> list[str]:
        return [o.text for o in self.said]

    def headings(self) -> list[int]:
        return [int(m.group(1)) for o in self.said if (m := re.search(r"heading (\d{3})", o.text))]


@pytest.mark.parametrize("bearing", [110, 60, 180, 250, 340])
def test_a_diversion_is_vectored_once_round_and_onto_the_final(bearing):
    flight = Flight(bearing, 50).fly()
    said = flight.texts()
    assert "approach" in flight.engine.state.clearances, said
    last = flight.said[-1].instruction_id if flight.said[-1].instruction_id.startswith("approach.") else flight.said[-2].instruction_id
    assert last.startswith("approach.intercept"), said  # with the turn onto the final, never on the way across it
    assert not any("climb" in text for text in said), said
    headings = flight.headings()
    assert len(headings) <= 6 and all(h % 5 == 0 for h in headings), said
    out, side = vectors.frame(GEO, flight.end, flight.own.lat, flight.own.lon)
    assert 4 < out < 25 and abs(side) < 5, (out, side)
    assert flight.own.alt_indicated_ft - KTIW.elev_ft < out * 318 + 2500, (flight.own.alt_indicated_ft, out)  # and down for it
    legs = [o.instruction_id for o in flight.said]
    assert "common.divert_vector" not in legs[next(i for i, h in enumerate(legs) if h.startswith("approach.") and "descend" not in h):], legs


def test_the_altimeter_comes_with_the_descent_out_of_the_flight_levels():
    flight = Flight(110, 60).fly(900)
    down = [o.text for o in flight.said if "descend" in o.text]
    assert "altimeter 29.73" in down[0], down
    assert not any("altimeter" in text for text in down[1:]), down  # once


@pytest.mark.parametrize("altitude, to, given", [
    (24000, 17000, True), (24000, 18000, False), (24000, 20000, False), (17900, 9000, True), (15000, 9000, False)])
def test_only_out_of_the_flight_levels(altitude, to, given):
    flight = Flight(110, 100, altitude)
    engine, tuned = flight.engine, flight.engine.state.comms.tuned
    engine._altimeters_told.clear()
    engine._scheduled.clear()
    note = engine._with_altimeter("common.descend", {"altitude": to}, tuned, None)
    assert (note is not None and "altimeter 29.73" in note.display) == given, note
    engine._schedule(flight.own.t, "common.descend", {"altitude": to}, tuned, delay=False)
    assert engine._with_altimeter("common.descend", {"altitude": to}, tuned, None) is None  # about to be said already


def test_the_altimeter_counts_as_given_once_its_said():
    flight = Flight(110, 40, 24000)
    engine, tuned = flight.engine, flight.engine.state.comms.tuned
    engine._altimeters_told.clear()
    engine._scheduled.clear()
    engine._schedule(flight.own.t, "common.descend", {"altitude": 9000}, tuned, delay=False)
    engine._scheduled.clear()  # withdrawn before it was said
    engine._schedule(flight.own.t, "common.descend", {"altitude": 9000}, tuned, delay=False)
    assert "altimeter 29.73" in engine._issue(engine._scheduled.pop(), flight.own.t).text
    assert engine._with_altimeter("common.descend", {"altitude": 8000}, tuned, None) is None
    engine.state.pending = None
    said = Transcript(t=flight.own.t + 5, text="Say again, N149B", radio=1, confidence=None, source="typed")
    engine.handle(said)
    assert any(s.instruction_id == "common.descend" and s.note is not None and "altimeter 29.73" in s.note.display
               for s in engine._scheduled)  # all of it again
