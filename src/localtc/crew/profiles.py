"""Aircraft profiles: how this aircraft's flaps are named and moved, its placard speeds, and any action sent some
other way than the sim's standard key event (an add-on's own event or L:var).

A profile is a TOML file in ``crew/profiles/`` (shipped) or ``%LOCALAPPDATA%\\LocalTC\\profiles`` (the pilot's own,
which win). The aircraft is matched by its title or ATC model ("A20N", "Airbus A320neo"); anything else gets
``stock``: standard key events, detents counted from the aircraft, no placard speeds.
"""

import logging
import operator
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

SHIPPED = Path(__file__).with_name("profiles")


@dataclass(frozen=True)
class Write:
    """One action sent another way: a key event (``event``, with ``value``), or an L:var (``lvar``; several, comma
    separated, for a switch each side) set to ``on``/``off`` or the action's value."""

    event: str = ""
    value: int | None = None
    lvar: str = ""
    input: str = ""  # an input event by name ("LIGHTING_LANDING_1"), set to ``on``/``off`` or the value
    unit: str = "number"
    on: float = 1.0
    off: float = 0.0
    # A knob that turns a step at a time (an MSFS 2024 FCU: +1/-1 a step, whatever it's set to): turned until the
    # variable it drives reads the value. ``step``: one step's change of the reading ("1000" for an altitude knob in
    # thousands); ``var``/``var_unit``: the reading, if not the action's usual one.
    knob: str = ""
    # An encoder L:var (``lvar`` with ``encoder = true``) that turns by how much it changes, with nothing to read the
    # value back by: turned ``stop`` clicks (past its lowest, where it reads ``low``), then up to the value.
    encoder: bool = False
    stop: float = 0.0
    low: float = 0.0
    step: float = 1.0
    var: str = ""
    var_unit: str = ""
    # An add-on's clickspots (the FSLabs Airbus): ``click_up`` / ``click_down`` raise / lower ``var`` a click at a time
    # (``click_event``, its ROTOR_BRAKE codes), turned until ``var`` reads ``on``/``off`` or the value times ``scale``.
    # ``knobs``: several in turn, each {up, down, step, div, mod, learn} (a radio's MHz, then its kHz); ``press``: codes
    # clicked after (a transfer button: press, release); ``keys``: a keypad, a code for each character, each followed
    # by itself plus ``release`` (a transponder's digits).
    click_event: str = "ROTOR_BRAKE"
    click_up: int = 0
    click_down: int = 0
    scale: float = 1.0
    learn: bool = False
    knobs: tuple[dict, ...] = ()
    press: tuple[int, ...] = ()
    keys: dict[str, int] = field(default_factory=dict)
    release: int = 0
    clear: int = 0  # a keypad's key that rubs out a digit (CLR): pressed once a digit first, the code typed after
    # A keypad on the aircraft's own input events instead of clickspots (the iniBuilds A330's transponder,
    # "AIRLINER_TCAS_1"): each key's input event, and its CLR's
    key_inputs: dict[str, str] = field(default_factory=dict)
    clear_input: str = ""
    gap_s: float = 0.0  # between one click and the next (0: the usual): a slow keypad's
    # A switch to put somewhere first, when the value wants it ("fine" = an FCU altitude that isn't a whole thousand:
    # the 100/1,000 switch at 100): ``fine_var`` reads ``fine_value`` there, ``fine_codes`` put it there.
    fine_var: str = ""
    fine_value: float = 0.0
    fine_codes: tuple[int, ...] = ()
    # ... or an input event set to ``fine_value`` for a value between thousands, to ``coarse_value`` for a whole
    # thousand (the stock A320neo V2's AIRLINER_FCU_ALT_UNITS: 3,500 couldn't be set with the knob in thousands)
    fine_input: str = ""
    coarse_value: float = 1.0
    # ... or an L:var (the Fenix's L:S_FCU_ALTITUDE_SCALE), the knob then a hundred a click
    fine_lvar: str = ""

    @property
    def clicks(self) -> bool:
        return bool(self.click_up or self.click_down or self.knobs or self.press or self.keys or self.key_inputs)


# A reading of the aircraft's own variables, for a field of the sim's state ("L:VC_GEAR_Lever >= 50"): the variable, and
# optionally an operator and a number.
# An L:var, or one of the sim's own variables as a number ("A:CABIN SEATBELTS ALERT SWITCH == 0": the stock 737 MAX's
# three-way switch, read as on/off, had its sign on when it was off and off when it was on)
READ = re.compile(r"^\s*(L:[\w.]+|A:[A-Za-z0-9_: ]+?)\s*(?:(>=|<=|==|!=|>|<|/|\*)\s*(-?[\d.]+))?\s*$")


def var_name(read: str) -> str:
    """The name a variable of a ``reads`` expression is asked for (and comes back) by: an L:var as written, one of the
    sim's own without its "A:"."""
    return read[2:].strip() if read.startswith("A:") else read
OPS = {">=": operator.ge, "<=": operator.le, "==": operator.eq, "!=": operator.ne, ">": operator.gt, "<": operator.lt,
       "/": operator.truediv, "*": operator.mul}


def read_var(expr: str, values: dict[str, float]) -> float | bool | None:
    """``expr`` worked out from the variables read (None while its variable hasn't been)."""
    try:
        return float(expr)  # a fixed number ("4": the detents the sim miscounts)
    except ValueError:
        pass
    m = READ.match(expr)
    if not m or var_name(m.group(1)) not in values:
        return None
    value = values[var_name(m.group(1))]
    return OPS[m.group(2)](value, float(m.group(3))) if m.group(2) else value


@dataclass(frozen=True)
class Profile:
    name: str = "stock"
    match: tuple[str, ...] = ()
    # The simulator it's for: "msfs", "xplane", or "" both (the stock profile). A profile naming an aircraft is MSFS's
    # unless it says: its input events and L:vars mean nothing to X-Plane, whose aircraft have datarefs and commands.
    sim: str = ""
    flaps: str = "set"  # "set": FLAPS_SET with the handle position; "detents": FLAPS_UP, FLAPS_1..3, FLAPS_DOWN
    detents: tuple[str, ...] = ()  # names by handle index ("up", "1", "2", "3", "full"); () counted from the aircraft
    aliases: dict[str, str] = field(default_factory=dict)
    vfe: tuple[float, ...] = ()  # the highest speed for each detent (0: none)
    gear_extend_kt: float = 0.0  # 0: unknown, not checked
    gear_retract_kt: float = 0.0
    gear_extended_kt: float = 0.0
    first_detent_ground: str = ""  # how the first detent is said on the ground ("1+F")
    actions: dict[str, Write] = field(default_factory=dict)
    # For the copilot's callouts: the takeoff speed check ("eighty knots"; Airbus "one hundred knots"), the rollout
    # call ("sixty knots"; Airbus "seventy knots"), the speed limit (0: the sim's overspeed warning only), whether
    # there are ground spoilers to call, the lowest detent that's landing flaps ("": the last but one), the fastest
    # taxi.
    speed_check_kt: int = 80
    rollout_call_kt: int = 60
    vmo_kt: float = 0.0
    spoilers: bool = False
    landing_detent: str = ""
    taxi_max_kt: float = 30.0
    # The autobrake switch's positions by the sim's AUTO BRAKE SWITCH CB value ("off", "low", ...): () unknown, and then
    # nothing is said about the autobrake rather than a guess. Reversers: True/False, or None to go by the engines
    # (jets have them). The highest level a step climb is suggested to, and the runway below which a landing without
    # the autobrake gets a word.
    autobrake: tuple[str, ...] = ()
    reversers: bool | None = None
    ceiling_ft: int = 41000
    short_runway_ft: int = 7000
    # What the copilot can do and see in this aircraft. ``hands``: its switches move with the sim's events (an add-on
    # with its own systems, the FSLabs Airbus, ignores them: the copilot calls, it doesn't reach). ``reads_flaps`` /
    # ``reads_autopilot``: the sim's flap handle and autopilot variables follow the aircraft's own (not in the FSLabs).
    hands: bool = True
    reads_flaps: bool = True
    reads_autopilot: bool = True
    # The actions the copilot can't do in this aircraft ("heading": nothing reaches it, or nothing to set it by): left
    # to the pilot, said so, from the start.
    cannot: tuple[str, ...] = ()
    # Readings that don't follow this aircraft's own switch ("light_landing"): what's sent there isn't checked.
    unread: tuple[str, ...] = ()
    # The FCU's altitude is AUTOPILOT ALTITUDE LOCK VAR at this index (3 in the A32NX-based aircraft), not 0.
    altitude_index: int = 0
    # The aircraft's own variables for the sim's (``[reads]``: ``light_landing = "L:VC_..._Switch >= 15"``), where the
    # sim's don't follow its switches: what the copilot checks and watches by. A field of OwnshipState or
    # AircraftSystems; a bool field takes a comparison, a number field the variable (divided or multiplied).
    reads: dict[str, str] = field(default_factory=dict)

    @property
    def watch(self) -> tuple[str, ...]:
        """The variables to read for this aircraft: its ``reads``, and the switches its actions look at first."""
        names = [var_name(m.group(1)) for expr in self.reads.values() if (m := READ.match(expr))]
        names += [w.fine_var for w in self.actions.values() if w.fine_var]
        return tuple(dict.fromkeys(names))

    def autobrake_name(self, position: int) -> str:
        """The switch position as said ("medium"), or "" when this aircraft's positions aren't known."""
        return self.autobrake[position] if 0 <= position < len(self.autobrake) else ""

    def matches(self, title: str, model: str) -> bool:
        return self.match_length(title, model) > 0

    def match_length(self, title: str, model: str) -> int:
        """How specific the match is: the longest of its names in the title or model (0: none). "FSLabs" in "FSLabs
        A321-211" beats "A321"."""
        words = f"{title} {model}".upper()
        return max((len(m) for m in self.match if m and m.upper() in words), default=0)

    def detent_index(self, name: str, positions: int) -> int | None:
        """The handle index of a detent as the pilot says it ("2", "full", "one plus f", "up"), or None."""
        name = self.aliases.get(name.lower(), name.lower())
        if self.detents:
            if name in self.detents:
                return self.detents.index(name)
            # "Flaps four" on an Airbus is full: the last detent by its number, when the detents are counted.
            if name.isdigit() and int(name) == len(self.detents) - 1:
                return len(self.detents) - 1
            return None
        if name in ("up", "zero", "0"):
            return 0
        if name == "full":
            return positions or None
        return int(name) if name.isdigit() and (not positions or int(name) <= positions) else None

    def detent_name(self, index: int, positions: int, *, on_ground: bool = False) -> str:
        if index == 1 and on_ground and self.first_detent_ground:
            return self.first_detent_ground
        if self.detents and 0 <= index < len(self.detents):
            return self.detents[index]
        if index == 0:
            return "up"
        return "full" if positions and index == positions and positions > 1 else str(index)

    def vfe_for(self, index: int) -> float:
        return self.vfe[index] if 0 <= index < len(self.vfe) else 0.0

    def landing_index(self, positions: int) -> int:
        """The lowest handle position that's landing flaps."""
        if self.landing_detent and (i := self.detent_index(self.landing_detent, positions)) is not None:
            return i
        return max(positions - 1, 1)


def parse(data: dict) -> Profile:
    a = data.get("aircraft", {})
    actions = {name: Write(**{k: tuple(v) if isinstance(v, list) else v for k, v in spec.items()
                              if k in Write.__dataclass_fields__})
               for name, spec in data.get("actions", {}).items()}
    return Profile(
        name=str(a.get("name", "stock")), match=tuple(a.get("match", ())), flaps=str(a.get("flaps", "set")),
        sim=str(a.get("sim", "msfs" if a.get("match") else "")).lower(),
        detents=tuple(str(d).lower() for d in a.get("detents", ())),
        aliases={str(k).lower(): str(v).lower() for k, v in a.get("aliases", {}).items()},
        vfe=tuple(float(v) for v in a.get("vfe", ())), gear_extend_kt=float(a.get("gear_extend_kt", 0)),
        gear_retract_kt=float(a.get("gear_retract_kt", 0)), gear_extended_kt=float(a.get("gear_extended_kt", 0)),
        first_detent_ground=str(a.get("first_detent_ground", "")), actions=actions,
        speed_check_kt=int(a.get("speed_check_kt", 80)), rollout_call_kt=int(a.get("rollout_call_kt", 60)),
        vmo_kt=float(a.get("vmo_kt", 0)), spoilers=bool(a.get("spoilers", False)),
        landing_detent=str(a.get("landing_detent", "")).lower(), taxi_max_kt=float(a.get("taxi_max_kt", 30)),
        autobrake=tuple(str(x).lower() for x in a.get("autobrake", ())),
        reversers=bool(a["reversers"]) if "reversers" in a else None, ceiling_ft=int(a.get("ceiling_ft", 41000)),
        short_runway_ft=int(a.get("short_runway_ft", 7000)), hands=bool(a.get("hands", True)),
        reads_flaps=bool(a.get("reads_flaps", True)), reads_autopilot=bool(a.get("reads_autopilot", True)),
        cannot=tuple(str(x) for x in a.get("cannot", ())), unread=tuple(str(x) for x in a.get("unread", ())),
        altitude_index=int(a.get("altitude_index", 0)), reads={str(k): str(v) for k, v in data.get("reads", {}).items()},
    )


def load_all(user_dir: Path | None = None, sim: str = "") -> list[Profile]:
    """The pilot's profiles first (they win), then the shipped ones; ``stock`` last. ``sim``: only that simulator's
    ("msfs", "xplane"; "" every one)."""
    out: list[Profile] = []
    for directory in (user_dir, SHIPPED):
        if directory is None or not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.toml")):
            try:
                out.append(parse(tomllib.loads(path.read_text(encoding="utf-8"))))
            except (OSError, tomllib.TOMLDecodeError, TypeError, ValueError) as exc:
                log.warning("Aircraft profile %s not used: %s", path.name, exc)
    if sim:
        out = [p for p in out if p.sim in ("", sim)]
    return sorted(out, key=lambda p: not p.match)  # the catch-all stock profile after the specific ones


def for_aircraft(profiles: list[Profile], title: str, model: str) -> Profile:
    """The profile that names the aircraft most specifically (the pilot's own first on a tie), else ``stock``."""
    best = max(profiles, key=lambda p: p.match_length(title, model), default=None)
    if best is not None and best.match_length(title, model) > 0:
        return best
    return next((p for p in profiles if not p.match), Profile())
