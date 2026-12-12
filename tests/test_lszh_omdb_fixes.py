"""Zurich to Dubai in the A380: the marks of that flight."""

from dataclasses import replace

import pytest

from localtc.atc_core import procedures
from localtc.atc_core.chatter import Chatter, Other, Scene
from localtc.atc_core.phraseology import TemplateLibrary
from localtc.atc_core.readback import extract
from localtc.atc_core.readback.normalize import normalize
from localtc.atc_core.readback.written import with_expected, with_procedure
from localtc.atc_core.values import Callsign, Phrase
from localtc.sim_api import ArrivalLeg, ArrivalProcedure


def arrival(name: str, runway: str) -> ArrivalProcedure:
    return ArrivalProcedure(name=name, legs=tuple(ArrivalLeg(fix=f, transition=f"RW{runway}", lat=25.0, lon=55.0)
                                                  for f in ("VUTEB", "LOVOK", name[-1] * 3)))


DUBAI = (arrival("VUTE3B", "12L"), arrival("VUTE4C", "30L"), arrival("VUTE4D", "30L"))


def test_the_filed_star_in_another_cycle_is_the_one_flown():
    """Filed VUTE3D (round the south); the sim's navdata has VUTE4D. "Cleared VUTE4C" (round the north) instead: the
    live map's waypoints on the other side from the FMC's, and vectors with the arrival's waypoints still ahead."""
    assert procedures.star_for_runway(DUBAI, "30L", "VUTE3D", ("VUTEB",)).name == "VUTE4D"
    assert procedures.star_for_runway(DUBAI, "30L", "VUTE3B", ("VUTEB",)).name == "VUTE4C"  # another runway's: as before
    assert procedures._revision("WYNDE4", "WYNDE3") and not procedures._revision("WYNDE3", "WYNDE3")


def test_the_sid_is_shown_as_given_however_it_was_heard():
    said = "Clared to Dubai International via the DG1 pop-up departure. Expect runway 32. Climb maintain 9,000. Departure " \
           "frequency 125.955."
    shown = with_procedure(with_expected(said, "FL350", 16), "DEGE1P")
    assert "via the DEGE1P departure. Expect runway 32. Climb maintain 9,000. Departure frequency" in shown
    assert with_procedure("cleared vute four charlie arrival", "VUTE4C") == "cleared VUTE4C arrival"


def test_a_level_read_back_alone_is_the_readback():
    """ "170, Emirates 86" for FL170: "read back the altitude" ("bruh i just did")."""
    assert extract.altitudes(normalize("170 Emirates 86."), 17000) == [17000]
    assert extract.altitudes(normalize("Emirates 170, roger"), 17000) == []


def test_one_greeting():
    from localtc.atc_core.personality import greet

    said = "Emirates 86, Doha Control, good day."
    assert greet(said, "Emirates 86", "Doha Control", "good morning") == said
    assert "good morning" in greet("Emirates 86, Doha Control, radar contact.", "Emirates 86", "Doha Control", "good morning")


@pytest.fixture
def other() -> Other:
    return Other(7, Callsign.named("UAE232"), "level", 36000, gs_kt=480.0)


def test_only_one_just_come_in_checks_in_with_a_centre(other):
    """AZO 3088 checked in with Bahrain from the middle of its airspace."""
    chat = Chatter(TemplateLibrary.load(), 3)
    scene = Scene("center", "Bahrain Radar")
    assert any(k == "checkin" for k, *_ in chat._options(scene, other))
    assert not any(k == "checkin" for k, *_ in chat._options(scene, replace(other, new=False)))


def test_traffic_is_called_to_the_others_too_once_and_a_handoff_is_the_last_of_them(other):
    chat = Chatter(TemplateLibrary.load(), 3)
    words = Phrase("2 o'clock, 4 miles, opposite direction, FL350, Boeing 777", "two o'clock, four miles")
    scene = Scene("center", "Bahrain Radar", others=[replace(other, new=False, traffic=words, trip_nm=100.0)])
    lines = chat.exchange(scene)
    assert "traffic" in lines[0].text and "Boeing 777" in lines[0].text and len(lines) == 2
    assert chat.exchange(scene) == []  # said once
    onward = replace(other, new=False, trip_nm=100.0, onward=("Doha Control", 132.85))
    assert "Doha Control" in chat.exchange(Scene("center", "Bahrain Radar", others=[onward]))[0].text
    assert chat.exchange(Scene("center", "Bahrain Radar", others=[onward])) == []  # on the next one's frequency


def test_their_readbacks_are_in_figures(other):
    chat = Chatter(TemplateLibrary.load(), 3)
    line = chat._read_back("approach.turn_descend", {"callsign": other.callsign, "turn": "left", "heading": 119, "altitude": 7000},
                           "Emirates 232 heavy")
    assert "119" in line.text and "7,000" in line.text and "one one niner" in line.spoken


def test_a_landed_one_is_told_the_taxiway_it_vacates_onto():
    from test_traffic_ground import RJTT

    from localtc.atc_core.airport.geometry import AirportGeometry
    from localtc.atc_core.airport.taxi_route import TaxiGraph

    graph = TaxiGraph(AirportGeometry(RJTT))
    node, edge = next((n, e) for n, es in graph.edges.items() for e in es if e.name and not e.runway and e.length > 60)
    a, b = graph.positions[node], graph.positions[edge.to]
    lat, lon = graph.geometry.frame.to_latlon((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    assert graph.taxiway_at(lat, lon) == edge.name
