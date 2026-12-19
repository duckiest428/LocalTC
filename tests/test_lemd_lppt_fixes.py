"""Madrid to Lisbon, and a performance test at Kennedy: the marks on them.

The live flights' reach on the ground; a taxi route never naming an apron lane ("GATE4") nor turning sharper than an
aircraft can; Lisbon's transition altitude said as an altitude; the copilot letting the arrival's restrictions hold the
aircraft up; no go-around for one turning off; the copilot one voice; a new blend when a region's voices run out.
"""

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import msgspec
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

from test_atc_realism import _on_14r  # noqa: E402
from test_traffic_ground import manager, own_at  # noqa: E402
from test_traffic_sequencing import approaching, said, tower_engine  # noqa: E402

from localtc.atc_core import region as regions  # noqa: E402
from localtc.atc_core.airport.taxi_route import sayable  # noqa: E402
from localtc.atc_core.engine import AtcEngine  # noqa: E402
from localtc.atc_core.phraseology import speech  # noqa: E402
from localtc.sim_api import ArrivalLeg, OwnshipState, TrafficSnapshot  # noqa: E402
from localtc.tts.persona import Casting, _new_blends, persona_for  # noqa: E402
from localtc.tts.player import AudioPlayer, Clip  # noqa: E402


def test_on_the_ground_the_live_flights_are_the_airports_own():
    """ "This range for live flights is still a little crazy... it doesn't make an impact at all since we are just on
    the ground"; then, with only the last 15 miles, "there is literally 0 arrivals": the ones coming in to this airport
    from 40, the ones climbing out of it from 15, nobody flying by. In the air, the whole radius."""
    from localtc.traffic.feed import Flight
    from localtc.traffic.manager import CLIMBING_OUT_NM, GROUND_REACH_NM

    m = manager()
    m.on_own(own_at())
    # Few about (Dubai at night, four in the feed): all of them, from the whole radius. Plenty: as below.
    assert m.reach_nm() == m.s.radius_nm and m._few
    for i in range(40):
        m.flights[f"x{i}"] = Flight(f"x{i}", f"ANA{i}", "", "B738", "A3", 35.6, 139.8, 9000.0, False, 250.0, 0.0, 0.0, "", 0.0)
    assert m.reach_nm() == GROUND_REACH_NM < m.s.radius_nm
    a = m.airports[m._near_airport(m.own.lat, m.own.lon)]

    def flight(miles: float, track: float, vs: float, alt: float) -> str | None:
        f = Flight("abc123", "JAL1", "", "B789", "A5", a.lat + miles / 60, a.lon, alt, False, 250.0, track, vs, "", 0.0)
        return m._kind_of(f, m._dist_nm(f.lat, f.lon))

    assert flight(30, 180.0, -1200.0, 9000.0) == "arrival"  # coming down to it
    assert flight(30, 0.0, -1200.0, 9000.0) is None  # going down to somewhere else
    assert flight(30, 180.0, -1200.0, 30000.0) is None  # (far too high for this one)
    assert flight(CLIMBING_OUT_NM - 2, 0.0, 1800.0, 7000.0) == "departure"
    assert flight(CLIMBING_OUT_NM + 10, 0.0, 1800.0, 12000.0) is None and flight(30, 90.0, 0.0, 35000.0) is None
    m.on_own(msgspec.structs.replace(own_at(), on_ground=False, alt_agl_ft=6000.0, alt_msl_ft=6000.0, vs_fpm=1500.0))
    assert m.reach_nm() == m.s.radius_nm


def test_an_apron_lane_isnt_a_taxiway_ground_names():
    """Madrid's apron lanes are "GATE1" to "GATE14": "taxi via I, GATE4, M10" ("gate4??")."""
    assert sayable("GATE4") == "" and sayable("PARKING") == "" and sayable("APRON 3") == ""
    assert sayable("M10") == "M10" and sayable("AZ2") == "AZ2" and sayable("c7") == "C7" and sayable("A-1") == "A1"
    assert sayable("TWY B") == "B" and sayable("") == ""


def test_lisbons_transition_altitude_is_an_altitude():
    """ "Descend FL040" at Lisbon, whose transition altitude is 4,000 ft: an altitude, "4,000 feet"; above it, levels.
    The FAA's 18,000 is FL180 itself."""
    lisbon = regions.region_for("LPPT")
    assert lisbon.transition_ft == 4000 and lisbon.levels_from == 4001
    with regions.speaking(lisbon):
        assert speech.altitude_display(4000) == "4,000 feet"
        assert speech.altitude(4000) == "four thousand feet"
        assert speech.altitude_display(5000) == "FL050"
    with regions.speaking(regions.region_for("KJFK")):
        assert speech.altitude_display(18000) == "FL180"
        assert speech.altitude_display(17000) == "17,000"


def _upul2b_engine():
    """UPUL2B's restrictions, as the sim's navdata has them: 7,000 from DEKKI to PT851, then 4,000."""
    legs = (ArrivalLeg(fix="DEKKI", lat=38.963058, lon=-8.695667, altitude="at", alt1_ft=7000),
            ArrivalLeg(fix="ROMEP", lat=39.065364, lon=-8.720614, altitude="above", alt1_ft=7000),
            ArrivalLeg(fix="ERMIG", lat=39.152403, lon=-8.794006, altitude="above", alt1_ft=7000),
            ArrivalLeg(fix="PT855", lat=39.210842, lon=-8.90475, altitude="above", alt1_ft=7000),
            ArrivalLeg(fix="PT853", lat=39.231714, lon=-9.035911, altitude="above", alt1_ft=7000),
            ArrivalLeg(fix="PT851", lat=39.211806, lon=-9.167314, altitude="at", alt1_ft=7000),
            ArrivalLeg(fix="ARNIT", lat=38.990722, lon=-8.959336, altitude="at", alt1_ft=4000))
    engine = SimpleNamespace(_star_legs={"UPUL2B": legs}, cfg=SimpleNamespace(star="UPUL2B", arr_runway="20"),
                             state=SimpleNamespace(assignments=SimpleNamespace(heading=None, arrival_runway="20")))
    engine._star_ahead = lambda own, runway: AtcEngine._star_ahead(engine, own, runway)
    return engine


def _at(lat: float, lon: float, alt: float, hdg: float) -> OwnshipState:
    return OwnshipState(t=0, lat=lat, lon=lon, alt_msl_ft=alt, alt_indicated_ft=alt, alt_agl_ft=alt, altimeter_inhg=29.92,
                        hdg_mag=hdg, hdg_true=hdg, ias_kt=210, gs_kt=217, vs_fpm=0, on_ground=False, squawk="3300",
                        xpdr_mode="altitude", com1_mhz=119.105, com2_mhz=121.5)


def test_the_arrivals_restrictions_hold_the_aircraft_up_not_a_forgotten_descent():
    """ "We're cleared to FL040, still level at FL070" on the UPUL2B, held at 7,000 by it ("altitude constraints bro")."""
    engine = _upul2b_engine()
    between_romep_and_ermig = _at(39.12, -8.77, 7098, 323)
    assert AtcEngine.star_keeps_up(engine, between_romep_and_ermig)
    assert not AtcEngine.star_keeps_up(engine, msgspec.structs.replace(between_romep_and_ermig, alt_indicated_ft=11000))
    engine.state.assignments.heading = 250  # vectored off it: the cleared altitude is what holds
    assert not AtcEngine.star_keeps_up(engine, between_romep_and_ermig)


def test_no_go_around_for_one_turning_off_down_the_runway():
    """Lisbon: an A320 2 km down 20, turning off at 9 knots, its middle just on the edge, had the user sent around at
    three quarters of a mile ("traffic was barely on the runway, that isn't a go around")."""
    engine = tower_engine()
    half = engine.geometry("KBFI").end("14R").runway.half_width
    hdg = (engine.geometry("KBFI").end("14R").heading_true + 35) % 360
    engine.handle(TrafficSnapshot(t=1.0, targets=(_on_14r(engine, along_m=1960.0, lateral_m=half - 1.0, gs_kt=9.5,
                                                          hdg=hdg),)))
    out = engine.handle(approaching(engine, distance_nm=0.75))
    assert "tower.go_around_now" not in said(engine, out)


def test_one_standing_on_the_runway_still_sends_the_pilot_around():
    engine = tower_engine()
    engine.handle(TrafficSnapshot(t=1.0, targets=(_on_14r(engine, along_m=600.0, gs_kt=0.0),)))
    out = engine.handle(approaching(engine, distance_nm=1.0))
    assert "tower.go_around_now" in said(engine, out)


def test_the_copilot_says_one_thing_at_a_time(monkeypatch):
    """His readback on the radio began a tenth of a second into his intercom callout: two of him talking at once ("lets
    make sure the copilot has one audio at a time")."""
    import sounddevice as sd

    spans: list[tuple[str, float, float]] = []

    class Stream:
        """sounddevice's output stream, stood in for: when each line started and ended."""

        def __init__(self, *a, **k):
            self.started = time.monotonic()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            spans.append((threading.current_thread().name, self.started, time.monotonic()))
            return False

        def write(self, block):
            time.sleep(0.01)

    monkeypatch.setattr(sd, "OutputStream", Stream)
    monkeypatch.setattr(sd, "query_devices", lambda *a, **k: {"default_samplerate": 1000})
    player = AudioPlayer()
    player.pilot_talking = False
    tone = np.zeros(300, dtype=np.float32)  # 0.3 s at 1000 Hz
    intercom = player.play(Clip(tone, 1000, "intercom"))
    time.sleep(0.05)
    radio = player.play(Clip(tone, 1000, "pilot"))
    assert intercom.done.wait(5) and radio.done.wait(5)
    (_, a0, a1), (_, b0, b1) = sorted(spans, key=lambda s: s[1])
    assert b0 >= a1 - 0.02, spans  # the second began once the first had ended


def test_a_region_short_of_voices_gets_new_blends_of_its_own():
    """Spain's men are two Kokoro voices: Barajas Tower and Madrid Departure were one man ("can't this program create
    blends for the voices?")."""
    from localtc.tts.accents import ACCENTS
    from localtc.tts.library import parts, voices_for
    spain = ACCENTS["es"] if isinstance(ACCENTS, dict) else next(a for a in ACCENTS if a.id == "es")
    pool = list(voices_for(spain, "M"))
    more = _new_blends(pool)
    assert more and not set(more) & set(pool)
    assert all(parts(v)[0][0] in {"em_alex", "em_santa"} for v in more)  # the region's own accent leads each
    casting = Casting()
    stations = ["Barajas Delivery", "Barajas Ground", "Barajas Tower", "Madrid Departure", "Madrid Control",
                "Madrid Control #2", "Barajas Ground #2", "Madrid Approach"]
    cast = [casting.cast(persona_for(s), pool) for s in stations]
    assert len(set(cast)) == len(cast), cast  # eight controllers, eight voices
