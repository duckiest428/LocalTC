"""Configuration loaded from TOML (``config/localtc.toml`` by default).

Settings changed in the app are saved separately, in ``settings.toml`` in the LocalTC data folder
(``%LOCALAPPDATA%\\LocalTC`` on Windows), and applied on top of the config file. That file holds only
what was changed, so pulling a new ``config/localtc.toml`` never loses them. ``$LOCALTC_SETTINGS``
points somewhere else ("" turns it off).
"""

import os
import re
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal

import msgspec

from localtc.folders import data_dir

DEFAULT_CONFIG_PATH = Path("config/localtc.toml")


def settings_path() -> Path | None:
    """The app's saved settings (None: turned off with ``LOCALTC_SETTINGS=""``)."""
    explicit = os.environ.get("LOCALTC_SETTINGS")
    if explicit is not None:
        return Path(explicit) if explicit else None
    return data_dir() / "settings.toml"

SourceKind = Literal["live", "replay"]


class _Section(msgspec.Struct, kw_only=True, forbid_unknown_fields=True):
    pass


class SourceConfig(_Section):
    kind: SourceKind = "replay"


class LiveConfig(_Section):
    # "builtin": LocalTC talks to the sim itself (nothing to install). "dll": through the MSFS SDK's SimConnect.dll
    # (``dll_path``, or found as before), for a sim that only answers the DLL.
    connection: Literal["builtin", "dll"] = "builtin"
    dll_path: str = ""
    app_name: str = "LocalTC"
    ownship_hz: float = 4.0
    traffic_interval_s: float = 3.0
    traffic_radius_m: int = 50_000
    retry_max_s: float = 15.0
    connect_timeout_s: float = 0.0  # 0 = wait indefinitely
    nearest_airport_interval_s: float = 60.0  # 0 disables automatic airport data fetches
    traffic_identity: bool = False  # ask who the sim's own AI traffic is (model, livery, destination): debug traffic
    # Which simulator: "auto" (whichever is running: MSFS 2020/2024 or X-Plane 12), "msfs" or "xplane".
    sim: Literal["auto", "msfs", "xplane"] = "auto"
    xplane_port: int = 8086  # X-Plane's web API (its --web_server_port)
    xplane_path: str = ""  # X-Plane's folder, where it can't be found from x-plane_install_12.txt
    xplane_autotune_off: bool = True  # X-Plane's own ATC kept from retuning COM1 while LocalTC is connected


class ReplayConfig(_Section):
    path: str = ""
    speed: float = 1.0
    start_at: float = 0.0
    end_at: float | None = None
    loop: bool = False
    include_radio: bool = True


class RecorderConfig(_Section):
    enabled: bool = True
    dir: str = "recordings"
    flush_interval_s: float = 1.0
    compress: bool = False


class LogbookConfig(_Section):
    """The logbook: a line per live flight, kept on this computer (see localtc.logbook)."""

    enabled: bool = True


class AccountConfig(_Section):
    """The optional account (see localtc.account). Nothing is sent anywhere until the pilot signs in."""

    api_url: str = "https://api.localtc.tech"
    dashboard_url: str = "https://localtc.tech/dashboard"
    sync: bool = True  # upload new logbook lines after each flight, when signed in
    companion: bool = True  # the flight's status for the companion app, when signed in
    companion_lan: bool = True  # a phone on the same network connects to this PC directly (port below)
    companion_port: int = 47800
    # Away from this network, the phone's map and radio log come through the server: position, traffic and
    # the radio text, only while a phone watches, held in memory there and never stored.
    companion_remote_map: bool = True
    # After each flight, also upload its replay (the track and the radio transcript, never audio) so it plays on
    # localtc.tech and the phone. Off: only the flights the pilot uploads from the Logbook.
    upload_replays: bool = True
    # Stats and metrics: each flight's line also gets a few numbers for the dashboard's Stats page (the path's
    # northernmost and southernmost points, equator and date-line crossings, fuel burned, top ground speed, night
    # takeoffs and landings, time in cloud, the coldest air, the strongest wind), and the page is on. Off: they
    # aren't collected, and the account's copy is deleted.
    stats: bool = False


class RouteFix(msgspec.Struct, frozen=True, kw_only=True):
    """A fix of the filed route, as ATC needs it (see atc_core.route)."""

    ident: str
    lat: float
    lon: float
    alt_ft: int = 0
    stage: str = ""  # CLB, CRZ, DSC
    time_s: int = 0  # planned seconds from takeoff
    via: str = ""  # the airway, SID or STAR it's reached by ("GIIBS4"); "" in plans saved before it was kept


class PlanPerf(msgspec.Struct, frozen=True, kw_only=True):
    """What SimBrief planned for the fuel, the weights and the takeoff and landing: the copilot checks the aircraft
    against it and calls the speeds. Pounds and knots; 0 or "" where the plan didn't say."""

    units: str = ""  # how the plan counts weight: "kgs" or "lbs"
    block_fuel_lb: float = 0.0  # ramp fuel
    takeoff_fuel_lb: float = 0.0
    landing_fuel_lb: float = 0.0  # planned fuel on landing at the destination
    reserve_fuel_lb: float = 0.0  # final reserve
    zfw_lb: float = 0.0  # planned zero fuel weight
    v1: int = 0
    vr: int = 0
    v2: int = 0
    takeoff_flaps: str = ""  # "1+F", "5"
    vref: int = 0
    landing_flaps: str = ""
    sched_out_s: int = 0  # the scheduled off-block time (Unix seconds; 0: not planned)
    sched_off_s: int = 0  # the scheduled takeoff
    pax: int = 0  # the passengers planned
    sched_in_s: int = 0  # the scheduled on-block time


class FlightConfig(_Section):
    rules: Literal["IFR", "VFR"] = "IFR"
    destination: str = ""  # ICAO
    cruise_ft: int = 0  # 0 = unknown
    callsign: str = ""  # override the sim's ATC ID, e.g. "N172LT" or "ASA123"
    # From the flight plan (SimBrief or typed in the app): recorded with the flight, and used by ATC.
    origin: str = ""  # blank = the airport the flight starts at
    alternate: str = ""
    route: str = ""
    sid: str = ""  # named in the IFR clearance ("via the MONTN2 departure, then as filed")
    star: str = ""
    dep_runway: str = ""  # the plan's runways (SimBrief's plan_rwy); ATC gives them only with [atc] enforce_fpln_runways
    arr_runway: str = ""
    approach: Literal["auto", "visual", "ils", "rnav"] = "auto"  # auto: what the airport has, the weather and the aircraft allow
    fixes: list[RouteFix] = []  # the plan's route; set from the flight plan for each flight, not saved
    plan_source: str = ""  # "simbrief" or "manual" when a plan was loaded; "": none (the sim's own flight plan)
    perf: PlanPerf = PlanPerf()  # SimBrief's fuel, weights and speeds; set from the plan for each flight


# The first centre after departure where the airspace data names none (hidden settings, no longer on the page).
CENTER_NAME, CENTER_MHZ = "Seattle", 125.1


class AtcConfig(_Section):
    enabled: bool = True
    seed: int = 0  # 0 = derived from the callsign and date
    center_name: str = CENTER_NAME
    center_mhz: float = CENTER_MHZ
    strict_callsign: bool = False
    radio_range: bool = True  # an airport's frequencies reach only so far: tower 20-60 nm, ground 6 nm (by altitude)
    chatter: bool = True  # other flights heard on the frequency now and then (no traffic behind them, nothing to answer)
    # Runways: off, ATC gives the runway in use (the ATIS's, else the best for the wind), whatever the plan says;
    # on, the flight plan's departure and arrival runways (SimBrief or typed in), where the airport has them.
    enforce_fpln_runways: bool = False
    # The runway in use goes the way the sim's own traffic is taking off and landing (when the wind allows), so the
    # flight isn't sent head-on into it; off: by the wind alone.
    traffic_runways: bool = True
    real_gates: bool = True  # the airports' real gate names and international gates, from OpenStreetMap
    # VATSIM/IVAO controller integration: on, each flight is flown with "local" (LocalTC's ATC alone), "vatsim" or
    # "ivao" (online_network, on the ATC tab: Only LocalTC unless another is chosen). With a network, its
    # controllers around the route are looked up each minute, the copilot says when one covers the airspace, and
    # LocalTC's ATC is quiet while COM1 is on one of theirs; it takes the flight back where none is.
    online_integration: bool = False
    online_network: Literal["", "local", "vatsim", "ivao"] = "local"  # ("": from an earlier version, the same as "local")
    # LocalTC's own radio: a third COM beside the aircraft's two. LocalTC's ATC is on a frequency of its own (set in the
    # app, by the copilot, or by a handoff read back) and is heard whichever COM the aircraft transmits on; the
    # aircraft's COM1 and COM2 are left to VATSIM's or IVAO's client (unicom and guard). Off: LocalTC is on the COM
    # the aircraft transmits on, and tunes the aircraft's radios.
    own_radio: bool = False
    callsign_check: bool = True  # another aircraft's callsign heard (or one digit off on a new call): "say again your callsign"
    # Each station a controller with a manner of their own (calm, formal, friendly, strict, hurried, dry, conversational):
    # their greetings, acknowledgements, corrections and pace, and how the language model words their replies. The
    # same controller every time at a station. Off: plain greetings and sign-offs only.
    personalities: bool = True
    # Controllers and the other pilots sound like people: now and then an "uh" in what's said (never in the radio
    # log's words, inside a number, or in anything urgent).
    humanize: bool = True
    # The controllers speak their country's English: a British controller says "cheers" and "QNH" where an American
    # says "altimeter", an Australian "g'day", an Indian "kindly". The words change, never what's to be read back.
    regional_wording: bool = True
    # Which shift is on: the app moves it on when a flight starts 5 hours or more after the last one ended, so the
    # controllers (and their voices) are new people then and the same through a flight and its replay. 0: the first.
    shift: int = 0
    # FAA or ICAO wording: "auto" by where the controller is (US and Canada FAA, elsewhere ICAO), or always one.
    phraseology: Literal["auto", "faa", "icao"] = "auto"
    # The radio in your own language (localtc.languages): call ATC in it and they answer in it, and the copilot's radio
    # calls and the ramp follow; call in English and it's English again. "auto": the copilot's language, else the
    # window's; "en": English only; or one of the languages ("fr").
    language: str = "auto"
    transition_ft: int = 0  # 0 = the region's (18,000 ft in North America, 3,000-18,500 elsewhere); or this everywhere
    airport_dirs: list[str] = []  # extra folders of <ICAO>.json airport files
    phase: dict[str, float] = {}  # overrides for PhaseThresholds, e.g. taxi_start_kt = 4
    unscripted: bool = True  # traffic calls, altitude checks, "how do you read?"
    # Notices on each airport's ATIS (a taxiway closed, an ILS out, bird activity ...), a few per session, and ATC
    # works to them: a closed runway isn't used, an ILS out isn't an approach.
    notams: bool = True
    # The squawk: a different one each flight (the route and the time it's given go into it). Recordings made before
    # it had one from the callsign alone, and replay with that.
    squawk_per_flight: bool = True
    # A far destination's runway from its weather (its METAR), or the calm-wind runway when nothing is known of it.
    # Recordings made before took it from the wind where the aircraft was, and replay with that.
    destination_weather: bool = True
    # Where each airport's ATIS comes from: "sim" (LocalTC's, from the simulator's weather), "hybrid" or "real" (the
    # same: the airport's real ATIS, the FAA's in the US and ATIS.guru's elsewhere; else
    # LocalTC's from the real METAR; else the simulator: only where there's no real report at all, however old the
    # real one is).
    atis_source: Literal["sim", "real", "hybrid"] = "hybrid"
    # Arrows on the ground in the sim along the taxi route ground gave, a red stop bar short of a runway not cleared
    # onto or across (LocalTC's own objects: a package it puts in the sim's Community folder, shown from the sim's
    # next start).
    taxi_guide: bool = False

    def __post_init__(self) -> None:
        # The settings page once had these two fields: saved empty, they came back as "" and 0.0, and the first
        # centre after departure was "contact Montreal Centre 0.0". The page has none now, so nothing there can
        # set them right: a value that can't be a centre's is the default again.
        if not self.center_name.strip():
            self.center_name = CENTER_NAME
        if not 118.0 <= self.center_mhz < 137.0:
            self.center_mhz = CENTER_MHZ


LlmMode = Literal["scripted", "semi", "mostly_llm", "llm", "off"]
# The setting before the modes: "primary" was the model reading every call, "fallback" the grammar first.
LEGACY_LLM_MODES = {"primary": "llm", "fallback": "semi", "off": "off"}


class LlmConfig(_Section):
    """The local language model (Ollama). Without it, or when it's slow, the grammar does the work."""

    enabled: bool = True
    base_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3:1.7b"  # models.DEFAULT_LLM (llama3.2:3b before 0.6.1: models.model_move asks about it)
    # How much ATC leans on the model rather than its script, for reading calls and for wording replies (see
    # atc_core.llm.understand.MODES): scripted, semi, mostly_llm, llm, or off (the grammar and templates alone).
    # LocalTC's to decide, not the pilot's: always llm (the app has no setting, and a choice saved before is dropped:
    # ``MANAGED``). Only this file, for working on LocalTC, can set another.
    mode: LlmMode = "llm"
    phrasing: bool = True  # the model may word replies at all (off: templates only, whatever the mode)
    # The model's answers may go past what the sim's data says (a number, a closure, a runway it isn't told about):
    # off, a reply saying anything the facts don't is turned away. Instructions are never allowed either way. On by
    # default.
    beyond_facts: bool = True
    timeout_s: float = 4.0  # per model call, until its pace on this PC is known (then ``waits``)
    budget_s: float = 6.0  # per transmission, including one retry (at least timeout_s)
    # A question or anything off the script that the model couldn't answer in time: the app shows the controller
    # thinking and the model gets this long, once. The sim shares the machine, and a model that answers in 2 s idle
    # can take 8 in flight.
    patience_s: float = 15.0
    max_attempts: int = 2
    # How long the model stays loaded after a flight ("0": unload at once). During one, LocalTC keeps it loaded:
    # a model that has to load mid-flight misses the call.
    keep_alive: str = "1h"
    num_ctx: int = 3072  # a call needs up to about 2,100 tokens (tests/test_llm.py holds it to that); more is memory for nothing
    # Run the model on the CPU only: the graphics card is left to the sim. Answers take longer, so the timeouts above
    # are doubled. Applies when the model loads (LocalTC reloads it at the next flight). Off by default: Qwen3 1.7B
    # takes 1.6 GB of video memory and answers in half a second there, where on a CPU the sim is using every call took
    # 4 to 12 s, two or three of them for each thing the pilot said. (Ollama puts on the card what fits; Vulkan has
    # AMD's cards too.)
    cpu_only: bool = False
    cpu_threads: int = 0  # CPU threads for the model; 0: Ollama's choice (every physical core)
    # The sim first: Ollama (on this PC) works below the sim's priority on the graphics card and the CPU, and reads a
    # prompt num_batch tokens at a time (Ollama's own: 512), so its bursts fit between the sim's frames: each call
    # stuttered the sim on a card it kept busy. The same answers, a little later.
    sim_first: bool = True
    num_batch: int = 128
    # Before the model loads on the graphics card with the sim on: is there room for it and 1.5 GB (or a sixth of the
    # card) still free for the sim? If not, it goes on the CPU (a model loaded into the memory the sim was about to
    # need froze the sim). Off: Ollama puts on the card what fits, as before.
    vram_check: bool = True
    replay: Literal["recorded", "live", "off"] = "recorded"  # model answers during a replay


CLOUD_ORDER = ["mistral", "groq", "aistudio", "cloudflare", "nvidia", "siliconflow"]
CHATGPT_SERVICE = "chatgpt-plan"
CHATGPT_DEFAULT_MODEL = "gpt-6-luna"
ChatGPTEffort = Literal["model", "none", "minimal", "low", "medium", "high", "xhigh", "max"]


class CloudConfig(_Section):
    """Language models in the cloud (localtc.llm.cloud): off unless turned on. Better answers than a small local model;
    the flight's words go to the service answering while it's on. Keys live in the system's credential store, not
    here."""

    enabled: bool = False
    # The services to try, first to last: Mistral (the most generous free limits) first. A service that needs a key and has none is skipped.
    order: list[str] = msgspec.field(default_factory=lambda: list(CLOUD_ORDER))
    disabled: list[str] = msgspec.field(default_factory=lambda: [CHATGPT_SERVICE])  # services switched off, keys kept
    # The pilot's own ChatGPT plan (llm.chatgpt_plan; Windows), tried first when it's on: the model, and how hard it
    # thinks for ATC (quick) and for the crew.
    chatgpt_model: Annotated[str, msgspec.Meta(pattern=r"^[^\s]+$", max_length=200)] = CHATGPT_DEFAULT_MODEL
    chatgpt_atc_effort: ChatGPTEffort = "none"
    chatgpt_crew_effort: ChatGPTEffort = "low"
    models: dict[str, list[str]] = msgspec.field(default_factory=dict)  # a service's models, replacing its own list
    # Your own service speaking the OpenAI chat-completions API (OpenAI, OpenRouter, LM Studio, vLLM ...): its address
    # up to the version (".../v1"; https, or http on this PC or your network), its models, first to last, and a name
    # for it. Its key (if it needs one) is kept with the others. Tried first unless ``order`` has "custom" elsewhere.
    custom_url: str = ""
    custom_models: list[str] = msgspec.field(default_factory=list)
    custom_name: str = ""
    # The copilot on the intercom asks the cloud too, with its own connection to it (its waits and rests are its
    # own, never holding up ATC's calls). Off: the copilot uses the model on this PC.
    copilot: bool = True
    local_fallback: bool = False  # on: every cloud service failing, the local model (Ollama) answers
    timeout_s: float = 6.0  # per call, all services tried in it (the cloud is quick, but the first may be busy)


class TrafficConfig(_Section):
    """LocalTC's traffic (localtc.traffic): the real flights around, live from free ADS-B sources, flown in the sim
    with FSLTL's models when FSLTL is installed; the ramps filled as busy as the airport is at that hour; the traffic
    answering to ATC (told what to do as the real ones do it, sent around or held short when the user has the runway,
    giving way on the ground). EXPERIMENTAL.
    Off unless turned on, and then MSFS's own air traffic should be off (Options > General > Traffic), or both fly."""

    enabled: bool = False
    radius_nm: float = 60.0  # the real flights within this of the user
    max_live: int = 120  # never more at once; LocalTC keeps below it by the sim's frame rate, shared out by where the user is
    parked: bool = True  # aircraft parked on the ramps of the airport the user is on the ground at
    # All the static ones, ramps and gates together (each model is the sim's memory and frames: 80 at LAX dropped
    # frames), ``max_gates`` of them at most at the gates
    max_parked: int = 30
    # How many: "auto" (as full as the airport is at that hour: its size, the hour there, and how busy the live
    # traffic shows it today, up to ``max_parked``), or "fixed" (``max_parked`` of them, the hour aside)
    parked_fill: Literal["auto", "fixed"] = "auto"
    # Parked airliners at the gates too, the airport's airlines: "none" (only the real ones are at the gates), "auto"
    # (as busy as the airport is at that hour, the real ones counted, never every gate) or "fixed" (``max_gates``).
    # "auto" by default: with the real ones only, Heathrow at half past six "felt too empty" (few transponders on at
    # the gates, the first departures not out yet)
    gates: Literal["none", "auto", "fixed"] = "auto"
    max_gates: int = 30
    # The sim's own ground vehicles driving between the stands at the airport you're on the ground at, as many as it's
    # big; one crossing a runway asks the tower first, and never crosses with anyone landing or taking off on it
    ground_vehicles: bool = False
    # EXPERIMENTAL (MSFS 2024): jetways to LocalTC's airliners at the gates. Each one there is parked by the sim's own
    # ATC, so the jetway docks, on the stand the sim picks for it: the parked ones, the departures until their push (the
    # jetway goes back first), and the arrivals LocalTC lands, which taxi in to the stand the sim gives them.
    jetways: bool = False
    # Flown beside VATSIM or IVAO (online_network), whose aircraft are the traffic: "off", those only, as its controllers
    # and other pilots see it; "static", LocalTC's parked aircraft on the ramps and at the gates too, nothing of its own
    # moving (one standing where a pilot of the network parks is taken away); "all", its live flights as well.
    with_network: Literal["off", "static", "all"] = "off"
    live_delay_s: float = 30.0  # each real flight shown this far behind, between two positions known
    # Where the live feed has nobody moving on the airport's ground (most airports: the receivers don't hear that low),
    # today's real departures from it are replayed 75 minutes late: each at a gate 45 minutes before its push, then
    # pushed, taxied and flown out like the live ones (traffic/replayed.py). "auto" there, "on" at every airport, "off".
    replay_departures: Literal["auto", "on", "off"] = "auto"
    atc_control: bool = True  # real flights sent around, held short or stopped to give way for the user
    # On the ground (fixed, not the pilot's): LocalTC's traffic always gives way to you; a standoff got out of within
    # this long at each step (held, round another way, into a stand, pushed back, taken away); nose to tail this far
    yield_to_me: bool = True
    standoff_s: float = 30.0
    gap_m: float = 20.0
    control: str = ""
    max_reinjected: int = 0


class OpsConfig(_Section):
    """Real-world operational data (localtc.ops), each from a free public source, cached here with its time and expiry:
    the weather (TAFs, SIGMETs and AIRMETs, the radar), NOTAMs (the FAA's, with a free key: what ATC works to in place
    of LocalTC's own notices), TFRs (the FAA's) and restricted airspace (openAIP, with a free key), and the terrain
    (for ATC's minimum altitudes). On the Live Map, the companion's map and the briefing. Only airport codes and areas
    are sent; nothing about the flight."""

    weather: bool = True  # TAFs, SIGMETs/AIRMETs, the weather radar on the map
    restrictions: bool = True  # TFRs (the US) and restricted, danger and prohibited areas (openAIP: with a key already saved)
    terrain: bool = True  # terrain tiles: ATC's vectors and altitudes above the ground, minimum safe altitudes
    max_age_h: float = 6.0  # data older than this isn't used for a live flight (shown as stale)


class VoiceConfig(_Section):
    """Speaking to ATC: push-to-talk, the microphone, and Whisper."""

    enabled: bool = False
    ptt: Literal["keyboard", "joystick", "enter"] = "keyboard"
    ptt_key: str = "ctrl_r"  # keyboard: a key held to talk, works while the sim has focus
    ptt_joystick: str = "joystick:0:button:0"  # joystick: an input as MSFS names it
    # The intercom: a second key (or button) held to talk to the copilot instead of ATC. Blank: none.
    intercom_key: str = "alt_r"  # keyboard
    intercom_joystick: str = ""  # joystick, as MSFS names it
    # The cabin: a key (or button) of its own held to talk to the cabin crew. Blank: none (the app's button still works).
    cabin_key: str = ""  # keyboard
    cabin_joystick: str = ""  # joystick, as MSFS names it
    input_device: str = ""  # blank = the system default microphone; or part of its name, or its number
    model: str = "auto"  # auto: small.en with an NVIDIA GPU, tiny.en on a small computer, base.en otherwise
    device: Literal["auto", "cpu", "cuda", "metal"] = "auto"  # metal: a Mac's own GPU (auto there: the CPU)
    compute_type: str = "auto"
    models_dir: str = ""  # blank = %LOCALAPPDATA%\LocalTC\models
    # Whisper on the graphics card only with room left there for the sim (``stt.whisper.CARD_RESERVE_GB``): a call the
    # card has no room for is heard on the CPU. False: the card whatever it has free.
    card_check: bool = True
    beam_size: int = 5
    vocabulary: bool = True  # prompt Whisper with aviation words and this flight's names
    pre_roll_ms: int = 300  # audio kept from just before the key went down
    tail_ms: int = 250  # audio kept after it came up


class TtsConfig(_Section):
    """ATC's voice: the LocalTC voice library (Kokoro on this PC, each region in its accent: localtc.tts.library),
    through a radio effect, out of the speakers or headset."""

    enabled: bool = True
    # Who speaks: library, the voice library (Kokoro, a 340 MB download), with Piper standing in while it downloads
    # or when it can't speak a line; with neither, ATC is text. "piper": Piper alone (for tools and tests). The
    # copilot talking in a language Kokoro doesn't speak well has Piper's voice of it.
    provider: Literal["library", "piper"] = "library"
    light: bool = False  # Piper alone, the pilot's choice in the app (a Mac's): a ninth of Kokoro's CPU time a line
    kokoro_model: Literal["fp32", "int8"] = "fp32"  # fp32 310 MB (the quicker on the CPUs tried); int8 88 MB
    kokoro_threads: int = 4  # CPU threads for Kokoro (the sim needs the rest)
    timeout_s: float = 20.0  # the longest a provider may take for a line before the next is asked (a voice changing
    # mid-flight is worse than a few seconds more: Kokoro once ran out of 8 s beside a busy sim)
    regional: bool = True  # stations speak their region's English (British in the UK, Australian in Australia) where a provider can
    voice: str = "en_US-libritts_r-medium"  # a Piper voice; multi-speaker voices give each controller its own
    voices_dir: str = ""  # blank = %LOCALAPPDATA%\LocalTC\voices
    output_device: str = ""  # blank = the system default output; or part of its name, or its number
    volume: float = 0.8
    rate: float = 1.15  # speaking speed; controllers talk quickly
    radio_effect: bool = True
    static: float = 0.35  # 0-1: hiss and squelch under the voice
    atis: bool = True  # read the ATIS aloud while it's tuned
    copilot: bool = True  # the copilot's calls are spoken too (in a different voice)


class MixerConfig(_Section):
    """The mixer: each thing LocalTC plays at its own volume (0-1.5, times [tts] volume, the master), and the
    microphone's gain."""

    atc: float = 1.0  # the controllers talking to you
    atis: float = 0.8  # the ATIS recording
    chatter: float = 0.8  # other flights and ATC's calls to them
    copilot_radio: float = 1.0  # the copilot's own calls on the radio
    copilot: float = 1.0  # the copilot beside you, on the intercom
    cabin: float = 0.7  # the cabin crew's announcements and calls, the chimes and the boarding music
    effects: float = 0.6  # the radio's sounds: your push-to-talk's click and the squelch
    # You on the radio in your headset while you talk, as in a real aircraft. 0 off: with speakers the microphone
    # would hear it.
    sidetone: float = 0.0
    mic_gain: float = 1.0  # the microphone brought up (or down) before speech-to-text hears it
    muted: list[str] = []  # channels muted (their volume kept for when they're back)

    def gains(self) -> dict[str, float]:
        """Each channel's volume as played: 0 when muted."""
        names = ("atc", "atis", "chatter", "copilot_radio", "copilot", "cabin", "effects", "sidetone")
        return {name: 0.0 if name in self.muted else float(getattr(self, name)) for name in names}


class CopilotConfig(_Section):
    mode: Literal["off", "assist", "full"] = "off"  # assist: readbacks + frequency changes; full: every call
    delay_min_s: float = 2.0  # pilot reaction time before speaking
    delay_max_s: float = 4.0


class CrewConfig(_Section):
    """The copilot as Pilot Monitoring, on the intercom: takes spoken commands and works the aircraft."""

    enabled: bool = True  # with voice input on: the intercom key talks to the copilot
    # Who's in the right seat (crew/personalities.py): "neutral" (as it always was, its voice the two settings below),
    # or marcus, priya, jake, elena, oliver, sofia, dale, maya, tom, hannah, each with a voice and a manner of their
    # own. Only the routine and conversational lines change: the safety calls keep their standard words.
    personality: str = "neutral"
    voice_sex: Literal["female", "male", "any"] = "any"  # the copilot's voice
    voice_pick: int = 0  # which of that sex's voices (0-7); the copilot uses it on the radio too
    # The language model on the intercom (needs [llm]): "off" the fixed commands and common questions only;
    # "questions" also answers anything else from what it knows; "full" also takes commands said in other words
    # (read back for your "confirm" before it acts).
    llm: Literal["off", "questions", "full"] = "full"  # older setting; ``mode`` decides (kept so old files load)
    # How much the copilot leans on the language model, as ATC's [llm] mode: "auto" (mostly LLM with the cloud model,
    # fully scripted with the one on this PC), "llm", "mostly_llm", "semi", "scripted", or "off" (the app's "None").
    # LocalTC's to decide but for "off" (``MANAGED``).
    mode: Literal["auto", "llm", "mostly_llm", "semi", "scripted", "off"] = "llm"
    # Its answers may go past what the copilot knows from the sim and ATC (what's usual, how a system works): they can
    # be wrong. Off: a reply with a number the facts don't have is turned away. Commands are always checked.
    beyond_facts: bool = True
    timeout_s: float = 6.0  # how long the copilot waits for the model (doubled on the CPU only)
    patience_s: float = 15.0  # at most this, whatever the model's usual pace on this PC
    # How much the copilot says by itself: "quiet" only what's safety (config, gear, not cleared to land, speed),
    # "standard" also the standard callouts, ATC relays and reminders, "chatty" also status updates and small talk.
    # Below 10,000 feet it never chats (the sterile cockpit).
    verbosity: Literal["quiet", "standard", "chatty"] = "standard"
    # "pm": the copilot works its own side (radios in standby, transponder, altimeter at the transition, exterior
    # lights, gear and flaps after takeoff, the cleared altitude and heading); "calls": it touches nothing by itself
    # (what you ask it to do, it still does). Off by default: the aircraft is yours until you hand it its side.
    hands: Literal["pm", "calls"] = "calls"
    # Chatty only: the key part of each ATC instruction said back to you in the moment before the readback ("Descend
    # and maintain 8,000."), unless you read it back first.
    repeat_atc: bool = False
    # The language the copilot talks with you in (localtc.languages; "" English): what it says in conversation, and
    # what it hears on the intercom. Its callouts, checklists and radio calls stay in aviation English.
    language: str = ""
    # The checklists (the aircraft's own, else its family's normal checklist; none for an aircraft without): "offer"
    # each when it's due ("Before start checklist?"), "run" it straight away, or "off" only when asked for.
    checklists: Literal["offer", "run", "off"] = "offer"
    callouts: bool = True  # the standard callouts ("eighty knots", "rotate", "positive rate", "minimums" ...)
    # The copilot speaking first, beyond the callouts, checklists and warnings: the greeting, reminders ("we still need
    # our clearance"), what it heard, offers and small talk. Off: it answers, and does what it's asked.
    talks_first: bool = True
    # How it reads them: "challenge" (challenge and response: it asks, you answer; its own side it answers itself),
    # "read" (it reads each line and says what's wrong), "auto" (as read, and it sets what it can).
    checklist_mode: Literal["challenge", "read", "auto"] = "challenge"


class CabinConfig(_Section):
    """The cabin crew (crew/cabin.py): a cabin manager who makes the announcements, calls the flight deck and answers
    you on the intercom ("cabin, could I get a coffee?"). Only on an airline's flight or in an airliner."""

    enabled: bool = False  # the setup guide asks
    crew: str = "auto"  # who leads the cabin: claire, jamie, grace, daniel, sophie; auto: a different one each flight
    announcements: bool = True  # boarding, the welcome, the seatbelt sign, the descent, the arrival
    safety_demo: bool = True  # the safety demonstration during the taxi out
    service: bool = True  # the drinks: a call to the flight deck first, then the trolley
    chime: bool = True  # the chimes before an announcement and when the seatbelt sign changes
    boarding_music: bool = True  # quietly in the cabin while people get on (and off), stopped at the doors
    english_too: bool = True  # a crew whose language isn't English repeats each announcement in English
    interphone: bool = True  # the crew call the flight deck: boarding complete, cabin secure, the service
    show_log: bool = True  # their words in the radio log (off: only heard)
    captain: str = ""  # your name, for the welcome ("on behalf of Captain Reyes"); blank: "the captain"
    incidents: Literal["off", "rare", "normal", "frequent"] = "off"  # problems in the cabin for you to decide on
    # How much they lean on the language model, a cloud one only (without one, the script's words): scripted, semi (only
    # what the script can't answer), mostly_llm (their answers and longer announcements), llm (all but the safety ones).
    llm: Literal["scripted", "semi", "mostly_llm", "llm"] = "llm"  # LocalTC's to decide (``MANAGED``)


class GroundConfig(_Section):
    """The ground crew (localtc.ground): the turnaround and the push by voice, through GSX where it's installed."""

    enabled: bool = False
    verbosity: Literal["quiet", "standard", "chatty"] = "standard"  # what they say by themselves
    without_gsx: Literal["standalone", "tell", "off"] = "standalone"  # the sim's own tug and jetway, just say so, or no crew
    # How much they lean on the language model, a cloud one only (without one, the grammar and the script): scripted, semi
    # (it reads what the grammar can't), mostly_llm (it words their answers too), llm (it reads everything first).
    llm: Literal["scripted", "semi", "mostly_llm", "llm"] = "llm"  # LocalTC's to decide (``MANAGED``)
    wait_for_clearance: bool = True  # the push waits for ATC, when there's a controller who'd clear it
    adapter: Literal["auto", "gsx", "standalone", "mock"] = "auto"  # who does the work (mock: a stand-in, for working without a sim)


class TurnaroundConfig(_Section):
    """The turnaround as a timeline (turnaround_plan.py): the milestones, what each waits on, and the off-block time."""

    # off; advisory: the times, the reasons and the copilot's reminders; realistic: and services keep to their slots.
    mode: Literal["off", "advisory", "realistic"] = "realistic"
    profile: Literal["auto", "full_service", "low_cost", "regional", "cargo"] = "auto"  # auto: from the airline


class SessionConfig(_Section):
    """When a flight ends by itself."""

    # Parked at a gate or stand at the destination after landing (stopped, taxi done): the flight is stopped, as the
    # Stop button would.
    auto_stop_at_gate: bool = True
    auto_stop_in_replay: bool = False  # ... in a replay too (off: a replay plays to its end)
    gate_radius_m: float = 30.0  # this close to a gate or parking spot counts as at it
    auto_stop_delay_s: float = 8.0  # time for ATC's last words before the flight stops


class UiConfig(_Section):
    """The LocalTC app window."""

    dev_mode: bool = False  # record every flight (with audio) and show the tools for sending one in
    map_mark: bool = True  # with developer mode: the Mark box over the Live Map too
    discord: bool = False  # the flight and its frequency on the pilot's Discord profile (discord_rpc.py)
    port: int = 0  # 0 = any free port on 127.0.0.1
    panel_port: int = 47810  # the sim's toolbar panel (VR) reads LocalTC here; 0: no panel server
    sim_panel: bool = True  # the LocalTC button on the sim's toolbar: its package in the sims' Community folders
    window: bool = True  # a window of its own (pywebview); false = the default browser
    simbrief_user: str = ""  # SimBrief username or pilot ID, remembered for "New flight"
    # A flight starts with its plan ("New Flight": the plan, then the flight). Off: Start flies without one, and "File
    # Plan" gives ATC the plan whenever the pilot has it, the flight going on (the plan is that flight's only).
    require_plan: bool = True
    # The window's language (localtc.languages: en, de, fr, es, it, pt, nl, pl, sv, ru, zh). ``language_asked``: the
    # pilot was asked once (the setup's first step, or once after the update that brought the languages).
    language: str = "en"
    language_asked: bool = False
    copilot: Literal["assist", "full"] = "full"  # what the app's copilot switch turns on
    # What the app connects to. Its own setting, never [source] kind: that is the command line's development
    # default (a recording), and the app must always fly the sim unless the pilot asks for a replay here.
    source: SourceKind = "live"
    map_tiles: bool = True  # map background from OpenStreetMap (needs the internet; the rest works offline)
    # Which airports Airport Lookup starts with; the page writes back whatever the filters are set to.
    lookup_kinds: list[str] = msgspec.field(default_factory=lambda: ["international"])
    # New versions from GitHub Releases: "notify" says so and installs when asked, "auto" downloads and
    # installs when LocalTC closes, "off" never asks GitHub.
    updates: Literal["notify", "auto", "off"] = "notify"
    flights_done: int = 0  # flights ended, for the one-time account suggestion
    account_prompted: bool = False  # the account suggestion was shown (once only)
    model_moved: bool = False  # asked about the new language model (Qwen3 1.7B) and the old one (Llama 3.2 3B), once
    last_flight_end: float = 0.0  # when the last flight ended (Unix time), for ATC's shifts ([atc] shift)
    coffee_clicked: bool = False  # the Buy me a coffee button hides for good once it's been clicked
    welcome_seen: bool = False  # the welcome notes were shown (once, on the first start: existing installs too)
    setup_done: bool = False  # the setup guide was shown (a new install's first start; Settings > Developer mode again)
    notes_seen: str = ""  # the version whose "what's new" was shown (once after each update)
    update_skipped: str = ""  # the new version the pilot said to skip: its popup isn't shown again
    # Keep the window above the others, the sim's included: "off", "flying" (while connected to the sim), "always".
    on_top: Literal["off", "flying", "always"] = "off"
    # The app's colors (and the companion's, which has its own pick): radio (the dark panel), midnight, oled, amber,
    # slate, daylight.
    theme: Literal["radio", "midnight", "oled", "amber", "slate", "daylight"] = "radio"
    # Play buttons on the radio log (here, on the phone and on the website's Flight Tracker): ATC's and the copilot's
    # words as they were heard, and yours as the microphone took them. Kept in memory only, the last 80.
    replay_audio: bool = False


class Config(_Section):
    source: SourceConfig = msgspec.field(default_factory=SourceConfig)
    flight: FlightConfig = msgspec.field(default_factory=FlightConfig)
    atc: AtcConfig = msgspec.field(default_factory=AtcConfig)
    llm: LlmConfig = msgspec.field(default_factory=LlmConfig)
    cloud: CloudConfig = msgspec.field(default_factory=CloudConfig)
    traffic: TrafficConfig = msgspec.field(default_factory=TrafficConfig)
    ops: OpsConfig = msgspec.field(default_factory=OpsConfig)
    session: SessionConfig = msgspec.field(default_factory=SessionConfig)
    copilot: CopilotConfig = msgspec.field(default_factory=CopilotConfig)
    crew: CrewConfig = msgspec.field(default_factory=CrewConfig)
    cabin: CabinConfig = msgspec.field(default_factory=CabinConfig)
    ground: GroundConfig = msgspec.field(default_factory=GroundConfig)
    turnaround: TurnaroundConfig = msgspec.field(default_factory=TurnaroundConfig)
    voice: VoiceConfig = msgspec.field(default_factory=VoiceConfig)
    tts: TtsConfig = msgspec.field(default_factory=TtsConfig)
    mixer: MixerConfig = msgspec.field(default_factory=MixerConfig)
    live: LiveConfig = msgspec.field(default_factory=LiveConfig)
    replay: ReplayConfig = msgspec.field(default_factory=ReplayConfig)
    recorder: RecorderConfig = msgspec.field(default_factory=RecorderConfig)
    logbook: LogbookConfig = msgspec.field(default_factory=LogbookConfig)
    account: AccountConfig = msgspec.field(default_factory=AccountConfig)
    ui: UiConfig = msgspec.field(default_factory=UiConfig)


class ConfigError(ValueError):
    pass


def with_recorded(cfg: Config, recorded: dict) -> Config:
    """``cfg`` with the flight and ATC settings a recording was made with (its header ``config``), so replaying it
    reproduces the same decisions: the same squawk, runways and phrasing."""
    data = msgspec.to_builtins(cfg)
    for section in ("flight", "atc"):
        if isinstance(recorded.get(section), dict):
            data[section] = {**data[section], **recorded[section]}
    if isinstance(recorded.get("atc"), dict) and "notams" not in recorded["atc"]:
        data["atc"]["notams"] = False  # recorded before ATIS notices: replayed as it was flown
    if isinstance(recorded.get("atc"), dict) and "squawk_per_flight" not in recorded["atc"]:
        data["atc"]["squawk_per_flight"] = False  # recorded when the squawk came from the callsign: the same code
    if isinstance(recorded.get("atc"), dict) and "destination_weather" not in recorded["atc"]:
        data["atc"]["destination_weather"] = False  # recorded before METARs: its runways as they were chosen then
    if isinstance(recorded.get("atc"), dict) and "atis_source" not in recorded["atc"]:
        data["atc"]["atis_source"] = "sim"  # recorded before the ATIS source setting: the simulator's, as it had
    try:
        return msgspec.convert(data, Config)
    except msgspec.ValidationError:
        return cfg  # a recording from an older version with settings that no longer exist


def load_config(path: str | Path | None = None, env: Mapping[str, str] = os.environ, *,
                settings: Path | None | Literal["default"] = "default") -> Config:
    """Load config from ``path``, ``$LOCALTC_CONFIG`` or the default file; missing default = defaults.
    Then the app's saved settings on top (``settings``: a file, None for none, or the default one).

    ``$LOCALTC_SOURCE`` overrides ``source.kind``.
    """
    explicit = path or env.get("LOCALTC_CONFIG")
    config_path = Path(explicit) if explicit else DEFAULT_CONFIG_PATH
    data: dict = {}
    if config_path.is_file():
        with open(config_path, "rb") as fh:
            data = _migrate(tomllib.load(fh))
    elif explicit:
        raise ConfigError(f"config file not found: {config_path}")
    if sys.platform == "darwin" and data.get("voice", {}).get("ptt_key", "ctrl_r") == "ctrl_r":
        data = merge(data, {"voice": {"ptt_key": "cmd_r"}})  # a MacBook has no Right Ctrl (a setting saved is kept)
    overlay_path = settings_path() if settings == "default" else settings
    if overlay_path is not None and overlay_path.is_file():
        try:
            data = merge(data, _managed(_migrate(tomllib.loads(overlay_path.read_text(encoding="utf-8")))))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"{overlay_path}: {exc} (delete it to go back to config/localtc.toml)") from exc

    try:
        cfg = msgspec.convert(data, Config)
    except msgspec.ValidationError as exc:
        raise ConfigError(f"{config_path}: {exc}") from exc

    # The phone's direct line on this network and the map through the server go with showing the flight in the
    # companion app: on with it, off with it (no longer settings of their own)
    cfg.account.companion_lan = cfg.account.companion_remote_map = cfg.account.companion

    if kind := env.get("LOCALTC_SOURCE"):
        if kind not in ("live", "replay"):
            raise ConfigError(f"LOCALTC_SOURCE must be 'live' or 'replay', got {kind!r}")
        cfg.source.kind = kind
    return cfg


# How much ATC, the copilot, the cabin and the ground crew lean on the language model: LocalTC's to decide now (fully
# LLM), not a setting the pilot has to understand. A choice the app saved before is dropped; the copilot's "off" (the
# app's "None: the listed commands only") is a choice of whether, not how much, and stays.
MANAGED = (("llm", "mode"), ("crew", "mode"), ("cabin", "llm"), ("ground", "llm"))
# Always so, the app's saved settings never otherwise (no longer settings in the app): the radio range, the controllers'
# personalities and natural speech; announcements repeated in the radio's language; the copilot on the main language
# model, answering beyond the sim's data; the language model's waits, from its pace on this PC (``waits``). And what
# LocalTC manages for everyone: ATC's unscripted moments and callsign check, the flight stopped at the gate, the
# phraseology by region and ATC's language by the pilot's, LocalTC's own traffic under ATC with the runways the sim's
# traffic uses, the other flights on the frequency (whoever's traffic they are), the copilot never repeating ATC's
# words first, the cabin crew's words in the radio log, each airline's own turnaround (a balanced one for an airline
# not known), the radio effect, the ATIS read aloud and the copilot's calls spoken; the built-in SimConnect, speakers
# (no sidetone) and the controllers' speaking speed. Only this file, for working on LocalTC, can set another.
FIXED = (("atc", "radio_range"), ("atc", "personalities"), ("atc", "humanize"), ("cabin", "english_too"),
         ("cloud", "copilot"), ("crew", "beyond_facts"), ("crew", "timeout_s"), ("crew", "patience_s"),
         ("llm", "timeout_s"), ("llm", "budget_s"), ("llm", "patience_s"),
         ("account", "companion_lan"), ("account", "companion_remote_map"),
         ("atc", "unscripted"), ("atc", "callsign_check"), ("session", "auto_stop_at_gate"), ("atc", "phraseology"),
         ("atc", "language"), ("atc", "chatter"), ("traffic", "atc_control"), ("atc", "traffic_runways"),
         ("crew", "repeat_atc"), ("cabin", "show_log"), ("turnaround", "profile"), ("tts", "radio_effect"), ("tts", "atis"),
         ("tts", "copilot"), ("live", "connection"), ("mixer", "sidetone"), ("tts", "rate"),
         ("traffic", "yield_to_me"), ("traffic", "standoff_s"), ("traffic", "gap_m"))


def _managed(data: dict) -> dict:
    """The app's saved settings without what LocalTC decides itself (``MANAGED``, ``FIXED``)."""
    for section, key in MANAGED:
        table = data.get(section)
        if isinstance(table, dict) and key in table and table[key] != "off":
            data = {**data, section: {k: v for k, v in table.items() if k != key}}
    for section, key in FIXED:
        table = data.get(section)
        if isinstance(table, dict) and key in table:
            data = {**data, section: {k: v for k, v in table.items() if k != key}}
    crew = data.get("crew")
    if isinstance(crew, dict) and crew.get("llm") == "off":
        # (The copilot's "None: the listed commands only" is gone: it's on the language model whenever there is one)
        data = {**data, "crew": {k: v for k, v in crew.items() if k != "llm"}}
    return data


def _migrate(data: dict) -> dict:
    """One file's settings from an older version, in today's names: ``[llm] understanding`` is ``[llm] mode`` (the
    app's next save writes it so). Each file on its own, so a saved choice still wins over the config file's."""
    if isinstance(data.get("cloud"), dict):
        c = data["cloud"] = dict(data["cloud"])
        if c.pop("backend", None) == "chatgpt" and "disabled" not in c:
            # The previous ChatGPT mode only used the subscription and the optional local fallback.
            c["disabled"] = ["custom", *CLOUD_ORDER]
        if (effort := c.pop("chatgpt_effort", None)) is not None:
            c.setdefault("chatgpt_atc_effort", "none" if effort == "localtc" else effort)
            c.setdefault("chatgpt_crew_effort", "low" if effort == "localtc" else effort)
    if isinstance(data.get("ground"), dict):
        data["ground"].pop("ramp_mhz", None)  # (it's always sim_api.ramp.RAMP_MHZ now)
    if isinstance(data.get("ui"), dict):
        data["ui"].pop("chart_source", None)  # (the in-game charts are gone: the EFB's are ChartFox's)
    cloud = data.get("cloud")
    if isinstance(cloud, dict) and "pollinations" in (cloud.get("order") or ()):  # (gone: it hardly ever answered)
        data = {**data, "cloud": {**cloud, "order": [p for p in cloud["order"] if p != "pollinations"]}}
    llm = data.get("llm")
    if isinstance(llm, dict) and "understanding" in llm:
        llm = dict(llm)
        old = llm.pop("understanding")
        llm.setdefault("mode", LEGACY_LLM_MODES.get(old, old))
        data = {**data, "llm": llm}
    traffic = data.get("traffic")
    if isinstance(traffic, dict) and traffic.get("parked_fill") == "realistic":
        # "Realistic" is "auto", and its limit is the pilot's own now: the number saved beside it was the old list's.
        traffic = {k: v for k, v in traffic.items() if k != "max_parked"}
        data = {**data, "traffic": {**traffic, "parked_fill": "auto"}}
    if isinstance(traffic, dict) and isinstance(traffic.get("with_network"), bool):  # (a switch before 0.6.4 came out)
        data = {**data, "traffic": {**data["traffic"], "with_network": "all" if traffic["with_network"] else "off"}}
    traffic = data.get("traffic")
    if isinstance(traffic, dict) and "fill_gates" in traffic:  # a switch once: the gates have their own fill now
        traffic = {k: v for k, v in traffic.items() if k != "fill_gates"}
        if data["traffic"]["fill_gates"] is True:
            traffic.setdefault("gates", "auto")
        data = {**data, "traffic": traffic}
    # The schedule and NOTAM sources that needed an account of the pilot's own are gone, and their switches with them;
    # so are the traffic's limits, which LocalTC manages itself.
    for section, key in (("traffic", "scheduled"), ("ops", "notams"), ("traffic", "ground_nm"), ("traffic", "taxiing_out"),
                         ("traffic", "mix"), ("traffic", "max_live"), ("traffic", "radius_nm"), ("cabin", "applause"),
                         ("traffic", "ai_jetways")):
        if isinstance(data.get(section), dict) and key in data[section]:
            data = {**data, section: {k: v for k, v in data[section].items() if k != key}}
    tts = data.get("tts")
    if isinstance(tts, dict) and tts.get("provider") in ("piper", "kokoro"):
        # Piper or Kokoro chosen before the voice library: the library is the one voice now (Piper standing in).
        tts = {k: v for k, v in tts.items() if k != "provider"}
        data = {**data, "tts": tts}
    if isinstance(tts, dict) and (AZURE_KEYS & tts.keys() or tts.get("provider") == "azure"
                                  or tts.get("voice") in ONE_VOICE_PIPER):
        # Azure's voices are gone (Kokoro, when it stood in for them, speaks instead), and so are the Piper voices that
        # gave every station the same voice.
        tts = {k: v for k, v in tts.items() if k not in AZURE_KEYS}
        tts.pop("provider", None)  # Azure's: the voice library speaks instead
        if tts.get("voice") in ONE_VOICE_PIPER:
            del tts["voice"]
        data = {**data, "tts": tts}
    return data


AZURE_KEYS = {"kokoro", "azure_region", "azure_monthly_chars", "azure_per_minute", "azure_styles", "cache_mb",
              "chatter_cloud"}
ONE_VOICE_PIPER = {"en_US-lessac-medium", "en_US-ryan-high", "en_GB-alan-medium", "en_US-lessac-low"}


def flown_network(cfg: Config) -> str:
    """The network a flight is flown beside ("vatsim", "ivao"), or "": LocalTC only (the integration off, or chosen)."""
    atc = cfg.atc
    return atc.online_network if atc.online_integration and atc.online_network in ("vatsim", "ivao") else ""


def static_traffic_only(cfg: Config) -> bool:
    """Beside a network, only LocalTC's parked aircraft ([traffic] with_network "static")."""
    return bool(flown_network(cfg)) and cfg.traffic.with_network == "static"


# --- the app's saved settings --------------------------------------------------------------------------------


def merge(base: dict, over: Mapping) -> dict:
    """``base`` with ``over`` on top, section by section."""
    out = dict(base)
    for key, value in over.items():
        out[key] = merge(out[key], value) if isinstance(value, Mapping) and isinstance(out.get(key), dict) else value
    return out


def diff(base: Any, changed: Any) -> Any:
    """What ``changed`` sets differently from ``base`` (both plain dicts): just the changes, by section."""
    if isinstance(base, dict) and isinstance(changed, dict):
        out = {}
        for key, value in changed.items():
            d = diff(base.get(key), value) if key in base else value
            if d is not None and d != {}:
                out[key] = d
        return out
    return None if base == changed else changed


def _without_fixed(changes: dict) -> dict:
    """The changes to save, without what's no longer the pilot's (``MANAGED``, ``FIXED``): never written again."""
    out = {}
    for section, table in changes.items():
        if isinstance(table, dict):
            table = {k: v for k, v in table.items()
                     if (section, k) not in FIXED and (section, k) not in MANAGED}
            if table:
                out[section] = table
        else:
            out[section] = table
    return out


def tidy_settings(config_path: str | None = None, path: Path | None = None) -> bool:
    """An existing pilot's saved settings with what LocalTC now decides itself taken out (``MANAGED``, ``FIXED``, the
    copilot's old "None"): already ignored when they're loaded, and gone from the file too, so it says what's so. The
    rest is kept as it was. True when the file was rewritten."""
    path = path or settings_path()
    if path is None or not path.is_file():
        return False
    try:
        saved = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return False
    stale = any(isinstance(saved.get(section), dict) and key in saved[section] for section, key in (*FIXED, *MANAGED)) \
        or (isinstance(saved.get("crew"), dict) and saved["crew"].get("llm") == "off")
    if not stale:
        return False
    save_settings(load_config(config_path, settings=path), path=path)
    return True


def save_settings(cfg: Config, *, base: Config | None = None, path: Path | None = None) -> Path:
    """Save what ``cfg`` changes relative to the config file (``base``, default: loaded without settings)."""
    path = path or settings_path() or data_dir() / "settings.toml"
    base = base if base is not None else load_config(settings=None)
    changes = _without_fixed(diff(msgspec.to_builtins(base), msgspec.to_builtins(cfg)) or {})
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("# Saved by the LocalTC app: only the settings changed from config/localtc.toml.\n"
                   "# Delete this file to go back to that file's settings.\n\n" + dump_toml(changes), encoding="utf-8")
    tmp.replace(path)
    return path


_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


def dump_toml(data: Mapping, _prefix: str = "") -> str:
    """TOML for plain settings: strings, numbers, booleans, lists of those, and nested sections."""
    plain = [(k, v) for k, v in data.items() if not isinstance(v, Mapping) and v is not None]
    tables = [(k, v) for k, v in data.items() if isinstance(v, Mapping)]
    lines = [f"{_key(k)} = {_value(v)}" for k, v in plain]
    out = "\n".join(lines) + ("\n" if lines else "")
    for key, table in tables:
        name = f"{_prefix}.{_key(key)}" if _prefix else _key(key)
        body = dump_toml(table, name)
        if body.strip():
            out += f"\n[{name}]\n" + body
    return out


def _key(key: str) -> str:
    return key if _BARE_KEY.match(key) else _value(key)


def _value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_value(v) for v in value) + "]"
    raise TypeError(f"can't write {value!r} as a setting")
