"""Fixes from two flights: an A330 Montreal to Fort Lauderdale (live traffic, GSX), and a 737 Kennedy to New Orleans.
Each checks one thing that went wrong, on its own."""

import math

from localtc.atc_core.atis import real
from localtc.atc_core.engine import _closest_approach
from localtc.atc_core.phraseology.library import TemplateLibrary
from localtc.atc_core.readback.interpreter import requested
from localtc.atc_core.readback.normalize import normalize
from localtc.crew import actions, profiles
from localtc.crew.commands import Command
from localtc.sim_api import OwnshipState
from localtc.sim_api.events import TrafficTarget

CYUL = ("ATIS I 2100Z. 20006KT 30SM SCT140 CIG BKN250 04/M04 A3021 APCH PRI ILS RWY 24R, AND SRY ILS RWY 24L. LDG RWY IFR "
        "24R AND 24L AND VFR 24L DEP RWY IFR 24L AND 24R AND VFR 24L. RSC 24L 6/6/6 DRY, DRY, DRY. VALID DEC 02 2042 - DEC "
        "03 0442. CRFI 24L NR/NR/NR. SIMULTANEOUS INSTRUMENT AND VISUAL APPROACHES TO PARALLEL RUNWAYS IN EFFECT. "
        "MIGRATORY BIRD ACT INVOF ARPT. INFORM CYUL ATC INFO I")
JFK = ("JFK ATIS INFO Q 1251Z. 02006KT 10SM FEW037 FEW160 FEW250 03/M02 A3034 (THREE ZERO THREE FOUR). APPROACH IN USE ILS "
       "RY 4L, RNAV Y 4R. DEPG RY 4L, ACFT FILED OVER RBV OR DIXIE EXPECT RY 31L KE FOR DEP. NOTAMS, . RWY 13L, 31R CLSD. "
       "NUM CRANES OPERATING AT JFK. BIRD ACTIVITY VICINITY ARPT. READBACK ALL RWY ASSIGNMENTS AND HOLD SHORT "
       "INSTRUCTIONS. ...ADVS YOU HAVE INFO Q.")


def test_montreal_lands_and_departs_both_parallels_and_says_what_else_is_on():
    atis = real.parse(CYUL, source="atis.guru")
    assert set(atis.landing) == {"24L", "24R"} and set(atis.departing) == {"24L", "24R"}
    assert atis.apart  # both runways each way: not one for landing and the other for departures
    said = " ".join(atis.remarks)
    assert "SIMULTANEOUS INSTRUMENT AND VISUAL APPROACHES" in said
    assert "CONDITION CODES 6 6 6" in said and "VALID" not in said and "CRFI" not in said


def test_kennedy_keeps_the_departure_note_and_drops_the_approach_line_it_says_itself():
    atis = real.parse(JFK)
    assert set(atis.landing) == {"04L", "04R"} and atis.departing == ("04L",)
    assert "ACFT FILED OVER RBV OR DIXIE EXPECT RY 31L KE FOR DEP" in atis.remarks
    assert not any(r.startswith("APPROACH IN USE") for r in atis.remarks)


def test_factors_into_final_is_asking_for_vectors():
    chosen, _ = requested(normalize("we've gone way past. Can we get factors into final?"), "approach", None)
    assert chosen is not None and chosen.intent == "request_vectors"


def test_fuxtrot_is_foxtrot():
    assert "F" in " ".join(t.text.upper() for t in normalize("taxi via fuxtrot"))


def _own(lat, lon, hdg, gs):
    return OwnshipState(t=0.0, lat=lat, lon=lon, alt_msl_ft=3000, alt_indicated_ft=3000, alt_agl_ft=3000,
                        altimeter_inhg=29.92, hdg_mag=hdg, hdg_true=hdg, ias_kt=gs, gs_kt=gs, vs_fpm=0, on_ground=False,
                        squawk="1200", xpdr_mode="alt", com1_mhz=118.1, com2_mhz=121.5)


def _target(lat, lon, hdg, gs):
    return TrafficTarget(object_id=1, atc_id="", airline="", flight_number="", atc_model="B738", lat=lat, lon=lon,
                         alt_ft=3300, hdg_true=hdg, gs_kt=gs, on_ground=False)


def test_traffic_six_miles_behind_crossing_away_never_comes_close():
    own = _own(26.15, -80.30, 270, 220)
    behind = _target(26.15, -80.30 + 6 / 60 / math.cos(math.radians(26.15)), 180, 250)  # 6 nm east, going south
    miss_nm, _ = _closest_approach(own, behind)
    assert miss_nm > 3.0


def test_traffic_head_on_closes_to_nothing_in_a_minute_or_two():
    own = _own(26.15, -80.30, 270, 220)
    ahead = _target(26.15, -80.30 - 8 / 60 / math.cos(math.radians(26.15)), 90, 220)  # 8 nm west, coming east
    miss_nm, miss_s = _closest_approach(own, ahead)
    assert miss_nm < 0.5 and 0 < miss_s < 120


def test_the_ground_delay_says_minutes():
    library = TemplateLibrary.load()
    for wording in library.get("ground.push_hold_queue").text:
        assert "{minutes} minute" in wording


def test_the_a330_types_its_squawk_on_its_own_keypad():
    profile = profiles.for_aircraft(profiles.load_all(), "A330-300 (RR)", "")
    plan = actions.plan(Command("squawk", "6044"), actions.Cockpit(profile=profile))
    (typed,) = plan.writes
    assert typed.inputs[-4:] == ("AIRLINER_TCAS_6", "AIRLINER_TCAS_ZERO", "AIRLINER_TCAS_4", "AIRLINER_TCAS_4")
    assert typed.inputs[:4] == ("AIRLINER_TCAS_CLR",) * 4
