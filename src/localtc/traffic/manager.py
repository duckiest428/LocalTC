"""LocalTC's traffic: the real flights around, flown in the sim with FSLTL's models, the ramps filled as busy as the
airport is at that hour, and the traffic answering to ATC.

Pure, like the ATC: it's told what happens (the user's aircraft, the live positions, the sim's answers and its
traffic, the airports) and says what to send (``SpawnAiAircraft``, ``AiTrack`` ...) and what to tell the app. The
service (service.py) does the waiting and the network.

- **Live flights** (adsb.lol and the like, feed.py): each one within ``radius_nm`` is created as a non-ATC aircraft
  with its own model (models.py) and callsign, held against the sim's physics and moved along its real track by the
  bridge (sim_bridge/motion.py), shown ``LIVE_DELAY_S`` behind the real one (between two positions known). That's
  in the air. **On the ground everything is LocalTC's** (as MSFS's own live traffic does it): the real one's ground
  positions only say when. One heard standing is put on a stand LocalTC picks (the sim's spot under the real one,
  else a free gate near its airline's); one first heard taxiing out starts at a stand. When the real one pushes, it's
  pushed back off its stand, starts and taxies LocalTC's own route to the runway ATC gives it (one of the ATIS's
  departure runways, never the real one's own), holds short until the real one has gone (and while the user, or one of
  LocalTC's arrivals close in, has that runway), lines up and takes off, and flies to the real one's track until it's
  alongside, then follows it again (``_taxi_out``, ``_rejoin``). **The arrivals are LocalTC's too** from
  ``APPROACH_NM`` out: the live data says only roughly where one is and who it is. ATC gives it a runway, one of the
  ATIS's landing runways, and LocalTC flies it there (``_approach``, ``_fly_approach``): straight in, by a base, or
  round by a downwind from the wrong side, down a 3 degree profile, spaced on the final behind the one ahead (a turn
  round when it would be too close, or too high), sent around when the runway's still taken (and round again for
  another approach), landed, turned off and taxied to a free stand. It stays there (``PARKED_STAY_S``) until the real
  one pushes for its next flight. Nothing is ever made where a real one is on the ground: a SkyWest made on the
  user's runway at its reported position had tower stopping the user's takeoff for it.
- **Parked aircraft** at the airport the user is on the ground at, on the sim's cargo and GA ramps (the gates have
  the real ones): as many as that airport has at that hour. The gate ATC gave the user (and wherever the user is
  parked) is kept clear: anything there is taken away.
- **ATC**: the controllers talk to the real flights as they do things (``_calls``: what each does next is known
  ``LIVE_DELAY_S`` ahead): delivery's clearance and ground's push at the gate, the taxi out, tower's line-up,
  takeoff and landing, the taxi in. Real flights don't know about the user. So when the user has the runway (cleared
  to land, lined up, taking off, rolling out), a real arrival on short final for it is sent around, a real departure
  about to go onto it is held short until the user's done, then lines up and goes (one at a time, spaced as a tower
  spaces them), and one already on it is taken away. On the ground, one taxiing towards the user gives way and waits
  until the user is clear.

Each is moved smoothly: a new live position is never jumped to. The difference from where it was being shown is
eased out slowly enough that it never looks more than a little faster or slower than it is (``_blend``), and one
just made carries on from where it was made (the bridge holds it there the moment the sim makes it).
"""

import logging
import contextlib
import functools
import math
import random
import zlib
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from msgspec.structs import replace as struct_replace

from localtc.atc_core import airlines
from localtc.atc_core.airport.aircraft_size import departure_gap_s, fits_stand, wake_category, wingspan_m
from localtc.atc_core.airport.geometry import AirportGeometry
from localtc.atc_core.airport.taxi_route import TaxiGraph
from localtc.atc_core.ground_priority import (HOLD_SHORT_M, Arbiter, Decision, Mover, Pilot, between, goes_first,
                                            stop_speed_kt)
from localtc.sim_api import (
    AiLights,
    AiObjectAssigned,
    AiGround,
    AiParkedBySim,
    AiTrack,
    Airport,
    LocalTrafficFlights,
    OwnshipState,
    RemoveAiAircraft,
    SetAiVar,
    SpawnAiAircraft,
    TrafficControlStatus,
    TrafficFlight,
    TrafficSnapshot,
)
from localtc.sim_api.geo import advance, bearing_deg, haversine_nm, unit
from localtc.traffic import airlines as airline_data
from localtc.traffic.feed import Flight
from localtc.traffic.ground import TURN_RADIUS_M, WHEELBASE_M, Follower, free_stand, rounded, taxi_in_path
from localtc.traffic.models import ModelPicker
from localtc.traffic.models import parse as parse_model
from localtc.traffic.replayed import HEX_PREFIX, REPLAY_S, Departure, Replays

log = logging.getLogger(__name__)

FIRST_REQUEST = 7000  # request ids for the aircraft LocalTC creates, from here up
KT_TO_FPM = 101.27
M_PER_NM = 1852.0
LEAVE = 1.15  # beyond the radius by this much: taken away (a little past, so one on the edge doesn't flicker)
STALE_S = 40.0  # no position for this long: lost (or, standing at a gate, parked there for good)
RUNWAY_STALE_S = 45.0  # a live one on a runway with no report this long: taken away (it was rolling or lining up)
RUNWAY_STALE_MAX_S = 180.0  # ... where the user sees it, only after this long (the runway isn't kept blocked)
LOST_S = 75.0  # carried on this long without a position at most
RECKON_FT = 20000  # a cruise this high or higher, lost to the feed, is carried on along its track...
RECKON_MAX_S = 900.0  # ...for this long at most after its last real move
POP_IN_NM = 6.0  # a new airborne flight isn't created closer than this to the user once the first lot is in
FIRST_LOT_S = 30.0  # the first lot: everything around when the traffic comes on, made over this long
FIRST_STATIC_S = 90.0  # ... the parked ones beside the user's gate too, this long (they come one by one)
SNAP_M = 45.0  # a live aircraft standing this close to a parking spot is put on it
CLEAR_OF_USER_M = 70.0
RESERVED_M = 35.0
SPAN_BUCKETS = (24.0, 36.0, 52.0, 65.0, 80.0)  # taxi routes planned for the wings of the next size up
JUNCTION_M = 15.0  # a point of a way this close to where three taxiways meet is at that junction
JUNCTION_SHORT_M = 25.0  # waiting for a stretch to clear: this far short of the junction before it, out of the crossing
STANDOFF_M = 150.0  # two this close, nose to nose and both stopped ...
STANDOFF_SEEN_S = 6.0  # ... this long: a standoff, got out of at once
STANDOFF_FACING_DEG = 70.0  # each within this of the other's nose
SIM_PARK_OFF_M = 30.0  # where the sim's ATC parks a copy, this close to the stand's point: the way in ends there
STUCK_S = 20.0  # stood this long for another of LocalTC's, out of the pilot's sight: past each other
STUCK_NEXT_S, STUCK_AGAIN_S = 5.0, 120.0  # ... the next one in the same knot sooner (within this long of the last)
STUCK_SEEN_S = 35.0  # ... in the pilot's sight, this long
STUCK_CLOSE_M = 120.0  # ... and not this close to them
STUCK_NEAR_M = 60.0  # held this close to where it has to stop: stood for it
PAST_CLEAR_M = 110.0  # ... until they're this far apart
PAST_LEAST_S = 15.0
STANDOFF_LONGEST_S = 90.0  # in a standoff in the user's sight with no way out: taken away after this long all the same
STAND_NEAR_M = 400.0  # a free stand to pull into, this close
STAND_WAIT_S = 45.0  # in it this long at least (the other past), then out again
SAFETY_LOOK_S = 1.0
PRELOAD_NM = 40.0  # the destination's gates filled once the user is this close, well before it's in sight
USER_ROUTE_CLEAR_M = 40.0  # a planned parked aircraft not made this close to the user's taxi route in
UNMADE_S = 600.0  # one that failed to be made: not tried again for this long
COUNTED_EVERY_S = 300.0
# The live flights' places, shared out: the nearest alone were all on the ground at a busy airport (29 of the nearest 30
# at Phoenix, within 0.7 nm of the user, with 53 descending further out). What a share doesn't use goes to the others.
# On the ground the airport's own come first, the ones at the gates and taxiing out ("when on the ground priority of
# live traffic is from the ground feed ... so that departures aren't lacking"), then the arrivals: shared in this order.
MIXES = {"ground": (("gate", 0.5), ("departure", 0.3), ("arrival", 0.15), ("other", 0.05)),  # at an airport
         "low": (("arrival", 0.5), ("departure", 0.25), ("gate", 0.15), ("other", 0.1)),  # climbing out or coming in
         "cruise": (("arrival", 0.1), ("departure", 0.1), ("gate", 0.0), ("other", 0.8))}  # around the user up there
CRUISE_AGL_FT = 18000.0
GROUND_NM = 8.0  # one on the ground further from the user than this can't be seen: not made
TAXIING_OUT = 0.1  # of the places, 3 at least: the next real one stays on its stand (a dozen in line cost frames for little)
TAXIING_OUT_USER_ON_GROUND = 0.3  # ... twice that with the user on the ground: the line for the runway is the one they're in
                                  # (the frame-rate limit still shrinks the places, so a struggling sim gets a shorter line)
# How many real ones the sim is given, more when it has frames to spare; never fewer (the static ones go instead).
START_LIVE, LIVE_STEP = 75, 10
# Struggling or with room to spare by this sim's own best (``_fps_best``): one that never gives more than 28 was held to a
# fixed 20 and 35, cut to the fewest by eight minutes of boarding, and never got any back ("this seems so deserted").
LOW_FPS, HIGH_FPS = 20.0, 35.0
LOW_SHARE, HIGH_SHARE = 0.6, 0.74
LOW_FLOOR = 12.0  # under this it's struggling, whatever its best
FPS_BEST_EASE = 0.999  # the best seen fades this much a window (the next airport's heavier for good)
LOW_WINDOWS = 2  # low this many in a row before any go: a load, a menu, the boarding starting isn't the traffic's doing
RAISED_FAILED_S = 600.0  # more given, and the frames went with them: not tried again for this long
FPS_SETTLE_S = 120.0  # the sim loading models after the traffic comes on isn't its real frame rate
FPS_WINDOW_S = 30.0
HIGH_WINDOWS = 3  # that many in a row before more are added: a dip costs at once, more come slowly
STATIC_FEWEST, STATIC_STEP = 5, 5  # the sim struggling: the parked ones go, down to this many, and only those
LOW_LEVEL_FT = 8000.0  # level below this: on its way in
# Not arrivals, whatever they're doing: at Phoenix 97 of the 122 "coming in" were flight school trainers going round
# at 2,000 ft, nearer than the airliners, and they took the arrivals' places. Light, rotorcraft, gliders, ultralights ...
LIGHT_CATEGORIES = ("A1", "A7", "B1", "B2", "B3", "B4", "B6", "B7")
HIGH_CLIMB_FT = 18000.0  # climbing above this: on its way through
SHOWN_ALREADY = 0.6  # one already in the sim counts as this much nearer, so two about as near don't swap places
FLOWN_IN = ("approach", "landing", "go_around")
FLOWN_OUT = ("departing", "hold", "give_way", "taxi_out")
IN_VIEW_M = 400.0  # nothing's made on the ground this near the user once the first lot is in: seen appearing
QUIET_FLIGHTS = 5  # in the cruise with this many real flights or fewer within reach: looked for further out
# The user on the ground: the arrivals for their airport from this far (a few minutes from landing as they're made: from 15
# nm, Dubai had none for five minutes, "there is literally 0 arrivals"), the departures climbing out this far, nobody else.
GROUND_REACH_NM = 40.0
FEW_AROUND = 30  # ... but with no more real flights than this in the whole radius, all of them, wherever they're going
CLIMBING_OUT_NM = 15.0
OTHERS_GROUND_NM = 8.0  # the user on the ground: those only flying by are made this close, no further ("the ground planes matter")
QUIET_REACH_NM = (80.0, 105.0)  # ... this far at most (200 km: as far as the sim tells of other aircraft)
ON_USER_M = 90.0  # ... nor in the first lot this near them (on them, or nose to nose at their holding point)
OWN_STAND_CLEAR_M = 1500.0  # the stand the user left is kept empty until they're this far away (or off the ground)
LINE_UP_IN_M, LINE_UP_ON_M = 60.0, 70.0  # a held departure joins the centreline this far along, and rolls on this far
# Parked aircraft are put at the airport the user is on the ground at (the nearest within this), never while flying:
# at FL390 they were put at the fields below (Cork, Cherbourg), and Paris's 36 came while on final, each a stutter.
# Each live one is shown where it was this long ago: always between two positions known, never guessed ahead (the
# step from the taxiway into the air, and back, as smooth as the rest), and what it does next is known in time for
# the controller to tell it (``_calls``). A new one appears this long after it's first heard.
LIVE_DELAY_S = 30.0
HISTORY_S = 240.0
# Coming in to the destination this close: its replayed departures at the gates and taxiing out by the time the user
# lands ("make sure a healthy amount of departures are still there when we come into approach").
REPLAY_ARRIVING_NM = 40.0
REPLAY_CLEARANCE_S = 10 * 60.0  # a replayed departure's clearance on delivery this long before its push
PARKED_STAY_S = 45 * 60.0  # an arrival on its stand stays this long (turning round), then goes
CALLS_GAP_S = 20.0  # the controllers' calls to the real flights at one airport this far apart at least
# ... and each said within this long of when it was due, or not at all: saved up while the user was on another
# frequency, four "ready to taxi" came in a row the moment ground was tuned, then nothing for five minutes
CALL_WINDOW_S = 45.0
CROSS_LOOK_M = 200.0  # a runway this far along its taxi route is called to be crossed ...
CROSS_STOP_M = 50.0  # ... and it stops this far short of it until it is
TOWER_HANDOFF_M = 350.0  # this far from its holding point: ground sends it to the tower
FINAL_CALL_NM = 6.0  # an arrival is cleared to land this far out
PARKED_AROUND_NM = 5.0
PARKED_SLOW_KT = 40.0  # ... once off the landing roll
PARKED_LEAVE_NM = 30.0  # and taken away once the user is this far from the airport again
STATIC_IN_NM = (4.0, 10.0)  # flying in, the static ones are made this far out, none closer until they're down
PARKED_LEAVE_FLYING_NM = 10.0  # ... the made-up ones this far, flying (the real ones at their gates stay to PARKED_LEAVE_NM)
PARKED_PER_TICK = 1  # made one at a time: the sim loads each model's textures as it comes (all at once stutters)
PARKED_EVERY_S = 3.0  # and one every 3 s: ten in ten seconds held a 757's frame rate at 7 while they loaded
# Jetways ([traffic] jetways, MSFS 2024): only an aircraft the sim's own ATC parked gets one, on the stand the sim picks
# (at KPHX it put an American A321 at B18A each time, and on top of a non-ATC one standing there), and the jetway docks
# wherever the aircraft was in between: one moved 400 m away and back, or 70 m back and driven in at 5 kt, had it on
# again 30 s after it stopped. TOGGLE_JETWAY does nothing to an AI aircraft, and one pushed back with it on leaves it
# "attached" 30 m away; one taken away has it back home in 15 s.
JETWAY_WAIT_S = 20.0  # the sim's ATC asked to park one and silent this long: placed by LocalTC, no jetway
JETWAY_STAND_M = 25.0  # the sim's place for it this close to a stand (it parks ~6 m off the stand's point)
TWIN_SWAP_KT = 35.0  # the copy takes over once it's slowed to this ...
TWIN_LONGEST_S = 60.0  # ... or after this long
TWIN_SUNK_FT = 250.0  # ... kept this far under the runway until then
TWIN_LOAD_S = 12.0  # two of one flight, the same model in the same place, while the new one's model loads (~10 s)
JETWAY_OFF_S = 20.0  # a departure's jetway gone back before its push
JETWAY_NEAR_NM = 10.0  # an arrival given a jetway landing this close to the user
# The sim's ATC picks a stand by its own aircraft alone: it put three in a row on Phoenix's A26, where one of LocalTC's
# stood without a jetway. One it parks where it can't stay is held there while it's asked again (it then counts that
# stand as taken and picks the next), this many times at most, the ones held taken away once it's done.
JETWAY_TRIES = 4
LIVE_PER_TICK = 2
GATES_SLOW_MAX = 18  # parked at the gates at most while the sim is under LOW_FPS
# One already in the sim and left out of the flights to show is taken away only after this long: with the feed going
# from one source to another every poll ("adsb.lol is busy, asking the others"), Finnair 1077 was out of them, taken
# away, back in, made again, every two seconds for half a minute (thirteen times through the sim's parking).
UNCHOSEN_S = 30.0
ORBIT_CLEAR_NM, ORBIT_CLEAR_FT = 3.0, 1000.0  # an arrival doesn't circle this close to another one circling
ROOM_EVERY_S = 60.0  # the gates over the hour's fill as real ones come in: one filler out of sight goes this often
GATES_FREE_EACH = 2  # ... and at least this many of each size of gate (heavy, medium, small) left for the arrivals
GATES_AUTO_MAX = 0.75  # "auto" leaves a quarter of the gates free at least (the real arrivals, the user's)
PARKED_MODELS = 10  # an airport's parked aircraft drawn with this many models at most (each one more is memory)
STATUS_EVERY_S = 5.0
SHORT_FINAL_NM = 4.0
# Sent around for the user taking off: rolling, only this close in; cleared and about to roll, this close
ROLLING_USER_KT, ROLLING_FINAL_NM, CLEARED_FINAL_NM = 10.0, 1.5, 2.5
TURNING_OFF_KT, TURNING_OFF_FINAL_NM, ROLLOUT_FINAL_NM = 3.0, 1.0, 2.0  # the user landed and taxiing off: closer still
SHORT_FINAL_AGL = 2000.0
RUNWAY_NEAR_M = 120.0
HELD_RELEASE_S = 20.0  # the user off the runway this long: the held departure goes
DEPARTURE_GAP_S = 90.0  # then the next one this long after (a tower's spacing on one runway)
CALL_GAP_S = 60.0  # tower tells one held short this often at most (the departures go spaced, a go-around is always said)
GIVE_WAY_M = 90.0  # one taxiing that would come this close to the user on the ground stops and gives way ...
GIVE_WAY_AHEAD_S = 20.0  # ... looking this far ahead
GIVE_WAY_CLEAR_M = 150.0  # ... and goes on once the user is this far away (or behind it)
GIVE_WAY_AGAIN_S = 45.0  # ... and isn't stopped again for this long after it goes on
HANDOFF_AGL = 600.0  # a departure this high: tower hands it to departure
VACATE_KT = 70.0  # an arrival slowed to this on its rollout: tower sends it to ground
USER_BODY_M = 30.0  # its route this close to the user: through the aircraft itself, never driven on
USER_SPAN_M = 45.0
NEAR_GROUND_M = 900.0  # LocalTC's aircraft this close to the user on the ground: ATC decides who gives way
GUARD_MARGIN_M = 10.0
SAFETY_SHARE = 0.9  # the safety net: wing tips (a span's half each, a little less: the tips aren't at the nose) ...
SAFETY_MARGIN_M = 4.0  # ... and this apart at least
SAFETY_LOOK_M = 30.0  # (beyond its braking distance)  # never closer to the user ahead of it than half its span, half theirs and this
GUARD_LOOK_M = 40.0  # (beyond its braking distance)
GUARD_CONE_DEG = 75.0
GUARD_BEHIND_DEG = 110.0
BEHIND_DEG = 110.0  # this far off the user's nose: behind them, out of sight
YIELD_LONGEST_S = 600.0
YIELD_TTL_LEFT_S = 300.0  # waiting for the user this long: taken away, only out of their sight
USER_AT_HOLD_M = 150.0  # the user standing this close to a runway's edge: at its holding point
USER_FIRST_MAX_S = 300.0  # the user there first: LocalTC's departures wait for them this long at most  # one taxiing out whose route comes this close to the user standing still waits for them
REVERSE_LOOK_M = 400.0  # a way round turning back on itself this soon is a U-turn on the taxiway: not taken
REVERSE_DEG = 135.0
REROUTE_AFTER_S = 8.0  # one stood this long waiting for a user standing on its way takes another way round, if any (20 s: "another standoff")
GIVE_WAY_MAX_S = 180.0  # ... or after this long at most
# Taxiing, it stops this far (nose to nose) behind another of LocalTC's ahead going the same way: a line to the hold
# short, not all of them piled onto it ("the aircraft ahead of me are all bundled up together").
QUEUE_M = 75.0
USER_PATH_M = 35.0  # a stretch of taxiway this near the user's cleared route still ahead of them ...
USER_PATH_PENALTY_M = 400.0  # ... costs this much more, so another way round is taken where there's one
USER_PATH_STEP_M = 25.0
# In line, it brakes to stop this far behind the one ahead (nose to nose), slowing in good time (v = sqrt(2 a d)):
# stopped dead from taxi speed, the one in front of the user "stopped so suddenly", again and again.
QUEUE_GAP_M = 55.0
QUEUE_DECEL_MS2 = 0.6
# At the holding point, waiting for the real one to take off, at most this long: then it goes, its turn spaced. Each
# waited for its real one, and one whose real one was slow held the whole line behind it (the user ten minutes in it).
HOLD_SHORT_MAX_S = 75.0
LUAW_GAP_S = (15.0, 45.0)  # this long still to go behind the one ahead: lined up meanwhile
TAKEOFF_GAP_S = 60.0  # between two of LocalTC's takeoffs from the holding point (one runway)
ROLL_AFTER_CALL_S = 18.0  # a released departure lines up and waits this long (its call, tower's clearance, the
# readback on the radio) before it rolls: it went while it was still asking
EARLY_KEPT_OFF_S = 1800.0  # one that went before its real one: the real one isn't made again for this long
FROZEN_AIR_S = 45.0  # reported in the air at speed, and in the same place in every report this long: taken away
QUEUE_CONE_DEG = 40.0  # ahead: within this either side of its nose
QUEUE_WAITING_STUCK_S = 600.0  # ... and behind one waiting its turn (the holding point, its clearance) only after this
QUEUE_STUCK_S = 120.0  # one in line behind another that hasn't moved in this long goes round it (a Delta stood across
# the taxiway at the end of O'Hare's line, and the whole line behind it with it)
QUEUE_SAME_WAY_DEG = 90.0  # going the same way (one coming the other way isn't queued behind: they'd both wait)
LOCAL_TTL_S = 300.0  # a go-around or a released departure flown by LocalTC this long at most, then taken away
FEED_FRESH_S = 15.0  # the feed answered, with something new, this recently: it's working
HEARD_AGAIN_M = 1500.0  # one LocalTC is landing, heard again this close to where LocalTC has it: the real one again
QUIET_S = 20.0  # an arrival on final not heard from this long (low, out of the receivers' sight): LocalTC lands it
QUIET_LANDING_AGL = 3000.0  # ... only one this low over the field (and the glide path's height further out)
FINAL_NM = 15.0
GLIDE = math.tan(math.radians(3.0))
EXTRAPOLATE_S = 60.0  # carried on past its last position this long at most (as the bridge does) ...
EXTRAPOLATE_GROUND_S = 8.0  # ... on the ground only a few seconds (one carried on past its last report taxied into
# LAX's terminal)
STAND_NM = 150 / 1852  # one taxiing in this close to a free stand it's heading for is put on it ...
STAND_SLOW_KT = 20.0  # ... at taxi speed or less
TAXI_IN_MPS = 2.5  # and rolls onto the stand's marker at a walking pace, stopping there
GEAR_DOWN = 0.9  # the share of the gear out that counts as down
GEAR_AGAIN_S = 5.0
# Told no more than this: the sim's own passive models (a Phenom 100 parked at Zurich) have no gear to set, read up,
# and were told every six seconds for hours, each a SimConnect DATA_ERROR in the log
GEAR_TRIES = 4
CATCH_UP = 0.1  # a correction eased out over long enough that it's never more than this share of its speed ...
BLEND_MIN_S, BLEND_MAX_S = 3.0, 20.0  # ... within these
# How LocalTC's own landings and takeoffs look (``_attitude``): a rotation, a flare, the nose lowered, spoilers.
ROTATE_PITCH, ROTATE_DPS, LIFT_OFF_PITCH = 9.0, 3.0, 7.5
CLIMB_PITCH = 14.0
APPROACH_PITCH, FLARE_PITCH = 2.5, 5.5
NOSE_UP_S = 2.0  # the nose held off this long after touchdown ...
DEROTATE_DPS = 1.0  # ... then lowered
TRUE_GROUND_NM = 4.0  # (further from the user the sim's ground is a coarse mesh: not kept for the runway)
TOUCH_ZONE_M = 1200.0  # the sim's ground read this near the threshold is the touchdown's
USER_GROUND_M = 2500.0  # the user on the ground this near it: their ground is about the runway's
REST_OF_SPAN = 0.28  # a model's height on its wheels, ft for a metre of wingspan (a 777 about 18 ft, an A320 10), till it's read
FLARE_FT = 30.0
FLARE_FPM, TOUCHDOWN_FPM = 700.0, 180.0
SPOILERS_IN_KT = 45.0
PATH_MIN_M = 8.0  # on the ground, moved this far between two reports: its track is the way it went
# A real one taxiing, as shown: its speed changed at most this much a second, and never faster than this off a runway
GROUND_ACCEL_KT_S, GROUND_BRAKE_KT_S, TAXI_MAX_KT = 1.0, 2.5, 30.0
GROUND_SNAP_M = 150.0  # on the ground, a correction bigger than this ...
GROUND_SNAP_NM = 1.0  # ... is made at once this far from the user (out of sight), ...
GROUND_BLEND_MAX_S = 60.0  # ... else eased out over this long
NATIVE_NOTE = ("MSFS's own traffic is on as well: set its air traffic to off (Options > General > Traffic) so only "
               "LocalTC's flies, or two of each will be about.")
NO_FEED_NOTE = "No live positions: no internet, or the free sources are busy. Trying again."
PARKED_NOTE = ("MSFS's own parked aircraft are on: set them to off as well (Options > General > Traffic, parked or "
               "static aircraft) so LocalTC fills the gates with the airlines that fly here.")
# Beside VATSIM or IVAO, one parked to fill a stand goes when a pilot of the network is this close to it (beyond its
# radius), or this far off on the ground with it straight ahead
NETWORK_STAND_M, NETWORK_ONTO_M, NETWORK_ONTO_DEG = 8.0, 90.0, 15.0
NATIVE_PARKED = 6  # this many of the sim's own standing about: its parked aircraft are on
# How full an airport's gates are, by the hour (local): overnight nearly all aircraft are home; through the day
# a third or more are out flying.
BY_HOUR = (0.92, 0.93, 0.93, 0.92, 0.9, 0.85, 0.75, 0.62, 0.58, 0.6, 0.62, 0.62, 0.6, 0.58, 0.6, 0.6, 0.58, 0.58,
           0.6, 0.65, 0.72, 0.8, 0.86, 0.9)
GA_TYPES = ("C172", "PA28", "SR22", "C208", "TBM9", "C25C", "DA62", "DA40", "C182", "BE36", "BE58", "SR20", "PC12")
# A big airport's GA ramp is business jets (no Cessnas at an international airport), a mid-size one's turboprops too.
BIZJET_TYPES = ("C56X", "CL60", "GLF5", "E55P", "C680", "GLEX", "FA7X", "C25A", "C25C", "C25B", "C68A", "C700",
                "C750", "E50P", "E545", "E550", "PC24", "B350", "PC12")
TURBOPROP_TYPES = ("C208", "PC12", "BE20", "B350", "TBM9", "KODI", "C56X", "E55P", "E50P", "C25C", "SF50", "BE58")
GA_SAME_MODEL = 3  # this many of one model on an airport's GA ramps at least may stand there ...
GA_SAME_SHARE = 0.25  # ... or this share of them: a whole ramp of the one black and red TBM is the model installed, not an airport
GA_MODELS = 8  # an airport's GA ramps drawn with this many models (and liveries) at most
GA_ALL = frozenset(GA_TYPES + BIZJET_TYPES + TURBOPROP_TYPES)
NEAR_GATES_M = 60.0  # a "GA ramp" spot this close to a gate is the scenery's way of typing a gate (Kennedy's Gate 31)
CARGO_TYPES = ("B744", "B77L", "MD11", "B763", "A306")
CARGO_AIRLINES = ("FDX", "UPS", "DHK", "CLX", "GTI", "CKS", "ABX", "BOX", "CAO", "QTR", "ATN")
HUB_GATES, REGIONAL_GATES = 40, 10  # an airport with this many gates is a hub; under the other, a small field
# A large "GA" ramp spot at an airline airport is a remote airliner stand (Haneda's scenery calls its 157 remote stands
# RAMP_GA_LARGE): it gets an airliner of its size, not a light aircraft.
REMOTE_STAND_M = 18.0
# A stand this big takes an A320 or a 737 (``fits_stand``: half its 36 m span, a metre given): smaller, a regional jet.
MEDIUM_STAND_M = 17.0
# The ground, LocalTC's: pushed back this far onto the taxiway at a walking pace, engines started for this long, then
# the taxi; an arrival this close in and this low is LocalTC's to land and taxi in; a departure LocalTC took off goes
# back to the live data once up this high and this close to the real one.
PUSH_KT = 3.0
START_S = 25.0
TAKEOVER_NM = 3.0
TAKEOVER_AGL = 1200.0
HANDBACK_AGL = 1500.0
HANDBACK_NM = 3.0
HANDBACK_FT = 2000.0  # ... and this close in height
UNSEEN_NM = 10.0  # ... or both this far from the user
GO_AROUND_CLIMB_S = 60.0  # a go-around climbs away this long at least before it's flown round again
# An arrival is LocalTC's from this far out and this low: the live data says only roughly where it is and who it is,
# and ATC gives it its runway, one of the ATIS's in use (the real one landed where its own controller put it: an Air
# Transat came down on 06L with only 06R in use). It's flown to that runway's final (round by a downwind and a base
# when it's on the wrong side), spaced behind the one ahead, and landed.
APPROACH_NM = 25.0
HUB_GATES = 20  # an airport with this many gates is an airliners' one ...
LIGHT_HUB_FINAL_NM = 4.0  # ... where a light aircraft with no route lands only from this close in on a final
APPROACH_AGL = 10000.0
JOIN_NM, JOIN_LIGHT_NM = 8.0, 3.0  # the final, joined about this far out (a light aircraft: a circuit's)
DOWNWIND_NM, DOWNWIND_LIGHT_NM = 4.0, 1.5  # the downwind and the base turn this far from the centreline
FINAL_KT, FINAL_LIGHT_KT = 140.0, 70.0
APPROACH_TURN_DPS = 3.0  # a rate one turn
APPROACH_DESCENT_FPM = 2500.0
GLIDE_FT_NM = 318.0  # 3 degrees
SPACING_NM, SPACING_LIGHT_NM = 3.5, 2.0  # on one final, this far behind the one ahead at least: else a longer way in
SPACING_WAKE_NM = {"H": 1.0, "J": 2.0}  # ... and this much more behind a heavy, a super
SPACING_KT = 160.0  # slowed no further than this for it
STRETCH_STEP_NM = 1.5  # the base taken this much further out at a time
LEVEL_AGL_FT = 3000.0  # vectored no lower than this until it's on its way down the final
TOO_CLOSE_NM = 1.5  # on the final and this close behind another all the same: sent around
FAST_FINAL_KT, FAST_FINAL_NM = 160.0, 5.0  # down the final at this until this far out, then its landing speed
# Taken over, each is given its place in the line: its way to the final stretched to come in this far behind the
# last one ahead (``_slot``), so the turn round in front of the final is for what can't be helped
SEQUENCE_NM, SEQUENCE_LIGHT_NM = 5.0, 3.0
STRETCH_MAX_NM = 30.0  # the base turned no further out than this
TOO_HIGH_FT = 1000.0  # this much over the glide path turning final: a turn round to lose it
ORBITS_MAX = 3
ESTABLISHED_M = 150.0  # this close to the centreline, and lined up with it: on the final (``_fly_landing`` from here)
APPROACH_TTL_S = 25 * 60.0
APPROACH_TRIES = 2  # sent around, it comes round for another approach this many times at most
RUNWAY_SHORT_M = 1500.0  # an airliner's airport has a runway this long at least (not the strip beside the hub)
LINE_UP_CLEAR_NM = 4.0  # a departure doesn't line up with one of LocalTC's arrivals this close in on that runway
FLOWN_IN_AGL_FT = 1800.0  # ... nor with one of anyone's below this on that final (the sim's own, a live one)
HEAD_ON_NM = 15.0  # ... nor go off the other end of the user's landing runway with the user this close to it
OCCUPIED_NM = 0.8  # an arrival this close in with another of LocalTC's on the runway: sent around
ROLLING_CLEAR_M = 1200.0  # ... or with it this far down the runway from the threshold
LAST_LOOK_NM = 0.35  # ... one on its way off the runway (rolling fast, or turning off): only if it's still there this close in
ROLLING_KT = 60.0  # a departure this fast on its roll is gone before the arrival's over the threshold
IN_USE_ARRIVAL_NM = 2.5  # an arrival this close in: nothing taxis across its runway
LAND_CALL_CLEAR_NM = 3.0  # ... and this close in, not cleared to land while the runway is still taken
REJOIN_TTL_S = 15 * 60.0  # a departure off ATC's runway flies to the real one's track this long at most
REJOIN_LEAD_S = 60.0  # ... steering for where the real one will be this far ahead
NO_RUNWAY_AGAIN_S = 30.0  # ATC with no runway for an airport (no ATIS for it): asked again after this long
KEPT_OFF_S = 180.0  # a live flight taken off the user's runway isn't made again for this long (it's moved on by then)
CONFLICT_NM = 1.0  # a live flight this close to the user in the air ...
CONFLICT_FT = 1000.0  # ... and this close in height is in the user's way: sent around on their final, else taken away
SPOT_LEAVE_M = 20.0  # one on its stand leaves it (pushed back) only when the real one is this far off it and moving
# An arrival stays on its stand this long whatever the real one does: still taxiing in behind LocalTC's (it was parked
# first), stopping and going again on the way, its position wandering at the gate. Every one of them was a pushback.
TURNAROUND_S = 1500.0
# A real departure first heard this far from every stand is out on the taxiways (``_join_taxi_out``); this near a
# holding point and stopped, it's holding short there.
JOIN_AWAY_FROM_STANDS_M, JOIN_HOLD_M = 80.0, 60.0
HOLD_AT_END_M = 900.0  # a holding point this close to the runway end a departure is given is one to go from
RUNWAY_CHECK_S = 10.0  # a departure taxiing out: its runway still one in use, looked at this often
# Listening this long before a real one was first heard moving on the ground, it would have been heard landing if it
# had: never heard in the air, it's on its way out
LANDED_UNHEARD_S = 600.0
MOVING_OFF_KT = 5.0  # first heard on the ground this fast (not the receivers' knot or two at a gate): it's taxiing
OVERLAP_M = 30.0  # two of one flight this far apart are on one place (shown twice: one taken away at once)
AGAINST_M = 60.0  # its way down the user's route the other way for this much of it: they'd meet head on
AGAINST_SPARE_S = 30.0  # off that stretch this long before the user's on it: no matter
TAXI_TRAFFIC_KT, TAXI_USER_KT = 18.0, 18.0
TRAFFIC_TURN_COST_M = 20000.0  # what turning round on a taxiway costs LocalTC's own routes: as good as never
DETOUR_MOST_M = 1000.0  # making way for another, a way round longer than its own by more than this: it waits instead
START_PAST_M = 45.0  # a new way starting at a point behind its nose this close: it starts from the next
MAKE_WAY_AGAIN_S = 20.0  # head on, a way out of the other's way looked for again this often at most
TRAFFIC_RUNWAY_PENALTY = 60.0  # LocalTC's own along a runway: only where nothing else gets there (crossing's fine)
OVERLAP_SHARE = 0.8  # a live one standing nearer another of LocalTC's than this share of half their two spans isn't made
OVERLAP_MIN_M = 12.0  # ... nor nearer than this, however small (two on one stand)
TAXI_TTL_S = 20 * 60.0  # one LocalTC taxies in itself, this long at most
TYPES_BY_SIZE = {"heavy": ("B789", "B77W", "A359", "A333", "B763", "B788", "B772"),
                 "medium": ("A320", "B738", "A321", "A20N", "B739", "A319", "B38M", "A21N", "BCS3", "E190"),
                 "small": ("CRJ9", "E75L", "CRJ7", "E170", "DH8D", "AT76", "CRJ2")}
# Boarded by their own stairs: FSLTL's say so ("JETWAY = 0" in each one's aircraft.cfg) and the sim never sends them one.
# Calgary had ten Dash 8s and two CRJ-700s of twenty-eight at jetway gates, one on a 777's, all waiting for a jetway
# ("seems no jetways be connecting to any of these planes").
NO_JETWAY_TYPES = frozenset(("AT43", "AT45", "AT46", "AT72", "AT75", "AT76", "DH8A", "DH8B", "DH8C", "DH8D", "DHC6", "DHC7",
                             "CRJ1", "CRJ2", "CRJ7", "SF34", "SB20", "JS31", "JS32", "JS41", "E110", "E120", "E135", "E145",
                             "B190", "D228", "D328", "J328", "F50", "BE1900", "MD11F", "A306F", "B733F", "B734F", "B737F",
                             "B738F", "B744F", "B748F", "B763F", "B77LF", "A321F", "A333F", "A332F"))
JETWAY_FIRST_M = 16.0  # a gate this size takes a regional jet: one that takes a jetway stands at it, before a Dash 8


@dataclass(frozen=True)
class TrafficSettings:
    static_only: bool = False  # only the parked ones, nothing moving: beside VATSIM or IVAO ([traffic] with_network "static")
    beside_network: bool = False  # flown beside VATSIM or IVAO: the aircraft that aren't LocalTC's are the network's pilots
    radius_nm: float = 60.0
    max_live: int = 120  # the most, with frames to spare (START_LIVE to begin with)
    parked: bool = True
    max_parked: int = 30  # the static ones in all, the ramps' and the gates' (``max_gates`` at most at the gates)
    parked_fill: str = "auto"  # or "fixed": max_parked of them, whatever the hour
    atc_control: bool = True
    # Made-up airliners at the gates too, with their own limit: "none" (the gates have the real ones only: at a gate
    # with its transponder on, or an arrival on its stand), "auto" (as busy as the airport is at that hour, counting the
    # real ones there, and never every gate: GATES_AUTO_MAX at most), or "fixed" (``max_gates`` of them, the hour aside)
    gates: str = "auto"
    max_gates: int = 12
    ground_vehicles: bool = False  # the sim's vehicles driving about the user's airport (vehicles.py)
    jetways: bool = False  # the airliners at the gates parked by the sim's ATC, which docks their jetways (MSFS 2024)
    live_delay_s: float = 30.0  # LIVE_DELAY_S
    # Today's real departures replayed at the user's airport (replayed.py): "auto" where the live feed has nobody moving
    # on its ground, "on" always, "off" never
    replay_departures: str = "auto"
    # On the ground: LocalTC's traffic always gives way to the user (else the rules decide, the user included); a
    # standoff got out of within this long at each step (held, round another way, into a stand, pushed back, gone);
    # nose to tail in a line this far
    yield_to_me: bool = True
    standoff_s: float = 30.0
    gap_m: float = 20.0


@dataclass
class AtcLink:
    """What the traffic needs from ATC (the app wires it to the engine; a test gives its own). ``user_runway``: the
    runway the user has right now, (airport, runway end, "landing" | "takeoff" | "on"), or None; ``reserved``: the
    positions no aircraft of LocalTC's may stand on (the gate ATC gave the user, where the user is parked); ``say``:
    ATC telling a real flight (callsign as said, "go_around" | "hold_short" | "takeoff", airport, runway): it speaks
    on the tower frequency when the user is on it."""

    user_runway: Callable[[], tuple[str, str, str] | None] = lambda: None
    reserved: Callable[[], list[tuple[float, float]]] = lambda: []
    say: Callable[[str, str, str, str], list[Any]] = lambda callsign, kind, icao, runway: []
    destination: Callable[[], str] = lambda: ""
    # The controllers telling a real flight what it's about to do (``TrafficManager._calls``): keyword arguments
    # callsign, kind, icao, runway, lat, lon, destination.
    call: Callable[..., list[Any]] = lambda **kw: []
    # Whether a call of that kind at that airport would be heard: the user tuned to that controller (a move waits for
    # its call only then; nobody listening, it goes)
    hears: Callable[[str, str], bool] = lambda kind, icao: False
    statics: Callable[[set[int]], None] = lambda ids: None  # ... and of them, the ones only parked (no real flight's)
    voices_behind: Callable[[], float] = lambda: 0.0  # how many seconds the voices are behind what's been said
    # When the controller's last words to a flight will have been said (0: none lately): it moves after them
    words_end: Callable[[str], float] = lambda callsign: 0.0
    managed: Callable[[set[int]], None] = lambda ids: None  # the object ids that are LocalTC's, each second
    runway_in_use: Callable[[str], str | None] = lambda icao: None  # the departure runway at an airport, by ATC
    # The runway ATC gives one flight there: (icao, landing=, aircraft_type=, lat=, lon=, key=callsign) -> its ident,
    # one of the runways in use for its way, spread over them by its size and where it is.
    runway_for: Callable[..., str | None] = lambda icao, **kw: None
    # The taxiways closed at an airport: (names closed along their length, taxi path indexes closed between two points)
    closed: Callable[[str], tuple[frozenset[str], frozenset[int]]] = lambda icao: (frozenset(), frozenset())
    # The runways in use at an airport are known: False only while its real ATIS is on its way (nobody's given one yet:
    # an American was sent to Phoenix's 08 from the wind, the ATIS twenty seconds later said 25R).
    runways_known: Callable[[str], bool] = lambda icao: True
    # The user's own callsign: the real flight of that number (flying the same route today) isn't shown as well.
    user_callsign: Callable[[], str] = lambda: ""
    # The user arriving: (airport, the runway end ATC gave it), in the air for it; None otherwise. No departure off the
    # other end of that runway towards it (Fort Lauderdale's went off 10L into the user's landing on 28R).
    user_arrival: Callable[[], tuple[str, str] | None] = lambda: None
    # The user's cleared taxi route still ahead of them: (airport, [(lat, lon), ...]), or None. LocalTC's traffic plans
    # its own ways round it (Madrid: an arrival taxied in head-on along it, and stood nose to nose with the user).
    user_taxi: Callable[[], tuple[str, list[tuple[float, float]]] | None] = lambda: None
    # Who gives way on the ground between the user and each of LocalTC's aircraft near them (ground_priority.py),
    # decided by ATC, which tells the pilot: (the aircraft, now) -> {object id: decision}. None: decided here alone
    # (a test, the traffic with no ATC).
    ground_priority: Callable[[list[Mover], float], dict[int, Decision]] | None = None
    # The runway the user is taxiing out to: (airport, runway end), or None. Its line at the holding point counts them.
    user_departure: Callable[[], tuple[str, str] | None] = lambda: None
    user_span: Callable[[], float] = lambda: 36.0  # the user aircraft's wingspan, metres


@dataclass
class Local:
    """A flight LocalTC flies itself for a while (a go-around, a held departure going): where it is and how it's
    moving, carried on a second at a time."""

    lat: float
    lon: float
    alt_ft: float
    hdg: float
    gs_kt: float
    vs_fpm: float
    on_ground: bool
    target_alt: float = 0.0
    target_kt: float = 0.0
    accel: float = 0.0  # knots a second
    rotate_kt: float = 0.0  # lifts off at this speed
    started: float = 0.0
    runway: tuple[str, str] | None = None  # (airport, runway end) it's landing on, or taxiing out to
    follow: Follower | None = None  # rolled out: off the runway and along the taxiways to a stand (or out to a runway)
    owned: bool = False  # LocalTC's from here on (low on final, on the ground): never handed back to the live data
    stage: str = ""  # taxiing out: "push", "start", "taxi", "hold_short", "line_up"
    stage_t: float = 0.0
    push_to: tuple[float, float] | None = None  # where the push back ends (on the taxiway)
    roll_after: float = 0.0  # a departure lined up: rolls from here on (once tower's cleared it on the radio)
    behind: tuple[str, float, float, float] | None = None  # in line: the one ahead, since when, and where it was then
    user_wait_t: float | None = None  # taxiing out: since when it's stood waiting for the user
    rerouted_t: float | None = None  # when it last looked for another way round the user standing in its way
    flare: bool = False  # landing: in the flare
    nose_up_s: float = 0.0  # just landed: the nose held off this many seconds more
    pitch: float = 0.0  # the attitude shown, eased towards what it's doing (rotation, the flare, the nose lowered)
    spoilers: bool = False  # out on the landing roll
    path: list[tuple[float, float]] = field(default_factory=list)  # flying an approach: the points still ahead
    light: bool = False  # a light aircraft: a circuit's approach, and slower
    orbit: float = 0.0  # degrees of a turn round still to go (spaced behind the one ahead, or too high)
    orbits: int = 0
    stretched: bool = False  # its base taken further out to be spaced behind the one ahead
    checked: bool = False  # on its way onto the final: the spacing behind the one ahead looked at
    turn: float = 0.0  # degrees a second it's turning now (its bank)
    tries: int = 0  # approaches flown (sent around: another, up to APPROACH_TRIES)
    rejoin: bool = False  # a departure off ATC's runway, flying to the real one's track
    go_t: float = 0.0  # taxiing out: moves on once its clearance has been heard (the taxi, a crossing, the takeoff)
    crossed: tuple[str, ...] = ()  # the runways it's been cleared across
    runway_t: float = -1e9  # taxiing out: when its runway was last looked at (still one in use)
    no_way_round: bool = False  # looked for another way round the user and found none
    # Getting out of a standoff (``_standoffs``): the step it's on (1 round another way, 2 into a stand, 3 pushed back,
    # 4 taken away), since when, what it's doing ("reroute", "stand", "push"), and from whom ("user" or a plane's key)
    resolve_step: int = 0
    resolve_t: float = 0.0
    resolving: str = ""
    resolve_from: str = ""
    standoff_t: float | None = None  # in a standoff it couldn't get out of, since when
    pull_in: bool = False  # taxiing out, into a stand to let another by: out again from it afterwards
    aside: str = ""  # head on with another of LocalTC's: pulled aside off its way (its key), waiting there till it's by
    made_way_t: float = -1e9  # when it last looked for a way out of another's way
    waiting_for: str = ""  # stopped for: "user", another's key, or "" (what a standoff and a deadlock are found by)
    stopped_t: float | None = None  # stood still (taxiing) since
    luaw: bool = False  # told to line up and wait: its takeoff clearance still to come
    unstuck_t: float = -1e9  # when it last went past one it was stuck behind
    stuck_t: float | None = None  # ... for another of LocalTC's that isn't only waiting its turn, since
    past: dict[str, float] = field(default_factory=dict)  # those it pays no heed to (they were in each other's way), since when
    yielded_t: float | None = None  # since when it's been waiting for the user (ATC's decision): taken away out of sight after long


@dataclass
class Plane:
    key: str  # "live:<hex>" or "parked:<icao>:<spot>"
    request_id: int
    title: str
    livery: str
    callsign: str = ""
    object_id: int | None = None
    flight: Flight | None = None
    used_t: float = 0.0  # the live position last sent
    spot: tuple[str, int] | None = None  # (airport, parking index) it stands on
    mode: str = "live"  # live, parked, hold, go_around, departing
    local: Local | None = None
    turn_dps: float = 0.0
    last_track: tuple[float, float] | None = None  # (track, when): the turn worked out from the next one
    lights: tuple = ()
    squawk_sent: str = ""  # the transponder code the sim was last given for it
    spoilers_shown: bool = False  # what the sim was last told of its spoilers
    ground: tuple[float, float] | None = None  # landing or taking off: the sim's ground under it, its height on its wheels
    gear_told_t: float = -1e9  # when it was last told again that its gear should be down
    gear_tries: int = 0  # ... and how many times
    created_t: float = 0.0
    note: str = ""  # what ATC did with it, said once
    sent: tuple[float, ...] | None = None  # (lat, lon, alt, hdg, gs, vs, turn, when): the last state the bridge has
    reported_at: tuple[float, float] | None = None  # where its reports had it when they last moved ...
    reported_moved_t: float = 0.0  # ... and when: one reported flying but never moving is taken away
    runway: tuple[str, str] | None = None  # (airport, runway end) it was held short of
    give_way_t: float = 0.0  # when it stopped for the user
    gave_way_t: float = -1e9  # when it went on again (not stopped again straight away)
    parked_t: float = 0.0  # when it stopped on its stand (an arrival there goes after PARKED_STAY_S)
    said: set[str] = field(default_factory=set)  # the calls the controllers have made to it
    call_due: dict[str, float] = field(default_factory=dict)  # when each call to it first could have been said
    airborne_seen: bool = False  # seen in the air: an arrival, once down
    arrived: bool = False  # came in here (landed, taxied in, or its route ends here): it stays at its gate a turnaround
    stood_at: tuple[float, float] | None = None  # where the real one stood still at its gate
    left_stand: bool = False  # pushed back off a stand: a departure, never put on one again
    stood_t: float = 0.0  # on its stand, when the real one was last seen standing still (its next move is its push)
    push_due: bool = False  # first heard taxiing out: pushed back as soon as it's made
    departed: bool = False  # took off by LocalTC and handed back to the live data: not an arrival where it took off
    unchosen_t: float | None = None  # since when it's been left out of the flights to show (taken away after a while)
    # Jetways (MSFS 2024): parked by the sim's ATC, whose stand's jetway docks to it; never moved off the place the
    # sim gave it (``sim_at``: lat, lon, heading) but to push, as LocalTC's own copy (``twin_*``) once the jetway's gone
    jetway: bool = False
    located: bool = True  # (a jetway one: where the sim put it known)
    jetway_tried: bool = False  # the sim's ATC couldn't, or put it where it can't stand: no jetway, placed by LocalTC
    asked_t: float = 0.0  # when the sim was asked to park it
    sim_at: tuple[float, float, float] | None = None
    twin_kind: str = ""  # "in": an arrival's copy parked by the sim's ATC; "out": a departure's own, its jetway to go
    twin_request: int = 0
    twin_oid: int | None = None
    twin_t: float = 0.0  # when the copy was asked for (then made)
    twin_stand: int | None = None  # "in": the stand the sim parked the copy on (the arrival's, kept for it)
    jetway_stand: int | None = None  # ... kept for the arrival after its copy's taken its place, until it's on it
    twin_seen_t: float = 0.0  # "in": since when the copy's been shown with the arrival
    jetway_off_t: float = 0.0  # a departure's jetway sent home (its push waits for it)
    jetway_tries: int = 0  # times the sim's ATC was asked again (its pick was where it can't stay)
    held: list[int] = field(default_factory=list)  # ... the ones it parked there, held while it's asked again

    @property
    def live(self) -> bool:
        return self.key.startswith("live:")


def _ga_flight(airline: str, kind: str) -> bool:
    """A private or business flight: no airline's, or a light aircraft or business jet (NetJets' Citations): parked on a
    GA ramp, never at a jetway."""
    return not airline or (kind or "").upper() in GA_ALL


def _airliner(plane: "Plane") -> bool:
    """An airliner, for a jetway: not a light aircraft, business jet or turboprop by its type or model, whatever its
    callsign (one flying under its registration, N9001F's 737, is an airliner all the same)."""
    f = plane.flight
    kind = ((f.type if f is not None else "") or "").upper()
    if not kind and (model := parse_model(plane.title, plane.livery)) is not None:
        kind = model.type.upper()
    return not _light(plane.title) and kind not in GA_ALL and "PASSIVEAIRCRAFT" not in plane.title.upper().replace(" ", "")


def _light(title: str) -> bool:
    """A light aircraft by its title (a Cessna 152/172/182, a Diamond DA20/40/42/62, a Piper): never on a hub's ramp."""
    t = title.upper()
    return any(w in t for w in ("C152", "C172", "C182", "DA20", "DA40", "DA42", "DA62", "DIAMOND", "PIPER",
                                "PA28", "PA-28", "CUB", "SR22", "CIRRUS"))


def _takes_jetway(plane: "Plane") -> bool:
    """An airliner whose model takes a jetway: not a turboprop, a CRJ-700, nor a freighter (``NO_JETWAY_TYPES``)."""
    title = plane.title.upper()
    model = parse_model(plane.title, plane.livery)
    kinds = {(plane.flight.type if plane.flight is not None else "").upper(), model.type.upper() if model is not None else ""}
    return _airliner(plane) and not kinds & NO_JETWAY_TYPES and "CARGO" not in title and "FREIGHT" not in title


class TrafficManager:
    strict = False  # a fault in one part is raised, not passed over (the tests)

    def __init__(self, settings: TrafficSettings | None = None, atc: AtcLink | None = None, *,
                 picker: ModelPicker | None = None, routes: Callable[[str], Any] | None = None,
                 types: Callable[[str], str] | None = None, seed: int = 0) -> None:
        self.s = settings or TrafficSettings()
        self._touch_ground: dict[tuple[str, str], float] = {}  # each runway end's touchdown zone, the sim's ground
        self._failures: Counter[str] = Counter()  # faults met while flying it, each counted
        self._kept_off: dict[str, float] = {}  # live flights taken off the user's runway: not made again until then
        self._no_runway: dict[str, float] = {}  # airports ATC had no runway for: not asked again until then
        self.atc = atc or AtcLink()
        self.picker = picker or ModelPicker()
        self.routes = routes or (lambda callsign: None)
        self.types = types or (lambda hex_: "")
        self.seed = seed
        self.on = True
        self.own: OwnshipState | None = None
        self.flights: dict[str, Flight] = {}  # by hex: the newest position of each
        self.history: dict[str, list[Flight]] = {}  # by hex: its positions over the last few minutes, oldest first
        self._moved_t: dict[str, float] = {}  # by hex: when its reported position last really moved
        # By hex, for the session: when it was first heard, and whether it was ever heard flying or standing on the
        # ground (one moving on the ground without a known route is a departure if it stood first, or was never in the air)
        self._heard_t: dict[str, float] = {}
        self._flew: set[str] = set()
        self._stood: set[str] = set()
        self._reported_t: dict[str, float] = {}  # by hex: its latest report (a stale one re-sent too): what "frozen" is judged by
        self._calls_t: dict[str, float] = {}  # by airport: the last call to one of the real flights there
        # The calls made to each real flight, kept when it's taken away and made again (out of the nearest few, back
        # in): N711UW was cleared to taxi twice, the same long route four minutes apart.
        self._said: dict[str, set[str]] = {}
        self.feed_t = 0.0
        self.source = ""
        self.feed_ok = True
        self.planes: dict[str, Plane] = {}
        self.by_request: dict[int, Plane] = {}
        self.by_object: dict[int, Plane] = {}
        self._twins: dict[int, Plane] = {}  # jetways: a copy being made, by its request
        self._no_jetway: set[str] = set()  # flights the sim's ATC couldn't park: not asked again (UPS291, every few minutes)
        self._twin_objects: dict[int, Plane] = {}  # ... made, by its object id
        self._pending: list[Any] = []  # commands made outside a tick's own lists, sent with the next tick
        from localtc.traffic.vehicles import VehicleFleet

        self.vehicles = VehicleFleet(self)  # the ground vehicles ([traffic] ground_vehicles)
        self._gear_again: list[Plane] = []  # gear seen up that should be down: told again on the next tick
        self.airports: dict[str, Airport] = {}
        self._geometry: dict[str, AirportGeometry] = {}
        self.parked_at: set[str] = set()  # airports filled with parked aircraft
        self._parked_next = 0.0  # when the next parked aircraft may be made
        self.native = 0
        self.native_spots: list[tuple[float, float]] = []  # the sim's own aircraft standing about
        self.recent: deque[str] = deque(maxlen=6)
        self._next_request = FIRST_REQUEST
        self._status_t = -1e9
        self._cards: dict[int, TrafficFlight] = {}  # each aircraft's card as the Live Map was last sent it
        self._first_t: float | None = None
        self._user_runway: tuple[str, str, str] | None = None
        self._user_runway_t = 0.0  # when the user last had a runway
        self._released_t = -1e9  # the last held departure sent on its way
        self._released: dict[str, tuple[float, str]] = {}  # by runway: the last departure sent on its way, and its wake
        self._released_wake = ""  # ... its wake category: the next one waits two minutes behind a heavy
        self._call_t = -1e9  # the last time tower told one to hold short
        self._graphs: dict[str, tuple[tuple, TaxiGraph]] = {}  # airport: (its closures, the graph around them)
        self._own_stand: tuple[float, float] | None = None  # where the user was parked: nobody's put there as they push
        self._counted_t = -1e9  # the last time what the live feed has around was logged
        self.live_limit = min(START_LIVE, self.s.max_live)  # the real flights in the sim at most, by the frame rate
        self._slow = False  # under LOW_FPS at the last look
        self._fps: list[float] = []
        self._fps_start: float | None = None
        self._fps_t, self._fps_high, self._fps_low = 0.0, 0, 0
        self._fps_best = 0.0  # the best window this session, fading slowly
        self._raised_t, self._raise_after = -1e9, 0.0
        self._gates_here = 0  # the gates at the airport being filled (what kind of airport it is)
        self._gate_share: dict[str, float] = {}  # by airport: how busy its gates are this hour (``_plan_parked``)
        self._room_next: dict[str, float] = {}  # by airport: when a filler next gives way to the real ones
        self._static_most: int | None = None  # the parked ones at most while the sim's short of frames (None: as planned)
        self._users_route_seen: tuple | None = None  # the user's taxi route already looked at for those coming down it
        self._ga_standing: Counter = Counter()  # ... and the models on its GA ramps so far
        self._ga_cap = GA_SAME_MODEL  # ... and how many of one model at most
        self._few = False  # the user on the ground with few real flights about (``reach_nm``)
        self._reach = self.s.radius_nm  # how far out the real flights are taken from now (``reach_nm``)
        self._gate_spots: dict[str, frozenset[int]] = {}  # by airport: its airliners' gates (``_gate_like``)
        self._radius_at: dict[tuple[float, float], float] = {}
        self.replays = Replays(self.s.replay_departures)  # real departures replayed where the feed has no ground
        self._replay_next = 0.0  # when the next replayed departure may be made (one at a time, as the parked ones)
        self._arbiter = Arbiter(yield_to_me=self.s.yield_to_me, gap_m=self.s.gap_m)  # with no ATC to say
        self._decisions: dict[int, Decision] = {}  # ... this second's, by object id
        self._user_holding: dict[tuple[str, str], float] = {}  # the user at a runway's holding point: since when
        self._traffic_yield: dict[int, tuple[float, str, str]] = {}  # object id: (stop along its way, from whom, why)
        self._pair_loser: dict[tuple[int, int], int] = {}  # two of LocalTC's in each other's way: the one waiting
        self._standoff_t: dict[tuple[str, str], float] = {}  # two nose to nose, both stopped: since when
        self._junction_xy: dict[str, list[tuple[float, float]]] = {}  # by airport: where three or more taxiways meet
        self._t = 0.0  # this second (``tick``)
        self._junction_cells: dict[str, dict[tuple[int, int], list[tuple[float, float]]]] = {}  # ... the same, by 15 m squares
        # The sim's own on the ground: lat, lon, hdg, gs, object id; and since when each has stood still
        self._native_ground: list[tuple[float, float, float, float, int]] = []
        self._native_still: dict[int, float] = {}
        self._native_air: list[tuple[float, float, float, float]] = []  # the sim's own flying: lat, lon, alt, hdg

    # --- what happens ------------------------------------------------------------------------------------------

    def on_own(self, own: OwnshipState) -> None:
        self.own = own
        if not own.on_ground:
            self._own_stand = None
        elif own.gs_kt < 1 and not own.engine_running:  # (stopped at a hold short with its engines on isn't a stand)
            self._own_stand = (own.lat, own.lon)
        elif self._own_stand is not None and haversine_nm(own.lat, own.lon, *self._own_stand) * M_PER_NM > OWN_STAND_CLEAR_M:
            self._own_stand = None

    def on_feed(self, flights: list[Flight] | None, source: str, now: float) -> None:
        """A new set of live positions (None: no source answered)."""
        self.feed_ok = flights is not None
        if flights is not None:
            self.source = source
            self.feed_t = now
        # (No source answering, all busy: the cruising ones are still carried on below, and the lost let go. Left as
        # they were, every one of them was "stood still in the air" 45 s later, and taken away: over Turkey and Iraq,
        # adsb.lol busy every other minute, "is there really not a single soul in my area?")
        mine = "".join(self.atc.user_callsign().split()).upper()
        # (The real DAL1827 was flying beside the user's DAL1827, and taxied in to a gate at La Guardia.)
        fresh = {f.hex: f for f in flights or () if f.hex and not (mine and "".join(f.callsign.split()).upper() == mine)}
        if flights is not None and self.replays.active and (a := self.airports.get(self.replays.active)) is not None:
            kept = self.replays.observe(list(fresh.values()), (a.icao, a.lat, a.lon, a.elev_ft), self.routes, now)
            fresh = {f.hex: f for f in kept}
        for hex_, f in fresh.items():
            self._reported_t[hex_] = max(self._reported_t.get(hex_, f.t), f.t)
            self._heard_t.setdefault(hex_, now)
            if not f.on_ground:
                self._flew.add(hex_)
            elif f.gs_kt < MOVING_OFF_KT:
                self._stood.add(hex_)
            old = self.flights.get(hex_)
            if old is not None and (stuck(old, f) or _still(old, f)) and self._reckons(hex_, old, f.t):
                f = reckoned(old, f.t)  # out of the receivers' sight in the cruise: on along its track (see ``reckoned``)
            elif old is not None and stuck(old, f):
                continue  # the same spot again, moving: a stale record re-sent (held AAL1138 at 7,000 ft 11 minutes)
            else:
                self._moved_t[hex_] = f.t
            if old is None or f.t > old.t:
                self.flights[hex_] = f
                seen = self.history.setdefault(hex_, [])
                seen.append(f)
                while len(seen) > 2 and now - seen[1].t > HISTORY_S:
                    seen.pop(0)
        for hex_, f in list(self.flights.items()):
            if now - f.t > STALE_S and self._reckons(hex_, f, now):
                self.flights[hex_] = carried = reckoned(f, now)  # gone from the feed altogether, over the sea
                seen = self.history.setdefault(hex_, [])
                seen.append(carried)
                while len(seen) > 2 and now - seen[1].t > HISTORY_S:
                    seen.pop(0)
        for hex_ in [h for h, f in self.flights.items() if now - f.t > LOST_S * 2]:
            del self.flights[hex_]
            self._moved_t.pop(hex_, None)
            self._reported_t.pop(hex_, None)
            self.history.pop(hex_, None)
            self._said.pop(f"live:{hex_}", None)

    def _reckons(self, hex_: str, f: Flight, now: float) -> bool:
        """A flight in the cruise (high, level, at an airliner's speed) whose position stopped: carried on, for
        ``RECKON_MAX_S`` from its last real move. Air Canada Rouge vanished mid-ocean between Florida and San Juan
        ("these planes just be disappearing"): the receivers there are few, and the feed lost it."""
        cruising = not f.on_ground and (f.alt_ft or 0) >= RECKON_FT and abs(f.vs_fpm) < 1000 and f.gs_kt >= 250
        return cruising and now - self._moved_t.get(hex_, f.t) <= RECKON_MAX_S

    def _shown(self, hex_: str, now: float) -> Flight | None:
        """Where a live one is shown now: where it was ``LIVE_DELAY_S`` ago, between the two positions either side
        (its time set to ``now``: nothing to carry on); past the newest (no word for a while), carried on from that.
        None until it's been heard that long."""
        seen = self.history.get(hex_)
        at = now - self.s.live_delay_s
        if not seen or at < seen[0].t:
            return None
        for a, b in zip(seen, seen[1:]):
            if a.t <= at <= b.t:
                k = (at - a.t) / (b.t - a.t) if b.t > a.t else 1.0
                return self._lift(a, b, k, _on_path(a, b, _between(a, b, k, now)))
        last = seen[-1]
        carried = replace(last, t=now - (at - last.t))
        return _on_path(seen[-2], last, carried) if len(seen) > 1 else carried

    def _lift(self, a: Flight, b: Flight, k: float, mid: Flight) -> Flight:
        """Between a report on the ground and one in the air (or the other way): the altitude eased from the field's
        to the reported one, off the ground once above it. Halfway it was on the runway, then 600 ft up at once."""
        if a.on_ground == b.on_ground:
            return mid
        if a.on_ground:  # taking off
            ground = self._pressure_alt(self._elev(a.lat, a.lon))
            alt = ground + ((b.alt_ft if b.alt_ft is not None else ground) - ground) * k
        else:  # landing
            ground = self._pressure_alt(self._elev(b.lat, b.lon))
            alt = (a.alt_ft if a.alt_ft is not None else ground) + (ground - (a.alt_ft if a.alt_ft is not None else ground)) * k
        airborne = alt > ground + 20
        return replace(mid, alt_ft=None if not airborne else alt, on_ground=not airborne)

    def _pressure_alt(self, true_ft: float) -> float:
        """The sim's altitude as a pressure altitude (``_true_alt`` the other way)."""
        return true_ft - (self._true_alt(true_ft) - true_ft)

    def on_airport(self, airport: Airport) -> None:
        icao = airport.icao.upper()
        old = self.airports.get(icao)
        self.airports[icao] = airport
        for cache in (self._geometry, self._gate_spots, self._junction_xy, self._junction_cells):
            cache.pop(icao, None)
        for key in [k for k in self._graphs if k == icao or k.startswith(f"{icao}:")]:
            del self._graphs[key]  # (by the wingspan they're for: "KPHX:36")
        if old is not None and old.parking != airport.parking and airport.parking:
            # The scenery's layout fetched again and changed (an add-on installed since it was cached): each of
            # LocalTC's there kept on the stand nearest where its own was.
            def nearest(index: int) -> int:
                was = old.parking[index]
                return min(range(len(airport.parking)),
                           key=lambda i: (airport.parking[i].lat - was.lat) ** 2 + (airport.parking[i].lon - was.lon) ** 2)
            for plane in self.planes.values():
                if plane.spot is not None and plane.spot[0] == icao and 0 <= plane.spot[1] < len(old.parking):
                    plane.spot = (icao, nearest(plane.spot[1]))
                if plane.twin_stand is not None and plane.local is not None and plane.local.runway \
                        and plane.local.runway[0] == icao and 0 <= plane.twin_stand < len(old.parking):
                    plane.twin_stand = nearest(plane.twin_stand)
                if plane.jetway_stand is not None and plane.local is not None and plane.local.runway \
                        and plane.local.runway[0] == icao and 0 <= plane.jetway_stand < len(old.parking):
                    plane.jetway_stand = nearest(plane.jetway_stand)

    def on_models(self, models: list[tuple[str, str]]) -> None:
        self.picker = ModelPicker(list(models))

    def on_assigned(self, ev: AiObjectAssigned, now: float) -> list[Any]:
        if (made := self.vehicles.on_assigned(ev.request_id, ev.object_id)) is not None:
            return made
        if (twin := self._twins.pop(ev.request_id, None)) is not None:
            return self._twin_made(twin, ev.request_id, ev.object_id, now)
        plane = self.by_request.pop(ev.request_id, None)
        if plane is None:
            return []
        if self.planes.get(plane.key) is not plane:  # taken away while it was being made
            return [RemoveAiAircraft(object_id=ev.object_id)]
        plane.object_id = ev.object_id
        self.by_object[ev.object_id] = plane
        out: list[Any] = self._idents(plane, ev.object_id)
        if plane.jetway and not plane.located:
            return out  # where the sim's ATC parked it: its place comes next (``on_parked_by_sim``), never moved off it
        out += self._track(plane, now)  # from where it was made (the bridge holds it there): eased, not jumped
        return out

    def _idents(self, plane: Plane, object_id: int) -> list[Any]:
        """Who it is, for ATC (and the map): the airline's code and number, or a registration."""
        out: list[Any] = []
        if plane.callsign:
            # Who it is, for ATC (and the map): the airline's code and number, or a registration.
            out += [SetAiVar(object_id=object_id, name="ATC ID", text=plane.callsign[:9])]
            if plane.flight is not None and plane.flight.airline:
                # The airline as it's said ("United", as the sim's own traffic carries it: not "UAL"), and its number
                parts = airlines.split(plane.callsign)
                said, number = (parts[1], parts[2]) if parts is not None else (plane.flight.airline, plane.callsign[3:])
                out += [SetAiVar(object_id=object_id, name="ATC AIRLINE", text=said),
                        SetAiVar(object_id=object_id, name="ATC FLIGHT NUMBER", text=number)]
        return out

    # --- jetways (MSFS 2024) ----------------------------------------------------------------------------------

    def _wants_jetway(self, plane: Plane, icao: str, index: int) -> bool:
        """At a jetway gate, an airliner: parked by the sim's ATC so the jetway docks (``[traffic] jetways``)."""
        airport = self.airports.get(icao)
        if not self.s.jetways or plane.jetway_tried or plane.key in self._no_jetway or airport is None \
                or not 0 <= index < len(airport.parking):
            return False
        return (airport.parking[index].kind.startswith("gate") or index in self._gate_like(icao)) and _takes_jetway(plane)

    def _gate_spawn(self, plane: Plane, icao: str, index: int, tail: str, now: float) -> SpawnAiAircraft:
        """It made on its stand: by the sim's ATC where its jetway can come (on the stand the sim picks, learned from
        where it puts it), else by LocalTC where it's meant to be."""
        airport = self.airports[icao]
        p = airport.parking[index]
        jetway = self._wants_jetway(plane, icao, index)
        plane.jetway, plane.located, plane.asked_t = jetway, not jetway, now
        return SpawnAiAircraft(request_id=plane.request_id, kind="parked_atc" if jetway else "parked", title=plane.title,
                               livery=plane.livery, tail=tail, lat=p.lat, lon=p.lon, alt_ft=airport.elev_ft,
                               heading=p.heading_true, on_ground=True, airport=icao if jetway else "")

    def on_ground_under(self, ev: AiGround) -> None:
        """The sim's ground under one coming down or rolling on a runway, kept for the runway too: the next one to land
        on it knows how high it is from the start."""
        plane = next((p for p in self.planes.values() if p.object_id == ev.object_id), None)
        if plane is None:
            return
        plane.ground = (ev.ground_ft, ev.rest_ft)
        loc = plane.local
        if loc is None or loc.runway is None or (geo := self._geo(loc.runway[0])) is None \
                or (end := geo.end(loc.runway[1])) is None or geo.runway_at(loc.lat, loc.lon) is not end.runway:
            return
        if math.dist(geo.xy(loc.lat, loc.lon), end.threshold) < TOUCH_ZONE_M and self._dist_nm(loc.lat, loc.lon) < TRUE_GROUND_NM:
            self._touch_ground[(geo.icao, end.ident)] = ev.ground_ft

    def _floor_ft(self, plane: Plane, geo: AirportGeometry, end: Any, before_m: float) -> float:
        """The altitude its wheels are on the runway at, where it's coming down on ``end``: the sim's ground under it
        once it's over the runway, else what the last one there found, the user's own, or the airport data's, and the
        model's height on its wheels. Dubai's 30L was 20 ft in the data and 52 in the sim: a 777 flew into the runway at
        its approach's rate, no flare, and came up out of it level."""
        ground, rest = plane.ground or (None, None)
        if rest is None:
            rest = (self._span(plane) or 36.0) * REST_OF_SPAN
        own = self.own
        if ground is not None and before_m < 30.0:
            return ground + rest
        key = (geo.icao, end.ident)
        if key not in self._touch_ground and own is not None and own.on_ground \
                and math.dist(geo.xy(own.lat, own.lon), end.threshold) < USER_GROUND_M:
            return own.alt_msl_ft - own.alt_agl_ft + rest
        return self._touch_ground.get(key, end.runway.runway.elev_ft or geo.airport.elev_ft) + rest

    def on_parked_by_sim(self, ev: AiParkedBySim, now: float) -> list[Any]:
        """Where the sim's ATC parked one of LocalTC's (or an arrival's copy): its stand, whose jetway comes."""
        if (twin := self._twin_objects.get(ev.object_id)) is not None:
            return self._twin_parked(twin, ev, now)
        plane = self.by_object.get(ev.object_id)
        if plane is None or not plane.jetway or plane.located:
            return []
        if not ev.by_sim:  # (MSFS 2020: where LocalTC meant it to be)
            plane.jetway, plane.located, plane.jetway_tried = False, True, True
            return self._track(plane, now)
        return self._stood_by_sim(plane, ev.lat, ev.lon, ev.hdg, now)

    def _sim_stand(self, icao: str, lat: float, lon: float) -> tuple[int, float] | None:
        """The stand the sim parked one on at ``icao``: (its index, metres from its point), None with none near."""
        airport = self.airports.get(icao)
        if airport is None or not airport.parking:
            return None
        here = min(range(len(airport.parking)),
                   key=lambda i: haversine_nm(lat, lon, airport.parking[i].lat, airport.parking[i].lon))
        stand = airport.parking[here]
        m = haversine_nm(lat, lon, stand.lat, stand.lon) * M_PER_NM
        return (here, m) if m <= max(stand.radius_m, JETWAY_STAND_M) else None

    def _stand_free_for(self, plane: Plane, icao: str, index: int) -> bool:
        """Nobody else of LocalTC's on it or kept for it (made, or about to be), nor the user's gate, the user's way in,
        or by the user."""
        lat, lon = self._spot_latlon((icao, index))
        # Any stand the sim's ATC picks, a gate or not: Helsinki's remote PARKING 804 and 801 came first for every
        # Finnair, and turning them down cost two more of it each time (at a remote stand: no jetway, as real). Its
        # own size rules decide what fits: by the scenery's radii LAX's gates 31 to 84 (16 m) took no 737 and its
        # heavy gates (30 m) no A350, and every one of them was turned down five times.
        stand = self.airports[icao].parking[index]
        if not stand.kind.startswith(("gate", "ramp")) or self._spot_wanted_now((icao, index)):
            return False
        if self.own is not None and haversine_nm(lat, lon, self.own.lat, self.own.lon) * M_PER_NM < CLEAR_OF_USER_M:
            return False
        return not any(p is not plane and (p.spot == (icao, index) and p.object_id is not None
                                           or p.jetway_stand == index and p.local is not None and p.local.runway
                                           and p.local.runway[0] == icao)
                       for p in self.planes.values())

    def _stood_by_sim(self, plane: Plane, lat: float, lon: float, hdg: float, now: float) -> list[Any]:
        """An airliner the sim's ATC parked (its jetway coming): the stand it's on becomes its spot. One the sim put
        where another of LocalTC's is, on the user's gate or by them, or on no stand: taken away and made again by
        LocalTC on its own spot, with no jetway."""
        plane.located = True
        icao = plane.spot[0] if plane.spot is not None else ""
        got = self._sim_stand(icao, lat, lon) if icao else None
        if got is None or not self._stand_free_for(plane, icao, got[0]):
            where = self.airports[icao].parking[got[0]].name if got is not None else "no stand"
            if plane.jetway_tries < JETWAY_TRIES and plane.object_id is not None:
                # Held there (the sim counts it, and picks another stand next), and asked again
                plane.jetway_tries += 1
                plane.held.append(plane.object_id)
                self.by_object.pop(plane.object_id, None)
                self._twin_objects[plane.object_id] = plane  # (not the sim's own traffic meanwhile)
                plane.object_id, plane.request_id = None, self._request()
                self.by_request[plane.request_id] = plane
                log.info("Traffic: the sim parked %s at %s, where it can't stay: asked again",
                         plane.callsign or plane.title, where)
                return [self._gate_spawn(plane, icao, plane.spot[1], self._tail(plane), now)]
            log.info("Traffic: the sim parked %s at %s, where it can't stay: %s", plane.callsign or plane.title, where,
                     "not made" if plane.key.startswith("parked:") else "made again by LocalTC, without a jetway")
            return self._unheld(plane) + self._unjetway(plane)
        index = got[0]
        for other in self.planes.values():  # one still to be made there: it takes this one's spot instead
            if other is not plane and other.spot == (icao, index):
                other.spot = plane.spot
        plane.spot, plane.sim_at = (icao, index), (lat, lon, hdg)
        plane.sent = (lat, lon, self._elev(lat, lon), hdg, 0.0, 0.0, 0.0, now)
        if plane.flight is not None:
            plane.flight = replace(plane.flight, lat=lat, lon=lon, track=hdg)
        self._did(f"{plane.callsign or plane.title} parked by the sim at "
                  f"{self.airports[icao].parking[index].name.title()}, its jetway coming")
        return self._unheld(plane) + self._lights(plane, on_ground=True, gs=0.0, agl=0.0, parked=True)

    def _unheld(self, plane: Plane) -> list[Any]:
        """The ones the sim parked where they couldn't stay, held while it was asked again: taken away."""
        out = [RemoveAiAircraft(object_id=oid) for oid in plane.held]
        for oid in plane.held:
            self._twin_objects.pop(oid, None)
        plane.held = []
        return out

    @staticmethod
    def _tail(plane: Plane) -> str:
        f = plane.flight
        return ((f.registration or plane.callsign) if f is not None else plane.callsign)[:9]

    def _unjetway(self, plane: Plane) -> list[Any]:
        """The sim's ATC couldn't park it where it can stay: taken away and made again by LocalTC on its own spot."""
        out: list[Any] = []
        if plane.object_id is not None:
            out.append(RemoveAiAircraft(object_id=plane.object_id))
            self.by_object.pop(plane.object_id, None)
        self.by_request.pop(plane.request_id, None)
        plane.object_id, plane.jetway, plane.located, plane.jetway_tried = None, False, True, True
        plane.sim_at, plane.lights, plane.squawk_sent = None, (), ""
        self._no_jetway.add(plane.key)
        if plane.spot is None or plane.spot[0] not in self.airports or plane.key.startswith("parked:"):
            # (one made to fill the gates: none without its jetway, nor in the sim's way for the next)
            self.planes.pop(plane.key, None)
            return out
        plane.request_id = self._request()
        self.by_request[plane.request_id] = plane
        icao, index = plane.spot
        p = self.airports[icao].parking[index]
        plane.sent = (p.lat, p.lon, self.airports[icao].elev_ft, p.heading_true, 0.0, 0.0, 0.0, plane.sent[7] if plane.sent else 0.0)
        tail = ((plane.flight.registration or plane.callsign) if plane.flight is not None else plane.callsign)[:9]
        return out + [SpawnAiAircraft(request_id=plane.request_id, kind="parked", title=plane.title, livery=plane.livery,
                                      tail=tail, lat=p.lat, lon=p.lon, alt_ft=self.airports[icao].elev_ft,
                                      heading=p.heading_true, on_ground=True)]

    def _jetway_waits(self, now: float) -> list[Any]:
        """The sim's ATC silent on one it was asked to park (no stand it would give): made by LocalTC instead."""
        out: list[Any] = []
        for plane in list(self.planes.values()):
            if plane.jetway and not plane.located and now - plane.asked_t > JETWAY_WAIT_S:
                log.info("Traffic: the sim never parked %s: made by LocalTC, without a jetway", plane.callsign or plane.title)
                out += self._unheld(plane) + self._unjetway(plane)
            if plane.twin_kind and plane.twin_oid is None and now - plane.twin_t > JETWAY_WAIT_S:
                self._twins.pop(plane.twin_request, None)
                self._twin_clear(plane)
                plane.jetway_tried = True
        return out

    def _twin_made(self, plane: Plane, request_id: int, object_id: int, now: float) -> list[Any]:
        """A copy of one of LocalTC's (for its jetway) made: an arrival's, parked by the sim's ATC, waits for where; a
        departure's own is held where the bridge made it, beside the one it replaces."""
        if self.planes.get(plane.key) is not plane or plane.twin_request != request_id or not plane.twin_kind:
            return [RemoveAiAircraft(object_id=object_id)]
        plane.twin_oid, plane.twin_t = object_id, now
        self._twin_objects[object_id] = plane
        out = self._idents(plane, object_id)
        if plane.twin_kind == "out":
            out.append(AiLights(object_id=object_id, gear_down=True, nav=True, logo=self._night()))
        return out

    def _twin_clear(self, plane: Plane) -> list[Any]:
        out: list[Any] = []
        if plane.twin_oid is not None:
            self._twin_objects.pop(plane.twin_oid, None)
            out.append(RemoveAiAircraft(object_id=plane.twin_oid))
        self._twins.pop(plane.twin_request, None)
        plane.twin_kind, plane.twin_request, plane.twin_oid, plane.twin_stand, plane.twin_seen_t = "", 0, None, None, 0.0
        if not plane.jetway:
            plane.jetway_stand = None  # (given up: no stand kept for it)
        return out

    def _ask_jetway_in(self, plane: Plane, geo: AirportGeometry, now: float) -> None:
        """An arrival LocalTC landed near the user: a copy of it asked of the sim's ATC, parked on the stand the sim picks
        (its jetway's), then shown with it and taking its place; the arrival taxies in to that stand."""
        f = plane.flight
        if not self.s.jetways or plane.jetway_tried or plane.twin_kind or plane.object_id is None or self.own is None \
                or not _takes_jetway(plane) or haversine_nm(self.own.lat, self.own.lon, geo.airport.lat, geo.airport.lon) > JETWAY_NEAR_NM:
            return
        plane.twin_kind, plane.twin_request, plane.twin_t = "in", self._request(), now
        self._twins[plane.twin_request] = plane
        lat, lon, alt, hdg = plane.sent[:4] if plane.sent else (geo.airport.lat, geo.airport.lon, geo.airport.elev_ft, 0.0)
        tail = ((f.registration or plane.callsign) if f is not None else plane.callsign)[:9]
        self._pending.append(SpawnAiAircraft(request_id=plane.twin_request, kind="parked_atc", title=plane.title,
                                             livery=plane.livery, tail=tail, lat=lat, lon=lon, alt_ft=alt, heading=hdg,
                                             on_ground=True, airport=geo.icao))

    def _twin_parked(self, plane: Plane, ev: AiParkedBySim, now: float) -> list[Any]:
        """An arrival's copy parked by the sim's ATC: its stand kept for the arrival, and the copy taken at once to where
        the arrival is, shown with it (the same model, the same place) until it's loaded and takes its place."""
        loc = plane.local
        icao = loc.runway[0] if loc is not None and loc.runway else ""
        got = self._sim_stand(icao, ev.lat, ev.lon) if icao and ev.by_sim else None
        if self.planes.get(plane.key) is not plane or plane.twin_kind != "in" or plane.object_id is None or loc is None \
                or got is None or not self._stand_free_for(plane, icao, got[0]):
            plane.jetway_tried = True
            return self._twin_clear(plane)
        plane.twin_stand, plane.jetway_stand = got[0], got[0]
        plane.sim_at, plane.twin_seen_t = (ev.lat, ev.lon, ev.hdg), now
        if loc.follow is not None and loc.follow.spot != got[0]:
            self._to_twin_stand(plane, loc)
        self._end_where_sim_parks(plane, loc)
        sent = plane.sent or (loc.lat, loc.lon, loc.alt_ft, loc.hdg, loc.gs_kt, 0.0, 0.0, now)
        out: list[Any] = [AiTrack(object_id=ev.object_id, lat=sent[0], lon=sent[1], alt_ft=sent[2], hdg=sent[3],
                                  gs_kt=sent[4], vs_fpm=sent[5], turn_dps=sent[6], on_ground=loc.on_ground, blend_s=0.0,
                                  sunk_ft=TWIN_SUNK_FT)]
        if plane.lights:
            gear, landing, taxi, beacon, strobe, nav, logo = plane.lights
            out.append(AiLights(object_id=ev.object_id, gear_down=gear, landing=landing, taxi=taxi, beacon=beacon,
                                strobe=strobe, nav=nav, logo=logo, engines=beacon))
        self._did(f"{plane.callsign or 'An arrival'} given {self.airports[icao].parking[got[0]].name.title()} by the "
                  f"sim's ATC, its jetway waiting")
        return out

    @staticmethod
    def _end_where_sim_parks(plane: Plane, loc: Local) -> None:
        """Its way in ending where the sim's ATC parked its copy (a few metres off the stand's point), not the stand's
        point: stopped there, it was eased back to the copy's place, Madrid's Wizz rolling backwards twice."""
        follow, at = loc.follow, plane.sim_at
        if follow is None or at is None or follow.spot is None or follow.spot != plane.jetway_stand \
                or not follow.points:
            return
        end = follow.points[-1]
        if haversine_nm(end[0], end[1], at[0], at[1]) * M_PER_NM < SIM_PARK_OFF_M:
            follow.points[-1] = (at[0], at[1])

    def _to_twin_stand(self, plane: Plane, loc: Local) -> None:
        """Already on its way in to another stand: to the one the sim gave its copy instead."""
        icao = loc.runway[0]
        geo, graph = self._geo(icao), self._graph(icao, self._span(plane))
        if geo is None or graph is None:
            return
        with self._round_users_route(geo, graph):
            got = taxi_in_path(geo, graph, loc.lat, loc.lon, loc.hdg, plane.twin_stand)
        if got is None:
            return
        points, exit_index = got
        on_runway = loc.follow.index <= loc.follow.exit_index
        loc.follow = Follower(points, gs_kt=loc.gs_kt, exit_index=exit_index if on_runway else -1,
                              spot=plane.twin_stand, index=1, last_hdg=loc.hdg, wheelbase_m=self._wheelbase(plane))
        plane.spot = (icao, plane.twin_stand)

    def _twins_due(self, now: float) -> list[Any]:
        """An arrival's copy loaded beside it: the arrival's own taken away, the copy (with its jetway) is it now."""
        out: list[Any] = []
        for plane in list(self.planes.values()):
            if plane.twin_kind != "in" or plane.twin_oid is None or plane.twin_stand is None \
                    or now - plane.twin_seen_t < TWIN_LOAD_S or plane.object_id is None:
                continue
            if plane.local is not None and plane.local.on_ground and self._speed(plane.local) > TWIN_SWAP_KT \
                    and now - plane.twin_seen_t < TWIN_LONGEST_S:
                continue  # (as it slows: swapped at 130 knots, one was seen beside the other)
            out.append(RemoveAiAircraft(object_id=plane.object_id))
            self.by_object.pop(plane.object_id, None)
            self._twin_objects.pop(plane.twin_oid, None)
            plane.object_id = plane.twin_oid
            self.by_object[plane.object_id] = plane
            plane.jetway, plane.located = True, True
            plane.twin_kind, plane.twin_request, plane.twin_oid, plane.twin_seen_t = "", 0, None, 0.0
            plane.squawk_sent = ""  # (told again)
        return out

    def _mirrored(self, out: list[Any]) -> list[Any]:
        """What's sent to an arrival with a copy shown beside it, sent to the copy too (the two as one)."""
        pairs = {p.object_id: p.twin_oid for p in self.planes.values()
                 if p.twin_kind == "in" and p.twin_oid is not None and p.twin_stand is not None and p.object_id is not None}
        if not pairs:
            return out
        # (The copy under the ground while its model loads, up as the arrival's own goes: the two side by side on the runway
        # were "a duplicate Swiss".)
        more = [struct_replace(c, object_id=pairs[c.object_id], **({"sunk_ft": TWIN_SUNK_FT} if isinstance(c, AiTrack) else {}))
                for c in out if isinstance(c, (AiTrack, AiLights, SetAiVar)) and getattr(c, "object_id", None) in pairs]
        return out + more

    def _jetway_back(self, plane: Plane, now: float) -> list[Any] | None:
        """A departure at a jetway, about to push: LocalTC's own copy made beside it, then the sim's taken away (its
        jetway goes home with it) and the push waits for the jetway. None: done, push."""
        if plane.jetway and not plane.twin_kind:
            at = plane.sim_at
            if at is None:
                lat, lon = self._spot_latlon(plane.spot)
                at = (lat, lon, self._spot_heading(plane.spot))
            plane.twin_kind, plane.twin_request, plane.twin_t = "out", self._request(), now
            self._twins[plane.twin_request] = plane
            f = plane.flight
            tail = ((f.registration or plane.callsign) if f is not None else plane.callsign)[:9]
            return [SpawnAiAircraft(request_id=plane.twin_request, kind="parked", title=plane.title, livery=plane.livery,
                                    tail=tail, lat=at[0], lon=at[1], alt_ft=self._elev(at[0], at[1]), heading=at[2],
                                    on_ground=True)]
        if plane.jetway and plane.twin_kind == "out":
            if plane.twin_oid is None or now - plane.twin_t < TWIN_LOAD_S:
                return []  # (being made, or loading)
            out: list[Any] = [RemoveAiAircraft(object_id=plane.object_id)]
            self.by_object.pop(plane.object_id, None)
            self._twin_objects.pop(plane.twin_oid, None)
            plane.object_id = plane.twin_oid
            self.by_object[plane.object_id] = plane
            plane.jetway, plane.jetway_off_t, plane.lights, plane.squawk_sent = False, now, (), ""
            plane.twin_kind, plane.twin_request, plane.twin_oid = "", 0, None
            self._did(f"{plane.callsign or 'A departure'}'s jetway going back before its push")
            return out + self._lights(plane, on_ground=True, gs=0.0, agl=0.0, parked=True)
        if plane.jetway_off_t and now - plane.jetway_off_t < JETWAY_OFF_S:
            return []
        return None

    def _gear_seen(self, snap: TrafficSnapshot) -> None:
        """The gear as the sim shows it, against what it should be: one meant to be down and isn't is told again, until it is.
        Once wasn't always enough, a command sent as it spawned going nowhere, and it taxied with its wheels up from then on."""
        for target in snap.targets:
            plane = self.by_object.get(target.object_id)
            if plane is None or target.gear >= GEAR_DOWN or not (target.on_ground or (plane.lights and plane.lights[0])):
                continue
            if "passiveaircraft" in plane.title.lower().replace(" ", "") or plane.gear_tries >= GEAR_TRIES:
                continue
            if snap.t - plane.gear_told_t >= GEAR_AGAIN_S:
                plane.gear_tries += 1
                if plane.gear_told_t < 0:
                    log.info("Traffic: %s (%s) has its gear up on the way down or on the ground: told again", plane.callsign or "An aircraft", plane.title)
                plane.gear_told_t = snap.t
                self._gear_again.append(plane)

    def on_snapshot(self, snap: TrafficSnapshot) -> None:
        """The sim's traffic: anything not LocalTC's is the sim's own (it should be off while this is on)."""
        self._gear_seen(snap)
        others = [t for t in snap.targets if t.object_id not in self.by_object and t.object_id not in self._twin_objects]
        self.native = sum(1 for t in others if t.gs_kt > 1.0 or not t.on_ground)
        self.native_spots = [(t.lat, t.lon) for t in others if t.on_ground]
        # (where the sim's own are on the ground, moving or not: LocalTC's never taxi into them)
        self._native_ground = [(t.lat, t.lon, t.hdg_true, t.gs_kt, t.object_id) for t in others if t.on_ground]
        self._native_air = [(t.lat, t.lon, t.alt_ft, t.hdg_true) for t in others if not t.on_ground]

    def set_on(self, on: bool) -> list[Any]:
        """Switched on or off from the app: off takes every aircraft of LocalTC's away at once."""
        self.on = on
        if on:
            return []
        out = [RemoveAiAircraft(object_id=p.object_id) for p in self.planes.values() if p.object_id is not None]
        out += [RemoveAiAircraft(object_id=oid) for oid in self._twin_objects]
        out += self.vehicles.clear()
        self._twins.clear()
        self._twin_objects.clear()
        self.planes.clear()
        self.by_object.clear()
        self.by_request.clear()
        self.parked_at.clear()
        return out

    # --- every second ------------------------------------------------------------------------------------------

    def set_scope(self, on: bool, *, static_only: bool, beside_network: bool) -> list[Any]:
        """On or off, and what of it is flown (beside a network: all of it, or only the parked ones). What it is
        changing in flight, everything goes and comes back as it is now."""
        out: list[Any] = []
        if (static_only, beside_network) != (self.s.static_only, self.s.beside_network):
            out += self.set_on(False)
            self.s = replace(self.s, static_only=static_only, beside_network=beside_network)
        return out + self.set_on(on)

    def _give_stands(self, now: float) -> list[Any]:
        """A pilot of the network on a stand, or taxiing onto it, where one is only parked to fill it: that one goes
        (they don't see it, and it can't make room for them). One not made yet isn't made there."""
        out: list[Any] = []
        if not self._native_ground:
            return out
        for plane in [p for p in self.planes.values() if self._extra(p) and p.spot is not None]:
            lat, lon = self._spot_latlon(plane.spot)
            near = self._stand_radius(lat, lon) + NETWORK_STAND_M
            for a, b, hdg, gs, _ in self._native_ground:
                d = haversine_nm(lat, lon, a, b) * M_PER_NM
                if d < near or (d < NETWORK_ONTO_M and 1.0 < gs < 30.0
                                and abs((bearing_deg(a, b, lat, lon) - hdg + 180) % 360 - 180) < NETWORK_ONTO_DEG):
                    if plane.object_id is not None:
                        self._did(f"A parked {plane.title} made room for a pilot of the network")
                    out += self._remove(plane)
                    break
        return out

    def _gear_commands(self) -> list[Any]:
        out: list[Any] = []
        for plane in self._gear_again:
            if plane.object_id is None:
                continue
            gear, landing, taxi, beacon, strobe, nav, logo = plane.lights or (True, False, False, False, False, False, False)
            out.append(AiLights(object_id=plane.object_id, gear_down=True, landing=landing, taxi=taxi, beacon=beacon, strobe=strobe, nav=nav,
                                logo=logo, engines=beacon))
            out += [SetAiVar(object_id=plane.object_id, name="GEAR HANDLE POSITION", unit="Bool", value=1.0)]
            out += [SetAiVar(object_id=plane.object_id, name=f"GEAR {leg} POSITION", unit="percent over 100", value=1.0) for leg in ("CENTER", "LEFT", "RIGHT")]
        self._gear_again.clear()
        return out

    def tick(self, now: float) -> list[Any]:
        if not self.on or self.own is None:
            return []
        self._t = now
        out: list[Any] = self._gear_commands() + self._pending
        self._pending = []
        # Each part on its own: one that fails is passed over for this second, and the rest of the traffic flies on. (A
        # type with no wingspan listed, met taking one new flight on, stopped every aircraft there was for twenty minutes.)
        out += self._part(self._jetway_waits, now)
        out += self._part(self._twins_due, now)
        if self.s.static_only:
            self._first_t = now if self._first_t is None else self._first_t  # (the first lot anywhere, later ones unseen)
        else:
            out += self._part(self.vehicles.tick, now, self._vehicles_at() if self.s.ground_vehicles else "")
            out += self._part(self._live, now)
            out += self._part(self._replay, now)
        if self.s.beside_network:
            out += self._part(self._give_stands, now)
        if self.s.parked or self.s.gates != "none":
            out += self._part(self._parked, now)
        out += self._part(self._dedupe)
        out += self._part(self._clear_reserved)
        self._part(self._native_watch, now)
        self.atc.managed({p.object_id for p in self.planes.values() if p.object_id is not None} | set(self._twin_objects))
        self.atc.statics({p.object_id for p in self.planes.values() if p.object_id is not None and self._extra(p)})
        if self.s.atc_control:
            out += self._part(self._atc, now)
        self._part(self._decide_ground, now)
        self._part(self._decide_traffic, now)
        self._part(self._unstick, now)
        out += self._part(self._standoffs, now)
        out += self._part(self._local, now)
        if now - self._status_t >= STATUS_EVERY_S:
            self._status_t = now
            out.append(self.status(now))
            if (cards := self.cards(now)) is not None:
                out.append(cards)
        out, self._pending = out + self._pending, []
        return self._mirrored(out)

    def _part(self, part: Callable[..., Any], *args: Any) -> list[Any]:
        """One part of the second's work: what it wants done in the sim, nothing when it fails (logged in full once for
        each fault, then counted)."""
        if self.strict:
            return part(*args) or []
        try:
            return part(*args) or []
        except Exception as exc:  # noqa: BLE001 - one part failing must never stop the others
            self._failed(getattr(part, "__name__", "part"), exc)
            return []

    def _failed(self, what: str, exc: Exception) -> None:
        key = f"{what}: {type(exc).__name__}: {exc}"
        self._failures[key] += 1
        if self._failures[key] == 1:
            log.error("Traffic: something went wrong (%s); the rest of it carries on", key, exc_info=exc)
        elif self._failures[key] % 100 == 0:
            log.info("Traffic: %s, %d times now", key, self._failures[key])

    def cards(self, now: float) -> LocalTrafficFlights | None:
        """What the Live Map's card says of each of LocalTC's aircraft (its model and livery, where it's flying from and
        to, what it's doing, its runway, stand and squawk), the ones changed since last time; None: nothing has."""
        cards = {p.object_id: self._card(p, now) for p in self.planes.values() if p.object_id is not None}
        changed = tuple(c for k, c in cards.items() if self._cards.get(k) != c)
        gone = tuple(k for k in self._cards if k not in cards)
        self._cards = cards
        if not changed and not gone:
            return None
        return LocalTrafficFlights(t=self.own.t if self.own else now, flights=changed, gone=gone)

    def _card(self, plane: Plane, now: float) -> TrafficFlight:
        route = self.routes(plane.callsign) if plane.callsign else None
        loc, f = plane.local, plane.flight
        runway = (loc.runway if loc is not None and loc.runway else None) or plane.runway
        parking = ""
        if plane.spot is not None and (airport := self.airports.get(plane.spot[0])) is not None \
                and 0 <= plane.spot[1] < len(airport.parking):
            parking = " ".join(w.capitalize() if w.isalpha() else w for w in airport.parking[plane.spot[1]].name.split())
        kind = (f.type if f is not None else "") or plane.title
        origin, destination = getattr(route, "origin", "") or "", getattr(route, "destination", "") or ""
        state = self._state_word(plane)
        # Where LocalTC is landing it or taking it off from, over what the route database says: SWT223's route was
        # Palma to Barcelona, and its card said Barcelona as it rolled out on Madrid's 32R.
        here = (runway[0] if runway else "") or (plane.spot[0] if plane.spot is not None else "")
        if here and state in ("STATE_LANDING", "STATE_LANDING_ROLLOUT", "STATE_TAXI_TO_PARKING") and destination != here:
            origin, destination = ("" if origin == here else origin), here
        elif here and state in ("STATE_PUSH_BACK_BEGIN", "STATE_TAXI_FOR_TAKEOFF", "STATE_TAXI_ONTO_RUNWAY",
                                "STATE_TAKEOFF") and origin != here:
            origin, destination = here, ("" if destination == here else destination)
        return TrafficFlight(object_id=plane.object_id or 0, title=plane.title, livery=plane.livery,
                             origin=origin, destination=destination,
                             state=state, runway=runway[1] if runway else "", parking=parking,
                             heavy=wake_category(kind) in ("H", "J"),
                             squawk=int(plane.squawk_sent) if plane.squawk_sent.isdigit() else 0)

    @staticmethod
    def _state_word(plane: Plane) -> str:
        """What one of LocalTC's aircraft is doing, in the sim AI's state words (``atc_core.sim_flights.stage`` reads
        both): at its stand, pushing, taxiing out or in, lining up, rolling, flying, landing."""
        loc, f = plane.local, plane.flight
        if plane.mode == "parked":
            return "STATE_SLEEP"
        stage = loc.stage if loc is not None else ""
        if stage in ("push", "start"):
            return "STATE_PUSH_BACK_BEGIN"
        if stage in ("taxi", "hold_short"):
            return "STATE_TAXI_FOR_TAKEOFF"
        if stage == "line_up":
            return "STATE_TAXI_ONTO_RUNWAY"
        on_ground = loc.on_ground if loc is not None else (f.on_ground if f is not None else True)
        gs = loc.gs_kt if loc is not None else (f.gs_kt if f is not None else 0.0)
        if on_ground:
            if plane.airborne_seen or plane.arrived:
                return "STATE_LANDING_ROLLOUT" if gs > 40 else "STATE_TAXI_TO_PARKING"
            if gs > 40:
                return "STATE_TAKEOFF"
            return "STATE_TAXI_FOR_TAKEOFF" if gs > 1 or plane.left_stand else "STATE_SLEEP"
        if plane.mode != "go_around" and loc is not None and loc.runway is not None and not plane.departed \
                and loc.vs_fpm <= 0:
            return "STATE_LANDING"
        return "STATE_ENROUTE_AS_FILED"

    def status(self, now: float) -> TrafficControlStatus:
        live = sum(1 for p in self.planes.values() if p.live and p.object_id is not None and p.mode != "parked")
        parked = sum(1 for p in self.planes.values() if p.object_id is not None and p.mode == "parked")
        static = sum(1 for p in self.planes.values() if p.object_id is not None and self._extra(p))
        note = "" if self.s.beside_network and self.feed_ok else NO_FEED_NOTE if self.s.beside_network else \
            NATIVE_NOTE if self.native > 2 else PARKED_NOTE if len(self.native_spots) >= NATIVE_PARKED \
            else NO_FEED_NOTE if not self.feed_ok else ""
        return TrafficControlStatus(t=self.own.t if self.own else 0.0, mode="on" if self.on else "off", source=self.source,
                                    live=live, parked=parked, static=static, native=self.native, fsltl=self.picker.fsltl,
                                    light_models=len(self.picker.light_ones()) if self.picker.models else -1, note=note,
                                    recent=tuple(reversed(self.recent)),
                                    vehicles=tuple((f"{v.telephony} {v.number}", round(v.lat, 6), round(v.lon, 6),
                                                    round(v.hdg)) for v in self.vehicles.vehicles.values()
                                                   if v.object_id is not None))

    # --- the live flights --------------------------------------------------------------------------------------

    def _true_alt(self, pressure_ft: float) -> float:
        """A pressure altitude (what ADS-B sends) as the sim's altitude: corrected by the difference at the user's."""
        o = self.own
        if o is None or not o.altimeter_setting_inhg:
            return pressure_ft
        # (Up in the flight levels, what the user's altimeter reads is its pressure altitude, whatever setting the sim
        # reports: an Airbus on STD kept 30.09 there, and every flight was put 170 ft off)
        pressure_own = o.alt_indicated_ft if o.alt_indicated_ft >= 18000 \
            else o.alt_indicated_ft - (o.altimeter_setting_inhg - 29.92) * 1000.0
        return pressure_ft + (o.alt_msl_ft - pressure_own)

    def _dist_nm(self, lat: float, lon: float) -> float:
        return haversine_nm(self.own.lat, self.own.lon, lat, lon)

    def _ground_at(self, plane: "Plane", f: Flight | None) -> tuple[float, float] | None:
        """Where one of LocalTC's stands or taxis on the ground, or None if it's flying (or nowhere yet)."""
        if plane.mode == "parked" and plane.spot is not None and plane.spot[0] in self.airports:
            return self._spot_latlon(plane.spot)
        if plane.local is not None:
            return (plane.local.lat, plane.local.lon) if plane.local.on_ground else None
        if plane.mode == "live":
            shown = plane.flight or f
            return (shown.lat, shown.lon) if shown is not None and shown.on_ground else None
        return (plane.sent[0], plane.sent[1]) if plane.sent is not None else None

    def _live(self, now: float) -> list[Any]:
        out: list[Any] = []
        own = self.own
        if self._first_t is None and self.flights:
            self._first_t = now
        wanted: list[tuple[float, Flight]] = []
        for f in self.flights.values():
            d = self._dist_nm(f.lat, f.lon)
            if d <= self._reach:
                wanted.append((d, f))
        wanted.sort(key=lambda x: x[0])
        chosen = self._choose(wanted)
        keep = {f"live:{f.hex}" for _, f, _ in chosen}
        for key in keep:
            if (chosen_again := self.planes.get(key)) is not None:
                chosen_again.unchosen_t = None
        if now - self._counted_t >= COUNTED_EVERY_S:
            self._counted_t = now
            air = [f for _, f in wanted if not f.on_ground]
            log.info("Traffic: the feed has %d within %.0f nm: %d on the ground, %d climbing, %d descending, %d level",
                     len(wanted), self._reach, len(wanted) - len(air), sum(f.vs_fpm > 300 for f in air),
                     sum(f.vs_fpm < -300 for f in air), sum(abs(f.vs_fpm) <= 300 for f in air))
            shares = Counter(kind for _, _, kind in chosen)
            log.info("Traffic: showing %d of them: %d arriving, %d departing, %d at the gates, %d others", len(chosen),
                     shares["arrival"], shares["departure"], shares["gate"], shares["other"])
        # Gone: out of the area, lost, or one too many.
        for key, plane in list(self.planes.items()):
            f = self.flights.get(key[5:]) if plane.live else None
            if plane.live and not own.on_ground and plane.mode in ("parked", "taxi_out", "hold", "give_way", "taxi_in", "live") \
                    and (where := self._ground_at(plane, f)) is not None and self._dist_nm(*where) > self._leave_nm(*where):
                # An airport left behind: what's still on its ground goes (45 nm past Punta Cana, three were still
                # taxiing out there, and three at their gates).
                out += self._remove(plane)
                continue
            if f is not None and plane.mode == "live" and f.on_ground and now - f.t > RUNWAY_STALE_S \
                    and (near := self._near_airport(f.lat, f.lon, 3.0)) is not None \
                    and (geo := self._geo(near)) is not None and geo.runway_at(f.lat, f.lon) is not None:
                # Stood on a runway with no word from it for a while (the feed lost it lining up): Kennedy's sat half on
                # 04L at an angle and LocalTC's arrivals went round for it, one after another. Lined up on it, LocalTC
                # flies its takeoff; else it's taken away where the user can't see it go (or after a while whatever).
                if (gone := self._stale_on_runway(plane, f, geo, now)) is not None:
                    out += gone
                    continue
            if f is not None and plane.mode == "live" and self._frozen(plane, f, self._reported_t.get(key[5:], f.t)):
                # Hanging in the air, its reports flying but never moving: a departure stood at 4,100 ft south of
                # Seattle for eight minutes. (Judged by what was sent, the arrivals the bridge was carrying on between
                # two sends were taken away by the dozen.)
                self._did(f"{plane.callsign or 'An aircraft'} stood still in the air: taken away")
                out += self._remove(plane)
                continue
            if plane.mode == "landing" and f is not None and f.t > plane.used_t + 1 and plane.local is not None \
                    and not plane.local.owned and not plane.local.on_ground \
                    and plane.local.alt_ft - self._elev(plane.local.lat, plane.local.lon) > TAKEOVER_AGL \
                    and haversine_nm(f.lat, f.lon, plane.local.lat, plane.local.lon) * M_PER_NM < HEARD_AGAIN_M:
                # Heard again where LocalTC has it: the real one from here. Somewhere else (the reports late), LocalTC
                # lands it: swapping back and forth was a jump each time.
                plane.mode, plane.local, plane.flight = "live", None, f
                out += self._track(plane, now, blend_s=8.0)
                continue
            if not plane.live or plane.mode in ("go_around", "departing", "hold", "approach", "landing", "give_way",
                                                "taxi_out"):
                continue
            # Only one close enough to be flown down here (one further off was landed, taken away for the distance and
            # made again from the next report, every 2 s).
            if f is not None and plane.mode == "live" and not f.on_ground and now - f.t > QUIET_S and self._feed_fresh(now) \
                    and plane.object_id is not None and self._dist_nm(f.lat, f.lon) <= min(15.0, self.s.radius_nm):
                out += self._landing(plane, now)
                if plane.mode == "landing":
                    continue
            if plane.mode == "parked":  # on its stand (an arrival, or one switched off at its gate): there a while
                if f is not None and f.on_ground and f.gs_kt < 1:
                    plane.stood_t = now  # standing at its gate (an arrival LocalTC parked first: the real one's in too)
                    plane.stood_at = (f.lat, f.lon)
                    route = self.routes(plane.callsign)
                    if plane.spot is not None and route is not None and route.destination and route.origin == plane.spot[0]:
                        out += self._try_call(plane, "clearance", plane.spot[0], "", now,
                                              destination=route.destination_name or route.destination)
                shown = self._shown(f.hex, now) if f is not None else None
                if plane.object_id is not None and plane.spot is not None and self._pushing(plane, f, shown, now) \
                        and sum(p.mode == "taxi_out" for p in self.planes.values()) < self._taxi_out_places():
                    out += self._start_taxi_out(plane, now)  # the real one's pushing: so does LocalTC's, its own way
                    continue
                lat, lon = self._spot_latlon(plane.spot) if plane.spot is not None else \
                    (plane.sent[0], plane.sent[1]) if plane.sent is not None else (self.own.lat, self.own.lon)
                quiet = f is None or now - f.t > STALE_S  # (a departure still heard at its gate waits for its push)
                quiet = quiet and self.replays.by_key(key) is None  # (a replayed one waits for its own)
                if f is not None and key not in keep and self._unchosen_long(plane, now):
                    out += self._remove(plane)  # one too many (or now too far to see)
                elif (quiet and now - plane.parked_t > PARKED_STAY_S) or self._dist_nm(lat, lon) > self._leave_nm(lat, lon):
                    out += self._remove(plane)
                continue
            age = now - f.t if f is not None else 1e9
            far = f is not None and self._dist_nm(f.lat, f.lon) > self._reach * LEAVE
            if f is not None and age > STALE_S and f.on_ground and f.gs_kt < 3 and not self._on_runway(f.lat, f.lon):
                plane.mode, plane.parked_t = "parked", now  # its transponder off at the gate: parked there
                out += self._track(plane, now)
                continue
            if far or age > LOST_S or (key not in keep and self._unchosen_long(plane, now)):
                out += self._remove(plane)
        # New ones.
        made = 0
        for d, f, _ in chosen:
            key = f"live:{f.hex}"
            plane = self.planes.get(key)
            shown = self._shown(f.hex, now)
            if plane is not None:
                if plane.mode == "live" and shown is not None and plane.object_id is not None:
                    plane.flight = shown
                    plane.airborne_seen = plane.airborne_seen or not shown.on_ground
                    if (to := self._arrival_runway(plane, shown, now)) is not None:
                        out += self._approach(plane, *to, now)  # LocalTC's from here, to the runway ATC gives it
                        if plane.mode != "live":
                            continue
                    if self._touching_down(plane, shown):
                        out += self._take_over(plane, now)
                        if plane.mode != "live":
                            continue
                    if plane.spot is None and self._arriving(plane, shown) and (spot := self._stand_ahead(shown)) is not None:
                        out += self._onto_stand(plane, spot, now)
                    else:
                        out += self._track(plane, now)
                    out += self._calls(plane, f, now)
                continue
            if made >= LIVE_PER_TICK or now - f.t > STALE_S or shown is None or self._kept_off.get(key, 0.0) > now:
                continue  # (one taken off the user's runway was made again from its next report, every 2 s: tower
                # saw it there each time and stopped the user's takeoff roll)
            f = shown
            if f.on_ground or f_real_on_ground(self.flights.get(f.hex)):
                try:
                    made_here = self._create_on_ground(f, now)
                except Exception as exc:  # noqa: BLE001 - this one can't be made: the others can
                    if self.strict:
                        raise
                    self._failed(f"{f.callsign or f.hex} not made", exc)
                    self._kept_off[key] = now + UNMADE_S
                    continue
                made += bool(made_here)
                out += made_here
                continue
            if not f.on_ground and now - self._first_t > FIRST_LOT_S and d < POP_IN_NM:
                continue  # would appear out of nowhere in front of the user: it comes in from further out instead
            if f.on_ground and d * M_PER_NM < CLEAR_OF_USER_M and own.on_ground:
                continue  # where the user is (the sim's gate and the real one the same)
            spot = self._spot_for(f) if f.on_ground and f.gs_kt < 3 else None
            if spot is not None and (self._reserved_at(*self._spot_latlon(spot)) or self._pops_in(*self._spot_latlon(spot), now)):
                continue  # the user's gate: not loaded there (nor beside the user, seen appearing)
            if f.on_ground and f.gs_kt < 3 and spot is None \
                    and self._overlaps(f.lat, f.lon, wingspan_m(f.type or self.types(f.hex)) or 36.0):
                continue  # standing where another of LocalTC's is (two BAWs on one stand): not made on top of it
            made += 1
            out += self._create_live(f, spot, now)
        return out

    # --- real departures, replayed (replayed.py) --------------------------------------------------------------------

    def _replay(self, now: float) -> list[Any]:
        """At the user's airport, where the feed has nobody moving on its ground: today's real departures from it, each
        at a gate ``LOAD_BEFORE_S`` before its push, pushed back on time, its track after takeoff the real one's."""
        r = self.replays
        icao = self._vehicles_at() or None
        if icao is None and r.watch is not None and (a := self.airports.get(r.watch.icao)) is not None \
                and self._dist_nm(a.lat, a.lon) <= PARKED_LEAVE_NM:
            icao = a.icao  # (rolling fast, or just off the ground: still there)
        dest = self.atc.destination()
        arriving = icao is None and self.own is not None and not self.own.on_ground and bool(dest) \
            and (b := self.airports.get(dest)) is not None and self._dist_nm(b.lat, b.lon) <= REPLAY_ARRIVING_NM
        if arriving:
            icao = dest  # on the way in: its departures at the gates and out on the taxiways when the user's down
        a = self.airports.get(icao) if icao else None
        if a is None or not (r.at(a.icao, a.elev_ft, a.lat, a.lon, self.flights, self._feed_fresh(now), now,
                                  arriving=lambda f: self._landed_here(f, a.icao)) or r.loading == a.icao):
            if a is None and r.watch is None:
                return []
            if a is None:
                r.at(None, 0.0, 0.0, 0.0, self.flights, False, now)
            return []
        out: list[Any] = []
        r.forget(now)
        # On its ground, or coming in to it: at the gates; else seen once it's flying
        here = self._vehicles_at() == a.icao or arriving
        for d in r.to_load(now) if here else ():
            if now < self._replay_next:
                break
            if not d.type and not d.looked:
                continue  # its aircraft still being looked up
            self._replay_next = now + PARKED_EVERY_S
            out += self._create_replay(d, now)
        for d in list(r.departures.values()):
            if d.state == "known" and not here and now >= d.push_t and d.airport == a.icao:
                d.state = "pushed"  # the user not at its gates: it's seen once it's flying, as a live one is
            if d.state not in ("loaded", "pushed"):
                continue
            plane = self.planes.get(d.key)
            if plane is None and d.state == "loaded":
                d.state = "gone"  # taken away (one too many, the airport left)
                continue
            if d.state == "loaded":
                if now >= d.push_t - REPLAY_CLEARANCE_S and plane.spot is not None:
                    where = self._bound_for(d.callsign, plane.spot[0], d.destination)
                    if where:
                        out += self._try_call(plane, "clearance", plane.spot[0], "", now, destination=where)
                if now >= d.push_t and plane.mode == "parked":
                    plane.push_due, d.state = True, "pushed"  # (``_live`` pushes it back when there's room)
                continue
            if plane is not None and plane.mode == "parked":
                continue  # (still at its gate, waiting for room to push: its real one's track once it's off)
            track = r.replayed(d, now)
            if plane is None:
                track = [f for f in track if not f.on_ground]  # never made at the gates: only once it's flying
            if track and now - track[-1].t <= LOST_S:
                hex_ = track[-1].hex
                self.flights[hex_] = track[-1]
                self.history[hex_] = [f for f in track if track[-1].t - f.t <= HISTORY_S] or track[-1:]
                self._moved_t[hex_] = track[-1].t
        return out

    def _landed_here(self, f: Flight, icao: str) -> bool:
        """A live one on the ground that came in: heard in the air in the last few minutes, or LocalTC landed it, or
        its route ends at ``icao``."""
        plane = self.planes.get(f"live:{f.hex}")
        if plane is not None and (plane.airborne_seen or plane.mode in FLOWN_IN):
            return True
        if any(not x.on_ground for x in self.history.get(f.hex, ())):
            return True
        route = self.routes(f.callsign) if f.callsign else None
        return route is not None and route.destination == icao and route.origin != icao

    def _create_replay(self, d: Departure, now: float) -> list[Any]:
        """A replayed departure at a gate its wings fit, near its airline's others: parked, waiting for its push."""
        icao = d.airport
        geo, airport = self._geo(icao), self.airports.get(icao)
        if not d.type:
            d.type = self.picker.fleet_type(d.airline)  # nobody could say: its airline's usual (SkyWest's CRJ/E175)
        model = self.picker.pick(d.type, d.airline, d.category, seed=d.callsign) if geo is not None else None
        span, near, seed = wingspan_m(d.type), self._airline_near(d.airline, icao), f"{d.callsign}{icao}"
        snug = d.type.upper() in NO_JETWAY_TYPES
        index = free_stand(geo, self._taken(icao), span, near, seed=seed, gate_like=self._gate_like(icao), snug=snug) \
            if model is not None else None
        out: list[Any] = []
        if index is None and model is not None:
            # Every gate it fits taken: one LocalTC parked there gives way to it, as to a live one.
            index = free_stand(geo, self._taken(icao, filler=False), span, near, seed=seed, gate_like=self._gate_like(icao),
                               snug=snug)
            if index is not None and not self._reserved_at(*self._spot_latlon((icao, index))):
                for other in [p for p in self.planes.values() if p.spot == (icao, index) and p.key.startswith("parked:")]:
                    out += self._remove(other)
        if index is not None and self._pops_in(*self._spot_latlon((icao, index)), now):
            return out  # beside the user: made once the user has gone on
        if index is None or self._reserved_at(*self._spot_latlon((icao, index))):
            d.state = "gone"
            log.info("Traffic: %s (a replayed %s departure) not loaded: %s", d.callsign, icao,
                     "no model for it" if model is None else "no free gate")
            return []
        spot = (icao, index)
        p = airport.parking[index]
        f = Flight(hex=HEX_PREFIX + d.hex, callsign=d.callsign, registration=d.registration, type=d.type,
                   category=d.category or "A3", lat=p.lat, lon=p.lon, alt_ft=None, on_ground=True, gs_kt=0.0,
                   track=p.heading_true, vs_fpm=0.0, squawk="", t=now)
        plane = Plane(d.key, self._request(), model[0], model[1], callsign=d.callsign, flight=f, spot=spot,
                      mode="parked", created_t=now, said=self._said.setdefault(d.key, set()))
        plane.parked_t = now
        self._add(plane)
        plane.sent = (p.lat, p.lon, airport.elev_ft, p.heading_true, 0.0, 0.0, 0.0, now)
        d.state = "loaded"
        self._did(f"{d.callsign} at {p.name or 'a gate'}, " + (
            "in a while ago" if d.arrived else f"off it at {_hhmm(d.push_t)}Z (today's, replayed)"))
        return out + [self._gate_spawn(plane, icao, index, (d.registration or d.callsign)[:9], now)]

    def _scene(self) -> str:
        """Where the user is, for how the places are shared out."""
        if self.own.on_ground:
            return "ground"
        return "cruise" if self.own.alt_agl_ft > CRUISE_AGL_FT else "low"

    def _ground_nm(self) -> float:
        return 0.0 if self._scene() == "cruise" else GROUND_NM

    def _leave_nm(self, lat: float, lon: float) -> float:
        """How far from the user one on the ground is taken away: further at the destination they're coming in to, whose
        own are made from ``PRELOAD_NM`` out (made there and taken away as too far, once a second, for minutes)."""
        dest = self.airports.get(self.atc.destination() or "")
        near = dest is not None and haversine_nm(lat, lon, dest.lat, dest.lon) <= PARKED_AROUND_NM
        return PRELOAD_NM * LEAVE if near else PARKED_LEAVE_NM

    def _in_reach(self, f: Flight, d: float) -> bool:
        """A live one on the ground near enough to have: round the user, or at the destination they're coming in to
        (its real departures and the ones at its gates there before they land)."""
        if d <= self._ground_nm():
            return True
        dest = self.airports.get(self.atc.destination() or "") if self._scene() == "low" else None
        return dest is not None and d <= PRELOAD_NM and haversine_nm(f.lat, f.lon, dest.lat, dest.lon) <= PARKED_AROUND_NM

    def _leaving(self) -> bool:
        """The user's been given the runway and is still at the airport they're leaving (not down at the other end)."""
        want = self.atc.user_departure()
        return want is not None and want[0] == self._near_airport(self.own.lat, self.own.lon)

    def reach_nm(self) -> float:
        """How far out the real flights are taken from: ``radius_nm``, and in the cruise with next to nobody about,
        further, a step at a time, until there's somebody (and back as it fills up, or on the way down)."""
        if self.own is not None and self.own.on_ground:
            # On the ground, those flying by 60 nm off are never seen, only paid for in frames ("this range for live
            # flights is still a little crazy... it doesn't make an impact at all since we are just on the ground"):
            # the airport's own arrivals and departures (``_kind_of``). In the air, the whole radius.
            self._few = sum(1 for f in self.flights.values() if not f.hex.startswith(HEX_PREFIX)
                            and self._dist_nm(f.lat, f.lon) <= self.s.radius_nm) <= FEW_AROUND
            self._reach = self.s.radius_nm if self._few else min(self.s.radius_nm, GROUND_REACH_NM)
            return self._reach
        if self.own is None or self._scene() != "cruise" or abs(self.own.vs_fpm) > 1000:
            self._reach = self.s.radius_nm
            return self._reach
        near = [self._dist_nm(f.lat, f.lon) for f in self.flights.values() if not f.on_ground]
        steps = (self.s.radius_nm, *(r for r in QUIET_REACH_NM if r > self.s.radius_nm))
        at = next((i for i, r in enumerate(steps) if r >= self._reach), len(steps) - 1)
        if sum(d <= self._reach for d in near) <= QUIET_FLIGHTS and at + 1 < len(steps) and self.feed_ok:
            at += 1
        elif at and sum(d <= steps[at - 1] for d in near) > 2 * QUIET_FLIGHTS:
            at -= 1
        if steps[at] != self._reach:
            log.info("Traffic: real flights from %.0f nm around now (was %.0f): %d within it", steps[at], self._reach,
                     sum(d <= self._reach for d in near))
            self._reach = steps[at]
        return self._reach

    def on_frame_rate(self, fps: float, now: float) -> None:
        """The sim's frame rate: short of frames, the static aircraft go, one after another. Never a live one ("if low FPS,
        cut the static aircraft. Not the live ones"); with frames to spare there's room for more of both."""
        if not self.on:
            return
        if self._fps_start is None:
            self._fps_start = now
        if now - self._fps_start < FPS_SETTLE_S:
            return
        self._fps.append(fps)
        self._fps_t = self._fps_t or now
        if now - self._fps_t < FPS_WINDOW_S:
            return
        average = sum(self._fps) / len(self._fps)
        self._fps_best = max(average, self._fps_best * FPS_BEST_EASE)
        low = min(LOW_FPS, max(LOW_FLOOR, self._fps_best * LOW_SHARE))
        high = min(HIGH_FPS, max(self._fps_best * HIGH_SHARE, low + 2))
        self._slow = average < low
        self._fps, self._fps_t = [], now
        self._fps_high = self._fps_high + 1 if average > high and now >= self._raise_after else 0
        self._fps_low = self._fps_low + 1 if self._slow else 0
        was = self.live_limit
        if self.own is not None and not self.own.on_ground:
            self._static_most = None  # (the next airport's start as planned)
        standing = sum(1 for p in self.planes.values() if self._extra(p) and p.object_id is not None)
        if self._slow and now - self._raised_t < HIGH_WINDOWS * FPS_WINDOW_S:
            self._raise_after = now + RAISED_FAILED_S
        if self._slow and self._fps_low < LOW_WINDOWS:
            return
        if self._slow and self.own is not None and self.own.on_ground and standing > STATIC_FEWEST:
            self._static_most = max(STATIC_FEWEST, standing - STATIC_STEP)
            log.info("Traffic: %.0f frames a second: %d static aircraft at most, was %d", average, self._static_most, standing)
        elif self._fps_high >= HIGH_WINDOWS and (self._static_most is not None or self.live_limit < self.s.max_live):
            self._fps_high, self._raised_t = 0, now
            self._static_most = None
            self.live_limit = min(self.s.max_live, was + LIVE_STEP)
        if self.live_limit != was:
            log.info("Traffic: %.0f frames a second: %d real aircraft at most, was %d", average, self.live_limit, was)

    def _unchosen_long(self, plane: Plane, now: float) -> bool:
        """Left out of the flights to show for ``UNCHOSEN_S`` (counted from the first time it was)."""
        if plane.unchosen_t is None:
            plane.unchosen_t = now
        return now - plane.unchosen_t >= UNCHOSEN_S

    def _kind_of(self, f: Flight, d: float) -> str | None:
        """Which share a flight belongs to; None: not one to make (too far to see on the ground, or taxiing in, which
        appears once it's on a stand)."""
        plane = self.planes.get(f"live:{f.hex}")
        if plane is not None and plane.object_id is not None:
            if plane.mode in FLOWN_IN:
                return "arrival"
            if plane.mode in FLOWN_OUT:
                return "departure"
            if plane.mode == "parked":
                return "gate" if self._in_reach(f, d) else None
        if f.on_ground:
            if not self._in_reach(f, d) or f.category.startswith("C"):
                return None  # (too far to see; or a vehicle with a transponder, a follow-me car)
            if f.gs_kt < MOVING_OFF_KT:
                return "gate"
            if plane is not None:
                return "arrival" if plane.airborne_seen else "departure"
            return "departure" if self._taxiing_out(f) else None
        near_only = self.own.on_ground and not self._few  # (the user on the ground, and plenty about: the airport's own)
        by = "other" if not near_only or d <= OTHERS_GROUND_NM else None  # (flying by)
        if f.category in LIGHT_CATEGORIES:
            return by
        alt = f.alt_ft or 0.0
        if f.vs_fpm < -300 or (f.vs_fpm <= 300 and alt < LOW_LEVEL_FT):
            return "arrival" if not near_only or d <= OTHERS_GROUND_NM or self._coming_here(f, d) else None
        if f.vs_fpm > 300 and alt < HIGH_CLIMB_FT:
            return "departure" if not near_only or d <= CLIMBING_OUT_NM else None
        return by

    def _coming_here(self, f: Flight, d: float) -> bool:
        """One in the air coming in to the airport the user's on the ground at: its route ends there, or (no route known)
        it's pointed that way and no higher than one coming down to it would be."""
        here = self._near_airport(self.own.lat, self.own.lon)
        a = self.airports.get(here) if here else None
        if a is None:
            return True  # (no airport known here: nothing to say it isn't)
        route = self.routes(f.callsign) if f.callsign else None
        if route is not None and route.destination:
            return route.destination == here
        toward = abs(((bearing_deg(f.lat, f.lon, a.lat, a.lon) - f.track + 540) % 360) - 180) < 100
        return toward and (f.alt_ft or 0.0) - a.elev_ft <= d * GLIDE_FT_NM * 1.4 + 3000

    def _choose(self, wanted: list[tuple[float, Flight]]) -> list[tuple[float, Flight, str]]:
        """The flights to have in the sim, ``max_live`` at most: each kind its share, the nearest (and lowest, for those
        in the air) first; what a share leaves goes to the nearest of the rest. Those flown by LocalTC always stay."""
        by_kind: dict[str, list[tuple[float, float, Flight]]] = {kind: [] for kind, _ in MIXES["ground"]}
        own_alt = self.own.alt_msl_ft
        out: list[tuple[float, Flight, str]] = []
        for d, f in wanted:
            kind = self._kind_of(f, d)
            if kind is None:
                continue
            plane = self.planes.get(f"live:{f.hex}")
            if plane is not None and plane.mode in FLOWN_IN + FLOWN_OUT:
                out.append((d, f, kind))
                continue
            score = d + (abs((f.alt_ft or own_alt) - own_alt) / 2000.0 if not f.on_ground else 0.0)
            by_kind[kind].append((score * (SHOWN_ALREADY if plane is not None else 1.0), d, f))
        # Standing at their gates without a transponder: no report, but in the sim all the same.
        held = sum(1 for p in self.planes.values() if p.live and p.mode == "parked" and p.key[5:] not in self.flights)
        rest: list[tuple[float, float, Flight, str]] = []
        flying = list(out)
        carried = 0  # the places a share before didn't use: the next one's (no gates nor departures: all the arrivals)
        for kind, share in MIXES[self._scene()]:
            ranked = sorted(by_kind[kind], key=lambda x: x[0])
            flown = sum(k == kind for _, _, k in flying)
            places = round(self.live_limit * share) - flown - (held if kind == "gate" else 0) + carried
            taken = ranked[:max(0, places)]
            carried = max(0, places - len(taken))
            out += [(d, f, kind) for _, d, f in taken]
            rest += [(score, d, f, kind) for score, d, f in ranked[max(0, places):]]
        room = self.live_limit - held - len(out)
        ground = self._scene() == "ground"
        rest.sort(key=lambda x: (ground and not x[2].on_ground, x[0]))  # (on the ground: the ones on it first)
        out += [(d, f, kind) for _, d, f, kind in rest[:max(0, room)]]
        out.sort(key=lambda x: x[0])
        return out

    def _create_live(self, f: Flight, spot: tuple[str, int] | None, now: float) -> list[Any]:
        kind = f.type or self.types(f.hex)
        model = self.picker.pick(kind, f.airline, f.category, seed=f.callsign or f.hex)
        if model is None:
            return []
        out: list[Any] = []
        if spot is not None:
            for other in [p for p in self.planes.values() if p.spot == spot]:
                out += self._remove(other)  # the one parked there gives way to the real one
        key = f"live:{f.hex}"
        plane = Plane(key, self._request(), model[0], model[1], callsign=f.callsign or f.registration, flight=f,
                      spot=spot, created_t=now, said=self._said.setdefault(key, set()))
        self._add(plane)
        lat, lon, alt, hdg = self._where(plane, now)
        gs = 0.0 if spot is not None and f.gs_kt < 3 else f.gs_kt
        # The bridge holds it here from the moment the sim makes it, carried on at its speed (sim_bridge, spawned).
        plane.sent = (lat, lon, alt, hdg, gs, 0.0, 0.0, now)
        out.append(SpawnAiAircraft(request_id=plane.request_id, kind="parked", title=plane.title, livery=plane.livery,
                                   tail=(f.registration or f.callsign)[:9], lat=lat, lon=lon, alt_ft=alt, heading=hdg,
                                   on_ground=f.on_ground, airspeed_kt=gs))
        return out

    def _taxiing_out(self, f: Flight) -> bool:
        """A real one moving on the ground is on its way out: its route starts at the airport it's at; or, with no route
        known, it was heard standing before it moved (pushed back, taxiing), or never heard in the air in a feed that's
        been listening long enough to have heard it land. At Heathrow 17 of 25 on the ground were moving with no route
        the free source knew, and none was made: "so little live departures on the ground"."""
        route = self.routes(f.callsign)
        if route is not None and route.origin:
            return route.origin == self._near_airport(f.lat, f.lon) and route.destination != route.origin
        if f.hex in self._flew:
            return False
        if f.hex in self._stood:
            return True
        first = self._first_t
        return first is not None and self._heard_t.get(f.hex, first) - first >= LANDED_UNHEARD_S

    def _create_on_ground(self, f: Flight, now: float) -> list[Any]:
        """A real one first heard on the ground: on a stand LocalTC picks, never where it's reported (its gate in the
        real world isn't the scenery's, and one reported rolling on a runway was made there, in front of the user). One
        standing is parked; one taxiing out is pushed back from its stand at once; one taxiing in isn't made: it
        appears once it's on a stand."""
        icao = self._near_airport(f.lat, f.lon)
        geo = self._geo(icao) if icao else None
        if geo is None:
            return []
        route = self.routes(f.callsign)
        standing = f.gs_kt < MOVING_OFF_KT
        arriving = route is not None and route.destination == icao and route.origin != icao
        departing = not arriving and self._taxiing_out(f)
        if not standing and not departing:
            return []
        if (joined := self._join_taxi_out(f, icao, geo, now, standing)) is not None:
            return joined  # out on the taxiways already, or holding short: there, as the real one is
        spot = self._spot_for(f) if standing else None
        kind = f.type or self.types(f.hex)
        if spot is None:
            index = free_stand(geo, self._taken(icao), wingspan_m(kind),
                               self._airline_near(f.airline, icao) or [(f.lat, f.lon)], seed=f"{f.callsign}{icao}",
                               ga=_ga_flight(f.airline, kind), gate_like=self._gate_like(icao),
                               snug=kind.upper() in NO_JETWAY_TYPES)
            spot = (icao, index) if index is not None else None
        if spot is None or self._reserved_at(*self._spot_latlon(spot)) or self._pops_in(*self._spot_latlon(spot), now):
            return []
        model = self.picker.pick(kind, f.airline, f.category, seed=f.callsign or f.hex)
        if model is None:
            return []
        out: list[Any] = []
        for other in [p for p in self.planes.values() if p.spot == spot]:
            out += self._remove(other)  # one parked there gives way to the real one
        key = f"live:{f.hex}"
        plane = Plane(key, self._request(), model[0], model[1], callsign=f.callsign or f.registration, flight=f,
                      spot=spot, mode="parked", created_t=now, said=self._said.setdefault(key, set()))
        plane.parked_t, plane.stood_t, plane.push_due = now, (now if standing else 0.0), not standing
        plane.stood_at, plane.arrived = ((f.lat, f.lon) if standing else None), arriving
        self._add(plane)
        p = geo.airport.parking[spot[1]]
        plane.sent = (p.lat, p.lon, geo.airport.elev_ft, p.heading_true, 0.0, 0.0, 0.0, now)
        if standing:
            out.append(self._gate_spawn(plane, icao, spot[1], (f.registration or f.callsign)[:9], now))
        else:
            out.append(SpawnAiAircraft(request_id=plane.request_id, kind="parked", title=plane.title, livery=plane.livery,
                                       tail=(f.registration or f.callsign)[:9], lat=p.lat, lon=p.lon,
                                       alt_ft=geo.airport.elev_ft, heading=p.heading_true, on_ground=True))
        return out

    def _join_taxi_out(self, f: Flight, icao: str, geo: AirportGeometry, now: float, standing: bool) -> list[Any] | None:
        """A real departure first heard out on the taxiways, away from the gates (taxiing, or standing at a runway's
        holding point): made there, taxiing on to the runway or holding short, as the real one is. At Phoenix, loaded
        with departures already out at the runways, they were made at gates and pushed back minutes behind their real
        ones, or not at all. None when it's at the gates (parked, or pushed back from there, as before), on a runway
        (never made in front of the user), or nowhere this can say."""
        graph = self._graph(icao, wingspan_m(f.type or self.types(f.hex)))
        if graph is None or geo.runway_at(f.lat, f.lon, 10.0) is not None:
            return None
        if self._pops_in(f.lat, f.lon, now):
            return []  # out on the taxiways right beside the user: not made there, seen appearing
        stand_m = min((haversine_nm(f.lat, f.lon, p.lat, p.lon) * M_PER_NM for p in geo.airport.parking
                       if p.kind.startswith(("gate", "ramp"))), default=math.inf)
        if stand_m < JOIN_AWAY_FROM_STANDS_M:
            return None
        if self.s.atc_control and not self.atc.runways_known(icao):
            return []  # the ATIS on its way: which runway it goes to isn't known yet
        held = geo.nearest_hold_short(f.lat, f.lon)
        at_hold = held is not None and held[1] <= JOIN_HOLD_M
        if standing and not at_hold:
            return None  # stopped somewhere on the taxiways: nothing to say where it's going
        kind = f.type or self.types(f.hex)
        model = self.picker.pick(kind, f.airline, f.category, seed=f.callsign or f.hex)
        if model is None:
            return None
        key = f"live:{f.hex}"
        plane = Plane(key, self._request(), model[0], model[1], callsign=f.callsign or f.registration, flight=f,
                      created_t=now, said=self._said.setdefault(key, set()))
        end = self._atc_departure_end(plane, geo)
        if at_hold and end is not None and (end.runway is not held[0].runway or end is not held[0].end
                                            and math.dist(held[0].xy, end.threshold) > HOLD_AT_END_M):
            at_hold = False  # holding short of a runway not in use, or the wrong end of it: taxiing on to the right one
        if at_hold:
            end = end if end is not None else held[0].end  # (the end nearer that holding point: the one it's waiting for)
            lat, lon = geo.frame.to_latlon(*held[0].xy)
            across = end.runway.along_across(held[0].xy)[1] * (1 if end is end.runway.ends[0] else -1)
            hdg = (end.heading_true + (-90 if across > 0 else 90)) % 360  # (facing in towards the runway)
            lat, lon, *_ = advance(lat, lon, (hdg + 180) % 360, self._nose(plane) / 0.5144, 0.0, 1.0)  # (its nose at the line)
            loc = Local(lat, lon, geo.airport.elev_ft, hdg, 0.0, 0.0, True, started=now, runway=(icao, end.ident),
                        owned=True, stage="hold_short", stage_t=now, push_to=(lat, lon))
        else:
            end = self._departure_end(plane, geo)
            with self._round_users_route(geo, graph):
                route = graph.departure_route(f.lat, f.lon, end) if end is not None else None
            nodes = [n for n in route.nodes if n in graph.positions] if route is not None else []
            if end is None or len(nodes) < 2:
                return None
            lat, lon, hdg = f.lat, f.lon, f.track
            points = [(lat, lon)] + [geo.frame.to_latlon(*graph.positions[n]) for n in nodes[1:]]
            loc = Local(lat, lon, geo.airport.elev_ft, hdg, 0.0, 0.0, True, started=now, runway=(icao, end.ident),
                        owned=True, stage="taxi", stage_t=now, push_to=(lat, lon))
            loc.follow = Follower(points, gs_kt=min(f.gs_kt, 20.0), exit_index=-1, last_hdg=hdg,
                                  wheelbase_m=self._wheelbase(plane), nose_m=self._nose(plane))
        plane.mode, plane.local, plane.left_stand, plane.runway = "taxi_out", loc, True, (icao, end.ident)
        plane.said |= {"clearance", "pushback", "taxi_out"}  # (the real one had those long before: not asked again)
        self._add(plane)
        plane.sent = (lat, lon, geo.airport.elev_ft, hdg, 0.0, 0.0, 0.0, now)
        self._did(f"{plane.callsign or 'A departure'} {'holding short of' if at_hold else 'taxiing out to'} {end.ident}"
                  f", as the real one is")
        return [SpawnAiAircraft(request_id=plane.request_id, kind="parked", title=plane.title, livery=plane.livery,
                                tail=(f.registration or f.callsign)[:9], lat=lat, lon=lon, alt_ft=geo.airport.elev_ft,
                                heading=hdg, on_ground=True)]

    def _feed_fresh(self, now: float) -> bool:
        """The sources answering, and other flights heard just now: one gone quiet is out of their sight, not the
        feed down (an hour of adsb.lol timing out had every arrival "landed by LocalTC", then heard again, then ...)."""
        newest = max((f.t for f in self.flights.values()), default=-1e9)
        return self.feed_ok and now - self.feed_t < FEED_FRESH_S and now - newest < FEED_FRESH_S

    def _where(self, plane: Plane, now: float) -> tuple[float, float, float, float]:
        """Where a live one is now: on its spot, or carried on from its last position to now."""
        if self._on_spot(plane):
            lat, lon = self._spot_latlon(plane.spot)
            return lat, lon, self._elev(lat, lon), self._spot_heading(plane.spot)
        f = plane.flight
        dt = min(max(0.0, now - f.t), EXTRAPOLATE_GROUND_S if f.on_ground else EXTRAPOLATE_S)
        u = unit(f.track)
        d = f.gs_kt * dt / 3600.0 * M_PER_NM
        lat = f.lat + u[1] * d / 111_320.0
        lon = f.lon + u[0] * d / (111_320.0 * math.cos(math.radians(f.lat)))
        alt = self._elev(lat, lon) if f.on_ground or f.alt_ft is None else self._true_alt(f.alt_ft + f.vs_fpm * dt / 60)
        return lat, lon, alt, f.track

    def _blend(self, plane: Plane, lat: float, lon: float, alt: float, gs_kt: float, now: float) -> float:
        """How long the difference between where the bridge is showing it and where it is now takes to ease out:
        long enough that it never looks more than ``CATCH_UP`` faster or slower than it's going."""
        s = plane.sent
        if s is None:
            return 0.0
        dt = min(max(0.0, now - s[7]), EXTRAPOLATE_S)
        plat, plon, _ = advance(s[0], s[1], s[3], s[4], s[6], dt)
        palt = s[2] + s[5] * dt / 60.0
        err = math.hypot(haversine_nm(lat, lon, plat, plon) * M_PER_NM, (alt - palt) * 0.3048 * 3)
        speed = max(gs_kt, s[4], 15.0) * M_PER_NM / 3600.0
        if alt - self._elev(lat, lon) < 50 and err > GROUND_SNAP_M:
            # On the ground, a long way off where it's shown: out of the user's sight it's put there; in sight it
            # gets there slowly, never sliding across the apron at three times its speed.
            return 0.5 if self._dist_nm(lat, lon) > GROUND_SNAP_NM else GROUND_BLEND_MAX_S
        return max(BLEND_MIN_S, min(BLEND_MAX_S, 1.5 * err / (CATCH_UP * speed)))

    @staticmethod
    def _frozen(plane: Plane, f: Flight, reported: float) -> bool:
        """Its reports have it flying (in the air, at speed) and in the same place for ``FROZEN_AIR_S``, by the time of
        its latest report (``reported``: a stale record re-sent counts), not the clock's: no report at all (the feed
        busy) is never a frozen one."""
        if f.on_ground or f.gs_kt < 50 or plane.reported_at is None \
                or haversine_nm(plane.reported_at[0], plane.reported_at[1], f.lat, f.lon) * M_PER_NM > 5:
            plane.reported_at, plane.reported_moved_t = (f.lat, f.lon), reported
            return False
        return reported - plane.reported_moved_t > FROZEN_AIR_S

    def _send(self, plane: Plane, track: AiTrack, now: float) -> AiTrack:
        plane.sent = (track.lat, track.lon, track.alt_ft, track.hdg, track.gs_kt, track.vs_fpm, track.turn_dps, now)
        return track

    def _track(self, plane: Plane, now: float, blend_s: float | None = None) -> list[Any]:
        """Where one is going now, to the bridge (and its lights when they change). ``blend_s``: how long the
        difference from where it's shown takes to ease out (by default: as long as it takes to look natural)."""
        if plane.object_id is None:
            return []
        f = plane.flight
        standing = plane.mode == "parked" or (plane.mode == "live" and self._on_spot(plane))
        if standing:
            if plane.jetway and plane.sim_at is not None:
                lat, lon, hdg = plane.sim_at  # (where the sim's ATC parked it, a few metres off the stand's point)
            elif plane.spot is not None:
                lat, lon = self._spot_latlon(plane.spot)
                hdg = self._spot_heading(plane.spot)
            elif f is not None:
                lat, lon, hdg = f.lat, f.lon, f.track
            else:
                return []
            alt = self._elev(lat, lon)
            blend = blend_s if blend_s is not None else self._blend(plane, lat, lon, alt, 5.0, now)
            out: list[Any] = [self._send(plane, AiTrack(object_id=plane.object_id, lat=lat, lon=lon, alt_ft=alt, hdg=hdg,
                                                        on_ground=True, blend_s=blend), now)]
            return out + self._lights(plane, on_ground=True, gs=0.0, agl=0.0, parked=plane.mode == "parked")
        if f is None:
            return []
        lat, lon, alt, hdg = self._where(plane, now)
        turn = 0.0
        if plane.last_track is not None and f.t > plane.last_track[1]:
            turn = max(-3.5, min(3.5, ((f.track - plane.last_track[0] + 180) % 360 - 180) / (f.t - plane.last_track[1])))
        plane.last_track = (f.track, f.t)
        plane.turn_dps = turn if not f.on_ground else 0.0
        plane.used_t = f.t
        gs, airborne = f.gs_kt, not f.on_ground
        if not airborne and plane.sent is not None and plane.sent[4] >= 0 and not self._on_a_runway(lat, lon):
            # Taxiing: an airliner's pace, picked up and lost gently. The receivers' ground speeds jump from one report
            # to the next ("the Delta Connection went really fast, accelerated, very inconsistent").
            dt = max(0.5, now - plane.sent[7])
            gs = max(plane.sent[4] - GROUND_BRAKE_KT_S * dt, min(plane.sent[4] + GROUND_ACCEL_KT_S * dt, gs))
            gs = min(gs, TAXI_MAX_KT)
        if not airborne and gs < 8 and plane.sent is not None \
                and abs(((f.track - plane.sent[3]) + 180) % 360 - 180) > 120:
            # Going the way its tail points (pushed back): the nose stays where it was, the speed backwards (it was
            # turned round to face the way it was being pushed).
            hdg, gs = (f.track + 180) % 360, -gs
        pitch = bank = 0.0
        if airborne:
            climb = math.degrees(math.atan2(f.vs_fpm / 196.85, max(gs, 60) * 0.5144))
            pitch = max(-4.0, min(16.0, climb + (3.0 if f.vs_fpm > -300 else 1.5)))
            bank = max(-30.0, min(30.0, math.degrees(math.atan(gs * 0.5144 * math.radians(plane.turn_dps) / 9.81))))
        blend = blend_s if blend_s is not None else self._blend(plane, lat, lon, alt, gs, now)
        out = [self._send(plane, AiTrack(object_id=plane.object_id, lat=lat, lon=lon, alt_ft=alt, hdg=hdg, gs_kt=gs,
                                         vs_fpm=f.vs_fpm if airborne else 0.0, turn_dps=plane.turn_dps,
                                         on_ground=not airborne, pitch=pitch, bank=bank, blend_s=blend), now)]
        agl = alt - self._elev(lat, lon) if airborne else 0.0
        return out + self._lights(plane, on_ground=not airborne, gs=gs, agl=agl, lat=lat, lon=lon,
                                  climbing=f.vs_fpm > 300)

    def _lights(self, plane: Plane, *, on_ground: bool, gs: float, agl: float, parked: bool = False,
                lat: float = 0.0, lon: float = 0.0, climbing: bool = False) -> list[Any]:
        """Gear and lights as a crew has them: parked dark, taxiing with the taxi light, the landing lights and
        strobes on the runway and below 10,000 ft, the gear down on the ground and low on the way in."""
        if parked:
            state = (True, False, False, False, False, self._night(), False)
        else:
            on_runway = on_ground and self._on_a_runway(lat, lon)
            gear = on_ground or agl < (1200 if climbing else 2500)
            low = agl < 10_000
            state = (gear, (on_runway and gs > 30) or (not on_ground and low), on_ground and gs > 3, True,
                     on_runway or not on_ground, True, self._night())
        out: list[Any] = []
        if not parked and plane.object_id is not None and (code := self._squawk_for(plane)) != plane.squawk_sent:
            # Its transponder code once it's moving, as the sim's own traffic has one (0 at the gate, then its own): the
            # real flight's where the feed has it. Other add-ons (TCAS, a traffic display) see it by it.
            plane.squawk_sent = code
            out.append(SetAiVar(object_id=plane.object_id, name="TRANSPONDER CODE:1", unit="Bco16", value=float(int(code, 16))))
        if state == plane.lights or plane.object_id is None:
            return out
        was = plane.lights
        plane.lights = state
        gear, landing, taxi, beacon, strobe, nav, logo = state
        out += [AiLights(object_id=plane.object_id, gear_down=gear, landing=landing, taxi=taxi, beacon=beacon,
                                   strobe=strobe, nav=nav, logo=logo, engines=beacon)]
        if not was or was[0] != gear:
            # The gear handle too: the key event alone left arrivals landing with their wheels up.
            out.append(SetAiVar(object_id=plane.object_id, name="GEAR HANDLE POSITION", unit="Bool", value=float(gear)))
        return out

    def _squawk_for(self, plane: Plane) -> str:
        """Its transponder code: the real flight's (the feed's), else one of its own that stays the same, 1200 (7000
        outside the US) for one flying under its registration."""
        real = self.flights.get(plane.key[5:]) if plane.live else None
        code = (real.squawk if real is not None else "") or ""
        if len(code) == 4 and all(c in "01234567" for c in code) and code not in ("0000", "7500", "7600", "7700"):
            return code
        cs = plane.callsign or plane.key
        if cs and not (len(cs) >= 4 and cs[:3].isalpha() and cs[3].isdigit()):
            return "1200" if cs.upper().startswith("N") else "7000"
        n = zlib.crc32(f"squawk{cs}".encode())
        digits = [1 + n % 6] + [(n >> (3 * i + 4)) % 8 for i in range(3)]  # (never 0xxx nor 7xxx)
        return "".join(str(d) for d in digits)

    # --- airports ----------------------------------------------------------------------------------------------

    def _geo(self, icao: str) -> AirportGeometry | None:
        if icao not in self._geometry and icao in self.airports:
            self._geometry[icao] = AirportGeometry(self.airports[icao])
        return self._geometry.get(icao)

    def _near_airport(self, lat: float, lon: float, within_nm: float = 5.0) -> str | None:
        best = min(((haversine_nm(lat, lon, a.lat, a.lon), icao) for icao, a in self.airports.items()), default=None)
        return best[1] if best is not None and best[0] <= within_nm else None

    def _elev(self, lat: float, lon: float) -> float:
        icao = self._near_airport(lat, lon, 25.0)
        return self.airports[icao].elev_ft if icao else 0.0

    def _on_a_runway(self, lat: float, lon: float) -> bool:
        icao = self._near_airport(lat, lon)
        geo = self._geo(icao) if icao else None
        return geo is not None and geo.runway_at(lat, lon, 10.0) is not None

    def _spot_latlon(self, spot: tuple[str, int]) -> tuple[float, float]:
        p = self.airports[spot[0]].parking[spot[1]]
        return p.lat, p.lon

    def _spot_heading(self, spot: tuple[str, int]) -> float:
        return self.airports[spot[0]].parking[spot[1]].heading_true

    def _stand_ahead(self, f: Flight) -> tuple[str, int] | None:
        """The free stand one taxiing in is about to turn onto: close, ahead of it (or right by it), its size."""
        if not f.on_ground or f.gs_kt > STAND_SLOW_KT:
            return None
        icao = self._near_airport(f.lat, f.lon)
        if icao is None:
            return None
        taken = {p.spot for p in self.planes.values() if p.spot is not None}
        best = None
        for i, p in enumerate(self.airports[icao].parking):
            if not p.kind.startswith(("gate", "ramp")) or (icao, i) in taken:
                continue
            d = haversine_nm(f.lat, f.lon, p.lat, p.lon)
            if d > STAND_NM:
                continue
            u = unit(f.track)
            dx = (p.lon - f.lon) * 111_320.0 * math.cos(math.radians(f.lat))
            dy = (p.lat - f.lat) * 111_320.0
            ahead = dx * u[0] + dy * u[1]
            if ahead < 0 and d * M_PER_NM > 40:
                continue  # behind it: one it's taxiing past
            if self._reserved_at(p.lat, p.lon):
                continue
            if best is None or d < best[0]:
                best = (d, (icao, i))
        return best[1] if best is not None else None

    def _arriving(self, plane: Plane, f: Flight) -> bool:
        """Taxiing in (a stand ahead is where it's going), not out: seen landing, or bound here, and never pushed back
        off a stand. Departures taxiing out slowly past free stands were put on one ("on its stand"), let go as they
        moved on, put on the next: a 787 jumping about O'Hare's apron, into the user's path and back."""
        if plane.airborne_seen:
            return True
        if plane.left_stand:
            return False
        route = self.routes(plane.callsign)
        return route is None or route.destination == self._near_airport(f.lat, f.lon)

    def _onto_stand(self, plane: Plane, spot: tuple[str, int], now: float) -> list[Any]:
        """Turned onto its stand and stopped on the marker, facing the terminal as the stand has it: the real one
        about to switch its transponder off (and the receivers losing it among the buildings) was carried on, through
        the terminal."""
        out: list[Any] = []
        for other in [p for p in self.planes.values() if p.spot == spot and p is not plane]:
            out += self._remove(other)  # one parked there gives way to the real one coming in
        plane.spot, plane.mode, plane.parked_t, plane.arrived = spot, "parked", now, True
        lat, lon = self._spot_latlon(spot)
        f = plane.flight
        metres = haversine_nm(f.lat, f.lon, lat, lon) * M_PER_NM if f is not None else 0.0
        self._did(f"{plane.callsign or 'An arrival'} on its stand")
        blend = max(BLEND_MIN_S, metres / TAXI_IN_MPS)
        out.append(self._send(plane, AiTrack(object_id=plane.object_id, lat=lat, lon=lon, alt_ft=self._elev(lat, lon),
                                             hdg=self._spot_heading(spot), on_ground=True, blend_s=blend), now))
        return out + self._lights(plane, on_ground=True, gs=0.0, agl=0.0, parked=True)

    def _spot_for(self, f: Flight) -> tuple[str, int] | None:
        """The parking spot a live aircraft standing still is on (the sim's spot within a few metres of the real)."""
        icao = self._near_airport(f.lat, f.lon)
        if icao is None:
            return None
        geo = self._geo(icao)
        xy = geo.xy(f.lat, f.lon)
        best = min(((math.dist(xy, geo.xy(p.lat, p.lon)), i) for i, p in enumerate(geo.airport.parking)), default=None)
        if best is None or best[0] > SNAP_M:
            return None
        taken = {p.spot for p in self.planes.values() if p.live and p.spot is not None}
        return None if (icao, best[1]) in taken else (icao, best[1])

    def _pops_in(self, lat: float, lon: float, now: float, first_s: float = FIRST_LOT_S) -> bool:
        """Too near the user on the ground to be made now without being seen to appear: an A321 was made on the stand
        beside the one the user had just pushed back from, 41 m away. (The first lot, when the traffic comes on, is
        made wherever it is, but never on the user or just beside them: a departure joined at the holding point they
        were standing on.) It's made later, once the user has gone on."""
        own = self.own
        if own is None or not own.on_ground or self._first_t is None:
            return False
        d = haversine_nm(lat, lon, own.lat, own.lon) * M_PER_NM
        return d < (ON_USER_M if now - self._first_t <= first_s else IN_VIEW_M)

    def _reserved_at(self, lat: float, lon: float) -> bool:
        if self._own_stand is not None and haversine_nm(lat, lon, *self._own_stand) * M_PER_NM < RESERVED_M:
            return True  # (planes were put on the user's gate as the pushback left it)
        # The gate ATC gave: as far round it as ATC looks for an aircraft on it (its radius), or ours beside it counts
        return any(haversine_nm(lat, lon, a, b) * M_PER_NM < max(RESERVED_M, self._stand_radius(a, b) + 5)
                   for a, b in self.atc.reserved())

    def _stand_radius(self, lat: float, lon: float) -> float:
        """The radius of the parking spot at ``lat, lon`` (the gate ATC gave), 0 when there's none there."""
        key = (round(lat, 6), round(lon, 6))
        if key not in self._radius_at:
            self._radius_at[key] = self._find_radius(lat, lon)
        return self._radius_at[key]

    def _find_radius(self, lat: float, lon: float) -> float:
        icao = self._near_airport(lat, lon, 3.0)
        airport = self.airports.get(icao) if icao else None
        if airport is None:
            return 0.0
        spot = min(airport.parking, key=lambda p: (p.lat - lat) ** 2 + (p.lon - lon) ** 2, default=None)
        if spot is None or haversine_nm(lat, lon, spot.lat, spot.lon) * M_PER_NM > 5:
            return 0.0
        return spot.radius_m

    def _spot_wanted_now(self, spot: tuple[str, int]) -> bool:
        """A planned parking spot that's become the user's: the gate ATC gave them, or on their taxi route in."""
        lat, lon = self._spot_latlon(spot)
        if self._reserved_at(lat, lon):
            return True
        route = self.atc.user_taxi()
        if route is None or route[0] != spot[0]:
            return False
        return any(haversine_nm(lat, lon, a, b) * M_PER_NM < USER_ROUTE_CLEAR_M for a, b in route[1])

    def planned_spots(self, icao: str) -> set[int]:
        """The parking spots at ``icao`` LocalTC has an aircraft on, or about to make one on: ATC gives the user none
        of them (one given free was filled by LocalTC a minute later, "gate no longer available")."""
        return {p.spot[1] for p in self.planes.values() if p.spot is not None and p.spot[0] == icao}

    @staticmethod
    def _extra(plane: Plane) -> bool:
        """Only parked there to fill a gate: no real flight's."""
        return plane.mode == "parked" and not plane.live and not plane.callsign

    def _clear_reserved(self) -> list[Any]:
        """The gate ATC gave the user (and where the user stands) kept clear: anything of LocalTC's there goes."""
        out: list[Any] = []
        reserved = self.atc.reserved()
        if not reserved:
            return out
        for plane in list(self.planes.values()):
            if plane.spot is None or plane.object_id is None:
                continue
            lat, lon = self._spot_latlon(plane.spot)
            if any(haversine_nm(lat, lon, a, b) * M_PER_NM < RESERVED_M for a, b in reserved):
                if not self._extra(plane) and self._in_sight_off_it(lat, lon):
                    # (One only there to fill the gate goes all the same: the gate they asked for is theirs)
                    continue  # in the user's sight: it stays, and ATC gives them another gate (as with anyone's)
                self._did(f"{plane.callsign or 'An aircraft'} moved off the gate you were given")
                out += self._remove(plane)
        return out

    def _on_runway(self, lat: float, lon: float) -> bool:
        near = self._near_airport(lat, lon, 3.0)
        geo = self._geo(near) if near else None
        return geo is not None and geo.runway_at(lat, lon) is not None

    def _stale_on_runway(self, plane: Plane, f: Flight, geo: AirportGeometry, now: float) -> list[Any] | None:
        """A live one stood on a runway with no reports: lined up along it (the feed lost it there), LocalTC takes off
        with it; anything else is taken away out of the user's sight, or ``RUNWAY_STALE_MAX_S`` on whatever (a runway
        isn't kept blocked). None: it stays for now."""
        runway = geo.runway_at(f.lat, f.lon)
        end = runway.end_for_heading(f.track, 30) if runway is not None else None
        if end is not None and f.gs_kt < 60 and plane.object_id is not None \
                and not self._users_runway_at(geo, f.lat, f.lon, now) and not self._arrival_close(geo, end):
            plane.local = Local(f.lat, f.lon, geo.airport.elev_ft, f.track, 0.0, 0.0, True, started=now,
                                runway=(geo.icao, end.ident), owned=True, stage="line_up", stage_t=now)
            plane.runway = (geo.icao, end.ident)
            self._kept_off[plane.key] = now + EARLY_KEPT_OFF_S  # (heard again later: not made a second time)
            self._did(f"{plane.callsign or 'An aircraft'} lined up on {end.ident} with no reports: LocalTC flies its takeoff")
            return self._release(plane, now)
        lat, lon = f.lat, f.lon
        if self._out_of_view(lat, lon) or now - f.t > RUNWAY_STALE_MAX_S:
            self._did(f"{plane.callsign or 'An aircraft'} stood on the runway with no reports: taken away")
            return self._remove(plane)
        return None

    def _in_sight_off_it(self, lat: float, lon: float) -> bool:
        """Where the user would see it vanish, and not so near them that it's in their way (on the stand they're pulling
        into): it isn't taken away there."""
        own = self.own
        if own is None or self._out_of_view(lat, lon):
            return False
        return haversine_nm(lat, lon, own.lat, own.lon) * M_PER_NM > ON_USER_M

    # --- parked aircraft ---------------------------------------------------------------------------------------

    def _night(self) -> bool:
        hour = self._local_hour(self.own.lon) if self.own is not None else 12.0
        return hour < 6.5 or hour > 19.5

    def _local_hour(self, lon: float) -> float:
        zulu = self.own.zulu_s if self.own is not None and self.own.zulu_s is not None else 12 * 3600.0
        return (zulu / 3600.0 + lon / 15.0) % 24

    def occupancy(self, airport: Airport, live_here: int) -> float:
        """The share of an airport's gates with an aircraft at them now: by the hour, and how big and busy it is
        (a hub keeps more aircraft on the ground than a field few airlines fly to; the live flights there now show
        how busy it is today)."""
        hour = self._local_hour(airport.lon)
        base = BY_HOUR[int(hour) % 24]
        gates = sum(1 for p in airport.parking if p.kind.startswith("gate"))
        size = 1.0 if gates >= 60 else 0.85 if gates >= 20 else 0.6 if gates else 0.4
        busy = min(1.1, 0.85 + 0.25 * (live_here / max(gates, 1)) * 4) if gates else 1.0
        return max(0.1, min(0.95, base * size * busy))

    def _vehicles_at(self) -> str:
        """The airport the ground vehicles drive about: the one the user is on the ground at."""
        own = self.own
        if own is None or not own.on_ground:
            return ""
        # One with runways: the sim's nearest "airport" to a stand at Paris was VOLC3, a point with none, and Paris's
        # departures were replayed there, so nobody pushed back at Paris.
        near = min(((haversine_nm(own.lat, own.lon, a.lat, a.lon), icao) for icao, a in self.airports.items()
                    if a.runways), default=None)
        return near[1] if near is not None and near[0] <= PARKED_AROUND_NM else ""

    def _parked_airports(self) -> list[str]:
        """The airport the user is on the ground at, slowed down, if it has gates; flying, the destination once it's
        within ``PRELOAD_NM``: what stands where is worked out then, so the gate ATC gives is never one of them."""
        own = self.own
        dest = self.atc.destination()
        if not own.on_ground and dest and (a := self.airports.get(dest)) is not None \
                and any(p.kind.startswith(("gate", "ramp")) for p in a.parking) \
                and haversine_nm(own.lat, own.lon, a.lat, a.lon) <= PRELOAD_NM:
            return [dest]
        if not own.on_ground or own.gs_kt > PARKED_SLOW_KT:
            return []
        near = sorted((haversine_nm(own.lat, own.lon, a.lat, a.lon), icao) for icao, a in self.airports.items()
                      if any(p.kind.startswith(("gate", "ramp")) for p in a.parking))
        return [near[0][1]] if near and near[0][0] <= PARKED_AROUND_NM else []

    def _parked(self, now: float) -> list[Any]:
        out: list[Any] = []
        here = self._parked_airports()
        # An airport left behind: its parked aircraft go (flying, once it's a few miles behind: still there at 6,000 ft
        # thirty miles out, "by now static aircraft at the airport don't make much sense"; the real ones stay longer).
        for icao in list(self.parked_at):
            a = self.airports.get(icao)
            away = haversine_nm(self.own.lat, self.own.lon, a.lat, a.lon) if a is not None else math.inf
            if a is None or (icao not in here and (away > PARKED_LEAVE_NM
                                                   or (not self.own.on_ground and away > PARKED_LEAVE_FLYING_NM))):
                self.parked_at.discard(icao)
                for plane in [p for p in self.planes.values() if not p.live and p.spot and p.spot[0] == icao]:
                    out += self._remove(plane)
        made = 0
        statics = [p for p in self.planes.values() if self._extra(p) and p.object_id is not None]
        if self._static_most is not None and len(statics) > self._static_most and now >= self._parked_next \
                and (away := [p for p in statics if p.spot is not None
                              and not self._in_sight_off_it(*self._spot_latlon(p.spot))]):
            # The sim short of frames: the furthest of them, one at a time, out of the user's sight
            self._parked_next = now + PARKED_EVERY_S
            out += self._remove(max(away, key=lambda p: self._dist_nm(*self._spot_latlon(p.spot))))
            statics = statics[1:]
        for icao in here:
            out += self._make_room(icao, now)
            airport = self.airports[icao]
            mine = [p for p in self.planes.values() if not p.live and p.spot and p.spot[0] == icao]
            if icao not in self.parked_at:
                self.parked_at.add(icao)
                self._plan_parked(icao, now)
            # Flying in: the live ones first, these as the field comes up, as far out as they went on the way out ("that
            # opposite way around for arriving aircraft"), none on short final; until then only planned (so ground never
            # gives the pilot a gate about to be filled).
            standing = sum(1 for p in mine if p.object_id is not None and p.spot[1] in self._gate_like(icao))
            if self._leaving() and self.own.gs_kt > 3:
                # Off the stand and on the way out: what isn't there by now isn't made any more. Calgary's gates filled up
                # behind the user as they taxied off (a dozen in a minute), seen by nobody and paid for in frames.
                for plane in [p for p in mine if p.object_id is None and p.request_id not in self.by_request]:
                    del self.planes[plane.key]
                    mine.remove(plane)
            for plane in mine:
                if self._slow and standing >= GATES_SLOW_MAX and plane.object_id is None:
                    continue  # the sim short of frames already: no more of them
                if self._static_most is not None and plane.object_id is None and len(statics) >= self._static_most:
                    continue
                if plane.object_id is None and plane.request_id not in self.by_request \
                        and self._spot_wanted_now(plane.spot):
                    # The gate ATC has given the user since it was planned, or on the user's way in: not made there
                    del self.planes[plane.key]
                    continue
                if not self.own.on_ground and not STATIC_IN_NM[0] <= self._dist_nm(airport.lat, airport.lon) <= STATIC_IN_NM[1]:
                    continue
                if plane.object_id is None and plane.request_id not in self.by_request and made < PARKED_PER_TICK \
                        and now >= self._parked_next \
                        and not self._pops_in(*self._spot_latlon(plane.spot), now, first_s=FIRST_STATIC_S):
                    made += 1
                    self._parked_next = now + PARKED_EVERY_S
                    out += self._create_parked(plane, airport, now)
        return out

    def _make_room(self, icao: str, now: float) -> list[Any]:
        """The gates fuller than the hour's share as real ones come in (live arrivals, replayed departures): one
        made to fill them, out of the user's sight, goes every ``ROOM_EVERY_S`` until they aren't ("the static aircraft
        should despawn eventually to leave space for live aircraft": their number is "up to", not always all of it)."""
        if self.s.gates != "auto" or icao not in self._gate_share or now < self._room_next.get(icao, 0.0):
            return []
        gate_like = self._gate_like(icao)
        at_gates = [p for p in self.planes.values() if p.spot is not None and p.spot[0] == icao
                    and p.spot[1] in gate_like and p.object_id is not None]
        wanted = round(self._gates_here * min(self._gate_share[icao], GATES_AUTO_MAX))
        real = sum(1 for p in at_gates if not self._extra(p))
        fillers = [p for p in at_gates if self._extra(p) and not self._in_sight_off_it(*self._spot_latlon(p.spot))]
        if len(at_gates) <= wanted or not real or not fillers:
            return []  # (as planned, or nobody real there yet: the fill is the hour's)
        self._room_next[icao] = now + ROOM_EVERY_S
        own = self.own
        far = max(fillers, key=lambda p: haversine_nm(*self._spot_latlon(p.spot), own.lat, own.lon) if own else 0.0)
        self._did(f"A parked {far.title} made room at {self.airports[icao].parking[far.spot[1]].name.title()} for the "
                  f"real ones ({len(at_gates)} at the gates, {wanted} this hour)")
        return self._remove(far)

    def _plan_parked(self, icao: str, now: float) -> None:
        """Which spots get an aircraft (and which), worked out once per visit: the same every time for the same hour."""
        airport = self.airports[icao]
        live_here = sum(1 for f in self.flights.values() if haversine_nm(f.lat, f.lon, airport.lat, airport.lon) < 8)
        share = self.occupancy(airport, live_here)
        self._gate_share[icao] = share
        hour = int(self._local_hour(airport.lon))
        rng = random.Random(zlib.crc32(f"{icao}:{hour}:{self.seed}".encode()))
        airlines = self._airlines_at(icao)
        gate_like = self._gate_like(icao)
        self._gates_here = len(gate_like)
        served = any(f.airline and haversine_nm(f.lat, f.lon, airport.lat, airport.lon) < 8 for f in self.flights.values())
        if served and any(r.length_m >= RUNWAY_SHORT_M for r in airport.runways):
            # Airliners come and go here (the live ones), on a runway they need: never a small field's ramps of Cessnas,
            # however few spots the scenery calls gates
            self._gates_here = max(self._gates_here, REGIONAL_GATES)
        # The GA ramps' models already there from this visit's earlier plans count (it was counted afresh each plan:
        # one re-planned an hour on had the cap over again, and the one TBM came back)
        self._ga_standing = Counter(
            (p.title, p.livery) for p in self.planes.values()
            if p.spot is not None and p.spot[0] == icao and p.mode == "parked" and p.spot[1] < len(airport.parking)
            and airport.parking[p.spot[1]].kind.startswith("ramp_ga") and p.spot[1] not in gate_like)
        radii = geo.stand_radii if (geo := self._geo(icao)) is not None else ()
        ga_spots = sum(1 for i, p in enumerate(airport.parking) if p.kind.startswith("ramp_ga") and i not in gate_like
                       and not (self._gates_here >= REGIONAL_GATES
                                and (radii[i] if i < len(radii) else p.radius_m) >= REMOTE_STAND_M))
        filled = ga_spots if self.s.parked_fill == "fixed" else ga_spots * min(1.0, share)
        self._ga_cap = max(GA_SAME_MODEL, math.ceil(filled * GA_SAME_SHARE))
        taken = [self._spot_latlon(p.spot) for p in self.planes.values() if p.spot is not None and p.spot[0] == icao]
        free: dict[bool, list[int]] = {False: [], True: []}  # at a gate or not: the spots nobody's at
        for i, p in enumerate(airport.parking):
            if not p.kind.startswith(("gate", "ramp")):
                continue
            if any(haversine_nm(p.lat, p.lon, a, b) * M_PER_NM < max(p.radius_m, 15) for a, b in taken + self.native_spots):
                continue  # a real one is there, or the sim's own
            if self.own is not None and haversine_nm(p.lat, p.lon, self.own.lat, self.own.lon) * M_PER_NM < CLEAR_OF_USER_M:
                continue
            if self._reserved_at(p.lat, p.lon):
                continue
            free[i in gate_like].append(i)
        made: list[str] = []
        plans: list[tuple[bool, str, list[int], int]] = []
        for at_gate, fill, most in ((False, self.s.parked_fill if self.s.parked else "none", self.s.max_parked),
                                    (True, self.s.gates, self.s.max_gates)):
            spots = free[at_gate]
            if fill == "none" or not spots:
                continue
            rng.shuffle(spots)
            if fill == "fixed":
                wanted = len(spots)
            elif at_gate:  # the share of all the gates, the real ones at them counted, and never every one
                busy = self._gates_here - len(spots)
                wanted = int(round(self._gates_here * min(share, GATES_AUTO_MAX))) - busy
            else:
                wanted = int(round(len(spots) * share))
            have = sum(1 for p in self.planes.values() if not p.live and p.spot is not None
                       and p.spot[0] in self.airports and len(self.airports[p.spot[0]].parking) > p.spot[1]
                       and (p.spot[1] in self._gate_like(p.spot[0])) == at_gate)
            plans.append((at_gate, fill, spots, max(0, min(wanted, most - have))))
        # The static ones all together, ramps and gates: never more than ``max_parked`` (the first "Up to"), the ramps
        # on. 30 chosen, Kennedy had 30 on its ramps and 30 more at its gates, 60 standing about: "WAY too much
        # traffic". Shared by how many each wanted, the gates first with what's left over. (The ramps off: the gates'
        # own limit alone.)
        standing = sum(1 for p in self.planes.values() if p.key.startswith("parked:"))
        budget = max(0, self.s.max_parked - standing)
        asked = sum(count for *_, count in plans)
        if self.s.parked and asked > budget:
            cut = [count * budget // asked for *_, count in plans]
            spare = budget - sum(cut)
            for k in sorted(range(len(plans)), key=lambda k: not plans[k][0]):  # (the gates first)
                more = min(spare, plans[k][3] - cut[k])
                cut[k] += more
                spare -= more
            plans = [(at_gate, fill, spots, c) for (at_gate, fill, spots, _), c in zip(plans, cut)]
        for at_gate, fill, spots, count in plans:
            # Nearest the user first (what's seen from the gate), and drawn with a few models over and over.
            if self.own is not None:
                spots.sort(key=lambda i: haversine_nm(self.own.lat, self.own.lon, airport.parking[i].lat,
                                                      airport.parking[i].lon))
            used: dict[tuple[str, str], list[tuple[str, str]]] = {}  # (size, airline) -> the models drawn with
            n = 0
            radii = geo.stand_radii if (geo := self._geo(icao)) is not None else ()

            def size_of(i: int) -> str:
                spot = airport.parking[i]
                radius = radii[i] if i < len(radii) else spot.radius_m
                kind = "gate_medium" if radius > spot.radius_m and radius >= MEDIUM_STAND_M else spot.kind
                if at_gate and not kind.startswith("gate"):  # (a gate the scenery typed as a GA ramp: by its size)
                    kind = "gate_heavy" if radius >= 30 else "gate_medium" if radius >= MEDIUM_STAND_M else "gate_small"
                return kind

            # Each size of gate keeps some free for the arrivals: filled nearest the user first, Helsinki's S and W
            # gates round the user's A350 had 13 of their 14 heavy stands taken ("where do the live planes even taxi to?")
            left = Counter(size_of(i) for i in spots) if at_gate and fill == "auto" else Counter()
            keep = {k: max(GATES_FREE_EACH, math.ceil(v * (1 - GATES_AUTO_MAX))) for k, v in left.items()}
            for i in spots:
                if n >= max(0, count):
                    break
                spot = airport.parking[i]
                radius = radii[i] if i < len(radii) else spot.radius_m
                kind = size_of(i)
                if keep:
                    if left[kind] <= keep[kind]:
                        continue
                    left[kind] -= 1
                model = self._parked_model(kind, radius, airlines, rng, used, seed=f"{icao}{i}")
                if model is None:
                    continue
                plane = Plane(f"parked:{icao}:{i}", 0, model[0], model[1], spot=(icao, i), mode="parked", created_t=now)
                self.planes[plane.key] = plane
                n += 1
            made.append(f"{n} at the {'gates' if at_gate else 'ramps'}")
        what = "night" if self._night() else "day"
        if made:
            self._did(f"Aircraft parked at {icao}: {', '.join(made)} ({round(share * 100)}% busy this {what})")

    def _gate_like(self, icao: str) -> frozenset[int]:
        """The spots at ``icao`` that are airliners' gates: the ones the scenery calls gates, and the "GA ramps" it named
        a gate or put among them (Kennedy's Gate 31, 32 and 33 are RAMP_GA_LARGE: a TBM stood at a jetway)."""
        cached = self._gate_spots.get(icao)
        if cached is not None:
            return cached
        airport = self.airports.get(icao)
        if airport is None:
            return frozenset()
        gates = [p for p in airport.parking if p.kind.startswith("gate")]
        out = set()
        for i, p in enumerate(airport.parking):
            if p.kind.startswith("gate"):
                out.add(i)
            elif p.kind.startswith("ramp_ga") and (p.name.upper().startswith("GATE") or any(
                    haversine_nm(p.lat, p.lon, g.lat, g.lon) * M_PER_NM < NEAR_GATES_M for g in gates)):
                out.add(i)
        self._gate_spots[icao] = frozenset(out)
        return self._gate_spots[icao]

    def _airlines_at(self, icao: str) -> Counter:
        """The airlines whose aircraft stand at ``icao``'s gates (airlines.py): the live flights to and from it (their
        routes), the ones close by, its own based airlines, else its country's."""
        airport = self.airports[icao]
        flown: Counter = Counter()
        near: Counter = Counter()
        for f in self.flights.values():
            if not f.airline:
                continue
            route = self.routes(f.callsign)
            if route is not None and icao in (route.origin, route.destination):
                flown[f.airline] += 1
            elif route is None and haversine_nm(f.lat, f.lon, airport.lat, airport.lon) < 15:
                near[f.airline] += 1
        return airline_data.weights(icao, flown, near)

    def _parked_model(self, kind: str, radius_m: float, airlines: Counter, rng: random.Random,
                      used: dict[tuple[str, str], list[tuple[str, str]]] | None = None,
                      seed: str = "") -> tuple[str, str] | None:
        """A model for a parking spot of that kind and size: an airline's that flies here (by its share), one of the
        models already drawn there when the airport has its few (``PARKED_MODELS``)."""
        used = {} if used is None else used
        gates = self._gates_here
        if kind.startswith("ramp_ga") and gates >= REGIONAL_GATES and radius_m >= REMOTE_STAND_M:
            kind = "remote_stand"  # an airliner's stand by its size (below), the airport's airlines
        elif kind.startswith("ramp_ga"):
            # What stands on a GA ramp there: business jets at a hub (no Cessnas at Heathrow), turboprops and jets
            # at a mid-size airport, light aircraft only at a small field. None installed of those: left empty, never
            # a light aircraft in their place.
            # Each spot its own type and livery (``seed``), no one model more than ``_ga_cap`` of them, a few models
            # in all (memory); none fits: the spot's left empty.
            types = BIZJET_TYPES if gates >= HUB_GATES else TURBOPROP_TYPES if gates >= REGIONAL_GATES else GA_TYPES
            cap = getattr(self, "_ga_cap", GA_SAME_MODEL)
            drawn = set(self._ga_standing)
            for t in rng.sample(types, k=len(types)):
                if radius_m > 0 and not fits_stand(radius_m, wingspan_m(t)):
                    continue  # (a Global on a Cessna's tie-down)
                m = self.picker.pick(t, seed=f"{seed}{t}{rng.random()}")
                if m is None or (types is not GA_TYPES and _light(m[0])) \
                        or sum(n for (title, _), n in self._ga_standing.items() if title == m[0]) >= cap:  # (in any livery)
                    continue
                if m not in drawn and len(drawn) >= GA_MODELS:
                    continue
                self._ga_standing[m] += 1
                return m
            return None
        if kind.startswith("ramp_cargo"):
            def cargo() -> tuple[str, str] | None:  # a cargo airline's colours, else any airline's: never unpainted
                for t in rng.sample(CARGO_TYPES, k=len(CARGO_TYPES)):
                    for airline in rng.sample(CARGO_AIRLINES, k=3):
                        if (m := self.picker.pick(t, airline, seed=str(rng.random()))) is not None and _liveried(m):
                            return m
                return next((m for t in CARGO_TYPES if (m := self.picker.painted(t, rng)) is not None), None)
            return self._reuse(used, ("ramp_cargo", ""), rng, cargo)
        small = "small" in kind or radius_m < MEDIUM_STAND_M
        size = "heavy" if "heavy" in kind or radius_m >= 30 else "small" if small else "medium"
        names = list(airlines)
        weights = [airlines[n] for n in names]
        airline = rng.choices(names, weights)[0] if names else ""
        types = TYPES_BY_SIZE[size]
        if radius_m >= JETWAY_FIRST_M:  # (none of the ones that take a jetway installed: as it was)
            types = tuple(t for t in types if t not in NO_JETWAY_TYPES and (m := self.picker.pick(t, "", seed=seed)) is not None
                          and (parsed := parse_model(*m)) is not None and parsed.type.upper() not in NO_JETWAY_TYPES) or types

        def pick() -> tuple[str, str] | None:
            drawn = used.get((size, airline), [])  # (another of its fleet before one of these again: Avianca's four)
            for name in [airline] + [n for n in rng.choices(names, weights, k=3) if n != airline] if names else [""]:
                found = [m for kind_code in rng.sample(types, k=len(types))
                         if (m := self.picker.pick(kind_code, name, seed=str(rng.random()))) is not None and _liveried(m)]
                if found:
                    return next((m for m in found if m not in drawn), found[0])
            # None of the airlines here installed in that size: another airline's colours, never a white one.
            return next((m for t in rng.sample(types, k=len(types))
                         if (m := self.picker.painted(t, rng)) is not None), None)

        return self._reuse(used, (size, airline), rng, pick)

    @staticmethod
    def _reuse(used: dict[tuple[str, str], list[tuple[str, str]]], key: tuple[str, str], rng: random.Random,
               pick: Callable[[], tuple[str, str] | None]) -> tuple[str, str] | None:
        """A new model while the airport has few, else one already there (of that airline and size if it has one)."""
        models = {m for ms in used.values() for m in ms}
        if key in used and (len(models) >= PARKED_MODELS or len(used[key]) >= 2):
            return rng.choice(used[key])
        if len(models) >= PARKED_MODELS:
            same_size = [m for k, ms in used.items() if k[0] == key[0] for m in ms]
            if same_size:
                return rng.choice(same_size)
        model = pick()
        if model is not None:
            used.setdefault(key, []).append(model)
        return model

    def _create_parked(self, plane: Plane, airport: Airport, now: float = 0.0) -> list[Any]:
        plane.request_id = self._request()
        self.by_request[plane.request_id] = plane
        return [self._gate_spawn(plane, airport.icao.upper(), plane.spot[1], "", now)]

    # --- ATC ---------------------------------------------------------------------------------------------------

    def _atc(self, now: float) -> list[Any]:
        """The user has the runway: real flights about to use it are sent around or held short."""
        out: list[Any] = self._in_the_way(now)
        user = self.atc.user_runway()
        if user is not None:
            self._user_runway, self._user_runway_t = user, now
        out += self._give_way(now)
        held = sorted((p for p in self.planes.values() if p.mode == "hold"), key=lambda p: p.local.started if p.local else 0)
        if user is None:
            # One at a time: the first held goes once the user's been off the runway a while, the next spaced after.
            if held and now - self._user_runway_t >= HELD_RELEASE_S and now - self._released_t >= self._wake_gap(held[0], DEPARTURE_GAP_S):
                self._released_t, self._released_wake = now, self._wake_of(held[0])
                out += self._release(held[0], now)
            return out
        icao, end_ident, kind = user
        geo = self._geo(icao)
        end = geo.end(end_ident) if geo is not None else None
        if end is None:
            return out
        runway = end.runway
        for plane in list(self.planes.values()):
            if plane.mode not in ("live", "approach", "landing") or plane.flight is None or plane.object_id is None \
                    or not plane.callsign:
                continue
            loc = plane.local
            flown = plane.mode in ("approach", "landing") and loc is not None
            lat, lon, alt, hdg = (loc.lat, loc.lon, loc.alt_ft, loc.hdg) if flown else self._where(plane, now)
            f = plane.flight
            if flown and loc.on_ground:
                continue
            if flown and loc.runway is not None and (theirs := geo.end(loc.runway[1])) is not None \
                    and loc.runway[0] == geo.icao and theirs.runway is not runway:
                continue  # landing on the parallel: over 30L's threshold at Dubai it was sent around for the user on 30R
            if flown or not f.on_ground:
                # The user rolling is off the runway in well under a minute: only one about to be over the threshold
                # goes round (JetBlue sent around 4 miles out as the user rolled, cleared with it 5.4 out).
                rolling = self.own is not None and self.own.on_ground and self.own.gs_kt >= ROLLING_USER_KT
                close = ROLLING_FINAL_NM if rolling else CLEARED_FINAL_NM if kind == "takeoff" else SHORT_FINAL_NM
                if kind == "on" and self.own is not None and self.own.on_ground and self.own.gs_kt >= TURNING_OFF_KT:
                    # Landed and taxiing off it: turning off (well off the runway's heading) it's clear in moments, and
                    # straight ahead slowing not long after. Haneda's A321 went round from four miles with the user
                    # almost off ("more leniency, I was almost vacated").
                    off = abs(((self.own.hdg_true - end.heading_true) + 540) % 360 - 180)
                    close = min(close, TURNING_OFF_FINAL_NM if 25.0 <= off <= 155.0 else ROLLOUT_FINAL_NM)
                final = geo.final_approach(lat, lon, hdg, max_distance_nm=close)
                if final is not None and final.end.runway is runway and alt - geo.airport.elev_ft < SHORT_FINAL_AGL \
                        and kind in ("takeoff", "on"):
                    out += self._go_around(plane, geo, final.end, now)
            elif f.gs_kt < 40:
                xy = geo.xy(lat, lon)
                if runway.contains(xy, 5.0):
                    # On the user's runway, slow (the real one lining up or crossing as the user was cleared): it can't
                    # be stopped there, and the user's roll was called off for it. Taken away; it comes back from the
                    # live data once it's gone.
                    self._did(f"{plane.callsign} taken off your runway {end.ident}")
                    self._kept_off[plane.key] = now + KEPT_OFF_S
                    out += self._remove(plane)
                elif 0 < runway.distance_to(xy) <= RUNWAY_NEAR_M and self._heading_onto(runway, xy, hdg, f.gs_kt):
                    # Short of it and heading onto it (to line up or to cross): held there.
                    out += self._hold(plane, geo, end, now)
        for plane in [p for p in self.planes.values() if p.mode == "hold" and p.local is not None]:
            if runway.contains(geo.xy(plane.local.lat, plane.local.lon), 5.0):
                self._did(f"{plane.callsign} taken off your runway {end.ident}")
                self._kept_off[plane.key] = now + KEPT_OFF_S
                out += self._remove(plane)
        return out

    def _in_the_way(self, now: float) -> list[Any]:
        """A real flight flying where the user is: JetBlue 1903 flew San Juan's final a tenth of a mile from the user,
        level with it, all the way to the runway (the real one landing at the same moment). Real positions can't be
        moved: on the user's final behind it, sent around; anywhere else, taken away (back from the live data once
        it's clear)."""
        own = self.own
        out: list[Any] = []
        if own is None or own.on_ground:
            return out
        for plane in list(self.planes.values()):
            if plane.mode not in ("live", "approach", "landing") or plane.flight is None or plane.object_id is None:
                continue
            loc = plane.local
            flown = plane.mode in ("approach", "landing") and loc is not None
            lat, lon, alt, hdg = (loc.lat, loc.lon, loc.alt_ft, loc.hdg) if flown else self._where(plane, now)
            if (flown and loc.on_ground) or (not flown and plane.flight.on_ground):
                continue
            if haversine_nm(lat, lon, own.lat, own.lon) > CONFLICT_NM or abs(alt - own.alt_msl_ft) > CONFLICT_FT:
                continue
            icao = self._near_airport(lat, lon, FINAL_NM + 3)
            geo = self._geo(icao) if icao else None
            final = geo.final_approach(lat, lon, hdg, max_distance_nm=FINAL_NM) if geo is not None else None
            mine = geo.final_approach(own.lat, own.lon, own.hdg_true, max_distance_nm=FINAL_NM) if geo is not None else None
            behind = final is not None and mine is not None and final.end.runway is mine.end.runway \
                and final.distance_nm >= mine.distance_nm
            if behind:
                out += self._go_around(plane, geo, mine.end, now)
            else:
                self._did(f"{plane.callsign or 'A flight'} taken away: in your way")
                self._kept_off[plane.key] = now + KEPT_OFF_S
                out += self._remove(plane)
        return out

    @staticmethod
    def _heading_onto(runway, xy: tuple[float, float], hdg: float, gs: float) -> bool:
        """Moving towards the runway (or stopped right by it): about to go onto it."""
        if gs < 2:
            return runway.distance_to(xy) < 60
        u = unit(hdg)
        ahead = (xy[0] + u[0] * 40, xy[1] + u[1] * 40)
        return runway.distance_to(ahead) < runway.distance_to(xy) or runway.contains(ahead, 5)

    def _say(self, callsign: str, kind: str, icao: str, runway: str, now: float) -> list[Any]:
        """Tower telling a real flight: each held short only if it hasn't just told another (two or three held at
        once was a string of calls); the departures go spaced anyway, and a go-around is always said."""
        if kind == "hold_short":
            if now - self._call_t < CALL_GAP_S:
                return []
            self._call_t = now
        return self.atc.say(callsign, kind, icao, runway)

    def _hold(self, plane: Plane, geo: AirportGeometry, end, now: float) -> list[Any]:
        lat, lon, alt, hdg = self._where(plane, now)
        plane.mode = "hold"
        plane.runway = (geo.icao, end.ident)
        plane.local = Local(lat, lon, alt, hdg, 0.0, 0.0, True, started=now)
        self._did(f"{plane.callsign} held short of {end.ident} for you")
        # Stopping where it is (taxiing at a few knots: a few metres on, not back to where it was).
        out = [self._send(plane, AiTrack(object_id=plane.object_id, lat=lat, lon=lon, alt_ft=alt, hdg=hdg, on_ground=True,
                                         blend_s=4.0), now)]
        return out + self._say(plane.callsign, "hold_short", geo.icao, end.ident, now)

    def _give_way(self, now: float) -> list[Any]:
        """On the ground, a real flight taxiing at the user stops and waits (the real one doesn't know the user is
        there); it goes on once the user is clear, catching up with the real one slowly."""
        out: list[Any] = []
        own = self.own
        for plane in list(self.planes.values()):
            if plane.object_id is None or plane.flight is None:
                continue
            if plane.mode == "give_way":
                lat, lon = plane.local.lat, plane.local.lon
                away = haversine_nm(lat, lon, own.lat, own.lon) * M_PER_NM
                behind = self._closing(lat, lon, plane.local.hdg, own) is None
                in_way = own.on_ground and not behind and away < GIVE_WAY_M
                if now - plane.give_way_t > GIVE_WAY_MAX_S and in_way:
                    # Waited its longest and the user's still right in its way: never driven through them (Kennedy:
                    # one went on through the user's aircraft), and only taken away where they can't see it go.
                    if self._out_of_view(lat, lon):
                        self._did(f"{plane.callsign or 'An aircraft'} waited for you too long: taken away out of sight")
                        out += self._remove(plane)
                    continue
                if away > GIVE_WAY_CLEAR_M or (behind and away > GIVE_WAY_M) or not own.on_ground \
                        or (now - plane.give_way_t > GIVE_WAY_MAX_S and not in_way):
                    plane.mode, plane.local, plane.gave_way_t = "live", None, now
                    out += self._track(plane, now)
                continue
            f = plane.flight
            if plane.mode != "live" or not f.on_ground or f.gs_kt < 3 or not own.on_ground:
                continue
            if now - plane.gave_way_t < GIVE_WAY_AGAIN_S:
                continue  # just went on: stopping again at once was a stop-start every 2 s in front of the user
            lat, lon, alt, hdg = self._where(plane, now)
            closest = self._closing(lat, lon, hdg, own, f.gs_kt)
            if closest is not None and closest < GIVE_WAY_M:
                plane.mode, plane.give_way_t = "give_way", now
                plane.local = Local(lat, lon, alt, hdg, 0.0, 0.0, True, started=now)
                self._did(f"{plane.callsign or 'An aircraft'} gave way to you")
                out.append(self._send(plane, AiTrack(object_id=plane.object_id, lat=lat, lon=lon, alt_ft=alt, hdg=hdg,
                                                     on_ground=True, blend_s=5.0), now))
        return out

    def _queued(self, plane: Plane, now: float) -> float | None:
        """Another on the ground just ahead of ``plane``, going the same way, LocalTC's or the sim's own: how far ahead
        (metres), to stop behind it; None with nobody there (or only one stood there ``QUEUE_STUCK_S``: gone round).
        (The sim's own were only the safety net's: LocalTC's queued up to them as to a wall, then took them for
        something stuck and went round the line at the holding point.)"""
        loc = plane.local
        nearest, leader, stuck = None, None, False
        for key, lat, lon, hdg, waiting in self._ahead_candidates(plane, now):
            if abs(((hdg - loc.hdg + 540) % 360) - 180) > QUEUE_SAME_WAY_DEG:
                continue
            d = haversine_nm(loc.lat, loc.lon, lat, lon) * M_PER_NM
            if d > QUEUE_M:
                continue
            bearing = bearing_deg(loc.lat, loc.lon, lat, lon)
            if abs(((bearing - loc.hdg + 540) % 360) - 180) <= QUEUE_CONE_DEG:
                w = loc.behind
                # Waiting its turn (at the holding point, in the line itself, for its clearance) is a queue however long
                # it lasts: gone round, the 787 drove into the A330 ahead of it and two stood on one holding point.
                if w is not None and w[0] == key and now - w[1] > (QUEUE_WAITING_STUCK_S if waiting else QUEUE_STUCK_S) \
                        and haversine_nm(w[2], w[3], lat, lon) * M_PER_NM < 5:
                    stuck = True
                    continue  # stood there all this time: not a queue, an obstacle (in the sim they pass through)
                if nearest is None or d < nearest:
                    nearest, leader = d, (key, lat, lon)
        if leader is None:
            loc.behind = loc.behind if stuck else None
        elif loc.behind is None or loc.behind[0] != leader[0] or haversine_nm(
                loc.behind[2], loc.behind[3], leader[1], leader[2]) * M_PER_NM >= 5:
            loc.behind = (leader[0], now, leader[1], leader[2])  # a new one ahead, or it moved
        if leader is not None and leader[0].startswith("sim:") and nearest is not None \
                and nearest - QUEUE_GAP_M < 10 and not loc.waiting_for:
            loc.waiting_for = leader[0]  # (in line behind the sim's own: the standoff check knows what it waits for)
        return nearest

    def _ahead_candidates(self, plane: Plane, now: float) -> list[tuple[str, float, float, float, bool]]:
        """Who ``plane`` might be in line behind: (key, lat, lon, heading, waiting its turn) for LocalTC's on the
        ground and the sim's own (a stopped one of the sim's going the same way is taken as waiting its turn)."""
        out = []
        for other in self.planes.values():
            there = other.local
            if other is plane or there is None or not there.on_ground or other.object_id is None or other.key in plane.local.past:
                continue
            waiting = there.stage in ("hold_short", "line_up", "start") or there.behind is not None or now < there.go_t
            out.append((other.key, there.lat, there.lon, there.hdg, waiting))
        loc = plane.local
        for lat, lon, hdg, gs, oid in self._native_ground:
            if abs(lat - loc.lat) < 0.002 and abs(lon - loc.lon) < 0.003:
                out.append((f"sim:{oid}", lat, lon, hdg, gs < 1.0))
        return out

    def _native_watch(self, now: float) -> None:
        """Since when each of the sim's own on the ground has stood still (a queue's wait, or something stuck)."""
        still = {}
        for _, _, _, gs, oid in self._native_ground:
            if gs < 1.0:
                still[oid] = self._native_still.get(oid, now)
        self._native_still = still

    @staticmethod
    def _closing(lat: float, lon: float, hdg: float, own: OwnshipState, gs_kt: float = 15.0) -> float | None:
        """How close one at ``lat, lon`` heading ``hdg`` comes to the user over the next ``GIVE_WAY_AHEAD_S`` (both
        moving on as they are), or None when it's moving away."""
        best, moving_closer = math.inf, False
        start = haversine_nm(lat, lon, own.lat, own.lon) * M_PER_NM
        for k in range(1, int(GIVE_WAY_AHEAD_S) + 1, 2):
            a = advance(lat, lon, hdg, gs_kt, 0.0, k)
            b = advance(own.lat, own.lon, own.hdg_true, own.gs_kt, 0.0, k)
            d = haversine_nm(a[0], a[1], b[0], b[1]) * M_PER_NM
            moving_closer = moving_closer or d < start - 5
            best = min(best, d)
        return best if moving_closer else None

    def _release(self, plane: Plane, now: float) -> list[Any]:
        """The user's done with the runway: the held one lines up on it and takes off (LocalTC flying it: the real
        one's long gone)."""
        user = self._user_runway
        icao = plane.runway[0] if plane.runway else user[0] if user else ""
        geo = self._geo(icao) if icao else None
        local = plane.local
        if geo is None or local is None:
            return self._remove(plane)
        xy = geo.xy(local.lat, local.lon)
        # The way it was held for (the way the user went: the runway in use), from where it waited.
        end = geo.end(plane.runway[1]) if plane.runway else None
        runway = end.runway if end is not None else min(geo.runways, key=lambda r: r.distance_to(xy))
        if end is None:
            end = min(runway.ends, key=lambda e: math.dist(e.threshold, xy))
        along, _ = runway.along_across(xy)
        u = unit(runway.ends[0].heading_true)
        on_line = (runway.center[0] + u[0] * along, runway.center[1] + u[1] * along)
        lat, lon = geo.frame.to_latlon(*on_line)
        plane.mode = "departing"
        climb = 10000 if self.replays.by_key(plane.key) is not None else 5000  # (a replay with no track goes on up)
        plane.local = Local(lat, lon, geo.airport.elev_ft, end.heading_true, 0.0, 0.0, True,
                            target_alt=geo.airport.elev_ft + climb, target_kt=250.0, accel=2.5, rotate_kt=150.0,
                            started=now, roll_after=now + ROLL_AFTER_CALL_S)
        self._did(f"{plane.callsign} cleared for takeoff {end.ident} after you")
        out = [self._send(plane, AiTrack(object_id=plane.object_id, lat=lat, lon=lon, alt_ft=geo.airport.elev_ft,
                                         hdg=end.heading_true, on_ground=True, blend_s=3.0), now)]
        if "takeoff" in plane.said:  # cleared at the holding point already: it rolls
            plane.local.roll_after = now + 3.0
            return out
        return out + self._say(plane.callsign, "takeoff", geo.icao, end.ident, now)

    def _go_around(self, plane: Plane, geo: AirportGeometry, end, now: float, why: str = "") -> list[Any]:
        """Sent around: climbing away on the runway heading to 3,000 ft, then (LocalTC's arrivals) flown round for
        another approach, to the runway ATC gives it then."""
        loc = plane.local
        flown = plane.mode in ("approach", "landing") and loc is not None
        lat, lon, alt, hdg = (loc.lat, loc.lon, loc.alt_ft, loc.hdg) if flown else self._where(plane, now)
        f = plane.flight
        gs = loc.gs_kt if flown else f.gs_kt
        light = loc.light if flown else f is not None and f.category in LIGHT_CATEGORIES
        tries = (loc.tries if flown else 0) + 1
        plane.mode = "go_around"
        plane.local = Local(lat, lon, alt, end.heading_true, max(gs, 70.0 if light else 140.0),
                            700.0 if light else 1800.0, False, target_alt=geo.airport.elev_ft + (1500 if light else 3000),
                            target_kt=90.0 if light else 200.0, accel=1.0, started=now, runway=(geo.icao, end.ident),
                            owned=True, light=light, tries=tries)
        self._did(f"{plane.callsign} sent around: {why or f'you had {end.ident}'}")
        return self._say(plane.callsign, "go_around", geo.icao, end.ident, now)

    def _approach_from(self, plane: Plane, loc: Local, geo: AirportGeometry, ident: str, now: float) -> list[Any]:
        """A go-around flown round for another approach, from where it is."""
        end = geo.end(ident)
        if end is None:
            return self._remove(plane)
        again = Local(loc.lat, loc.lon, loc.alt_ft, loc.hdg, loc.gs_kt, 0.0, False,
                      target_kt=FINAL_LIGHT_KT if loc.light else FINAL_KT, started=now, runway=(geo.icao, end.ident),
                      owned=True, light=loc.light, tries=loc.tries, pitch=loc.pitch)
        again.path = self._approach_path(geo, end, loc.lat, loc.lon, loc.hdg, loc.light)
        self._slot(plane, again, geo, end)
        plane.mode, plane.local = "approach", again
        self._did(f"{plane.callsign or 'An arrival'} round for another approach, runway {end.ident}")
        return []

    def _landing(self, plane: Plane, now: float) -> list[Any]:
        """A real arrival gone quiet on final (low, out of the receivers' sight): LocalTC flies it down the glide path,
        lands it and slows it on the runway, until the real one is heard again."""
        shown = self._shown_now(plane, now)
        lat, lon, alt, hdg = shown[:4] if shown is not None else self._where(plane, now)
        icao = self._near_airport(lat, lon, FINAL_NM + 3)
        geo = self._geo(icao) if icao else None
        if geo is not None and not self._could_be_landing(plane, geo, lat, lon, alt):
            return []
        if geo is not None and (ident := self._atc_landing(plane, geo, lat, lon, now)) is not None:
            return self._approach(plane, geo, ident, now)  # the runway ATC gives it, not the one it was lined up on
        final = geo.final_approach(lat, lon, hdg, max_distance_nm=FINAL_NM) if geo is not None else None
        if final is None:
            return []
        plane.mode = "landing"
        plane.local = Local(lat, lon, alt, final.end.heading_true, plane.flight.gs_kt, 0.0, False, target_kt=140.0,
                            started=now, runway=(geo.icao, final.end.ident))
        self._did(f"{plane.callsign or 'An arrival'} out of the receivers' sight on final {final.end.ident}: "
                  "LocalTC lands it")
        return []

    def _could_be_landing(self, plane: Plane, geo: AirportGeometry, lat: float, lon: float, alt: float) -> bool:
        """Gone quiet near ``geo`` the way a flight landing there does: low enough to be coming down to it, not
        climbing away, and not bound somewhere else by its route. An Avianca 787 at FL390 over St Maarten, on its way
        to Europe, went quiet while adsb.lol was busy: it was flown down in circles and landed there."""
        a = geo.airport
        miles = haversine_nm(lat, lon, a.lat, a.lon)
        if alt - a.elev_ft > max(QUIET_LANDING_AGL, miles * GLIDE_FT_NM * 1.5 + QUIET_LANDING_AGL):
            return False
        f = plane.flight
        if f is not None and f.vs_fpm > 300:
            return False
        route = self.routes(plane.callsign) if plane.callsign else None
        return route is None or not route.destination or route.destination == geo.icao

    # --- arrivals, LocalTC's -----------------------------------------------------------------------------------

    def _atc_landing(self, plane: Plane, geo: AirportGeometry, lat: float, lon: float, now: float) -> str | None:
        """The runway ATC gives this arrival at ``geo``: one of the ATIS's landing runways, by its size and where it
        is (None: ATC has none there, and the real one's own is kept)."""
        if not self.s.atc_control or self._no_runway.get(geo.icao, -1e9) > now or not self.atc.runways_known(geo.icao):
            return None
        f = plane.flight
        kind = (f.type or self.types(f.hex)) if f is not None else ""
        key = plane.callsign or plane.key
        ident = self.atc.runway_for(geo.icao, landing=True, aircraft_type=kind, lat=lat, lon=lon, key=key)
        if ident is None and (in_use := self.atc.runway_in_use(geo.icao)) is not None:
            # Nobody had asked for its ATIS yet: made now, and asked again
            ident = self.atc.runway_for(geo.icao, landing=True, aircraft_type=kind, lat=lat, lon=lon, key=key) or in_use
        if ident is None or geo.end(ident) is None:
            self._no_runway[geo.icao] = now + NO_RUNWAY_AGAIN_S
            return None
        return ident

    def _arrival_airport(self, plane: Plane, f: Flight) -> str | None:
        """The airport a flight in the air is coming in to, once it's within ``APPROACH_NM`` of it and below
        ``APPROACH_AGL``: its route's destination, else the airport it's descending towards (one with an airliner's
        runway, for an airliner). None: not one coming in here (yet). A light aircraft without a route only once it's
        low and close in (the trainers going round stay with the live data until they land)."""
        if f.on_ground or f.alt_ft is None or f.alt_ft > APPROACH_AGL + 14000:
            return None  # (up in the cruise: no airport to look for)
        alt = self._true_alt(f.alt_ft)
        light = f.category in LIGHT_CATEGORIES
        took_off = plane.runway[0] if plane.departed and plane.runway else ""
        route = self.routes(plane.callsign)
        if route is not None and route.destination:
            icao = route.destination
            a = self.airports.get(icao)
            if a is None or icao == took_off or f.vs_fpm > 500:
                return None  # bound somewhere else (or climbing away)
            close = haversine_nm(f.lat, f.lon, a.lat, a.lon) <= APPROACH_NM and alt - a.elev_ft <= APPROACH_AGL
            return icao if close else None
        if f.vs_fpm > 300:
            return None
        best = None
        for icao, a in self.airports.items():
            if icao == took_off or not a.runways:
                continue
            d = haversine_nm(f.lat, f.lon, a.lat, a.lon)
            agl = alt - a.elev_ft
            if d > APPROACH_NM or agl > APPROACH_AGL or (agl > d * GLIDE_FT_NM * 1.4 + 1000 and not (d <= 10 and agl < 3000)):
                continue  # too far, or too high to be coming down to it (on its way down to the next one along)
            if not light and max(r.length_m for r in a.runways) < RUNWAY_SHORT_M:
                continue  # the strip beside the hub
            if light and sum(1 for p in a.parking if p.kind.startswith("gate")) >= HUB_GATES \
                    and not ((geo := self._geo(icao)) is not None
                             and geo.final_approach(f.lat, f.lon, f.track, max_distance_nm=LIGHT_HUB_FINAL_NM) is not None):
                # A light aircraft with no route, descending near a hub: going to the field beside it (Flying Cloud, St
                # Paul by Minneapolis), not to the airliners' runways, unless it's lined up on one of them. They were
                # all flown in to MSP, slow, and the pilot held short for them one after another.
                continue
            toward = abs(((bearing_deg(f.lat, f.lon, a.lat, a.lon) - f.track + 540) % 360) - 180) < 90
            if light:
                if not (d <= 6.0 and agl < 2500 and f.vs_fpm < -300):
                    continue
            elif not ((f.vs_fpm < -300 and toward) or (d <= 10.0 and agl < 3000)):
                continue
            fit = abs(agl - d * GLIDE_FT_NM)  # the one it's on a 3 degree path to, not just the nearest
            if best is None or fit < best[0]:
                best = (fit, icao)
        return best[1] if best is not None else None

    def _arrival_runway(self, plane: Plane, f: Flight, now: float) -> tuple[AirportGeometry, str] | None:
        """A live arrival LocalTC takes from here: the airport it's coming in to and the runway ATC gives it."""
        if plane.mode != "live" or plane.object_id is None or not self.s.atc_control:
            return None
        icao = self._arrival_airport(plane, f)
        geo = self._geo(icao) if icao else None
        if geo is None:
            return None
        ident = self._atc_landing(plane, geo, f.lat, f.lon, now)
        return (geo, ident) if ident is not None else None

    def _approach(self, plane: Plane, geo: AirportGeometry, ident: str, now: float, tries: int = 0) -> list[Any]:
        """LocalTC flies it from where it's shown to ``ident``'s final (``_fly_approach``), then lands it."""
        end = geo.end(ident)
        shown = self._shown_now(plane, now)
        f = plane.flight
        if shown is not None:
            lat, lon, alt, hdg, gs = shown
        else:
            lat, lon, alt, hdg = self._where(plane, now)
            gs = f.gs_kt if f is not None else 180.0
        light = f is not None and f.category in LIGHT_CATEGORIES
        loc = Local(lat, lon, alt, hdg, max(gs, 60.0 if light else 120.0), min(0.0, f.vs_fpm if f is not None else 0.0),
                    False, target_kt=FINAL_LIGHT_KT if light else FINAL_KT, started=now, runway=(geo.icao, end.ident),
                    owned=True, light=light, tries=tries)
        loc.path = self._approach_path(geo, end, lat, lon, hdg, light)
        stretched = self._slot(plane, loc, geo, end)
        plane.mode, plane.local = "approach", loc
        self._did(f"{plane.callsign or 'An arrival'} flown in by LocalTC to {geo.icao} runway {end.ident}"
                  f"{'' if not loc.path else ' by a downwind' if len(loc.path) > 1 else ' by a base'}"
                  f"{f', stretched {stretched:.0f} nm behind the one ahead' if stretched else ''}")
        return []

    def _slot(self, plane: Plane, loc: Local, geo: AirportGeometry, end) -> float:
        """Its place in the line for ``end``'s runway: behind every one LocalTC is already flying there, its way to
        the final stretched (a longer downwind, a wider base) until it gets there ``SEQUENCE_NM`` behind the last of
        them. Each had been flown its own shortest way and turned round in front of the final for the one already on
        it: at Heathrow a dozen "go-arounds" an hour. The miles added, 0 when it already fits. One already down the
        final with room ahead of it simply lands: two on Heathrow's final at 2,400 and 1,000 ft were flown off it and
        30 miles back round, level at those heights over London."""
        ahead = []
        for other in self.planes.values():
            there = other.local
            if other is plane or there is None or there.on_ground or there.runway is None or there.runway[0] != geo.icao \
                    or other.mode not in ("approach", "landing"):
                continue
            theirs = geo.end(there.runway[1])
            if theirs is not None and theirs.runway is end.runway:
                ahead.append(self._togo_nm(geo, theirs, there))
        if not ahead:
            return 0.0
        togo = self._togo_nm(geo, end, loc)
        if not loc.path and self._down_the_final(geo, end, loc) and self._short_of(plane, loc, geo, end, togo)[0] <= 0.5:
            loc.checked = True
            return 0.0
        need = max(ahead) + (SEQUENCE_LIGHT_NM if loc.light else SEQUENCE_NM)
        if togo >= need:
            return 0.0
        join = JOIN_LIGHT_NM if loc.light else JOIN_NM
        base = join + (1.5 if loc.light else 3.0)
        while base < STRETCH_MAX_NM:
            base += 1.0
            loc.path = self._approach_path(geo, end, loc.lat, loc.lon, loc.hdg, loc.light, base_at=base)
            longer = self._togo_nm(geo, end, loc)
            if longer >= need:
                return longer - togo
        return self._togo_nm(geo, end, loc) - togo  # as far as it goes: the rest found on the way (``_stretch``)

    def _off_final(self, geo: AirportGeometry, end, lat: float, lon: float) -> tuple[float, float]:
        """(miles before ``end``'s threshold, miles right of its centreline)."""
        u = unit(end.heading_true)
        x, y = geo.xy(lat, lon)
        dx, dy = x - end.threshold[0], y - end.threshold[1]
        return -(dx * u[0] + dy * u[1]) / M_PER_NM, (dx * u[1] - dy * u[0]) / M_PER_NM

    def _down_the_final(self, geo: AirportGeometry, end, loc: Local) -> bool:
        """On ``end``'s final, lined up and no higher than it can come down from."""
        before, right = self._off_final(geo, end, loc.lat, loc.lon)
        off = abs((loc.hdg - end.heading_true + 540) % 360 - 180)
        return 0.5 < before <= FINAL_NM and abs(right) < 0.3 and off < 20 \
            and loc.alt_ft - geo.airport.elev_ft < before * GLIDE_FT_NM + TOO_HIGH_FT

    def _short_of(self, plane: Plane, loc: Local, geo: AirportGeometry, end, togo: float) -> tuple[float, str, float]:
        """How many miles short of its spacing it is behind the one ahead of it to that runway (the worst of them; below 0: room
        to spare), which one ("" for none) and how fast that one's going. Every one on its way there counts, by the
        miles each still has to fly: only the ones already on the final were looked at, and two turned onto it
        together, a quarter of a mile apart all the way down. One on the final already is never the one to yield."""
        worst, who, speed = -math.inf, "", 0.0
        base_nm = SPACING_LIGHT_NM if loc.light else SPACING_NM
        for other in self.planes.values():
            there = other.local
            if other is plane or there is None or there.on_ground or there.runway is None or there.runway[0] != geo.icao \
                    or other.mode not in ("approach", "landing"):
                continue
            theirs = geo.end(there.runway[1])
            if theirs is None or theirs.runway is not end.runway:
                continue
            need = base_nm if loc.light else base_nm + SPACING_WAKE_NM.get(self._wake_of(other), 0.0)
            gap = togo - self._togo_nm(geo, theirs, there)
            settled = not there.path and bool(loc.path)  # (it's on the final, this one isn't yet: this one waits)
            if not (gap > 0 or (gap == 0 and plane.key > other.key) or (settled and gap > -base_nm)):
                continue
            if need - gap > worst:
                worst, who, speed = need - gap, other.callsign or "another", there.gs_kt
        own = self.own
        if own is not None and not own.on_ground:
            mine = geo.final_approach(own.lat, own.lon, own.hdg_true, max_distance_nm=FINAL_NM)
            if mine is not None and mine.end.runway is end.runway and abs(togo - mine.distance_nm) < base_nm + 1 \
                    and base_nm + 1 - (togo - mine.distance_nm) > worst:
                worst, who, speed = base_nm + 1 - (togo - mine.distance_nm), "you", own.gs_kt
        return worst, who, speed

    def _stretch(self, plane: Plane, loc: Local, geo: AirportGeometry, end, why: str) -> bool:
        """Kept on the downwind (or taken back out to it), its base turned later, as approach spaces them: a mile and
        a half at a time, looked at again there. False: no room left to (it turns round instead)."""
        before, right = self._off_final(geo, end, loc.lat, loc.lon)
        join, wide = (JOIN_LIGHT_NM, DOWNWIND_LIGHT_NM) if loc.light else (JOIN_NM, DOWNWIND_NM)
        if loc.path:
            base, right = self._off_final(geo, end, *loc.path[-1])
        else:
            base = before - STRETCH_STEP_NM * 2  # straight in: out to the side of it first
            if base < join:
                return False
        base += STRETCH_STEP_NM
        if base > STRETCH_MAX_NM:
            return False
        u, side = unit(end.heading_true), math.copysign(1.0, right or 1.0)
        point = geo.frame.to_latlon(end.threshold[0] - (u[0] * base - u[1] * side * wide) * M_PER_NM,
                                    end.threshold[1] - (u[1] * base + u[0] * side * wide) * M_PER_NM)
        loc.path = [*loc.path[:-1], point]
        if not loc.stretched:
            self._did(f"{plane.callsign or 'An arrival'} given a longer way in: {why}")
        loc.stretched = True
        return True

    @staticmethod
    def _approach_path(geo: AirportGeometry, end, lat: float, lon: float, hdg: float, light: bool,
                       base_at: float | None = None) -> list[tuple[float, float]]:
        """The points to fly through to join ``end``'s final: none in front of it (a straight in, joined at 45
        degrees), a base turn out to the side of it, or a downwind first from beside or beyond the airport.
        ``base_at``: the base turned this far out, to be spaced behind the ones ahead (``_slot``): a straight in is
        then taken out to the side and back."""
        join = JOIN_LIGHT_NM if light else JOIN_NM
        wide = DOWNWIND_LIGHT_NM if light else DOWNWIND_NM
        stretched = base_at is not None
        base_at = base_at if base_at is not None else join + (1.5 if light else 3.0)
        u = unit(end.heading_true)
        right = (u[1], -u[0])
        xy = geo.xy(lat, lon)
        dx, dy = xy[0] - end.threshold[0], xy[1] - end.threshold[1]
        before = -(dx * u[0] + dy * u[1]) / M_PER_NM
        lateral = (dx * right[0] + dy * right[1]) / M_PER_NM
        h = unit(hdg)
        side = math.copysign(1.0, lateral if abs(lateral) > 0.5 else (h[0] * right[0] + h[1] * right[1]) or 1.0)

        def at(along: float, across: float) -> tuple[float, float]:
            return geo.frame.to_latlon(end.threshold[0] - u[0] * along * M_PER_NM + right[0] * across * M_PER_NM,
                                       end.threshold[1] - u[1] * along * M_PER_NM + right[1] * across * M_PER_NM)

        if before >= join and abs(lateral) <= before - join and not stretched:
            return []
        if before >= base_at or (stretched and before >= join):
            return [at(base_at, side * wide)]
        points = []
        if before < 0 or abs(lateral) < wide * 0.7:
            points.append(at(max(before, -6.0), side * wide))  # out to the downwind
        points.append(at(base_at, side * wide))
        return points

    def _togo_nm(self, geo: AirportGeometry, end, loc: Local) -> float:
        """How far it still has to fly to the threshold: through the points left, then down the final."""
        u = unit(end.heading_true)
        here, togo = (loc.lat, loc.lon), 0.0
        for p in loc.path:
            togo += haversine_nm(*here, *p)
            here = p
        x, y = geo.xy(*here)
        before = -((x - end.threshold[0]) * u[0] + (y - end.threshold[1]) * u[1]) / M_PER_NM
        lateral = ((x - end.threshold[0]) * u[1] - (y - end.threshold[1]) * u[0]) / M_PER_NM
        return togo + math.hypot(max(before, 0.0), abs(lateral) * 0.5)

    def _fly_approach(self, plane: Plane, loc: Local, now: float) -> None:
        """A second along its approach: through the points, onto the final by turning in at up to 45 degrees (as a
        localiser is joined), down a 3 degree profile of the way still to go, slowing; a turn round first when it
        would be too close behind another on that final (or the user), or too high. Established on the final:
        ``_fly_landing`` lands it."""
        icao, ident = loc.runway
        geo = self._geo(icao)
        end = geo.end(ident) if geo is not None else None
        if end is None:
            return
        elev = end.runway.runway.elev_ft or geo.airport.elev_ft
        u = unit(end.heading_true)
        x, y = geo.xy(loc.lat, loc.lon)
        before = -((x - end.threshold[0]) * u[0] + (y - end.threshold[1]) * u[1])
        lateral = (x - end.threshold[0]) * u[1] - (y - end.threshold[1]) * u[0]
        togo = self._togo_nm(geo, end, loc)
        profile = elev + 50 + togo * GLIDE_FT_NM
        want: float | None = None
        if loc.orbit:
            step = math.copysign(min(APPROACH_TURN_DPS, abs(loc.orbit)), loc.orbit)
            loc.orbit -= step
        elif loc.path:
            target = loc.path[0]
            d = haversine_nm(loc.lat, loc.lon, *target)
            radius_nm = loc.gs_kt / 3600.0 / math.radians(APPROACH_TURN_DPS)
            if d < max(0.3, radius_nm * 0.7):  # the turn led, as a pilot leads it
                if len(loc.path) == 1 and self._turned_round(plane, loc, geo, end, togo, profile, lateral):
                    target = loc.path[0]
                else:
                    loc.path.pop(0)
                    loc.checked = not loc.path  # (the final ahead now: checked here)
            want = bearing_deg(loc.lat, loc.lon, *target)
        elif not loc.checked and self._turned_round(plane, loc, geo, end, togo, profile, lateral):
            want = None  # straight in, too close behind another: out to the side of it, or round once, first
            step = 0.0
        else:
            loc.checked = True
            want = (end.heading_true - max(-45.0, min(45.0, lateral / 30.0))) % 360
            lined = abs(((loc.hdg - end.heading_true + 540) % 360) - 180) < 10
            if (abs(lateral) < ESTABLISHED_M and lined) or 0 < before < 2 * M_PER_NM:
                plane.mode, loc.turn = "landing", 0.0
                return
        if want is not None:
            step = max(-APPROACH_TURN_DPS, min(APPROACH_TURN_DPS, ((want - loc.hdg + 540) % 360) - 180))
        loc.hdg, loc.turn = (loc.hdg + step) % 360, step
        if loc.light:
            want_kt = 90.0 if loc.path else 80.0
        else:
            want_kt = 250.0 if loc.alt_ft - elev > 9000 else 220.0 if togo > 15 else 190.0 if loc.path else 170.0
            short, _, theirs = self._short_of(plane, loc, geo, end, togo)
            if short > -1.0:  # closing on the one ahead: its speed, and slower than it once too close
                want_kt = min(want_kt, max(SPACING_KT, theirs - (20.0 if short > 0 else 0.0)))
        loc.gs_kt += max(-1.0, min(1.0, want_kt - loc.gs_kt))
        loc.vs_fpm = max(-APPROACH_DESCENT_FPM, min(0.0, (profile - loc.alt_ft) * 2.0 - loc.gs_kt * KT_TO_FPM * GLIDE))
        level = min(profile, elev + (1000.0 if loc.light else LEVEL_AGL_FT))
        if (loc.path or loc.orbit) and loc.alt_ft < level - 100:
            loc.vs_fpm = min(1500.0, (level - loc.alt_ft) * 2.0)  # taken on low with a way to go: up to a proper height

    def _turned_round(self, plane: Plane, loc: Local, geo: AirportGeometry, end, togo: float, profile: float,
                      lateral: float) -> bool:
        """Turning onto the final (or starting straight in): not yet when it should wait (``_delay``), its base taken
        further out (``_stretch``), or with no room for that a turn round, away from the centreline; checked again after."""
        why = self._delay(plane, loc, geo, end, togo, profile)
        if not why:
            return False
        loc.checked = False
        if self._stretch(plane, loc, geo, end, why):
            return True
        circling = next((p for p in self.planes.values() if p is not plane and p.local is not None and p.local.orbit
                         and haversine_nm(p.local.lat, p.local.lon, loc.lat, loc.lon) < ORBIT_CLEAR_NM
                         and abs(p.local.alt_ft - loc.alt_ft) < ORBIT_CLEAR_FT), None)
        if circling is not None:
            # Another of LocalTC's already circling there: not a second circle on top of it ("look at the holding
            # pattern by the CPU, they are literally colliding"). On a while longer, and looked at again.
            loc.orbits += 1
            return True
        loc.orbit, loc.orbits = 360.0 * (1 if lateral >= 0 else -1), loc.orbits + 1
        self._did(f"{plane.callsign or 'An arrival'} turned round before the final: {why}")
        return True

    def _delay(self, plane: Plane, loc: Local, geo: AirportGeometry, end, togo: float, profile: float) -> str:
        """Why it doesn't turn onto the final yet ("" if it can): too close behind another (the user among them), too
        high, or the user waiting to depart (those two only so many times round)."""
        short, who, _ = self._short_of(plane, loc, geo, end, togo)
        if short > 0.0:
            return f"{who} on the final" if who == "you" else f"{who} ahead"
        if loc.orbits >= ORBITS_MAX:
            return ""
        if loc.alt_ft - profile > TOO_HIGH_FT:
            return "too high"
        waiting = getattr(self.atc, "departure_waiting", None)
        held = waiting(geo.icao) if callable(waiting) else None
        if held and (mine := geo.end(held)) is not None and mine.runway is end.runway and togo > LINE_UP_CLEAR_NM + 2.0:
            # You've been held short of this runway for a while: the ones still coming go round, and you go in the gap.
            return "you waiting to depart"
        return ""

    def _on_top_of(self, plane: Plane, geo: AirportGeometry, end, togo: float) -> str:
        """The one ahead of it on the final it's far too close behind ("" for none)."""
        for other in self.planes.values():
            there = other.local
            if other is plane or other.mode != "landing" or there is None or there.on_ground or there.runway is None \
                    or there.runway[0] != geo.icao or there.light:
                continue
            theirs = geo.end(there.runway[1])
            if theirs is None or theirs.runway is not end.runway:
                continue
            gap = togo - self._togo_nm(geo, theirs, there)
            if 0 < gap < TOO_CLOSE_NM or (gap == 0 and plane.key > other.key):
                return other.callsign or "another"
        return ""

    def _arrival_close(self, geo: AirportGeometry, end) -> bool:
        """An arrival close in on ``end``'s runway (or one of LocalTC's still rolling out on it): a departure waits.
        LocalTC's own, a live one shown as the real one flies, and the sim's own: a departure held its longest at the
        holding point went whatever was on short final, if it wasn't LocalTC's."""
        if self._flown_in_close(geo, end):
            return True
        for p in self.planes.values():
            loc = p.local
            if p.mode not in ("approach", "landing") or loc is None or loc.runway is None or loc.runway[0] != geo.icao \
                    or (p.mode == "approach" and loc.path):
                continue
            theirs = geo.end(loc.runway[1])
            if theirs is None or theirs.runway is not end.runway:
                continue
            if loc.on_ground:
                if loc.follow is None or loc.follow.index <= loc.follow.exit_index:
                    return True
                continue
            if self._togo_nm(geo, theirs, loc) <= LINE_UP_CLEAR_NM:
                return True
        return False

    def _flown_in_close(self, geo: AirportGeometry, end) -> bool:
        """One not flown by LocalTC (a live one shown as the real one flies, or the sim's own) on short final to
        ``end``'s runway, either way, low."""
        flying = [(p.flight.lat, p.flight.lon, p.flight.alt_ft, p.flight.track) for p in self.planes.values()
                  if p.mode == "live" and p.flight is not None and not p.flight.on_ground and p.flight.alt_ft is not None]
        for lat, lon, alt, hdg in flying + self._native_air:
            if alt - geo.airport.elev_ft > FLOWN_IN_AGL_FT:
                continue
            final = geo.final_approach(lat, lon, hdg, max_distance_nm=LINE_UP_CLEAR_NM)
            if final is not None and final.end.runway is end.runway:
                return True
        return False

    def _user_head_on(self, geo: AirportGeometry, end, own: OwnshipState | None) -> bool:
        """The user coming in to land on ``end``'s runway the other way, within HEAD_ON_NM: a departure off ``end``
        would go straight at it. (Behind the user the same way is a normal departure before an arrival.)"""
        arrival = self.atc.user_arrival()
        if arrival is None or own is None or own.on_ground or arrival[0] != geo.icao:
            return False
        theirs = geo.end(arrival[1])
        if theirs is None or theirs.runway is not end.runway or theirs is end:
            return False
        lat, lon = geo.frame.to_latlon(*theirs.threshold)
        return haversine_nm(own.lat, own.lon, lat, lon) <= HEAD_ON_NM

    def _runway_in_use_at(self, geo: AirportGeometry, lat: float, lon: float, plane: Plane) -> bool:
        """``lat, lon`` is on a runway (one ``plane`` isn't on already) that's in use by LocalTC's own: a departure lined up
        or rolling on it, an arrival rolling out on it or within ``IN_USE_ARRIVAL_NM`` of it. Minneapolis had its taxiing
        traffic run across runways in front of departures, and into each other on the other side."""
        loc = plane.local
        runway = geo.runway_at(lat, lon, 10.0)
        if runway is None or (loc is not None and runway.contains(geo.xy(loc.lat, loc.lon), 10.0)):
            return False
        for p in self.planes.values():
            there = p.local
            if p is plane or there is None or p.object_id is None or there.runway is None or there.runway[0] != geo.icao:
                continue
            theirs = geo.end(there.runway[1])
            if theirs is None or theirs.runway is not runway:
                continue
            if p.mode == "departing" and there.on_ground:
                return True
            if p.mode == "taxi_out" and there.stage == "line_up":
                return True
            if p.mode in ("approach", "landing") and not (p.mode == "approach" and there.path):
                if there.on_ground:
                    if there.follow is None or there.follow.index <= there.follow.exit_index:
                        return True
                elif self._togo_nm(geo, theirs, there) <= IN_USE_ARRIVAL_NM:
                    return True
        return False

    def _runway_crossed(self, geo: AirportGeometry, end, plane: Plane) -> bool:
        """One of LocalTC's taxiing across ``end``'s runway (on it, not lined up on it), or right at its edge about to:
        a departure isn't cleared with it there. (Minneapolis cleared one for takeoff with another crossing downfield.)"""
        for p in self.planes.values():
            there = p.local
            if p is plane or there is None or p.object_id is None or not there.on_ground or there.follow is None:
                continue
            if p.mode == "taxi_out" and there.stage in ("line_up", "push", "start"):
                continue
            if p.mode == "landing" and there.follow.index <= there.follow.exit_index:
                continue  # rolling out on it: _arrival_close's
            xy = geo.xy(there.lat, there.lon)
            if end.runway.contains(xy, 5.0):
                return True
            ahead = advance(there.lat, there.lon, there.hdg, 40.0 / 0.5144, 0.0, 1.0)
            if there.gs_kt > 1.0 and end.runway.contains(geo.xy(*ahead[:2]), 5.0):
                return True
        return False

    def _runway_blocked(self, plane: Plane, geo: AirportGeometry, end) -> bool:
        """Another of LocalTC's lined up on ``end``'s runway and not yet rolling, or one crossing it: an arrival isn't
        cleared to land until it's moving off (it was, then sent around at a mile: "cleared to land, then turning off
        as if told to go around")."""
        for p in self.planes.values():
            there = p.local
            if p is plane or there is None or p.object_id is None or not there.on_ground:
                continue
            if p.mode == "taxi_out" and there.stage == "line_up" and end.runway.contains(geo.xy(there.lat, there.lon), 5.0):
                return True
        return self._runway_crossed(geo, end, plane)

    def _runway_taken(self, plane: Plane, geo: AirportGeometry, end, *, leaving_ok: bool = False) -> bool:
        """Another of LocalTC's on ``end``'s runway, whatever it's doing there: lined up, rolling, not off it yet after
        landing, crossing it, or pushed back onto it (one stood on Heathrow's 27R so, and three landed behind it).
        ``leaving_ok``: not one well into its takeoff roll, nor one slowing down off its landing well down the runway:
        gone by the time the arrival's there (Calgary sent seven around in forty minutes, most of them behind a
        departure at 110 knots, a kilometre and a half down the runway)."""
        for p in self.planes.values():
            loc = p.local
            if p is plane or loc is None or not loc.on_ground or p.object_id is None or p.mode == "parked":
                continue
            xy = geo.xy(loc.lat, loc.lon)
            if not end.runway.contains(xy, 5.0):
                continue
            if p.mode == "departing" and loc.gs_kt >= ROLLING_KT and (
                    leaving_ok or math.dist(xy, end.threshold) > ROLLING_CLEAR_M):
                continue
            if leaving_ok and p.mode == "landing" and loc.follow is not None and loc.gs_kt > 3 \
                    and loc.follow.index >= loc.follow.exit_index - 1 and math.dist(xy, end.threshold) > ROLLING_CLEAR_M:
                continue  # (at its exit, turning off)
            return True
        return False

    def _rejoin(self, loc: Local, real: Flight, now: float) -> None:
        """Off ATC's runway and up: towards where the real one will be a minute on, climbing (or down) to its height,
        a little faster than it, until it's alongside (and the live data again)."""
        ahead = reckoned(real, now + REJOIN_LEAD_S)
        want = bearing_deg(loc.lat, loc.lon, ahead.lat, ahead.lon)
        step = max(-APPROACH_TURN_DPS, min(APPROACH_TURN_DPS, ((want - loc.hdg + 540) % 360) - 180))
        loc.hdg, loc.turn = (loc.hdg + step) % 360, step
        elev = self._elev(loc.lat, loc.lon)
        height = self._true_alt(real.alt_ft) if real.alt_ft is not None else loc.target_alt
        loc.target_alt = max(elev + 3000.0, height)
        loc.vs_fpm = 2000.0 if loc.alt_ft < loc.target_alt - 50 else -1500.0 if loc.alt_ft > loc.target_alt + 300 else 0.0
        loc.target_kt = min(250.0 if loc.alt_ft < 10000 else 340.0, max(200.0, real.gs_kt + 40.0))
        loc.rejoin = True

    def _fly_landing(self, plane: Plane, loc: Local) -> None:
        """A second down the glide path to the threshold, the flare, the rollout to taxi speed."""
        icao, ident = loc.runway
        geo = self._geo(icao)
        end = geo.end(ident) if geo is not None else None
        if end is None:
            return
        xy, u = geo.xy(loc.lat, loc.lon), unit(end.heading_true)
        dx, dy = xy[0] - end.threshold[0], xy[1] - end.threshold[1]
        before = -(dx * u[0] + dy * u[1])
        right = dx * u[1] - dy * u[0]  # metres right of the centreline: steered back onto it
        loc.hdg = (end.heading_true - max(-15.0, min(15.0, right / 40.0))) % 360
        # The runway's own height, not the airport's: Phoenix's 26 lies lower than its field elevation, and the Delta
        # landed on it floated down it above the pavement until the sim was asked where the ground was.
        if not loc.on_ground:
            elev = self._floor_ft(plane, geo, end, before)
            path = elev + 50 + max(0.0, before) / 0.3048 * GLIDE  # 50 ft over the threshold, 3 degrees
            loc.vs_fpm = max(-1500.0, min(0.0, (path - loc.alt_ft) * 6 - loc.gs_kt * KT_TO_FPM * GLIDE))
            # (slowed early when the one ahead is close: it's slowing too)
            fast = not loc.light and loc.owned and before > FAST_FINAL_NM * M_PER_NM \
                and self._short_of(plane, loc, geo, end, before / M_PER_NM)[0] < -0.5
            loc.gs_kt = max(max(FAST_FINAL_KT, loc.target_kt) if fast else loc.target_kt, loc.gs_kt - 1.0)
            height = loc.alt_ft - elev
            loc.flare = loc.flare or height < FLARE_FT
            if loc.flare:
                # The flare: the descent rounded off to a couple of hundred feet a minute over the last 30 ft, and the
                # speed bleeding off a little, the touchdown a few hundred metres past the threshold.
                loc.vs_fpm = max(loc.vs_fpm, -TOUCHDOWN_FPM - (FLARE_FPM - TOUCHDOWN_FPM) * max(0.0, height) / FLARE_FT)
                loc.gs_kt = max(loc.target_kt - 8.0, loc.gs_kt - 1.5)
            if before < -250 and height > 1.0:
                # Long and still a few feet up: settled on, not dropped the rest of the way at once (the jolt at
                # touchdown, "the plane bugs a little bit when touching down")
                loc.vs_fpm = max(loc.vs_fpm, -min(600.0, height * 60.0)) if before > -1800 else loc.vs_fpm
            if height <= 1.0 or before < -1800 or before < -900 and height < 5.0:
                loc.on_ground, loc.vs_fpm, loc.alt_ft = True, 0.0, elev
                loc.spoilers, loc.nose_up_s = True, NOSE_UP_S
                self._ask_jetway_in(plane, geo, plane.sent[7] if plane.sent else loc.started)
        elif loc.follow is None:
            loc.gs_kt = max(20.0, loc.gs_kt - 4.0)  # braking to taxi speed
            if loc.gs_kt <= SPOILERS_IN_KT:
                loc.spoilers = False
            if loc.gs_kt <= 60.0:
                loc.follow = self._way_in(plane, geo, loc)

    @staticmethod
    def _attitude(plane: Plane, loc: Local) -> float:
        """The pitch to show a second on, eased: the rotation at ``rotate_kt`` (3 degrees a second, off at 8), the climb,
        the approach's 2.5, the flare's 5, the nose lowered over a few seconds after the mains are on."""
        if loc.on_ground:
            rotating = plane.mode in ("departing", "go_around") and loc.rotate_kt and loc.gs_kt >= loc.rotate_kt - 3
            wanted = ROTATE_PITCH if rotating else 0.0
            rate = ROTATE_DPS if rotating else DEROTATE_DPS
            if loc.nose_up_s > 0 and not rotating:
                loc.nose_up_s -= 1.0  # just down on the mains: the nose held off a moment, then lowered
                return loc.pitch
        elif loc.vs_fpm > 300:
            wanted, rate = CLIMB_PITCH, 2.0
        elif plane.mode == "landing" and loc.flare:
            wanted, rate = FLARE_PITCH, 1.5  # in the flare
        else:
            wanted, rate = APPROACH_PITCH, 1.0
        step = max(-rate, min(rate, wanted - loc.pitch))
        loc.pitch += step
        return loc.pitch

    def _surfaces(self, plane: Plane, loc: Local) -> list[Any]:
        """The spoilers when they change: out at touchdown, in as it slows to the turn off."""
        shown = plane.spoilers_shown
        if plane.object_id is None or loc.spoilers == shown:
            return []
        plane.spoilers_shown = loc.spoilers
        value = 1.0 if loc.spoilers else 0.0
        return [SetAiVar(object_id=plane.object_id, name=name, unit="percent over 100", value=value)
                for name in ("SPOILERS HANDLE POSITION", "SPOILERS LEFT POSITION", "SPOILERS RIGHT POSITION")]

    def _local(self, now: float) -> list[Any]:
        """The flights LocalTC is flying itself, a second on (go-arounds, released departures, quiet arrivals)."""
        out: list[Any] = []
        for plane in list(self.planes.values()):
            loc = plane.local
            if plane.mode == "taxi_out" and loc is not None and plane.object_id is not None:
                out += self._taxi_out(plane, now)
                continue
            if plane.mode not in ("go_around", "departing", "approach", "landing") or loc is None \
                    or plane.object_id is None:
                continue
            agl_now = loc.alt_ft - self._elev(loc.lat, loc.lon)
            if plane.mode == "departing" and not loc.on_ground and plane.runway is not None and agl_now > HANDOFF_AGL:
                out += self._try_call(plane, "handoff_departure", plane.runway[0], plane.runway[1], now)
            if plane.mode == "departing" and plane.live and not loc.on_ground and agl_now > HANDBACK_AGL \
                    and (shown := self._shown(plane.key[5:], now)) is not None and not shown.on_ground:
                height = self._true_alt(shown.alt_ft) if shown.alt_ft is not None else loc.alt_ft
                alongside = haversine_nm(shown.lat, shown.lon, loc.lat, loc.lon) <= HANDBACK_NM \
                    and abs(height - loc.alt_ft) <= HANDBACK_FT
                # (or both well out of the user's sight: one that went long after its real one never catches it up)
                unseen = self._dist_nm(loc.lat, loc.lon) > UNSEEN_NM and self._dist_nm(shown.lat, shown.lon) > UNSEEN_NM
                if alongside or unseen:
                    # Up and alongside the real one: the live data from here
                    plane.mode, plane.local, plane.flight, plane.departed = "live", None, shown, True
                    out += self._track(plane, now, blend_s=20.0)
                    continue
                self._rejoin(loc, shown, now)  # off another runway than the real one's: flown to its track
            if plane.mode == "go_around" and plane.live and loc.runway is not None and loc.tries < APPROACH_TRIES \
                    and now - loc.started >= GO_AROUND_CLIMB_S and loc.alt_ft >= loc.target_alt - 100 \
                    and (geo := self._geo(loc.runway[0])) is not None \
                    and (ident := self._atc_landing(plane, geo, loc.lat, loc.lon, now) or loc.runway[1]) is not None:
                # Round for another approach, to the runway ATC gives it now
                out += self._approach_from(plane, loc, geo, ident, now)
                continue
            if plane.mode == "approach":
                self._fly_approach(plane, loc, now)
            if plane.mode == "landing":
                if loc.follow is not None:
                    out += self._taxi_in(plane, loc, now)
                    continue
                if now - loc.started > (APPROACH_TTL_S if loc.owned else LOCAL_TTL_S / 2) \
                        or (loc.owned and loc.on_ground and loc.follow is None and loc.gs_kt <= 20.5):
                    out += self._remove(plane)  # never heard again, and nowhere to taxi it: gone
                    continue
                geo = self._geo(loc.runway[0]) if loc.runway is not None else None
                end = geo.end(loc.runway[1]) if geo is not None else None
                if end is not None and not loc.on_ground:
                    togo = self._togo_nm(geo, end, loc)
                    if togo <= FINAL_CALL_NM and not (togo <= LAND_CALL_CLEAR_NM and self._runway_taken(plane, geo, end)) \
                            and not self._runway_blocked(plane, geo, end):
                        # Not cleared to land onto a runway still taken that close in: Calgary cleared an A330 on a mile
                        # final and sent it around eight seconds later ("decide one"). It's cleared once it's free.
                        out += self._try_call(plane, "land", geo.icao, end.ident, now)
                    if togo <= OCCUPIED_NM and loc.owned \
                            and self._runway_taken(plane, geo, end, leaving_ok=togo > LAST_LOOK_NM):
                        out += self._go_around(plane, geo, end, now, why="the runway still taken")
                        continue
                    if loc.owned and not loc.light and togo > OCCUPIED_NM and (close := self._on_top_of(plane, geo, end, togo)):
                        out += self._go_around(plane, geo, end, now, why=f"too close behind {close}")
                        continue
                self._fly_landing(plane, loc)
                if loc.follow is not None:
                    loc.started = now  # its taxi in timed from here (a long way round to its final took its time)
            owned = loc.owned and plane.mode in ("approach", "landing")
            # A replayed departure with no real track to join: flown out until it's gone from the area, as a live one
            # is (not taken away 15 nm out)
            replayed = plane.mode == "departing" and self.replays.by_key(plane.key) is not None
            ttl = APPROACH_TTL_S if owned else REJOIN_TTL_S if loc.rejoin or replayed else LOCAL_TTL_S
            far = max(self._reach, self.s.radius_nm) * LEAVE if owned or loc.rejoin or replayed or loc.runway is not None                 else min(15.0, self.s.radius_nm)
            if now - loc.started > ttl or self._dist_nm(loc.lat, loc.lon) > far:
                out += self._remove(plane)
                continue
            dt = 1.0
            if plane.mode in ("approach", "landing"):
                if not loc.on_ground:
                    loc.alt_ft += loc.vs_fpm * dt / 60
            elif loc.on_ground and now < loc.roll_after:
                loc.gs_kt = 0.0  # lined up, cleared on the radio first
            else:  # climbing away: a go-around, or a departure off the runway
                loc.gs_kt = min(loc.target_kt, loc.gs_kt + loc.accel * dt)
                if loc.on_ground and loc.rotate_kt and loc.gs_kt >= loc.rotate_kt and loc.pitch >= LIFT_OFF_PITCH:
                    loc.on_ground, loc.vs_fpm = False, 2000.0  # rotated, and off
                    if plane.ground is not None:  # from where its wheels are in the sim, not the data's runway height
                        loc.alt_ft = sum(plane.ground)
                if not loc.on_ground and loc.vs_fpm < 0:
                    loc.alt_ft = max(loc.target_alt, loc.alt_ft + loc.vs_fpm * dt / 60)  # down to the real one's height
                elif not loc.on_ground:
                    if loc.alt_ft >= loc.target_alt:
                        loc.vs_fpm = 0.0
                    loc.alt_ft = min(loc.target_alt, loc.alt_ft + loc.vs_fpm * dt / 60)
            u = unit(loc.hdg)
            d = loc.gs_kt * dt / 3600.0 * M_PER_NM
            loc.lat += u[1] * d / 111_320.0
            loc.lon += u[0] * d / (111_320.0 * math.cos(math.radians(loc.lat)))
            pitch = self._attitude(plane, loc)
            out += self._surfaces(plane, loc)
            if plane.mode in ("approach", "landing"):
                plane.used_t = plane.flight.t if plane.flight is not None else plane.used_t
            turn = loc.turn if not loc.on_ground and plane.mode in ("approach", "departing") else 0.0
            bank = max(-30.0, min(30.0, math.degrees(math.atan(loc.gs_kt * 0.5144 * math.radians(turn) / 9.81))))
            out.append(self._send(plane, AiTrack(object_id=plane.object_id, lat=loc.lat, lon=loc.lon, alt_ft=loc.alt_ft,
                                                 hdg=loc.hdg, gs_kt=loc.gs_kt, vs_fpm=loc.vs_fpm, on_ground=loc.on_ground,
                                                 turn_dps=turn, pitch=pitch, bank=bank, blend_s=1.5), now))
            agl = 0.0 if loc.on_ground else max(0.0, loc.alt_ft - self._elev(loc.lat, loc.lon))
            out += self._lights(plane, on_ground=loc.on_ground, gs=loc.gs_kt, agl=agl, lat=loc.lat, lon=loc.lon,
                                climbing=loc.vs_fpm > 300)
        return out

    # --- the ground, LocalTC's ------------------------------------------------------------------------------------

    def _touching_down(self, plane: Plane, shown: Flight) -> bool:
        """An arrival about to land (low on a final, within ``TAKEOVER_NM``) or landing: LocalTC's from here."""
        if not plane.airborne_seen or plane.object_id is None:
            return False
        if shown.on_ground:
            return True
        icao = self._near_airport(shown.lat, shown.lon, TAKEOVER_NM + 3)
        geo = self._geo(icao) if icao else None
        if geo is None or (shown.alt_ft or 0.0) - geo.airport.elev_ft > TAKEOVER_AGL:
            return False
        return geo.final_approach(shown.lat, shown.lon, shown.track, max_distance_nm=TAKEOVER_NM) is not None

    def _shown_now(self, plane: Plane, now: float) -> tuple[float, float, float, float, float] | None:
        """Where the bridge is showing it now: the last state sent, carried on as the bridge carries it (lat, lon, alt,
        heading, speed). None before anything was sent."""
        s = plane.sent
        if s is None:
            return None
        dt = min(max(0.0, now - s[7]), 8.0)
        lat, lon, hdg = advance(s[0], s[1], s[3], s[4], s[6], dt)
        return lat, lon, s[2] + s[5] * dt / 60.0, hdg, s[4]

    def _take_over(self, plane: Plane, now: float) -> list[Any]:
        """Low on final (or already rolling out): LocalTC lands it, slows it, turns it off and taxies it to a stand.
        From where it's shown, not where the late reports have it: a Delta rolling out at Seattle ran back up the
        runway to the reports' position and looped round through an exit behind it."""
        shown = self._shown_now(plane, now)
        lat, lon, alt, hdg = shown[:4] if shown is not None else self._where(plane, now)
        f = plane.flight
        icao = self._near_airport(lat, lon, TAKEOVER_NM + 3)
        geo = self._geo(icao) if icao else None
        if geo is None:
            return []
        if f.on_ground:
            runway = geo.runway_at(lat, lon, 10.0)
            end = runway.end_for_heading(hdg, 60) if runway is not None else None
            if end is None:
                return []  # off the runway already: it appears on a stand once it's there
            gs = shown[4] if shown is not None else f.gs_kt
            plane.local = Local(lat, lon, geo.airport.elev_ft, end.heading_true, max(gs, 30.0), 0.0, True,
                                target_kt=140.0, started=now, runway=(geo.icao, end.ident), owned=True)
        else:
            final = geo.final_approach(lat, lon, hdg, max_distance_nm=TAKEOVER_NM)
            if final is None:
                return []
            ident = self._atc_landing(plane, geo, lat, lon, now)
            if ident is not None and ident != final.end.ident:
                return self._approach(plane, geo, ident, now)  # lined up on another: round to ATC's
            plane.local = Local(lat, lon, alt, final.end.heading_true, f.gs_kt, f.vs_fpm, False, target_kt=140.0,
                                started=now, runway=(geo.icao, final.end.ident), owned=True)
        plane.mode = "landing"
        return []

    def _atc_departure_end(self, plane: Plane, geo: AirportGeometry):
        """The departure runway ATC gives it (one of the ATIS's), or None: ATC has none there."""
        if not self.s.atc_control:
            return None
        f = plane.flight
        spots = geo.airport.parking
        stand = spots[plane.spot[1]] if plane.spot is not None and plane.spot[1] < len(spots) else None
        kind = (f.type or self.types(f.hex)) if f is not None else ""
        ident = self.atc.runway_for(geo.icao, landing=False, aircraft_type=kind, lat=stand.lat if stand else None,
                                    lon=stand.lon if stand else None, key=plane.callsign or plane.key)
        ident = ident or self.atc.runway_in_use(geo.icao)
        return geo.end(ident) if ident else None

    def _departure_end(self, plane: Plane, geo: AirportGeometry):
        """The runway it's taxiing out to: the one ATC gives it (one of the ATIS's departure runways), else the one
        the real one's on now (lined up or rolling), else the longest. The real one's was taken first, and the
        departures went off whatever runway their own tower gave them."""
        if (end := self._atc_departure_end(plane, geo)) is not None:
            return end
        real = self.flights.get(plane.key[5:]) if plane.live else None
        if real is not None and real.on_ground and real.gs_kt >= 5:
            runway = geo.runway_at(real.lat, real.lon, 10.0)
            if runway is not None and (end := runway.end_for_heading(real.track, 20)) is not None:
                return end
        return max(geo.ends, key=lambda e: e.runway.runway.length_m, default=None)

    def _pushing(self, plane: Plane, f: Flight | None, shown: Flight | None, now: float) -> bool:
        """The real one is pushing back from its gate: first heard taxiing out, or seen standing at its gate and now
        moving and well off where it stood (the receivers' positions wander a few metres and a knot or two at a gate:
        just after spawning in, half the airport pushed back). Not an arrival before its turnaround: one LocalTC put
        on its stand first is still taxiing in for real, and stops and goes on the way."""
        if plane.push_due:
            return True
        if not plane.stood_t or f is None or shown is None or f.t <= plane.stood_t or plane.stood_at is None:
            return False
        if f.gs_kt < 2 or shown.gs_kt < 2 or haversine_nm(f.lat, f.lon, *plane.stood_at) * M_PER_NM < SPOT_LEAVE_M:
            return False
        if plane.arrived and now - plane.parked_t < TURNAROUND_S:
            return False
        route = self.routes(plane.callsign)
        here = plane.spot[0] if plane.spot is not None else ""
        return route is None or route.origin == here or route.destination != here

    def _taxi_out_places(self) -> int:
        """How many may be taxiing out at once: a longer line while the user is on the ground and can see it."""
        share = TAXIING_OUT_USER_ON_GROUND if self.own is not None and self.own.on_ground else TAXIING_OUT
        return max(3, round(self.live_limit * share))

    def _start_taxi_out(self, plane: Plane, now: float) -> list[Any]:
        """The real one's pushing back: LocalTC's is pushed off its stand onto the taxiway, starts, and taxies its
        own route to the runway."""
        if (waiting := self._jetway_back(plane, now)) is not None:
            plane.push_due = True  # (its jetway going first)
            return waiting
        icao, index = plane.spot
        geo, graph = self._geo(icao), self._graph(icao, self._span(plane))  # (its wings: no lane too narrow for them)
        end = self._departure_end(plane, geo) if geo is not None else None
        stand = geo.airport.parking[index] if geo is not None else None
        if graph is not None and end is not None:
            with self._round_users_route(geo, graph):
                route = graph.departure_route(stand.lat, stand.lon, end)
        else:
            route = None
        nodes = [n for n in route.nodes if n in graph.positions] if route is not None else []
        if len(nodes) < 2:
            plane.push_due, plane.stood_t = False, 0.0
            return []  # no way to the runway from here: it stays (and goes after PARKED_STAY_S)
        points = [geo.frame.to_latlon(*graph.positions[n]) for n in nodes]
        if nodes[0][0] == "parking":
            points = points[1:]  # the stand itself: where it is
        push_to = points[0]
        said = self._try_call(plane, "pushback", icao, "", now)
        if not said and self._call_waits(plane, "pushback", now):
            # Its push asked for first, as a pilot does: Allegiant pushed at Fort Lauderdale with the frequency busy and
            # never a word. It waits for a gap (the call's window), then goes whatever.
            plane.push_due = True
            return []
        loc = Local(stand.lat, stand.lon, geo.airport.elev_ft, stand.heading_true, 0.0, 0.0, True, started=now,
                    runway=(icao, end.ident), owned=True, stage="push", stage_t=now, push_to=push_to)
        loc.follow = Follower(points, gs_kt=0.0, exit_index=-1, wheelbase_m=self._wheelbase(plane),
                              nose_m=self._nose(plane))
        plane.mode, plane.local, plane.spot, plane.left_stand, plane.push_due = "taxi_out", loc, None, True, False
        plane.runway = (icao, end.ident)
        self._did(f"{plane.callsign or 'A departure'} pushing back, out to {end.ident}")
        return said

    def _taxi_out(self, plane: Plane, now: float) -> list[Any]:
        """A second of its taxi out: the push, the start, the taxi (giving way to the user, never onto the user's
        runway), waiting at the hold short until the real one has gone, then the takeoff (``_release``)."""
        loc = plane.local
        if now - loc.started > TAXI_TTL_S and self._out_of_view(loc.lat, loc.lon):
            return self._remove(plane)  # (taking its time, waiting for the user: in sight it carries on)
        icao, ident = loc.runway
        geo = self._geo(icao)
        if geo is None:
            return self._remove(plane)
        out: list[Any] = []
        gs = 0.0
        if self._runway_changed(plane, loc, geo, now):
            ident = loc.runway[1]
        if loc.stage == "stand_wait":
            # Pulled into a stand to let another by: out again once it's past (pushed back, its own way on)
            if now - loc.stage_t >= STAND_WAIT_S and not self._in_standoff(plane) and self._other_gone(loc):
                return out + self._start_taxi_out(plane, now)
        elif loc.stage == "push":
            out += self._try_call(plane, "pushback", icao, "", now)
            ahead = haversine_nm(loc.lat, loc.lon, *loc.push_to) * M_PER_NM
            if ahead < 1.0:
                loc.stage, loc.stage_t = "start", now
            elif self._push_blocked(plane, loc):
                pass  # the user behind it (or ATC holding it for them): it waits, its tail never into them
            else:
                back = bearing_deg(loc.lat, loc.lon, *loc.push_to)
                step = min(ahead, PUSH_KT * 0.5144)
                loc.lat, loc.lon, _ = advance(loc.lat, loc.lon, back, step / 0.5144, 0.0, 1.0)
                loc.hdg, gs = (back + 180) % 360, -PUSH_KT  # nose the other way: backwards
        elif loc.stage == "start":
            if now - loc.stage_t >= START_S:
                loc.stage, loc.stage_t = "taxi", now
        elif loc.stage == "taxi":
            said = self._try_call(plane, "taxi_out", icao, ident, now, lat=loc.push_to[0], lon=loc.push_to[1])
            out += said
            loc.go_t = max(loc.go_t, self._heard_by(said))
            ahead = advance(loc.lat, loc.lon, loc.hdg, 40.0 / 0.5144, 0.0, 1.0)
            crossing, cross_m = self._crossing_along(geo, plane, ahead[:2])
            if crossing and crossing not in loc.crossed:
                said = self._try_call(plane, "cross", icao, crossing, now)
                out += said
                loc.go_t = max(loc.go_t, self._heard_by(said))
                if said or not self._call_waits(plane, "cross", now):
                    loc.crossed += (crossing,)
                    plane.said.discard("cross")  # (the next runway on its way gets its own)
                    plane.call_due.pop("cross", None)
            limits: list[float] = []
            if now < loc.go_t or not self._told(plane, now) or self._call_waits(plane, "taxi_out", now) \
                    or (crossing and crossing not in loc.crossed and cross_m <= CROSS_STOP_M):
                limits.append(0.0)  # its clearance first, heard on the frequency, then it moves (Air Canada moved off
                # before its "ready to taxi", lined up before its takeoff clearance and crossed a runway untold)
            if (yields := self._yields_kt(plane, loc, now)) is not None:
                limits.append(yields)  # ATC's: the user first (stopped short of them, or in line behind them)
            out += self._hold_call(plane, icao, now)
            if self._left_m(loc) < TOWER_HANDOFF_M and self._calls_on(plane):  # nearly there: "contact tower"
                out += self._try_call(plane, "handoff_tower", icao, "", now)
            if self._users_runway_at(geo, *ahead[:2], now):
                limits.append(0.0)  # not across the runway the user has
            if self._runway_in_use_at(geo, *ahead[:2], plane):
                limits.append(0.0)  # nor across one a departure is rolling on or an arrival about to land on
            if (gap := self._queued(plane, now)) is not None:
                limits.append(math.sqrt(2 * QUEUE_DECEL_MS2 * max(gap - QUEUE_GAP_M, 0.0)) / 0.5144)  # in line behind it
            if (guard := self._guard_kt(plane, loc)) is not None:
                limits.append(guard)  # never into the user, whatever else
            if (safe := self._safety_kt(plane, loc)) is not None:
                limits.append(safe)  # nor into anyone else
            limit = min(limits) if limits else None
            if self._waited_out(plane, loc, now):
                return self._remove(plane)
            if loc.aside and loc.follow.done:
                limit = 0.0  # pulled aside: waits there for the other to go by
                self._aside_over(plane, loc, now)
            loc.lat, loc.lon, loc.hdg, gs = loc.follow.step(loc.lat, loc.lon, limit_kt=limit, hdg=loc.hdg)
            if loc.aside:
                pass
            elif loc.follow.done and loc.pull_in:
                loc.stage, loc.stage_t = "stand_wait", now  # (on the stand it pulled into)
            elif loc.follow.done:
                loc.stage, loc.stage_t = "hold_short", now
        elif loc.stage == "hold_short":
            real = self.flights.get(plane.key[5:]) if plane.live else None
            rolling = real is None or now - real.t > LOST_S or not real.on_ground or (
                real.gs_kt >= 30 and geo.runway_at(real.lat, real.lon, 10.0) is not None)
            if (d := self.replays.by_key(plane.key)) is not None and d.track and now < d.track[0].t + REPLAY_S:
                rolling = False  # a replayed one waits for its real one's roll too, as a live one does
            end = geo.end(ident)
            busy = end is not None and (self._users_runway_at(geo, *geo.frame.to_latlon(*end.threshold), now)
                                        or self._arrival_close(geo, end)  # (one of LocalTC's coming in to it)
                                        or self._runway_crossed(geo, end, plane)  # (one crossing it downfield)
                                        or self._user_head_on(geo, end, self.own)
                                        or self._user_first_at(geo, end, plane, now))  # (the user waiting there first)
            waited = now - loc.stage_t >= HOLD_SHORT_MAX_S
            gap_left = self._gap_left(plane, end, now) if end is not None else 0.0
            ready = (rolling or waited) and not busy and gap_left <= 0
            if not ready and (rolling or waited) and not busy and end is not None and LUAW_GAP_S[0] <= gap_left <= LUAW_GAP_S[1] \
                    and "lineup" not in plane.said and self._calls_on(plane) and not self._runway_taken(plane, geo, end, leaving_ok=True):
                # The one ahead just off: "line up and wait", as the pilot gets it, cleared as the gap's there
                said = self._try_call(plane, "lineup", icao, ident, now)
                out += said
                if said:
                    loc.go_t, loc.luaw = now + 2.0, True
            if loc.luaw and now >= loc.go_t and self._told(plane, now) and not busy:
                if self._line_up(plane, geo, ident, now):
                    ready = False
            if ready and "takeoff" not in plane.said and self._calls_on(plane):
                said = self._try_call(plane, "takeoff", icao, ident, now)
                out += said
                if said:
                    loc.go_t = self._heard_by(said) + self.atc.voices_behind()  # (heard, not only said: it rolled first)
                elif self._call_waits(plane, "takeoff", now):
                    ready = False  # its clearance first (the frequency busy): it waits for a gap, then goes whatever
            if ready and now >= loc.go_t and self._told(plane, now):
                self._released[end.runway.name] = now, self._wake_of(plane)
                if not rolling and plane.live:
                    self._kept_off[plane.key] = now + EARLY_KEPT_OFF_S  # gone before its real one: not made again
                if not self._line_up(plane, geo, ident, now):
                    return self._release(plane, now)
        elif loc.stage == "line_up":
            # Lining up already when the user was given the runway (it only starts with the runway free): it goes on
            # and goes, the user lined up behind it. It stopped dead on Denver's 17L instead, the user told to line up
            # and wait behind it, each waiting for the other for ten minutes. Only a user landing on it stops it.
            user = self._user_runway
            limit = 0.0 if user is not None and user[2] == "landing" and self._users_runway_at(geo, loc.lat, loc.lon, now) \
                else None
            loc.lat, loc.lon, loc.hdg, gs = loc.follow.step(loc.lat, loc.lon, limit_kt=limit, hdg=loc.hdg)
            if loc.follow.done and loc.luaw:
                # Lined up, waiting for its takeoff clearance: the gap behind the one ahead, and the runway ahead clear
                end = geo.end(ident)
                if end is None or self._gap_left(plane, end, now) <= 0 and not self._runway_crossed(geo, end, plane):
                    said = self._try_call(plane, "takeoff", icao, ident, now) if "takeoff" not in plane.said else []
                    out += said
                    if (said or "takeoff" in plane.said or not self._call_waits(plane, "takeoff", now)) and loc.go_t < now + 1e8:
                        loc.luaw = False
                        loc.go_t = now + (3.0 if said else 0.0)
            elif loc.follow.done and now >= loc.go_t and self._told(plane, now):
                if (end := geo.end(ident)) is not None:
                    self._released[end.runway.name] = now, self._wake_of(plane)
                return self._release(plane, now)
        loc.alt_ft = geo.airport.elev_ft
        steering = loc.follow is not None and loc.stage in ("taxi", "line_up")
        turning = loc.follow.turn_dps if steering else 0.0
        out.append(self._send(plane, AiTrack(object_id=plane.object_id, lat=loc.lat, lon=loc.lon, alt_ft=loc.alt_ft,
                                             hdg=loc.hdg, gs_kt=gs, turn_dps=turning, on_ground=True, blend_s=1.5,
                                             steer_deg=loc.follow.steer_deg if steering else 0.0), now))
        return out + self._lights(plane, on_ground=True, gs=abs(gs) if loc.stage != "push" else 0.0, agl=0.0,
                                  lat=loc.lat, lon=loc.lon)

    def _runway_changed(self, plane: Plane, loc: Local, geo: AirportGeometry, now: float) -> bool:
        """Its runway isn't one in use any more (the airport turned round, the ATIS changed): taxied on to the one ATC
        gives it now, from where it is."""
        if not self.s.atc_control or loc.stage not in ("push", "start", "taxi", "hold_short") \
                or loc.aside or loc.pull_in or "takeoff" in plane.said or now - loc.runway_t < RUNWAY_CHECK_S \
                or not self.atc.runways_known(geo.icao):
            return False
        loc.runway_t = now
        end = self._atc_departure_end(plane, geo)
        if end is None or end.ident == loc.runway[1]:
            return False
        at = loc.push_to if loc.stage in ("push", "start") and loc.push_to is not None else (loc.lat, loc.lon)
        graph = self._graph(geo.icao, self._span(plane))
        if graph is None:
            return False
        with self._round_users_route(geo, graph):
            route = graph.departure_route(*at, end)
        nodes = [n for n in route.nodes if n in graph.positions] if route is not None else []
        if len(nodes) < 2:
            return False
        old = loc.follow
        points = [at] + [geo.frame.to_latlon(*graph.positions[n]) for n in nodes[1:]]
        loc.follow = Follower(points, gs_kt=0.0 if loc.stage != "taxi" or old is None else old.gs_kt, exit_index=-1,
                              last_hdg=loc.hdg if loc.stage in ("taxi", "hold_short") else None,
                              wheelbase_m=self._wheelbase(plane), nose_m=self._nose(plane))
        if loc.stage == "hold_short":
            loc.stage, loc.stage_t = "taxi", now
        loc.runway = plane.runway = (geo.icao, end.ident)
        plane.said.discard("taxi_out")
        plane.call_due.pop("taxi_out", None)
        self._did(f"{plane.callsign or 'A departure'} now out to {end.ident}: the runways in use changed")
        return True

    @staticmethod
    def _wake_of(plane: Plane) -> str:
        return wake_category(plane.flight.type if plane.flight is not None else "") or "M"

    def _gap_left(self, plane: Plane, end, now: float) -> float:
        """Seconds until it may go behind the last departure off that runway (its own runway's: one a minute off the whole
        airport, Madrid's two departure runways queued back across the taxiways the arrivals use)."""
        then, wake = self._released.get(end.runway.name, (-1e9, ""))
        return then + departure_gap_s(wake, self._wake_of(plane), TAKEOFF_GAP_S) - now

    def _wake_gap(self, plane: Plane, base_s: float) -> float:
        """Behind the last departure off this runway: the runway's pace, or the wake time behind a heavy (a super)."""
        return departure_gap_s(self._released_wake, self._wake_of(plane), base_s)

    def _line_up(self, plane: Plane, geo: AirportGeometry, ident: str, now: float) -> bool:
        """From the hold short onto the runway on its wheels, a curve round to the centreline: it was slid there
        sideways over 12 s, the nose swinging round on the spot. False when there's no runway to line up on."""
        loc, end = plane.local, geo.end(ident)
        if end is None:
            return False
        xy = geo.xy(loc.lat, loc.lon)
        along, _ = end.runway.along_across(xy)
        u, way = unit(end.runway.ends[0].heading_true), unit(end.heading_true)
        foot = (end.runway.center[0] + u[0] * along, end.runway.center[1] + u[1] * along)
        turn_in = geo.frame.to_latlon(foot[0] + way[0] * LINE_UP_IN_M, foot[1] + way[1] * LINE_UP_IN_M)
        lined = geo.frame.to_latlon(foot[0] + way[0] * (LINE_UP_IN_M + LINE_UP_ON_M), foot[1] + way[1] * (LINE_UP_IN_M + LINE_UP_ON_M))
        loc.follow = Follower(rounded([(loc.lat, loc.lon), turn_in, lined], TURN_RADIUS_M), gs_kt=0.0, exit_index=-1,
                              last_hdg=loc.hdg, wheelbase_m=self._wheelbase(plane))
        loc.stage, loc.stage_t = "line_up", now
        return True

    # --- the user and LocalTC's on the ground: ATC's decision (ground_priority.py), and a last guard ---------------

    def _span(self, plane: Plane) -> float:
        kind = self._kind(plane)
        return (wingspan_m(kind) if kind else 0.0) or 36.0

    def _kind(self, plane: Plane) -> str:
        f = plane.flight
        kind = (f.type or self.types(f.hex)) if f is not None else ""
        if not kind and (model := parse_model(plane.title, plane.livery)) is not None:
            kind = model.type
        return kind

    def _mover(self, plane: Plane) -> Mover | None:
        """One of LocalTC's moving (or about to) on the ground, as the rules see it; None for the rest."""
        loc = plane.local
        if plane.object_id is None or loc is None or not loc.on_ground:
            return None
        out_bound = plane.mode == "taxi_out" and loc.stage in ("push", "start", "taxi", "hold_short", "clearing",
                                                                 "stand_wait")
        in_bound = plane.mode == "landing" and loc.follow is not None and loc.follow.index > loc.follow.exit_index
        if not (out_bound or in_bound):
            return None
        path: tuple[tuple[float, float], ...]
        if loc.stage == "push" and loc.push_to is not None:
            path = (loc.push_to,)
            hdg = bearing_deg(loc.lat, loc.lon, *loc.push_to)
        elif loc.follow is not None and loc.stage not in ("hold_short", "start", "stand_wait"):
            path = tuple(loc.follow.points[loc.follow.index:])
            hdg = loc.hdg
        else:
            path, hdg = (), loc.hdg
        gs = loc.follow.gs_kt if loc.follow is not None and loc.stage in ("taxi", "") else abs(loc.gs_kt)
        geo = self._geo(loc.runway[0]) if loc.runway is not None else None
        return Mover(plane.object_id, plane.callsign, self._kind(plane), loc.lat, loc.lon, hdg, gs, path,
                     span_m=self._span(plane), holding=loc.stage in ("hold_short", "start", "stand_wait"),
                     no_way_round=loc.no_way_round, departing=plane.mode == "taxi_out",
                     into_m=self._into_m(loc, geo) if geo is not None else 0.0, resolving=loc.resolving)

    def _movers(self, now: float) -> list[Mover]:
        """LocalTC's aircraft moving (or about to) on the ground near the user, as ATC is told of them."""
        own = self.own
        if own is None or not own.on_ground:
            return []
        out = []
        for plane in self.planes.values():
            m = self._mover(plane)
            if m is not None and haversine_nm(m.lat, m.lon, own.lat, own.lon) * M_PER_NM <= NEAR_GROUND_M:
                out.append(m)
        return out

    # --- LocalTC's own against each other: one waits, never both (ground_priority.between) --------------------------

    # --- standoffs: found, and got out of in a bounded time ----------------------------------------------------------

    @staticmethod
    def _speed(loc: Local) -> float:
        return loc.follow.gs_kt if loc.follow is not None and loc.stage in ("taxi", "") else abs(loc.gs_kt)

    @staticmethod
    def _facing(a: tuple[float, float, float], b: tuple[float, float, float]) -> bool:
        """Two (lat, lon, heading) nose to nose: headed about opposite ways, each ahead of the other's nose."""
        if haversine_nm(a[0], a[1], b[0], b[1]) * M_PER_NM > STANDOFF_M:
            return False
        if abs((a[2] - b[2] + 540) % 360 - 180) < 180 - STANDOFF_FACING_DEG:
            return False
        ab = abs((bearing_deg(a[0], a[1], b[0], b[1]) - a[2] + 540) % 360 - 180)
        ba = abs((bearing_deg(b[0], b[1], a[0], a[1]) - b[2] + 540) % 360 - 180)
        return ab <= STANDOFF_FACING_DEG and ba <= STANDOFF_FACING_DEG

    def _standoffs(self, now: float) -> list[Any]:
        """Two nose to nose and both stopped (LocalTC's, or one of them and the user), a ring of three or more each
        waiting for the next, or one stood behind something that never moves: found after a few seconds, and the one
        that gives way (never the user) set getting out of it (``_resolve``), a step at a time."""
        out: list[Any] = []
        own = self.own
        stopped = {}
        for plane in self.planes.values():
            loc = plane.local
            if self._mover(plane) is None or loc.stage in ("hold_short", "start", "stand_wait"):
                continue
            if self._speed(loc) < 2:
                loc.stopped_t = loc.stopped_t if loc.stopped_t is not None else now
                stopped[plane.key] = plane
            else:
                loc.stopped_t = None
        found: dict[tuple[str, ...], str] = {}  # the standoff: the one to get out of it
        keys = sorted(stopped)
        for k, a in enumerate(keys):
            pa = stopped[a]
            la = pa.local
            for b in keys[k + 1:]:
                pb = stopped[b]
                lb = pb.local
                if self._facing((la.lat, la.lon, la.hdg), (lb.lat, lb.lon, lb.hdg)):
                    ma, mb = self._mover(pa), self._mover(pb)
                    # (the one already waiting for the other, if one is: never the one that was told to go on)
                    waiting = self._pair_loser.get(tuple(sorted((pa.object_id, pb.object_id))))
                    found[(a, b)] = (a if waiting == pa.object_id else b) if waiting is not None \
                        else (b if goes_first(ma, mb) else a)
            if own is not None and own.on_ground and own.gs_kt < 2 \
                    and self._facing((la.lat, la.lon, la.hdg), (own.lat, own.lon, own.hdg_true)):
                found[(a, "user")] = a  # (never the user: theirs is always the way forward)
        # A ring: each waiting for the next, back round to the first.
        for start in keys:
            ring, at = [start], stopped[start].local.waiting_for
            while at in stopped and at not in ring and len(ring) < 8:
                ring.append(at)
                at = stopped[at].local.waiting_for
            if at == start and len(ring) >= 2:
                movers = [self._mover(stopped[x]) for x in ring]
                loser = min(range(len(ring)), key=functools.cmp_to_key(
                    lambda i, j: -1 if goes_first(movers[j], movers[i]) else 1))
                found[tuple(sorted(ring))] = ring[loser]
        # Stood behind something that never moves (a parked one sticking out, the sim's own stopped on the way).
        # (Behind one waiting its turn at the holding point, longer than any turn takes: Punta Cana's 787 queued
        # minutes behind the A330, which is right; ten minutes is something stuck.)
        for key, plane in stopped.items():
            who = plane.local.waiting_for
            if not who or who in stopped or who == "user":
                continue
            if who.startswith("sim:"):
                # The sim's own: moving on, nothing stuck; stood in line ahead (the holding point), a queue's wait;
                # stood across the way, a while (the sim's own get going again by themselves)
                since = self._native_still.get(int(who[4:]))
                queue = plane.local.behind is not None and plane.local.behind[0] == who
                if since is not None and now - since >= (QUEUE_WAITING_STUCK_S if queue else QUEUE_STUCK_S):
                    found[(key, who)] = key
                continue
            ahead = self.planes.get(who)
            moving_one = ahead is not None and self._mover(ahead) is not None
            if not moving_one or now - (plane.local.stopped_t or now) >= QUEUE_WAITING_STUCK_S:
                found[(key, who)] = key
        for pair, loser in found.items():
            first = self._standoff_t.setdefault(pair, now)
            plane = self.planes.get(loser)
            if plane is None or plane.local is None or now - first < STANDOFF_SEEN_S:
                continue
            if plane.local.resolve_step == 0:
                other = next((x for x in pair if x != loser), "")
                self._did(f"{plane.callsign or 'An aircraft'} nose to nose with "
                          f"{'you' if other == 'user' else (self.planes[other].callsign if other in self.planes else 'another')}"
                          f": it gives way")
                plane.local.resolve_from = other
                out += self._next_step(plane, plane.local, now)
        self._standoff_t = {k: v for k, v in self._standoff_t.items() if k in found}
        for plane in list(self.planes.values()):
            loc = plane.local
            if loc is not None and loc.resolve_step > 0 and plane.key in self.planes:
                out += self._resolve(plane, loc, now)
        return out

    # --- past each other: nothing stays stuck --------------------------------------------------------------------------

    def _unstick(self, now: float) -> None:
        """No two of LocalTC's stay in each other's way. Rules between pairs always left some knot of three or four nobody
        could get out of (Madrid: four stood on LA for ten minutes, and the pilot taxied into the middle of them; at that
        airport's own pace, one in two got stuck). One that's stood still ``STUCK_S`` for another that isn't just
        waiting its turn goes on, and the two pay no more heed to each other until they're well apart: far from the
        pilot nobody sees them slip by. In the pilot's sight it's ``_resolve``'s to get one out of the way."""
        for plane in self.planes.values():
            loc = plane.local
            if loc is None or not loc.past:
                continue
            for key in list(loc.past):
                other = self.planes.get(key)
                there = other.local if other is not None else None
                if there is None or haversine_nm(loc.lat, loc.lon, there.lat, there.lon) * M_PER_NM > PAST_CLEAR_M \
                        and now - loc.past[key] > PAST_LEAST_S:
                    del loc.past[key]
                    if there is not None:
                        there.past.pop(plane.key, None)
        standing: dict[str, Plane] = {}
        for plane in self.planes.values():
            loc = plane.local
            if loc is None:
                continue
            if self._mover(plane) is None or loc.stage not in ("taxi", "") or self._speed(loc) >= 2:
                loc.stuck_t = None
                continue
            loc.stuck_t = now if loc.stuck_t is None else loc.stuck_t
            standing[plane.key] = plane
        for plane in standing.values():
            loc = plane.local
            if now - loc.stuck_t < (STUCK_S if now - loc.unstuck_t > STUCK_AGAIN_S else STUCK_NEXT_S):
                continue
            blocker = self._blocked_by(plane, loc)
            if not blocker or self._turn_comes(plane, blocker, standing):
                continue
            other = self.planes[blocker]
            if not (self._out_of_view(loc.lat, loc.lon) and self._out_of_view(other.local.lat, other.local.lon)) \
                    and (now - loc.stuck_t < STUCK_SEEN_S or self._dist_nm(loc.lat, loc.lon) * M_PER_NM < STUCK_CLOSE_M):
                continue  # (in the pilot's sight: given longer to get out of it by itself, and never right by them)
            loc.past[blocker] = other.local.past[plane.key] = now
            loc.stuck_t = loc.unstuck_t = now
            if loc.aside:
                loc.aside = ""
                self._replan(plane, loc, now)
            log.info("Traffic: %s and %s past each other, stood %.0f s in each other's way", plane.callsign or plane.title,
                     other.callsign or other.title, STUCK_S)

    def _blocked_by(self, plane: Plane, loc: Local) -> str:
        """The key of the one of LocalTC's it's standing still for, "" for nobody."""
        got = self._traffic_yield.get(plane.object_id) if plane.object_id is not None else None
        for key in (loc.aside, got[1] if got is not None and got[0] < STUCK_NEAR_M else "", loc.waiting_for,
                    loc.behind[0] if loc.behind is not None else ""):
            if key and key not in loc.past and (other := self.planes.get(key)) is not None and other.local is not None:
                return key
        return ""

    def _turn_comes(self, plane: Plane, blocker: str, standing: dict[str, Plane]) -> bool:
        """It's only waiting its turn: the one in its way is moving (by in a moment), or it's in line behind one that's
        waiting its own (the holding point, a clearance, a runway in use), and so on up the line. One across its way, or
        coming the other way, and standing there isn't a turn to wait for; nor is a line that comes round to itself."""
        seen, me, key = {plane.key}, plane, blocker
        while key not in seen:
            seen.add(key)
            other = self.planes.get(key)
            there = other.local if other is not None else None
            if there is None:
                return False
            if not self._in_line(me, key, there):
                return me is not plane or self._speed(there) >= 2  # (further up the line: that one's own to get out of)
            if key not in standing:
                return True
            ahead = self._blocked_by(other, there)
            if not ahead:
                return True
            me, key = other, ahead
        return False

    def _in_line(self, plane: Plane, key: str, there: Local) -> bool:
        """``plane`` is behind the one at ``key`` in a line, not across its way nor head on with it."""
        loc = plane.local
        if loc.aside == key:
            return False
        got = self._traffic_yield.get(plane.object_id) if plane.object_id is not None else None
        if got is not None and got[1] == key:
            return got[2] in ("line", "merge")
        return abs((there.hdg - loc.hdg + 540) % 360 - 180) < 70

    def _other_gone(self, loc: Local) -> bool:
        """The one it gave way to is well clear (or gone)."""
        _, at = self._other_way(loc)
        return at is None or haversine_nm(loc.lat, loc.lon, *at) * M_PER_NM > STANDOFF_M

    def _in_standoff(self, plane: Plane) -> bool:
        return any(plane.key in pair for pair in self._standoff_t)

    def _resolve(self, plane: Plane, loc: Local, now: float) -> list[Any]:
        """Getting out of a standoff: each step given ``standoff_s``; still in it after that, the next. Out of it (and
        done moving aside), back to its way."""
        busy = loc.stage == "stand_wait" or (loc.pull_in and loc.follow is not None
                                                                       and not loc.follow.done)
        if not self._in_standoff(plane) and not busy and now - loc.resolve_t >= STANDOFF_SEEN_S:
            loc.resolve_step, loc.resolving, loc.resolve_from, loc.standoff_t = 0, "", "", None
            return []
        if now - loc.resolve_t < self.s.standoff_s or (busy and self._speed(loc) >= 1):
            return []
        if busy and not self._in_standoff(plane):
            return []  # (on its way into the stand, or its push: carrying on, nobody waiting on it)
        return self._next_step(plane, loc, now)

    def _next_step(self, plane: Plane, loc: Local, now: float) -> list[Any]:
        """The next way out of a standoff that works: round another way, into a free stand, the other going round
        instead; and at the last taken away, where the user can't see it go (or after ``STANDOFF_LONGEST_S`` in their
        sight). Never backed down the taxiway: an aircraft can't reverse, and one pushed back 165 m at 2 knots
        (Madrid's A330, Lisbon's 777: "you can't just push back like that, that isn't how it works")."""
        while loc.resolve_step < 4:
            loc.resolve_step += 1
            loc.resolve_t = now
            if loc.resolve_step == 1 and self._go_round(plane, loc, now):
                loc.resolving = "reroute"
                return []
            if loc.resolve_step == 2 and self._pull_in(plane, loc):
                loc.resolving = "stand"
                return []
            if loc.resolve_step == 3 and self._other_goes_round(plane, loc, now):
                return []
        loc.standoff_t = loc.standoff_t or now
        if not self._out_of_view(loc.lat, loc.lon) and now - loc.standoff_t < STANDOFF_LONGEST_S:
            loc.resolve_step = 0  # (in the user's sight: waiting on, and each way out looked for again)
            return []
        self._did(f"{plane.callsign or 'An aircraft'} couldn't get out of the way: taken away")
        return self._remove(plane)

    def _other_goes_round(self, plane: Plane, loc: Local, now: float) -> bool:
        """The one it's nose to nose with, if it's LocalTC's own, goes round another way instead."""
        other = self.planes.get(loc.resolve_from)
        there = other.local if other is not None else None
        if there is None or there.follow is None or there.stage not in ("taxi", "") or there.aside or there.pull_in:
            return False
        before = there.resolve_from
        there.resolve_from = plane.key
        if self._go_round(other, there, now):
            there.resolving = "reroute"
            return True
        there.resolve_from = before
        return False

    def _other_way(self, loc: Local) -> tuple[list[tuple[float, float]], tuple[float, float] | None]:
        """Where the one it's giving way to is and is going (lat, lon), and where it is."""
        who = loc.resolve_from
        own = self.own
        if who == "user" and own is not None:
            got = self.atc.user_taxi()
            way = list(got[1][:40]) if got is not None else []
            return [(own.lat, own.lon)] + way, (own.lat, own.lon)
        other = self.planes.get(who)
        there = other.local if other is not None else None
        if there is None:
            if other is not None and other.spot is not None:
                at = self._spot_latlon(other.spot)
                return [at], at
            return [], None
        way = list(there.follow.points[there.follow.index:there.follow.index + 40]) if there.follow is not None else []
        return [(there.lat, there.lon)] + way, (there.lat, there.lon)

    def _new_way(self, loc: Local, graph: TaxiGraph, geo: AirportGeometry, route) -> list[tuple[float, float]]:
        """The points of a new route from where it stands: not back to one behind its nose, or right at it, first. Calgary's
        Dash 8, stopped a metre past the junction it was to turn off at, went round in a full circle on the taxiway to
        come at it again."""
        xy = [graph.positions[n] for n in route.nodes if n in graph.positions]
        here = geo.xy(loc.lat, loc.lon)
        nose = math.radians(loc.hdg)
        while len(xy) >= 2 and math.dist(here, xy[0]) < START_PAST_M:
            dx, dy = xy[0][0] - here[0], xy[0][1] - here[1]
            if dx * math.sin(nose) + dy * math.cos(nose) > 5.0:
                break  # (ahead of it)
            xy.pop(0)
        return [(loc.lat, loc.lon)] + [geo.frame.to_latlon(*p) for p in xy]

    def _go_round(self, plane: Plane, loc: Local, now: float, most_m: float = math.inf) -> bool:
        """Another way to where it's going, keeping clear of the other and its way (and of the user's cleared route);
        ``most_m``: no longer than its own by more than that."""
        if loc.resolve_from == "user" and self.own is not None:
            return self._round_user(plane, loc, self.own, now, force=True)
        avoid, at = self._other_way(loc)
        if at is None or loc.follow is None:
            return False
        geo = self._loc_geo(plane)
        graph = self._graph(geo.icao, self._span(plane)) if geo is not None else None
        start = graph.nearest_node(loc.lat, loc.lon) if graph is not None else None
        if start is None:
            return False
        with self._round_users_route(geo, graph), \
                graph.avoiding([geo.xy(*p) for p in avoid], (self._span(plane) + 36.0) / 2 + 15):
            if loc.follow.spot is not None:
                route = graph.route(start, {("parking", loc.follow.spot)}, heading=loc.hdg)
            else:
                end = geo.end(plane.runway[1]) if plane.runway else None
                route = graph.departure_route(loc.lat, loc.lon, end, heading=loc.hdg) if end is not None else None
        if route is None or self._new_crossing(geo, loc.follow, route) or route.length_m > self._left_m(loc) + most_m:
            return False
        points = self._new_way(loc, graph, geo, route)
        if len(points) < 2 or self._reverses(loc, points):
            return False  # (never round by turning back on the taxiway: an A330 did, and swung its wing over the user)
        old = loc.follow
        loc.follow = Follower(points, gs_kt=0.0, exit_index=0, spot=old.spot, index=1, last_hdg=loc.hdg,
                              wheelbase_m=old.wheelbase_m, nose_m=old.nose_m)
        within = (self._span(plane) + 36.0) / 2 + 5
        if self._route_passes(loc, *at, within_m=within) or self._meets_coming(loc, avoid, within):
            loc.follow = old
            return False
        self._did(f"{plane.callsign or 'An aircraft'} taking another way round")
        return True

    @staticmethod
    def _new_crossing(geo: AirportGeometry, follow: Follower, route) -> bool:
        """Another way round that crosses a runway its own way didn't: never taken (Madrid's A330, round the user,
        went off across 14R: "NO IT CANT DIVERT ON THE RUNWAY"). Waiting is better."""
        if not route.crossings:
            return False
        ahead = [p[:2] for p in follow.points[max(0, follow.index - 1):]] if follow is not None else []
        crossed: set[str] = set()
        for a, b in zip(ahead, ahead[1:]):
            n = max(1, int(haversine_nm(*a, *b) * M_PER_NM // 15))
            for k in range(n + 1):
                on = geo.runway_at(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)
                if on is not None:
                    crossed.add(on.name)
        return any(name not in crossed for name in route.crossings)

    def _meets_coming(self, loc: Local, way: list[tuple[float, float]], within_m: float) -> bool:
        """Its route runs down the way the other is coming along (another way round that's the same stretch for its
        first few hundred metres: it met the other on it, three times over): as far as half way to the other."""
        if len(way) < 2:
            return False
        reach = haversine_nm(loc.lat, loc.lon, *way[0]) * M_PER_NM
        stretch, gone, here = [], 0.0, way[0]
        for point in way[1:]:
            gone += haversine_nm(*here, *point) * M_PER_NM
            if gone > reach:
                break
            stretch.append(point)
            here = point
        return any(self._route_passes(loc, a, b, ahead_m=reach / 2 + within_m, within_m=within_m) for a, b in stretch)

    def _pull_in(self, plane: Plane, loc: Local) -> bool:
        """Into a free stand close by, off the other's way: its stand, taxiing in; taxiing out, in there until the
        other's past, then pushed back and out again."""
        avoid, at = self._other_way(loc)
        geo = self._loc_geo(plane)
        if geo is None or loc.follow is None:
            return False
        span = self._span(plane)
        graph = self._graph(geo.icao, span)
        start = graph.nearest_node(loc.lat, loc.lon) if graph is not None else None
        if start is None:
            return False
        taken = self._taken(geo.icao)
        radii = geo.stand_radii
        clear = (span + 36.0) / 2 + 10
        goals = set()
        for i, p in enumerate(geo.airport.parking):
            if not p.kind.startswith(("gate", "ramp")) or haversine_nm(loc.lat, loc.lon, p.lat, p.lon) * M_PER_NM > STAND_NEAR_M:
                continue
            if not fits_stand(radii[i] if i < len(radii) else p.radius_m, span) or self._reserved_at(p.lat, p.lon):
                continue
            if any(haversine_nm(p.lat, p.lon, a, b) * M_PER_NM < max(p.radius_m, 15.0) for a, b in taken):
                continue
            if any(haversine_nm(p.lat, p.lon, a, b) * M_PER_NM < clear for a, b in avoid):
                continue
            goals.add(("parking", i))
        if not goals:
            return False
        with self._round_users_route(geo, graph), graph.avoiding([geo.xy(*p) for p in avoid], clear):
            route = graph.route(start, goals, heading=loc.hdg)
        if route is None or not route.nodes or route.nodes[-1][0] != "parking":
            return False
        spot = route.nodes[-1][1]
        points = self._new_way(loc, graph, geo, route)
        old = loc.follow
        loc.follow = Follower(points, gs_kt=0.0, exit_index=0, spot=spot, index=1, last_hdg=loc.hdg,
                              wheelbase_m=old.wheelbase_m, nose_m=old.nose_m)
        if at is not None and self._route_passes(loc, *at, within_m=clear - 5):
            loc.follow = old
            return False
        plane.spot = (geo.icao, spot)  # (kept for it: nobody else is put there meanwhile)
        loc.pull_in = plane.mode == "taxi_out"
        self._did(f"{plane.callsign or 'An aircraft'} pulling into {geo.airport.parking[spot].name.title()} to let "
                  f"{'you' if loc.resolve_from == 'user' else 'the other'} by")
        return True

    @staticmethod
    def _branch_off(graph, geo: AirportGeometry, point: tuple[float, float], avoid: list[tuple[float, float]],
                    clear: float, trail: list[tuple[float, float]]) -> list[tuple[float, float]] | None:
        """From a junction at ``point`` (on the way it came), a taxiway leading off away from ``avoid`` (the other's
        place and way): the points to back along it until it's ``clear`` of them; None if there's no such way."""
        node = graph.nearest_node(*point)
        if node is None or math.dist(graph.positions[node], geo.xy(*point)) > 3.0 or len(graph.edges[node]) < 3:
            return None
        came = {(round(a, 6), round(b, 6)) for a, b in trail}

        line = [geo.xy(a, b) for a, b in avoid]

        def far(xy: tuple[float, float]) -> float:
            """From the other's place and its way (the line along it, not only its points: they're far apart)."""
            if len(line) < 2:
                return min((math.dist(xy, q) for q in line), default=math.inf)
            return min(_to_segment(xy, a, b) for a, b in zip(line, line[1:]))

        for edge in sorted(graph.edges[node], key=lambda e: -far(graph.positions[e.to])):
            if edge.runway:
                continue  # (never backed onto a runway)
            at = geo.frame.to_latlon(*graph.positions[edge.to])
            if (round(at[0], 6), round(at[1], 6)) in came:
                continue
            branch, here, seen = [at], edge.to, {node, edge.to}
            while far(graph.positions[here]) < clear and len(branch) < 4:
                nxt = next((e.to for e in graph.edges[here] if e.to not in seen and not e.runway
                            and far(graph.positions[e.to]) > far(graph.positions[here])), None)
                if nxt is None:
                    break
                seen.add(nxt)
                here = nxt
                branch.append(geo.frame.to_latlon(*graph.positions[nxt]))
            if far(graph.positions[here]) >= clear:
                return branch
        return None

    def _replan(self, plane: Plane, loc: Local, now: float) -> None:
        """Pushed back clear: its way on from here (to its stand, or its runway), round the other where there's a way."""
        old = loc.follow
        geo = self._loc_geo(plane)
        if geo is None or old is None:
            return
        avoid, _ = self._other_way(loc)
        graph = self._graph(geo.icao, self._span(plane))
        start = graph.nearest_node(loc.lat, loc.lon) if graph is not None else None
        if start is None:
            return
        with self._round_users_route(geo, graph), \
                graph.avoiding([geo.xy(*p) for p in avoid], (self._span(plane) + 36.0) / 2 + 15):
            if old.spot is not None:
                route = graph.route(start, {("parking", old.spot)}, heading=loc.hdg)
            else:
                end = geo.end(plane.runway[1]) if plane.runway else None
                route = graph.departure_route(loc.lat, loc.lon, end, heading=loc.hdg) if end is not None else None
        if route is None:
            return
        points = self._new_way(loc, graph, geo, route)
        if len(points) >= 2:
            loc.follow = Follower(points, gs_kt=0.0, exit_index=0, spot=old.spot, index=1, last_hdg=loc.hdg,
                                  wheelbase_m=old.wheelbase_m, nose_m=old.nose_m)

    def _loc_geo(self, plane: Plane) -> AirportGeometry | None:
        loc = plane.local
        icao = loc.runway[0] if loc is not None and loc.runway else plane.spot[0] if plane.spot else None
        return self._geo(icao) if icao else None

    def _junctions(self, icao: str) -> list[tuple[float, float]]:
        """Where three or more taxiways meet at ``icao`` (x, y): where one waits for a stretch to clear."""
        if icao not in self._junction_xy:
            graph = self._graph(icao)
            out = []
            if graph is not None:
                for node, edges in graph.edges.items():
                    if node[0] == "point" and len({e.to for e in edges}) >= 3 and node in graph.positions:
                        out.append(graph.positions[node])
            self._junction_xy[icao] = out
        return self._junction_xy[icao]

    def _near_junction(self, geo: AirportGeometry, xy: tuple[float, float]) -> bool:
        cells = self._junction_cells.get(geo.icao)
        if cells is None:
            cells = self._junction_cells[geo.icao] = {}
            for j in self._junctions(geo.icao):
                cells.setdefault((int(j[0] // JUNCTION_M), int(j[1] // JUNCTION_M)), []).append(j)
        cx, cy = int(xy[0] // JUNCTION_M), int(xy[1] // JUNCTION_M)
        return any(math.dist(xy, j) < JUNCTION_M
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in cells.get((cx + dx, cy + dy), ()))

    def _into_m(self, loc: Local, geo: AirportGeometry) -> float:
        """How far it's come since the last junction behind it (along the way it came): into the stretch it's on."""
        follow = loc.follow
        if follow is None:
            return 0.0
        here, gone = geo.xy(loc.lat, loc.lon), 0.0
        for point in reversed(follow.points[:follow.index]):
            xy = geo.xy(*point)
            gone += math.dist(here, xy)
            if self._near_junction(geo, xy) or gone > 400:
                return gone
            here = xy
        return gone

    def _junction_stop(self, loc: Local, geo: AirportGeometry, stop_m: float) -> float:
        """Waiting for a stretch ahead to clear: short of the last junction before ``stop_m`` along its way (out of the
        crossing, not in the stretch), else at ``stop_m``."""
        follow = loc.follow
        if follow is None:
            return stop_m
        here, gone, best = geo.xy(loc.lat, loc.lon), 0.0, None
        for point in follow.points[follow.index:]:
            xy = geo.xy(*point)
            gone += math.dist(here, xy)
            if gone > stop_m + 1:
                break
            if self._near_junction(geo, xy):
                best = gone
            here = xy
        return max(0.0, best - JUNCTION_SHORT_M) if best is not None else stop_m

    def _decide_traffic(self, now: float) -> None:
        """Between each two of LocalTC's own near each other on the ground, which one waits and where (in line behind,
        or short of the junction before a stretch the other is coming down): never both, never neither, and the same
        one while they're still in each other's way."""
        movers = {p.object_id: (p, m) for p in self.planes.values() if (m := self._mover(p)) is not None}
        out: dict[int, tuple[float, str, str]] = {}
        pairs: dict[tuple[int, int], int] = {}
        ids = sorted(movers)
        for k, a_id in enumerate(ids):
            pa, a = movers[a_id]
            for b_id in ids[k + 1:]:
                pb, b = movers[b_id]
                if abs(a.lat - b.lat) > 0.012 or abs(a.lon - b.lon) > 0.017 or pb.key in pa.local.past:
                    continue
                got = between(a, b, gap_m=self.s.gap_m)
                if got is None:
                    continue
                loser, kind, why, stop = got
                key = (a_id, b_id)
                prev = self._pair_loser.get(key)
                if prev is not None and prev != loser and kind == "gives_way":
                    # (Who waits stays as it was decided, where it was stopping: the two "further into" each moment
                    # would swap it back and forth)
                    loser, stop = prev, self._traffic_yield.get(prev, (0.0,))[0]
                pairs[key] = loser
                plane = pa if loser == a_id else pb
                other = pb if loser == a_id else pa
                ahead_m = stop
                if kind == "gives_way" and plane.local is not None and self._loc_geo(plane) is not None:
                    stop = self._junction_stop(plane.local, self._loc_geo(plane), stop)
                if why == "head_on" and plane.local is not None and ahead_m < HOLD_SHORT_M:
                    # (Holding short of the other's way where it can: off another way, or aside, only when it's on the
                    # other's way already. Ten "taking another way round" a minute at Madrid, and one across 14R.)
                    self._make_way(plane, other, now)
                if loser not in out or stop < out[loser][0]:
                    out[loser] = (stop, other.key, why)
        self._pair_loser = pairs
        self._traffic_yield = out

    def _make_way(self, plane: Plane, other: Plane, now: float) -> None:
        """Head on with another of LocalTC's on one taxiway, ``plane`` the one to wait: off the other's way at once,
        another way round, or else aside into the nearest taxiway off it ahead, until the other's by. Stopping
        short of the other wasn't enough: it kept coming, the stretch was one way wide (Madrid, nose to nose at 41 m)."""
        loc = plane.local
        if loc.aside or loc.resolve_step or loc.follow is None or loc.pull_in \
                or loc.stage not in ("taxi", "") or now - loc.made_way_t < MAKE_WAY_AGAIN_S:
            return
        loc.made_way_t = now
        before = loc.resolve_from
        loc.resolve_from = other.key
        if self._go_round(plane, loc, now, most_m=DETOUR_MOST_M):
            # (Not any way there is: 150 m from its gate, Calgary's Dash 8 was sent three kilometres round, down to the
            # runway's end and back, into the pilot coming the other way. Waiting for the other to go by is a minute.)
            loc.resolving = "reroute"
            return
        if (way := self._aside_way(plane, loc)) is not None:
            loc.follow = way
            loc.aside = other.key
            self._did(f"{plane.callsign or 'An aircraft'} pulling aside to let {other.callsign or 'another'} by")
            return
        loc.resolve_from = before

    def _aside_way(self, plane: Plane, loc: Local) -> Follower | None:
        """Along its way to the last junction before the other with a taxiway off the other's way, and into that."""
        geo = self._loc_geo(plane)
        if geo is None:
            return None
        graph = self._graph(geo.icao, self._span(plane))
        avoid, at = self._other_way(loc)
        if graph is None or at is None:
            return None
        clear = (self._span(plane) + 36.0) / 2 + 10
        reach = haversine_nm(loc.lat, loc.lon, *at) * M_PER_NM / 2 - clear  # (they meet half way at the most)
        ahead = loc.follow.points[loc.follow.index:]
        mine = list(loc.follow.points)
        path, gone, here, best = [], 0.0, (loc.lat, loc.lon), None
        for point in ahead:
            gone += haversine_nm(*here, *point) * M_PER_NM
            if gone > reach:
                break
            path.append(point)
            here = point
            if gone >= 15 and (branch := self._branch_off(graph, geo, point, avoid, clear, mine)):
                best = path + branch
        if best is None:
            return None
        return Follower([(loc.lat, loc.lon)] + best, gs_kt=loc.follow.gs_kt, exit_index=-1, spot=None, index=1,
                        last_hdg=loc.hdg, wheelbase_m=loc.follow.wheelbase_m)

    def _aside_over(self, plane: Plane, loc: Local, now: float) -> None:
        """Waiting aside: once the other's by (or gone), on along its own way again."""
        other = self.planes.get(loc.aside)
        there = other.local if other is not None else None
        if there is not None and haversine_nm(loc.lat, loc.lon, there.lat, there.lon) * M_PER_NM < STANDOFF_M \
                and not self._passed(loc, there):
            return
        loc.aside = ""
        old_spot = plane.spot[1] if plane.spot is not None and plane.mode == "landing" else None
        if old_spot is not None and loc.follow is not None:
            loc.follow.spot = old_spot  # (an arrival: on to its stand)
        self._replan(plane, loc, now)
        loc.resolve_from = ""

    @staticmethod
    def _passed(loc: Local, there: Local) -> bool:
        """The other's gone by: behind it, heading away."""
        bearing = bearing_deg(loc.lat, loc.lon, there.lat, there.lon)
        away = abs((there.hdg - bearing + 540) % 360 - 180) < 90
        return away and haversine_nm(loc.lat, loc.lon, there.lat, there.lon) * M_PER_NM > 60

    def _decide_ground(self, now: float) -> None:
        """Who gives way between the user and each of LocalTC's near them this second: ATC's word (it tells the
        pilot), or the same rules here with no ATC."""
        self._off_users_new_route(now)
        movers = self._movers(now)
        own = self.own
        if not movers or own is None:
            self._decisions = {}
            if self.atc.ground_priority is not None:
                self.atc.ground_priority([], now)
            return
        if self.atc.ground_priority is not None:
            self._decisions = self.atc.ground_priority(movers, now)
            return
        got = self.atc.user_taxi()
        path = tuple(got[1][1:]) if got is not None and len(got[1]) >= 2 else ()
        pilot = Pilot(own.lat, own.lon, own.hdg_true, own.gs_kt, path, span_m=self.atc.user_span() or 36.0)
        self._decisions = self._arbiter.update(pilot, movers, now)

    def _off_users_new_route(self, now: float) -> None:
        """Ground has just given the user a taxi route: anything of LocalTC's that would come down a stretch of it the other
        way, with the user on it by then, gets another way now, while there's still one, as a controller sees to it
        before giving the clearance."""
        got = self.atc.user_taxi()
        key = (got[0], tuple(got[1][-3:])) if got is not None and len(got[1]) >= 2 else None
        if key == self._users_route_seen:
            return
        self._users_route_seen = key
        geo = self._geo(got[0]) if key is not None else None
        if geo is None:
            return
        users = _spaced([geo.xy(*p[:2]) for p in got[1]])
        for plane in list(self.planes.values()):
            loc = plane.local
            if self._mover(plane) is None or loc.follow is None or loc.stage not in ("taxi", "") or loc.aside or loc.pull_in \
                    or loc.resolve_step or loc.runway is None or loc.runway[0] != geo.icao:
                continue
            ahead = [geo.xy(loc.lat, loc.lon)] + [geo.xy(*p[:2]) for p in loc.follow.points[loc.follow.index:]]
            if not _runs_against(_spaced(ahead), users):
                continue
            before, loc.resolve_from = loc.resolve_from, "user"
            graph = self._graph(geo.icao, self._span(plane))
            start = graph.nearest_node(loc.lat, loc.lon) if graph is not None else None
            route = None
            if start is not None:
                with self._round_users_route(geo, graph):
                    if loc.follow.spot is not None:
                        route = graph.route(start, {("parking", loc.follow.spot)}, heading=loc.hdg)
                    elif plane.runway and (end := geo.end(plane.runway[1])) is not None:
                        route = graph.departure_route(loc.lat, loc.lon, end, heading=loc.hdg)
            loc.resolve_from = before
            if route is None or self._new_crossing(geo, loc.follow, route) \
                    or route.length_m > self._left_m(loc) + 2 * DETOUR_MOST_M:
                continue
            points = self._new_way(loc, graph, geo, route)
            if len(points) < 2 or self._reverses(loc, points) \
                    or _runs_against(_spaced([geo.xy(*p) for p in points]), users):
                continue
            old = loc.follow
            loc.follow = Follower(points, gs_kt=old.gs_kt, exit_index=0, spot=old.spot, index=1, last_hdg=loc.hdg,
                                  wheelbase_m=old.wheelbase_m, nose_m=old.nose_m)
            self._did(f"{plane.callsign or 'An aircraft'} sent another way: your route comes down its own")

    def _yields_kt(self, plane: Plane, loc: Local, now: float) -> float | None:
        """The most it may be doing, ATC having it wait for the user (stopping short of them, or in line behind), or
        another of LocalTC's going first: None when it goes on. Told to find another way round the user, it does so at
        once, and goes on along that."""
        other = self._traffic_yield.get(plane.object_id) if plane.object_id is not None else None
        if loc.aside and other is not None and other[1] == loc.aside:
            other = None  # pulling aside off the other's way: it goes on into it (stopped, it stood on the stretch)
        theirs = stop_speed_kt(other[0], QUEUE_DECEL_MS2) if other is not None else None
        d = self._decisions.get(plane.object_id) if plane.object_id is not None else None
        if d is None or d.kind not in ("traffic_gives_way", "traffic_follows"):
            loc.yielded_t = None
            if d is None and loc.resolving == "reroute" and loc.resolve_step == 0:
                loc.resolving = ""  # (out of the user's way)
            loc.waiting_for = other[1] if other is not None and (theirs or 0.0) < 2 else ""
            return theirs
        loc.waiting_for = "user"
        if loc.yielded_t is None:
            loc.yielded_t = now
        # The time it waits for the user isn't its taxi's: it has a while yet once they've gone (it was taken away
        # the moment the user took off from in front of it, its 20 minutes up)
        loc.started = max(loc.started, now - TAXI_TTL_S + YIELD_TTL_LEFT_S)
        if d.replan and self.own is not None and self._round_user(plane, loc, self.own, now, force=True):
            return theirs  # another way round, clear of them: on along it (decided again next second)
        geo = self._loc_geo(plane)
        stop = d.stop_m if d.stop_m is None or geo is None or d.reason == "line" else self._junction_stop(loc, geo, d.stop_m)
        mine = stop_speed_kt(stop, QUEUE_DECEL_MS2)
        return min(x for x in (mine, theirs) if x is not None) if mine is not None or theirs is not None else None

    @staticmethod
    def _left_m(loc: Local) -> float:
        """How far it still has to taxi."""
        if loc.follow is None or loc.aside or loc.pull_in:
            return math.inf
        points = [(loc.lat, loc.lon), *loc.follow.points[loc.follow.index:]]
        return sum(haversine_nm(*a[:2], *b[:2]) for a, b in zip(points, points[1:])) * M_PER_NM

    def _hold_call(self, plane: Plane, icao: str, now: float) -> list[Any]:
        """Ground holding it for the user crossing ahead of it, on the frequency ("hold position, traffic crossing
        ahead"): once each time it's held."""
        d = self._decisions.get(plane.object_id) if plane.object_id is not None else None
        if d is None or d.kind != "traffic_gives_way" or d.reason != "crossing":
            plane.said.discard("give_way")
            plane.call_due.pop("give_way", None)
            return []
        if not icao or "give_way" in plane.said or not self._calls_on(plane):
            return []
        return self._try_call(plane, "give_way", icao, "", now)

    def _guard_kt(self, plane: Plane, loc: Local) -> float | None:
        """Whatever else it's told: never closer to the user ahead of it than its half span and theirs and a margin,
        braked down to stop there. Kennedy: one drove on through the user's aircraft once its wait ran out."""
        own = self.own
        if own is None or not own.on_ground:
            return None
        d = haversine_nm(loc.lat, loc.lon, own.lat, own.lon) * M_PER_NM
        need = (self._span(plane) + (self.atc.user_span() or 36.0)) / 2 + GUARD_MARGIN_M
        speed = loc.follow.gs_kt if loc.follow is not None else 0.0
        if d > need + self._braking_m(speed) + GUARD_LOOK_M:
            return None
        off = abs((bearing_deg(loc.lat, loc.lon, own.lat, own.lon) - loc.hdg + 540) % 360 - 180)
        if off > GUARD_BEHIND_DEG and speed >= 0:
            return None  # behind it, taxiing up to its tail: it goes on, away from them (Hong Kong: an A321 the user
            # was told to follow stopped dead in the turn in front of them as they closed up)
        if off > GUARD_CONE_DEG and d > need * 0.6:
            return None  # beside or behind it (its wing tip clear, well short of its body): not in its way
        return math.sqrt(2 * QUEUE_DECEL_MS2 * max(d - need, 0.0)) / 0.5144

    def _obstacles(self, plane: Plane) -> list[tuple[float, float, float, float, float, str]]:
        """Every other aircraft on the ground near it: (lat, lon, span, heading, speed, who) — LocalTC's own (moving,
        or on their stands) and the sim's."""
        loc = plane.local
        out = []
        for other in self.planes.values():
            if other is plane or other.object_id is None or other.key in loc.past:
                continue
            there = other.local
            if there is not None and there.on_ground:
                gs = there.follow.gs_kt if there.follow is not None and there.stage in ("taxi", "") else abs(there.gs_kt)
                lat, lon, hdg = there.lat, there.lon, there.hdg
            elif other.spot is not None:
                (lat, lon), hdg, gs = self._spot_latlon(other.spot), 0.0, 0.0
            elif other.sent is not None and other.mode in ("parked", "give_way", "hold"):
                lat, lon, hdg, gs = other.sent[0], other.sent[1], other.sent[3], 0.0
            else:
                continue
            if abs(lat - loc.lat) < 0.003 and abs(lon - loc.lon) < 0.004:
                out.append((lat, lon, self._span(other), hdg, gs, other.key))
        for lat, lon, hdg, gs, oid in self._native_ground:
            if abs(lat - loc.lat) < 0.003 and abs(lon - loc.lon) < 0.004:
                out.append((lat, lon, 36.0, hdg, gs, f"sim:{oid}"))
        return out

    def _safety_kt(self, plane: Plane, loc: Local) -> float | None:
        """The last safety net: never into any other aircraft on its way, LocalTC's or the sim's (its wing tips and
        theirs a margin apart, a second ahead as both move); braked down to stop short. None: nothing in its way."""
        if loc.follow is None:
            return None
        mine = self._span(plane)
        speed = loc.follow.gs_kt
        best, who = None, ""
        for lat, lon, span, hdg, gs, key in self._obstacles(plane):
            d = haversine_nm(loc.lat, loc.lon, lat, lon) * M_PER_NM
            need = (mine + span) / 2 * SAFETY_SHARE + SAFETY_MARGIN_M
            if d > need + self._braking_m(speed) + SAFETY_LOOK_M:
                continue
            off = abs((bearing_deg(loc.lat, loc.lon, lat, lon) - loc.hdg + 540) % 360 - 180)
            if off > 90 and d > need * 0.5:
                continue  # behind it
            if not self._route_passes(loc, lat, lon, ahead_m=d + need, within_m=need) and d > need:
                continue  # beside its way, not on it
            a1 = advance(loc.lat, loc.lon, loc.hdg, speed, 0.0, SAFETY_LOOK_S)
            b1 = advance(lat, lon, hdg, gs, 0.0, SAFETY_LOOK_S)
            d1 = haversine_nm(a1[0], a1[1], b1[0], b1[1]) * M_PER_NM
            limit = 0.0 if min(d, d1) <= need else math.sqrt(2 * QUEUE_DECEL_MS2 * (d - need)) / 0.5144
            if best is None or limit < best:
                best, who = limit, key
        if best is not None and best < 2:
            loc.waiting_for = loc.waiting_for or who
        return best

    @staticmethod
    def _braking_m(speed_kt: float) -> float:
        """How far it takes to stop from that speed, braking as it does in a line."""
        return (speed_kt * 0.5144) ** 2 / (2 * QUEUE_DECEL_MS2)

    def _push_blocked(self, plane: Plane, loc: Local) -> bool:
        """Pushing back: the user behind it (its tail going their way), or ATC holding it for them."""
        d = self._decisions.get(plane.object_id) if plane.object_id is not None else None
        if d is not None and d.kind in ("traffic_gives_way", "traffic_follows") and (d.stop_m or 0.0) < 5:
            return True
        own = self.own
        if own is None or not own.on_ground or loc.push_to is None:
            return False
        dist = haversine_nm(loc.lat, loc.lon, own.lat, own.lon) * M_PER_NM
        need = (self._span(plane) + (self.atc.user_span() or 36.0)) / 2 + GUARD_MARGIN_M
        back = bearing_deg(loc.lat, loc.lon, *loc.push_to)
        off = abs((bearing_deg(loc.lat, loc.lon, own.lat, own.lon) - back + 540) % 360 - 180)
        return dist < need + 15 and off < GUARD_CONE_DEG

    def _out_of_view(self, lat: float, lon: float) -> bool:
        """Where the user can't see it go: far off, or well behind them."""
        own = self.own
        if own is None or not own.on_ground:
            return True
        d = haversine_nm(lat, lon, own.lat, own.lon) * M_PER_NM
        off = abs((bearing_deg(own.lat, own.lon, lat, lon) - own.hdg_true + 540) % 360 - 180)
        return d > IN_VIEW_M or (off > BEHIND_DEG and d > 150.0)

    def _waited_out(self, plane: Plane, loc: Local, now: float) -> bool:
        """Waited for the user a very long while (they've stopped on its way for good): taken away, but only where
        they can't see it go. In sight it waits on; never driven through them."""
        if loc.yielded_t is None or now - loc.yielded_t < YIELD_LONGEST_S or not self._out_of_view(loc.lat, loc.lon):
            return False
        self._did(f"{plane.callsign or 'An aircraft'} waited for you a long while: taken away out of sight")
        return True

    def _user_first_at(self, geo: AirportGeometry, end, plane: Plane, now: float) -> bool:
        """The user waiting at a holding point of this runway too: it goes after them (tower's sequence, the user in
        the line: ``engine.departures_ahead`` counts the same way), for ``USER_FIRST_MAX_S`` at most (the user not ready, a long while)."""
        own = self.own
        want = self.atc.user_departure()
        key = (geo.icao, end.ident)
        if own is None or not own.on_ground or want is None or want != key or geo.runway_at(own.lat, own.lon, 5.0) is not None:
            self._user_holding.pop(key, None)
            return False
        xy = geo.xy(own.lat, own.lon)
        if end.runway.distance_to(xy) > USER_AT_HOLD_M or own.gs_kt > 5:
            if own.gs_kt > 5:
                self._user_holding.pop(key, None)
            return False
        since = self._user_holding.setdefault(key, now)
        return now - since < USER_FIRST_MAX_S

    def _round_user(self, plane: Plane, loc: Local, own: OwnshipState, now: float, force: bool = False) -> bool:
        """Stood ``REROUTE_AFTER_S`` waiting for the user standing on its way: another way to its stand (or runway) that
        keeps clear of the user, taken if there is one. Las Vegas: a Korean 777 taxiing in stood nose to nose with the
        user just pushed back, 200 m apart, for three minutes, each waiting for the other. True when it's going round."""
        # (The user moving too, along their own route towards it: it goes round as well. An arrival stood nose to nose
        # with the user taxiing out at Madrid, and the user went another way round it.)
        # ``force``: ATC's decision, at once (head on) or every half minute (the user standing on its way).
        if loc.follow is None or loc.stage in ("hold_short", "start", "push"):
            return False
        if not force and (loc.user_wait_t is None or now - loc.user_wait_t < REROUTE_AFTER_S):
            return False
        if not force and loc.rerouted_t is not None and now - loc.rerouted_t < REROUTE_AFTER_S:
            return False
        loc.rerouted_t = now  # (tried once a while, found or not)
        icao = plane.spot[0] if loc.follow.spot is not None and plane.spot else plane.runway[0] if plane.runway else None
        geo, graph = (self._geo(icao), self._graph(icao, self._span(plane))) if icao else (None, None)
        if geo is None or graph is None:
            return False
        start = graph.nearest_node(loc.lat, loc.lon)
        if start is None:
            return False
        users = self.atc.user_taxi()
        keep_clear = [geo.xy(own.lat, own.lon)]
        if users is not None and users[0] == geo.icao:
            keep_clear += [geo.xy(lat, lon) for lat, lon in users[1][:40]]  # (the way the user's coming)
        with graph.avoiding(keep_clear, USER_SPAN_M * 1.5):
            if loc.follow.spot is not None:
                route = graph.route(start, {("parking", loc.follow.spot)}, heading=loc.hdg)
            else:
                end = geo.end(plane.runway[1]) if plane.runway else None
                route = graph.departure_route(loc.lat, loc.lon, end, heading=loc.hdg) if end is not None else None
        if route is None or self._new_crossing(geo, loc.follow, route):
            loc.no_way_round = True
            return False
        points = self._new_way(loc, graph, geo, route)
        if len(points) < 2:
            loc.no_way_round = True
            return False
        old = loc.follow
        if self._reverses(loc, points):
            # Never round them by turning back the way it came, ATC's word or not: Paris's DHL, behind the user stopped on
            # Z3, turned round and drove off the other way; at Los Angeles an A330 told to go round turned on the spot,
            # its wing swinging over the user 14 m away ("send them on other ways on real taxiways, not a U-turn"). The
            # next way out instead: aside, into a stand, pushed back.
            loc.no_way_round = True
            return False
        loc.follow = Follower(points, gs_kt=old.gs_kt, exit_index=0, spot=old.spot, index=1, last_hdg=loc.hdg,
                              wheelbase_m=old.wheelbase_m, nose_m=old.nose_m)  # (rolling on: it stopped dead from 25 kt)
        if self._route_passes(loc, own.lat, own.lon):
            loc.follow = old  # no way round that misses the user: it waits on
            loc.no_way_round = True
            return False
        loc.user_wait_t, loc.no_way_round = None, False
        loc.resolving = "reroute"  # (on along it at once: held where it stood, Calgary's stood on the user's taxiway a minute)
        self._did(f"{plane.callsign or 'An aircraft'} taxiing round you, another way")
        return True

    @staticmethod
    def _turns_back(loc: Local, points: list[tuple[float, float]]) -> bool:
        """A route that starts by turning round: its first stretch of any length more than 110° off the nose."""
        here = points[0]
        for point in points[1:]:
            if haversine_nm(*here, *point) * M_PER_NM >= 15:
                return abs((bearing_deg(*here, *point) - loc.hdg + 540) % 360 - 180) > 110
        return False

    @classmethod
    def _reverses(cls, loc: Local, points: list[tuple[float, float]], within_m: float = REVERSE_LOOK_M) -> bool:
        """A route that turns round on the taxiway: starting back the way the nose isn't, or doubling back on itself at
        a junction ahead, within ``within_m``. An airliner turns off at a junction; it doesn't turn round on a taxiway."""
        if cls._turns_back(loc, points):
            return True
        last, here, gone = None, points[0], 0.0
        for point in points[1:]:
            seg = haversine_nm(*here, *point) * M_PER_NM
            if seg < 8:
                continue
            way = bearing_deg(*here, *point)
            if last is not None and abs((way - last + 540) % 360 - 180) > REVERSE_DEG:
                return True
            last, here, gone = way, point, gone + seg
            if gone > within_m:
                break
        return False

    @staticmethod
    def _route_passes(loc: Local, lat: float, lon: float, ahead_m: float = 150.0, within_m: float = 0.0) -> bool:
        """The next ``ahead_m`` of its route comes within ``within_m`` (``USER_SPAN_M``) of ``lat, lon``."""
        within_m = within_m or USER_SPAN_M
        follow = loc.follow
        if follow is None:
            return False
        here, gone = (loc.lat, loc.lon), 0.0
        for point in follow.points[follow.index:]:
            seg = haversine_nm(*here, *point) * M_PER_NM
            steps = max(1, int(seg // 10))
            for k in range(steps + 1):
                f = k / steps
                p = (here[0] + (point[0] - here[0]) * f, here[1] + (point[1] - here[1]) * f)
                if haversine_nm(*p, lat, lon) * M_PER_NM < within_m:
                    return True
            gone += seg
            if gone > ahead_m:
                return False
            here = point
        return False

    def _users_runway_at(self, geo: AirportGeometry, lat: float, lon: float, now: float) -> bool:
        """``lat, lon`` is on the runway the user has (cleared onto it, on it, landing on it), or had just now."""
        user = self._user_runway
        if user is None or now - self._user_runway_t > HELD_RELEASE_S or user[0] != geo.icao:
            return False
        end = geo.end(user[1])
        return end is not None and end.runway.contains(geo.xy(lat, lon), 30.0)

    def _calls_on(self, plane: Plane) -> bool:
        return bool(self.s.atc_control and plane.callsign)

    def _bound_for(self, callsign: str, icao: str, known: str = "") -> str:
        """Where a departure from ``icao`` is going, as its clearance says it; "" when nobody really knows. The route
        database has a flight number's one route: Qatari 110's is Doha to Dubai, and Heathrow cleared it to Dubai."""
        route = self.routes(callsign)
        if route is not None and route.origin == icao and route.destination:
            return route.destination_name or route.destination
        if known and known != icao:
            return known
        if route is not None and route.origin and route.destination and route.origin != icao:
            return route.origin  # (its other end, or where the airline flies from: it's on its way home)
        return ""

    def _told(self, plane: Plane, now: float) -> bool:
        """Its clearance has been heard: the controller's words to it are said, the voices caught up with them."""
        end = self.atc.words_end(plane.callsign) if plane.callsign else 0.0
        return not end or now >= end + self.atc.voices_behind() + 1.0

    @staticmethod
    def _heard_by(said: list[Any]) -> float:
        """When the controller's words in a call just made have been said (the pilot's request first, then them): the
        aircraft moves after that, not as the request goes out. 0 when nothing was said."""
        atc = [e for e in said if getattr(e, "speaker", "") == "atc"]
        if not atc:
            return 0.0
        words = len(str(getattr(atc[0], "spoken", "") or getattr(atc[0], "text", "")).split())
        return float(atc[0].t) + words / 2.6 + 1.0

    def _crossing_ahead(self, geo: AirportGeometry, plane: Plane, ahead: tuple[float, float]) -> str:
        """The runway just ahead on its way out that isn't its own (to cross it), as said ("09"), or "" for none."""
        return self._crossing_along(geo, plane, ahead)[0]

    def _crossing_along(self, geo: AirportGeometry, plane: Plane, ahead: tuple[float, float]) -> tuple[str, float]:
        """The next runway on its way out that isn't its own, as said ("09"), and how far along its route it is (m);
        ("", inf) for none in ``CROSS_LOOK_M``. Along its taxi route, not straight ahead of its nose: turning onto the
        crossing it was seen only at the runway's edge, and "cross runway 04R" came as it was on it ("way too late,
        already did it")."""
        loc = plane.local
        here = geo.runway_at(loc.lat, loc.lon, 10.0)
        points = [(loc.lat, loc.lon)]
        if loc.follow is not None and not loc.aside and not loc.pull_in:
            points += [pt[:2] for pt in loc.follow.points[loc.follow.index:]]
        else:
            points.append(ahead)
        gone = 0.0
        for a, b in zip(points, points[1:]):
            leg = haversine_nm(*a, *b) * M_PER_NM
            steps = max(1, int(leg // 10.0))
            for k in range(1, steps + 1):
                lat, lon = a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps
                at = gone + leg * k / steps
                if at > CROSS_LOOK_M:
                    return "", math.inf
                runway = geo.runway_at(lat, lon, 10.0)
                if runway is None or runway is here:
                    continue
                idents = [e.ident for e in runway.ends]
                if loc.runway and loc.runway[1] in idents:
                    return "", math.inf  # its own: the line-up's, not a crossing
                return min(idents), at
            gone += leg
        return "", math.inf

    def _call_waits(self, plane: Plane, kind: str, now: float) -> bool:
        """The move waits for its call: one tried and not said yet (the frequency busy), still inside its window."""
        if not self.s.atc_control or not plane.callsign or kind in plane.said:
            return False
        icao = plane.spot[0] if plane.spot else plane.local.runway[0] if plane.local and plane.local.runway else ""
        if not self.atc.hears("taxi_out" if kind == "cross" else kind, icao):
            return False  # nobody's listening to that frequency: it goes
        return now - plane.call_due.get(kind, now) <= CALL_WINDOW_S

    def _try_call(self, plane: Plane, kind: str, icao: str, runway: str, now: float, **extra: Any) -> list[Any]:
        """A controller's call to one LocalTC moves on the ground, once, when the frequency's free (spaced at an
        airport); not said if it never is."""
        if not self.s.atc_control or not plane.callsign or kind in plane.said:
            return []
        if now - plane.call_due.setdefault(kind, now) > CALL_WINDOW_S:
            plane.said.add(kind)  # its moment went by: nobody heard it, as on a real frequency
            return []
        if now - self._calls_t.get(icao, -1e9) < CALLS_GAP_S:
            return []
        out = self.atc.call(callsign=plane.callsign, kind=kind, icao=icao, runway=runway, **extra)
        if out:
            plane.said.add(kind)
            self._calls_t[icao] = now
        return out

    def _graph(self, icao: str, span_m: float = 0.0) -> TaxiGraph | None:
        """The airport's taxiways for an aircraft of that span (taxiways too narrow for its wings kept to where there's
        no other way: ``TaxiGraph``'s wingspan); 0: any."""
        geo = self._geo(icao)
        if geo is None:
            return None
        closed, pieces = self.atc.closed(icao)
        size = next((b for b in SPAN_BUCKETS if span_m <= b), SPAN_BUCKETS[-1]) if span_m > 0 else 0.0
        key = f"{icao}:{size:g}" if size else icao
        if key not in self._graphs or self._graphs[key][0] != (closed, pieces):
            # Around the taxiways the airport's ATIS has closed, as ATC routes the user
            self._graphs[key] = ((closed, pieces), TaxiGraph(geo, closed=closed, closed_paths=pieces, wingspan_m=size,
                                                                    runway_penalty=TRAFFIC_RUNWAY_PENALTY,
                                                                    turn_cost_m=TRAFFIC_TURN_COST_M))
        return self._graphs[key][1]

    def _taken(self, icao: str, filler: bool = True) -> list[tuple[float, float]]:
        """Where aircraft stand at ``icao``: LocalTC's on their stands (``filler`` False: not the ones it parked to
        fill the gates), the live ones standing, the user's gate."""
        out = [self._spot_latlon(p.spot) for p in self.planes.values() if p.spot is not None and p.spot[0] == icao
               and (filler or not p.key.startswith("parked:"))]
        out += [self._spot_latlon((icao, p.jetway_stand)) for p in self.planes.values() if p.jetway_stand is not None
                and p.local is not None and p.local.runway and p.local.runway[0] == icao]
        out += [(f.lat, f.lon) for f in self.flights.values() if f.on_ground and f.gs_kt < 3]
        out += list(self.atc.reserved()) + list(self.native_spots)
        if self.own is not None and self.own.on_ground:
            out.append((self.own.lat, self.own.lon))
        if self._own_stand is not None:
            out.append(self._own_stand)
        return out

    def _airline_near(self, airline: str, icao: str) -> list[tuple[float, float]]:
        """Where the airline's own aircraft stand at ``icao`` (its terminal)."""
        if not airline:
            return []
        out = [self._spot_latlon(p.spot) for p in self.planes.values()
               if p.spot is not None and p.spot[0] == icao and (p.callsign or "").startswith(airline)]
        out += [(f.lat, f.lon) for f in self.flights.values() if f.on_ground and f.gs_kt < 3 and f.airline == airline]
        return out

    def _nose(self, plane: Plane) -> float:
        """How far its nose is ahead of where it's placed by (its middle), from its wingspan (about as long as it's wide)."""
        return max(4.0, min(38.0, 0.5 * self._span(plane)))

    def _wheelbase(self, plane: Plane) -> float:
        """Nose wheel to main gear, from its wingspan (about two fifths of it), for its steering on the ground."""
        f = plane.flight
        kind = (f.type or self.types(f.hex)) if f is not None else ""
        if not kind and (model := parse_model(plane.title, plane.livery)) is not None:
            kind = model.type
        span = wingspan_m(kind) if kind else 0.0
        return max(8.0, min(32.0, 0.4 * span)) if span > 0 else WHEELBASE_M

    @contextlib.contextmanager
    def _round_users_route(self, geo: AirportGeometry | None, graph):
        """Routes planned meanwhile go round the user's cleared taxi route still ahead of them where there's another
        way (crossing it is fine: that's a crossing, not two aircraft nose to nose on one taxiway)."""
        got = self.atc.user_taxi() if geo is not None and graph is not None else None
        if got is None or got[0] != geo.icao or len(got[1]) < 2:
            if geo is None or graph is None:
                yield graph
                return
            with graph.flowing(self._ways(geo)):
                yield graph
            return
        xy = [geo.xy(lat, lon) for lat, lon in got[1]]
        points = [xy[0]]
        for a, b in zip(xy, xy[1:]):
            n = max(1, int(math.dist(a, b) // USER_PATH_STEP_M))
            points += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(1, n + 1)]
        with graph.avoiding(points, USER_PATH_M, penalty_m=USER_PATH_PENALTY_M), graph.flowing(self._ways(geo)):
            yield graph

    def _ways(self, geo: AirportGeometry) -> list[list[tuple[float, float]]]:
        """Where LocalTC's are taxiing at an airport, each from where it is to its end (the new ones go with them)."""
        out = []
        for plane in self.planes.values():
            loc = plane.local
            if loc is None or not loc.on_ground or loc.follow is None or loc.runway is None or loc.runway[0] != geo.icao \
                    or loc.stage in ("hold_short", "line_up"):
                continue
            points = loc.follow.points[max(0, loc.follow.index - 1):]
            if len(points) >= 2:
                out.append([geo.xy(p[0], p[1]) for p in points])
        return out

    def _way_in(self, plane: Plane, geo: AirportGeometry, loc: Local) -> Follower | None:
        """Rolled out with no word from the real one: the way off the runway and in to a free stand its wings fit."""
        graph = self._graph(geo.icao, self._span(plane))
        f = plane.flight
        span = wingspan_m(f.type or self.types(f.hex)) if f is not None else 0.0
        airline = f.airline if f is not None else ""
        spot = plane.jetway_stand if plane.jetway or plane.twin_kind == "in" else None
        if spot is None:  # (else the stand the sim's ATC parked its copy on: its jetway's)
            spot = free_stand(geo, self._taken(geo.icao), span, self._airline_near(airline, geo.icao),
                              seed=f"{plane.callsign}{geo.icao}", ga=_ga_flight(airline, self._kind(plane)),
                              gate_like=self._gate_like(geo.icao), snug=self._kind(plane).upper() in NO_JETWAY_TYPES)
        if graph is None or spot is None:
            return None
        with self._round_users_route(geo, graph):
            got = taxi_in_path(geo, graph, loc.lat, loc.lon, loc.hdg, spot)
        if got is None:
            return None
        points, exit_index = got
        self._did(f"{plane.callsign or 'An arrival'} taxied in to {geo.airport.parking[spot].name.title()} by LocalTC")
        plane.spot = (geo.icao, spot)  # kept for it: nobody else is put there meanwhile
        if plane.sim_at is not None and spot == plane.jetway_stand and haversine_nm(
                points[-1][0], points[-1][1], plane.sim_at[0], plane.sim_at[1]) * M_PER_NM < SIM_PARK_OFF_M:
            points[-1] = plane.sim_at[:2]  # (where the sim's ATC parked its copy: ``_end_where_sim_parks``)
        # On to the exit from the first: the first is where it was a moment ago, and it's rolled on since. Going back for it swung
        # the nose round and drove it sideways across the grass at 110 knots, on every arrival that was taken over.
        return Follower(points, gs_kt=loc.gs_kt, exit_index=exit_index, spot=spot, index=1, last_hdg=loc.hdg,
                        wheelbase_m=self._wheelbase(plane))

    def _taxi_in(self, plane: Plane, loc: Local, now: float) -> list[Any]:
        """A second along the way in; on the stand, parked there (and staying, as an arrival does)."""
        if now - loc.started > TAXI_TTL_S and self._out_of_view(loc.lat, loc.lon):
            return self._remove(plane)
        if loc.aside and loc.follow.done:
            # Pulled aside for another of LocalTC's coming the other way: waits there, then on to its stand
            self._aside_over(plane, loc, now)
            if loc.aside:
                loc.gs_kt = 0.0
                return [self._send(plane, AiTrack(object_id=plane.object_id, lat=loc.lat, lon=loc.lon, alt_ft=loc.alt_ft,
                                                  hdg=loc.hdg, gs_kt=0.0, on_ground=True, blend_s=1.5), now)] \
                    + self._lights(plane, on_ground=True, gs=0.0, agl=0.0, lat=loc.lat, lon=loc.lon)
        follow = loc.follow
        if loc.runway is not None and follow.index > follow.exit_index:
            out_call = self._try_call(plane, "taxi_in", loc.runway[0], "", now, lat=loc.lat, lon=loc.lon,
                                      stand=plane.spot[1] if plane.spot and plane.spot[0] == loc.runway[0] else None)
        elif loc.runway is not None and loc.gs_kt < VACATE_KT:
            # Slowing on the runway: tower's "contact ground", as the pilot's own arrival gets it
            off = follow.points[min(follow.exit_index + 1, len(follow.points) - 1)]  # its first point clear of the runway
            out_call = self._try_call(plane, "vacate", loc.runway[0], loc.runway[1], now, lat=off[0], lon=off[1])
        else:
            out_call = []
        limits: list[float] = []
        geo = self._geo(loc.runway[0]) if loc.runway is not None else None
        if follow.index > follow.exit_index:
            # Off its runway: ATC's word on the user (it stops short of them, or follows them in; another way round
            # found at once where they're head on). At San Juan a JetBlue stood nose to nose with the user just pushed.
            if (yields := self._yields_kt(plane, loc, now)) is not None:
                limits.append(yields)
            out_call = out_call + self._hold_call(plane, geo.icao if geo is not None else "", now)
            if (guard := self._guard_kt(plane, loc)) is not None:
                limits.append(guard)
            if (safe := self._safety_kt(plane, loc)) is not None:
                limits.append(safe)
            if self._waited_out(plane, loc, now):
                return self._remove(plane)
        if geo is not None and follow.index > follow.exit_index:
            # Off its own runway, its way in crossing the one the user has (cleared for takeoff, lined up, landing):
            # held short of it. United's taxi in crossed O'Hare's 27L in front of a departure cleared for takeoff.
            ahead = advance(loc.lat, loc.lon, loc.hdg, 40.0 / 0.5144, 0.0, 1.0)
            if self._users_runway_at(geo, *ahead[:2], now) and not self._users_runway_at(geo, loc.lat, loc.lon, now):
                limits.append(0.0)
            elif self._runway_in_use_at(geo, *ahead[:2], plane):
                limits.append(0.0)  # nor across one in use: a departure rolling on it, an arrival about to land
        limit = min(limits) if limits else None
        loc.lat, loc.lon, loc.hdg, loc.gs_kt = follow.step(loc.lat, loc.lon, limit_kt=limit)
        loc.on_ground, loc.vs_fpm = True, 0.0
        loc.alt_ft = self._elev(loc.lat, loc.lon)
        if loc.spoilers and (loc.gs_kt <= SPOILERS_IN_KT or follow.index > follow.exit_index):
            # In as it slows, or off the runway at the latest: its way in starts at 60 knots, before the spoilers
            # came in at 45, and nothing took them in after (a JetBlue taxied to its gate with them up).
            loc.spoilers = False
        out_call = out_call + self._surfaces(plane, loc)
        if follow.done and not loc.aside:
            plane.mode, plane.local, plane.parked_t, plane.stood_t = "parked", None, now, 0.0
            plane.arrived, plane.jetway_stand = True, None
            return out_call + self._track(plane, now, blend_s=6.0)
        out = out_call + [self._send(plane, AiTrack(object_id=plane.object_id, lat=loc.lat, lon=loc.lon, alt_ft=loc.alt_ft,
                                                    hdg=loc.hdg, gs_kt=loc.gs_kt, turn_dps=follow.turn_dps, on_ground=True,
                                                    blend_s=1.5, steer_deg=follow.steer_deg), now)]
        return out + self._lights(plane, on_ground=True, gs=loc.gs_kt, agl=0.0, lat=loc.lat, lon=loc.lon)

    def _on_spot(self, plane: Plane) -> bool:
        """Standing on its stand: until the real one is moving and well off it (its pushback). The receivers' positions
        at a gate wander a few metres and a knot or two: it was put from the stand to the taxi line and back, over
        and over."""
        if plane.spot is None:
            return False
        f = plane.flight
        if f is None or f.gs_kt < 1:
            return True
        lat, lon = self._spot_latlon(plane.spot)
        if f.gs_kt < 2 or haversine_nm(f.lat, f.lon, lat, lon) * M_PER_NM < SPOT_LEAVE_M:
            return True
        plane.spot, plane.left_stand = None, True  # pushed back: off its stand for good
        return False

    def _overlaps(self, lat: float, lon: float, span_m: float = 36.0) -> bool:
        """One of ``span_m`` standing at ``lat, lon`` would be on top of another of LocalTC's: nearer than half their
        two wingspans (most of them: parked wing tips pass over each other) and never nearer than ``OVERLAP_MIN_M``.
        It was a flat 30 m, an A380 made on a 747's tail and two Cessnas kept a stand apart."""
        for p in self.planes.values():
            if p.spot is not None:
                a, b = self._spot_latlon(p.spot)
            elif p.sent is not None:
                a, b = p.sent[0], p.sent[1]
            else:
                continue
            need = max(OVERLAP_MIN_M, (span_m + self._span(p)) / 2 * OVERLAP_SHARE)
            if haversine_nm(lat, lon, a, b) * M_PER_NM < need:
                return True
        return False

    # --- the controllers' calls to the real flights ------------------------------------------------------------

    def _calls(self, plane: Plane, real: Flight, now: float) -> list[Any]:
        """What the controllers tell a real flight, just before it does it (it's shown ``LIVE_DELAY_S`` behind the
        real one, whose newest position already shows what it does next): delivery its clearance and ground its
        push at the gate, its taxi out; tower its line-up, takeoff and landing; ground its taxi in. Each once, and
        spaced at an airport (``CALLS_GAP_S``)."""
        shown = plane.flight
        if not plane.callsign or shown is None or not self.s.atc_control:
            return []
        icao = self._near_airport(shown.lat, shown.lon, 3.0 if shown.on_ground else FINAL_NM)
        geo = self._geo(icao) if icao else None
        if geo is None or now - self._calls_t.get(icao, -1e9) < CALLS_GAP_S:
            return []
        call = next((c for c in self._next_calls(plane, geo, shown, real, now) if c[0] not in plane.said), None)
        if call is None:
            return []
        kind, runway, extra = call
        out = self.atc.call(callsign=plane.callsign, kind=kind, icao=geo.icao, runway=runway, **extra)
        if out:  # not said (the frequency busy, the pilot owing a readback): tried again on the next tick
            plane.said.add(kind)
            self._calls_t[icao] = now
        return out

    def _landing_on(self, plane: Plane, geo: AirportGeometry, end, shown: Flight, now: float) -> str:
        """The runway tower clears a real flight on final to: one the airport's landing on. Over a parallel's final, or
        not yet where LocalTC takes it ("final runway 24R", with the ATIS landing on 24L and 23): its own one of them, if
        it's a parallel; "" none of them, nothing said."""
        given = self._atc_landing(plane, geo, shown.lat, shown.lon, now)
        if given is None or given == end.ident:
            return end.ident
        own = geo.end(given)
        return given if own is not None and abs(((own.heading_true - end.heading_true) + 540) % 360 - 180) < 10 else ""

    def _next_calls(self, plane: Plane, geo: AirportGeometry, shown: Flight, real: Flight,
                    now: float = 0.0) -> list[tuple[str, str, dict]]:
        """The calls that fit what the flight is doing now and about to do, in the order they're made."""
        out: list[tuple[str, str, dict]] = []
        route = self.routes(plane.callsign)
        departing = not plane.airborne_seen and (route is None or route.origin == geo.icao)
        if not shown.on_ground:
            if real.on_ground or shown.vs_fpm > 300:
                return out
            final = geo.final_approach(shown.lat, shown.lon, shown.track, max_distance_nm=FINAL_CALL_NM)
            if final is not None and (shown.alt_ft or 0) - geo.airport.elev_ft < 3000 \
                    and (ident := self._landing_on(plane, geo, final.end, shown, now)):
                out.append(("land", ident, {}))
            return out
        on_runway = geo.runway_at(real.lat, real.lon, 10.0) if real.on_ground else None
        if plane.airborne_seen:
            if shown.gs_kt < 40 and geo.runway_at(shown.lat, shown.lon, 10.0) is None:
                out.append(("taxi_in", "", {"lat": shown.lat, "lon": shown.lon}))
            return out
        if not departing:
            return out
        at_gate = shown.gs_kt < 1 and (plane.spot is not None or self._spot_for(shown) is not None)
        if at_gate and real.gs_kt < 1 and route is not None and route.destination:
            out.append(("clearance", "", {"destination": route.destination_name or route.destination}))
        if at_gate and real.gs_kt >= 1:
            out.append(("pushback", "", {}))
        if real.gs_kt >= 5 and on_runway is None and not (real.on_ground is False):
            out.append(("taxi_out", "", {"lat": real.lat, "lon": real.lon}))
        if on_runway is not None or not real.on_ground:
            end = (on_runway.end_for_heading(real.track, 60) if on_runway is not None else None)
            if end is not None and real.gs_kt < 30:
                out.append(("lineup", end.ident, {}))
            if end is not None or not real.on_ground:
                ident = end.ident if end is not None else ""
                if ident:
                    out.append(("takeoff", ident, {}))
        return out

    # --- bookkeeping -------------------------------------------------------------------------------------------

    def _request(self) -> int:
        self._next_request += 1
        return self._next_request

    def _add(self, plane: Plane) -> None:
        self.planes[plane.key] = plane
        self.by_request[plane.request_id] = plane

    def _dedupe(self) -> list[Any]:
        """Each aircraft shown once. The same flight (its callsign, or its registration) twice, as a stand-in at the
        gate and the real one in the receivers' sight, or under two transponder codes: the one flying is kept and the
        one on the ground taken away; both on the ground, the real one over a stand-in, else the one shown longest.
        Two on the same stand: likewise."""
        groups: dict[str, list[Plane]] = {}
        for plane in self.planes.values():
            ident = (plane.callsign or "").upper().replace(" ", "")
            if ident:
                groups.setdefault(ident, []).append(plane)
            reg = (plane.flight.registration if plane.flight is not None else "").upper().replace("-", "")
            if reg and reg != ident:
                groups.setdefault(f"reg:{reg}", []).append(plane)
            if plane.spot is not None and plane.mode in ("parked", "live"):
                groups.setdefault(f"spot:{plane.spot[0]}:{plane.spot[1]}", []).append(plane)
        out: list[Any] = []
        for planes in groups.values():
            planes = [p for p in planes if p.key in self.planes]
            if len(planes) < 2:
                continue
            keep = max(planes, key=_keep_first)
            for plane in planes:
                if plane is not keep and self._dupe_waits(plane, keep):
                    continue  # a stand-in parked in the user's sight: taken away once out of it
                if plane is not keep:
                    self._did(f"{plane.callsign or 'An aircraft'} shown twice: the one "
                              f"{'flying' if _flying(keep) else 'from the live data' if keep.live else 'there first'} kept")
                    out += self._remove(plane)
        return out

    def _dupe_waits(self, plane: Plane, keep: Plane) -> bool:
        """One of two of the same flight, standing parked where the user would see it vanish and not on the other's
        place: it stays till it's out of their sight (two of one flight for a while is less odd than one vanishing)."""
        if plane.mode != "parked" or (where := self._ground_at(plane, None)) is None or not self._in_sight_off_it(*where):
            return False
        other = self._ground_at(keep, None)
        return other is None or haversine_nm(*where, *other) * M_PER_NM > OVERLAP_M

    def _remove(self, plane: Plane) -> list[Any]:
        self.planes.pop(plane.key, None)
        if plane.twin_kind:
            self._pending += self._twin_clear(plane)
        if plane.held:
            self._pending += self._unheld(plane)
        if plane.object_id is not None or plane.request_id == 0:
            # (Still being made: its request is kept, so the object is taken away as soon as the sim makes it)
            self.by_request.pop(plane.request_id, None)
        if plane.object_id is not None:
            self.by_object.pop(plane.object_id, None)
            return [RemoveAiAircraft(object_id=plane.object_id)]
        return []

    def _did(self, text: str) -> None:
        log.info("Traffic: %s", text)
        self.recent.append(text)


__all__ = ["AtcLink", "TrafficManager", "TrafficSettings"]


def _to_segment(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    f = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
    return math.dist(p, (a[0] + dx * f, a[1] + dy * f))


def _spaced(xy: list[tuple[float, float]], every_m: float = 20.0) -> list[tuple[float, float, float, float]]:
    """Points every ``every_m`` along a line: (x, y, the way it goes there in degrees, metres along it)."""
    out, gone = [], 0.0
    for a, b in zip(xy, xy[1:]):
        seg = math.dist(a, b)
        if seg < 0.1:
            continue
        way = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360
        n = max(1, int(seg // every_m))
        out += [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n, way, gone + seg * k / n) for k in range(n)]
        gone += seg
    return out


def _runs_against(mine: list[tuple[float, float, float, float]], users: list[tuple[float, float, float, float]]) -> bool:
    """Its way comes along a stretch of the user's the other way (``AGAINST_M`` of it at least), and it isn't off that
    stretch well before the user's there."""
    shared = []
    for x, y, way, gone in mine:
        for ux, uy, uway, ugone in users:
            if abs(x - ux) < 15 and abs(y - uy) < 15 and abs((way - uway + 540) % 360 - 180) > 130:
                shared.append((gone, ugone))
                break
    if len(shared) < AGAINST_M / 20.0:
        return False
    off_s = max(gone for gone, _ in shared) / (TAXI_TRAFFIC_KT * 0.5144)
    there_s = min(ugone for _, ugone in shared) / (TAXI_USER_KT * 0.5144)
    return off_s + AGAINST_SPARE_S > there_s


def _flying(plane: Plane) -> bool:
    if plane.local is not None:
        return not plane.local.on_ground
    return plane.flight is not None and not plane.flight.on_ground and plane.mode != "parked"


def _keep_first(plane: Plane) -> tuple:
    """Which of two of the same aircraft stays: the one flying, then the real one (the live data), then the one shown
    first."""
    return _flying(plane), plane.live, plane.object_id is not None, -plane.created_t


def _hhmm(t: float) -> str:
    return f"{int(t // 3600 % 24):02d}{int(t // 60 % 60):02d}"


def _liveried(model: tuple[str, str]) -> bool:
    """In an airline's colours: not FSLTL's unpainted ("ZZZZ") one."""
    return "ZZZ" not in f"{model[0]} {model[1]}".upper()


def f_real_on_ground(f: Flight | None) -> bool:
    """The newest report has it on the ground (shown 30 s behind, still in the air: about to land, not made)."""
    return f is not None and f.on_ground


def _still(old: Flight, new: Flight) -> bool:
    """A newer report of a flying aircraft within a few metres of the last: its position hasn't really moved."""
    return new.t > old.t and not new.on_ground and new.gs_kt >= 50 \
        and haversine_nm(old.lat, old.lon, new.lat, new.lon) * M_PER_NM < 50


def reckoned(f: Flight, t: float) -> Flight:
    """``f`` carried on to ``t`` along its track at its ground speed, level (dead reckoning)."""
    d_nm = f.gs_kt * max(0.0, t - f.t) / 3600.0
    h = math.radians(f.track)
    lat = f.lat + d_nm / 60.0 * math.cos(h)
    lon = f.lon + d_nm / 60.0 * math.sin(h) / max(0.05, math.cos(math.radians(f.lat)))
    return replace(f, lat=lat, lon=lon, vs_fpm=0.0, t=t)


def stuck(old: Flight, new: Flight) -> bool:
    """A report of a moving aircraft at exactly the place of the last one: a source re-sending a stale record."""
    return new.t > old.t and new.lat == old.lat and new.lon == old.lon and new.gs_kt >= 5 \
        and (not new.on_ground or new.gs_kt >= 5)


def _on_path(a: Flight, b: Flight, f: Flight) -> Flight:
    """On the ground, its track the way it really went from one report to the next: at taxi speed the reported track
    is often off by 50 degrees or more, and it slid along sideways with its nose that way."""
    if not (a.on_ground and b.on_ground) or haversine_nm(a.lat, a.lon, b.lat, b.lon) * M_PER_NM < PATH_MIN_M:
        return f
    return replace(f, track=bearing_deg(a.lat, a.lon, b.lat, b.lon))


def _between(a: Flight, b: Flight, k: float, now: float) -> Flight:
    """The flight ``k`` of the way from report ``a`` to report ``b``, timed ``now``."""
    k = max(0.0, min(1.0, k))
    track = (a.track + (((b.track - a.track) + 180) % 360 - 180) * k) % 360
    alt = a.alt_ft + (b.alt_ft - a.alt_ft) * k if a.alt_ft is not None and b.alt_ft is not None else \
        (b.alt_ft if k >= 0.5 else a.alt_ft)
    return replace(b, lat=a.lat + (b.lat - a.lat) * k, lon=a.lon + (b.lon - a.lon) * k, alt_ft=alt, track=track,
                   gs_kt=a.gs_kt + (b.gs_kt - a.gs_kt) * k, vs_fpm=a.vs_fpm + (b.vs_fpm - a.vs_fpm) * k,
                   on_ground=a.on_ground if k < 0.5 else b.on_ground, t=now)
