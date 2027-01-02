"""``AtcEngine``: the deterministic IFR dialogue.

Synchronous and driven purely by events: ``handle(event) -> list[BusEvent]``.
Given the same events, config and seed it produces the same transmissions,
which is what makes replay-based scenario tests possible. Replies are
scheduled a short, seeded delay after the pilot's transmission and go out on
the first event at or after their due time.
"""

import itertools
import json
import logging
import math
import random
import re
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any

import msgspec

from localtc.sim_api.continuity import FlightContinuity
from localtc.sim_api.continuity import nowhere as menu_position
from localtc.sim_api.geo import bearing_deg, haversine_nm
from localtc.sim_api.geo import dlon as geo_dlon
from localtc.sim_api.ramp import on_ramp
from localtc.airports.world import world_airport
from localtc.atc_core import airlines, chatter, disfluency, local_words, personality, procedures, radio_range, vectors
from localtc.atc_core import region as regions
from localtc.atc_core import online as online_atc
from localtc.atc_core.airport import (
    AirportGeometry,
    TaxiGraph,
    published,
    select_runway,
)
from localtc.atc_core.airport import aircraft_size
from localtc.atc_core.airport import fixes as airport_fixes
from localtc.atc_core.airport import gates as stands
from localtc.atc_core.airport import real_gates
from localtc.atc_core.airport import taxi_guide
from localtc.atc_core.airport.approaches import LOCALIZER as LOCALIZER_KINDS
from localtc.atc_core.airport.approaches import (
    Aircraft,
    Outages,
    choose_approach,
    circle_to,
)
from localtc.atc_core.airport.approaches import every_option as every_approach
from localtc.atc_core.airport.approaches import lettered as lettered_approach
from localtc.atc_core.airport.approaches import options as approach_options
from localtc.atc_core.airspace import Airspace, Area
from localtc.atc_core.flow import FlowMixin
from localtc.atc_core.sequencing import SequenceMixin
from localtc.atc_core.rides import RideMixin
from localtc.atc_core.airport import charted_visuals
from localtc.atc_core.diversion import DiversionMixin, DiversionState
from localtc.atc_core.facilities import (
    Facility,
    airport_facilities,
    area_center,
    center_facility,
    channel_khz,
    is_sector_airport,
    known_as,
    sector_center,
)
from localtc.atc_core.llm import LlmPhraser
from localtc.atc_core.llm.phrase import facts_problem, spoken_as
from localtc.atc_core.llm.triggers import is_question, question_topic
from localtc.atc_core.phase import FlightPhase, PhaseThresholds, PhaseTracker
from localtc.atc_core.phraseology import TemplateLibrary, speech, tongues
from localtc.atc_core.phraseology.tongues import messages
from localtc.atc_core.readback.translate import read_in, to_english
from localtc.atc_core.readback.written import as_read_back, with_expected, with_frequency, with_procedure, with_taxiways
from localtc.atc_core.readback import (
    ChainInterpreter,
    GrammarInterpreter,
    Interpretation,
    InterpretContext,
    Interpreter,
    PendingReadback,
    SayAgainInterpreter,
)
from localtc.atc_core.readback.interpreter import reading
from localtc.atc_core.readback.callsign_check import judge as judge_callsign
from localtc.atc_core.readback.callsign_check import _distance as number_distance
from localtc.atc_core.readback.extract import approach_letter, digits_near, frequencies, runways, same_approach, without_callsign
from localtc.atc_core.readback.intents import start_only, tail_side
from localtc.atc_core.readback.intents import match_intents
from localtc.atc_core.readback.normalize import normalize
from localtc.atc_core.readback.questions import asks
from localtc.atc_core.route import TOD_NM_PER_1000FT, Route, RouteFix
from localtc.atc_core import sim_flights
from localtc.atc_core.session import (
    Clearance,
    Exchange,
    IssuedInstruction,
    SessionSnapshot,
    SessionState,
    snapshot,
)
from localtc.atc_core.values import (
    APPROACH_KINDS,
    Approach,
    Callsign,
    Phrase,
    Wind,
    clean_sim_name,
    spoken_type,
)
from localtc.atc_core.atis import real as real_atis
from localtc.atc_core.airport import closures
from localtc.atc_core.atis import runway_use, spelled
from localtc.atc_core.atis.observation import from_report
from localtc.atc_core.atis.real import with_magvar
from localtc.atc_core.atis.operations import Notice
from localtc.atc_core.vfr import VfrMixin, VfrState
from localtc.atc_core.conditions import BEHIND_LANDING_NM, CROSS_HOLD_NM, EXPEDITE_NM, NO_DELAY_NM, WAKE_DEPARTURE_S, ConditionBook, \
    ConditionsMixin
from localtc.atc_core.holding import HoldsMixin
from localtc.atc_core.gate_requests import GateRequestsMixin
from localtc.atc_core.ground_priority import Arbiter, Decision, Mover, Pilot
from localtc.atc_core.routing import OFF_COURSE_MAX, OFFER_HOLD_S, WEATHER_DIRECT, Amendment, RoutingMixin, _along_leg, _leg_nm, hazards_from
from localtc.atc_core.terrain import TerrainModel
from localtc.atc_core.weather import (
    AtisBoard,
    AtisInfo,
    WeatherTracker,
    components,
    magnetic_wind,
)
from localtc.sim_api import (
    AircraftIdentity,
    PilotReports,
    AtcOperations,
    NoticesReport,
    OnlineAtc,
    OnlineController,
    OpsSnapshot,
    TerrainGrid,
    CabinIncident,
    Airport,
    AirportData,
    ApproachesData,
    ArrivalData,
    DeparturesData,
    AtisReport,
    WeatherReport,
    AtcAlert,
    AtcDecision,
    AtcThinking,
    AtcTransmission,
    AtisBroadcast,
    BusEvent,
    FlightArrived,
    LlmExchange,
    NearbyAirports,
    OwnshipState,
    PhaseChanged,
    PttPressed,
    PttReleased,
    RadioChatter,
    RadioTuned,
    ReadbackEvaluated,
    SimLifecycle,
    TrafficDetails,
    TrafficFlight,
    TrafficSnapshot,
    TrafficTarget,
    Transcript,
)

P = FlightPhase
# "Cancel the emergency", "cancelling mayday", "no longer an emergency", "negative, cancel distress": over.
CANCEL_EMERGENCY = re.compile(r"\b(?:cancel(?:l?ing|led)?|no longer|negative|(?:there is|there's) no|not an?)\b[\w ,.]{0,25}?"
                              r"\b(?:emergency|mayday|distress|pan[ -]?pan)\b"
                              # "Emergency equipment not necessary": nor is the emergency
                              r"|\bemergency (?:equipment|services|vehicles|trucks)\b[\w ,.]{0,20}?\b(?:not|no longer|un)"
                              r"(?: |-)?(?:necessary|needed|required)\b", re.IGNORECASE)
ROUTES_FROM_KEPT = 400  # other aircraft's routes from where they were, kept this many at most
STAR_INTERCEPT_AGL_FT = 3000  # an ILS final joined about this high above the field, where nothing better is known
BACKTRACK_FROM_M = 400.0  # joining the runway this far down it from the threshold ...
BACKTRACK_LEFT_M = 2500.0  # ... with less than this ahead of it: "backtrack runway 10" first, for the full length
OFF_COURSE_ANSWER_S = 600.0  # a pilot's word about the route this long after "say intentions" answers it
WEATHER_HAZARDS = ("sigmet", "airmet")  # areas of weather, which a direct through is given with deviations
KNOWN_FIX_SOUND = 0.8  # ... or whose consonants are this alike as they're said ("cease trail" and CSTRO)
KNOWN_FIX_RATIO = 0.6  # a misheard fix name this like a known one is that one ("knob" and NOBKE: 0.67)
ENTRY_BACK_NM = 30.0  # ... this far back along its track another airspace (or none): it's just come in
OTHERS_TRAFFIC_NM = 6.0  # traffic is called to the other flights this close ...
OTHERS_TRAFFIC_NEAR_NM = 2.0  # ... and only where they'll come this close in the next minute
CENTER_CHECKIN_S = 240.0  # another flight is heard checking in with a centre this soon after coming into its airspace
STAR_FLOOR_MAX_FT = 18000  # a plan's last arrival altitude above this is its predicted profile, not where a STAR ends
# COM1 on an online network's controller: what LocalTC's ATC would have said, it doesn't (``AtcEngine.online_muted``).
ONLINE_QUIET = (AtcTransmission, RadioChatter, AtcThinking, ReadbackEvaluated)
ONLINE_RELEASED_S = 1200.0  # an online airspace that let the flight go isn't proposed again for this long
# The calls to LocalTC's real flights (``traffic_call``), and the controller who makes each.
TRAFFIC_CALLS = {"clearance": "clearance", "pushback": "ground", "taxi_out": "ground", "taxi_in": "ground", "cross": "ground",
                 "handoff_tower": "ground",
                 "give_way": "ground",  # one of LocalTC's held for the pilot crossing ahead of it (ground_priority.py)
                 "lineup": "tower", "takeoff": "tower", "land": "tower", "go_around": "tower", "hold_short": "tower",
                 "vacate": "tower", "handoff_departure": "tower",
                 # the ground vehicles (traffic/vehicles.py): a runway crossed with the tower
                 "vehicle_cross": "tower", "vehicle_hold": "tower", "vehicle_vacated": "tower"}
DEPARTURE_PHASES = {P.PARKED, P.PUSHBACK, P.TAXI_OUT, P.RUNWAY_HOLD, P.TAKEOFF, P.DEPARTURE, P.CRUISE}
PHONETIC_LETTERS = {"alpha": "A", "alfa": "A", "bravo": "B", "charlie": "C", "delta": "D", "echo": "E", "foxtrot": "F",
                    "golf": "G", "hotel": "H", "india": "I", "juliet": "J", "juliett": "J", "kilo": "K", "lima": "L",
                    "mike": "M", "november": "N", "oscar": "O", "papa": "P", "quebec": "Q", "romeo": "R", "sierra": "S",
                    "tango": "T", "uniform": "U", "victor": "V", "whiskey": "W", "xray": "X", "yankee": "Y", "zulu": "Z"}
FREQUENCY_CHANGE = re.compile(r"\b(?:request(?:ing)?|can we|could we|like|want|ready)\b.*\b(?:frequency change|switch(?:ing)?|"
                              r"change|radio|frequency|over|go|contact)\b(?: over)? to (?:the )?"
                              r"(tower|ground|approach|departure|center)\b", re.I)
WEATHER_WORDS = {"weather", "wind", "winds", "metar", "conditions", "visibility", "altimeter", "temperature",
                 "crosswind", "crosswinds", "headwind", "tailwind", "gusts", "gusting", "gusty"}
CROSSWIND_WORDS = {"crosswind", "crosswinds", "headwind", "tailwind"}
ON_COURSE_MIN_NM = 5.0  # a route fix closer than this is behind or abeam already: departure sends it to the next
RESERVED_SQUAWKS = {"1200", "1202", "1255", "1276", "1277", "2000", "4000", "0000"}
PTT_TIMEOUT_S = 90.0  # a PttPressed without a release can't silence ATC forever (a clearance read back takes 33 s: "did you
# copy?" came over the pilot's readback)
NM_M = 1852.0
AIRBORNE_PHASES = {P.DEPARTURE, P.CRUISE, P.ARRIVAL, P.APPROACH}
TAXI_MAP_PHASES = {P.PARKED, P.PUSHBACK, P.TAXI_OUT, P.RUNWAY_HOLD, P.TAXI_IN}  # the taxi route is on the map
# Done with a hold: what a pilot says to be let out of it.
DONE_HOLDING = re.compile(r"\b(do(n'?t| not) need (the |this |a |to )?hold|no longer need|(cancel|out of|leave|exit) "
                          r"(the |this )?hold|back on (track|course|route)|continue (the |our |on )?(course|route)|"
                          r"ready to (continue|proceed)|resume (the |our )?(route|navigation))", re.IGNORECASE)
SILENT_PILOT_S = 30.0  # an instruction unanswered this long: "how do you read?", then once more, then give up
# ... a clearance with its route, level, frequency and squawk, longer: it's written down before it's read back
# (Montreal's "how do you read?" came 30 seconds after one, the pilot about to answer)
SILENT_CLEARANCE_S = 60.0
NUDGE_REPLY_S = 4.0  # after the pilot answers "how do you read", the instruction follows this soon
STALE_READBACK_S = 45.0  # answered with something else and then quiet this long: repeat it once, then stop waiting
MISSED_CHECKIN_S = 45.0  # on the new frequency but quiet this long: the controller calls first
ANSWER_FIRST_S = 30.0  # the controller's own call waits this long at most for its answer to the check-in
# Called in good time (Dubai's "11 o'clock, 3 miles, same direction" was "way too late"), one call a minute at most,
# and the same aircraft not again (made twice, it was called twice 16 s apart)
TRAFFIC_NM, TRAFFIC_ALT_FT, TRAFFIC_REPEAT_S = 8.0, 1200.0, 300.0
TRAFFIC_GAP_S = 120.0  # one call at a time, two minutes apart at least (four calls in five minutes into Fort Lauderdale)
TRAFFIC_CPA_NM, TRAFFIC_CPA_S = 3.0, 240.0  # called when it will pass this close within this long: a factor, not scenery
TRAFFIC_CLOSE_NM = 2.0  # this close and closing: called whatever the geometry
TRAFFIC_SAME_NM = 2.0  # one called this close to where another was called, a moment ago: the same aircraft
TRAFFIC_MIN_KT = 40.0  # slower than this and not on the ground: a sim glitch, not something flying
TRAFFIC_FIELD_NM, TRAFFIC_FIELD_AGL_FT = 5.0, 1000.0  # this low this close to an airport: the tower's, no call
ORIGIN_NEAR_NM = 6.0  # the plan's origin, while the aircraft is this close to it: the flight starts there
ORIGIN_WAIT_S = 20.0  # ... and its data waited for this long before the nearest airport is taken
STANDBY_S = (20.0, 35.0)  # after "stand by for your clearance", the clearance this long later
INITIAL_MIN_FT = 4000  # the initial altitude of an IFR clearance: at least this ...
INITIAL_STEPS_FT = (0, 1000, 2000, 4000, 5000)  # ... a few steps above 3,000 ft over the field ...
INITIAL_MAX_FT = 10000  # ... and no higher than this (unless the field itself is that high)
STANDBY_CHANCE = 1.0  # clearance delivery goes and gets it: "stand by", then the clearance (never at once, pilots said)
CLEARANCE_TURN_S = 45.0  # another flight's clearance keeps delivery busy this long: the pilot asking then is next in line
MAX_TAILWIND_REQUEST_KT = 10.0  # a pilot's runway request is granted up to this much tailwind
MAX_READBACK_ATTEMPTS = 3  # then ATC repeats the instruction once more and stops asking
STT_WAIT_S = 45.0  # with voice input: how long ATC waits after push-to-talk for the transcript (one always comes, empty if
# nothing was said; a long readback on a busy processor took 15 s: "I need a readback of the hold short", being read)
ALTIMETER_DEST_NM = 150.0  # a descent this close to the destination: its altimeter setting; further out, the nearest field's
VECTOR_FROM_NM = 45.0  # approach starts vectoring within this of the field
FAR_ROUND_NM = 25.0  # vectored this far round still to fly: the speeds go by that, not by how close the field is
TOO_HIGH_ON_BASE_FT = 2000.0  # on base: back out to a downwind only this much more than too high
TOO_HIGH_TURN_IN_FT = 800.0  # out on the downwind: turned in once this far under too high
VECTOR_GAP_S = 45.0  # quiet between one vector or speed instruction and the next
DESCEND_GAP_S = 120.0
INTERCEPT_GAP_S = 15.0  # the intercept waits no longer than this after the last instruction
STAR_CLEAR_NM = 10.0  # on a STAR that runs onto the final, or to where the approach starts: cleared for the approach this
# far (along it) from there (25 was 45 miles from Van Nuys' runway, at 13,000 ft with JANNY's 8,000 still to cross)
WHEN_ESTABLISHED = frozenset({"approach.cleared_star_descend_tower", "approach.cleared"})  # tower once on the final
ONWARD_MAX_NM = 25.0  # an approach transition from the STAR's end no longer than this is flown; longer, vectors from there
VECTORED_FROM_STAR = ("EG",)  # ... and never in these countries: the arrival ends at a holding stack, radar vectors from there
STRAYED_NM, STRAYED_S = 3.0, 15.0  # cleared for the approach by its transition, this far off it for this long: vectors
STAR_END_NM = 1.0  # on a STAR that ends off the final: vectors start this close to its last fix
US_EXPECT_MINUTES = 10  # "expect FL350 10 minutes after departure", the FAA's every time
BACKTRACK_LOOK_M = 150.0  # the way in this far on still on the runway, behind the aircraft: a backtrack
RUNWAY_HEADING_DEG = 5  # a vectors SID's published heading this close to the runway's is "fly runway heading"
# Takeoff clearances that leave the flight on a heading: departure (or the centre) turns it on course.
OFF_RUNWAY = re.compile(r"\b(?:off|clear(?:ed)?(?: of)?|vacat\w+|leaving|left|exited|out of)\b[^.?!]{0,16}\brunway\b")
AT_START_M = 800.0  # on the runway this far from its start at most, and slow: not on its way yet
# An approach's kind to its names in the sim's navdata (ApproachesData).
APPROACH_ROUTE_KINDS = {"ILS": ("ils",), "LOC": ("localizer",), "LOC/DME": ("localizer",), "RNAV": ("rnav", "gps"),
                        "RNP": ("rnav", "gps"), "GPS": ("gps", "rnav"), "VOR": ("vor", "vordme"), "VOR/DME": ("vordme", "vor"),
                        "NDB": ("ndb", "ndbdme"), "LDA": ("lda",), "SDF": ("sdf",)}
APPROACH_UNSAID = {"center.descend_via"}  # carries the approach it picked, and doesn't say it
VECTORED_TAKEOFFS = {"tower.takeoff", "tower.takeoff_heading"}
STAR_STEP_LEAD_FT = 2000  # on a STAR: the next step down given this close above the level cleared to (no level-off)
STAR_STEP_GAP_S = 60.0  # ... and no sooner than this after the last
STAR_LOW_NM = 30.0  # on an arrival: below about 5,000 ft above the field only this close to the runway along it
STAR_JOIN_NM = 10.0  # where an arrival meets the final: about this far from the runway
STAR_STEP_AHEAD_NM = 30.0  # ... to the lowest of its restrictions on this far ahead
TOWER_AT_NM = 6.0  # cleared on the intercept, the arrival goes to tower about this far out (plus a margin)  # an altitude step on its own no more often than this
CROSSING_CLEARANCE_M = 90.0  # how close to a hold-short point the clearance to cross comes (200 m came while still
# taxiing out of the gate area: "I wasn't even near it")
GIVE_WAY_NM = 0.15  # traffic this close on the ground is close enough to wait for
GIVE_WAY_MOVING_KT = 3.0  # both have to be moving for one to be in the other's way
GIVE_WAY_AHEAD_DEG = 60.0  # how far off the nose it can be and still be in front
GIVE_WAY_CROSSING_DEG = 45.0  # anything straighter than this is going our way, not across us
GIVE_WAY_GAP_S = 90.0  # quiet between one of these and the next
GIVE_WAY_RUNWAY_M = 30.0  # traffic on a runway, or this close to its edge, is taking off or landing: not in the way
GIVE_WAY_MEET_S = 45.0  # both reach the point where their ways cross within this long ...
GIVE_WAY_MEET_GAP_S = 20.0  # ... and within this long of each other
GIVE_WAY_CLOSEST_M = 80.0  # ... passing closer than this (wing tips 35 m out each side)
GIVE_WAY_TURNING_DEG_S = 3.0  # turning faster than this on the ground: the nose isn't where it's going
GIVE_WAY_SURE_KT = 6.0  # taxiing at least this fast, square across: then the direction is said
HANDOFF_LISTENING_S = 120.0  # the controller who handed a flight off still hears it on the old frequency this long
QUEUE_AHEAD_M, QUEUE_AHEAD_DEG = 350.0, 70.0  # waiting this close in front, near enough dead ahead: in the line ahead
WRONG_RUNWAY_KT, WRONG_RUNWAY_S = 45.0, 2.0  # lined up on another runway than cleared, this slow, this long: tower says so
AT_LINE_M = 60.0  # this near the departure runway's hold line: at it, nobody in front
QUEUE_MOVING_KT = 12.0  # faster than this it's taxiing somewhere, not waiting in the line
QUEUE_STUCK_S = 300.0  # not moved in this long: stuck, not waiting
AT_HOLD_M = 80.0  # this close to a runway's hold line is holding short of it
# Ground hands a departure to tower this far from the end of its taxi route (the hold short), taxiing, with no
# runway left to cross on the way: nearly at the runway, without having to stop at the line first (at 800 m it came
# with most of O'Hare's taxi still to go).
FOLLOW_AGAIN_S = 240.0  # "follow the A320 ahead" once for a line, not for each one in it
FOLLOW_FROM_M = 600.0  # ... and not this near the end of the taxi
TOWER_HANDOFF_M = 300.0
# A de-icing spot pinned on the EFB's gate map ("put a pin where, ATC gives you taxi to it, and when done we request taxi
# to the runway"): ground sends the aircraft to the taxiway or stand nearest the pin, no further than DEICE_PIN_M from
# it; stopped within DEICE_THERE_M of it, it's there (the ramp crew de-ices it: GSX, or their own trucks); taxiing off
# more than DEICE_LEFT_M away, it's done with it.
DEICE_PIN_M = 150.0
DEICE_THERE_M = 50.0
DEICE_LEFT_M = 200.0
DEICE_PHASES = ("PARKED", "PUSHBACK", "TAXI_OUT", "RUNWAY_HOLD")
REAL_ATIS_MAX_AGE_MIN = 90  # a real ATIS older than this (the feed stuck on an old one) isn't the airport's any more
AT_RUNWAY_END_M = 250.0  # ... or this close to its threshold
FINAL_OWNED_NM = 10.0  # this flight on final this close: tower isn't sending anybody else onto that runway
EXIT_CALL_KT = 100.0  # landed and slowing through this: tower says which way off the runway (at 75 an A380 had
# turned off before it was said)
WELCOME_SHARE = 0.5  # how often tower's way off the runway starts "welcome to ..."
EXIT_SIDE_EXTRA_M = 600.0  # an exit on the gates' side taken over the next one, when it's no further on than this
RUNWAY_LOAD_S = 1200.0  # the flights given a runway in the last 20 minutes count against it when spreading them out
MOVING_KT = 2.0  # traffic seen going this fast has somebody flying it
AIRLINE_CALLSIGN = re.compile(r"[A-Z]{3}\d{1,4}[A-Z]{0,2}")  # "SKW5775": an AI flight, even before it moves
REGISTRATION = re.compile(r"N\d[0-9A-Z]{1,4}|[A-Z]{1,2}-?[A-Z]{3,4}|C-?[FG][A-Z]{3}")  # N172LT, G-ABCD, C-FABC
PRIORITY_RELEASE_S = 300.0
RESOLVING_SAID = {"stand": "ground.traffic_pulling_in", "push": "ground.traffic_pushing_back",
                  "reroute": "ground.traffic_rerouting"}  # "continue taxi" said for a give way at most this long after it
PRIORITY_SAY_M = 500.0  # LocalTC's aircraft giving way to the pilot: ground says so this close
HOLDING_SAID_AFTER_S = 3.0
RESOLVING_ONCE_S = 600.0  # what one of LocalTC's is doing to get out of the pilot's way: said once in this long
DETOUR_GRACE_S = 60.0  # going round LocalTC's traffic (or giving way to it): no "off the route" for this long after
LEADER_S = 600.0  # told to follow one: nothing more about giving way to it for this long
SAME_HOLD_M = 350.0  # its way out ending this close to the pilot's: the same runway's holding point
AMEND_OFF_M = 45.0  # off the cleared taxi route this far, going round the traffic ...
AMEND_OFF_S = 8.0  # ... this long: a new route from where the aircraft is
AMEND_AGAIN_S = 60.0
AMEND_AVOID_M = 60.0  # the new route keeps this far from the traffic it went round
STOPPED_AHEAD_M = (30.0, 250.0)  # an aircraft stopped on the path this far ahead gets a caution ...
STOPPED_AHEAD_WIDTH_M = 30.0  # ... when it is this close to the line the aircraft is taxiing along
STOPPED_AHEAD_OFF_ROUTE_M = 120.0  # with no route to follow, only this far along the nose
PARKED_AHEAD_WIDTH_M = 10.0  # a parked aircraft this close to straight ahead of the nose ...
PARKED_AHEAD_S = 4.0  # ... for this long is one the taxi is heading into
# The model missed a call for one of these, and the grammar had nothing: ask it again with time to spare before
# "say again" (which is for when the model couldn't make it out either).
PLAIN_QUESTION_WORDS = 6  # more than this, besides the call-up and courtesy, is asking more than a topic
COURTESY = {"please", "thanks", "thank", "you", "very", "much", "hey", "hi", "hello", "good", "morning", "afternoon",
            "evening", "day", "and", "uh", "um", "er", "sir", "ma'am"}
# Words that ask for more about the topic than its word: "how long is runway 24R" is not "which runway".
QUALIFIERS = {"long", "length", "wide", "width", "far", "distance", "why", "when", "elevation", "surface", "closed", "open",
              "until", "delay", "delays", "busy", "whether", "else", "other", "another"}
HOW_QUALIFIERS = {"many", "much", "big", "high", "old"}  # after "how" ("how many", never "thank you very much")
# Replies the model doesn't reword: nothing to them but the callsign and a word, or already the model's or the data's.
NO_REWORD = {"common.say_again", "common.station_say_again", "common.roger", "common.readback_correct", "common.info",
             "common.unable",
             # (a place in the line has one way of being said: "number two for clearance, stand by" came back "stand by
             # for number two, read back your aircraft type")
             "clearance.standby_number", "clearance.standby"}
READ_YOU = re.compile(r"\b(?:loud and clear|five by five|5 by 5|read(?:ing)? you|have you|got you|hear you)\b", re.I)
GA_PARKING = "ramp_ga"  # the scenery's GA parking kinds (ramp_ga_small, _medium, _large)
TAXI_IN_IDS = ("ground.taxi_to_gate", "ground.taxi_in")  # the taxi to the gate: done once parked at one
ARRIVED_S = 5.0  # stopped at a gate at the destination this long: the flight is over (``_arrived_at_gate``)
DESTINATION_NM = 3.0  # this close to the destination airport's reference point is at it
PLACE_WORDS = {"at", "in", "near", "around", "over"}  # "... at <a place>": here only if the place is
REFUSED = re.compile(r"\W*(?:no|negative|nope)\b", re.IGNORECASE)  # a call that starts by saying no to ATC
# ... or asks for something else: "we want Echo 9 as our gate, please" (taken for a wrong readback of the taxi to D52)
ASKS_FOR = re.compile(r"\b(?:can we|could we|may we|we(?:'d| would) like|we want|we need|request(?:ing)?)\b", re.IGNORECASE)
# The pilot saying ATC's own words back where no readback was owed ("expect the visual 16R, 29.80", "direct CSTRO"): taken,
# and nothing more said. Not with one of these in it: that asks, refuses or reports something.
ECHO_S = 45.0
NOT_AN_ECHO = {"request", "requesting", "unable", "negative", "not", "no", "don't", "can", "could", "may", "like", "need", "want",
               "say", "again", "confirm", "verify", "ready", "holding", "clear", "leaving", "passing", "established", "sight", "looking",
               "going", "mayday", "pan", "instead", "actually", "correction"}
ECHO_INTENTS = {None, "acknowledge", "checkin", "other", "request_direct", "request_altitude", "request_runway", "request_approach",
                "pleasantry"}
ECHO_APPROACHES = {"ils", "rnav", "rnp", "gps", "visual", "localizer", "loc", "vor", "ndb"}
ECHO_FILLER = {"roger", "copy", "wilco", "and", "the", "a", "for", "to", "we", "we'll", "will", "okay", "ok", "on", "at", "of", "with",
               "thanks", "thank", "you", "that", "s"}
# A model's reply that only takes the call as heard: never while a readback is still owed
ONLY_TAKEN = re.compile(r"^(?:roger|copy|copied|copy that|copy all|understood|ok(?:ay)?|got it|thanks?(?: you)?)[.! ]*$", re.I)
# The pilot can't go direct there: the fix isn't in their flight plan, or just "unable"
CANT_DIRECT = re.compile(r"\b(?:unable|negative|(?:do|does|did)(?:n'?t| not) have|not in (?:our|the|my)|no such|not on (?:our|the|my))\b", re.I)
TAIL_ASKED = re.compile(r"\b(?:request\w*|like|can|could|may|need|want|prefer|instead|negative|unable|rather)\b.*\btail\b(?! (?:number|wind))", re.I)
TAIL_RIGHT_HEARD = {"roger", "rubber", "rider", "ride", "rice", "write", "rate", "wright", "rite", "bright"}
TAIL_LEFT_HEARD = {"lift", "laughed", "loft", "let", "laugh", "lef"}
TAIL_QUERY_S = 60.0  # "tail left or tail right?": a side on its own is the answer for this long
DIRECTS = ("common.direct", "common.direct_deviations", "common.direct_now")
HOLDING_SHORT = re.compile(r"\bhold(?:ing)? short\b", re.I)
WAY_IN_ASKED = re.compile(r"\b(?:taxi|gate|stand|parking|ramp|terminal)\b", re.I)
GOING_FLYING = re.compile(r"\b(?:ready|take ?-?off|departure|depart)\b", re.I)
PARALLEL_DEG = 15.0  # a runway this near the landing runway's heading is its parallel
CANCEL_WORDS = {"disregard", "cancel", "scratch", "abort", "withdraw", "belay"}  # "disregard the request for the descent"
CANCEL_FILLER = {"this", "that", "transmission", "last", "call", "my", "the", "sorry", "current", "previous", "one", "it"}
CANCEL_WINDOW_S = 180.0  # an altitude change given for the pilot's request can be taken back this long after
CUT_OFF = re.compile(r"\w[-\u2014\u2013]\s*$")  # speech-to-text's mark for a word cut off at the end: "but sh-"
NEARBY_TRAFFIC_NM = 0.5  # "any traffic around?" on the ground: what's taxiing this close
# The facts the phrasing model is given only when the pilot's words are about them (``_facts``).
FACT_TOPICS = {
    "lengths": {"long", "length", "wide", "width", "feet", "size", "longest", "shortest"},
    "notices": {"closed", "closure", "closures", "open", "notam", "notams", "notice", "notices", "construction",
                "restricted", "restriction", "works", "maintenance", "affecting", "available", "unavailable"},
    "elevation": {"elevation", "high"},
    "runways": {"landing", "departing", "departures", "arrivals", "parallel", "runways", "simultaneous", "using"},
    "traffic": {"traffic", "aircraft", "plane", "planes", "busy", "ahead", "queue", "line", "behind"},
    "pushback": {"tail", "tails", "tailing", "push", "pushback", "pushing"},
    "squawk": {"squawk", "code", "transponder"},
    "terrain": {"terrain", "mountains", "mountain", "minimum", "minimums", "safe", "msa", "mva", "ground", "high", "hills",
                "obstacles", "obstacle"},
    "ride": {"ride", "rides", "chop", "choppy", "turbulence", "bumpy", "bumps", "smooth", "smoother", "pirep", "pireps", "icing",
             "ice", "tops", "reports"},
    "clearance": {"clearance", "cleared", "confirm", "assigned", "verify"},
}
NEARBY_NM = 20.0  # the departure or destination airport this close: the sim's weather here is its weather
DESTINATION_CUES = {"to", "for", "destination", "into", "towards", "bound"}  # ... the place named after one of these
NOT_A_PLACE = {"flight", "level", "request", "requesting", "clearance", "runway", "with", "information", "feet",
               "thousand", "hundred", "copy", "ready", "please", "filed", "plan", "route"}
DEST_ASKED_S = 180.0  # "say destination": the next call naming an airport this soon is the answer
CALLSIGN_ASKED_S = 60.0  # "say again your callsign" -- the callsign, this soon after: the earlier call was this flight's
CONVERSATION_S = 180.0  # this flight and this controller talked this recently: still the same conversation
CONVERSE_WORDS = 4  # a clear call this long that no procedure fits: in the model's modes, the model replies to it
CONVERSE_CONFIDENCE = 0.6  # ... when speech-to-text was this sure of the words (below: "say again" is the honest reply)
SAID = {"common.say_again": "say again", "common.roger": "roger", "common.pleasantry": "the script's small talk",
        "common.unable": "unable"}
WHAT_WORDED = {"answer": "answer", "reply": "reply", "decline": "decline"}
UNAVAILABLE = Phrase("unable, that information is not available", "unable, that information is not available")
# Words that put a question somewhere else, or later, than the sim's data here and now.
ELSEWHERE = {"route", "enroute", "en", "along", "ahead", "destination", "forecast", "forecasted", "tomorrow", "later",
             "there", "at", "in", "near", "around", "over", "arrival", "arriving"}
CONVERSATIONAL_TRIGGERS = {"question", "out_of_grammar", "parser_failure", "low_confidence", "ambiguous", "compound",
                           "self_correction", "hesitation", "callsign", "non_numeric", "out_of_phase", "digits_unsure"}
LONG_STATEMENT_WORDS = 8  # a call this long that nothing understood is the pilot talking, not a garbled readback
CHATTER_QUIET_S = 12.0  # the frequency quiet this long before somebody else talks
CHATTER_QUIET_TRAFFIC = 3  # this much traffic about (or less): the controllers' usual pace (chatter.GAP_S) ...
CHATTER_RETRY_S = 15.0  # nobody there to talk to: looked again this soon
CHATTER_BUSIEST = 0.25  # ... more of it, the gaps that much shorter, down to this share of it
CHATTER_BUSY_NM = 40.0  # an airport's traffic: this close to it
CHATTER_TURN_S = 1.5  # between the controller's call and the other aircraft's readback
RANGE_TOLD_S = 60.0  # "out of range" said no more often than this per station
# What the language model is shown of the recent past: ATC's last line to this flight on this frequency, and the
# traffic ATC called, only this recent. Older is another moment (a Center sector revisited an hour later).
MODEL_LAST_ATC_S = 300.0
MODEL_RECENT = 4  # exchanges on this frequency the model is shown
MODEL_TRAFFIC_S = 180.0
CHECKIN_ACK_S = 120.0  # an altitude report this soon after the controller spoke is only acknowledging it
AIRBORNE_KT = 80.0  # another aircraft this fast is flying, whatever the sim says of it
SURFACE_WIND_AGL_FT = 300.0  # above this, a tower's wind is the airport's, not the aircraft's own
PUSH_READBACK_S = 90.0  # the push approved this recently: the pilot repeating it is its readback, not a request
HANDOFF_ACK_WORDS = {"roger", "wilco", "switching", "over", "good", "day", "night", "bye", "goodbye", "cheers", "thanks",
                     "later", "long", "contact", "contacting"}  # "so long", "good day", "over to Toronto"
TAXI_SETTLE_S = 20.0  # the first seconds of the taxi out of a pushback: heading still swinging
STAND_CLEAR_M = 25.0  # this close to a parking spot, the aircraft is still at (or just off) its gate
GO_AROUND_NM = 1.5  # short final: an aircraft still on the runway means going around
GO_AROUND_THEN_S = 8.0  # tower's "go around", then this long after, the heading, altitude and frequency
GO_AROUND_LATE_NM = 0.8  # ... one on it still moving (slowing to turn off) is given until this close in to be off it
RUNWAY_MOVING_KT = 5.0
STAR_KEEPS_UP_NM = 25.0  # a restriction on the arrival this far ahead at most keeps the aircraft up where it is
STAR_LEVEL_SLACK_FT = 300.0  # ... at its level to within this
TURNING_OFF_DEG = 20.0  # on the runway, its nose this far off the runway's line (and moving): turning off it
TURNING_OFF_CLEAR_M = 600.0  # ... and off it in time when this far down the runway, or this one this far out
# Landing traffic this close on final and a departure waits for it: 4 nm (about 90 s at approach speed)
# with the runway empty, 6 nm when it first has to be vacated, 2.5 nm once lined up and ready to roll.
DEPARTURE_ARRIVAL_NM, OCCUPIED_ARRIVAL_NM, LINED_UP_ARRIVAL_NM = 4.0, 6.0, 2.5
# ... those miles at most: by time, the arrival this many seconds from the threshold (a jet's 4 nm at 140 kt is 100 s;
# a light aircraft at 90 kt is that far off at 2.5 nm), and never closer than GAP_MIN_NM
DEPARTURE_ARRIVAL_S, OCCUPIED_ARRIVAL_S, LINED_UP_ARRIVAL_S = 100.0, 150.0, 65.0
GAP_MIN_NM = 2.0
LIFTED_OFF_S = 40.0  # off the ground this soon after rolling fast along it: lifting off, not landing
FLOW_KT = 50.0  # traffic this fast along a runway, low over it or on it, is taking off or landing on it
FLOW_WINDOW_S = 1200.0  # the traffic's runway direction from the takeoffs and landings seen in this long ...
FLOW_MOVES = 2  # ... at least this many of them, and twice as many that way as the other
CLIMBING_FPM = 300.0  # traffic climbing faster than this low over a runway has just taken off
OVER_RUNWAY_FT = 500.0  # airborne this low over a runway: landing on it (or just off it), the runway isn't free
LANDING_ZONE_M = 1800.0  # the part of the runway a landing uses: traffic further on and moving is off it in time ...
RUNWAY_VACATING_KT = 15.0  # ... at this speed or more
CROSSING_ARRIVAL_NM = 2.5  # traffic this close in on a runway that crosses the departure runway goes first
# Lining up behind a departure still on the runway: not with an arrival this close in that would be over the threshold
# before this one could go (the one ahead's roll and this one's, LINE_UP_ROLL_S, the wake time behind a heavier one, and
# LINE_UP_SPARE_S to spare). Held short instead, and the arrival lands first.
LINE_UP_LOOK_NM, LINE_UP_ROLL_S, LINE_UP_SPARE_S = 12.0, 75.0, 30.0
ROLLING_KT = 20.0  # on the ground at this speed or more: rolling along a runway, not taxiing
ROLLING_ONTO_S = 30.0  # rolling onto the departure runway within this long: it isn't free
OWED_READBACK_S = 60.0  # the pilot's readback waited for this long before ATC talks to the other flights
# The calls to LocalTC's traffic that can't wait for the pilot's readback (a go-around, a hold short for this flight).
URGENT_TRAFFIC_CALLS = ("go_around", "hold_short")
CLEARANCE_STANDBY_S = (6.0, 14.0)  # another flight's "stand by for your clearance", then its clearance this much later
def _vehicle_callsign(ident: str) -> Callsign:
    """A ground vehicle's callsign from the traffic's "VEH:Ops:2": "Ops 2" on the radio."""
    _, telephony, number = (ident.split(":") + ["", ""])[:3]
    return Callsign(ident=f"{telephony.upper().replace(' ', '')}{number}", telephony=telephony, flight_number=number)


JOIN_PHASES = (P.DEPARTURE, P.CRUISE, P.ARRIVAL, P.APPROACH, P.LANDING, P.TAXI_IN)  # LocalTC started with these
JOIN_SETTLE_S = 20.0  # joined in flight: the level it's at read again this much later (the altimeter settles as it loads)
JOIN_TERMINAL_NM = 40.0  # joined in flight this close to an airport, and below JOIN_TERMINAL_FT: its departure/approach
JOIN_TERMINAL_FT = 18000.0
JOIN_TOWER_NM = 12.0  # ... this close on its final: its tower
ATIS_HELD_NM = 10.0  # a new ATIS turning the runways round waits for the pilot's departure to be this far away ...
ATIS_HELD_S = 20 * 60.0  # ... or their approach flown, this long after it was cleared at most
ATIS_HELD_TAILWIND_KT = 10.0  # ... unless their runway has more tailwind than this by now
LOST_APPROACH_NM = 25.0  # cleared for the approach, not on it, flying away from the field this far out ...
LOST_APPROACH_S = 60.0  # ... for this long: taken back to be vectored for it again
REAL_ATIS_WAIT_S = 120.0  # [atc] atis_source "real": this long for the real ATIS or METAR before the sim's weather is used
# A call heard on the frequency just left (the pilot switched a few seconds late, or before Whisper had their words):
# answered by the controller handed to when the pilot gets there before the reminder is said, this long after it.
CALLED_EARLY_S = 30.0
HELD_GAP_S = 180.0  # held short this long for landing traffic, LocalTC's arrivals leave the departure a gap
# A request to go up, whatever number is in it ("request altitude increase", "request higher").
ASKS_HIGHER = re.compile(r"\b(?:increase|higher|climb)\b", re.IGNORECASE)
LEFT_BEHIND_S = 300.0  # a controller handed off from this long ago is still the one hearing its readback and reminders
VOICES_BEHIND_S = 4.0  # the voices this far behind: no more of the other flights' calls for now
BREAK_CHAIN_MORE = 0.4  # ... and after a "break, break", another one straight on (up to ``BREAK_CHAIN_MAX`` in a row)
BREAK_CHAIN_MAX = 3
BREAK_CHAIN_SHARE = 0.3  # on a busy frequency, this share of the other flights' calls come two at once: "break, break"
BREAK_S = 20.0  # an urgent call this soon after ATC's last words to the pilot: "break break", and no readback waited for
# Of the other flights' calls that start with them (a clearance, a push, a taxi, ready for departure, a final), the
# share where they call first: it was always the controller first ("why isn't the traffic asking for something?").
TRANSITION_FT_MIN = 10000.0  # above this, other flights' levels are flight levels (pressure altitudes)
STANDARD_ABOVE_FT = 18000.0  # up here every altimeter is on standard, whatever the sim says is set (``pressure_altitude``)


def pressure_altitude(own: OwnshipState) -> float:
    """The aircraft's pressure altitude: what it reads on standard. Above ``STANDARD_ABOVE_FT``, what it reads: an
    Airbus on STD kept its QNH (30.09) in the sim's setting at FL390, and every other flight's level came out 170 ft
    off (a 737 at FL390 called "FL410", and placed 170 ft above the user)."""
    if own.alt_indicated_ft >= STANDARD_ABOVE_FT or not own.altimeter_setting_inhg:
        return own.alt_indicated_ft
    return own.alt_indicated_ft - (own.altimeter_setting_inhg - 29.92) * 1000.0
PILOT_FIRST = 0.7
CHATTER_REUSE_S = 150.0  # another flight heard again on the same frequency after this long (approach works each a few times)
CHATTER_REUSE_MAX = 4
PLACED_HEADING_DEG = 90.0  # heading in towards the final within this of its course: placed for the approach
FAR_LOCAL_NM = 80.0  # an airport's tower, ground or clearance this far off in the air: not the one on the frequency
FAR_APPROACH_NM = 200.0  # ... its approach or departure
AIRLINER_SPAN_M = 28.0  # this wide or wider (an A220, a 737, a 757): parked at a gate, whatever its callsign
NO_CONTACT_S = 60.0  # a traffic call this recent: "unable" (can't see it) is the answer to it
NAMED_AIRPORT_NM = 60.0  # an airport named in flight with no destination: this close, it's where the flight is going
NAMED_WAIT_S = 600.0  # ... and one the sim hasn't sent yet: its data looked for this long after it was named
# Words of an airport's name other airports have too (with GENERIC_AIRPORT_WORDS): "Claremore Regional" is named by
# "Claremore".
SHARED_NAME_WORDS = {"airpark", "city", "downtown", "army", "station", "lake", "north", "south", "east", "west", "valley",
                     "river", "fort", "saint", "island", "harbor", "harbour", "heliport", "seaplane", "base"}
STOP_KT = 80.0  # on the takeoff roll below this, tower stops it for an aircraft about to be on the runway ahead
LANDING_BEHIND_M = 1500.0  # landed traffic ahead this far down the runway as this one crosses the threshold: spaced
# (about 5,000 ft: between the FAA's 4,500 and 6,000 ft for jets landing behind each other; the positions are seconds old)
KT_TO_MS = 0.514444
RUNWAY_CLEAR_KT = 40.0  # faster than this on the runway and it is getting off it
SEQUENCE_NM = 12.0  # where the landing order is given
SEQUENCE_ALT_FT = 3000.0  # traffic within this of our altitude counts as being on the same final
MAX_ENDURANCE_MIN = 20 * 60  # beyond this the numbers are not telling us anything useful
EMERGENCY_LAND_NM = 25.0  # with an emergency running, tower clears the landing from this far out
# With an emergency running: wanting to be on the ground, wherever that is.
WANTS_DOWN = re.compile(r"\b(?:need|needs|want|wants|have|got|must|request|requesting|intend|intentions?|intensions?)\b.{0,24}\bland\b"
                        r"|\bland(?:ing)?\b.{0,16}\b(?:immediately|now|asap|possible)\b|\bimmediate land|\bemergency landing", re.IGNORECASE)
NOT_AN_ANSWER = re.compile(r"\b(?:information|that's|not) not available\b|\bunable\b.*\bnot available\b", re.IGNORECASE)
SOULS_SAID = re.compile(r"\b(\d[\d,]*)\s+(?:souls?|people|persons?|passengers?|pax|pob)\b", re.IGNORECASE)
FUEL_SAID = re.compile(r"\b(\d[\d.,]*(?:\s+(?:tons?|tonnes?|kilos?|kg|pounds?|lbs?|minutes?|hours?))?)\s+(?:of\s+)?fuel\b", re.IGNORECASE)


def _emergency_details(text: str | None) -> dict[str, str]:
    """Souls and fuel where the pilot said them, whoever read the call: "9 tons of fuel left and 150 souls on board" got asked for them."""
    out: dict[str, str] = {}
    if text and (souls := SOULS_SAID.search(text)):
        out["souls"] = souls.group(1)
    if text and (fuel := FUEL_SAID.search(text)):
        out["fuel"] = fuel.group(1)
    return out

INCIDENTS = {"medical": ("a medical emergency on board", "paramedics"), "unruly": ("a disruptive passenger", "police"),
             "smoke": ("smoke in the cabin", "the fire crews"), "suspicious": ("a security concern on board", "security"),
             "lavatory": ("a cabin system fault", "maintenance"), "gate_assist": ("a passenger needing assistance", "the assistance team")}
MIN_TURN_DEG = 12.0  # a smaller correction isn't worth a transmission
RUNWAY_WAITING_M = 120.0  # an aircraft stood this near a runway's hold line is waiting for it
WAITING_KT = 8.0  # ... or creeping up to it
RUNWAY_FINAL_NM = 10.0  # ... one this far out on its final is using it
RUNWAY_BUSY = 4  # this many using a runway at once: tower crosses it, not ground
RUNWAY_IN_USE = 1  # ... one the ATIS has in use: one is enough
NO_DELAY_FROM_NM = 7.0  # another flight cleared for takeoff with an arrival this close in on the runway: "no delay"
SMALL_TURN_DEG = 25.0  # a vector that turns the flight less than this isn't worth a call yet (the turn onto the final is)
REVECTOR_DEG = 20.0  # a new vector has to differ from the one already given by at least this much
SPEED_CONTROL_MIN_KT = 175.0  # slower than this and there is nothing to manage
SPEED_SPACING_NM = 10.0  # approach slows an arrival only with another this close ahead of it (250 below 10,000 apart)
SPEED_SOON_NM = 8.0
SPEED_GATES = ((30.0, 250, "speed250"), (25.0, 210, "speed210"), (12.0, 180, "speed180"), (8.0, 160, "speed160"))
# Speeds are the pilot's own unless there's a reason: 250 knots below 10,000 feet (the rule) and the slower ones for
# traffic landing ahead (another aircraft this close to the airport, nearer it and lower). Slowing every arrival to
# 210 and 180 with nobody around was "unrealistic".
SPEED_LIMIT_BELOW_FT = 10000.0
ONE_STOP_FT = 6500  # an arrival's one altitude this far above the field at most: higher, the ground steps it down
DESCENT_LEAD_MIN = 3.0  # the descent is cleared this long before the top of descent, at the current groundspeed
# Joining the final: within this of the extended centreline, this far out or less, pointing no further off
# the final course than this (so a base leg counts and a downwind doesn't).
JOIN_LATERAL_NM, JOIN_FINAL_NM, JOIN_HEADING_DEG = 3.0, 20.0, 100.0
ATIS_CHECK_S = 30.0  # how often the flight's ATIS are brought up to date
ATIS_KINDS = ("atis", "awos", "asos")


def automated_only(geo: AirportGeometry) -> bool:
    """The airport's weather is broadcast by an AWOS or ASOS, with no ATIS."""
    kinds = {f.kind for f in geo.airport.frequencies}
    return "atis" not in kinds and bool(kinds & {"awos", "asos"})
REPEAT_WINDOW_S = 180.0
# A takeoff given up on the runway, as pilots say it, and where they're leaving the runway: "onto Juliet", "via J3"
REJECTED_TAKEOFF = re.compile(r"\b(?:reject(?:ed|ing)?|abort(?:ed|ing)?|stopping)\b(?:\W+\w+){0,2}?\W+take ?-?off\b|\breject(?:ed|ing)\b", re.I)
REJECT_ONTO = re.compile(r"\b(?:onto|via)\s+([a-z]+)(?:\s?(\d{1,2}))?\b", re.I)
CONFIRM_WORDS = {"confirm", "confirming", "verify"}  # a readback repeated within this long of the instruction is just a repeat
AIRPORT_CONTROLLERS = ("ground", "tower", "clearance", "delivery", "ramp", "apron")  # one airport's own
SEQUENCE_MIN_KT = 40.0  # slower than this, nothing is on final (an aircraft parked a few feet up isn't)
LINED_UP_NM = 4.0  # this close on a runway's final, the pilot has chosen it
LANDING_CLEARANCE_NM = 6.0  # tower clears a quiet pilot to land by this distance on final
CONTINUE_EVERY_S = 120.0  # "continue, traffic vacating" no more often than this
OPS_EVERY_S = 30.0  # ``AtcOperations`` (for the maps) this often at least, while the terrain is known
LOW_ALTITUDE_EVERY_S = 120.0  # "low altitude alert" no more often than this
LOW_ALTITUDE_FINAL_NM = 10.0  # on the final approach inside this: the procedure's own terrain clearance
LOW_ALTITUDE_FIELD_NM = 6.0  # this close to the field, cleared for the approach or climbing out of it: no alert
LOW_ALTITUDE_MARGIN_FT = 300  # this far below the minimum altitude before the alert
PUSHBACK_LEG_M = 30.0  # the route this far on from where the push ends says which way the aircraft has to face
PUSHBACK_LOOK_M = 40.0  # how far along the taxi route to look for the direction the tail should go
PUSHBACK_BEHIND_DEG = 155.0  # a route point this far round is behind the tail: it doesn't say left or right ...
PUSHBACK_LOOK_FAR_M = 150.0  # ... unless nothing nearer does
PUSHBACK_STRAIGHT_DEG = 25.0  # the route this close to straight ahead: push straight back
HEADING_TURN_S = 40.0  # time to turn onto a heading given before it's checked
HEADING_OFF_DEG = 30.0  # further off it than this ...
HEADING_OFF_S = 20.0  # ... for this long: "check heading"
HEADING_CHECKS = 2  # said this often for one heading, then left
ALTITUDE_CHECKS = 2  # "check altitude" this many times for one assigned altitude, then something else
MAX_OFFERED_FT = 41000  # the highest level ATC gives a flight asking for higher
RUNWAY_CHANGE_MIN_NM = 25.0  # the destination's runway in use changed: said to an arrival further out than this
RUNWAY_CHANGE_TAILWIND_KT = 3.0  # a new runway in use while taxiing out: a new route if the old one has this
DEPARTURE_LOW_FT = 5000  # below this and within DEPARTURE_LOW_NM departure keeps the flight, whatever its outline
DEPARTURE_LOW_NM = 15.0
DEPARTURE_TOP_FT = 17000  # departure climbs a flight this high and no higher: the centres above do the rest
# ... in steps: on radar contact a few thousand feet above the clearance's altitude, and the next as the flight nears
# each one (a flight still climbing to 5,000 was given 17,000 straight away, the same every time). Each controller and
# flight its own, so no two departures climb alike.
DEPARTURE_STEPS_FT = (6000, 8000, 10000, 12000)  # (3,000 at a time: "too small, would really congest the ATC")
DEPARTURE_REACHING_FT = 2000  # this close below its altitude (climbing), a departure gets the next step at once
CENTER_STEPS = (23000, 24000, 26000, 28000)  # a centre's usual intermediate level on the way up (one each)
CENTER_STEP_GAP_FT = 4000  # ... when the cruise is at least this far above it
CLIMB_REACHING_FT = 3000  # within this of the level given, the next climb is on its way ...
CLIMB_WAIT_S = (0.0, 20.0)  # ... after this long (each centre its own pace), so it doesn't have to level off
DEPARTURE_ENDS_FT = 15000.0  # above this the departure controller hands the climb to a centre
DEPARTURE_ENDS_NM = 40.0  # or this far from the field, whichever comes first
# Calls that never open with "good afternoon": repeats, corrections, alerts, handoffs.
NO_GREETING = ("say_again", "how_read", "read_back", "read_back_hold_short", "negative", "confirm", "traffic", "handoff", "contact", "unable",
               "stopped_ahead", "give_way", "readback_correct", "did_you_copy", "common.info", "common.roger")
TOWER_SWITCH_S = 60.0  # a flight sent to tower that read it back has this long to switch before being sent around
ESTABLISHED_M = 600.0  # this close to a final's centreline, pointing down it, is established on it
# A radar controller's calls that don't wait for the pilot's check-in on a frequency just tuned.
CHECKIN_EXEMPT = ("common.emergency",
                  "common.how_read", "common.radio_check", "approach.go_around", "approach.missed", "common.descend_now")
TOWER_CHECKIN_WAIT_S = 10.0  # on the final, the tower waits this long for the pilot's call before clearing it to land
CHECK_IN_WAIT_S = 30.0  # the tower waits this long for an arrival's call before saying where it is in the sequence
SIDESTEP_NM = 2.0  # lined up on a parallel runway closer in than this: that's the runway it's landing on
# Starting down without a clearance this long or more before the top of descent: not the arrival begun early but
# an aircraft leaving its level ("check altitude"); an A380 gliding down with its engines out, 270 nm from Dubai,
# was told "descend via the VUTE3D"
EARLY_DESCENT_MIN = 20.0
DESCENT_ASK_MIN = 15.0  # a pilot asking for the descent this long before the top of it gets the descent clearance
SECTOR_NEAREST_NM = 150.0  # an airport further away than this names no centre for where the flight is
SECTOR_MIN_S = 1200.0  # shortest time on one enroute centre before being handed to the next
SECTOR_LAST_NM = 250.0  # inside this of the destination the arrival takes over; no more sector changes
SECTOR_DWELL_S = 30.0  # across a real centre boundary this long before the handoff: not skimming it
CROSSING_LINE_NEAR_M = 300.0  # a runway's hold line within this is the one to go by
CROSS_TAKE_BACK_M = (12.0, 110.0)  # cleared across and this far from its line, with traffic coming: held short after all
CROSS_SHORT_FINAL_NM = 1.3  # ... the landing traffic this close in
CROSSING_STRIP_M = 100.0  # this close to a runway's pavement, with no hold line in the airport's data: at the runway
REGION_ARRIVAL_NM = 400.0  # in no FIR we know of, this near the destination: its phraseology
SECTOR_DESTINATION_NM = 400.0  # ... and its centre next
SECTOR_ARRIVAL_NM = 120.0  # ... which still takes the flight this close in
DESCENT_PAST_NM = 25.0  # this far past where it should have started down: ATC says something (15 was no room for a
# top of descent the pilot works out themselves: "there will always be a bit of offset with the TOD in SimBrief")
DESCENT_LATE_NM = 5.0  # ... and on an arrival, this many miles short of what its next altitude needs at 3 miles a thousand
DESCENT_TOLD_EVERY_S = 150.0
DESCENT_GIVEN_GRACE_S = 120.0  # a descent given this recently isn't "ignored" yet
DESCENT_TOLD_MOST = 3
CROSSING_TREND_S = 2.0  # how far apart two looks at the distance to a runway's hold short line are ...
CROSSING_CLOSING_M = 3.0  # ... and how much closer the second has to be: heading for it
SECTOR_BACK_S = 1800.0  # back into the centre left less than this long ago ...
SECTOR_BACK_DWELL_S = 600.0  # ... takes this long in there before it's handed back to
AREA_RECHECK_S = 5.0  # how often the aircraft's position is checked against the airspace outlines
HANDOFF_SPARE_NM = 15.0  # an arrival handed to approach with this much more than its descent needs
APPROACH_CEILING_FT = 17000.0  # inside the destination's approach area and below this, approach takes the arrival
LEVEL_MARGIN_FT = 500.0  # ... or at the level the centre gave it, within this
STEPPED_OFF_S = 300.0  # off to the ATIS (no controller) and back to the same one within this: still with it
GO_AROUND_CLIMB_FPM = 300.0  # going around and climbing faster than this: never "joining the final"
TERRAIN_AHEAD_NM = 10.0  # a heading is given at an altitude clear of the ground this far along it
SAFE_DETOUR_DEG = 30.0  # a vector turned further than this off the pattern's to miss the terrain: a climb instead
GO_AROUND_SETTLE_S = 120.0  # ... nor this soon after the go-around, whatever it's doing
STAR_FIX_REACHED_NM = 2.0  # the arrival's fix it asked to be sent to: there, the arrival's own rules
CONTROLLER_WORDS = {"clearance": "clearance", "delivery": "clearance", "ground": "ground", "tower": "tower",
                    "departure": "departure", "center": "center", "approach": "approach"}

# Which controller handles each pilot request (None: whoever is tuned).
REQUEST_CONTROLLER = {
    "request_ifr_clearance": "clearance",
    "request_pushback": "ground",
    "ready_to_taxi": "ground",
    "ready_for_departure": "tower",
    "report_final": "tower",
    "request_taxi_parking": "ground",
    "clear_of_runway": "ground",
}


@dataclass
class EngineConfig:
    origin: str | None = None  # the plan's: the airport the flight starts from, when the aircraft is there
    # The pilot's own language ("fr"): called in it, ATC answers in it (and goes on in it until called in English);
    # "": English only.
    radio_language: str = ""
    standby_s: tuple[float, float] = STANDBY_S  # after "stand by for your clearance", the clearance this long later
    standby_chance: float = STANDBY_CHANCE  # how often "stand by" comes first (0: the clearance at once)
    destination: str | None = None
    cruise_ft: int | None = None
    callsign: str | None = None  # overrides the sim's ATC ID
    rules: str = "IFR"
    center_name: str = "Seattle"
    center_mhz: float = 125.1
    strict_callsign: bool = False
    chatter: bool = False  # other flights on the frequency now and then (atc_core/chatter.py); the app turns it on
    radio_range: bool = True  # an airport's frequencies reach only so far (atc_core/radio_range.py)
    callsign_check: bool = True  # another aircraft's callsign (or a near miss on a new call): "say again your callsign"
    # Each station a controller of their own (personality.py): their greetings, acknowledgements, corrections, their
    # manner in the model's words and their pace on the voice. Off: the plain greetings and sign-offs only.
    personalities: bool = True
    # People, not scripts: now and then an "uh" in the spoken words (disfluency.py); the app turns it on.
    humanize: bool = False
    regional_wording: bool = True  # each country's English (region.DIALECTS, templates/dialect/)
    shift: int = 0  # which shift is on ([atc] shift): other controllers at every station after a 5-hour break
    seed: int = 0  # 0 = derived from the callsign
    thresholds: PhaseThresholds = field(default_factory=PhaseThresholds)
    response_delay_s: tuple[float, float] = (1.5, 3.0)
    min_gap_s: float = 8.0  # quiet time before an automatic ATC call
    await_transcripts: bool = False  # voice input: a transcript follows each push-to-talk release
    speech_s_per_char: float = 0.0  # voice out: how long speech takes; the frequency is busy meanwhile (0: instant)
    unscripted: bool = True  # ATC starts things too: traffic, altitude checks, "how do you read", stand by
    approach: str = "auto"  # "auto": what the airport publishes, the weather and the aircraft allow
    sid: str | None = None  # departure procedure from the flight plan, named in the IFR clearance
    star: str | None = None  # arrival procedure from the flight plan: "descend via" it
    dep_runway: str | None = None  # the flight plan's runways: given only with enforce_fpln_runways
    arr_runway: str | None = None
    enforce_fpln_runways: bool = False  # off: the runway in use (ATIS, else wind); on: the plan's
    traffic_runways: bool = True  # the runway in use the way the sim's own traffic is going (``_watch_runway_flow``)
    airport_fixes: str | None = None  # the pilot's own airport_fixes.toml, over the shipped one
    route: tuple[RouteFix, ...] = ()  # the plan's fixes: when the climb ends, where the descent begins
    transition_ft: int = 0  # 0 = the region's transition altitude (atc_core.region); otherwise this everywhere
    phraseology: str = "auto"  # "auto": FAA or ICAO by where the controller is; or "faa" / "icao" always
    notams: bool = False  # notices on the ATIS, which ATC works to (the app's default is on: [atc] notams)
    squawk_per_flight: bool = True  # the squawk differs each flight; off: from the callsign alone (older recordings)
    atis_source: str = "hybrid"  # sim, real, hybrid (``_atis_inputs``)
    destination_weather: bool = True  # a far airport's runway from its weather or calm; off: the wind here (older ones)
    gate_radius_m: float = 30.0  # this close to a gate or parking spot at the destination is parked at it (``arrived``)
    # The online network flown beside LocalTC ("vatsim", "ivao"; "": LocalTC's ATC alone): with COM1 on one of its
    # controllers covering the aircraft, LocalTC's ATC is quiet; the pilot is told when one covers the airspace.
    online_network: str = ""


@dataclass
class _Scheduled:
    due: float
    instruction_id: str
    slots: dict[str, Any]
    facility: Facility
    clearance: str | None = None
    handoff_to: Facility | None = None
    expects_readback: bool = True
    on_issue: Callable[[], None] | None = None
    note: Phrase | None = None  # said after the instruction: weather, the ATIS, a caution
    reply: bool = False  # an answer to the pilot (goes out with the sim paused; ATC's own calls wait)
    worded_by: str = "template"  # "model": ``worded`` is the language model's words for it (checked), said instead
    worded: Phrase | None = None  # ... without the callsign, which the template gives
    lead: Phrase | None = None  # said first, after the callsign: "sorry, Gate 403 is occupied"
    repeat: bool = False  # said again when asked: in other words than the first time
    held: bool = False  # waited for the pilot's check-in on the frequency (AtcEngine._waits_for_checkin)


def t_told(told: dict[str, float], key: str, t: float) -> bool:
    """Whether ``key`` may be told now (``RANGE_TOLD_S`` since the last time), marking it told if so."""
    if t - told.get(key, -math.inf) < RANGE_TOLD_S:
        return False
    told[key] = t
    return True


def _path_nm(fixes) -> float:
    """A path's length, fix to fix: the ones with a place (an approach transition's leg from the sim's navdata can have
    none, a course or an altitude to fly: it failed on every position, ATC silent for the rest of the flight)."""
    placed = [f for f in fixes if f.lat is not None and f.lon is not None]
    return sum(haversine_nm(a.lat, a.lon, b.lat, b.lon) for a, b in zip(placed, placed[1:]))


class AtcEngine(VfrMixin, DiversionMixin, ConditionsMixin, HoldsMixin, RoutingMixin, FlowMixin, SequenceMixin, RideMixin, GateRequestsMixin):
    def __init__(
        self,
        config: EngineConfig | None = None,
        *,
        library: TemplateLibrary | None = None,
        interpreter: Interpreter | None = None,
        phraser: LlmPhraser | None = None,
    ) -> None:
        self.cfg = config or EngineConfig()
        self.route = Route(self.cfg.route)
        self.airspace = Airspace.load()
        self._area_cache: dict[str, tuple[float, Any]] = {}  # lookups, reused for AREA_RECHECK_S of sim time
        self.libraries = {"faa": library or TemplateLibrary.load(), "icao": TemplateLibrary.load(style="icao")}
        # The language ATC speaks with the pilot now: "" English, else the one they last called in ([atc] language).
        self.radio_language = ""
        self._said_in = ""  # the language of the call being answered ("": English)
        self._said_text = ""  # ... and its words as they were said, for the language model
        self.region = regions.FAA  # the phraseology region of the current step (see _region)
        self.vfr = VfrState()  # what a VFR flight asked for (atc_core/vfr.py)
        self.diversion = DiversionState()  # the airports around, and a diversion (atc_core/diversion.py)
        self.interpreter = interpreter or ChainInterpreter(GrammarInterpreter(), SayAgainInterpreter())
        self.phraser = phraser  # words replies that have no template; None: they get "unable"
        self.state = SessionState()
        flight = self.state.flight
        flight.rules = self.cfg.rules
        flight.destination = self.cfg.destination.upper() if self.cfg.destination else None
        flight.cruise_ft = self.cfg.cruise_ft
        if self.cfg.callsign:
            flight.callsign = Callsign.named(self.cfg.callsign)
        self.tracker = PhaseTracker(destination=flight.destination, cruise_ft=flight.cruise_ft, thresholds=self.cfg.thresholds)
        if self.cfg.airport_fixes:  # the pilot's own corrections to the sim's airport data
            self.tracker.context_builder.fixes = airport_fixes.load(self.cfg.airport_fixes)
        self.facilities: list[Facility] = []
        self.airport_requests: list[str] = []  # airports the engine needs; the service fetches them
        self._origin_asked_t = 0.0  # when the plan's origin was asked for
        # The real gates of an airport (``localtc.gate_data``), or None while unknown; None: the scenery's names only.
        self.gate_source: Callable[[str], real_gates.GateData | None] | None = None
        self._taxiways_named: set[str] = set()  # airports whose unnamed taxiways were named from the real ones
        self._taxi_in_route: tuple[str, ...] | None = None  # the route to the gate ground gave, said again if asked
        self._gates_taken: set[int] = set()  # gates the pilot said (or the traffic showed) are taken: not given again
        self._atis_told: set[tuple[str | None, str]] = set()  # (airport, letter) ATC has told the pilot is current
        self._requested: set[str] = set()
        self._scheduled: list[_Scheduled] = []
        self._rng: random.Random | None = None
        self._was_on_runway: bool | None = None  # None until the first tick
        self._ptt_since: float | None = None  # set while the pilot holds push-to-talk
        self._stt_since: float | None = None  # set from push-to-talk release until its transcript arrives
        self._tx_mhz: float | None = None  # the frequency the pilot keyed the mic on
        self.ramp_mhz: float | None = None  # the ground crew's frequency, when there's a ground crew: not ATC's to answer
        self._ramp_tuned = False
        self._radio_busy_until = -math.inf  # voice out: until ATC (or the copilot) has finished speaking
        self._paused_at: float | None = None  # when the sim was paused (its pause is no silence on the frequency)
        self._departure_override: str | None = None  # a departure runway the pilot asked for
        self._closed_pieces: dict[tuple, frozenset[int]] = {}  # (airport, closed segments): the taxi paths they close
        self._arrival_landing: tuple[str, ...] | None = None  # the destination ATIS's landing runways, last seen
        self._own_runway: dict[tuple[str, bool], str] = {}  # (airport, departing): the runway worked out for this flight
        # (airport, callsign, landing): the runway another flight was given and when (``runway_for``)
        self._others_runway: dict[tuple[str, str, bool], tuple[str, float]] = {}
        self._approach_kind: Approach | None = None  # an approach the pilot asked for (and got)
        self._going_around = False
        self._go_around_t = -1e9
        self._star_asked: tuple[str, float, float] | None = None  # the arrival asked for: sent direct to this fix
        self._traffic: dict[int, TrafficTarget] = {}
        # What the sim's own AI says of its aircraft (TrafficDetails): its flight, state, runway, stand, frequency
        self._flights: dict[int, TrafficFlight] = {}
        # LocalTC's own traffic (its object ids): the controllers talk to those flights as the real ones do things
        # (``traffic_call``), never about them from the chatter's guesses (a made-up parked aircraft was told to push).
        self.managed_traffic: set[int] = set()
        self.static_traffic: set[int] = set()  # ... of them, the ones only parked at a gate, no real flight's
        # How many seconds the voices are behind what's been said, and a line of the others' known before it's due (its
        # voice made ahead): the app's voices
        self.voices_behind: Callable[[], float] = lambda: 0.0
        self.said_ahead: Callable[[RadioChatter], None] = lambda line: None
        self.copilot_ahead: Callable[[str], None] = lambda text: None  # ... and the copilot's
        self._ground_movers: list[Mover] = []
        self._leaders: dict[int, float] = {}  # the ones the pilot was told to follow out, and when
        # The parking spots LocalTC's traffic has an aircraft on or is about to make one on, by airport: never given
        # as this flight's gate (it was, and filled a minute later: "gate no longer available")
        self.planned_stands: Callable[[str], set[int]] = lambda icao: set()
        # The live traffic's routes by callsign (the traffic's flight book: origin and destination), for the levels the
        # other flights are given on the radio; None: not known
        self.route_of: Callable[[str], Any] | None = None
        self._traffic_nm: dict[int, float] = {}  # distance at the previous snapshot, to see who's closing
        self._traffic_called: dict[int, float] = {}  # object id -> when ATC last called it
        self._last_traffic: tuple[float, str] | None = None  # (when, "2 o'clock, 3 miles, ...") of the last call
        self._tuned_since = 0.0
        self._stepped_off: tuple[str, float, float] | None = None  # (station, its _tuned_since, when) left for no one
        self._last_handoff: tuple[float, Facility, Facility] | None = None  # (when, from, to) of the last handoff
        self._crossings: tuple[str, ...] = ()  # runways the taxi route goes across
        self._followed_t = -math.inf  # when ground last said to follow somebody
        self._words_end: dict[str, float] = {}  # by callsign: when the last clearance given another flight has been said
        self._tail_query_t = -math.inf  # when ground asked which way the pilot wants the tail
        self._tower_crosses = ""  # one too busy for ground to cross: tower's word, on tower's frequency
        self._deice_pin: tuple[str, float, float, tuple[str, int]] | None = None  # (airport, lat, lon, taxi node)
        self._deice_stage = ""  # "set" pinned, "taxi" cleared there, "there" being de-iced, "done"
        self._ran_onto: str | None = None  # the runway taxied onto without a clearance, not yet left
        self._descent_told = 0  # times told to start down
        self._descent_told_t = -math.inf
        self._crossing_seen: dict[str, tuple[float, float]] = {}  # runway: (t, metres to its hold short line) lately
        self._crossed: set[str] = set()  # ... and the ones already cleared to cross (full names, "09/27")
        self._crossing: str | None = None  # the runway cleared across and not yet left behind
        self._crossed_over: set[str] = set()  # the runways been on since the taxi clearance: crossed, not to hold short of
        self._via_floor: int | None = None  # the altitude a "descend via" ends at, while it is the clearance
        self._takeoff_wait: str | None = None  # the runway a departure is being held for
        self._wrong_runway_t: float | None = None  # since when it's been lined up on a runway it isn't cleared for
        self._descent_trail: list[tuple[float, float]] = []  # (t, altitude) the last minute and a half, for "descend now"
        self._queue_seen: dict[int, tuple[float, float, float]] = {}  # the line at the runway: where each was, since when
        self._filed_sid: str | None = None  # the plan's SID, before the clearance chose by the runway (_sid_from)
        self._held_since: tuple[str, float] | None = None  # held short of it for landing traffic since (departure_waiting)
        self._takeoff_hold: str | None = None  # why: "arrival" (holding short) or "occupied" (lined up)
        self._expected: dict[str, dict[str, Any]] = {}  # every value each instruction gave, by instruction id
        self._was_crossing = False
        self._sector: Facility | None = None  # the enroute centre working the airspace the flight is in
        self._gave_way_t = -math.inf  # when ground last held this aircraft for another
        self._cautioned: set[int] = set()  # aircraft already called as stopped ahead
        self._gave_way_to: set[int] = set()  # aircraft this one was told to give way to (once each)
        # Who gives way between this aircraft and each of LocalTC's own near it on the ground (ground_priority.py):
        # decided here, obeyed by the traffic, said to the pilot
        self.ground_arbiter = Arbiter()
        self.ground_decisions: dict[int, Decision] = {}
        self._priority_said: dict[int, tuple[str, float]] = {}  # (the decision's kind, when) said to the pilot
        self._resolving_said: dict[int, float] = {}  # when ground last said what each of LocalTC's was doing to get out of the way
        # Until when a way off the cleared taxi route is the traffic's doing (going round it, giving way): the copilot
        # says nothing of it, and ground gives a new route from where the aircraft is
        self.traffic_detour_until = -math.inf
        self._amended_t = -math.inf  # the last new taxi route given round the traffic
        self._detour_off_t: float | None = None  # off the cleared route, the traffic the reason: since when
        self._last_heading: tuple[float, float] | None = None  # (t, true heading) at the last ground check
        self._seen_moving: set[int] = set()  # traffic seen under way at least once: not parked scenery
        self._dead_ahead: dict[int, float] = {}  # parked aircraft off the nose, and since when
        self._seen_airborne: set[int] = set()  # ... and seen flying: on the ground again, it's taxiing in
        self._rolled: dict[int, float] = {}  # when each was last rolling fast on the ground (a takeoff roll)
        # Traffic up in a centre's airspace: (the centre's area it's in, when it came into it, when that was last looked
        # at). A centre hears a flight check in as it comes in, not at any moment (``_doing``).
        self._traffic_area: dict[int, tuple[str, float, float]] = {}
        self._traffic_t = 0.0
        self._flow_moves: list[tuple[float, str, float]] = []  # (when, airport, true heading) of AI takeoffs and landings
        self._flow_seen: set[tuple[str, int]] = set()  # (airport, aircraft) counted once each
        self._traffic_before: dict[int, TrafficTarget] = {}  # the snapshot before, for who's climbing and descending
        self._traffic_before_t = 0.0
        # (callsign, station): how many times each was heard with that controller, and when last.
        self._chatter_used: dict[tuple[str, str], tuple[int, float]] = {}
        # The rest of an exchange with another flight, each line said in its turn (all at once, the radio log showed
        # the readback before the controller's words had been heard).
        self._later: list[RadioChatter] = []
        self._delivery: dict[str, list[float]] = {}  # an airport's delivery: when it gave other flights theirs
        self._tuned_t = -math.inf  # when the frequency last changed
        self._departures: dict[str, tuple] = {}  # an airport's SIDs, from the sim
        self.cleared_tail: str | None = None  # the way ground cleared the push: "left", "right"; None straight, or not yet
        self._greeted: set[str] = set()  # stations that have had their first word with the flight
        self._squawk_code: str | None = None  # the flight's code, once given (_squawk)
        self._reports: dict[str, WeatherReport] = {}  # each airport's latest METAR (WeatherReport)
        self._real_atis: dict[tuple[str, str], real_atis.RealAtis] = {}  # (airport, kind): its real ATIS, read
        self._atis_waiting: dict[tuple[str, str], real_atis.RealAtis] = {}  # ... a newer one held back (``_turns_round``)
        self._approach_given_t = -math.inf  # when the approach clearance was first seen given
        # Greetings and sign-offs draw from their own generator: they never shift which wording a template gets.
        self._voice_rng = random.Random(self.cfg.seed or 0)
        self._persona_rng = random.Random((self.cfg.seed or 0) + 7919)  # the controllers' own choices: their own stream
        self._said_on: list[tuple[float, str]] = []  # (when, station): every transmission heard, for the workload
        self._met: set[str] = set()  # stations whose controller has been logged
        self._vector_t = -math.inf  # when approach last gave a vector or a speed
        self._vector_leg: str | None = None  # the leg of the pattern approach last gave (vectors.py)
        self._vector_side: float | None = None  # ... and the side of the final it is flown on
        self._visual_vectors = False  # ... for a visual approach (the last vector the final itself)
        self._vectors_named = False  # "vectors ILS 32" said: the headings after it are just headings
        self._descend_t = -math.inf  # when approach last stepped the altitude down
        self._sector_since = -math.inf
        self._sector_next: tuple[str, float] | None = None  # a new centre's area entered, and since when
        self._sector_left: tuple[str, float] | None = None  # the centre handed away from, and when
        self._repeated: set[str] = set()  # instructions already said a second time for a silent pilot
        self._nudged: set[str] = set()  # ... and the ones already asked "how do you read" about
        self._deviation_since: float | None = None
        # The granted instruction, when it was issued, and the previous assigned and cruise altitudes.
        self._granted: tuple[str, float, int, int | None] | None = None
        self._heading_given: tuple[float, int, int] | None = None  # (when, heading, "check heading" said how often)
        self._heading_off_since: float | None = None
        self._altitude_checked_t = -math.inf
        self._altitude_checks: dict[int, int] = {}  # "check altitude" calls made, by assigned altitude
        self._aircraft_title = ""  # the sim's title for the aircraft ("A330-300 (RR)")
        # The ground's height from the ``TerrainGrid`` events (the app's terrain tiles, recorded for the replay): the
        # minimum altitudes ATC vectors and clears to (atc_core/terrain.py). Empty: its usual minimums.
        self.terrain = TerrainModel()
        self._altimeters_told: dict[str, str] = {}  # by station: the last altimeter setting it said with an instruction
        self._flow_t: dict[str, float] = {}  # dynamic routing's last times (atc_core/flow.py)
        self._seq: dict[str, Any] = {}  # the arrival sequence's state (atc_core/sequencing.py)
        self._pireps: dict[str, PilotReports] = {}  # the pilot reports around the flight's airports (atc_core/rides.py)
        self._pireps_t = 0.0
        self.own_reports: list = []  # this flight's own PIREPs
        self.push_hold = None  # a push held at the gate (sequencing.PushHold)
        self._said_count: dict[str, int] = {}  # how many times each instruction has been worded (its next wording)
        self._variant: dict[str, int] = {}  # the wording last used for each instruction: a repeat says it another way
        self.conditions = ConditionBook()  # the conditions on its clearances (atc_core/conditions.py)
        self._wake_departures: dict[str, tuple[float, str, str]] = {}  # runway: (when, category, type) of a heavy's takeoff
        self._wake_landings: dict[str, tuple[float, str, str]] = {}  # ... and landing
        self._wake_seen_low: set[int] = set()  # traffic seen low on final (for a go-around: climbing again)
        self.hold = None  # the hold (atc_core/holds.py, holding.py)
        self._hold_checked_t = -math.inf
        self._holds_given = 0
        self.hazards = []  # active SIGMETs, TFRs and restricted areas (``OpsSnapshot`` "hazards"; atc_core/routing.py)
        self.amendments = []  # shortcuts, deviations and reroutes given
        self._shortcut_t = -math.inf
        self._shortcut_offer = None  # a direct offered, not answered yet (routing.Offer)
        self._hazards_told: set[str] = set()
        self._ops_changed = False  # something in ``operations_json`` changed: an ``AtcOperations`` goes out
        self._conditions_changed = False
        self._ops_sent_t = -math.inf
        self._low_altitude_t = -math.inf
        self._continued_t = -math.inf  # when tower last said "continue" for traffic on the runway
        self._gate_changed = False  # a gate asked for (Airport Ops) after the taxi in was given: a new route
        # The approaches the pilot has been told to expect: "descend via" picks one without saying it, and the arrival
        # controller, taking it as said, gave no arrival information at all.
        self._approach_said: set[str] = set()
        self._ramp_name = ""  # a whole ramp given instead of a stand ("cargo ramp"): the spot on it is the pilot's
        self._gate_asked = False  # a gate the pilot asked for and got (the gate map): theirs, shown
        self._gate_wanted: str | None = None  # a gate asked of the apron, sent on to ground: ground's taxi goes there
        self._routes_from: dict[tuple, tuple[str, ...]] = {}  # other aircraft's taxi routes from where they were
        self._star_legs: dict[str, tuple] = {}  # the destination's arrivals (the sim's navdata) by name
        self._arrivals_at: dict[str, tuple] = {}  # every arrival at an airport (ArrivalProcedure), from the sim
        self._radar_seen: dict[str, Facility] = {}
        self._expected_runway: str | None = None  # the runway the IFR clearance said to expect
        self._approach_lost_t: float | None = None  # cleared for the approach and flying away from it, since
        self._real_wait: dict[str, float] = {}  # when an airport's ATIS was first wanted, waiting for the real one
        # The real METARs and ATIS are being fetched (``app``, live): only then worth waiting for (offline, or in a
        # replay, nothing is coming, and the sim's is used straight away).
        self.real_weather_coming = False
        self._joining: P | None = None  # started with the flight already under way: its controller still to work out
        self.continuity = FlightContinuity()
        self._join_level_t: tuple[float, int] | None = None  # joined level: the level read again then, and the one taken
        self.joined_back = False  # ... the controller it was with already (the sim loaded the flight again): no check-in
        self.joined_to: Facility | None = None  # ... and the controller it's with, once worked out (the copilot calls it)  # every radar controller the flight has had, by station
        self._approach_routes: dict[str, tuple] = {}  # each airport's approaches with their transitions (ApproachesData)
        self.approach_requests: list[str] = []  # airports whose approaches the engine needs; the service asks the sim
        self._rejoin: tuple | None = None  # the taxi arrows' way back onto the route: (from node, route, path)
        self._checked_in: set[str] = set()  # stations the pilot has checked in with (or that called first)
        self._called_early: tuple[float, Transcript, Facility] | None = None  # a call on the old frequency (_call_again)
        self._left_at: dict[str, float] = {}  # stations the pilot tuned away from (to another controller), and when
        self._checkin_t: dict[str, float] = {}  # when each station last heard a check-in
        self._pending_alerts: list[BusEvent] = []  # raised inside a check that only answers yes or no
        self.weather = WeatherTracker()
        self.atis = AtisBoard(self.cfg.seed, notams=self.cfg.notams,
                              region=regions.forced(self.cfg.phraseology, self.cfg.transition_ft))
        self._atis_checked_t = -math.inf
        self._atis_tuned: str | None = None  # airport whose ATIS COM1 is on
        self._atis2: str | None = None  # airport whose ATIS COM2 is on, listened to while COM1 transmits
        self._t = 0.0
        self._answering = False  # handling a pilot's transmission: what's scheduled is a reply
        self._chatter: chatter.Chatter | None = None
        self._chatter_due: float | None = None  # when somebody else may next be heard on the frequency
        self._chatter_station: str | None = None
        self._chatter2: tuple[str, float] | None = None  # COM2 monitored: its station and when it's next heard
        self._routes_cache: dict[str, list[tuple[str, ...]]] = {}
        self._range_told: dict[str, float] = {}  # station -> when the pilot was last told it's out of range
        self._emergency_told: dict[str, Any] = {}  # what ATC's been told of the emergency: souls, fuel, what's wrong
        self._reaching_t: float | None = None  # when the climb got near the level a centre gave
        self._taxi_path: tuple[str, list[tuple[float, float]]] | None = None  # (airport, points) of the route ground gave
        self._deferred: Transcript | None = None  # the model missed it once: it gets a second, longer look
        self._deferred_facility: Facility | None = None  # ... asked of this controller
        self._patient = False  # answering that one now
        self._interp: Interpretation | None = None  # what the pilot's call was read as (for ``AtcDecision``)
        self._not_used: list[str] = []  # what of the model's wasn't used on this call, and why
        self._arrived_since: float | None = None  # stopped at a gate at the destination since then
        self._arrived = False  # ... and said so (once a flight)
        self._landed = False  # landed and taxiing in, this session
        self._callsign_asked: tuple[Transcript, Facility] | None = None  # the call that got "say again your callsign"
        # Online ATC ([atc] online_network): the network's controllers around the flight (``OnlineAtc``), the one it
        # should be with (told to the pilot when it changes), the one COM1 is on (LocalTC quiet then).
        self.online: tuple[OnlineController, ...] = ()
        self.online_best: OnlineController | None = None
        self.online_tuned: OnlineController | None = None
        self.online_gap: Facility | None = None  # LocalTC's controller for what nobody online works now
        self.online_back_to: Facility | None = None  # ... and the one to go to, just off the network's frequency
        self._online_told: dict[str, float] = {}  # a controller's frequency: when the pilot was told of it
        # The airspaces whose online controllers released the flight ("contact unicom"): none of that airspace's
        # controllers (Wien's other sector too) is proposed again until the flight has left it (their outline round
        # the flight is a guess; their word that it's left is not). By ``online_atc.airspace_of``.
        self._online_released: dict[str, float] = {}  # airspace: when released
        # LocalTC's handovers to an online controller, by instruction: the copilot's "IVAO connection ..." waits for
        # the pilot's readback (or the pilot on their frequency), never said over the controller.
        self._online_after_readback: dict[str, tuple[str, str]] = {}  # instruction id: (callsign, the alert's words)

    # --- public ---------------------------------------------------------------------------

    @property
    def _altimeter_word(self) -> str:
        return "QNH" if self.region.icao else "altimeter"

    @property
    def library(self) -> TemplateLibrary:
        """The templates in the current region's wording, FAA or ICAO, in the language ATC speaks with the pilot."""
        style = self.region.style
        if not self.radio_language:
            dialect = self.region.dialect if self.cfg.regional_wording else ""
            if not dialect:
                return self.libraries[style]
            key = f"{style}/{dialect}"
            if key not in self.libraries:
                self.libraries[key] = TemplateLibrary.load(style=style, dialect=dialect)
            return self.libraries[key]
        key = f"{style}:{self.radio_language}"
        if key not in self.libraries:
            self.libraries[key] = TemplateLibrary.load(style=style, language=self.radio_language)
        return self.libraries[key]

    @contextmanager
    def _in_english(self) -> Iterator[None]:
        """What's said to the other flights (LocalTC's traffic, the chatter): English, whatever the pilot speaks."""
        saved = self.radio_language
        self.radio_language = ""
        try:
            with tongues.speaking("en"):
                yield
        finally:
            self.radio_language = saved

    def _heard_in(self, ev: Transcript) -> Transcript:
        """The pilot's call in the language it was said in: in their own language ([atc] language), ATC answers in it
        from now on, and the call is read in English words by the grammar (``translate.to_english``); called in English,
        ATC is back in English. Typed calls are told by their words."""
        # (A replay has the language each call was heard in, whatever the settings now.)
        code = self.cfg.radio_language or (ev.language if tongues.tongue(ev.language) is not None else "")
        if not code or tongues.tongue(code) is None:
            return ev
        said = ev.language or (read_in(ev.text, code) if ev.source in ("typed", "") else "")
        if said == code:
            self.radio_language, self._said_in, self._said_text = code, code, ev.text
            return msgspec.structs.replace(ev, text=to_english(ev.text, code))
        if said == "en" or (ev.source == "typed" and ev.language == ""):
            self.radio_language = ""
        self._said_in, self._said_text = "", ""
        return ev

    def handle(self, event: BusEvent) -> list[BusEvent]:
        # Everything said in this step is worded for where the controller the pilot is talking to sits.
        self.region = self._region()
        if isinstance(event, Transcript) and event.text.strip():
            event = self._heard_in(event)
        with regions.speaking(self.region), tongues.speaking(self.radio_language or "en"):
            # A flight the sim loaded again half way: the same one carries on (``FlightContinuity``)
            was_with = self.state.comms.tuned or self.state.comms.expected
            events, resumed = self.continuity.see(event)
            out = []
            if resumed:
                self.tracker.detector.resume()  # (the jump to where it was loaded isn't the phase's)
                self._area_cache.clear()  # (whose airspace: where it is now)
                self.tracker.paused = False
                self._off_course_t = event.t  # (not "say intentions" the second it's back)
            for e in events:
                out += self._handle(e)
            if resumed:
                out += self._resumed(event, was_with)
        if self._online_after_readback:
            out += self._online_reminders(event, out)
        if self.online_muted:
            out = [self._as_online(e) for e in out if not isinstance(e, ONLINE_QUIET)]
        return out

    def _online_reminders(self, event: BusEvent, out: list[BusEvent]) -> list[BusEvent]:
        """The copilot's "IVAO connection ..." for a handover LocalTC's controller made: once the pilot has read it
        back, or is on the network controller's frequency already."""
        said: list[BusEvent] = []
        read = {e.instruction_id for e in out if isinstance(e, ReadbackEvaluated)}
        tuned = self.online_tuned.callsign if self.online_tuned is not None else None
        for iid, (callsign, words) in list(self._online_after_readback.items()):
            if iid in read or callsign == tuned:
                del self._online_after_readback[iid]
                said.append(self._alert(event.t, "online", words))
        return said

    @property
    def online_muted(self) -> bool:
        """COM1 on an online network's controller covering the aircraft: LocalTC's ATC says nothing."""
        return self.online_tuned is not None

    def _as_online(self, event: BusEvent) -> BusEvent:
        """COM1 tuned to the online controller: the radio log names them."""
        if isinstance(event, RadioTuned) and (c := self.online_tuned) is not None \
                and online_atc.same_mhz(event.frequency_mhz, c.frequency_mhz):  # (not LocalTC's own radio beside it)
            return RadioTuned(t=event.t, radio=event.radio, frequency_mhz=event.frequency_mhz, controller="online",
                              station=f"{c.callsign} ({online_atc.network_name(self.cfg.online_network)})")
        return event

    def _region(self) -> regions.Region:
        """FAA or ICAO, and the transition altitude: from the facility tuned (its airport, or for a centre
        the FIR the aircraft is in), or else from where the aircraft is."""
        forced = regions.forced(self.cfg.phraseology, self.cfg.transition_ft)
        if forced is not None:
            return forced
        st = self.state
        tuned = st.comms.tuned
        own = st.aircraft
        code: str | None = None
        if tuned is not None and tuned.airport:
            code = tuned.airport
        elif own is not None and not own.on_ground and (area := self.center_area(own)) is not None:
            code = area.id
        elif own is not None and own.on_ground:
            code = st.flight.destination if self._arriving else st.flight.origin
        elif (near := self.tracker.context.destination_distance_nm) is not None and near <= REGION_ARRIVAL_NM:
            code = st.flight.destination  # (Lisbon's descent said the American way: no FIR in the data there, and so Miami's)
        code = code or st.flight.origin or st.flight.destination
        found = regions.region_for(code)
        if self.cfg.transition_ft:
            found = regions.Region(found.style, self.cfg.transition_ft, found.dialect)
        return found

    def _handle(self, event: BusEvent) -> list[BusEvent]:
        self._t = max(self._t, event.t)
        out: list[BusEvent] = []
        if isinstance(event, AirportData):
            self.tracker.handle(event)
            self._rebuild_facilities()
            self._named_arrives(event.airport.icao)
        elif isinstance(event, TerrainGrid):
            diversion = self.diversion
            airports = (self.state.flight.destination, self.state.flight.origin, diversion.target, diversion.original)
            self.terrain.add(event, keep=[(geo.airport.lat, geo.airport.lon) for icao in airports
                                          if icao and (geo := self.geometry(icao)) is not None])
        elif isinstance(event, CabinIncident):
            out += self._cabin_incident(event)
        elif isinstance(event, OpsSnapshot) and event.kind == "hazards":
            self.hazards = hazards_from(event)
            self._ops_changed = True
        elif isinstance(event, NoticesReport):
            # The airport's real NOTAMs: what the ATIS announces and ATC works to there, from the next ATIS on.
            self.atis.real[event.icao] = tuple(Notice(n.kind, n.subject, real=n.id or "NOTAM", detail=n.detail)
                                                for n in event.notices)
        elif isinstance(event, DeparturesData):
            self._departures[event.airport.upper()] = event.departures
        elif isinstance(event, PilotReports):
            self._on_pilot_reports(event)
        elif isinstance(event, ApproachesData):
            self._approach_routes[event.airport.upper()] = event.approaches
        elif isinstance(event, ArrivalData):
            if event.airport.upper() == (self.state.flight.destination or "").upper():
                self._star_legs[event.name.upper()] = event.legs  # its published speeds: approach's work to them
            if event.others:
                self._arrivals_at[event.airport.upper()] = event.others
        elif isinstance(event, AtisReport):
            if self.cfg.atis_source in ("real", "hybrid") and (parsed := real_atis.parse(
                    event.text, event.kind, source=event.source, zulu=event.zulu)) is not None:
                if self._turns_round(event.icao, parsed):
                    self._atis_waiting[(event.icao, event.kind)] = parsed  # (taken up once the pilot's off: _take_up_atis)
                else:
                    self._atis_waiting.pop((event.icao, event.kind), None)
                    self._real_atis[(event.icao, event.kind)] = parsed
        elif isinstance(event, WeatherReport) and self.cfg.atis_source not in ("real", "hybrid"):
            pass  # the METAR is the real world's: not with the simulator's ATIS ([atc] atis_source)
        elif isinstance(event, WeatherReport):
            geo = self.geometry(event.icao)
            self.weather.report(event.icao, from_report(event, geo.airport.magvar if geo is not None else 0.0, event.t))
            self._reports[event.icao] = event
        elif isinstance(event, AircraftIdentity):
            if not self.cfg.callsign and event.atc_id:
                self.state.flight.callsign = Callsign.from_sim(event.atc_id, event.airline, event.flight_number, event.atc_type)
            elif self.cfg.callsign and self.state.flight.callsign is not None:
                # Keep the type for abbreviated callsigns ("Boeing 38B") even when the ident is overridden.
                cs = replace(self.state.flight.callsign, type_name=spoken_type(clean_sim_name(event.atc_type)))
                number = re.fullmatch(r"[A-Z]{3}(\d[0-9A-Z]*)", cs.ident)
                if not cs.telephony and event.airline.strip() and number is not None:
                    # An airline code LocalTC doesn't know (SimBrief's IEA482): the livery's own callsign, as the pilot
                    # says it ("Aspro 482"). Taken for a private flight, it was sent to the GA apron at Manchester.
                    cs = replace(cs, telephony=event.airline.strip(), flight_number=number.group(1))
                self.state.flight.callsign = cs
            self._aircraft_title = event.title
            # The type from the sim's model, else from the title (the iniBuilds A330's model is blank: "A330-300 (RR)"
            # is an A333), else what the flight plan said.
            self.state.flight.aircraft_type = clean_sim_name(event.atc_model) or aircraft_size.designator(event.title) \
                or self.state.flight.aircraft_type
        elif isinstance(event, SimLifecycle):
            was_paused = self.tracker.paused
            self.tracker.handle(event)
            if self.tracker.paused and not was_paused:
                self._paused_at = event.t
            elif was_paused and not self.tracker.paused and self._paused_at is not None:
                # The pause wasn't silence: "how do you read?" the moment the sim was unpaused, after a minute in the
                # menu, was. ATC's quiet clocks start again where they stopped.
                gap, self._paused_at = max(0.0, event.t - self._paused_at), None
                comms = self.state.comms
                if comms.last_atc_t is not None:
                    comms.last_atc_t += gap
                if comms.last_pilot_t is not None:
                    comms.last_pilot_t += gap
        elif isinstance(event, NearbyAirports):
            self._on_nearby(event)
        elif isinstance(event, TrafficDetails):
            self._flights.update((f.object_id, f) for f in event.flights)
        elif isinstance(event, TrafficSnapshot):
            # Aircraft on the ground are kept too: they are the ones occupying a runway or crossing in
            # front of a taxiing aircraft. The advisory call is the only thing that wants them left out.
            if self._traffic:
                self._traffic_before, self._traffic_before_t = self._traffic, self._traffic_t
            self._traffic, self._traffic_t = {target.object_id: target for target in event.targets}, event.t
            if self._flights:
                self._flights = {k: v for k, v in self._flights.items() if k in self._traffic}
            self._seen_moving.update(target.object_id for target in event.targets if target.gs_kt >= MOVING_KT)
            if self.cfg.traffic_runways:
                self._watch_runway_flow(event.t)
            self._seen_airborne.update(target.object_id for target in event.targets if not target.on_ground)
            # Rolling fast along the ground: a takeoff roll (or a landing's), for a moment after it lifts off.
            self._rolled.update({target.object_id: event.t for target in event.targets
                                 if target.on_ground and target.gs_kt >= FLOW_KT})
            self._note_areas(event)
            self._note_wake(event.t)
        elif isinstance(event, OnlineAtc):
            if (event.network or "") != self.cfg.online_network:
                out += self._online_switch(event.network)  # the pilot changed it in flight: from now on
            self.online = event.controllers if self.cfg.online_network else ()
        elif isinstance(event, OwnshipState):
            out += self._on_ownship(event)
        elif isinstance(event, PttPressed):
            self._ptt_since = event.t
            own = self.state.aircraft
            # A transcript arrives after the key is released, maybe after a frequency change: it belongs here.
            self._tx_mhz = own.mhz_of(event.radio) if own else None
        elif isinstance(event, PttReleased):
            self._ptt_since = None
            own = self.state.aircraft
            if own is not None and self._tx_mhz is not None and self._facility_for(own.mhz_of(event.radio)) is not None \
                    and self._facility_for(own.mhz_of(event.radio)) != self._facility_for(self._tx_mhz):
                # The radio reached another controller while the key was held (tuned as the call began: "Iberia 657,
                # request taxi" went to the tower, the ground frequency showing three seconds in): theirs.
                self._tx_mhz = own.mhz_of(event.radio)
            elif own is not None and self._tx_mhz is not None and self.ramp_mhz is not None \
                    and on_ramp(own.mhz_of(event.radio), self.ramp_mhz) and self._facility_for(self._tx_mhz) is None:
                # (The same for the ramp's: "jetway and catering", tuned as the key went down, was answered by the ramp and
                # "no controller on 122.800" said as well)
                self._tx_mhz = own.mhz_of(event.radio)
            if self.cfg.await_transcripts:
                self._stt_since = event.t  # don't answer, or call, while the pilot's words are being transcribed
        elif isinstance(event, Transcript):
            self._ptt_since = self._stt_since = None
            if event.source == "copilot":
                self._radio_busy_until = max(self._radio_busy_until, event.t + self._speech_s(event.text))
            if event.text.strip() and not (self.online_muted and event.radio != 0):
                out += self._on_pilot(event)  # (empty: push-to-talk carried no speech; online: theirs to answer)
            self._tx_mhz = None
        out += self._flush(event.t)
        out += self._release_later(event.t)
        return out

    def _release_later(self, t: float) -> list[BusEvent]:
        """The other flights' lines due by now, in order; held while the pilot is talking."""
        if not self._later or self._transmitting(t):
            return []
        due = [e for e in self._later if e.t <= t]
        self._later = [e for e in self._later if e.t > t]
        # (The rest of an exchange begun before the pilot tuned away: it isn't on what they're listening to now.)
        tuned = self.state.comms.tuned
        return [msgspec.structs.replace(e, t=round(t, 1)) for e in due if tuned is not None and e.station == tuned.station]

    def _paced(self, lines: list[RadioChatter]) -> list[RadioChatter]:
        """The first line now, the rest at their times (``_release_later``); all at once without a voice to wait for."""
        if self.cfg.humanize:  # the other flights' pilots and the controller, as people say it
            lines = [self._as_said(e) for e in lines]
        now = [e for e in lines if not lines or e.t <= lines[0].t]
        self._later += (later := [e for e in lines if e not in now])
        for e in later:
            self.said_ahead(e)
        return now

    def _as_said(self, line: RadioChatter) -> RadioChatter:
        """Another flight's exchange with an "uh" now and then (disfluency.py): its pilot's, or its controller's."""
        if not line.spoken:
            return line
        key = f"{line.t:.1f}"
        if line.speaker == "pilot":
            said = disfluency.pilot(line.spoken, key=key)
        else:
            who = personality.profile(line.station, line.controller, icao=self.region.icao, shift=self.cfg.shift)
            said = disfluency.atc(line.spoken, who.kind, key=key)
        return msgspec.structs.replace(line, spoken=said)

    def snapshot(self) -> SessionSnapshot:
        return snapshot(self.state, self._t)

    def taxi_path(self) -> dict[str, Any] | None:
        """The taxi route ground gave, for the map: the airport, where it goes ("runway 36R", "Gate A10") and its
        points as (lat, lon). None before one is given, or once the aircraft is off the ground."""
        st = self.state
        geo = self.geometry(self._taxi_path[0]) if self._taxi_path is not None else None
        if geo is None or st.phase is None or P(st.phase) not in TAXI_MAP_PHASES:
            return None
        arriving = "taxi_in" in st.clearances or P(st.phase) is P.TAXI_IN
        to = (st.assignments.gate or "parking") if arriving else "de-icing" if self._deice_stage == "taxi" \
            else f"runway {st.assignments.departure_runway or ''}".strip()
        return {"icao": geo.icao, "to": to, "points": [list(geo.frame.to_latlon(x, y)) for x, y in self._taxi_path[1]],
                "taxiways": list(st.assignments.taxi_route or ())}

    def user_span(self) -> float:
        """This aircraft's wingspan in metres (36, an A320's, when its type isn't known)."""
        return aircraft_size.wingspan_m(self.state.flight.aircraft_type or self._aircraft_title) or 36.0

    def ground_priority(self, movers: list[Mover], t: float) -> dict[int, Decision]:
        """Who gives way between this aircraft and each of LocalTC's own near it on the ground (ground_priority.py):
        the traffic obeys it, ground says it to the pilot (``_ground_conflict``). Empty in the air."""
        own = self.state.aircraft
        self._ground_movers = movers
        if own is None or not own.on_ground:
            self.ground_decisions = self.ground_arbiter.update(None, [], t)
            return {}
        route = self.user_taxi_route()
        path = tuple(route[1][1:]) if route is not None else ()
        pilot = Pilot(own.lat, own.lon, own.hdg_true, own.gs_kt, path, span_m=self.user_span())
        self.ground_decisions = self.ground_arbiter.update(pilot, movers, t)
        if any(d.kind != "traffic_follows" for d in self.ground_decisions.values()):
            self.traffic_detour_until = t + DETOUR_GRACE_S  # (going round one, or waiting for one: no "off the route")
        return dict(self.ground_decisions)

    def user_taxi_route(self) -> tuple[str, list[tuple[float, float]]] | None:
        """The taxi route ground gave, from where the aircraft is now to its end: (airport, [(lat, lon), ...]), for
        LocalTC's traffic to plan round. None without one, or off the ground."""
        own = self.state.aircraft
        drawn = self.taxi_path()
        if drawn is None or own is None or not own.on_ground or len(drawn["points"]) < 2:
            return None
        points = [tuple(p) for p in drawn["points"]]
        nearest = min(range(len(points)), key=lambda i: (points[i][0] - own.lat) ** 2
                      + ((points[i][1] - own.lon) * math.cos(math.radians(own.lat))) ** 2)
        ahead = [(own.lat, own.lon), *points[nearest:]]
        return (drawn["icao"], ahead) if len(ahead) >= 2 else None

    def set_deice_pad(self, icao: str, lat: float, lon: float) -> tuple[bool, str]:
        """A de-icing spot pinned on the gate map: (taken, why). ``why`` is a word for the page to say it with:
        "no_flight", "not_origin", "airborne", "on_runway", "too_far", "set", "moved"."""
        st, own = self.state, self.state.aircraft
        origin = st.flight.origin
        geo = self.geometry(origin) if origin else None
        if geo is None:
            return False, "no_flight"
        if icao.upper() != geo.icao:
            return False, "not_origin"
        if (own is not None and not own.on_ground) or "takeoff" in st.clearances \
                or (st.phase is not None and str(st.phase) not in DEICE_PHASES):
            return False, "airborne"
        here = geo.xy(lat, lon)
        if any(r.contains(here) for r in geo.runways):
            return False, "on_runway"
        graph = self._taxi_graph(geo)
        node = graph.nearest_node(lat, lon, kinds=("point", "parking"))
        if node is None or math.dist(graph.positions[node], here) > DEICE_PIN_M:
            return False, "too_far"
        moved = self._deice_stage in ("taxi", "there")
        self._deice_pin, self._deice_stage = (geo.icao, lat, lon, node), "set"
        logging.getLogger(__name__).info("De-icing pinned at %s %.5f %.5f (%s %d)", geo.icao, lat, lon, *node)
        return True, "moved" if moved else "set"

    def clear_deice_pad(self) -> None:
        if self._deice_pin is not None:
            logging.getLogger(__name__).info("De-icing pin taken off")
        self._deice_pin, self._deice_stage = None, ""

    def deice_pad(self) -> dict[str, Any] | None:
        """The pin, for the gate map: where, and how far along ("set", "taxi", "there", "done")."""
        if self._deice_pin is None:
            return None
        icao, lat, lon, _ = self._deice_pin
        return {"icao": icao, "lat": lat, "lon": lon, "stage": self._deice_stage}

    def deice_due(self) -> bool:
        """At the pinned spot and stopped: the ramp crew de-ices it now."""
        return self._deice_stage == "there"

    def deice_done(self) -> None:
        """The ramp crew's done: ground sends it to the runway when it asks."""
        if self._deice_stage == "there":
            self._deice_stage = "done"
            logging.getLogger(__name__).info("De-icing at the pin done")

    def _deice_progress(self, own: OwnshipState) -> None:
        """Arrived at the pinned spot, or taxied off from it."""
        if self._deice_pin is None or self._deice_stage not in ("taxi", "there"):
            return
        geo = self.geometry(self._deice_pin[0])
        if geo is None:
            return
        graph = self._taxi_graph(geo)
        node = self._deice_pin[3]
        if node not in graph.positions:
            return
        here = geo.xy(own.lat, own.lon)
        # The taxiway point it's on, or the spot pinned itself: Montreal's pin was 93 m from its point, and the A350
        # stopped 16 m from the pin, so never "there", and its de-icing was called again after GSX had done it.
        away = min(math.dist(graph.positions[node], here),
                   math.dist(geo.xy(self._deice_pin[1], self._deice_pin[2]), here))
        if self._deice_stage == "taxi" and own.on_ground and away <= DEICE_THERE_M and own.gs_kt < 2.0:
            self._deice_stage = "there"
            logging.getLogger(__name__).info("At the de-icing pin (%.0f m from it)", away)
        elif self._deice_stage == "there" and away > DEICE_LEFT_M:
            self._deice_stage = "done"  # gone without waiting for the trucks: the runway next

    def _taxi_deice(self, t: float, facility: Facility, own: OwnshipState, geo: AirportGeometry,
                    note: str | None) -> bool:
        """Ground's taxi to the pinned de-icing spot; False with no way there (the taxi to the runway then)."""
        graph = self._taxi_graph(geo)
        pad = self._deice_pin[3] if self._deice_pin is not None else None
        start = graph.nearest_node(own.lat, own.lon, kinds=("point", "parking"))
        route = graph.route(start, {pad}, heading=own.hdg_true) if start is not None and pad is not None else None
        if route is None:
            logging.getLogger(__name__).info("No way to the de-icing pin from here: the taxi to the runway instead")
            self._deice_pin, self._deice_stage = None, ""
            return False
        if len(route.nodes) < 2:
            self._deice_stage = "there"  # already on it
            self._schedule(t, "common.roger", {}, facility)
            return True
        slots: dict[str, Any] = {"taxi_route": route.taxiways}
        instruction = "ground.taxi_deice" if route.taxiways else "ground.taxi_deice_direct"
        self._crossings, self._crossed, self._crossed_over = route.crossings, set(), set()
        if route.crossings and route.taxiways:
            instruction = "ground.taxi_deice_hold_short"
            slots["hold_short"] = self._crossing_side(geo, route.crossings[0], route.nodes)
        path = (geo.icao, [graph.positions[n] for n in route.nodes if n in graph.positions])
        self._schedule(t, instruction, slots, facility, clearance="taxi",
                       on_issue=lambda: (self._assign(taxi_route=route.taxiways),
                                         setattr(self, "_taxi_path", path), setattr(self, "_deice_stage", "taxi")),
                       note=note)
        return True

    @property
    def radio_busy_until(self) -> float:
        """When ATC (or the copilot) finishes what it's saying now."""
        return self._radio_busy_until

    @property
    def idle(self) -> bool:
        """Nothing scheduled to say and the pilot isn't transmitting: a good moment for the pilot to call. A call held for
        the pilot's check-in isn't in the way of it: the copilot waited for it, and it for the copilot."""
        waiting = [s for s in self._scheduled if not (s.held and self._waits_for_checkin(s, self._t))]
        return not waiting and not self._transmitting(self._t) and self._t >= self._radio_busy_until

    @property
    def _arriving(self) -> bool:
        """Past the departure: in the arrival's phases, or down at the destination and stopped again (stopped with the
        brake set on a taxiway at Paris, ground answered with Montreal's runway, taxiways and altimeter)."""
        return self._landed or (self.state.phase is not None and P(self.state.phase) not in DEPARTURE_PHASES)

    def facility(self, controller: str) -> Facility | None:
        """The facility for a controller in the current flight context (origin before arrival, destination after)."""
        candidates = [f for f in self.facilities if f.controller == controller]
        if not candidates:
            return None
        if controller == "ground" and any(f.apron for f in candidates):
            # An apron of its own (Incheon, Frankfurt): its controller has the flight until the push and start are done,
            # ground from the taxi on.
            apron = self._on_apron()
            candidates = [f for f in candidates if f.apron == apron] or candidates
        preferred = self.state.flight.destination if self._arriving else self.state.flight.origin
        here = next((f for f in candidates if f.airport == preferred), None)
        if here is None and controller in AIRPORT_CONTROLLERS and preferred:
            return None  # an airport without one: never the other end's (Eugene's tower sent the flight to Flagstaff Ground)
        return here or candidates[0]

    def _on_apron(self) -> bool:
        """Still the apron controller's: at the gate or pushing back, before the taxi, on the way out."""
        st = self.state
        return not self._arriving and "taxi" not in st.clearances and (st.phase or P.PARKED.value) in (P.PARKED.value, P.PUSHBACK.value)

    def _ground_stage(self, intent: str | None) -> Facility | None:
        """At an airport with an apron controller: who a ground request is for. The push and the start are the
        apron's, the taxi ground's. None: one ground controller does it all."""
        here = self.state.flight.destination if self._arriving else self.state.flight.origin
        grounds = [f for f in self.facilities if f.controller == "ground" and f.airport == here]
        apron = next((f for f in grounds if f.apron), None)
        main = next((f for f in grounds if not f.apron), None)
        if apron is None or main is None:
            return None
        if intent == "request_pushback":
            return apron
        if intent in ("ready_to_taxi", "request_taxi_parking", "clear_of_runway"):
            return main
        return None

    def geometry(self, icao: str | None) -> AirportGeometry | None:
        return self.tracker.context_builder.airports.get(icao) if icao else None

    # --- ATIS and weather ------------------------------------------------------------------------

    def _airport_name(self, icao: str) -> str:
        """An airport as said on the radio: its scenery's name; before that's loaded (a destination taken from the
        clearance request, the call worded before its data is in), the world list's, with no "Airport" on the end (the
        clearance says "cleared to Montreal airport"); else its code."""
        geo = self.geometry(icao)
        if geo is not None:
            return known_as(geo.airport, speech.airport_name(geo.airport.name, icao))
        from localtc.airports.world import world_named
        name = world_named(icao)
        return speech.airport_name(re.sub(r"\s+Airport$", "", name, flags=re.I), icao) if name else icao

    def _atis_airport(self, mhz: float) -> str | None:
        """The airport whose ATIS (or AWOS/ASOS) broadcasts on ``mhz``, if any: the nearest, if several do."""
        own = self.state.aircraft
        found = [(geo.distance_nm(own.lat, own.lon) if own is not None else 0.0, icao)
                 for icao, geo in self.tracker.context_builder.airports.items()
                 if any(f.kind in ATIS_KINDS and channel_khz(f.mhz) == channel_khz(mhz) for f in geo.airport.frequencies)]
        return min(found)[1] if found else None

    def _working_airport(self) -> str | None:
        """The airport whose controllers the flight is talking to: the origin until the arrival, then the destination."""
        return self.state.flight.destination if self._arriving else self.state.flight.origin

    def _closed(self, icao: str | None, runway: str) -> bool:
        """The runway is closed (the airport's ATIS notices)."""
        info = self.current_atis(icao)
        return info is not None and info.closed(runway)

    def _taxi_graph(self, geo: AirportGeometry) -> TaxiGraph:
        """The airport's taxiways, routed around any its ATIS says are closed."""
        geo = self._with_taxiway_names(geo)
        info = self.current_atis(geo.airport.icao)
        closed = info.operations.closed_taxiways if info is not None and info.operations is not None else frozenset()
        pieces = self.closed_pieces(geo)
        # The aircraft's size: taxiways too narrow for its wings are kept off its routes where there's another way.
        span = aircraft_size.wingspan_m(self.state.flight.aircraft_type or self._aircraft_title)
        return TaxiGraph(geo, closed=closed, wingspan_m=span, closed_paths=pieces)

    def closed_taxiways(self, icao: str) -> tuple[frozenset[str], frozenset[int]]:
        """An airport's closed taxiways: (the ones closed along their length, the taxi paths closed between two
        points), for LocalTC's traffic and the Live Map."""
        geo = self.geometry(icao)
        info = self.current_atis(icao)
        if geo is None or info is None or info.operations is None:
            return frozenset(), frozenset()
        return info.operations.closed_taxiways, self.closed_pieces(geo)

    def closed_pieces(self, geo: AirportGeometry) -> frozenset[int]:
        """The taxi paths closed between two points at an airport (its ATIS's notices: "TWY E BTN TWY A AND TWY B
        CLSD"), worked out once for each set of them."""
        info = self.current_atis(geo.airport.icao)
        segments = info.operations.closed_segments if info is not None and info.operations is not None else ()
        if not segments:
            return frozenset()
        key = (geo.airport.icao, segments)
        if key not in self._closed_pieces:
            self._closed_pieces[key] = closures.closed_paths(geo, segments)
        return self._closed_pieces[key]

    @staticmethod
    def _atis_broadcasts(geo: AirportGeometry) -> dict[str, float]:
        """An airport's ATIS broadcasts: {"both": mhz}, or {"arrival": ..., "departure": ...} where a US airport has
        two (Denver 125.6 and 134.025, Los Angeles 133.8 and 135.65). The sim doesn't name them; a name that says
        ARR or DEP is taken at its word, otherwise the lower frequency is the arrival one. (Two elsewhere are
        usually the same ATIS in two languages, as at Montreal.)"""
        freqs = [f for f in geo.airport.frequencies if f.kind in ATIS_KINDS]
        if not freqs:
            return {}
        named = {("arrival" if "ARR" in f.name.upper() else "departure"): f.mhz for f in freqs
                 if "ARR" in f.name.upper() or "DEP" in f.name.upper()}
        if len(named) == 2:
            return named
        distinct = sorted({f.mhz for f in freqs if f.kind == "atis"})
        if len(distinct) == 2 and not regions.region_for(geo.airport.icao).icao and geo.airport.icao.startswith("K"):
            return {"arrival": distinct[0], "departure": distinct[1]}
        return {"both": freqs[0].mhz}

    def current_atis(self, icao: str | None, kind: str | None = None) -> AtisInfo | None:
        """The airport's current ATIS; where it has separate ones, the one for this flight there (arriving at its
        destination, departing its origin), or ``kind``."""
        if not icao:
            return None
        if (info := self.atis.current.get(icao)) is not None:
            return info
        if kind is None:
            arriving = self._arriving
            kind = "arrival" if icao == self.state.flight.destination and (arriving or icao != self.state.flight.origin) \
                else "departure"
        return self.atis.current.get(f"{icao}/{kind}")

    def _refresh_atis(self, own: OwnshipState, *, force: bool = False, force2: bool = False) -> list[BusEvent]:
        """Keep the flight's airports' ATIS current (every ``ATIS_CHECK_S``); broadcast the tuned one, and the one COM2
        listens to (``force2``: just tuned there)."""
        if not force and not force2 and own.t - self._atis_checked_t < ATIS_CHECK_S:
            return []
        self._atis_checked_t = own.t
        self._take_up_atis()
        st = self.state
        airports = self.tracker.context_builder.airports
        out: list[BusEvent] = []
        for icao in dict.fromkeys(a for a in (st.flight.origin, st.flight.destination, self._atis_tuned, self._atis2) if a):
            geo = airports.get(icao)
            if geo is None:
                continue
            broadcasts = self._atis_broadcasts(geo) or {"both": 0.0}
            for kind, mhz in broadcasts.items():
                key = icao if kind == "both" else f"{icao}/{kind}"
                inputs = self._atis_inputs(icao, geo, kind, own)
                if inputs is None:
                    continue
                weather, real, source = inputs
                # The real ATIS out of date (ATIS.guru still had Zurich's from the afternoon before): LocalTC's own from
                # the METAR, on the runways the airport was working, where the wind still allows them. It landed and
                # departed 14, and that "seemed simulator made".
                layout = self.real_layout(icao, kind) if real is None and self.cfg.atis_source in ("real", "hybrid") else None
                info = self.atis.update(icao, geo, weather, own.zulu_s, self._airport_name(icao), own.t, kind=kind,
                                        real=real, source=source, layout=layout,
                                        planned_departure=self._planned_departure(icao))
                atis_reach = self._reach(Facility("atis", "ATIS", 0.0, icao), own)
                tuned_here = icao == self._atis_tuned and (kind == "both" or channel_khz(mhz) == channel_khz(own.tx_mhz))
                on_com2 = icao == self._atis2 and (kind == "both" or channel_khz(mhz) == channel_khz(own.com2_mhz))
                if key in self.atis.current:
                    # An AWOS or ASOS and no ATIS: an automated observation (the field's real METAR, as an ATIS has),
                    # read as one. A real ATIS for it (ATIS.guru's) is read as the ATIS it is.
                    self.atis.current[key].automated = automated_only(geo) and real is None
                if tuned_here and atis_reach is not None and not atis_reach.in_range \
                        and t_told(self._range_told, key, own.t):
                    # Tuned and nothing to hear (San Juan's at FL390, 150 miles out: "no ATIS?"): why, once a minute.
                    out.append(self._alert(own.t, "out_of_range", f"{self._airport_name(icao)} ATIS is "
                                           f"{atis_reach.distance_nm:.0f} nm away; it reaches about {atis_reach.range_nm:.0f} nm"))
                for radio, here, again in ((1, tuned_here, force), (2, on_com2, force2)):
                    if here and (info is not None or again) and (atis_reach is None or atis_reach.in_range):
                        current = self.atis.current[key]
                        out.append(AtisBroadcast(t=own.t, airport=icao, station=current.name,
                                                 frequency_mhz=mhz or (own.tx_mhz if radio == 1 else own.com2_mhz),
                                                 letter=current.letter, text=current.text, spoken=current.spoken,
                                                 variants=current.variants, locale=regions.accent(icao),
                                                 source=self.atis_source_text(current, own), radio=radio))
        return out

    def _turns_round(self, icao: str, new: real_atis.RealAtis) -> bool:
        """A new real ATIS turning the airport away from the runway the pilot is already going to: taxiing out or just
        off it, or cleared for the approach to it. The controllers finish with the flights they have first, as real ones
        do: Phoenix's went from 25R and 26 to 7L and 8 with the pilot taxiing to 25R, and everybody else was then
        landing straight at them. Not with a real tailwind on the old runway: the pilot's sent to the new one then."""
        st, own = self.state, self.state.aircraft
        if own is None or not icao:
            return False
        arriving = self._arriving and icao == st.flight.destination
        if arriving:
            runway, theirs = st.assignments.arrival_runway, new.landing
            if "approach" not in st.clearances:
                self._approach_given_t = -math.inf
                return False
            if self._approach_given_t == -math.inf:
                self._approach_given_t = own.t
            if self._landed or own.t - self._approach_given_t > ATIS_HELD_S:
                return False
        else:
            geo = self.geometry(icao)
            runway, theirs = st.assignments.departure_runway, new.departing
            if icao != st.flight.origin or "taxi" not in st.clearances or geo is None \
                    or (not own.on_ground and geo.distance_nm(own.lat, own.lon) > ATIS_HELD_NM):
                return False
        current = self.current_atis(icao, "arrival" if arriving else "departure")
        if not runway or not theirs or current is None or current.operations is None:
            return False
        geo = self.geometry(icao)
        end = geo.end(runway) if geo is not None else None
        ends = [e for r in theirs if geo is not None and (e := geo.end(r)) is not None]
        if end is None or not ends or any(abs((e.heading_true - end.heading_true + 540) % 360 - 180) <= 90 for e in ends):
            return False  # (the same way still, another of the parallels: nobody head on)
        wind = new.wind or (new.weather.wind if new.weather is not None else None)
        if wind is not None and wind.direction_mag is not None and wind.speed_kt:
            off = math.radians(wind.direction_mag + geo.airport.magvar - end.heading_true)
            if -wind.speed_kt * math.cos(off) > ATIS_HELD_TAILWIND_KT:
                return False
        return True

    def _take_up_atis(self) -> None:
        """The ATIS held back while the pilot finished with the runway it had (``_turns_round``), once they have."""
        for key, waiting in list(self._atis_waiting.items()):
            if not self._turns_round(key[0], waiting):
                del self._atis_waiting[key]
                self._real_atis[key] = waiting

    def runways_known(self, icao: str) -> bool:
        """Whether an airport's runways in use are known yet: not while its real ATIS is still on its way."""
        own = self.state.aircraft
        if self.cfg.atis_source not in ("real", "hybrid") or not self.real_weather_coming or own is None \
                or self.current_atis(icao, "departure") is not None or self.current_atis(icao, "arrival") is not None:
            return True
        return own.t - self._real_wait.setdefault(icao, own.t) >= REAL_ATIS_WAIT_S

    def file_plan(self, plan: EngineConfig) -> None:
        """A flight plan filed with the flight under way (started without one): its destination, cruise, callsign,
        route and procedures from here on. A clearance already given stands; the next one is to the plan."""
        for name in ("destination", "cruise_ft", "callsign", "rules", "sid", "star", "dep_runway", "arr_runway", "route",
                     "approach"):
            setattr(self.cfg, name, getattr(plan, name))
        self.route = Route(self.cfg.route)
        self._direct_from = None
        flight = self.state.flight
        flight.rules = self.cfg.rules
        flight.destination = self.cfg.destination.upper() if self.cfg.destination else None
        flight.cruise_ft = self.cfg.cruise_ft
        if self.cfg.callsign:
            flight.callsign = Callsign.named(self.cfg.callsign)
        self.tracker.context_builder.destination = flight.destination
        self.tracker.detector.cruise_ft = flight.cruise_ft
        self._own_runway.clear()
        self._rebuild_facilities()

    def runway_in_use(self, icao: str | None, own: OwnshipState):
        """The runway end ATC gives at an airport (LocalTC's traffic taxies out to it)."""
        return self._runway_end(icao, own)

    def _runway_end(self, icao: str | None, own: OwnshipState):
        """The runway ATC gives at an airport. One the pilot asked for; with "enforce FPLN runway assignments"
        on, the flight plan's (if the airport has it); otherwise the runway in use: its ATIS runway, or the
        best one for the wind."""
        geo = self.geometry(icao)
        if geo is None:
            return None
        if icao == self.state.flight.origin and self._departure_override and (end := geo.end(self._departure_override)):
            return end
        if self.cfg.enforce_fpln_runways:
            planned = self.cfg.dep_runway if icao == self.state.flight.origin else \
                self.cfg.arr_runway if icao == self.state.flight.destination else None
            if planned and (end := geo.end(planned)) is not None and not self._closed(icao, planned):
                return end
        if self.current_atis(icao) is None and own is not None:
            self._atis_now(icao, geo, own)  # not heard yet: the runway still comes from the ATIS it will say
        info = self.current_atis(icao)
        departing = icao == self.state.flight.origin and not self._arriving
        if info is not None and info.operations is not None and (departing or icao == self.state.flight.destination):
            # One of the runways in use for its way (Las Vegas lands 26L and 1L, departs 1R and 1L: 26L, the first
            # landing runway, was given for the takeoff), the flight plan's if it's one of them; else the one a
            # controller would give this flight (``runway_use``), kept once worked out.
            ops = info.operations
            ends = runway_use.expand(geo, ops.departing if departing else ops.landing, ops.closed_runways)
            given = (self.state.assignments.departure_runway or self._expected_runway) if departing \
                else self.state.assignments.arrival_runway
            if given and (end := next((e for e in ends if e.ident == given), None)) is not None:
                # The runway the flight was given is still one in use: kept. Cleared for 06L, then a new ATIS for 06R
                # and 06L, and ground gave 06R without a word.
                self._own_runway[(icao, departing)] = end.ident
                return end
            if departing and ops.departing_guessed and self.cfg.dep_runway and not given \
                    and (end := self._planned_with_flow(geo, ops, self.cfg.dep_runway)) is not None:
                # Only the arrival ATIS out (Madrid's "runway in use 32R"): the departures' runway isn't known, and the
                # flight plan's 36L, the same way as the landings, is the one (32R, the arrival runway, was given).
                self._own_runway[(icao, departing)] = end.ident
                return end
            if info.source[0] != "real ATIS":
                # LocalTC's own ATIS (the sim's weather, the METAR): its runway in use for this flight; the parallels
                # it lists as well are for the traffic around (``runway_for``), so they aren't all on the one runway.
                ends = [e for e in ends if e.ident == info.runway] or ends[:1]
            planned = self.cfg.dep_runway if departing else self.cfg.arr_runway
            given = self.state.assignments.departure_runway if departing else self.state.assignments.arrival_runway
            mine = self._own_runway.get((icao, departing))
            for ident in (given, planned, mine):
                if ident and (end := next((e for e in ends if e.ident == ident), None)) is not None:
                    self._own_runway[(icao, departing)] = end.ident
                    return end
            # The first of them long enough for it, in the ATIS's order (the main one first); the rest go to the others.
            # One the other way doesn't use first: Las Vegas lands 26L and 19R and departs 19R too, and the arrival
            # was put on 19R with the departures.
            other = set(ops.landing if departing else ops.departing)
            ends = sorted(ends, key=lambda e: e.ident in other)
            kind = self.state.flight.aircraft_type or ""
            need = runway_use.needed_m(kind, landing=not departing)
            end = next((e for e in ends if e.runway.runway.length_m >= need), None) or runway_use.pick(
                ends, landing=not departing, aircraft_type=kind, fallback=self._fallback_ends(geo, ops))
            if end is not None:
                self._own_runway[(icao, departing)] = end.ident
                return end
        if info is not None and (end := geo.end(info.runway)) is not None:
            return end
        if own is not None and (own.on_ground or geo.distance_nm(own.lat, own.lon) <= NEARBY_NM
                                or not self.cfg.destination_weather):
            return select_runway(geo, own.wind_dir_true, own.wind_kt)
        # Far from it, with no weather for it: the way its traffic is landing and taking off, else the calm-wind runway
        # (an ILS, the longest), never the wind where the aircraft is. Joplin's runway was chosen from the wind at
        # FL300 ("expect RNAV runway 31"); Dubai's calm-wind 12R had the live traffic landing on 30L head-on.
        if (flow := self.atis.flows.get(icao or "")) is not None:
            return select_runway(geo, flow, 10.0)
        return select_runway(geo, 0.0, 0.0)

    def _ending(self) -> bool:
        """The flight coming in to land or landed: its words are for the end of it, not the start."""
        phase = self.state.phase
        return phase is not None and P(phase) in (P.ARRIVAL, P.APPROACH, P.LANDING, P.TAXI_IN) \
            or bool(getattr(self, "_landed", False))

    def _planned_departure(self, icao: str) -> str | None:
        """The flight plan's departure runway at ``icao`` when it's the origin (for an ATIS that doesn't say)."""
        return self.cfg.dep_runway if icao == self.state.flight.origin and self.cfg.dep_runway else None

    def _planned_with_flow(self, geo, ops, ident: str):
        """The flight plan's runway ``ident`` when it's open and points the way the airport is landing (within 90
        degrees of its first landing runway: never one into the arrivals' faces)."""
        end = geo.end(ident)
        if end is None or end.ident in ops.closed_runways:
            return None
        landing = next((e for r in ops.landing if (e := geo.end(r)) is not None), None)
        if landing is None:
            return None
        off = abs((end.heading_true - landing.heading_true + 180.0) % 360.0 - 180.0)
        return end if off <= 90.0 else None

    def runway_for(self, icao: str, *, landing: bool, aircraft_type: str = "", lat: float | None = None,
                   lon: float | None = None, key: str = "", t: float | None = None) -> str | None:
        """The runway ATC gives another flight at an airport (LocalTC's traffic, the flights heard on frequency): one
        of the ATIS's for its way, by its size and where it is (``runway_use``), spread over them, the same one
        each time it's asked about (``key``: its callsign) while that runway stays in use."""
        geo = self.geometry(icao)
        # Its way's ATIS where the airport has two: Denver's departure one (25, 8, 34L) landed LocalTC's arrivals on
        # 25, one every two minutes, and the pilot held short of it for a quarter of an hour; its arrival one said
        # 34R, 35L and 35R.
        info = self.current_atis(icao, "arrival" if landing else "departure")
        if geo is None or info is None or info.operations is None:
            return None
        ops = info.operations
        ends = runway_use.expand(geo, ops.landing if landing else ops.departing, ops.closed_runways)
        now = self._t if t is None else t
        if key and (given := self._others_runway.get((icao, key, landing))) and runway_use.keep(given[0], ends):
            return given[0]
        xy = geo.xy(lat, lon) if lat is not None and lon is not None else None
        end = runway_use.pick(ends, landing=landing, aircraft_type=aircraft_type, xy=xy, load=self._runway_load(icao, now),
                              fallback=self._fallback_ends(geo, ops))
        if end is None:
            return None
        if key:
            self._others_runway[(icao, key, landing)] = (end.ident, now)
        return end.ident

    @staticmethod
    def _fallback_ends(geo: AirportGeometry, ops) -> list:
        """Where none in use is long enough for a flight (Haneda's 05, 2,500 m, for a 787): the runways in use for the other
        way first, then the airport's others facing the same way round. Any long one at all was 16L, departures off it
        with the wind behind them and 05 and 34R in use ("how runway 16L if departure is 05?")."""
        in_use = runway_use.expand(geo, (*ops.departing, *ops.landing), ops.closed_runways)
        same_way = [e for e in geo.ends if e not in in_use and e.ident not in ops.closed_runways
                    and any(abs(((e.heading_true - u.heading_true) + 540) % 360 - 180) <= 90 for u in in_use)]
        return in_use + same_way

    def departure_waiting(self, icao: str) -> str | None:
        """The runway the pilot has been held short of at ``icao`` for landing traffic ``HELD_GAP_S`` or more: LocalTC's
        arrivals to it leave a gap (the traffic turns one round before the final). None: nobody waiting that long."""
        st = self.state
        held = self._held_since
        if held is None or icao != st.flight.origin or "takeoff" in st.clearances or self._takeoff_wait != held[0] \
                or self._takeoff_hold != "arrival":
            if held is not None and (self._takeoff_wait is None or "takeoff" in st.clearances):
                self._held_since = None
            return None
        return held[0] if self._t - held[1] >= HELD_GAP_S else None

    def _runway_load(self, icao: str, t: float) -> dict[str, int]:
        """How many flights each runway at an airport has been given lately (``RUNWAY_LOAD_S``)."""
        load: dict[str, int] = {}
        for (airport, _, _), (ident, when) in list(self._others_runway.items()):
            if airport == icao and t - when <= RUNWAY_LOAD_S:
                load[ident] = load.get(ident, 0) + 1
        return load

    def _atis_now(self, icao: str, geo, own: OwnshipState) -> None:
        for kind in self._atis_broadcasts(geo) or ("both",):
            if (inputs := self._atis_inputs(icao, geo, kind, own)) is not None:
                weather, real, source = inputs
                self.atis.update(icao, geo, weather, own.zulu_s, self._airport_name(icao), own.t, kind=kind,
                                 real=real, source=source, planned_departure=self._planned_departure(icao))

    def _atis_inputs(self, icao: str, geo, kind: str, own: OwnshipState):
        """What an airport's ATIS is made from, by ``[atc] atis_source``: (weather, the real ATIS or None, where it's
        from). None: nothing known of it.

        - "sim": the simulator's weather, as LocalTC observes it.
        - "real" (and "hybrid", the same): the airport's real ATIS (its letter, runways and weather; outside the US
          ATIS.guru's, with the real METAR's weather), else LocalTC's own from the real METAR, else from the
          simulator. ("real" once fell back on the sim's weather straight away: Dubai's runway came from a wind
          sampled 270 miles out, and the A380 landed on 12R with a tailwind against the real traffic on 30L.)

        A real report wins over the sim's weather however old it is: the sim's only where there's no real one at all
        (Montreal's ATIS was the sim's, its dew point not the METAR's, because the sim had been seen there lately)."""
        airports = self.tracker.context_builder.airports
        mode = self.cfg.atis_source
        real = None
        if mode in ("real", "hybrid"):
            real = self._real_for(icao, kind, own)
        if real is not None and real.observed is not None:
            # Outside the US: the real ATIS's own observation, over the METAR's (or alone without one). Zurich's had 230
            # at 11, 4,000 m, 1019 and a transition level of 70; LocalTC's said the METAR's of half an hour before.
            base = self.weather.surface(icao, airports, report_first=True) if icao in self.weather.reports else None
            weather = spelled.onto(base, real.observed, magvar=geo.airport.magvar)
            if weather is not None:
                weather = replace(weather, t=own.t, elevation_ft=geo.airport.elev_ft,
                                  altimeter_inhg=weather.altimeter_inhg or self.weather.altimeter_at(icao))
                label = f"{'VATSIM' if real.source == 'vatsim' else 'real'} ATIS"
                return weather, real, (label, None, real.zulu)
        if real is not None and (real.weather is None or real.source in ("vatsim", "atis.guru")) and icao in self.weather.reports:
            # ATIS.guru's (each country words its observation differently), or one with no observation in it: its
            # letter, runways and approaches, the real METAR's weather
            label = f"{'VATSIM' if real.source == 'vatsim' else 'real'} ATIS"
            weather = self.weather.surface(icao, airports, report_first=True)
            if weather is not None and real.wind is not None:
                # The ATIS's own wind (its touchdown zone's, magnetic) and how it varies, over the METAR's
                variable = real.variable if real.variable not in (None, (0, 360)) else (None, None)
                weather = replace(weather, wind=real.wind, wind_dir_true=(real.wind.direction_mag + geo.airport.magvar) % 360,
                                  variable_from=variable[0], variable_to=variable[1])
            if weather is not None and real.cavok and not weather.sky:
                weather = replace(weather, sky=(), clear_below_ft=max(weather.clear_below_ft or 0, 5000),
                                  visibility_sm=max(weather.visibility_sm or 0.0, 10.0))
            return weather, real, (label, None, real.zulu)
        if real is not None and real.weather is not None:
            weather = with_magvar(real.weather, geo.airport.magvar)
            weather = replace(weather, t=own.t, elevation_ft=geo.airport.elev_ft,
                              altimeter_inhg=weather.altimeter_inhg or self.weather.altimeter_at(icao))
            return weather, real, (f"{'VATSIM' if real.source == 'vatsim' else 'real'} ATIS", None, real.zulu)
        if mode in ("real", "hybrid") and icao in self.weather.reports:
            report = self._reports.get(icao)
            return self.weather.surface(icao, airports, report_first=True), None, \
                ("METAR", None, (report.observed if report else "").rstrip("Z"))
        if mode in ("real", "hybrid") and self.real_weather_coming \
                and own.t - self._real_wait.setdefault(icao, own.t) < REAL_ATIS_WAIT_S:
            # The real ATIS or METAR on its way: nothing yet, rather than the sim's ATIS a minute before the real one
            # replaced it with another letter ("stop having the ATIS be from the sim before it grabs the real ATIS").
            return None
        weather = self.weather.surface(icao, airports, reports=False)
        if weather is None:
            return None
        return weather, None, ("simulator", weather.t, "")

    def _find_origin(self, own: OwnshipState, nearest: AirportGeometry | None) -> None:
        """The airport the flight starts from: the plan's while the aircraft is at it, else the nearest with runways.
        At San Francisco's far side the nearest was a Coast Guard station with none, San Francisco's data was never
        asked for, and with no origin the destination's Clearance and ATIS were all there was."""
        st = self.state
        if not own.on_ground or st.clearances or self._arriving:
            return
        planned = (self.cfg.origin or "").upper()
        if planned and st.flight.origin != planned:
            geo = self.geometry(planned)
            if geo is None and planned not in self._requested:
                self._requested.add(planned)
                self._origin_asked_t = own.t
                self.airport_requests.append(planned)
                self._real_gates(planned)
            elif geo is not None and geo.distance_nm(own.lat, own.lon) <= ORIGIN_NEAR_NM:
                st.flight.origin = planned
                self._rebuild_facilities()
                return
        if st.flight.origin is not None:
            return
        if planned and self.geometry(planned) is None and own.t - self._origin_asked_t < ORIGIN_WAIT_S:
            return  # the plan's on its way
        if nearest is not None:
            st.flight.origin = nearest.icao
            if self._vfr and not st.flight.destination:
                st.flight.destination = nearest.icao  # a local VFR flight: back where it started
            self._rebuild_facilities()
            return
        # The nearest has no runways (a heliport, a Coast Guard station): the next ones around, the sim sends only that one.
        for near in self.diversion.nearby:
            if len(near.icao) == 4 and near.icao not in self._requested and near.icao not in self.tracker.context_builder.airports \
                    and _distance_nm(own.lat, own.lon, near.lat, near.lon) <= ORIGIN_NEAR_NM:
                self._requested.add(near.icao)
                self.airport_requests.append(near.icao)

    def real_layout(self, icao: str, kind: str) -> real_atis.RealAtis | None:
        """The airport's last real ATIS however old: the way it works its runways (Zurich lands 14 and departs 28),
        for LocalTC's own ATIS when the real one is out of date. Its letter and weather are not used."""
        def latest(which: str) -> real_atis.RealAtis | None:
            return self._real_atis.get((icao, which))

        if kind == "both" and (one := latest("both")) is not None:
            return one
        arriving = icao == self.state.flight.destination and icao != self.state.flight.origin
        mine = kind if kind != "both" else "arrival" if arriving else "departure"
        first, other = latest(mine), latest("departure" if mine == "arrival" else "arrival")
        return (real_atis.combined(first, other) if first is not None and other is not None else first or other) \
                or latest("both")

    def _real_for(self, icao: str, kind: str, own: OwnshipState) -> real_atis.RealAtis | None:
        """The airport's real ATIS for a broadcast of ``kind``: its arrival and departure ones read as one, the letter
        the flight's own (Madrid's departures were given LocalTC's own ATIS on another runway because only its arrival
        one was out)."""
        def fresh(which: str) -> real_atis.RealAtis | None:
            report = self._real_atis.get((icao, which))
            age = real_atis.age_minutes(report.zulu, own.zulu_s) if report is not None else None
            # (stale: the METAR's or the sim's weather instead; an ATIS is issued at least hourly)
            return None if age is not None and age > REAL_ATIS_MAX_AGE_MIN else report

        if kind == "both" and (one := fresh("both")) is not None:
            return one
        arriving = icao == self.state.flight.destination and icao != self.state.flight.origin
        mine = kind if kind != "both" else "arrival" if arriving else "departure"
        first, other = fresh(mine), fresh("departure" if mine == "arrival" else "arrival")
        # One ATIS for both, where LocalTC broadcasts two (Los Angeles' "LAX ATIS INFO G" on 133.8 and 135.65): it's
        # each one's (its arrival broadcast had been LocalTC's own, letter Q, on the runways the other way round)
        return (real_atis.combined(first, other) if first is not None and other is not None else first or other) \
                or fresh("both")

    def atis_source_text(self, info: AtisInfo, own: OwnshipState | None) -> str:
        """Where an ATIS is from and how old: "real ATIS 1756Z, 12 min old", "simulator, observed 3 min ago"."""
        label, observed_t, zulu = info.source
        if zulu and own is not None and own.zulu_s is not None and zulu.isdigit():
            age = (int(own.zulu_s // 60) - (int(zulu[:2]) * 60 + int(zulu[2:]))) % 1440
            # (The sim's clock set hours before the real one's METAR: "1151 min old" was no age at all.)
            return f"{label} {zulu}Z, {age} min old" if age < 720 else f"{label} {zulu}Z"
        if observed_t is not None and own is not None:
            return f"{label}, observed {max(0, round((own.t - observed_t) / 60))} min ago"
        return label

    def _atis_note(self, icao: str | None, reported: str | None) -> Phrase | None:
        """"information Charlie is current, altimeter 29.92" when the pilot didn't report the current ATIS: once (FAA
        7110.65 2-9-3; ICAO the same), after which the pilot has it. The second taxi clearance said it all again."""
        info = self.current_atis(icao)
        if info is None or (reported or "").upper() == info.letter or (icao, info.letter) in self._atis_told:
            return None
        self._atis_told.add((icao, info.letter))
        parts = [("information {atis} is current", {"atis": info.letter})]
        if info.weather.altimeter_inhg is not None:
            parts.append((f"{self._altimeter_word} {{altimeter}}", {"altimeter": info.weather.altimeter_inhg}))
        return self._phrases(parts)

    def _caution_note(self, icao: str | None, *, wind: bool = False) -> Phrase | None:
        """Cautions for the weather at an airport ("caution gusty winds"), and optionally the wind."""
        info, own = self.current_atis(icao), self.state.aircraft
        parts: list[tuple[str, dict[str, Any]]] = []
        if wind and own is not None:
            parts.append(("wind {wind}", {"wind": self._wind(own)}))
        if info is not None:
            cautions = [remark for remark in info.remarks if remark.startswith("caution")]
            if len(cautions) > 1:
                # One caution of several things: "caution low visibility and snow on the runway", not "caution low
                # visibility, caution snow on the runway" ("is this allergic to say 'and'?")
                things = [c[len("caution"):].strip() for c in cautions]
                cautions = ["caution " + ", ".join(things[:-1]) + " and " + things[-1]]
            parts += [(remark, {}) for remark in cautions]
        return self._phrases(parts) if parts else None

    def _with_altimeter(self, instruction_id: str, slots: dict[str, Any], facility: Facility,
                        note: Phrase | None) -> Phrase | None:
        """Cleared down out of the flight levels: the altimeter setting goes with it (FAA 7110.65 2-7-2; the QNH, the same).
        Once from each controller, and again when it has changed."""
        own, lowest = self.state.aircraft, self.region.transition_ft
        if own is None or own.on_ground or own.alt_indicated_ft < lowest - LEVEL_MARGIN_FT:
            return note
        if instruction_id in ("center.descend_via", "approach.checkin_descend_via"):
            to = self._via_floor or 0  # (down an arrival: its end is never up in the flight levels)
        elif "altitude" in self.library.get(instruction_id).readback.required:
            to = slots.get("altitude")
        else:
            return note
        if not isinstance(to, (int, float)) or to >= lowest or note is not None and self._altimeter_word in note.display:
            return note
        dest = self.geometry(self.state.flight.destination)
        arriving = "descend" in self.state.flags or dest is not None and dest.distance_nm(own.lat, own.lon) <= ALTIMETER_DEST_NM
        icao = self.state.flight.destination if arriving else self._vfr_nearest(own)
        setting = self._altimeter_note(icao, descending=True)
        if setting is None or setting.display in self._altimeters_told.get(facility.station, "") or any(
                item.facility == facility and item.note is not None and setting.display in item.note.display for item in self._scheduled):
            return note
        return setting if note is None else note + setting

    def _altimeter_note(self, icao: str | None, *, descending: bool = False) -> Phrase | None:
        altimeter = self.weather.altimeter_at(icao)
        if altimeter is None or icao is None:
            return None
        # Above the transition altitude everyone is on the standard setting and a local altimeter means
        # nothing yet; it comes with the clearance down through the transition level (``_with_altimeter``).
        own = self.state.aircraft
        if own is not None and own.alt_indicated_ft >= self.region.transition_ft and not descending:
            return None
        return self._phrases([(f"{_place(self._airport_name(icao))} {self._altimeter_word} {{altimeter}}", {"altimeter": altimeter})])

    def _phrases(self, parts: list[tuple[str, dict[str, Any]]]) -> Phrase:
        phrases = [Phrase(*self.library.fill(text, slots, context="note")) for text, slots in parts]
        return sum(phrases[1:], phrases[0])

    # --- telemetry ------------------------------------------------------------------------------

    def _flight_altitude(self, own: OwnshipState) -> OwnshipState:
        """The aircraft with the altitude ATC reads on its radar: up in the flight levels, the pressure altitude.

        Above the transition altitude everyone flies on the standard setting (29.92, 1013). The sim's own
        altimeter setting is often wrong up there: a pilot who left the local setting in, or an airliner whose
        avionics are on STD while the sim's altimeter setting still says 30.42 (Air Canada's CS300 at "36,447"
        at FL360). The pressure altitude comes from what the sim reads and the setting it reads with, and it
        is the level whatever the pilot set.
        """
        setting = own.altimeter_inhg
        if not 25.0 < setting < 33.0:
            return own
        pressure = own.alt_indicated_ft - (setting - 29.92) * 1000.0
        if pressure < self.region.transition_ft or abs(pressure - own.alt_indicated_ft) < 1.0:
            return own
        return msgspec.structs.replace(own, alt_indicated_ft=round(pressure))

    def _on_ownship(self, raw: OwnshipState) -> list[BusEvent]:
        if menu_position(raw):
            # The sim's own placeholder while it loads or sits in its menu (0 N 0 E at 53,820 ft, 0 N 90 E): no aircraft
            # anywhere. Taken as real, a flight parked at Pisa was "joined in flight, cruise: call Accra Oceanic", given
            # its level there, and told "check altitude, maintain FL098" after its takeoff.
            return []
        st = self.state
        own = self._flight_altitude(raw)
        st.aircraft = own
        change = self.tracker.handle(raw)
        ctx = self.tracker.context
        out: list[BusEvent] = []
        if self.cfg.online_network:
            out += self._online_update(own)

        self._find_origin(own, ctx.airport)
        self._deice_progress(own)
        dest = st.flight.destination
        if dest and f"approaches:{dest}" not in self._requested:
            self._requested.add(f"approaches:{dest}")
            self.approach_requests.append(dest)  # its approaches' transitions: the way from the STAR to the final
        if dest and dest not in self.tracker.context_builder.airports and dest not in self._requested:
            self._requested.add(dest)
            self.airport_requests.append(dest)
            self._real_gates(dest)  # asks for its real gates now: fetched long before the taxi in

        self.weather.update(raw, self.tracker.context_builder.airports)
        previous = (st.comms.tuned_mhz, st.comms.tuned, self._atis_tuned)
        ramp_was = self._ramp_tuned
        st.comms.tuned_mhz = own.tx_mhz  # the radio selected to transmit on: COM1 unless the aircraft says COM2
        st.comms.tuned = self._facility_for(own.tx_mhz)
        atis = self._atis_airport(own.tx_mhz)
        if atis is not None and st.comms.tuned is not None and st.comms.tuned.airport not in (None, atis) \
                and st.comms.tuned.airport != self._working_airport():
            # Denver's ATIS is on 125.6, and so is one of Seattle Approach's frequencies: parked at Denver, it's the ATIS.
            st.comms.tuned = None
        self._atis_tuned = atis if st.comms.tuned is None else None
        self._ramp_tuned = st.comms.tuned is None and self._atis_tuned is None and self.ramp_mhz is not None \
            and on_ramp(own.tx_mhz, self.ramp_mhz)
        if (st.comms.tuned_mhz, st.comms.tuned, self._atis_tuned) != previous or self._ramp_tuned != ramp_was:
            self._tuned_t = own.t
            tuned = st.comms.tuned
            if previous[1] is not None and tuned is None:
                self._stepped_off = (previous[1].station, self._tuned_since, own.t)
            back = self._stepped_off
            if tuned is not None and back is not None and back[0] == tuned.station and own.t - back[2] <= STEPPED_OFF_S:
                # Back from the ATIS (or a frequency nobody's on) to the controller it was with: still with them, not a
                # new check-in. Miami Center answered a check-in nobody made ("roger, descend via the OLAHS3 arrival")
                # 47 s after the pilot listened to Fort Lauderdale's ATIS and came back.
                self._tuned_since = back[1]
            else:
                self._tuned_since = own.t
            if tuned is not None:
                self._stepped_off = None
            early = None
            if previous[1] is not None and tuned is not None and tuned.station != previous[1].station:
                self._left_at[previous[1].station] = own.t  # off to another controller: back, it's a new check-in
                # An answer still to come from the one left isn't heard: Zurich Ground's "contact Tower" came three
                # seconds after the pilot had already switched to the tower.
                unsaid = [s for s in self._scheduled if s.reply and s.facility.station == previous[1].station]
                self._scheduled = [s for s in self._scheduled if s not in unsaid]
                early = self._call_again(own.t, tuned, unsaid)
            expected = st.comms.expected
            if st.pending is not None and expected is not None and tuned == expected and st.pending.controller != tuned.controller:
                # Switched to the new frequency without reading it back: that's the answer. It counts as
                # read back, so a readback that lands a moment later -- the copilot changes frequency the
                # instant it is told to, and the two controllers may even share one -- isn't a stray call
                # to the new controller, who would have nothing to make of it but "say again".
                st.pending, st.read_back = None, st.pending
            elif st.pending is not None and tuned is not None and st.pending.controller != tuned.controller:
                st.pending = None  # left that controller: whatever they were waiting for is moot now
            if self._atis_tuned is not None:
                out.append(RadioTuned(t=own.t, radio=own.tx_radio, frequency_mhz=own.tx_mhz, controller="atis",
                                      station=f"{self._airport_name(self._atis_tuned)} ATIS"))
            elif self._ramp_tuned:
                out.append(RadioTuned(t=own.t, radio=own.tx_radio, frequency_mhz=own.tx_mhz, controller="ramp", station="Ramp"))
            else:
                out.append(RadioTuned(t=own.t, radio=own.tx_radio, frequency_mhz=own.tx_mhz,
                                      controller=tuned.controller if tuned else None, station=tuned.station if tuned else None))
            if early is not None:
                out += self._on_pilot(early)
        # COM2 listened to on an ATIS while COM1 transmits: heard as well ("unable to listen to ATIS on COM2" on a VFR
        # flight, tower on COM1). Not on the transmitting radio's own ATIS, already heard.
        atis2_was = self._atis2
        listening2 = own.com2_rx and own.tx_radio == 1 and own.com2_mhz > 0 \
            and channel_khz(own.com2_mhz) != channel_khz(own.tx_mhz)
        self._atis2 = self._atis_airport(own.com2_mhz) if listening2 and self._facility_for(own.com2_mhz) is None else None
        if atis2_was is not None and self._atis2 != atis2_was:
            out.append(AtisBroadcast(t=own.t, airport=atis2_was, station="", frequency_mhz=own.com2_mhz, letter="",
                                     text="", spoken="", radio=2))  # (COM2 off it: no longer heard)
        out += self._refresh_atis(own, force=self._atis_tuned is not None and self._atis_tuned != previous[2],
                                  force2=self._atis2 is not None and self._atis2 != atis2_was)

        if change is not None:
            st.phase, st.phase_since_t = change.phase, change.t
            st.phase_history.append((change.t, change.phase))
            out.append(change)
            if change.previous is None and P(change.phase) in JOIN_PHASES:
                self._join_in_progress(own, P(change.phase))
            elif change.previous is None and own.on_ground and self.joined_to is not None and not self._landed:
                # Started over on the ground after a join that never flew (the sim reloaded): what the join took as
                # given isn't this flight's.
                self.joined_to, self._joining = None, None
                a = st.assignments
                a.altitude_ft = a.heading = a.speed_kt = None
                for kind in ("ifr", "takeoff"):
                    st.clearances.pop(kind, None)
                st.flags.discard("on_course")
            out += self._on_phase_change(change, own)
        if self._joining is not None:
            out += self._joined_with(own)
        self._join_level(own)
        if not self.tracker.paused and not self.online_muted:
            out += self._monitor(own)  # paused, the world stands still: no calls of ATC's own (online: none of LocalTC's)
        out += self._arrived_at_gate(own)
        out += self._pending_alerts
        self._pending_alerts = []
        if self._ops_changed or self._conditions_changed or (self.terrain and own.t - self._ops_sent_t >= OPS_EVERY_S):
            self._ops_changed = self._conditions_changed = False
            self._ops_sent_t = own.t
            out.append(AtcOperations(t=own.t, data=json.dumps(self.operations_json(own))))
        return out

    def operations_json(self, own: OwnshipState | None = None) -> dict[str, Any]:
        """What ATC is working the flight to beyond its clearances, for the maps and the replay."""
        own = own or self.state.aircraft
        minimum = self.terrain.mva_ft(own.lat, own.lon) if own is not None and self.terrain else None
        return {"conditions": self.conditions.to_json(), "hold": self.hold_json(), "routing": self.routing_json(),
                "hazards": self.hazards_json(), "minimum_altitude_ft": minimum}

    def _arrived_at_gate(self, own: OwnshipState) -> list[BusEvent]:
        """Parked at a gate or stand at the destination after landing, the taxi in over: ``FlightArrived``, once a flight
        (the session stops the flight on it when [session] auto_stop_at_gate says to). Near the airport,
        on a runway or taxiway, at a gate at another airport, still rolling or with a taxi instruction still going:
        not yet."""
        st, t = self.state, own.t
        if self._arrived or not self._landed or st.flight.destination is None or st.phase != P.PARKED.value:
            self._arrived_since = None
            return []
        geo = self.geometry(st.flight.destination)
        stopped = own.on_ground and own.gs_kt < 1.0 and not own.on_runway and not self.tracker.context.on_runway
        # A taxi instruction going: one still to be said, or a ground instruction still to be read back. Not the taxi
        # in itself, at its end at the gate (LAX's gate 49: the readback of it was taken for a request, ATC said it
        # again, and the flight never stopped).
        owed = st.pending is not None and st.pending.instruction_id.startswith("ground.") \
            and not st.pending.instruction_id.startswith(TAXI_IN_IDS)
        taxiing = owed or any(item.instruction_id.startswith("ground.") for item in self._scheduled)
        gate = self._gate_at(geo, own) if geo is not None and geo.distance_nm(own.lat, own.lon) <= DESTINATION_NM else None
        if gate is None or not stopped or taxiing:
            self._arrived_since = None
            return []
        if self._arrived_since is None:
            self._arrived_since = t
        if t - self._arrived_since < ARRIVED_S:
            return []
        self._arrived = True
        return [FlightArrived(t=t, airport=st.flight.destination, gate=gate)]

    def _gate_at(self, geo: AirportGeometry, own: OwnshipState) -> str | None:
        """The gate or parking spot the aircraft is at (within [session] gate_radius_m of it, or its own size), or None."""
        here = geo.xy(own.lat, own.lon)
        near = [(math.dist(here, geo.xy(g.spot.lat, g.spot.lon)), g) for g in stands.gates(geo, self._real_gates(geo.icao))]
        near = [(d, g) for d, g in near if d <= max(g.spot.radius_m, self.cfg.gate_radius_m)]
        if near:
            return min(near, key=lambda dg: dg[0])[1].display
        spots = [p for p in geo.airport.parking
                 if math.dist(here, geo.xy(p.lat, p.lon)) <= max(p.radius_m, self.cfg.gate_radius_m)]
        return "parking" if spots else None

    def _online_update(self, own: OwnshipState) -> list[BusEvent]:
        """The online network beside LocalTC: the pilot told when one of its controllers works the airspace and phase
        (top-down: ``atc_core.online``) and COM1 isn't on someone who does, told when nobody online does any more
        (LocalTC's controller then, and its frequency), LocalTC quiet while COM1 is on one of theirs, back when not."""
        out: list[BusEvent] = []
        net = online_atc.network_name(self.cfg.online_network)
        was = self.online_tuned
        self.online_tuned = tuned = online_atc.tuned_to(self.online, own)
        phase = self.state.phase or P.PARKED.value
        self.online_best = best = online_atc.best(self.online, own, phase)
        needed = online_atc.need(phase, own)
        if was is None and tuned is not None:
            self._online_quiet()
            logging.getLogger(__name__).info("ATC: with %s %s, LocalTC quiet", net, tuned.callsign)
        elif was is not None and tuned is None:
            out += self._online_back(own, was, net)
        # Out of a releasing controller's airspace now: theirs to propose again if the flight comes back in.
        # A route along a border clips the airspace that let the flight go again a few minutes later (the tip of
        # Austria between Slovenia and Italy): it stays released a while, whatever the outline says.
        self._online_released = {a: when for a, when in self._online_released.items()
                                 if own.t - when < ONLINE_RELEASED_S
                                 or any(online_atc.airspace_of(o) == a and online_atc.covers(o, own) for o in self.online)}
        if best is not None and online_atc.airspace_of(best) in self._online_released:
            self.online_best = best = None  # they let the flight go: LocalTC's (the copilot says which)
        # COM1 on someone doing this phase's job: in their airspace, or a few miles short of it on a position up to it
        # (Wien Radar called before the boundary: they asked the pilot to, on the network's chat). Only a position
        # below the one needed (their ground, at the runway) leaves the flight to LocalTC.
        served = tuned is not None and (online_atc.works(tuned, needed, own) or online_atc.ranks_for(tuned, needed))
        self.online_gap = None
        if tuned is not None:
            self.online_back_to = None
        frequency = online_atc.frequency_text(best.frequency_mhz) if best is not None else ""
        on_theirs = best is not None and any(online_atc.same_mhz(mhz, best.frequency_mhz)
                                             for mhz in own.aircraft_mhz or (own.tx_mhz,))
        if best is not None and not served and not on_theirs and frequency not in self._online_told:
            # On one of LocalTC's controllers: they hand over, and the copilot says it's the network's after the
            # readback. Nobody of LocalTC's to say it (unicom): the copilot, now.
            if not self._online_handoff(own, best, needed) and self._online_tell(frequency, own.t):
                out.append(self._alert(own.t, "online", f"{net} connection for this airspace: {best.callsign}, set "
                                                        f"{frequency} on COM1"))
        elif best is None and tuned is not None and not served:
            # On a network frequency whose controller doesn't work this (ground, with the flight at the runway and no
            # tower, approach or centre online): LocalTC's controller for it, and where.
            self.online_gap = local = self._after_online(tuned) or self._local_for(needed, own)
            if self._online_tell(f"gap:{needed}:{tuned.callsign}", own.t):
                out.append(self._alert(own.t, "online_gap", f"No {net} controller for this from {tuned.callsign}: "
                                                            f"LocalTC's {local.station}, set {local.mhz:.3f} on COM1"))
        return out

    def _online_has(self) -> bool:
        """An online controller has the flight (the pilot's with them, or they work this airspace and phase): the
        clearances are theirs to give, and LocalTC can't know of them. "Moving without a taxi clearance" came with
        Memphis Ground on VATSIM."""
        return self.online_tuned is not None or self.online_best is not None

    def _online_handoff(self, own: OwnshipState, to: OnlineController, needed: str) -> bool:
        """The LocalTC controller working the flight hands it to the network's, as a controller would: "Itarrow 1128,
        contact Milano Radar 126.750, online on VATSIM" (the airspace by LocalTC's name for it). Only when the pilot
        is on one of LocalTC's controllers and nothing else is being said to them."""
        tuned = self.state.comms.tuned
        if own.aircraft_mhz:
            return False  # LocalTC's own radio: the readback would take that one to VATSIM's frequency, not the aircraft's
        if tuned is None or not tuned.matches(own.tx_mhz) or self.online_tuned is not None \
                or online_atc.same_mhz(own.tx_mhz, to.frequency_mhz) \
                or any(item.handoff_to is not None for item in self._scheduled):
            return False  # (COM1 on unicom, just off the network: no LocalTC controller there to say anything)
        local = self._local_for(needed, own)
        station = local.station
        if to.kind in ("CTR", "FSS") and (area := online_atc.area_of(to)) is not None:
            station = area.name  # their airspace's name ("Roma Radar" for LIRR_NE_CTR), not the sector still flown
        self._schedule(own.t, "common.contact", {"station": station, "frequency": to.frequency_mhz}, tuned,
                       handoff_to=Facility(local.controller, station, to.frequency_mhz, local.airport))
        return True

    def _online_tell(self, key: str, t: float) -> bool:
        """Once a frequency: the pilot heard it (it came every ten minutes, "constantly reminding us", over the
        controllers they were already talking to)."""
        if key in self._online_told:
            return False
        self._online_told[key] = t
        return True

    def _after_online(self, left: OnlineController) -> Facility | None:
        """LocalTC's controller for the airspace after the ones ``left`` worked, along the flight (the frequency
        plan): released by an online approach, the centre beyond it; by an online FIR, the next FIR, not LocalTC's
        version of the one just left. None: nothing of theirs on the plan (or someone online has the next one too:
        the pilot is told of them)."""
        rows = self._airspaces()
        theirs = [i for i, (_, _, c) in enumerate(rows) if c is not None and c.callsign == left.callsign]
        if not theirs:
            return None
        # Their airspace on the way out, or on the way in (an approach can work both ends of a short flight).
        runs = [[theirs[0]]]
        for i in theirs[1:]:
            if i == runs[-1][-1] + 1:
                runs[-1].append(i)
            else:
                runs.append([i])
        run = runs[-1] if self._arriving else runs[0]
        for _, local, c in rows[run[-1] + 1:]:
            if c is not None:
                return None
            if local is not None:
                return local
        return None

    def _local_for(self, needed: str, own: OwnshipState) -> Facility:
        """LocalTC's controller for a position the network has nobody on: in the air, the one LocalTC itself would
        have the flight with where it is (as joining in flight works it out: at 24,000 ft over Malpensa that's the
        centre, not departure); on the ground, the working airport's (the next one up it has), else the centre."""
        phase = P(self.state.phase) if self.state.phase else P.PARKED
        if not own.on_ground and phase in JOIN_PHASES and (to := self._join_target(own, phase)) is not None:
            return to
        airport = self._working_airport()
        ladder = {"DEL": ("clearance", "ground", "tower"), "GND": ("ground", "tower"), "TWR": ("tower",),
                  "APP": ("approach", "departure") if self._arriving else ("departure", "approach")}.get(needed, ())
        for controller in ladder:
            found = next((f for f in self.facilities if f.controller == controller and f.airport == airport), None)
            if found is not None:
                return found
        return self._sector_candidate(own) or self._center()

    def frequency_plan(self) -> list[dict[str, Any]]:
        """The flight's airspaces in order, each with its frequency and who works it: the departure's delivery, ground,
        tower and departure, the FIRs along the route, the destination's arrival, tower and ground. With an online
        network, a position its controllers work (their own, or top-down one below theirs nobody's on) is theirs,
        worked out as the flight will be (``online_atc.pick``); the rest is LocalTC's."""
        return [row for row, _, _ in self._airspaces()]

    def _airspaces(self) -> list[tuple[dict[str, Any], Facility | None, OnlineController | None]]:
        """``frequency_plan``'s rows, each with LocalTC's controller for it and the online one working it (or None)."""
        st = self.state
        network = self.cfg.online_network
        online = self.online if network else ()
        net = online_atc.network_name(network) if network else ""
        rows: list[tuple[dict[str, Any], Facility | None, OnlineController | None]] = []
        taken = tuple(f.mhz for f in self.facilities if f.controller != "center")

        def local_at(geo, *controllers: str) -> Facility | None:
            for controller in controllers:
                found = next((f for f in self.facilities if f.controller == controller and f.airport == geo.icao), None)
                if found is not None:
                    return found
            return None

        def row(space: str, part: str, needed: str, local: Facility | None, where: OwnshipState) -> None:
            c = online_atc.pick(online, where, needed) if online else None
            if c is not None:
                rows.append(({"space": space, "part": part, "position": needed, "mhz": c.frequency_mhz, "who": net,
                              "station": c.callsign, "online": True, "top_down": c.kind != needed}, local, c))
            elif local is not None:
                rows.append(({"space": space, "part": part, "position": needed, "mhz": local.mhz, "who": "LocalTC",
                              "station": local.station, "online": False, "top_down": False}, local, None))

        def airport_rows(geo, part: str, arriving: bool) -> None:
            a = geo.airport
            ground = online_atc.point(a.lat, a.lon, ground=True, alt_ft=a.elev_ft, agl_ft=0.0)
            up = online_atc.point(a.lat, a.lon, ground=False, alt_ft=a.elev_ft + 6000, agl_ft=6000.0)
            terminal = ("approach", "departure") if arriving else ("departure", "approach")
            ordered = [("Delivery", "DEL", ("clearance", "ground", "tower"), ground),
                       ("Ground", "GND", ("ground", "tower"), ground), ("Tower", "TWR", ("tower",), ground),
                       ("Arrival" if arriving else "Departure", "APP", terminal, up)]
            if arriving:
                ordered = [ordered[3], ordered[2], ordered[1]]  # the way in: approach, tower, ground
            for name, needed, controllers, where in ordered:
                local = local_at(geo, *controllers)
                if local is None and needed == "APP" and (area := self.airspace.center_at(a.lat, a.lon)) is not None:
                    # No approach of its own in the sim's data (Linate): the centre works its arrivals and departures.
                    nearby = [g.airport for g in self.tracker.context_builder.airports.values()
                              if g.distance_nm(a.lat, a.lon) < SECTOR_NEAREST_NM]
                    local = area_center(area.name, nearby, None, taken)
                row(f"{geo.icao} {name}", part, needed, local, where)

        origin, dest = self.geometry(st.flight.origin), self.geometry(st.flight.destination)
        if origin is not None:
            airport_rows(origin, "departure", False)
        ends = [(g.airport.lat, g.airport.lon) for g in (origin, dest) if g is not None]
        path = ends[:1] + [(f.lat, f.lon) for f in self.cfg.route] + ends[1:]
        cruise = float(st.assignments.cruise_ft or st.flight.cruise_ft or 30000)
        seen: list[str] = []
        for lat, lon in online_atc.along(path) if len(path) >= 2 else path:
            area = self.airspace.center_at(lat, lon)
            if area is None or (seen and seen[-1] == area.id):
                continue
            seen.append(area.id)
            nearby = [g.airport for g in self.tracker.context_builder.airports.values()
                      if g.distance_nm(lat, lon) < SECTOR_NEAREST_NM]
            row(f"{area.name} ({area.id})", "enroute", "CTR", area_center(area.name, nearby, None, taken),
                online_atc.point(lat, lon, ground=False, alt_ft=cruise, agl_ft=cruise))
        if dest is not None:
            airport_rows(dest, "arrival", True)
        return rows

    def _online_quiet(self) -> None:
        """With the online controller now: whatever LocalTC had to say, or waited for, is theirs, and so are the
        level, heading, speed and squawk (theirs to give: LocalTC's last ones aren't checked, by it or the copilot).
        The flight plan waits until LocalTC has the flight again."""
        self._scheduled = []
        self.state.pending = None
        self._joining = None
        a = self.state.assignments
        a.altitude_ft = a.heading = a.speed_kt = a.squawk = None

    def _online_switch(self, network: str) -> list[BusEvent]:
        """The pilot chose another network in flight (Only LocalTC, VATSIM hybrid, IVAO hybrid): from now on, nothing
        restarted. With COM1 on the old network's controller, LocalTC takes the flight on from where it is."""
        was, old = self.online_tuned, self.cfg.online_network
        self.cfg.online_network = network if network in online_atc.NETWORKS else ""
        self.online, self.online_best, self.online_tuned, self.online_gap = (), None, None, None
        self._online_told.clear()
        logging.getLogger(__name__).info("ATC: online network now %s", self.cfg.online_network or "none")
        own = self.state.aircraft
        if was is None or own is None:
            return []
        now = online_atc.network_name(self.cfg.online_network) if self.cfg.online_network else "LocalTC only"
        return self._online_back(own, was, online_atc.network_name(old), why=f"{now} now")

    def _online_back(self, own: OwnshipState, left: OnlineController, net: str, *, why: str = "") -> list[BusEvent]:
        """Off the online controller's frequency (retuned, they're gone, or the pilot left the network): LocalTC's ATC
        takes the flight on from where it is, as if it had just joined it (what the network's controllers gave is taken
        as given)."""
        st, t = self.state, own.t
        gone = all(c.callsign != left.callsign for c in self.online)
        st.comms.last_atc_t = st.comms.last_pilot_t = t  # no "how do you read?" the moment it's back
        phase = P(st.phase) if st.phase else P.PARKED
        if phase in JOIN_PHASES:
            self._join_in_progress(own, phase)
        elif phase is not P.PARKED:
            st.clearances.setdefault("ifr", Clearance("ifr", "clearance.ifr", "clearance", t, readback="correct"))
        # Where the pilot goes now (the network's "contact unicom 122.8" isn't it): LocalTC's controller for here.
        self.online_back_to = self._after_online(left) or self._local_for(online_atc.need(st.phase or P.PARKED.value,
                                                                                           own), own)
        logging.getLogger(__name__).info("ATC: off %s %s, LocalTC back", net, left.callsign)
        if not gone:
            self._online_released[online_atc.airspace_of(left)] = own.t  # sent on: their airspace isn't proposed again
        why = why or (f"{left.callsign} has left {net}" if gone else f"off {left.callsign}")
        return [self._alert(t, "online_back", f"{why}: LocalTC ATC is back")]

    def _join_in_progress(self, own: OwnshipState, phase: P) -> None:
        """LocalTC started with the flight already under way (the app restarted in the air, a flight loaded in the
        cruise): what happened before is taken as done, as it would have been. The IFR clearance, the takeoff and the
        SID behind it; the squawk the aircraft has; level, the level it's at; climbing, the climb goes on from the
        check-in. Which controller the flight is with is worked out from where it is (``_joined_with``), and its
        first call there is the check-in."""
        st, t = self.state, own.t
        self._joining = phase
        planned = (self.cfg.origin or "").upper()
        if planned and not st.flight.origin:
            # Never seen parked at it: the plan's origin is where it came from (its departure controllers, its SID).
            st.flight.origin = planned
            if self.geometry(planned) is None and planned not in self._requested:
                self._requested.add(planned)
                self.airport_requests.append(planned)
            self._rebuild_facilities()
        logging.getLogger(__name__).info("ATC: joined in flight, %s at %.0f ft", phase.value.lower(), own.alt_indicated_ft)
        if phase is P.TAXI_IN:
            self._landed = True
        for kind, iid, controller in (("ifr", "clearance.ifr", "clearance"), ("takeoff", "tower.takeoff", "tower")):
            st.clearances.setdefault(kind, Clearance(kind, iid, controller, t, readback="correct"))
        st.flags.add("on_course")
        cruise = st.assignments.cruise_ft or st.flight.cruise_ft
        if cruise:
            self._assign(cruise_ft=cruise)
        if not own.on_ground and abs(own.vs_fpm) < 300:
            self._assign(altitude_ft=int(round(own.alt_indicated_ft, -2)))
            self._join_level_t = t + JOIN_SETTLE_S, int(round(own.alt_indicated_ft, -2))
        if own.squawk and own.squawk not in RESERVED_SQUAWKS and own.squawk not in ("7000", "7500", "7600", "7700"):
            self._assign(squawk=own.squawk)

    def _join_level(self, own: OwnshipState) -> None:
        """Joined level, a little later: the level it's really at. The sim's altimeter reads the true altitude for the
        first second after a flight loads (36,990 ft at FL390), and the flight was "2,000 high, we're cleared FL371"."""
        if self._join_level_t is None or own.t < self._join_level_t[0]:
            return
        taken, self._join_level_t = self._join_level_t[1], None
        st = self.state
        if not own.on_ground and abs(own.vs_fpm) < 300 and st.assignments.altitude_ft == taken:  # (nothing given since)
            level = int(round(own.alt_indicated_ft, -2))
            cruise = st.assignments.cruise_ft or st.flight.cruise_ft
            self._assign(altitude_ft=cruise if cruise and abs(level - cruise) <= 300 else level)

    def _resumed(self, own: OwnshipState, was_with: Facility | None) -> list[BusEvent]:
        """The sim loaded the flight again in the air: everything stays as it was. The radios came back on whatever the sim
        sets them to: the controller it was with (or the one for where it is now, picked up further on) is where it
        should be, the copilot tunes it, and the pilot's told."""
        st = self.state
        self._place_on_route(own)
        phase = P(st.phase) if st.phase else None
        there = self._join_target(own, phase) if phase in JOIN_PHASES and phase is not P.TAXI_IN else None
        to = there if there is not None and (was_with is None or was_with.controller == there.controller) else was_with
        logging.getLogger(__name__).info("ATC: the sim loaded the flight again, the same one carries on (%s)",
                                         to.station if to is not None else "no controller")
        if to is None:
            return []
        self.joined_back = was_with is not None and was_with.station == to.station
        self.joined_to, self._joining = to, None
        st.comms.expected = to
        if to.controller == "center":
            self._sector, self._sector_since = to, own.t
            self._radar_seen.setdefault(to.station, to)
        return [self._alert(own.t, "resumed", f"The sim loaded the flight again: carrying on with {to.station} on "
                                              f"{to.mhz:.3f}, your clearances as they were.")]

    def _joined_with(self, own: OwnshipState) -> list[BusEvent]:
        """Joined in flight: the controller the flight should be talking to, once the airports are known. It's where
        the pilot is sent (``comms.expected``), its first call there the check-in; the pilot is told where that is."""
        st, phase = self.state, self._joining
        self._place_on_route(own)
        to = self.online_back_to or self._join_target(own, phase)
        if to is None:
            return []  # (its airport not loaded yet: asked again next second)
        self._joining = None
        if to.controller == "center":
            self._sector, self._sector_since = to, own.t
            self._radar_seen.setdefault(to.station, to)
        st.comms.expected = to
        self.joined_to, self.joined_back = to, False
        return [self._alert(own.t, "joined", f"Joined in flight, {phase.value.lower()}: call {to.station} on "
                                             f"{to.mhz:.3f}. Your clearance, takeoff and squawk are taken as given.")]

    def _join_target(self, own: OwnshipState, phase: P) -> Facility | None:
        """The controller a flight joined in flight (or handed back from an online network) should be with where it
        is: the destination's ground or tower once down or close in, its approach low near it, the departure's low
        near the origin, else the centre for where it is. None until the airports it needs are loaded."""
        st = self.state
        origin, dest = self.geometry(st.flight.origin), self.geometry(st.flight.destination)
        if (st.flight.origin and origin is None and phase is P.DEPARTURE) or (st.flight.destination and dest is None
                                                                             and phase is not P.DEPARTURE):
            return None

        def at(geo, controller: str) -> Facility | None:
            return next((f for f in self.facilities if f.controller == controller and geo is not None
                         and f.airport == geo.icao), None)

        def near(geo, nm: float) -> bool:
            return geo is not None and geo.distance_nm(own.lat, own.lon) <= nm

        low = own.alt_indicated_ft < JOIN_TERMINAL_FT
        to = None
        if phase is P.TAXI_IN:
            to = at(dest, "ground") or at(dest, "tower")
        elif phase in (P.APPROACH, P.LANDING) and near(dest, JOIN_TOWER_NM):
            to = at(dest, "tower") or at(dest, "approach")
        elif phase in (P.ARRIVAL, P.APPROACH, P.CRUISE) and near(dest, JOIN_TERMINAL_NM) and low \
                and not (phase is P.CRUISE and near(origin, JOIN_TERMINAL_NM)):
            # (Low and near the destination is its approach whatever the phase says yet: rejoined at 5,000 ft 30 miles
            # out of Paris, "cruise" for the first seconds, the flight was sent to Reims Control, which then cleared
            # it to "descend" to FL150)
            to = at(dest, "approach")
        elif phase is P.DEPARTURE and near(origin, JOIN_TERMINAL_NM) and low:
            to = at(origin, "departure")
        return to or self._sector_candidate(own) or self._center()

    def _on_phase_change(self, change: PhaseChanged, own: OwnshipState) -> list[BusEvent]:
        st, t = self.state, change.t
        out: list[BusEvent] = []
        phase = P(change.phase)
        if phase is P.TAXI_IN and change.previous == P.LANDING.value:
            self._landed = True  # down at the end of a flight: a gate now is the end of it
            # Down: whatever was still said to the aircraft in the air is over (Las Vegas repeated "go around" to a
            # flight already rolling out, then asked how it read).
            airborne = ("tower.go_around", "approach.", "center.", "departure.", "tower.land", "tower.continue",
                        "tower.sequence", "common.traffic", "common.climb", "common.descend")
            if st.pending is not None and st.pending.instruction_id.startswith(airborne):
                st.pending = None
            self._scheduled = [s for s in self._scheduled if not s.instruction_id.startswith(airborne)]
            self._going_around = False
        elif phase is P.DEPARTURE and change.previous == P.TAKEOFF.value:
            self._landed = False  # off again (a touch and go, another leg): not before it's airborne
            # Off the ground: what was still to be said about the runway is over (a takeoff clearance said again,
            # after a "did you copy?", with the aircraft already climbing out).
            on_ground = ("tower.takeoff", "tower.luaw", "tower.hold_short", "tower.continue_hold_short", "tower.stop_takeoff",
                         "ground.")
            if st.pending is not None and st.pending.instruction_id.startswith(on_ground):
                st.pending = None
            self._scheduled = [s for s in self._scheduled if not s.instruction_id.startswith(on_ground)]
        elif phase is P.TAKEOFF:
            # (Still landed until it's off the ground: a "takeoff" from the rollout that went no further, at Orlando,
            # put ground back at O'Hare.) The taxi-out's runway crossings are behind: the destination's runway of the
            # same name ("13/31") was "crossed" again just off it after landing, with no taxi-in given yet.
            self._crossings, self._crossed, self._crossed_over = (), set(), set()
            self._crossing, self._tower_crosses = None, ""  # (nor cleared across it, or tower's to cross, before it has landed)
            self._crossing_seen.clear()
            self._deice_pin, self._deice_stage = None, ""  # (de-iced, or not, it's flying now)
        if change.previous is not None and P(change.previous) is P.PARKED and st.assignments.departure_gate is None:
            geo = self.geometry(st.flight.origin) if st.flight.origin else None
            gate = stands.parked_at(geo, own.lat, own.lon, self._real_gates(geo.icao)) if geo is not None else None
            self._assign(departure_gate=gate.display if gate is not None else None)
        # Only where there's a controller to clear it: an untowered field's pilots announce themselves on the CTAF.
        if phase is P.TAXI_OUT and change.previous in (P.PARKED, P.PUSHBACK) and "taxi" not in st.clearances \
                and st.flight.origin and self._staffed(st.flight.origin, "ground", "tower") and not self._online_has():
            out.append(self._alert(t, "taxi_without_clearance", "moving without a taxi clearance"))
            ground = self.facility("ground")
            if ground is not None and st.comms.tuned is not None and st.comms.tuned.controller == "ground":
                self._schedule(t, "ground.hold_position", {}, ground, delay=False)
        elif phase is P.TAKEOFF and "takeoff" not in st.clearances and self._staffed(self._working_airport(), "tower") \
                and not self._online_has():
            out.append(self._alert(t, "takeoff_without_clearance", "takeoff roll without a takeoff clearance"))
        elif phase is P.TAXI_IN and change.previous == P.LANDING and "landing" not in st.clearances \
                and self._staffed(self._working_airport(), "tower") and not self._online_has():
            out.append(self._alert(t, "landed_without_clearance", "landed without a landing clearance"))
        elif phase is P.DEPARTURE and change.previous == P.LANDING and self._vfr:
            self._vfr_touch_and_go(t)  # a touch and go, or a VFR go-around: round the pattern again
        elif phase is P.DEPARTURE and change.previous == P.LANDING and st.comms.tuned is not None:
            self._go_around(None, st.comms.tuned, t, own)  # went around without saying so: tower gives the instructions
        return out

    def _monitor(self, own: OwnshipState) -> list[BusEvent]:
        """Automatic ATC calls and alerts that don't wait for the pilot."""
        st, ctx, t = self.state, self._dest_context(), own.t  # (a final at another airfield is not the approach)
        out: list[BusEvent] = []
        if self.route and self.route.fixes:
            self._track_route(own)  # the fixes flown by, every second (``_next_fix`` never offers one before them)
        if own.squawk == "7700" and "squawk_7700" not in st.flags:
            st.flags.add("squawk_7700")
            out.append(self._alert(t, "emergency", "squawking 7700"))

        # Accusing a pilot of a runway incursion takes the sim's own word for it. The runway polygon is
        # built from a centre point, a length and a width, and where a taxiway runs close alongside one
        # -- Vancouver's INNER past runway 13 -- it covers ground the aircraft is entitled to be on.
        on_runway_now = ctx.on_runway and own.on_runway
        entered_runway = on_runway_now and self._was_on_runway is False  # starting on a runway isn't an incursion
        self._was_on_runway = on_runway_now
        if on_runway_now and ctx.runway is not None:
            self._crossed_over.add(ctx.runway.name)  # (its line on the far side is behind them now, not one to hold at)
        if self._crossing is not None and not on_runway_now and self._was_crossing:
            self._crossing = None  # over it and off the other side: the clearance to cross is used up
        self._was_crossing = on_runway_now and self._crossing is not None
        if self._ran_onto is not None and not on_runway_now:
            self._crossed.add(self._ran_onto)  # across it, cleared or not: nothing still to wait for (tower never came)
            self._ran_onto = None
        if entered_runway and own.on_ground and st.phase in (P.TAXI_OUT, P.RUNWAY_HOLD):
            crossing = ctx.runway is not None and ctx.runway.name == self._crossing
            if not ({"takeoff", "line_up"} & st.clearances.keys()) and not crossing:
                where = f"runway {ctx.runway.name}" if ctx.runway else "a runway"
                out.append(self._alert(t, "runway_incursion", f"entered {where} without clearance"))
                self._ran_onto = ctx.runway.name if ctx.runway is not None else None

        if (entered := self._vfr_class_b_watch(own)) is not None:
            out.append(entered)
        out += self._vfr_airspace_watch(own)  # Class C and D, the control zones, Class A
        if self.cfg.unscripted and not self._transmitting(t) and self._stop_takeoff(own):
            return out  # an aircraft about to be on the runway ahead of the takeoff roll: that can't wait either
        if self.cfg.unscripted and st.phase is not None and P(st.phase) in (P.APPROACH, P.LANDING) \
                and not self._transmitting(t) and (self._runway_conflict(own) or self._not_with_tower(own)):
            # Short final onto an occupied runway: "go around" can't wait for a quiet moment, and the last mile
            # and a half is the landing phase (Seattle's A350 lined up on 34R with this aircraft 1.2 nm out).
            return out
        if self.cfg.unscripted and st.phase is not None and own.on_ground and self._can_call(t, own) \
                and self._ground_conflict(own):
            return out
        if self.cfg.unscripted and st.phase is not None and self._can_call(t, own) and self._watch_conditions(own):
            return out  # a condition on a clearance met, run out or not kept to: what follows from it
        if self.cfg.unscripted and st.phase is not None and own.on_ground and self._can_call(t, own) and self._push_watch(own):
            return out  # a push held at the gate, released
        if st.phase is not None and own.on_ground and self._on_wrong_runway(own):
            return out
        if self.cfg.unscripted and st.phase is not None:
            out += self._watch(own)
        if st.phase is None or not self._can_call(t, own):
            return out
        phase = P(st.phase)
        tuned = st.comms.tuned.controller if st.comms.tuned else None
        if tuned == "center" and self._center_works_approach(own):
            tuned = "approach"  # no approach controller at the destination: the centre vectors, clears and hands over
        if self.cfg.unscripted and phase in AIRBORNE_PHASES:
            ifr = not self._vfr  # vectors, and altitude and heading checks, are for IFR flights
            tuned_facility = st.comms.tuned
            if self._runway_conflict(own) or self._emergency_handling(own) or self._diversion_waiting(own) \
                    or self._diversion_vectors(own) \
                    or (ifr and self._low_altitude(own)) \
                    or self._sequence_on_final(own) or self._lost_approach(own) \
                    or (ifr and self.cfg.unscripted and self._seq_watch(own, tuned_facility)) \
                    or (ifr and self._holds(own, tuned_facility)) \
                    or (ifr and self._watch_amendments(own, tuned_facility)) \
                    or (ifr and self.cfg.unscripted and self._flow_watch(own, tuned_facility)) \
                    or (ifr and self._hazards_ahead(own, tuned_facility) if tuned_facility is not None else False) \
                    or (ifr and self._off_course(own, tuned_facility) if tuned_facility is not None else False) \
                    or (ifr and self._radar_vectors(own)) or self._traffic_advisory(own) \
                    or (ifr and self._altitude_check(own)) or (ifr and self._heading_check(own)):
                return out

        def once(flag: str) -> bool:
            if flag in st.flags:
                return False
            st.flags.add(flag)
            return True

        spoke_here = (st.comms.last_pilot_t or -math.inf) >= self._tuned_since  # news waits for the check-in
        # (A new ATIS letter isn't announced on its own: pilots found "information Juliett is now current" every few
        # minutes nothing like the real thing. The next clearance mentions it, or the pilot's check-in with the old
        # letter gets the new one: ``_atis_note``.)
        if self._tower_crosses and tuned == "tower" and spoke_here and st.pending is None and own.on_ground \
                and phase in (P.TAXI_OUT, P.RUNWAY_HOLD, P.TAXI_IN) and self._arrival_on(
                    st.flight.origin if not self._landed else st.flight.destination, self._tower_crosses, CROSS_HOLD_NM) is None \
                and self._rolling_toward(st.flight.origin if not self._landed else st.flight.destination, self._tower_crosses, own) is None:
            self._tower_crossing(t, st.comms.tuned, self._landed_side(self.tracker.context.airport, self._tower_crosses)
                                 if self._landed else self._tower_crosses.split("/")[0], self._tower_crosses)
        elif phase in (P.TAXI_OUT, P.RUNWAY_HOLD, P.TAXI_IN) and self._crossing_taken_back(own):
            pass
        elif phase in (P.TAXI_OUT, P.RUNWAY_HOLD, P.TAXI_IN) and tuned == "ground" and (crossing := self._crossing_due(own)) is not None:
            hold = self.tracker.context.hold_short
            side = hold.end.ident if hold is not None and hold.runway.name == crossing else crossing.split("/")[0]
            self._cross(t, own, crossing, side)
        elif phase is P.TAXI_IN and tuned == "ground" and st.pending is None and self._gate_changed:
            # A gate asked for (and approved by Airport Ops) after ground gave the way in: the route to the new one.
            self._gate_changed = False
            self._taxi_in_route = None
            st.clearances.pop("taxi_in", None)
            self._taxi_in(t, st.comms.tuned, own)
        elif phase is P.TAXI_IN and tuned == "ground" and st.pending is None and (taken := self._gate_now_taken(own)) is not None:
            # The sim puts parked aircraft at the gates only as the flight comes close: one given free can be taken
            # by the time it gets there (a Cessna at gate 76). Ground says so and gives another, before it's reached.
            self._gates_taken.add(taken.index)
            self._taxi_in_route = None
            st.clearances.pop("taxi_in", None)
            self._taxi_in(t, st.comms.tuned, own, busy=taken)
        elif phase in (P.CRUISE, P.ARRIVAL) and tuned in ("center", "approach") and st.pending is None \
                and st.assignments.approach and st.assignments.arrival_runway and "approach" not in st.clearances \
                and not self._vectors_named and not self._going_around \
                and (geo := self.geometry(st.flight.destination)) is not None \
                and geo.distance_nm(own.lat, own.lon) > RUNWAY_CHANGE_MIN_NM \
                and (now_end := self._arrival_runway_changed(own)) is not None \
                and once(f"arrival_runway_change:{now_end.ident}"):
            # The destination's runway in use changed (a new ATIS, the traffic turned round) before the approach
            # clearance: the new one, said. Dubai's ATIS went from 30L to 12R and back with the A380 kept on 12R, to a
            # tailwind and a go-around for the traffic landing the other way.
            if (approach := self._set_arrival(now_end.ident, None, own)) is not None:
                self._schedule(t, "common.runway_change", {"approach": approach}, st.comms.tuned)
        elif phase is P.TAXI_OUT and tuned == "ground" and "taxi" in st.clearances and "takeoff" not in st.clearances \
                and st.pending is None and not self._departure_override \
                and (info := self.current_atis(st.flight.origin)) is not None \
                and (st.assignments.atis or "") != info.letter \
                and (now_end := self._runway_end(st.flight.origin, own)) is not None \
                and st.assignments.departure_runway and now_end.ident != st.assignments.departure_runway \
                and now_end.ident == info.runway and self._tailwind_on(st.flight.origin, st.assignments.departure_runway) \
                and once(f"runway_change:{info.letter}"):
            # The ATIS changed the runway in use while taxiing out: a new route to the new one, from where the
            # aircraft is, never on to the old one the other way.
            self._taxi_out(t, st.comms.tuned, own, atis=st.assignments.atis)
        elif phase in (P.RUNWAY_HOLD, P.TAXI_OUT) and tuned == "tower" and self._takeoff_wait is not None \
                and "takeoff" not in st.clearances and st.pending is None:
            self._release(t, st.comms.tuned, self._takeoff_wait, answering=False)
        elif phase is P.TAXI_OUT and self._works_ground(tuned) and not self._vfr and "taxi" in st.clearances \
                and st.pending is None and own.gs_kt >= 3.0 and not [r for r in self._crossings if r not in self._crossed] \
                and self._deice_stage not in ("set", "taxi", "there") \
                and (left := self._taxi_left_m(own)) is not None and left <= TOWER_HANDOFF_M and once("handoff_tower"):
            if (tower := self.facility("tower")) is not None:
                self._handoff(t, "ground.handoff_tower", st.comms.tuned, tower)
        elif phase is P.RUNWAY_HOLD and self._works_ground(tuned) and "taxi" in st.clearances \
                and not [r for r in self._crossings if r not in self._crossed] \
                and self._at_departure_runway(st.assignments.departure_runway or "") and once("handoff_tower"):
            # (A runway still to cross first: holding short of Pueblo's 35 on the way to 08R isn't being at 08R. It was
            # sent to tower there, and cleared for takeoff on 08R from 35's hold line.)
            if (tower := self.facility("tower")) is not None:
                self._handoff(t, "ground.handoff_tower", st.comms.tuned, tower)
        elif self._vfr and self._vfr_monitor(t, own, phase, tuned, once):
            pass  # VFR: frequency change, flight following, pattern (atc_core/vfr.py)
        elif phase is P.DEPARTURE and own.alt_agl_ft > 500 and tuned == "tower" and not self._going_around \
                and st.comms.tuned.airport in (None, st.flight.origin) and once("handoff_departure"):
            if (departure := self.facility("departure") or self._center()) is not None:
                if departure.controller == "center":
                    # Straight to a centre (no departure controller): the cruise's first sector, or no centre ever
                    # handed it on (Albuquerque Center from Flagstaff all the way to Eugene).
                    self._sector, self._sector_since = departure, t
                    self._radar_seen.setdefault(departure.station, departure)
                    once("handoff_center")
                self._handoff(t, "tower.handoff_departure", st.comms.tuned, departure)
        elif tuned == "departure" and self._leaving_departure(own, phase) and once("handoff_center"):
            center = self._center()
            if self.center_area(own) is not None and (here := self._sector_candidate(own)) is not None \
                    and here.station != center.station:
                center = here  # climbed out into the next centre's airspace already: that one takes it
            self._sector, self._sector_since = center, t  # the first sector of the cruise
            self._radar_seen.setdefault(center.station, center)
            self._handoff(t, "departure.handoff_center", st.comms.tuned, center)
        elif phase in (P.DEPARTURE, P.CRUISE, P.ARRIVAL) and tuned == "center" and not self._arriving_in_area(own) \
                and not (self._shortcut_offer is not None and t - self._shortcut_offer.t < OFFER_HOLD_S) \
                and (crossing := self._sector_crossing(own)) is not None:
            # (A direct just offered gets its answer first: Madrid offered OSPOK and handed the flight to Barcelona
            # eight seconds later.)
            # Whatever the phase says: a flight climbing, level or descending across a centre boundary is
            # handed to the next centre (a detector that missed the cruise once kept one on Denver to Seattle).
            if self._sector is not None:
                self._sector_left = (self._sector.station, t)
            self._sector, self._sector_since = crossing, t
            self._radar_seen.setdefault(crossing.station, crossing)
            self._handoff(t, "center.handoff_center", st.comms.tuned, crossing)
        elif phase in (P.DEPARTURE, P.CRUISE) and tuned in ("center", "departure") and (step := self._climb_due(own)) is not None:
            self._reaching_t = None
            self._schedule(t, "common.climb", {"altitude": step}, st.comms.tuned, delay=False,
                           on_issue=lambda: self._assign(altitude_ft=step))
        elif phase in (P.DEPARTURE, P.CRUISE) and tuned in ("center", "departure") and "descend" not in st.flags \
                and not self._holding() \
                and (phase is P.CRUISE or own.alt_indicated_ft >= 18000) \
                and (self._descent_due(own) or self._started_down(own)) \
                and (plan := self._arrival_plan(own)) is not None:
            self._clear_descent(t, own, st.comms.tuned, plan)
        elif phase in (P.CRUISE, P.ARRIVAL) and tuned in ("center", "approach") and "descend" in st.flags \
                and st.pending is None and not self._going_around and self.diversion.target is None and self._descent_ignored(own):
            self._descent_told, self._descent_told_t = self._descent_told + 1, t
            self._schedule(t, "common.descend_now" if self._descent_told == 1 else "common.descend_intentions", {}, st.comms.tuned,
                           delay=False, expects_readback=False)
        elif phase in (P.ARRIVAL, P.APPROACH) and tuned in ("center", "departure") and self._holding():
            pass  # in the hold: the descent and approach come after it
        elif phase in (P.ARRIVAL, P.APPROACH) and tuned in ("center", "departure"):
            if "descend" not in st.flags and self._descent_due(own, lead_min=EARLY_DESCENT_MIN) \
                    and (plan := self._arrival_plan(own)) is not None:
                self._clear_descent(t, own, st.comms.tuned, plan, late=True)  # started down (or arrived) before being cleared
            elif (
                self._arriving_in_area(own)
                and (approach := self._destination_approach()) is not None and once("handoff_approach")
            ):
                self._handoff(t, "center.handoff_approach", st.comms.tuned, approach)
        elif phase in (P.ARRIVAL, P.APPROACH, P.LANDING) and tuned == "approach" and "approach" in st.clearances \
                and st.clearances["approach"].instruction_id in ("approach.intercept_cleared", "approach.intercept_visual",
                                                                 "approach.intercept_course", "approach.cleared_star") \
                and ctx.final is not None and ctx.final.distance_nm <= TOWER_AT_NM + 4 and (tower := self.facility("tower")) is not None \
                and once("approach_tower"):
            self._handoff(t, "approach.handoff_tower", st.comms.tuned, tower)  # established: over to tower
        elif phase in (P.ARRIVAL, P.APPROACH, P.LANDING) and tuned == "approach" and "approach" in st.clearances \
                and self._untowered_arrival() and ctx.final is not None and ctx.final.distance_nm <= TOWER_AT_NM + 4 \
                and st.pending is None and once("approach_advisory"):
            self._advisory(t, own, st.comms.tuned)  # no tower to send it to: the field's radio, or the advisory frequency
        elif phase in (P.ARRIVAL, P.APPROACH, P.LANDING) and tuned == "approach" and "approach" not in st.clearances:
            # The approach is cleared well before the aircraft is established, not as it crosses the
            # threshold of the approach phase: a pilot flying an ILS wants the clearance before
            # intercepting, with time to brief it and change to tower.
            vectoring = self._vector_leg in ("join", "downwind", "base", "straight_in")  # the intercept will clear it
            # ... unless the pilot flew onto the final by themselves, vectors or not (San Diego's 27, the turns not
            # taken): established, it's cleared for the approach and sent to tower, not left to land unannounced.
            established = ctx.final is not None and ctx.final.distance_nm <= TOWER_AT_NM + 4 \
                and abs(ctx.final.lateral_m) <= ESTABLISHED_M
            if self._joining_final(own) and (not vectoring or established) and not self._holding() \
                    and (spoke_here or t - self._tuned_since >= MISSED_CHECKIN_S or established):
                # (Not from the hold: Haneda's ARLON hold is on 34L's final, and the flight was cleared for the approach
                # going round it: "how can we be cleared but still in the holding pattern". It's let out of it first.)
                self._vector_leg = self._vector_side = None
                self._clear_approach(t, own, st.comms.tuned, delay=False)
            else:
                out += self._ambient(own)  # (the others on the frequency meanwhile: Haneda's approach was silent 13 minutes)
        elif phase in (P.ARRIVAL, P.APPROACH, P.LANDING) and tuned == "tower" and "landing" not in st.clearances \
                and not self._going_around:
            on_final = phase is P.LANDING or (ctx.final is not None and ctx.final.distance_nm <= LANDING_CLEARANCE_NM)
            runway = self._landing_runway(own)
            # Cleared once the runway is empty and nobody's still ahead on the same final: the one in front is
            # cleared first. Cleared behind an A321 on a two mile final, then told "number two", sounded backwards.
            occupying = self._traffic_on_runway(own, runway) if runway is not None else None
            if on_final and not spoke_here and t - self._tuned_since < TOWER_CHECKIN_WAIT_S:
                pass  # the pilot's call first (Kennedy Tower cleared to land the instant it was tuned, unannounced)
            elif on_final and (runway is None or (occupying is None and self._traffic_ahead(own, runway) is None)):
                self._clear_to_land(t, own, st.comms.tuned, delay=False)
            elif on_final and occupying is not None and self.cfg.unscripted and self._departing_ahead(own, runway, occupying):
                self._clear_after_departure(t, own, st.comms.tuned, runway, occupying)
            elif on_final and occupying is not None and self.conditions.active("vacate") is None \
                    and t - self._continued_t > CONTINUE_EVERY_S:
                self._continued_t = t
                kind = self._aircraft(occupying)
                what = f"{kind.display} " if kind is not None else ""
                said = f"{kind.spoken} " if kind is not None else ""
                from localtc.atc_core.conditions import Condition

                self.conditions.add(Condition("vacate", t, "tower.continue_traffic", occupying.object_id,
                                              f"the {what}on the runway".replace("  ", " "), runway, until_t=t + 300))
                self._schedule(t, "tower.continue_traffic", {"message": self.library.say(
                                   "traffic_vacating", message=kind if kind is not None else Phrase("", ""))},
                               st.comms.tuned, delay=False, expects_readback=False)
            elif not on_final:
                out += self._ambient(own)  # (tower's other traffic while this one's still out on the approach)
        elif phase is P.LANDING and tuned == "tower" and own.on_ground and own.gs_kt <= EXIT_CALL_KT \
                and "landing" in st.clearances and not self._vfr_in_pattern and self.facility("ground") is not None \
                and st.pending is None \
                and once("exit_contact_ground"):
            # Slowing through 70 knots on the rollout: which way off, and ground's frequency ("turn right at Alpha 3,
            # contact ground"), while there's still runway ahead to plan the turn off (said once stopped, it came
            # with the exits behind)
            self._vacate(t, own)
        elif phase is P.TAXI_IN and tuned == "tower" and once("exit_contact_ground"):
            if self.facility("ground") is None and st.pending is None:
                self._taxi_in(t, st.comms.tuned, own)  # no ground controller here: tower gives the way in
            elif self.facility("ground") is not None:
                self._vacate(t, own)
        elif self.cfg.unscripted and not self._vfr and phase is P.CRUISE and tuned == "center" \
                and self._shortcut(own, st.comms.tuned):
            pass  # a quiet centre's "proceed direct" further down the route (atc_core/routing.py)
        else:
            out += self._ambient(own)
        return out

    def _vacate(self, t: float, own: OwnshipState) -> None:
        """Tower's last word to a landed flight: the way off the runway (the next exit ahead on the side of where it's
        parking) and ground's frequency, or just the frequency when it's off already."""
        st = self.state
        ground = self.facility("ground")
        geo = self.geometry(st.flight.destination)
        way_off = None
        # Still on it: which way off, by which taxiway. The sim's word or the runway's outline: Kennedy's scenery never
        # says "on a runway", and its tower only ever said "contact ground when clear".
        if geo is not None and (own.on_runway or self.tracker.context.on_runway):
            # The runway it's on, whichever it was cleared for: landed on Punta Cana's 09 (cleared for 08, the
            # parallel), the exits were looked for along 08 and tower said only "vacate when able".
            on = geo.runway_at(own.lat, own.lon)
            landed = (on.end_for_heading(own.hdg_true, 90) if on is not None else None) \
                or (geo.end(st.assignments.arrival_runway) if st.assignments.arrival_runway else None)
            heading = landed.heading_true if landed is not None else own.hdg_true  # (not mid-turn off it)
            # (Still rolling at 100 knots: an exit it has the room to slow down for, 800 m on)
            way_off = self._taxi_graph(geo).runway_exit(own.lat, own.lon, heading, toward=self._where_to_park(geo),
                                                        gs_kt=own.gs_kt, extra_m=EXIT_SIDE_EXTRA_M)
        if geo is not None and (crossing := self._towers_on_the_way_in(geo, own)) is not None:
            # Another of tower's runways between here and the gate (Seattle's 16C from 16R): it stays with tower, held short of
            # it and then crossed, and ground's frequency comes with the crossing. Sent to ground at once, ground sent it back.
            side = self._landed_side(geo, crossing)
            self._tower_crosses = crossing
            if way_off is not None:
                self._schedule(t, "tower.exit_hold_short", {"side": way_off[0], "exit": way_off[1].upper(), "hold_short": side},
                               st.comms.tuned)
            else:
                self._schedule(t, "tower.hold_short_runway", {"hold_short": side}, st.comms.tuned)
            return
        if way_off is not None:
            # "Welcome to Dubai" now and then, at the end of the flight: the city as its stations are named
            city = ground.station.rsplit(" ", 1)[0] if " " in ground.station else ground.station
            welcome = st.flight.destination == geo.icao and self._random().random() < WELCOME_SHARE
            self._schedule(t, "tower.exit_vacate_welcome" if welcome else "tower.exit_vacate",
                           {"side": way_off[0], "exit": way_off[1].upper(), "station": ground.station, "frequency": ground.mhz,
                            "city": city}, st.comms.tuned, handoff_to=ground)
        else:
            self._handoff(t, "tower.exit_contact_ground", st.comms.tuned, ground)

    def _towers_on_the_way_in(self, geo: AirportGeometry, own: OwnshipState) -> str | None:
        """The first runway to cross between the one landed on and the parking, when it's tower's: the landing runway's
        parallel, or one in use. None with nothing to cross first, or a quiet one ground clears across itself."""
        graph, gate = self._taxi_graph(geo), self.state.assignments.gate_index
        if gate is None:
            self._where_to_park(geo)  # (picks an airline's stand)
            gate = self.state.assignments.gate_index
        route = graph.parking_route(own.lat, own.lon, gate, heading=own.hdg_true) if gate is not None else \
            graph.parking_route(own.lat, own.lon, kind="" if self.is_airliner() else GA_PARKING, heading=own.hdg_true)
        landed = geo.end(self.state.assignments.arrival_runway) if self.state.assignments.arrival_runway else None
        on = geo.runway_at(own.lat, own.lon, 30.0)
        mine = {r.name for r in (on, landed.runway if landed is not None else None) if r is not None}
        first = next((r for r in (route.crossings if route is not None else ()) if r not in mine), None)
        if first is None:
            return None
        strip = next((r for r in geo.runways if r.name == first), None)
        parallel = landed is not None and strip is not None and any(
            abs((e.heading_true - landed.heading_true + 540) % 360 - 180) <= PARALLEL_DEG for e in strip.ends)
        return first if parallel or not self._runway_quiet(geo, first) else None

    def _landed_side(self, geo: AirportGeometry | None, runway: str) -> str:
        """The end of ``runway`` named to a flight that's landed: the one facing the way it landed (16C after 16R)."""
        landed = geo.end(self.state.assignments.arrival_runway) if geo is not None and self.state.assignments.arrival_runway else None
        strip = next((r for r in geo.runways if r.name == runway), None) if geo is not None else None
        if landed is None or strip is None:
            return runway.split("/")[0]
        return min(strip.ends, key=lambda e: abs((e.heading_true - landed.heading_true + 540) % 360 - 180)).ident

    def _cabin_incident(self, ev: CabinIncident) -> list[BusEvent]:
        """The captain's decision on a problem in the cabin, where ATC comes into it: the help asked for, a diversion, an
        emergency declared."""
        st, own, facility = self.state, self.state.aircraft, self.state.comms.tuned
        if ev.stage != "decided" or ev.decision == "continue" or own is None or facility is None \
                or facility.controller in ("atis", "ramp"):
            return []
        what, help_is = INCIDENTS.get(ev.kind, ("a problem in the cabin", "assistance"))
        if ev.decision == "assist":
            where = "at the gate" if own.on_ground else "on arrival"
            words = f"{help_is} will meet you {where}, advise if you need priority"
            self._schedule(ev.t, "common.cabin_assist", {"message": Phrase(words, words)}, facility, delay=False, expects_readback=False)
        elif ev.decision == "divert" and not own.on_ground:
            self._divert(Interpretation(kind="request", intent="request_diversion", text=f"request diversion, {what}"), facility, ev.t, own)
        elif ev.decision == "escalate":
            return self._emergency(Interpretation(kind="request", intent="emergency", text=f"pan pan, {what}"), facility, ev.t)
        return []

    def _cross(self, t: float, own: OwnshipState, crossing: str, side: str) -> None:
        """Across a runway on the taxi: straight away, or with landing traffic close in, behind it (ICAO) or held short
        till it's by (the FAA); a few miles out, "expedite"."""
        from localtc.atc_core.conditions import Condition

        st = self.state
        if self.conditions.active("cross_after", crossing) is not None:
            return  # held short for the landing traffic already: cleared once it's by
        geo = self.tracker.context.airport
        tower = self.facility("tower")
        if geo is not None and tower is not None and st.comms.tuned is not None and st.comms.tuned.controller == "ground" \
                and channel_khz(tower.mhz) != channel_khz(st.comms.tuned.mhz) and self._tower_crosses != crossing \
                and self._towers_to_cross(geo, crossing):
            # In use, with an aircraft on it, at its line or on its final: tower's runway, and tower's to cross ("with
            # another plane taking off should send me to tower"). Back to ground on the other side.
            self._tower_crosses = crossing
            self._schedule(t, "ground.hold_short_landing", {
                "hold_short": side, "message": self.library.say("cross_tower", station=tower.station, frequency=tower.mhz),
                "station": tower.station, "frequency": tower.mhz}, st.comms.tuned, delay=False, handoff_to=tower)
            return
        icao = st.flight.origin if not self._landed else st.flight.destination
        if (rolling := self._rolling_toward(icao, crossing, own)) is not None:
            self._hold_for(t, crossing, side, rolling, "runway_traffic")
            return
        arrival = self._arrival_on(icao, crossing, EXPEDITE_NM) if self.cfg.unscripted else None
        if arrival is not None and arrival[0] <= CROSS_HOLD_NM:
            miles, target = arrival
            behind = self._described(target)
            if self.region.icao:
                self._crossed.add(crossing)
                self._crossing = crossing
                self.conditions.add(Condition("cross_behind", t, "ground.cross_behind", target.object_id, behind.display,
                                              crossing, until_t=t + 300))
                self._schedule(t, "ground.cross_behind", {"runway": side, "message": behind}, st.comms.tuned, delay=False)
            else:
                self._hold_for(t, crossing, side, target, "landing_traffic")
            return
        self._crossed.add(crossing)
        self._crossing = crossing
        if arrival is not None:
            miles, target = arrival
            n = max(1, round(miles))
            self.conditions.add(Condition("expedite", t, "ground.cross_expedite", target.object_id, runway=crossing,
                                          until_t=t + 180))
            self._schedule(t, "ground.cross_expedite", {"runway": side, "message": self.library.say(
                "traffic_final", distance=n)}, st.comms.tuned, delay=False)
            return
        self._schedule(t, "ground.cross_runway", {"runway": side}, st.comms.tuned, delay=False)

    def _hold_for(self, t: float, runway: str, side: str, target: TrafficTarget, why: str) -> None:
        """Held short of a runway to cross for the traffic on it (or landing on it), and cleared across once it's by."""
        from localtc.atc_core.conditions import Condition

        self._crossed.discard(runway)
        if self._crossing == runway:
            self._crossing = None
        self.conditions.add(Condition("cross_after", t, "ground.hold_short_landing", target.object_id,
                                      self._described(target).display, runway, until_t=t + 600, value=side))
        self._schedule(t, "ground.hold_short_landing", {"hold_short": side, "message": self.library.say(why)},
                       self.state.comms.tuned, delay=False)

    def _crossing_taken_back(self, own: OwnshipState) -> bool:
        """Cleared across a runway (some minutes ago, in the taxi clearance itself, or just now) and not on it yet, with
        somebody rolling on it or on short final by the time they're at its line: held short of it after all."""
        hold, ctx, tuned = self.tracker.context.hold_short, self.tracker.context, self.state.comms.tuned
        if tuned is None or tuned.controller not in ("ground", "tower") or not own.on_ground or own.on_runway or ctx.on_runway \
                or ctx.airport is None or hold is None or ctx.hold_short_distance_m is None:
            return False
        runway = hold.runway.name
        if runway not in self._crossed or runway not in self._crossings or self.conditions.active("cross_after", runway) is not None \
                or self.conditions.active("cross_behind", runway) is not None \
                or not CROSS_TAKE_BACK_M[0] <= ctx.hold_short_distance_m <= CROSS_TAKE_BACK_M[1] \
                or runway in self._crossed_over:
            return False
        icao = ctx.airport.icao
        target, why = self._rolling_toward(icao, runway, own), "runway_traffic"
        if target is None and (arrival := self._arrival_on(icao, runway, CROSS_SHORT_FINAL_NM)) is not None:
            target, why = arrival[1], "landing_traffic"
        if target is None:
            return False
        self._hold_for(own.t, runway, hold.end.ident, target, why)
        return True

    def crossing_now(self) -> tuple[str, str] | None:
        """The runway the pilot is cleared across and right at: (airport, one of its ends). LocalTC's own traffic treats it
        as theirs: nobody is cleared to take off on it, or to land close in."""
        ctx, own = self.tracker.context, self.state.aircraft
        hold = ctx.hold_short
        if self._crossing is None or own is None or not own.on_ground or ctx.airport is None or hold is None \
                or hold.runway.name != self._crossing or (ctx.hold_short_distance_m or 1e9) > CROSSING_CLEARANCE_M:
            return None
        return ctx.airport.icao, hold.end.ident

    def _holding(self) -> bool:
        return self.hold is not None and self.hold.state in ("cleared", "entering", "holding")

    def _low_altitude(self, own: OwnshipState) -> bool:
        """Kept by ATC's own altitude under the minimum altitude where it is, off the final approach: a climb out of
        it. Only where the terrain is known; once in two minutes. (No "low altitude alert" is said any more.)"""
        st, ctx, t = self.state, self.tracker.context, own.t
        tuned = st.comms.tuned
        if not self.terrain or tuned is None or tuned.controller not in ("departure", "approach", "center", "tower") \
                or own.on_ground or own.alt_agl_ft < 300 or t - self._low_altitude_t < LOW_ALTITUDE_EVERY_S:
            return False
        if st.phase is None or P(st.phase) in (P.TAKEOFF, P.LANDING) or self._going_around:
            return False
        if ctx.final is not None and ctx.final.distance_nm <= LOW_ALTITUDE_FINAL_NM:
            return False  # on the final approach: the procedure's own clearance from the ground
        if "approach" in st.clearances and "VISUAL" in (st.assignments.approach or "").upper():
            return False  # cleared for a visual: the pilot's own clearance from the ground (Las Vegas warned, at 7,000)
        if self._vfr:
            return False  # a minimum vectoring altitude is IFR's: VFR keeps clear of the ground by sight (Pueblo, 450 ft up)
        assigned = st.assignments.altitude_ft
        geo = self.geometry(st.flight.destination)
        airport_nm = geo.distance_nm(own.lat, own.lon) if geo is not None else None
        if "approach" in st.clearances and airport_nm is not None and airport_nm <= LOW_ALTITUDE_FIELD_NM:
            return False  # cleared for the approach and nearly there, turning onto the final (Manchester's 05R, 1.5 miles out)
        origin = self.geometry(st.flight.origin)
        if P(st.phase) is P.DEPARTURE and own.vs_fpm > 0 and origin is not None \
                and origin.distance_nm(own.lat, own.lon) <= LOW_ALTITUDE_FIELD_NM:
            return False  # climbing out of the field it just left
        minimum = self.terrain.mva_ft(own.lat, own.lon, airport_nm)
        if assigned is not None and own.alt_indicated_ft >= assigned - LOW_ALTITUDE_MARGIN_FT:
            # Where ATC put it: ATC's own altitude isn't the pilot's to be warned about. Under the minimum, ATC's to put
            # right: a climb out of it (once in a while, as the alert is).
            if minimum is not None and assigned < minimum and tuned.controller != "tower" \
                    and self._terrain_climb(own, tuned, minimum):
                self._low_altitude_t = t
                return True
            return False
        # The pilot's own altitude under it: no "low altitude alert ... the minimum altitude in your area is" (taken
        # out at the pilot's word; the map still shows the minimums).
        return False

    def _terrain_floor(self, own: OwnshipState, heading_true: float | None = None,
                       miles: float = TERRAIN_AHEAD_NM) -> int | None:
        """The lowest altitude ATC may give here: the minimum vectoring altitude, along the heading for ``miles``
        when there's one; None where the terrain isn't known."""
        if not self.terrain:
            return None
        if heading_true is None:
            geo = self.geometry(self.state.flight.destination)
            floor = self.terrain.mva_ft(own.lat, own.lon, geo.distance_nm(own.lat, own.lon) if geo is not None else None)
        else:
            floor = self.terrain.corridor_ft(own.lat, own.lon, heading_true, miles)
        # In whole five hundreds, up: "descend and maintain 3,100" isn't an altitude a controller gives
        return int(math.ceil(floor / 500.0) * 500) if floor is not None else None

    def _pattern_floor(self, own: OwnshipState, plan: dict[str, Any]) -> int | None:
        """The lowest altitude for the vectors still to come (the downwind, the base, the turn onto the final), each
        checked as it will be when it's given: what a descent on the way there stops at. Down with only the ground under
        the heading of the moment in mind, a flight was at 4,000 on the downwind and had to climb to 6,000 for the base."""
        geo = self.geometry(self.state.flight.destination)
        end = geo.end(plan["final"]) if geo is not None else None
        leg = self._vector(own, plan["final"]) if self.terrain and end is not None else None
        if leg is None:
            return None
        floors = [self.terrain.corridor_ft(lat, lon, heading, TERRAIN_AHEAD_NM) for lat, lon, heading in
                  vectors.turns_ahead(geo, end, own.lat, own.lon, leg, slow=own.gs_kt < vectors.SLOW_KT)]
        highest = max((f for f in floors if f is not None), default=None)
        return int(math.ceil(highest / 500.0) * 500) if highest is not None else None

    # --- LocalTC's traffic (localtc.traffic) ----------------------------------------------------------------------

    def gate_given(self) -> str | None:
        """The gate ground has given the pilot, or None. The engine picks the stand earlier for itself (the runway
        exit on its side), and the app showed it as the pilot's before it was asked for."""
        st = self.state
        if self._gate_asked or any(iid.startswith("ground.taxi_to_gate") or iid == "ground.taxi_cancelled_ready"
                                   for iid in st.issued):
            return st.assignments.gate
        return None

    def assigned_gate_position(self) -> tuple[float, float] | None:
        """Where the gate ground gave this flight is (the traffic keeps it clear), or None."""
        a, dest = self.state.assignments, self.state.flight.destination
        geo = self.geometry(dest)
        if a.gate_index is None or geo is None:
            return None
        gate = next((g for g in stands.gates(geo, self._real_gates(geo.icao)) if g.index == a.gate_index), None)
        return (gate.spot.lat, gate.spot.lon) if gate is not None else None

    def traffic_heard(self, kind: str, icao: str) -> bool:
        """Whether a call of ``kind`` to one of the real flights at ``icao`` would be heard: the pilot on that controller."""
        facility, want = self.state.comms.tuned, TRAFFIC_CALLS.get(kind)
        return facility is not None and want is not None and facility.controller == want \
            and (facility.airport or "").upper() == icao.upper()

    def traffic_call(self, ident: str, kind: str, icao: str, runway: str, t: float, *, lat: float | None = None,
                     lon: float | None = None, destination: str = "", stand: int | None = None) -> list[BusEvent]:
        """A controller telling one of the real flights (LocalTC's traffic) what it's about to do, and its readback:
        delivery its "clearance"; ground its "pushback", "taxi_out" and "taxi_in" (a route from ``lat, lon``); tower
        its "lineup", "takeoff" and "land", and "go_around" or "hold_short" because of this one. Heard only on that
        airport's controller of that kind, when it's the frequency tuned and nothing else is being said."""
        with self._in_english():
            return self._traffic_call(ident, kind, icao, runway, t, lat=lat, lon=lon, destination=destination, stand=stand)

    def _traffic_call(self, ident: str, kind: str, icao: str, runway: str, t: float, *, lat: float | None = None,
                      lon: float | None = None, destination: str = "", stand: int | None = None) -> list[BusEvent]:
        facility = self.state.comms.tuned
        want = TRAFFIC_CALLS.get(kind)
        urgent = kind in URGENT_TRAFFIC_CALLS
        if self.tracker.paused or self._transmitting(t) or (t < self._radio_busy_until and not urgent):
            return []  # the sim paused (the world stands still), the pilot talking, or the radio busy: not now
        pending = self.state.pending
        if pending is not None and not urgent and t - pending.issued_t < OWED_READBACK_S:
            return []  # the pilot owes a readback: ATC waits for it (tower cleared another for takeoff over it)
        last_pilot = self.state.comms.last_pilot_t if self.state.comms.last_pilot_t is not None else -math.inf
        if not urgent and (self._scheduled or any(e.t > t for e in self._later) or t - last_pilot < CHATTER_QUIET_S):
            # Answering the pilot (a model's answer takes its time: "request taxi" heard, then another flight's taxi
            # given before it), or another exchange still going: not now.
            return []
        if facility is None or want is None or facility.controller != want \
                or (facility.airport or "").upper() != icao.upper():
            return []
        if kind == "clearance" and any(s.instruction_id.startswith("clearance.ifr") for s in self._scheduled):
            return []  # the pilot's clearance is being got: the other flight waits its turn behind it
        vehicle = ident.startswith("VEH:")
        callsign = _vehicle_callsign(ident) if vehicle else Callsign.named(ident)
        if not callsign.ident:
            return []
        if callsign.is_airline and (target := next((x for x in self._traffic.values()
                                                    if x.atc_id.strip().upper() == callsign.ident), None)) is not None:
            wake = self._wake_of(target)  # a heavy of LocalTC's, called one ("Emirates 213 heavy")
            weight = "super" if wake == "J" and not self.region.icao else "heavy" if wake in ("H", "J") else ""
            callsign = replace(callsign, weight=weight)
        geo = self.geometry(icao)
        elev = geo.airport.elev_ft if geo is not None else 0.0
        own = self.state.aircraft
        rng = random.Random(zlib.crc32(f"{ident}{kind}".encode()))
        found = self._traffic_slots(kind, icao, geo, runway, lat, lon, destination, elev, own, rng, stand)
        if found is None:
            return []
        iid, slots = found
        slots = {**slots, "callsign": callsign}
        shown = callsign.telephony + " " + callsign.flight_number if callsign.is_airline else callsign.ident
        shown = f"{shown} {callsign.weight}" if callsign.weight else shown
        atc = self.library.render(iid, slots, rng=random.Random(zlib.crc32(f"{ident}{kind}".encode())))
        if kind == "takeoff" and geo is not None and (end := geo.end(runway)) is not None \
                and (coming := self._arrival_on(icao, end.runway.name, NO_DELAY_FROM_NM)) is not None and coming[0] > 1.0:
            # As the pilot gets it with one on the final: "cleared for takeoff runway 27R, no delay"
            words = self.library.say("no_delay_note")
            atc = replace(atc, text=f"{atc.text.rstrip('.')}, {words.display}.", spoken=f"{atc.spoken.rstrip('.')}, {words.spoken}.")
        at = max(t, self._radio_busy_until) if not urgent else t
        out: list[BusEvent] = []
        last_atc = self.state.comms.last_atc_t if self.state.comms.last_atc_t is not None else -math.inf
        cut = False
        if urgent:
            # Another flight's readback still to come goes unsaid: the go-around answers, nobody in between (Air Canada
            # read its handoff back between Tomjet's "go around" and Tomjet's answer).
            atc_left = {e.ident for e in self._later if e.speaker == "atc"}
            kept = [e for e in self._later if not (e.speaker == "pilot" and e.ident != callsign.ident
                                                   and e.frequency_mhz == facility.mhz and e.ident not in atc_left)]
            cut, self._later = len(kept) < len(self._later), kept
        if urgent and (pending is not None or t - last_atc < BREAK_S or cut):
            # Straight after ATC's words to the pilot (or another flight's): "break break", the urgent call at once, and
            # the readback of what went before not waited for (a go-around can't wait for it).
            atc = replace(atc, text=f"Break, break. {atc.text}", spoken=f"Break, break. {atc.spoken}")
            if pending is not None:
                self.state.pending = None
                self._nudged.add(pending.instruction_id)
                self._repeated.add(pending.instruction_id)
        if (first := self._traffic_request(kind, facility, callsign, shown, {"runway": runway, **slots}, rng)) is not None:
            text, spoken = first  # they call first: "O'Hare Ground, United 1921, request pushback"
            out.append(RadioChatter(t=round(at, 1), station=facility.station, frequency_mhz=facility.mhz, speaker="pilot",
                                    callsign=shown, text=text, spoken=spoken, controller=facility.controller,
                                    locale=self._locale(facility) if vehicle else
                                    self._voice_locale(facility, "pilot", callsign.ident), ident=callsign.ident))
            at += self._speech_s(spoken) + CHATTER_TURN_S
            if kind == "clearance":
                # As the pilot's own goes: "stand by for your clearance", then the clearance a little later
                wait = self.library.render("clearance.standby", {"callsign": callsign}, rng=rng)
                out.append(RadioChatter(t=round(at, 1), station=facility.station, frequency_mhz=facility.mhz,
                                        speaker="atc", callsign=shown, text=wait.text, spoken=wait.spoken,
                                        controller=facility.controller, locale=self._locale(facility),
                                        ident=callsign.ident))
                at += self._speech_s(wait.spoken) + CHATTER_TURN_S + rng.uniform(*CLEARANCE_STANDBY_S)
        out.append(RadioChatter(t=round(at, 1), station=facility.station, frequency_mhz=facility.mhz,
                                speaker="atc", callsign=shown, text=atc.text, spoken=atc.spoken,
                                controller=facility.controller, locale=self._locale(facility),
                                ident=callsign.ident))
        at += self._speech_s(atc.spoken) + CHATTER_TURN_S
        self._words_end[callsign.ident] = at  # (its clearance said by then: it moves after that, ``words_end``)
        if iid == "ground.pushback":  # the template has no readback: crews say it anyway
            spoken = f"Push and start, tail {slots['turn']}, {speech.callsign(callsign)}"
            out.append(RadioChatter(t=round(at, 1), station=facility.station, frequency_mhz=facility.mhz, speaker="pilot",
                                    callsign=shown, text=f"Push and start, tail {slots['turn']}, {shown}", spoken=spoken,
                                    controller=facility.controller, locale=self._locale(facility)))
            at += self._speech_s(spoken) + CHATTER_TURN_S
        elif self.library.get(iid).pilot_readback:
            spoken = _read_back_as_said(self.library.pilot_readback(iid, slots), atc.text)
            # Shown in figures, as everything else on the radio is ("runway 14R", not "one four right")
            text = _read_back_as_said(self.library.pilot_readback_written(iid, slots), atc.text)
            out.append(RadioChatter(t=round(at, 1), station=facility.station, frequency_mhz=facility.mhz, speaker="pilot",
                                    callsign=shown, text=text[:1].upper() + text[1:], spoken=spoken,
                                    controller=facility.controller,
                                    locale=self._locale(facility) if vehicle else
                                    self._voice_locale(facility, "pilot", callsign.ident), ident=callsign.ident))
            at += self._speech_s(spoken) + CHATTER_TURN_S
            if kind == "clearance":
                # ... and delivery's "readback correct", sending it on to ground, as the pilot's own gets it
                ground = next((f for f in self.facilities if f.controller == "ground" and f.airport == facility.airport
                               and f.mhz != facility.mhz), None)
                done = self.library.render(
                    "clearance.readback_correct_ground" if ground is not None else "common.readback_correct",
                    {"callsign": callsign, **({"station": ground.station, "frequency": ground.mhz} if ground else {})},
                    rng=rng)
                out.append(RadioChatter(t=round(at, 1), station=facility.station, frequency_mhz=facility.mhz,
                                        speaker="atc", callsign=shown, text=done.text, spoken=done.spoken,
                                        controller=facility.controller, locale=self._locale(facility),
                                        ident=callsign.ident))
                at += self._speech_s(done.spoken) + CHATTER_TURN_S
        self._radio_busy_until = max(self._radio_busy_until, at)
        if kind == "clearance":
            self._delivery.setdefault(icao.upper(), []).append(at)
        return self._paced(out)

    def words_end(self, ident: str, t: float) -> float:
        """When the controller's last words to one of the other flights will have been heard (0: none lately). The calls go
        out a line at a time, the flight's own request first: counted from that alone, a Speedbird rolled onto Heathrow's
        27R five seconds before "cleared for takeoff" ("he was moving before the clearance")."""
        if any(e.ident == ident and e.speaker == "atc" for e in self._later):
            return max(t + 3.0, self._words_end.get(ident, 0.0))
        return self._words_end.get(ident, 0.0)

    def _way_off(self, geo: AirportGeometry, runway: str, lat: float, lon: float) -> tuple[str, str] | None:
        """(side, taxiway) off ``runway`` at ``lat, lon``, the first of an aircraft's way in clear of it; None: not named."""
        end = geo.end(runway)
        name = self._taxi_graph(geo).taxiway_at(lat, lon)
        if end is None or not name:
            return None
        x, y = geo.xy(lat, lon)
        h = math.radians(end.heading_true)
        right = (x - end.threshold[0]) * math.cos(h) - (y - end.threshold[1]) * math.sin(h)
        return ("right" if right > 0 else "left"), name

    def _traffic_request(self, kind: str, facility: Facility, callsign: Callsign, shown: str, slots: dict[str, Any],
                         rng: random.Random) -> tuple[str, str] | None:
        """What another flight says first, when it's its call to make (most of the time), or None: the controller's."""
        if kind not in ("clearance", "pushback", "taxi_out", "taxi_in", "takeoff", "land", "vehicle_cross", "vehicle_hold",
                        "vehicle_vacated"):
            return None
        if kind in ("takeoff", "land") and rng.random() >= PILOT_FIRST:
            return None  # tower calls them now and then; a clearance, a push and a taxi are always asked for first
            # ("why didn't Ibiza Air ask for clearance before ground randomly assigned them?")
        said = speech.callsign(callsign)
        runway = str(slots.get("runway") or "")
        to = slots.get("destination") or "destination"
        info = self.current_atis(facility.airport, "departure")  # (told the first controller it calls: delivery)
        letter = (f", information {info.letter}", f", information {speech.letter(info.letter)}") if info is not None else ("", "")
        words = {
            "clearance": (f"IFR to {to}{letter[0]}, request clearance", f"IFR to {to}{letter[1]}, request clearance"),
            "pushback": ("request pushback",) * 2,
            "taxi_out": ("ready to taxi",) * 2,
            "taxi_in": ("clear of the runway, taxi to the gate",) * 2,
            "takeoff": (f"holding short runway {runway}, ready for departure",
                        f"holding short runway {speech.runway(runway)}, ready for departure"),
            "land": (f"final runway {runway}", f"final runway {speech.runway(runway)}"),
            "vehicle_cross": (f"request to cross runway {runway}", f"request to cross runway {speech.runway(runway)}"),
            "vehicle_hold": (f"request to cross runway {runway}", f"request to cross runway {speech.runway(runway)}"),
            "vehicle_vacated": (f"runway {runway} vacated", f"runway {speech.runway(runway)} vacated"),
        }[kind]
        if kind in ("takeoff", "land") and not runway:
            return None
        return f"{facility.station}, {shown}, {words[0]}.", f"{facility.station}, {said}, {words[1]}."

    def _traffic_slots(self, kind: str, icao: str, geo: AirportGeometry | None, runway: str, lat: float | None,
                       lon: float | None, destination: str, elev: float, own: OwnshipState | None,
                       rng: random.Random, stand: int | None = None) -> tuple[str, dict[str, Any]] | None:
        """The template and its values for a call to one of the real flights, or None when it can't be said (no
        route on the taxiways from where it is, no runway)."""
        if kind == "go_around":
            return "tower.go_around_traffic", {"altitude": int(round((elev + 3000) / 100) * 100)}
        if kind == "vehicle_cross":
            return ("ground.cross_runway", {"runway": runway}) if runway else None
        if kind == "vehicle_hold":  # why: in ``destination`` ("traffic landing")
            words = destination or "traffic on the runway"
            return ("tower.hold_short_traffic", {"hold_short": runway, "message": Phrase(words, words)}) if runway else None
        if kind == "vehicle_vacated":
            return "common.roger", {}
        if kind == "give_way":
            return "ground.traffic_give_way", {}
        if kind == "hold_short":
            # For the runway this flight has: landing on it, or taking off from it.
            landing = own is not None and not own.on_ground
            words = "traffic landing" if landing else "traffic departing"
            return "tower.hold_short_traffic", {"hold_short": runway, "message": Phrase(words, words)}
        if kind in ("takeoff", "lineup"):
            return ("tower.takeoff" if kind == "takeoff" else "tower.luaw"), {"runway": runway}
        if kind == "cross":  # a runway on its way out: "cross runway 09"
            return ("ground.cross_runway", {"runway": runway}) if runway else None
        if kind == "land":
            return ("tower.land", {"runway": runway, "wind": self._field_wind(own, icao)}) if own is not None else None
        if kind == "pushback":
            return "ground.pushback", {"turn": rng.choice(("left", "right"))}
        if kind == "handoff_tower":  # nearing its runway: over to the tower, as the pilot's own is sent
            to = next((f for f in self.facilities if f.controller == "tower" and (f.airport or "").upper() == icao.upper()), None)
            return ("ground.handoff_tower", {"station": to.station, "frequency": to.mhz}) if to is not None else None
        if kind in ("vacate", "handoff_departure"):
            # The flow the pilot gets: off the runway, "contact ground"; airborne, "contact departure".
            want = "ground" if kind == "vacate" else "departure"
            to = next((f for f in self.facilities if f.controller == want and (f.airport or "").upper() == icao.upper()), None)
            if to is None and kind == "handoff_departure":
                to = next((f for f in self.facilities if f.controller == "approach" and (f.airport or "").upper() == icao.upper()),
                          None) or self._center()
            if to is None:
                return None
            slots = {"station": to.station, "frequency": to.mhz}
            if kind == "vacate" and geo is not None and lat is not None and lon is not None \
                    and (way := self._way_off(geo, runway, lat, lon)) is not None:
                # By name, as the pilot's own is ("vacate left onto K8"): the taxiway it's turning off onto
                return "tower.exit_vacate", {**slots, "side": way[0], "exit": way[1].upper()}
            return "tower.exit_contact_ground" if kind == "vacate" else "tower.handoff_departure", slots
        if geo is None:
            return None
        if kind in ("taxi_out", "taxi_in") and lat is not None and lon is not None:
            graph = self._taxi_graph(geo)
            if kind == "taxi_in":
                gate = next((g for g in stands.gates(geo, self._real_gates(geo.icao)) if g.index == stand), None) \
                    if stand is not None else None
                if gate is not None and (way := graph.parking_route(lat, lon, gate.index)) is not None and way.taxiways:
                    return "ground.taxi_to_gate", {"gate": gate.display, "taxi_route": way.taxiways}  # (its stand by name)
                route = graph.parking_route(lat, lon)
                return ("ground.taxi_in", {"taxi_route": route.taxiways}) if route and route.taxiways else None
            end = geo.end(runway) if runway else self._runway_end(icao, own)
            route = graph.departure_route(lat, lon, end) if end is not None else None
            if route is None or not route.taxiways:
                return None
            return "ground.taxi_out", {"runway": end.ident, "taxi_route": route.taxiways}
        if kind == "clearance" and destination:
            # As the pilot's own is given: the airport's first altitude for a jet, the runway to expect, the "expect"
            # minutes where they're said, and a code that's a code.
            departure = next((f for f in self.facilities if f.controller == "departure" and f.airport == icao), None) \
                or self._center()
            cruise = rng.choice((33000, 35000, 37000, 39000))
            ident = str(rng.random())
            slots = {"destination": destination, "altitude": self._initial_for(icao, runway, ident, prop=False),
                     "cruise": cruise, "minutes": self._minutes_to_cruise(cruise) if not self.region.icao else 10,
                     "frequency": departure.mhz, "squawk": "".join(rng.choice("01234567") for _ in range(4))}
            if runway:
                slots["runway_note"] = self.library.say("expect_runway_note", runway=runway)
            return "clearance.ifr", slots
        return None

    def _ambient(self, own: OwnshipState) -> list[BusEvent]:
        """The rest of the frequency (atc_core/chatter.py), on COM1 and on COM2 when it's being listened to."""
        with self._in_english():
            out = self._ambient_com1(own)
            return out or self._ambient_com2(own)

    def _ambient_com2(self, own: OwnshipState) -> list[BusEvent]:
        """COM2 monitored (its receive switch on), on another controller's frequency: that one's traffic now and then too,
        quieter than COM1's (each gap half again as long). Never clearance's or the ramp's."""
        st, t = self.state, own.t
        if not self.cfg.chatter or not own.com2_rx or self._chatter is None or st.pending is not None:
            return []
        com1 = st.comms.tuned
        facility = next((f for f in self.facilities if f.matches(own.com2_mhz)), None)
        if facility is None or facility.controller not in chatter.GAP_S or (com1 is not None and facility.station == com1.station):
            self._chatter2 = None
            return []
        if self._chatter2 is None or self._chatter2[0] != facility.station:
            self._chatter2 = (facility.station, t + self._chatter.gap(facility.controller))
            return []
        last_pilot = st.comms.last_pilot_t if st.comms.last_pilot_t is not None else -math.inf
        last_atc = st.comms.last_atc_t if st.comms.last_atc_t is not None else -math.inf
        if t < self._chatter2[1] or t - last_pilot < CHATTER_QUIET_S or t - last_atc < CHATTER_QUIET_S \
                or self._scheduled or self._later or self._transmitting(t) or t < self._radio_busy_until:
            return []
        if (heard := self._reach(facility, own)) is not None and not heard.in_range:
            return []
        self._chatter2 = (facility.station, t + self._chatter.gap(facility.controller) * 1.5)
        try:
            lines = self._chatter.exchange(self._scene(facility, own))
        except Exception:
            logging.getLogger(__name__).exception("Chatter failed on %s", facility.station)
            return []
        out: list[BusEvent] = []
        at = t
        for line in lines:
            out.append(RadioChatter(t=round(at, 1), station=facility.station, frequency_mhz=facility.mhz, speaker=line.speaker,
                                    callsign=line.callsign, text=line.text, spoken=line.spoken, controller=facility.controller,
                                    locale=self._voice_locale(facility, line.speaker, line.ident), ident=line.ident, radio=2))
            at += self._speech_s(line.spoken) + CHATTER_TURN_S
        self._radio_busy_until = max(self._radio_busy_until, at)
        return self._paced(out)

    def _ambient_com1(self, own: OwnshipState) -> list[BusEvent]:
        """The rest of the frequency (atc_core/chatter.py): now and then, when it's quiet, the controller and
        some other flight. Never while the pilot owes a readback, has just spoken or is about to be answered."""
        st, t = self.state, own.t
        facility = st.comms.tuned
        if not self.cfg.chatter or facility is None or facility.controller not in chatter.GAP_S or st.pending is not None:
            return []
        if self._chatter is None:
            self._chatter = chatter.Chatter(self.library, chatter.seed_for(self._callsign().ident, self.cfg.seed))
        if self._chatter_due is None or self._chatter_station != facility.station:
            # Tuned in: a little while before the first, then each controller's own pace.
            self._chatter_station = facility.station
            self._chatter_due = t + self._chatter.gap(facility.controller) * 0.5
            return []
        last_pilot = st.comms.last_pilot_t if st.comms.last_pilot_t is not None else -math.inf
        last_atc = st.comms.last_atc_t if st.comms.last_atc_t is not None else -math.inf
        if self.voices_behind() > VOICES_BEHIND_S:
            return []  # the voices can't keep up (the sim has the processor): the others wait, not the pilot's own calls
        if t < self._chatter_due or t - last_pilot < CHATTER_QUIET_S or t - last_atc < CHATTER_QUIET_S \
                or self._scheduled or self._later or self._transmitting(t) or t < self._radio_busy_until:
            return []
        if (heard := self._reach(facility, own)) is not None and not heard.in_range:
            return []
        self._chatter_due = t + self._chatter.gap(facility.controller) * self._chatter_pace(facility, own)
        try:
            scene = self._scene(facility, own)
            lines = self._chatter.exchange(scene)
            if not lines:
                self._chatter_due = t + CHATTER_RETRY_S  # nobody to talk to just now: soon again, not a whole gap on
            first = self._chatter.last
            if first is not None:
                key = (first.callsign.ident, facility.station)
                self._chatter_used[key] = (self._chatter_used.get(key, (0, 0.0))[0] + 1, t)
            if lines and lines[0].speaker == "atc" and self._workload(facility, t) == "busy" \
                    and self._chatter.rng.random() < BREAK_CHAIN_SHARE:
                lines = self._break_break(scene, lines, first)
        except Exception:  # another crew's call that can't be said never stops ATC (15 times over the Atlantic)
            logging.getLogger(__name__).exception("Chatter failed on %s", facility.station)
            return []
        out: list[BusEvent] = []
        at = t
        for line in lines:
            self._said_on.append((at, facility.station))
            out.append(RadioChatter(t=round(at, 1), station=facility.station, frequency_mhz=facility.mhz, speaker=line.speaker,
                                    callsign=line.callsign, text=line.text, spoken=line.spoken, controller=facility.controller,
                                    locale=self._voice_locale(facility, line.speaker, line.ident), ident=line.ident))
            at += self._speech_s(line.spoken) + CHATTER_TURN_S
        self._radio_busy_until = max(self._radio_busy_until, at)  # ATC doesn't talk over its own other traffic
        return self._paced(out)

    def _chatter_pace(self, facility: Facility, own: OwnshipState) -> float:
        """How much sooner the next of the others is heard: by the traffic about (the controller's own airport's, or
        around a centre), at most ``CHATTER_BUSIEST`` the usual gap. Dubai's approach, twenty arrivals in, was heard six
        times in forty minutes ("sounds wayyyyy too quiet for the amount of folks here")."""
        geo = self.geometry(facility.airport) if facility.airport else None
        if geo is not None:
            near = sum(1 for x in self._traffic.values()
                       if geo.distance_nm(x.lat, x.lon) <= CHATTER_BUSY_NM and (not x.on_ground or x.gs_kt > 3))
        else:
            near = sum(1 for x in self._traffic.values() if _distance_nm(own.lat, own.lon, x.lat, x.lon) <= 60 and not x.on_ground)
        return max(CHATTER_BUSIEST, min(1.0, CHATTER_QUIET_TRAFFIC / max(near, 1)))

    def _break_break(self, scene: "chatter.Scene", lines: list, first) -> list:
        """A busy controller's two calls back to back: one flight's instruction, "break, break", the next one's at once,
        and only the second read back: the break is the first one's readback not waited for. On a busy frequency the
        pilots never heard it ("I've never once heard a break break"); and BBA 35 reading its handoff back after Air
        Canada's climb, as if nothing had been broken, sounded wrong."""
        said = {first.callsign.ident} if first is not None else set()
        calls, tail = [lines[0]], []
        for n in range(BREAK_CHAIN_MAX):
            others = [o for o in scene.others if o.callsign.ident not in said]
            more = self._chatter.exchange(replace(scene, others=others)) if others else []
            if not more or more[0].speaker != "atc":
                break
            if self._chatter.last is not None:
                said.add(self._chatter.last.callsign.ident)
                key = (self._chatter.last.callsign.ident, scene.station)
                self._chatter_used[key] = (self._chatter_used.get(key, (0, 0.0))[0] + 1, self.state.aircraft.t)
            calls.append(replace(more[0], text=f"Break, break. {more[0].text}", spoken=f"Break, break. {more[0].spoken}"))
            tail = more[1:]
            if random.Random(zlib.crc32(f"{calls[-1].callsign}{n}".encode())).random() >= BREAK_CHAIN_MORE:
                break  # (three or four at once only now and then)
        return [*calls, *tail] if len(calls) > 1 else lines

    def _route_from(self, geo: AirportGeometry | None, target: TrafficTarget, runway: str) -> tuple[str, ...]:
        """Another aircraft's taxi route to its runway from where it actually is (VATSIM's, IVAO's or the sim's own):
        ground tells it the taxiways it'll take, not a route from another gate. Empty: none found."""
        end = geo.end(runway) if geo is not None and runway else None
        if end is None:
            return ()
        key = (target.object_id, round(target.lat, 4), round(target.lon, 4), runway)
        if key not in self._routes_from:
            if len(self._routes_from) > ROUTES_FROM_KEPT:
                self._routes_from.clear()  # (taxiing aircraft move on: the old ones are no use)
            route = self._taxi_graph(geo).departure_route(target.lat, target.lon, end)
            self._routes_from[key] = route.taxiways if route is not None and route.taxiways else ()
        return self._routes_from[key]

    def _stand_of(self, geo: AirportGeometry, flight: TrafficFlight | None) -> tuple[str, tuple[str, ...]] | None:
        """The stand the sim's AI is taxiing in to, as ATC names it ("Gate 22E": the real gate's name where there's
        one), and its way there from where it is (empty: none found). None: no stand, or none of the airport's."""
        name = sim_flights.stand(flight)
        if not name or flight is None:
            return None
        key = sim_flights.stand_key(name)
        gate = next((g for g in stands.gates(geo, self._real_gates(geo.icao)) if sim_flights.stand_key(g.spot.name) == key),
                    None)
        if gate is None:
            return None
        target = self._traffic.get(flight.object_id)
        route: tuple[str, ...] = ()
        if target is not None:
            cache = (flight.object_id, round(target.lat, 4), round(target.lon, 4), f"stand{gate.index}")
            if cache not in self._routes_from:
                if len(self._routes_from) > ROUTES_FROM_KEPT:
                    self._routes_from.clear()
                found = self._taxi_graph(geo).parking_route(target.lat, target.lon, gate.index, heading=target.hdg_true)
                self._routes_from[cache] = found.taxiways if found is not None and found.taxiways else ()
            route = self._routes_from[cache]
        return gate.display, route

    def _chatter_routes(self, geo: AirportGeometry, end) -> list[tuple[str, ...]]:
        """Real taxi routes at this airport, from a few of its gates to the runway in use (the other way round
        for arrivals), worked out once: other flights taxi along the taxiways that are there."""
        key = f"{geo.icao}:{end.ident}"
        if key not in self._routes_cache:
            graph = self._taxi_graph(geo)
            spots = list(geo.airport.parking)
            random.Random(zlib.crc32(key.encode())).shuffle(spots)
            routes = []
            for spot in spots[:12]:
                route = graph.departure_route(spot.lat, spot.lon, end)
                if route is not None and route.taxiways and not route.crossings and len(route.taxiways) <= 4:
                    routes.append(route.taxiways)
                if len(routes) >= 6:
                    break
            self._routes_cache[key] = routes
        return self._routes_cache[key]

    def _scene(self, facility: Facility, own: OwnshipState) -> chatter.Scene:
        """What the controller can tell other flights: this airport's runway in use, wind and taxiways."""
        runway = wind = None
        geo = self.geometry(facility.airport)
        if geo is not None:
            end = self._runway_end(facility.airport, own)
            runway = end.ident if end is not None else None
            wind = self._field_wind(own, facility.airport)
            routes = self._chatter_routes(geo, end) if end is not None else []
        else:
            routes = []
        nxt = None
        if facility.controller in ("departure", "center"):
            nxt = self._center() if facility.controller == "departure" else None
        elif facility.controller in ("approach", "ground"):
            nxt = self.facility("tower")
        handoff = (nxt.station, nxt.mhz) if nxt is not None and nxt.station != facility.station else None
        # Approach at the flight's destination: the arrivals worked as this flight is (vectors, the approach in use).
        plan = self._arrival_plan(own) if facility.controller == "approach" and geo is not None \
            and facility.airport == self.state.flight.destination else None
        others = []
        by_runway: dict[str, list[tuple[str, ...]]] = {}
        coming: list[tuple[float, int]] = []  # every arrival's miles to fly, spoken to just now or not: the landing order
        for oid, target in self._traffic.items():
            if (callsign := self._traffic_callsign(target)) is None:
                continue
            if plan is not None and not target.on_ground and self._doing(target, geo, facility, own) in ("descending", "level"):
                there = self._other_arrival(chatter.Other(oid, callsign, "descending"), target, geo, plan, own)
                if there.track_nm is not None:
                    coming.append((there.track_nm, oid))
            times, last = self._chatter_used.get((callsign.ident, facility.station), (0, -math.inf))
            if times >= CHATTER_REUSE_MAX or own.t - last < CHATTER_REUSE_S:
                continue  # heard just now, or enough: somebody else
            if (doing := self._doing(target, geo, facility, own)) is not None:
                lined_up = ""
                # The runway the sim's AI was given: the one it's really going to (MSFS picks its traffic's runways)
                flight = self._flights.get(oid)
                given = sim_flights.runway_end(geo.ends, flight.runway) if geo is not None and flight is not None else None
                if doing == "landing" and geo is not None:
                    theirs = geo.final_approach(target.lat, target.lon, target.hdg_true)
                    if theirs is None and given is None:
                        continue  # can't tell which runway it's landing on: not cleared for a made-up one
                    lined_up = given.ident if given is not None else theirs.end.ident
                if doing in ("at_gate", "taxiing_out", "holding") and geo is not None:
                    # Its own departure runway: the sim's, else given as it would be (by size and gate, spread over the
                    # runways in use)
                    lined_up = given.ident if given is not None else self.runway_for(
                        geo.icao, landing=False, aircraft_type=self._type_of(target), lat=target.lat, lon=target.lon,
                        key=callsign.ident, t=own.t) or ""
                    if lined_up and lined_up not in by_runway and (end_for := geo.end(lined_up)) is not None:
                        by_runway[lined_up] = self._chatter_routes(geo, end_for)
                route = self._route_from(geo, target, lined_up) if doing in ("at_gate", "taxiing_out") else ()
                gate = ""
                if doing == "taxiing_in" and geo is not None and (found := self._stand_of(geo, flight)) is not None:
                    gate, route = found  # its own stand, the way there from where it is ("taxi to gate 22E via ...")
                other = chatter.Other(oid, callsign, doing, int(round(self._as_flown(target.alt_ft, own) / 1000) * 1000),
                                      lined_up, route=route, gs_kt=target.gs_kt, gate=gate,
                                      out_nm=geo.distance_nm(target.lat, target.lon) if geo is not None else None,
                                      new=facility.controller != "center" or self._entered(target, own),
                                      onward=self._onward(target, own) if facility.controller == "center" else None,
                                      traffic=self._traffic_for(target, own)
                                      if doing in ("climbing", "descending", "level") else None,
                                      **self._trip_of(callsign, target))
                if plan is not None and doing in ("descending", "level"):
                    other = self._other_arrival(other, target, geo, plan, own)
                others.append(other)
        if plan is not None:  # the landing order, the pilot's own flight in it
            on_star = self._on_star(own, plan["final"])
            leg = self._vector(own, plan["final"]) if on_star is None else None
            mine = on_star[1] + STAR_JOIN_NM if on_star is not None else leg.track_nm if leg is not None \
                else geo.distance_nm(own.lat, own.lon)
            places = {oid: k + 1 + (mine < nm) for k, (nm, oid) in enumerate(sorted(coming))}
            others = [replace(o, number=places.get(o.object_id, 0)) for o in others]
        return chatter.Scene(facility.controller, facility.station, runway=runway, wind=wind, routes=routes,
                             routes_by_runway=by_runway, handoff=handoff, icao_region=self.region.icao, exclude=self._callsign().ident,
                             level_ft=int(round(own.alt_indicated_ft / 1000) * 1000), others=others,
                             approach=plan["approach"] if plan is not None else None,
                             approach_alt=plan["approach_alt"] if plan is not None else 3000,
                             atis=atis.letter if plan is not None and (atis := self.current_atis(facility.airport)) else "",
                             hold=self._hold_for_others(facility), place=self._place_of(facility))

    def _hold_for_others(self, facility: Facility) -> dict[str, Any] | None:
        """The pilot's own hold for the arrival traffic, for the others approach (or the centre) holds with it."""
        hold = self.hold
        if not self._holding() or hold is None or hold.reason != "arrival traffic" or not hold.efc_clock \
                or facility.controller != "approach":
            return None
        return {"fix": hold.fix, "heading": hold.inbound_mag, "turn": hold.turn, "altitude": hold.altitude_ft,
                "efc": hold.efc_clock, "position": hold.position}

    def _trip_of(self, callsign: Callsign, target: TrafficTarget) -> dict[str, Any]:
        """Where another flight is going, for the levels it's given: the miles from its origin, to its destination and
        the whole trip (its route by callsign, the airports from the world list), and its type's ceiling."""
        out: dict[str, Any] = {"ceiling_ft": aircraft_size.ceiling_ft(self._type_of(target))}
        route = None
        if self.route_of is not None:
            try:
                route = self.route_of(callsign.ident)
            except Exception:  # (the traffic's book, read from another thread's writes: never ATC's problem)
                route = None
        flight = self._flights.get(target.object_id)  # the sim's own AI says where it's going
        origin = world_airport(getattr(route, "origin", "") if route is not None else flight.origin if flight else "")
        dest = world_airport(getattr(route, "destination", "") if route is not None else flight.destination if flight else "")
        if origin is not None:
            out["from_nm"] = _distance_nm(target.lat, target.lon, origin.lat, origin.lon)
        if dest is not None:
            out["to_nm"] = _distance_nm(target.lat, target.lon, dest.lat, dest.lon)
        if origin is not None and dest is not None:
            out["trip_nm"] = _distance_nm(origin.lat, origin.lon, dest.lat, dest.lon)
        return out

    def _other_arrival(self, other: chatter.Other, target: TrafficTarget, geo: AirportGeometry, plan: dict[str, Any],
                  own: OwnshipState) -> chatter.Other:
        """Another flight coming in to approach's airport: the vector it'd get from where it is, as this one would
        ("turn left heading 250", the intercept with the approach clearance), or that it's on the final already."""
        end = geo.end(plan["final"])
        if end is None or geo.distance_nm(target.lat, target.lon) > 30.0 or target.alt_ft - geo.airport.elev_ft < 1000:
            return other
        if (theirs := geo.final_approach(target.lat, target.lon, target.hdg_true)) is not None:
            return replace(other, leg="final", final_nm=theirs.distance_nm, track_nm=theirs.distance_nm)  # lined up already (any runway: a parallel)
        leg = vectors.vector(geo, end, target.lat, target.lon, slow=target.gs_kt < vectors.SLOW_KT,
                             heading_true=target.hdg_true, visual=plan["approach"].kind == "VISUAL",
                             speed_kt=target.gs_kt)
        turn = "right" if ((leg.heading_true - target.hdg_true) % 360) < 180 else "left"
        return replace(other, leg=leg.leg, heading=self._vector_to(own, leg.heading_true), turn=turn, track_nm=leg.track_nm)

    def _watch_runway_flow(self, t: float) -> None:
        """Which way the sim's own traffic is taking off and landing at the flight's airports: the ATIS takes its
        runway that way when the wind allows (``AtisBoard.flows``). MSFS picks the AI's runways itself; ATC sending
        this flight the other way ended in head-on finals and go-arounds."""
        st = self.state
        for icao in dict.fromkeys(a for a in (st.flight.origin, st.flight.destination) if a):
            geo = self.geometry(icao)
            if geo is None:
                continue
            for oid, flight in self._flights.items():
                # The runway the sim gave its own traffic, before any of it is seen on it: its departures taxiing out
                # to it, its arrivals landing on it
                stage = sim_flights.stage(flight)
                going = stage in ("taxi_out", "lining_up", "takeoff") and flight.origin == icao
                coming = stage in ("landing", "rollout") and flight.destination == icao
                if (going or coming) and (icao, oid) not in self._flow_seen \
                        and (end := sim_flights.runway_end(geo.ends, flight.runway)) is not None:
                    self._flow_seen.add((icao, oid))
                    self._flow_moves.append((t, icao, end.heading_true))
            for target in self._traffic.values():
                if target.gs_kt < FLOW_KT or target.alt_ft - geo.airport.elev_ft > OVER_RUNWAY_FT \
                        or (icao, target.object_id) in self._flow_seen:
                    continue
                runway = geo.runway_at(target.lat, target.lon, 30.0)
                if runway is None:
                    continue
                end = min(runway.ends, key=lambda e: abs(((e.heading_true - target.hdg_true + 540) % 360) - 180))
                if abs(((end.heading_true - target.hdg_true + 540) % 360) - 180) > 20:
                    continue  # across it, not along it
                self._flow_seen.add((icao, target.object_id))
                self._flow_moves.append((t, icao, end.heading_true))
        self._flow_moves = [m for m in self._flow_moves if t - m[0] <= FLOW_WINDOW_S]
        for icao in dict.fromkeys(a for a in (st.flight.origin, st.flight.destination) if a):
            headings = [h for _, i, h in self._flow_moves if i == icao]
            if len(headings) < FLOW_MOVES:
                continue
            main = max(headings, key=lambda h: sum(1 for o in headings if abs(((o - h + 540) % 360) - 180) <= 45))
            same = sum(1 for o in headings if abs(((o - main + 540) % 360) - 180) <= 45)
            if same >= FLOW_MOVES and same >= 2 * (len(headings) - same):
                self.atis.flows[icao] = main

    def _climbing(self, target: TrafficTarget) -> bool:
        """Climbing since the last traffic picture, or just off the ground from a roll along it: a departure, where only
        the altitude tells it from an arrival. (Kennedy's A330 rotating off 31L at 34 ft, not yet climbing, was "an Airbus
        A330 landing" to a pilot held short for it, and two minutes' wake behind it "departing" a minute later.)"""
        rolled = self._rolled.get(target.object_id)
        if not target.on_ground and rolled is not None and 0.0 <= self._traffic_t - rolled <= LIFTED_OFF_S \
                and target.object_id not in self._airborne_before_roll(target):
            return True
        before = self._traffic_before.get(target.object_id) if self._traffic_before else None
        dt = self._traffic_t - self._traffic_before_t if self._traffic_before else 0.0
        return before is not None and dt > 0 and (target.alt_ft - before.alt_ft) / dt * 60.0 > CLIMBING_FPM

    def _airborne_before_roll(self, target: TrafficTarget) -> set[int]:
        """Itself, if it was in the air on the picture before this one: a touch-and-go or a bounce, landing, not a
        departure lifting off."""
        before = self._traffic_before.get(target.object_id) if self._traffic_before else None
        return {target.object_id} if before is not None and not before.on_ground and before.alt_ft > target.alt_ft + 50 else set()

    def _type_of(self, target: TrafficTarget) -> str:
        """Another aircraft's type: its ICAO designator where the sim's model words or its title give one ("737" and
        "FSLTL_FAIB_B738_AAL-American" are a B738, "AC_MODEL_PRAETOR" an E550), else the sim's word for it."""
        flight = self._flights.get(target.object_id)
        return sim_flights.aircraft_type(target.atc_model, flight.title if flight is not None else "")

    def _aircraft(self, target: TrafficTarget) -> Phrase | None:
        """The other aircraft's type as a controller names it ("Boeing 737", "Embraer 170"), or None if the sim
        doesn't say. Never spelled out: "B737" isn't "bravo seven three seven" on the radio."""
        display, spoken = speech.aircraft_type(self._type_of(target))
        return Phrase(display, spoken) if display else None

    def _traffic_callsign(self, target: TrafficTarget) -> Callsign | None:
        """The callsign the sim's AI traffic flies under, or None for parked scenery and anything unnamed; "heavy" after
        it for a heavy (the sim's ATC HEAVY, or its type), "super" for an A380 where the FAA's rules are used."""
        found = self._traffic_callsign_of(target)
        if found is None or not found.is_airline:
            return found
        wake = self._wake_of(target)
        weight = "super" if wake == "J" and not self.region.icao else "heavy" if wake in ("H", "J") else ""
        return replace(found, weight=weight) if weight else found

    def _traffic_callsign_of(self, target: TrafficTarget) -> Callsign | None:
        ident = target.atc_id.strip().upper()
        if AIRLINE_CALLSIGN.fullmatch(ident) and (named := Callsign.named(ident)).is_airline:
            return named
        if target.flight_number.strip() and target.airline.strip():
            found = Callsign.from_sim(ident, target.airline, target.flight_number)
            return found if found.ident else None
        if REGISTRATION.fullmatch(ident) and target.object_id in self._seen_moving:
            return Callsign.named(ident)  # a light aircraft flying about under its registration
        return None

    @staticmethod
    def _as_flown(true_ft: float, own: OwnshipState) -> float:
        """Another aircraft's true altitude as its altimeter reads it: up in the flight levels, the pressure altitude
        (corrected by what the pilot's own reads against its true altitude). A Qatari at FL390, 41,000 ft true on a warm
        day, was told "climb to FL390"."""
        if not own.altimeter_setting_inhg or own.alt_indicated_ft < TRANSITION_FT_MIN:
            return true_ft
        return true_ft - (own.alt_msl_ft - pressure_altitude(own))

    def _note_areas(self, snapshot: TrafficSnapshot) -> None:
        """When each flight up high came into the centre's airspace it's in: first heard, or across a boundary."""
        t, seen = snapshot.t, set()
        for target in snapshot.targets:
            if target.on_ground or target.alt_ft < 10000:
                continue
            seen.add(target.object_id)
            known = self._traffic_area.get(target.object_id)
            if known is not None and t - known[2] < AREA_RECHECK_S:
                continue
            area = self.airspace.center_at(target.lat, target.lon)
            name = area.name if area is not None else ""
            if known is None:
                # First heard: coming in only if a few minutes back along its track was another centre's airspace. (First
                # heard at all was "new": AZO 3088 checked in with Bahrain from the middle of it.)
                back = _ahead_of(target.lat, target.lon, target.hdg_true + 180.0, ENTRY_BACK_NM)
                before = self.airspace.center_at(*back)
                inside = area is not None and before is not None and before.name == name
                self._traffic_area[target.object_id] = (name, t - 2 * CENTER_CHECKIN_S if inside else t, t)
            else:
                self._traffic_area[target.object_id] = (name, t if name != known[0] else known[1], t)
        for gone in [k for k in self._traffic_area if k not in seen]:
            del self._traffic_area[gone]

    def _doing_by_stage(self, target: TrafficTarget, flight: TrafficFlight, stage: str, on: str,
                        geo: AirportGeometry | None, controller: str, own: OwnshipState | None, mine) -> str | None:
        """``_doing`` for one of the sim's own AI on the ground, by what its AI says it's doing (``sim_flights.stage``):
        pushed back only when it's about to go (asleep at its gate until its time off it, then "push back"), taxied
        out once it's taxiing, given its takeoff at the runway, and taxied in once it's off the tower's frequency."""
        if controller not in ("ground", "tower") or geo is None or geo.distance_nm(target.lat, target.lon) > 3.0:
            return None
        at_stand = target.gs_kt < 1.0 and self._at_parking(geo, target.lat, target.lon)
        if controller == "ground":
            if stage == "pushing":
                return "at_gate" if at_stand else None
            if stage == "parked":
                due = flight.departs_t
                soon = due is not None and own is not None and -60.0 <= due - own.t <= sim_flights.PUSH_SOON_S
                return "at_gate" if soon and at_stand else None  # (asleep for another forty minutes: nothing to say)
            if stage == "taxi_out":
                return "taxiing_out" if on in ("", "ground", "clearance") else None  # (with the tower already: its)
            if stage == "taxi_in":
                return "taxiing_in" if on != "tower" and geo.runway_at(target.lat, target.lon) is None else None
            return None
        # Tower: its takeoff, at the runway. Nobody else cleared onto it while this flight has it, or is on final for it.
        busy = own is not None and ({"takeoff", "line_up"} & set(self.state.clearances)) and own.on_ground
        at_runway = stage == "lining_up" or (stage == "taxi_out" and on == "tower" and target.gs_kt < 1.0
                                              and geo.runway_at(target.lat, target.lon, 120.0) is not None)
        return "holding" if at_runway and mine is None and not busy else None

    def _entered(self, target: TrafficTarget, own: OwnshipState) -> bool:
        """Just come into the centre's airspace it's in: it checks in."""
        area = self._traffic_area.get(target.object_id)
        return area is not None and own.t - area[1] <= CENTER_CHECKIN_S

    def _onward(self, target: TrafficTarget, own: OwnshipState) -> tuple[str, float] | None:
        """The next centre, for a flight about to leave this one's airspace: (station, MHz)."""
        area = self._traffic_area.get(target.object_id)
        nxt = self.airspace.center_at(*_ahead_of(target.lat, target.lon, target.hdg_true, ENTRY_BACK_NM / 2))
        if area is None or nxt is None or not area[0] or nxt.name == area[0]:
            return None
        nearby = [g.airport for g in self.tracker.context_builder.airports.values()
                  if g.distance_nm(target.lat, target.lon) < SECTOR_NEAREST_NM]
        tuned = self.state.comms.tuned
        to = area_center(nxt.name, nearby, None, tuple(f.mhz for f in self.facilities if f.controller != "center")
                         + ((tuned.mhz,) if tuned is not None else ()))
        return (to.station, to.mhz) if tuned is None or to.station != tuned.station else None

    def _traffic_for(self, target: TrafficTarget, own: OwnshipState) -> Phrase | None:
        """The nearest other aircraft close to ``target``, as it'd be called to it; None for nobody close and near its
        level. The pilot's own flight is one of them."""
        best: tuple[float, TrafficTarget] | None = None
        for other in self._traffic.values():
            if other.object_id == target.object_id or other.on_ground or abs(other.alt_ft - target.alt_ft) > TRAFFIC_ALT_FT:
                continue
            nm = _distance_nm(target.lat, target.lon, other.lat, other.lon)
            if not (0.5 < nm <= OTHERS_TRAFFIC_NM) or (best is not None and nm >= best[0]):
                continue
            # Only one it'll really come close to: closer still in a minute's time, as they're both going now
            near = min(_distance_nm(*_ahead_of(target.lat, target.lon, target.hdg_true, target.gs_kt * s / 3600.0),
                                    *_ahead_of(other.lat, other.lon, other.hdg_true, other.gs_kt * s / 3600.0)) for s in (20, 40, 60))
            if near < min(nm, OTHERS_TRAFFIC_NEAR_NM):
                best = (nm, other)
        if best is None:
            return None
        clock = round(((_bearing(target.lat, target.lon, best[1].lat, best[1].lon) - target.hdg_true) % 360) / 30) % 12 or 12
        return None if 5 <= clock <= 7 else self._traffic_words(target.lat, target.lon, target.hdg_true, best[1], best[0], own)

    def _doing(self, target: TrafficTarget, geo: AirportGeometry | None, facility: Facility,
               own: OwnshipState | None = None) -> str | None:
        """What another aircraft is doing that ``facility``'s controller would be talking to it about, or None.

        With this flight on final, tower clears nobody else onto the runway (Seattle's tower cleared an Alaska 737
        for takeoff with the pilot on a two-mile final), and lands only the ones ahead of it."""
        controller = facility.controller
        if controller in ("ground", "tower", "clearance") and target.object_id in self.managed_traffic:
            return None  # LocalTC's own: told as the real flight does things (traffic_call), not from a guess here
        mine = self.tracker.context.final if own is not None and not own.on_ground and controller == "tower" else None
        if mine is not None and mine.distance_nm > FINAL_OWNED_NM:
            mine = None
        flight = self._flights.get(target.object_id)
        if (stage := sim_flights.stage(flight)) and flight is not None:
            # The sim's own AI, which says what it's doing and who it's talking to (its radio's frequency): told what
            # fits that, by the controller it's with, not guessed from where it stands.
            on = sim_flights.controller_on(geo.airport if geo is not None else None, flight.com_mhz)
            if target.on_ground:
                return self._doing_by_stage(target, flight, stage, on, geo, controller, own, mine)
            terminal = {"approach": "terminal", "departure": "terminal"}
            if on in ("tower", "approach", "departure", "center") and terminal.get(on, on) != terminal.get(controller, controller):
                return None  # on another controller's frequency: not this one's to talk to
        if target.on_ground:
            if controller not in ("ground", "tower") or geo is None or geo.distance_nm(target.lat, target.lon) > 3.0:
                return None
            if controller == "ground" and target.gs_kt >= GIVE_WAY_MOVING_KT and geo.runway_at(target.lat, target.lon) is None:
                return "taxiing_in" if target.object_id in self._seen_airborne else "taxiing_out"
            if target.gs_kt >= 1.0 or self._parked(target):
                return None
            if controller == "ground" and self._at_parking(geo, target.lat, target.lon):
                return "at_gate"  # an AI flight at its gate, ready to go
            # Nobody else cleared onto the runway while this one has it (one was cleared for takeoff with the
            # pilot rolling at 140 knots).
            busy = own is not None and ({"takeoff", "line_up"} & set(self.state.clearances)) and own.on_ground
            if controller == "tower" and geo.runway_at(target.lat, target.lon, 120.0) is not None \
                    and not self._at_parking(geo, target.lat, target.lon) and mine is None and not busy:
                return "holding"
            return None
        before = self._traffic_before.get(target.object_id)
        dt = self._traffic_t - self._traffic_before_t
        fpm = (target.alt_ft - before.alt_ft) / dt * 60 if before is not None and dt > 0 else 0.0
        trend = "climbing" if fpm > 300 else "descending" if fpm < -300 else "level"
        if aircraft_size.wake_category(self._type_of(target)) == "L" and target.gs_kt >= 50:
            # A light aircraft: in the circuit at a mixed airport (a trainer doing touch and goes beside the airliners),
            # or on a cross-country with radar's flight following. Never one the pilot's own flight is landing behind.
            agl = target.alt_ft - (geo.airport.elev_ft if geo is not None else 0.0)
            if controller == "tower" and geo is not None and geo.distance_nm(target.lat, target.lon) <= 3.5 \
                    and 300 <= agl <= 2500 and mine is None:
                return "pattern"
            if controller in ("departure", "approach", "center") and target.alt_ft < 12500 and agl >= 1000 \
                    and (geo is None or geo.distance_nm(target.lat, target.lon) > 5.0):
                return "vfr"
        if controller == "tower":
            near = geo is not None and geo.distance_nm(target.lat, target.lon) <= 8.0 \
                and target.alt_ft - geo.airport.elev_ft < 3000
            if near and mine is not None:
                theirs = geo.final_approach(target.lat, target.lon, target.hdg_true)
                near = theirs is not None and theirs.end.ident == mine.end.ident and theirs.distance_nm < mine.distance_nm
            return "landing" if near and trend != "climbing" else None
        if controller in ("departure", "approach"):
            near = geo is None or geo.distance_nm(target.lat, target.lon) <= 40.0
            # Flying, not an aircraft the sim calls airborne at its gate (AFR 24LD was sent to London Control from
            # a stand): up off the field and at a flying speed.
            flying = target.gs_kt >= AIRBORNE_KT and (geo is None or target.alt_ft - geo.airport.elev_ft >= 500)
            return trend if near and flying and target.alt_ft < 18000 else None
        if controller == "center":
            # Checking in as it comes into the centre's airspace (first heard, or across its boundary), not at any
            # moment: "planes contacting the center shouldn't be random but when they actually enter the center"
            # (``_entered``); the ones in it already are talked to without one.
            area = self._traffic_area.get(target.object_id)
            here = self.center_area(own) if own is not None else None
            ours = area is not None and (here is None or not area[0] or area[0] == here.name)
            return trend if target.alt_ft >= 10000 and ours else None
        return None

    # --- ATC starts something: the unscripted moments ------------------------------------------------------

    def _watch(self, own: OwnshipState) -> list[BusEvent]:
        """A silent pilot, a missed check-in, a handoff not taken. These run even with a readback pending."""
        st, t = self.state, own.t
        if self._scheduled or self._transmitting(t) or t < self._radio_busy_until:
            return []
        if "emergency" in st.flags:
            return []  # nothing is chased while an emergency is running
        last_pilot = st.comms.last_pilot_t if st.comms.last_pilot_t is not None else -math.inf
        last_atc = st.comms.last_atc_t if st.comms.last_atc_t is not None else -math.inf
        pending = st.pending
        if pending is not None and own.on_ground and pending.instruction_id.startswith(("tower.go_around", "tower.land")):
            # Down already: a go-around isn't asked after or said again on the rollout (Dubai's tower repeated "go
            # around" to an A380 touching down; the rollout's end, where it's dropped anyway, was 28 seconds on)
            st.pending = None
            return []
        silent_s = SILENT_CLEARANCE_S if pending is not None and pending.instruction_id.startswith("clearance.") \
            and len(pending.required) >= 3 else SILENT_PILOT_S
        if pending is not None and last_pilot < pending.issued_t and t - last_atc >= silent_s \
                and pending.required:
            # (Nothing required, as "readback correct, contact ground when ready": no "did you copy?" for it.)
            issued = st.issued.get(pending.instruction_id)
            if issued is None or st.comms.tuned is None or not issued.facility.matches(st.comms.tuned_mhz or 0.0):
                return []  # the pilot isn't on that frequency: they can't hear it
            # Asked once, said once more, then let go. Re-issuing makes a fresh pending, so without
            # keeping these per instruction the pair would start over and never stop.
            if pending.instruction_id not in self._nudged:
                self._nudged.add(pending.instruction_id)
                st.pending = replace(pending, nudged=True)
                ask = "common.read_back_hold_short" if "hold_short" in pending.instruction_id else "common.how_read"
                self._schedule(t, ask, {"station": issued.facility.station}, issued.facility, delay=False,
                               expects_readback=False)
            elif pending.instruction_id not in self._repeated:
                self._repeated.add(pending.instruction_id)
                self._schedule(t, pending.instruction_id, issued.slots, issued.facility, delay=False)
            else:
                st.pending = None
                return [self._alert(t, "readback_unresolved", f"{pending.instruction_id}: no answer from the pilot")]
            return []
        if pending is not None and last_pilot >= pending.issued_t:
            # The pilot answered with something else and never read it back. Say it once more, then stop
            # waiting: a readback that never comes mustn't silence ATC for the whole flight. Answering
            # "how do you read" is the exception -- the point of asking was to say it again, so that
            # follows straight away and the readback is still expected.
            answered_check = pending.nudged and pending.instruction_id not in self._repeated
            if t - max(last_atc, last_pilot) < (NUDGE_REPLY_S if answered_check else STALE_READBACK_S):
                return []
            issued = st.issued.get(pending.instruction_id)
            if issued is not None and pending.instruction_id not in self._repeated and st.comms.tuned is not None \
                    and issued.facility.matches(st.comms.tuned_mhz or 0.0):
                self._repeated.add(pending.instruction_id)
                st.pending = replace(pending, issued_t=t, nudged=False)
                self._schedule(t, pending.instruction_id, issued.slots, issued.facility, delay=False,
                               expects_readback=answered_check)
                return []
            st.pending = None
            return [self._alert(t, "readback_unresolved", f"{pending.instruction_id}: never read back")]
        if self._last_handoff is not None and not own.on_ground:
            handed_t, _, new = self._last_handoff
            tuned = st.comms.tuned
            if tuned == new and last_pilot < self._tuned_since and t - self._tuned_since >= MISSED_CHECKIN_S \
                    and new.controller in ("departure", "center", "approach") \
                    and self._checkin_t.get(new.station, -math.inf) < handed_t:
                # (Checked in since that handoff: not missed. Back on Los Angeles Center after the ATIS and a look at
                # San Diego's frequencies, it heard "Los Angeles Center, roger, descend via the LUCKI1", 37 minutes
                # after its check-in.)
                self._last_handoff = None  # on frequency but quiet: the new controller calls first
                st.comms.contacted.add(new.controller)
                self._checkin(t, new, own)
            # Still on the old frequency after reading the handoff back: nothing said. The controller can't know the
            # pilot hasn't changed ("contact Montreal Centre" again, after it was read back, wasn't a thing ATC
            # could have known to say); a handoff never read back is chased as any readback is, above.
        return []

    def _traffic_advisory(self, own: OwnshipState) -> bool:
        """Real AI traffic nearby and converging: "traffic, two o'clock, four miles, opposite direction, 3,500"."""
        st, t = self.state, own.t
        tuned = st.comms.tuned
        if tuned is None or tuned.controller not in ("tower", "departure", "center", "approach") or not self._traffic:
            return False
        if st.comms.expected is not None and st.comms.expected != tuned:
            return False  # handed off to the next controller: this one has nothing more to say (Socal after "contact tower")
        last = getattr(self, "_last_traffic_at", None)
        if last is not None and t - last[0] < TRAFFIC_GAP_S:
            return False
        best: tuple[float, TrafficTarget] | None = None
        fields = [g for g in (self.tracker.context.airport, self.geometry(st.flight.origin), self.geometry(st.flight.destination))
                  if g is not None]
        for oid, target in self._traffic.items():
            if target.on_ground or target.gs_kt < TRAFFIC_MIN_KT:
                continue  # traffic advisories are for aircraft in the air
            nm = _distance_nm(own.lat, own.lon, target.lat, target.lon)
            closing = nm < self._traffic_nm.get(oid, math.inf) - 0.05
            self._traffic_nm[oid] = nm
            if abs(target.alt_ft - own.alt_msl_ft) > TRAFFIC_ALT_FT or nm > TRAFFIC_NM or (not closing and nm > 2.5):
                continue
            miss_nm, miss_s = _closest_approach(own, target)
            if not (nm <= TRAFFIC_CLOSE_NM and closing) and not (miss_nm <= TRAFFIC_CPA_NM and 0 <= miss_s <= TRAFFIC_CPA_S):
                # Going to pass well clear (a 737 six miles behind crossing away, a Cessna at 9 o'clock heading off):
                # not a factor, and a call for each one buried the frequency.
                continue
            clock_at = round(((_bearing(own.lat, own.lon, target.lat, target.lon) - own.hdg_true) % 360) / 30) % 12 or 12
            if 5 <= clock_at <= 7 and nm > TRAFFIC_CLOSE_NM:
                continue  # behind: nothing the pilot can look for, until it's right there
            near = [g for g in fields if g.distance_nm(target.lat, target.lon) <= TRAFFIC_FIELD_NM]
            if any(target.alt_ft - g.airport.elev_ft < TRAFFIC_FIELD_AGL_FT for g in near) or \
                    (not fields and target.alt_ft < TRAFFIC_FIELD_AGL_FT):
                # Landing, or just off the runway (the 737 that left Montreal a minute ahead, still at 500 ft):
                # the tower is sequencing it, and to the pilot it's a departure, not traffic.
                continue
            if self._on_a_final(target):
                continue  # lined up to land: in the landing order, not in anyone's way up here
            if t - self._traffic_called.get(oid, -math.inf) < TRAFFIC_REPEAT_S:
                continue
            if last is not None and t - last[0] < TRAFFIC_REPEAT_S and last[3] == target.atc_model \
                    and _distance_nm(target.lat, target.lon, last[1], last[2]) < TRAFFIC_SAME_NM + (t - last[0]) * target.gs_kt / 3600:
                continue
            if best is None or nm < best[0]:
                best = (nm, target)
        if best is None:
            return False
        nm, target = best
        bearing = _bearing(own.lat, own.lon, target.lat, target.lon)
        clock = round(((bearing - own.hdg_true) % 360) / 30) % 12 or 12
        relative = (target.hdg_true - own.hdg_true) % 360
        if 5 <= clock <= 7 and (relative < 30 or relative > 330 or 150 <= relative <= 210):
            return False  # behind and going the same way, or gone by the other way: it can't be seen, and isn't closing
        self._traffic_called[target.object_id] = t
        self._last_traffic_at = (t, target.lat, target.lon, target.atc_model)
        words = self._traffic_words(own.lat, own.lon, own.hdg_true, target, nm, own)
        self._schedule(t, "common.traffic", {"message": words}, tuned, delay=False, expects_readback=False)
        self._last_traffic = (t, words.display)
        return True

    def _traffic_words(self, lat: float, lon: float, hdg_true: float, target: TrafficTarget, nm: float,
                       own: OwnshipState) -> Phrase:
        """``target`` as it's called to an aircraft at ``lat, lon`` heading ``hdg_true``: "2 o'clock, 4 miles, opposite
        direction, 4,000 feet, Boeing 737"."""
        clock = round(((_bearing(lat, lon, target.lat, target.lon) - hdg_true) % 360) / 30) % 12 or 12
        relative = (target.hdg_true - hdg_true) % 360
        direction = ("same direction" if relative < 30 or relative > 330 else "opposite direction" if 150 <= relative <= 210
                     else "crossing left to right" if relative < 180 else "crossing right to left")
        miles = max(1, round(nm))
        # Its level as its altimeter reads it, as a controller says it (its true altitude, 40,979 ft on a warm day, was
        # said "FL410" for a 737 at FL390, the user's own level)
        altitude = int(round(self._as_flown(target.alt_ft, own) / 100) * 100)
        kind = self._aircraft(target)
        display = f"{clock} o'clock, {miles} mile{'s' if miles != 1 else ''}, {direction}, {speech.altitude_display(altitude)}"
        spoken = (f"{speech.number_words(clock)} o'clock, {speech.number_words(min(miles, 99))} "
                  f"mile{'s' if miles != 1 else ''}, {direction}, {speech.altitude(altitude)}")
        if kind is not None:
            display, spoken = display + f", {kind.display}", spoken + f", {kind.spoken}"
        return Phrase(display, spoken)

    def _on_a_final(self, target: TrafficTarget) -> bool:
        """Established on a final approach within 10 nm of a runway at the airport nearby."""
        geo = self.tracker.context.airport
        if geo is None:
            return False
        final = geo.final_approach(target.lat, target.lon, target.hdg_true, max_distance_nm=10.0)
        return final is not None and target.alt_ft - geo.airport.elev_ft < final.distance_nm * 400 + 1000

    def _ground_conflict(self, own: OwnshipState) -> bool:
        """Another aircraft taxiing across in front of this one: hold position and let it go by.

        Close quarters on the ground is the other thing ground control is for, and until now a flight
        taxied through the traffic as though it were not there.
        """
        st, t = self.state, own.t
        tuned = st.comms.tuned
        if tuned is None or tuned.controller != "ground" or not own.on_ground:
            return False
        if P(st.phase) not in (P.TAXI_OUT, P.TAXI_IN):
            return False
        # LocalTC's own aircraft: who gives way was decided (``ground_priority``), the traffic goes by it, and the
        # pilot is told: "hold position, give way to ...", "continue taxi" once it's past. Not a caution for one
        # stopped because it's waiting for this aircraft (both waited for each other, nose to nose).
        if self._priority_call(own, t, tuned) or self._detour_amend(own, t, tuned):
            return True
        if own.gs_kt < GIVE_WAY_MOVING_KT:
            return False
        last, self._last_heading = self._last_heading, (t, own.hdg_true)
        # Turning (Toronto, swinging from 220 to 190 onto the next taxiway): the nose sweeps across everything around,
        # and where it points isn't where the aircraft is going.
        turning = last is not None and 0 < t - last[0] <= 5 and \
            abs(((own.hdg_true - last[1] + 540) % 360) - 180) / (t - last[0]) > GIVE_WAY_TURNING_DEG_S
        if t - self._gave_way_t < GIVE_WAY_GAP_S:
            return False
        geo = self.tracker.context.airport
        # Just off the push (Montreal, gate 78): the nose still points across the apron at the gates opposite,
        # which is where the aircraft is turning away from, not where it's going. Denver's E170, parked with its
        # nose out over the taxilane, was dead ahead once the aircraft was on its way.
        settling = st.phase_since_t is not None and t - st.phase_since_t < TAXI_SETTLE_S and P(st.phase) is P.TAXI_OUT
        at_stand = settling or (geo is not None and self._at_parking(geo, own.lat, own.lon, STAND_CLEAR_M))
        for oid, target in self._traffic.items():
            if oid in self.managed_traffic and (oid in self.ground_decisions or target.gs_kt >= GIVE_WAY_MOVING_KT):
                continue  # LocalTC's, moving or waiting by ATC's decision: said above
            if target.on_ground and target.gs_kt < GIVE_WAY_MOVING_KT and oid not in self._cautioned:
                if at_stand:
                    continue
                # Stopped right in the way (an AI aircraft waiting on the taxiway): say so before the pilot finds it.
                # A parked one only when the aircraft is really heading into it (Denver's E170, its nose out over the
                # taxilane): the ones at their gates swing past the nose on every turn of the taxi.
                # On a stand is parked too, whatever its callsign: Fort Lauderdale's "an A220 stopped on the taxiway
                # ahead of you" was at its gate.
                parked = self._parked(target) or (geo is not None and self._at_parking(geo, target.lat, target.lon, 5.0))
                if self._parked_in_the_way(own, target, t) if parked else \
                        self._stopped_in_the_way(own, target, geo):
                    self._cautioned.add(oid)
                    self._gave_way_t = t
                    kind = self._aircraft(target)
                    kind = Phrase(_article(kind.display), _article(kind.spoken)) if kind is not None \
                        else Phrase("an aircraft", "an aircraft")
                    self._schedule(t, "ground.stopped_ahead", {"message": kind}, tuned, delay=False,
                                   expects_readback=False)
                    self.traffic_detour_until = t + 2 * DETOUR_GRACE_S  # (going round it isn't off the route by choice)
                    return True
                continue
            if not target.on_ground or target.gs_kt < GIVE_WAY_MOVING_KT or oid in self._gave_way_to:
                continue
            nm = _distance_nm(own.lat, own.lon, target.lat, target.lon)
            if nm > GIVE_WAY_NM:
                continue
            ahead = abs(((_bearing(own.lat, own.lon, target.lat, target.lon) - own.hdg_true + 540) % 360) - 180)
            crossing = abs(((target.hdg_true - own.hdg_true + 540) % 360) - 180)
            if turning or ahead > GIVE_WAY_AHEAD_DEG or not GIVE_WAY_CROSSING_DEG <= crossing <= 180 - GIVE_WAY_CROSSING_DEG:
                continue  # not in front, or going the same way as us, or the other way along a taxiway beside ours
            if geo is not None and geo.runway_at(target.lat, target.lon, GIVE_WAY_RUNWAY_M) is not None:
                continue  # lining up or rolling for takeoff (Seattle's 737 on 34R): not taxiing across anybody's way
            meet = self._paths_meet(own, target)
            if meet is None:
                continue  # its way and ours don't cross ahead of both, close and soon: nothing to wait for
            if self._to_our_runway(own, target, geo):
                # Seattle's line of 737s and E170s on B, all for 34R: the pilot joins the line behind the first, once;
                # the rest of the line aren't in anybody's way.
                if "followed" in st.flags:
                    continue
                st.flags.add("followed")
                self._gave_way_t = t
                self._gave_way_to.add(oid)
                kind = self._aircraft(target) or Phrase("traffic", "traffic")
                from localtc.atc_core.conditions import Condition

                self.conditions.add(Condition("taxi_follow", t, "ground.give_way_follow", oid, kind.display,
                                              until_t=t + 900.0))
                self._schedule(t, "ground.give_way_follow", {"message": kind}, tuned, delay=False,
                               expects_readback=False)
                return True
            self._gave_way_t = t
            self._gave_way_to.add(oid)  # once per aircraft: it doesn't come round again
            kind = self._aircraft(target) or Phrase("traffic", "traffic")
            if meet:
                display, spoken = f"{kind.display} crossing {meet}", f"{kind.spoken} crossing {meet}"
            else:
                display, spoken = kind.display, kind.spoken
            self._schedule(t, "ground.give_way", {"message": Phrase(display, spoken)}, tuned, delay=False,
                           expects_readback=False)
            self.traffic_detour_until = t + DETOUR_GRACE_S
            return True
        return False

    def _priority_what(self, oid: int, d: Decision) -> Phrase:
        """LocalTC's aircraft as ground names it to the pilot: its airline and type ("Delta Airbus A321"), its type, or
        "traffic"."""
        target = self._traffic.get(oid)
        kind = self._aircraft(target) if target is not None else None
        if kind is None and d.aircraft:
            display, spoken = speech.aircraft_type(d.aircraft)
            kind = Phrase(display, spoken) if display else None
        named = self._traffic_callsign_of(target) if target is not None else None
        airline = named.telephony if named is not None and named.is_airline else ""
        if kind is None:
            return Phrase(f"{airline} traffic", f"{airline} traffic") if airline else Phrase("traffic", "traffic")
        return Phrase(f"{airline} {kind.display}", f"{airline} {kind.spoken}") if airline else kind

    def _priority_call(self, own: OwnshipState, t: float, tuned: Facility) -> bool:
        """Ground's words for who gives way to LocalTC's own (``ground_decisions``): the pilot held for one crossing
        ("hold position, give way to the Delta Airbus A321 crossing left to right") and let go once it's past
        ("continue taxi"); told to follow one ahead; told one coming the other way is holding for them."""
        decisions = self.ground_decisions

        def said_as(d: Decision) -> str:
            return f"resolve:{d.resolving}" if d.resolving and d.kind == "traffic_gives_way" else d.kind

        for oid, (kind, said_t) in list(self._priority_said.items()):
            d = decisions.get(oid)
            if d is not None and said_as(d) == kind:
                continue
            del self._priority_said[oid]
            if kind in ("pilot_gives_way", "resolve:stand", "resolve:push") and t - said_t < PRIORITY_RELEASE_S \
                    and not self._leads_out(oid, t):
                # Past (or the pilot waited long enough, and it waits instead): on you go.
                self._resolving_said[oid] = t  # (nor "it's taking another way round" after that)
                self._schedule(t, "ground.continue_taxi", {}, tuned, delay=False, expects_readback=False)
                self._gave_way_t = t
                return True
        moving = own.gs_kt >= 2.0
        for oid in sorted(decisions):
            d = decisions[oid]
            if oid in self._priority_said:
                continue
            if d.kind == "traffic_gives_way" and (x := self._traffic.get(oid)) is not None \
                    and _distance_nm(own.lat, own.lon, x.lat, x.lon) * 1852.0 > PRIORITY_SAY_M:
                continue  # (seen to from further off than that; the pilot's told once it's one they can see)
            if d.kind == "traffic_gives_way" and d.resolving in RESOLVING_SAID:
                # Out of a standoff with this aircraft: what the traffic's doing about it, and the pilot's part (hold
                # while it pulls in or is pushed back; carry on while it goes round). "Continue taxi" once it's done.
                # Once for each aircraft, and not once the pilot's by it: Los Angeles' "the A319 is taking another way
                # round" came again two minutes on, the pilot "way past that now".
                if t - self._resolving_said.get(oid, -math.inf) < RESOLVING_ONCE_S or self._behind_pilot(oid, own):
                    self._priority_said[oid] = (said_as(d), t)
                    continue
                self._resolving_said[oid] = t
                self._schedule(t, RESOLVING_SAID[d.resolving], {"message": self._priority_what(oid, d)}, tuned,
                               delay=False, expects_readback=False)
                self._priority_said[oid] = (said_as(d), t)
                self._gave_way_t = t
                return True
            if d.kind in ("pilot_gives_way", "pilot_follows") and self._leads_out(oid, t):
                continue  # told to follow it: its turns ahead of the pilot aren't something new each time
            if d.kind == "pilot_gives_way" and moving and P(self.state.phase) is P.TAXI_OUT and self._taxies_out_first(oid):
                # Out to the same runway, going first: one call for all of it. (Jazz 876 at Toronto: "give way", "traffic's
                # passed", "follow it", "hold position, give way to it", "traffic's passed", "give way, then follow it".)
                self._schedule(t, "ground.give_way_follow", {"message": self._priority_what(oid, d)}, tuned,
                               delay=False,
                               expects_readback=False)
                self._leaders[oid] = t
            elif d.kind == "pilot_gives_way" and moving:
                what = self._priority_what(oid, d)
                if d.side:
                    what = Phrase(f"{what.display} crossing {d.side}", f"{what.spoken} crossing {d.side}")
                self._schedule(t, "ground.give_way", {"message": what}, tuned, delay=False, expects_readback=False)
            elif d.kind == "pilot_follows" and moving and d.reason in ("line", "merge"):
                # Already ahead in line: "follow"; joining the taxiway ahead of the pilot: let by first, then follow
                left = self._taxi_left_m(own)
                if d.reason == "line" and (t - self._followed_t < FOLLOW_AGAIN_S or left is not None and left < FOLLOW_FROM_M):
                    # In the line already, or nearly at the holding point: plain to see. Heathrow said follow the A319, the
                    # A320 and the 777 ahead in fifty seconds ("by the holding short it doesn't really matter").
                    self._leaders[oid], self._priority_said[oid] = t, (d.kind, t)
                    continue
                self._followed_t = t
                self._schedule(t, "ground.follow" if d.reason == "line" else "ground.give_way_follow",
                               {"message": self._priority_what(oid, d)}, tuned, delay=False,
                               expects_readback=False)
                self._leaders[oid] = t
            elif d.kind == "traffic_gives_way" and d.reason == "head_on" and moving and t - d.since >= HOLDING_SAID_AFTER_S:
                # (Not the moment it's decided: it may have found another way round by the next second.)
                self._schedule(t, "ground.traffic_holding", {"message": self._priority_what(oid, d)}, tuned,
                               delay=False, expects_readback=False)
            else:
                continue
            self._priority_said[oid] = (d.kind, t)
            self._gave_way_t = t
            self._gave_way_to.add(oid)
            return True
        return False

    def _behind_pilot(self, oid: int, own: OwnshipState) -> bool:
        """LocalTC's aircraft beside or behind the pilot (passed): nothing of its way is the pilot's any more."""
        target = self._traffic.get(oid)
        if target is None:
            return False  # (not seen yet: said)
        off = abs(((_bearing(own.lat, own.lon, target.lat, target.lon) - own.hdg_true + 540) % 360) - 180)
        return off > 100.0

    def _leads_out(self, oid: int, t: float) -> bool:
        """The pilot was told to follow this one lately, and it's still on the ground ahead of them."""
        return t - self._leaders.get(oid, -math.inf) < LEADER_S and (x := self._traffic.get(oid)) is not None and x.on_ground

    def _taxies_out_first(self, oid: int) -> bool:
        """One of LocalTC's taxiing out to where the pilot's own route ends: the same runway's holding point."""
        mover = next((m for m in self._ground_movers if m.object_id == oid), None)
        route = self.user_taxi_route()
        if mover is None or not mover.departing or not mover.path or route is None:
            return False
        return _distance_nm(*mover.path[-1], *route[1][-1]) * 1852.0 < SAME_HOLD_M

    def _detour_amend(self, own: OwnshipState, t: float, tuned: Facility) -> bool:
        """Gone round LocalTC's traffic, off the route given: a new one from where the aircraft is, round it, never a
        word about being off the route (the copilot's quiet too, ``traffic_detour_until``)."""
        if t >= self.traffic_detour_until or self._taxi_path is None or own.gs_kt > 30:
            self._detour_off_t = None
            return False
        icao, points = self._taxi_path
        geo = self.geometry(icao)
        if geo is None or len(points) < 2:
            return False
        xy = geo.xy(own.lat, own.lon)
        off = min(_segment_distance(xy, a, b) for a, b in zip(points, points[1:]))
        if off < AMEND_OFF_M:
            self._detour_off_t = None
            return False
        if self._detour_off_t is None:
            self._detour_off_t = t
        if t - self._detour_off_t < AMEND_OFF_S or t - self._amended_t < AMEND_AGAIN_S:
            return False
        self._amended_t = t
        blockers = [geo.xy(x.lat, x.lon) for oid in self.ground_decisions if (x := self._traffic.get(oid)) is not None]
        return self._taxi_amended(t, tuned, own, geo, blockers)

    def _taxi_amended(self, t: float, tuned: Facility, own: OwnshipState, geo: AirportGeometry,
                      blockers: list[tuple[float, float]]) -> bool:
        """"Amended routing, taxi via ...": from here to the runway (or the gate) given, round ``blockers``, crossing
        no runway the route given didn't."""
        geo = self._with_taxiway_names(geo)
        graph = self._taxi_graph(geo)
        a = self.state.assignments
        out_bound = P(self.state.phase) is P.TAXI_OUT
        with graph.avoiding(blockers, AMEND_AVOID_M):
            if out_bound:
                end = geo.end(a.departure_runway) if a.departure_runway else None
                route = graph.departure_route(own.lat, own.lon, end) if end is not None else None
            else:
                route = graph.parking_route(own.lat, own.lon, a.gate_index, heading=own.hdg_true) \
                    if a.gate_index is not None else None
        if route is None or not route.taxiways or set(route.crossings) - set(self._crossings):
            return False
        path = (geo.icao, [graph.positions[n] for n in route.nodes if n in graph.positions])

        def keep() -> None:
            self._taxi_path = path
            self._assign(taxi_route=tuple(route.taxiways))
            if not out_bound:
                self._taxi_in_route = route.taxiways

        self._schedule(t, "ground.taxi_amended", {"taxi_route": route.taxiways}, tuned, delay=False, on_issue=keep)
        return True

    def _to_our_runway(self, own: OwnshipState, target: TrafficTarget, geo: AirportGeometry | None) -> bool:
        """Taxiing out, and the other aircraft is heading for the same runway end, nearer to it than this one: it's
        in the line for departure ahead."""
        if geo is None or P(self.state.phase) is not P.TAXI_OUT:
            return False
        runway = self.state.assignments.departure_runway or self._departure_runway(own)
        end = geo.end(runway) if runway else None
        if end is None:
            return False
        lat, lon = geo.frame.to_latlon(*end.threshold)
        toward = abs(((_bearing(target.lat, target.lon, lat, lon) - target.hdg_true + 540) % 360) - 180)
        return toward <= 60 and _distance_nm(target.lat, target.lon, lat, lon) < _distance_nm(own.lat, own.lon, lat, lon)

    @staticmethod
    def _paths_meet(own: OwnshipState, target: TrafficTarget) -> str | None:
        """Where the other aircraft's way crosses ours: "left to right" or "right to left" when it clearly crosses in
        front from that side, "" when the ways meet ahead but the side isn't clear, None when they don't meet close
        and soon (or it's moving away). Straight lines along both headings, at both speeds."""
        here, there = (0.0, 0.0), _east_north(own.lat, own.lon, target.lat, target.lon)
        mine, theirs = _velocity(own.hdg_true, max(own.gs_kt, GIVE_WAY_MOVING_KT)), _velocity(target.hdg_true, target.gs_kt)
        # here + mine * a == there + theirs * b
        det = mine[0] * -theirs[1] - mine[1] * -theirs[0]
        if abs(det) < 1e-6:
            return None  # parallel
        dx, dy = there[0] - here[0], there[1] - here[1]
        a = (dx * -theirs[1] - dy * -theirs[0]) / det
        b = (mine[0] * dy - mine[1] * dx) / det
        if not (-1.0 <= a <= GIVE_WAY_MEET_S and -1.0 <= b <= GIVE_WAY_MEET_S) or abs(a - b) > GIVE_WAY_MEET_GAP_S:
            # (A second's slack: one already on the crossing point is there, not past it.)
            return None
        # And they'd really come close: two taxiways side by side (Toronto's E195 passing the other way) never do.
        rel = (theirs[0] - mine[0], theirs[1] - mine[1])
        speed2 = rel[0] ** 2 + rel[1] ** 2
        when = 0.0 if speed2 < 1e-9 else max(0.0, -(dx * rel[0] + dy * rel[1]) / speed2)
        if when > GIVE_WAY_MEET_S or math.hypot(dx + rel[0] * when, dy + rel[1] * when) > GIVE_WAY_CLOSEST_M:
            return None
        # From which side: it's on our left heading right, or on our right heading left.
        bearing = (_bearing(own.lat, own.lon, target.lat, target.lon) - own.hdg_true + 540) % 360 - 180
        heading = (target.hdg_true - own.hdg_true + 540) % 360 - 180
        clearly = 60 <= abs(heading) <= 120 and target.gs_kt >= GIVE_WAY_SURE_KT and abs(bearing) >= 10
        if clearly and bearing < 0 < heading:
            return "left to right"
        if clearly and heading < 0 < bearing:
            return "right to left"
        return ""

    def _stopped_in_the_way(self, own: OwnshipState, target: TrafficTarget, geo: AirportGeometry | None) -> bool:
        """A stopped aircraft on the way ahead: on the route ground gave, 30-250 m further along it, or straight
        off the nose, not as far: taxilanes turn, and a gate at the end of a straight bit of apron isn't in
        anybody's way."""
        path = self._taxi_path[1] if self._taxi_path is not None and geo is not None and self._taxi_path[0] == geo.icao else None
        if path is not None and len(path) > 1:
            ahead = _along_path(path, geo.xy(own.lat, own.lon), geo.xy(target.lat, target.lon))
            if ahead is not None and STOPPED_AHEAD_M[0] <= ahead <= STOPPED_AHEAD_M[1]:
                return True
            if ahead is None:
                # Not on the route yet: still crossing the apron to it, turning past the gates, and whatever is off
                # the nose is parked there (Montreal's A320s at gates 83 and W4, the aircraft 80-150 m from its route).
                return False
        # On the route, or with none: close ahead off the nose is where the aircraft is going (Denver's pilot, on the
        # route ground gave, heading for the E170 with its nose out over the taxilane).
        metres = _distance_nm(own.lat, own.lon, target.lat, target.lon) * 1852.0
        off = math.radians(_bearing(own.lat, own.lon, target.lat, target.lon) - own.hdg_true)
        along, across = metres * math.cos(off), abs(metres * math.sin(off))
        return STOPPED_AHEAD_M[0] <= along <= STOPPED_AHEAD_OFF_ROUTE_M and across <= STOPPED_AHEAD_WIDTH_M

    def _parked_in_the_way(self, own: OwnshipState, target: TrafficTarget, t: float) -> bool:
        """A parked aircraft dead ahead, and still dead ahead a few seconds on: the taxi is going into it."""
        metres = _distance_nm(own.lat, own.lon, target.lat, target.lon) * 1852.0
        off = math.radians(_bearing(own.lat, own.lon, target.lat, target.lon) - own.hdg_true)
        along, across = metres * math.cos(off), abs(metres * math.sin(off))
        if not (STOPPED_AHEAD_M[0] <= along <= STOPPED_AHEAD_OFF_ROUTE_M and across <= PARKED_AHEAD_WIDTH_M):
            self._dead_ahead.pop(target.object_id, None)
            return False
        since = self._dead_ahead.setdefault(target.object_id, t)
        return t - since >= PARKED_AHEAD_S

    def _parked(self, target: TrafficTarget) -> bool:
        """Parked, not waiting: an aircraft nobody is flying. The sim's parked aircraft have no flight number and
        no airline callsign (a placeholder like "ASXGSA", a registration, or nothing), and never move; an AI
        flight has its callsign ("SKW5775") before it pushes, and anything seen moving is under way."""
        if not target.on_ground or target.object_id in self._seen_moving or target.flight_number.strip():
            return False
        return not AIRLINE_CALLSIGN.fullmatch(target.atc_id.strip().upper())

    @staticmethod
    def _at_parking(geo: AirportGeometry, lat: float, lon: float, margin_m: float = 15.0) -> bool:
        """At (or backing off) a gate or parking spot."""
        xy = geo.xy(lat, lon)
        return any(math.dist(xy, geo.xy(p.lat, p.lon)) <= max(p.radius_m, 15.0) + margin_m for p in geo.airport.parking)

    def _runway_at_hold(self, own: OwnshipState | None) -> str | None:
        """The runway it's holding short of, the end of it in use (or the nearer one): where it says it's ready."""
        hold, icao = self.tracker.context.hold_short, self.state.flight.origin
        if hold is None or own is None or (self.tracker.context.hold_short_distance_m or math.inf) > AT_HOLD_M:
            return None
        geo, used = self.geometry(icao), self._runway_end(icao, own)
        if used is not None and used.runway.name == hold.runway.name:
            return used.ident
        return min(hold.runway.ends, key=lambda e: math.dist(geo.xy(own.lat, own.lon), e.threshold)).ident if geo is not None else None

    def _on_wrong_runway(self, own: OwnshipState) -> bool:
        """Lined up with its clearance on a runway that isn't the one tower cleared it for: the clearance taken back
        before it rolls ("hold position, you're on runway 35R, cancel takeoff clearance"), then a new one for where it
        is if that can be used. The copilot saw it at Calgary; tower said nothing."""
        st, ctx, t = self.state, self.tracker.context, own.t
        tuned, cleared = st.comms.tuned, st.assignments.departure_runway
        if tuned is None or tuned.controller != "tower" or not cleared or not own.on_ground or own.gs_kt > WRONG_RUNWAY_KT \
                or not ctx.on_runway or ctx.runway_end is None or not ({"takeoff", "line_up"} & set(st.clearances)) \
                or P(st.phase) not in (P.RUNWAY_HOLD, P.TAXI_OUT, P.TAKEOFF) \
                or {"tower.takeoff_backtrack", "tower.luaw_backtrack"} & set(st.issued):
            self._wrong_runway_t = None
            return False
        here, geo = ctx.runway_end, self.geometry(st.flight.origin)
        off = abs((own.hdg_true - here.heading_true + 540) % 360 - 180)
        if geo is None or here.ident == cleared or off > 10.0 \
                or (mine := geo.end(cleared)) is not None and mine.runway.name == ctx.runway.name and off > 5.0:
            self._wrong_runway_t = None
            return False  # (on its own, or still turning onto one, or across one)
        if self._wrong_runway_t is None:
            self._wrong_runway_t = t
        if t - self._wrong_runway_t < WRONG_RUNWAY_S or f"wrong_runway:{here.ident}" in st.flags:
            return False
        st.flags.add(f"wrong_runway:{here.ident}")
        st.pending = None
        for kind in ("takeoff", "line_up"):
            st.clearances.pop(kind, None)
        self._scheduled = [s for s in self._scheduled if not s.instruction_id.startswith(("tower.takeoff", "tower.luaw"))]
        self._schedule(t, "tower.cancel_takeoff",
                       {"message": self._phrases([("you're at runway {runway}", {"runway": here.ident})])}, tuned, delay=False)
        used = self._runway_end(st.flight.origin, own)
        wind = self._tailwind_on(st.flight.origin, here.ident)
        if not self._closed(st.flight.origin, here.ident) and not wind \
                and not (used is not None and used.runway.name == here.runway.name and used.ident != here.ident):
            self._assign(departure_runway=here.ident)
            self._takeoff_wait, self._takeoff_hold = here.ident, None  # cleared from here once it's read back and free
        return True

    def _release(self, t: float, facility: Facility, runway: str, *, answering: bool, correct: bool = False) -> None:
        """Tower's answer to a departure: cleared for takeoff, line up and wait, or hold short for traffic.

        A departure is only cleared onto an empty runway with nobody close on final. Landing traffic
        near the threshold holds it short; a runway still occupied with nobody arriving lets it line up
        behind. Tower keeps watching and clears it the moment the runway is free (``_takeoff_wait``).
        """
        st = self.state
        if not self._at_departure_runway(runway):
            # Still on the way to it: nobody is lined up or cleared from somewhere else. Asked, "continue taxi, hold
            # short"; tower then clears it once it gets there.
            if answering:
                self._takeoff_wait, self._takeoff_hold = runway, None
                # (Tower's "continue taxi, hold short runway 29" is the taxi clearance where none was given: moving off
                # the stand after it was "taxi without clearance")
                self._schedule(t, "tower.continue_hold_short", {"hold_short": runway}, facility,
                               clearance="taxi" if "taxi" not in st.clearances else None)
            return
        if self._takeoff_hold == "occupied" and not answering and not self._lined_up(runway):
            return  # told to line up: the takeoff clearance waits until it is lined up
        if not self._lined_up(runway) and (ahead := self.departures_ahead(runway)):
            # Others waiting in front at the hold line: their turn first (Kennedy's 04L cleared a departure for takeoff
            # still two back in the line, and took it away again a minute later). "Number 2 for departure".
            told = self._takeoff_wait == runway and (self._takeoff_hold or "").startswith("queue")  # (not again as it moves up)
            self._takeoff_wait, self._takeoff_hold = runway, f"queue{len(ahead)}"
            if answering or not told:
                n = len(ahead) + 1
                self._schedule(t, "tower.hold_short_number", {"hold_short": runway,
                                                               "message": Phrase(str(n), speech.number_words(n))},
                               facility, delay=answering)
            return
        if self._takeoff_hold is not None and self._takeoff_hold.startswith("queue"):
            self._takeoff_hold = None  # first in line now: on to the runway's own checks
        if self._takeoff_hold == "behind" or self.conditions.active("behind_landing", runway) is not None:
            return  # lining up behind the landing traffic: watched (``_watch_behind_landing``)
        blocked = self._departure_blocked(runway, lined_up=self._takeoff_hold == "occupied")
        if blocked is None and self._wake_hold(t, facility, runway, answering=answering):
            return  # behind a heavy just gone: the wake time first
        if blocked is None:
            self._takeoff_wait = self._takeoff_hold = None
            instruction, slots = self._vfr_takeoff(runway) if self._vfr else self._ifr_takeoff(runway)
            if instruction.startswith("tower.takeoff") and self._backtrack(runway):
                instruction, slots = "tower.takeoff_backtrack", {"runway": runway}
            if facility is not None and facility.controller in ("center", "departure", "approach"):
                # No tower here: the centre releases it ("cleared for takeoff" from Kansas City Center, at Claremore).
                instruction, slots = "common.released", {"runway": runway}
            # (Said another runway than the one it's at: put right with the clearance.)
            right = self._phrases([("you're at runway {runway}", {"runway": runway})]) if correct else None
            notes = [n for n in (right, self._wake_caution(runway, t, landing=False), self._no_delay(t, runway, self._arrival_beyond(runway)),
                                 self._caution_note(st.flight.origin, wind=True)) if n is not None]
            note = Phrase(", ".join(n.display for n in notes), ", ".join(n.spoken for n in notes)) if notes else None
            self._schedule(t, instruction, slots, facility, clearance="takeoff", delay=answering,
                           on_issue=lambda: self._assign(departure_runway=runway), note=note)
            return
        reason, target, miles = blocked
        if reason == "occupied" and not self._lined_up(runway) and (first := self._lands_first(runway, target)) is not None:
            # Lined up now, the arrival would be over the threshold before the departure could go (Punta Cana: lined up
            # behind a departing 787, its two minutes of wake to wait, and the A320 on a seven mile final sent around).
            reason, target, miles = "arrival", first[1], first[0]
        if reason == "arrival" and self._takeoff_hold == "occupied":
            return  # lined up already: it goes the moment the runway is free, not back to the hold line
        if self._takeoff_wait == runway and self._takeoff_hold == reason and not answering:
            return  # already told; still waiting for it to clear
        if reason == "occupied" and self._takeoff_hold == "occupied" and answering and self._lined_up(runway):
            # Lined up and waiting already, "ready for departure" again: hold position for the one ahead, not "line up
            # and wait" said to an aircraft on the runway (twice at Denver, the pilot answering "I'm already on 17L").
            kind = self._aircraft(target) if target is not None else None
            what, said = (f"{kind.display} ", f"{kind.spoken} ") if kind is not None else ("", "")
            message = Phrase(f"traffic {what}departing ahead", f"traffic {said}departing ahead")
            self._schedule(t, "tower.hold_position_traffic", {"message": message}, facility, delay=answering)
            return
        if reason == "occupied" and target is not None and not self._lined_up(runway) and self._not_rolling_yet(runway, target):
            # The one ahead only just on the runway, not rolling: nobody lined up right behind it ("a little too early for
            # line up and wait, that Jazz is still really close"). Watched, and lined up once it's on its way.
            self._takeoff_wait, self._takeoff_hold = runway, "ahead"
            if answering:
                words = Phrase("traffic departing ahead", "traffic departing ahead")
                self._schedule(t, "tower.hold_short_traffic", {"hold_short": runway, "message": words}, facility, delay=True)
            return
        if reason == "occupied" and self._conditional_behind_departure(t, facility, runway, target, answering=answering):
            return  # ICAO: "behind the departing ..., line up and wait behind"
        if reason == "arrival" and self._conditional_line_up(t, facility, runway, target, miles, answering=answering):
            return  # ICAO: "behind the landing ..., line up and wait behind"
        self._takeoff_wait, self._takeoff_hold = runway, reason
        if reason == "arrival":
            if self._held_since is None or self._held_since[0] != runway:
                self._held_since = (runway, t)
            kind = self._aircraft(target)
            what, said = (f"{kind.display} ", f"{kind.spoken} ") if kind is not None else ("", "")
            n = max(1, round(miles))
            message = Phrase(f"traffic {what}landing", f"traffic {said}landing") if miles < 0.5 else \
                Phrase(f"traffic {what}on {n} mile final", f"traffic {said}on a {speech.number_words(n)} mile final")
            self._schedule(t, "tower.hold_short_traffic", {"hold_short": runway, "message": message}, facility,
                           delay=answering)
        else:
            self._schedule(t, "tower.luaw_backtrack" if self._backtrack(runway) else "tower.luaw", {"runway": runway},
                           facility, clearance="line_up", delay=answering, on_issue=lambda: self._assign(departure_runway=runway))

    def _not_rolling_yet(self, runway: str, target: TrafficTarget) -> bool:
        """``target`` is at the start of ``runway``, lining up on it or stood there waiting to go."""
        geo = self.geometry(self.state.flight.origin)
        end = geo.end(runway) if geo is not None else None
        if end is None or not target.on_ground or target.gs_kt >= ROLLING_KT:
            return False
        x, y = geo.xy(target.lat, target.lon)
        ux, uy = math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true))
        along = (x - end.threshold[0]) * ux + (y - end.threshold[1]) * uy
        return along < AT_START_M and abs(((target.hdg_true - end.heading_true + 540) % 360) - 180) < 120

    def _lands_first(self, runway: str, ahead: TrafficTarget | None) -> tuple[float, TrafficTarget] | None:
        """An arrival on ``runway`` that will be at the threshold before a departure lined up now behind ``ahead`` (on
        the runway, going) could be off it: its miles and it, or None. Behind a heavier one, its wake time counts."""
        geo = self.geometry(self.state.flight.origin)
        end = geo.end(runway) if geo is not None else None
        if end is None:
            return None
        got = self._arrival_on(self.state.flight.origin, end.runway.name, LINE_UP_LOOK_NM)
        if got is None:
            return None
        miles, arrival = got
        wait = LINE_UP_ROLL_S  # the one ahead off the runway, then this one's own roll
        category = self._wake_of(ahead) if ahead is not None else ""
        if category and aircraft_size.heavier(category, self._own_wake()):
            wait += WAKE_DEPARTURE_S.get(category, 120.0)
        eta = miles / max(arrival.gs_kt, 100.0) * 3600.0
        return got if eta < wait + LINE_UP_SPARE_S else None

    def _arrival_beyond(self, runway: str) -> float | None:
        """An arrival on the departure runway's final just beyond the margin a takeoff waits for: its miles (the
        takeoff clearance then says "no delay"); None without one."""
        geo = self.geometry(self.state.flight.origin)
        end = geo.end(runway) if geo is not None else None
        if end is None:
            return None
        got = self._arrival_on(self.state.flight.origin, end.runway.name, DEPARTURE_ARRIVAL_NM + NO_DELAY_NM)
        return got[0] if got is not None and got[0] > DEPARTURE_ARRIVAL_NM else None

    def _backtrack(self, runway: str) -> bool:
        """Onto ``runway`` part way down it, with less of it ahead than a departure wants: back along it to the end and
        turned round there first. Not for a light aircraft, which goes from where it is."""
        own = self.state.aircraft
        geo = self.geometry(self.state.flight.origin)
        end = geo.end(runway) if geo is not None else None
        if own is None or end is None or not own.on_ground or self._own_wake() == "L":
            return False
        x, y = geo.xy(own.lat, own.lon)
        ux, uy = math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true))
        down = (x - end.threshold[0]) * ux + (y - end.threshold[1]) * uy  # how far down the runway it's joining it
        return down > BACKTRACK_FROM_M and end.runway.runway.length_m - down < BACKTRACK_LEFT_M

    def _ifr_takeoff(self, runway: str) -> tuple[str, dict[str, Any]]:
        """The takeoff clearance and what it says to fly (procedures.py): "RNAV to FACTS" on a US RNAV SID; the
        SID alone elsewhere; "fly runway heading" with no SID, or one flown by radar vectors (its published heading,
        "fly heading 250", where that's another). The SID's legs in the sim's navdata say which it is; without them,
        a first fix near the field in the plan is an RNAV SID's."""
        origin = self.state.flight.origin
        if self.cfg.sid and (self.region.icao or (origin or "").upper().startswith("C")):
            return "tower.takeoff_sid", {"runway": runway}  # ICAO and Canada: the SID says what to fly
        start = self._sid_start(runway)
        if start is not None and start.kind == "rnav" and start.fix:
            # KAYLN3 out of Detroit: a path from the runway, no heading ("on an RNAV SID, you're already on course").
            return "tower.takeoff_rnav", {"runway": runway, "fix": start.fix}
        if start is not None and start.kind == "pilot":
            return "tower.takeoff_sid", {"runway": runway}
        if start is not None and start.kind == "vectors" and start.heading is not None \
                and (own := self.state.aircraft) is not None and (geo := self.geometry(origin)) is not None \
                and (end := geo.end(runway)) is not None \
                and abs(((start.heading - self._magnetic(own, end.heading_true) + 540) % 360) - 180) > RUNWAY_HEADING_DEG:
            return "tower.takeoff_heading", {"runway": runway, "heading": start.heading}
        if start is None:
            sid = self.route.procedure(self.cfg.sid, "CLB") if self.cfg.sid else ()
            first = procedures.sid_first_fix(self.geometry(origin) if origin else None, sid)
            if first is not None:
                return "tower.takeoff_rnav", {"runway": runway, "fix": first.ident}
        return "tower.takeoff", {"runway": runway}

    def _sid_procedure(self):
        """The SID the flight is cleared on, as the sim's navdata has it (``DepartureProcedure``), or None."""
        if not self.cfg.sid:
            return None
        known = self._departures.get((self.state.flight.origin or "").upper(), ())
        return next((d for d in known if d.name.upper() == self.cfg.sid.upper()), None) \
                or next((d for d in known if procedures._same_sid(d.name, self.cfg.sid)), None)

    def _sid_start(self, runway: str) -> "procedures.SidStart | None":
        """How the SID the flight is cleared on starts from ``runway`` (``procedures.sid_start``); None: no SID, or its
        legs aren't known."""
        departure = self._sid_procedure()
        return procedures.sid_start(departure, runway) if departure is not None else None

    def _departure_blocked(self, runway: str, *, lined_up: bool = False) -> tuple[str, TrafficTarget, float] | None:
        """What stops a takeoff on ``runway`` now: ("arrival", aircraft, miles) for landing traffic close in on
        either end's final, ("occupied", aircraft, 0) for anything on the runway itself; None when it's free."""
        geo = self.geometry(self.state.flight.origin)
        end = geo.end(runway) if geo is not None else None
        if geo is None or end is None:
            return None
        occupied: TrafficTarget | None = None
        arriving: list[tuple[float, int, TrafficTarget]] = []
        ours = end.runway
        for target in self._traffic.values():
            if target.on_ground:
                # On it (where two runways cross, on either), or rolling along a runway that crosses it and about to
                # be on it: San Francisco's 737s rolling out on 28R across 01R, one 500 m ahead on the takeoff roll.
                if ours.contains(geo.xy(target.lat, target.lon)) or self._rolling_onto(geo, ours, target) is not None:
                    # (One lined up and still waiting before one on its way: nobody's lined up with that one there)
                    if occupied is None or not self._not_rolling_yet(runway, occupied):
                        occupied = target
                continue
            if target.alt_ft - geo.airport.elev_ft < OVER_RUNWAY_FT and (on := geo.runway_at(target.lat, target.lon, 60.0)) \
                    and on.name == end.runway.name:
                if self._climbing(target):
                    # Just lifted off (Seattle's 737 off 34R at 400 ft, climbing): a departure, not landing traffic.
                    # The next one lines up behind it.
                    occupied = occupied or target
                    continue
                # Over the threshold about to touch down (Lufthansa's 777 at 150 ft over 06L at Montreal): past
                # the final and not on the ground yet, but the runway is anything but free.
                arriving.append((0.0, target.object_id, target))
                continue
            final = geo.final_approach(target.lat, target.lon, target.hdg_true, max_distance_nm=OCCUPIED_ARRIVAL_NM)
            if final is not None and final.end.runway.name == end.runway.name and target.alt_ft - geo.airport.elev_ft < 3000:
                arriving.append((final.distance_nm, target.object_id, target))
            elif final is not None and target.alt_ft - geo.airport.elev_ft < 3000 and final.distance_nm <= CROSSING_ARRIVAL_NM \
                    and _runways_cross(final.end.runway, ours):
                arriving.append((final.distance_nm, target.object_id, target))  # landing across ours: it goes first
        closest = min(arriving, default=None)
        margin = LINED_UP_ARRIVAL_NM if lined_up else OCCUPIED_ARRIVAL_NM if occupied is not None else DEPARTURE_ARRIVAL_NM
        if closest is not None:
            # By the time it takes to be over the threshold, not its miles alone: a Cessna at 90 knots four miles out is
            # nearly three minutes away, a gap a departure goes in (Minneapolis held the pilot twenty minutes behind
            # slow light aircraft with "so much space" in front of each). Never closer than the miles for a jet.
            seconds = (LINED_UP_ARRIVAL_S if lined_up else OCCUPIED_ARRIVAL_S if occupied is not None else DEPARTURE_ARRIVAL_S)
            margin = min(margin, max(GAP_MIN_NM, max(closest[2].gs_kt, 60.0) * seconds / 3600.0))
        if closest is not None and closest[0] <= margin:
            return "arrival", closest[2], closest[0]
        return ("occupied", occupied, 0.0) if occupied is not None else None

    @staticmethod
    def _rolling_onto(geo: AirportGeometry, runway, target: TrafficTarget, horizon_s: float = ROLLING_ONTO_S) -> float | None:
        """Seconds until ``target``, rolling on the ground (a landing rollout, a takeoff) on another runway, is on
        ``runway``; None when it isn't heading onto it that soon."""
        if not target.on_ground or target.gs_kt < ROLLING_KT or runway.contains(geo.xy(target.lat, target.lon)):
            return None
        on = geo.runway_at(target.lat, target.lon)
        if on is None or on.name == runway.name:
            return None
        x, y = geo.xy(target.lat, target.lon)
        speed = target.gs_kt * KT_TO_MS
        ux, uy = math.sin(math.radians(target.hdg_true)), math.cos(math.radians(target.hdg_true))
        for step in range(1, int(horizon_s) + 1):
            if runway.contains((x + ux * speed * step, y + uy * speed * step), 10.0):
                return float(step)
        return None

    def _stop_takeoff(self, own: OwnshipState) -> bool:
        """On the takeoff roll, still slow, with an aircraft about to be on the runway ahead: "stop immediately".
        Above ``STOP_KT`` it's the pilot's to judge: stopping is the greater danger."""
        st = self.state
        tuned = st.comms.tuned
        if st.phase is None or P(st.phase) is not P.TAKEOFF or tuned is None or tuned.controller != "tower" \
                or not own.on_ground or own.gs_kt >= STOP_KT or "stop_takeoff" in st.flags:
            return False
        geo = self.geometry(st.flight.origin)
        runway = geo.runway_at(own.lat, own.lon) if geo is not None else None
        if geo is None or runway is None:
            return False
        here = runway.along_across(geo.xy(own.lat, own.lon))[0]
        ahead_sign = 1 if abs(((own.hdg_true - runway.ends[0].heading_true + 540) % 360) - 180) < 90 else -1
        for target in self._traffic.values():
            if not target.on_ground:
                continue
            xy = geo.xy(target.lat, target.lon)
            soon = 0.0 if runway.contains(xy) and target.gs_kt < RUNWAY_CLEAR_KT else self._rolling_onto(geo, runway, target)
            if soon is None:
                continue
            along = runway.along_across(xy)[0]
            if (along - here) * ahead_sign > 50.0:  # ahead of it, not behind
                st.flags.add("stop_takeoff")
                self._schedule(own.t, "tower.stop_takeoff", {}, tuned, delay=False, expects_readback=False)
                return True
        return False

    def _dest_context(self):
        """The position context with only a final at the destination: lined up with another airfield's runway on the
        way in (a seaplane base's 18W, south of Orlando) isn't the runway tower clears the flight to land on."""
        ctx = self.tracker.context
        if ctx.final is not None and ctx.final_airport not in (None, self.state.flight.destination):
            return replace(ctx, final=None, final_airport=None)
        return ctx

    def landing_runway(self, own: OwnshipState) -> str | None:
        """The runway the aircraft is landing on: the one it's lined up with, or was cleared for."""
        return self._landing_runway(own)

    def _landing_runway(self, own: OwnshipState) -> str | None:
        ctx = self._dest_context()
        assigned = self.state.assignments.arrival_runway
        if ctx.final is not None and ctx.final.distance_nm <= LINED_UP_NM:
            ident = ctx.final.end.ident
            # Parallel runways 800 ft apart: out on the approach, still "the one it was cleared for". Only
            # short final lined up on the other one is a real sidestep.
            parallel = assigned is not None and ident != assigned and ident.rstrip("LRC") == assigned.rstrip("LRC")
            if parallel and ctx.final.distance_nm > SIDESTEP_NM:
                return assigned
            return ident
        return assigned or (ctx.final.end.ident if ctx.final else None)

    def _traffic_on_runway(self, own: OwnshipState, runway: str) -> TrafficTarget | None:
        """An aircraft sitting on, or rolling down, the runway this one is about to land on."""
        geo = self.geometry(self.state.flight.destination)
        end = geo.end(runway) if geo is not None else None
        if geo is None or end is None:
            return None
        ux, uy = math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true))
        own_xy = geo.xy(own.lat, own.lon)
        for target in self._traffic.values():
            if not target.on_ground:
                continue
            on = geo.runway_at(target.lat, target.lon)
            if on is None or on.name != end.runway.name:
                continue
            x, y = geo.xy(target.lat, target.lon)
            dx, dy = x - end.threshold[0], y - end.threshold[1]
            along, lateral = dx * ux + dy * uy, abs(dx * uy - dy * ux)
            if lateral > end.runway.half_width:
                continue  # beside the pavement (LAX's 737 at a holding point by the 25R threshold): not on it
            if abs(((target.hdg_true - end.heading_true) % 360) - 180) < 45 and target.gs_kt >= RUNWAY_VACATING_KT:
                # Moving the other way down this runway, at any speed: a takeoff roll head-on (Fort Lauderdale, an A320
                # rolling on 10L as this one was cleared to land 28R, over it at 600 ft), never "getting off it".
                return target
            if target.gs_kt > RUNWAY_CLEAR_KT:
                continue  # rolling fast this way: airborne or off it before this one is there
            off_axis = abs(((target.hdg_true - end.heading_true + 540) % 360) - 180)
            if target.gs_kt >= RUNWAY_MOVING_KT and TURNING_OFF_DEG <= off_axis <= 180 - TURNING_OFF_DEG \
                    and (along > TURNING_OFF_CLEAR_M or math.hypot(own_xy[0] - end.threshold[0],
                                                                   own_xy[1] - end.threshold[1]) > TURNING_OFF_CLEAR_M):
                # Turning off at an exit, its nose already off the runway: off it long before this one gets there.
                # Lisbon's A320, 2 km down 20 and turning off at 9 knots, its middle just on the edge, had the user sent
                # around at three quarters of a mile ("traffic was barely on the runway, that isn't a go around").
                continue
            if along > LANDING_ZONE_M and target.gs_kt >= RUNWAY_VACATING_KT:
                continue  # rolling out well down the runway (Las Vegas's A321, 2 km on at 40 kt): off it in time
            away = abs(((target.hdg_true - end.heading_true + 540) % 360) - 180) < 45
            if away and target.gs_kt >= RUNWAY_VACATING_KT and own.gs_kt > 30:
                # Where it will be as this one crosses the threshold: landed traffic ahead rolling on, that far down
                # the runway by then, is the spacing a controller works to (FAA 3-10-3). A 737
                # 1,500 m down 26L at 40 kt, this flight 0.86 nm out, was sent around for it.
                to_threshold_s = math.hypot(own_xy[0] - end.threshold[0], own_xy[1] - end.threshold[1]) / (own.gs_kt * KT_TO_MS)
                if along + target.gs_kt * KT_TO_MS * to_threshold_s >= LANDING_BEHIND_M:
                    continue
            return target
        return None

    def _runway_conflict(self, own: OwnshipState) -> bool:
        """Short final with somebody still on the runway: send this one around.

        Tower's whole job at this moment. Landing over the top of a stationary aircraft is the one
        thing a controller is there to prevent, and the sim's traffic is right there in the data.
        """
        st, ctx, t = self.state, self.tracker.context, own.t
        tuned = st.comms.tuned
        if tuned is None or tuned.controller != "tower" or own.on_ground or self._going_around:
            return False
        if P(st.phase) not in (P.APPROACH, P.LANDING) or ctx.final is None or ctx.final.distance_nm > GO_AROUND_NM:
            return False
        runway = self._landing_runway(own)
        occupant = self._traffic_on_runway(own, runway) if runway is not None else None
        if occupant is None:
            return False
        if occupant.object_id in self._seen_airborne and occupant.gs_kt >= RUNWAY_MOVING_KT \
                and ctx.final.distance_nm > GO_AROUND_LATE_NM:
            # Landed, still rolling, slowing to turn off: given its chance to (Zurich's A321 was off the runway ten seconds after
            # "go around, traffic on the runway" at 1.3 miles, and the pilot landed on an empty runway)
            return False
        self._scheduled = [s for s in self._scheduled if s.instruction_id != "tower.land"]
        geo = self.geometry(st.flight.destination)
        altitude = int(math.ceil((((geo.airport.elev_ft if geo else 0) + 2000) / 100)) * 100)
        self._going_around, self._go_around_t = True, self._t
        self._assign(heading=None)  # runway heading now, not the intercept heading from before
        self._heading_given = None
        self._vector_leg = self._vector_side = None
        self._vectors_named = False
        st.flags.discard("approach_tower")
        for kind in ("approach", "landing"):
            st.clearances.pop(kind, None)
        st.pending = None
        radar = self.facility("approach") or self._center()
        # Said in two: "go around" alone first, then the way to fly it a few seconds later ("too much pressure at once"
        # with the whole of it in one call, just as the aircraft has to be flown away from the runway)
        self._schedule(t, "tower.go_around_now", {}, tuned, delay=False, expects_readback=False)
        if radar is not None:  # and back to approach for another go, as after any go-around
            self._schedule(t, "tower.go_around_climb_contact", {"altitude": altitude, "station": radar.station,
                                                                "frequency": radar.mhz}, tuned, delay=False,
                           handoff_to=radar, on_issue=lambda: self._assign(altitude_ft=altitude),
                           after_s=GO_AROUND_THEN_S)
        else:
            self._schedule(t, "tower.go_around_climb", {"altitude": altitude}, tuned, delay=False,
                           on_issue=lambda: self._assign(altitude_ft=altitude), after_s=GO_AROUND_THEN_S)
        return True

    def _untowered_arrival(self) -> bool:
        """Arriving at a field with no tower: its pilots announce themselves (a CTAF, or the field's radio station)."""
        dest = self.state.flight.destination
        return bool(dest) and self._arriving and self.geometry(dest) is not None and not self._staffed(dest, "tower")

    @staticmethod
    def _asks_to_land(interp: Interpretation) -> bool:
        words = (interp.text or "").lower()
        return interp.intent in ("report_final", "request_landing") or (
            "land" in words and interp.intent in ("request_runway", "request_ifr_clearance", "other", "checkin"))

    def _field_radio(self) -> Facility | None:
        """The destination's own radio (Tarama Radio 118.6: a flight service station, an AFIS), from the sim's data."""
        dest = self.state.flight.destination
        geo = self.geometry(dest)
        if geo is None:
            return None
        freqs = [f for f in geo.airport.frequencies if f.kind in ("fss", "afis", "unicom", "ctaf")]
        if not freqs:
            return None
        f = freqs[0]
        name = self._airport_name(dest)
        return Facility("radio", f"{name} Radio", f.mhz, dest)

    def _advisory(self, t: float, own: OwnshipState, facility: Facility) -> None:
        """Established for a field with no tower: the wind, and the pilot sent to the field's radio where it has one,
        else the advisory frequency, to land on their own say."""
        wind = self._surface_wind(own, self.state.flight.destination)
        radio = self._field_radio()
        self.state.flags.add("advisory")
        if radio is not None:
            self._schedule(t, "approach.handoff_radio", {"wind": wind, "station": radio.station, "frequency": radio.mhz},
                           facility, delay=True)
        else:
            self._schedule(t, "approach.advisory", {"wind": wind}, facility, delay=True, expects_readback=False)

    def _not_with_tower(self, own: OwnshipState) -> bool:
        """Short final, still on approach's frequency, no landing clearance: told to contact tower and didn't, or
        never told. Approach sends the flight around rather than let it land unannounced (a flight that flew its own
        way in landed without a word from anybody), once."""
        st, ctx, t = self.state, self.tracker.context, own.t
        tuned = st.comms.tuned
        if tuned is None or not self._works_approach(own) or own.on_ground or self._going_around or "emergency" in st.flags:
            return False
        if self._untowered_arrival():
            return False  # no tower there: nobody clears anyone to land (Tarama: "go around, you're not cleared to land", twice)
        if P(st.phase) is not P.LANDING or "landing" in st.clearances or ctx.final is None \
                or ctx.final.distance_nm > GO_AROUND_NM or "not_with_tower" in st.flags:
            return False
        handoff = self._last_handoff
        done = st.read_back
        if handoff is not None and handoff[2].controller == "tower" and done is not None \
                and done.controller == tuned.controller and t - handoff[0] <= TOWER_SWITCH_S:
            return False  # sent to tower a moment ago and read it back: switching now
        st.flags.add("not_with_tower")
        geo = self.geometry(st.flight.destination)
        altitude = int(math.ceil((((geo.airport.elev_ft if geo else 0) + 2000) / 100)) * 100)
        self._going_around, self._go_around_t = True, self._t
        self._assign(heading=None)
        self._heading_given = None
        self._vector_leg = self._vector_side = None
        self._vectors_named = False
        st.flags.discard("approach_tower")
        st.clearances.pop("approach", None)
        st.pending = None
        self._schedule(t, "approach.go_around_no_clearance", {"altitude": altitude}, tuned, delay=False,
                       on_issue=lambda: self._assign(altitude_ft=altitude))
        return True

    def _traffic_ahead(self, own: OwnshipState, runway: str | None) -> tuple[float, TrafficTarget] | None:
        """The nearest aircraft still in the air on the same final, closer in than this one: (its miles out, it)."""
        ctx = self.tracker.context
        geo = self.geometry(self.state.flight.destination)
        end = geo.end(runway) if geo is not None and runway else None
        if end is None or ctx.final is None:
            return None
        ahead = []
        for target in self._traffic.values():
            if target.on_ground or target.alt_ft - geo.airport.elev_ft > own.alt_msl_ft - geo.airport.elev_ft + SEQUENCE_ALT_FT:
                continue
            if target.gs_kt < SEQUENCE_MIN_KT:
                continue  # standing still: parked a few feet up, not landing ahead
            their_final = geo.final_approach(target.lat, target.lon, target.hdg_true)
            if their_final is not None and their_final.end.ident == end.ident and their_final.distance_nm < ctx.final.distance_nm:
                ahead.append((their_final.distance_nm, target.object_id, target))
        if not ahead:
            return None
        distance, _, target = min(ahead)
        return distance, target

    def _sequence_on_final(self, own: OwnshipState) -> bool:
        """Where this aircraft fits in the landing order: "number two, follow the 737 on a four mile final"."""
        st, ctx, t = self.state, self.tracker.context, own.t
        tuned = st.comms.tuned
        if tuned is None or tuned.controller != "tower" or own.on_ground or "sequenced" in st.flags:
            return False
        if P(st.phase) not in (P.APPROACH, P.LANDING) or ctx.final is None or ctx.final.distance_nm > SEQUENCE_NM:
            return False
        last_pilot = st.comms.last_pilot_t if st.comms.last_pilot_t is not None else -math.inf
        if last_pilot < self._tuned_t and t - self._tuned_t < CHECK_IN_WAIT_S:
            return False  # the pilot checks in first: the tower called as the frequency was tuned, before a word to it
        runway = self._landing_runway(own)
        geo = self.geometry(st.flight.destination)
        end = geo.end(runway) if geo is not None and runway else None
        if end is None:
            return False
        ahead = []
        for target in self._traffic.values():
            if target.on_ground or abs(target.alt_ft - own.alt_msl_ft) > SEQUENCE_ALT_FT:
                continue
            if target.gs_kt < SEQUENCE_MIN_KT:
                continue  # standing still is no arrival: a parked aircraft the sim calls airborne, a few feet up
            their_final = geo.final_approach(target.lat, target.lon, target.hdg_true)
            if their_final is not None and their_final.end.ident == end.ident \
                    and their_final.distance_nm < ctx.final.distance_nm:
                ahead.append((their_final.distance_nm, target.object_id, target))
        if not ahead:
            return False
        st.flags.add("sequenced")
        # The one right in front of it, and its own place in the line: with an A350 over the numbers and an A320 four
        # miles ahead it was "number two, follow the A350 on a one mile final".
        distance, _, target = max(ahead)
        place = speech.number_words(min(len(ahead), 8) + 1)
        self._follow(t, target, runway)
        kind = self._aircraft(target) or Phrase("traffic", "traffic")
        miles = max(1, round(distance))
        display = f"number {place}, follow the {kind.display} on a {miles} mile final"
        spoken = f"number {place}, follow the {kind.spoken} on a {speech.number_words(min(miles, 99))} mile final"
        if "landing" in st.clearances:
            # Cleared already, and then somebody's ahead on the same final (the sim put an A321 on a two mile final
            # after Heathrow had cleared this flight): the clearance is taken back, given again once they're off.
            st.clearances.pop("landing", None)
            display, spoken = display + ", continue", spoken + ", continue"
        self._schedule(t, "tower.sequence", {"message": Phrase(display, spoken)}, tuned, delay=False,
                       expects_readback=False)
        return True

    def _altitude_check(self, own: OwnshipState) -> bool:
        """Level at the assigned altitude, then drifting 300 ft off it for 15 s: "check altitude"."""
        st, t = self.state, own.t
        if "emergency" in st.flags:
            return False  # an aircraft in trouble is not chased about its altitude
        assigned = st.assignments.altitude_ft
        if assigned is None or "approach" in st.clearances or P(st.phase) not in (P.DEPARTURE, P.CRUISE, P.ARRIVAL):
            self._deviation_since = None
            return False
        if self._via_floor is not None and assigned == self._via_floor:
            return False  # descending via the arrival: its own restrictions set the altitudes, not one number
        if "descend" not in st.flags and (P(st.phase) is P.ARRIVAL or P(st.phase) is P.CRUISE and own.vs_fpm < -300) \
                and self._descent_due(own, lead_min=EARLY_DESCENT_MIN):
            return False  # starting down with the descent still to come: the answer is the descent, not "check"
        off = abs(own.alt_indicated_ft - assigned)
        if off <= 200:
            st.flags.add(f"reached:{assigned}")
            self._deviation_since = None
            return False
        if f"reached:{assigned}" not in st.flags or off <= 300:
            return False  # still climbing or descending to it
        if self._deviation_since is None:
            self._deviation_since = t
        if t - self._deviation_since < 15 or t - self._altitude_checked_t < 180 or st.comms.tuned is None:
            return False
        self._altitude_checked_t = t
        checks = self._altitude_checks.get(assigned, 0)
        self._altitude_checks[assigned] = checks + 1
        if P(st.phase) is P.ARRIVAL and own.alt_indicated_ft < assigned and self._works_approach(own) \
                and (plan := self._arrival_plan(own)) is not None:
            # Under the altitude approach gave, on the way in: the descent it would have given (where the ground
            # allows), not "check altitude" to climb back. San Juan held a flight at 11,000 thirty miles out and told it
            # twice to go back up.
            floor = max(plan["approach_alt"], self._terrain_floor(own, own.hdg_true) or 0, self._pattern_floor(own, plan) or 0)
            lower = max(floor, int(math.ceil(own.alt_indicated_ft / 1000.0) * 1000))
            if lower <= assigned - 1000:
                self._schedule(t, "common.descend", {"altitude": lower}, st.comms.tuned, delay=False,
                               on_issue=lambda: self._assign(altitude_ft=lower))
                return True
        if own.alt_indicated_ft > assigned and st.comms.tuned.controller in ("departure", "center", "approach") \
                and self._terrain_climb(own, st.comms.tuned, self._minimum_here(own)):
            # Above an altitude under the terrain's minimum: cleared up out of it, not sent back down into it (Denver's
            # departure said "check altitude, maintain 9,000" twice under a 10,100 ft minimum).
            return True
        if checks < ALTITUDE_CHECKS:
            self._schedule(t, "common.check_altitude", {"altitude": assigned}, st.comms.tuned, delay=False)
            return True
        # Told twice and still going. A controller doesn't keep repeating it for the rest of the flight:
        # one climbing on up toward the filed level gets that level, so the clearance matches what the
        # radar shows; anything else is written up once and left alone.
        cruise = st.assignments.cruise_ft or st.flight.cruise_ft
        if checks == ALTITUDE_CHECKS and cruise and assigned < own.alt_indicated_ft < cruise + 200 and own.vs_fpm > 300:
            self._schedule(t, "common.climb", {"altitude": cruise}, st.comms.tuned, delay=False,
                           on_issue=lambda: self._assign(altitude_ft=cruise))
            self._deviation_since = None
            return True
        if checks == ALTITUDE_CHECKS:
            self._pending_alerts.append(self._alert(t, "altitude_deviation", f"{int(own.alt_indicated_ft)} ft, assigned {assigned}"))
        return False

    def _heading_check(self, own: OwnshipState) -> bool:
        """A heading given and not flown (San Diego: "turn left heading 100", and the aircraft kept going its own way):
        "check heading", twice at most for one heading. A pilot turning onto it, or a heading that's been replaced,
        is left alone."""
        st, t = self.state, own.t
        given = self._heading_given
        if given is None or st.assignments.heading != given[1] or "approach" in st.clearances or own.on_ground \
                or st.pending is not None or st.comms.tuned is None or st.comms.tuned.controller not in ("approach", "departure", "center"):
            self._heading_off_since = None
            return False
        since, heading, checks = given
        off = abs(((own.hdg_mag - heading + 540) % 360) - 180)
        last, self._heading_off_last = getattr(self, "_heading_off_last", None), (t, off)
        turning = last is not None and 0 < t - last[0] <= 5.0 and (last[1] - off) / (t - last[0]) >= 0.5
        if t - since < HEADING_TURN_S or off <= HEADING_OFF_DEG or turning:
            # (Turning onto it: left alone. "Verify heading, fly heading 127" came with the aircraft in the turn: "bro
            # chill we are turning to 127".)
            self._heading_off_since = None
            return False
        if self._heading_off_since is None:
            self._heading_off_since = t
        if t - self._heading_off_since < HEADING_OFF_S or checks >= HEADING_CHECKS:
            return False
        self._heading_given = (t, heading, checks + 1)  # and the pilot gets time to turn again
        self._heading_off_since = None
        self._schedule(t, "common.check_heading", {"heading": heading}, st.comms.tuned, delay=False)
        return True

    def _can_call(self, t: float, own: OwnshipState) -> bool:
        st = self.state
        if st.pending is not None or self._scheduled or self._transmitting(t):
            return False
        last = max(x for x in (st.comms.last_atc_t, st.comms.last_pilot_t, -math.inf) if x is not None)
        return t - last >= self.cfg.min_gap_s

    # --- pilot transmissions -----------------------------------------------------------------------

    def for_the_ramp(self, ev: Transcript) -> bool:
        """Said on the ground crew's frequency, with no real controller on it: theirs (localtc.ground), not ATC's."""
        if self.ramp_mhz is None:
            return False
        own = self.state.aircraft
        mhz = self._tx_mhz if self._tx_mhz is not None else (own.mhz_of(ev.radio) if own else None)
        return on_ramp(mhz, self.ramp_mhz) and self._facility_for(mhz) is None

    def _on_pilot(self, ev: Transcript) -> list[BusEvent]:
        if self.for_the_ramp(ev):
            return []
        self._answering = True  # whatever is scheduled now answers the pilot, and goes out even with the sim paused
        self._interp, self._not_used = None, []
        before = len(self._scheduled)
        try:
            out = self._answer_pilot(ev)
            replies = [item for item in self._scheduled[before:] if item.reply]
            out += self._word_replies(replies, ev)
        finally:
            self._answering = False
        decision = self._decision(ev, replies)
        return out + [decision] + self._model_timeouts(out, ev.t) + self._model_rejections(out, decision)

    def _model_rejections(self, out: list[BusEvent], decision: AtcDecision) -> list[BusEvent]:
        """An ``llm_rejected`` alert whenever the model's words for a reply were turned away and ATC said something
        else: never silently. A reading of the call the checks turned away, where the grammar read it instead and
        the reply was still the model's to word, is in the decision's record (``AtcDecision.fallback``) and the
        radio log, not an alert: the pilot heard the model either way. (Timeouts have their own alert.)"""
        turned_away = any(isinstance(o, LlmExchange) and o.outcome == "invalid" for o in out)
        if not turned_away or not self._not_used:
            return []
        return [self._alert(decision.t, "llm_rejected", "; ".join(self._not_used))]

    @property
    def llm_mode(self) -> str:
        """How much ATC leans on the language model (``[llm] mode``): scripted, semi, mostly_llm, llm, or off."""
        return getattr(self.interpreter, "mode", "off")

    def _word_replies(self, replies: list[_Scheduled], ev: Transcript) -> list[BusEvent]:
        """The model's words for the script's replies, where the mode has the model word them: every reply (llm), or
        the replies to a call the model read (mostly_llm). Each is checked to say what the script decided, all of it
        and nothing more (``phrase.check_reworded``); what fails is said in the template's words, and why is kept."""
        mode, interp = self.llm_mode, self._interp
        if self.phraser is None or not replies or interp is None or mode not in ("mostly_llm", "llm"):
            return []
        understood = [x for x in interp.exchanges if getattr(x, "purpose", "") == "understand"]
        if mode == "mostly_llm" and not understood:
            return []  # the script was sure it's routine, and answered it
        if understood and understood[-1].outcome in ("timeout", "error"):
            if any(item.worded_by == "template" and item.instruction_id not in NO_REWORD for item in replies):
                self._not_used.append("the script's words, not the model's: it had just failed to answer in time")
            return []  # it just ran out of time (or isn't there): another call would too, and the pilot is waiting
        callsign = self._callsign()
        callsigns = tuple({speech.callsign_display(callsign), speech.callsign_display(callsign.short), callsign.ident})
        out: list[BusEvent] = []
        for item in replies:
            if item.worded_by != "template" or item.instruction_id in NO_REWORD:
                continue
            body = self._reply_body(item)
            if body is None:
                continue
            text, exchanges = self.phraser.reword(pilot=self._said_text or ev.text, scripted=body, callsigns=callsigns,
                                                  t=ev.t, trigger=interp.trigger or "", persona=self._persona(item.facility),
                                                  language=self.library.language)
            out += exchanges
            if text is None:
                last = exchanges[-1] if exchanges else None
                why = (f"{last.outcome}: {last.detail}" if last.detail else last.outcome) if last is not None else "no answer"
                self._not_used.append(f"the model's words for {item.instruction_id} were turned away ({why}); ATC said "
                                      "the same in the script's words")
                continue
            item.worded = Phrase(text, spoken_as(text, self._slot_forms(item.slots)))
            item.worded_by = "model"
        return out

    def _reply_body(self, item: _Scheduled) -> str | None:
        """What the template says for ``item`` after the callsign (the first of its wordings), or None when it
        doesn't start with the callsign (then it's left as it is)."""
        callsign = self._callsign()
        if item.facility.controller in self.state.comms.contacted and not callsign.is_airline:
            callsign = callsign.short
        try:
            rendered = self.library.render(item.instruction_id, {**item.slots, "callsign": callsign},
                                           controller=item.facility.controller, choose=lambda n: 0)
        except Exception:
            return None
        head = speech.callsign_display(callsign) + ", "
        if not rendered.text.startswith(head):
            return None
        return rendered.text[len(head):].rstrip(" .") or None

    @staticmethod
    def _slot_forms(slots: dict[str, Any]) -> list[tuple[str, str]]:
        """(display, spoken) for each value a reply carries: how the voice says the model's words for it."""
        from localtc.atc_core.phraseology.slots import SLOTS

        forms: list[tuple[str, str]] = []
        for name, value in slots.items():
            slot = SLOTS.get(name)
            if slot is None or name == "callsign" or not isinstance(value, slot.value_type):
                continue
            try:
                forms.append((slot.display(value), slot.spoken(value)))
                if name == "taxi_route":
                    forms += [(str(part), speech.taxi_route((part,))) for part in value]
            except Exception:
                continue
        return forms

    def _decision(self, ev: Transcript, replies: list[_Scheduled]) -> AtcDecision:
        """The record of how this call was answered (``AtcDecision``)."""
        interp = self._interp
        not_used = ([interp.fallback] if interp is not None and interp.fallback else []) + self._not_used
        model = interp.model_read if interp is not None else ""
        return AtcDecision(
            t=ev.t, pilot=ev.text, mode=self.llm_mode, trigger=(interp.trigger or "") if interp is not None else "",
            grammar=(interp.grammar_read or reading(interp)) if interp is not None else "",
            model=model, used="model" if interp is not None and interp.source == "llm" else "grammar",
            decision=", ".join(item.instruction_id for item in replies),
            wording=", ".join(item.worded_by for item in replies), fallback="; ".join(not_used),
        )

    def _model_timeouts(self, out: list[BusEvent], t: float) -> list[BusEvent]:
        """An ``llm_timeout`` alert whenever the language model ran out of time on the pilot's call: the app says so
        (the pilot should know why ATC answered the way it did, and that the timeouts can be raised)."""
        missed = [o for o in out if isinstance(o, LlmExchange) and o.outcome == "timeout"]
        if not missed:
            return []
        waited = max(o.latency_ms for o in missed) / 1000
        what = "wording a reply" if all(o.purpose in ("phrase", "reword") for o in missed) else "reading your call"
        if any(isinstance(o, AtcThinking) and o.busy for o in out):
            patience = getattr(self.interpreter, "patience_s", None)
            more = f" (up to {patience:.0f} s)" if patience else ""
            detail = f"no answer {what} in {waited:.0f} s; asking it once more{more}"
        else:
            detail = f"no answer {what} in {waited:.0f} s; ATC answered without it"
        return [self._alert(t, "llm_timeout", detail)]

    def _call_again(self, t: float, tuned: Facility, unsaid: list[_Scheduled]) -> Transcript | None:
        """The pilot's call heard on the frequency just left, as if made on ``tuned``'s: the old controller's reminder
        ("contact Denver Departure 126.1") still unsaid, and the pilot now on the frequency it named. "Denver Departure,
        with you climbing 9,000" was said a moment before the switch, and departure never heard a check-in: no radar
        contact and no climb for fourteen minutes, kept at 9,000 under the mountains' minimum."""
        early, self._called_early = self._called_early, None
        if early is None:
            return None
        said_t, ev, to = early
        if t - said_t > CALLED_EARLY_S or to.station != tuned.station \
                or not any(s.handoff_to is not None and s.handoff_to.station == to.station for s in unsaid):
            return None
        self._tx_mhz = None  # heard on the frequency now tuned
        return msgspec.structs.replace(ev, t=round(t, 1))

    def _answer_pilot(self, ev: Transcript) -> list[BusEvent]:
        st, t = self.state, ev.t
        st.comms.last_pilot_t = t
        own = st.aircraft
        mhz = self._tx_mhz if self._tx_mhz is not None else (own.mhz_of(ev.radio) if own else None)
        facility = self._facility_for(mhz) if mhz is not None else None
        if st.pending is not None and mhz is not None and facility is not None and facility.controller != st.pending.controller:
            # One frequency, two controllers (ground also works clearance delivery; KPHX approach also
            # lists departure's frequency): the one waiting for a readback is the one listening.
            issued = st.issued.get(st.pending.instruction_id)
            waiting = issued.facility if issued is not None else self.facility(st.pending.controller)
            if waiting is not None and waiting.matches(mhz):
                facility = waiting
        pending = st.pending if st.pending is not None and facility is not None and st.pending.controller == facility.controller else None
        if facility is None:
            st.exchanges.append(Exchange(t, "pilot", None, ev.text, None))
            where = f"{mhz:.3f}" if mhz is not None else "an unknown frequency"
            return [self._alert(t, "no_atc_on_frequency", f"no LocalTC controller on {where}; transmission not answered")]
        just_left = self._last_handoff is not None and self._last_handoff[1] == facility \
            and own is not None and own.t - self._last_handoff[0] <= LEFT_BEHIND_S
        if facility not in self.facilities and facility.controller in ("center", "departure", "approach") \
                and facility != st.comms.expected and facility != self._sector and not just_left and pending is None \
                and (right := next((f for f in (st.comms.expected, self._sector, self.current_center())
                                    if f is not None and not self._out_of_reach(f)), None)) is not None \
                and right.station != facility.station and "emergency" not in st.flags:
            # A controller left behind, called again: sent on to the one working the flight now.
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            self._schedule(t, "common.contact", {"station": right.station, "frequency": right.mhz}, facility,
                           handoff_to=right)
            return []
        if pending is not None and ".handoff_" in pending.instruction_id and own is not None and not own.on_ground \
                and (to := st.comms.expected) is not None and to.station != facility.station \
                and not frequencies(normalize(ev.text), to.mhz) \
                and not any(tok.kind == "number" and "." in tok.text for tok in normalize(ev.text)) \
                and "emergency" not in st.flags:
            # (A frequency in it, even half heard, is the readback: "Departure 12.42" for 120.42 was answered with the
            # handoff word for word, never checked or corrected.)
            # Handed on, and the pilot calls with something else on the old frequency ("airborne" to the tower that
            # said "contact Milan Radar Departure"): the handoff said again, not "say again".
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            self._schedule(t, "common.contact", {"station": to.station, "frequency": to.mhz}, facility, handoff_to=to)
            self._called_early = (t, ev, to)
            return []
        if facility.controller == "ground" and own is not None and own.on_ground and not self._arriving \
                and (gone := self._handed_off_from(facility)) is not None and gone.controller == "tower" \
                and "takeoff" not in st.clearances \
                and any(m.intent in ("ready_to_taxi", "request_taxi_parking", "request_pushback", "request_return")
                        for m in match_intents(normalize(ev.text))):
            # Sent to tower and still asking ground for a taxi ("disregard, request taxi", "no, we'd like to request a
            # taxi"): ground's after all. It was "contact tower" three times over. (Ground's by name: Calgary's 121.3 is
            # clearance delivery's too.)
            st.comms.expected, self._last_handoff = facility, None
            st.flags.discard("handoff_tower")
        if pending is None and self._handed_off_from(facility) is not None and "emergency" not in st.flags \
                and not any(m.intent == "emergency" for m in match_intents(normalize(ev.text))) \
                and not self._repeats_readback(ev.text, facility, mhz, t):  # ("Tower 119.9" once more: no reminder)
            # The pilot is still on the old frequency after reading back the handoff: send them again,
            # whatever they said. Nothing else on this frequency is theirs to ask for any more.
            new = self._handed_off_from(facility)
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            self._schedule(t, "common.contact", {"station": new.station, "frequency": new.mhz}, facility,
                           handoff_to=new, expects_readback=False)  # already read back once: just the reminder
            self._called_early = (t, ev, new)
            return []
        if (heard := self._reach(facility, own)) is not None and not heard.in_range:
            # Out of radio range: nobody hears it. Said once (a minute apart) so the pilot knows why it's quiet.
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            if t - self._range_told.get(facility.station, -math.inf) >= RANGE_TOLD_S:
                self._range_told[facility.station] = t
                return [self._alert(t, "out_of_range", f"{facility.station} is {heard.distance_nm:.0f} nm away; "
                                                       f"its radio reaches about {heard.range_nm:.0f} nm at this altitude")]
            return []
        if (asked := self._callsign_asked) is not None and asked[1] == facility and t - asked[0].t <= CALLSIGN_ASKED_S \
                and len(rest := without_callsign(said := normalize(ev.text), self._callsign())) < len(said) \
                and len(rest) <= 2:  # the callsign, and little or nothing else
            # "Station calling, say again your callsign" -- "United 1596": it was this flight. The call it made is
            # answered now, not the callsign on its own.
            self._callsign_asked = None
            ev = msgspec.structs.replace(ev, text=f"{ev.text.rstrip(' .')}, {asked[0].text}",
                                         confidence=asked[0].confidence)
            return self._answer_pilot(ev)
        if self.cfg.callsign_check and ev.source != "copilot":
            verdict = judge_callsign(normalize(ev.text), self._callsign())
            if verdict == "other" and self._talking_about_another_flight(ev.text, facility, t):
                verdict = "ours"
            if verdict == "close" and pending is None and not self._close_callsign_taken(ev.text):
                # One digit off ("Frontier 1649" for 1629) and nobody around flies that number: speech-to-text, not
                # another flight. Answered as this flight's, with its callsign said right.
                verdict = "ours"
            if verdict == "other" or (verdict == "close" and pending is None):
                # Somebody else's callsign ("Westjet 452", "Air Canada 452"), or one slip away from ours on a call
                # that would start something: not answered as this flight's. A readback, which the controller is
                # waiting for from this flight, is taken with a near-miss callsign.
                st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
                self._callsign_asked = (ev, facility)  # if it was this flight after all, its call is answered then
                self._schedule(t, "common.station_say_again", {"station": facility.station}, facility, expects_readback=False)
                return []
        if CONFIRM_WORDS & set(re.findall(r"[a-z]+", ev.text.lower())):
            answer = self._confirm_query(ev.text, facility, mhz, t, pending)
            if answer is not None:  # "just to confirm, taxi to 06L?": affirmative, or negative with the right value
                st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
                return answer
        if REJECTED_TAKEOFF.search(ev.text) and facility.controller == "tower" and st.aircraft is not None \
                and st.aircraft.on_ground:
            # "We have a rejected takeoff, vacating left onto Juliet": tower answers, and the takeoff clearance is
            # gone (it named 17R just read back, was taken for that readback again, and went unanswered).
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            return self._rejected_takeoff(ev.text, facility, t)
        if pending is None and self._repeats_readback(ev.text, facility, mhz, t):
            # The pilot read it back again (maybe didn't hear "readback correct"): nothing to add.
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            return []
        if pending is None and self._echoes_atc(ev.text, facility, t):
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            return []
        if (tail := self._tail_asked(ev.text, facility, t)) is not None:
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            if tail == "?":
                self._tail_query_t = t
                self._schedule(t, "common.info", {"message": self.library.say("tail_which")}, facility, expects_readback=False)
                return []
            self._tail_query_t = -math.inf
            self._pushback(t, facility, own, tail=tail)
            return []
        if pending is not None and pending.instruction_id in DIRECTS and CANT_DIRECT.search(ev.text) \
                and not re.search(r"\b(?:say again|repeat|copy|hear|understand)\b", ev.text, re.I):  # (not heard: said again)
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            self._direct_refused(ev.text, pending, facility, t, own)
            return []
        if (words := set(re.findall(r"[a-z']+", ev.text.lower()))) & CANCEL_WORDS:
            if (done := self._cancel_request(ev.text, words, facility, t)) is not None:
                st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
                return done
        if CUT_OFF.search(ev.text) and pending is None:
            # "That's all we're asking but sh-": the transmission was cut off. Whatever it was going to say, ATC
            # didn't get it (the model answered the half with the runway in use and "parallel landings").
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            self._schedule(t, "common.say_again", {}, facility, expects_readback=False)
            return []
        if pending is not None and pending.nudged and READ_YOU.search(ev.text):
            # "Loud and clear" to ATC's own "how do you read?": the instruction follows (``NUDGE_REPLY_S``). It got
            # "say again", three times, and the copilot answered "loud and clear" each time.
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, None))
            return []
        if pending is not None and (acked := self._handoff_acknowledged(ev.text, pending, t)
                                    or self._crossing_acknowledged(ev.text, pending)) is not None:
            st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, acked))
            return self._on_readback(acked, facility, t)
        interp = self.interpreter.interpret(ev.text, pending, self._interpret_context(facility, t, ev.confidence))
        if interp.kind == "unknown" and (topic := question_topic(ev.text)) is not None:
            # Without the language model: "request frequency for tower" is still clearly a question.
            interp = replace(interp, kind="request", intent="question", values={"topic": topic}, needs_fallback=False)
        if interp.kind != "readback" and (asked := FREQUENCY_CHANGE.search(ev.text)) is not None \
                and CONTROLLER_WORDS.get(asked.group(1).lower()) not in (None, facility.controller):
            # "NBV on the ILS, requesting radio to the tower": a frequency change, not a request for the ILS ("roger,
            # expect ILS runway 13", and the pilot switched to tower unasked).
            interp = replace(interp, kind="request", intent="question", values={"topic": "frequency"}, needs_fallback=False)
        if self._first_call_after_landing(interp, facility, pending, ev.text):
            # "Ground, good evening, NBV on Charlie": landed, off the runway, calling ground for the first time. That
            # call is for the taxi in; it got "copy that", and the pilot had to ask for the taxi again.
            interp = replace(interp, kind="request", intent="request_taxi_parking", needs_fallback=False)
        if (short_of := self._holding_on_the_way_in(interp, ev.text, own)) is not None:
            interp = replace(interp, kind="request", intent="request_crossing", values={"runway": short_of}, needs_fallback=False)
        if interp.kind == "request" and interp.intent in ("acknowledge", "pleasantry") and not asks(ev.text) \
                and facility.controller in ("departure", "center", "approach") and facility.station not in self._checked_in \
                and own is not None and not own.on_ground:
            # "Budapest Departure, Airbus November Golf Alpha, good day": the first call on a new radar frequency is
            # the check-in, altitude or not. Taken for a "thanks", it went unanswered, departure never counted the
            # flight as with it, and nobody handed it on: it flew to Germany on Budapest's frequencies.
            interp = replace(interp, intent="checkin", values={}, needs_fallback=False)
        st.exchanges.append(Exchange(t, "pilot", facility.controller, ev.text, interp))
        self._interp = interp
        out: list[BusEvent] = list(interp.exchanges)
        if self._shortcut_offer is not None and pending is None and self._offer_answer(ev.text, interp, facility, t, own):
            return out  # "yes please" to "direct OSPOK is available": given; "negative": roger
        if not self._patient and self._model_needs_time(interp, pending):
            # A question, or something off the script, and the model didn't answer in time (the sim shares the
            # machine): the app shows the controller thinking (nothing said: a "stand by" before every answer
            # was one call too many), and the service asks again with time to spare (``resolve_deferred``).
            self._deferred, self._deferred_facility = ev, facility
            return out + [AtcThinking(t=t, station=facility.station, frequency_mhz=facility.mhz)]
        if interp.kind == "request" and interp.intent == "acknowledge" and asks(ev.text):
            # A question nobody could make out ("... any idea? Thanks"): not a thank-you to leave unanswered.
            if self._model_replies():
                return out + self._phrase(interp, facility, t, "reply", otherwise=self._unplaced_fallback(ev, pending))
            self._schedule(t, "common.say_again", {}, facility)
            return out
        if interp.intent not in ("emergency", "request_diversion", "request_return") \
                and (problem := self._problem(ev.text, facility, t)) is not None:
            # (Not for "low fuel, we need to divert to Batesville": the diversion is the answer to it, not "advise if
            # you need any assistance" as well.)
            out.append(problem)
            if interp.kind == "unknown" or (interp.kind != "readback" and interp.intent in (
                    None, "other", "question", "report_problem", "acknowledge")):
                return out  # the problem was the message: acknowledged, nothing to decline or ask again
        if pending is not None and pending.instruction_id.startswith(TAXI_IN_IDS) \
                and (REFUSED.match(ev.text) or ASKS_FOR.search(ev.text)) \
                and (gate := stands.requested(normalize(ev.text))) is not None and st.pending is pending:
            # "Negative, we'd like to taxi to Echo 9": the gate the pilot wants, not a wrong readback of the one given.
            st.pending = None
            st.clearances.pop("taxi_in", None)
            self._taxi_in(t, facility, own, requested=gate)
            return out
        if pending is not None and pending.instruction_id.startswith(TAXI_IN_IDS) and st.pending is pending \
                and (REFUSED.match(ev.text) or ASKS_FOR.search(ev.text)) and stands.requested(normalize(ev.text)) is None \
                and (ramp := self._ramp_asked(ev.text)) is not None and ramp.name != self._ramp_name:
            # "We need the cargo ramp": there, not a wrong readback of the taxi to the gate.
            st.pending = None
            st.clearances.pop("taxi_in", None)
            self._taxi_in(t, facility, own, to_ramp=ramp)
            return out
        if pending is not None and pending.instruction_id.startswith(TAXI_IN_IDS) and st.pending is pending \
                and stands.requested(normalize(ev.text)) is None \
                and (area := stands.requested_area(normalize(ev.text))) is not None:
            # "Can we get a Bravo, an Alpha or a Hotel gate, not the Sierra gates": a gate there, not "negative" and
            # the same route again (it was taken for a wrong readback of the taxi to S5).
            st.pending = None
            st.clearances.pop("taxi_in", None)
            self._taxi_in(t, facility, own, area=area)
            return out
        if pending is not None and interp.kind == "request" and interp.intent not in (None, "acknowledge", "say_again",
                                                                                   "question", "emergency") \
                and REFUSED.match(ev.text) and st.pending is pending:
            # "No, no, no. Negative, we'd like to push back": not the taxi ATC gave on a misheard call. That
            # instruction is withdrawn, not asked for again a minute later ("did you copy?" at Phoenix's F4).
            st.pending = None
            self._scheduled = [s for s in self._scheduled if s.instruction_id != pending.instruction_id]
            for kind, clearance in list(st.clearances.items()):
                if clearance.instruction_id == pending.instruction_id:
                    st.clearances.pop(kind)
            pending = None
        if facility.controller in ("departure", "center", "approach"):
            interp = self._diversion_words(interp, own)
        if interp.kind != "readback" and t - getattr(self, "_dest_asked_t", -math.inf) <= DEST_ASKED_S \
                and self.state.flight.destination is None and self._destination_said(ev.text or "") is not None:
            # The answer to "say destination" ("destination CYUL, requesting flight level 330"): the clearance asked for,
            # not a request for a level to be answered as a question.
            self._dest_asked_t = -math.inf
            interp = Interpretation(kind="request", intent="request_ifr_clearance", text=ev.text, values=interp.values)
        if interp.kind == "readback":
            out += self._on_readback(interp, facility, t)
            if interp.then is not None and interp.then.intent not in ("emergency", "acknowledge", "pleasantry", "other", None):
                # (An acknowledgement riding along, "heading 230 as well as the other stuff", isn't a request: it got
                # "unable".)
                # "Cleared to land 14R, can we make it a low approach?": the readback taken, then the request.
                out += self._on_request(interp.then, facility, t)
            return out
        if CANCEL_EMERGENCY.search(ev.text or ""):
            return out + self._cancel_emergency(ev.text, facility, t)  # before "emergency": it names the word too
        if interp.intent == "emergency":
            return out + self._emergency(interp, facility, t)
        if interp.kind == "request":
            return out + self._on_request(interp, facility, t)
        if pending is None and self._expects_checkin(facility, own):
            # The first call to a new airborne controller is the check-in, whatever speech-to-text made of
            # it ("Frontier 24 climbing 5000"): the controller already has the flight from the handoff,
            # on radar. Asking "say again" three times here left one flight at 5,000 ft all the way up.
            self._checkin(t, facility, own)
            return out
        if pending is None and self._course_answered(interp, facility, t) and not self._model_replies():
            # "We're following the route in our flight management" (the copilot's own answer to "off course") was "say
            # again", over and over. (In the model's modes its reply follows, below.)
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return out
        if st.pending is not None and pending is not None:
            st.pending = replace(st.pending, attempts=st.pending.attempts + 1)
            if st.pending.attempts >= MAX_READBACK_ATTEMPTS:
                return out + self._give_up_readback(facility, t)
        garbled = interp.kind == "unknown" and interp.source == "llm" and ev.confidence is not None \
            and ev.confidence < CONVERSE_CONFIDENCE
        if self._model_replies() and not garbled:
            # The model's modes: a call nothing could classify ("would you like a coffee after your shift?", "that's not
            # parallel, you'd need both 28s", a garbled readback) still gets the model's reply, not the script's. One the
            # model couldn't make out either, from words speech-to-text wasn't sure of: "say again" (it got "copy").
            return out + self._phrase(interp, facility, t, "reply", otherwise=self._unplaced_fallback(ev, pending))
        if self._patient and pending is None and len(ev.text.split()) >= LONG_STATEMENT_WORDS:
            # Gave the model its time, and still nothing to act on: a long call in the pilot's
            # own words is a statement, not a garbled instruction. "Roger", not "say again" to a paragraph.
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return out
        self._schedule(t, "common.say_again", {}, facility)
        return out

    def _cancel_request(self, text: str, words: set[str], facility: Facility, t: float) -> list[BusEvent] | None:
        """ "Disregard the request for the descent, we'd like to maintain FL360": the altitude change just given for
        the pilot's request is taken back ("roger, maintain FL360"), and what else they asked is answered. "Disregard
        this transmission" on its own: "roger". None when there's nothing to take back and more was said."""
        st = self.state
        granted, pending = self._granted, st.pending
        if granted is not None and t - granted[1] <= CANCEL_WINDOW_S \
                and pending is not None and pending.instruction_id == granted[0] \
                and pending.controller == facility.controller:
            _, _, before, cruise = granted
            st.pending, self._granted = None, None
            self._assign(altitude_ft=before, cruise_ft=cruise)
            st.flight.cruise_ft = cruise
            self.tracker.detector.cruise_ft = cruise
            topic = question_topic(text)
            note = self._answer_message(topic) if topic is not None else None
            self._schedule(t, "common.maintain", {"altitude": before}, facility, note=note,
                           on_issue=lambda: self._assign(altitude_ft=before))
            return []
        if "taxi" in words and "taxi" in st.clearances and facility.controller == "ground":
            # "Can we disregard our taxi clearance? We were just asking for the departure runway": cancelled, and
            # what they asked answered (it was "contact Montreal Clearance").
            if pending is not None and pending.instruction_id.startswith("ground.taxi"):
                st.pending = None
            st.clearances.pop("taxi", None)
            self._assign(taxi_route=())
            topic = question_topic(text)
            note = self._answer_message(topic) if topic is not None else None
            parked = st.phase is not None and P(st.phase) in (P.PARKED, P.PUSHBACK)
            self._schedule(t, "ground.taxi_cancelled_ready" if parked else "ground.taxi_cancelled", {}, facility,
                           note=note, expects_readback=False)
            return []
        if len(words - CANCEL_WORDS - COURTESY - CANCEL_FILLER) <= 2:
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return []
        return None

    @property
    def deferred(self) -> Transcript | None:
        """A pilot transmission waiting on the language model (the app shows the controller thinking)."""
        return self._deferred

    def resolve_deferred(self) -> list[BusEvent]:
        """Answer the transmission the model missed, giving it its patience this time. Blocks while
        the model thinks (the service runs it on a thread)."""
        ev, self._deferred = self._deferred, None
        facility, self._deferred_facility = self._deferred_facility, None
        if ev is None:
            return []
        self._patient = True
        if self.phraser is not None:
            self.phraser.patient = True
        before = len(self._scheduled)
        try:
            out = self._on_pilot(ev)
        finally:
            self._patient = False
            if self.phraser is not None:
                self.phraser.patient = False
        answered = len(self._scheduled) > before or any(isinstance(o, AtcTransmission) for o in out)
        if not answered and facility is not None and self.state.pending is None:
            # The pilot asked something and waited: never nothing at all. (Asked about the departure runway
            # at Orlando, the model gave up and the grammar heard only "thank you": no answer, three times.)
            self._schedule(ev.t, "common.say_again", {}, facility)
        done = [AtcThinking(t=ev.t, station=facility.station, frequency_mhz=facility.mhz, busy=False)] if facility else []
        return out + done + self._flush(self._t)

    def _talking_about_another_flight(self, text: str, facility: Facility, t: float) -> bool:
        """A question about another flight in the middle of this one's conversation ("what aircraft is United 2117
        in?"): the callsign is what it's asking about, not who's calling. The same voice, still talking to the same
        controller a moment later: a controller knows who that is."""
        recent = any(e.controller == facility.controller and t - e.t <= CONVERSATION_S for e in self.state.exchanges)
        return recent and (is_question(text) or asks(text))

    def _model_replies(self) -> bool:
        """Whether a call nothing could classify still goes to the model for its reply: always, in the modes where
        the model words ATC's replies (Mostly and Fully LLM)."""
        return self.phraser is not None and self.llm_mode in ("mostly_llm", "llm")

    def _unplaced_fallback(self, ev: Transcript, pending: PendingReadback | None) -> str | Phrase:
        """What ATC says when the model's reply to a call nothing could classify fails its checks: what fits the call,
        never something unrelated. A readback still owed, or words speech-to-text wasn't sure of: "say again" (that's
        the problem). A question: that ATC hasn't the answer. Anything else, a remark: "roger"."""
        unsure = ev.confidence is not None and ev.confidence < CONVERSE_CONFIDENCE
        # Words that say something: not "uh", "the", or the callsign ("DP69 the uh thing" is one word).
        words = [t for t in without_callsign(normalize(ev.text), self._callsign()) if t.kind == "word"]
        if pending is not None or unsure or len(words) < CONVERSE_WORDS:
            return "common.say_again"
        if is_question(ev.text) or asks(ev.text):
            return self.library.say("unavailable")
        return "common.roger"

    def _taxi_in_given(self) -> IssuedInstruction | None:
        """The taxi in, given and read back right."""
        given = self.state.clearances.get("taxi_in")
        if given is None or given.readback != "correct":
            return None
        return self.state.issued.get(given.instruction_id)

    def _first_call_after_landing(self, interp: Interpretation, facility: Facility, pending: PendingReadback | None,
                                  text: str) -> bool:
        st, own = self.state, self.state.aircraft
        if facility.controller != "ground" or st.phase is None or P(st.phase) is not P.TAXI_IN or pending is not None \
                or own is None or not own.on_ground or "taxi_in" in st.clearances or len(text.split()) < 2:
            return False
        return interp.kind == "unknown" or (interp.kind == "request" and interp.intent in (
            None, "other", "pleasantry", "checkin", "acknowledge", "position_report"))

    @staticmethod
    def _model_needs_time(interp: Interpretation, pending: PendingReadback | None) -> bool:
        """The model was asked and ran out of time, and what's left is not enough to answer: a conversational
        call, a request riding along with a readback, or anything that would otherwise get "say again". A
        readback the grammar could read (right, wrong or partly) is answered from that: it's what ATC waits on."""
        timed_out = bool(interp.exchanges) and all(getattr(x, "outcome", "") == "timeout" for x in interp.exchanges)
        if not timed_out or interp.intent == "emergency":
            return False
        say_again = interp.kind == "unknown" or (interp.intent == "say_again" and interp.source == "fallback")
        conversational = interp.trigger in CONVERSATIONAL_TRIGGERS and (
            pending is None or interp.trigger in ("question", "compound"))
        return say_again or conversational

    def _reach(self, facility: Facility, own: OwnshipState | None) -> radio_range.Reach | None:
        """How the facility's radio reaches the aircraft (None: not limited, or nothing to measure from)."""
        if not self.cfg.radio_range or own is None or facility.airport is None:
            return None
        geo = self.geometry(facility.airport)
        if geo is None:
            return None
        runways = geo.airport.runways
        size = radio_range.airport_size(len(runways), max((r.length_m for r in runways), default=0.0))
        return radio_range.reach(facility.controller, geo.distance_nm(own.lat, own.lon),
                                 own.alt_msl_ft - geo.airport.elev_ft, size)

    def _crossing_acknowledged(self, text: str, pending: PendingReadback) -> Interpretation | None:
        """ "Cross runway, Frontier 1728" to "cross runway 17R": taken, the one runway it was told, unless another's
        number is said. It was read as a request to cross, and the crossing given again, twice."""
        if "cross" not in pending.instruction_id or "runway" not in pending.expected:
            return None
        tokens = normalize(text)
        words = {tok.text for tok in tokens if tok.kind == "word"}
        if not words & {"cross", "crossing", "across"} or words & {"request", "requesting", "unable", "negative", "hold"} \
                or question_topic(text) is not None:
            return None
        said = [r for r in runways(tokens) if r]
        if said and all(r != pending.expected["runway"] for r in said):
            return None  # another runway's number: the grammar's to check (and correct)
        if said:
            return None  # its own number: the grammar reads it as it is
        return Interpretation(kind="readback", intent=pending.instruction_id, status="correct", confidence=0.8, text=text)

    def _handoff_acknowledged(self, text: str, pending: PendingReadback, t: float) -> Interpretation | None:
        """A handoff taken, in whatever words: "Montreal Centre, have a good night", "switching, Air Canada 779".

        Pilots should read the frequency back, but a controller doesn't hold a flight on frequency for
        "Toronto Centre on 135 decimal ... 55" gone wrong in speech-to-text, or for a "good day" and the
        new station's name. Only a wrong frequency is something to correct.
        """
        new = self.state.comms.expected
        if new is None or "frequency" not in pending.expected:
            return None
        if frequencies(normalize(text), pending.expected["frequency"]):
            return None  # a frequency was read back: the grammar checks it
        wanted = f"{float(pending.expected['frequency']):.3f}".replace(".", "").rstrip("0")
        if any(digits_near("".join(m), wanted) for m in re.findall(r"\b(\d{2,3})[.,]\s?(\d{1,3})\b", text)):
            # One digit off, and no airband frequency at all ("109.73" for 119.73): misheard, the pilot said it right.
            # "Read back the frequency", on the climb out ("bro these frequencies i swear").
            return Interpretation(kind="readback", intent=pending.instruction_id, status="correct", confidence=0.8, text=text)
        tokens = normalize(text)
        # (The new station named with no altitude is no check-in yet: "off to departure, Frontier 1728" had tower say the
        # handoff again, then "how do you read?" after the pilot had gone)
        asked = [m for m in match_intents(tokens) if not (m.intent == "checkin" and "altitude" not in m.values)]
        if asked or question_topic(text) is not None:
            # Asking for something ("holding short, ready for departure", "request frequency for tower": the
            # handoff missed, its frequency asked for), not taking the handoff.
            return None
        words = set(re.findall(r"[a-z']+", text.lower()))
        issued = self.state.issued.get(pending.instruction_id)
        old = set(re.findall(r"[a-z']+", issued.facility.station.lower())) if issued is not None else set()
        # The new station's own words: "Toronto" says it, "Montreal" doesn't when it's Montreal Departure to Montreal Centre.
        station = set(re.findall(r"[a-z']+", new.station.lower())) - old - {"center", "centre", "control", "radar"}
        if not (words & (HANDOFF_ACK_WORDS | station)):
            return None
        return Interpretation(kind="readback", intent=pending.instruction_id, status="correct", confidence=0.8, text=text)

    def _expects_checkin(self, facility: Facility, own: OwnshipState | None) -> bool:
        """Whether this controller is still waiting to hear from the flight for the first time."""
        if own is None or own.on_ground or facility.controller not in ("departure", "center", "approach"):
            return False
        return facility.station not in self._checked_in

    def _problem(self, text: str, facility: Facility, t: float) -> BusEvent | None:
        """A failure or a request for the crash trucks, short of a mayday: acknowledged once, then the flight goes on."""
        from localtc.atc_core.readback.intents import reports_problem
        from localtc.atc_core.readback.normalize import normalize

        kind = reports_problem(normalize(text))
        if kind is None or f"problem:{kind}" in self.state.flags:
            return None
        self.state.flags.add(f"problem:{kind}")
        self._schedule(t, f"common.{kind}", {}, facility, expects_readback=False)
        return self._alert(t, "pilot_problem", text)

    def _handed_off_from(self, facility: Facility) -> Facility | None:
        """The facility the pilot should be talking to instead of ``facility``: they read back a handoff off
        this frequency and haven't switched. None when this controller is still theirs."""
        st = self.state
        expected = st.comms.expected
        if expected is None or expected == facility or self._last_handoff is None:
            return None
        _, old, new = self._last_handoff
        if old != facility or new != expected:
            return None
        done = st.read_back
        if done is None or done.controller != facility.controller:
            return None
        own = st.aircraft
        if getattr(done, "instruction_id", "") in WHEN_ESTABLISHED and own is not None and not own.on_ground \
                and self.tracker.context.final is None:
            # "Contact the tower when established", not established yet: still approach's flight. "Request vectors for
            # 09L" was answered "contact Heathrow Tower".
            return None
        if own is not None and not own.on_ground and (new.controller in ("clearance", "ground")
                                                     or ((heard := self._reach(new, own)) is not None and not heard.in_range)):
            # Sent somewhere the flight can't be worked from (the field's clearance delivery 24 nm off, out of range):
            # the pilot back on this frequency is this controller's again. "Contact Lindbergh Clearance" had answered
            # every call to SoCal for half an hour.
            self._last_handoff = None
            st.comms.expected = facility
            return None
        return new

    def _confirm_query(self, text: str, facility: Facility, mhz: float | None, t: float,
                       pending: PendingReadback | None = None) -> list[BusEvent] | None:
        """The pilot checks something from the last instruction this controller gave. None: not about that.

        Still waiting for the readback is when a pilot is most likely to ask ("just to confirm, taxi to
        06L?"), so the instruction being waited on is the one asked about. A right answer settles it:
        the pilot has the part they were unsure of, which is what the readback was for."""
        done = pending if pending is not None else self.state.read_back
        if done is None or t - done.issued_t > REPEAT_WINDOW_S:
            return None
        # Asked about against everything the instruction said, not only what is still owed: after
        # "negative, taxi via A, C" the readback waits on the route, but "confirm runway 06L?" is
        # still a question about that clearance.
        whole = self._expected.get(done.instruction_id)
        about = replace(done, expected=whole, required=tuple(whole)) if whole else done
        issued = self.state.issued.get(done.instruction_id)
        same_frequency = issued is not None and mhz is not None and issued.facility.matches(mhz)
        if done.controller != facility.controller and not same_frequency:
            return None
        heard = GrammarInterpreter().interpret(text, about, InterpretContext(callsign=self._callsign()))
        if heard.kind != "readback" or not (set(heard.values) & set(about.expected)):
            return None
        if heard.mismatched:
            correction = self._fragments(list(heard.mismatched), issued.slots if issued else {})
            self._schedule(t, "common.negative", {"correction": correction}, facility, expects_readback=False)
        else:
            if pending is not None and self.state.pending is pending:
                self.state.pending, self.state.read_back = None, pending
            self._schedule(t, "common.affirmative", {}, facility, expects_readback=False)
        return []

    def _rejected_takeoff(self, text: str, facility: Facility, t: float) -> list[BusEvent]:
        """A takeoff rejected: "roger, vacate onto J when able, advise when ready for departure". The takeoff clearance
        is withdrawn, and the next "ready for departure" gets a new one."""
        st = self.state
        st.clearances.pop("takeoff", None)
        st.pending = None
        self._takeoff_wait = self._takeoff_hold = None
        self._scheduled = [s for s in self._scheduled if not s.instruction_id.startswith(("tower.takeoff", "tower.luaw"))]
        where = REJECT_ONTO.search(text)
        name = (PHONETIC_LETTERS.get(where.group(1).lower(), where.group(1).upper()) + (where.group(2) or "")) if where else ""
        message = self.library.say("rejected_vacate", exit=name) if name else self.library.say("rejected_vacate_runway")
        self._schedule(t, "common.info", {"message": message}, facility, expects_readback=False)
        return []

    def _repeats_readback(self, text: str, facility: Facility, mhz: float | None, t: float) -> bool:
        done = self.state.read_back
        if done is None or t - done.issued_t > REPEAT_WINDOW_S:
            return False
        issued = self.state.issued.get(done.instruction_id)
        same_frequency = issued is not None and mhz is not None and issued.facility.matches(mhz)
        if done.controller != facility.controller and not same_frequency:
            return False
        again = GrammarInterpreter().interpret(text, done, InterpretContext(callsign=self._callsign()))
        if again.kind != "readback" or again.mismatched:
            return False
        # "Midfield left downwind 34L" names the runway just read back, but it's a report, not a repeat.
        fresh = GrammarInterpreter().interpret(text, None, InterpretContext(callsign=self._callsign()))
        return fresh.intent not in ("position_report", "report_final")

    def _echoes_atc(self, text: str, facility: Facility, t: float) -> bool:
        """The pilot said back what this controller just told them, with no readback owed for it: acknowledged, and a
        controller adds nothing ("roger" to it, or "say again", is never heard)."""
        last = next((e for e in reversed(self.state.exchanges) if e.controller == facility.controller), None)
        if last is None or last.speaker != "atc" or t - last.t > ECHO_S or "?" in last.text \
                or re.search(r"\bsay\b|\bhow do you\b", last.text.lower()) or is_question(text) or asks(text):
            return False
        if facility.controller in ("departure", "center", "approach") and facility.station not in self._checked_in:
            return False  # (the first call to it: a check-in)
        said = without_callsign(normalize(text), self._callsign())
        words = {tok.text for tok in said if tok.kind == "word"}
        if words & NOT_AN_ECHO:
            return False
        heard = {tok.text for tok in normalize(last.text)}
        if (words & ECHO_APPROACHES) - heard or any(r[-1:] in "LRC" and r not in runways(normalize(last.text)) for r in runways(said)):
            return False  # "ILS runway 17" to "expect visual runway 17", or 16L to 16R: another one, asked for
        if any(w.startswith("desc") for w in words) and any(w.startswith("climb") for w in heard) \
                or any(w.startswith("climb") for w in words) and any(w.startswith("desc") for w in heard):
            return False
        fresh = GrammarInterpreter().interpret(text, None, InterpretContext(callsign=self._callsign()))
        if fresh.kind == "request" and fresh.intent not in ECHO_INTENTS:
            return False

        def digits(tokens) -> list[str]:
            return [d for tok in tokens if tok.kind != "word" and (d := re.sub(r"\D", "", tok.text))]

        told = without_callsign(normalize(re.sub(r"\bFL ?(?=\d)", "flight level ", last.text)), self._callsign())
        given = digits(told)
        numbers, content = digits(said), words - ECHO_FILLER
        shared = content & {tok.text for tok in told if tok.kind == "word"}
        return all(n in given for n in numbers) and len(shared) + len(numbers) >= 2 and 2 * len(shared) >= len(content)

    def _direct_refused(self, text: str, pending: PendingReadback, facility: Facility, t: float, own: OwnshipState | None) -> None:
        """ "Unable", or "we don't have that point", to a direct just given: taken back, never asked for again. Another fix
        of the flight's named with it ("unable, direct CSTRO"): that one."""
        st = self.state
        given = str(pending.expected.get("fix", ""))
        st.pending = None
        self._scheduled = [s for s in self._scheduled if s.instruction_id != pending.instruction_id]
        for a in self.amendments:
            if a.state == "active" and a.fix.upper() == given.upper() and (a.kind == "shortcut" or a.reason == WEATHER_DIRECT):
                a.state = "cancelled"
                self._ops_changed = True
                if a.reached is not None:
                    self._route_reached = a.reached  # (the fixes it would have passed by are to be flown after all)
        if (named := re.search(r"\bdirect\b[\s.,]*(?:to\b)?(.+)", text, re.I)) is not None:
            other = self._fix_asked(" ".join(tok.text for tok in without_callsign(normalize(named[1]), self._callsign())),
                                    self._own_fixes(), own)
            if other is not None and other != given.upper():
                self._direct(Interpretation(kind="request", intent="request_direct", text=text, values={"fix": other}), facility, t, own)
                return
        self._schedule(t, "common.direct_withdrawn", {"fix": given}, facility, expects_readback=False)

    def _holding_on_the_way_in(self, interp: Interpretation, text: str, own: OwnshipState | None) -> str | None:
        """Landed, and "holding short of 16C at November": the runway to be crossed on the way in (one of its ends), not
        a flight ready to go (it was sent from ground to tower for it, and then cleared for takeoff)."""
        st, ctx = self.state, self.tracker.context
        if own is None or not own.on_ground or st.phase is None or P(st.phase) is not P.TAXI_IN or ctx.airport is None \
                or ctx.on_runway or interp.kind == "readback" or GOING_FLYING.search(text) or is_question(text):
            return None
        if st.comms.tuned is not None and st.comms.tuned.controller == "ground" and WAY_IN_ASKED.search(text):
            return None  # "holding short of 16C, request taxi to the gate": ground's taxi in, with the crossing in it
        short_of = HOLDING_SHORT.search(text)
        # (The one named after the words: "off 16R, holding short of 16C" is 16C)
        named = next(iter(runways(normalize(text[short_of.end():]))), None) if short_of is not None else None
        named = named or interp.values.get("runway")
        if named is None:
            found = match_intents(normalize(f"holding short {text}"))
            named = next((m.values["runway"] for m in found if m.values.get("runway")), None)
        end = ctx.airport.end(str(named)) if named else None
        if short_of is not None:
            if end is None and ctx.hold_short is not None:
                return self._landed_side(ctx.airport, ctx.hold_short.runway.name)
            return end.ident if end is not None else None
        # (Not the words, but the runway whose line it's stopped at: "holding cell of 16 Center")
        at_line = end is not None and ctx.hold_short is not None and ctx.hold_short.runway.name == end.runway.name \
            and (ctx.hold_short_distance_m or 1e9) <= CROSSING_CLEARANCE_M and own.gs_kt < 3.0
        return end.ident if at_line and (interp.kind == "unknown" or interp.intent in (None, "other", "ready_for_departure",
                                                                                      "position_report")) else None

    def _on_readback(self, interp: Interpretation, facility: Facility, t: float) -> list[BusEvent]:
        st = self.state
        pending = st.pending
        assert pending is not None
        issued = st.issued.get(pending.instruction_id)
        slots = issued.slots if issued else {}
        if interp.status == "unclear" and list(interp.unclear) == ["frequency"] and ".handoff" in pending.instruction_id:
            # A digit off in words the speech-to-text wasn't sure of ("119.505" for 118.505): the pilot's right, as near as
            # ATC can tell, and tuning it is what shows. No "confirm frequency" for each one Whisper mishears.
            interp = replace(interp, status="correct", unclear={}, values={**interp.values, "frequency": pending.expected["frequency"]},
                             needs_fallback=False)
        heard = ""
        if self._said_in:
            pass  # (said in another language: the log keeps the pilot's own words)
        elif isinstance(mhz := pending.expected.get("frequency"), float | int) and interp.text \
                and "frequency" not in (*interp.mismatched, *interp.unclear, *interp.missing):
            # The log's line with the frequency as ATC took it ("Tower on 118, Dec. 7, 7, 7, 5" is 118.775)
            heard = with_frequency(interp.text, float(mhz))
        if not self._said_in and isinstance(cruise := pending.expected.get("cruise"), float | int) and interp.text and cruise > 0 \
                and "cruise" not in (*interp.mismatched, *interp.unclear, *interp.missing):
            # ... and the level to expect as ATC gave it ("Expect 5L, 3300, 23M, departure": FL330, 23 minutes)
            minutes = slots.get("minutes") if isinstance(slots.get("minutes"), int) else None
            heard = with_expected(heard or interp.text, speech.altitude_display(int(cruise)), minutes)
        if not self._said_in and (name := slots.get("procedure")) and interp.text \
                and "procedure" not in (*interp.mismatched, *interp.unclear, *interp.missing):
            heard = with_procedure(heard or interp.text, str(name))  # ... and its SID or STAR ("the DG1 pop-up": DEGE1P)
        if not self._said_in and (route := pending.expected.get("taxi_route")) and interp.text \
                and "taxi_route" not in (*interp.mismatched, *interp.unclear, *interp.missing):
            heard = with_taxiways(heard or interp.text, route)  # ... and its taxiways as letters ("Kilo eight": K8)
        if not self._said_in and not self.library.language and interp.status == "correct" and interp.text and issued is not None:
            cs = self._callsign()  # ... and all of it as it's meant, once it's right ("Good for takeoff", "cross 195")
            heard = as_read_back(heard or interp.text, pending.instruction_id, issued.text, pending.expected.get("taxi_route") or (),
                                 speech.callsign_display(cs) if cs.is_airline else "", cs.telephony if cs.is_airline else "")
        out: list[BusEvent] = [
            ReadbackEvaluated(
                t=t, instruction_id=pending.instruction_id, status=interp.status, missing=interp.missing,
                mismatched={k: _display(v) for k, v in {**interp.mismatched, **interp.unclear}.items()},
                heard=heard if heard != interp.text else "",
            )
        ]
        for clearance in st.clearances.values():
            if clearance.instruction_id == pending.instruction_id and clearance.readback in ("pending", "incorrect", "incomplete"):
                clearance.readback = interp.status
        if interp.status == "correct":
            st.pending, st.read_back = None, st.pending
            # Read back right now: a correction still waiting to be said about the last try is no longer true. "I'm
            # already on 17L" got "read back line up and wait, callsign", held while the pilot talked, and said just
            # after "line up and wait, Spirit 3148".
            self._scheduled = [s for s in self._scheduled if not (
                s.reply and s.facility.station == facility.station
                and s.instruction_id in ("common.read_back", "common.say_again", "common.negative"))]
            ground = self.facility("ground") if facility.controller == "clearance" else None
            if ground is not None and channel_khz(ground.mhz) != channel_khz(facility.mhz) \
                    and pending.instruction_id.startswith(("clearance.ifr", "vfr.class_b_departure")):
                # Delivery done: "readback correct, contact Denver Ground 120.15 when ready".
                self._schedule(t, "clearance.readback_correct_ground", {"station": ground.station, "frequency": ground.mhz},
                               facility, handoff_to=ground, expects_readback=False)  # ("when ready": nothing to read back)
            elif self.library.get(pending.instruction_id).ack == "readback_correct":
                self._schedule(t, "common.readback_correct", {}, facility)
            return out
        if pending.attempts + 1 >= MAX_READBACK_ATTEMPTS:
            return out + self._give_up_readback(facility, t)
        # The follow-up only has to fix what was wrong or missing. (Asked "did you copy?" before: they did. Answering a
        # "how do you read" is what has the whole of it said again, and the clearance came again over "read back squawk".)
        st.pending = replace(
            pending, attempts=pending.attempts + 1, nudged=False, required=tuple([*interp.mismatched, *interp.unclear, *interp.missing]),
            optional=(), confirming=interp.status == "unclear",
        )
        if interp.status == "unclear":  # probably right, misheard: "confirm frequency 120.1"
            self._schedule(t, "common.confirm", {"correction": self._fragments(list(interp.unclear), slots)}, facility,
                           expects_readback=False)
        elif interp.status == "incorrect" and pending.instruction_id == "common.direct" \
                and (other := self._other_direct(interp, slots)) is not None:
            # Not a wrong readback: another fix asked for ("sorry, direct BEALE", "direct BEALE please"), the one
            # cleared having been misheard. It was "negative, direct VEULE", twice, to a fix across the Atlantic.
            st.pending = None
            self._direct(replace(interp, kind="request", intent="request_direct", values={"fix": other}), facility, t,
                         st.aircraft)
        elif interp.status == "incorrect":
            correction = self._fragments(list(interp.mismatched), slots)
            self._schedule(t, "common.negative", {"correction": correction}, facility, expects_readback=False)
        else:
            missing = ["hold_fix" if e == "fix" and pending.instruction_id == "common.hold" else e for e in interp.missing]
            self._schedule(t, "common.read_back", {"missing": self._fragments(missing, slots)}, facility,
                           expects_readback=False)
        return out

    def _other_direct(self, interp: Interpretation, slots: dict) -> str | None:
        """A readback of "direct ..." naming another fix of the flight's, with a pilot's correction or request in the
        words: the fix asked for instead."""
        words = (interp.text or "").lower()
        if not re.search(r"\b(?:sorry|correction|i meant|meant|instead|rather|request(?:ing)?|can we|could we|please|"
                         r"we'?d like)\b", words):
            return None
        said = interp.mismatched.get("fix") or interp.values.get("fix")
        if not said or str(said).upper() == str(slots.get("fix", "")).upper():
            return None
        known = self._known_fixes() | {f.ident.upper() for f in self.route.fixes if f.ident}
        return self._fix_asked(str(said), known, self.state.aircraft) if known else None

    def _give_up_readback(self, facility: Facility, t: float) -> list[BusEvent]:
        """Several tries and still no good readback: say the instruction once more, then stop asking.
        Without this, a readback the parser can't match turns into "say again" forever."""
        st = self.state
        pending = st.pending
        assert pending is not None
        st.pending, st.read_back = None, pending  # a late readback is then recognised, not "say again"
        issued = st.issued.get(pending.instruction_id)
        if issued is not None:
            self._schedule(t, pending.instruction_id, issued.slots, facility, expects_readback=False)
        return [self._alert(t, "readback_unresolved", f"{pending.instruction_id}: no correct readback after "
                                                       f"{MAX_READBACK_ATTEMPTS} tries")]

    def _on_request(self, interp: Interpretation, facility: Facility, t: float) -> list[BusEvent]:
        st = self.state
        words = (interp.text or "").lower()
        if interp.intent in ("ready_for_departure", "other") and interp.values.get("runway") \
                and st.phase is not None and P(st.phase) in (P.PARKED, P.PUSHBACK, P.TAXI_OUT) \
                and facility.controller in ("clearance", "ground") and "taxi" not in words \
                and re.search(r"\b(?:request(?:ing)?|like|want|prefer|could we (?:get|have))\b", words):
            # "Request departure 01L" at the gate: a runway asked for, not ready to go ("unable, departure 26L").
            interp = replace(interp, intent="request_runway")
        before = len(self._scheduled)
        out = self._request(interp, facility, t)
        if interp.values.get("asks") == "runway" and OFF_RUNWAY.search(words):
            # "Vacated off the runway, can we taxi to gate 118?" asks nothing about a runway ("..., runway 27." at the end
            # of the taxi in)
            interp = replace(interp, values={k: v for k, v in interp.values.items() if k != "asks"})
        replies = self._scheduled[before:]
        if interp.values.get("asks") == "runway" and any(r.slots.get("runway") for r in replies):
            # "Can we get a taxi to the runway?": the taxi names it ("taxi holding point WG runway 22R ..., expect
            # runway 22R for departure" said it twice)
            interp = replace(interp, values={k: v for k, v in interp.values.items() if k != "asks"})
        if (topic := interp.values.get("asks")) and interp.intent != "question" \
                and (answer := self._answer_message(topic, interp.text or "")) is not None:
            # "Short final runway 32, and can we also get the altimeter?": the answer rides along with the reply.
            if replies:
                replies[-1].note = replies[-1].note + answer if replies[-1].note is not None else answer
            else:
                self._schedule(t, "common.info", {"message": answer}, facility, expects_readback=False)
        return out

    def _course_answer(self, interp: Interpretation, facility: Facility, t: float) -> bool:
        """The pilot's answer to "off your route, say intentions" ("I show myself on course", "continuing on course",
        "returning to course after the weather"): a "roger", not "say again", and not asked again on this frequency
        for a while."""
        if not self._course_answered(interp, facility, t):
            return False
        self._schedule(t, "common.roger", {}, facility, expects_readback=False)
        return True

    def _course_answered(self, interp: Interpretation, facility: Facility, t: float) -> bool:
        """Whether that answers "you appear to be off course" here: if so, it isn't asked again for a while."""
        asked = self.state.issued.get("center.off_course")
        text = (interp.text or "").lower()
        if asked is None or t - asked.t > OFF_COURSE_ANSWER_S or asked.facility.station != facility.station \
                or not re.search(r"\b(?:course|route|routing|track|deviat\w*|weather|intentions|rejoin\w*)\b", text):
            return False
        self._off_course_t = t  # (the next "say intentions" waits its full time from the answer)
        self.__dict__.setdefault("_off_course_told", {})[facility.station] = OFF_COURSE_MAX  # (answered: not asked again here)
        return True

    def _level_report(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> bool:
        """The pilot saying a level to a radar controller already working the flight ("maintaining FL150"): not left
        unanswered. Another level than the one given gets the clearance said again ("descend 4,000 feet": the pilot
        had missed it); the one given, a "roger". False: not that (a check-in, a thank-you), handled as before."""
        st = self.state
        stated = interp.values.get("altitude")
        if not stated or own is None or own.on_ground or facility.station not in self._checked_in \
                or facility.controller not in ("departure", "center", "approach") or st.pending is not None \
                or self._scheduled:
            return False
        try:
            stated = int(stated)
        except (TypeError, ValueError):
            return False
        assigned = st.assignments.altitude_ft
        if assigned and abs(stated - assigned) >= 500 and abs(own.alt_indicated_ft - assigned) >= 500:
            self._schedule(t, "common.descend" if assigned < own.alt_indicated_ft else "common.climb",
                           {"altitude": assigned}, facility)
            return True
        if interp.intent == "acknowledge":
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return True
        return False

    def _request(self, interp: Interpretation, facility: Facility, t: float) -> list[BusEvent]:
        st = self.state
        intent = interp.intent
        own = st.aircraft
        if intent == "ready_to_taxi" and (self._landed or (st.phase is not None and P(st.phase) in (P.LANDING, P.TAXI_IN))):
            intent = "request_taxi_parking"  # landed: "request taxi" is to the gate, never back out to a runway
        if intent == "ready_for_departure" and st.phase is not None and "taxi" not in st.clearances \
                and facility.controller in ("ground", "clearance") and P(st.phase) in (P.PARKED, P.PUSHBACK, P.TAXI_OUT):
            intent = "ready_to_taxi"  # "we'd like a taxi for the departure" from the gate: ground's taxi, not tower
        if intent == "ready_for_departure" and facility.controller in ("ground", "clearance") and own is not None and own.on_ground \
                and (self._deice_stage in ("there", "done") or self._deice_stage in ("set", "taxi") and (
                    interp.values.get("deiced") or any(m.values.get("deiced") for m in match_intents(normalize(interp.text or ""))))):
            # "Done de-icing, request departure" from the pad: it's only been cleared to the pad, the taxi to the runway
            # comes next. Sent to tower instead, with no route, and again each time it asked for the taxi (Calgary).
            intent = "ready_to_taxi"
            interp = replace(interp, intent=intent, values={**interp.values, "deiced": True})
        if intent == "clear_of_runway" and own is not None and not own.on_ground:
            intent = "report_final"  # "are we clear to land?" on final: never "contact ground" to an aircraft in the air
            interp = replace(interp, intent=intent)
        if intent == "request_turn" and st.phase is not None and P(st.phase) in (P.PARKED, P.PUSHBACK) \
                and facility.controller == "ground" and (tail := tail_side(normalize(interp.text or ""))) is not None:
            # "Can we get a tail right?" at the gate: the pushback, tail right (Seattle's gate A5: "unable" twice).
            interp = replace(interp, intent="request_pushback", values={**interp.values, "tail": tail})
            intent = "request_pushback"
        if intent == "request_pushback" and "pushback" in st.clearances \
                and (given := st.issued.get("ground.pushback")) is not None and t - given.t <= PUSH_READBACK_S \
                and not re.search(r"\b(?:request\w*|ready|can we|could we|may we|like to)\b", (interp.text or "").lower()):
            # "Push and start at discretion, tail right": the readback of the push just approved, not a new request
            # (answered with the approval again).
            return []
        if intent in ("acknowledge", "checkin", "other", "going_around", None) and self._course_answer(interp, facility, t):
            return []
        if intent in ("acknowledge", "checkin") and self._level_report(interp, facility, t, own):
            return []
        if intent == "request_crossing":
            return self._crossing_request(interp, facility, t, own)
        if intent == "need_time":
            self._takeoff_wait = None  # nothing more from tower until the pilot says ready
            pending = st.pending
            if pending is not None and pending.instruction_id.startswith("ground.taxi") and facility.controller == "ground":
                # "We're not quite ready" with the taxi just given: it's taken back, not asked for again ("did you
                # copy?") while they finish up at the gate.
                st.pending = None
                st.clearances.pop("taxi", None)
                self._assign(taxi_route=())
            self._schedule(t, "common.advise_ready", {}, facility, expects_readback=False)
            return []
        if (letter := interp.values.get("atis")) and self._arriving:
            self._assign(arrival_atis=letter)  # "with information Delta" on arrival: the destination's ATIS
        if intent == "radio_check":
            self._schedule(t, "common.radio_check", {"station": facility.station}, facility, expects_readback=False)
            return []
        if intent == "pleasantry":
            if self.phraser is not None and self.llm_mode in ("mostly_llm", "llm"):
                return self._phrase(interp, facility, t, "reply", otherwise="common.pleasantry")
            self._schedule(t, "common.pleasantry", {}, facility, expects_readback=False)
            return []
        if intent == "report_standard":
            # On the standard setting: up in the flight levels, as it should be (ATC reads the level either way).
            # Below the transition altitude it's worth the local setting.
            own_ft = own.alt_indicated_ft if own is not None else 0.0
            info = self.current_atis(self._working_airport())
            if own is not None and own_ft < self.region.transition_ft and info is not None \
                    and info.weather.altimeter_inhg is not None:
                parts = [(f"{self._altimeter_word} {{altimeter}}", {"altimeter": info.weather.altimeter_inhg})]
                self._schedule(t, "common.info", {"message": self._phrases(parts)}, facility, expects_readback=False)
            else:
                self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return []
        if intent in ("question", "other", "report_conditions", "report_problem") and self._no_contact(interp, t):
            return []  # "visibility too low, unable" to a traffic call: no contact, and nothing more to say to it
        if intent == "question":
            return self._answer(interp, facility, t)
        if intent == "request_altitude":
            self._altitude_request(interp, facility, t, own)
            return []
        if intent in ("other", "report_holding", "report_back_on_course", "request_hold") and own is not None \
                and self.hold is not None and self.hold.state not in ("done", "cancelled", "leaving") \
                and DONE_HOLDING.search(interp.text or ""):
            # "No, wait, we don't need the holding pattern anymore": out of it, on along the route. It got "copy
            # that" and the hold stayed; "we're back on track, can we continue the course" got the hold said again.
            self._leave_hold(own, facility, answering=True)
            return []
        if own is not None and not own.on_ground and facility.controller in ("approach", "center", "departure") \
                and self._untowered_arrival() and self._asks_to_land(interp) \
                and ("approach" in st.clearances or "advisory" in st.flags):
            # "Request clearance for landing" at a field with no tower: there's no landing clearance to give. The wind,
            # and over to the field's frequency. (Tarama got "unable", then "unable, continue as filed".)
            self._advisory(t, own, facility)
            return []
        if intent in ("other", "report_problem"):  # (a problem it couldn't place: "our managed speed isn't working" went unanswered)
            return self._decline(interp, facility, t)
        if not self._vfr and self._says_vfr(interp):
            st.flight.rules = "VFR"
        if not st.flight.destination and own is not None and not own.on_ground \
                and (named := self._named_airport(interp.text or "", own, facility)) is not None:
            self._new_destination(named)  # "30 miles west of Claremore, inbound": where it's going, with no plan filed
        if intent == "cancel_ifr":
            return self._cancel_ifr(interp, facility, t, own)
        if intent == "close_flight_plan":
            return self._close_flight_plan(interp, facility, t, own)
        if intent == "request_special_vfr" and not self._vfr:
            st.flight.rules = "VFR"  # (asked for Special VFR: flown VFR, whatever was filed)
        if self._vfr and self._vfr_request(interp, facility, t, own):
            return []
        if intent == "request_frequency_change" and own is not None and own.on_ground and facility.controller == "ground" \
                and "taxi" in st.clearances and "takeoff" not in st.clearances \
                and P(st.phase) in (P.TAXI_OUT, P.RUNWAY_HOLD, P.PARKED) and (tower := self.facility("tower")) is not None:
            # "Request handoff to tower" taxiing out, the runway near: sent to tower (it was "copy that, continue taxiing").
            st.flags.add("handoff_tower")
            self._handoff(t, "ground.handoff_tower", facility, tower)
            return []
        if intent in ("request_flight_following", "cancel_following"):  # an IFR flight is on radar already: it went unanswered
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return []
        unscripted = {
            "request_direct": self._direct, "request_vectors": self._vectors, "request_runway": self._runway_request,
            "request_star": self._star_request, "request_return": self._return, "request_diversion": self._divert,
            "cancel_diversion": self._cancel_diversion, "going_around": self._go_around, "report_conditions": self._pirep,
            "request_turn": self._turn_request,
            "traffic_report": self._traffic_reply,
            "request_hold": self._hold_request, "report_holding": self._hold_report,
            "request_deviation": self._deviation_request, "report_back_on_course": self._back_on_course,
        }
        if intent in unscripted:
            return unscripted[intent](interp, facility, t, own) or []
        target = REQUEST_CONTROLLER.get(intent or "")
        if target in ("clearance", "ground") and own is not None and not own.on_ground \
                and facility.controller in ("departure", "center", "approach", "tower"):
            # In the air, nobody is sent to the field's clearance delivery or ground: "increase altitude clearance to
            # 3,000" at 2,000 over the hills went to Lindbergh Clearance, 24 nm away and out of range, and every call
            # to approach for half an hour after was "contact Lindbergh Clearance". The controller working the flight
            # answers it; an IFR flight asking for "a clearance" up there hasn't said what for: say again.
            if intent == "request_ifr_clearance" and not self._vfr:
                self._schedule(t, "common.say_again", {}, facility)
                return []
            target = None
        if intent in ("report_final", "checkin") and facility.controller == "approach" and "approach" in st.clearances \
                and self._off_the_approach(own) and own is not None and self._heading_off(own):
            # Back with approach after missing it, "inbound for the ILS", flying away from the final: vectored back onto
            # it, not sent to tower again.
            self._drop_approach()
            self._vectors(replace(interp, intent="request_vectors", values={}), facility, t, own)
            return []
        if intent == "report_final" and facility.controller == "approach" and "approach" not in st.clearances and own is not None:
            if not self._placed_for_final(own):
                self._expect_visual(t, own, facility)  # "field in sight" on the downwind: the vectors go on
                return []
            self._clear_approach(t, own, facility, delay=True)  # "cleared to land?" on approach: clear it, send to tower
            return []
        if target == "ground" and (stage := self._ground_stage(intent)) is not None and stage != facility:
            if not stage.matches(facility.mhz) and facility.controller in ("ground", "clearance"):
                # "Ready to taxi" to the apron: "contact Incheon Ground 118.75"; the push asked of ground: the apron's.
                # A gate asked for on the way in is kept for ground's taxi (Samara Apron, "request taxi to gate 18").
                self._gate_wanted = stands.requested(normalize(interp.text or "")) or self._gate_wanted
                self._handoff(t, "common.contact", facility, stage, delay=True)
                return []
            facility = stage
        if target is not None and facility.controller != target:
            target_facility = self.facility(target)
            if target_facility is not None and self._out_of_reach(target_facility):
                target_facility = None  # the departure's tower, hundreds of miles behind: not who to call now
            if target_facility is not None and (target_facility.matches(facility.mhz)
                                                or own is not None and target_facility.matches(own.tx_mhz)):
                # e.g. ground also works clearance delivery (on 121.3 at Calgary, delivery's second frequency too: never
                # "contact Calgary Ground 121.3" said on 121.3)
                facility = target_facility
            elif target_facility is not None:
                self._handoff(t, "common.contact", facility, target_facility, delay=True)
                return []
        if intent == "request_ifr_clearance":
            self._ifr_clearance(t, facility, interp)
        elif intent == "request_pushback" and (interp.values.get("start_only") or start_only(normalize(interp.text or ""))):
            # "Requesting engine startup" from a stand the aircraft taxis out of: no push. It was taken for a
            # question and answered "read back the altitude".
            self._schedule(t, "ground.startup", {}, facility, clearance="pushback")
        elif intent == "request_pushback":
            if interp.values.get("atis"):
                self._assign(atis=interp.values["atis"])
            self._pushback(t, facility, own, tail=interp.values.get("tail") or tail_side(normalize(interp.text or "")))
        elif intent == "ready_to_taxi":
            if interp.values.get("deiced") and self._deice_stage in ("set", "taxi", "there"):
                # "Ground, de-icing is finished": the runway next ("copy that" twice at Montreal, then the pad again).
                self._deice_stage = "done"
            if interp.values.get("atis"):
                self._assign(atis=interp.values["atis"])
            self._taxi_out(t, facility, own, atis=interp.values.get("atis"))
        elif intent == "ready_for_departure":
            asked = interp.values.get("runway")
            geo = self.geometry(st.flight.origin)
            if asked and geo is not None and geo.end(asked) is None:
                asked = None  # (no such runway here: "holding short runway 32R" at Calgary was cleared for takeoff on 32R)
            runway = st.assignments.departure_runway or asked or self._runway_at_hold(own) or self._departure_runway(own)
            if runway is None:
                self._schedule(t, "common.say_again", {}, facility)
                return []
            said = interp.values.get("runway")
            self._release(t, facility, runway, answering=True,
                          correct=bool(said) and said != runway and geo is not None and geo.end(runway) is not None)
        elif intent == "checkin" and self._going_around and facility.controller == "approach" and own is not None:
            self._go_around_checkin(t, facility, own)
        elif intent == "checkin" and facility.station in self._checked_in \
                and self._left_at.get(facility.station, -math.inf) <= self._checkin_t.get(facility.station, -math.inf) \
                and t - (st.comms.last_atc_t or -math.inf) <= CHECKIN_ACK_S:
            # Checked in already, and the controller only just spoke: the pilot saying the altitude again
            # ("maintaining FL360" after "radar contact, maintain FL360"), an acknowledgement. Nothing more said.
            pass
        elif intent == "checkin":
            # A check-in: the first, back after another frequency, or again a while later (answered as a check-in:
            # "roger" alone left the pilot asking what it rogered, and silence that ATC wasn't working).
            self._checkin_t[facility.station] = t
            self._checkin(t, facility, own)
        elif intent == "report_final" and (facility.controller == "approach" or own is not None and not own.on_ground
                                           and facility == st.comms.tuned and self._works_approach(own)):
            # "Established on the RNAV 01" to approach: ready for the approach clearance, whatever the
            # geometry says (a procedure with an RF leg or a course reversal joins the final late).
            if "approach" not in st.clearances and own is not None and not self._placed_for_final(own):
                self._expect_visual(t, own, facility)
            elif "approach" not in st.clearances and own is not None:
                self._clear_approach(t, own, facility, delay=True)
            else:
                self._schedule(t, "common.roger", {}, facility, expects_readback=False)
        elif intent == "report_final":
            landing = st.clearances.get("landing")
            if landing is not None and landing.readback == "correct":
                self._schedule(t, "common.roger", {}, facility)  # already cleared: the pilot is just reporting
            else:
                self._tower_inbound(t, own, facility, runway=interp.values.get("runway"))
        elif intent in ("request_taxi_parking", "clear_of_runway") and (again := self._taxi_in_given()) is not None \
                and stands.requested(words := normalize(interp.text or "")) is None \
                and stands.requested_area(words) is None and self._ramp_asked(interp.text or "") is None:
            # Asked again after reading it back right: said again, with no new readback wanted. A fresh one waited for
            # a readback the copilot had given a few seconds before, then "how do you read?".
            self._schedule(t, again.instruction_id, again.slots, facility, expects_readback=False)
        elif intent in ("request_taxi_parking", "clear_of_runway"):
            self._taxi_in(t, facility, own, requested=stands.requested(normalize(interp.text or "")) or self._gate_wanted,
                          area=stands.requested_area(normalize(interp.text or "")),
                          to_ramp=self._ramp_asked(interp.text or ""))
        elif intent == "say_again":
            last = st.last_issued
            if last is not None and last.facility.controller == facility.controller:
                self._altimeters_told.pop(facility.station, None)  # (said again with it)
                self._schedule(t, last.instruction_id, last.slots, facility)
                self._scheduled[-1].repeat = True  # the same clearance in other words, not a recording played again
            else:
                self._schedule(t, "common.say_again", {}, facility)
        # acknowledge: nothing to say
        return []

    def _says_vfr(self, interp: Interpretation) -> bool:
        """With no plan filed (the rules default to IFR) and no IFR clearance given, a pilot who calls it VFR ("ready to
        taxi, VFR departure to the south") or asks for flight following is flying VFR. Taken for IFR, every "request
        flight following" went unanswered."""
        if self.cfg.route or "ifr" in self.state.clearances:
            return False
        words = {tok.text for tok in normalize(interp.text or "")}
        return interp.intent == "request_flight_following" or bool(interp.values.get("flight_following")) \
            or "vfr" in words

    def is_airliner(self) -> bool:
        """An airline's flight, or an aircraft an airline's size: parked at a gate, not on the GA ramp."""
        span = aircraft_size.wingspan_m(self.state.flight.aircraft_type or self._aircraft_title) or 0.0
        return self._callsign().is_airline or span >= AIRLINER_SPAN_M

    def _no_contact(self, interp: Interpretation, t: float) -> bool:
        """The answer to a traffic call just given, as "unable, can't see it": "visibility too low, unable" got "unable,
        visibility not available"."""
        traffic = self.state.issued.get("common.traffic")
        if traffic is None or t - traffic.t > NO_CONTACT_S or (self.state.comms.last_atc_t or 0.0) > traffic.t + 30.0:
            return False
        words = {tok.text for tok in normalize(interp.text or "")}
        return bool(words & {"unable", "negative", "visibility", "clouds", "cloud", "ifr", "imc"}) \
            and not words & {"request", "requesting", "deviation", "deviate", "descend", "climb", "turn", "heading"}

    def _named_airport(self, text: str, own: OwnshipState, facility: Facility) -> str | None:
        """An airport around the aircraft the pilot names by a word of its own ("Claremore" of Claremore Regional, not
        the "Regional" every other field has) or its code: the nearest, if several share it. With no destination,
        "inbound for Claremore" got "contact Pueblo Tower", the departure's, 400 miles back. One the sim hasn't sent
        yet (30 miles out, Claremore's came three minutes later) is looked for as it comes (``_named_arrives``)."""
        called = {w.lower() for f in (facility, *self.facilities) for w in f.station.split()}  # "Denver Center" isn't Denver
        said = {tok.text for tok in normalize(text) if tok.kind == "word" and len(tok.text) > 3} - called
        if not said:
            return None
        found = [(geo.distance_nm(own.lat, own.lon), icao) for icao, geo in self.tracker.context_builder.airports.items()
                 if self._names(icao, said)]
        best = min(found, default=None)
        if best is not None and best[0] <= NAMED_AIRPORT_NM:
            return best[1]
        self._named_wanted = (said, own.t)
        return None

    def _names(self, icao: str, said: set[str]) -> bool:
        """``said`` (a call's words) names ``icao``: its code, or a word of its name only it has."""
        geo = self.geometry(icao)
        if geo is None:
            return False
        words = {w.lower() for w in re.split(r"[\s\-/]+", speech.airport_name(geo.airport.name, icao))}
        return icao.lower() in said or bool({w for w in words - GENERIC_AIRPORT_WORDS - SHARED_NAME_WORDS if len(w) > 3} & said)

    def _named_arrives(self, icao: str) -> None:
        """The airport the pilot named, its data come in from the sim since: the destination, if there's still none."""
        wanted, own = getattr(self, "_named_wanted", None), self.state.aircraft
        if wanted is None or own is None or own.on_ground or self.state.flight.destination \
                or own.t - wanted[1] > NAMED_WAIT_S or not self._names(icao, wanted[0]):
            return
        geo = self.geometry(icao)
        if geo is not None and geo.distance_nm(own.lat, own.lon) <= NAMED_AIRPORT_NM:
            self._named_wanted = None
            self._new_destination(icao)

    # --- unscripted moments: requests off the standard flow ----------------------------------------------

    def _crossing_request(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> list[BusEvent]:
        """ "Request to cross runway 08R": crossed, if it's a runway the taxi goes over (or the one being held
        short of) and not the departure runway; otherwise "hold short"."""
        st, ctx = self.state, self.tracker.context
        asked = str(interp.values.get("runway") or "")
        geo = ctx.airport
        runway = None
        if geo is not None and asked:
            end = geo.end(asked)
            runway = end.runway.name if end is not None else None
            asked = asked if end is not None else ""  # (a runway no airport has: which one is plain from where they are)
        if runway is None and own is not None and (near := self._crossing_near(own)) is not None:
            runway = near[0]
        if runway is None and (todo := [r for r in self._crossings if r not in self._crossed]):
            runway = todo[0]  # the next one on the way
        if runway is None and ctx.hold_short is not None:
            runway = ctx.hold_short.runway.name
        landed = self._landed and st.phase is not None and P(st.phase) is P.TAXI_IN
        departure = st.assignments.departure_runway if not landed else None  # (another airport's, once landed)
        if runway is None or (departure and departure in runway.split("/")):
            self._schedule(t, "common.say_again" if runway is None else "tower.hold_short_runway",
                           {} if runway is None else {"hold_short": departure}, facility)
            return []
        if landed and geo is not None:
            side = asked or self._landed_side(geo, runway)
            traffic, why = self._rolling_toward(geo.icao, runway, own) if own is not None else None, "runway_traffic"
            if traffic is None and (arrival := self._arrival_on(geo.icao, runway, CROSS_HOLD_NM)) is not None:
                traffic, why = arrival[1], "landing_traffic"
            if traffic is not None:
                self._tower_crosses = ""  # (crossed once it's by: the condition's to watch)
                self._hold_for(t, runway, side, traffic, why)
                return []
            if facility.controller == "tower":
                self._tower_crossing(t, facility, side, runway)
                return []
            self._tower_crosses = ""
        if facility.controller == "tower" and self._tower_crosses == runway:
            self._tower_crossing(t, facility, asked or runway.split("/")[0], runway)
            return []
        side = asked or runway.split("/")[0]
        if own is not None and geo is not None and (rolling := self._rolling_toward(geo.icao, runway, own)) is not None:
            self._hold_for(t, runway, side, rolling, "runway_traffic")
            return []
        self._crossed.add(runway)
        self._crossing = runway
        self._schedule(t, "ground.cross_runway", {"runway": side}, facility)
        return []

    def _tower_crossing(self, t: float, facility: Facility, side: str, runway: str) -> None:
        """Across a busy runway on tower's frequency, where ground sent the flight for it, and back to ground after."""
        self._crossed.add(runway)
        self._crossing, self._tower_crosses = runway, ""
        ground = self.facility("ground")
        back = self.library.say("cross_back", station=ground.station, frequency=ground.mhz) if ground is not None else None
        self._schedule(t, "ground.cross_runway", {"runway": side}, facility, handoff_to=ground, note=back)

    def _taxi_left_m(self, own: OwnshipState) -> float | None:
        """Metres of the taxi route ground gave still ahead of the aircraft at the airport it's at; None with no route
        there, or off it."""
        icao = self.state.flight.origin if self.state.phase is None or P(self.state.phase) is not P.TAXI_IN \
            else self.state.flight.destination
        geo = self.geometry(icao) if icao else None
        if self._taxi_path is None or geo is None or self._taxi_path[0] != geo.icao or len(self._taxi_path[1]) < 2:
            return None
        path = self._taxi_path[1]
        along, off = taxi_guide.project(path, geo.xy(own.lat, own.lon), own.hdg_true)
        return None if off > taxi_guide.ON_ROUTE_M else taxi_guide.length(path) - along

    def taxi_guide(self) -> list[tuple[str, str, float, float, float]]:
        """The taxi guidance to show now (``airport.taxi_guide``): (key, "arrow" or "stop", lat, lon, true heading) for
        each mark along the route ground gave, a stop bar short of a runway it isn't cleared onto or across; [] in
        the air, with no route given, or on the runway."""
        st, own = self.state, self.state.aircraft
        if own is None or not own.on_ground or own.on_runway or self._taxi_path is None or st.phase is None \
                or P(st.phase) not in TAXI_MAP_PHASES or not ({"taxi", "taxi_in"} & set(st.clearances)):
            return []
        geo = self.geometry(self._taxi_path[0])
        path = self._taxi_path[1]
        if geo is None or len(path) < 2:
            return []
        path = self._back_on_route(geo, path, own)
        hold = [r for r in geo.runways if r.name in self._crossings and r.name not in self._crossed]
        stop_at = taxi_guide.stops(path, hold, lines=geo.hold_shorts)
        departing = "taxi_in" not in st.clearances and P(st.phase) is not P.TAXI_IN
        if departing and not ({"takeoff", "line_up"} & set(st.clearances)):
            stop_at.append(taxi_guide.length(path))  # the route ends at the hold short: the bar there
        out = []
        for m in taxi_guide.marks(path, geo.xy(own.lat, own.lon), own.hdg_true, stop_at):
            lat, lon = geo.frame.to_latlon(m.x, m.y)
            out.append((m.key, m.kind, lat, lon, m.hdg))
        return out

    def _back_on_route(self, geo: AirportGeometry, path: list[tuple[float, float]], own: OwnshipState
                       ) -> list[tuple[float, float]]:
        """The arrows' route: the one ground gave, or, off it, from the taxiway node nearest the aircraft along the
        taxiways to where it rejoins that route ahead, then on along it ("guide the user back on track"). The route
        ground gave (the Live Map's line) stays as it was. The same while the nearest node is the same: the arrows'
        objects aren't made again at every step."""
        here = geo.xy(own.lat, own.lon)
        along, off = taxi_guide.project(path, here, own.hdg_true)
        if off <= taxi_guide.REJOIN_M:
            self._rejoin = None
            return path
        graph = self._taxi_graph(geo)
        start = graph.nearest_node(own.lat, own.lon)
        if start is None:
            return path
        if self._rejoin is not None and self._rejoin[0] == start and self._rejoin[1] is path:
            return self._rejoin[2]
        at = {xy: n for n, xy in graph.positions.items()}
        ahead: dict = {}
        run = 0.0
        for i, p in enumerate(path):
            run += math.dist(path[i - 1], p) if i else 0.0
            if run >= along + taxi_guide.REJOIN_AHEAD_M and (node := at.get(p)) is not None:
                ahead.setdefault(node, i)
        steps = graph.shortest_path(start, set(ahead), heading=own.hdg_true) if ahead else None
        if not steps:
            return path
        joined = ahead[steps[-1][0]]
        rejoin = [graph.positions[n] for n, _ in steps] + list(path[joined + 1:])
        self._rejoin = (start, path, rejoin)
        return rejoin

    def _at_departure_runway(self, runway: str) -> bool:
        """At the departure runway: on it, holding short of it, or at its end. Not at another runway's hold line on
        the way (Vancouver's 08R, crossed to get to 31)."""
        ctx, own = self.tracker.context, self.state.aircraft
        geo = self.geometry(self.state.flight.origin)
        end = geo.end(runway) if geo is not None else None
        if end is None or own is None:
            return True  # nothing to check it against
        if ctx.on_runway and ctx.runway is not None:
            return ctx.runway.name == end.runway.name
        if ctx.hold_short is not None and ctx.hold_short_distance_m is not None and ctx.hold_short_distance_m <= AT_HOLD_M:
            return ctx.hold_short.runway.name == end.runway.name
        return math.dist(geo.xy(own.lat, own.lon), end.threshold) <= AT_RUNWAY_END_M

    def departures_ahead(self, runway: str) -> list[TrafficTarget]:
        """Aircraft waiting in front of this one for ``runway``: on the ground, short of it (not on it), nearer its
        threshold than this one and close ahead of the nose, stopped or creeping up the line. One that hasn't moved in
        ``QUEUE_STUCK_S`` isn't waiting for anything (an AI given up on the hold line): left out."""
        own = self.state.aircraft
        geo = self.geometry(self.state.flight.origin)
        end = geo.end(runway) if geo is not None else None
        if own is None or end is None or not own.on_ground:
            return []
        t = own.t
        mine = math.dist(geo.xy(own.lat, own.lon), end.threshold)
        ahead = []
        # At the line themselves, nobody is in front of them, and whoever waits at another entry goes after them
        # (``traffic/manager.py`` holds it for them). Told "number 2" for a 737 on the far side of Dubai's 30L, the pilot
        # was lined up a minute later with the 737 still there: "thought I was number 2?"
        hold = self.tracker.context.hold_short
        at_line = hold is not None and hold.runway.name == end.runway.name and (self.tracker.context.hold_short_distance_m or 1e9) <= AT_LINE_M
        if at_line and own.gs_kt <= 5:
            return []
        for oid, target in self._traffic.items():
            if not target.on_ground or target.gs_kt > QUEUE_MOVING_KT or self._parked(target):
                continue
            seen = self._queue_seen.get(oid)
            if seen is None or _distance_nm(seen[0], seen[1], target.lat, target.lon) * 1852 > 5.0:
                self._queue_seen[oid] = seen = (target.lat, target.lon, t)
            if t - seen[2] > QUEUE_STUCK_S:
                continue
            nm = _distance_nm(own.lat, own.lon, target.lat, target.lon)
            if nm * 1852 > QUEUE_AHEAD_M or geo.runway_at(target.lat, target.lon) is not None:
                continue
            bearing = abs(((_bearing(own.lat, own.lon, target.lat, target.lon) - own.hdg_true + 540) % 360) - 180)
            if bearing > QUEUE_AHEAD_DEG or math.dist(geo.xy(target.lat, target.lon), end.threshold) >= mine:
                continue
            ahead.append(target)
        return ahead

    def _lined_up(self, runway: str) -> bool:
        ctx = self.tracker.context
        return ctx.on_runway and ctx.runway_end is not None and ctx.runway_end.ident == runway

    def _airborne_controller(self, facility: Facility, own: OwnshipState | None) -> bool:
        return facility.controller in ("departure", "center", "approach") and own is not None and not own.on_ground

    def _direct(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> None:
        st = self.state
        fix = interp.values.get("fix")
        if not self._airborne_controller(facility, own) or "approach" in st.clearances:
            self._schedule(t, "common.unable", {}, facility)
            return
        if not fix:
            self._schedule(t, "common.say_again", {}, facility)
            return
        dest = st.flight.destination
        name = self._airport_name(dest) if dest else ""
        words = set(str(fix).lower().split())
        if dest and (words & {"airport", "field", "destination"} or str(fix).upper() == dest
                     or words & {w.lower() for w in name.split() if len(w) > 3}):
            fix = name  # "direct to the airport", "direct KBFI", "direct Boeing": the destination
        elif (known := self._known_fixes()) and (found := self._fix_asked(str(fix), known, own)) is None:
            # Not a fix of this flight (its route, procedures, approaches): a word misheard ("direct NOBKE" heard as
            # "direct knob", cleared to a "Knob Itarrow" that doesn't exist). The fix said again, never invented.
            self._schedule(t, "common.say_again", {}, facility)
            return
        elif known:
            fix = found  # "knob" is NOBKE: the fix of the route it sounds like
            if (owed := st.pending) is not None and owed.instruction_id in DIRECTS and owed.expected.get("fix") == fix:
                # The direct just given, said back with "request" in it: the readback, not asked for again.
                self._on_readback(Interpretation(kind="readback", intent=owed.instruction_id, status="correct", text=interp.text,
                                                 values={"fix": fix}), facility, t)
                return
        # The fix ATC gave it already, round the weather ("when able, proceed direct BRBBQ"): the pilot taking it, not
        # asking. ("We are direct BRBBQ" was told "unable", twice: the direct went through the SIGMET it was given for.)
        given = any(a.state == "active" and a.kind in ("deviation", "reroute") and a.fix.upper() == str(fix).upper()
                    for a in self.amendments)
        weather = False
        if own is not None and str(fix) != name and not given and not self.validate(own, fix=str(fix)).ok:
            # Through weather (a SIGMET's storms) it's given, with the deviations round it: every direct a 747 asked for
            # past the Sea of Japan's storms was "unable", and the centre gave one of them itself ten minutes on.
            # Through airspace it can't enter, said why; into the ground, unable.
            point = next(((p[1], p[2]) for p in self._route_points() if p[0] == str(fix)), None)
            crossed = self._hazards_on((own.lat, own.lon), point, own.alt_indicated_ft) if point is not None else []
            terrain_ok = point is None or not self.terrain or \
                (self.terrain.route_corridor_ft([(own.lat, own.lon), point]) or 0) <= own.alt_indicated_ft
            if crossed and terrain_ok and all(h.kind in WEATHER_HAZARDS for h in crossed):
                weather = True
            elif crossed and terrain_ok:
                self._schedule(t, "common.unable_direct_airspace", {"fix": str(fix)}, facility, expects_readback=False)
                return
            else:
                self._schedule(t, "common.unable", {}, facility)  # (no fix of this flight's, or into the ground)
                return
        if own is not None and self.cfg.unscripted and (minutes := self._direct_held(own, str(fix))) is not None:
            # Arrivals stacked ahead: the direct would cut in front of them. Said why, and given once it fits.
            self._seq["direct_held"] = (str(fix), t)
            self._seq["direct_t"] = t
            self._schedule(t, "common.unable_direct_sequence", {"minutes": minutes}, facility, expects_readback=False)
            return
        self._end_hold(t, f"direct {fix}")
        for a in self.amendments:
            if a.state == "active" and a.kind == "deviation":
                a.state = "done"
                self._ops_changed = True
        if weather and own is not None:
            # The deviations round the weather are part of it: no "you're off your route" while flying them.
            self.amendments.append(Amendment("deviation", t, fix=str(fix), reason=WEATHER_DIRECT,
                                             line=[(own.lat, own.lon)] + [(p[1], p[2]) for p in self._route_points()
                                                                          if p[0] == str(fix)]))
            self._ops_changed = True
            self._schedule(t, "common.direct_deviations", {"fix": str(fix)}, facility)
            return
        self._schedule(t, "common.direct", {"fix": str(fix)}, facility)

    def _fix_asked(self, said: str, known: set[str], own: OwnshipState | None) -> str | None:
        """The fix a pilot's "direct ..." names: one still ahead when it's only sounded out ("Mao Mu" was MAKNO, 700
        miles back, not MAKMU ahead), any the flight knows when it's said exactly."""
        passed: set[str] = set()
        if own is not None and not own.on_ground:
            points = self._route_points()
            reached = self._track_route(own, points)
            passed = {p[0].upper() for p in points[:reached]}
        exact = "".join(w for w in re.split(r"[^A-Z0-9]+", said.upper()) if w)
        if exact in known:
            return exact  # said exactly: that one, passed or not
        # Only sounded out: one on the flight's own way first, by how it's said, and never one of a departure it isn't
        # flying ("cease trail" for CSTRO was DTAIL, of another SID: "we don't have that point").
        mine = self._own_fixes() & known
        return _known_fix(said, mine - passed, by_sound=True) or _known_fix(said, known - passed - (self._departure_fixes() - mine))

    def _own_fixes(self) -> set[str]:
        """The fixes on this flight's own way: the plan's, and its own departure's and arrival's (a plan can leave those out)."""
        own = {f.ident.upper() for f in (*self.cfg.route, *self.route.fixes) if f.ident and f.ident.upper() not in ("TOC", "TOD")}
        if (sid := self._sid_procedure()) is not None:
            own |= {fix.upper() for fix in sid.fixes}
        return own | {leg.fix.upper() for leg in self._star_legs.get((self.cfg.star or "").upper(), ()) if leg.fix}

    def _departure_fixes(self) -> set[str]:
        return {fix.upper() for procedures in self._departures.values() for procedure in procedures for fix in procedure.fixes}

    def _known_fixes(self) -> set[str]:
        """The fixes this flight knows: its route's, its departure's and arrival's, the destination's approaches'."""
        known = {f.ident.upper() for f in self.cfg.route if f.ident and f.ident.upper() not in ("TOC", "TOD")}
        for legs in self._star_legs.values():
            known |= {leg.fix.upper() for leg in legs if leg.fix}
        known |= self._departure_fixes()
        for routes in self._approach_routes.values():
            for route in routes:
                for leg in (*route.transitions, route.final):
                    known |= {fix.ident.upper() for fix in leg if fix.ident}
        return known

    def _vectors(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> None:
        st = self.state
        if "approach" in st.clearances and facility.controller == "approach" and own is not None and not own.on_ground \
                and self.tracker.context.final is None and self._works_approach(own):
            # Cleared for the approach and asking for vectors to it, not on the final yet (Heathrow's 45-mile transition
            # from BIG, not in the pilot's box): vectored onto it, and cleared again on the intercept.
            del st.clearances["approach"]
            if self._last_handoff is not None and self._last_handoff[1] == facility:
                st.comms.expected, self._last_handoff = None, None
        elif "approach" in st.clearances and self._off_the_approach(own) and facility.controller in ("tower", "center", "departure"):
            # Missed it altogether (flown through the localiser and on), and asking tower or the centre to be brought
            # back: tower sends them to approach, who has no clearance standing any more; the centre starts them back.
            self._drop_approach()
        if facility.controller == "tower" and own is not None and not own.on_ground and not self._vfr \
                and "approach" not in st.clearances and (radar := self.facility("approach")) is not None:
            self._handoff(t, "common.contact", facility, radar, delay=True)
            return
        if not self._airborne_controller(facility, own) or "approach" in st.clearances:
            self._schedule(t, "common.unable", {}, facility)
            return
        if interp.values.get("runway") or interp.values.get("approach"):
            if self._set_arrival(interp.values.get("runway"), interp.values.get("approach"), own,
                                 approach_letter(normalize(interp.text or ""))) is None:
                self._schedule(t, "common.unable", {}, facility)
                return
        asked = interp.values.get("heading")
        if asked is not None and own is not None:
            # "Request a left turn, heading 020, we're high": the heading asked for, the way asked.
            heading = int(asked) % 360 or 360
            words = set(re.findall(r"[a-z]+", (interp.text or "").lower()))
            turn = "left" if "left" in words else "right" if "right" in words else \
                "right" if ((heading - own.hdg_mag) % 360) < 180 else "left"
            self._schedule(t, "approach.heading", {"heading": heading, "turn": turn}, facility,
                           on_issue=lambda: self._assign(heading=heading))
            return
        plan = self._arrival_plan(own)
        leg = self._vector(own, plan["final"]) if plan else None
        if plan is None or leg is None:
            self._schedule(t, "common.unable", {}, facility)
            return
        heading = self._vector_to(own, leg.heading_true)
        level = st.assignments.altitude_ft or int(round(own.alt_indicated_ft, -2))
        if (floor := self._terrain_floor(own, leg.heading_true)) is not None and level < floor:
            # The heading goes into rising ground at this altitude (095 at 2,000 east of San Diego, toward the hills):
            # the nearest one that doesn't, else up to the minimum first and the vectors after.
            safe = self._safe_heading(own, leg.heading_true, level)
            if safe is None or abs(((safe - leg.heading_true + 540) % 360) - 180) > SAFE_DETOUR_DEG:
                climb = int(math.ceil(floor / 1000.0) * 1000)
                self._schedule(t, self._altitude_verb(own, climb), {"altitude": climb}, facility,
                               on_issue=lambda: self._assign(altitude_ft=climb))
                return
            heading = self._vector_to(own, safe)
        self._vector_leg, self._vector_t = leg.leg, t  # the pattern starts here; approach carries on from it
        self._vectors_named = True
        if leg.leg in ("join", "downwind", "base"):
            self._vector_side = leg.side
        self._schedule(t, "approach.vectors", {"heading": heading, "approach": plan["approach"]}, facility,
                       on_issue=lambda: self._assign(heading=heading, approach=plan["approach"].display,
                                                     arrival_runway=plan["approach"].landing_runway))

    def _off_the_approach(self, own: OwnshipState | None) -> bool:
        """Cleared for the approach, in the air and nowhere on it: not on the final, nor going round already."""
        return own is not None and not own.on_ground and self._dest_context().final is None and not self._going_around \
            and "landing" not in self.state.clearances

    def _heading_off(self, own: OwnshipState) -> bool:
        """Pointing well away from the way onto the final it's cleared for (past it, or turned about)."""
        geo, runway = self.geometry(self.state.flight.destination), self.state.assignments.arrival_runway
        end = geo.end(runway) if geo is not None and runway else None
        return end is not None and self._on_star(own, runway) is None \
            and abs((own.hdg_true - end.heading_true + 540) % 360 - 180) > 100

    def _drop_approach(self) -> None:
        """The approach clearance taken back: approach works the flight again from where it is, vectored for it."""
        st = self.state
        st.clearances.pop("approach", None)
        st.flags.discard("approach_tower")
        st.flags.discard("sequenced")
        st.comms.expected, self._last_handoff = None, None
        self._vector_leg = self._vector_side = None
        self._vectors_named = False
        self._approach_lost_t = None

    def _strayed(self, own: OwnshipState) -> bool:
        """Cleared for the approach down an arrival that ends off the final, and past its end not flying the approach's
        transition on from there (nothing after it in the FMS: it goes straight on): miles off it already."""
        runway = self.state.assignments.arrival_runway
        geo = self.geometry(self.state.flight.destination)
        end = geo.end(runway) if geo is not None and runway else None
        if end is None or "approach" not in self.state.clearances or self._vfr or not self._off_the_approach(own) \
                or not self.cfg.star or self.state.assignments.heading is not None:
            return False
        fixes = self.route.procedure(self.cfg.star, "DSC")
        if len(fixes) < 2 or procedures.star_join(geo, end, fixes) is not None:
            return False
        way = self._transition_from(fixes[-1].ident, runway)
        if way is None or self._on_star(own, runway) is not None:
            return False
        path = [(f.lat, f.lon) for f in (fixes[-2], fixes[-1], *way) if f.lat is not None and f.lon is not None]
        path.append(geo.frame.to_latlon(*end.threshold))
        here = geo.xy(own.lat, own.lon)
        xy = [geo.xy(*p) for p in path]
        return min(_segment_distance(here, a, b) for a, b in zip(xy, xy[1:])) > STRAYED_NM * 1852.0

    def _lost_approach(self, own: OwnshipState) -> bool:
        """Cleared for the approach, never on it, and flying away from the field well out: somebody says so. The pilot
        asleep at 4,000 ft flew through Heathrow's localiser and on to Belgium with nobody saying a word."""
        st, t = self.state, own.t
        tuned = st.comms.tuned
        geo = self.geometry(st.flight.destination)
        away = geo is not None and "approach" in st.clearances and self._off_the_approach(own) and not self._vfr \
            and geo.distance_nm(own.lat, own.lon) >= LOST_APPROACH_NM \
            and abs((_bearing(own.lat, own.lon, geo.airport.lat, geo.airport.lon) - own.hdg_true + 540) % 360 - 180) > 110
        strayed = not away and self._strayed(own)
        if not away and not strayed:
            self._approach_lost_t = None
            return False
        if self._approach_lost_t is None:
            self._approach_lost_t = t
        if t - self._approach_lost_t < (STRAYED_S if strayed else LOST_APPROACH_S) or tuned is None or st.pending is not None \
                or tuned.controller not in ("tower", "approach") or self._scheduled:
            return False
        radar = self.facility("approach")
        self._drop_approach()
        if tuned.controller == "tower":
            if radar is None:
                return False
            self._handoff(t, "common.contact", tuned, radar)
        else:
            self._vectors(Interpretation(kind="request", intent="request_vectors", confidence=1.0, text=""), tuned, t, own)
        return True

    def _star_intercept_altitude(self, own: OwnshipState, plan: dict[str, Any]) -> int | None:
        """The altitude to join the final at from a STAR, said with the approach clearance: under the glideslope from
        where the arrival meets the final when that's known, else about 3,000 ft above the field (where ILS finals
        are joined), never below where the approach starts nor above what the STAR already cleared the flight to,
        in whole thousands; None when
        the flight is already at or below it (nothing to descend to)."""
        geo = self.geometry(self.state.flight.destination)
        if geo is None:
            return None
        elev = geo.airport.elev_ft
        leg = self._vector(own, plan["final"])
        if leg is not None and leg.join_nm is not None:
            wanted = elev + leg.join_nm * 0.9 * vectors.GLIDESLOPE_FT_PER_NM
        else:
            wanted = elev + STAR_INTERCEPT_AGL_FT
        # On a published STAR its altitudes are clear of the terrain: the sector minimum (Linate's, raised by the
        # Prealps) is for vectors off it, not for a flight the arrival takes down to 3,000.
        floor = plan["approach_alt"]
        altitude = int(math.ceil(max(wanted, floor) / 1000.0) * 1000)
        assigned = self.state.assignments.altitude_ft
        if assigned and assigned < altitude:
            # Cleared lower already (the STAR's 3,000): never back up to the glideslope's 8,000 from the join.
            altitude = max(assigned, int(math.ceil(floor / 1000.0) * 1000))
        return altitude if own.alt_indicated_ft > altitude + 500 else None

    def _radar_vectors(self, own: OwnshipState) -> bool:
        """Approach turning the aircraft onto the final and slowing it down, without being asked.

        Until now a flight was left to find its own way to the runway and only heard from approach when
        the clearance came. A radar controller turns you onto the localiser and manages your speed, and
        that is most of what talking to approach sounds like.
        """
        st, ctx, t = self.state, self.tracker.context, own.t
        tuned = st.comms.tuned
        if tuned is None or not self._works_approach(own) or self._holding():
            return False
        if "approach" in st.clearances:  # cleared: still slowing down until tower has it
            handed = self._last_handoff is not None and self._last_handoff[2].controller == "tower"
            sent_on = (st.comms.expected is not None and st.comms.expected.station != tuned.station) or handed
            # (handed to tower and read back, still on approach's frequency: "reduce speed to 180" came after it)
            # (Handed to tower already: not "reduce speed to 160" twelve seconds after "contact Denver Tower".)
            return st.pending is None and not sent_on and self._speed_control(own, t, tuned)
        if (st.comms.last_pilot_t or -math.inf) < self._tuned_since:
            return False  # wait for the check-in
        if self.diversion.target is not None and not self._diversion_on_vectors(own):
            # Diverting, still well out: the diversion's headings to the field, not a pattern's as well (a downwind of
            # 109 between each "heading 266, Kamensk-Uralskiy 50 miles", the two taking turns)
            return False
        plan = self._arrival_plan(own)
        runway = plan["final"] if plan else st.assignments.arrival_runway
        self._visual_vectors = plan is not None and plan["approach"].kind == "VISUAL"
        if self._star_asked is not None:
            # Asked for the arrival, sent direct to its next fix: no headings on the way there. Once it's on the arrival
            # (or there), the arrival's own rules take over.
            fix, lat, lon = self._star_asked
            if runway is not None and plan is not None and self._on_star(own, runway) is not None \
                    or haversine_nm(own.lat, own.lon, lat, lon) <= STAR_FIX_REACHED_NM or self._going_around:
                self._star_asked = None
            else:
                return False
        if runway is not None and plan is not None and (on_star := self._on_star(own, runway)) is not None:
            # Flying the filed arrival: no headings. Where it runs down the final, the approach clearance comes
            # on the way; where it ends off to one side, the vectors start at its end.
            joins, left_nm = on_star
            if joins and left_nm <= STAR_CLEAR_NM:
                intercept = self._star_intercept_altitude(own, plan)
                if self.region.icao and intercept is not None:
                    tower = self.facility("tower")
                    slots = {"approach": plan["approach"], "altitude": intercept}
                    if tower is not None:  # "... contact Linate Tower 118.1 when established"
                        slots |= {"station": tower.station, "frequency": tower.mhz}
                    self._schedule(t, "approach.cleared_star_descend_tower" if tower is not None
                                   else "approach.cleared_star_descend", slots,
                                   tuned, delay=False, clearance="approach", handoff_to=tower,
                                   on_issue=lambda: (self._assign(altitude_ft=intercept, approach=plan["approach"].display,
                                                                  arrival_runway=plan["approach"].landing_runway),
                                                     setattr(self, "_via_floor", None),
                                                     setattr(self, "_going_around", False)))
                    return True
                self._schedule(t, "approach.cleared_star", {"approach": plan["approach"]}, tuned, delay=False,
                               clearance="approach",
                               on_issue=lambda: (self._assign(approach=plan["approach"].display,
                                                              arrival_runway=plan["approach"].landing_runway),
                                                 setattr(self, "_going_around", False)))
                return True
            if joins or left_nm > STAR_END_NM:
                # Flying the STAR: its own published speeds, not ATC's (they're for vectors); down it to its
                # restrictions as it goes.
                return self._star_step_down(own, plan, runway, tuned, t, left_nm)
        # All the way in: the downwind, base and intercept happen inside 20 miles. The intercept heading carries
        # the approach clearance; until then there is always a heading being flown.
        distance = ctx.destination_distance_nm
        if runway is None or distance is None or not 2.0 < distance <= VECTOR_FROM_NM:
            return False
        if "emergency" not in st.flags and self._speed_control(own, t, tuned):
            return True
        established = ctx.final is not None and ctx.final.end.ident == runway
        if established and self._visual_vectors and plan is not None and t - self._vector_t >= INTERCEPT_GAP_S:
            # Onto the final by itself before the turn in came (the last vector waits for the turn): cleared there.
            self._vector_t = t
            self._clear_approach(t, own, tuned, delay=False)
            return True
        if established:
            return False  # on the final already: nothing to vector
        leg = self._vector(own, runway)
        if leg is None:
            return False
        if self._extend_said(own, tuned, runway):
            return True
        # Room between instructions, except for the turn onto the final: that one can't wait.
        cutting_in = leg.leg == "intercept" and self._vector_leg != "intercept"
        if t - self._vector_t < (INTERCEPT_GAP_S if cutting_in else VECTOR_GAP_S):
            return False
        heading = self._vector_to(own, leg.heading_true)
        assigned = st.assignments.heading
        turn = self._turn_towards(own.hdg_mag, heading)
        present = assigned is None and turn is None and leg.leg != "intercept"
        if present:
            # Already pointing about right: it still gets a heading to fly, the one it's on ("fly heading 186"),
            # not a turn of four degrees to a rounder one.
            heading = int(round(own.hdg_mag)) % 360 or 360
        elif assigned is None and turn is None:
            turn = "right" if ((heading - own.hdg_mag) % 360) < 180 else "left"
        new_heading = (turn is not None or present) and not (
            assigned is not None and abs(((heading - assigned + 540) % 360) - 180) < REVECTOR_DEG)  # still turning onto it
        if present and (self.cfg.star or self.cfg.route):
            # Flying its own arrival or route, already the way the vectors would send it: left to it, with the descent
            # alone, until a turn is needed. ("Fly heading 031" on the HANBL3's own 031 leg: "why tell us a heading
            # we're already flying?")
            new_heading = present = False
        if new_heading and not present and leg.leg != "intercept" and self._vector_leg != "intercept" \
                and abs(((heading - own.hdg_mag + 540) % 360) - 180) < SMALL_TURN_DEG \
                and (assigned is None or abs(((heading - assigned + 540) % 360) - 180) < SMALL_TURN_DEG):
            # A few degrees now and the real turn a mile and a half on: one heading, when it's worth one. Zurich gave 048
            # to a flight on 034, then 093 ninety seconds later ("a lot of headings, why go by such little increments").
            new_heading = present = False
        # Down with the miles left to fly, never a climb. On its own (no turn to go with it) only a real step.
        level = st.assignments.altitude_ft or int(round(own.alt_indicated_ft, -2))
        via_ended = False
        if self._via_floor is not None and st.assignments.altitude_ft == self._via_floor:
            # Vectored off the arrival it was descending via: that clearance is over, and the vector says the altitude
            # to keep to (Bozeman: "descend via" to 7,000 made 12,000 look cleared down already, and no descent ever
            # came), a round one at or below where it is.
            level = int(own.alt_indicated_ft // 1000 * 1000)
            if new_heading:
                self._via_floor = None
                via_ended = True
        step = self._step_altitude(own, plan) if plan else None
        gap = 1000 if new_heading else 2000
        floor = self._terrain_floor(own, leg.heading_true)
        if new_heading and floor is not None and level < floor:
            # The turn asked for goes into rising ground at this altitude: the nearest heading that doesn't; far off the
            # pattern's, or none at all, up to the minimum vectoring altitude instead, the pattern kept. San Diego's
            # downwind east at 2,000 was swapped for "the nearest safe heading" again and again (145, 155, 175, 165),
            # 25 miles south past the border, and never a climb.
            safe = self._safe_heading(own, leg.heading_true, level)
            if safe is None or abs(((safe - leg.heading_true + 540) % 360) - 180) > SAFE_DETOUR_DEG:
                if t - self._vector_t < VECTOR_GAP_S:
                    return False
                climb = int(math.ceil(floor / 1000.0) * 1000)
                self._vector_t = t
                self._schedule(t, self._altitude_verb(own, climb), {"altitude": climb}, tuned, delay=False,
                               on_issue=lambda: self._assign(altitude_ft=climb))
                return True
            heading = self._vector_to(own, safe)
            turn = "right" if ((heading - own.hdg_mag) % 360) < 180 else "left"
            floor = self._terrain_floor(own, safe)
        if floor is not None and self.terrain:
            # ... nor below the one where it is, as the low altitude check has it, nor (no turn yet) along the way it's
            # flying until it's turned: the descent alone, on the old heading, went below the minimum a mile on.
            geo_d = self.geometry(st.flight.destination)
            here = self.terrain.mva_ft(own.lat, own.lon, geo_d.distance_nm(own.lat, own.lon) if geo_d is not None else None)
            ahead = None if new_heading else self._terrain_floor(own, own.hdg_true)
            floor = max([floor] + [int(math.ceil(f / 500.0) * 500) for f in (here, ahead) if f is not None])
        if step is not None and floor is not None:
            step = max(step, floor)  # never below the minimum vectoring altitude along the new heading
        if step is not None and plan is not None and step <= level - gap \
                and (coming := self._pattern_floor(own, plan)) is not None:
            step = max(step, coming)  # ... nor below the one the vectors after it need: no climb back up for the base
        descend = step if step is not None and step <= level - gap and own.alt_indicated_ft > step + 300 else None
        if descend is not None and not new_heading and t - self._descend_t < DESCEND_GAP_S:
            descend = None
        if via_ended and descend is None:
            descend = level  # said with the heading, never assigned unsaid
        if not new_heading and descend is None:
            return False
        self._vector_t = t
        if descend is not None:
            self._descend_t = t
        if new_heading:
            self._vector_leg = leg.leg
            if leg.leg in ("join", "downwind", "base"):
                self._vector_side = leg.side  # (it moves over with a pattern that crossed the final: ``vectors.vector``)
        if new_heading and leg.leg == "intercept" and plan is not None:
            # "Turn left heading 190, maintain 4,000 until established on the localizer, cleared ILS 16L approach."
            altitude = self._intercept_altitude(own, plan, level)
            kind = plan["approach"].kind
            # On the localizer (ILS, LOC, LDA, SDF, back course), or on the final approach course (VOR, NDB, RNAV).
            template = "approach.intercept_visual" if kind == "VISUAL" else \
                "approach.intercept_cleared" if kind in LOCALIZER_KINDS else "approach.intercept_course"
            self._schedule(t, template,
                           {"heading": heading, "turn": turn, "altitude": altitude, "approach": plan["approach"]}, tuned,
                           delay=False,
                           clearance="approach",
                           on_issue=lambda: (self._assign(heading=heading, altitude_ft=altitude, approach=plan["approach"].display,
                                                          arrival_runway=plan["approach"].landing_runway),
                                             setattr(self, "_going_around", False)))
        elif new_heading and descend is not None:
            self._schedule(t, "approach.turn_descend" if turn else "approach.heading_descend",
                           {"heading": heading, "turn": turn, "altitude": descend}, tuned,
                           delay=False, on_issue=lambda: self._assign(heading=heading, altitude_ft=descend))
        elif new_heading:
            instruction = {"downwind": "approach.downwind", "base": "approach.base"}.get(leg.leg, "approach.turn")
            if self._vectors_named and instruction != "approach.base":
                instruction = "approach.heading"  # what the vectors are for was said with the first of them
            if present:
                instruction = "approach.present_heading"  # "fly present heading" (its number read out was no turn)
            self._vectors_named = True
            self._schedule(t, instruction, {"heading": heading, "turn": turn, "approach": plan["approach"],
                                            "runway": runway}, tuned, delay=False,
                           on_issue=lambda: self._assign(heading=heading))
        else:
            self._schedule(t, "common.descend", {"altitude": descend}, tuned, delay=False,
                           on_issue=lambda: self._assign(altitude_ft=descend))
        return True

    def _star_step_down(self, own: OwnshipState, plan: dict[str, Any], runway: str, tuned: Facility, t: float,
                        left_nm: float = 0.0) -> bool:
        """Flying the arrival, cleared to a level it goes on below ("descend 10,000 feet, cleared VUTE4C arrival", the
        STAR on down to 4,000): approach steps it down to the next of its restrictions ahead as it nears the level it
        has. Dubai's approach left an A350 at 10,000 on the STAR nine minutes ("the star says to descend more", "8000
        should have been a while ago"), then said "check altitude" as it followed the STAR down."""
        st = self.state
        assigned = st.assignments.altitude_ft
        if assigned is None or self._via_floor is not None or st.pending is not None \
                or (stop := self._arrival_stop(plan)) is not None and assigned <= stop:
            return False  # (at its one altitude for the vectors; descending via the STAR: its restrictions are the pilot's to fly)
        if own.alt_indicated_ft > assigned + STAR_STEP_LEAD_FT or t - self._descend_t < STAR_STEP_GAP_S:
            return False
        wanted = self._star_next_floor(own, runway)
        if wanted is not None and wanted > assigned - 1000 and not self._star_holds_up(own, runway):
            # Down to the last of its restrictions and only "at or below" ones ahead: on down with the miles left along
            # it, before it levels off (Dubai's VUTE3D, level at 7,000 until the pilot asked for lower)
            wanted = self._star_free_step(assigned, plan, left_nm)
        elif wanted is None and left_nm and self._star_legs.get((self.cfg.star or "").upper()):
            wanted = self._star_free_step(assigned, plan, left_nm)
        elif wanted is None and (distance := self.tracker.context.destination_distance_nm) is not None \
                and (geo := self.geometry(self.state.flight.destination)) is not None:
            # Nothing published on it to go down to (the WYNDE3): down with the miles to the field, as vectors would be.
            wanted = vectors.step_altitude(distance, geo.airport.elev_ft, plan["approach_alt"])
        if wanted is None:
            return False
        wanted = max(wanted, int(math.ceil(plan["approach_alt"] / 1000.0) * 1000))
        if wanted > assigned - 1000:
            return False
        self._descend_t = t
        self._schedule(t, "common.descend", {"altitude": wanted}, tuned, delay=False,
                       on_issue=lambda: self._assign(altitude_ft=wanted))
        return True

    def _star_free_step(self, assigned: int, plan: dict[str, Any], left_nm: float) -> int | None:
        """The next step down on an arrival with nothing published holding it up any more: what the miles left ask for,
        and two thousand feet at least, so it never levels off waiting; not below about 5,000 ft above the field until
        ``STAR_LOW_NM`` from the runway."""
        geo = self.geometry(self.state.flight.destination)
        if geo is None:
            return None
        elev, to_go = geo.airport.elev_ft, left_nm + STAR_JOIN_NM
        wanted = min(vectors.step_altitude(to_go, elev, plan["approach_alt"]), assigned - 2000)
        return max(wanted, int(round((elev + 5000) / 1000.0) * 1000)) if to_go > STAR_LOW_NM else wanted

    def _star_holds_up(self, own: OwnshipState, runway: str) -> bool:
        """A restriction still ahead on the arrival that keeps the flight up ("at", "at or above", a "between")."""
        return any(leg.altitude in ("at", "above", "between") and (leg.alt1_ft or leg.alt2_ft)
                   for leg in self._star_ahead(own, runway))

    def star_keeps_up(self, own: OwnshipState) -> bool:
        """On the filed arrival (not vectored off it), with a published restriction just ahead that keeps the aircraft
        at or above where it is now: level there is the arrival flown, not a descent forgotten. Lisbon's UPUL2B holds
        7,000 from DEKKI to PT851 under "descend 4,000 feet, cleared UPUL2B arrival", and the copilot called "We're
        cleared to 4,000, still level at 7,000" ("altitude constraints bro")."""
        st = self.state
        if not self.cfg.star or st.assignments.heading is not None:
            return False
        runway = st.assignments.arrival_runway or self.cfg.arr_runway or ""
        run, at = 0.0, (own.lat, own.lon)
        for leg in self._star_ahead(own, runway):
            run += haversine_nm(at[0], at[1], leg.lat, leg.lon)
            at = (leg.lat, leg.lon)
            if run > STAR_KEEPS_UP_NM:
                break
            lows = [a for a in (leg.alt1_ft, leg.alt2_ft) if a] if leg.altitude == "between" else \
                [leg.alt1_ft] if leg.altitude in ("at", "above") and leg.alt1_ft else []
            if lows and min(lows) >= own.alt_indicated_ft - STAR_LEVEL_SLACK_FT:
                return True
        return False

    def _star_ahead(self, own: OwnshipState, runway: str) -> list:
        """The arrival's legs to ``runway`` still ahead of the aircraft (the sim's navdata)."""
        side = (runway or "").upper().lstrip("0")
        legs = [leg for leg in self._star_legs.get((self.cfg.star or "").upper(), ())
                if leg.lat is not None and leg.lon is not None
                and not ((tr := (leg.transition or "").upper()).startswith("RW") and side and tr[2:].lstrip("0") != side)
                and not (leg.transition and not leg.transition.upper().startswith("RW"))]  # (the way in from elsewhere)
        if not legs:
            return []
        near = min(range(len(legs)), key=lambda i: haversine_nm(own.lat, own.lon, legs[i].lat, legs[i].lon))
        to = bearing_deg(own.lat, own.lon, legs[near].lat, legs[near].lon)
        return legs[near + 1 if abs(((to - own.hdg_true + 540) % 360) - 180) > 90 else near:]  # (passed it: the next)

    def _star_next_floor(self, own: OwnshipState, runway: str) -> int | None:
        """Where the arrival goes down to next: the lowest restriction on its next ``STAR_STEP_AHEAD_NM`` (an "at or
        above" there kept to), in whole thousands; None: its restrictions aren't known."""
        legs = self._star_ahead(own, runway)
        if not legs:
            return None
        lows: list[int] = []
        highs: list[int] = []
        run, at = 0.0, (own.lat, own.lon)
        for leg in legs:
            run += haversine_nm(at[0], at[1], leg.lat, leg.lon)
            at = (leg.lat, leg.lon)
            if run > STAR_STEP_AHEAD_NM and lows:
                break
            top, bottom = leg.alt1_ft or 0, leg.alt2_ft or 0
            if leg.altitude in ("at", "below") and top > 0:
                lows.append(top)
            if leg.altitude in ("at", "above") and top > 0:
                highs.append(top)
            if leg.altitude == "between" and (top or bottom):
                lows.append(top or bottom)
                highs.append(bottom or top)
        if not lows:
            return None
        return int(math.ceil(max(min(lows), max(highs, default=0)) / 1000.0) * 1000)

    def _on_star(self, own: OwnshipState, runway: str) -> tuple[bool, float] | None:
        """On the filed STAR, not yet at the end of it: (whether it runs onto ``runway``'s final, the miles left
        to where it joins the final or, if it doesn't, to its last fix). None: no STAR, or off it (a
        shortcut, a go-around, vectors already)."""
        if self._going_around or self._vector_leg is not None or not self.cfg.star or self.diversion.target is not None:
            return None  # (diverting: the filed arrival goes somewhere else)
        geo = self.geometry(self.state.flight.destination)
        end = geo.end(runway) if geo is not None else None
        fixes = self.route.procedure(self.cfg.star, "DSC")
        if fixes and (entry := self._star_entry(fixes[0])) is not None:
            # From where it starts ("BEANO BEANO3": BEANO), not its second fix: flying BEANO to MYLET, San Juan saw the
            # flight 36 miles off the arrival and vectored it off with the STAR's fixes still ahead.
            fixes = (entry, *fixes)
        if geo is None or end is None or len(fixes) < 2:
            return None
        join = procedures.star_join(geo, end, fixes)
        target = join if join is not None else fixes[-1]
        # Ended off the final, at a fix the approach goes on from (Denver's LONGZ at KAILE, the ILS 17R's KAILE
        # transition on to HOOPE): the approach clearance comes as for a STAR that runs onto the final, no headings.
        # (Not a long way round: Heathrow's ALES1H ends at BIG, and the ILS 09L's transition from BIG runs 45 miles
        # west and back; cleared for the approach 15 miles before BIG, the pilot had no idea how to get established,
        # and wanted the vectors from BIG that Heathrow gives.)
        # (Nor in Britain at all: "cleared ILS 27R" from 14,000 ft down the NUGR1H, which ends at BNN; its FMS had nothing
        # after BNN, and the flight went on over London and out to sea.)
        onward = join is None and not geo.icao.upper().startswith(VECTORED_FROM_STAR) \
            and (way := self._transition_from(target.ident, runway)) is not None and _path_nm(way) <= ONWARD_MAX_NM
        where = procedures.progress(geo, fixes[:fixes.index(target) + 1], own.lat, own.lon, target)
        if where is not None and where.off_nm > procedures.ON_PATH_NM and self._heading_for(own, fixes[0]):
            # Still on the way in to where it starts, pointed at it: on the arrival as filed, its miles from here.
            return join is not None or onward, where.left_nm + where.off_nm
        if where is None or where.off_nm > procedures.ON_PATH_NM or (join is not None and where.left_nm <= 0):
            return None
        if join is None and not onward and geo.distance_nm(own.lat, own.lon) <= VECTOR_FROM_NM \
                and procedures.shortcut_nm(geo, end, fixes, target, own.lat, own.lon, own.hdg_true,
                                           slow=own.gs_kt < vectors.SLOW_KT) >= procedures.SHORTCUT_NM:
            # The rest of it goes on past the field (the WYNDE3's downwind for O'Hare's east flow, landing west): off it
            # now, onto a base, not flown out past the airport and turned back round.
            return None
        return join is not None or onward, where.left_nm

    @staticmethod
    def _heading_for(own: OwnshipState, fix) -> bool:
        """Flying towards ``fix`` (within 30 degrees of it) and no more than 60 miles from it."""
        if fix is None or haversine_nm(own.lat, own.lon, fix.lat, fix.lon) > 60.0:
            return False
        to = bearing_deg(own.lat, own.lon, fix.lat, fix.lon)
        return abs(((to - own.hdg_true + 540) % 360) - 180) <= 30.0

    def _star_entry(self, first):
        """The plan's fix just before the STAR's first, where the STAR begins (its name's fix: BEANO for BEANO3), or None."""
        plan = list(self.route.fixes)
        i = next((k for k, f in enumerate(plan) if f is first), None)
        if not i:
            return None
        before = plan[i - 1]
        star = re.sub(r"\d+[A-Z]?$", "", (self.cfg.star or "").upper())  # BEANO3: BEANO, BLM3G: BLM
        # (a five-letter fix's STAR is named by four of them: VUTEB's is VUTE3E)
        named = before.ident.upper() == star or (len(star) == 4 and len(before.ident) == 5 and before.ident.upper().startswith(star))
        return before if star and named else None

    def _transition_from(self, fix: str, runway: str) -> tuple | None:
        """The planned approach's transition (its fixes, from the sim's navdata) that starts at ``fix``, or None."""
        plan = self._arrival_plan(self.state.aircraft) if self.state.aircraft is not None else None
        approach = plan["approach"] if plan else None
        routes = self._approach_routes.get((self.state.flight.destination or "").upper(), ())
        if approach is None or not routes:
            return None
        family = APPROACH_ROUTE_KINDS.get(approach.kind.upper(), ())
        for route in routes:
            if route.kind not in family or route.runway.upper() != runway.upper() \
                    or (approach.suffix and route.suffix and route.suffix != approach.suffix):
                continue
            for transition in route.transitions:
                if transition and transition[0].ident.upper() == fix.upper():
                    return transition
        return None

    def _speed_control(self, own: OwnshipState, t: float, facility: Facility) -> bool:
        """ "Reduce speed to 210 knots": only worth saying to something fast enough to need it."""
        ctx = self.tracker.context
        if own.ias_kt < SPEED_CONTROL_MIN_KT or ctx.destination_distance_nm is None:
            return False
        assigned = self.state.assignments.speed_kt
        to_go = ctx.destination_distance_nm
        runway = self.state.assignments.arrival_runway
        if self._vector_leg in ("join", "downwind") and runway and (leg := self._vector(own, runway)) is not None \
                and leg.track_nm > FAR_ROUND_NM:
            to_go = max(to_go, leg.track_nm)  # vectored: the miles round the pattern, not abeam the field ("maintain
            # 180 until five mile final" on a downwind 30 miles from landing)
        star_kt = self._star_speed()
        spacing = self._arrival_ahead_nm(own)
        if {"speed180", "speed160"} & self.state.flags:
            return False  # its last speed, "until five mile final", is given once ("180 until five mile final", then 160
            # sixteen seconds later, then "slow to 160": "saying speed twice is weird, just choose one")
        due = [gate for gate in SPEED_GATES if to_go <= gate[0]]
        for distance, speed, flag in reversed(due) if due and due[-1][1] < 200 else SPEED_GATES:
            if assigned is not None and speed >= assigned:
                continue  # slowed down already: never sped up again (210, then "maintain 250", then 180)
            if speed != 250 and (spacing is None or spacing > SPEED_SPACING_NM):
                continue  # nobody close ahead to keep apart from: no slowing down for its own sake ("you don't need
                # speed to be reduced every approach, just if needed"); 250 below 10,000 is the rule anyway
            if star_kt and speed > star_kt:
                continue  # off the STAR at its published 210: never faster than it (its speed, or slower)
            if speed == 250 and own.alt_indicated_ft >= SPEED_LIMIT_BELOW_FT:
                continue
            if speed == 250 and spacing is not None and spacing <= SPEED_SPACING_NM \
                    and any(s < 250 and to_go <= d + SPEED_SOON_NM for d, s, _ in SPEED_GATES):
                continue  # 210 in a few miles: that one alone ("speed 250", then "reduce to 210" 28 seconds later)
            if speed < 200 and self._vector_leg is None and "approach" not in self.state.clearances \
                    and not self._placed_for_final(own):
                continue  # still to be vectored round: "180 until five mile final", then a turn onto the downwind
            if to_go <= distance and own.ias_kt > speed + 20 and flag not in self.state.flags:
                self.state.flags.add(flag)
                self._vector_t = t
                if speed < 200:
                    # The last speed for the spacing: kept to until five miles out, and watched (conditions.py).
                    self._schedule(t, "approach.speed_until", {"speed": speed}, facility, delay=False,
                                   on_issue=lambda s=speed: (self._assign(speed_kt=s), self._speed_until(t, s)))
                    return True
                self._schedule(t, "approach.speed", {"speed": speed}, facility, delay=False,
                               on_issue=lambda s=speed: self._assign(speed_kt=s))
                return True
        return False

    def _arrival_ahead_nm(self, own: OwnshipState) -> float | None:
        """Miles to the nearest arrival ahead: airborne, low, nearer the destination than this flight; None for none."""
        ctx = self.tracker.context
        dest = self.geometry(self.state.flight.destination) if self.state.flight.destination else None
        if dest is None or ctx.destination_distance_nm is None:
            return None
        lat, lon = dest.airport.lat, dest.airport.lon
        mine = _distance_nm(own.lat, own.lon, lat, lon)
        best = None
        for target in self._traffic.values():
            if target.on_ground or target.alt_ft - dest.airport.elev_ft > 12000 or self._climbing(target):
                continue
            if _distance_nm(target.lat, target.lon, lat, lon) >= mine:
                continue
            d = _distance_nm(own.lat, own.lon, target.lat, target.lon)
            best = d if best is None else min(best, d)
        return best

    def _star_speed(self) -> int:
        """The last published speed on the filed STAR (the sim's navdata: its common part and the runway's
        transition), knots; 0 for none known."""
        legs = self._star_legs.get((self.cfg.star or "").upper(), ())
        runway = (self.state.assignments.arrival_runway or "").upper()
        on = [leg for leg in legs if not leg.transition or leg.transition.upper() in (f"RW{runway}", f"RW{runway[:2]}B")]
        return next((leg.speed_kt for leg in reversed(on) if leg.speed_kt), 0)

    @staticmethod
    def _turn_towards(current: float, target: int) -> str | None:
        """ "left" or "right" for the shorter way round, or None when it is barely a turn at all."""
        difference = ((target - current + 540) % 360) - 180
        if abs(difference) < MIN_TURN_DEG:
            return None
        return "right" if difference > 0 else "left"

    def _vector_heading(self, own: OwnshipState, runway: str) -> int | None:
        plan = self._vector_plan(own, runway)
        return plan[0] if plan is not None else None

    def _vector_plan(self, own: OwnshipState, runway: str) -> tuple[int, bool] | None:
        """A magnetic heading for the next leg onto ``runway``'s final (vectors.py), and whether it joins it."""
        leg = self._vector(own, runway)
        return (self._vector_to(own, leg.heading_true), leg.leg == "intercept") if leg is not None else None

    def _vector(self, own: OwnshipState, runway: str) -> vectors.Vector | None:
        geo = self.geometry(self.state.flight.destination)
        end = geo.end(runway) if geo is not None else None
        if geo is None or end is None:
            return None
        after, side = self._vector_leg, self._vector_side
        if after is None and abs(((own.hdg_true - end.heading_true + 540) % 360) - 180) > 135:
            # Off the end of an arrival that flew it out on a downwind (Fort Lauderdale's CUUDA3, ending 11 miles out
            # abeam the final): on the downwind already, the base turn given with its lead, not a leg late.
            out, lateral = vectors.frame(geo, end, own.lat, own.lon)
            if 2.0 <= abs(lateral) <= 9.0 and out > 0:
                after, side = "downwind", (1.0 if lateral >= 0 else -1.0)
        leg = vectors.vector(geo, end, own.lat, own.lon, slow=own.gs_kt < vectors.SLOW_KT, after=after,
                             side=side, heading_true=own.hdg_true, visual=self._visual_vectors,
                             speed_kt=own.gs_kt)
        # Too high to turn in: out on a downwind first. With some give either way, so it doesn't flip at the line (Bozeman:
        # base, downwind, base, 100 ft either side of it): turned onto base already, it stays there unless well over
        # (and is taken down on it); sent out on the downwind, it turns in once it's clearly low enough.
        margin = TOO_HIGH_ON_BASE_FT if self._vector_leg == "base" else -TOO_HIGH_TURN_IN_FT \
            if self._vector_leg == "downwind" else 0.0
        if leg.leg in ("straight_in", "base", "intercept") and self._vector_leg != "intercept" \
                and vectors.too_high(leg, own.alt_indicated_ft, geo.airport.elev_ft, slow=own.gs_kt < vectors.SLOW_KT,
                                     margin_ft=margin):
            return vectors.extended(geo, end, own.lat, own.lon)  # (its own side: the one it's on now)
        if self.cfg.unscripted and self._extend_for_gap(own, runway, leg):
            return vectors.extended(geo, end, own.lat, own.lon)  # the one ahead too close to turn in behind
        return leg

    @staticmethod
    def _magnetic(own: OwnshipState, true: float) -> int:
        """A true heading as a magnetic one, to the degree."""
        magvar = ((own.hdg_true - own.hdg_mag + 180) % 360) - 180
        return int(round((true - magvar) % 360)) % 360 or 360

    @staticmethod
    def _vector_to(own: OwnshipState, true: float) -> int:
        """A true heading as the magnetic one a controller gives: to the nearest five degrees ("heading 080", never
        079). Not to tens: a 30 degree cut onto Orlando's 35R came out as 43."""
        magvar = ((own.hdg_true - own.hdg_mag + 180) % 360) - 180
        return round_heading(true - magvar)

    def _intercept_altitude(self, own: OwnshipState, plan: dict[str, Any], level: int | None = None) -> int:
        """Joining the final: at or under the glideslope from where the aircraft will meet it, in thousands. ``level``: where
        it's been cleared to: kept where that's under the glideslope, never above it."""
        geo = self.geometry(self.state.flight.destination)
        leg = self._vector(own, plan["final"])
        if geo is None or leg is None:
            return plan["approach_alt"]
        joins = leg.join_nm if leg.join_nm is not None else leg.track_nm
        if level is not None and level <= geo.airport.elev_ft + joins * vectors.GLIDESLOPE_FT_PER_NM:
            return level  # ("maintain 4,000 until established", what it has: not a third altitude for the last mile)
        under = geo.airport.elev_ft + joins * 0.9 * vectors.GLIDESLOPE_FT_PER_NM
        # Never into the ground on the way to the final: Zurich's ILS 34 was "maintain 3,500 until established" over the
        # hills south of the field, a minute after "the minimum altitude in your area is 6,500 feet"
        floor = self._terrain_floor(own, leg.heading_true) or 0
        altitude = max(plan["approach_alt"], int(under // 500 * 500), floor)
        return altitude if level is None else min(level, altitude)

    def _arrival_stop(self, plan: dict[str, Any]) -> int | None:
        """The one altitude an arrival is brought down to and flies its vectors at, until it's cleared for the approach:
        3,000 to 6,000 above a field with no mountains round it, clear of everything within 25 miles. None in the
        mountains (Zurich, Geneva): down in steps there, as the ground allows."""
        geo = self.geometry(self.state.flight.destination)
        if geo is None:
            return None
        stop = int(math.ceil(plan["arrival_alt"] / 1000.0)) * 1000
        if stop - geo.airport.elev_ft > ONE_STOP_FT:
            return None
        given = self.state.assignments.altitude_ft  # (4,000 given already: it stays 4,000, whatever this says now)
        return given if given is not None and stop <= given <= geo.airport.elev_ft + ONE_STOP_FT else stop

    def _step_altitude(self, own: OwnshipState, plan: dict[str, Any]) -> int:
        """Where approach wants the arrival now: down with the miles still to fly (vectors.step_altitude), and never
        held up by a long way round for the sequence: no higher than the miles to the field call for, plus a thousand
        (San Juan kept a flight at 11,000 at thirty miles, its vectors stretched behind three others)."""
        if (stop := self._arrival_stop(plan)) is not None:
            return stop
        leg = self._vector(own, plan["final"])
        geo = self.geometry(self.state.flight.destination)
        if leg is None or geo is None:
            return plan["approach_alt"]
        by_track = vectors.step_altitude(leg.track_nm, geo.airport.elev_ft, plan["approach_alt"])
        by_distance = vectors.step_altitude(geo.distance_nm(own.lat, own.lon), geo.airport.elev_ft, plan["approach_alt"]) + 1000
        return min(by_track, by_distance)

    def _set_arrival(self, runway: str | None, kind: str | None, own: OwnshipState | None, letter: str = "") -> Approach | None:
        """The pilot's choice of arrival runway and approach, if the airport and the weather allow it. ``letter``: the
        one of several it is ("the RNAV Zulu"): that one or none, never the Yankee in its place."""
        st = self.state
        geo = self.geometry(st.flight.destination)
        plan = self._arrival_plan(own) if own is not None else None
        runway = runway or (plan["approach"].landing_runway if plan else None)
        end = geo.end(runway) if geo is not None and runway else None
        if end is None or own is None:
            return None
        weather = self.weather.surface(st.flight.destination or "", self.tracker.context_builder.airports)
        if weather is not None and components(end, weather)[0] < -MAX_TAILWIND_REQUEST_KT:
            return None
        if kind == "VISUAL" and weather is not None and weather.visibility_sm is not None and weather.visibility_sm < 3:
            return None
        wanted = kind if kind in APPROACH_KINDS else None
        if letter and wanted is not None and geo is not None and geo.airport.approaches:
            info = self.current_atis(st.flight.destination)
            approach = lettered_approach(geo.airport, end.ident, wanted, letter,
                                         Aircraft(st.flight.aircraft_type, self._callsign().is_airline),
                                         info.outages if info is not None else Outages())
            if approach is None:
                return None
        else:
            approach = self._approach_for(end.ident, has_ils=end.has_ils, requested=wanted)
        if wanted is not None and not same_approach(approach.kind, wanted):
            return None  # the airport doesn't have that approach: "unable", with the wind or as it stands
        self._approach_kind = approach
        self._assign(arrival_runway=approach.landing_runway, approach=approach.display)
        return approach

    def _turn_request(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> None:
        """"Left turn after departure": tower approves it, or asks for runway heading."""
        turn = interp.values.get("turn", "left")
        st = self.state
        if facility.controller != "tower" or st.phase is None or P(st.phase) not in (P.RUNWAY_HOLD, P.TAXI_OUT, P.TAKEOFF,
                                                                                      P.DEPARTURE):
            self._schedule(t, "common.unable", {}, facility)
            return
        approved = self._random().random() < 0.85
        self._schedule(t, "tower.turn_approved" if approved else "tower.turn_unable", {"turn": turn}, facility,
                       expects_readback=False)

    def _arrival_runway_changed(self, own: OwnshipState):
        """The runway to give now, when the destination's ATIS has changed its landing runways since the arrival's was
        given (or there was none then: the runway was a guess) and that one isn't among them any more; else None. Not
        just a runway other than the ATIS's: a STAR down a final of its own (Indianapolis's GIIBS4 to 32, with 05L in
        use) is flown to its runway."""
        st = self.state
        info = self.current_atis(st.flight.destination)
        if info is None or info.operations is None:
            return None
        landing = tuple(info.operations.landing)
        seen, self._arrival_landing = self._arrival_landing, landing
        if seen == landing or st.assignments.arrival_runway in landing:
            return None
        end = self._runway_end(st.flight.destination, own)
        return end if end is not None and end.ident != st.assignments.arrival_runway else None

    def _tailwind_on(self, icao: str | None, runway: str) -> bool:
        """More than a breath of tailwind on that runway now: a change of runway in use worth a new taxi route (with
        the wind calm the ATIS can turn the other way and back; a taxi isn't sent round for that)."""
        geo = self.geometry(icao)
        end = geo.end(runway) if geo is not None else None
        weather = self.weather.surface(icao or "", self.tracker.context_builder.airports)
        return end is not None and weather is not None and components(end, weather)[0] < -RUNWAY_CHANGE_TAILWIND_KT

    def _runway_request(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> None:
        st = self.state
        runway, kind = interp.values.get("runway"), interp.values.get("approach")
        if facility.controller == "tower" and st.phase is not None and P(st.phase) is P.RUNWAY_HOLD:
            # "Tower, holding short 25L, we'd like the departure": a departure request, not a runway change.
            self._on_request(replace(interp, intent="ready_for_departure"), facility, t)
            return
        if own is not None and own.on_ground and st.phase in (P.PARKED, P.TAXI_OUT):
            geo = self.geometry(st.flight.origin)
            end = geo.end(runway) if geo is not None and runway else None
            weather = self.weather.surface(st.flight.origin or "", self.tracker.context_builder.airports)
            if end is not None and self._closed(st.flight.origin, end.ident):
                self._schedule(t, "common.runway_closed", {"runway": end.ident}, facility)
                return
            if end is None or "takeoff" in st.clearances:
                self._schedule(t, "common.unable", {}, facility)
                return
            if weather is not None and components(end, weather)[0] < -MAX_TAILWIND_REQUEST_KT:
                self._schedule(t, "common.unable_runway", {"runway": end.ident, "wind": weather.wind}, facility)
                return
            self._departure_override = end.ident
            if "taxi" in st.clearances and facility.controller == "ground":
                self._taxi_out(t, facility, own, atis=st.assignments.atis)  # a new route to the new runway
            else:
                # Something to expect, not a clearance: no readback owed ("did you copy?" to a "thank you" at Toronto).
                self._schedule(t, "common.expect_runway", {"runway": end.ident}, facility, expects_readback=False,
                               on_issue=lambda: self._assign(departure_runway=end.ident))
            return
        if facility.controller == "tower" and own is not None and not own.on_ground and runway:
            self._tower_runway(runway, facility, t, own)  # "request runway 01" on final: cleared to land there
            return
        if self._sidestep_request(own, facility, runway, t):
            return  # "request side-step to 28L", cleared for the approach to 28R
        given, cleared = Approach.parse(str(st.assignments.approach or "")), st.clearances.get("approach")
        asked_letter = approach_letter(normalize(interp.text or ""))
        if cleared is not None and given is not None and kind and same_approach(given.kind, kind) \
                and asked_letter in ("", given.suffix) and runway in (None, given.runway) \
                and (issued := st.issued.get(cleared.instruction_id)) is not None and "frequency" not in issued.slots:
            # The one it's cleared for already: that clearance again, not "unable".
            self._schedule(t, issued.instruction_id, issued.slots, facility, expects_readback=False)
            return
        if not self._airborne_controller(facility, own) or "approach" in st.clearances:
            self._schedule(t, "common.unable", {}, facility)
            return
        named = charted_visuals.requested(st.flight.destination, runway or st.assignments.arrival_runway, interp.text or "")
        if named is not None and own is not None:
            # "Request the River Visual": the named one, in the weather for it.
            if not self._visual_weather():
                self._schedule(t, "common.unable", {}, facility)
                return
            self._approach_kind = named
            self._assign(arrival_runway=named.landing_runway, approach=named.display)
            self._schedule(t, "common.expect_approach", {"approach": named}, facility)
            return
        if runway and self._closed(st.flight.destination, runway):
            self._schedule(t, "common.runway_closed", {"runway": runway}, facility)
            return
        approach = self._set_arrival(runway, kind, own, approach_letter(normalize(interp.text or "")))
        if approach is None:
            weather = self.weather.surface(st.flight.destination or "", self.tracker.context_builder.airports)
            geo = self.geometry(st.flight.destination)
            if runway and weather is not None and geo is not None and geo.end(runway) is not None:  # too much tailwind
                self._schedule(t, "common.unable_runway", {"runway": runway, "wind": weather.wind}, facility)
            else:
                self._schedule(t, "common.unable", {}, facility)
            return
        self._schedule(t, "common.expect_approach", {"approach": approach}, facility)

    def _tower_runway(self, runway: str, facility: Facility, t: float, own: OwnshipState) -> None:
        st = self.state
        geo = self.geometry(st.flight.destination)
        end = geo.end(runway) if geo is not None else None
        weather = self.weather.surface(st.flight.destination or "", self.tracker.context_builder.airports)
        if end is None:
            self._schedule(t, "common.unable", {}, facility)
        elif self._closed(st.flight.destination, end.ident):
            self._schedule(t, "common.runway_closed", {"runway": end.ident}, facility)
        elif weather is not None and components(end, weather)[0] < -MAX_TAILWIND_REQUEST_KT:
            self._schedule(t, "common.unable_runway", {"runway": end.ident, "wind": weather.wind}, facility)
        else:
            self._assign(arrival_runway=end.ident)
            st.clearances.pop("landing", None)
            self._clear_to_land(t, own, facility, delay=True, runway=end.ident)

    def _return(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> None:
        """Back to the departure airport: it becomes the destination, and the arrival flow starts over."""
        st = self.state
        origin = st.flight.origin
        if not self._airborne_controller(facility, own) or origin is None or self.geometry(origin) is None:
            self._schedule(t, "common.unable", {}, facility)
            return
        self._new_destination(origin)
        plan = self._arrival_plan(own)
        if plan is None:
            self._schedule(t, "common.roger", {}, facility)
            return
        altitude, _ = self._arrival_altitude(plan["arrival_alt"], own, "center")
        self._schedule(t, "common.return", {"destination": self._airport_name(origin), "altitude": altitude,
                                            "approach": plan["approach"]}, facility,
                       on_issue=lambda: self._assign(altitude_ft=altitude, approach=plan["approach"].display,
                                                     arrival_runway=plan["approach"].landing_runway),
                       note=self._altimeter_note(origin))
        st.flags.add("descend")  # the return clearance is the descent

    def _go_around(self, interp: Interpretation | None, facility: Facility, t: float, own: OwnshipState | None) -> None:
        """Runway heading, climb, and back to approach for another try."""
        st = self.state
        if interp is not None and own is not None and self._going_around and facility.controller == "approach":
            self._go_around_checkin(t, facility, own)  # "going around" to approach, sent there by tower
            return
        if own is None or self._going_around:
            return
        self._going_around, self._go_around_t = True, self._t  # until approach clears the next approach
        self._assign(heading=None)
        self._heading_given = None
        self._vector_leg = self._vector_side = None  # vectored round again from wherever the missed approach leaves it
        self._vectors_named = False  # "vectors ILS 32" once more, on the first heading of the new approach
        st.flags.discard("approach_tower")  # the next approach is handed to tower like the first
        for kind in ("approach", "landing"):
            st.clearances.pop(kind, None)
        st.pending = None
        plan = self._arrival_plan(own)
        geo = self.geometry(st.flight.destination)
        altitude = plan["approach_alt"] if plan else int(math.ceil(((geo.airport.elev_ft if geo else 0) + 2000) / 100) * 100)
        if (floor := self._terrain_floor(own)) is not None and floor > altitude:
            # Never under the minimum vectoring altitude around the field: San Diego's go-around went to 2,000 and was
            # vectored at it toward the hills, 1,200 ft above the ground and falling.
            altitude = int(math.ceil(floor / 1000.0) * 1000)
        radar = self.facility("approach") or self._center()
        if facility.controller == "tower" and radar is not None:
            self._schedule(t, "tower.go_around", {"altitude": altitude, "station": radar.station, "frequency": radar.mhz},
                           facility, handoff_to=radar, on_issue=lambda: self._assign(altitude_ft=altitude))
        else:
            self._schedule(t, "approach.missed", {"altitude": altitude}, facility, on_issue=lambda: self._assign(altitude_ft=altitude))

    def _star_request(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> None:
        """"Request the STAR" / "resume own navigation": direct to the filed arrival's next fix ahead, the headings
        over. A pilot vectored far off the arrival had no way to ask for it. Unable without an arrival filed, with
        none of its fixes still ahead, or once cleared for the approach."""
        st = self.state
        star = self.cfg.star
        fixes = list(self.route.procedure(star, "DSC")) if star and own is not None else []
        if star and fixes and (entry := self._star_entry(fixes[0])) is not None:
            fixes = [entry, *fixes]  # (its first fix is the one it starts from: "BEANO3" from BEANO)
        on_star = {f.ident for f in fixes}
        route = self._route_points() if fixes else []  # (the route's progress is the whole route's: the next fix on it)
        i = self._next_fix(own, route) if route and own is not None else None
        ahead = [p for p in route[i:] if p[0] in on_star] if i is not None else []
        if not ahead or "approach" in st.clearances or self._going_around:
            self._schedule(t, "common.unable", {}, facility)
            return
        fix, lat, lon = ahead[0]

        def resume() -> None:
            self._assign(heading=None)
            self._heading_given = None
            self._vector_leg = self._vector_side = None
            self._star_asked = (fix, lat, lon)

        self._schedule(t, "common.direct", {"fix": fix}, facility, on_issue=resume)

    def _go_around_checkin(self, t: float, facility: Facility, own: OwnshipState) -> None:
        """Back with approach after going around ("going around, 1,000 climbing 2,200"): radar contact, the altitude
        tower gave, and vectors for another go. (Until now it got no answer at all.)"""
        plan = self._arrival_plan(own)
        altitude = self.state.assignments.altitude_ft or int(round(own.alt_indicated_ft, -2))
        self._checked_in.add(facility.station)
        if plan is None:
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return
        self._schedule(t, "approach.go_around_checkin", {"station": facility.station, "altitude": altitude,
                                                         "approach": plan["approach"]}, facility,
                       on_issue=lambda: self._assign(altitude_ft=altitude))

    def _pirep(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> None:
        self._take_report(interp.text or "", own)  # kept: the next ride question has it (rides.py)
        self._schedule(t, "common.pirep", {}, facility)

    def _traffic_reply(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> list[BusEvent] | None:
        if is_question(interp.text or "") or asks(interp.text or ""):
            return self._phrase(interp, facility, t, "answer", otherwise="common.unable")  # "what's that traffic off our left": it went unanswered
        if interp.values.get("traffic") == "in_sight" or "sight" in interp.text.lower():
            self._schedule(t, "common.roger", {}, facility)  # "looking" and "negative contact" need no answer

    # --- non-routine: emergencies, questions, requests without a procedure --------------------------------

    def _cancel_emergency(self, text: str, facility: Facility, t: float) -> list[BusEvent]:
        """"Cancel the emergency", "cancel mayday", "no longer an emergency": the emergency over (or never one: a
        Mayday speech-to-text made up in the noise at the end of "copy information"). Back to the ordinary flight."""
        st = self.state
        if "emergency" not in st.flags:
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return []
        for flag in ("emergency", "emergency_priority", "emergency_priority_due"):
            st.flags.discard(flag)
        self._emergency_told = {}
        if getattr(self, "diversion", None) is not None:
            self.diversion.offer_due_t = None
        self._schedule(t, "common.emergency_cancelled", {}, facility, expects_readback=False)
        return [self._alert(t, "emergency_cancelled", text)]

    def _emergency(self, interp: Interpretation, facility: Facility, t: float) -> list[BusEvent]:
        """An emergency declared, and everything that follows from it.

        The first call gets the questions; once the details are in, the flight is given priority and
        the shortest way to the ground. After that ``_emergency_handling`` keeps it: the approach is
        cleared early, tower clears the landing whatever the sequence, and nobody chases readbacks.
        """
        st = self.state
        own = st.aircraft
        out: list[BusEvent] = []
        if "emergency" not in st.flags:
            st.flags.add("emergency")
            self._emergency_told = {}
            out.append(self._alert(t, "emergency", interp.text))
            self._emergency_started(t)
        details = {**_emergency_details(interp.text), **interp.values}
        told = dict(self._emergency_told)
        # "Mayday, engine fire, request vectors to the nearest airport", "intentions are to land at the nearest": where it wants to go.
        said = match_intents(normalize(interp.text))
        divert = next((m for m in said if m.intent == "request_diversion"), None)
        back = next((m for m in said if m.intent == "request_return"), None)
        wants_down = divert is not None or back is not None or WANTS_DOWN.search(interp.text or "") is not None
        airborne = own is not None and not own.on_ground and facility.controller in ("departure", "center", "approach")
        if airborne and wants_down and "emergency_priority" in st.flags:
            # The priority's been given and this is the answer to "say intentions": it asked four times over and never acted.
            self._emergency_told.update(details)
            if back is not None:
                self._return(interp, facility, t, own)
            elif self.diversion.target is not None and not (divert is not None and divert.values.get("fix")):
                self._schedule(t, "common.roger", {}, facility, expects_readback=False)  # (on the way there already)
            else:
                fix = divert.values.get("fix") if divert is not None else None
                self._divert(Interpretation(kind="request", intent="request_diversion", text=interp.text, values={"fix": fix} if fix else {}),
                             facility, t, own)
            return out
        if details and "fuel" not in details and (endurance := self._endurance()) is not None:
            details["fuel"] = endurance  # the sim knows; no need to make the pilot work it out
        # (What's wrong is said once: "mayday on the ILS" to tower isn't news, nor "Say intentions" on short final.)
        new = {k: v for k, v in details.items() if told.get(k) != v and not (k == "emergency" and k in told)}
        self._emergency_told.update(details)
        if new and wants_down:
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)  # (nothing to ask: the intentions came with it)
        elif new:
            parts = [details.get("emergency", ""), f"{details['souls']} souls" if "souls" in details else "",
                     f"{details['fuel']} of fuel" if "fuel" in details else ""]
            text = ", ".join(p for p in parts if p)
            self._schedule(t, "common.emergency_copied", {"message": Phrase(text, text)}, facility)
        elif told and not airborne:
            self._schedule(t, "common.equipment", {}, facility, expects_readback=False)  # (asked already; ground and tower have no vectors to give)
        elif told and airborne and "emergency_priority" in st.flags:
            self._emergency_priority(t, own, facility)  # nothing new: where it stands, not "say intentions" once more
        elif "emergency_asked" in st.flags:
            self._schedule(t, "common.emergency_intentions", {}, facility, expects_readback=False)
        else:
            st.flags.add("emergency_asked")
            self._schedule(t, "common.emergency", {}, facility)
        if divert is not None or (wants_down and back is None):
            self.diversion.asked, self.diversion.asked_fix = True, divert.values.get("fix") if divert is not None else None
        if "emergency_priority" not in st.flags and own is not None and not own.on_ground \
                and facility.controller in ("departure", "center", "approach"):
            if not self._priority_ready(t):
                st.flags.add("emergency_priority_due")  # the airports around are on their way: then
            elif self.diversion.asked:
                self._divert_asked(t, own, facility)
            else:
                self._emergency_priority(t, own, facility)
        return out

    def _endurance(self) -> str | None:
        """How long the fuel on board lasts at the current burn, as ATC would write it down."""
        own = self.state.aircraft
        if own is None or own.fuel_lb is None or not own.fuel_flow_pph or own.fuel_flow_pph <= 0:
            return None
        minutes = int(round(own.fuel_lb / own.fuel_flow_pph * 60))
        if minutes < 1 or minutes > MAX_ENDURANCE_MIN:
            return None
        hours, minutes = divmod(minutes, 60)
        return f"{hours} plus {minutes:02d}" if hours else f"{minutes} minutes"

    def _emergency_handling(self, own: OwnshipState) -> bool:
        """With an emergency running, get the aircraft down: clear the approach as soon as there is one
        to clear, and let tower clear the landing without waiting for a report from the pilot."""
        st, ctx, t = self.state, self.tracker.context, own.t
        tuned = st.comms.tuned
        if "emergency" not in st.flags or tuned is None or own.on_ground:
            return False
        if "emergency_priority_due" in st.flags and tuned.controller in ("departure", "center", "approach") \
                and self._priority_ready(t):
            if self.diversion.asked:
                self._divert_asked(t, own, tuned)
            else:
                self._emergency_priority(t, own, tuned)
            return True
        if tuned.controller == "approach" and "approach" not in st.clearances and self._arrival_plan(own) is not None:
            self._clear_approach(t, own, tuned, delay=False)
            return True
        if tuned.controller == "tower" and "landing" not in st.clearances and ctx.destination_distance_nm is not None \
                and ctx.destination_distance_nm <= EMERGENCY_LAND_NM:
            self._clear_to_land(t, own, tuned, delay=False)
            return True
        return False

    def _answer(self, interp: Interpretation, facility: Facility, t: float) -> list[BusEvent]:
        """Information the engine has (altimeter, wind, runway, ...) is answered from sim data; the rest is
        worded by the language model from the same facts, or "unable"."""
        st = self.state
        topic = interp.values.get("topic", "other")
        if topic in ("other", "", None) and (asked := question_topic(interp.text or "")) is not None:
            topic = asked  # the words say what it's about where the model didn't ("what am I cleared down to?")
        if topic == "frequency":
            named = next((CONTROLLER_WORDS[w] for w in interp.text.lower().replace("?", " ").replace(".", " ").split()
                          if w in CONTROLLER_WORDS and CONTROLLER_WORDS[w] != facility.controller), None)
            target = self.facility(named) if named else st.comms.expected
            own = st.aircraft
            elsewhere = next((f for f in self.facilities if f.controller == named and f.airport == st.flight.destination), None) \
                if named in ("tower", "ground") and own is not None and not own.on_ground and not self._arriving else None
            if elsewhere is not None:
                # Asked in the cruise for the destination's tower: told it. It got "contact Paine Tower", the airport it left.
                self._schedule(t, "common.info", {"message": Phrase(f"{elsewhere.station} {speech.frequency_display(elsewhere.mhz)}",
                                                                    f"{elsewhere.station} {speech.frequency(elsewhere.mhz)}")},
                               facility, expects_readback=False)
                return []
            if named == "tower" and target is not None and own is not None and not own.on_ground \
                    and "approach" not in st.clearances and self._works_approach(own) and self._arrival_plan(own) is not None:
                self._clear_approach(t, own, facility, delay=True)  # "cleared ILS runway 13 approach, contact tower"
                return []
            if target is not None and target != facility:
                if named == "tower" and facility.controller == "ground":
                    st.flags.add("handoff_tower")  # the pilot has it now; no second "contact tower"
                self._handoff(t, "common.contact", facility, target, delay=True)
                return []
        text = interp.text or ""
        exact = False
        if topic in ("ride", "clearance") and (known := self._answer_message(topic, text)) is not None:
            # The ride reports, or what the flight's cleared for: the state has the answer, the model may word it.
            if self.phraser is not None and self.llm_mode in ("mostly_llm", "llm"):
                return self._phrase(interp, facility, t, "answer", known=known, require=False,
                                    otherwise=Phrase(known.display, known.spoken))
            self._schedule(t, "common.ride_report" if topic == "ride" else "common.confirm_clearance", {"message": known},
                           facility, expects_readback=False)
            return []
        if (lengths := self._runway_lengths(text, facility)) is not None:
            message, answers_it, exact = lengths, True, True  # "how long is runway 24R?": the airport data has it
        else:
            message = self._answer_message(topic, text)
            elsewhere = topic in ("weather", "wind") and self._weather_elsewhere(text) is not None
            # The sim's data answers the question only when it asks for the topic and nothing more: "say altimeter",
            # not "how long is runway 24R" (which isn't "which runway") or "any weather en route" (not here and now).
            # ... and the pilot's own words are about the topic: the model's label alone ("weather" for "anything going
            # on at San Francisco?") doesn't make the wind and altimeter the answer.
            answers_it = message is not None and (elsewhere or self._asks_only_topic(text, facility, topic)) \
                and question_topic(text) == topic
        plain = answers_it and self._plain_question(text, facility)
        # The model's reply must give the data's answer when it is exactly the answer: a runway's length, or a plain
        # "say altimeter". To "anything going on at San Francisco?" (read as about the weather) it's only a fact.
        require = exact or plain
        if self.phraser is not None and (self.llm_mode in ("mostly_llm", "llm") or not plain):
            # The model words the answer to what was asked, from the facts (the data's answer among them when it is
            # one), and says what isn't known. Failing that, the data's answer if it answers it, else "not available":
            # never the answer to a different question.
            return self._phrase(interp, facility, t, "answer", known=message if answers_it else None, require=require)
        if answers_it:
            self._schedule(t, "common.info", {"message": message}, facility)
            return []
        self._schedule(t, "common.info", {"message": self.library.say("unavailable")}, facility)
        return []

    def _airport_here(self, facility: Facility | None) -> str | None:
        """The airport a question to ``facility`` is about by default: its own, else the one the flight is at or going to."""
        st = self.state
        arriving = self._arriving
        return (facility.airport if facility is not None else None) or (st.flight.destination if arriving else st.flight.origin)

    def _runway_lengths(self, text: str, facility: Facility) -> Phrase | None:
        """The answer to "how long is runway 24R?" (or "the runway": the one in use) from the airport data, or None
        when that isn't the question or the data has no such runway."""
        words = re.findall(r"[a-z']+", text.lower())
        if "runway" not in words or not ({"long", "length"} & set(words)):
            return None
        geo = self.geometry(self._airport_here(facility))
        if geo is None:
            return None
        ends = {end.ident: r for r in (g.runway for g in geo.runways) for end in (r.primary, r.secondary)}
        # "24 right", "two four R": (24, "R"); a number alone is either side.
        said = self._runways_said(text)
        asked = [ident for ident in ends if (m := re.fullmatch(r"(\d{1,2})([LRC]?)", ident))
                 and any(n == int(m.group(1)) and side in ("", m.group(2)) for n, side in said)]
        if not asked and (in_use := self._runway_in_use(self.state.aircraft)) in ends:
            asked = [in_use]
        if not asked:
            return None
        parts = [Phrase(*self.library.fill("runway {runway} is {length} feet", {"runway": ident, "length":
                                          int(round(ends[ident].length_m * 3.28084))}, context="runway length"))
                 for ident in asked]
        return sum(parts[1:], parts[0])

    @staticmethod
    def _runways_said(text: str) -> set[tuple[int, str]]:
        """The runways named in ``text``: (24, "R") for "24 right" or "two four R"; a number with no side counts only
        next to the word "runway" ("one last thing, how long is runway 19L" is 19L, never runway 1), and only when no
        runway with a side was named."""
        tokens = normalize(text)
        sided, bare = set(), set()
        for i, tok in enumerate(tokens):
            if tok.kind != "number" or not tok.text.isdigit() or not 1 <= int(tok.text) <= 36:
                continue
            after = tokens[i + 1].text if i + 1 < len(tokens) else ""
            if after in ("l", "r", "c", "left", "right", "center", "centre"):
                sided.add((int(tok.text), after[0].upper()))
            elif "runway" in {t.text for t in tokens[max(0, i - 2):i + 3]}:
                bare.add((int(tok.text), ""))
        return sided or bare

    def _asks_only_topic(self, text: str, facility: Facility, topic: str) -> bool:
        """A question about its topic, here and now: not how long or wide, when or why, or somewhere else ("the
        winds at Boeing" to Boeing Tower is here; "the altimeter in Quebec" from Montreal isn't). The weather's the
        sim's here and now; the runway, squawk and the rest are the flight's, arrival included."""
        words = re.findall(r"[a-z']+", text.lower())  # as said: normalizing makes "Quebec" the letter Q
        later = (ELSEWHERE - PLACE_WORDS) if topic in ("altimeter", "wind", "weather") else set()
        if set(words) & (QUALIFIERS | later) or any(a == "how" and b in HOW_QUALIFIERS for a, b in itertools.pairwise(words)):
            return False
        here = {"the", "this", "field", "airport", "here", "your", "our", "station"} | set(facility.station.lower().split())
        own = self.state.aircraft
        for icao in (facility.airport, self.state.flight.origin, self.state.flight.destination):
            geo = self.geometry(icao)
            if geo is not None and (icao == facility.airport or own is not None and geo.distance_nm(own.lat, own.lon) <= NEARBY_NM):
                here |= {icao.lower()} | set(re.findall(r"[a-z]+", self._airport_name(icao).lower()))
        return not any(w in PLACE_WORDS and i + 1 < len(words) and words[i + 1] not in here for i, w in enumerate(words))

    def _plain_question(self, text: str, facility: Facility) -> bool:
        """A question the sim's data answers by its topic alone: short ("say altimeter", "what's the wind") and
        about here, not somewhere else or later."""
        said = {w.lower() for w in (facility.station, speech.callsign_display(self._callsign()),
                                    speech.callsign_display(self._callsign().short)) for w in w.split()}
        words = [t.text for t in normalize(text) if t.kind == "word" and t.text not in said and t.text not in COURTESY]
        return len(words) <= PLAIN_QUESTION_WORDS and not set(words) & ELSEWHERE

    def _weather_airport(self, text: str) -> str | None:
        """The airport a weather question is about, when it isn't the one here: the one it names ("KJLN", "Kilo
        Juliet Lima November", "Joplin", "the destination"), else the destination once the flight is away from where
        it took off. "What is the weather at the airport?" in the cruise was given Des Moines's, left 300 miles
        behind. None: the airport here."""
        st, own = self.state, self.state.aircraft
        flight = st.flight
        words = re.findall(r"[a-z]+", text.lower())
        letters = "".join(PHONETIC_LETTERS.get(w, w.upper() if len(w) == 1 else "") for w in words)  # spelled out
        known = [a for a in (flight.destination, flight.origin) if a] + list(self.tracker.context_builder.airports)
        for icao in dict.fromkeys(known):
            if icao.upper() in letters.upper() or icao.lower() in words:
                return icao
        if {"destination", "arrival"} & set(words):
            return flight.destination
        for icao in (flight.destination, flight.origin):
            geo = self.geometry(icao)
            names = {w.lower() for w in re.findall(r"[A-Za-z]+", geo.airport.name) if len(w) > 3} if geo else set()
            if set(words) & (names - {"international", "regional", "intl", "rgnl", "airport", "field", "muni"}):
                return icao
        if own is not None and not own.on_ground and flight.destination:
            origin = self.geometry(flight.origin)
            if origin is None or origin.distance_nm(own.lat, own.lon) > NEARBY_NM:
                return flight.destination
        return None

    def _weather_elsewhere(self, text: str) -> str | None:
        """The airport a weather question is about when the aircraft isn't at it (``_weather_airport``), else None."""
        icao, own = self._weather_airport(text), self.state.aircraft
        geo = self.geometry(icao)
        if icao is None or (own is not None and geo is not None
                            and (own.on_ground or geo.distance_nm(own.lat, own.lon) <= NEARBY_NM)):
            return None
        return icao

    def _report_message(self, icao: str, topic: str) -> Phrase | None:
        """Another airport's weather, as ATC gives it: "Joplin Regional weather, wind 190 at 7, visibility 10,
        altimeter 30.10" (the sim's own, sampled there, or its METAR). None when nothing is known of it."""
        weather = self.weather.surface(icao, self.tracker.context_builder.airports)
        if weather is None:
            return None
        geo = self.geometry(icao)
        name = speech.airport_name(geo.airport.name, icao) if geo is not None else icao
        parts: list[tuple[str, dict[str, Any]]] = [(f"{name} wind {{wind}}", {"wind": weather.wind})]
        if topic == "weather":
            if weather.visibility_sm is not None:
                parts.append((f"visibility {weather.visibility_sm:g}", {}))
            if weather.temperature_c is not None:
                parts.append((f"temperature {weather.temperature_c}", {}))
            if weather.altimeter_inhg is not None:
                parts.append((f"{self._altimeter_word} {{altimeter}}", {"altimeter": weather.altimeter_inhg}))
        phrases = [Phrase(*self.library.fill(text, slots, context=f"answer {topic}")) for text, slots in parts]
        return sum(phrases[1:], phrases[0])

    def _answer_message(self, topic: str, text: str = "") -> Phrase | None:
        """The answer to a question about ``topic`` from the sim's data ("expect runway 36R for departure",
        "altimeter 29.87"), or None when there's nothing to say from it. ``text``: the question, for the airport a
        weather question is about."""
        st, own = self.state, self.state.aircraft
        if topic in ("weather", "wind") and (elsewhere := self._weather_elsewhere(text)) is not None:
            return self._report_message(elsewhere, topic)  # not where the aircraft is: never the wind up here
        if topic == "ride":
            return self._ride_message(own, text)
        if topic == "clearance":
            return self._clearance_message()
        if topic == "plan":  # "do you have our flight plan?": what's on file, the clearance's to come if it isn't given
            if not st.flight.destination:
                return None
            rules = "VFR" if st.flight.rules == "VFR" else "IFR"
            text = f"affirmative, {rules} to {{destination}} on file"
            if own is not None and own.on_ground and rules == "IFR" and "ifr" not in st.clearances:
                text += ", ready to copy your clearance?"
            return Phrase(*self.library.fill(text, {"destination": self._airport_name(st.flight.destination)},
                                             context="answer plan"))
        parts: list[tuple[str, dict[str, Any]]] = []
        altimeter = round(own.altimeter_setting_inhg, 2) if own and 25 < own.altimeter_setting_inhg < 33 else None
        if (airport := st.comms.tuned.airport if st.comms.tuned is not None else None) is not None:
            altimeter = self.weather.altimeter_at(airport) or altimeter  # an airport's controller gives its own
        if topic in ("altimeter", "weather", "atis") and altimeter is not None:
            parts.append((f"{self._altimeter_word} {{altimeter}}", {"altimeter": altimeter}))
        if topic in ("wind", "weather") and own is not None:
            parts.insert(0, ("wind {wind}", {"wind": self._surface_wind(own, airport or self._working_airport())}))
        arriving = self._arriving
        info = self.current_atis(st.flight.destination if arriving else st.flight.origin)
        if topic == "atis" and info is not None:
            parts.insert(0, ("information {atis} is current", {"atis": info.letter}))
        plan = self._arrival_plan(own) if topic == "runway" and own is not None and not own.on_ground else None
        if plan is not None:
            # Airborne, "the runway" is the one at the other end ("an estimated arrival runway to Seattle?" in the
            # cruise was answered with Vancouver's 31): the arrival runway and the approach to expect.
            parts.append(("expect {approach} approach", {"approach": plan["approach"]}))
        elif topic == "runway" and (runway := self._runway_in_use(own)) is not None:
            given = st.assignments.arrival_runway if arriving else st.assignments.departure_runway
            if given == runway and ("taxi" in st.clearances or arriving and "approach" in st.clearances):
                parts.append(("runway {runway}", {"runway": runway}))  # the one it's cleared for already
            else:
                parts.append(("expect runway {runway}" + ("" if arriving else " for departure"), {"runway": runway}))
        if topic == "squawk" and st.assignments.squawk:
            parts.append(("squawk {squawk}", {"squawk": st.assignments.squawk}))
        if topic == "altitude" and st.assignments.altitude_ft:
            parts.append(("maintain {altitude}", {"altitude": st.assignments.altitude_ft}))
        if not parts:
            return None
        phrases = [Phrase(*self.library.fill(text, slots, context=f"answer {topic}")) for text, slots in parts]
        return sum(phrases[1:], phrases[0])

    def _decline(self, interp: Interpretation, facility: Facility, t: float) -> list[BusEvent]:
        return self._phrase(interp, facility, t, "decline")

    def _runways_here(self, facility: Facility) -> str:
        """Every runway of the airport the controller is at ("07/25, 08/26, 16L/34R"): a reply naming one that isn't
        among them is turned away (``llm.phrase._check_sides``). Not told to the model: only what the call is about is."""
        here = self.geometry(self._airport_here(facility))
        if here is None or not here.airport.runways:
            return ""
        return ", ".join(f"{g.runway.primary.ident}/{g.runway.secondary.ident}" for g in here.runways)

    def _phrase(self, interp: Interpretation, facility: Facility, t: float, decision: str,
                known: Phrase | None = None, *, require: bool = True, otherwise: str | Phrase | None = None) -> list[BusEvent]:
        """A reply worded by the model from the facts. ``known``: what the sim's data says to the question, one of
        the facts, and the reply when the model has none. ``otherwise``: what's said instead when the model's reply
        fails its checks (a template id, or words), chosen to fit the call; the app says it happened."""
        if self.phraser is None:
            if isinstance(otherwise, Phrase):
                self._schedule(t, "common.info", {"message": otherwise}, facility)
            else:
                self._schedule(t, otherwise or "common.unable", {}, facility, expects_readback=otherwise is None)
            return []
        callsign = self._callsign()
        callsigns = tuple({speech.callsign_display(callsign), speech.callsign_display(callsign.short), callsign.ident})
        facts = self._facts(facility, interp.text or "")
        if known is not None:
            facts["here and now"] = known.display
        more = None
        if self.rich_model:
            more = {k: v for k, v in {**self._facts(facility, everything=True), **self._flight_more(facility, t)}.items()
                    if k not in facts}
        message, exchanges = self.phraser.reply(
            pilot=interp.text, decision=decision, facts=facts, callsigns=callsigns, t=t,
            trigger={"answer": "question", "reply": "conversation"}.get(decision, "unsupported_request"),
            required=known.display if known is not None and require else "", more=more,
            persona=self._persona(facility), language=self.library.language, runways=self._runways_here(facility),
        )
        if message is not None and decision == "reply" and NOT_AN_ANSWER.search(message.display) and exchanges \
                and not (is_question(interp.text or "") or asks(interp.text or "")):
            # "Cleared in, two lima tango": asked nothing, and got "unable, information not available".
            exchanges = [*exchanges[:-1], msgspec.structs.replace(exchanges[-1], outcome="invalid", detail="it answers a question nobody asked")]
            message = None
        if message is not None and decision == "reply" and self.state.pending is not None and ONLY_TAKEN.match(message.display) and exchanges:
            # "Copy that" to a readback nobody could make out: the pilot thought it was taken, and was asked for it again.
            exchanges = [*exchanges[:-1], msgspec.structs.replace(exchanges[-1], outcome="invalid", detail="it takes a readback still owed as given")]
            message = None
        if message is not None:
            self._schedule(t, "common.info", {"message": message}, facility, worded_by="model")
            return list(exchanges)
        last = exchanges[-1] if exchanges else None
        why = (f"{last.outcome}: {last.detail}" if last.detail else last.outcome) if last is not None else "no answer"
        if known is not None:
            self._schedule(t, "common.info", {"message": known}, facility)
            said = f'ATC gave the sim\'s data: "{known.display}"'
        elif isinstance(otherwise, Phrase):
            self._schedule(t, "common.info", {"message": otherwise}, facility)
            said = f'ATC said "{otherwise.display}"'
        elif otherwise is not None:
            self._schedule(t, otherwise, {}, facility, expects_readback=False)
            said = f'ATC said "{SAID.get(otherwise, otherwise)}"'
        elif decision == "answer":
            self._schedule(t, "common.info", {"message": self.library.say("unavailable")}, facility)
            said = f'ATC said "{UNAVAILABLE.display}"'
        else:
            self._schedule(t, "common.unable", {}, facility)
            said = 'ATC said "unable"'
        hint = " (Settings → AI & models → \"Let the model answer beyond the sim's data\" lets such answers through)" \
            if last is not None and facts_problem(last.detail) and not self.phraser.beyond_facts else ""
        self._not_used.append(f"the model's {WHAT_WORDED.get(decision, decision)} was turned away ({why}); {said}{hint}")
        return list(exchanges)

    def _altitude_request(self, interp: Interpretation, facility: Facility, t: float, own: OwnshipState | None) -> None:
        st = self.state
        wanted = interp.values.get("altitude")
        if self.cfg.unscripted and self._smoother_request(interp, facility, t, own):
            return  # "request a smoother ride": the level with the least reported (rides.py)
        if facility.controller not in ("departure", "center", "approach") or own is None or own.on_ground:
            self._schedule(t, "common.unable", {}, facility)
            return
        direction = interp.values.get("direction")
        if isinstance(wanted, int) and wanted <= own.alt_indicated_ft and ASKS_HIGHER.search(interp.text or ""):
            # "you told me to descend to 9,000 ... request altitude increase": the number is the one complained
            # about, the request is to go up (it was taken for 9,000 and answered "unable, terrain").
            wanted, direction = None, "up"
        if not isinstance(wanted, int) and direction is not None:
            wanted = self._next_level(direction, own)  # "request climb": the controller picks the altitude
            if direction == "up" and isinstance(wanted, int) and (floor := self._minimum_here(own)) is not None:
                wanted = max(wanted, int(math.ceil(floor / 1000.0)) * 1000)  # never one still under the terrain
        if not isinstance(wanted, int):
            self._schedule(t, "common.say_altitude", {}, facility)
            return
        assigned = st.assignments.altitude_ft or int(round(own.alt_indicated_ft, -2))
        # On the way in, a climb is turned down once cleared for the approach; still on vectors, it's given (at 2,000
        # over rising ground east of San Diego, "request climb to 4,000" heard "unable" twice).
        arriving = st.phase in (P.APPROACH, P.LANDING) and ("approach" in st.clearances or wanted > 10000)
        if not 1000 <= wanted <= 45000 or st.phase is P.LANDING or (arriving and wanted > assigned):
            self._schedule(t, "common.unable", {}, facility)
            return
        climbing = wanted > own.alt_indicated_ft
        if not climbing and (minimum := self._minimum_here(own)) is not None and wanted < minimum:
            self._schedule(t, "common.unable", {}, facility)  # (no minimum altitude said: the pilot's word)
            return
        if not climbing and "descend" not in st.flags and st.phase in (P.DEPARTURE, P.CRUISE) \
                and own.alt_indicated_ft >= 10000 and self._descent_due(own, lead_min=DESCENT_ASK_MIN) \
                and (plan := self._arrival_plan(own)) is not None:
            # "Request descent" (or "descent via the arrival") coming up to the top of descent: the descent
            # clearance itself, not 2,000 ft lower.
            self._clear_descent(t, own, facility, plan)
            return
        level = abs(wanted - own.alt_indicated_ft) < 200  # "request to maintain 1,500" at 1,500
        instruction = "common.maintain" if level else "common.climb" if climbing else "common.descend"
        # Below a clearance already up to the cruise ("request FL330" climbing to FL370), or down (or level) from where
        # it is: a lower cruise. Below a step of the climb and still above the aircraft, it's another step.
        cruise = st.assignments.cruise_ft or st.flight.cruise_ft
        lower = wanted < assigned and (level or not climbing or (cruise is not None and assigned >= cruise))
        self._schedule(t, instruction, {"altitude": wanted}, facility,
                       on_issue=lambda: self._grant_level(instruction, wanted, new_cruise=lower))

    def _grant_level(self, instruction: str, wanted: int, *, new_cruise: bool) -> None:
        """A level the pilot asked for, as it's given: the altitude to fly and, enroute, the cruise from now on when it's
        above the old one, or a lower one meant to stay at (``new_cruise``). Left as it was, the next climb check or
        the next centre sent the flight back up. What it had before is kept for "disregard the request"."""
        st = self.state
        cruise = st.assignments.cruise_ft or st.flight.cruise_ft
        own = st.aircraft
        before = st.assignments.altitude_ft or (int(round(own.alt_indicated_ft, -2)) if own is not None else wanted)
        self._granted = (instruction, self._t, before, cruise)
        self._assign(altitude_ft=wanted)
        higher = not cruise or wanted > cruise
        if st.phase in (P.DEPARTURE, P.CRUISE) and "descend" not in st.flags \
                and (higher and instruction != "common.descend" or cruise and new_cruise and wanted < cruise):
            st.flight.cruise_ft = wanted
            self._assign(cruise_ft=wanted)
            self.tracker.detector.cruise_ft = wanted  # cruise is wherever the pilot now levels off

    def _next_level(self, direction: str, own: OwnshipState) -> int | None:
        """The altitude a controller gives for "request climb" or "request lower" with no number: the filed
        level while still below it, otherwise the next one along (2,000 ft, the usual step)."""
        st = self.state
        assigned = st.assignments.altitude_ft or int(round(own.alt_indicated_ft, -2))
        cruise = st.assignments.cruise_ft or st.flight.cruise_ft
        if direction == "up":
            if own.alt_indicated_ft < assigned - 500:
                return assigned  # still climbing to what it has: the answer is that clearance again
            if cruise and assigned < cruise - 100:
                # The next step of the climb: departure's top, or a centre's step, or the cruise.
                tuned = st.comms.tuned
                return max(assigned, self._climb_step(tuned, own, cruise)) if tuned is not None else cruise
            return min(assigned + 2000, MAX_OFFERED_FT)
        if st.phase is not None and P(st.phase) is P.ARRIVAL and (plan := self._arrival_plan(own)) is not None:
            return plan["arrival_alt"]
        return max(assigned - 2000, 3000)

    def _interpret_context(self, facility: Facility, t: float, confidence: float | None = None) -> InterpretContext:
        """The moment, as the language model is shown it and as its answer is checked: one snapshot of the
        engine's own state, made fresh for each transmission. The phrasing model's facts come from it too."""
        st, a = self.state, self.state.assignments
        here = [e for e in st.exchanges if e.controller == facility.controller and t - e.t <= MODEL_LAST_ATC_S]
        last_atc = next((e.text for e in reversed(here) if e.speaker == "atc"), None)
        recent = tuple(f'{"ATC" if e.speaker == "atc" else "Pilot"}: "{e.text}"' for e in here[-MODEL_RECENT:])
        traffic = self._last_traffic[1] if self._last_traffic and t - self._last_traffic[0] <= MODEL_TRAFFIC_S else None
        approach = a.approach.replace(" RWY ", " ") if a.approach else None  # given: "ILS 34R"
        if approach is None and st.phase is not None and P(st.phase) in (P.ARRIVAL, P.APPROACH) and st.aircraft is not None:
            plan = self._arrival_plan(st.aircraft)
            approach = f"{plan['approach'].kind} {plan['approach'].runway}" if plan else None
        return InterpretContext(
            # Stopped again after landing is still the taxi in: the request for a gate is the one that fits.
            callsign=self._callsign(), phase=P.TAXI_IN.value if self._landed and st.phase == P.PARKED.value else st.phase,
            strict_callsign=self.cfg.strict_callsign, t=t,
            station=facility.station, station_role=facility.controller, last_atc=last_atc, confidence=confidence,
            patient=self._patient, cleared_altitude_ft=a.altitude_ft, cleared_heading=a.heading, squawk=a.squawk,
            runway=self._runway_in_use(st.aircraft), traffic=traffic, recent=recent,
            approach=approach, more=self._more_for_model(facility, t),
        )

    def _more_for_model(self, facility: Facility, t: float) -> str:
        """A cloud model's view of the whole flight, for understanding a call (empty for a local one)."""
        if not self.rich_model:
            return ""
        from localtc.atc_core.llm.phrase import more_lines

        return more_lines({**self._facts(facility, everything=True), **self._flight_more(facility, t)})

    @property
    def rich_model(self) -> bool:
        """The language model can take the whole flight (a cloud one): it gets far more than a small local one."""
        for part in (self.phraser, self.interpreter):
            if getattr(getattr(part, "backend", None), "rich", False):
                return True
        return False

    def _flight_more(self, facility: Facility | None, t: float) -> dict[str, str]:
        """The rest of the flight, for a model that can take it: the plan, the clearances, where the aircraft is and
        what it's doing, the full ATIS, and what's been said on the radio lately."""
        st, a, own = self.state, self.state.assignments, self.state.aircraft
        more: dict[str, str] = {}
        f = st.flight
        if f.callsign is not None:
            more["callsign"] = speech.callsign_display(f.callsign)
        if f.aircraft_type:
            more["aircraft"] = f.aircraft_type
        more["flight rules"] = f.rules
        for label, icao in (("origin", f.origin), ("destination", f.destination)):
            geo = self.geometry(icao)
            if icao:
                more[label] = f"{speech.airport_name(geo.airport.name, icao)} ({icao})" if geo else icao
        if self.cfg.sid:
            more["filed departure procedure"] = self.cfg.sid
        if self.cfg.star:
            more["filed arrival procedure"] = self.cfg.star
        if self.cfg.approach:
            more["filed approach"] = str(self.cfg.approach)
        if self.cfg.route:
            more["route"] = " ".join(fix.ident for fix in self.cfg.route[:80])
        for label, value in (("squawk", a.squawk), ("assigned heading", a.heading and f"{a.heading:03d}"),
                             ("assigned speed", a.speed_kt and f"{a.speed_kt} kt"), ("departure runway", a.departure_runway),
                             ("arrival runway", a.arrival_runway), ("taxi route", " ".join(a.taxi_route)),
                             ("cleared approach", a.approach), ("gate", a.gate or a.departure_gate),
                             ("cleared altitude", a.altitude_ft and speech.altitude_display(a.altitude_ft))):
            if value:
                more[label] = str(value)
        if own is not None:
            more["aircraft now"] = (f"{'on the ground' if own.on_ground else 'airborne'}, {int(round(own.alt_indicated_ft, -1))} ft, "
                                    f"{int(own.gs_kt)} kt ground speed, heading {int(own.hdg_mag) % 360:03d}, "
                                    f"{int(round(own.vs_fpm, -1))} ft/min")
            dest = self.geometry(f.destination)
            if dest is not None:
                more["to destination"] = f"{dest.distance_nm(own.lat, own.lon):.0f} nm"
            orig = self.geometry(f.origin)
            if orig is not None:
                more["from origin"] = f"{orig.distance_nm(own.lat, own.lon):.0f} nm"
        for icao in dict.fromkeys(x for x in (f.origin, f.destination) if x):
            info = self.current_atis(icao)
            if info is not None:
                more[f"{icao} ATIS"] = info.text
        said = [f'{"ATC" if e.speaker == "atc" else "Pilot"} ({e.controller or "?"}): "{e.text}"'
                for e in st.exchanges if t - e.t <= 1800][-12:]
        if said:
            more["radio, last half hour"] = " | ".join(said)
        if (tuned := st.comms.tuned) is not None:
            more["tuned"] = f"{tuned.station} {tuned.mhz:.3f}"
        if st.comms.expected is not None and st.comms.expected is not st.comms.tuned:
            more["sent to"] = f"{st.comms.expected.station} {st.comms.expected.mhz:.3f}"
        return more

    def _facts(self, facility: Facility | None = None, text: str = "", *, everything: bool = False) -> dict[str, str]:
        """What the phrasing model may use, in display form. Nothing here is an instruction to fly.

        What matters for any reply: who's talking, the time, where the flight is and is going, the weather and runway
        where it is (or the approach to expect where it's going). The rest only when the pilot's words ask about it
        (``FACT_TOPICS``): a small model recites what it's given, and "parallel landings are not available" and
        "runway 07L/25R closed" in answer to "not sure" or a give-way left pilots wondering what was going on."""
        st, own = self.state, self.state.aircraft
        words = set(re.findall(r"[a-z']+", text.lower()))

        def about(topic: str) -> bool:
            return everything or bool(words & FACT_TOPICS[topic])

        facts: dict[str, str] = {}
        if facility is not None:
            facts["controller"] = facility.station
        if st.phase:
            facts["phase"] = st.phase.lower().replace("_", " ")
        if own is not None and own.zulu_s is not None:
            minutes = int(own.zulu_s // 60) % 1440
            facts["time"] = f"{minutes // 60:02d}{minutes % 60:02d}Z"
        dest = self.geometry(st.flight.destination)
        if dest is not None:
            facts["destination"] = speech.airport_name(dest.airport.name, dest.airport.icao)
        airborne = own is not None and not own.on_ground
        if airborne:
            if st.assignments.altitude_ft:
                facts["cleared altitude"] = speech.altitude_display(st.assignments.altitude_ft)
            if cruise := st.assignments.cruise_ft or st.flight.cruise_ft:
                facts["filed cruise altitude"] = speech.altitude_display(cruise)
        arriving = self._arriving
        here_icao = self._airport_here(facility)
        here = self.geometry(here_icao)
        near = here is not None and own is not None and (own.on_ground or here.distance_nm(own.lat, own.lon) <= NEARBY_NM)
        if near and own is not None:
            # Here's, by its plain name: given as "Seattle-Tacoma International wind" it was read out just like that.
            facts["wind"] = speech.wind_display(self._wind(own))
            if 25 < own.altimeter_setting_inhg < 33:
                facts["altimeter"] = f"{own.altimeter_setting_inhg:.2f}"
            if (runway := self._runway_in_use(own)) is not None:  # the same runway the template answers give
                facts["landing runway" if arriving else "departure runway"] = runway
        elif airborne and own is not None and (plan := self._arrival_plan(own)) is not None:
            facts["expected arrival"] = f"{plan['approach'].display} approach"  # not the runway left behind
        if (everything or words & WEATHER_WORDS) and (elsewhere := self._weather_elsewhere(text)) is not None \
                and (report := self._report_message(elsewhere, "weather")) is not None:
            # The destination's (or the airport asked about): its METAR, or the sim's own sampled there. Without it
            # the model had only the wind where the aircraft was, and said "information not available".
            facts["weather there"] = report.display
            weather = self.weather.surface(elsewhere, self.tracker.context_builder.airports)
            end = self._runway_end(elsewhere, own) if words & CROSSWIND_WORDS and own is not None else None
            if end is not None and weather is not None:
                # "How much crosswind is in Dubai right now?" over Kuwait: the runway expected there, worked out
                head, across = components(end, weather)
                facts[f"wind on runway {end.ident} there"] = (f"{round(across)} knots crosswind, "
                                                               f"{round(abs(head))} knots {'head' if head >= 0 else 'tail'}wind")
        info = self.current_atis(st.flight.destination if arriving else st.flight.origin)
        if info is not None and (near or arriving):
            facts["ATIS"] = f"information {info.letter}"
        if (pending := st.pending) is not None and facility is not None and pending.controller == facility.controller:
            from localtc.atc_core.llm.understand import _expect_line, _expected_items

            facts["waiting for the pilot to read back"] = _expect_line(_expected_items(pending))
        if here is not None and here.airport.runways:
            name = speech.airport_name(here.airport.name, here.airport.icao)
            if about("lengths"):
                # "How long is runway 24R?": the sim's airport data has it, so the answer is a fact, not a guess.
                facts[f"{name} runways"] = ", ".join(
                    f"{r.primary.ident}/{r.secondary.ident} {int(round(r.length_m * 3.28084, -2))} ft"
                    for r in (g.runway for g in here.runways))
            if about("elevation"):
                facts[f"{name} elevation"] = f"{int(round(here.airport.elev_ft))} ft"
        here_info = self.current_atis(here_icao) if here_icao else None
        if here_info is not None and (ops := here_info.operations) is not None:
            if about("notices"):
                facts["notices"] = ", ".join(n.text(here_info.icao_style) for n in ops.notices) or "none"
            if about("runways"):
                facts["landing runways"] = ", ".join(ops.landing) or "none"
                facts["departing runways"] = ", ".join(ops.departing) or "none"
        if about("pushback") and st.phase is not None and P(st.phase) in (P.PARKED, P.PUSHBACK):
            turn = self._pushback_turn(own)
            facts["pushback"] = f"tail {turn}" if turn else "straight back"
        if about("traffic"):
            facts["traffic"] = self._traffic_summary(own)
        if about("squawk") and st.assignments.squawk:
            facts["squawk"] = st.assignments.squawk
        if self.hold is not None and self.hold.state in ("cleared", "entering", "holding"):
            h = self.hold
            facts["hold"] = (f"holding at {h.fix}, {h.reason}" + (f", number {h.position}" if h.reason == "arrival traffic" else "")
                             + (f", expect further clearance {h.efc_clock}" if h.efc_clock else "")
                             + f", about {max(0, int(round((h.efc_t - (own.t if own else h.issued_t)) / 60)))} minutes more")
        waiting = [c for c in self.conditions.items if c.state == "active"]
        if waiting:
            facts["conditions"] = "; ".join(f"{c.kind.replace('_', ' ')}" + (f" {c.described}" if c.described else "")
                                            for c in waiting)
        if about("terrain") and own is not None and (minimum := self._terrain_floor(own)) is not None:
            facts["minimum altitude here"] = speech.altitude_display(minimum)
            # "What are minimums on this heading?": the next ten miles of it (the model made up "1,000 feet").
            if (ahead := self._terrain_floor(own, own.hdg_true)) is not None:
                facts["minimum altitude on the present heading"] = speech.altitude_display(ahead)
        if about("ride") and own is not None and (ride := self._ride_message(own, text)) is not None:
            facts["ride reports"] = ride.display
        if about("clearance") and (cleared := self._clearance_message()) is not None:
            facts["the flight's clearance now"] = cleared.display
        return facts

    def _where_to_park(self, geo: AirportGeometry) -> tuple[float, float] | None:
        """Where the aircraft goes after landing: its gate if it has one, else the middle of the airport's stands
        (the terminal side)."""
        spots = list(getattr(geo.airport, "parking", ()) or ())
        a = self.state.assignments
        if a.gate_index is None and (gate := self._gate(geo)) is not None:
            # The stand is known before the turn off (as an airline's would be): the exit on its side ("vacate left"
            # at Haneda away from the stand, then a crossing and a U-turn to get back).
            self._assign(gate=gate.display, gate_index=gate.index)
        if a.gate_index is not None:
            spot = next((p for p in spots if getattr(p, "index", None) == a.gate_index), None)
            if spot is not None:
                return spot.lat, spot.lon
        gates = [p for p in spots if p.kind.startswith("gate")] if self._callsign().is_airline else []
        spots = gates or spots
        if not spots:
            return None
        return sum(p.lat for p in spots) / len(spots), sum(p.lon for p in spots) / len(spots)

    def _close_callsign_taken(self, text: str) -> bool:
        """A flight number heard in ``text`` that an aircraft around actually flies (the sim's traffic): then a near
        miss on ours might really be that one, and the controller asks."""
        heard = {t.text.replace(",", "").lstrip("0") for t in normalize(text) if t.kind == "number"
                 and t.text.replace(",", "").isdigit() and 1 <= len(t.text.replace(",", "")) <= 4}
        ours = self._callsign().flight_number.lstrip("0") if getattr(self._callsign(), "is_airline", False) else ""
        # (Only the near miss itself: "taxi to gate 61" isn't a Qantas 61 calling)
        heard = {n for n in heard if not ours or number_distance(n, ours) <= 1}
        for target in self._traffic.values():
            number = (target.flight_number or "").lstrip("0")
            if number and number in heard and number != ours:
                return True
        return False

    def _traffic_summary(self, own: OwnshipState | None) -> str:
        """The traffic around, for "any traffic ahead of us?": on the ground, what's taxiing nearby; in the air, what
        ATC last called."""
        if own is None:
            return "none known"
        if not own.on_ground:
            called = self._last_traffic
            return called[1] if called is not None and own.t - called[0] <= MODEL_TRAFFIC_S else "none called"
        moving = [target for target in self._traffic.values() if target.on_ground and target.gs_kt >= MOVING_KT
                  and _distance_nm(own.lat, own.lon, target.lat, target.lon) <= NEARBY_TRAFFIC_NM]
        if not moving:
            return "nobody taxiing nearby"
        kinds = [k.display for k in (self._aircraft(target) for target in moving) if k is not None]
        what = f": {', '.join(dict.fromkeys(kinds))}" if kinds else ""
        return f"{'one aircraft' if len(moving) == 1 else f'{len(moving)} aircraft'} taxiing nearby{what}"

    def _runway_in_use(self, own: OwnshipState | None) -> str | None:
        st = self.state
        if self._arriving:
            if st.assignments.arrival_runway:
                return st.assignments.arrival_runway
            plan = self._arrival_plan(own) if own is not None else None
            return plan["approach"].landing_runway if plan else None
        return st.assignments.departure_runway or self._departure_runway(own)

    def _surface_wind(self, own: OwnshipState, icao: str | None) -> Wind:
        """The wind a tower gives: the airport's, from its ATIS or report, once the aircraft is off the ground (the
        aircraft's own is the wind where it is: "190 at 19" on a 2,000 ft final to a field reporting 140 at 5)."""
        if own.on_ground or own.alt_agl_ft < SURFACE_WIND_AGL_FT or icao is None:
            return self._wind(own)
        info = self.current_atis(icao)
        wind = info.weather.wind if info is not None else None
        return wind if wind is not None else self._wind(own)

    def _field_wind(self, own: OwnshipState, icao: str | None) -> Wind:
        """The wind tower gives another flight: the field's, wherever the pilot's own aircraft is and however low
        ("wind 260 at 23" to Heathrow's arrivals, the pilot's own at 4,000 ft, with 210 at 7 on the ground)."""
        geo = self.geometry(icao)
        if own.on_ground and geo is not None and geo.distance_nm(own.lat, own.lon) <= NEARBY_NM:
            return self._wind(own)
        info = self.current_atis(icao, "arrival")
        wind = info.weather.wind if info is not None else None
        return wind if wind is not None else self._wind(own)

    @staticmethod
    def _wind(own: OwnshipState) -> Wind:
        magvar = ((own.hdg_true - own.hdg_mag + 180) % 360) - 180  # east positive; sim MAGVAR sign conventions vary
        return Wind(direction_mag=int(round((own.wind_dir_true - magvar) / 10) * 10) % 360 or 360, speed_kt=int(round(own.wind_kt)))

    # --- instructions ----------------------------------------------------------------------------------

    def _destination_said(self, text: str) -> str | None:
        """The airport a call names as where it's going, anywhere: its code ("CYUL", "Kilo Sierra Echo Alpha") or its
        city or name among the world's airline airports ("IFR to Montreal": Montreal's large airport first)."""
        from localtc.airports.world import world
        from localtc.atc_core.diversion import GENERIC_NAME_WORDS, code_candidates, spelled_code

        airports = world()
        codes = {a.icao for a in airports} | set(self.tracker.context_builder.airports)
        code = next((c for c in code_candidates(text) if c in codes), None) or spelled_code(text)
        if code:
            return code
        called = {w.lower() for f in self.facilities for w in f.station.split()}
        # A place by name only where the call says it's going there ("IFR to Montreal", "destination Montreal"): "flight
        # level 330" had made it High Level, Alberta
        words = [tok.text for tok in normalize(text) if tok.kind == "word"]
        said = {w for i, w in enumerate(words) if len(w) > 3 and any(x in DESTINATION_CUES for x in words[max(0, i - 2):i])}
        said -= called | GENERIC_NAME_WORDS | NOT_A_PLACE
        if not said:
            return None
        found = [a for a in airports if a.city.lower() in said or ({w for w in re.split(r"[\s\-/,]+", a.city.lower())
                                                                     if len(w) > 3} & said)]
        found = found or [a for a in airports if {w for w in re.split(r"[\s\-/,]+", a.name.lower())
                                                  if len(w) > 3} - GENERIC_NAME_WORDS & said]
        origin = self.state.flight.origin
        found = [a for a in found if a.icao != origin]
        return max(found, key=lambda a: a.large).icao if found else None

    def _ifr_clearance(self, t: float, facility: Facility, interp: Interpretation) -> None:
        st = self.state
        dest = st.flight.destination
        if dest is None and (named := self._destination_said(interp.text or "")) is not None:
            # "IFR to Montreal", with no plan filed: that's where it's going (and the altitude, if it says one)
            st.flight.destination = named
            self.tracker.context_builder.destination = named
            if named not in self._requested:
                self._requested.add(named)
                self.airport_requests.append(named)
            if not st.flight.cruise_ft and (alt := interp.values.get("altitude")) and int(alt) >= 3000:
                st.flight.cruise_ft = int(alt)
            dest = named
        if dest is None:
            self._dest_asked_t = t
            self._schedule(t, "clearance.say_destination", {}, facility)
            return
        if interp.values.get("atis"):
            self._assign(atis=interp.values["atis"])
        cruise = st.flight.cruise_ft or 5000
        initial = min(cruise, self._initial_altitude())
        departure = self.facility("departure") or self._center()
        destination = self._airport_name(dest)
        squawk = self._squawk()
        if any(item.instruction_id.startswith("clearance.ifr") for item in self._scheduled):
            return  # asked again while we're getting it
        # Others who asked just before: the pilot's place in the line, each of them a while ahead ("number 2 for
        # clearance"); traffic asking after waits behind the pilot (``_traffic_call``).
        ahead = [x for x in self._delivery.get((st.flight.origin or facility.airport or "").upper(), [])
                 if 0 <= t - x < CLEARANCE_TURN_S or x > t]
        if self.cfg.unscripted and ahead:
            wait = random.Random(self.cfg.seed + 1).uniform(*self.cfg.standby_s) + CLEARANCE_TURN_S * (len(ahead) - 1)
            self._schedule(t, "clearance.standby_number", {"message": Phrase(str(len(ahead) + 1), speech.number_words(len(ahead) + 1))}, facility,
                           expects_readback=False, on_issue=lambda: self._after_standby(wait))
            t += wait
        elif self.cfg.unscripted and random.Random(zlib.crc32(f"standby{self._callsign().ident}{self.cfg.seed}".encode())).random() < self.cfg.standby_chance:
            wait = random.Random(self.cfg.seed + 1).uniform(*self.cfg.standby_s)
            self._schedule(t, "clearance.standby", {}, facility, on_issue=lambda: self._after_standby(wait))
            # The clearance comes once delivery has it: "stand by" followed a dozen seconds later sounded like
            # nobody went to get anything.
            t += wait
        slots: dict[str, Any] = {"destination": destination, "altitude": initial, "cruise": cruise,
                                 "frequency": departure.mhz, "squawk": squawk,
                                 "minutes": self._minutes_to_cruise(cruise)}
        if st.aircraft is not None and (end := self._runway_end(st.flight.origin, st.aircraft)) is not None:
            # The runway to plan the departure for ("there should be an 'expect runway'").
            slots["runway_note"] = self.library.say("expect_runway_note", runway=end.ident)
            self._expected_runway = end.ident  # kept for the taxi while it's still in use (``_runway_end``)
        instruction = "clearance.ifr" if cruise > initial else "clearance.ifr_at_cruise"
        if self._filed_sid is None:
            self._filed_sid = self.cfg.sid or ""  # the plan's, kept: the runway may change on the taxi
        filed = self._filed_sid
        self.cfg.sid = self._sid_from(end.ident if st.aircraft is not None and end is not None else None, filed)
        if st.aircraft is not None and end is not None and (start := self._sid_start(end.ident)) is not None \
                and initial < start.top_ft <= INITIAL_MAX_FT:
            # Never below what the SID itself climbs to ("at or below 7,000" on it, the clearance's 5,000 under it).
            initial = slots["altitude"] = min(cruise, int(math.ceil(start.top_ft / 1000.0) * 1000))
            instruction = "clearance.ifr" if cruise > initial else "clearance.ifr_at_cruise"
        if filed and not self.cfg.sid and (first := self._after_sid(filed)) and "runway_note" in slots:
            # Nothing from this runway goes that way: said, not left for the pilot to find out in the FMS.
            slots["runway_note"] = self.library.say("vectors_to_note", message=slots["runway_note"], fix=first)
        if self.cfg.sid:  # the flight plan files a SID: ATC clears the flight on it by name
            slots["procedure"] = self.cfg.sid
            instruction = "clearance.ifr_sid" if cruise > initial else "clearance.ifr_sid_at_cruise"
        self._schedule(
            t, instruction, slots, facility, clearance="ifr",
            on_issue=lambda: self._assign(squawk=squawk, altitude_ft=initial, cruise_ft=cruise, departure_mhz=departure.mhz),
        )

    def _after_standby(self, wait_s: float) -> None:
        """ "Stand by" said: the clearance that long after it was, not after it was asked for (the frequency busy with
        others meanwhile, "number 2 for clearance" and the clearance came in one breath)."""
        now = self.state.aircraft.t if self.state.aircraft is not None else 0.0
        for item in self._scheduled:
            if item.instruction_id.startswith("clearance.ifr"):
                item.due = max(item.due, now + wait_s)

    def _after_sid(self, filed: str | None) -> str | None:
        """The filed route's first fix past the SID."""
        sid = {f.ident for f in self.route.procedure(filed, "CLB")} if filed else set()
        # Not the plan's top of climb ("radar vectors to TOC" at Paris), nor an airport.
        return next((f.ident for f in self.route.fixes if f.ident not in sid and f.ident.upper() not in ("TOC", "TOD")
                     and not (len(f.ident) == 4 and f.ident.isalpha())), None)

    def _sid_from(self, runway: str | None, filed: str | None = None) -> str | None:
        """The SID for the clearance: the one filed if it leaves from the runway given, else the one that does and goes the same
        way (``procedures.sid_for_runway``), else none at all. Without the sim's procedures, only the plan's own runway says
        which runway the filed one is for."""
        filed = (filed if filed is not None else self.cfg.sid) or None
        if runway is None or filed is None:
            # None filed: none given. Calgary's plan went "DCT LOMLO" with no SID, and the clearance put it on CWBOY2
            # (the one from 17R that reaches LOMLO).
            return filed
        known = self._departures.get((self.state.flight.origin or "").upper())
        if known:
            sid = self.route.procedure(filed, "CLB") if filed else ()
            joins = (*filter(None, (self._after_sid(filed),)), *(f.ident for f in sid[-1:]))
            chosen = procedures.sid_for_runway(known, runway, filed, joins=joins)
        else:
            chosen = None if filed and self.cfg.dep_runway and self.cfg.dep_runway.upper().lstrip("0") != runway.upper().lstrip("0") else filed
        if chosen != filed:
            logging.getLogger(__name__).info("ATC: runway %s given, not the plan's %s: departure procedure %s instead of %s", runway,
                                             self.cfg.dep_runway, chosen, filed)
        return chosen

    def _initial_altitude(self) -> int:
        """The altitude the clearance climbs a departure to: well clear of the field and its terrain (the sim has no
        SID altitude restrictions), and not the same 5,000 ft everywhere: one of a few steps above the field, the
        same for the same airport and SID every flight, as a published departure is."""
        code = aircraft_size.designator(self.state.flight.aircraft_type or self._aircraft_title)
        prop = self._own_wake() == "L" or bool(code and code.startswith(aircraft_size.TURBOPROPS))
        return self._initial_for(self.state.flight.origin, self.state.assignments.departure_runway or "",
                                 self._callsign().ident, prop=prop, sid=self.cfg.sid)

    def _initial_for(self, origin: str | None, runway: str, ident: str, *, prop: bool, sid: str | None = None) -> int:
        """The clearance's first altitude out of ``origin``, for the pilot's flight and the others alike (another
        flight's was its own made-up 5,000 beside the pilot's FL100, and that didn't sound like the same airport)."""
        geo = self.geometry(origin)
        elevation = geo.airport.elev_ft if geo is not None else 0.0
        base = max(INITIAL_MIN_FT, int(math.ceil((elevation + 3000) / 1000.0)) * 1000)
        steps = [base + extra for extra in INITIAL_STEPS_FT if base + extra <= max(INITIAL_MAX_FT, base)]
        # The airport, the SID and the runway (each departure procedure tops out at its own altitude), and the flight:
        # one flight is cleared lower than another, as traffic and the time of day have it.
        # Jets higher than props, as published departures have them ("JETS 7,000, PROPS 5,000"): the props from the
        # lower steps, the jets from the upper ones.
        half = max(1, (len(steps) + 1) // 2)
        steps = steps[:half] if prop else steps[len(steps) - half:]
        pick = zlib.crc32(f"initial{origin}{sid}{runway}{ident}".encode()) % len(steps)
        msa = self.terrain.msa_ft(geo.airport.lat, geo.airport.lon) if geo is not None and self.terrain else None
        if msa is not None and steps[pick] < msa:
            # Mountains around the field: the first stop is above the minimum sector altitude.
            return int(math.ceil(msa / 1000.0)) * 1000
        return steps[pick]

    def _minutes_to_cruise(self, cruise: int) -> int:
        """The clearance's "expect FL350 ... minutes after departure": ten in the US, always (7110.65 4-3-3: the time to
        expect it, not how long the climb takes: "17 and 19 minutes after departure" were never said); elsewhere the
        plan's own climb."""
        us = not self.region.icao and not (self.state.flight.origin or "").upper().startswith("C")  # (not Canada)
        return US_EXPECT_MINUTES if us else self.route.minutes_to_cruise(cruise)

    def _departure_runway(self, own: OwnshipState | None) -> str | None:
        geo = self.geometry(self.state.flight.origin)
        if geo is None or own is None:
            return None
        end = self._runway_end(self.state.flight.origin, own)
        return end.ident if end else None

    def _pushback(self, t: float, facility: Facility, own: OwnshipState | None, *, tail: str | None = None,
                  released: bool = False) -> None:
        """Push and start, with the nose brought round to face the way the aircraft is about to taxi.

        "Tail left" swings the tail to the pilot's left, so the nose comes round to the right: that's for a
        taxi route that leaves to the right. Straight back when the route leads off the nose or the
        airport's taxiways aren't known. A pilot who asks for the tail one way ("can we tail left?") gets it:
        they can see the gate, the stands beside it and the tug.
        """
        if not released and self._push_or_hold(t, facility, own, tail):
            return  # held at the gate: traffic behind, or the line at the runway (sequencing.py); ground calls back
        turn = tail if tail in ("left", "right") else self._pushback_turn(own)
        self.cleared_tail = turn
        if turn is None:
            self._schedule(t, "ground.pushback_straight", {}, facility, clearance="pushback")
        else:
            self._schedule(t, "ground.pushback", {"turn": turn}, facility, clearance="pushback")

    def _pushback_turn(self, own: OwnshipState | None) -> str | None:
        geo = self.geometry(self.state.flight.origin)
        end = self._runway_end(self.state.flight.origin, own) if own is not None else None
        if geo is None or own is None or end is None:
            return None
        # No route (Paris's taxiway names still coming in as the push was asked for): the runway's side says it, not
        # "push back approved" with no direction ("they never said which direction to push").
        route = self._taxi_graph(geo).departure_route(own.lat, own.lon, end)
        here = geo.xy(own.lat, own.lon)
        graph = self._taxi_graph(geo)
        if route is not None and (way := self._way_after_push(own, here, [graph.positions[n] for n in route.nodes
                                                                         if n in graph.positions])) is not None:
            return way
        for node in route.nodes if route is not None else ():  # the first point far enough along the route to give a direction
            position = graph.positions.get(node)
            if position is None:
                continue
            east, north = position[0] - here[0], position[1] - here[1]
            far = math.hypot(east, north)
            if far < PUSHBACK_LOOK_M:
                continue
            relative = (math.degrees(math.atan2(east, north)) - own.hdg_true + 540) % 360 - 180
            if abs(relative) < PUSHBACK_STRAIGHT_DEG:
                # Off the nose: pushed back, the aircraft turns one way or the other all the same. Further along the
                # route says which ("push and start approved" alone at Montreal's gate 75: "where am I supposed to
                # tail to?").
                continue
            if abs(relative) > PUSHBACK_BEHIND_DEG and far < PUSHBACK_LOOK_FAR_M:
                # Straight behind: the taxilane the push ends on, not yet which way along it the route goes (a
                # degree either side of the tail decided it). Further along the route says.
                continue
            return "left" if relative > 0 else "right"  # the route to the right: tail left, nose round to the right
        # The whole route straight ahead or behind: the runway's side says it.
        x, y = end.threshold
        if math.hypot(x - here[0], y - here[1]) > PUSHBACK_LOOK_FAR_M:
            relative = (math.degrees(math.atan2(x - here[0], y - here[1])) - own.hdg_true + 540) % 360 - 180
            if PUSHBACK_STRAIGHT_DEG / 5 <= abs(relative) <= 180 - PUSHBACK_STRAIGHT_DEG / 5:
                return "left" if relative > 0 else "right"
        return None

    @staticmethod
    def _way_after_push(own: OwnshipState, here: tuple[float, float], path: list[tuple[float, float]]) -> str | None:
        """The tail's side from the way the aircraft has to face once it's pushed: the route's direction on from the
        first point of it behind the aircraft, where the push ends. (Only where the route's points were was looked at: a
        gate whose lane is joined to one side, the route then going the other way, was pushed facing away from it.)
        None when that's straight on or straight back, or no point of the route is behind."""
        def round_from_nose(a: tuple[float, float], b: tuple[float, float]) -> float:
            return (math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) - own.hdg_true + 540) % 360 - 180

        start = next((i for i, p in enumerate(path) if math.dist(here, p) >= PUSHBACK_LOOK_M
                      and abs(round_from_nose(here, p)) > 90), None)
        if start is None:
            return None
        for point in path[start + 1:]:
            if math.dist(path[start], point) < PUSHBACK_LEG_M:
                continue
            facing = round_from_nose(path[start], point)
            if PUSHBACK_STRAIGHT_DEG <= abs(facing) <= PUSHBACK_BEHIND_DEG:
                return "left" if facing > 0 else "right"
        return None

    def _tail_asked(self, text: str, facility: Facility, t: float) -> str | None:
        """The way the pilot wants the tail, asked for at the gate once the push is approved: "left", "right", or "?" when
        the side was lost to speech-to-text ("request tail, United 149"). None: not that."""
        st = self.state
        if facility.controller != "ground" or "pushback" not in st.clearances or self.cleared_tail is None \
                or st.phase is None or P(st.phase) not in (P.PARKED, P.PUSHBACK):
            return None
        tokens = without_callsign(normalize(text), self._callsign())
        if t - self._tail_query_t <= TAIL_QUERY_S and (
                side := tail_side(tokens) or next((tok.text for tok in tokens if tok.text in ("left", "right")), None)):
            return side  # the answer to "tail left or tail right?"
        if not TAIL_ASKED.search(text):
            return None
        if (side := tail_side(tokens)) is not None:
            return side
        # "Request tail. Roger", "tail rubber": "right", near enough to hear which. Nothing like either: asked, not guessed.
        after = next((tokens[i + 1].text for i, tok in enumerate(tokens[:-1]) if tok.text == "tail"), "")
        return "right" if after in TAIL_RIGHT_HEARD else "left" if after in TAIL_LEFT_HEARD else "?"

    def _taxi_out(self, t: float, facility: Facility, own: OwnshipState | None, atis: str | None = None) -> None:
        geo = self.geometry(self.state.flight.origin)
        if geo is None or own is None:
            self._schedule(t, "common.roger", {}, facility)
            return
        end = self._runway_end(self.state.flight.origin, own)
        # (the letter told to whoever it first called, delivery with the clearance: not asked for again)
        note = self._atis_note(self.state.flight.origin, atis or self.state.assignments.atis)
        if self._deice_stage in ("there", "done"):
            # Asked for the runway: de-iced (or not waiting for it). The way to the pin isn't the way to the runway.
            self._deice_pin, self._deice_stage = None, ""
            self._assign(taxi_route=())
        if self._deice_stage in ("set", "taxi") and self._deice_pin is not None and self._deice_pin[0] == geo.icao \
                and self._taxi_deice(t, facility, own, geo, note):
            return
        given = self.state.assignments.departure_runway or self._expected_runway
        if end is not None and given and given != end.ident:
            # Cleared for another runway, no longer in use: said so, not just a different number in the taxi.
            parts: list[tuple[str, dict[str, Any]]] = [("runway change, runway {runway} no longer in use", {"runway": given})]
            if self._filed_sid and "ifr" in self.state.clearances \
                    and (sid := self._sid_from(end.ident, self._filed_sid)) and sid != self.cfg.sid:
                # The departure the clearance gave was the old runway's: Denver cleared ROCKI7 for 26, then sent the
                # flight to 25 (the filed BAYLR6's) without a word about it.
                self.cfg.sid = sid
                parts.append(("{procedure} departure", {"procedure": sid}))
            change = self._phrases(parts)
            note = change if note is None else change + note
        route = self._taxi_graph(geo).departure_route(own.lat, own.lon, end) if end else None
        if route is not None and end is not None and self.state.assignments.departure_runway == end.ident \
                and self.state.assignments.taxi_route:
            route = replace(route, taxiways=self.state.assignments.taxi_route)  # asked twice: the same route again
        if end is None:
            self._schedule(t, "common.roger", {}, facility)
            return
        if route is None or not route.taxiways:
            self._schedule(t, "ground.taxi_out_no_route", {"runway": end.ident}, facility, clearance="taxi",
                           on_issue=lambda: self._assign(departure_runway=end.ident), note=note)
            return
        slots: dict[str, Any] = {"runway": end.ident, "taxi_route": route.taxiways}
        instruction = "ground.taxi_out"
        across, crossings = self._quiet_crossings(geo, route.crossings, route.nodes)
        if across is not None:
            note = across if note is None else across + note
        if route.crossings:
            self._crossings = route.crossings
        if crossings:
            instruction = "ground.taxi_out_hold_short"
            slots["hold_short"] = self._crossing_side(geo, crossings[0], route.nodes)
        elif route.hold_point and route.taxiways != (route.hold_point,):  # "runway 25L at Delta, taxi via Charlie, Delta"
            # (Only one taxiway, the one with the hold line: "runway 06L, taxi via A4", not "at A4, via A4".)
            instruction = "ground.taxi_out_at"
            slots["hold_point"] = route.hold_point
        graph = self._taxi_graph(geo)
        path = (geo.icao, [graph.positions[n] for n in route.nodes if n in graph.positions])
        self._schedule(t, instruction, slots, facility, clearance="taxi",
                       on_issue=lambda: (self._assign(departure_runway=end.ident, taxi_route=route.taxiways),
                                         setattr(self, "_taxi_path", path)), note=note)

    def _on_course_fix(self, own: OwnshipState | None) -> str | None:
        """Where departure sends a flight it has on runway heading (no SID: "fly runway heading" from the tower): the
        first fix of its route still ahead, or its destination when the route has none. None when the flight isn't
        on runway heading. Nobody turned the flight on course: it flew runway heading until the pilot asked."""
        if own is None or "on_course" in self.state.flags:
            return None
        flight = self.state.flight
        runway = self.state.assignments.departure_runway
        start = self._sid_start(runway) if runway else None
        if start is not None and start.kind == "vectors" and start.fix:
            # On a SID of a heading and then vectors: to the fix they end at (Toronto's GOPUP4 off 23: heading 245, then
            # direct TILAM; "cleared for takeoff" by the SID's name, and nobody ever said "direct TILAM")
            return start.fix if {*VECTORED_TAKEOFFS, "tower.takeoff_sid"} & set(self.state.issued) else None
        if not VECTORED_TAKEOFFS & set(self.state.issued):
            return None
        # The filed SID not given (none from the runway the flight left from: "radar vectors to SEGRE"): its fixes
        # aren't in the pilot's FMS, and "proceed direct RBO" was to a fix of Madrid's PINA3N, off 36L, after 32R.
        dropped = {f.ident.upper() for f in self.route.procedure(self._filed_sid, "CLB")} \
            if self._filed_sid and (self.cfg.sid or "").upper() != self._filed_sid.upper() else set()
        for fix in self.route.fixes:
            ident = fix.ident.upper()
            if ident in ("TOC", "TOD") or ident in (flight.origin, flight.destination) or not ident.isalpha() \
                    or ident in dropped:
                continue
            if _distance_nm(own.lat, own.lon, fix.lat, fix.lon) >= ON_COURSE_MIN_NM:
                return fix.ident
        return self._airport_name(flight.destination) if flight.destination else None

    def _checkin(self, t: float, facility: Facility, own: OwnshipState | None) -> None:
        self._checkin_answer(t, facility, own)
        st = self.state
        fix = self._on_course_fix(own)
        vectored = bool(VECTORED_TAKEOFFS & set(st.issued)) or fix is not None
        # (Level already at a low cruise is still on runway heading: only the climb out was looked at.)
        out_there = st.phase is not None and P(st.phase) in (P.DEPARTURE, P.CRUISE) and not self._vfr
        said = any("fix" in item.slots for item in self._scheduled if item.facility == facility)
        if facility.controller in ("departure", "center") and out_there and fix is not None and not said:
            # Off on runway heading with no SID, handed by tower straight to a centre (Flagstaff to Albuquerque Center,
            # no departure controller): the centre turns it on course, as departure would, or it flies runway
            # heading until the pilot asks. (Departure's check-in says it itself, mostly.)
            self._schedule(t, "common.direct", {"fix": fix}, facility)
        if facility.controller in ("departure", "center") and vectored:
            st.flags.add("on_course")

    def _checkin_answer(self, t: float, facility: Facility, own: OwnshipState | None) -> None:
        st = self.state
        self._checked_in.add(facility.station)
        if self._vfr and self._vfr_checkin(t, facility, own):
            return
        if facility.controller == "departure":
            cruise = st.assignments.cruise_ft or st.flight.cruise_ft
            assigned = st.assignments.altitude_ft
            if cruise and own is not None and assigned and own.alt_indicated_ft < assigned - DEPARTURE_REACHING_FT \
                    and min(cruise, DEPARTURE_TOP_FT) - assigned > 4000:  # (a low cruise just above: given at once)
                # Still climbing to the clearance's altitude: radar contact, and the next step as it gets near
                # (``_climb_due``), not the whole climb at once.
                if (fix := self._on_course_fix(own)) is not None:
                    self._schedule(t, "departure.radar_contact_only_direct", {"station": facility.station, "fix": fix},
                                   facility)
                else:
                    self._schedule(t, "departure.radar_contact_only", {"station": facility.station}, facility,
                                   expects_readback=False)
                return
            if cruise:
                # The next step up, short of the top of departure's airspace: the centres above take it from there.
                top = self._climb_step(facility, own, cruise)
                if (fix := self._on_course_fix(own)) is not None:
                    self._schedule(t, "departure.radar_contact_direct", {"station": facility.station, "altitude": top,
                                                                         "fix": fix}, facility,
                                   on_issue=lambda: self._assign(altitude_ft=top))
                else:
                    self._schedule(t, "departure.radar_contact", {"station": facility.station, "altitude": top}, facility,
                                   on_issue=lambda: self._assign(altitude_ft=top))
                return
        elif facility.controller == "center":
            # A handoff carries the flight with it: the next centre already has what it was assigned,
            # and says so, rather than starting the conversation again from nothing. Still climbing
            # below the filed level, though, the first thing a centre does is let it carry on up:
            # "maintain 5,000" to an aircraft passing 15,500 is a clearance nobody can fly.
            assigned = st.assignments.altitude_ft
            cruise = st.assignments.cruise_ft or st.flight.cruise_ft
            climbing_out = P(st.phase) in (P.DEPARTURE, P.CRUISE) and "descend" not in st.flags
            if own is not None and cruise and climbing_out and (assigned is None or assigned < cruise) \
                    and own.alt_indicated_ft >= (assigned or 0) - 1500:
                # Nearly up to what departure gave, or past it: the next step of the climb (never "descend" back
                # down to departure's altitude: a flight above it on the way up is taken on up from there).
                if own.alt_indicated_ft < cruise - 500:
                    step = self._climb_step(facility, own, cruise)
                    self._schedule(t, "center.radar_contact", {"station": facility.station, "altitude": step}, facility,
                                   on_issue=lambda: self._assign(altitude_ft=step))
                else:
                    self._schedule(t, "center.checkin_level", {"station": facility.station, "altitude": cruise}, facility,
                                   expects_readback=False, on_issue=lambda: self._assign(altitude_ft=cruise))
                return
            if assigned is not None and own is not None and own.alt_indicated_ft > assigned + 500:
                # Checking in on the way down: "continue descent", not "maintain" an altitude still far below.
                via = self._via_floor is not None and self.cfg.star
                if via and self.region.icao:
                    # An altitude said: read back, never "roger"-ed as though it were news.
                    self._schedule(t, "center.checkin_descend_star", {"station": facility.station, "procedure": self.cfg.star,
                                                                      "altitude": self._via_floor}, facility)
                elif via:
                    self._schedule(t, "center.checkin_descend_via", {"station": facility.station,
                                                                     "procedure": self.cfg.star}, facility, expects_readback=False)
                elif own.vs_fpm < -300:  # on the way down already
                    self._schedule(t, "center.checkin_descending", {"station": facility.station, "altitude": assigned},
                                   facility, expects_readback=False)
                else:  # level above it: the descent, said again
                    self._schedule(t, "center.checkin_descend", {"station": facility.station, "altitude": assigned}, facility)
            elif assigned is not None and own is not None and own.alt_indicated_ft < assigned - 500 and own.vs_fpm > 300:
                self._schedule(t, "center.checkin_climbing", {"station": facility.station, "altitude": assigned},
                               facility, expects_readback=False)  # on the way up to it: carry on
            elif assigned is not None and own is not None and own.alt_indicated_ft < assigned - 500:
                # Level below it (a SID's 6,000 with 9,000 given): the climb, not "maintain 9,000" to an aircraft at 6.
                # It's what the flight was given and read back already: said again, no readback waited for.
                self._schedule(t, "center.checkin_climb", {"station": facility.station, "altitude": assigned}, facility,
                               expects_readback=False)
            elif assigned is not None and own is not None and abs(own.alt_indicated_ft - assigned) < 300 \
                    and any(c != facility.station for c in self._checked_in):
                # Level at it, handed on from another centre: its level is known, so just the acknowledgement ("roger",
                # "radar contact"). "Maintain flight level 320" said back every time to a flight level at it isn't
                # what a controller says.
                self._schedule(t, "center.checkin_ack", {"station": facility.station}, facility, expects_readback=False)
            elif assigned is not None:
                self._schedule(t, "center.checkin_level", {"station": facility.station, "altitude": assigned},
                               facility, expects_readback=False)  # confirming what is already assigned
            else:
                self._schedule(t, "center.checkin", {"station": facility.station}, facility)
            return
        elif facility.controller == "approach" and "approach" not in st.clearances and own is not None:
            plan = self._arrival_plan(own)
            # Still on the STAR it was cleared down: above its floor, or below it and still descending on it (the
            # flight plan's floor isn't always the STAR's last restriction; a "descend and maintain" and a vector
            # then made no sense with the STAR's next fix right there).
            on_star = own.alt_indicated_ft > self._via_floor + 500 or own.vs_fpm < -300 \
                if self._via_floor is not None else False
            if plan is not None and self._via_floor is not None and self.cfg.star \
                    and on_star and not self._going_around:
                # Checking in on the STAR it was cleared to descend via: it carries on down it, and the descent isn't
                # said again ("how many times do I need to tell you"); nor is the approach, if the centre gave it.
                if st.assignments.approach == plan["approach"].display and plan["approach"].kind.upper() == "VISUAL" \
                        and self.region.icao:
                    # "For this visual I need vectors, there is no approach" (Haneda): said they're coming, at the
                    # check-in. (In the US a STAR runs on to the visual; the approach isn't said again there.)
                    self._schedule(t, "approach.checkin_vectors", {"station": facility.station, "approach": plan["approach"]},
                                   facility, expects_readback=False,
                                   note=self._atis_note(st.flight.destination, st.assignments.arrival_atis)
                                   or self._altimeter_note(st.flight.destination))
                    return
                if st.assignments.approach == plan["approach"].display and plan["approach"].display in self._approach_said:
                    self._schedule(t, "approach.checkin_roger", {"station": facility.station}, facility,
                                   expects_readback=False,
                                   note=self._atis_note(st.flight.destination, st.assignments.arrival_atis)
                                   or self._altimeter_note(st.flight.destination))
                    return
                self._schedule(t, "approach.checkin_descend_star" if self.region.icao else "approach.checkin_descend_via",
                               {"station": facility.station, "procedure": self.cfg.star, "approach": plan["approach"],
                                "altitude": self._via_floor}, facility,
                               expects_readback=bool(self.region.icao),  # ICAO says the altitude: read back
                               on_issue=lambda: self._assign(approach=plan["approach"].display,
                                                             arrival_runway=plan["approach"].landing_runway),
                               note=self._atis_note(st.flight.destination, st.assignments.arrival_atis)
                               or self._altimeter_note(st.flight.destination))
                return
            if plan is not None:
                # Never a climb: already lower than the step, the next thousand down. Nor below the minimum here: Zurich
                # Approach's "descend to 5,000 feet" came over ground with a 6,500 ft minimum, then "climb to 6,000".
                step = min(self._step_altitude(own, plan), max(plan["approach_alt"], int(own.alt_indicated_ft // 1000 * 1000)))
                if (minimum := self._minimum_here(own)) is not None:
                    step = max(step, min(int(math.ceil(minimum / 500.0) * 500), int(own.alt_indicated_ft // 100 * 100)))
                geo = self.geometry(st.flight.destination)
                way = self.terrain.route_corridor_ft([(own.lat, own.lon), (geo.airport.lat, geo.airport.lon)]) \
                    if geo is not None and self.terrain else None
                if way is not None:
                    # ... nor below the mountains between here and the field: the next steps come past them
                    step = max(step, min(int(math.ceil(way / 1000.0) * 1000), int(own.alt_indicated_ft // 100 * 100)))
                if (coming := self._pattern_floor(own, plan)) is not None:
                    step = max(step, min(coming, int(own.alt_indicated_ft // 100 * 100)))  # (the vectors after it)
                altitude, instruction = self._arrival_altitude(step, own, "approach")
                self._schedule(
                    t, instruction, {"station": facility.station, "altitude": altitude, "approach": plan["approach"]},
                    facility, on_issue=lambda: self._assign(altitude_ft=altitude, approach=plan["approach"].display,
                                                            arrival_runway=plan["approach"].landing_runway),
                    note=self._atis_note(st.flight.destination, st.assignments.arrival_atis)
                    or self._altimeter_note(st.flight.destination),
                )
                return
        elif facility.controller == "tower" and st.phase in (P.ARRIVAL, P.APPROACH, P.LANDING) \
                and "landing" not in st.clearances:
            self._tower_inbound(t, own, facility)
            return
        self._schedule(t, "common.roger", {}, facility)

    def _placed_for_final(self, own: OwnshipState) -> bool:
        """Where an approach clearance can be flown from: on the final already, or out on its side of the field and
        heading in. "Field in sight" north of Orlando on the way south to 35R was cleared the visual and handed to
        tower there: nobody turned it in, and it flew 25 miles south."""
        plan = self._arrival_plan(own)
        geo = self.geometry(self.state.flight.destination)
        end = geo.end(plan["final"]) if plan is not None and geo is not None else None
        if end is None or self._joining_final(own) or self._dest_context().final is not None:
            return True  # (lined up with one of the destination's runways: placed, whichever the plan had)
        out, lateral = vectors.frame(geo, end, own.lat, own.lon)
        inbound_off = abs(((own.hdg_true - end.heading_true) + 540) % 360 - 180)
        return out > 2.0 and inbound_off <= PLACED_HEADING_DEG and abs(lateral) <= max(3.0, out * 0.6)

    def _expect_visual(self, t: float, own: OwnshipState, facility: Facility) -> None:
        """The field in sight, not yet placed for it: expect the visual, vectors on; the turn onto the final clears it."""
        plan = self._arrival_plan(own)
        if plan is None or not self._visual_weather():
            # (Under the visual's minimums: the instrument approach stays. "Inbound for landing" at Tarama got "expect
            # the visual", then "the weather's gone below visual minimums" two minutes later.)
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return
        plan["approach"] = Approach("VISUAL", plan["final"])  # the field in sight: the visual, at the turn in
        self._schedule(t, "approach.expect_visual", {"approach": plan["approach"], "runway": plan["final"]}, facility,
                       expects_readback=False,
                       on_issue=lambda: self._assign(approach=plan["approach"].display,
                                                     arrival_runway=plan["approach"].landing_runway))
        self._vector_t = -math.inf  # the next heading now, not after the usual gap

    def _clear_approach(self, t: float, own: OwnshipState, facility: Facility, *, delay: bool) -> None:
        plan = self._arrival_plan(own)
        tower = self.facility("tower")
        if plan is not None and tower is None and self._untowered_arrival():
            # No tower there: the approach cleared on its own (the field's frequency follows, once established).
            self._schedule(t, "approach.cleared_star", {"approach": plan["approach"]}, facility, delay=delay,
                           clearance="approach",
                           on_issue=lambda: (self._assign(approach=plan["approach"].display,
                                                          arrival_runway=plan["approach"].landing_runway),
                                             setattr(self, "_going_around", False)))
            return
        if plan is None or tower is None:
            self._schedule(t, "common.roger", {}, facility)
            return
        self._schedule(
            t, "approach.cleared", {"approach": plan["approach"], "station": tower.station, "frequency": tower.mhz},
            facility, delay=delay, clearance="approach", handoff_to=tower,
            on_issue=lambda: (self._assign(approach=plan["approach"].display, arrival_runway=plan["approach"].landing_runway),
                              setattr(self, "_going_around", False)),
        )

    def _arrival_altitude(self, planned: int, own: OwnshipState, controller: str) -> tuple[int, str]:
        """An arrival altitude and the instruction for it. Above ``planned``: descend to it. Below it and still
        climbing toward a higher assigned altitude (a short hop): maintain ``planned``, which stops the climb
        there. Assigned lower than planned (a low cruise): maintain that. Arrivals are never told to climb."""
        assigned = self.state.assignments.altitude_ft
        flying = int(round(own.alt_indicated_ft, -2))
        if flying > planned + 200 and (assigned is None or assigned > planned):
            return planned, f"{controller}.descend"
        if assigned is not None and assigned <= planned:
            # Already cleared lower (descending via the arrival): still well above it, that's "descend and maintain".
            return assigned, f"{controller}.descend" if flying > assigned + 500 else f"{controller}.maintain"
        return planned, f"{controller}.maintain"

    def _descent_due(self, own: OwnshipState, *, lead_min: float = 0.0) -> bool:
        """Time to clear the descent: DESCENT_LEAD_MIN before the top of descent.

        Waiting for the aircraft to start down means it starts down without a clearance: an FMS works out
        its own top of descent from the arrival's restrictions, and on the San Diego to Phoenix flight it
        began 23 nm before the one SimBrief planned. Given early, at pilot's discretion (or "descend via"
        the arrival), the crew starts down when their numbers say to.
        """
        st = self.state
        geo = self.geometry(st.flight.destination)
        if geo is None:
            return False
        level = st.assignments.altitude_ft or int(own.alt_indicated_ft)
        start_nm = self.descent_starts_nm(geo, level)
        return geo.distance_nm(own.lat, own.lon) <= start_nm + own.gs_kt / 60 * max(lead_min, DESCENT_LEAD_MIN)

    def _started_down(self, own: OwnshipState) -> bool:
        """Out of the cruise level by itself, near its top of descent (its FMS's own, some way before the plan's): cleared
        down now, not asked to verify its altitude."""
        level = self.state.assignments.altitude_ft
        return level is not None and own.vs_fpm < -500 and own.alt_indicated_ft < level - 200 and P(self.state.phase) is P.CRUISE \
            and self._descent_due(own, lead_min=EARLY_DESCENT_MIN)

    def _descent_ignored(self, own: OwnshipState) -> bool:
        """Cleared down, well past where the descent should have begun, and still up there, not descending."""
        st, geo = self.state, self.geometry(self.state.flight.destination)
        target = st.assignments.altitude_ft
        if own.t - getattr(self, "_altitude_given_t", -math.inf) < DESCENT_GIVEN_GRACE_S:
            return False  # just given: "start your descent now" 31 s after "descend and maintain 3,000" was no time
        trail = self._descent_trail
        if not trail or own.t - trail[-1][0] >= 5.0:
            trail.append((own.t, own.alt_indicated_ft))
        while trail and own.t - trail[0][0] > 90.0:
            trail.pop(0)
        if geo is None or target is None or self._descent_told >= DESCENT_TOLD_MOST or own.vs_fpm < -300 \
                or own.alt_indicated_ft < target + 3000 or own.t - self._descent_told_t < DESCENT_TOLD_EVERY_S:
            return False
        # Over the last minute, not this second: a descent levelling off a moment between two of the arrival's
        # constraints heard "start your descent now" (Memphis, descending via the TRSSH2 at 2,000 feet a minute).
        minute_ago = next((alt for when, alt in trail if own.t - when >= 60.0), None)
        if minute_ago is None or minute_ago - own.alt_indicated_ft > 500:
            return False
        if (late := self._late_for_star(own)) is not None:
            return late
        needed = self.descent_starts_nm(geo, int(own.alt_indicated_ft))
        return geo.distance_nm(own.lat, own.lon) <= needed - DESCENT_PAST_NM

    def descent_starts_nm(self, geo: AirportGeometry, level: int) -> float:
        """How far from ``geo`` the descent from ``level`` starts. The plan's top of descent is for the plan's destination:
        diverted, or on the way back, its distance to the other airport means nothing."""
        planned = (self.cfg.destination or "").upper() in ("", geo.icao)
        return (self.route if planned else Route(())).descent_distance_nm(geo.airport.lat, geo.airport.lon, level, geo.airport.elev_ft)

    def _late_for_star(self, own: OwnshipState) -> bool | None:
        """Flying the filed arrival: too high to make one of its published altitudes still ahead. None when it isn't
        flown, or nothing on it ahead has an altitude to be down to (the plan's top of descent is gone by then).

        Van Nuys' JANNY5 comes down in steps, FL240 at JOEES to 8,000 at JANNY over a hundred miles: a flight that crossed
        every one of them within a hundred feet was "past your descent point", then "well above the descent profile",
        by a straight line from the plan's top of descent."""
        star = (self.cfg.star or "").upper()
        if not star or self.state.assignments.heading is not None:
            return None
        if self.star_keeps_up(own):
            return False  # its next altitude is the one it's at
        side = (self.state.assignments.arrival_runway or self.cfg.arr_runway or "").upper().lstrip("0")
        tops: dict[str, int] = {}
        for leg in self._star_legs.get(star, ()):
            way = (leg.transition or "").upper()
            if way.startswith("RW") and side and way[2:].lstrip("0") != side:
                continue  # another runway's way in
            if leg.altitude in ("at", "below", "between") and leg.alt1_ft > 0:
                tops[leg.fix.upper()] = leg.alt1_ft
        points = self._route_points()
        # The leg it's on, for the fix it's really coming up to (the route's progress has one 20 miles off reached already,
        # and the altitude there with it); none yet, on the way to the first.
        on = [(_leg_nm(own.lat, own.lon, a[1], a[2], b[1], b[2]), k + 1)
              for k, (a, b) in enumerate(zip(points, points[1:], strict=False)) if _along_leg(own, a, b)]
        i = min(on)[1] if on else self._next_fix(own, points)
        ahead = points[i:] if i is not None else []
        if not any(ident.upper() in tops for ident, _, _ in ahead):  # (a plan without the arrival's fixes: its own legs)
            ahead = [(leg.fix, leg.lat, leg.lon) for leg in self._star_ahead(own, side)]
        run, at, found = 0.0, (own.lat, own.lon), False
        for ident, lat, lon in ahead:
            run += haversine_nm(at[0], at[1], lat, lon)
            at = (lat, lon)
            if (top := tops.get(ident.upper())) is None:
                continue
            found = True
            if (own.alt_indicated_ft - top) / 1000.0 * TOD_NM_PER_1000FT - run > DESCENT_LATE_NM:
                return True
        return False if found else None

    def _clear_descent(self, t: float, own: OwnshipState, facility: Facility, plan: dict[str, Any], *, late: bool = False) -> None:
        """The descent from cruise, ahead of the top of descent: "descend via" the filed arrival when there is
        one, otherwise at pilot's discretion to the arrival altitude."""
        st = self.state
        st.flags.add("descend")
        approach = plan["approach"]

        def assigned(altitude: int, via: bool) -> Callable[[], None]:
            def apply() -> None:
                self._via_floor = altitude if via else None
                self._assign(altitude_ft=altitude, approach=approach.display, arrival_runway=approach.landing_runway)
            return apply

        self._star_for_runway(approach.landing_runway)
        if self.cfg.star and not self.region.icao and self._star_legs.get(self.cfg.star.upper()) \
                and self._star_floor() is None:
            # Nothing published on the arrival to descend via (Chicago's WYNDE3: its legs in the navdata, no altitudes on
            # them): an altitude to descend to, as for a flight with no STAR ("descend via" left the pilot guessing where to
            # stop). It's still the arrival flown, and approach takes it down from there. (Its legs not known at all:
            # "descend via", as before.)
            logging.getLogger(__name__).info("ATC: no altitudes published on %s: descend and maintain, not descend via",
                                             self.cfg.star)
        elif self.cfg.star:
            planned = self.route.arrival_floor_ft
            if planned is not None and planned > STAR_FLOOR_MAX_FT:
                planned = None  # a plan's predicted level at the arrival's last fix (FL250 thirty miles out): no floor
            floor = self._star_floor() or planned or plan["arrival_alt"]
            if self.region.icao:
                # One altitude for the whole way down, a round one nobody has to take back: Sydney's RIVET4 ends at 1,900,
                # cleared down to it from FL330, then climbed to 3,000 over the hills ("it should be either 3000, 4000,
                # 5000, or 6000 depending on minimum altitude").
                floor = max(int(math.ceil(floor / 1000.0)) * 1000, self._arrival_stop(plan) or 3000)
            if (over := self._route_floor(own)) is not None and over > floor:
                # Not below the mountains on the way there: cleared to 7,000 from over Geneva, ATC made it FL090 eight
                # seconds later and FL100 after that, the flight still at FL340 ("can this give me one altitude?").
                # Approach takes it on down past them.
                floor = min(int(math.ceil(over / 1000.0)) * 1000, own.alt_indicated_ft // 1000 * 1000)
                floor = int(floor)
            if self.region.icao:  # "descend FL110, cleared TINI9W arrival": a level to stop at, as ICAO says it
                # "When ready": the crew starts down at their own top of descent (the FMS's), not the plan's. Only a
                # flight already on the way down (it started before the clearance) gets it without.
                descending = late and own.vs_fpm < -500
                # (A level to stop at, cleared: vectored off the arrival, it still is. Taken as the STAR's floor, Dubai's
                # vectors put the flight at the 11,100 it was passing, unsaid, and the copilot called it 2,000 low.)
                self._schedule(t, "center.descend_star" if descending else "center.descend_star_pd",
                               {"procedure": self.cfg.star, "approach": approach,
                                                          "altitude": floor}, facility, delay=False,
                               on_issue=assigned(floor, False), note=self._altimeter_note(st.flight.destination))
                return
            self._schedule(t, "center.descend_via", {"procedure": self.cfg.star, "approach": approach}, facility,
                           delay=False, on_issue=assigned(floor, True), note=self._altimeter_note(st.flight.destination))
            return
        altitude, instruction = self._arrival_altitude(plan["center_alt"], own, "center")
        if instruction == "center.descend":
            # Kept high until the way there is clear of the terrain, and held up first when the arrivals are stacked.
            if (route_floor := self._route_floor(own)) is not None and route_floor > altitude:
                altitude = route_floor
            altitude = self._flow_level(own, altitude)
        if not late and instruction == "center.descend" and (fix := self._crossing_restriction(own, altitude)) is not None:
            self._schedule(t, "center.descend_cross", {"fix": fix, "altitude": altitude, "approach": approach}, facility,
                           delay=False, on_issue=assigned(altitude, False), note=self._altimeter_note(st.flight.destination))
            return
        if late:  # already on the way down, or a short hop still climbing: "descend and maintain", or "maintain"
            self._schedule(t, instruction, {"altitude": altitude, "approach": approach}, facility, delay=False,
                           on_issue=assigned(altitude, False), note=self._altimeter_note(st.flight.destination))
            return
        self._schedule(t, "center.descend_pd", {"altitude": altitude, "approach": approach}, facility, delay=False,
                       on_issue=assigned(altitude, False), note=self._altimeter_note(st.flight.destination))

    @staticmethod
    def _backtracks(geo: AirportGeometry, runway, own: OwnshipState, path: list[tuple[float, float]]) -> bool:
        """The way in from here starts back along the runway it's on, the way it came: the first stretch of ``path`` (local
        metres) BACKTRACK_LOOK_M on is still on the runway, behind the aircraft."""
        here = geo.xy(own.lat, own.lon)
        ahead = next((p for p in path if math.dist(p, here) >= BACKTRACK_LOOK_M), None)
        if ahead is None or not runway.contains(ahead, 10.0):
            return False
        way = math.degrees(math.atan2(ahead[0] - here[0], ahead[1] - here[1])) % 360
        return abs(((way - own.hdg_true + 540) % 360) - 180) > 120.0

    def _star_for_runway(self, runway: str | None) -> None:
        """The filed STAR doesn't go to the runway landing on (the sim's navdata knows its runway transitions): the one
        from the same place that does is given instead, its fixes in the route in place of the filed one's; with none,
        no STAR, and vectors. Dubai landing 30L: "cleared VUTE3E arrival", an arrival for 12L and 12R only, and the
        vectors started before the flight reached it."""
        dest = (self.state.flight.destination or "").upper()
        known, filed = self._arrivals_at.get(dest), self.cfg.star
        if not known or not filed or not runway:
            return
        old = list(self.route.fixes)
        star_fixes = [f for f in old if (f.via or "").upper() == filed.upper()]
        first = star_fixes[0] if star_fixes else None
        entry = self._star_entry(first) if first is not None else None
        before = old[old.index(first) - 1] if first is not None and old.index(first) > 0 else None
        idents = tuple(f.ident for f in (entry, before, first) if f is not None)
        chosen = procedures.star_for_runway(known, runway, filed, idents)
        if chosen is not None and (chosen.name.upper() == filed.upper() or procedures._same_sid(chosen.name, filed)
                                   or procedures._revision(chosen.name, filed)):
            if not self._star_legs.get(filed.upper()):
                self._star_legs[filed.upper()] = chosen.legs  # (its restrictions, under the name filed)
            self._star_ending(chosen, runway, filed, star_fixes, before.ident if before is not None else "")
            return
        start = old.index(first) if first is not None else len(old)
        head = [f for f in old[:start] if (f.via or "").upper() != filed.upper()]
        tail = [f for f in old[start:] if (f.via or "").upper() != filed.upper() or f.ident.upper() == dest]  # (the airport)
        new: list[RouteFix] = []
        if chosen is not None:
            have = {f.ident.upper() for f in head[-3:]}
            entry_name = head[-1].ident if head else ""
            for leg in procedures.star_route(chosen, runway, entry_name):
                if leg.lat is None or leg.lon is None or leg.fix.upper() in have:
                    continue
                new.append(RouteFix(leg.fix, leg.lat, leg.lon, stage="DSC", via=chosen.name))
            self._star_legs[chosen.name.upper()] = chosen.legs
        logging.getLogger(__name__).info("ATC: runway %s in use, the filed %s doesn't go to it: %s", runway, filed,
                                         f"the {chosen.name} instead" if chosen is not None else "vectors, no STAR")
        self.route = Route(tuple(head + new + tail))
        self.cfg = replace(self.cfg, star=chosen.name if chosen is not None else "")
        self._route_reached = 0 if not hasattr(self, "_route_reached") else min(self._route_reached, len(head))

    def _star_ending(self, star, runway: str, filed: str, fixes: list[RouteFix], entry: str) -> None:
        """The same arrival, flown to another runway than the plan's: its ending there put in the route. Sydney's RIVET4,
        filed for 16L (BOOGI, TESAT over the field) and landing 34L (BOOGI, DUDOK, NASHO): taken for an arrival that ran
        past the field, the flight was vectored off it 30 miles out ("why? we still have more waypoints?")."""
        dest = (self.state.flight.destination or "").upper()
        endings = [leg for leg in star.legs if (leg.transition or "").upper().startswith("RW")]
        common = {leg.fix.upper() for leg in star.legs if not (leg.transition or "").upper().startswith("RW")}
        way = [leg for leg in procedures.star_route(star, runway, entry) if leg.lat is not None and leg.lon is not None]
        ours = {leg.fix.upper() for leg in way} - common
        others = {leg.fix.upper() for leg in endings} - common - ours
        old = list(self.route.fixes)
        start = old.index(fixes[0]) if fixes else 0
        before = {f.ident.upper() for f in old[:start]}  # (an entry the airway brings: Hong Kong's SIERA, on R473)
        if not ours - before or ours - before <= {f.ident.upper() for f in fixes} and not others & {f.ident.upper() for f in fixes}:
            return
        kept = [f for f in fixes if f.ident.upper() not in others and f.ident.upper() != dest]
        have = {f.ident.upper() for f in kept} | before
        # Only what comes after the last of them it shares: every ending of SIER7A starts with SIERA, its entry, and put
        # in again after LIMES it made the flight, still forty miles short of it, one that had flown the arrival.
        last = max((i for i, leg in enumerate(way) if leg.fix.upper() in have), default=-1)
        ending = [RouteFix(leg.fix, leg.lat, leg.lon, stage="DSC", via=filed) for leg in way[last + 1:]]
        if not kept or not ending and len(kept) == len([f for f in fixes if f.ident.upper() != dest]):
            return
        rest = [f for f in old[start:] if not any(f is x for x in fixes) or f.ident.upper() == dest]
        self.route = Route((*old[:start], *kept, *ending, *rest))
        logging.getLogger(__name__).info("ATC: the %s flown to runway %s: %s", filed, runway,
                                         " ".join(f.ident for f in (*kept, *ending)))

    def _star_floor(self) -> int | None:
        """The filed arrival's lowest published altitude (the sim's navdata: its restrictions, "between FL070 and
        FL110" counting as FL110), on its common part and the landing runway's transition; None: not known."""
        legs = self._star_legs.get((self.cfg.star or "").upper(), ())
        runway = (self.state.assignments.arrival_runway or self.cfg.arr_runway or "").upper().lstrip("0")
        found = []
        for leg in legs:
            transition = (leg.transition or "").upper()
            if transition.startswith("RW") and runway and transition[2:].lstrip("0") != runway:
                continue  # another runway's way in
            if leg.altitude in ("at", "above", "below") and leg.alt1_ft > 0:
                found.append(leg.alt1_ft)
            elif leg.altitude == "between" and (leg.alt1_ft or leg.alt2_ft):
                found.append(leg.alt1_ft or leg.alt2_ft)
        return int(math.ceil(min(found) / 100.0) * 100) if found else None

    def _joining_final(self, own: OwnshipState) -> bool:
        """About to join the final approach course: the moment approach clears the approach.

        Being near the airport isn't it: an arrival from the west to Phoenix's 26 passes the field on a
        downwind and was cleared there, long before the turn in. Within 3 nm of the extended centreline,
        20 nm or less out and pointing inbound (a base leg, an intercept, or already lined up) is."""
        ctx = self.tracker.context
        if self._going_around and (own.vs_fpm > GO_AROUND_CLIMB_FPM or own.t - self._go_around_t < GO_AROUND_SETTLE_S):
            # Climbing away on a go-around, still lined up: not joining the final. Approach cleared the approach again
            # there, which ended the go-around, and tower cleared it to land over the pilot's "going around".
            return False
        geo = self.geometry(self.state.flight.destination)
        if geo is None or not geo.runways:
            return ctx.destination_distance_nm is not None and ctx.destination_distance_nm <= 10.0
        final = geo.final_approach(own.lat, own.lon, own.hdg_true, max_distance_nm=JOIN_FINAL_NM,
                                   max_lateral_m=JOIN_LATERAL_NM * 1852.0, heading_tolerance=JOIN_HEADING_DEG)
        runway = self.state.assignments.arrival_runway
        return final is not None and final.distance_nm >= 1.0 and (runway is None or final.end.ident == runway)

    def _tower_inbound(self, t: float, own: OwnshipState | None, facility: Facility, *, runway: str | None = None) -> None:
        """An arrival calling tower. Cleared to land once on final with the runway seen empty; before then,
        "continue": a clearance given ten miles out promises a runway nobody has looked at yet. Tower
        clears it itself on the way in (_monitor), so the pilot needn't ask again."""
        st, ctx = self.state, self._dest_context()
        on_final = ctx.final is not None and ctx.final.distance_nm <= LANDING_CLEARANCE_NM
        landing = runway or (self._landing_runway(own) if own is not None else None)
        if "emergency" in st.flags or (on_final and own is not None and (
                landing is None or (self._traffic_on_runway(own, landing) is None
                                    and self._traffic_ahead(own, landing) is None))):
            self._clear_to_land(t, own, facility, delay=True, runway=runway)
            return
        if landing is None:
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return
        self._schedule(t, "tower.continue", {"runway": landing}, facility, expects_readback=False)

    def _clear_to_land(self, t: float, own: OwnshipState | None, facility: Facility, *, delay: bool, runway: str | None = None) -> None:
        st, ctx = self.state, self._dest_context()
        geo = self.geometry(st.flight.destination)
        if runway is not None and geo is not None and geo.end(runway) is None:
            runway = None  # the pilot named a runway the airport doesn't have ("08 left" at KPHX): use the real one
        # Lined up close in: that runway. Further out (maneuvering onto the approach, maybe across the other
        # end's centerline): the runway of the approach ATC cleared.
        close_final = ctx.final.end.ident if ctx.final is not None and ctx.final.distance_nm <= LINED_UP_NM else None
        cleared = st.assignments.arrival_runway if "approach" in st.clearances else None
        runway = runway or close_final or cleared or (ctx.final.end.ident if ctx.final else None) or st.assignments.arrival_runway
        if runway is None or own is None:
            if delay:  # the pilot asked, and we can't tell which runway; an automatic call just waits
                self._schedule(t, "common.say_again", {}, facility)
            return
        landing = self._vfr_landing() if self._vfr else "tower.land"
        notes = [n for n in (self._wake_caution(runway, t, landing=True), self._caution_note(st.flight.destination))
                 if n is not None]
        note = Phrase(", ".join(n.display for n in notes), ", ".join(n.spoken for n in notes)) if notes else None
        self._schedule(t, landing, {"runway": runway, "wind": self._surface_wind(own, st.flight.destination)}, facility,
                       delay=delay, clearance="landing", on_issue=lambda: self._assign(arrival_runway=runway), note=note)

    def _ramp_asked(self, text: str) -> "stands.Ramp | None":
        """The whole ramp a pilot asks for; None for a light aircraft's GA ramp, where ground sends it anyway."""
        ramp = stands.requested_ramp(normalize(text))
        return None if ramp is not None and ramp.kind == "ga" and not self.is_airliner() else ramp

    def _gate_now_taken(self, own: OwnshipState) -> "stands.Gate | None":
        """The gate ground gave, with an aircraft parked on it now (it wasn't when it was given), while there's still
        taxiing to do to it."""
        a = self.state.assignments
        if a.gate_index is None or self._ramp_name or a.gate_index in self._gates_taken or "taxi_in" not in self.state.clearances:
            return None
        geo = self.geometry(self.state.flight.destination)
        if geo is None:
            return None
        gate = next((g for g in stands.gates(geo, self._real_gates(geo.icao)) if g.index == a.gate_index), None)
        if gate is None or math.dist(geo.xy(own.lat, own.lon), geo.xy(gate.spot.lat, gate.spot.lon)) < 60:
            return None  # there already (the aircraft in it is ours)
        return gate if stands.occupied(gate, geo, self._others()) else None

    def _others(self) -> list[TrafficTarget]:
        """The traffic that keeps a gate from the pilot: not LocalTC's own aircraft only parked there (no real flight's),
        taken away from a gate the pilot asks for or is given ("Gate 118 is occupied" was one of them)."""
        return [x for oid, x in self._traffic.items() if oid not in self.static_traffic]

    def _taxi_in(self, t: float, facility: Facility, own: OwnshipState | None, *, requested: str | None = None,
                 note: Phrase | None = None, busy: "stands.Gate | None" = None,
                 area: tuple[frozenset[str], frozenset[str]] | None = None, to_ramp: "stands.Ramp | None" = None) -> None:
        """The taxi to the gate. ``requested``: the gate the pilot asked for ("we'd like gate Echo 9"): theirs if the
        scenery has it; if it doesn't, parking, never a gate number made up in its place (Las Vegas's "Gate 88").
        ``area``: the gates' letters asked for, and not wanted (``stands.requested_area``). ``to_ramp``: a whole ramp
        asked for ("the cargo ramp"), the spot on it the pilot's to pick."""
        ctx = self.tracker.context
        geo = ctx.airport
        if requested is not None or area is not None:
            to_ramp = None  # a stand named with it ("the cargo ramp, space 84 will do"): that one
        a = self.state.assignments
        # Asked again, ATC repeats the route it gave, it doesn't invent a new one: the search starts from
        # where the aircraft is, so a few metres of rollout would otherwise pick different exits each time. Only
        # the route in: the one out was at the other airport (Zurich was given Montreal's "A, F, B4, B").
        taxiways = self._taxi_in_route if "taxi_in" in self.state.clearances and requested is None and area is None \
            and to_ramp is None else None
        if geo is not None:
            geo = self._with_taxiway_names(geo)
        gate = None
        busy_note: Phrase | None = note
        lead: Phrase | None = None
        text = (self.state.exchanges[-1].text if self.state.exchanges and self.state.exchanges[-1].speaker == "pilot"
                else "").lower()
        taken_said = bool(re.search(r"\b(?:aircraft|airplane|plane|someone|somebody|occupied|taken)\b", text)) \
            and bool(re.search(r"\b(?:gate|stand)\b", text))
        if taken_said and a.gate_index is not None:
            self._gates_taken.add(a.gate_index)  # "there's an aircraft at our gate": not sent there again
            if busy is None and geo is not None:
                busy = next((g for g in stands.gates(geo, self._real_gates(geo.icao)) if g.index == a.gate_index), None)
        if requested is not None or area is not None or taken_said:
            self._ramp_name = ""
        if to_ramp is not None and geo is not None:
            gate = stands.on_ramp(geo, to_ramp, traffic=self._others(), real=self._real_gates(geo.icao), exclude=self._gates_taken,
                                  span=aircraft_size.wingspan_m(self.state.flight.aircraft_type or self._aircraft_title) or 0.0)
            if gate is not None:
                self._ramp_name = to_ramp.name
            else:  # said, not a gate given as if nothing had been asked
                busy_note = Phrase(f"no {to_ramp.name} here", f"no {to_ramp.name} here")
        if requested is not None and geo is not None:
            gate = stands.named(geo, requested, self._real_gates(geo.icao))
            if gate is None and (near := stands.nearest_named(geo, requested, self._real_gates(geo.icao),
                                                              self._gates_taken, self._others())) is not None:
                # Not one the scenery has (Las Vegas has E8 and E10, no E9): the nearest of that letter, and said so,
                # not D52 across the airport without a word.
                if near.label.upper().replace(" ", "")[:-1] != requested:  # ("N60", and N60R is it)
                    busy_note = Phrase(f"{requested} isn't available", f"{speech.gate_spoken(requested)} isn't available") \
                        if hasattr(speech, "gate_spoken") else Phrase(f"{requested} isn't available", f"{requested} isn't available")
                gate = near
            elif gate is not None and (gate.index in self._gates_taken or stands.occupied(gate, geo, self._others())):
                busy_note = Phrase(f"{gate.display} is occupied", f"{gate.display} is occupied")
                self._gates_taken.add(gate.index)
                gate, taxiways = None, None
            elif gate is None:
                # Nothing by that name here: said, not another gate given as if it were the one asked for ("request
                # taxi to gate 46B" got "taxi to Gate 14" without a word).
                busy_note = Phrase(f"gate {requested} isn't available", f"gate {speech.gate_spoken(requested)} isn't available") \
                    if hasattr(speech, "gate_spoken") else Phrase(f"gate {requested} isn't available", f"gate {requested} isn't available")
                taxiways = None
        if gate is None and (taxiways is None or taken_said):
            taxiways = None
            # A gate always: the one asked for if it's there and free, else the one already given (still free), else
            # one ATC picks.
            given = None
            if geo is not None and a.gate_index is not None and requested is None and a.gate_index not in self._gates_taken \
                    and not (area is not None and self._gate_outside(geo, a.gate_index, area)):
                given = next((g for g in stands.gates(geo, self._real_gates(geo.icao)) if g.index == a.gate_index), None)
                if given is not None and stands.occupied(given, geo, self._others()):
                    busy = given
                    self._gates_taken.add(given.index)
                    given = None
            # A gate given and now taken: the free one nearest to it (the same terminal, a short way further), with
            # an apology first. Gate 236 across the airfield, "Gate 403 is occupied" tacked on the end, sent the
            # flight back the way it came when 402 was free next door.
            gate = given or self._gate(geo, near=busy, area=area)
            told = "taxi_in" in self.state.clearances or self._gate_asked or taken_said or requested is not None
            if busy is not None and told:
                # (Never said to the pilot, only picked for the turn off: another, with no apology for a change they
                # never heard of)
                lead = Phrase(f"sorry, {busy.display} is occupied", f"sorry, {busy.display} is occupied")
        if gate is None:
            self._ramp_name = ""
        ramp = False  # to the GA ramp
        route = None
        if taxiways is None:
            graph = self._taxi_graph(geo) if geo is not None and own is not None else None
            route = graph.parking_route(own.lat, own.lon, gate.index, heading=own.hdg_true) \
                if graph is not None and gate is not None else None
            if route is None and graph is not None:
                # No gate (GA, or none free): the nearest parking; for GA the scenery's GA ramp, not an airliner gate.
                span = aircraft_size.wingspan_m(self.state.flight.aircraft_type or self._aircraft_title) or 0.0
                ga = not self.is_airliner()  # (a 757 is no GA ramp's, whatever its callsign)
                gate, route = None, graph.parking_route(own.lat, own.lon, kind=GA_PARKING if ga else "", heading=own.hdg_true,
                                                        span_m=span)
                ramp = ga and route is not None and route.nodes and route.nodes[-1][0] == "parking" and any(
                    p.index == route.nodes[-1][1] and p.kind.startswith(GA_PARKING) for p in geo.airport.parking)
            taxiways = route.taxiways if route is not None else None
            if route is not None and graph is not None:
                self._taxi_path = (geo.icao, [graph.positions[n] for n in route.nodes if n in graph.positions])
                # Runways on the way in (not the one just left): cleared across each as the aircraft reaches it, as
                # on the way out (Orlando's 18L, crossed with no word from ground).
                # The runway it's still on isn't one to cross: it's leaving it. The one it landed on, once off it,
                # is (Heathrow's 27L, vacated to the south, then crossed as 09R to the north side's stands).
                on = geo.runway_at(own.lat, own.lon, 30.0) if own is not None else None
                self._crossings = tuple(r for r in route.crossings if on is None or r != on.name)
                # (One tower has just cleared it across, called from before the far side: not held short of again)
                self._crossed, self._crossed_over = {r for r in self._crossings if r == self._crossing}, set()
                if on is not None and own is not None and self._backtracks(geo, on, own, [graph.positions[n] for n in route.nodes
                                                                                         if n in graph.positions]):
                    # Rolled out past the turn-off it's going in by (Princess Juliana's 10, no parallel taxiway: the
                    # way in is back along the runway): "backtrack runway 10, taxi to Gate A2 via G1, E".
                    landed = self.state.assignments.arrival_runway or next(
                        (e.ident for e in on.ends if abs(((e.heading_true - own.hdg_true + 540) % 360) - 180) < 90), on.name)
                    back = self.library.say("backtrack_lead", runway=landed)
                    lead = back if lead is None else lead + back
            if gate is None:
                self._ramp_name = ""
            shown = self._ramp_name[:1].upper() + self._ramp_name[1:]  # "Cargo ramp"
            self._assign(gate=(shown or gate.display) if gate else None, gate_index=gate.index if gate else None)
        where = f"the {self._ramp_name}" if self._ramp_name and a.gate else a.gate

        def keep() -> None:
            self._taxi_in_route = taxiways
            self._assign(taxi_route=tuple(taxiways or ()))  # the route in, not still the one out (the copilot checks it)

        # On the way in across a runway: "hold short runway 09R" in the taxi clearance, crossed when it's reached; one
        # nobody's using is crossed in the same breath.
        left = [r for r in self._crossings if r not in self._crossed]
        if left and taxiways and geo is not None:
            across, left = self._quiet_crossings(geo, left, route.nodes if route is not None else ())
            if across is not None:
                busy_note = across if busy_note is None else across + busy_note
        hold_short = self._crossing_side(geo, left[0], route.nodes if route is not None else ()) \
            if left and taxiways and geo is not None else None
        if where and taxiways and hold_short:
            self._schedule(t, "ground.taxi_to_gate_hold_short", {"taxi_route": taxiways, "gate": where, "hold_short": hold_short},
                           facility, clearance="taxi_in", on_issue=keep, note=busy_note, lead=lead)
        elif taxiways and hold_short and not where:
            self._schedule(t, "ground.taxi_in_ramp_hold_short" if ramp else "ground.taxi_in_hold_short",
                           {"taxi_route": taxiways, "hold_short": hold_short}, facility,
                           clearance="taxi_in", on_issue=keep, lead=lead)
        elif where and taxiways:
            self._schedule(t, "ground.taxi_to_gate", {"taxi_route": taxiways, "gate": where}, facility, clearance="taxi_in",
                           on_issue=keep, note=busy_note, lead=lead)
        elif where:  # a way there, but no names to give it by: the gate alone
            self._schedule(t, "ground.taxi_to_gate_no_route", {"gate": where}, facility, clearance="taxi_in", on_issue=keep,
                           note=busy_note, lead=lead)
        elif taxiways:
            self._schedule(t, "ground.taxi_in_ramp" if ramp else "ground.taxi_in", {"taxi_route": taxiways}, facility,
                           clearance="taxi_in", on_issue=keep, lead=lead)
        else:
            self._schedule(t, "ground.taxi_in_no_route", {}, facility, clearance="taxi_in")

    def _gate_outside(self, geo: AirportGeometry, index: int, area: tuple[frozenset[str], frozenset[str]]) -> bool:
        """The gate given isn't in the area asked for (or is in the one not wanted)."""
        gate = next((g for g in stands.gates(geo, self._real_gates(geo.icao)) if g.index == index), None)
        letter = "".join(c for c in gate.label if c.isalpha())[:1].upper() if gate is not None else ""
        wanted, unwanted = area
        return letter in unwanted or bool(wanted and letter not in wanted)

    def _gate(self, geo: AirportGeometry | None, near: "stands.Gate | None" = None,
              area: tuple[frozenset[str], frozenset[str]] | None = None) -> "stands.Gate | None":
        """A free gate at the destination for an airline flight. GA is sent to parking, not a numbered stand:
        "taxi to parking" is what a GA pilot hears, and the nearest ramp is where they go."""
        callsign = self._callsign()
        if geo is None or not callsign.is_airline:
            return None
        flight = self.state.flight
        return stands.assign(geo, airline=callsign.is_airline, cargo=callsign.ident[:3] in airlines.CARGO,
                             aircraft_type=flight.aircraft_type or "",
                             traffic=self._traffic.values(), seed=f"{callsign.ident}{self.cfg.seed}",
                             exclude=self._gates_taken | self.planned_stands(geo.icao),
                             near=(near.spot.lat, near.spot.lon) if near is not None else None,
                             real=self._real_gates(geo.icao), operator=callsign.ident[:3] if callsign.is_airline else "",
                             international=real_gates.is_international(flight.origin, flight.destination), area=area)

    def _with_taxiway_names(self, geo: AirportGeometry) -> AirportGeometry:
        """The airport with names for its taxiways where the scenery has none (Zurich's: "taxi to the apron" was all
        ATC could say), from the real taxiways (``gate_source``). Once an airport; the same geometry otherwise."""
        icao = geo.icao
        if icao in self._taxiways_named:
            return self.tracker.context_builder.airports.get(icao, geo)
        data = self._real_gates(icao)
        if data is None:
            return geo  # not fetched (yet): asked again next time
        self._taxiways_named.add(icao)
        renamed = real_gates.name_taxiways(geo.airport, data, geo.xy)
        if renamed is None:
            return geo
        named = AirportGeometry(renamed)
        named.hold_taxiways = geo.hold_taxiways
        self.tracker.context_builder.airports[icao] = named
        logging.getLogger(__name__).info("Taxiway names for %s from OpenStreetMap: %d paths named", icao,
                                         sum(1 for p in renamed.taxi_paths if p.name))
        return named

    def _real_gates(self, icao: str | None) -> "real_gates.GateData | None":
        """The airport's real gates (``gate_source``: the app's OpenStreetMap cache), or None: the scenery's names."""
        if not icao or self.gate_source is None:
            return None
        try:
            return self.gate_source(icao)
        except Exception:  # noqa: BLE001 - a broken cache never stops ATC
            logging.getLogger(__name__).exception("real gates for %s", icao)
            return None

    def _handoff(self, t: float, instruction_id: str, from_facility: Facility, to_facility: Facility, *, delay: bool = False) -> None:
        self._schedule(t, instruction_id, {"station": to_facility.station, "frequency": to_facility.mhz}, from_facility,
                       delay=delay, handoff_to=to_facility)

    def _approach_for(self, runway: str, *, has_ils: bool, requested: str | None = None) -> Approach:
        """What to expect for a runway: what the destination publishes and has working (its ATIS's notices), what
        the weather allows, and what this aircraft can fly (``[flight] approach`` forces one). Without a request,
        the one the destination's ATIS advertises for that runway: ATIS and ATC say the same thing."""
        st = self.state
        dest = st.flight.destination
        geo = self.geometry(dest)
        info = self.current_atis(dest)
        airline = self._callsign().is_airline
        own = st.aircraft
        # In cloud counts near the destination and low, not up in the cruise over somebody else's weather.
        low = own is not None and geo is not None and geo.distance_nm(own.lat, own.lon) <= 30 \
            and own.alt_indicated_ft - geo.airport.elev_ft <= 5000
        in_cloud = bool(own.in_cloud and low) if own is not None else False
        advertised = info.approach_for(runway) if info is not None else None
        if requested is None and self.cfg.approach == "auto" and advertised is not None and (
                (advertised.kind == "VISUAL" and not in_cloud) or advertised.circling or advertised.kind in {
                    o.approach.kind for o in approach_options(geo.airport if geo is not None else None, runway,
                                                              Aircraft(st.flight.aircraft_type, airline), info.outages)}):
            # The one the ATIS advertises, if this aircraft can fly it (an RNP one isn't for a Cessna).
            return self._from_the_star(advertised, info.outages)
        weather = self.weather.surface(dest or "", self.tracker.context_builder.airports)
        chosen = choose_approach(
            geo.airport if geo is not None else None, runway, has_ils=has_ils,
            visibility_sm=weather.visibility_sm if weather is not None else None,
            in_cloud=in_cloud,
            ceiling_ft=weather.ceiling_ft if weather is not None else None,
            aircraft_type=st.flight.aircraft_type, airline=airline, requested=requested,
            override=self.cfg.approach, visual_first=not regions.region_for(dest).icao,
            precip=weather.precip if weather is not None else "",
            outages=info.outages if info is not None else Outages(),
            wind_kt=weather.wind.speed_kt if weather is not None else 0.0,
            gust_kt=weather.gust_kt if weather is not None else None,
        )
        if chosen.kind == "VISUAL" and not chosen.charted and requested is None and airline:
            # A named visual to that runway (the River Visual), where the weather's good enough for its landmarks.
            named = charted_visuals.choose(dest, chosen.runway, self._callsign().ident,
                                           ceiling_ft=weather.ceiling_ft if weather is not None else None,
                                           visibility_sm=weather.visibility_sm if weather is not None else None, in_cloud=in_cloud)
            chosen = named or chosen
        return self._from_the_star(chosen, info.outages if info is not None else Outages())

    def _from_the_star(self, approach: Approach, outages: Outages) -> Approach:
        """Of several approaches of one kind to a runway, the one the filed arrival leads onto: Albuquerque's COLTR4 ends
        at TACOH for runway 26, where the RNAV Z starts, and the flight was given the RNAV Y, on the other side."""
        if not approach.suffix or approach.circling:
            return approach
        dest = self.state.flight.destination or ""
        end = procedures.star_end(self._star_legs.get((self.cfg.star or "").upper(), ()), approach.runway)
        geo = self.geometry(dest)
        if not end or geo is None:
            return approach
        airline = self._callsign().is_airline
        starting = {r.suffix.upper() for r in self._approach_routes.get(dest.upper(), ())
                    if r.runway.upper() == approach.runway.upper() and r.kind in APPROACH_ROUTE_KINDS.get(approach.kind, ())
                    and any(tr and tr[0].ident.upper() == end for tr in r.transitions)}
        if not starting or approach.suffix.upper() in starting:
            return approach
        for option in every_approach(geo.airport, approach.runway, Aircraft(self.state.flight.aircraft_type, airline), outages):
            if option.approach.kind == approach.kind and option.approach.suffix.upper() in starting:
                return option.approach
        return approach

    def approaches_at(self, icao: str | None, runway: str) -> tuple[str, ...]:
        """What the airport publishes for a runway (the app and tests show this)."""
        geo = self.geometry(icao)
        return published(geo.airport, runway) if geo is not None else ()

    def _arrival_plan(self, own: OwnshipState) -> dict[str, Any] | None:
        geo = self.geometry(self.state.flight.destination)
        if geo is None:
            return None
        # Once an arrival runway is assigned, stick with it; later wind samples shouldn't flip the plan.
        assigned = self.state.assignments.arrival_runway
        end = geo.end(assigned) if assigned else self._runway_end(self.state.flight.destination, own)
        if end is None:
            return None
        elev = geo.airport.elev_ft
        cruise = self.state.flight.cruise_ft or 10000
        given = Approach.parse(str(self.state.assignments.approach or ""))
        # The approach to expect, once given, is the one flown (unless the pilot asks for another): the weather
        # getting known on the way in doesn't turn "expect the ILS" into a visual nobody mentioned.
        if given is not None and given.kind != "VISUAL" and given.runway != end.ident and assigned == end.ident:
            given = circle_to(geo.airport, given, end.ident)  # "VOR RWY 16" given, landing on 34: the circle
        kept = given if given is not None and given.landing_runway == end.ident else None
        approach = self._approach_kind or kept or self._approach_for(end.ident, has_ils=end.has_ils)
        return {
            "approach": approach,
            "final": approach.runway or approach.landing_runway,  # the final the vectors lead onto
            "arrival_alt": int(min(cruise, max(3000, math.ceil((elev + 2500) / 1000) * 1000))),
            # Where centre takes an arrival down to before approach has it: about 10,000 ft above the field for a
            # jet up in the flight levels (Seattle: 11,000), the arrival altitude on a short, low flight.
            "center_alt": int(max(3000, math.ceil((elev + 10000) / 1000) * 1000)) if cruise >= 18000
            else int(min(cruise, max(3000, math.ceil((elev + 2500) / 1000) * 1000))),
            "approach_alt": round_altitude(elev + 2000),
        } | self._terrain_plan(geo, cruise)

    def _terrain_plan(self, geo: AirportGeometry, cruise: int) -> dict[str, int]:
        """The arrival's altitudes kept above the ground around the airport: the minimum sector altitude (25 miles)
        for where centre takes it down to and approach takes it on, rounded up to the thousand."""
        msa = self.terrain.msa_ft(geo.airport.lat, geo.airport.lon) if self.terrain else None
        if msa is None:
            return {}
        floor = int(math.ceil(msa / 1000.0)) * 1000
        elev = geo.airport.elev_ft
        out = {"msa": msa}
        center = int(max(3000, math.ceil((elev + 10000) / 1000) * 1000)) if cruise >= 18000 else \
            int(min(cruise, max(3000, math.ceil((elev + 2500) / 1000) * 1000)))
        arrival = int(min(cruise, max(3000, math.ceil((elev + 2500) / 1000) * 1000)))
        if floor > arrival:
            out["arrival_alt"] = min(max(floor, arrival), max(cruise, floor))
        if floor > center:
            out["center_alt"] = min(max(floor, center), max(cruise, floor))
        return out

    # --- scheduling & issuing ------------------------------------------------------------------------------

    def _schedule(
        self,
        t: float,
        instruction_id: str,
        slots: dict[str, Any],
        facility: Facility,
        *,
        delay: bool = True,
        clearance: str | None = None,
        handoff_to: Facility | None = None,
        expects_readback: bool = True,
        on_issue: Callable[[], None] | None = None,
        note: Phrase | None = None,
        worded_by: str = "template",
        lead: Phrase | None = None,
        after_s: float = 0.0,
    ) -> None:
        if handoff_to is not None and self.cfg.online_network and "frequency" in slots \
                and (online := self._online_for(handoff_to)) is not None:
            # The next airspace is the network's: "contact Milano Radar 126.750", where they are. The controller says
            # only where to go; the copilot says it's VATSIM's (an "online" alert, once a controller).
            handoff_to = Facility(handoff_to.controller, handoff_to.station, online.frequency_mhz, handoff_to.airport)
            slots = {**slots, "frequency": online.frequency_mhz}
            net = online_atc.network_name(self.cfg.online_network)
            if self._online_tell(online_atc.frequency_text(online.frequency_mhz), t):
                self._online_after_readback[instruction_id] = (
                    online.callsign, f"{net} connection for this airspace: {online.callsign}, set "
                                     f"{online_atc.frequency_text(online.frequency_mhz)} on COM1")
        note = self._with_altimeter(instruction_id, slots, facility, note)
        due = t + after_s + (self._random().uniform(*self.cfg.response_delay_s) if delay else 0.0)
        if self._scheduled:
            # Replies decided together go out in the order they were decided: "equipment standing by" to the
            # problem the pilot reported, then the answer to the rest of the call, never the other way round.
            due = max(due, max(item.due for item in self._scheduled))
        self._scheduled.append(_Scheduled(due, instruction_id, slots, facility, clearance, handoff_to, expects_readback, on_issue,
                                          note, self._answering, worded_by, lead=lead))

    def _online_for(self, facility: Facility) -> OnlineController | None:
        """The online controller working the airspace of LocalTC's ``facility`` (top-down), or None: LocalTC's."""
        own = self.state.aircraft
        needed = {"clearance": "DEL", "ground": "GND", "tower": "TWR", "departure": "APP", "approach": "APP",
                  "center": "CTR"}.get(facility.controller)
        if needed is None or not self.online:
            return None
        released = set(self._online_released)
        geo = self.geometry(facility.airport) if facility.airport else None
        if needed == "CTR" or geo is None:
            if own is None:
                return None
            where = online_atc.point(own.lat, own.lon, ground=False, alt_ft=max(own.alt_indicated_ft, 10000.0),
                                     agl_ft=max(own.alt_agl_ft, 10000.0))
        else:
            a = geo.airport
            ground = needed in ("DEL", "GND", "TWR")
            where = online_atc.point(a.lat, a.lon, ground=ground, alt_ft=a.elev_ft + (0 if ground else 6000),
                                     agl_ft=0.0 if ground else 6000.0)
        found = online_atc.pick(self.online, where, needed)
        return None if found is not None and online_atc.airspace_of(found) in released else found

    def _transmitting(self, t: float) -> bool:
        """True while the pilot holds push-to-talk.

        The COM TRANSMIT simvar means "this radio is selected to transmit on", which is true for the
        whole flight, so it says nothing about whether the mic is keyed.
        """
        if self._stt_since is not None:
            if t - self._stt_since <= STT_WAIT_S:
                return True
            self._stt_since = None  # the transcript never came; don't wait forever
        if self._ptt_since is None:
            return False
        if t - self._ptt_since > PTT_TIMEOUT_S:  # a missed release must not mute ATC forever
            self._ptt_since = None
            return False
        return True

    def _speech_s(self, text: str) -> float:
        return 0.5 + len(text) * self.cfg.speech_s_per_char if self.cfg.speech_s_per_char > 0 else 0.0

    def _flush(self, t: float) -> list[BusEvent]:
        if self._transmitting(t) or t < self._radio_busy_until:
            return []  # never step on the pilot, or on ourselves
        out: list[BusEvent] = []
        paused = self.tracker.paused
        own = self.state.aircraft
        due = [s for s in self._scheduled if s.due <= t and (s.reply or not paused)]
        for item in due:
            item.held = item.held or self._waits_for_checkin(item, t)
        due = [s for s in due if not (s.held and self._waits_for_checkin(s, t))]
        # What was held for the check-in goes after the answer to it: "radar contact", then the SIGMET.
        due.sort(key=lambda s: (s.held, s.due))
        for item in list(due):
            if (heard := self._reach(item.facility, own)) is not None and not heard.in_range:
                due.remove(item)  # the pilot wouldn't hear it: not said (anything still due is said when it's in range)
                self._scheduled.remove(item)
        for item in due:
            self._scheduled.remove(item)
            try:
                out.append(self._issue(item, t))
            except Exception:  # (one call that can't be said never loses the ones with it, nor the rest of the moment)
                logging.getLogger(__name__).exception("ATC couldn't say %s", item.instruction_id)
        return out

    def _issue(self, item: _Scheduled, t: float) -> AtcTransmission:
        st = self.state
        facility = item.facility
        callsign = self._callsign()
        if facility.controller in st.comms.contacted and not callsign.is_airline:
            callsign = callsign.short
        slots = {**item.slots, "callsign": callsign}
        if self.library.language:  # the engine's own English in the message, in the language ATC speaks
            slots = {k: self._own_words(v) for k, v in slots.items()}
            item.note, item.lead = self._own_words(item.note), self._own_words(item.lead)

        def choose(n: int) -> int:
            said = self._said_count.get(item.instruction_id, 0)
            self._said_count[item.instruction_id] = said + 1
            habit = personality.wording(facility.station, item.instruction_id, n, seed=self.cfg.seed or 0, count=said)
            if item.repeat and n > 1:
                habit = (self._variant.get(item.instruction_id, habit) + 1) % n  # asked again: another way of saying it
            self._variant[item.instruction_id] = habit
            return habit

        if item.repeat and item.worded is None and item.lead is None:
            item.lead = self.library.say("i_say_again")  # as a controller repeats, and in other words where it can
        rendered = self.library.render(item.instruction_id, slots, controller=facility.controller, choose=choose)
        if item.worded is not None:
            # The model's words for it (checked to say the same). What's read back is still the template's.
            rendered = replace(rendered, text=f"{speech.callsign_display(callsign)}, {item.worded.display}.",
                               spoken=f"{speech.callsign(callsign)}, {item.worded.spoken}.")
        if item.note is not None and not _says_already(rendered.text, item.note.display):
            # (Not what it says already: "can we get a runway 27R ILS?" had "expect ILS runway 27R approach" twice,
            # the request's reply and the answer to it riding along)
            rendered = replace(rendered, text=f"{rendered.text.rstrip('.')}, {item.note.display}.",
                               spoken=f"{rendered.spoken.rstrip('.')}, {item.note.spoken}.")
        if item.lead is not None:
            head, spoken_head = speech.callsign_display(callsign) + ", ", speech.callsign(callsign) + ", "
            if rendered.text.startswith(head) and rendered.spoken.startswith(spoken_head):
                rendered = replace(rendered, text=head + item.lead.display + ", " + rendered.text[len(head):],
                                   spoken=spoken_head + item.lead.spoken + ", " + rendered.spoken[len(spoken_head):])
        if not self.library.language:  # (a controller's own English: their greetings, acknowledgements, sign-offs)
            rendered = self._personalize(rendered, item, facility, callsign)
        if self.cfg.humanize and not self.library.language:  # an "uh" now and then, in the voice only (never urgent)
            who = self._controller(facility) if self.cfg.personalities else \
                personality.profile(facility.station, icao=self.region.icao)
            rendered = replace(rendered, spoken=disfluency.atc(
                rendered.spoken, who.kind, busy=self._workload(facility, t) == "busy", key=f"{t:.1f}",
                instruction_id=item.instruction_id))
        self._said_on.append((t, facility.station))
        st.comms.contacted.add(facility.controller)
        self._radio_busy_until = t + self._speech_s(rendered.spoken)
        st.comms.last_atc_t = max(t, self._radio_busy_until)
        st.comms.last_atc_id = item.instruction_id
        st.exchanges.append(Exchange(t, "atc", facility.controller, rendered.text))
        issued = IssuedInstruction(item.instruction_id, slots, facility, t, rendered.text)
        st.issued[item.instruction_id] = issued
        if item.note is not None and self._altimeter_word in item.note.display:
            self._altimeters_told[facility.station] = item.note.display  # (said: one withdrawn before it was isn't)
        if item.instruction_id == "common.direct_withdrawn":
            self._direct_from = None
        elif item.instruction_id in (*DIRECTS, "departure.radar_contact_direct", "departure.radar_contact_only_direct") \
                and slots.get("fix") and (own := st.aircraft) is not None:
            self._direct_from = (str(slots["fix"]).upper(), own.lat, own.lon)  # (its line: ``_off_route_nm``)
        if item.expects_readback and item.instruction_id not in ("common.say_again", "common.roger", "common.readback_correct"):
            st.last_issued = issued
        if rendered.expected:
            self._expected[item.instruction_id] = dict(rendered.expected)
        if item.expects_readback and (rendered.required or rendered.optional):
            st.pending = PendingReadback(
                item.instruction_id, facility.controller, rendered.expected, rendered.required, rendered.optional, issued_t=t
            )
        if item.clearance:
            st.clearances[item.clearance] = Clearance(
                kind=item.clearance, instruction_id=item.instruction_id, controller=facility.controller, issued_t=t,
                readback="pending" if rendered.required else "none",
            )
        if item.handoff_to is not None:
            st.comms.expected = item.handoff_to
            self._last_handoff = (t, facility, item.handoff_to)
        elif item.clearance is not None and self._last_handoff is not None and self._last_handoff[1] == facility \
                and st.comms.expected == self._last_handoff[2]:
            # The controller who sent the flight on gave it a clearance after all (ground's taxi, after a "contact
            # tower" too soon): it's still theirs. Otherwise every call after it got "contact tower" again.
            st.comms.expected, self._last_handoff = None, None
        if self._via_floor is not None and "altitude" in item.slots and "via" not in item.instruction_id \
                and re.search(r"(?:descend|climb|maintain)", item.instruction_id):
            # An altitude given outright ends the "descend via" (its restrictions no longer the flight's): approach's
            # "descend and maintain 7,000", the arrival's own bottom, had the copilot calling the arrival's restrictions
            # missed, one after another, on the way down to it.
            self._via_floor = None
        if isinstance(approach := item.slots.get("approach"), Approach) and item.instruction_id not in APPROACH_UNSAID:
            self._approach_said.add(approach.display)
        if item.on_issue is not None:
            item.on_issue()
        return AtcTransmission(
            t=t, station=facility.station, frequency_mhz=facility.mhz, text=_stops(rendered.text),
            controller=facility.controller, instruction_id=item.instruction_id, spoken=_stops(rendered.spoken),
            worded_by="model" if item.worded_by == "model" else "template",
            manner=self._manner(facility), locale=self._spoken_locale(facility), language=self.library.language,
        )

    def _own_words(self, value: Any) -> Any:
        """A message the engine put together in English ("traffic, 2 o'clock, 5 miles, opposite direction"), in the
        language ATC speaks (``tongues.messages``); anything else as it is."""
        if not isinstance(value, Phrase) or not self.library.language or not value.display:
            return value
        own = messages.reworded(value.display, self.library.language)
        return value if own == value.display else Phrase(own, own)

    def _spoken_locale(self, facility: Facility) -> str:
        """The controller's voice: their region's, or in another language one of its own where the region doesn't speak
        it (French at JFK is a French voice; at Lyon the region's own)."""
        locale, code = self._locale(facility), self.library.language
        if code and not locale.lower().startswith(code):
            return tongues.LOCALES.get(code, locale)
        return locale

    # --- helpers ------------------------------------------------------------------------------------------------

    def _rebuild_facilities(self) -> None:
        airports = self.tracker.context_builder.airports
        facilities: list[Facility] = []
        origin, dest = self.state.flight.origin, self.state.flight.destination
        if origin and origin in airports:
            facilities += airport_facilities(airports[origin].airport, role="departure")
        if dest and dest in airports and dest != origin:
            facilities += airport_facilities(airports[dest].airport, role="arrival")
        elif dest and dest == origin and dest in airports:  # returning: the departure airport's approach controller
            facilities += [f for f in airport_facilities(airports[dest].airport, role="arrival") if f.controller == "approach"]
        ends = [airports[icao].airport for icao in (origin, dest) if icao and icao in airports]
        facilities.append(self._sector or self._first_center(ends))
        self.facilities = facilities
        for f in facilities:
            if f.controller in ("center", "departure", "approach"):
                self._radar_seen.setdefault(f.station, f)

    def _waits_for_checkin(self, item: _Scheduled, t: float) -> bool:
        """A radar controller's call of its own to a flight that has just tuned it and said nothing yet: held for its
        check-in (San Juan Departure's SIGMET came four seconds after the pilot tuned it, before a word from them: "how
        is it ever possible for departure to contact me before knowing that I'm on frequency"). Answers, and the calls
        that can't wait (terrain, an emergency, a go-around), go out at once; after MISSED_CHECKIN_S, everything."""
        tuned = self.state.comms.tuned
        return not item.reply and tuned is not None and item.facility.station == tuned.station \
            and item.facility.controller in ("departure", "center", "approach") \
            and not item.instruction_id.startswith(CHECKIN_EXEMPT) and not self._heard_here(t) \
            and not (self.state.aircraft is not None and self.state.aircraft.on_ground)

    def _heard_here(self, t: float) -> bool:
        """The pilot has spoken on the frequency tuned since tuning it, or has been quiet there long enough that the
        controller calls first (MISSED_CHECKIN_S)."""
        comms = self.state.comms
        spoke = comms.last_pilot_t if comms.last_pilot_t is not None else -math.inf
        if t - self._tuned_since >= MISSED_CHECKIN_S:
            return True
        if spoke < self._tuned_since:
            return False
        # Spoken: the answer to it first ("radar contact", then the SIGMET: the model took nine seconds over its
        # answer and the SIGMET went out before it). Not answered within ANSWER_FIRST_S, the call goes anyway.
        working = getattr(self, "_deferred", None) is not None or any(s.reply for s in self._scheduled)
        return not working or t - spoke >= ANSWER_FIRST_S

    def _staffed(self, icao: str | None, *controllers: str) -> bool:
        """``icao`` has one of ``controllers`` (its frequencies in the sim): a towered field, not one whose pilots
        announce themselves on the CTAF."""
        return bool(icao) and any(f.airport == icao and f.controller in controllers for f in self.facilities)

    def _first_center(self, ends: list) -> Facility:
        """The centre that takes the flight from departure: the one whose airspace the departure airport is
        in. San Diego is Los Angeles Center, whatever [atc] center_name says; that is only for a flight from
        somewhere the airspace data doesn't cover."""
        home = ends[0] if ends else None
        area = self.airspace.center_at(home.lat, home.lon) if home is not None else None
        if area is None and home is not None and home.icao == self.state.flight.origin:
            # Not the destination's centre: Manchester publishes Scottish Control, and a flight out of Faro was sent
            # there off its departure.
            return sector_center(home, tuple(f.mhz for f in self.facilities))
        if area is None:
            return center_facility(ends, self.cfg.center_name, self.cfg.center_mhz)
        return area_center(area.name, ends, self.cfg.center_mhz)

    def current_center(self) -> Facility:
        """The enroute centre working the flight now, or the one it will be handed to first."""
        return self._center()

    def _center(self) -> Facility:
        if self._sector is not None:
            return self._sector
        return next(f for f in self.facilities if f.controller == "center") if self.facilities else center_facility(
            [], self.cfg.center_name, self.cfg.center_mhz
        )

    def _quiet_crossings(self, geo: AirportGeometry, crossings, nodes) -> tuple[Phrase | None, list[str]]:
        """The runways a taxi route crosses with nobody using them, cleared across in the taxi clearance itself ("cross
        runway 34"), up to the first that's in use: (the words, the ones left to hold short of). Zurich at three in the
        morning had the pilot stop at 16/34 and ask ("if the runway is dead usually ground will just tell you to cross")."""
        said: Phrase | None = None
        left = list(crossings)
        while left and self._runway_quiet(geo, left[0]):
            runway = left.pop(0)
            self._crossed.add(runway)
            self._crossing = self._crossing or runway
            words = self.library.say("cross_note", runway=self._crossing_side(geo, runway, nodes))
            said = words if said is None else said + words
        return said, left

    def _runway_use_now(self, geo: AirportGeometry, runway: str) -> tuple[int, bool]:
        """(how many are using a runway now: on it, waiting at it, or on its final; whether the ATIS has it in use)."""
        strip = next((r for r in geo.runways if r.name == runway), None)
        if strip is None:
            return 0, False
        in_use = False
        for side in ("departure", "arrival"):
            info = self.current_atis(geo.icao, side)
            if info is not None and info.operations is not None:
                idents = {*info.operations.landing, *info.operations.departing}
                in_use = in_use or any(e.ident in idents for e in strip.ends)
        st = self.state.assignments
        in_use = in_use or any(e.ident in (st.departure_runway, st.arrival_runway) for e in strip.ends)
        using = 0
        for target in self._traffic.values():
            if target.on_ground:
                xy = geo.xy(target.lat, target.lon)
                using += strip.contains(xy) or (target.gs_kt < WAITING_KT and any(
                    h.runway.name == runway and math.dist(h.xy, xy) < RUNWAY_WAITING_M for h in geo.hold_shorts))
                continue
            if target.alt_ft - geo.airport.elev_ft > 4000 or self._climbing(target):
                continue
            final = geo.final_approach(target.lat, target.lon, target.hdg_true, max_distance_nm=RUNWAY_FINAL_NM)
            using += final is not None and final.end.runway.name == runway
        return using, in_use

    def _towers_to_cross(self, geo: AirportGeometry, runway: str) -> bool:
        using, in_use = self._runway_use_now(geo, runway)
        return using >= (RUNWAY_IN_USE if in_use else RUNWAY_BUSY)

    def _runway_quiet(self, geo: AirportGeometry, runway: str) -> bool:
        using, in_use = self._runway_use_now(geo, runway)
        return not using and not in_use

    @staticmethod
    def _crossing_side(geo: AirportGeometry, runway: str, nodes) -> str:
        """The name a runway to cross goes by where the route reaches it: the end its holding point is nearest
        ("hold short runway 01L" on the 01L side; "19R" there confused the pilot). The first end without it."""
        on_route = {n[1] for n in nodes if n[0] == "point"}
        hold = next((h for h in geo.hold_shorts if h.runway.name == runway and h.point.index in on_route), None)
        return hold.end.ident if hold is not None else runway.split("/")[0]

    def _crossing_due(self, own: OwnshipState) -> str | None:
        """A runway the taxi route goes across, with the aircraft nearly at it.

        Being routed over a runway and never cleared across it leaves the pilot either stopping for a
        clearance that never comes or being blamed for crossing. The clearance comes as they reach it.
        """
        if not self._crossings or not ({"taxi", "taxi_in"} & set(self.state.clearances)):
            return None
        near = self._crossing_near(own)
        if near is None:
            return None
        runway, metres = near
        # Closing on it, not taxiing away from it: just off the runway landed on, the same runway further along the
        # way in is to be crossed later (Heathrow's 09R, cleared across at the 27L exit, three minutes early).
        seen = self._crossing_seen.get(runway)
        now = (own.t, metres)
        if seen is None or now[0] - seen[0] > CROSSING_TREND_S * 4:
            self._crossing_seen[runway] = now
            return None
        if now[0] - seen[0] < CROSSING_TREND_S:
            return None
        self._crossing_seen[runway] = now
        # Stopped there, for it. (At its hold line the phase is RUNWAY_HOLD: Pueblo's 35 was never crossed, the pilot
        # waiting five minutes and then turning back.)
        waiting = own.gs_kt < 1.0 and self.state.phase is not None and P(self.state.phase) in (P.TAXI_OUT, P.RUNWAY_HOLD)
        return runway if waiting or seen[1] - now[1] >= CROSSING_CLOSING_M else None

    def _crossing_near(self, own: OwnshipState) -> tuple[str, float] | None:
        """The runway on the taxi route the aircraft has come to, and how far off: by its hold line, or where the airport
        has none there, by the runway itself. Miami's data has next to none: nothing ever came up, so no clearance across
        and never "contact tower"."""
        ctx = self.tracker.context
        todo = [r for r in self._crossings if r not in self._crossed]
        if ctx.hold_short is not None and ctx.hold_short_distance_m is not None \
                and ctx.hold_short_distance_m <= CROSSING_CLEARANCE_M and ctx.hold_short.runway.name in todo:
            return ctx.hold_short.runway.name, ctx.hold_short_distance_m
        if ctx.airport is None or ctx.on_runway:
            return None
        xy = ctx.airport.xy(own.lat, own.lon)
        # (Where there is a hold line of its own coming up, that's the place: the clearance doesn't come 100 m early.)
        lined = {h.runway.name for h in ctx.airport.hold_shorts if math.dist(h.xy, xy) <= CROSSING_LINE_NEAR_M}
        best = min(((r.distance_to(xy), r.name) for r in ctx.airport.runways if r.name in todo and r.name not in lined), default=None)
        return (best[1], best[0]) if best is not None and best[0] <= CROSSING_STRIP_M else None

    def _climb_step(self, facility: Facility, own: OwnshipState | None, cruise: int) -> int:
        """The next altitude of the climb. Departure's is the top of its airspace; a centre's is its usual step
        (each has its own, FL230 to FL280) when the cruise is well above it, else the cruise itself."""
        if facility.controller == "departure":
            top = min(cruise, DEPARTURE_TOP_FT)
            assigned = self.state.assignments.altitude_ft or 0
            here = max(assigned, own.alt_indicated_ft if own is not None else 0.0)
            pick = zlib.crc32(f"{facility.station}{self._callsign().ident}{assigned}".encode()) % len(DEPARTURE_STEPS_FT)
            step = int(math.ceil((here + DEPARTURE_STEPS_FT[pick]) / 1000.0)) * 1000
            return top if top - step < 4000 else step  # the last bit of the way in one go
        step = CENTER_STEPS[zlib.crc32(facility.station.encode()) % len(CENTER_STEPS)]
        here = own.alt_indicated_ft if own is not None else 0.0
        assigned = self.state.assignments.altitude_ft or 0
        if cruise - step >= CENTER_STEP_GAP_FT and step > max(here, assigned) + 2000:
            return step
        return cruise

    def _climb_due(self, own: OwnshipState) -> int | None:
        """Reaching the step a centre gave (or level at it for a while): the next one, up to the cruise."""
        st = self.state
        tuned = st.comms.tuned
        cruise = st.assignments.cruise_ft or st.flight.cruise_ft
        assigned = st.assignments.altitude_ft
        if tuned is None or tuned.controller not in ("center", "departure") or not cruise or assigned is None \
                or assigned >= cruise or (tuned.controller == "departure" and assigned >= min(cruise, DEPARTURE_TOP_FT)):
            return None
        if tuned.station not in self._checked_in:
            return None  # not heard from yet: Miami Departure gave a climb the second the pilot tuned in, unannounced
        if tuned.controller == "departure":
            if "descend" in st.flags or "emergency" in st.flags or own.vs_fpm < 300:
                return None  # only a flight on its way up gets the next step
            if own.alt_agl_ft >= DEPARTURE_ENDS_FT - 3000:
                return None  # nearly out of departure's airspace: the centre gives the next one
            if own.alt_indicated_ft < assigned - DEPARTURE_REACHING_FT or self.state.pending is not None:
                return None
            step = self._climb_step(tuned, own, cruise)  # a departure keeps a climb going: no levelling off first
            return step if step > assigned else None
        if "descend" in st.flags or "emergency" in st.flags or own.alt_indicated_ft < assigned - CLIMB_REACHING_FT:
            self._reaching_t = None
            return None
        if self._reaching_t is None:
            self._reaching_t = own.t
        wait = CLIMB_WAIT_S[0] + (zlib.crc32(tuned.station.encode()) % 100) / 100 * (CLIMB_WAIT_S[1] - CLIMB_WAIT_S[0])
        if own.t - self._reaching_t < wait:
            return None
        step = self._climb_step(tuned, own, cruise)
        return step if step > assigned else None

    def _leaving_departure(self, own: OwnshipState, phase: FlightPhase) -> bool:
        """Departure has finished with the flight and centre takes it.

        Waiting for the cruise means a jet climbing to FL350 spends twenty minutes on a terminal
        frequency it left behind long ago. A departure controller's airspace ends within a few tens of
        miles of the field and a few thousand feet, whichever the flight reaches first.
        """
        if phase not in (P.DEPARTURE, P.CRUISE):
            return False
        tuned = self.state.comms.tuned
        if tuned is not None and tuned.station not in self._checked_in:
            return False  # not heard from yet (Heathrow's departure sent one on before its check-in, at 1,500 ft)
        above = own.alt_agl_ft >= DEPARTURE_ENDS_FT
        area = self.terminal_area(self.state.flight.origin, "departure")
        if area is not None:  # the real outline: departure works the flight until it leaves it (out of its floor
            # low down isn't out of it: under it, still on the way up into it)
            origin = self.geometry(self.state.flight.origin)
            near = origin is not None and origin.distance_nm(own.lat, own.lon) < DEPARTURE_LOW_NM
            away = not self._in_area(area, own) and (own.alt_agl_ft >= DEPARTURE_LOW_FT or not near)
        else:
            origin = self.geometry(self.state.flight.origin)
            away = origin is not None and origin.distance_nm(own.lat, own.lon) >= DEPARTURE_ENDS_NM
        if phase is P.CRUISE and area is None:
            return own.t - self.state.phase_since_t >= 30  # level, with nothing to say where departure ends
        # Climbing to departure's top altitude with more to come: over to centre before the level-off, so the
        # climb goes on without a stop at 17,000 waiting for the handoff.
        assigned = self.state.assignments.altitude_ft
        cruise = self.state.assignments.cruise_ft or self.state.flight.cruise_ft
        near_top = assigned is not None and cruise is not None and cruise > assigned + 1000 \
            and assigned >= min(cruise, DEPARTURE_TOP_FT) and own.alt_indicated_ft >= assigned - 2500 and own.vs_fpm > 300
        # High enough that departure leaves the next step to the centre (``_climb_due``), with more climb to come:
        # over to the centre now. A flight given 15,000 sat level there for four minutes, departure waiting for it
        # to reach 15,000 above the ground and the centre for the handoff.
        given_up = assigned is not None and cruise is not None and cruise > assigned + 1000 \
            and own.alt_agl_ft >= DEPARTURE_ENDS_FT - 3000 and own.alt_indicated_ft >= assigned - 2500
        return above or away or near_top or given_up

    def terminal_area(self, icao: str | None, role: str) -> Area | None:
        """The approach (or departure) area working ``icao``, if the airspace data has one around it."""
        geo = self.geometry(icao)
        if geo is None:
            return None
        key = f"{role}:{icao}"
        if key not in self._area_cache:
            area = self.airspace.approach_for(geo.icao, geo.airport.lat, geo.airport.lon, role=role)
            # An area named for the airport but drawn somewhere else would hand the flight off on the ground.
            self._area_cache[key] = (0.0, area if area is not None and area.contains(geo.airport.lat, geo.airport.lon)
                                     else None)
        return self._area_cache[key][1]

    def _in_area(self, area: Area, own: OwnshipState) -> bool:
        key = f"in:{area.id}"
        cached = self._area_cache.get(key)
        if cached is None or own.t - cached[0] >= AREA_RECHECK_S or own.t < cached[0]:
            self._area_cache[key] = (own.t, area.contains(own.lat, own.lon))
        return self._area_cache[key][1]

    def center_area(self, own: OwnshipState) -> Area | None:
        """The enroute centre whose airspace the aircraft is in."""
        cached = self._area_cache.get("center")
        if cached is None or own.t - cached[0] >= AREA_RECHECK_S or own.t < cached[0]:
            self._area_cache["center"] = (own.t, self.airspace.center_at(own.lat, own.lon))
        return self._area_cache["center"][1]

    def _destination_approach(self) -> Facility | None:
        """The destination's approach controller; None where it has none (the centre works the approach then)."""
        approach = self.facility("approach")
        if approach is None or approach.airport not in (None, self.state.flight.destination):
            return None  # another airport's (the departure's): not the one for this arrival
        return approach

    def _center_works_approach(self, own: OwnshipState) -> bool:
        """The centre is working the arrival as approach would: the destination has no approach controller, and the
        flight is down into its area. Joplin has none: Kansas City Center gave one heading and nothing more (no turn
        onto the final, no approach clearance, no "contact tower"), then "check heading" as the pilot joined the
        final by themselves."""
        st, tuned = self.state, self.state.comms.tuned
        if tuned is None or tuned.controller != "center" or st.phase is None \
                or P(st.phase) not in (P.ARRIVAL, P.APPROACH, P.LANDING):
            return False
        return self._destination_approach() is None and "descend" in st.flags and self._arriving_in_area(own)

    def _works_ground(self, controller: str | None) -> bool:
        """Ground, or the clearance frequency doing its work where there's no ground (Boca Raton's only one: it gave the
        taxi, and never sent the flight on to tower)."""
        return controller == "ground" or (controller == "clearance" and self.facility("ground") is None)

    def _being_vectored(self, own: OwnshipState) -> bool:
        """Approach has the flight, close enough to be turned onto the final, or has cleared it for the approach: the
        headings are approach's now, and the route ahead isn't where it's going."""
        if "approach" in self.state.clearances:
            return True
        distance = self.tracker.context.destination_distance_nm
        return self._works_approach(own) and distance is not None and distance <= VECTOR_FROM_NM

    def _works_approach(self, own: OwnshipState | None) -> bool:
        """The tuned controller does approach's work: approach itself, or a centre standing in for one."""
        tuned = self.state.comms.tuned
        return tuned is not None and (tuned.controller == "approach"
                                      or own is not None and self._center_works_approach(own))

    def _arriving_in_area(self, own: OwnshipState) -> bool:
        """Centre hands an arrival to approach: inside the destination's approach area and down below its
        ceiling, or, where there is no area to go by, within DEPARTURE_ENDS_NM of the field."""
        area = self.terminal_area(self.state.flight.destination, "approach")
        distance = self.tracker.context.destination_distance_nm
        if area is None:
            return distance is not None and distance <= DEPARTURE_ENDS_NM
        # Down to what the centre gave it, the centre has nothing lower to give: approach takes it there. Samara Control
        # descended an arrival to its STAR's FL180 and kept it there over the field and 18 miles past, waiting for it
        # to come below FL170.
        assigned = self.state.assignments.altitude_ft
        ceiling = max(APPROACH_CEILING_FT, assigned + LEVEL_MARGIN_FT) \
            if assigned is not None and "descend" in self.state.flags else APPROACH_CEILING_FT
        if self._in_area(area, own) and own.alt_indicated_ft <= ceiling:
            return True
        # A small approach area and a fast arrival: handed over in time to get down, three miles a thousand feet
        # and room to slow and turn. Eugene's took a jet at 11,000 ft and 300 kt 30 miles out.
        geo = self.geometry(self.state.flight.destination)
        above = own.alt_indicated_ft - (geo.airport.elev_ft if geo is not None else 0.0)
        return distance is not None and own.alt_indicated_ft <= ceiling \
            and distance <= above / 1000 * 3 + HANDOFF_SPARE_NM

    def _sector_candidate(self, own: OwnshipState) -> Facility | None:
        """The enroute centre for where the aircraft is now, from the nearest airport big enough to name
        one. Over the ocean, or anywhere the sim has sent nothing sizeable, there is no candidate and the
        flight stays with the centre it is on. Never on the frequency of the centre the flight is talking to:
        Denver Center handing over to Los Angeles Center on its own 135.45 left the pilot "contacting" LA on the
        same frequency, and Denver answering."""
        if self._online_released and self._sector is not None and own is not None \
                and (area := self.center_area(own)) is not None and area.id in self._online_released:
            # Clipping again an airspace whose online controller just let the flight go (the tip of Austria, between
            # Slovenia and Italy): the centre it's with keeps it, as a controller would for a few minutes' worth.
            return None
        here = self._sector_candidate_on(own, tuple(f.mhz for f in self.facilities if f.controller != "center"))
        now = self._sector
        if here is not None and now is not None and here.station != now.station and \
                channel_khz(here.mhz) == channel_khz(now.mhz):
            here = self._sector_candidate_on(own, (*(f.mhz for f in self.facilities if f.controller != "center"), now.mhz))
        return here

    def _sector_candidate_on(self, own: OwnshipState, taken: tuple[float, ...]) -> Facility | None:
        if (area := self.center_area(own)) is not None:
            nearby = [g.airport for g in self.tracker.context_builder.airports.values()
                      if g.distance_nm(own.lat, own.lon) < SECTOR_NEAREST_NM]
            return area_center(area.name, nearby, None, taken)
        # Without airspace data: named after the biggest field in range, not the closest. Centres take
        # their name from the major airport of a region, and a small field next door shouldn't outrank
        # the international airport beside it.
        in_range = [g.airport for g in self.tracker.context_builder.airports.values()
                    if is_sector_airport(g.airport) and g.distance_nm(own.lat, own.lon) < SECTOR_NEAREST_NM]
        # (Coming in from the ocean with no FIR in the data: the destination's own centre, or Santa Maria kept the flight to the coast.)
        home = self.geometry(self.state.flight.destination) if self.state.flight.destination else None
        if home is not None and is_sector_airport(home.airport) and all(a.icao != home.airport.icao for a in in_range) \
                and home.distance_nm(own.lat, own.lon) < SECTOR_DESTINATION_NM:
            in_range.append(home.airport)
        best = max(in_range, key=lambda a: (max(r.length_m for r in a.runways), a.icao), default=None)
        if best is None:
            return None
        return sector_center(best, taken)

    def _sector_crossing(self, own: OwnshipState) -> Facility | None:
        """A new centre to be handed to, or None to stay put. Sectors are wide: a handoff needs a
        genuinely different centre and a decent stretch of flying since the last one, so that passing
        an airport doesn't set off a string of frequency changes."""
        tuned = self.state.comms.tuned
        if self._sector is None and tuned is not None and tuned.controller == "center":
            # On a centre nobody handed the flight to (the pilot went over on their own, taking another flight's
            # "contact Montreal Centre" for theirs): that centre is the sector now. Unset, no centre ever handed it
            # on again: Montreal Centre all the way to Pittsburgh.
            self._sector, self._sector_since = tuned, own.t
            self._radar_seen.setdefault(tuned.station, tuned)
        if self.center_area(own) is not None:
            # A real boundary: handed over on crossing it, once the flight is clearly across (not skimming it).
            candidate = self._sector_candidate(own)
            if candidate is None or self._sector is None or candidate.station == self._sector.station:
                self._sector_next = None
                return None
            if self._sector_next is None or self._sector_next[0] != candidate.station:
                self._sector_next = (candidate.station, own.t)
                return None
            dwell = SECTOR_DWELL_S
            left = self._sector_left
            if left is not None and left[0] == candidate.station and own.t - left[1] < SECTOR_BACK_S:
                # Back into the centre just left: a route along the boundary (Shannon, Scottish, Shannon, Scottish
                # in eight minutes). Handed back only once the flight has stayed in there a good while.
                dwell = SECTOR_BACK_DWELL_S
            return candidate if own.t - self._sector_next[1] >= dwell else None
        if own.t - self._sector_since < SECTOR_MIN_S:
            return None
        candidate = self._sector_candidate(own)
        if candidate is None or self._sector is None or candidate.station == self._sector.station:
            return None
        # Close to the destination the arrival takes over; no point changing centre first.
        destination_nm = self.tracker.context.destination_distance_nm
        if destination_nm is not None and destination_nm <= SECTOR_LAST_NM:
            home = self.geometry(self.state.flight.destination)
            theirs = home is not None and candidate.station == sector_center(home.airport).station
            if not theirs or destination_nm <= SECTOR_ARRIVAL_NM:
                return None
        return candidate

    def _facility_for(self, mhz: float | None) -> Facility | None:
        if mhz is None:
            return None
        expected, current = self.state.comms.expected, self.state.comms.tuned
        if expected is not None and expected.matches(mhz) and expected not in self.facilities:
            # The centre the pilot was just sent to, on a frequency an airport far away also uses (Gander Oceanic's
            # 120.4 is Heathrow Director's too): that centre, not the airport 1,900 miles off.
            return expected
        own = self.state.aircraft
        if current is not None and current.controller == "center" and current.matches(mhz) and current not in self.facilities \
                and own is not None and not own.on_ground:
            return current  # and still that centre until the next handoff, not the airport's when the handoff's done
        matches = [f for f in self.facilities if f.matches(mhz) and not self._out_of_reach(f)]
        if not matches:
            if expected is not None and expected.matches(mhz):
                # The frequency ATC just sent the pilot to: that controller's, even a moment before the flight is
                # in its airspace (Chicago Center, handed off from Cleveland just short of the boundary).
                return expected
            if self._last_handoff is not None and self._last_handoff[1].matches(mhz) \
                    and (self.state.pending is not None or self._t - self._last_handoff[0] <= HANDOFF_LISTENING_S):
                # Still on the old centre's frequency after its handoff (the next sector is already the flight's):
                # the old controller is still there to hear the readback, and answers it.
                return self._last_handoff[1]
            if (here := self._center_here(mhz)) is not None:
                return here
            # A radar controller the flight has had this flight, and left behind: still there to say where to go
            # (Budapest Control, called from Slovakia, said nothing at all; "contact Bratislava Radar" is its answer).
            return next((f for f in self._radar_seen.values() if f.matches(mhz) and f not in self.facilities
                         and own is not None and not own.on_ground), None)
        if len(matches) == 1:
            return matches[0]
        expected = self.state.comms.expected
        if expected is not None and expected in matches:
            handed_from = self._last_handoff[1] if self._last_handoff is not None else None
            if handed_from in matches and channel_khz(mhz) != channel_khz(expected.mhz):
                return handed_from  # a frequency both work, and not the one ATC sent the pilot to: not switched yet
            return expected
        if self._last_handoff is not None and self._last_handoff[1] in matches:
            # Two of an airport's controllers on one frequency (Malpensa's 120.9 is its clearance and a tower), and
            # one of them just sent the flight on: that one is who's still there, and says where to go ("airborne"
            # on 120.9 after "contact Milan Radar" was answered by the clearance, "out of range").
            return self._last_handoff[1]
        # Parked again after landing is at the destination: its frequencies, not the departure airport's (San Diego's
        # 123.9 was "Seattle Departure" once parked at the gate).
        arriving = self._arriving
        preferred_airport = self.state.flight.destination if arriving else self.state.flight.origin
        ranked = sorted(matches, key=lambda f: (f.airport != preferred_airport, f.controller == ("departure" if arriving else "approach"),
                                                self._shared_rank(f, own)))
        return ranked[0]

    def _shared_rank(self, facility: Facility, own: OwnshipState | None) -> int:
        """Of an airport's controllers sharing a frequency, who answers in the air: the tower (then departure, approach,
        the centre), never its clearance or ground. On the ground the airport's own order stands (0 for all)."""
        if own is None or own.on_ground:
            return 0
        order = ("tower", "departure", "approach", "center", "ground", "clearance")
        return order.index(facility.controller) if facility.controller in order else len(order)

    def _out_of_reach(self, facility: Facility) -> bool:
        """An airport's controller far out of radio range of the aircraft in the air: Atlanta Center's 133.5 over
        Georgia isn't O'Hare Tower's 133.5, 500 miles behind."""
        own = self.state.aircraft
        if own is None or own.on_ground or not facility.airport:
            return False
        airport = self.tracker.context_builder.airports.get(facility.airport)
        if airport is None:
            # Gone from the airports around (the sim streams the near ones): far behind. Pueblo Tower's 119.1 near Tulsa
            # was taken for Pueblo's, not Tulsa Approach on the same frequency, 400 miles off. (None around at all: no
            # airport data to go by.)
            return bool(self.tracker.context_builder.airports)
        reach = FAR_APPROACH_NM if facility.controller in ("approach", "departure") else FAR_LOCAL_NM
        return airport.distance_nm(own.lat, own.lon) > reach

    def _center_here(self, mhz: float) -> Facility | None:
        """The centre whose airspace the aircraft is in, if the pilot has tuned its frequency without being
        sent there: a crew changing over early, or one that knows the airspace. That centre answers, and it
        is the flight's centre from now on."""
        own = self.state.aircraft
        if own is None or own.on_ground or self.center_area(own) is None:
            return None
        here = self._sector_candidate(own)
        if here is None or not here.matches(mhz):
            return None
        self._sector, self._sector_since, self._sector_next = here, own.t, None
        self._rebuild_facilities()
        return here

    def _callsign(self) -> Callsign:
        return self.state.flight.callsign or Callsign("UNKNOWN")

    # --- the controller as a person (personality.py) ----------------------------------------------------------

    def _controller(self, facility: Facility) -> "personality.Personality":
        who = personality.profile(facility.station, facility.controller, icao=self.region.icao, shift=self.cfg.shift)
        if facility.station not in self._met:
            self._met.add(facility.station)
            logging.getLogger(__name__).info("ATC: the controller at %s is %s (%s)", facility.station, who.kind,
                                             who.traits.manner)
        return who

    def _workload(self, facility: Facility, t: float | None = None) -> str:
        """How busy this frequency is: what's been said on it in the last five minutes, and the traffic around."""
        now = t if t is not None else (self.state.aircraft.t if self.state.aircraft is not None else 0.0)
        self._said_on = [x for x in self._said_on if now - x[0] <= 300]
        said = sum(1 for _, station in self._said_on if station == facility.station)
        own = self.state.aircraft
        near = sum(1 for x in self._traffic.values()
                   if own is not None and _distance_nm(own.lat, own.lon, x.lat, x.lon) <= 15) if own is not None else 0
        return personality.workload(said, near)

    def _persona(self, facility: Facility | None) -> str:
        """The controller's manner, for the language model's wording ([atc] personalities)."""
        if facility is None or not self.cfg.personalities:
            return ""
        return self._controller(facility).describe(self._workload(facility))

    def _voice_locale(self, facility: Facility, speaker: str, ident: str) -> str:
        """The English of someone else on the frequency: a crew's their airline's (an Air France crew at JFK sounds
        French), the controller's their region's."""
        return (regions.airline_accent(ident) if speaker == "pilot" else "") or self._locale(facility)

    def _locale(self, facility: Facility) -> str:
        """The English of the controller's region, for the voice: its airport's, or for a centre the FIR the aircraft
        is in."""
        code = facility.airport
        own = self.state.aircraft
        if code is None and own is not None and (area := self.center_area(own)) is not None:
            code = area.id
        return regions.accent(code or self.state.flight.origin or self.state.flight.destination)

    def _manner(self, facility: Facility) -> str:
        """For the voice: the role, the controller's kind and a busy frequency ("tower:hurried:busy")."""
        if not self.cfg.personalities:
            return facility.controller
        busy = self._workload(facility) == "busy"
        return self._controller(facility).manner + (":busy" if busy else "")

    def _personalize(self, rendered: Any, item: _Scheduled, facility: Facility, callsign: Callsign) -> Any:
        """The controller's own way of saying it (personality.py): a greeting on its first real call to the flight, a
        sign-off on a handoff, their acknowledgement and "say again", a correction firmer for the same mistake again.
        Only around the instruction: the words that are read back never change."""
        who = self._controller(facility) if self.cfg.personalities else personality.profile(facility.station, icao=self.region.icao)
        traits = who.traits
        rng = self._voice_rng
        iid = item.instruction_id
        own = self.state.aircraft
        busy = self.cfg.personalities and self._workload(facility) == "busy"
        shown_cs, said_cs = speech.callsign_display(callsign), speech.callsign(callsign)

        def both(fn, *args) -> Any:
            return replace(rendered, text=fn(rendered.text, shown_cs, *args), spoken=fn(rendered.spoken, said_cs, *args))

        if self.cfg.personalities:
            mine = self._persona_rng
            if iid == "common.roger" and item.worded_by != "model":
                ack = traits.acks[0] if busy else who.ack if mine.random() > 0.2 else mine.choice(traits.acks)
                return both(personality.acknowledge, ack)
            if iid == "common.say_again":
                return both(personality.say_again, traits.say_again[0] if busy else mine.choice(traits.say_again))
            if iid in ("common.negative", "common.read_back"):
                pending = self.state.pending
                tries = pending.attempts if pending is not None else 0
                if traits.correction == "firm" or tries >= traits.patience:
                    if tries >= 1:
                        return both(personality.firmer)
                elif traits.correction == "gentle" and tries == 0 and iid == "common.negative" and not busy:
                    return both(personality.gentler)
                return rendered
        if item.handoff_to is not None:
            self._greeted.add(facility.station)
            if self.cfg.personalities and (short := personality.short_station(facility.station, item.handoff_to.station,
                                                                              icao=who.icao)) != item.handoff_to.station:
                # "contact Rhein 120.92": the next centre by its name alone, as many European controllers say it
                full = item.handoff_to.station
                rendered = replace(rendered, text=rendered.text.replace(f"{full} ", f"{short} ", 1),
                                   spoken=rendered.spoken.replace(f"{full} ", f"{short} ", 1))
            # Going around: the flight is back with this tower in a few minutes, no "have a good flight".
            # (none on a busy frequency: "when a freq is busy they should cut down words, just extra info")
            chance = 0.0 if busy else who.signs_off
            if "go_around" not in iid and rng.random() < chance:
                evening = own is not None and personality.part_of_day(own.zulu_s, own.lon) == "evening"
                words = "good night" if evening and rng.random() < 0.5 else who.sign_off
                if self.cfg.personalities and self._persona_rng.random() < 0.25:
                    offs = traits.icao_sign_offs if who.icao else traits.sign_offs
                    words = self._persona_rng.choice(offs)
                if self._ending() and re.search(r"\b(?:flight|trip|journey)\b", words, re.I):
                    # Landed, or on the way down to land: the flight's over, not about to start ("turn left onto B,
                    # contact ground, have a good flight" on the rollout)
                    words = "good night" if evening else "good day"
                if self.cfg.personalities and (local := local_words.goodbye(self._place_of(facility), callsign.ident,
                                                                            self._persona_rng)) is not None:
                    # In the crew's own language, as European controllers often do ("..., contact Rhein 120.92, tschüss")
                    return replace(rendered, text=local_words.with_sign_off(rendered.text, local[0]),
                                   spoken=local_words.with_sign_off(rendered.spoken, local[1]))
                return replace(rendered, text=personality.sign_off(rendered.text, words),
                               spoken=personality.sign_off(rendered.spoken, words))
            return rendered
        # Only the first word a controller has with the flight can be a greeting, whatever that word was:
        # tower that held the aircraft short first doesn't say "good afternoon" with the takeoff clearance.
        first = facility.station not in self._greeted
        self._greeted.add(facility.station)
        if not first or any(word in iid for word in NO_GREETING):
            return rendered
        when = personality.part_of_day(own.zulu_s, own.lon) if own is not None else None
        if when is None or busy or rng.random() >= who.greets:
            return rendered
        pattern = self._persona_rng.choice(traits.greetings) if self.cfg.personalities else "good {when}"
        words = pattern.format(when=when)  # "good evening", the dry controller's "evening"
        said = words
        if self.cfg.personalities and (local := local_words.greeting(self._place_of(facility), callsign.ident, when,
                                                                     self._persona_rng)) is not None:
            words, said = local  # "Lufthansa 400, Rhein Radar, guten Tag, identified"
        return replace(rendered,
                       text=personality.greet(rendered.text, shown_cs, facility.station, words),
                       spoken=personality.greet(rendered.spoken, said_cs, facility.station, said))

    def _place_of(self, facility: Facility) -> str:
        """Where a controller is: its airport, or for a centre the FIR the aircraft is in (else the flight's airport)."""
        if facility.airport:
            return facility.airport
        own = self.state.aircraft
        area = self.center_area(own) if own is not None and not own.on_ground else None
        if area is not None:
            return area.id
        st = self.state.flight
        return (st.destination if self._arriving else st.origin) or st.origin or st.destination or ""

    def _random(self) -> random.Random:
        if self._rng is None:
            seed = self.cfg.seed or zlib.crc32(self._callsign().ident.encode())
            self._rng = random.Random(seed)
        return self._rng

    def _squawk(self) -> str:
        """The flight's code: the same for the whole flight, a different one each flight. It came from the callsign
        alone, so a pilot always flying as the same callsign got the same code every flight. Now the route and the
        sim's time of day when the code is first given go in too (a replay gets the code it got live)."""
        if self._squawk_code is not None:
            return self._squawk_code
        own, flight = self.state.aircraft, self.state.flight
        minute = int(own.zulu_s // 60) if own is not None and own.zulu_s is not None else 0
        key = f"squawk{self._callsign().ident}{flight.origin}{flight.destination}{minute}" if self.cfg.squawk_per_flight \
            else "squawk" + self._callsign().ident
        rng = random.Random(self.cfg.seed or zlib.crc32(key.encode()))
        while True:
            code = str(rng.randint(1, 6)) + "".join(rng.choice("01234567") for _ in range(3))
            if code not in RESERVED_SQUAWKS:
                self._squawk_code = code
                return code

    def _assign(self, **values: Any) -> None:
        for key, value in values.items():
            if key == "heading" and value is not None:
                self._heading_given = (self._t, value, 0)  # (when, heading, times checked)
            if key == "arrival_runway" and value != self.state.assignments.arrival_runway:
                # What the destination's ATIS was landing on when it was given (() none: the runway was a guess)
                info = self.current_atis(self.state.flight.destination)
                self._arrival_landing = tuple(info.operations.landing) if info is not None and info.operations else ()
            if key == "altitude_ft" and value is not None:
                # Given again, it's to be reached again: 11,000 reached on the climb, then given as the descent
                # (at pilot's discretion), had "check altitude" said at the top of the descent.
                self.state.flags.discard(f"reached:{value}")
                self._altitude_given_t = self._t
                self._deviation_since = None
            setattr(self.state.assignments, key, value)

    def _alert(self, t: float, kind: str, detail: str) -> AtcAlert:
        alert = AtcAlert(t=t, kind=kind, detail=detail)
        self.state.alerts.append(alert)
        return alert

    def _fragments(self, elements: list[str], slots: dict[str, Any]) -> Phrase:
        parts = []
        for element in elements:
            if element == "procedure" and "approach" in slots:
                element = "procedure_arrival"  # a STAR ("via the TINI9W arrival"), not a SID's "departure"
            try:
                parts.append(self.library.fragment(element, slots))
            except Exception:
                parts.append(Phrase(element.replace("_", " "), element.replace("_", " ")))
        return sum(parts[1:], parts[0]) if parts else Phrase("", "")


def _fix_sound(word: str) -> str:
    """A fix's consonants as they're said: CSTRO, "Seastrow" and "sea stro" are all STR."""
    word = re.sub(r"C(?=[EIYS])", "S", word.upper()).replace("C", "K").replace("Q", "K").replace("Z", "S").replace("PH", "F")
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[AEIOUYHW]", "", word))


def _known_fix(said: str, known: set[str], *, by_sound: bool = False) -> str | None:
    """The known fix ``said`` names: itself, one of its words ("NOBKE Itarrow 1128"), or the one a misheard word
    sounds closest to ("knob" for NOBKE), else None. ``by_sound``: all of it by its consonants too."""
    import difflib

    words = [w for w in re.split(r"[^A-Z0-9]+", said.upper()) if w]
    for candidate in ("".join(words), *words):
        if candidate in known:
            return candidate
    best, score = None, 0.0
    for word in (*words, "".join(words)) if len(words) > 1 else words:  # ("Mao Mu" is MAKMU said in two)
        if len(word) < 3:
            continue
        for fix in known:
            ratio = difflib.SequenceMatcher(None, word, fix).ratio()
            if ratio > score:
                best, score = fix, ratio
    if by_sound and len(whole := _fix_sound("".join(words))) >= 3:
        alike = sorted(((difflib.SequenceMatcher(None, whole, sound).ratio(), fix) for fix in known
                        if len(sound := _fix_sound(fix)) >= 3), reverse=True)
        if alike and alike[0][0] >= max(KNOWN_FIX_SOUND, score) and (len(alike) == 1 or alike[1][0] < alike[0][0]):
            return alike[0][1]
    return best if score >= KNOWN_FIX_RATIO else None


def round_heading(degrees: float) -> int:
    """A heading as ATC gives one: to the nearest five degrees, north as 360."""
    return int(math.floor(degrees / 5.0 + 0.5) * 5) % 360 or 360


def round_altitude(feet: float) -> int:
    """An altitude as ATC gives one: the thousand when it's no more than 150 ft above it (2,062 is 2,000), else up to
    the next five hundred (3,235 is 3,500). Dubai's approach gave 2,100 and 3,100: "weird altitude for one hundred feet"."""
    thousand = int(feet // 1000 * 1000)
    if feet - thousand <= 150:
        return thousand
    return int(math.ceil(feet / 500.0) * 500)


def _distance_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = math.radians(lat2 - lat1)
    east = math.radians(geo_dlon(lon1, lon2)) * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dlat, east) * 3440.065


def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    east = math.radians(geo_dlon(lon1, lon2)) * math.cos(math.radians((lat1 + lat2) / 2))
    return math.degrees(math.atan2(east, math.radians(lat2 - lat1))) % 360


def _closest_approach(own: OwnshipState, target: TrafficTarget) -> tuple[float, float]:
    """How close the two will pass (nm) and in how long (s), each flying straight on as now. Behind it: (now, 0)."""
    dlat = math.radians(target.lat - own.lat) * 3440.065
    dlon = math.radians(geo_dlon(own.lon, target.lon)) * math.cos(math.radians((own.lat + target.lat) / 2)) * 3440.065
    own_v = (own.gs_kt * math.sin(math.radians(own.hdg_true)), own.gs_kt * math.cos(math.radians(own.hdg_true)))
    tgt_v = (target.gs_kt * math.sin(math.radians(target.hdg_true)), target.gs_kt * math.cos(math.radians(target.hdg_true)))
    rx, ry = dlon, dlat  # nm, east and north
    vx, vy = tgt_v[0] - own_v[0], tgt_v[1] - own_v[1]  # kt
    speed2 = vx * vx + vy * vy
    hours = -(rx * vx + ry * vy) / speed2 if speed2 > 1e-6 else 0.0
    if hours <= 0:
        return math.hypot(rx, ry), 0.0
    return math.hypot(rx + vx * hours, ry + vy * hours), hours * 3600.0


def _east_north(lat1: float, lon1: float, lat2: float, lon2: float) -> tuple[float, float]:
    """Metres east and north from the first point to the second (flat, for short distances)."""
    north = math.radians(lat2 - lat1) * 6371000.0
    east = math.radians(geo_dlon(lon1, lon2)) * math.cos(math.radians((lat1 + lat2) / 2)) * 6371000.0
    return east, north


def _velocity(heading_true: float, kt: float) -> tuple[float, float]:
    """Metres per second east and north."""
    ms = kt * NM_M / 3600.0
    return ms * math.sin(math.radians(heading_true)), ms * math.cos(math.radians(heading_true))


def _along_path(path: list[tuple[float, float]], here: tuple[float, float], there: tuple[float, float],
                width_m: float = STOPPED_AHEAD_WIDTH_M, on_route_m: float = 60.0) -> float | None:
    """How far along ``path`` from ``here`` the point ``there`` lies, if it's on the path (within ``width_m``) ahead;
    -1 if it's on the path behind or not on it at all; None when ``here`` isn't on the path (the pilot went another way)."""
    def project(p: tuple[float, float]) -> tuple[float, float, float]:
        """(distance along the path, distance off it, ...) of the nearest point."""
        best = (math.inf, 0.0, 0.0)
        run = 0.0
        for (ax, ay), (bx, by) in itertools.pairwise(path):
            dx, dy = bx - ax, by - ay
            length = math.hypot(dx, dy)
            u = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (length * length)))
            off = math.dist(p, (ax + u * dx, ay + u * dy))
            if off < best[0]:
                best = (off, run + u * length, 0.0)
            run += length
        return best[1], best[0], 0.0

    own_along, own_off, _ = project(here)
    if own_off > on_route_m:
        return None
    their_along, their_off, _ = project(there)
    if their_off > width_m:
        return -1.0
    return their_along - own_along


def _display(value: Any) -> str:
    if isinstance(value, float):
        return speech.frequency_display(value)
    if isinstance(value, tuple):
        return ", ".join(value)
    if isinstance(value, Approach):
        return value.display
    return str(value)


GENERIC_AIRPORT_WORDS = {"international", "intl", "airport", "regional", "municipal", "field", "county", "metropolitan",
                         "national", "executive", "airfield", "aerodrome", "air", "base", "memorial"}


def _place(name: str) -> str:
    """An airport's name as said before "altimeter": "Los Angeles", not "Los" (the first word) nor the whole
    "Los Angeles International"."""
    words = name.split()
    while len(words) > 1 and words[-1].lower().strip(".,") in GENERIC_AIRPORT_WORDS:
        words.pop()
    return " ".join(words[:3])


def _runways_cross(a, b) -> bool:
    """Two runways' centrelines cross (San Francisco's 28s and 01s; parallels never do)."""
    if a.name == b.name:
        return False
    (ax, ay), (bx, by) = a.ends[0].threshold, a.ends[1].threshold
    (cx, cy), (dx, dy) = b.ends[0].threshold, b.ends[1].threshold

    def side(px, py, qx, qy, rx, ry):
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)

    return side(ax, ay, bx, by, cx, cy) * side(ax, ay, bx, by, dx, dy) < 0 \
        and side(cx, cy, dx, dy, ax, ay) * side(cx, cy, dx, dy, bx, by) < 0


def _stops(text: str) -> str:
    """One full stop at the end, never after a question ("radar contact, how do you read?." from the model's words)."""
    return re.sub(r"([?!])\.+$", r"\1", re.sub(r"\.{2,}$", ".", text)) if text else text


def _segment_distance(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    """Metres from ``p`` to the segment ``a``-``b`` (x, y in metres)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    f = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
    return math.dist(p, (a[0] + dx * f, a[1] + dy * f))


def _article(kind: str) -> str:
    """"a Boeing 777", "an Airbus A320", "an Embraer 170" ("there's Boeing 777 stopped ahead")."""
    return f"{'an' if kind[:1].upper() in 'AEIOU' else 'a'} {kind}" if kind else kind


def _ahead_of(lat: float, lon: float, hdg_true: float, nm: float) -> tuple[float, float]:
    h = math.radians(hdg_true)
    return (max(-89.0, min(89.0, lat + nm / 60.0 * math.cos(h))),
            (lon + nm / 60.0 * math.sin(h) / max(0.1, math.cos(math.radians(lat))) + 540.0) % 360.0 - 180.0)


def _says_already(text: str, note: str) -> bool:
    """``note`` (an answer riding along with a reply) is in ``text`` already, near enough word for word."""
    words = re.findall(r"[a-z0-9]+", note.lower())
    return bool(words) and " ".join(words) in " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _read_back_as_said(readback: str, said: str) -> str:
    """Another crew's readback in the words the controller used: "cleared to Lima as filed" read back "as filed", not
    the template's "flight planned route" (and the other way round)."""
    low = said.lower()
    if "as filed" in low and "flight planned route" not in low:
        return readback.replace("flight planned route", "as filed").replace(", as filed", " as filed")
    if "flight planned route" in low and "as filed" not in low:
        return readback.replace(" as filed", ", flight planned route")
    return readback
