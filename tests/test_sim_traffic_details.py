"""The sim's own traffic as its AI describes it (TrafficDetails): read from SimConnect, and what ATC does with it.

The values are the ones read at KMIA with MSFS 2024's traffic on (2026-12-08)."""

import asyncio
import dataclasses
from pathlib import Path

import msgspec
from helpers.sim_fakes import FakeSimConnect

from localtc.atc_core import sim_flights
from localtc.atc_core.airport import aircraft_size
from localtc.atc_core.phraseology import speech
from localtc.atc_core.values import Callsign, clean_sim_name
from localtc.config import LiveConfig
from localtc.sim_api import OwnshipState, TrafficDetails, TrafficFlight, TrafficTarget
from localtc.sim_bridge import definitions as defs
from localtc.sim_bridge.simconnect_source import SimConnectSource

FIXTURES = Path(__file__).parent / "fixtures"
FAST = LiveConfig(ownship_hz=50, traffic_interval_s=0.05, retry_max_s=0.05)


def test_the_sims_ai_says_what_each_aircraft_is_doing_and_only_changes_are_sent():
    fake = FakeSimConnect()
    fake.flights = {7: {}, 8: {"title": "FSLTL_TFS_B77L_UAE-Emirates_", "state": "STATE_SLEEP", "runway": "",
                               "parking": "Gate 17J, GATE hvy, AVA,CMP,BWA", "heavy": 1.0, "com_mhz": 124.85,
                               "squawk": 0, "etd_s": 914.35, "destination": "SKBO"}}

    async def main():
        source = SimConnectSource(FAST, dll_factory=lambda: fake)
        await asyncio.wait_for(source.start(), 3)
        seen = []

        async def collect():
            async for ev in source.events():
                if isinstance(ev, TrafficDetails):
                    seen.append(ev)
                    return

        await asyncio.wait_for(collect(), 5)
        await source.stop()
        return seen

    details = asyncio.run(main())[0]
    by_id = {f.object_id: f for f in details.flights}
    taxiing, asleep = by_id[7], by_id[8]
    assert (taxiing.origin, taxiing.destination, taxiing.runway, taxiing.com_mhz, taxiing.squawk) == \
        ("KMIA", "KIND", "8R", 121.8, 3303)
    assert sim_flights.stage(taxiing) == "taxi_out" and taxiing.departs_t is None
    assert asleep.heavy and sim_flights.stage(asleep) == "parked" and asleep.departs_t is not None
    assert sim_flights.stand(asleep) == "Gate 17J" and sim_flights.stand_airlines(asleep) == ("AVA", "CMP", "BWA")
    # Read again a few seconds on, the same: not sent again (a countdown a second off isn't a change)
    later = defs.flight_from_raw({**defs.unpack(defs.TRAFFIC_FLIGHT, defs.pack(defs.TRAFFIC_FLIGHT, _raw(fake, 8))),
                                  "etd_s": 909.0}, 8, details.t + 5.0)
    assert defs.same_flight(asleep, later)
    assert not defs.same_flight(asleep, msgspec.structs.replace(later, state="STATE_PUSH_BACK_BEGIN"))


def _raw(fake, oid):
    from helpers.sim_fakes import flight_values
    return flight_values(**fake.flights[oid])


def test_the_states_the_sim_flies_its_traffic_through():
    states = {"STATE_SLEEP": "parked", "STATE_WAIT_INIT_CONFIRM": "parked", "STATE_PUSH_BACK_BEGIN": "pushing",
              "STATE_TAXI_FOR_TAKEOFF": "taxi_out", "STATE_TAXI_ONTO_RUNWAY": "lining_up", "STATE_TAKEOFF": "takeoff",
              "STATE_ENROUTE_AS_FILED": "enroute", "STATE_LANDING": "landing", "STATE_LANDING_ROLLOUT": "rollout",
              "STATE_TAXI_TO_PARKING": "taxi_in", "STATE_SUPPORT_POSTFLIGHT": "postflight", "": ""}
    for state, stage in states.items():
        assert sim_flights.stage(TrafficFlight(object_id=1, state=state)) == stage, state


def test_its_frequency_says_which_controller_has_it():
    from localtc.airports import load_airport

    airport = load_airport(FIXTURES / "airports" / "KPAE.json")
    by_kind = {f.kind: f.mhz for f in airport.frequencies}
    assert sim_flights.controller_on(airport, by_kind["ground"]) == "ground"
    assert sim_flights.controller_on(airport, by_kind["tower"]) == "tower"
    assert sim_flights.controller_on(airport, 135.975) == "" and sim_flights.controller_on(None, 121.8) == ""


def test_runways_and_stands_as_the_sims_ai_names_them():
    ends = [type("E", (), {"ident": i})() for i in ("08R", "26L", "09", "27", "12")]
    assert sim_flights.runway_end(ends, "8R").ident == "08R" and sim_flights.runway_end(ends, "9").ident == "09"
    assert sim_flights.runway_end(ends, "8L") is None and sim_flights.runway_end(ends, "") is None
    assert sim_flights.stand_key("Ramp 229") == sim_flights.stand_key("PARKING 229")
    assert sim_flights.stand_key("Gate D 60N") == sim_flights.stand_key("GATE D 60N")


def test_the_sims_model_words_and_titles_give_the_type():
    # (A Praetor's "AC_MODEL_PRAETOR" was spelled out letter by letter; FSLTL's "777" had no wake category.)
    assert clean_sim_name("AC_MODEL_PRAETOR") == "Praetor" and clean_sim_name("AC_MODEL_B757") == "B757"
    assert speech.aircraft_type(clean_sim_name("AC_MODEL_B757"))[0] == "Boeing 757"
    assert aircraft_size.designator("FSLTL_FAIB_B738_AAL-American") == "B738"
    assert aircraft_size.designator("FSLTL_TFS_B77L_UAE-Emirates_") == "B77L"
    assert aircraft_size.wake_category("777") == "H" and aircraft_size.designator("Praetor") == "E550"
    assert aircraft_size.designator("Headwind A330-900neo") == "A339"  # (the title's own words still first)


def test_a_heavy_is_called_heavy_and_never_the_pilots_own():
    cs = Callsign.named("AAL3184")
    assert speech.callsign_display(dataclasses.replace(cs, weight="heavy")) == "American 3184 heavy"
    assert speech.callsign(cs).endswith("four") and "heavy" not in speech.callsign_display(cs)


def _engine():
    from localtc.airports import load_airport_dir
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from localtc.replay import Recording
    from localtc.sim_api import AirportData

    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7, unscripted=False))
    for airport in load_airport_dir(FIXTURES / "airports"):
        engine.handle(AirportData(t=0.0, airport=airport))
    own = next(e for e in Recording(FIXTURES / "ifr_kpae_kbfi").events() if isinstance(e, OwnshipState))
    return engine, own


def _at(engine, spot, oid=50, **kw) -> TrafficTarget:
    given = {"atc_id": "AAL1224", "airline": "American", "flight_number": "1224", "atc_model": "737",
             "alt_ft": 600.0, "hdg_true": 0.0, "gs_kt": 0.0, "on_ground": True, **kw}
    target = TrafficTarget(object_id=oid, lat=spot.lat, lon=spot.lon, **given)
    engine._traffic[oid] = target
    return target


def test_an_ai_asleep_at_its_gate_isnt_pushed_back_until_its_time():
    engine, own = _engine()
    ground = engine.facility("ground")
    geo = engine.geometry(ground.airport)
    spot = geo.airport.parking[0]
    target = _at(engine, spot)
    asleep = TrafficFlight(object_id=50, title="FSLTL_FAIB_B738_AAL", state="STATE_SLEEP", origin=geo.icao,
                           departs_t=own.t + 2400.0, parking=f"{spot.name.title()}, GATE med, AAL")
    engine.handle(TrafficDetails(t=own.t, flights=(asleep,)))
    assert engine._doing(target, geo, ground, own) is None  # forty minutes yet: nothing to say to it
    engine.handle(TrafficDetails(t=own.t, flights=(msgspec.structs.replace(asleep, departs_t=own.t + 90.0),)))
    assert engine._doing(target, geo, ground, own) == "at_gate"
    engine.handle(TrafficDetails(t=own.t, flights=(msgspec.structs.replace(asleep, state="STATE_PUSH_BACK_BEGIN",
                                                                             departs_t=None),)))
    assert engine._doing(target, geo, ground, own) == "at_gate"
    assert engine._type_of(target) == "B738"


def test_one_taxiing_out_is_told_its_own_runway_and_one_with_the_tower_is_left_to_it():
    engine, own = _engine()
    ground = engine.facility("ground")
    geo = engine.geometry(ground.airport)
    end = geo.ends[-1]
    spot = geo.airport.parking[0]
    target = _at(engine, spot, gs_kt=12.0)
    flight = TrafficFlight(object_id=50, title="FSLTL_FAIB_B738_AAL", state="STATE_TAXI_FOR_TAKEOFF", origin=geo.icao,
                           runway=end.ident.lstrip("0"), com_mhz=ground.mhz)
    engine.handle(TrafficDetails(t=own.t, flights=(flight,)))
    engine.handle(msgspec.structs.replace(own, com1_mhz=ground.mhz))
    assert engine._doing(target, geo, ground, own) == "taxiing_out"
    scene = engine._scene(ground, own)
    assert [(o.callsign.ident, o.runway) for o in scene.others] == [("AAL1224", end.ident)]
    tower_mhz = next(f.mhz for f in geo.airport.frequencies if f.kind == "tower")
    engine.handle(TrafficDetails(t=own.t, flights=(msgspec.structs.replace(flight, com_mhz=tower_mhz),)))
    assert engine._doing(target, geo, ground, own) is None


def test_one_taxiing_in_is_sent_to_its_own_stand():
    engine, own = _engine()
    ground = engine.facility("ground")
    geo = engine.geometry(ground.airport)
    spot = next(p for p in geo.airport.parking if p.kind.startswith("gate")) if any(
        p.kind.startswith("gate") for p in geo.airport.parking) else geo.airport.parking[-1]
    far = geo.airport.parking[0]
    target = _at(engine, far, gs_kt=10.0)
    flight = TrafficFlight(object_id=50, state="STATE_TAXI_TO_PARKING", destination=geo.icao,
                           parking=f"{spot.name.title()}, GATE med, AAL", com_mhz=ground.mhz)
    engine.handle(TrafficDetails(t=own.t, flights=(flight,)))
    engine.handle(msgspec.structs.replace(own, com1_mhz=ground.mhz))
    other = next(o for o in engine._scene(ground, own).others if o.object_id == 50)
    assert other.doing == "taxiing_in" and other.gate.lower().endswith(spot.name.split()[-1].lower())


def test_a_heavy_of_the_sims_flies_as_a_heavy():
    engine, own = _engine()
    geo = engine.geometry("KPAE")
    target = _at(engine, geo.airport.parking[0], atc_model="767")
    target = msgspec.structs.replace(target, atc_id="ABX3108", airline="Abex", flight_number="3108")
    engine._traffic[50] = target
    assert engine._traffic_callsign(target).weight == "heavy"
    light = msgspec.structs.replace(target, atc_id="EJA949", airline="Execjet", flight_number="949",
                                    atc_model="ATCCOM.ATC_NAME CITATION.0.tts")
    assert engine._traffic_callsign(light).weight == ""
