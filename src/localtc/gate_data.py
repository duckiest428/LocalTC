"""The airports' real gates, from OpenStreetMap (Overpass API), cached on disk.

``GateStore.get(icao)`` answers at once from memory or the disk cache. An airport not cached yet is fetched on a
background thread, and ``get`` returns None until it arrives: ATC uses the scenery's names meanwhile. The engine
asks for the destination as soon as the flight plan names it, so the gates are there long before the landing.
An airport OSM has no gates for is cached as empty, so it isn't asked again until the cache is old.
"""

import json
import logging
import math
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from localtc import __version__
from localtc.atc_core.airport.real_gates import GateData, StaleGates, parse_overpass

log = logging.getLogger(__name__)

USER_AGENT = f"LocalTC/{__version__} (+https://localtc.tech)"  # (only "LocalTC": Overpass answers 406 Not Acceptable)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# Around the airport's outline, or 3 km round it where OpenStreetMap has it as a point: 500 m round Detroit's point had
# 29 of its taxiways and none of its gates.
_AROUND = ('node(around.{s}:{m})["aeroway"="gate"];node(around.{s}:{m})["aeroway"="parking_position"]["ref"];'
           'way(around.{s}:{m})["aeroway"="terminal"];way(around.{s}:{m})["aeroway"="taxiway"]["ref"];')
QUERY = ('[out:json][timeout:90];nwr["aeroway"="aerodrome"]["icao"="{icao}"]->.a;node.a->.p;way.a->.w;rel.a->.r;('
         + _AROUND.format(s="p", m=3000) + _AROUND.format(s="w", m=500) + _AROUND.format(s="r", m=500)
         + ');out tags geom;')
MAX_AGE_S = 60 * 86400  # gates change slowly: a cached airport is fetched again after 60 days
RETRY_S = 600.0  # a failed fetch (offline, Overpass busy) is tried again after this long
# ... and after one failed, nothing at all is asked for a while, longer each time in a row: a flight over China asked for
# every airstrip under it, again and again, until the server turned LocalTC away and Hong Kong had no real gates.
REST_S, REST_MOST_S = 60.0, 1800.0
TIMEOUT_S = 90.0


def fetch(icao: str, *, timeout_s: float = TIMEOUT_S) -> GateData:
    body = urllib.parse.urlencode({"data": QUERY.format(icao=icao.upper())}).encode()
    request = urllib.request.Request(OVERPASS_URL, data=body, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:
        return parse_overpass(icao, json.loads(response.read()))


class GateStore:
    def __init__(self, directory: Path, *, fetcher=fetch, background: bool = True) -> None:
        self.directory = directory
        self.fetcher = fetcher
        self.background = background
        self._memory: dict[str, GateData] = {}
        self._failed: dict[str, float] = {}
        self._older: dict[str, GateData | None] = {}  # an earlier LocalTC's caches, read once (it was four times a second)
        self._in_a_row, self._rest_until = 0, -math.inf  # fetches failed one after another; nothing asked until then
        self._fetching: set[str] = set()
        self._lock = threading.Lock()

    def _path(self, icao: str) -> Path:
        return self.directory / f"{icao}.json"

    def get(self, icao: str) -> GateData | None:
        icao = icao.upper()
        if not (icao.isalnum() and icao.isascii()):
            return None
        if len(icao) != 4 or not icao.isalpha():
            return None  # (an airstrip's made-up code: OpenStreetMap has airports by their ICAO one)
        with self._lock:
            if icao in self._memory:
                return self._memory[icao]
        path = self._path(icao)
        older: GateData | None = None  # an earlier LocalTC's cache: used until the new one comes (Overpass busy: 502)
        try:
            if path.exists() and time.time() - path.stat().st_mtime < MAX_AGE_S:
                data = GateData.from_json(json.loads(path.read_text(encoding="utf-8")))
                with self._lock:
                    self._memory[icao] = data
                return data
        except StaleGates:
            if icao not in self._older:
                try:
                    self._older[icao] = GateData.from_json(json.loads(path.read_text(encoding="utf-8")), older=True)
                except (OSError, ValueError, KeyError, TypeError):
                    self._older[icao] = None
                log.info("gate cache for %s from an earlier LocalTC: fetching it again (its %d gates meanwhile)", icao,
                         len(self._older[icao].gates) if self._older[icao] else 0)
            older = self._older[icao]
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("gate cache for %s unreadable; fetching it again", icao)
        with self._lock:
            if icao in self._fetching or time.monotonic() < self._rest_until or time.monotonic() - self._failed.get(icao, -RETRY_S) < RETRY_S:
                return older  # (being fetched, or it failed a moment ago: the earlier one meanwhile, if there is one)
            self._fetching.add(icao)
        if self.background:
            threading.Thread(target=self._load, args=(icao,), name=f"gates-{icao}", daemon=True).start()
            return older
        self._load(icao)
        with self._lock:
            return self._memory.get(icao) or older

    def _load(self, icao: str) -> None:
        try:
            data = self.fetcher(icao)
        except Exception as exc:  # noqa: BLE001 - offline or Overpass busy: the scenery's names for now
            log.info("real gates for %s not fetched: %s", icao, exc)
            with self._lock:
                self._failed[icao] = time.monotonic()
                self._rest_until = time.monotonic() + min(REST_MOST_S, REST_S * 2 ** self._in_a_row)
                self._in_a_row += 1
                self._fetching.discard(icao)
            return
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            self._path(icao).write_text(json.dumps(data.to_json()), encoding="utf-8")
        except OSError:
            log.warning("gate cache for %s not saved", icao)
        log.info("real gates for %s: %d from %s", icao, len(data.gates), data.source)
        with self._lock:
            self._memory[icao] = data
            self._fetching.discard(icao)
            self._in_a_row = 0
