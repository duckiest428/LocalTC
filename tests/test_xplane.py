"""X-Plane 12 as LocalTC's simulator (localtc.sim_bridge.xplane), without the sim: its datarefs as LocalTC's events,
the copilot's commands as X-Plane's, its airports from apt.dat and its procedures from CIFP, and the bridge's session
against a stand-in for X-Plane's web API."""

import asyncio
import base64
from pathlib import Path

from localtc.atc_core.airport import AirportGeometry
from localtc.atc_core.airport.taxi_route import TaxiGraph
from localtc.config import LiveConfig
from localtc.sim_api.commands import RequestAirportData, SendSimEvent, SetComFrequency, SetSimVar
from localtc.sim_api.events import AirportData, OwnshipState
from localtc.sim_bridge.xplane import datarefs as dr
from localtc.sim_bridge.xplane.api import Ref, data_values
from localtc.sim_bridge.xplane.aptdat import AptIndex, parse_airport
from localtc.sim_bridge.xplane.cifp import procedures
from localtc.sim_bridge.xplane.controls import Press, Write, translate
from localtc.sim_bridge.xplane.source import XPlaneSource

VALUES = {
    "lat": 43.6744, "lon": -79.6636, "elevation_m": 165.0, "agl_m": 0.5, "alt_indicated_ft": 541.0,
    "baro_set_inhg": 30.25, "qnh_pa": 102446.0, "hdg_mag": 56.3, "hdg_true": 46.4, "ias_kt": 0.0, "gs_ms": 5.0,
    "vs_fpm": 0.0, "on_ground": 1, "squawk": 5304, "xpdr_mode": 3, "com1_khz": 121300, "com2_khz": 121800,
    "com1_stby_khz": 118350, "com_tx": 6, "gear_handle": 1, "gear_ratio": [1.0, 1.0, 1.0], "flap_handle": 0.5,
    "flap_deploy": 0.25, "flap_detents": 8, "parking_brake": 1.0, "engines": [1, 1, 0, 0], "engine_count": 2,
    "engine_type": [7, 7], "wind_dir": 35.0, "wind_ms": 3.0, "magvar": 9.95, "oat_c": 7.0, "vis_sm": 5.0,
    "rain": 0.0, "zulu_s": 48951.0, "local_s": 31000.0, "fuel_kg": 3832.9, "fuel_flow_kgs": [0.3, 0.3],
    "weight_kg": 67000.0, "speedbrake": -0.5, "light_beacon": 1, "ap_altitude_sel": 5000.0,
}


def test_x_planes_datarefs_are_the_ownship_msfs_gives():
    own = dr.ownship(VALUES, 1.0)
    assert own is not None
    assert own.alt_msl_ft == round(165 * 3.28084, 1) and own.gs_kt == round(5 * 1.943844, 1)
    assert own.squawk == "5304" and own.xpdr_mode == "alt" and own.com1_mhz == 121.3 and own.com1_tx
    assert own.magvar == -9.9 or own.magvar == -10.0  # (X-Plane's west positive: LocalTC's east positive)
    assert own.flaps_index == 4 and own.parking_brake and own.engine_running
    assert own.fuel_lb == round(3832.9 * 2.204623, 1) and own.altimeter_setting_inhg == 30.25


def test_a_turboprop_is_no_jet():
    """A King Air's turbines were a jet's: "no reversers" at each landing."""
    jet = {kind: dr.systems({**VALUES, "engine_type": [kind, kind]}, 1.0).jet for kind in (0, 1, 2, 3, 5, 7, 8, 9, 10)}
    assert [kind for kind, is_jet in jet.items() if is_jet] == [5, 7]


def test_the_switches_as_aircraft_systems():
    s = dr.systems(VALUES, 1.0)
    assert s.spoilers_armed and s.spoilers_pct == 0.0 and s.light_beacon and s.flaps_positions == 8
    assert s.engines_running == 2 and s.jet and not s.piston and s.ap_altitude_sel == 5000.0


def test_the_callsigns_type_is_the_maker_in_the_aircrafts_name():
    ident = dr.identity({"icao": "B738", "tail": "n816nn", "name": "Boeing 737-800"}, 0.0)
    assert ident.atc_id == "N816NN" and ident.atc_type == "Boeing" and ident.atc_model == "B738"
    assert dr.identity({"icao": "C172", "name": "C172"}, 0.0).atc_type == "C172"


def test_tcas_targets_are_the_traffic_the_user_aircraft_not_among_them():
    v = {"tcas_count": 3, "tcas_lat": [43.6, 43.7, 43.8], "tcas_lon": [-79.6, -79.7, -79.8], "tcas_ele": [0, 1000, 0],
         "tcas_psi": [0, 90, 180], "tcas_speed": [0, 100, 5], "tcas_wow": [1, 0, 1], "tcas_hex": [0, 0xABC123, 0]}
    targets = dr.traffic(v, ["B738", "A320", "C172"], ["", "ACA123", "N12345"])
    assert [t.atc_id for t in targets] == ["ACA123", "N12345"] and targets[0].object_id == 0xABC123
    assert not targets[0].on_ground and targets[1].on_ground and targets[0].alt_ft == round(1000 * 3.28084, 1)


def test_fixed_width_text_in_a_data_dataref():
    raw = b"B738\0\0\0\0A320\0\0\0\0"
    assert data_values(Ref(1, "x", "data"), base64.b64encode(raw).decode(), 8) == ["B738", "A320"]


def test_the_copilots_commands_as_x_planes():
    assert translate(SetComFrequency(hz=121_300_000)) == [Write("sim/cockpit2/radios/actuators/com1_frequency_hz_833", 121300)]
    assert translate(SetComFrequency(hz=118_355_000, radio=2)) == [Write("sim/cockpit2/radios/actuators/com2_frequency_hz_833", 118355)]
    assert translate(SendSimEvent(name="XPNDR_SET", value=0x5304)) == [Write("sim/cockpit2/radios/actuators/transponder_code", 5304)]
    assert translate(SendSimEvent(name="GEAR_UP")) == [Press("sim/flight_controls/landing_gear_up")]
    assert translate(SendSimEvent(name="FLAPS_2"), flap_detents=8) == [Write("sim/cockpit2/controls/flap_handle_request_ratio", 0.25)]
    assert translate(SendSimEvent(name="LANDING_LIGHTS_SET", value=1)) == [Write("sim/cockpit2/switches/landing_lights_on", 1)]
    assert translate(SendSimEvent(name="KOHLSMAN_SET", value=round(1013 * 16), index=1))[0].value == 29.91
    assert translate(SetSimVar(name="TRANSPONDER STATE:1", unit="Enum", value=4)) == [
        Write("sim/cockpit2/radios/actuators/transponder_mode", 3)]
    # An aircraft profile naming X-Plane's own
    assert translate(SendSimEvent(name="laminar/B738/autopilot/cmd_a_press")) == [Press("laminar/B738/autopilot/cmd_a_press")]
    assert translate(SetSimVar(name="laminar/B738/x", unit="", value=1.0)) == [Write("laminar/B738/x", 1.0)]


APT = """I
1200 Version

1    500 0 0 KTST Test Field
1302 icao_code KTST
1302 datum_lat 40.000000
1302 datum_lon -100.000000
100 45.00 1 0 0.25 1 2 1 09 40.0000000 -100.0200000 0 0 3 0 0 0 27 40.0000000 -99.9800000 0 0 3 0 0 0
1050 121255 ATIS
1052 121700 Clearance
1053 121900 Ground
1054 118300 Tower
1201 40.0000000 -100.0100000 both 0 A
1201 40.0010000 -100.0100000 both 1 A
1201 40.0030000 -100.0100000 both 2 A
1201 40.0030000 -100.0000000 both 3 A
1202 0 1 twoway runway 09/27
1202 1 2 twoway taxiway_C A
1204 departure 09,27
1202 2 3 twoway taxiway_C A
1300 40.0035000 -100.0000000 180 gate jets Gate 1
1301 C airline AAL
1300 40.0035000 -100.0050000 180 tie_down props Ramp 2
1301 A general_aviation

1    100 0 0 KOTH Other Field
1302 icao_code KOTH
100 30.00 1 0 0.25 1 2 1 18 41.0100000 -100.0000000 0 0 3 0 0 0 36 40.9900000 -100.0000000 0 0 3 0 0 0
"""


def install(tmp_path: Path) -> Path:
    root = tmp_path / "X-Plane 12"
    apt = root / "Global Scenery" / "Global Airports" / "Earth nav data"
    apt.mkdir(parents=True)
    (apt / "apt.dat").write_text(APT, encoding="utf-8")
    data = root / "Resources" / "default data"
    (data / "CIFP").mkdir(parents=True)
    (data / "earth_fix.dat").write_text("I\n1200 Version\n\n 40.000000000 -100.500000000 ALPHA KTST K1 0 ALPHA\n"
                                        " 40.000000000 -100.300000000 BRAVO ENRT K1 0 BRAVO\n99\n", encoding="utf-8")
    (data / "earth_nav.dat").write_text("I\n1200 Version\n\n 3 40.1 -100.2 500 11500 130 8.000 TST ENRT K1 TEST VOR\n99\n",
                                        encoding="utf-8")
    (data / "CIFP" / "KTST.dat").write_text(
        "RWY:RW09 ,     ,      ,00500, ,ITST,1,   ;N40000000,W100012000,0000;\n"
        "SID:010,1,DEP1,RW09,ALPHA,K1,E,A,E   , ,   ,TF, , , , , ,      ,    ,    ,    ,    ,+,05000,     ,18000, ,   ,    ,   , , , , , , , , ;\n"
        "STAR:010,2,ARR1, ,BRAVO,K1,E,A,E   , ,   ,IF, , , , , ,      ,    ,    ,    ,    ,-,08000,     ,18000, ,250,    ,   , , , , , , , , ;\n"
        "APPCH:010,A,I09,ALPHA,ALPHA,K1,E,A,E  A, ,   ,IF, , , , , ,      ,    ,    ,    ,    , ,03000,     ,18000, ,   ,    ,   , , , , , , , , ;\n"
        "APPCH:020,I,I09, ,BRAVO,K1,E,A,E  F, ,   ,IF, , , , , ,      ,    ,    ,    ,    ,@,02500,     ,18000, ,   ,    ,   , , , , , , , , ;\n"
        "APPCH:030,I,I09, ,RW09,K1,G,I,E  M, ,   ,TF, , , , , ,      ,    ,    ,    ,    , ,     ,     ,18000, ,   ,    ,   , , , , , , , , ;\n"
        "APPCH:040,I,I09, ,ALPHA,K1,E,A,E  M, ,   ,TF, , , , , ,      ,    ,    ,    ,    , ,     ,     ,18000, ,   ,    ,   , , , , , , , , ;\n",
        encoding="utf-8")
    return root


def test_an_airport_from_apt_dat(tmp_path):
    index = AptIndex(install(tmp_path), tmp_path)
    assert set(index.by_icao) == {"KTST", "KOTH"}
    a = index.airport("KTST", magvar=8.0)
    assert a is not None and a.name == "Test Field" and a.elev_ft == 500.0 and a.magvar == 8.0
    (rwy,) = a.runways
    assert rwy.idents == ("09", "27") and round(rwy.heading_true) == 90 and 3300 < rwy.length_m < 3500
    assert {(f.kind, f.mhz) for f in a.frequencies} == {("atis", 121.255), ("clearance", 121.7), ("ground", 121.9),
                                                       ("tower", 118.3)}
    kinds = {p.index: p.kind for p in a.taxi_points}
    assert kinds[2] == "hold_short" and kinds[3] == "normal"  # (where A leaves 09/27's protected area)
    gate, ramp = a.parking
    assert gate.kind == "gate_medium" and gate.radius_m == 18.0 and ramp.kind.startswith("ramp_ga")
    assert any(p.kind == "parking" and p.end == gate.index for p in a.taxi_paths)
    geo = AirportGeometry(a)
    route = TaxiGraph(geo).departure_route(gate.lat, gate.lon, geo.end("09"))
    assert route is not None and route.taxiways == ("A",)
    near = index.near(40.0, -100.0, 100)
    assert [e.icao for _, e in near] == ["KTST", "KOTH"]
    assert AptIndex(install(tmp_path / "again"), tmp_path).by_icao["KOTH"].name == "Other Field"  # (the index kept)


def test_procedures_from_cifp(tmp_path):
    root = install(tmp_path)
    p = procedures(root, "KTST")
    (sid,) = p.departures
    assert sid.name == "DEP1" and sid.runways == ("09",) and "ALPHA" in sid.fixes
    (star,) = p.arrivals
    leg = star.legs[0]
    assert star.name == "ARR1" and leg.fix == "BRAVO" and leg.altitude == "below" and leg.alt1_ft == 8000
    assert leg.speed_kt == 250 and leg.transition == ""
    (app,) = p.approaches
    assert app.kind == "ils" and app.runway == "09" and [f.ident for f in app.transitions[0]] == ["ALPHA"]
    assert [f.ident for f in app.final] == ["BRAVO", "RW09"]  # (the missed approach after the runway isn't)
    assert p.published[0].faf == "BRAVO" and p.published[0].faf_alt_ft == 2500 and p.localizers == {"09": "ITST"}


class FakeApi:
    """X-Plane's web API as the bridge uses it, with the datarefs of a 737 parked at KTST."""

    def __init__(self):
        self.refs = {}
        self.commands = {}
        self.written = []
        self.pressed = []
        self._sent = asyncio.Queue()
        self.ids = {}

    def probe(self):
        return "12.4.0", "v3"

    def count(self):
        return 7000

    def lookup(self, names):
        for i, n in enumerate(names):
            if n not in self.refs:
                self.refs[n] = Ref(1000 + len(self.refs), n, "data" if n.endswith(("acf_ICAO", "acf_tailnum", "acf_ui_name")) else "float")
        return dict(self.refs)

    async def open(self):
        pass

    async def close(self):
        pass

    async def subscribe(self, refs):
        values = {"lat": 40.0035, "lon": -100.0, "elevation_m": 152.4, "com1_khz": 121900, "squawk": 1200,
                  "on_ground": 1, "icao": "B738", "tail": "N1", "name": "Boeing 737-800"}
        by_name = {name: key for key, name in dr.ALL.items()}
        data = {}
        for r in refs:
            key = by_name.get(r.name)
            if key in values:
                v = values[key]
                data[str(r.id)] = base64.b64encode(v.encode()).decode() if isinstance(v, str) else v
        await self._sent.put({"type": "dataref_update_values", "data": data})

    async def write(self, ref, value, index=None):
        self.written.append((ref.name, value))

    async def command(self, name, duration_s=0.0):
        self.pressed.append(name)
        return True

    async def receive(self):
        return await self._sent.get()


def test_the_bridge_sends_the_sims_events_and_takes_the_copilots_commands(tmp_path):
    api = FakeApi()
    cfg = LiveConfig(sim="xplane", xplane_path=str(install(tmp_path)), ownship_hz=10.0, nearest_airport_interval_s=0.0)

    async def run():
        source = XPlaneSource(cfg, cache_dir=tmp_path, api=api)
        info = await asyncio.wait_for(source.start(), 10)
        await source.send(SetComFrequency(hz=118_300_000))
        await source.send(RequestAirportData(icao="KTST"))
        got = []

        async def read():
            async for e in source.events():
                got.append(e)

        task = asyncio.create_task(read())
        await asyncio.sleep(1.0)
        await source.stop()
        task.cancel()
        return info, got

    info, got = asyncio.run(run())
    assert info.sim_product == "X-Plane 12" and info.sim_version == "12.4.0"
    own = [e for e in got if isinstance(e, OwnshipState)]
    assert own and own[-1].com1_mhz == 121.9 and own[-1].on_ground
    assert any(isinstance(e, AirportData) and e.airport.icao == "KTST" for e in got)
    assert ("sim/cockpit2/radios/actuators/com1_frequency_hz_833", 118300) in api.written
    assert ("sim/operation/override/override_autotune", 1) in api.written  # X-Plane's ATC kept off the radios
    assert ("sim/operation/override/override_autotune", 0) in api.written  # ... and given back at the end


# --- gaps found after the first flights on X-Plane -------------------------------------------------------------------

def test_the_autobrake_and_a_profiles_own_commands_held_in_turn():
    level = "sim/cockpit2/switches/auto_brake_level"  # 0 RTO, 1 off, 2-5 the levels
    assert translate(SendSimEvent(name="AUTOBRAKE_LO_SET")) == [Write(level, 2)]
    assert translate(SendSimEvent(name="AUTOBRAKE_HI_SET")) == [Write(level, 5)]
    assert translate(SendSimEvent(name="AUTOBRAKE_DISARM")) == [Write(level, 1)]
    assert translate(SendSimEvent(name="SET_AUTOBRAKE_CONTROL", value=3)) == [Write(level, 4)]  # "autobrake 3"
    knob = "laminar/B738/spring_toggle_switch/APU_start_pos_dn"
    assert translate(SendSimEvent(name=f"{knob}@0.2, {knob}@5")) == [Press(knob, 0.2), Press(knob, 5.0)]


def test_x_planes_737_has_its_profile_there_and_not_in_msfs():
    from localtc.crew.profiles import for_aircraft, load_all

    xp = for_aircraft(load_all(None, sim="xplane"), "Boeing 737-800", "B738")
    assert xp.sim == "xplane" and xp.autobrake[:2] == ("rto", "off") and "laminar/B738" in xp.actions["apu_start"].event
    assert for_aircraft(load_all(None, sim="msfs"), "Boeing 737-800", "B738").sim != "xplane"


def test_atc_calls_x_planes_traffic_by_its_type():
    """X-Plane's AI (or LiveTraffic's) is what ATC sees and calls, as MSFS's own traffic is."""
    import math

    import msgspec
    from test_unscripted import cruising_engine, transmissions

    from localtc.sim_api.events import TrafficSnapshot

    engine, own = cruising_engine()
    engine.state.comms.last_pilot_t = own.t
    engine.handle(own)
    heading = math.radians(own.hdg_true)

    def ahead(nm: float) -> TrafficSnapshot:  # as X-Plane's TCAS arrays have it, the user's aircraft first
        lat = own.lat + nm / 60 * math.cos(heading)
        lon = own.lon + nm / 60 * math.sin(heading) / math.cos(math.radians(own.lat))
        v = {"tcas_count": 2, "tcas_lat": [own.lat, lat], "tcas_lon": [own.lon, lon],
             "tcas_ele": [0, (own.alt_msl_ft + 500) / 3.28084], "tcas_psi": [0, (own.hdg_true + 180) % 360],
             "tcas_speed": [0, 250 / 1.94384], "tcas_wow": [0, 0], "tcas_hex": [0, 0xA1B2C3]}
        return TrafficSnapshot(t=own.t, targets=dr.traffic(v, ["", "B738"], ["", "DAL123"]))

    t = own.t + 20
    out = transmissions(engine, [msgspec.structs.replace(ahead(4.0), t=t), msgspec.structs.replace(own, t=t),
                                 msgspec.structs.replace(ahead(3.6), t=t + 3), msgspec.structs.replace(own, t=t + 3)])
    call = next(o for o in out if o.instruction_id == "common.traffic")
    assert "12 o'clock" in call.text and "Boeing 737" in call.text


def test_x_planes_traffic_as_far_out_as_msfss(tmp_path):
    api = FakeApi()
    cfg = LiveConfig(sim="xplane", xplane_path=str(install(tmp_path)), ownship_hz=10.0, nearest_airport_interval_s=0.0,
                     traffic_interval_s=0.2, traffic_radius_m=50_000)
    near_far = {"tcas_count": 3, "tcas_lat": [40.0035, 40.1, 41.5], "tcas_lon": [-100.0, -100.0, -100.0],
                "tcas_ele": [0, 1000, 1000], "tcas_psi": [0, 0, 0], "tcas_speed": [0, 100, 100], "tcas_wow": [1, 0, 0],
                "tcas_hex": [0, 1, 2]}

    async def run():
        from localtc.sim_api.events import TrafficSnapshot

        source = XPlaneSource(cfg, cache_dir=tmp_path, api=api)
        await asyncio.wait_for(source.start(), 10)
        source._values.update(near_far)
        got = []

        async def read():
            async for e in source.events():
                if isinstance(e, TrafficSnapshot) and e.targets:
                    got.append(e)

        task = asyncio.create_task(read())
        await asyncio.sleep(1.0)
        await source.stop()
        task.cancel()
        return got

    got = asyncio.run(run())
    assert got and {t.object_id for t in got[-1].targets} == {1}  # 6 nm away: there; 90 nm: not


def test_the_clearance_names_a_destination_taken_from_the_request_before_its_scenery_is_in():
    from test_engine import parked_engine, say, transmissions

    engine, own = parked_engine()
    out = transmissions(say(engine, own, 5, "Paine Clearance, 172LT, IFR to Toronto, ready to copy"))
    clearance = next(o for o in out if o.instruction_id.startswith("clearance.ifr"))
    assert engine.state.flight.destination == "CYYZ" and "CYYZ" not in clearance.text
    assert "Toronto Pearson International" in clearance.text and "Airport airport" not in clearance.text


def test_x_plane_is_reached_on_127_0_0_1_never_localhost():
    """X-Plane's web server listens on IPv4 alone; Windows tries "localhost" as ::1 first: 2 s lost per request on the
    user's PC (12 s to connect), and testers whose firewall drops ::1 never connected ("can't start a flight in
    X-Plane")."""
    import inspect

    from localtc.sim_bridge.xplane import api

    assert api.XPlaneApi().host == "127.0.0.1" and api.HOST == "127.0.0.1"
    assert "localhost" not in inspect.getsource(api.running_here)
