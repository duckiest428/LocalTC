"""Puts the cabin crew on the bus: the flight's events in, their announcements, calls and sounds published.

What the pilot says on the cabin's own key or button is theirs. What's said on the intercom goes to the cabin when it's
for them (``CabinCrew.claims``): through the copilot's
service when there's a copilot (crew.service asks the cabin first, so the copilot never answers "cabin, a coffee
please"), else here.
"""

import asyncio
import logging

import msgspec

from localtc.bus import EventBus
from localtc.crew.actions import as_read
from localtc.crew.cabin import WATCHED, CabinCrew
from localtc.crew.profiles import Profile, for_aircraft, load_all
from localtc.sim_api import (
    AircraftIdentity,
    AircraftSystems,
    AircraftVars,
    CabinSpeech,
    FlightArrived,
    GroundStatus,
    IntercomHeard,
    OwnshipState,
    PhaseChanged,
    SimLifecycle,
    WatchVars,
    WeatherReport,
)

log = logging.getLogger(__name__)
REPLY_PAUSE_S = 1.2  # an answer comes a beat after the captain's words, not at once


async def answer(cabin: CabinCrew, event: IntercomHeard, bus: EventBus) -> None:
    """Their answer to the pilot: decided by the script (what they'll do about it), in their own words from the language
    model where there is one, a beat after the captain's words. On its own task: the model never holds up the flight."""
    try:
        outputs = cabin.heard(event)
        if outputs and isinstance(outputs[0], CabinSpeech) and cabin.answers_by_model(outputs[0].text):
            words, records = await asyncio.to_thread(cabin.word, event.text, outputs[0].text, event.t)
            for record in records:
                bus.publish(record)
            outputs[0] = msgspec.structs.replace(outputs[0], text=words, spoken="")
        else:
            await asyncio.sleep(REPLY_PAUSE_S)
    except Exception:
        log.exception("Cabin crew failed on the intercom")
        return
    for output in outputs:
        if isinstance(output, CabinSpeech) and output.channel != "pa":
            cabin.said_to_captain(output.text, output.t)
        bus.publish(output)


class CabinService:
    def __init__(self, cabin: CabinCrew, bus: EventBus, *, intercom: bool = True, source=None) -> None:
        """``intercom``: the pilot's words on the intercom are heard here (False: the copilot's service hands them
        over)."""
        self.cabin, self.bus, self.source = cabin, bus, source
        kinds = [AircraftVars, OwnshipState, AircraftSystems, AircraftIdentity, PhaseChanged, FlightArrived, WeatherReport, SimLifecycle, GroundStatus]
        if intercom:
            kinds.append(IntercomHeard)
        self._inputs = bus.subscribe(*kinds)
        # The aircraft's profile and its own variables: the switches seen as the copilot sees them (the stock 737 MAX's
        # seatbelt sign read the wrong way round: "the seatbelt sign's off" as it went on for the descent)
        self._profile: Profile = Profile()
        self._vars: dict[str, float] = {}

    def _as_read(self, event):
        if isinstance(event, AircraftVars):
            self._vars.update(event.values)
        if isinstance(event, (AircraftSystems, OwnshipState)) and self._profile.reads:
            return as_read(event, self._profile, self._vars)
        return event

    async def run(self) -> None:
        asked = False
        async for event in self._inputs:
            if not asked and self.source is not None and isinstance(event, OwnshipState):  # connected: GSX, the doors
                asked = True
                await self.source.send(WatchVars(names=tuple(dict.fromkeys((*WATCHED, *self._profile.watch))), owner="cabin"))
            if isinstance(event, AircraftIdentity):
                try:
                    profile = for_aircraft(load_all(), event.title, event.atc_model)
                except Exception:  # noqa: BLE001 - the raw readings, as before
                    log.exception("Cabin crew couldn't find the aircraft's profile")
                    profile = Profile()
                if profile.watch != self._profile.watch and self.source is not None:
                    await self.source.send(WatchVars(names=tuple(dict.fromkeys((*WATCHED, *profile.watch))), owner="cabin"))
                self._profile = profile
            event = self._as_read(event)
            try:
                if isinstance(event, IntercomHeard):
                    if not self.cabin.claims(event.text, event.t, event.to):
                        continue
                    asyncio.create_task(answer(self.cabin, event, self.bus))
                    continue
                else:
                    outputs = self.cabin.observe(event)
            except Exception:
                log.exception("Cabin crew failed on %s", type(event).__name__)
                continue
            for output in outputs:
                if isinstance(output, CabinSpeech) and self.cabin.wants_words(output.text):
                    try:
                        words, records = await asyncio.to_thread(self.cabin.word_announcement, output.text, output.t)
                    except Exception:
                        log.exception("Cabin crew's own words failed")
                    else:
                        for record in records:
                            self.bus.publish(record)
                        if words != output.text:
                            output = msgspec.structs.replace(output, text=words, spoken="")
                if isinstance(output, CabinSpeech) and output.channel != "pa":
                    self.cabin.said_to_captain(output.text, output.t)
                self.bus.publish(output)
