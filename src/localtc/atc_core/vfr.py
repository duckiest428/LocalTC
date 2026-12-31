"""VFR: what ATC does differently for a flight under visual flight rules.

The engine runs the same phases, taxi routing, runway checks, traffic calls and airspace for a VFR flight;
this is the part that isn't the IFR flow:

- **Departure.** Out of Class B (or an ICAO control zone), clearance delivery gives a VFR departure
  clearance: "cleared out of the Class Bravo airspace northbound, maintain VFR at or below 4,500...". Tower
  clears the takeoff with the way out ("northbound departure approved"), and once the aircraft is clear
  of the field, "frequency change approved", or a handoff to departure for flight following.
- **Flight following.** Asked for (or by calling departure, centre or approach), ATC assigns a code,
  identifies the aircraft ("radar contact, 12 miles south of Paine Field, altimeter 30.01"), hands it from
  sector to sector, and near the destination terminates the service and sends it to tower.
- **Class B.** Entering it without "cleared into the Class Bravo airspace" is an alert; asking for it
  gets the clearance.
- **Arrival.** Calling tower inbound: "enter left downwind runway 34, report midfield" (the side the aircraft
  is already on), or straight-in when lined up. Reporting in the pattern gets the landing clearance;
  asking for the option or a touch and go gets that, and after the touch and go, closed traffic.

With ICAO phraseology the same calls are worded for control zones and circuits (templates/icao/vfr.toml).
"""

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from localtc.atc_core.airport import classes
from localtc.atc_core.phase import FlightPhase as P
from localtc.atc_core.phraseology import speech
from localtc.atc_core.region import region_for
from localtc.atc_core.values import Phrase
from localtc.sim_api import AtcAlert, OwnshipState
from localtc.sim_api.geo import unit

if TYPE_CHECKING:
    from localtc.atc_core.facilities import Facility
    from localtc.atc_core.readback import Interpretation

CLEAR_OF_FIELD_NM = 2.0  # a departure this far out, and above FREQUENCY_CHANGE_AGL_FT, is told to go
FREQUENCY_CHANGE_AGL_FT = 1000
APPROACH_HANDOFF_NM = 25.0  # flight following into Class B/C: approach takes over by here
TERMINATE_NM = 15.0  # and radar service ends here, with a handoff to tower
PATTERN_FINAL_NM = 2.0
STRAIGHT_IN_NM = 12.0
STRAIGHT_IN_OFFSET_NM = 1.5
STRAIGHT_IN_HEADING_DEG = 30.0
VFR_LIMIT_FT = 4500  # "at or below" when nothing better is known
TRANSIT_OUT_NM = 6.0  # through a zone: this far from the field, out of it
AIRBORNE_CONTROLLERS = ("departure", "center", "approach")
PATTERN_OPTIONS = ("touch_and_go", "option", "stop_and_go", "low_approach")  # back round the pattern after it
LANDING_TEMPLATE = {"touch_and_go": "vfr.touch_and_go", "option": "vfr.option", "stop_and_go": "vfr.stop_and_go",
                    "low_approach": "vfr.low_approach"}
SPACING_FINAL_NM = 4.0  # traffic on the final this close in: a VFR flight joining behind it is spaced (7110.65 3-8-1)
ZONE_AHEAD_NM = 2.5  # a zone this far ahead along the way it's going, no contact yet: the copilot says who to call
CLASS_A_FT = {False: 18000, True: 19500}  # VFR not above: the US's Class A from 18,000 ft; Europe's VFR limit FL195 (SERA)
ZONE_CONTROLLER = {"C": ("approach", "departure", "tower"), "D": ("tower",), "ATZ": ("tower",),
                   "CTR": ("approach", "tower")}  # who to talk to before going in
SVFR_ABOVE_FIELD_FT = 1500  # Special VFR "not above": about this over the field (CAP 413 6.7: "not above altitude 1500 feet")


@dataclass
class VfrState:
    direction: str | None = None  # "northbound", "straight-out", or "closed-traffic" for pattern work
    following: bool = False  # flight following asked for (or implied by calling a radar controller)
    identified: bool = False  # "radar contact" given
    want_class_b: bool = False  # asked for Class B before being identified: cleared right after
    transit: str | None = None  # through a zone: the tower airport it's crossing (told to change frequency once out)
    class_b_cleared: bool = False
    option: str | None = None  # "touch_and_go", "option" or "full_stop"
    pattern_side: str = "left"
    extended: int | None = None  # told to extend the downwind behind this traffic (its object id): base called later
    talked: set[str] = field(default_factory=set)  # airports whose controllers this flight has talked to (two-way contact)
    inside: set[str] = field(default_factory=set)  # the zones it's in now (Class C, D, a control zone or traffic zone)
    warned: set[str] = field(default_factory=set)  # zones it's been told are ahead without contact
    entered: set[str] = field(default_factory=set)  # zones it went into without contact (said once each)
    class_a: bool = False  # VFR up in Class A: said
    looked: bool = False  # the zones it's in found once (in one already at the start isn't "gone into")
    circuits: int = 0
    b_alerted: set[str] = field(default_factory=set)


class VfrMixin:
    """VFR handling for AtcEngine. Everything here uses the engine's own state and helpers."""

    state: Any
    cfg: Any
    tracker: Any
    vfr: VfrState

    @property
    def _vfr(self) -> bool:
        return (self.state.flight.rules or "IFR").upper() == "VFR"

    @property
    def _vfr_in_pattern(self) -> bool:
        """Working the pattern: closed traffic asked for, a touch and go or the option, or a circuit flown."""
        v = self.vfr
        return bool(v.circuits) or v.direction == "closed-traffic" or v.option in PATTERN_OPTIONS

    # --- the airspace ------------------------------------------------------------------------------------

    def _zone(self, icao: str | None) -> classes.Zone:
        if not icao:
            return classes.NONE
        towered = any(f.airport == icao and f.controller == "tower" for f in self.facilities)
        approach = any(f.airport == icao and f.controller in ("approach", "departure") for f in self.facilities)
        return classes.zone_for(icao, towered=towered, approach=approach, icao_region=region_for(icao).icao)

    def _vfr_class_b_watch(self, own: OwnshipState) -> AtcAlert | None:
        """A VFR aircraft inside Class B without a clearance into it: one alert per Class B."""
        if not self._vfr or own.on_ground or self.vfr.class_b_cleared:
            return None
        for icao, geo in self.tracker.context_builder.airports.items():
            if icao not in classes.CLASS_B or icao in self.vfr.b_alerted:
                continue
            departing_through = icao == self.state.flight.origin and "vfr_departure" in self.state.clearances
            if departing_through:
                continue  # "cleared out of the Bravo": the clearance covers the climb out
            if classes.inside_class_b(classes.zone_for(icao, towered=True, approach=True, icao_region=False),
                                      geo, own.lat, own.lon, own.alt_msl_ft):
                self.vfr.b_alerted.add(icao)
                return self._alert(own.t, "class_b_entry", f"entered the {icao} Class Bravo without a clearance")
        return None

    def _vfr_airspace_watch(self, own: OwnshipState) -> list[AtcAlert]:
        """A VFR flight and the airspace around it (14 CFR 91.129-91.135; SERA 5005): Class C and D, an ICAO control zone
        or traffic zone, need two-way contact with their controller before going in (a control zone a clearance), and
        VFR doesn't go up into Class A. A zone ahead without contact: who to call, once; gone into without it: said
        once. The copilot says them (``crew.monitor``)."""
        if not self._vfr or own.on_ground:
            return []
        st, v, out = self.state, self.vfr, []
        tuned = st.comms.tuned
        if tuned is not None and tuned.airport and (st.comms.last_atc_t or -math.inf) >= self._tuned_since:
            v.talked.add(tuned.airport)  # (the controller there has answered: two-way contact)
        icao_style = region_for(st.flight.origin or st.flight.destination or "").icao
        limit = CLASS_A_FT[bool(icao_style)]
        if own.alt_indicated_ft >= limit and not v.class_a:
            v.class_a = True
            out.append(self._alert(own.t, "vfr_class_a", f"VFR above {limit:,} ft" + (" (FL195)" if icao_style else ": Class Alpha")))
        elif own.alt_indicated_ft < limit - 1000:
            v.class_a = False
        rad = math.radians(own.hdg_true)
        ahead_lat = own.lat + ZONE_AHEAD_NM / 60.0 * math.cos(rad)
        ahead_lon = own.lon + ZONE_AHEAD_NM / 60.0 * math.sin(rad) / max(0.1, math.cos(math.radians(own.lat)))
        for icao, geo in self.tracker.context_builder.airports.items():
            zone = self._zone(icao)
            if zone.kind in ("", "B"):
                continue
            inside = classes.inside_zone(zone, geo, own.lat, own.lon, own.alt_msl_ft)
            was = icao in v.inside
            v.inside.discard(icao)
            if inside:
                v.inside.add(icao)
            if not v.looked or icao in v.talked or icao == v.transit:
                continue
            name = self._airport_name(icao)
            who = self._zone_controller(icao, zone)
            call = f"{who.station} on {f'{who.mhz:.3f}'.rstrip('0').rstrip('.')}" if who is not None else "them"
            if inside and not was and icao not in v.entered:
                v.entered.add(icao)
                out.append(self._alert(own.t, "vfr_zone_entry", f"In the {name} {zone.name} without talking to {call}"))
            elif not inside and icao not in v.warned \
                    and classes.inside_zone(zone, geo, ahead_lat, ahead_lon, own.alt_msl_ft):
                v.warned.add(icao)
                out.append(self._alert(own.t, "vfr_zone_ahead", f"The {name} {zone.name} is ahead: call {call} first"))
        v.looked = True
        return out

    def _zone_controller(self, icao: str, zone: classes.Zone) -> "Facility | None":
        """Who a VFR flight talks to before going into a zone: approach for Class C and a control zone, else the tower."""
        for controller in ZONE_CONTROLLER.get(zone.kind, ("tower",)):
            found = next((f for f in self.facilities if f.airport == icao and f.controller == controller), None)
            if found is not None:
                return found
        return None

    # --- the pilot's calls -------------------------------------------------------------------------------

    def _vfr_request(self, interp: "Interpretation", facility: "Facility", t: float, own: OwnshipState | None) -> bool:
        """A VFR flight's call, if it's one VFR handles differently. True when answered here."""
        values, intent = interp.values, interp.intent
        if values.get("direction"):
            self.vfr.direction = values["direction"]
        if values.get("flight_following"):
            if intent != "request_flight_following" and (own is None or own.on_ground) and not self.state.assignments.squawk \
                    and facility.controller in ("ground", "clearance", "tower"):
                # "Ready to taxi, request flight following": the code and departure's frequency, then the taxi. Only
                # the taxi was given, and nothing said of the flight following until SoCal answered in the air.
                self._vfr_following_on_ground(t, facility, readback=False)
            self.vfr.following = True
        if values.get("option"):
            self.vfr.option = values["option"]
        airborne = own is not None and not own.on_ground
        if intent == "request_ifr_clearance":
            words = {tok for tok in (interp.text or "").lower().replace("-", " ").replace(",", " ").split()}
            if airborne and (words & {"ifr", "instrument", "pop", "popup"} or "i f r" in " ".join(words)):
                self._popup_ifr(t, facility, own, interp)  # "request IFR to Boeing Field" in the air: a pop-up clearance
            elif airborne:
                self._vfr_class_b(t, facility, own)
            else:
                self._vfr_departure_clearance(t, facility)
            return True
        if intent == "request_special_vfr":
            self._special_vfr(t, facility, own, leaving=bool(values.get("leaving")))
            return True
        if intent == "cancel_following":
            if self.vfr.following or self.vfr.identified:
                self._vfr_service_ended(t, facility)
            else:
                self._schedule(t, "common.flight_plan_closed", {}, facility, expects_readback=False)  # "cancel VFR": the plan
            return True
        if intent == "request_frequency_change" and airborne:
            self._vfr_frequency_change(t, facility)
            return True
        if intent == "request_transition" and airborne and facility.controller == "tower":
            self._vfr_transition(t, facility, own, values.get("altitude"))
            return True
        if intent == "request_closed_traffic":
            self.vfr.direction = "closed-traffic"
            if not airborne:
                # On the ground: ground's taxi, or tower's takeoff into closed traffic (as "ready, closed traffic").
                wanted = "ready_for_departure" if facility.controller == "tower" else "ready_to_taxi"
                from dataclasses import replace as _replace

                self._on_request(_replace(interp, intent=wanted, values={**values, "direction": "closed-traffic"}), facility, t)
            elif facility.controller == "tower":
                runway = self.state.assignments.arrival_runway or self._landing_runway(own) or self._runway_in_use(own)
                if runway:
                    self._assign(arrival_runway=runway)
                    self._schedule(t, "vfr.closed_traffic", {"turn": self.vfr.pattern_side, "runway": runway}, facility)
                else:
                    self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            else:
                self._schedule(t, "common.unable", {}, facility)
            return True
        if intent == "request_runway" and airborne and facility.controller == "tower" and "straight" in (interp.text or "").lower():
            runway = values.get("runway") or self.state.assignments.arrival_runway or self._runway_in_use(own)
            if runway:
                self._schedule(t, "vfr.straight_in", {"station": facility.station, "runway": runway}, facility,
                               on_issue=lambda: self._assign(arrival_runway=runway))
                return True
        if intent == "request_class_b":
            if airborne:
                self._vfr_class_b(t, facility, own)
                return True
            return False
        if intent == "request_flight_following":
            if airborne and facility.controller in AIRBORNE_CONTROLLERS:
                self._vfr_follow(t, facility, own)
            elif facility.controller in ("ground", "clearance") and not airborne or facility.controller == "tower" \
                    and (not airborne or self.state.flight.origin == facility.airport and not self._arriving):
                # Tower, just off its runway, too: the code, and departure's frequency (it was "roger" and nothing more,
                # until the pilot called SoCal themselves).
                self._vfr_following_on_ground(t, facility)
            else:
                self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return True
        if intent == "checkin" and airborne and facility.controller in AIRBORNE_CONTROLLERS and values.get("class_b"):
            self.vfr.want_class_b = True
            return False  # the check-in itself goes on to _vfr_checkin
        if intent == "report_final" and airborne:
            if facility.controller in AIRBORNE_CONTROLLERS and self.vfr.following:
                self._vfr_terminate(t, facility)  # "field in sight" to approach: over to tower
                return True
            if facility.controller == "tower" and not self._vfr_close_final():
                self._vfr_enter_pattern(t, facility, own)
                return True
            return False  # on final: the landing clearance, as for anyone
        if intent == "position_report" and airborne and facility.controller == "tower":
            if "landing" not in self.state.clearances and self._vfr_spacing(t, facility, own):
                return True  # traffic on the final ahead: number two, extend the downwind, or a three-sixty
            if "landing" not in self.state.clearances:
                self._clear_to_land(t, own, facility, delay=True, runway=self.state.assignments.arrival_runway)
            else:
                self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return True
        if intent == "going_around" and airborne and facility.controller == "tower":
            self._vfr_touch_and_go(t)  # VFR goes around into the pattern: closed traffic, no missed approach
            return True
        if intent == "request_option":
            if "landing" in self.state.clearances and facility.controller == "tower" and airborne:
                self.state.clearances.pop("landing", None)
                self._clear_to_land(t, own, facility, delay=True, runway=self.state.assignments.arrival_runway)
            else:
                self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return True
        return False

    def _vfr_checkin(self, t: float, facility: "Facility", own: OwnshipState | None) -> bool:
        """Calling a radar controller in flight is asking for flight following; calling tower inbound, for the
        pattern."""
        if own is None or own.on_ground:
            return False
        if facility.controller in AIRBORNE_CONTROLLERS and self._vfr_zone_entry(t, facility, own):
            return True
        if facility.controller in AIRBORNE_CONTROLLERS:
            if self.vfr.identified:
                self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            else:
                self._vfr_follow(t, facility, own)
            return True
        st = self.state
        inbound = P(st.phase) in (P.ARRIVAL, P.APPROACH, P.CRUISE) or P(st.phase) is P.DEPARTURE and (
            facility.airport != st.flight.origin or st.flight.destination == st.flight.origin and self._back_at_origin(own))
        if facility.controller == "tower" and inbound and (not st.flight.destination or facility.airport == st.flight.destination
                                                         or facility.airport != st.flight.origin):
            # A short VFR hop never leaves the departure phase (no cruise at 3,500 feet): the call to the tower ahead
            # was still inbound, and it got no pattern entry, only the landing clearance at "long final".
            self._vfr_enter_pattern(t, facility, own)
            return True
        return False

    def _back_at_origin(self, own: OwnshipState) -> bool:
        """A local flight coming back: away from the field at least once, and now heading for it."""
        geo = self.geometry(self.state.flight.origin)
        return geo is not None and "vfr_departed" in self.state.flags and geo.distance_nm(own.lat, own.lon) <= 15.0

    # --- ATC's side --------------------------------------------------------------------------------------

    def _vfr_departure_clearance(self, t: float, facility: "Facility") -> None:
        st = self.state
        zone = self._zone(st.flight.origin)
        if zone.kind not in ("B", "CTR"):
            words = "VFR departure, no clearance required, contact ground when ready to taxi"
            self._schedule(t, "common.info", {"message": Phrase(words, words)}, facility, expects_readback=False)
            return
        cruise = st.flight.cruise_ft or VFR_LIMIT_FT
        limit = int(min(cruise, VFR_LIMIT_FT) // 500 * 500) or VFR_LIMIT_FT
        departure = self.facility("departure") or self._center()
        squawk = st.assignments.squawk or self._squawk()
        self._schedule(
            t, "vfr.class_b_departure",
            {"direction": self.vfr.direction if self.vfr.direction and self.vfr.direction.endswith("bound") else "on course",
             "altitude": limit, "frequency": departure.mhz, "squawk": squawk},
            facility, clearance="vfr_departure",
            on_issue=lambda: self._assign(squawk=squawk, altitude_ft=limit, departure_mhz=departure.mhz),
        )
        self.vfr.following = True  # out of Class B the flight is on departure's radar

    def _vfr_frequency_change(self, t: float, facility: "Facility") -> None:
        """ "Request frequency change" (leaving the zone, done with the service): approved; with flight following, the
        service ends first."""
        if facility.controller in AIRBORNE_CONTROLLERS and self.vfr.following:
            self._vfr_service_ended(t, facility)
            return
        self.state.flags.add("vfr_departed")
        self.vfr.transit = None
        self._schedule(t, "vfr.frequency_change", {}, facility, expects_readback=False)

    def _vfr_transition(self, t: float, facility: "Facility", own: OwnshipState, altitude: Any) -> None:
        """Through the zone: approved the way asked, at or below the altitude said (or where it is), and "report
        leaving the zone"; once out, the frequency change."""
        level = int(altitude) if isinstance(altitude, (int, float)) and 500 <= altitude <= 12500 \
            else int(round(own.alt_indicated_ft / 500) * 500) or 2500
        self.vfr.transit = facility.airport
        self._schedule(t, "vfr.transition", {"direction": self.vfr.direction if self.vfr.direction and self.vfr.direction.endswith("bound")
                                             else "as requested", "altitude": level}, facility)

    def _vfr_following_on_ground(self, t: float, facility: "Facility", readback: bool = True) -> None:
        """Flight following asked for before departure: the code now, and departure's frequency for once airborne
        ("squawk 4521, departure frequency 124.65"); tower hands it over after takeoff. It got "roger" at St-Hubert.
        ``readback`` False: said with the taxi it came with, whose readback is the one waited for."""
        self.vfr.following = True
        squawk = self.state.assignments.squawk or self._squawk()
        departure = self.facility("departure") or self._center()
        if departure is None:
            self._schedule(t, "vfr.squawk", {"squawk": squawk}, facility, on_issue=lambda: self._assign(squawk=squawk),
                           expects_readback=readback)
            return
        self._schedule(t, "vfr.following_ground", {"squawk": squawk, "frequency": departure.mhz}, facility,
                       on_issue=lambda: self._assign(squawk=squawk, departure_mhz=departure.mhz), expects_readback=readback)

    def _vfr_follow(self, t: float, facility: "Facility", own: OwnshipState) -> None:
        """Flight following: a code first, then "radar contact" once the transponder shows it."""
        self.vfr.following = True
        squawk = self.state.assignments.squawk or self._squawk()
        if own.squawk == squawk:
            self._vfr_radar_contact(t, facility, own)
            return
        self._schedule(t, "vfr.squawk", {"squawk": squawk}, facility, on_issue=lambda: self._assign(squawk=squawk))

    def _vfr_radar_contact(self, t: float, facility: "Facility", own: OwnshipState) -> None:
        self.vfr.identified = True
        parts = [self._vfr_position(own)]
        near = self._vfr_nearest(own)
        if near is not None and (note := self._altimeter_note(near)) is not None:
            parts.append(note)
        parts.append(Phrase("maintain VFR", "maintain VFR"))
        message = sum(parts[1:], parts[0])
        self._schedule(t, "vfr.radar_contact", {"station": facility.station, "message": message}, facility,
                       expects_readback=False)
        if self.vfr.want_class_b:
            self._vfr_class_b(t, facility, own)

    def _vfr_class_b(self, t: float, facility: "Facility", own: OwnshipState) -> None:
        if facility.controller not in AIRBORNE_CONTROLLERS:
            self._schedule(t, "common.unable", {}, facility)
            return
        if not self.vfr.identified:
            self.vfr.want_class_b = True
            self._vfr_follow(t, facility, own)
            return
        self.vfr.want_class_b = False
        wanted = self.state.flight.cruise_ft or math.ceil(own.alt_indicated_ft / 500) * 500  # where it's going
        limit = int(min(max(wanted, 2500), 10000))
        self.vfr.class_b_cleared = True
        self._schedule(t, "vfr.cleared_class_b", {"altitude": limit}, facility, clearance="class_b",
                       on_issue=lambda: self._assign(altitude_ft=limit))

    def _vfr_terminate(self, t: float, facility: "Facility") -> None:
        """Radar service ends near the destination: a squawk of 1200 and over to tower."""
        self.vfr.following = self.vfr.identified = False
        tower = self._destination_facility("tower")
        self._assign(squawk=None)
        if tower is not None:
            self._schedule(t, "vfr.service_terminated", {"station": tower.station, "frequency": tower.mhz}, facility,
                           handoff_to=tower)
        else:
            self._schedule(t, "vfr.service_ended", {}, facility, expects_readback=False)

    def _vfr_zone_entry(self, t: float, facility: "Facility", own: OwnshipState) -> bool:
        """Calling approach outside the destination's ICAO control zone: "cleared to enter the control zone VFR, not
        above 2,500 feet, report aerodrome in sight" (CAP 413 6.14). False: not that (it goes on as flight following)."""
        dest = self.state.flight.destination
        geo = self.geometry(dest) if dest else None
        if geo is None or facility.airport not in (dest, None):
            return False
        zone = self._zone(dest)
        if zone.kind != "CTR" or dest in self.vfr.talked and dest in self.vfr.inside \
                or classes.inside_zone(zone, geo, own.lat, own.lon, own.alt_msl_ft) \
                or geo.distance_nm(own.lat, own.lon) > zone.radius_nm + 20:
            return False
        limit = int(math.ceil((geo.airport.elev_ft + zone.ceiling_agl_ft) / 500.0) * 500)
        self.vfr.talked.add(dest)
        self.vfr.following = self.vfr.identified = True  # (on approach's radar: over to the tower near the field)
        self._schedule(t, "vfr.enter_zone", {"destination": self._airport_name(dest), "altitude": limit}, facility,
                       clearance="zone", on_issue=lambda: self._assign(altitude_ft=limit))
        return True

    def _vfr_service_ended(self, t: float, facility: "Facility") -> None:
        """Flight following over (asked to cancel it, or to leave the frequency): "radar service terminated, squawk
        VFR, frequency change approved" (7110.65 7-6-11)."""
        self.vfr.following = self.vfr.identified = False
        self.vfr.want_class_b = False
        # The radar service is what owned its vector, level and speed. Leaving them assigned after it ends keeps
        # steering a flight the controller no longer watches.
        self._assign(squawk=None, heading=None, altitude_ft=None, speed_kt=None)
        self._schedule(t, "vfr.service_ended", {}, facility, expects_readback=False)

    def _cancel_ifr(self, interp: "Interpretation", facility: "Facility", t: float, own: OwnshipState | None) -> list:
        """ "Cancel IFR", "cancelling my IFR flight, proceeding VFR": the flight goes on VFR from here (7110.65 4-2-10,
        CAP 413 3.37). Working a radar controller it keeps their traffic advisories (flight following) unless it's
        close to an airport with no tower, where it's let go."""
        st = self.state
        if self._vfr:
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)  # nothing to cancel
            return []
        st.flight.rules = "VFR"
        self._assign(heading=None, altitude_ft=None, speed_kt=None)  # cancelling IFR releases the IFR vector/level
        if self.hold is not None and self.hold.state in ("cleared", "entering", "holding", "leaving"):
            self.hold.state = "cancelled"
        self._vector_leg = self._vector_side = None
        zulu = own.zulu_s if own is not None else (st.aircraft.zulu_s if st.aircraft is not None else None)
        from localtc.atc_core.holds import clock

        slots = {"time": clock(zulu, 0.0) or "now"}
        airborne = own is not None and not own.on_ground
        dest = self.geometry(st.flight.destination)
        to_go = dest.distance_nm(own.lat, own.lon) if dest is not None and own is not None else math.inf
        if airborne and facility.controller in AIRBORNE_CONTROLLERS and to_go <= TERMINATE_NM \
                and self._destination_facility("tower") is None:
            self.vfr.following = self.vfr.identified = False
            self._assign(squawk=None)
            self._schedule(t, "common.ifr_cancelled_terminated", slots, facility, expects_readback=False)
            return []
        if airborne and facility.controller in AIRBORNE_CONTROLLERS:
            self.vfr.following = self.vfr.identified = True  # on their radar already: advisories go on
        self._schedule(t, "common.ifr_cancelled", slots, facility, expects_readback=False)
        return []

    def _close_flight_plan(self, interp: "Interpretation", facility: "Facility", t: float, own: OwnshipState | None) -> list:
        """ "Close my flight plan": in the air on an IFR plan that's cancelling IFR; otherwise it's closed."""
        if not self._vfr and own is not None and not own.on_ground:
            return self._cancel_ifr(interp, facility, t, own)
        self._schedule(t, "common.flight_plan_closed", {}, facility, expects_readback=False)
        return []

    def _special_vfr(self, t: float, facility: "Facility", own: OwnshipState | None, *, leaving: bool) -> None:
        """ "Request Special VFR": into the zone (the surface area) or out of it, not above a height over the field
        (7110.65 7-5-1, CAP 413 6.7)."""
        st = self.state
        st.flight.rules = "VFR"
        leaving = leaving or own is None or own.on_ground
        icao = (st.flight.origin if leaving else st.flight.destination) or facility.airport or st.flight.origin
        geo = self.geometry(icao) if icao else None
        elev = geo.airport.elev_ft if geo is not None else 0.0
        limit = int(math.ceil((elev + SVFR_ABOVE_FIELD_FT) / 500.0) * 500)
        name = self._airport_name(icao) if icao else ""
        self._schedule(t, "vfr.special_vfr_leave" if leaving else "vfr.special_vfr_enter",
                       {"destination": name, "altitude": limit}, facility, clearance="special_vfr",
                       on_issue=lambda: self._assign(altitude_ft=limit))

    def _popup_ifr(self, t: float, facility: "Facility", own: OwnshipState, interp: "Interpretation") -> None:
        """A VFR flight asking for IFR in the air: cleared direct to where it's going at an IFR altitude above the
        minimum here, with a code (a "pop-up" clearance), and it's IFR from then on."""
        st = self.state
        if facility.controller not in AIRBORNE_CONTROLLERS:
            radar = self.facility("approach") or self.facility("departure") or self._center()
            if radar is not None:
                self._handoff(t, "common.contact", facility, radar, delay=True)
            else:
                self._schedule(t, "common.unable", {}, facility)
            return
        dest = st.flight.destination
        if dest is None and (named := self._destination_said(interp.text or "")) is not None:
            st.flight.destination = dest = named
            self.tracker.context_builder.destination = named
        if dest is None:
            self._schedule(t, "clearance.say_destination", {}, facility)
            return
        floor = self._minimum_here(own) or 0
        altitude = max(3000, int(math.ceil(max(own.alt_indicated_ft, floor) / 1000.0) * 1000))
        squawk = st.assignments.squawk or self._squawk()

        def issued() -> None:
            st.flight.rules = "IFR"
            self.vfr.following = self.vfr.identified = False
            self._assign(squawk=squawk, altitude_ft=altitude)

        self._schedule(t, "vfr.popup_ifr", {"destination": self._airport_name(dest), "altitude": altitude, "squawk": squawk},
                       facility, clearance="ifr", on_issue=issued)

    def _pattern_ahead(self, own: OwnshipState, end) -> Any:
        """Traffic on the final of this runway, in close (``SPACING_FINAL_NM``) and still flying: (miles, it)."""
        geo = self.geometry(self.state.flight.destination) or self.tracker.context.airport
        if geo is None:
            return None
        ahead = []
        for target in self._traffic.values():
            if target.on_ground or target.gs_kt < 40:
                continue
            final = geo.final_approach(target.lat, target.lon, target.hdg_true)
            if final is not None and final.end.ident == end.ident and final.distance_nm <= SPACING_FINAL_NM:
                ahead.append((final.distance_nm, target.object_id, target))
        if not ahead:
            return None
        miles, _, target = min(ahead)
        return miles, target

    def _pattern_leg(self, own: OwnshipState, geo, end) -> str:
        """Where in the pattern the aircraft is, from its heading against the runway's: downwind, base or final."""
        off = abs((own.hdg_true - end.heading_true + 180) % 360 - 180)
        if off >= 120:
            return "downwind"
        if off >= 45:
            return "base"
        return "final"

    def _vfr_spacing(self, t: float, facility: "Facility", own: OwnshipState) -> bool:
        """A VFR flight reporting in the pattern with traffic on the final ahead of it: number two behind it, the
        downwind extended ("I'll call your base"), or a three-sixty on the base (7110.65 3-8-1; CAP 413 4.46-4.48).
        False when there's nobody ahead: the landing clearance, as before."""
        st = self.state
        geo = self.geometry(st.flight.destination) or self.tracker.context.airport
        runway = st.assignments.arrival_runway or (self._landing_runway(own) if geo is not None else None)
        end = geo.end(runway) if geo is not None and runway else None
        if end is None or (found := self._pattern_ahead(own, end)) is None:
            return False
        miles, target = found
        kind = self._aircraft(target) or Phrase("aircraft", "aircraft")
        leg = self._pattern_leg(own, geo, end)
        if leg == "downwind" and miles >= 1.5:
            self.vfr.extended = target.object_id
            self._schedule(t, "vfr.extend_downwind", {"message": kind}, facility, expects_readback=False)
        elif leg == "base" and miles >= 1.5:
            self._schedule(t, "vfr.orbit", {"turn": self.vfr.pattern_side, "message": kind}, facility, expects_readback=False)
        else:
            self._schedule(t, "vfr.follow", {"message": kind}, facility, expects_readback=False)
        return True

    def _vfr_call_base(self, t: float, own: OwnshipState) -> bool:
        """Told to extend the downwind: "turn base now" once the one it was behind has landed (or is short final)."""
        st = self.state
        target = self._traffic.get(self.vfr.extended) if self.vfr.extended is not None else None
        geo = self.geometry(st.flight.destination) or self.tracker.context.airport
        runway = st.assignments.arrival_runway
        end = geo.end(runway) if geo is not None and runway else None
        if self.vfr.extended is None or end is None or st.pending is not None:
            return False
        if target is not None and not target.on_ground:
            final = geo.final_approach(target.lat, target.lon, target.hdg_true)
            if final is None or final.distance_nm > 1.0:
                return False  # still out on the final
        self.vfr.extended = None
        self._schedule(t, "vfr.turn_base", {"runway": end.ident}, st.comms.tuned, delay=False, expects_readback=False)
        return True

    def _vfr_enter_pattern(self, t: float, facility: "Facility", own: OwnshipState) -> None:
        """Into the pattern from where the aircraft is: straight-in when lined up, else the downwind on its side."""
        st = self.state
        geo = self.geometry(st.flight.destination) or self.tracker.context.airport
        runway = st.assignments.arrival_runway or (
            (self._landing_runway(own) or self._runway_in_use(own)) if geo is not None else None)
        if geo is not None and (not runway or geo.end(runway) is None) and (plan := self._arrival_plan(own)):
            # Not "arriving" yet (a short hop still in its departure phase): the runway in use was the one left, which
            # this field hasn't got, and the tower ahead only said "roger". Its own runway for landing.
            runway = plan["approach"].landing_runway
        end = geo.end(runway) if geo is not None and runway else None
        if end is None:
            self._schedule(t, "common.roger", {}, facility, expects_readback=False)
            return
        x, y = geo.xy(own.lat, own.lon)
        ux, uy = unit(end.heading_true)
        dx, dy = x - end.threshold[0], y - end.threshold[1]
        along, across = (dx * ux + dy * uy) / 1852.0, (dx * uy - dy * ux) / 1852.0
        heading_off = abs((own.hdg_true - end.heading_true + 180) % 360 - 180)
        if -STRAIGHT_IN_NM <= along < 0 and abs(across) <= STRAIGHT_IN_OFFSET_NM and heading_off <= STRAIGHT_IN_HEADING_DEG:
            self._schedule(t, "vfr.straight_in", {"station": facility.station, "runway": end.ident}, facility,
                           on_issue=lambda: self._assign(arrival_runway=end.ident),
                           note=self._atis_note(st.flight.destination, st.assignments.arrival_atis))
            return
        side = "right" if across > 0 else "left"
        self.vfr.pattern_side = side
        self._schedule(t, "vfr.enter_downwind", {"station": facility.station, "turn": side, "runway": end.ident}, facility,
                       on_issue=lambda: self._assign(arrival_runway=end.ident),
                       note=self._atis_note(st.flight.destination, st.assignments.arrival_atis))

    def _vfr_close_final(self) -> bool:
        final = self.tracker.context.final
        return final is not None and final.distance_nm <= 4.0

    def _vfr_takeoff(self, runway: str) -> tuple[str, dict[str, Any]]:
        """The takeoff clearance: with the way out, or into closed traffic for pattern work."""
        if self.vfr.direction == "closed-traffic":
            self._assign(arrival_runway=runway)  # back to the same runway
            return "vfr.takeoff_closed", {"runway": runway, "turn": self.vfr.pattern_side}
        return "vfr.takeoff", {"runway": runway, "direction": self.vfr.direction or "straight-out"}

    def _vfr_landing(self) -> str:
        """The landing clearance's template: to land, the option, or a touch and go."""
        return LANDING_TEMPLATE.get(self.vfr.option or "", "tower.land")

    def _vfr_touch_and_go(self, t: float) -> None:
        """Back in the air off a touch and go (or a go-around in the pattern): the next circuit needs a new
        clearance, and tower says which way."""
        st = self.state
        st.clearances.pop("landing", None)
        self.vfr.circuits += 1
        runway = st.assignments.arrival_runway
        tower = st.comms.tuned
        if runway and tower is not None and tower.controller == "tower":
            self._schedule(t, "vfr.closed_traffic", {"turn": self.vfr.pattern_side, "runway": runway}, tower, delay=False)

    def _vfr_monitor(self, t: float, own: OwnshipState, phase: P, tuned: str | None, once: Any) -> bool:
        """ATC's own VFR calls. True when this step belongs to VFR (the IFR flow is skipped); False to let the
        shared calls run: landing clearance and taxi-in at the destination."""
        st = self.state
        if self.vfr.transit is not None and tuned == "tower" and not own.on_ground:
            geo = self.geometry(self.vfr.transit)
            if geo is None or geo.distance_nm(own.lat, own.lon) >= TRANSIT_OUT_NM:
                self.vfr.transit = None
                if st.pending is None:
                    self._schedule(t, "vfr.frequency_change", {}, st.comms.tuned, delay=False, expects_readback=False)
            return True
        if tuned == "tower" and self.vfr.extended is not None and not own.on_ground and self._vfr_call_base(t, own):
            return True
        if tuned == "tower" and self._vfr_in_pattern and phase in (P.CRUISE, P.ARRIVAL, P.APPROACH) and not own.on_ground:
            # Around the pattern the landing clearance waits for the pilot's report ("midfield downwind"); a
            # pilot who never reports gets it on a two-mile final for the runway being used.
            final, runway = self.tracker.context.final, st.assignments.arrival_runway
            if "landing" not in st.clearances and final is not None and runway and final.end.ident == runway \
                    and final.distance_nm <= PATTERN_FINAL_NM and once(f"pattern_final_{self.vfr.circuits}"):
                self._clear_to_land(t, own, st.comms.tuned, delay=False, runway=runway)
            return True
        if tuned == "tower" and phase in (P.ARRIVAL, P.APPROACH, P.LANDING, P.TAXI_IN):
            return False
        if self.vfr.following and not self.vfr.identified and tuned in AIRBORNE_CONTROLLERS \
                and st.assignments.squawk and own.squawk == st.assignments.squawk and st.pending is None:
            self._vfr_radar_contact(t, st.comms.tuned, own)
            return True
        if phase is P.DEPARTURE and tuned == "tower" and not own.on_ground:
            if self.vfr.circuits or self.vfr.option in PATTERN_OPTIONS \
                    or self.vfr.direction == "closed-traffic":
                return True  # in the pattern: tower keeps it
            origin = self.geometry(st.flight.origin)
            clear = origin is None or origin.distance_nm(own.lat, own.lon) >= CLEAR_OF_FIELD_NM
            if own.alt_agl_ft >= FREQUENCY_CHANGE_AGL_FT and clear and once("vfr_departed"):
                departure = self.facility("departure") or self._center()
                if self.vfr.following and departure is not None:
                    self._handoff(t, "tower.handoff_departure", st.comms.tuned, departure)
                else:
                    self._schedule(t, "vfr.frequency_change", {}, st.comms.tuned, delay=False, expects_readback=False)
            return True
        if not (self.vfr.following and self.vfr.identified) or tuned not in AIRBORNE_CONTROLLERS:
            return True
        dest = self.geometry(st.flight.destination)
        to_go = dest.distance_nm(own.lat, own.lon) if dest is not None else math.inf
        zone = self._zone(st.flight.destination)
        approach = self._destination_facility("approach")
        if tuned == "departure" and self._leaving_departure(own, phase) and once("handoff_center"):
            center = self._center()
            self._sector, self._sector_since = center, t
            self._handoff(t, "departure.handoff_center", st.comms.tuned, center)
        elif tuned == "center" and to_go > APPROACH_HANDOFF_NM and (crossing := self._sector_crossing(own)) is not None:
            self._sector, self._sector_since = crossing, t
            self._handoff(t, "center.handoff_center", st.comms.tuned, crossing)
        elif tuned in ("center", "departure") and to_go <= APPROACH_HANDOFF_NM and zone.kind in ("B", "C", "CTR") \
                and approach is not None and st.comms.tuned != approach and once("handoff_approach"):
            self._handoff(t, "center.handoff_approach", st.comms.tuned, approach)
        elif to_go <= TERMINATE_NM and self._destination_facility("tower") is not None and once("vfr_terminated"):
            self._vfr_terminate(t, st.comms.tuned)
        return True

    # --- helpers -----------------------------------------------------------------------------------------

    def _destination_facility(self, controller: str) -> "Facility | None":
        dest = self.state.flight.destination
        return next((f for f in self.facilities if f.airport == dest and f.controller == controller), None)

    def _vfr_nearest(self, own: OwnshipState) -> str | None:
        airports = self.tracker.context_builder.airports
        if not airports:
            return None
        return min(airports, key=lambda icao: airports[icao].distance_nm(own.lat, own.lon))

    def _vfr_position(self, own: OwnshipState) -> Phrase:
        """ "12 miles south of Paine Field", from the nearest airport LocalTC knows."""
        icao = self._vfr_nearest(own)
        if icao is None:
            return Phrase("", "")
        geo = self.tracker.context_builder.airports[icao]
        place = self._airport_name(icao)
        miles = round(geo.distance_nm(own.lat, own.lon))
        if miles < 2:
            return Phrase(f"over {place}", f"over {place}")
        where = classes.bearing_words(geo.airport.lat, geo.airport.lon, own.lat, own.lon)
        spoken_miles = speech.number_words(miles) if miles < 100 else speech.digits(str(miles))
        return Phrase(f"{miles} miles {where} of {place}", f"{spoken_miles} miles {where} of {place}")
