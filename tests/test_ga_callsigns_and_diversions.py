"""A light aircraft's callsign as said and heard, an emergency only when there is one, the airport a diverting pilot
names, the weather at a diversion, a vehicle's transponder at an airport, and the real taxiways the scenery leaves out."""

from localtc.atc_core.airport import AirportGeometry
from localtc.atc_core.airport.real_gates import RealTaxiway
from localtc.atc_core.diversion import _weather_nm, code_candidates, spelled_code
from localtc.atc_core.llm.grounding import missing_cue
from localtc.atc_core.readback.callsign_check import judge
from localtc.atc_core.readback.intents import match_intents, reports_problem
from localtc.atc_core.readback.normalize import normalize
from localtc.atc_core.values import Callsign, spoken_type
from localtc.sim_api import Airport, TaxiPath, TaxiPoint
from localtc.stt.vocabulary import VocabularyHints, build_prompt, match_names
from localtc.traffic.feed import Flight
from localtc.traffic.replayed import aircraft
from localtc.ui.airport_layout import uncovered

N44CT = Callsign.named("N44CT", "Cessna")


def intents(text: str) -> set[str]:
    return {m.intent for m in match_intents(normalize(text))}


def test_a_type_the_sim_gives_as_a_designator_is_said_as_pilots_say_it():
    assert spoken_type("B55") == "Baron" and spoken_type("C172") == "Skyhawk" and spoken_type("C404") == "Cessna"
    assert spoken_type("Cessna") == "Cessna" and spoken_type("PA32R") == "Piper"
    assert spoken_type("B738") == "" and spoken_type("A321") == ""  # an airliner's code: "November 43B", never "B738 43B"
    assert Callsign.from_sim("N643B", atc_type="B55").type_name == "Baron"


def test_the_registrations_last_three_said_is_this_flight_whatever_else_was_heard():
    for said in ("Kansas City Center, I will take CRC County 9 miles north runway 5. 4 Charlie Tango.",
                 "Cleared RNAV runway 23 approach. Says no for Charlie Tango."):
        assert judge(normalize(said), N44CT) == "ours", said


def test_a_number_with_miles_after_it_is_no_flight_number():
    # "County" is an airline's name: "Searcy County, 9 miles north" was another flight calling.
    assert judge(normalize("Searcy County 9 miles north runway 5"), Callsign.named("N172LT")) == "absent"


def test_cessna_heard_as_other_words_before_the_registration_is_cessna():
    hints = VocabularyHints(callsign="N44CT", callsign_spoken="November four four Charlie Tango", type_word="Cessna")
    assert match_names("Says no for Charlie Tango.", hints) == "Cessna for Charlie Tango."
    assert match_names("This isn't a November 44 Charlie Tango. IFR to Memphis.", hints).startswith("Cessna November")
    assert match_names("It says N44 Charlie Tango.", hints) == "Cessna N44 Charlie Tango."
    assert match_names("turn left heading 270 for traffic", hints) == "turn left heading 270 for traffic"
    assert "This is Cessna N44CT" in build_prompt(hints)


def test_no_emergency_from_the_trucks_not_being_needed_or_a_clearance_request():
    assert "emergency" not in intents("Emergency equipment, not necessary, Kansas City Center.")
    assert "emergency" not in intents("Negative on an emergency. There is no emergency.")
    assert "emergency" in intents("Engine failure, request emergency equipment")
    assert reports_problem(normalize("Emergency equipment, not necessary")) is None
    # The model's reading of a clearance request as an emergency, and of "ready to copy" as ready to taxi: turned back
    assert missing_cue("emergency", normalize("It says November 44 Charlie Tango is IFR to Memphis.")) is not None
    assert missing_cue("emergency", normalize("Emergency equipment not necessary")) is not None
    assert missing_cue("emergency", normalize("Mayday mayday, engine fire")) is None
    assert missing_cue("ready_to_taxi", normalize("Ground, American 1287, A4 to Detroit, ready to copy")) is not None


def test_push_and_start_as_speech_to_text_heard_it():
    assert "request_pushback" in intents("Ground American 1287, request back at the start.")


def test_an_airport_code_said_spelled_or_written():
    assert "KBVX" in code_candidates("Batesville Regional Airport. Kilo Bravo Victor X-Ray. Cessna 4 Charlie Tango.")
    assert spelled_code("divert to Kilo Bravo Victor X-ray, Cessna 4 Charlie Tango") == "KBVX"
    assert {"K4A5", "4A5"} <= set(code_candidates("diverting to Circe County. K4, A5."))
    assert not {"WILL", "TAKE"} & set(code_candidates("I will take it"))  # (both are airports' codes somewhere)


def runway_airport(icao: str = "KTST", approaches: tuple = ()) -> AirportGeometry:
    from localtc.sim_api import Runway, RunwayEnd

    rwy = Runway(lat=0.0, lon=0.0, elev_ft=100.0, heading_true=90.0, length_m=2000.0, width_m=30.0,
                 primary=RunwayEnd(number=9), secondary=RunwayEnd(number=27))
    return AirportGeometry(Airport(icao=icao, lat=0.0, lon=0.0, elev_ft=100.0, runways=(rwy,), approaches=approaches))


class Wx:
    def __init__(self, vis, ceiling):
        self.visibility_sm, self.ceiling_ft = vis, ceiling


def test_a_diversion_in_fog_with_no_approach_counts_as_much_further():
    strip = runway_airport()
    assert _weather_nm(strip, None) == 0.0
    assert _weather_nm(strip, Wx(10.0, None)) == 0.0
    assert _weather_nm(strip, Wx(0.5, 200)) > 100  # zero visibility and nothing to fly down through it


def flight(callsign: str, type_: str = "", category: str = "") -> Flight:
    return Flight(hex="ab", callsign=callsign, registration="", type=type_, category=category, lat=0.0, lon=0.0,
                  alt_ft=None, on_ground=True, gs_kt=12.0, track=0.0, vs_fpm=0.0, squawk="", t=0.0)


def test_an_airport_vehicle_with_a_transponder_is_no_departure_taxiing_out():
    # Detroit's "F73" kept the replayed departures off: "the live feed has the departures taxiing out"
    assert not aircraft(flight("F73"))
    assert not aircraft(flight("OPS1", category="C2"))
    assert aircraft(flight("DAL366")) and aircraft(flight("N318UP")) and aircraft(flight("XYZ", type_="B738"))


def test_the_real_taxiways_bend_the_scenery_has_no_path_for_is_drawn():
    m = 1 / 111_320.0
    points = (TaxiPoint(index=0, kind="normal", lat=0.0, lon=0.0), TaxiPoint(index=1, kind="normal", lat=0.0, lon=500 * m),
              TaxiPoint(index=2, kind="normal", lat=-500 * m, lon=600 * m))
    paths = (TaxiPath(kind="taxi", start=0, end=1, name="A"),)  # the scenery has A, not the bend into B
    airport = Airport(icao="KTST", lat=0.0, lon=0.0, elev_ft=0.0, taxi_points=points, taxi_paths=paths)
    real = (RealTaxiway("A", ((0.0, 0.0), (0.0, 500 * m))),  # along the scenery's A: nothing new
            RealTaxiway("B", ((0.0, 480 * m), (-50 * m, 560 * m), (-300 * m, 600 * m))))  # off A and down to B
    extra = uncovered(airport, real)
    assert len(extra) == 1 and extra[0][-1] == [round(-300 * m, 6), round(600 * m, 6)]
