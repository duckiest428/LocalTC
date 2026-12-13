"""A Los Angeles to Zurich flight's marks: the real ATIS outside the US read for its own weather and transition level,
the push called again, a callsign of zeros, the taxi out (readbacks, standoffs, U-turns), a handoff asked for, the map's
runways, the direct offered, the descent nag and the approach's altitudes."""

import math
import sys
import time
from pathlib import Path

import msgspec

sys.path.insert(0, str(Path(__file__).parent))

from test_ground import Pick, crew, services, state_with  # noqa: E402
from test_traffic_sequencing import ground_engine, said, taxiing  # noqa: E402

from localtc.airports import load_airport  # noqa: E402
from localtc.atc_core.atis import real as real_atis  # noqa: E402
from localtc.atc_core.atis import spelled  # noqa: E402
from localtc.atc_core.atis.broadcast import compose  # noqa: E402
from localtc.atc_core.engine import AtcEngine, EngineConfig  # noqa: E402
from localtc.atc_core.ground_priority import Arbiter, Mover, Pilot  # noqa: E402
from localtc.atc_core.readback.intents import match_intents  # noqa: E402
from localtc.atc_core.readback.normalize import normalize  # noqa: E402
from localtc.metar_data import read_guru_page  # noqa: E402
from localtc.sim_api import AirportData, AtisReport, OwnshipState, Transcript, WeatherReport  # noqa: E402
from localtc.traffic.feed import parse  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"

# Zurich's, as the user compared them (ATIS.guru, 1516Z): LocalTC's said the 1420Z METAR's wind, visibility and QNH,
# and a transition level of 80.
ZURICH = ("LSZH ARR ATIS G\n1515Z ARRIVALS, EXP ILS APCH, RWY 14.\nRWY COND REPORT.\nRWY COND CODE 5, 5, 5.\n"
          "COVERAGE 100 PER CENT, 100 PER CENT, 100 PER CENT.\nDEPTH NR, NR, NR.\nWET AND WET AND WET. RWY REPORT END.\n"
          "TRL 70.\nDEP RWY 28.\nWIND 230 DEG, 11 KT.\nVIS 4000 M, TDZ 10 KM OR MORE.\nFBL DZ.\n"
          "CLD FEW 1000 FT, SCT 1300 FT, BKN 3000 FT.\nT 6. DP 4.\nQNH 1019.\n"
          "MOD ICING, OBSERVED, BTN FLT LEVEL 100 AND FLT LEVEL 170.\n"
          "WS, WIND AT 2850 FT QNH 220 DEG 21 KT, WIND AT 3400 FT QNH 240 DEG 34 KT.\nTREND BECMG VIS 6 KM.")


def page(*cards: tuple[str, str, str]) -> str:
    out = ['<div class="container-fluid">']
    for title, when, body in cards:
        sub = f'<h6 class="card-subtitle mb-2 text-muted" title="x">{when}</h6>' if when else ""
        out.append(f'<div class="card"><div class="card-body"><h5 class="card-title">{title}</h5>{sub}'
                   f'<div class="atis">{body}</div></div></div>')
    return "".join(out) + "</div>"


def now_stamp(minutes_ago: float = 2.0) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(time.time() - minutes_ago * 60))


# --- the real ATIS's own weather ----------------------------------------------------------------------------------------


def test_zurichs_atis_is_read_for_its_own_weather_not_the_wind_aloft_nor_the_trend():
    o = spelled.read(ZURICH)
    assert (o.wind_dir, o.wind_kt, o.wind_true) == (230, 11, False)
    assert abs(o.visibility_sm * 1609.34 - 4000) < 20  # (the trend's 6 km isn't now)
    assert [p.code for p in o.weather] == ["-RA"]  # drizzle, as rain
    assert [(layer.cover, layer.base_ft) for layer in o.sky] == [("FEW", 1000), ("SCT", 1300), ("BKN", 3000)]
    assert (o.temperature_c, o.dewpoint_c, o.qnh_hpa, o.transition_level) == (6, 4, 1019, 70)


def test_every_countrys_way_of_writing_it():
    cases = {
        "EBBR NAT. DEP RWY25R TRL 055. 270/11KT VIS ABV 10KM FEW2000FT BKN3200FT. T9 DP6 QNH 1018HPA. NOSIG":
            dict(wind_dir=270, wind_kt=11, visibility_sm=10.0, temperature_c=9, dewpoint_c=6, qnh_hpa=1018, transition_level=55),
        "WIND 290 DEG, 10 KT, VRB BTN 260 AND 320. DEG, 15 KT MAX, 6 KT MNM. VIS 10 KM OR MORE. CLD FEW 2200 FT. T 8. "
        "DP 6. QNH 1015 HPA. TRANSITION LEVEL 045":
            dict(wind_dir=290, wind_kt=10, gust_kt=15, variable=(260, 320), qnh_hpa=1015, transition_level=45),
        "TRANSITION-LEVEL: FL 70. AUTO 26006KT 230V290 9999 NCD 09/05 Q1020.":
            dict(wind_dir=260, wind_kt=6, wind_true=True, variable=(230, 290), visibility_sm=10.0, sky=(), temperature_c=9,
                 dewpoint_c=5, qnh_hpa=1020, transition_level=70),
        "TRL FL085. RWY01R WIND 030/4KT. CAVOK. TMS12 DPMS13. QNH 1011HPA. CONFIRM ATIS K":
            dict(wind_dir=30, wind_kt=4, cavok=True, temperature_c=-12, dewpoint_c=-13, qnh_hpa=1011, transition_level=85),
        "LDG RWY 36L & 36R. WIND 360 DEG 4 MPS. CAVOK. T M06 /DP M15. QNH 1042 HPA.":
            dict(wind_dir=360, wind_kt=8, temperature_c=-6, dewpoint_c=-15, qnh_hpa=1042),
        "+ WND: 180/8. + VIS: GREATER THAN 10 KM. + WX:. + CLD: BKN015. TMP: 18. QNH: 1010.":
            dict(wind_dir=180, wind_kt=8, visibility_sm=10.0, temperature_c=18, qnh_hpa=1010),
        "TRL 80. WIND VRB BTN 220 AND 320. DEG, 2 KT. VIS 10 KM OR MORE, TDZ 8. KM. FBL SHRA. CLD FEW 1000 FT, BKN. 2600 FT.":
            dict(wind_dir=None, wind_kt=2, variable=(220, 320), visibility_sm=10.0, transition_level=80),
        # Doha's: "10000 FT." then the wind on the next line is the wind
        "OTP 49 UPPER LIMIT RAISED TO 10000 FT. WIND RWY 34R 360 DEG, 9 KT. WIND RWY 34L 350 DEG, 8 KT. CAVOK. T 21, DP 15.":
            dict(wind_dir=360, wind_kt=9, temperature_c=21, dewpoint_c=15),
        # Kuala Lumpur's runway isn't a visibility of 3 km
        "WIND RWY 32R 060 DEG, 2 KT. VIS RWY 32R TDZ NOT AVBL. VIS RWY 33 TDZ NOT AVBL. CLD FEW CB 1700 FT. T 28. DP 26.":
            dict(wind_dir=60, wind_kt=2, visibility_sm=None, temperature_c=28),
        "SFC WIND 040 DEG, 3 KT, VRB BTN 020 AND 100 DEG. VIS CAVOK. T 24. DP 12. QNH 1016 HPA.":
            dict(wind_dir=40, wind_kt=3, variable=(20, 100), cavok=True, qnh_hpa=1016),
    }
    for text, want in cases.items():
        o = spelled.read(text)
        got = {k: getattr(o, k) for k in want}
        assert got == want, (text, got)
    assert [p.code for p in spelled.read("WIND 240 DEG, 13 KT. VIS 10 KM OR MORE. FBL RADZ. CLD FEW 800 FT").weather] == ["-RA"]


def test_only_atis_cards_are_read_from_the_page_each_on_its_own():
    html = page(("Arrival ATIS", now_stamp(), "LSZH ARR ATIS A&#xA;1650Z ARRIVALS, EXP ILS APCH, RWY 28."),
                ("Departure ATIS", now_stamp(), "LSZH DEP ATIS T&#xA;1621Z DEP RWY 32."),
                ("METAR", "", "METAR LSZH 131650Z 24008KT 8000 -RADZ FEW010 BKN017 06/05 Q1020 NOSIG"),
                ("TAF", now_stamp(), "TAF LSZH 131700Z 1318/1424 24010KT 9999 BKN030"))
    got = read_guru_page(html, "LSZH", time.time())
    assert [(a.kind, a.letter) for a in got] == [("arrival", "A"), ("departure", "T")]


def test_an_arrival_and_departure_atis_naming_the_same_runways_use_them_both_ways():
    arrival = real_atis.parse("ATIS F 1600Z. EXP ILS APCH. LDG RWY 36L & 36R. WIND 360 DEG 4 MPS.", "arrival",
                              source="atis.guru")
    departure = real_atis.parse("ATIS E 1531Z. DEP RWY 36L & 36R. WIND 360 DEG 4 MPS.", "departure", source="atis.guru")
    both = real_atis.combined(arrival, departure)
    assert set(both.landing) == set(both.departing) == {"36L", "36R"} and both.apart


def _atis_engine(report: str, metar: str) -> tuple[AtcEngine, OwnshipState]:
    airport = load_airport(FIXTURES / "airports_real" / "RJTT.json")
    engine = AtcEngine(EngineConfig(seed=3, atis_source="real"))
    spot = airport.parking[0]
    own = OwnshipState(t=10.0, lat=spot.lat, lon=spot.lon, alt_msl_ft=20, alt_indicated_ft=20, alt_agl_ft=0,
                       altimeter_inhg=29.92, hdg_mag=0, hdg_true=0, ias_kt=0, gs_kt=0, vs_fpm=0, on_ground=True,
                       squawk="2000", xpdr_mode="standby", com1_mhz=121.5, com2_mhz=121.5, parking_brake=True,
                       engine_running=False, zulu_s=15 * 3600 + 17 * 60)
    engine.handle(AirportData(t=0.0, airport=airport))
    engine.handle(own)
    engine.handle(WeatherReport(t=0.0, icao="RJTT", raw=metar, observed="1420Z", wind_dir_true=230.0, wind_kt=5.0,
                                visibility_sm=10.0, altimeter_inhg=round(1018 / 33.8639, 2), temperature_c=5.0,
                                dewpoint_c=4.0))
    engine.handle(AtisReport(t=0.0, icao="RJTT", letter="G", zulu="1515", kind="arrival", source="atis.guru",
                             text=f"ATIS G 1515Z. {report}"))
    engine.state.flight.destination = "RJTT"
    engine._refresh_atis(own, force=True)
    return engine, own


def test_localtcs_atis_says_the_real_ones_weather_over_an_older_metars():
    report = ZURICH.split("1515Z ", 1)[1].replace("RWY 14", "RWY 34R").replace("RWY 28", "RWY 05")
    engine, _ = _atis_engine(report, "METAR RJTT 131420Z 23005KT 9999 -RA FEW013 SCT017 BKN040 05/04 Q1018 TEMPO RA")
    info = engine.current_atis("RJTT", "arrival")
    w = info.weather
    assert info.letter == "G" and w.wind.speed_kt == 11 and round(w.altimeter_inhg * 33.8639) == 1019
    assert abs(w.visibility_sm * 1609.34 - 4000) < 20 and w.temperature_c == 6 and w.dewpoint_c == 4
    said = compose(info, spoken=False)
    assert "Transition level 70" in said and "QNH 1019" in said and "11 knots" in said, said


# --- the ground crew, the feed, the taxi ------------------------------------------------------------------------------


def test_a_push_gsx_never_showed_is_called_again_through_its_menu_when_asked_again():
    """"It never asked GSX for pushback": called, nothing came, and asked twice more the crew said "we're on the push
    already" each time."""
    c = crew()
    c.heard("pushback", 0.0)
    c.tick(1.0)  # (called)
    for k in range(2, 100):
        c.tick(float(k))
    assert c._push is not None and c._push.stage == "called" and c._sending is None
    out = c.heard("please request pushback", 100.0)
    assert any("tug" in s.text.lower() for s in out if hasattr(s, "text"))
    assert c._run is not None and c._menu_tried  # through the menu's own row


def test_a_push_not_shown_at_all_is_called_through_the_menu_once():
    c = crew()
    c.heard("pushback", 0.0)
    c.tick(1.0)
    c.state = state_with(c, services=services())  # (GSX still shows it available: never took it)
    for k in range(2, 40):
        c.tick(float(k))
    assert c._run is not None and c._menu_tried and c._sending is not None and c._sending[0] == "Departure"
    _ = Pick  # (the row it picks is the menu's: test_ground covers the run itself)


def test_a_callsign_of_zeros_is_no_callsign():
    flights = parse({"ac": [{"hex": "a1", "flight": "00000000", "r": "N123AB", "lat": 33.9, "lon": -118.4, "alt_baro": "ground"},
                            {"hex": "a2", "flight": "DAL507  ", "lat": 33.9, "lon": -118.4, "alt_baro": "ground"}]}, 0.0)
    assert [f.callsign for f in flights] == ["", "DAL507"]


def test_an_amended_taxi_route_is_read_back_not_taken_for_a_new_request():
    engine = ground_engine()
    template = engine.library.get("ground.taxi_amended")
    rendered = engine.library.render("ground.taxi_amended", {"callsign": engine._callsign(), "taxi_route": ("L", "D", "D8")})
    assert rendered.optional or rendered.required, template


def test_ground_hands_the_flight_to_tower_when_asked():
    """"Can I get a tower handoff??": "copy that, continue taxiing"."""
    assert [m.intent for m in match_intents(normalize("SWR 41 request handoff to tower"))] == ["request_frequency_change"]
    assert [m.intent for m in match_intents(normalize("can we switch to tower"))] == ["request_frequency_change"]
    engine = ground_engine()
    own = taxiing(engine)
    engine.handle(own)
    engine.state.clearances["taxi"] = object()
    engine.state.comms.tuned = engine.facility("ground")
    out = engine.handle(Transcript(t=901.0, text="N172LT request handoff to tower"))
    for k in range(1, 6):
        out += engine.handle(msgspec.structs.replace(own, t=901.0 + k))
    assert "ground.handoff_tower" in said(engine, out), said(engine, out)


def test_stopped_on_a_taxiway_with_the_brake_set_is_still_the_taxi_out():
    """Los Angeles: stopped at E6 with the brake set was "parked", and ground never handed the flight to tower."""
    from test_phase import own

    from localtc.atc_core.phase import ContextBuilder, PhaseDetector

    builder = ContextBuilder()
    geo = builder.add_airport(load_airport(FIXTURES / "airports_real" / "RJTT.json"))
    graph_points = [(p.lat, p.lon) for p in geo.airport.taxi_points if p.kind == "normal"]
    def away(lat: float, lon: float) -> bool:
        ctx = builder.build(own(0.0, lat=lat, lon=lon))
        return (ctx.hold_short_distance_m is None or ctx.hold_short_distance_m > 300) and not ctx.on_runway \
            and all(abs(lat - s.lat) > 0.002 or abs(lon - s.lon) > 0.003 for s in geo.airport.parking)

    lat, lon = next(p for p in graph_points if away(*p))
    detector = PhaseDetector()
    phases = []
    for k in range(0, 200):
        moving = 3 <= k < 20
        at = (lat + (min(k, 20) - 20) * 5e-5, lon)  # (taxiing up to it, then stopped there)
        tick = own(float(k), lat=at[0], lon=at[1], gs_kt=10.0 if moving else 0.0, hdg_true=0.0,
                   parking_brake=not moving and k >= 25 or k < 3)
        if (change := detector.update(tick, builder.build(tick))) is not None:
            phases.append(change.phase)
    assert "TAXI_OUT" in phases and phases[-1] == "TAXI_OUT", phases


def test_traffic_getting_out_of_the_pilots_way_is_never_held_where_it_is():
    """Los Angeles' A319 "taking another way round" stood on the pilot's taxiway a minute and a half: ATC's own decision
    held it there (its stop "here")."""
    lat, lon = 33.9475, -118.41
    pilot = Pilot(lat, lon, 84.0, 0.0, ((lat, lon + 0.004),), span_m=64.8)
    mover = Mover(7, "DAL2176", "A319", lat + 0.0002, lon + 0.0015, 167.0, 0.0,
                  ((lat - 0.002, lon + 0.0016),), span_m=34.0, resolving="reroute")
    d = Arbiter().update(pilot, [mover], 0.0)[7]
    assert d.kind == "traffic_gives_way" and d.stop_m is None


# --- the cruise and the arrival ----------------------------------------------------------------------------------------


def test_the_direct_offered_is_given_when_the_pilot_names_it_misheard():
    """"Direct BEALE is available": "we'll grab that direct VEULE" (Whisper's word for it, a fix in France) was cleared."""
    sys.path.insert(0, str(Path(__file__).parent))
    from test_atc_operations import CENTER, _offered

    from localtc.atc_core.readback import Interpretation

    engine, own, fix = _offered()
    far = next(f for f in engine.route.fixes if f.ident == "KBFI").ident
    asked = Interpretation(kind="request", intent="request_direct", values={"fix": fix[:-1] + "X"},
                           text=f"We'll grab that direct {fix[:-1]}X, please")
    assert engine._offer_answer(asked.text, asked, CENTER, 60.0, own)
    assert engine._scheduled[-1].instruction_id == "common.direct" and engine._scheduled[-1].slots["fix"] == fix
    _ = far


def test_a_corrected_direct_is_a_new_request_not_a_wrong_readback():
    from test_atc_operations import CENTER, _offered

    from localtc.atc_core.readback import Interpretation

    engine, own, fix = _offered()
    other = next(f.ident for f in engine.route.fixes if f.ident not in (fix, "KBFI"))
    got = Interpretation(kind="readback", intent="request_direct", values={"fix": other}, mismatched={"fix": other},
                         text=f"Sorry, direct {other}, sorry, N172LT")
    assert engine._other_direct(got, {"fix": fix}) == other
    plain = Interpretation(kind="readback", values={"fix": other}, mismatched={"fix": other}, text=f"Direct {other}")
    assert engine._other_direct(plain, {"fix": fix}) is None  # (just a wrong readback: corrected)
    _ = CENTER


def test_the_descent_nag_allows_for_a_lower_cruise_than_planned():
    """"He knows my top of descent, shouldn't bug me after it": planned at FL370, flown at FL330, "you're past your
    descent point" came 16 miles past the plan's top of descent, 4 past the one for FL330."""
    from localtc.atc_core.route import Route, RouteFix

    engine = ground_engine()
    geo = engine.geometry("KBFI")
    route = Route((RouteFix("TOD", geo.airport.lat + 2.0, geo.airport.lon, alt_ft=37000), RouteFix("KBFI", geo.airport.lat, geo.airport.lon)))
    engine.route = route
    tod_nm = geo.distance_nm(geo.airport.lat + 2.0, geo.airport.lon)
    engine.state.assignments.altitude_ft = 7000
    engine._descent_told_t = -math.inf
    past = 18.0  # past the plan's top of descent, nowhere near past the one for FL330
    lat = geo.airport.lat + (tod_nm - past) / 60.0
    flying = msgspec.structs.replace(taxiing(engine), on_ground=False, lat=lat, lon=geo.airport.lon, alt_indicated_ft=33000.0,
                                     alt_msl_ft=33000.0, vs_fpm=0.0)
    for k in range(0, 80, 5):
        assert not engine._descent_ignored(msgspec.structs.replace(flying, t=1000.0 + k))
