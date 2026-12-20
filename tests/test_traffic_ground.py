"""LocalTC's traffic at the gates and on the taxiways: an arrival the receivers lost landed, turned off and taxied
to a stand; a stand not swapped for the taxi line and back as the real positions wander; and what stands on a ramp
fitting the airport."""

import math
from dataclasses import replace
import random
from pathlib import Path

from localtc.airports import load_airport
from localtc.atc_core.airport.geometry import AirportGeometry
from localtc.atc_core.airport.taxi_route import TaxiGraph
from localtc.sim_api import AiObjectAssigned, AiTrack, OwnshipState, RemoveAiAircraft, SpawnAiAircraft
from localtc.sim_api.geo import advance, haversine_nm
from localtc.traffic.feed import Flight, Route
from localtc.traffic.ground import Follower, free_stand, taxi_in_path
from localtc.traffic.manager import BIZJET_TYPES, GA_TYPES, AtcLink, TrafficManager, TrafficSettings
from localtc.traffic.models import ModelPicker

RJTT = load_airport(Path(__file__).parent / "fixtures" / "airports_real" / "RJTT.json")
NOW = 2_000_000_000.0
MODELS = [("FSLTL_FAIB_B788_JAL-Japan_NC", ""), ("FSLTL_A35K_ZZZZ", ""), ("FSLTL_B789_ZZZZ", ""),
          ("FSLTL_A320_ZZZZ", ""), ("FSLTL_C56X_ZZZZ", ""), ("FSLTL_CL60_ZZZZ", ""), ("FSLTL_GA_C172_ZZZ", "")]


def own_at(lat=35.5494, lon=139.7798, ground=True) -> OwnshipState:
    return OwnshipState(t=0.0, lat=lat, lon=lon, alt_msl_ft=20.0, alt_indicated_ft=20.0, alt_agl_ft=0.0,
                        altimeter_inhg=29.92, altimeter_setting_inhg=29.92, hdg_true=0.0, hdg_mag=0.0, ias_kt=0.0,
                        gs_kt=0.0, vs_fpm=0.0, on_ground=ground, squawk="1200", xpdr_mode="alt", com1_mhz=118.0,
                        com2_mhz=121.5, zulu_s=10 * 3600.0)


def manager(calls: list | None = None) -> TrafficManager:
    atc = AtcLink(call=lambda **kw: (calls.append(kw) if calls is not None else None) or [])
    m = TrafficManager(TrafficSettings(parked=False, live_delay_s=0.0), atc, picker=ModelPicker(MODELS))
    m.on_airport(RJTT)
    m.on_own(own_at())
    return m


def test_an_arrival_lost_on_the_runway_turns_off_and_taxies_to_a_stand():
    geo = AirportGeometry(RJTT)
    graph = TaxiGraph(geo)
    runway = next(r for r in geo.runways if r.name == "22/04")
    end = next(e for e in runway.ends if e.ident == "04")
    # 600 m past the threshold of 04, rolling out.
    u = (math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true)))
    lat, lon = geo.frame.to_latlon(end.threshold[0] + u[0] * 600, end.threshold[1] + u[1] * 600)
    spot = free_stand(geo, [], 60.1, [], seed="JAL5")
    points, exit_index = taxi_in_path(geo, graph, lat, lon, end.heading_true, spot)
    follower = Follower(points, gs_kt=60.0, exit_index=exit_index, spot=spot)
    for _ in range(3000):
        lat, lon, hdg, gs = follower.step(lat, lon)
        if follower.done:
            break
    stand = RJTT.parking[spot]
    assert follower.done and math.hypot(lat - stand.lat, lon - stand.lon) < 1e-6
    assert not runway.contains(geo.xy(*points[3]))  # off the runway by the third point


def test_the_manager_rolls_a_lost_arrival_in_to_a_stand():
    m = manager()
    geo = AirportGeometry(RJTT)
    end = geo.end("04")
    u = (math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true)))
    lat, lon = geo.frame.to_latlon(end.threshold[0] - u[0] * 3000, end.threshold[1] - u[1] * 3000)
    seen = Flight(hex="85", callsign="JAL501", registration="", type="B788", category="A5", lat=lat, lon=lon,
                  alt_ft=1000.0, on_ground=False, gs_kt=140.0, track=end.heading_true, vs_fpm=-700.0, squawk="", t=NOW)
    m.on_feed([seen], "test", NOW)
    out = m.tick(NOW)
    m.on_assigned(AiObjectAssigned(t=0.0, request_id=[c for c in out if isinstance(c, SpawnAiAircraft)][0].request_id,
                                   object_id=600), NOW)
    t = NOW
    other = Flight(hex="99", callsign="ANA1", registration="", type="B788", category="A5", lat=lat + 0.3, lon=lon,
                   alt_ft=9000.0, on_ground=False, gs_kt=250.0, track=0.0, vs_fpm=0.0, squawk="", t=NOW)
    for _ in range(1500):  # the receivers lose it (still hearing the others); LocalTC lands it, then taxies it in
        t += 1.0
        m.on_feed([replace(other, t=t, lat=other.lat + (t - NOW) * 0.001)], "test", t)
        m.tick(t)
        plane = m.planes.get("live:85")
        if plane is None or plane.mode == "parked":
            break
    assert plane is not None and plane.mode == "parked" and plane.spot is not None


def test_a_stand_isnt_swapped_for_the_taxi_line_as_the_positions_wander():
    m = manager()
    stand = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    spot = ("RJTT", stand.index)
    from localtc.traffic.manager import Plane

    plane = Plane("live:9", 1, "FSLTL_A320_ZZZZ", "", callsign="JAL1", spot=spot, object_id=7)
    near = Flight(hex="9", callsign="JAL1", registration="", type="A320", category="A3", lat=stand.lat + 0.0001,
                  lon=stand.lon, alt_ft=None, on_ground=True, gs_kt=1.6, track=0.0, vs_fpm=0.0, squawk="", t=NOW)
    plane.flight = near
    assert m._on_spot(plane)  # 11 m off it at 1.6 kt: still on its stand
    plane.flight = Flight(**{**near.__dict__, "lat": stand.lat + 0.0004, "gs_kt": 3.0})
    assert not m._on_spot(plane) and plane.spot is None  # 45 m off, moving: pushed back


def test_a_hubs_ga_ramp_has_business_jets_not_cessnas():
    m = manager()
    m._gates_here = 120
    rng = random.Random(1)
    model = m._parked_model("ramp_ga_large", 15.0, {}, rng)
    assert any(t in model[0] for t in BIZJET_TYPES)
    m._gates_here = 2
    assert any(t in m._parked_model("ramp_ga_small", 8.0, {}, random.Random(1))[0] for t in GA_TYPES)


def test_a_large_ramp_at_an_airline_airport_is_a_remote_airliner_stand():
    """Haneda's scenery calls its 157 remote stands RAMP_GA_LARGE: they got light aircraft. An airliner of the stand's
    size, of the airport's airlines, now."""
    from collections import Counter

    from localtc.traffic.manager import TYPES_BY_SIZE

    m = manager()
    m._gates_here = 63
    model = m._parked_model("ramp_ga_large", 32.0, Counter({"JAL": 5, "ANA": 5}), random.Random(3))
    assert model is not None and any(t in model[0] for t in TYPES_BY_SIZE["heavy"]), model
    small = m._parked_model("ramp_ga_small", 8.0, Counter(), random.Random(3))
    assert small is None or not any(t in small[0] for t in ("C172", "DA62", "DA40", "PA28"))


def test_a_parked_airliner_is_always_in_an_airlines_colours():
    """No airline of the airport's installed in that size: another airline's colours, never FSLTL's white one."""
    from collections import Counter

    m = manager()
    m._gates_here = 63
    for seed in range(10):
        model = m._parked_model("gate_heavy", 32.0, Counter({"ANA": 5}), random.Random(seed))
        assert model is not None and "ZZZ" not in model[0], model


# --- the ground is LocalTC's: the live data only says when -------------------------------------------------------------


def real(hex_: str, callsign: str, lat: float, lon: float, *, gs: float = 0.0, track: float = 0.0, t: float = NOW,
         ground: bool = True, alt: float | None = None) -> Flight:
    return Flight(hex=hex_, callsign=callsign, registration="", type="A320", category="A3", lat=lat, lon=lon,
                  alt_ft=None if ground else alt, on_ground=ground, gs_kt=gs, track=track,
                  vs_fpm=0.0 if ground else -700.0, squawk="", t=t)


def made_at(out) -> list[tuple[float, float]]:
    return [(round(c.lat, 6), round(c.lon, 6)) for c in out if isinstance(c, SpawnAiAircraft)]


def test_a_real_one_on_the_ground_is_made_on_a_stand_or_taxiing_where_it_is_never_on_a_runway():
    """O'Hare: a SkyWest made where it was reported, rolling on the user's runway, and tower stopped the user's takeoff
    for it; departures jumped about the apron. One standing at the gates is parked on a stand LocalTC picks; one taxiing
    out, away from the gates, is made there taxiing on (Phoenix: made at gates and pushed back minutes behind their real
    ones); one on a runway never."""
    m = manager()
    m.routes = lambda cs: Route("RJTT", "RJCC") if cs == "ANA1" else None
    geo = AirportGeometry(RJTT)
    end = geo.end("34R")
    on_runway = geo.frame.to_latlon(*end.threshold)
    gates = [p for p in RJTT.parking if p.kind.startswith("gate")]
    feed = [real("01", "JAL9", *on_runway, gs=40.0, track=end.heading_true),  # rolling on 34R
            real("02", "ANA2", gates[0].lat + 0.0007, gates[0].lon),  # standing 80 m off a stand
            real("03", "ANA1", gates[5].lat - 0.001, gates[5].lon, gs=12.0)]  # taxiing out (bound for Sapporo)
    out = []
    for k in range(3):
        m.on_feed([replace(f, t=NOW + k) for f in feed], "test", NOW + k)
        out += m.tick(NOW + k)
    stands = {(round(p.lat, 6), round(p.lon, 6)) for p in RJTT.parking}
    assert "live:01" not in m.planes  # rolling on a runway: never made there
    parked, taxiing = m.planes["live:02"], m.planes["live:03"]
    assert parked.mode == "parked" and (round(parked.sent[0], 6), round(parked.sent[1], 6)) in stands
    assert taxiing.mode == "taxi_out" and taxiing.local.stage == "taxi"
    assert abs(taxiing.local.lat - (gates[5].lat - 0.001)) < 1e-4  # where the real one is, not back at a gate


def test_a_real_one_holding_short_when_first_heard_is_made_holding_short():
    m = manager()
    geo = AirportGeometry(RJTT)
    hold = geo.hold_shorts[0]
    lat, lon = geo.frame.to_latlon(*hold.xy)
    out = []
    for k in range(3):
        m.on_feed([real("04", "JAL7", lat + 0.00005, lon, t=NOW + k)], "test", NOW + k)
        out += m.tick(NOW + k)
    plane = m.planes["live:04"]
    assert plane.mode == "taxi_out" and plane.local.stage == "hold_short" and plane.local.runway[1] == hold.end.ident
    assert {"pushback", "taxi_out"} <= plane.said  # (its push and taxi were long before: not asked for again)


def test_a_departures_push_and_taxi_are_localtcs_and_it_goes_once_the_real_one_has():
    calls: list = []
    m = manager(calls)
    m.atc.runway_in_use = lambda icao: "34R"
    m.atc.call = lambda **kw: calls.append(kw) or ["said"]  # (said: the frequency was free)
    said: list = []
    m.atc.say = lambda cs, kind, icao, rwy: said.append((kind, rwy)) or ["said"]
    m.routes = lambda cs: Route("RJTT", "RJCC", "Sapporo")
    m.on_own(own_at(35.58, 139.80))  # the user off on the north side, out of the way
    gate = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    t = NOW
    m.on_feed([real("05", "ANA5", gate.lat, gate.lon, t=t)], "test", t)
    for c in [c for c in m.tick(t) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=700), t)
    plane = m.planes["live:05"]
    m.tick(t + 0.5)
    assert plane.mode == "parked" and [c["kind"] for c in calls] == ["clearance"]
    pushing, stages = [], set()
    for k in range(1, 2500):  # the real one pushes, taxies out, and is still on the ground
        t = NOW + k
        m.on_feed([real("05", "ANA5", gate.lat - 0.0002, gate.lon, gs=4.0, t=t)], "test", t)
        out = m.tick(t)
        if plane.mode == "taxi_out":
            stages.add(plane.local.stage)
            if plane.local.stage == "push":
                pushing += [c for c in out if isinstance(c, AiTrack)]
            if plane.local.stage == "hold_short":
                break
    assert {"push", "start", "taxi", "hold_short"} <= stages
    assert pushing and all(c.gs_kt < 0 for c in pushing)  # pushed: backwards, the nose the other way
    kinds = [c["kind"] for c in calls]
    assert kinds[:3] == ["clearance", "pushback", "taxi_out"] and calls[2]["runway"] == "34R"
    # A runway on its way out it's told to cross (Haneda's 04/22 from this gate), as it gets there; then the tower
    assert set(kinds[3:]) <= {"cross", "handoff_tower"} and kinds[-1] == "handoff_tower"
    for k in range(5):  # at the hold short, the real one still on the ground: it waits
        t += 1
        m.on_feed([real("05", "ANA5", gate.lat, gate.lon, gs=4.0, t=t)], "test", t)
        m.tick(t)
    assert plane.local.stage == "hold_short"
    m.atc.user_runway = lambda: ("RJTT", "34R", "landing")  # the user cleared to land on it
    for k in range(5):
        t += 1
        m.on_feed([real("05", "ANA5", 35.50, 139.70, ground=False, alt=3000.0, track=340.0, t=t)], "test", t)
        m.tick(t)
    assert plane.local.stage == "hold_short"  # the real one's gone, but the user has the runway
    m.atc.user_runway = lambda: None
    for k in range(40):
        t += 1
        m.on_feed([real("05", "ANA5", 35.50, 139.70, ground=False, alt=3000.0, track=340.0, t=t)], "test", t)
        m.tick(t)
    for _ in range(120):  # onto the runway on its wheels, then the takeoff
        t += 1.0
        m.tick(t)
        if plane.mode == "departing":
            break
    # Cleared for takeoff at the holding point, before it lines up: not once on the runway (Air Canada lined up on its own)
    assert plane.mode == "departing" and (calls[-1]["kind"], calls[-1]["runway"]) == ("takeoff", "34R") and not said


def test_a_departure_moves_once_its_clearance_has_been_said_when_the_pilot_hears_it():
    """Air Canada taxied before its "ready to taxi" and lined up before its takeoff clearance: with the user on that
    frequency each move waits for its call and its clearance said, and goes anyway if the frequency never frees."""
    from localtc.sim_api import RadioChatter
    from localtc.traffic.manager import CALL_WINDOW_S, Local, Plane

    m = manager()
    m.atc.hears = lambda kind, icao: True
    busy = {"on": True}
    m.atc.call = lambda **kw: [] if busy["on"] else [
        RadioChatter(t=kw.get("t", 0.0) + 0.0 + m._now_for_test, station="Haneda Tower", frequency_mhz=118.1, speaker="pilot",
                     callsign="ANA8", text="ready", spoken="ready"),
        RadioChatter(t=m._now_for_test + 5.0, station="Haneda Tower", frequency_mhz=118.1, speaker="atc", callsign="ANA8",
                     text="ANA 8, runway 34R, cleared for takeoff.", spoken="ANA eight, runway three four right, cleared for takeoff.")]
    geo = AirportGeometry(RJTT)
    end = geo.end("34R")
    lat, lon = geo.frame.to_latlon(*end.threshold)
    plane = Plane("live:08", 8, "FSLTL_A320_ZZZZ", "", callsign="ANA8", object_id=704, mode="taxi_out",
                  local=Local(lat, lon, 20.0, end.heading_true, 0.0, 0.0, True, started=NOW, runway=("RJTT", "34R"),
                              stage="hold_short", stage_t=NOW), runway=("RJTT", "34R"))
    m.planes[plane.key] = plane
    m._released = dict.fromkeys((r.name for g in m._geometry.values() if g for r in g.runways), (0.0, ""))  # (no takeoffs meanwhile)
    t = NOW
    m.on_feed([real("08", "ANA8", 35.50, 139.70, ground=False, alt=3000.0, track=340.0, t=t)], "test", t)  # its real one's gone
    m._now_for_test = t
    m.tick(t)
    assert plane.local.stage == "hold_short"  # the frequency busy: it waits for its clearance
    busy["on"] = False
    t += 21.0  # (the airport's calls spaced)
    m._now_for_test = t
    m.on_feed([real("08", "ANA8", 35.50, 139.70, ground=False, alt=3000.0, track=340.0, t=t)], "test", t)
    m.tick(t)
    assert "takeoff" in plane.said and plane.local.stage == "hold_short"  # said: still there while it's being said
    t += 12.0
    m.on_feed([real("08", "ANA8", 35.50, 139.70, ground=False, alt=3000.0, track=340.0, t=t)], "test", t)
    m.tick(t)
    assert plane.local.stage == "line_up"
    # Never heard (the frequency busy throughout): it goes after its window all the same.
    m2 = manager()
    m2.atc.hears = lambda kind, icao: True
    p2 = Plane("live:09", 9, "FSLTL_A320_ZZZZ", "", callsign="ANA9", object_id=705, mode="taxi_out",
               local=Local(lat, lon, 20.0, end.heading_true, 0.0, 0.0, True, started=NOW, runway=("RJTT", "34R"),
                           stage="hold_short", stage_t=NOW), runway=("RJTT", "34R"))
    m2.planes[p2.key] = p2
    m2._released_t = 0.0
    for k in range(0, int(CALL_WINDOW_S) + 3):
        t2 = NOW + k
        m2.on_feed([real("09", "ANA9", 35.50, 139.70, ground=False, alt=3000.0, track=340.0, t=t2)], "test", t2)
        m2.tick(t2)
    assert p2.local.stage == "line_up"


def test_taxiing_out_it_waits_for_the_user_in_its_way():
    m = manager()
    m.atc.runway_in_use = lambda icao: "34R"
    m.routes = lambda cs: Route("RJTT", "RJCC")
    m.on_own(own_at(35.58, 139.80))
    gate = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    m.on_feed([real("06", "ANA6", gate.lat, gate.lon)], "test", NOW)
    for c in [c for c in m.tick(NOW) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=701), NOW)
    plane = m.planes["live:06"]
    t = NOW
    while plane.mode != "taxi_out" or plane.local.stage != "taxi" or plane.local.follow.gs_kt < 10:
        t += 1
        m.on_feed([real("06", "ANA6", gate.lat - 0.0003, gate.lon, gs=4.0, t=t)], "test", t)
        m.tick(t)
        assert t < NOW + 600
    loc = plane.local
    ahead = advance(loc.lat, loc.lon, loc.hdg, 15.0, 0.0, 12.0)  # the user stopped 90 m ahead of it
    m.on_own(own_at(ahead[0], ahead[1]))
    speeds = []
    for k in range(1, 20):
        m.tick(t + k)
        speeds.append(loc.follow.gs_kt)
        if speeds[-1] == 0.0:
            break  # (stopped: after REROUTE_AFTER_S it looks for another way round, and may go on)
    # Braked to a stop, not stopped dead ("this plane in front of me stopping so suddenly"), and short of the user.
    assert speeds[0] > 0 and speeds[-1] == 0.0 and all(b <= a for a, b in zip(speeds, speeds[1:]))
    assert haversine_nm(loc.lat, loc.lon, ahead[0], ahead[1]) * 1852 > 30


def test_an_arrival_low_on_final_is_landed_and_taxied_in_by_localtc():
    m = manager()
    geo = AirportGeometry(RJTT)
    end = geo.end("04")
    u = (math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true)))

    def on_final(nm: float, t: float) -> Flight:
        lat, lon = geo.frame.to_latlon(end.threshold[0] - u[0] * nm * 1852, end.threshold[1] - u[1] * nm * 1852)
        return real("07", "JAL7", lat, lon, ground=False, alt=30 + nm * 318, track=end.heading_true, t=t)

    t = NOW
    m.on_feed([on_final(6.0, t)], "test", t)
    for c in [c for c in m.tick(t) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=702), t)
    plane = m.planes["live:07"]
    for k in range(1, 200):
        t = NOW + k
        m.on_feed([on_final(max(0.0, 6.0 - k * 140 / 3600), t)], "test", t)
        m.tick(t)
        if plane.mode == "landing":
            break
    assert plane.mode == "landing" and plane.local.owned  # low on final: LocalTC's from here
    for k in range(1, 1500):  # the real one heard again rolling out and taxiing: LocalTC's own way all the same
        t += 1
        m.on_feed([real("07", "JAL7", 35.548, 139.79, gs=15.0, t=t)], "test", t)
        m.tick(t)
        if plane.mode == "parked":
            break
    assert plane.mode == "parked" and plane.spot is not None
    assert RJTT.parking[plane.spot[1]].kind.startswith("gate")


def test_taxiing_out_it_lines_up_behind_the_one_ahead():
    """ "The aircraft ahead of me are all bundled up together, they should be lined up instead": each of LocalTC's
    departures gave way to the user only, so they all ran onto the same hold short. Now one waits behind another."""
    from localtc.traffic.manager import QUEUE_GAP_M, QUEUE_M, Local, Plane

    m = manager()
    m.atc.runway_in_use = lambda icao: "34R"
    m.routes = lambda cs: Route("RJTT", "RJCC")
    m.on_own(own_at(35.58, 139.80))
    gate = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    m.on_feed([real("07", "ANA7", gate.lat, gate.lon)], "test", NOW)
    for c in [c for c in m.tick(NOW) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=702), NOW)
    plane = m.planes["live:07"]
    t = NOW
    while plane.mode != "taxi_out" or plane.local.stage != "taxi" or plane.local.follow.gs_kt < 10:
        t += 1
        m.on_feed([real("07", "ANA7", gate.lat - 0.0003, gate.lon, gs=4.0, t=t)], "test", t)
        m.tick(t)
        assert t < NOW + 600
    loc = plane.local
    lat, lon, _ = advance(loc.lat, loc.lon, loc.hdg, (QUEUE_M - 5) / 0.5144, 0.0, 1.0)  # stopped just ahead of it
    ahead = Plane("live:99", 9, "FSLTL_A320_ZZZZ", "", callsign="ANA9", object_id=703, mode="taxi_out",
                  local=Local(lat, lon, 20.0, loc.hdg, 0.0, 0.0, True, started=t, runway=("RJTT", "34R"),
                              stage="hold_short"))
    m.planes[ahead.key] = ahead
    m._released = dict.fromkeys((r.name for g in m._geometry.values() if g for r in g.runways), (t + 1e6, ""))  # (no takeoffs meanwhile)  # held there (another just went)
    for k in range(1, 20):  # (it waits REROUTE_AFTER_S stopped before it looks for another way)
        m.on_feed([real("07", "ANA7", gate.lat, gate.lon, gs=4.0, t=t + k)], "test", t + k)
        m.tick(t + k)
    gap = haversine_nm(loc.lat, loc.lon, lat, lon) * 1852
    assert loc.follow.gs_kt == 0.0 and QUEUE_GAP_M - 10 <= gap < QUEUE_M  # stopped in line, a gap behind it
    before = (loc.lat, loc.lon)
    t += 20
    ahead.local.hdg = (loc.hdg + 180) % 360  # one coming the other way isn't one to queue behind ...
    for k in range(2):
        m.on_feed([real("07", "ANA7", gate.lat, gate.lon, gs=4.0, t=t + k)], "test", t + k)
        m.tick(t + k)
    # ... nor one to drive into: it stays where it is (the standoff is then got out of: test_traffic_standoffs.py)
    assert haversine_nm(loc.lat, loc.lon, lat, lon) * 1852 >= haversine_nm(*before, lat, lon) * 1852 - 1


def _parked_at_gate(hex_: str, callsign: str, route: Route):
    m = manager()
    m.atc.runway_in_use = lambda icao: "34R"
    m.routes = lambda cs: route
    m.on_own(own_at(35.58, 139.80))
    gate = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    m.on_feed([real(hex_, callsign, gate.lat, gate.lon)], "test", NOW)
    for c in [c for c in m.tick(NOW) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=710), NOW)
    return m, gate, m.planes[f"live:{hex_}"]


def test_a_position_wandering_at_the_gate_is_not_a_pushback():
    m, gate, plane = _parked_at_gate("08", "ANA8", Route("RJTT", "RJCC"))
    for k in range(1, 120):  # the receivers' few metres and a knot or two at a gate
        m.on_feed([real("08", "ANA8", gate.lat + 0.00004 * (k % 2), gate.lon, gs=3.0, t=NOW + k)], "test", NOW + k)
        m.tick(NOW + k)
    assert plane.mode == "parked"


def test_an_arrival_still_moving_in_isnt_pushed_back():
    m, gate, plane = _parked_at_gate("09", "ANA9", Route("RJCC", "RJTT"))  # it came in here
    for k in range(1, 120):
        m.on_feed([real("09", "ANA9", gate.lat - 0.000005 * k, gate.lon, gs=5.0, t=NOW + k)], "test", NOW + k)
        m.tick(NOW + k)
    assert plane.mode == "parked"


def test_a_turn_is_taken_slower_than_the_straight():
    from localtc.traffic.ground import Follower, _toward

    a = (47.45, -122.30)
    b = _toward(a, 0, 400)
    follower = Follower([a, b, _toward(b, 90, 300), _toward(_toward(b, 90, 300), 90, 10)], gs_kt=15.0, exit_index=-1)
    lat, lon, speeds = *a, []
    while not follower.done and len(speeds) < 300:
        lat, lon, _, gs = follower.step(lat, lon)
        speeds.append(gs)
    assert max(speeds[:20]) >= 14 and min(speeds[20:60]) <= 12  # slowed for the corner, in good time


def test_at_the_holding_point_it_goes_in_its_turn_when_the_real_one_is_slow():
    """Each waited there for its real one to take off: one whose real one was slow held the line behind it (the user
    ten minutes in it). It waits a while, then goes, and the real one isn't made again on the runway after it."""
    from localtc.traffic.manager import HOLD_SHORT_MAX_S, Local, Plane

    m = manager()
    geo = AirportGeometry(RJTT)
    end = geo.end("34R")
    lat, lon = geo.frame.to_latlon(*end.threshold)
    gate = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    plane = Plane("live:08", 8, "FSLTL_A320_ZZZZ", "", callsign="ANA8", object_id=704, mode="taxi_out",
                  local=Local(lat, lon, 20.0, end.heading_true, 0.0, 0.0, True, started=NOW, runway=("RJTT", "34R"),
                              stage="hold_short", stage_t=NOW), runway=("RJTT", "34R"))
    m.planes[plane.key] = plane
    m._released = dict.fromkeys((r.name for g in m._geometry.values() if g for r in g.runways), (0.0, ""))  # (no takeoffs meanwhile)
    m.on_feed([real("08", "ANA8", gate.lat, gate.lon, t=NOW)], "test", NOW)  # the real one still at its gate
    m.tick(NOW + 5)
    assert plane.mode == "taxi_out"  # waits for it a while
    t = NOW + HOLD_SHORT_MAX_S + 1
    m.on_feed([real("08", "ANA8", gate.lat, gate.lon, t=t)], "test", t)
    m.tick(t)
    assert plane.local.stage == "line_up" and m._kept_off.get("live:08", 0.0) > t
    moved = []
    for _ in range(120):  # round a curve onto the centreline: never a slide, nor the nose swinging on the spot
        t += 1.0
        before = (plane.local.lat, plane.local.lon, plane.local.hdg)
        m.tick(t)
        if plane.mode == "departing":
            break
        moved.append((abs(plane.local.hdg - before[2]) % 360, abs(plane.local.lat - before[0]) + abs(plane.local.lon - before[1])))
    assert plane.mode == "departing"
    assert all(step > 0 or swing < 1.0 for swing, step in moved)


def test_one_hanging_in_the_air_is_taken_away():
    """Reported flying at 4,100 ft south of Seattle, in the same place report after report: it stood there eight
    minutes."""
    from localtc.traffic.manager import FROZEN_AIR_S

    m = manager()
    m.on_feed([real("09", "ANA9", 35.40, 139.80, gs=250.0, ground=False, alt=4000.0, track=340.0, t=NOW)], "test", NOW)
    for c in [c for c in m.tick(NOW) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=705), NOW)
    out = []
    for dt in range(5, int(FROZEN_AIR_S) + 15, 5):
        m.on_feed([real("09", "ANA9", 35.40, 139.80, gs=250.0, ground=False, alt=4000.0, track=340.0, t=NOW + dt)], "test", NOW + dt)
        out += m.tick(NOW + dt)
    assert "live:09" not in m.planes and any(isinstance(c, RemoveAiAircraft) for c in out)


def test_an_arrival_reported_moving_is_never_taken_away_for_standing_still():
    """Hundreds of real arrivals were taken away "standing still in the air": judged by what LocalTC had sent, not
    by where they were reported."""
    from localtc.traffic.manager import FROZEN_AIR_S

    m = manager()
    m.on_feed([real("10", "ANA10", 35.40, 139.80, gs=250.0, ground=False, alt=4000.0, track=340.0, t=NOW)], "test", NOW)
    for c in [c for c in m.tick(NOW) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=706), NOW)
    for dt in range(5, int(FROZEN_AIR_S) * 3, 5):
        lat = 35.40 + dt * 0.0006  # about 250 kt north
        m.on_feed([real("10", "ANA10", lat, 139.80, gs=250.0, ground=False, alt=4000.0, track=0.0, t=NOW + dt)], "test", NOW + dt)
        m.tick(NOW + dt)
    assert "live:10" in m.planes


def test_a_line_goes_round_one_that_never_moves():
    """A Delta stood across the taxiway at the end of O'Hare's line held the whole line behind it."""
    from localtc.traffic.manager import QUEUE_M, QUEUE_STUCK_S, QUEUE_WAITING_STUCK_S, Local, Plane

    m = manager()
    m.atc.runway_in_use = lambda icao: "34R"
    m.routes = lambda cs: Route("RJTT", "RJCC")
    m.on_own(own_at(35.58, 139.80))
    gate = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    m.on_feed([real("07", "ANA7", gate.lat, gate.lon)], "test", NOW)
    for c in [c for c in m.tick(NOW) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=702), NOW)
    plane = m.planes["live:07"]
    t = NOW
    while plane.mode != "taxi_out" or plane.local.stage != "taxi" or plane.local.follow.gs_kt < 10:
        t += 1
        m.on_feed([real("07", "ANA7", gate.lat - 0.0003, gate.lon, gs=4.0, t=t)], "test", t)
        m.tick(t)
        assert t < NOW + 600
    loc = plane.local
    lat, lon, _ = advance(loc.lat, loc.lon, loc.hdg, (QUEUE_M - 5) / 0.5144, 0.0, 1.0)
    ahead = Plane("live:99", 9, "FSLTL_A320_ZZZZ", "", callsign="DAL9", object_id=703, mode="taxi_out",
                  local=Local(lat, lon, 20.0, loc.hdg, 0.0, 0.0, True, started=t, runway=("RJTT", "34R"),
                              stage="hold_short"))
    m.planes[ahead.key] = ahead
    m._released = dict.fromkeys((r.name for g in m._geometry.values() if g for r in g.runways), (t + 1e6, ""))  # (no takeoffs meanwhile)
    backwards = []
    for k in range(1, int(QUEUE_WAITING_STUCK_S) + 20):
        m.on_feed([real("07", "ANA7", gate.lat, gate.lon, gs=4.0, t=t + k)], "test", t + k)
        out = m.tick(t + k)
        backwards += [c for c in out if isinstance(c, AiTrack) and c.object_id == 702 and c.gs_kt < -0.1]
        if k in (30, int(QUEUE_STUCK_S) + 10):
            # in line behind it: one waiting its turn at the holding point is a queue, minutes on (Punta Cana's 787 went
            # round the A330 ahead of it after two, into it)
            assert loc.follow.gs_kt == 0.0
    # Stood there far longer than any turn: gone round another way, or (the only way round a U-turn on the taxiway, never
    # taken: "send them on other ways on real taxiways and not an unreasonable U-turn") waiting on in the user's sight,
    # taken away once out of it. Never backed down the taxiway ("you can't just push back like that").
    assert not backwards
    assert "live:07" not in m.planes or loc.follow.gs_kt > 0.0 or loc.standoff_t is not None


def test_taken_over_rolling_out_it_doesnt_go_back_for_where_it_was():
    """The path starts where it was when it was worked out, and it's rolled on a second since: it went back for that point,
    the nose swung right round and the aircraft was driven sideways off the runway."""
    geo = AirportGeometry(RJTT)
    graph = TaxiGraph(geo)
    runway = next(r for r in geo.runways if r.name == "22/04")
    end = next(e for e in runway.ends if e.ident == "04")
    u = (math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true)))
    lat, lon = geo.frame.to_latlon(end.threshold[0] + u[0] * 600, end.threshold[1] + u[1] * 600)
    spot = free_stand(geo, [], 60.1, [], seed="JAL5")
    points, exit_index = taxi_in_path(geo, graph, lat, lon, end.heading_true, spot)
    follower = Follower(points, gs_kt=57.0, exit_index=exit_index, spot=spot, index=1, last_hdg=end.heading_true)
    # (A second on along the runway at 60 knots, as it has by the first step.)
    x, y = geo.xy(lat, lon)
    lat, lon = geo.frame.to_latlon(x + u[0] * 30.9, y + u[1] * 30.9)
    for _ in range(8):
        lat, lon, hdg, gs = follower.step(lat, lon)
        assert abs((hdg - end.heading_true + 180) % 360 - 180) < 10.0, hdg
        assert gs <= 57.0


def test_an_arrival_coming_in_for_another_runway_is_flown_round_to_atcs_and_taxied_in():
    """Haneda landing 34L and 34R: a real one coming in for 22 from the north east is flown round by LocalTC (a
    downwind, a base), lands on the runway ATC gave it and taxies to a stand. Never below 1,000 ft before its final,
    never turning harder than rate one, and never climbing on the way in."""
    calls: list = []
    m = manager(calls)
    m.atc.runway_for = lambda icao, landing, **kw: "34L" if landing else "34R"
    m.atc.runway_in_use = lambda icao: "34R"
    m.on_own(own_at(35.58, 139.80))  # (not standing in its way in)
    geo = AirportGeometry(RJTT)
    end22 = geo.end("22")

    def real_at(t: float) -> Flight:
        nm = max(0.5, 18.0 - (t - NOW) * 210 / 3600)
        u = (math.sin(math.radians(end22.heading_true)), math.cos(math.radians(end22.heading_true)))
        lat, lon = geo.frame.to_latlon(end22.threshold[0] - u[0] * nm * 1852, end22.threshold[1] - u[1] * nm * 1852)
        return replace(real("0a", "ANA22", lat, lon, ground=False, alt=30 + nm * 318, track=end22.heading_true, t=t),
                       gs_kt=210.0, vs_fpm=-1100.0)

    t = NOW
    m.on_feed([real_at(t)], "test", t)
    for c in [c for c in m.tick(t) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=705), t)
    plane = m.planes["live:0a"]
    touched, last = None, None
    for k in range(1, 4800):
        t = NOW + k
        m.on_feed([real_at(t)], "test", t)
        out = m.tick(t)
        loc = plane.local
        if plane.mode == "approach":
            tr = [c for c in out if isinstance(c, AiTrack)]
            if tr and last is not None:
                assert abs(((tr[-1].hdg - last.hdg) + 180) % 360 - 180) <= 3.01
                assert tr[-1].alt_ft <= last.alt_ft + 0.01
                assert tr[-1].alt_ft > 1000 or loc.path == []
            last = tr[-1] if tr else last
        if plane.mode == "landing" and loc.on_ground and touched is None:
            touched = (loc.lat, loc.lon, loc.hdg)
        if plane.mode == "parked":
            break
    assert touched is not None
    runway = geo.runway_at(touched[0], touched[1], 10.0)
    assert runway is not None and geo.end("34L").runway is runway
    assert abs(((touched[2] - geo.end("34L").heading_true) + 180) % 360 - 180) < 15
    assert plane.mode == "parked" and plane.spot is not None
    assert any(c["kind"] == "land" and c["runway"] == "34L" for c in calls)


# --- steered, not slid ---------------------------------------------------------------------------------------------


def _taxi_in(ident: str, seed: str):
    geo = AirportGeometry(RJTT)
    end = geo.end(ident)
    u = (math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true)))
    lat, lon = geo.frame.to_latlon(end.threshold[0] + u[0] * 600, end.threshold[1] + u[1] * 600)
    points, exit_index = taxi_in_path(geo, TaxiGraph(geo), lat, lon, end.heading_true,
                                      free_stand(geo, [], 36.0, [], seed=seed))
    return Follower(points, gs_kt=60.0, exit_index=exit_index, last_hdg=end.heading_true), lat, lon, end


def test_the_traffic_rolls_the_way_its_nose_points_and_keeps_to_the_taxiway():
    """'Turning still looks janky, the plane looks lightweight': the path was followed point by point and the nose
    swung round after it, sliding sideways through every turn. Now it's steered: it goes where its nose points, its
    nose wheel turned gradually, the nose never swinging faster than 15 degrees a second."""
    from localtc.traffic.ground import _along, _bearing, _metres

    for ident, seed in (("04", "ANA1"), ("22", "JAL5"), ("34R", "A")):
        follower, lat, lon, _ = _taxi_in(ident, seed)
        path = list(follower.points)
        for _ in range(3000):
            was = (lat, lon)
            lat, lon, hdg, gs = follower.step(lat, lon)
            if follower.done:
                break
            if _metres(*was, lat, lon) > 1.0:
                moved = _bearing(was, (lat, lon))
                assert abs((moved - hdg + 180) % 360 - 180) < 8.0  # (a second's curve between the two)
            assert abs(follower.turn_dps) <= 15.01 and abs(follower.steer_deg) <= 65.0
            off = min(_metres(lat, lon, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                      for a, b in zip(path, path[1:]) for t in (max(0.0, min(1.0, _along(a, b, (lat, lon)))),))
            assert off < 12.0, (ident, off)
        assert follower.done


def test_an_arrival_never_turns_off_back_the_way_it_came():
    for ident in ("04", "22", "34R", "16L"):
        follower, lat, lon, end = _taxi_in(ident, "A")
        from localtc.traffic.ground import _bearing

        p = follower.points
        out = _bearing(p[1], p[2])
        assert abs((out - end.heading_true + 180) % 360 - 180) <= 100.0, ident


def test_its_way_behind_it_turns_it_round_and_never_drives_off():
    """A vehicle setting off with its way straight behind it drove away from it for ever (a goal dead astern asks
    for no turn at all)."""
    from localtc.traffic.ground import _metres, _toward

    start = (35.55, 139.78)
    behind = _toward(start, 180.0, 60.0)
    on = _toward(behind, 180.0, 60.0)
    follower = Follower([start, behind, on], gs_kt=0.0, exit_index=-1, smooth=False, wheelbase_m=3.5)
    lat, lon = start
    for _ in range(200):
        lat, lon, hdg, gs = follower.step(lat, lon, hdg=0.0)
        assert _metres(lat, lon, *start) < 125.0  # (its way ends 120 m behind where it started)
        if follower.done:
            break
    assert follower.done


def test_held_at_its_line_it_stops_there():
    from localtc.traffic.ground import _metres, _toward

    start = (35.55, 139.78)
    points = [start] + [_toward(start, 90.0, 10.0 * k) for k in range(1, 20)]
    follower = Follower(points, gs_kt=15.0, exit_index=-1, smooth=False, wheelbase_m=3.5, hold_at=8, last_hdg=90.0)
    lat, lon = start
    for _ in range(120):
        lat, lon, hdg, gs = follower.step(lat, lon)
    assert gs == 0.0 and _metres(lat, lon, *points[8]) < 3.0


def test_a_runway_crossing_is_called_before_it_gets_there_not_on_it():
    """ "Finnair 5LA, cross runway 04R": "way too late, already did it". Seen only 40 m ahead of its nose (after a turn,
    at the edge); along its route now: called from up to 200 m, stopped 50 m short if the call hasn't come."""
    from localtc.sim_api.geo import haversine_nm

    calls: list = []
    m = manager(calls)
    m.atc.runway_in_use = lambda icao: "34R"
    geo = m._geo("RJTT")
    taxied = [0.0]
    told_at: list[float] = []

    def call(**kw):
        calls.append(kw)
        if kw["kind"] == "cross":
            told_at.append(taxied[0])
        return ["said"]

    m.atc.call = call
    m.atc.say = lambda cs, kind, icao, rwy: ["said"]
    m.routes = lambda cs: Route("RJTT", "RJCC", "Sapporo")
    m.on_own(own_at(35.58, 139.80))
    gate = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    t = NOW
    m.on_feed([real("05", "ANA5", gate.lat, gate.lon, t=t)], "test", t)
    for c in [c for c in m.tick(t) if isinstance(c, SpawnAiAircraft)]:
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=700), t)
    plane = m.planes["live:05"]
    last, on_at = None, None
    for k in range(1, 2500):
        t = NOW + k
        m.on_feed([real("05", "ANA5", gate.lat - 0.0002, gate.lon, gs=4.0, t=t)], "test", t)
        m.tick(t)
        loc = plane.local
        if loc is None:
            continue
        if last is not None:
            taxied[0] += haversine_nm(*last, loc.lat, loc.lon) * 1852.0
        last = (loc.lat, loc.lon)
        if told_at and on_at is None and loc.stage == "taxi" and geo.runway_at(loc.lat, loc.lon, 0.0) is not None:
            on_at = taxied[0]
        if loc.stage == "hold_short":
            break
    assert told_at and on_at is not None
    assert on_at - told_at[0] >= 60.0  # told well before it, not at its edge
