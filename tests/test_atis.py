"""ATIS and weather: sampling at the airport, the letter, the runway in use, the ATC notes, and the console."""

import io
from pathlib import Path

import msgspec
import pytest

from localtc.airports import load_airport_dir
from localtc.atc_core.airport import AirportGeometry
from localtc.atc_core.engine import AtcEngine, EngineConfig
from localtc.atc_core.values import Wind
from localtc.atc_core.weather import AtisBoard, Weather, WeatherTracker, remarks
from localtc.console import FlightConsole
from localtc.replay import Recording
from localtc.sim_api import (
    AirportData,
    AtcAlert,
    AtcTransmission,
    AtisBroadcast,
    OwnshipState,
    PhaseChanged,
    RadioTuned,
    ReadbackEvaluated,
    Transcript,
)

FIXTURES = Path(__file__).parent / "fixtures"
AIRPORTS = {a.icao: a for a in load_airport_dir(FIXTURES / "airports")}


def parked(**kw) -> OwnshipState:
    own = next(e for e in Recording(FIXTURES / "ifr_kpae_kbfi").events() if isinstance(e, OwnshipState))
    return msgspec.structs.replace(own, **({"temperature_c": 14.0, "visibility_m": 16000.0, "zulu_s": 63180.0} | kw))


def geometry(icao: str) -> AirportGeometry:
    return AirportGeometry(AIRPORTS[icao])


def weather(direction_true: float, kt: int, *, gust: int | None = None, **kw) -> Weather:
    return Weather(Wind(int(direction_true) % 360 or 360, kt), gust_kt=gust, wind_dir_true=direction_true,
                   **({"altimeter_inhg": 29.92} | kw))


def test_surface_weather_is_sampled_on_the_ground_at_the_airport():
    tracker = WeatherTracker()
    geos = {"KPAE": geometry("KPAE"), "KBFI": geometry("KBFI")}
    tracker.update(parked(wind_dir_true=340.0, wind_kt=9.0, altimeter_setting_inhg=30.05), geos)
    kpae = tracker.surface("KPAE", geos)
    assert kpae is not None and kpae.wind.speed_kt == 9 and kpae.altimeter_inhg == 30.05 and kpae.temperature_c == 14
    assert kpae.visibility_sm == 9.9
    # KBFI hasn't been sampled: the nearby KPAE sample stands in until the aircraft gets there.
    stand_in = tracker.surface("KBFI", geos)
    assert (stand_in.wind, stand_in.altimeter_inhg, stand_in.visibility_sm) == (kpae.wind, kpae.altimeter_inhg, kpae.visibility_sm)


def test_the_letter_advances_only_on_a_real_change_and_not_too_often():
    board, geo = AtisBoard(seed=1), geometry("KPAE")
    first = board.update("KPAE", geo, weather(340, 8), 63180.0, "Paine Field", t=0.0)
    # Timed as the latest routine observation, 16:53 (it's 17:33).
    assert first is not None and first.runway == "34L" and first.zulu == "1653"
    assert board.update("KPAE", geo, weather(345, 9), 63180.0, "Paine Field", t=700.0) is None  # same weather
    assert board.update("KPAE", geo, weather(340, 8, altimeter_inhg=29.80), 63180.0, "Paine Field", t=100.0) is None  # too soon
    # A special within half an hour of the last ATIS waits (the sim's weather shifts all the time; pilots found a new
    # letter every ten minutes nothing like the real thing) ...
    assert board.update("KPAE", geo, Weather(Wind(340, 8), altimeter_inhg=29.80, wind_dir_true=340.0), 63900.0,
                        "Paine Field", t=700.0) is None
    changed = board.update("KPAE", geo, Weather(Wind(340, 8), altimeter_inhg=29.80, wind_dir_true=340.0), 63900.0,
                           "Paine Field", t=1900.0)
    assert changed is not None and changed.letter == chr(ord(first.letter) + 1) if first.letter != "Z" else "A"
    # ... and so does one that's no real change: 7 kt more wind, or the altimeter by 0.02.
    assert board.update("KPAE", geo, Weather(Wind(340, 15), altimeter_inhg=29.82, wind_dir_true=340.0), 63900.0,
                        "Paine Field", t=4000.0) is None


def test_a_change_of_runway_is_a_new_atis_soon():
    board, geo = AtisBoard(), geometry("KPAE")
    first = board.update("KPAE", geo, weather(340, 8), 0.0, "Paine Field")
    turned = board.update("KPAE", geo, weather(160, 12), 0.0, "Paine Field", t=400.0)
    assert turned is not None and turned.runway.startswith("16") and turned.letter != first.letter


def test_the_runway_in_use_holds_until_the_tailwind_is_too_strong():
    board, geo = AtisBoard(), geometry("KPAE")
    assert board.update("KPAE", geo, weather(340, 8), 0.0, "Paine Field").runway == "34L"
    board.update("KPAE", geo, weather(170, 4), 0.0, "Paine Field", t=2000.0)
    assert board.current["KPAE"].runway == "34L"  # a light tailwind: no change (no new ATIS for it either)
    assert board.update("KPAE", geo, weather(160, 12), 0.0, "Paine Field", t=4000.0).runway.startswith("16")


def test_the_runway_goes_the_way_the_traffic_does_when_the_wind_allows():
    """The sim's own arrivals and departures on 16 (``AtisBoard.flows``): this flight goes that way too, not head-on
    into them, when the wind on 16 is fine; a strong tailwind on it still turns it round."""
    board, geo = AtisBoard(), geometry("KPAE")
    board.flows["KPAE"] = geo.end("16R").heading_true
    assert board.update("KPAE", geo, weather(340, 4), 0.0, "Paine Field").runway.startswith("16")
    board = AtisBoard()
    board.flows["KPAE"] = geo.end("16R").heading_true
    assert board.update("KPAE", geo, weather(340, 15), 0.0, "Paine Field").runway.startswith("34")


def test_cautions_for_the_weather():
    geo = geometry("KPAE")
    end = geo.end("34L")
    assert remarks(geo, end, weather(340, 8)) == ()
    assert "caution gusty winds" in remarks(geo, end, weather(340, 15, gust=27))
    assert "caution strong crosswind" in remarks(geo, end, weather(250, 20))
    assert "caution low visibility" in remarks(geo, end, weather(340, 5, visibility_sm=1.5))
    assert "caution wet runway" in remarks(geo, end, weather(340, 5, precip="rain"))


def test_atis_text_and_spoken_form():
    info = AtisBoard(seed=1).update("KPAE", geometry("KPAE"), weather(340, 8, temperature_c=14, visibility_sm=10.0),
                                   63180.0, "Paine Field")
    assert info.text.startswith(f"Paine Field information {info.text.split()[3]}")
    assert "Wind 340 at 8. Visibility 10. Temperature 14. Altimeter 29.92." in info.text
    assert "ILS runway 34L approach in use" in info.text
    assert "altimeter two niner niner two" in info.spoken and "three four left" in info.spoken


def engine_at_kpae() -> tuple[AtcEngine, OwnshipState]:
    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7))
    for airport in AIRPORTS.values():
        engine.handle(AirportData(t=0.0, airport=airport))
    own = parked()
    engine.handle(own)
    return engine, own


def test_tuning_the_atis_frequency_broadcasts_it():
    engine, own = engine_at_kpae()
    out = engine.handle(msgspec.structs.replace(own, t=own.t + 1, com1_mhz=128.65))
    tuned = next(e for e in out if isinstance(e, RadioTuned))
    atis = next(e for e in out if isinstance(e, AtisBroadcast))
    assert tuned.controller == "atis" and tuned.station == "Paine Field ATIS"
    assert atis.airport == "KPAE" and atis.letter == engine.current_atis("KPAE").letter
    # Tuned away and back: broadcast again (the pilot may have missed it).
    engine.handle(msgspec.structs.replace(own, t=own.t + 2, com1_mhz=121.8))
    again = engine.handle(msgspec.structs.replace(own, t=own.t + 3, com1_mhz=128.65))
    assert any(isinstance(e, AtisBroadcast) for e in again)



def test_the_atis_on_com2_is_heard_while_com1_talks_to_ground():
    """A VFR flight with ground on COM1 and the ATIS on COM2, listened to: "unable to listen to ATIS on COM2". Heard on
    COM2 now, ground still the one talked to; COM2 off it (or not listened to), it stops."""
    engine, own = engine_at_kpae()
    own = msgspec.structs.replace(own, com1_mhz=121.8, com2_mhz=128.65, com2_rx=True)
    out = engine.handle(msgspec.structs.replace(own, t=own.t + 1))
    atis = [e for e in out if isinstance(e, AtisBroadcast)]
    assert [(a.radio, a.airport) for a in atis] == [(2, "KPAE")] and atis[0].spoken
    assert engine.state.comms.tuned is not None and engine.state.comms.tuned.station == "Paine Ground"
    out = engine.handle(msgspec.structs.replace(own, t=own.t + 2, com2_rx=False))
    stop = [e for e in out if isinstance(e, AtisBroadcast)]
    assert [(a.radio, a.spoken) for a in stop] == [(2, "")]
    out = engine.handle(msgspec.structs.replace(own, t=own.t + 3))
    assert [a.radio for a in out if isinstance(a, AtisBroadcast)] == [2]  # back on: again from the start

def test_taxi_clearance_gives_the_atis_only_to_a_pilot_without_it():
    for report, expect_note in (("", True), (", with information {letter}", False)):
        engine, own = engine_at_kpae()
        own = msgspec.structs.replace(own, com1_mhz=121.8)
        engine.handle(own)
        letter = engine.current_atis("KPAE").letter
        from localtc.atc_core.phraseology import speech

        text = f"Paine Ground, N172LT, ready to taxi{report}".format(letter=speech.letter(letter))
        engine.handle(Transcript(t=own.t + 1, text=text))
        out = []
        for dt in range(2, 8):
            out += [o for o in engine.handle(msgspec.structs.replace(own, t=own.t + dt)) if isinstance(o, AtcTransmission)]
        assert ("is current, altimeter" in out[0].text) == expect_note, out[0].text


def test_console_shows_the_radio_and_hides_the_noise():
    console = FlightConsole(io.StringIO(), color=False, width=80)
    long = "N172LT, cleared to Boeing Field airport as filed, climb and maintain 5,000, expect 5,000 one zero " \
           "minutes after departure, departure frequency 124.675, squawk 4521."
    lines = console.lines(AtcTransmission(t=75.0, station="Paine Clearance", frequency_mhz=127.25, text=long))
    assert lines[0] == "01:15  ATC  Paine Clearance 127.250"
    assert all(line.startswith(" " * 12) and len(line) <= 80 for line in lines[1:]) and len(lines) >= 3
    assert console.lines(Transcript(t=80.0, text="Cleared to Boeing Field, 2LT", source="voice")) == [
        "01:20  YOU  Cleared to Boeing Field, 2LT"]
    assert "readback ok" in console.lines(ReadbackEvaluated(t=80.0, instruction_id="clearance.ifr", status="correct"))[0]
    assert console.lines(PhaseChanged(t=90.0, previous="PARKED", phase="TAXI_OUT", reason="moving")) == ["01:30  -- Taxiing"]
    assert "Taxiing without a taxi clearance" in console.lines(AtcAlert(t=91.0, kind="taxi_without_clearance"))[0]
    tuned = RadioTuned(t=95.0, frequency_mhz=121.8, controller="ground", station="Paine Ground")
    assert console.lines(tuned) == ["01:35  COM1  121.800  Paine Ground"] and console.lines(tuned) == []  # once


# --- 0.4: the ATIS from every part of the weather and the airport's operations ---------------------------------------


from localtc.atc_core.atis import Layer, Notice
from localtc.atc_core.atis.observation import CloudProfile
from localtc.atc_core.region import Region

ICAO = Region("icao", 6000)


def atis(w: Weather, *, region=None, notams=False, zulu=63180.0, icao="KPAE"):
    return AtisBoard(seed=1, notams=notams, region=region).update(icao, geometry(icao), w, zulu, "Paine Field")


def test_the_faa_broadcast_in_its_order_with_every_weather_element():
    w = weather(160, 20, gust=32, visibility_sm=0.5, precip="rain", precip_rate_mm=9.0, temperature_c=2, dewpoint_c=1,
                sky=(Layer("FEW", 200), Layer("OVC", 300)), variable_from=130, variable_to=190)
    text = atis(w).text
    order = ["information", "Wind 160 at 20 gusts 32, variable between 130 and 190", "Visibility 1/2, heavy rain, fog",
             "RVR 4000", "Few clouds at 200, ceiling 300 overcast", "Temperature 2, dew point 1", "Altimeter 29.92",
             "approach in use", "Landing and departing runway", "condition codes 5, 5, 5", "wind shear", "Deicing",
             "Read back all runway hold short instructions", "Advise on initial contact"]
    places = [text.index(part) for part in order]
    assert places == sorted(places), text
    assert "RNAV runway 16R approach in use" in text  # below a visual: the instrument approach (16R has no ILS)


@pytest.mark.parametrize(("w", "said"), [
    (weather(0, 1), "Wind calm"),
    (weather(340, 4, variable_from=300, variable_to=20), "Wind variable at 4"),
    (weather(340, 8, visibility_sm=1.25), "Visibility 1 1/4"),
    (weather(340, 8, visibility_sm=0.25, in_cloud=True, sky=(Layer("VV", 100),)), "Indefinite ceiling 100, sky obscured"),
    (weather(340, 8, visibility_sm=4, temperature_c=25), "Visibility 4, haze"),
    (weather(340, 8, visibility_sm=4, smoke=True), "Visibility 4, smoke"),
    (weather(340, 8, precip="rain", precip_rate_mm=1.0, temperature_c=-1), "light freezing rain"),
    (weather(340, 8, sky=(), clear_below_ft=12500), "Sky clear"),
])
def test_faa_phrasing(w, said):
    assert said.lower() in atis(w).text.lower()


def test_the_icao_broadcast():
    info = atis(weather(270, 12, gust=25, visibility_sm=10, temperature_c=15, dewpoint_c=10, sky=(), clear_below_ft=6000),
                region=ICAO)
    text = info.text
    assert text.index("Expect ILS") < text.index("Transition level 70") < text.index("Wind 270 degrees 12 knots, gusting 25")
    assert "CAVOK" in text and "QNH 1013" in text and "Acknowledge receipt of information" in text
    low = atis(weather(270, 5, visibility_sm=0.3, in_cloud=True, sky=(Layer("VV", 100),), temperature_c=-2, dewpoint_c=-2),
               region=ICAO).text
    assert "Visibility 500 metres" in low and "RVR runway" in low and "Freezing fog" in low
    assert "Vertical visibility 100 feet" in low and "Low visibility procedures in operation" in low
    assert "Q N H one zero one three" in info.spoken and "transition level seven zero" in info.spoken


def test_a_new_letter_with_each_hourly_observation_even_unchanged():
    board, geo = AtisBoard(seed=1), geometry("KPAE")
    first = board.update("KPAE", geo, weather(340, 8), 63180.0, "Paine Field", t=0.0)  # 17:33, from the 16:53 METAR
    same_hour = board.update("KPAE", geo, weather(340, 8), 63900.0, "Paine Field", t=720.0)  # 17:45: nothing new
    next_hour = board.update("KPAE", geo, weather(340, 8), 64500.0, "Paine Field", t=1320.0)  # 17:55: the 17:53 METAR
    assert same_hour is None and next_hour is not None and next_hour.zulu == "1753"
    assert next_hour.letter == chr(ord(first.letter) + 1) if first.letter != "Z" else "A"


def test_notices_are_read_and_acted_on():
    geo = geometry("KPAE")
    board = AtisBoard(seed=1, notams=True)
    board._notices["KPAE"] = (Notice("glideslope_out", "34L"), Notice("taxiway_closed", "A"), Notice("birds"))
    info = board.update("KPAE", geo, weather(340, 8, visibility_sm=2, sky=(Layer("OVC", 600),)), 63180.0, "Paine Field")
    assert info.approach_for("34L").kind in ("LOC", "RNAV")  # no ILS without its glideslope
    assert info.approach_for("34L").kind != "ILS"
    assert "runway 34l ils glideslope out of service" in info.text.lower() and "taxiway a closed" in info.text.lower()
    assert "bird activity in the vicinity of the airport" in info.text.lower()
    assert info.operations.closed_taxiways == frozenset({"A"})
    from localtc.airports import load_airport

    cyul = AirportGeometry(load_airport(FIXTURES / "airports_real" / "CYUL.json"))
    usual = AtisBoard(seed=1).update("CYUL", cyul, weather(240, 10), 63180.0, "Montreal").runway
    closed = AtisBoard(seed=1, notams=True)
    closed._notices["CYUL"] = (Notice("runway_closed", cyul.end(usual).runway.name),)
    info = closed.update("CYUL", cyul, weather(240, 10), 63180.0, "Montreal")
    assert info.runway != usual and info.closed(usual)  # never a closed runway
    assert f"runway {cyul.end(usual).runway.name} closed".lower() in info.text.lower()


def test_notices_are_the_same_for_the_same_seed():
    from localtc.atc_core.atis.operations import notices_for

    assert notices_for(geometry("KBFI"), 7) == notices_for(geometry("KBFI"), 7)
    seen = {n.kind for seed in range(60) for n in notices_for(geometry("KBFI"), seed)}
    assert {"birds", "ils_out", "glideslope_out", "approach_lights_out"} <= seen  # a range of kinds across sessions


def test_the_loop_is_read_a_little_differently_each_time():
    info = atis(weather(340, 8, visibility_sm=10))
    variants = info.variants
    assert len(set(variants)) > 1
    assert all("altimeter two niner niner two" in v and "three four left" in v for v in variants)


def test_clouds_seen_climbing_out():
    profile = CloudProfile()
    t = 0.0
    for feet in range(0, 9000, 50):  # a climb: clear to 2,500, a broken layer to 4,000, clear above
        t += 1
        profile.add(t, feet, 2500 <= feet < 4000 and feet % 200 != 0)
    sky, clear_below = profile.layers()
    assert sky == (Layer("OVC", 2500),) or sky[0].cover in ("BKN", "OVC") and sky[0].base_ft == 2500
    assert clear_below == 2500


def test_atis_and_atc_give_the_same_approach():
    engine, own = engine_at_kpae()
    engine.handle(msgspec.structs.replace(own, t=own.t + 1))
    info = engine.current_atis("KBFI") or engine.current_atis("KPAE")
    runway = info.runway
    assert engine._approach_for(runway, has_ils=True) == info.approach_for(runway) or info.approach_for(runway).kind == "VISUAL"


def test_the_destinations_atis_is_fetched_fresh_on_the_way_in(monkeypatch):
    """"It should start fetching the real-life ATIS when this prompt comes in": the copilot read out the ATIS fetched
    up to five minutes before. Asked for fresher (near the destination), it's fetched again sooner."""
    from localtc import metar_data

    fetched = []
    from localtc.sim_api import AtisReport

    report = [AtisReport(t=0.0, icao="KLAS", letter="I", text="LAS ATIS INFO I", kind="both", zulu="0156")]
    store = metar_data.AtisStore(fetcher=lambda icao: fetched.append(icao) or report, background=False)
    clock = [1000.0]
    monkeypatch.setattr(metar_data.time, "monotonic", lambda: clock[0])
    store.get("KLAS")
    clock[0] += 90.0
    store.get("KLAS")
    assert fetched == ["KLAS"]  # the usual: held for five minutes
    store.get("KLAS", max_age_s=60.0)
    assert fetched == ["KLAS", "KLAS"]


def test_an_awos_reads_the_weather_alone():
    """An untowered field's AWOS was read like an ATIS: a letter, the runway in use, "advise on initial contact"."""
    board, geo = AtisBoard(seed=1), geometry("KPAE")
    info = board.update("KPAE", geo, weather(340, 8, temperature_c=14, dewpoint_c=9), 63180.0, "Paine Field", t=0.0)
    info.automated = True
    text, said = info.text, info.spoken
    assert text.startswith("Paine Field automated weather observation, 1653 Zulu. Wind 340 at 8"), text
    assert "Altimeter 29.92" in text and "Temperature 14" in text
    for atis_only in ("information", "advise", "runway", "hold short"):
        assert atis_only not in text.lower() and atis_only not in said.lower(), text


def test_awos_only_airports():
    from localtc.atc_core.engine import automated_only
    from localtc.sim_api.airport import Frequency

    geo = geometry("KPAE")
    assert not automated_only(geo)  # Paine has an ATIS
    awos = msgspec.structs.replace(geo.airport, frequencies=tuple(
        Frequency(kind="awos", mhz=135.0, name="AWOS") if f.kind == "atis" else f for f in geo.airport.frequencies))
    assert automated_only(AirportGeometry(awos))


def test_a_metars_9999_is_ten_kilometres_or_more_with_no_mist_made_up():
    """METAR LSGG 02006KT 9999 BKN021 (the source's "6+"): read as "visibility 9 kilometres, mist"."""
    from localtc.atc_core.atis.observation import from_report, metar_weather
    from localtc.metar_data import parse

    row = {"rawOb": "METAR LSGG 041620Z AUTO 02006KT 9999 BKN021 07/03 Q1021 NOSIG", "icaoId": "LSGG", "wdir": 20, "wspd": 6, "visib": "6+",
           "altim": 1021, "temp": 7, "dewp": 3}
    weather = from_report(parse(row), 0.0)
    assert weather.visibility_sm == 10.0 and weather.phenomena == ()
    assert [p.kind for p in metar_weather("METAR EGLL 041620Z 02006KT 4000 -RA BR BKN010 07/05 Q1021 TEMPO SN")] == ["RA", "BR"]
    convective = metar_weather("METAR KXXX 041620Z 18005KT 5SM TS +GR BKN020")
    assert [(p.descriptor, p.kind) for p in convective] == [("", "TS"), ("", "GR")]
    convective = metar_weather("METAR KXXX 041620Z 18005KT 5SM TSRA BKN020")
    assert [(p.descriptor, p.kind) for p in convective] == [("TS", "RA")]


def test_a_metar_group_with_more_than_one_kind_of_weather():
    from localtc.atc_core.atis.broadcast import _phenomenon
    from localtc.atc_core.atis.observation import metar_weather

    def said(codes):
        return [_phenomenon(p) for p in metar_weather(f"METAR KXXX 041620Z 18005KT 2SM {codes} BKN020 22/15 A2992")]

    assert said("+TSRAGR") == ["thunderstorm, heavy rain", "hail"]
    assert said("-FZRAPL BR") == ["light freezing rain", "ice pellets", "mist"]
    assert said("-RASN") == ["light rain", "snow"]
    assert said("TS") == ["thunderstorm"] and said("GS") == ["small hail"] and said("-SHRA") == ["light rain"]


def test_the_real_atis_is_waited_for_only_when_its_being_fetched():
    """Live, the real ATIS on its way: not the sim's in the meantime. Offline or replayed, nothing's coming: the sim's."""
    engine, own = engine_at_kpae()
    assert engine.current_atis("KPAE") is not None
    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7))
    engine.real_weather_coming = True
    for airport in AIRPORTS.values():
        engine.handle(AirportData(t=0.0, airport=airport))
    engine.handle(parked())
    assert engine.current_atis("KPAE") is None
    engine.handle(msgspec.structs.replace(parked(), t=parked().t + 130))
    assert engine.current_atis("KPAE") is not None  # two minutes and nothing real: the sim's after all


def test_an_out_of_date_real_atis_still_gives_its_runways_where_the_wind_allows():
    """ATIS.guru's Zurich ATIS was from the afternoon before: LocalTC's own from the METAR landed and departed 14 (it
    "seemed simulator made"). The airport's way of working its runways is kept, with LocalTC's letter and the METAR."""
    from localtc.airports import load_airport
    from localtc.atc_core.atis.real import RealAtis

    cyul = AirportGeometry(load_airport(FIXTURES / "airports_real" / "CYUL.json"))
    own = AtisBoard(seed=1).update("CYUL", cyul, weather(240, 5), 63180.0, "Montreal", t=0.0)
    assert set(own.operations.departing) == {"24R", "24L"}
    layout = RealAtis(letter="D", zulu="1450", kind="both", landing=("24R",), departing=("24L",))
    kept = AtisBoard(seed=1).update("CYUL", cyul, weather(240, 5), 63180.0, "Montreal", t=0.0, layout=layout)
    assert kept.operations.landing == ("24R",) and kept.operations.departing == ("24L",) and kept.letter != "D"
    turned = AtisBoard(seed=1).update("CYUL", cyul, weather(60, 12), 63180.0, "Montreal", t=0.0, layout=layout)
    assert turned.operations.landing[0].startswith("06")  # the wind has turned: not those runways any more


def test_one_real_atis_for_both_is_each_broadcasts_and_says_just_information(monkeypatch):
    """Los Angeles: LocalTC runs its arrival and departure ATIS on two frequencies, the real one is "LAX ATIS INFO G" for
    both. The arrival broadcast had been LocalTC's own, letter Q, on the runways the other way round, and said
    "arrival information"."""
    from localtc.atc_core.atis.broadcast import compose
    from localtc.sim_api import AtisReport

    monkeypatch.setattr(AtcEngine, "_atis_broadcasts", staticmethod(lambda geo: {"arrival": 128.65, "departure": 135.0}))
    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7))
    for airport in AIRPORTS.values():
        engine.handle(AirportData(t=0.0, airport=airport))
    own = parked()
    hhmm = f"{int(own.zulu_s // 3600):02d}{int(own.zulu_s % 3600 // 60):02d}"
    engine.handle(AtisReport(t=own.t, icao="KPAE", letter="G", kind="both", zulu=hhmm,
                             text=f"PAE ATIS INFO G {hhmm}Z. 34006KT 9SM FEW008 19/16 A2989. ILS RWY 34L APCH IN USE. "
                                  "DEPG RWY 34L. ...ADVS YOU HAVE INFO G."))
    engine.handle(msgspec.structs.replace(own, t=own.t + 1))
    for kind in ("arrival", "departure"):
        info = engine.current_atis("KPAE", kind)
        assert info is not None and info.letter == "G" and info.runway == "34L", (kind, info and info.letter)
        text = compose(info, spoken=False)
        assert "information Golf" in text and "arrival" not in text and "departure information" not in text, text
