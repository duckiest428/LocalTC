"""An Azur Air 757, Kazan to Krasnoyarsk (two reports, a restart in the cruise): a cabin "let me know if we need to
divert" taken for a diversion to an air base that no "cancel diversion" undid, two sets of headings at once, "niner"
written as an R, the airline's code spelled out not taken for the callsign, the cabin's key with the copilot's
command on it, two teas brought as "one teas", a restart that was a new crew starting over, a call to the tower with
nothing but the callsign, and a field whose scenery has only small GA spots."""

import json
from pathlib import Path

from helpers.airports import make_airport

from localtc.atc_core.airport import AirportGeometry
from localtc.atc_core.airport import gates
from localtc.atc_core.diversion import diversions
from localtc.atc_core.llm.phrase import PhraseError, check_reworded
from localtc.atc_core.readback import GrammarInterpreter, InterpretContext
from localtc.atc_core.readback.callsign_check import judge
from localtc.atc_core.readback.extract import values_equal
from localtc.atc_core.readback.normalize import normalize, render
from localtc.atc_core.values import Callsign
from localtc.crew.cabin_incidents import decision_in
from localtc.crew.commands import Command, parse

AZV = Callsign.named("AZV3529")


def heard(text: str, role: str = "center", phase: str = "CRUISE"):
    return GrammarInterpreter().interpret(text, None, InterpretContext(callsign=AZV, station_role=role, phase=phase))


# --- the diversion ---------------------------------------------------------------------------------------------------


def test_let_me_know_if_we_need_to_divert_is_carry_on():
    assert decision_in("Give them water. Keep an eye on them. Let me know if we need it to divert.") == "continue"
    assert decision_in("If it gets worse we will divert, for now carry on.") == "continue"
    assert decision_in("We need to divert.") == "divert"
    assert decision_in("Declare an emergency.") == "escalate"


def test_an_air_base_only_with_nowhere_else():
    def field(icao, name, lon):
        return AirportGeometry(make_airport(icao, name, (56.0, lon), 500, 90, ("27", "09"), {}, length_m=3000))

    options = diversions([field("UXBS", "Kamensk-Uralskiy Air Base", 62.0), field("UXCV", "Civil Field", 62.8)],
                         56.0, 61.8, need_ft=6000)
    assert options[0].icao == "UXCV"  # (the air base 6 nm, the civil field 30)
    assert diversions([field("UXBS", "Kamensk-Uralskiy Air Base", 62.0)], 56.0, 61.8, need_ft=6000)[0].icao == "UXBS"


def test_cancel_diversion_in_every_way_it_was_said():
    for text in ("Ural Control. This is Azure Air 3529. Cancel diversion.",
                 "We are canceling our diversion and continuing to our intended destination. Azure Air 3529.",
                 "Are you hearing me ATC? We are canceling our diversion.",
                 "Ural Control, we are continuing to our originally intended destination in Yemelianova, Azure Air 3529"):
        assert heard(text).intent == "cancel_diversion", text
    assert heard("request diversion to the nearest suitable airport").intent == "request_diversion"


def test_go_to_an_airport_by_name_is_a_diversion_there():
    r = heard("We should go to CultSovo Airport, Azure Air 3529. Again, CultSovo Airport.")
    assert r.intent == "request_diversion" and r.values["fix"] == "Cultsovo"
    assert heard("we'll go to the gate", "ground", "TAXI_IN").intent != "request_diversion"


# --- what was heard -----------------------------------------------------------------------------------------------------


def test_the_airlines_code_spelled_is_the_callsign():
    assert judge(normalize("turn left heading two six six, alpha zulu victor three five two niner"), AZV) == "ours"
    assert judge(normalize("heading 266, AZV3529"), AZV) == "ours"
    assert judge(normalize("heading 266, AZV 3528"), AZV) == "close"


def test_niner_written_as_an_r():
    assert render(normalize("With you. Flight level 39R0.")) == "with you flight level <390>"
    assert values_equal("runway", "29R", "29") and values_equal("hold_short", "29R", "29")
    assert not values_equal("runway", "29R", "29L")


def test_the_station_and_the_callsign_alone_is_a_call_to_answer():
    assert heard("Krasnoyarsk Tower, AZV3529.", "tower", "APPROACH").intent == "checkin"
    assert heard("contact tower 118.3 AZV3529", "tower", "APPROACH").intent != "checkin"


def test_read_back_isnt_reworded_into_a_station_name():
    try:
        check_reworded(json.dumps({"reply": "Tyumen Control"}), "read back callsign", ("AZV3529",))
    except PhraseError:
        return
    raise AssertionError("taken")


# --- the crew -----------------------------------------------------------------------------------------------------------


def test_tune_with_the_station_named_first():
    assert parse("Tune novo speed control 133.2.") == [Command("com_active", "133.2")]
    assert parse("dial in tower 118.3") == [Command("com_active", "118.3")]


def _cabin():
    from localtc.crew.cabin import CabinCrew, CabinSettings, Facts

    return CabinCrew(CabinSettings(), lambda: Facts(callsign="AZV3529", aircraft="B752"), seed=1)


def test_the_copilots_command_on_the_cabins_key_goes_to_the_copilot():
    c = _cabin()
    assert not c.claims("Tune novo speed control 133.2.", 1.0, "cabin")
    assert c.claims("Could you bring the co-pilot and I two green teas?", 1.0, "cabin")


def test_two_teas_are_brought_as_two():
    from localtc.sim_api import CabinSpeech, IntercomHeard

    c = _cabin()
    c.heard(IntercomHeard(t=1.0, text="Could you bring the co-pilot and I two green teas?", to="cabin"))
    later = c._later[-1]
    assert later.data["two"] == "1"
    said = [o.text for o in c._due(later.due + 1) if isinstance(o, CabinSpeech)]
    assert said and said[0].startswith(("Two teas", "Here are your teas")), said


def test_the_cabin_hears_were_not_diverting_and_descending_now():
    from localtc.sim_api import CabinSpeech, IntercomHeard

    for text, start in (("We are canceling our diversion. We're continuing to our original destination.", ("Understood", "Copy")),
                        ("Descending now.", ("Thanks", "Understood"))):
        c = _cabin()
        out = [o.text for o in c.heard(IntercomHeard(t=1.0, text=text, to="cabin")) if isinstance(o, CabinSpeech)]
        assert out and out[0].startswith(start), (text, out)


def test_joined_in_the_cruise_the_cabin_doesnt_start_over():
    from localtc.sim_api import PhaseChanged

    c = _cabin()
    c.observe(PhaseChanged(t=0.1, previous=None, phase="CRUISE"))
    assert {"seatbelt_off", "aircraft_talk", "safety"} <= c.done


# --- the gate ------------------------------------------------------------------------------------------------------------


def test_an_airliner_at_a_field_of_ga_spots_gets_the_biggest_free_one():
    from localtc.sim_api import AirportData
    from localtc.sim_api.codec import decode_event

    recording = Path(__file__).parent / "fixtures" / "airports_real" / "UNKL.json"
    if recording.exists():
        from localtc.airports import load_airport

        airport = load_airport(recording)
    else:
        return
    geo = AirportGeometry(airport)
    gate = gates.assign(geo, airline=True, aircraft_type="B752", traffic=[], seed="x")
    assert gate is not None and gate.spot.radius_m == max(p.radius_m for p in airport.parking)
    del AirportData, decode_event


def test_the_copilot_hears_were_not_diverting():
    from test_crew_monitor import crew, said
    from localtc.sim_api import IntercomHeard

    pm = crew()
    out = said(pm.observe(IntercomHeard(t=5.0, text="quiet, we are not diverting.")))
    assert out and out[0].startswith("Understood, no diversion"), out


def test_a_readback_with_the_code_spelled_has_its_callsign():
    from localtc.atc_core.readback import PendingReadback

    pending = PendingReadback("center.handoff_approach", "center", {"frequency": 127.7}, (), ("frequency",))
    r = GrammarInterpreter().interpret("Krasnoyarsk Approach one two seven point seven, alpha zulu victor three five two niner.",
                                       pending, InterpretContext(callsign=AZV))
    assert (r.kind, r.status) == ("readback", "correct"), r
