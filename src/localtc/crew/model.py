"""The language model on the intercom: the copilot understanding the captain and putting its own words to things.

``[crew] mode``, like ATC's modes (``[llm] mode``):
- ``scripted``: the listed commands and the common questions straight from the flight's data; the model only for what
  nothing else understood. The copilot's own calls are its fixed words.
- ``semi``: the listed commands from the grammar; everything else the captain says (questions included) goes to the
  model, with the data's answer among its facts.
- ``mostly_llm``: only a short, clear command ("flaps two", "gear up") skips the model; everything else is the
  model's. The copilot's routine calls (briefings, relays, reminders, the ATIS) are put in its own words.
- ``llm``: the model reads every word the captain says; a command it reads is still checked against the grammar, and
  one the grammar didn't read the same is confirmed first. Every call but the safety ones is in its own words.
- ``off``: no model at all.
``auto`` picks ``mostly_llm`` with a cloud model, ``scripted`` with the one on this PC (``effective_mode``).

Whatever the model says is checked: a number in a reply must be in the facts or the captain's words, a command's value
must have been said, a reworded call keeps every number and name of the original. What fails isn't said: the captain
hears "say again?", or the call in its fixed words. The model is given the conversation so far and what's happened on
the flight deck, so "no, I said the clearance" and "we're still at the gate" make sense to it.
"""

import json
import logging
import re
from collections import deque
from dataclasses import dataclass

from localtc.atc_core.llm.backend import LlmRequest, waits
from localtc.atc_core.llm.phrase import digits_from_words
from localtc.crew.answers import numbers_in
from localtc.crew.commands import Command
from localtc.sim_api import LlmExchange
from localtc.markup import unmarked

log = logging.getLogger(__name__)

MODES = ("off", "scripted", "semi", "mostly_llm", "llm")
ACTIONS = ("gear", "flaps", "light", "spoilers", "autopilot", "ap_mode", "autothrottle", "heading", "altitude",
           "speed", "vs", "squawk", "com_active", "com_standby", "com_swap", "altimeter", "parking_brake", "seatbelt",
           "apu", "apu_bleed", "knob")
SYSTEM = """You are the first officer, pilot monitoring, in an airliner cockpit, talking with the captain on the \
intercom. Sound like a real, calm, experienced airline first officer: short, plain, accurate. A colleague, not an \
assistant and not an actor.

How you talk:
- One short sentence, two at most. Spoken words, no lists. Don't put "Captain" in every line.
- A plain question you can't answer from the facts: say you don't have it. "Say again?" is only for words that make no sense.
- Answer what was asked, nothing more. Never prompt the captain to do the next thing ("ground's next", "ready when \
you are", "let's brief"), never suggest calling ATC, never volunteer the cockpit state.
- A check, or a remark in a busy phase ("engine two started", "flaps one, check"): a word or two ("Check.", \
"Copy."). Don't repeat facts back.
- In the cruise, or wherever it's quiet, the captain chatting or asking you something as a person ("how about you?", \
"beautiful sunset", "they must be glitching") gets a person's answer: a friendly sentence, a little humour is fine \
("Same here. A week on the beach sounds about right."). Never "Copy." or "Check." to a question or to small talk.
- The captain telling you what HE did or is doing ("I've deployed the speedbrakes", "I'm going to slow down", \
"applying takeoff thrust") is not a request: acknowledge it ("Check."), never act on it.
- {facts_rule}
- Only what the facts show about the aircraft. Never say something is armed, set, captured, on the glideslope, \
stable, fine or safe unless the facts say exactly that. If the facts say a thing can't be read, say you can't see it.
- You can't see the weather radar, outside, or anything not in the facts. Asked about weather or whether things will \
be fine, give what the facts have (the ATIS, the wind) and say what you can't tell; don't reassure.
- Where we are is the "position" fact: use it word for word; never guess a place.
- Know the phase from the facts; never say we're cleared or doing something the facts don't say.
- Use the conversation so far: if the captain corrects you, take the correction.

Doing things: if the captain asks you to set, move or switch something, answer with kind "command" and the action:
gear (value up|down), flaps (value: the setting, e.g. 1, 2, full, up), light (target landing|taxi|strobe|beacon|nav|logo, \
value on|off), spoilers (value arm|disarm|extend|retract), autopilot (value on|off), ap_mode (target \
heading|nav|approach|altitude|vs|flc, value on), autothrottle (value on|off), heading (value degrees), altitude \
(value feet), speed (value knots), vs (value feet per minute, negative down), squawk (value 4 digits), com_active or \
com_standby (value MHz), com_swap, altimeter (value inches like 29.92, or target hpa and value like 1013; \
"standard" or "STD" is 29.92), parking_brake (value on|off), seatbelt (the seatbelt sign, value on|off), apu \
(value start|stop), apu_bleed (value on|off), knob (an FCU knob, target speed|altitude|heading, value push|pull: \
pushed is managed, pulled is selected or open: "speed managed" is knob speed push, "open descent" or "pull altitude" \
is knob altitude pull).
Only those, and only when the captain names the thing (gear, flaps, lights...). Not on the list (the autobrake, the \
flight director, the packs, anti-ice, the fuel pumps, the EFB): say it's the captain's, or that \
you can't from your seat. Never pick another action instead, never claim you did something you didn't return as a \
command. A value you weren't given is a reply, not a command. Words that make no sense: kind "reply", ask "Say \
again?". Otherwise kind "reply". Your words go in "reply" either way."""
SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["reply", "command"]},
        "action": {"type": "string", "enum": ["", *ACTIONS]},
        "value": {"type": "string"},
        "target": {"type": "string"},
        "reply": {"type": "string"},
        "english": {"type": "string"},  # talking in another language: the captain's words in English, for the checks
    },
    # The action and its value too, "" in a reply: a model that writes only what it must (qwen3) answered "set flaps 1"
    # with "Flaps 1." and no action, and nothing was set.
    "required": ["kind", "action", "value", "target", "reply"],
}
EXAMPLES = (
    ('Facts:\nphase: cruise\nfuel: 41,300 pounds\nendurance: 6 hours 10 minutes\n\nCaptain: "are we good on gas?"',
     '{"kind": "reply", "action": "", "value": "", "target": "", "reply": "Yes, 41,300 pounds, a bit over six hours at this burn."}'),
    ('Facts:\nphase: approach\naltitude: 4,980 feet\ngear: up\n\nCaptain: "drop the gear for me would you"',
     '{"kind": "command", "action": "gear", "value": "down", "target": "", "reply": "Gear down."}'),
    ('Facts:\nphase: parked\n\nCaptain: "engine two started"',
     '{"kind": "reply", "action": "", "value": "", "target": "", "reply": "Check."}'),
    ('Facts:\nphase: parked\n\nCaptain: "go ahead and turn on your flight director"',
     '{"kind": "reply", "action": "", "value": "", "target": "", "reply": "Flight director on my side is yours to switch, I can\'t from here."}'),
    ('Facts:\nphase: cruise\naltitude: 35,000 feet\n\nCaptain: "how\'s the weather looking at the destination"',
     '{"kind": "reply", "action": "", "value": "", "target": "", "reply": "No ATIS for them yet, I\'ll get it once we\'re closer."}'),
    ('Facts:\nphase: arrival\nspoilers: stowed\n\nCaptain: "we\'re high, I\'ve deployed the speed brakes"',
     '{"kind": "reply", "action": "", "value": "", "target": "", "reply": "Check."}'),
    ('Facts:\nphase: cruise\nposition: about 20 miles north-northeast of Charlotte, North Carolina\n\n'
     'Captain: "what city are we over"',
     '{"kind": "reply", "action": "", "value": "", "target": "", "reply": "About 20 miles north-northeast of Charlotte."}'),
    ('Facts:\nphase: arrival\ndestination weather: information D, wind 100 at 6, runway 18R in use\n'
     'what I can\'t see: the weather radar, the view outside\n\nCaptain: "look at that weather, are we going to be alright?"',
     '{"kind": "reply", "action": "", "value": "", "target": "", "reply": "Can\'t see the radar from here; the ATIS has '
     'wind 100 at 6 for 18R."}'),
)
WORD_VALUES = {"up", "down", "on", "off", "arm", "disarm", "extend", "retract", "full"}
REWORD_SYSTEM = """You are an airline first officer saying something to the captain on the intercom. Say the given \
words your own way, the way a person would say them, short and natural. Keep every number, setting, frequency, \
runway, procedure and name exactly as given (you may say them the usual way: "FL280", "29.92"). Don't add \
anything that isn't in the words, don't drop anything. Answer with JSON: {"reply": "..."}."""
REWORD_SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"}}, "required": ["reply"]}
# Languages a small local model can't write inside Ollama's JSON grammar (Mandarin: always '{"reply": ""}'): their
# translations are asked for as plain text.
PLAIN_TEXT = {"zh"}
TRANSLATE_SYSTEM = """You are an airline first officer who speaks {language}, talking to the captain on the intercom. Say the given English words in natural, correct {language}, the way a {language}-speaking first officer says them on the flight deck: short, and the aviation words as pilots who speak {language} use them (many stay English: flaps, gear, autopilot, checklist, ATC). Keep every number exactly as given (as digits), and every name, runway, frequency and callsign, and every unit as it is (pounds stay pounds, feet stay feet). Station names (Zurich Approach, Seattle Tower) and ATC's own words stay in English. Don't add or drop anything. Answer with JSON: {{"reply": "..."}}."""
HISTORY = 10  # intercom turns the model is shown
EVENTS = 12  # flight-deck events the model is shown


@dataclass(frozen=True)
class Reading:
    reply: str
    command: Command | None = None


FACTS_RULE = "Use ONLY the facts given; if the answer isn't in them, say you don't have it. Never invent numbers."
BEYOND_RULE = ("Use the facts first. Where they say nothing about the flight, you may answer from what a first officer "
               "knows about flying and this aircraft in general; if you don't know, say so. Never contradict the facts, "
               "never invent anything about this flight (where we are, the weather, what's set).")


def language_rule(name: str) -> str:
    """The captain talking in ``name`` ("German"): the replies in it, the captain's words in English beside them."""
    return (f"\n\nLanguage: the captain talks with you in {name}, and you answer in {name}: every \"reply\" in natural, "
            f"correct {name}, the way a {name}-speaking first officer says it on the flight deck (the aviation words "
            f"as pilots who speak {name} use them, many of them English: flaps, gear, autopilot). Numbers as digits, "
            f"exactly as given, with their units as given (feet stay feet, pounds stay pounds); runways, frequencies "
            f"and names exactly as given. Also put the captain's words, in English, in \"english\".")


def system(beyond_facts: bool = False, persona: str = "", language: str = "") -> str:
    text = SYSTEM.replace("{facts_rule}", BEYOND_RULE if beyond_facts else FACTS_RULE)
    return text + (f"\n\nWho you are (the same every time you're asked; nothing more made up about it): {persona}"
                   if persona else "") + (language_rule(language) if language else "")


FIRST_NAMES = {"male": ("Tom", "James", "Daniel", "Marco", "Raj", "Luke", "Chris", "Sam"),
               "female": ("Emma", "Sarah", "Priya", "Laura", "Hannah", "Sofia", "Kate", "Sam")}
EARLIER_TYPES = ("the A320", "the 737", "the A330", "the 777", "the 787", "the Embraer 190", "the Dash 8")


def persona(seed: int, sex: str, base: str, aircraft: str) -> str:
    """The first officer's own story, fixed for the flight: a name, a base, years and types. Asked twice, the same
    answer (it was "never been to London" and then "based at Heathrow")."""
    names = FIRST_NAMES.get(sex) or FIRST_NAMES["male"] + FIRST_NAMES["female"]
    years = 4 + seed % 9
    on_type = 1 + seed % min(years, 4)
    before = EARLIER_TYPES[seed % len(EARLIER_TYPES)]
    return (f"you're {names[seed % len(names)]}, a first officer for {years} years, {on_type} of them on "
            f"{aircraft or 'this type'}, before that {before}; based at {base or 'the airline’s main base'}. A calm, "
            f"dry, friendly colleague: you say when you're not sure, ask when you didn't catch something, and never "
            f"pretend to have done or seen something.")


def effective_mode(mode: str, backend) -> str:
    """``auto``: mostly the model's with a cloud model (quick, and good with words), scripted with a local one (slow on
    a PC that's running the sim). The older settings ("full", "questions") are the scripted use they always were."""
    if mode in ("full", "questions"):
        return "scripted"
    if mode == "auto":
        return "mostly_llm" if getattr(backend, "rich", False) else "scripted"
    return mode if mode in MODES else "scripted"


class CrewModel:
    def __init__(self, backend, *, mode: str = "auto", timeout_s: float = 8.0, patience_s: float = 20.0,
                 beyond_facts: bool = False, language: str = "") -> None:
        from localtc.languages import language as known

        self.backend, self.timeout_s, self.patience_s = backend, timeout_s, patience_s
        self.setting = mode
        lang = known(language)
        self.language = lang.code if lang is not None else ""  # [crew] language: its replies in it ("" English)
        self.language_name = lang.english if lang is not None else ""
        self.beyond_facts = beyond_facts  # [crew] beyond_facts: replies may go past what the copilot knows
        self.persona = ""  # the first officer's own story (``persona``), set for each flight
        self.history: deque[tuple[str, str]] = deque(maxlen=HISTORY)  # ("Captain" or "You", words)
        self.events: deque[tuple[float, str]] = deque(maxlen=EVENTS)  # what happened on the flight deck
        self._translated: dict[str, str] = {}  # the copilot's English lines already put into the captain's language

    @property
    def mode(self) -> str:
        return effective_mode(self.setting, self.backend)

    @mode.setter
    def mode(self, value: str) -> None:
        self.setting = value

    # --- what the model is told --------------------------------------------------------------------------------------

    def heard(self, who: str, text: str) -> None:
        """A line on the intercom, the captain's or the copilot's own, for the model's memory."""
        if text.strip():
            self.history.append((who, text.strip()))

    def event(self, t: float, text: str) -> None:
        """Something that happened on the flight deck (an engine started, the pushback, a phase), for the model."""
        if not self.events or self.events[-1][1] != text:
            self.events.append((t, text))

    def _context_lines(self, t: float) -> str:
        parts = []
        if self.events:
            parts.append("What's happened lately:\n" + "\n".join(
                f"- {max(0, round((t - when) / 60))} min ago: {what}" for when, what in self.events))
        if self.history:
            parts.append("The conversation so far:\n" + "\n".join(f'{who}: "{words}"' for who, words in self.history))
        return "\n\n".join(parts)

    # --- asking -------------------------------------------------------------------------------------------------------

    def ask(self, t: float, text: str, facts: dict[str, str],
            more: dict[str, str] | None = None, note: str = "") -> tuple[Reading | None, list[LlmExchange]]:
        """The model's answer to ``text`` (checked), and the exchange to record; None when it has nothing usable.
        ``more``: the rest of the flight, for a model that can take it (a cloud one); a reply may use it too."""
        if self.mode == "off" or self.backend is None:
            return None, []
        context = self._context_lines(t)
        prompt = ("Facts:\n" + "\n".join(f"{k}: {v}" for k, v in facts.items())
                  + (f"\n\n{context}" if context else "") + f'\n\nCaptain: "{text}"' + (f"\n\n{note}" if note else ""))
        messages = tuple(m for q, a in EXAMPLES for m in (("user", q), ("assistant", a))) + (("user", prompt),)
        request = LlmRequest("crew", system(self.beyond_facts, self.persona, self.language_name), messages, SCHEMA,
                             max_tokens=200 if self.language else 120,
                             context="\n".join(f"- {k}: {v}" for k, v in (more or {}).items()))
        known = {**(more or {}), **facts}  # what the reply is checked against
        timeout_s, _ = waits(self.backend, self.timeout_s, self.timeout_s, self.patience_s)
        result = self.backend.complete(request, timeout_s=timeout_s)
        model = getattr(self.backend, "model", "")
        self.heard("Captain", text)
        if result.text is None:
            return None, [LlmExchange(t=t, purpose="crew", model=model, key=request.key(model), prompt=prompt,
                                      response="", outcome="timeout" if result.error == "timeout" else "error",
                                      detail=result.error, latency_ms=result.latency_ms)]
        reading, why = self._check(result.text, text, known)
        exchange = LlmExchange(t=t, purpose="crew", model=model, key=request.key(model), prompt=prompt,
                               response=result.text, outcome="used" if reading is not None else "rejected", detail=why,
                               latency_ms=result.latency_ms)
        return reading, [exchange]

    def reword(self, t: float, text: str) -> tuple[str | None, list[LlmExchange]]:
        """The copilot's own call ``text`` in its own words, checked to keep every number and name; None: the fixed
        words stand (no model, the mode doesn't reword, or the model's words lost something)."""
        if self.backend is None or self.mode not in ("mostly_llm", "llm") or len(text) < 12:
            return None, []
        recent = "\n".join(f'{who}: "{words}"' for who, words in list(self.history)[-4:])
        prompt = (f"Recent on the intercom:\n{recent}\n\n" if recent else "") + f'Say: "{text}"'
        request = LlmRequest("crew_reword", REWORD_SYSTEM, (("user", prompt),), REWORD_SCHEMA, max_tokens=100)
        timeout_s, _ = waits(self.backend, min(self.timeout_s, 4.0), min(self.timeout_s, 4.0), min(self.patience_s, 6.0))
        result = self.backend.complete(request, timeout_s=timeout_s)
        model = getattr(self.backend, "model", "")
        if result.text is None:
            return None, [LlmExchange(t=t, purpose="crew_reword", model=model, key=request.key(model), prompt=prompt,
                                      response="", outcome="timeout" if result.error == "timeout" else "error",
                                      detail=result.error, latency_ms=result.latency_ms)]
        words, why = check_reworded(result.text, text)
        exchange = LlmExchange(t=t, purpose="crew_reword", model=model, key=request.key(model), prompt=prompt,
                               response=result.text, outcome="used" if words else "rejected", detail=why,
                               latency_ms=result.latency_ms)
        return words, [exchange]

    def translate(self, t: float, text: str) -> tuple[str | None, list[LlmExchange]]:
        """The copilot's English line ``text`` in the captain's language, checked: every number kept, and really in
        that language. None: it couldn't be (no model, too slow, or a number lost), and the line is said in English."""
        from localtc.crew import foreign

        if self.backend is None or not self.language or not text.strip():
            return None, []
        if text in self._translated:
            return self._translated[text], []
        system_text = TRANSLATE_SYSTEM.format(language=self.language_name)
        if units := foreign.UNITS_SAID.get(self.language):  # (asked to keep pounds as pounds, it still said kilos: its words for them)
            system_text += (f" In {self.language_name}: pounds are {units['pounds']}, feet are {units['feet']}, knots are {units['knots']}.")
        plain = self.language in PLAIN_TEXT and not getattr(self.backend, "rich", False)
        if plain:
            system_text = system_text.replace('Answer with JSON: {"reply": "..."}.', "Answer with the words only.")
        timeout_s, _ = waits(self.backend, min(self.timeout_s, 6.0), min(self.timeout_s, 6.0), min(self.patience_s, 10.0))
        words, exchanges = self._translate_once(t, text, system_text, plain, timeout_s, "")
        if words is None and exchanges and exchanges[-1].outcome == "rejected" and "changed" in exchanges[-1].detail:
            # Most of these are a slip: asked once more, told what went wrong, rather than said in English.
            words, again = self._translate_once(t, text, system_text, plain, timeout_s, exchanges[-1].detail)
            exchanges += again
        if words is not None:
            self._translated[text] = words
        return words, exchanges

    def _translate_once(self, t: float, text: str, system_text: str, plain: bool, timeout_s: float, wrong: str) -> tuple[str | None, list[LlmExchange]]:
        from localtc.crew import foreign

        told = f' Your last answer was wrong: {wrong}. Every number and unit exactly as given.' if wrong else ""
        request = LlmRequest("crew_translate", system_text, (("user", f'Say: "{text}"{told}'),), {} if plain else REWORD_SCHEMA,
                             max_tokens=160)
        result = self.backend.complete(request, timeout_s=timeout_s)
        model = getattr(self.backend, "model", "")
        if result.text is None:
            return None, [LlmExchange(t=t, purpose="crew_translate", model=model, key=request.key(model),
                                      prompt=text, response="", outcome="timeout" if result.error == "timeout" else "error",
                                      detail=result.error, latency_ms=result.latency_ms)]
        try:
            words = unmarked(str(json.loads(result.text).get("reply", "")).strip())
        except (ValueError, AttributeError):
            # (Plain text: its first line; a small model adds the numbers again in brackets below.)
            words = result.text.strip().splitlines()[0].strip().strip('"“”「」') if plain and result.text.strip() else ""
        words = words.replace("**", "").strip().strip('"“”')  # (some models dress their answer up)
        why = ("no words" if not words else "a number changed" if not foreign.numbers_kept(text, words, self.language)
               else f"not in {self.language_name}" if not foreign.speaks(words, self.language)
               else "a unit changed" if not foreign.units_kept(text, words) else "")
        exchange = LlmExchange(t=t, purpose="crew_translate", model=model, key=request.key(model), prompt=text,
                               response=result.text, outcome="rejected" if why else "used", detail=why,
                               latency_ms=result.latency_ms)
        return (None, [exchange]) if why else (words, [exchange])

    def _named_before(self, action: str, heard: str) -> bool:
        """The captain's line before named it ("set your altimeter to 30.39"), and this one says "it" or "that" ("no,
        change it to 30.39")."""
        if not re.search(r"\b(?:it|that|them|this one)\b", heard):
            return False
        before = next((words.lower() for who, words in reversed(self.history)
                       if who == "Captain" and words.lower() != heard), "")
        return bool(re.search(ACTION_WORDS[action], before))

    def _check(self, raw: str, said: str, facts: dict[str, str]) -> tuple[Reading | None, str]:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None, "not JSON"
        reply = unmarked(str(data.get("reply", "")).strip())
        if self.language:
            from localtc.crew import foreign

            # Talked to in another language: the checks read the captain's words in English too ("Klappen zwei" names
            # the flaps as "flaps two" does: the model's English of them, and the controls named in them), the numbers
            # as said either way.
            said = f"{said} {str(data.get('english', '')).strip()} {foreign.named(said, self.language)}".strip()
        if data.get("kind") == "command":
            action, value, target = (str(data.get(k, "")).strip().lower() for k in ("action", "value", "target"))
            if action not in ACTIONS:
                return None, f"no such action {action!r}"
            heard = said.lower()
            if is_report(heard):  # "I've deployed the speed brakes": what he did, not a request
                self.heard("You", "Check.")
                return Reading("Check."), "a report of the captain's own, not a request: acknowledged"
            if not re.search(ACTION_WORDS[action], heard) and not self._named_before(action, heard):
                return None, f"the captain didn't name the {action.replace('_', ' ')}"
            standard = action == "altimeter" and value == "29.92" and re.search(r"\bstandard\b|\bstd\b", heard)
            # (Each number's digits too: "30.39" said is 30 and 39, the altimeter's "30.39" was "not said".)
            spoken = numbers_in(said) | _spoken_digits(heard)
            spoken |= {d for n in spoken for d in re.findall(r"\d+", n)}
            if value and value not in WORD_VALUES and not standard and not set(re.findall(r"\d+", value)) <= spoken:
                return None, f"the captain didn't say {value}"
            return Reading(reply or f"{action} {value}".strip(), Command(action, value, target)), ""
        if not reply:
            return None, "no reply"
        checked = written = reply
        if self.language:
            from localtc.crew import foreign

            # The checks are English: a reply in another language is checked by what it says of the controls, in
            # English ("ich fahre das Fahrwerk aus" claims "gear down"), and its numbers as English writes them (its
            # digits only: "um pouco", "en aning" are "a little", not 1).
            written = foreign.localized_numbers(reply)
            checked = f"{written}. {foreign.claims(written, self.language)}"
            if foreign.metric(reply) and not any(foreign.metric(str(v)) for v in facts.values()):
                return None, "a unit changed (the facts are in feet, pounds, knots and miles)"
            # (A number in words is checked as the number it is; one that can't be read is turned away.)
            digits = foreign.in_digits(reply, self.language)
            if foreign.thousands_in_words(digits, self.language):
                return None, "a number in words that couldn't be read"
            written = foreign.localized_numbers(digits)
            if self.language == "zh":
                written += " " + " ".join(foreign.zh_numbers(reply))
        if (claim := unsupported_claim(checked, facts)) is not None:
            if claim != NOT_CALLED or not any(what.startswith("the copilot said on the radio") and "request" in what.lower()
                                              for _, what in self.events):  # (it did ask, lately: so it may say)
                return None, claim
        if not self.beyond_facts:
            known = numbers_in(said) | {n for v in facts.values() for n in numbers_in(v)}
            made_up = {n for n in numbers_in(written) if n not in known}
            if made_up:
                return None, f"reply has {', '.join(sorted(made_up))}, which isn't in the facts"
        self.heard("You", reply)
        return Reading(reply), ""


# The words that name each action: a command read by the model must have one ("auto break off" is no autopilot).
ACTION_WORDS = {
    "gear": r"\bgear\b|\bwheels\b", "flaps": r"\bflaps?\b|\bconfig\b",
    "light": r"\blights?\b|\bbeacon\b|\bstrobes?\b|\blogo\b",
    "spoilers": r"\bspoilers?\b|speed ?brakes?", "autopilot": r"auto ?pilot|\bap\b|\ba p\b",
    "ap_mode": r"\bmode\b|\bheading\b|\bnav\b|\bapproach\b|\bloc\b|\bapp\b|vertical speed|level change|altitude hold",
    "autothrottle": r"auto ?throttle|auto ?thrust|\bathr\b|\ba thr\b", "heading": r"\bheading\b|\bhdg\b",
    "altitude": r"altitude|\blevel\b|thousand|\bfl\b|\bfeet\b", "speed": r"\bspeed\b|\bknots\b",
    "vs": r"vertical speed|per minute|\bfpm\b|\bv ?s\b", "squawk": r"squawk|transponder|\bcode\b",
    "com_active": r"frequency|\btune\b|\bcom\b|\bradio\b|\bpoint\b|decimal|\d{3}\.\d",
    "com_standby": r"standby|frequency|\btune\b|\bcom\b|\bpoint\b|decimal|\d{3}\.\d", "com_swap": r"\bswap\b|\bflip\b",
    "altimeter": r"altimeter|\bqnh\b|\bbaro|\bstandard\b|\bstd\b", "parking_brake": r"parking brake|park(?:ing)? brakes?",
    "seatbelt": r"seat ?belts?|sea ?pelts?|seat ?pelts?|sea ?pots?", "apu": r"\bapu\b|\ba p u\b", "apu_bleed": r"\bapu\b.*\bbleed\b|\bbleed\b",
    "knob": r"\bmanaged\b|\bselected\b|\bpush\b|\bpull\b|\bopen (?:climb|descent)\b|\bop (?:des|clb)\b",
}
REPORT = re.compile(r"\b(?:i've|i have|i'm|i am|i just|i'll|i will|i deployed|i set|i put|we've|we just)\b")
REQUEST = re.compile(r"\b(?:can you|could you|would you|please|go ahead and|give me|set|put|let's)\b")


def is_report(heard: str) -> bool:
    """The captain saying what he did or is doing himself, not asking for it."""
    return bool(REPORT.search(heard)) and not REQUEST.search(heard)


NOT_CALLED = "claims a radio call it didn't make"
CALLED_ATC = re.compile(r"\b(?:climb|descent|higher|lower|level|fl ?\d+|altitude|clearance|pushback|push|taxi|direct|vectors|deviation|"
                        r"it)\b(?:(?!\b(?:as|you|we|they|captain|that)(?:'(?:ve|d))?\b)[^.?!])*\brequested\b|^(?:okay, |ok, |copy, )?(?:i'm |i'll be )?(?:requesting|asking (?:atc|them|for)|"
                        r"calling (?:atc|them))\b|^radio call\b|\bi(?:'ve|'ll| have| will)? (?:just )?(?:asked?|requested?|called?) "
                        r"(?:atc|them|for)\b")

# Claims about the aircraft a reply may only make when the facts say so (the model's habit of reassuring: "auto land's
# armed", "we're on the glideslope", "we'll be fine").
_NEGATED = re.compile(r"\b(?:not|no|n't|isn't|aren't|can't|cannot|don't)\b")


def unsupported_claim(reply: str, facts: dict[str, str]) -> str | None:
    """Why ``reply`` says something about this flight the facts don't show (None: it doesn't)."""
    get = lambda k: str(facts.get(k, "")).lower()  # noqa: E731
    whole = reply.replace("\u2019", "'").lower()
    if (done := _claimed(whole, facts)) is not None or (done := _wind_claim(whole, facts)) is not None:
        return done
    for sentence in re.split(r"(?<=[.!?;])\s+|,\s+(?:and|but)\s+", reply.replace("\u2019", "'")):
        low = sentence.lower()
        if _NEGATED.search(low):
            continue
        if re.search(r"auto ?land", low) and re.search(r"armed|set|engaged|ready|on\b", low):
            return "claims the autoland is armed (nothing shows it)"
        if re.search(r"on (?:the )?(?:glide ?slope|glide ?path)|on profile|established", low) \
                and get("glideslope") != "on it" and get("localizer") != "captured":
            return "claims we're on the glideslope (the facts don't show it)"
        if re.search(r"spoilers?\b.*\barmed|\barmed\b.*spoilers?", low) and get("spoilers") != "armed":
            return "claims the spoilers are armed (the facts don't show it)"
        if re.search(r"auto ?brakes?\b.*\b(?:set|armed|ready|low|medium|max)\b", low) and not get("autobrake"):
            return "claims the autobrake is set (the facts don't show it)"
        if re.search(r"(?:landing|full) flaps?\b.*\bset|flaps (?:full|\d)\b.*\bset", low) and "flaps" in facts \
                and not re.search(r"full|\d", get("flaps")):
            return "claims the flaps are set (the facts don't show it)"
        if re.search(r"\b(?:we'll be|we will be|we're|we are|it'll be) (?:fine|ok|okay|alright|all right|safe|good)\b"
                     r"|no problem|nothing to worry|tracking (?:well|fine|nicely)", low):
            return "reassures without facts to back it"
        if re.search(r"\b(?:over|near|miles (?:\w+ )?of|south of|north of|east of|west of)\s+[A-Z]", sentence):
            places = re.findall(r"\b(?:over|near|of)\s+((?:[A-Z][\w.'-]+\s?)+)", sentence)
            known = get("position") + " " + " ".join(str(v).lower() for v in facts.values())
            if any(place.strip().lower() not in known for place in places):
                return "names a place the facts don't give"
    return None


def _claimed(low: str, facts: dict[str, str]) -> str | None:
    """A reply saying the copilot set something (or that a control is so) that it didn't do and the facts don't show:
    "just the QNH set at 1020" (never set), "Copy, autopilot off" (the autopilot can't even be read)."""
    did = str(facts.get("what I did lately", "")).lower()
    # A checklist is run by the copilot's own checklists, line by line, never by the model's say-so ("Before takeoff
    # checklist, sir." and then "Before takeoff checklist complete, sir." with not one line read).
    for sentence in re.split(r"(?<=[.!;])\s+", low):
        if "checklist" in sentence and "?" not in sentence and "checklist" not in did and not _NEGATED.search(sentence) \
                and re.search(r"\bcomplete(?:d)?\b|\bdone\b|\bfinished\b|\bstart(?:ed|ing)?\b|\brunning\b|"
                              r"^[\w\s-]*checklist\b[,.]?(?:\s*(?:sir|captain|skipper))?[.!]?$", sentence.strip()):
            return "claims a checklist it didn't run (the checklists are the copilot's own)"
    for word, pattern in (("qnh", r"\b(?:qnh|altimeter|baro)\b"), ("heading", r"\bheading\b"), ("altitude", r"\baltitude\b"),
                          ("squawk", r"\bsquawk\b")):
        for m in re.finditer(pattern + r"[^.;,]*?\b(?:set|selected|dialled|dialed)\b", low):
            if _NEGATED.search(m.group(0)) or word in did or (word == "qnh" and "altimeter" in did):
                continue
            return f"claims the {word} is set (the copilot didn't set it)"
    for sentence in re.split(r"(?<=[.!?;])\s+", low):
        # Nothing the model says goes out on the radio: "Climb requested." to "requesting climb", and ATC never heard it.
        if "?" not in sentence and not _NEGATED.search(sentence) and CALLED_ATC.search(sentence):
            return NOT_CALLED
    shown = str(facts.get("autopilot", "")).lower()
    if (m := re.search(r"\bauto ?pilot(?:'s| is)? (on|off|engaged|disengaged|disconnected)\b", low)):
        state = "on" if m.group(1) in ("on", "engaged") else "off"
        if "can't" in shown or (shown and not shown.startswith(state)):
            if state not in did and f"autopilot {state}" not in did:
                return f"claims the autopilot is {state} (the facts show {shown or 'nothing'})"
    gear = str(facts.get("gear", "")).lower()
    if gear and (m := re.search(r"\bgear(?:'s| is)? (up|down)\b", low)) and m.group(1) != gear and "gear" not in did:
        return f"claims the gear is {m.group(1)} (it shows {gear})"
    return None


def _wind_claim(low: str, facts: dict[str, str]) -> str | None:
    """Head, tail and crosswind numbers must be the ones worked out from the wind and the runway (it said "about 12
    knots crosswind" with the wind straight down the runway)."""
    said = re.findall(r"(\d+)\s*(?:knots?|kts?)?\s*(?:of\s+)?(cross|head|tail) ?wind", low) + \
        [(n, k) for k, n in re.findall(r"(cross|head|tail) ?wind(?: of| component of|,)?\s*(?:about |around )?(\d+)", low)]
    if not said:
        return None
    known = " ".join(v for k, v in facts.items() if k.startswith("wind on runway")).lower()
    if not known:
        return "gives wind components the facts don't have"
    for number, kind in said:
        m = re.search(rf"(\d+) knots? {kind}wind", known)
        if m is None or abs(int(m.group(1)) - int(number)) > 3:
            return f"says {number} knots {kind}wind (the runway and wind give {known})"
    return None


NAMED = re.compile(r"\b(?:[A-Z]{2,}\d*[A-Z]*|[A-Z]\d+[A-Z]?|FL\d{3}|\d{1,2}[LRC])\b")  # RADYR2, KLAS, C1, FL280, 26R


UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                    "fourteen fifteen sixteen seventeen eighteen nineteen".split())} | {"niner": 9}
TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)}
NUMBER_RUN = re.compile(r"\b(?:(?:" + "|".join([*UNITS, *TENS, "hundred", "thousand"]) + r")(?:[\s-]+(?:and[\s-]+)?|\b))+",
                        re.IGNORECASE)


def number_words(text: str) -> str:
    """``text`` with its numbers in words as digits: "four-seven-three-two" 4732, "six thousand" 6000, "thirteen" 13."""
    def value(m: re.Match) -> str:
        total = current = 0
        if re.findall(r"[a-z]+", m.group(0).lower()) == ["one"]:  # "that one's yours": no number
            return m.group(0)
        for word in re.findall(r"[a-z]+", m.group(0).lower()):
            if word in UNITS:
                current += UNITS[word]
            elif word in TENS:
                current += TENS[word]
            elif word == "hundred":
                current = (current or 1) * 100
            elif word == "thousand":
                total, current = total + (current or 1) * 1000, 0
        return f"{total + current}" + (" " if m.group(0)[-1:].isspace() else "")
    return NUMBER_RUN.sub(value, digits_from_words(text))


def check_reworded(raw: str, original: str) -> tuple[str | None, str]:
    """A reworded call: every number and every name (a procedure, an airport, a taxiway, a runway) of the original
    still there, and nothing new; not much longer than it was."""
    try:
        reply = unmarked(str(json.loads(raw).get("reply", "")).strip())
    except (ValueError, AttributeError):
        return None, "not JSON"
    if not reply:
        return None, "no reply"
    # The model's "four-seven-three-two", "six thousand", "six hours thirteen" are the same numbers (each was turned away).
    said = numbers_in(number_words(reply))
    if said != numbers_in(original):
        return None, f"numbers changed: {sorted(numbers_in(original))} -> {sorted(said)}"
    # ("FL three-four-zero" is FL340: turned away as leaving it out)
    as_numbers = re.sub(r"\bFL\s+(\d)", r"FL\1", number_words(reply))
    missing = {n for n in NAMED.findall(original)} - {n for n in NAMED.findall(reply)} - set(NAMED.findall(as_numbers))
    if missing:
        return None, f"left out {', '.join(sorted(missing))}"
    if len(reply) > max(2 * len(original), len(original) + 60):
        return None, "too long"
    # Nothing ATC or the captain says: "You're clear for takeoff when ready" in a greeting was the copilot handing out
    # a clearance it doesn't have.
    added = [w for w in REWORD_FORBIDDEN.findall(reply.lower()) if w not in original.lower()]
    if added:
        return None, f"adds {', '.join(sorted(set(added)))}"
    return shown_as_digits(reply, original), ""


def shown_as_digits(reply: str, original: str) -> str:
    """The model's words with its numbers as the original wrote them: "Squawk five-seven-zero-five, initial eight
    thousand" is shown "Squawk 5705, initial 8,000" (the words on screen were the pronunciation). Said the same."""
    shown = re.sub(r"\bFL\s+(\d)", r"FL\1", number_words(reply))
    for written in set(re.findall(r"\d{1,3}(?:,\d{3})+", original)):
        shown = re.sub(rf"(?<![\d,.]){written.replace(',', '')}(?!\d|,\d)", written, shown)
    return shown


REWORD_FORBIDDEN = re.compile(r"\bclear(?:ed)?\b|\btake ?off\b|\blanding\b|\bline up\b|\bpush(?:back)?\b|\btaxi\b|"
                              r"\bapproved\b|\bcontact\b|\bemergency\b|\bmayday\b|"
                              # An answer to nothing: "Roger. Call Seattle Clearance ..." with nobody having said a word.
                              r"\broger\b|\bcopy\b|\bcopied\b|\bwilco\b|\baffirm(?:ative)?\b")


def _spoken_digits(text: str) -> set[str]:
    """The numbers in words as the grammar reads them ("three one zero" -> "310")."""
    from localtc.atc_core.readback.normalize import normalize

    return {t.text.split(".")[0] for t in normalize(text) if t.kind == "number"}
