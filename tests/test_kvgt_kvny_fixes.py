"""A TBM from North Las Vegas to Van Nuys: "past your descent point" down an arrival flown to its altitudes, and a climb
the copilot said it had asked for and hadn't."""

import json

import pytest
from msgspec.structs import replace
from test_crew_monitor import crew, said
from test_crew_requests import Backend
from test_engine import parked_engine

from localtc.atc_core.engine import AtcEngine, EngineConfig
from localtc.atc_core.route import Route, RouteFix
from localtc.crew import speech_acts
from localtc.crew.commands import Command
from localtc.crew.model import CALLED_ATC, CrewModel
from localtc.crew.pm import LEVEL_CALLS
from localtc.sim_api import ArrivalData, IntercomHeard, OwnshipState, Transcript
from localtc.sim_api.events import ArrivalLeg

# The JANNY5 as the navdata has it: the KREME transition, then the common part.
JANNY5 = (
    ("KREME", 34.919033, -116.217961, "at", 24000, "KREME"), ("DNUTT", 34.787394, -116.556672, "at", 23000, "KREME"),
    ("JOHHN", 34.773058, -116.705389, "at", 22000, "KREME"), ("BASAL", 34.757775, -116.861831, "", 0, "KREME"),
    ("DYVER", 34.695997, -117.462519, "below", 19000, "KREME"), ("CHKNZ", 34.678933, -117.622847, "", 0, "KREME"),
    ("KOPLE", 34.653306, -117.863583, "at", 14000, "KREME"), ("PMD", 34.631397, -118.063822, "below", 13000, "KREME"),
    ("JANNY", 34.566239, -118.356219, "at", 8000, ""), ("PUCCK", 34.549167, -118.432222, "at", 8000, ""),
    ("EIFEL", 34.536, -118.490778, "above", 7000, ""), ("UMBER", 34.480342, -118.516025, "above", 6000, ""),
)


@pytest.fixture
def engine() -> AtcEngine:
    engine = AtcEngine(EngineConfig(callsign="N149B", origin="KVGT", destination="KVNY", star="JANNY5", cruise_ft=24000, seed=3))
    engine.handle(ArrivalData(t=0.0, airport="KVNY", name="JANNY5", legs=tuple(
        ArrivalLeg(fix=f, lat=lat, lon=lon, altitude=kind, alt1_ft=alt, transition=way) for f, lat, lon, kind, alt, way in JANNY5)))
    engine.route = Route((RouteFix("TOD", 34.934474, -116.143766, 26000, "CRZ"),
                          *(RouteFix(f, lat, lon, alt, "DSC", via="JANNY5") for f, lat, lon, _, alt, _ in JANNY5)))
    return engine


def own(lon: float, alt: float, lat: float = 34.71) -> OwnshipState:
    return OwnshipState(t=10.0, lat=lat, lon=lon, alt_msl_ft=alt, alt_indicated_ft=alt, alt_agl_ft=alt - 3000, altimeter_inhg=29.92,
                        hdg_mag=253, hdg_true=265, ias_kt=170, gs_kt=245, vs_fpm=-290, on_ground=False, squawk="6304",
                        xpdr_mode="alt", com1_mhz=125.1, com2_mhz=121.5)


@pytest.mark.parametrize(("lon", "alt"), [(-116.94, 21170), (-117.14, 20300), (-117.34, 19450)])
def test_on_the_arrivals_own_steps_isnt_late(engine, lon, alt):
    """Where ATC said "past your descent point" and "well above the descent profile", twice."""
    assert engine._late_for_star(own(lon, alt)) is False


def test_too_high_for_an_altitude_ahead_on_it_is(engine):
    assert engine._late_for_star(own(-117.34, 24000)) is True  # six miles from DYVER's 19,000, still at FL240
    assert engine._late_for_star(own(-117.48, 24000, lat=34.694)) is True  # past it, and KOPLE's 14,000 twenty miles on


def test_off_the_arrival_the_plans_descent_counts(engine):
    engine.state.assignments.heading = 250
    assert engine._late_for_star(own(-117.34, 24000)) is None


# --- the copilot asks for another level ------------------------------------------------------------------------------

@pytest.mark.parametrize(("words", "command"), [
    ("Requesting climb.", Command("radio", "climb")), ("Request a climb to FL240", Command("radio", "climb", "24000")),
    ("Make a radio call to request FL240", Command("radio", "level", "24000")),
    ("get us higher", Command("radio", "climb")), ("ask for lower", Command("radio", "descent")),
    ("I'd like to request a climb to one seven thousand", Command("radio", "climb", "17000")),
    ("get us down to 8,000", Command("radio", "descent", "8000")),
    ("ask center for a climb to flight level two six zero", Command("radio", "climb", "26000")),
])
def test_a_climb_asked_for(words, command):
    reading = speech_acts.read(words, 0.9)
    assert (reading.act, reading.commands) == ("command", (command,))


@pytest.mark.parametrize("words", ["should we request a climb?", "did you request the climb?", "don't request a climb",
                                   "request direct KREME", "get the climb checklist", "request higher speed", "Get up.",
                                   "I already requested a climb", "get the lower ECAM", "ask for the lower minimums", "get altitude 10,000",
                                   "set altitude 24000", "get the gear down"])
def test_not_a_climb_to_ask_for(words):
    reading = speech_acts.read(words, 0.9)
    assert reading.act == "negation" or not any(c.action == "radio" and c.value in LEVEL_CALLS for c in reading.commands)


@pytest.mark.parametrize("mode", ["full", "assist", "off"])
@pytest.mark.parametrize(("words", "asked"), [("Request a climb to FL240", "request climb FL240"),
                                              ("Make a radio call to request FL240", "request climb FL240"),
                                              ("Requesting climb.", "request climb"), ("request 12,000", "request descent 12,000")])
def test_the_copilot_asks_atc(mode, words, asked):
    engine, parked = parked_engine()
    pm = crew(engine, radio_mode=lambda: mode)
    up = replace(parked, on_ground=False, alt_indicated_ft=17000.0, alt_msl_ft=17000.0, alt_agl_ft=14000.0, ias_kt=170.0, gs_kt=230.0)
    out = pm.observe(replace(up, t=1.5)) + pm.observe(IntercomHeard(t=2.0, text=words, confidence=0.9))
    for t in (3.0, 9.0, 12.0):
        out += pm.observe(replace(up, t=t))
    calls = [o for o in out if isinstance(o, Transcript)]
    assert "Asking." in said(out)
    assert len(calls) == 1 and calls[0].source == "copilot" and calls[0].text.endswith(", " + asked)


def test_on_the_ground_there_is_no_climb_to_ask_for():
    engine, parked = parked_engine()
    pm = crew(engine, radio_mode=lambda: "full")
    pm.observe(replace(parked, t=1.0))
    assert said(pm.observe(IntercomHeard(t=2.0, text="request a climb", confidence=0.9))) == ["We're still on the ground."]


def test_a_call_it_didnt_make_isnt_said_made():
    """"Climb requested.", "Radio call to request FL240.": the model's words, and nothing had gone out."""
    for claim in ("Climb requested.", "Requesting it now.", "I've asked them for it."):
        engine, _ = parked_engine()
        pm = crew(engine)
        pm.model = CrewModel(Backend([json.dumps({"kind": "reply", "reply": claim})]), mode="llm")
        out = pm.observe(IntercomHeard(t=2.0, text="Requesting.", confidence=0.9))
        assert said(out) == ["I haven't called them. What do you want me to ask for?"], claim


def test_a_call_it_did_make_may_be_said():
    engine, _ = parked_engine()
    pm = crew(engine)
    pm.model = CrewModel(Backend([json.dumps({"kind": "reply", "reply": "Climb requested."})]), mode="llm")
    pm.observe(Transcript(t=1.0, text="Las Vegas Departure, N149B, request climb FL240", source="copilot"))
    assert "Climb requested." in said(pm.observe(IntercomHeard(t=9.0, text="Any word from them.", confidence=0.9)))


@pytest.mark.parametrize("words, claim", [("climb requested.", True), ("altitude 5,000 set as requested.", False),
                                          ("that's the level you requested.", False)])
def test_what_was_asked_of_the_copilot_is_no_radio_call(words, claim):
    assert bool(CALLED_ATC.search(words)) is claim
