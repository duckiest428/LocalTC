"""The language model path, tested without a model: scripted answers, including deliberately bad ones.

The same seeded edge cases run against a real model with ``localtc llm eval`` (or test_llm_live.py).
"""

import json
import tomllib
from pathlib import Path

import msgspec
import pytest
from helpers.llm import TIMEOUT, ScriptedBackend

from localtc.atc_core.engine import AtcEngine, EngineConfig
from localtc.atc_core.llm import (
    LlmInterpreter,
    LlmPhraser,
    RecordedBackend,
    build_request,
    is_question,
    trigger,
)
from localtc.atc_core.llm.phrase import PhraseError, check_reply
from localtc.atc_core.llm.understand import (
    AnswerError,
    load_examples,
    parse_answer,
    parse_value,
)
from localtc.atc_core.phraseology import TemplateLibrary
from localtc.atc_core.readback import (
    GrammarInterpreter,
    InterpretContext,
    PendingReadback,
)
from localtc.atc_core.readback.normalize import normalize
from localtc.atc_core.values import Callsign
from localtc.llm.eval import CorpusBackend, load_cases, run_cases, setup
from localtc.replay import Recording
from localtc.scenario import run_scenario
from localtc.sim_api import (
    SIM_EVENT_TYPES,
    AirportData,
    AtcAlert,
    AtcDecision,
    AtcTransmission,
    LlmExchange,
    OwnshipState,
    Transcript,
)

HERE = Path(__file__).parent
EDGE = HERE / "scenarios_llm" / "edge_cases.toml"
CASES = load_cases()
LIBRARY = TemplateLibrary.load()
DP69 = InterpretContext(callsign=Callsign("DP69"), phase="RUNWAY_HOLD", station="Montreal Tower")


def edge_backend() -> ScriptedBackend:
    answers = tomllib.loads(EDGE.with_suffix(".answers.toml").read_text(encoding="utf-8"))
    return ScriptedBackend(answers["understand"], answers["phrase"])


# --- the seeded edge cases ------------------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_seeded_case(case):
    [result] = run_cases(LlmInterpreter(CorpusBackend(CASES)), [case])
    assert result.passed, result.problems


def test_seeded_cases_in_a_whole_flight(request):
    """Awkward calls seeded into the synthetic IFR flight: model answers, rejections, retries, a timeout."""
    backend = edge_backend()
    result = run_scenario(EDGE, interpreter=LlmInterpreter(backend, mode="semi"), phraser=LlmPhraser(backend))
    golden = EDGE.with_suffix(".golden.txt")
    if request.config.getoption("--update-goldens") or not golden.exists():
        golden.write_text(result.transcript, encoding="utf-8")
    assert result.transcript == golden.read_text(encoding="utf-8")
    alerts = [o.kind for o in result.outputs if isinstance(o, AtcAlert)]
    assert alerts == ["emergency"]  # no readback loops, no incursions, and the emergency raised once


# --- when the model is asked --------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "pending", "expected"), [
    ("Mayday mayday, DP69, engine fire", False, "emergency"),
    # A question the grammar can place is answered from the sim's data: no model, no wait.
    ("what's the altimeter", False, None),
    ("say altimeter for DP69", False, None),
    ("any idea what our departure runway will be? Thank you very much", False, None),
    ("what's the story with the delays today?", False, "question"),
    ("uh the thing", False, "parser_failure"),
    ("DP69 request direct Quebec", False, "parser_failure"),
    # The grammar hears a check-in and would miss the request riding along with it.
    ("Montreal Center, DP69, level 12000, request direct Quebec", False, "out_of_grammar"),
    ("Montreal Ground, DP69, request taxi", False, None),  # "request" is part of a known call
    ("Runway 06L, DP69", True, "readback_rejected"),  # cleared for takeoff missing
    ("Runway 06L, cleared for takeoff, DP69", True, None),
    ("say again for DP69", False, None),
])
def test_triggers(text, pending, expected):
    readback = LIBRARY.render("tower.takeoff", {"runway": "06L", "callsign": Callsign("DP69")})
    waiting = PendingReadback("tower.takeoff", "tower", readback.expected, readback.required) if pending else None
    grammar = GrammarInterpreter().interpret(text, waiting, DP69)
    assert trigger(grammar, text) == expected


@pytest.mark.parametrize(("text", "phase", "confidence", "expected"), [
    # A readback that's right, with a request riding along the grammar can't place: the model hears the rest.
    ("Runway 06L, cleared for takeoff, actually can we get a left turn out of here after departure, DP69",
     "RUNWAY_HOLD", None, None),  # (the grammar places this one: request_turn)
    ("Runway 06L, cleared for takeoff, and can we do the thing with the bells, DP69", "RUNWAY_HOLD", None, "compound"),
    ("Tower, DP69, holding short 06L, sorry, 24R, ready", "RUNWAY_HOLD", None, "self_correction"),
    ("Tower, uh, DP69 holding short 06L ready", "RUNWAY_HOLD", None, "hesitation"),
    ("Tower, holding short 06L, ready for departure", "RUNWAY_HOLD", None, "callsign"),
    ("Tower, DP69 holding short 06L ready, altimeter standard", "RUNWAY_HOLD", None, "non_numeric"),
    ("Tower, DP69, request pushback", "RUNWAY_HOLD", None, "out_of_phase"),
    ("Tower, DP69, holding short 06L, ready for departure", "RUNWAY_HOLD", 0.62, "digits_unsure"),
    ("Tower, DP69, holding short 06L, ready for departure", "RUNWAY_HOLD", 0.9, None),
])
def test_what_sends_a_call_to_the_model(text, phase, confidence, expected):
    readback = LIBRARY.render("tower.takeoff", {"runway": "06L", "callsign": Callsign("DP69")})
    waiting = PendingReadback("tower.takeoff", "tower", readback.expected, readback.required) if "cleared" in text else None
    context = InterpretContext(callsign=Callsign("DP69"), phase=phase, station="Montreal Tower", station_role="tower",
                               confidence=confidence)
    grammar = GrammarInterpreter().interpret(text, waiting, context)
    assert trigger(grammar, text, confidence, context=context) == expected


def test_a_request_riding_along_with_a_readback_is_answered_too():
    readback = LIBRARY.render("tower.takeoff", {"runway": "06L", "callsign": Callsign("DP69")})
    waiting = PendingReadback("tower.takeoff", "tower", readback.expected, readback.required)
    heard = GrammarInterpreter().interpret(
        "Runway 06L, cleared for takeoff, and can we get the altimeter, DP69", waiting, DP69)
    assert heard.status == "correct" and (heard.then.intent, heard.then.values) == ("question", {"topic": "altimeter"})
    # One the grammar can't place goes to the model, which reads the readback and the request in one answer.
    text = "cleared for takeoff runway 06L, and can we get a look at the northern lights on the way out, DP69"
    backend = ScriptedBackend({text: {"kind": "readback", "intent": "other", "runway": "06L",
                                      "cleared_for_takeoff": True}})
    result = LlmInterpreter(backend, mode="fallback").interpret(text, waiting, DP69)
    assert (result.kind, result.status, result.trigger) == ("readback", "correct", "compound")
    assert result.then is not None and result.then.intent == "other"  # (which ATC declines)


@pytest.mark.parametrize(("said", "confidence", "status"), [
    ("squawk five zero one five", 0.6, "correct"),
    ("squawk five zero five one", 0.6, "unclear"),  # two digits swapped, not sure what was heard: "confirm squawk"
    ("squawk five zero five one", 0.95, "incorrect"),  # heard clearly: the pilot's own wrong number, "negative"
    ("squawk five zero five one", None, "incorrect"),  # typed: exactly what was meant
    ("squawk five zero one six", 0.6, "unclear"),  # one digit off
    ("squawk two six four three", 0.6, "incorrect"),  # nothing like it: "negative" with the right one
])
def test_readback_tiers_by_how_sure_speech_to_text_was(said, confidence, status):
    r = LIBRARY.render("clearance.ifr", {"destination": "Quebec", "altitude": 5000, "cruise": 12000, "minutes": 10,
                                         "frequency": 120.42, "squawk": "5015", "callsign": Callsign("DP69")})
    pending = PendingReadback("clearance.ifr", "clearance", r.expected, r.required, r.optional)
    text = f"climb and maintain five thousand, departure one two zero point four two, {said}, DP69"
    context = InterpretContext(callsign=Callsign("DP69"), phase="PARKED", confidence=confidence)
    assert GrammarInterpreter().interpret(text, pending, context).status == status


def test_say_again_only_after_the_model_could_not_either():
    """The model timing out is not the model failing to understand: ATC thinks, asks it again with time to spare,
    and says "say again" only if that too finds nothing."""
    text = "DP69 the uh thing"
    backend = ScriptedBackend({text: [TIMEOUT, {"kind": "unintelligible"}]})
    engine, own = cyul_engine(backend)
    first = say(engine, own, text, mhz=121.0)
    assert not atc(first) and engine.deferred is not None
    assert atc(engine.resolve_deferred()) == ["DP69, say again."]


def test_questions():
    assert is_question("which runway are we landing on")
    assert is_question("any weather at quebec?")
    assert not is_question("say again")
    assert not is_question("Montreal Departure, DP69, 6000 climbing 12000")


def test_fallback_mode_asks_the_model_only_when_triggered():
    backend = ScriptedBackend({"what's the story with the delays today": {"kind": "question", "topic": "other"}})
    interpreter = LlmInterpreter(backend, mode="fallback")
    interpreter.interpret("Montreal Tower, DP69, holding short runway 06L, ready for departure", None, DP69)
    interpreter.interpret("what's the altimeter", None, DP69)
    assert backend.requests == []
    assert interpreter.interpret("what's the story with the delays today", None, DP69).intent == "question"
    assert len(backend.requests) == 1


def test_without_a_model_it_is_the_grammar():
    interpreter = LlmInterpreter(None)
    assert interpreter.mode == "off"
    result = interpreter.interpret("uh the thing", None, DP69)
    assert (result.intent, result.source, result.exchanges) == ("say_again", "fallback", ())


# --- the prompt ------------------------------------------------------------------------------------------------


def _takeoff_pending() -> PendingReadback:
    r = LIBRARY.render("tower.takeoff", {"runway": "06L", "callsign": Callsign("DP69")})
    return PendingReadback("tower.takeoff", "tower", r.expected, r.required, r.optional)


def test_prompt_is_narrow():
    context = InterpretContext(callsign=Callsign("DP69"), phase="RUNWAY_HOLD", station="Montreal Tower", station_role="tower",
                               last_atc="DP69, runway 06L, fly runway heading, cleared for takeoff.", squawk="5015",
                               cleared_altitude_ft=5000, runway="06L")
    request = build_request("Clear for takeoff, DP69", _takeoff_pending(), context, load_examples())
    # The moment in fixed keys, in a fixed order, "none" when empty: what a small model reads best.
    assert request.prompt == (
        "Callsign: DP69\nPhase: RUNWAY_HOLD\nStation: Montreal Tower (tower)\n"
        "Cleared: altitude 5000; squawk 5015; runway 06L\nTraffic called: none\n"
        'Recent: ATC: "DP69, runway 06L, fly runway heading, cleared for takeoff."\n'
        "Readback expected: runway 06L; cleared for takeoff\n"
        'Pilot: "Clear for takeoff, DP69"'
    )
    # Only the elements being read back, plus kind, intent and topic (what's asked along with it); no free-text
    # fields to roleplay in. Only kind is required: the model writes what was said and stops.
    assert list(request.schema["properties"]) == ["kind", "intent", "topic", "runway", "cleared_for_takeoff"]
    assert request.schema["additionalProperties"] is False and request.schema["required"] == ["kind"]
    assert "never reply to the pilot" in request.system and len(request.messages) == 1
    # The examples: one line each, in the rules' message; the answers carry no empty fields to copy (they cost
    # seconds on a CPU).
    lines = [line for line in request.system.splitlines() if line.startswith("[")]
    assert len(lines) == len(load_examples()) and all('" -> {' in line for line in lines)
    answers = [json.loads(line.split(" -> ", 1)[1]) for line in lines]
    assert all("" not in a.values() for a in answers)

    open_request = build_request("what's the altimeter", None, context, load_examples())
    assert list(open_request.schema["properties"]) == [
        "kind", "intent", "topic", "runway", "atis", "altitude", "heading", "fix", "approach", "conditions", "emergency",
        "souls", "fuel"]
    assert open_request.prompt.endswith("Readback expected: none\nPilot: \"what's the altimeter\"")


def test_the_model_may_only_answer_with_calls_that_fit_the_controller_and_phase():
    approach = InterpretContext(callsign=Callsign("ACA8272"), phase="APPROACH", station="Seattle Approach",
                                station_role="approach")
    intents = build_request("Clear ILS 34R", None, approach, load_examples()).schema["properties"]["intent"]["enum"]
    assert "request_ifr_clearance" not in intents and "request_pushback" not in intents
    assert {"request_altitude", "report_final", "going_around", "other", "say_again"} <= set(intents)
    ground = InterpretContext(callsign=Callsign("ACA8272"), phase="TAXI_OUT", station="Vancouver Ground")
    intents = build_request("x", None, ground, load_examples()).schema["properties"]["intent"]["enum"]
    assert "request_crossing" in intents and "need_time" in intents and "request_altitude" not in intents


def test_every_call_shares_the_prompt_up_to_its_own_last_message():
    # Ollama reuses what it has already read of a prompt: no two calls may differ before the last message,
    # whatever the moment and whether a readback is expected, or the examples are read again (tens of seconds on a
    # CPU shared with the sim: a timeout).
    ex = load_examples()
    first = InterpretContext(callsign=Callsign("DP69"), phase="RUNWAY_HOLD", station="Montreal Tower", runway="06L")
    later = InterpretContext(callsign=Callsign("DP69"), phase="CRUISE", station="Montreal Center", cleared_altitude_ft=24000,
                             squawk="5015", traffic="2 o'clock, 3 miles", last_atc="DP69, climb and maintain FL240.")
    calls = [build_request(said, pending, moment, ex) for said, pending, moment in (
        ("one", _takeoff_pending(), first), ("two", None, later), ("three", None, first), ("four", _takeoff_pending(), later))]
    assert len({c.system for c in calls}) == 1 and all(len(c.messages) == 1 for c in calls)
    assert len({c.prompt for c in calls}) == 4


def test_the_prompt_fits_a_small_context():
    # A small num_ctx keeps the model's memory small (the sim needs the rest). The longest call (four exchanges
    # shown, a readback expected), a retry's two extra messages and the answer must fit in it, or Ollama cuts the
    # start of the prompt off without a word.
    from localtc.atc_core.llm.understand import ANSWER_TOKENS
    from localtc.config import LlmConfig

    busy = InterpretContext(callsign=Callsign("ACA8272"), phase="APPROACH", station="Seattle Approach", squawk="3305",
                            cleared_altitude_ft=5000, runway="34R", approach="ILS 34R", traffic="2 o'clock, 3 miles, 4,000 ft",
                            recent=('ATC: "Air Canada 8272, turn left heading 020, maintain 2,500 until established on the '
                                    'localizer, cleared ILS runway 34R approach."',) * 4)
    request = build_request("left zero two zero, two thousand five hundred til established, cleared ILS three four "
                            "right, Air Canada 8272", _takeoff_pending(), busy, load_examples())
    tokens = (len(request.system) + len(request.prompt)) / 3.4  # Llama's tokenizer: about 3.5 characters a token
    retry = 60 + ANSWER_TOKENS
    assert tokens + retry + ANSWER_TOKENS + 50 <= LlmConfig().num_ctx, f"about {tokens:.0f} tokens"


def test_request_key_identifies_the_question():
    a = build_request("Clear for takeoff, DP69", _takeoff_pending(), DP69, load_examples())
    b = build_request("Clear for takeoff, DP69", _takeoff_pending(), DP69, load_examples())
    c = build_request("Cleared for takeoff, DP69", _takeoff_pending(), DP69, load_examples())
    assert a.key("m") == b.key("m") != c.key("m") and a.key("m") != a.key("other-model")


# --- reading and checking answers -------------------------------------------------------------------------------


@pytest.mark.parametrize(("element", "raw", "value"), [
    ("runway", "06L", "06L"), ("runway", "6 left", "06L"), ("runway", "RWY 24R", "24R"), ("runway", "", None),
    ("frequency", "120.425", 120.425), ("squawk", "5015", "5015"), ("altitude", "FL240", 24000),
    ("altitude", "12,000", 12000), ("altitude", "360", 36000),  # a level as said: nobody is cleared to 360 ft
    ("approach", "ILS 06", "ILS RWY 06"), ("atis", "information B", "B"),
    ("cleared_for_takeoff", True, True), ("cleared_for_takeoff", False, None),
])
def test_parse_value(element, raw, value):
    parsed = parse_value(element, raw)
    assert (parsed.display if hasattr(parsed, "display") else parsed) == value


@pytest.mark.parametrize(("element", "raw"), [
    ("runway", "37"), ("runway", "zero six"), ("frequency", "1204"), ("frequency", "99.5"), ("squawk", "7800"),
    ("altitude", "high"), ("cleared_for_takeoff", "yes"),
])
def test_parse_value_rejects(element, raw):
    with pytest.raises(AnswerError):
        parse_value(element, raw)


def test_invented_values_are_left_out():
    """A value the pilot didn't say never counts: left out (the rest of the reading stands), or, when it's the very
    thing a request is about, the reading is turned away (retried)."""
    tokens = normalize("roger, DP69")
    answer = parse_answer(json.dumps({"kind": "readback", "intent": "", "squawk": "5015"}),
                          PendingReadback("x", "clearance", {"squawk": "5015"}, ("squawk",)), tokens)
    assert answer.values == {} and "did not say squawk=5015" in answer.note
    # "Looking", with the cleared altitude copied in from the context (llama3.2:3b, all three flights).
    looking = parse_answer(json.dumps({"kind": "request", "intent": "traffic_report", "altitude": "39000"}), None,
                           normalize("Looking, Delta 2672"))
    assert (looking.intent, looking.values) == ("traffic_report", {})
    with pytest.raises(AnswerError, match="did not say altitude=12000"):
        parse_answer(json.dumps({"kind": "request", "intent": "request_altitude", "altitude": "12000"}), None,
                     normalize("could we get higher, DP69"))
    with pytest.raises(AnswerError, match="not valid JSON"):
        parse_answer("kind: readback", None, tokens)
    with pytest.raises(AnswerError, match="needs an intent"):
        parse_answer(json.dumps({"kind": "request", "intent": ""}), None, tokens)


def test_what_a_small_model_gets_half_right_is_read_the_way_it_meant():
    # With no readback expected, the form offers none (a small model filed position reports as readbacks).
    kinds = build_request("eight miles out", None, DP69, load_examples()).schema["properties"]["kind"]["enum"]
    assert "readback" not in kinds and "readback" in build_request("x", _takeoff_pending(), DP69, load_examples()).schema[
        "properties"]["kind"]["enum"]
    # The approach's kind in one field and its runway in the other: the approach to that runway.
    pending = PendingReadback("approach.cleared", "approach", {"approach": parse_value("approach", "ILS 34R")}, ("approach",))
    answer = parse_answer(json.dumps({"kind": "readback", "approach": "ILS", "runway": "34R"}), pending,
                          normalize("cleared ILS three four right, ACA8272"))
    assert answer.values["approach"].display == "ILS RWY 34R"
    # A fix is an ident, whatever case the model wrote it in.
    answer = parse_answer(json.dumps({"kind": "request", "intent": "request_direct", "fix": "Quebec"}), None,
                          normalize("DP69 requesting direct Quebec"))
    assert answer.values["fix"] == "QUEBEC"


def test_bad_answer_is_retried_with_the_problem_named():
    said = "tower DP69 we are all set to go at zero six left"  # nothing the grammar reads
    backend = ScriptedBackend({said: [
        "Sure! The pilot is holding short.",
        {"kind": "request", "intent": "ready_for_departure", "runway": "06L"},
    ]})
    result = LlmInterpreter(backend).interpret(said, None, DP69)
    assert (result.intent, result.values, result.source) == ("ready_for_departure", {"runway": "06L"}, "llm")
    assert [e.outcome for e in result.exchanges] == ["invalid", "used"]
    assert "can't be used: not valid JSON" in backend.requests[1].messages[-1][1]
    assert backend.requests[1].messages[-2] == ("assistant", "Sure! The pilot is holding short.")


def test_a_bad_answer_isnt_retried_when_the_grammar_has_the_call():
    """Told its first answer contradicted the words, the model fell back on "other" (Barajas: "request clearance to Rome
    as filed" read as a class B request, then "unable"), the second try as long as the first. The grammar's reading is
    the answer instead."""
    backend = ScriptedBackend({"tower DP69 holding short zero six left": [
        "Sure! The pilot is holding short.",
        {"kind": "request", "intent": "other"},
    ]})
    result = LlmInterpreter(backend).interpret("tower DP69 holding short zero six left", None, DP69)
    assert (result.intent, result.source) == ("ready_for_departure", "grammar")
    assert [e.outcome for e in result.exchanges] == ["invalid"] and len(backend.requests) == 1


def test_the_models_other_after_a_correction_gives_way_to_the_grammars_request():
    ground = InterpretContext(callsign=Callsign("WZZ6014", telephony="Wizzair", flight_number="6014"), phase="PARKED",
                              station="Barajas Ground")
    said = "Ground, Wizzair 6014 Request Taxi. We have information C."
    backend = ScriptedBackend({said: [{"kind": "request", "intent": "say_again"}, {"kind": "request", "intent": "other"}]})
    result = LlmInterpreter(backend).interpret(said, None, ground)
    assert (result.kind, result.intent) == ("request", "ready_to_taxi")  # never "unable, information not available"


def test_timeout_uses_the_grammar_and_does_not_retry():
    backend = ScriptedBackend({"Montreal Ground, DP69, request taxi": TIMEOUT})
    ground = InterpretContext(callsign=Callsign("DP69"), phase="PARKED", station="Montreal Ground")
    result = LlmInterpreter(backend, mode="primary").interpret("Montreal Ground, DP69, request taxi", None, ground)
    assert (result.kind, result.intent, result.source) == ("request", "ready_to_taxi", "grammar")
    assert [(e.outcome, e.trigger) for e in result.exchanges] == [("timeout", "")]


@pytest.mark.parametrize("mode", ["scripted", "semi", "mostly_llm", "llm"])
def test_a_correct_readback_never_waits_for_the_model(mode):
    """The model shares the PC with the sim: a readback the grammar finds correct is the script, read back."""
    backend = ScriptedBackend({"Runway 06L, cleared for takeoff, DP69": TIMEOUT})
    result = LlmInterpreter(backend, mode=mode).interpret("Runway 06L, cleared for takeoff, DP69", _takeoff_pending(), DP69)
    assert (result.kind, result.status, result.source) == ("readback", "correct", "grammar")
    assert result.exchanges == () and backend.requests == []


def test_fully_llm_reads_a_readback_the_grammar_isnt_sure_of_and_the_grammar_stands_in_when_it_fails():
    said = "Runway 06L, cleared for takeoff, DP69"
    assert LlmInterpreter(ScriptedBackend({said: TIMEOUT}), mode="llm").interpret(said, _takeoff_pending(), DP69).exchanges == ()
    said = "Runway 06L, cleared for takeoff, and can we do the thing with the bells, DP69"  # riding along: the model reads it
    backend = ScriptedBackend({said: TIMEOUT})
    result = LlmInterpreter(backend, mode="llm").interpret(said, _takeoff_pending(), DP69)
    assert (result.kind, result.status, result.source) == ("readback", "correct", "grammar")
    assert [e.outcome for e in result.exchanges] == ["timeout"]
    assert result.fallback.startswith("model gave no usable reading (timeout")


def test_the_budget_caps_retries():
    now = [0.0]

    class Slow(ScriptedBackend):
        def complete(self, request, *, timeout_s):
            now[0] += 3.9
            return super().complete(request, timeout_s=timeout_s)

    backend = Slow({"what's the altimeter": ["not json", {"kind": "question", "topic": "altimeter"}]})
    result = LlmInterpreter(backend, budget_s=4.0, clock=lambda: now[0]).interpret("what's the altimeter", None, DP69)
    assert [e.outcome for e in result.exchanges] == ["invalid"]  # no time left for a second try
    assert (result.intent, result.values) == ("question", {"topic": "altimeter"})  # the topic word is enough


def test_an_intent_that_makes_no_sense_now_is_rejected():
    context = InterpretContext(callsign=Callsign("DP69"), phase="CRUISE", station="Montreal Center")
    backend = ScriptedBackend({"DP69 ready": {"kind": "request", "intent": "ready_to_taxi"}})
    result = LlmInterpreter(backend).interpret("DP69 ready", None, context)
    assert [e.detail for e in result.exchanges] == ["ready_to_taxi is not possible in phase CRUISE"] * 2
    assert result.intent != "ready_to_taxi"


# --- phrasing -------------------------------------------------------------------------------------------------------

FACTS = {"destination": "Quebec", "wind": "240@8", "altimeter": "29.92"}


def test_phrasing_checks():
    assert check_reply('{"reply":"Quebec wind 240 at 8, altimeter 29.92."}', FACTS, ()) == "Quebec wind 240 at 8, altimeter 29.92"
    assert check_reply('{"reply":"DP69, unable, continue as filed"}', FACTS, ("DP69",)) == "unable, continue as filed"
    for reply, problem in [
        ("cleared direct Quebec", "instruction"), ("climb and maintain 24000", "instruction"),
        ("roger, approved", "instruction"), ("altimeter 30.01", "not in the facts"), ("", "non-empty"),
        (" ".join(["unable"] * 30), "longer"),
    ]:
        with pytest.raises(PhraseError, match=problem):
            check_reply(json.dumps({"reply": reply}), FACTS, ())


def test_phrasing_falls_back_to_the_template():
    backend = ScriptedBackend(phrase={"request direct": ['{"reply":"approved"}', '{"reply":"proceed direct"}']})
    phrase, exchanges = LlmPhraser(backend).reply(pilot="request direct", decision="decline", facts=FACTS,
                                                  callsigns=(), t=1.0)
    assert phrase is None and [e.outcome for e in exchanges] == ["invalid", "invalid"]


# --- the engine with a model, on real recordings -------------------------------------------------------------------

AIRPORTS = HERE / "fixtures" / "airports_real"
CYUL = HERE / "fixtures" / "real_cyul"


def cyul_engine(backend, **cfg) -> tuple[AtcEngine, OwnshipState]:
    from localtc.airports import load_airport

    engine = AtcEngine(EngineConfig(seed=5, destination="CYQB", cruise_ft=12000, callsign="DP69", **cfg),
                       interpreter=LlmInterpreter(backend), phraser=LlmPhraser(backend))
    for icao in ("CYUL", "CYQB"):
        engine.handle(AirportData(t=0.0, airport=load_airport(AIRPORTS / f"{icao}.json")))
    own = next(e for e in Recording(CYUL).events() if isinstance(e, OwnshipState))
    return engine, own


def say(engine: AtcEngine, own: OwnshipState, text: str, *, mhz: float, wait: float = 6.0) -> list:
    engine.handle(msgspec.structs.replace(own, com1_mhz=mhz))
    out = engine.handle(Transcript(t=own.t + 1, text=text))
    return out + engine.handle(msgspec.structs.replace(own, t=own.t + wait, com1_mhz=mhz))


def atc(outputs) -> list[str]:
    return [o.text for o in outputs if isinstance(o, AtcTransmission)]


def test_questions_are_answered_from_the_sim():
    backend = ScriptedBackend({"ground, what's the altimeter": {"kind": "question", "topic": "altimeter"},
                               "and the winds?": {"kind": "question", "topic": "wind"}})
    engine, own = cyul_engine(backend)
    assert atc(say(engine, own, "ground, what's the altimeter", mhz=121.0)) == ["DP69, altimeter 30.10."]
    later = msgspec.structs.replace(own, t=own.t + 20)
    assert atc(say(engine, later, "and the winds?", mhz=121.0)) == ["DP69, wind calm."]


def test_a_question_about_more_than_here_is_answered_by_the_model():
    # "Any bad weather en route?" was answered with the local wind and altimeter by its keyword, the model never
    # asked. Now the model words the answer to what was asked, the data's answer among its facts.
    route = "Ground, DP69. Do we have any bad weather on route to Quebec today? We've lost internet access up here"
    backend = ScriptedBackend(phrase={route: '{"reply":"no weather reports along your route available, wind calm, altimeter 30.10"}'})
    engine, own = cyul_engine(backend)
    engine.interpreter.mode = "semi"  # grammar first: the grammar knows it's a weather question
    out = say(engine, own, route, mhz=121.0)
    assert atc(out) == ["DP69, no weather reports along your route available, wind calm, altimeter 30.10."]
    shown = backend.requests[-1].prompt
    assert "here and now wind calm, altimeter 30.10" not in shown  # the local weather doesn't answer "en route"
    assert "wind calm; altimeter 30.10" in shown  # ... though it's among the facts
    # A plain one is still answered straight from the data, without waiting for the model.
    asked = len(backend.requests)
    later = msgspec.structs.replace(own, t=own.t + 20)
    assert atc(say(engine, later, "ground, what's the altimeter", mhz=121.0)) == ["DP69, altimeter 30.10."]
    assert len(backend.requests) == asked
    # When the model has no answer: the data's answer if it answers the question ...
    later = msgspec.structs.replace(own, t=own.t + 40)
    assert atc(say(engine, later, "any idea what the weather is doing at Montreal?", mhz=121.0)) == [
        "DP69, wind calm, altimeter 30.10."]
    # ... and never the answer to a different one: Montreal's weather isn't Quebec's.
    later = msgspec.structs.replace(own, t=own.t + 60)
    assert atc(say(engine, later, "any idea what the weather is doing at Quebec?", mhz=121.0)) == [
        "DP69, unable, that information is not available."]


def test_a_question_to_clearance_is_not_a_clearance_request():
    from localtc.atc_core.llm.triggers import trigger
    from localtc.atc_core.readback import GrammarInterpreter

    grammar = GrammarInterpreter()
    context = InterpretContext(callsign=Callsign("FFT3916"), phase="PARKED", station="Cleveland Clearance",
                               station_role="clearance")
    asked = grammar.interpret("Cleveland Clearance, Frontier 3916. Do we have any bad weather on route to Orlando?",
                              None, context)
    assert (asked.intent, asked.values) == ("question", {"topic": "weather"})
    for request in ("Cleveland Clearance, Frontier 3916, IFR to Orlando", "Clearance, Frontier 3916, ready to copy",
                    "Cleveland Clearance, Frontier 3916, request clearance to Orlando"):
        assert grammar.interpret(request, None, context).intent == "request_ifr_clearance"
    # A request with a question in it goes to the model: the grammar would answer the question by its keyword.
    both = grammar.interpret("Clearance, Frontier 3916 with alpha, ready to copy, and what's the weather at Orlando?",
                             None, context)
    assert both.intent == "request_ifr_clearance" and both.values.get("asks")
    assert trigger(both, both.text, 0.9, context=context) == "compound"


def test_unknown_questions_are_worded_by_the_model_or_unable():
    backend = ScriptedBackend(
        {"how long is the taxi": {"kind": "question", "topic": "other"},
         "is the cafe open": {"kind": "question", "topic": "other"}},
        phrase={"how long is the taxi": '{"reply":"unable, information not available"}',
                "is the cafe open": '{"reply":"cleared to the cafe"}'},
    )
    engine, own = cyul_engine(backend)
    assert atc(say(engine, own, "how long is the taxi", mhz=121.0)) == ["DP69, unable, information not available."]
    later = msgspec.structs.replace(own, t=own.t + 20)
    assert atc(say(engine, later, "is the cafe open", mhz=121.0)) == ["DP69, unable, that information is not available."]


def test_altitude_requests_are_decided_by_the_engine():
    text = "request flight level two four zero"
    backend = ScriptedBackend({text: {"kind": "request", "intent": "request_altitude", "altitude": "24000"}})
    engine, own = cyul_engine(backend)
    assert atc(say(engine, own, text, mhz=121.0)) == ["DP69, unable."]  # on the ground, talking to ground
    assert engine.state.assignments.altitude_ft is None

    engine, _ = cyul_engine(backend)
    climbing = None
    for event in Recording(CYUL).events():
        if isinstance(event, SIM_EVENT_TYPES) and event.t < 640:
            engine.handle(event)
            climbing = event if isinstance(event, OwnshipState) else climbing
    assert engine.state.phase == "DEPARTURE" and climbing.alt_indicated_ft > 5000
    assert atc(say(engine, climbing, text, mhz=120.425))[0] in (
        "DP69, climb and maintain FL240.", "DP69, climb maintain FL240.", "DP69, climb and maintain FL240, no restrictions.")
    assert engine.state.pending.expected == {"altitude": 24000}
    assert engine.tracker.detector.cruise_ft == 24000  # cruise is where the pilot now levels off


def test_recorded_answers_replay_the_same_session():
    """Model calls go into the recording; replaying them gives the same ATC without a model."""
    backend = ScriptedBackend({"ground, what's the altimeter": {"kind": "question", "topic": "altimeter"}},
                              phrase={"ground, what's the altimeter": '{"reply":"altimeter 30.10"}'})
    engine, own = cyul_engine(backend)
    first = say(engine, own, "ground, what's the altimeter", mhz=121.0)
    exchanges = [e for e in first if isinstance(e, LlmExchange)]
    assert [(e.purpose, e.outcome) for e in exchanges] == [("understand", "used"), ("phrase", "used")]

    replayed, own = cyul_engine(RecordedBackend.from_events(exchanges))
    again = say(replayed, own, "ground, what's the altimeter", mhz=121.0)
    assert atc(again) == atc(first)
    assert [e.response for e in again if isinstance(e, LlmExchange)] == [e.response for e in exchanges]

    changed, own = cyul_engine(RecordedBackend.from_events(exchanges))
    miss = say(changed, own, "ground, what is the altimeter", mhz=121.0)  # a different prompt: not in the recording
    assert [e.outcome for e in miss if isinstance(e, LlmExchange)] == ["recorded_miss", "recorded_miss"]
    assert atc(miss) == atc(first)  # the grammar and the sim's data, without the model


def test_the_corpus_context_matches_the_engine():
    """``localtc llm eval`` builds the same pending readback the engine would."""
    case = next(c for c in CASES if c.instruction == "clearance.ifr")
    pending, context = setup(case, LIBRARY)
    assert pending.required == ("altitude", "squawk") and context.last_atc.startswith("DP69, cleared to Quebec")


@pytest.mark.parametrize("mode", ["llm", "mostly_llm"])
def test_llm_exchanges_record_the_whole_flight(mode):
    """Everything the model was asked during the real CYUL recording's replay is in the output, in order."""
    backend = ScriptedBackend()
    engine, own = cyul_engine(backend)
    engine.interpreter.mode = mode
    outputs = []
    for event in Recording(CYUL).events():
        if isinstance(event, (*SIM_EVENT_TYPES, Transcript)):
            outputs += engine.handle(event)
    exchanges = [o for o in outputs if isinstance(o, LlmExchange)]
    transcripts = [e for e in Recording(CYUL).events() if isinstance(e, Transcript)]
    read = {e.t for e in exchanges if e.purpose == "understand"}
    decisions = [o for o in outputs if isinstance(o, AtcDecision)]
    # A call on the old frequency after the handoff was read back is sent on again ("contact departure"), unread.
    reminded = {d.t for d in decisions if d.decision == "common.contact" and d.used == "grammar"}
    # A readback the grammar finds correct, with nothing odd about it, never waits for the model.
    correct = {d.t for d in decisions if d.grammar.startswith("readback correct") and not d.trigger}
    if mode == "llm":
        assert read == {t.t for t in transcripts} - reminded - correct  # every other transmission
    else:
        assert read < {t.t for t in transcripts}  # all but the routine calls the grammar is sure of
    assert len(decisions) == len(transcripts) and all(d.mode == mode for d in decisions)
    assert [e.t for e in exchanges] == sorted(e.t for e in exchanges)
    assert all(e.outcome == "error" for e in exchanges)  # nothing scripted: every one fell back to the grammar


# --- what the model is shown of the moment -----------------------------------------------------------------------


def _shown(backend: ScriptedBackend, purpose: str = "understand") -> str:
    # The transmission's own message: a retry adds the correction after it, so the first attempt's.
    return next(r.prompt for r in reversed(backend.requests) if r.purpose == purpose and "can't be used" not in r.prompt)


def test_the_model_sees_this_moment_and_nothing_older():
    backend = ScriptedBackend({q: {"kind": "question", "topic": "altimeter"} for q in ("ground, what's the altimeter",
                                                                                       "altimeter again please")})
    engine, own = cyul_engine(backend)
    say(engine, own, "ground, what's the altimeter", mhz=121.0)
    first = _shown(backend)
    assert first.startswith("Callsign: DP69\nPhase: ") and "\nStation: Montreal Ground (ground)\n" in first
    assert "\nTraffic called: none\n" in first and "\nReadback expected: none\n" in first

    soon = msgspec.structs.replace(own, t=own.t + 60)
    say(engine, soon, "altimeter again please", mhz=121.0)
    # What was just said on this frequency, both ways.
    assert '\nRecent: Pilot: "ground, what\'s the altimeter" | ATC: "DP69, altimeter 30.10."\n' in _shown(backend)

    # An hour on, the same controller's last words are another moment: not shown as if just said.
    later = msgspec.structs.replace(own, t=own.t + 3600)
    say(engine, later, "altimeter again please", mhz=121.0)
    assert "\nRecent: none\n" in _shown(backend)


def test_traffic_called_is_shown_for_a_few_minutes():
    backend = ScriptedBackend({"looking": {"kind": "request", "intent": "traffic_report"}})
    engine, own = cyul_engine(backend)
    engine._last_traffic = (own.t, "2 o'clock, 3 miles, crossing left to right, 4,000 ft")
    say(engine, own, "looking", mhz=121.0)
    assert "\nTraffic called: 2 o'clock, 3 miles, crossing left to right, 4,000 ft\n" in _shown(backend)
    say(engine, msgspec.structs.replace(own, t=own.t + 600), "looking", mhz=121.0)
    assert "\nTraffic called: none\n" in _shown(backend)


def test_the_phrasing_model_knows_who_it_speaks_for_and_the_runway_in_use():
    backend = ScriptedBackend({"is the cafe open": {"kind": "question", "topic": "other"}},
                              phrase={"is the cafe open": '{"reply":"unable, information not available"}'})
    engine, own = cyul_engine(backend)
    say(engine, own, "is the cafe open", mhz=121.0)
    facts = _shown(backend, "phrase")
    assert "controller Montreal Ground" in facts and "departure runway " in facts


def test_the_app_is_told_when_the_model_timed_out():
    """A timeout changes what ATC says: the pilot always hears about it (an alert the app shows)."""
    text = "DP69 the uh thing"
    backend = ScriptedBackend({text: [TIMEOUT, TIMEOUT]})
    engine, own = cyul_engine(backend)
    first = say(engine, own, text, mhz=121.0)
    [waiting] = [o for o in first if isinstance(o, AtcAlert)]
    assert waiting.kind == "llm_timeout" and "asking it once more" in waiting.detail
    [gave_up] = [o for o in engine.resolve_deferred() if isinstance(o, AtcAlert)]
    assert gave_up.kind == "llm_timeout" and "ATC answered without it" in gave_up.detail
    from localtc.radiolog import radio_line

    line = radio_line(gave_up)
    assert line["code"] == "llm_timeout" and line["text"].startswith("The language model timed out: no answer")


def test_a_cloud_model_gets_the_whole_flight_and_may_use_it():
    # Runway lengths are a topic a small local model gets only when asked about them; a cloud model always has them,
    # and the rest of the flight besides, and a reply using them passes the checks.
    route = "Ground, DP69. Do we have any bad weather on route to Quebec today? We've lost internet access up here"
    backend = ScriptedBackend(phrase={route: '{"reply":"nothing reported en route, runway 06L/24R is 11000 ft"}'})
    backend.rich = True
    engine, own = cyul_engine(backend)
    engine.interpreter.mode = "semi"
    assert engine.rich_model
    out = say(engine, own, route, mhz=121.0)
    request = backend.requests[-1]
    assert "runways" in request.context and "destination" in request.context and "callsign: DP69" in request.context
    assert "runways" not in request.prompt  # the lean facts stay lean
    assert atc(out) and "11000" in atc(out)[0]
    lean = ScriptedBackend(phrase={route: '{"reply":"nothing reported en route"}'})
    engine, own = cyul_engine(lean)
    engine.interpreter.mode = "semi"
    say(engine, own, route, mhz=121.0)
    assert not engine.rich_model and lean.requests[-1].context == ""


def test_a_fix_spelled_out_is_the_fix():
    """ "Can we get a direct V-A-L-L-I now?": the model read VALLI, the check didn't see it in the letters, and ATC
    cleared the flight "direct V"."""
    from localtc.atc_core.readback.intents import _fix

    for said in ("Can we get a direct V-A-L-L-I now?", "request direct victor alpha lima lima india"):
        tokens = normalize(said)
        answer = parse_answer(json.dumps({"kind": "request", "intent": "request_direct", "fix": "VALLI"}), None, tokens)
        assert answer.values.get("fix") == "VALLI" and _fix(tokens) == "VALLI"
