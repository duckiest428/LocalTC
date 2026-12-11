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
