"""The copilot's hands and ATC's radio on X-Plane: each of LocalTC's commands (MSFS's key events by name, the radio,
the transponder) as an X-Plane dataref to write or a command to press.

An aircraft profile can name X-Plane's own as well: an event with a "/" in it is an X-Plane command
("laminar/B738/autopilot/cmd_a_press"), a variable with one a dataref ("laminar/B738/toggle_switch/seatbelt_sign").
"""

from dataclasses import dataclass
from typing import Any

from localtc.sim_api.commands import SelectRadio, SendSimEvent, SetComFrequency, SetSimVar, SimCommand


@dataclass(frozen=True)
class Write:
    dataref: str
    value: Any
    index: int | None = None


@dataclass(frozen=True)
class Press:
    command: str
    duration_s: float = 0.0


Op = Write | Press

LIGHTS = {"LANDING_LIGHTS_SET": "sim/cockpit2/switches/landing_lights_on", "TAXI_LIGHTS_SET": "sim/cockpit2/switches/taxi_light_on",
          "STROBES_SET": "sim/cockpit2/switches/strobe_lights_on", "BEACON_LIGHTS_SET": "sim/cockpit2/switches/beacon_on",
          "NAV_LIGHTS_SET": "sim/cockpit2/switches/navigation_lights_on"}
PRESSES = {
    "GEAR_DOWN": "sim/flight_controls/landing_gear_down", "GEAR_UP": "sim/flight_controls/landing_gear_up",
    "AUTOPILOT_ON": "sim/autopilot/servos_on", "AUTOPILOT_OFF": "sim/autopilot/servos_toggle",  # (said only when on)
    "AUTO_THROTTLE_ARM": "sim/autopilot/autothrottle_toggle", "AP_HDG_HOLD_ON": "sim/autopilot/heading",
    "AP_NAV1_HOLD_ON": "sim/autopilot/NAV", "AP_APR_HOLD_ON": "sim/autopilot/approach",
    "AP_ALT_HOLD_ON": "sim/autopilot/altitude_hold", "AP_VS_ON": "sim/autopilot/vertical_speed",
    "FLIGHT_LEVEL_CHANGE_ON": "sim/autopilot/level_change", "APU_STARTER": "sim/electrical/APU_start",
    "APU_OFF_SWITCH": "sim/electrical/APU_off", "CABIN_SEATBELTS_ALERT_SWITCH_TOGGLE": "sim/systems/seatbelt_sign_toggle",
    "COM_STBY_RADIO_SWAP": "sim/radios/com1_standy_flip", "COM2_RADIO_SWAP": "sim/radios/com2_standy_flip",
    "XPNDR_IDENT_ON": "sim/transponder/transponder_ident",
}
WRITES = {  # event -> dataref, how its value becomes the dataref's
    "HEADING_BUG_SET": ("sim/cockpit2/autopilot/heading_dial_deg_mag_pilot", float),
    "AP_ALT_VAR_SET_ENGLISH": ("sim/cockpit2/autopilot/altitude_dial_ft", float),
    "AP_SPD_VAR_SET": ("sim/cockpit2/autopilot/airspeed_dial_kts_mach", float),
    "AP_VS_VAR_SET_ENGLISH": ("sim/cockpit2/autopilot/vvi_dial_fpm", float),
    "PARKING_BRAKE_SET": ("sim/cockpit2/controls/parking_brake_ratio", lambda v: 1.0 if v else 0.0),
    "XPNDR_SET": ("sim/cockpit2/radios/actuators/transponder_code", lambda v: int(f"{int(v):x}")),  # BCD 0x1200: 1200
    "COM_STBY_RADIO_SET_HZ": ("sim/cockpit2/radios/actuators/com1_standby_frequency_hz_833", lambda v: int(round(v / 1000))),
    "COM2_STBY_RADIO_SET_HZ": ("sim/cockpit2/radios/actuators/com2_standby_frequency_hz_833", lambda v: int(round(v / 1000))),
    "COM_RADIO_SET_HZ": ("sim/cockpit2/radios/actuators/com1_frequency_hz_833", lambda v: int(round(v / 1000))),
    "COM2_RADIO_SET_HZ": ("sim/cockpit2/radios/actuators/com2_frequency_hz_833", lambda v: int(round(v / 1000))),
}
SPOILERS = {"SPOILERS_ARM_ON": -0.5, "SPOILERS_ARM_OFF": 0.0, "SPOILERS_ON": 1.0, "SPOILERS_OFF": 0.0}
FLAP_DETENTS = ("FLAPS_UP", "FLAPS_1", "FLAPS_2", "FLAPS_3", "FLAPS_DOWN")
FLAPS_MAX = 16383  # MSFS's FLAPS_SET full travel
# MSFS's TRANSPONDER STATE (0 off, 1 standby, 2 test, 3 on, 4 alt, 5 ground) as X-Plane's mode
XPDR_STATES = {0: 0, 1: 1, 2: 4, 3: 2, 4: 3, 5: 5}
FLAP_HANDLE = "sim/cockpit2/controls/flap_handle_request_ratio"
# X-Plane's autobrake switch: 0 RTO, 1 off, 2-5 the levels up to max
AUTOBRAKE = "sim/cockpit2/switches/auto_brake_level"
AUTOBRAKE_LEVELS = {"AUTOBRAKE_DISARM": 1, "AUTOBRAKE_LO_SET": 2, "AUTOBRAKE_MED_SET": 3, "AUTOBRAKE_HI_SET": 5}


def translate(command: SimCommand, flap_detents: int = 0) -> list[Op]:
    """What X-Plane is asked to do for one of LocalTC's commands ([] for one it has nothing for: the AI traffic's,
    MSFS's own input events and clickspots)."""
    if isinstance(command, SetComFrequency):
        khz = int(round(command.hz / 1000))
        return [Write(f"sim/cockpit2/radios/actuators/com{2 if command.radio == 2 else 1}_frequency_hz_833", khz)]
    if isinstance(command, SelectRadio):
        return [Write("sim/cockpit2/radios/actuators/audio_com_selection", 7 if command.radio == 2 else 6)]
    if isinstance(command, SetSimVar):
        if "/" in command.name:
            return [Write(command.name, command.value)]
        if command.name.upper().startswith("TRANSPONDER STATE"):
            return [Write("sim/cockpit2/radios/actuators/transponder_mode", XPDR_STATES.get(int(command.value), 3))]
        return []
    if not isinstance(command, SendSimEvent):
        return []
    name, value = command.name.strip(), command.value
    if "/" in name:  # a profile's own commands: several in turn ("a, b"), each held a while if it says ("b@3")
        out = []
        for part in (p.strip() for p in name.split(",")):
            command_name, _, hold = part.partition("@")
            out.append(Press(command_name.strip(), float(hold) if hold.strip() else 0.0))
        return out
    if name in PRESSES:
        return [Press(PRESSES[name])]
    if name in LIGHTS:
        return [Write(LIGHTS[name], 1 if value else 0)]
    if name in WRITES:
        dataref, convert = WRITES[name]
        return [Write(dataref, convert(value))]
    if name in SPOILERS:
        return [Write("sim/cockpit2/controls/speedbrake_ratio", SPOILERS[name])]
    if name == "KOHLSMAN_SET":  # MB * 16 -> inHg, the pilot's side (index 1) or the copilot's (2)
        inhg = round(value / 16.0 / 33.8639, 2)
        side = "copilot" if command.index == 2 else "pilot"
        return [Write(f"sim/cockpit2/gauges/actuators/barometer_setting_in_hg_{side}", inhg)]
    if name in FLAP_DETENTS:
        i = FLAP_DETENTS.index(name)
        ratio = 1.0 if name == "FLAPS_DOWN" else 0.0 if i == 0 else min(1.0, i / flap_detents) if flap_detents else i / 4
        return [Write(FLAP_HANDLE, round(ratio, 3))]
    if name == "FLAPS_SET":
        ratio = max(0.0, min(1.0, value / FLAPS_MAX))
        if flap_detents:
            ratio = round(ratio * flap_detents) / flap_detents
        return [Write(FLAP_HANDLE, round(ratio, 3))]
    if name == "APU_BLEED_AIR_SOURCE_SET":
        return [Write("sim/cockpit2/bleedair/actuators/apu_bleed", 1 if value else 0)]
    if name in AUTOBRAKE_LEVELS:
        return [Write(AUTOBRAKE, AUTOBRAKE_LEVELS[name])]
    if name == "SET_AUTOBRAKE_CONTROL":  # "autobrake 3": the third level, past RTO and off (a 737's knob as it reads)
        return [Write(AUTOBRAKE, max(1, min(5, int(value) + 1)))]
    return []
