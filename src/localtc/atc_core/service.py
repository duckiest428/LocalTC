"""Connects ``AtcEngine`` to the bus: feeds it sim and pilot events, publishes what it says and decides.

With a copilot, also carries out what the copilot decides: its words become ``Transcript``
events, its frequency changes become sim commands.
"""

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import msgspec

from localtc.airports import AirportCache
from localtc.atc_core import online as online_atc
from localtc.atc_core.engine import AtcEngine
from localtc.bus import EventBus
from localtc.sim_api import (
    CabinIncident,
    SIM_EVENT_TYPES,
    AirportData,
    AtcAlert,
    CrewSpeech,
    OnlineAtc,
    PttPressed,
    PttReleased,
    RequestAirportData,
    RequestApproaches,
    RequestDepartures,
    SetComFrequency,
    SimSource,
    Transcript,
    WeatherReport,
)

log = logging.getLogger(__name__)

# The destination's real ATIS looked for this often once the flight is this close: the copilot reads it out on the
# way in, and it was the one fetched an hour before.
ATIS_NEAR_NM, ATIS_NEAR_S = 300.0, 60.0
WEATHER_CHECK_S = 30.0  # the airports' METARs looked at this often (session time); fetched in the background
ONLINE_CHECK_S = 20.0  # the online network's controllers looked at this often (session time; the store fetches each minute) ...
ONLINE_FIRST_S = 5.0  # ... and this often until its first list is in


class AtcService:
    def __init__(
        self,
        engine: AtcEngine,
        bus: EventBus,
        source: SimSource | None = None,
        cache: AirportCache | None = None,
        *,
        copilot: Any = None,  # localtc.copilot.Copilot; the ATC core doesn't import it
    ) -> None:
        self.engine = engine
        self.bus = bus
        self.source = source
        self.cache = cache
        self.copilot = copilot
        self._refreshed: set[str] = set()  # airports asked of the sim again this session (the cache may be old scenery)
        self.deck = None  # the flight deck the copilot shares with the intercom copilot (set by the app)
        # The flight's airports' real weather reports (the app's ``MetarStore.get``), or None: none.
        self.weather_source: Callable[[str], WeatherReport | None] | None = None
        self._weather_t = -WEATHER_CHECK_S
        self._weather_sent: dict[str, str] = {}  # icao: the METAR last published for it
        self.atis_source: Callable[[str], list | None] | None = None  # the real ATIS (the app's ``AtisStore.get``)
        self.pirep_source: Callable[[str], Any] | None = None  # pilot reports around an airport (``PirepStore.get``)
        # The online network's controllers (``localtc.online.OnlineStore.get``: (list or None, error)), or None: no network.
        self.online_source: Callable[[], tuple] | None = None
        self.online_network = engine.cfg.online_network  # the network its lists are for (changed in flight: set_online)
        self._online_t = -ONLINE_CHECK_S
        self._online_sent: tuple | None = None
        # Subscribe now, not in run(): a fast source could publish everything before run() starts.
        # Only inputs: the engine's own outputs (AtcTransmission, PhaseChanged, ...) are not fed back in.
        self._inputs = bus.subscribe(*SIM_EVENT_TYPES, Transcript, PttPressed, PttReleased, CabinIncident)

    async def run(self) -> None:
        async for event in self._inputs:
            try:
                if isinstance(event, Transcript):
                    # Understanding a transmission can mean a language model call: keep the loop responsive.
                    outputs = await asyncio.to_thread(self.engine.handle, event)
                else:
                    outputs = self.engine.handle(event)
            except Exception:
                log.exception("ATC engine failed on %s", type(event).__name__)
                continue
            for output in outputs:
                self.bus.publish(output)
            if self.engine.deferred is not None:
                # The model missed the call: now it gets its time, with the app showing the controller thinking.
                try:
                    later = await asyncio.to_thread(self.engine.resolve_deferred)
                except Exception:
                    log.exception("ATC engine failed answering after the model's second look")
                    later = []
                outputs = [*outputs, *later]
                for output in later:
                    self.bus.publish(output)
            if self.copilot is not None:
                try:
                    await self._copilot(event, outputs)
                except Exception:  # the copilot failing never stops ATC
                    log.exception("Copilot failed on %s", type(event).__name__)
            await self._fetch_airports(event.t)
            self._fetch_weather(event.t)
            self._fetch_online(event.t)

    async def _copilot(self, event, outputs) -> None:
        for observed in (event, *outputs):
            self.copilot.observe(observed)
        for action in self.copilot.due(event.t):
            if action.kind == "say":
                self.bus.publish(Transcript(t=action.t, text=action.text, source="copilot",
                                            language=getattr(self.engine, "radio_language", "")))
            elif action.kind == "tune":
                if self.source is not None:
                    # The radio the pilot transmits on: switched to COM2, the copilot set COM1 (which nobody was
                    # listening to) and told the captain at every handoff that the frequency "didn't change".
                    own = self.engine.state.aircraft
                    await self.source.send(SetComFrequency(hz=action.hz, radio=own.tx_radio if own is not None else 1))
            elif action.kind == "aside":
                self.bus.publish(CrewSpeech(t=action.t, text=action.text, kind="callout"))
            elif action.kind == "note":
                log.warning("Copilot: %s", action.text)
                self.bus.publish(AtcAlert(t=action.t, kind="copilot", detail=action.text))
        deck = getattr(self.copilot, "deck", None)
        if deck is not None:
            for note in deck.drain():  # the copilot's record (each published once, by whichever drains it first)
                self.bus.publish(note)

    async def _fetch_airports(self, t: float) -> None:
        while self.engine.approach_requests:
            icao = self.engine.approach_requests.pop(0)
            if self.source is not None:
                await self.source.send(RequestApproaches(icao=icao))
        while self.engine.airport_requests:
            icao = self.engine.airport_requests.pop(0)
            cached = await asyncio.to_thread(self.cache.get, icao) if self.cache else None
            if cached is not None:
                log.info("Using cached airport data for %s", icao)
                # Published on the bus so it's recorded and the engine picks it up like any airport data.
                self.bus.publish(AirportData(t=t, airport=cached))
                if self.source is not None:
                    # The cache has the layout, not the SIDs: Paris's clearance gave "radar vectors" and no SID, its
                    # departures from the sim coming half an hour later.
                    await self.source.send(RequestDepartures(icao=icao))
                if self.source is not None and icao.upper() not in self._refreshed:
                    # ... and it's the scenery as it was: asked of the sim again once a session, the new layout
                    # replacing it (Phoenix's cached 183 stands stayed when Flightbeam's, with 249, was installed).
                    self._refreshed.add(icao.upper())
                    await self.source.send(RequestAirportData(icao=icao))
            elif self.source is not None:
                await self.source.send(RequestAirportData(icao=icao))
            else:
                log.warning("No airport data for %s", icao)

    def _fetch_online(self, t: float) -> None:
        """The online network's controllers around the flight and its route, published when they change (recorded, and
        the engine works to them: ``OnlineAtc``)."""
        network = self.online_network
        if self.online_source is None or not network:
            return
        if t - self._online_t < (ONLINE_CHECK_S if self._online_sent is not None else ONLINE_FIRST_S):
            return
        self._online_t = t
        try:
            controllers, error = self.online_source()
        except Exception:  # noqa: BLE001 - the network is a nicety: never stops ATC
            log.exception("The online controllers failed")
            return
        if controllers is None:
            return
        engine = self.engine
        own = engine.state.aircraft
        points = [(own.lat, own.lon)] if own is not None else []
        for icao in (engine.state.flight.origin, engine.state.flight.destination):
            geo = engine.geometry(icao) if icao else None
            if geo is not None:
                points.append((geo.airport.lat, geo.airport.lon))
        points += [(f.lat, f.lon) for f in engine.cfg.route]
        kept = tuple(sorted(online_atc.relevant(controllers, points), key=lambda c: c.callsign)) if points else ()
        if kept != self._online_sent:
            self._online_sent = kept
            self.bus.publish(OnlineAtc(t=t, network=network, controllers=kept, error=error))

    def set_online(self, network: str, source: Callable[[], tuple] | None, t: float) -> None:
        """Another network chosen in flight ("" LocalTC only): its lists from now on, and the engine told (an
        ``OnlineAtc`` of it, recorded, with nobody in it yet: the next fetch fills it)."""
        self.online_network, self.online_source = network, source
        self._online_sent, self._online_t = None, -ONLINE_CHECK_S
        self.bus.publish(OnlineAtc(t=t, network=network, controllers=()))

    def _near(self, icao: str) -> bool:
        """Within ``ATIS_NEAR_NM`` of ``icao``, the destination, in the air."""
        own, geo = self.engine.state.aircraft, self.engine.geometry(icao)
        return icao == self.engine.state.flight.destination and own is not None and not own.on_ground             and geo is not None and geo.distance_nm(own.lat, own.lon) <= ATIS_NEAR_NM

    def _fetch_weather(self, t: float) -> None:
        """A new METAR for the departure or the destination: published (recorded, and the engine takes it in)."""
        if (self.weather_source is None and self.atis_source is None and self.pirep_source is None) or t - self._weather_t < WEATHER_CHECK_S:
            return
        self._weather_t = t
        flight = self.engine.state.flight
        # ... and the airport whose ATIS is tuned: Claremore's was tuned on the way in, with no plan filed, and never
        # played (no METAR asked for, and none of the sim's weather seen there).
        tuned = getattr(self.engine, "_atis_tuned", None)
        # ... and the airports a diversion might go to: one in fog is no place to send anyone.
        around = getattr(self.engine, "weather_wanted", lambda: ())()
        for icao in dict.fromkeys(a for a in (flight.origin, flight.destination, tuned, *around) if a):
            try:
                report = self.weather_source(icao) if self.weather_source is not None else None
                atis = None if icao not in (flight.origin, flight.destination, tuned) \
                    else self.atis_source(icao, max_age_s=ATIS_NEAR_S) if self.atis_source is not None and self._near(icao) \
                    else self.atis_source(icao) if self.atis_source is not None else None
            except Exception:  # noqa: BLE001 - the weather is a nicety: never stops ATC
                log.exception("METAR or ATIS for %s failed", icao)
                continue
            try:
                pireps = self.pirep_source(icao) if self.pirep_source is not None \
                    and icao in (flight.origin, flight.destination) else None
            except Exception:  # noqa: BLE001 - a nicety, as the weather
                pireps = None
            if pireps is not None and self._weather_sent.get(f"{icao}/pireps") != (key := str(hash(tuple(r.raw for r in pireps.reports)))):
                self._weather_sent[f"{icao}/pireps"] = key
                self.bus.publish(msgspec.structs.replace(pireps, t=t))
            if report is not None and self._weather_sent.get(icao) != report.raw:
                self._weather_sent[icao] = report.raw
                self.bus.publish(msgspec.structs.replace(report, t=t))
            for one in atis or ():
                if self._weather_sent.get(f"{icao}/{one.kind}") != one.text:
                    self._weather_sent[f"{icao}/{one.kind}"] = one.text
                    self.bus.publish(msgspec.structs.replace(one, t=t))
