"""A flight from Heathrow to Zurich (an A320neo): the live traffic at the airports and LocalTC's own arrivals spaced, the
other flights' levels on the radio, the hold at GIPOL, Zurich's approach altitudes and go-around, the GSX push's end,
and the copilot's altitude knob."""

from dataclasses import replace
from types import SimpleNamespace

from test_ground import crew
from test_traffic import NOW, RunwayAtc, assign, flight, manager, own

from localtc.atc_core import chatter
from localtc.atc_core.airport.aircraft_size import ceiling_ft
from localtc.atc_core.holds import Hold
from localtc.atc_core.holding import HoldsMixin
from localtc.atc_core.values import Callsign
from localtc.config import TrafficConfig
from localtc.traffic.ground import TAXI_KT, Follower

# --- the live traffic at the airports ------------------------------------------------------------------------------------


def test_one_taxiing_without_a_known_route_is_a_departure_once_its_stood_or_never_flown():
    """Heathrow: 17 of 25 on the ground were moving, adsbdb knew none of their routes, and none was made ("so little
    live flight departures on the ground")."""
    m = manager()
    standing = flight(hex_="b1", callsign="BAW5", ground=True, gs=0.0, lat=0.006, lon=0.0)
    m.on_feed([standing], "adsb.lol", NOW)
    m.tick(NOW)
    moving = replace(standing, gs_kt=12.0, t=NOW + 5)
    m.on_feed([moving], "adsb.lol", NOW + 5)
    assert m._taxiing_out(moving)
    # One heard in the air first (it landed): taxiing in, not out
    landed = flight(hex_="c1", callsign="BAW7", lat=0.0, lon=-0.05, alt=600.0)
    m.on_feed([landed], "adsb.lol", NOW + 6)
    assert not m._taxiing_out(replace(landed, on_ground=True, alt_ft=None, gs_kt=15.0))
    # A follow-me car with a transponder isn't an aircraft
    car = replace(standing, hex="d1", category="C2", gs_kt=10.0)
    assert m._kind_of(car, 0.5) is None


def test_the_gates_are_filled_by_default():
    """With only the real ones, Heathrow at half past six "felt too empty"."""
    assert TrafficConfig().gates == "auto"


def test_made_up_parked_aircraft_go_once_the_airport_is_well_behind():
    """ "By now static aircraft at the airport don't make much sense": still there 30 miles out at 6,000 ft."""
    m = manager(gates="fixed", max_gates=3)
    m.tick(NOW)
    for k in range(1, 40):
        assign(m, m.tick(NOW + k * 3))
    parked = [p for p in m.planes.values() if p.key.startswith("parked:")]
    assert parked
    m.on_own(own(t=NOW + 200, lat=0.0, lon=0.20, on_ground=False, gs=250.0))  # 12 nm east, flying
    m.tick(NOW + 200)
    assert not [p for p in m.planes.values() if p.key.startswith("parked:")]


def test_localtcs_arrivals_are_spaced_by_their_way_in_not_turned_round():
    """Heathrow: a dozen "turned round before the final" an hour, each one flown its own shortest way and turned round
    for the one already on the final. The second is now given a longer way in, and lands well behind the first."""
    atc = RunwayAtc("09")
    m = manager(atc.link())

    def two(t):
        out = []
        for hex_, cs, start_nm in (("a1", "UAL1", 14.0), ("a2", "UAL2", 15.0)):
            nm = max(1.0, start_nm - (t - NOW) * 200 / 3600)
            out.append(replace(flight(hex_=hex_, callsign=cs, lat=0.0, lon=-(1500 + nm * 1852) / 111_320,
                                      alt=100 + nm * 318, track=90.0, gs=200, vs=-1000, t=t), registration=f"N{hex_}"))
        return out
    m.on_feed(two(NOW), "adsb.lol", NOW)
    assign(m, m.tick(NOW))
    down = {}
    for k in range(1, 1800):
        t = NOW + k
        m.on_feed(two(t), "adsb.lol", t)
        m.tick(t)
        for p in m.planes.values():
            if p.local is not None and p.local.on_ground and p.mode == "landing":
                down.setdefault(p.callsign, t)
        if len(down) == 2:
            break
    assert len(down) == 2, down
    assert abs(down["UAL1"] - down["UAL2"]) >= 90
    assert not [r for r in m.recent if "turned round before the final" in r], m.recent
    assert [r for r in m.recent if "stretched" in r]


def test_airliners_taxi_at_25_knots_light_ones_and_vehicles_slower():
    """ "Make taxi speeds for these aircraft 25 kts": the line ahead of the pilot at Heathrow held them to 15."""
    assert TAXI_KT == 25.0
    assert Follower([(0.0, 0.0), (0.0, 0.01)], wheelbase_m=14.0).top_kt == 25.0
    assert Follower([(0.0, 0.0), (0.0, 0.01)], wheelbase_m=8.0).top_kt == 15.0
    assert Follower([(0.0, 0.0), (0.0, 0.01)], wheelbase_m=3.5).top_kt == 15.0


# --- the other flights' levels on the radio -----------------------------------------------------------------------------


def _options(controller, other, handoff=None):
    c = chatter.Chatter(library=None, seed=3)
    scene = chatter.Scene(controller, f"London {controller.title()}", handoff=handoff)
    return [(iid, slots) for _ in range(30) for kind, iid, slots in c._options(scene, other)]


def _other(doing, level, **kw):
    return chatter.Other(1, Callsign(ident="RYR754", telephony="Ryanair", flight_number="754"), doing, level, **kw)


def test_departure_never_brings_an_arrival_down_nor_approach_a_departure_up():
    """ "American 108, descend 2,000 feet" on Heathrow Departure, to a flight landing there."""
    assert not [o for o in _options("departure", _other("descending", 4000)) if o[0] == "common.descend"]
    assert not [o for o in _options("approach", _other("climbing", 4000)) if o[0] == "common.climb"]
    assert [o for o in _options("approach", _other("descending", 8000, to_nm=30.0)) if o[0] == "common.descend"]


def test_a_climb_never_goes_past_the_types_ceiling_nor_the_trips_cruise():
    """ "Ryanair 754, climb FL410"; "climbs and descents only if it makes sense (Ryanair going to Gatwick descends)"."""
    assert ceiling_ft("B738") == 39000 and ceiling_ft("AT76") == 25000 and ceiling_ft("B77W") == 41000
    climbs = [s["altitude"] for iid, s in _options("center", _other("level", 39000, ceiling_ft=39000)) if iid == "common.climb"]
    assert not climbs
    hop = [s["altitude"] for iid, s in _options("center", _other("climbing", 14000, trip_nm=180.0, ceiling_ft=39000))
           if iid == "common.climb"]
    assert hop and max(hop) <= 18000


def test_a_centre_brings_a_flight_down_only_near_where_its_going():
    far = _options("center", _other("descending", 35000, to_nm=600.0, trip_nm=900.0))
    assert not [o for o in far if o[0] == "common.descend"]
    near = [s["altitude"] for iid, s in _options("center", _other("descending", 30000, to_nm=80.0)) if iid == "common.descend"]
    assert near and min(near) >= 24000  # (80 miles still to go: never down to FL110)


# --- the hold at GIPOL ------------------------------------------------------------------------------------------------


def test_a_hold_flown_straight_past_is_called_off():
    """ "Oops too late, I'm way past that": over GIPOL and on along the transition, told "now number 3" 25 miles
    beyond it, then "leave the holding pattern"."""
    hold = Hold("GIPOL", 47.505, 8.041, 95.0, 93, "right", 1.0, 7000, "arrival traffic", 0.0, 900.0, "0726")
    hold.nearest_nm = 1.2
    own_ = SimpleNamespace(lat=47.39, lon=8.31, hdg_true=117.0)
    d = 13.0
    assert HoldsMixin._hold_missed(own_, hold, d)
    assert not HoldsMixin._hold_missed(SimpleNamespace(lat=47.39, lon=8.31, hdg_true=297.0), hold, d)  # coming back
    assert not HoldsMixin._hold_missed(own_, hold, 4.0)  # in the hold's way still
    hold.nearest_nm = 20.0
    assert not HoldsMixin._hold_missed(own_, hold, d)  # never came near it


# --- the GSX push -----------------------------------------------------------------------------------------------------


def test_once_the_push_is_over_gsxs_interrupt_page_is_answered_stop_here_and_complete():
    from localtc.ground.api import Menu, Service
    from localtc.ground.menu import Pick

    import msgspec

    from localtc.ground.crew import Push

    c = crew()
    c._push = Push(direction="", stage="pushing", t=0.0)  # the push LocalTC's ramp called
    c.own = msgspec.structs.replace(c.own, gs_kt=0.0)
    svc = dict(c.state.services)
    svc["Departure"] = Service(id="Departure", name="Pushback", state="performing",
                               status="waiting for engine-start confirmation", can_trigger=False)
    menu = Menu("Interrupt pushback?", ("Yes, stop here and complete pushback", "No", "Cameras"), (False, False, False))
    c.state = replace(c.state, services=svc)
    out = c._question(menu, 10.0)
    assert Pick(0, "Yes, stop here and complete pushback") in out
    svc["Departure"] = replace(svc["Departure"], status="pushing back")
    c.state = replace(c.state, services=svc)
    c._seen_question = None
    assert not [o for o in c._question(menu, 20.0) if isinstance(o, Pick)]  # still being pushed: not stopped


# --- the copilot's altitude knob --------------------------------------------------------------------------------------


def test_the_a320s_altitude_between_thousands_puts_the_fcu_at_100s_first():
    """ "I couldn't set 3,500" (the knob in thousands), then "my altitude inputs aren't reaching this aircraft" on the
    landing roll."""
    from localtc.crew.actions import Cockpit, plan
    from localtc.crew.commands import Command
    from localtc.crew.profiles import for_aircraft, load_all
    from localtc.sim_api import SetInputEvent, TurnKnob

    p = for_aircraft(load_all(), "A320neo V2", "A20N")
    cockpit = Cockpit(profile=p)
    got = plan(Command("altitude", "3500"), cockpit)
    first, knob = got.writes[0], got.writes[1]
    assert isinstance(first, SetInputEvent) and first.name == "AIRLINER_FCU_ALT_UNITS" and first.value == 0
    assert isinstance(knob, TurnKnob) and knob.learn and knob.target == 3500
    whole = plan(Command("altitude", "6000"), cockpit)
    assert whole.writes[0] == SetInputEvent(name="AIRLINER_FCU_ALT_UNITS", value=1.0)
