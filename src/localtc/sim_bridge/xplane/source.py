"""X-Plane 12 as LocalTC's simulator: the same events as the MSFS bridge (``SimConnectSource``), from X-Plane's own web
API on this PC, and the airports and procedures from X-Plane's own files.

- **Connecting** waits for X-Plane, and for a flight in it (no datarefs before one is loaded); a sim that goes away (it
  closed, the flight's reset) is waited for again. What's in the way is said in the connection's status: X-Plane not
  running, its web server refusing (Settings, Network), another port, a version before 12.1.4.
- **X-Plane's own ATC** retunes COM1 as it hands a flight over: switched off (``override_autotune``) while LocalTC is
  connected, and given back when it goes.
- **Traffic**: X-Plane's TCAS targets (its AI, a LiveTraffic or online network plugin's) are the traffic ATC sees.
  LocalTC's own traffic needs a plugin of X-Plane's and isn't flown here (``SpawnAiAircraft`` and the rest go unanswered).
"""

import asyncio
import contextlib
import logging
import time
import urllib.error
from pathlib import Path
from typing import Any

from localtc.config import LiveConfig
from localtc.sim_api import (
    AirportData,
    ApproachesData,
    ArrivalData,
    ConnectionStatus,
    DeparturesData,
    NearbyAirport,
    NearbyAirports,
    SessionClock,
    SessionInfo,
    SimFrameRate,
    SimLifecycle,
    TrafficSnapshot,
)
from localtc.sim_api.commands import (
    RequestAirportData,
    RequestApproaches,
    RequestDepartures,
    RequestArrival,
    SendSimEvent,
    SimCommand,
    WatchVars,
)
from localtc.sim_api.events import AircraftVars, BusEvent, OwnshipState
from localtc.sim_api.geo import haversine_nm
from localtc.sim_bridge.traffic_speed import TrafficSpeeds
from localtc.sim_bridge.xplane import datarefs as dr
from localtc.sim_bridge.xplane.api import Ref, XPlaneApi, XPlaneTooOld, XPlaneUnavailable, data_values, decoded
from localtc.sim_bridge.xplane.aptdat import AptIndex, install_path, running_path
from localtc.sim_bridge.xplane.cifp import NavData, Procedures, procedures
from localtc.sim_bridge.xplane.controls import Press, Write, translate

log = logging.getLogger(__name__)

PRODUCT = "X-Plane 12"
_STOP = object()
NEARBY_AIRPORTS, NEARBY_NM, NEARBY_ICAO = 40, 150.0, 8
NEAREST_FETCH_NM = 30.0  # the nearest airport's layout fetched by itself within this (as MSFS's bridge does)
SYSTEMS_EVERY_S, IDENTITY_EVERY_S, FPS_EVERY_S = 1.0, 2.0, 5.0
JUMP_NM = 5.0  # moved this far between two readings: a new flight (or the aircraft moved in the map)
BARO_STEPS_MAX, BARO_STEP_S = 300, 0.03  # the altimeter's knob: a hundredth of an inch a click
PRESS_GAP_S = 1.0  # between a held command let go and the next (a knob turned a step at a time)
OWN_VARIATION_NM = 150.0  # an airport this near: the aircraft's own magnetic variation is its


class XPlaneSource:
    def __init__(self, cfg: LiveConfig | None = None, *, clock: SessionClock | None = None,
                 cache_dir: Path | None = None, api: XPlaneApi | None = None) -> None:
        self._cfg = cfg or LiveConfig()
        self._clock = clock or SessionClock()
        self._cache_dir = cache_dir
        self._api = api
        self._queue: asyncio.Queue | None = None
        self._commands: asyncio.Queue[SimCommand] | None = None
        self._task: asyncio.Task | None = None
        self._ready: asyncio.Future[SessionInfo] | None = None
        self._last_connected: bool | None = None
        self._root: Path | None = Path(self._cfg.xplane_path) if self._cfg.xplane_path else None
        self._index: AptIndex | None = None
        self._nav: NavData | None = None
        self._procedures: dict[str, Procedures] = {}
        self._values: dict[str, Any] = {}
        self._watch: dict[str, Any] = {}  # an aircraft profile's own datarefs (WatchVars), by name
        self._watch_ids: dict[int, tuple[str, Ref]] = {}
        self._ids: dict[int, tuple[str, Ref]] = {}
        self._autotune_held = False
        self._speeds = TrafficSpeeds()

    @property
    def clock(self) -> SessionClock:
        return self._clock

    async def start(self) -> SessionInfo:
        if self._task is not None:
            raise RuntimeError("source already started")
        loop = asyncio.get_running_loop()
        self._queue, self._commands = asyncio.Queue(), asyncio.Queue()
        self._ready = loop.create_future()
        self._clock.reset()
        self._task = asyncio.create_task(self._run(), name="localtc-xplane")
        try:
            return await asyncio.wait_for(asyncio.shield(self._ready), self._cfg.connect_timeout_s or None)
        except BaseException:
            await self.stop()
            raise

    async def events(self):
        if self._queue is None:
            raise RuntimeError("call start() first")
        while True:
            item = await self._queue.get()
            if item is _STOP:
                self._queue.put_nowait(_STOP)
                return
            yield item

    async def send(self, command: SimCommand) -> None:
        if self._commands is not None:
            self._commands.put_nowait(command)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(BaseException):
                await self._task
            self._task = None
        if self._queue is not None:
            self._queue.put_nowait(_STOP)

    # --- the connection -----------------------------------------------------------------------------------------

    def _emit(self, event: BusEvent) -> None:
        if self._queue is not None:
            self._queue.put_nowait(event)

    def _set_connected(self, connected: bool, detail: str) -> None:
        if not connected and self._last_connected is False and getattr(self, "_last_detail", "") == detail:
            return
        self._last_connected, self._last_detail = connected, detail
        log.info("X-Plane: %s", detail)
        self._emit(ConnectionStatus(t=self._clock.now(), connected=connected, detail=detail))

    async def _run(self) -> None:
        backoff = 1.0
        while True:
            api = self._api or XPlaneApi(port=self._cfg.xplane_port)
            try:
                await self._session(api)
                backoff = 1.0
                detail = "X-Plane closed the connection"
            except XPlaneTooOld as exc:
                detail = str(exc)
            except XPlaneUnavailable as exc:
                detail = f"waiting for X-Plane 12 ({exc})"
            except asyncio.CancelledError:
                await self._give_back(api)
                with contextlib.suppress(Exception):
                    await api.close()
                raise
            except urllib.error.HTTPError:  # (a URLError too, but it did answer)
                log.exception("X-Plane bridge")
                detail = "internal error in the X-Plane bridge"
            except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:  # X-Plane closed (or still starting) in the middle of a question
                log.info("X-Plane bridge: %s", exc)
                detail = "waiting for X-Plane 12 (it stopped answering)"
            except Exception:  # noqa: BLE001 - logged, and connected again
                log.exception("X-Plane bridge")
                detail = "internal error in the X-Plane bridge"
            with contextlib.suppress(Exception):
                await api.close()
            self._set_connected(False, detail)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self._cfg.retry_max_s)

    async def _session(self, api: XPlaneApi) -> None:
        version, level = await asyncio.to_thread(api.probe)
        while await asyncio.to_thread(api.count) == 0:  # no flight loaded: no datarefs yet
            self._set_connected(False, f"X-Plane {version} is running: waiting for a flight to be loaded")
            await asyncio.sleep(2.0)
        found = await asyncio.to_thread(api.lookup, dr.ALL.values())
        missing = [n for n in dr.ALL.values() if n not in found]
        if missing:
            log.info("X-Plane: no %s", ", ".join(missing))
        self._ids: dict[int, tuple[str, Ref]] = {}
        for key, name in dr.ALL.items():
            if name in found:
                self._ids[found[name].id] = (key, found[name])
        self._values = {}
        await api.open()
        await api.subscribe(r for _, r in self._ids.values())
        if self._watch:
            await self._subscribe_watch(api, list(self._watch))
        await self._load_data()
        info = SessionInfo(source_kind="live", sim_product=PRODUCT, sim_version=version, simconnect_version=f"web API {level}")
        if self._ready is not None and not self._ready.done():
            self._ready.set_result(info)
        self._set_connected(True, f"{PRODUCT} {version} (web API {level})")
        self._emit(SimLifecycle(t=self._clock.now(), kind="sim_start"))
        if self._cfg.xplane_autotune_off and "sim/operation/override/override_autotune" in (await asyncio.to_thread(
                api.lookup, ["sim/operation/override/override_autotune"])):
            await api.write(api.refs["sim/operation/override/override_autotune"], 1)
            self._autotune_held = True
        await asyncio.gather(self._receive(api), self._tick(api), self._run_commands(api))

    async def _give_back(self, api: XPlaneApi) -> None:
        """X-Plane's auto-tune as it was before LocalTC."""
        if getattr(self, "_autotune_held", False) and "sim/operation/override/override_autotune" in api.refs:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(api.write(api.refs["sim/operation/override/override_autotune"], 0), 2.0)
        self._autotune_held = False

    async def _load_data(self) -> None:
        if self._index is not None:
            return
        root = self._root or await asyncio.to_thread(running_path) or install_path()
        if root is None:
            log.warning("X-Plane: its folder wasn't found (set [live] xplane_path): no airport data")
            return
        self._root = root
        log.info("X-Plane: airports and procedures from %s", root)
        self._index = await asyncio.to_thread(AptIndex, root, self._cache_dir)
        self._nav = NavData(root)

    # --- what X-Plane sends -------------------------------------------------------------------------------------

    async def _receive(self, api: XPlaneApi) -> None:
        while True:
            msg = await api.receive()
            if msg.get("type") == "dataref_update_values":
                for sid, value in (msg.get("data") or {}).items():
                    try:
                        rid = int(str(sid).strip())
                    except ValueError:
                        continue
                    if rid in self._ids:
                        key, ref = self._ids[rid]
                        self._values[key] = value if key in ("tcas_type", "tcas_flight") else decoded(ref, value)
                    elif rid in self._watch_ids:
                        name, ref = self._watch_ids[rid]
                        self._watch[name] = decoded(ref, value)
            elif msg.get("type") == "result" and not msg.get("success", True):
                log.info("X-Plane said no: %s", msg.get("error_message") or msg.get("error_code"))

    async def _tick(self, api: XPlaneApi) -> None:
        own_period = 1.0 / self._cfg.ownship_hz if self._cfg.ownship_hz > 0 else 0.25
        next_systems = next_identity = next_traffic = next_nearby = next_fps = 0.0
        self._last_systems = None
        self._last_identity = None
        self._last_pos: tuple[float, float] | None = None
        self._paused: bool | None = None
        self._nearest_fetched: str | None = None
        self._watch_sent: dict[str, Any] = {}
        while True:
            await asyncio.sleep(own_period)
            now, t, v = time.monotonic(), self._clock.now(), self._values
            own = dr.ownship(v, t)
            if own is not None:
                self._lifecycle(own, v, t)
                self._emit(own)
            if now >= next_identity and v.get("name") is not None:
                next_identity = now + IDENTITY_EVERY_S
                identity = dr.identity(v, t)
                if self._last_identity is None or identity.title != self._last_identity.title \
                        or identity.atc_id != self._last_identity.atc_id:
                    if self._last_identity is not None:
                        self._emit(SimLifecycle(t=t, kind="aircraft_loaded", detail=identity.title))
                    self._last_identity = identity
                    self._emit(identity)
            if now >= next_systems:
                next_systems = now + SYSTEMS_EVERY_S
                systems = dr.systems(v, t)
                if self._last_systems is None or _same(systems, self._last_systems) is False:
                    self._last_systems = systems
                    self._emit(systems)
                if self._watch and self._watch != self._watch_sent:
                    self._watch_sent = dict(self._watch)
                    self._emit(AircraftVars(t=t, values={k: float(x) if isinstance(x, (int, float)) else 0.0
                                                         for k, x in self._watch.items()}))
            if self._cfg.traffic_interval_s > 0 and now >= next_traffic:
                next_traffic = now + self._cfg.traffic_interval_s
                types = data_values(self._refs_by_key("tcas_type"), self._values.get("tcas_type"), 8)
                flights = data_values(self._refs_by_key("tcas_flight"), self._values.get("tcas_flight"), 8)
                targets = dr.traffic(v, types, flights)
                if own is not None and self._cfg.traffic_radius_m > 0:  # as near as MSFS's are asked for
                    reach_nm = self._cfg.traffic_radius_m / 1852.0
                    targets = tuple(x for x in targets if haversine_nm(own.lat, own.lon, x.lat, x.lon) <= reach_nm)
                self._emit(TrafficSnapshot(t=t, targets=self._speeds.apply(targets, t)))
            if now >= next_fps and v.get("frame_period"):
                next_fps = now + FPS_EVERY_S
                period = dr._num(v, "frame_period")
                if period > 0:
                    self._emit(SimFrameRate(t=t, fps=round(1.0 / period, 1)))
            if own is not None and self._index is not None and self._cfg.nearest_airport_interval_s > 0 \
                    and now >= next_nearby:
                next_nearby = now + self._cfg.nearest_airport_interval_s
                await self._nearby(own, t)

    def _refs_by_key(self, key: str) -> Ref:
        return next((r for k, r in self._ids.values() if k == key), Ref(0, "", "data"))

    def _lifecycle(self, own: OwnshipState, v: dict[str, Any], t: float) -> None:
        paused = bool(dr._num(v, "paused")) or bool(dr._num(v, "replay"))
        if self._paused is not None and paused != self._paused:
            detail = "replay" if dr._num(v, "replay") else ""
            self._emit(SimLifecycle(t=t, kind="paused" if paused else "unpaused", detail=detail))
        self._paused = paused
        pos = (own.lat, own.lon)
        if self._last_pos is not None and haversine_nm(*self._last_pos, *pos) > JUMP_NM:
            self._emit(SimLifecycle(t=t, kind="flight_loaded", detail="moved"))
            self._nearest_fetched = None
        self._last_pos = pos

    async def _nearby(self, own: OwnshipState, t: float) -> None:
        near = await asyncio.to_thread(self._index.near, own.lat, own.lon, NEARBY_NM)
        listed = [e for _, e in near[:NEARBY_AIRPORTS]]
        listed += [e for _, e in near[NEARBY_AIRPORTS:] if len(e.icao) == 4 and e.icao.isalpha()][:NEARBY_ICAO]
        self._emit(NearbyAirports(t=t, airports=tuple(
            NearbyAirport(icao=e.icao, lat=round(e.lat, 5), lon=round(e.lon, 5), elev_ft=round(e.elev_ft)) for e in listed)))
        if near and near[0][0] <= NEAREST_FETCH_NM and near[0][1].icao != self._nearest_fetched:
            self._nearest_fetched = near[0][1].icao
            await self._airport(near[0][1].icao, t)

    # --- what LocalTC asks ----------------------------------------------------------------------------------------

    async def _run_commands(self, api: XPlaneApi) -> None:
        assert self._commands is not None
        while True:
            command = await self._commands.get()
            try:
                await self._command(api, command)
            except XPlaneUnavailable:
                raise
            except Exception:  # noqa: BLE001 - one command that fails never stops the rest
                log.exception("X-Plane: %s failed", type(command).__name__)

    async def _command(self, api: XPlaneApi, command: SimCommand) -> None:
        t = self._clock.now()
        if isinstance(command, RequestAirportData):
            await self._airport(command.icao.upper(), t)
            return
        if isinstance(command, RequestApproaches):
            p = await self._procs(command.icao.upper())
            self._emit(ApproachesData(t=t, airport=command.icao.upper(), approaches=tuple(p.approaches)))
            return
        if isinstance(command, RequestDepartures):
            p = await self._procs(command.icao.upper())
            self._emit(DeparturesData(t=t, airport=command.icao.upper(), departures=tuple(p.departures)))
            return
        if isinstance(command, RequestArrival):
            p = await self._procs(command.icao.upper())
            legs = next((a.legs for a in p.arrivals if a.name == command.name.upper()), ())
            self._emit(ArrivalData(t=t, airport=command.icao.upper(), name=command.name.upper(), legs=legs,
                                   others=tuple(p.arrivals)))
            return
        if isinstance(command, WatchVars):
            names = [n for n in command.names if "/" in n]
            new = [n for n in names if n not in self._watch]
            for n in new:
                self._watch[n] = 0.0
            if new:
                await self._subscribe_watch(api, new)
            return
        detents = int(dr._num(self._values, "flap_detents"))
        if isinstance(command, SendSimEvent) and command.name == "KOHLSMAN_SET" and command.index != 2:
            # The altimeter by its knob, a hundredth at a time from where it is: Laminar's 737 keeps its own setting,
            # and a value written to the sim's goes straight back.
            target = round(command.value / 16.0 / 33.8639, 2)
            current = dr._num(self._values, "baro_set_inhg", 29.92)
            steps = int(round((target - current) * 100))
            for _ in range(min(abs(steps), BARO_STEPS_MAX)):
                await api.command("sim/instruments/barometer_up" if steps > 0 else "sim/instruments/barometer_down")
                await asyncio.sleep(BARO_STEP_S)
            return
        for op in translate(command, detents):
            if isinstance(op, Press):
                if not await api.command(op.command, op.duration_s):
                    log.info("X-Plane has no command %s", op.command)
                elif op.duration_s:
                    await asyncio.sleep(op.duration_s + PRESS_GAP_S)  # held, and let go, before the next
            elif isinstance(op, Write):
                ref = api.refs.get(op.dataref) or (await asyncio.to_thread(api.lookup, [op.dataref])).get(op.dataref)
                if ref is None:
                    log.info("X-Plane has no dataref %s", op.dataref)
                    continue
                await api.write(ref, op.value, op.index)

    async def _subscribe_watch(self, api: XPlaneApi, names: list[str]) -> None:
        found = await asyncio.to_thread(api.lookup, names)
        refs = [found[n] for n in names if n in found]
        for r in refs:
            self._watch_ids[r.id] = (r.name, r)
        await api.subscribe(refs)

    async def _procs(self, icao: str) -> Procedures:
        if icao not in self._procedures:
            if self._root is None:
                return Procedures()
            self._procedures[icao] = await asyncio.to_thread(procedures, self._root, icao, self._nav)
        return self._procedures[icao]

    async def _airport(self, icao: str, t: float) -> None:
        if self._index is None:
            return
        own = dr.ownship(self._values, t)
        entry = self._index.by_icao.get(icao)
        if entry is None:
            log.info("X-Plane has no airport %s", icao)
            return
        magvar = own.magvar if own is not None and haversine_nm(own.lat, own.lon, entry.lat, entry.lon) <= OWN_VARIATION_NM \
            else (await asyncio.to_thread(self._nav.variation, entry.lat, entry.lon) if self._nav is not None else None) or 0.0
        airport = await asyncio.to_thread(self._index.airport, icao, magvar)
        if airport is None:
            return
        p = await self._procs(icao)
        if p.localizers or p.published:
            from msgspec.structs import replace

            runways = tuple(replace(r, primary=replace(r.primary, ils_ident=p.localizers.get(r.primary.ident, "")),
                                    secondary=replace(r.secondary, ils_ident=p.localizers.get(r.secondary.ident, "")))
                            for r in airport.runways)
            airport = replace(airport, runways=runways, approaches=tuple(p.published))
        log.info("X-Plane: %s, %d runways, %d stands, %d taxi points, %d approaches", icao, len(airport.runways),
                 len(airport.parking), len(airport.taxi_points), len(airport.approaches))
        self._emit(AirportData(t=t, airport=airport))
        self._emit(DeparturesData(t=t, airport=icao, departures=tuple(p.departures)))


def _same(a, b) -> bool:
    """Two readings of the switches alike, whenever each was taken."""
    from msgspec.structs import replace

    return replace(a, t=0.0) == replace(b, t=0.0)
