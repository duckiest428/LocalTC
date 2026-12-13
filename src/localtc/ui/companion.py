"""The companion app's feed: what a phone shows of the flight, on the same network or through the account.

``CompanionHub`` keeps the picture a phone needs (the status, the aircraft, the traffic, the route, the path
flown, the ATC zones, the radio log, the flight's airports) from what the app already publishes, and hands it
out two ways:

- **On the same network**, a small server (``CompanionServer``) on port 47800 streams it directly, as
  Server-Sent Events, to a phone that has the key. The key is made fresh at every start and reaches the
  phone only through the pilot's own account. The server is found by Bonjour (``_localtc._tcp``) or by
  the addresses the account passes on. Nothing goes through the internet.
- **Away from that network**, through the account's relay: only while a phone is actually watching that
  way, and only if the pilot allows it (``[account] companion_remote_map``). The relay keeps it in memory.

The messages are the same either way; ``docs/companion-protocol.md`` describes them.
"""

import asyncio
import contextlib
import hmac
import ipaddress
import json
import logging
import platform
import secrets
import socket
import time
import urllib.parse
from collections import deque
from collections.abc import Callable
from typing import Any

from localtc import __version__
from localtc.sim_api import AtcAlert, AtcTransmission
from localtc.ui.server import EventStream, _read_request, _write_response, sse

log = logging.getLogger(__name__)

PROTOCOL = 1
SERVICE = "_localtc._tcp.local."
RADIO_BACKLOG = 50
REMOTE_OWN_EVERY_S = 1.0
REMOTE_TRAFFIC_EVERY_S = 5.0
# The path flown so far, for a map opened mid-flight: a point every ~200 m of movement in the air (0.002 degrees) and
# every ~10 m on the ground, so the taxi from the gate shows its turns, rounded to about 1 m. Past TRAIL_KEEP points
# the path is simplified (``simplify``): straight legs lose their points, the turns and the taxi keep theirs.
# (Dropping every other point lost the taxi altogether: a few hours in, the gate joined the climb in one line.)
TRAIL_STEP_DEG = 0.002
TRAIL_STEP_GROUND_DEG = 0.0001
TRAIL_KEEP = 1500
TRAIL_TOLERANCE_DEG = 0.00003  # the simplification's first try: ~3 m off the line; doubled until the path fits
# The whole path goes up to the relay this often while somebody watches: the relay only sees the positions sent while
# somebody watched, so without it a website opened later drew a straight line across the rest of the flight.
REMOTE_TRAIL_EVERY_S = 120.0
ZONE_DECIMALS = 3  # the ATC zones' outlines to about 100 m: plenty for a map, a third the size
STATUS_KEYS = ("active", "callsign", "aircraft", "origin", "destination", "phase", "phase_label", "squawk",
               "altitude_ft", "runway", "tuned", "next", "ete", "last_atc", "gate", "rules", "crew")

# What deserves a banner on the phone. Handoffs and the clearances that change what the pilot does next;
# not every "roger".
CLEARANCE_IDS = {
    "clearance.ifr", "clearance.ifr_at_cruise", "clearance.ifr_sid", "clearance.ifr_sid_at_cruise",
    "ground.taxi_out", "ground.taxi_out_at", "ground.taxi_out_hold_short", "ground.taxi_in", "ground.taxi_in_ramp", "ground.taxi_to_gate",
    "ground.cross_runway", "ground.pushback", "ground.pushback_straight", "ground.hold_position",
    "tower.takeoff", "tower.takeoff_rnav", "tower.takeoff_sid", "tower.luaw", "tower.hold_short_traffic", "tower.land", "tower.go_around",
    "tower.go_around_traffic", "tower.go_around_traffic_contact", "tower.go_around_now", "tower.go_around_climb",
    "tower.go_around_climb_contact", "approach.cleared", "approach.cleared_star", "approach.intercept_visual", "approach.missed", "approach.vectors", "approach.descend",
    "center.descend", "center.descend_pd", "center.descend_via", "center.radar_contact", "departure.radar_contact", "departure.radar_contact_direct", "departure.radar_contact_only_direct",
    "common.climb", "common.descend", "common.direct",
}
TRAFFIC_IDS = {"common.traffic", "tower.sequence"}
EMERGENCY_IDS = {"common.emergency_copied", "common.emergency_priority", "common.emergency_approach",
                 "common.emergency_land", "common.emergency_intentions", "common.emergency_nearest", "common.divert",
                 "common.divert_level"}


def alert_for(ev: object) -> dict | None:
    """The phone's banner for an event, or None."""
    if isinstance(ev, AtcAlert) and ev.kind == "emergency":
        return {"kind": "emergency", "title": "Emergency", "body": ev.detail or "Emergency declared"}
    if not isinstance(ev, AtcTransmission) or not ev.instruction_id:
        return None
    iid = ev.instruction_id
    if iid in EMERGENCY_IDS:
        kind = "emergency"
    elif ".handoff_" in iid or iid in ("common.contact", "tower.exit_contact_ground"):
        kind = "handoff"
    elif iid in TRAFFIC_IDS:
        kind = "traffic"
    elif iid in CLEARANCE_IDS:
        kind = "clearance"
    else:
        return None
    return {"kind": kind, "title": ev.station, "body": ev.text, "mhz": ev.frequency_mhz}


def lan_addresses() -> list[str]:
    """This computer's private IPv4 addresses: where a phone on the same network can reach it."""
    found: list[str] = []
    try:
        import ifaddr

        for adapter in ifaddr.get_adapters():
            for ip in adapter.ips:
                if isinstance(ip.ip, str) and ipaddress.ip_address(ip.ip).is_private and not ip.ip.startswith("127."):
                    found.append(ip.ip)
    except ImportError:
        pass
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))  # no packet is sent; this just picks the outgoing interface
        primary = s.getsockname()[0]
        if ipaddress.ip_address(primary).is_private and not primary.startswith("127."):
            found.insert(0, primary)
    return list(dict.fromkeys(a for a in found if not a.startswith("169.254.")))


class CompanionHub:
    def __init__(self) -> None:
        self.key = secrets.token_urlsafe(32)
        self.stream = EventStream(lambda: [sse("hello", self.snapshot())])  # phones on the local network
        self.status: dict = {"active": False}
        self.own: dict | None = None
        self.traffic: list[dict] = []
        self.route: dict | None = None
        self.trail: list[list[float]] = []  # [[lat, lon], ...], oldest first
        self.zones: dict | None = None  # the Live Map's ATC layer for this flight (ui/zones.py, compact_zones)
        self.airports: list[dict] = []  # origin and destination: frequencies, runways, ATIS (published data)
        self.efb: dict | None = None  # the EFB as it stands (ui/efb_api.py ``state``)
        self.radio: deque[dict] = deque(maxlen=RADIO_BACKLOG)
        self.remote: Callable[[str, Any], None] | None = None  # to the relay; set while signed in
        self.remote_map = True
        self.remote_watchers = 0
        self._sent_own = 0.0
        self._sent_traffic = 0.0
        self._sent_trail = 0.0
        self._trail_ground = False
        self._backlog_sent = False

    # --- what the app publishes ----------------------------------------------------------------------------

    def set_status(self, status: dict) -> None:
        if status.get("active") and not self.status.get("active"):
            self.trail = []  # a new flight: its own path
        self.status = {k: status.get(k) for k in STATUS_KEYS if k in status}
        self._local("status", self.status)

    def set_own(self, own: dict) -> None:
        self.own = own
        self._extend_trail(own)
        self._local("own", own)
        if self._remote_ok() and time.monotonic() - self._sent_own >= REMOTE_OWN_EVERY_S:
            self._sent_own = time.monotonic()
            if self.trail and time.monotonic() - self._sent_trail >= REMOTE_TRAIL_EVERY_S:
                self._sent_trail = time.monotonic()
                self._send("frame", {"own": own, "trail": self.trail})
            else:
                self._send("frame", {"own": own})

    def set_traffic(self, traffic: list[dict]) -> None:
        self.traffic = traffic
        self._local("traffic", traffic)
        if self._remote_ok() and time.monotonic() - self._sent_traffic >= REMOTE_TRAFFIC_EVERY_S:
            self._sent_traffic = time.monotonic()
            self._send("frame", {"traffic": traffic})

    def set_route(self, route: dict | None) -> None:
        if route == self.route:
            return
        self.route = route
        self._local("route", route)
        if self._remote_ok():
            self._send("route", route)

    def set_zones(self, zones: dict | None) -> None:
        """The ATC layer the Live Map draws, for the flight as a whole: sent on when it changes."""
        if zones == self.zones:
            return
        self.zones = zones
        self._local("zones", zones)
        if self._remote_ok():
            self._send("zones", zones)

    def set_efb(self, efb: dict | None) -> None:
        """The EFB (the checklist, Airport Ops, ATC's operations, the scratchpad, the achievements): sent on when it
        changes."""
        if efb == self.efb:
            return
        self.efb = efb
        self._local("efb", efb)
        if self._remote_ok():
            self._send("efb", efb)

    def set_airports(self, airports: list[dict]) -> None:
        if airports == self.airports:
            return
        self.airports = airports
        self._local("airports", airports)
        if self._remote_ok():
            self._send("airports", airports)

    def add_radio(self, line: dict) -> None:
        self.radio.append(line)
        self._local("radio", line)
        if self._remote_ok():
            self._send("radio", [line])

    def add_clip(self, key: str, wav: bytes) -> None:
        """A transmission's audio, kept to play again (dsp.clips): on to a phone watching through the server. One on
        this network asks for it when it's played (``/companion/v1/clip``)."""
        if self._remote_ok():
            self._send("clip", (key, wav))

    def on_event(self, ev: object) -> None:
        alert = alert_for(ev)
        if alert is not None:
            self._local("alert", alert)
            if self.remote_watchers > 0:
                self._send("alert", alert)

    def watching(self, watchers: int, *, resend: bool = False) -> None:
        """How many phones follow through the relay, from its latest answer. A new one gets the radio log, the path and
        the map so far; ``resend``: the relay asks for them (it hasn't kept them, and somebody opened the view)."""
        was = self.remote_watchers
        self.remote_watchers = watchers
        if watchers == 0:
            self._backlog_sent = False
        elif self._remote_ok() and (was == 0 or resend or not self._backlog_sent):
            self._backlog_sent = True
            self._send("radio_log", list(self.radio))
            if self.airports:
                self._send("airports", self.airports)
            if self.own is not None:
                self._send("frame", {"own": self.own, "traffic": self.traffic})
            if self.trail:
                self._sent_trail = time.monotonic()
                self._send("frame", {"trail": self.trail})  # the path so far, for a map opened mid-flight
            if self.route is not None:
                self._send("route", self.route)
            if self.zones is not None:
                self._send("zones", self.zones)
            if self.efb is not None:
                self._send("efb", self.efb)

    def snapshot(self) -> dict:
        return {"protocol": PROTOCOL, "version": __version__, "status": self.status, "own": self.own,
                "traffic": self.traffic, "route": self.route, "radio": list(self.radio), "airports": self.airports,
                "trail": self.trail, "zones": self.zones, "efb": self.efb}

    def _extend_trail(self, own: dict) -> None:
        lat, lon = own.get("lat"), own.get("lon")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            return
        if abs(lat) < 0.01 and abs(lon - 90) < 0.01:
            return  # the sim's menu (0 N, 90 E): no aircraft anywhere yet
        if self.trail and (abs(lat - self.trail[-1][0]) > 1 or abs((lon - self.trail[-1][1] + 540) % 360 - 180) > 2):
            self.trail = []  # loaded somewhere else, or moved in the sim: the path starts again there
        ground = bool(own.get("ground"))
        if self.trail and ground == self._trail_ground:  # lifting off or touching down: always a point
            last = self.trail[-1]
            if abs(last[0] - lat) + abs(last[1] - lon) < (TRAIL_STEP_GROUND_DEG if ground else TRAIL_STEP_DEG):
                return
        self._trail_ground = ground
        self.trail.append([round(lat, 5), round(lon, 5)])
        if len(self.trail) > TRAIL_KEEP:
            self.trail = simplify(self.trail, TRAIL_KEEP)

    def _local(self, kind: str, data: Any) -> None:
        self.stream.publish(kind, data)

    def _remote_ok(self) -> bool:
        return self.remote is not None and self.remote_map and self.remote_watchers > 0

    def _send(self, kind: str, data: Any) -> None:
        if self.remote is not None:
            self.remote(kind, data)


async def clip_when_ready(key: str, wait_s: float = 6.0) -> bytes | None:
    """A kept transmission's audio. Played the moment its line shows, it may still be being synthesized: a moment."""
    from localtc.dsp.clips import CLIPS

    for _ in range(int(wait_s / 0.2)):
        if not CLIPS.enabled or not key:
            return None
        if (wav := CLIPS.get(key)) is not None:
            return wav
        await asyncio.sleep(0.2)
    return CLIPS.get(key)


def simplify(path: list[list[float]], keep: int) -> list[list[float]]:
    """The path in at most ``keep`` points with its shape: Douglas-Peucker, the tolerance doubled from
    ``TRAIL_TOLERANCE_DEG`` until it fits in three quarters of ``keep`` (room to grow before the next time). The first
    and last points always stay."""
    out = path
    tolerance = TRAIL_TOLERANCE_DEG
    while len(out) > keep * 3 // 4 and len(out) > 2:
        out = _douglas_peucker(out, tolerance)
        tolerance *= 2
    return out


def _douglas_peucker(path: list[list[float]], tolerance: float) -> list[list[float]]:
    import math

    n = len(path)
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        k = math.cos(math.radians(path[a][0]))  # a degree of longitude is shorter away from the equator
        ax, ay, bx, by = path[a][1] * k, path[a][0], path[b][1] * k, path[b][0]
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        worst, at = -1.0, a
        for i in range(a + 1, b):
            px, py = path[i][1] * k - ax, path[i][0] - ay
            if length2 == 0:
                d = math.hypot(px, py)
            else:
                u = max(0.0, min(1.0, (px * dx + py * dy) / length2))
                d = math.hypot(px - u * dx, py - u * dy)
            if d > worst:
                worst, at = d, i
        if worst > tolerance:
            keep[at] = True
            stack += [(a, at), (at, b)]
    return [p for p, k in zip(path, keep, strict=True) if k]


def compact_zones(zones: dict) -> dict:
    """The Live Map's ATC layer (``ui/zones.py``) as a phone gets it: coordinates rounded, repeats dropped."""

    def ring(points: list) -> list[list[float]]:
        out: list[list[float]] = []
        for lat, lon in points:
            p = [round(lat, ZONE_DECIMALS), round(lon, ZONE_DECIMALS)]
            if not out or out[-1] != p:
                out.append(p)
        return out

    def area(a: dict) -> dict:
        return {**a, "label": ring([a["label"]])[0], "rings": [ring(r) for r in a["rings"]]}

    out = {**zones, "centers": [area(c) for c in zones.get("centers") or []],
           "terminals": [area(t) for t in zones.get("terminals") or []]}
    if zones.get("final"):
        out["final"] = {**zones["final"], "ring": ring(zones["final"]["ring"])}
    if zones.get("taxi"):
        out["taxi"] = {**zones["taxi"], "points": [[round(a, 5), round(b, 5)] for a, b in zones["taxi"]["points"]]}
    return out


class CompanionServer:
    """The phone's direct line on the local network: an SSE stream and the ATC zones, behind the key."""

    def __init__(self, hub: CompanionHub, zones: Callable[[dict], Any] | None = None,
                 say: Callable[[str, str], None] | None = None, efb: Callable[[dict], Any] | None = None) -> None:
        self.hub = hub
        self.zones = zones
        self.efb = efb  # the phone's EFB commands and questions (ui/efb_api.py ``command``): its answer back
        self.say = say  # a call typed on the phone: (words, "atc", "com2" or "crew"), as if typed in the app
        self._server: asyncio.base_events.Server | None = None
        self._zeroconf: Any = None
        self._clients: set[asyncio.Task] = set()  # open connections, closed with the server
        self.port = 0

    async def start(self, port: int = 47800, host: str = "0.0.0.0", *, advertise: bool = True) -> int:
        try:
            self._server = await asyncio.start_server(self._handle, host, port)
        except OSError:  # taken: any free port (Bonjour and the account still tell the phone where)
            self._server = await asyncio.start_server(self._handle, host, 0)
        self.port = self._server.sockets[0].getsockname()[1]
        if advertise:
            await self._advertise()
        return self.port

    def urls(self) -> list[str]:
        return [f"http://{ip}:{self.port}" for ip in lan_addresses()]

    async def close(self) -> None:
        if self._zeroconf is not None:
            with contextlib.suppress(Exception):
                await self._zeroconf.async_close()
            self._zeroconf = None
        if self._server is not None:
            self._server.close()
            for task in list(self._clients):  # a phone's open stream would otherwise hold the close up
                task.cancel()
            await self._server.wait_closed()
            self._server = None

    async def _advertise(self) -> None:
        try:
            from zeroconf import Error as ZeroconfError
            from zeroconf import ServiceInfo
            from zeroconf.asyncio import AsyncZeroconf
        except ImportError:
            log.info("zeroconf isn't installed: phones find LocalTC through the account only")
            return
        addresses = [socket.inet_aton(ip) for ip in lan_addresses()]
        if not addresses:
            return
        name = f"LocalTC on {platform.node() or 'this PC'}".replace(".", "-")[:60]
        info = ServiceInfo(SERVICE, f"{name}.{SERVICE}", addresses=addresses, port=self.port,
                           properties={"protocol": str(PROTOCOL), "version": __version__})
        try:
            self._zeroconf = AsyncZeroconf()
            await self._zeroconf.async_register_service(info)
        except (OSError, ZeroconfError) as exc:  # no multicast here: the account's addresses still work
            log.info("Bonjour advertising failed: %s", exc)
            self._zeroconf = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._clients.add(task)
        try:
            request = await _read_request(reader)
            if request is None:
                return
            method, target, headers, body = request
            path = target.partition("?")[0]
            given = headers.get("authorization", "").removeprefix("Bearer ").strip()
            if not hmac.compare_digest(given.encode(), self.hub.key.encode()):
                _write_response(writer, 401, "application/json", b'{"error":"sign in to LocalTC on the phone"}', keep_alive=False)
                await writer.drain()
                return
            if method == "GET" and path == "/companion/v1/stream":
                await self._stream(writer)
            elif method == "GET" and path == "/companion/v1/hello":
                body = json.dumps({"protocol": PROTOCOL, "version": __version__, "name": platform.node()}).encode()
                _write_response(writer, 200, "application/json", body, keep_alive=False)
            elif method == "POST" and path == "/companion/v1/say" and self.say is not None:
                status, answer = self._say(body)
                _write_response(writer, status, "application/json", json.dumps(answer).encode(), keep_alive=False)
            elif method == "GET" and path == "/companion/v1/clip":
                key = urllib.parse.parse_qs(target.partition("?")[2]).get("id", [""])[0]
                wav = await clip_when_ready(key)
                if wav is None:
                    _write_response(writer, 404, "application/json", b'{"error":"that transmission isn\'t kept"}', keep_alive=False)
                else:
                    _write_response(writer, 200, "audio/wav", wav, keep_alive=False)
            elif method == "POST" and path == "/companion/v1/efb" and self.efb is not None:
                status, answer = await self._efb(body)
                _write_response(writer, status, "application/json", json.dumps(answer, default=str).encode(), keep_alive=False)
            elif method == "GET" and path == "/companion/v1/zones" and self.zones is not None:
                body = json.dumps(await self.zones({}), default=str).encode()
                _write_response(writer, 200, "application/json", body, keep_alive=False)
            else:
                _write_response(writer, 404, "application/json", b'{"error":"not found"}', keep_alive=False)
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.CancelledError):
            pass
        except Exception:
            log.exception("Companion request failed")
        finally:
            writer.close()
            self._clients.discard(task)

    async def _efb(self, body: bytes) -> tuple[int, dict]:
        try:
            cmd = json.loads(body or b"{}")
            if not isinstance(cmd, dict):
                raise ValueError
        except ValueError:
            return 400, {"error": "send {\"action\": ...}"}
        try:
            return 200, await self.efb(cmd)
        except Exception as exc:  # noqa: BLE001 - the phone shows why
            status = getattr(exc, "status", 409)
            return status, {"error": getattr(exc, "message", None) or str(exc) or "That didn't work"}

    def _say(self, body: bytes) -> tuple[int, dict]:
        try:
            sent = json.loads(body or b"{}")
            text = str(sent.get("text", "")).strip()[:300]
            to = sent.get("to") if sent.get("to") in ("crew", "com2") else "atc"  # the intercom, COM2, or COM1
        except (ValueError, AttributeError):
            return 400, {"error": "send {\"text\": ...}"}
        if not text:
            return 400, {"error": "nothing to say"}
        try:
            self.say(text, to)
        except (RuntimeError, ValueError) as exc:  # no flight running: the phone shows why
            return 409, {"error": str(exc) or "LocalTC isn't flying"}
        return 200, {"ok": True}

    async def _stream(self, writer: asyncio.StreamWriter) -> None:
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\n"
                     b"Connection: keep-alive\r\n\r\n")
        queue = self.hub.stream.open()
        try:
            writer.write(sse("hello", self.hub.snapshot()))
            await writer.drain()
            while True:
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    message = b": keep-alive\n\n"
                writer.write(message)
                await writer.drain()
        finally:
            self.hub.stream.close(queue)
