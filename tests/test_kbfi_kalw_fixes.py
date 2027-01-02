"""A TBM into Walla Walla (the Blue Mountains east of the field): vectors to the degree ("heading 079"), and brought down
to 4,000 then climbed back to 6,000 on the downwind, the terrain round the field forgotten in the cruise."""

import gzip
import json
import math
from pathlib import Path

import msgspec
import pytest

from localtc.atc_core import vectors
from localtc.atc_core.airport import AirportGeometry
from localtc.atc_core.engine import AtcEngine, EngineConfig, round_heading
from localtc.atc_core.terrain import MAX_GRIDS, TerrainModel
from localtc.sim_api import Airport, AirportData, AtcTransmission, OwnshipState, TerrainGrid, Transcript

with gzip.open(Path(__file__).parent / "fixtures" / "kalw_terrain.json.gz", "rt", encoding="utf-8") as _f:
    _DATA = json.load(_f)
KALW = msgspec.convert(_DATA["airport"], Airport)
TERRAIN = msgspec.convert({k: v for k, v in _DATA["terrain"].items() if k != "type"}, TerrainGrid)
GEO = AirportGeometry(KALW)
END = GEO.end("20")
MAGVAR = 13.6


def on_the_way(i: int) -> TerrainGrid:
    """A grid from along the route, a minute's flying further on each."""
    return TerrainGrid(t=100.0 + 60 * i, lat0=46.8, lon0=-123.2 + 0.1 * i, dlat=0.0333, dlon=0.048, rows=40, cols=40,
                       ft=(1500,) * 1600)


class Flight:
    """An aircraft that does what approach says, a second at a time (210 knots, 1,200 ft a minute either way)."""

    def __init__(self, lat: float, lon: float, heading: float, altitude: float) -> None:
        self.engine = AtcEngine(EngineConfig(destination="KALW", cruise_ft=17000, callsign="N900SB", seed=3))
        self.engine.handle(AirportData(t=0.0, airport=KALW))
        self.engine.handle(TERRAIN)
        for i in range(30):  # half an hour on the way
            self.engine.handle(on_the_way(i))
        self.own = OwnshipState(
            t=2000.0, lat=lat, lon=lon, alt_msl_ft=altitude, alt_indicated_ft=altitude, alt_agl_ft=altitude - 1000,
            altimeter_inhg=29.75, hdg_mag=heading, hdg_true=(heading + MAGVAR) % 360, ias_kt=210, gs_kt=210, vs_fpm=-1200,
            on_ground=False, squawk="4553", xpdr_mode="alt", com1_mhz=self.engine.facility("approach").mhz, com2_mhz=121.5,
            engine_running=True, altimeter_setting_inhg=29.75, wind_dir_true=210, wind_kt=8)
        self.engine.handle(self.own)
        self.engine.state.phase = "ARRIVAL"
        self.engine.state.flags.add("descend")
        self.said: list[AtcTransmission] = []
        self.under: list[tuple[float, int]] = []  # below the minimum vectoring altitude: (altitude, minimum)
        self.say(f"Spokane Approach, N900SB, {int(altitude):,} descending")

    def say(self, text: str) -> None:
        self.hear(self.engine.handle(Transcript(t=self.own.t, text=text, source="typed")))

    def hear(self, outputs) -> None:
        for o in outputs:
            if isinstance(o, AtcTransmission):
                self.said.append(o)
                issued = self.engine.state.last_issued
                if self.engine.state.pending is not None and issued is not None:
                    self.say(self.engine.library.pilot_readback(issued.instruction_id, issued.slots))

    def fly(self, seconds: int) -> "Flight":
        for _ in range(seconds):
            own, a = self.own, self.engine.state.assignments
            if "approach" in self.engine.state.clearances and abs(vectors.frame(GEO, END, own.lat, own.lon)[1]) < 0.5:
                break  # on the localizer
            hdg, alt = own.hdg_mag, own.alt_indicated_ft
            if a.heading is not None:
                turn = ((a.heading - hdg + 540) % 360) - 180
                hdg = (hdg + max(-3.0, min(3.0, turn))) % 360
            if a.altitude_ft is not None:
                alt += max(-20.0, min(20.0, a.altitude_ft - alt))
            true = math.radians(hdg + MAGVAR)
            self.own = msgspec.structs.replace(
                own, t=own.t + 1, lat=own.lat + 210 / 216000 * math.cos(true),
                lon=own.lon + 210 / 216000 * math.sin(true) / math.cos(math.radians(own.lat)), hdg_mag=hdg,
                hdg_true=(hdg + MAGVAR) % 360, alt_indicated_ft=alt, alt_msl_ft=alt, vs_fpm=(alt - own.alt_indicated_ft) * 60)
            self.hear(self.engine.handle(self.own))
            minimum = self.engine.terrain.mva_ft(self.own.lat, self.own.lon)
            if minimum is not None and alt < minimum:
                self.under.append((alt, minimum))
        return self

    def altitudes(self) -> list[int]:
        """Each altitude approach gave, in order."""
        given = [int(w.strip(",.").replace(",", "")) for o in self.said
                 for w in o.text.partition("maintain ")[2].split()[:1] if w.strip(",.").replace(",", "").isdigit()]
        return [a for i, a in enumerate(given) if i == 0 or a != given[i - 1]]


@pytest.mark.parametrize(("lat", "lon", "heading"), [
    (46.436, -119.314, 130),  # from the north-west, as flown: the downwind and base north-east of the field
    (46.10, -119.30, 80),  # from the west
    (46.75, -118.30, 170),  # from the north
])
def test_down_in_steps_and_never_back_up(lat, lon, heading):
    flight = Flight(lat, lon, heading, 16500).fly(2400)
    said = [o.text for o in flight.said]
    assert "approach" in flight.engine.state.clearances, said
    assert not any("climb" in text for text in said), said
    altitudes = flight.altitudes()
    assert altitudes == sorted(altitudes, reverse=True) and altitudes[-2] >= 6000, said  # (the last: with the clearance)
    assert not flight.under, flight.under[0]


def test_a_descent_stops_at_what_the_vectors_after_it_need():
    """Heading east north of the field, 3,300 ft is enough for the next ten miles; the base after the downwind, towards
    the mountains, isn't flown at that."""
    flight = Flight(46.436, -119.314, 130, 16500).fly(60)
    engine = flight.engine
    own = msgspec.structs.replace(flight.own, lat=46.3303, lon=-118.5388, hdg_true=93.0, hdg_mag=93.0 - MAGVAR,
                                  alt_indicated_ft=7000.0, alt_msl_ft=7000.0)
    plan = engine._arrival_plan(own)
    assert engine._vector(own, plan["final"]).leg == "join"
    assert engine._terrain_floor(own, own.hdg_true) <= 3500
    assert engine._pattern_floor(own, plan) >= 5500


def test_every_vector_is_to_five_degrees():
    flight = Flight(46.436, -119.314, 130, 16500).fly(2400)
    headings = [int(o.text.partition("heading ")[2][:3]) for o in flight.said if "heading " in o.text]
    assert len(headings) >= 3 and all(h % 5 == 0 for h in headings), headings


def test_headings_as_atc_gives_them():
    assert [round_heading(h) for h in (79.2, 22.0, 112.4, 172.6, 357.6, 2.4, 0.0, -3.0, 362.6)] == \
        [80, 20, 110, 175, 360, 360, 360, 355, 5]


def test_the_terrain_round_the_airports_is_kept_for_the_whole_flight():
    at = (KALW.lat, KALW.lon)
    model = TerrainModel()
    model.add(TERRAIN, keep=[at])
    minimum = model.msa_ft(*at)
    assert minimum is not None and minimum > 8000  # the Blue Mountains
    for i in range(3 * MAX_GRIDS):
        model.add(on_the_way(i), keep=[at])
    assert model.msa_ft(*at) == minimum and len(model.grids) == MAX_GRIDS
    assert model.grids[0].lon0 == on_the_way(3 * MAX_GRIDS - 1).lon0  # and the newest along the way


def test_where_the_turns_still_to_come_are():
    def at(out: float, side: float) -> tuple[float, float]:
        return vectors._at(GEO, END, out, side)

    assert vectors.frame(GEO, END, *at(12.0, -4.0)) == pytest.approx((12.0, -4.0), abs=0.02)
    inbound = END.heading_true % 360
    join = vectors.vector(GEO, END, *at(0.0, 20.0))
    assert join.leg == "join"
    headings = [h for _, _, h in vectors.turns_ahead(GEO, END, *at(0.0, 20.0), join)]
    assert headings == pytest.approx([(inbound + d) % 360 for d in (180, -90, -90, -30, -30)])
    base = vectors.vector(GEO, END, *at(15.0, -6.0), after="base", side=-1.0)
    (lat, lon, heading), = vectors.turns_ahead(GEO, END, *at(15.0, -6.0), base)
    assert vectors.frame(GEO, END, lat, lon) == pytest.approx((15.0, -3.5), abs=0.02)
    assert heading == pytest.approx((inbound + 30) % 360)
    cut = vectors.vector(GEO, END, *at(15.0, 3.0), after="intercept")
    assert vectors.turns_ahead(GEO, END, *at(15.0, 3.0), cut) == []
