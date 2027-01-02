"""From Tacoma Narrows towards Portland and back: what the copilot wasn't asked to say on the radio, what it said that was no
longer so, a callsign's digits taken for an altitude; and the rules for a call that needs no answer."""

import json

import pytest

from localtc.atc_core.diversion import VECTOR_UNTIL_NM
from localtc.atc_core.engine import CANT_DIRECT, TAIL_ASKED, GrammarInterpreter, InterpretContext
from localtc.atc_core.llm.phrase import check_reworded
from localtc.atc_core.route import RouteFix
from localtc.atc_core.session import Callsign, Exchange
from localtc.crew.commands import Command
from localtc.crew import speech_acts
from localtc.sim_api import IntercomHeard, Transcript
from test_klax_ksea_fixes import DEPARTURE, flying  # noqa: F401 - a fixture
from test_kalw_ktiw_fixes import KTIW, Flight
from test_kvgt_kvny_fixes import crew, parked_engine, replace, said


@pytest.mark.parametrize("words, what", [
    ("Request direct Portland International", "direct Portland International"), ("Request the ILS", "the ILS"),
    ("can you request the ILS please", "the ILS"), ("request the RNAV 17", "the RNAV 17"), ("request vectors", "vectors"),
    ("request runway 35", "runway 35"), ("get us direct OLM", "direct OLM"), ("request to divert to KTIW", "to divert to KTIW"),
])
def test_what_the_captain_asks_the_copilot_to_request(words, what):
    reading = speech_acts.read(words, 0.9)
    assert (reading.act, reading.commands) == ("command", (Command("radio", "ask", what),))


@pytest.mark.parametrize("words", ["should we request the ILS?", "did you request direct OLM", "request the ILS frequency",
                                   "get the ILS tuned", "request the altimeter", "ask for 2000 pounds of fuel"])
def test_not_something_to_request(words):
    assert not any(c.action == "radio" for c in speech_acts.read(words, 0.9).commands)


def test_the_copilot_requests_it_on_the_radio():
    engine, parked = parked_engine()
    pm = crew(engine, radio_mode=lambda: "full")
    up = replace(parked, on_ground=False, alt_indicated_ft=17000.0, alt_msl_ft=17000.0, alt_agl_ft=14000.0, ias_kt=170.0, gs_kt=230.0)
    out = pm.observe(replace(up, t=1.5)) + pm.observe(IntercomHeard(t=2.0, text="Request the ILS", confidence=0.9))
    for t in (3.0, 9.0, 12.0):
        out += pm.observe(replace(up, t=t))
    calls = [o.text for o in out if isinstance(o, Transcript)]
    assert "Asking." in said(out) and len(calls) == 1 and calls[0].endswith("request ILS.")


@pytest.mark.parametrize("text, altitude, assigned", [
    ("Seattle Approach, N900SB, 16,900 descending 8,000, with information November", 16900, 8000),
    ("Seattle Departure, N900SB, 1,700 climbing 4,000", 1700, 4000), ("Seattle Center, N900SB, level 17,000", 17000, 17000),
])
def test_a_callsigns_digits_are_no_altitude(text, altitude, assigned):
    heard = GrammarInterpreter().interpret(text, None, InterpretContext(callsign=Callsign.named("N900SB")))
    assert heard.intent == "checkin" and (heard.values.get("altitude"), heard.values.get("assigned")) == (altitude, assigned)


@pytest.mark.parametrize("text, callsign, runway", [
    ("request RNAV 35, N900SB", "N900SB", "35"), ("request the ILS 16 right", "N900SB", "16R"), ("request RNAV zulu 17", "N900SB", "17"),
    ("request ILS, 2LT", "N172LT", None), ("request the ILS, N900SB", "N900SB", None), ("request runway 17, 2LT", "N172LT", "17"),
    ("request visual, 10 miles out", "N900SB", None),
])
def test_a_runway_asked_for_without_the_word(text, callsign, runway):
    heard = GrammarInterpreter().interpret(text, None, InterpretContext(callsign=Callsign.named(callsign)))
    assert (heard.intent, heard.values.get("runway")) == ("request_runway", runway)


@pytest.mark.parametrize("atc, pilot", [
    ("United 149, expect visual approach runway 17.", "ILS runway 17, United 149"),
    ("United 149, expect ILS runway 16R approach.", "ILS runway 16L approach, United 149"),
    ("United 149, climb and maintain 17,000.", "descend and maintain 17,000, United 149"),
])
def test_another_approach_runway_or_way_is_no_echo(flying, atc, pilot):  # noqa: F811
    flying.state.exchanges.append(Exchange(10.0, "atc", "departure", atc))
    assert not flying._echoes_atc(pilot, DEPARTURE, 20.0)


def test_the_ils_asked_for_is_the_ils_given():
    flight = Flight(110, 30, 9000)
    flight.engine._scheduled.clear()
    flight.engine.state.pending = None
    approach = flight.engine._set_arrival("17", "ILS", flight.own)
    assert approach is not None and approach.kind == "ILS"


def test_a_tailwind_is_not_the_tail():
    assert not TAIL_ASKED.search("can we get another runway, the tail wind is too much")
    assert CANT_DIRECT.search("unable direct")


def test_17000_is_never_a_flight_level():
    scripted = "cleared to Portland as filed, expect 17,000 one zero minutes after departure, squawk 5412"
    reply = json.dumps({"reply": "cleared to Portland as filed, expect flight level 17,000 one zero minutes after departure, squawk 5412"})
    assert "expect 17,000 " in check_reworded(reply, scripted, ())


def test_a_diversions_descent_isnt_from_the_plans_top_of_descent():
    engine = Flight(90, 60).engine
    engine.route = type(engine.route)((RouteFix("TOD", 40.0, -122.0), RouteFix("KTCM", 47.1, -122.5)))  # (430 miles off)
    from localtc.atc_core.airport import AirportGeometry

    assert engine.state.flight.destination == "KTIW" and VECTOR_UNTIL_NM < 50
    assert 45 < engine.descent_starts_nm(AirportGeometry(KTIW), 17000) < 60


def test_no_descent_clearance_isnt_said_once_there_is_one():
    engine, parked = parked_engine()
    pm = crew(engine, radio_mode=lambda: "full")
    asked = {}
    pm.monitor._call = lambda key, priority, t, text, **how: asked.setdefault(key, (text, how.get("valid")))
    engine.state.phase = pm.monitor.phase = "CRUISE"
    engine.state.flight.cruise_ft, engine.state.assignments.altitude_ft = 17000, 17000
    geo = engine.geometry(engine.state.flight.destination) or engine.geometry(engine.state.flight.origin)
    engine.state.flight.destination = geo.icao
    up = replace(parked, t=5.0, lat=geo.airport.lat + 0.5, lon=geo.airport.lon, on_ground=False, alt_indicated_ft=17000.0, vs_fpm=0.0,
                 gs_kt=250.0)
    pm.monitor._cruise(up, 5.0)
    text, valid = asked["tod"]
    assert "No descent clearance yet" in text and valid()
    engine.state.assignments.altitude_ft = 8000
    assert not valid()
