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


# --- the crew's own language (local_words) ----------------------------------------------------------------------------

from localtc.atc_core import local_words  # noqa: E402


def test_a_crew_from_home_is_sometimes_signed_off_in_its_own_language():
    """In European controllers' transcripts Lufthansa got "tschüss", Air France "au revoir", Alitalia "ciao"."""
    rng = random.Random(1)
    said = [local_words.goodbye("EDDF", "DLH400", rng) for _ in range(400)]
    words = [s for s in said if s is not None]
    assert 0.25 < len(words) / 400 < 0.45  # now and then, not every time
    assert {w for w, _ in words} <= {"tschüss", "auf Wiederhören"}
    french = {s[0] for s in (local_words.goodbye("LFPG", "AFR22", rng) for _ in range(200)) if s}
    assert french and french <= {"au revoir", "bonne journée"}
    assert local_words.greeting("LIRF", "ITY3", "morning", random.Random(3)) in local_words.WORDS["it"]["hello"]


def test_never_where_english_is_the_language_or_the_crew_isnt_from_there():
    rng = random.Random(2)
    for place, ident in (("KJFK", "DLH400"), ("EGLL", "DLH400"), ("EDDF", "BAW12"), ("EDDF", "N172LT"), ("OMDB", "AFR1")):
        assert all(local_words.goodbye(place, ident, rng) is None for _ in range(200)), (place, ident)
        assert local_words.chance(place, ident) == 0.0


def test_nothing_drawn_where_it_can_never_be_so():
    """A US flight hears what it always did: the controller's random stream isn't touched."""
    rng = random.Random(5)
    before = rng.getstate()
    local_words.goodbye("KJFK", "DLH400", rng)
    local_words.greeting("KJFK", "DLH400", "morning", rng)
    assert rng.getstate() == before


def test_the_word_takes_the_english_sign_offs_place_and_has_a_spoken_form():
    assert local_words.with_sign_off("Lufthansa 400, contact Rhein 120.92, goodbye.", "tschüss") == \
        "Lufthansa 400, contact Rhein 120.92, tschüss."
    assert local_words.with_sign_off("Lufthansa 400, contact Rhein 120.92.", "tschüss") == \
        "Lufthansa 400, contact Rhein 120.92, tschüss."
    for words in local_words.WORDS.values():
        for pairs in words.values():
            for written, spoken in pairs:
                assert written and spoken.isascii(), (written, spoken)  # the English voices read it as it's said


def test_the_radio_languages_say_the_common_calls_more_than_one_way():
    for code in ("de", "fr", "es", "it", "nl", "pl", "pt", "ru", "sv", "zh"):
        lib = TemplateLibrary.load(style="icao", language=code)
        for iid in ("common.climb", "common.descend", "common.contact", "tower.land", "ground.taxi_out", "common.direct",
                    "approach.heading", "tower.takeoff_sid", "common.readback_correct"):
            assert len(lib.templates[iid].text) >= 2, (code, iid)
        assert len(lib.templates["common.contact"].text) >= 4, code


# --- the cabin crew and the ramp, in English and in the pilot's language ------------------------------------------------

def test_the_cabin_and_the_ramp_have_more_than_one_way_in_every_language():
    from localtc.crew import cabin_lines, cabin_more, cabin_words
    from localtc.ground import lines as ramp_lines
    from localtc.ground import words as ramp_words
    from localtc.ground.words_more import MORE

    assert all(len(ways) >= 2 for key, ways in cabin_lines.REPLIES.items() if key not in ("who", "landing_feedback"))
    for code in ("de", "fr", "es", "it", "nl", "pl", "pt", "ru", "sv", "zh"):
        for key in ("boarded", "secure_takeoff", "secure_landing", "deboarded"):
            assert key in cabin_words.CALLS[code] and cabin_more.CALLS[code][key], (code, key)
        for key, ways in MORE[code].items():
            assert key in ramp_words.LINES[code] and key not in ramp_lines.FIXED, (code, key)
            for way in ways:  # the same values as the line it stands beside
                assert set(slots_of(way.replace("{List}", "{list}"))) == set(slots_of(ramp_words.LINES[code][key].replace("{List}", "{list}"))), (code, key, way)
    said = {ramp_lines.Words(seed=s, language="de").line("push_ack") for s in range(30)}
    assert len(said) >= 3


def slots_of(text: str) -> set[str]:
    import string

    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_some_controllers_name_the_next_centre_by_its_place_alone():
    """ "contact Rhein 120.92", "contact Reims": in the transcripts the unit's word was often left off. Only a centre's or a
    radar unit's (an approach or a tower named by its place is the field's other frequencies too), never in the US."""
    stations = ("Langen Radar", "Praha Radar", "Reims Control", "Bahrain Control", "Zurich Radar", "Rhein Radar",
                "Maastricht Upper", "Tehran Control", "Muscat Control", "Bremen Radar")
    named = [personality.short_station(s, "Rhein Radar", icao=True) for s in stations]
    assert "Rhein" in named and "Rhein Radar" in named  # some do, some don't
    assert all(personality.short_station(s, "Dubai Approach", icao=True) == "Dubai Approach" for s in stations)
    assert all(personality.short_station(s, "Denver Center", icao=False) == "Denver Center" for s in stations)
    assert named == [personality.short_station(s, "Rhein Radar", icao=True) for s in stations]  # a habit, every time
