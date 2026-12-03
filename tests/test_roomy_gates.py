"""Gates the scenery calls small with an airliner's room around them (Bogotá's: 9 to 15 m, 39 to 84 m apart): an
A320 or a 737 parks there, the airport's own airline at them, a heavy at the roomiest when the scenery has no gate that
big, and a replayed departure takes the place of one LocalTC parked there when every gate is taken."""

from test_replayed_departures import rows
from test_traffic import APT, MODELS, NOW, manager, of
from test_traffic import own as own_at

from localtc.atc_core.airport.geometry import ROOM_MAX_M, AirportGeometry
from localtc.sim_api import Airport, ParkingSpot, RemoveAiAircraft, SpawnAiAircraft
from localtc.traffic.ground import free_stand
from localtc.traffic.manager import TrafficManager, TrafficSettings
from localtc.traffic.models import ModelPicker

M_LON = 1 / 111_320.0  # a metre east, at the equator


def gate(i, metres_east, radius=11.0, kind="gate_small"):
    return ParkingSpot(index=i, name=f"GATE {i + 1}", kind=kind, lat=0.006, lon=metres_east * M_LON,
                       heading_true=180.0, radius_m=radius)


# Three "small" gates 40 m apart, two 20 m apart (a regional jet's), one 280 m from the next.
ROOMY = (gate(0, 0), gate(1, 40), gate(2, 80), gate(3, 300, 10.0), gate(4, 320, 10.0), gate(5, 600, 9.0))
BOGOTA = Airport(icao="SKTS", lat=0.0, lon=0.0, elev_ft=100.0, runways=APT.runways, parking=ROOMY)


def test_a_small_gate_with_room_takes_an_a320_a_tight_one_doesnt_and_none_is_called_a_heavys():
    radii = AirportGeometry(BOGOTA).stand_radii
    assert radii[0] >= 17.0 and radii[1] >= 17.0  # 40 m apart: an A320's 36 m wings, 4 m between them
    assert radii[3] == radii[4] == 10.0  # 20 m apart: as the scenery has it
    assert radii[5] == ROOM_MAX_M  # 280 m from the next: an A321's at most this way


def test_an_a320_is_given_a_roomy_small_gate_and_a_heavy_the_roomiest_when_none_is_that_big():
    geo = AirportGeometry(BOGOTA)
    assert free_stand(geo, [], 35.8, [], seed="AVA1") in (0, 1, 2, 5)
    assert free_stand(geo, [], 60.1, [], seed="AVA26") == 5  # the 787: only the one with 280 m either side
    big = Airport(icao="SKTS", lat=0.0, lon=0.0, elev_ft=100.0, runways=APT.runways,
                  parking=ROOMY + (gate(6, 900, 32.0, "gate_heavy"),))
    assert free_stand(AirportGeometry(big), [], 60.1, [], seed="AVA26") == 6  # the scenery's own heavy gate


def test_the_gates_filler_parks_airliners_at_roomy_small_gates_not_regional_jets():
    m = TrafficManager(TrafficSettings(parked=False, live_delay_s=0.0, gates="fixed", max_gates=6), None,
                       picker=ModelPicker(MODELS))
    m.on_airport(BOGOTA)
    m.on_own(own_at(lat=0.02))
    spawned, now = [], NOW
    for _ in range(40):
        now += 5.0
        spawned += of(SpawnAiAircraft, m.tick(now))
    at = {round(s.lon / M_LON): s.title for s in spawned}
    assert {0, 40, 80, 600} <= set(at)
    assert not any("CRJ" in at[x] for x in (0, 40, 80, 600)), at  # an airliner's room: an airliner
    assert all("CRJ" in at[x] for x in (300, 320) if x in at), at  # a regional jet's: a regional jet


def test_a_replayed_departure_takes_the_place_of_one_parked_to_fill_the_gates():
    m = manager(replay_departures="on", gates="fixed", max_gates=4)
    m.on_feed([], "adsb.lol", NOW)
    now = NOW
    for _ in range(40):  # every gate filled
        now += 5.0
        m.tick(now)
    filler = {p.key for p in m.planes.values() if p.key.startswith("parked:")}
    assert len(filler) == 4
    m.replays.add_opensky(rows(("abc123", "UAL123", now - 20 * 60, "KDEN")), "KTST")
    d = m.replays.departures["abc123"]
    d.type, d.registration, d.looked = "B738", "N37554", True
    out = m.tick(now + 1)
    assert d.state == "loaded"
    assert len([s for s in of(SpawnAiAircraft, out) if s.tail == "N37554"]) == 1
    gone = filler - {p.key for p in m.planes.values()}
    assert len(gone) == 1 and len(of(RemoveAiAircraft, out)) <= 1  # the one at its gate, taken away
