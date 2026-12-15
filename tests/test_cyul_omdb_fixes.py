"""Regressions from a Montreal to Dubai flight in the A350 (MSFS 2024, 2026-12-05): "no no deice" called the de-icing;
GSX's de-icing called off a stand picked a gate list; the aircraft at the pinned pad not taken as there, and its
de-icing called again after GSX had done it; "deicing is finished" got "copy that"; the live traffic taken away while
the feed was busy; Dubai's approach leaving the flight at 10,000 ft on a STAR that went on down; "going round" and a
tower check-in not understood; a taxi readback turned down for the gate's name; the copilot's "1 0 0 0 0"."""

import json
from types import SimpleNamespace

import msgspec
import pytest
from test_deice_pin import a_north, pad_crew, parked, said_by_atc
from test_engine import say
from test_ground import asks, crew, said, services, state_with

from localtc.atc_core.engine import AtcEngine
from localtc.atc_core.llm.backend import waits
from localtc.atc_core.llm.phrase import PhraseError, check_reply
from localtc.atc_core.readback import intents as I
from localtc.atc_core.readback.extract import taxi_routes
from localtc.atc_core.readback.normalize import normalize
from localtc.atc_core.readback.written import with_taxiways
from localtc.ground import grammar as g
from localtc.ground.api import Menu
from localtc.ground.crew import Open, Pick, Send
from localtc.sim_api import ArrivalLeg, OwnshipState
from localtc.traffic.feed import Flight
from localtc.traffic.manager import TrafficManager
from localtc.traffic.replayed import DETECT_S, Replays
from localtc.tts.aviation import said_thousands, speakable

# --- the ramp ---------------------------------------------------------------------------------------------------------


def test_no_no_deice_is_a_no_and_calls_off_a_de_icing_called():
    assert asks("no no deice") == [(g.NO, ("DeIce",), "", "", 0)]
    assert asks("no thanks, no de-icing") == [(g.NO, ("DeIce",), "", "", 0)]
    assert asks("no, we need deicing")[0][0] == g.REQUEST  # wanted after all
    c = crew()
    c.heard("deicing please", 0.0)
    assert "DeIce" in c._queue
    out = c.heard("no no deice", 1.0)
    assert "DeIce" not in c._queue and said(out)


def test_a_typed_dissconnect_is_still_the_jetway_off():
    assert asks("please dissconnect jetway") == [(g.OFF, ("OperateJetways",), "", "", 0)]


def test_a_connected_jetway_asked_for_is_said_to_be_on_not_under_way():
    c = crew()
    c._bridge["OperateJetways"] = True
    words = " ".join(said(c.heard("jetway please", 0.0))).lower()
    assert "already" in words and ("connected" in words or " on " in words) and "under way" not in words


def test_off_a_stand_gsx_de_icing_is_its_menu_row_never_its_eighth():
    c = crew()
    c.state = state_with(c, parking="")
    c._queue.append("DeIce")
    out = c.tick(1.0)
    assert not [o for o in out if isinstance(o, Send)] and any(isinstance(o, Open) for o in out)
    page = Menu("Select Position at CYUL/Montreal/Pierre-Elliott-Trudeau?",
                ("Select from Map", "Search parking", "❄ Request De-icing service here", "Gate (41 suitable parkings)",
                 "Gate E (7 suitable parkings)", "Gate N (21 suitable parkings)", "Gate S (12 suitable parkings)",
                 "Gate W (15 suitable parkings)", "Parking (16 suitable parkings)"))
    out = c.update(state_with(c, parking="", menu=page), 2.0)
    picks = [o for o in out if isinstance(o, Pick)]
    assert picks and "De-icing service here" in picks[0].label
    assert not said(out)  # the page isn't read out over the radio


def test_at_the_pinned_pad_de_icing_is_the_menu_row_though_gsx_still_says_the_gate():
    """Helsinki: GSX still said "Gate S 45" at the pad, so its own DeIce call was used, and its "Select Position" page
    went to "All Ramp positions? 1: Ramp 1 - Ramp Mil Combat", read out to the pilot."""
    c, _ = pad_crew([False])
    c._pad = c._pad or object()
    c.state = state_with(c, parking="Gate S 45")
    c._queue.append("DeIce")
    out = c.tick(1.0)
    assert not [o for o in out if isinstance(o, Send)] and any(isinstance(o, Open) for o in out)


def test_de_iced_on_the_pad_already_isnt_called_again_there():
    due = [False]
    c, done = pad_crew(due)
    c.update(state_with(c, services=services(DeIce="performing")), 10.0)
    c.update(state_with(c, services=services(DeIce="completed")), 200.0)
    due[0] = True
    out = c.tick(260.0)
    assert done == [True] and "DeIce" not in c._queue and not [o for o in out if isinstance(o, Send)]


# --- ATC and de-icing -------------------------------------------------------------------------------------------------


def test_stopped_at_the_spot_pinned_is_at_the_pad_though_its_taxiway_point_is_further():
    engine, own_ = parked()
    spot = a_north()
    pin = (spot.lat + 0.0008, spot.lon)  # about 90 m from the taxiway point it's put on
    assert engine.set_deice_pad("KPAE", *pin)[0]
    say(engine, own_, 5, "Paine Ground, N172LT, at the ramp, ready to taxi with information Bravo")
    assert engine.deice_pad()["stage"] == "taxi"
    engine.handle(msgspec.structs.replace(own_, t=60, lat=pin[0], lon=pin[1], gs_kt=0.0, parking_brake=True))
    assert engine.deice_due()


def test_de_icing_finished_is_the_taxi_to_the_runway():
    for words in ("Ground, Deicing is finished.", "N172LT done deicing, request taxi to runway"):
        assert [(m.intent, m.values.get("deiced")) for m in I.match_intents(normalize(words))] == [("ready_to_taxi", True)]
    engine, own_ = parked()
    spot = a_north()
    engine.set_deice_pad("KPAE", spot.lat, spot.lon)
    say(engine, own_, 5, "Paine Ground, N172LT, at the ramp, ready to taxi with information Bravo")
    near = msgspec.structs.replace(own_, lat=spot.lat, lon=spot.lon, gs_kt=0.0)
    out = said_by_atc(say(engine, near, 300, "Paine Ground, N172LT, deicing is finished"))
    assert out and out[0].instruction_id.startswith("ground.taxi_out"), [o.text for o in out]


# --- the radio's words ------------------------------------------------------------------------------------------------


def test_going_round_and_a_tower_check_in_for_the_ils():
    assert [m.intent for m in I.match_intents(normalize("Emirates 244 going round."))] == ["going_around"]
    found = I.match_intents(normalize("Emirates 244. For the ILS approach runway 30L We have information G."))
    assert [(m.intent, m.values.get("runway")) for m in found] == [("report_final", "30L")]
    assert "report_final" not in [m.intent for m in I.match_intents(normalize("request vectors for the ILS 30L"))]


def test_a_reply_written_like_data_is_turned_away():
    with pytest.raises(PhraseError):
        check_reply('{"reply": "roger, landing at Dubai International, alt 4000, FL350, wind 250@4"}', {},
                    ("Emirates 244",), beyond_facts=True)


def test_a_gates_name_in_a_taxi_readback_isnt_a_taxiway_and_the_log_writes_letters():
    heard = normalize("K8, Kilo Whiskey uniform to gate. B6, Emirates 244.")
    assert taxi_routes(heard, ("K8", "K", "W", "U")) == [("K8", "K", "W", "U")]
    assert with_taxiways("K8, Kilo, Whiskey, Uniform, Emirates 244.", ("K8", "K", "W", "U")) == "K8, K, W, U, Emirates 244."
    assert with_taxiways("Kilo eight, Kilo, Whiskey", ("K8", "K", "W")) == "K8, K, W"
    assert with_taxiways("Kilo one, Kilo", ("K8", "K")) == "Kilo one, K"  # not in the route: as said


def test_a_slow_models_waits_are_generous():
    assert waits(SimpleNamespace(pace_s=4.0), 8.0, 12.0, 20.0) == (16.0, 32.0)
    assert waits(SimpleNamespace(pace_s=1.0), 8.0, 12.0, 20.0)[0] == 6.0  # never less than this, however quick


def test_the_copilot_says_its_thousands_as_thousands():
    assert speakable(said_thousands("Altitude! 2,000 low, we're cleared 10,000 feet.")) \
        == "Altitude! two thousand low, we're cleared ten thousand feet."
    assert said_thousands("13,500") == "thirteen thousand five hundred"
    assert speakable("maintain 1,500") == "maintain one five zero zero"  # ATC's own way, unchanged


# --- traffic ----------------------------------------------------------------------------------------------------------


def cruising(hex_, t, lat=33.0):
    return Flight(hex=hex_, callsign="THY4WH", registration="", type="A21N", category="A3", lat=lat, lon=44.0,
                  alt_ft=35000.0, on_ground=False, gs_kt=480.0, track=150.0, vs_fpm=0.0, squawk="", t=t)


def test_a_busy_feed_isnt_a_sky_of_frozen_aircraft():
    plane = SimpleNamespace(reported_at=None, reported_moved_t=0.0)
    f = cruising("abc", 100.0)
    assert not TrafficManager._frozen(plane, f, 100.0)
    # No report since (all sources busy): its latest report is still the one at 100 s. Never "stood still in the air".
    assert not TrafficManager._frozen(plane, f, 100.0)
    # The same spot reported again and again for a minute: that one's frozen.
    assert TrafficManager._frozen(plane, f, 160.0)


def test_an_airport_without_live_ground_gets_its_replays_at_once_next_time(tmp_path):
    memo = tmp_path / "replayed.json"
    first = Replays("auto")
    first.remember(memo)
    assert not first.at("CYUL", 118.0, 45.47, -73.74, {}, True, 1000.0)
    assert first.at("CYUL", 118.0, 45.47, -73.74, {}, True, 1000.0 + DETECT_S + 1)
    assert json.loads(memo.read_text(encoding="utf-8"))["CYUL"]["on"] is True
    again = Replays("auto")
    again.remember(memo)
    assert again.at("CYUL", 118.0, 45.47, -73.74, {}, True, 5.0)


# --- the arrival ------------------------------------------------------------------------------------------------------


def legs():
    """VUTE4C's way down to 30L, made up: the common part at VUTEB, the runway's transition on."""
    return (ArrivalLeg(fix="VUTEB", lat=25.61, lon=54.86, altitude="below", alt1_ft=10000),
            ArrivalLeg(fix="DB400", lat=25.45, lon=55.10, altitude="below", alt1_ft=8000, transition="RW30L"),
            ArrivalLeg(fix="DB401", lat=25.33, lon=55.30, altitude="at", alt1_ft=6000, transition="RW30L"),
            ArrivalLeg(fix="DB402", lat=25.20, lon=55.55, altitude="at", alt1_ft=4000, transition="RW30L"),
            ArrivalLeg(fix="DB900", lat=25.50, lon=55.05, altitude="at", alt1_ft=3000, transition="RW12R"))


def test_on_the_star_the_next_step_down_is_its_next_restriction():
    engine = SimpleNamespace(_star_legs={"VUTE4C": legs()}, cfg=SimpleNamespace(star="VUTE4C"))
    engine._star_ahead = lambda own, runway: AtcEngine._star_ahead(engine, own, runway)
    at_vuteb = OwnshipState(t=0, lat=25.62, lon=54.84, alt_msl_ft=10000, alt_indicated_ft=10000, alt_agl_ft=10000,
                            altimeter_inhg=29.92, hdg_mag=120, hdg_true=122, ias_kt=250, gs_kt=300, vs_fpm=0,
                            on_ground=False, squawk="6723", xpdr_mode="altitude", com1_mhz=120.25, com2_mhz=121.5)
    assert AtcEngine._star_next_floor(engine, at_vuteb, "30L") == 8000  # DB400's, 16 nm on (DB401's is past 30)
    near_db400 = msgspec.structs.replace(at_vuteb, lat=25.46, lon=55.08)
    assert AtcEngine._star_next_floor(engine, near_db400, "30L") == 6000
    before_db401 = msgspec.structs.replace(at_vuteb, lat=25.34, lon=55.28)
    assert AtcEngine._star_next_floor(engine, before_db401, "30L") == 6000  # "at 6,000" there still to come
    past_db401 = msgspec.structs.replace(at_vuteb, lat=25.32, lon=55.33)
    assert AtcEngine._star_next_floor(engine, past_db401, "30L") == 4000


def test_the_sequence_number_again_without_the_vectors():
    from localtc.atc_core.phraseology import TemplateLibrary

    template = TemplateLibrary.load().get("approach.sequence_again")
    assert all("vectors" not in text for text in template.text)
    first = TemplateLibrary.load().get("approach.sequence")
    for code in ("de", "es", "fr", "it", "nl", "pl", "pt", "ru", "sv", "zh"):
        again = TemplateLibrary.load(language=code).get("approach.sequence_again").text
        assert again and again != template.text  # its own words, not the English
        assert TemplateLibrary.load(language=code).get("approach.sequence").text != first.text


# --- the app's page ---------------------------------------------------------------------------------------------------


def test_the_atc_tab_lists_the_frequency_atc_works_first():
    from localtc.ui.controller import airport_summary

    freq = lambda kind, mhz: SimpleNamespace(kind=kind, mhz=mhz)  # noqa: E731
    airport = SimpleNamespace(icao="OMDB", name="DUBAI INTL", frequencies=(
        freq("approach", 122.5), freq("approach", 120.25), freq("tower", 118.75), freq("tower", 119.05), freq("ground", 118.35)))
    works = {"approach": 120.25, "tower": 119.05, "ground": 118.35}
    engine = SimpleNamespace(facility=lambda kind: SimpleNamespace(airport="OMDB", mhz=works[kind]) if kind in works else None)
    rows = {r["kind"]: (r["mhz"], r["others"]) for r in airport_summary(airport, engine)["frequencies"]}
    assert rows["approach"] == (120.25, [122.5]) and rows["tower"] == (119.05, [118.75])


def test_the_star_atc_gave_is_sent_for_the_live_maps_line():
    from localtc.atc_core.route import RouteFix
    from localtc.ui.controller import AppController

    route = SimpleNamespace(fixes=(RouteFix("VUTEB", 25.61, 54.86, via="VUTE4C"), RouteFix("DB400", 25.45, 55.10, via="VUTE4C"),
                                   RouteFix("OMDB", 25.25, 55.36)))
    engine = SimpleNamespace(cfg=SimpleNamespace(star="VUTE4C"), route=route,
                             state=SimpleNamespace(flight=SimpleNamespace(destination="OMDB")))
    view = SimpleNamespace(plan=SimpleNamespace(star="VUTE3E"))
    given = AppController._star_given(view, engine)
    assert given["name"] == "VUTE4C" and [f["ident"] for f in given["fixes"]] == ["VUTEB", "DB400", "OMDB"]
    assert given["fixes"][-1]["kind"] == "apt"
    view.plan.star = "VUTE4C"
    assert AppController._star_given(view, engine) is None  # the plan's own: nothing to change
