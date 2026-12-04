"""Which simulator: MSFS (2020 or 2024) or X-Plane 12, whichever is running. ``AutoSource`` waits for one and is then
that one's bridge (``SimConnectSource`` or ``XPlaneSource``) for the session."""

import asyncio
import logging
import subprocess
import sys
from pathlib import Path

from localtc.config import LiveConfig
from localtc.sim_api import ConnectionStatus, SessionClock, SessionInfo
from localtc.sim_api.commands import SimCommand

log = logging.getLogger(__name__)

POLL_S = 2.0
MSFS_PROCESSES = ("flightsimulator.exe", "flightsimulator2024.exe")


def msfs_running() -> bool:
    """MSFS 2020 or 2024 running on this PC (Windows only)."""
    if sys.platform != "win32":
        return False
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=5,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False
    return any(f'"{name}"' in out for name in MSFS_PROCESSES)


def xplane_running(port: int) -> bool:
    from localtc.sim_bridge.xplane.api import running_here

    return running_here(port)


def make_live_source(cfg: LiveConfig, cache_dir: Path | None = None):
    """The bridge the settings ask for: MSFS's, X-Plane's, or the one that finds whichever is running."""
    if cfg.sim == "xplane":
        from localtc.sim_bridge.xplane.source import XPlaneSource

        return XPlaneSource(cfg, cache_dir=cache_dir)
    if cfg.sim == "msfs":
        from localtc.sim_bridge.simconnect_source import SimConnectSource

        return SimConnectSource(cfg)
    return AutoSource(cfg, cache_dir=cache_dir)


class AutoSource:
    """Waits for MSFS or X-Plane, then is that simulator's bridge."""

    def __init__(self, cfg: LiveConfig, cache_dir: Path | None = None) -> None:
        self._cfg, self._cache_dir = cfg, cache_dir
        self._clock = SessionClock()
        self._inner = None
        self._early: list[ConnectionStatus] = []

    @property
    def clock(self) -> SessionClock:
        return self._inner.clock if self._inner is not None else self._clock

    @property
    def inner(self):
        return self._inner

    async def start(self) -> SessionInfo:
        said = False
        waited = 0.0
        while True:
            if await asyncio.to_thread(xplane_running, self._cfg.xplane_port):
                from localtc.sim_bridge.xplane.source import XPlaneSource

                self._inner = XPlaneSource(self._cfg, clock=self._clock, cache_dir=self._cache_dir)
                log.info("Simulator: X-Plane 12")
                break
            if await asyncio.to_thread(msfs_running):
                from localtc.sim_bridge.simconnect_source import SimConnectSource

                self._inner = SimConnectSource(self._cfg, clock=self._clock)
                log.info("Simulator: MSFS")
                break
            if not said:
                said = True
                log.info("Waiting for a simulator: MSFS 2020/2024 or X-Plane 12")
            if self._cfg.connect_timeout_s and waited >= self._cfg.connect_timeout_s:
                raise TimeoutError("no simulator found")
            await asyncio.sleep(POLL_S)
            waited += POLL_S
        return await self._inner.start()

    async def events(self):
        async for event in self._inner.events():
            yield event

    async def send(self, command: SimCommand) -> None:
        if self._inner is not None:
            await self._inner.send(command)

    async def stop(self) -> None:
        if self._inner is not None:
            await self._inner.stop()
