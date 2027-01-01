"""Wiring: builds the configured source and connects it to the bus and recorder.

This and ``localtc.sim_bridge`` are the only modules allowed to import the
Windows-only bridge.
"""

import asyncio
import logging
import os
import re
import shutil
import struct
import sys
import threading
import time
import zlib
from collections import Counter
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

import msgspec

from localtc.airports import AirportCache
from localtc.bus import EventBus, Subscription, pump
from localtc.config import (AtcConfig, Config, ConfigError, FlightConfig, LlmConfig, data_dir, flown_network,
                            static_traffic_only)
from localtc.console import CONSOLE
from localtc.gate_data import GateStore
from localtc.own_radio import OwnRadio, inner
from localtc.recorder import Recorder
from localtc.recorder.format import AUDIO_DIR
from localtc.replay import ReplaySource
from localtc.sim_api.ramp import RAMP_MHZ
from localtc.sim_api import (
    ATC_EVENT_TYPES,
    Airport,
    AirportData,
    AtcTransmission,
    CabinSound,
    CabinSpeech,
    BusEvent,
    FlightArrived,
    RequestAirportData,
    SessionInfo,
    IntercomHeard,
    SessionNote,
    SelectRadio,
    SetComFrequency,
    SimSource,
    CrewSpeech,
    Transcript,
)

log = logging.getLogger(__name__)


def msfs_running() -> bool:
    """MSFS 2020 or 2024 running on this PC (``sim_bridge.detect``: the app's to ask, the UI asks it here)."""
    from localtc.sim_bridge.detect import msfs_running as running

    return running()


def engine_config(flight: FlightConfig, atc: AtcConfig, *, own_traffic: bool = True):
    """Map ``[flight]`` and ``[atc]`` config to the ATC engine's settings."""
    from localtc.atc_core.engine import EngineConfig
    from localtc.atc_core.phase import PhaseThresholds
    from localtc.atc_core.route import RouteFix

    return EngineConfig(
        origin=flight.origin or None,
        destination=flight.destination or None,
        cruise_ft=flight.cruise_ft or None,
        callsign=flight.callsign or None,
        rules=flight.rules,
        center_name=atc.center_name,
        center_mhz=atc.center_mhz,
        strict_callsign=atc.strict_callsign,
        callsign_check=atc.callsign_check,
        personalities=atc.personalities,
        regional_wording=atc.regional_wording,
        humanize=atc.humanize,
        shift=atc.shift,
        radio_range=atc.radio_range,
        # The other flights on the frequency: always, unless LocalTC flies its own traffic (then the setting says).
        # Without it, they're whatever the sim has (its own, or another injector's: FSLTL, AIG), worked as ATC would.
        chatter=atc.chatter or not own_traffic,
        transition_ft=atc.transition_ft,
        phraseology=atc.phraseology,
        seed=atc.seed,
        thresholds=msgspec.convert(atc.phase, PhaseThresholds),
        unscripted=atc.unscripted,
        notams=atc.notams,
        squawk_per_flight=atc.squawk_per_flight,
        destination_weather=atc.destination_weather,
        atis_source=atc.atis_source,
        approach=flight.approach,
        sid=flight.sid or None,
        star=flight.star or None,
        dep_runway=flight.dep_runway or None,
        arr_runway=flight.arr_runway or None,
        enforce_fpln_runways=atc.enforce_fpln_runways,
        traffic_runways=atc.traffic_runways,
        online_network=atc.online_network if atc.online_integration and atc.online_network in ("vatsim", "ivao") else "",
        airport_fixes=str(data_dir() / "airport_fixes.toml"),
        route=tuple(RouteFix(ident=f.ident, lat=f.lat, lon=f.lon, alt_ft=f.alt_ft, stage=f.stage, time_s=f.time_s,
                             via=f.via) for f in flight.fixes),
    )


def _local_ollama(base_url: str) -> bool:
    """Ollama on this PC or Mac at its usual address (not a server elsewhere): one LocalTC may start."""
    return sys.platform in ("win32", "darwin") and any(f"://{host}:11434" in base_url for host in ("127.0.0.1", "localhost"))


def ollama_backend(llm: LlmConfig):
    from localtc.llm import OllamaBackend

    return OllamaBackend(model=llm.model, base_url=llm.base_url, keep_alive=_in_flight_keep_alive(llm.keep_alive),
                         num_ctx=llm.num_ctx, cpu_only=llm.cpu_only, cpu_threads=llm.cpu_threads,
                         sim_first=llm.sim_first, num_batch=llm.num_batch)


def _in_flight_keep_alive(setting: str) -> str:
    """During a flight the model stays loaded at least 30 minutes past each call (and is refreshed every 10):
    the pilot's setting is for after it."""
    m = re.fullmatch(r"\s*(-?\d+)\s*([smh]?)\s*", setting or "")
    if m is None:
        return setting
    seconds = int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]
    return setting if seconds < 0 or seconds >= 1800 else "30m"


async def language_model(cfg: Config, source: SimSource):
    """The model backend for this session, or None (grammar only). Never fails the session. With [cloud] on: the
    cloud services, the local model (when it's there) behind them."""
    llm = cfg.llm
    if llm.mode == "off" and not llm.phrasing:
        return None
    if cfg.cloud.enabled and not (isinstance(inner(source), ReplaySource) and llm.replay != "live"):
        return await cloud_model(cfg, source)
    if not llm.enabled:
        return None
    return await local_model(cfg, source)


def cloud_keys():
    from localtc.account import TokenStore
    from localtc.llm.cloud import KeyStore

    return KeyStore(TokenStore())


def cloud_service_order(cfg: Config) -> list[str]:
    from localtc.config import CHATGPT_SERVICE
    from localtc.llm.cloud import CUSTOM

    c = cfg.cloud
    order = list(dict.fromkeys(c.order))
    for provider in (CHATGPT_SERVICE, CUSTOM):
        if provider not in order:
            order.insert(0, provider)
    return [provider for provider in order if provider not in c.disabled]


def cloud_routes(cfg: Config, keys: dict[str, str] | None = None, *, subscription=None):
    from localtc.config import CHATGPT_SERVICE
    from localtc.llm.cloud import CUSTOM, custom_provider, routes

    c = cfg.cloud
    order = [pid for pid in cloud_service_order(cfg) if subscription is not None or pid != CHATGPT_SERVICE]
    custom = custom_provider(c.custom_url, c.custom_models, c.custom_name) if CUSTOM in order else None
    if keys is None:
        keys = cloud_keys().all() if any(pid != CHATGPT_SERVICE and (pid != CUSTOM or custom) for pid in order) else {}
    return routes(order, keys, c.models, custom=custom, subscription=subscription)


async def cloud_model(cfg: Config, source: SimSource):
    from localtc.config import CHATGPT_SERVICE
    from localtc.llm.chatgpt_plan import ChatGPTBackend, Session, sign_in_problem, subscription_provider
    from localtc.llm.cloud import CloudBackend, discover

    local = await local_model(cfg, source, behind_cloud=True) if cfg.cloud.local_fallback and cfg.llm.enabled else None
    session = None
    if CHATGPT_SERVICE in cloud_service_order(cfg):
        try:
            session = await asyncio.to_thread(Session)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            log.warning("ChatGPT subscription unavailable: %s", sign_in_problem(exc))

    subscription = subscription_provider(cfg.cloud.chatgpt_model) if session is not None else None
    found = await asyncio.to_thread(lambda: discover(cloud_routes(cfg, subscription=subscription)))
    if not found:
        log.warning("Cloud language models are on, but no service is set up, so %s. A free Mistral key (Settings > Cloud, "
                    "no card needed) turns them on.", "the model on this PC answers" if local is not None else
                    "ATC and the copilot have the script's words only")
        return local
    services = list(dict.fromkeys(r.provider.name for r in found))
    log.info("Cloud language models: %s%s", ", ".join(services), ", then the local model" if local is not None else "")
    if session is not None:
        return ChatGPTBackend(session, cfg.cloud.chatgpt_atc_effort, fallback=local, routes=found)
    return CloudBackend(found, fallback=local)


LANDING_NEAR_NM = 4.0  # cleared to land and this close: the user has the runway (departures wait)


def traffic_atc(engine) -> "AtcLink":
    """What LocalTC's traffic needs from ATC: the runway the user has now, the gate ATC gave it, tower's words."""
    from localtc.sim_api.geo import haversine_nm
    from localtc.traffic.manager import AtcLink

    def user_runway() -> tuple[str, str, str] | None:
        st = engine.state
        own, a, c = st.aircraft, st.assignments, st.clearances
        if own is None:
            return None
        if not own.on_ground:
            dest = st.flight.destination
            geo = engine.geometry(dest)
            end = geo.end(a.arrival_runway) if geo is not None and a.arrival_runway else None
            if "landing" in c and end is not None:
                lat, lon = geo.frame.to_latlon(*end.threshold)
                if haversine_nm(own.lat, own.lon, lat, lon) <= LANDING_NEAR_NM:
                    return dest, end.ident, "landing"
            return None
        for icao in (st.flight.origin, st.flight.destination):
            geo = engine.geometry(icao)
            if geo is None or geo.distance_nm(own.lat, own.lon) > 5:
                continue
            runway = geo.runway_at(own.lat, own.lon, 5.0)
            if runway is not None:
                end = runway.end_for_heading(own.hdg_true, 90) or runway.ends[0]
                return icao, end.ident, "on"
            if ("takeoff" in c or "line_up" in c) and a.departure_runway and icao == st.flight.origin:
                if "takeoff" not in c and engine.conditions.active("behind_landing", a.departure_runway) is not None:
                    continue  # lining up behind the landing traffic: that one's runway first (it was sent around for it)
                return icao, a.departure_runway, "takeoff"
        if (crossing := engine.crossing_now()) is not None:
            return *crossing, "on"  # cleared across it and at its line: nobody rolls on it, as if they were on it
        return None

    def user_arrival() -> tuple[str, str] | None:
        """In the air for the destination with a runway given: (airport, runway end)."""
        st = engine.state
        own, dest, runway = st.aircraft, st.flight.destination, st.assignments.arrival_runway
        if own is None or own.on_ground or not dest or not runway or engine.geometry(dest) is None:
            return None
        return dest, runway

    def reserved() -> list[tuple[float, float]]:
        out = []
        if (gate := engine.assigned_gate_position()) is not None:
            out.append(gate)
        own = engine.state.aircraft
        if own is not None and own.on_ground and own.gs_kt < 3:
            out.append((own.lat, own.lon))
        return out

    def say(callsign: str, kind: str, icao: str, runway: str) -> list:
        own = engine.state.aircraft
        return engine.traffic_call(callsign, kind, icao, runway, own.t if own is not None else 0.0)

    def call(*, callsign: str, kind: str, icao: str, runway: str, **more) -> list:
        own = engine.state.aircraft
        return engine.traffic_call(callsign, kind, icao, runway, own.t if own is not None else 0.0, **more)

    def hears(kind: str, icao: str) -> bool:
        return engine.traffic_heard(kind, icao)

    def managed(ids: set[int]) -> None:
        engine.managed_traffic = ids

    def statics(ids: set[int]) -> None:
        engine.static_traffic = ids

    def runway_in_use(icao: str) -> str | None:
        own = engine.state.aircraft
        end = engine.runway_in_use(icao, own) if own is not None else None
        return end.ident if end is not None else None

    def runway_for(icao: str, **kw) -> str | None:
        return engine.runway_for(icao, **kw)

    def closed(icao: str) -> tuple[frozenset[str], frozenset[int]]:
        return engine.closed_taxiways(icao)

    def user_departure() -> tuple[str, str] | None:
        """Taxiing out to a runway given: (airport, runway end)."""
        st = engine.state
        own, runway = st.aircraft, st.assignments.departure_runway
        if own is None or not own.on_ground or not runway or not st.flight.origin:
            return None
        return st.flight.origin, runway

    return AtcLink(user_runway=user_runway, reserved=reserved, say=say,
                   destination=lambda: engine.state.flight.destination or "", call=call, hears=hears, managed=managed,
                   statics=statics, voices_behind=lambda: engine.voices_behind(),
                   words_end=lambda callsign: engine.words_end(callsign.strip().upper(), engine.state.aircraft.t
                                                               if engine.state.aircraft is not None else 0.0),
                   runway_in_use=runway_in_use, runway_for=runway_for, closed=closed,
                   runways_known=engine.runways_known,
                   user_callsign=lambda: str(engine.state.flight.callsign.ident) if engine.state.flight.callsign else "",
                   user_arrival=user_arrival, user_taxi=engine.user_taxi_route,
                   ground_priority=engine.ground_priority, user_departure=user_departure, user_span=engine.user_span)


_OPS = None
_CHECKLISTS = None


def checklist_library():
    """Every checklist on this PC (the installed aircraft's own, the families' normal ones): looked for once."""
    global _CHECKLISTS
    if _CHECKLISTS is None:
        from localtc.crew.checklist_db import Library, package_roots

        _CHECKLISTS = Library(package_roots())
    return _CHECKLISTS


def ops_data(cfg: Config | None = None):
    """The real-world data (localtc.ops), one for the app: the briefing and the maps' layers, flying or not."""
    global _OPS
    if _OPS is None:
        from localtc.ops.keys import default_keys
        from localtc.ops.service import OpsData

        _OPS = OpsData(data_dir() / "ops", default_keys(), max_age_h=cfg.ops.max_age_h if cfg else 6.0)
    return _OPS


def start_ops(cfg: Config, engine, bus):
    """The flight's real-world data in the background: the terrain ahead fetched."""
    from localtc.ops.service import OpsService

    data = ops_data(cfg)  # (the terrain and the hazards reach the ATC as events: TerrainGrid, OpsSnapshot "hazards")

    def flight() -> dict:
        if engine is None:
            return {}
        st = engine.state
        places = [(g.airport.lat, g.airport.lon) for icao in (st.flight.origin, st.flight.destination)
                  if icao and (g := engine.geometry(icao)) is not None]
        return {"own": st.aircraft, "origin": st.flight.origin, "destination": st.flight.destination, "places": places}

    return OpsService(data, bus, flight=flight, cfg=cfg.ops)


def start_traffic(cfg: Config, engine, source: SimSource, bus):
    """LocalTC's traffic: the real flights around flown in the sim, the gates filled, answering to ATC."""
    from localtc.traffic.manager import AtcLink, TrafficManager, TrafficSettings
    from localtc.traffic.service import TrafficService

    t = cfg.traffic
    settings = TrafficSettings(static_only=static_traffic_only(cfg), beside_network=bool(flown_network(cfg)),
                               radius_nm=t.radius_nm, max_live=t.max_live, parked=t.parked, max_parked=t.max_parked,
                               parked_fill=t.parked_fill,
                               atc_control=t.atc_control and engine is not None, gates=t.gates, max_gates=t.max_gates,
                               ground_vehicles=t.ground_vehicles, jetways=t.jetways,
                               replay_departures=t.replay_departures,
                               live_delay_s=t.live_delay_s, yield_to_me=t.yield_to_me, standoff_s=t.standoff_s,
                               gap_m=t.gap_m)
    manager = TrafficManager(settings, traffic_atc(engine) if engine is not None else AtcLink(), seed=cfg.atc.seed)
    manager.replays.remember(data_dir() / "traffic" / "replayed_airports.json")
    if settings.static_only:
        log.info("Traffic: LocalTC's parked aircraft only, beside the network's")
    else:
        log.info("Traffic: LocalTC's own (live flights within %.0f nm, parked aircraft %s, ATC %s)",
                 t.radius_nm, "on" if t.parked else "off",
                 "on" if settings.atc_control else "off")
    service = TrafficService(manager, bus, source, book_path=data_dir() / "traffic" / "flights.json")
    if engine is not None:
        engine.route_of = service.book.route  # the other flights' routes: the levels they're given on the radio
        engine.planned_stands = manager.planned_spots  # (no gate given that LocalTC's about to fill)
        engine.ground_arbiter.yield_to_me, engine.ground_arbiter.gap_m = t.yield_to_me, t.gap_m
    return service


def copilot_model(cfg: Config, backend):
    """The copilot's own language model. With the cloud on for it: a connection of its own to the same services (its
    rests and waits never hold up ATC's), the same local model behind it; with the cloud off for it: the local model
    only. Without the cloud, ATC's model."""
    if not getattr(backend, "rich", False):
        return backend
    local = backend.fallback
    if not cfg.cloud.copilot:
        return local
    return crew_cloud_model(cfg, backend, fallback=local)


def crew_cloud_model(cfg: Config, backend, fallback=None):
    from localtc.llm.chatgpt_plan import ChatGPTBackend
    from localtc.llm.cloud import CloudBackend, Route

    own = [Route(r.provider, r.model, r.key, json_mode=r.json_mode, dead=r.dead) for r in backend.routes]
    if isinstance(backend, ChatGPTBackend):
        return ChatGPTBackend(backend.session, cfg.cloud.chatgpt_crew_effort, fallback=fallback, routes=own)
    return CloudBackend(own, fallback=fallback)


RAMP_STYLE = ("Ramp, catering, fuel and a GPU please. Pushback, nose left. Tail right. What's still outstanding? Cancel catering. "
              "Speed up boarding. Connect the jetway. Disconnect the stairs. Ground power off. Water and lavatory service. "
              "De-icing. Brakes set. Brakes released. Good start. Change to gate B40.")


def start_turnaround(cfg: Config, engine, bus, consumers: list):
    """The turnaround's timeline for this flight; None with ``[turnaround] mode = "off"``."""
    if cfg.turnaround.mode == "off":
        return None
    from localtc.turnaround_plan import Facts, Turnaround, TurnaroundService

    def facts() -> Facts:
        known = cabin_facts(engine, cfg)
        perf = cfg.flight.perf
        return Facts(callsign=known.callsign, aircraft=known.aircraft, pax=perf.pax, block_fuel_lb=perf.block_fuel_lb,
                     sched_out_s=perf.sched_out_s, sched_in_s=perf.sched_in_s, seed=cfg.atc.seed)

    tracker = Turnaround(facts(), mode=cfg.turnaround.mode, profile=cfg.turnaround.profile)
    consumers.append(asyncio.create_task(TurnaroundService(tracker, bus, make=facts).run()))
    return tracker


def start_ground(cfg: Config, engine, source, bus, backend, get_cabin):
    """The ground crew, and who does their work: GSX where it's installed, else the sim's own services (None: no crew)."""
    from localtc.atc_core.region import accent
    from localtc.ground import gsx_remote
    from localtc.ground.crew import RampCrew, RampLink
    from localtc.ground.model import RampModel
    from localtc.ground.service import GroundService
    from localtc.languages import language as crew_language

    g = cfg.ground
    kind = g.adapter
    if kind == "auto":
        kind = "gsx" if gsx_remote.installed() else {"standalone": "standalone", "tell": "gsx", "off": ""}[g.without_gsx]
    if not kind:
        log.info("Ground crew: no GSX here, and set to do without", extra=CONSOLE)
        return None
    if kind == "mock":
        from localtc.ground.mock import MockGsx

        adapter = MockGsx(source.clock.now)
    elif kind == "standalone":
        from localtc.ground.standalone import SimServices

        adapter = SimServices(lambda command: asyncio.ensure_future(source.send(command)), source.clock.now)
    else:
        adapter = gsx_remote.GsxRemote(paces_file=data_dir() / "gsx_paces.json")

    def relay(what: str, t: float):
        cabin = get_cabin()
        said = cabin.ground_relay(what, t) if cabin is not None else None
        if said is None and cfg.crew.enabled and what in COPILOT_RELAY:
            return [CrewSpeech(t=t, text=COPILOT_RELAY[what], kind="reply")]
        return said

    link = RampLink(pushback_cleared=lambda: "pushback" in engine.state.clearances,
                    atc_working=lambda: engine.facility("ground") is not None or engine.facility("tower") is not None,
                    # The arrival's gate, once there: the one picked for San Juan was told to GSX at Fort Lauderdale.
                    gate=lambda: (engine.gate_given() or "") if engine._landed else "",
                    cleared_push_way=lambda: {"left": "nose_right", "right": "nose_left"}.get(engine.cleared_tail or "", ""),  # tail left: nose right
                    airline=lambda: _airline_name(engine),
                    destination=lambda: _destination_place(engine),
                    request_gate=lambda label: engine.request_gate(engine.state.flight.destination, label),
                    # At the de-icing spot pinned on the EFB's gate map, stopped: the crew de-ices it there.
                    deice_due=engine.deice_due, deice_done=engine.deice_done,
                    locale=lambda airport: accent(airport or engine.state.flight.origin), relay=relay)
    from localtc.languages import radio_language

    # The pilot's language: theirs too (the copilot's, else the radio's: the ramp talks with you in it).
    talked = crew_language(cfg.crew.language) or crew_language(radio_language(cfg))
    crew = RampCrew(link, verbosity=g.verbosity, wait_for_clearance=g.wait_for_clearance, seed=int(time.time()) % 100000,
                    language=talked.code if talked is not None else "")
    model = None
    if g.llm != "scripted" and getattr(backend, "rich", False):  # a cloud model only: without one, the grammar
        model = RampModel(crew_cloud_model(cfg, backend),
                          g.llm, wait_s=cfg.cloud.timeout_s, language=talked.english if talked is not None else "")
    log.info("Ground crew: on %.3f, by %s, %s", RAMP_MHZ, adapter.name, "the cloud model too" if model else "the grammar", extra=CONSOLE)
    return GroundService(crew, adapter, bus, source, model=model, clock=source.clock.now, intercom=not cfg.crew.enabled)


COPILOT_RELAY = {"boarding_start": "Ramp's starting boarding.", "deboarding_start": "Ramp's getting them off.",
                 "boarding_done": "Boarding's complete.", "deboarding_done": "Everyone's off."}


def cabin_model(cfg: Config, backend):
    """The cabin crew's language model: a connection of its own to the cloud services, or none (the script's words)."""
    if cfg.cabin.llm == "scripted" or not getattr(backend, "rich", False):
        return None
    return crew_cloud_model(cfg, backend)


async def local_model(cfg: Config, source: SimSource, *, behind_cloud: bool = False):
    llm = cfg.llm
    say = log.info if behind_cloud else log.warning  # behind the cloud, no Ollama is only no last resort
    if isinstance(inner(source), ReplaySource) and llm.replay != "live":
        if llm.replay == "off":
            return None
        from localtc.atc_core.llm import RecordedBackend

        recorded = RecordedBackend.from_events(source.recording.events())
        if not len(recorded):
            log.info("Recording has no language model answers; replaying with the grammar only (--llm live to ask the model)")
            return None
        log.info("Replaying %d recorded language model answers (%s)", len(recorded), recorded.model)
        return recorded
    backend = ollama_backend(llm)
    status = await asyncio.to_thread(backend.status)
    if not status.reachable and _local_ollama(llm.base_url):
        from localtc import components

        # Installed but not running (its tray app wasn't started): LocalTC starts its server.
        if await asyncio.to_thread(components.start_ollama, wait_s=15):
            status = await asyncio.to_thread(backend.status)
    if not status.reachable:
        say("Ollama isn't running at %s (%s): using the grammar only. Start Ollama, or set [llm] enabled = false.",
                    llm.base_url, status.error)
        return None
    if not status.has(llm.model):
        say("Ollama has no model %r: using the grammar only. Run: ollama pull %s", llm.model, llm.model)
        return None
    placed = await asyncio.to_thread(backend.placement)
    if behind_cloud:
        # Only a last resort behind the cloud: not loaded (a minute of the CPU and 2.4 GB) until a call needs it,
        # and then on the CPU: loaded onto the graphics card mid-flight, it took the memory the sim was using (the sim
        # froze within a second and closed a minute later). Already on the card, it stays there.
        backend.cpu_only = llm.cpu_only or placed is None or not placed.gpu
        log.info("Local language model %s behind the cloud: loaded only if every cloud service fails%s", llm.model,
                 ", on the CPU" if backend.cpu_only and placed is None else "")
        return backend
    backend.cpu_only = await asyncio.to_thread(_on_the_cpu, llm, placed, status.sizes.get(llm.model)
                                               or status.sizes.get(f"{llm.model}:latest") or 0)
    # Loaded somewhere else than it should be (CPU only switched on or off since, the card's room changed): out, so it
    # loads again where it should.
    if placed is not None and placed.gpu == backend.cpu_only and not _WARMING.locked():
        log.info("Language model is loaded %s; reloading it %s", "on the graphics card" if placed.gpu else "on the CPU",
                 "on the CPU only" if backend.cpu_only else "where Ollama puts it")
        await asyncio.to_thread(backend.unload)
    # A daemon thread, not the default executor: exit mustn't wait for a slow first load.
    wait_s = llm.timeout_s * (2.0 if backend.cpu_only else 1.0)  # as build_engine sets it
    threading.Thread(target=warm_up, args=(backend, status), kwargs={"wait_s": wait_s, "patience_s": llm.patience_s,
                                                                  "beyond_facts": llm.beyond_facts},
                     name="llm-warm-up", daemon=True).start()
    backend.start_keeping()
    return backend


_WARMING = threading.Lock()  # held while a warm-up loads the model


def _on_the_cpu(llm: LlmConfig, placed, model_bytes: int) -> bool:
    """Where the model should load: on the CPU when asked to, or when the graphics card hasn't the room for it and the
    sim's reserve (``[llm] vram_check``: a model loaded into the memory the sim was about to need froze the sim, and a
    warm-up on a full card held it at 7 fps). Already on the card: it stays (no new load). Can't tell: the card."""
    if llm.cpu_only:
        return True
    if placed is not None and placed.gpu or not llm.vram_check or not _local_ollama(llm.base_url):
        return False
    from localtc.llm import vram

    found = vram.card()
    room = vram.room_for(model_bytes, found)
    if room is False and found is not None:
        log.info("The language model goes on the CPU: the graphics card has %.1f GB free of %.1f GB, and the model "
                    "needs %.1f GB with %.1f GB left for the sim. Answers take longer. Frees up when the sim uses less "
                    "(lower texture and terrain settings), or keep it on the card anyway: [llm] vram_check = false.",
                    found.free / vram.GB, found.total / vram.GB, vram.need(model_bytes) / vram.GB,
                    vram.reserve(found.total) / vram.GB)  # (managed by itself: in the log file, not the radio log)
        return True
    if found is not None:
        log.info("Graphics card %s: %.1f GB free of %.1f GB, room for the language model", found.name,
                 found.free / vram.GB, found.total / vram.GB)
    return False


def warm_up(backend, status=None, timeout_s: float = 180.0, *, wait_s: float | None = None,
            patience_s: float = 15.0, beyond_facts: bool = False) -> float | None:
    """Load the model, and read its prompts (understanding, phrasing, rewording), before the first real call:
    Ollama keeps what it has read, so a call then only reads its own last lines. Then one ordinary call, to see
    how long one takes on this PC now (the sim running): ATC's wait follows it (``llm.backend.waits``), and the
    pilot hears when it's slower than ``wait_s``. Returns seconds taken."""
    from localtc.atc_core.llm import build_request
    from localtc.atc_core.llm.backend import PACE_FACTOR
    from localtc.atc_core.llm.phrase import phrase_request, reword_request
    from localtc.atc_core.llm.understand import load_examples
    from localtc.atc_core.readback import InterpretContext

    if not _WARMING.acquire(blocking=False):
        # A session started again (reconnecting to the sim) while the last one's warm-up is still loading the
        # model: one load at a time. Two at once each took twice as long (82 s and 42 s on one PC).
        log.info("Language model warm-up already under way")
        return None
    started = time.monotonic()
    if hasattr(backend, "loading"):
        backend.loading = True
    try:
        # Phrasing first, understanding last: where Ollama keeps one prompt read, it's the one the pilot's first
        # call needs.
        for request in (phrase_request("radio check", "answer", {"callsign": "November 1 2 3"}, beyond_facts=beyond_facts),
                        reword_request("radio check", "read you five"),
                        build_request("radio check", None, InterpretContext(phase="PARKED"), load_examples())):
            reply = backend.complete(request, timeout_s=timeout_s)
            if reply.text is None:
                log.warning("Language model warm-up failed (%s); the first calls may be slow or use the grammar", reply.error)
                return None
        backend.complete(build_request("request higher", None, InterpretContext(phase="CRUISE"), load_examples()),
                         timeout_s=timeout_s)  # read already: what an ordinary call costs
    finally:
        if hasattr(backend, "loading"):
            backend.loading = False
        _WARMING.release()
    seconds = time.monotonic() - started
    where = backend.placement() if hasattr(backend, "placement") else None
    pace = getattr(backend, "pace_s", None)
    log.info("Language model %s ready (warm-up %.1f s%s)%s", backend.model, seconds,
             f"; a call takes about {pace:.1f} s" if pace else "", f": {where.describe()}" if where else "", extra=CONSOLE)
    if where is not None and where.gpu and where.on_gpu < 0.99:
        # Split between the card and the CPU: slower than either, and the part on the card takes video memory the
        # sim needs (with MSFS there's often little left).
        log.warning("The language model only partly fit on the graphics card (%s). It's quicker, and leaves the "
                    "card to the sim, on the CPU alone: Settings → AI & models → \"Run it on the CPU only\".", where.describe())
    if pace and wait_s and min(PACE_FACTOR * pace, patience_s) > wait_s:  # (it only ever waits longer, never shorter)
        log.info("The language model takes about %.1f s a call on this PC right now, too close to ATC's wait of "
                    "%.0f s: ATC waits up to %.0f s for it instead (its waits follow the model's pace on this PC).",
                    pace, wait_s, min(PACE_FACTOR * pace, patience_s))
    if where is not None and status is not None:
        on_disk = status.sizes.get(backend.model) or status.sizes.get(f"{backend.model}:latest") or 0
        # LocalTC keeps three prompts read (understanding, phrasing, rewording): three contexts. More is memory for
        # nothing.
        if on_disk and where.size > 3.4 * on_disk:
            log.warning("Ollama holds %.1f GB for this %.1f GB model (context %d): room for more than the three contexts "
                        "LocalTC uses. Setting OLLAMA_NUM_PARALLEL=3 for Ollama frees the rest.",
                        where.size / 1e9, on_disk / 1e9, where.context)
    return seconds


PIPER_S_PER_CHAR = 0.063  # Piper at rate 1, measured over ATC phraseology (tools/pick_speakers.py)


def build_engine(cfg: Config, backend=None):  # noqa: C901
    """The ATC engine, with the language model when there is one."""
    from localtc.atc_core.engine import AtcEngine
    from localtc.atc_core.llm import LlmInterpreter, LlmPhraser
    from localtc.llm.chatgpt_plan import ChatGPTBackend

    llm = cfg.llm
    interpreter = phraser = None
    # A CPU answers in about twice the time (the model put there by the setting or for want of room on the card).
    slower = 2.0 if not getattr(backend, "rich", False) and getattr(backend, "cpu_only", False) is True else 1.0
    timeout_s = llm.timeout_s * slower
    budget_s = max(llm.budget_s, llm.timeout_s) * slower  # (a budget shorter than one call would cut every call short)
    if getattr(backend, "rich", False):  # the cloud: the call's time is shared out among its services
        timeout_s = max(timeout_s, 8.0 if isinstance(backend, ChatGPTBackend) else cfg.cloud.timeout_s)
        budget_s = max(budget_s, timeout_s)
    if backend is not None and llm.mode != "off":
        interpreter = LlmInterpreter(backend, mode=llm.mode, timeout_s=timeout_s,
                                     max_attempts=llm.max_attempts, budget_s=budget_s, patience_s=llm.patience_s)
    if backend is not None and llm.phrasing:
        phraser = LlmPhraser(backend, timeout_s=timeout_s, max_attempts=llm.max_attempts, budget_s=budget_s,
                             beyond_facts=llm.beyond_facts,
                             patience_s=llm.patience_s)
    engine = AtcEngine(engine_config(cfg.flight, cfg.atc, own_traffic=cfg.traffic.enabled and not static_traffic_only(cfg)), interpreter=interpreter, phraser=phraser)
    from localtc.languages import radio_language

    engine.cfg.radio_language = radio_language(cfg)  # called in your language, ATC answers in it
    engine.cfg.await_transcripts = cfg.voice.enabled  # ATC waits for each spoken transmission's transcript
    engine.cfg.gate_radius_m = cfg.session.gate_radius_m
    # The airports' real gate names, from OpenStreetMap (cached; fetched in the background). LOCALTC_REAL_GATES=""
    # turns it off whatever the settings say (the tests: no network, the same gates on every machine).
    if cfg.atc.real_gates and os.environ.get("LOCALTC_REAL_GATES", "1"):
        engine.gate_source = GateStore(data_dir() / "gates").get
    if cfg.tts.enabled:
        engine.cfg.speech_s_per_char = PIPER_S_PER_CHAR / cfg.tts.rate  # ATC waits for its own words to finish
    return engine


def is_xplane(session: SessionInfo) -> bool:
    return session.sim_product.startswith("X-Plane")


def airport_cache(session: SessionInfo) -> AirportCache:
    """The airports' layouts as the sim had them, one folder per sim: X-Plane's scenery isn't MSFS's."""
    from localtc.airports import default_cache_dir

    return AirportCache(default_cache_dir() / "xplane") if is_xplane(session) else AirportCache()


def make_source(cfg: Config) -> SimSource:
    if cfg.source.kind == "live":
        from localtc.sim_bridge.detect import make_live_source

        # MSFS's bridge, X-Plane's, or whichever is running ([live] sim)
        return make_live_source(cfg.live, cache_dir=data_dir())
    if not cfg.replay.path:
        raise ConfigError("replay.path is required when source.kind = 'replay'")
    return ReplaySource(
        cfg.replay.path,
        speed=cfg.replay.speed,
        start_at=cfg.replay.start_at,
        end_at=cfg.replay.end_at,
        loop=cfg.replay.loop,
        include_radio=cfg.replay.include_radio,
        # A live ATC engine re-creates ATC output (and the cabin crew theirs); replaying the recorded one would duplicate it.
        exclude_types=((*ATC_EVENT_TYPES, AtcTransmission) if cfg.atc.enabled else ())
        + ((CabinSpeech, CabinSound) if cfg.atc.enabled and cfg.cabin.enabled else ()),
    )


async def _started(source, stop: asyncio.Event | None):
    """The source's session once it has started, or None when ``stop`` was set first. It waits for a simulator as long as
    it takes, and Stop, or LocalTC closed, waited with it for 15 seconds."""
    starting = asyncio.ensure_future(source.start())
    stopped = asyncio.ensure_future(stop.wait() if stop is not None else asyncio.Event().wait())
    try:
        await asyncio.wait((starting, stopped), return_when=asyncio.FIRST_COMPLETED)
        return starting.result() if starting.done() else None
    finally:
        stopped.cancel()
        if not starting.done():
            starting.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await starting


async def run_session(
    cfg: Config,
    *,
    record: bool | None = None,
    on_event: Callable[[BusEvent], None] | None = None,
    stop: asyncio.Event | None = None,
    typed_input: bool = False,
    on_ready: Callable[["LiveSession"], None] | None = None,
) -> Path | None:
    """Run the source until it ends, ``stop`` is set, or the task is cancelled (Ctrl-C).

    Returns the recording directory if recording was enabled. With ``typed_input``,
    lines typed on stdin become pilot transmissions (``Transcript`` events). ``on_ready`` gets
    the running session's controls (the app uses them) once everything has started.
    """
    record = cfg.recorder.enabled if record is None else record
    source = make_source(cfg)
    if cfg.atc.own_radio:
        source = OwnRadio(source)  # LocalTC's radio as COM1; the aircraft's two left to VATSIM's or IVAO's client
        log.info("LocalTC's own radio: on (the aircraft's COM1 and COM2 are left alone)", extra=CONSOLE)
    session = await _started(source, stop)
    if session is None:  # (no flight: not counted as one, and its plan is kept)
        raise asyncio.CancelledError("stopped before there was a simulator")
    log.info("Source ready: %s %s %s", session.source_kind, session.sim_product, session.sim_version)

    bus = EventBus()
    recorder: Recorder | None = None
    consumers: list[asyncio.Task] = []
    pump_task: asyncio.Task | None = None
    backend = None
    typed_task: asyncio.Task | None = None
    voice = speaker = None
    traffic = None
    guide = None
    ground = None
    engine = atc_service = None
    online_store = None
    pm = None
    flight_log = None
    try:
        if record:
            recorder = Recorder.create(
                cfg.recorder.dir,
                session,
                config=msgspec.to_builtins(cfg),
                flush_interval=cfg.recorder.flush_interval_s,
                compress=cfg.recorder.compress,
            )
            await recorder.start()
            if isinstance(inner(source), ReplaySource):
                _copy_audio(inner(source), recorder)
            consumers.append(asyncio.create_task(recorder.consume(bus.subscribe())))
        if on_event is not None:
            consumers.append(asyncio.create_task(_dispatch(bus.subscribe(), on_event)))
        if session.source_kind == "live":
            consumers.append(asyncio.create_task(_cache_airports(bus.subscribe(AirportData), airport_cache(session))))
        flight_log = None
        if session.source_kind == "live" and cfg.logbook.enabled:
            from localtc.logbook import FlightLog

            flight_log = FlightLog(metrics=cfg.account.stats)
            consumers.append(asyncio.create_task(_dispatch(bus.subscribe(), flight_log.feed)))
            # The line written as the flight goes, so the app closed (or killed) mid-flight still leaves it.
            consumers.append(asyncio.create_task(_keep_saving(
                bus, lambda: _save_flight(flight_log, engine, recorder.session_dir if recorder else None, quiet=True))))
        if cfg.atc.enabled:
            from localtc.airports import load_airport_dir
            from localtc.atc_core.service import AtcService

            backend = await language_model(cfg, source)
            engine = build_engine(cfg, backend)
            for directory in cfg.atc.airport_dirs:
                for airport in load_airport_dir(directory):
                    engine.handle(AirportData(t=0.0, airport=airport))
            copilot = None
            from localtc.flightdeck import FlightDeck

            deck = FlightDeck()  # the radio copilot and the intercom copilot work from the same one
            if cfg.copilot.mode != "off":
                from localtc.copilot import Copilot

                copilot = Copilot(engine, mode=cfg.copilot.mode, delay_s=(cfg.copilot.delay_min_s, cfg.copilot.delay_max_s),
                                  deck=deck)
                log.info("Copilot: %s", "reads back and changes frequencies" if cfg.copilot.mode == "assist"
                         else "works the radio for the whole flight", extra=CONSOLE)
            atc_service = AtcService(engine, bus, source, airport_cache(session), copilot=copilot)
            atc_service.deck = deck
            if session.source_kind == "live" and os.environ.get("LOCALTC_METAR", "1"):
                from localtc.metar_data import AtisStore, MetarStore, PirepStore

                # The departure's and destination's real METARs and ATIS, as [atc] atis_source uses them.
                if cfg.atc.atis_source in ("real", "hybrid"):
                    atc_service.weather_source = MetarStore().get
                    atc_service.atis_source = AtisStore().get
                    engine.real_weather_coming = True
                atc_service.pirep_source = PirepStore().get  # the ride reports ATC gives (atc_core/rides.py)
            if session.source_kind == "live" and engine.cfg.online_network:
                from localtc.online import OnlineStore

                # The online network's controllers ([atc] online_network), looked up each minute.
                online_store = OnlineStore(engine.cfg.online_network)
                atc_service.online_source = online_store.get
                log.info("Online ATC: %s, LocalTC's ATC quiet on its controllers' frequencies",
                         engine.cfg.online_network.upper(), extra=CONSOLE)
            consumers.append(asyncio.create_task(atc_service.run()))
            cabin = None
            if cfg.cabin.enabled:  # the cabin crew: the announcements, the service, "cabin, ..." on the intercom
                from localtc.crew.cabin import CabinCrew
                from localtc.crew.cabin_service import CabinService
                from localtc.languages import language as crew_language

                # The same crew for the same flight that day: LocalTC started again mid-flight isn't a new crew
                # ("of course crew started over, new crew, pretending like we just took off")
                day = time.strftime("%Y%m%d", time.gmtime())
                flight_seed = zlib.crc32(f"{cfg.flight.callsign}|{day}".encode()) % 100000 if cfg.flight.callsign \
                    else int(time.time()) % 100000
                cabin = CabinCrew(cabin_settings(cfg), lambda: cabin_facts(engine, cfg), seed=flight_seed)
                cabin.remember(data_dir() / "crew" / "cabin_said.json")
                cabin.llm_mode = cfg.cabin.llm
                cabin.backend = cabin_model(cfg, backend)  # in their own words: a cloud model only
                if cabin.backend is None and backend is not None and cfg.cabin.llm != "scripted":
                    # The local model only: it answers what the script has no answer to ("how are you doing?" got "Sorry,
                    # say again?"), the announcements and the rest staying the script's (too slow on the CPU for those)
                    cabin.backend, cabin.llm_mode = backend, "semi"
                if (spoken := crew_language(cfg.crew.language)) is not None:  # talking with the captain in the captain's language
                    cabin.talks_in, cabin.language_name = spoken.code, spoken.english
                cabin.model_wait_s = max(cfg.crew.timeout_s, cfg.cloud.timeout_s)
                consumers.append(asyncio.create_task(CabinService(cabin, bus, intercom=not cfg.crew.enabled,
                                                                  source=source).run()))
            turnaround = start_turnaround(cfg, engine, bus, consumers) if session.source_kind == "live" else None
            if cabin is not None:
                cabin.turnaround = turnaround
                cabin.critical = lambda: "emergency" in engine.state.flags
            # The ramp: their frequency, and "ramp, ..." on the intercom. Not with X-Plane: its ground services (Better
            # Pushback, SAM ...) aren't GSX, and GSX installed for MSFS on the same PC would be asked for nothing there.
            if cfg.ground.enabled and session.source_kind == "live" and not is_xplane(session):
                ground = start_ground(cfg, engine, source, bus, backend, lambda: cabin)
                if ground is not None:
                    ground.crew.turnaround = turnaround
                    engine.ramp_mhz = RAMP_MHZ
                    if cabin is not None:
                        cabin.ground_call = ground.crew.called_by_cabin
                        cabin.ground_hurry = ground.crew.hurry_by_cabin
                    consumers.append(asyncio.create_task(ground.run()))
            if cfg.crew.enabled:  # the copilot on the intercom: hears the pilot, works the aircraft
                from localtc.crew.pm import PilotMonitoring
                from localtc.crew.profiles import load_all
                from localtc.crew.service import CrewService

                from localtc.crew.model import CrewModel
                from localtc.crew.personalities import get as copilot_personality

                crew_backend = copilot_model(cfg, backend)
                from localtc.llm.chatgpt_plan import ChatGPTBackend

                on_cpu = not getattr(crew_backend, "rich", False) and getattr(crew_backend, "cpu_only", False) is True
                crew_wait = max(cfg.crew.timeout_s * (2.0 if on_cpu else 1.0),
                                12.0 if isinstance(crew_backend, ChatGPTBackend) else
                                cfg.cloud.timeout_s if getattr(crew_backend, "rich", False) else 0.0)
                crew_model = (CrewModel(crew_backend, mode="off" if cfg.crew.llm == "off" else cfg.crew.mode,
                                        timeout_s=crew_wait,
                                        patience_s=max(cfg.crew.patience_s, crew_wait), beyond_facts=cfg.crew.beyond_facts,
                                        language=cfg.crew.language)
                              if crew_backend is not None and cfg.crew.llm != "off" and cfg.crew.mode != "off" else None)
                if crew_model is not None:
                    log.info("Copilot's language model: %s, %s", "the cloud" if getattr(crew_backend, "rich", False)
                             else crew_backend.model, crew_model.mode.replace("_", " "))
                service = atc_service
                pm = PilotMonitoring(engine, profiles=load_all(data_dir() / "profiles",
                                                               sim="xplane" if is_xplane(session) else "msfs"),
                                     model=crew_model,
                                     checklists=checklist_library(), checklist_setting=cfg.crew.checklists,
                                     checklist_mode=cfg.crew.checklist_mode, callouts=cfg.crew.callouts,
                                     talks_first=cfg.crew.talks_first,
                                     verbosity=cfg.crew.verbosity, hands=cfg.crew.hands, perf=cfg.flight.perf,
                                     plan_source=cfg.flight.plan_source, alternate=cfg.flight.alternate,
                                     repeat_atc=cfg.crew.repeat_atc, deck=deck, personality=cfg.crew.personality,
                                     language=cfg.crew.language,
                                     voice_sex=copilot_personality(cfg.crew.personality).voice_sex(cfg.crew.voice_sex),
                                     radio_mode=lambda: service.copilot.mode if service.copilot is not None else "off")
                if ground is not None:
                    ground.as_read = pm.as_read  # (the FSLabs's brake lever: the sim's variable doesn't follow it)
                crew = CrewService(pm, bus, source, cabin=cabin, ground=ground)
                consumers.append(asyncio.create_task(crew.run()))
        if cfg.traffic.enabled and session.source_kind == "live" and not is_xplane(session):
            # (the live flights are now: not a replay's. X-Plane's traffic is its own, or a plugin's: LocalTC's needs one)
            traffic = start_traffic(cfg, engine if cfg.atc.enabled else None, source, bus)
            consumers.append(asyncio.create_task(traffic.run()))
        if cfg.atc.enabled and session.source_kind == "live":
            from localtc.taxi_guidance import TaxiGuidance

            guide = TaxiGuidance(engine, source, bus, enabled=cfg.atc.taxi_guide)
            consumers.append(asyncio.create_task(guide.run()))
            if cfg.atc.taxi_guide and not is_xplane(session):  # (the arrows are an MSFS package)
                from localtc import simpkg

                # (connected: the sim's running. Put in where it's missing; an update waits for the sim closed)
                await asyncio.to_thread(simpkg.install, sim_running=True)
        if session.source_kind == "live" and (cfg.ops.terrain or cfg.ops.restrictions or cfg.ops.weather):
            consumers.append(asyncio.create_task(start_ops(cfg, engine if cfg.atc.enabled else None, bus).run()))
        speaker = await start_tts(cfg, bus) if cfg.tts.enabled and cfg.atc.enabled else None
        if speaker is not None:
            consumers.append(asyncio.create_task(speaker.service.run()))
            # (The voices take as long to make as to say with the sim on every core: what's known early is made early)
            engine.voices_behind = speaker.service.behind
            engine.said_ahead = speaker.service.ahead
            engine.copilot_ahead = lambda text: speaker.service.ahead(
                Transcript(t=0.0, text=text, source="copilot", language=getattr(engine, "radio_language", "")))
        voice = None
        if cfg.voice.enabled:
            voice = await start_voice(cfg, bus, source, recorder, engine if cfg.atc.enabled else None)
            consumers.append(asyncio.create_task(voice.service.run()))
            if speaker is not None:  # you on the radio in your headset while you talk (at the mixer's sidetone volume)
                from localtc.tts.player import Sidetone

                speaker.service.sidetone = Sidetone(speaker.player)
                voice.capture.on_block = speaker.service.sidetone.feed
        enter_ptt = voice.service if voice is not None and cfg.voice.ptt == "enter" else None
        typed_task = (asyncio.create_task(_typed_transmissions(bus, source, ptt=enter_ptt))
                      if (typed_input or enter_ptt) else None)

        arrived: asyncio.Event | None = None
        if cfg.atc.enabled and cfg.session.auto_stop_at_gate and (session.source_kind == "live" or cfg.session.auto_stop_in_replay):
            arrived = asyncio.Event()
            consumers.append(asyncio.create_task(_stop_at_gate(bus.subscribe(FlightArrived), arrived, cfg.session.auto_stop_delay_s)))
        if cfg.atc.enabled and isinstance(source, OwnRadio):
            from localtc.own_radio import follow_handoffs
            from localtc.sim_api import ReadbackEvaluated

            consumers.append(asyncio.create_task(follow_handoffs(source, engine, atc_service, bus.subscribe(ReadbackEvaluated))))
        pump_task = asyncio.create_task(pump(source, bus))
        if on_ready is not None:
            on_ready(LiveSession(cfg=cfg, bus=bus, source=source, session=session, engine=engine, atc=atc_service,
                                 voice=voice, speaker=speaker, recording=recorder.session_dir if recorder else None,
                                 crew=pm, traffic=traffic, guide=guide, ground=ground, online_store=online_store))
        waits = [asyncio.create_task(e.wait()) for e in (stop, arrived) if e is not None]
        await asyncio.wait({pump_task, *waits}, return_when=asyncio.FIRST_COMPLETED)
        for task in waits:
            task.cancel()
    finally:
        try:
            if traffic is not None:
                with suppress(Exception):
                    await asyncio.wait_for(traffic.close(), timeout=2.0)  # LocalTC's copies out before the sim goes
            if guide is not None:
                with suppress(Exception):
                    await asyncio.wait_for(guide.close(), timeout=2.0)
            if backend is not None and hasattr(backend, "stop_keeping"):
                # The flight's over: the model stays loaded as long as the pilot's setting says, not ours.
                threading.Thread(target=backend.stop_keeping, args=(cfg.llm.keep_alive,), name="llm-release", daemon=True).start()
            await source.stop()
            if pump_task is not None and not pump_task.done():
                with suppress(asyncio.CancelledError, TimeoutError):
                    await asyncio.wait_for(pump_task, timeout=2.0)
            if typed_task is not None:
                typed_task.cancel()  # its thread may sit in readline(); don't wait for another Enter
            if voice is not None:
                voice.close()
            if speaker is not None:
                speaker.close()
            bus.close()
            await _ended(consumers)
            if recorder is not None:
                await recorder.close()
                log.info("Recording saved to %s", recorder.session_dir)
        finally:  # whatever happened above (the app gave up waiting and cancelled it): the flight's in the logbook
            if flight_log is not None:
                _save_flight(flight_log, engine, recorder.session_dir if recorder else None)
    return recorder.session_dir if recorder else None


CONSUMERS_END_S = 5.0  # after the bus closes, each part of the session has this long to finish its work
SAVE_EVERY_S = 60.0  # the flight's logbook line written this often as it goes


async def _ended(tasks: list[asyncio.Task]) -> None:
    """The session's parts ended (the bus is closed, so each finishes); one still going after ``CONSUMERS_END_S`` is
    cancelled, so the end of the flight never waits on it."""
    if not tasks:
        return
    _, pending = await asyncio.wait(tasks, timeout=CONSUMERS_END_S)
    for task in pending:
        log.warning("%s didn't end with the flight: stopped", getattr(task.get_coro(), "__qualname__", task.get_name()))
        task.cancel()
    for task in tasks:
        if task.done() and not task.cancelled() and (exc := task.exception()) is not None:
            log.error("%s failed during the flight", getattr(task.get_coro(), "__qualname__", task.get_name()), exc_info=exc)
    await asyncio.gather(*tasks, return_exceptions=True)


async def _keep_saving(bus: EventBus, save: Callable[[], None]) -> None:
    """``save`` every ``SAVE_EVERY_S`` (wall time) until the bus closes."""
    due = time.monotonic() + SAVE_EVERY_S
    while not bus.closed:
        await asyncio.sleep(1.0)
        if not bus.closed and time.monotonic() >= due:
            due = time.monotonic() + SAVE_EVERY_S
            save()


async def _stop_at_gate(events: Subscription, arrived: asyncio.Event, delay_s: float) -> None:
    """Sets ``arrived`` (the session then ends) once ATC sees the aircraft parked at a gate at the destination, after
    ``delay_s`` for ATC's last words. Once: the session is over after it."""
    async for event in events:
        if isinstance(event, FlightArrived):
            log.info("Arrived: %s at %s. The flight stops in %.0f s (Settings → ATC → Stop the flight at the gate).",
                     event.gate, event.airport, delay_s, extra=CONSOLE)
            await asyncio.sleep(delay_s)
            arrived.set()
            return


def _save_flight(flight_log, engine: object | None, recording: Path | None = None, *, quiet: bool = False) -> None:
    """The flight's line in the logbook, if it went anywhere (``quiet``: the line so far, written again later). A
    failure here must not lose the session."""
    from localtc.logbook import Logbook

    try:
        record = flight_log.finish(engine)
        if record is not None:
            record.recording = str(recording.resolve()) if recording is not None else ""
            Logbook().add(record)
            if not quiet:
                log.info("Logbook: %s %s -> %s", record.callsign, record.origin or "?", record.destination or "?")
    except Exception:
        log.exception("Couldn't write the logbook")


@dataclass
class LiveSession:
    """A running session's controls, for the app: everything it can do while a flight is on."""

    cfg: Config
    bus: EventBus
    source: SimSource
    session: SessionInfo
    engine: object | None = None  # AtcEngine
    atc: object | None = None  # AtcService
    voice: "VoiceInput | None" = None
    speaker: "VoiceOutput | None" = None
    recording: Path | None = None
    crew: object | None = None  # crew.pm.PilotMonitoring
    traffic: object | None = None  # traffic.service.TrafficService (None when off)
    guide: object | None = None  # taxi_guidance.TaxiGuidance
    ground: object | None = None  # ground.service.GroundService (None when off)
    online_store: object | None = None  # online.OnlineStore: the network's controllers and pilots (None: no network)

    def now(self) -> float:
        return self.source.clock.now()

    def say(self, text: str, radio: int = 1) -> None:
        """A typed pilot transmission on COM1 (or COM2)."""
        if text.strip():
            self.bus.publish(Transcript(t=self.now(), text=text.strip(), radio=2 if radio == 2 else 1, source="typed"))

    def set_online_network(self, network: str) -> None:
        """Only LocalTC (""), VATSIM or IVAO hybrid, changed in flight: from now on, nothing restarted."""
        if self.atc is None:
            return
        source = None
        self.online_store = None
        if network and self.session.source_kind == "live":
            from localtc.online import OnlineStore

            self.online_store = OnlineStore(network)
            source = self.online_store.get
        self.atc.set_online(network, source, self.now())
        log.info("Online ATC: %s from now", network.upper() if network else "LocalTC only")

    def file_plan(self, plan) -> None:
        """A flight plan filed with the flight under way: ATC clears the flight with it from now on (a clearance
        already given stands), and the copilot has its numbers."""
        from localtc.flightplan import apply_plan

        flight = msgspec.convert(msgspec.to_builtins(self.cfg.flight), FlightConfig)
        apply_plan(plan, flight)
        self.cfg.flight = flight
        if self.engine is not None:
            self.engine.file_plan(engine_config(flight, self.cfg.atc, own_traffic=self.cfg.traffic.enabled and not static_traffic_only(self.cfg)))
        if self.crew is not None:
            self.crew.file_plan(flight.perf, flight.plan_source, flight.alternate)
        self.note(f"Flight plan filed: {plan.summary()}")

    def say_crew(self, text: str, to: str = "") -> None:
        """Typed to the copilot (``to`` "cabin": the cabin crew), as if said on the intercom."""
        if text.strip():
            self.bus.publish(IntercomHeard(t=self.now(), text=text.strip(), source="typed", to=to))

    def note(self, text: str) -> None:
        self.bus.publish(SessionNote(t=self.now(), text=text))

    def ptt(self, down: bool, radio: int = 1) -> bool:
        """Push-to-talk from the app's button (``radio`` 0: the intercom button, -1: the cabin's). False without voice
        input."""
        if self.voice is None:
            return False
        (self.voice.service.press if down else self.voice.service.release)(radio)
        return True

    async def tune(self, mhz: float, radio: int = 1) -> None:
        from localtc.atc_core.facilities import channel_khz

        await self.source.send(SetComFrequency(hz=channel_khz(mhz) * 1000, radio=radio))

    async def select_radio(self, radio: int) -> None:
        """Transmit on this COM, as the aircraft's own selector would."""
        await self.source.send(SelectRadio(radio=radio))

    async def request_airport(self, icao: str) -> None:
        await self.source.send(RequestAirportData(icao=icao.upper()))

    def set_copilot(self, mode: str) -> bool:
        """"off", "assist" or "full", mid-flight. The copilot picks up from where the flight is."""
        if self.atc is None or self.engine is None:
            return False
        deck = getattr(self.atc, "deck", None)
        if mode == "off":
            self.atc.copilot = None
            if deck is not None:
                deck.set_radio_mode("off", deck.t)  # what it had queued goes with it
            return True
        from localtc.copilot import Copilot

        current = self.atc.copilot or getattr(self, "_copilot", None)
        if current is None:
            c = self.cfg.copilot
            current = Copilot(self.engine, mode=mode, delay_s=(c.delay_min_s, c.delay_max_s), deck=deck)
        current.mode = mode
        self._copilot = current
        self.atc.copilot = current
        return True

    @property
    def copilot_mode(self) -> str:
        copilot = getattr(self.atc, "copilot", None)
        return copilot.mode if copilot is not None else "off"

    def mute(self, muted: bool) -> None:
        """ATC's voice off (text only) or back on."""
        if self.speaker is not None:
            self.speaker.player.volume = 0.0 if muted else self.cfg.tts.volume


async def _typed_transmissions(bus: EventBus, source: SimSource, stdin=None, *, ptt=None) -> None:
    """Each line typed on stdin is a pilot transmission on COM1. With ``ptt`` (voice with ptt = "enter"), an
    empty line starts and ends a spoken transmission instead."""
    import sys

    stdin = stdin or sys.stdin
    if ptt is not None:
        print("\n>>> Press Enter to start talking and Enter again to stop (or type a transmission).\n"
              ">>> Tune COM1 first: its line shows which ATC facility answers there.\n", flush=True)
    else:
        print(
            "\n>>> Type a pilot transmission and press Enter (sent on COM1). Tune COM1 first:\n"
            ">>> its line shows which ATC facility answers on that frequency.\n",
            flush=True,
        )
    talking = False
    while True:
        line = await asyncio.to_thread(stdin.readline)
        if not line:
            return
        if text := line.strip():
            bus.publish(Transcript(t=source.clock.now(), text=text, source="typed"))
        elif ptt is not None:
            talking = not talking
            (ptt.press if talking else ptt.release)()
            print(">>> talking... (Enter to stop)" if talking else ">>> sent", flush=True)


@dataclass
class VoiceOutput:
    service: object
    player: object

    def close(self) -> None:
        if getattr(self.service, "sidetone", None) is not None:
            self.service.sidetone.close()
        self.player.close()


def cabin_settings(cfg: Config):
    """[cabin] as the cabin crew take it."""
    from localtc.languages import radio_language
    from localtc.crew.cabin import CabinSettings

    c = cfg.cabin
    return CabinSettings(crew=c.crew, incidents=c.incidents, announcements=c.announcements, safety_demo=c.safety_demo, service=c.service,
                         chime=c.chime, boarding_music=c.boarding_music,
                         english_too=c.english_too, interphone=c.interphone, captain=c.captain,
                         repeat_in=radio_language(cfg))


def cabin_facts(engine, cfg: Config):
    """What the cabin crew are told about the flight: the engine's flight (callsign, airports, aircraft) and the
    plan's time."""
    from localtc.crew.cabin import Facts

    flight = engine.state.flight
    cache = AirportCache()

    def where(icao: str | None) -> tuple[float | None, float | None]:
        if not icao:
            return None, None
        geo = engine.geometry(icao)
        airport = geo.airport if geo is not None else cache.get(icao)
        return (airport.lat, airport.lon) if airport is not None else (None, None)

    origin, dest = flight.origin or cfg.flight.origin, flight.destination or cfg.flight.destination
    dest_lat, dest_lon = where(dest)
    origin_lat, origin_lon = where(origin)
    planned = max((f.time_s for f in cfg.flight.fixes), default=0)
    return Facts(callsign=flight.callsign.ident if flight.callsign else (cfg.flight.callsign or ""),
                 origin=origin or "", destination=dest or "", aircraft=flight.aircraft_type or "",
                 dest_lat=dest_lat, dest_lon=dest_lon, origin_lat=origin_lat, origin_lon=origin_lon,
                 planned_s=float(planned), cruise_ft=flight.cruise_ft or cfg.flight.cruise_ft or 0,
                 sched_out_s=cfg.flight.perf.sched_out_s, pax=cfg.flight.perf.pax)


def _destination_place(engine) -> str:
    """Where the flight's going, as the ground crew would say it: the city ("Sint Maarten", "Chicago"), else the
    airport's name; "" with no destination."""
    from localtc.airports.world import world_airport

    icao = (engine.state.flight.destination or "").upper()
    if not icao:
        return ""
    known = world_airport(icao)
    return (known.city or known.name) if known is not None else ""


def _airline_name(engine) -> str:
    """The flight's airline by name, for the ground crew to pick its handler: "Delta", not a callsign."""
    from localtc.crew.cabin_data import airline_of

    callsign = engine.state.flight.callsign
    if callsign is None:
        return ""
    code, known = airline_of(callsign.ident)
    # Every name GSX's handlers might go by: the airline's, the callsign's word, its ICAO and IATA codes
    names = [known.name if known is not None else "", callsign.telephony if callsign.is_airline else "",
             callsign.ident[:3] if callsign.is_airline else "", getattr(known, "iata", "") if known is not None else ""]
    return "|".join(dict.fromkeys(n for n in names if n))


def copilot_locale(personality: str, language_code: str) -> str:
    """The copilot's English: its personality's ("en-GB"), else that of the language it talks with you in (a German
    copilot's callouts in German-accented English), else none in particular."""
    from localtc.languages import language

    lang = language(language_code)
    return personality or (lang.locale if lang is not None else "")


def voice_chain(cfg: Config, piper: object | None):
    """The voices in fallback order: the voice library (Kokoro), then Piper (when loaded)."""
    from localtc.tts.providers import PiperVoices, VoiceChain
    from localtc.tts.voices import default_voices_dir

    t = cfg.tts
    voices_dir = Path(t.voices_dir) if t.voices_dir else default_voices_dir()
    providers: list = []
    if t.provider == "library" and not t.light:
        from localtc.tts.kokoro import KokoroVoices

        kokoro = KokoroVoices(voices_dir, model=t.kokoro_model, rate=t.rate, threads=t.kokoro_threads)
        kokoro.casting.remember(data_dir() / "voices_cast.json")  # each controller the same voice flight after flight
        providers.append(kokoro)
    if piper is not None:
        providers.append(PiperVoices(piper, voices_dir=voices_dir))
    return VoiceChain(providers, timeout_s=t.timeout_s) if providers else None


def _warm_language(chain, code: str, sex: str) -> None:
    """The Piper voices of the language spoken loaded at the start, not at their first line: loading took 8 s, the line
    ran out of time for it, and Piper was rested for 30 s. The copilot's first."""
    from localtc.languages import language

    if (lang := language(code)) is None:
        return
    want = "F" if sex == "female" else "M"
    for p in chain.providers:
        if p.id != "piper":
            continue
        for voice in dict.fromkeys((lang.voice_for(want)[0], *lang.voices)):
            try:
                p.voice_of(code, want, voice)
            except Exception as exc:  # noqa: BLE001 - downloading, or none for the language: as at the line itself
                log.info("The %s voices aren't loaded yet (%s)", code, exc)
                return


def _warm_kokoro(chain) -> None:
    """Kokoro loaded and run once before the first line (half a second, then each line is quicker)."""
    from localtc.tts.persona import persona_for

    for p in chain.providers:
        if p.id == "kokoro" and not p.ready():
            try:
                p.load()
                p.synthesize("Radio check.", persona_for("warm up"))
                p.casting.forget("warm up")
                p.casting.given.clear()
                p.casting.taken.clear()
            except Exception as exc:  # noqa: BLE001 - it's skipped, Piper speaks
                log.warning("Kokoro unavailable (%s): Piper speaks", exc)


async def start_tts(cfg: Config, bus: EventBus) -> VoiceOutput | None:
    """The voices (tts.providers: the one chosen, falling back to Kokoro and Piper), the radio effect and the
    speakers. Never fails the session: without them ATC is text only."""
    t = cfg.tts
    try:
        from localtc.tts.player import AudioPlayer
        from localtc.tts.service import VoiceOut
        from localtc.tts.synth import PiperSynth
        from localtc.tts.voices import download, installed
    except ImportError as exc:
        log.warning("ATC voice unavailable (%s): text only. Reinstall with the installer, or pip install piper-tts", exc)
        return None
    voices_dir = Path(t.voices_dir) if t.voices_dir else None
    synth = None
    try:
        if not installed(t.voice, voices_dir):
            log.info("Downloading ATC voice %s (about 80 MB, once) ...", t.voice, extra=CONSOLE)
        voice_file = await asyncio.to_thread(download, t.voice, voices_dir)
        synth = await asyncio.to_thread(PiperSynth, voice_file, rate=t.rate)
    except Exception as exc:  # no network for the first download, a broken voice file
        log.warning("Piper unavailable (%s)", exc)
    chain = await asyncio.to_thread(voice_chain, cfg, synth)
    if chain is None:
        log.warning("ATC voice unavailable: text only")
        return None
    try:
        player = AudioPlayer(t.output_device or None, volume=t.volume, mix=cfg.mixer.gains())
    except Exception as exc:  # a bad device name
        log.warning("ATC voice unavailable (%s): text only", exc)
        return None
    await asyncio.to_thread(_warm_kokoro, chain)
    for row in chain.status():
        if row["order"] == 0 and not row["ready"]:
            log.info("%s can't speak (%s): the next voice will", row["name"], row["why"], extra=CONSOLE)
    log.info("ATC voice: %s through %s", " > ".join(p.name for p in chain.providers), player.name, extra=CONSOLE)
    from localtc.crew.personalities import get as copilot_personality
    from localtc.tts.voices import crew_speaker

    who = copilot_personality(cfg.crew.personality)  # the copilot's voice: its personality's, or the setting's
    voice_sex, voice_pick = who.voice_sex(cfg.crew.voice_sex), who.voice_pick(cfg.crew.voice_pick)
    from localtc.languages import language, radio_language

    spoken = language(cfg.crew.language) or language(radio_language(cfg))
    if spoken is not None:
        threading.Thread(target=_warm_language, args=(chain, spoken.code, voice_sex), daemon=True,
                         name="piper-language").start()
    copilot_voice = crew_speaker(voice_sex, voice_pick, synth.speakers, t.voice) if synth else None
    sex = {"female": "F", "male": "M"}.get(voice_sex, "")
    service = VoiceOut(bus, chain, player, effect=t.radio_effect, static=t.static, atis=t.atis, copilot=t.copilot,
                       crew_speaker=copilot_voice, crew_sex=sex, crew_pick=voice_pick, crew_pace=1 / who.length,
                       crew_expressive=None if who.neutral else who.expressive, crew_locale=copilot_locale(who.locale, cfg.crew.language),
                       crew_language=cfg.crew.language,
                       shift=cfg.atc.shift if cfg.atc.personalities else 0, regional=t.regional)
    return VoiceOutput(service, player)


@dataclass
class VoiceInput:
    service: object
    capture: object
    ptt: object | None = None
    intercom: object | None = None  # the intercom key's listener
    cabin: object | None = None  # the cabin's key's listener
    buttons: object | None = None  # joystick buttons for either

    def close(self) -> None:
        for listener in (self.ptt, self.intercom, self.cabin, self.buttons):
            if listener is not None:
                listener.stop()
        self.capture.close()


WHISPER_CARD_WAIT_S = 90.0  # the graphics card's first words (loading included): longer than this, the CPU


async def warm_whisper(transcriber, wait_s: float | None = None) -> float:
    """Whisper loaded and run once, on a thread of its own that can't keep the app from closing. On the graphics card
    it has ``WHISPER_CARD_WAIT_S``: a flight restarted to apply a setting hung at "Loading Whisper" there (the card's
    first words never came back), and only closing the app and waiting got it going. Past that, the CPU for the rest of
    this run, and the flight starts."""
    wait_s = WHISPER_CARD_WAIT_S if wait_s is None else wait_s
    loop = asyncio.get_running_loop()

    def run(step=None) -> "asyncio.Future[float]":
        done: asyncio.Future[float] = loop.create_future()

        def work() -> None:
            try:
                seconds = (step or transcriber.warm_up)()
                result = lambda: done.done() or done.set_result(seconds)  # noqa: E731
            except BaseException as exc:  # noqa: BLE001 - handed to the flight's start
                failed = exc  # (``exc`` is gone by the time it's called: the flight waited for words that never came)
                result = lambda: done.done() or done.set_exception(failed)  # noqa: E731
            try:
                loop.call_soon_threadsafe(result)
            except RuntimeError:
                pass  # the flight gave up on it long ago (the CPU took over) and has ended: nobody is waiting

        threading.Thread(target=work, name="localtc-whisper-warm-up", daemon=True).start()
        return done

    if transcriber.choice.device not in ("cuda", "mps"):
        return await run()
    # The model downloaded and loaded first, however long that takes: only the card's first words are timed. A first
    # start that downloaded the model, or a slow card loading it, was over the 90 s and put on the CPU every time
    # ("the startup always says Whisper isn't on the graphics card, and it settles on the CPU").
    loaded_in = 0.0
    if hasattr(transcriber, "load"):
        def load() -> float:
            started = time.monotonic()
            transcriber.load()
            return time.monotonic() - started

        loaded_in = await run(load)
        if transcriber.choice.device not in ("cuda", "mps"):
            return loaded_in + await run()  # (the card failed loading it: the CPU's own already)
    try:
        return loaded_in + await asyncio.wait_for(asyncio.shield(run()), wait_s)
    except asyncio.TimeoutError:
        transcriber.to_cpu(f"no words from it in {wait_s:.0f} s")
        log.warning("Whisper on the graphics card didn't answer in %.0f s: the CPU for this flight (restart the app to "
                    "try the card again)", wait_s, extra=CONSOLE)
        return loaded_in + await run()


def card_memory() -> tuple[int, int] | None:
    """The graphics card's memory now, (free, total) bytes, for Whisper's room check; None when it can't be told."""
    from localtc.llm import vram

    found = vram.card()
    return (found.free, found.total) if found is not None else None


def whisper_yields_to_sim() -> None:
    """Whisper on the graphics card: this process's work there below the sim's (as Ollama's is), so a call heard
    fills the gaps between the sim's frames rather than holding them up. Windows only; never fails."""
    from localtc.llm import priority

    try:
        if priority.lower(os.getpid(), cpu=False):
            log.info("Whisper's work on the graphics card below the sim's")
    except Exception as exc:  # noqa: BLE001 - a precaution
        log.debug("Couldn't lower Whisper's priority on the graphics card: %s", exc)


async def start_voice(cfg: Config, bus: EventBus, source: SimSource, recorder, engine) -> VoiceInput:
    """Microphone, Whisper and the push-to-talk switch for a session."""
    from localtc.stt.audio import AudioCapture
    from localtc.stt.service import VoiceService
    from localtc.stt.whisper import WhisperTranscriber

    from localtc.languages import language, radio_language
    from localtc.models import radio_model, whisper_model

    v = cfg.voice
    talked = language(cfg.crew.language) if cfg.crew.enabled else None  # the copilot talked to in another language
    on_radio = radio_language(cfg)  # ATC called in your language answers in it
    multilingual = talked is not None or bool(on_radio)
    memory = card_memory if v.card_check else None
    transcriber = WhisperTranscriber(radio_model(cfg) if multilingual else v.model, device=v.device,
                                     compute_type=v.compute_type, models_dir=v.models_dir or None, beam_size=v.beam_size,
                                     card_memory=memory)
    talked_to = transcriber
    if multilingual and whisper_model(cfg) != radio_model(cfg):  # your language: a model of its own
        talked_to = WhisperTranscriber(whisper_model(cfg), device=v.device, compute_type=v.compute_type,
                                       models_dir=v.models_dir or None, beam_size=v.beam_size, card_memory=memory)
        log.info("Loading %s ...", talked_to.description, extra=CONSOLE)
        await warm_whisper(talked_to)
    log.info("Loading %s ...", transcriber.description, extra=CONSOLE)
    seconds = await warm_whisper(transcriber)
    log.info("%s ready (%.1f s)", transcriber.description, seconds, extra=CONSOLE)
    if "cuda" in (transcriber.choice.device, talked_to.choice.device):
        whisper_yields_to_sim()
    if v.device == "cuda" and transcriber.choice.device != "cuda":
        # The graphics card picked, and Whisper on the CPU: said why, where the pilot reads it ("the settings say the
        # card, and it settles on the CPU" was all a pilot could tell).
        from localtc.stt.whisper import card_failed, cuda_libraries

        why = "its graphics card part isn't installed (Settings, AI & models, Models: \"Whisper on your " \
            "graphics card\", Download)" \
            if not cuda_libraries() else f"the graphics card failed it ({card_failed() or 'no NVIDIA card found'})"
        log.warning("Whisper is on the CPU, not the graphics card: %s", why, extra=CONSOLE)
    if v.device == "metal" and transcriber.choice.device != "mps":
        from localtc.stt.whisper import card_failed

        log.warning("Whisper is on the CPU, not the Apple GPU: %s", card_failed() or "this computer hasn't one it can use",
                    extra=CONSOLE)
    if transcriber.stand_in_for:
        log.warning("Whisper %s couldn't be downloaded (no connection to Hugging Face or its mirror): using Whisper "
                    "%s, already on this PC, for this flight", transcriber.stand_in_for, transcriber.choice.model,
                    extra=CONSOLE)
    if sys.platform == "darwin":
        from localtc.stt import permissions

        await asyncio.to_thread(permissions.ask_microphone)
    capture = AudioCapture(v.input_device or None, pre_roll_s=v.pre_roll_ms / 1000, gain=cfg.mixer.mic_gain)
    capture.start()
    log.info("Microphone: %s%s", capture.name, "" if v.input_device else " (the system default input)", extra=CONSOLE)
    hints = None
    if engine is not None:
        from localtc.sim_api.ramp import on_ramp
        from localtc.stt.vocabulary import VocabularyHints
        from localtc.voice import flight_hints

        # (On the ramp's frequency, the ramp's words: ATC's names and numbers there only make it hear them.)
        ramp = VocabularyHints(style=RAMP_STYLE)
        hints = lambda: ramp if on_ramp(engine.state.comms.tuned_mhz, engine.ramp_mhz or 0.0) else flight_hints(engine)  # noqa: E731
    service = VoiceService(bus, source.clock.now, transcriber, capture, recorder=recorder, hints=hints,
                           vocabulary=v.vocabulary, tail_s=v.tail_ms / 1000,
                           intercom_language=talked.code if talked is not None else "", intercom_transcriber=talked_to,
                           radio_language=on_radio,
                           radio_language_chosen=(cfg.atc.language or "").lower() not in ("", "auto", "en", "off", "english"))
    if engine is not None:
        # On a VATSIM/IVAO controller's frequency the pilot talks to them through the network's client: not transcribed.
        service.skip_radio = lambda: getattr(engine, "online_muted", False)
    from localtc.stt import permissions

    wants_key = v.ptt == "keyboard" or v.ptt != "enter" and bool(
        (cfg.crew.enabled or cfg.cabin.enabled) and v.intercom_key or cfg.cabin.enabled and v.cabin_key)
    for problem in await asyncio.to_thread(permissions.problems, key=wants_key):
        log.warning("%s", problem, extra=CONSOLE)
    ptt = None
    if v.ptt == "keyboard":
        from localtc.stt.ptt import KeyboardPtt

        ptt = KeyboardPtt(v.ptt_key, service.press, service.release, on_cancel=service.cancel)
        ptt.start()
    from localtc.stt.joystick import JoystickButtons
    from localtc.stt.service import CABIN, INTERCOM

    buttons = JoystickButtons()  # read from the system: MSFS 2024 never sends a button bound through SimConnect
    for name, what, down, up in (
        (v.ptt_joystick if v.ptt == "joystick" else "", "Push-to-talk", service.press, service.release),
        (v.intercom_joystick if cfg.crew.enabled or cfg.cabin.enabled else "", "Intercom (the copilot)", lambda: service.press(INTERCOM),
         lambda: service.release(INTERCOM)),
        (v.cabin_joystick if cfg.cabin.enabled else "", "The cabin crew", lambda: service.press(CABIN),
         lambda: service.release(CABIN)),
    ):
        if name.strip():
            try:
                buttons.bind(name, down, up, what)
            except ValueError as exc:
                log.warning("%s: %s", what, exc)
    if not buttons.start():
        buttons = None
    intercom = None
    if (cfg.crew.enabled or cfg.cabin.enabled) and v.intercom_key and v.ptt != "enter" and (v.ptt != "keyboard" or v.intercom_key != v.ptt_key):
        from localtc.stt.ptt import KeyboardPtt

        try:
            intercom = KeyboardPtt(v.intercom_key, lambda: service.press(INTERCOM), lambda: service.release(INTERCOM),
                                   what="Intercom (the copilot)", on_cancel=lambda: service.cancel(INTERCOM))
            intercom.start()
        except ValueError as exc:
            log.warning("No intercom key: %s", exc)
    cabin = None
    if cfg.cabin.enabled and v.cabin_key and v.ptt != "enter" and v.cabin_key not in (v.ptt_key if v.ptt == "keyboard" else "", v.intercom_key):
        from localtc.stt.ptt import KeyboardPtt

        try:
            cabin = KeyboardPtt(v.cabin_key, lambda: service.press(CABIN), lambda: service.release(CABIN),
                                what="The cabin crew", on_cancel=lambda: service.cancel(CABIN))
            cabin.start()
        except ValueError as exc:
            log.warning("No cabin key: %s", exc)
    return VoiceInput(service, capture, ptt, intercom, cabin, buttons)


async def _cache_airports(sub: Subscription, cache: AirportCache) -> None:
    async for event in sub:
        try:
            path = await asyncio.to_thread(cache.put, event.airport)
            log.info("Cached %s airport data at %s", event.airport.icao, path)
        except OSError as exc:
            log.warning("Could not cache %s: %s", event.airport.icao, exc)


@dataclass
class FacilityDebugReport:
    session: SessionInfo
    airport: Airport | None = None
    # (message id, Type field, bytes after a 40-byte header) -> count
    messages: Counter = field(default_factory=Counter)
    raw_path: Path | None = None


async def sim_check(cfg: Config, check: str, *, source=None, **kw):
    """One of ``localtc.simcheck``'s checks (aircraft, hands, traffic) against the live sim (or ``source``)."""
    from localtc import simcheck

    if source is None:
        from localtc.sim_bridge.detect import make_live_source

        cfg.live.traffic_identity = check == "traffic"
        cfg.live.nearest_airport_interval_s = 10.0 if check == "traffic" else 0.0  # (an arrival's plan is filed from one)
        source = make_live_source(cfg.live, cache_dir=data_dir())  # (MSFS's or X-Plane's, whichever is running)
    run = {"aircraft": simcheck.check_aircraft, "hands": simcheck.check_hands, "traffic": simcheck.check_traffic}[check]
    async with simcheck.Probe(source) as probe:
        return await run(probe, **kw)


async def debug_airport(
    cfg: Config, icao: str | None, *, raw_path: Path | None = None, timeout: float = 60.0, dll_factory=None
) -> FacilityDebugReport:
    """Fetch one airport from the live sim (or the nearest one if ``icao`` is None) with raw diagnostics."""
    from localtc.sim_bridge.simconnect_source import SimConnectSource

    raw_file = open(raw_path, "wb") if raw_path else None
    counts: Counter = Counter()

    def tap(buf: bytes) -> None:
        size, _, msg_id = struct.unpack_from("<III", buf)
        facility_data = msg_id in (28, 29, 30, 31) and size > 16
        type_field = struct.unpack_from("<I", buf, 24)[0] if facility_data and len(buf) >= 28 else None
        counts[(msg_id, type_field, size - 40 if facility_data else size)] += 1
        if raw_file:
            raw_file.write(struct.pack("<I", len(buf)) + buf)

    cfg.live.nearest_airport_interval_s = 5.0 if icao is None else 0.0
    source = SimConnectSource(cfg.live, raw_tap=tap, dll_factory=dll_factory)
    try:
        session = await source.start()
        report = FacilityDebugReport(session=session, messages=counts, raw_path=raw_path)
        if icao:
            await source.send(RequestAirportData(icao=icao))

        async def wait() -> None:
            async for event in source.events():
                if isinstance(event, AirportData) and (icao is None or event.airport.icao.upper() == icao.upper()):
                    report.airport = event.airport
                    return

        with suppress(TimeoutError):
            await asyncio.wait_for(wait(), timeout)
        return report
    finally:
        await source.stop()
        if raw_file:
            raw_file.close()


async def _dispatch(sub: Subscription, callback: Callable[[BusEvent], None]) -> None:
    async for event in sub:
        callback(event)


def _copy_audio(source: ReplaySource, recorder: Recorder) -> None:
    """Re-recorded replays keep their audio_refs, so bring the referenced WAVs along."""
    audio = source.recording.root / AUDIO_DIR
    if audio.is_dir():
        shutil.copytree(audio, recorder.session_dir / AUDIO_DIR, dirs_exist_ok=True)
