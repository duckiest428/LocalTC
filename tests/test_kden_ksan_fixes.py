"""A KDEN-KSAN flight: climbs at FL360, a flight sent to clearance delivery in the air, vectors toward the hills, a
stale "read back", the line-up queue, the copilot's readbacks, "nine or", and the traffic around it."""

from types import SimpleNamespace as N

from localtc.atc_core.flow import FlowMixin
from localtc.atc_core.phase import FlightPhase as P


def _flow(assigned: int, *, via: int | None = None):
    flow = FlowMixin()
    said: list = []
    flow.state = N(assignments=N(altitude_ft=assigned, cruise_ft=36000), flight=N(cruise_ft=36000), clearances=set(),
                   phase=P.CRUISE.value)
    flow._via_floor = via
    flow._schedule = lambda t, iid, slots, facility, **k: said.append((iid, slots["altitude"]))
    flow._assign = lambda **k: None
    return flow, said


def test_descending_via_the_arrival_is_never_told_to_climb_at_fl360():
    """"Descend via the LUCKI1" put the arrival's floor (under the minimum there) as the assigned altitude, and the
    flight still at FL360 heard "climb and maintain 6,000", then 7,000."""
    flow, said = _flow(5000, via=5000)
    assert not flow._terrain_climb(N(t=0.0, alt_indicated_ft=36000.0), None, 6000)
    assert said == []


def test_a_level_under_the_minimum_is_put_right_in_the_direction_the_aircraft_goes():
    flow, said = _flow(5000)
    assert not flow._terrain_climb(N(t=0.0, alt_indicated_ft=36000.0), None, 5600)
    assert said == []  # (thirty thousand feet over it: nothing to put right yet, "can this give me one altitude")
    assert flow._terrain_climb(N(t=0.0, alt_indicated_ft=10000.0), None, 5600)
    assert said == [("common.descend", 6000)]  # down to the minimum, not "climb" to it
    flow, said = _flow(9000)
    assert flow._terrain_climb(N(t=0.0, alt_indicated_ft=9000.0), None, 10100)
    assert said == [("common.climb", 11000)]  # under it: up out of it, as before


# --- what the pilot said, as heard ----------------------------------------------------------------------------------

from localtc.atc_core.readback.intents import match_intents  # noqa: E402
from localtc.atc_core.readback.normalize import normalize, render  # noqa: E402


def intents(text: str) -> list[str]:
    return [m.intent for m in match_intents(normalize(text))]


def test_a_level_asked_for_in_the_air_is_an_altitude_request_not_an_ifr_clearance():
    """"Please increase altitude clearance to 3,000" went to Lindbergh Clearance; "Quest climb to 3,000" ("request")
    got "say again"."""
    assert intents("Socal Approach. Please increase altitude clearance to 3,000 feet. Spirit 3148.") == ["request_altitude"]
    assert intents("Socal Approach. Quest climb to 3,000 feet. Spirit 3148.") == ["request_altitude"]
    assert intents("Spirit 3148, IFR to San Diego with information O.") == ["request_ifr_clearance"]  # as before


def test_takeoff_misheard_and_asked_for_is_a_departure_request():
    assert intents("Spirit 3148. Request clearance to TOC off.") == ["ready_for_departure"]


def test_niner_heard_as_nine_or_is_still_a_heading():
    assert render(normalize("Fly heading 0, 9 or 5. Spirit 3148.")) == "fly heading <095> spirit <3148>"
    assert render(normalize("Flying heading 09 or 5. Spirit 3148.")) == "flying heading <095> spirit <3148>"
    assert render(normalize("we have nine or ten aircraft")) == "we have <9> or <10> aircraft"  # not between digits


def test_cleared_to_land_heard_as_a_fix_name():
    assert "cleared to land" in render(normalize("Cleared to LYNDI. Runway 27, Spirit 3148."))


# --- the traffic's paint -------------------------------------------------------------------------------------------

from localtc.traffic.models import ModelPicker, parse  # noqa: E402


def test_a_model_named_for_its_airline_flies_for_it():
    """Every Southwest 737 was drawn unpainted: FSLTL's are named "Southwest", not "SWA"."""
    assert parse("FSLTL_B738_Southwest").airlines == ("SWA",)
    assert parse("FSLTL_FAIB_B737_Southwest-Airlines_FloridaOne").airlines == ("SWA",)
    assert parse("FSLTL_FAIB_B738_Southwest_TENNESSEE_ONE").airlines == ("SWA",)
    assert parse("FSLTL_A359_DAL-Delta").airlines == ("DAL",)  # codes as before
    assert parse("FSLTL_FAIB_A321_AirSky_Fictional").airlines == ()
    picker = ModelPicker([("FSLTL_B737_ZZZZ", ""), ("FSLTL_FAIB_B737_Southwest-Airlines_FloridaOne", "")])
    assert picker.pick("B737", "SWA") == ("FSLTL_FAIB_B737_Southwest-Airlines_FloridaOne", "")


# --- the engine's own bookkeeping ----------------------------------------------------------------------------------

from localtc.atc_core.engine import AtcEngine  # noqa: E402


def test_a_handoff_to_somewhere_out_of_reach_lets_the_controller_take_the_flight_back():
    """Sent to Lindbergh Clearance 24 nm away in the air, every call to SoCal for half an hour was "contact Lindbergh
    Clearance"."""
    socal = N(station="Socal Approach", controller="approach")
    clearance = N(station="Lindbergh Clearance", controller="clearance")
    st = N(comms=N(expected=clearance), read_back=N(controller="approach"), aircraft=N(on_ground=False))
    engine = N(state=st, _last_handoff=(10.0, socal, clearance), _reach=lambda f, own: N(in_range=False))
    assert AtcEngine._handed_off_from(engine, socal) is None
    assert engine._last_handoff is None and st.comms.expected is socal
    # On the ground, a handoff to clearance delivery stands ("contact Denver Ground" is chased as before).
    ground = N(station="Denver Ground", controller="ground")
    st = N(comms=N(expected=ground), read_back=N(controller="clearance"), aircraft=N(on_ground=True))
    engine = N(state=st, _last_handoff=(10.0, clearance, ground), _reach=lambda f, own: None)
    assert AtcEngine._handed_off_from(engine, clearance) is ground
