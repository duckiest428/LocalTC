"""Regressions from an IFR flight in a Cessna 404 out of Claremore for Millington (2026-12-03) that diverted for fuel
over Arkansas: a direct ATC gave turned down, the airports the pilot named ignored, the one ATC offered and the pilot
took swapped for another, the fire trucks for a fuel stop, and an emergency declared by "emergency equipment not
necessary". Replayed with the pilot's recorded transcripts and the grammar alone."""

from pathlib import Path

import pytest

from localtc.config import load_config, with_recorded
from localtc.replay import Recording
from localtc.scenario import Scenario, ScenarioMeta, run

FLIGHT = Path(__file__).parent / "fixtures" / "real_kgcm_divert"


@pytest.fixture(scope="module")
def flight():
    cfg = with_recorded(load_config(), Recording(FLIGHT).header.config)
    scenario = Scenario(scenario=ScenarioMeta(recording=str(FLIGHT)), flight=cfg.flight, atc=cfg.atc)
    return run(scenario, FLIGHT, recording=FLIGHT, recorded_pilot=True, copilot="full")


def atc(lines: list[str]) -> list[str]:
    return [line for line in lines if " ATC " in line]


def answer_to(flight, said: str) -> str:
    asked = next(i for i, line in enumerate(flight.lines) if said in line and "PILOT" in line)
    return next(line for line in flight.lines[asked + 1:] if " ATC " in line)


def test_taking_the_direct_atc_gave_round_the_weather_is_not_unable(flight):
    # "Advise when able to proceed direct BRBBQ" - "We are direct BRBBQ" - "unable", twice.
    assert "unable" not in answer_to(flight, "We are direct BRBBQ")


def test_the_airport_offered_is_the_one_the_pilot_takes(flight):
    # "The nearest suitable airport is Searcy County, 9 miles north" - "I will take CRC County, 9 miles north" - vectors
    # to Ozark-Franklin County, 63 miles away.
    answer = answer_to(flight, "I will take CRC County")
    assert "Searcy County" in answer and "Ozark" not in answer, answer
    assert not any("Ozark" in line for line in atc(flight.lines))


def test_a_diversion_for_fuel_gets_no_fire_trucks(flight):
    assert not any("emergency equipment will be standing by" in line for line in atc(flight.lines))


def test_saying_the_equipment_isnt_needed_declares_no_emergency(flight):
    for said in ("Emergency equipment, not necessary", "Negative on an emergency"):
        assert "nature of emergency" not in answer_to(flight, said)
    assert "emergency" not in flight.engine.state.flags


def test_an_airport_named_by_its_spelled_code_is_asked_for_not_another_offered(flight):
    # "Divert to Batesville Regional Airport, Kilo Bravo Victor X-ray": "the nearest suitable airport is Huntsville",
    # and "Regional" made it Millington Regional Jetport, the destination. (KBVX's layout isn't in the recording: ATC
    # waits for it, never offering another at once.)
    assert "stand by" in answer_to(flight, "divert to Batesville Regional Airport")


def test_four_charlie_tango_is_this_flights_callsign(flight):
    # "Kansas City Center, I will take CRC County 9 miles north runway 5. 4 Charlie Tango": "Station calling, say again
    # your callsign" (County is an airline's name, and County 9 another flight).
    assert not any("say again your callsign" in line for line in atc(flight.lines))
