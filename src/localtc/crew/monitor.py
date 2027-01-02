"""The copilot speaks first: callouts, reminders, relays and checks from the sim's state and from what ATC says.

Every call has a trigger (a threshold in the sim, an ATC instruction, a timer or a checklist), a key it's said once
under (or again only after its cooldown), and a priority:

- **safety** (``SAFETY``): said at once, over anything: config on the roll, a runway ahead without a clearance, gear not
  down at 1,000 feet, not cleared to land, stall and overspeed, an engine failure.
- **routine** (``ROUTINE``): the standard callouts, the relays and the reminders; queued, and said when the frequency is
  quiet (never over ATC or the pilot), a few seconds apart.
- **chatter** (``CHATTER``): the status updates and the small talk; dropped when there's anything else to say, and below
  10,000 feet (the sterile cockpit).

``[crew] verbosity`` picks how much is said: "quiet" (safety only), "standard" (callouts, relays and reminders) or
"chatty" (everything). The speeds come from the aircraft: SimBrief's V-speeds when the plan has them, else the sim's
design speeds; the flap and gear limits from the aircraft's profile.

The copilot works its own side of the cockpit (``[crew] hands = "pm"``): the radios in standby on a handoff, the
transponder code, the altimeter at the transition, the gear on positive rate and the flaps on schedule after
takeoff, the selected altitude and heading as cleared, the flaps up after landing. The captain's side (parking brake,
engines, thrust, the speedbrake lever, the autopilot, the exterior lights, the flaps for takeoff and landing) it never
touches: it notices when something there is missed and says so in a word ("Spoilers, your side."); asked to, it says
"Your side." (crew.actions PILOT_SIDE). With ``hands = "calls"`` it touches nothing at all and only says.

Pure, like the rest of the copilot: ``observe`` every event, ``due(t)`` for what to say now.
"""

import json
import random
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from localtc.atc_core import region as regions
from localtc.atc_core.airport.approaches import MINIMA
from localtc.atc_core.facilities import channel_khz
from localtc.atc_core.phraseology import speech
from localtc.config import PlanPerf
from localtc.crew import checklist_run as run
from localtc.crew import personalities
from localtc.crew.checklist_db import Checklist, ChecklistSet
from localtc.crew.checklist_run import Progress
from localtc.crew.actions import Cockpit
from localtc.crew.answers import LB_PER_KG, Picture, _hm
from localtc.crew.commands import Command
from localtc.crew.turnaround import DAY_S, from_clock_s, off_block_in
from localtc.crew.watches import WatchMixin
from localtc.sim_api import (
    AircraftIdentity,
    AircraftSystems,
    AircraftVars,
    ArrivalData,
    AtcAlert,
    AtcTransmission,
    ChecklistState,
    FlightArrived,
    IntercomPressed,
    IntercomReleased,
    OwnshipState,
    PhaseChanged,
    PttPressed,
    PttReleased,
    ReadbackEvaluated,
    Transcript,
)
from localtc.sim_api.geo import haversine_nm

SAFETY, ROUTINE, CHATTER = 3, 2, 1
ONLINE_ALERT = re.compile(r"^(\S+) connection for this airspace: (\S+), set ([\d.]+) on COM1")  # atc_core's "online" alert
VERBOSITY = {"quiet": SAFETY, "standard": ROUTINE, "chatty": CHATTER}
JOINED_PHASES = ("DEPARTURE", "CRUISE", "ARRIVAL", "APPROACH", "LANDING", "TAXI_IN")  # LocalTC started in these: joined in flight
BEACON_STEADY_S = 10.0  # the beacon on this long: on (not the sim's every-light-on first reading as a flight loads)
GAP_S = 8.0  # between two of the copilot's own routine calls: a person, not a feed
ROLLING_S = 3.0  # moving for this long: moving
QUIET_AFTER_RADIO_S = 6.0  # routine calls wait this long after anything said on the radio
GREETING_AFTER_S = 20.0  # the copilot settles in before it says hello
ATIS_RUNWAY_ONLY = True  # a new ATIS letter is news only when the runway, approach or setting changed
EXPIRES_S = {SAFETY: 8.0, ROUTINE: 25.0, CHATTER: 15.0}  # not said by then: too late to be worth it
SPEECH_S_PER_CHAR = 0.065  # how long ATC's words take; the frequency is busy meanwhile
AFTER_ATC_S = 1.5  # and a moment after, for the readback to start
ATC_VOICE_S = 2.5  # ATC's words are made into speech first (two or three seconds): heard only then
ATC_SET_AFTER_S = ATC_VOICE_S + 2.0  # a setting ATC gave is made once it's been heard, never as ATC starts talking
READBACK_GRACE_S = 7.0  # an instruction that wants a readback: the pilot's turn first
STERILE_FT = 10000.0
ENGINE_OUT_S = 4.0  # an engine fewer for this long in the air is a failure (a second's reading isn't)
SLEW_GS_KT = 900.0
SLEWED_S = 12.0  # after it's let go: the speeds settle
# This far past the top of descent (LocalTC's own reckoning, which can be ahead of the aircraft's FMS) and still level:
# said; and this far, started down for the pilot ("a bit more leniency since we need to wait for that TOD to descend
# properly": it was pushed two minutes past)
TOD_PAST_MIN = 3.0
TOD_PUSH_MIN = 6.0
TOD_PAST_EVERY_S = 120.0  # ... and again
TOD_PUSHES = 2  # the knob pushed this often, and still level: it isn't answering, said once and left to the captain
RESUMED_QUIET_S = 60.0  # the sim loaded the flight again: its instruments settle this long before they're gone by
LONG_CRUISE_MIN = 40.0  # a cruise this long before the descent: time for a chatty copilot's offer
MOMENT_S = 4.0  # a callout of the moment ("seventy knots", "minimums"): said within this, over the radio if need
# be, or not at all (38 seconds late behind a go-around call, "seventy knots" was worse than nothing)
HANDS_WAIT_S = 300.0  # a call that sets something waits this much longer for its turn than one that only talks
STATUS_EVERY_S = 1800.0
GEAR_UP_WAIT_S = 1.0  # positive rate, then "gear up" (and the gear up) straight after
FLAP_STEP_WAIT_S = 6.0
RETRACT_MARGIN_KT = 15.0  # a notch up this far below the current detent's placard speed
RETRACT_MIN_AGL = 1000.0
APPROACH_CHECKLIST_AGL_FT = 2000.0  # the approach checklist offered with the approach begun, while there's time
# An altimeter setting in ATC's words: "altimeter 29.99" / "altimeter two niner niner niner" is in the display text
# as figures; "QNH 1013".
ALTIMETER_SAID = re.compile(r"\baltimeter (\d{2})\.?(\d{2})\b|\bQNH (\d{3,4})\b", re.IGNORECASE)
HANDOFF_LATE_S = 180.0  # not on the new frequency this long after a handoff: said (after a minute, it nagged)
READBACK_LATE_S = 18.0
TAXI_SPEED_MARGIN_KT = 5.0  # a knot or two over the taxi limit isn't worth a word
TAXI_SPEED_REAL_KT = 60.0  # faster than this off a runway is the aircraft being moved (GSX, a slew), not the taxi
TAXI_RUNWAY_M = 60.0  # this close to a runway's edge, closing on it: hold short
TOD_WARN_MIN = 10.0
ATIS_QNH_NEWS_INHG = 0.028  # an altimeter changed by a hectopascal: worth a word (a hundredth of an inch isn't)
FUEL_WINDOW_S = 900.0  # the cruise burn: fuel used over this long
FUEL_MIN_SPAN_S = 300.0  # ... at least this much of it
FINAL_RESERVE_H = 0.5  # 30 minutes, where the plan gives none
APPROACH_ALLOWANCE_H = 0.15  # the approach and a little more beyond the straight line, at half the cruise burn
DESCENT_BURN = 0.4  # the descent's burn, of the cruise one
FUEL_PLAN_MARGIN_LB = 1100.0  # a projection this far (or 15 percent) under the plan's landing fuel is worth a word
FUEL_MATCH_LB = 1100.0  # on board against the plan's block: this close (or 3 percent) matches
FUEL_STEADY_S = 20.0  # the fuel unchanged this long after engine start: loaded, and checked against the block
FUEL_LAST_H = 1.0  # the projections to landing only this close to the destination: a long way out they're guesses
# ... unless the shortfall is past any guess: short by more than this share of the fuel still to burn (an A380 that
# left Seattle without the fuel for Dubai heard of it with 10,000 pounds left, an hour from running dry)
FUEL_FAR_DOUBT = 0.08
# Each hour still to fly, the projection is that much more doubtful: the burn falls as the fuel goes (some 3% an hour on
# a long haul), so the early cruise's burn carried over eleven hours had an A350 out of Montreal "landing with 0".
FUEL_DOUBT_PER_H = 0.03
STALL_BELIEF = 1.15  # the sim's stall warning taken for one below this many times the design stall speed
SPEED_AGAIN_S = 45.0  # a flap or gear overspeed said again this often while it lasts
ALTITUDE_DEV_MOST = 3  # "Altitude!" for one cleared altitude, at most
LEVEL_BELOW_S = 120.0  # cleared higher (or lower) and still level this long: said
PUSH_BRAKE_S = 150.0  # cleared to push and the parking brake still set this long: a word
# The transition: seen this far below it (or above the level), then this far past it, climbing (or descending).
TRANSITION_BAND_FT, TRANSITION_PAST_FT = 300.0, 100.0
SPEED_TREND_S = 10.0  # the speed's trend is taken over this long ...
SPEED_GRACE_S = 60.0  # ... and an assigned speed not yet reached is reminded only after this long off it
DECLINE_QUIET_S = 900.0  # "later", "not now": the copilot's own suggestions wait this long
# What the pilot asked for (a checklist, its items): said however quiet the copilot's been told to be.
ASKED = ("run:", "checklist:", "nochecklist")
# The copilot's suggestions (not callouts, not warnings): what "later" quiets.
CLEAR_OF_RUNWAY_M = 45.0  # this far past the runway's edge is clear of it (the hold line, and the tail with it)
# The standard callouts ([crew] callouts): the takeoff's, the climb's and descent's, the approach's and the rollout's.
CALLOUTS = ("speed_check", "v1", "rotate", "positive_rate", "gear_up", "10k_climb", "10k_descent", "transition_climb",
            "transition_descent", "spoilers:", "rollout:", "1000:", "100_above:", "minimums:", "loc_alive:", "gs_alive:",
            "lined_up:", "flaps_retract:", "flaps_ext:", "gear_prompt:", "set_alt:", "set_hdg:", "atc_altimeter:")
# What the copilot says first that isn't a callout, a checklist or a warning ([crew] talks_first): the greeting,
# reminders, what it's heard and relays, offers and small talk. Off: it answers, and does what's asked.
AIRSPACE_ALERTS = ("class_b_entry", "vfr_zone_entry", "vfr_zone_ahead", "vfr_class_a")
VFR_LEVEL_AGL_FT = 3000  # above this in level flight, VFR flies its direction's altitude: odd or even thousands, plus 500
VFR_LEVEL_HELD_S = 60.0  # ... once it's been level this long
VFR_LEVEL_SLACK_FT = 200
PROMPTS = ("clearance_prompt", "brief", "prompt:", "flaps_for_takeoff", "tod_soon", "step:", "divert:",
           "app_mode", "lights:", "push_brake", "seatbelt", "turb:belts")


CLEARANCE_DUE_S = 20 * 60  # this long before off-block with no clearance: said
DOORS_DUE_S = 5 * 60  # this long before off-block: said
LATE_CALLS = ((60, "An hour"), (30, "Half an hour"), (15, "Fifteen minutes"), (5, "Five minutes"))  # how late: said, once each


@dataclass
class Call:
    key: str
    text: str
    priority: int
    t: float
    spoken: str = ""
    commands: tuple[Command, ...] = ()  # the copilot's own hands: done with the words
    urgent: bool = False  # said even over the frequency (the end of the flight, before it stops)
    radio: str = ""  # then said on the radio by the copilot (asking ATC for a step climb, a diversion)
    before_readback: bool = False  # ATC's instruction repeated: in the moment before the readback, or not at all
    valid: Callable[[], bool] | None = None  # still worth saying when its turn comes (None: always)
    moment: bool = False  # a callout of the moment: at once, even over the frequency, or not at all

    @property
    def expires(self) -> float:
        if self.moment:
            return self.t + MOMENT_S
        # One that sets something (an altitude ATC gave) is done however long the radio is busy: expired behind a
        # busy centre's other traffic, FL330 was never set.
        hands = HANDS_WAIT_S if self.commands else 0.0
        return self.t + EXPIRES_S[self.priority] + (30.0 if self.priority == ROUTINE else 0.0) + hands


@dataclass
class Offer:
    """A question the copilot asked ("Before takeoff checklist?"): a "yes" within ``until`` does it."""

    kind: str  # checklist, brief, squawk
    value: str
    until: float


@dataclass
class _Run:
    name: str
    index: int
    since: float


INSIST = re.compile(r"\b(?:they are|they're|it is|it's|is armed|are armed|checked|confirmed|continue|carry on|move on|"
                    r"go on|it's fine|they're fine)\b")
CHALLENGE_REPEAT_S = 20.0  # no answer: the item asked again
CHALLENGE_DROP_S = 90.0  # no answer still: the checklist waits until it's asked for again


@dataclass
class _Flight:
    """What the copilot remembers of this flight."""

    said: dict[str, float] = field(default_factory=dict)
    engine_out: tuple[float, int] | None = None  # (when, how many were running) an engine went out in the air, unconfirmed
    briefed: set[str] = field(default_factory=set)
    checklists: set[str] = field(default_factory=set)
    takeoff_t: float | None = None
    takeoff_fuel_lb: float | None = None
    landing_t: float | None = None
    landing_fpm: float | None = None
    touchdown_t: float | None = None
    positive_rate_t: float | None = None
    readbacks: int = 0
    readbacks_right: int = 0
    approaches: int = 0
    max_engines: int = 0


class Monitor(WatchMixin):
    def __init__(self, picture: Picture, *, verbosity: str = "standard", hands: str = "pm",
                 perf: PlanPerf | None = None, plan_source: str = "", radio_mode=lambda: "off", seed: int = 0,
                 alternate: str = "", repeat_atc: bool = False) -> None:
        self.p = picture
        self.verbosity = verbosity if verbosity in VERBOSITY else "standard"
        self.hands_setting = hands == "pm"
        self.hands_dead = False  # the aircraft ignored the copilot's switches: calls only, for the rest of the flight
        self.declined_t = -1e9  # the pilot said "later" to a suggestion
        self.hushed_t = -1e9  # ... or "shut up", "chill out": nothing but safety calls for a while
        self.ias_history: list[tuple[float, float]] = []  # (t, IAS) over the last SPEED_TREND_S
        self.perf = perf or PlanPerf()
        self._slewed_t = -math.inf
        self._resumed_t = math.inf  # the sim loaded the flight again then, and it carries on
        self._tod_pushes = 0  # the descent started for the captain, and it didn't start
        self.to_tod_min: float | None = None  # minutes to the top of descent, in the cruise
        self.vars: dict[str, float] = {}  # the sim's values watched for the cabin (GSX's boarding)
        self.plan_source = plan_source
        self.radio_mode = radio_mode  # the radio copilot's mode: "off", "assist" or "full"
        self.rng = random.Random(seed)
        self.personality = personalities.NEUTRAL  # who's in the right seat (crew.personalities; the PM sets it)
        self.last_radio_source = ""  # who spoke last on the radio from this aircraft: the pilot, or "copilot"
        self.f = _Flight()
        self.queue: list[Call] = []
        self.offer: Offer | None = None
        self.which_asked_t = -1e9  # when it last asked "Which checklist?": the next words naming one are the answer
        self.run: _Run | None = None
        self.phase: str | None = None
        self.prev: OwnshipState | None = None
        self.prev_sys: AircraftSystems | None = None
        self.title = ""
        self.busy_until = 0.0
        self.ptt_down = False
        self.last_said = -1e9
        self.first_t: float | None = None
        self.last_atc_t = -1e9
        self.pilot_since_atc = True
        self.last_pilot_radio_t = -1e9
        self._fuel_samples: list[tuple[float, float]] = []
        self.fuel_check_from: float | None = None  # the engines started: the fuel against the block, once it's steady
        self._fuel_recent: list[tuple[float, float]] = []
        self.cleared_alt_t = 0.0  # when the cleared altitude was last given
        self.atis_said: dict[str, tuple] = {}  # airport: (runway, approach, setting) last told
        self.book: ChecklistSet | None = None  # the aircraft's checklists (None: it has none)
        self.progress: Progress | None = None  # the checklist being read
        self._rolling_since: float | None = None
        self.paused_progress: Progress | None = None  # one put on hold, to resume
        self.minimums_ft: int | None = None  # the captain's minimum, above the touchdown zone
        self._prev_above: float | None = None
        self.checklist_mode = "challenge"  # challenge, read, auto ([crew] checklist_mode)
        self.checklist_setting = "offer"  # offer, run, off ([crew] checklists)
        self.callouts = True  # [crew] callouts: the standard callouts
        self.talks_first = True  # [crew] talks_first: the copilot's own words (not callouts, checklists or warnings)
        self.answering = False  # (set while it answers the pilot: an answer is never held back)
        self.checklist_events: list = []  # ChecklistState, for the app and the replay
        self.handoff: tuple[float, Any] | None = None  # (when, the facility ATC sent the flight to)
        self._online_told_to: tuple[float, str] | None = None  # (when, the LocalTC station) said off an online network
        self.cleared_alt: int | None = None
        self.cleared_heading: tuple[int, float] | None = None
        self.captured: int | None = None  # the cleared altitude once the aircraft got there
        self.off_since: float | None = None
        self.level_t: float | None = None  # level (under 300 fpm up or down) since
        self.heading_off_since: float | None = None
        self.speed_high_since: float | None = None
        self.taxi_runway_d: dict[str, float] = {}
        self.commanded: dict[str, float] = {}  # what the pilot asked for, and when
        self.flap_step_t = -1e9
        self.atis_seen: dict[str, str] = {}
        self.atis_runway: dict[str, str] = {}  # the runway last told of an airport's ATIS
        self._init_watches(alternate, repeat_atc)

    # --- in ----------------------------------------------------------------------------------------------------

    @property
    def hands(self) -> bool:
        """The copilot works its own side: as set, in an aircraft whose switches it can reach."""
        return self.hands_setting and self.c.profile.hands and not self.hands_dead

    def hushed(self, t: float) -> None:
        """The pilot told the copilot to be quiet ("shut up", "chill out, man"): its reminders and callouts wait, and
        only safety calls are said, for ``DECLINE_QUIET_S``. "Speed, we're assigned 180" came three times, "missed the
        280 knots at ARYEL" right after "shut up"."""
        self.declined(t)
        self.hushed_t = t
        self.queue = [q for q in self.queue if q.priority >= SAFETY]

    def declined(self, t: float) -> None:
        """The pilot said "later" / "not now" / "quiet": the copilot's suggestions wait (callouts and warnings don't)."""
        self.declined_t = t
        self.queue = [q for q in self.queue if not q.key.startswith(PROMPTS)]
        self.offer = None

    @property
    def c(self) -> Cockpit:
        return self.p.cockpit

    @property
    def engine(self) -> Any:
        return self.p.engine

    def pilot_said(self, cmd: Command, t: float) -> None:
        """A command the pilot gave on the intercom: what the copilot shouldn't then do or call unasked."""
        self.commanded[f"{cmd.action}:{cmd.value}"] = t
        self.commanded[cmd.action] = t

    def observe(self, ev: Any) -> None:
        t = ev.t
        if self.first_t is None:
            self.first_t = t
        if isinstance(ev, AtcTransmission):
            self.busy_until = max(self.busy_until, t + ATC_VOICE_S + len(ev.spoken or ev.text) * SPEECH_S_PER_CHAR
                                  + AFTER_ATC_S)
            self.last_atc_t = t
            self.pilot_since_atc = False
            self._on_atc(ev)
            self._watch_atc(ev)
        elif isinstance(ev, PttPressed | IntercomPressed):
            self.ptt_down = True
        elif isinstance(ev, PttReleased | IntercomReleased):
            self.ptt_down = False
            self.busy_until = max(self.busy_until, t + 2.0)
        elif isinstance(ev, Transcript) and ev.radio != 0 and ev.text:
            self.last_radio_source = ev.source  # "copilot" when the radio copilot read back, else the pilot
            self.pilot_since_atc = True
            self.last_pilot_radio_t = t
            self.queue = [q for q in self.queue if not q.before_readback]  # read back already: nothing to repeat
            self.busy_until = max(self.busy_until, t + 3.0)  # ATC answers next
        elif isinstance(ev, ReadbackEvaluated):
            self.f.readbacks += 1
            self.f.readbacks_right += ev.status == "correct"
            self._coach(ev, t)
        elif isinstance(ev, PhaseChanged):
            self._on_phase(ev.previous, ev.phase, t)
        elif isinstance(ev, AircraftIdentity):
            self.title = ev.title or ev.atc_model
        elif isinstance(ev, AircraftVars):
            self.vars.update(ev.values)
        elif isinstance(ev, AtcAlert) and ev.kind == "joined" and self.engine is not None \
                and (to := getattr(self.engine, "joined_to", None)) is not None and self.radio_mode() != "full":
            # (The copilot on the radio calls them itself.) Just off an online network, it's said already, with why.
            told = self._online_told_to
            if told is None or told[1] != to.station or t - told[0] > 15.0:
                self._call("joined", ROUTINE, t, f"We should be with {to.station}, {speech.frequency_display(to.mhz)}.")
        elif isinstance(ev, AtcAlert) and ev.kind == "resumed" and self.engine is not None \
                and (to := getattr(self.engine, "joined_to", None)) is not None:
            # The sim loaded the flight again, half way: nothing starts over, and the radios need putting back
            self._resumed_t = t
            self._call("resumed", ROUTINE, t, f"We're back, carrying on. Putting {to.station} back on the radio, "
                                              f"{speech.frequency_display(to.mhz)}." if self.radio_mode() == "full" else
                       f"We're back, carrying on. We're with {to.station}, {speech.frequency_display(to.mhz)}.", again_s=120.0)
        elif isinstance(ev, AtcAlert) and ev.kind in AIRSPACE_ALERTS:
            # A VFR flight and the airspace (ATC's watch, ``atc_core.vfr``): the zone ahead and who to call, or gone in
            # without it, said by the copilot as a crew member would.
            detail = (ev.detail or "").rstrip(".")
            words = {"class_b_entry": "We're in the Class Bravo without a clearance!",
                     "vfr_zone_entry": f"We're {detail[:1].lower()}{detail[1:]}!",
                     "vfr_zone_ahead": f"{detail}.",
                     "vfr_class_a": f"We're {detail}. VFR doesn't go up there, we need to get lower."}[ev.kind]
            self._call(f"airspace:{ev.kind}:{detail}", ROUTINE if ev.kind == "vfr_zone_ahead" else SAFETY, t, words)
        elif isinstance(ev, AtcAlert) and ev.kind == "online" and (heard := ONLINE_ALERT.search(ev.detail or "")):
            # An online network's controller works the airspace (the ATC hands over to them, or the copilot says
            # so first): the copilot is the one who says it's the network's, once a controller, whatever the verbosity.
            net, callsign, mhz = heard.group(1), heard.group(2), float(heard.group(3))
            self._call(f"online:{callsign}", SAFETY, t, f"{net} connection for this airspace, set "
                                                       f"{speech.frequency_display(mhz)} on COM1.", again_s=600.0)
        elif isinstance(ev, AtcAlert) and ev.kind == "online_gap" and self.engine is not None and (
                (local := getattr(self.engine, "online_gap", None)) is not None):
            # On the network's frequency, but nobody online works this phase: LocalTC's controller, and where.
            self._call(f"online_gap:{local.station}", SAFETY, t, f"Nobody online for this, it's LocalTC's {local.station}, "
                                                                 f"{speech.frequency_display(local.mhz)}.", again_s=600.0)
        elif isinstance(ev, AtcAlert) and ev.kind == "online_back":
            # Off the network's frequency (their "contact unicom" too): LocalTC's controller for where we are, once.
            network = getattr(self.engine.cfg, "online_network", "") if self.engine is not None else ""
            net = {"vatsim": "VATSIM", "ivao": "IVAO"}.get(network, "the network")
            to = getattr(self.engine, "online_back_to", None) if self.engine is not None else None
            if to is not None:
                self._online_told_to = (t, to.station)
                self._call(f"online_back:{to.station}", SAFETY, t, f"We're out of {net} coverage. LocalTC's {to.station}, "
                                                                   f"{speech.frequency_display(to.mhz)}.", again_s=60.0)
            else:
                self._call("online_back", SAFETY, t, f"We're out of {net} coverage, LocalTC ATC is back.", again_s=60.0)
        elif isinstance(ev, AtcAlert) and ev.kind == "emergency_cancelled":
            # Over (or never one): no more "squawk 7700?", no diversion to offer.
            self.offer = None
            self.divert_due = None
            self.queue = [q for q in self.queue if not q.key.startswith(("emergency", "divert", "nearest"))]
            self._call("emergency_cancelled", ROUTINE, t, "Emergency cancelled, back to normal ops.", again_s=60.0)
        elif isinstance(ev, AtcAlert) and ev.kind == "emergency":
            self._call("emergency", ROUTINE, t, "Copy the emergency. Want me to squawk 7700?")
            self.offer = Offer("squawk", "7700", t + 20.0)
            self._watch_emergency(t, "emergency")
        elif isinstance(ev, ArrivalData):
            self._watch_arrival(ev)
        elif isinstance(ev, AircraftSystems):
            self._systems(ev, t)
            self.prev_sys = ev
        elif isinstance(ev, OwnshipState):
            self._own(ev, t)
            self.prev = ev
        elif isinstance(ev, FlightArrived):
            self._parked(t, arrived=True)

    def _coach(self, ev: ReadbackEvaluated, t: float) -> None:
        """An instructor's word on the pilot's own readback (a coaching personality, outside the sterile cockpit):
        now and then "good readback", and what to include next time when something was missing."""
        if not self.personality.coach or self.last_radio_source == "copilot" or self.sterile                 or self.verbosity == "quiet":
            return
        missing = [m.replace("_", " ") for m in ev.missing if m]
        if ev.status == "correct" and self.rng.random() < 0.3:
            self._call(f"coach:{t:.0f}", ROUTINE, t + 1, ["Good readback.", "Nice readback."])
        elif ev.status in ("incomplete", "incorrect") and missing:
            self._call(f"coach:{t:.0f}", ROUTINE, t + 6, f"Next time, include the {missing[0]} in the readback.")

    def _atc_altimeter(self, ev: AtcTransmission, t: float) -> None:
        """An altimeter ATC gave ("..., altimeter 29.99"): set, below the transition (the pilots asked: it was left at
        the old one after the taxi clearance gave a new one)."""
        own = self.c.own
        found = ALTIMETER_SAID.search(ev.text)
        if found is None or own is None or not self.hands or not run.ALTIMETER_BY_ITSELF:
            return  # (never set unasked: ``transition_climb``)
        if not own.on_ground and self._altitude(own) > self._region().transition_ft - 500:
            return  # up in the flight levels: standard, until the transition (``transition_descent``)
        if found.group(1):
            value, cmd = f"{found.group(1)}.{found.group(2)}", Command("altimeter", f"{found.group(1)}.{found.group(2)}")
            inhg = float(value)
        else:
            value, cmd = found.group(3), Command("altimeter", found.group(3), "hpa")
            inhg = int(value) / 33.8639
        setting = own.altimeter_setting_inhg if getattr(own, "altimeter_setting_inhg", 0) else own.altimeter_inhg
        if abs(setting - inhg) < 0.005:
            return
        word = "QNH" if cmd.target == "hpa" else "Altimeter"
        self._call(f"atc_altimeter:{value}", ROUTINE, t + 1, f"{word} {value} set.", commands=(cmd,))

    # --- out ---------------------------------------------------------------------------------------------------

    def due(self, t: float) -> list[Call]:
        """What to say now: a safety call at once, else the next routine one when the frequency is quiet."""
        level = VERBOSITY[self.verbosity]
        self.queue = [q for q in self.queue if q.expires >= t and q.priority >= level]
        if self.sterile:  # ATC's instruction repeated is the flight's business, not chat
            self.queue = [q for q in self.queue if q.priority > CHATTER or q.before_readback]
        if self.offer is not None and t > self.offer.until:
            self.offer = None
        self.queue = [q for q in self.queue if q.valid is None or q.valid()]  # no longer true: not said
        if not self.queue:
            return []
        ready = [q for q in self.queue if q.t <= t]  # a call for later (a prompt after the readback) waits its turn
        if not ready:
            return []
        ready.sort(key=lambda q: (-q.priority, q.t))
        top = ready[0]
        busy = self.ptt_down or t < self.busy_until or self._readback_due(t) \
            or (top.priority < SAFETY and not top.commands
                and t - max(self.last_atc_t, self.last_pilot_radio_t) < QUIET_AFTER_RADIO_S)
        if top.before_readback:  # the gap after ATC, before the readback: the only moment it's any use
            busy = self.ptt_down or t < self.busy_until - AFTER_ATC_S + 0.3
        if top.priority < SAFETY and not top.urgent and not top.moment and (busy or (t - self.last_said < GAP_S and not top.before_readback)):
            return []
        if top.priority == CHATTER and len(ready) > 1 and not top.before_readback:
            self.queue.remove(top)  # something more useful is waiting
            return []
        self.queue.remove(top)
        self.last_said = t
        return [top]

    @property
    def sterile(self) -> bool:
        """Below 10,000 feet with the engines running: only what the flight needs."""
        own = self.c.own
        if own is None:
            return False
        running = own.engine_running or (self.c.systems is not None and self.c.systems.engines_running > 0)
        return own.alt_indicated_ft < STERILE_FT and (running or not own.on_ground)

    def take_offer(self, t: float) -> Offer | None:
        offer, self.offer = self.offer, None
        return offer if offer is not None and t <= offer.until else None

    # --- helpers -----------------------------------------------------------------------------------------------

    def _said(self, key: str, again_s: float | None = None, t: float = 0.0) -> bool:
        when = self.f.said.get(key)
        return when is not None and (again_s is None or t - when < again_s)

    def _switched_on(self, key: str) -> bool:
        """Whether a call of this kind is wanted, by the Settings' switches (a warning always is)."""
        if key.startswith(CALLOUTS):
            return self.callouts
        if key.startswith(("prompt:", "run:", "checklist:", "brief:", "status:", "airspace:", "vfr:")):
            return True  # (the checklists have their own setting; a brief or the status is asked for)
        return self.talks_first or self.answering

    def _call(self, key: str, priority: int, t: float, text: str | list[str], *, commands: tuple[Command, ...] = (),
              again_s: float | None = None, urgent: bool = False, radio: str = "", before_readback: bool = False,
              valid: Callable[[], bool] | None = None, moment: bool = False, after_s: float = 0.0) -> bool:
        """Queue ``text`` (one of the wordings, picked) under ``key``, once (or again after ``again_s``). ``valid``:
        checked again when its turn comes (a heading reminder after ATC gave a new one isn't said). ``moment``: a
        callout of the moment, said at once or not at all. ``after_s``: not before this long from now."""
        if self._said(key, again_s, t) or any(q.key == key for q in self.queue):
            return False
        if key.startswith(PROMPTS) and t - self.declined_t < DECLINE_QUIET_S and priority < SAFETY:
            return False  # "later": not now
        if t - self.hushed_t < DECLINE_QUIET_S and priority < SAFETY and not urgent and not moment \
                and not key.startswith(ASKED):
            return False  # "shut up", "chill out": only what matters for a while (the callouts and a checklist asked for
            # still are: "fair enough" once took the takeoff's with it)
        if priority < VERBOSITY[self.verbosity] and not commands:
            self.f.said[key] = t  # not said at this verbosity, and not later either
            return False
        if priority < SAFETY and not key.startswith(ASKED) and not self._switched_on(key) and not commands:
            self.f.said[key] = t  # switched off in Settings ([crew] callouts, talks_first)
            return False
        words = self.rng.choice(text) if isinstance(text, list) else text
        self.f.said[key] = t
        st = self.engine.state if self.engine is not None else None
        airports = (st.flight.origin or "", st.flight.destination or "") if st is not None else ()
        self.queue.append(Call(key, words, max(priority, VERBOSITY[self.verbosity]) if commands else priority, t + after_s,
                               spoken=spoken(words, airports), commands=commands if self.hands else (), urgent=urgent,
                               radio=radio, before_readback=before_readback, valid=valid, moment=moment))
        return True

    def _readback_due(self, t: float) -> bool:
        """ATC just asked for a readback: the pilot's (or the radio copilot's) turn, not the intercom's."""
        st = self.engine.state if self.engine is not None else None
        return st is not None and st.pending is not None and not self.pilot_since_atc and t - self.last_atc_t < READBACK_GRACE_S

    def _region(self) -> regions.Region:
        st = self.engine.state if self.engine is not None else None
        if st is None:
            return regions.FAA
        departing = self.phase in (None, "PARKED", "PUSHBACK", "TAXI_OUT", "RUNWAY_HOLD", "TAKEOFF", "DEPARTURE")
        return regions.region_for((st.flight.origin if departing else st.flight.destination) or st.flight.origin)

    def _altitude(self, own: OwnshipState) -> float:
        """The altitude ATC reads: up in the flight levels, the pressure altitude, whatever the altimeter says."""
        fa = getattr(self.engine, "_flight_altitude", None)
        return fa(own).alt_indicated_ft if fa is not None else own.alt_indicated_ft

    def _agl(self, own: OwnshipState) -> float:
        s = self.c.systems
        if s is not None and 0 < s.radio_height_ft < 2500:
            return s.radio_height_ft
        return own.alt_agl_ft

    def _fuel(self, lb: float) -> str:
        if self.p.metric:
            kg = lb / LB_PER_KG
            return f"{kg / 1000:.1f} tonnes" if kg >= 10000 else f"{round(kg / 100) * 100:,.0f} kilos"
        return f"{round(lb / 100) * 100:,.0f} pounds"

    def _flaps(self, index: int) -> str:
        own = self.c.own
        name = self.c.profile.detent_name(index, self.c.flap_positions, on_ground=own is not None and own.on_ground)
        return name.replace("+F", " plus F")

    def _vref(self) -> float:
        if self.perf.vref:
            return float(self.perf.vref)
        s = self.c.systems
        return s.vs0_kt * 1.3 if s is not None and s.vs0_kt > 30 else 0.0

    def _vr(self) -> float:
        if self.perf.vr:
            return float(self.perf.vr)
        s = self.c.systems
        return s.takeoff_kt if s is not None and s.takeoff_kt > 30 else 0.0

    def _cleared(self, kind: str) -> bool:
        st = self.engine.state if self.engine is not None else None
        return st is not None and kind in st.clearances

    def _atis(self, icao: str | None):
        return self.engine.current_atis(icao) if self.engine is not None and icao else None

    def _name(self, icao: str | None) -> str:
        """An airport as a pilot says it: "San Diego", not "KSAN"."""
        named = getattr(self.engine, "_airport_name", None)
        return (named(icao) if named is not None and icao else icao) or ""

    def _via(self) -> bool:
        """Cleared to climb or descend via a procedure: its own altitudes, not one cleared altitude, hold."""
        st = self.engine.state if self.engine is not None else None
        if st is None:
            return False
        return getattr(self.engine, "_via_floor", None) is not None

    def _star_keeps_up(self, own: OwnshipState) -> bool:
        """The filed arrival's restrictions just ahead keep the aircraft up where it is (``Engine.star_keeps_up``)."""
        keeps = getattr(self.engine, "star_keeps_up", None)
        return bool(keeps(own)) if keeps is not None else False

    def _on_approach(self) -> bool:
        """Cleared for the approach (or going around): the cleared altitude and heading no longer hold."""
        return self._cleared("approach") or self.phase in ("APPROACH", "LANDING")

    def _nag(self, key: str, priority: int, t: float, text: str, *, every_s: float, most: int = 2,
             valid: Callable[[], bool] | None = None) -> None:
        """A reminder that may come again after ``every_s``, but only ``most`` times for the same thing."""
        count = int(self.f.said.get(f"{key}#", 0))
        if count >= most or self._said(key, every_s, t) or any(q.key == key for q in self.queue):
            return
        self.f.said.pop(key, None)
        if self._call(key, priority, t, text, valid=valid):
            self.f.said[f"{key}#"] = count + 1

    # --- ATC ---------------------------------------------------------------------------------------------------

    def _on_atc(self, ev: AtcTransmission) -> None:
        t, iid = ev.t, ev.instruction_id or ""
        st = self.engine.state if self.engine is not None else None
        if st is None:
            return
        self._atc_altimeter(ev, t)
        with regions.speaking(self._region()):
            if ".handoff_" in iid or iid in ("common.contact", "tower.exit_contact_ground", "clearance.contact_ground"):
                expected = st.comms.expected
                if expected is not None and expected.mhz:
                    self.handoff = (t, expected)
                    freq = speech.frequency_display(expected.mhz)
                    key = f"handoff:{expected.station}:{channel_khz(expected.mhz)}"  # a repeated handoff: once
                    # The radios are the pilot's (or the radio copilot's): no setting someone else's standby. The late
                    # reminder (``_radio``) is what's useful from the right seat.
                    if self.radio_mode() != "off":
                        self._call(key, CHATTER, t, f"Over to {expected.station}.", again_s=300)
            if iid.startswith("clearance.ifr"):
                a = st.assignments
                parts, cmds = [], []
                if a.squawk and (self.c.own is None or self.c.own.squawk != a.squawk):
                    parts.append(f"squawk {a.squawk}")
                    cmds.append(Command("squawk", a.squawk))
                if a.altitude_ft and self.c.systems is not None and abs(self.c.systems.ap_altitude_sel - a.altitude_ft) > 50:
                    parts.append(f"initial {speech.altitude_display(a.altitude_ft)}")
                    cmds.append(Command("altitude", str(a.altitude_ft)))
                    self.f.said["alt_set_to"] = float(a.altitude_ft)  # (set once: not again after takeoff)
                if parts:
                    self._call("clearance_set", ROUTINE, t, f"{_cap(', '.join(parts))} set." if self.hands
                               else f"Don't forget {' and '.join(parts)}.", commands=tuple(cmds))
            elif iid.startswith("approach.cleared") or iid == "approach.intercept_cleared":
                self.f.said.setdefault("approach_cleared_t", t)
            if iid == "clearance.readback_correct_ground" or iid.startswith("ground.pushback") \
                    or iid == "ground.startup":
                # Cleared, or the push approved: the before start checklist now, before the push and the start
                # (it came as the aircraft was already being pushed back)
                own, sys_ = self.c.own, self.c.systems
                if own is not None and own.on_ground and self.f.landing_t is None \
                        and (sys_ is None or sys_.engines_running == 0):
                    # (The preflight first, where the aircraft has one that isn't done.)
                    self._prompt_checklist("cockpit_prep", "before_start", t=t + (20.0 if iid.startswith("clearance") else 4.0))

    # --- phases ------------------------------------------------------------------------------------------------

    def _on_phase(self, previous: str | None, phase: str, t: float) -> None:
        self.phase = phase
        st = self.engine.state if self.engine is not None else None
        if previous is None and phase in JOINED_PHASES:
            # LocalTC started with the flight under way: the gate, the push and the climb are behind it. Not "off
            # blocks, 40 minutes late" in the cruise, nor "level at" for a level it's been at for an hour.
            for key in ("off_blocks", "schedule_now", "toc", "greeting", "greeting_fuel"):
                self.f.said.setdefault(key, t)
            self.joined = True
            return
        with regions.speaking(self._region()):
            if phase == "RUNWAY_HOLD":
                # At the runway it's leaving from, not one it's crossing on the way (Punta Cana: held short of 09 to
                # cross it for 08, "Line-up checklist?").
                runway = st.assignments.departure_runway if st is not None else None
                at_it = getattr(self.engine, "_at_departure_runway", None)
                if not (runway and at_it is not None and not at_it(runway)):
                    self._prompt_checklist("line_up", t=t)
            elif phase == "TAXI_OUT":
                self._prompt_checklist("after_start", "taxi", t=t + 5)
            elif phase == "ARRIVAL" and previous == "CRUISE":
                self._prompt_checklist("descent", t=t + 5)
            elif phase == "CRUISE":
                cruise = st.flight.cruise_ft if st is not None else None
                here = round(self._altitude(self.c.own), -2) if self.c.own else None
                # Where it levelled off: "Level at FL360" was said at FL290, cleared to FL360 and not climbing yet.
                level = cruise if cruise and (here is None or abs(here - cruise) <= 300) else here or cruise
                if level:
                    self._call("toc", ROUTINE, t, [f"Level at {speech.altitude_display(int(level))}.",
                                                   f"Top of climb, level {speech.altitude_display(int(level))}."])
            elif phase == "APPROACH":
                self.f.approaches += 1
                own = self.c.own
                if own is not None and own.alt_agl_ft > APPROACH_CHECKLIST_AGL_FT:
                    self._prompt_checklist("approach", t=t + 3)  # on the approach, not back at the transition level
            elif phase == "TAXI_IN" and previous == "LANDING":
                self.f.said["rolled_out"] = t  # the after-landing calls once off the runway (``_ground``)

    # --- the aircraft ------------------------------------------------------------------------------------------

    def _systems(self, s: AircraftSystems, t: float) -> None:
        was = self.prev_sys
        own = self.c.own
        if was is None or own is None:
            return
        self.f.max_engines = max(self.f.max_engines, s.engines_running, was.engines_running)
        # An engine fewer in the air, and still fewer ENGINE_OUT_S on: a reading of one engine stopped for a second
        # (the T210's, twice in a flight, back the next second) isn't a failure.
        if s.engines_running < was.engines_running and not own.on_ground and "engine" not in self.commanded:
            self.f.engine_out = self.f.engine_out or (t, was.engines_running)
        self._engine_out(t)
        # On the takeoff roll only: landing at Denver, one reading of an engine fewer with the reversers out was
        # "Engine failure! Below V1."
        if s.engines_running < was.engines_running and own.on_ground and own.gs_kt > 40 \
                and self.phase in ("TAKEOFF", "RUNWAY_HOLD") and self.f.landing_t is None:
            v1 = self.perf.v1
            below = v1 and own.ias_kt < v1
            self._call("engine_failure_roll", SAFETY, t, "Engine failure! Below V1." if below else "Engine failure!")
        if s.light_beacon and not was.light_beacon:
            self.f.said["beacon_on"] = t
        elif not s.light_beacon:
            self.f.said.pop("beacon_on", None)
        on_since = self.f.said.get("beacon_on")
        if on_since is not None and t - on_since >= BEACON_STEADY_S and own.on_ground and s.engines_running == 0 \
                and self.phase in (None, "PARKED") and self.f.landing_t is None:
            # The beacon on, and staying on: ready to push and start. (The sim's first reading as a flight loads has
            # every light on for a second: "before start checklist?" was asked six seconds in.)
            self.f.said.pop("beacon_on", None)
            self._prompt_checklist("before_start", t=t + 2)
        if s.engines_running > was.engines_running and own.on_ground and self.phase in (None, "PARKED", "PUSHBACK"):
            self._prompt_checklist("after_start", t=t + 20.0)
            self.fuel_check_from = t  # checked once the fuel stops going up (a refuel still running isn't "under")
        if was.ap_master and not s.ap_master and not own.on_ground and t - self.commanded.get("autopilot", -1e9) > 10 \
                and self.c.autopilot_known:
            self._call("ap_off", ROUTINE, t, ["Autopilot's off.", "Autopilot disconnected."], again_s=30)
        if s.engines_running == 0 and was.engines_running > 0 and own.on_ground and self.f.landing_t is not None:
            self._parked(t)

    def _own(self, own: OwnshipState, t: float) -> None:  # noqa: C901 - one rule per block
        prev = self.prev
        self._preflight(own, t)
        if prev is None:
            return
        if self._slewed(own):
            # Moved by hand (slew): nothing it shows is flying. ("Speed, speed!", "Overspeed!", "Gear speed! 881, limit
            # 280", over and over on the way down to San Diego)
            self._slewed_t = t
        if t - self._slewed_t < SLEWED_S:
            return
        if 0.0 <= t - self._resumed_t:
            if t - self._resumed_t < RESUMED_QUIET_S:
                return  # ("Altitude! 1,900 high": the altimeter reading as the flight loaded)
            self._resumed_t = math.inf
            squawk = self.engine.state.assignments.squawk if self.engine is not None else None
            if squawk and own.squawk and own.squawk != squawk:
                self._call("resumed_squawk", ROUTINE, t, f"Squawk {squawk} back in." if self.hands
                           else f"The transponder went back to {own.squawk}, we're {squawk}.", again_s=120.0,
                           commands=(Command("squawk", squawk),))
        with regions.speaking(self._region()):
            self._always(own, prev, t)
            if own.on_ground:
                self._ground(own, prev, t)
            else:
                self._air(own, prev, t)
            self._radio(own, t)
            self._checklist_tick(t)
            self._status(own, t)
            self._watch(own, prev, t)

    @staticmethod
    def _slewed(own: OwnshipState) -> bool:
        """In the air and stood still, or going faster than anything flies: the aircraft's being moved in slew."""
        return not own.on_ground and ((own.gs_kt < 1.0 and own.alt_agl_ft > 100 and own.ias_kt < 5.0) or own.gs_kt > SLEW_GS_KT)

    def _preflight(self, own: OwnshipState, t: float) -> None:
        st = self.engine.state if self.engine is not None else None
        if not own.on_ground or self.f.takeoff_t is not None or st is None or self.first_t is None \
                or getattr(self, "joined", False) or getattr(self.engine, "_landed", False):
            return  # (joined in the air, or down at the destination: "Hey. All set on my side." on the landing roll)
        f = st.flight
        with regions.speaking(self._region()):
            if f.origin and t - self.first_t >= GREETING_AFTER_S and not self._said("greeting") and not self.ptt_down:
                # Hello, who and where; nothing else. The fuel is checked once the engines start (an add-on's tanks
                # are often filled after the flight loads), the briefings and the ATIS when asked.
                callsign = speech.callsign_display(f.callsign) if f.callsign else ""
                aircraft = _aircraft_name(self.title) or (speech.aircraft_type(f.aircraft_type)[0] if f.aircraft_type else "")
                local = not f.destination or f.destination == f.origin
                vfr = (f.rules or "").upper() == "VFR"
                # Out and back to the same field ("Montreal to Montreal" for a VFR flight round St-Hubert): a local flight.
                route = (f"a local VFR flight out of {self._name(f.origin)}" if vfr else f"out of {self._name(f.origin)}") if local \
                    else (f"VFR, {self._name(f.origin)} to {self._name(f.destination)}" if vfr
                          else f"{self._name(f.origin)} to {self._name(f.destination)}")
                lines = [self.rng.choice(["Hi, I'm with you.", "Hey. All set on my side."]),
                         ", ".join(x for x in (callsign, route, f"in the {aircraft}" if aircraft else "") if x) + "."]
                if not self.plan_source:
                    lines.append("No SimBrief plan loaded, so I'm going by the sim.")
                if not self.c.profile.hands and self.hands_setting:
                    lines.append("I can't reach this aircraft's switches from here, so they're yours; I'll call.")
                self._call("greeting", ROUTINE, t, " ".join(lines))
            # (Not the altimeter to the ATIS by itself at the gate: the pilot's, until ATC gives one (``_on_atc``).)
            info = self._atis(f.origin)
            if info is not None and self.atis_seen.get(f.origin or "") != info.letter:
                self.atis_seen[f.origin or ""] = info.letter
            # (No "call for the clearance when you're ready": the captain calls when the captain's ready.)
            self._schedule(own, t)
            self._turnaround_late(t)
            if self.phase == "PUSHBACK":
                self.f.said.setdefault("pushed", t)  # pushed back: the brake set after it is the end of the push
            # Not with GSX doing the push: its brake stays set until the tug's on, and the ramp says when to let it go
            # (at Montreal the copilot's "parking brake's still set" came with the tug minutes away).
            if self._cleared("pushback") and own.parking_brake and own.gs_kt < 0.5 and not self._said("push_brake") \
                    and self.phase in (None, "PARKED") and "pushed" not in self.f.said and not getattr(self, "gsx", False):
                when = self.f.said.get("pushback_seen") or self.f.said.setdefault("pushback_seen", t)
                if t - when > PUSH_BRAKE_S:  # a tug takes its time (GSX: minutes): not a nag 10 s after the approval
                    self._call("push_brake", ROUTINE, t, "We're cleared to push; parking brake's still set.")

    def _schedule(self, own: OwnshipState, t: float) -> None:
        """The plan's off-block time: what's still to do as it nears, how late the flight is once it's gone by, and how
        it went at the push. A plan far from the sim's clock is said once and not held to."""
        away = from_clock_s(self.perf.sched_out_s, own.zulu_s)
        if away is None or not self._said("greeting"):
            return
        to_go = off_block_in(self.perf.sched_out_s, own.zulu_s)
        if getattr(self, "cabin_on_schedule", lambda: False)():
            # The cabin crew say how the flight is doing against the plan. The copilot's one word: the clearance
            # still to get, and when we're off blocks, once.
            if to_go is not None and 0 < to_go <= CLEARANCE_DUE_S and self._owes_clearance() \
                    and not self._said("schedule_clearance"):
                self._call("schedule_clearance", ROUTINE, t, "We still need our clearance.")
            return
        of_day = self.perf.sched_out_s % DAY_S
        when = f"{of_day // 3600:02d}{of_day % 3600 // 60:02d}"
        off = self.phase not in (None, "PARKED") or self._rolling(own)
        if to_go is None:
            if not off:
                self._call("schedule_far", ROUTINE, t, f"The plan has us off block at {when} Zulu. That's "
                           f"{_hm(abs(away) / 60)} {'from now' if away > 0 else 'ago'} on the sim's clock, so I won't hold us to it.")
            return
        if off:
            late = round(-to_go / 60)
            if late >= 3:
                self._call("off_blocks", ROUTINE, t, f"Off blocks, {late} minutes late.")
            elif late > -3:
                self._call("off_blocks", ROUTINE, t, "Off blocks, right on time.")
            else:
                self.f.said.setdefault("off_blocks", t)
            return
        if self._said("off_blocks"):
            # Off blocks already: stopped after the push (the phase back to "parked" while the tug went) is still off
            # blocks, not "fifteen minutes late off block" all over again.
            return
        if to_go > 0:
            if to_go <= CLEARANCE_DUE_S and self._owes_clearance() and not self._said("schedule_clearance"):
                self._call("schedule_clearance", ROUTINE, t, f"{round(to_go / 60)} minutes to off-block, and we don't have our clearance yet.")
            if to_go <= DOORS_DUE_S and not self._said("schedule_soon"):
                self._call("schedule_soon", ROUTINE, t, f"{round(to_go / 60)} minutes to off-block, at {when}.")
            return
        late = -to_go / 60
        due = next(((m, words) for m, words in LATE_CALLS if late >= m), None)
        if due is None:
            self._call("schedule_now", ROUTINE, t, "That's our off-block time.")
            return
        self.f.said.setdefault("schedule_now", t)
        key = f"schedule_late:{due[0]}"
        if not self._said(key):
            for m, _ in LATE_CALLS:  # (an hour late on loading: one word, not the five that went before)
                if m <= due[0]:
                    self.f.said.setdefault(f"schedule_late:{m}", t)
            self.f.said.pop(key, None)
            self._call(key, ROUTINE, t, f"{due[1]} late off block.{self._holding_up()}")

    def _turnaround_late(self, t: float) -> None:
        """A milestone gone by its latest start: the reason and what it does to the push (``turnaround_plan``)."""
        turnaround = getattr(self, "turnaround_of", lambda: None)()
        if turnaround is not None and (late := turnaround.reminder(t)) is not None:
            self._call(f"turnaround:{late[0]}", ROUTINE, t, late[1], again_s=1.0)

    def _owes_clearance(self) -> bool:
        """... from LocalTC's ATC: an online controller's own clearances aren't known here."""
        online = getattr(self.engine, "_online_has", None)
        return not self._cleared("ifr") and not getattr(self.engine, "_vfr", False) and not (online is not None and online())

    def _holding_up(self) -> str:
        """What's between the flight and the push, as far as it's known."""
        if self.vars.get("L:FSDT_GSX_BOARDING_STATE") in (4, 5):
            return " Boarding's still going."
        if self._owes_clearance():
            return " We still need our clearance."
        if not self._cleared("pushback"):
            return " We still need push clearance."
        return ""

    def _engine_out(self, t: float) -> None:
        """An engine gone out in the air, said once it's stayed out ENGINE_OUT_S (checked with every reading: the sim
        sends the systems only when something changes)."""
        if self.f.engine_out is None or self.c.systems is None or self.c.own is None:
            return
        since, before = self.f.engine_out
        if self.c.systems.engines_running >= before or self.c.own.on_ground:
            self.f.engine_out = None
        elif t - since >= ENGINE_OUT_S:
            self.f.engine_out = None
            self._call("engine_failure", SAFETY, t, "Engine failure!", again_s=60)
            self._watch_emergency(t, "engine")

    def _always(self, own: OwnshipState, prev: OwnshipState, t: float) -> None:
        self._engine_out(t)
        self._fuel_steady(own, t)
        self._always_rest(own, prev, t)

    def _always_rest(self, own: OwnshipState, prev: OwnshipState, t: float) -> None:
        s, p = self.c.systems, self.c.profile
        airborne = not own.on_ground
        if airborne and self._agl(own) > 50:
            stall = s is not None and s.stall_warning and self._near_stall(own, s)
            if s is not None and not stall:
                stall = self._below_stall(own, s)
            if stall:
                self._call("stall", SAFETY, t, "Speed, speed!", again_s=10)
        # (The sim's warning isn't believed on a piston aircraft: a Carenado T210's came on at 136 knots at FL210, well
        # in the green, "Overspeed!" again and again.)
        if (s is not None and s.overspeed_warning and not s.piston) or (p.vmo_kt and own.ias_kt > p.vmo_kt + 3):
            self._call("overspeed", SAFETY, t, "Overspeed!", again_s=15)
        flaps = self.c.flaps_index
        if airborne and flaps and (vfe := p.vfe_for(flaps)) and own.ias_kt > vfe + 5:
            # Once, and again only every SPEED_AGAIN_S while it stays fast (five times in a minute on one approach).
            self._call("flap_speed", SAFETY, t, f"Flap speed! {own.ias_kt:.0f}, limit {vfe:.0f}.", again_s=SPEED_AGAIN_S)
        if airborne and own.gear_down and p.gear_extended_kt and own.ias_kt > p.gear_extended_kt + 5:
            self._call("gear_speed", SAFETY, t, f"Gear speed! {own.ias_kt:.0f}, limit {p.gear_extended_kt:.0f}.",
                       again_s=SPEED_AGAIN_S)

    def _fuel_steady(self, own: OwnshipState, t: float) -> None:
        """The block check, once the fuel has stopped changing for ``FUEL_STEADY_S`` (a refuel in progress at
        engine start had "120,800 pounds under the plan's block"); not after takeoff."""
        if self.fuel_check_from is None or not own.fuel_lb:
            return
        if not own.on_ground:
            self.fuel_check_from = None
            return
        self._fuel_recent = [x for x in self._fuel_recent if t - x[0] <= FUEL_STEADY_S] + [(t, own.fuel_lb)]
        if t - self.fuel_check_from < FUEL_STEADY_S or self._fuel_recent[0][0] > t - FUEL_STEADY_S + 1:
            return
        amounts = [f for _, f in self._fuel_recent]
        if max(amounts) - min(amounts) <= max(0.005 * own.fuel_lb, 50.0):
            self.fuel_check_from = None
            self._fuel_check(own, t)

    def _fuel_check(self, own: OwnshipState, t: float) -> None:
        """The fuel against the plan's block, once, when the engines start (by then it's loaded): only when it's off."""
        block = self.perf.block_fuel_lb
        if not block or not own.fuel_lb or self._said("fuel_check"):
            return
        diff = own.fuel_lb - block
        if abs(diff) <= max(0.03 * block, FUEL_MATCH_LB):
            self.f.said["fuel_check"] = t
            return
        self._call("fuel_check", ROUTINE, t, f"Fuel's {self._fuel(own.fuel_lb)}, {self._fuel(abs(diff))} "
                   f"{'over' if diff > 0 else 'under'} the plan's block.")

    def _near_stall(self, own: OwnshipState, s: AircraftSystems) -> bool:
        """The sim's stall warning believed: near a stall speed. The stock A320neo's came on at 151 knots with flaps 2
        and the gear down on final ("speed, speed" three times)."""
        ref = s.vs0_kt if (self.c.flaps_index or 0) > 0 or own.gear_down else s.vs1_kt
        return not 30 < ref < 220 or own.ias_kt < ref * STALL_BELIEF

    def _below_stall(self, own: OwnshipState, s: AircraftSystems) -> bool:
        """The sim's stall warning is the call; this only backs it up where the aircraft has none. The design stall
        speeds are rough (the stock A320 says 179 knots clean, its green dot), so only well below them, slowing, and
        never with the flaps out above the landing stall speed plus a margin."""
        if (self.c.flaps_index or 0) > 0 or own.gear_down:
            ref = s.vs0_kt
            margin = 1.0
        else:
            ref = s.vs1_kt
            margin = 0.85  # VS1 is often the clean manoeuvring speed, well above the real stall
        if not 30 < ref < 220:
            return False
        decelerating = self.prev is not None and own.ias_kt < self.prev.ias_kt
        return own.ias_kt < ref * margin and decelerating

    def _atis_news(self, icao: str, info) -> bool:
        """A new ATIS letter is worth a word only the first time, or when the runway, the approach or the altimeter
        changed: the wind going from 7 to 8 knots isn't news."""
        w = info.weather
        now = (info.runway, info.approach, round(w.altimeter_inhg or 0, 2))
        was = self.atis_said.get(icao)
        if was is not None and was[:2] == now[:2] and abs(was[2] - now[2]) < ATIS_QNH_NEWS_INHG:
            self.atis_seen[icao] = info.letter  # seen, and nothing to say about it
            return False
        self.atis_said[icao] = now
        return True

    def _ground(self, own: OwnshipState, prev: OwnshipState, t: float) -> None:  # noqa: C901
        p = self.c.profile
        st = self.engine.state if self.engine is not None else None
        # Touchdown.
        if not prev.on_ground and own.gs_kt > 40:
            self.f.touchdown_t, self.f.landing_t, self.f.landing_fpm = t, t, prev.vs_fpm
        if self.f.touchdown_t is not None and t - self.f.touchdown_t >= 2.0 and self.c.systems is not None \
                and (p.spoilers or (self.prev_sys is not None and self.prev_sys.spoilers_armed)):
            out = self.c.systems.spoilers_pct > 40
            self._call(f"spoilers:{self.f.approaches}", ROUTINE if out else SAFETY, t, "Spoilers." if out else "No spoilers!",
                       moment=True)
        light = self.c.systems is not None and self.c.systems.piston  # (no reversers to stow at sixty knots)
        if self.f.touchdown_t is not None and prev.ias_kt > p.rollout_call_kt >= own.ias_kt and own.gs_kt > 20 \
                and not light:
            self._call(f"rollout:{self.f.approaches}", ROUTINE, t, f"{speech.miles(p.rollout_call_kt).capitalize()} knots.",
                       moment=True)
        if self.phase == "TAXI_IN" and "rolled_out" in self.f.said and not own.on_runway and not self._said("after_landing") \
                and self._clear_of_landing_runway(own):
            self._after_landing(t)
        # Taxiing.
        if self.phase in ("TAXI_OUT", "TAXI_IN") and p.taxi_max_kt + TAXI_SPEED_MARGIN_KT < own.gs_kt < TAXI_SPEED_REAL_KT \
                and not own.on_runway:  # (234 knots at the gate was GSX moving it, not the taxi)
            # (Still about that fast when its turn comes: "36 knots, bit fast" came at 17, the cabin's welcome said first)
            fast = own.gs_kt
            self._call("taxi_speed", ROUTINE, t, [f"Watch the speed, {fast:.0f} knots.", f"Bit quick, {fast:.0f} knots."], again_s=60,
                       valid=lambda: self.c.own is not None and self.c.own.gs_kt > max(p.taxi_max_kt + TAXI_SPEED_MARGIN_KT, fast - 3))
        if self.phase in ("TAXI_OUT", "TAXI_IN", "PUSHBACK") and own.gs_kt > 3:
            self._runway_ahead(own, t)
        # Lined up.
        if st is not None and own.on_runway and own.gs_kt < 40 and self.phase in ("RUNWAY_HOLD", "TAKEOFF", "TAXI_OUT"):
            geo = self.engine.geometry(st.flight.origin)
            rwy = geo.runway_at(own.lat, own.lon) if geo is not None else None
            end = rwy.end_for_heading(own.hdg_true, 15.0) if rwy is not None else None
            cleared = st.assignments.departure_runway
            turning = abs(((own.hdg_true - prev.hdg_true + 540) % 360) - 180) / max(own.t - prev.t, 0.1) > 2.5
            backtracking = end is not None and cleared and (st.issued.get("tower.takeoff_backtrack") is not None
                                                            or st.issued.get("tower.luaw_backtrack") is not None) \
                and geo is not None and (mine := geo.end(cleared)) is not None and end.runway is mine.runway
            if end is not None and cleared and end.ident != cleared and not turning and not backtracking \
                    and (self._cleared("takeoff") or self._cleared("line_up")):  # (not swinging through it onto the right one)
                self._call(f"wrong_runway:{end.ident}", SAFETY, t, f"Wrong runway! We're on {end.ident}, cleared for {cleared}.")
            elif end is not None and end.ident == cleared and own.gs_kt < 15:
                self._call(f"lined_up:{end.ident}", ROUTINE, t, f"Runway {end.ident}, checked.")
        # The takeoff roll.
        if own.on_runway and prev.gs_kt < 30 <= own.gs_kt and self.f.touchdown_t is None and self.phase != "TAXI_IN":
            problems = []
            if self.c.flaps_index == 0 and self.c.flap_positions:
                problems.append("flaps")
            if own.parking_brake:
                problems.append("parking brake")
            if self.c.systems is not None and self.c.systems.spoilers_pct > 40:
                problems.append("spoilers")
            if problems:
                self._call("config", SAFETY, t, f"Config! {', '.join(problems).capitalize()}!")
        if own.on_runway and self.f.touchdown_t is None and self.phase in ("TAKEOFF", "RUNWAY_HOLD", "TAXI_OUT"):
            check = p.speed_check_kt
            if prev.ias_kt < check <= own.ias_kt:
                self._call("speed_check", ROUTINE, t, f"{speech.miles(check).capitalize()} knots.", moment=True)
            # V1 and rotate, from the plan's speeds (the pilots asked for them; "one hundred knots" alone sounded as if
            # nobody was watching the speed). When they're the same, "Rotate." alone: "V1, rotate" ran the two together.
            v1, vr = self.perf.v1, self.perf.vr
            if v1 and vr and prev.ias_kt < min(v1, vr) <= own.ias_kt:
                self._call("v1", ROUTINE, t, "Rotate." if abs(v1 - vr) <= 2 else "V1.", moment=True)
            elif vr and abs(v1 - vr) > 2 and prev.ias_kt < vr <= own.ias_kt:
                self._call("rotate", ROUTINE, t, "Rotate.", moment=True)
        # Parked at the destination.
        if self.f.landing_t is not None and own.gs_kt < 0.5 and own.parking_brake and self.phase == "TAXI_IN":
            stopped = self.f.said.setdefault("stopped_t", t)
            if t - stopped > 8:
                self._parked(t)
        else:
            self.f.said.pop("stopped_t", None)

    def _runway_ahead(self, own: OwnshipState, t: float) -> None:
        """Closing on a runway without a clearance onto or across it: hold short."""
        st = self.engine.state
        icao = st.flight.destination if self.phase == "TAXI_IN" else st.flight.origin
        geo = self.engine.geometry(icao)
        if geo is None:
            return
        xy = geo.xy(own.lat, own.lon)
        for rwy in geo.runways:
            d = rwy.distance_to(xy)
            was = self.taxi_runway_d.get(rwy.name)
            self.taxi_runway_d[rwy.name] = d
            if was is None or not (0 < d < TAXI_RUNWAY_M) or d >= was - 0.5:
                continue
            across = abs(((own.hdg_true - rwy.ends[0].heading_true) + 90) % 180 - 90)
            if across < 35 or own.gs_kt < 8:
                continue  # along it (a parallel taxiway), or slowing to stop: not about to enter it
            hold = geo.nearest_hold_short(own.lat, own.lon)
            if hold is not None and (hold[0].runway is not rwy or hold[1] > 40):
                continue  # the airport's hold lines: none of this runway's just ahead
            if hold is None and d > 35:
                continue
            idents = set(rwy.runway.idents)
            ok = False
            if self.phase != "TAXI_IN" and st.assignments.departure_runway in idents and (self._cleared("takeoff") or self._cleared("line_up")):
                ok = True
            crossing = st.issued.get("ground.cross_runway")
            if crossing is not None and str(crossing.slots.get("runway", "")) in idents and t - crossing.t < 600:
                ok = True
            if not ok:
                self._call(f"hold_short:{rwy.name}", SAFETY, t, f"Hold short, runway {min(idents)} ahead!", again_s=90)

    def _vfr_watch(self, own: OwnshipState, t: float) -> None:
        """Flying VFR: the cruising altitude for the direction of flight (14 CFR 91.159, SERA 5005: magnetic course 0 to
        179 odd thousands plus 500, 180 to 359 even), a transponder with altitude inside a Class B's Mode C veil, and
        flying into cloud."""
        engine = self.engine
        if engine is None or not getattr(engine, "_vfr", False):
            return
        if own.in_cloud and not getattr(self, "_vfr_cloud", False):
            self._vfr_cloud = True
            self._call(f"vfr:cloud:{t:.0f}", SAFETY, t, "We're in cloud, and we're VFR. Let's turn back to clear air.")
        elif not own.in_cloud:
            self._vfr_cloud = False
        agl = self._agl(own)
        if abs(own.vs_fpm) > 150 or agl < VFR_LEVEL_AGL_FT or own.alt_indicated_ft >= 17500:
            self._vfr_level_t = None
        else:
            self._vfr_level_t = getattr(self, "_vfr_level_t", None) or t
            if t - self._vfr_level_t >= VFR_LEVEL_HELD_S:
                east = (own.hdg_mag % 360) < 180
                thousands = int(own.alt_indicated_ft // 1000)
                odd = thousands % 2 == 1
                right = abs(own.alt_indicated_ft - (thousands * 1000 + 500)) <= VFR_LEVEL_SLACK_FT and odd == east
                if not right:
                    below = (thousands - 1) if (thousands - 1) % 2 == (1 if east else 0) else thousands - 2
                    above = below + 2
                    fit = [f"{n * 1000 + 500:,}" for n in (below, above) if n >= 1]
                    way = "eastbound" if east else "westbound"
                    self._call(f"vfr:level:{thousands}:{way}", ROUTINE, t,
                               f"VFR {way} is {'odd' if east else 'even'} thousands plus five hundred: {' or '.join(fit)}.")
        st = engine.state
        if own.alt_indicated_ft < 10000 and own.xpdr_mode not in ("alt", "on") and st is not None:
            from localtc.atc_core.airport import classes

            for icao, geo in engine.tracker.context_builder.airports.items():
                if icao in classes.CLASS_B and geo.distance_nm(own.lat, own.lon) <= classes.MODE_C_VEIL_NM:
                    self._call(f"vfr:mode_c:{icao}", ROUTINE, t, "Transponder to ALT, we're inside the Bravo's Mode C veil.")
                    break

    def _air(self, own: OwnshipState, prev: OwnshipState, t: float) -> None:  # noqa: C901
        self._vfr_watch(own, t)
        p, s = self.c.profile, self.c.systems
        st = self.engine.state if self.engine is not None else None
        agl = self._agl(own)
        alt = self._altitude(own)
        prev_alt = self._altitude(prev)
        if prev.on_ground:  # liftoff
            self.f.takeoff_t = self.f.takeoff_t or t
            self.f.takeoff_fuel_lb = self.f.takeoff_fuel_lb or own.fuel_lb
            self.f.touchdown_t = None
        departing = self.phase in ("TAKEOFF", "DEPARTURE") or (self.f.takeoff_t is not None and t - self.f.takeoff_t < 300)
        # Positive rate, gear, flaps.
        if departing and own.vs_fpm > 300 and agl > 30 and own.gear_down and self.f.positive_rate_t is None:
            self.f.positive_rate_t = t
            self._call("positive_rate", ROUTINE, t, "Positive rate.", moment=True)
        if self.f.positive_rate_t is not None and own.gear_down and t - self.f.positive_rate_t >= GEAR_UP_WAIT_S \
                and t - self.commanded.get("gear", -1e9) > 10 and departing:
            still_down = lambda: self.c.own is not None and self.c.own.gear_down and t - self.commanded.get("gear", -1e9) > 10  # noqa: E731
            if self.hands:
                self._call("gear_up", ROUTINE, t, "Gear up.", commands=(Command("gear", "up"),), valid=still_down)
            elif agl > 400:
                self._call("gear_up", ROUTINE, t, "Gear's still down.", valid=still_down)
        flaps = self.c.flaps_index
        if departing and not own.gear_down and flaps and agl > RETRACT_MIN_AGL and own.vs_fpm > 0 \
                and t - self.flap_step_t > FLAP_STEP_WAIT_S and t - self.commanded.get("flaps", -1e9) > 15:
            vfe = p.vfe_for(flaps)
            if vfe and own.ias_kt >= vfe - RETRACT_MARGIN_KT:
                up = flaps - 1
                name = "up" if up == 0 else self._flaps(up)
                if self.hands:
                    self.flap_step_t = t
                    # (Not once the pilot's called the flaps themselves: "Flaps up." "Flaps up." "Speed checked, flaps up.")
                    self._call(f"flaps_retract:{up}", ROUTINE, t, f"Speed checked, flaps {name}.",
                               commands=(Command("flaps", "up" if up == 0 else p.detent_name(up, self.c.flap_positions)),),
                               valid=lambda asked=t: self.commanded.get("flaps", -1e9) < asked)
                else:
                    self._call(f"flaps_retract:{up}", ROUTINE, t, f"Speed checked, flaps {name}?",
                               valid=lambda asked=t: self.commanded.get("flaps", -1e9) < asked)
            elif not vfe and agl > 3000 and own.ias_kt > 210:
                self._call("flaps_still_out", ROUTINE, t, "Flaps are still out.")
        if departing and not own.gear_down and flaps == 0 and agl > 1500:
            self._prompt_checklist("after_takeoff", t=t)
        # Climbing and descending: the cleared altitude.
        target = st.assignments.altitude_ft if st is not None else None
        if target != self.cleared_alt:
            self.cleared_alt, self.captured, self.off_since = target, None, None
            self.cleared_alt_t = t
            # Set already for this clearance (the initial altitude, at the clearance): not again. An aircraft whose
            # selector reads 0 (the A321's) had "6,000 set" said a second time after takeoff.
            already = self.f.said.get("alt_set_to") == float(target or 0)
            if target and self.hands and s is not None and abs(s.ap_altitude_sel - target) > 50 and self.f.takeoff_t is not None \
                    and not already:
                self.f.said["alt_set_to"] = float(target)
                # Once ATC's been heard saying it: the altitude moved as the controller started talking ("telling the
                # future").
                self._call(f"set_alt:{target}", ROUTINE, t, f"{speech.altitude_display(target)} set.",
                           commands=(Command("altitude", str(target)),), after_s=ATC_SET_AFTER_S,
                           valid=lambda: st.assignments.altitude_ft == target)  # (another since: that one instead)
        # (No "one thousand to go": the captain hears it before every level-off, and pilots found it noise.)
        self.level_t = (self.level_t if self.level_t is not None else t) if abs(own.vs_fpm) < 300 else None
        if target and not self._on_approach():
            if abs(alt - target) < 150:
                self.captured = target
            via = self._via()
            # Not on the way up out of the departure, low down: a SID's level-offs ("6,000 at DET") are flown there.
            sid_climb = self.phase == "DEPARTURE" and alt < 10000 and alt < target
            where = "below" if alt < target else "above"
            # Cleared to FL370 and still level at 350 an hour later (the selected altitude never reached the aircraft):
            # the pilot monitoring says so. Level for a while, not a moment's level-off in the climb (a TCAS resolution
            # at 15,700 was "still level at 15,700" the second it levelled); and not held up by the arrival's own
            # restrictions ahead, the arrival flown.
            if self.captured != target and abs(alt - target) >= 1000 and abs(own.vs_fpm) < 300 and not via and not sid_climb \
                    and t - self.cleared_alt_t > LEVEL_BELOW_S and t - self.level_t > LEVEL_BELOW_S \
                    and self.phase in ("DEPARTURE", "CRUISE", "ARRIVAL") \
                    and not (where == "above" and self._star_keeps_up(own)):
                self._nag(f"level_{where}:{target}", ROUTINE, t, f"We're cleared to {speech.altitude_display(target)}, "
                          f"still level at {speech.altitude_display(int(round(alt, -2)))}.", every_s=600,
                          valid=lambda: st.assignments.altitude_ft == target)
            if self.captured == target and abs(alt - target) > 300 and not via:
                self.off_since = self.off_since or t
                if t - self.off_since > 5:
                    off = round(abs(alt - target), -2)
                    # Twice for each thousand feet off, and again as it gets worse: "1,200 low" and then nothing, all
                    # the way from FL330 to 8,000 with the captain asleep, was no pilot monitoring.
                    band = int(abs(alt - target) // 1000)
                    # Three times at most for one cleared altitude, a minute and a half apart: on Dubai's approach it was
                    # "Altitude!" nine times in six minutes ("he is just adding to the stress").
                    told = sum(int(self.f.said.get(f"altitude_dev:{target}:{b}#", 0)) for b in range(band + 3))
                    if told < ALTITUDE_DEV_MOST:
                        self._nag(f"altitude_dev:{target}:{band}", SAFETY, t,
                                  f"Altitude! {off:,.0f} {'high' if alt > target else 'low'}." if band < 2 else
                                  f"Altitude! {off:,.0f} {'high' if alt > target else 'low'}, we're cleared "
                                  f"{speech.altitude_display(target)}.",
                                  every_s=90, most=1,
                                  valid=lambda: st.assignments.altitude_ft == target and not self._on_approach())
            else:
                self.off_since = None
        heading = st.assignments.heading if st is not None else None
        if heading is not None and (self.cleared_heading is None or self.cleared_heading[0] != heading):
            self.cleared_heading = (heading, t)
            self.heading_off_since = None
            if self.hands and s is not None and abs(((s.ap_heading_sel - heading) + 180) % 360 - 180) > 2:
                self._call(f"set_hdg:{heading}:{t:.0f}", ROUTINE, t, f"Heading {heading:03d} set.",
                           commands=(Command("heading", str(heading)),), after_s=ATC_SET_AFTER_S,
                           valid=lambda: st.assignments.heading == heading)
        elif heading is None:
            self.cleared_heading = None
        if self.cleared_heading is not None and t - self.cleared_heading[1] > 45 and not self._on_approach():
            off = abs(((own.hdg_mag - heading) + 180) % 360 - 180)
            if off > 20:
                self.heading_off_since = self.heading_off_since or t
                if t - self.heading_off_since > 15:
                    self._nag(f"heading_dev:{heading}:{self.cleared_heading[1]:.0f}", ROUTINE, t,
                              f"Heading, we're assigned {heading:03d}.", every_s=60,
                              valid=lambda: st.assignments.heading == heading and not self._on_approach())
            else:
                self.heading_off_since = None
        # Ten thousand, the transition, the speed limit.
        region = self._region()
        light = s is not None and s.piston  # a piston aircraft: none of an airliner's ten thousand and seatbelt sign
        if prev_alt < STERILE_FT <= alt and own.vs_fpm > 0 and not light:
            # Smooth, the seatbelt sign goes off through ten thousand on the way up, as the cabin expects it to.
            belts_on = s is None or s.seatbelt or "seatbelt" in p.unread
            if self.hands and belts_on and "seatbelt" not in self.c.dead and "turb_called" not in self.f.said:
                self._call("10k_climb", ROUTINE, t, "Ten thousand. Seatbelt sign off.", commands=(Command("seatbelt", "off"),))
            else:
                self._call("10k_climb", ROUTINE, t, "Ten thousand.")
        if prev_alt > STERILE_FT >= alt and own.vs_fpm < 0 and not light:
            belts = s is None or not s.seatbelt or "seatbelt" in p.unread
            if self.hands and belts and "seatbelt" not in self.c.dead:
                self._call("10k_descent", ROUTINE, t, "Ten thousand. Seatbelt sign on.", commands=(Command("seatbelt", "on"),))
            else:
                self._call("10k_descent", ROUTINE, t, "Ten thousand.")
        ta = region.transition_ft
        # Climbing out through it, not a bump at a level-off on the way down (Paris, 4,900 ft on the approach: standard
        # set again over the QNH just set).
        going_around = self.p.last_atc is not None and "go_around" in (self.p.last_atc.instruction_id or "")             and t - self.p.last_atc.t < 300
        climbing_out = self.phase in (None, "TAKEOFF", "DEPARTURE", "CRUISE") or going_around
        if min(alt, prev_alt) < ta - TRANSITION_BAND_FT:
            self.f.said["below_ta"] = t
        if alt >= ta + TRANSITION_PAST_FT and own.vs_fpm > 300 and climbing_out and "below_ta" in self.f.said:
            # Set whatever the altimeter reads: a QNH of 1013 reads 29.92 and isn't standard (it was taken for set,
            # and nothing was).
            # Said, never set: the altimeter knobs answer differently on every aircraft ("just get rid of all altimeter
            # actions because it's so inconsistent on these planes"). The pilot asks for it in so many words if wanted.
            self._call("transition_climb", ROUTINE, t, "Transition, standard.")
        tl = ta + (1000 if region.icao else 0)
        if max(alt, prev_alt) > tl + TRANSITION_BAND_FT:
            self.f.said["above_tl"] = t
        if alt <= tl - TRANSITION_PAST_FT and own.vs_fpm < -300 and st is not None and "above_tl" in self.f.said:
            info = self._atis(st.flight.destination)
            if info is not None and info.weather.altimeter_inhg:
                q = info.weather.altimeter_inhg
                word = "QNH" if region.icao else "altimeter"
                self._call("transition_descent", ROUTINE, t, f"Transition level, {word} {speech.altimeter_display(q)}.")
            else:
                self._call("transition_descent", ROUTINE, t, "Transition level, local altimeter.")
            self._prompt_checklist("descent", t=t + 3)
        limit = 250 if st is None or not st.assignments.speed_kt or st.assignments.speed_kt <= 250 else None
        if limit and alt < STERILE_FT - 300 and agl > 1500 and own.ias_kt > limit + 10:
            self.speed_high_since = self.speed_high_since or t
            if t - self.speed_high_since > 10:
                self._nag("speed_250", ROUTINE, t, "Speed, two fifty below ten thousand.", every_s=120)
        else:
            self.speed_high_since = None
        # An assigned speed holds until the approach clearance (and then it's the approach's own).
        assigned_kt = st.assignments.speed_kt if st is not None else None
        history = self.ias_history
        history.append((t, own.ias_kt))
        while history and t - history[0][0] > SPEED_TREND_S:
            history.pop(0)
        trend = own.ias_kt - history[0][1]  # over the last SPEED_TREND_S
        # Slowing down to it (or speeding up to it) already: nothing to remind. "Speed, we're assigned 180" three
        # times while decelerating from 210 ("we're decelerating, chill out, man").
        converging = (own.ias_kt - assigned_kt) * trend < 0 and abs(trend) >= 3 if assigned_kt else False
        if assigned_kt and abs(own.ias_kt - assigned_kt) > 15 and agl > 1500 and not self._on_approach() and not converging:
            since = self.f.said.setdefault("speed_off_t", t)
            if t - since > SPEED_GRACE_S:
                self._nag(f"speed_dev:{assigned_kt}", ROUTINE, t, f"Speed, we're assigned {assigned_kt}.", every_s=90,
                          valid=lambda: st.assignments.speed_kt == assigned_kt and not self._on_approach())
        else:
            self.f.said.pop("speed_off_t", None)
        # (No "in cloud at 2 degrees; engine anti-ice?" questions: ice building up is called when there is some.)
        self._cruise(own, t)
        self._approach(own, prev, t, agl)

    def _cruise(self, own: OwnshipState, t: float) -> None:
        st = self.engine.state if self.engine is not None else None
        if st is None or self.phase not in ("CRUISE", "DEPARTURE", "ARRIVAL"):
            return
        geo = self.engine.geometry(st.flight.destination)
        if geo is None or own.gs_kt < 100:
            return
        to_go = haversine_nm(own.lat, own.lon, geo.airport.lat, geo.airport.lon)
        level = st.flight.cruise_ft or int(own.alt_indicated_ft)
        tod_nm = self.engine.descent_starts_nm(geo, level)
        minutes = (to_go - tod_nm) / own.gs_kt * 60
        self.to_tod_min = minutes
        def cleared_down() -> bool:
            return st.assignments.altitude_ft is not None and st.assignments.altitude_ft < level - 500

        descending = cleared_down()
        if self.phase == "CRUISE" and 0 < minutes <= TOD_WARN_MIN:
            self._call("tod_soon", ROUTINE, t, "Top of descent in about ten minutes.")
        level_now = own.alt_indicated_ft >= level - 500 and own.vs_fpm > -300  # still up at the cruise level
        if self.phase in ("CRUISE", "ARRIVAL") and minutes <= 0 and to_go > 20 and level_now:
            self._call("tod", ROUTINE, t, "That's top of descent." + ("" if descending else " No descent clearance yet."),
                       valid=lambda: cleared_down() == descending)  # (cleared to 8,000 while it waited its turn to be said)
        if self.phase in ("CRUISE", "ARRIVAL") and level_now and descending and minutes <= -TOD_PAST_MIN and to_go > 20:
            # Nobody's started down: said, and said again, with the runway getting closer. (A flight left to the autopilot
            # flew over its destination at FL350 and on out to sea, with the copilot quiet.)
            # With the copilot's hands on and an Airbus's knob to push, it's started for the pilot: they're asleep, or away.
            # (San Diego, 5,000 set at the cruise level and the knob never pushed: 9,000 ft high at the final.)
            push = self.hands and "altitude_push" in self.c.profile.actions and "altitude" not in self.c.dead \
                and minutes <= -TOD_PUSH_MIN
            commands: tuple[Command, ...] = ()
            if push and self._tod_pushes < TOD_PUSHES:
                # The cleared altitude set first, where the window still has the cruise level: pushed at 39,000 the knob
                # has nowhere to go (an A330 was "starting us down, managed" seven times, from Birmingham to the Channel)
                target, window = st.assignments.altitude_ft, self.c.systems
                if window is not None and window.ap_altitude_sel > own.alt_indicated_ft - 300:
                    commands = (Command("altitude", str(target)),)
                commands += (Command("knob", "push", "altitude"),)
            if push and not commands:
                self._call("tod_stuck", SAFETY, t, "It isn't starting down, Captain. We need the descent, your controls.")
            elif self._call("tod_past_push" if push else "tod_past", ROUTINE, t,
                            "We're well past the top of descent, still level. Starting us down, managed."
                            if push else "We're past the top of descent, and still level. We need to start down.",
                            again_s=TOD_PAST_EVERY_S, commands=commands) and push:
                self._tod_pushes += 1
        elif not level_now:
            self._tod_pushes = 0
        if self.personality.offers_weather and self.phase == "CRUISE" and minutes > LONG_CRUISE_MIN                 and t - self.f.said.get("toc", t) > 600 and self.offer is None and self.verbosity != "quiet"                 and self._call("offer_wx", ROUTINE, t, "We've got a while. Want the weather at the destination?"):
            self.offer = Offer("weather", st.flight.destination or "", t + 45.0)  # a chatty companion's question
        # Fuel against the plan and the reserve: only from a steady cruise burn, measured over minutes. The burn in
        # the climb is twice the cruise one, and projecting it called "below final reserve" just after takeoff.
        # The samples are of level cruise only: a climb or descent starts them again (a climb's burn leaking into the
        # window had a level-off projecting "we'd land with 0").
        if own.fuel_lb and self.phase == "CRUISE" and abs(own.vs_fpm) <= 300:
            self._fuel_samples.append((t, own.fuel_lb))
            self._fuel_samples = [x for x in self._fuel_samples if t - x[0] <= FUEL_WINDOW_S]
        else:
            self._fuel_samples = []
        burn = self._cruise_burn_pph(own, t)
        if burn:
            self.p.burn_pph = burn
        last_hour = to_go / own.gs_kt <= FUEL_LAST_H  # the pilot: "only an hour away, then it's a real concern"
        if burn and own.fuel_lb and not self.p.fuel_doubted:
            to_burn = landing_burn(burn, to_go, tod_nm, own.gs_kt)
            at_landing = own.fuel_lb - to_burn
            reserve = self.perf.reserve_fuel_lb or burn * FINAL_RESERVE_H
            doubt = FUEL_FAR_DOUBT + FUEL_DOUBT_PER_H * to_go / own.gs_kt
            if at_landing < reserve and (last_hour or at_landing + doubt * to_burn < reserve):
                landing, final = self._fuel(max(at_landing, 0)), self._fuel(reserve)
                where = "right at" if landing == final else "under"  # "2,500 kilos, under the final reserve of 2,500"
                # Once, and once more with an hour to go: every half hour to Sydney was no news ("at a certain point he's
                # gotta shut up about the fuel").
                self._call("fuel_reserve_last" if last_hour else "fuel_reserve", SAFETY, t,
                           f"Fuel: at this burn we'd land with about {landing}, {where} the final reserve of {final}.")
                self._watch_emergency(t, "fuel")
            elif last_hour and self.perf.landing_fuel_lb and self.perf.landing_fuel_lb - at_landing > max(
                    0.15 * self.perf.landing_fuel_lb, FUEL_PLAN_MARGIN_LB):
                short = self.perf.landing_fuel_lb - at_landing
                if not self._said("fuel_reserve") and not self._said("fuel_reserve_last"):  # (they know)
                    self._call("fuel_plan", ROUTINE, t, f"We're tracking about {self._fuel(short)} under the planned landing fuel.")
        info = self._atis(st.flight.destination)
        # Not once ATC has said which approach to expect, nor after a go-around: then the ATIS's runway and approach
        # only contradict the clearance ("expect VISUAL approach" read out after being vectored for the ILS).
        if info is not None and self.atis_seen.get(st.flight.destination or "") != info.letter and to_go < 250 \
                and not st.assignments.approach and not self.f.approaches and self.phase not in ("TAKEOFF", "DEPARTURE") \
                and self._atis_news(st.flight.destination or "", info):
            self.atis_seen[st.flight.destination or ""] = info.letter
            w = info.weather
            with regions.speaking(regions.region_for(st.flight.destination)):
                q = f", {'QNH' if regions.CURRENT.get().icao else 'altimeter'} {speech.altimeter_display(w.altimeter_inhg)}" if w.altimeter_inhg else ""
                name, letter = self._name(st.flight.destination), speech.letter(info.letter).capitalize()
                before = self.atis_runway.get(st.flight.destination or "")
                self.atis_runway[st.flight.destination or ""] = info.runway
                # Told one before: what's new about this one first ("why did he repeat that", the runway changed)
                lead = f"{name} has information {letter}: runway {info.runway}" if before is None else \
                    f"{name}'s changed to runway {info.runway}, information {letter}" if before != info.runway else \
                    f"New information at {name}, {letter}: still runway {info.runway}"
                text = (f"{lead}, "
                        f"wind {speech.wind_display(w.wind)}{q}, expect {info.approach or 'the'} approach.")
            self._call(f"atis:{st.flight.destination}:{info.letter}", ROUTINE, t, text.replace("expect the approach", "expect vectors"))

    def _rolling(self, own: OwnshipState) -> bool:
        """Moving under its own wheels for a few seconds: one reading of 2.5 knots at the gate, as GSX's jetway comes
        up, was "off blocks" and the cabin's "everyone's on" with nobody on board."""
        if own.gs_kt <= 2.0:
            self._rolling_since = None
            return False
        self._rolling_since = own.t if self._rolling_since is None else self._rolling_since
        return own.t - self._rolling_since >= ROLLING_S

    def _cruise_burn_pph(self, own: OwnshipState, t: float) -> float | None:
        """The fuel burn in pounds an hour, from the fuel used over the last minutes of level cruise; None until
        there's that much of it (in the climb, the descent, or just after a level-off)."""
        if self.phase != "CRUISE" or abs(own.vs_fpm) > 300 or len(self._fuel_samples) < 2:
            return None
        (t0, f0), (t1, f1) = self._fuel_samples[0], self._fuel_samples[-1]
        if t1 - t0 < FUEL_MIN_SPAN_S or f0 <= f1:
            return None
        return (f0 - f1) / (t1 - t0) * 3600

    def _approach(self, own: OwnshipState, prev: OwnshipState, t: float, agl: float) -> None:  # noqa: C901
        p, s = self.c.profile, self.c.systems
        st = self.engine.state if self.engine is not None else None
        if self.phase not in ("ARRIVAL", "APPROACH", "LANDING") or own.vs_fpm > 1500:
            return
        n = self.f.approaches
        prev_agl = self._agl(prev)
        approach = st.assignments.approach if st is not None else None
        ils = bool(approach and approach.upper().startswith("ILS"))
        if s is not None:
            if s.loc_received and abs(s.loc_deviation) < 120 and (self.prev_sys is None or abs(self.prev_sys.loc_deviation) >= 120 or not self.prev_sys.loc_received):
                self._call(f"loc_alive:{n}", ROUTINE, t, "Localizer alive.")
            if s.gs_received and abs(s.gs_deviation) < 110 and self._said(f"loc_alive:{n}"):
                self._call(f"gs_alive:{n}", ROUTINE, t, "Glideslope alive.")
            cleared_t = self.f.said.get("approach_cleared_t")
            if ils and cleared_t is not None and t - cleared_t > 30 and s.ap_master and not s.ap_approach and self.c.autopilot_known:
                self._call(f"app_mode:{n}", ROUTINE, t, "We're cleared the ILS; approach mode?")
        if self.phase in ("APPROACH", "LANDING") and own.vs_fpm < 0:
            positions = self.c.flap_positions
            flaps = self.c.flaps_index
            nxt = flaps + 1 if flaps is not None else positions + 1
            vfe = p.vfe_for(nxt) if nxt <= positions else 0
            if vfe and own.ias_kt < vfe - 5 and agl < 6000 and t - self.commanded.get("flaps", -1e9) > 20:
                self._call(f"flaps_ext:{n}:{nxt}", ROUTINE, t, f"Speed checked for flaps {self._flaps(nxt)}.")
            if own.gear_down is False and prev_agl > 2000 >= agl:
                self._call(f"gear_prompt:{n}", ROUTINE, t, "Two thousand. Gear down?")
            if own.gear_down and flaps is not None and flaps >= p.landing_index(positions) and agl < 3000:
                self._prompt_checklist("landing", t=t)
            if prev_agl > 1000 >= agl:
                problems = self._unstable(own)
                if not own.gear_down:
                    self._call(f"gear_1000:{n}", SAFETY, t, "Gear! We're not down!")
                if problems:
                    self._call(f"1000:{n}", SAFETY, t, f"One thousand, not stable: {', '.join(problems)}.")
                else:
                    self._call(f"1000:{n}", ROUTINE, t, ["One thousand, stable.", "Thousand, stable."])
            going_around = self.p.last_atc is not None and "go_around" in (self.p.last_atc.instruction_id or "") \
                and t - self.p.last_atc.t < 90
            if prev_agl > 500 >= agl and not going_around:
                if not self._cleared("landing"):
                    self._call(f"no_landing_clearance:{n}", SAFETY, t, "We're not cleared to land!")
                if self._unstable(own):
                    self._call(f"500:{n}", SAFETY, t, "Not stable. Go around.")
            # Above the touchdown zone (the altimeter less the runway's elevation), as a decision altitude is: the
            # radio height over the ground short of the runway (a valley, the sea) isn't it. The captain's minimum
            # from the chart when given ("minimums 280"), else the approach's usual.
            dh = self.minimums_ft if self.minimums_ft is not None and approach and "VISUAL" not in approach.upper() \
                else _minimums(approach)
            above = self._above_touchdown(own)
            height, before = (above, self._prev_above) if above is not None and self._prev_above is not None \
                else (agl, prev_agl)
            self._prev_above = above
            if dh and before > dh + 100 >= height:
                self._call(f"100_above:{n}", ROUTINE, t, "Hundred above.", moment=True)
            if dh and before > dh >= height:
                # The lights only when they could be there: out of cloud, the ceiling and visibility for it. Never in fog.
                self._call(f"minimums:{n}", ROUTINE, t, "Minimums. Approach lights in sight." if self._lights_plausible(dh)
                           else "Minimums.", moment=True)

    def set_minimums(self, value: int) -> int | None:
        """The captain's minimum: a decision altitude (above the sea: the field's elevation and more) or a height
        above the touchdown zone. Kept as the height."""
        tdz = self._touchdown_elev()
        height = value - tdz if tdz is not None and tdz + 100 <= value <= tdz + 1500 and value > 300 else value
        self.minimums_ft = int(height) if 50 <= height <= 1500 else None
        return self.minimums_ft

    def _touchdown_elev(self) -> float | None:
        st = self.engine.state if self.engine is not None else None
        geo = self.engine.geometry(st.flight.destination) if st is not None and hasattr(self.engine, "geometry") else None
        if geo is None:
            return None
        runway = st.assignments.arrival_runway
        end = geo.end(runway) if runway else None
        return float(getattr(getattr(end, "runway", None), "runway", None) and end.runway.runway.elev_ft or geo.airport.elev_ft)

    def _above_touchdown(self, own: OwnshipState) -> float | None:
        tdz = self._touchdown_elev()
        return own.alt_indicated_ft - tdz if tdz is not None else None

    def _unstable(self, own: OwnshipState) -> list[str]:
        p = self.c.profile
        out = []
        if not own.gear_down:
            out.append("gear")
        if self.c.flap_positions and self.c.flaps_index is not None and self.c.flaps_index < p.landing_index(self.c.flap_positions):
            out.append("flaps")
        if own.vs_fpm < -1100:
            out.append(f"sinking {abs(round(own.vs_fpm, -2)):,.0f}")
        if (vref := self._vref()) and not (vref - 5 <= own.ias_kt <= vref + 25):
            out.append(f"speed {own.ias_kt:.0f}")
        return out

    def _clear_of_landing_runway(self, own: OwnshipState) -> bool:
        """Off the runway landed on by more than its edge: the sim stops saying "on a runway" as the aircraft's middle
        crosses the edge, with the tail still on it (a 747 heard "Clear of the runway" turning off Anchorage's 07R, 10 m
        past its edge). The runway landed on only: between two parallels it's clear of the one it left."""
        st = self.engine.state if self.engine is not None else None
        geo = self.engine.geometry(st.flight.destination) if st is not None and hasattr(self.engine, "geometry") else None
        if geo is None or not hasattr(geo, "xy") or not hasattr(geo, "end"):
            return True
        runway = st.assignments.arrival_runway
        end = geo.end(runway) if runway else None
        xy = geo.xy(own.lat, own.lon)
        if end is not None and getattr(end, "runway", None) is not None:
            return not end.runway.contains(xy, CLEAR_OF_RUNWAY_M)
        return geo.runway_at(own.lat, own.lon, CLEAR_OF_RUNWAY_M) is None

    def _after_landing(self, t: float) -> None:
        own, s = self.c.own, self.c.systems
        cmds = []
        if own is not None and self.c.flaps_index:
            cmds.append(Command("flaps", "up"))
        if self.hands and cmds:
            text = "Clear of the runway. Flaps up."
        else:
            text = "Clear of the runway."
        if s is not None and s.spoilers_armed:  # the speedbrake lever is the pilot's side: a word, not a hand
            text += " Spoilers, your side."
        self._call("after_landing", ROUTINE, t, text, commands=tuple(cmds))
        self._prompt_checklist("after_landing", t=t + 5)

    def _parked(self, t: float, *, arrived: bool = False) -> None:
        own, s = self.c.own, self.c.systems
        if own is None or self.f.landing_t is None:
            return
        if not self._said("summary"):
            self._call("summary", ROUTINE, t, self._summary(own), urgent=arrived)
        # Engines off at a standstill. An aircraft that never shows its engines running (the A220's are 0 on the takeoff
        # roll) is shut down only once it's stopped with the brake set: "Shutdown checklist?" came taxiing in.
        stopped = own.on_ground and own.gs_kt < 1
        shut = s is not None and s.engines_running == 0 and stopped and (self.f.max_engines > 0 or own.parking_brake)
        # At the gate with the engines shut down: the sign goes off. Not on a brake set while waiting on a taxiway, as it
        # once did taxiing in.
        if shut and self.hands and "seatbelt" not in self.c.dead and not self._said("seatbelt_gate") \
                and not (s is not None and s.piston) \
                and (s is None or s.seatbelt or "seatbelt" in self.c.profile.unread):
            self._call("seatbelt_gate", ROUTINE, t, "Seatbelt sign off.", commands=(Command("seatbelt", "off"),))
        if shut and not own.parking_brake:
            self._call("park_brake", ROUTINE, t, "Parking brake?")
        if shut:
            self._prompt_checklist("parking", t=t + 2)

    def _summary(self, own: OwnshipState) -> str:
        """What a first officer says at the gate: a word on the landing and the flight, not a score sheet (the
        numbers are in the logbook)."""
        fpm = abs(self.f.landing_fpm) if self.f.landing_fpm is not None else None
        if fpm is None:
            landing = "We're in."
        elif fpm < 120:
            landing = self.rng.choice(["Lovely landing.", "Greaser, nice one."])
        elif fpm < 300:
            landing = self.rng.choice(["Nice landing.", "Good landing."])
        elif fpm < 500:
            landing = "Bit firm, but fine."
        else:
            landing = "Firm one. Might want a look at that in the logbook."
        tail = ""
        if self.f.takeoff_t is not None and self.f.landing_t is not None:
            tail = f" {_hm((self.f.landing_t - self.f.takeoff_t) / 60).capitalize()} in the air."
        return landing + tail

    # --- the radio, from the right seat --------------------------------------------------------------------------

    def _radio(self, own: OwnshipState, t: float) -> None:
        st = self.engine.state if self.engine is not None else None
        if st is None:
            return
        if getattr(self.engine, "online_muted", False):
            self.handoff = None  # with an online controller: LocalTC's handoffs are no reminders to give
            return
        if self.handoff is not None:
            when, facility = self.handoff
            tuned = st.comms.tuned
            if tuned is not None and channel_khz(tuned.mhz) == channel_khz(facility.mhz):
                self.handoff = None
            elif t - when > HANDOFF_LATE_S and self.radio_mode() == "off":
                self._call(f"late_handoff:{facility.station}:{when:.0f}", ROUTINE, t,
                           f"We should be with {facility.station} on {speech.frequency_display(facility.mhz)} by now.")
                self.handoff = None
        # (No "they're waiting for a readback": ATC asks for it itself when it wants one, and the copilot telling the
        # captain to answer the radio isn't how a crew works.)

    # (No traffic calls: telling the crew about other aircraft is ATC's job, not the pilot monitoring's.)

    # --- checklists, briefings, status ---------------------------------------------------------------------------

    def set_checklists(self, book: "ChecklistSet | None") -> None:
        """The aircraft's checklists (``checklist_db``): its own, or its family's; None: there are none."""
        self.book = book
        self.progress = None

    def values(self) -> dict[str, str]:
        """What a checklist's {placeholders} are now: the clearance, the plan, the ATIS, the aircraft."""
        st = self.engine.state if self.engine is not None else None
        a = st.assignments if st is not None else None
        before_takeoff = self.f.takeoff_t is None
        icao = (st.flight.origin if before_takeoff else st.flight.destination) if st is not None else None
        info = self._atis(icao)
        own = self.c.own
        out: dict[str, str] = {}
        above = own is not None and self._altitude(own) >= self._region().transition_ft - 1000 and not own.on_ground
        if above:
            out["altimeter"] = "STD"
        elif info is not None and info.weather.altimeter_inhg:
            q = info.weather.altimeter_inhg
            out["altimeter"] = str(round(q * 33.8639)) if self._region().icao else f"{q:.2f}"
        if a is not None:
            if a.squawk:
                out["squawk"] = a.squawk
            if a.altitude_ft:
                out["altitude"] = speech.altitude_display(a.altitude_ft)
            runway = a.departure_runway if before_takeoff else a.arrival_runway
            if runway:
                out["runway"] = runway
        perf = self.perf
        flaps = perf.takeoff_flaps if before_takeoff else perf.landing_flaps
        if flaps:
            out["flaps"] = flaps
        if perf.v1 and perf.vr and perf.v2:
            out["speeds"] = f"V1 {perf.v1}, VR {perf.vr}, V2 {perf.v2}"
            out["v2"] = str(perf.v2)
        if perf.vref:
            out["vref"] = str(perf.vref)
        if own is not None and own.fuel_lb:
            out["fuel"] = self._fuel(own.fuel_lb).upper()
        return out

    def _prompt_checklist(self, *phases: str, t: float) -> None:
        """A checklist due now (the first of ``phases`` this aircraft has one for, not yet done): offered ("Before
        start checklist?"), or read straight away when the pilot's set it so, or nothing without one."""
        if self.book is None or self.checklist_setting == "off" or self.progress is not None:
            return
        for cl in (c for phase in phases for c in self.book.due(phase)):
            if cl.id in self.f.checklists:
                continue
            if self.checklist_setting == "run":
                self._start(cl, t)
            elif self._call(f"prompt:{cl.id}", ROUTINE, t, [f"{cl.name} checklist?", f"{cl.name} checklist when you're ready."]):
                self.offer = Offer("checklist", cl.id, t + 45.0)
            return

    def checklist(self, name: str, t: float) -> None:
        """Read ``name`` now (asked for: by its name or its phase), or the pilot's control of the one being read:
        "pause", "resume", "skip"."""
        if name in ("pause", "resume", "skip", "stop"):
            self._control_checklist(name, t)
            return
        if self.book is None:
            self._call(f"nochecklist:{t:.0f}", ROUTINE, t, "I don't have a checklist for this aircraft.")
            return
        cl = self.book.get(name) if name else self._next_due()
        if cl is None:
            self._call(f"nochecklist:{name}:{t:.0f}", ROUTINE, t, f"There's no {name.replace('_', ' ')} checklist for this aircraft."
                       if name else "Which checklist?")
            if not name:
                self.which_asked_t = t
            return
        self.f.checklists.discard(cl.id)
        self.hushed_t = -1e9  # a checklist asked for: talking wanted again
        self._start(cl, t)

    def _next_due(self) -> "Checklist | None":
        """The first checklist not read yet of the phase the flight is in or just past."""
        order = {"PARKED": ("cockpit_prep", "before_start", "parking", "securing"), "PUSHBACK": ("before_start", "after_start"),
                 "TAXI_OUT": ("after_start", "taxi", "line_up"), "RUNWAY_HOLD": ("line_up",), "TAKEOFF": ("line_up",),
                 "DEPARTURE": ("after_takeoff",), "CRUISE": ("cruise", "descent"), "ARRIVAL": ("descent", "approach"),
                 "APPROACH": ("approach", "landing"), "LANDING": ("landing",), "TAXI_IN": ("after_landing", "parking")}
        for phase in order.get(self.phase or "PARKED", ()):
            for cl in self.book.due(phase):
                if cl.id not in self.f.checklists:
                    return cl
        return None

    def _start(self, cl: "Checklist", t: float) -> None:
        self.f.checklists.add(cl.id)
        self.progress = Progress(cl, asked_t=t)
        self._checklist_event(t, "started")
        self._advance(t, opener=f"{cl.name} checklist.")

    def _advance(self, t: float, opener: str = "") -> None:
        """Read on from the line ``progress.index``: the copilot's own side answered (and set), what it sees checked;
        in challenge and response it stops at the captain's next item and waits; it holds at one that's wrong."""
        pr = self.progress
        values = self.values()
        lines = [opener] if opener else []
        cmds: list[Command] = []
        mode = self.checklist_mode
        with regions.speaking(self._region()):
            while pr.index < len(pr.checklist.lines):
                line = pr.checklist.lines[pr.index]
                if line.note:
                    lines.append(run.say(line, values).rstrip("?"))
                    pr.results[pr.index] = "read"
                    pr.index += 1
                    continue
                shown = run.seen(line, self.c, values)
                mine = run.side(line) == "copilot"
                if shown is not None and shown[1] is False and (mine or mode != "challenge"):
                    # (Challenge and response: the captain's item is asked all the same; the answer's checked.)
                    fix = run.fix_for(line, self.c, values) if (mine or mode == "auto") and self.hands else None
                    if fix is not None and mode != "read":
                        cmds.append(fix)
                        lines.append(run.done(line, values, "set"))
                        pr.results[pr.index] = "ok"
                        pr.index += 1
                        continue
                    if line.action is not None and mode == "auto" and self.hands:
                        cmds.append(Command("sim_event", str(line.action[1]), line.action[0]))
                        lines.append(run.done(line, values, "done"))
                        pr.results[pr.index] = "ok"
                        pr.index += 1
                        continue
                    if mode == "read":
                        lines.append(f"{run._speakable(line.challenge)} shows {shown[0]}.")
                        pr.results[pr.index] = "wrong"
                        pr.index += 1
                        continue
                    # The captain's, and not right: said, and the checklist holds here till it is.
                    lines.append(f"{run._speakable(line.challenge)} shows {shown[0]}. Holding the checklist till it's right.")
                    pr.held, pr.asked_t = True, t
                    self._checklist_event(t, "held")
                    break
                if mine or mode in ("read", "auto") or (shown is not None and shown[1] is True and mode != "challenge"):
                    words = run.say(line, values)
                    if shown is not None and "?" in words:
                        words = f"{run._speakable(line.challenge)}, {shown[0]}."
                    lines.append(words)
                    pr.results[pr.index] = "ok" if shown is not None and shown[1] is not False else "read"
                    pr.index += 1
                    continue
                # Challenge and response: the captain's item asked, and waited for.
                lines.append(f"{run._speakable(line.challenge)}?")
                pr.asked_t, pr.repeats = t, 0
                self._checklist_event(t, "waiting")
                break
            else:
                lines.append(f"{pr.checklist.name} checklist complete.")
                self._checklist_event(t, "completed")
                self.progress = None
        if lines:
            self._call(f"run:{pr.checklist.id}:{pr.index}:{t:.2f}", ROUTINE, t, " ".join(lines), commands=tuple(cmds))

    def about_the_item(self, commands: tuple) -> bool:
        """Whether what the captain asked for is what the checklist's asking about ("flaps one" to "Flaps?")."""
        pr = self.progress
        if pr is None or pr.index >= len(pr.checklist.lines):
            return True
        challenge = pr.checklist.lines[pr.index].challenge.lower()
        return any(c.action in ("yes", "no", "check") or c.action.split("_")[0] in challenge for c in commands)

    def respond(self, text: str, t: float) -> bool:
        """The captain's answer to the item asked; True when it was one (the next read). One the aircraft shows
        otherwise holds the checklist."""
        pr = self.progress
        if pr is None or pr.paused or pr.index >= len(pr.checklist.lines):
            return False
        if re.search(r"\b(?:skip|next item|skip (?:it|that|this))\b", text.lower()):
            self._control_checklist("skip", t)
            return True
        line = pr.checklist.lines[pr.index]
        values = self.values()
        shown = run.seen(line, self.c, values)
        if shown is not None and shown[1] is False and _says(text, shown[0]):
            # The captain's answer is what the aircraft shows ("one plus F", with the plan's 2): the captain's call.
            # Said once, and on: held, the answer went unheard and the checklist never moved again.
            pr.held = False
            pr.results[pr.index] = "ok"
            pr.index += 1
            plan = values.get(run.sense_key(line.challenge) or "", "")
            self._advance(t, opener=f"{run._speakable(line.challenge)} {shown[0]}" + (f", the plan had {plan}." if plan else "."))
            return True
        if pr.held and INSIST.search(text.lower()):
            # "No, they are, please continue": the captain's word over what the aircraft shows (the stock A320neo's
            # spoilers never read armed, and the checklist held on them until it was skipped by hand).
            pr.held = False
            pr.results[pr.index] = "ok"
            pr.index += 1
            self._advance(t, opener="Copy.")
            return True
        if pr.held:
            return False
        if shown is not None and shown[1] is False:
            pr.held, pr.asked_t = True, t
            self._checklist_event(t, "held")
            with regions.speaking(self._region()):
                self._call(f"run:{pr.checklist.id}:held:{t:.0f}", ROUTINE, t,
                           f"{run._speakable(line.challenge)} shows {shown[0]}. Holding the checklist till it's right.")
            return True
        pr.results[pr.index] = "ok" if shown is not None else "read"  # the captain's word for what it can't see
        pr.index += 1
        self._advance(t)
        return True

    def _control_checklist(self, what: str, t: float) -> None:
        pr = self.progress
        if pr is None:
            if what == "resume" and self.paused_progress is not None:
                self.progress, self.paused_progress = self.paused_progress, None
                self.progress.paused = False
                self._checklist_event(t, "resumed")
                self._advance(t, opener=f"{self.progress.checklist.name} checklist, continuing.")
            else:
                self._call(f"checklist:{what}:{t:.0f}", ROUTINE, t, "No checklist running.")
            return
        if what in ("pause", "stop"):
            pr.paused = True
            self.paused_progress, self.progress = pr, None
            self._checklist_event(t, "paused")
            self._call(f"checklist:pause:{t:.0f}", ROUTINE, t, f"{pr.checklist.name} checklist on hold.")
        elif what == "skip" and pr.index < len(pr.checklist.lines):
            pr.results[pr.index] = "skipped"
            pr.skipped[pr.index] = "skipped by the captain"
            pr.index += 1
            pr.held = False
            self._checklist_event(t, "skipped")
            self._advance(t, opener="Skipped.")
        elif what == "resume":
            pr.held = False  # held on an item: asked again, the captain's answer takes it on
            self._advance(t)

    def _checklist_tick(self, t: float) -> None:
        """A held item goes on by itself once the aircraft shows it right; an item asked and not answered is asked
        once more, then the checklist is put on hold (said), to resume when asked."""
        pr = self.progress
        if pr is None or pr.index >= len(pr.checklist.lines):
            return
        line = pr.checklist.lines[pr.index]
        if pr.held:
            shown = run.seen(line, self.c, self.values())
            if shown is not None and shown[1] is not False and t - pr.asked_t > 3:
                pr.held = False
                pr.results[pr.index] = "ok"
                pr.index += 1
                with regions.speaking(self._region()):
                    self._advance(t, opener=f"{run._speakable(line.challenge)}, {shown[0]}.")
            return
        if t - pr.asked_t > CHALLENGE_DROP_S:
            self._control_checklist("pause", t)
        elif t - pr.asked_t > CHALLENGE_REPEAT_S * (pr.repeats + 1) and pr.repeats < 1:
            pr.repeats += 1
            with regions.speaking(self._region()):
                self._call(f"run:{pr.checklist.id}:again:{t:.0f}", ROUTINE, t, f"{run._speakable(line.challenge)}?")

    def _checklist_event(self, t: float, status: str) -> None:
        pr = self.progress or self.paused_progress
        if pr is None:
            return
        self.checklist_events.append(ChecklistState(
            t=t, checklist=pr.checklist.id, name=pr.checklist.name, status=status, index=pr.index,
            source=self.book.source if self.book is not None else "",
            data=json.dumps(pr.to_json(self.values()))))

    def briefing(self, which: str, t: float) -> None:
        """The departure or arrival briefing, from the clearance, the plan and the ATIS."""
        st = self.engine.state if self.engine is not None else None
        if st is None:
            self._call(f"brief:{t:.0f}", ROUTINE, t, "I've nothing to brief yet.")
            return
        if not which:
            which = "departure" if self.f.takeoff_t is None else "approach"
        self.f.briefed.add(which)
        a, f, perf = st.assignments, st.flight, self.perf
        with regions.speaking(self._region()):
            if which == "departure":
                info = self._atis(f.origin)
                runway = a.departure_runway or (info.runway if info is not None else None)
                parts = [f"Departure briefing. {f.origin} runway {runway}" if runway else f"Departure briefing. Out of {f.origin}"]
                if self.engine.cfg.sid:
                    parts.append(f"the {self.engine.cfg.sid} departure")
                if a.altitude_ft:
                    parts.append(f"initial {speech.altitude_display(a.altitude_ft)}")
                if a.squawk:
                    parts.append(f"squawk {a.squawk}")
                text = ", ".join(parts) + "."
                if perf.v1 and perf.vr and perf.v2:
                    text += f" V1 {perf.v1}, rotate {perf.vr}, V2 {perf.v2}."
                if perf.takeoff_flaps:
                    text += f" Flaps {perf.takeoff_flaps.replace('+F', ' plus F')}."
                if info is not None:
                    text += f" Wind {speech.wind_display(info.weather.wind)}."
                text += (" Anything before V1, we stop. After V1 we continue, fly the departure, and talk about "
                         f"coming back to {f.origin}." if perf.v1 else
                         f" A problem on the roll, we stop; after rotation we fly the departure and come back to {f.origin}.")
            else:
                info = self._atis(f.destination)
                text = f"Arrival briefing. {f.destination}"
                if info is not None:
                    w = info.weather
                    q = f", {'QNH' if self._region().icao else 'altimeter'} {speech.altimeter_display(w.altimeter_inhg)}" if w.altimeter_inhg else ""
                    text += f" information {info.letter}, wind {speech.wind_display(w.wind)}{q}"
                text += "."
                approach = a.approach or (f"{info.approach} runway {info.runway}" if info is not None and info.approach else None)
                if approach:
                    text += f" Expecting the {approach.replace('RWY', 'runway')}."
                if (dh := _minimums(approach)):
                    text += f" Minimums {dh} feet."
                if perf.vref:
                    text += f" Vref {perf.vref}" + (f", flaps {perf.landing_flaps}." if perf.landing_flaps else ".")
                text += " Missed approach as published."
                if a.gate:
                    text += f" Then {a.gate}."
        self._call(f"brief:{which}:{t:.0f}", ROUTINE, t, text)

    def status(self, t: float) -> None:
        own = self.c.own
        parts = []
        if own is not None and own.fuel_lb:
            parts.append(f"fuel {self._fuel(own.fuel_lb)}")
        if (to_go := self.p.to_go()) is not None:
            nm, minutes = to_go
            parts.append(f"{nm:,.0f} miles to go" + (f", about {_hm(minutes)}" if minutes else ""))
            if minutes and own is not None and own.zulu_s is not None:
                eta = (own.zulu_s + minutes * 60) % 86400
                parts.append(f"landing around {int(eta // 3600):02d}{int(eta % 3600 // 60):02d} Zulu")
        self._call(f"status:{t:.0f}", ROUTINE, t, (_cap(", ".join(parts)) + ".") if parts else "All quiet, nothing to report.")

    def _status(self, own: OwnshipState, t: float) -> None:
        if self.phase == "CRUISE" and not self._said("status_auto", STATUS_EVERY_S, t):
            if "status_auto" in self.f.said:
                self.f.said["status_auto"] = t
                before = len(self.queue)
                self.status(t)
                for q in self.queue[before:]:
                    q.priority = CHATTER
            else:
                self.f.said["status_auto"] = t  # the first one half an hour into the cruise


def landing_burn(burn_pph: float, to_go_nm: float, tod_nm: float, gs_kt: float) -> float:
    """The fuel burned from here to landing: the cruise at the cruise burn to the top of descent, the descent at a
    fraction of it (idle, and slower), and a little for the approach."""
    cruise_nm = max(to_go_nm - tod_nm, 0.0)
    descent_nm = min(tod_nm, to_go_nm)
    return (burn_pph * cruise_nm / gs_kt + burn_pph * DESCENT_BURN * descent_nm / (gs_kt * 0.75)
            + burn_pph * 0.5 * APPROACH_ALLOWANCE_H)


def _cap(text: str) -> str:
    """The first letter up, the rest as it is ("initial FL090", not "initial fl090")."""
    return text[:1].upper() + text[1:]


def _aircraft_name(title: str) -> str:
    """The sim's title as a pilot says it: "FSLabs A321-211 - Air Canada (C-FJNX)" -> "A321"."""
    m = re.search(r"\b(A3[1-8]\d|B7[0-8]7|7[0-8]7|[A-Z]{1,2}\d{2,3})(?:neo|NEO|-\d+)?", title or "")
    if m is None:
        return ""
    name = m.group(1)
    if name in ("777", "B777"):
        return "triple seven"  # as pilots call it (the model made it "the seven-seven-seven")
    return name + ("neo" if re.search(r"neo", title, re.I) and name.startswith("A3") else "")


def _minimums(approach: str | None) -> int | None:
    """The decision height for an approach as ATC named it ("ILS runway 34", "RNAV (GPS) 16"), or None (visual)."""
    if not approach:
        return None
    upper = approach.upper()
    if "VISUAL" in upper:
        return None
    kind = next((k for k in sorted(MINIMA, key=len, reverse=True) if upper.startswith(k)), None)
    if kind is None and upper.startswith("RNAV"):
        kind = "LNAV/VNAV" if "LNAV" in upper else "LPV"
    return MINIMA[kind].height_ft if kind else None


# --- the words, as said ------------------------------------------------------------------------------------------

_SPOKEN = (
    (re.compile(r"\bFL(\d{3})\b"), lambda m: "flight level " + speech.digits(m.group(1))),
    (re.compile(r"\b(squawk|code) (\d{4})\b", re.I), lambda m: f"{m.group(1)} {speech.digits(m.group(2))}"),
    (re.compile(r"\b(1[1-3]\d\.\d{1,3})\b"), lambda m: speech.frequency(float(m.group(1)))),
    (re.compile(r"\b((?:2[89]|3[01])\.\d\d)\b"), lambda m: speech.digits(m.group(1).replace(".", ""))),
    (re.compile(r"\b(QNH) (\d{3,4})\b"), lambda m: "Q N H " + speech.digits(m.group(2))),
    (re.compile(r"\brunway (\d{1,2}[LRC]?)\b"), lambda m: "runway " + speech.runway(m.group(1))),
    (re.compile(r"\b(\d{1,2}[LRC]), checked"), lambda m: speech.runway(m.group(1)) + ", checked"),
    (re.compile(r"\binformation ([A-Z])(?![\w-])"), lambda m: "information " + speech.letter(m.group(1))),  # not X-ray's X
    (re.compile(r"\bTA/RA\b"), lambda m: "T A R A"),
    (re.compile(r"\bV([12])\b"), lambda m: f"vee {'one' if m.group(1) == '1' else 'two'}"),
    (re.compile(r"\bVref\b"), lambda m: "vee ref"),
    (re.compile(r"\bheading (\d{3})\b", re.I), lambda m: "heading " + speech.digits(m.group(1))),
    (re.compile(r"\b(\d{4}) Zulu\b"), lambda m: speech.digits(m.group(1)) + " zulu"),
)


def spoken(text: str, airports: tuple[str, ...] = ()) -> str:
    """``text`` as the copilot says it: codes, frequencies, settings and runways digit by digit, the flight's airports
    without a name spelled ("kilo papa hotel x-ray"), the rest as written."""
    out = text
    for pattern, repl in _SPOKEN:
        out = pattern.sub(repl, out)
    for icao in airports:
        if icao:
            out = re.sub(rf"\b{re.escape(icao)}\b", speech.digits(icao), out)
    return "" if out == text else out


def _says(answer: str, shown: str) -> bool:
    """The captain's answer names the setting shown ("one plus F" for 1+F, "two" for 2, "off" for released)."""
    words = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "full": "full", "plus": "+", "up": "0",
             "released": "off", "release": "off", "set": "on", "engaged": "on"}
    said = re.sub(r"\s+", "", " ".join(words.get(w, w) for w in re.findall(r"[a-z0-9+]+", answer.lower())))
    want = re.sub(r"\s+", "", " ".join(words.get(w, w) for w in re.findall(r"[a-z0-9+]+", shown.lower())))
    return bool(want) and want in said
