"""US departures and arrivals as a Chicago controller works them: the tower's words by the kind of SID (RNAV to its first
fix, a vectors SID's heading), the clearance's altitudes, "descend via" only an arrival with altitudes on it, the
centre leaving the runway to approach, a STAR that runs on past the field left for a base, the FAA's taxi words, and an
altimeter read back that's only a roger."""

import math
import struct

import pytest
from test_vectors import KSEA

from localtc.atc_core import procedures, vectors
from localtc.atc_core.airport import AirportGeometry
from localtc.atc_core.llm.phrase import PhraseError, check_reworded
from localtc.atc_core.phraseology import TemplateLibrary
from localtc.atc_core.readback import GrammarInterpreter, InterpretContext, PendingReadback
from localtc.atc_core.route import RouteFix
from localtc.atc_core.values import Callsign
from localtc.sim_api import DepartureLeg as L
from localtc.sim_api import DepartureProcedure as D
from localtc.sim_bridge import departures
from localtc.sim_bridge.protocol import FacilityData
from localtc.tts.aviation import speakable

LIBRARY = TemplateLibrary.load()

# --- how a SID starts -------------------------------------------------------------------------------------------

# KAYLN3 out of Detroit: an RNAV path from the runway (a heading to an altitude first, then direct to its first fix).
KAYLN3 = D(name="KAYLN3", runways=("21L", "21R"), legs=(
    L(kind="VA", course_deg=211.0, altitude="above", alt1_ft=1200, transition="RW21L"),
    L(kind="DF", fix="DBRAH", transition="RW21L"),
    L(kind="VA", course_deg=211.0, altitude="above", alt1_ft=1200, transition="RW21R"),
    L(kind="DF", fix="GOOOO", transition="RW21R"),
    L(kind="TF", fix="KAYLN", altitude="below", alt1_ft=7000),
    L(kind="TF", fix="FAR", transition="FARGO")))
# A radar vectors SID: a heading to an altitude, then that heading until departure turns the flight.
VECTORS = D(name="MSP6", runways=("30L", "12R"), legs=(
    L(kind="VA", course_deg=300.0, altitude="above", alt1_ft=1400, transition="RW30L"),
    L(kind="VM", course_deg=300.0, transition="RW30L"),
    L(kind="VA", course_deg=120.0, altitude="above", alt1_ft=1400, transition="RW12R"),
    L(kind="VM", course_deg=150.0, transition="RW12R")))


def test_an_rnav_sid_starts_with_its_first_fix_from_that_runway():
    assert procedures.sid_start(KAYLN3, "21L") == procedures.SidStart("rnav", fix="DBRAH", top_ft=7000)
    assert procedures.sid_start(KAYLN3, "21R").fix == "GOOOO"


def test_a_vectors_sid_says_its_heading():
    assert procedures.sid_start(VECTORS, "30L") == procedures.SidStart("vectors", heading=300)
    assert procedures.sid_start(VECTORS, "12R").heading == 150  # not the runway's: "fly heading 150"


def test_a_sid_without_its_legs_is_unknown():
    assert procedures.sid_start(D(name="OLD1", runways=("30L",), fixes=("ABC",)), "30L") is None


def test_the_sims_sid_legs_are_read_with_their_types_courses_and_altitudes():
    a = departures.DepartureAssembler("KDTW")

    def msg(kind: int, uid: int, parent: int, payload: bytes) -> FacilityData:
        return FacilityData(request_id=1, unique_id=uid, parent_id=parent, type=kind, item_index=0, list_size=0,
                            payload=payload, payload_bool8=payload, item_index_bool8=0, list_size_bool8=0)

    a.add(msg(0, 1, 0, b"KDTW\0\0\0\0"))
    a.add(msg(10, 2, 1, b"KAYLN3\0\0"))
    a.add(msg(12, 3, 2, struct.pack("<ii", 21, 1)))  # runway 21L
    a.add(msg(7, 4, 3, departures.LEG.pack(19, b"", 0.0, 0.0, 2, 1200 / 3.28084, 0.0, 211.0)))  # VA
    a.add(msg(7, 5, 3, departures.LEG.pack(7, b"DBRAH", 42.1, -83.4, 0, 0.0, 0.0, 0.0)))  # DF
    a.add(msg(7, 6, 2, departures.LEG.pack(18, b"KAYLN", 42.0, -83.2, 3, 7000 / 3.28084, 0.0, 190.0)))  # TF
    built = a.build(0.0).departures[0]
    assert built.runways == ("21L",)
    assert [(leg.kind, leg.fix, leg.transition) for leg in built.legs] == [("VA", "", "RW21L"), ("DF", "DBRAH", "RW21L"),
                                                                           ("TF", "KAYLN", "")]
    assert built.legs[0].course_deg == 211.0 and built.legs[0].alt1_ft == 1200
    assert procedures.sid_start(built, "21L") == procedures.SidStart("rnav", fix="DBRAH", top_ft=7000)


def test_the_takeoff_with_a_vectors_sids_heading_is_read_back_with_it():
    cs = Callsign("DAL123", telephony="Delta", flight_number="123")
    rendered = LIBRARY.render("tower.takeoff_heading", {"callsign": cs, "runway": "30L", "heading": 250})
    assert "fly heading 250" in rendered.text and "cleared for takeoff" in rendered.text
    pending = PendingReadback("tower.takeoff_heading", rendered.controller, rendered.expected, rendered.required,
                              rendered.optional)
    got = GrammarInterpreter().interpret("Heading 250, runway 30L, cleared for takeoff, Delta 123", pending,
                                         InterpretContext(callsign=cs))
    assert (got.kind, got.status) == ("readback", "correct")


# --- a STAR that goes on past the field -------------------------------------------------------------------------

GEO = AirportGeometry(KSEA)
END = GEO.end("16L")  # landing south: the final comes from the north


def _at(out_nm: float, side_nm: float) -> tuple[float, float]:
    """A point in 16L's frame: ``out`` miles out along its final (north), ``side`` miles to the right of it (west)."""
    c = math.radians(END.heading_true)
    east = -out_nm * math.sin(c) + side_nm * math.cos(c)
    north = -out_nm * math.cos(c) - side_nm * math.sin(c)
    tx, ty = END.threshold
    return GEO.frame.to_latlon(tx + east * vectors.NM_M, ty + north * vectors.NM_M)


def _fix(name: str, out_nm: float, side_nm: float) -> RouteFix:
    lat, lon = _at(out_nm, side_nm)
    return RouteFix(name, lat, lon, via="WYNDE3")


def test_a_star_that_runs_on_past_the_field_is_left_for_a_base():
    """The WYNDE3 into O'Hare landing west: TUBEZ, then on past the field to BAMBB (the east flow's downwind)."""
    star = (_fix("PAPPI", 30.0, -14.0), _fix("TUBEZ", 18.0, -12.0), _fix("VULCN", 5.0, -9.0), _fix("KURKK", -6.0, -8.0),
            _fix("BAMBB", -16.0, -8.0))
    lat, lon = _at(20.0, -12.5)  # just before TUBEZ, on the arrival
    saved = procedures.shortcut_nm(GEO, END, star, star[-1], lat, lon, END.heading_true + 200.0)
    assert saved >= procedures.SHORTCUT_NM


def test_a_star_that_ends_on_a_downwind_ahead_of_the_field_is_flown_to_its_end():
    star = (_fix("ONE", 30.0, -14.0), _fix("TWO", 18.0, -6.0), _fix("ABEAM", 8.0, -5.0))
    lat, lon = _at(25.0, -10.0)
    assert procedures.shortcut_nm(GEO, END, star, star[-1], lat, lon, END.heading_true + 180.0) == 0.0


# --- the words --------------------------------------------------------------------------------------------------

def test_us_taxi_clearances_start_with_the_runway():
    cs = Callsign("DAL123", telephony="Delta", flight_number="123")
    for iid, slots in (("ground.taxi_out", {}), ("ground.taxi_out_hold_short", {"hold_short": "27L"}),
                       ("ground.taxi_out_at", {"hold_point": "M"})):
        for text in LIBRARY.get(iid).text:
            line = LIBRARY.fill(text, {"callsign": cs, "runway": "22R", "taxi_route": ("B", "C"), **slots}, context=iid)[0]
            assert "runway 22R" in line and "taxi to runway" not in line.lower(), line
            assert line.index("runway 22R") < line.index("taxi via"), line


def test_the_model_doesnt_turn_runway_first_into_taxi_to_runway():
    scripted = "runway 22R, taxi via B, C"
    with pytest.raises(PhraseError):
        check_reworded('{"reply":"taxi to runway 22R via B and C"}', scripted, ())
    assert check_reworded('{"reply":"runway 22R, taxi via B and C"}', scripted, ())


def test_centre_gives_no_runway_in_the_us():
    for iid in ("center.descend", "center.descend_pd", "center.descend_via", "center.maintain", "center.descend_cross"):
        assert all("{approach}" not in text for text in LIBRARY.get(iid).text), iid
    icao = TemplateLibrary.load(style="icao")
    assert any("{approach}" in text for text in icao.get("center.descend").text)  # an area controller says it


@pytest.mark.parametrize("said", ["3012, Delta 123", "altimeter three zero one two, Delta 123", "30.12 Delta 123",
                                  "Roger, 30 12, Delta 123", "Delta 123, altimeter 3012"])
def test_an_altimeter_said_back_is_a_roger(said):
    got = GrammarInterpreter().interpret(said, None, InterpretContext(
        callsign=Callsign("DAL123", telephony="Delta", flight_number="123")))
    assert (got.kind, got.intent) == ("request", "acknowledge"), got


def test_asking_for_the_altimeter_is_still_a_question():
    got = GrammarInterpreter().interpret("what's the altimeter, United 1921", None, InterpretContext(
        callsign=Callsign("UAL1921", telephony="United", flight_number="1921")))
    assert got.intent == "question"


def test_o_hare_is_never_spelled():
    assert speakable("O'Hare Tower, taxi via B") == "O'Hare Tower, taxi via bravo"
    assert "oscar" not in speakable("Chicago O’Hare").lower()
