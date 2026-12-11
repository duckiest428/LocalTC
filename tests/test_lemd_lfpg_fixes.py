"""Madrid to Paris: the marks of that flight and of its rejoin into Charles de Gaulle."""


def test_madrids_taxi_readback_as_speech_to_text_wrote_it():
    """ "Taxiway, I9, Gate 4, Mic 10, G5, A11, Mic 11, Alpha Zulu, R1": "Mic" is Mike, "I9" the taxiway (not the word
    "I"), and "Alpha Zulu" the route's AZ, shown so. It was "negative" for a readback the pilot had right."""
    from localtc.atc_core.readback import extract
    from localtc.atc_core.readback.normalize import normalize
    from localtc.atc_core.readback.written import with_taxiways

    route = ("I9", "GATE4", "M10", "G5", "A11", "M11", "A", "AZ", "R1")
    said = "Taxiway, I9, Gate 4, Mic 10, G5, A11, Mic 11, Alpha Zulu, R1, Hold short runway 36L, Airfrans 1101."
    heard = extract.taxi_routes(normalize(said), route)
    assert heard and extract.taxi_route_matches(heard[0], route)
    assert "M10, G5, A11, M11, AZ, R1" in with_taxiways(said, route)


def test_a_frequencys_last_decimal_written_apart_is_still_it():
    """Barajas's tower handoff, 118.08: "118 decimal 0A" (its "eight" heard as "A") was "negative": read now, as is "118.0, 8".
    Not every number after a frequency: "118.1, 5 miles" is 118.1."""
    from localtc.atc_core.readback import extract
    from localtc.atc_core.readback.normalize import normalize

    assert extract.frequencies(normalize("119, sorry, 118 decimal 0A, Airfrans 1101."), 118.08)[-1] == 118.08
    assert extract.frequencies(normalize("118.0, 8, Airfrans 1101."), 118.08) == [118.08]
    assert extract.frequencies(normalize("tower 118.1, 5 miles"), 118.08) == [118.1]


def test_rejoined_low_near_the_destination_is_with_its_approach():
    """Paris, rejoined at 5,000 ft 30 miles out: the phase "cruise" for its first seconds, the flight was sent to Reims
    Control (which cleared it to "descend" to FL150). Low and near the destination, it's the approach's."""
    from pathlib import Path

    from localtc.airports import load_airport_dir
    from localtc.atc_core.engine import AtcEngine, EngineConfig
    from localtc.atc_core.phase import FlightPhase as Phase
    from localtc.sim_api import AirportData

    from test_traffic_ground import own_at

    engine = AtcEngine(EngineConfig(origin="KPAE", destination="KBFI", cruise_ft=36000, callsign="AFR1101", seed=3))
    for airport in load_airport_dir(Path(__file__).parent / "fixtures" / "airports"):
        engine.handle(AirportData(t=0.0, airport=airport))
    engine.state.flight.origin, engine.state.flight.destination = "KPAE", "KBFI"
    import msgspec

    own = msgspec.structs.replace(own_at(47.12, -122.30, ground=False), alt_indicated_ft=5000.0, alt_msl_ft=5000.0)
    to = engine._join_target(own, Phase.CRUISE)
    assert to is not None and to.controller == "approach", to
    high = msgspec.structs.replace(own, alt_indicated_ft=36000.0, alt_msl_ft=36000.0)
    assert engine._join_target(high, Phase.CRUISE).controller == "center"  # in the cruise up there: the centre's


def test_an_answer_riding_along_isnt_said_again():
    """ "Can we get a runway 27R ILS please?": "expect ILS runway 27R approach, expect ILS runway 27R approach"."""
    from localtc.atc_core.engine import _says_already

    assert _says_already("Airfrans 1101, expect ILS runway 27R approach.", ", expect ILS runway 27R approach")
    assert not _says_already("Airfrans 1101, cleared to land runway 27R.", "QNH 1013")


def test_ground_calls_first_when_the_pilot_sits_on_its_taxiway():
    """Paris: off the runway on ground's frequency and quiet four minutes, stopped on Z3 with LocalTC's DHL waiting
    behind, and nothing said. Ground calls first with the way in."""
    import msgspec

    from test_traffic_sequencing import ground_engine, said, taxiing

    from localtc.atc_core.phase import FlightPhase

    engine = ground_engine()
    engine.state.phase = "TAXI_IN"
    own = msgspec.structs.replace(taxiing(engine), gs_kt=0.0, ias_kt=0.0)
    engine.tracker.detector.phase, engine.tracker.detector.since_t = FlightPhase.TAXI_IN, own.t - 60  # (landed)
    engine.handle(own)
    engine._tuned_since = own.t
    assert "ground.taxi_to_gate" not in " ".join(said(engine, engine.handle(msgspec.structs.replace(own, t=own.t + 20))))
    out = engine.handle(msgspec.structs.replace(own, t=own.t + 50))
    assert any(i.startswith("ground.taxi_to_gate") or i.startswith("ground.taxi_in") for i in said(engine, out)), \
        said(engine, out)
