"""Madrid to Fiumicino: the radios on COM2 (the copilot tuned COM1, the other flights went unheard), Madrid's arrival
ATIS runway given for the takeoff, "push anyway?" asked over and over, "gear up" asked back, the typed "FL170", the
centre's direct given unasked, the chatter checking in again and again, Fiumicino's AF exit, "debarding", a call
keyed before the radio reached ground, and LocalTC's traffic taxiing head-on along the user's route."""

import math

from test_tts import speak

from localtc.atc_core import airlines, chatter
from localtc.atc_core.airport.geometry import AirportGeometry
from localtc.atc_core.airport.taxi_route import TaxiGraph
from localtc.atc_core.atis import real
from localtc.atc_core.engine import _read_back_as_said
from localtc.atc_core.phraseology import TemplateLibrary
from localtc.atc_core.readback import GrammarInterpreter, InterpretContext
from localtc.atc_core.routing import OFFER_NO, OFFER_YES
from localtc.atc_core.values import Callsign
from localtc.crew.cabin import DEBOARDING_HEARD, START_BOARDING
from localtc.sim_api import RadioChatter, RadioTuned
from localtc.sim_api.airport import Airport, Runway, RunwayEnd, TaxiPath, TaxiPoint

IBERIA = Callsign("IBE657", telephony="Iberia", flight_number="657")


def test_other_flights_are_heard_with_the_radio_on_com2():
    """Transmitting on COM2, ATC's "tuned" came on radio 2 and the voices only followed radio 1: the station left on
    COM1 (the ramp) stayed theirs, and every other flight's line on ground's frequency was dropped as off it."""
    synth, player = speak([
        RadioTuned(t=0.0, radio=1, frequency_mhz=119.99, controller="ramp", station="Ramp"),
        RadioTuned(t=1.0, radio=2, frequency_mhz=121.63, controller="ground", station="Barajas Ground"),
        RadioChatter(t=2.0, station="Barajas Ground", frequency_mhz=121.63, speaker="atc", callsign="Air Algerie 2206",
                     text="Air Algerie 2206, taxi to the apron via K5.", controller="ground", ident="DAH2206"),
    ], settle=0.3)
    assert any("Air Algerie" in text for text, _ in synth.said)


def test_madrids_arrival_atis_runway_isnt_the_departures():
    atis = real.parse("ATIS L 2220Z. EXPECT ILS Z APCH. RWY IN USE 32R. TRL FL140. WIND 030 DEG 3 KT. CAVOK. "
                      "QNH 1028HPA. CONFIRM ATIS ARR L", "arrival", source="atis.guru")
    assert atis.landing == ("32R",) and atis.departing == ()
    both = real.parse("ATIS B 1020Z. RWY IN USE 27. WIND 270 DEG 8 KT. CAVOK. QNH 1013.", "both")
    assert both.departing == ("27",)  # one ATIS for both: its runway is the departures' as well


def test_a_yes_and_a_no_to_a_direct_offered():
    for said in ("Yes please, Iberia 657", "Affirm, we'd like that", "That would be great, direct OSPOK, Iberia 657",
                 "sure, Iberia 657"):
        assert OFFER_YES.search(said), said
    for said in ("Negative, we'll stay on the route, Iberia 657", "No thanks, Iberia 657", "unable, Iberia 657"):
        assert OFFER_NO.search(said), said
    assert not OFFER_YES.search("Iberia 657, request FL360")
    library = TemplateLibrary.load(style="icao")
    said = library.render("center.offer_direct", {"callsign": IBERIA, "fix": "OSPOK", "distance": 15}).text
    assert "OSPOK" in said and "15" in said
    for code in ("de", "es", "fr", "it", "nl", "pl", "pt", "ru", "sv", "zh"):
        worded = TemplateLibrary.load(style="icao", language=code)
        assert "OSPOK" in worded.render("center.offer_direct", {"callsign": IBERIA, "fix": "OSPOK", "distance": 15}).text


def test_a_typed_flight_level_is_a_check_in():
    got = GrammarInterpreter().interpret("iberia 657 FL170", None, InterpretContext(callsign=IBERIA))
    assert (got.kind, got.intent, got.values.get("altitude")) == ("request", "checkin", 17000)


def test_a_flight_checks_in_once_with_each_controller():
    talk = chatter.Chatter(TemplateLibrary.load(style="icao"), seed=3)
    crete = Callsign("SEH923", telephony="Air Crete", flight_number="923")
    other = chatter.Other(object_id=1, callsign=crete, doing="level", level_ft=38000, ceiling_ft=41000)
    scene = chatter.Scene(controller="center", station="Madrid Control", others=[other])
    first = talk.exchange(scene)
    later = [talk.exchange(scene) for _ in range(20)]
    checkins = [x for x in [first, *later] if x and x[0].speaker == "pilot" and "flight level" in x[0].text]
    assert len(checkins) <= 1


def test_another_crew_reads_back_the_words_it_was_given():
    readback = "Cleared to Lima, flight planned route, climb to five thousand, squawk six five seven five, Iberia one twenty-three."
    assert _read_back_as_said(readback, "Iberia 123, cleared to Lima as filed, climb 5,000, squawk 6575.") \
        .startswith("Cleared to Lima as filed, climb")
    assert airlines.split("IBE0123") == ("IBE", "Iberia", "123")  # not "Iberia 0123 heavy"


def test_deboarding_typed_as_it_sounds():
    for said in ("debarding please", "disembark please", "deplaning please"):
        assert START_BOARDING.search(DEBOARDING_HEARD.sub("deboarding", said)), said


def _rollout_field() -> AirportGeometry:
    """A runway south (18), and off its middle two exits to the left: one turning back north at 160 degrees (the
    other way's high-speed exit, Fiumicino's AF) and one ahead at 18 (AG), both from the same point."""
    lat0, lon0 = 41.80, 12.25
    north = lambda m: m / 111_120.0
    east = lambda m: m / (111_120.0 * math.cos(math.radians(lat0)))
    points = (
        TaxiPoint(index=0, kind="normal", lat=lat0 + north(1200), lon=lon0),
        TaxiPoint(index=1, kind="normal", lat=lat0, lon=lon0),
        TaxiPoint(index=2, kind="normal", lat=lat0 - north(1200), lon=lon0),
        TaxiPoint(index=3, kind="normal", lat=lat0 + north(140), lon=lon0 + east(60)),  # back the way it came
        TaxiPoint(index=4, kind="normal", lat=lat0 - north(140), lon=lon0 + east(60)),  # on ahead
    )
    paths = (
        TaxiPath(kind="runway", start=0, end=1, runway="18"), TaxiPath(kind="runway", start=1, end=2, runway="18"),
        TaxiPath(kind="taxi", start=1, end=3, name="AF"), TaxiPath(kind="taxi", start=1, end=4, name="AG"),
    )
    runway = Runway(lat=lat0, lon=lon0, elev_ft=10.0, heading_true=180.0, length_m=3000.0, width_m=45.0,
                    primary=RunwayEnd(number=18), secondary=RunwayEnd(number=36))
    return AirportGeometry(Airport(icao="XRWY", lat=lat0, lon=lon0, elev_ft=10.0, runways=(runway,),
                                   taxi_points=points, taxi_paths=paths))


def test_an_exit_turning_back_against_the_landing_isnt_given():
    geo = _rollout_field()
    graph = TaxiGraph(geo)
    lat = 41.80 + 700 / 111_120.0  # rolling south at 90 knots, 700 m before the exits
    assert graph.runway_exit(lat, 12.25, 180.0, gs_kt=90.0) == ("left", "AG")


def test_routes_go_round_the_users_way():
    geo = _rollout_field()
    graph = TaxiGraph(geo)
    a, b = geo.xy(41.80, 12.25), geo.xy(41.80 - 1200 / 111_120.0, 12.25)
    with graph.avoiding([a, b], 30.0, penalty_m=400.0):
        assert graph._passes_avoided(("point", 1), ("point", 2))  # along the user's way: costs more
        assert not graph._passes_avoided(("point", 0), ("point", 3))  # well off it
    assert graph._avoid is None


def test_push_anyway_answered_yes_or_asked_again_is_the_push():
    """The GPU still on: "push anyway?", and "yeah, please push" (the model reading it as the push asked again) was asked
    the same question five times."""
    from test_ground import crew, said, services, state_with

    from localtc.ground import grammar

    c = crew()
    c.state = state_with(c, services=services(GPU="performing"))
    assert "push" in said(c.heard("pushback", 0.0))[0].lower() and c._push is None
    c.do(grammar.Ask(action=grammar.PUSH), 1.0)  # "yes, I'd like to push anyway", as the model read it
    assert c._push is not None
    c = crew()
    c.state = state_with(c, services=services(GPU="performing"))
    c.heard("pushback", 0.0)
    assert c.asked
    c.heard("yeah", 1.0)
    assert c._push is not None and not c.asked


def test_gear_up_after_lift_off_isnt_asked_back():
    from test_crew import own, started

    from localtc.sim_api import IntercomHeard, SendSimEvent

    from localtc.sim_api import AircraftSystems

    pm = started()
    pm.observe(AircraftSystems(t=1.0, flaps_positions=4, gear_pct=1.0))
    pm.observe(own(1.0, gear_down=True, ias_kt=170.0, vs_fpm=1800.0, alt_agl_ft=400.0))
    out = pm.observe(IntercomHeard(t=2.0, text="Gear up.", confidence=0.655))
    assert SendSimEvent(name="GEAR_UP") in out, out


def test_the_copilot_tunes_the_radio_the_pilot_transmits_on():
    """Switched to transmit on COM2, the copilot set COM1 at every handoff and told the captain it "didn't change"."""
    import asyncio

    import msgspec
    from test_copilot import FIXTURES, FLIGHT

    from localtc.airports import load_airport_dir
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from localtc.atc_core.service import AtcService
    from localtc.bus import EventBus
    from localtc.copilot import Copilot
    from localtc.replay import Recording
    from localtc.sim_api import SIM_EVENT_TYPES, AirportData, OwnshipState, SetComFrequency

    class Source:
        def __init__(self) -> None:
            self.commands: list = []

        async def send(self, command) -> None:
            self.commands.append(command)

    async def main():
        bus = EventBus()
        engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7, unscripted=False))
        for airport in load_airport_dir(FIXTURES / "airports"):
            engine.handle(AirportData(t=0.0, airport=airport))
        source = Source()
        service = AtcService(engine, bus, source, copilot=Copilot(engine, mode="full"))
        task = asyncio.create_task(service.run())
        com2 = None
        for event in Recording(FLIGHT).events():
            if not isinstance(event, SIM_EVENT_TYPES) or event.t > 40:
                continue
            if isinstance(event, OwnshipState):
                tuned = [c for c in source.commands if isinstance(c, SetComFrequency) and c.radio == 2]
                com2 = tuned[-1].hz / 1e6 if tuned else com2 or event.com1_mhz
                event = msgspec.structs.replace(event, com1_tx=False, com2_tx=True, com2_rx=True, com2_mhz=com2,
                                                com1_mhz=118.0)
            bus.publish(event)
            while not service._inputs._queue.empty():
                await asyncio.sleep(0)
            await asyncio.sleep(0)
        await asyncio.sleep(0.05)
        bus.close()
        await task
        return source.commands

    tunes = [c for c in asyncio.run(main()) if isinstance(c, SetComFrequency)]
    assert tunes and all(c.radio == 2 for c in tunes), tunes


# --- Dallas Love to Cleveland (the stock 737 MAX, a tester on 0.6.0) ------------------------------------------------


def test_the_737_maxs_seatbelt_sign_is_read_the_right_way_round():
    """Its three-way switch is 0 on, 1 auto, 2 off: read as on/off, the cabin said "the seatbelt sign's off" as it went
    on for the descent, and never served drinks with it off in the cruise."""
    from localtc.crew.cabin_service import CabinService
    from localtc.crew.profiles import for_aircraft, load_all
    from localtc.bus import EventBus
    from localtc.sim_api import AircraftSystems, AircraftVars

    profile = for_aircraft(load_all(), "737 Max 8 Passengers", "N738B")
    assert "CABIN SEATBELTS ALERT SWITCH" in profile.watch
    service = CabinService.__new__(CabinService)
    service._profile, service._vars = profile, {}
    service._as_read(AircraftVars(t=1.0, values={"CABIN SEATBELTS ALERT SWITCH": 0.0}))
    assert service._as_read(AircraftSystems(t=1.0, seatbelt=False)).seatbelt is True  # on
    service._as_read(AircraftVars(t=2.0, values={"CABIN SEATBELTS ALERT SWITCH": 2.0}))
    assert service._as_read(AircraftSystems(t=2.0, seatbelt=True)).seatbelt is False  # off
    assert EventBus  # (the service is built by the app with its bus)


def test_a_frequency_read_back_with_zeros_put_in_is_still_it():
    from localtc.atc_core.readback.extract import values_equal

    assert values_equal("frequency", "124.005", "124.5")  # "one two four decimal five", written "124.005"
    assert not values_equal("frequency", "124.05", "124.5")


def test_a_reworded_correction_doesnt_name_another_controller():
    import json

    import pytest

    from localtc.atc_core.llm.phrase import PhraseError, check_reworded

    with pytest.raises(PhraseError):
        check_reworded(json.dumps({"reply": "Southwest 853, negative, frequency 124.5, contact Cleveland Approach."}),
                       "Negative, frequency 124.5.", ("Southwest 853",))


def test_no_have_a_good_flight_at_the_end_of_it():
    from test_atc_operations import engine_at_kbfi

    engine = engine_at_kbfi()
    engine.state.phase = "CRUISE"
    assert not engine._ending()
    engine.state.phase = "TAXI_IN"
    assert engine._ending()


def test_an_altitude_given_outright_ends_descend_via():
    """Approach's "descend and maintain 7,000" (the arrival's own bottom) had the copilot still calling the arrival's
    restrictions missed: the "descend via" was never over."""
    from test_atc_operations import CENTER, engine_at_kbfi

    engine = engine_at_kbfi()
    engine._via_floor = 7000
    engine._schedule(0.0, "common.descend", {"altitude": 7000}, CENTER, delay=False)
    for t in range(1, 40):
        engine._flush(float(t))
    assert engine._via_floor is None
