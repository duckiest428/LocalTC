"""Real scheduled flights where the live feed has next to nobody (localtc.traffic.scheduled): Dubai at two in the morning, four
aircraft within sixty miles in the free feeds, "there is literally NO ONE"."""

import sys
from dataclasses import replace
from pathlib import Path

import msgspec
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_traffic import APT, GATES, NOW, assign, flight, own  # noqa: E402

from localtc.traffic.manager import AtcLink, TrafficManager, TrafficSettings  # noqa: E402
from localtc.traffic.models import ModelPicker  # noqa: E402
from localtc.traffic.scheduled import Timetable, airlines_for, read_routes  # noqa: E402

FILE = "\ufeffCallsign,Code,Number,AirlineCode,AirportCodes\n" + "".join(
    f"UAE{n},UAE,{n},UAE,{'OMDB-EGLL' if n % 2 else 'EGLL-OMDB'}\n" for n in range(1, 60)) + (
    "UAE107,UAE,107,UAE,OMDB-LCLK-LMML\nUAE108,UAE,108,UAE,LMML-LCLK-OMDB\nUAE9,UAE,9,UAE,KJFK-LIMC\n")
MODELS = [("FSLTL_B77W_UAE", ""), ("FSLTL_A388_UAE-Emirates", ""), ("FSLTL_TFS_A343_UAE_Historical", ""), ("FSLTL_B738_ZZZZ", "")]
# The test airport as a hub: its one runway, and gates enough
STANDS = tuple(msgspec.structs.replace(GATES[0], index=i, name=f"GATE B {i}", kind="gate_heavy", radius_m=42.0,
                                       lat=0.006 + 0.0012 * (i % 10), lon=-0.02 + 0.0012 * (i // 10)) for i in range(90))


def dubai(fetch=lambda url: FILE, replays="auto", **atc):
    link = AtcLink(runway_in_use=lambda i: "09", runway_for=lambda i, **kw: "09", **atc)
    m = TrafficManager(TrafficSettings(parked=False, gates="none", live_delay_s=0.0, replay_departures=replays), link, picker=ModelPicker(MODELS))
    m.on_airport(msgspec.structs.replace(APT, icao="OMDB", parking=STANDS))
    m.fill.timetable = Timetable(None, fetch)
    m.on_own(own(zulu_h=21.75))
    return m


def run(m, seconds: int, flights=lambda t: [], start: float = NOW) -> None:
    for k in range(seconds):
        m.fill.timetable.load_next()
        if k % 8 == 0:
            m.on_feed(flights(start + k), "adsb.fi", start + k)
        assign(m, m.tick(start + k), start + k)


def test_an_airlines_file_gives_the_legs_here():
    came, went = read_routes(FILE, "OMDB")
    assert ("UAE107", "LCLK") in {(s.callsign, s.destination) for s in went}  # its first leg, not where it ends
    assert ("UAE108", "LCLK") in {(s.callsign, s.origin) for s in came}
    assert not any(s.callsign == "UAE9" and s.origin == "KJFK" for s in came + went)
    assert airlines_for("OMDB", {"UAE", "BAW", "IGO"})[0] == "UAE" and "DAL" not in airlines_for("OMDB", {"UAE"})


def test_an_airport_the_feed_is_blind_to_is_busy_in_a_minute():
    m = dubai()
    run(m, 90)
    live = [p for p in m.planes.values() if p.live and p.object_id is not None]
    inbound = [p for p in live if p.mode != "parked"]
    assert len(inbound) >= 3 and len([p for p in live if p.mode == "parked"]) >= 10
    assert all(p.callsign.startswith("UAE") and "Historical" not in p.title for p in live)  # its airline's own, as today
    assert len({p.callsign for p in live}) == len(live)
    assert m.routes(inbound[0].callsign).destination == "OMDB"
    due = sorted(d.push_t - NOW for d in m.replays.departures.values() if not d.arrived)
    assert due[0] < 180 and due[-1] > 1500  # ... and they go, one after another


def test_nobody_is_added_where_the_real_ones_are_enough():
    def busy(t):
        return [replace(flight(hex_=f"a{i}", callsign=f"QTR{i}", lat=0.12 + 0.07 * i, alt=2500.0 + 1500 * i, t=t), type="B77W")
                for i in range(8)]

    m = dubai()
    run(m, 60, flights=busy)
    assert not [p for p in m.planes.values() if p.key.startswith("live:~") and p.mode != "parked"]


def test_without_the_list_or_turned_off_nothing_is_made_up():
    def none(url):
        raise OSError("no internet")

    m = dubai(fetch=none)
    run(m, 60)
    assert not [p for p in m.planes.values() if p.live]
    off = dubai(replays="off")
    run(off, 60)
    assert not [p for p in off.planes.values() if p.live]


def test_the_users_own_flight_is_never_one_of_them():
    m = dubai(fetch=lambda url: "x\nUAE1,UAE,1,UAE,OMDB-EGLL\nUAE2,UAE,2,UAE,EGLL-OMDB\n", user_callsign=lambda: "UAE2")
    run(m, 60)
    assert not [p for p in m.planes.values() if p.callsign == "UAE2"]


@pytest.mark.parametrize(("hour", "icao", "quiet"), [(2.0, "OMDB", False), (2.0, "EGLL", True), (14.0, "EGLL", False)])
def test_the_small_hours_are_quiet_but_not_at_the_gulfs_hubs(hour, icao, quiet):
    m = dubai()
    m.on_airport(msgspec.structs.replace(APT, icao=icao, parking=STANDS))
    m.on_own(own(zulu_h=hour))
    assert (m.fill.per_hour(icao) < 10) is quiet
