"""The app's one connection to the account server for a flight (``GET /v1/live/desktop``, server/src/live.ts).

Everything the companion app and the website's Flight Tracker show goes up over it as ``{"type", "data"}``, and the
server says at once when somebody starts or stops watching and hands over the calls they type. It's one request to the
server for the whole flight, where each update used to be one (one a second while somebody watched).

It never matters whether it's there: while it isn't (an older server, a network that blocks WebSockets, between two
connections) ``up`` is False and the caller sends the same over HTTP (ui/pilot.py).
"""

import asyncio
import json
import logging
import random
import ssl
import time
from collections.abc import Callable
from typing import Any

from localtc.ground.ws import WebSocket, WebSocketClosed

log = logging.getLogger(__name__)

PING_EVERY_S = 25.0  # a quiet connection is kept open, and one that went without a word is noticed
QUIET_S = 60.0  # nothing back from the server for this long (two pings): the connection is gone
RENEW_S = 2 * 3600.0  # connected afresh this often, so a sign-in revoked on the website ends here too
RETRY_S, RETRY_MAX_S = 2.0, 300.0  # tried again after this, doubled each time up to the most
UNSUPPORTED_RETRY_S = 1800.0  # a server without it (or a network that won't carry it): asked again now and then
BLIP_S = 10.0  # a connection lost this short a while ago is about to be back
SEND_TIMEOUT_S = 10.0


class LiveLink:
    def __init__(self, api_url: str, token: Callable[[], str | None], on_message: Callable[[str, Any], None]) -> None:
        self.url = api_url.rstrip("/")
        self.token = token
        self.on_message = on_message
        self._ws: WebSocket | None = None
        self._task: asyncio.Task | None = None
        self._heard = 0.0
        self._lost = -RETRY_MAX_S  # (monotonic) when the last working connection went
        self.connections = 0

    @property
    def up(self) -> bool:
        return self._ws is not None

    @property
    def blip(self) -> bool:
        """Down, but only just: positions can wait for it, the next one is a second away."""
        return self._ws is None and time.monotonic() - self._lost < BLIP_S

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def close(self) -> None:
        """Closed for good; what was already sent still goes out."""
        task, self._task = self._task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def send(self, kind: str, data: Any) -> bool:
        """One message up. False when it couldn't go: send it another way."""
        return await self._send(json.dumps({"type": kind, "data": data}))

    async def send_clip(self, key: str, wav: bytes) -> bool:
        return await self._send(key.encode("ascii") + wav)

    async def _send(self, message: str | bytes) -> bool:
        ws = self._ws
        if ws is None:
            return False
        try:
            await asyncio.wait_for(ws.send(message), SEND_TIMEOUT_S)
            return True
        except (WebSocketClosed, OSError, TimeoutError) as exc:
            log.debug("Live link: couldn't send (%s)", exc)
            ws.writer.close()  # the reader notices, and connects again
            if self._ws is ws:
                self._ws, self._lost = None, time.monotonic()
            return False

    async def _run(self) -> None:
        wait = RETRY_S
        while True:
            began = time.monotonic()
            try:
                await self._connection()
            except WebSocketClosed as exc:
                log.debug("Live link: %s", exc)
                if exc.status in (401, 403):
                    return  # signed out: the next update over HTTP finds out, and signs out here
                if exc.status is not None and 400 <= exc.status < 500 and exc.status != 429:
                    wait = UNSUPPORTED_RETRY_S
            except (OSError, TimeoutError, ssl.SSLError, ValueError) as exc:
                log.debug("Live link: can't connect (%s)", exc)
            if self._lost >= began and self._lost - began > QUIET_S:
                wait = RETRY_S  # it worked for a while: start again from the shortest
            await asyncio.sleep(wait * random.uniform(0.5, 1.5))  # not every app at once after the server restarts
            wait = min(wait * 2, RETRY_MAX_S)

    async def _connection(self) -> None:
        token = self.token()
        if not token:
            raise WebSocketClosed("signed out", 401)
        secure, _, rest = self.url.partition("://")
        host, _, base = rest.partition("/")
        name, _, port = host.partition(":")
        tls = secure == "https"
        context = await asyncio.to_thread(ssl.create_default_context) if tls else None
        ws = await WebSocket.connect(name, int(port or (443 if tls else 80)), timeout_s=15.0, ssl=context,
                                     path=f"{'/' + base if base else ''}/v1/live/desktop",
                                     headers={"Authorization": f"Bearer {token}", "User-Agent": _agent()})
        pinging = None
        try:
            self._heard = time.monotonic()
            pinging = asyncio.get_running_loop().create_task(self._keep(ws, time.monotonic() + RENEW_S))
            while True:
                text = await ws.receive()
                self._heard = time.monotonic()
                if text != "pong":
                    self._take(ws, text)
        finally:
            if pinging is not None:
                pinging.cancel()
            if self._ws is ws:
                self._ws, self._lost = None, time.monotonic()
            ws.writer.close()

    def _take(self, ws: WebSocket, text: str) -> None:
        try:
            message = json.loads(text)
            kind, data = message["type"], message.get("data")
        except (ValueError, KeyError, TypeError, AttributeError):
            return
        if kind == "hello":
            self._ws = ws
            self.connections += 1
            log.debug("Live link: connected")
        elif kind == "error":
            log.info("Live link: the server refused an update: %s", data)
            return
        try:
            self.on_message(kind, data)
        except Exception:  # whatever it was, the connection carries on
            log.exception("Live link: a message from the server failed")

    async def _keep(self, ws: WebSocket, until: float) -> None:
        """Pings, and an end to a connection that answers no more (or is due a fresh one)."""
        try:
            while time.monotonic() < until:
                await asyncio.sleep(PING_EVERY_S)
                if time.monotonic() - self._heard > QUIET_S:
                    break
                await asyncio.wait_for(ws.send("ping"), SEND_TIMEOUT_S)
        except (WebSocketClosed, OSError, TimeoutError) as exc:
            log.debug("Live link: the ping failed (%s)", exc)
        ws.writer.close()


def _agent() -> str:
    from localtc import __version__

    return f"LocalTC/{__version__}"
