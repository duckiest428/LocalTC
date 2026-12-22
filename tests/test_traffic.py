"""LocalTC's traffic (localtc.traffic), without the sim or the network: the real flights flown in the sim with their
own airline's model, the gates filled for the hour and kept clear for the user, and the traffic answering to ATC."""

from dataclasses import replace

import msgspec

from localtc.sim_api import (
    AiLights,
    AiObjectAssigned,
    AiTrack,
    Airport,
    OwnshipState,
    ParkingSpot,
    RemoveAiAircraft,
    Runway,
    RunwayEnd,
    SetAiVar,
    SpawnAiAircraft,
    TrafficControlStatus,
    TrafficSnapshot,
    TrafficTarget,
)
from localtc.sim_bridge.motion import Track, advance
from localtc.traffic.feed import Flight, FlightBook, LiveFeed, parse
from localtc.traffic.manager import PARKED_EVERY_S, AtcLink, TrafficManager, TrafficSettings
from localtc.traffic.models import ModelPicker
from localtc.traffic.models import parse as parse_model

MODELS = [("FSLTL_FAIB_B738_UAL-United_NC", ""), ("FSLTL_A20N_ZZZZ", ""), ("FSLTL_B738_ZZZZ", ""),
          ("FSLTL_CRJ7_SKW_DAL", ""), ("FSLTL_B789_ZZZZ", ""), ("FSLTL_A321_OMS_SalamAir-STUB", ""),
          ("FSLTL_FSPXAI_B789_UAL-United_NC", ""), ("FSLTL A321 DAL Delta", ""), ("A320neo V2", ""),
          ("FSLTL_GA_C172_ZZZ", "")]
# A one-runway airport (09/27, 3,000 m, centred on 0,0) with four gates and a GA ramp.
RWY = Runway(lat=0.0, lon=0.0, elev_ft=100.0, heading_true=90.0, length_m=3000.0, width_m=45.0,
             primary=RunwayEnd(number=9), secondary=RunwayEnd(number=27))
GATES = tuple(ParkingSpot(index=i, name=f"GATE A {i + 1}", kind="gate_medium", lat=0.006, lon=-0.004 + i * 0.002,
                          heading_true=180.0, radius_m=22.0) for i in range(4))
RAMP = ParkingSpot(index=4, name="PARKING 1", kind="ramp_ga_small", lat=0.006, lon=0.01, heading_true=180.0, radius_m=8.0)
APT = Airport(icao="KTST", lat=0.0, lon=0.0, elev_ft=100.0, runways=(RWY,), parking=GATES + (RAMP,))
NOW = 1_000_000.0


def own(t=0.0, lat=0.02, lon=0.0, on_ground=True, gs=0.0, zulu_h=14.0, **kw) -> OwnshipState:
    return OwnshipState(t=t, lat=lat, lon=lon, alt_msl_ft=100.0, alt_indicated_ft=100.0, alt_agl_ft=0.0,
                        altimeter_inhg=29.92, altimeter_setting_inhg=29.92, hdg_true=90.0, hdg_mag=90.0, ias_kt=gs,
                        gs_kt=gs, vs_fpm=0.0, on_ground=on_ground, squawk="1200", xpdr_mode="alt", com1_mhz=118.0, com2_mhz=121.5,
                        zulu_s=zulu_h * 3600, **kw)


def flight(hex_="a1", callsign="UAL123", type_="B738", lat=0.05, lon=0.0, alt=3000.0, ground=False, gs=180.0,
           track=180.0, t=NOW, vs=-700.0) -> Flight:
    return Flight(hex=hex_, callsign=callsign, registration="N123UA", type=type_, category="A3", lat=lat, lon=lon,
                  alt_ft=None if ground else alt, on_ground=ground, gs_kt=gs, track=track, vs_fpm=0.0 if ground else vs,
                  squawk="", t=t)


def manager(atc: AtcLink | None = None, **settings) -> TrafficManager:
    m = TrafficManager(TrafficSettings(**{"parked": False, "gates": "none", "live_delay_s": 0.0, **settings}), atc,
                       picker=ModelPicker(MODELS))
    m.on_airport(APT)
    m.on_own(own())
    return m


def assign(m: TrafficManager, out: list, now: float = NOW) -> list:
    """The sim's answers to everything created: object ids 100 up."""
    more = []
    for i, c in enumerate([c for c in out if isinstance(c, SpawnAiAircraft)]):
        more += m.on_assigned(AiObjectAssigned(t=0.0, request_id=c.request_id, object_id=100 + c.request_id), now)
    return more


def of(kind, out):
    return [c for c in out if isinstance(c, kind)]


# --- models, feed, motion --------------------------------------------------------------------------------------------


def test_fsltl_names_are_read_and_the_airlines_own_livery_wins():
    assert parse_model("FSLTL_CRJ7_SKW_DAL").airlines == ("SKW", "DAL")
    assert parse_model("FSLTL A321 DAL Delta").type == "A321"
    assert parse_model("FSLTL_A321_OMS_SalamAir-STUB") is None
    p = ModelPicker(MODELS)
    assert p.pick("B738", "UAL") == ("FSLTL_FAIB_B738_UAL-United_NC", "")
    assert p.pick("B38M", "SWA") == ("FSLTL_B738_ZZZZ", "")  # no Southwest: the unpainted one, never another airline's
    assert p.pick("CRJ9", "SKW") == ("FSLTL_CRJ7_SKW_DAL", "")  # the family's
    assert p.pick("", "", "A3") == ("FSLTL_A20N_ZZZZ", "")  # unknown type: by its size
    assert ModelPicker([("A320neo V2", "")]).pick("A20N", "NKS") == ("A320neo V2", "")  # no FSLTL: the sim's own


def test_the_feed_reads_readsb_answers_and_falls_back():
    data = {"now": NOW * 1000, "ac": [
        {"hex": "abc123", "flight": "UAL123  ", "r": "N1", "t": "B738", "lat": 1.0, "lon": 2.0, "alt_baro": 3000,
         "gs": 200, "track": 90, "baro_rate": -640, "seen_pos": 1.5, "category": "A3"},
        {"hex": "def456", "flight": "", "r": "N2", "lat": 1.0, "lon": 2.0, "alt_baro": "ground", "gs": 0, "seen_pos": 0},
        {"hex": "old", "lat": 1, "lon": 2, "alt_baro": 1000, "seen_pos": 90},  # too old
        {"hex": "nopos", "alt_baro": 1000}]}
    got = parse(data, now=NOW)
    assert [f.hex for f in got] == ["abc123", "def456"]
    assert got[0].airline == "UAL" and got[0].t == NOW - 1.5 and got[0].vs_fpm == -640
    assert got[1].on_ground and got[1].alt_ft is None and got[1].airline == ""
    calls = []

    def fetch(url):
        calls.append(url)
        if "adsb.lol" in url:
            raise OSError("busy")
        return data

    feed = LiveFeed(fetch)
    assert len(feed.around(1.0, 2.0, 40)) == 2 and feed.source == "adsb.fi" and len(calls) == 2


def test_routes_and_types_are_asked_once_and_kept(tmp_path):
    asked = []

    def fetch(url):
        asked.append(url)
        if "callsign" in url:
            return {"response": {"flightroute": {"origin": {"icao_code": "KORD"}, "destination": {"icao_code": "KLAS"}}}}
        return {"response": {"aircraft": {"icao_type": "A321"}}}

    book = FlightBook(tmp_path / "f.json", fetch)
    flights = [flight(), flight(hex_="b2", callsign="N172SP", type_="")]
    book.look_up(flights)
    book.look_up(flights)
    assert book.route("UAL123").destination == "KLAS" and book.type_of("b2") == "A321" and len(asked) == 2
    book.save()
    assert FlightBook(tmp_path / "f.json", fetch).route("UAL123").origin == "KORD"


def test_motion_carries_on_and_eases_a_correction_without_a_jump():
    lat, lon, hdg = advance(0.0, 0.0, 90.0, 360.0, 0.0, 10.0)  # 360 kt east for 10 s: 1 nm
    assert abs(lon * 111_320 - 1852) < 5 and abs(hdg - 90) < 1e-9
    _, _, hdg = advance(0.0, 0.0, 90.0, 200.0, 3.0, 10.0)
    assert abs(hdg - 120.0) < 1e-6
    t = Track(1, 0.0, 0.0, 3000.0, 90.0, 200.0, 0.0, 0.0, False, 0.0, 0.0, t0=0.0, blend_s=0.0)
    before = t.at(4.0)
    # The real one turns out to be 300 m north: shown where it was, then eased over to it.
    new = Track(1, before[0] + 300 / 111_320, before[1], 3000.0, 90.0, 200.0, 0.0, 0.0, False, 0.0, 0.0, t0=4.0, blend_s=5.0)
    t.update(new, 4.0)
    assert abs(t.at(4.0)[0] - before[0]) * 111_320 < 1
    steps = [t.at(4.0 + i * 0.1)[0] * 111_320 for i in range(60)]
    assert max(b - a for a, b in zip(steps, steps[1:])) < 20  # never more than 20 m north in a tenth of a second
    assert abs(steps[-1] - (before[0] * 111_320 + 300)) < 2


# --- the live flights ------------------------------------------------------------------------------------------------


def test_a_real_flight_is_flown_in_the_sim_with_its_model_and_callsign():
    m = manager()
    m.on_feed([flight(alt=2000.0)], "adsb.lol", NOW)
    out = m.tick(NOW)
    spawn = of(SpawnAiAircraft, out)[0]
    assert spawn.title == "FSLTL_FAIB_B738_UAL-United_NC" and not spawn.on_ground and spawn.kind == "parked"
    out = assign(m, out)
    # Who it is, for ATC: its airline as it's said ("United", as the sim's own traffic has it), not "UAL"
    assert [c.text for c in of(SetAiVar, out) if c.text] == ["UAL123", "United", "123"]
    numbers = [(c.name, c.value) for c in of(SetAiVar, out) if not c.text]
    assert ("GEAR HANDLE POSITION", 1.0) in numbers  # its gear too (low, coming in)
    squawk = next(v for n, v in numbers if n == "TRANSPONDER CODE:1")  # and a code of its own, the same every time
    assert all(c in "01234567" for c in f"{int(squawk):04x}") and f"{int(squawk):04x}"[0] not in "07"
    track = of(AiTrack, out)[0]
    assert not track.on_ground and track.gs_kt == 180 and abs(track.hdg - 180) < 1e-9
    assert of(AiLights, out)[0].gear_down and of(AiLights, out)[0].landing  # low, on the way in
    # Five seconds on, the next position: moved on from there.
    m.on_feed([flight(lat=0.046, alt=1900.0, t=NOW + 5)], "adsb.lol", NOW + 5)
    out = m.tick(NOW + 5)
    assert of(AiTrack, out) and abs(of(AiTrack, out)[0].lat - 0.046) < 1e-6


def test_its_transponder_squawks_the_real_flights_code_and_1200_for_a_registration():
    m = manager()
    real = flight(alt=2000.0)
    m.on_feed([replace(real, squawk="4512")], "adsb.lol", NOW)
    out = assign(m, m.tick(NOW))
    assert ("TRANSPONDER CODE:1", float(0x4512)) in [(c.name, c.value) for c in of(SetAiVar, out)]
    plane = next(iter(m.planes.values()))
    assert m._squawk_for(replace(plane, callsign="N172SP", key="parked:KTST:1")) == "1200"


def test_one_out_of_the_area_or_lost_is_taken_away():
    m = manager(radius_nm=10)
    m.on_feed([flight()], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    m.on_feed([flight(lat=0.5, t=NOW + 5)], "adsb.lol", NOW + 5)  # 30 nm away
    assert of(RemoveAiAircraft, m.tick(NOW + 5))


def test_one_at_a_gate_stands_on_the_sims_spot_and_its_transponder_off_leaves_it_parked():
    m = manager()
    m.on_feed([flight(lat=0.00605, lon=-0.00402, ground=True, gs=0.0)], "adsb.lol", NOW)
    out = m.tick(NOW)
    spawn = of(SpawnAiAircraft, out)[0]
    assert (spawn.lat, spawn.lon, spawn.heading) == (GATES[0].lat, GATES[0].lon, 180.0)
    assign(m, out)
    out = m.tick(NOW + 60.0)  # nothing heard from it for a minute: switched off at its gate
    assert not of(RemoveAiAircraft, out)
    plane = next(iter(m.planes.values()))
    assert plane.mode == "parked"


# --- parked aircraft -------------------------------------------------------------------------------------------------


def parked(m: TrafficManager, now: float = NOW) -> list[SpawnAiAircraft]:
    out = []
    for i in range(5):
        out += m.tick(now + i * PARKED_EVERY_S)  # (one made each time)
    return of(SpawnAiAircraft, out)


def test_the_gates_fill_by_the_hour_and_the_users_gate_stays_clear():
    night = manager(parked=True, gates="auto")
    night.on_own(own(zulu_h=3.0))  # 03:00 here (longitude 0): everyone's home
    day = manager(parked=True, gates="auto")
    day.on_own(own(zulu_h=15.0))
    assert night.occupancy(APT, 0) > day.occupancy(APT, 0)
    gate = GATES[2]
    m = manager(AtcLink(reserved=lambda: [(gate.lat, gate.lon)]), parked=True, gates="auto")
    m.on_own(own(zulu_h=3.0))
    spawns = parked(m)
    assert spawns and all((s.lat, s.lon) != (gate.lat, gate.lon) for s in spawns)
    assert all("GA_C172" in s.title for s in spawns if (s.lat, s.lon) == (RAMP.lat, RAMP.lon))  # GA on the GA ramp


def test_a_parked_one_on_the_gate_atc_gives_the_user_is_taken_away():
    reserved: list = []
    m = manager(AtcLink(reserved=lambda: reserved), parked=True, gates="auto")
    m.on_own(own(zulu_h=3.0))
    out = []
    for i in range(5):
        tick = m.tick(NOW + i)
        out += tick + assign(m, tick, NOW + i)
    taken = next(p for p in m.planes.values() if p.object_id is not None)
    reserved.append(m._spot_latlon(taken.spot))  # ATC gives the user that gate
    out = m.tick(NOW + 10)
    assert RemoveAiAircraft(object_id=taken.object_id) in out and taken.key not in m.planes


def test_beside_a_network_only_the_parked_ones_and_one_makes_room_for_its_pilots():
    """Airports on VATSIM stand empty: the gates filled, nothing of LocalTC's moving, and a pilot of the network
    taxiing onto a stand finds it free."""
    m = manager(parked=True, gates="fixed", max_gates=4, parked_fill="fixed", static_only=True, beside_network=True,
                ground_vehicles=True, replay_departures="on")
    m.on_feed([flight(), flight("b2", "UAL9", lat=0.0, lon=0.004, ground=True, gs=12.0)], "adsb.lol", NOW)
    out = []
    for i in range(12):
        tick = m.tick(NOW + i * PARKED_EVERY_S)
        out += tick + assign(m, tick, NOW + i * PARKED_EVERY_S)
    spawned = of(SpawnAiAircraft, out)
    assert len(spawned) >= 3 and all(p.mode == "parked" and not p.callsign for p in m.planes.values())
    plane = next(p for p in m.planes.values() if p.object_id is not None and p.spot[1] < 4)
    lat, lon = m._spot_latlon(plane.spot)
    passing = TrafficTarget(object_id=9001, atc_id="BAW1", airline="", flight_number="", atc_model="A320", lat=lat - 0.0006,
                            lon=lon, alt_ft=100.0, hdg_true=90.0, gs_kt=12.0, on_ground=True)
    later = NOW + 100
    m.on_snapshot(TrafficSnapshot(t=1.0, targets=(passing,)))
    assert not of(RemoveAiAircraft, m.tick(later))  # taxiing past behind it
    m.on_snapshot(TrafficSnapshot(t=2.0, targets=(msgspec.structs.replace(passing, hdg_true=0.0),)))
    assert RemoveAiAircraft(object_id=plane.object_id) in m.tick(later + 1)  # turning onto it
    m.on_snapshot(TrafficSnapshot(t=3.0, targets=()))
    again = [c for i in range(20) for c in of(SpawnAiAircraft, m.tick(later + 2 + i))]
    assert all((c.lat, c.lon) != (lat, lon) for c in again)  # and not put back
    assert m.status(later).note == ""


def test_what_flies_beside_a_network_changes_in_flight():
    m = manager(parked=True, gates="fixed", max_gates=4, parked_fill="fixed")
    m.on_feed([flight()], "adsb.lol", NOW)
    assign(m, m.tick(NOW + 1), NOW + 1)
    ids = {p.object_id for p in m.planes.values() if p.object_id is not None}
    assert ids and {c.object_id for c in of(RemoveAiAircraft, m.set_scope(True, static_only=True, beside_network=True))} == ids
    m.tick(NOW + 2)
    assert m.on and m.planes and all(not p.live for p in m.planes.values())
    assert m.set_scope(True, static_only=True, beside_network=True) == [] and m.planes  # the same again: nothing touched


def test_a_real_departure_coming_to_life_at_a_gate_replaces_the_one_parked_there():
    m = manager(parked=True, gates="auto")
    m.on_own(own(zulu_h=3.0))
    for i in range(5):
        tick = m.tick(NOW + i)
        assign(m, tick, NOW + i)
    at = next(p for p in m.planes.values() if not p.live and p.object_id is not None)
    lat, lon = m._spot_latlon(at.spot)
    m.on_feed([flight(lat=lat + 0.00005, lon=lon, ground=True, gs=0.0, t=NOW + 6)], "adsb.lol", NOW + 6)
    out = m.tick(NOW + 6)
    assert RemoveAiAircraft(object_id=at.object_id) in out and of(SpawnAiAircraft, out)


# --- ATC -------------------------------------------------------------------------------------------------------------


class Atc:
    def __init__(self):
        self.runway = None
        self.said = []

    def link(self) -> AtcLink:
        return AtcLink(user_runway=lambda: self.runway, say=lambda cs, kind, icao, rwy: self.said.append((cs, kind, rwy))
                       or ["said"])


def test_an_arrival_on_short_final_goes_around_when_the_user_is_on_the_runway():
    atc = Atc()
    m = manager(atc.link())
    # 2 nm out on final for 09 (west of the threshold, heading east), 700 ft up.
    thr_lon = -1500 / 111_320
    m.on_feed([flight(lat=0.0, lon=thr_lon - 2 * 1852 / 111_320, alt=700, track=90.0)], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    atc.runway = ("KTST", "09", "on")  # the user lined up on 09
    m.tick(NOW + 1)
    plane = next(iter(m.planes.values()))
    assert plane.mode == "go_around" and atc.said == [("UAL123", "go_around", "09")]
    out = []
    for i in range(30):
        out += m.tick(NOW + 2 + i)
    tracks = of(AiTrack, out)
    assert tracks[-1].alt_ft > tracks[0].alt_ft + 500 and not tracks[-1].on_ground  # climbing away


class RunwayAtc(Atc):
    """ATC with an ATIS: landing and departing ``runway`` (the test's), and the calls it makes to the traffic."""

    def __init__(self, runway="09"):
        super().__init__()
        self.landing = runway
        self.calls = []

    def link(self) -> AtcLink:
        link = super().link()
        link.runway_for = lambda icao, landing, **kw: self.landing
        link.runway_in_use = lambda icao: self.landing
        link.call = lambda **kw: self.calls.append((kw["callsign"], kw["kind"], kw["runway"])) or ["said"]
        return link


def _fly(m, real_at, start, seconds, until=None):
    """``seconds`` of ticks, the real one reported where ``real_at(t)`` has it (None: not heard)."""
    out = []
    for k in range(seconds):
        t = start + k
        f = real_at(t)
        m.on_feed([f] if f is not None else [], "adsb.lol", t)
        out += m.tick(t)
        if until is not None and until():
            break
    return out


def test_an_arrival_lands_on_the_runway_atc_gives_it_not_the_real_ones():
    """The live data is where it roughly is and who it is: the real one landing on 27, ATC's ATIS landing on 09,
    it's flown round by LocalTC and lands on 09 (an Air Transat came down on 06L with only 06R in use)."""
    atc = RunwayAtc("09")
    m = manager(atc.link())
    # 15 nm east, coming in for 27 (heading west), 5,000 ft and descending.
    def real_at(t):
        nm = max(0.0, 15.0 - (t - NOW) * 200 / 3600)
        return flight(lat=0.0, lon=(1500 + nm * 1852) / 111_320, alt=100 + nm * 318, track=270.0, gs=200, vs=-1000, t=t)
    m.on_feed([real_at(NOW)], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    plane = m.planes["live:a1"]
    seen, touched = set(), []

    def watch():
        seen.add(plane.mode)
        loc = plane.local
        if loc is not None and loc.on_ground and plane.mode == "landing" and not touched:
            touched.append((loc.hdg, loc.lat, loc.lon))
        return plane.mode == "parked" or bool(touched)

    _fly(m, real_at, NOW + 1, 1500, until=watch)
    assert "approach" in seen and touched, (seen, plane.mode)
    hdg, lat, lon = touched[0]
    assert abs(((hdg - 90.0) + 180) % 360 - 180) < 15  # down on 09, landing east
    assert abs(lat) < 0.001 and abs(lon) < 0.02  # on the runway
    assert ("UAL123", "land", "09") in atc.calls


def test_two_arrivals_for_one_runway_are_spaced_on_its_final():
    from dataclasses import replace

    atc = RunwayAtc("09")
    m = manager(atc.link())
    # Both straight in for 09 from the west, a mile apart (the real ones were for two parallels).
    def two(t):
        out = []
        for hex_, cs, start_nm in (("a1", "UAL1", 14.0), ("a2", "UAL2", 15.0)):
            nm = max(1.0, start_nm - (t - NOW) * 200 / 3600)
            out.append(replace(flight(hex_=hex_, callsign=cs, lat=0.0, lon=-(1500 + nm * 1852) / 111_320,
                                      alt=100 + nm * 318, track=90.0, gs=200, vs=-1000, t=t), registration=f"N{hex_}"))
        return out
    m.on_feed(two(NOW), "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    down = {}
    for k in range(1, 1500):
        t = NOW + k
        m.on_feed(two(t), "adsb.lol", t)
        m.tick(t)
        for p in m.planes.values():
            if p.local is not None and p.local.on_ground and p.mode == "landing":
                down.setdefault(p.callsign, t)
        if len(down) == 2:
            break
    assert len(down) == 2, down
    assert abs(down["UAL1"] - down["UAL2"]) >= 60  # a turn round for one of them: not landing on top of each other


def test_a_departure_taxies_to_atcs_runway_and_joins_the_real_ones_track_after():
    from localtc.atc_core.airport.geometry import AirportGeometry
    from localtc.traffic.manager import Local, Plane

    atc = RunwayAtc("09")
    m = manager(atc.link())
    geo = AirportGeometry(APT)
    real = flight(lat=0.0, lon=0.005, ground=True, gs=40, track=270.0)  # rolling on 27 for real
    m.flights["a1"] = real
    plane = Plane("live:a1", 9, "FSLTL_B738_ZZZZ", "", callsign="UAL123", object_id=109, flight=real, spot=("KTST", 0))
    assert m._departure_end(plane, geo).ident == "09"
    # Off 09 and up (east), the real one 6 nm west of the field going west at 6,000 ft: flown round to it.
    plane.mode, plane.runway = "departing", ("KTST", "09")
    plane.local = Local(0.0, 0.03, 2200.0, 90.0, 220.0, 2000.0, False, target_alt=5100.0, target_kt=250.0,
                        accel=2.5, started=NOW)
    m.planes[plane.key] = plane
    def west(t):
        return flight(lat=0.0, lon=-(6 + (t - NOW) * 250 / 3600) / 60, alt=6000 + (t - NOW) * 10, track=270.0, gs=250,
                      vs=600, t=t)
    m.on_feed([west(NOW)], "adsb.lol", NOW)
    _fly(m, west, NOW, 900, until=lambda: plane.mode == "live")
    assert plane.mode == "live" and plane.departed  # alongside it: the live data again


def test_a_departure_waits_for_one_of_localtcs_arrivals_close_in():
    from localtc.atc_core.airport.geometry import AirportGeometry
    from localtc.traffic.manager import Local, Plane

    m = manager(RunwayAtc("09").link())
    geo = AirportGeometry(APT)
    end = geo.end("09")
    arrival = Plane("live:b1", 8, "FSLTL_B738_ZZZZ", "", callsign="DAL1", object_id=108, mode="landing",
                    local=Local(0.0, -(1500 + 3 * 1852) / 111_320, 1050.0, 90.0, 140.0, -700.0, False,
                                runway=("KTST", "09"), owned=True))
    m.planes[arrival.key] = arrival
    assert m._arrival_close(geo, end)
    arrival.local.lon = -(1500 + 9 * 1852) / 111_320
    assert not m._arrival_close(geo, end)




def test_an_arrival_gone_quiet_on_final_is_landed_and_kept_on_the_ground_when_heard_again():
    m = manager()
    thr_lon = -1500 / 111_320
    m.on_feed([flight(lat=0.0, lon=thr_lon - 4 * 1852 / 111_320, alt=1400, track=90.0, gs=150)], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    out = []
    for i in range(1, 140):  # nothing heard from it any more (the others still are: the feed is working)
        m.on_feed([flight(hex_="far", lat=1.2 + i * 0.001, lon=1.2, t=NOW + i)], "adsb.lol", NOW + i)
        out += m.tick(NOW + i)
    plane = m.planes["live:a1"]
    assert plane.mode == "landing" and plane.local.on_ground  # down on 09, not hanging in the air
    assert not of(RemoveAiAircraft, out)
    m.on_feed([flight(lat=0.0, lon=0.005, ground=True, gs=20, track=90.0, t=NOW + 141)], "adsb.lol", NOW + 141)
    m.tick(NOW + 141)
    assert plane.mode == "landing"  # heard again on the ground: still LocalTC's (the ground is), not jumped to it


# --- on and off ------------------------------------------------------------------------------------------------------


def test_switched_off_everything_of_localtcs_goes_and_the_sims_own_traffic_is_noticed():
    m = manager(parked=True, gates="auto")
    m.on_own(own(zulu_h=3.0))
    m.on_feed([flight()], "adsb.lol", NOW)
    for i in range(5):
        assign(m, m.tick(NOW + i), NOW + i)
    ours = {p.object_id for p in m.planes.values() if p.object_id is not None}
    m.on_snapshot(TrafficSnapshot(t=0.0, targets=tuple(
        TrafficTarget(object_id=9000 + i, lat=0.1, lon=0.1, alt_ft=5000, hdg_true=0, gs_kt=250, on_ground=False)
        for i in range(4))))
    status = m.status(NOW)
    assert isinstance(status, TrafficControlStatus) and status.native == 4 and "MSFS's own traffic" in status.note
    out = m.set_on(False)
    assert {c.object_id for c in of(RemoveAiAircraft, out)} == ours and not m.planes
    assert m.tick(NOW + 10) == []


def test_a_source_out_of_answers_is_left_alone_for_as_long_as_it_says():
    """adsb.lol gives 500 a day. Out after two and a half hours, it was asked again every 90 seconds till midnight."""
    import urllib.error

    asked, clock = [], [0.0]

    def fetch(url):
        asked.append(url.split("/")[2])
        if "adsb.lol" in url:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {"x-ratelimit-reset": "7145"}, None)
        return {"ac": []}

    feed = LiveFeed(fetch, clock=lambda: clock[0])
    for k in range(800):
        clock[0] = k * 8.0
        assert feed.around(1.0, 2.0, 40) == []
    assert asked.count("api.adsb.lol") == 1 and asked.count("opendata.adsb.fi") == 800
    clock[0] = 7200.0
    feed.around(1.0, 2.0, 40)
    assert asked[-1] == "api.adsb.lol"


def test_both_sources_flights_are_shown_and_the_allowance_lasts_the_day(monkeypatch):
    """Each hears some the other doesn't: together, never one or the other. And a day of it takes less than adsb.lol gives."""
    from localtc.traffic import feed as module

    clock, left = [0.0], [500]

    def fetch(url):
        lol = "adsb.lol" in url
        if lol:
            left[0] -= 1
            module._QUOTA["api.adsb.lol"] = left[0], 86400.0 - clock[0]
        return {"ac": [{"hex": "both", "lat": 1.0, "lon": 2.0, "alt_baro": 3000, "seen_pos": 9 if lol else 1},
                       {"hex": "lol1" if lol else "fi1", "lat": 1.0, "lon": 2.0, "alt_baro": 3000, "seen_pos": 1}]}

    monkeypatch.setattr(module, "_QUOTA", {})
    feed = LiveFeed(fetch, clock=lambda: clock[0])
    assert {f.hex for f in feed.around(1.0, 2.0, 40)} == {"both", "lol1", "fi1"} and feed.source == "adsb.fi + adsb.lol"
    after_gate = None
    while clock[0] < 86000.0:
        clock[0] += 8.0
        at_airport = clock[0] < 5400.0 or clock[0] > 80000.0  # an hour and a half at the gate, a long cruise, the way in
        feed.around(1.0, 2.0, 40, eager=at_airport)
        after_gate = left[0] if after_gate is None and not at_airport else after_gate
    assert after_gate < 350  # asked often while it counts ...
    assert left[0] > 0  # ... and never out of it


def test_the_sims_own_parked_aircraft_are_noticed():
    m = manager()
    m.on_snapshot(TrafficSnapshot(t=0.0, targets=tuple(
        TrafficTarget(object_id=9000 + i, lat=0.006, lon=0.0, alt_ft=100, hdg_true=0, gs_kt=0, on_ground=True)
        for i in range(8))))
    assert "parked aircraft" in m.status(NOW).note






def test_a_new_position_is_eased_in_slowly_never_jumped_to():
    m = manager()
    m.on_feed([flight(lat=0.1, t=NOW)], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    # The next report puts it 200 m further on than it was carried to: eased over long enough to look natural.
    ahead = 180 * 1852 / 3600 * 6 + 200
    m.on_feed([flight(lat=0.1 - ahead / 111_320, t=NOW + 6)], "adsb.lol", NOW + 6)
    track = of(AiTrack, m.tick(NOW + 6))[-1]
    assert track.blend_s >= 15


def test_the_feed_times_positions_by_the_sources_clock(monkeypatch):
    import localtc.traffic.feed as feed_module

    now = 1_791_600_000.0  # (a real clock: the sources send milliseconds)
    monkeypatch.setattr(feed_module.time, "time", lambda: now)
    data = {"now": (now - 4) * 1000, "ac": [{"hex": "abc", "lat": 1.0, "lon": 2.0, "alt_baro": 3000, "seen_pos": 1.0}]}
    assert parse(data)[0].t == now - 5  # kept 4 s by the source before it was sent: that much older
    assert parse({**data, "now": (now - 4000) * 1000})[0].t == now - 1  # a clock far off: this PC's


def test_the_gates_get_the_airlines_that_fly_there_and_a_few_models():
    from collections import Counter

    from localtc.traffic.airlines import weights
    from localtc.traffic.feed import Route

    assert max(weights("LPPT", Counter(), Counter()).items(), key=lambda kv: kv[1])[0] == "TAP"  # its hub
    assert set(weights("LFMN", Counter(), Counter())) == {"AFR"}  # nothing known: the country's
    live = weights("KLAX", Counter({"QFA": 10}), Counter())
    assert live["UAL"] > 0 and live["QFA"] > 0  # what flies there today, and its based airlines

    models = [(f"FSLTL_B738_{a}-X", "") for a in ("UAL", "DAL", "AAL", "SWA", "ASA", "JBU", "FFT", "NKS", "SCX", "QFA",
                                                  "BAW", "AFR")]
    gates = tuple(ParkingSpot(index=i, name=f"GATE B {i}", kind="gate_medium", lat=0.006 + (i // 10) * 0.001,
                              lon=-0.02 + (i % 10) * 0.002, heading_true=180.0, radius_m=22.0) for i in range(40))
    m = TrafficManager(TrafficSettings(parked=False, gates="auto", max_gates=40), picker=ModelPicker(models),
                       routes=lambda cs: Route("KTST", "KXYZ") if cs.startswith("QFA") else None)
    m.on_airport(Airport(icao="KTST", lat=0.0, lon=0.0, elev_ft=100.0, runways=(RWY,), parking=gates))
    m.on_own(own(zulu_h=8.0))  # and a few live flights out of here
    m.on_feed([flight(hex_=f"q{i}", callsign=f"QFA{i + 1}", lat=0.3) for i in range(5)], "adsb.lol", NOW)
    m.tick(NOW)
    parked = [p for p in m.planes.values() if p.mode == "parked"]
    assert parked and len({p.title for p in parked}) <= 10  # drawn with a few models over and over
    assert any("QFA" in p.title for p in parked)  # the airline that flies here today


def test_tower_tells_the_real_flights_on_its_frequency():
    """Holding one short raised (a slot given as text), and the traffic stopped for the rest of the flight."""
    from pathlib import Path

    import msgspec

    from localtc.airports import load_airport_dir
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from localtc.replay import Recording
    from localtc.sim_api import AirportData, RadioChatter

    fixtures = Path(__file__).parent / "fixtures"
    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7, unscripted=False))
    for airport in load_airport_dir(fixtures / "airports"):
        engine.handle(AirportData(t=0.0, airport=airport))
    own_ = next(e for e in Recording(fixtures / "ifr_kpae_kbfi").events() if isinstance(e, OwnshipState))
    tower = engine.facility("tower")
    engine.handle(msgspec.structs.replace(own_, com1_mhz=tower.mhz))
    for i, kind in enumerate(("hold_short", "takeoff", "go_around")):  # each once the last has been said
        lines = engine.traffic_call("UAL531", kind, tower.airport, "16R", own_.t + 1 + 60 * i)
        assert [c.speaker for c in lines if isinstance(c, RadioChatter)][:1] == ["atc"], kind


def test_a_turn_is_rolled_into_and_out_of_with_the_nose_along_the_path():
    """Turning on the heading alone, wings level then a sudden bank, looked robotic."""
    track = Track(1, 0.0, 0.0, 5000.0, 0.0, 250.0, 0.0, 3.0, False, 2.0, 0.0, 0.0, 0.0)  # rate one, right
    banks, hdgs = [], []
    for i in range(1, 121):
        _, _, _, hdg, _, bank = track.at(i * 0.1)
        banks.append(bank)
        hdgs.append(hdg)
    assert banks[0] < 1.0  # not snapped to the bank ...
    assert all(b - a <= 5.0 * 0.1 + 1e-6 for a, b in zip(banks, banks[1:]))  # ... rolled in at a few degrees a second
    assert 15.0 < banks[-1] <= 25.0  # to the bank a rate one turn at 250 kt takes
    assert all(0 <= (b - a) % 360 < 1.0 for a, b in zip(hdgs, hdgs[1:]))  # the nose swinging steadily, the way it turns




def test_on_the_ground_it_isnt_carried_on_far_past_its_last_report():
    lat0 = 0.003
    track = Track(1, lat0, 0.0, 100.0, 0.0, 15.0, 0.0, 0.0, True, 0.0, 0.0, 0.0, 0.0)
    lat, *_ = track.at(60.0)
    assert (lat - lat0) * 111_320 < 15 * 1852 / 3600 * 8 + 1  # 8 s at most, not a minute


def test_no_aircraft_are_parked_while_the_user_is_flying():
    """At FL390 they were parked at the fields below, and Paris's 36 came on final: only on the ground, slowed down."""
    m = manager(parked=True, gates="auto")
    m.on_own(own(zulu_h=3.0, on_ground=False, gs=250.0))
    assert not parked(m)
    m.on_own(own(zulu_h=3.0, on_ground=True, gs=90.0))  # the landing roll
    assert not parked(m)
    m.on_own(own(zulu_h=3.0, on_ground=True, gs=15.0))
    spawns = parked(m)
    assert spawns and len(spawns) <= 5  # one a second


# --- shown 30 s behind, the controllers' calls --------------------------------------------------------------------


def test_a_live_one_is_shown_thirty_seconds_behind_between_two_positions():
    m = manager(live_delay_s=30.0)
    m.on_feed([flight(lat=0.05, t=NOW)], "adsb.lol", NOW)
    assert not of(SpawnAiAircraft, m.tick(NOW + 10))  # not heard for 30 s yet: not made
    m.on_feed([flight(lat=0.04, t=NOW + 20)], "adsb.lol", NOW + 20)
    spawn = of(SpawnAiAircraft, m.tick(NOW + 40))[0]
    assert abs(spawn.lat - 0.045) < 1e-6  # half way between the two, where it was ten seconds after the first






def test_an_arrival_stays_on_its_stand_three_quarters_of_an_hour():
    m = manager()
    gate = GATES[0]
    m.on_feed([flight(lat=gate.lat, lon=gate.lon, ground=True, gs=0.0)], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    for k in range(1, 200, 10):
        m.tick(NOW + k)  # its transponder off: no more reports
    plane = next(iter(m.planes.values()))
    assert plane.mode == "parked"
    assert not of(RemoveAiAircraft, m.tick(NOW + 40 * 60))
    assert of(RemoveAiAircraft, m.tick(NOW + 50 * 60))




def test_ground_and_delivery_talk_to_the_real_flights_and_hold_short_says_why():
    from pathlib import Path

    import msgspec

    from localtc.airports import load_airport_dir
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from localtc.replay import Recording
    from localtc.sim_api import AirportData, RadioChatter

    fixtures = Path(__file__).parent / "fixtures"
    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7, unscripted=False))
    for airport in load_airport_dir(fixtures / "airports"):
        engine.handle(AirportData(t=0.0, airport=airport))
    own_ = next(e for e in Recording(fixtures / "ifr_kpae_kbfi").events() if isinstance(e, OwnshipState))
    ground = engine.facility("ground")
    engine.handle(msgspec.structs.replace(own_, com1_mhz=ground.mhz))
    lines = engine.traffic_call("UAL531", "pushback", ground.airport, "", own_.t + 1)
    exchange = lines + engine._later  # each said in its turn: the rest come as the one before is heard
    assert [c.speaker for c in exchange] == ["pilot", "atc", "pilot"]  # they ask first, most of the time
    assert exchange[0].text == "Boeing Ground, United 531, request pushback." and "tail" in exchange[1].text
    assert lines == exchange[:1] and all(b.t > a.t for a, b in zip(exchange, exchange[1:]))
    released = engine.handle(msgspec.structs.replace(own_, com1_mhz=ground.mhz, t=exchange[1].t))
    assert [e.text for e in released if isinstance(e, RadioChatter)] == [exchange[1].text]
    engine._later.clear()
    assert not engine.traffic_call("UAL531", "land", ground.airport, "16R", own_.t + 1)  # tower's, not ground's
    tower = engine.facility("tower")
    engine.handle(msgspec.structs.replace(own_, com1_mhz=tower.mhz, t=own_.t + 60))
    atc = engine.traffic_call("UAL532", "hold_short", tower.airport, "16R", own_.t + 61)[0]  # (its readback to come)
    assert "traffic departing" in atc.text  # the user's on the ground: departing, not landing


def test_the_chatter_leaves_localtcs_own_aircraft_to_the_traffic():
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from localtc.sim_api import TrafficTarget

    engine = AtcEngine(EngineConfig(destination="KBFI", callsign="N172LT"))
    target = TrafficTarget(object_id=42, atc_id="UAL1", lat=0.0, lon=0.0, alt_ft=100.0, hdg_true=0.0, gs_kt=0.0,
                           on_ground=True)
    engine.managed_traffic = {42}
    facility = type("F", (), {"controller": "ground"})()
    assert engine._doing(target, None, facility) is None


def test_a_taxiing_one_shown_ahead_of_the_real_one_waits_never_reverses():
    """The reports lag: one shown 40 m further down the taxiway than the next report says slows down and lets the real
    one catch up; eased back along the taxiway it drove backwards."""
    t = Track(1, 0.0, 0.0, 100.0, 90.0, 15.0, 0.0, 0.0, True, 0.0, 0.0, t0=0.0, blend_s=0.0)
    before = t.position(4.0)
    new = Track(1, before[0], before[1] - 40 / 111_320, 100.0, 90.0, 15.0, 0.0, 0.0, True, 0.0, 0.0, t0=4.0, blend_s=5.0)
    t.update(new, 4.0)
    east = [t.position(4.0 + i * 0.5)[1] * 111_320 for i in range(30)]
    assert all(b >= a - 0.01 for a, b in zip(east, east[1:]))  # never west, the way it came
    assert t.gs_kt < 15.0


def test_a_stale_record_resent_doesnt_hold_an_airliner_in_the_sky():
    """A source sending a moving aircraft's last position again with a new time: not a report (it held AAL1138 at
    7,000 ft for 11 minutes, then dived it to where the real one was)."""
    m = manager()
    m.on_feed([flight(t=NOW)], "adsb.fi", NOW)
    m.on_feed([flight(t=NOW + 5)], "adsb.fi", NOW + 5)
    assert m.flights["a1"].t == NOW
    m.on_feed([flight(t=NOW + 10, lat=0.049)], "adsb.fi", NOW + 10)
    assert m.flights["a1"].t == NOW + 10


def test_taking_off_between_two_reports_climbs_from_the_runway():
    m = manager()
    a = flight(t=NOW, ground=True, gs=140.0)
    b = flight(t=NOW + 10, alt=1200.0, gs=170.0, vs=2500.0)
    early, late = m._lift(a, b, 0.01, a), m._lift(a, b, 0.6, b)
    assert early.on_ground and not late.on_ground and late.alt_ft < 1000


def test_a_flight_taken_away_and_made_again_isnt_cleared_twice():
    m = manager()
    m.on_feed([flight(t=NOW)], "adsb.lol", NOW)
    m.tick(NOW)
    plane = next(iter(m.planes.values()))
    plane.said.add("taxi_out")
    m._remove(plane)
    m._create_live(flight(t=NOW + 5), None, NOW + 5)
    assert "taxi_out" in m.planes["live:a1"].said


def test_the_feed_down_isnt_an_arrival_out_of_sight():
    """No source answering: every flight goes quiet at once. None of them is "landed by LocalTC" for it."""
    m = manager()
    thr_lon = -1500 / 111_320
    m.on_feed([flight(lat=0.0, lon=thr_lon - 4 * 1852 / 111_320, alt=1400, track=90.0, gs=150)], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    for i in range(1, 40):
        m.on_feed(None, "", NOW + i)
        m.tick(NOW + i)
    assert all(p.mode != "landing" for p in m.planes.values())


def test_the_traffic_waits_while_atc_is_answering_the_pilot_or_owed_a_readback():
    """O'Hare: "request taxi" heard, and while the model worded the answer another flight was given its taxi; ATC's
    taxi to the pilot, then two other flights' before the pilot's readback. Not now (a go-around can't wait)."""
    from pathlib import Path

    import msgspec

    from localtc.airports import load_airport_dir
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from localtc.atc_core.readback.interpreter import PendingReadback
    from localtc.replay import Recording
    from localtc.sim_api import AirportData

    fixtures = Path(__file__).parent / "fixtures"
    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7, unscripted=False))
    for airport in load_airport_dir(fixtures / "airports"):
        engine.handle(AirportData(t=0.0, airport=airport))
    own_ = next(e for e in Recording(fixtures / "ifr_kpae_kbfi").events() if isinstance(e, OwnshipState))
    tower = engine.facility("tower")
    engine.handle(msgspec.structs.replace(own_, com1_mhz=tower.mhz))
    t = own_.t + 100
    engine.state.comms.last_pilot_t = t - 3  # the pilot just spoke: being answered
    assert not engine.traffic_call("UAL531", "takeoff", tower.airport, "16R", t)
    engine.state.comms.last_pilot_t = t - 60
    engine.state.pending = PendingReadback("ground.taxi_to_gate", "tower", {}, (), ("taxi_route",), issued_t=t - 40)
    assert not engine.traffic_call("UAL531", "takeoff", tower.airport, "16R", t)  # the pilot's readback first
    assert engine.traffic_call("UAL532", "go_around", tower.airport, "16R", t)


def test_the_same_aircraft_is_never_shown_twice_the_one_flying_kept():
    """Real aircraft at the gates came without an account (the receivers hear them on the ground in the US): one of
    them is also a flight in the air, or heard under two codes. The one flying stays, the one on the ground goes."""
    m = manager()
    m.on_feed([flight(hex_="a1", alt=2000.0), flight(hex_="b2", ground=True, gs=0.0, lat=0.006, lon=-0.004)],
              "adsb.lol", NOW)
    out = m.tick(NOW)
    removed = of(RemoveAiAircraft, assign(m, out) + m.tick(NOW + 1))
    assert len(removed) == 1 and set(m.planes) == {"live:a1"}  # the one flying; the other taken away once made
    # Both on the ground: the first one shown stays
    m = manager()
    m.on_feed([flight(hex_="c3", ground=True, gs=0.0, lat=0.006, lon=-0.002)], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    m.on_feed([flight(hex_="c3", ground=True, gs=0.0, lat=0.006, lon=-0.002),
               flight(hex_="d4", ground=True, gs=0.0, lat=0.006, lon=0.002)], "adsb.lol", NOW + 2)
    assign(m, m.tick(NOW + 2), NOW + 2)
    m.tick(NOW + 3)
    assert set(m.planes) == {"live:c3"}


def test_a_transponder_sending_no_callsign_has_none():
    from localtc.traffic.feed import parse

    [flight] = parse({"ac": [{"hex": "abc123", "flight": "@@@@@@@@", "lat": 40.0, "lon": -3.0, "alt_baro": "ground"}]}, 0.0)
    assert flight.callsign == ""


def _flight(i, lat, *, alt=None, vs=0.0, gs=0.0, ground=False):
    return Flight(f"{i:06x}", f"AAL{i}", "", "A320", "A3", lat, 0.0, alt, ground, gs, 0.0, vs, "", 0.0)


def test_on_the_ground_the_airports_own_come_first_and_the_arrivals_keep_a_share():
    """At a busy airport the nearest were all on the ground: 29 of 30 at Phoenix, with 53 descending further out; then
    "when on the ground priority of live traffic is from the ground feed ... so that departures aren't lacking"."""
    m = TrafficManager(TrafficSettings(max_live=40))
    m.own = own()
    ground = [(0.1, _flight(i, 0.02, ground=True)) for i in range(60)]
    down = [(20.0 + i / 10, _flight(100 + i, 0.4, alt=9000.0, vs=-900.0, gs=250.0)) for i in range(50)]
    up = [(10.0 + i / 10, _flight(200 + i, 0.3, alt=7000.0, vs=1500.0, gs=220.0)) for i in range(40)]
    far = (30.0, _flight(300, 0.5, ground=True))
    chosen = m._choose(ground + down + up + [far])
    kinds = [k for _, _, k in chosen]
    assert len(chosen) == 40 and kinds.count("gate") >= 20 and kinds.count("departure") >= 12 and kinds.count("arrival") >= 5
    assert far[1].hex not in {f.hex for _, f, _ in chosen}  # on the ground too far off to see


def test_a_trainer_going_round_isnt_an_arrival():
    """At Phoenix 97 of the 122 "coming in" were light aircraft, nearer than the airliners."""
    import dataclasses

    m = TrafficManager(TrafficSettings(max_live=20))
    m.own = own()
    trainers = [(5.0 + i / 10, dataclasses.replace(_flight(i, 0.1, alt=2500.0, vs=-400.0, gs=100.0), category="A1")) for i in range(40)]
    airliners = [(30.0 + i / 10, _flight(100 + i, 0.5, alt=9000.0, vs=-900.0, gs=250.0)) for i in range(9)]
    chosen = m._choose(trainers + airliners)
    assert {f.hex for _, f, k in chosen if k == "arrival"} == {f.hex for _, f in airliners}
    assert len(m._choose(trainers)) == 20  # with no airliners about, they still fly


def test_the_share_follows_where_the_user_is():
    import msgspec

    m = TrafficManager(TrafficSettings(max_live=20))
    ground = [(0.1, _flight(i, 0.02, ground=True)) for i in range(30)]
    level = [(10.0 + i / 10, _flight(100 + i, 0.2, alt=35000.0, gs=450.0)) for i in range(30)]
    m.own = own()
    assert [k for _, _, k in m._choose(ground + level)].count("gate") >= 8
    m.own = msgspec.structs.replace(own(on_ground=False), alt_agl_ft=35000.0)
    assert {k for _, _, k in m._choose(ground + level)} == {"other"}  # the gates can't be seen from up there


def test_the_number_follows_the_frame_rate():
    m = TrafficManager(TrafficSettings())
    m.on = True
    now = 0.0
    assert m.live_limit == 75

    def run(fps, seconds):
        nonlocal now
        for _ in range(int(seconds / 5)):
            now += 5.0
            m.on_frame_rate(fps, now)

    run(10.0, 100.0)
    assert m.live_limit == 75  # the sim still loading what it was just given
    run(10.0, 1000.0)
    assert m.live_limit == 75  # struggling: "cut the static aircraft. Not the live ones"
    run(22.0, 60.0)
    was = m.live_limit
    run(22.0, 120.0)
    assert m.live_limit > was  # 22 is all this sim gives: frames to spare, by its own best
    run(60.0, 5000.0)
    assert m.live_limit == 120  # the most


def test_a_dip_while_boarding_doesnt_empty_the_airport_for_good():
    """Dubai: a sim that gives 28 at its best, down to 8 for some minutes as the boarding started, then 22 for an hour.
    Cut to 20 real and 10 parked by the dip, and never given any back (35 was asked for): "this seems so deserted"."""
    m, now = TrafficManager(TrafficSettings()), 0.0
    m.on = True
    for fps, seconds in ((27.0, 400.0), (9.0, 240.0), (22.0, 900.0)):
        for _ in range(int(seconds / 5)):
            now += 5.0
            m.on_frame_rate(fps, now)
    assert m.live_limit >= 75


def test_realistic_is_auto_and_its_old_number_goes():
    from localtc.config import _migrate

    assert _migrate({"traffic": {"parked_fill": "realistic", "max_parked": 60}}) == {"traffic": {"parked_fill": "auto"}}
    assert _migrate({"traffic": {"parked_fill": "fixed", "max_parked": 40}})["traffic"]["max_parked"] == 40
    assert _migrate({"traffic": {"max_live": 40, "radius_nm": 40.0}}) == {"traffic": {}}
    assert _migrate({"traffic": {"mix": "gates", "ground_nm": 3.0, "taxiing_out": 2, "enabled": True}}) == {"traffic": {"enabled": True}}


def test_a_quiet_share_goes_to_the_others():
    m = TrafficManager(TrafficSettings(max_live=10))
    m.own = own()
    assert len(m._choose([(0.1, _flight(i, 0.02, ground=True)) for i in range(20)])) == 10


def test_gear_that_should_be_down_and_isnt_is_told_again():
    from types import SimpleNamespace

    from localtc.sim_api import AiLights, SetAiVar, TrafficSnapshot, TrafficTarget
    from localtc.traffic.manager import TrafficManager

    plane = SimpleNamespace(object_id=7, lights=(True, False, True, True, False, True, False), gear_told_t=-1e9, gear_tries=0, callsign="JBU672", title="A320")
    manager = SimpleNamespace(by_object={7: plane}, _gear_again=[])

    def target(gear, on_ground=True):
        return TrafficTarget(object_id=7, lat=0.0, lon=0.0, alt_ft=0.0, hdg_true=0.0, gs_kt=10.0, on_ground=on_ground, gear=gear)

    TrafficManager._gear_seen(manager, TrafficSnapshot(t=10.0, targets=(target(1.0),)))
    assert not manager._gear_again
    TrafficManager._gear_seen(manager, TrafficSnapshot(t=11.0, targets=(target(0.0),)))
    assert manager._gear_again == [plane]
    out = TrafficManager._gear_commands(manager)
    assert any(isinstance(o, AiLights) and o.gear_down for o in out) and any(isinstance(o, SetAiVar) and o.value == 1.0 for o in out)
    TrafficManager._gear_seen(manager, TrafficSnapshot(t=12.0, targets=(target(0.0),)))
    assert not manager._gear_again  # not every snapshot
    plane.lights = (False, False, False, True, True, True, False)
    TrafficManager._gear_seen(manager, TrafficSnapshot(t=30.0, targets=(target(0.0, on_ground=False),)))
    assert not manager._gear_again  # up, climbing away: meant to be
    TrafficManager._gear_seen(manager, TrafficSnapshot(t=40.0, targets=(target(0.0),)))
    assert manager._gear_again == [plane]  # on the ground it's down, whatever it was last told
    manager._gear_again.clear()
    for k in range(10):  # not told for ever: four times in all
        TrafficManager._gear_seen(manager, TrafficSnapshot(t=50.0 + 6 * k, targets=(target(0.0),)))
    assert len(manager._gear_again) == 2 and plane.gear_tries == 4
    passive = SimpleNamespace(object_id=7, lights=plane.lights, gear_told_t=-1e9, gear_tries=0, callsign="",
                              title="Asobo PassiveAircraft Phenom 100")
    manager = SimpleNamespace(by_object={7: passive}, _gear_again=[])
    TrafficManager._gear_seen(manager, TrafficSnapshot(t=10.0, targets=(target(0.0),)))
    assert not manager._gear_again  # (the sim's passive models have no gear to set)


def test_taxiing_out_past_a_parked_user_it_doesnt_wait_forever():
    """A Horizon jet stood 25 minutes beside the user's gate, holding up the line: a user standing at a stand beside
    its way isn't in it; one standing on it is (it waits behind them, ATC's decision, never driven through them)."""
    from localtc.atc_core.ground_priority import Mover, Pilot, assess
    from localtc.sim_api.geo import advance

    start = (32.7330, -117.1900)
    ahead = [advance(*start, 270.0, 100.0 / 1852 * 3600, 0.0, 1.0)[:2], advance(*start, 270.0, 200.0 / 1852 * 3600, 0.0, 1.0)[:2]]
    mover = Mover(1, "QXE1", "E75L", *start, 270.0, 15.0, tuple(ahead), span_m=26.0)
    beside = Pilot(start[0] + 80 / 111_320, start[1] - 0.0005, 90.0, 0.0)
    assert assess(beside, mover) is None
    on_it = Pilot(ahead[0][0], ahead[0][1], 270.0, 0.0)
    assert assess(on_it, mover)[0] == "traffic_follows"


def test_an_urgent_call_straight_after_the_users_is_break_break_and_waits_for_no_readback():
    """Cleared for takeoff, and a go-around for the one on final: "break break", at once, the pilot's readback of the
    first not waited for. The rest of the flow the pilot gets, the traffic gets too: "contact ground" off the runway,
    "contact departure" once up."""
    from pathlib import Path

    import msgspec

    from localtc.airports import load_airport_dir
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from localtc.atc_core.readback.interpreter import PendingReadback
    from localtc.replay import Recording
    from localtc.sim_api import AirportData, RadioChatter

    fixtures = Path(__file__).parent / "fixtures"
    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7, unscripted=False))
    for airport in load_airport_dir(fixtures / "airports"):
        engine.handle(AirportData(t=0.0, airport=airport))
    own_ = next(e for e in Recording(fixtures / "ifr_kpae_kbfi").events() if isinstance(e, OwnshipState))
    tower = engine.facility("tower")
    engine.handle(msgspec.structs.replace(own_, com1_mhz=tower.mhz))
    t = own_.t + 1
    engine.state.comms.last_atc_t = t - 3
    engine.state.pending = PendingReadback(instruction_id="tower.takeoff", controller="tower", expected={"runway": "16R"},
                                           required=("runway",), issued_t=t - 3)
    engine._radio_busy_until = t + 5  # ATC's own words to the pilot still going out
    lines = [c for c in engine.traffic_call("UAL531", "go_around", tower.airport, "16R", t) if isinstance(c, RadioChatter)]
    assert lines and lines[0].text.startswith("Break, break. United 531, go around"), lines
    assert engine.state.pending is None
    engine._later.clear()
    engine._radio_busy_until = 0.0
    engine.state.comms.last_atc_t = t - 600
    vacate = engine.traffic_call("UAL532", "vacate", tower.airport, "16R", t + 120)
    assert vacate and "contact" in vacate[-1].text and "Ground" in " ".join(c.text for c in vacate + engine._later)


def test_a_real_flight_flying_on_top_of_the_user_is_taken_out_of_the_way():
    """JetBlue 1903 flew San Juan's final a tenth of a mile from the user, level with it, to the runway."""
    import msgspec

    atc = Atc()
    m = manager(atc.link())
    m.on_own(msgspec.structs.replace(own(), lat=0.3, on_ground=False, alt_msl_ft=3000.0, alt_indicated_ft=3000.0, alt_agl_ft=2900.0,
                     gs_kt=180.0))
    m.on_feed([flight(lat=0.301, lon=0.0, alt=3100, track=180.0)], "adsb.lol", NOW)
    out = []
    for i in range(3):
        out += m.tick(NOW + i)
        assign(m, out, NOW + i)
    assert not [p for p in m.planes.values() if p.mode == "live" and p.object_id is not None]
    assert of(RemoveAiAircraft, out)


def test_a_cruise_lost_to_the_feed_flies_on_along_its_track():
    """Over the sea the receivers are few: a flight at FL390 gone from the feed is carried on (Air Canada Rouge vanished
    between Florida and San Juan), for a while; one low down is still let go."""
    from localtc.traffic.manager import RECKON_MAX_S

    m = manager()
    high = flight(hex_="b1", callsign="ROU1845", alt=39000.0, gs=460.0, track=90.0, vs=0.0)
    low = flight(hex_="b2", callsign="UAL9", alt=3000.0, gs=200.0, track=90.0, vs=0.0)
    m.on_feed([high, low], "adsb.lol", NOW)
    m.on_feed([], "adsb.lol", NOW + 300)
    carried = m.flights["b1"]
    assert carried.t == NOW + 300 and carried.lon > high.lon + 0.5  # 38 miles on, east
    assert "b2" not in m.flights
    m.on_feed([], "adsb.lol", NOW + RECKON_MAX_S + 200)
    assert "b1" not in m.flights or m.flights["b1"].t < NOW + RECKON_MAX_S + 200


def _gates_and_ramps(**settings) -> TrafficManager:
    spots = tuple(ParkingSpot(index=i, name=f"GATE B {i}", kind="gate_medium", lat=0.006 + (i // 10) * 0.001,
                              lon=-0.02 + (i % 10) * 0.002, heading_true=180.0, radius_m=22.0) for i in range(40))
    spots += tuple(ParkingSpot(index=40 + i, name=f"REMOTE {i}", kind="ramp_ga_large", lat=-0.006,
                               lon=-0.02 + i * 0.002, heading_true=0.0, radius_m=25.0) for i in range(20))
    m = TrafficManager(TrafficSettings(**settings), picker=ModelPicker(MODELS))
    m.on_airport(Airport(icao="KTST", lat=0.0, lon=0.0, elev_ft=100.0, runways=(RWY,), parking=spots))
    m.on_own(own(zulu_h=2.0))  # the quiet night: the busiest the gates are
    m.tick(NOW)
    return m


def _parked_at(m: TrafficManager, gate: bool) -> int:
    return sum(1 for p in m.planes.values() if p.mode == "parked" and (p.spot[1] < 40) == gate)


def test_the_gates_have_their_own_fill_and_limit():
    m = _gates_and_ramps(parked=False, gates="auto", max_gates=80)
    assert 0 < _parked_at(m, gate=True) <= 30  # never every gate: a quarter of the 40 free at least
    assert _parked_at(m, gate=False) == 0  # the ramps off
    m = _gates_and_ramps(parked=False, gates="fixed", max_gates=20)
    assert _parked_at(m, gate=True) == 20
    m = _gates_and_ramps(max_parked=30, parked_fill="fixed", gates="fixed", max_gates=12)
    assert (_parked_at(m, gate=True), _parked_at(m, gate=False)) == (12, 18)  # the gates' own limit, the rest the ramps'
    # The first "Up to" is every one of them, the ramps' and the gates' together: Kennedy had 30 on its ramps and 30 at its
    # gates with 30 chosen ("are you sure the 'up to' static aircraft is actually applying??")
    m = _gates_and_ramps(max_parked=5, parked_fill="fixed", gates="fixed", max_gates=12)
    assert _parked_at(m, gate=True) + _parked_at(m, gate=False) == 5 and _parked_at(m, gate=True) >= 1
    m = _gates_and_ramps(max_parked=5, gates="none")
    assert _parked_at(m, gate=True) == 0


def test_the_old_gates_switch_is_the_gates_fill():
    from localtc.config import _migrate

    assert _migrate({"traffic": {"fill_gates": True}}) == {"traffic": {"gates": "auto"}}
    assert _migrate({"traffic": {"fill_gates": False}}) == {"traffic": {}}


def test_the_old_jetways_switch_is_dropped_from_a_saved_file():
    from localtc.config import _migrate

    assert _migrate({"traffic": {"ai_jetways": True, "gates": "auto"}}) == {"traffic": {"gates": "auto"}}


def test_another_flights_clearance_goes_as_the_pilots_does():
    """Madrid: Air China asked delivery and was cleared at once, its readback never answered, and its readback shown
    as said ("one four right"). As the pilot's own: stand by, the clearance, the readback (in figures), then "readback
    correct" and on to ground."""
    from localtc.airports import load_airport_dir
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from pathlib import Path

    import msgspec

    from localtc.replay import Recording
    from localtc.sim_api import AirportData, OwnshipState

    fixtures = Path(__file__).parent / "fixtures"
    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7, unscripted=False))
    for airport in load_airport_dir(fixtures / "airports"):
        engine.handle(AirportData(t=0.0, airport=airport))
    own_ = next(e for e in Recording(fixtures / "ifr_kpae_kbfi").events() if isinstance(e, OwnshipState))
    from dataclasses import replace as changed

    # (Boeing Field's ground gives clearances on its own frequency: a delivery of its own here, as Madrid has)
    engine.facilities = [changed(f, station="Boeing Delivery", mhz=121.75) if f.controller == "clearance" else f
                         for f in engine.facilities]
    delivery = engine.facility("clearance")
    engine.handle(msgspec.structs.replace(own_, com1_mhz=delivery.mhz))
    engine.state.comms.tuned = delivery
    lines = engine.traffic_call("UAL531", "clearance", delivery.airport, "16R", own_.t + 1, destination="Denver")
    exchange = lines + engine._later
    assert [c.speaker for c in exchange] == ["pilot", "atc", "atc", "pilot", "atc"], [c.text for c in exchange]
    assert "stand by" in exchange[1].text.lower() and "cleared to Denver" in exchange[2].text
    assert "readback correct" in exchange[4].text.lower() or "that's correct" in exchange[4].text.lower()
    readback = exchange[3]
    assert "8,000" in readback.text and "125.1" in readback.text and "eight thousand" in readback.spoken
    assert all(b.t > a.t for a, b in zip(exchange, exchange[1:]))


# --- jetways ([traffic] jetways, MSFS 2024) --------------------------------------------------------------------------


def _parked_by_sim(m, object_id, spot, *, by_sim=True, off_m=6.0):
    """The sim's answer: where its ATC parked one (a few metres off the stand's point, as it does)."""
    from localtc.sim_api import AiParkedBySim

    return m.on_parked_by_sim(AiParkedBySim(t=0.0, request_id=0, object_id=object_id, lat=spot.lat - off_m / 111_320,
                                            lon=spot.lon, hdg=spot.heading_true, by_sim=by_sim), NOW)


def _gate_filled(**settings):
    m = manager(parked=False, gates="fixed", max_gates=1, parked_fill="fixed", max_parked=0, jetways=True, **settings)
    m.on_own(own(zulu_h=3.0))
    out = []
    for i in range(3):
        tick = m.tick(NOW + i * PARKED_EVERY_S)
        out += tick + assign(m, tick, NOW + i * PARKED_EVERY_S)
    return m, out


def test_with_jetways_the_gates_airliners_are_parked_by_the_sims_atc_on_the_stand_it_picks():
    m, out = _gate_filled()
    [spawn] = [s for s in of(SpawnAiAircraft, out) if s.kind == "parked_atc"]
    assert spawn.airport == "KTST"
    plane = next(p for p in m.planes.values() if p.jetway)
    assert not of(AiTrack, out)  # never moved: where the sim puts it is where its jetway comes
    other = next(g for g in GATES if (APT.icao, g.index) != plane.spot)
    more = _parked_by_sim(m, plane.object_id, other)
    assert plane.located and plane.spot == (APT.icao, other.index) and not of(AiTrack, more)
    assert plane.sim_at[0] == other.lat - 6.0 / 111_320
    track = m._track(plane, NOW + 10)
    assert of(AiTrack, track)[0].lat == plane.sim_at[0]  # held where the sim put it, not on the stand's point


def test_one_the_sim_parks_where_it_cant_stay_is_held_while_it_is_asked_again():
    """The sim's ATC counts its own aircraft alone: it put three in a row on Phoenix's A26, where one of LocalTC's stood.
    The one it put there is held while it's asked again (the stand then counts as taken), and goes once it's done."""
    from localtc.traffic.manager import JETWAY_TRIES

    m, _ = _gate_filled()
    plane = next(p for p in m.planes.values() if p.jetway)
    first = plane.object_id
    m.on_own(own(lat=GATES[0].lat, lon=GATES[0].lon, zulu_h=3.0))  # the user standing at Gate A1
    out = _parked_by_sim(m, first, GATES[0])
    [again] = of(SpawnAiAircraft, out)
    assert again.kind == "parked_atc" and not of(RemoveAiAircraft, out) and plane.held == [first]
    out = m.on_assigned(AiObjectAssigned(t=0.0, request_id=again.request_id, object_id=501), NOW)
    out = _parked_by_sim(m, 501, GATES[2])
    assert RemoveAiAircraft(object_id=first) in out and plane.spot == (APT.icao, 2) and plane.jetway and not plane.held


def test_one_the_sim_never_parks_where_it_can_stay_isnt_made_at_a_gate_without_its_jetway():
    from localtc.traffic.manager import JETWAY_TRIES

    m, _ = _gate_filled()
    plane = next(p for p in m.planes.values() if p.jetway)
    m.on_own(own(lat=GATES[0].lat, lon=GATES[0].lon, zulu_h=3.0))
    made, out = [plane.object_id], _parked_by_sim(m, plane.object_id, GATES[0])
    for i in range(JETWAY_TRIES):
        [again] = of(SpawnAiAircraft, out)
        m.on_assigned(AiObjectAssigned(t=0.0, request_id=again.request_id, object_id=600 + i), NOW)
        made.append(600 + i)
        out = _parked_by_sim(m, 600 + i, GATES[0])
    assert sorted(c.object_id for c in of(RemoveAiAircraft, out)) == sorted(made)
    assert not of(SpawnAiAircraft, out) and plane.key not in m.planes  # a filler: not made there at all


def test_an_airliner_flying_under_its_registration_gets_a_jetway_too():
    from localtc.traffic.manager import Plane

    m = manager(jetways=True)
    f = replace(flight(callsign="N9001F", ground=True, gs=0.0), registration="N9001F")
    plane = Plane("live:a1", 1, "FSLTL_B738_ZZZZ", "", callsign="N9001F", flight=f)
    assert m._wants_jetway(plane, "KTST", 0)
    jet = Plane("live:a2", 2, "Asobo PassiveAircraft Phenom 100", "", flight=replace(f, type="E50P"))
    assert not m._wants_jetway(jet, "KTST", 0)


def test_the_sim_silent_or_msfs_2020_and_it_is_placed_by_localtc():
    m = manager(parked=False, gates="fixed", max_gates=1, parked_fill="fixed", max_parked=0, jetways=True)
    m.on_own(own(zulu_h=3.0))
    first = m.tick(NOW) + m.tick(NOW + PARKED_EVERY_S)
    assert [s.kind for s in of(SpawnAiAircraft, first)] == ["parked_atc"]  # never answered
    [plane] = [p for p in m.planes.values() if p.jetway]
    m.on_assigned(AiObjectAssigned(t=0.0, request_id=first[-1].request_id, object_id=444), NOW + 1)
    assert RemoveAiAircraft(object_id=444) in m.tick(NOW + 30) and plane.key not in m.planes  # (a filler: not made)
    m, _ = _gate_filled()
    plane = next(p for p in m.planes.values() if p.jetway)
    out = _parked_by_sim(m, plane.object_id, GATES[plane.spot[1]], by_sim=False)
    assert not plane.jetway and of(AiTrack, out)


def test_without_jetways_the_gates_are_filled_as_before():
    m = manager(parked=False, gates="fixed", max_gates=1, parked_fill="fixed", max_parked=0)
    m.on_own(own(zulu_h=3.0))
    assert [s.kind for s in of(SpawnAiAircraft, m.tick(NOW) + m.tick(NOW + PARKED_EVERY_S))] == ["parked"]


def test_a_departures_jetway_goes_back_before_its_push():
    """Pushed with its jetway on, the jetway stays "attached" 30 m away: LocalTC's own copy is made beside it, the sim's
    taken away (its jetway goes home), and the push waits for the jetway."""
    from localtc.traffic.manager import JETWAY_OFF_S, TWIN_LOAD_S

    m, _ = _gate_filled()
    plane = next(p for p in m.planes.values() if p.jetway)
    _parked_by_sim(m, plane.object_id, GATES[plane.spot[1]])
    sims = plane.object_id
    [copy] = of(SpawnAiAircraft, m._jetway_back(plane, NOW))
    assert copy.kind == "parked" and copy.lat == plane.sim_at[0]
    m.on_assigned(AiObjectAssigned(t=0.0, request_id=copy.request_id, object_id=999), NOW + 1)
    assert m._jetway_back(plane, NOW + 2) == []  # (loading)
    out = m._jetway_back(plane, NOW + 1 + TWIN_LOAD_S)
    assert RemoveAiAircraft(object_id=sims) in out and plane.object_id == 999 and not plane.jetway
    assert m._jetway_back(plane, NOW + 2 + TWIN_LOAD_S) == []  # the jetway going home
    assert m._jetway_back(plane, NOW + 2 + TWIN_LOAD_S + JETWAY_OFF_S) is None  # pushes


def test_an_arrival_landed_near_the_user_gets_a_copy_parked_by_the_sim_and_taxies_to_its_stand():
    """At KPHX an ATC-parked A321 moved 70 m back and driven in at 5 kt had its jetway on 30 s after it stopped: the
    arrival's copy is asked of the sim's ATC at touchdown, shown with it, and takes its place; it taxies to that stand."""
    from localtc.traffic.manager import TWIN_LOAD_S, Local

    m = manager(jetways=True)
    m.on_feed([flight(lat=0.0, lon=0.01, alt=200, gs=140)], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    plane = m.planes["live:a1"]
    plane.mode = "landing"
    plane.local = Local(0.0, 0.01, 100.0, 90.0, 120.0, 0.0, True, runway=("KTST", "09"), owned=True)
    m._ask_jetway_in(plane, m._geo("KTST"), NOW)
    [ask] = [s for s in of(SpawnAiAircraft, m._pending) if s.kind == "parked_atc"]
    assert ask.airport == "KTST"
    m.on_assigned(AiObjectAssigned(t=0.0, request_id=ask.request_id, object_id=777), NOW + 1)
    out = _parked_by_sim(m, 777, GATES[2])
    [teleport] = of(AiTrack, out)
    assert teleport.object_id == 777 and teleport.blend_s == 0.0 and abs(teleport.lon - plane.sent[1]) < 1e-9
    assert plane.twin_stand == 2 and (GATES[2].lat, GATES[2].lon) in m._taken("KTST")
    mirrored = m._mirrored([AiTrack(object_id=plane.object_id, lat=0.0, lon=0.011)])
    assert [c.object_id for c in mirrored] == [plane.object_id, 777]  # the two shown as one
    assert mirrored[0].sunk_ft == 0.0 and mirrored[1].sunk_ft > 100 and teleport.sunk_ft > 100  # ... the copy out of sight
    first = plane.object_id
    assert m._twins_due(NOW + 2 + TWIN_LOAD_S) == []  # not at 120 knots, one seen beside the other ("a duplicate Swiss")
    plane.local.gs_kt = 20.0
    out = m._twins_due(NOW + 2 + TWIN_LOAD_S)
    assert out == [RemoveAiAircraft(object_id=first)] and plane.object_id == 777 and plane.jetway
    assert m.by_object[777] is plane and first not in m.by_object
    # Its stand still kept for it once the copy's taken its place (AAL1872 went to B20 with A23's jetway waiting)
    assert plane.jetway_stand == 2 and (GATES[2].lat, GATES[2].lon) in m._taken("KTST")


def test_an_arrivals_copy_the_sim_parks_on_the_users_gate_is_taken_away():
    from localtc.traffic.manager import Local

    m = manager(jetways=True)
    m.on_feed([flight(lat=0.0, lon=0.01, alt=200, gs=140)], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    plane = m.planes["live:a1"]
    plane.mode = "landing"
    plane.local = Local(0.0, 0.01, 100.0, 90.0, 120.0, 0.0, True, runway=("KTST", "09"), owned=True)
    m._ask_jetway_in(plane, m._geo("KTST"), NOW)
    [ask] = [s for s in of(SpawnAiAircraft, m._pending) if s.kind == "parked_atc"]
    m.on_assigned(AiObjectAssigned(t=0.0, request_id=ask.request_id, object_id=777), NOW + 1)
    m.atc.reserved = lambda: [(GATES[1].lat, GATES[1].lon)]  # the user's gate
    assert _parked_by_sim(m, 777, GATES[1]) == [RemoveAiAircraft(object_id=777)]
    assert plane.jetway_tried and not plane.twin_kind and plane.twin_stand is None


def test_a_new_layout_keeps_localtcs_aircraft_on_their_stands():
    """Flightbeam's Phoenix installed after the default one was cached: the same stands, numbered differently."""
    from msgspec.structs import replace as struct_replace

    from localtc.traffic.manager import Plane

    m = manager()
    plane = Plane("parked:KTST:1", 1, "FSLTL_B738_ZZZZ", "", spot=("KTST", 1), mode="parked")
    m.planes[plane.key] = plane
    swapped = tuple(struct_replace(g, index=3 - g.index) for g in reversed(GATES)) + (RAMP,)
    m.on_airport(struct_replace(APT, parking=swapped))
    assert m.airports["KTST"].parking[plane.spot[1]].name == "GATE A 2"


def test_auto_keeps_some_of_each_size_of_gate_free():
    """Helsinki: filled nearest the user first, 13 of the 14 heavy gates round the user's A350 were taken ("where do
    the live planes even taxi to?"). Each size keeps a quarter free, two at least."""
    from msgspec.structs import replace as struct_replace

    from localtc.traffic.manager import GATES_FREE_EACH

    heavy = tuple(ParkingSpot(index=i, name=f"GATE S {i}", kind="gate_heavy", lat=0.006, lon=-0.004 + i * 0.001,
                              heading_true=180.0, radius_m=35.0) for i in range(6))
    medium = tuple(ParkingSpot(index=6 + i, name=f"GATE {i}", kind="gate_medium", lat=0.008, lon=-0.004 + i * 0.001,
                               heading_true=180.0, radius_m=22.0) for i in range(20))
    m = manager(gates="auto", max_gates=80)
    m.on_airport(struct_replace(APT, parking=heavy + medium))
    m.on_own(own(zulu_h=8.0))  # a busy morning
    for i in range(3):
        m.tick(NOW + i * PARKED_EVERY_S)
    planned = [p.spot[1] for p in m.planes.values() if p.key.startswith("parked:")]
    assert planned and sum(1 for i in planned if i < 6) <= 6 - GATES_FREE_EACH


def test_a_stand_the_sim_picks_is_taken_whatever_its_radius_says():
    """LAX: the scenery's radii (16 m at gates 31 to 84, 30 m at the heavy gates) took no 737 nor A350 by LocalTC's
    rule, and the sim's every pick there was turned down five times. The sim's own size rules decide its picks."""
    from localtc.traffic.manager import Plane

    m, _ = _gate_filled()
    plane = next(p for p in m.planes.values() if p.jetway)
    plane.title = "FSLTL_FSPXAI_B789_UAL-United_NC"
    plane.flight = flight(type_="B789", ground=True, gs=0.0)
    out = _parked_by_sim(m, plane.object_id, GATES[3])  # 22 m: a 787 (60 m) "doesn't fit"
    assert plane.located and plane.jetway and plane.spot == (APT.icao, 3) and not of(SpawnAiAircraft, out)


def test_parked_fillers_make_room_as_real_ones_take_the_gates():
    """"The static aircraft should despawn eventually to leave space for live aircraft": the gates' fill is "up to",
    the hour's share counting the real ones, so as they come in one filler out of sight goes a minute."""
    from localtc.traffic.manager import ROOM_EVERY_S, Plane

    m = manager(gates="auto", max_gates=80)
    m.on_own(own(zulu_h=8.0, on_ground=False, lat=1.0))  # far off: everything's out of sight
    m._gate_share["KTST"], m._gates_here = 0.5, 4  # two of the four gates this hour
    for i in range(2):
        m.planes[f"parked:KTST:{i}"] = Plane(f"parked:KTST:{i}", 0, "FSLTL_B738_ZZZZ", "", spot=("KTST", i),
                                             mode="parked", object_id=300 + i)
    assert m._make_room("KTST", NOW) == []  # the plan's two, nobody real: as it is
    for i in (2, 3):
        m.planes[f"live:r{i}"] = Plane(f"live:r{i}", 0, "FSLTL_B738_ZZZZ", "", callsign=f"UAL{i}", spot=("KTST", i),
                                       mode="parked", object_id=400 + i)
    out = m._make_room("KTST", NOW + 1)
    assert len(of(RemoveAiAircraft, out)) == 1 and m._make_room("KTST", NOW + 2) == []  # one a minute
    assert len(of(RemoveAiAircraft, m._make_room("KTST", NOW + 2 + ROOM_EVERY_S))) == 1
    assert m._make_room("KTST", NOW + 3 + 2 * ROOM_EVERY_S) == []  # back to two of four: the real ones


def test_one_left_out_of_the_flights_for_a_poll_stays_in_the_sim():
    """The feed going from source to source every poll ("adsb.lol is busy"): Finnair 1077 was out of the flights to
    show, taken away, back in and made again every two seconds, thirteen times. It goes after UNCHOSEN_S out."""
    from localtc.traffic.manager import UNCHOSEN_S

    m = manager()
    f = flight(lat=0.0, lon=0.01, alt=2000, gs=140)
    m.on_feed([f], "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    plane = m.planes["live:a1"]
    m.live_limit = 0  # (left out of the ones to show, as a busy poll did)
    out = m.tick(NOW + 2)
    assert "live:a1" in m.planes and not of(RemoveAiAircraft, out)
    m.live_limit = 10  # back in on the next poll: its clock starts again
    m.tick(NOW + 4)
    assert plane.unchosen_t is None
    m.live_limit = 0
    m.tick(NOW + 6)
    assert RemoveAiAircraft(object_id=plane.object_id) in m.tick(NOW + 7 + UNCHOSEN_S)


def test_an_arrival_doesnt_circle_on_top_of_another_circling():
    """Dubai: "look at the holding pattern by the CPU, they are literally colliding": two of LocalTC's arrivals turning
    round in the same place at the same height."""
    from localtc.traffic.manager import Local, Plane

    m = manager()
    m._delay = lambda *a: "UAL1 ahead"
    m._stretch = lambda *a: False
    first = Plane("live:x1", 1, "FSLTL_B738_ZZZZ", "", callsign="UAL1", mode="approach")
    first.local = Local(0.1, 0.1, 5000.0, 270.0, 210.0, 0.0, False)
    second = Plane("live:x2", 2, "FSLTL_B738_ZZZZ", "", callsign="UAL2", mode="approach")
    second.local = Local(0.11, 0.1, 5200.0, 270.0, 210.0, 0.0, False)
    m.planes = {first.key: first, second.key: second}
    assert m._turned_round(first, first.local, m._geo("KTST"), None, 10.0, 3000.0, 1.0) and first.local.orbit
    assert m._turned_round(second, second.local, m._geo("KTST"), None, 10.0, 3000.0, 1.0)
    assert not second.local.orbit and second.local.orbits == 1  # kept on instead, looked at again
