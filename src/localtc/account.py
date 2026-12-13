"""The optional LocalTC account: sign in, sync the logbook, and feed the companion app.

Nothing here runs unless the pilot signs in (Settings > Account). Without an account LocalTC is
exactly the same, and the logbook is still kept on this computer.

What an account sends to the LocalTC server (``[account] api_url``, a Cloudflare Worker, ``server/``):
- the logbook's summary lines (``logbook.FlightRecord``: airports, times, distance, the landing rate);
- while flying, if the companion app is on: the phase, the frequency tuned and next, and ATC's last line;
- only while a phone is watching away from the PC's network, and if the pilot allows it
  (``[account] companion_remote_map``): the aircraft's position, nearby traffic and the radio log. The
  server passes these to the phone and keeps them in memory only; they're never stored.
- a flight's replay, only when the pilot uploads it from the Logbook or turns on ``[account]
  upload_replays``: the track (thinned to every few seconds) and the radio transcript, stored with the
  flight until either is deleted (``replay.rewatch``).
- a public card, only for a flight (or a Wrapped recap) the pilot shares: a snapshot of the route, the date,
  the numbers and one radio line they picked (``site/cardmodel.js``), and the picture of it this app drew.
  Unsharing, deleting the flight or the account takes it down.
Never audio, recordings or settings. On the same network the phone talks to the PC directly
(``ui/companion.py``) and none of that goes through the server.

There are no passwords. Signing in sends a 6-digit code to the email address; typing it in the app signs
this computer in. The sign-in token that comes back is kept in the system's credential store (Windows
Credential Manager, the macOS Keychain) through ``keyring``, never in a file. Without a credential store the token lasts until LocalTC
closes.
"""

import json
import logging
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from collections import deque
from dataclasses import dataclass
from typing import Any

from localtc import __version__
from localtc.logbook import Logbook

log = logging.getLogger(__name__)

KEYRING_SERVICE = "LocalTC"
BATCH = 100  # flights per upload
LOCAL_ONLY = ("synced_at", "recording", "replay_uploaded_at", "share_url")  # a logbook line's fields that stay on this computer
LIVE_EVERY_S = 5.0  # the companion's status at most this often, except when something changes
LIVE_HEARTBEAT_S = 60.0  # and at least this often while flying: over HTTP, the answer says whether a phone is watching
LIVE_WATCHED_S = 15.0  # ... or this often while somebody watches
LIVE_COUNTING = ("ete",)  # what counts down by itself (the miles and minutes to go): not worth an update nobody sees
SKY_EVERY_S = 10.0  # Live Flights: the shared flight's position at most this often ...
SKY_IDLE_S = 30.0  # ... and this often when it hasn't moved, or flies straight and level in the cruise, where the map moves
# it on by itself (the map drops a flight after 90 s without)
SKY_STEADY = {"hdg": 3, "alt": 200, "gs": 15}  # straight and level: no further than this from what was last sent
# Live Flights: everything the public map is sent of a shared flight (the server drops anything else).
SKY_KEYS = ("callsign", "type", "airline", "from", "to", "from_ll", "to_ll", "route", "fixes", "rules", "phase", "lat", "lon", "alt", "gs", "hdg", "ground",
            "station", "mhz")
SHARING_KEYS = ("live_share", "live_hide_route", "live_hide_name", "live_delay_min", "live_blocked", "live_paused")


class AccountError(Exception):
    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


class TokenStore:
    """Where the sign-in lives between launches: the system credential store, or memory without one."""

    def __init__(self, service: str = KEYRING_SERVICE) -> None:
        self.service = service
        self._memory: dict[str, str] = {}

    def _keyring(self):
        """The system credential store, or None without a usable one (the "null" and "fail" backends
        accept a token and forget it: memory is better than that)."""
        try:
            import keyring

            return keyring if getattr(keyring.get_keyring(), "priority", 1) > 0 else None
        except ImportError:
            return None

    @staticmethod
    def _errors() -> tuple[type[BaseException], ...]:
        """What a credential store raises when it's locked, missing or refuses (backends differ)."""
        try:
            from keyring.errors import KeyringError

            return KeyringError, RuntimeError, OSError
        except ImportError:
            return RuntimeError, OSError

    def get(self, key: str) -> str | None:
        kr = self._keyring()
        if kr is not None:
            try:
                return kr.get_password(self.service, key)
            except self._errors() as exc:
                log.info("Credential store unavailable: %s", exc)
        return self._memory.get(key)

    def set(self, key: str, value: str) -> None:
        kr = self._keyring()
        if kr is not None:
            try:
                kr.set_password(self.service, key, value)
                return
            except self._errors() as exc:
                log.info("Credential store unavailable, keeping the sign-in until LocalTC closes: %s", exc)
        self._memory[key] = value

    def delete(self, key: str) -> None:
        self._memory.pop(key, None)
        kr = self._keyring()
        if kr is not None:
            try:
                kr.delete_password(self.service, key)
            except self._errors():  # not there: nothing to do
                log.debug("No stored %s to delete", key)


Transport = Callable[[str, str, dict | bytes | None, dict[str, str]], tuple[int, Any]]


def _http(method: str, url: str, body: dict | bytes | None, headers: dict[str, str], timeout_s: float = 15.0) -> tuple[int, Any]:
    """JSON both ways; a ``bytes`` body goes as it is: a replay (gzipped) or a card's picture (a PNG)."""
    raw_body = isinstance(body, bytes)
    data = body if raw_body else json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Content-Type": ("image/png" if body[:4] == b"\x89PNG" else "audio/wav" if body[:4] == b"RIFF" else "application/gzip")
        if raw_body else "application/json", "User-Agent": f"LocalTC/{__version__}",
        **headers})
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw) if raw else None
        except ValueError:
            return exc.code, {"error": raw.decode("utf-8", "replace")[:200]}


@dataclass
class SyncResult:
    uploaded: int
    remaining: int


class Account:
    def __init__(self, api_url: str, *, store: TokenStore | None = None, transport: Transport = _http,
                 logbook: Logbook | None = None) -> None:
        self.api_url = api_url.rstrip("/")
        self.store = store or TokenStore()
        self.transport = transport
        self.live_socket = transport is _http  # the live view goes over one connection (livelink.py), except in tests
        self._logbook = logbook
        self.email: str | None = self.store.get("email")
        self.last_sync: str | None = None
        self._live_sent = 0.0
        self._live_last: dict | None = None
        self.watchers = 0  # phones following the flight through the server, as of the last answer
        self.calls: list[str] = []  # radio calls typed on the phone or the website, waiting to be transmitted
        self._call_ids: deque[str] = deque(maxlen=50)  # the calls already taken: one handed over twice is said once
        self.relayed_at = -math.inf  # (monotonic) the server's last answer about the live view
        # Live Flights: the account's sharing choices as the server last said (it's the one that decides), and the
        # shared flight's last heartbeat.
        self.sharing: dict = {"live_share": "off"}
        self.display_name = ""  # the pilot's name on the account, as the server last said
        self._sky_sent = -math.inf
        self._sky_last: dict | None = None
        self.sky_on_map = False  # the last heartbeat put the flight on the map
        self._sky_need_fixes = True  # the route's fixes go with the next heartbeat (the server asks again if it lost them)

    @property
    def logbook(self) -> Logbook:
        if self._logbook is None:
            self._logbook = Logbook()
        return self._logbook

    @property
    def token(self) -> str | None:
        return self.store.get("token")

    @property
    def signed_in(self) -> bool:
        return self.token is not None

    def _call(self, method: str, path: str, body: dict | bytes | None = None, *, auth: bool = True) -> Any:
        headers = {"Authorization": f"Bearer {self.token}"} if auth and self.token else {}
        try:
            status, data = self.transport(method, f"{self.api_url}{path}", body, headers)
        except (OSError, urllib.error.URLError) as exc:
            raise AccountError(f"Can't reach the LocalTC server ({exc}).") from None
        if status == 401 and auth:
            self._forget()  # revoked from the website, or expired: signed out here too
        if status >= 400:
            message = data.get("error") if isinstance(data, dict) else None
            raise AccountError(message or f"The server said {status}.", status)
        return data

    def _forget(self) -> None:
        self.store.delete("token")
        self.store.delete("email")
        self.email = None
        self.sharing, self.sky_on_map, self.display_name = {"live_share": "off"}, False, ""
        self.logbook.forget_sync()  # a different account may sign in next: everything uploads again

    def start(self, email: str) -> str:
        """Email a sign-in code to the address (creating the account the first time)."""
        data = self._call("POST", "/v1/auth/start", {"email": email}, auth=False)
        return (data or {}).get("message", "Check your email for the sign-in code.")

    def finish(self, email: str, code: str, device: str) -> None:
        """Sign this computer in with the code from the email."""
        data = self._call("POST", "/v1/auth/finish", {"email": email, "code": code, "kind": "desktop",
                                                      "device": device}, auth=False)
        if self.email is not None and self.email != data["user"]["email"]:
            self.logbook.forget_sync()
        self.store.set("token", data["token"])
        self.store.set("email", data["user"]["email"])
        self.email = data["user"]["email"]

    def logout(self) -> None:
        try:
            if self.signed_in:
                self._call("POST", "/v1/auth/logout")
        except AccountError as exc:
            log.info("Signing out on the server failed (signed out here anyway): %s", exc)
        self._forget()

    def me(self) -> dict:
        return self._call("GET", "/v1/me")

    def delete_account(self, confirm_email: str) -> None:
        """Deletes the account and every flight synced to it, on the server. The local logbook stays.
        ``confirm_email`` is the account's address, typed again."""
        self._call("DELETE", "/v1/me", {"email": confirm_email})
        self._forget()

    def sync(self, *, stats: bool = False, discord: bool | None = None) -> SyncResult:
        """Upload the flights the server doesn't have yet, a batch at a time. ``stats``: [account] stats, which the
        server is told each time (off, it deletes the metrics it has); only then do the lines carry their metrics."""
        if not self.signed_in:
            raise AccountError("Not signed in.")
        pending = self.logbook.unsynced()
        uploaded = 0
        drop = LOCAL_ONLY if stats else (*LOCAL_ONLY, "metrics")
        extra = {} if discord is None else {"discord": discord}  # whether Discord Rich Presence is on, for the admin panel
        if not pending:
            self._call("POST", "/v1/flights", {"flights": [], "stats": stats, **extra})
        for i in range(0, len(pending), BATCH):
            batch = pending[i:i + BATCH]
            payload = [{k: v for k, v in f.to_dict().items() if k not in drop} for f in batch]
            data = self._call("POST", "/v1/flights", {"flights": payload, "stats": stats, **extra})
            accepted = list((data or {}).get("accepted", []))
            self.logbook.mark_synced(accepted)
            uploaded += len(accepted)
        self.last_sync = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        return SyncResult(uploaded=uploaded, remaining=len(pending) - uploaded)

    def upload_replay(self, flight_id: str, replay: bytes) -> None:
        """A flight's replay (its track and radio transcript, gzipped), for localtc.tech and the phone. Only when
        the pilot asks: one flight's Upload, or the "upload replays" setting."""
        if not self.signed_in:
            raise AccountError("Sign in to your LocalTC account first (Account, in Settings).", 401)
        self._call("PUT", f"/v1/flights/{flight_id}/replay", replay)

    def share(self, body: dict) -> dict:
        """A public link to a flight's card ({kind: "flight", ref, quote, names, replay}) or a Wrapped summary's
        ({kind: "wrapped", period, from, to, tz, label}): {slug, url, card}. Only when the pilot shares."""
        return self._call("POST", "/v1/shares", body)

    def share_image(self, slug: str, png: bytes) -> None:
        """The card's picture, as this app drew it: what a chat app shows when the link is pasted."""
        self._call("PUT", f"/v1/shares/{slug}/image", png)

    def unshare(self, slug: str) -> None:
        self._call("DELETE", f"/v1/shares/{slug}")

    def wrapped(self, query: dict) -> dict:
        """ATC Wrapped for a period, from the synced logbook: {period, from, to, tz, label}."""
        return self._call("GET", f"/v1/wrapped?{urllib.parse.urlencode(query)}")

    def wrapped_timeline(self, period: str, tz: int) -> dict:
        """The flights in every week, month or year with any: {period, periods: [{start, flights, hours}]}."""
        return self._call("GET", f"/v1/wrapped/timeline?{urllib.parse.urlencode({'period': period, 'tz': tz})}")

    def delete_replay(self, flight_id: str) -> None:
        """The replay off the account; the flight's logbook line stays."""
        self._call("DELETE", f"/v1/flights/{flight_id}/replay")

    def live(self, status: dict, *, force: bool = False, now: float | None = None) -> bool:
        """The companion app's view of the flight, when it's due (``live_due``). Each answer says how many phones
        watch remotely."""
        if not self.signed_in or not self.live_due(status, force=force, now=now):
            return False
        data = self._call("PUT", "/v1/live", status)
        self.live_sent(status, now=now)
        self._relayed(data)
        return True

    def live_due(self, status: dict, *, force: bool = False, now: float | None = None) -> bool:
        """Whether the status should go up: when it changes (at most every few seconds, at once when ``force``), and
        as a heartbeat otherwise. With nobody watching, the miles to go counting down isn't a change."""
        since = (time.monotonic() if now is None else now) - self._live_sent
        last = self._live_last or {}
        counting = () if self.watchers else LIVE_COUNTING
        changed = self._live_last is None or any(status.get(k) != last.get(k) for k in {*status, *last} if k not in counting)
        return changed and (force or since >= LIVE_EVERY_S) or since >= (LIVE_WATCHED_S if self.watchers else LIVE_HEARTBEAT_S)

    def live_sent(self, status: dict, *, now: float | None = None) -> None:
        self._live_sent, self._live_last = time.monotonic() if now is None else now, status

    # --- Live Flights: the public map of pilots who chose to share their flight ------------------------------------

    def _sharing_from(self, data: Any) -> dict:
        if isinstance(data, dict):
            self.sharing.update({k: data[k] for k in SHARING_KEYS if k in data})
            if isinstance(data.get("display_name"), str):
                self.display_name = data["display_name"]
        return dict(self.sharing)

    def set_name(self, name: str) -> str:
        """The pilot's name on the account (the dashboard's "display name"): on their shared flights, and the cabin
        crew's welcome. What the server kept."""
        data = self._call("PATCH", "/v1/me", {"display_name": name})
        if isinstance(data, dict) and isinstance(data.get("display_name"), str):
            self.display_name = data["display_name"]
        return self.display_name

    def sharing_choices(self) -> dict:
        """The account's Live Flights choices, from the server: off, flight or always, and what's hidden."""
        return self._sharing_from(self._call("GET", "/v1/me"))

    def set_sharing(self, **fields: Any) -> dict:
        """Change the Live Flights choices (live_share, live_hide_route, live_hide_name, live_delay_min)."""
        body = {k: v for k, v in fields.items() if k in SHARING_KEYS[:4]}
        return self._sharing_from(self._call("PATCH", "/v1/me", body))

    @property
    def sharing_on(self) -> bool:
        return self.sharing.get("live_share") in ("flight", "always") and not self.sharing.get("live_blocked")

    def sky(self, flight: dict, *, now: float | None = None) -> bool:
        """The shared flight on the public map: every SKY_EVERY_S while it moves, every SKY_IDLE_S while it doesn't or
        flies straight and level in the cruise.
        Only SKY_KEYS go. A refusal (sharing turned off on the dashboard, or by an admin) turns it off here too."""
        if not (self.signed_in and self.sharing_on):
            return False
        now = time.monotonic() if now is None else now
        body = {k: flight[k] for k in SKY_KEYS if flight.get(k) is not None and k != "fixes"}
        since = now - self._sky_sent
        owed = self._sky_need_fixes and bool(flight.get("fixes"))  # the server asked for the route: not left waiting
        if since < SKY_EVERY_S or (since < SKY_IDLE_S and (body == self._sky_last or not owed and self._steady(body))):
            return False
        self._sky_sent, self._sky_last = now, dict(body)
        if self._sky_need_fixes and flight.get("fixes"):  # the route's fixes: once, not with every heartbeat
            body["fixes"] = flight["fixes"]
        try:
            data = self._call("PUT", "/v1/sky/flight", body)
        except AccountError as exc:
            if exc.status == 403:
                self.sharing["live_share"] = "off"
                self.sky_on_map = False
            raise
        self.sky_on_map = bool((data or {}).get("ok"))
        self._sky_need_fixes = bool((data or {}).get("need_fixes"))
        if isinstance(data, dict) and data.get("mode") in ("off", "flight", "always"):
            self.sharing["live_share"] = data["mode"]
        return True

    def _steady(self, body: dict) -> bool:
        """Straight and level in the cruise since the last heartbeat, nothing else changed."""
        last = self._sky_last
        if last is None or not self.sky_on_map or body.get("phase") != "cruise" or body.get("ground"):
            return False
        if any(body.get(k) != last.get(k) for k in {*body, *last} - {"lat", "lon", *SKY_STEADY}):
            return False
        try:
            off = {k: abs(body[k] - last[k]) for k in SKY_STEADY}
        except (KeyError, TypeError):
            return False
        off["hdg"] = min(off["hdg"], 360 - off["hdg"])
        return all(off[k] <= most for k, most in SKY_STEADY.items())

    def sky_stop(self, *, ended: bool = False) -> None:
        """The flight off the map now. ``ended``: the flight is over, so "this flight only" ends with it."""
        was = self.sky_on_map
        self.sky_on_map = False
        self._sky_sent, self._sky_last = -math.inf, None
        self._sky_need_fixes = True
        if not self.signed_in or not (was or ended and self.sharing.get("live_share") == "flight"):
            return
        data = self._call("DELETE", "/v1/sky/flight", {"ended": ended})
        if isinstance(data, dict) and data.get("mode") in ("off", "flight", "always"):
            self.sharing["live_share"] = data["mode"]

    def _relayed(self, data: Any) -> None:
        """An answer about the live view: how many watch, and the radio calls waiting (each comes once)."""
        self.watchers = int((data or {}).get("watchers", 0) or 0)
        self.relayed_at = time.monotonic()
        self.take_in((data or {}).get("calls"))

    def take_in(self, calls: Any) -> list[str]:
        """The calls typed on the phone or the website, from the server; each once, however often it's handed over.
        The ids of them all, to tell the server they're here."""
        ids: list[str] = []
        for call in calls or ():
            key = call.get("id") if isinstance(call, dict) else None
            if isinstance(key, str) and key:
                ids.append(key)
                if key in self._call_ids:
                    continue
                self._call_ids.append(key)
            text = call.get("text") if isinstance(call, dict) else None
            if isinstance(text, str) and text.strip():
                if call.get("to") == "efb":  # a command from the phone's EFB, as JSON
                    self.calls.append((text.strip()[:2000], "efb"))
                    continue
                to = call.get("to") if call.get("to") in ("crew", "com2") else "atc"
                self.calls.append((text.strip()[:300], to))
        return ids

    def take_calls(self) -> list[tuple[str, str]]:
        """The calls typed on the phone or the website since last asked, oldest first: (words, "atc" for the radio
        or "crew" for the copilot on the intercom)."""
        calls, self.calls = self.calls, []
        return calls

    def poll_calls(self) -> None:
        """Ask for waiting radio calls (while somebody watches and nothing else has gone up for a moment)."""
        self._relayed(self._call("GET", "/v1/live/calls"))

    def frame(self, *, own: dict | None = None, traffic: list | None = None, trail: list | None = None) -> None:
        """Position, traffic and the path flown so far, for a phone watching through the server. Held in memory
        there, never stored."""
        body = {k: v for k, v in (("own", own), ("traffic", traffic), ("trail", trail)) if v is not None}
        data = self._call("PUT", "/v1/live/frame", body)
        self._relayed(data)

    def clip(self, key: str, wav: bytes) -> None:
        """A transmission's audio (8 kHz WAV) for a phone or the Flight Tracker to play again, under the radio line's
        ``audio`` id. Held in memory there, the last few only, never stored."""
        data = self._call("PUT", f"/v1/live/clip/{key}", wav)
        self._relayed(data)

    def live_map(self, *, route: dict | None = None, zones: dict | None = None, efb: dict | None = None,
                 clear: tuple[str, ...] = ()) -> None:
        """The flight plan's route, the Live Map's ATC zones and the EFB for a phone or the Flight Tracker watching
        through the server. Held in memory there, never stored; ``clear`` names the ones now gone."""
        body: dict = {k: v for k, v in (("route", route), ("zones", zones), ("efb", efb)) if v is not None}
        body.update({k: None for k in clear})
        data = self._call("PUT", "/v1/live/map", body)
        self._relayed(data)

    def radio(self, lines: list[dict]) -> None:
        """Radio log lines for a phone watching through the server. Held in memory there, never stored."""
        data = self._call("POST", "/v1/live/radio", {"lines": lines})
        self._relayed(data)

    def airports(self, airports: list[dict]) -> None:
        """The flight's airports (frequencies, runways, ATIS) for a phone watching through the server."""
        data = self._call("PUT", "/v1/live/airports", {"airports": airports})
        self._relayed(data)

    def support(self, message: dict) -> str:
        """Feedback or a support request, emailed to LocalTC's maintainer. The answer goes to the account's email."""
        if not self.signed_in:
            raise AccountError("Sign in to your LocalTC account first (Account, above).", 401)
        data = self._call("POST", "/v1/support", message)
        return (data or {}).get("message", "Sent. Thanks!")

    def alert(self, alert: dict) -> None:
        """A handoff, clearance, traffic call or emergency, for the phone's banner (and later, push)."""
        self._call("POST", "/v1/live/alert", alert)

    def connect_info(self, lan: list[str], key: str) -> None:
        """Where the phone can reach this PC on the local network, and the key it needs there."""
        self._call("PUT", "/v1/live/connect", {"lan": lan, "key": key})
