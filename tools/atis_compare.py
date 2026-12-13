"""LocalTC's ATIS beside the real one, airport by airport: what's different is shown.

    python tools/atis_compare.py LSZH EGLL EDDF ...      (the airports' scenery from LocalTC's cache on this PC)
    python tools/atis_compare.py --all                   (every airport in the cache ATIS.guru has a recent ATIS for)

For each one: the real ATIS (ATIS.guru) and METAR (aviationweather.gov) are fetched as LocalTC fetches them, given to
the ATC engine as in a flight with ``[atc] atis_source = "real"``, and LocalTC's ATIS made from them. Then the letter,
the runways, the wind, visibility, clouds, temperatures, QNH and transition level LocalTC's says are checked against
what the real one says. ``--text`` prints both in full.

Only public pages, a request each about a second apart (ATIS.guru is somebody's free service).
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from localtc import metar_data  # noqa: E402
from localtc.airports import default_cache_dir, load_airport  # noqa: E402
from localtc.atc_core.atis import real as real_atis  # noqa: E402
from localtc.atc_core.atis.broadcast import compose  # noqa: E402
from localtc.atc_core.engine import AtcEngine, EngineConfig  # noqa: E402
from localtc.sim_api import AirportData, OwnshipState  # noqa: E402

PAUSE_S = 1.2


def cache_dir() -> Path:
    return default_cache_dir()


def own_at(airport, zulu_s: float) -> OwnshipState:
    spot = airport.parking[0] if airport.parking else None
    lat, lon = (spot.lat, spot.lon) if spot else (airport.lat, airport.lon)
    return OwnshipState(t=10.0, lat=lat, lon=lon, alt_msl_ft=airport.elev_ft, alt_indicated_ft=airport.elev_ft,
                        alt_agl_ft=0, altimeter_inhg=29.92, hdg_mag=0, hdg_true=0, ias_kt=0, gs_kt=0, vs_fpm=0,
                        on_ground=True, squawk="2000", xpdr_mode="standby", com1_mhz=121.5, com2_mhz=121.5,
                        parking_brake=True, engine_running=False, zulu_s=zulu_s)


def checks(real: real_atis.RealAtis, info) -> list[str]:
    """What LocalTC's ATIS says differently from the real one."""
    out: list[str] = []
    o, w = real.observed, info.weather
    if info.letter != real.letter:
        out.append(f"letter {info.letter} (real {real.letter})")
    if real.landing and info.operations is not None and info.scope != "departure" \
            and set(info.operations.landing) != set(real.landing):
        out.append(f"landing {'/'.join(info.operations.landing)} (real {'/'.join(real.landing)})")
    if real.departing and info.operations is not None and info.scope != "arrival" \
            and set(info.operations.departing) != set(real.departing):
        out.append(f"departing {'/'.join(info.operations.departing)} (real {'/'.join(real.departing)})")
    if o is None:
        return out + ["the real ATIS's weather wasn't read"]
    if o.wind_kt is not None and abs(w.wind.speed_kt - o.wind_kt) > 1:
        out.append(f"wind {w.wind.speed_kt} kt (real {o.wind_kt})")
    if o.wind_kt and o.wind_dir and not o.wind_true and w.wind.direction_mag \
            and abs((w.wind.direction_mag - o.wind_dir + 540) % 360 - 180) > 10:
        out.append(f"wind from {w.wind.direction_mag} (real {o.wind_dir})")
    if o.visibility_sm is not None and w.visibility_sm is not None and abs(w.visibility_sm - o.visibility_sm) > 0.3:
        out.append(f"visibility {w.visibility_sm:.1f} sm (real {o.visibility_sm:.1f})")
    if o.sky is not None and w.sky is not None and [(l.cover, l.base_ft) for l in w.sky] != [(l.cover, l.base_ft) for l in o.sky]:
        out.append(f"clouds {' '.join(f'{l.cover}{l.base_ft}' for l in w.sky) or 'none'} "
                   f"(real {' '.join(f'{l.cover}{l.base_ft}' for l in o.sky) or 'none'})")
    if o.temperature_c is not None and w.temperature_c != o.temperature_c:
        out.append(f"temperature {w.temperature_c} (real {o.temperature_c})")
    if o.dewpoint_c is not None and w.dewpoint_c != o.dewpoint_c:
        out.append(f"dew point {w.dewpoint_c} (real {o.dewpoint_c})")
    if o.qnh_hpa is not None and w.altimeter_inhg is not None and round(w.altimeter_inhg * 33.8639) != o.qnh_hpa:
        out.append(f"QNH {round(w.altimeter_inhg * 33.8639)} (real {o.qnh_hpa})")
    if o.transition_level is not None:
        said = compose(info, spoken=False)
        if f"Transition level {o.transition_level}" not in said:
            out.append(f"transition level not {o.transition_level}")
    return out


def compare(icao: str, *, text: bool) -> tuple[int, int] | None:
    """(ATIS compared, with something different); None: nothing to compare (no scenery, no recent real ATIS)."""
    path = cache_dir() / f"{icao}.json"
    if not path.exists():
        print(f"{icao}: not in LocalTC's airport cache on this PC")
        return None
    airport = load_airport(path)
    reports = metar_data.fetch_guru_atis(icao)
    time.sleep(PAUSE_S)
    if not reports:
        print(f"{icao}: no recent real ATIS")
        return None
    metar = metar_data.fetch(icao)
    time.sleep(PAUSE_S)
    zulu = time.gmtime()
    own = own_at(airport, zulu.tm_hour * 3600 + zulu.tm_min * 60 + zulu.tm_sec)
    compared = differing = 0
    for report in reports:
        # As a flight there has it: arriving (its destination) for an arrival ATIS, else leaving it
        engine = AtcEngine(EngineConfig(seed=3, atis_source="real"))
        engine.handle(AirportData(t=0.0, airport=airport))
        engine.handle(own)
        if metar is not None:
            engine.handle(metar)
        for each in reports:
            engine.handle(each)
        if report.kind == "arrival":
            engine.state.flight.destination, engine.state.flight.origin = icao, None
        else:
            engine.state.flight.origin = icao
        engine._refresh_atis(own, force=True)
        real = real_atis.parse(report.text, report.kind, source=report.source, zulu=report.zulu)
        info = engine.current_atis(icao, report.kind if report.kind != "both" else None)
        compared += 1
        if real is None or info is None:
            print(f"{icao} {report.kind}: LocalTC made no ATIS from it")
            differing += 1
            continue
        found = checks(real, info)
        differing += bool(found)
        print(f"{icao} {report.kind} {report.letter} {report.zulu}Z: " + ("same" if not found else "; ".join(found)))
        if text or found:
            print(f"   real:    {report.text}")
            print(f"   LocalTC: {compose(info, spoken=False)}")
            if metar is not None:
                print(f"   METAR:   {metar.raw}")
    return compared, differing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("airports", nargs="*")
    parser.add_argument("--all", action="store_true", help="every airport in the cache (slow: two requests each)")
    parser.add_argument("--text", action="store_true", help="both ATIS in full, the same ones too")
    args = parser.parse_args()
    airports = [a.upper() for a in args.airports]
    if args.all:
        airports = sorted(p.stem for p in cache_dir().glob("*.json") if len(p.stem) == 4 and p.stem.isalpha()
                          and not p.stem.startswith(("K", "P")))
    total = differ = 0
    for icao in airports:
        try:
            got = compare(icao, text=args.text)
        except Exception as exc:  # noqa: BLE001 - one airport's failure isn't the rest's
            print(f"{icao}: failed: {exc}")
            continue
        if got is not None:
            total, differ = total + got[0], differ + got[1]
    print(f"\n{total} ATIS compared, {differ} with something different")
    return 1 if differ else 0


if __name__ == "__main__":
    raise SystemExit(main())
