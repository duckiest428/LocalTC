"""LocalTC's traffic on the bus: the sim's events in, the live positions fetched in the background, the manager's
commands out to the sim and its status out to the app (``manager.TrafficManager``)."""

import asyncio
import logging
import time
from pathlib import Path

from localtc.bus import EventBus
from localtc.sim_api import (
    AiObjectAssigned,
    AiParkedBySim,
    AirportData,
    ConnectionStatus,
    EnumerateModels,
    ModelList,
    OwnshipState, SimFrameRate,
    SimCommand,
    SimSource,
    TrafficSnapshot,
)
from localtc.traffic.feed import FlightBook, LiveFeed
from localtc.traffic.manager import TrafficManager
from localtc.traffic.replayed import OPENSKY_EVERY_S, TRACK_BUSY_S, opensky_arrivals, opensky_departures, opensky_track

log = logging.getLogger(__name__)

FEED_EVERY_S = 8.0  # the live positions asked for this often (the free sources' fair use: adsb.lol said it was busy 69 times in a flight at 6)
FEED_SLOWER_S = 30.0  # ... and this often while none answers
REPLAY_EVERY_S = 20.0  # the replayed departures' sources looked at this often
OPENSKY_RETRY_S = 180.0  # OpenSky's list of departures that didn't come: asked for again after this long
TICK_S = 1.0


class TrafficService:
    def __init__(self, manager: TrafficManager, bus: EventBus, source: SimSource | None, *,
                 feed: LiveFeed | None = None, book: FlightBook | None = None, book_path: Path | None = None) -> None:
        self.manager, self.bus, self.source = manager, bus, source
        self.feed = feed or LiveFeed()
        self.book = book or FlightBook(book_path)
        manager.routes = self.book.route
        manager.types = self.book.type_of
        if book_path is not None:
            manager.fill.timetable.directory = book_path.parent / "flight_numbers"
        self._inputs = bus.subscribe(OwnshipState, TrafficSnapshot, AiObjectAssigned, AiParkedBySim, ModelList, AirportData,
                                     ConnectionStatus, SimFrameRate)
        self._tasks: list[asyncio.Task] = []
        self._connected = True

    async def _out(self, outputs: list) -> None:
        for output in outputs:
            if isinstance(output, SimCommand):
                if self.source is not None:
                    await self.source.send(output)
            else:
                self.bus.publish(output)

    async def run(self) -> None:
        if self.source is not None:
            await self.source.send(EnumerateModels())
        self._tasks = [asyncio.create_task(self._poll()), asyncio.create_task(self._tick()),
                       asyncio.create_task(self._replays()), asyncio.create_task(self._timetables())]
        try:
            async for ev in self._inputs:
                try:
                    await self._observe(ev)
                except Exception:  # noqa: BLE001 - the traffic failing must never stop the flight
                    log.exception("Traffic failed on %s", type(ev).__name__)
        finally:
            for task in self._tasks:
                task.cancel()

    async def _observe(self, ev) -> None:
        m = self.manager
        if isinstance(ev, OwnshipState):
            m.on_own(ev)
        elif isinstance(ev, SimFrameRate):
            m.on_frame_rate(ev.fps, time.time())
        elif isinstance(ev, TrafficSnapshot):
            m.on_snapshot(ev)
        elif isinstance(ev, AiObjectAssigned):
            await self._out(m.on_assigned(ev, time.time()))
        elif isinstance(ev, AiParkedBySim):
            await self._out(m.on_parked_by_sim(ev, time.time()))
        elif isinstance(ev, ModelList):
            m.on_models(list(ev.models))
            log.info("Traffic: %d models installed, FSLTL %s", len(ev.models), "yes" if m.picker.fsltl else "no")
        elif isinstance(ev, AirportData):
            m.on_airport(ev.airport)
        elif isinstance(ev, ConnectionStatus):
            if ev.connected and not self._connected:
                # The sim back after a disconnect: what LocalTC had made there is gone with the old connection.
                m.set_on(False)
                m.set_on(True)
                if self.source is not None:
                    await self.source.send(EnumerateModels())
            self._connected = ev.connected

    async def _poll(self) -> None:
        """The live positions around the user, fetched off the event loop (and the routes and types missing)."""
        while True:
            own = self.manager.own
            wait = FEED_EVERY_S
            if own is not None and self.manager.on:
                radius = self.manager.reach_nm() + 10
                flights = await asyncio.to_thread(self.feed.around, own.lat, own.lon, radius)
                self.manager.on_feed(flights, self.feed.source, time.time())
                if flights:
                    await asyncio.to_thread(self.book.look_up, flights)
                else:
                    wait = FEED_SLOWER_S
            await asyncio.sleep(wait)

    async def _replays(self) -> None:
        """The departures replayed at the user's airport (``replayed.py``): OpenSky's list of today's, now and then, and
        each one's aircraft and route from adsbdb, off the event loop."""
        while True:
            await asyncio.sleep(REPLAY_EVERY_S)
            try:
                r = self.manager.replays
                due = r.opensky_due(time.time())
                if due is not None:
                    rows = await asyncio.to_thread(opensky_departures, *due)
                    if rows is None and r.watch is not None:
                        # Didn't come (OpenSky busy at Paris): asked again in a few minutes, not a quarter of an hour.
                        r.watch.asked_t -= max(0.0, OPENSKY_EVERY_S - OPENSKY_RETRY_S)
                    if rows is not None:
                        new = r.add_opensky(rows, due[0])
                        log.info("Traffic: OpenSky has %d departures from %s since %s, %d new", len(rows), due[0],
                                 time.strftime("%H:%MZ", time.gmtime(due[1])), new)
                came = r.arrivals_due(time.time())
                if came is not None:
                    rows = await asyncio.to_thread(opensky_arrivals, *came)
                    moving = {h for h, f in self.manager.flights.items() if not f.on_ground or f.gs_kt > 3}
                    if rows:
                        log.info("Traffic: OpenSky has %d arrivals at %s lately, %d of them at its gates now", len(rows), came[0],
                                 r.add_arrivals(rows, came[0], time.time(), moving))
                waiting = [d for d in r.departures.values() if not d.looked]
                if waiting:
                    await asyncio.to_thread(self.book.fill, waiting)
                for d in r.track_due(time.time())[:4]:  # each one's real track, before its push
                    d.track_asked = time.time()
                    path = await asyncio.to_thread(opensky_track, d.hex, d.takeoff_t)
                    if path == "busy":
                        r.tracks_busy_until = time.time() + TRACK_BUSY_S
                        log.info("Traffic: OpenSky's busy: no tracks asked for %.0f min", TRACK_BUSY_S / 60)
                        break
                    if path and r.set_track(d, path):
                        log.info("Traffic: %s's real track, %d min of it, for its replay", d.callsign,
                                 (d.track[-1].t - d.track[0].t) / 60)
            except Exception:  # noqa: BLE001 - the traffic failing must never stop the flight
                log.exception("Traffic: replayed departures failed")

    async def _timetables(self) -> None:
        """The airport's flight numbers (``scheduled.Timetable``), an airline's file at a time, off the event loop."""
        while True:
            table = self.manager.fill.timetable
            try:
                if table.todo:
                    await asyncio.to_thread(table.load_next)
            except Exception:  # noqa: BLE001 - the traffic failing must never stop the flight
                log.exception("Traffic: the flight numbers failed")
            await asyncio.sleep(0.2 if table.todo else 2.0)

    async def _tick(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            try:
                await self._out(self.manager.tick(time.time()))
            except Exception:  # noqa: BLE001
                log.exception("Traffic tick failed")

    async def set_on(self, on: bool) -> None:
        await self._out(self.manager.set_on(on))

    async def close(self) -> None:
        """The flight is over: LocalTC's aircraft out of the sim."""
        await self._out(self.manager.set_on(False))
        await asyncio.to_thread(self.book.save)
