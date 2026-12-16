"""Phoenix to Heathrow in the A350: the marks of that flight."""

import math
from dataclasses import replace
from pathlib import Path

import msgspec
import pytest

from localtc.airports import load_airport
from localtc.atc_core.airport.geometry import AirportGeometry
from localtc.atc_core.airport.taxi_route import TaxiGraph
from localtc.atc_core.chatter import TRAFFIC_EVERY, Chatter, Other, Scene
from localtc.atc_core.phraseology import TemplateLibrary
from localtc.atc_core.readback import extract
from localtc.atc_core.readback.normalize import normalize
from localtc.atc_core.readback.written import with_taxiways
from localtc.atc_core.values import Callsign, Phrase
from localtc.sim_api import AtisReport, TrafficSnapshot, TrafficTarget
from localtc.traffic.ground import taxi_in_path
from localtc.traffic.manager import Local, Plane, TrafficManager
from test_engine import parked_engine, say, transmissions
from test_traffic import NOW, assign, flight, manager, own

KJFK = load_airport(Path(__file__).parent / "fixtures" / "airports_real" / "KJFK.json")


# --- LocalTC's arrivals ---------------------------------------------------------------------------------------------


def test_an_arrival_leaves_the_runway_once():
    """Heathrow's A9W has two arms onto 27R: off by one, round, and back on by the other, in front of the user on short
    final ("there wasn't a single soul on the runway"). Kennedy's 04L did the same."""
    geo = AirportGeometry(KJFK)
    graph = TaxiGraph(geo, wingspan_m=36.0, runway_penalty=60.0)
    gates = [p.index for p in KJFK.parking if p.kind.startswith("gate")][::17]
    checked = 0
    for end in geo.ends:
        u = math.sin(math.radians(end.heading_true)), math.cos(math.radians(end.heading_true))
        for along in (500, 1400):
            lat, lon = geo.frame.to_latlon(end.threshold[0] + u[0] * along, end.threshold[1] + u[1] * along)
            for spot in gates:
                if (got := taxi_in_path(geo, graph, lat, lon, end.heading_true, spot)) is not None:
                    checked += 1
                    assert not any(end.runway.contains(geo.xy(*p)) for p in got[0][2:]), (end.ident, along, spot)
    assert checked > 10


class _Atc:
    """Runway 09 in use, and whether its ATIS has come in."""

    def __init__(self, known: bool = True) -> None:
        from localtc.traffic.manager import AtcLink

        self.known, self.runway = known, "09"
        self.link = AtcLink(runway_for=lambda icao, **kw: self.runway if self.known else None,
                            runway_in_use=lambda icao: self.runway, runways_known=lambda icao: self.known)


def _arrival(m: TrafficManager, cs: str, nm: float, *, path=(), mode: str = "approach", type_: str = "A320") -> Plane:
    f = replace(flight(hex_=cs.lower(), callsign=cs, lat=0.0, lon=-(1500 + nm * 1852) / 111_320, alt=nm * 318, track=90.0,
                       gs=160), type=type_)
    plane = Plane(f"live:{f.hex}", len(m.planes) + 1, "T", "", callsign=cs, flight=f, mode=mode, object_id=len(m.planes) + 900)
    plane.local = Local(f.lat, f.lon, f.alt_ft, 90.0, 160.0, 0.0, False, target_kt=140.0, runway=("KTST", "09"), owned=True,
                        path=list(path))
    m.planes[plane.key] = plane
    return plane


def test_two_are_never_turned_onto_the_final_together():
    """Two Virgins a quarter of a mile apart all the way down Heathrow's final, each looking only at the ones on it."""
    m = manager(_Atc().link)
    m.on_own(own(lat=0.5, lon=0.5))
    icao = next(iter(m.airports))
    geo = m._geo(icao)
    end = geo.end("09")
    if end is None:
        pytest.skip("the test airport has no 09")
    lead, behind = _arrival(m, "VIR301", 9.0), _arrival(m, "VIR355", 9.5)
    for p in (lead, behind):
        p.local.runway = (icao, "09")
    short, who, _ = m._short_of(behind, behind.local, geo, end, m._togo_nm(geo, end, behind.local))
    assert who == "VIR301" and short > 2.5
    assert m._short_of(lead, lead.local, geo, end, m._togo_nm(geo, end, lead.local))[0] <= 0.0
    lead.flight = replace(lead.flight, type="B789")
    assert m._short_of(behind, behind.local, geo, end, m._togo_nm(geo, end, behind.local))[0] == pytest.approx(short + 1.0)
    assert m._stretch(behind, behind.local, geo, end, "VIR301 ahead") is False or behind.local.path
    assert m._on_top_of(replace_mode(behind), geo, end, m._togo_nm(geo, end, behind.local)) == ""  # (the leader isn't landing yet)
    lead.mode = "landing"
    assert m._on_top_of(behind, geo, end, m._togo_nm(geo, end, behind.local)) == "VIR301"


def replace_mode(plane: Plane) -> Plane:
    plane.mode = "landing"
    return plane


def test_nobody_is_given_a_runway_before_the_atis_is_in():
    """An American was sent to Phoenix's 08 from the wind; its ATIS, twenty seconds later, departed 25R."""
    atc = _Atc(known=False)
    m = manager(atc.link)
    m.on_own(own())
    icao = next(iter(m.airports))
    plane = _arrival(m, "AAL1280", 12.0)
    assert m._atc_landing(plane, m._geo(icao), plane.local.lat, plane.local.lon, NOW) is None
    atc.known = True
    assert m._atc_landing(plane, m._geo(icao), plane.local.lat, plane.local.lon, NOW) == "09"


# --- the ATIS turning round while the pilot's on the way ---------------------------------------------------------------


def _atis(letter: str, runway: str, zulu: str) -> AtisReport:
    return AtisReport(t=0.0, icao="KPAE", letter=letter, kind="both", zulu=zulu,
                      text=f"PAE ATIS INFO {letter} {zulu}Z. 34005KT 10SM CLR 12/06 A2989. LANDING RWY {runway}. DEPG RWY {runway}. "
                           f"ADVS YOU HAVE INFO {letter}.")


def test_the_runways_dont_turn_round_on_a_pilot_already_taxiing():
    """Phoenix's ATIS went from 25R to 7L as the pilot taxied to 25R: the arrivals were then landing straight at them."""
    engine, own_ = parked_engine(com1=121.8, atis_source="real", squawk_per_flight=False)
    own_ = msgspec.structs.replace(own_, zulu_s=6 * 3600.0, t=1.0)
    engine.handle(own_)
    engine.handle(_atis("P", "34L", "0551"))
    engine._refresh_atis(own_, force=True)
    assert engine.current_atis("KPAE").letter == "P"
    engine.state.clearances["taxi"] = object()
    engine.state.assignments.departure_runway = "34L"
    engine.state.aircraft = own_
    engine.handle(_atis("Q", "16R", "0555"))
    engine._refresh_atis(own_, force=True)
    assert engine.current_atis("KPAE").letter == "P"
    assert engine.runway_for("KPAE", landing=True, key="SWA1") == "34L"
    del engine.state.clearances["taxi"]  # (gone: the new one taken up)
    engine._refresh_atis(own_, force=True)
    assert engine.current_atis("KPAE").letter == "Q"


# --- the other flights on the radio ----------------------------------------------------------------------------------


def _climber(**kw) -> Other:
    return Other(9, Callsign.named("JBU1190"), "climbing", 31000, trip_nm=1800.0, new=False, **kw)


def test_a_climb_is_given_once_not_every_five_minutes():
    """JetBlue 1190 was told "climb and maintain FL330" eight times in an hour."""
    chat = Chatter(TemplateLibrary.load(), 3)
    scene = Scene("center", "Denver Center", others=[_climber()])
    first = chat.exchange(scene)
    assert "climb" in first[0].text and "maintain" in first[0].text
    assert not [o for _ in range(30) for o in chat._options(scene, _climber()) if o[1] == "common.climb"]


def test_traffic_isnt_called_one_after_another():
    """Five in a row out of Phoenix: "overdoing it, too much traffic alerts for the injected aircraft"."""
    chat = Chatter(TemplateLibrary.load(), 3)
    words = Phrase("2 o'clock, 4 miles", "two o'clock, four miles")
    others = [Other(k, Callsign.named(f"SWA{k}"), "level", 9000, from_nm=200.0, traffic=words) for k in range(20, 40)]
    scene = Scene("departure", "Phoenix Departure", others=others, handoff=("Albuquerque Center", 125.1))
    said = [lines[0].text for _ in range(2 * TRAFFIC_EVERY) if (lines := chat.exchange(scene))]
    assert 1 <= sum("traffic" in s for s in said) <= 2


def test_only_one_coming_close_is_called_as_traffic():
    engine, own_ = parked_engine()

    def at(oid, lat, lon, hdg):
        return TrafficTarget(object_id=oid, atc_id=f"SWA{oid}", airline="Southwest", flight_number=str(oid), atc_model="B738",
                             lat=lat, lon=lon, alt_ft=9000.0, hdg_true=hdg, gs_kt=300.0, on_ground=False)
    east, west, away = at(1, 47.0, -122.0, 90.0), at(2, 47.0, -121.93, 270.0), at(3, 47.0, -122.06, 270.0)
    engine.handle(TrafficSnapshot(t=1.0, targets=(east, west)))
    assert engine._traffic_for(east, own_) is not None  # nose to nose
    engine.handle(TrafficSnapshot(t=2.0, targets=(east, away)))
    assert engine._traffic_for(east, own_) is None  # back to back


def test_go_around_is_said_once():
    for letter in ("tower.go_around_traffic", "tower.go_around_traffic_contact"):
        for text in TemplateLibrary.load().get(letter).text:
            assert "say again" not in text.lower()


# --- the pilot's words -------------------------------------------------------------------------------------------------


def test_a_frequency_in_pieces_is_read_back():
    for said in ("121, 705, Speedbird 288.", "One to one the small 705. Speedbird 288."):
        assert extract.frequencies(normalize(said), 121.705) == [121.705], said
    assert extract.frequencies(normalize("121, 750, Speedbird 288."), 121.705) == []
    assert extract.frequencies(normalize("squawk 1217 05"), 121.705) == []


def test_a9w_is_one_taxiway():
    said = "Taxi to gate 335 via A9, W, H. B, F, G. Speedbird 288."
    assert with_taxiways(said, ("A9W", "H", "B", "F", "G")) == "Taxi to gate 335 via A9W, H, B, F, G. Speedbird 288."
    assert with_taxiways("via A9 Whiskey", ("A9W",)) == "via A9W"
    assert with_taxiways("via A9, W", ("A9", "W")) == "via A9, W"


def test_the_letter_goes_with_the_clearance_and_isnt_asked_for_again_at_the_taxi():
    engine, own_ = parked_engine(destination="KBFI")
    letter = engine.current_atis("KPAE").letter if engine.current_atis("KPAE") else None
    if letter is None:
        engine._atis_now("KPAE", engine.geometry("KPAE"), own_)
        letter = engine.current_atis("KPAE").letter
    say(engine, own_, 5, f"Paine Clearance, 172LT, IFR to Boeing Field, with information {letter}, ready to copy")
    assert engine.state.assignments.atis == letter
    assert engine._atis_note("KPAE", engine.state.assignments.atis) is None


# --- the cabin ----------------------------------------------------------------------------------------------------------


def test_the_cabin_doesnt_hand_a_request_back():
    """ "Can we get deboarding started?" "Deboarding's all yours, Captain, just let me know when you're ready.\""""
    from localtc.crew.cabin import HANDED_BACK

    assert HANDED_BACK.search("De-boarding’s all yours, Captain—just let me know when you’re ready to open up.")
    assert not HANDED_BACK.search("Okay, opening up and getting them off.")
