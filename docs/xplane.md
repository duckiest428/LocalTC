# X-Plane 12

LocalTC runs with X-Plane 12 as it does with MSFS 2020 and 2024: the same ATC, copilot, EFB, logbook, Live Map and
companion app, from the same events. Only the bridge differs: `localtc.sim_bridge.xplane` (and, as for SimConnect, only
`app.py` imports it).

## How it connects

- **X-Plane's web API**, built into X-Plane 12 on this PC: `http://127.0.0.1:8086/api` (never "localhost": on Windows that is IPv6 first, which X-Plane doesn't listen on). v1 came with 12.1.1 (datarefs),
  v2 with 12.1.4 (commands), v3 with 12.4.0. **LocalTC needs 12.1.4 or later** (the copilot's hands are commands as
  often as datarefs). REST finds the datarefs and commands by name (ids hold for one run of X-Plane, and there are none
  until a flight is loaded); one WebSocket (`ws://127.0.0.1:8086/api/v3`) does the rest: the values pushed about ten
  times a second as they change, writes, and commands.
- **No UDP fallback** for 12.0.x: the web API needs nothing switched on, UDP needs "Accept incoming connections" and its
  RREF/DREF can't press commands; 12.0 is two years old and free to update.
- **What the pilot sets**: nothing, in the usual case. Settings, Sim: *Simulator* (whichever is running, MSFS or
  X-Plane), and the web API's port if X-Plane was started with `--web_server_port`. If X-Plane's Settings, Network has
  incoming connections refused, the API answers 403 and LocalTC says so.
- **The connection's states**, each said in the app: X-Plane not running (waiting), its web server refusing (403), a
  version before 12.1.4, no flight loaded yet (no datarefs: waiting for one), the sim gone (waited for again).
- **Auto-detect** (`sim_bridge/detect.py`): X-Plane's API answering, or MSFS's process running; checked every two
  seconds until one is.

## X-Plane's own ATC

X-Plane's ATC retunes COM1 as it hands a flight on (*auto-tune*). While LocalTC is connected it sets
`sim/operation/override/override_autotune` (the dataref xPilot uses) and gives it back when it goes. (A LocalTC killed
outright can't: X-Plane resets it on its next start.) The pilot calls on LocalTC's push-to-talk, not in X-Plane's ATC
window; X-Plane's AI keeps talking to its own ATC on its own frequencies.

## What LocalTC reads (`sim_bridge/xplane/datarefs.py`)

Every name checked against X-Plane 12.4's `Resources/plugins/DataRefs.txt` and the running sim (2026-12-04).

| LocalTC | X-Plane |
|---|---|
| position, MSL, AGL | `sim/flightmodel/position/latitude`, `longitude`, `elevation` (m), `y_agl` (m) |
| indicated altitude, altimeter set | `sim/cockpit2/gauges/indicators/altitude_ft_pilot`, `.../actuators/barometer_setting_in_hg_pilot` |
| QNH (sea-level pressure) | `sim/weather/aircraft/qnh_pas` |
| headings, magnetic variation | `sim/flightmodel/position/mag_psi`, `true_psi`, `magnetic_variation` (west positive: negated) |
| IAS, GS, VS | `indicated_airspeed`, `groundspeed` (m/s), `vh_ind_fpm` |
| on the ground | `sim/flightmodel/failures/onground_any` |
| transponder code, mode, ident | `sim/cockpit2/radios/actuators/transponder_code`, `transponder_mode` (0 off, 1 stby, 2 on, 3 alt, 4 test, 5 GND), `.../indicators/transponder_id` |
| COM1/2 active and standby (8.33 kHz) | `sim/cockpit2/radios/actuators/com1_frequency_hz_833` (kHz), `com1_standby_frequency_hz_833`, the same for COM2 |
| transmitting COM, COM2 listened | `audio_com_selection` (6 COM1, 7 COM2), `audio_selection_com2` |
| gear handle, gear out | `sim/cockpit2/controls/gear_handle_down`, `sim/flightmodel2/gear/deploy_ratio` |
| flaps handle, flaps out, detents | `flap_handle_request_ratio`, `flap_system_deploy_ratio`, `sim/aircraft/controls/acf_flap_detents` |
| parking brake, speedbrake | `parking_brake_ratio`, `speedbrake_ratio` (-0.5 armed) |
| engines, their kind | `sim/flightmodel/engine/ENGN_running`, `sim/aircraft/engine/acf_num_engines`, `sim/aircraft/prop/acf_en_type` |
| fuel, fuel flow, weight | `sim/flightmodel/weight/m_fuel_total` (kg), `sim/cockpit2/engine/indicators/fuel_flow_kg_sec`, `m_total` |
| wind, OAT, visibility, rain | `sim/weather/aircraft/wind_now_direction_degt`, `wind_now_speed_msc`, `temperature_ambient_deg_c`, `visibility_reported_sm`, `precipitation_on_aircraft_ratio` |
| Zulu and local time, paused, replay | `sim/time/zulu_time_sec`, `local_time_sec`, `paused`, `is_in_replay` |
| aircraft type, tail, name | `sim/aircraft/view/acf_ICAO`, `acf_tailnum`, `acf_ui_name` (data: base64 text) |
| lights | `sim/cockpit2/switches/landing_lights_on`, `taxi_light_on`, `strobe_lights_on`, `beacon_on`, `navigation_lights_on` |
| autopilot | `sim/cockpit2/autopilot/servos_on`, `heading_status`, `nav_status`, `approach_status`, `altitude_hold_status`, `vvi_status`, `speed_status`, `autothrottle_enabled`, the dials |
| ILS needles | `sim/cockpit2/radios/indicators/nav1_display_horizontal`, `_vertical`, `hsi_hdef_dots_pilot`, `hsi_vdef_dots_pilot` |
| frame rate | `sim/operation/misc/frame_rate_period` |
| traffic | `sim/cockpit2/tcas/indicators/tcas_num_acf`, `sim/cockpit2/tcas/targets/position/*`, `modeS_id`, `icao_type`, `flight_id` |

Not in X-Plane (left at their defaults): `com1_type`/`com1_ident` (what the radio is tuned to: LocalTC works it out),
in-cloud, the takeoff speed, the logo light (a generic light, aircraft by aircraft).

## The copilot's hands (`sim_bridge/xplane/controls.py`)

The copilot asks for MSFS's key events by name; the bridge does them X-Plane's way. Checked in the sim on Laminar's
737-800 (2026-12-04), each read back from the sim and put back:

| Action | X-Plane | Checked |
|---|---|---|
| COM1/COM2 active, standby, swap | write `com1_frequency_hz_833` ...; `sim/radios/com1_standy_flip` | yes (tuned by ATC's frequency list and by the copilot) |
| squawk, transponder mode | write `transponder_code` (decimal digits), `transponder_mode` | yes (squawk 5304 set by the copilot) |
| landing, taxi, strobe, beacon, nav lights | write `sim/cockpit2/switches/*` | yes |
| flaps (detent or position) | write `flap_handle_request_ratio` (detent / `acf_flap_detents`) | yes |
| heading, altitude, speed, VS dials | write `sim/cockpit2/autopilot/*_dial*` | yes (heading, altitude) |
| altimeter | `sim/instruments/barometer_up` / `_down`, a hundredth at a time from where it is (the 737 keeps its own: a write goes straight back) | yes |
| seatbelt sign | `sim/systems/seatbelt_sign_toggle` | yes |
| gear | `sim/flight_controls/landing_gear_up` / `_down` | not on the ground |
| autopilot, its modes, autothrottle | `sim/autopilot/servos_on`, `servos_toggle`, `heading`, `NAV`, `approach`, `altitude_hold`, `vertical_speed`, `level_change`, `autothrottle_toggle` | yes, on the ground (on, heading mode, off); the modes in flight to check |
| spoilers armed, out | write `speedbrake_ratio` -0.5 / 1 / 0 | yes (armed, disarmed) |
| APU, APU bleed | `sim/electrical/APU_start`, `APU_off`; write `sim/cockpit2/bleedair/actuators/apu_bleed` | the 737 ignores the sim's APU commands: its profile turns its own knob (below) |
| parking brake | write `parking_brake_ratio` | yes |
| autobrake | write `sim/cockpit2/switches/auto_brake_level` (0 RTO, 1 off, 2-5 the levels): low 2, medium 3, max 5, "autobrake 3" 4 | yes |
| logo lights | none: X-Plane has no standard logo light (each aircraft its own generic light) | no |

**Aircraft profiles** (`crew/profiles/*.toml`) say which simulator they're for (`sim = "xplane"`; one naming an aircraft
is MSFS's unless it says). An X-Plane profile names X-Plane's own controls: an *event* with a `/` is a command
(`laminar/B738/autopilot/cmd_a_press`), a variable with a `/` a dataref, and `reads` and `WatchVars` take datarefs.
The default aircraft take the stock profile (the sim's own datarefs and commands). One X-Plane profile is shipped:
`xplane_b738.toml`, for X-Plane's 737-800 (and the Zibo mod, with the same `laminar/B738` commands): its autobrake
positions, and its APU by its own three-way knob (`laminar/B738/spring_toggle_switch/APU_start_pos_dn`, a click to on,
then held at start for 5 s: 3 s wasn't enough for it, 4 s was; checked, the knob back at on after). An X-Plane profile's
event may be several commands in turn, each held a while: `"a@0.2, b@5"`.

**First add-ons to profile**, by how many fly them and what the stock profile can't do: the Zibo 737-800 (free, the
most flown; its own `laminar/B738/...` switches for lights and the MCP), the ToLiss A319/A320/A321/A340 (`AirbusFBW/...`;
the FCU), then the FlightFactor 757/767/A350 and Rotate MD-80. Each needs its datarefs found in the sim with it loaded
(`localtc debug hands` lists what the copilot can and can't move).

## Airports and procedures (`aptdat.py`, `cifp.py`)

On a Mac the X-Plane that's running is asked for first (`aptdat.running_path`, its process's folder): with a release and a
beta installed, the list's first isn't always the one flown. Else, and on Windows and Linux:

From X-Plane's own files, found through `x-plane_install_12.txt` (Windows: `%LOCALAPPDATA%`; macOS:
`~/Library/Preferences`; Linux: `~/.x-plane`), or `[live] xplane_path`.

- **apt.dat**: the global airports (`Global Scenery/Global Airports/Earth nav data/apt.dat`, 360 MB, 38,795 airports)
  and every custom scenery pack's, in `Custom Scenery/scenery_packs.ini`'s order (higher wins, as in the sim). An index
  (each airport's file and place, where it is) is made once, in 4 s, and kept in LocalTC's data folder until a file
  changes; an airport is then read in 0.02 s.
  - runways (100, water 101), frequencies (1050-1056, and 50-56 in old files), the taxi network (1201 nodes, 1202
    edges, 1204 active zones, 1206 vehicle lanes) and the stands (1300, 1301's ICAO width code as the radius).
  - **hold-short points**: where a taxiway outside a runway's protected area (1204 departure/arrival/ILS) meets one
    inside it, or meets the runway itself.
  - each stand is joined to the nearest taxi point (X-Plane draws a stand's lead-in but doesn't link it).
  - Pearson: 5 runways, 11 frequencies, 988 taxi points with 75 hold lines, 198 stands; ATC's taxi routes and the Live
    Map work on it as on MSFS's.
- **CIFP** (`Resources/default data/CIFP/<ICAO>.dat`, or `Custom Data/CIFP` for a Navigraph cycle): SIDs (runways,
  enroute transitions, fixes), STARs (altitude and speed restrictions by leg), approaches (transitions and final, the
  FAF and its altitude), the ILS idents. Fix positions from `earth_fix.dat` and `earth_nav.dat` (406,907 fixes).
- **Magnetic variation** of an airport: the aircraft's within 150 nm, else the nearest VOR's.
- Layouts are cached apart from MSFS's (`airports/xplane/`): the two sims' sceneries differ.

## Traffic

**ATC works with X-Plane's own traffic** as it does with MSFS's own: X-Plane's TCAS targets (its AI, and any traffic
plugin's that publishes them: LiveTraffic, xPilot, a network client) within `[live] traffic_radius_m` (50 km, as MSFS's
are asked for) are the traffic ATC sees. Each is named by its flight id (`sim/cockpit2/tcas/targets/flight_id`: an
airline callsign, or a registration once it's seen moving) and typed by its ICAO type. From them ATC takes the runways
in use (the way they take off and land), calls them as traffic ("Boeing 737, 12 o'clock, 4 miles"), keeps the runway
and the taxiways clear of them, and talks to them now and then on the frequency, guessing what each is doing, as it
does with MSFS's AI. It can't move them: holding one short or sending one around is the plugin's or X-Plane's.

**LocalTC's own traffic is MSFS only** (the setup guide and Settings say so): the live flights it flies, the gates it
fills and the ground vehicles. With X-Plane, `app.py` doesn't start it. Putting aircraft into X-Plane's world needs a
plugin on X-Plane's SDK. The options, for that phase:

| | What | Licence | Install | Effort |
|---|---|---|---|---|
| a | our own small plugin (XPLM SDK: `XPLMInstance` to draw, the TCAS override to publish), LocalTC driving it over a local socket | ours (AGPL); the SDK is free to use | a plugin folder per platform (DLL/.xpl for Windows, macOS, Linux) | high: models, CSL, lighting, ground clamping |
| b | XPMP2, the multiplayer library LiveTraffic uses (CSL models, TCAS through the override), inside that plugin | its LICENSE file to be read before linking (not confirmed here) | the same, plus CSL model packages (Bluebell, X-CSL) | medium: XPMP2 does the models and TCAS |
| c | an existing traffic plugin as the source (LiveTraffic: MIT, Windows/macOS/Linux) | MIT (and a separate program, run beside) | the user installs LiveTraffic | low, but LocalTC can't move its aircraft (no ATC control of them) |

(c) is what works today. The web API can't stand in for a plugin: `override_TCAS` is writable only by the plugin that
has the AI aircraft acquired.

## Ground services (research)

X-Plane has no GSX. Better Pushback (a free pushback plugin with its own commands) and the SAM plugin (jetways, marshallers,
with SAM-enabled scenery) are the usual ones; JarDesign's Ground Handling Deluxe does the trucks. (Their licences and
platforms still to be read from their own pages before anything is built against them.) LocalTC's ground
crew talks to GSX's API: an adapter for Better Pushback's commands (push, stop) is the first step there. Until then
the ground crew isn't started with X-Plane (GSX installed for MSFS on the same PC would otherwise be asked), and
Settings says it's MSFS's only.

## macOS and Linux

The X-Plane bridge is plain Python with no Windows calls: it runs on macOS and Linux as it is (the install path is read
where X-Plane writes it on each). Linux is installed by `install/install.sh` (from a release zip or a clone): a `.venv`,
the system's PyGObject linked in for the app's window (pywebview on GTK/WebKitGTK; the browser without it), the CUDA
extra with an NVIDIA card (`./LocalTC` puts its libraries on `LD_LIBRARY_PATH`), the models, and a `.desktop` entry. A
release installed that way updates itself (`update.apply_script_posix`).

A Mac (Apple Silicon, macOS 14 or later) is installed by the same script, from the Terminal: Python fetched into `runtime/`
when there's none it can use, the app's window on WebKit, the data in `~/Library/Application Support/LocalTC`. macOS ends the
process itself on Cmd-Q, so the flight is ended from its notification that it's about to (`ui._before_quit`). Joystick
push-to-talk reads `/dev/input/js*` on Linux (`stt/joystick.py`) and IOKit's HID queues on macOS (`stt/machid.py`: no
permission needed, numbered by maker and model). The push-to-talk key needs Input Monitoring on macOS, given to the app
LocalTC was started from (`stt/permissions.py`); its listener is looked at every second, as macOS switches a slow one off
(`stt/ptt.py`, `_MacWatch`). Still Windows-only: `tasklist` in auto-detect (MSFS only exists on Windows anyway), and installing Ollama and the GPU
support from the app (on Linux the script does the GPU part, and Ollama comes from ollama.com). The keyboard
push-to-talk is pynput's X11 hook: under Wayland it hears keys while an X11 window (X-Plane) has focus.

## Testing

X-Plane's free demo (x-plane.com, Windows, macOS and Linux) is the full program with limits on how long and where you
fly (x-plane.com doesn't say them on its download page: check in the demo itself); it's enough to test connecting, the
radios, the clearance and the taxi. A whole flight wants a licence (Steam or x-plane.com). The web API, the datarefs and
the files LocalTC reads are the same in both. Developed and checked here on a licensed X-Plane 12.4.0.

## What's done, and what isn't

- **Phase A, core**: done. The bridge, its connection handling, the simulator setting and auto-detect, the setup
  guide's X-Plane box. Checked in the sim with the 737 at Pearson: connected, COM1 tuned from the app and by ATC,
  clearance asked for, given and read back, the squawk and altitude set by the copilot, the taxi route given on
  X-Plane's own taxiways and drawn on the Live Map. **To test yourself**: a whole flight (handoffs, approach, landing,
  taxi in), the EFB, the logbook and the companion app on X-Plane.
- **Phase B, hands and profiles**: the stock hands done and checked (table above); profiles carry their simulator.
  **Not done**: profiles for Zibo, ToLiss and the others (they need the aircraft installed).
- **Phase C, airports and procedures from X-Plane's files**: done (Custom Scenery and Custom Data included).
- **Phase D, traffic**: ATC works with X-Plane's and plugins' traffic as with MSFS's own (above). LocalTC's own traffic
  isn't built for X-Plane: the plugin is the next step.
- **Phase E, ground services and macOS/Linux**: researched (above); nothing built. The ground crew is off with X-Plane.
