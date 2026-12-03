"""A de-icing spot pinned on the EFB's gate map: ground taxis the aircraft there first, the ramp crew de-ices it there
(GSX, or their own trucks), and the next taxi asked for is to the runway."""

import msgspec
from helpers.airports import kpae
from test_engine import parked_engine, say
from test_ground import crew, own, said, services, state_with

from localtc.ground.crew import RampLink, Send


def said_by_atc(outputs):
    return [o for o in outputs if getattr(o, "instruction_id", None)]


def parked():
    return parked_engine(com1=121.8, destination="KPAE", rules="VFR", callsign="N172LT")


def a_north():
    return next(p for p in kpae().taxi_points if p.index == 5)  # taxiway A, far along from the ramp


def test_the_pin_is_taken_beside_a_taxiway_and_not_on_a_runway_or_away_from_everything():
    engine, _ = parked()
    spot = a_north()
    assert engine.set_deice_pad("KPAE", spot.lat + 0.0001, spot.lon) == (True, "set")
    assert engine.deice_pad()["stage"] == "set"
    runway = kpae().runways[0]
    assert engine.set_deice_pad("KPAE", runway.lat, runway.lon) == (False, "on_runway")
    assert engine.set_deice_pad("KPAE", spot.lat + 0.02, spot.lon + 0.02) == (False, "too_far")
    assert engine.set_deice_pad("KBFI", spot.lat, spot.lon) == (False, "not_origin")
    engine.clear_deice_pad()
    assert engine.deice_pad() is None


def test_ground_taxis_to_the_pin_first_then_to_the_runway_once_de_iced():
    engine, own_ = parked()
    spot = a_north()
    engine.set_deice_pad("KPAE", spot.lat, spot.lon)
    out = said_by_atc(say(engine, own_, 5, "Paine Ground, N172LT, at the ramp, ready to taxi with information Bravo"))
    assert out and out[0].instruction_id.startswith("ground.taxi_deice"), [o.text for o in out]
    assert "de-icing pad" in out[0].text and "runway" not in out[0].text.replace("hold short runway", "")
    assert engine.deice_pad()["stage"] == "taxi" and engine.taxi_path()["to"] == "de-icing"
    assert not engine.deice_due()

    there = msgspec.structs.replace(own_, t=60, lat=spot.lat, lon=spot.lon, gs_kt=0.0, parking_brake=True)
    engine.handle(there)
    assert engine.deice_due() and engine.deice_pad()["stage"] == "there"
    engine.deice_done()
    assert engine.deice_pad()["stage"] == "done" and not engine.deice_due()

    out = said_by_atc(say(engine, there, 400, "Paine Ground, N172LT, de-icing complete, ready to taxi"))
    assert out and out[0].instruction_id.startswith("ground.taxi_out"), [o.text for o in out]
    assert engine.deice_pad() is None


def test_no_handoff_to_tower_on_the_way_to_the_pin():
    engine, own_ = parked()
    spot = a_north()
    engine.set_deice_pad("KPAE", spot.lat, spot.lon)
    say(engine, own_, 5, "Paine Ground, N172LT, at the ramp, ready to taxi with information Bravo")
    near = msgspec.structs.replace(own_, t=50, lat=spot.lat - 0.0005, lon=spot.lon, gs_kt=12.0, parking_brake=False)
    out = said_by_atc(engine.handle(near) + engine.handle(msgspec.structs.replace(near, t=52)))
    assert "ground.handoff_tower" not in [o.instruction_id for o in out]


# --- the ramp crew at the pin ---------------------------------------------------------------------------------------


def pad_crew(due):
    done = []
    c = crew(RampLink(deice_due=lambda: due[0], deice_done=lambda: done.append(True)))
    return c, done


def test_at_the_pin_gsx_de_ices_it_and_atc_is_told():
    due = [True]
    c, done = pad_crew(due)
    out = c.tick(1.0)
    assert said(out) and c._queue == ["DeIce"] or any(isinstance(o, Send) and o.service == "DeIce" for o in out)
    c.update(state_with(c, services=services(DeIce="performing")), 30.0)
    c.tick(31.0)
    out = c.update(state_with(c, services=services(DeIce="completed")), 200.0) + c.tick(201.0)
    assert done == [True] and said(out)


def test_without_gsx_the_crews_own_trucks_and_the_brake_first():
    due = [True]
    c, done = pad_crew(due)
    c.own = own(brake=False)
    assert said(c.tick(1.0))  # "set the parking brake"
    c.state = state_with(c, services=services(DeIce="unavailable"))
    c.own = own()
    assert said(c.tick(5.0)) and c._queue == []
    assert not done and not said(c.tick(100.0))
    assert said(c.tick(300.0)) and done == [True]


def test_off_the_pin_nothing_happens():
    due = [False]
    c, done = pad_crew(due)
    assert not said(c.tick(1.0)) and not c._queue and not done
