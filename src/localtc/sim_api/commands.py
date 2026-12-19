"""Commands a consumer can send to a SimSource."""

from typing import Union

import msgspec


class SimCommand(msgspec.Struct, frozen=True, kw_only=True, tag_field="command"):
    pass


class RequestAirportData(SimCommand, tag="request_airport_data"):
    """Fetch an airport's layout; the source answers with an ``AirportData`` event."""

    icao: str


class RequestApproaches(SimCommand, tag="request_approaches"):
    """Fetch an airport's instrument approaches with their transitions; answered with ``ApproachesData``."""

    icao: str


class RequestDepartures(SimCommand, tag="request_departures"):
    """Fetch an airport's departure procedures (SIDs); answered with ``DeparturesData``. (An airport whose layout came
    from LocalTC's cache has none of its SIDs with it.)"""

    icao: str


class RequestArrival(SimCommand, tag="request_arrival"):
    """Fetch an airport's arrival procedure (STAR) by name, with its restrictions; answered with ``ArrivalData``."""

    icao: str
    name: str


class SetComFrequency(SimCommand, tag="set_com_frequency"):
    """Tune a COM radio's active frequency (the copilot changing frequencies)."""

    hz: int  # e.g. 120425000; 25 kHz channel names like "120.42" must already be expanded
    radio: int = 1


class SelectRadio(SimCommand, tag="select_radio"):
    """Transmit on this COM (the app's radio bar). The aircraft's selector is told too, but many add-ons have their own."""

    radio: int = 1


class SendSimEvent(SimCommand, tag="send_sim_event"):
    """A key event, as the sim's controls send it ("GEAR_DOWN", "FLAPS_SET" with 0-16383, "HEADING_BUG_SET" with
    270): the copilot working the aircraft (localtc.crew)."""

    name: str
    value: int = 0
    index: int = 0  # which one, for events that take it second (KOHLSMAN_SET: 2 is the first officer's altimeter)


class SetInputEvent(SimCommand, tag="set_input_event"):
    """Move a cockpit control through its input event (a B: var, "LIGHTING_LANDING_1"), the way the
    aircraft's own switches do: what an aircraft whose panel ignores the old key events needs. The name as the
    aircraft lists it (case doesn't matter)."""

    name: str
    value: float = 0.0


class TurnKnob(SimCommand, tag="turn_knob"):
    """Turn a knob that moves a step at a time (an MSFS 2024 FCU knob's input event, +1/-1 whatever it's set to)
    until ``var`` reads ``target``: read, a few steps, read again (sim_bridge/knob.py). ``step``: one step's change of
    the reading; ``wrap`` 360 for a heading."""

    name: str
    var: str
    unit: str
    target: float
    step: float = 1.0
    wrap: float = 0.0
    # A clickspot instead of an input event: ``event`` (an add-on's, "ROTOR_BRAKE") with ``up`` for a step that raises
    # the reading and ``down`` for one that lowers it (the FSLabs Airbus's cockpit). ``learn``: the first step is one,
    # and what it moved is the step from then on (an FCU altitude knob at 100 or 1,000 a click). ``div`` / ``mod``:
    # the reading compared is ``value // div`` or ``value % mod`` (a radio's MHz knob, then its kHz one).
    event: str = ""
    up: int = 0
    down: int = 0
    learn: bool = False
    div: float = 0.0
    mod: float = 0.0
    burst: int = 20  # steps at most between reads (the FSLabs's RMP knob speeds up after two)
    # An encoder's counter instead (``name`` an L:var, the Fenix's L:E_FCU_ALTITUDE): the steps added to it at once, as
    # many as the reading is away from the target (``burst`` at most).
    counter: bool = False


class ClickSequence(SimCommand, tag="click_sequence"):
    """Clickspots one after another, a little apart (press, release; a transponder's digits): ``event`` with each of
    ``codes``. The copilot's hands do one thing at a time: this and ``TurnKnob`` wait their turn."""

    name: str
    codes: tuple[int, ...]
    event: str = "ROTOR_BRAKE"
    gap_s: float = 0.15
    inputs: tuple[str, ...] = ()  # input events pressed one after another instead (a keypad on them): ``codes`` unused


class WatchVars(SimCommand, tag="watch_vars"):
    """Read these variables (an add-on's L:vars, its switches as the copilot sees them) every second, as
    ``AircraftVars``; an empty list stops it. ``owner``: whose list it is (the copilot's profile, Airport Ops, the
    cabin crew): each has its own, and all of them are read."""

    names: tuple[str, ...] = ()
    owner: str = ""


class NudgeVar(SimCommand, tag="nudge_var"):
    """Add to a counter variable, one amount after another: an add-on's encoder that turns by how much its L:var
    changes (the Fenix's FCU knobs, L:E_FCU_SPEED: +50 is 50 clicks). The variable is read first."""

    name: str
    deltas: tuple[float, ...]


class SetAiVar(SimCommand, tag="set_ai_var"):
    """A variable of an AI aircraft LocalTC created (its traffic): its airline and flight number for ATC ("ATC
    AIRLINE", "ATC FLIGHT NUMBER", "ATC ID": ``text``), or a number."""

    object_id: int
    name: str
    unit: str = ""
    value: float = 0.0
    text: str = ""


class SpawnAiAircraft(SimCommand, tag="spawn_ai_aircraft"):
    """Put an aircraft in the sim (LocalTC's traffic). ``kind`` "parked": a non-ATC aircraft where it's put, still
    until ``AiTrack`` moves it; "parked_atc": parked by the sim's own ATC at ``airport``, on a stand the sim picks, so
    the stand's jetway comes to it (MSFS 2024: the bridge says where with ``AiParkedBySim``; elsewhere it's "parked" at
    ``lat``/``lon``); "enroute": flying ``plan`` (a .PLN path, without the extension) under the sim's own AI. The sim
    answers with ``AiObjectAssigned``."""

    request_id: int
    kind: str  # parked, parked_atc, enroute
    title: str
    livery: str = ""
    tail: str = ""
    flight_number: int = -1
    lat: float = 0.0
    lon: float = 0.0
    alt_ft: float = 0.0
    heading: float = 0.0
    on_ground: bool = True
    airspeed_kt: float = 0.0
    plan: str = ""
    plan_position: float = 0.0
    airport: str = ""  # parked_atc: the airport (ICAO)


class SpawnVehicle(SimCommand, tag="spawn_vehicle"):
    """Put one of the sim's ground vehicles in (traffic/vehicles.py), by its title: moved by ``AiTrack``, taken away by
    ``RemoveAiAircraft``. The sim answers with ``AiObjectAssigned``."""

    request_id: int
    title: str
    lat: float
    lon: float
    heading: float = 0.0


class RemoveAiAircraft(SimCommand, tag="remove_ai_aircraft"):
    """Take out an aircraft LocalTC created (only those: the sim's own can't be removed)."""

    object_id: int


class EnumerateModels(SimCommand, tag="enumerate_models"):
    """Ask for the installed aircraft and liveries (answered with ``ModelList``)."""


class AiTrack(SimCommand, tag="ai_track"):
    """Where one of LocalTC's aircraft is now and how it's moving: the bridge holds it still (frozen against the sim's
    own physics), carries it on from here every frame (dead reckoning on its speed, climb and turn), and eases out the
    difference from where it was being shown over ``blend_s``, so it never jumps. On the ground its height is the
    ground's under it (``alt_ft`` is then ignored)."""

    object_id: int
    lat: float
    lon: float
    alt_ft: float = 0.0
    hdg: float = 0.0
    gs_kt: float = 0.0
    vs_fpm: float = 0.0
    turn_dps: float = 0.0  # degrees a second, right positive
    on_ground: bool = True
    pitch: float = 0.0  # degrees, nose up positive
    bank: float = 0.0  # degrees, right positive
    blend_s: float = 3.0
    steer_deg: float = 0.0  # its nose wheel on the ground, degrees, right positive
    sunk_ft: float = 0.0  # kept this far under where it is, out of sight (an arrival's copy loading beside it)


class AiLights(SimCommand, tag="ai_lights"):
    """One of LocalTC's aircraft's gear and lights (sent when they change)."""

    object_id: int
    gear_down: bool = True
    landing: bool = False
    taxi: bool = False
    beacon: bool = False
    strobe: bool = False
    nav: bool = True
    logo: bool = False
    # Its engines: running from the beacon on (pushback, taxi, flying), off parked. A non-ATC aircraft is made cold and
    # dark: flown about with them off, the traffic looked like gliders.
    engines: bool = False


class SetSimVar(SimCommand, tag="set_sim_var"):
    """Write a variable an aircraft exposes, for the switches its key events don't reach: an add-on's L:var
    ("L:INI_SEATBELTS_SWITCH") in MSFS 2024."""

    name: str
    unit: str = "number"
    value: float = 0.0


class GroundMarks(SimCommand, tag="ground_marks"):
    """The taxi guidance's marks on the ground, all of them as they should be now (the bridge makes the new ones,
    takes away the ones gone, and leaves the rest where they are): (key, "arrow" or "stop", lat, lon, true heading)
    each. Empty: none."""

    marks: tuple[tuple[str, str, float, float, float], ...] = ()


AnySimCommand = Union[RequestAirportData, RequestArrival, RequestApproaches, SetComFrequency, SelectRadio, SendSimEvent, SetSimVar, SetInputEvent, TurnKnob, NudgeVar, SetAiVar,
                      ClickSequence, WatchVars, AiTrack, AiLights,
                      SpawnAiAircraft, SpawnVehicle, RemoveAiAircraft, EnumerateModels, GroundMarks]
