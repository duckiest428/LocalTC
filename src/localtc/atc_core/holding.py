"""The engine's side of holds (``atc_core.holds`` has the hold itself): when a controller holds the flight, the hold
given and watched as it's flown, the sequence and EFC said again when they change, and the way out of it when its
turn comes or the reason is gone. A hold asked for is given "as requested" and kept until the pilot asks to go on.
"""

import math
from typing import TYPE_CHECKING, Any

from localtc.atc_core.holds import (
    ARRIVAL_RATE_PER_H,
    DEMAND_NM,
    HOLD_DEMAND,
    HOLD_FROM_NM,
    HOLD_TO_NM,
    EFC_SLACK_MIN,
    Hold,
    bearing,
    clock,
    delay_minutes,
    entry_for,
    leg_minutes,
    nm,
)
from localtc.atc_core import navaids
from localtc.atc_core.phase import FlightPhase as P
from localtc.atc_core.phraseology import speech
from localtc.atc_core.values import Phrase
from localtc.sim_api import OwnshipState

ARRIVAL_MIN_KT = 120.0  # slower than this, airborne: not an airliner in the arrival stream
ARRIVAL_MIN_FT_PER_NM = 150.0  # lower than this above the field per mile out: on its way to another field
ARRIVAL_POINTED_DEG = 25.0  # its heading this close to the field's bearing: on its way there

if TYPE_CHECKING:
    from localtc.atc_core.facilities import Facility
    from localtc.atc_core.readback import Interpretation

HOLD_CHECK_S = 60.0  # how often the controller looks at the arrival demand
HOLD_FROM_DEST_NM, HOLD_TO_DEST_NM = 30.0, 160.0  # a flight this far from the destination may be held
SEQUENCE_SAY_S = 180.0  # a better place in the sequence said no more often than this
LEAVE_POSITION = 2  # number two or better: out of the hold
FIX_CAPTURE_NM = 1.5  # over the fix
REQUESTED_EFC_MIN = 15
WEATHER_EFC_MIN = 20
MIN_DELAY_MIN = 4
CAT3_VIS_SM, NON_PRECISION_VIS_SM, NON_PRECISION_CEILING_FT = 0.1, 1.0, 400
MAX_HOLDS = 2  # a flight is held no more than this many times
HOLD_FT_PER_NM = 500.0  # a hold further below than this per mile to its fix can't be got down to
HOLD_AGAIN_S = 900.0  # out of a hold, not held again for this long (held, let out and held again inside a minute)
HOLD_FIX_AHEAD_NM = 8.0  # the hold's fix at least this far ahead when it's given ...
HOLD_FIX_AHEAD_MIN = 3.0  # ... and this many minutes (Zurich's came three minutes from GIPOL, descending at 440 knots)
HOLD_REACH_FT_PER_NM = 350.0  # the hold's level one it can get down to by the fix, at this much a mile
MISSED_NEAR_NM = 5.0  # this close to the fix, then ...
MISSED_BEYOND_NM = 4.0  # ... this far beyond the hold's racetrack, going away: it never went in
HOLD_SLACK_MIN = 5.0  # held only when the ones ahead need this much more runway time than its own minutes to the field
HOLD_ETA_MIN_KT = 250.0  # ... those minutes at its speed, or this if slower (the arrival speeds up again after)
# What approach takes up without a hold: delay goes first to speed control on the way in, then to vectors and a
# stretched path in the terminal area, and only past that to a holding stack (Dubai held a flight 14 minutes at the end
# of its STAR with five ahead: "it should get traffic flowing, usually not holding unless really necessary").
VECTOR_ABSORB_MIN = 8.0
SPEED_ABSORB_KT = 250  # ... the speed a delay short of that is taken up with (220 below 10,000 ft)
SPEED_ABSORB_LOW_KT = 220


class HoldsMixin:
    """``AtcEngine``'s holds."""

    hold: Hold | None
    _hold_checked_t: float
    _holds_given: int

    def _arrivals_ahead(self, own: OwnshipState) -> list[tuple[float, Any]]:
        """The aircraft on their way down to the destination ahead of this one: airborne, within ``DEMAND_NM``,
        nearer than it and heading for it."""
        geo = self.geometry(self.state.flight.destination)
        if geo is None:
            return []
        apt = geo.airport
        mine = nm(own.lat, own.lon, apt.lat, apt.lon)
        # LocalTC's own arrivals there, the ones ATC gave a landing runway: only they are landing there. Everything
        # pointing that way was counted, Miami's and Palm Beach's arrivals too, and Fort Lauderdale had the flight
        # "number 8, delay 14 minutes" with the approach all but empty.
        dest = self.state.flight.destination
        landing_here = {key for (icao, key, landing) in getattr(self, "_others_runway", {}) if icao == dest and landing}
        ahead = []
        for target in self._traffic.values():
            if target.on_ground or (landing_here and target.atc_id not in landing_here):
                continue
            d = nm(target.lat, target.lon, apt.lat, apt.lon)
            if d >= mine or d > DEMAND_NM or target.alt_ft - apt.elev_ft > 25000 or self._climbing(target):
                continue
            if not landing_here and (target.gs_kt < ARRIVAL_MIN_KT or target.alt_ft - apt.elev_ft < d * ARRIVAL_MIN_FT_PER_NM):
                # Not one of this runway's arrivals: a light aircraft about the area, a jet slowing on another field's
                # runway, one far below any path to this one (landing at the field next door). Fort Lauderdale counted
                # nine ahead (two Cessnas, a Miami arrival at 800 ft 19 miles off) and held the flight as "number 10".
                continue
            towards = abs(((bearing(target.lat, target.lon, apt.lat, apt.lon) - target.hdg_true + 540) % 360) - 180)
            # Which field it's landing at unknown, only one pointed at this one counts (Miami's arrivals 15 miles off are
            # "towards" Fort Lauderdale within 100 degrees).
            if towards < (100 if landing_here else ARRIVAL_POINTED_DEG) or d < 8:
                ahead.append((d, target))
        return sorted(ahead, key=lambda x: x[0])

    def _hold_reason(self, own: OwnshipState) -> tuple[str, int] | None:
        """Why this flight would hold now, and its place in the sequence: (reason, position); None: no need."""
        dest = self.state.flight.destination
        geo = self.geometry(dest)
        if geo is not None and geo.runways and all(self._closed(dest, end.ident) for r in geo.runways for end in r.ends):
            return "runway closed", 1
        info = self.current_atis(dest)
        if info is not None and geo is not None:
            w = info.weather
            ils = any(end.has_ils for r in geo.runways for end in r.ends)
            low_vis = w.visibility_sm is not None and w.visibility_sm < (CAT3_VIS_SM if ils else NON_PRECISION_VIS_SM)
            low_cloud = not ils and w.ceiling_ft is not None and w.ceiling_ft < NON_PRECISION_CEILING_FT
            if low_vis or low_cloud:
                return "weather", 1
        ahead = self._arrivals_ahead(own)
        if len(ahead) >= HOLD_DEMAND and geo is not None:
            # Only when the runway can't take them all before this one gets there: the ones ahead each take their
            # slot, and the flight's own minutes to the field (with some slack) already make room for them. Fort
            # Lauderdale held a flight 40 miles out as "number 8" with the arrival stream in front of it flowing.
            mine_nm = nm(own.lat, own.lon, geo.airport.lat, geo.airport.lon)
            eta_min = mine_nm / max(own.gs_kt, HOLD_ETA_MIN_KT) * 60.0
            delay = delay_minutes(len(ahead) + 1) - eta_min - HOLD_SLACK_MIN
            if delay > VECTOR_ABSORB_MIN:
                return "arrival traffic", len(ahead) + 1
            if delay > 0:
                return "speed", len(ahead) + 1  # slowed down, and vectored in: no hold
        return None

    def _hold_fix(self, own: OwnshipState) -> tuple[str, float, float] | None:
        """Where to hold: where the arrival starts, as a holding stack is before the arrival procedure (the STAR's first
        fix still ahead, 15 to 90 miles out), else the route's last fix in that range. Dubai held at the STAR's last fix,
        "still far from that waypoint", where the vectors would have been."""
        geo = self.geometry(self.state.flight.destination)
        if geo is None or not self.route:
            return None
        apt = geo.airport
        star = list(self.route.procedure(self.cfg.star, "DSC")) if self.cfg.star else []
        candidates = star + [f for f in reversed(self.route.fixes) if f not in star]
        for fix in candidates:
            d = nm(fix.lat, fix.lon, apt.lat, apt.lon)
            ahead = abs(((bearing(own.lat, own.lon, fix.lat, fix.lon) - own.hdg_true + 540) % 360) - 180) < 100
            to_fix = nm(own.lat, own.lon, fix.lat, fix.lon)
            if HOLD_FROM_NM <= d <= HOLD_TO_NM and ahead and to_fix >= HOLD_FIX_AHEAD_NM                     and to_fix / max(own.gs_kt, 150.0) * 60.0 >= HOLD_FIX_AHEAD_MIN:
                return fix.ident, fix.lat, fix.lon
        return None

    def _build_hold(self, own: OwnshipState, fix: tuple[str, float, float], reason: str, position: int, t: float) -> Hold:
        geo = self.geometry(self.state.flight.destination)
        ident, lat, lon = fix
        inbound_true = bearing(lat, lon, geo.airport.lat, geo.airport.lon) if geo is not None else own.hdg_true
        magvar = ((own.hdg_true - own.hdg_mag + 180) % 360) - 180
        inbound_mag = int(round((inbound_true - magvar) % 360)) % 360 or 360
        level = self.state.assignments.altitude_ft or int(round(own.alt_indicated_ft, -2))
        # One it can get down to by the fix: Zurich's "hold at GIPOL, maintain FL070" came at FL190, 21 miles from it
        reach = own.alt_indicated_ft - nm(own.lat, own.lon, lat, lon) * HOLD_REACH_FT_PER_NM
        if level < reach:
            level = int(math.ceil(reach / 1000.0)) * 1000
        delay = {"weather": WEATHER_EFC_MIN, "requested": REQUESTED_EFC_MIN, "runway closed": WEATHER_EFC_MIN}.get(
            reason, delay_minutes(position))
        delay = max(delay, MIN_DELAY_MIN)
        to_fix_min = nm(own.lat, own.lon, lat, lon) / max(own.gs_kt, 150.0) * 60.0
        efc_in_s = (to_fix_min + delay + EFC_SLACK_MIN) * 60.0
        hold = Hold(ident, lat, lon, inbound_true, inbound_mag, "right", leg_minutes(level), int(level), reason, t,
                    t + efc_in_s, clock(own.zulu_s, efc_in_s), position=position, delay_min=int(delay),
                    entry=entry_for(bearing(own.lat, own.lon, lat, lon), inbound_true, "right"),
                    tas_kt=min(max(own.gs_kt, 180.0), 265.0))
        hold.last_said_position = hold.first_position = position
        hold.history.append((t, "cleared"))
        return hold

    @staticmethod
    def _hold_message(hold: Hold) -> Phrase:
        reason = {"arrival traffic": "due to arrival traffic", "weather": "due to weather below minimums",
                  "runway closed": "the runway is closed", "requested": "as requested"}.get(hold.reason, hold.reason)
        if hold.reason == "arrival traffic":
            return Phrase(f"number {hold.position}, delay {hold.delay_min} minutes {reason}",
                          f"number {speech.number_words(hold.position)}, delay {speech.number_words(hold.delay_min)} "
                          f"minutes {reason}")
        return Phrase(reason, reason)

    def _give_hold(self, own: OwnshipState, facility: "Facility", reason: str, position: int, t: float, *,
                   fix: tuple[str, float, float] | None = None, answering: bool = False) -> bool:
        fix = fix or self._hold_fix(own)
        if fix is None:
            return False
        hold = self._build_hold(own, fix, reason, position, t)
        if reason == "arrival traffic":
            hold.ahead = frozenset(target.atc_id for _, target in self._arrivals_ahead(own) if target.atc_id)
        self.hold = hold
        self._holds_given += 1
        self._ops_changed = True
        slots: dict[str, Any] = {"fix": hold.fix, "heading": hold.inbound_mag, "turn": hold.turn,
                                 "altitude": hold.altitude_ft, "message": self._hold_message(hold)}
        if hold.efc_clock:
            slots["efc"] = hold.efc_clock
            template = "common.hold"
        else:
            slots["minutes"] = max(1, int(round((hold.efc_t - t) / 60.0)))
            template = "common.hold_minutes"
        self._schedule(t, template, slots, facility, delay=answering,
                       on_issue=lambda: self._assign(altitude_ft=hold.altitude_ft, heading=None))
        return True

    def _holds(self, own: OwnshipState, facility: "Facility | None") -> bool:
        """The hold: given when there's reason to, watched while it's flown, and left when it's this flight's turn."""
        st, t = self.state, own.t
        if self.hold is not None and self.hold.state not in ("done", "cancelled"):
            return self._watch_hold(own, facility)
        if facility is None or facility.controller not in ("center", "approach") or self._vfr or own.on_ground \
                or st.pending is not None or "approach" in st.clearances or self._going_around:
            return False
        if self._vector_leg is not None or getattr(self, "_vectors_named", False):
            return False  # being vectored already: the downwind's stretched instead (Dubai held a flight on its downwind)
        if t - self._hold_checked_t < HOLD_CHECK_S or self._holds_given >= MAX_HOLDS:
            return False
        if self.hold is not None and self.hold.history and t - self.hold.history[-1][0] < HOLD_AGAIN_S:
            return False
        self._hold_checked_t = t
        if st.phase is None or P(st.phase) not in (P.CRUISE, P.ARRIVAL):
            return False
        geo = self.geometry(st.flight.destination)
        if geo is None:
            return False
        if not HOLD_FROM_DEST_NM <= nm(own.lat, own.lon, geo.airport.lat, geo.airport.lon) <= HOLD_TO_DEST_NM:
            return False
        why = self._hold_reason(own)
        if why is None:
            return False
        if why[0] == "speed":
            return self._slow_for_sequence(own, facility, why[1], t)
        fix = self._hold_fix(own)
        level = st.assignments.altitude_ft or own.alt_indicated_ft
        if fix is not None and own.vs_fpm > -300 and own.alt_indicated_ft - level > nm(own.lat, own.lon, fix[1], fix[2]) * HOLD_FT_PER_NM:
            return False  # still at the cruise level: "hold at COCUN, maintain 3,000" to a flight at FL350 twenty miles from it
        return self._give_hold(own, facility, why[0], why[1], t, fix=fix)

    def _slow_for_sequence(self, own: OwnshipState, facility: "Facility", position: int, t: float) -> bool:
        """A delay approach takes up without a hold: slowed down once, told its place ("reduce speed to 250 knots for
        spacing, number 6 for the approach"); the vectors come in the terminal area (``sequencing``)."""
        if getattr(self, "_slowed_for_sequence", False) or own.ias_kt <= SPEED_ABSORB_KT + 5:
            return False
        speed = SPEED_ABSORB_LOW_KT if own.alt_indicated_ft < 10000 else SPEED_ABSORB_KT
        if own.ias_kt <= speed + 5:
            return False
        self._slowed_for_sequence = True
        if said := self._seq.get("number"):
            position = min(position, said)  # ("number 3 for runway 22L", then "number 7" a minute and a half later)
        self._seq["number"], self._seq["number_t"] = position, t
        words = f"number {position} for the approach"
        self._schedule(t, "common.speed_spacing", {"speed": speed, "message": Phrase(
            words, f"number {speech.number_words(position)} for the approach")}, facility, delay=False,
            on_issue=lambda: self._assign(speed_kt=speed))
        return True

    def _watch_hold(self, own: OwnshipState, facility: "Facility | None") -> bool:
        hold, t = self.hold, own.t
        d = nm(own.lat, own.lon, hold.lat, hold.lon)
        hold.nearest_nm = min(hold.nearest_nm, d)
        if self._hold_missed(own, hold, d) and facility is not None and facility.controller in ("center", "approach")                 and self.state.pending is None and hold.state != "leaving":
            return self._missed_hold(own, facility)
        if hold.state == "cleared" and d <= FIX_CAPTURE_NM:
            hold.state, hold.entered_t = "entering", t
            hold.history.append((t, "entering"))
            self._ops_changed = True
        elif hold.state == "entering" and d > 3.0:
            hold.state = "holding"
            hold.history.append((t, "holding"))
            self._ops_changed = True
        elif hold.state == "holding" and d <= FIX_CAPTURE_NM and t - hold.history[-1][0] > 90:
            hold.laps += 1
            hold.history.append((t, f"lap {hold.laps}"))
            self._ops_changed = True
        if facility is None or facility.controller not in ("center", "approach") or self.state.pending is not None \
                or hold.state == "leaving":
            return False
        if hold.reason == "requested":
            return False  # the pilot says when (asks to go on, or for direct)
        why = self._hold_reason(own)
        still = why is not None and why[0] == hold.reason
        if hold.reason == "arrival traffic":
            position = why[1] if still else 1
            if hold.ahead:
                position = 1 + sum(1 for _, target in self._arrivals_ahead(own) if target.atc_id in hold.ahead)
            # The aircraft ahead counted again (a snapshot with fewer of them, a turn) can't jump the flight from number
            # six to two: the runway lands one every two minutes, and the sequence moves up no faster.
            landed = int((t - hold.issued_t) * ARRIVAL_RATE_PER_H / 3600.0)
            position = max(position, (hold.first_position or hold.position) - landed)
            # ... nor back: a flight in the hold keeps its place, the ones arriving since go behind it ("now number 6",
            # then "number 10, delay 18 minutes" with a new EFC).
            position = min(position, hold.position)
            if position <= LEAVE_POSITION:
                return self._leave_hold(own, facility)
            if position != hold.position:
                better = position < hold.position
                hold.position, hold.delay_min = position, delay_minutes(position)
                self._ops_changed = True
                said_t = max(hold.issued_t, getattr(self, "_hold_said_t", -1e9))
                # (Not on a busy frequency: the expected further clearance is what holds, and it hasn't changed.
                # Dubai's was "now number 8 ... 6 ... 4, delay ..., expect further clearance 0206" every few minutes.)
                if better and position < hold.last_said_position and t - said_t >= SEQUENCE_SAY_S \
                        and self._workload(facility, t) != "busy":
                    return self._hold_update(own, facility, revise=False)
        elif not still:
            return self._leave_hold(own, facility)  # the weather's up to the minimums, the runway open again
        if t >= hold.efc_t - 60.0:
            return self._hold_update(own, facility, revise=True)
        return False

    @staticmethod
    def _hold_missed(own: OwnshipState, hold: Hold, d: float) -> bool:
        """Over the fix (or close by) and then on, out of the hold's way and still going away from it: the flight never
        went into it ("oops too late, I'm way past that"), and was told "now number 3" thirty miles beyond GIPOL."""
        if hold.state not in ("cleared", "entering", "holding") or hold.nearest_nm > MISSED_NEAR_NM:
            return False
        if d <= hold.leg_nm() + 2 * hold.radius_nm() + MISSED_BEYOND_NM:
            return False
        away = bearing(hold.lat, hold.lon, own.lat, own.lon)
        return abs(((own.hdg_true - away + 540) % 360) - 180) < 90  # flying away from it

    def _missed_hold(self, own: OwnshipState, facility: "Facility") -> bool:
        """The hold called off and the flight sent on to the next fix, as it would have been out of the hold."""
        hold, t = self.hold, own.t
        nxt = self._after_hold(hold)
        hold.state = "cancelled"
        hold.history.append((t, "flown past, cancelled"))
        self._ops_changed = True
        self._schedule(t, "common.hold_missed", {"fix": nxt or hold.fix}, facility, delay=False)
        return True

    def _after_hold(self, hold: Hold) -> str:
        """The fix after the hold's on the route (the approach's fix, for the end of the filed route)."""
        names = [p[0] for p in self._route_points()]
        dest = self.state.flight.destination or ""
        nxt = names[names.index(hold.fix) + 1] if hold.fix in names and names.index(hold.fix) + 1 < len(names) else dest
        if nxt == dest and dest:  # the end of the filed route: on to the approach's fix, before the airport itself
            nxt = self._approach_fix(dest) or self._airport_name(dest)
        return nxt

    def _hold_update(self, own: OwnshipState, facility: "Facility", *, revise: bool) -> bool:
        hold, t = self.hold, own.t
        if revise:
            extra = max(5, hold.delay_min if hold.reason == "arrival traffic" else WEATHER_EFC_MIN)
            hold.efc_t = t + extra * 60.0
            hold.efc_clock = clock(own.zulu_s, extra * 60.0)
        hold.last_said_position = hold.position
        self._hold_said_t = t  # (the next no sooner than SEQUENCE_SAY_S: "now number 4", "now number 3" 31 s apart)
        hold.history.append((t, f"number {hold.position}" + (", new EFC" if revise else "")))
        self._ops_changed = True
        slots: dict[str, Any] = {"message": self._hold_message(hold)}
        if hold.efc_clock:
            self._schedule(t, "common.hold_revised" if revise else "common.hold_update", {**slots, "efc": hold.efc_clock}, facility,
                           delay=False)
        else:
            self._schedule(t, "common.hold_update_minutes",
                           {**slots, "minutes": max(1, int(round((hold.efc_t - t) / 60.0)))}, facility, delay=False)
        return True

    def _leave_hold(self, own: OwnshipState, facility: "Facility", *, answering: bool = False) -> bool:
        """Out of the hold: on to the route's next fix after the hold's (or the destination)."""
        hold, t = self.hold, own.t
        nxt = self._after_hold(hold)
        hold.state = "leaving"
        hold.history.append((t, "leaving"))
        self._ops_changed = True

        def done() -> None:
            hold.state = "done"
            self._ops_changed = True

        self._schedule(t, "common.leave_hold", {"fix": nxt or hold.fix}, facility, delay=answering, on_issue=done)
        return True

    def _approach_fix(self, icao: str) -> str:
        """The final approach fix of a published approach to the runway the flight's landing on, "" when none is known."""
        geo = self.geometry(icao)
        runway = self.state.assignments.arrival_runway
        if geo is None or not runway:
            return ""
        return next((a.faf for a in geo.airport.approaches if a.runway == runway and a.faf and a.faf != self.hold.fix), "")

    def _hold_request(self, interp: "Interpretation", facility: "Facility", t: float, own: OwnshipState | None) -> None:
        """ "Request holding at BLAKO": given there (or at the route's next fix), with an EFC, "as requested"; "ready
        to continue" from the hold: out of it."""
        if own is None or own.on_ground or facility.controller not in ("center", "approach", "departure"):
            self._schedule(t, "common.unable", {}, facility)
            return
        if interp.values.get("leave"):
            pending = self.state.pending
            if pending is not None and pending.instruction_id == "common.leave_hold":
                # "Cleared out of the hold, Frontier 1469": it's been read back, not asked for (answered "roger", and
                # the clearance came again a minute later).
                self.state.pending = None
                return
            if self.hold is not None and self.hold.state not in ("done", "cancelled", "leaving"):
                self._leave_hold(own, facility, answering=True)
            else:
                self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return
        named = str(interp.values.get("fix") or "").upper()
        fix = None
        if named and self.route:
            fix = next(((f.ident, f.lat, f.lon) for f in self.route.fixes if f.ident == named), None)
        if fix is None and named and (navaid := navaids.find(named, own.lat, own.lon)) is not None:
            # A VOR or NDB by its name, on no route of the flight's ("request holding over Pisa VOR" with no plan: it was
            # "unable" every time).
            fix = (navaid.said, navaid.lat, navaid.lon)
        if fix is None and named:
            self._schedule(t, "common.say_again", {}, facility)  # a fix it can't place: said again, never invented
            return
        if fix is None:
            points = self._route_points()
            i = self._next_fix(own, points)
            fix = points[i] if i is not None and points[i][0] != self.state.flight.destination else None
        if fix is None or not self._give_hold(own, facility, "requested", 1, t, fix=fix, answering=True):
            self._schedule(t, "common.unable", {}, facility)

    def _hold_report(self, interp: "Interpretation", facility: "Facility", t: float, own: OwnshipState | None) -> None:
        if self.hold is not None and self.hold.state in ("cleared", "entering"):
            self.hold.state = "holding"
            self.hold.history.append((t, "holding (reported)"))
            self._ops_changed = True
        self._schedule(t, "common.roger", {}, facility, expects_readback=False)

    def _end_hold(self, t: float, why: str) -> None:
        if self.hold is not None and self.hold.state not in ("done", "cancelled"):
            self.hold.state = "cancelled"
            self.hold.history.append((t, why))
            self._ops_changed = True

    def hold_json(self) -> dict | None:
        return self.hold.to_json() if self.hold is not None else None
