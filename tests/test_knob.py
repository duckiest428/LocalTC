"""Turning an FCU knob to a value in closed loop (sim_bridge/knob.py), and the profile's way to ask for it."""

from localtc.sim_bridge.knob import KnobTurn


def _run(turn: KnobTurn, value: float, per_step: float, *, accel: bool = False) -> float:
    """A knob against a fake reading: each step moves it ``per_step`` (or more once turned steadily)."""
    now, streak = 0.0, 0
    for _ in range(2000):
        what = turn.due(now)
        if what == "step":
            streak += 1
            value += turn.pending.pop() * per_step * (3 if accel and streak > 10 else 1)
        elif what == "read":
            streak = 0
            turn.on_value(value, now)
        if turn.done:
            return value
        now += 0.01
    raise AssertionError("never done")


def test_a_knob_is_turned_until_it_reads_the_target():
    assert _run(KnobTurn("SPD", 250, 1), 100, 1) == 250
    assert _run(KnobTurn("SPD", 140, 1), 399, 1, accel=True) == 140  # the speed-up overshoots: it comes back


def test_a_heading_goes_the_short_way_round():
    turn = KnobTurn("HDG", 5, 1, wrap=360)
    assert _run(turn, 350, 1) % 360 == 5
    assert turn.reads < 10


def test_an_altitude_knob_in_thousands_stops_at_the_nearest():
    assert _run(KnobTurn("ALT", 12000, 1000), 5000, 1000) == 12000


def test_a_knob_that_moves_nothing_is_given_up():
    turn = KnobTurn("X", 250, 1)
    assert _run(turn, 100, 0) == 100 and turn.reads <= 5


def test_a_profile_knob_turns_to_the_value():
    from localtc.crew.actions import KNOB_CHECK_S, Cockpit, plan
    from localtc.crew.commands import Command
    from localtc.crew.profiles import Profile, Write
    from localtc.sim_api import TurnKnob

    p = Profile(name="x", actions={"altitude": Write(knob="INSTRUMENT_FCU_ALT_KNOB", step=1000)})
    got = plan(Command("altitude", "12000"), Cockpit(profile=p))
    assert got.writes == (TurnKnob(name="INSTRUMENT_FCU_ALT_KNOB", var="AUTOPILOT ALTITUDE LOCK VAR", unit="feet",
                                   target=12000.0, step=1000.0),)
    assert got.check_s == KNOB_CHECK_S


def _fenix():
    from localtc.crew.profiles import for_aircraft, load_all
    return for_aircraft(load_all(), "FenixA319 IAE WF SD", "A319")


def test_the_fenix_fcu_is_turned_by_what_its_window_is_short_of():
    """Turned 600 clicks down past the stop and then up, the Fenix was seconds behind and lost the second turn: the
    window at 100 ft with "5,000 set" said."""
    from localtc.crew.actions import Cockpit, plan
    from localtc.crew.commands import Command
    from localtc.sim_api import SetSimVar

    c = Cockpit(profile=_fenix())
    scale, turn = plan(Command("altitude", "12000"), c).writes
    assert scale == SetSimVar(name="L:S_FCU_ALTITUDE_SCALE", unit="number", value=1.0)
    assert (turn.name, turn.var, turn.target, turn.step, turn.counter) == \
        ("L:E_FCU_ALTITUDE", "L:N_FCU_ALTITUDE", 12000.0, 1000.0, True)
    scale, turn = plan(Command("altitude", "3500"), c).writes
    assert scale.value == 0.0 and turn.step == 100.0  # between thousands: a hundred a click
    speed, = plan(Command("speed", "250"), c).writes
    assert (speed.name, speed.var, speed.counter) == ("L:E_FCU_SPEED", "L:N_FCU_SPEED", True)


def _turned(window: float, target: float, step: float) -> tuple[float, int]:
    """A Fenix FCU window turned to ``target``: (what it shows, the turns sent)."""
    turn, now, sent = KnobTurn("L:E_FCU_ALTITUDE", target, step, burst=60, bulk=True), 0.0, 0
    for _ in range(5000):
        what = turn.due(now)
        if what == "step":
            clicks, sent = turn.pending.pop(), sent + 1
            floor = window // step * step
            window = floor + step * (clicks if clicks > 0 or floor == window else clicks + 1)
            window = min(49000.0, max(100.0, window))
        elif what == "read":
            turn.on_value(window, now)
        if turn.done:
            break
        now += 0.05
    return window, sent


def test_a_counter_takes_its_clicks_at_once():
    assert _turned(100.0, 36000.0, 1000.0) == (36000.0, 1)
    assert _turned(36000.0, 5000.0, 1000.0) == (5000.0, 1)
    assert _turned(3500.0, 4000.0, 1000.0) == (4000.0, 1)  # (half a click off isn't there)


def test_the_fenix_brake_and_belts_are_its_own():
    from localtc.crew.actions import Cockpit, as_read, plan
    from localtc.crew.commands import Command
    from localtc.sim_api import SetSimVar

    from test_copilot_deck import own

    p = _fenix()
    assert as_read(own(0.0), p, {"L:S_MIP_PARKING_BRAKE": 1.0}).parking_brake
    assert plan(Command("seatbelt", "off"), Cockpit(profile=p)).writes == (SetSimVar(name="L:S_OH_SIGNS", unit="number", value=0.0),)


def test_the_descent_for_later_is_set_and_not_pushed():
    from localtc.crew.actions import Cockpit, plan
    from localtc.crew.commands import Command

    from test_copilot_deck import own

    flying = own(0.0, on_ground=False)
    assert plan(Command("altitude", "5000"), Cockpit(profile=_fenix(), own=flying)).after
    assert not plan(Command("altitude", "5000"), Cockpit(profile=_fenix(), own=flying, descent_later=True)).after


def test_a_switch_each_side_is_two_writes_and_an_unread_light_isnt_checked():
    from localtc.crew.actions import Cockpit, plan
    from localtc.crew.commands import Command
    from localtc.sim_api import AircraftSystems

    c = Cockpit(profile=_fenix(), systems=AircraftSystems(t=0.0, light_landing=True))
    got = plan(Command("light", "on", "landing"), c)
    assert [w.name for w in got.writes] == ["L:S_OH_EXT_LT_LANDING_L", "L:S_OH_EXT_LT_LANDING_R"]
    assert got.check(c) is None and not got.already  # the sim's landing light is the Fenix's nose T.O. light


def test_what_an_aircraft_cant_do_is_the_pilots_from_the_start():
    from localtc.crew.pm import PilotMonitoring
    from localtc.sim_api import AircraftIdentity

    from test_copilot_deck import FakeEngine, heard, said, sent

    pm = PilotMonitoring(FakeEngine())
    pm.observe(AircraftIdentity(t=0.0, title="FenixA320 CFM", atc_model="A320"))
    out = heard(pm, 1.0, "vertical speed minus eight hundred", 0.95)
    assert not sent(out) and any("that one's yours" in w for w in said(out))


def test_an_fcu_altitude_at_index_3_is_the_one_the_copilot_reads():
    from localtc.crew.pm import PilotMonitoring
    from localtc.sim_api import AircraftIdentity, AircraftSystems

    from test_copilot_deck import FakeEngine

    pm = PilotMonitoring(FakeEngine())
    pm.observe(AircraftIdentity(t=0.0, title="Airbus A330-900neo Delta", atc_model="A330"))
    pm.observe(AircraftSystems(t=1.0, ap_altitude_sel=5000, ap_altitude_sel_3=12000))
    assert pm.cockpit.profile.name == "Headwind A330-900" and pm.cockpit.systems.ap_altitude_sel == 12000


def test_the_737s_landing_lights_are_a_switch_each_side_and_on_is_0():
    from localtc.crew.actions import Cockpit, plan
    from localtc.crew.commands import Command
    from localtc.crew.profiles import for_aircraft, load_all
    from localtc.sim_api import SetInputEvent

    c = Cockpit(profile=for_aircraft(load_all(), "737 Max 8 Passengers", "N738B"))
    assert plan(Command("light", "on", "landing"), c).writes == (
        SetInputEvent(name="LIGHTING_LANDING_LIGHT_FIXED_L", value=0.0),
        SetInputEvent(name="LIGHTING_LANDING_LIGHT_FIXED_R", value=0.0))


def test_a_lever_that_doesnt_move_is_tried_with_its_other_code():
    """The FSLabs's gear lever: 76000 is down in one cockpit model, up in the other."""
    turn = KnobTurn("GEAR_DOWN", 0, 100, flippable=True)
    value, now = 100.0, 0.0
    for _ in range(2000):
        what = turn.due(now)
        if what == "step":
            step = turn.pending.pop()
            if turn.flip:  # only the other code moves it
                value = max(0.0, min(100.0, value + step * 100))
        elif what == "read":
            turn.on_value(value, now)
        if turn.done:
            break
        now += 0.01
    assert turn.flip and value == 0.0


def test_each_turn_is_from_the_counter_as_it_is_then(monkeypatch):
    """The Fenix takes a turn of its FCU encoder and puts the counter back to 0: "-600 then +17" written as one running
    total (-600, then -583) turned it down twice, and the FCU read 0100 for 17,000. Each turn is from the counter
    read again."""
    import struct

    from localtc.sim_bridge import simconnect_source as src

    class Fenix:
        counter, knob = 0.0, 17000.0
        reads: list[int] = []

        def set_data_on_sim_object(self, handle, define_id, obj, data):
            turn = struct.unpack("<d", data)[0] - self.counter
            self.knob = min(49000.0, max(100.0, self.knob + 1000.0 * turn))
            self.counter = 0.0  # taken, and put back

        def request_data_on_sim_object(self, handle, request, define_id, obj, period):
            self.reads.append(define_id)

    fenix = Fenix()
    source = object.__new__(src.SimConnectSource)
    source._nudges, source._nudge_at, source._nudge_wait = {7: [-600.0, 17.0]}, {}, {}
    clock = [100.0]
    monkeypatch.setattr(src.time, "monotonic", lambda: clock[0])
    source._on_nudge(7, fenix.counter)
    for _ in range(6):
        source._nudge(fenix, 0)
        if fenix.reads:
            fenix.reads.clear()
            source._on_nudge(7, fenix.counter)
        clock[0] += 0.2
    assert fenix.knob == 17100.0  # past the stop to 100, then up 17 thousand
    assert not source._nudges.get(7)
