"""Regressions from a Las Vegas to Orlando flight (MSFS 2024, 2026-12-04): a Korean 777 taxiing in stood nose to
nose with the user just pushed back, each waiting for the other; an A321 made on the stand beside the one the user had
just left; "information in Delta" not heard; "off to departure" not taken for the handoff; an earlier LocalTC's gate
cache thrown away and the airport left with no real gates while Overpass answered 502."""

import json
import math

from localtc.atc_core.airport import AirportGeometry
from localtc.atc_core.airport.taxi_route import TaxiGraph
from localtc.atc_core.readback import GrammarInterpreter, InterpretContext
from localtc.atc_core.values import Callsign
from localtc.sim_api.airport import Airport, ParkingSpot, TaxiPath, TaxiPoint

DEG = 1 / 111_320  # a metre, in degrees, near the equator


def square() -> Airport:
    """Taxiways round a 400 m square, A along the bottom and B round the top: a stand at each bottom corner."""
    corners = [(0, 0), (0, 400), (400, 400), (400, 0)]  # (north, east) metres
    points = tuple(TaxiPoint(index=i, kind="normal", lat=n * DEG, lon=e * DEG) for i, (n, e) in enumerate(corners))
    paths = (TaxiPath(kind="taxi", start=0, end=1, name="A"), TaxiPath(kind="taxi", start=0, end=3, name="B"),
             TaxiPath(kind="taxi", start=3, end=2, name="B"), TaxiPath(kind="taxi", start=2, end=1, name="B"),
             TaxiPath(kind="parking", start=0, end=0), TaxiPath(kind="parking", start=1, end=1))
    stands = (ParkingSpot(index=0, name="GATE 1", kind="gate_medium", lat=-30 * DEG, lon=0.0),
              ParkingSpot(index=1, name="GATE 2", kind="gate_medium", lat=-30 * DEG, lon=400 * DEG))
    return Airport(icao="XTST", lat=0.0, lon=0.0, elev_ft=0.0, taxi_points=points, taxi_paths=paths, parking=stands)


def test_a_route_goes_round_an_aircraft_standing_in_the_way():
    geo = AirportGeometry(square())
    graph = TaxiGraph(geo)
    straight = graph.route(("parking", 0), {("parking", 1)})
    assert straight.taxiways == ("A",)
    in_the_way = geo.xy(0.0, 200 * DEG)  # halfway along A
    with graph.avoiding(in_the_way, 45.0):
        round_ = graph.route(("parking", 0), {("parking", 1)})
    assert round_.taxiways == ("B",) and all(math.dist(graph.positions[n], in_the_way) > 45 for n in round_.nodes)
    assert graph.route(("parking", 0), {("parking", 1)}).taxiways == ("A",)  # only while avoiding


def test_information_with_a_word_between_is_still_the_atis():
    context = InterpretContext(station="Las Vegas Ground", station_role="ground", phase="TAXI_OUT",
                               callsign=Callsign.named("FFT1728"))
    reading = GrammarInterpreter().interpret("Frontier 1728 Request Taxi. We have information in Delta.", None, context)
    assert reading.intent == "ready_to_taxi" and reading.values.get("atis") == "D"


def test_an_earlier_versions_gate_cache_is_used_until_the_new_one_comes(tmp_path):
    from localtc.gate_data import GateStore

    (tmp_path / "KLAS.json").write_text(json.dumps({"icao": "KLAS", "version": 2, "gates": [["A10", 36.08, -115.15, 0]]}),
                                        encoding="utf-8")

    def busy(icao):
        raise OSError("HTTP Error 502: Bad Gateway")

    store = GateStore(tmp_path, fetcher=busy, background=False)
    got = store.get("KLAS")
    assert got is not None and [g.ref for g in got.gates] == ["A10"]
    assert [g.ref for g in store.get("KLAS").gates] == ["A10"]  # (and again while the fetch waits to be tried again)


def test_cross_runway_without_its_number_is_the_crossing_read_back():
    from test_engine import parked_engine

    from localtc.atc_core.readback import PendingReadback

    engine, _ = parked_engine()
    pending = PendingReadback("ground.cross_runway", "ground", {"runway": "17R"}, ("runway",))
    taken = engine._crossing_acknowledged("Cross runway, Frontier 1728.", pending)
    assert taken is not None and taken.status == "correct"
    assert engine._crossing_acknowledged("Cross runway 17L, Frontier 1728.", pending) is None  # the wrong one: checked
    assert engine._crossing_acknowledged("Request to cross runway, Frontier 1728.", pending) is None


def test_an_airlines_everyday_livery_mostly_and_its_specials_now_and_then():
    from collections import Counter

    from localtc.traffic.models import ModelPicker

    names = ["FSLTL_B738_Southwest", "FSLTL_FAIB_B738_Southwest_Lone_Star_One",
             "FSLTL_FAIB_B738_Southwest_TENNESSEE_ONE", "FSLTL_FAIB_B738_Southwest_Triple_Crown_One"]
    picker = ModelPicker([(n, "") for n in names])
    drawn = Counter(picker.pick("B738", "SWA", seed=f"SWA{i}")[0] for i in range(300))
    assert drawn["FSLTL_B738_Southwest"] > 220 and len(drawn) == 4  # each special now and then, not all of them TENNESSEE_ONE
    assert picker.pick("B738", "SWA", seed="SWA661") == picker.pick("B738", "SWA", seed="SWA661")  # the same each time


def test_a_flight_level_is_the_altimeters_reading_up_high_whatever_setting_the_sim_says():
    import msgspec

    from localtc.atc_core.engine import AtcEngine, pressure_altitude
    from test_unscripted import cruising_engine

    _, own = cruising_engine()
    # An Airbus on STD at FL390 on a warm day: the sim kept its QNH, 30.09, and its true altitude is 40,809 ft
    up = msgspec.structs.replace(own, alt_indicated_ft=39000.0, alt_msl_ft=40809.0, altimeter_setting_inhg=30.09)
    assert pressure_altitude(up) == 39000.0
    # A 737 at FL390 too (placed at 40,809 ft true): said at FL390, never FL410
    assert round(AtcEngine._as_flown(40809.0, up)) == 39000
