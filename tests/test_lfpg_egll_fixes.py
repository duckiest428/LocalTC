"""A flight from Paris to Heathrow (an A220): the SID given at Paris, its push and start, the descent and the vectors
into Heathrow, the ground vehicles, the cabin's goodbyes, the voices; and the settings LocalTC now manages itself."""

import json
import math
from types import SimpleNamespace

import pytest
from test_atc_operations import engine_at_kbfi
from test_ground import crew, state_with

from localtc.atc_core import procedures
from localtc.atc_core.engine import ONWARD_MAX_NM, WHEN_ESTABLISHED, _path_nm
from localtc.atc_core.route import RouteFix
from localtc.config import FIXED, _managed, load_config
from localtc.languages import radio_language
from localtc.traffic.manager import TrafficManager
from localtc.tts.persona import Casting, persona_for
from localtc.turnaround_plan import profile_for

# --- the clearance at Paris ------------------------------------------------------------------------------------------


def _sid(name: str, runways: tuple[str, ...], fixes: tuple[str, ...] = ()):
    return SimpleNamespace(name=name, runways=runways, fixes=fixes, enroute=())


def test_a_sid_the_sim_names_shorter_is_the_one_given():
    """Paris, OPAL6E filed, 08L in use: the sim's navdata has OPA7HL (its names cut shorter), and the clearance gave
    "radar vectors" and no SID."""
    known = [_sid("AGO7HL", ("08L", "09R")), _sid("OPA7AD", ("27L", "27R")), _sid("OPA7HL", ("08L", "09R"))]
    assert procedures.sid_for_runway(known, "08L", "OPAL6E") == "OPA7HL"
    assert procedures.sid_for_runway(known, "27L", "OPAL6E") == "OPA7AD"


def test_the_fix_after_the_sid_is_never_the_top_of_climb():
    """ "Radar vectors to TOC": the plan's top of climb taken for the first fix past the SID."""
    engine = engine_at_kbfi()
    engine.route = type(engine.route)((
        RouteFix("PG263", 49.0, 2.4, stage="CLB", via="OPAL6E"), RouteFix("TOC", 49.3, 2.2, stage="CLB", via="OPAL6E"),
        RouteFix("OPALE", 49.9, 1.9, stage="CRZ", via="OPAL6E"), RouteFix("KESAX", 50.1, 1.7, stage="CRZ", via="DCT")))
    assert engine._after_sid("OPAL6E") == "KESAX"


# --- the push at Paris -------------------------------------------------------------------------------------------------


def test_the_ramp_asks_which_way_with_an_or():
    c = crew()
    assert c._names(["nose left", "nose right"], either=True) == "nose left or nose right"
    assert c._names(["catering", "fuel"]) == "catering and fuel"


def test_de_iced_at_the_gate_the_engines_wait_for_the_push_to_end():
    """GSX: don't start until stopped, after de-icing; LocalTC's ramp said "cleared to start engines" as the push began
    (GSX's de-icing service back to "available" by then)."""
    c = crew()
    assert not c._start_after_push()
    c._deiced_t = 1000.0
    assert c._start_after_push()
    c = crew()
    c.state = state_with(c, message="Do not start engines until the pushback is complete")
    assert c._start_after_push()


def test_the_airport_the_traffic_is_at_has_runways():
    """Paris's stands: the sim's nearest "airport" was VOLC3, a point with no runways, and Paris's real departures were
    replayed there."""
    own = SimpleNamespace(lat=49.0070, lon=2.5894, on_ground=True)
    volc3 = SimpleNamespace(lat=49.0071, lon=2.5893, runways=())
    lfpg = SimpleNamespace(lat=49.0097, lon=2.5479, runways=("08L",))
    fake = SimpleNamespace(own=own, airports={"VOLC3": volc3, "LFPG": lfpg})
    assert TrafficManager._vehicles_at(fake) == "LFPG"


# --- the arrival into Heathrow --------------------------------------------------------------------------------------


def test_the_descent_profile_goes_round_to_the_final():
    """Heathrow's ALES1H ends at BIG, south-east; 09L's final starts ten miles west of the field. London turned the flight
    off the arrival "for descent" a minute past its top of descent, the straight line making it 4,700 ft high."""
    engine = engine_at_kbfi()
    engine.state.flight.destination = "KBFI"
    engine._assign(arrival_runway="14R")
    geo = engine.geometry("KBFI")
    end = geo.end("14R")
    points = engine._route_points()
    # Coming from beyond the far end (the runway's own direction, past the field): round to the final, more miles.
    hx, hy = math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true))
    beyond = geo.frame.to_latlon(end.threshold[0] + hx * 30 * 1852, end.threshold[1] + hy * 30 * 1852)
    behind = geo.frame.to_latlon(end.threshold[0] - hx * 30 * 1852, end.threshold[1] - hy * 30 * 1852)
    far = engine._round_to_final_nm(SimpleNamespace(lat=beyond[0], lon=beyond[1]), geo, points, None)
    near = engine._round_to_final_nm(SimpleNamespace(lat=behind[0], lon=behind[1]), geo, points, None)
    assert far > 15.0 and near < 2.0


def test_a_long_transition_from_the_arrivals_end_is_flown_by_vectors():
    """BIG to IAA10, the ILS 09L's transition: 45 miles round. Not cleared "via" it unsaid 15 miles before BIG."""
    big = [SimpleNamespace(lat=51.331, lon=0.035), SimpleNamespace(lat=51.367, lon=-0.654),
           SimpleNamespace(lat=51.371, lon=-0.733), SimpleNamespace(lat=51.429, lon=-0.792), SimpleNamespace(lat=51.476, lon=-0.752)]
    assert _path_nm(big) > ONWARD_MAX_NM
    assert "approach.cleared_star_descend_tower" in WHEN_ESTABLISHED


def test_a_transition_leg_with_no_place_is_skipped_not_fatal():
    """Into Paris on the KEPE9W: a leg of the approach's transition with no position in the sim's navdata (a course or
    an altitude to fly) made every position fail in ATC, silent for the rest of the flight."""
    from localtc.sim_api.events import ApproachFix

    way = (ApproachFix(ident="KEPER", lat=49.2, lon=2.9), ApproachFix(ident="", lat=None, lon=None),
           ApproachFix(ident="MOPAR", lat=49.1, lon=2.8))
    assert 0 < _path_nm(way) < 10


# --- the cabin's goodbyes, the voices -------------------------------------------------------------------------------


def test_a_line_said_last_flight_is_said_another_way(tmp_path):
    """ "'Get home safely tonight', too many times: it's getting stale"."""
    import re

    from localtc.crew.cabin import CabinCrew
    from localtc.crew.cabin_lines import LINES

    path = tmp_path / "said.json"
    first = CabinCrew(seed=1)
    first.remember(path)
    # A flight whose every fact is known (each wording can be said)
    values = {n: "X" for manner in LINES["goodbye"].values() for w in manner for n in re.findall(r"{(\w+)}", w)}
    said = first._template("goodbye", values)
    assert said is not None
    first._said("goodbye", said)
    again = CabinCrew(seed=1)  # the same flight's seed: the same wording, but for the memory
    again.remember(path)
    assert again._template("goodbye", values) != said
    assert json.loads(path.read_text(encoding="utf-8"))["goodbye"] == [said]


def test_a_controller_has_the_same_voice_flight_after_flight(tmp_path):
    """ "Each person keeps their voice": Heathrow Tower's, even when another flight's pilot met first took it."""
    pool = ["v1", "v2", "v3", "v4"]
    path = tmp_path / "cast.json"
    one = Casting()
    one.remember(path)
    voice = one.cast(persona_for("Heathrow Tower"), pool)
    two = Casting()
    two.remember(path)
    two.cast(persona_for("BAW12", "chatter"), [voice])  # (a pilot of another flight, met first, given that voice)
    assert two.cast(persona_for("Heathrow Tower"), pool) == voice
    three = Casting()
    three.remember(path)
    three.cast(persona_for("Heathrow Ground"), [voice])  # another controller has it: not shared with them
    assert three.cast(persona_for("Heathrow Tower"), pool) != voice
    assert "BAW12" not in json.loads(path.read_text(encoding="utf-8"))


# --- the settings LocalTC manages -------------------------------------------------------------------------------------


@pytest.mark.parametrize("section,key,value", [
    ("atc", "unscripted", False), ("atc", "callsign_check", False), ("session", "auto_stop_at_gate", False),
    ("atc", "phraseology", "faa"), ("atc", "language", "en"), ("traffic", "atc_control", False),
    ("atc", "traffic_runways", False), ("crew", "repeat_atc", True), ("cabin", "show_log", False),
    ("turnaround", "profile", "low_cost"), ("tts", "radio_effect", False), ("tts", "atis", False), ("tts", "copilot", False)])
def test_a_choice_saved_before_is_no_longer_the_pilots(section, key, value):
    assert (section, key) in FIXED
    assert key not in _managed({section: {key: value}}).get(section, {})


def test_atc_talks_in_the_language_picked():
    cfg = load_config(settings=None)
    cfg.ui.language, cfg.crew.language = "fr", "de"
    assert radio_language(cfg) == "fr"


def test_an_airline_not_known_has_a_balanced_turnaround():
    assert profile_for("auto", "N123AB", 180).id == "balanced"
    assert profile_for("auto", "AFR1360", 130).id == "full_service"
    assert profile_for("auto", "RYR12", 189).id == "low_cost"


def test_a_small_computer_hears_with_the_quickest_model(monkeypatch):
    from localtc.stt import whisper

    monkeypatch.setattr(whisper.os, "cpu_count", lambda: 4)
    assert whisper.auto_model(False) == "tiny.en" and whisper.auto_model(True) == "small.en"
    monkeypatch.setattr(whisper.os, "cpu_count", lambda: 12)
    assert whisper.auto_model(False) == "base.en"
