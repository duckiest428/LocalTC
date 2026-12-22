"""Readback checking and intent recognition: the TOML corpus, the interpreter chain, and round-trip properties."""

import random
from dataclasses import replace
import tomllib
from pathlib import Path

import pytest

from localtc.atc_core.phraseology import TemplateLibrary
from localtc.atc_core.readback import (
    ChainInterpreter,
    GrammarInterpreter,
    InterpretContext,
    Interpretation,
    PendingReadback,
    SayAgainInterpreter,
    normalize,
)
from localtc.atc_core.readback.extract import values_equal, values_close
from localtc.atc_core.readback.normalize import render
from localtc.atc_core.values import Approach, Callsign, Phrase, Wind

CORPUS = tomllib.loads((Path(__file__).parent / "data" / "readbacks.toml").read_text(encoding="utf-8"))
CALLSIGN = Callsign("N172LT", type_name="Skyhawk")
CONTEXT = InterpretContext(callsign=CALLSIGN)
LIBRARY = TemplateLibrary.load()


def slots_from_toml(raw: dict) -> dict:
    slots = {"callsign": CALLSIGN}
    for key, value in raw.items():
        if key == "taxi_route":
            value = tuple(value)
        elif key == "approach":
            value = Approach(**value)
        elif key == "wind":
            value = Wind(**value)
        slots[key] = value
    return slots


def pending_for(instruction: str, slots: dict, attempts: int = 0) -> PendingReadback:
    rendered = LIBRARY.render(instruction, slots)
    return PendingReadback(
        instruction, rendered.controller, rendered.expected, rendered.required, rendered.optional, attempts=attempts
    )


@pytest.mark.parametrize("case", CORPUS["case"], ids=lambda c: f"{c['instruction']}:{c['text'][:40]}")
def test_readback_corpus(case):
    slots = slots_from_toml(CORPUS["slots"][case["slots"]])
    result = GrammarInterpreter().interpret(case["text"], pending_for(case["instruction"], slots), CONTEXT)
    debug = render(normalize(case["text"]))
    if case["status"] == "no_match":
        assert result.kind != "readback", debug
        return
    assert result.kind == "readback", debug
    assert result.status == case["status"], (debug, result)
    assert sorted(result.missing) == sorted(case.get("missing", [])), (debug, result)
    assert sorted(result.mismatched) == sorted(case.get("mismatched", [])), (debug, result)
    assert sorted(result.unclear) == sorted(case.get("unclear", result.unclear)), (debug, result)


@pytest.mark.parametrize("case", CORPUS["intent"], ids=lambda c: c["text"][:40])
def test_intent_corpus(case):
    result = GrammarInterpreter().interpret(case["text"], None, CONTEXT)
    if not case["intent"]:
        assert result.kind == "unknown" and result.needs_fallback
        return
    assert (result.kind, result.intent) == ("request", case["intent"]), render(normalize(case["text"]))
    for key, value in case.get("values", {}).items():
        assert result.values.get(key) == value, result


def test_callsign_detection():
    g = GrammarInterpreter()
    assert g.interpret("ready to taxi, Skyhawk 2LT", None, CONTEXT).callsign_heard
    assert g.interpret("ready to taxi november one seven two lima tango", None, CONTEXT).callsign_heard
    assert not g.interpret("ready to taxi, 5XY", None, CONTEXT).callsign_heard
    airline = InterpretContext(callsign=Callsign("ASA123", telephony="Alaska", flight_number="123"))
    assert g.interpret("ready to taxi, Alaska one twenty-three", None, airline).callsign_heard


def test_strict_callsign_makes_readback_incomplete():
    slots = slots_from_toml(CORPUS["slots"]["takeoff"])
    strict = InterpretContext(callsign=CALLSIGN, strict_callsign=True)
    result = GrammarInterpreter().interpret("Cleared for takeoff 34L", pending_for("tower.takeoff", slots), strict)
    assert (result.status, result.missing) == ("incomplete", ("callsign",))


def test_asked_again_for_the_callsign_alone_it_is_read():
    from dataclasses import replace

    slots = slots_from_toml(CORPUS["slots"]["takeoff"])
    strict = InterpretContext(callsign=CALLSIGN, strict_callsign=True)
    again = replace(pending_for("tower.takeoff", slots), required=("callsign",), optional=())
    assert GrammarInterpreter().interpret("November 172 Lima Tango", again, strict) is not None  # (it failed on the call)


def test_second_failed_attempt_needs_fallback():
    slots = slots_from_toml(CORPUS["slots"]["takeoff"])
    g = GrammarInterpreter()
    first = g.interpret("Runway 34L, 2LT", pending_for("tower.takeoff", slots, attempts=0), CONTEXT)
    second = g.interpret("Runway 34L, 2LT", pending_for("tower.takeoff", slots, attempts=1), CONTEXT)
    assert (first.status, first.needs_fallback) == ("incomplete", False)
    assert (second.status, second.needs_fallback) == ("incomplete", True)


def test_chain_uses_fallback_only_when_needed():
    chain = ChainInterpreter(GrammarInterpreter(), SayAgainInterpreter())
    assert chain.interpret("ready to taxi, 2LT", None, CONTEXT).source == "grammar"
    unknown = chain.interpret("purple monkey dishwasher", None, CONTEXT)
    assert (unknown.source, unknown.intent) == ("fallback", "say_again")
    mayday = chain.interpret("mayday mayday engine fire", None, CONTEXT)
    assert (mayday.intent, mayday.source, mayday.needs_fallback) == ("emergency", "grammar", True)


def test_emergency_beats_a_pending_readback():
    slots = slots_from_toml(CORPUS["slots"]["takeoff"])
    result = GrammarInterpreter().interpret("mayday, cleared for takeoff 34L", pending_for("tower.takeoff", slots), CONTEXT)
    assert result.intent == "emergency"


# --- round-trip properties ------------------------------------------------------------------------


def random_slots(rng: random.Random) -> dict:
    def runway() -> str:
        return f"{rng.randint(1, 36):02d}" + rng.choice(["", "L", "R", "C"])

    def squawk() -> str:
        while (code := "".join(rng.choice("01234567") for _ in range(4))) in {"0000", "1200"} or code.startswith("7"):
            pass
        return code

    names = ["A", "B", "C", "D", "E", "F", "G", "H", "J", "K", "L", "M", "N", "P", "Q", "S", "T", "W", "Y", "Z"]
    return {
        "callsign": rng.choice([CALLSIGN, Callsign("N5512K", type_name="Cherokee"), Callsign("ASA123", telephony="Alaska", flight_number="123")]),
        "destination": rng.choice(["Boeing Field", "Paine Field", "Renton Municipal"]),
        "city": rng.choice(["Seattle", "Everett", "Renton"]),
        "station": rng.choice(["Seattle Departure", "Paine Tower", "Boeing Ground", "Seattle Center"]),
        "runway": runway(),
        "hold_short": runway(),
        "frequency": round(rng.randint(118000, 136975) // 25 * 25 / 1000, 3),
        "squawk": squawk(),
        "altitude": rng.randrange(2000, 17001, 500),
        "cruise": rng.randrange(3000, 17001, 1000),
        "heading": rng.randint(1, 360),
        "speed": rng.randrange(160, 301, 10),
        "gate": rng.choice(["Gate B25", "Gate A3", "Gate 12", "Gate N1"]),
        "taxi_route": tuple(rng.choice(names) + rng.choice(["", "", str(rng.randint(1, 9))]) for _ in range(rng.randint(1, 4))),
        "hold_point": rng.choice(names) + rng.choice(["", str(rng.randint(1, 9))]),
        "turn": rng.choice(["left", "right"]),
        "side": rng.choice(["left", "right"]),
        "exit": rng.choice(names) + rng.choice(["", str(rng.randint(1, 9))]),
        "direction": rng.choice(["northbound", "southwestbound", "straight-out"]),
        "approach": Approach(rng.choice(["ILS", "RNAV"]), runway()),
        "procedure": rng.choice(["MONTN2", "SEA9", "XIBI3A", "BAYST1"]),
        "wind": Wind(rng.randrange(10, 361, 10), rng.randint(0, 25)),
        "fix": rng.choice(["BLAKO", "SEA", "Boeing Field", "Olympia"]),
        "distance": rng.randint(5, 180),
        "message": Phrase(m := rng.choice(["traffic on 3 mile final", "traffic B737 on 5 mile final", "traffic landing"]), m),
        "efc": f"{rng.randint(0, 23):02d}{rng.randint(0, 59):02d}",
    }


READBACK_TEMPLATES = sorted(t.id for t in LIBRARY.templates.values() if t.readback.required or t.readback.optional)


@pytest.mark.parametrize("instruction", READBACK_TEMPLATES)
def test_ideal_readback_is_correct(instruction):
    rng = random.Random(instruction)
    for _ in range(40):
        slots = random_slots(rng)
        text = LIBRARY.pilot_readback(instruction, slots)
        result = GrammarInterpreter().interpret(text, pending_for(instruction, slots), InterpretContext(callsign=slots["callsign"]))
        assert (result.kind, result.status) == ("readback", "correct"), (text, render(normalize(text)), result)
        assert result.callsign_heard, text


@pytest.mark.parametrize("instruction", READBACK_TEMPLATES)
def test_dropping_or_changing_an_element_is_caught(instruction):
    """Readbacks built from fragments: dropping a required element is incomplete, changing one is incorrect."""
    rng = random.Random(instruction + "drop")
    template = LIBRARY.get(instruction)
    elements = [*template.readback.required, *template.readback.optional]
    for _ in range(20):
        slots = random_slots(rng)
        pending = pending_for(instruction, slots)

        def readback(omit: str | None = None, changed: dict | None = None) -> str:
            parts = [LIBRARY.fragment(e, {**slots, **(changed or {})}) for e in elements if e != omit]
            return (sum(parts[1:], parts[0]) if parts else Phrase("", "")).spoken + ", " + LIBRARY.fill("{callsign_short}", slots)[1]

        context = InterpretContext(callsign=slots["callsign"])  # the callsign the readback is signed with
        for element in template.readback.required:
            if len(elements) > 1:
                result = GrammarInterpreter().interpret(readback(omit=element), pending, context)
                assert result.status == "incomplete" and element in result.missing, (element, readback(omit=element), result)
        for element in elements:
            if element == "destination":
                continue  # matched by name presence only, so a different airport reads as "not mentioned"
            if element == "taxi_route" and not template.readback.required:
                continue  # a new route alone (ground.taxi_amended) is expected, not checked word by word: the callsign's
                # letters after it run on into the taxiways
            other = random_slots(random.Random(rng.random()))
            if element not in other or other[element] == slots[element] or values_close(element, other[element], slots[element]):
                continue  # a near miss ("15 left" for 15) gets "confirm", tested in the corpus
            if element == "hold_short" and values_equal(element, other[element], slots[element]):
                continue  # the other end of the same runway ("32L" for 14R): the same runway to hold short of
            text = readback(changed={element: other[element]})
            result = GrammarInterpreter().interpret(text, pending, context)
            assert result.status == "incorrect" and element in result.mismatched, (element, text, render(normalize(text)), result)


def test_affirm_answers_a_confirm():
    slots = slots_from_toml(CORPUS["slots"]["contact_tower"])
    pending = pending_for("ground.handoff_tower", slots)
    # (A dropped zero of the frequency given is the frequency: "12.2" for 120.2 is no longer asked to confirm.)
    assert GrammarInterpreter().interpret("Paine Tower on 12.2, 2LT", pending, CONTEXT).status == "correct"
    confirming = replace(pending, required=("frequency",), confirming=True)
    assert GrammarInterpreter().interpret("Affirm, 2LT", confirming, CONTEXT).status == "correct"
    assert GrammarInterpreter().interpret("120.2, 2LT", confirming, CONTEXT).status == "correct"
    assert GrammarInterpreter().interpret("Affirm, 2LT", pending, CONTEXT).kind != "readback"  # nothing to confirm


ICAO = TemplateLibrary.load(style="icao")


@pytest.mark.parametrize("instruction", READBACK_TEMPLATES)
def test_ideal_icao_readback_is_correct(instruction):
    """The same round trip in ICAO wording: "climb to flight level one two zero", "holding point", "decimal",
    QNH in hectopascals, "feet" below the transition altitude."""
    from localtc.atc_core.region import Region, speaking

    rng = random.Random(instruction + "icao")
    with speaking(Region("icao", 6000)):
        for _ in range(40):
            slots = random_slots(rng)
            text = ICAO.pilot_readback(instruction, slots)
            rendered = ICAO.render(instruction, slots)
            pending = PendingReadback(instruction, rendered.controller, rendered.expected, rendered.required, rendered.optional)
            result = GrammarInterpreter().interpret(text, pending, InterpretContext(callsign=slots["callsign"]))
            assert (result.kind, result.status) == ("readback", "correct"), (text, render(normalize(text)), result)


def test_a_procedure_read_back_in_pieces_and_an_expect_time_after_departure():
    """"VAD, OSH, NN1 Departure ... Expect 330, 26 minutes after departure" was read as procedure 33026MINUTESAFTER,
    and a right readback got "negative"."""
    from localtc.atc_core.readback.extract import procedures
    from localtc.atc_core.readback.normalize import normalize

    said = normalize("Clear to Lisbon VAD, OSH, NN1 Departure, the NISFOD, climb maintain 8,000. Expect 330, 26 minutes "
                     "after departure. Departure frequency is on 125 decimal, 2, squawk 1041.")
    assert procedures(said, "OSHNN1") == ["OSHNN1"] and procedures(said) == ["OSHNN1"]
    assert procedures(normalize("descend via the laze one alpha arrival"), "LAZE1A") == ["LAZE1A"]
    assert procedures(normalize("expect FL330 26 minutes after departure")) == []


def test_a_fix_spelled_out_and_a_frequency_run_into_to():
    from localtc.atc_core.readback.extract import fixes, frequencies
    from localtc.atc_core.readback.normalize import normalize

    assert fixes(normalize("Direct to K, E, B, G, O, Air Transat 250"), "KEBGO") == ["KEBGO"]
    assert fixes(normalize("Direct. K, E, B, G, O. Air Transat 250."), "KEBGO") == ["KEBGO"]
    assert frequencies(normalize("121.02 Montreal Ground, when ready"), 121.0) == [121.0]  # "121.0 to Montreal Ground"
    assert frequencies(normalize("121.2 ground"), 121.0) == [121.2]


def test_taxiways_named_by_a_number_alone():
    """LaGuardia: "via C, B, A, 3, 5", right three times, and "negative" each time (the route stopped at A)."""
    from localtc.atc_core.readback.extract import taxi_route_matches, taxi_routes
    from localtc.atc_core.readback.normalize import normalize

    want = ("C", "B", "A", "3", "5")
    for said in ("Taxi to gate 26 via C, B, A 3 and 5, Delta 2321.", "C, B, A, 3 and 5 Delta 2321",
                 "Taxi to gate two six via charlie, bravo, alpha, three, five, Delta twenty-three twenty-one."):
        routes = taxi_routes(normalize(said), want)
        assert routes and taxi_route_matches(routes[0], want), (said, routes)


def test_a_callsign_with_a_letter_in_its_number_isnt_a_taxiway():
    """Birmingham: "via V, D, A, Emirates ninety-eight papa" was route V, D, A98, P, and "negative"."""
    from localtc.atc_core.readback.extract import callsigns, taxi_route_matches, taxi_routes, without_callsign
    from localtc.atc_core.readback.normalize import normalize
    from localtc.atc_core.values import Callsign

    emirates = Callsign.named("UAE98P")
    want = ("V", "D", "A")
    for said in ("Holding point alpha runway one five via victor, delta, alpha, Emirates ninety-eight papa.", "Taxi via v, d, a, Emirates 98P"):
        tokens = normalize(said)
        assert callsigns(tokens, emirates) == [emirates], said
        routes = taxi_routes(without_callsign(tokens, emirates), want)
        assert routes and taxi_route_matches(routes[0], want), (said, routes)


def test_a_clearance_just_given_with_a_guess_after_clear():
    from localtc.atc_core.readback.extract import ELEMENTS
    from localtc.atc_core.readback.normalize import normalize

    assert ELEMENTS["cleared_for_takeoff"](normalize("Clear photograph runway 10R, Delta 2321."), True)
    assert ELEMENTS["cleared_to_land"](normalize("Clear the line, runway 22, Delta 321."), True)
    assert not ELEMENTS["cleared_for_takeoff"](normalize("Clear photograph runway 10R, Delta 2321."))  # nothing's waiting for it
    assert not ELEMENTS["cleared_to_land"](normalize("Runway 22, Delta 321."), True)


@pytest.mark.parametrize("text", ["Cleared to land runway 28L, Delta 637.",
                                  "Cleared to land runway two eight left, Delta six thirty-seven."])
def test_a_delta_flights_callsign_is_heard(text):
    """"Delta" is a letter of the spelling alphabet: every readback of a Delta flight was "missing" its callsign."""
    delta = InterpretContext(callsign=Callsign.named("DAL637"), strict_callsign=True)
    pending = PendingReadback("tower.land", "tower", {"runway": "28L"}, ("runway", "cleared_to_land"))
    assert GrammarInterpreter().interpret(text, pending, delta).status == "correct"
    without = GrammarInterpreter().interpret("Cleared to land runway 28L", pending, delta)
    assert without.status == "incomplete" and without.missing == ("callsign",)


def test_the_models_reading_of_a_readback_asked_again_for_its_callsign():
    """ATC failed on the readback after "I still need the readback of callsign", and never answered."""
    from localtc.atc_core.llm.understand import Answer, LlmInterpreter

    pending = PendingReadback("tower.land", "tower", {"runway": "28L"}, ("callsign",))
    for heard, status in ((True, "correct"), (False, "incomplete")):
        grammar = Interpretation(kind="unknown", callsign_heard=heard, text="")
        got = LlmInterpreter._readback(normalize("Delta 637"), Answer(kind="readback"), pending, grammar, "Delta 637")
        assert (got.status if got else "incomplete") == status
