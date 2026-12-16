"""Today's real departures replayed where the live feed has nobody on the airport's ground (localtc.traffic.replayed):
the detector, OpenSky's list, the gate 45 minutes before the push, the push on time, the real climb-out kept out of
the live traffic and flown again 75 minutes later."""

from test_traffic import APT, NOW, assign, flight, manager, of, own

from localtc.sim_api import SpawnAiAircraft
from localtc.traffic.feed import FlightBook
from localtc.traffic.replayed import (
    DETECT_S,
    LOAD_BEFORE_S,
    REPLAY_S,
    TAXI_S,
    Replays,
    opensky_departures,
)


def ground_mover(hex_="g1"):
    return flight(hex_=hex_, callsign="SWA1", lat=0.005, lon=0.0, ground=True, gs=12.0)


def test_nobody_moving_on_the_ground_for_a_while_turns_it_on_anyone_moving_keeps_it_off():
    from localtc.traffic.replayed import DETECT_EMPTY_S

    standing = {"s1": flight(hex_="s1", callsign="SWA2", lat=0.004, lon=0.0, ground=True, gs=0.0)}
    r = Replays("auto")
    assert not r.at("KTST", 100.0, 0.0, 0.0, standing, True, NOW)
    assert not r.at("KTST", 100.0, 0.0, 0.0, standing, True, NOW + DETECT_S - 1)  # (not yet decided)
    assert r.at("KTST", 100.0, 0.0, 0.0, standing, True, NOW + DETECT_S) and r.active == "KTST"
    empty = Replays("auto")  # nobody on its ground at all: the receivers don't hear it, decided sooner
    assert not empty.at("KTST", 100.0, 0.0, 0.0, {}, True, NOW)
    assert empty.at("KTST", 100.0, 0.0, 0.0, {}, True, NOW + DETECT_EMPTY_S) and DETECT_EMPTY_S < DETECT_S
    busy = Replays("auto")
    busy.at("KTST", 100.0, 0.0, 0.0, {}, True, NOW)
    assert not busy.at("KTST", 100.0, 0.0, 0.0, {"g1": ground_mover()}, True, NOW + 10)
    assert not busy.at("KTST", 100.0, 0.0, 0.0, {}, True, NOW + DETECT_S * 3)  # decided: the live ground's own
    assert Replays("on").at("KTST", 100.0, 0.0, 0.0, {"g1": ground_mover()}, True, NOW)
    assert not Replays("off").at("KTST", 100.0, 0.0, 0.0, {}, True, NOW + DETECT_S * 3)


def test_a_stale_feed_decides_nothing():
    r = Replays("auto")
    assert not r.at("KTST", 100.0, 0.0, 0.0, {}, False, NOW + DETECT_S * 5) and r.watch.on is None


def rows(*flights):
    return [{"icao24": h, "callsign": f"{cs:<8}", "firstSeen": t, "estArrivalAirport": dest} for h, cs, t, dest in flights]


def test_opensky_departures_are_due_at_their_gate_45_minutes_before_their_push():
    r = Replays("on")
    r.at("KTST", 100.0, 0.0, 0.0, {}, True, NOW)
    took_off = NOW - 20 * 60
    assert r.add_opensky(rows(("abc123", "UAL123", took_off, "KDEN"), ("def456", "N172SP", took_off, None),
                              ("aaa111", "DAL9", NOW - 2 * 60, None)), "KTST") == 2  # (a registration's left out)
    d = r.departures["abc123"]
    assert d.push_t == took_off + REPLAY_S - TAXI_S and d.load_t == d.push_t - LOAD_BEFORE_S
    assert [x.callsign for x in r.to_load(NOW)] == ["UAL123"]  # the one just gone: later
    assert r.add_opensky(rows(("abc123", "UAL123", took_off, "KDEN")), "KTST") == 0  # known already


def test_opensky_is_asked_for_today_only_and_not_too_often():
    r = Replays("on")
    r.at("KTST", 100.0, 0.0, 0.0, {}, True, NOW)
    icao, begin, end = r.opensky_due(NOW)
    assert icao == "KTST" and end == int(NOW) and begin >= int(NOW // 86400 * 86400)
    assert r.opensky_due(NOW + 60) is None
    asked = []
    got = opensky_departures("KTST", begin, end, fetch=lambda url, timeout_s: asked.append(url) or [{"icao24": "x"}])
    assert got == [{"icao24": "x"}] and "airport=KTST" in asked[0] and f"begin={begin}" in asked[0]


def test_each_ones_aircraft_and_route_come_from_adsbdb():
    answers = {"aircraft/abc123": {"response": {"aircraft": {"icao_type": "B738", "registration": "N37554"}}},
               "callsign/UAL123": {"response": {"flightroute": {"origin": {"icao_code": "KTST"},
                                                                "destination": {"icao_code": "KDEN", "municipality": "Denver"}}}}}
    book = FlightBook(fetch=lambda url: next(v for k, v in answers.items() if url.endswith(k)))
    r = Replays("on")
    r.add_opensky(rows(("abc123", "UAL123", NOW, None)), "KTST")
    d = r.departures["abc123"]
    book.fill([d])
    assert (d.type, d.registration, d.destination, d.looked) == ("B738", "N37554", "KDEN", True)


def replayed_manager():
    m = manager(replay_departures="on")
    m.on_feed([], "adsb.lol", NOW)
    m.tick(NOW)  # (decided: on)
    assert m.replays.active == "KTST"
    return m


def test_it_stands_at_a_gate_with_its_own_livery_gets_its_clearance_and_pushes_on_time():
    calls = []
    from localtc.traffic.manager import AtcLink

    m = manager(AtcLink(call=lambda **kw: calls.append(kw) or ["said"]), replay_departures="on")
    m.on_feed([], "adsb.lol", NOW)
    m.tick(NOW)
    took_off = NOW - 20 * 60
    m.replays.add_opensky(rows(("abc123", "UAL123", took_off, "KDEN")), "KTST")
    d = m.replays.departures["abc123"]
    d.type, d.registration, d.looked = "B738", "N37554", True
    out = m.tick(NOW + 1)
    (spawn,) = of(SpawnAiAircraft, out)
    assert spawn.title == "FSLTL_FAIB_B738_UAL-United_NC" and spawn.tail == "N37554" and spawn.on_ground
    assert any(abs(spawn.lat - g.lat) < 1e-9 and abs(spawn.lon - g.lon) < 1e-9 for g in APT.parking[:4])
    assign(m, out, NOW + 1)
    plane = m.planes[d.key]
    assert plane.mode == "parked" and plane.callsign == "UAL123" and d.state == "loaded"
    m.on_own(own(t=d.push_t - 300))
    m.tick(d.push_t - 300)  # ten minutes before its push: its clearance, on the radio if anyone listens
    assert any(c["kind"] == "clearance" and c["callsign"] == "UAL123" for c in calls)
    m.tick(d.push_t - 60)
    assert plane.mode == "parked" and not plane.push_due  # still at its gate (an hour past an arrival's stay)
    m.tick(d.push_t)
    assert d.state == "pushed" and (plane.push_due or plane.mode == "taxi_out")


def test_the_real_one_climbing_out_is_kept_for_75_minutes_later_and_flown_on_its_track():
    m = replayed_manager()
    climbing = [flight(hex_="c0ffee", callsign="UAL77", lat=0.0, lon=0.02 + i * 0.01, alt=1200.0 + i * 400,
                       track=90.0, gs=170.0, vs=2000.0, t=NOW + 10 + i * 6) for i in range(4)]
    m.routes = lambda cs: None
    for f in climbing:
        m.on_feed([f], "adsb.lol", f.t)
    assert "c0ffee" not in m.flights  # not shown now: it's the replay's
    d = m.replays.departures["c0ffee"]
    assert d.source == "feed" and len(d.track) == 4 and d.type == "B738"
    assert d.push_t == d.takeoff_t + REPLAY_S - TAXI_S and d.takeoff_t < NOW + 10
    d.state = "pushed"  # (its own push, taxi and takeoff: the traffic's)
    m.planes[d.key] = plane = __import__("localtc.traffic.manager", fromlist=["Plane"]).Plane(
        d.key, 5, "FSLTL_B738_ZZZZ", "", callsign="UAL77", object_id=105, mode="departing")
    later = NOW + 10 + REPLAY_S + 13
    m.tick(later)
    shown = m.flights["~c0ffee"]
    assert shown.t == climbing[2].t + REPLAY_S and shown.alt_ft == climbing[2].alt_ft  # the real one's, 75 min on
    assert m._shown("~c0ffee", later) is not None


def test_leaving_the_airport_ends_it():
    m = replayed_manager()
    m.replays.add_opensky(rows(("abc123", "UAL123", NOW, None)), "KTST")
    m.on_own(own(lat=2.0, on_ground=False, gs=250.0))
    m.tick(NOW + 5)
    assert m.replays.active == "" and not m.replays.departures


def test_one_nobody_could_say_the_type_of_flies_its_airlines_usual():
    from localtc.traffic.models import ModelPicker

    picker = ModelPicker([("FSLTL_CRJ7_SKW_DAL", ""), ("FSLTL_E75L_SKW_UAL", ""), ("FSLTL_E75L_SKW_DAL", ""),
                          ("FSLTL_B738_ZZZZ", "")])
    assert picker.fleet_type("SKW") == "E75L" and picker.fleet_type("XXX") == ""


def test_an_arrival_rolling_out_says_nothing_of_the_departures_one_taxiing_out_does():
    rollout = flight(hex_="r1", callsign="ACA408", lat=0.0, lon=0.0, ground=True, gs=60.0)
    landed = flight(hex_="r2", callsign="RPA4772", lat=0.005, lon=0.0, ground=True, gs=15.0)
    r = Replays("auto")
    r.at("KTST", 100.0, 0.0, 0.0, {}, True, NOW)
    r.at("KTST", 100.0, 0.0, 0.0, {"r1": rollout, "r2": landed}, True, NOW + 10, arriving=lambda f: f.hex == "r2")
    assert r.at("KTST", 100.0, 0.0, 0.0, {}, True, NOW + DETECT_S) and r.active == "KTST"
    m = manager(replay_departures="auto")
    m.on_feed([flight(hex_="r2", callsign="RPA4772", lat=0.05, alt=1500.0, t=NOW - 60)], "adsb.lol", NOW - 60)
    assert m._landed_here(flight(hex_="r2", ground=True, gs=15.0), "KTST")  # heard in the air a minute ago
    assert not m._landed_here(flight(hex_="t9", callsign="ACA1", ground=True, gs=15.0), "KTST")


def test_opensky_track_becomes_positions_every_few_seconds_like_the_feeds():
    from localtc.traffic.replayed import TRACK_STEP_S, Departure, track_flights

    d = Departure("abc123", "UAL123", "KTST", NOW, type="B738")
    path = [[NOW, 0.0, 0.0, 30, 90, True], [NOW + 30, 0.0, 0.02, 30, 90, False], [NOW + 90, 0.0, 0.08, 610, 90, False]]
    flights = track_flights(d, path)
    assert flights[0].on_ground and not flights[-1].on_ground and flights[-1].t == NOW + 90
    assert all(b.t - a.t <= TRACK_STEP_S + 1e-6 for a, b in zip(flights, flights[1:]))
    climbing = [f for f in flights if f.t >= NOW + 30 and not f.on_ground]
    assert 1800 < climbing[0].vs_fpm < 2100 and 200 < climbing[0].gs_kt < 230 and abs(climbing[0].track - 90) < 1
    assert climbing[-1].callsign == "UAL123" and climbing[-1].type == "B738"


def test_a_track_is_asked_for_before_the_push_and_not_again_once_given():
    r = Replays("on")
    r.at("KTST", 100.0, 0.0, 0.0, {}, True, NOW)
    took_off = NOW - 50 * 60
    r.add_opensky(rows(("abc123", "UAL123", took_off, None)), "KTST")
    d = r.departures["abc123"]
    assert r.track_due(d.push_t - 11 * 60) == [] and r.track_due(d.push_t - 9 * 60) == [d]
    assert r.set_track(d, [[took_off, 0.0, 0.0, 30, 90, False], [took_off + 600, 0.0, 0.5, 3000, 90, False]])
    assert d.tracked and r.track_due(d.push_t) == []
    r.tracks_busy_until = d.push_t + 1
    d.tracked = False
    assert r.track_due(d.push_t) == []  # OpenSky busy: none asked


def test_a_replayed_departure_waits_at_the_hold_short_for_its_real_ones_roll():
    from localtc.traffic.manager import HOLD_SHORT_MAX_S, Local, Plane
    from localtc.traffic.replayed import Departure

    m = replayed_manager()
    d = Departure("abc123", "UAL123", "KTST", NOW - REPLAY_S + 120, type="B738", state="pushed")
    d.track = [flight(hex_="abc123", callsign="UAL123", lat=0.0, lon=0.0, ground=False, alt=500.0, vs=2000.0,
                      t=d.takeoff_t)]
    m.replays.departures["abc123"] = d
    plane = Plane(d.key, 7, "FSLTL_B738_ZZZZ", "", callsign="UAL123", object_id=107, mode="taxi_out",
                  flight=flight(hex_="~abc123", ground=True, gs=0.0))
    plane.local = Local(0.0, -0.013, 100.0, 90.0, 0.0, 0.0, True, started=NOW, runway=("KTST", "09"), owned=True,
                        stage="hold_short", stage_t=NOW)
    m.planes[d.key] = plane
    m._taxi_out(plane, NOW + 10)
    assert plane.local.stage == "hold_short"  # its real one hasn't rolled yet (2 min to go)
    m._taxi_out(plane, NOW + HOLD_SHORT_MAX_S + 1)
    assert plane.local.stage != "hold_short" or plane.mode == "departing"  # (as a live one: not held for ever)


def test_away_from_its_gates_it_shows_once_its_flying():
    m = replayed_manager()
    m.replays.add_opensky(rows(("abc123", "UAL123", NOW - REPLAY_S + TAXI_S - 60, None)), "KTST")
    d = m.replays.departures["abc123"]
    d.type, d.looked = "B738", True
    d.track = [flight(hex_="abc123", callsign="UAL123", lat=0.0, lon=0.0, ground=True, gs=140.0, t=d.takeoff_t),
               flight(hex_="abc123", callsign="UAL123", lat=0.0, lon=0.01, alt=600.0, vs=2000.0, t=d.takeoff_t + 20)]
    m.on_own(own(lat=0.05, on_ground=False, gs=200.0))  # just off the ground, 3 nm out
    m.tick(NOW + 1)
    assert d.state == "pushed" and d.key not in m.planes  # no gate: not at the airport's gates now
    m.tick(d.takeoff_t + REPLAY_S + 25)
    assert "~abc123" in m.flights and not m.flights["~abc123"].on_ground  # in the air, as a live one appears


def test_one_pushed_as_soon_as_it_was_loaded_still_gets_its_track():
    r = Replays("on")
    r.at("KTST", 100.0, 0.0, 0.0, {}, True, NOW)
    r.add_opensky(rows(("abc123", "UAL123", NOW - REPLAY_S + TAXI_S - 120, None)), "KTST")
    d = r.departures["abc123"]
    d.state = "pushed"  # (its push time gone by when it was loaded: pushed at once)
    assert r.track_due(NOW) == [d]


def test_half_the_departures_heard_on_the_ground_gets_replays_as_well():
    """Dubai: 2 heard taxiing out, 4 climbing out, and it was taken for the feed's own ground ("for how big this airport
    is, barely any live planes on the ground")."""
    from localtc.traffic.replayed import JUDGE_MAX_S

    r = Replays("auto")
    movers = {f"g{i}": ground_mover(f"g{i}") for i in range(2)}
    climbs = {f"c{i}": flight(hex_=f"c{i}", callsign=f"UAE{i}", lat=0.03, lon=0.0, alt=2000, vs=1500, track=90.0)
              for i in range(4)}
    r.at("KTST", 100.0, 0.0, 0.0, movers, True, NOW)
    assert r.at("KTST", 100.0, 0.0, 0.0, {**movers, **climbs}, True, NOW + JUDGE_MAX_S + 1)
