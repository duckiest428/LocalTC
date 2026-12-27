"""``SimConnectSource``: the live MSFS bridge (2020 or 2024, whichever answers) behind the ``SimSource`` interface.

A dedicated thread owns the SimConnect handle. It sends requests on a fixed
schedule, drains ``GetNextDispatch``, and hands decoded events to the asyncio
loop with ``call_soon_threadsafe``. If the sim isn't running or quits, the
thread reconnects with back-off and reports ``ConnectionStatus`` events.
"""

import asyncio
import logging
import math
import queue
import re
import struct
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from typing import Any, Protocol

from msgspec.structs import replace

from localtc.config import LiveConfig
from localtc.sim_api import (
    AircraftInputEvents,
    AircraftSystems,
    AirportData,
    BusEvent,
    ConnectionStatus,
    NearbyAirport,
    NearbyAirports,
    SessionClock,
    SessionInfo,
    RequestAirportData,
    RequestApproaches,
    RequestDepartures,
    RequestArrival,
    SendSimEvent,
    SetInputEvent,
    TurnKnob,
    ClickSequence,
    WatchVars,
    AircraftVars,
    AiTrack,
    AiLights,
    GroundMarks,
    SetAiVar,
    NudgeVar,
    SpawnAiAircraft,
    SpawnVehicle,
    RemoveAiAircraft,
    EnumerateModels,
    AiObjectAssigned,
    AiGround,
    AiParkedBySim,
    ModelList,
    TrafficIdentity,
    TrafficDetails,
    TrafficFlight,
    OwnshipState,
    SelectRadio,
    SetComFrequency,
    SetSimVar,
    SimCommand,
    SimFrameRate,
    SimLifecycle,
    TrafficSnapshot,
    TrafficTarget,
)
from localtc.sim_bridge import definitions as defs
from localtc.sim_bridge import approaches, arrivals, departures, facilities
from localtc.sim_bridge.knob import KnobTurn
from localtc.sim_bridge.traffic_speed import TrafficSpeeds
from localtc.sim_bridge.motion import Track
from localtc.sim_bridge.dll import SimConnectError
from localtc.sim_bridge.wire import make_client
from localtc.sim_bridge.protocol import (
    AssignedObject,
    InputEventList,
    ModelLivery,
    EVENT_FLAG_GROUPID_IS_PRIORITY,
    GROUP_PRIORITY_HIGHEST,
    OBJECT_ID_USER,
    PAUSE_FLAGS,
    AirportList,
    DataType,
    FACILITY_IDS,
    EventInfo,
    FrameInfo,
    ExceptionInfo,
    FacilityData,
    FacilityDataEnd,
    FacilityListType,
    ObjectData,
    OpenInfo,
    Period,
    ProtocolError,
    QuitInfo,
    Recv,
    RecvId,
    RequestFlag,
    SimObjectType,
    parse_message,
)

log = logging.getLogger(__name__)

DEF_OWNSHIP, DEF_IDENTITY, DEF_TRAFFIC, DEF_AIRCRAFT, DEF_AIRCRAFT_EXTRA, DEF_FACILITY_AIRPORT = 1, 2, 3, 4, 5, 10
DEF_AIRCRAFT_MORE, DEF_FACILITY_ARRIVALS = 6, 11
DEF_FACILITY_DEPARTURES = 12
DEF_FACILITY_APPROACHES = 13
REQ_OWNSHIP, REQ_IDENTITY, REQ_TRAFFIC, REQ_AIRPORT_LIST, REQ_AIRCRAFT, REQ_AIRCRAFT_EXTRA = 1, 2, 3, 4, 5, 6
REQ_AIRCRAFT_MORE = 7
REQ_INPUT_EVENTS = 8
REQ_TRAFFIC_IDENT, REQ_TRAFFIC_LIVERY, REQ_MODELS, REQ_AI_REMOVE = 9, 10, 11, 12
DEF_TRAFFIC_IDENT, DEF_TRAFFIC_LIVERY = 12, 13
DEF_AI_MOVE, DEF_AI_GROUND, REQ_AI_GROUND = 14, 15, 15  # LocalTC's traffic: moved, and the ground under it
DEF_TRAFFIC_FLIGHT, REQ_TRAFFIC_FLIGHT = 16, 16  # what the sim's AI says of each aircraft (TrafficDetails)
REQ_AI_STAND = 17  # where the sim's ATC parked one of LocalTC's (read through DEF_AI_MOVE)
TRAFFIC_FLIGHT_EVERY_S = 5.0
AI_GROUND_EVERY_S = 0.5  # the ground under each of them taxiing, asked this often
AI_GROUND_FAR_S, AI_GROUND_NEAR_NM = 2.0, 1.5  # ... further off than this: seldom
AI_GROUND_HIGH_S = 10.0  # ... and under one coming down, still high up
AI_ROLL_KT = 40.0  # this fast on the ground: landing or taking off, the ground under it told to the traffic too
AI_GROUND_TRUE_NM = 0.5  # asked with the user this near: the ground as it's seen, not asked again
AI_REST_FT = (1.0, 60.0)  # a model's height on its wheels, read as the sim made it: believed in this range
AI_REST_WAIT_S = 3.0  # ... waited for this long at most before it's moved
# Its nose wheel turned as it steers (-16383 left to 16383 right, full lock at STEER_LOCK_DEG): the sim's own steering,
# and the rudder pedals a little with it. ("Does the traffic's nose gear not turn?")
AI_STEER_EVENTS = (("AXIS_STEERING_SET", 1.0), ("AXIS_RUDDER_SET", 0.3))
STEER_LOCK_DEG = 65.0
STEER_STEP_DEG = 1.0  # sent again when it's turned this much since
AI_LIGHT_EVENTS = ("LANDING_LIGHTS_SET", "TAXI_LIGHTS_SET", "BEACON_LIGHTS_SET", "STROBES_SET", "NAV_LIGHTS_SET",
                   "LOGO_LIGHTS_SET")
AI_FREEZE = ("FREEZE_LATITUDE_LONGITUDE_SET", "FREEZE_ALTITUDE_SET", "FREEZE_ATTITUDE_SET")
# The taxi guidance's objects (GroundMarks): the package LocalTC puts in the sim's Community folder
# (localtc/sim_package), one object per mark, by title, from these request ids up.
CRUISE_AGL_FT = 18000.0  # above this: the cruise
CRUISE_TRAFFIC_RADIUS_M = 200_000  # the most SimConnect takes
MARK_TITLES = {"arrow": "LocalTC Taxi Arrow", "stop": "LocalTC Taxi Stop"}
FIRST_MARK_REQUEST = 0x40000000
REQ_WATCH, FIRST_WATCH_DEFINITION = 13, 900  # the profile's own variables (WatchVars): a new definition each time
TRAFFIC_IDENT_EVERY_S = 8.0  # EXPERIMENTAL traffic control: who the traffic is, this often
FIRST_SIMVAR_DEFINITION = 50  # one data definition per variable the copilot writes (L:vars), from here up
FIRST_FACILITY_REQUEST = 100
NUDGE_GAP_S = 0.1
KNOB_READ_REQUEST = 1000  # + the variable's data definition: a knob being turned reads it back (TurnKnob)
FACILITY_TIMEOUT_S = 60.0
FACILITY_MESSAGES = {RecvId.AIRPORT_LIST, *FACILITY_IDS}
NEARBY_AIRPORTS, NEARBY_NM = 40, 150.0  # the airports around the aircraft reported to ATC, for diversions
NEARBY_ICAO = 8  # beyond those, the nearest with a four-letter ICAO code

EVT_SIM_START, EVT_SIM_STOP, EVT_PAUSE, EVT_FLIGHT_LOADED, EVT_AIRCRAFT_LOADED, EVT_CRASHED = range(1, 7)
# Client events LocalTC sends to the sim (same ID space as the system events above).
EVT_COM1_SET_HZ, EVT_COM2_SET_HZ = 20, 21
CLIENT_EVENTS = {EVT_COM1_SET_HZ: "COM_RADIO_SET_HZ", EVT_COM2_SET_HZ: "COM2_RADIO_SET_HZ"}
FIRST_COPILOT_EVENT = 100  # key events the copilot sends ("GEAR_DOWN"), mapped as first used, from here up
EV_FRAME = 190
FRAME_RATE_EVERY_S = 5.0
SYSTEM_EVENTS = {
    EV_FRAME: "Frame",
    EVT_SIM_START: "SimStart",
    EVT_SIM_STOP: "SimStop",
    EVT_PAUSE: "Pause_EX1",
    EVT_FLIGHT_LOADED: "FlightLoaded",
    EVT_AIRCRAFT_LOADED: "AircraftLoaded",
    EVT_CRASHED: "Crashed",
}

# SIMCONNECT_RECV_OPEN.dwApplicationVersionMajor: which sim answered. MSFS 2020 hasn't 2024's calls for an AI
# aircraft in a livery of its own or for the installed aircraft: the older calls are used, and its aircraft are read
# from its packages (localtc.simpaths).
SIM_PRODUCTS = {11: "MSFS 2020", 12: "MSFS 2024"}
MSFS_2024 = 12

OPEN_TIMEOUT_S = 10.0
POLL_INTERVAL_S = 0.005
# A pause shorter than this is no pause: the Bluebird 757's EFB (an MSFS 2020 aircraft in 2024) pauses the sim for a
# tenth of a second at every touch, and each one was "sim paused, sim unpaused" in the log and held ATC's calls.
PAUSE_SETTLE_S = 1.0

_STOP = object()


class SimConnectApi(Protocol):
    """What the source needs from the DLL; tests substitute a fake."""

    def open(self, app_name: str) -> int: ...
    def close(self, handle: int) -> None: ...
    def add_to_data_definition(
        self, handle: int, define_id: int, simvar: str, units: str | None, datatype: DataType
    ) -> None: ...
    def request_data_on_sim_object(
        self, handle: int, request_id: int, define_id: int, object_id: int, period: Period, flags: int = 0
    ) -> None: ...
    def request_data_on_sim_object_type(
        self, handle: int, request_id: int, define_id: int, radius_m: int, object_type: SimObjectType
    ) -> None: ...
    def subscribe_to_system_event(self, handle: int, event_id: int, name: str) -> None: ...
    def add_to_facility_definition(self, handle: int, define_id: int, field: str) -> None: ...
    def request_facility_data(self, handle: int, define_id: int, request_id: int, icao: str, region: str = "") -> None: ...
    def request_facilities_list(self, handle: int, list_type: FacilityListType, request_id: int) -> None: ...
    def map_client_event_to_sim_event(self, handle: int, event_id: int, name: str) -> None: ...
    def transmit_client_event(self, handle: int, object_id: int, event_id: int, data: int, group: int, flags: int) -> None: ...
    def set_data_on_sim_object(self, handle: int, define_id: int, object_id: int, data: bytes) -> None: ...
    def get_next_dispatch(self, handle: int) -> bytes | None: ...


class SimConnectSource:
    def __init__(
        self,
        cfg: LiveConfig | None = None,
        *,
        dll_factory: Callable[[], SimConnectApi] | None = None,
        clock: SessionClock | None = None,
        raw_tap: Callable[[bytes], None] | None = None,
    ) -> None:
        """``raw_tap`` receives every raw facility message (for ``localtc debug``)."""
        self._cfg = cfg or LiveConfig()
        self._dll_factory = dll_factory or (lambda: make_client(self._cfg.connection, self._cfg.dll_path or None))
        self._clock = clock or SessionClock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue | None = None
        self._frames, self._frames_fps, self._frames_t = 0, 0.0, -1e9
        self._pause_held: SimLifecycle | None = None  # a pause not yet long enough to be one (PAUSE_SETTLE_S)
        self._pause_out = False  # a pause was passed on, and its unpause is still to come
        self._ready: asyncio.Future[SessionInfo] | None = None
        # Owned by the bridge thread:
        self._open: OpenInfo | None = None
        self._user_object_id: int | None = None
        self._traffic = _TrafficRound()
        self._last_connected: bool | None = None
        self._raw_tap = raw_tap
        self._commands: queue.SimpleQueue[SimCommand] = queue.SimpleQueue()
        self._systems: AircraftSystems | None = None  # the last switches sent on
        self._aircraft_raw: dict | None = None  # the latest of each of the three requests they're made from
        self._extra_raw: dict | None = None
        self._more_raw: dict | None = None
        self._arrival_assemblers: dict[int, arrivals.ArrivalAssembler] = {}
        self._departure_assemblers: dict[int, departures.DepartureAssembler] = {}
        self._approach_assemblers: dict[int, approaches.ApproachAssembler] = {}
        self._copilot_events: dict[str, int] = {}  # key event name -> client event id, this connection
        self._tx_choice: int | None = None  # the COM picked in the app's radio bar (SelectRadio)
        self._tx_sim: tuple[bool, bool] | None = None  # ... and the aircraft's own selector since
        self._simvar_definitions: dict[str, int] = {}  # variable -> data definition id, this connection
        self._position: tuple[float, float] | None = None
        self._high = False  # up in the cruise: the traffic asked for from as far as the sim gives it
        self._assemblers: dict[int, facilities.AirportAssembler] = {}
        self._fetched_airports: set[str] = set()
        self._airport_list: list = []
        self._airport_list_received = 0
        self._nearest_to_fetch: str | None = None
        self._traffic_speeds = TrafficSpeeds()
        self._next_facility_request = FIRST_FACILITY_REQUEST
        self._sim_major = MSFS_2024  # until the sim says which it is
        self._installed: list[tuple[str, str]] | None = None  # MSFS 2020's aircraft, read from its packages once

    @property
    def clock(self) -> SessionClock:
        return self._clock

    async def start(self) -> SessionInfo:
        """Start the bridge thread and wait until the sim accepts the connection.

        Waits indefinitely unless ``live.connect_timeout_s`` is set. Raises
        ``SimConnectUnavailable`` if SimConnect can't be loaded at all.
        """
        if self._thread is not None:
            raise RuntimeError("source already started")
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        self._ready = self._loop.create_future()
        self._clock.reset()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="localtc-simconnect", daemon=True)
        self._thread.start()
        try:
            return await asyncio.wait_for(self._ready, self._cfg.connect_timeout_s or None)
        except BaseException:
            await self.stop()
            raise

    async def events(self) -> AsyncIterator[BusEvent]:
        if self._queue is None:
            raise RuntimeError("call start() first")
        while True:
            item = await self._queue.get()
            if item is _STOP:
                self._queue.put_nowait(_STOP)
                return
            yield item

    async def send(self, command: SimCommand) -> None:
        """Queue a command for the bridge thread; handled once connected."""
        self._commands.put(command)

    async def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            await asyncio.to_thread(self._thread.join, 5.0)
        if self._queue is not None:
            self._queue.put_nowait(_STOP)

    # --- bridge thread ------------------------------------------------------

    def _run(self) -> None:
        try:
            dll = self._dll_factory()
        except Exception as exc:
            log.error("SimConnect unavailable: %s", exc)
            self._resolve_ready(error=exc)
            return

        backoff = 1.0
        while not self._stop.is_set():
            try:
                handle = dll.open(self._cfg.app_name)
            except SimConnectError as exc:
                self._set_connected(False, f"waiting for simulator ({exc})")
                self._stop.wait(backoff)
                backoff = min(backoff * 2, self._cfg.retry_max_s)
                continue

            backoff = 1.0
            detail = "simulator closed the connection"
            try:
                self._session(dll, handle)
            except SimConnectError as exc:
                detail = str(exc)
                log.warning("SimConnect session ended: %s", exc)
            except Exception:
                detail = "internal error in SimConnect bridge"
                log.exception(detail)
            finally:
                with suppress(Exception):
                    dll.close(handle)
                self._open = None
                self._user_object_id = None
            if not self._stop.is_set():
                self._set_connected(False, detail)
                self._stop.wait(1.0)

    def _session(self, dll: SimConnectApi, handle: int) -> None:
        self._sent: dict[int, tuple[int, defs.Datum]] = {}  # a call's number -> the variable it added, to which definition
        self._refused: dict[int, set[str]] = {}  # definition -> the variables the sim refused: not in its data
        self._short: set[int] = set()  # definitions whose data came shorter than what's refused explains (logged once)
        self._input_events: dict[str, int] = {}
        self._identity_title: str | None = None
        self._want_input_events = False
        self._copilot_events: dict[str, int] = {}
        self._simvar_definitions: dict[str, int] = {}
        self._nudges: dict[int, list[float]] = {}  # an encoder's definition -> the amounts still to add (NudgeVar)
        self._nudge_at: dict[int, tuple[float, float]] = {}  # ... -> its value as read and added to, the next write
        self._nudge_wait: dict[int, float] = {}  # ... -> when the next amount goes, once the counter's read again
        # The copilot's hands do one thing at a time: knobs turned and clickspots clicked in turn (TurnKnob,
        # ClickSequence), the one in hand with its variable's definition (a knob) or its clicks still to send.
        self._hands: deque[SimCommand] = deque()
        self._hand: tuple | None = None
        self._watch: tuple[str, ...] = ()
        self._watch_lists: dict[str, tuple[str, ...]] = {}  # each reader's (WatchVars' owner)
        self._watch_define = 0
        self._watch_count = 0
        self._ai_tracks: dict[int, Track] = {}  # LocalTC's traffic, as it's being moved (AiTrack)
        self._ai_engines: dict[int, bool] = {}  # their engines as last started or shut down
        self._ai_spawned: dict[int, SpawnAiAircraft] = {}  # made, not there yet: held where it was made once it is
        # How high each model sits on its wheels (its altitude above the ground, as the sim made it on the ground), by
        # its title: the ground plus this is where it's shown, not the ground plus its centre of gravity's height (an
        # FSLTL 737 sat 8 ft into the ground at Madrid, an A20N floated 35 ft over it: "that 737 is below the ground")
        self._ai_rest: dict[str, float] = {}
        self._ai_titles: dict[int, str] = {}
        self._ai_rest_wait: dict[int, float] = {}  # made on the ground, its height there being read: not moved yet
        self._ai_physics_off: dict[int, bool] = {}  # LocalTC's traffic: whether the sim's own physics is off for it
        self._ai_atc: dict[int, SpawnAiAircraft] = {}  # asked of the sim's ATC to park (parked_atc), not there yet
        self._ai_stands: dict[int, int] = {}  # ... there: object id -> request id, its stand to be read
        self._ai_stand_asks: list[int] = []  # ... object ids whose place is to be asked for
        self._marks: dict[str, int] = {}  # the taxi guidance's objects: key -> object id
        self._marks_made: dict[int, str] = {}  # ... asked for, not there yet: request id -> key
        self._marks_wanted: set[str] = set()
        self._mark_request = FIRST_MARK_REQUEST
        for name, unit in (("PLANE LATITUDE", "degrees"), ("PLANE LONGITUDE", "degrees"), ("PLANE ALTITUDE", "feet"),
                           ("PLANE PITCH DEGREES", "degrees"), ("PLANE BANK DEGREES", "degrees"),
                           ("PLANE HEADING DEGREES TRUE", "degrees")):
            dll.add_to_data_definition(handle, DEF_AI_MOVE, name, unit, defs.F64)
        for name in ("GROUND ALTITUDE", "STATIC CG TO GROUND", "PLANE ALTITUDE"):
            dll.add_to_data_definition(handle, DEF_AI_GROUND, name, "feet", defs.F64)
        for define_id, datums in ((DEF_OWNSHIP, defs.OWNSHIP), (DEF_IDENTITY, defs.IDENTITY), (DEF_TRAFFIC, defs.TRAFFIC),
                                  (DEF_AIRCRAFT, defs.AIRCRAFT), (DEF_AIRCRAFT_EXTRA, defs.AIRCRAFT_EXTRA),
                                  (DEF_AIRCRAFT_MORE, defs.AIRCRAFT_MORE)):
            for d in datums:
                self._define(dll, handle, define_id, d)
        for event_id, name in SYSTEM_EVENTS.items():
            dll.subscribe_to_system_event(handle, event_id, name)
        for event_id, name in CLIENT_EVENTS.items():
            try:
                dll.map_client_event_to_sim_event(handle, event_id, name)
            except SimConnectError as exc:  # the copilot can't tune, but everything else works
                log.warning("Can't map %s: %s", name, exc)
        self._traffic_liveries: dict[int, str] = {}
        self._models: list[tuple[str, str]] = []
        self._flights_sent: dict[int, TrafficFlight] = {}  # (TrafficDetails) as last sent, by object id
        self._flights_round: list[TrafficFlight] = []
        self._flights_received = 0
        self._flights_ok = True
        try:
            for d in defs.TRAFFIC_FLIGHT:
                self._define(dll, handle, DEF_TRAFFIC_FLIGHT, d)
        except SimConnectError as exc:
            self._flights_ok = False
            log.info("No traffic details from this sim: %s", exc)
        if self._cfg.traffic_identity:  # EXPERIMENTAL traffic control only
            for d in defs.TRAFFIC_IDENTITY:
                self._define(dll, handle, DEF_TRAFFIC_IDENT, d)
            try:
                for d in defs.TRAFFIC_LIVERY:
                    self._define(dll, handle, DEF_TRAFFIC_LIVERY, d)
            except SimConnectError as exc:
                log.info("No livery names from this sim: %s", exc)
        dll.request_data_on_sim_object(
            handle, REQ_IDENTITY, DEF_IDENTITY, OBJECT_ID_USER, Period.SECOND, RequestFlag.CHANGED
        )
        dll.request_data_on_sim_object(
            handle, REQ_AIRCRAFT, DEF_AIRCRAFT, OBJECT_ID_USER, Period.SECOND, RequestFlag.CHANGED
        )
        dll.request_data_on_sim_object(
            handle, REQ_AIRCRAFT_EXTRA, DEF_AIRCRAFT_EXTRA, OBJECT_ID_USER, Period.SECOND, RequestFlag.CHANGED
        )
        dll.request_data_on_sim_object(
            handle, REQ_AIRCRAFT_MORE, DEF_AIRCRAFT_MORE, OBJECT_ID_USER, Period.SECOND, RequestFlag.CHANGED
        )
        for line in facilities.definition_lines():
            dll.add_to_facility_definition(handle, DEF_FACILITY_AIRPORT, line)
        self._arrivals_ok = True
        try:  # the arrivals' restrictions, for the copilot: a sim that won't take it loses only these
            for line in arrivals.definition_lines():
                dll.add_to_facility_definition(handle, DEF_FACILITY_ARRIVALS, line)
        except SimConnectError as exc:
            self._arrivals_ok = False
            log.warning("Arrival procedures not available from this sim: %s", exc)
        self._departures_ok = True
        try:  # the SIDs, for ATC to clear a flight on one from its runway: a sim that won't take it loses only these
            for line in departures.definition_lines():
                dll.add_to_facility_definition(handle, DEF_FACILITY_DEPARTURES, line)
        except SimConnectError as exc:
            self._departures_ok = False
            log.warning("Departure procedures not available from this sim: %s", exc)
        self._approaches_ok = True
        try:  # the approaches' transitions, for ATC to clear an approach from a STAR's end: lost alone if refused
            for line in approaches.definition_lines():
                dll.add_to_facility_definition(handle, DEF_FACILITY_APPROACHES, line)
        except SimConnectError as exc:
            self._approaches_ok = False
            log.warning("Approach transitions not available from this sim: %s", exc)
        self._approach_assemblers.clear()
        self._departure_assemblers.clear()
        self._arrival_assemblers.clear()
        self._assemblers.clear()
        self._fetched_airports.clear()
        nearest_period = self._cfg.nearest_airport_interval_s if self._cfg.nearest_airport_interval_s > 0 else None
        next_nearest = 0.0

        own_period = 1.0 / self._cfg.ownship_hz if self._cfg.ownship_hz > 0 else None
        traffic_period = self._cfg.traffic_interval_s if self._cfg.traffic_interval_s > 0 else None
        opened_at = time.monotonic()
        next_own = next_traffic = next_ident = next_flights = 0.0
        self._traffic = _TrafficRound()

        while not self._stop.is_set():
            while (buf := dll.get_next_dispatch(handle)) is not None:
                if not self._handle(buf):
                    return

            now = time.monotonic()
            if self._open is None:
                if now - opened_at > OPEN_TIMEOUT_S:
                    raise SimConnectError("no OPEN response from simulator")
            else:
                # PERIOD_ONCE on our own schedule gives a steady rate independent of sim FPS.
                if own_period and now >= next_own:
                    dll.request_data_on_sim_object(handle, REQ_OWNSHIP, DEF_OWNSHIP, OBJECT_ID_USER, Period.ONCE)
                    next_own = _next_deadline(next_own, own_period, now)
                if traffic_period and now >= next_traffic:
                    self._emit_traffic(self._traffic.begin())
                    dll.request_data_on_sim_object_type(
                        handle, REQ_TRAFFIC, DEF_TRAFFIC, self._traffic_radius_m(), SimObjectType.AIRCRAFT
                    )
                    next_traffic = _next_deadline(next_traffic, traffic_period, now)
                if traffic_period and self._flights_ok and now >= next_flights:
                    next_flights = now + TRAFFIC_FLIGHT_EVERY_S
                    self._flights_round, self._flights_received = [], 0
                    try:
                        dll.request_data_on_sim_object_type(handle, REQ_TRAFFIC_FLIGHT, DEF_TRAFFIC_FLIGHT,
                                                            self._traffic_radius_m(), SimObjectType.AIRCRAFT)
                    except SimConnectError as exc:
                        self._flights_ok = False
                        log.info("Traffic details not available: %s", exc)
                if self._cfg.traffic_identity and now >= next_ident:
                    next_ident = now + TRAFFIC_IDENT_EVERY_S
                    asks = [(REQ_TRAFFIC_IDENT, DEF_TRAFFIC_IDENT)]
                    if self._sim_major >= MSFS_2024:  # MSFS 2020 has no LIVERY NAME (its title is the livery)
                        asks.append((REQ_TRAFFIC_LIVERY, DEF_TRAFFIC_LIVERY))
                    for req, definition in asks:
                        try:
                            dll.request_data_on_sim_object_type(handle, req, definition, self._traffic_radius_m(),
                                                                SimObjectType.AIRCRAFT)
                        except SimConnectError as exc:
                            log.info("Traffic identity not available: %s", exc)
                if nearest_period and self._position is not None and now >= next_nearest:
                    self._airport_list, self._airport_list_received = [], 0
                    dll.request_facilities_list(handle, FacilityListType.AIRPORT, REQ_AIRPORT_LIST)
                    next_nearest = now + nearest_period
                if self._want_input_events and hasattr(dll, "enumerate_input_events"):
                    self._want_input_events = False
                    try:
                        dll.enumerate_input_events(handle, REQ_INPUT_EVENTS)
                    except SimConnectError as exc:
                        log.info("No input events from this sim: %s", exc)
                self._run_commands(dll, handle)
                self._work_hands(dll, handle)
                self._move_ai(dll, handle)
                self._ask_stands(dll, handle)
                self._nudge(dll, handle)
                if self._nearest_to_fetch:
                    self._request_airport(dll, handle, self._nearest_to_fetch)
                    self._nearest_to_fetch = None
                self._expire_assemblers()
                self._settle_pause()
            self._stop.wait(POLL_INTERVAL_S)

    def _on_lifecycle(self, event: SimLifecycle) -> None:
        """Pauses wait PAUSE_SETTLE_S before they're passed on; one undone sooner never happened."""
        if event.kind == "paused":
            if not self._pause_out and self._pause_held is None:
                self._pause_held = event
            return  # (already paused: another flag of the same pause)
        if event.kind == "unpaused":
            if self._pause_held is not None:
                self._pause_held = None  # a blink: neither half goes out
                return
            self._pause_out = False
        self._emit(event)

    def _define(self, dll: SimConnectApi, handle: int, define_id: int, datum: defs.Datum) -> None:
        """Adds one variable to a definition, the call's number kept: a refusal names only that."""
        dll.add_to_data_definition(handle, define_id, datum.simvar, datum.units, datum.datatype)
        last = getattr(dll, "last_send_id", None)
        if last is not None and (sent := last(handle)) is not None:
            self._sent[sent] = (define_id, datum)

    def _whole(self, define_id: int, datums: tuple[defs.Datum, ...], payload: bytes, spare: int = 0) -> bool:
        """All there (but for ``spare`` bytes), not counting what the sim refused."""
        sent = defs.sent_by_sim(datums, self._refused.get(define_id, set()), payload)
        return len(payload) >= defs.payload_size(sent) - spare

    def _unpack(self, define_id: int, datums: tuple[defs.Datum, ...], payload: bytes) -> dict[str, Any]:
        if define_id not in self._short and not self._whole(define_id, datums, payload):
            self._short.add(define_id)
            log.warning("The sim's data for definition %d is short: %d bytes of %d, refused: %s", define_id, len(payload),
                        defs.payload_size(datums), ", ".join(sorted(self._refused.get(define_id, ()))) or "nothing")
        return defs.unpack_sent(datums, self._refused.get(define_id, set()), payload)

    def _settle_pause(self) -> None:
        held, now = self._pause_held, self._clock.now()
        if held is not None and now - held.t >= PAUSE_SETTLE_S:
            self._pause_held, self._pause_out = None, True
            self._emit(replace(held, t=now))  # (in time with what's gone out since)

    def _handle(self, buf: bytes) -> bool:
        """Handle one message; returns False when the sim has quit."""
        if self._raw_tap is not None and Recv.from_buffer_copy(buf[:12]).dwID in FACILITY_MESSAGES:
            self._raw_tap(buf)
        try:
            msg = parse_message(buf)
        except ProtocolError as exc:
            # One malformed or unexpected message must not drop the whole connection.
            log.warning("Skipping unparseable SimConnect message: %s", exc)
            return True
        t = self._clock.now()
        if isinstance(msg, OpenInfo):
            self._on_open(msg)
        elif isinstance(msg, QuitInfo):
            return False
        elif isinstance(msg, ExceptionInfo):
            if (added := self._sent.get(msg.send_id)) is not None:
                define_id, datum = added
                self._refused.setdefault(define_id, set()).add(datum.field)
                log.warning("SimConnect exception %s: the sim refused %s (%s), read without it", msg.name, datum.simvar,
                            datum.units or "text")
            else:
                log.warning("SimConnect exception %s (send id %d, index %d)", msg.name, msg.send_id, msg.index)
        elif isinstance(msg, FrameInfo):
            self._frames, self._frames_fps = self._frames + 1, self._frames_fps + msg.fps
            if t - self._frames_t >= FRAME_RATE_EVERY_S:
                self._emit(SimFrameRate(t=t, fps=self._frames_fps / self._frames))
                self._frames, self._frames_fps, self._frames_t = 0, 0.0, t
        elif isinstance(msg, EventInfo):
            if (event := _lifecycle_event(msg, t)) is not None:
                self._on_lifecycle(event)
        elif isinstance(msg, ObjectData):
            self._on_data(msg, t)
        elif isinstance(msg, FacilityData):
            if (assembler := self._assemblers.get(msg.request_id)) is not None:
                assembler.add(msg)
            elif (arrival := self._arrival_assemblers.get(msg.request_id)) is not None:
                arrival.add(msg)
            elif (leaving := self._departure_assemblers.get(msg.request_id)) is not None:
                leaving.add(msg)
            elif (coming := self._approach_assemblers.get(msg.request_id)) is not None:
                coming.add(msg)
        elif isinstance(msg, FacilityDataEnd):
            if (arrival := self._arrival_assemblers.pop(msg.request_id, None)) is not None:
                data = arrival.build(t)
                log.info("Arrival %s at %s: %d legs", arrival.name, arrival.icao, len(data.legs))
                self._emit(data)
            elif (leaving := self._departure_assemblers.pop(msg.request_id, None)) is not None:
                data = leaving.build(t)
                log.info("Departures at %s: %d", leaving.icao, len(data.departures))
                self._emit(data)
            elif (coming := self._approach_assemblers.pop(msg.request_id, None)) is not None:
                data = coming.build(t)
                log.info("Approaches at %s: %d, %d with transitions", coming.icao, len(data.approaches),
                         sum(1 for a in data.approaches if a.transitions))
                self._emit(data)
            else:
                self._on_facility_end(msg, t)
        elif isinstance(msg, AirportList) and msg.request_id == REQ_AIRPORT_LIST:
            self._on_airport_list(msg)
        elif isinstance(msg, InputEventList) and msg.request_id == REQ_INPUT_EVENTS:
            self._on_input_events(msg)
        elif isinstance(msg, AssignedObject) and msg.request_id >= FIRST_MARK_REQUEST:
            key = self._marks_made.pop(msg.request_id, None)
            if key is not None and key in self._marks_wanted:
                self._marks[key] = msg.object_id
            else:  # gone by the time the sim made it (passed, a new route): taken away again
                self._commands.put(RemoveAiAircraft(object_id=msg.object_id))
        elif isinstance(msg, AssignedObject):
            if self._ai_atc.pop(msg.request_id, None) is not None:
                self._ai_stands[msg.object_id] = msg.request_id  # where the sim put it: asked next, then said
                self._ai_stand_asks.append(msg.object_id)
            if (spawned := self._ai_spawned.pop(msg.request_id, None)) is not None:
                self._ai_titles[msg.object_id] = spawned.title
                if spawned.on_ground and spawned.title not in self._ai_rest:
                    self._ai_rest_wait[msg.object_id] = time.monotonic()
                # Held where it was made, carried on at its speed, the moment it's there: left to the sim until the
                # traffic's own word came, it flew off on its own, then slid back.
                self._commands.put(AiTrack(object_id=msg.object_id, lat=spawned.lat, lon=spawned.lon,
                                           alt_ft=spawned.alt_ft, hdg=spawned.heading, gs_kt=spawned.airspeed_kt,
                                           on_ground=spawned.on_ground, pitch=0.0 if spawned.on_ground else 2.5))
            self._emit(AiObjectAssigned(t=t, request_id=msg.request_id, object_id=msg.object_id))
            if spawned is not None and spawned.airport:  # (MSFS 2020: "parked" where it was meant, no jetway)
                self._emit(AiParkedBySim(t=t, request_id=msg.request_id, object_id=msg.object_id, lat=spawned.lat,
                                         lon=spawned.lon, hdg=spawned.heading, by_sim=False))
        elif isinstance(msg, ModelLivery) and msg.request_id == REQ_MODELS:
            self._models += list(msg.models)
            if msg.entry + 1 >= msg.out_of:
                self._emit(ModelList(t=t, models=tuple(self._models)))
        return True

    # --- airport data -----------------------------------------------------------

    def _run_commands(self, dll: SimConnectApi, handle: int) -> None:
        while True:
            try:
                command = self._commands.get_nowait()
            except queue.Empty:
                return
            if isinstance(command, RequestAirportData):
                self._request_airport(dll, handle, command.icao.upper(), force=True)
            elif isinstance(command, RequestArrival):
                self._request_arrival(dll, handle, command.icao.upper(), command.name.upper())
            elif isinstance(command, RequestApproaches):
                self._request_approaches(dll, handle, command.icao.upper())
            elif isinstance(command, RequestDepartures):
                self._request_departures(dll, handle, command.icao.upper())
            elif isinstance(command, SetComFrequency):
                event_id = EVT_COM2_SET_HZ if command.radio == 2 else EVT_COM1_SET_HZ
                try:
                    dll.transmit_client_event(handle, OBJECT_ID_USER, event_id, command.hz, GROUP_PRIORITY_HIGHEST,
                                              EVENT_FLAG_GROUPID_IS_PRIORITY)
                    log.info("Tuning COM%d to %.3f", command.radio, command.hz / 1e6)
                except SimConnectError as exc:
                    log.warning("Couldn't tune COM%d: %s", command.radio, exc)
            elif isinstance(command, SelectRadio):
                self._tx_choice, self._tx_sim = (2 if command.radio == 2 else 1), None
                self._send_event(dll, handle, SendSimEvent(name="COM2_TRANSMIT_SELECT" if command.radio == 2 else "COM1_TRANSMIT_SELECT"))
            elif isinstance(command, SendSimEvent):
                self._send_event(dll, handle, command)
            elif isinstance(command, SetSimVar):
                self._set_simvar(dll, handle, command)
            elif isinstance(command, SetInputEvent):
                self._set_input_event(dll, handle, command)
            elif isinstance(command, NudgeVar):
                self._start_nudge(dll, handle, command)
            elif isinstance(command, (TurnKnob, ClickSequence)):
                self._hands.append(command)
            elif isinstance(command, WatchVars):
                self._watch_lists[command.owner] = command.names
                self._watch_vars(dll, handle, tuple(dict.fromkeys(n for names in self._watch_lists.values() for n in names)))
            elif isinstance(command, SetAiVar):
                self._set_ai_var(dll, handle, command)
            elif isinstance(command, SpawnAiAircraft):
                if command.kind == "parked_atc" and (self._sim_major < MSFS_2024 or not command.airport):
                    command = replace(command, kind="parked")  # (MSFS 2020: placed where it was meant to be)
                elif command.kind == "parked_atc":
                    self._ai_atc[command.request_id] = command
                    if len(self._ai_atc) > 200:
                        self._ai_atc.pop(next(iter(self._ai_atc)))
                if command.kind == "parked":
                    self._ai_spawned[command.request_id] = command
                    if len(self._ai_spawned) > 200:  # never answered: forgotten
                        self._ai_spawned.pop(next(iter(self._ai_spawned)))
                try:
                    extra = {} if self._sim_major >= MSFS_2024 else {"ex1": False}  # MSFS 2020: no liveries
                    dll.ai_create(handle, command.kind, command.request_id, command.title, command.livery, command.tail,
                                  flight_number=command.flight_number, lat=command.lat, lon=command.lon,
                                  alt_ft=command.alt_ft, heading=command.heading, on_ground=command.on_ground,
                                  airspeed_kt=command.airspeed_kt, plan=command.plan, plan_position=command.plan_position,
                                  airport=command.airport, **extra)
                except (SimConnectError, AttributeError) as exc:
                    log.warning("Traffic control couldn't create %s: %s", command.tail or command.title, exc)
            elif isinstance(command, SpawnVehicle):
                try:
                    dll.ai_create_object(handle, command.request_id, command.title, lat=command.lat, lon=command.lon,
                                         heading=command.heading)
                except (SimConnectError, AttributeError) as exc:
                    log.info("Traffic: couldn't create the vehicle %s: %s", command.title, exc)
            elif isinstance(command, AiTrack):
                self._track_ai(dll, handle, command)
            elif isinstance(command, AiLights):
                self._light_ai(dll, handle, command)
            elif isinstance(command, RemoveAiAircraft):
                self._ai_tracks.pop(command.object_id, None)
                self._ai_physics_off.pop(command.object_id, None)
                self._ai_engines.pop(command.object_id, None)
                self._ai_titles.pop(command.object_id, None)
                self._ai_rest_wait.pop(command.object_id, None)
                try:
                    dll.ai_remove(handle, command.object_id, REQ_AI_REMOVE)
                except (SimConnectError, AttributeError) as exc:
                    log.info("Traffic control couldn't remove object %d: %s", command.object_id, exc)
            elif isinstance(command, GroundMarks):
                self._ground_marks(dll, handle, command)
            elif isinstance(command, EnumerateModels) and self._sim_major < MSFS_2024:
                self._list_installed()
            elif isinstance(command, EnumerateModels):
                try:
                    self._models = []
                    dll.enumerate_models(handle, REQ_MODELS)
                except (SimConnectError, AttributeError) as exc:
                    log.info("No list of installed aircraft: %s", exc)
            else:
                log.warning("unsupported command %r", command)

    def _list_installed(self) -> None:
        """MSFS 2020's aircraft, which it can't list: read from its packages' aircraft.cfg (once, on a thread of its
        own: a few seconds the first time), each title a model in its livery."""
        if self._installed is not None:
            self._emit(ModelList(t=self._clock.now(), models=tuple(self._installed)))
            return

        def read() -> None:
            from localtc.simpaths import aircraft_titles, package_roots

            try:
                self._installed = [(title, "") for title in aircraft_titles(package_roots("2020"))]
            except OSError as exc:
                log.warning("MSFS 2020's aircraft not read: %s", exc)
                self._installed = []
            self._emit(ModelList(t=self._clock.now(), models=tuple(self._installed)))

        threading.Thread(target=read, name="localtc-installed-aircraft", daemon=True).start()

    def _traffic_radius_m(self) -> int:
        """How far around the other aircraft are asked for: the setting, and up in the cruise, where they're few and far
        apart, as far as the sim goes (centres talk to flights a hundred miles off)."""
        radius = self._cfg.traffic_radius_m
        return max(radius, CRUISE_TRAFFIC_RADIUS_M) if self._high and radius > 0 else radius

    def _ground_marks(self, dll: SimConnectApi, handle: int, command: GroundMarks) -> None:
        """The taxi guidance: the marks not shown yet made (on the ground where they go), the ones no longer wanted
        taken away; the rest stay where they are."""
        wanted = {m[0]: m for m in command.marks}
        self._marks_wanted = set(wanted)
        for key in [k for k in self._marks if k not in wanted]:
            try:
                dll.ai_remove(handle, self._marks.pop(key), REQ_AI_REMOVE)
            except (SimConnectError, AttributeError) as exc:
                log.info("Taxi guidance: couldn't remove a mark: %s", exc)
        making = set(self._marks_made.values())
        for key, kind, lat, lon, hdg in wanted.values():
            if key in self._marks or key in making:
                continue
            self._mark_request += 1
            try:
                dll.ai_create_object(handle, self._mark_request, MARK_TITLES.get(kind, MARK_TITLES["arrow"]),
                                     lat=lat, lon=lon, heading=hdg)
            except (SimConnectError, AttributeError) as exc:
                log.warning("Taxi guidance: couldn't make a mark: %s", exc)
                return
            self._marks_made[self._mark_request] = key
            if len(self._marks_made) > 400:  # never answered (the package isn't in the sim): forgotten
                self._marks_made.pop(next(iter(self._marks_made)))

    def _with_radio_chosen(self, own: OwnshipState) -> OwnshipState:
        """The COM picked in the app's radio bar, on an aircraft whose selector ignores the sim's event (the A340 at Frankfurt
        did). The aircraft's own selector moving to the other radio afterwards is the pilot's newer word."""
        choice = self._tx_choice
        if choice is None:
            return own
        sim = (own.com1_tx, own.com2_tx)
        if sim != self._tx_sim:
            first, self._tx_sim = self._tx_sim is None, sim
            if not first and own.tx_radio != choice:
                self._tx_choice = None
                return own
        return replace(own, com1_tx=choice == 1, com2_tx=choice == 2)

    def _send_event(self, dll: SimConnectApi, handle: int, command: SendSimEvent) -> None:
        """A key event from the copilot ("GEAR_DOWN"), mapped to a client event the first time it's sent."""
        try:
            event_id = self._copilot_events.get(command.name)
            if event_id is None:
                event_id = FIRST_COPILOT_EVENT + len(self._copilot_events)
                dll.map_client_event_to_sim_event(handle, event_id, command.name)
                self._copilot_events[command.name] = event_id
            if command.index and hasattr(dll, "transmit_client_event_ex1"):
                dll.transmit_client_event_ex1(handle, OBJECT_ID_USER, event_id, GROUP_PRIORITY_HIGHEST,
                                              EVENT_FLAG_GROUPID_IS_PRIORITY, command.value, command.index)
            else:
                dll.transmit_client_event(handle, OBJECT_ID_USER, event_id, command.value, GROUP_PRIORITY_HIGHEST,
                                          EVENT_FLAG_GROUPID_IS_PRIORITY)
            log.info("Copilot: %s %s%s", command.name, command.value, f" (#{command.index})" if command.index else "")
        except SimConnectError as exc:
            log.warning("Copilot couldn't send %s: %s", command.name, exc)

    def _set_input_event(self, dll: SimConnectApi, handle: int, command: SetInputEvent) -> None:
        """A cockpit control through the aircraft's own input event (a B: var), by its name in the aircraft's list."""
        hash_ = self._input_events.get(command.name.upper())
        if hash_ is None:
            log.warning("Copilot: this aircraft has no input event %s (its list is in the log)", command.name)
            return
        try:
            dll.set_input_event(handle, hash_, command.value)
            log.info("Copilot: input event %s = %s", command.name, command.value)
        except (SimConnectError, AttributeError) as exc:
            log.warning("Copilot couldn't set %s: %s", command.name, exc)

    def _start_knob(self, dll: SimConnectApi, handle: int, command: TurnKnob) -> bool:
        if not command.event and not command.counter and command.name.upper() not in self._input_events:
            log.warning("Copilot: this aircraft has no input event %s (its list is in the log)", command.name)
            return False
        try:
            define_id = self._var_definition(dll, handle, command.var, command.unit)
        except SimConnectError as exc:
            log.warning("Copilot can't read %s to turn %s: %s", command.var, command.name, exc)
            return False
        turn = KnobTurn(command.name.upper(), command.target, command.step, command.wrap, learn=command.learn,
                        bulk=command.counter, div=command.div, mod=command.mod, burst=command.burst, flippable=bool(command.event))
        self._hand = (turn, define_id, command)
        log.info("Copilot: turning %s to %s", command.name, command.target)
        return True

    def _event_id(self, dll: SimConnectApi, handle: int, name: str) -> int:
        event_id = self._copilot_events.get(name)
        if event_id is None:
            event_id = FIRST_COPILOT_EVENT + len(self._copilot_events)
            dll.map_client_event_to_sim_event(handle, event_id, name)
            self._copilot_events[name] = event_id
        return event_id

    def _click(self, dll: SimConnectApi, handle: int, event: str, code: int) -> None:
        dll.transmit_client_event(handle, OBJECT_ID_USER, self._event_id(dll, handle, event), code,
                                  GROUP_PRIORITY_HIGHEST, EVENT_FLAG_GROUPID_IS_PRIORITY)

    def _work_hands(self, dll: SimConnectApi, handle: int) -> None:
        """The control in hand a step further (a knob read or turned, the next click), else the next one taken up."""
        now = time.monotonic()
        while self._hand is None and self._hands:
            command = self._hands.popleft()
            if isinstance(command, ClickSequence):
                self._hand = (list(command.inputs or command.codes), now, command)
                log.info("Copilot: %s (%s)", command.name, " ".join(map(str, command.inputs or command.codes)))
            else:
                self._start_knob(dll, handle, command)
        if self._hand is None:
            return
        try:
            if isinstance(self._hand[2], ClickSequence):
                codes, next_t, seq = self._hand
                if now >= next_t:
                    if codes and seq.inputs:
                        self._set_input_event(dll, handle, SetInputEvent(name=codes.pop(0), value=1.0))
                        self._hand = (codes, now + seq.gap_s, seq)
                    elif codes:
                        self._click(dll, handle, seq.event, codes.pop(0))
                        self._hand = (codes, now + seq.gap_s, seq)
                    else:
                        self._hand = None
                return
            turn, define_id, command = self._hand
            if turn.done:
                self._hand = None
                return
            what = turn.due(now)
            if what == "step":
                step = turn.pending.pop()
                if command.counter:
                    self._start_nudge(dll, handle, NudgeVar(name=command.name, deltas=(step,)))
                elif command.event:
                    up, down = (command.down, command.up) if turn.flip else (command.up, command.down)
                    self._click(dll, handle, command.event, up if step > 0 else down)
                else:
                    dll.set_input_event(handle, self._input_events[turn.name], step)
            elif what == "read":
                dll.request_data_on_sim_object(handle, KNOB_READ_REQUEST + define_id, define_id, OBJECT_ID_USER,
                                               Period.ONCE)
        except (SimConnectError, KeyError, AttributeError) as exc:
            log.warning("Copilot couldn't work %s: %s", getattr(self._hand[2], "name", "a control"), exc)
            self._hand = None

    def _ask_stands(self, dll: SimConnectApi, handle: int) -> None:
        """Where the sim's ATC parked LocalTC's (parked_atc), asked as soon as each is made."""
        while self._ai_stand_asks:
            oid = self._ai_stand_asks.pop()
            try:
                dll.request_data_on_sim_object(handle, REQ_AI_STAND, DEF_AI_MOVE, oid, Period.ONCE)
            except SimConnectError as exc:
                log.info("Traffic: couldn't ask where object %d was parked: %s", oid, exc)

    def _track_ai(self, dll: SimConnectApi, handle: int, c: AiTrack) -> None:
        """One of LocalTC's aircraft's new state: frozen against the sim's own physics the first time, then carried
        on from here (motion.py)."""
        now = time.monotonic()
        new = Track(c.object_id, c.lat, c.lon, c.alt_ft, c.hdg, c.gs_kt, c.vs_fpm, c.turn_dps, c.on_ground, c.pitch,
                    c.bank, now, c.blend_s, sunk_ft=c.sunk_ft)
        track = self._ai_tracks.get(c.object_id)
        if track is None:
            self._ai_tracks[c.object_id] = track = new
            track.blend_s = 0.0
            try:
                for name in AI_FREEZE:
                    dll.transmit_client_event(handle, c.object_id, self._event_id(dll, handle, name), 1,
                                              GROUP_PRIORITY_HIGHEST, EVENT_FLAG_GROUPID_IS_PRIORITY)
                track.frozen = True
                if c.on_ground:  # (its physics still on: its height on its wheels is read as the sim made it)
                    dll.request_data_on_sim_object(handle, REQ_AI_GROUND, DEF_AI_GROUND, c.object_id, Period.ONCE)
            except SimConnectError as exc:
                log.info("Traffic: couldn't take hold of object %d: %s", c.object_id, exc)
        else:
            landed = c.on_ground and not track.on_ground
            track.update(new, now)
            if landed:  # just down: the ground under it at once, not the runway's height from the airport's data
                try:
                    dll.request_data_on_sim_object(handle, REQ_AI_GROUND, DEF_AI_GROUND, c.object_id, Period.ONCE)
                except SimConnectError:
                    pass
        if self._ai_physics_off.get(c.object_id) != c.on_ground:
            # On the ground the sim's own physics is switched off for it: between two of LocalTC's writes its gear
            # sprang it up and down a foot (a 767 read 24.0 and 25.1 ft by turns, twenty times a second: "the takeoff
            # roll doesn't stick to the ground, the plane becomes shaky"); in the air, back on
            self._ai_physics_off[c.object_id] = c.on_ground
            self._set_ai_var(dll, handle, SetAiVar(object_id=c.object_id, name="SIM DISABLED", unit="Bool",
                                                    value=float(c.on_ground)))
        self._steer_ai(dll, handle, track, c.steer_deg if c.on_ground else 0.0)

    def _steer_ai(self, dll: SimConnectApi, handle: int, track: Track, steer_deg: float) -> None:
        """Its nose wheel to the angle it's steering at (when it's changed)."""
        if track.steer_sent is not None and abs(steer_deg - track.steer_sent) < STEER_STEP_DEG:
            return
        track.steer_sent = steer_deg
        share = max(-1.0, min(1.0, steer_deg / STEER_LOCK_DEG))
        try:
            for event, part in AI_STEER_EVENTS:
                dll.transmit_client_event(handle, track.object_id, self._event_id(dll, handle, event),
                                          int(round(share * part * 16383)), GROUP_PRIORITY_HIGHEST,
                                          EVENT_FLAG_GROUPID_IS_PRIORITY)
        except SimConnectError as exc:
            log.info("Traffic: couldn't steer object %d: %s", track.object_id, exc)

    def _light_ai(self, dll: SimConnectApi, handle: int, c: AiLights) -> None:
        try:
            event = "GEAR_DOWN" if c.gear_down else "GEAR_UP"
            dll.transmit_client_event(handle, c.object_id, self._event_id(dll, handle, event), 0, GROUP_PRIORITY_HIGHEST,
                                      EVENT_FLAG_GROUPID_IS_PRIORITY)
            for name, on in zip(AI_LIGHT_EVENTS, (c.landing, c.taxi, c.beacon, c.strobe, c.nav, c.logo)):
                dll.transmit_client_event(handle, c.object_id, self._event_id(dll, handle, name), int(on),
                                          GROUP_PRIORITY_HIGHEST, EVENT_FLAG_GROUPID_IS_PRIORITY)
            if self._ai_engines.get(c.object_id) != c.engines:
                # Started (or shut down) as the beacon comes on (goes off): the aircraft's own start, and its
                # combustion set too for a model that ignores the key event.
                self._ai_engines[c.object_id] = c.engines
                event = "ENGINE_AUTO_START" if c.engines else "ENGINE_AUTO_SHUTDOWN"
                dll.transmit_client_event(handle, c.object_id, self._event_id(dll, handle, event), 0,
                                          GROUP_PRIORITY_HIGHEST, EVENT_FLAG_GROUPID_IS_PRIORITY)
                for n in range(1, 5):
                    self._set_ai_var(dll, handle, SetAiVar(object_id=c.object_id, name=f"GENERAL ENG COMBUSTION:{n}",
                                                           unit="Bool", value=float(c.engines)))
        except SimConnectError as exc:
            log.info("Traffic: couldn't set the lights of object %d: %s", c.object_id, exc)

    def _move_ai(self, dll: SimConnectApi, handle: int) -> None:
        """LocalTC's traffic written where it is now: each as often as its distance from the user calls for."""
        if not self._ai_tracks:
            return
        now = time.monotonic()
        for oid, track in list(self._ai_tracks.items()):
            if now < track.next_write:
                continue
            if (made := self._ai_rest_wait.get(oid)) is not None:
                if now - made < AI_REST_WAIT_S:
                    continue  # (left as the sim made it, on its wheels, until its height there is read)
                self._ai_rest_wait.pop(oid, None)
            lat, lon, alt, hdg, pitch, bank = track.at(now)
            track.next_write = now + track.interval(self._position, lat, lon)
            try:
                # The sim's pitch and bank are the other way round: nose up and a right bank are negative (a KLM
                # climbing out with its nose to the ground).
                dll.set_data_on_sim_object(handle, DEF_AI_MOVE, oid, struct.pack("<6d", lat, lon, alt, -pitch, -bank, hdg))
                if track.on_ground and not track.sunk_ft and now >= track.ground_next:
                    self._ask_ground(dll, handle, track, lat, lon, now)
                elif not track.on_ground and track.vs_fpm < -200 and now >= track.ground_next:
                    # Coming down: what it will land on, asked more often the lower it is (its physics is on in the air)
                    height = alt - track.ground_ft if track.ground_ft is not None else 0.0
                    track.ground_next = now + (AI_GROUND_EVERY_S if height < 400 else 1.0 if height < 1500 else AI_GROUND_HIGH_S)
                    dll.request_data_on_sim_object(handle, REQ_AI_GROUND, DEF_AI_GROUND, oid, Period.ONCE)
            except SimConnectError as exc:
                log.info("Traffic: object %d can't be moved (%s): let go", oid, exc)
                self._ai_tracks.pop(oid, None)

    def _ask_ground(self, dll: SimConnectApi, handle: int, track: Track, lat: float, lon: float, now: float) -> None:
        """The ground under one of them, where it is now. With its physics off (SIM DISABLED) the sim never works that
        out again: GROUND ALTITUDE stayed what it was where the physics went off, so one that taxied down a slope
        sank into it or floated over it (Madrid: 5 km at 1,970 ft while the ground rose 36). Physics on, the question
        and physics off, sent together, get the ground here and leave no frame for its gear to spring it up (measured
        in the sim: not a hundredth of a foot). One standing is asked once where it stopped, and again as the user
        comes nearer: far off the sim's ground is a coarse mesh (an A320 that parked at Hong Kong with the user twelve
        miles out stood 67 ft up over its stand, Lantau's hills in it, until they taxied past)."""
        moving = abs(track.gs_kt) > 1.0
        away = facilities.haversine_nm(*self._position, lat, lon) if self._position is not None else 0.0
        nearer = track.ground_asked_nm > AI_GROUND_TRUE_NM and away < track.ground_asked_nm * 0.6
        if not moving and not nearer and track.ground_ft is not None and track.ground_at is not None \
                and math.hypot((lat - track.ground_at[0]) * 111_320.0,
                               (lon - track.ground_at[1]) * 111_320.0 * math.cos(math.radians(lat))) < 2.0:
            track.ground_next = now + AI_GROUND_EVERY_S
            return
        off = self._ai_physics_off.get(track.object_id, False) and track.object_id not in self._ai_rest_wait
        if off:
            self._set_ai_var(dll, handle, SetAiVar(object_id=track.object_id, name="SIM DISABLED", unit="Bool", value=0.0))
        try:
            dll.request_data_on_sim_object(handle, REQ_AI_GROUND, DEF_AI_GROUND, track.object_id, Period.ONCE)
        finally:
            if off:
                self._set_ai_var(dll, handle, SetAiVar(object_id=track.object_id, name="SIM DISABLED", unit="Bool", value=1.0))
        track.ground_at, track.ground_asked_nm = (lat, lon), away
        near = self._position is None or facilities.haversine_nm(*self._position, lat, lon) <= AI_GROUND_NEAR_NM
        track.ground_next = now + (AI_GROUND_EVERY_S if near else AI_GROUND_FAR_S)

    def _watch_vars(self, dll: SimConnectApi, handle: int, names: tuple[str, ...]) -> None:
        """The profile's variables read every second from now (a new definition: they can't be taken out of one)."""
        if names == self._watch:
            return
        try:
            if self._watch_define:
                dll.request_data_on_sim_object(handle, REQ_WATCH, self._watch_define, OBJECT_ID_USER, Period.NEVER)
            self._watch, self._watch_define = names, 0
            if not names:
                return
            define_id = FIRST_WATCH_DEFINITION + self._watch_count
            self._watch_count += 1
            for name in names:
                dll.add_to_data_definition(handle, define_id, name, "number", defs.F64)
            dll.request_data_on_sim_object(handle, REQ_WATCH, define_id, OBJECT_ID_USER, Period.SECOND,
                                           RequestFlag.CHANGED)
            self._watch_define = define_id
            log.info("Copilot: reading %d of the aircraft's own variables", len(names))
        except SimConnectError as exc:
            log.warning("Copilot can't read the aircraft's own variables: %s", exc)

    def _var_definition(self, dll: SimConnectApi, handle: int, var: str, unit: str) -> int:
        key = f"{var}|{unit}" if unit != "number" else var
        define_id = self._simvar_definitions.get(key)
        if define_id is None:
            define_id = FIRST_SIMVAR_DEFINITION + len(self._simvar_definitions)
            dll.add_to_data_definition(handle, define_id, var, unit, defs.F64)
            self._simvar_definitions[key] = define_id
        return define_id

    def _set_ai_var(self, dll: SimConnectApi, handle: int, command: SetAiVar) -> None:
        """A variable of an AI aircraft LocalTC created (traffic control): a number, or a string (``text``)."""
        kind = defs.F64 if not command.text and command.unit else DataType.STRING64 if len(command.text) >= 8             else DataType.STRING8
        key = f"ai|{command.name}|{command.unit}|{int(kind)}"
        try:
            define_id = self._simvar_definitions.get(key)
            if define_id is None:
                define_id = FIRST_SIMVAR_DEFINITION + len(self._simvar_definitions)
                dll.add_to_data_definition(handle, define_id, command.name, command.unit or None, kind)
                self._simvar_definitions[key] = define_id
            if kind == defs.F64:
                data = struct.pack("<d", command.value)
            else:
                size = 64 if kind == DataType.STRING64 else 8
                data = command.text.encode("ascii", "replace")[:size - 1].ljust(size, bytes(1))
            dll.set_data_on_sim_object(handle, define_id, command.object_id, data)
        except SimConnectError as exc:
            log.info("Traffic control couldn't set %s on object %d: %s", command.name, command.object_id, exc)

    def _start_nudge(self, dll: SimConnectApi, handle: int, command: NudgeVar) -> None:
        """Read the counter; the amounts are added as it comes back (``_on_nudge``)."""
        try:
            define_id = self._var_definition(dll, handle, command.name, "number")
            self._nudges[define_id] = list(command.deltas)
            self._nudge_at.pop(define_id, None)
            log.info("Copilot: %s by %s", command.name, " then ".join(f"{d:+g}" for d in command.deltas))
            dll.request_data_on_sim_object(handle, KNOB_READ_REQUEST + define_id, define_id, OBJECT_ID_USER, Period.ONCE)
        except SimConnectError as exc:
            log.warning("Copilot couldn't turn %s: %s", command.name, exc)

    def _on_nudge(self, define_id: int, value: float) -> None:
        self._nudge_at[define_id] = (value, self._nudge_wait.pop(define_id, 0.0))

    def _nudge(self, dll: SimConnectApi, handle: int) -> None:
        """The counters read: add the next amount, each its own write a little apart (the add-on sees the counter
        move twice: past the stop, then up)."""
        now = time.monotonic()
        for define_id, (value, next_t) in list(self._nudge_at.items()):
            deltas = self._nudges.get(define_id)
            if not deltas:
                del self._nudge_at[define_id]
                self._nudges.pop(define_id, None)
                continue
            if now < next_t:
                continue
            value += deltas.pop(0)
            try:
                dll.set_data_on_sim_object(handle, define_id, OBJECT_ID_USER, struct.pack("<d", value))
                if deltas:
                    # The next amount from the counter as it is then, read again: the Fenix takes a turn and puts its
                    # counter back, and "-600 then +17" written as one running total turned it down twice (FCU 0100).
                    del self._nudge_at[define_id]
                    self._nudge_wait[define_id] = now + NUDGE_GAP_S
                    dll.request_data_on_sim_object(handle, KNOB_READ_REQUEST + define_id, define_id, OBJECT_ID_USER,
                                                   Period.ONCE)
                else:
                    self._nudge_at[define_id] = (value, now + NUDGE_GAP_S)
            except SimConnectError as exc:
                log.warning("Copilot couldn't turn an encoder: %s", exc)
                self._nudges.pop(define_id, None)
                self._nudge_at.pop(define_id, None)

    def _on_input_events(self, msg: InputEventList) -> None:
        for name, hash_, _kind in msg.events:
            self._input_events[name.upper()] = hash_
        if msg.entry + 1 >= msg.out_of:
            names = sorted(self._input_events)
            # The aircraft's controls by name, for its copilot profile ([actions.x] input = "NAME"); in a bug report.
            log.info("Input events of this aircraft (%d): %s", len(names), ", ".join(names))
            self._emit(AircraftInputEvents(t=self._clock.now(), names=tuple(names)))

    def _set_simvar(self, dll: SimConnectApi, handle: int, command: SetSimVar) -> None:
        """A variable from the copilot (an add-on's L:var), through a data definition of its own."""
        try:
            define_id = self._simvar_definitions.get(command.name)
            if define_id is None:
                define_id = FIRST_SIMVAR_DEFINITION + len(self._simvar_definitions)
                dll.add_to_data_definition(handle, define_id, command.name, command.unit, defs.F64)
                self._simvar_definitions[command.name] = define_id
            dll.set_data_on_sim_object(handle, define_id, OBJECT_ID_USER, struct.pack("<d", command.value))
            log.info("Copilot: %s = %s", command.name, command.value)
        except SimConnectError as exc:
            log.warning("Copilot couldn't set %s: %s", command.name, exc)

    def _request_airport(self, dll: SimConnectApi, handle: int, icao: str, *, force: bool = False) -> None:
        if not facilities.plausible_ident(icao):
            return
        if not force and icao in self._fetched_airports:
            return
        if any(a.icao == icao for a in self._assemblers.values()):
            return  # already in flight
        request_id = self._next_facility_request
        self._next_facility_request += 1
        self._assemblers[request_id] = facilities.AirportAssembler(icao, started_t=time.monotonic())
        self._fetched_airports.add(icao)
        dll.request_facility_data(handle, DEF_FACILITY_AIRPORT, request_id, icao)
        log.info("Requesting airport data for %s", icao)
        self._request_departures(dll, handle, icao)

    def _request_departures(self, dll: SimConnectApi, handle: int, icao: str) -> None:
        if not getattr(self, "_departures_ok", False):
            return
        request_id = self._next_facility_request
        self._next_facility_request += 1
        self._departure_assemblers[request_id] = departures.DepartureAssembler(icao, started_t=time.monotonic())
        try:
            dll.request_facility_data(handle, DEF_FACILITY_DEPARTURES, request_id, icao)
        except SimConnectError as exc:
            self._departure_assemblers.pop(request_id, None)
            log.warning("Couldn't ask for the departures at %s: %s", icao, exc)

    def _request_approaches(self, dll: SimConnectApi, handle: int, icao: str) -> None:
        if not getattr(self, "_approaches_ok", False) or not facilities.plausible_ident(icao):
            return
        request_id = self._next_facility_request
        self._next_facility_request += 1
        self._approach_assemblers[request_id] = approaches.ApproachAssembler(icao, started_t=time.monotonic())
        try:
            dll.request_facility_data(handle, DEF_FACILITY_APPROACHES, request_id, icao)
        except SimConnectError as exc:
            self._approach_assemblers.pop(request_id, None)
            log.warning("Couldn't ask for the approaches at %s: %s", icao, exc)

    def _request_arrival(self, dll: SimConnectApi, handle: int, icao: str, name: str) -> None:
        if not getattr(self, "_arrivals_ok", False) or not facilities.plausible_ident(icao) or not name:
            return
        request_id = self._next_facility_request
        self._next_facility_request += 1
        self._arrival_assemblers[request_id] = arrivals.ArrivalAssembler(icao, name, started_t=time.monotonic())
        try:
            dll.request_facility_data(handle, DEF_FACILITY_ARRIVALS, request_id, icao)
            log.info("Requesting arrival %s at %s", name, icao)
        except SimConnectError as exc:
            self._arrival_assemblers.pop(request_id, None)
            log.warning("Couldn't ask for arrival %s at %s: %s", name, icao, exc)

    def _on_facility_end(self, msg: FacilityDataEnd, t: float) -> None:
        assembler = self._assemblers.pop(msg.request_id, None)
        if assembler is None:
            return
        log.info("Facility data: %s", assembler.report())
        airport = assembler.build()
        if airport is None:
            log.warning("No airport data returned for %s", assembler.icao)
            self._fetched_airports.discard(assembler.icao)
            return
        self._emit(AirportData(t=t, airport=airport))

    def _on_airport_list(self, msg: AirportList) -> None:
        self._airport_list.extend(msg.airports)
        self._airport_list_received += 1
        if self._airport_list_received < max(msg.out_of, 1) or self._position is None:
            return
        lat, lon = self._position
        # An ident that isn't letters and digits ("J@" turned up in the far north) isn't an airport: asking the sim
        # for its data only gets an exception back, and then a timeout.
        candidates = [a for a in self._airport_list if facilities.plausible_ident(a.icao)]
        if not candidates:
            return
        by_distance = sorted(candidates, key=lambda a: facilities.haversine_nm(lat, lon, a.lat, a.lon))
        self._nearest_to_fetch = by_distance[0].icao
        # The ones around, for ATC to pick a diversion from in an emergency (their layouts are fetched then).
        near = [a for a in by_distance[:NEARBY_AIRPORTS] if facilities.haversine_nm(lat, lon, a.lat, a.lon) <= NEARBY_NM]
        # Among the nearest, a city's heliports and strips ("RJ26P") can be all of them (Haneda's 40 nearest): the
        # nearest few with an ICAO code too, for a diversion and for a flight plan traffic control files from one.
        near += [a for a in by_distance[NEARBY_AIRPORTS:] if re.fullmatch(r"[A-Z]{4}", a.icao)
                 and facilities.haversine_nm(lat, lon, a.lat, a.lon) <= NEARBY_NM][:NEARBY_ICAO]
        self._emit(NearbyAirports(t=self._clock.now(), airports=tuple(
            NearbyAirport(icao=a.icao, lat=round(a.lat, 5), lon=round(a.lon, 5), elev_ft=round(a.alt_m * 3.28084))
            for a in near)))

    def _expire_assemblers(self) -> None:
        now = time.monotonic()
        for request_id, assembler in list(self._assemblers.items()):
            if now - assembler.started_t > FACILITY_TIMEOUT_S:
                log.warning("Timed out waiting for airport data for %s", assembler.icao)
                self._fetched_airports.discard(assembler.icao)
                del self._assemblers[request_id]
        for request_id, leaving in list(self._departure_assemblers.items()):
            if now - leaving.started_t > FACILITY_TIMEOUT_S:
                log.warning("Timed out waiting for the departures at %s", leaving.icao)
                del self._departure_assemblers[request_id]
        for request_id, coming in list(self._approach_assemblers.items()):
            if now - coming.started_t > FACILITY_TIMEOUT_S:
                log.warning("Timed out waiting for the approaches at %s", coming.icao)
                del self._approach_assemblers[request_id]
        for request_id, arrival in list(self._arrival_assemblers.items()):
            if now - arrival.started_t > FACILITY_TIMEOUT_S:
                log.warning("Timed out waiting for arrival %s at %s", arrival.name, arrival.icao)
                del self._arrival_assemblers[request_id]

    def _on_open(self, msg: OpenInfo) -> None:
        self._open = msg
        major = self._sim_major = msg.app_version[0]
        product = SIM_PRODUCTS.get(major, f"unknown sim (v{major})")
        log.info("Connected to %s", product)
        info = SessionInfo(
            source_kind="live",
            sim_product=product,
            sim_version=".".join(map(str, msg.app_version)),
            simconnect_version=".".join(map(str, msg.simconnect_version)),
        )
        self._set_connected(True, f"{product} {info.sim_version} ({msg.app_name})")
        self._resolve_ready(info)

    def _on_data(self, msg: ObjectData, t: float) -> None:
        if msg.request_id >= KNOB_READ_REQUEST:
            if msg.request_id - KNOB_READ_REQUEST in self._nudges and len(msg.payload) >= 8                     and msg.request_id - KNOB_READ_REQUEST not in self._nudge_at:
                self._on_nudge(msg.request_id - KNOB_READ_REQUEST, struct.unpack_from("<d", msg.payload)[0])
            hand = self._hand
            if hand is not None and isinstance(hand[0], KnobTurn) and len(msg.payload) >= 8 \
                    and KNOB_READ_REQUEST + hand[1] == msg.request_id:
                hand[0].on_value(struct.unpack_from("<d", msg.payload)[0], time.monotonic())
                if hand[0].done:
                    log.info("Copilot: %s turned to %g", hand[0].name, struct.unpack_from("<d", msg.payload)[0])
        elif msg.request_id == REQ_AI_STAND and len(msg.payload) >= 48:
            if (request_id := self._ai_stands.pop(msg.object_id, None)) is not None:
                lat, lon, _alt, _pitch, _bank, hdg = struct.unpack_from("<6d", msg.payload)
                self._emit(AiParkedBySim(t=t, request_id=request_id, object_id=msg.object_id, lat=lat, lon=lon, hdg=hdg))
        elif msg.request_id == REQ_AI_GROUND and msg.define_id == DEF_AI_GROUND and len(msg.payload) >= 24:
            if (track := self._ai_tracks.get(msg.object_id)) is not None:
                ground, cg, alt = struct.unpack_from("<3d", msg.payload)
                title = self._ai_titles.get(msg.object_id, "")
                if self._ai_rest_wait.pop(msg.object_id, None) is not None and title and title not in self._ai_rest:
                    rest = alt - ground
                    if AI_REST_FT[0] <= rest <= AI_REST_FT[1]:
                        self._ai_rest[title] = rest
                        if abs(rest - cg) > 3.0:
                            log.info("Traffic: %s sits %.1f ft up on its wheels (its centre of gravity says %.1f)",
                                     title, rest, cg)
                rest = self._ai_rest.get(title, cg)
                track.ground_ft = ground + rest
                if not track.sunk_ft and (not track.on_ground or abs(track.gs_kt) >= AI_ROLL_KT):
                    self._emit(AiGround(t=t, object_id=msg.object_id, ground_ft=ground, rest_ft=rest))
        elif msg.request_id == REQ_WATCH and self._watch:
            n = min(len(self._watch), len(msg.payload) // 8)
            values = struct.unpack_from(f"<{n}d", msg.payload)
            self._emit(AircraftVars(t=t, values=dict(zip(self._watch, values))))
        elif msg.request_id == REQ_OWNSHIP:
            self._user_object_id = msg.object_id
            ownship = self._with_radio_chosen(defs.ownship_from_raw(self._unpack(DEF_OWNSHIP, defs.OWNSHIP, msg.payload), t))
            self._position = (ownship.lat, ownship.lon)
            self._high = not ownship.on_ground and ownship.alt_agl_ft > CRUISE_AGL_FT
            self._emit(ownship)
        elif msg.request_id == REQ_IDENTITY:
            identity = defs.identity_from_raw(self._unpack(DEF_IDENTITY, defs.IDENTITY, msg.payload), t)
            if identity.title != self._identity_title:  # a new aircraft: its own controls
                self._identity_title = identity.title
                self._input_events = {}
                self._want_input_events = True
            self._emit(identity)
        elif msg.request_id in (REQ_AIRCRAFT, REQ_AIRCRAFT_EXTRA, REQ_AIRCRAFT_MORE):
            if msg.request_id == REQ_AIRCRAFT:
                self._aircraft_raw = self._unpack(DEF_AIRCRAFT, defs.AIRCRAFT, msg.payload)
            elif msg.request_id == REQ_AIRCRAFT_EXTRA:
                self._extra_raw = self._unpack(DEF_AIRCRAFT_EXTRA, defs.AIRCRAFT_EXTRA, msg.payload)
            else:
                self._more_raw = self._unpack(DEF_AIRCRAFT_MORE, defs.AIRCRAFT_MORE, msg.payload)
            if self._aircraft_raw is None:
                return
            systems = defs.systems_from_raw(self._aircraft_raw, t, self._extra_raw, self._more_raw)
            if self._systems is None or replace(systems, t=self._systems.t) != self._systems:  # only what's kept changing
                self._systems = systems
                self._emit(systems)
        elif msg.request_id == REQ_TRAFFIC_LIVERY and msg.out_of > 0:
            if self._whole(DEF_TRAFFIC_LIVERY, defs.TRAFFIC_LIVERY, msg.payload):
                self._traffic_liveries[msg.object_id] = self._unpack(DEF_TRAFFIC_LIVERY, defs.TRAFFIC_LIVERY, msg.payload)["livery"]
        elif msg.request_id == REQ_TRAFFIC_FLIGHT:
            self._on_flight(msg, t)
        elif msg.request_id == REQ_TRAFFIC_IDENT and msg.out_of > 0:
            if msg.object_id != self._user_object_id and self._whole(DEF_TRAFFIC_IDENT, defs.TRAFFIC_IDENTITY, msg.payload):
                raw = self._unpack(DEF_TRAFFIC_IDENT, defs.TRAFFIC_IDENTITY, msg.payload)
                self._emit(TrafficIdentity(t=t, object_id=msg.object_id, title=raw["title"], origin=raw["origin"],
                                           destination=raw["destination"], state=raw["state"],
                                           livery=self._traffic_liveries.get(msg.object_id, "")))
        elif msg.request_id == REQ_TRAFFIC:
            target = None
            has_data = msg.out_of > 0 and self._whole(DEF_TRAFFIC, defs.TRAFFIC, msg.payload)
            if has_data and msg.object_id != self._user_object_id:
                target = defs.traffic_from_raw(self._unpack(DEF_TRAFFIC, defs.TRAFFIC, msg.payload), msg.object_id)
            self._emit_traffic(self._traffic.add(target, msg.out_of), t)

    def _on_flight(self, msg: ObjectData, t: float) -> None:
        """One aircraft's details (``TRAFFIC_FLIGHT``); with the round's last, the ones changed since they were last sent
        (``TrafficDetails``), and the ones gone forgotten."""
        if msg.out_of > 0 and msg.object_id != self._user_object_id \
                and self._whole(DEF_TRAFFIC_FLIGHT, defs.TRAFFIC_FLIGHT, msg.payload, spare=8):
            raw = self._unpack(DEF_TRAFFIC_FLIGHT, defs.TRAFFIC_FLIGHT, msg.payload)
            self._flights_round.append(defs.flight_from_raw(raw, msg.object_id, t))
        self._flights_received += 1
        if msg.out_of > 0 and self._flights_received < msg.out_of:
            return  # (counted, not by its entry number: the sim numbers them from 0 or from 1)
        changed = [f for f in self._flights_round
                   if (old := self._flights_sent.get(f.object_id)) is None or not defs.same_flight(old, f)]
        self._flights_sent = {f.object_id: (f if f in changed else self._flights_sent[f.object_id])
                              for f in self._flights_round}
        self._flights_round, self._flights_received = [], 0
        if changed:
            self._emit(TrafficDetails(t=t, flights=tuple(changed)))

    def _emit_traffic(self, targets: tuple[TrafficTarget, ...] | None, t: float | None = None) -> None:
        if targets is not None:
            now = self._clock.now() if t is None else t
            self._emit(TrafficSnapshot(t=now, targets=self._traffic_speeds.apply(targets, now)))

    def _set_connected(self, connected: bool, detail: str) -> None:
        if not connected and self._last_connected is False:
            return  # already reported; don't repeat on every retry
        self._last_connected = connected
        self._emit(ConnectionStatus(t=self._clock.now(), connected=connected, detail=detail))

    def _emit(self, event: BusEvent) -> None:
        with suppress(RuntimeError):  # loop already closed during shutdown
            self._loop.call_soon_threadsafe(self._queue.put_nowait, event)

    def _resolve_ready(self, info: SessionInfo | None = None, error: BaseException | None = None) -> None:
        def apply() -> None:
            if self._ready.done():
                return
            if error is not None:
                self._ready.set_exception(error)
            else:
                self._ready.set_result(info)

        with suppress(RuntimeError):
            self._loop.call_soon_threadsafe(apply)


class _TrafficRound:
    """Collects the per-aircraft replies of one RequestDataOnSimObjectType into a snapshot.

    Counting replies against ``out_of`` works whether the sim numbers entries
    from 0 or 1. If a round gets no replies at all (nothing in range), the next
    ``begin()`` reports it as an empty snapshot.
    """

    def __init__(self) -> None:
        self._targets: list[TrafficTarget] = []
        self._received = 0
        self._active = False

    def begin(self) -> tuple[TrafficTarget, ...] | None:
        unfinished = tuple(self._targets) if self._active else None
        self._targets, self._received, self._active = [], 0, True
        return unfinished

    def add(self, target: TrafficTarget | None, out_of: int) -> tuple[TrafficTarget, ...] | None:
        if not self._active:
            return None  # late reply for a round already reported
        self._received += 1
        if target is not None:
            self._targets.append(target)
        if out_of == 0 or self._received >= out_of:
            self._active = False
            return tuple(self._targets)
        return None


def _lifecycle_event(msg: EventInfo, t: float) -> SimLifecycle | None:
    if msg.event_id == EVT_SIM_START:
        return SimLifecycle(t=t, kind="sim_start")
    if msg.event_id == EVT_SIM_STOP:
        return SimLifecycle(t=t, kind="sim_stop")
    if msg.event_id == EVT_PAUSE:
        if msg.data == 0:
            return SimLifecycle(t=t, kind="unpaused")
        flags = ",".join(name for bit, name in PAUSE_FLAGS.items() if msg.data & bit)
        return SimLifecycle(t=t, kind="paused", detail=flags)
    if msg.event_id == EVT_FLIGHT_LOADED:
        return SimLifecycle(t=t, kind="flight_loaded", detail=msg.filename or "")
    if msg.event_id == EVT_AIRCRAFT_LOADED:
        return SimLifecycle(t=t, kind="aircraft_loaded", detail=msg.filename or "")
    if msg.event_id == EVT_CRASHED:
        return SimLifecycle(t=t, kind="crashed")
    return None


def _next_deadline(previous: float, period: float, now: float) -> float:
    candidate = previous + period
    return candidate if candidate > now else now + period
