"""Calgary to Heathrow, the marks on it: gate 74's taxi with no way out of the scenery's lane; a Dash 8 standing on the
pilot's taxiway until they'd gone through it; who's loaded on the ground and from how far; the sim reloading the flight
half way over the Atlantic, taken for a new one."""

import math
import sys
from pathlib import Path

import msgspec
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_traffic_ground import MODELS, NOW, own_at  # noqa: E402

from localtc.airports import load_airport  # noqa: E402
from localtc.atc_core.airport.geometry import AirportGeometry  # noqa: E402
from localtc.atc_core.airport.taxi_route import TaxiGraph  # noqa: E402
from localtc.sim_api.geo import bearing_deg, haversine_nm  # noqa: E402
from localtc.traffic.ground import Follower  # noqa: E402
from localtc.traffic.manager import AtcLink, Local, Plane, TrafficManager, TrafficSettings  # noqa: E402
from localtc.traffic.models import ModelPicker  # noqa: E402

CYYC = load_airport(Path(__file__).parent / "fixtures" / "airports_real" / "CYYC.json")


@pytest.fixture(scope="module")
def geo() -> AirportGeometry:
    return AirportGeometry(CYYC)


# --- the taxi out of gate 74 -----------------------------------------------------------------------------------------


def test_a_stand_whose_lane_stops_short_of_the_taxiways_has_a_way_out(geo):
    """Gate 74's lane ends 29 m off the taxilane with nothing between: "runway 35R, taxi to the runway", twice ("no taxi
    instructions??")."""
    graph = TaxiGraph(geo, wingspan_m=60.3)
    for at in ((51.12894, -114.00264), (51.12864, -114.00215)):  # on the stand, and pushed back off it
        route = graph.departure_route(*at, geo.end("35R"))
        # ("JR, E, JQ, J, B" was the shortest, by 120 m in 2.7 km: ground keeps to fewer taxiways)
        assert route is not None and route.taxiways == ("JR", "E", "B") and route.hold_point == "B"
    end = geo.end("35R")
    assert all(graph.departure_route(s.lat, s.lon, end) is not None for s in CYYC.parking
               if s.kind.startswith(("gate", "ramp")))


def test_a_joined_lane_never_crosses_a_runway(geo):
    plain = {(round(a[0], 1), round(a[1], 1)) for a in TaxiGraph(geo).positions.values()}
    assert len(plain) >= len(CYYC.taxi_points) * 0.9
    graph = TaxiGraph(geo)
    known = {p.index for p in CYYC.taxi_points}
    for node, edges in graph.edges.items():
        if node[0] == "point" and node[1] not in known:
            assert not any(r.contains(graph.positions[node]) for r in geo.runways)
            assert len(edges) == 3  # the taxiway, both ways, and the lane


# --- head on, down taxiway B -----------------------------------------------------------------------------------------


def _b_taxiway(geo, hdg: float = 0.0, y: float = -282.0, gs: float = 20.0, planned: bool = True):
    """The pilot cleared JR, E, JQ, J, B to 35R, turning onto B at its north end; an Encore Dash 8 on B, ``y`` metres
    north of the field's centre, going the other way to its gate 39."""
    graph = TaxiGraph(geo, wingspan_m=60.3)
    route = graph.departure_route(51.12838, -114.00227, geo.end("35R"))
    way = [geo.frame.to_latlon(*graph.positions[n]) for n in route.nodes]
    m = TrafficManager(TrafficSettings(parked=False, live_delay_s=0.0), AtcLink(), picker=ModelPicker(MODELS))
    m.on_airport(CYYC)
    me = {"at": geo.frame.to_latlon(1190.0, 404.0), "hdg": 90.0, "gs": 15.0}

    def user_taxi():
        near = min(range(len(way)), key=lambda i: haversine_nm(*way[i], *me["at"]))
        return "CYYC", [me["at"], *way[near + 1:]]

    m.atc.user_departure = lambda: ("CYYC", "35R")
    m.atc.user_span = lambda: 60.3
    if planned:
        m.atc.user_taxi = user_taxi
    gate = next(i for i, s in enumerate(CYYC.parking) if s.name.upper() == "GATE 39")
    traffic = m._graph("CYYC", 28.4)
    at = geo.frame.to_latlon(1324.0, y)
    in_ = traffic.route(traffic.nearest_node(*at), {("parking", gate)}, heading=hdg)
    nodes = [traffic.positions[n] for n in in_.nodes]
    points = [at] + [geo.frame.to_latlon(*p) for p in nodes if p[1] > y + 5 or abs(p[0] - 1324.0) > 5]  # (ahead of it)
    loc = Local(*at, CYYC.elev_ft, hdg, 0.0, 0.0, True, started=NOW, runway=("CYYC", "35L"), owned=True)
    loc.follow = Follower(points, gs_kt=gs, exit_index=-1, spot=gate, index=1, last_hdg=hdg, wheelbase_m=11.0)
    dash = Plane("live:1", 1, "FSLTL_TFS_DH8D_WEN-WestJet Encore", "", callsign="WEN3618", object_id=1, mode="landing",
                 local=loc, spot=("CYYC", gate))
    dash.runway = ("CYYC", "35L")
    m.planes[dash.key] = dash
    m.by_object[1] = dash
    return m, dash, me, way


def _taxi_the_pilot(me, way, kt: float = 15.0) -> None:
    """A second on along the cleared route."""
    near = min(range(len(way)), key=lambda i: haversine_nm(*way[i], *me["at"]))
    to = way[min(near + 1, len(way) - 1)]
    if haversine_nm(*me["at"], *to) * 1852 < 12:
        to = way[min(near + 2, len(way) - 1)]
    far = max(haversine_nm(*me["at"], *to) * 1852, 0.1)
    step = min(1.0, kt * 0.5144 / far)
    me["hdg"] = bearing_deg(*me["at"], *to)
    me["at"] = (me["at"][0] + (to[0] - me["at"][0]) * step, me["at"][1] + (to[1] - me["at"][1]) * step)


def _run(m, dash, me, way, seconds: int = 240):
    closest, spun, last, log = math.inf, 0.0, dash.local.hdg, []
    for k in range(1, seconds):
        _taxi_the_pilot(me, way)
        m.on_own(msgspec.structs.replace(own_at(*me["at"]), hdg_true=me["hdg"], gs_kt=15.0, alt_msl_ft=CYYC.elev_ft))
        m.tick(NOW + k)
        if dash.key not in m.planes or dash.local is None:
            break
        loc = dash.local
        apart = haversine_nm(loc.lat, loc.lon, *me["at"]) * 1852
        closest = min(closest, apart)
        spun += (loc.hdg - last + 540) % 360 - 180
        last = loc.hdg
        log.append((k, round(apart), round(loc.hdg), round(m._speed(loc), 1), loc.resolving))
    return closest, spun, log


@pytest.mark.parametrize("y", [-440.0, -122.0, -60.0])
def test_the_dash_8_gets_off_the_pilots_taxiway(geo, y):
    """Coming up B as the pilot comes down it: off at the next junction, and on; not stood there ("hes just staying
    there not doing anything"), not through them, and never round in a circle."""
    m, dash, me, way = _b_taxiway(geo, y=y)
    closest, spun, log = _run(m, dash, me, way)
    assert closest > 40, log  # (the A330 never slowing for it: about a half span of each)
    assert abs(spun) < 270, log
    assert dash.key in m.planes, m.recent


def test_a_way_round_three_kilometres_long_isnt_taken_to_let_another_by(geo):
    """150 m from its gate, it was sent down to the runway's end and back to let another by."""
    m, dash, me, way = _b_taxiway(geo, planned=False)
    loc = dash.local
    short = m._left_m(loc)
    loc.resolve_from = "user"
    m.on_own(own_at(*me["at"]))
    before = loc.follow
    other = Plane("live:2", 2, "FSLTL_FAIB_B737_Westjet", "", callsign="WJA4252", object_id=2, mode="taxi_out")
    ahead = geo.frame.to_latlon(1324.0, 60.0)
    other.local = Local(*ahead, CYYC.elev_ft, 180.0, 10.0, 0.0, True, started=NOW, runway=("CYYC", "35R"), stage="taxi")
    other.local.follow = Follower([ahead, geo.frame.to_latlon(1324.0, -400.0)], gs_kt=10.0, exit_index=-1)
    m.planes[other.key] = other
    m._make_way(dash, other, NOW)
    if loc.follow is not before and not loc.aside:
        assert m._left_m(loc) <= short + 1100.0


# --- who's loaded on the ground -------------------------------------------------------------------------------------


def _flying_by(m, miles: float, **kw):
    from localtc.traffic.feed import Flight
    f = Flight(**{**dict(hex="aa", callsign="UAL1", registration="", type="B738", category="A3", lat=51.12 + miles / 60.0,
                         lon=-114.0, alt_ft=37000.0, on_ground=False, gs_kt=450.0, track=90.0, vs_fpm=0.0, squawk="",
                         t=NOW), **kw})
    return m._kind_of(f, miles)


def test_on_the_ground_those_only_flying_by_arent_made():
    """ "Prioritize live flights on ground ... its the ground planes that matter"."""
    m = TrafficManager(TrafficSettings(parked=False, live_delay_s=0.0), AtcLink(), picker=ModelPicker(MODELS))
    m.on_airport(CYYC)
    m.on_own(own_at(51.12894, -114.00264))
    assert _flying_by(m, 12.0) is None and _flying_by(m, 5.0) == "other"
    assert _flying_by(m, 12.0, alt_ft=6000.0, vs_fpm=-800.0) == "arrival"  # coming in: still made
    m.on_own(msgspec.structs.replace(own_at(51.12894, -114.00264), on_ground=False, alt_agl_ft=5000.0))
    assert _flying_by(m, 12.0) == "other"


def _parked(m, n: int) -> None:
    for i, s in enumerate([s for s in CYYC.parking if s.kind.startswith("gate")][:n]):
        p = Plane(f"parked:CYYC:{s.index}", 0, "FSLTL_A320_ZZZZ", "", spot=("CYYC", s.index), mode="parked",
                  object_id=9000 + i)
        m.planes[p.key] = p


def test_short_of_frames_the_static_ones_go_before_the_real_ones():
    from localtc.traffic.manager import FPS_SETTLE_S, FPS_WINDOW_S, STATIC_FEWEST

    m = TrafficManager(TrafficSettings(live_delay_s=0.0), AtcLink(), picker=ModelPicker(MODELS))
    m.on_airport(CYYC)
    m.on_own(own_at(51.12894, -114.00264))
    _parked(m, 30)
    limit, t = m.live_limit, NOW
    m.on_frame_rate(40.0, t)

    def window(t: float, fps: float) -> float:
        for _ in range(int(FPS_WINDOW_S) + 2):
            t += 1.0
            m.on_frame_rate(fps, t)
        return t

    def slow_window(t: float) -> float:
        return window(window(t, 15.0), 15.0)  # (one window alone is a load, not the traffic)

    t = window(t + FPS_SETTLE_S, 40.0)
    assert window(t, 15.0) and m._static_most is None
    t = slow_window(t + FPS_WINDOW_S)
    assert m.live_limit == limit and m._static_most == 25  # five of those go, no real one yet
    for k in list(m.planes)[STATIC_FEWEST:]:
        del m.planes[k]
    slow_window(t)
    assert m.live_limit == limit  # few static ones left: the real ones stay all the same ("cut the static ... not the live")


def test_the_status_tells_static_ones_from_real_ones_at_their_gates():
    m = TrafficManager(TrafficSettings(live_delay_s=0.0), AtcLink(), picker=ModelPicker(MODELS))
    m.on_airport(CYYC)
    m.on_own(own_at(51.12894, -114.00264))
    _parked(m, 3)
    gate = next(s for s in CYYC.parking if s.name == "GATE 39")
    m.planes["live:1"] = Plane("live:1", 1, "FSLTL_A320_ZZZZ", "", callsign="WJA1", object_id=1, mode="parked",
                               spot=("CYYC", gate.index))
    s = m.status(NOW)
    assert (s.parked, s.static) == (4, 3)


# --- an arrival behind a departure ----------------------------------------------------------------------------------


def test_no_go_around_behind_one_well_into_its_takeoff_roll(geo):
    """Seven go-arounds in forty minutes, most of them behind a departure at 110 knots, 1,700 m down the runway."""
    m = TrafficManager(TrafficSettings(parked=False, live_delay_s=0.0), AtcLink(), picker=ModelPicker(MODELS))
    m.on_airport(CYYC)
    end = geo.end("35R")
    u = (math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true)))

    def rolling(along: float, gs: float, mode: str = "departing") -> Plane:
        at = geo.frame.to_latlon(end.threshold[0] + u[0] * along, end.threshold[1] + u[1] * along)
        p = Plane("live:5", 5, "FSLTL_TFS_DH8D_WEN-WestJet Encore", "", callsign="WEN3599", object_id=5, mode=mode)
        p.local = Local(*at, CYYC.elev_ft, end.heading_true, gs, 0.0, True, started=NOW, runway=("CYYC", "35R"))
        m.planes[p.key] = p
        return p

    me = Plane("live:6", 6, "", "", object_id=6)
    rolling(1678.0, 114.0)
    assert not m._runway_taken(me, geo, end) and not m._runway_taken(me, geo, end, leaving_ok=True)
    rolling(300.0, 80.0)
    assert m._runway_taken(me, geo, end) and not m._runway_taken(me, geo, end, leaving_ok=True)  # (looked at again closer in)
    rolling(50.0, 0.0)
    assert m._runway_taken(me, geo, end, leaving_ok=True)  # lined up, not rolling: round again


# --- the sim loading the flight again ---------------------------------------------------------------------------------

RELOAD = Path(__file__).parent / "fixtures" / "real_cyyc_egll_reload"


@pytest.fixture(scope="module")
def reloaded():
    """The cruise over the Atlantic (joined at t 0), the aircraft's systems crashing, the sim loading the flight again 200
    miles further on at t 310: COM1 on 124.000, then 122.800, the squawk 2000, the altimeter reading the true altitude."""
    import localtc.scenario as scenarios
    from localtc.config import load_config, with_recorded
    from localtc.crew.pm import PilotMonitoring
    from localtc.crew.profiles import load_all
    from localtc.replay import Recording
    from localtc.scenario import Scenario, ScenarioMeta, run

    cfg = with_recorded(load_config(), Recording(RELOAD).header.config)
    sc = Scenario(scenario=ScenarioMeta(recording=str(RELOAD), copilot="full"), flight=cfg.flight, atc=cfg.atc)

    class Crew:
        pm = None

        def observe(self, ev):
            return self.pm.observe(ev)

    crew, real, engines = Crew(), scenarios.AtcEngine, []

    def engine(*a, **kw):
        made = real(*a, **kw)
        engines.append(made)
        crew.pm = PilotMonitoring(made, profiles=load_all(), radio_mode=lambda: "full")
        return made

    scenarios.AtcEngine = engine
    try:
        return run(sc, RELOAD, recording=RELOAD, crew=crew), engines[0], crew.pm
    finally:
        scenarios.AtcEngine = real


def test_the_flight_loaded_again_half_way_is_the_same_flight(reloaded):
    """ "Even though I didn't disconnect, literally everything in my app besides the history is reset??" """
    result, engine, pm = reloaded
    phases = [line for line in result.lines if " PHASE " in line]
    assert len([p for p in phases if "initial state" in p]) == 1, phases  # joined once, at the start; not again
    a = engine.state.assignments
    assert (a.altitude_ft, a.squawk) == (39000, "3530")  # (it took the true altitude for its level: FL371)
    assert pm.deck.generation == 1  # the copilot's memory, its queue: the flight's still


def test_the_copilot_puts_the_radio_back_and_calls(reloaded):
    """COM1 reset by the sim isn't the pilot tuning: the copilot gave up the call to Shanwick for it, and nobody spoke to
    ATC again, past Heathrow and on to Libya."""
    result, engine, _ = reloaded
    tunes = [line for line in result.lines if " TUNE " in line]
    assert any("133.325" in line for line in tunes), tunes
    assert any(" PILOT " in line and "Shanwick Oceanic, Air Canada 850" in line for line in result.lines)
    assert engine.state.comms.tuned is not None and engine.state.comms.tuned.station == "Shanwick Oceanic"


def test_nothing_is_said_of_the_instruments_while_they_settle(reloaded):
    """ "Altitude! 1,900 high" as the flight loaded."""
    result, _, _ = reloaded
    early = [line for line in result.lines if "Altitude!" in line and 310 <= float(line[1:line.index("]")]) < 370]
    assert not early, early


def test_the_copilot_answers_say_intentions(reloaded):
    result, _, _ = reloaded
    off = [i for i, line in enumerate(result.lines) if "off your route" in line or "off course" in line]
    assert off and any("following the route" in line for line in result.lines[off[0]:off[0] + 4])


def _own(t: float, lat: float, lon: float, agl: float, ground: bool = False):
    return msgspec.structs.replace(own_at(lat, lon, ground=ground), t=t, alt_agl_ft=agl, alt_msl_ft=agl)


def test_which_loads_are_the_same_flight():
    from localtc.sim_api import SimLifecycle
    from localtc.sim_api.continuity import FlightContinuity

    def loaded(t):
        return SimLifecycle(t=t, kind="flight_loaded")

    c = FlightContinuity()
    c.see(_own(0.0, 59.9, -35.6, 37000.0))
    assert c.see(SimLifecycle(t=5.0, kind="sim_stop")) == ([], False) and c.see(loaded(6.0)) == ([], False)
    assert c.see(_own(6.5, 0.0, 0.0, 53820.0)) == ([], False)  # the menu
    back = _own(7.0, 59.6, -28.8, 37000.0)
    assert c.see(back) == ([back], True)  # 200 miles on: the same one
    assert c.see(SimLifecycle(t=22.0, kind="aircraft_loaded")) == ([], False)  # (its aircraft's own, with it)

    ev, gate = loaded(100.0), _own(101.0, 51.47, -0.45, 0.0, ground=True)
    assert c.see(ev) == ([], False)
    assert c.see(gate) == ([ev, gate], False)  # at a gate: a new flight
    again = loaded(200.0)
    assert c.see(again) == ([again], False)  # loaded on the ground: a new one at once
    c.see(_own(300.0, 51.5, -0.5, 9000.0))
    ev, far = loaded(400.0), _own(401.0, 40.0, -74.0, 9000.0)
    c.see(ev)
    assert c.see(far) == ([ev, far], False)  # in the air, an ocean away: a new one


# --- past the top of descent ------------------------------------------------------------------------------------------


def _past_the_top_of_descent(window_ft: float, seconds: int = 900) -> list:
    """The A330 level at FL350 past its top of descent, cleared to 11,000: what the copilot calls for."""
    from types import SimpleNamespace

    from test_crew_monitor import PROFILES, FakeEngine, own, systems

    from localtc.crew.pm import PilotMonitoring
    from localtc.sim_api import AircraftIdentity, PhaseChanged

    engine = FakeEngine()
    engine.state.assignments.altitude_ft = 11000
    engine.geometry = lambda icao: SimpleNamespace(
        airport=SimpleNamespace(lat=47.0, lon=-122.0, elev_ft=30.0), distance_nm=lambda lat, lon: 0.0)
    engine.route = SimpleNamespace(descent_distance_nm=lambda *a: 400.0)
    pm = PilotMonitoring(engine, profiles=PROFILES)
    pm.observe(AircraftIdentity(t=0.0, title="A330-300 (RR)", atc_model="A333"))
    calls, real = [], pm.monitor._call

    def call(key, priority, t, text, *, commands=(), **kw):
        made = real(key, priority, t, text, commands=commands, **kw)
        if made:
            calls.append((key, t, [(c.action, c.value) for c in commands]))
        return made

    pm.monitor._call = call
    pm.observe(PhaseChanged(t=0.5, previous="DEPARTURE", phase="CRUISE"))
    for k in range(seconds):
        t = 1.0 + k
        pm.observe(systems(t, ap_altitude_sel=window_ft, gear_pct=0.0))
        pm.observe(own(t, lat=49.0 - k * 0.0005, alt_msl_ft=35000.0, alt_indicated_ft=35000.0, alt_agl_ft=35000.0,
                       on_ground=False, gs_kt=480.0, ias_kt=270.0, flaps_index=0, gear_down=False))
    return calls


def test_the_cleared_altitude_is_set_before_the_knob_is_pushed_and_not_for_ever():
    """ "Starting us down, managed", seven times from Birmingham to the Channel, 39,000 still in the window."""
    calls = _past_the_top_of_descent(window_ft=35000.0)
    pushes = [c for c in calls if c[0] == "tod_past_push"]
    assert len(pushes) == 2 and pushes[0][2] == [("altitude", "11000"), ("knob", "push")]
    assert sum(c[0] == "tod_stuck" for c in calls) == 1
    assert _past_the_top_of_descent(window_ft=11000.0)[-2][2] in ([("knob", "push")], [])


def test_no_weather_for_a_destination_flown_past():
    """Heathrow's ceiling, five times, from Switzerland to Libya."""
    from types import SimpleNamespace

    from localtc.crew.watches import WatchMixin

    said = []
    crew = SimpleNamespace(engine=SimpleNamespace(state=SimpleNamespace(flight=SimpleNamespace(destination="EGLL"))),
                           phase="ARRIVAL", alternate="", dest_nearest=("", math.inf), weather_said={},
                           _atis=lambda icao: said.append(icao))
    for lat, lon in ((52.0, -1.2), (51.4, -0.4), (50.8, 0.3)):  # over it, and 45 miles on
        WatchMixin._watch_weather(crew, msgspec.structs.replace(own_at(lat, lon, ground=False), alt_indicated_ft=39000.0), 0.0)
    assert len(said) == 3
    WatchMixin._watch_weather(crew, msgspec.structs.replace(own_at(44.8, 6.2, ground=False), alt_indicated_ft=39000.0), 0.0)
    assert len(said) == 3  # over the Alps: not asked for any more


def test_no_rush_isnt_said_to_one_who_asked_for_the_altimeter():
    from localtc.atc_core.llm.phrase import without_when_able

    assert without_when_able("Calgary wind 270 at 16, altimeter 29.90, no rush when able.") == "Calgary wind 270 at 16, altimeter 29.90."
    assert without_when_able("Altimeter 29.90, no rush.") == "Altimeter 29.90."


def test_no_more_static_ones_are_made_behind_the_user_taxiing_off():
    """A dozen at Calgary's gates in a minute, as the A330 taxied away from them."""
    m = TrafficManager(TrafficSettings(live_delay_s=0.0), AtcLink(), picker=ModelPicker(MODELS))
    m.on_airport(CYYC)
    m.on_own(own_at(51.12894, -114.00264))
    for k in range(20):
        m.tick(NOW + k)
    planned = [p for p in m.planes.values() if p.object_id is None and p.request_id not in m.by_request]
    asked = len(m.planes) - len(planned)
    assert planned and asked
    m.atc.user_departure = lambda: ("CYYC", "35R")
    m.on_own(msgspec.structs.replace(own_at(51.1270, -114.0004), gs_kt=14.0))
    for k in range(20, 60):
        m.tick(NOW + k)
    assert len(m.planes) == asked


def test_pulled_aside_it_goes_on_ahead_not_round_on_the_spot(geo):
    """Aside on taxiway R off B to let a 737 by, the Dash 8 then turned round where it stood and went back up B."""
    m, dash, me, way = _b_taxiway(geo, planned=False)
    loc = dash.local
    loc.lat, loc.lon = geo.frame.to_latlon(1293.0, -468.0)
    loc.hdg = 282.0
    loc.follow = Follower([(loc.lat, loc.lon), (loc.lat, loc.lon)], gs_kt=0.0, exit_index=-1, spot=dash.spot[1],
                          index=1, last_hdg=282.0, wheelbase_m=11.0)
    loc.follow.done = True
    loc.aside = "live:gone"
    m._aside_over(dash, loc, NOW)
    assert not loc.aside and loc.follow.spot == dash.spot[1]
    assert not m._reverses(loc, [(loc.lat, loc.lon), *loc.follow.points[1:]])
