"""The app's side of the page: settings, the flight plan, starting and stopping a flight, and
turning bus events into what the page shows.

Everything here runs on the app's asyncio loop. Slow work (downloads, voice previews, SimBrief)
goes to threads, and model downloads report progress to the page as they go.
"""

import asyncio
import threading
from contextlib import suppress
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import zipfile
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import msgspec

from localtc import __version__, components, languages, models
from localtc.airports import AirportCache, load_airport
from localtc.app import LiveSession, run_session
from localtc.config import (
    Config,
    ConfigError,
    data_dir,
    flown_network,
    load_config,
    save_settings,
    settings_path,
    static_traffic_only,
    tidy_settings,
)
from localtc.console import PHASES, log_dir
from localtc.flightplan import (
    FlightPlan,
    FlightPlanError,
    apply_plan,
    fetch_simbrief,
    load_plan,
    manual_plan,
    save_plan,
)
from localtc.dsp.clips import CLIPS, clip_id
from localtc.radiolog import radio_line
from localtc.sim_api.ramp import RAMP_MHZ, on_ramp
from localtc.sim_api import (
    AirportData,
    AtcAlert,
    AtcOperations,
    AtcThinking,
    AtcTransmission,
    AtisBroadcast,
    BusEvent,
    CabinSpeech,
    CrewSpeech,
    IntercomHeard,
    OwnshipState,
    RadioChatter,
    RampSpeech,
    Transcript,
    PhaseChanged,
    IntercomPressed,
    IntercomReleased,
    PttPressed,
    PttReleased,
    RadioTuned,
    TrafficControlStatus,
    OnlineAtc,
    TrafficDetails,
    LocalTrafficFlights,
    TrafficSnapshot,
    encode_event,
)
from localtc.ui.server import EventStream, HttpError, Raw, sse
from localtc.ui.companion import CompanionHub, CompanionServer, compact_zones
from localtc.ui.pilot import PilotRoutes
from localtc.ui.updates import Updates

log = logging.getLogger(__name__)

NETWORK_TRAFFIC_NM = 250.0  # the online network's pilots drawn on the Live Map this far around the flight
RADIO_HISTORY = 400
PANEL_LINES = 60  # the radio log's lines the sim's panel shows
# The views that pop out into a window of their own, and the window's name for each.
POPOUT_VIEWS = {"atc": "ATC", "map": "Live Map", "efb": "EFB", "logbook": "Logbook",
                "settings": "Settings"}
COMPONENTS = ("ollama", "gpu", "webview2")  # installed from the app (localtc.components), as the models are
OWN_EVERY_S = 0.25
FLIGHT_EVERY_S = 1.0
FINAL_NM = 10.0  # the arrival runway's final on the Live Map: from this far out
COMPANION_ZONES_EVERY_S = 30.0  # the phone's ATC zones: again after a handoff or a taxi clearance, else this often
FREQ_LABELS = {"atis": "ATIS", "awos": "AWOS", "asos": "ASOS", "clearance": "CLR", "ramp": "RAMP", "ground": "GND", "tower": "TWR",
               "departure": "DEP", "approach": "APP", "center": "CTR", "unicom": "UNICOM", "ctaf": "CTAF",
               "multicom": "MULTICOM", "fss": "FSS", "clearance_pretaxi": "PRE-TAXI", "remote_clearance": "RCO CLR"}
FREQ_ORDER = list(FREQ_LABELS)


def freq_label(kind: str) -> str:
    """A frequency's kind on the airport box: "GND", "PRE-TAXI" (never the sim's "CLEARANCE_PRETAXI")."""
    return FREQ_LABELS.get(kind, kind.upper().replace("_", " "))
# Live Flights' phases (server/src/sky.ts PHASES) for the engine's.
SKY_PHASES = {"PARKED": "parked", "PUSHBACK": "taxi", "TAXI_OUT": "taxi", "RUNWAY_HOLD": "taxi", "TAKEOFF": "takeoff",
              "DEPARTURE": "climb", "CRUISE": "cruise", "ARRIVAL": "descent", "APPROACH": "approach", "LANDING": "landing",
              "TAXI_IN": "landed"}
DEPARTING = {"PARKED", "PUSHBACK", "TAXI_OUT", "RUNWAY_HOLD", "TAKEOFF", "DEPARTURE", "CRUISE"}
STATUS_FROM_NM = 40.0  # the flight's status in the airport box this far from the departure ...
STATUS_UNTIL_NM = 150.0  # ... until this close to the destination (then its frequencies and ATIS)


CLEAR_AFTER_S = 600  # a flight's map, details and radio log stay this long after it ends, then the app is clean
SHIFT_BREAK_S = 5 * 3600  # this long between flights and ATC's on a new shift


def next_shift(last_end: float, shift: int, now: float) -> int:
    """ATC's shift for a flight starting ``now``: the next one after a break of 5 hours or more since the last flight
    ended (each station's controller and voice the same through a flight, others after a long break)."""
    return shift + 1 if last_end and now - last_end >= SHIFT_BREAK_S else shift


class AppController:
    def __init__(self, cfg: Config | None = None, *, config_path: str | None = None,
                 plan_path: Path | None = None, cache: AirportCache | None = None) -> None:
        from localtc.dsp.portaudio import GATE

        GATE.current()  # the sound devices connected as LocalTC opens: what's connected later is told from these
        self.config_path = config_path
        first_run = (path := settings_path()) is not None and not path.exists()
        if cfg is None and not first_run:
            try:  # an existing pilot's file: what LocalTC decides itself now taken out of it (config.FIXED)
                if tidy_settings(config_path):
                    log.info("Settings: those LocalTC now decides itself taken out of %s", path)
            except Exception:  # noqa: BLE001 - a tidy-up: never in the way of the app starting
                log.debug("Settings not tidied", exc_info=True)
        self.cfg = cfg or load_config(config_path)
        self._told_ramp_off = False  # tuned the ramp with the ground crew off: said once
        if cfg is None and first_run:
            self.cfg.voice.enabled = True  # the app is for flying with a microphone; the CLI asks with --voice
        self.stream = EventStream(lambda: self.on_connect())  # a page that fell behind starts again from all of it
        self.plan_path = plan_path or data_dir() / "flightplan.json"
        # The last flight's plan only while it's young (LocalTC restarted mid-flight carries on with it): a day-old
        # one opened the app with its destination, flight number and aircraft already filled in.
        self.plan: FlightPlan | None = load_plan(self.plan_path) if _young(self.plan_path) else None
        self.cache = cache or AirportCache()
        self.live: LiveSession | None = None
        self.status, self.status_detail = "idle", ""
        self.radio: deque[dict] = deque(maxlen=RADIO_HISTORY)
        # The sim's panel: the radio log's lines by number. Their times go back to 0 with each flight (and the app's
        # own lines before it have none), so "newer than this time" lost lines.
        self._radio_seq = 0
        self._panel_radio: deque[tuple[int, dict]] = deque(maxlen=PANEL_LINES)
        self.own: dict | None = None
        self.traffic: list[dict] = []
        self.airports: dict[str, Any] = {}  # icao -> Airport seen this session
        self.flight: dict = {}
        self.jobs: dict[str, dict] = {}
        self.muted = False
        self.online_view: dict = {}  # the online network's controllers, for the ATC tab (``_online``)
        self._vehicles: list[dict] = []  # the ground vehicles LocalTC drives, for the Live Map
        self._flights: dict = {}  # what the sim's own AI says of its aircraft (TrafficDetails), by object id
        self._ours: dict = {}  # ... and LocalTC's traffic of its own (LocalTrafficFlights)
        self._network_shown = False  # the network's pilots are on the Live Map (``_network_traffic``)
        self.account_prompt = False
        self.model_move: dict | None = None  # the new language model to ask about, once (models.model_move)
        self.voice_update: dict | None = None  # new voices to ask about at the start (models.voice_update)
        self._notes: str | None = None  # this version's CHANGELOG section, read once for "what's new"
        self.traffic_control: dict | None = None  # EXPERIMENTAL traffic control's last status  # show the one-time account suggestion (after the third flight)
        self._task: asyncio.Task | None = None
        self._chatgpt_signin: asyncio.Task | None = None
        self._chatgpt_cancel: threading.Event | None = None
        self._chatgpt_detail = ""
        self._chatgpt_disconnecting = False
        self._starting = False  # a flight is being started: not in ``_task`` yet
        self._stop: asyncio.Event | None = None
        self._ticker: asyncio.Task | None = None
        self._own_sent = 0.0
        self._index: dict[str, dict] | None = None
        self._index_lock = asyncio.Lock()
        self._airport_waiters: dict[str, list[asyncio.Future]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._last_recording: Path | None = None
        self._clear_task: asyncio.Task | None = None
        self.companion = CompanionHub()
        self.companion.set_route(route_view(self.plan))
        self.window_on_top: Callable[[bool], None] | None = None  # set by the app window (ui/__init__.py)
        self.window_show: Callable[[], None] | None = None  # the same: brings it to the front
        # A view in a window of its own (ui/__init__.py, the app's window): (view, its name) -> opened
        self.window_popout: Callable[[str, str], bool] | None = None
        self.companion_server: CompanionServer | None = None
        self.pilot = PilotRoutes(lambda: self.cfg, self.publish, hub=self.companion,
                                 on_signed_in=self._companion_on, on_signed_out=self._companion_off)
        self.pilot.on_call = self._phone_say  # a call typed on the phone or the website, through the account
        from localtc.ui.efb_api import EfbRoutes

        self.efb = EfbRoutes(self)  # the EFB tab and the companion's (ui/efb_api.py)
        self._last_atc: AtcTransmission | None = None
        self._zones_who: tuple = ()
        self._zones_at = -COMPANION_ZONES_EVERY_S
        self._zones_task: asyncio.Task | None = None
        self.updates = Updates(lambda: self.cfg.ui.updates, self.publish, lambda: self.live is not None)
        # The transmissions kept to play again ([ui] replay_audio): on to a phone watching through the account.
        CLIPS.enabled = self.cfg.ui.replay_audio
        CLIPS.listeners = [self.companion.add_clip]

    # --- wiring ---------------------------------------------------------------------------------------------

    def routes(self) -> dict:
        get, post = "GET", "POST"
        return {
            (get, "state"): self.api_state,
            (get, "panel"): self.api_panel,
            (post, "flight/start"): self.api_start,
            (post, "window/show"): self.api_window_show,
            (post, "window/popout"): self.api_window_popout,
            (post, "flight/stop"): self.api_stop,
            (post, "flight/plan"): self.api_plan,
            (post, "flight/simbrief"): self.api_simbrief,
            (post, "radio/say"): self.api_say,
            (post, "radio/crew"): self.api_crew,
            (post, "voice/crew_preview"): self.api_crew_preview,
            (post, "voice/cabin_preview"): self.api_cabin_preview,
            (post, "support"): self.api_support,
            (post, "radio/ptt"): self.api_ptt,
            (post, "radio/tune"): self.api_tune,
            (post, "radio/select"): self.api_select_radio,
            (post, "radio/copilot"): self.api_copilot,
            (post, "radio/mute"): self.api_mute,
            (post, "account/prompt"): self.api_account_prompt,
            (post, "models/move"): self.api_model_move,
            (post, "voices/update"): self.api_voice_update,
            (get, "settings"): self.api_settings,
            (post, "settings"): self.api_save_settings,
            (get, "models"): self.api_models,
            (get, "cloud"): self.api_cloud,
            (post, "cloud/key"): self.api_cloud_key,
            (post, "cloud/test"): self.api_cloud_test,
            (get, "cloud/chatgpt"): self.api_chatgpt_status,
            (post, "cloud/chatgpt"): self.api_chatgpt_action,
            (post, "cloud/chatgpt/test"): self.api_chatgpt_test,
            (post, "cloud/chatgpt/models"): self.api_chatgpt_models,
            (get, "tts"): self.api_tts,
            (post, "models/install"): self.api_install,
            (post, "models/profile"): self.api_profile,
            (get, "devices"): self.api_devices,
            (get, "joystick"): self.api_joystick,
            (post, "joystick/detect"): self.api_joystick_detect,
            (get, "permissions"): self.api_permissions,
            (post, "permissions/open"): self.api_permissions_open,
            (post, "voice/preview"): self.api_preview,
            (post, "mixer"): self.api_mixer,
            (post, "voice/mic_test"): self.api_mic_test,
            (get, "airport"): self.api_airport,
            (get, "zones"): self.api_zones,
            (get, "airport/layout"): self.api_layout,
            (get, "clip"): self.api_clip,
            (post, "clip/play"): self.api_clip_play,
            (post, "clip/stop"): self.api_clip_stop,
            (get, "logo"): self.api_logo,
            (get, "airports/search"): self.api_search,
            (get, "airports/around"): self.api_airports_around,
            (post, "dev/note"): self.api_note,
            (get, "dev/sessions"): self.api_sessions,
            (post, "dev/export"): self.api_export,
            (post, "open"): self.api_open,
            (get, "update"): self.api_update,
            (post, "update/check"): self.api_update_check,
            (post, "update/download"): self.api_update_download,
            (post, "update/install"): self.api_update_install,
            **self.pilot.routes(),
            **self.efb.routes(),
        }

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._log_handler = _UiLogHandler(self, loop)
        logging.getLogger().addHandler(self._log_handler)
        loop.create_task(self._companion_on())
        loop.call_later(3.0, lambda: asyncio.ensure_future(self.pilot.recover(self._recording_now())))
        loop.call_later(4.0, lambda: asyncio.ensure_future(self.pilot.refresh_sharing()))  # Live Flights' choices
        loop.call_later(2.0, lambda: asyncio.ensure_future(self._ask_model_move()))
        loop.call_later(2.5, lambda: asyncio.ensure_future(self._ask_voice_update()))
        self._discord_task = loop.create_task(self._discord_loop())
        if self.cfg.ui.updates != "off":
            loop.call_later(5.0, lambda: asyncio.ensure_future(self.updates.check()))  # after the window is up

    async def _discord_loop(self) -> None:
        """The flight on the pilot's Discord profile, when they've asked for it; at Discord's pace."""
        from localtc.discord_rpc import Presence, activity
        from localtc.sim_api.ramp import on_ramp

        presence, started = Presence(), 0
        while True:
            flight = self.flight if self.cfg.ui.discord else {}
            com1 = (self.own or {}).get("com1") if flight else None
            if flight and not flight.get("tuned") and on_ramp(com1):
                # On the ground crew's frequency: "Ramp 119.990", not "Not on a frequency"
                flight = {**flight, "tuned": {"station": "Ramp", "mhz": com1}}
            started = (started or int(time.time())) if flight else 0
            presence.show(activity(flight, started))
            await asyncio.sleep(15.0)

    def _recording_now(self) -> tuple[str, ...]:
        """The recording a flight running now is writing (not one to make a logbook line from)."""
        live = self.live
        return (str(live.recording.resolve()),) if live is not None and live.recording is not None else ()

    async def _companion_on(self) -> None:
        """The phone's direct line on this network: only for a signed-in account, with the companion on."""
        c = self.cfg.account
        self.companion.remote_map = c.companion_remote_map
        if not (c.companion and c.companion_lan) or not await asyncio.to_thread(lambda: self.pilot.account.signed_in):
            return
        if self.companion_server is None:
            self.companion_server = CompanionServer(self.companion, zones=self.api_zones, say=self._phone_say,
                                                    efb=lambda cmd: self.efb.command(cmd))
            try:
                port = await self.companion_server.start(c.companion_port)
                log.info("Companion app: listening on the local network, port %d", port)
            except OSError as exc:
                log.warning("Companion app: can't listen on the local network (%s)", exc)
                self.companion_server = None
                return
        await self.pilot.share_connect(self.companion_server.urls(), self.companion.key)

    async def _companion_off(self) -> None:
        await asyncio.sleep(0)  # a flight's end on its way out goes first
        await self.pilot.close_link()
        if self.companion_server is not None:
            await self.companion_server.close()
            self.companion_server = None

    def detach(self) -> None:
        if getattr(self, "_log_handler", None) is not None:
            logging.getLogger().removeHandler(self._log_handler)
            self._log_handler = None

    def on_connect(self) -> list[bytes]:
        """What a page gets as soon as it opens: the whole current picture."""
        out = [sse("state", self.state()), sse("radio_history", list(self.radio))]
        if self.companion.trail:
            out.append(sse("trail", self.companion.trail))  # the path flown so far: the Live Map's green line
        if self.own:
            out.append(sse("own", self.own))
        if self.traffic:
            out.append(sse("traffic", self.traffic))
        return out

    def publish(self, kind: str, data: Any) -> None:
        self.stream.publish(kind, data)
        if kind == "own":
            self.companion.set_own(data)
            self._companion_zones_soon()
        elif kind == "traffic":
            self.companion.set_traffic(data)
        elif kind == "radio":
            self.companion.add_radio(data)
        elif kind == "flight":
            self.companion.set_status(self.companion_view() if data else {"active": False})
            self.companion.set_airports(self.companion_airports() if data else [])
            if data:
                self._companion_zones_soon()
            else:
                self.companion.set_zones(None)

    def _network_traffic(self) -> None:
        """The online network's pilots around the flight for the Live Map, the ones the sim doesn't show already (the
        pilot client puts the nearest in the sim: those are drawn as its traffic, where they are exactly)."""
        store = getattr(self.live, "online_store", None) if self.live is not None else None
        own = self.own
        if store is None or own is None:
            if self._network_shown:
                self._network_shown = False
                self.publish("network_traffic", [])
            return
        in_sim = {str(t.get("callsign") or "").replace(" ", "").upper() for t in self.traffic}
        net = {"vatsim": "VATSIM", "ivao": "IVAO"}.get(store.network, store.network.upper())
        shown = [{"id": f"net:{p['callsign']}", "callsign": p["callsign"], "type": f"{p['type']} {net}".strip(),
                  "lat": p["lat"], "lon": p["lon"], "alt": p["alt"], "hdg": p["hdg"], "gs": p["gs"], "ground": p["ground"]}
                 for p in store.pilots_near(own["lat"], own["lon"], NETWORK_TRAFFIC_NM) if p["callsign"] not in in_sim]
        self._network_shown = bool(shown)
        self.publish("network_traffic", shown)

    def _online(self, error: str | None = None) -> None:
        """The flight's frequencies for the Live Map (each airspace, its frequency and who works it: LocalTC, or VATSIM /
        IVAO top-down), and with a network its controllers for the ATC tab: who covers the aircraft, who it should be
        with, and whether COM1 is on one of theirs (LocalTC quiet)."""
        engine = self.live.engine if self.live is not None else None
        if engine is None:
            return
        try:
            frequencies = engine.frequency_plan()
        except Exception:  # noqa: BLE001 - a table for the map: never stops the flight
            log.exception("The flight's frequency plan failed")
            frequencies = []
        if not engine.cfg.online_network:
            self.online_view = {"frequencies": frequencies}
            self.publish("online", self.online_view)
            return
        from localtc.atc_core import online as online_atc

        own = engine.state.aircraft
        here = {c.callsign for c in online_atc.covering(engine.online, own)} if own is not None else set()
        best, tuned = engine.online_best, engine.online_tuned
        self.online_view = {
            "active": engine.cfg.online_network,
            "error": error if error is not None else self.online_view.get("error", ""),
            "controllers": [{"callsign": c.callsign, "mhz": c.frequency_mhz, "kind": c.kind, "covering": c.callsign in here,
                             "best": best is not None and c.callsign == best.callsign,
                             "tuned": tuned is not None and c.callsign == tuned.callsign}
                            for c in sorted(engine.online, key=lambda c: (c.callsign not in here, c.callsign))
                            if c.kind != "ATIS" or (tuned is not None and c.callsign == tuned.callsign)],
            "muted": engine.online_muted,
            "frequencies": frequencies,
        }
        self.publish("online", self.online_view)

    def state(self) -> dict:
        return {
            "status": self.status, "detail": self.status_detail,
            "source": self.source_kind, "plan": msgspec.to_builtins(self.plan) if self.plan else None,
            "flight": self.flight, "copilot": self.live.copilot_mode if self.live else self.cfg.copilot.mode,
            "copilot_mode": self.cfg.ui.copilot,
            "muted": self.muted, "dev_mode": self.cfg.ui.dev_mode, "map_mark": self.cfg.ui.map_mark, "voice": self.cfg.voice.enabled, "theme": self.cfg.ui.theme,
            "ptt": {"mode": self.cfg.voice.ptt, "key": self.cfg.voice.ptt_key, "joystick": self.cfg.voice.ptt_joystick,
                    "intercom": self.cfg.voice.intercom_key if self.cfg.crew.enabled else "",
                    "cabin": self.cfg.voice.cabin_key if self.cfg.cabin.enabled else ""},
            "cabin": self.cfg.cabin.enabled,
            "recording": str(self.live.recording) if self.live and self.live.recording else None,
            "jobs": self.jobs, "map_tiles": self.cfg.ui.map_tiles, "platform": sys.platform,
            "simbrief_user": self.cfg.ui.simbrief_user, "lookup_kinds": list(self.cfg.ui.lookup_kinds),
            "require_plan": self.cfg.ui.require_plan,
            # The window's language, and whether the pilot has been asked (once: the setup, or a question after the
            # update that brought them); the copilot's.
            "language": self.cfg.ui.language, "language_asked": self.cfg.ui.language_asked,
            "languages": languages.listing(), "crew_language": self.cfg.crew.language,
            "version": __version__, "update": self.updates.view(), "update_skipped": self.cfg.ui.update_skipped,
            "coffee_clicked": self.cfg.ui.coffee_clicked,
            "account_prompt": self.account_prompt, "traffic_control": self.traffic_control,
            "model_move": self.model_move, "voice_update": self.voice_update,
            "welcome": not self.cfg.ui.welcome_seen,
            # A new install: the setup guide (in place of the welcome notes, which it holds). Never on an install
            # that has seen the welcome already.
            "setup": not self.cfg.ui.setup_done and not self.cfg.ui.welcome_seen,
            "whats_new": self._whats_new(),
            # VATSIM/IVAO beside LocalTC: on, the ATC tab has the choice (Only LocalTC unless changed); what's online.
            "online": {"integration": self.cfg.atc.online_integration, "network": self.cfg.atc.online_network or "local",
                       "own_radio": self.cfg.atc.own_radio, **self.online_view},
        }

    def _whats_new(self) -> dict | None:
        """This version's notes, once after an update: from CHANGELOG.md, beside the app. Not on a first start (the
        welcome is shown then, and closing it counts as seen) nor with no notes for this version."""
        ui = self.cfg.ui
        if not ui.welcome_seen or ui.notes_seen == __version__:
            return None
        if self._notes is None:
            from localtc.update import changelog_section, install_root

            try:
                self._notes = changelog_section((install_root() / "CHANGELOG.md").read_text(encoding="utf-8"), __version__)
            except OSError:
                self._notes = ""
        return {"version": __version__, "notes": self._notes} if self._notes else None

    async def _count_flight(self) -> None:
        """One more flight flown. After the third, without an account, the app suggests one, once."""
        ui = self.cfg.ui
        ui.flights_done += 1
        if self.source_kind == "live":
            ui.last_flight_end = time.time()
        if ui.flights_done >= ACCOUNT_PROMPT_FLIGHTS and not ui.account_prompted:
            signed_in = await asyncio.to_thread(lambda: self.pilot.account.signed_in)
            self.account_prompt = not signed_in
            ui.account_prompted = True  # asked once, whatever the answer
        try:
            await asyncio.to_thread(save_settings, self.cfg, base=load_config(self.config_path, settings=None))
        except Exception as exc:  # noqa: BLE001 - a count not saved never spoils the end of a flight
            log.info("Couldn't save the flight count: %s", exc)

    async def _ask_model_move(self) -> None:
        """LocalTC's language model is Qwen3 1.7B now: a pilot who has Llama 3.2 3B (the one before) is asked, once,
        whether to download the new one and whether to keep the old (models.model_move)."""
        try:
            state = await asyncio.to_thread(lambda: models._ollama(self.cfg).status())
            self.model_move = models.model_move(self.cfg, state)
        except Exception as exc:  # noqa: BLE001 - a question not asked spoils nothing
            log.info("Couldn't check the language models: %s", exc)
            return
        if self.model_move is not None:
            self._push_state()

    async def api_model_move(self, args: dict) -> dict:
        """The answer to ``model_move``: "remove" (Qwen3 1.7B, and Llama 3.2 3B removed once Qwen is in), "keep"
        (Qwen3 1.7B, Llama 3.2 3B kept and still in the list) or "old" (staying with Llama 3.2 3B). Asked once,
        whatever the answer."""
        choice = str(args.get("choice") or "")
        if choice not in ("remove", "keep", "old"):
            raise HttpError(400, f"unknown choice {choice!r}")
        move, self.model_move = self.model_move or models.model_move(self.cfg, await asyncio.to_thread(
            lambda: models._ollama(self.cfg).status())), None
        self.cfg.ui.model_moved = True
        if choice == "old":
            self.cfg.llm.model = models.FORMER_LLM
        await asyncio.to_thread(save_settings, self.cfg, base=load_config(self.config_path, settings=None))
        if choice != "old" and move is not None:
            asyncio.create_task(self._move_model(move, remove=choice == "remove"))
        self._push_state()
        return {"model": self.cfg.llm.model}

    async def _ask_voice_update(self) -> None:
        """New voices LocalTC has for what's on this PC (models.voice_update), the first start of a new version: downloaded
        by themselves, not asked about. Then anything this PC's choices still need (the speech recognition chosen for
        it, the voices): LocalTC picks them by the computer, and fetches them."""
        try:
            update = await asyncio.to_thread(models.voice_update, self.cfg)
        except Exception as exc:  # noqa: BLE001 - nothing fetched spoils nothing: the voices there stand in
            log.info("Couldn't check for new voices: %s", exc)
            update = None
        kinds = list(update["kinds"]) if update is not None else []
        if update is not None:
            self.system(f"Downloading LocalTC's new voices ({update['mb']} MB): the ones you have speak meanwhile.", "info")
        try:
            missing = [s.kind for s in await asyncio.to_thread(models.status, self.cfg)
                       if not s.installed and s.kind in AUTO_KINDS and s.kind not in kinds]
        except Exception as exc:  # noqa: BLE001 - as above
            log.info("Couldn't check the downloads: %s", exc)
            missing = []
        if kinds or missing:
            await self.api_install({"kinds": [*kinds, *missing]})

    async def api_voice_update(self, args: dict) -> dict:
        """The answer to ``voice_update``: "install" (downloaded now, Settings shows them coming) or "later"
        (asked again at the next start)."""
        choice = str(args.get("choice") or "")
        if choice not in ("install", "later"):
            raise HttpError(400, f"unknown choice {choice!r}")
        update, self.voice_update = self.voice_update, None
        if choice == "install" and update is not None:
            await self.api_install({"kinds": update["kinds"]})
        self._push_state()
        return {"jobs": self.jobs}

    async def _move_model(self, move: dict, *, remove: bool) -> None:
        """The new model downloaded if it isn't there, then the old one removed if asked: never before the new one is
        in, so a failed download leaves the pilot a model to fly with."""
        if move.get("download"):
            if self.jobs.get("llm", {}).get("state") != "running":
                self.jobs["llm"] = {"state": "running", "message": "Starting ...", "fraction": None}
                self.publish("jobs", self.jobs)
                await self._install("llm")
            if self.jobs.get("llm", {}).get("state") != "done":
                self.system(f"{move['new_label']} didn't download: Settings > Models has it to try again"
                            + (f", and {move['old_label']} is still there" if remove else ""), "warn")
                return
        if remove:
            from localtc.llm import OllamaBackend

            gone = await asyncio.to_thread(OllamaBackend(base_url=self.cfg.llm.base_url).delete, move["old"])
            self.system(f"{move['old_label']} removed ({move['old_gb']} GB freed)" if gone
                        else f"Couldn't remove {move['old_label']}: Ollama still has it", "info" if gone else "warn")

    async def api_account_prompt(self, args: dict) -> dict:
        """The account suggestion answered (either way): not shown again."""
        self.account_prompt = False
        self._push_state()
        return {}

    def _push_state(self) -> None:
        self.publish("state", self.state())

    def _set_status(self, status: str, detail: str = "") -> None:
        self.status, self.status_detail = status, detail
        self._push_state()
        self.apply_on_top()

    def apply_on_top(self) -> None:
        """The window above the others, as ``[ui] on_top`` asks: always, or while a flight is running."""
        if self.window_on_top is None:
            return
        wanted = self.cfg.ui.on_top == "always" or (self.cfg.ui.on_top == "flying" and self.status in ("starting", "running"))
        try:
            self.window_on_top(wanted)
        except Exception as exc:  # the window is closing, or the platform can't
            log.debug("Couldn't set the window on top: %s", exc)

    def system(self, text: str, level: str = "info") -> None:
        if level == "warn":
            # The same warning again: its line counts up ("(12)"), never a line each time, which filled the whole log
            # with one fault and left no room for the radio.
            said = next((line for line in reversed(self.radio) if line.get("kind") == "system" and line.get("text") == text), None)
            if said is not None:
                said["count"] = said.get("count", 1) + 1
                self.publish("radio_repeat", {"text": text, "count": said["count"]})
                return
        self._radio({"kind": "system", "text": text, "level": level, "t": self.live.now() if self.live else None})

    def _radio(self, line: dict) -> None:
        self.radio.append(line)
        self._radio_seq += 1
        self._panel_radio.append((self._radio_seq, line))
        self.publish("radio", line)

    # --- a flight ---------------------------------------------------------------------------------------------

    def flight_config(self) -> Config:
        """The config a flight starts with: the settings, plus the flight plan."""
        cfg = msgspec.convert(msgspec.to_builtins(self.cfg), Config)
        cfg.source.kind = self.source_kind
        if self.plan is not None:
            apply_plan(self.plan, cfg.flight)
        # VATSIM / IVAO hybrid: the network's aircraft are the traffic (the pilot client puts them in the sim, and
        # ATC sees them there). LocalTC's real-world flights on top would be a second, different sky: only if asked for.
        cfg.traffic.enabled = traffic_flown(cfg)
        return cfg

    @property
    def source_kind(self) -> str:
        """What the app flies: its own ``[ui] source`` setting, which starts as the live sim. ``[source] kind`` in
        config/localtc.toml is the command line's development default (a recording) and never applies here."""
        return self.cfg.ui.source

    async def start(self) -> None:
        if self._starting:
            return  # pressed twice: the first is on its way (both got through, and there were two of everything, the
            # copilot, the traffic, the vehicles, with no way to stop the first)
        if self._task is not None and not self._task.done():
            raise HttpError(409, "a flight is already running")
        self._starting = True
        try:
            await self._start()
        finally:
            self._starting = False

    async def _start(self) -> None:
        self.online_view = {}
        if self.source_kind == "live" and next_shift(self.cfg.ui.last_flight_end, self.cfg.atc.shift, time.time()) != self.cfg.atc.shift:
            self.cfg.atc.shift += 1  # back after a break: other controllers on (saved with the flight count)
            log.info("ATC: a new shift (%d) since the last flight", self.cfg.atc.shift)
        if self._clear_task is not None:
            self._clear_task.cancel()
            self._clear_task = None
        if self.cfg.copilot.mode != "off":
            # Every flight starts with the copilot off the radio, whatever the last one ended with ("copilot radio, no
            # matter what, off by default"): it's switched on in the flight when wanted.
            self.cfg.copilot.mode = "off"
        cfg = self.flight_config()
        record = cfg.recorder.enabled or cfg.ui.dev_mode
        self._stop = asyncio.Event()
        self.flight, self.own, self.traffic = {}, None, []
        self.radio.clear()
        self.publish("radio_history", [])
        self._set_status("starting", "Loading the models ...")
        if cfg.source.kind == "replay":
            self.system(f"Developer mode: replaying the recording {cfg.replay.path}, not the sim "
                        "(Settings > App > Sim to change)", "warn")
        else:
            self.system({"msfs": "Connecting to MSFS (2020 or 2024, whichever is running) ...",
                         "xplane": "Connecting to X-Plane 12 ..."}.get(
                cfg.live.sim, "Connecting to the simulator (MSFS 2020 or 2024, or X-Plane 12: whichever is running) ..."))
            if traffic_left_out(self.cfg):
                self.system(NO_TRAFFIC.format(net=self.cfg.atc.online_network.upper()), "warn")
            if cfg.atc.taxi_guide:
                # A new version of the arrows' package: put in only with the sim closed (put in under a running sim,
                # it had the old one with its files gone, and showed no arrows all flight). No word of it: the pilot
                # found the warning a nuisance, and the arrows shown are always the ones the sim has whole.
                from localtc import simpkg
                from localtc.app import msfs_running

                running = await asyncio.to_thread(msfs_running)
                await asyncio.to_thread(simpkg.install, sim_running=running)
        self._task = asyncio.create_task(self._run(cfg, record))

    async def _run(self, cfg: Config, record: bool) -> None:
        try:
            recording = await run_session(cfg, record=record, on_event=self.on_event, stop=self._stop,
                                          on_ready=self._on_ready)
            self._last_recording = recording or self._last_recording
            self.system(f"Flight ended. Recording: {recording}" if recording else "Flight ended.")
            if not self.cfg.ui.require_plan and self.plan is not None:
                # A filed plan is that flight's: the next one starts without one until it's filed.
                self.plan = None
                self.plan_path.unlink(missing_ok=True)
            self.companion.set_status({"active": False})
            asyncio.create_task(self.pilot.live({"active": False}, force=True))
            asyncio.create_task(self.pilot.after_flight())  # the logbook's new line, to the account if signed in
            await self._count_flight()
            try:
                latest = await asyncio.to_thread(self.pilot.logbook.flights, 1)
                self.efb.flight_ended(latest[0] if latest else None)  # the achievements it earned
            except Exception:  # noqa: BLE001
                log.debug("EFB end of flight failed", exc_info=True)
            self._clear_soon()
            self._set_status("idle")
        except asyncio.CancelledError:
            self._set_status("idle")
        except (ConfigError, FileNotFoundError, OSError, RuntimeError, ValueError) as exc:
            log.warning("Flight stopped: %s", exc)
            self._clear_soon()
            self._set_status("error", str(exc))
        except Exception as exc:
            log.exception("Flight failed")
            self._clear_soon()
            self._set_status("error", f"{type(exc).__name__}: {exc}")
        finally:
            self.live = None
            if self._ticker:
                self._ticker.cancel()
            asyncio.create_task(self.pilot.sky_stop(ended=True))  # off Live Flights' map, if it was on

    def _clear_soon(self) -> None:
        """The flight over: its plan is no longer kept for the next time the app opens (it opens clean), and in
        ``CLEAR_AFTER_S`` the map, the flight's details and the radio log are cleared, unless another flight began."""
        if self._clear_task is not None:
            self._clear_task.cancel()
        flown = self.plan
        if flown is not None and self.source_kind == "live":
            try:
                self.plan_path.unlink(missing_ok=True)
            except OSError as exc:
                log.debug("Couldn't remove the flown plan: %s", exc)
        self._clear_task = asyncio.create_task(self._clear_later(flown))

    async def _clear_later(self, flown: FlightPlan | None) -> None:
        await asyncio.sleep(CLEAR_AFTER_S)
        if self.live is None and self.status not in ("starting", "running"):
            self.clear_flight(flown)

    def clear_flight(self, flown: FlightPlan | None = None) -> None:
        """Nothing of the last flight left on screen: the aircraft, the traffic, the path, the radio log and the
        flight's details; its plan too (``flown``), unless a new one was loaded since."""
        self._clear_task = None
        self.flight, self.own, self.traffic = {}, None, []
        self.radio.clear()
        self.companion.trail = []
        if flown is not None and self.plan is flown:
            self.plan = None
            self.companion.set_route(route_view(None))
        self.publish("cleared", {})
        self._push_state()
        log.info("The last flight cleared from the screen")

    def _on_ready(self, live: LiveSession) -> None:
        self.live = live
        self._last_recording = live.recording or self._last_recording
        if self.muted:
            live.mute(True)
        self._set_status("running", f"{live.session.sim_product} {live.session.sim_version}".strip())
        self._ticker = asyncio.create_task(self._tick())
        try:
            self.efb.flight_started(live)
        except Exception:  # noqa: BLE001
            log.debug("EFB start failed", exc_info=True)

    async def stop(self) -> None:
        while self._starting:  # (stopped as it starts: once there's a flight to stop)
            await asyncio.sleep(0.02)
        if self._stop is not None:
            self._stop.set()
        if self._task is not None:
            self._set_status("stopping")
            try:
                await asyncio.wait_for(asyncio.shield(self._task), timeout=15)
            except TimeoutError:
                # Ended before the next one starts: a flight restarted with a new plan, the old one still going,
                # was two controllers on the radio.
                self._task.cancel()
                with suppress(asyncio.CancelledError, TimeoutError):
                    await asyncio.wait_for(self._task, timeout=10)

    async def shutdown(self) -> None:
        if self._chatgpt_cancel is not None:
            self._chatgpt_cancel.set()
        with suppress(asyncio.TimeoutError, TimeoutError):
            await asyncio.wait_for(self.pilot.sky_stop(ended=True), timeout=3)  # off Live Flights' map now
        await self.stop()
        await self._companion_off()
        self.detach()

    async def _tick(self) -> None:
        while self.live is not None:
            try:
                self.flight = self.flight_view()
                self.publish("flight", self.flight)
                self._network_traffic()
                await self.pilot.live(self.companion_view())
                await self.pilot.sky(self.sky_view())  # Live Flights, only if the pilot chose to share
            except Exception:
                log.exception("Flight view failed")
            await asyncio.sleep(FLIGHT_EVERY_S)

    def sky_view(self) -> dict:
        """Live Flights: only what the public map is sent of a shared flight (account.SKY_KEYS), nothing else."""
        own, f = self.own or {}, self.flight or {}
        if own.get("lat") is None or not f.get("callsign"):
            return {}
        tuned = f.get("tuned") or {}
        engine = self.live.engine if self.live else None

        def where(icao: str | None) -> list[float] | None:  # an airport's own position, for the map's line
            geo = engine.geometry(icao) if engine is not None and icao else None
            return [round(geo.airport.lat, 3), round(geo.airport.lon, 3)] if geo is not None else None

        route = route_view(self.plan) or {}
        fixes = [{"ident": x["ident"], "lat": round(x["lat"], 4), "lon": round(x["lon"], 4), "kind": x.get("kind") or "fix"}
                 for x in route.get("fixes") or [] if x.get("lat") is not None and x.get("lon") is not None][:150]
        return {
            "callsign": f.get("callsign"), "type": f.get("aircraft"), "airline": airline_iata(f.get("callsign")),
            "from": f.get("origin"), "to": f.get("destination"), "fixes": fixes or None,
            "from_ll": where(f.get("origin")), "to_ll": where(f.get("destination")),
            "route": self.plan.route if self.plan is not None else None, "rules": f.get("rules") or "IFR",
            "phase": SKY_PHASES.get(f.get("phase") or ""), "lat": own["lat"], "lon": own["lon"], "alt": own.get("alt"),
            "gs": own.get("gs"), "hdg": own.get("hdg"), "ground": bool(own.get("ground")),
            "station": tuned.get("station"), "mhz": tuned.get("mhz"),
        }

    def flight_view(self) -> dict:
        """What the ATC tab shows above the radio log."""
        engine = self.live.engine if self.live else None
        if engine is None:
            return {}
        snap = engine.snapshot()
        # At cruise the destination's frequencies and ATIS (and the centre the flight is with), not the departure's:
        # they're what's next, well before the descent. Down at the destination, stopped, still its.
        departing = (snap.phase in DEPARTING and snap.phase != "CRUISE" and not getattr(engine, "_arriving", False))             or snap.phase is None
        icao = (snap.origin if departing else snap.destination) or snap.origin or snap.destination
        airport = self.airports.get(icao or "") or (engine.geometry(icao).airport if engine.geometry(icao) else None)
        atis = engine.current_atis(icao)
        a = snap.assignments
        pos = snap.position
        dest_geo = engine.geometry(snap.destination)
        ete = None
        if dest_geo is not None and pos and pos.get("gs_kt", 0) > 40:
            from localtc.sim_api.geo import haversine_nm

            nm = haversine_nm(pos["lat"], pos["lon"], dest_geo.airport.lat, dest_geo.airport.lon)
            ete = {"nm": round(nm), "min": round(nm / pos["gs_kt"] * 60)}
        return {
            "callsign": snap.callsign,
            "aircraft": getattr(engine.state.flight, "aircraft_type", None) or (self.plan.aircraft if self.plan is not None else None),
            "origin": snap.origin, "destination": snap.destination, "cruise_ft": snap.cruise_ft,
            "phase": snap.phase, "phase_label": PHASES.get(snap.phase or "", snap.phase or ""),
            "airport": airport_summary(airport, engine) if airport else ({"icao": icao} if icao else None),
            "atis": atis.letter if atis else None,
            "atis_source": engine.atis_source_text(atis, engine.state.aircraft) if atis else None,
            "squawk": a.get("squawk"), "altitude_ft": a.get("altitude_ft"),
            "runway": a.get("departure_runway") if departing else a.get("arrival_runway"),
            "approach": str(a["approach"]) if a.get("approach") else None,
            "tuned": msgspec.to_builtins(snap.tuned) if snap.tuned else None,
            "expected": msgspec.to_builtins(snap.expected_contact) if snap.expected_contact else None,
            "pending": msgspec.to_builtins(snap.pending) if snap.pending else None,
            "ete": ete, "rules": getattr(engine.state.flight, "rules", "IFR"),
            "final": None if departing else self._final(dest_geo, a.get("arrival_runway")),
            "taxi": f"{taxi['to']} via {' '.join(taxi['taxiways'])}" if (taxi := engine.taxi_path()) else None,
            "status": self._en_route(engine, snap),
            "star": self._star_given(engine),
        }

    def _star_given(self, engine) -> dict | None:
        """The arrival ATC gave when it isn't the plan's (another runway's: VUTE4C for 30L in place of VUTE3E): its name
        and the route as ATC has it now, for the Live Map's line ("update the star waypoints in the live map")."""
        star = (getattr(engine.cfg, "star", "") or "").upper()
        filed = ((self.plan.star if self.plan is not None else "") or "").upper()
        route = getattr(engine, "route", None)
        if not star or star == filed or route is None:
            return None
        dest = (engine.state.flight.destination or "").upper()
        fixes = [{"ident": f.ident, "lat": round(f.lat, 5), "lon": round(f.lon, 5),
                  "kind": "apt" if f.ident.upper() == dest else "wpt"}
                 for f in route.fixes if f.lat is not None and f.lon is not None]
        return {"name": star, "fixes": fixes} if len(fixes) > 1 else None

    def _final(self, geo, runway: str | None) -> dict | None:
        """The arrival runway ATC gave and its final (``FINAL_NM`` out on the centreline), with the flight plan's:
        the Live Map's route turns in to it. Dubai's STAR for 30L stayed drawn with the A380 cleared for 12R."""
        end = geo.end(runway) if geo is not None and runway else None
        if end is None:
            return None
        import math

        tx, ty = end.threshold
        h, d = math.radians(end.heading_true), FINAL_NM * 1852.0
        return {"runway": end.ident, "threshold": list(geo.frame.to_latlon(tx, ty)),
                "final": list(geo.frame.to_latlon(tx - math.sin(h) * d, ty - math.cos(h) * d)),
                "planned": (self.plan.arr_runway or None) if self.plan is not None else None}

    def _en_route(self, engine, snap) -> dict | None:
        """Between the departure's area and the destination's, the flight's status where the airport box is: the
        destination's frequencies came up at cruise, hours before they were any use. None near either airport."""
        from localtc.atc_core.airlines import TELEPHONY, known
        from localtc.atc_core.phraseology import speech
        from localtc.ops.airline_codes import flight_number, iata_for
        from localtc.sim_api.geo import haversine_nm

        own = engine.state.aircraft
        origin, dest = engine.geometry(snap.origin), engine.geometry(snap.destination)
        if own is None or own.on_ground or dest is None or snap.phase not in ("DEPARTURE", "CRUISE"):
            return None
        to_go = haversine_nm(own.lat, own.lon, dest.airport.lat, dest.airport.lon)
        from_origin = haversine_nm(own.lat, own.lon, origin.airport.lat, origin.airport.lon) if origin is not None else 1e9
        if to_go <= STATUS_UNTIL_NM or from_origin <= STATUS_FROM_NM:
            return None
        total = haversine_nm(origin.airport.lat, origin.airport.lon, dest.airport.lat, dest.airport.lon) \
            if origin is not None else to_go
        callsign = snap.callsign or ""
        code = callsign[:3].upper() if len(callsign) > 3 and callsign[:3].isalpha() and callsign[3:4].isdigit() else ""
        iata = iata_for(code) if code else ""
        kind = getattr(engine.state.flight, "aircraft_type", None) or (self.plan.aircraft if self.plan is not None else "") or ""
        gs = max(own.gs_kt, 1.0)
        ete_min = round(to_go / gs * 60)
        eta = (own.zulu_s + ete_min * 60) % 86400 if own.zulu_s else None
        tuned = snap.tuned
        alt = own.alt_indicated_ft
        name = lambda g: (self.airports.get(g.airport.icao).name if self.airports.get(g.airport.icao) else g.airport.name)  # noqa: E731
        return {
            "airline": TELEPHONY.get(code, "") if code else "", "airline_icao": code, "iata": iata,
            # (Through the app, so the page can clear its white; a defunct airline's from Wikimedia Commons.)
            "logo": f"/api/logo?icao={code}" if code and (iata or getattr(known(code), "logo", "")) else "",
            "flight": flight_number(callsign), "callsign": callsign,
            "aircraft": speech.aircraft_type(kind)[0] or kind, "type": kind,
            "origin": snap.origin, "origin_name": name(origin) if origin is not None else "",
            "destination": snap.destination, "destination_name": name(dest),
            "progress": round(max(0.0, min(1.0, 1 - to_go / total)), 3) if total > 0 else 0.0,
            "to_go_nm": round(to_go), "flown_nm": round(max(0.0, total - to_go)), "ete_min": ete_min,
            "eta": f"{int(eta // 3600):02d}{int(eta % 3600 // 60):02d}Z" if eta is not None else None,
            "altitude": f"FL{round(alt / 100):03d}" if alt >= 18000 else f"{round(alt, -2):,.0f} ft",
            "cruise_ft": snap.cruise_ft, "gs_kt": round(own.gs_kt), "ias_kt": round(own.ias_kt), "vs_fpm": round(own.vs_fpm, -2),
            "heading": round(own.hdg_mag) % 360 or 360,
            "wind": f"{round(own.wind_dir_true):03d}/{round(own.wind_kt)}" if own.wind_kt else None,
            "temp_c": round(own.temperature_c) if own.temperature_c is not None else None,
            "fuel_lb": round(own.fuel_lb, -2) if own.fuel_lb else None,
            "with": f"{tuned.station} {tuned.mhz:.3f}".rstrip("0").rstrip(".") if tuned is not None else None,
            "phase": PHASES.get(snap.phase or "", snap.phase or ""),
        }

    # --- bus events -> the page --------------------------------------------------------------------------------

    def on_event(self, ev: BusEvent) -> None:  # noqa: C901
        try:
            self.efb.observe(ev)  # the EFB: Airport Ops, the checklist, ATC's operations, the flight's facts
        except Exception:  # noqa: BLE001 - the EFB never stops the flight's events reaching the page
            log.debug("EFB observe failed", exc_info=True)
        if isinstance(ev, OwnshipState):
            if ev.t - self._own_sent >= OWN_EVERY_S:
                self._own_sent = ev.t
                self.own = own_view(ev)
                self.publish("own", self.own)
            return
        if isinstance(ev, TrafficDetails):
            self._flights.update((f.object_id, f) for f in ev.flights)
            return
        if isinstance(ev, LocalTrafficFlights):
            self._ours.update((f.object_id, f) for f in ev.flights)
            for gone in ev.gone:
                self._ours.pop(gone, None)
            return
        if isinstance(ev, TrafficSnapshot):
            if self._flights:
                ids = {t.object_id for t in ev.targets}
                self._flights = {k: v for k, v in self._flights.items() if k in ids}
            self.traffic = [_traffic_view(t, self._ours.get(t.object_id) or self._flights.get(t.object_id), ev.t,
                                          ours=t.object_id in self._ours) for t in ev.targets]
            self.publish("traffic", self.traffic + self._vehicles)
            return
        if isinstance(ev, PhaseChanged) and ev.phase == "PARKED" and ev.previous == "TAXI_IN" and self.source_kind == "live":
            try:  # arrived: the plan isn't the next flight's, even if the app's closed before the flight is ended
                self.plan_path.unlink(missing_ok=True)
            except OSError:
                pass
        if isinstance(ev, OnlineAtc | RadioTuned | PhaseChanged | AtcOperations) or (
                isinstance(ev, AtcAlert) and ev.kind in ("online", "online_back", "online_gap")):
            self._online(getattr(ev, "error", None))
        if isinstance(ev, TrafficControlStatus):  # LocalTC's traffic, for Settings
            self.traffic_control = {"mode": ev.mode, "source": ev.source, "live": ev.live, "parked": ev.parked,
                                    "native": ev.native, "fsltl": ev.fsltl, "note": ev.note, "recent": list(ev.recent)}
            self.publish("traffic_control", self.traffic_control)
            vehicles = [{"id": f"veh:{name}", "callsign": name, "type": "", "lat": lat, "lon": lon, "alt": 0, "hdg": hdg,
                         "gs": 0, "ground": True, "vehicle": True} for name, lat, lon, hdg in ev.vehicles]
            if vehicles or self._vehicles:
                self._vehicles = vehicles  # on the Live Map with the aircraft (the sim lists aircraft only)
                self.publish("traffic", self.traffic + self._vehicles)
            return
        if isinstance(ev, AtcThinking):
            self.publish("thinking", {"station": ev.station, "mhz": ev.frequency_mhz, "busy": ev.busy})
        if self.cfg.ui.dev_mode and not isinstance(ev, AirportData):
            self.publish("dev", {"t": round(ev.t, 2), "json": encode_event(ev).decode(errors="replace")[:4000]})
        line = radio_line(ev)
        if line is not None and line["kind"] == "cabin" and not self.cfg.cabin.show_log:
            line = None
        if line is not None:
            if CLIPS.enabled and self._has_audio(ev):
                line["audio"] = clip_id(ev)  # its audio, to play again: the app, the phone and the website ask by this
            if line["kind"] == "chatter" and self.cfg.traffic.enabled and line.get("callsign"):
                line["live"] = True  # LocalTC's traffic: a real flight, shown like any transmission (the app, the phone)
            self._radio(line)
        if isinstance(ev, AtcAlert):
            self.companion.on_event(ev)
        if isinstance(ev, AirportData):
            self.airports[ev.airport.icao] = ev.airport
            if self._index is not None:
                self._index[ev.airport.icao] = _index_entry(ev.airport)
            for future in self._airport_waiters.pop(ev.airport.icao, []):
                if not future.done():
                    future.set_result(ev.airport)
            self.publish("airport", {"icao": ev.airport.icao})
        elif isinstance(ev, PttPressed | PttReleased):
            self.publish("ptt", {"down": isinstance(ev, PttPressed)})
        elif isinstance(ev, IntercomPressed | IntercomReleased):
            self.publish("ptt", {"down": isinstance(ev, IntercomPressed), "intercom": ev.to != "cabin", "cabin": ev.to == "cabin"})
        elif isinstance(ev, PhaseChanged | RadioTuned | AtcTransmission):
            if isinstance(ev, AtcTransmission):
                self._last_atc = ev
                self.companion.on_event(ev)
            if isinstance(ev, RadioTuned) and ev.controller is None and not self.cfg.ground.enabled \
                and not self._told_ramp_off and on_ramp(ev.frequency_mhz):
                self._told_ramp_off = True
                self.system("That's the ramp frequency, but the ground crew are off. Turn them on in Settings, Ground crew: "
                            "they start with the next flight.")
            if self.live is not None and self.live.engine is not None:
                self.flight = self.flight_view()
                self.publish("flight", self.flight)
                asyncio.create_task(self.pilot.live(self.companion_view(), force=not isinstance(ev, AtcTransmission)))

    def _has_audio(self, ev: BusEvent) -> bool:
        """Whether a radio log line's audio will be kept: what was spoken aloud (by anyone: ATC, the ATIS, the copilot,
        the cabin crew, the ramp), or said into the microphone."""
        speaking = self.live is not None and self.live.speaker is not None
        if isinstance(ev, AtcTransmission | RadioChatter | CrewSpeech | CabinSpeech | RampSpeech):
            return speaking
        if isinstance(ev, AtisBroadcast):
            return speaking and self.cfg.tts.atis
        if isinstance(ev, Transcript):
            return bool(ev.text) and (ev.source == "voice" or (ev.source == "copilot" and speaking and self.cfg.tts.copilot))
        if isinstance(ev, IntercomHeard):
            return bool(ev.text) and ev.source == "voice"
        return False

    async def api_logo(self, args: dict) -> Raw:
        """An airline's logo, passed through, so the page can clear the white round it (a picture from another site
        can't be read): by its ICAO code (``icao``), pics.avs.io's PNG by the two letters it flies under today, else
        its logo on Wikimedia Commons (a defunct airline's: its two letters are another's now); by ``iata``, pics.avs.io's.
        Kept for the session."""
        import re
        import urllib.parse
        import urllib.request

        from localtc.atc_core.airlines import known
        from localtc.ops.airline_codes import iata_for

        icao = str(args.get("icao", "")).upper()
        iata = str(args.get("iata", "")).upper() if not icao else iata_for(icao) if re.fullmatch(r"[A-Z]{3}", icao) else ""
        airline = known(icao) if re.fullmatch(r"[A-Z]{3}", icao) else None
        commons = airline.logo if airline is not None else ""
        if not re.fullmatch(r"[A-Z0-9]{2}", iata) and not commons:
            raise HttpError(404, "No logo for that airline.")
        key = icao or iata
        cache = self.__dict__.setdefault("_logos", {})
        if key not in cache:
            def fetch(url: str) -> tuple[str, bytes]:
                req = urllib.request.Request(url, headers={"User-Agent": "LocalTC (flight simulator ATC; airline logos)"})
                with urllib.request.urlopen(req, timeout=10) as r:  # noqa: S310 - fixed https hosts
                    return r.headers.get_content_type(), r.read(800_000)

            urls = [f"https://pics.avs.io/200/60/{iata}.png"] if re.fullmatch(r"[A-Z0-9]{2}", iata) else []
            if commons:
                urls.append(f"https://commons.wikimedia.org/wiki/Special:FilePath/{urllib.parse.quote(commons)}?width=240")
            error: Exception | None = None
            for url in urls:
                try:
                    kind, body = await asyncio.to_thread(fetch, url)
                except Exception as exc:  # noqa: BLE001 - the next, or no logo: the badge shows instead
                    error = exc
                    continue
                if kind.startswith("image/"):
                    cache[key] = (kind, body)
                    break
            if key not in cache:
                raise HttpError(404, f"No logo: {error}")
        kind, body = cache[key]
        return Raw(kind, body)

    async def api_clip(self, args: dict) -> Raw:
        """A kept transmission's audio (8 kHz WAV), by its radio line's ``audio`` id."""
        from localtc.ui.companion import clip_when_ready

        wav = await clip_when_ready(str(args.get("id", "")))
        if wav is None:
            raise HttpError(404, "That transmission isn't kept (Settings → Voice → Play buttons).")
        return Raw("audio/wav", wav)

    async def api_clip_play(self, args: dict) -> dict:
        """A kept transmission played again on the radio's own speakers or headset (``[tts] output_device``), not the
        browser's: "playback of previous transmissions isn't using my selected audio device"."""
        from localtc.ui.companion import clip_when_ready

        wav = await clip_when_ready(str(args.get("id", "")))
        if wav is None:
            raise HttpError(404, "That transmission isn't kept (Settings → Voice → Play buttons).")
        audio, rate = _wav_audio(wav)
        await asyncio.to_thread(_play_clip, self.cfg, audio, rate, CLIP_CHANNEL.get(str(args.get("kind", "")), "atc"))
        return {"seconds": round(len(audio) / rate, 2)}

    async def api_clip_stop(self, args: dict) -> dict:
        _stop_clip()
        return {"ok": True}

    def _gate(self) -> str | None:
        engine = self.live.engine if self.live else None
        return engine.gate_given() if engine is not None else None

    def companion_view(self) -> dict:
        """What the companion app shows: the flight's phase, who to talk to, and ATC's last words. No position."""
        f = self.flight or {}
        atc = self._last_atc
        return {
            "active": True, "callsign": f.get("callsign"), "aircraft": f.get("aircraft"),
            "origin": f.get("origin"), "destination": f.get("destination"), "phase": f.get("phase"),
            "phase_label": f.get("phase_label"), "squawk": f.get("squawk"), "altitude_ft": f.get("altitude_ft"),
            "runway": f.get("runway"), "tuned": _station(f.get("tuned")), "next": _station(f.get("expected")),
            "ete": f.get("ete"), "gate": self._gate(), "rules": f.get("rules"),
            "crew": getattr(self.live, "crew", None) is not None,  # the copilot can be talked to (typed to)
            "last_atc": {"station": atc.station, "mhz": atc.frequency_mhz, "text": atc.text} if atc else None,
        }

    def _companion_zones_soon(self) -> None:
        """The Live Map's ATC zones for the phone and the website's Flight Tracker: worked out again after a
        handoff, a taxi clearance or a new runway, and every so often as the flight moves on."""
        f = self.flight
        if not f or self.live is None or not self.cfg.account.companion:
            return
        who = (repr(f.get("tuned")), repr(f.get("expected")), f.get("taxi"), f.get("runway"), self._gate())
        if who == self._zones_who and time.monotonic() - self._zones_at < COMPANION_ZONES_EVERY_S:
            return
        if self._zones_task is not None and not self._zones_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._zones_who, self._zones_at = who, time.monotonic()
        self._zones_task = loop.create_task(self._companion_zones())

    async def _companion_zones(self) -> None:
        try:
            z = await self.api_zones({})
        except Exception:
            log.debug("The companion's ATC zones failed", exc_info=True)
            return
        if self.flight:
            self.companion.set_zones(compact_zones(z))

    def companion_airports(self) -> list[dict]:
        """The flight's airports for the phone's Frequencies and Airports tabs: published data only."""
        engine = self.live.engine if self.live else None
        if engine is None:
            return []
        out = []
        for icao, role in ((engine.state.flight.origin, "departure"), (engine.state.flight.destination, "arrival")):
            geo = engine.geometry(icao) if icao else None
            if geo is None or any(a["icao"] == icao for a in out):
                continue
            detail = airport_detail(geo.airport)
            atis = engine.current_atis(icao)
            out.append({
                "icao": icao, "name": detail["name"], "role": role, "lat": detail["lat"], "lon": detail["lon"],
                "elev_ft": detail["elev_ft"], "atis": atis.letter if atis else None,
                "frequencies": sorted(({k: f[k] for k in ("label", "kind", "mhz", "name")} for f in detail["all_frequencies"]),
                                      key=lambda f: FREQ_ORDER.index(f["kind"]) if f["kind"] in FREQ_ORDER else 99),
                "runways": [{"name": r["name"], "length_ft": r["length_ft"], "heading_mag": r["heading_mag"], "ils": r["ils"]}
                            for r in detail["runways"]],
            })
        return out

    def _phone_say(self, text: str, to: str = "atc") -> None:
        """A call typed on the companion app (on the local network or through the account) or the website's Flight
        Tracker: transmitted on COM1 like one typed here, or ``to`` "crew": said to the copilot on the intercom."""
        if to == "efb":  # the phone's EFB, through the account: a command as JSON (ui/efb_api.py)
            import json as _json

            try:
                cmd = _json.loads(text)
            except ValueError:
                raise RuntimeError("That isn't an EFB command") from None
            if isinstance(cmd, dict):
                asyncio.ensure_future(self._efb_quietly(cmd))
            return
        try:
            live = self._need_live()
        except HttpError as exc:
            raise RuntimeError(str(exc)) from None
        if to == "crew":
            if getattr(live, "crew", None) is None:
                raise RuntimeError("The copilot isn't on (Settings → Copilot → Intercom)")
            live.say_crew(text)
        else:
            live.say(text, radio=2 if to == "com2" else 1)

    async def _efb_quietly(self, cmd: dict) -> None:
        try:
            await self.efb.command(cmd, source="phone")
        except Exception as exc:  # noqa: BLE001 - the EFB push shows the outcome; a refusal is logged
            log.info("The phone's EFB command %s didn't go: %s", cmd.get("action"), exc)

    # --- the page's calls ----------------------------------------------------------------------------------------

    async def api_update(self, args: dict) -> dict:
        return self.updates.view()

    async def api_update_check(self, args: dict) -> dict:
        return await self.updates.check(force=True)

    async def api_update_download(self, args: dict) -> dict:
        return await self.updates.download()

    async def api_update_install(self, args: dict) -> dict:
        try:
            return await self.updates.install_now()
        except RuntimeError as exc:
            raise HttpError(409, str(exc)) from None

    async def api_state(self, args: dict) -> dict:
        return self.state()

    async def api_panel(self, args: dict) -> dict:
        """What the sim's toolbar panel shows (``static/panel.html``, for VR): the radio log's last lines and the radios.
        ``after``: only the lines after this one (``seq`` in the answer: the last line's number; none or anything else:
        all of them). It asked "after=-1e+18" first, the "+" read as a space, and every answer was an error: the panel
        said "LocalTC isn't running" with LocalTC flying."""
        try:
            after = int(float(args.get("after") or -1))
        except (TypeError, ValueError):
            after = -1
        lines = [line for seq, line in list(self._panel_radio) if seq > after]
        own = self.own or {}
        out = {"radio": lines, "seq": self._radio_seq, "com1": own.get("com1"), "com2": own.get("com2"),
               "squawk": own.get("squawk"), "flying": self.live is not None}
        if after < 0:
            out["language"] = self.state().get("language") or "en"  # (the first call: the page's words in it)
        return out

    async def api_window_popout(self, args: dict) -> dict:
        """One of the window's views in a window of its own (``view``: atc, map, efb, ...), to see ATC and the Live Map
        side by side on the taxi without going from tab to tab. ``{"opened": true}`` when the app opened it; in the
        browser, ``{"url": ...}`` for the page to open itself."""
        view = str(args.get("view") or "")
        if view not in POPOUT_VIEWS:
            raise HttpError(400, "No such view.")
        # Where the main window's map is (centre, zoom, IFR or VFR, following): the pop-out opens on the same.
        at = args.get("at") if isinstance(args.get("at"), dict) else {}
        kept = {k: str(at[k]) for k in ("lat", "lon", "z", "mode", "follow") if k in at
                and re.fullmatch(r"-?\d{1,3}(?:\.\d{1,6})?|ifr|vfr", str(at[k]))}
        query = urllib.parse.urlencode({"view": view, **kept})
        path = f"/?{query}"
        if self.window_popout is not None and await asyncio.to_thread(self.window_popout, query, POPOUT_VIEWS[view]):
            return {"opened": True}
        return {"url": path}

    async def api_window_show(self, args: dict) -> dict:
        """LocalTC started again while it's running: this one's window comes up instead (ui/instance.py)."""
        if self.window_show is not None:
            await asyncio.to_thread(self.window_show)
        return {}

    async def api_start(self, args: dict) -> dict:
        await self.start()
        return self.state()

    async def api_stop(self, args: dict) -> dict:
        await self.stop()
        return self.state()

    async def api_plan(self, args: dict) -> dict:
        """A typed-in plan (``manual``), or the SimBrief plan the page fetched (``plan``)."""
        try:
            if isinstance(args.get("plan"), dict):
                plan = msgspec.convert(args["plan"], FlightPlan)
            else:
                plan = manual_plan(callsign=args.get("callsign", ""), origin=args.get("origin", ""),
                                   destination=args.get("destination", ""), cruise=args.get("cruise", ""),
                                   alternate=args.get("alternate", ""), route=args.get("route", ""),
                                   aircraft=args.get("aircraft", ""), rules=args.get("rules", "IFR"))
        except (FlightPlanError, msgspec.ValidationError) as exc:
            raise HttpError(400, str(exc)) from None
        self.plan = plan
        self.companion.set_route(route_view(plan))
        await asyncio.to_thread(save_plan, plan, self.plan_path)
        filed = False
        if args.get("file") and self.live is not None and self._task is not None and not self._task.done():
            # Filed with the flight under way ([ui] require_plan off): ATC has it from now on, nothing restarted.
            self.live.file_plan(plan)
            filed = True
        elif args.get("start"):
            if self._task is not None and not self._task.done():
                await self.stop()
            await self.start()
        self._push_state()
        return {"plan": msgspec.to_builtins(plan), "summary": plan.summary(), "filed": filed}

    async def api_simbrief(self, args: dict) -> dict:
        user = str(args.get("user") or self.cfg.ui.simbrief_user).strip()
        try:
            plan = await asyncio.to_thread(fetch_simbrief, user)
        except FlightPlanError as exc:
            raise HttpError(400, str(exc)) from None
        if user != self.cfg.ui.simbrief_user:
            self.cfg.ui.simbrief_user = user
            await asyncio.to_thread(save_settings, self.cfg, base=load_config(self.config_path, settings=None))
        return {"plan": msgspec.to_builtins(plan), "summary": plan.summary()}

    def _need_live(self) -> LiveSession:
        if self.live is None:
            raise HttpError(409, "start a flight first")
        return self.live

    async def api_say(self, args: dict) -> dict:
        self._need_live().say(str(args.get("text", "")), radio=2 if args.get("radio") in (2, "2") else 1)
        return {}

    async def api_support(self, args: dict) -> dict:
        """Feedback or a support request from Settings, emailed to the maintainer through the server."""
        from localtc.account import AccountError

        message = {k: str(args.get(k, "")).strip() for k in ("kind", "message")}
        message.update(version=__version__, platform=_platform_name(), source="app")
        files = args.get("attachments")  # [{name, data (base64)}], checked by the server
        if isinstance(files, list) and files:
            message["attachments"] = [{"name": str(f.get("name", "")), "data": str(f.get("data", ""))} for f in files[:5] if isinstance(f, dict)]
        try:
            answer = await asyncio.to_thread(self.pilot.account.support, message)
        except AccountError as exc:
            raise HttpError(exc.status if 400 <= exc.status < 500 else 502, str(exc)) from None
        return {"message": answer}

    async def api_crew(self, args: dict) -> dict:
        """Typed to the copilot (the intercom), not transmitted."""
        self._need_live().say_crew(str(args.get("text", "")), "cabin" if args.get("to") == "cabin" else "")
        return {}

    async def api_crew_preview(self, args: dict) -> dict:
        """The copilot's voice on the intercom: a personality's (``personality``, saying its line), or neutral's with
        [crew] voice_sex and voice_pick (or the ones given)."""
        from localtc.crew.personalities import get

        who = get(str(args.get("personality") or self.cfg.crew.personality))
        sex = who.voice_sex(str(args.get("sex") or self.cfg.crew.voice_sex))
        pick = who.voice_pick(int(args.get("pick", self.cfg.crew.voice_pick)))
        from localtc.languages import language

        if (lang := language(self.cfg.crew.language)) is not None and lang.voices:
            # Talking with the pilot in their language: its voice pack's, of that sex.
            seconds = await asyncio.to_thread(_language_preview, self.cfg, lang, "F" if sex.lower().startswith("f") else "M")
            return {"seconds": seconds}
        seconds = await asyncio.to_thread(_crew_preview, self.cfg, sex, pick, who)
        return {"seconds": seconds}

    async def api_cabin_preview(self, args: dict) -> dict:
        """A cabin crew member ([cabin] crew, or ``crew``) saying their line on the address system, the chime first."""
        from localtc.crew.cabin_lines import BY_ID, PEOPLE

        who = BY_ID.get(str(args.get("crew") or self.cfg.cabin.crew)) or PEOPLE[0]
        seconds = await asyncio.to_thread(_cabin_preview, self.cfg, who)
        return {"seconds": seconds}

    async def api_ptt(self, args: dict) -> dict:
        radio = -1 if args.get("cabin") else 0 if args.get("intercom") else 1  # (stt.service: CABIN, INTERCOM)
        if not self._need_live().ptt(bool(args.get("down")), radio):
            raise HttpError(409, "voice input is off (Settings > Push-to-talk)")
        return {}

    async def api_tune(self, args: dict) -> dict:
        mhz = float(args["mhz"])
        if not 118.0 <= mhz <= 137.0:
            raise HttpError(400, f"{mhz} isn't a COM frequency")
        await self._need_live().tune(mhz, int(args.get("radio", 1)))
        return {}

    async def api_select_radio(self, args: dict) -> dict:
        await self._need_live().select_radio(2 if args.get("radio") in (2, "2") else 1)
        return {}

    async def api_copilot(self, args: dict) -> dict:
        """The copilot switch: on works the radio the way Settings says (``ui.copilot``), off gives it back."""
        if "mode" in args:
            if args["mode"] not in ("assist", "full"):
                raise HttpError(400, "mode: assist or full")
            self.cfg.ui.copilot = args["mode"]
            on = self.cfg.copilot.mode != "off"
        else:
            on = bool(args.get("on"))
        mode = self.cfg.ui.copilot if on else "off"
        self.cfg.copilot.mode = mode
        await asyncio.to_thread(save_settings, self.cfg, base=load_config(self.config_path, settings=None))
        if self.live is not None and self.live.copilot_mode != mode:
            self.live.set_copilot(mode)
            self.system("Copilot: " + {"off": "off, you work the radio", "assist": "reads back and changes frequencies",
                                       "full": "works the radio"}[mode])
        self._push_state()
        return self.state()

    async def api_mute(self, args: dict) -> dict:
        self.muted = bool(args.get("muted"))
        if self.live is not None:
            self.live.mute(self.muted)
        self._push_state()
        return {"muted": self.muted}

    async def _traffic_on(self, cfg) -> None:
        """LocalTC's traffic switched on or off in a flight: started now (a live flight), or its aircraft taken out."""
        live = self.live
        if cfg.traffic.enabled and live.traffic is None and live.session.source_kind == "live":
            from localtc.app import start_traffic

            live.traffic = start_traffic(cfg, live.engine, live.source, live.bus)
            self._traffic_task = asyncio.ensure_future(live.traffic.run())
        elif live.traffic is not None:
            await live.traffic.set_on(cfg.traffic.enabled, static_only=static_traffic_only(cfg),
                                      beside_network=bool(flown_network(cfg)))
        if not cfg.traffic.enabled:
            self.traffic_control = {"mode": "off"}
            self.publish("traffic_control", self.traffic_control)

    async def api_settings(self, args: dict) -> dict:
        from localtc.crew.cabin_lines import PEOPLE
        from localtc.crew.personalities import PERSONALITIES

        return {"settings": msgspec.to_builtins(self.cfg), "path": str(settings_path() or ""),
                "catalog": models.catalog(),
                "cabin_crew": [{"id": p.id, "name": p.name, "sex": p.sex, "brief": p.brief, "sample": p.sample}
                               for p in PEOPLE],
                "personalities": [{"id": p.id, "name": p.name, "sex": p.sex, "brief": p.brief, "style": p.style, "sample": p.sample}
                                  for p in PERSONALITIES]}

    async def api_save_settings(self, args: dict) -> dict:
        changes = args.get("settings")
        if not isinstance(changes, dict):
            raise HttpError(400, "send {settings: {section: {name: value}}}")
        from localtc.config import merge

        try:
            cfg = msgspec.convert(merge(msgspec.to_builtins(self.cfg), changes), Config)
        except msgspec.ValidationError as exc:
            raise HttpError(400, f"setting not valid: {exc}") from None
        for key in ("ptt_key", "intercom_key", "cabin_key"):
            value = getattr(cfg.voice, key)
            if value != getattr(self.cfg.voice, key) and value and sys.platform in ("win32", "darwin"):
                try:
                    from localtc.stt.ptt import parse_key

                    parse_key(value)
                except ImportError:
                    pass
                except ValueError as exc:
                    raise HttpError(400, str(exc)) from None
        if cfg.voice.intercom_key and cfg.voice.intercom_key == cfg.voice.ptt_key:
            raise HttpError(400, "The intercom key can't be the push-to-talk key")
        if cfg.voice.cabin_key and cfg.voice.cabin_key in (cfg.voice.ptt_key, cfg.voice.intercom_key):
            raise HttpError(400, "The cabin key can't be the push-to-talk key or the intercom key")
        if cfg.cloud.custom_url.strip() and cfg.cloud.custom_url != self.cfg.cloud.custom_url:
            from localtc.llm.cloud import custom_url_problem

            if problem := custom_url_problem(cfg.cloud.custom_url):
                raise HttpError(400, f"Your service's address: {problem}")
        if cfg.atc.online_integration and not self.cfg.atc.online_integration:
            cfg.atc.online_network = "local"  # turned on: still LocalTC alone until a network is picked on the ATC tab
        path = await asyncio.to_thread(save_settings, cfg, base=load_config(self.config_path, settings=None))
        live_now = self.live is not None
        interpreter = getattr(self.live.engine, "interpreter", None) if self.live is not None else None
        if cfg.llm.mode != self.cfg.llm.mode and cfg.llm.mode != "off" and getattr(interpreter, "backend", None) is not None:
            interpreter.mode = cfg.llm.mode  # the model's already there: the new mode from the next call
        if (phraser := getattr(self.live.engine, "phraser", None) if self.live is not None else None) is not None:
            phraser.beyond_facts = cfg.llm.beyond_facts  # from the next reply
        if (crew := getattr(self.live, "crew", None) if self.live is not None else None) is not None:
            crew.monitor.verbosity = cfg.crew.verbosity  # what the copilot says by itself, from now
            crew.monitor.hands_setting = cfg.crew.hands == "pm"
            crew.monitor.repeat_atc = cfg.crew.repeat_atc
            if cfg.crew.personality != self.cfg.crew.personality:  # who's in the right seat, from their next line
                from localtc.crew.personalities import get

                crew.personality = crew.monitor.personality = get(cfg.crew.personality)
                crew._persona()
                self._copilot_voice(cfg)
            if crew.model is not None:  # the copilot's model: its use and its checks from the next question
                crew.model.mode = "off" if cfg.crew.llm == "off" else cfg.crew.mode
                crew.model.beyond_facts = cfg.crew.beyond_facts
        # (With a network, its aircraft are the traffic: LocalTC's only with [traffic] with_network.)
        if self.live is not None and _traffic_scope(cfg) != _traffic_scope(self.cfg):
            flying = msgspec.convert(msgspec.to_builtins(cfg), Config)
            flying.traffic.enabled = traffic_flown(cfg)
            await self._traffic_on(flying)
        if self.live is not None and traffic_left_out(cfg) and not traffic_left_out(self.cfg):
            self.system(NO_TRAFFIC.format(net=cfg.atc.online_network.upper()), "warn")
        if cfg.atc.taxi_guide and not self.cfg.atc.taxi_guide:
            from localtc import simpkg

            await asyncio.to_thread(simpkg.install)  # (they show from the sim's next start, as the setting says)
        if cfg.ui.sim_panel != self.cfg.ui.sim_panel:
            from localtc import simpkg

            if cfg.ui.sim_panel and await asyncio.to_thread(simpkg.install_panel):
                self.system("The LocalTC button is in the sim's Community folder: restart the sim to see it on its toolbar",
                            "warn")
            elif not cfg.ui.sim_panel and await asyncio.to_thread(simpkg.uninstall_panel):
                self.system("The LocalTC button is out of the sim's Community folder: gone from its toolbar from the "
                            "sim's next start", "warn")
        if (guide := getattr(self.live, "guide", None) if self.live is not None else None) is not None:
            await guide.set_enabled(cfg.atc.taxi_guide)
        if self.live is not None and flown_network(cfg) != flown_network(self.cfg):
            self.live.set_online_network(flown_network(cfg))  # Only LocalTC / VATSIM / IVAO hybrid: at once, in flight
        CLIPS.enabled = cfg.ui.replay_audio
        if not CLIPS.enabled:
            CLIPS.clear()
        discord_changed = cfg.ui.discord != self.cfg.ui.discord
        await self._apply_devices(cfg)
        self.cfg = cfg
        if discord_changed and cfg.account.sync:
            asyncio.create_task(self.pilot.sync())  # the account's admin panel says whether Discord Rich Presence is on
        self.companion.remote_map = cfg.account.companion_remote_map
        self.apply_on_top()
        self._apply_mixer(cfg)
        self._push_state()
        return {"saved": str(path), "restart": live_now and not applied_live(changes)}

    def _copilot_voice(self, cfg: Config) -> None:
        """The copilot's voice for its personality, on the flight's voice from its next line."""
        from localtc.crew.personalities import get
        from localtc.tts.voices import crew_speaker

        speaker = getattr(self.live.speaker, "service", None) if self.live is not None and self.live.speaker else None
        if speaker is None:
            return
        who = get(cfg.crew.personality)
        sex = who.voice_sex(cfg.crew.voice_sex)
        speaker.crew_sex = {"female": "F", "male": "M"}.get(sex, "")
        speaker.crew_pick, speaker.crew_pace = who.voice_pick(cfg.crew.voice_pick), 1 / who.length
        speaker.crew_expressive, speaker.crew_locale = (None if who.neutral else who.expressive), who.locale
        piper = next((p.synth for p in getattr(speaker.voices, "providers", ()) if p.id == "piper"), None)
        if piper is not None:
            speaker.crew_speaker = crew_speaker(sex, speaker.crew_pick, piper.speakers, cfg.tts.voice)
        if hasattr(speaker, "reserve_copilot"):
            speaker.reserve_copilot()  # (the new voice taken now, the old one freed)

    async def _apply_devices(self, cfg: Config) -> None:
        """Another microphone or output picked in flight: used at once (they waited for the flight to be restarted)."""
        live = self.live
        if live is None:
            return
        from localtc.dsp.portaudio import GATE

        if cfg.tts.output_device != self.cfg.tts.output_device and live.voice is not None and not GATE.current():
            # Connected since the flight began: known once the list is read again, which the microphone is closed for.
            try:
                await asyncio.to_thread(live.voice.capture.refresh)
            except Exception as exc:  # noqa: BLE001 - tried again at the next press
                log.warning("Microphone not reopened: %s", exc)
        if cfg.tts.output_device != self.cfg.tts.output_device and live.speaker is not None:
            name = await asyncio.to_thread(live.speaker.player.set_output, cfg.tts.output_device or None)
            self.system(f"Voices now on {name}")
        if cfg.voice.input_device != self.cfg.voice.input_device and live.voice is not None:
            capture = live.voice.capture
            capture.spec = cfg.voice.input_device or None
            try:
                name = await asyncio.to_thread(capture.refresh)
            except Exception as exc:  # noqa: BLE001 - the old microphone's gone too: said, and tried again at the next press
                log.warning("Microphone not reopened: %s", exc)
                self.system(f"The microphone didn't open: {exc}", "warn")
            else:
                self.system(f"Microphone now {name}")

    def _apply_mixer(self, cfg: Config) -> None:
        """The mixer's volumes and the microphone's gain on the flight's voice and microphone, at once."""
        live = self.live
        if live is not None and live.speaker is not None:
            live.speaker.player.mix = cfg.mixer.gains()
            if not self.muted:
                live.speaker.player.volume = cfg.tts.volume
        if live is not None and live.voice is not None:
            live.voice.capture.gain = cfg.mixer.mic_gain

    async def api_mixer(self, args: dict) -> dict:
        """The mixer moved: ``settings`` ({"mixer": {...}, "tts": {"volume": ...}}) heard at once; kept with ``save``
        (a slider let go), only heard while it's dragged."""
        changes = args.get("settings")
        if not isinstance(changes, dict) or set(changes) - {"mixer", "tts"} or set(changes.get("tts") or {}) - {"volume"}:
            raise HttpError(400, "send {settings: {mixer: {...}, tts: {volume}}}")
        if args.get("save"):
            return await self.api_save_settings({"settings": changes})
        from localtc.config import merge

        try:
            cfg = msgspec.convert(merge(msgspec.to_builtins(self.cfg), changes), Config)
        except msgspec.ValidationError as exc:
            raise HttpError(400, f"setting not valid: {exc}") from None
        self._apply_mixer(cfg)
        return {}

    async def api_mic_test(self, args: dict) -> dict:
        """A few seconds of the microphone, played back as ATC hears you (through the radio), and how loud it was:
        "silent", "quiet", "good" or "loud"."""
        seconds = min(8.0, max(1.0, float(args.get("seconds") or 4.0)))
        if self.live is not None and self.live.voice is not None and self.live.voice.service._held is not None:
            raise HttpError(409, "you're transmitting: try again when the key is up")
        return await asyncio.to_thread(_mic_test, self.cfg, seconds)

    async def api_cloud(self, args: dict) -> dict:
        """The cloud services: which there are, which have a key (never the key itself), and how each is doing in
        this flight."""
        from localtc.app import cloud_keys
        from localtc.llm.chatgpt_plan import subscription_provider
        from localtc.llm.cloud import CUSTOM, CUSTOM_NAME, PROVIDERS, custom_provider

        keys = await asyncio.to_thread(lambda: cloud_keys().all())
        c = self.cfg.cloud
        chatgpt_provider = subscription_provider(c.chatgpt_model)
        own = custom_provider(c.custom_url, c.custom_models, c.custom_name)
        backend = getattr(getattr(self.live.engine, "phraser", None) or getattr(self.live.engine, "interpreter", None),
                          "backend", None) if self.live is not None else None
        live = backend.status() if getattr(backend, "rich", False) else []
        return {"providers": [{"id": chatgpt_provider.id, "name": chatgpt_provider.name, "subscription": True,
                               "models": list(chatgpt_provider.models)}]
                + [{"id": p.id, "name": p.name, "key": p.key, "has_key": p.id in keys, "signup": p.signup,
                               "note": p.note, "models": list(self.cfg.cloud.models.get(p.id) or p.models)} for p in PROVIDERS]
                + [{"id": CUSTOM, "name": c.custom_name.strip() or CUSTOM_NAME, "key": "optional", "has_key": CUSTOM in keys,
                    "signup": "", "note": "", "models": list(c.custom_models), "custom": True, "url": c.custom_url,
                    "label": c.custom_name, "set_up": own is not None}],
                "live": live, "via": getattr(backend, "last_via", "") if live else "",
                "chatgpt": await self.api_chatgpt_status({})}

    async def api_chatgpt_status(self, args: dict) -> dict:
        from localtc.llm.chatgpt_plan import connection_status

        if self._chatgpt_disconnecting:
            state = "disconnecting"
        elif self._chatgpt_signin is not None and not self._chatgpt_signin.done():
            state = "cancelling" if self._chatgpt_cancel.is_set() else "signing-in"
        else:
            state = await asyncio.to_thread(connection_status)
        return {"state": state, "detail": self._chatgpt_detail}

    async def _sign_in_chatgpt(self, cancel: threading.Event) -> None:
        from localtc.llm.chatgpt_plan import sign_in, sign_in_problem

        try:
            await asyncio.to_thread(sign_in, cancel)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            if not cancel.is_set():
                self._chatgpt_detail = sign_in_problem(exc)
        finally:
            if cancel.is_set():
                self._chatgpt_detail = "ChatGPT sign-in cancelled."

    async def api_chatgpt_action(self, args: dict) -> dict:
        from localtc.llm.chatgpt_plan import sign_in_problem, sign_out, supported

        if not supported():
            raise HttpError(400, "ChatGPT subscription is available on Windows.")
        action = args.get("action")
        signing_in = self._chatgpt_signin is not None and not self._chatgpt_signin.done()
        if action == "cancel":
            if signing_in:
                self._chatgpt_cancel.set()
        elif action in ("sign-in", "disconnect"):
            if signing_in or self._chatgpt_disconnecting:
                raise HttpError(409, "A ChatGPT account action is still running.")
            self._chatgpt_detail = ""
            if action == "sign-in":
                self._chatgpt_cancel = threading.Event()
                self._chatgpt_signin = asyncio.create_task(self._sign_in_chatgpt(self._chatgpt_cancel))
            else:
                self._chatgpt_disconnecting = True
                try:
                    if not await asyncio.to_thread(sign_out):
                        self._chatgpt_detail = "Removed from LocalTC. Revoke access in ChatGPT settings."
                except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
                    self._chatgpt_detail = sign_in_problem(exc)
                finally:
                    self._chatgpt_disconnecting = False
        else:
            raise HttpError(400, "Choose a valid ChatGPT account action.")
        return await self.api_chatgpt_status({})

    async def api_cloud_key(self, args: dict) -> dict:
        from localtc.app import cloud_keys
        from localtc.llm.cloud import BY_ID, CUSTOM

        provider = str(args.get("provider") or "")
        if provider not in BY_ID and provider != CUSTOM:
            raise HttpError(400, f"unknown service {provider!r}")
        await asyncio.to_thread(cloud_keys().set, provider, str(args.get("key") or ""))
        return await self.api_cloud({})

    async def api_chatgpt_test(self, args: dict) -> dict:
        from localtc.llm.chatgpt_plan import ChatGPTBackend, Session, sign_in_problem
        from localtc.llm.cloud import TestResult, check

        config = self.cfg.cloud

        def test_chatgpt():
            try:
                session = Session()
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
                return [TestResult("ChatGPT subscription", False, detail=sign_in_problem(exc))]
            atc, crew = config.chatgpt_atc_effort, config.chatgpt_crew_effort
            profiles = [("ATC and crew", atc)] if atc == crew else [("ATC", atc), ("Crew", crew)]
            results = []
            for label, effort in profiles:
                backend = ChatGPTBackend(session, effort, model=config.chatgpt_model)
                result, = check(backend.routes, timeout_s=15.0, backend=backend)
                results.append(TestResult(f"{label} · {result.route}", result.ok, result.ms, result.detail))
            return results

        results = await asyncio.to_thread(test_chatgpt)
        return {"results": [r.__dict__ for r in results]}

    async def api_chatgpt_models(self, args: dict) -> dict:
        from localtc.llm.chatgpt_plan import Session, available_models, sign_in_problem

        def list_models():
            return available_models(Session())

        try:
            return {"models": await asyncio.to_thread(list_models)}
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            raise HttpError(400, sign_in_problem(exc)) from None

    async def api_cloud_test(self, args: dict) -> dict:
        """Each service asked once, now: which answer, how fast, and why not."""
        from localtc.app import cloud_routes
        from localtc.llm.cloud import check, discover

        wanted = args.get("provider")
        found = [r for r in await asyncio.to_thread(cloud_routes, self.cfg) if not wanted or r.provider.id == wanted]
        found = await asyncio.to_thread(discover, found)
        if not wanted:
            found = list({r.provider.id: r for r in reversed(found)}.values())[::-1]  # each service's first model
        results = await asyncio.to_thread(check, found, timeout_s=15.0)  # one service: every model it has
        return {"results": [r.__dict__ for r in results]}

    async def api_tts(self, args: dict) -> dict:
        """The voices: the provider chosen and its fallback, whether each can speak and why not, how each has done this
        flight (latency, real-time factor, failures), Kokoro's download, and the voice pack of the copilot's
        language."""
        from localtc.app import voice_chain
        from localtc.languages import language
        from localtc.tts import kokoro
        from localtc.tts.voices import installed

        t = self.cfg.tts
        service = getattr(getattr(self.live, "speaker", None), "service", None) if self.live is not None else None
        chain = getattr(service, "voices", None)
        live = chain is not None
        if chain is None:  # no flight: what the next one would have (Piper counted as there)
            chain = await asyncio.to_thread(voice_chain, self.cfg, _PiperStandIn())
        voices_dir = Path(t.voices_dir) if t.voices_dir else None
        from localtc.tts.voices import default_voices_dir

        lang = language(self.cfg.crew.language)
        pack = None
        if lang is not None and lang.voices:
            pack = {"code": lang.code, "native": lang.native, "english": lang.english,
                    "installed": all(installed(v, voices_dir) for v in lang.voices),
                    "size_mb": lang.size_mb, "count": len(lang.voices),
                    "voices": [{"sex": sex, "name": lang.voice_for(sex)[0].split("-")[1].capitalize()}
                               for sex in ("F", "M")
                               if sex == "F" or lang.voice_for("M") != lang.voice_for("F")],  # (one voice for both: once)
                    "kokoro": lang.kokoro}  # the voice library speaks it: the pack is only its stand-in
        from localtc.tts.accents import ACCENTS
        library = {"package": kokoro.available(), "installed": kokoro.installed(voices_dir or default_voices_dir(),
                                                                                t.kokoro_model),
                   "model": t.kokoro_model,
                   "size_mb": round((kokoro.FILES[kokoro.MODELS[t.kokoro_model]][0]
                                     + kokoro.FILES[kokoro.VOICES_FILE][0]) / 2**20),
                   "accents": [{"id": a.id, "name": a.name} for a in sorted(ACCENTS.values(), key=lambda a: a.name)],
                   "here": _accent_here(self)}
        return {"provider": t.provider, "live": live, "providers": chain.status() if chain else [],
                "text_only": getattr(chain, "text_only", 0), "language": pack, "library": library,
                "kokoro": library,
                "jobs": {k: v for k, v in self.jobs.items() if k in ("kokoro", "voice_lang")}}

    async def api_models(self, args: dict) -> dict:
        hw = await asyncio.to_thread(models.detect_hardware)
        status = await asyncio.to_thread(models.status, self.cfg)
        ollama = await asyncio.to_thread(_ollama_models, self.cfg)
        parts = await asyncio.to_thread(components.status, gpu=hw.gpu)
        return {"hardware": hw.to_dict(), "recommended": models.recommend(hw).id, "catalog": models.catalog(),
                "status": [s.__dict__ for s in status], "ollama": ollama, "jobs": self.jobs,
                "whisper_model": models.whisper_model(self.cfg), "components": components.to_dicts(parts)}

    async def api_profile(self, args: dict) -> dict:
        try:
            chosen = models.profile(str(args.get("profile")))
        except ValueError as exc:
            raise HttpError(400, str(exc)) from None
        models.apply_profile(self.cfg, chosen)
        await asyncio.to_thread(save_settings, self.cfg, base=load_config(self.config_path, settings=None))
        self._push_state()
        return {"llm": chosen.llm, "whisper": chosen.whisper, "voice": chosen.voice}

    async def api_install(self, args: dict) -> dict:
        kinds = args.get("kinds") or [args.get("kind")]
        for kind in kinds:
            if kind not in ("llm", "whisper", "voice", "voice_lang", "kokoro", *COMPONENTS):
                raise HttpError(400, f"unknown model kind {kind!r}")
            if self.jobs.get(kind, {}).get("state") == "running":
                continue
            self.jobs[kind] = {"state": "running", "message": "Starting ...", "fraction": None}
            asyncio.create_task(self._install(kind))
        self.publish("jobs", self.jobs)
        return {"jobs": self.jobs}

    async def _install(self, kind: str) -> None:
        loop = asyncio.get_running_loop()
        last = [0.0]

        def progress(message: str, fraction: float | None) -> None:
            now = time.monotonic()
            if now - last[0] < 0.3 and fraction not in (None, 1.0):
                return
            last[0] = now
            loop.call_soon_threadsafe(self._job, kind, "running", message, fraction)

        try:
            if kind in COMPONENTS:
                ok = await asyncio.to_thread(components.install, kind, progress)
            else:
                ok = await asyncio.to_thread(models.install, self.cfg, kind, progress)
            self._job(kind, "done" if ok else "failed", self.jobs[kind]["message"] if not ok else "Ready", 1.0 if ok else None)
        except Exception as exc:
            log.warning("Download of %s failed: %s", kind, exc)
            self._job(kind, "failed", f"{type(exc).__name__}: {exc}", None)

    def _job(self, kind: str, state: str, message: str, fraction: float | None) -> None:
        self.jobs[kind] = {"state": state, "message": message, "fraction": fraction}
        self.publish("jobs", self.jobs)

    async def api_devices(self, args: dict) -> dict:
        return await asyncio.to_thread(_devices)

    async def api_joystick(self, args: dict) -> dict:
        from localtc.stt.joystick import devices

        return {"devices": [{"index": d.index, "name": d.name, "buttons": d.buttons}
                            for d in await asyncio.to_thread(devices)]}

    async def api_joystick_detect(self, args: dict) -> dict:
        """The next joystick button pressed (read as the flight reads it), as MSFS names it; null after 15 s."""
        from localtc.stt.joystick import detect, devices, parse_button

        name = await asyncio.to_thread(detect, 15.0)
        if name is None:
            return {"button": None}
        device, button = parse_button(name)
        found = {d.index: d.name for d in await asyncio.to_thread(devices)}
        return {"button": name, "device": found.get(device, f"controller {device}"), "number": button}

    async def api_permissions(self, args: dict) -> dict:
        """macOS: whether LocalTC may hear keys and use the microphone; {} elsewhere."""
        from localtc.stt import permissions

        return await asyncio.to_thread(permissions.status)

    async def api_permissions_open(self, args: dict) -> dict:
        """System Settings at the list to allow LocalTC in (``which``: keys, microphone), having asked if macOS hasn't."""
        from localtc.stt import permissions

        which = str(args.get("which") or "")
        if which == "keys":
            await asyncio.to_thread(permissions.ask_keys)
        if which == "microphone":
            await asyncio.to_thread(permissions.ask_microphone)
        return {"opened": await asyncio.to_thread(permissions.open_settings, which)}

    async def api_preview(self, args: dict) -> dict:
        """A voice heard: Piper's (``voice``, as ATC on the radio), the voice library's (``accent``: a controller of
        that accent's region; none: the region of this flight, else British), or one of the copilot's language's (``language`` and ``sex``, on the intercom, saying its line in that language)."""
        if args.get("language"):
            from localtc.languages import language

            lang = language(str(args["language"]))
            if lang is None or not lang.voices:
                raise HttpError(400, f"no voices for {args['language']!r}")
            seconds = await asyncio.to_thread(_language_preview, self.cfg, lang, str(args.get("sex") or "F"))
            return {"seconds": seconds}
        if args.get("provider") in ("kokoro", "library") or args.get("accent"):
            try:
                seconds = await asyncio.to_thread(_library_preview, self.cfg, str(args.get("accent") or ""))
            except Exception as exc:  # noqa: BLE001 - not downloaded, or its package missing: said as it is
                raise HttpError(409, str(getattr(exc, "detail", "") or exc)) from None
            return {"seconds": seconds}
        voice = str(args.get("voice") or self.cfg.tts.voice)
        station = str(args.get("station") or "Seattle Center")
        text = str(args.get("text") or "Skyhawk one seven two lima tango, climb and maintain one zero thousand, "
                                        "contact Seattle Approach one two zero point one.")
        seconds = await asyncio.to_thread(_preview, self.cfg, voice, station, text)
        return {"seconds": seconds}

    async def api_airport(self, args: dict) -> dict:
        icao = str(args.get("icao", "")).strip().upper()
        if not icao:
            raise HttpError(400, "which airport?")
        airport = self.airports.get(icao) or await asyncio.to_thread(self.cache.get, icao)
        if airport is None and self.live is not None and self.live.session.source_kind == "live":
            future = asyncio.get_running_loop().create_future()
            self._airport_waiters.setdefault(icao, []).append(future)
            await self.live.request_airport(icao)
            try:
                airport = await asyncio.wait_for(future, timeout=20)
            except TimeoutError:
                airport = None
        if airport is None:
            hint = "" if self.live else " Start a flight to look it up in the sim."
            raise HttpError(404, f"No data for {icao} yet.{hint}")
        return airport_detail(airport)

    async def api_layout(self, args: dict) -> dict:
        """An airport's ground for the Live Map close in (ui/airport_layout.py): runways, taxiways and their names,
        hold-short lines, and the gates by ATC's names (the flight's: which are taken and which is yours)."""
        from localtc.ui.airport_layout import layout

        icao = str(args.get("icao", "")).strip().upper()
        engine = self.live.engine if self.live is not None else None
        geo = engine.geometry(icao) if engine is not None and icao else None
        airport = geo.airport if geo is not None else (self.airports.get(icao) or await asyncio.to_thread(self.cache.get, icao))
        if airport is None:
            raise HttpError(404, f"No data for {icao} yet.")
        use, closed, closed_runways, letter = None, None, frozenset(), ""
        if geo is not None:
            from localtc.ui.airport_layout import runway_use

            info = engine.current_atis(icao)
            letter = info.letter if info is not None else ""
            if info is not None and info.operations is not None:  # the runways in use, the closed runways and taxiways
                use = runway_use(info.operations.landing, info.operations.departing)
                closed = engine.closed_taxiways(icao)
                closed_runways = frozenset(info.operations.closed_runways)
        gate_map = None
        if geo is not None and hasattr(engine, "gate_map"):
            try:
                gate_map = engine.gate_map(icao)
            except Exception:  # noqa: BLE001 - the gates by the scenery's names instead
                log.debug("No gate map for %s", icao, exc_info=True)
        real = None
        if engine is not None and hasattr(engine, "_real_gates"):
            try:
                real = engine._real_gates(icao)  # OpenStreetMap's taxiways, for the bends the scenery leaves out
            except Exception:  # noqa: BLE001 - drawn without them
                log.debug("No real taxiways for %s", icao, exc_info=True)
        drawn = await asyncio.to_thread(layout, airport, gate_map, use=use, closed=closed, closed_runways=closed_runways,
                                        real_taxiways=real.taxiways if real is not None else ())
        return {**drawn, "atis": letter}  # (the letter its runways in use are from: drawn again when it changes)

    async def api_zones(self, args: dict) -> dict:
        """The Live Map's ATC layer: who works which airspace, and who the flight is talking to."""
        from localtc.ui.zones import zones

        try:
            bounds = tuple(float(args[k]) for k in ("south", "west", "north", "east"))
        except (KeyError, TypeError, ValueError):
            bounds = None
        engine = self.live.engine if self.live else None

        def airport(icao: str):
            if engine is not None and (geo := engine.geometry(icao)) is not None:
                return geo.airport
            return self.airports.get(icao) or self.cache.get(icao)

        known = list((await self._airport_index()).values())
        return await asyncio.to_thread(zones, engine, self.plan, airport, bounds, known)

    async def _airport_index(self) -> dict[str, dict]:
        async with self._index_lock:  # (read once: two asking at the start each read every airport's file, 5,000 of them)
            if self._index is None:
                index = await asyncio.to_thread(_build_index, self.cache)
                for airport in self.airports.values():
                    index[airport.icao] = _index_entry(airport)
                self._index = index
        return self._index

    async def api_airports_around(self, args: dict) -> dict:
        """The Live Map's airports: the world's airline airports in the map's view (airports/world.py)."""
        from localtc.airports.world import within

        try:
            bounds = tuple(float(args[k]) for k in ("south", "west", "north", "east"))
        except (KeyError, TypeError, ValueError):
            raise HttpError(400, "south, west, north and east") from None
        found = await asyncio.to_thread(within, *bounds)
        return {"airports": [{"icao": a.icao, "iata": a.iata, "large": a.large, "lat": a.lat, "lon": a.lon,
                              "name": a.name, "city": a.city} for a in found]}

    async def api_search(self, args: dict) -> dict:
        query = str(args.get("q", "")).strip().upper()
        await self._airport_index()
        wanted = args.get("kinds")
        if isinstance(wanted, str):
            wanted = [wanted]  # one filter chosen: the query carries it as a single value
        kinds = {k for k in wanted if k in AIRPORT_KINDS} if isinstance(wanted, list) else set(AIRPORT_KINDS)
        kinds = kinds or set(AIRPORT_KINDS)
        pool = [a for a in self._index.values() if a["kind"] in kinds]
        if not query:
            hits = pool[:50]
        else:
            hits = [a for a in pool if a["icao"].startswith(query)]
            hits += [a for a in pool if query in a["name"].upper() and a not in hits]
        counts = {kind: sum(1 for a in self._index.values() if a["kind"] == kind) for kind in AIRPORT_KINDS}
        return {"airports": hits[:50], "known": len(self._index), "matching": len(pool), "counts": counts}

    async def api_note(self, args: dict) -> dict:
        text = str(args.get("text", "")).strip() or "(marked)"
        self._need_live().note(text)  # recorded, and shown when it comes back on the bus
        return {}

    async def api_sessions(self, args: dict) -> dict:
        return {"sessions": await asyncio.to_thread(_recent_sessions, Path(self.cfg.recorder.dir))}

    async def api_export(self, args: dict) -> dict:
        """A zip of a recording, the logs, the settings and the flight plan: everything needed to debug a flight."""
        chosen = args.get("session")
        session_dir = Path(chosen) if chosen else (self.live.recording if self.live and self.live.recording
                                                     else self._last_recording)
        if session_dir is None:
            recent = await asyncio.to_thread(_recent_sessions, Path(self.cfg.recorder.dir))
            session_dir = Path(recent[0]["path"]) if recent else None
        if session_dir is None or not session_dir.is_dir():
            raise HttpError(404, "no recorded flight yet: turn on dev mode and fly one")
        path = await asyncio.to_thread(export_report, session_dir, self.plan_path, flying=self.live is not None)
        _reveal(path)
        return {"path": str(path), "size_mb": round(path.stat().st_size / 2**20, 1)}

    async def api_open(self, args: dict) -> dict:
        """Open a folder the page mentions (logs, recordings) in Explorer/Finder."""
        what = args.get("what")
        if what == "url":
            import webbrowser

            url = str(args.get("url", ""))
            if not url.startswith("https://"):
                raise HttpError(400, "only https links")
            await asyncio.to_thread(webbrowser.open, url)
            return {"url": url}
        target = {"logs": log_dir(), "recordings": Path(self.cfg.recorder.dir).resolve(), "data": data_dir()}.get(what)
        if target is None:
            raise HttpError(400, "logs, recordings or data")
        target.mkdir(parents=True, exist_ok=True)
        _reveal(target)
        return {"path": str(target)}


# --- views ----------------------------------------------------------------------------------------------------


NO_TRAFFIC = ("LocalTC's traffic is off for this flight: with {net} hybrid the network's aircraft are the traffic. "
              "For parked aircraft at the gates, or all of LocalTC's: Settings > Traffic > \"With VATSIM or IVAO\".")


def traffic_flown(cfg: Config) -> bool:
    """LocalTC's traffic is in the sim: on, and not left out for a network's."""
    return cfg.traffic.enabled and (cfg.traffic.with_network != "off" or not flown_network(cfg))


def _traffic_scope(cfg: Config) -> tuple[bool, ...]:
    """What of LocalTC's traffic is flown, to tell when a setting changes it in flight; empty: none of it."""
    return (static_traffic_only(cfg), bool(flown_network(cfg))) if traffic_flown(cfg) else ()


def traffic_left_out(cfg: Config) -> bool:
    """On in Settings, but left out for the network's aircraft: the pilot is told ("no injected traffic")."""
    return cfg.traffic.enabled and not traffic_flown(cfg)


def airline_iata(callsign: str | None) -> str | None:
    """The airline's IATA code from an ICAO callsign ("FFT38" -> "F9"), for its logo; None for anything else (a defunct
    airline's two letters are another's now)."""
    from localtc.ops.airline_codes import iata_for

    cs = (callsign or "").upper()
    if len(cs) < 4 or not cs[:3].isalpha() or not cs[3].isdigit():
        return None
    return iata_for(cs[:3]) or None


def own_view(ev: OwnshipState) -> dict:
    return {"t": round(ev.t, 1), "lat": ev.lat, "lon": ev.lon, "alt": round(ev.alt_indicated_ft), "agl": round(ev.alt_agl_ft),
            "hdg": round(ev.hdg_true), "hdg_mag": round(ev.hdg_mag), "gs": round(ev.gs_kt), "vs": round(ev.vs_fpm),
            "ground": ev.on_ground, "com1": ev.com1_mhz, "com2": ev.com2_mhz, "squawk": ev.squawk,
            "xpdr": str(ev.xpdr_mode), "tx": ev.tx_radio, "zulu": ev.zulu_s}


def airport_summary(airport, engine=None) -> dict:
    """The ATC tab's airport box: name and the frequencies, in the order a flight uses them. The ramp's is at every airport."""
    freqs: dict[str, list[float]] = {}
    for f in airport.frequencies:
        freqs.setdefault(f.kind, [])
        if f.mhz not in freqs[f.kind]:
            freqs[f.kind].append(f.mhz)
    freqs["ramp"] = [RAMP_MHZ]
    if engine is not None:
        # The one ATC works on first (Dubai's approach is 120.25, the sim's list starts with Minhad's 122.5, and its
        # tower 119.05 after Air North's 118.75: "all the freqs are different on the listed ones").
        for kind, mhzs in freqs.items():
            try:
                used = engine.facility(kind)
            except Exception:  # noqa: BLE001 - a kind ATC doesn't work (unicom): the list's order
                used = None
            if used is not None and used.airport == airport.icao and (m := next((x for x in mhzs if abs(x - used.mhz) < 0.003), None)):
                mhzs.remove(m)
                mhzs.insert(0, m)
    rows = [{"label": freq_label(kind), "kind": kind, "mhz": mhzs[0], "others": mhzs[1:]}
            for kind, mhzs in sorted(freqs.items(), key=lambda kv: FREQ_ORDER.index(kv[0]) if kv[0] in FREQ_ORDER else 99)]
    if engine is not None:
        # The departure frequency ATC gives in the clearance, where the sim lists it as approach's (San Francisco's
        # NORCAL 120.35): DEP, as the clearance said, not APP.
        departure = engine.facility("departure")
        if departure is not None and departure.airport == airport.icao and not any(r["kind"] == "departure" for r in rows):
            for row in rows:
                if row["kind"] == "approach" and departure.mhz in [row["mhz"], *row["others"]]:
                    rest = [m for m in [row["mhz"], *row["others"]] if m != departure.mhz]
                    if rest:
                        row["mhz"], row["others"] = rest[0], rest[1:]
                    else:
                        rows.remove(row)
                    break
            at = next((i for i, r in enumerate(rows) if r["kind"] in ("approach", "center")), len(rows))
            rows.insert(at, {"label": "DEP", "kind": "departure", "mhz": departure.mhz, "others": []})
        center = engine.facility("center")
        if center is not None and not any(r["kind"] == "center" for r in rows):
            rows.append({"label": "CTR", "kind": "center", "mhz": center.mhz, "others": []})
    return {"icao": airport.icao, "name": _title(airport.name), "frequencies": rows}


def airport_detail(airport) -> dict:
    from localtc.atc_core.airport import published
    from localtc.sim_api.airport import FEET_PER_METER

    runways = []
    for rw in airport.runways:
        heading = rw.heading_true - airport.magvar
        runways.append({"name": rw.name,
                        "approaches": {end.ident: list(published(airport, end.ident)) for end in (rw.primary, rw.secondary)
                                       if end.ident},
                        "length_ft": round(rw.length_m * FEET_PER_METER),
                        "width_ft": round(rw.width_m * FEET_PER_METER), "heading_mag": round(heading % 360),
                        "ils": [e.ident + (f" ({e.ils_ident})" if e.ils_ident else "") for e in (rw.primary, rw.secondary)
                                if e.ils_ident],
                        "lat": rw.lat, "lon": rw.lon, "heading_true": rw.heading_true, "length_m": rw.length_m})
    return {
        **airport_summary(airport), "lat": airport.lat, "lon": airport.lon, "elev_ft": round(airport.elev_ft),
        "magvar": airport.magvar, "runways": runways, "parking": len(airport.parking),
        "taxiways": sorted({p.name for p in airport.taxi_paths if p.kind == "taxi" and p.name}),
        "all_frequencies": [{"kind": f.kind, "label": freq_label(f.kind), "mhz": f.mhz,
                             "name": f.name} for f in airport.frequencies]
        + [{"kind": "ramp", "label": freq_label("ramp"), "mhz": RAMP_MHZ, "name": "Ground crew"}],
    }


def _platform_name() -> str:
    import platform

    return f"{platform.system()} {platform.release()}".strip()


def _title(name: str) -> str:
    return name if not name.isupper() else " ".join(w.capitalize() for w in name.split())


def _traffic_view(t, flight, now: float, *, ours: bool = False) -> dict:
    """One aircraft for the Live Map: where it is, and what the sim's own AI says of it (its type, where it's flying
    from and to, what it's doing, its runway and stand, its squawk) for the card shown when it's pointed at; for one
    of LocalTC's own (``ours``), the same as LocalTC flies it. Whose it is, and the model it's drawn with (an FSLTL
    model's title says so: "is it using my FSLTL models?")."""
    from localtc.atc_core import sim_flights

    view = {"id": t.object_id, "callsign": t.atc_id or f"{t.airline} {t.flight_number}".strip(),
            "type": sim_flights.aircraft_type(t.atc_model, flight.title if flight is not None else "") or _model(t.atc_model),
            "lat": t.lat, "lon": t.lon, "alt": round(t.alt_ft), "hdg": round(t.hdg_true), "gs": round(t.gs_kt),
            "ground": t.on_ground}
    if t.airline.strip():
        view["airline"] = t.airline.strip()
    if ours or flight is not None:
        view["source"] = "localtc" if ours else "msfs"
    if flight is not None and flight.title:
        view["model"] = flight.title + (f" ({flight.livery})" if flight.livery and flight.livery not in flight.title else "")
    if flight is not None:
        view.update({k: v for k, v in (
            ("from", flight.origin), ("to", flight.destination), ("doing", sim_flights.stage(flight)),
            ("runway", flight.runway), ("stand", sim_flights.stand(flight)), ("squawk", flight.squawk or ""),
            ("heavy", flight.heavy or "")) if v})
        if flight.departs_t is not None and flight.departs_t > now:
            view["departs_min"] = max(1, round((flight.departs_t - now) / 60))
    return view


def _model(atc_model: str) -> str:
    """ "ATCCOM.AC_MODEL B738.0.text" -> "B738"."""
    import re

    match = re.search(r"AC_MODEL[ _]([A-Z0-9]+)", atc_model or "")
    return match.group(1) if match else ""


# What a cached airport is, for the lookup's filters. The sim's data carries no such label, so it is
# read off the field itself: how long its longest runway is and whether anyone works a frequency there.
AIRPORT_KINDS = ("international", "airport", "heliport")
INTERNATIONAL_RUNWAY_M = 2000.0
ATC_FREQUENCIES = ("tower", "approach", "departure", "center")


def _airport_kind(longest_m: float, has_atc: bool, name: str) -> str:
    if not longest_m:
        return "heliport"  # helipads, hospital pads and the like: somewhere to land, but no runway
    if "INTERNATIONAL" in name.upper() or "INTL" in name.upper():
        return "international"
    return "international" if longest_m >= INTERNATIONAL_RUNWAY_M and has_atc else "airport"


def _entry(icao: str, name: str, lat: float, lon: float, runways, frequencies, elev_ft: float = 0.0) -> dict:
    longest = max((float(r["length_m"] if isinstance(r, dict) else r.length_m) for r in runways), default=0.0)
    kinds = {f["kind"] if isinstance(f, dict) else f.kind for f in frequencies}
    return {"icao": icao, "name": _title(name), "lat": lat, "lon": lon,
            "kind": _airport_kind(longest, bool(kinds & set(ATC_FREQUENCIES)), name),
            "runway_m": round(longest), "elev_ft": round(float(elev_ft or 0)),
            "tower": "tower" in kinds, "approach": bool(kinds & {"approach", "departure"})}


def _index_entry(airport) -> dict:
    return _entry(airport.icao, airport.name, airport.lat, airport.lon, airport.runways, airport.frequencies,
                  getattr(airport, "elev_ft", 0.0))


def _build_index(cache: AirportCache) -> dict[str, dict]:
    import json

    index = {}
    if not cache.directory.is_dir():
        return index
    for path in sorted(cache.directory.glob("*.json")):
        try:  # only the header fields: the files carry whole taxiway graphs
            data = json.loads(path.read_bytes())
            index[data["icao"]] = _entry(data["icao"], data.get("name", ""), data["lat"], data["lon"],
                                         data.get("runways", ()), data.get("frequencies", ()), data.get("elev_ft", 0))
        except (OSError, ValueError, KeyError):
            continue
    return index


def _ollama_models(cfg) -> dict:
    from localtc.app import ollama_backend

    backend = ollama_backend(cfg.llm)
    status = backend.status(timeout_s=1.5)
    where = backend.placement(timeout_s=1.5) if status.reachable else None
    return {"running": status.reachable, "installed": list(status.models), "version": status.version,
            "error": status.error, "loaded": f"Now loaded: {where.describe()}." if where else ""}


# What a flight takes up as it's changed: the rest waits for the flight to be restarted ("Restart flight to apply" showed
# after every change, a volume or the microphone too, and the restart never got past Whisper).
# Downloaded by themselves at the start when this PC's choices need them (the language model isn't: it's gigabytes,
# and comes with Ollama, which the pilot installs from Settings or the setup).
AUTO_KINDS = ("whisper", "voice", "kokoro", "voice_lang")
LIVE_SETTINGS = {"mixer": None, "ui": None, "account": None, "tts": {"volume", "output_device"},
                 "voice": {"input_device"}, "crew": {"verbosity", "hands", "repeat_atc", "personality", "beyond_facts"},
                 "llm": {"beyond_facts"}, "traffic": {"enabled"},
                 "atc": {"taxi_guide", "online_integration", "online_network"}}


def applied_live(changes: dict) -> bool:
    """Every setting in ``changes`` ({section: {name: value}}) is taken up by the flight as it is."""
    for section, names in changes.items():
        if section not in LIVE_SETTINGS:
            return False
        live = LIVE_SETTINGS[section]
        if live is not None and (not isinstance(names, dict) or set(names) - live):
            return False
    return True


MME_NAME = 31  # the most letters of a device's name in Windows's oldest list


def once_each(devices: list[tuple[int, str, int]], listed, hostapi: int) -> list[tuple[int, str, str]]:
    """(index, name, label) of each device once: Windows lists every one four times (MME, DirectSound, WASAPI, WDM-KS),
    so only the default host API's are shown, the one a name picks first. Its names are cut at 31 letters (MME): the
    label is the whole name from another of the lists."""
    mine = [(i, n) for i, n, _ in devices if listed[i]["hostapi"] == hostapi]
    if not mine:
        return [(i, n, n) for i, n, _ in devices]
    names = [n for _, n, _ in devices]
    return [(i, n, max((other for other in names if other.startswith(n)), key=len) if len(n) >= MME_NAME else n)
            for i, n in mine]


_LIST = """import json, sounddevice as sd
print(json.dumps([list(sd.query_devices()), list(sd.default.device), sd.default.hostapi]))"""
_listed_apart: tuple = (None, None)  # what was connected, and the list read then by a process of its own


def _device_list() -> tuple[list[dict], tuple[int, int], int]:
    """PortAudio's devices, its default input and output, and its host API: as they're connected now. With a stream open
    (in flight) LocalTC's own list can't be read again: a short process of its own reads it, once for each change."""
    import sounddevice as sd

    from localtc.dsp.portaudio import GATE, connected

    global _listed_apart
    if not GATE.reread(sd):
        now = connected()
        if _listed_apart[0] != now:
            try:
                done = subprocess.run([sys.executable, "-I", "-c", _LIST], capture_output=True, text=True, timeout=15, check=True)
                _listed_apart = (now, json.loads(done.stdout))
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                log.info("The sound devices weren't read again: %s", exc)
                _listed_apart = (now, None)
        if _listed_apart[1] is not None:
            return tuple(_listed_apart[1])
    return list(sd.query_devices()), tuple(sd.default.device), sd.default.hostapi


def _devices() -> dict:
    try:
        listed, defaults, hostapi = _device_list()

        def each(channels: str, default: int) -> list[dict]:
            found = [(i, d["name"], int(d["default_samplerate"])) for i, d in enumerate(listed) if d[channels] > 0]
            return [{"index": i, "name": n, "label": label, "default": i == default}
                    for i, n, label in once_each(found, listed, hostapi)]

        return {"inputs": each("max_input_channels", defaults[0]), "outputs": each("max_output_channels", defaults[1])}
    except Exception as exc:
        return {"inputs": [], "outputs": [], "error": str(exc)}


def _preview(cfg: Config, voice: str, station: str, text: str) -> float:
    from localtc.dsp.radio import clean, radio_effect
    from localtc.tts.player import AudioPlayer, Clip
    from localtc.tts.service import radio_words
    from localtc.tts.synth import PiperSynth
    from localtc.tts.voices import download, speaker_for

    voice_file = download(voice, Path(cfg.tts.voices_dir) if cfg.tts.voices_dir else None)
    synth = PiperSynth(voice_file, rate=cfg.tts.rate)
    speech = synth.synthesize(radio_words(text), speaker_for(station, synth.speakers))
    audio = radio_effect(speech.audio, speech.rate, static=cfg.tts.static) if cfg.tts.radio_effect else clean(speech.audio)
    player = AudioPlayer(cfg.tts.output_device or None, volume=cfg.tts.volume, mix=cfg.mixer.gains())
    player.play(Clip(audio, speech.rate)).done.wait(timeout=30)
    player.close()
    return round(speech.seconds, 1)


_CLIP_PLAYER = None  # the one playing a kept transmission again (stopped by the next, or the stop button)


def _wav_audio(wav: bytes):
    """A WAV's samples as floats from -1 to 1, and its rate."""
    import io
    import wave

    import numpy as np

    with wave.open(io.BytesIO(wav)) as f:
        rate, width, channels, frames = f.getframerate(), f.getsampwidth(), f.getnchannels(), f.readframes(f.getnframes())
    kind = {1: np.uint8, 2: np.int16, 4: np.int32}[width]
    audio = np.frombuffer(frames, dtype=kind).astype(np.float32)
    audio = (audio - 128.0) / 128.0 if width == 1 else audio / float(2 ** (8 * width - 1))
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return audio, rate


# A radio log line's kind -> the mixer's channel it's played again on (its volume as it was heard).
CLIP_CHANNEL = {"atc": "atc", "atis": "atis", "chatter": "chatter", "copilot": "copilot_radio", "crew": "copilot",
                "intercom": "copilot", "cabin": "cabin", "ramp": "copilot", "pilot": "atc"}


def _play_clip(cfg: Config, audio, rate: int, channel: str = "atc") -> None:
    """Started, not waited for: the last one played again stops when another starts."""
    global _CLIP_PLAYER
    from localtc.tts.player import AudioPlayer, Clip

    _stop_clip()
    player = AudioPlayer(cfg.tts.output_device or None, volume=cfg.tts.volume, mix=cfg.mixer.gains())
    _CLIP_PLAYER = player
    clip = player.play(Clip(audio, rate, "effect", channel=channel))

    def close_after() -> None:
        clip.done.wait(timeout=len(audio) / rate + 10)
        player.close()

    threading.Thread(target=close_after, name="clip-replay", daemon=True).start()


def _stop_clip() -> None:
    global _CLIP_PLAYER
    if _CLIP_PLAYER is not None:
        _CLIP_PLAYER.cut("effect")
        _CLIP_PLAYER.close()
        _CLIP_PLAYER = None


def _play(cfg: Config, audio, rate: int, channel: str = "atc") -> None:
    from localtc.tts.player import AudioPlayer, Clip

    player = AudioPlayer(cfg.tts.output_device or None, volume=cfg.tts.volume, mix=cfg.mixer.gains())
    player.play(Clip(audio, rate, channel)).done.wait(timeout=30)
    player.close()


def _accent_here(controller) -> str:
    """The accent of the flight's region (its departure's), for the preview to start on; "" none."""
    from localtc.atc_core.region import accent
    from localtc.tts.accents import accent_for

    flight = getattr(getattr(getattr(controller, "live", None), "engine", None), "state", None)
    icao = getattr(getattr(flight, "flight", None), "origin", "") or ""
    found = accent_for(accent(icao)) if icao else None
    return found.id if found is not None else ""


def _library_preview(cfg: Config, accent_id: str = "") -> float:
    """A controller of ``accent_id``'s region saying a line on the radio, as a flight would hear it. Not downloaded
    yet: Piper says it, in the accent."""
    from localtc.dsp.radio import clean, radio_effect
    from localtc.tts.kokoro import KokoroVoices
    from localtc.tts.library import sample
    from localtc.tts.persona import persona_for
    from localtc.tts.providers import TtsError
    from localtc.tts.voices import default_voices_dir

    t = cfg.tts
    station, locale, line = sample(accent_id or "gb")
    who = persona_for(station, "atc", manner="tower", locale=locale)
    voices = KokoroVoices(Path(t.voices_dir) if t.voices_dir else default_voices_dir(), model=t.kokoro_model,
                          rate=t.rate, threads=t.kokoro_threads)
    try:
        if t.light:
            raise TtsError("light voices: Piper speaks")  # (heard as the flight will have it)
        speech = voices.synthesize(line, who)
    except TtsError:
        from localtc.tts.providers import PiperVoices
        from localtc.tts.synth import PiperSynth
        from localtc.tts.voices import download

        speech = PiperVoices(PiperSynth(download(t.voice, Path(t.voices_dir) if t.voices_dir else None),
                                        rate=t.rate)).synthesize(line, who)
    _play(cfg, radio_effect(speech.audio, speech.rate, static=t.static) if t.radio_effect else clean(speech.audio),
          speech.rate)
    return round(speech.seconds, 1)


def _language_preview(cfg: Config, lang, sex: str) -> float:
    """The copilot's voice of ``sex`` in ``lang`` saying its line: the voice library's where it speaks the language
    (and is downloaded), else the language's Piper pack (downloaded first, when it isn't yet)."""
    from localtc.dsp.radio import intercom_effect
    from localtc.languages import KOKORO
    from localtc.tts.kokoro import KokoroVoices
    from localtc.tts.persona import persona_for
    from localtc.tts.synth import PiperSynth
    from localtc.tts.voices import default_voices_dir, download

    t = cfg.tts
    voices = KokoroVoices(Path(t.voices_dir) if t.voices_dir else default_voices_dir(), model=t.kokoro_model,
                          rate=1.0, threads=t.kokoro_threads)
    if lang.pool(sex)[0].startswith(KOKORO) and not voices.ready():
        speech = voices.synthesize(lang.sample, persona_for("pilot", "copilot", sex=sex, language=lang.code))
    else:
        name, speaker = lang.voice_for(sex)
        synth = PiperSynth(download(name, Path(t.voices_dir) if t.voices_dir else None), rate=1.0)
        speech = synth.synthesize(lang.sample, speaker)
    _play(cfg, intercom_effect(speech.audio, speech.rate), speech.rate, "intercom")
    return round(speech.seconds, 1)


def _cabin_preview(cfg: Config, who) -> float:
    """``who`` (cabin_lines.Person) saying their line on the address system, the chime before it: the voice
    library's voice where it's downloaded, else Piper's."""
    import numpy as np

    from localtc.dsp.cabin import chime, pa_effect
    from localtc.dsp.radio import resample
    from localtc.tts.kokoro import KokoroVoices
    from localtc.tts.persona import persona_for
    from localtc.tts.voices import default_voices_dir

    t = cfg.tts
    persona = persona_for(f"cabin {who.name}", "cabin", sex=who.sex, locale="en-GB" if who.sex == "F" else "en-US")
    voices = KokoroVoices(Path(t.voices_dir) if t.voices_dir else default_voices_dir(), model=t.kokoro_model,
                          rate=1.0, threads=t.kokoro_threads)
    if not t.light and not voices.ready():
        speech = voices.synthesize(who.sample, persona)
    else:
        from localtc.tts.providers import PiperVoices
        from localtc.tts.synth import PiperSynth
        from localtc.tts.voices import download

        speech = PiperVoices(PiperSynth(download(t.voice, Path(t.voices_dir) if t.voices_dir else None),
                                        rate=1.0)).synthesize(who.sample, persona)
    ding = resample(chime(22050, "pa"), 22050, speech.rate)
    audio = np.concatenate([ding, pa_effect(speech.audio, speech.rate)])
    _play(cfg, audio, speech.rate, "pa")
    return round(speech.seconds, 1)




class _PiperStandIn:
    """Piper as the status shows it before a flight (the voice isn't loaded until then)."""

    speakers = 904

    def synthesize(self, text, speaker=None):  # never called
        raise RuntimeError("not loaded")


TEST_LINE = "Speedbird one two, runway two seven left, cleared for takeoff, wind two seven zero at eight."


def _crew_preview(cfg: Config, sex: str, pick: int, who=None) -> float:
    from localtc.dsp.radio import intercom_effect
    from localtc.tts.player import AudioPlayer, Clip
    from localtc.tts.synth import PiperSynth
    from localtc.tts.voices import crew_speaker, download

    voice_file = download(cfg.tts.voice, Path(cfg.tts.voices_dir) if cfg.tts.voices_dir else None)
    synth = PiperSynth(voice_file, rate=cfg.tts.rate)
    neutral = who is None or who.neutral
    line = "Flaps two. Gear down, three green. Landing checklist complete." if neutral else who.sample
    speech = synth.synthesize(line, crew_speaker(sex, pick, synth.speakers, cfg.tts.voice),
                              rate=None if neutral else cfg.tts.rate / who.length,
                              noise_scale=None if neutral else 0.25 + 0.75 * who.expressive,
                              noise_w=None if neutral else 0.5 + 0.5 * who.expressive)
    player = AudioPlayer(cfg.tts.output_device or None, volume=cfg.tts.volume, mix=cfg.mixer.gains())
    player.play(Clip(intercom_effect(speech.audio, speech.rate), speech.rate, "intercom")).done.wait(timeout=30)
    player.close()
    return round(speech.seconds, 1)


MIC_SILENT, MIC_QUIET, MIC_LOUD = 0.004, 0.03, 0.45  # the loud parts' level (RMS) of a test recording


def mic_verdict(audio) -> dict:
    """How a test recording sounds for speech-to-text: the level of its loudest parts and whether it clips."""
    import numpy as np

    frame = 320
    usable = len(audio) - len(audio) % frame
    levels = np.sqrt(np.mean(np.square(audio[:usable].reshape(-1, frame)), axis=1)) if usable else np.zeros(1)
    loud = float(np.percentile(levels, 90)) if len(levels) else 0.0
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    verdict = "silent" if loud < MIC_SILENT else "quiet" if loud < MIC_QUIET else         "loud" if loud > MIC_LOUD or peak >= 0.99 else "good"
    return {"level": round(loud, 4), "peak": round(peak, 3), "verdict": verdict}


def _mic_test(cfg: Config, seconds: float) -> dict:
    """Record ``seconds`` of the microphone ([voice] input_device, at the mixer's gain), then play it through the
    radio as ATC would hear it."""
    from localtc.dsp.radio import radio_effect
    from localtc.stt.audio import SAMPLE_RATE, AudioCapture
    from localtc.tts.player import AudioPlayer, Clip

    capture = AudioCapture(cfg.voice.input_device or None, gain=cfg.mixer.mic_gain)
    try:
        capture.start()
        capture.begin()
        time.sleep(seconds)
        audio = capture.end()
    finally:
        capture.close()
    out = mic_verdict(audio) | {"microphone": capture.name}
    if out["verdict"] != "silent":
        player = AudioPlayer(cfg.tts.output_device or None, volume=cfg.tts.volume, mix=cfg.mixer.gains())
        heard = radio_effect(audio, SAMPLE_RATE, static=max(cfg.tts.static, 0.2), seed=7) if cfg.tts.radio_effect else audio
        player.play(Clip(heard, SAMPLE_RATE, "atc")).done.wait(timeout=seconds + 10)
        player.close()
    return out


def _recent_sessions(root: Path, limit: int = 15) -> list[dict]:
    if not root.is_dir():
        return []
    sessions = [d for d in root.iterdir() if d.is_dir() and any(d.glob("session.jsonl*"))]
    sessions.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    out = []
    for d in sessions[:limit]:
        size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
        out.append({"name": d.name, "path": str(d.resolve()), "size_mb": round(size / 2**20, 1),
                    "modified": datetime.fromtimestamp(d.stat().st_mtime).isoformat(timespec="minutes")})
    return out


PLAN_KEEP_S = 18 * 3600.0  # a saved plan older than this isn't put back when the app opens (a long haul restarted is younger)


def _young(path: Path) -> bool:
    try:
        return time.time() - path.stat().st_mtime <= PLAN_KEEP_S
    except OSError:
        return False


def export_report(session_dir: Path, plan_path: Path | None = None, *, out_dir: Path | None = None,
                  flying: bool = False) -> Path:
    """``LocalTC-report-<session>.zip`` in Downloads (or the data folder): the recording with its audio, the log
    files, the app's settings and the flight plan."""
    out_dir = out_dir or next((d for d in (Path.home() / "Downloads", Path.home() / "Desktop") if d.is_dir()), data_dir())
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    path = out_dir / f"LocalTC-report-{session_dir.name}-{stamp}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in sorted(session_dir.rglob("*")):
            if file.is_file():
                zf.write(file, Path("recording") / file.relative_to(session_dir))
        logs = log_dir()
        for file in sorted(logs.glob("localtc.log*")) if logs.is_dir() else []:
            zf.write(file, Path("logs") / file.name)
        for extra in (settings_path(), plan_path, Path(os.environ.get("LOCALTC_CONFIG") or "config/localtc.toml")):
            if extra is not None and extra.is_file():
                zf.write(extra, extra.name)
        zf.writestr("README.txt", f"LocalTC flight report\nRecording: {session_dir.name}\nMade: {stamp}\n"
                                  f"Still flying when exported: {'yes' if flying else 'no'}\n"
                                  f"Replay it: localtc replay recording --atc\n")
    return path


def _reveal(path: Path) -> None:
    try:
        if sys.platform == "win32":
            if path.is_file():
                subprocess.Popen(["explorer", "/select,", str(path)])
            else:
                os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)] if path.is_file() else ["open", str(path)])
        elif shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", str(path.parent if path.is_file() else path)])
    except OSError:
        pass


# Warnings that are diagnostics, not news for the pilot: the sim refusing a request, an airport's data slow to come.
ACCOUNT_PROMPT_FLIGHTS = 3  # flights before the app suggests an account (once)
QUIET_WARNINGS = ("SimConnect exception", "Timed out waiting for", "No airport data returned", "Skipping unparseable",
                  "Couldn't ask for arrival", "Arrival procedures not available")


class _UiLogHandler(logging.Handler):
    """Lines meant for the pilot (``extra=CONSOLE``) and warnings go to the radio log as system lines."""

    def __init__(self, controller: AppController, loop: asyncio.AbstractEventLoop) -> None:
        super().__init__(logging.INFO)
        self.controller, self.loop = controller, loop

    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno < logging.WARNING and not getattr(record, "console", False):
            return
        if record.name.startswith("localtc.ui"):
            return
        try:
            text = record.getMessage()
        except Exception:
            return
        if text.startswith("Copilot: ") and record.levelno >= logging.WARNING:
            return  # also published as an alert, which the radio log shows
        if text.startswith(QUIET_WARNINGS):
            return  # the sim's own hiccups: in the log file for a bug report, never in the radio log
        if record.name.startswith("localtc.llm") and record.levelno < logging.ERROR:
            return  # a cloud model out or resting: the next one (or service) answers, silently ("sick of these warnings")
        level = "warn" if record.levelno >= logging.WARNING else "info"
        try:
            self.loop.call_soon_threadsafe(self.controller.system, text, level)
        except RuntimeError:
            pass  # the loop has closed


__all__ = ["AppController", "airport_detail", "airport_summary", "export_report", "load_airport", "radio_line"]


def _station(facility: dict | None) -> dict | None:
    return {"station": facility.get("station"), "mhz": facility.get("mhz")} if facility else None


def route_view(plan: FlightPlan | None) -> dict | None:
    """The planned route for the companion's map."""
    if plan is None:
        return None
    return {"origin": plan.origin, "destination": plan.destination,
            "fixes": [{"ident": f.ident, "lat": f.lat, "lon": f.lon, "kind": f.kind} for f in plan.fixes]}
