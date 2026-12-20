"""Dubai to Hong Kong in the 777, the marks on it: vectors "for descent" off an arrival with forty miles of it still to fly,
every aircraft frozen by one whose type had no wingspan listed (and the error on screen 530 times), landings into the
runway with no flare, an aircraft told to be followed stopping for the pilot behind it, "number 2" and then first, British
controllers in Hong Kong, "N60 isn't available" for N60R."""

import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import msgspec
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_atc_operations import engine_at_kbfi  # noqa: E402
from test_engine import parked_engine  # noqa: E402
from test_traffic import NOW, assign, flight, manager, of, own  # noqa: E402

from localtc.atc_core.airport.aircraft_size import WINGSPAN_M, wingspan_m  # noqa: E402
from localtc.atc_core.airport.gates import requested  # noqa: E402
from localtc.atc_core.ground_priority import Arbiter, Mover, Pilot, assess  # noqa: E402
from localtc.atc_core.readback.extract import frequencies  # noqa: E402
from localtc.atc_core.readback.normalize import normalize  # noqa: E402
from localtc.atc_core.route import Route, RouteFix  # noqa: E402
from localtc.config import Config  # noqa: E402
from localtc.sim_api import AiGround, AiTrack, ArrivalLeg, ArrivalProcedure  # noqa: E402
from localtc.traffic.manager import Local, Plane  # noqa: E402
from localtc.tts.accents import accent_for  # noqa: E402
from localtc.tts.library import voices_for  # noqa: E402
from localtc.ui.controller import AppController  # noqa: E402

# --- the arrival ---------------------------------------------------------------------------------------------------------

SIER7A = {"SIERA": (21.986667, 113.553333), "CANTO": (21.65073, 113.706969), "MURRY": (21.757881, 113.811658),
          "SILVA": (21.85125, 113.903022), "LIMES": (22.107111, 113.775722)}


def test_the_arrivals_entry_isnt_put_in_the_route_again_after_its_end():
    """SIER7A has an ending for each runway and each starts at SIERA, which the airway R473 brings: changed from 07C to 07L,
    SIERA came again after LIMES, and the flight still short of it was taken for one past the whole arrival, 7,000 ft high."""
    legs = tuple(ArrivalLeg(fix=f, lat=lat, lon=lon, transition=f"RW{r}") for r in ("07C", "07L", "07R")
                 for f, (lat, lon) in SIER7A.items())
    star = ArrivalProcedure(name="SIER7A", legs=legs)
    engine = engine_at_kbfi()
    engine.cfg.star, engine.state.flight.destination = "SIER7A", "VHHH"
    engine._arrivals_at["VHHH"], engine._star_legs["SIER7A"] = (star,), star.legs
    way = [RouteFix("ZUH", 22.222, 113.467, stage="DSC", via="R473"), RouteFix("SIERA", 21.985, 113.553, stage="DSC", via="R473"),
           *(RouteFix(f, *SIER7A[f], stage="DSC", via="SIER7A") for f in ("CANTO", "MURRY", "SILVA", "LIMES")),
           RouteFix("VHHH", 22.309, 113.915, stage="DSC", via="SIER7A")]
    engine.route = Route(tuple(way))
    for runway in ("07L", "07R", "07C"):
        engine._star_for_runway(runway)
        assert [f.ident for f in engine.route.fixes] == [f.ident for f in way], runway


def test_no_vectors_for_descent_off_a_filed_arrival(monkeypatch):
    engine = engine_at_kbfi()
    engine.cfg.star = "SIER7A"
    engine.state.flags.add("descend")
    monkeypatch.setattr(engine, "_being_vectored", lambda own: False)
    monkeypatch.setattr(engine, "_holding", lambda: False)
    asked = []
    monkeypatch.setattr(engine, "geometry", lambda icao: asked.append(icao))
    high = msgspec.structs.replace(own(on_ground=False), alt_indicated_ft=31000.0, vs_fpm=-1500.0)
    assert engine._vectors_for_descent(high, None) is False and not asked  # however high
    engine.cfg.star = ""
    engine._vectors_for_descent(high, None)
    assert asked  # with no arrival, as before


# --- one aircraft's fault, and the rest -------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["B773", "B77F", "B74S", "A35F", "B773/H"])
def test_a_type_known_by_its_family_only_has_a_wingspan(kind):
    assert wingspan_m(kind) > 50.0
    assert all(wingspan_m(code) == span for code, span in WINGSPAN_M.items())


@pytest.mark.faults_passed_over
def test_one_that_cant_be_made_or_a_part_that_fails_leaves_the_others_flying(monkeypatch, caplog):
    m = manager()
    m.on_feed([flight()], "adsb.lol", NOW)
    assign(m, m.tick(NOW))

    def fails(f, now):
        raise KeyError("B773")

    monkeypatch.setattr(m, "_create_on_ground", fails)
    monkeypatch.setattr(m, "_choose", lambda wanted: [(d, f, "departure") for d, f in wanted])
    caplog.set_level("INFO")
    for i in range(1, 6):
        m.on_feed([flight(lat=0.05 - i * 0.001, t=NOW + i), flight(hex_="bad", callsign="CCA794", lat=0.006, ground=True, gs=12, t=NOW + i)],
                  "adsb.lol", NOW + i)
        assert of(AiTrack, m.tick(NOW + i)), i  # the one in the air flown on every second
    assert sum(r.levelname == "ERROR" for r in caplog.records) == 1  # said once, in full
    monkeypatch.setattr(m, "_live", lambda now: 1 / 0)
    for i in range(6, 60):
        m.tick(NOW + i)
    assert sum(r.levelname == "ERROR" for r in caplog.records) == 2


def test_the_same_warning_again_counts_up_on_its_line(tmp_path):
    c = AppController(Config(), plan_path=tmp_path / "plan.json", cache=None)
    sent = []
    c.publish = lambda kind, data: sent.append((kind, data))
    for _ in range(3):
        c.system("Traffic tick failed", "warn")
    c.system("Something else", "warn")
    c.system("Ready", "info")
    c.system("Ready", "info")  # (only warnings are counted)
    assert [(line["text"], line.get("count")) for line in c.radio] == [
        ("Traffic tick failed", 3), ("Something else", None), ("Ready", None), ("Ready", None)]
    assert [d["count"] for kind, d in sent if kind == "radio_repeat"] == [2, 3]


# --- landings ---------------------------------------------------------------------------------------------------------------


def land(m, ground_ft: float, rest_ft: float, report: bool = True) -> tuple[list[AiTrack], Plane]:
    """One flown down the last three miles to 09, the sim's ground ``ground_ft`` (the airport's data says 100)."""
    plane = Plane("live:b1", 8, "FSLTL_B738_ZZZZ", "", callsign="DAL1", object_id=108, mode="landing",
                  local=Local(0.0, -(1500 + 3 * 1852) / 111_320, 1060.0, 90.0, 140.0, -700.0, False, target_kt=140.0,
                              runway=("KTST", "09"), owned=True, started=NOW))
    m.planes[plane.key] = plane
    tracks = []
    for i in range(1, 110):
        if report:
            m.on_ground_under(AiGround(t=float(i), object_id=108, ground_ft=ground_ft, rest_ft=rest_ft))
        tracks += [c for c in m._local(NOW + i) if isinstance(c, AiTrack) and c.object_id == 108]
        if plane.local.on_ground and plane.local.pitch == 0.0:
            break
    return tracks, plane


@pytest.mark.parametrize("ground_ft", [100.0, 133.0, 80.0])
def test_a_landing_flares_onto_the_sims_own_ground_and_lowers_the_nose_gently(ground_ft):
    """Dubai's 30L is 20 ft in the airport data and 52 in the sim, and a 777 sits 19 ft up on its wheels: it came down at
    700 ft a minute to 35 ft, under the runway, and popped up level on it."""
    tracks, plane = land(manager(), ground_ft, 18.0)
    air = [c for c in tracks if not c.on_ground]
    down = [c for c in tracks if c.on_ground]
    floor = ground_ft + 18.0
    assert min(c.alt_ft for c in air) > floor - 1.0  # never through it
    assert down and down[0].alt_ft == pytest.approx(floor)
    assert -330 < air[-1].vs_fpm < 0 and air[-1].pitch > 4.0  # flared
    assert down[0].pitch > 4.0 and down[1].pitch > 4.0  # the mains first, the nose held off ...
    steps = [a.pitch - b.pitch for a, b in zip(down, down[1:])]
    assert max(steps) <= 1.01 and sum(c.pitch > 0 for c in down) >= 6  # ... and eased down
    assert down[-1].pitch == 0.0


def test_the_next_to_land_there_knows_the_runways_height_from_the_start():
    m = manager()
    land(m, 133.0, 18.0)
    assert m._touch_ground[("KTST", "09")] == 133.0
    assert m._touch_ground.get(("KTST", "27")) is None
    tracks, _ = land(m, 133.0, 18.0, report=False)
    air = [c for c in tracks if not c.on_ground]
    assert min(c.alt_ft for c in air) > 133.0 and [c for c in tracks if c.on_ground][0].alt_ft > 140.0


# --- on the ground ------------------------------------------------------------------------------------------------------------


def test_the_one_being_followed_goes_on_when_the_pilot_closes_up_behind_it():
    """Told "you're behind the A321, follow it", the pilot closed up in its turn, and it stopped dead to give way to them."""
    path = ((22.31632, 113.92428), (22.31599, 113.92518))
    pilot = Pilot(22.31641, 113.92377, 74.0, 9.0, path, span_m=64.8)
    ahead = Mover(object_id=1, lat=22.31641, lon=113.92418, hdg=104.0, gs_kt=6.0, path=((22.31632, 113.92448), (22.31599, 113.92518)),
                  span_m=35.8, callsign="VN-A622", kind="A321")
    assert assess(pilot, ahead)[0] == "pilot_follows"
    assert Arbiter().update(pilot, [ahead], 0.0)[1].kind == "pilot_follows"
    # One the pilot stands in front of still stops short of them.
    facing = replace(ahead, hdg=270.0, path=((22.31641, 113.92300),))
    assert assess(Pilot(22.31641, 113.92377, 180.0, 0.0, (), span_m=64.8), facing)[0].startswith("traffic")


def test_one_taxiing_never_brakes_for_the_pilot_behind_it():
    m = manager()
    plane = Plane("live:b1", 8, "FSLTL_A321_ZZZZ", "", callsign="DAL1", object_id=108, mode="taxi_in",
                  local=Local(0.006, 0.0, 100.0, 90.0, 10.0, 0.0, True, runway=("KTST", "09"), owned=True, started=NOW))
    plane.local.follow = SimpleNamespace(gs_kt=10.0)
    m.on_own(own(lat=0.006, lon=-30.0 / 111_320))  # 30 m behind it
    assert m._guard_kt(plane, plane.local) is None
    m.on_own(own(lat=0.006, lon=40.0 / 111_320))  # in front of it
    assert m._guard_kt(plane, plane.local) is not None


def test_one_aircraft_using_a_runway_in_use_makes_crossing_it_towers(monkeypatch):
    engine = engine_at_kbfi()
    use = {"07C": (1, True), "25R": (0, True), "16": (3, False), "34": (4, False)}
    monkeypatch.setattr(engine, "_runway_use_now", lambda geo, runway: use[runway])
    assert [engine._towers_to_cross(None, r) for r in use] == [True, False, False, True]


# --- delivery, the gate, what was heard -----------------------------------------------------------------------------------------


def test_number_two_for_clearance_waits_after_its_said():
    """Delivery's frequency busy with the one before, "stand by" and the clearance went out in one breath."""
    engine, me = parked_engine(destination="KBFI", cruise_ft=12000, standby_chance=1.0)
    engine.state.aircraft = msgspec.structs.replace(me, t=500.0)
    engine._scheduled = [SimpleNamespace(instruction_id="clearance.ifr_sid", due=430.0), SimpleNamespace(instruction_id="common.info", due=430.0)]
    engine._after_standby(40.0)
    assert [i.due for i in engine._scheduled] == [540.0, 430.0]


def test_a_gates_side_is_kept_and_not_the_next_word():
    for said, gate in (("request taxi to gate N60R", "N60R"), ("gate november six zero romeo", "N60R"), ("taxi to gate Echo 9 please", "E9"),
                       ("gate 46B", "46B"), ("we'd like gate B25 a bit later", "B25")):
        assert requested(normalize(said)) == gate, said


def test_a_frequency_with_one_digit_too_many_is_the_one_given():
    assert frequencies(normalize("Departure 1251025, Emirates 382"), 121.025) == [121.025]
    assert frequencies(normalize("Departure 1251025, Emirates 382"), 118.35) == []


def test_hong_kongs_controllers_are_from_hong_kong():
    accent = accent_for("en-HK")
    assert accent.id == "hk"
    for sex in ("F", "M"):
        pool = voices_for(accent, sex)
        assert len(pool) >= 6 and all(v.startswith("z") for v in pool)


def test_the_ground_under_one_standing_is_asked_again_as_the_user_comes_nearer():
    """Far from the user the sim's ground is a coarse mesh: an A320 parked with them twelve miles out stood 67 ft up."""
    from helpers.sim_fakes import FakeSimConnect
    from test_sim_bridge import FAST

    from localtc.sim_bridge.simconnect_source import SimConnectSource

    source, fake, asked = SimConnectSource(FAST, dll_factory=lambda: FakeSimConnect()), FakeSimConnect(), []
    source._ai_tracks, source._ai_physics_off, source._ai_rest_wait = {}, {}, {}
    source._steer_ai = source._set_ai_var = lambda *a: None
    fake.request_data_on_sim_object = lambda handle, request, *a: asked.append(request)
    source._position = (22.3128, 113.70)
    source._track_ai(fake, 0, AiTrack(object_id=7, lat=22.3128, lon=113.9158, on_ground=True, gs_kt=0.0))
    track = source._ai_tracks[7]
    track.ground_ft = 100.6
    counts = []
    for lon in (113.70, 113.70, 113.80, 113.80, 113.90, 113.914, 113.914, 113.9157):
        source._position = (22.3128, lon)
        asked.clear()
        source._ask_ground(fake, 0, track, 22.3128, 113.9158, 1.0)
        counts.append(len(asked))
    assert counts == [1, 0, 1, 0, 1, 1, 0, 0]


def test_the_gates_arent_asked_for_at_every_airstrip_nor_again_and_again(tmp_path, monkeypatch):
    from localtc import gate_data

    asked, now = [], [1000.0]

    def refused(icao):
        asked.append(icao)
        raise OSError("HTTP Error 406: Not Acceptable")

    monkeypatch.setattr(gate_data.time, "monotonic", lambda: now[0])
    store = gate_data.GateStore(tmp_path, fetcher=refused, background=False)
    for icao in ("ZNT9Y", "ZS8A1", "ZGZH", "ZGGG", "VHHH"):
        assert store.get(icao) is None
    assert asked == ["ZGZH"]  # no made-up codes; and after one refused, a rest
    now[0] += 61
    store.get("VHHH")
    now[0] += 61
    store.get("ZGGG")
    assert asked == ["ZGZH", "VHHH"]  # a longer one after the second
    now[0] += 60
    store.get("ZGGG")
    assert asked[-1] == "ZGGG"
