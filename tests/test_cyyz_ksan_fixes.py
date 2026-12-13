"""Toronto to San Diego in the Fenix A319: the marks of that flight."""

import asyncio
import dataclasses
import json
import sys
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import msgspec
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))

from test_engine import parked_engine, say, transmissions  # noqa: E402
from test_ground import crew, said as ramp_said, state_with  # noqa: E402
from test_traffic_ground import NOW, RJTT, manager, own_at  # noqa: E402
from test_traffic_in_sight import _parked_at, removed, south_of  # noqa: E402
from test_traffic_right_of_way import _managed_crossing  # noqa: E402
from test_traffic_sequencing import ground_engine, said, taxiing  # noqa: E402

from localtc.atc_core import procedures  # noqa: E402
from localtc.atc_core.facilities import airport_facilities  # noqa: E402
from localtc.atc_core.phraseology import TemplateLibrary, speech  # noqa: E402
from localtc.atc_core.values import Callsign, Phrase  # noqa: E402
from localtc.bus import EventBus  # noqa: E402
from localtc.copilot import ACKNOWLEDGED, Copilot, Say  # noqa: E402
from localtc.ground.crew import FAREWELL_AFTER_S, doors_said  # noqa: E402
from localtc.sim_api import (  # noqa: E402
    AtcTransmission,
    DepartureProcedure,
    Frequency,
    OwnshipState,
    RadioChatter,
    Transcript,
)
from localtc.sim_api.geo import advance  # noqa: E402

LANGS = ("de", "es", "fr", "it", "nl", "pl", "pt", "ru", "sv", "zh")


# --- clearance delivery -----------------------------------------------------------------------------------------------


def test_number_two_for_clearance_is_said():
    """Another flight asked just before: "number 2 for clearance" failed on its own number, ATC silent, "ATC engine
    failed on OwnshipState" in the log."""
    engine, own = parked_engine(destination="KBFI", cruise_ft=5000, unscripted=True)
    engine._delivery["KPAE"] = [4.0]
    first = transmissions(say(engine, own, 5, "Paine Clearance, 172LT, IFR to Boeing, ready to copy"))
    assert any("number 2 for" in x.text for x in first), [x.text for x in first]
    assert any("number two" in x.spoken for x in first)


def test_one_call_that_cant_be_said_doesnt_lose_the_next():
    engine, own = parked_engine()
    engine._t = 5.0
    tuned = engine.facility("clearance")
    engine._schedule(5.0, "common.info", {"message": object()}, tuned, delay=False)
    engine._schedule(5.0, "common.roger", {}, tuned, delay=False)
    out = []
    for t in range(6, 12):
        out += engine.handle(msgspec.structs.replace(own, t=float(t)))
    assert [x.instruction_id for x in transmissions(out)] == ["common.roger"]


def test_the_tow_coordinator_isnt_who_the_flight_calls():
    """Toronto's ground frequencies have "APRON TOW COORDINATOR" and "A-CDM COORDINATOR" among them."""
    engine, _ = parked_engine()
    airport = engine.geometry("KPAE").airport
    named = msgspec.structs.replace(airport, name="Toronto/Pearson Intl", icao="CYYZ", frequencies=(
        Frequency(kind="ground", mhz=122.875, name="A-CDM COORDINATOR"), Frequency(kind="ground", mhz=136.525, name="APRON TOW COORDINATOR"),
        Frequency(kind="ground", mhz=122.075, name="TORONTO"), Frequency(kind="tower", mhz=133.1, name="TORONTO")))
    grounds = [f for f in airport_facilities(named, role="departure") if f.controller == "ground"]
    assert [(f.station, f.mhz, f.apron) for f in grounds] == [("Toronto Ground", 122.075, False)]
    assert not any(f.matches(136.525) or f.matches(122.875) for f in grounds)


# --- the SID's vectors end somewhere ------------------------------------------------------------------------------------


def _leg(kind, fix="", lat=None, lon=None, course=0.0, transition="RW23"):
    return SimpleNamespace(kind=kind, fix=fix, lat=lat, lon=lon, altitude="", alt1_ft=0, alt2_ft=0, course_deg=course,
                           transition=transition)


def test_a_sid_of_a_heading_and_vectors_ends_at_its_next_fix():
    sid = SimpleNamespace(name="GOPUP4", legs=(_leg("VA", course=237.0), _leg("VM", course=245.0),
                                               _leg("DF", "TILAM", 43.697778, -79.940833), _leg("TF", "TULEK", 43.73, -80.29)))
    start = procedures.sid_start(sid, "23")
    assert (start.kind, start.heading, start.fix) == ("vectors", 245, "TILAM")


def test_departure_sends_it_there():
    engine, own = parked_engine(destination="KBFI", sid="GOPUP4")
    engine._assign(departure_runway="34L")
    engine._sid_start = lambda runway: procedures.SidStart("vectors", heading=340, fix="TILAM")
    assert engine._on_course_fix(own) is None  # not cleared for takeoff yet
    engine.state.issued["tower.takeoff_sid"] = SimpleNamespace(slots={}, t=0.0)
    assert engine._on_course_fix(own) == "TILAM"
    engine.state.flags.add("on_course")
    assert engine._on_course_fix(own) is None  # once


# --- on the ground behind another -----------------------------------------------------------------------------------------


def test_told_to_follow_one_its_turns_ahead_arent_something_new():
    """Jazz 876 at Toronto: "give way", "traffic's passed", "follow", "hold position, give way", "traffic's passed",
    "give way, then follow", all one aircraft out to the same runway."""
    engine = ground_engine()
    m = _managed_crossing(engine)
    engine._leaders[m.object_id] = 899.0
    engine.handle(taxiing(engine))
    engine.ground_priority([m], 900.0)
    out = engine.handle(msgspec.structs.replace(taxiing(engine), t=901.0))
    engine.ground_priority([], 930.0)
    out += engine.handle(msgspec.structs.replace(taxiing(engine), t=931.0, gs_kt=0.0, ias_kt=0.0))
    assert not {"ground.give_way", "ground.follow", "ground.continue_taxi"} & set(said(engine, out))


def test_one_going_out_first_to_the_same_runway_is_followed():
    engine = ground_engine()
    m = dataclasses.replace(_managed_crossing(engine), departing=True)
    engine.user_taxi_route = lambda: ("KBFI", [(47.53, -122.302), (47.53, -122.2995), (47.5302, -122.2990), m.path[-1]])
    engine.handle(taxiing(engine))
    engine.ground_priority([m], 900.0)
    out = engine.handle(msgspec.structs.replace(taxiing(engine), t=901.0))
    assert "ground.follow" in said(engine, out) and "ground.give_way" not in said(engine, out)


@pytest.mark.parametrize("language", ("", *LANGS))
def test_the_copilot_answers_grounds_calls(language):
    """A new route, "give way", "follow it", "continue taxi": nothing ATC waits for, and the copilot sat silent."""
    library = TemplateLibrary.load(language=language) if language else TemplateLibrary.load()
    slots = {"callsign": Callsign.named("ACA1683"), "message": Phrase("Jazz Embraer 170", "Jazz Embraer one seventy"),
             "taxi_route": ("B", "AF", "A", "H")}
    for iid in ACKNOWLEDGED:
        assert library.pilot_readback(iid, slots), (language, iid)


def test_the_copilots_answer_to_ground_goes_out_and_atc_says_nothing_to_it():
    engine = ground_engine()
    copilot = Copilot(engine, mode="full", delay_s=(1.0, 1.0))
    made = []
    engine.copilot_ahead = made.append
    engine.handle(taxiing(engine))
    tuned = engine.state.comms.tuned
    engine._schedule(901.0, "ground.give_way", {"message": Phrase("Jazz Embraer 170", "Jazz Embraer one seventy")}, tuned,
                     delay=False, expects_readback=False)
    words = []
    for t in range(901, 925):
        out = engine.handle(msgspec.structs.replace(taxiing(engine), t=float(t)))
        for o in out:
            copilot.observe(o)
        for action in copilot.due(float(t)):
            if isinstance(action, Say):
                words.append(action.text)
                after = transmissions(engine.handle(Transcript(t=float(t), text=action.text, source="copilot")))
                assert not after
    assert any(w.startswith("Giving way") for w in words), words
    assert made and made[0].startswith("Giving way")  # its voice made ahead


# --- the gate asked for ---------------------------------------------------------------------------------------------------


def test_a_parked_extra_leaves_the_gate_the_pilot_asked_for():
    m = manager()
    stand = next(p for p in RJTT.parking if p.kind.startswith("gate"))
    extra = _parked_at(m, stand.index, "parked:RJTT:1", 502)
    extra.callsign = ""
    m.atc.reserved = lambda: [(stand.lat, stand.lon)]
    m.on_own(own_at(*south_of(stand.lat, stand.lon, 250)))  # looking right at it
    assert 502 in removed(m._clear_reserved())


def test_atc_doesnt_call_a_gate_taken_by_one_of_those():
    engine = ground_engine()
    m = _managed_crossing(engine)
    assert len(engine._others()) == 1
    engine.static_traffic = {m.object_id}
    assert engine._others() == []


def test_another_flight_is_given_its_gate_by_name():
    import random

    from localtc.airports import load_airport
    from localtc.atc_core.airport import gates as stands
    from localtc.sim_api import AirportData

    engine, own = parked_engine()
    engine.handle(AirportData(t=0.0, airport=load_airport(Path(__file__).parent / "fixtures" / "airports_real" / "KJFK.json")))
    geo = engine.geometry("KJFK")
    gates = stands.gates(geo, None)
    graph = engine._taxi_graph(geo)
    lat, lon = geo.frame.to_latlon(*graph.positions[next(n for n in graph.positions if n[0] == "point")])
    gate = next(g for g in gates if (way := graph.parking_route(lat, lon, g.index)) is not None and way.taxiways)
    iid, slots = engine._traffic_slots("taxi_in", "KJFK", geo, "", lat, lon, "", 13.0, own, random.Random(1), gate.index)
    assert iid == "ground.taxi_to_gate" and slots["gate"] == gate.display and slots["taxi_route"]


def test_nobody_lines_up_behind_one_not_rolling_yet():
    from localtc.sim_api import TrafficTarget

    engine, own = parked_engine(destination="KBFI")
    geo = engine.geometry("KPAE")
    end = geo.ends[0]

    def ahead(gs: float, along_m: float) -> TrafficTarget:
        lat, lon, *_ = advance(*geo.frame.to_latlon(*end.threshold), end.heading_true, along_m / 0.5144, 0.0, 1.0)
        return TrafficTarget(object_id=9, atc_id="JZA876", lat=lat, lon=lon, alt_ft=600.0, hdg_true=end.heading_true, gs_kt=gs,
                             on_ground=True)

    assert engine._not_rolling_yet(end.ident, ahead(4.0, 60.0))
    assert not engine._not_rolling_yet(end.ident, ahead(60.0, 300.0))  # on its way
    assert not engine._not_rolling_yet(end.ident, ahead(10.0, 1500.0))  # landed, turning off far down


def test_a_flight_over_the_parallels_final_lands_on_the_one_in_use():
    """Blue Streak "cleared to land 24R" with Toronto's ATIS landing on 24L and 23."""
    m = manager()
    geo = m._geo("RJTT")
    end, other = geo.end("34L"), geo.end("34R")
    given = ["34R"]
    m._atc_landing = lambda *a, **kw: given[0]
    plane, shown = SimpleNamespace(callsign="JIA5030"), SimpleNamespace(lat=0.0, lon=0.0)
    assert m._landing_on(plane, geo, end, shown, NOW) == other.ident
    given[0] = "22"
    assert m._landing_on(plane, geo, end, shown, NOW) == ""  # none of the ones in use: nothing said
    given[0] = None
    assert m._landing_on(plane, geo, end, shown, NOW) == "34L"


def test_vacated_off_the_runway_asks_nothing_about_a_runway():
    from localtc.atc_core.engine import OFF_RUNWAY

    assert OFF_RUNWAY.search("air canada 1683, a vacated off the runway. can we get, can we taxi to gate 118?")
    assert not OFF_RUNWAY.search("can we get the runway in use?")


# --- the voices -------------------------------------------------------------------------------------------------------------


def test_a_line_known_early_is_made_early_and_said_once():
    from test_tts import FakePlayer, FakeSynth

    from localtc.tts.service import VoiceOut

    synth, player = FakeSynth(), FakePlayer()
    text = "Runway two three at hotel, taxi via eight, alpha lima, alpha, hotel, Air Canada sixteen eighty-three."

    async def main():
        bus = EventBus()
        service = VoiceOut(bus, synth, player)
        task = asyncio.create_task(service.run())
        await asyncio.sleep(0)
        service.ahead(Transcript(t=1.0, text=text, source="copilot"))
        await asyncio.sleep(0.3)
        made = len(synth.said)
        assert made and not player.played  # made, not said
        bus.publish(Transcript(t=2.0, text=text, source="copilot"))
        await asyncio.sleep(0.3)
        assert len(synth.said) == made and player.played  # said from what was made
        assert service.behind() < 1.0
        bus.close()
        await task

    asyncio.run(main())


def test_the_others_wait_while_the_voices_are_behind():
    engine, own = parked_engine(chatter=True)
    engine._chatter_due, engine._chatter_station = 0.0, engine.state.comms.tuned.station
    engine._chatter = SimpleNamespace(gap=lambda c: 1.0, exchange=lambda s: pytest.fail("somebody else was called"), last=None)
    engine.voices_behind = lambda: 9.0
    assert engine._ambient_com1(msgspec.structs.replace(own, t=500.0)) == []


def test_alt_in_a_shortcut_doesnt_drop_the_radio_call():
    """Alt is the intercom's key: Alt+Tab while the push-to-talk was held dropped 27 seconds of a call to ground."""
    from test_stt import FakeCapture, FakeTranscriber

    from localtc.stt.service import INTERCOM, VoiceService

    async def main():
        bus = EventBus()
        clock = iter(range(100))
        service = VoiceService(bus, lambda: float(next(clock)), FakeTranscriber(), FakeCapture(2.0), tail_s=0.0)
        heard = bus.subscribe(Transcript)
        task = asyncio.create_task(service.run())
        await asyncio.sleep(0)
        service.press(1)
        service.press(INTERCOM)
        await asyncio.sleep(0.01)
        service.cancel(INTERCOM)
        await asyncio.sleep(0.01)
        service.release(1)
        await asyncio.sleep(0.05)
        bus.close()
        await task
        return [e async for e in heard]

    [transcript] = asyncio.run(main())
    assert transcript.text and transcript.source == "voice"


# --- the ground crew and the cabin ---------------------------------------------------------------------------------------------


def test_gsxs_doors_as_said():
    assert doors_said("open Aft Cargo, open Fwd Cargo") == "open the aft cargo and forward cargo doors"
    assert doors_said("open Forward Service") == "open the forward service door"
    assert doors_said("close 1L door") == "close the 1L door"


def test_a_door_is_asked_for_three_times_at_most():
    c = crew()
    asked = 0
    for n in range(60):
        c.update(state_with(c, message=""), n * 30.0)
        asked += sum("R4" in s for s in ramp_said([*c.update(state_with(c, message="Waiting for your action: open R4"), n * 30.0 + 1),
                                                   *c.tick(n * 30.0 + 2)]))
    assert asked == 3


def test_the_goodbye_comes_after_the_hand_signal():
    c = crew()
    c._bye_t = 100.0 + FAREWELL_AFTER_S
    assert not c._goodbye(110.0)
    assert len(c._goodbye(101.0 + FAREWELL_AFTER_S)) == 1 and not c._goodbye(300.0)


def test_gsxs_stand_with_no_name():
    from localtc.ground.gsx_remote import parse_state

    state = parse_state({"parking": "None 38"}, connected=True, running=True, capabilities=frozenset())
    assert state.parking == "Gate 38"


def test_boarding_please_misheard():
    from localtc.crew.cabin import BOARDING_MISHEARD, DEBOARDING_HEARD

    assert BOARDING_MISHEARD.sub("boarding please", "Warning please.") == "boarding please."
    assert DEBOARDING_HEARD.sub("deboarding", "Deep boarding please.") == "deboarding please."


# --- the copilot --------------------------------------------------------------------------------------------------------------


def _moving(**kw) -> OwnshipState:
    return msgspec.structs.replace(own_at(32.7, -117.0), on_ground=False, alt_agl_ft=4000.0, **kw)


def test_moving_the_aircraft_by_hand_isnt_flying_it():
    from localtc.crew.monitor import Monitor

    assert Monitor._slewed(_moving(gs_kt=0.0, ias_kt=0.0)) and Monitor._slewed(_moving(gs_kt=3742.0, ias_kt=3742.0))
    assert not Monitor._slewed(_moving(gs_kt=240.0, ias_kt=220.0))


@pytest.mark.parametrize("words", ["set managed", "managed please", "start the descent", "push the altitude", "press the altitude knob"])
def test_managed_is_asked_for_in_the_words_pilots_use(words):
    from localtc.crew.commands import parse

    [command] = parse(words)
    assert (command.action, command.value, command.target) == ("knob", "push", "altitude")


@pytest.mark.parametrize("words", ["start slowing down", "start the descent checklist", "start the descent briefing"])
def test_what_only_sounds_like_it_pushes_nothing(words):
    from localtc.crew.commands import parse

    assert not any(c.action == "knob" for c in parse(words))


def test_a_registration_keeps_its_hyphen():
    assert speech.callsign_display(Callsign.named("CGBNG")) == "C-GBNG"
    assert speech.callsign_display(Callsign.named("N172LT")) == "N172LT"


# --- the sim's charts in its toolbar panel ---------------------------------------------------------------------------------------


def test_only_the_sims_own_pages_may_read_and_tell_the_panels_charts():
    from localtc.ui.server import AppServer, EventStream

    told = []

    async def wanted(args):
        return {"ask": []}

    async def given(args):
        told.append(args)
        return {"ok": True}

    async def ask(port, path, origin, body=None):
        def go():
            request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body,
                                             headers={"Origin": origin, "Content-Type": "text/plain"})
            try:
                with urllib.request.urlopen(request, timeout=5) as r:
                    return r.status, r.headers.get("Access-Control-Allow-Origin")
            except urllib.error.HTTPError as exc:
                return exc.code, None
        return await asyncio.to_thread(go)

    async def main():
        server = AppServer({("GET", "panel/charts"): wanted, ("POST", "panel/charts"): given, ("GET", "state"): wanted},
                           EventStream())
        port = await server.start(0)
        assert await ask(port, "/api/panel/charts", "coui://html_ui") == (200, "coui://html_ui")
        assert await ask(port, "/api/panel/charts", "https://example.com") == (200, None)  # (the browser keeps it)
        assert await ask(port, "/api/state", "coui://html_ui") == (200, None)
        body = json.dumps({"icao": "KSAN", "provider": "LIDO", "charts": []}).encode()
        assert (await ask(port, "/api/panel/charts", "https://example.com", body))[0] == 403  # no web page tells it
        assert (await ask(port, "/api/panel/charts", "coui://html_ui", body))[0] == 200 and len(told) == 1
        await server.close()

    import urllib.error

    asyncio.run(main())


def test_the_efb_asks_and_the_sims_window_answers():
    from localtc.ui.sim_charts import SEEN_S, SimCharts, first, grouped

    now = [0.0]
    charts = SimCharts(clock=lambda: now[0])
    assert charts.charts("KSAN", "LIDO") == ("closed", [])  # nobody in the sim to ask
    assert charts.wanted()["ask"] == [{"icao": "KSAN", "provider": "LIDO"}]
    assert charts.charts("KSAN", "LIDO") == ("loading", [])
    assert charts.wanted()["ask"] == []  # (asked once)
    charts.given({"icao": "KSAN", "provider": "LIDO", "charts": [
        {"id": "a", "name": "AGC", "kind": "AGC"}, {"id": "s", "name": "COMIX 2 RNAV", "kind": "STAR"},
        {"id": "l", "name": "LUCKI 1 RNAV", "kind": "STAR"}, {"id": "i", "name": "RNAV (GPS) Y 27", "kind": "IAC"},
        {"id": "n", "name": "ILS Y or LOC Y 09", "kind": "IAC"}, {"id": "x", "name": "Noise", "kind": "NOISE"}]})
    status, got = charts.charts("KSAN", "LIDO")
    groups = grouped(got, procedure="LUCKI1", runway="27")
    assert status == "ready" and list(groups) == ["Ground", "STAR", "Approach", "Other"]
    assert groups["Ground"][0]["name"] == "Ground chart" and [c["id"] for c in groups["STAR"]] == ["l", "s"]
    assert [c["id"] for c in groups["Approach"] if c["mine"]] == ["i"]
    assert first(groups, "ARRIVAL", arriving=True) == ["l"] and first(groups, "TAXI_IN", arriving=True) == ["a"]
    assert grouped([{"id": "f", "name": "LUCKI ONE (RNAV)", "kind": "STAR"}], procedure="LUCKI1")["STAR"][0]["mine"]
    picked = charts.pick("l")
    assert charts.wanted()["show"] == picked and picked["name"] == "LUCKI 1 RNAV"
    charts.given({"closed": picked["n"]})  # Back, in the sim
    assert charts.wanted()["show"] is None
    charts.given({"icao": "XXXX", "provider": "FAA", "charts": []})
    assert charts.charts("XXXX", "FAA") == ("none", [])
    now[0] += SEEN_S + 1
    charts.given({"supported": False})
    assert charts.charts("EGLL", "LIDO") == ("closed", [])
    charts.wanted()
    assert charts.charts("EGLL", "LIDO") == ("unsupported", [])  # MSFS 2020


def test_the_panel_is_the_same_in_the_project_and_the_package():
    root = Path(__file__).resolve().parent.parent
    made = root / "src/localtc/simpkg/localtc-panel/html_ui/InGamePanels/LocalTCPanel"
    project = root / "tools/sim_panel/PackageSources/html_ui/InGamePanels/LocalTCPanel"
    names = sorted(p.name for p in made.iterdir())
    assert names == sorted(p.name for p in project.iterdir()) and "LocalTCCharts.js" in names
    for name in names:
        assert (made / name).read_text(encoding="utf-8") == (project / name).read_text(encoding="utf-8"), name
