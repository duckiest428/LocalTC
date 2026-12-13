"""Checks that what the model reports was actually said.

The model may understand a transmission; it may not invent one. Every number it
returns must appear in the pilot's words (after number normalization, with the
callsign taken out), every yes/no phrase needs a keyword from the transmission,
and every intent needs a word that signals it.
"""

from typing import Any

from localtc.atc_core.readback.normalize import Token

# Readback phrases the model can confirm, and words at least one of which the pilot must have said.
PHRASE_STEMS: dict[str, tuple[str, ...]] = {
    "cleared_for_takeoff": ("takeoff", "take", "departure"),
    "line_up_and_wait": ("line", "lineup", "lining", "position"),
    "cleared_to_land": ("land", "landing"),
    "hold_position": ("hold", "holding"),
    "descend_via": ("via",),
}


def number_tokens(tokens: list[Token]) -> list[str]:
    return [t.text.replace(",", "") for t in tokens if t.kind == "number"]


def digit_stream(tokens: list[Token]) -> str:
    return "".join(n.replace(".", "") for n in number_tokens(tokens))


def _said_number(digits: str, tokens: list[Token]) -> bool:
    """A whole number the pilot said. Not a substring: runway "6" is not in callsign "69"."""
    digits = digits.lstrip("0") or "0"
    return any((n.split(".")[0].lstrip("0") or "0") == digits for n in number_tokens(tokens))


def grounded(element: str, value: Any, tokens: list[Token]) -> bool:
    """True if ``value`` (already parsed to the element's type) was said in ``tokens``."""
    words = {t.text for t in tokens if t.kind == "word"}
    if element in PHRASE_STEMS:
        return value is True and bool(words & set(PHRASE_STEMS[element]))
    if element in ("runway", "hold_short"):
        digits = "".join(c for c in str(value) if c.isdigit())
        side = str(value)[len(digits):].upper()
        sides = {"L": {"left", "l"}, "R": {"right", "r"}, "C": {"center", "centre", "c"}}
        said_side = not side or bool(sides[side] & ({t.text for t in tokens}))  # "06" must not come back as "06R"
        return bool(digits) and _said_number(digits, tokens) and said_side
    if element == "frequency":
        full = f"{float(value):.3f}".replace(".", "").rstrip("0")
        name = full[:5] if len(full) == 6 else full  # 120.425 is also said "one two zero point four two"
        stream = digit_stream(tokens)
        return full in stream or name in stream
    if element == "squawk":
        return str(value) in digit_stream(tokens)
    if element in ("altitude", "cruise"):
        feet = int(value)
        if _said_number(str(feet), tokens):
            return True
        # "Flight level 390", or the level alone ("Clementine 390": climb and maintain three nine zero, as pilots say
        # it): three digits for hundreds of feet, from 18,000 up.
        return feet % 100 == 0 and _said_number(str(feet // 100), tokens) and ("level" in words or feet >= 18000)
    if element == "heading":
        return _said_number(str(int(value)), tokens)
    if element == "atis":
        letter = str(value).lower()
        return any(t.text == letter for t in tokens if t.kind == "letter") or letter in words
    if element == "approach":
        kind_words = {"ILS": {"ils", "i", "localizer"}, "RNAV": {"rnav", "gps", "r", "area", "rnp"}, "VISUAL": {"visual"},
                      "LOC": {"localizer", "loc", "l"}, "VOR": {"vor", "v"}, "NDB": {"ndb", "n"}, "LDA": {"lda", "l"},
                      "SDF": {"sdf", "s"}, "RNP": {"rnp", "rnav", "r"}}
        kind = value.kind.split("/")[0].split()[0]
        return (not value.runway or grounded("runway", value.runway, tokens)) and bool(words & kind_words.get(kind, set()))
    return False


# Words that must appear for the model's intent to be believed. A small model reaches for
# request_altitude whenever an altitude is mentioned, including plain check-ins.
REQUEST_WORDS = {"request", "requesting", "could", "can", "like", "want", "chance", "higher", "lower", "unable", "quest",
                 "increase", "please", "need"}  # ("quest": speech-to-text's "request")
ALTITUDE_WORDS = {"higher", "lower", "climb", "descend", "descent", "altitude", "level", "thousand", "hundred", "maintain",
                  "feet"}
INTENT_CUES: dict[str, tuple[set[str], ...]] = {  # every set needs at least one word
    "request_altitude": (REQUEST_WORDS, ALTITUDE_WORDS),
    "request_ifr_clearance": ({"ifr", "clearance", "copy", "cleared", "plan"},),
    "request_pushback": ({"push", "pushback", "pushing", "start", "startup"},),
    "ready_to_taxi": ({"taxi", "taxiway", "taxiways", "ready", "go", "done", "move", "moving", "departure", "depart", "departing", "vfr"},),  # (not "push back": that's request_pushback, Phoenix's gate F4)
    "ready_for_departure": ({"ready", "holding", "hold", "departure", "takeoff", "go", "short"},),
    "report_final": ({"final", "mile", "miles", "out", "inbound", "ils", "approach", "established", "localizer"},),
    "clear_of_runway": ({"clear", "vacated", "off", "exited"},),
    "request_taxi_parking": ({"parking", "gate", "ramp", "stand", "apron", "taxi", "taxiway", "taxiways"},),  # ("request taxiways": the taxi in)
    "request_direct": ({"direct", "straight", "shortcut"},),
    "request_hold": ({"hold", "holding"},),
    "report_holding": ({"hold", "holding"},),
    "request_deviation": ({"deviation", "deviate", "deviating", "weather", "left", "right"},),
    "report_back_on_course": ({"course", "route", "track", "rejoining", "navigation"},),
    "request_vectors": ({"vectors", "vector", "heading"},),
    "request_runway": (REQUEST_WORDS | {"prefer", "instead"}, {"runway", "ils", "rnav", "gps", "visual", "localizer", "approach"}),
    "request_return": ({"return", "returning", "back"},),
    "request_diversion": ({"divert", "diverting", "diversion", "nearest", "closest", "alternate", "vectors", "possible"},),
    "going_around": ({"around", "missed", "overshoot"},),
    "report_conditions": ({"turbulence", "chop", "choppy", "smooth", "icing", "ice", "bumpy", "ride", "shear", "rough",
                           "downdraft", "updraft"},),
    "traffic_report": ({"traffic", "looking", "contact", "sight"},),
    "request_crossing": ({"cross", "crossing"},),
    "need_time": ({"time", "minute", "minutes", "moment", "ready", "wait", "second"},),
    "request_turn": ({"turn", "left", "right"},),
    "position_report": ({"downwind", "base", "crosswind", "upwind", "midfield", "pattern", "circuit"},),
    "request_option": ({"touch", "option", "low", "stop"},),
    "report_standard": ({"standard", "std", "qne"},),
    "request_flight_following": ({"following", "advisories", "service"},),
    "request_class_b": ({"class", "bravo", "airspace", "b"},),
    "request_frequency_change": ({"frequency", "leave", "leaving", "zone", "change", "handoff", "hand", "handover", "switch",
                                  "tower", "monitor"},),
    "request_transition": ({"transition", "through", "zone", "transit", "overfly", "cross", "crossing"},),
    "request_closed_traffic": ({"circuit", "circuits", "pattern", "closed", "touch", "goes", "lap"},),
    "radio_check": ({"radio", "check", "read", "hear"},),
    # "It says N44CT is IFR to Memphis" was taken for an emergency: "say nature of emergency" to a clearance request.
    "emergency": ({"mayday", "emergency", "pan", "declare", "declaring", "fire", "smoke", "fumes", "failure", "failed",
                   "medical", "sick", "unconscious", "ill", "heart", "strike", "bird", "fuel", "pressurization",
                   "depressurization", "decompression", "hydraulic", "hydraulics", "engine", "lost", "bomb", "threat"},),
    # Asking for a repeat says so: a question the model filed as "say again" got the last transmission repeated.
    "say_again": ({"say", "again", "repeat", "missed", "pardon", "come", "didn't", "didnt", "last", "garbled", "broken",
                   "blocked", "unreadable"},),
    "pleasantry": ({"how", "day", "doing", "going", "evening", "morning", "afternoon", "busy", "weekend"},),
    "report_problem": ({"failure", "failed", "inoperative", "problem", "malfunction", "working", "unreliable", "issue",
                        "trucks", "equipment"},),
    # A request ATC can't grant still has to be a request; noise the model can't place is not one.
    "other": (REQUEST_WORDS | {"requesting", "direct", "deviation", "deviate", "vectors", "hold", "permission", "we'd",
                               "would", "need", "may"},),
}


def missing_cue(intent: str, tokens: list[Token]) -> str | None:
    """None if the words fit the intent; otherwise what's missing, for the retry message."""
    words = {t.text for t in tokens if t.kind == "word"}
    if intent == "ready_for_departure" and "position" in words and not words & {"ready", "departure", "takeoff"}:
        # "Hold position, Frontier 4204": the readback of a hold, not ready (ground handed the flight to tower for it)
        return "ready_for_departure needs ready, departure or takeoff: \"hold position\" is a readback"
    if intent in ("ready_to_taxi", "ready_for_departure") and "copy" in words and not words & {"taxi", "takeoff", "runway"}:
        # "Ground, American 1287, A4 to Detroit, ready to copy" on the clearance frequency: sent to ground as ready to taxi
        return f"{intent} doesn't fit: \"ready to copy\" asks for the IFR clearance (request_ifr_clearance)"
    if intent == "emergency" and not words & {"mayday", "pan"}:
        from localtc.atc_core.readback.intents import NOT_AN_EMERGENCY, _has_any

        if _has_any(tokens, *NOT_AN_EMERGENCY):
            return "the pilot said it isn't an emergency (or that the equipment isn't needed): not emergency"
    for cues in INTENT_CUES.get(intent, ()):
        if not words & cues:
            return f"{intent} needs a word like {', '.join(sorted(cues)[:5])}, and the pilot said none"
    return None
