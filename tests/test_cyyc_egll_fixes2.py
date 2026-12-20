"""Calgary to Heathrow again, in a 787: the push held for a 737 that wasn't coming near, jetway gates full of aircraft that
take no jetway, a 737 nose to nose with the pilot at a junction, GSX's parking page read out at the de-icing pad, "contact
tower" to every request for a taxi after it, a takeoff clearance for a runway Calgary doesn't have, "ed-MON-ton", and the
ILS cleared from 14,000 ft on an arrival that ends at a hold."""

import math
import sys
from pathlib import Path

import msgspec
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_cyul_omdb_fixes import pad_crew, services, state_with  # noqa: E402
from test_ground import said  # noqa: E402
from test_traffic_ground import MODELS, NOW, own_at  # noqa: E402

from localtc.airports import load_airport  # noqa: E402
from localtc.atc_core.airport.geometry import AirportGeometry  # noqa: E402
from localtc.atc_core.airport.taxi_route import TaxiGraph  # noqa: E402
from localtc.atc_core.engine import AtcEngine, EngineConfig  # noqa: E402
from localtc.atc_core.ground_priority import Mover  # noqa: E402
from localtc.atc_core.session import Clearance  # noqa: E402
from localtc.ground.api import Menu  # noqa: E402
from localtc.ground.crew import Pick  # noqa: E402
from localtc.sim_api import AirportData, OwnshipState, Transcript, TrafficSnapshot, TrafficTarget  # noqa: E402
from localtc.sim_api.geo import haversine_nm  # noqa: E402
from localtc.traffic.ground import Follower, free_stand  # noqa: E402
from localtc.traffic.manager import (  # noqa: E402
    AtcLink, Local, Plane, TrafficManager, TrafficSettings, _takes_jetway,
)
from localtc.traffic.models import ModelPicker  # noqa: E402

CYYC = load_airport(Path(__file__).parent / "fixtures" / "airports_real" / "CYYC.json")
GATE_78 = (51.12802, -114.00297)
PAD = (51.12532, -114.01345)


@pytest.fixture(scope="module")
def geo():
    return AirportGeometry(CYYC)


def _own(t: float, at, hdg: float = 267.0, mhz: float = 121.3, gs: float = 0.0, **more) -> OwnshipState:
    return OwnshipState(t=t, lat=at[0], lon=at[1], alt_msl_ft=3564.0, alt_indicated_ft=3564.0, alt_agl_ft=0.0,
                        altimeter_inhg=29.92, hdg_mag=hdg, hdg_true=hdg, ias_kt=gs, gs_kt=gs, vs_fpm=0.0, on_ground=True,
                        squawk="5454", xpdr_mode="alt", com1_mhz=mhz, com2_mhz=124.85, **more)


def _engine(phase: str = "TAXI_OUT") -> AtcEngine:
    engine = AtcEngine(EngineConfig(callsign="WJA2", destination="EGLL", origin="CYYC", seed=3))
    engine.handle(AirportData(t=0.0, airport=CYYC))
    engine.state.flight.origin = "CYYC"
    engine._rebuild_facilities()
    engine.handle(_own(0.1, GATE_78))
    engine.state.phase = phase
    return engine


def _mhz(engine: AtcEngine, controller: str) -> float:
    return engine.facility(controller).mhz


def say(engine: AtcEngine, me: OwnshipState, t: float, text: str) -> list:
    out = engine.handle(Transcript(t=t, text=text))
    for tick in range(1, 20):
        out += engine.handle(msgspec.structs.replace(me, t=t + tick))
    return out


def _ids(out) -> list[str]:
    return [o.instruction_id for o in out if getattr(o, "instruction_id", None)]


# --- the push -------------------------------------------------------------------------------------------------------


def _traffic_at(engine, lat, lon, hdg, path=()):
    engine.handle(TrafficSnapshot(t=1.0, targets=(TrafficTarget(
        object_id=7, atc_id="FLE2517", atc_model="B737", lat=lat, lon=lon, alt_ft=3564.0, hdg_true=hdg, gs_kt=16.0,
        on_ground=True),)))
    if path:
        engine._ground_movers = [Mover(7, "FLE2517", "B737", lat, lon, hdg, 16.0, tuple(path), span_m=36.0)]


def test_the_push_isnt_held_for_one_going_to_the_gates_on_the_other_side():
    """Flair 2517, 330 m back, up the taxiway past the next pier to Gate 89: "not even in my path"."""
    engine = _engine("PARKED")
    me = _own(1.0, GATE_78)
    _traffic_at(engine, 51.12707, -113.99840, 303.0, [(51.12736, -113.99869), (51.12831, -113.99839), (51.12938, -113.99860)])
    assert engine._taxiing_behind(me) is None
    engine._ground_movers = []
    _traffic_at(engine, 51.12707, -113.99840, 0.0)  # (with only its heading to go by: straight on north, well behind)
    assert engine._taxiing_behind(me) is None


def test_the_push_is_held_for_one_coming_right_behind():
    engine = _engine("PARKED")
    me = _own(1.0, GATE_78)
    _traffic_at(engine, 51.12684, -114.00140, 0.0, [(51.12802, -114.00140), (51.12900, -114.00140)])
    assert engine._taxiing_behind(me) is not None


# --- head on at the junction ----------------------------------------------------------------------------------------


def _j_and_jr(geo, pilot_moves_at: int):
    """WestJet 2247 in along J to Gate 74, up JR; the pilot just pushed back onto JR, cleared JR, J to the pad."""
    graph = TaxiGraph(geo, wingspan_m=60.3)
    start, pad = graph.nearest_node(51.12802, -114.00230), graph.nearest_node(*PAD)
    way = [geo.frame.to_latlon(*graph.positions[n]) for n in graph.route(start, {pad}, heading=270.0).nodes]
    m = TrafficManager(TrafficSettings(parked=False, live_delay_s=0.0), AtcLink(), picker=ModelPicker(MODELS))
    m.on_airport(CYYC)
    me = {"at": (51.12802, -114.00230), "hdg": 270.0, "gs": 0.0, "i": 0}
    m.atc.user_taxi = lambda: ("CYYC", [me["at"], *way[me["i"]:]])
    m.atc.user_span = lambda: 60.3
    m.atc.user_departure = lambda: ("CYYC", "35R")
    gate = next(i for i, s in enumerate(CYYC.parking) if s.name.upper() == "GATE 74")
    traffic, at = m._graph("CYYC", 34.3), (51.12614, -114.00444)
    nodes = traffic.route(traffic.nearest_node(*at), {("parking", gate)}, heading=90.0).nodes
    points = [at] + [geo.frame.to_latlon(*traffic.positions[n]) for n in nodes[1:]]
    loc = Local(*at, CYYC.elev_ft, 90.0, 24.0, 0.0, True, started=NOW, runway=("CYYC", "35L"), owned=True)
    loc.follow = Follower(points, gs_kt=24.0, exit_index=-1, spot=gate, index=1, last_hdg=90.0, wheelbase_m=13.0)
    plane = Plane("live:1", 1, "FSLTL_FAIB_B737_Westjet", "", callsign="WJA2247", object_id=1, mode="landing", local=loc,
                  spot=("CYYC", gate))
    plane.runway = ("CYYC", "35L")
    m.planes[plane.key] = plane
    m.by_object[1] = plane

    def step(k: int) -> None:
        if k >= pilot_moves_at and not any(d.kind == "pilot_gives_way" for d in m._decisions.values()):
            left = 6.0
            while left > 0 and me["i"] < len(way):
                far = haversine_nm(*me["at"], *way[me["i"]]) * 1852
                if far <= left:
                    me["at"], left = way[me["i"]], left - far
                    me["i"] += 1
                else:
                    to, f = way[me["i"]], left / far
                    me["at"] = (me["at"][0] + (to[0] - me["at"][0]) * f, me["at"][1] + (to[1] - me["at"][1]) * f)
                    left = 0.0
            me["gs"] = 12.0
        else:
            me["gs"] = 0.0
        m.on_own(msgspec.structs.replace(own_at(*me["at"]), hdg_true=me["hdg"], gs_kt=me["gs"], alt_msl_ft=CYYC.elev_ft))
        m.tick(NOW + k)

    return m, plane, me, way, step


@pytest.mark.parametrize("pilot_moves_at", [10, 60, 400])
def test_head_on_at_a_junction_it_goes_by_first_and_never_stops_nose_to_nose(geo, pilot_moves_at):
    """ "For this I give way to it, unless it was going on the same taxi path, then it just passes, then goes around": it
    stood on J two minutes "taking another way round", drove up nose to nose, and the pilot went through it."""
    m, plane, me, way, step = _j_and_jr(geo, pilot_moves_at)
    closest, stood, worst = 1e9, 0, 0
    for k in range(260):
        step(k)
        if plane.key not in m.planes or plane.local is None:
            break
        closest = min(closest, haversine_nm(plane.local.lat, plane.local.lon, *me["at"]) * 1852)
        stood = stood + 1 if m._speed(plane.local) < 1 else 0
        worst = max(worst, stood)
    assert closest > 60 and worst < 20, (closest, worst)
    assert plane.mode == "parked"  # it got to its gate


def test_the_pilot_is_held_for_it_and_it_keeps_rolling(geo):
    m, plane, me, way, step = _j_and_jr(geo, 400)
    kinds = []
    for k in range(6):
        step(k)
        kinds += [d.kind for d in m._decisions.values()]
        assert m._speed(plane.local) > 15
    assert "pilot_gives_way" in kinds


# --- the jetways ----------------------------------------------------------------------------------------------------


def _plane(title: str) -> Plane:
    return Plane("parked:x", 1, title, "")


def test_no_jetway_is_asked_for_one_that_takes_none():
    for title in ("FSLTL_DH8D_WJA-Westjet", "FSLTL_TFS_DH8D_WEN-WestJet Encore", "FSLTL_CRJ7_ACA", "FSLTL_AT76_XXX",
                  "FSLTL_FAIB_B763_Air_Canada_Cargo"):
        assert not _takes_jetway(_plane(title)), title
    for title in ("FSLTL_FAIB_B737_Westjet", "FSLTL_E170_Air-Canada", "FSLTL_FSPXAI_B789_WJA-Westjet", "FSLTL_FAIB_A321_ACA"):
        assert _takes_jetway(_plane(title)), title


def test_a_dash_8_goes_to_the_smallest_gates_it_fits_never_a_777s(geo):
    for seed in "abcdefgh":
        i = free_stand(geo, [], 28.4, [GATE_78], seed=seed, snug=True)
        assert CYYC.parking[i].kind == "gate_small", CYYC.parking[i]


# --- the de-icing ---------------------------------------------------------------------------------------------------


PAGE = Menu("Select Position at CYYC/Calgary Intl?",
            ("Select from Map", "Search parking", "❄ Request De-icing service here", "E Parking (1 suitable parkings)",
             "Gate (65 suitable parkings)", "Gate A (4 suitable parkings)"))


def test_gsxs_parking_page_up_again_is_its_de_icing_again_never_read_out():
    """ "Select Position at CYYC? 1: Select from Map, 2: Search parking ... 9: Gate N" over the interphone ("bruh not
    again"), and the pilot picked the de-icing in GSX."""
    c, _ = pad_crew([True])
    c._ours["DeIce"] = 0.0
    out = c.update(state_with(c, parking="", services=services(DeIce="available"), menu=PAGE), 2.0)
    assert not [s for s in said(out) if "Select" in s] and not [o for o in out if isinstance(o, Pick)]  # (its row only just taken)
    out = [o for t in range(3, 30) for o in c.tick(float(t))]
    assert 1 <= len([o for o in out if isinstance(o, Pick) and "De-icing service here" in o.label]) <= 4
    assert not [s for s in said(out) if "Select" in s]


def _at_the_pad(stage: str):
    engine = _engine()
    assert engine.set_deice_pad("CYYC", *PAD)[0]
    engine._deice_stage = stage
    me = _own(1.0, PAD, mhz=_mhz(engine, "ground"))
    engine.state.clearances["ifr"] = Clearance("ifr", "clearance.ifr", "clearance", 0.5, "correct")  # (121.3: ground's now)
    engine.handle(me)
    return engine, me


@pytest.mark.parametrize("stage", ["there", "done"])
def test_done_de_icing_request_departure_is_the_taxi_to_the_runway(stage):
    engine, me = _at_the_pad(stage)
    out = say(engine, me, 10.0, "WJA 2 done deicing request departure")
    assert any(i.startswith("ground.taxi_out") for i in _ids(out)), _ids(out)
    assert "common.contact" not in _ids(out)


def test_a_taxi_asked_of_ground_after_contact_tower_is_given():
    """ "Disregard, request taxi for departure done deicing", "no, we'd like to request a taxi": "contact tower" both times."""
    engine, me = _at_the_pad("done")
    ground, tower = engine.facility("ground"), engine.facility("tower")
    engine._handoff(5.0, "common.contact", ground, tower)
    for t in range(6, 10):
        engine.handle(msgspec.structs.replace(me, t=float(t)))
    say(engine, me, 12.0, f"Calgary Tower {tower.mhz}, Westjet 2")
    assert engine._handed_off_from(ground) is not None
    out = say(engine, me, 30.0, "No, we'd like to request a taxi")
    assert any(i.startswith("ground.taxi_out") for i in _ids(out)), _ids(out)


# --- the runway -----------------------------------------------------------------------------------------------------


def _holding_35r(geo):
    engine = _engine("RUNWAY_HOLD")
    engine._taxi_path = None
    engine.state.assignments.departure_runway = None
    end = geo.end("35R")
    hold = min((h for h in geo.hold_shorts if h.runway.name == end.runway.name),
               key=lambda h: (h.xy[0] - end.threshold[0]) ** 2 + (h.xy[1] - end.threshold[1]) ** 2)
    me = _own(1.0, geo.frame.to_latlon(*hold.xy), hdg=90.0, mhz=_mhz(engine, "tower"))
    for t in range(1, 4):
        engine.handle(msgspec.structs.replace(me, t=float(t)))
    engine.state.phase = "RUNWAY_HOLD"
    return engine, me, end


def test_a_runway_the_airport_doesnt_have_is_never_cleared(geo):
    """ "Holding short runway 32R, ready for departure" at Calgary: "runway 32R, cleared for takeoff"."""
    engine, me, end = _holding_35r(geo)
    out = say(engine, me, 10.0, "Westjet 2 holding short runway 32R ready for departure")
    words = " ".join(o.text for o in out if getattr(o, "instruction_id", None))
    assert "32R" not in words and end.runway.runway.idents and any(i in words for i in end.runway.runway.idents), words


def test_tower_says_so_when_its_lined_up_on_another_runway_than_cleared(geo):
    engine, me, end = _holding_35r(geo)
    engine._assign(departure_runway="35L")
    engine.state.clearances["takeoff"] = Clearance("takeoff", "tower.takeoff", "tower", 5.0, "correct")

    h = math.radians(end.heading_true)
    on = geo.frame.to_latlon(end.threshold[0] + math.sin(h) * 80, end.threshold[1] + math.cos(h) * 80)
    out = []
    for t in range(20, 32):
        out += engine.handle(_own(float(t), on, hdg=end.heading_true, mhz=me.com1_mhz))
    texts = [o.text for o in out if getattr(o, "instruction_id", None) == "tower.cancel_takeoff"]
    assert len(texts) == 1 and "you're at runway 35R" in texts[0], _ids(out)


# --- Edmonton -------------------------------------------------------------------------------------------------------


def test_edmonton_is_said_as_they_say_it():
    from types import SimpleNamespace

    from localtc.tts.kokoro import PLACES, KokoroVoices

    wrong = {"Edmonton": "ˈɛdmɔntən"}
    voices = KokoroVoices(Path("."), engine=SimpleNamespace(tokenizer=SimpleNamespace(phonemize=lambda text, lang: wrong[text])))
    assert voices._places("contact Edmonton Centre", "kˈɑːntækt ˈɛdmɔntən sˈɛntɚ", "en-us") == f"kˈɑːntækt {PLACES['Edmonton']} sˈɛntɚ"


# --- Heathrow -------------------------------------------------------------------------------------------------------


def _arrival_ending_off_the_final(monkeypatch):
    """Boeing Field's 14R, an arrival ending at HOLDD, abeam it 15 miles east, and the ILS's transition on from there."""
    from test_atc_operations import engine_at_kbfi

    from localtc.atc_core.route import Route, RouteFix

    engine = engine_at_kbfi()
    geo = engine.geometry("KBFI")
    end = geo.end("14R")
    h = math.radians(end.heading_true)
    out, side = (-math.sin(h), -math.cos(h)), (math.cos(h), -math.sin(h))

    def point(back_nm: float, side_nm: float):
        return geo.frame.to_latlon(*(end.threshold[i] + out[i] * back_nm * 1852 + side[i] * side_nm * 1852 for i in (0, 1)))

    engine.cfg.star = "TESTT1"
    engine.state.flight.destination = "KBFI"
    engine._assign(arrival_runway="14R")
    start, hold = point(-10, 40), point(5, 18)
    engine.route = Route((RouteFix("START", *start, stage="DSC", via="TESTT1"), RouteFix("HOLDD", *hold, stage="DSC", via="TESTT1"),
                          RouteFix("KBFI", geo.airport.lat, geo.airport.lon, stage="DSC", via="TESTT1")))
    way = tuple(RouteFix(n, *point(b, x)) for n, b, x in (("HOLDD", 5, 18), ("TURNN", 12, 8), ("FINAL", 10, 0)))
    monkeypatch.setattr(type(engine), "_transition_from", lambda self, fix, runway: way)
    return engine, point


def _flying(at, hdg: float) -> OwnshipState:
    return msgspec.structs.replace(_own(500.0, at, hdg=hdg, gs=240.0), on_ground=False, alt_agl_ft=7000.0, alt_msl_ft=7000.0,
                                   alt_indicated_ft=7000.0)


def test_heathrows_arrivals_end_at_the_hold_and_are_vectored_from_there(monkeypatch):
    """The ILS 27R was cleared from 14,000 ft down the NUGR1H, by a transition from BNN nobody named: its FMS had nothing
    past BNN."""
    from localtc.atc_core import engine as e

    engine, point = _arrival_ending_off_the_final(monkeypatch)
    here = point(0, 24.5)  # nearly at HOLDD
    me = _flying(here, 300.0)
    assert "EGLL".startswith(e.VECTORED_FROM_STAR)
    joins, _ = engine._on_star(me, "14R")
    assert joins  # (elsewhere the transition's flown on from its end)
    monkeypatch.setattr(e, "VECTORED_FROM_STAR", ("KB",))
    assert not engine._on_star(me, "14R")[0]


def test_cleared_for_the_approach_and_not_flying_its_transition_is_vectored_soon(monkeypatch):
    """Past the arrival's last fix and straight on, over London and out to Kent: eight minutes before anyone said so."""
    engine, point = _arrival_ending_off_the_final(monkeypatch)
    engine.state.clearances["approach"] = Clearance("approach", "approach.cleared_star", "approach", 400.0, "correct")
    assert not engine._strayed(_flying(point(8, 14), 300.0))  # on along it
    assert engine._strayed(_flying(point(16, 24), 300.0))  # straight on from HOLDD, miles off it
