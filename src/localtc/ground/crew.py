"""The ground crew: told what the pilot says, what the aircraft is doing and what the services are doing; says what to send
and what to say. Pure, as the ATC is: ``service`` does the waiting and the sending.

- One service asked for at a time, each once GSX shows it took (asked for quickly in a row, it drops all but the last).
- The menu is read afresh for every pick (``menu``). GSX's own questions are answered when they're ours to answer: the
  operator its choice, the direction the pilot gave, a good start with the engines running. Anything else is read out, and
  the pilot says which.
- The push waits for ATC's clearance, and for the aircraft: stopped, brake set, engines off. Its words are the standard ones
  (``lines.FIXED``).
- Boarding and deboarding are the cabin crew's: the ramp passes them on (``RampLink.relay``).
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from localtc.ground import grammar as g
from localtc.ground.api import SPEEDS_UP, GroundState, Menu, Service
from localtc.ground import words as foreign
from localtc.ground.lines import SPOKEN, Words, spoken_list
from localtc.ground.menu import Close, MenuRun, Open, Pick, Want, find, has_words, is_question, norm, real_entries, row_of
from localtc.ground.menu import stand as _stand
from localtc.sim_api import OwnshipState, RampSpeech
from localtc.sim_api.geo import haversine_nm
from localtc.sim_api.ramp import RAMP_MHZ, on_ramp

log = logging.getLogger(__name__)

SAFETY, ROUTINE, CHATTER = 3, 2, 1  # as the copilot's calls (crew.monitor)
VERBOSITY = {"quiet": SAFETY, "standard": ROUTINE, "chatty": CHATTER}
STERILE_FT = 10000.0
LISTENING_S = 20.0  # after the crew's spoken, an answer needs no "ramp, ..."
SEND_S = 75.0  # a service called, and this long for GSX to show it took (each of its menu steps took 20 s on a flight at Frankfurt)
RETRY_S = 30.0  # called and no sign of it, not even its menu: called once more first
PICKED_S = 240.0  # ... and after its row's been picked: the stairs at Frankfurt took two minutes to show
MENU_STALL_S = 8.0  # GSX's own steps through its menu sometimes stop at the first page: this long there, and the crew pick the row
ONE_CALL_MOVES = ("OperateJetways", "OperateStairs", "Departure")  # the same call undoes these: never called twice
# GSX's own variables say a service is requested long before its Remote API does (de-ice at Geneva: 5 s against 85 s).
GSX_STATE_VARS = {"Boarding": "L:FSDT_GSX_BOARDING_STATE", "Deboarding": "L:FSDT_GSX_DEBOARDING_STATE", "Catering": "L:FSDT_GSX_CATERING_STATE",
                  "Refueling": "L:FSDT_GSX_REFUELING_STATE", "Departure": "L:FSDT_GSX_DEPARTURE_STATE", "DeIce": "L:FSDT_GSX_DEICING_STATE",
                  "Cleaning": "L:FSDT_GSX_CLEANING_STATE"}
GSX_TOOK = (4.0, 5.0)  # requested, performing
# Lines with a condition or a fact in them: a model rewording "parking brake first" said "parking brake set", and "the jetway
# isn't running" said "jetway's down". Said as written.
BAGS_ASKED = re.compile(r"\b(?:how long|when|status|eta|how are|how's|where are)\b.*\b(?:bags?|baggage|luggage|cargo)\b", re.I)
AS_WRITTEN = ("slot", "status", "off", "cleaning_after", "say_again", "brake_for_bridge", "brakes_set_first", "stopped_first", "engines_off_first", "on_stand_first", "fuel_engines",
              "cancel_nothing", "off_nothing", "no_take", "no_gsx", "not_here", "parked_at", "parked_unknown")
OURS_S = 120.0  # GSX's questions this soon after calling a service are about it
CALL_GAP_S = 4.0  # between the crew's own calls
READ_AGAIN_S = 60.0  # one of GSX's questions isn't read out again sooner than this
GATE_AGAIN_S = 60.0
CALL_WAIT_S = 45.0  # a call that couldn't be said this long (ATC talking, the pilot keyed): dropped
FAREWELL_AFTER_S = 45.0  # the goodbye this long after the headset's off: the tug clear and the pin shown first
DOOR_AGAIN_S = (0.0, 120.0, 300.0)
BRAKE_AGAIN_S = 45.0  # "set parking brake" said again after this long, once ("bro chill with the brakes")
ANSWER_LATER_S = 90.0  # an answer given with GSX's menu shut: put in if the question's back within this
PUSH_STILL_S = 8.0  # stopped this long, well back from the stand: the push is done (GSX pauses on the way)
PUSH_DONE_M = 25.0  # ... this far from where it stood at least
FULL_SERVICE = ("GPU", "Cleaning", "Catering", "Refueling", "Water", "Lavatory")
RELAYED = ("Boarding", "Deboarding")
OPERATOR_CHOICE = "gsx choice"
# GSX's questions with an answer that's always right here, recorded at Zurich. The tug's only connected when the push is
# called (and ATC's cleared it); the pilots and crew are on board already, flying it.
SETTLED = (("attach pushback tug", ("no",)), ("deboard crew", ("nobody",)), ("board crew", ("nobody",)))
GOOD_START_ROW = ("good engine start", "good start", "confirm")
# GSX's own words for where the push is (the Departure service's status): the tug on the nose wheel and lifting it, and
# taking itself off again. "Tug connected" came with the tug still driving up, the brake let go too soon, and GSX never
# moved until the pilot set it and let it go once more.
TUG_ON = ("raising nose gear", "nose gear raised", "pushing back", "release parking brake", "release brake")
NOSE_RAISE_S = 20.0  # ... the tug takes about this long to lift it: the brake stays on till it has
TUG_OFF = ("lowering nose gear", "tug backing away", "removing bypass pin", "disconnect")
PUSH_DONE = ("signaling clear", "signalling clear", "leaving")  # GSX's push done: the crew clear, its "safe trip"
NOSE_UP = ("raising nose gear", "nose gear raised")  # GSX's tug on: it asks which way now, in its menu
WAY_OPEN_AGAIN_S = 15.0  # GSX waiting on which way with its menu shut: opened again after this long
WAY_OPENS_MAX = 3
WAY_WAIT_MAX_S = 45.0  # nothing asked this long with the nose gear up: this GSX doesn't ask, the brake's let go
ENGINE_WAIT = ("engine-start confirmation", "engine start confirmation")
PUSH_END_WAIT = ("set parking brake",)  # GSX's push at its end: "waiting for you to set parking brakes"
COMPLETE_PUSH_ROW = ("stop here and complete", "complete pushback", "complete the pushback")
TAXI_NOT_PUSH_KT = 8.0  # faster than a tug pushes, on its own engines: taxiing
RELEASE_AGAIN_S = 25.0  # released before the tug was on, and still nothing: the pilot is told to set it and let it go
CREEPING_KT = 1.5  # GSX's status saying the push is over, this slow is stopped (an A380 crept at 0.7 the whole wait)
ENGINE_OPEN_AGAIN_S = 20.0  # GSX waiting on the good start with its menu shut: opened again after this long
OURS_OPEN_S = 5.0  # a menu page this soon after the crew opened GSX's menu is the crew's
ENGINE_OPENS_MAX = 2  # opened this often for the good start and shown "Interrupt pushback?": left to the pilot
DIRECTIONS = {g.NOSE_LEFT: ("nose left",), g.NOSE_RIGHT: ("nose right",), g.STRAIGHT: ("straight",)}
SAID_DIRECTION = {g.NOSE_LEFT: "nose left, tail right", g.NOSE_RIGHT: "nose right, tail left", g.STRAIGHT: "straight back"}
SIDE = {g.NOSE_LEFT: "right", g.NOSE_RIGHT: "left"}  # the headset's side: the side the tail went, clear of the engines
# What GSX says that the pilot needs to know ("Fuel Truck is in position" and the bills aren't).
PASSED_ON = ("cannot", "can't", "you already", "jetway not close", "no jetway", "not enough")
FUEL_ROW = re.compile(r"(\d{1,3})\s*%")
WHY = {"never_opened": "its menu never came up.", "missing": "that isn't on its menu right now.", "disabled": "it's greyed out on its menu.",
       "no_change": "it didn't react.", "ambiguous": "its menu has more than one like that.",
       "with_push": "GSX takes it away itself when the push starts."}


@dataclass
class RampLink:
    """What the ground crew needs from the rest of LocalTC (``app`` wires it; a test gives its own)."""

    pushback_cleared: Callable[[], bool] = lambda: False  # ATC has cleared the push
    atc_working: Callable[[], bool] = lambda: False  # a controller here who'd clear it (none: no waiting)
    gate: Callable[[], str] = lambda: ""  # the gate ATC gave
    cleared_push_way: Callable[[], str] = lambda: ""  # the way ATC cleared the push: grammar.NOSE_LEFT, NOSE_RIGHT or ""
    airline: Callable[[], str] = lambda: ""  # the flight's airline by name ("Delta"): the handler to ask for
    destination: Callable[[], str] = lambda: ""  # where the flight's going, as a place ("Sint Maarten"): the crew's goodbye
    request_gate: Callable[[str], tuple[bool, str]] = lambda label: (False, "there's no ATC to ask.")
    locale: Callable[[str], str] = lambda airport: ""  # the crew's English, by the airport
    # The cabin crew's or the copilot's turn on boarding and deboarding: ("boarding_start", ...) -> what they say ([]: they'll
    # say it in their own time), or None when there's nobody and the ramp says it itself.
    relay: Callable[[str, float], list[Any] | None] = lambda what, t: None
    # At the de-icing spot the pilot pinned in the EFB, sent there by ATC: de-iced there, and ATC told when it's done.
    deice_due: Callable[[], bool] = lambda: False
    deice_done: Callable[[], None] = lambda: None


DEICE_PAD_TAKE_S = 120.0  # GSX asked to de-ice at the pad and not started by then: the crew's own trucks instead
DEICED_FRESH_S = 20 * 60.0  # de-iced this recently: the pad's de-icing is done already
# Called through GSX's menu rather than its Remote API's trigger when off its stands (``_send_next``).
BY_MENU_OFF_STAND = ("DeIce",)
DEICE_ROW_AGAIN, DEICE_ROW_AGAIN_S = 3, 6.0  # its row picked again this often at most, this long after the last time
DEICE_PAD_OWN_S = 240.0  # the crew's own trucks (GSX can't de-ice there, or there's no GSX): this long


@dataclass
class PadDeice:
    stage: str = "arrived"  # arrived, gsx, own, done
    t: float = 0.0
    seen: bool = False  # GSX's de-icing seen under way


@dataclass
class Push:
    direction: str = ""
    stage: str = "armed"  # armed, called, asked, connecting, pushing, set_brake, start, done
    t: float = 0.0
    told: set[str] = field(default_factory=set)
    brake_said_t: float = 0.0
    release_t: float = 0.0  # when the pilot was told to release the brake
    raise_t: float | None = None  # when GSX started lifting the nose gear
    start: tuple[float, float] | None = None  # where the aircraft stood as the push began
    still_since: float | None = None  # stopped since (a pause in the push isn't its end)
    t_nose: float | None = None  # when GSX had the nose gear up (it asks which way then)


class RampCrew:
    def __init__(self, link: RampLink | None = None, *, verbosity: str = "standard", wait_for_clearance: bool = True,
                 ramp_mhz: float = RAMP_MHZ, seed: int = 0, language: str = "") -> None:
        self.link = link or RampLink()
        self.level = VERBOSITY.get(verbosity, ROUTINE)
        self.wait_for_clearance = wait_for_clearance
        self.ramp_mhz = ramp_mhz
        self.language = language  # [crew] language: what the pilot talks in ("" English)
        self.words = Words(seed, language)
        self.seed = seed
        self.own: OwnshipState | None = None
        self.state = GroundState()
        self.keyed = False
        self.atc_until = 0.0
        self._t = 0.0
        self._engine_open_t = -1e9  # when GSX's menu was last opened for its good-start question
        self._engine_opens_wasted = 0  # opened for it and GSX showed "Interrupt pushback?" instead
        self._spoke_t = -1e9
        self._queue: list[str] = []
        self._sending: tuple[str, float] | None = None
        self._called_again = False
        self._after_brake: list[str] = []  # the jetway, stairs or push asked for before the brake was set
        self._push_way = ""  # the way that push was asked to go
        self._brake_said = False  # the pilot says it's set: an aircraft whose brake can't be read has only their word
        self._brake_read = False  # the sim has shown it set: its reading works, and goes before anyone's word
        self._gsx_vars: dict[str, float] = {}
        self._as_written: set[str] = set()
        self.last_said = ""
        self._ours: dict[str, float] = {}  # the services the pilot asked for, and when
        self._menu_since: float | None = None  # since when GSX's menu has been up
        self._menu_tried = False  # the row picked for the service being called
        self._deice_again, self._deice_row_t = 0, -1e9  # GSX's de-icing row picked again (its page back up), and when
        self._run: MenuRun | None = None
        self._run_after: tuple[str, str] | None = None  # what it was for: (kind, service)
        self._push: Push | None = None
        self._offer: tuple[str, Any] | None = None  # asked the pilot: ("push", direction), ("finish", service)
        self._asking: Menu | None = None  # a question of GSX's read out, waiting for the pilot
        # The pilot's answer to it once GSX had shut its menu: (its title, the words of the row, when), put in as soon as
        # the menu's open again (Montreal's "Yeah" to the de-icing question was "say again?")
        self._answered: tuple[str, tuple[str, ...], float] | None = None
        self._seen_question: Menu | None = None
        self._read_out: dict[str, float] = {}  # GSX's questions read to the pilot, and when
        self._cleaning_waits = False  # the cleaners asked for with passengers still on board: called once they're off
        self._gate_sent: dict[str, float] = {}  # stands GSX has been told of, and when
        self._pad: PadDeice | None = None  # de-icing at the spot the pilot pinned
        self._deiced_t: float | None = None  # GSX's de-icing last done (one done at the pad isn't called again there)
        self._icing = False  # GSX asked about de-icing at the push: icing conditions, the engines started after it
        self._way_open_t = -1e9  # when GSX's menu was last opened for its "which way" question
        self._way_opens = 0
        self._cancelled: set[str] = set()
        self._calls: list[tuple[float, int, str, dict]] = []
        self._call_t = -1e9
        self._door_t: dict[str, float] = {}
        self._doors_told: dict[str, int] = {}  # how many times each was asked for
        self._bye_t: float | None = None  # when the goodbye is due
        self._said_differs = False
        self._gate_told = False
        self._hurried: set[str] = set()  # sped up through GSX's settings: put back when the service is over
        self._hurry_asked: list[str] = []  # the cabin crew asked for it
        self._hurry_quiet: set[str] = set()  # ... and said so to the captain: the ramp says nothing more
        self.turnaround: Any = None  # the turnaround's timeline (turnaround_plan.Turnaround), wired by the app
        self._slot_wait: list[str] = []  # asked for ahead of their slot, or of what they wait on: called when they can come
        self._fuel_wanted = 0  # the fuel asked for, in percent, for when GSX asks
        self._finished: list[str] = []  # done this turnaround (GSX shows "completed" for only a few seconds)
        self._bridge: dict[str, bool] = {}  # the jetway and stairs: on the aircraft or not, as GSX last said (one call moves them either way)

    # ---- who's listening -------------------------------------------------------------------------------------------

    @property
    def tuned(self) -> bool:
        return self.own is not None and on_ramp(self.own.tx_mhz, self.ramp_mhz)

    @property
    def asked(self) -> bool:
        """A question of the crew's waiting on the pilot's yes or no: "push anyway?", or one of GSX's put to them."""
        return self._offer is not None or self._asking is not None

    @property
    def parked(self) -> bool:
        return self.own is not None and self.own.on_ground and self.own.gs_kt < 1.0

    def _speech(self, key: str, t: float, **values: str) -> RampSpeech:
        self._spoke_t = t
        text = self.words.line(key, **values)
        self.last_said = text
        if key in AS_WRITTEN:
            self._as_written.add(text)
        return RampSpeech(t=t, text=text, speaker="Ramp", channel="radio" if self.tuned else "interphone",
                          sex="M" if self.seed % 2 else "F", locale=self.link.locale(self.state.airport),
                          language=self.language if self.words.in_language(key) else "")

    def keeps_its_words(self, text: str) -> bool:
        """Said just as it's written, never in a model's words (``AS_WRITTEN``)."""
        return text in self._as_written

    @property
    def braked(self) -> bool:
        """The parking brake: as the aircraft shows it, or where it has never shown it set, as the pilot says."""
        own = self.own
        if own is not None and own.gs_kt > 1.0:
            return False  # rolling: the brake's off, whatever it reads (the 777's showed "set" through the whole push)
        return own is not None and (own.parking_brake or (self._brake_said and not self._brake_read))

    def read(self, text: str) -> str:
        """The pilot's words as the grammar reads them."""
        return foreign.as_english(text, self.language)

    def _name(self, service: str) -> str:
        return foreign.NAMES.get(self.language, {}).get(service) or SPOKEN.get(service, service.lower())

    def _names(self, names: list[str], *, either: bool = False) -> str:
        """A list said: "catering and fuel", or for a choice ``either`` "nose left or nose right" (it asked "nose left
        and nose right?")."""
        joined = spoken_list(names)
        word = (foreign.OR if either else foreign.AND).get(self.language) or ("or" if either else "")
        return joined.replace(" and ", f" {word} ") if word else joined

    def _said_direction(self, direction: str) -> str:
        terms = foreign.TERMS.get(self.language)
        return terms[(g.NOSE_LEFT, g.NOSE_RIGHT, g.STRAIGHT).index(direction)] if terms else SAID_DIRECTION[direction]

    def _term(self, index: int, english: str) -> str:
        terms = foreign.TERMS.get(self.language)
        return terms[index] if terms else english

    def _why(self, failed: str) -> str:
        return foreign.WHY.get(self.language, {}).get(failed) or WHY.get(failed, "it didn't work.")

    def claims(self, text: str, t: float, to: str = "") -> bool:
        """Whether words on the intercom are for the ground crew: addressed to them, or the answer to what they just said.
        "Ground" alone stays ATC's: "ask ground for the push" is for the copilot."""
        if to == "cabin" or not text.strip():
            return False
        said = self.read(text)
        if g.is_addressed(said):
            return True
        return t - self._spoke_t <= LISTENING_S and (self._offer is not None or self._asking is not None or bool(self._after_brake)) \
            and bool(g.parse(said))

    # ---- the pilot -------------------------------------------------------------------------------------------------

    def heard(self, text: str, t: float) -> list[Any]:
        """The pilot's words (on the ramp's frequency, or claimed on the intercom)."""
        self._t = t
        if self.turnaround is not None and BAGS_ASKED.search(text):
            return [self._speech("status", t, report=self.turnaround.answer("ramp", text))]
        asks = g.parse(self.read(text))
        if asks and self.language and all(a.action == g.REQUEST for a in asks) and foreign.unread(text, self.language):
            # A word left that the ramp couldn't read, beside the services: likely the verb misheard ("Catering,
            # Applichen" for "Catering abbrechen"), so asked again, never the service ordered instead of cancelled.
            log.info("Ramp: %r has %s it couldn't read: asked again", text, foreign.unread(text, self.language))
            asks = ()
        if not asks:
            if (said := self._by_label(text, t)) is not None:
                return said
            return [self._speech("say_again", t)]
        out: list[Any] = []
        for ask in asks:
            out += self.do(ask, t)
        return out

    def do(self, ask: g.Ask, t: float) -> list[Any]:  # noqa: C901 - one reading per kind of call
        a = ask.action
        if a == g.YES or a == g.NO:
            return self._answer(a == g.YES, t, ask.services)
        if a == g.OPTION:
            return self._option(ask.option, t)
        if a == g.BRAKES_SET or a == g.BRAKES_RELEASED or a == g.GOOD_START:
            return self._confirmation(a, t)
        if a == g.STATUS:
            return self._status(ask.services, t)
        if a == g.WHERE:
            return self._where(t)
        if a == g.GATE:
            return self._gate(ask.gate, t) if ask.gate else self._where(t)
        if not self.parked and a in (g.REQUEST, g.FULL, g.PUSH):
            return [self._speech("stopped_first" if a == g.PUSH else "on_stand_first", t)]
        if a == g.LEVEL:
            return self._fuel_level(ask.option, t)
        if a == g.REQUEST:
            if "Refueling" in ask.services and ask.option:
                self._fuel_wanted = ask.option
            return self._request(ask.services, t)
        if a == g.FULL:
            return self._request(FULL_SERVICE, t)
        if a == g.PUSH:
            return self._ask_push(ask.direction, t)
        if a == g.STOP_PUSH:
            return self._stop_push(t)
        if a == g.CANCEL:
            return [line for s in self._named(ask.services) for line in self._cancel(s, t)]
        if a == g.FINISH:
            return [line for s in self._named(ask.services) for line in self._finish(s, t)]
        if a == g.HURRY:
            return [line for s in self._named(ask.services) for line in self._hurry(s, t)]
        if a == g.OFF:
            return [line for s in ask.services for line in self._off(s, t)]
        return [self._speech("say_again", t)]

    def _named(self, named: tuple[str, ...]) -> tuple[str, ...]:
        """The services said, or with none said ("cancel that"), the last one asked for still running."""
        if named:
            return named
        running = [s for s in self._ours if (svc := self.state.services.get(s)) is not None and svc.active]
        return (running[-1],) if running else ()

    def _service(self, service: str) -> Service | None:
        return self.state.services.get(service)

    def _request(self, services: tuple[str, ...], t: float) -> list[Any]:
        out: list[Any] = []
        coming: list[str] = []
        for service in services:
            if service == "Departure":
                out += self._ask_push("", t)
            elif (no := self._refused(service, t)) is not None:
                out.append(no)
                if service in ("OperateJetways", "OperateStairs") and service not in self._after_brake:
                    self._after_brake.append(service)
            elif service in RELAYED:
                out += self._relayed_request(service, t)
                coming += []
            else:
                svc = self._service(service)
                if svc is None:
                    out.append(self._speech("no_gsx" if not self.state.services else "not_here", t, name=self._name(service)))
                elif service == "Cleaning" and self._deboarding() and not svc.active:
                    self._cleaning_waits = True
                    out.append(self._speech("cleaning_after", t))
                elif self._bridge.get(service) is True and service not in self._queue:
                    # On the aircraft: said so ("the jetway is under way already" to a connected one, Montreal).
                    out.append(self._speech("already_on", t, name=self._name(service)))
                elif svc.active or service in self._queue:
                    out.append(self._speech("already", t, name=self._name(service)))
                elif svc.state == "unavailable" or (not svc.can_trigger and svc.state != "completed"):
                    out.append(self._speech("not_here", t, name=self._name(service)))
                elif (why := self._held(service, t)) is not None:
                    out.append(self._speech("slot", t, why=why))
                    if service not in self._slot_wait:
                        self._slot_wait.append(service)
                else:
                    if service in self._slot_wait:
                        self._slot_wait.remove(service)
                    self._queue.append(service)
                    coming.append(self._name(service))
        if coming:
            out.insert(0, self._speech("ack", t, list=self._names(coming)))
        return out

    def _held(self, service: str, t: float, *, ask: bool = True) -> str | None:
        return self.turnaround.hold(service, t, ask=ask) if self.turnaround is not None else None

    def _slots_open(self, t: float) -> list[Any]:
        """A service that had to wait its slot, or for what it depends on, called now it can come."""
        out: list[Any] = []
        for service in list(self._slot_wait):
            if self._held(service, t, ask=False) is None:
                self._slot_wait.remove(service)
                svc = self._service(service)
                if svc is not None and not svc.active and service not in self._queue:
                    self._queue.append(service)
                    out.append(self._speech("ack", t, list=self._name(service)))
        return out

    def _deboarding(self) -> bool:
        svc = self._service("Deboarding")
        return "Deboarding" in self._queue or (svc is not None and svc.active)

    def _refused(self, service: str, t: float) -> RampSpeech | None:
        own = self.own
        if own is None:
            return None
        if service == "Refueling" and own.engine_running:
            return self._speech("fuel_engines", t)
        if service in ("OperateJetways", "OperateStairs") and not self.braked:
            return self._speech("brake_for_bridge", t)
        return None

    def _relayed_request(self, service: str, t: float) -> list[Any]:
        """Boarding and deboarding: the cabin crew's. The ramp starts GSX's side and they tell the captain about it."""
        svc = self._service(service)
        if svc is None:
            return [self._speech("no_gsx" if not self.state.services else "not_here", t, name=self._name(service))]
        if svc.active or service in self._queue:
            return [self._speech("already", t, name=self._name(service))]
        self._queue.append(service)
        said = self.link.relay("boarding_start" if service == "Boarding" else "deboarding_start", t)
        if said is not None:
            return [self._speech("relay_boarding", t), *said]
        return [self._speech("ack", t, list=self._name(service))]

    def called_by_cabin(self, service: str, t: float) -> bool | str:
        """The cabin crew told to start boarding or deboarding: called without a word from the ramp. False: it can't be.
        Ahead of the turnaround's plan, it starts all the same (the captain's call: asked three times at O'Hare before it
        did), and the reason it would have waited is returned for the cabin to mention."""
        svc = self._service(service)
        if not self.parked or svc is None or svc.state == "unavailable":
            return False
        early = self._held(service, t, ask=False)
        if early is not None and self.turnaround is not None:
            self.turnaround.waive(service)
        if service in self._slot_wait:
            self._slot_wait.remove(service)
        if not svc.active and service not in self._queue:
            self._queue.append(service)
        return early if early is not None else True
        if not svc.active and service not in self._queue:
            self._queue.append(service)
        return True

    def hurry_by_cabin(self, service: str, t: float) -> bool:
        """The cabin crew told to speed up boarding or deboarding: the same as asking the ramp. False: it isn't under way."""
        svc = self._service(service)
        if svc is None or not svc.active:
            return False
        self._hurry_asked.append(service)
        self._hurry_quiet.add(service)
        return True

    def ask_for(self, service: str, t: float) -> list[Any]:
        """Someone else asking (the cabin crew told "start boarding", the phone): the same checks as the pilot's voice."""
        self._t = t
        if service == "Departure":
            return self._ask_push("", t)
        return self._request((service,), t) if self.parked else [self._speech("on_stand_first", t)]

    def _status(self, named: tuple[str, ...], t: float) -> list[Any]:
        if self.turnaround is not None and self.turnaround.role == "departure":
            words = " ".join(n.lower() for n in named)  # (a service named: when it'll be done, and why)
            return [self._speech("status", t, report=self.turnaround.answer("ramp", words))]
        services = self.state.services
        if named:
            parts = []
            for s in named:
                svc = services.get(s)
                parts.append(self._said_status(svc, s) if svc is not None else f"{self._name(s)}: {self._term(5, 'not called')}.")
            return [self._speech("status", t, report=" ".join(parts))]
        active = [s for s in services.values() if s.active and not s.waiting]
        waiting = [s for s in services.values() if s.active and s.waiting]
        done = [s for s in self._finished if s in services and not services[s].active]
        if not active and not waiting and not done and not self._queue:
            return [self._speech("status_none", t)]
        parts = [self._said_status(s, s.id) for s in active + waiting]
        if self._queue:
            parts.append(f"{self._term(3, 'Still to call')}: {self._names([self._name(s) for s in self._queue])}.")
        if done:
            parts.append(f"{self._term(4, 'Done')}: {self._names([self._name(s) for s in done])}.")
        return [self._speech("status", t, report=" ".join(parts))]

    def _said_status(self, svc: Service, service: str) -> str:
        name = self._name(service)
        name = name[0].upper() + name[1:]
        first = next((line.strip() for line in svc.status.splitlines() if line.strip()), "")
        if svc.progress and first:
            first = f"{first}, {svc.progress}"
        if svc.state == "completed":
            return f"{name}: {self._term(6, 'done')}."
        if not svc.active:
            return f"{name}: {self._term(5, 'not called')}."
        return f"{name}: {first}." if first else f"{name}: {svc.state}."

    def _cancel(self, service: str, t: float) -> list[Any]:
        svc = self._service(service)
        if service in self._after_brake:
            self._after_brake.remove(service)
            return [self._speech("cancelled", t, name=self._name(service))]
        if service in self._queue:
            self._queue.remove(service)
            return [self._speech("cancelled", t, name=self._name(service))]
        if service == "Departure" and self._push is not None and self._push.stage == "armed":
            self._push = None
            self._push_way = ""
            return [self._speech("cancelled", t, name=self._name(service))]
        if svc is None or not svc.active:
            return [self._speech("cancel_nothing", t, name=self._name(service))]
        self._cancelled.add(service)
        return self._start_run((row_of(service), Want(("abort service", "abort"))), "cancel", service, t)

    def _finish(self, service: str, t: float) -> list[Any]:
        svc = self._service(service)
        if svc is None or not svc.active:
            return [self._speech("cancel_nothing", t, name=self._name(service))]
        self._cancelled.add(service)  # (its own "done" isn't said as well)
        return self._start_run((row_of(service), Want(("complete now",))), "finish", service, t)

    def _hurry(self, service: str, t: float) -> list[Any]:
        svc = self._service(service)
        if svc is None or not svc.active:
            return [self._speech("cancel_nothing", t, name=self._name(service))]
        if service in self._hurried:
            quiet = service in self._hurry_quiet
            self._hurry_quiet.discard(service)
            return [] if quiet else [self._speech("hurrying", t, name=self._name(service))]
        if service in SPEEDS_UP and "settings" in self.state.capabilities:
            return [SpeedUp(service)]  # (``hurried`` says how that went)
        self._offer = ("finish", service)
        return [self._speech("cant_hurry", t, name=self._name(service))]

    def hurried(self, service: str, ok: bool, t: float) -> list[Any]:
        """What came of asking GSX to speed it up (an older GSX, or no such setting: the offer to finish it instead).
        Asked through the cabin crew, who answered the captain already: nothing from the ramp as well ("why did this even
        reach the ramp?")."""
        quiet = service in self._hurry_quiet
        self._hurry_quiet.discard(service)
        if ok:
            self._hurried.add(service)
            return [] if quiet else [self._speech("hurrying", t, name=self._name(service))]
        self._offer = ("finish", service)
        return [self._speech("cant_hurry", t, name=self._name(service))]

    def _hurry_over(self) -> list[Any]:
        """Boarding or deboarding hurried, and over: GSX's setting put back as it was."""
        over = [s for s in self._hurried if (svc := self._service(s)) is None or not svc.active]
        self._hurried.difference_update(over)
        return [SlowDown(s) for s in over]

    def _off(self, service: str, t: float) -> list[Any]:
        svc = self._service(service)
        if service in ("OperateJetways", "OperateStairs"):
            if service in self._queue:
                return [self._speech("already", t, name=self._name(service))]
            if self._bridge.get(service) is False:
                return [self._speech("off_nothing", t, name=self._name(service))]
            self._queue.append(service)  # (the same call moves them either way)
            return [self._speech("off", t, name=self._name(service))]
        if svc is None or not svc.active:
            return [self._speech("off_nothing", t, name=self._name(service))]
        self._cancelled.add(service)
        return self._start_run((Want(("dismiss " + (SPOKEN_ROW.get(service, service.lower())),), service == "GPU" or service in ("Water", "Lavatory")),), "off", service, t)

    def _where(self, t: float) -> list[Any]:
        """Which stand they're on: GSX's word for it, else the gate ATC gave. Never a guess."""
        parked = self.state.parking or self.link.gate()
        return [self._speech("parked_at", t, parked=parked) if parked else self._speech("parked_unknown", t)]

    def _gate(self, label: str, t: float) -> list[Any]:
        ok, why = self.link.request_gate(label)
        out = [self._speech("gate_ok" if ok else "gate_refused", t, why=why)]
        if ok and "gate" not in self.state.capabilities and not self._gate_told:
            self._gate_told = True
            out.append(self._speech("gate_told", t))
        return out

    def _answer(self, yes: bool, t: float, services: tuple[str, ...] = ()) -> list[Any]:
        offer, self._offer = self._offer, None
        if offer is not None:
            if not yes:
                return [self._speech("ok", t)]
            if offer[0] == "push":
                return self._begin_or_arm(offer[1], t)
            if offer[0] == "finish":
                return self._finish(offer[1], t)
        menu = self.state.menu
        if yes and self._asking is not None and menu is not None and self._is_engine_question(menu) \
                and (found := find(menu, GOOD_START_ROW)).index is not None:
            self._asking = None
            return self._picked(menu, found.index, t)
        word = ("yes", "confirm", "ok") if yes else ("no", "cancel", "back")
        if self._asking is not None and menu is not None:
            found = find(menu, word)
            if found.index is not None:
                return self._picked(menu, found.index, t)
        if self._asking is not None and menu is None:
            return self._answer_later(word, t)
        if not yes and services:
            # "No de-icing" with nothing asked: called off, where it was called (else just "okay").
            called = [s for s in services if s in self._queue or s in self._after_brake
                      or ((svc := self._service(s)) is not None and svc.active)]
            if called:
                return [line for s in called for line in self._cancel(s, t)]
        return [self._speech("ok", t)] if not yes else [self._speech("say_again", t)]

    def _option(self, number: int, t: float) -> list[Any]:
        menu = self.state.menu
        if self._asking is not None and menu is None and 1 <= number <= len(real_entries(self._asking)):
            return self._answer_later((real_entries(self._asking)[number - 1][1],), t)
        if self._asking is None or menu is None:
            return [self._speech("say_again", t)]
        real = real_entries(menu)
        if not 1 <= number <= len(real):
            return [self._speech("say_again", t)]
        return self._picked(menu, real[number - 1][0], t)

    def _answer_later(self, words: tuple[str, ...], t: float) -> list[Any]:
        """The question's page shut before the pilot answered: GSX's menu opened again, the answer put in then."""
        asked = self._asking
        self._answered = (asked.title, words, t) if asked is not None else None
        return [Open(), self._speech("ok", t)]

    def _by_label(self, text: str, t: float) -> list[Any] | None:
        """The answer to a question read out, said by name: "Swissport"."""
        menu = self.state.menu
        if self._asking is None or menu is None:
            return None
        said = norm(g.without_address(text))
        hits = [i for i, e in real_entries(menu) if said and (said in norm(e) or norm(e) in said)]
        return self._picked(menu, hits[0], t) if len(hits) == 1 else None

    def _picked(self, menu: Menu, index: int, t: float) -> list[Any]:
        self._asking = None
        self._seen_question = None
        return [Pick(index, menu.entries[index]), self._speech("picked", t, choice=_plain(menu.entries[index]))]

    # ---- the push --------------------------------------------------------------------------------------------------

    def _ask_push(self, direction: str, t: float) -> list[Any]:
        # Nothing said about the way: the way ground cleared it ("tail right"), as the push is picked in GSX.
        direction = direction or self.link.cleared_push_way()
        if self._push is not None:
            if direction and self._asking is not None and (said := self._direction_given(direction, t)):
                return said
            if direction and not self._push.direction:
                self._push.direction = direction
                return [self._speech("direction", t, direction=self._said_direction(direction))]
            if self._push_unseen():
                # Called, and GSX never showed it: called again, through its menu. The crew had said "if nothing turns
                # up, ask me again", and asked twice more it said "we're on the push already" each time (Los Angeles).
                return [self._speech("push_ack", t), *self._push_by_menu(t)]
            return [self._speech("push_under_way", t)]
        svc = self._service("Departure")
        if svc is not None and svc.active:
            return [self._speech("push_under_way", t)]
        own = self.own
        if own is not None:
            if not (own.on_ground and own.gs_kt < 1.0):
                return [self._speech("stopped_first", t)]
            if not self.braked:  # asked for, and it comes when the brake's set (``_once_braked``)
                self._push_way = direction or self._push_way
                if "Departure" not in self._after_brake:
                    self._after_brake.append("Departure")
                return [self._speech("brakes_set_first", t)]
            if own.engine_running:
                return [self._speech("engines_off_first", t)]
        running = [s for s in self.state.services.values() if s.active and s.id not in ("Departure",)]
        if running and self._offer is not None and self._offer[0] == "push":
            # Asked "push anyway?" and the push asked for again ("yes, I'd like to push anyway"): that's the yes. Asked
            # again each time, the GPU kept the push waiting through five answers.
            offer, self._offer = self._offer, None
            return self._begin_or_arm(direction or offer[1], t)
        if running:
            self._offer = ("push", direction)
            return [self._speech("warn_push", t, list=self._names([self._name(s.id) for s in running]))]
        return self._begin_or_arm(direction, t)

    def _begin_or_arm(self, direction: str, t: float) -> list[Any]:
        # Always a word back: "can we get a pushback please?" went a minute unanswered until the tug was on.
        said = [self._speech("direction", t, direction=self._said_direction(direction))] if direction else \
            [self._speech("push_ack", t)]
        self._push = Push(direction=direction, t=t)
        if self.wait_for_clearance and self.link.atc_working() and not self.link.pushback_cleared():
            return [*said, self._speech("armed", t)]
        return [*said, *self._call_push(t)]

    def _call_push(self, t: float) -> list[Any]:
        assert self._push is not None
        self._push.stage = "called"
        self._queue.insert(0, "Departure")
        return []

    def _push_unseen(self) -> bool:
        """The push called, nothing of it in GSX (neither its API nor its own variable), and no call of it on its way."""
        push = self._push
        if push is None or push.stage != "called" or self._run is not None or "Departure" in self._queue:
            return False
        if self._sending is not None and self._sending[0] == "Departure":
            return False
        svc = self._service("Departure")
        return not (svc is not None and (svc.active or svc.state == "completed")) and not self._gsx_took("Departure")

    def _push_by_menu(self, t: float) -> list[Any]:
        """The push through GSX's menu, its own row: GSX took the API's call and did nothing with it."""
        self._sending = ("Departure", t)
        self._called_again = True
        self._menu_tried = True
        self._ours["Departure"] = t
        log.info("Ground crew: the push never showed in GSX: picking its row in the menu")
        return self._start_run((row_of("Departure"),), "call", "Departure", t)

    def _stop_push(self, t: float) -> list[Any]:
        push = self._push
        if push is None or push.stage == "armed":
            self._push = None
            return [self._speech("no_push", t)]
        self._cancelled.add("Departure")
        # "Stopping the push" once GSX has taken it: said first, it was followed by "the tug won't stand down" when GSX's
        # menu had no way to stop it yet (the tug still on its way), and the push went on.
        return self._start_run((row_of("Departure"), Want(("stop", "abort service", "abort"))), "cancel", "Departure", t)

    def _confirmation(self, what: str, t: float) -> list[Any]:
        menu = self.state.menu
        if what == g.GOOD_START and menu is not None and self._is_engine_question(menu):
            found = find(menu, GOOD_START_ROW)
            if found.index is not None:
                return self._picked(menu, found.index, t)
        if what == g.BRAKES_RELEASED:
            self._brake_said = False
        if what == g.BRAKES_SET:
            self._brake_said = True
            if self.own is not None and self._brake_read and not self.own.parking_brake:
                return [self._speech("brakes_set_first", t)]  # the sim's been showing it, and it shows it off
            if not self._after_brake and self._push is None:
                return [self._speech("ok", t)]
        return []  # (what was waiting on it goes by itself; the headset's calls follow the aircraft)

    def _way_first(self, push: Push, status: str, t: float) -> list[Any] | None:
        """The tug on and the nose gear up (a GSX that says so): which way is asked in GSX's menu now, and only shows with
        the menu open. Opened for it (the pilot had to open it themselves at Madrid, the brake already called for);
        None once the way's picked, or this GSX never asks (it's let go then, as before)."""
        if "way" in push.told or not any(w in status for w in NOSE_UP):
            return None
        if push.t_nose is None:
            push.t_nose = t
        if t - push.t_nose >= WAY_WAIT_MAX_S:
            push.told.add("way")
            return None
        if self.state.menu is None and self._run is None and self._way_opens < WAY_OPENS_MAX \
                and t - self._way_open_t >= WAY_OPEN_AGAIN_S:
            self._way_opens += 1
            self._way_open_t = t
            return [Open()]
        return []

    def _start_after_push(self) -> bool:
        """De-iced (or being de-iced): GSX has the engines started once the push is done, not on it (Calgary at -8 °C:
        "cleared to start" came as the push began, and GSX said to start after it)."""
        deice = self._service("DeIce")
        if deice is not None and (deice.active or deice.state == "completed"):
            return True
        # De-iced at the gate earlier (GSX's service has gone back to "available" by the push: Paris got "cleared to
        # start engines" as the push began), or GSX's own words through the push say to wait.
        if self._deiced_t is not None:
            return True
        # GSX asked about de-icing (icing conditions): whatever the answer, it has the engines started after the push
        # ("stand by for engine start due to icing", with "cleared to start engines" said as the push began)
        if self._icing:
            return True
        message = norm(self.state.message)
        return bool(re.search(r"\b(?:do not|don t|dont|not to)\s+start", message)
                    or re.search(r"\bstand ?by for (?:the )?engine start", message))

    def _push_moves(self, t: float) -> list[Any]:
        """The push as it goes: what the aircraft and GSX are doing, the standard words at each point."""
        push, own = self._push, self.own
        if push is None:
            return []
        svc = self._service("Departure")
        out: list[Any] = []
        if push.stage == "armed":
            if self.link.pushback_cleared():
                out.append(self._speech("cleared_push", t))
                out += self._call_push(t)
            return out
        if own is None or svc is None:
            return out
        message = norm(self.state.message)
        status = norm(svc.status)
        if own.engine_running and own.gs_kt > TAXI_NOT_PUSH_KT:
            self._push = None  # taxiing on its own engines: whatever the push was, it's over
            return out
        if any(w in status for w in TUG_OFF):
            push.told.add("tug_off")
        if push.stage in ("called", "asked") and svc.active:
            push.stage = "connecting"
        # The tug on: GSX says so (its status), or an older GSX that says nothing but "performing".
        tug_on = any(w in status for w in TUG_ON) or (svc.state == "performing" and not status)
        if "raising nose gear" in status and push.raise_t is None:
            push.raise_t = t
        if push.stage == "connecting" and "release" not in push.told and tug_on and "release" not in message \
                and (way := self._way_first(push, status, t)) is not None:
            return out + way  # GSX asks which way first, with the nose gear up: "release" waits for the way picked
        lifting = "raising nose gear" in status and push.raise_t is not None and t - push.raise_t < NOSE_RAISE_S
        if push.stage == "connecting" and "release" not in push.told and ("release" in message or tug_on and not lifting):
            push.told.add("release")
            push.release_t = t
            if self.braked:
                out.append(self._speech("release_brakes", t))
        moving = own.gs_kt > 0.5 or "pushing back" in status or (not status and svc.active)
        if push.stage == "connecting" and own.gs_kt > 0.5 and "pushing back" in status:
            push.told.add("release")  # under way: the brake's off, whatever the aircraft shows
        if push.stage == "connecting" and not self.braked and "release" in push.told and moving:
            push.stage = "pushing"
            if "pushing" not in push.told:  # (once: GSX can stop to ask which way, and go on)
                push.told.add("pushing")
                out.append(self._speech("pushing", t))
        elif push.stage == "connecting" and not self.braked and "release" in push.told and "again" not in push.told \
                and t - push.release_t >= RELEASE_AGAIN_S and self.state.menu is None and svc.active \
                and not any(w in status for w in ENGINE_WAIT + PUSH_END_WAIT + TUG_OFF):
            push.told.add("again")  # let go before GSX was ready for it: it waits for the brake to come off again
            out.append(self._speech("release_again", t))
        after = self._start_after_push()
        if push.stage == "pushing":
            if push.start is None:
                push.start = (own.lat, own.lon)
            if own.gs_kt > 0.5:
                push.told.add("moved")
                push.still_since = None
            elif push.still_since is None:
                push.still_since = t
            if "start" not in push.told and own.gs_kt > 0.5 and not after:
                push.told.add("start")
                out.append(self._speech("cleared_start", t))
            elif after and "start" not in push.told and "start_later" not in push.told and own.gs_kt > 0.5:
                push.told.add("start_later")  # (the push began and nothing was said of the engines at all)
                out.append(self._speech("start_later", t))
            moved = "moved" in push.told
            # ("Release parking brake" is GSX's too: it had "Pushback complete" called before the aircraft moved. So had the
            # service showing "available" while GSX waits on which way to go.)
            # (Stopped, for the brake: GSX's words about the brake as it rolled back had "Pushback complete. Set parking
            # brake" said three seconds into the push, in the same breath as "cleared to start engines".)
            # (A pause isn't the end: "Pushback complete" came three seconds into Montreal's push, GSX still pushing,
            # then "set parking brake" every 20 seconds. Well back from the stand and stopped a while, or GSX done.)
            # GSX saying to set it is the end ("do not set the parking brake", its words through the push, isn't).
            set_it = bool(re.search(r"\bset (?:the )?parking brake", message)) and "release" not in message \
                and not re.search(r"\b(?:do not|don't|dont|not)\b", message)
            back = push.start is not None and haversine_nm(own.lat, own.lon, *push.start) * 1852.0 >= PUSH_DONE_M
            stopped_s = t - push.still_since if push.still_since is not None and own.gs_kt < 0.5 else 0.0
            still = stopped_s >= PUSH_STILL_S and (back or stopped_s >= 3 * PUSH_STILL_S)
            set_it = set_it or any(w in status for w in PUSH_END_WAIT)  # GSX's status: "waiting for you to set parking brakes"
            if (set_it and moved and own.gs_kt < 0.5) or svc.state == "completing" \
                    or (moved and not svc.active and still and self.state.menu is None):
                push.stage = "set_brake"
        if push.stage == "set_brake":
            if not self.braked and ("brake" not in push.told
                                    or ("brake_again" not in push.told and t - push.brake_said_t >= BRAKE_AGAIN_S)):
                if "brake" in push.told:
                    push.told.add("brake_again")  # reminded once, then left to the pilot
                out.append(self._speech("brake_again" if "brake" in push.told else "set_brake", t))
                push.told.add("brake")
                push.brake_said_t = t
            elif self.braked:
                push.stage = "start"
                if after and "start" not in push.told:  # de-iced: the engines once the push is done
                    push.told.add("start")
                    out.append(self._speech("cleared_start", t))
        if push.stage == "start" and (not svc.active or svc.state == "completed" or any(w in status for w in PUSH_DONE)
                                      or "safe trip" in message):
            # (Not as the tug starts coming off: "pin's out, safe trip" was said a minute and more before GSX had the
            # tug off, the pin out and the crew clear)
            side = SIDE.get(push.direction)
            out.append(self._speech("disconnecting" if side else "disconnecting_no_side", t, side=side or ""))
            # The tug off and the pin out: the crew's goodbye, the push done ("have a nice trip to Sint Maarten")
            # (a little after: "Watch for my hand signal" and "Enjoy San Diego" came in the same breath)
            self._bye_t = t + FAREWELL_AFTER_S
            self._push = None
        return out

    def _goodbye(self, t: float) -> list[Any]:
        own = self.own
        if self._bye_t is None or own is None:
            return []
        if not own.on_ground or own.gs_kt > 15:
            self._bye_t = None  # on its way already
            return []
        if t < self._bye_t and own.gs_kt < 2.0:
            return []
        self._bye_t = None
        place = self.link.destination()
        return [self._speech("farewell" if place else "farewell_no_place", t, place=place)]

    # ---- GSX's questions -------------------------------------------------------------------------------------------

    def _is_ours(self, t: float) -> bool:
        if self._push is not None or self._sending is not None or self._run is not None:
            return True
        for service, asked_t in self._ours.items():
            svc = self._service(service)
            if t - asked_t <= OURS_S or (svc is not None and svc.active) or self._gsx_took(service):
                return True
        return False

    @staticmethod
    def _is_engine_question(menu: Menu) -> bool:
        return has_words(menu.title, "engine") or any(has_words(e, "good engine start") for e in menu.entries)

    def _question(self, menu: Menu, t: float) -> list[Any]:
        """A page of GSX's that's asking something. Answered when it's known and ours to answer, otherwise read out."""
        if (answered := self._answered) is not None and t - answered[2] <= ANSWER_LATER_S \
                and norm(menu.title) == norm(answered[0]) and (found := find(menu, answered[1])).index is not None:
            self._answered = None
            return self._picked(menu, found.index, t)
        if menu == self._seen_question or not self._is_ours(t):
            return []
        run = self._run
        if run is not None and not run.finished and run._at < len(run.wants) \
                and find(menu, run.wants[run._at].words).index is not None:
            return []  # the row the crew is going for is on it (GSX's "Select Position" page, de-icing off a stand)
        self._seen_question = menu
        if find(menu, ("select from map",)).index is not None:
            # GSX's parking page ("Select Position at CYYC? 1: Select from Map ... 9: Gate N"): never a question for the
            # crew to read out. Up again with the de-icing asked for and not begun: GSX didn't take its row the first
            # time, so that again (Calgary: its nine choices read out at the pad, and the pilot went into GSX for it).
            deice = self._service("DeIce")
            wanted = "DeIce" in self._ours and deice is not None and not deice.active and deice.state != "completed"
            if wanted and self._deice_again < DEICE_ROW_AGAIN and (found := find(menu, row_of("DeIce").words)).index is not None:
                self._seen_question = None
                if t - max(self._ours["DeIce"], self._deice_row_t) < DEICE_ROW_AGAIN_S:
                    return []  # (the row only just taken, the page not down yet)
                self._deice_again, self._deice_row_t = self._deice_again + 1, t
                log.info("Ground crew: GSX's %r page again: its de-icing again", menu.title)
                return [Pick(found.index, menu.entries[found.index])]
            log.info("Ground crew: GSX's %r page: left alone", menu.title)
            return []
        if has_words(menu.title, "interrupt") and self._push_over()                 and (found := find(menu, COMPLETE_PUSH_ROW)).index is not None:
            # The aircraft back and stopped, GSX still on the push (waiting for the brakes or the good start) and asking
            # "Interrupt pushback?": "Stop here and complete pushback" ("that's a perfectly fine option"). Left, the
            # good start was waited on a minute, and the pilot went into GSX for it.
            log.info("Ground crew: %r: %s, the push is over", menu.title, menu.entries[found.index])
            self._seen_question = None
            return [Pick(found.index, menu.entries[found.index])]
        if has_words(menu.title, "interrupt"):
            # "Interrupt pushback?": GSX's page while it's already doing what was asked. It went up and down four times in
            # ten seconds, read out each time, and "yes" would have stopped the push. Never read out. Put away only when the
            # crew opened the menu itself (for the good start); one the pilot opened is theirs: closing it every few
            # seconds kept the pilot from GSX's good-start page at Miami and Fort Lauderdale.
            if t - self._way_open_t <= OURS_OPEN_S:
                if self._push is not None:
                    self._push.told.add("way")  # (GSX isn't asking which way: it's already under way)
                log.info("Ground crew: closing GSX's %r page (opened for which way)", menu.title)
                return [Close()]
            if t - self._engine_open_t <= OURS_OPEN_S:
                self._engine_opens_wasted += 1
                log.info("Ground crew: closing GSX's %r page (opened for the good start)", menu.title)
                return [Close()]
            return []
        if self._is_engine_question(menu) and self.own is not None and self.own.engine_running \
                and (found := find(menu, GOOD_START_ROW)).index is not None:
            # The engines are running and the headset sees them: the good start put in, not asked and waited on (the
            # pilot was left looking for it in GSX).
            self._asking = None
            self._seen_question = None
            return [Pick(found.index, menu.entries[found.index]), self._speech("good_start", t)]
        if (said := self._read_out.get(menu.title)) is not None and t - said < READ_AGAIN_S:
            self._asking = menu  # (the same question again: GSX's menu comes and goes. Still answerable)
            return []
        self._read_out[menu.title] = t
        if has_words(menu.title, "de-icing") or has_words(menu.title, "ice warning"):
            self._icing = True
            # GSX's "Ice warning: do you request the de-icing treatment?" at the push is the pilot's call: answered
            # "No" for them (GSX's own choice) at Calgary at -8 °C, and the pilot had to call de-icing up themselves.
            # Asked, unless it's been done (or is under way) already: then no, a second treatment isn't wanted.
            deice = self._service("DeIce")
            if deice is not None and (deice.active or deice.state == "completed") \
                    and (found := find(menu, ("no",))).index is not None:
                log.info("Ground crew: %r: no, de-iced already", menu.title)
                return [Pick(found.index, menu.entries[found.index])]
            self._asking = menu
            real = real_entries(menu)
            return [self._speech("question", t, title=_plain(menu.title),
                                 choices=", ".join(f"{n}: {_plain(e)}" for n, (_, e) in enumerate(real, 1)))]
        if has_words(menu.title, "invoice"):
            # GSX's bill at the end of the turnaround ("Latest Invoice? 1: Open in browser, 2: Close"): the pilot's to
            # look at in GSX if they like, never read over the radio.
            log.info("Ground crew: GSX's %r page: left alone", menu.title)
            return []
        if has_words(menu.title, "operator"):
            real = [(i, e) for i, e in real_entries(menu) if not (i < len(menu.disabled) and menu.disabled[i])]
            # The airline's own handling by any of its names ("Emirates", the callsign's word, its codes: "UAE", "EK")
            names = {norm(n) for n in self.link.airline().split("|") if n.strip()}
            own = next((i for i, e in real if any(n and (f" {n} " in f" {norm(e)} ") for n in names)), None)
            choice = own if own is not None else next((i for i, e in real if OPERATOR_CHOICE in norm(e)), real[0][0] if real else None)
            log.info("Ground crew: %r for %s: %s (of %s)", menu.title, "/".join(sorted(names)) or "no airline",
                     menu.entries[choice] if choice is not None else "none", ", ".join(e for _, e in real))
            if choice is not None:
                return [Pick(choice, menu.entries[choice])]
        if has_words(menu.title, "refueling level"):
            return self._fuel_question(menu, t)
        if has_words(menu.title, "change parking") and self._asking is None:
            # GSX's parking page: the aircraft isn't parked as far as it knows (asked for the jetway still rolling
            # in at Dubai, its eight choices were read over the radio). The services come once it's parked.
            if (found := find(menu, ("activate services",))).index is not None:
                return [Pick(found.index, menu.entries[found.index])]
            log.info("Ground crew: GSX's %r page: not parked yet, closed", menu.title)
            return [Close(), self._speech("not_parked", t)]
        if has_words(menu.title, "pushback tug") and self._push is not None and self._push.stage != "armed" \
                and (found := find(menu, ("yes",))).index is not None:
            # The push called: the tug's wanted now. "No" to it (right while boarding) left an A350 at Montreal's gate
            # nine minutes, until the pilot pushed through GSX by hand.
            log.info("Ground crew: %r: yes, the push is called", menu.title)
            return [Pick(found.index, menu.entries[found.index])]
        for words, answer in SETTLED:
            if has_words(menu.title, words) and (found := find(menu, answer)).index is not None:
                log.info("Ground crew: %r: %s", menu.title, menu.entries[found.index])
                return [Pick(found.index, menu.entries[found.index])]
        rows = {d: find(menu, words) for d, words in DIRECTIONS.items()}
        if any(f.index is not None for f in rows.values()):
            return self._direction_question(menu, rows, t)
        if (gsx_choice := find(menu, (OPERATOR_CHOICE,))).index is not None:
            log.info("Ground crew: %r: GSX's own choice, %s", menu.title, menu.entries[gsx_choice.index])
            return [Pick(gsx_choice.index, menu.entries[gsx_choice.index])]  # GSX's own recommendation, whatever it's asking
        if self._is_engine_question(menu):
            # Asked, as a headset operator asks: "good engine start?", and put in GSX on the pilot's "yes".
            self._asking = menu
            return [self._speech("confirm_start", t)]
        self._asking = menu
        real = real_entries(menu)
        choices = ", ".join(f"{n}: {_plain(e)}" for n, (_, e) in enumerate(real, 1))
        return [self._speech("question", t, title=_plain(menu.title), choices=choices)]

    @staticmethod
    def _fuel_rows(menu: Menu) -> list[tuple[int, int]]:
        """GSX's fuel levels: (row, percent)."""
        rows = []
        for i, entry in enumerate(menu.entries):
            if m := FUEL_ROW.search(entry):
                rows.append((i, int(m.group(1))))
        return rows

    def _fuel_question(self, menu: Menu, t: float) -> list[Any]:
        """The truck's in position and GSX wants to know how much. It gives up in half a minute and sends the truck away, so
        it's said at once, not held behind other calls. Asked for already: the level at or above it."""
        rows = self._fuel_rows(menu)
        if self._fuel_wanted and rows:
            return self._pick_fuel(menu, rows, self._fuel_wanted, t)
        self._asking = menu
        percents = [p for _, p in rows]
        if not percents:
            return [self._speech("question", t, title=_plain(menu.title), choices=", ".join(_plain(e) for _, e in real_entries(menu)))]
        return [self._speech("fuel_level", t, low=str(min(percents)), high=str(max(percents)))]

    def _pick_fuel(self, menu: Menu, rows: list[tuple[int, int]], wanted: int, t: float) -> list[Any]:
        at_least = [r for r in rows if r[1] >= wanted]
        index, percent = min(at_least, key=lambda r: r[1]) if at_least else max(rows, key=lambda r: r[1])
        self._asking = None
        self._fuel_wanted = 0
        return [Pick(index, menu.entries[index]), self._speech("fuel_loading", t, percent=str(percent))]

    def _fuel_level(self, percent: int, t: float) -> list[Any]:
        """How much fuel, said on its own: for the question that's up, or for when it comes."""
        menu = self.state.menu
        if menu is not None and has_words(menu.title, "refueling level") and (rows := self._fuel_rows(menu)):
            return self._pick_fuel(menu, rows, percent, t)
        self._fuel_wanted = percent
        return [self._speech("fuel_noted", t, percent=str(percent))]

    def _push_over(self) -> bool:
        """Pushed back and stopped, GSX only waiting for the brakes or the good start (its push still "performing")."""
        svc = self._service("Departure")
        if svc is None or self.own is None or self.own.gs_kt > CREEPING_KT:
            return False  # (GSX's own status says it's over: one creeping at 0.7 knots, an A380's, is stopped)
        status = norm(svc.status)
        return any(w in status for w in ENGINE_WAIT + PUSH_END_WAIT)

    def _engines_answer(self, t: float) -> list[Any]:
        """GSX waiting on the good-start question with its menu shut (it asks only once the menu's open): opened, so the
        question comes up and is put to the pilot. Answered by the pilot, or put in once the engines are seen running."""
        menu = self.state.menu
        if menu is not None and self._asking == menu and self._is_engine_question(menu) and self.own is not None \
                and self.own.engine_running and (found := find(menu, GOOD_START_ROW)).index is not None:
            # Asked before they were started, and now they're running: put in, as when they're seen first.
            self._asking = None
            self._seen_question = None
            return [Pick(found.index, menu.entries[found.index]), self._speech("good_start", t)]
        svc = self._service("Departure")
        waits = svc is not None and any(w in norm(svc.status) for w in ENGINE_WAIT)
        if not waits and self._push is not None and self._push.stage in ("connecting", "pushing", "set_brake") \
                or (self.own is not None and self.own.gs_kt > (CREEPING_KT if waits else 0.5)):
            return []  # still being pushed: GSX's menu then is "Interrupt pushback?" (opened twice at Montreal)
        if svc is None or self.state.menu is not None or not any(w in norm(svc.status) for w in ENGINE_WAIT) \
                or t - self._engine_open_t < ENGINE_OPEN_AGAIN_S or self._run is not None:
            return []
        if self._engine_opens_wasted >= ENGINE_OPENS_MAX:
            if self._engine_opens_wasted == ENGINE_OPENS_MAX:
                self._engine_opens_wasted += 1
                return [self._speech("start_in_gsx", t)]  # once: it's the pilot's to put in, in GSX's menu
            return []
        self._engine_open_t = t
        return [Open()]

    def _direction_question(self, menu: Menu, rows: dict, t: float) -> list[Any]:
        push = self._push
        wanted = (push.direction if push is not None else "") or self.link.cleared_push_way()  # "tail left" from ground, and nobody's said otherwise
        if wanted and rows[wanted].index is not None:
            if push is not None:
                push.told.add("way")
            return [Pick(rows[wanted].index, menu.entries[rows[wanted].index])]
        available = [self._said_direction(d).replace("，", ",").split(",")[0] for d, f in rows.items() if f.index is not None]
        self._asking = menu
        if push is not None:
            push.stage = "asked"
        if wanted:
            return [self._speech("no_direction", t, direction=self._said_direction(wanted),
                                 choices=self._names(available, either=True))]
        return [self._speech("ask_direction", t, choices=self._names(available, either=True))]

    def _direction_given(self, direction: str, t: float) -> list[Any]:
        """The pilot's answer to which way: the row picked now, while the question's up."""
        menu = self.state.menu
        if self._push is not None:
            self._push.direction = direction
        if menu is not None and (found := find(menu, DIRECTIONS[direction])).index is not None:
            if self._push is not None:
                self._push.told.add("way")
            self._asking = None
            self._seen_question = None
            return [Pick(found.index, menu.entries[found.index]), self._speech("direction", t, direction=self._said_direction(direction))]
        return []

    # ---- the menu --------------------------------------------------------------------------------------------------

    def _start_run(self, wants: tuple[Want, ...], kind: str, service: str, t: float) -> list[Any]:
        self._run = MenuRun(wants, t, goal=kind)
        self._run_after = (kind, service)
        return self._step_run(t)

    def _step_run(self, t: float) -> list[Any]:
        run = self._run
        if run is None:
            return []
        action = run.step(self.state.menu, t)
        out: list[Any] = [action] if action is not None else []
        if run.finished:
            self._run = None
            kind, service = self._run_after or ("", "")
            name = self._name(service)
            if run.failed:
                if kind == "call":
                    self._sending = None
                    self._ours.pop(service, None)
                self._cancelled.discard(service)
                # The GPU not on GSX's menu to send away (Punta Cana, asked before the push): it goes with the push.
                failed = "with_push" if kind == "off" and service == "GPU" and run.failed == "missing" else run.failed
                out.append(self._speech({"cancel": "cancel_failed", "finish": "finish_failed", "off": "off_failed"}.get(kind, "menu_failed"),
                                        t, name=name, why=self._why(failed)))
            elif kind == "cancel" and service == "Departure":
                out.append(self._speech("stopping", t))  # the push stopped: "Stopping the push. Set parking brake."
            elif kind != "call":  # (a service called: GSX showing it says the rest)
                out.append(self._speech({"cancel": "cancelled", "finish": "finished", "off": "off"}[kind], t, name=name))
        return out

    # ---- what's going on -------------------------------------------------------------------------------------------

    def observe(self, own: OwnshipState) -> None:
        self.own = own
        if not own.on_ground or own.gs_kt > 5.0:
            # Moving (pushed back and taxiing, or flying): no jetway or stairs are on it, whatever GSX said last. At
            # Orlando "the jetway here" got "already sorted, the jetway is working": Las Vegas's, pulled off at the push.
            self._bridge.clear()
        self._brake_read = self._brake_read or own.parking_brake
        if own.gs_kt > 1.0:
            self._brake_said = False  # rolling: whatever was said about it is over

    def observe_vars(self, values: dict[str, float]) -> None:
        """The aircraft's variables, GSX's among them."""
        self._gsx_vars.update(values)

    def _gsx_took(self, service: str) -> bool:
        return self._gsx_vars.get(GSX_STATE_VARS.get(service, ""), 0.0) in GSX_TOOK

    def update(self, state: GroundState, t: float) -> list[Any]:
        """GSX's state changed."""
        self._t = t
        before, self.state = self.state, state
        out: list[Any] = []
        for service, new in state.services.items():
            old = before.services.get(service)
            if service == "GPU" and new.state == "performing" and old is not None and old.state != "performing":  # (already on when we came: not news)
                self._calls.append((t, ROUTINE, "done_GPU", {}))  # (it stays "performing" for as long as it's connected)
            if service in ("OperateJetways", "OperateStairs") and new.status:
                said = norm(new.status)
                self._bridge[service] = not ("undocked" in said or "not docked" in said) if "docked" in said else self._bridge.get(service, None)
            if old is not None and old.active and not new.active and (new.state in ("completed", "available")):
                out += self._done(service, t)
        if state.message != before.message and state.message:
            out += self._message(state.message, t)
        menu = state.menu
        self._menu_since = None if menu is None else (t if before.menu is None else self._menu_since)
        if menu is None:
            self._asking = None
            self._seen_question = None
        elif is_question(menu):
            out += self._question(menu, t)
        return out + self.tick(t)

    def _message(self, text: str, t: float) -> list[Any]:
        low = text.lower()
        if low.startswith("waiting for your action"):
            door = doors_said(text.split(":", 1)[-1].strip())
            told = self._doors_told.get(door, 0)
            # (Said, then again after two minutes and after five more; then it's the pilot's: "open the aft cargo, open fwd
            # cargo door" thirteen times, every two minutes, all through the boarding)
            if told < len(DOOR_AGAIN_S) and t - self._door_t.get(door, -1e9) >= DOOR_AGAIN_S[told]:
                self._door_t[door] = t
                self._doors_told[door] = told + 1
                self._calls.append((t, ROUTINE, "door", {"door": door}))
        elif low.startswith(PASSED_ON):
            return [self._speech("gsx_says", t, message=text)]
        return []

    def _done(self, service: str, t: float) -> list[Any]:
        if service == "DeIce":
            self._deiced_t = t
        if service == "Departure" and self._push is not None and self._push.stage not in ("armed", "called", "start") \
                and ("tug_off" in self._push.told or getattr(self._service("Departure"), "state", "") == "completed"):
            # GSX's push over (the tug gone): followed no further. Left, the push's words came round again as the aircraft
            # taxied ("pushing back", "cleared to start", "set parking brake", "tug's coming off" at the runway crossing).
            self._push = None
        if service in self._cancelled:
            self._cancelled.discard(service)
            return []
        self._ours.pop(service, None)
        if service not in self._finished:
            self._finished.append(service)
        if service == "Deboarding" and self._cleaning_waits:
            self._cleaning_waits = False
            if "Cleaning" not in self._queue:
                self._queue.append("Cleaning")
        if service == "GPU":
            return []  # (said when it connected: this is it going away)
        if service in RELAYED:
            said = self.link.relay("boarding_done" if service == "Boarding" else "deboarding_done", t)
            if said is not None:
                return said
        values = {}
        if service == "Refueling":
            fuel = self.own.fuel_lb if self.own is not None else None
            amount = f"{int(round(fuel, -1)):,}" if fuel else ""
            values["fuel"] = "" if not fuel else foreign.FUEL_ON_BOARD[self.language].format(x=amount) if self.language in foreign.FUEL_ON_BOARD else f", {amount} pounds on board"
        self._calls.append((t, ROUTINE if service != "Departure" else CHATTER, f"done_{service}", values))
        return []

    def _busy(self, t: float) -> bool:
        return self.keyed or t < self.atc_until

    def _sterile(self) -> bool:
        own = self.own
        return own is not None and own.alt_indicated_ft < STERILE_FT and (own.engine_running or not own.on_ground)

    def _due_calls(self, t: float) -> list[Any]:
        """The crew's own calls: by the pilot's verbosity, never over ATC or the pilot, none of the chatter once it's sterile."""
        self._calls = [c for c in self._calls if t - c[0] <= CALL_WAIT_S and c[1] >= self.level]
        if not self._calls or self._busy(t) or t - self._call_t < CALL_GAP_S:
            return []
        queued, level, key, values = self._calls.pop(0)
        if level <= CHATTER and self._sterile():
            return []
        self._call_t = t
        return [self._speech(key, t, **values)]

    def not_sent(self, service: str, code: str, t: float) -> list[Any]:
        """GSX refused the call, or wasn't there to take it."""
        self._sending = None
        self._ours.pop(service, None)
        return [self._speech("no_gsx" if code in ("not_connected", "gsx_not_running") else "no_take", t, name=self._name(service))]

    def tick(self, t: float) -> list[Any]:
        """A moment passing: the next service called, the menu driven, the push followed, the crew's own calls."""
        self._t = t
        out: list[Any] = self._step_run(t)
        out += self._push_moves(t)
        out += self._goodbye(t)
        out += self._engines_answer(t)
        out += self._once_braked(t)
        out += self._slots_open(t)
        out += self._send_next(t)
        asked, self._hurry_asked = self._hurry_asked, []
        for service in asked:
            out += self._hurry(service, t)
        out += self._hurry_over()
        out += self._due_calls(t)
        out += self._gate_to_gsx(t)
        out += self._parked_elsewhere(t)
        out += self._deice_pad(t)
        menu = self.state.menu
        if menu is not None and self._seen_question is None and "DeIce" in self._ours \
                and find(menu, ("select from map",)).index is not None:
            out += self._question(menu, t)  # (still up since its row was picked: that again in a while)
        return out

    def _deice_pad(self, t: float) -> list[Any]:
        """At the de-icing spot the pilot pinned, where ground sent them: GSX's de-icing there once the brake's set
        (the crew's own trucks where GSX can't, or without GSX), then "call ground for taxi", and ATC told it's done."""
        if not self.link.deice_due():
            self._pad = None
            return []
        if self._pad is None:
            if not self.parked:
                return []  # (still rolling in)
            self._pad = PadDeice(t=t)
            if self._deiced_t is not None and t - self._deiced_t <= DEICED_FRESH_S:
                # De-iced here already (the pilot called GSX's de-icing on the pad before ATC saw them there): not
                # called again. It was, and GSX's parking page came up twice ("cmon brother what are we doing").
                log.info("Ground crew: de-iced %.0f s ago: the pad's de-icing is done", t - self._deiced_t)
                return self._deice_pad_done(t)
            if not self.braked:
                return [self._speech("deice_pad_brake", t)]
        pad = self._pad
        if pad.stage == "arrived":
            if not self.braked:
                return []
            svc = self._service("DeIce")
            if svc is not None and svc.can_trigger and not svc.active and svc.state != "unavailable":
                if "DeIce" not in self._queue:
                    self._queue.append("DeIce")
                pad.stage, pad.t = "gsx", t
                log.info("Ground crew: de-icing at the pinned spot, by GSX")
                return [self._speech("deice_pad_start", t)]
            pad.stage, pad.t = "own", t
            log.info("Ground crew: de-icing at the pinned spot by the crew's own trucks (GSX's: %s)",
                     "none" if svc is None else svc.state)
            return [self._speech("deice_pad_own", t)]
        if pad.stage == "gsx":
            svc = self._service("DeIce")
            pad.seen = pad.seen or (svc is not None and svc.active) or self._gsx_took("DeIce")
            if pad.seen and svc is not None and not svc.active and svc.state == "completed":
                return self._deice_pad_done(t)
            if not pad.seen and t - pad.t > DEICE_PAD_TAKE_S:
                pad.stage, pad.t = "own", t
                log.info("Ground crew: GSX never started its de-icing at the pinned spot: the crew's own trucks instead")
                return [self._speech("deice_pad_own", t)]
            return []
        if pad.stage == "own" and t - pad.t >= DEICE_PAD_OWN_S:
            return self._deice_pad_done(t)
        return []

    def _deice_pad_done(self, t: float) -> list[Any]:
        assert self._pad is not None
        self._pad.stage = "done"
        self.link.deice_done()
        return [self._speech("deice_pad_done", t)]

    def _gate_to_gsx(self, t: float) -> list[Any]:
        """The gate ground gave, as GSX's parking too, so its services go there. Only where GSX says it can (``gate``, newer
        versions), once on the ground at the airport; tried again now and then, its airport data may not be loaded yet."""
        gate = self.link.gate()
        own = self.own
        if not gate or "gate" not in self.state.capabilities or own is None or not own.on_ground or self.parked:
            return []
        if _stand(gate) == _stand(self.state.parking) or t - self._gate_sent.get(gate, -1e9) < GATE_AGAIN_S:
            return []
        self._gate_sent[gate] = t
        return [SelectGate(gate)]

    def _once_braked(self, t: float) -> list[Any]:
        """The jetway, stairs or push waiting on the brake: they come when it's set, as the crew said. Rolling away calls it off."""
        own = self.own
        if not self._after_brake or own is None:
            return []
        if not self.parked:
            self._after_brake.clear()
            self._push_way = ""
            return []
        if not self.braked:
            return []
        waiting, self._after_brake = self._after_brake, []
        out = self._request(tuple(s for s in waiting if s != "Departure"), t)
        if "Departure" in waiting:
            way, self._push_way = self._push_way, ""
            out += self._ask_push(way, t)
        return out

    def _send_next(self, t: float) -> list[Any]:
        if self._sending is not None:
            service, sent = self._sending
            svc = self._service(service)
            if (svc is not None and (svc.active or svc.state == "completed")) or self._gsx_took(service):
                self._sending = None
            elif self.state.menu is not None and is_question(self.state.menu):
                self._sending = (service, t)  # (answering GSX's questions about it: not stuck)
            elif self._run is not None:
                self._sending = (service, t)  # (on its way through the menu: its time starts when that's over)
                return []
            elif not self._menu_tried and self.state.menu is not None and self._menu_since is not None \
                    and t - max(self._menu_since, sent) >= MENU_STALL_S:
                self._menu_tried = True
                self._sending = (service, t)
                log.info("Ground crew: GSX stopped at %r with %s called: picking its row", self.state.menu.title, service)
                return self._start_run((row_of(service),), "call", service, t)
            elif self.state.menu is None and not self._called_again and t - sent >= RETRY_S and service not in ONE_CALL_MOVES:
                self._called_again = True
                self._sending = (service, t)
                log.info("Ground crew: %s not taken yet, calling it again", service)
                return [Send(service)]
            elif service == "Departure" and self.state.menu is None and not self._menu_tried and t - sent >= RETRY_S \
                    and (svc is None or svc.state == "available"):
                # A push GSX hasn't shown at all, by its API or its own variable: a second call can't undo it, there's
                # nothing to undo. Its row in the menu instead (the API's call was taken and nothing came of it).
                return self._push_by_menu(t)
            elif t - sent >= (PICKED_S if self._menu_tried else SEND_S):
                self._sending = None
                self._ours.pop(service, None)
                out: list[Any] = [Close()] if self.state.menu is not None else []
                if service == "Cleaning" and self._deboarding():  # GSX only cleans an empty aircraft, and says nothing about it
                    self._cleaning_waits = True
                    return [*out, self._speech("cleaning_after", t)]
                return [*out, self._speech("no_take", t, name=self._name(service))]
            else:
                return []
        if self._run is not None or not self._queue or (self.state.menu is not None and is_question(self.state.menu)):
            return []
        service = self._queue.pop(0)
        self._sending = (service, t)
        self._called_again = False
        self._menu_tried = False
        self._deice_again = 0 if service == "DeIce" else self._deice_again
        self._ours[service] = t
        # (At the pinned pad it's off a stand whatever GSX says: Helsinki's still said "Gate S 45" at the pad, its own
        # call took the page's wrong row and the pilot was read "All Ramp positions? 1: Ramp Mil Combat")
        if service in BY_MENU_OFF_STAND and (not self.state.parking or self._pad is not None):
            # Off GSX's stands (the de-icing pad): GSX's own call picks its menu's eighth row whatever page is up, and
            # on its "Select Position" page that was "Gate W", its ramp's gates read out twice at Montreal. The row
            # itself instead: "Request De-icing service here".
            log.info("Ground crew: %s through GSX's menu (not on one of its stands)", service)
            self._menu_tried = True
            return self._start_run((row_of(service),), "call", service, t)
        return [Send(service)]

    def _parked_elsewhere(self, t: float) -> list[Any]:
        """On a stand that isn't the one ATC gave: where the aircraft is, is where the services go."""
        gate, parked = self.link.gate(), self.state.parking
        if self._said_differs or not gate or not parked or not self.parked or self.own is None or self.own.engine_running:
            return []
        if _stand(gate) != _stand(parked):
            self._said_differs = True
            self._calls.append((t, ROUTINE, "gate_differs", {"parked": parked, "gate": gate}))
        return []


@dataclass(frozen=True)
class Send:
    """Call this service."""

    service: str


@dataclass(frozen=True)
class SpeedUp:
    """Hurry this service, through GSX's settings."""

    service: str


@dataclass(frozen=True)
class SlowDown:
    """Put back the setting that hurried it."""

    service: str


@dataclass(frozen=True)
class SelectGate:
    """Tell GSX which stand this is."""

    gate: str


DOOR_WORDS = {"fwd": "forward", "acft": "aircraft"}


def doors_said(asked: str) -> str:
    """GSX's doors as someone would say them: "open Forward Service" is "open the forward service door", and "open Aft
    Cargo, open Fwd Cargo" "open the aft cargo and forward cargo doors"."""
    parts = [re.match(r"(?i)(open|close)\s+(.+)$", p.strip()) for p in asked.split(",")]
    if not parts or any(p is None for p in parts) or len({p.group(1).lower() for p in parts}) != 1:
        return asked
    names = [" ".join(DOOR_WORDS.get(w.lower(), w.lower() if w.isalpha() and len(w) > 2 else w) for w in p.group(2).split())
             for p in parts]  # (R4 stays R4)
    verb, last = parts[0].group(1).lower(), names[-1]
    if len(names) == 1:
        return f"{verb} the {last}{'' if 'door' in last else ' door'}"
    names = [re.sub(r"\s*\bdoors?$", "", n) for n in names]
    return f"{verb} the {', '.join(names[:-1])} and {names[-1]} doors"


def _plain(entry: str) -> str:
    """A menu row as said aloud: without GSX's marks."""
    return " ".join(entry.replace("[GSX choice]", "").replace("▶", "").replace("↑", "").split()).rstrip("?. ")


SPOKEN_ROW = {"GPU": "ground power", "Water": "water", "Lavatory": "lavatory", "Catering": "catering", "Refueling": "refueling",
              "Cleaning": "cleaning", "DeIce": "deice"}

__all__ = ["Close", "Open", "Pick", "RampCrew", "RampLink", "Send"]
