"""Event types shared by every LocalTC component.

Every event carries ``t``: seconds since the session started, stamped by
whatever produced it. Consumers must use ``t`` (never the wall clock) so a
replayed session behaves exactly like the live one.

The ``tag`` of each class is written to recordings as ``"type"``. Renaming a
tag breaks old recordings, so treat tags as a file format.
"""

from typing import Literal, Union, get_args

import msgspec

from localtc.sim_api.airport import Airport


class Event(msgspec.Struct, frozen=True, kw_only=True, tag_field="type"):
    t: float


# --- Sim events (produced by a SimSource) -----------------------------------

XpdrMode = Literal["off", "standby", "test", "on", "alt", "ground"]


class OwnshipState(Event, tag="ownship_state"):
    lat: float
    lon: float
    alt_msl_ft: float
    alt_indicated_ft: float
    alt_agl_ft: float
    altimeter_inhg: float
    hdg_mag: float
    hdg_true: float
    ias_kt: float
    gs_kt: float
    vs_fpm: float
    on_ground: bool
    squawk: str
    xpdr_mode: XpdrMode
    com1_mhz: float
    com2_mhz: float
    xpdr_ident: bool = False
    com1_tx: bool = False
    com2_tx: bool = False
    com2_rx: bool = False  # COM2 being listened to (its receive switch): the other traffic heard on it too
    com1_type: str = ""
    com1_ident: str = ""
    gear_down: bool = True
    flaps_index: int = 0
    parking_brake: bool = False
    engine_running: bool = False
    # Added in Phase 1; defaults keep Phase 0 recordings loadable.
    on_runway: bool = False
    wind_dir_true: float = 0.0
    wind_kt: float = 0.0
    magvar: float = 0.0
    altimeter_setting_inhg: float = 0.0
    # Added in Phase 4 (ATIS and weather); None where a recording predates them.
    temperature_c: float | None = None  # outside air temperature at the aircraft
    visibility_m: float | None = None
    precip: int = 0  # AMBIENT PRECIP STATE bits: 2 none, 4 rain, 8 snow
    in_cloud: bool = False
    zulu_s: float | None = None  # sim time of day, seconds since 00:00Z
    # Fuel and weight; None where a recording predates them.
    fuel_lb: float | None = None  # total fuel on board
    fuel_flow_pph: float | None = None  # burn on engine 1, for an endurance estimate
    gross_weight_lb: float | None = None
    # For the ATIS (0.4); None / False where a recording predates them.
    precip_rate_mm: float | None = None  # AMBIENT PRECIP RATE, mm/h
    in_smoke: bool = False
    local_s: float | None = None  # the sim's local time of day where the aircraft is, seconds (0.6; None before)
    # With LocalTC's own radio (own_radio.py: COM1 above is LocalTC's): the aircraft's real radios, the one it transmits
    # on first. The network's client is on those. Empty without it (0.6.4).
    aircraft_mhz: tuple[float, ...] = ()

    @property
    def tx_radio(self) -> int:
        """The COM selected to transmit on: 1 unless the aircraft says it's COM2."""
        return 2 if self.com2_tx and not self.com1_tx else 1

    @property
    def tx_mhz(self) -> float:
        return self.com2_mhz if self.tx_radio == 2 else self.com1_mhz

    @property
    def network_mhz(self) -> float:
        """What VATSIM's or IVAO's client is on: the aircraft's own radio, which LocalTC's isn't with [atc] own_radio."""
        return self.aircraft_mhz[0] if self.aircraft_mhz else self.tx_mhz

    def mhz_of(self, radio: int) -> float:
        """A transmission's frequency: COM2 if it was on COM2, otherwise what's selected (a push-to-talk key says 1 for "the radio")."""
        return self.com2_mhz if radio == 2 else self.tx_mhz



class AircraftSystems(Event, tag="aircraft_systems"):
    """The cockpit's switches and settings the copilot checks and sets (``localtc.crew``): sent once a second while
    any of them changes. Read with key-event names the stock aircraft honour; an add-on may leave some at 0."""

    gear_pct: float = 0.0  # 0 up, 1 down and locked (in transit between)
    flaps_pct: float = 0.0  # trailing-edge flaps, 0-100
    flaps_positions: int = 0  # handle detents beyond "up"
    spoilers_pct: float = 0.0
    spoilers_armed: bool = False
    light_landing: bool = False
    light_taxi: bool = False
    light_strobe: bool = False
    light_beacon: bool = False
    light_nav: bool = False
    light_logo: bool = False
    ap_master: bool = False
    ap_heading: bool = False  # heading hold / HDG mode
    ap_nav: bool = False
    ap_approach: bool = False
    ap_altitude: bool = False
    ap_vs: bool = False
    ap_flc: bool = False  # flight level change / speed on pitch
    athr_armed: bool = False
    ap_heading_sel: float = 0.0  # the heading bug, degrees
    ap_altitude_sel: float = 0.0  # feet
    ap_altitude_sel_3: float = 0.0  # the same, index 3: the FCU of the A32NX-based aircraft (Headwind A330)
    ap_speed_sel: float = 0.0  # knots
    ap_vs_sel: float = 0.0  # feet per minute
    com1_standby_mhz: float = 0.0
    radio_height_ft: float = 0.0
    battery: bool = False
    engines_running: int = 0  # how many
    mach: float = 0.0
    # The aircraft's own numbers and warnings, for the copilot's callouts (a separate request: 0 / False where the sim
    # or an add-on doesn't give them).
    vs0_kt: float = 0.0  # stall speed, landing configuration
    vs1_kt: float = 0.0  # stall speed, clean
    takeoff_kt: float = 0.0  # the design takeoff (rotation) speed
    vmo_kt: float = 0.0  # the design cruise speed limit (VC)
    stall_warning: bool = False
    overspeed_warning: bool = False
    loc_received: bool = False  # NAV1 has a localizer signal
    gs_received: bool = False
    loc_deviation: int = 0  # -127..127, to 10: full scale is off the needle
    gs_deviation: int = 0
    # Since 0.4 (a third request, so a name an aircraft doesn't know costs only these): the load factor for turbulence,
    # ice and anti-ice, the autobrake and the reversers. -1 / 0 / False where not given.
    g_force: float = 1.0
    ice_pct: float = 0.0  # structural ice, 0-100
    anti_ice: bool = False  # engine anti-ice (engine 1) or the wing de-ice switch
    autobrake: int = -1  # the autobrake switch position (what each means is per aircraft: crew/profiles); -1 unknown
    autobrake_active: bool = False
    reverser_pct: float = 0.0  # the most deployed reverser
    jet: bool = False  # turbine engines (ENGINE TYPE 1): reversers expected
    piston: bool = False  # piston engines (ENGINE TYPE 0): a light aircraft, none of an airliner's routine
    seatbelt: bool = False  # the seatbelt sign's switch
    apu_pct: float = 0.0  # the APU's speed, 0-1 (running: about 1)


class AircraftIdentity(Event, tag="aircraft_identity"):
    title: str = ""
    atc_id: str = ""
    airline: str = ""
    flight_number: str = ""
    atc_type: str = ""
    atc_model: str = ""


class TrafficTarget(msgspec.Struct, frozen=True, kw_only=True):
    object_id: int
    atc_id: str = ""
    airline: str = ""
    flight_number: str = ""
    atc_model: str = ""
    lat: float
    lon: float
    alt_ft: float
    hdg_true: float
    gs_kt: float
    on_ground: bool
    gear: float = 1.0  # how far out its gear is, 0 to 1


class TrafficSnapshot(Event, tag="traffic_snapshot"):
    targets: tuple[TrafficTarget, ...] = ()


class TrafficFlight(msgspec.Struct, frozen=True, kw_only=True):
    """What the sim's own AI says of one of its aircraft (MSFS 2020 and 2024): its model, where it's flying from and
    to, what it's doing (``state``: "STATE_SLEEP", "STATE_PUSH_BACK_BEGIN", "STATE_TAXI_FOR_TAKEOFF",
    "STATE_TAXI_ONTO_RUNWAY", "STATE_TAKEOFF", "STATE_ENROUTE_AS_FILED", "STATE_LANDING", "STATE_LANDING_ROLLOUT",
    "STATE_TAXI_TO_PARKING", "STATE_SUPPORT_POSTFLIGHT" ...), the runway and stand it was given ("27", "Gate 22E,
    GATE med, AAL,BAW,IBE": the stand's airlines after it), whether it's a heavy, the frequency its radio is on (the
    controller it's talking to: 121.8 taxiing, 123.9 lining up) and its squawk. Read at KMIA with the sim's traffic
    on, 2026-12-08."""

    object_id: int
    title: str = ""
    origin: str = ""
    destination: str = ""
    state: str = ""
    runway: str = ""
    parking: str = ""
    heavy: bool = False
    com_mhz: float = 0.0
    squawk: int = 0
    departs_t: float | None = None  # when it's due off its stand (session time), asleep at the gate; None: not known
    livery: str = ""  # LocalTC's own traffic (``LocalTrafficFlights``): the livery it's drawn with


class TrafficDetails(Event, tag="traffic_details"):
    """The sim's AI aircraft whose details changed since the last of these (``TrafficFlight``), asked every few
    seconds: kept by object id until it's gone from the traffic. Only what changed is sent, so a long flight's
    recording doesn't carry them again every second."""

    flights: tuple[TrafficFlight, ...] = ()


LifecycleKind = Literal[
    "sim_start", "sim_stop", "paused", "unpaused", "flight_loaded", "aircraft_loaded", "crashed"
]


class SimLifecycle(Event, tag="sim_lifecycle"):
    kind: LifecycleKind
    detail: str = ""


class ConnectionStatus(Event, tag="connection_status"):
    connected: bool
    detail: str = ""


class AirportData(Event, tag="airport_data"):
    airport: Airport


class WeatherReport(Event, tag="weather_report"):
    """An airport's latest real observation (its METAR, from aviationweather.gov): the weather ATC gives for an airport
    the aircraft is far from. The sim only gives the weather where the aircraft is. Recorded, so a replay decides
    with the report the flight had."""

    icao: str
    raw: str = ""  # the METAR as published
    observed: str = ""  # "1553Z"
    wind_dir_true: float | None = None  # None: variable (VRB) or calm
    wind_kt: float = 0.0
    gust_kt: float | None = None
    visibility_sm: float | None = None
    altimeter_inhg: float | None = None
    temperature_c: float | None = None
    dewpoint_c: float | None = None


class PilotReport(msgspec.Struct, frozen=True, kw_only=True):
    """One pilot report (PIREP or AIREP): where, at what level, and the ride, icing and cloud tops it gives."""

    lat: float
    lon: float
    alt_ft: int
    turbulence: str = ""  # NEG, LGT, LGT-MOD, MOD, MOD-SEV, SEV, EXTRM ("" not reported)
    icing: str = ""  # the same scale, TRC as well
    tops_ft: int | None = None  # the cloud tops reported
    aircraft: str = ""  # its type designator
    age_min: float = 0.0  # how old it was when fetched
    raw: str = ""
    own: bool = False  # this flight's own report, to ATC


class PilotReports(Event, tag="pilot_reports"):
    """The pilot reports around the flight (aviationweather.gov's public PIREP feed), and this flight's own: what ATC
    answers a ride question from. Recorded, so a replay hears the same reports."""

    area: str  # the airport they're around
    reports: tuple[PilotReport, ...] = ()


class AtisReport(Event, tag="atis_report"):
    """An airport's real ATIS, as published (the FAA's digital ATIS, from atis.info; elsewhere the airport's D-ATIS from
    ATIS.guru): used with ``[atc] atis_source`` "real" or "hybrid". Recorded, so a replay hears the ATIS the
    flight had."""

    icao: str
    letter: str
    text: str  # as published
    kind: str = "both"  # both, arrival, departure
    zulu: str = ""  # "1756"
    source: str = ""  # "": the FAA's digital ATIS; "atis.guru"; "vatsim": a VATSIM controller's (older recordings)


class NoticeItem(msgspec.Struct, frozen=True, kw_only=True):
    """One real NOTAM ATC can work to: a runway or taxiway closed, an ILS or its glide path, approach lights or a
    navaid out, birds (``atc_core.atis.operations.Notice``'s kinds), with the NOTAM's own words."""

    kind: str
    subject: str = ""
    id: str = ""  # "A1234/26"
    text: str = ""
    detail: str = ""  # a taxiway closed between two points ("A/B"), a shortened runway's feet left ("7000")


class NoticesReport(Event, tag="notices_report"):
    """An airport's real NOTAMs (the FAA's NOTAM API), as the ATIS and ATC work to them: in place of the notices
    LocalTC draws for an airport, never mixed with them. Recorded, so a replay has the NOTAMs the flight had."""

    icao: str
    notices: tuple[NoticeItem, ...] = ()
    source: str = ""
    count: int = 0  # all the NOTAMs in force there (most are nothing ATC works to: a crane, a stand)


class OpsSnapshot(Event, tag="ops_snapshot"):
    """Real-world data as the flight had it, for the replay: ``kind`` (taf, sigmets, notams, tfrs, airspace, radar,
    briefing), ``key`` (an airport or a region), where from, when it was got and until when it's current, and the
    data itself (JSON)."""

    kind: str
    key: str = ""
    source: str = ""
    got: float = 0.0
    expires: float = 0.0
    stale: bool = False
    data: str = ""


class TerrainGrid(Event, tag="terrain_grid"):
    """The highest ground in each square of a grid around a place (the app's terrain tiles), for the ATC's minimum
    altitudes: ``ft`` row by row from the south-west corner (``lat0``, ``lon0``), each cell ``dlat`` by ``dlon``
    degrees, -1 where it isn't known. Recorded, so a replay's ATC has the same ground."""

    lat0: float
    lon0: float
    dlat: float
    dlon: float
    rows: int
    cols: int
    ft: tuple[int, ...] = ()
    source: str = ""


class OnlineController(msgspec.Struct, frozen=True, kw_only=True):
    """A controller connected to an online network (VATSIM or IVAO): ``kind`` DEL, GND, TWR, APP, CTR or FSS, where
    they are and how far their frequency reaches (``range_nm``: the network's, or one for their kind)."""

    callsign: str  # LIRF_TWR, EGTT_N_CTR
    frequency_mhz: float
    kind: str
    lat: float
    lon: float
    range_nm: float = 0.0
    name: str = ""  # the position's spoken name where the network gives one ("Roma Radar")


class OnlineAtc(Event, tag="online_atc"):
    """The controllers online on ``network`` (vatsim, ivao) around the flight and its route, as fetched (about once a
    minute): ATC stays quiet while COM1 is on one of theirs that covers the aircraft (``atc_core.online``)."""

    network: str
    controllers: tuple[OnlineController, ...] = ()
    error: str = ""  # why the network wasn't reached ("" fine): the last list known is kept


class AtcOperations(Event, tag="atc_operations"):
    """What ATC is working the flight to beyond the clearances, as structured state for the app's and the
    companion's maps and the replay (JSON in ``data``): the conditions on its clearances (``atc_core.conditions``),
    a hold and the sequence (``atc_core.holds``), route amendments and deviations, the terrain minimum around it."""

    data: str = ""


class ChecklistState(Event, tag="checklist_state"):
    """A checklist the copilot is reading: started, waiting for the captain's answer, held on an item the aircraft
    shows wrong, an item skipped, paused, resumed, completed. ``data``: the whole checklist as it stands (JSON: each
    line's challenge, response and result), for the app's and the companion's checklist view and the replay."""

    checklist: str  # its id ("before_start")
    name: str = ""
    status: str = ""
    index: int = 0
    source: str = ""  # where the checklist is from ("Airbus A320 family normal checklist (QRH)")
    data: str = ""


class NearbyAirport(msgspec.Struct, frozen=True, kw_only=True):
    icao: str
    lat: float
    lon: float
    elev_ft: float = 0.0


class NearbyAirports(Event, tag="nearby_airports"):
    """The airports the sim knows around the aircraft, nearest first: where ATC looks for a diversion."""

    airports: tuple[NearbyAirport, ...] = ()


class ArrivalLeg(msgspec.Struct, frozen=True, kw_only=True):
    """A fix on an arrival (STAR) and what's published there: an altitude ("at", "above", "below", "between") and a
    speed. ``transition``: "" the common part, else the runway ("RW16L") or enroute transition it's on."""

    fix: str
    lat: float | None = None
    lon: float | None = None
    altitude: str = ""  # "", at, above, below, between
    alt1_ft: int = 0  # at, at or above, at or below; the top of a "between"
    alt2_ft: int = 0  # the bottom of a "between"
    speed_kt: int = 0  # 0: none
    transition: str = ""


class ArrivalProcedure(msgspec.Struct, frozen=True, kw_only=True):
    """One of an airport's arrivals (STARs) in the sim's navdata: its name and legs, each with its transition."""

    name: str
    legs: tuple[ArrivalLeg, ...] = ()


class ArrivalData(Event, tag="arrival_data"):
    """An arrival procedure's legs, from the sim's navdata: the copilot checks its altitude and speed restrictions.
    ``legs`` empty: the sim has no such arrival (or nothing published on it). ``others``: every arrival at the airport
    (ATC gives the one for the runway in use when the filed one doesn't go to it)."""

    airport: str
    name: str
    legs: tuple[ArrivalLeg, ...] = ()
    others: tuple[ArrivalProcedure, ...] = ()


class DepartureLeg(msgspec.Struct, frozen=True, kw_only=True):
    """A leg of a SID as the navdata has it: its ARINC 424 type ("VA" a heading to an altitude, "VM" a heading flown until
    vectored, "DF" direct to a fix, "TF" a track between fixes ...), the fix it ends at, the altitude published there
    (as ``ArrivalLeg``'s), its course (magnetic, degrees) and the transition it's on ("RW21L" a runway's, a name an
    enroute one's, "" the common part)."""

    kind: str
    fix: str = ""
    lat: float | None = None
    lon: float | None = None
    altitude: str = ""  # "", at, above, below, between
    alt1_ft: int = 0
    alt2_ft: int = 0
    course_deg: float = 0.0
    transition: str = ""


class DepartureProcedure(msgspec.Struct, frozen=True, kw_only=True):
    """A SID: the runways it's flown from ("15", "24R"; none listed: any), its enroute transitions and the fixes on it;
    ``legs`` each leg, in the order flown (a runway's transition, the common part, the enroute transitions)."""

    name: str
    runways: tuple[str, ...] = ()
    enroute: tuple[str, ...] = ()
    fixes: tuple[str, ...] = ()
    legs: tuple[DepartureLeg, ...] = ()


class ApproachFix(msgspec.Struct, frozen=True, kw_only=True):
    ident: str
    lat: float | None = None
    lon: float | None = None


class ApproachRoute(msgspec.Struct, frozen=True, kw_only=True):
    """An instrument approach with its transitions (each the fixes from where it starts, its IAF, to the final) and its
    final approach legs, from the sim's navdata."""

    kind: str  # ils, rnav, ... (sim_bridge.facilities.APPROACH_KINDS)
    runway: str = ""
    suffix: str = ""
    transitions: tuple[tuple[ApproachFix, ...], ...] = ()
    final: tuple[ApproachFix, ...] = ()


class ApproachesData(Event, tag="approaches_data"):
    """An airport's instrument approaches and their transitions, from the sim's navdata."""

    airport: str
    approaches: tuple[ApproachRoute, ...] = ()


class DeparturesData(Event, tag="departures_data"):
    """An airport's departure procedures, from the sim's navdata."""

    airport: str
    departures: tuple[DepartureProcedure, ...] = ()


# --- Radio events (produced by LocalTC itself, published on the bus) --------


class PttPressed(Event, tag="ptt_pressed"):
    radio: int = 1


class PttReleased(Event, tag="ptt_released"):
    radio: int = 1
    audio_ref: str | None = None  # path relative to the recording directory


class Transcript(Event, tag="transcript"):
    text: str  # "" when push-to-talk carried no speech
    radio: int = 1
    confidence: float | None = None  # speech-to-text confidence, 0-1
    audio_ref: str | None = None
    stt_ms: float = 0.0  # speech-to-text time
    source: str = ""  # voice, typed, copilot, or "" (older recordings, scripts)
    # The language it was said in, as speech-to-text heard it ("en", "fr"); "": not told (typed, older recordings).
    language: str = ""


# --- The intercom: the pilot and the copilot (produced by localtc.crew and the voice input) ---------------


class IntercomPressed(Event, tag="intercom_pressed"):
    """The intercom key went down: the pilot talking to the copilot, not on the radio. ``to`` "cabin": the cabin's key."""

    to: str = ""


class IntercomReleased(Event, tag="intercom_released"):
    audio_ref: str | None = None
    to: str = ""


class IntercomHeard(Event, tag="intercom_heard"):
    """What the pilot said to the copilot, or with ``to`` "cabin" to the cabin crew. ``source``: voice, or typed (the
    app's crew box)."""

    text: str
    confidence: float | None = None
    audio_ref: str | None = None
    stt_ms: float = 0.0
    source: str = "voice"
    to: str = ""


class CrewSpeech(Event, tag="crew_speech"):
    """The copilot speaking on the intercom. ``kind``: reply, done, refused, confirm, alert (what it is, for the log)."""

    text: str
    spoken: str = ""  # the words for speech, if they differ from the text ("flaps one plus F")
    kind: str = "reply"
    language: str = ""  # said in the pilot's language ("de"), not English: a voice of that language speaks it


REPEATED = "-"  # CabinSpeech.summary: the announcement just made, in the airline's other language


class CabinSpeech(Event, tag="cabin_speech"):
    """A cabin crew member speaking (crew.cabin): ``channel`` "pa" on the address system to the passengers, or
    "interphone" on the handset to the flight deck. ``chime`` the chime before it ("pa", "call"; "" none)."""

    text: str
    speaker: str  # the crew member ("Claire"), each a person of their own
    channel: str = "pa"
    chime: str = ""
    sex: str = "F"
    locale: str = ""  # their English ("fr-FR": a French crew speaking English)
    language: str = ""  # said in another language ("fr"): a voice of that language speaks it
    spoken: str = ""  # the words for speech, if they differ from the text
    summary: str = ""  # the radio log's few words for an announcement ("Safety briefing"; REPEATED: said again in another language)


class CabinIncident(Event, tag="cabin_incident"):
    """A problem in the cabin (crew.cabin_incidents), each step recorded: ``stage`` reported, decided (the captain's
    ``decision``: continue, assist, divert, escalate), update, resolved (with its ``outcome``). ``why``: what made it come up
    on this flight. ``delay_s``: what it costs the boarding. Heard by ATC and Airport Ops."""

    incident: str
    kind: str  # medical, unruly, smoke, suspicious, lavatory, gate_assist
    severity: str = ""
    stage: str = "reported"
    decision: str = ""
    outcome: str = ""
    why: str = ""
    phase: str = ""
    delay_s: float = 0.0
    airborne: bool = True


class TurnaroundState(Event, tag="turnaround_state"):
    """The turnaround's timeline as JSON (turnaround_plan.Turnaround.to_json), for the EFB and the replay."""

    data: str = ""


class RampSpeech(Event, tag="ramp_speech"):
    """The ground crew speaking (localtc.ground): ``channel`` "radio" on the ramp's frequency, or "interphone", the headset
    to the flight deck."""

    text: str
    speaker: str = "Ramp"
    channel: str = "interphone"
    sex: str = "M"
    locale: str = ""  # their English
    spoken: str = ""  # the words for speech, if they differ from the text
    language: str = ""  # said in the pilot's language ("de"): a voice of that language speaks it


class GroundServiceState(msgspec.Struct, frozen=True):
    id: str
    name: str = ""
    state: str = "available"
    waiting: bool = False
    status: str = ""


class GroundStatus(Event, tag="ground_status"):
    """How the turnaround stands, for the app and the phone: who's doing the work ("gsx", "standalone", "" nobody), and
    each service."""

    provider: str = ""
    connected: bool = False
    services: tuple[GroundServiceState, ...] = ()
    parking: str = ""


class CabinSound(Event, tag="cabin_sound"):
    """The cabin's other sounds: ``sound`` chime (``detail`` its kind: seatbelt, pa, call), music (on), music_stop,
    music."""

    sound: str
    detail: str = ""
    seed: int = 0  # the same music for the same flight


class CrewAction(Event, tag="crew_action"):
    """Something the copilot did in the cockpit, or wouldn't do: ``outcome`` sent (the sim was told), done (the sim
    shows it), failed (it didn't take), refused (unsafe), confirm (waiting for the pilot's "confirm")."""

    action: str  # gear_down, flaps, landing_lights, ap_altitude, squawk, ...
    outcome: str
    value: str = ""  # "2", "on", "10000"
    detail: str = ""


class CopilotEvent(Event, tag="copilot_event"):
    """What the copilot made of something and did about it, for the record and the replay: ``kind`` heard (an
    utterance and how it was read), asked (a confirmation or "did you mean"), done, cancelled (a queued call or action
    dropped, and why), expired, held, failed, recovered, error. ``utterance``: the id of the words it's about."""

    kind: str
    detail: str = ""
    utterance: str = ""
    act: str = ""  # command, question, report, correction, negation, acknowledgement, answer, radio, chat, unclear
    action: str = ""  # the command or call concerned
    generation: int = 0  # the flight it belongs to (a new flight or a reconnect starts the next)


class AtcTransmission(Event, tag="atc_transmission"):
    station: str  # spoken station name, e.g. "Paine Tower"
    frequency_mhz: float
    text: str  # display text
    audio_ref: str | None = None
    controller: str = ""  # clearance, ground, tower, departure, center, approach
    instruction_id: str | None = None  # phraseology template id
    spoken: str = ""  # text normalized for speech synthesis
    worded_by: str = ""  # "template" or "model" (the language model's words for it); "": before this was recorded
    # The controller's manner, for the voice ("tower:hurried", ":busy" on a busy frequency): atc_core.personality.
    manner: str = ""
    locale: str = ""  # the region's English, for the voice ("en-GB", "en-AU"); "": none in particular (region.accent)
    language: str = ""  # said in the pilot's own language ("fr"), not English: a voice of that language speaks it


# --- ATC core events (produced by localtc.atc_core) -------------------------


class PhaseChanged(Event, tag="phase_changed"):
    previous: str | None
    phase: str
    reason: str = ""


class ReadbackEvaluated(Event, tag="readback_evaluated"):
    instruction_id: str
    status: str  # correct, incorrect, incomplete, no_match
    missing: tuple[str, ...] = ()
    mismatched: dict[str, str] = {}  # element -> what the pilot said
    heard: str = ""  # the pilot's words with the frequency ATC took in them as it's written ("Tower on 118.775"), if changed


class RadioTuned(Event, tag="radio_tuned"):
    """COM1 changed frequency; says which ATC facility (if any) works it."""

    frequency_mhz: float
    radio: int = 1
    controller: str | None = None
    station: str | None = None


class AtcAlert(Event, tag="atc_alert"):
    kind: str  # runway_incursion, takeoff_without_clearance, emergency, ...
    detail: str = ""


class AtcThinking(Event, tag="atc_thinking"):
    """A controller working out an answer (the language model has the pilot's call): the app shows it, nothing
    is said. ``busy`` False when the answer is out, or there won't be one."""

    station: str
    frequency_mhz: float
    busy: bool = True


class LlmExchange(Event, tag="llm_exchange"):
    """One call to the local language model, recorded so a replay reproduces it without the model.

    ``key`` identifies the request (model, prompts, schema); replay looks the response up by it.
    """

    purpose: str  # "understand" or "phrase"
    model: str
    key: str
    prompt: str  # the final user message; the system prompt and examples are fixed per LocalTC version
    response: str  # raw model output, "" on timeout or error
    outcome: str  # used, invalid, rejected, timeout, error, recorded_miss
    detail: str = ""  # why it was invalid or rejected, or the error
    trigger: str = ""  # why the model was asked (see atc_core.llm.triggers)
    latency_ms: float = 0.0
    attempt: int = 1


class AtcDecision(Event, tag="atc_decision"):
    """How ATC came to its answer to one pilot transmission, kept apart: what the grammar read, what the language
    model read (after the checks), which reading the engine acted on, what it decided, who worded the reply, and
    why anything the model gave wasn't used. The ``LlmExchange`` events before it have the raw answers."""

    pilot: str  # what the pilot said
    mode: str = ""  # [llm] mode: scripted, semi, mostly_llm, llm, off
    trigger: str = ""  # why the grammar's reading alone wasn't enough (atc_core.llm.triggers); "" none
    grammar: str = ""  # the grammar's reading: "request ready_to_taxi atis=B", "readback correct", "unknown"
    model: str = ""  # the model's checked reading ("" not asked, or nothing usable)
    used: str = ""  # the reading acted on: "grammar" or "model"
    decision: str = ""  # the replies decided, as template ids ("ground.taxi, common.info"); "" nothing said
    wording: str = ""  # who words each reply, in the same order: "template" or "model"
    fallback: str = ""  # what of the model's wasn't used, and why ("" all of it was, or it wasn't asked)


class FlightArrived(Event, tag="flight_arrived"):
    """Parked at a gate or stand at the destination after landing, the taxi in over: the flight is done (the session
    stops on it when [session] auto_stop_at_gate says to). Once a flight."""

    airport: str  # ICAO
    gate: str  # "Gate B25", "Parking 3", or "parking"


class AtisBroadcast(Event, tag="atis_broadcast"):
    """An airport's ATIS, sent when the pilot tunes its frequency and again whenever the letter changes."""

    airport: str
    station: str  # "Phoenix Sky Harbor"
    frequency_mhz: float
    letter: str
    text: str
    spoken: str
    # The same broadcast worded a little differently for each time round the loop (0.4); () reads ``spoken`` each time.
    variants: tuple[str, ...] = ()
    locale: str = ""  # the region's English, for the voice
    source: str = ""  # where it's from and how old ("real ATIS 1756Z", "METAR 1753Z", "simulator, observed 2 min ago")
    # The radio it's heard on: 1 the one transmitting, 2 COM2 listened to while transmitting on COM1. An empty broadcast
    # (no ``spoken``) on 2: COM2 has left that ATIS, and it's no longer heard.
    radio: int = 1


class RadioChatter(Event, tag="radio_chatter"):
    """Somebody else on the frequency: another aircraft, or ATC talking to it. Background radio, generated
    (atc_core/chatter.py), with nothing behind it and nothing for the pilot to answer."""

    station: str  # the controller's station ("Montreal Tower")
    frequency_mhz: float
    speaker: str  # "atc" or "pilot"
    callsign: str  # the other aircraft, as said ("Westjet 452")
    text: str
    spoken: str = ""
    controller: str = ""  # tower, ground, ... (the controller's manner of speaking)
    locale: str = ""  # the region's English, for the voices
    ident: str = ""  # the other aircraft's callsign as filed ("RYR123"), for its airline's colour in the log
    radio: int = 1  # heard on COM1, or on COM2 being monitored


class SessionNote(Event, tag="session_note"):
    """A note the pilot added to the recording (the app's dev mode): "ATC should have cleared me here"."""

    text: str


# --- LocalTC's traffic (localtc.traffic): only with [traffic] enabled ------------------------------------------------


class TrafficIdentity(Event, tag="traffic_identity"):
    """Who an AI aircraft is and where it's going, as the sim's AI has it: its model and livery (to put the same one
    back), its origin and destination, and its AI state ("taxi", "takeoff", "sleep" ...). Asked every few seconds."""

    object_id: int
    title: str = ""
    livery: str = ""
    origin: str = ""
    destination: str = ""
    state: str = ""


class LocalTrafficFlights(Event, tag="local_traffic_flights"):
    """LocalTC's own traffic as it flies it, for the Live Map's card: each aircraft's model and livery, where it's
    flying from and to, what it's doing (in the sim AI's state words, ``TrafficFlight.state``), its runway, stand and
    squawk. Sent on only when one changes (``gone``: the ones taken away since)."""

    flights: tuple[TrafficFlight, ...] = ()
    gone: tuple[int, ...] = ()


class AiObjectAssigned(Event, tag="ai_object_assigned"):
    """The sim's answer to an aircraft LocalTC created: its object id (``SpawnAiAircraft.request_id``)."""

    request_id: int
    object_id: int


class AiParkedBySim(Event, tag="ai_parked_by_sim"):
    """Where the sim's ATC parked one of LocalTC's aircraft (``SpawnAiAircraft`` kind "parked_atc", MSFS 2024): the
    stand it picked, whose jetway comes to it there. ``by_sim`` False: the sim couldn't (MSFS 2020: it's "parked" where
    LocalTC meant it to be, with no jetway)."""

    request_id: int
    object_id: int
    lat: float
    lon: float
    hdg: float
    by_sim: bool = True


class AiGround(Event, tag="ai_ground"):
    """The sim's own ground under one of LocalTC's aircraft coming down to land or rolling on a runway: what it lands
    on (the airport data's runway height can be tens of feet off it), and how high the model sits on its wheels."""

    object_id: int
    ground_ft: float
    rest_ft: float


class ModelList(Event, tag="model_list"):
    """The aircraft models and liveries installed (MSFS 2024's EnumerateSimObjectsAndLiveries; MSFS 2020's titles
    from its packages, the livery empty): (title, livery)."""

    models: tuple[tuple[str, str], ...] = ()


class AircraftInputEvents(Event, tag="aircraft_input_events"):
    """The user aircraft's input events by name ("LIGHTING_LANDING_1"), listed once per aircraft: what its
    copilot profile can move them by (``[actions.x] input``), and what ``localtc debug aircraft`` writes out."""

    names: tuple[str, ...] = ()


class AircraftVars(Event, tag="aircraft_vars"):
    """Variables the copilot's profile reads (``WatchVars``): an add-on's own switch positions and windows, by name
    ("L:VC_GEAR_Lever"), whatever the sim's standard variables say."""

    values: dict[str, float] = {}


class SimFrameRate(Event, tag="sim_frame_rate"):
    """The sim's frames per second, the average of the last few seconds: LocalTC's traffic keeps to what it can draw."""

    fps: float


class TrafficControlStatus(Event, tag="traffic_control_status"):
    """What LocalTC's traffic is doing, for the app and the log: the real flights it's flying in the sim (``live``),
    the aircraft it parked at the gates (``parked``, ``static`` of them only there to fill a stand, the rest real ones
    at their gates), and the sim's own traffic still around (``native``: it should be off while LocalTC's is on)."""

    mode: str  # off, on
    source: str = ""  # where the live positions come from ("adsb.lol"), "" while none has answered
    live: int = 0
    parked: int = 0
    static: int = 0
    native: int = 0
    fsltl: bool = False
    # How many light aircraft, turboprop and business jet types anything installed draws: 0, the GA ramps stay empty
    # (said in Settings); -1 not known yet
    light_models: int = -1
    note: str = ""  # a problem, said plainly ("MSFS's own traffic is on: ...")
    recent: tuple[str, ...] = ()  # what it did last, newest first: "Delta 123 told to go around: you're on 28C"
    # The ground vehicles driving about the user's airport, for the Live Map: (name, lat, lon, heading) ("Ops 2")
    vehicles: tuple[tuple[str, float, float, float], ...] = ()


SimEvent = Union[OwnshipState, AircraftIdentity, TrafficSnapshot, TrafficDetails, SimLifecycle, ConnectionStatus, AirportData,
                 NearbyAirports, AircraftSystems, ArrivalData, DeparturesData, ApproachesData, TrafficIdentity, AiObjectAssigned, AiParkedBySim, AiGround, ModelList,
                 TrafficControlStatus, LocalTrafficFlights, AircraftInputEvents, WeatherReport, PilotReports, AtisReport, AircraftVars, NoticesReport,
                 OpsSnapshot, TerrainGrid, SimFrameRate, OnlineAtc]
RadioEvent = Union[PttPressed, PttReleased, Transcript, AtcTransmission]
AtcEvent = Union[PhaseChanged, ReadbackEvaluated, AtcAlert, RadioTuned, LlmExchange, AtisBroadcast, RadioChatter,
                 AtcThinking, AtcDecision, FlightArrived, AtcOperations]
AppEvent = Union[SessionNote]
CrewEvent = Union[CabinIncident, TurnaroundState, IntercomPressed, IntercomReleased, IntercomHeard, CrewSpeech, CrewAction, CopilotEvent,
                  ChecklistState, CabinSpeech, CabinSound, RampSpeech, GroundStatus]
BusEvent = Union[SimEvent, RadioEvent, AtcEvent, AppEvent, CrewEvent]

SIM_EVENT_TYPES: tuple[type, ...] = get_args(SimEvent)
RADIO_EVENT_TYPES: tuple[type, ...] = get_args(RadioEvent)
ATC_EVENT_TYPES: tuple[type, ...] = get_args(AtcEvent)
APP_EVENT_TYPES: tuple[type, ...] = get_args(AppEvent)
CREW_EVENT_TYPES: tuple[type, ...] = get_args(CrewEvent)
BUS_EVENT_TYPES: tuple[type, ...] = SIM_EVENT_TYPES + RADIO_EVENT_TYPES + ATC_EVENT_TYPES + APP_EVENT_TYPES + CREW_EVENT_TYPES


def event_type(event: Event) -> str:
    """The recording tag for an event, e.g. ``"ownship_state"``."""
    return type(event).__struct_config__.tag


class SessionInfo(msgspec.Struct, frozen=True, kw_only=True):
    source_kind: Literal["live", "replay"]
    sim_product: str = ""  # "MSFS 2024" or "MSFS 2020"
    sim_version: str = ""
    simconnect_version: str = ""
    recording: str | None = None  # set by replay sources
