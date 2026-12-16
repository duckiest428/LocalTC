"""Everybody sounds different: each controller words things their own way (the same way most of the time, as it
speaks to the pilot and to everyone else), and controllers differ from each other. ("We need everybody to sound
different from each other or else it takes away from the immersion.")"""

import collections
import random

from localtc.atc_core import personality
from localtc.atc_core.chatter import Chatter, Other, Scene, readback_words
from localtc.atc_core.phraseology import TemplateLibrary
from localtc.atc_core.values import Callsign

STATIONS = ("Bahrain Control", "Dubai Approach", "Rhein Radar", "Praha Radar", "Tehran Control", "Muscat Control",
            "Reims Control", "Zurich Radar")


def _said(lib: TemplateLibrary, station: str, iid: str, slots: dict, n: int, rng: random.Random) -> collections.Counter:
    out: collections.Counter = collections.Counter()
    for k in range(n):
        cs = Callsign(f"UAE{k}", "Emirates", str(k))
        r = lib.render(iid, {"callsign": cs, **slots}, choose=lambda m: personality.wording(station, iid, m, rng=rng))
        out[r.text.split(", ", 1)[1]] += 1
    return out


def test_controllers_word_the_same_call_differently_and_each_keeps_a_habit():
    lib = TemplateLibrary.load(style="icao")
    rng = random.Random(4)
    habits = set()
    for station in STATIONS:
        said = _said(lib, station, "common.contact", {"station": "Muscat Control", "frequency": 132.5}, 40, rng)
        wording, times = said.most_common(1)[0]
        assert times >= 18  # its habit, most of the time
        habits.add(wording)
    assert len(habits) >= 3  # and not everybody's


def test_the_ones_heard_most_have_many_wordings():
    """The other flights' climbs, descents and handoffs were two wordings each: "climb N" 75 times in one flight."""
    icao = TemplateLibrary.load(style="icao")
    faa = TemplateLibrary.load()
    for iid in ("common.climb", "common.descend", "common.contact", "center.handoff_center", "center.checkin_ack",
                "center.checkin_climbing", "approach.handoff_tower", "tower.handoff_departure"):
        assert len(icao.get(iid).text) >= 4, iid
        assert len(faa.get(iid).text) >= 2, iid  # (the FAA's own climbs and descents are strict: two ways)


def test_no_restriction_is_never_a_habit():
    """ "No restriction" cancels a restriction: it isn't a way of saying "climb"."""
    for lib in (TemplateLibrary.load(), TemplateLibrary.load(style="icao")):
        for iid in ("common.climb", "common.descend"):
            assert not [t for t in lib.get(iid).text if "restriction" in t]


def test_other_flights_hear_the_controllers_habit_too():
    chatter = Chatter(TemplateLibrary.load(style="icao"), seed=2)
    seen = collections.Counter()
    for k in range(30):
        cs = Callsign(f"UAE{k}", "Emirates", str(k))
        scene = Scene(controller="center", station="Bahrain Control", others=[Other(k, cs, "climbing", 15000, new=False)])
        for line in chatter.exchange(scene):
            if line.speaker == "atc" and " climb" in line.text:
                seen[line.text.split(", ", 1)[1].split(" FL")[0].split(" 1")[0]] += 1
    assert seen and seen.most_common(1)[0][1] >= sum(seen.values()) * 0.5, seen


def test_each_crew_reads_back_its_own_way():
    rng = random.Random(1)
    ways = {}
    for ident in ("UAE1", "BAW22", "DLH4", "QTR9", "THY71", "AFR8"):
        cs = Callsign(ident, "Crew", ident[3:])
        said = collections.Counter(readback_words("common.climb", {"altitude": 24000}, cs, ident, rng)[0].replace(ident, "")
                                   for _ in range(20))
        way, times = said.most_common(1)[0]
        assert times >= 10
        ways[ident] = way
    assert len(set(ways.values())) >= 3
