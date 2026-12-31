"""The copilot: readbacks, frequency changes and (in full mode) every call.

Whole-flight behaviour is pinned by tests/scenarios/copilot_*.golden.txt.
"""

import asyncio
from pathlib import Path

import msgspec

from localtc.airports import load_airport_dir
from localtc.atc_core.engine import AtcEngine, EngineConfig
from localtc.atc_core.service import AtcService
from localtc.bus import EventBus
from localtc.copilot import Copilot, Note, Say, Tune
from localtc.replay import Recording
from localtc.scenario import Scenario, run
from localtc.sim_api import (
    AirportData,
    AtcAlert,
    AtcTransmission,
    OwnshipState,
    SetComFrequency,
    SIM_EVENT_TYPES,
    Transcript,
)

FIXTURES = Path(__file__).parent / "fixtures"
FLIGHT = FIXTURES / "ifr_kpae_kbfi"


def test_tune_expands_25khz_channel_names():
    assert Tune(0.0, 120.42).hz == 120_425_000
    assert Tune(0.0, 119.3).hz == 119_300_000
    assert Tune(0.0, 120.43).hz == 120_430_000  # an 8.33 kHz channel stays itself


def test_assist_mode_reads_back_and_changes_frequency_but_makes_no_calls():
    scenario = msgspec.convert({
        "scenario": {"recording": str(FLIGHT), "airports": [str(FIXTURES / "airports")], "end_t": 400},
        "flight": {"destination": "KBFI", "cruise_ft": 5000, "callsign": "N172LT"},
        "atc": {"seed": 7},
        "pilot": [
            {"when": {"phase": "PARKED", "after_s": 5}, "tune": "clearance",
             "say": "Paine Clearance, {callsign}, IFR to Boeing Field, ready to copy"},
            {"when": {"phase": "PARKED", "cleared": "ifr"}, "tune": "ground", "delay_s": 5,
             "say": "Paine Ground, {callsign_short}, ready to taxi"},
        ],
    }, Scenario)
    lines = run(scenario, Path.cwd(), copilot="assist").lines
    pilot = [line.split(": ", 1)[1] for line in lines if " PILOT " in line]
    assert pilot == [
        "Paine Clearance, november one seven two lima tango, IFR to Boeing Field, ready to copy",
        "Cleared to Boeing Field as filed, climb and maintain five thousand, departure one two four point six seven "
        "five, squawk three two six zero, Cessna two lima tango.",
        "Paine Ground, Cessna two lima tango, ready to taxi",
        # (Not delivery's "contact ground when ready" read back on ground's frequency: the pilot was there first.)
        "Runway three four left at alpha one, taxi via charlie, alpha, alpha one, Cessna two lima tango.",
        "Paine Tower one two zero point two, Cessna two lima tango.",  # the handoff at the hold short line
    ]
    assert any("TUNE      COM1 120.2" in line for line in lines)  # tuned tower for the pilot
    assert not any("ready for departure" in line for line in lines)  # but the call to tower is the pilot's


def test_a_radio_slow_to_change_is_given_time_before_the_call_is_skipped():
    from localtc.atc_core.facilities import Facility

    copilot = Copilot(AtcEngine(EngineConfig(callsign="N172LT")), mode="full", delay_s=(1.0, 1.0))
    copilot._push("say", 0.0, text="Paine Tower, holding short", facility=Facility("tower", "Paine Tower", 120.2), pause=0.0)
    done = [(t, action) for t in range(30) for action in copilot.due(float(t))]
    assert [type(a) for _, a in done] == [Tune, Tune, Note]  # set again twice, then given up
    assert done[-1][0] >= 10 and "never reached Paine Tower" in done[-1][1].text


def test_the_copilot_stops_repeating_itself():
    engine = AtcEngine(EngineConfig(callsign="N172LT"))
    copilot = Copilot(engine, mode="assist", delay_s=(1.0, 1.0))
    copilot._last_said = "Paine Tower one two zero point two, Cessna two lima tango."
    said = []
    for n in range(4):
        copilot.observe(AtcTransmission(t=10.0 * n, station="Paine Tower", frequency_mhz=120.2, text="say again",
                                        instruction_id="common.say_again"))
        said += copilot.due(10.0 * n + 5)
    assert [type(a) for a in said] == [Say, Say, Note, Note]


def test_the_service_carries_out_the_copilots_actions():
    """Live wiring: Say becomes a Transcript on the bus, Tune becomes a SetComFrequency sim command."""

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
        heard = bus.subscribe(Transcript, AtcTransmission, AtcAlert)
        task = asyncio.create_task(service.run())
        com1 = None
        for event in Recording(FLIGHT).events():
            if not isinstance(event, SIM_EVENT_TYPES) or event.t > 40:
                continue
            if isinstance(event, OwnshipState):
                tuned = [c for c in source.commands if isinstance(c, SetComFrequency)]
                com1 = tuned[-1].hz / 1e6 if tuned else com1  # the sim follows the tune command
                event = msgspec.structs.replace(event, com1_mhz=com1 or event.com1_mhz)
            bus.publish(event)
            # Each event handled (and its tune sent) before the next: fed faster than the service works, a slow
            # machine had the recording move on with the radio not yet tuned.
            while not service._inputs._queue.empty():
                await asyncio.sleep(0)
            await asyncio.sleep(0)
        await asyncio.sleep(0.05)
        bus.close()
        await task
        return source.commands, [e async for e in heard]

    commands, events = asyncio.run(main())
    assert [c.hz for c in commands if hasattr(c, "hz")][:2] == [127_250_000, 121_800_000]  # clearance delivery, then ground
    pilot = [e.text for e in events if isinstance(e, Transcript)]
    assert pilot[0] == "Paine Clearance, N172LT, IFR to Boeing Field, with information Oscar, ready to copy"
    assert pilot[1].startswith("Cleared to Boeing Field as filed")
    assert any(isinstance(e, AtcTransmission) and (e.instruction_id or "").startswith("ground.taxi_out") for e in events)


def test_how_do_you_read_after_an_unread_handoff_gets_the_readback_alone():
    """Tower asked "how do you read?" about a handoff nobody had read back: the copilot said the readback and "loud
    and clear" at once, over each other."""
    from localtc.atc_core.facilities import Facility
    from localtc.atc_core.readback.interpreter import PendingReadback
    from localtc.atc_core.session import IssuedInstruction

    engine = AtcEngine(EngineConfig(callsign="N172LT"))
    tower = Facility("tower", "Paine Tower", 120.2, "KPAE")
    departure = Facility("departure", "Seattle Departure", 124.675)
    slots = {"station": departure.station, "frequency": departure.mhz, "callsign": engine._callsign()}
    engine.state.issued["tower.handoff_departure"] = IssuedInstruction("tower.handoff_departure", slots, tower, 10.0)
    engine.state.pending = PendingReadback("tower.handoff_departure", "tower", {"frequency": departure.mhz},
                                           ("frequency",), issued_t=10.0)
    copilot = Copilot(engine, mode="full", delay_s=(1.0, 1.0))
    copilot._answered.add(("tower.handoff_departure", 10.0))  # (heard in assist: the pilot's to read back)
    copilot.observe(AtcTransmission(t=50.0, station="Paine Tower", frequency_mhz=120.2, text="how do you read?",
                                    instruction_id="common.how_read"))
    said = [a.text for a in copilot.due(60.0) if isinstance(a, Say)]
    assert len(said) == 1 and "Seattle Departure" in said[0]  # the readback, and only that


def test_back_with_a_controller_left_earlier_the_copilot_checks_in_again():
    """Boston sent the flight back to New York: the copilot skipped the check-in (it had talked to New York before), and
    the flight crossed the Atlantic unannounced."""
    engine = AtcEngine(EngineConfig(callsign="SWR9"))
    copilot = Copilot(engine, mode="full")
    engine._checked_in = {"New York Center"}
    engine._checkin_t = {"New York Center": 7475.0}
    engine._left_at = {"New York Center": 7850.0}
    assert not copilot._still_checked_in("New York Center")
    engine._checkin_t["New York Center"] = 10230.0
    assert copilot._still_checked_in("New York Center")


def test_contact_tower_when_established_waits_for_the_localiser():
    """ "... contact Zurich Tower when established": not called straight after the readback, 30 miles out."""
    from localtc.atc_core.facilities import Facility

    engine = AtcEngine(EngineConfig(callsign="SWR9"))
    copilot = Copilot(engine, mode="full")
    assert copilot._on_establishing("approach.cleared_star_descend_tower")
    assert not copilot._on_establishing("approach.handoff_tower")
    tower = Facility("tower", "Zurich Tower", 127.755, "LSZH")
    copilot._when_established = (tower, 100.0)
    copilot._established_handoff(200.0)  # no final yet
    assert copilot._when_established is not None and not copilot._queue
    copilot._established_handoff(800.0)  # never established, ten minutes on: over to tower anyway
    assert copilot._when_established is None and [q.kind for q in copilot._queue] == ["tune", "checkin"]


def test_a_corrected_taxi_route_is_read_back_as_written():
    """ "Negative, taxi via I, GATE4, ... LB": the copilot's answer was "Taxi via i, gate4, ... lb" (capitalize()
    lowercased the rest), and it was heard as a wrong readback."""
    from types import SimpleNamespace

    engine = AtcEngine(EngineConfig(callsign="N172LT"))
    copilot = Copilot(engine, mode="full", delay_s=(1.0, 1.0))
    copilot._evaluated["ground.taxi_out"] = SimpleNamespace(mismatched={"taxi_route": "I"}, missing=[])
    words = copilot._correction("ground.taxi_out", {"taxi_route": ("I", "GATE4", "LB"), "runway": "32R"})
    assert words is not None and words.startswith("T") and "I, GATE4, LB" in words, words
