"""X-Plane 12's own web API on this PC (``http://127.0.0.1:8086/api``): REST to find datarefs and commands by name, and
one WebSocket for everything after (the values pushed about ten times a second as they change, writes, commands).

The API comes with X-Plane 12.1.1 (v1: datarefs), 12.1.4 (v2: commands) and 12.4.0 (v3). LocalTC needs v2: the
copilot's hands are commands as often as datarefs. Ids hold for one run of X-Plane only, and there are none until a
flight is loaded: they're looked up again on every connection.
"""

import asyncio
import base64
import itertools
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from localtc.ground.ws import WebSocket, WebSocketClosed

log = logging.getLogger(__name__)

DEFAULT_PORT = 8086
# X-Plane's web server listens on IPv4's 127.0.0.1 alone. "localhost" is ::1 first on Windows: refused only after 2 s
# of retries on this PC (every request 2 s slower), and where a firewall drops it instead, the web socket's 5 s were
# gone before 127.0.0.1 was tried and LocalTC waited at "Connecting to the simulator" for good.
HOST = "127.0.0.1"
MIN_API = "v2"  # X-Plane 12.1.4: commands
NAMES_PER_REQUEST = 40  # names asked for at once (a URL has its limits)
TIMEOUT_S = 5.0


class XPlaneUnavailable(RuntimeError):
    """X-Plane isn't answering on its web API (not running, its web server off, another port)."""


class XPlaneTooOld(RuntimeError):
    """X-Plane answers, but its web API is older than LocalTC needs (before 12.1.4)."""


@dataclass(frozen=True)
class Ref:
    id: int
    name: str
    value_type: str  # float, double, int, int_array, float_array, data
    writable: bool = True


def _decode(ref: Ref, value: Any) -> Any:
    """A dataref's value as Python has it: a data dataref's bytes as text up to its first NUL."""
    if ref.value_type == "data" and isinstance(value, str):
        try:
            return base64.b64decode(value).split(b"\0")[0].decode("utf-8", "replace")
        except (ValueError, TypeError):
            return ""
    return value


def data_values(ref: Ref, value: Any, width: int) -> list[str]:
    """A data dataref holding fixed-width text, one after another (the TCAS targets' types, 8 bytes each)."""
    if not isinstance(value, str):
        return []
    try:
        raw = base64.b64decode(value)
    except (ValueError, TypeError):
        return []
    return [raw[i:i + width].split(b"\0")[0].decode("utf-8", "replace").strip() for i in range(0, len(raw), width)]


class XPlaneApi:
    def __init__(self, host: str = HOST, port: int = DEFAULT_PORT) -> None:
        self.host, self.port = host, port
        self.version = ""  # X-Plane's own ("12.4.0")
        self.api = ""  # the newest API it has ("v3")
        self._ws: WebSocket | None = None
        self._req = itertools.count(1)
        self.refs: dict[str, Ref] = {}  # by name, found this connection
        self.commands: dict[str, int] = {}

    @property
    def base(self) -> str:
        return f"http://{self.host}:{self.port}/api"

    # --- REST ---------------------------------------------------------------------------------------------------------

    def _get(self, path: str) -> Any:
        request = urllib.request.Request(self.base + path, headers={"Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as r:
            body = r.read()
        return json.loads(body) if body else None

    def probe(self) -> tuple[str, str]:
        """(X-Plane's version, its newest API), or ``XPlaneUnavailable`` / ``XPlaneTooOld``. 12.1.1-12.1.3 have no
        capabilities endpoint: v1 then, if its datarefs answer."""
        try:
            caps = self._get("/capabilities")
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                raise XPlaneUnavailable("X-Plane's web server refuses connections: in X-Plane's Settings, Network, "
                                        "allow incoming connections") from exc
            if exc.code != 404:
                raise XPlaneUnavailable(f"X-Plane's web API answered HTTP {exc.code}") from exc
            try:
                self._get("/v1/datarefs/count")
            except (OSError, ValueError) as exc2:
                raise XPlaneUnavailable(str(exc2)) from exc2
            raise XPlaneTooOld("X-Plane 12.1.4 or later is needed (this one's web API is v1)") from exc
        except (OSError, ValueError) as exc:
            raise XPlaneUnavailable(f"X-Plane isn't answering on port {self.port}") from exc
        versions = sorted((caps or {}).get("api", {}).get("versions", []), key=lambda v: int(v.lstrip("v") or 0))
        self.version = str((caps or {}).get("x-plane", {}).get("version", ""))
        if not versions or int(versions[-1].lstrip("v")) < int(MIN_API.lstrip("v")):
            raise XPlaneTooOld(f"X-Plane 12.1.4 or later is needed (this is {self.version or 'older'})")
        self.api = versions[-1]
        return self.version, self.api

    def count(self) -> int:
        """How many datarefs there are now: 0 until a flight is loaded."""
        return int((self._get(f"/{self.api}/datarefs/count") or {}).get("data", 0))

    def lookup(self, names: Iterable[str]) -> dict[str, Ref]:
        """The datarefs by name that this X-Plane (and this aircraft's plugins) has; the rest left out."""
        names = [n for n in dict.fromkeys(names) if n not in self.refs]
        for i in range(0, len(names), NAMES_PER_REQUEST):
            part = names[i:i + NAMES_PER_REQUEST]
            query = urllib.parse.urlencode([("filter[name]", n) for n in part] + [("fields", "id,name,value_type")])
            try:
                found = (self._get(f"/{self.api}/datarefs?{query}") or {}).get("data", [])
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise
                found = []
                for n in part:  # one of them unknown fails them all: asked one by one
                    try:
                        found += (self._get(f"/{self.api}/datarefs?" + urllib.parse.urlencode(
                            {"filter[name]": n, "fields": "id,name,value_type"})) or {}).get("data", [])
                    except urllib.error.HTTPError:
                        continue
            for d in found:
                self.refs[d["name"]] = Ref(int(d["id"]), d["name"], d.get("value_type", ""))
        return {n: self.refs[n] for n in self.refs}

    def lookup_commands(self, names: Iterable[str]) -> dict[str, int]:
        names = [n for n in dict.fromkeys(names) if n not in self.commands]
        for i in range(0, len(names), NAMES_PER_REQUEST):
            part = names[i:i + NAMES_PER_REQUEST]
            query = urllib.parse.urlencode([("filter[name]", n) for n in part] + [("fields", "id,name")])
            try:
                found = (self._get(f"/{self.api}/commands?{query}") or {}).get("data", [])
            except urllib.error.HTTPError:
                found = []
                for n in part:
                    try:
                        found += (self._get(f"/{self.api}/commands?" + urllib.parse.urlencode(
                            {"filter[name]": n, "fields": "id,name"})) or {}).get("data", [])
                    except urllib.error.HTTPError:
                        continue
            for c in found:
                self.commands[c["name"]] = int(c["id"])
        return dict(self.commands)

    # --- WebSocket -----------------------------------------------------------------------------------------------

    async def open(self) -> None:
        try:
            self._ws = await WebSocket.connect(self.host, self.port, TIMEOUT_S, path=f"/api/{self.api}")
        except (OSError, TimeoutError, WebSocketClosed) as exc:
            raise XPlaneUnavailable(f"X-Plane's web socket didn't open: {exc}") from exc

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
            self._ws = None

    async def _send(self, kind: str, params: dict[str, Any]) -> int:
        if self._ws is None:
            raise XPlaneUnavailable("not connected")
        req = next(self._req)
        try:
            await self._ws.send(json.dumps({"req_id": req, "type": kind, "params": params}))
        except (OSError, WebSocketClosed) as exc:
            raise XPlaneUnavailable(f"X-Plane's web socket closed: {exc}") from exc
        return req

    async def subscribe(self, refs: Iterable[Ref]) -> None:
        items = [{"id": r.id} for r in refs]
        if items:
            await self._send("dataref_subscribe_values", {"datarefs": items})

    async def unsubscribe(self, refs: Iterable[Ref]) -> None:
        items = [{"id": r.id} for r in refs]
        if items:
            await self._send("dataref_unsubscribe_values", {"datarefs": items})

    async def write(self, ref: Ref, value: Any, index: int | None = None) -> None:
        item: dict[str, Any] = {"id": ref.id, "value": value}
        if index is not None:
            item["index"] = index
        await self._send("dataref_set_values", {"datarefs": [item]})

    async def command(self, name: str, duration_s: float = 0.0) -> bool:
        """Press a command (and let it go after ``duration_s``; 0: at once). False when X-Plane has no such command."""
        cid = self.commands.get(name)
        if cid is None:
            cid = (await asyncio.to_thread(self.lookup_commands, [name])).get(name)
        if not cid:
            return False
        await self._send("command_set_is_active", {"commands": [{"id": cid, "is_active": True, "duration": duration_s}]})
        return True

    async def receive(self) -> dict[str, Any]:
        """The next message: ``{"type": "dataref_update_values", "data": {id: value}}``, a result, ..."""
        if self._ws is None:
            raise XPlaneUnavailable("not connected")
        try:
            text = await self._ws.receive()
        except (OSError, WebSocketClosed) as exc:
            raise XPlaneUnavailable(f"X-Plane's web socket closed: {exc}") from exc
        try:
            return json.loads(text)
        except ValueError:
            return {}


def decoded(ref: Ref, value: Any) -> Any:
    return _decode(ref, value)


def running_here(port: int = DEFAULT_PORT, timeout_s: float = 1.0) -> bool:
    """X-Plane's web API answers on this PC (for telling which sim is running)."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/capabilities", timeout=timeout_s) as r:
            return r.status == 200
    except urllib.error.HTTPError as exc:
        return exc.code in (403, 404)  # (it's there: refusing, or older than the capabilities endpoint)
    except (OSError, ValueError):
        return False
