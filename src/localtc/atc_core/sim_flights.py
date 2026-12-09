"""What the sim's own AI says of its aircraft (``TrafficFlight``), read the way ATC needs it.

MSFS flies its traffic through states ("STATE_SLEEP" at the gate until its departure time, "STATE_PUSH_BACK_BEGIN",
"STATE_TAXI_FOR_TAKEOFF", "STATE_TAXI_ONTO_RUNWAY", "STATE_TAKEOFF", "STATE_ENROUTE_AS_FILED", "STATE_LANDING",
"STATE_LANDING_ROLLOUT", "STATE_TAXI_TO_PARKING", "STATE_SUPPORT_POSTFLIGHT"), each with the runway and stand it was
given and its radio on the controller it's talking to. Before, ATC guessed all of that from where an aircraft stood
and how fast it went: an AI asleep at its gate for another forty minutes was pushed back, and a departure was told a
runway it wasn't going to.
"""

import re

from localtc.atc_core.airport import aircraft_size
from localtc.atc_core.values import clean_sim_name
from localtc.sim_api import Airport, TrafficFlight

# The stages ATC works with, from the sim's states (matched by their words: the list isn't published whole).
STAGES = (
    # Not the sim's ATC traffic at all: an aircraft another add-on (LocalTC, FSLTL) created and flies. Not "parked":
    # LocalTC's own airliners in the cruise showed "at the gate" on their cards.
    ("INIT_CONFIRM", ""),
    ("POSTFLIGHT", "postflight"), ("DEBOARD", "postflight"), ("SUPPORT", "postflight"),
    ("PUSH_BACK", "pushing"), ("PUSHBACK", "pushing"),
    ("TAXI_TO_PARKING", "taxi_in"), ("TAXI_IN", "taxi_in"),
    ("TAXI_ONTO_RUNWAY", "lining_up"), ("WAIT_FOR_TAKEOFF", "lining_up"), ("LINE_UP", "lining_up"),
    ("TAXI_FOR_TAKEOFF", "taxi_out"), ("TAXI_TO_RUNWAY", "taxi_out"), ("TAXI_OUT", "taxi_out"),
    ("LANDING_ROLLOUT", "rollout"), ("ROLLOUT", "rollout"),
    ("TAKEOFF", "takeoff"),
    ("LANDING", "landing"), ("APPROACH", "landing"), ("FINAL", "landing"),
    ("ENROUTE", "enroute"), ("CLIMB", "enroute"), ("CRUISE", "enroute"), ("DESCEN", "enroute"),
    ("SLEEP", "parked"), ("INIT", "parked"), ("FLIGHT_PLAN", "parked"), ("WAIT", "parked"),
)
# A frequency's kind in the sim's airport data, as the controller ATC has for it.
CONTROLLERS = {"ground": "ground", "tower": "tower", "clearance": "clearance", "clearance_pretaxi": "clearance",
               "remote_clearance": "clearance", "approach": "approach", "departure": "departure", "center": "center"}
PUSH_SOON_S = 180.0  # asleep at its gate and due off within this: it calls for its push


def stage(flight: TrafficFlight | None) -> str:
    """"parked", "pushing", "taxi_out", "lining_up", "takeoff", "enroute", "landing", "rollout", "taxi_in",
    "postflight", or "" (not the sim's AI, or a state not known)."""
    state = (flight.state if flight is not None else "").upper()
    if not state:
        return ""
    return next((name for word, name in STAGES if word in state), "")


def stand(flight: TrafficFlight | None) -> str:
    """The stand it was given, as the sim names it: "Gate 22E" of "Gate 22E, GATE med, AAL,BAW,IBE"; "" for none."""
    return (flight.parking if flight is not None else "").split(",", 1)[0].strip()


def stand_airlines(flight: TrafficFlight | None) -> tuple[str, ...]:
    """The airlines the scenery gave its stand ("AAL", "BAW", "IBE"): what's after the stand's size."""
    parts = [p.strip().upper() for p in (flight.parking if flight is not None else "").split(",")[2:]]
    return tuple(p.split()[0] for p in parts if p and re.fullmatch(r"[A-Z0-9]{2,3}( \(.*)?", p))


def stand_key(name: str) -> str:
    """A stand's name to compare by: the sim's AI says "Ramp 229" and "Gate D 60N", its airport data "PARKING 229"
    and "GATE D 60N"."""
    return re.sub(r"[^A-Z0-9]", "", name.upper()).replace("RAMP", "PARKING")


def controller_on(airport: Airport | None, mhz: float) -> str:
    """Whose frequency ``mhz`` is at ``airport`` ("ground", "tower", "clearance", "approach", "departure",
    "center"), or "" (not one of the airport's, or not known)."""
    if airport is None or mhz <= 0:
        return ""
    kinds = {CONTROLLERS.get(f.kind, "") for f in airport.frequencies if abs(f.mhz - mhz) < 0.003}
    kinds.discard("")
    return kinds.pop() if len(kinds) == 1 else ""


def runway_end(ends, ident: str):
    """The runway end the sim's AI was given ("8R", "9", "27"), among ``ends`` (idents "08R" or "8R" as the
    airport's data has them); None if there's none."""
    want = ident.strip().upper()
    if not want:
        return None
    m = re.fullmatch(r"0*(\d{1,2})([LRCWAB]?)", want)
    if m is None:
        return next((e for e in ends if e.ident.upper() == want), None)
    number, side = int(m.group(1)), m.group(2)
    for e in ends:
        n = re.fullmatch(r"0*(\d{1,2})([LRCWAB]?)", e.ident.upper())
        if n is not None and int(n.group(1)) == number and n.group(2) == side:
            return e
    return None


def aircraft_type(atc_model: str, title: str = "") -> str:
    """An aircraft's type: its ICAO designator where the sim's model words or its title give one ("737" and
    "FSLTL_FAIB_B738_AAL-American" are a B738, "AC_MODEL_PRAETOR" an E550), else the sim's word for it."""
    word = clean_sim_name(atc_model)
    from_word, from_title = aircraft_size.designator(word), aircraft_size.designator(title) if title else ""
    if from_title and (not from_word or word[:1].isdigit() or from_title[:3] == from_word[:3]):
        return from_title  # the title's exact one: FSLTL's "777" is its title's B77L
    return from_word or from_title or word
