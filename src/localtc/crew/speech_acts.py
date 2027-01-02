"""What the captain's words on the intercom are, before anything is done about them.

The copilot used to look for a command in whatever it heard, and act on it: "Autopilot, bro, we weren't ready to taxi"
(Whisper's "copilot") was answered "Copy, autopilot off", and "did you set the gear?" or a half-heard "gear down" in a
sentence about something else would have moved the gear. Now every utterance is first read as one kind of thing:

- ``command``: asking for something to be done ("flaps two", "go ahead and set QNH 1020", "can you put the gear down").
- ``question``: asking ("did you set the gear?", "is the autopilot on?", "what's our fuel?"). Never done, answered.
- ``report``: the captain saying what they did, do or will do, or how things are ("I'll put flaps two", "engines
  stabilized", "we weren't ready to taxi"). Never done; acknowledged.
- ``correction``: "no, flaps two", "I said heading 240", "not 1020, 1012": replaces what's waiting for a yes.
- ``negation``: "don't", "never mind", "cancel that", "no, don't go around": stops what's waiting, never does anything.
- ``acknowledgement``: "check", "roger", "copy": nothing to answer.
- ``answer``: yes or no to the copilot's question.
- ``radio``: a radio call said on the intercom key ("Seattle Tower, Alaska 123 ..."): not sent unless the captain says.
- ``chat``: anything else: conversation, for the copilot's facts or its model.
- ``unclear``: nothing usable (silence, noise, speech-to-text going round in circles: "3,000. 3,000. 3,000. ...").

How sure the copilot is of the words (``certainty``) comes from speech-to-text's confidence: typed is sure; spoken is
"high" from ``SURE``, "medium" from ``UNSURE``, "low" below it. What to do with a command given how sure it is and how
much is at stake is the Pilot Monitoring's (``crew.pm``), with ``risk`` from here.
"""

import re
from dataclasses import dataclass

from localtc.crew.commands import ACK_WORDS, Command, parse

ACTS = ("command", "question", "report", "correction", "negation", "acknowledgement", "answer", "radio", "chat",
        "unclear")
SURE = 0.75  # speech-to-text this confident (or typed): the words are taken as heard
UNSURE = 0.55  # under this: the words are a guess

# "Can you / could you / would you / will you" + doing something is asking for it, not a question about it.
POLITE = re.compile(r"^(?:\w+,?\s+){0,2}(?:can|could|would|will) you (?:please |just |go ahead and )?(?:set|put|turn|give|"
                    r"bring|select|arm|disarm|move|get|drop|raise|retract|extend|tune|dial|swap|engage|disengage|"
                    r"switch|pull|push|run|read|squawk|release|start|stop|request|call|ask|lower|send)\b")
QUESTION = re.compile(r"^(?:(?:hey|so|and|ok|okay|alright|well|uh|um|copilot|co-pilot|wait)[,\s]+)*(?:what|what's|whats|how|"
                      r"how's|when|where|where's|which|who|why|is|isn't|are|aren't|am|do|does|did|didn't|have|has|"
                      r"haven't|hasn't|was|were|should|shall|could we|can we|will we|would we|any)\b")
# The captain about themselves, or about how things are: "I'll put flaps two", "we've captured the glideslope".
REPORT_START = re.compile(r"^(?:(?:ok|okay|alright|right|so|and|well|yeah|yep)[,\s]+)*(?:i|i'll|i've|i'm|i'd|we|we're|we've|"
                          r"we'll|we'd|we were|we are|it's|its|that's|thats|looks like|there's|there is)\b")
REPORT_END = re.compile(r"\b(?:three green|green|stabili[sz]ed|captured|alive|checked|check|set|is set|are set|on|"
                        r"armed|engaged|done|complete|completed)[\s.!]*$")
# "Don't forget to set the altimeter" asks for it: not a "don't" ("hands off the altimeter" was the answer).
NEGATION = re.compile(r"\b(?:(?:don't|do not|dont)(?!\s+(?:forget|hesitate))|never ?mind|cancel that|belay that|disregard|not yet|hold off|leave it|"
                      r"stop that|forget (?:it|that)|no,? no\b|negative,? don't)\b")
CORRECTION = re.compile(r"^(?:no|negative|nope|correction|sorry|i said|i meant|i mean|actually|not)\b[,.\s]*")
# (Speech-to-text's "just please" is "yes please": "Shall we do the before takeoff checklist?" "Just please." went to
# the model, which said the checklist was done without a line of it read.)
YES = re.compile(r"^(?:(?:yes|yeah|yep|yup|sure|ok|okay)[,\s]+)?(?:yes|yeah|yep|yup|affirm(?:ative)?|correct|confirm(?:ed)?|do it|(?:please )?(?:go ahead and )?ask (?:for it|them|atc)|(?:please )?request it|"
                 r"go ahead|go for it|(?:we )?can do (?:it|that)|please do (?:it|that|them)|please do|let'?s do (?:it|that|them)|let'?s go|just please|sure|that's right|thats right|right|ok do it|okay do it|do (?:them |it )?both|"
                 r"both(?: please)?|do that|please)\b[\s,.!]*(?:please|thanks)?[\s.!]*$")
NO = re.compile(r"^(?:no|nope|negative|no thanks|not now|don't|leave it|cancel|never ?mind)\b[\s,.!]*(?:thanks)?[\s.!]*$")
ACK_ONLY = re.compile(r"^(?:(?:check(?:ed)?|copy(?: that)?|roger(?: that)?|ok(?:ay)?|yep|yup|yeah|got it|gotcha|alright|"
                      r"all right|noted|thanks|thank you|cool|good|sounds good|understood|right|nice|great)[\s,.!]*)+$")
# What speech-to-text writes for silence or noise.
NOISE = re.compile(r"^(?:thank you\.?|thanks for watching!?|you|bye\.?|\.+|uh+|um+|hmm+)$")

# What's at stake in each command: "low" done when heard well enough, "medium" read back first when the words are
# unsure (or the number disagrees with ATC's), "high" always confirmed. The safety rules (crew.actions.safety) still
# decide whether it's done at all.
# Flaps and the seatbelt sign: a clear "flaps one" is done, not asked back ("Flaps 1?"); the speed rules still apply.
LOW = {"light", "com_standby", "verbosity", "checklist", "brief", "status", "check", "say_again", "altimeter", "flaps",
       "seatbelt", "apu", "apu_bleed", "minimums"}
HIGH = {"go_around", "emergency"}
NUMERIC = {"heading", "altitude", "speed", "vs", "squawk", "com_active", "com_standby", "altimeter"}
CONTROL = {"verbosity", "checklist", "brief", "status", "check", "say_again", "yes", "no", "minimums"}


@dataclass(frozen=True)
class Reading:
    act: str  # one of ACTS
    commands: tuple[Command, ...] = ()
    certainty: str = "high"  # high, medium, low
    why: str = ""  # what it was read from, for the record
    spoken: bool = False  # from speech-to-text (a number in it may be misheard); typed: as written


def certainty(confidence: float | None) -> str:
    if confidence is None:
        return "high"  # typed
    return "high" if confidence >= SURE else "medium" if confidence >= UNSURE else "low"


def risk(cmd: Command, *, airborne: bool) -> str:
    """How much is at stake in ``cmd``: low, medium or high."""
    a, v = cmd.action, cmd.value
    if a in HIGH:
        return "high"
    if a == "autopilot" and v == "off" and airborne:
        return "high"
    if a == "spoilers" and v == "extend" and airborne:
        return "high"
    if a == "squawk" and v in ("7500", "7600", "7700"):
        return "high"
    if a == "radio":
        return "medium"
    if a in LOW or (a == "spoilers" and v in ("arm", "disarm")):
        return "low"
    return "medium"


def looping(text: str) -> bool:
    """Speech-to-text going round in circles on noise: the same word or few words four times or more in a row."""
    words = re.findall(r"[a-z0-9,']+", text.lower())
    for size in (1, 2, 3):
        for start in range(len(words)):
            chunk = words[start:start + size]
            if len(chunk) < size:
                break
            repeats = 1
            j = start + size
            while words[j:j + size] == chunk:
                repeats += 1
                j += size
            if repeats >= 4:
                return True
    return False


def read(text: str, confidence: float | None = None, *, radio_call: bool = False) -> Reading:
    """What ``text`` is (``Reading``). ``radio_call``: it sounds like a radio call (the PM knows the stations)."""
    sure = certainty(confidence)
    spoken = confidence is not None
    lowered = " ".join(text.lower().replace("’", "'").split())
    bare = lowered.strip(" .!?,")
    if not bare or NOISE.match(bare) or looping(lowered):
        return _spoken(Reading("unclear", certainty="low", why="no words, or the same ones over and over"), spoken)
    if radio_call:
        return _spoken(Reading("radio", certainty=sure, why="a station or the callsign first"), spoken)
    commands = tuple(parse(text))
    if (corrected := CORRECTION.match(bare)) and len(bare) > corrected.end():
        commands = tuple(parse(bare[corrected.end():])) or commands  # "no, flaps two": what's said after the "no"
    actions = [c for c in commands if c.action not in ("yes", "no")]
    last = [p.strip(" ,") for p in re.split(r"[.!?]+", bare) if p.strip(" ,")]
    if YES.match(bare) or (not actions and len(last) > 1 and YES.match(last[-1]) and not NEGATION.search(lowered)):
        # (The last sentence, after words that came out wrong: "Yeah, sure, how about. Yeah, we can do it.")
        return _spoken(Reading("answer", (Command("yes"),), sure, "yes"), spoken)
    if NO.match(bare) and not actions:
        return _spoken(Reading("answer", (Command("no"),), sure, "no"), spoken)
    asked = "?" in text or QUESTION.match(bare)
    if asked and not actions and not POLITE.search(lowered):
        return Reading("question", (), sure, "a question")  # "which days do you not like?" isn't a "don't"
    if NEGATION.search(lowered) and not POLITE.search(lowered):
        # "No, no, no, don't go around": whatever's named is what's not wanted.
        return _spoken(Reading("negation", tuple(actions), sure, "don't / never mind"), spoken)
    if ACK_ONLY.match(bare):
        return _spoken(Reading("acknowledgement", certainty=sure), spoken)
    if any(c.action == "check" for c in actions):
        return _spoken(Reading("command", (Command("check"),), sure, "an intercom check"), spoken)
    if any(c.action == "say_again" for c in actions):
        return _spoken(Reading("command", (Command("say_again"),), sure, "say again"), spoken)
    control = [c for c in actions if c.action in CONTROL]
    if control and not asked:
        # "Put down flaps 3 and let's do the approach checklist": both (only the checklist was run).
        others = [c for c in actions if c.action not in CONTROL]
        both = bool(others) and not _reported(lowered, others)
        return _spoken(Reading("command", tuple(actions if both else control), sure, "a request to the copilot itself"),
                       spoken)
    if asked and not POLITE.search(lowered):
        return _spoken(Reading("question", tuple(actions), sure, "a question"), spoken)
    if CORRECTION.match(bare) and actions:
        return _spoken(Reading("correction", tuple(actions), sure, "no / I said / not that, this"), spoken)
    if actions and _reported(lowered, actions):
        return _spoken(Reading("report", tuple(actions), sure, "the captain's own, or how things are"), spoken)
    if actions:
        return _spoken(Reading("command", tuple(actions), sure, "asked for"), spoken)
    if REPORT_START.match(bare) or REPORT_END.search(bare):
        return _spoken(Reading("report", certainty=sure, why="a statement"), spoken)
    return _spoken(Reading("chat", certainty=sure), spoken)


def _reported(lowered: str, actions: list[Command]) -> bool:
    """Words with a command in them that say what the captain does or how things are: "I'll put flaps two", "gear
    down, three green", "flaps one, check". A request in them ("go ahead and", "please", "let's") makes it a command."""
    if re.search(r"\b(?:go ahead and|please|let's|lets|can you|could you|would you|set|put|give me|select)\b", lowered) \
            and not re.match(r"^(?:\w+[,\s]+)?(?:i|i'll|i'm|i've|we've|we're)\b", lowered):
        return False
    if all(c.action == "radio" for c in actions) and re.search(r"\b(?:want|like|need) (?:you )?to\b", lowered):
        return False  # "I'd like to request a climb": asked for, not said done
    if re.match(r"^(?:(?:ok|okay|alright|right|so|and|well|yeah|yep)[,\s]+)*(?:i|i'll|i've|i'm|we've|we're|we'll)\b", lowered):
        return True
    last = re.findall(r"[a-z']+", lowered)[-1:] or [""]
    return last[0] in ACK_WORDS or bool(re.search(r"\bthree green\b|\b(?:is|are|'s|'re) (?:set|down|up|on|off|armed|"
                                                  r"extended|retracted|in|out)\b", lowered))


def _spoken(reading: Reading, spoken: bool) -> Reading:
    from dataclasses import replace

    return replace(reading, spoken=spoken)
