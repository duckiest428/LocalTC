"""Requests and reports said the way pilots say them, understood by the grammar alone (no language model): "can I get
push", "any chance of higher", "is direct BLAKO available", "permission to take off", "tally ho", speech-to-text's
"taxy" and "request decent", in English and every other language LocalTC hears ("können wir höher?", "on peut décoller
?", "можно взлетать?"). And what asks for nothing ("we don't need vectors", "nice weather up here") isn't made a request.
The copilot hears its commands said loosely too ("drop the gear", "slow to 180 knots")."""

import pytest
from loose_requests import ENGLISH, SAID, WHERE

from localtc.atc_core.readback import GrammarInterpreter, InterpretContext
from localtc.atc_core.readback.translate import to_english
from localtc.crew.commands import parse

GRAMMAR = GrammarInterpreter()


def _read(text: str, intent: str):
    role, phase = WHERE[intent]
    return GRAMMAR.interpret(text, None, InterpretContext(station_role=role, phase=phase))


def _cases():
    yield from (pytest.param("en", intent, line, id=f"en-{intent}-{i}") for intent, lines in ENGLISH.items()
                for i, line in enumerate(lines))
    yield from (pytest.param(code, intent, line, id=f"{code}-{intent}-{i}") for code, said in SAID.items()
                for intent, lines in said.items() for i, line in enumerate(lines))


@pytest.mark.parametrize(("code", "intent", "said"), list(_cases()))
def test_said_loosely_is_understood(code, intent, said):
    english = said if code == "en" else to_english(said, code)
    got = _read(english, intent)
    assert got.intent == intent, (said, english, got)
    assert not got.needs_fallback or intent == "emergency", (said, english, got)  # (a mayday always has the model look)


@pytest.mark.parametrize(("role", "phase", "said", "never"), [
    ("center", "CRUISE", "nice weather up here today", "request_deviation"),
    ("center", "CRUISE", "how's the weather in Denver", "request_deviation"),
    ("center", "CRUISE", "negative, we don't need vectors", "request_vectors"),
    ("center", "CRUISE", "we don't want to hold", "request_hold"),
    ("center", "CRUISE", "we can accept higher if you need", "request_altitude"),
    ("center", "CRUISE", "no need for lower, we're fine", "request_altitude"),
    ("center", "CRUISE", "we might need to divert later, we'll let you know", "request_diversion"),
    ("center", "CRUISE", "a passenger feels sick but it's not an emergency", "emergency"),
    ("approach", "ARRIVAL", "we're reducing to final approach speed", "report_final"),
    ("ground", "PARKED", "delta 123 ready", "request_ifr_clearance"),  # at the gate, to ground: the push or the taxi?
])
def test_what_asks_for_nothing_isnt_a_request(role, phase, said, never):
    got = GRAMMAR.interpret(said, None, InterpretContext(station_role=role, phase=phase))
    assert got.intent != never, (said, got)


@pytest.mark.parametrize(("said", "action"), [
    ("drop the gear", "gear"), ("raise the landing gear", "gear"), ("slow to 180 knots", "speed"),
    ("put 118.7 in the standby", "com_standby"), ("brakes off", "parking_brake"), ("can you call ground for taxi", "radio"),
    ("A/T arm", "autothrottle"), ("give me flaps two", "flaps"), ("can you engage autopilot one", "autopilot"),
])
def test_the_copilot_hears_commands_said_loosely(said, action):
    assert [c.action for c in parse(said)][:1] == [action], parse(said)
