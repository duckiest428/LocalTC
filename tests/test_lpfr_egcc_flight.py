"""Regressions from a BlueBird 757 flight Faro -> Manchester (2026-11-28), callsign IEA482 from SimBrief and "ASPRO" in the
sim. Replayed with the pilot's recorded transcripts, the copilot on the radio as it was, and the grammar alone.
"""

from pathlib import Path

import pytest

from localtc.atc_core.airspace import Airspace
from localtc.atc_core.readback.questions import question_topic
from localtc.config import load_config, with_recorded
from localtc.replay import Recording
from localtc.scenario import Scenario, ScenarioMeta, run

FLIGHT = Path(__file__).parent / "fixtures" / "real_lpfr_egcc"


@pytest.fixture(scope="module")
def flight():
    cfg = with_recorded(load_config(), Recording(FLIGHT).header.config)
    scenario = Scenario(scenario=ScenarioMeta(recording=str(FLIGHT)), flight=cfg.flight, atc=cfg.atc)
    return run(scenario, FLIGHT, recording=FLIGHT, recorded_pilot=True, recorded_copilot=True)


def atc(lines: list[str]) -> list[str]:
    return [line for line in lines if " ATC " in line]


def test_lisbon_has_a_centre():
    # VATSpy lists "Lisboa Military" first for LPPC: the whole FIR was dropped as military.
    area = Airspace.load().center_at(37.02, -7.97)
    assert area is not None and area.name == "Lisboa Control"


def test_out_of_faro_its_lisbon_not_the_destinations_centre(flight):
    assert not any("Scottish" in line for line in atc(flight.lines))
    assert any("Lisboa Control" in line for line in atc(flight.lines))


def test_the_cleared_altitude_is_answered():
    assert question_topic("London Control, what am I cleared down to? Aspero 482.") == "altitude"


def test_unable_to_a_traffic_call_is_no_contact(flight):
    asked = next(i for i, line in enumerate(flight.lines) if "Visibility to low, unable" in line)
    assert not any("visibility not available" in line for line in flight.lines[asked:asked + 4])


def test_an_airliner_taxis_to_a_gate_not_the_general_aviation_apron(flight):
    assert not any("general aviation" in line for line in atc(flight.lines))


def test_an_airline_code_localtc_doesnt_know_takes_the_sims_callsign(flight):
    cs = flight.engine.state.flight.callsign
    assert cs.ident == "IEA482" and cs.telephony.upper() == "ASPRO" and cs.is_airline
