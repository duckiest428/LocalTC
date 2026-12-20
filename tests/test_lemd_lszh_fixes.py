"""Heathrow to Helsinki and Madrid to Zurich, the marks on them: the traffic sunk into Madrid's slopes and stuck nose to
nose on its taxiways, a taxi route of twenty taxiways across a runway, ATC talking over a readback, four descents in three
minutes, the fix "TOD", gate A9 heard as gate 9, the A350's APU never started."""

import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import msgspec
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_crew_monitor import PROFILES  # noqa: E402
from test_traffic_ground import MODELS, NOW, manager, own_at  # noqa: E402

from localtc.airports import load_airport  # noqa: E402
from localtc.atc_core.airport import gates, taxi_guide  # noqa: E402
from localtc.atc_core.airport.geometry import AirportGeometry  # noqa: E402
from localtc.atc_core.airport.taxi_route import TaxiGraph, sayable  # noqa: E402
from localtc.atc_core.readback.normalize import normalize  # noqa: E402
from localtc.traffic.ground import Follower  # noqa: E402
from localtc.traffic.manager import AtcLink, Local, Plane, TrafficManager, TrafficSettings  # noqa: E402
from localtc.traffic.models import ModelPicker  # noqa: E402

LEMD = load_airport(Path(__file__).parent / "fixtures" / "airports_real" / "LEMD.json")


@pytest.fixture(scope="module")
def geo() -> AirportGeometry:
    return AirportGeometry(LEMD)


# --- the traffic on the ground -----------------------------------------------------------------------------------------


def test_the_ground_under_one_taxiing_is_asked_with_its_physics_on():
    """With SIM DISABLED the sim never works the ground out again: one taxied 5 km at 1,970 ft while Madrid rose 36 ft
    ("one plane is under the ground, another floating"). On, the question and off go together."""
    from helpers.sim_fakes import FakeSimConnect
    from test_sim_bridge import FAST

    from localtc.sim_api import AiTrack
    from localtc.sim_bridge.simconnect_source import SimConnectSource

    source, fake, sent = SimConnectSource(FAST, dll_factory=lambda: FakeSimConnect()), FakeSimConnect(), []
    source._ai_tracks, source._ai_physics_off, source._ai_rest_wait, source._position = {}, {}, {}, None
    source._steer_ai = lambda *a: None
    source._set_ai_var = lambda dll, handle, c: sent.append((c.name, c.value))
    fake.request_data_on_sim_object = lambda handle, request, *a: sent.append(("ask", request))
    fake.set_data_on_sim_object = lambda *a: None
    source._track_ai(fake, 0, AiTrack(object_id=7, lat=40.47, lon=-3.57, on_ground=True, gs_kt=12.0))
    sent.clear()
    source._move_ai(fake, 0)
    assert [s[0] for s in sent] == ["SIM DISABLED", "ask", "SIM DISABLED"] and [sent[0][1], sent[2][1]] == [0.0, 1.0]
    # Standing where it was asked: not again
    track = source._ai_tracks[7]
    track.gs_kt, track.ground_ft = 0.0, 1970.0
    track.ground_at, track.ground_next, track.next_write = track.at(0.0)[:2], 0.0, 0.0
    sent.clear()
    source._ask_ground(fake, 0, track, *track.ground_at, 1.0)
    assert sent == []


def test_stopped_at_the_end_of_its_way_it_isnt_moving():
    """Pulled aside and stopped, its speed was still the 5 knots it came in at: never found standing, and two stood nose to
    nose on LA for ten minutes."""
    f = Follower([(40.0, -3.0), (40.0005, -3.0)], gs_kt=8.0, exit_index=-1, last_hdg=0.0)
    lat, lon = 40.0, -3.0
    for _ in range(60):
        lat, lon, _, gs = f.step(lat, lon)
    assert f.done and gs == 0.0 and f.gs_kt == 0.0


def _two_head_on(geo, user_m: float):
    m = TrafficManager(TrafficSettings(parked=False, live_delay_s=0.0), AtcLink(), picker=ModelPicker(MODELS))
    m.on_airport(LEMD)
    m._departure_end = lambda p, g: g.end("14L")
    graph = TaxiGraph(geo)
    a, b = geo.frame.to_latlon(-1291, 1358), geo.frame.to_latlon(-1375, 1337)
    for key, at, to, hdg, mode in (("live:1", a, (-1600, 1300), 282.0, "landing"), ("live:2", b, (-1100, 1400), 50.0, "taxi_out")):
        loc = Local(*at, LEMD.elev_ft, hdg, 0.0, 0.0, True, started=NOW, runway=("LEMD", "14L"), owned=True,
                    stage="taxi" if mode == "taxi_out" else "", push_to=at)
        loc.follow = Follower([at, geo.frame.to_latlon(*to)], gs_kt=0.0, exit_index=-1, index=1, last_hdg=hdg)
        p = Plane(key, int(key[-1]), "FSLTL_B738_RYR", "", callsign=f"T{key[-1]}", object_id=int(key[-1]), mode=mode, local=loc)
        p.runway, p.said = ("LEMD", "14L"), {"taxi_out", "taxi_in", "pushback"}
        m.planes[key], m.by_object[p.object_id] = p, p
    assert graph is not None
    at = geo.frame.to_latlon(-1330 - user_m, 1350)
    m.on_own(msgspec.structs.replace(own_at(*at), hdg_true=270.0, alt_msl_ft=LEMD.elev_ft))
    return m


def test_two_nose_to_nose_dont_stay_there(geo):
    """RYR9YT and EC-MOM, 86 m apart on Madrid's LA for ten minutes, the pilot then taxiing into the middle of them."""
    m = _two_head_on(geo, 2000.0)
    start = {k: (p.local.lat, p.local.lon) for k, p in m.planes.items()}
    for k in range(1, 90):
        m.tick(NOW + k)
    moved = [k for k, p in m.planes.items() if p.local is None or math.dist(start[k], (p.local.lat, p.local.lon)) > 0.0004]
    assert len(moved) == len(m.planes), [(p.callsign, p.local and p.local.past) for p in m.planes.values()]


def test_one_in_line_waits_its_turn(geo):
    """Behind one at its holding point it waits: never past it."""
    m = _two_head_on(geo, 2000.0)
    ahead, behind = m.planes["live:2"], m.planes["live:1"]
    ahead.local.stage, ahead.local.hdg = "hold_short", behind.local.hdg
    behind.local.behind, behind.local.stuck_t = (ahead.key, NOW, 0.0, 0.0), NOW - 100
    m._traffic_yield = {}
    assert m._blocked_by(behind, behind.local) == ahead.key
    assert m._turn_comes(behind, ahead.key, {behind.key: behind})


def test_each_runway_has_its_own_gap_between_takeoffs(geo):
    m = _two_head_on(geo, 2000.0)
    plane = m.planes["live:2"]
    m._released[geo.end("14L").runway.name] = (NOW, "M")
    assert m._gap_left(plane, geo.end("14L"), NOW + 5) > 30 and m._gap_left(plane, geo.end("36L"), NOW + 5) <= 0


def test_a_route_goes_with_the_traffic_not_against_it(geo):
    """The way another's coming down costs more the other way, and no more its own way."""
    graph = TaxiGraph(geo)
    route = graph.departure_route(LEMD.parking[0].lat, LEMD.parking[0].lon, geo.end("14L"))
    way = [graph.positions[n] for n in route.nodes]
    a, b = next((x, y) for x, y in zip(route.nodes, route.nodes[1:]) if math.dist(graph.positions[x], graph.positions[y]) > 60)
    with graph.flowing([way]):
        assert graph._against_cost(a, b) == 0.0 and graph._against_cost(b, a) > 60
    assert graph._flow is None


def test_another_flight_moves_only_once_its_clearance_is_heard():
    """Speedbird 698 rolled onto 27R as it asked, five seconds before "cleared for takeoff"."""
    m = manager()
    plane = Plane("live:1", 1, "x", "", callsign="BAW698", object_id=1)
    m.atc.words_end = lambda callsign: NOW + 12.0
    assert not m._told(plane, NOW + 11) and m._told(plane, NOW + 14)
    m.atc.voices_behind = lambda: 6.0
    assert not m._told(plane, NOW + 14)
    m.atc.words_end = lambda callsign: 0.0
    assert m._told(plane, NOW)


def test_where_another_flight_is_bound():
    """The route database has Qatari 110 as Doha to Dubai: Heathrow cleared it to Dubai."""
    m = manager()
    m.routes = lambda cs: SimpleNamespace(origin="OTHH", destination="OMDB", destination_name="Dubai")
    assert m._bound_for("QTR110", "EGLL") == "OTHH"
    assert m._bound_for("QTR110", "OTHH") == "Dubai"
    assert m._bound_for("QTR110", "EGLL", "OTHH") == "OTHH"
    m.routes = lambda cs: None
    assert m._bound_for("QTR110", "EGLL") == ""


def test_a_vehicle_gets_off_the_pilots_taxiway(geo):
    """It stopped for the pilot where it was, in the middle of the taxiway ("ground vehicles can't be in the taxi path")."""
    from localtc.traffic.vehicles import ON_WAY_M, Vehicle, _off
    m = TrafficManager(TrafficSettings(parked=False, live_delay_s=0.0, ground_vehicles=True), AtcLink(), picker=ModelPicker(MODELS))
    m.on_airport(LEMD)
    graph = TaxiGraph(geo)
    a, b = max(((graph.positions[n], graph.positions[e.to]) for n, edges in graph.edges.items() for e in edges
                if e.name and not e.runway), key=lambda s: math.dist(*s))  # (a long straight taxiway)
    way = [geo.frame.to_latlon(*a), geo.frame.to_latlon(*b)]
    h = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    m.on_own(msgspec.structs.replace(own_at(*way[0]), hdg_true=h, gs_kt=15.0))
    m.atc.user_taxi = lambda: ("LEMD", way)
    v = Vehicle("veh:1", "ops", "Ops", 1, "ASO_CarUtility01", *geo.frame.to_latlon(*mid), (h + 180) % 360, object_id=5)
    v.follow = Follower([(v.lat, v.lon), way[0]], gs_kt=0.0, exit_index=-1, smooth=False, wheelbase_m=3.5)  # (down it at them)
    for k in range(40):
        m.vehicles._drive(v, geo, graph, NOW + k)
    assert _off(geo.xy(v.lat, v.lon), [a, b]) >= ON_WAY_M


# --- the taxi ------------------------------------------------------------------------------------------------------------


def test_a_route_keeps_to_a_few_taxiways(geo):
    """I9, M10, G5, A11, M11, A, LB, LA, LC, LE, L4, A, EB, M24, EC, M, KC, A28, KB, K2, across 14R, to read back."""
    at = geo.frame.to_latlon(-697, -62)
    route = TaxiGraph(geo, wingspan_m=36).departure_route(*at, geo.end("14L"))
    long = TaxiGraph(geo, wingspan_m=36, name_change_m=0.0).departure_route(*at, geo.end("14L"))
    assert len(long.taxiways) >= 15
    assert len(route.taxiways) <= 7 and not route.crossings and route.length_m < long.length_m * 1.15


def test_a_link_is_said_and_an_apron_lane_isnt():
    """Zurich's LINK 3 is the way to A9, and was left out of the route."""
    assert sayable("LINK3") == sayable("LINK 3") == "LINK 3" and sayable("GATE4") == ""
    from localtc.atc_core.phraseology import speech
    assert speech.taxiway("LINK 3") == "link three"


def test_the_stop_bar_is_at_the_hold_line():
    """Zurich's hold line on L is 91 m from 16/34's edge; the bar was drawn 46 m past it."""
    runway = SimpleNamespace(name="34/16", contains=lambda p, m=0.0: p[0] > 200 - m, distance_to=lambda p: max(0.0, 200 - p[0]))
    line = SimpleNamespace(point=SimpleNamespace(kind="ils_hold_short_no_draw"), xy=(109.0, 0.0), runway=runway)
    path = [(0.0, 0.0), (300.0, 0.0)]
    assert taxi_guide.stops(path, [runway], lines=(line,)) == [pytest.approx(107.0)]
    near = SimpleNamespace(point=SimpleNamespace(kind="hold_short"), xy=(140.0, 1.0), runway=runway)
    assert taxi_guide.stops(path, [runway], lines=(line, near)) == [pytest.approx(138.0)]  # the runway's own, not the ILS's
    assert taxi_guide.stops(path, [runway]) == [pytest.approx(154.0, abs=4)]


def _ground_engine():
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    engine = AtcEngine(EngineConfig(callsign="SWR2033", destination="LEMD", seed=3))
    engine.current_atis = lambda icao, side=None: None
    return engine


def test_a_runway_nobody_uses_is_crossed_in_the_taxi_clearance(geo):
    """ "If the runway is dead usually ground will just tell you to cross"; in use, or with one on its final: hold short."""
    from localtc.sim_api import TrafficTarget
    engine = _ground_engine()
    name = geo.end("14R").runway.name
    words, left = engine._quiet_crossings(geo, (name,), ())
    assert left == [] and words.display.startswith("cross runway") and name in engine._crossed
    engine = _ground_engine()
    end = geo.end("32L")
    h = math.radians(end.heading_true)
    at = geo.frame.to_latlon(end.threshold[0] - math.sin(h) * 6000, end.threshold[1] - math.cos(h) * 6000)
    engine._traffic = {1: TrafficTarget(object_id=1, atc_id="IBE1", lat=at[0], lon=at[1], alt_ft=LEMD.elev_ft + 1000,
                                        hdg_true=end.heading_true, gs_kt=140.0, on_ground=False)}
    assert engine._quiet_crossings(geo, (name,), ()) == (None, [name])


def test_crossings_and_no_delay_in_every_language():
    from localtc.atc_core.phraseology.library import TemplateLibrary
    import localtc.atc_core.phraseology as ph
    folder = Path(ph.__file__).parent / "templates"
    for path in [folder / "common.toml", *sorted((folder / "lang").glob("*.toml"))]:
        text = path.read_text(encoding="utf8")
        assert all(f"\n{key} = " in text for key in ("cross_note", "cross_tower", "cross_back", "no_delay_note")), path.name
    assert TemplateLibrary is not None


# --- heard -----------------------------------------------------------------------------------------------------------------


def test_a_gate_corrected_on_the_way_is_the_last_one_named():
    """ "Can we get a gate 9? Sorry. Gate A9, please" got "gate 9 isn't available"."""
    assert gates.requested(normalize("Almost. Can we get a gate 9? Sorry. Gate A9, please.")) == "A9"
    assert gates.requested(normalize("taxi to gate A9, we were at gate B12")) == "A9"


def test_gulf_is_golf():
    """ "27R via Gulf foxtrot Bravo" was "negative, taxi via G, F, B"."""
    from localtc.atc_core.readback.extract import taxi_routes
    assert taxi_routes(normalize("27R via Gulf foxtrot Bravo"), ("G", "F", "B"))[0] == ("G", "F", "B")
    assert [t.text for t in normalize("Gulf Air 23")][:2] == ["gulf", "air"]


def test_the_callsign_in_words_isnt_said_twice():
    """ "Swiss 2033, guten Tag, Swiss two thousand thirty-three, taxi to Gate A48"."""
    from localtc.atc_core.llm.phrase import _reply_text
    raw = json.dumps({"reply": "Swiss two thousand thirty-three, taxi to Gate A48 via L7, L, E7, and N, hold short of runway 34."})
    assert _reply_text(raw, ("Swiss 2033",)) == "taxi to Gate A48 via L7, L, E7, and N, hold short of runway 34"


def test_the_plans_top_of_descent_is_no_fix_to_go_direct_to():
    """ "Proceed direct TOD", twice."""
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from localtc.atc_core.route import Route
    engine = AtcEngine(EngineConfig(callsign="SWR2033", destination="LEMD", seed=3))
    fixes = tuple(SimpleNamespace(ident=i, lat=46.0, lon=6.0 + k, alt_ft=34000, stage="CRZ", time_s=0, via="DCT")
                  for k, i in enumerate(("KINNI", "TOD", "LAMUR", "TOC")))
    engine.route = Route(fixes) if not hasattr(engine, "_x") else None
    assert [p[0] for p in engine._route_points()][:2] == ["KINNI", "LAMUR"]


def test_atc_waits_for_a_long_readback_and_its_transcript():
    """ "Did you copy?" at thirty seconds of the pilot reading the clearance back; "I need a readback of the hold short" while
    it was being transcribed."""
    from localtc.atc_core import engine as e
    assert e.PTT_TIMEOUT_S >= 60 and e.STT_WAIT_S >= 30
    engine = _ground_engine()
    engine._ptt_since = 100.0
    assert engine._transmitting(140.0)
    engine._ptt_since, engine._stt_since = None, 150.0
    assert engine._transmitting(166.0) and not engine._transmitting(150.0 + e.STT_WAIT_S + 1)


# --- the crew ---------------------------------------------------------------------------------------------------------------


def test_the_a350s_apu_is_started_with_its_own_switches():
    """Its APU reads 100% from the gate to the gate: taken as running, "Getting the APU going" sent nothing."""
    from localtc.crew.actions import Cockpit, plan
    from localtc.crew.commands import Command
    from localtc.sim_api import AircraftSystems
    a350 = next(p for p in PROFILES if p.name == "Airbus A350")
    assert {"apu_pct", "seatbelt"} <= set(a350.unread)
    c = Cockpit(profile=a350)
    c.systems = AircraftSystems(t=0.0, apu_pct=1.0)
    c.moved = {"apu_pct"}
    made = plan(Command("apu", "start"), c)
    assert [w.name for w in made.writes] == ["AIRLINER_APU_MASTER_SWITCH", "AIRLINER_APU_START"]


def test_the_weathers_said_again_only_when_its_worse():
    """The ceiling 500 ft, then 600: "why did he repeat that"."""
    from localtc.crew.watches import _hazard_kind, _worse
    assert _worse("ceiling 600 feet", None) and not _worse("ceiling 600 feet", "ceiling 500 feet")
    assert _worse("ceiling 200 feet", "ceiling 500 feet") and _worse("gusting 35", "gusting 22")
    assert _hazard_kind("visibility 800 metres") == _hazard_kind("low visibility") == "visibility"


def test_the_cabin_isnt_ready_for_takeoff_at_the_end_of_the_flight():
    from localtc.crew.cabin import BEFORE_GOING
    assert BEFORE_GOING.search("Deep boarding complete, Captain. Cabin's all set and ready for takeoff.")
    assert not BEFORE_GOING.search("Okay, opening up and starting the deboarding now.")


def test_a_push_asked_for_isnt_a_gpu():
    """ "Ground, Finnair 1338, request pushback and start up": the model read a GPU, and the push waited for it."""
    import asyncio

    from localtc.ground import grammar as g
    from localtc.ground.service import GroundService

    asked = []
    crew = SimpleNamespace(read=lambda t: t, asked="", heard=lambda t, at: asked.append(t) or ["push"], do=lambda a, t: asked.append(a) or [])
    model = SimpleNamespace(reads=True, mode="llm", read=lambda *a: (SimpleNamespace(
        asks=(g.Ask(g.FINISH, ("Departure",)), g.Ask(g.REQUEST, ("GPU",))), rejected=""), ()))
    service = SimpleNamespace(model=model, crew=crew, _situation=lambda: "", bus=None)
    said = "Ground, Finnair 1338. Request pushback and start up."
    assert asyncio.run(GroundService._heard(service, said, 0.0)) == ["push"] and asked == [said]
