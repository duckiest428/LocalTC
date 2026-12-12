"""The flight's one connection to the account server (livelink.py), against a small WebSocket server: what goes up and
comes back over it, and HTTP whenever it isn't there."""

import asyncio
import base64
import hashlib
import json
from types import SimpleNamespace

import pytest

from localtc import livelink
from localtc.account import Account, TokenStore
from localtc.ground.ws import GUID, OP_BINARY, WebSocket, WebSocketClosed, _masked
from localtc.ui.companion import CompanionHub
from localtc.ui.pilot import PilotRoutes


class MemoryStore(TokenStore):
    def __init__(self) -> None:
        super().__init__()
        self._keyring = lambda: None


class Server:
    """The relay's side of the socket. ``refuse``: the HTTP answer instead of a connection."""

    def __init__(self) -> None:
        self.refuse: str | None = None
        self.hello = {"watchers": 0, "resend": False, "calls": []}
        self.heads: list[str] = []
        self.got: list[tuple[str, object]] = []
        self.sockets: list[WebSocket] = []

    async def start(self) -> str:
        self.server = await asyncio.start_server(self._client, "127.0.0.1", 0)
        return f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}"

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        self.heads.append(head)
        if self.refuse:
            writer.write(f"HTTP/1.1 {self.refuse}\r\nContent-Length: 0\r\n\r\n".encode())
            writer.close()
            return
        key = next(line.split(": ")[1] for line in head.split("\r\n") if line.lower().startswith("sec-websocket-key"))
        accept = base64.b64encode(hashlib.sha1(key.encode() + GUID).digest())
        writer.write(b"HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        ws = WebSocket(reader, writer)
        self.sockets.append(ws)
        await self.say("hello", self.hello)
        try:
            while True:
                text = await ws.receive()
                if text == "ping":
                    await ws.send("pong")
                elif text.startswith("{"):
                    message = json.loads(text)
                    self.got.append((message["type"], message["data"]))
                else:
                    self.got.append(("clip", text[:16]))
        except (WebSocketClosed, ConnectionError):
            writer.close()

    async def say(self, kind: str, data: object) -> None:
        await self.sockets[-1].send(json.dumps({"type": kind, "data": data}))

    def kinds(self) -> list[str]:
        return [k for k, _ in self.got]


async def until(check, timeout_s: float = 3.0) -> None:
    async with asyncio.timeout(timeout_s):
        while not check():
            await asyncio.sleep(0.005)


def desk(url: str) -> tuple[PilotRoutes, CompanionHub, list]:
    http: list[tuple[str, str]] = []

    def transport(method: str, address: str, body, headers) -> tuple[int, object]:
        http.append((method, address.removeprefix(url)))
        return 200, {"watchers": account.watchers}

    store = MemoryStore()
    store.set("token", "secret")
    account = Account(url, store=store, transport=transport)
    account.live_socket = True
    cfg = SimpleNamespace(account=SimpleNamespace(companion=True, api_url=url))
    hub = CompanionHub()
    pilot = PilotRoutes(lambda: cfg, lambda kind, data: None, account=account, hub=hub)
    return pilot, hub, http


FLYING = {"active": True, "callsign": "FFT2084", "phase": "CRUISE"}


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(livelink, "RETRY_S", 0.02)


def run(scenario) -> None:
    async def go() -> None:
        server = Server()
        url = await server.start()
        pilot, hub, http = desk(url)
        try:
            await scenario(server, pilot, hub, http)
        finally:
            await pilot.close_link()
            server.server.close()

    asyncio.run(go())


def test_a_whole_flight_goes_up_over_one_connection():
    async def scenario(server, pilot, hub, http):
        await pilot.live(FLYING)
        await until(lambda: pilot._link.up)
        assert "GET /v1/live/desktop HTTP/1.1" in server.heads[0] and "Authorization: Bearer secret" in server.heads[0]
        before = len(http)
        hub.set_own({"lat": 33.0, "lon": -117.0})
        hub.add_radio({"kind": "atc", "text": "one"})
        assert pilot._relay_task is None  # nobody's watching: nothing goes
        await server.say("watchers", {"watchers": 1, "resend": True})
        await until(lambda: {"radio", "frame"} <= set(server.kinds()))
        assert ("radio", {"lines": [{"kind": "atc", "text": "one"}], "all": True}) in server.got
        for i in range(20):
            hub._sent_own = 0.0
            hub.set_own({"lat": 33.0 + i, "lon": -117.0})
            await asyncio.sleep(0.002)
        hub.add_clip("0123456789abcdef", b"RIFF" + bytes(200))
        await until(lambda: ("clip", "0123456789abcdef") in server.got)
        await pilot.live({**FLYING, "phase": "ARRIVAL"}, force=True)
        await pilot.live({"active": False}, force=True)
        await until(lambda: ("status", {"active": False}) in server.got)
        assert len(http) == before and len(server.heads) == 1
        assert pilot._link is None and hub.remote_watchers == 0

    run(scenario)


def test_a_typed_call_is_transmitted_at_once_and_acknowledged():
    async def scenario(server, pilot, hub, http):
        said = []
        pilot.on_call = lambda text, to: said.append((text, to))
        server.hello = {"watchers": 1, "calls": [{"id": "a", "text": "request higher", "to": "atc"}]}
        await pilot.live(FLYING)
        await until(lambda: said)
        await server.say("calls", [{"id": "a", "text": "request higher"}, {"id": "b", "text": "flaps one", "to": "crew"}])
        await until(lambda: ("got", {"ids": ["a", "b"]}) in server.got)
        assert said == [("request higher", "atc"), ("flaps one", "crew")]
        await pilot.live(FLYING)
        assert not any(path == "/v1/live/calls" for _, path in http)  # no polling for them

    run(scenario)


def test_a_lost_connection_comes_back_and_http_fills_in_meanwhile():
    async def scenario(server, pilot, hub, http):
        server.hello = {"watchers": 1}
        await pilot.live(FLYING)
        await until(lambda: pilot._link.up)
        server.refuse = "503 Service Unavailable"
        server.sockets[-1].writer.close()
        await until(lambda: not pilot._link.up)
        http.clear()
        hub.add_radio({"kind": "atc", "text": "while it was down"})
        await until(lambda: ("POST", "/v1/live/radio") in http)
        hub._sent_own = 0.0
        hub.set_own({"lat": 33.0, "lon": -117.0})  # the next position is a second away: this one isn't a request
        await until(lambda: pilot._relay_task.done())
        assert ("PUT", "/v1/live/frame") not in http
        pilot._link._lost -= livelink.BLIP_S  # down for longer: positions go over HTTP too
        hub._sent_own = 0.0
        hub.set_own({"lat": 33.1, "lon": -117.0})
        await until(lambda: ("PUT", "/v1/live/frame") in http)
        server.refuse = None
        await until(lambda: pilot._link.up)
        assert len(server.sockets) == 2

    run(scenario)


def test_an_older_server_is_spoken_to_over_http():
    async def scenario(server, pilot, hub, http):
        server.refuse = "404 Not Found"
        for _ in range(5):
            await pilot.live(FLYING, force=True)
            await asyncio.sleep(0.05)
        assert len(server.heads) == 1  # and not asked again and again
        assert ("PUT", "/v1/live") in http
        pilot._account.watchers = 1
        hub.watching(1)
        hub.add_radio({"kind": "atc", "text": "one"})
        await until(lambda: ("POST", "/v1/live/radio") in http)

    run(scenario)


def test_a_connection_gone_quiet_is_dropped(monkeypatch):
    monkeypatch.setattr(livelink, "PING_EVERY_S", 0.02)
    monkeypatch.setattr(livelink, "QUIET_S", 0.1)

    async def scenario(server, pilot, hub, http):
        await pilot.live(FLYING)
        await until(lambda: pilot._link.up)
        await asyncio.sleep(0.3)
        assert len(server.sockets) == 1  # answered pings keep it

        async def mute(text: str) -> None:
            return None

        server.sockets[-1].send = mute  # it answers no more, without a word
        await until(lambda: len(server.sockets) == 2)

    run(scenario)


def test_signed_out_or_companion_off_closes_it():
    async def scenario(server, pilot, hub, http):
        await pilot.live(FLYING)
        await until(lambda: pilot._link.up)
        pilot.cfg().account.companion = False
        await pilot.live(FLYING)
        assert pilot._link is None
        server.refuse = "401 Unauthorized"
        pilot.cfg().account.companion = True
        await pilot.live(FLYING)
        await until(lambda: pilot._link._task.done())
        assert len(server.heads) == 2  # refused: not tried again, HTTP finds out

    run(scenario)


def test_masking_is_its_own_inverse():
    for n in (0, 1, 3, 4, 5, 70_000):
        data = bytes(i % 251 for i in range(n))
        mask = b"\x01\x80\xff\x00"
        assert _masked(data, mask) == bytes(c ^ mask[i & 3] for i, c in enumerate(data))
    assert OP_BINARY == 2
