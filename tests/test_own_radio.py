"""LocalTC's own radio (own_radio.py): a third COM, the aircraft's two left to VATSIM's client."""

import asyncio
from types import SimpleNamespace

from msgspec.structs import replace

from localtc.own_radio import OwnRadio, follow_handoffs, inner
from localtc.sim_api import OwnshipState, ReadbackEvaluated, SelectRadio, SendSimEvent, SetComFrequency

OWN = OwnshipState(t=1.0, lat=47.9, lon=-122.28, alt_msl_ft=600, alt_indicated_ft=600, alt_agl_ft=0, altimeter_inhg=29.92,
                   hdg_mag=324, hdg_true=340, ias_kt=0, gs_kt=0, vs_fpm=0, on_ground=True, squawk="1200",
                   xpdr_mode="standby", com1_mhz=122.8, com2_mhz=121.5, com2_rx=True)


class Sim:
    def __init__(self, events=()):
        self.sent, self._events = [], list(events)
        self.clock = "clock"

    async def events(self):
        for ev in self._events:
            yield ev

    async def send(self, command):
        self.sent.append(command)


def test_localtcs_radio_is_com1_whichever_the_aircraft_transmits_on():
    """Switched to COM2 for CTAF on VATSIM, LocalTC was no longer heard: its radio is its own now."""
    radio = OwnRadio(Sim(), mhz=121.8)
    seen = radio.apply(replace(OWN, com1_tx=False, com2_tx=True))
    assert (seen.com1_mhz, seen.tx_radio, seen.tx_mhz) == (121.8, 1, 121.8)
    assert not seen.com2_rx and radio.aircraft == (122.8, 121.5)  # guard's chatter isn't LocalTC's


def test_it_starts_on_the_aircrafts_com1():
    radio = OwnRadio(Sim())
    assert radio.apply(OWN).com1_mhz == 122.8 and radio.apply(replace(OWN, com1_mhz=118.3)).com1_mhz == 122.8


def test_tuning_com1_tunes_localtcs_radio_and_never_the_aircrafts():
    sim = Sim()
    radio = OwnRadio(sim, mhz=121.8)

    async def go():
        await radio.send(SetComFrequency(hz=124_350_000, radio=1))
        await radio.send(SelectRadio(radio=2))
        await radio.send(SetComFrequency(hz=122_800_000, radio=2))  # COM2 is still the aircraft's
        await radio.send(SendSimEvent(name="COM_STBY_RADIO_SET_HZ", value=118_300_000))
        await radio.send(SendSimEvent(name="COM_STBY_RADIO_SWAP"))
        await radio.send(SendSimEvent(name="GEAR_DOWN"))

    asyncio.run(go())
    assert (radio.mhz, radio.standby) == (118.3, 124.35)
    assert sim.sent == [SetComFrequency(hz=122_800_000, radio=2), SendSimEvent(name="GEAR_DOWN")]


def test_the_events_pass_through_with_its_radio_and_the_rest_is_the_sims():
    sim = Sim([OWN, "other"])
    radio = OwnRadio(sim, mhz=119.2)

    async def collect():
        return [ev async for ev in radio.events()]

    out = asyncio.run(collect())
    assert out[0].com1_mhz == 119.2 and out[1] == "other"
    assert radio.clock == "clock" and inner(radio) is sim and inner(sim) is sim


def test_a_handoff_read_back_takes_it_to_the_new_frequency(monkeypatch):
    import localtc.own_radio as own_radio

    monkeypatch.setattr(own_radio, "FOLLOW_AFTER_S", 0.0)
    expected = SimpleNamespace(mhz=124.35, matches=lambda mhz: abs(mhz - 124.35) < 0.003)
    later = SimpleNamespace(mhz=118.3, matches=lambda mhz: abs(mhz - 118.3) < 0.003)
    issued = {"tower.handoff_departure": SimpleNamespace(slots={"frequency": 124.35}),
              "approach.handoff_tower_established": SimpleNamespace(slots={"frequency": 118.3})}
    texts = {"tower.handoff_departure": ["{callsign}, contact departure {frequency}."],
             "approach.handoff_tower_established": ["{callsign}, contact tower {frequency} when established."]}
    engine = SimpleNamespace(state=SimpleNamespace(issued=issued, comms=SimpleNamespace(expected=expected)),
                             library=SimpleNamespace(get=lambda i: SimpleNamespace(text=texts[i])))
    radio = OwnRadio(Sim(), mhz=118.0)

    async def feed(events):
        for ev in events:
            yield ev

    asyncio.run(follow_handoffs(radio, engine, SimpleNamespace(copilot=None),
                                feed([ReadbackEvaluated(t=1.0, instruction_id="tower.handoff_departure", status="correct")])))
    assert radio.mhz == 124.35
    engine.state.comms.expected = later
    asyncio.run(follow_handoffs(radio, engine, SimpleNamespace(copilot=None), feed(
        [ReadbackEvaluated(t=2.0, instruction_id="approach.handoff_tower_established", status="correct")])))
    assert radio.mhz == 124.35  # "when established": not yet
    engine.state.comms.expected = expected
    radio.mhz = 118.0
    asyncio.run(follow_handoffs(radio, engine, SimpleNamespace(copilot=SimpleNamespace(mode="assist")), feed(
        [ReadbackEvaluated(t=3.0, instruction_id="tower.handoff_departure", status="correct")])))
    assert radio.mhz == 118.0  # the copilot changes frequency itself
