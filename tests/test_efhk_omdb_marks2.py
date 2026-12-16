"""The second Helsinki-Dubai report (A380): the runway said twice, letters read as the phonetic alphabet."""

from test_deice_pin import parked, said_by_atc
from test_engine import say


def test_a_taxi_to_the_runway_doesnt_say_the_runway_twice():
    """"Can we get a taxi to the runway?" was answered "taxi holding point WG runway 22R via BW, WG, expect runway 22R
    for departure"."""
    engine, own_ = parked()
    out = said_by_atc(say(engine, own_, 5, "Paine Ground, N172LT, at the ramp with information Bravo, can we get a taxi "
                                           "to the runway?"))
    assert out and "taxi" in out[0].text.lower(), [o.text for o in out]
    assert "expect runway" not in out[0].text.lower(), out[0].text


def test_type_letters_are_said_as_letters_not_the_phonetic_alphabet():
    """"Follow the Finnair A T R" came out "follow the Finnair alpha tango romeo"."""
    from localtc.atc_core.phraseology.speech import aircraft_type
    from localtc.tts.aviation import speakable

    for code in ("AT76", "TBM9", "MD11"):
        spoken = speakable("follow the Finnair " + aircraft_type(code)[1])
        assert not any(w in spoken for w in ("alpha", "tango", "romeo", "mike", "delta", "bravo")), spoken


def test_the_sims_own_physics_is_off_for_localtcs_aircraft_on_the_ground():
    """At Miami a 767's height read 24.0 and 25.1 ft by turns, twenty times a second: between two of LocalTC's writes
    the sim's gear sprang it up and down ("the takeoff roll doesn't stick to the ground, the plane becomes shaky").
    With SIM DISABLED, written every 0.3 s it held to the hundredth; in the air the sim's physics is back on."""
    from helpers.sim_fakes import FakeSimConnect
    from test_sim_bridge import FAST

    from localtc.sim_api import AiTrack
    from localtc.sim_bridge.simconnect_source import SimConnectSource

    source = SimConnectSource(FAST, dll_factory=lambda: FakeSimConnect())
    source._ai_tracks, source._ai_physics_off = {}, {}
    set_vars = []
    source._set_ai_var = lambda dll, handle, c: set_vars.append((c.object_id, c.name, c.value))
    source._steer_ai = lambda *a: None
    fake = FakeSimConnect()
    source._track_ai(fake, 0, AiTrack(object_id=7, lat=25.8, lon=-80.29, on_ground=True))
    source._track_ai(fake, 0, AiTrack(object_id=7, lat=25.8, lon=-80.28, on_ground=True, gs_kt=12.0))
    source._track_ai(fake, 0, AiTrack(object_id=7, lat=25.8, lon=-80.20, alt_ft=500.0, on_ground=False, gs_kt=170.0))
    assert [v for v in set_vars if v[1] == "SIM DISABLED"] == [(7, "SIM DISABLED", 1.0), (7, "SIM DISABLED", 0.0)]


def test_the_scenerys_taxiway_number_stays_when_openstreetmap_numbers_it_differently():
    """Dubai: "via K8, K, Z11, Z", where the sim's signs and the pilot's tracking software said Z10 (OpenStreetMap's
    Z11 renamed the scenery's Z10). Des Moines's "A" that's really P is still renamed."""
    from localtc.atc_core.airport.geometry import AirportGeometry
    from localtc.atc_core.airport.real_gates import GateData, RealTaxiway, name_taxiways
    from localtc.sim_api import Airport, TaxiPath, TaxiPoint

    points = tuple(TaxiPoint(index=i, kind="normal", lat=0.0, lon=i * 0.002) for i in range(4))
    paths = (TaxiPath(kind="taxi", start=0, end=1, name="Z10"), TaxiPath(kind="taxi", start=2, end=3, name="A"))
    airport = Airport(icao="OMDB", lat=0.0, lon=0.003, elev_ft=60.0, taxi_points=points, taxi_paths=paths)
    data = GateData(icao="OMDB", taxiways=(RealTaxiway(ref="Z11", line=((0.0, -0.001), (0.0, 0.0025))),
                                           RealTaxiway(ref="P", line=((0.0, 0.0035), (0.0, 0.0075)))))
    geo = AirportGeometry(airport)
    named = name_taxiways(airport, data, geo.xy)
    assert [p.name for p in named.taxi_paths] == ["Z10", "P"]


def test_the_ramps_calls_in_a_row_dont_each_open_with_ground_to_cockpit():
    """"Flight deck, ground. We're connected", "Ground to cockpit. Brakes released", "Ground to cockpit. Engine start
    after the push" in nine seconds: "too many ground to cockpit in a row"."""
    from localtc.ground.service import _on_the_air
    from localtc.sim_api import RampSpeech

    first = _on_the_air(RampSpeech(t=0.0, text="We're connected. Release parking brake, please."))
    assert first.text.split(".")[0] in ("Ground to cockpit", "Ground to flight deck", "Cockpit, ground", "Flight deck, ground")
    next_ = _on_the_air(RampSpeech(t=5.0, text="Ground to cockpit. Brakes released, pushing back."), talking=True)
    assert next_.text == "Brakes released, pushing back."
    plain = _on_the_air(RampSpeech(t=9.0, text="Engine start after the push is complete, please."), talking=True)
    assert plain.text == "Engine start after the push is complete, please."
