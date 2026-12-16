"""Fixes from a 777 flight, Dubai to Haneda: the push, the live ground, approach's frequency, the copilot."""

import json
import re
from dataclasses import replace

import msgspec
from test_ground import crew

from localtc.atc_core import chatter
from localtc.atc_core.airport.real_gates import GateData, RealGate, match
from localtc.atc_core.phraseology import TemplateLibrary
from localtc.atc_core.values import Callsign
from localtc.ground import grammar as g
from localtc.ground.api import Service
from localtc.ground.crew import Push, RampLink
from localtc.ground.model import RampModel
from localtc.traffic.feed import Flight
from localtc.traffic.replayed import Replays

# --- the push ---------------------------------------------------------------------------------------------------------


class _Backend:
    model = "test"

    def __init__(self, reply: str) -> None:
        self.reply = reply

    def complete(self, request, timeout_s=0.0):
        from types import SimpleNamespace

        return SimpleNamespace(text=self.reply, error="", latency_ms=1.0)


def test_a_way_the_pilot_never_said_isnt_taken_from_the_model():
    """ "Can we get a pushback here?" read by the model as "straight", and GSX could only push nose left or right."""
    model = RampModel(_Backend(json.dumps({"asks": [{"action": "push", "direction": "straight"}]})))
    read, _ = model.read("Alright, can we get a pushback here?", "parked", 0.0)
    assert [a.direction for a in read.asks] == [""]
    read, _ = model.read("pushback, tail right please", "parked", 0.0)
    assert [a.direction for a in read.asks] == ["straight"]  # (said: a way of its own, the model's taken)


def test_nothing_said_about_the_way_is_the_way_ground_cleared():
    c = crew(RampLink(cleared_push_way=lambda: g.NOSE_LEFT, atc_working=lambda: True, pushback_cleared=lambda: True))
    c._ask_push("", 0.0)
    assert c._push is not None and c._push.direction == g.NOSE_LEFT


def _with_push(c, state="performing", status=""):
    svc = dict(c.state.services)
    svc["Departure"] = Service(id="Departure", name="Pushback", state=state, status=status, can_trigger=False)
    return replace(c.state, services=svc)


def test_the_push_is_followed_with_the_brake_showing_set_and_not_after_gsx_is_done():
    """The 777's parking brake read "set" through the whole push: the ramp never said "pushing back" or "cleared to
    start", then said all of it minutes later as the aircraft taxied to the runway."""
    c = crew()
    c._push = Push(direction=g.NOSE_LEFT, stage="connecting", t=0.0)
    c._push.told.add("release")
    c.observe(msgspec.structs.replace(c.own, gs_kt=3.0, parking_brake=True))
    out = c.update(_with_push(c, status="pushing back"), 10.0)
    words = " ".join(o.text for o in out if hasattr(o, "text"))
    assert c._push.stage == "pushing" and "pushing" in words.lower()
    # GSX's push over: the tug's gone, the service available again
    c.observe(msgspec.structs.replace(c.own, gs_kt=0.0, parking_brake=False))
    c.update(_with_push(c, status="lowering nose gear"), 60.0)
    c.update(_with_push(c, state="available"), 80.0)
    assert c._push is None
    # taxiing away on its engines: nothing about the push
    c.observe(msgspec.structs.replace(c.own, gs_kt=12.0, parking_brake=False, engine_running=True))
    assert not [o for o in c.tick(90.0) if hasattr(o, "text")]


# --- the live ground ---------------------------------------------------------------------------------------------------


def _flight(hex_, *, ground, gs, lat=25.25, lon=55.36, alt=None, vs=0.0):
    return Flight(hex=hex_, callsign=f"UAE{hex_[-3:]}", registration="", type="B77W", category="A5", lat=lat, lon=lon,
                  alt_ft=alt, on_ground=ground, gs_kt=gs, track=300.0, vs_fpm=vs, squawk="", t=0.0)


def test_a_little_of_the_ground_in_the_feed_still_gets_the_real_departures_replayed():
    """Dubai at night: one aircraft seen taxiing out, a dozen climbing out, and the replays were turned off for it."""
    r = Replays("auto")
    flights = {"a1": _flight("a00001", ground=True, gs=12.0)}
    climbs = {f"c{i}": _flight(f"c0000{i}", ground=False, gs=180.0, alt=2000.0 + 300 * i, vs=1800.0) for i in range(5)}
    assert r.at("OMDB", 62.0, 25.25, 55.36, {**flights, **climbs}, True, 0.0)
    assert "a00001" in r.live_out  # (that one goes on live, never replayed as well)
    # Plenty of the ground: its own
    r2 = Replays("auto")
    many = {f"g{i}": _flight(f"g0000{i}", ground=True, gs=10.0) for i in range(6)}
    assert not r2.at("KJFK", 13.0, 25.25, 55.36, many, True, 0.0) and r2.watch.on is False


# --- approach's frequency ------------------------------------------------------------------------------------------------


def test_with_the_pilot_held_the_others_out_there_are_held_behind_it():
    c = chatter.Chatter(TemplateLibrary.load(), seed=3)
    hold = {"fix": "ARLON", "heading": 338, "turn": "right", "altitude": 8000, "efc": "0432", "position": 9}
    others = [chatter.Other(1, Callsign.named("ANA60"), "descending", 14000, out_nm=40.0, gs_kt=300.0),
              chatter.Other(2, Callsign.named("JAL48"), "level", 11000, out_nm=35.0, gs_kt=280.0)]
    said = []
    for position in (9, 9, 7, 7):  # (a new number told for two places gained, not each one)
        hold["position"] = position
        scene = chatter.Scene("approach", "Tokyo Approach", runway="34L", others=others, hold=dict(hold))
        said += [(position, line.text) for line in c.exchange(scene) if line.speaker == "atc"]
    holds = [s for _, s in said if "hold at ARLON" in s]
    assert len(holds) == 2 and "maintain 9,000" in holds[0] and "maintain 10,000" in holds[1]
    numbers = [(position, int(re.search(r"number (\d+)", s)[1])) for position, s in said
               if "hold at" not in s and re.search(r"number \d+", s)]
    assert numbers and all(n > position for position, n in numbers)  # behind the pilot's flight, never level with it


def test_an_arrival_coming_in_fast_is_slowed():
    c = chatter.Chatter(TemplateLibrary.load(), seed=3)
    other = chatter.Other(3, Callsign.named("SKY22"), "descending", 6000, out_nm=15.0, gs_kt=280.0, leg="downwind",
                          heading=160, turn="left")
    scene = chatter.Scene("approach", "Tokyo Approach", runway="34L", others=[other], approach="ILS 34L")
    assert ("atc", "approach.speed", {"speed": 210}) in c._options(scene, other)


# --- the copilot ---------------------------------------------------------------------------------------------------------


def test_the_copilots_numbers_are_shown_as_numbers():
    from localtc.crew.model import check_reworded

    words, why = check_reworded(json.dumps({"reply": "Squawk five-seven-zero-five, initial eight thousand, yours to set."}),
                                "Squawk 5705, initial 8,000 feet, yours to set.")
    assert not why and words == "Squawk 5705, initial 8,000, yours to set."


def test_the_copilots_callouts_and_its_own_talk_can_each_be_switched_off():
    from localtc.crew.monitor import ROUTINE, SAFETY
    from localtc.crew.pm import PilotMonitoring

    quiet = PilotMonitoring(callouts=False, talks_first=False).monitor
    assert not quiet._call("rotate", ROUTINE, 0.0, "Rotate.")
    assert not quiet._call("greeting", ROUTINE, 0.0, "Hi, I'm with you.")
    assert quiet._call("stall", SAFETY, 0.0, "Stall!")  # a warning always is
    assert quiet._call("prompt:before_start", ROUTINE, 0.0, "Before start checklist?")  # (the checklists have their own)
    talks = PilotMonitoring().monitor
    assert talks._call("rotate", ROUTINE, 0.0, "Rotate.") and talks._call("greeting", ROUTINE, 0.0, "Hi.")


# --- Haneda's gate 149 ------------------------------------------------------------------------------------------------------


def test_a_stand_the_scenery_numbers_one_off_takes_the_real_gates_name():
    """The scenery's "GATE 148" is the stand OpenStreetMap and the paint call 149 (OSM's 148 twice as far)."""
    import math

    xy = lambda lat, lon: (lon * 90500.0, lat * 111000.0)  # noqa: E731
    data = GateData("RJTT", (RealGate("149", 35.5476877, 139.7657225), RealGate("148", 35.5480107, 139.7664143),
                             RealGate("147", 35.5483085, 139.7670441)))
    # the stands' noses (34 m ahead of their middles, heading 150)
    nose = lambda lat, lon: (lat + 30.6 * math.cos(math.radians(150)) / 111320, lon + 30.6 * math.sin(math.radians(150)) / 90500)  # noqa: E731
    spots = [(0, "148", *nose(35.5480713, 139.7650696)), (1, "147", *nose(35.548391, 139.7657235))]
    named = match(spots, data, xy)
    assert named[0].ref == "149" and named[1].ref == "148"
