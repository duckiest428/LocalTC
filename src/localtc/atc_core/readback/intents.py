"""Pilot-initiated requests and reports, matched by keyword phrases plus slot extraction."""

from dataclasses import dataclass, field
from typing import Any

from localtc.atc_core.readback.extract import (
    _find_phrase,
    _has_any,
    _number,
    _runway_at,
    altitudes,
    hold_short,
    runways,
)
from localtc.atc_core.readback.expected import ALWAYS, GROUND_PHASES, is_expected
from localtc.atc_core.readback.normalize import Token
from localtc.atc_core.readback.paraphrase import plainly

EMERGENCY = "emergency"


@dataclass(frozen=True)
class IntentMatch:
    intent: str
    values: dict[str, Any] = field(default_factory=dict)


ATIS_FILLERS = {"in", "and", "an", "is", "the", "uh", "um"}  # "we have information in Delta": speech-to-text's "in"


def _atis(tokens: list[Token]) -> str | None:
    def letter(t: Token) -> bool:
        return t.kind == "letter" or (t.kind == "word" and len(t.text) == 1)

    for phrase in (("information",), ("atis",), ("info",)):
        for i in _find_phrase(tokens, phrase):
            if i < len(tokens) and letter(tokens[i]):
                return tokens[i].text.upper()
            if i + 1 < len(tokens) and tokens[i].text in ATIS_FILLERS and letter(tokens[i + 1]):
                return tokens[i + 1].text.upper()
    return None


def _reported_altitudes(tokens: list[Token]) -> list[int]:
    """Altitudes in check-ins: "2,000 climbing 5,000", "level five thousand", "with you at 3000"."""
    found = []
    for i, token in enumerate(tokens):
        if token.kind == "number" and token.text.isdigit() and 500 <= int(token.text) <= 60000 and int(token.text) % 100 == 0:
            found.append(int(token.text))
        if token.text in ("level", "fl") and i + 1 < len(tokens) and (num := _number(tokens, i + 1)) and num.isdigit():
            value = int(num) * 100 if int(num) < 1000 else int(num)  # "level 120" is flight level 120
            if value not in found:
                found.append(value)
    return found


def _asked_level(tokens: list[Token]) -> list[int]:
    """The level a request names right after its word: "request flight level 290", "request FL290", "requesting
    17,000" ("Spirit 283, request flight level 290" was taken for a check-in at FL290, and went unanswered)."""
    for i, token in enumerate(tokens):
        if token.text not in ("request", "requesting"):
            continue
        j, level = i + 1, False
        while j < len(tokens) and tokens[j].text in ("flight", "level", "fl", "to", "for", "a", "climb", "descent"):
            level = level or tokens[j].text in ("level", "fl")
            j += 1
        num = _number(tokens, j) if j < len(tokens) else None
        after = tokens[j + 1].text if j + 1 < len(tokens) else ""
        if num and num.isdigit() and after not in ("knots", "degrees", "heading", "miles", "feet"):
            # ("Request 380", "is three eight zero possible": three figures alone are a flight level, never a heading.)
            alone = len(num) == 3 and 100 <= int(num) <= 600 and after not in ("heading", "degrees")
            value = int(num) * 100 if (level or alone) and int(num) < 1000 else int(num)
            if 1000 <= value <= 60000 and value % 100 == 0:
                return [value]
    return []


def _any_runway(tokens: list[Token]) -> str | None:
    """A runway mentioned in a report ("holding short runway 34L", "clear of 14R", "final runway 14R");
    after "correction", the corrected one."""
    for i in reversed(range(len(tokens))):
        if tokens[i].text == "correction":
            if found := runways(tokens[i:]) + hold_short(tokens[i:]):
                return found[0]
            if (hit := _runway_at(tokens, i + 1)) is not None:  # "..., correction 08"
                return hit[0]
    return next(iter(runways(tokens) + hold_short(tokens)), None)


REQUEST_WORDS = (("request",), ("requesting",), ("ready", "for"), ("ready", "to"), ("can", "we"), ("could", "we"),
                 ("like", "to"), ("looking", "for"))
START_WORDS = (("startup",), ("start", "up"), ("engine", "start"), ("engines", "start"), ("start", "engines"),
               ("start", "the", "engines"), ("start", "engine"), ("request", "start"), ("requesting", "start"))
PUSH_READBACK = (("approved",), ("discretion",), ("tail",), ("facing",), ("face",))


def _instructed(tokens: list[Token]) -> bool:
    """An altitude given as an instruction ("climb and maintain 5,000", "descend to 3,000"), which makes a
    call a readback. "1,300 feet climbing 5,000 feet" only reports altitudes: a check-in."""
    # ("On the climb to FL240" is a check-in's way of saying climbing.)
    return any(t.text in ("maintain", "climb", "descend") and (i == 0 or tokens[i - 1].text not in ("on", "in"))
               for i, t in enumerate(tokens)) and bool(altitudes(tokens))


def _direction(tokens: list[Token]) -> str | None:
    """ "request climb" / "higher": up; "request descent" / "lower": down; else None."""
    # Only words that mean a level change: "up" and "down" turn up in everything ("people up there").
    if _has_any(tokens, ("climb",), ("higher",)):
        return "up"
    if _has_any(tokens, ("descent",), ("descend",), ("lower",)):
        return "down"
    return None


FIX_STOP = {"to", "the", "a", "direct", "please", "for", "if", "able", "possible", "when", "request", "requesting"}
CONDITION_WORDS = ("turbulence", "chop", "choppy", "icing", "ice", "bumpy", "smooth", "shear", "rough")
APPROACH_WORDS = {"ils": "ILS", "localizer": "LOC", "loc": "LOC", "rnav": "RNAV", "gps": "RNAV", "rnp": "RNP",
                  "visual": "VISUAL", "vor": "VOR", "ndb": "NDB", "lda": "LDA", "sdf": "SDF"}


def _fix(tokens: list[Token]) -> str | None:
    """What follows "direct": "request direct BLAKO" -> "BLAKO", "direct to the airport" -> "airport", spelled out
    ("direct V-A-L-L-I", "direct victor alpha lima lima india") -> "VALLI", never the first letter alone."""
    for i in _find_phrase(tokens, ("direct",)):
        spelled = ""
        for token in tokens[i:]:
            if len(token.text) != 1 or not token.text.isalpha() or token.kind not in ("word", "letter"):
                break
            spelled += token.text
        if len(spelled) > 1:
            return spelled.upper()
        words = []
        for token in tokens[i:]:
            if token.text in FIX_STOP and not words:
                continue
            if token.kind != "word" or token.text in FIX_STOP or len(words) == 2:
                break
            words.append(token.text)
        if words:
            return " ".join(words).upper() if len(words[0]) <= 5 and len(words) == 1 else " ".join(words).title()
    return None


def _hold_at(tokens: list[Token]) -> str | None:
    """Where a hold is asked for: "request holding at BLAKO" -> "BLAKO"; None: wherever ATC says."""
    for start in (("hold", "at"), ("holding", "at"), ("hold", "over"), ("holding", "over")):
        for i in _find_phrase(tokens, start):
            words = []
            for token in tokens[i:]:
                if token.text in FIX_STOP and not words:
                    continue
                if token.kind != "word" or token.text in FIX_STOP or len(words) == 2:
                    break
                words.append(token.text)
            if words:
                return " ".join(words).upper() if len(words) == 1 and len(words[0]) <= 5 else " ".join(words).title()
    return None


NOT_A_HOLD = (("hold", "short"), ("holding", "short"), ("hold", "position"), ("holding", "position"),
              ("holding", "point"), ("on", "hold"))
HOLD_REQUESTS = (("request", "hold"), ("request", "holding"), ("requesting", "hold"), ("requesting", "holding"),
                 ("like", "to", "hold"), ("hold", "as", "published"), ("can", "we", "hold"), ("need", "to", "hold"),
                 ("holding", "instructions"), ("could", "we", "hold"), ("want", "to", "hold"))
LEAVE_HOLD = (("leave", "the", "hold"), ("out", "of", "the", "hold"), ("exit", "the", "hold"), ("leaving", "the", "hold"),
              ("ready", "to", "continue"), ("ready", "to", "proceed"), ("continue", "inbound"))
BACK_ON_COURSE = (("back", "on", "course"), ("back", "on", "route"), ("back", "on", "track"), ("rejoining",),
                  ("on", "course", "now"), ("resuming", "own", "navigation"), ("clear", "of", "the", "weather"),
                  ("clear", "of", "weather"))


def _deviation(tokens: list[Token]) -> dict[str, Any]:
    """ "request 20 degrees left for weather": the side and the degrees (each None when not said)."""
    side = "left" if _has_any(tokens, ("left",)) else "right" if _has_any(tokens, ("right",)) else None
    degrees = None
    for i, token in enumerate(tokens):
        if token.kind == "number" and token.text.isdigit() and 5 <= int(token.text) <= 90 \
                and i + 1 < len(tokens) and tokens[i + 1].text in ("degrees", "degree"):
            degrees = int(token.text)
    return {"side": side, "degrees": degrees}


# A diversion: "request vectors to the nearest suitable airport", "we need to divert to Yuma".
DIVERT_WORDS = (("divert",), ("diverting",), ("diversion",), ("nearest",), ("closest",), ("alternate",),
                ("land", "as", "soon", "as", "possible"))
RETURN_WORDS = (("return",), ("returning",), ("back", "to"))
# "Cancel diversion", "we are cancelling our diversion and continuing to our intended destination", "we're not
# diverting": back to where it was going (each had been another request to divert).
CANCEL_DIVERSION = (("cancel", "diversion"), ("cancel", "the", "diversion"), ("cancel", "our", "diversion"),
                    ("canceling", "diversion"), ("canceling", "our", "diversion"), ("cancelling", "diversion"),
                    ("cancelling", "our", "diversion"), ("cancelling", "the", "diversion"),
                    ("canceling", "the", "diversion"), ("not", "diverting"), ("no", "longer", "diverting"),
                    ("don't", "need", "to", "divert"), ("do", "not", "need", "to", "divert"), ("no", "need", "to", "divert"),
                    ("original", "destination"), ("intended", "destination"), ("originally", "intended"),
                    ("continuing", "to", "our", "destination"), ("continue", "to", "our", "destination"),
                    ("resume", "to", "destination"), ("disregard", "the", "diversion"), ("disregard", "diversion"))
DIVERT_SKIP = FIX_STOP | {"nearest", "closest", "suitable", "airport", "airfield", "field", "aerodrome", "an", "alternate",
                          "vectors", "vector", "divert", "diverting", "diversion", "please", "immediate", "immediately"}
NOT_A_PLACE = {"final", "runway", "ils", "rnav", "gps", "visual", "localizer", "approach", "heading", "downwind", "base"}


def _divert_to_place(tokens: list[Token]) -> str | None:
    """The place before "airport" in "go to Koltsovo airport" (the words after the last "to" or "at")."""
    at = next((i for i, t in enumerate(tokens) if t.text in ("airport", "airfield", "aerodrome")), None)
    if at is None:
        return None
    start = max((i for i, t in enumerate(tokens[:at]) if t.text in ("to", "at")), default=None)
    if start is None:
        return None
    words = [t.text for t in tokens[start + 1:at] if t.kind == "word" and t.text not in ("the", "a", "an")]
    return " ".join(words).title() if words else None


def _divert_to(tokens: list[Token]) -> str | None:
    """Where a diversion is to, after the last "to": "Yuma", "Palm Springs", "KNYL" (spelled out). None for "the
    nearest suitable airport": ATC picks."""
    if _has_any(tokens, ("nearest",), ("closest",)):
        return None  # ("land at the nearest airport due to engine failure": it isn't going to "engine failure")
    asked = next((i for i, t in enumerate(tokens) if t.text in ("vectors", "vector", "divert", "diverting", "diversion")), 0)
    starts = [i for i, t in enumerate(tokens) if t.text == "to" and i > asked]  # not "unable to make it"
    if not starts:
        return None
    words: list[str] = []
    for token in tokens[starts[-1] + 1:]:
        if token.text in DIVERT_SKIP or token.kind not in ("word", "letter") or token.text in NOT_A_PLACE:
            if words or token.text in NOT_A_PLACE:
                break
            continue
        words.append(token.text)
        if len(words) == 4:
            break
    if not words:
        return None
    if all(len(w) == 1 for w in words) and len(words) in (3, 4):
        return "".join(words).upper()  # an ICAO code, spelled out: "kilo november yankee lima"
    return " ".join(w for w in words if len(w) > 1).title() or None


def _turn(tokens: list[Token]) -> str | None:
    """ "we'd like a left turn after departure": a turn on departure, not a heading."""
    if not _has_any(tokens, ("after", "departure"), ("after", "takeoff"), ("on", "departure"), ("out", "of", "here")):
        return None
    if _has_any(tokens, ("left", "turn"), ("turn", "left"), ("left", "downwind"), ("left", "crosswind")):
        return "left"
    if _has_any(tokens, ("right", "turn"), ("turn", "right"), ("right", "downwind"), ("right", "crosswind")):
        return "right"
    return None


HEDGED = (("might",), ("may", "need"), ("later",), ("possibly",), ("let", "you", "know"), ("keep", "you", "posted"))
CORRECTING = {"actually", "sorry", "correction", "instead", "rather", "mean"}
WEATHER_WORDS = (("weather",), ("cell",), ("cells",), ("storm",), ("storms",), ("thunderstorm",), ("buildup",),
                 ("buildups",), ("cumulus",), ("cb",), ("cbs",))


def start_only(tokens) -> bool:
    """Asking to start the engines, with no push: "Ground, NBV requesting engine startup" (a GA ramp)."""
    pushing = _has_any(tokens, ("pushback",), ("push",), ("bush", "back"), ("back", "and", "start"))
    return _has_any(tokens, *START_WORDS) and _has_any(tokens, *REQUEST_WORDS) and not pushing \
        and not _has_any(tokens, ("approved",), ("discretion",))


def tail_side(tokens: list[Token]) -> str | None:
    """The way the pilot wants the tail pushed: "can we tail left?", "can we get it to the left?". The first one
    said: "tail left, since tailing right makes no sense from our gate" wants the left. Unless the pilot corrects
    themselves: "tail left. Actually, sorry, can we get a tail right?" wants the right."""
    said = [(i, token.text) for i, token in enumerate(tokens)
            if token.text in ("left", "right") and any(t.text in ("tail", "tails", "tailing", "to", "towards")
                                                       for t in tokens[max(0, i - 3):i])
            # ("ready to taxi, left crosswind departure": a pattern leg, not the tail)
            and not (i + 1 < len(tokens) and tokens[i + 1].text in ("downwind", "crosswind", "base", "traffic", "pattern", "turn"))]
    if not said:
        return None
    first = said[0]
    for i, side in said[1:]:
        if any(t.text in CORRECTING for t in tokens[first[0] + 1:i]):
            first = (i, side)
    return first[1]


# An emergency whatever words come with it: smoke or fire on board.
EMERGENCY_WORDS = (("smoke",), ("on", "fire"), ("engine", "fire"), ("cabin", "fire"), ("cockpit", "fire"), ("fire", "in"),
                   ("fire", "on", "board"), ("fire", "warning"), ("engine", "failure"), ("engine", "failed"), ("lost", "an", "engine"),
                   ("immediate", "land"), ("immediate", "landing"), ("land", "immediately"))
# "Emergency" said of something else, or said not to be one: "emergency equipment not necessary" declared an emergency
# on a flight that had just cancelled one.
NOT_AN_EMERGENCY = (("not", "an", "emergency"), ("no", "emergency"), ("not", "emergency"), ("not", "declaring"),
                    ("negative", "emergency"), ("negative", "on", "an", "emergency"), ("negative", "on", "the", "emergency"),
                    ("not", "necessary"), ("not", "needed"), ("not", "required"), ("unnecessary",),
                    ("no", "need"), ("don't", "need"), ("do", "not", "need"), ("won't", "need"), ("cancel",))
EMERGENCY_COMPOUNDS = (("emergency", "equipment"), ("emergency", "services"), ("emergency", "vehicles"),
                       ("emergency", "trucks"), ("emergency", "crews"))
NEED_TIME = (("more", "time"), ("not", "ready"), ("not", "quite", "there"), ("not", "quite", "ready"), ("few", "minutes"),
             ("few", "more", "minutes"), ("a", "minute"), ("a", "moment"), ("give", "us", "a"), ("little", "more", "time"),
             ("bit", "more", "time"), ("need", "a", "minute"), ("standby", "for", "a"))
PLEASANTRIES = (("how", "are", "you"), ("how's", "it", "going"), ("hows", "it", "going"), ("how", "is", "it", "going"),
                ("how's", "your", "day"), ("how", "is", "your", "day"), ("how", "you", "doing"))


def _traffic(tokens: list[Token]) -> str | None:
    if _has_any(tokens, ("negative", "contact"), ("not", "in", "sight"), ("no", "joy")):
        return "negative"
    if _has_any(tokens, ("in", "sight"), ("have", "the", "traffic"), ("has", "the", "traffic"), ("got", "the", "traffic"),
                ("have", "traffic"), ("has", "traffic"), ("traffic", "insight")):
        return "in_sight"
    if _has_any(tokens, ("looking",)) and not _looking_for_something(tokens):
        return "looking"
    return None


def _looking_for_something(tokens: list[Token]) -> bool:
    """ "Looking for push", "we're looking for higher": asking for it, not looking out for the traffic."""
    for i in _find_phrase(tokens, ("looking", "for")):
        if i < len(tokens) and tokens[i].text not in ("traffic", "the", "him", "her", "them", "it", "that", "a", "an"):
            return True
    return False


CANCEL_WORDS = (("cancel",), ("cancelling",), ("canceling",), ("cancelled",), ("canceled",), ("terminate",),
                ("terminating",), ("close",), ("closing",))
FOLLOWING_WORDS = (("flight", "following"), ("vfr", "advisories"), ("traffic", "advisories"), ("radar", "advisories"),
                   ("flight", "information", "service"), ("basic", "service"), ("traffic", "service"),
                   ("radar", "service"))
OPTION_WORDS = {("touch", "and", "go"): "touch_and_go", ("touch", "go"): "touch_and_go", ("the", "option"): "option",
                ("stop", "and", "go"): "stop_and_go", ("low", "approach"): "low_approach", ("full", "stop"): "full_stop"}
PATTERN_LEGS = (("midfield",), ("downwind",), ("base",), ("crosswind",), ("upwind",), ("abeam",))
PATTERN_WORDS = (*PATTERN_LEGS, ("in", "the", "pattern"), ("in", "the", "circuit"))  # "remaining in the pattern" asks
CLOSED_WORDS = (("closed", "traffic"), ("remain", "in", "the", "pattern"), ("remaining", "in", "the", "pattern"),
                ("staying", "in", "the", "pattern"), ("pattern", "work"), ("remain", "in", "the", "circuit"),
                ("remaining", "in", "the", "circuit"), ("circuit", "work"), ("circuits",), ("staying", "in", "the", "circuit"),
                ("touch", "and", "goes"), ("touch", "and", "go's"), ("touch", "goes"), ("pattern", "work"), ("another", "circuit"),
                ("another", "lap"), ("in", "the", "pattern", "for"), ("closed", "pattern"))
COMPASS = ("north", "south", "east", "west", "northeast", "northwest", "southeast", "southwest")


def _vfr_direction(tokens: list[Token]) -> str | None:
    """A VFR departure's way out, as ATC approves it: "to the north" and "northbound" are "northbound";
    "straight out" is "straight-out"."""
    if _has_any(tokens, ("straight", "out")):
        return "straight-out"
    if _has_any(tokens, *CLOSED_WORDS):
        return "closed-traffic"
    if _has_any(tokens, ("departure",), ("depart",), ("departing",), ("departures",)):
        # "Right downwind departure" (Montgomery's tower had only straight out to give): the side and the leg flown out.
        # Only with "departure": "entering right downwind" is the way in, and pattern work keeps its closed traffic.
        for side in ("left", "right"):
            for leg in ("downwind", "crosswind"):
                if _has_any(tokens, (side, leg)):
                    return f"{side} {leg}"
    words = [t.text for t in tokens]
    for word in words:
        for point in COMPASS:
            if word in (point, f"{point}bound"):
                return f"{point}bound"
    return None


def _option(tokens: list[Token]) -> str | None:
    """ "touch_and_go", "stop_and_go", "low_approach", "option" or "full_stop" when the pilot asks for one."""
    return next((kind for phrase, kind in OPTION_WORDS.items() if _has_any(tokens, phrase)), None)


def _runway_asked(tokens: list[Token]) -> str | None:
    """The runway a request names, with or without the word: "request RNAV 35" was the RNAV to 17, the one in use."""
    if named := runways(tokens):
        return named[0]
    for i, token in enumerate(tokens):
        if token.text not in APPROACH_WORDS:
            continue
        j = i + 1
        while j < len(tokens) and tokens[j].text in ("w", "x", "y", "z", "approach", "to", "for", "the"):
            j += 1  # ("the RNAV zulu 35")
        after = tokens[j + 1].text if j + 1 < len(tokens) else ""
        if j < len(tokens) and tokens[j].kind == "number" and after not in ("miles", "mile", "minutes", "degrees", "knots", "feet") \
                and (hit := _runway_at(tokens, j)) is not None:
            return hit[0]
    return None


def match_intents(tokens: list[Token]) -> list[IntentMatch]:
    """All intents present, most specific first."""
    matches: list[IntentMatch] = []

    def add(intent: str, **values: Any) -> None:
        matches.append(IntentMatch(intent, {k: v for k, v in values.items() if v is not None}))

    # VFR: flight following, a Class B clearance, the option and the way out ride along with the main call
    # ("ready to taxi, VFR to the north, request flight following"), or stand alone (end of this function).
    following = True if _has_any(tokens, *FOLLOWING_WORDS) else None
    class_b = True if _has_any(tokens, ("class", "b"), ("b", "airspace"), ("b", "clearance"), ("into", "b"),
                                ("b", "departure"), ("class", "bravo"), ("bravo", "airspace"), ("bravo", "clearance"),
                                ("into", "the", "bravo"), ("control", "zone")) and _has_any(tokens, *REQUEST_WORDS) else None
    option = _option(tokens)
    direction = _vfr_direction(tokens)
    vfr = {"flight_following": following, "class_b": class_b, "direction": direction}
    # ("fl": "iberia 657 FL170", typed, was no reading at all and the centre asked for the altitude read back)
    checkin_words = (("climbing",), ("descending",), ("level",), ("fl",), ("with", "you"), ("checking", "in"), ("leaving",),
                     ("passing",), ("through",), ("out", "of"), ("cruising",), ("on", "climb"), ("on", "descent"),
                     ("in", "climb"), ("in", "descent"), ("on", "way", "up"), ("on", "way", "down"))
    # "climbing 4,500, request a Class Bravo clearance": a check-in asking for Class B, not an IFR clearance
    b_in_flight = bool(class_b) and _has_any(tokens, *checkin_words)
    # Cancelling: the IFR flight plan ("cancel IFR", "cancelling my IFR flight, proceeding VFR"), the flight plan itself
    # ("close my flight plan"), or the radar service ("cancel flight following", "terminate radar services", "cancel VFR")
    cancelling = _has_any(tokens, *CANCEL_WORDS)
    special_vfr = _has_any(tokens, ("special", "vfr"), ("special", "v", "f", "r"), ("svfr",))
    if cancelling and _has_any(tokens, ("ifr",), ("i", "f", "r"), ("instrument", "flight")):
        add("cancel_ifr")
    elif cancelling and _has_any(tokens, ("flight", "plan")):
        add("close_flight_plan")
    elif cancelling and (following or _has_any(tokens, ("vfr",), ("radar",), ("following",), ("advisories",))):
        add("cancel_following")
        following = vfr["flight_following"] = None  # (not asking for it)
    elif special_vfr and _has_any(tokens, *REQUEST_WORDS, ("we'd",), ("like",), ("able",)):
        # "request Special VFR into the zone", "request Special VFR out of the surface area to the north"
        leaving = _has_any(tokens, ("out",), ("leave",), ("leaving",), ("depart",), ("departure",), ("departing",))
        add("request_special_vfr", leaving=True if leaving else None, direction=direction)

    # (Not "a passenger feels sick but it's not an emergency".)
    # "Emergency" alone, unless it's the word in "emergency equipment" (asking for the trucks, or saying they aren't needed)
    declared = _has_any(tokens, ("declare",), ("declaring",), ("declared",)) \
        or _has_any(tokens, ("emergency",)) and not _has_any(tokens, *EMERGENCY_COMPOUNDS)
    if _has_any(tokens, ("mayday",), ("pan", "pan")) or (declared or _has_any(tokens, *EMERGENCY_WORDS)) \
            and not _has_any(tokens, *NOT_AN_EMERGENCY):
        add(EMERGENCY)
    if _has_any(tokens, ("std",), ("qne",), ("on", "standard"), ("standard", "pressure"), ("standard", "altimeter"),
                ("standard", "setting"), ("set", "standard"), ("to", "standard")) \
            or any(t.kind == "number" and t.text in ("29.92", "2992", "1013") for t in tokens) \
            and not _has_any(tokens, ("request",), ("say",), ("what",)):
        add("report_standard")  # "we're on STD up here": the altimeter set to 29.92 / 1013, a statement, not a problem
    if _has_any(tokens, ("radio", "check"), ("comm", "check"), ("how", "do", "you", "read"), ("radio", "test")):
        add("radio_check")
    if _has_any(tokens, ("say", "again"), ("repeat",), ("didn't", "copy"), ("did", "not", "copy"), ("say", "that", "again")):
        add("say_again")
    landing = _has_any(tokens, ("clear", "to", "land"), ("cleared", "to", "land"), ("clearance", "to", "land"),
                       ("landing", "clearance"), ("clear", "for", "landing"), ("cleared", "for", "landing"))
    if _has_any(tokens, ("clearance",), ("ifr", "to"), ("i", "f", "r", "to"), ("ready", "to", "copy"), ("request", "ifr"),
                ("requesting", "ifr"), ("as", "filed"),
                # speech-to-text: "request I for to Orlando", "request eye for", "request IF are"
                ("request", "i", "for"), ("request", "eye", "for"), ("request", "if", "are"), ("i", "for", "to")) \
            and not _has_any(
        tokens, ("cleared",), ("taxi",),  # "Clearance, request taxi": the station's name, not an IFR request
        ("altitude", "clearance"),  # "increase altitude clearance to 3,000": a level asked for, in the air
        ("to", "takeoff"), ("takeoff", "clearance"), ("for", "takeoff"),  # the takeoff's clearance, from the tower
        ("contact", "clearance"), ("contacting", "clearance"),  # reading back "contact Vancouver Clearance"
    ) and not landing and not b_in_flight:
        add("request_ifr_clearance", atis=_atis(tokens), **vfr)
    pushing = _has_any(tokens, ("pushback",), ("push", "back"), ("push", "and", "start"), ("push", "start"),
                       ("back", "and", "start"), ("bush", "back"), ("push", "pack"),  # speech-to-text: "request back and start"
                       ("back", "at", "the", "start"), ("back", "in", "start"), ("back", "and", "startup"),  # "request back at the start"
                       ("push", "and", "startup"), ("back", "an", "start"),
                       ("request", "push"), ("ready", "for", "push"), ("ready", "to", "push"))
    tail = tail_side(tokens)
    if pushing and _has_any(tokens, *PUSH_READBACK) and not _has_any(tokens, *REQUEST_WORDS):
        add("acknowledge")  # "push back at my discretion, tail right": reading back the approval, not asking again
    elif pushing or (tail is not None and _has_any(tokens, *REQUEST_WORDS)):
        add("request_pushback", tail=tail)  # "can we tail left?" asks for the pushback the other way round
    elif start_only(tokens):
        add("request_pushback", start_only=True)  # "requesting engine startup": a GA stand, no push
    parking = _has_any(tokens, ("to", "parking"), ("taxi", "parking"), ("taxi", "gate"), ("taxi", "stand"), ("to", "the", "ramp"), ("to", "ramp"), ("to", "the", "gate"), ("to", "gate"),
                       ("to", "a", "gate"), ("to", "our", "gate"), ("to", "the", "stand"), ("to", "a", "stand"), ("to", "stand"),
                       ("to", "the", "apron"))
    if _has_any(tokens, ("clear", "of", "runway"), ("clear", "of", "the", "runway"), ("clear", "runway"), ("clear", "of"), ("off", "the", "runway")):
        add("clear_of_runway", runway=_any_runway(tokens))
    wants_stand = _has_any(tokens, ("request", "gate"), ("request", "parking"), ("request", "stand"), ("request", "ramp"),
                           ("requesting", "gate"), ("requesting", "parking"), ("gate", "assignment"), ("which", "gate"),
                           ("request", "taxi", "to", "gate"), ("request", "taxi", "gate"), ("for", "gate"), ("to", "our", "gate"),
                           ("get", "gate"), ("grab", "gate"), ("have", "gate"), ("another", "gate"), ("different", "gate"),
                           ("at", "our", "gate"), ("gate", "instead"), ("other", "gate"), ("where", "do", "you", "want"))
    if (parking and _has_any(tokens, ("taxi",))) or (wants_stand and not pushing):
        add("request_taxi_parking")  # "request taxi to the gate", "request gate", "request parking"
    elif [t.text for t in tokens[-3:]] == ["can", "we", "go"] or _has_any(tokens, ("ready", "to", "taxi"), ("request", "taxi"), ("requesting", "taxi"), ("taxi", "with"), ("ready", "for", "taxi"),
                  ("get", "taxi"), ("have", "taxi"), ("taxi", "please"), ("like", "taxi"), ("a", "taxi"),
                  ("taxi", "for", "departure"), ("taxi", "for", "the", "departure"),
                  ("request", "ifr", "taxi"), ("taxi", "to", "runway"), ("taxi", "to", "active"), ("taxi", "to", "the", "active"),
                  ("taxi", "to", "the", "runway")):
        add("ready_to_taxi", atis=_atis(tokens), **vfr)
    elif direction is not None and _has_any(tokens, ("departure",), ("depart",), ("departing",)) \
            and _has_any(tokens, *REQUEST_WORDS, ("pick", "up"), ("we'd",), ("with", "information")) \
            and not _has_any(tokens, ("ready", "for"), ("holding", "short"), ("hold", "short"), ("runway",)):
        # "At the eastern ramp, we'd like to pick up a departure to the west with information Foxtrot": a VFR flight
        # asking ground for its taxi, the way out said instead of "ready to taxi" (it got "unable" at St-Hubert).
        add("ready_to_taxi", atis=_atis(tokens), **vfr)
    # "Ground, de-icing is finished", "done de-icing, request taxi to runway": the taxi out from the pad (Montreal's
    # ground answered "copy that" to the first: no word in it it knew).
    if _has_any(tokens, ("deiced",), ("de", "iced")) or (
            _has_any(tokens, ("deicing",), ("de", "icing"), ("deice",), ("de", "ice"))
            and _has_any(tokens, ("complete",), ("completed",), ("finished",), ("done",), ("over",))):
        if (taxi := next((m for m in matches if m.intent == "ready_to_taxi"), None)) is not None:
            taxi.values["deiced"] = True
        else:
            add("ready_to_taxi", atis=_atis(tokens), deiced=True)
    taxi_asked = _has_any(tokens, ("a", "taxi"), ("request", "taxi"), ("get", "taxi"), ("taxi", "for")) \
        and not _has_any(tokens, ("ready", "for", "departure"), ("ready", "for", "takeoff"))
    # Asking about the departure ("what runway can we expect to depart from?", "we're just asking for the departure
    # runway") isn't being ready for it: only "ready ..." itself counts then (it got a taxi clearance).
    asking = _has_any(tokens, ("what",), ("which",), ("when",), ("where",), ("how",), ("asking",), ("disregard",),
                      ("expect",))
    ready = _has_any(tokens, ("ready", "for", "departure"), ("ready", "for", "takeoff"), ("ready", "to", "go"), ("good", "to", "go"),
                     ("ready", "for", "take", "off"), ("ready", "to", "depart"), ("ready", "to", "departure"),
                     ("ready", "for", "departures"), ("ready", "in", "sequence")) \
        and not _has_any(tokens, ("go", "to", "runway"))  # "ready to go to the runway": the taxi
    if not taxi_asked and (ready or not asking and _has_any(
        tokens, ("like", "to", "get", "the", "departure"), ("get", "the", "departure"), ("request", "departure"),
        ("for", "departure"), ("to", "depart"), ("for", "takeoff"), ("to", "takeoff"), ("takeoff", "clearance"),
        ("request", "the", "departure"), ("like", "the", "departure"),
    )):
        add("ready_for_departure", runway=_any_runway(tokens), **vfr)
    elif (hold_short(tokens) or _has_any(tokens, ("holding", "point"), ("at", "the", "holding"))) and not _has_any(
            tokens, ("taxi",), ("via",), ("cleared",), ("hold", "position"), ("holding", "position")):
        # "Tower, holding short runway 06L" / "holding point Charlie 1" is a departure request; a taxi
        # readback names a route instead.
        add("ready_for_departure", runway=_any_runway(tokens), **vfr)
    # (Strictly: "holding short" heard as "holding shore", with "we'd like to get the departure", is no hold.)
    holding = _has_any(tokens, ("hold",), ("holding",)) and not _has_any(tokens, *NOT_A_HOLD, ("runway",))
    if holding and _has_any(tokens, *LEAVE_HOLD) or _has_any(tokens, *LEAVE_HOLD[:4]):
        add("request_hold", leave=True)  # "ready to continue" out of a hold asked for
    elif holding and _has_any(tokens, *HOLD_REQUESTS):
        add("request_hold", fix=_hold_at(tokens))
    elif holding and _has_any(tokens, ("in", "the", "hold"), ("in", "holding"), ("established", "holding"),
                              ("entering", "the", "hold"), ("entering", "hold"), ("in", "the", "holding")):
        add("report_holding")
    weather = _has_any(tokens, *WEATHER_WORDS)
    if _has_any(tokens, ("deviation",), ("deviate",), ("deviating",)) and not _has_any(tokens, ("altitude", "deviation"),
                                                                                         ("heading", "deviation")):
        add("request_deviation", **_deviation(tokens))
    elif weather and _has_any(tokens, ("left",), ("right",)) and _has_any(tokens, *REQUEST_WORDS, ("need",), ("want",)):
        add("request_deviation", **_deviation(tokens))  # "request 20 degrees right for weather", "can we go 20 left for weather"
    if _has_any(tokens, *BACK_ON_COURSE):
        add("report_back_on_course")
    # "For the ILS approach runway 30L, we have information G" to tower: on the approach (it got "copy that").
    for_approach = _has_any(tokens, ("for", "ils"), ("for", "the", "ils"), ("for", "rnav"), ("for", "the", "rnav"),
                            ("for", "rnp"), ("for", "the", "approach"), ("on", "the", "ils"), ("on", "ils")) \
        and not _has_any(tokens, *REQUEST_WORDS, ("expect",), ("expecting",), ("vectors",), ("vector",), *checkin_words)
    if not holding and (for_approach or _has_any(tokens, ("mile", "final"), ("miles", "final"), ("on", "final"), ("short", "final"),
                                 ("inbound",), ("on", "the", "approach"), ("on", "approach"), ("established",),
                                 ("for", "the", "visual"), ("field", "in", "sight"), ("runway", "in", "sight"))
                        or landing):
        add("report_final", runway=_any_runway(tokens), option=option)  # also "are we cleared to land?"
    elif _has_any(tokens, *(PATTERN_LEGS if direction == "closed-traffic" else PATTERN_WORDS)) and not _instructed(tokens) \
            and not _has_any(tokens, ("enter",), ("join",), ("make",)) \
            and not (direction or "").endswith(("downwind", "crosswind")):  # ("right downwind departure": the way out)
        add("position_report", option=option)  # "midfield left downwind 27": a pattern report
    wanted = altitudes(tokens) or ([n for n in _reported_altitudes(tokens) if n >= 1000]
                                   if _has_any(tokens, ("higher",), ("lower",), ("climb",), ("descend",)) else []) \
        or _asked_level(tokens)
    # (Speech-to-text's "Quest climb to 3,000" for "request"; "please increase altitude clearance to 3,000": both went
    # unanswered or to clearance delivery, the second while flying toward the hills at 2,000.)
    if _has_any(tokens, ("request",), ("requesting",), ("like",), ("can", "we"), ("could", "we"), ("quest",),
                ("increase",), ("please",), ("altitude", "clearance")) and wanted:
        add("request_altitude", altitude=wanted[0])  # "request to maintain 1,500", "request higher, 7000"
    elif _has_any(tokens, ("request",), ("requesting",), ("like",), ("can", "we"), ("could", "we")) and (
            direction := _direction(tokens)) is not None:
        add("request_altitude", direction=direction)  # "request climb": ATC picks the altitude
    asking = _has_any(tokens, ("request",), ("requesting",), ("like",), ("can", "we"), ("could", "we"), ("able", "to"),
                      ("want",), ("need",))
    if _has_any(tokens, ("cross",), ("crossing",)) and asking:
        crossed = runways(tokens) + hold_short(tokens) + [hit[0] for i in _find_phrase(tokens, ("cross",))
                                                          if (hit := _runway_at(tokens, i)) is not None]
        if crossed or _has_any(tokens, ("runway",)):  # (a number that's no runway, "cross runway 224": ground knows which)
            add("request_crossing", runway=crossed[0] if crossed else "")  # "request to cross runway 08R"
    if (turn := _turn(tokens)) is not None:
        add("request_turn", turn=turn)
    if _has_any(tokens, ("going", "around"), ("go", "around"), ("going", "round"), ("go", "round"), ("missed", "approach"),
                ("executing", "missed")) \
            and not _has_any(tokens, ("another", "go", "around"), ("going", "to", "do"), ("probably",), ("might",),
                             ("if", "we"), ("in", "case"), ("may", "have"),
                             *(("around", word) for word in ("this", "that", "some", *(w[0] for w in WEATHER_WORDS)))):
        # (Nor "we need to go around this cell": a deviation.)
        # (Not "we're probably going to do another go around" asking for another runway: not going around now.)
        add("going_around")
    if (traffic := _traffic(tokens)) is not None and (_has_any(tokens, ("traffic",)) or traffic != "in_sight"):
        add("traffic_report", traffic=traffic)
    if _has_any(tokens, ("direct",)) and not _has_any(tokens, ("disregard",)) and (fix := _fix(tokens)):
        add("request_direct", fix=fix)
    approach = next((APPROACH_WORDS[t.text] for t in tokens if t.text in APPROACH_WORDS), None)
    if approach == "LOC" and _has_any(tokens, ("back", "course")):
        approach = "LOC BC"
    returning = _has_any(tokens, *RETURN_WORDS)
    place = _divert_to(tokens) if _has_any(tokens, ("vectors",), ("vector",), *DIVERT_WORDS) else None
    # "We should go to Koltsovo airport", "head to the Yekaterinburg airport": somewhere else to land ("say again")
    if place is None and _has_any(tokens, ("go", "to"), ("head", "to"), ("land", "at"), ("proceed", "to")) \
            and _has_any(tokens, ("airport",), ("airfield",), ("aerodrome",)) \
            and not _has_any(tokens, ("gate",), ("stand",), ("nearest",), ("closest",), ("suitable",)):
        place = _divert_to_place(tokens)
    cancelling = _has_any(tokens, *CANCEL_DIVERSION)
    if cancelling:
        add("cancel_diversion")
    diverting = not returning and not cancelling and (_has_any(tokens, *DIVERT_WORDS) or (
        place is not None and not approach and not runways(tokens)))  # "vectors to Yuma": somewhere else to land
    # "Request the STAR", "follow the published arrival", "can we fly the STAR instead of vectors", "resume own
    # navigation": the arrival flown as filed, no more headings. (A pilot vectored far off the arrival couldn't ask.)
    wants_star = (asking or _has_any(tokens, ("resume",), ("follow",), ("fly",), ("rejoin",))) \
        and _has_any(tokens, ("star",), ("published", "arrival"), ("the", "arrival"), ("own", "navigation")) \
        and not _has_any(tokens, ("atis",), ("information",), ("frequency",))
    if wants_star and not diverting:
        add("request_star")
    if diverting and _has_any(tokens, *HEDGED):
        diverting = False  # "we might need to divert later, we'll let you know": not yet
    if diverting:
        add("request_diversion", fix=place)
    elif _has_any(tokens, ("vectors",), ("vector",)) and not wants_star:
        add("request_vectors", runway=_runway_asked(tokens), approach=approach)
    if asking and returning and not diverting:
        add("request_return")
    # (Not "20 left for weather": no runway 20L.)
    if asking and (approach or runways(tokens)) and not _has_any(tokens, ("taxi",), ("final",)) \
            and not (weather and not approach):
        add("request_runway", runway=_runway_asked(tokens), approach=approach)
    if any(t.text in CONDITION_WORDS for t in tokens) and not asking:
        add("report_conditions", conditions=" ".join(t.text for t in tokens if t.kind == "word" and t.text in (
            *CONDITION_WORDS, "light", "moderate", "severe", "occasional", "continuous")))
    if _has_any(tokens, *checkin_words) and not _instructed(tokens):
        reported = _reported_altitudes(tokens)
        add("checkin", altitude=reported[0] if reported else None, assigned=reported[1] if len(reported) > 1 else None,
            atis=_atis(tokens), **vfr)
    carried = {"request_ifr_clearance", "ready_to_taxi", "ready_for_departure", "checkin"}
    asks = _has_any(tokens, *REQUEST_WORDS, ("we'd",), ("we", "would"), ("like",))
    if not matches and asks and _has_any(tokens, ("frequency", "change"), ("leave", "the", "zone"), ("leaving", "the", "zone"),
                                         ("leave", "the", "frequency"), ("leave", "the", "control", "zone"), ("leave", "your", "frequency")):
        add("request_frequency_change", direction=vfr["direction"])  # "request frequency change", "request to leave the zone westbound"
    handoff = _has_any(tokens, ("handoff",), ("hand", "off"), ("handover",), ("hand", "over"))
    if not matches and _has_any(tokens, ("tower",)) and (handoff or (
            (asks or _has_any(tokens, ("can", "i"), ("could", "i"), ("may", "we"), ("may", "i")))
            and _has_any(tokens, ("switch",), ("over", "to"), ("go", "to"), ("contact",), ("frequency",), ("monitor",),
                         ("change",)))) and not _instructed(tokens):
        # "Request handoff to tower" taxiing out: ground said "copy that, continue taxiing". (Asked, not "contact tower
        # 118.1", a readback.)
        add("request_frequency_change")
    transiting = _has_any(tokens, ("transition",), ("through", "the", "zone"), ("through", "your", "airspace"),
                          ("through", "the", "class"), ("cross", "the", "zone"), ("crossing", "the", "zone"), ("overfly",),
                          ("zone", "transit"), ("transit",))
    if transiting and all(m.intent == "checkin" for m in matches):
        matches.clear()  # "request transition through the zone northbound": not a check-in ("through" is one of its words)
    if not matches and _has_any(tokens, ("transition",), ("through", "the", "zone"), ("through", "your", "airspace"),
                                ("through", "the", "class"), ("cross", "the", "zone"), ("crossing", "the", "zone"),
                                ("overfly",), ("over", "the", "field"), ("zone", "transit"), ("transit",)):
        add("request_transition", direction=vfr["direction"], altitude=next(iter(altitudes(tokens) or _reported_altitudes(tokens)), None))
    if not matches and vfr["direction"] == "closed-traffic" and asks:
        add("request_closed_traffic")  # "we'd like to do some touch and goes": on the ground the taxi, in the air closed traffic
    if not matches and _has_any(tokens, ("vfr", "departure"), ("vfr", "flight"), ("depart", "vfr")) and asks \
            and not _has_any(tokens, ("ready", "for"), ("holding", "short")):
        add("ready_to_taxi", atis=_atis(tokens), **vfr)  # "request VFR departure" from the ramp
    if not any(m.intent in carried for m in matches):
        if following:
            add("request_flight_following", direction=direction)
        elif class_b:
            add("request_class_b")
    if option and not any(m.intent in ("report_final", "position_report") for m in matches):
        add("request_option", option=option)
    if not matches and _has_any(tokens, *NEED_TIME):
        add("need_time")  # "give us a few more minutes": ATC waits to hear "ready"
    if not matches and _has_any(tokens, *PLEASANTRIES):
        add("pleasantry")  # "how are you doing today?": a word back, nothing to do
    if not matches and reports_problem(tokens):
        add("report_problem")  # alone; with other calls the engine hears it anyway (AtcEngine._problem)
    if not matches and _has_any(tokens, ("tail", "left"), ("tail", "right"), ("push", "approved"), ("face", "east"),
                                ("face", "west"), ("face", "north"), ("face", "south"), ("facing",)):
        add("acknowledge")  # reading back a pushback approval
    if not matches and _has_any(tokens, ("hold", "position"), ("holding", "position"), ("holding", "short", "of", "traffic"),
                                ("give", "way"), ("giving", "way"), ("have", "the", "traffic"), ("behind", "the"),
                                ("continue", "approach"), ("continuing", "approach"), ("continuing",)):
        add("acknowledge")  # "hold position, B737 crossing" / "give way to the A320": the pilot waits, nothing to answer
    if not matches and _has_any(tokens, ("on", "course"), ("back", "on", "course"), ("to", "course"), ("on", "our", "route"),
                                ("on", "the", "route"), ("rejoining",), ("rejoin",), ("on", "track")):
        add("acknowledge")  # "I show myself on course", "returning to course": an answer to "say intentions" (a roger)
    if not matches and _has_any(tokens, ("roger",), ("wilco",), ("copy",), ("will", "comply"), ("disregard",), ("thanks",),
                                ("thank", "you"), ("affirm",), ("affirmative",), ("copy", "that"), ("good", "day"),
                                ("stand", "by"), ("standby",), ("standing", "by"), ("will", "stand", "by"),
                                ("frequency", "change", "approved"), ("squawk", "vfr"), ("squawking", "vfr")):
        add("acknowledge")
    return matches


# Something wrong that isn't a mayday or pan-pan: ATC acknowledges, and rolls the trucks if asked.
EQUIPMENT_WORDS = (("trucks",), ("fire", "trucks"), ("crash", "trucks"), ("emergency", "equipment"), ("equipment",),
                   ("emergency", "services"), ("fire", "services"))
PROBLEM_WORDS = (("failure",), ("failed",), ("inoperative",), ("malfunction",), ("not", "working"), ("unreliable",),
                 ("low", "fuel"), ("minimum", "fuel"), ("fuel", "critical"))


def reports_problem(tokens: list[Token]) -> str | None:
    """ "equipment" when the pilot asks for the trucks, "problem" for a failure report, else None. ("Emergency equipment
    not necessary" is neither: "roger, equipment standing by" was the answer to it.)"""
    if _has_any(tokens, *EQUIPMENT_WORDS):
        return None if _has_any(tokens, *NOT_AN_EMERGENCY) else "equipment"
    return "problem" if _has_any(tokens, *PROBLEM_WORDS) else None


# Intents that legitimately appear together; the first one is used.
COMPATIBLE = [
    {"request_taxi_parking", "clear_of_runway"},
    {"going_around", "report_final"},  # "going around, runway 08": no longer a final report
    {"going_around", "checkin"},  # "going around, 1,000 climbing 2,200": the check-in with approach after it
    {"request_vectors", "request_runway"},  # "request vectors for the ILS 26"
    {"request_direct", "request_runway"},
    {"request_crossing", "request_runway"},  # "request to cross runway 08R"
    {"ready_for_departure", "request_turn"},  # "holding short, ready, request a left turn out"
    {"ready_for_departure", "checkin"},  # "holding short, ready" can contain "level"-like noise
    {"ready_for_departure", "request_runway"},  # "holding short runway 25L, we'd like the departure"
    {"ready_for_departure", "position_report"},  # "ready for departure, remaining in the pattern"
    {"position_report", "request_runway"},  # "midfield downwind 34, request touch and go"
    {"position_report", "request_turn"},
    {"request_deviation", "request_direct"},  # "deviating left, then direct BLAKO": the deviation first
    {"request_deviation", "request_turn"},
    {"report_back_on_course", "request_direct"},
    {"request_hold", "request_direct"},
    {"request_hold", "checkin"},  # "ready to continue out of the hold" ("out of": a check-in's words)
    {"report_holding", "checkin"},  # "established in the hold at BLAKO, level 120"
    {"request_altitude", "checkin"},  # "Spirit 283, request flight level 290" ("level": a check-in's word): the request
]


def resolve(matches: list[IntentMatch], role: str | None = None, phase: str | None = None) -> tuple[IntentMatch | None, bool]:
    """Pick the intent; returns (match, ambiguous). Two calls that don't go together are settled by the one that
    makes sense to this controller (``role``) now (``phase``): "ready, runway 27" to the tower is the departure."""
    if not matches:
        return None, False
    emergency = next((m for m in matches if m.intent == EMERGENCY), None)
    if emergency is not None:
        return emergency, False
    # (Not with flight following or a Class B clearance riding along: the engine reads those off whichever call has them,
    # and "request flight following ..., flight level 70" isn't asking for 7,000.)
    riding = any(m.values.get("flight_following") or m.values.get("class_b") for m in matches)
    for found in (matches, [m for m in matches if (role is not None or phase is not None) and not riding
                            if is_expected(m.intent, role, phase) and m.intent not in ("acknowledge", "pleasantry")]):
        intents = {m.intent for m in found}
        if found and (len(intents) == 1 or any(intents <= group for group in COMPATIBLE)):
            return next((m for m in found if m.intent == "request_taxi_parking"), found[0]), False
    return matches[0], True


# A call too loose for the grammar's phrases ("delta 123, ready", "uh, push?", "higher?"), read by its one telling word,
# and only as something this controller can be asked for now: (words, intent, values).
KEYWORDS: tuple[tuple[tuple[tuple[str, ...], ...], str, dict[str, Any]], ...] = (
    ((("pushback",), ("push",)), "request_pushback", {}),
    ((("clearance",), ("ifr",)), "request_ifr_clearance", {}),
    ((("taxi",), ("gate",), ("parking",), ("stand",)), "request_taxi_parking", {}),
    ((("taxi",),), "ready_to_taxi", {}),
    ((("takeoff",), ("departure",), ("depart",)), "ready_for_departure", {}),
    ((("higher",), ("climb",)), "request_altitude", {"direction": "up"}),
    ((("lower",), ("descent",), ("descend",)), "request_altitude", {"direction": "down"}),
    ((("hold",), ("holding",)), "request_hold", {}),
    ((("vectors",),), "request_vectors", {}),
    ((("divert",), ("diversion",)), "request_diversion", {}),
    ((("deviation",), ("deviate",)), "request_deviation", {}),
    ((("vacated",), ("clear",)), "clear_of_runway", {}),
    ((("cross",), ("crossing",)), "request_crossing", {}),
)
SHORT_CALL = 6  # words, with the callsign's and the station's


def _ready_for(role: str, phase: str) -> str | None:
    """What "ready" alone is ready for: the departure to the tower, the clearance to delivery, the taxi to ground once
    pushed back. (At the gate, to ground, it could be the push or the taxi.)"""
    if role == "tower" and phase in GROUND_PHASES:
        return "ready_for_departure"
    if role == "clearance" and phase == "PARKED":
        return "request_ifr_clearance"
    if role == "ground":
        return {"PUSHBACK": "ready_to_taxi", "TAXI_OUT": "ready_for_departure", "RUNWAY_HOLD": "ready_for_departure"}.get(phase)
    return None


NOT_ASKED = (("negative",), ("unable",), ("disregard",), ("cancel",), ("no",), ("don't",), ("dont",), ("don", "t"),
             ("not",), ("accept",), ("fine",),
             # an instruction read back ("contact Vancouver Clearance 121.4"), or a goodbye: nothing asked
             ("contact",), ("contacting",), ("cleared",), ("squawk",), ("squawking",), ("maintain",), ("so", "long"),
             ("good", "day"), ("approved",), ("expect",))


def by_keyword(tokens: list[Token], role: str | None, phase: str | None) -> IntentMatch | None:
    """What a call no phrase matched asks for, by its telling word, when there's only one thing it can be here. None
    without a controller and a phase to go by, or with a word that turns it down ("negative", "disregard")."""
    if role is None or phase is None or _has_any(tokens, *NOT_ASKED, *HEDGED):
        return None
    # Only a short call, or one that asks: "we've burnt a thousand kilos of fuel holding here and traffic ..." is talk,
    # not a request for a hold; "holding at runway 23, waiting to cross" keeps the taxi it's waiting on.
    # (At the gate, a call saying IFR is the clearance asked for, however long: "Bandar Abbas International to Sanandaj
    # in the Boeing 707, IFR" got "say again".)
    ifr_call = phase in ("PARKED", "PUSHBACK") and _has_any(tokens, ("ifr",), ("i", "f", "r"))
    if sum(t.kind == "word" for t in tokens) > SHORT_CALL and not _has_any(tokens, ("request",)) and not ifr_call:
        return None
    found = [(intent, values) for words, intent, values in KEYWORDS
             if _has_any(tokens, *words) and is_expected(intent, role, phase) and intent not in ALWAYS]
    if not found and _has_any(tokens, ("ready",)) and (ready := _ready_for(role, phase)) is not None:
        found = [(ready, {})]
    intents = {intent for intent, _ in found}
    if not intents or not (len(intents) == 1 or any(intents <= group for group in COMPATIBLE)):
        return None
    intent, values = found[0]
    if intent == "request_direct" or (intent == "request_crossing" and not runways(tokens) + hold_short(tokens)):
        return None
    if intent in ("ready_for_departure", "report_final", "clear_of_runway"):
        values = {**values, "runway": _any_runway(tokens)}
    if intent in ("ready_to_taxi", "request_ifr_clearance"):
        values = {**values, "atis": _atis(tokens)}
    if intent == "request_deviation":
        values = {**values, **_deviation(tokens)}
    if intent == "request_crossing":
        values = {**values, "runway": (runways(tokens) + hold_short(tokens))[0]}
    return IntentMatch(intent, {k: v for k, v in values.items() if v is not None})


# What a call read word for word can come out as when it was a request said loosely: "could we get flight level 340"
# has a check-in's "level", "delta 123 looking for push" a traffic report's "looking".
LOOSE_READINGS = {"checkin", "traffic_report", "acknowledge", "pleasantry", "position_report", "need_time"}


def requested(tokens: list[Token], role: str | None = None, phase: str | None = None) -> tuple[IntentMatch | None, bool]:
    """What the call asks for or reports, and whether that's unsure (``resolve``). The words as said first; then put
    plainly (``paraphrase.plainly``: "can I get push" is "request pushback"); then, to this controller now, its one
    telling word (``by_keyword``: "delta 123, ready" to the tower is ready for departure)."""
    chosen, ambiguous = resolve(match_intents(tokens), role, phase)
    if chosen is not None and chosen.intent.startswith("request_") and declined(tokens):
        return IntentMatch("acknowledge"), False
    if chosen is None or ambiguous or chosen.intent in LOOSE_READINGS:
        plain = plainly(tokens)
        if plain != tokens:
            again, unsure = resolve(match_intents(plain), role, phase)
            if again is not None and not unsure and (chosen is None or ambiguous or again.intent not in LOOSE_READINGS):
                chosen, ambiguous = again, False
        if chosen is None or ambiguous:
            guessed = by_keyword(plain, role, phase)
            if guessed is not None:
                chosen, ambiguous = guessed, False
    if chosen is None and _call_up(tokens):
        chosen = IntentMatch("checkin")  # "Krasnoyarsk Tower, AZV3529": calling them (it got "roger", twice)
    return chosen, ambiguous


STATION_WORDS = {"tower", "ground", "control", "approach", "departure", "center", "centre", "radar", "clearance",
                 "delivery", "apron", "director", "radio", "information", "arrival", "terminal"}
CALL_UP_FILLER = {"this", "is", "hello", "hi", "good", "morning", "afternoon", "evening", "day", "with", "you", "on",
                  "frequency", "the", "and", "again"}


def _call_up(tokens: list[Token]) -> bool:
    """Only the station's name and the flight's callsign: a call to a controller, waiting to be answered."""
    words = [t.text for t in tokens if t.kind == "word"]
    return len(tokens) <= 8 and any(w in STATION_WORDS for w in words) \
        and any(t.kind in ("number", "letter") for t in tokens) \
        and sum(1 for w in words if w not in STATION_WORDS and w not in CALL_UP_FILLER) <= 3 \
        and not any(w in CALL_UP_NOT for w in words)


CALL_UP_NOT = {p[0] for p in NOT_ASKED if len(p) == 1} | {"say", "confirm", "request", "requesting", "contact", "monitor"}


# "Negative, we don't need vectors", "we don't want to hold", "no need for lower": a request turned down, not made.
DECLINED = (("don", "t", "need"), ("don", "t", "want"), ("do", "not", "need"), ("do", "not", "want"), ("no", "need"),
            ("not", "necessary"), ("no", "longer", "need"), ("won", "t", "need"), ("will", "not", "need"))


def declined(tokens: list[Token]) -> bool:
    return _has_any(tokens, *DECLINED)
