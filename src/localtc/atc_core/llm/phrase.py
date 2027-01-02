"""The language model wording ATC's replies.

Two jobs, both after the engine has decided what the reply is:
- ``reply``: the words for what has no template, an answer to a free-form question or declining a request
  the engine doesn't support. Checked before it goes on the air: no instructions or approvals (no "cleared",
  "climb", "contact", "squawk", ...), every number from the facts it was given, short.
- ``reword``: the words for a reply the script already has (a taxi clearance, "contact departure 124.0"), in
  the modes where the model words ATC's replies (``[llm] mode``). Checked the other way round: every number,
  runway, name and instruction word of the script's reply is in it, and nothing is added (no number, approval,
  negation or instruction the script didn't give). The readback ATC expects stays the script's.
The callsign is added by the template, not the model. Anything that fails twice is the template's words, and
the engine records why (``AtcDecision``).
"""

import json
import re
import time
from collections.abc import Callable
from dataclasses import replace

from localtc.atc_core.llm.backend import LlmBackend, LlmRequest, patience, waits
from localtc.atc_core.phraseology import speech, tongues
from localtc.atc_core.readback.translate import sounds_english, to_english
from localtc.atc_core.values import Phrase
from localtc.markup import unmarked
from localtc.sim_api import LlmExchange

# [llm] beyond_facts: the model may answer from what it knows as well, where the sim's data says nothing.
FACTS_RULE = """- Use only the facts given. Never invent numbers, names or information: nothing is closed, restricted, active or \
delayed unless the facts say so."""
BEYOND_RULE = """- Use the facts first. Where they say nothing, you may answer from what a controller would know about aviation and \
this airport; if you don't know, say the information isn't available. Never contradict the facts."""

SYSTEM_TEMPLATE = """You word one short reply for an air traffic controller, in standard radio phraseology. \
The controller has already decided what to say; you only put it into words.
- You are the controller named in the facts: answer as that station would.
{facts_rule}
- Use only the facts that answer what the pilot said; never list the others.
- Never give or approve an instruction: no clearances, altitudes, headings, frequencies to contact, squawk codes \
or taxi routes, and never say "approved". If the pilot asks for something like that, say "unable" and, if it \
fits, "continue as filed".
- Decision answer: answer what the pilot asked. If the facts answer only part of it, give that part and say the \
rest isn't available (you have no weather reports along the route or at other airports unless the facts say so). \
If they answer none of it, say "unable, information not available".
- Decision reply: the pilot said something that is no request (small talk, thanks, a remark, a correction). Reply \
briefly and politely as a busy controller would ("roger", "copy that", "no problem"); if they're right or wrong \
about something in the facts, say so. If the facts say you are waiting for a readback the pilot didn't give, ask \
for it: "read back the altitude".
- At most 20 words. Do not start with the callsign; it is added for you."""


def system(beyond_facts: bool = False) -> str:
    return SYSTEM_TEMPLATE.replace("{facts_rule}", BEYOND_RULE if beyond_facts else FACTS_RULE)


SYSTEM = system()

SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"}}, "required": ["reply"],
          "additionalProperties": False}

EXAMPLES: tuple[tuple[str, str], ...] = (
    ('Pilot asked: "any weather to report at quebec"\nDecision: answer\nFacts: controller Montreal Center; time 1412Z; '
     'Quebec wind 240@8; Quebec altimeter 29.92',
     '{"reply":"Quebec wind 240 at 8, altimeter 29.92"}'),
    ('Pilot asked: "request direct Quebec"\nDecision: decline\nFacts: controller Montreal Center; destination Quebec; '
     'phase cruise; cleared altitude FL230',
     '{"reply":"unable direct at this time, continue as filed"}'),
    ('Pilot asked: "any bad weather on the way to Phoenix today"\nDecision: answer\nFacts: controller San Diego Ground; '
     'destination Phoenix; wind 270@6; altimeter 29.98; departure runway 27; here and now: wind 270 at 6, altimeter 29.98',
     '{"reply":"no weather reports along your route available, San Diego wind 270 at 6, altimeter 29.98"}'),
    ('Pilot asked: "how long until we get there"\nDecision: answer\nFacts: controller Seattle Approach; time 0230Z; '
     'landing runway 16L; ATIS information C',
     '{"reply":"unable, information not available"}'),
    ('Pilot asked: "how are you doing today"\nDecision: reply\nFacts: controller Denver Ground; phase parked; '
     'wind 180@9; departure runway 17R',
     '{"reply":"doing well, thanks for asking"}'),
    ('Pilot asked: "negative, that plane is not in our way"\nDecision: reply\nFacts: controller Toronto Ground; '
     'phase taxi out; wind 360@13; departure runway 33R; ATIS information T',
     '{"reply":"roger, thanks for letting me know"}'),
)

BANNED = {"cleared", "clear", "climb", "descend", "maintain", "turn", "heading", "contact", "squawk", "taxi", "approved",
          "proceed", "vectors", "expect", "line", "takeoff", "monitor", "identify", "pushback", "push", "vacate", "cross"}
# Instructions in more than one word ("copy, hold short runway 25R, pushback tail left" to a clearance request).
BANNED_PHRASES = re.compile(r"\bhold(?:ing)? (?:short|position)\b|\btail (?:left|right)\b|\bgo around\b|\bgive way\b")
# A pilot's words, or a chat show's, in a controller's instruction: "maintain 9,000 feet, copy that, thanks",
# "good afternoon, welcome, copy that, thanks, maintain FL330".
# (and the chat a controller has no time for: "continue, runway 30L, no problem", "you're looking good up here")
ATC_NEVER = re.compile(r"\bcopy(?: that)?\b|\bwelcome\b|\bappreciate\b|\bno worries\b|\bcheers\b|\bawesome\b|\bno problem\b|"
                       r"\blooking good\b|\byou'?re (?:all )?good\b|\ball good\b|\bno delay\b")
# "Thanks" the model tacks on ("start up approved, thanks, advise ready to taxi", "copy that, thanks"): taken out,
# the rest kept. Pilots wanted ATC's thank-yous gone.
THANKS = re.compile(r",?\s*\b(?:thanks(?: a lot| very much)?|thank you(?: very much)?|appreciate it)\b(?!\s+for\b)[.!]?",
                    re.IGNORECASE)


# "When able" the model tacks on ("push back and start up approved, tail left when able", "cross runway 09 when able",
# "descend via OLAHS3 ... when able", "roger, no rush, when able"): the pilot's own time given where the controller gave
# none. Taken out of an instruction that didn't have it.
# ("No rush" with it: "altimeter 29.90, no rush", to a pilot who'd asked for the altimeter.)
WHEN_ABLE = re.compile(r",?\s*\b(?:no rush\b(?:,?\s*when (?:able|ready)\b)?|when (?:able|ready)\b)", re.IGNORECASE)


def without_when_able(text: str) -> str:
    out = WHEN_ABLE.sub("", text).strip()
    out = re.sub(r"\s+([,.!?])", r"\1", out)
    out = re.sub(r"^[,\s]+|,(?=[.!?]?$)", "", out).strip()
    return out if re.search(r"[a-z0-9]", out, re.IGNORECASE) else text


def without_thanks(text: str) -> str:
    """``text`` with the thank-yous taken out ("taxi to runway 24R via F, thanks." -> "taxi to runway 24R via F."); as
    it was when that's all there is ("Thank you.")."""
    out = THANKS.sub("", text).strip()
    out = re.sub(r"\s+([,.!?])", r"\1", out)
    out = re.sub(r"^[,\s]+|,(?=[.!?]?$)", "", out).strip()
    if not re.search(r"[a-z0-9]", out, re.IGNORECASE):
        return text
    return out if out[-1] in ".!?" or not text.rstrip().endswith((".", "!", "?")) else out + "."


# The prompt's own words ("phase arrival in effect") and navaids it wasn't told about ("ILS not available").
INTERNAL = {"phase", "facts", "fact", "decision", "effect"}
NAVAIDS = {"ils", "rnav", "localizer", "glideslope", "vor", "ndb", "gps"}
# Claims about the state of things ("runway 19L closed", "restricted airspace active"): only what the facts say.
STATUS = {"closed", "closure", "closures", "maintenance", "restricted", "restriction", "restrictions", "active", "inactive",
          "inoperative", "unserviceable", "construction", "tfr", "notam", "notams", "occupying", "occupied", "blocked",
          "delay", "delays", "holding", "stop", "outage", "parallel", "simultaneous", "congested", "work", "expected", "shortly", "soon"}
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
THOUSANDS_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")  # "10,000": one number
MAX_WORDS = 25
# Written like data, not said: "landing at Dubai International, alt 4000, FL350, wind 250@4" (to "going round").
DATA_NOTATION = re.compile(r"@|\balt\.?\s*\d|\bhdg\.?\s*\d|\bspd\.?\s*\d|\b\d{3}/\d{1,2}(?:kts?)?\b", re.IGNORECASE)


class PhraseError(ValueError):
    pass


def user_message(pilot: str, decision: str, facts: dict[str, str]) -> str:
    listed = "; ".join(f"{k} {v}" for k, v in facts.items()) or "none"
    return f'Pilot asked: "{pilot}"\nDecision: {decision}\nFacts: {listed}'


def _number(n: str) -> str:
    """A number as compared: "124.50" is "124.5", "05" is "5"."""
    whole, _, frac = n.partition(".")
    whole = whole.lstrip("0") or "0"
    frac = frac.rstrip("0")
    return f"{whole}.{frac}" if frac else whole


def numbers(text: str) -> set[str]:
    return {_number(n) for n in NUMBER_RE.findall(THOUSANDS_RE.sub("", text))}


_NUMBER_WORD = ("zero|one|two|three|four|five|six|seven|eight|niner?|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
                "eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|and|heavy|super")


def _reply_text(raw: str, callsigns: tuple[str, ...]) -> str:
    """The reply's words from the model's JSON, without a callsign it put first (the template adds it)."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PhraseError(f"not valid JSON ({exc.msg})") from None
    reply = data.get("reply") if isinstance(data, dict) else None
    if not isinstance(reply, str) or not reply.strip():
        raise PhraseError("reply must be a non-empty string")
    text = " ".join(unmarked(reply).split()).strip(" .")
    for callsign in callsigns:
        if callsign and text.lower().startswith(callsign.lower()):
            text = text[len(callsign):].lstrip(" ,")
        if callsign and text.lower().endswith(callsign.lower()):  # "..., United 1596" at the end, as pilots hear it too
            text = text[:-len(callsign)].rstrip(" ,.")
        if callsign:  # in the middle too ("roger, Air Transat 250, maintain FL390": not a number the model added)
            text = re.sub(rf"\s*,?\s*\b{re.escape(callsign)}\b\s*,?\s*", ", ", text, flags=re.IGNORECASE).strip(" ,")
        if (name := re.match(r"[A-Za-z][A-Za-z .'-]*(?=\s\d)", callsign or "")) is not None:
            # ... nor with its number in words ("Swiss 2033, guten Tag, Swiss two thousand thirty-three, taxi to ...")
            text = re.sub(rf"\s*,?\s*\b{re.escape(name.group(0))}(?:[\s-]+(?:{_NUMBER_WORD}))+\b\s*,?\s*", ", ", text,
                          flags=re.IGNORECASE).strip(" ,")
    return text


def _check_facts(text: str, words: list[str], facts: dict[str, str]) -> None:
    """Nothing in the reply that the facts don't say."""
    fact_words = set(re.findall(r"[a-z]+", " ".join([*facts, *facts.values()]).lower()))
    if claims := sorted(set(words) & STATUS - fact_words):
        raise FactsError(f"reply says {', '.join(claims)}, which the facts don't say; say only what they say, or that "
                         "there's nothing to report")
    if navaids := sorted(set(words) & NAVAIDS - fact_words):
        raise FactsError(f"reply mentions {', '.join(navaids)}, which is not in the facts")
    known = numbers(" ".join(facts.values()))
    if invented := [n for n in NUMBER_RE.findall(THOUSANDS_RE.sub("", text)) if _number(n) not in known]:
        raise FactsError(f"reply has numbers that are not in the facts: {', '.join(invented)}")
    _check_runways(text, facts)


RUNWAY_SIDE = re.compile(r"(?<!\w)(\d{1,2})([LRC])(?!\w)")  # "25L", "07R" (and in "07L/25R")


def _check_sides(text: str, facts: dict[str, str]) -> None:
    """A runway's left, right or centre only where the airport has it (``facts["runways here"]``), whatever the model
    may otherwise answer from: "Am I at the correct runway?" got "runway 25L", and Denver has one runway 25."""
    here = facts.get("runways here", "").upper()
    if not here:
        return
    sides = {f"{int(n)}{side}" for n, side in RUNWAY_SIDE.findall(here)}
    for n, side in RUNWAY_SIDE.findall(_plain(text).upper()):
        if f"{int(n)}{side}" not in sides:
            raise PhraseError(f"reply names runway {n}{side}, which the airport doesn't have (its runways: {here})")


def _check_runways(text: str, facts: dict[str, str]) -> None:
    """Runways as the facts have them: a pair ("19L/01R") only as the airport has it, and one said to be in use only
    if the facts say it is."""
    listed = " ".join(facts.values()).upper()
    for pair in re.findall(r"\b\d{1,2}[LRC]?/\d{1,2}[LRC]?\b", text.upper()):
        if not re.search(rf"(?<![\w/]){re.escape(pair)}(?![\w/])", listed):
            raise FactsError(f"reply names runway {pair}, which the airport doesn't have")
    in_use = {d.lstrip("0") for k, v in facts.items() if "in use" in k or k in ("landing runways", "departing runways",
                                                                                "landing runway", "departure runway")
              for d in re.findall(r"\b\d{1,2}[LRC]?\b", v.upper())}
    for clause in re.split(r",|;| and | but ", text.lower()):
        if "in use" in clause or "landing" in clause or "departing" in clause:
            said = {d.lstrip("0") for d in re.findall(r"\b\d{1,2}[LRC]?\b", clause.upper())}
            if wrong := sorted(said - in_use):
                raise FactsError(f"reply says runway {', '.join(wrong)} is in use; the facts say {', '.join(sorted(in_use)) or 'none'}")


class FactsError(PhraseError):
    """A reply saying something the facts don't (a number, a closure, a navaid, a runway in use): turned away unless
    [llm] beyond_facts lets the model answer from what it knows."""


# How a FactsError reads in an LlmExchange's detail (the engine tells the pilot the setting would have let it through).
FACTS_PROBLEMS = ("which the facts don't say", "which is not in the facts", "not in the facts:",
                  "which the airport doesn't have", "is in use; the facts say")


def facts_problem(detail: str) -> bool:
    return any(p in detail for p in FACTS_PROBLEMS)


ON_THE_GROUND = {"parked", "pushback", "taxi out", "taxi in", "runway hold"}
AS_FILED = re.compile(r",?\s*continue as filed", re.IGNORECASE)


def check_reply(raw: str, facts: dict[str, str], callsigns: tuple[str, ...], required: str = "", *,
                beyond_facts: bool = False) -> str:
    """The model's reply, checked against the facts. ``required``: the data's own answer to the question (the facts'
    "here and now"): a reply that gives other numbers than its own, or another runway, answers something else.
    ``beyond_facts``: what the facts don't cover may come from the model ([llm] beyond_facts); the safety checks (no
    instruction, short, the data's own answer when there is one) stay."""
    text = without_when_able(without_thanks(_reply_text(raw, callsigns)))
    if facts.get("phase") in ON_THE_GROUND:
        text = AS_FILED.sub("", text).strip(" ,.")  # (nothing to continue: "unable, continue as filed" at the gate, to "can we go")
    if re.search(r"\btraffic\b", text, re.IGNORECASE) and not any("traffic" in f"{k} {v}".lower() for k, v in facts.items()):
        raise PhraseError("reply says something about traffic, and the facts have none; say it isn't available")  # ("no traffic off your left")
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        raise PhraseError("reply has no words")
    if len(text.split()) > MAX_WORDS:
        raise PhraseError(f"reply is longer than {MAX_WORDS} words")
    if DATA_NOTATION.search(text):
        raise PhraseError("reply is written like data (\"@\", \"alt 4000\"); say it as a controller would, in words")
    if banned := sorted(set(words) & BANNED) or [m.group(0) for m in BANNED_PHRASES.finditer(text.lower())]:
        raise PhraseError(f"reply gives an instruction ({', '.join(banned)}); only answer or say unable")
    if internal := sorted(set(words) & INTERNAL):
        raise PhraseError(f"reply talks about the prompt ({', '.join(internal)}); answer as a controller would")
    if asked := re.search(r"\bread ?back (?:the |your )?([a-z]+)", text.lower()):
        # "Read back the altitude" to a readback of the approach: asking for what ATC isn't waiting for.
        waiting = facts.get("waiting for the pilot to read back", "").lower()
        if asked.group(1) not in ("it", "that", "please", "again", "everything", "clearance", "instructions") \
                and asked.group(1).rstrip("s") not in waiting:
            raise PhraseError(f"reply asks for a readback of the {asked.group(1)}, which isn't waited for"
                              + (f" (waiting for: {waiting})" if waiting else ""))
    if not beyond_facts:
        _check_facts(text, words, facts)
    _check_sides(text, facts)
    if required and "unable" not in words:
        if missing := sorted(numbers(required) - numbers(text)):
            raise PhraseError(f"reply leaves out {', '.join(missing)}: the answer is \"{required}\" (here and now)")
        runways = {f"{int(n)}{side}" for n, side in RUNWAY_DESIGNATOR.findall(required)}
        said = {f"{int(n)}{side}" for n, side in RUNWAY_DESIGNATOR.findall(_plain(text).upper())}
        if said - runways:
            raise PhraseError(f"reply is about runway {', '.join(sorted(said - runways))}; the answer is \"{required}\"")
    return text


def spoken(text: str) -> str:
    """Numbers read digit by digit, as controllers say them (a runway, a flight level, a procedure as they're said)."""
    return spoken_as(text, [])


def more_lines(more: dict[str, str] | None) -> str:
    """Facts past what a small model is given, one per line, for a cloud model (``LlmRequest.context``)."""
    return "\n".join(f"- {k}: {v}" for k, v in (more or {}).items())


def phrase_request(pilot: str, decision: str, facts: dict[str, str], *, beyond_facts: bool = False,
                   more: dict[str, str] | None = None) -> LlmRequest:
    """The request for a reply's wording: the examples, then this call."""
    messages: tuple[tuple[str, str], ...] = tuple(
        turn for user, assistant in EXAMPLES for turn in (("user", user), ("assistant", assistant))
    ) + (("user", user_message(pilot, decision, facts)),)
    return LlmRequest("phrase", system(beyond_facts), messages, SCHEMA, max_tokens=80, context=more_lines(more))


# --- rewording the script's replies -------------------------------------------------------------------------------

REWORD_SYSTEM = """You are an air traffic controller on the radio. The controller's reply is decided; say it \
the way a real controller would, in standard radio phraseology, fitting what the pilot said.
- Say every item of the Keep line exactly as written: numbers, runways, altitudes, flight levels, headings, \
frequencies, squawks, taxiways, fixes and names, taxiways and fixes in the same order.
- Keep every instruction and its meaning: cleared, hold short, expect, contact, climb, descend, readback correct, \
negative, unable ...
- Add nothing: no instruction, number, approval or information that isn't in the reply.
- Say each thing once. Do not start with the callsign; it is added for you. One or two short sentences."""

REWORD_EXAMPLES: tuple[tuple[str, str], ...] = (
    ('Pilot said: "ground, DP69 at gate 12, ready to taxi with information bravo"\n'
     'Reply: "runway 06L, taxi via B, C, hold short of runway 06L"\nKeep: 06L; B; C',
     '{"reply":"runway 06L, taxi via B and C, hold short of runway 06L"}'),
    ('Pilot said: "center, N172LT, any chance of higher?"\nReply: "climb and maintain 9,000"\nKeep: 9,000',
     '{"reply":"climb and maintain 9,000"}'),
    ('Pilot said: "tower, 2LT, 5 mile final 14R"\nReply: "runway 14R, cleared to land, wind 150 at 8"\n'
     'Keep: 14R; 150; 8',
     '{"reply":"wind 150 at 8, runway 14R cleared to land"}'),
    ('Pilot said: "approach, 2LT, radio check"\nReply: "read you five by five"\nKeep: nothing',
     '{"reply":"loud and clear, five by five"}'),
)

# Words that make or change an instruction. The script's must all be kept, and none added.
INSTRUCTION = BANNED | {"hold", "short", "cross", "wait", "land", "landing", "go", "around", "left", "right", "direct",
                        "via", "follow", "behind", "report", "reduce", "increase", "speed", "vacate", "pushback", "push",
                        "start", "resume", "continue", "enter", "join", "straight", "full", "stop", "option", "touch",
                        "low", "ident", "remain", "stand", "standby"}
# An instruction word said another way: left out, or added, where the other is there.
SAME_INSTRUCTION = {"proceed": {"direct"}, "contact": {"frequency"}}
NEGATIONS = {"not", "no", "don't", "dont", "negative", "unable", "cannot", "can't", "never", "without"}
RUNWAY_DESIGNATOR = re.compile(r"\b(\d{1,2})([LRC])\b")
IDENT_RE = re.compile(r"\b(?=[A-Z0-9]*[A-Z])[A-Z][A-Z0-9]{0,6}\b|\b\d+[A-Z][A-Z0-9]*\b")  # KMCO, CAVVS4, B3, 4A
COMMON_IDENTS = {"ATC", "ATIS", "IFR", "VFR", "ILS", "RNAV", "GPS", "VOR", "NDB", "QNH", "I"}


def _plain(text: str) -> str:
    """Lower case, with the spellings that mean the same word made one: "take off", "take-off": "takeoff"; "24 right":
    "24r" (a runway's side isn't a turn); "pushback": "push". "Radar contact" goes: it isn't the instruction
    "contact" (and a model that adds "contact approach" to it is adding one)."""
    t = re.sub(r"\b(\d{1,2})\s+(left|right|center|centre)\b", lambda m: m.group(1) + m.group(2)[0], text.lower())
    for a, b in (("take-off", "takeoff"), ("take off", "takeoff"), ("line-up", "line up"), ("push back", "push"),
                 ("push-back", "push"), ("pushback", "push"), ("stand by", "standby"), ("centre", "center"),
                 ("radar contact", "radar")):
        t = t.replace(a, b)
    return t


# Taxiway India in a route ("via K, A, I"): not the word "I", which a reply may say (the model dropped it from Fulton
# County's "via K, A, I" and sent the pilot looking for a taxiway it had renamed).
TAXIWAY_I = re.compile(r"\bvia\s+(?:[A-Z][A-Z0-9]{0,3}(?:,\s*|\s+and\s+|\s+))*I\b")


def keep_line(scripted: str) -> str:
    """What the reworded reply must say as written, for the model to see: "FL360; 127.575; 3305; GOPUP4"."""
    found = re.findall(r"\bFL\s?\d{2,3}\b|\b\d{1,2}[LRC]\b|\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?|"
                       r"\b(?=[A-Z0-9]*[A-Z])[A-Z][A-Z0-9]{0,6}\b", scripted)
    keep_i = TAXIWAY_I.search(scripted) is not None
    items = [f for f in dict.fromkeys(found) if f not in COMMON_IDENTS or (f == "I" and keep_i)]
    if "readback correct" in scripted.lower():
        items.insert(0, "readback correct")
    return "; ".join(items) or "nothing"


def _repeats(text: str) -> str | None:
    """Three words or more said twice ("expect runway 33R, expect runway 33R for departure"), or None."""
    words = re.findall(r"[a-z0-9']+", text.lower())
    seen: set[tuple[str, ...]] = set()
    for i in range(len(words) - 2):
        gram = tuple(words[i:i + 3])
        if gram in seen:
            return " ".join(gram)
        seen.add(gram)
    return None


def _idents(text: str) -> set[str]:
    found = {m.group(0) for m in IDENT_RE.finditer(text)}
    common = COMMON_IDENTS - {"I"} if TAXIWAY_I.search(text) else COMMON_IDENTS
    return {i for i in found if not RUNWAY_DESIGNATOR.fullmatch(i) and not i.startswith("FL")} - common


def _sequence(text: str) -> list[str]:
    """The taxiways, fixes and other idents of ``text`` in the order said, repeats included. (Runways aren't: "taxi
    via G, C to runway 06L" and "runway 06L, taxi via G, C" are the same clearance.)"""
    idents = {i.upper() for i in _idents(text)}
    return [m.group(0) for m in re.finditer(r"(?<![A-Za-z0-9])[A-Za-z0-9]+(?![A-Za-z0-9])", text.upper())
            if m.group(0) in idents]


def _last_of_each(idents: list[str]) -> list[str]:
    """Each ident where it comes last: "runway 24R at B, taxi via A, F, B4, B" is the route A, F, B4, B (the model's
    "taxi to runway 24R via A, F, B4, B" was turned away for changing the order)."""
    return [ident for i, ident in enumerate(idents) if ident not in idents[i + 1:]]


def _in_order(wanted: list[str], said: list[str]) -> bool:
    """``wanted`` appears in ``said`` in the same order (other things may come between)."""
    rest = iter(said)
    return all(any(token == w for token in rest) for w in wanted)


def _has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", text, re.IGNORECASE) is not None


# Said digit by digit ("one-two-one-point-one", "two eight zero"): the same numbers as "121.1" and "280".
_DIGIT_WORDS = {"zero": "0", "one": "1", "two": "2", "three": "3", "tree": "3", "four": "4", "five": "5", "fife": "5",
                "six": "6", "seven": "7", "eight": "8", "nine": "9", "niner": "9"}
_DIGIT_RUN = re.compile(r"\b(?:(?:%s)(?:[\s-]+(?:point|decimal)[\s-]+|[\s-]+)){1,}(?:%s)\b" % (
    "|".join(_DIGIT_WORDS), "|".join(_DIGIT_WORDS)), re.IGNORECASE)
# The FAA's taxi clearance, the runway first; and the way it isn't said in the US.
RUNWAY_FIRST = re.compile(r"\brunway [0-9]{1,2}[lrc]?(?: at [a-z0-9]+)?, taxi via\b")
TAXI_TO_RUNWAY = re.compile(r"\btaxi (?:to )?runway\b")
# Phrases whose words carry the meaning together: kept as phrases ("tail right" is not "tailwind right").
KEPT_PHRASES = ("tail right", "tail left", "hold short", "line up and wait", "cleared for takeoff", "cleared to land",
                "go around", "until established", "descend via", "climb via", "at or above", "at or below",
                "give way", "cleared for the option", "touch and go", "low approach", "readback correct", "radar contact",
                "souls", "fuel", "intentions", "number one", "emergency equipment", "on request",
                "read back", "say again")  # ("read back callsign" came back as "Tyumen Control", and was said)  # ("say souls on board and fuel remaining" came back as "soul on board")


def digits_from_words(text: str) -> str:
    """A model's "one-two-one point one" as "121.1", so a reply that says a number digit by digit isn't turned away
    for leaving it out."""
    def join(m: re.Match) -> str:
        out = ""
        for part in re.split(r"[\s-]+", m.group(0)):
            low = part.lower()
            out += "." if low in ("point", "decimal") else _DIGIT_WORDS.get(low, "")
        return out
    return _DIGIT_RUN.sub(join, text)


PHONETIC = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", ("Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel", "India",
                                                   "Juliett?", "Kilo", "Lima", "Mike", "November", "Oscar", "Papa", "Quebec", "Romeo", "Sierra",
                                                   "Tango", "Uniform", "Victor", "Whiskey", "X-?ray", "Yankee", "Zulu"), strict=True))


STATION_WORDS = {"approach", "tower", "ground", "center", "centre", "departure", "clearance", "delivery", "radar",
                 "control", "director", "apron", "ramp", "information", "radio", "unicom", "arrival"}
PLACE_WORDS = {"airport", "international", "intl", "field", "airfield", "municipal", "regional", "the", "de", "of"}


def check_reworded(raw: str, scripted: str, callsigns: tuple[str, ...]) -> str:
    """The model's words for the script's reply ``scripted``, or PhraseError: something of it lost, or added."""
    text = digits_from_words(_reply_text(raw, callsigns).replace("**", ""))
    if not THANKS.search(scripted):
        text = without_thanks(text)
    if not WHEN_ABLE.search(scripted):
        text = without_when_able(text)
    text = re.sub(r"\b(?:flight level|FL)\s*(?=\d{1,2},?\d{3}\b)", "", text, flags=re.I)  # "flight level 17,000" is 17,000
    said, got = _plain(scripted), _plain(text)
    if said.startswith("negative") and "negative" not in got and not (NEGATIONS - {"negative"}) & set(got.split()):
        # A correction whose word for it was left out ("switch to 125.1"): the model's words, opening with what they are.
        text, got = f"Negative, {text}", f"negative, {got}"
    for phrase in KEPT_PHRASES:
        if phrase in said and phrase not in got:
            raise PhraseError(f'reply leaves out "{phrase}"; keep those words as they are')
    if (to := re.search(r"\bcleared to ([a-z][a-z' -]*?)(?= via\b| as filed\b|,|$)", said)) and to.group(1) not in ("land",) \
            and not all(w in got for w in re.findall(r"[a-z]+", to.group(1)) if w not in PLACE_WORDS):
        # An IFR clearance's limit: Fiumicino's "cleared to Dubai via ..." came back as "cleared via SOSA9B departure"
        raise PhraseError(f'reply leaves out "cleared to {to.group(1)}"; a clearance names where it\'s to')
    # A pleasantry isn't a "no" ("maintain flight level 390, no problem" was turned away for adding a negation).
    words = set(re.findall(r"[a-z']+", re.sub(r"\bno (?:problem|worries)\b", "", got)))
    # (Initials with their points, "U.A.E Radar", are one name: "UAE Radar" was turned away for leaving out A, E and U)
    scripted, text = (re.sub(r"\b(?:[A-Z]\.){2,}[A-Z]?\b|\b(?:[A-Z]\.)+[A-Z]\b", lambda m: m.group().replace(".", ""), x)
                      for x in (scripted, text))
    want = set(re.findall(r"[a-z']+", said))
    if not words:
        raise PhraseError("reply has no words")
    limit = max(MAX_WORDS, len(scripted.split()) + 8)
    if len(text.split()) > limit:
        raise PhraseError(f"reply is longer than {limit} words")
    # (The script's numbers in words too, "expect FL330 two six minutes after departure": the model keeping them was
    # turned away for adding 26.)
    for ident in _idents(scripted):
        # A one-letter taxiway in the phonetic alphabet is that taxiway ("via Charlie, Bravo" for "via C, B").
        if len(ident) == 1 and not _has_word(text, ident) and (word := PHONETIC.get(ident.upper())):
            text = re.sub(rf"\b{word}\b", ident.upper(), text, flags=re.IGNORECASE)
    scripted_numbers = numbers(digits_from_words(scripted))
    for digit in scripted_numbers - numbers(text):
        # A single one said as a word ("via Alpha, Three, Five", at LaGuardia, where 3 and 5 are taxiways).
        if len(digit) == 1 and (word := next((w for w, d in _DIGIT_WORDS.items() if d == digit and w.isalpha()), None)):
            text = re.sub(rf"\b{word}\b", digit, text, flags=re.IGNORECASE)
    if missing := sorted(scripted_numbers - numbers(text)):
        raise PhraseError(f"reply leaves out {', '.join(missing)}; keep every number")
    if added := sorted(numbers(text) - scripted_numbers):
        raise PhraseError(f"reply adds {', '.join(added)}, which the controller didn't say")
    for level in re.findall(r"\bFL\s?(\d{2,3})\b", scripted):
        if not re.search(rf"\b(?:fl\s?|flight level\s+){level}\b", got):  # "240" alone is 240 feet
            raise PhraseError(f"reply leaves out FL{level}; say it as a flight level")
    for number, side in RUNWAY_DESIGNATOR.findall(scripted):
        if not re.search(rf"(?<!\d)0?{int(number)}{side.lower()}\b", got):  # "06L", "6 left"
            raise PhraseError(f"reply leaves out runway {number}{side}")
    lost, extra = (want & (INSTRUCTION | NEGATIONS)) - words, (words & (INSTRUCTION | NEGATIONS)) - want
    for word, same in SAME_INSTRUCTION.items():
        if same & words:
            lost.discard(word)  # "direct KEBGO" is "proceed direct KEBGO"
        if same & want:
            extra.discard(word)  # "contact departure 120.42" is "departure frequency 120.42"
    if lost:
        raise PhraseError(f"reply leaves out {', '.join(sorted(lost))}; keep every instruction")
    if extra:
        raise PhraseError(f"reply adds {', '.join(sorted(extra))}; say only what the controller decided")
    if lost := sorted(i for i in _idents(scripted) if not _has_word(text, i)):
        raise PhraseError(f"reply leaves out {', '.join(lost)}")  # a taxiway, a fix, a procedure
    if extra := sorted(i for i in _idents(text) if not _has_word(scripted, i)):
        raise PhraseError(f"reply adds {', '.join(extra)}, which the controller didn't say")
    if not _in_order(_last_of_each(_sequence(scripted)), _sequence(text)):
        # "via G, C" is not "via C and G": a taxi route, the fixes of a route, are in the order given.
        raise PhraseError(f"reply changes the order of {' '.join(_sequence(scripted))}; keep them in order")
    if RUNWAY_FIRST.search(said) and TAXI_TO_RUNWAY.search(got):
        # The FAA's taxi clearance names the runway first ("runway 22R, taxi via B"): "taxi to runway 22R via B" was
        # the model's, and isn't said in the US.
        raise PhraseError('reply changes "runway ..., taxi via"; start with the runway, as written')
    if internal := sorted(words & INTERNAL):
        raise PhraseError(f"reply talks about the prompt ({', '.join(internal)}); answer as a controller would")
    if "readback correct" in said and "readback correct" not in got.replace("read back", "readback"):
        raise PhraseError("reply leaves out readback correct; keep it")
    if (twice := _repeats(text)) is not None and _repeats(scripted) is None:
        raise PhraseError(f'reply says "{twice}" twice; say each thing once')
    if added := sorted((words & STATION_WORDS) - want):
        # A controller the script didn't name: "negative, frequency 124.5" came back "... contact Cleveland Approach"
        # from approach, sending the pilot to tower.
        raise PhraseError(f"reply adds {', '.join(added)}, a controller the script didn't name")
    if (never := ATC_NEVER.search(got)) and not ATC_NEVER.search(said):
        raise PhraseError(f'reply adds "{never.group(0)}", which a controller doesn\'t say; keep to the instruction')
    return text


LANGUAGE_NAMES = {"de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "pt": "Portuguese", "nl": "Dutch",
                  "pl": "Polish", "sv": "Swedish", "ru": "Russian", "zh": "Mandarin Chinese"}


def in_language(code: str) -> str:
    """What the model is told when ATC speaks the pilot's own language with them ("" English)."""
    name = LANGUAGE_NAMES.get(code)
    return (f"\nSay it in {name}, as a {name}-speaking controller says it on the radio in {name} radiotelephony "
            "(the Keep items exactly as written).") if name else ""


def reword_request(pilot: str, scripted: str, language: str = "") -> LlmRequest:
    messages: tuple[tuple[str, str], ...] = tuple(
        turn for user, assistant in REWORD_EXAMPLES for turn in (("user", user), ("assistant", assistant))
    ) + (("user", f'Pilot said: "{pilot}"\nReply: "{scripted}"\nKeep: {keep_line(scripted)}{in_language(language)}'),)
    return LlmRequest("reword", REWORD_SYSTEM, messages, SCHEMA, max_tokens=140 if language else 100)


def in_own_words(check: Callable[[str], str], raw: str, callsigns: tuple[str, ...], code: str) -> str:
    """A reply in another language checked as an English one: read in English words (``to_english``) by ``check``;
    the model's own words kept for the voice. One in English instead is turned away."""
    own = _reply_text(raw, callsigns).replace("**", "").strip()
    if sounds_english(own, code):
        raise PhraseError(f"reply is in English; say it in {LANGUAGE_NAMES.get(code, code)}")
    check(json.dumps({"reply": to_english(own, code)}))
    return own


def spoken_as(text: str, pairs: list[tuple[str, str]]) -> str:
    """``text`` for the voice: each value the script said (display, spoken) as the script says it ("5,000": "five
    thousand", "B": "Bravo"), whatever else is a number digit by digit."""
    forms: dict[str, str] = {}
    for display, said in pairs:
        if display and display != said:
            forms.setdefault(display, said)
            forms.setdefault(THOUSANDS_RE.sub("", display), said)
    alternatives = [re.escape(d) for d in sorted(forms, key=len, reverse=True)]
    runway = r"\b\d{1,2}[LRC]\b"  # "25R": "two five right", not "two five" and a letter
    # "FL330": "flight level three three zero"; "OSHNN1", "LAZE1A": a procedure, "oshnn one" (not "OSHNNone").
    named = r"\bFL ?\d{2,3}\b|\b[A-Z]{2,6}\d[A-Z]?\b|"
    number = r"(?<![A-Za-z])\d+(?:,\d{3})*(?:\.\d+)?"
    pattern = re.compile(r"(?<![\w.])(?:" + "|".join(alternatives) + r")(?![\w])|" + named + runway + "|" + number
                         if alternatives else named + runway + "|" + number)

    def say(m: re.Match) -> str:
        found = m.group(0)
        if found in forms:
            return forms[found]
        if found.startswith("FL") and found[2:].strip().isdigit():
            return "flight level " + speech.digits(found[2:].strip())
        if found[:1].isalpha():
            return speech.procedure(found)
        if re.fullmatch(r"\d{1,2},\d00", found):  # "8,000": "eight thousand", as an altitude is said
            return speech.altitude(int(found.replace(",", "")))
        if re.fullmatch(r"\d{1,2}[LRC]", found):
            return speech.runway(found)
        if re.fullmatch(r"(?:2[89]|3[01])\.\d\d", found):  # an altimeter setting: "two niner eight four"
            return speech.digits(found.replace(".", ""))
        return speech.digits(THOUSANDS_RE.sub("", found))

    return pattern.sub(say, text)


class LlmPhraser:
    def __init__(self, backend: LlmBackend, *, timeout_s: float = 2.5, max_attempts: int = 2, budget_s: float = 4.0,
                 patience_s: float = 15.0, beyond_facts: bool = False,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.backend = backend
        self.beyond_facts = beyond_facts  # [llm] beyond_facts: answers may go past the sim's data (``check_reply``)
        self.timeout_s, self.max_attempts, self.budget_s = timeout_s, max_attempts, budget_s
        self.patience_s = patience_s
        self.patient = False  # set while answering after "stand by": one long try
        self._clock = clock

    def reply(self, *, pilot: str, decision: str, facts: dict[str, str], callsigns: tuple[str, ...], t: float,
              trigger: str = "", required: str = "", more: dict[str, str] | None = None,
              persona: str = "", language: str = "", runways: str = "") -> tuple[Phrase | None, list[LlmExchange]]:
        """``decision`` is "answer" or "decline". Returns the checked wording, or None to use the template.
        ``runways``: the airport's runways ("07/25, 16L/34R"), for the check only: no other is ever named.
        ``required``: the data's answer, which the reply must give (``check_reply``). ``more``: the rest of what's
        known, for a model that can take it (a cloud one); a reply may use it as it may the facts."""
        beyond = self.beyond_facts
        known = {**(more or {}), **facts}
        if runways:
            known["runways here"] = runways
        request = replace(phrase_request(pilot, decision, facts, beyond_facts=beyond, more=more), persona=persona)

        def check(raw: str) -> str:
            return check_reply(raw, known, callsigns, required, beyond_facts=beyond)

        if language:  # in the pilot's own language: told so, and its words checked in English
            last = request.messages[-1]
            request = replace(request, messages=(*request.messages[:-1], (last[0], last[1] + in_language(language))),
                              max_tokens=120)
            text, exchanges = self._run(request, lambda raw: in_own_words(check, raw, callsigns, language), t, trigger)
            with tongues.speaking(language):
                return (Phrase(text, spoken(text)) if text is not None else None), exchanges
        text, exchanges = self._run(request, check, t, trigger)
        return (Phrase(text, spoken(text)) if text is not None else None), exchanges

    def reword(self, *, pilot: str, scripted: str, callsigns: tuple[str, ...], t: float,
               trigger: str = "", persona: str = "", language: str = "") -> tuple[str | None, list[LlmExchange]]:
        """The model's words for the script's reply ``scripted`` (without the callsign), checked; None: the
        template's words stand. ``persona``: the controller's manner (their words, never other values).
        ``language``: ATC speaking the pilot's own ("fr"): ``scripted`` is in it, and so must the reply be."""
        request = replace(reword_request(pilot, scripted, language), persona=persona)
        # One try: turned away, the script's own words are as good, and a second try was as long again (a 20-taxiway
        # route reworded twice, 13 s, and both times a taxiway left out).
        if language:
            english = to_english(scripted, language)
            return self._run(request, lambda raw: in_own_words(lambda r: check_reworded(r, english, callsigns), raw,
                                                               callsigns, language), t, trigger, attempts=1)
        return self._run(request, lambda raw: check_reworded(raw, scripted, callsigns), t, trigger, attempts=1)

    def _run(self, request: LlmRequest, check: Callable[[str], str], t: float,
             trigger: str, *, attempts: int | None = None) -> tuple[str | None, list[LlmExchange]]:
        exchanges: list[LlmExchange] = []
        timeout_s, budget_s = (patience(self.backend, self.patience_s),) * 2 if self.patient else \
            waits(self.backend, self.timeout_s, self.budget_s, self.patience_s)
        deadline = self._clock() + budget_s
        for attempt in range(1, min(self.max_attempts, attempts or self.max_attempts) + 1):
            remaining = deadline - self._clock()
            if remaining < 0.2:
                break
            result = self.backend.complete(request, timeout_s=min(timeout_s, remaining))

            def record(outcome: str, detail: str = "", _result=result, _request=request, _attempt=attempt) -> None:
                exchanges.append(LlmExchange(
                    t=t, purpose=_request.purpose, model=self.backend.model, key=_request.key(self.backend.model),
                    prompt=_request.prompt, response=_result.text or "", outcome=outcome, detail=detail, trigger=trigger,
                    latency_ms=round(_result.latency_ms, 1), attempt=_attempt,
                ))

            if result.text is None:
                record(result.error.split(":")[0] or "error", result.error)
                break
            try:
                text = check(result.text)
            except PhraseError as exc:
                record("invalid", str(exc))
                request = replace(request, messages=(
                    *request.messages, ("assistant", result.text),
                    ("user", f"That reply can't be used: {exc}. Reply with the corrected JSON only."),
                ))
                continue
            record("used")
            return text, exchanges
        return None, exchanges
