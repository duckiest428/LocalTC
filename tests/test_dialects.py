"""Many ways of saying each thing, and each country's English (templates/dialect/): every wording of every template,
in the FAA's, ICAO's and every dialect's, carries what's to be read back, and only the slots it may."""

import random
import string
from pathlib import Path

import pytest
from test_readback import READBACK_TEMPLATES, random_slots

from localtc.atc_core import personality
from localtc.atc_core.phraseology import TemplateLibrary
from localtc.atc_core.readback import GrammarInterpreter, InterpretContext, PendingReadback
from localtc.atc_core.region import DIALECTS, Region, dialect_for, region_for, speaking

DIALECT_DIR = Path(__file__).parents[1] / "src" / "localtc" / "atc_core" / "phraseology" / "templates" / "dialect"
STYLE = {"ca": "faa"}  # the dialects spoken over the FAA's templates; the rest are ICAO's
LIBRARIES = {
    "faa": TemplateLibrary.load(),
    "icao": TemplateLibrary.load(style="icao"),
    **{d: TemplateLibrary.load(style=STYLE.get(d, "icao"), dialect=d) for d in sorted(set(DIALECTS.values()))},
}
_fmt = string.Formatter()


def slots_of(text: str) -> set[str]:
    return {name for _, name, _, _ in _fmt.parse(text) if name}


def test_every_dialect_has_its_file_and_every_file_a_place():
    assert {p.stem for p in DIALECT_DIR.glob("*.toml")} == set(DIALECTS.values())


@pytest.mark.parametrize(("code", "dialect"), [
    ("EGLL", "uk"), ("EIDW", "uk"), ("YSSY", "au"), ("NZAA", "au"), ("VIDP", "in"), ("OMDB", "me"), ("ZBAA", "cn"),
    ("VHHH", "cn"), ("WIII", "asia"), ("RJTT", "asia"), ("EDDF", "eu"), ("LFPG", "eu"), ("UUEE", "ru"),
    ("SBGR", "latam"), ("MMMX", "latam"), ("FAOR", "africa"), ("CYVR", "ca"), ("KSEA", ""), ("PANC", ""), ("TJSJ", ""),
])
def test_each_place_speaks_its_english(code, dialect):
    assert dialect_for(code) == dialect == region_for(code).dialect


def test_the_dialect_never_makes_two_regions_different():
    assert Region("icao", 6000, "uk") == Region("icao", 6000, "eu")


# A dialect's wordings in place of the FAA's: NAV CANADA's taxi clearances (the US's always start with the runway) and
# its centres naming the approach to expect (a US centre leaves that to approach).
OWN_WORDS = {("ca", iid) for iid in ("ground.taxi_out", "ground.taxi_out_at", "ground.taxi_out_hold_short", "center.descend",
                                     "center.descend_pd", "center.descend_via", "center.maintain", "center.descend_cross")}


def test_a_dialect_adds_wordings_and_keeps_the_styles():
    for dialect, library in LIBRARIES.items():
        base = LIBRARIES[STYLE.get(dialect, "icao")] if dialect not in ("faa", "icao") else library
        for iid, template in library.templates.items():
            if (dialect, iid) in OWN_WORDS:
                continue  # Canada's own, where the US's are only the US's
            assert template.text[: len(base.templates[iid].text)] == base.templates[iid].text, (dialect, iid)
    assert len(LIBRARIES["faa"].templates["clearance.ifr"].text) >= 4
    assert len(LIBRARIES["icao"].templates["clearance.ifr_sid"].text) >= 4
    assert len(LIBRARIES["uk"].templates["clearance.ifr_sid"].text) > len(LIBRARIES["icao"].templates["clearance.ifr_sid"].text)


@pytest.mark.parametrize("dialect", sorted(LIBRARIES))
def test_no_wording_needs_a_slot_the_first_doesnt(dialect):
    for iid, template in LIBRARIES[dialect].templates.items():
        first = slots_of(template.text[0])
        for text in template.text[1:]:
            assert slots_of(text) <= first | {"runway"}, (dialect, iid, text)


def _cases():
    return [(d, iid) for d in sorted(LIBRARIES) for iid in READBACK_TEMPLATES]


@pytest.mark.parametrize(("dialect", "instruction"), _cases())
def test_every_wording_carries_every_value(dialect, instruction):
    """Each of the controller's wordings, read as the grammar reads a readback, holds every value that must be read
    back as well as the first (the textbook one) does: none was left out or worded so it can't be heard."""
    library = LIBRARIES[dialect]
    texts = library.templates[instruction].text
    rng = random.Random(f"{dialect}{instruction}")
    region = Region("faa", 18000) if STYLE.get(dialect, dialect) == "faa" else Region("icao", 6000)

    def heard(slots: dict, index: int) -> tuple[set, set, str]:
        rendered = library.render(instruction, slots, choose=lambda n: index)
        pending = PendingReadback(instruction, rendered.controller, rendered.expected, rendered.required,
                                  rendered.optional)
        result = GrammarInterpreter().interpret(rendered.text, pending, InterpretContext(callsign=slots["callsign"]))
        return set(result.missing), set(result.mismatched), rendered.text

    with speaking(region):
        for _ in range(3):
            slots = random_slots(rng)
            missing, mismatched, _ = heard(slots, 0)
            for index in range(1, len(texts)):
                m, mm, text = heard(slots, index)
                assert m <= missing and mm <= mismatched, (dialect, index, text, m - missing, mm - mismatched)


def test_a_controllers_wording_is_a_habit_and_its_own():
    picks = [personality.wording("Heathrow Delivery", "clearance.ifr_sid", 6, seed=7, count=c) for c in range(400)]
    usual = max(set(picks), key=picks.count)
    assert 0.5 < picks.count(usual) / 400 < 0.75  # mostly the habit, often another
    assert len(set(picks)) == 6
    # the same flight, the same words; another instruction's count never moves it
    assert picks == [personality.wording("Heathrow Delivery", "clearance.ifr_sid", 6, seed=7, count=c) for c in range(400)]


LANGUAGE_LIBRARIES = {code: TemplateLibrary.load(style="icao", language=code) for code in
                      ("de", "es", "fr", "it", "nl", "pl", "pt", "ru", "sv", "zh")}


@pytest.mark.parametrize(("code", "instruction"), [(c, i) for c in LANGUAGE_LIBRARIES for i in READBACK_TEMPLATES])
def test_every_wording_in_every_language_carries_every_value(code, instruction):
    """In the pilot's language too: each wording, put back into English as the pilot's words are, holds every value
    as well as the first does."""
    from localtc.atc_core.readback.translate import to_english

    library = LANGUAGE_LIBRARIES[code]
    rng = random.Random(f"{code}{instruction}")

    def heard(slots: dict, index: int) -> tuple[set, set, str]:
        rendered = library.render(instruction, slots, choose=lambda n: index)
        pending = PendingReadback(instruction, rendered.controller, rendered.expected, rendered.required,
                                  rendered.optional)
        english = to_english(rendered.text, code)
        result = GrammarInterpreter().interpret(english, pending, InterpretContext(callsign=slots["callsign"]))
        return set(result.missing), set(result.mismatched), english

    with speaking(Region("icao", 6000)):
        for _ in range(2):
            slots = random_slots(rng)
            missing, mismatched, _ = heard(slots, 0)
            for index in range(1, len(library.templates[instruction].text)):
                m, mm, text = heard(slots, index)
                assert m <= missing and mm <= mismatched, (code, index, text, m - missing, mm - mismatched)
