"""Airports' real weather reports (METARs, from aviationweather.gov) and real ATIS (the FAA's digital ATIS, from
atis.info, for US airports; elsewhere the airport's own D-ATIS as ATIS.guru publishes it, which aircraft asked for by
datalink: about 560 airports in 68 countries), all free, for ATC (``[atc] atis_source``).

MSFS gives add-ons only the weather where the aircraft is, so the destination's weather was unknown until the
aircraft got there: "the weather at the destination?" got "information not available", and its runway was chosen from
the wind at FL300. With the sim's live weather, the real METAR is what the sim is flying in; ATC uses it for an
airport until the aircraft samples the sim's own weather there.

``MetarStore.get(icao)`` answers at once from memory; a report not fetched yet, or older than ``REFRESH_S``, is fetched
on a background thread, and ``get`` returns what it has meanwhile (or None). LOCALTC_METAR="" turns it off (the tests).
"""

import calendar
import html
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from localtc.sim_api import AtisReport, PilotReport, PilotReports, WeatherReport

log = logging.getLogger(__name__)

URL = "https://aviationweather.gov/api/data/metar"
ATIS_URL = "https://atis.info/api/{icao}"  # US airports' digital ATIS; "No results found" (a 404) elsewhere
GURU_URL = "https://atis.guru/atis/{icao}"
# (Each card on its own: from a "METAR" card's title on to the next card's time and text was an ATIS "for both", the
# arrival one's letter given to Zurich's departures.)
GURU_CARD = re.compile(r'card-title[^>]*>\s*([^<]*?)\s*</h5>(?:(?!card-title).)*?card-subtitle[^>]*>([^<]*)</h6>\s*'
                       r'<div class="atis">(.*?)</div>', re.S)
GURU_MAX_AGE_MIN = 90  # (as ATC's own limit on a real ATIS, atc_core.engine)
FAA_PREFIXES = ("K", "P", "TJ", "TI")  # the airports atis.info has: the US's (Hawaii, Alaska, Guam, Puerto Rico ...)
METAR_MAX_AGE_H = 3.0  # an airport's latest METAR older than this is none (the sim's weather is used)
REFRESH_S = 600.0  # a new METAR comes half-hourly or hourly (and specials between): looked for every ten minutes (every
# half hour, Zurich's ATIS read out the 1420Z METAR at 1517Z, the 1450Z one out since 1455Z)
ATIS_REFRESH_S = 150.0  # a real ATIS looked for this often (a new letter comes half-hourly, specials between: Zurich's had
# gone two letters on by the time LocalTC's was looked at again)
RETRY_S = 600.0  # a failed fetch (offline, the service busy) is tried again after this long
TIMEOUT_S = 20.0
HPA_PER_INHG = 33.8639


def fetch(icao: str, *, timeout_s: float = TIMEOUT_S) -> WeatherReport | None:
    query = urllib.parse.urlencode({"ids": icao.upper(), "format": "json"})
    request = urllib.request.Request(f"{URL}?{query}", headers={"User-Agent": "LocalTC"})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        body = response.read()
    rows = json.loads(body) if body.strip() else []
    if not rows:
        return None
    if too_old(rows[0], time.time()):
        log.info("METAR for %s is too old to use: %s", icao.upper(), rows[0].get("rawOb"))
        return None
    return parse(rows[0])


def too_old(row: dict, now_s: float) -> bool:
    """Published more than METAR_MAX_AGE_H ago: Tabriz's latest was nine days old ("141530Z" on the 23rd), its calm wind
    taken for the day's."""
    observed = row.get("obsTime")
    return isinstance(observed, (int, float)) and now_s - float(observed) > METAR_MAX_AGE_H * 3600.0


def parse(row: dict) -> WeatherReport:
    """One aviationweather.gov METAR row (``format=json``) as a ``WeatherReport`` (its ``t`` set when published)."""
    raw = str(row.get("rawOb") or "")
    wdir = row.get("wdir")
    speed = float(row.get("wspd") or 0.0)
    direction = float(wdir) if isinstance(wdir, (int, float)) and speed > 0 else None  # "VRB", or calm
    visib = row.get("visib")
    visibility = None
    if isinstance(visib, (int, float)):
        visibility = float(visib)
    elif isinstance(visib, str) and (m := re.match(r"(\d+(?:\.\d+)?)", visib)):
        # "6+" (its word for a METAR's 9999) is 10 km or more, not 6 miles: Geneva's clear day was read as "9 kilometres, mist".
        visibility = max(float(m.group(1)), 10.0) if visib.strip().endswith("+") else float(m.group(1))
    altim = row.get("altim")
    altimeter = round(float(altim) / HPA_PER_INHG, 2) if isinstance(altim, (int, float)) and altim > 800 else None
    observed = re.search(r"\b\d{2}(\d{4})Z\b", raw)
    return WeatherReport(
        t=0.0, icao=str(row.get("icaoId") or "").upper(), raw=raw, observed=f"{observed.group(1)}Z" if observed else "",
        wind_dir_true=direction, wind_kt=speed, gust_kt=float(row["wgst"]) if row.get("wgst") else None,
        visibility_sm=visibility, altimeter_inhg=altimeter,
        temperature_c=float(row["temp"]) if row.get("temp") is not None else None,
        dewpoint_c=float(row["dewp"]) if row.get("dewp") is not None else None,
    )


def fetch_atis(icao: str, *, timeout_s: float = TIMEOUT_S) -> list[AtisReport] | None:
    """The airport's real ATIS (one, or an arrival and a departure one): the FAA's digital ATIS in the US, else (or
    when it has none) the airport's as ATIS.guru has it; None where there's neither. Dubai asked atis.info every ten minutes of a
    fifteen-hour flight and got a 404 each time."""
    icao = icao.upper()
    if icao.startswith(FAA_PREFIXES):
        try:
            found = fetch_faa_atis(icao, timeout_s=timeout_s)
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
            found = None
        if found:
            return found
    return fetch_guru_atis(icao, timeout_s=timeout_s)


def fetch_faa_atis(icao: str, *, timeout_s: float = TIMEOUT_S) -> list[AtisReport] | None:
    """The FAA's digital ATIS (atis.info); None where it has none."""
    request = urllib.request.Request(ATIS_URL.format(icao=icao.upper()), headers={"User-Agent": "LocalTC"})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        rows = json.loads(response.read() or b"[]")
    if not isinstance(rows, list):
        return None  # {"error": "No results found"}
    kinds = {"arr": "arrival", "dep": "departure"}
    out = [AtisReport(t=0.0, icao=str(r.get("airport") or icao).upper(), letter=str(r.get("code") or ""),
                      text=str(r.get("datis") or ""), kind=kinds.get(str(r.get("type")), "both"), zulu=str(r.get("time") or ""))
           for r in rows if isinstance(r, dict) and r.get("code") and r.get("datis")]
    return out or None


def guru_text(body: str) -> str:
    """A published D-ATIS as one text in sentences. Datalink wraps its lines wherever they run out ("ATIS A / RR W",
    "TWY B CLSD BTN TWY O AND / TWY Q"), and each country has its own marks between items ("-RWY 08L 08R", " , ")."""
    body = html.unescape(body).replace("\r", "")
    body = re.sub(r"\bATIS A\nRR\b", "ATIS ARR", body)
    out = ""
    for line in body.split("\n"):
        line = " ".join(line.split()).strip(" -")
        if not line:
            continue
        if not out or re.search(r"(?:\b(?:AND|OR|BTN|ON|OF|AT|TO|IN|THE|FOR|FROM|WITH|DO|NOT|RWYS?|RUNWAYS?|TWYS?)|,)$", out) \
                or re.match(r"(?:CLSD|CLOSED|U/S|WIP|,)", line):
            out = f"{out} {line}".strip()
        else:
            out = f"{out}. {line}" if not out.endswith(".") else f"{out} {line}"
    out = re.sub(r"\s+,+\s*", ". ", out)
    out = re.sub(r"\b(RWYS?|RUNWAYS?):\s*", r"\1 ", out)
    # "RUNWAY 1 0 LEFT" (a voice's words, typed), "34L AND R", "34L/R"
    out = re.sub(r"\b(RWYS?|RUNWAYS?) (\d) (\d)\b", r"\1 \2\3", out)
    return re.sub(r"\b(\d{2})([LRC])(\s+AND\s+|/)([LRC])\b", r"\1\2\3\1\4", out)


def read_guru_page(page: str, icao: str, now_s: float) -> list[AtisReport] | None:
    """The live ATIS on an airport's page of ATIS.guru, arrival and departure: only one published in the last
    ``GURU_MAX_AGE_MIN`` (each stays up until an aircraft next asks for that airport's, so Munich's departure ATIS was
    a day and a half old beside an arrival one half an hour old). ``now_s``: Unix time."""
    out = []
    kinds = {"arrival": "arrival", "departure": "departure"}
    for title, when, body in GURU_CARD.findall(page):
        if "ATIS" not in title.upper():
            continue  # (its METAR and TAF)
        stamp = re.fullmatch(r"\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC\s*", when)
        if stamp is None:
            continue
        published = calendar.timegm(time.strptime(stamp.group(1), "%Y-%m-%d %H:%M"))
        if now_s - published > GURU_MAX_AGE_MIN * 60:
            continue
        text = guru_text(body)
        # Every one starts the same way, whatever follows: "EDDM ARR ATIS B. 2120Z ..."
        head = re.match(r"\w{4}\s+(?:(?:ARR|DEP)\s+)?ATIS\s+(?:(?:ARR|DEP)\s+)?([A-Z])\b\.?\s*(\d{4})Z\.?\s*", text)
        if head is None:
            continue
        out.append(AtisReport(t=0.0, icao=icao, letter=head.group(1), zulu=head.group(2), source="atis.guru",
                              kind=kinds.get(title.split()[0].lower(), "both"),
                              text=f"ATIS {head.group(1)} {head.group(2)}Z. {text[head.end():]}"))
    return out or None


def fetch_guru_atis(icao: str, *, timeout_s: float = TIMEOUT_S) -> list[AtisReport] | None:
    """The airport's D-ATIS as published on ATIS.guru (a public page; no API); None where it has no recent one."""
    icao = icao.upper()
    request = urllib.request.Request(GURU_URL.format(icao=icao), headers={"User-Agent": "LocalTC (https://localtc.tech)"})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        return read_guru_page(response.read().decode("utf-8", "replace"), icao, time.time())


class MetarStore:
    what = "METAR"

    def __init__(self, *, fetcher=fetch, background: bool = True) -> None:
        self.fetcher = fetcher
        self.background = background
        self._reports: dict[str, tuple[float, WeatherReport]] = {}  # icao: (when fetched, monotonic), report
        self._failed: dict[str, float] = {}
        self._fetching: set[str] = set()
        self._lock = threading.Lock()
        self.refresh_s = REFRESH_S

    def get(self, icao: str, max_age_s: float | None = None):  # -> WeatherReport | list[AtisReport] | None
        """The report held for ``icao`` at once; fetched again in the background when it's older than ``refresh_s``
        (or ``max_age_s``, sooner: the ATIS about to be read out)."""
        icao = icao.upper()
        if not icao.isalnum():
            return None
        now = time.monotonic()
        with self._lock:
            held = self._reports.get(icao)
            fresh = held is not None and now - held[0] < min(self.refresh_s, max_age_s or self.refresh_s)
            if fresh or icao in self._fetching or now - self._failed.get(icao, -RETRY_S) < RETRY_S:
                return held[1] if held else None
            self._fetching.add(icao)
        if self.background:
            threading.Thread(target=self._load, args=(icao,), name=f"metar-{icao}", daemon=True).start()
        else:
            self._load(icao)
        with self._lock:
            held = self._reports.get(icao)
            return held[1] if held else None

    def _load(self, icao: str) -> None:
        try:
            report = self.fetcher(icao)
        except Exception as exc:  # noqa: BLE001 - offline or the service busy: no report for now
            log.info("%s for %s not fetched: %s", self.what, icao, exc)
            with self._lock:
                self._failed[icao] = time.monotonic()
                self._fetching.discard(icao)
            return
        with self._lock:
            self._fetching.discard(icao)
            if report is None:
                self._failed[icao] = time.monotonic()  # no METAR station there: asked again later
                if self.what == "ATIS":
                    self._reports.pop(icao, None)  # no recent one any more
                return
            self._reports[icao] = (time.monotonic(), report)
        if isinstance(report, PilotReports):
            log.info("PIREPs around %s: %d", icao, len(report.reports))
            return
        log.info("%s for %s: %s", "METAR" if isinstance(report, WeatherReport) else "ATIS", icao,
                 report.raw if isinstance(report, WeatherReport)
                 else " / ".join(f"{a.kind} {a.letter}{' (VATSIM)' if a.source == 'vatsim' else ''}" for a in report))


class AtisStore(MetarStore):
    """The airports' real ATIS (``fetch_atis``), the same way: at once from memory, fetched in the background. The
    ATIS changes at least hourly; it's looked for every ``ATIS_REFRESH_S``."""

    what = "ATIS"

    def __init__(self, *, fetcher=fetch_atis, background: bool = True) -> None:
        super().__init__(fetcher=fetcher, background=background)
        self.refresh_s = ATIS_REFRESH_S


# --- pilot reports ------------------------------------------------------------------------------------------------

PIREP_URL = "https://aviationweather.gov/api/data/pirep"
PIREP_RADIUS_NM = 250
PIREP_AGE_H = 3
PIREP_REFRESH_S = 900.0
TOPS = re.compile(r"\bTOPS?\s?(\d{3})(?:\s?-\s?(\d{3}))?\b")


def parse_pirep(row: dict, now_s: float) -> PilotReport | None:
    """One aviationweather.gov PIREP row (``format=json``) as a ``PilotReport``; None without a place and a level."""
    lat, lon, level = row.get("lat"), row.get("lon"), row.get("fltLvl")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or not isinstance(level, (int, float)):
        return None
    raw = str(row.get("rawOb") or "")
    tops = TOPS.search(raw)
    observed = row.get("obsTime")
    age = (now_s - float(observed)) / 60.0 if isinstance(observed, (int, float)) else 0.0
    return PilotReport(lat=float(lat), lon=float(lon), alt_ft=int(level) * 100,
                       turbulence=str(row.get("tbInt1") or "").upper(), icing=str(row.get("icgInt1") or "").upper(),
                       tops_ft=int(tops.group(2) or tops.group(1)) * 100 if tops else None,
                       aircraft=str(row.get("acType") or ""), age_min=max(0.0, age), raw=raw)


def fetch_pireps(icao: str, *, timeout_s: float = TIMEOUT_S) -> PilotReports | None:
    """The pilot reports of the last few hours within ``PIREP_RADIUS_NM`` of ``icao`` (empty: none; None: failed)."""
    query = urllib.parse.urlencode({"id": icao.upper(), "distance": PIREP_RADIUS_NM, "age": PIREP_AGE_H, "format": "json"})
    request = urllib.request.Request(f"{PIREP_URL}?{query}", headers={"User-Agent": "LocalTC"})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        body = response.read()
    rows = json.loads(body) if body.strip() else []
    now = time.time()
    reports = tuple(r for r in (parse_pirep(row, now) for row in rows if isinstance(row, dict)) if r is not None)
    return PilotReports(t=0.0, area=icao.upper(), reports=reports)


class PirepStore(MetarStore):
    """The pilot reports around an airport (``fetch_pireps``), the same way: at once from memory, fetched in the
    background every ``PIREP_REFRESH_S``."""

    what = "PIREPs"

    def __init__(self, *, fetcher=fetch_pireps, background: bool = True) -> None:
        super().__init__(fetcher=fetcher, background=background)
        self.refresh_s = PIREP_REFRESH_S
