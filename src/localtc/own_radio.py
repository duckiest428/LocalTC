"""LocalTC's own radio: a third COM, beside the aircraft's two, for flying LocalTC beside VATSIM or IVAO.

With it on ([atc] own_radio), LocalTC's ATC is on a frequency of its own, set in the app (the airport's frequencies,
the Lookup tab, or by typing one in), by the copilot, or by a handoff read back. The aircraft's COM1 and COM2 are left
to the network's client (vPilot, xPilot, Altitude): unicom and guard stay up on them, and LocalTC is heard and answers
whichever COM the aircraft transmits on. ("If I switch my mic to COM2 for CTAF I can no longer hear LocalTC.")

It sits between the sim and everything else: each ``OwnshipState`` comes out with COM1 set to LocalTC's radio,
transmitting on it, and COM2 not listened to (its chatter and ATIS are the network's), so ATC, the copilot, the voices
and the app all see LocalTC's radio as the one radio. Tuning COM1 (``SetComFrequency`` radio 1, the standby and the
swap) tunes LocalTC's radio and never the aircraft's; COM2 is still the aircraft's.
"""

import logging
from collections.abc import AsyncIterator
from typing import Any

from msgspec.structs import replace

from localtc.sim_api import BusEvent, OwnshipState, SelectRadio, SendSimEvent, SetComFrequency, SimCommand

log = logging.getLogger(__name__)

COM1_STANDBY = ("COM_STBY_RADIO_SET_HZ", "COM1_STBY_RADIO_SET_HZ")
COM1_SWAP = ("COM_STBY_RADIO_SWAP", "COM1_RADIO_SWAP")
COM1_ACTIVE = ("COM_RADIO_SET_HZ", "COM1_RADIO_SET_HZ")


class OwnRadio:
    """A ``SimSource`` around the sim's: its events with LocalTC's radio as COM1, its COM1 commands kept here."""

    def __init__(self, source: Any, mhz: float | None = None) -> None:
        self.source = source
        self.mhz = mhz  # None: the aircraft's COM1 at the start, then LocalTC's own
        self.standby: float | None = None
        self.aircraft: tuple[float, float] = (0.0, 0.0)  # the aircraft's own COM1 and COM2, for the app

    def __getattr__(self, name: str) -> Any:  # anything else is the sim source's (its clock, its session)
        return getattr(self.__dict__["source"], name)

    @property
    def clock(self):
        return self.source.clock

    async def start(self):
        return await self.source.start()

    async def stop(self) -> None:
        await self.source.stop()

    async def events(self) -> AsyncIterator[BusEvent]:
        async for event in self.source.events():
            yield self.apply(event) if isinstance(event, OwnshipState) else event

    def apply(self, own: OwnshipState) -> OwnshipState:
        self.aircraft = (own.com1_mhz, own.com2_mhz)
        if self.mhz is None and own.com1_mhz:
            self.mhz = own.com1_mhz
            log.info("LocalTC's own radio: on %.3f (the aircraft's COM1 at the start)", self.mhz)
        # (The aircraft's own go along: whether the pilot's with a VATSIM controller is told by those. Without them LocalTC
        # kept saying "set 135.5 on COM1" to a pilot on it, and never went quiet for the controller.)
        radios = (own.tx_mhz, own.com1_mhz if own.tx_radio == 2 else own.com2_mhz)
        return replace(own, com1_mhz=self.mhz or own.com1_mhz, com1_tx=True, com2_tx=False, com2_rx=False, aircraft_mhz=radios)

    async def send(self, command: SimCommand) -> None:
        if self.keeps(command):
            return
        await self.source.send(command)

    def keeps(self, command: SimCommand) -> bool:
        """The command is LocalTC's radio's (done here, the sim never asked); False: the sim's."""
        if isinstance(command, SetComFrequency) and command.radio == 1:
            self.tune(command.hz / 1e6)
            return True
        if isinstance(command, SelectRadio):
            return True  # LocalTC's radio is the one transmitting, whichever the aircraft's selector says
        if isinstance(command, SendSimEvent):
            if command.name in COM1_ACTIVE and command.value:
                self.tune(command.value / 1e6)
                return True
            if command.name in COM1_STANDBY and command.value:
                self.standby = round(command.value / 1e6, 3)
                return True
            if command.name in COM1_SWAP:
                if self.standby:
                    self.mhz, self.standby = self.standby, self.mhz
                return True
        return False

    def tune(self, mhz: float) -> None:
        self.mhz = round(mhz, 3)
        log.info("LocalTC's own radio: %.3f", self.mhz)


def inner(source: Any) -> Any:
    """The sim's own source, under LocalTC's radio if it's on."""
    return source.source if isinstance(source, OwnRadio) else source


FOLLOW_AFTER_S = 2.0  # a handoff read back: LocalTC's radio goes over this long after


async def follow_handoffs(radio: OwnRadio, engine: Any, atc: Any, readbacks: AsyncIterator[BusEvent]) -> None:
    """With nobody else to change frequency (the copilot off the radio), a handoff read back takes LocalTC's radio to
    the new frequency, as the pilot would turn the knob: there's no knob for it in the aircraft. Not a handoff for
    later ("contact the tower when established"): that's changed in the app, when it's time."""
    import asyncio

    async for ev in readbacks:
        if getattr(ev, "status", "") == "no_match":
            continue
        copilot = getattr(atc, "copilot", None)
        if copilot is not None and getattr(copilot, "mode", "off") != "off":
            continue  # the copilot changes frequency itself (its tune comes here as COM1's)
        st = engine.state
        issued, expected = st.issued.get(ev.instruction_id), st.comms.expected
        if issued is None or expected is None or "frequency" not in issued.slots:
            continue
        try:
            if not expected.matches(float(issued.slots["frequency"])):
                continue
            if "when established" in " ".join(engine.library.get(ev.instruction_id).text).lower():
                continue
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
        await asyncio.sleep(FOLLOW_AFTER_S)
        if st.comms.expected is expected:  # (not changed over already, in the app)
            radio.tune(expected.mhz)
