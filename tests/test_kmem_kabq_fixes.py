"""A freighter into Albuquerque beside VATSIM: the approach asked for by its letter, the cargo ramp, the check-in the
copilot dropped, the arrival nobody described; and what an uninstall leaves behind."""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import msgspec
import pytest

from localtc import uninstall
from localtc.atc_core import airlines, procedures
from localtc.atc_core.airport import AirportGeometry, gates as stands
from localtc.atc_core.airport.approaches import Aircraft, lettered, options
from localtc.atc_core.atis.board import density_altitude_due
from localtc.atc_core.engine import AtcEngine, EngineConfig
from localtc.atc_core.facilities import Facility
from localtc.atc_core.phraseology import speech
from localtc.atc_core.readback.extract import approach_letter
from localtc.atc_core.readback.intents import match_intents
from localtc.atc_core.readback.interpreter import Interpretation
from localtc.atc_core.readback.normalize import normalize
from localtc.atc_core.route import RouteFix
from localtc.atc_core.session import Clearance
from localtc.atc_core.sim_flights import aircraft_type
from localtc.atc_core.values import Approach, clean_sim_name
from localtc.config import Config
from localtc.copilot import Copilot
from localtc.sim_api import Airport, AirportData, ApproachesData, ArrivalData, OwnshipState
from localtc.sim_bridge.xplane.datarefs import identity

REAL = Path(__file__).parent / "fixtures" / "airports_real"
APPROACH = Facility("approach", "Albuquerque Approach", 123.9, "KABQ")
CENTER = Facility("center", "Albuquerque Center", 127.85)
GROUND = Facility("ground", "Albuquerque Ground", 121.9, "KABQ")
B757 = Aircraft("B752", True)


@pytest.fixture(scope="module")
def airport() -> Airport:
    return msgspec.json.decode((REAL / "KABQ.json").read_bytes(), type=Airport)


@pytest.fixture
def engine(airport) -> AtcEngine:
    known = json.loads((REAL.parent / "kabq_procedures.json").read_text())
    engine = AtcEngine(EngineConfig(callsign="FDX876", origin="KMEM", destination="KABQ", star="COLTR4", cruise_ft=34000, seed=3))
    engine.handle(AirportData(t=0.0, airport=airport))
    engine.handle(msgspec.convert({"t": 0.0, **{k: v for k, v in known["approaches"].items() if k != "type"}}, ApproachesData))
    engine.handle(msgspec.convert({"t": 0.0, **{k: v for k, v in known["arrival"].items() if k != "type"}}, ArrivalData))
    engine.state.flight.origin, engine.state.flight.destination = "KMEM", "KABQ"
    engine.state.flight.aircraft_type = "B752"
    engine._scheduled.clear()
    return engine


def own(t: float = 10.0, **kw) -> OwnshipState:
    base = dict(lat=34.957, lon=-106.108, alt_msl_ft=12900, alt_indicated_ft=12900, alt_agl_ft=6500, altimeter_inhg=29.56,
                hdg_mag=264, hdg_true=272, ias_kt=250, gs_kt=285, vs_fpm=-1500, on_ground=False, squawk="1562",
                xpdr_mode="alt", com1_mhz=123.9, com2_mhz=121.5)
    return OwnshipState(t=t, **{**base, **kw})


# --- the approach ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("said", "letter"), [
    ("Albuquerque Approach, can we get the RNAV Zulu Approach? FedEx 876.", "Z"),
    ("request RNAV yankee runway two six", "Y"), ("request the ILS zulu 34 right", "Z"), ("request the ILS runway 8", ""),
    ("request the RNAV approach, FedEx 876", ""),
])
def test_the_approachs_letter_is_heard(said, letter):
    assert approach_letter(normalize(said)) == letter


def test_the_zulu_asked_for_is_the_zulu_given(engine):
    """ "Can we get the RNAV Zulu" got "expect RNAV (RNP) Y"."""
    engine._star_legs.clear()  # (the arrival would pick it by itself)
    engine.state.aircraft = own()
    engine._assign(arrival_runway="26")
    request = Interpretation(kind="request", intent="request_runway", values={"approach": "RNAV"},
                             text="Albuquerque Approach, can we get the RNAV Zulu Approach? FedEx 876.")
    engine._runway_request(request, APPROACH, 10.0, engine.state.aircraft)
    call = engine._scheduled[-1]
    assert call.instruction_id == "common.expect_approach"
    assert (call.slots["approach"].kind, call.slots["approach"].suffix, call.slots["approach"].runway) == ("RNP", "Z", "26")


def test_the_approach_cleared_already_is_said_again_when_asked_for(engine):
    engine.state.aircraft = own()
    given = Approach("RNP", "26", "Z")
    engine._assign(arrival_runway="26", approach=given.display)
    engine.state.issued["approach.cleared_star"] = SimpleNamespace(instruction_id="approach.cleared_star",
                                                                   slots={"approach": given}, facility=APPROACH)
    engine.state.clearances["approach"] = Clearance("approach", "approach.cleared_star", "approach", 5.0)
    for text, answer in (("can we get the RNAV Zulu approach", "approach.cleared_star"),
                         ("can we get the RNAV Yankee approach", "common.unable")):
        engine._scheduled.clear()
        engine._runway_request(Interpretation(kind="request", intent="request_runway", values={"approach": "RNAV"}, text=text),
                               APPROACH, 10.0, engine.state.aircraft)
        assert engine._scheduled[-1].instruction_id == answer


def test_a_letter_the_runway_hasnt_is_not_another_ones(airport, engine):
    assert lettered(airport, "26", "RNAV", "X", B757) is None
    engine.state.aircraft = own()
    engine._assign(arrival_runway="26")
    assert engine._set_arrival(None, "RNAV", own(), "X") is None


def test_the_approach_starts_where_the_filed_arrival_ends(engine):
    """COLTR4 to runway 26 ends at TACOH: the RNAV Z's, not the Y's on the other side of the field."""
    assert procedures.star_end(engine._star_legs["COLTR4"], "26") == "TACOH"
    engine.state.aircraft = own()
    assert engine._approach_for("26", has_ils=False, requested="RNAV").suffix == "Z"


def test_an_rnp_approach_comes_after_a_gps_one_with_a_glidepath(airport):
    """RNP AR takes an authorization: runway 03's RNAV (GPS) Y before its RNAV (RNP) Z."""
    kinds = [o.approach.kind for o in options(airport, "03", B757)]
    assert kinds.index("RNAV") < kinds.index("RNP")


def test_an_approach_never_said_is_said_at_the_check_in(engine):
    """The centre's "descend via" picks an approach without a word of it, and approach took it as said: no arrival
    information at all."""
    engine.state.aircraft = own()
    engine.state.phase = "ARRIVAL"
    engine._via_floor = 10000
    plan = engine._arrival_plan(engine.state.aircraft)["approach"]
    engine._assign(approach=plan.display, arrival_runway=plan.runway)
    engine._checkin_answer(10.0, APPROACH, engine.state.aircraft)
    assert engine._scheduled[-1].instruction_id == "approach.checkin_descend_via"
    engine._scheduled.clear()
    engine._approach_said.add(plan.display)  # said already: not again
    engine._checkin_answer(20.0, APPROACH, engine.state.aircraft)
    assert engine._scheduled[-1].instruction_id == "approach.checkin_roger"


def test_density_altitude_is_for_warm_days():
    assert not density_altitude_due(5355, 2.2) and density_altitude_due(5355, 24.0)
    assert not density_altitude_due(300, 40.0) and density_altitude_due(7100, 16.0)


# --- runway heading -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("phase", ["DEPARTURE", "CRUISE"])
def test_a_flight_on_runway_heading_is_turned_on_course_by_the_centre(engine, phase):
    """Level at a low cruise already, the centre said nothing and took it as done: the pilot had to ask."""
    engine.route = type(engine.route)((RouteFix("FISTO", 36.0, -108.0, via="DCT"),))
    engine.state.issued["tower.takeoff"] = SimpleNamespace(slots={}, facility=GROUND)
    engine.state.phase = phase
    engine.state.aircraft = own(alt_indicated_ft=9000, vs_fpm=0)
    engine._checkin(10.0, CENTER, engine.state.aircraft)
    direct = [s for s in engine._scheduled if "fix" in s.slots]
    assert len(direct) == 1 and direct[0].slots["fix"] == "FISTO"
    engine._scheduled.clear()
    engine._checkin(20.0, CENTER, engine.state.aircraft)
    assert not [s for s in engine._scheduled if "fix" in s.slots]  # once


# --- with a network ---------------------------------------------------------------------------------------------------

def test_an_online_controllers_flight_owes_localtc_no_clearance(engine):
    assert not engine._online_has()
    engine.online_tuned = object()
    assert engine._online_has()
    engine.online_tuned, engine.online_best = None, object()
    assert engine._online_has()


def test_a_check_in_dropped_by_a_moments_tuning_is_made_on_the_way_back(engine):
    copilot = Copilot(engine, mode="full")
    engine.state.phase = "CRUISE"
    copilot._checkin_owed = CENTER, 100.0
    engine.state.comms.tuned = None
    copilot._initiate(110.0)
    assert not copilot._queue  # not back yet
    engine.state.comms.tuned = CENTER
    copilot._initiate(120.0)
    assert [q.kind for q in copilot._queue] == ["checkin"] and copilot._checkin_owed is None
    copilot._queue.clear()
    copilot._checkin_owed, copilot._pilot_said_t = (CENTER, 100.0), 118.0  # the pilot called them
    copilot._initiate(130.0)
    assert not copilot._queue


# --- parking ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("said", "ramp"), [
    ("Albuquerque Ground, need a taxi to cargo ramp", "cargo ramp"),
    ("parking ramp for cargo is all labeled too small", "cargo ramp"),
    ("FedEx 876 needs to taxi to FedEx Ship Center via Foxtrot", "FedEx ramp"),
    ("request taxi to the general aviation ramp", "general aviation ramp"),
    ("FedEx 876, request taxi to the ramp", None), ("FedEx 876, clear of runway 26", None),
])
def test_a_whole_ramp_is_asked_for(said, ramp):
    found = stands.requested_ramp(normalize(said))
    assert (found.name if found else None) == ramp


@pytest.mark.parametrize(("said", "label"), [
    ("need a taxi to cargo ramp. Space 84 will do.", "84"), ("taxi to parking 40", "40"), ("spot 12, please", "12"),
    ("we'll be at parking 5 minutes", None),
])
def test_a_ramps_spot_is_asked_for_by_its_number(said, label):
    assert stands.requested(normalize(said)) == label


def test_a_freighter_goes_to_the_cargo_ramp_and_a_passenger_flight_to_a_gate(airport):
    """A FedEx 757 was given passenger gate B1. (Albuquerque's scenery marks no cargo stands: its biggest GA ones.)"""
    geo = AirportGeometry(airport)
    assert "FDX" in airlines.CARGO and "KZR" not in airlines.CARGO
    freight = stands.assign(geo, airline=True, aircraft_type="B752", traffic=(), seed="FDX876", cargo=True)
    assert freight.word == "parking" and freight.spot.radius_m > 25
    assert stands.assign(geo, airline=True, aircraft_type="B738", traffic=(), seed="SWA1").word == "gate"


def taxi(engine, text: str):
    engine._scheduled.clear()
    engine.state.aircraft = here = own(lat=35.0437, lon=-106.6300, on_ground=True, alt_indicated_ft=5331, alt_agl_ft=0, gs_kt=0,
                                       ias_kt=0, vs_fpm=0)
    engine.state.phase = "TAXI_IN"
    engine.tracker.context = replace(engine.tracker.context, airport=engine.geometry("KABQ"))
    words = normalize(text)
    engine._taxi_in(10.0, GROUND, here, requested=stands.requested(words), to_ramp=engine._ramp_asked(text))
    call = engine._scheduled[-1]
    return call.slots["gate"]


def test_ground_sends_the_flight_to_the_ramp_or_the_spot_asked_for(engine):
    assert taxi(engine, "needs to taxi to FedEx Ship Center") == "the FedEx ramp"
    assert engine.state.assignments.gate == "FedEx ramp" and engine._gate_now_taken(engine.state.aircraft) is None
    assert taxi(engine, "need a taxi to cargo ramp. Space 84 will do.") == "Parking 84"
    assert not engine._ramp_name


def test_how_a_ramp_is_said():
    assert speech.gate("the cargo ramp") == "the cargo ramp" and speech.gate("the UPS ramp") == "the U P S ramp"
    assert speech.gate("the FedEx ramp") == "the FedEx ramp" and speech.gate("Gate B25") == "gate bravo two five"


def test_a_spot_too_small_by_the_scenery_is_the_pilots_to_take(engine):
    ok, why = engine.request_gate("KABQ", "Parking 84")
    assert ok and "small for your aircraft" in why


# --- words ---------------------------------------------------------------------------------------------------------------

def test_has_the_traffic_is_traffic_in_sight():
    found = match_intents(normalize("FedEx 876 has the traffic"))[0]
    assert found.intent == "traffic_report" and found.values["traffic"] == "in_sight"


def test_a_kind_of_aircraft_is_no_type():
    """X-Plane's Beluga carries "JETS" where the type goes: the Live Map showed it."""
    assert clean_sim_name("JETS") == "" and clean_sim_name("B738") == "B738"
    beluga = identity({"icao": "JETS", "name": "Airbus A300-600ST Beluga", "tail": "F-GSTA"}, 0.0)
    assert aircraft_type(beluga.atc_model, beluga.title) == "A3ST"
    engine = AtcEngine(EngineConfig(callsign="BGA113B"))
    engine.handle(beluga)
    assert engine.state.flight.aircraft_type == "A3ST"


# --- uninstalling ----------------------------------------------------------------------------------------------------------

def files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def pc(tmp_path, monkeypatch):
    data, app, community = tmp_path / "data", tmp_path / "app", tmp_path / "sim" / "Community"
    for path in (data / "models/faster-whisper-base.en/model.bin", data / "voices/kokoro/voices.bin", data / "settings.toml",
                 data / "logbook.db", app / "recordings/one/session.jsonl", community / "localtc-panel/manifest.json",
                 community / "someone-elses/manifest.json"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    asked = []
    monkeypatch.setattr(uninstall, "data_dir", lambda: data)
    monkeypatch.setattr(uninstall, "load_config", lambda path: Config())
    monkeypatch.setattr(uninstall, "ollama_models", lambda cfg: asked.append("ollama"))
    monkeypatch.setattr(uninstall, "sign_ins", lambda: asked.append("sign-ins"))
    monkeypatch.setattr("localtc.simpkg.community_folders", lambda roots=None: [community])
    return SimpleNamespace(data=data, app=app, community=community, asked=asked)


def test_an_uninstall_with_everything_ticked_leaves_nothing(pc):
    assert uninstall.main(["--root", str(pc.app), "--models", "--data"]) == 0
    assert not pc.data.exists() and pc.asked == ["ollama", "sign-ins"]
    assert files(pc.community) == {"someone-elses/manifest.json"}


def test_the_logbook_and_recordings_can_be_kept(pc):
    assert uninstall.main(["--root", str(pc.app), "--models"]) == 0
    assert files(pc.data) == {"settings.toml", "logbook.db", "recordings/one/session.jsonl"} and pc.asked == ["ollama"]


def test_the_models_can_be_kept(pc):
    assert uninstall.main(["--root", str(pc.app), "--data"]) == 0
    assert files(pc.data) == {"models/faster-whisper-base.en/model.bin", "voices/kokoro/voices.bin"}


def test_a_models_folder_of_the_pilots_own_loses_only_localtcs(tmp_path):
    own_dir = tmp_path / "ai"
    for name in ("faster-whisper-small.en/model.bin", "llama.gguf", "en_US-libritts_r-medium.onnx", "holiday.json"):
        (own_dir / name).parent.mkdir(parents=True, exist_ok=True)
        (own_dir / name).write_text("")
    cfg = Config()
    cfg.voice.models_dir = cfg.tts.voices_dir = str(own_dir)
    uninstall.models(cfg, tmp_path / "data")
    assert files(own_dir) == {"llama.gguf", "holiday.json"}


def test_only_localtcs_models_leave_ollama():
    class Backend:
        gone = []

        def status(self):
            return SimpleNamespace(reachable=True, has=lambda m: True)

        def delete(self, model):
            self.gone.append(model)
            return True

    cfg = Config()
    uninstall.ollama_models(cfg, Backend())
    assert Backend.gone == [cfg.llm.model]
    cfg.llm.base_url = "http://192.168.1.20:11434"  # another computer's
    uninstall.ollama_models(cfg, Backend())
    assert Backend.gone == [cfg.llm.model]


def test_the_uninstaller_runs_it_before_the_folder_goes():
    nsi = (Path(__file__).parents[1] / "installer" / "localtc.nsi").read_text(encoding="utf-8")
    assert nsi.index("-m localtc.uninstall") < nsi.index('RMDir /r "$INSTDIR"\n  DeleteRegKey')
    assert "MUI_UNPAGE_COMPONENTS" in nsi and "--models" in nsi and "--data" in nsi
