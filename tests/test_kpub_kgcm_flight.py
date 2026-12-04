"""Regressions from a VFR flight in a Cessna 404 out of Pueblo (2026-11-27), with no flight plan: the pilot decided on the
way, and landed at Claremore. Replayed with the pilot's recorded transcripts and the grammar alone.
"""

from pathlib import Path

import pytest

from localtc.config import load_config, with_recorded
from localtc.replay import Recording
from localtc.scenario import Scenario, ScenarioMeta, run

FLIGHT = Path(__file__).parent / "fixtures" / "real_kpub_kgcm"


@pytest.fixture(scope="module")
def flight():
    cfg = with_recorded(load_config(), Recording(FLIGHT).header.config)
    scenario = Scenario(scenario=ScenarioMeta(recording=str(FLIGHT)), flight=cfg.flight, atc=cfg.atc)
    return run(scenario, FLIGHT, recording=FLIGHT, recorded_pilot=True, copilot="full")


@pytest.fixture(scope="module")
def pilot_only():
    """The pilot's own calls and tuning, no copilot on the radio: whichever frequency the replayed copilot tuned first
    (the tower, a few seconds before the pilot did) it holds, and the pilot's later calls follow it."""
    cfg = with_recorded(load_config(), Recording(FLIGHT).header.config)
    scenario = Scenario(scenario=ScenarioMeta(recording=str(FLIGHT)), flight=cfg.flight, atc=cfg.atc)
    return run(scenario, FLIGHT, recording=FLIGHT, recorded_pilot=True)


def atc(lines: list[str]) -> list[str]:
    return [line for line in lines if " ATC " in line]


def test_saying_vfr_with_no_plan_makes_the_flight_vfr(flight):
    assert flight.engine.state.flight.rules == "VFR"


def test_flight_following_is_answered(pilot_only):
    # Every "request flight following" went unanswered: no reply at all, not even "say again".
    asked = next(i for i, line in enumerate(pilot_only.lines) if "Request flight following VFR to the south" in line)
    answer = next(line for line in pilot_only.lines[asked + 1:] if " ATC " in line)
    assert "Denver Departure" in answer and "squawk" in answer, answer


def test_no_minimum_altitude_alert_for_a_vfr_flight(flight):
    assert not any("low altitude alert" in line for line in atc(flight.lines))


def test_no_one_sends_the_flight_to_a_tower_hundreds_of_miles_back(flight):
    # Kansas City Center, near Tulsa: "contact Pueblo Tower 119.1", three times.
    assert not any("Kansas City Center" in line and "Pueblo Tower" in line for line in atc(flight.lines))


def test_naming_the_airport_on_the_way_in_makes_it_the_destination(pilot_only):
    assert pilot_only.engine.state.flight.destination == "KGCM"


def test_ground_keeps_the_flight_at_a_runway_it_crosses_on_the_way(flight):
    # Holding short of 35 on the way to 08R, it was sent to tower and cleared for takeoff on 08R from there.
    crossing = next(i for i, line in enumerate(flight.lines) if "cross runway 35" in line)
    assert not any("contact Pueblo Tower" in line for line in flight.lines[:crossing])
    assert not any("cleared for takeoff" in line for line in flight.lines[:crossing])


def test_the_copilot_doesnt_call_its_own_airport_inbound_on_the_climb_out(flight):
    assert not any("inbound for landing" in line and "Pueblo Tower" in line for line in flight.lines)


def test_no_inbound_call_with_runway_none(flight):
    assert not any("runway None" in line for line in flight.lines)
