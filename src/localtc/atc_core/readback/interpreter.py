"""Interpreting pilot transmissions: the grammar interpreter, the fallback hook, and the chain.

``atc_core.llm.LlmInterpreter`` wraps the grammar with a local language model and
returns the same ``Interpretation``, so the dialogue engine doesn't care which one ran.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol

from localtc.atc_core.readback.callsign_check import judge
from localtc.atc_core.readback.extract import (
    CONTRARY_TO_HOLDING,
    ELEMENTS,
    _find_phrase,
    _has_any,
    candidates,
    values_close,
    values_equal,
    without_callsign,
)
from localtc.atc_core.readback.intents import (
    EMERGENCY,
    REQUEST_WORDS,
    IntentMatch,
    match_intents,
    requested,
    resolve,
)
from localtc.atc_core.readback.normalize import Token, normalize
from localtc.atc_core.readback.paraphrase import plainly
from localtc.atc_core.readback.questions import asks, question_topic
from localtc.atc_core.values import Callsign

Kind = Literal["readback", "request", "unknown"]
# A transmission with one of these asks for something; it isn't a readback even if it repeats a value
# ("negative, request to maintain 1,500").
ASKING = {"request", "requesting", "unable"}
Status = Literal["correct", "incorrect", "unclear", "incomplete", "no_match"]
# Asking for something on the back of a readback: "..., and can we get higher", "..., actually the ILS instead?"
FOLLOW_UP = (*REQUEST_WORDS, ("actually",), ("instead",), ("also",), ("and", "can"), ("unable",))
# "Affirm" answers a "confirm ...".
AFFIRM = {"affirm", "affirmative", "correct", "yes", "yep", "confirmed", "confirm"}
# What a pilot says around an altimeter setting read back on its own ("altimeter 3012, Delta 123", "roger, 30.12").
SETTING_WORDS = {"altimeter", "qnh", "roger", "and", "set", "setting", "checking", "check", "the", "copy", "copied",
                 "wilco", "thanks", "thank", "you", "with", "us", "we", "have", "it", "information", "good", "day"}


def setting_read_back(tokens: list[Token], callsign: Callsign | None = None) -> bool:
    """The altimeter setting said back and nothing else: "3012, Delta 123", "altimeter three zero one two", "QNH
    1013". Nobody has to read one back (FAA 7110.65 2-7-1: a pilot may), and it isn't asking for one either: it's
    a roger. It was taken for a call nobody understood, or a question about the altimeter answered with it again."""
    words = {t.text for t in tokens if t.kind == "word"}
    if callsign is not None:  # "United 1921": its words
        words -= set(f"{callsign.telephony} {callsign.type_name}".lower().replace("-", " ").split())
    if not words <= SETTING_WORDS:
        return False
    qnh = "qnh" in words

    def setting(text: str) -> bool:
        try:
            value = float(text)
        except ValueError:
            return False
        if "." not in text and value >= 1000 and not (qnh and 940 <= value <= 1060):
            value /= 100  # "3012": 30.12
        return 27.5 <= value <= 31.5 or (qnh and 940 <= value <= 1060)

    return any(t.kind == "number" and setting(t.text) for t in tokens)


@dataclass(frozen=True)
class PendingReadback:
    instruction_id: str
    controller: str
    expected: dict[str, Any]
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()
    issued_t: float = 0.0
    attempts: int = 0
    confirming: bool = False  # ATC asked "confirm ...": "affirm" is enough
    nudged: bool = False  # ATC asked "how do you read?" about it


@dataclass(frozen=True)
class InterpretContext:
    callsign: Callsign | None = None
    phase: str | None = None
    strict_callsign: bool = False
    t: float = 0.0  # event time of the transmission
    station: str | None = None  # who the pilot is talking to, e.g. "Montreal Tower"
    last_atc: str | None = None  # what that controller said last
    confidence: float | None = None  # speech-to-text confidence (None: typed)
    patient: bool = False  # ATC said "stand by": the model may take its time (``LlmInterpreter.patience_s``)
    # The rest of the moment, for the language model (the grammar doesn't need it): the controller's role, what
    # this flight is cleared for, the runway in use, and the traffic ATC called in the last few minutes.
    station_role: str | None = None  # clearance, ground, tower, departure, approach, center
    cleared_altitude_ft: int | None = None
    cleared_heading: int | None = None
    squawk: str | None = None
    runway: str | None = None
    approach: str | None = None  # the approach in use or cleared, "ILS 34R"
    traffic: str | None = None
    recent: tuple[str, ...] = ()  # the last few exchanges on this frequency, oldest first: 'ATC: "..."', 'Pilot: "..."'
    more: str = ""  # the rest of the flight, for a cloud model only (``LlmRequest.context``)


@dataclass(frozen=True)
class Interpretation:
    kind: Kind
    intent: str | None = None  # request intent, or the instruction id for readbacks
    values: dict[str, Any] = field(default_factory=dict)
    status: Status = "no_match"
    missing: tuple[str, ...] = ()
    mismatched: dict[str, Any] = field(default_factory=dict)  # element -> what the pilot said
    unclear: dict[str, Any] = field(default_factory=dict)  # element -> a near miss ATC should have confirmed
    callsign_heard: bool = False
    confidence: float = 0.0
    needs_fallback: bool = False
    source: str = "grammar"  # grammar, llm, fallback
    text: str = ""
    trigger: str | None = None  # why the language model was asked (atc_core.llm.triggers)
    exchanges: tuple[Any, ...] = ()  # LlmExchange events from interpreting this transmission
    # A request or question riding along with a readback ("cleared to land 14R, can we make it a low approach"):
    # the readback is taken, then this is answered.
    then: "Interpretation | None" = None
    asked_more: bool = False  # ... or one the grammar heard but couldn't place (the language model gets a look)
    # What each reader made of it, for the record (``AtcDecision``): the grammar's reading, the model's checked one
    # ("" when it wasn't asked or had none), and why the model's wasn't the one used.
    grammar_read: str = ""
    model_read: str = ""
    fallback: str = ""


def reading(interp: "Interpretation | None") -> str:
    """One line for what a reader made of a call: "request ready_to_taxi atis=B", "readback correct", "unknown"."""
    if interp is None:
        return ""
    if interp.kind == "readback":
        head = f"readback {interp.status}"
    elif interp.kind == "request" and interp.intent == "question":
        head = f"question {interp.values.get('topic', 'other')}"
    else:
        head = " ".join(x for x in (interp.kind, interp.intent or "") if x)
    values = " ".join(f"{k}={v}" for k, v in interp.values.items() if k not in ("topic", "asks"))
    return " ".join(x for x in (head, values) if x)


class Interpreter(Protocol):
    def interpret(self, text: str, pending: PendingReadback | None, context: InterpretContext) -> Interpretation: ...


CORRECTION = {"sorry", "correction"}


def after_correction(tokens: list) -> list:
    """What the pilot said after correcting themselves ("via Charlie. Sorry, at Charlie, via Golf Charlie"), or
    ``tokens`` itself when nothing, or only a word or two, follows the correction."""
    last = max((i for i, t in enumerate(tokens) if t.kind == "word" and t.text in CORRECTION), default=None)
    return tokens[last + 1:] if last is not None and len(tokens) - last - 1 >= 3 else tokens


# Words that ask for the IFR clearance itself, not just name the Clearance station.
CLEARANCE_ASKED = (("ifr",), ("i", "f", "r"), ("ready", "to", "copy"), ("request", "clearance"), ("requesting", "clearance"),
                   ("clearance", "to"), ("our", "clearance"), ("for", "clearance"),  # ("the", ...): "the" is dropped
                   ("clearance", "please"), ("need", "clearance"), ("get", "clearance"))


class GrammarInterpreter:
    """Deterministic: element extractors for readbacks, keyword intents for requests."""

    max_attempts = 2

    def interpret(self, text: str, pending: PendingReadback | None, context: InterpretContext) -> Interpretation:
        tokens = normalize(text)
        callsign_heard = bool(ELEMENTS["callsign"](tokens, context.callsign))
        if context.strict_callsign and not callsign_heard and context.callsign is not None:
            # Held to saying it, not to how speech-to-text spelled it ("Canada 779"): what's taken for ours on a first
            # call is ours in a readback too.
            callsign_heard = judge(tokens, context.callsign) == "ours"
        chosen, ambiguous = requested(tokens, context.station_role, context.phase)
        if chosen is not None and {"altitude", "runway"} & set(chosen.values) and len(bare := without_callsign(tokens, context.callsign)) < len(tokens) \
                and (again := requested(bare, context.station_role, context.phase)[0]) is not None and again.intent == chosen.intent:
            # "N900SB, 16,900 descending 8,000" was 900 feet, cleared to 16,900: the callsign's digits are no altitude (nor
            # runway 02 in "request the ILS, 2LT").
            own = ("altitude", "assigned", "runway")
            chosen = IntentMatch(chosen.intent, {**{k: v for k, v in chosen.values.items() if k not in own},
                                                 **{k: v for k, v in again.values.items() if k in own}})
        if chosen is not None and chosen.intent == "request_ifr_clearance" and asks(text) \
                and not _has_any(tokens, *CLEARANCE_ASKED) and not _has_any(plainly(tokens), *CLEARANCE_ASKED):
            # "Cleveland Clearance, Frontier 3916, any bad weather en route?", "San Francisco Clearance, is there any
            # restricted airspace around?": the station's name, and a question for it; nobody asked for a clearance.
            chosen, ambiguous = None, False
        if (topic := question_topic(text)) is not None and (chosen is None or chosen.intent != EMERGENCY):
            if chosen is None or (chosen.intent in ("acknowledge", "pleasantry") and asks(text)):
                # "Any idea what our departure runway will be? Thank you very much": a question, not a thank-you.
                chosen, ambiguous = IntentMatch("question", {"topic": topic}), False
            elif "topic" not in chosen.values:
                # "Short final runway 32, and can we also get the altimeter?": the report, and the question with it.
                chosen = IntentMatch(chosen.intent, {**chosen.values, "asks": topic})

        if (chosen is None or chosen.values.get("topic") == "altimeter" or chosen.intent == "acknowledge") \
                and pending is None and not asks(text) and setting_read_back(tokens, context.callsign):
            chosen, ambiguous = IntentMatch("acknowledge"), False

        if chosen is not None and chosen.intent == EMERGENCY:
            return Interpretation(
                kind="request", intent=EMERGENCY, callsign_heard=callsign_heard, confidence=1.0, needs_fallback=True, text=text
            )

        words = {t.text for t in tokens if t.kind == "word"}
        if pending is not None and not words & ASKING:
            readback = self._readback(tokens, pending, context, callsign_heard, text)
            corrected = after_correction(tokens)
            if corrected is not tokens and (readback is None or readback.status != "correct"):
                # "Via Charlie. Sorry, at Charlie, via Golf Charlie": what follows the correction, if that's right.
                # (A correction of one value, "cleared to land 14 left, correction 14 right", is already read right.)
                again = self._readback(corrected, pending, context, callsign_heard, text)
                if again is not None and again.status == "correct":
                    readback = again
            if readback is not None:
                then, unplaced = follow_up(tokens, text, lambda tail: self._readback(
                    tail, pending, context, callsign_heard, text) is not None)
                return replace(readback, then=then, asked_more=unplaced)
            if pending.confirming and words & AFFIRM:
                return Interpretation(kind="readback", intent=pending.instruction_id, status="correct",
                                      values={e: pending.expected.get(e, True) for e in pending.required},
                                      callsign_heard=callsign_heard, confidence=0.9, text=text)

        if chosen is not None:
            return Interpretation(
                kind="request",
                intent=chosen.intent,
                values=chosen.values,
                status="no_match",
                callsign_heard=callsign_heard,
                confidence=0.5 if ambiguous else 0.9,
                needs_fallback=ambiguous,
                text=text,
            )
        return Interpretation(kind="unknown", callsign_heard=callsign_heard, needs_fallback=True, text=text)

    def _readback(
        self, tokens, pending: PendingReadback, context: InterpretContext, callsign_heard: bool, text: str
    ) -> Interpretation | None:
        heard: dict[str, Any] = {}
        mismatched: dict[str, Any] = {}
        unclear: dict[str, Any] = {}
        missing: list[str] = []
        present = 0
        values_only = without_callsign(tokens, context.callsign)
        for element in (*pending.required, *pending.optional):
            if element == "callsign":  # (asked again for it alone, "JetBlue 8526": ATC failed on the call, and stayed silent)
                if callsign_heard:
                    present += 1
                continue
            expected = pending.expected.get(element, True)
            found = candidates(element, values_only, expected)
            if not found:
                if element in pending.required:
                    missing.append(element)
                continue
            present += 1
            match = next((c for c in found if values_equal(element, c, expected)), None)
            close = next((c for c in found if values_close(element, c, expected, context.confidence)), None)
            if match is not None:
                heard[element] = match
            elif close is not None:
                if element in pending.required:
                    unclear[element] = close
                # (An optional one only half heard -- the departure frequency as "129.2" -- holds nothing up.)
            else:
                mismatched[element] = found[0]
        if "hold_short" in missing and _has_any(values_only, *CONTRARY_TO_HOLDING):
            # Told to hold short, read back as going onto the runway ("cleared for takeoff runway 27"):
            # the one readback that must be corrected, never let through or answered with "say again".
            missing.remove("hold_short")
            mismatched["hold_short"] = "onto the runway"
            present += 1
        if "hold_short" in missing and _has_any(values_only, ("hold", "short"), ("holding", "short")):
            # "Hold short, Air Canada 779": the instruction, without the runway it's for, which a hold short
            # readback has to name. Incomplete ("read back hold short runway 06L"), not "say again".
            present += 1
        if present == 0:
            return None  # not a readback of the pending instruction
        if context.strict_callsign and not callsign_heard:
            missing.append("callsign")
        if mismatched:
            status: Status = "incorrect"
        elif unclear:
            status = "unclear"
        elif missing:
            status = "incomplete"
        else:
            status = "correct"
        total = len(pending.required) + len(pending.optional)
        return Interpretation(
            kind="readback",
            intent=pending.instruction_id,
            values=heard,
            status=status,
            missing=tuple(missing),
            mismatched=mismatched,
            unclear=unclear,
            callsign_heard=callsign_heard,
            confidence=present / total if total else 1.0,
            needs_fallback=status != "correct" and pending.attempts + 1 >= self.max_attempts,
            text=text,
        )


def follow_up(tokens: list[Token], text: str, echoes: Callable[[list[Token]], bool] = lambda tail: False,
              ) -> tuple["Interpretation | None", bool]:
    """What the pilot asked for after reading back, when the grammar can place it: "cleared to land 14R, and
    can we get the altimeter?" is the readback, then a question about the altimeter. None when nothing was
    asked, or it can't tell what (the language model gets a look: ``llm.triggers``, "compound"), or the "ask"
    is the readback itself in other words (``echoes``: "we'd like to cross runway 8R" to "cross runway 08R").
    The second value: something was asked that the grammar couldn't place."""
    starts = [end - len(phrase) for phrase in FOLLOW_UP for end in _find_phrase(tokens, phrase)]
    starts = [i for i in starts if i > 0]
    asked = "?" in text
    if not starts and not asked:
        return None, False
    tail = tokens[min(starts):] if starts else tokens
    if echoes(tail):
        return None, False
    # (Not a check-in or a report: "a left turn out of here" is no "out of 3,000".)
    chosen, ambiguous = resolve([m for m in match_intents(tail) if m.intent not in ("checkin", "position_report")])
    if starts and chosen is not None and not ambiguous and chosen.intent not in ("acknowledge", "report_final", "say_again"):
        return Interpretation(kind="request", intent=chosen.intent, values=chosen.values, confidence=0.9, text=text), False
    question = " ".join(t.text for t in tail) + ("?" if asked else "")
    if (topic := question_topic(question)) is not None:
        return Interpretation(kind="request", intent="question", values={"topic": topic}, confidence=0.8, text=text), False
    return None, True


class SayAgainInterpreter:
    """Phase 1 fallback: anything the grammar can't resolve gets "say again"."""

    def interpret(self, text: str, pending: PendingReadback | None, context: InterpretContext) -> Interpretation:
        return Interpretation(kind="unknown", intent="say_again", source="fallback", text=text)


class ChainInterpreter:
    def __init__(self, primary: Interpreter, fallback: Interpreter) -> None:
        self.primary, self.fallback = primary, fallback

    def interpret(self, text: str, pending: PendingReadback | None, context: InterpretContext) -> Interpretation:
        result = self.primary.interpret(text, pending, context)
        if not result.needs_fallback:
            return result
        if result.intent == EMERGENCY:
            return result  # handled deterministically; the fallback may add detail in Phase 2
        fallback = self.fallback.interpret(text, pending, context)
        if result.kind == "readback" and fallback.intent == "say_again":
            # A readback the grammar knows is incomplete or wrong ("hold short", no runway): what's missing is
            # the answer, as when the language model times out; "say again" would lose it.
            return result
        return fallback
