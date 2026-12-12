"""The optional account's client, against a fake server: sign in, sync the logbook, sign out, delete."""

from dataclasses import replace

import pytest

from localtc.account import LOCAL_ONLY, Account, AccountError, TokenStore
from localtc.logbook import FlightRecord, Logbook


class MemoryStore(TokenStore):
    def __init__(self) -> None:
        super().__init__()
        self._keyring = lambda: None  # never the real credential store in tests


class FakeServer:
    """Just enough of server/ to exercise the client."""

    def __init__(self) -> None:
        self.flights: dict[str, dict] = {}
        self.replays: dict[str, bytes] = {}
        self.shares: dict[str, dict] = {}  # slug -> {kind, ref, body, image}
        self.tokens = {"good-token"}
        self.requests: list[tuple[str, str, dict | None, dict]] = []

    def __call__(self, method: str, url: str, body: dict | None, headers: dict) -> tuple[int, object]:
        path = url.split("https://api.test", 1)[1]
        self.requests.append((method, path, body, headers))
        authed = headers.get("Authorization", "").removeprefix("Bearer ") in self.tokens
        if path == "/v1/auth/start":
            return 202, {"message": "Check your email."}
        if path == "/v1/auth/finish":
            if body["code"] != "123456":
                return 401, {"error": "That code is wrong or has expired."}
            return 200, {"token": "good-token", "user": {"email": body["email"]}}
        if not authed:
            return 401, {"error": "Sign in again."}
        if path == "/v1/flights" and method == "POST":
            for f in body["flights"]:
                # summaries, nothing else; the metrics only with Stats and metrics on
                assert set(f) == set(FlightRecord.__dataclass_fields__) - set(LOCAL_ONLY) - ({"metrics"} if not body["stats"] else set())
                self.flights[f["id"]] = f
            return 200, {"accepted": [f["id"] for f in body["flights"]]}
        if path == "/v1/auth/logout":
            self.tokens.discard("good-token")
            return 200, {}
        if path == "/v1/me" and method == "DELETE":
            if body["email"] != "pilot@example.com":
                return 400, {"error": "Type the account's email address to confirm."}
            self.flights.clear()
            return 200, {}
        if path == "/v1/live":
            return 200, {"watchers": 0}
        if path in ("/v1/live/frame", "/v1/live/calls"):
            calls, self.calls = getattr(self, "calls", []), []  # handed over once
            return 200, {"watchers": 1, "calls": calls}
        if path.startswith("/v1/flights/") and path.endswith("/replay"):
            flight = path.split("/")[3]
            if flight not in self.flights:
                return 404, {"error": "Sync the flight's logbook line first."}
            if method == "PUT":
                assert isinstance(body, bytes)
                self.replays[flight] = body
                return 200, {"ok": True}
            if method == "DELETE" and self.replays.pop(flight, None) is not None:
                return 200, {"ok": True}
            return 404, {"error": "No replay for this flight."}
        if path == "/v1/shares" and method == "POST":
            if body["kind"] == "flight" and body["ref"] not in self.flights:
                return 404, {"error": "Sync the flight's logbook line first."}
            slug = next((s for s, v in self.shares.items() if (v["kind"], v["ref"]) == (body["kind"], body.get("ref", body.get("label")))),
                        f"Slug{len(self.shares):06d}")
            self.shares[slug] = {"kind": body["kind"], "ref": body.get("ref", body.get("label")), "body": body, "image": None}
            return 200, {"slug": slug, "url": f"https://localtc.tech/f/{slug}", "card": {"kind": body["kind"]}}
        if path.startswith("/v1/shares/"):
            slug = path.split("/")[3]
            if slug not in self.shares:
                return 404, {"error": "No such share."}
            if method == "PUT":
                assert isinstance(body, bytes) and body[:4] == b"\x89PNG"
                self.shares[slug]["image"] = body
            else:
                del self.shares[slug]
            return 200, {"ok": True}
        if path.startswith("/v1/wrapped?"):
            return 200, {"query": path.partition("?")[2], "flights": len(self.flights), "slides": []}
        if path == "/v1/support":
            return 200, {"message": "Sent. Thanks!"}
        return 404, {"error": "no"}


def record(i: int) -> FlightRecord:
    return FlightRecord(id=f"f{i}", started_at=f"2026-09-{10 + i:02d}T10:00:00Z", ended_at=f"2026-09-{10 + i:02d}T12:00:00Z",
                        origin="KSAN", destination="KPHX", air_min=60.0, landed=True)


@pytest.fixture
def setup(tmp_path):
    book = Logbook(tmp_path / "logbook.db")
    server = FakeServer()
    return Account("https://api.test", store=MemoryStore(), transport=server, logbook=book), server, book


def test_nothing_is_sent_until_signed_in(setup):
    account, server, book = setup
    book.add(record(1))
    assert not account.signed_in
    assert account.live({"active": True}) is False
    with pytest.raises(AccountError):
        account.sync()
    assert server.requests == []


def sign_in(account: Account) -> None:
    account.start("pilot@example.com")
    account.finish("pilot@example.com", "123456", "PC")


def test_a_wrong_code_is_said_plainly(setup):
    account, _, _ = setup
    account.start("pilot@example.com")
    with pytest.raises(AccountError, match="wrong or has expired"):
        account.finish("pilot@example.com", "000000", "PC")
    assert not account.signed_in


def test_sign_in_and_sync_uploads_each_flight_once(setup):
    account, server, book = setup
    for i in range(1, 4):
        book.add(record(i))
    sign_in(account)
    assert account.signed_in and account.email == "pilot@example.com"
    assert account.sync().uploaded == 3
    assert set(server.flights) == {"f1", "f2", "f3"}
    book.add(record(4))
    assert account.sync().uploaded == 1
    assert account.sync().uploaded == 0


def test_metrics_go_only_with_stats_on_and_the_server_is_told_either_way(setup):
    account, server, book = setup
    book.add(replace(record(1), metrics='{"north_lat":54.5}'))
    sign_in(account)
    account.sync()
    assert "metrics" not in server.flights["f1"] and server.requests[-1][2]["stats"] is False
    book.add(replace(record(2), metrics='{"north_lat":12.0}'))
    account.sync(stats=True)
    assert server.flights["f2"]["metrics"] == '{"north_lat":12.0}'
    account.sync()  # nothing new: the server still hears that it's off
    assert server.requests[-1][2] == {"flights": [], "stats": False}


def test_a_token_revoked_on_the_website_signs_out_here(setup):
    account, server, book = setup
    sign_in(account)
    server.tokens.clear()
    book.add(record(1))
    with pytest.raises(AccountError):
        account.sync()
    assert not account.signed_in


def test_signing_out_makes_every_flight_local_again(setup):
    account, _, book = setup
    book.add(record(1))
    sign_in(account)
    account.sync()
    account.logout()
    assert not account.signed_in and len(book.unsynced()) == 1


def test_deleting_the_account_keeps_the_local_logbook(setup):
    account, server, book = setup
    book.add(record(1))
    sign_in(account)
    account.sync()
    with pytest.raises(AccountError):
        account.delete_account("someone@else.com")
    account.delete_account("pilot@example.com")
    assert server.flights == {} and not account.signed_in
    assert [f.id for f in book.flights()] == ["f1"]


def test_the_companion_gets_changes_not_a_stream(setup):
    account, server, _ = setup
    sign_in(account)
    status = {"active": True, "phase": "CRUISE"}
    assert account.live(status, now=100.0)
    assert not account.live(status, now=108.0)  # nothing changed
    assert not account.live({**status, "phase": "ARRIVAL"}, now=101.0)  # too soon
    assert account.live({**status, "phase": "ARRIVAL"}, now=101.0, force=True)  # a handoff: at once
    assert not account.live({**status, "phase": "ARRIVAL"}, now=160.0)  # nobody's watching: once a minute does
    assert account.live({**status, "phase": "ARRIVAL"}, now=161.0)  # the heartbeat: is a phone watching?
    live = [r for r in server.requests if r[1] == "/v1/live"]
    assert len(live) == 3 and all("lat" not in r[2] for r in live)


def test_the_miles_to_go_counting_down_isnt_an_update_nobody_sees(setup):
    """They changed every 7 or 8 seconds in the cruise: 450 requests an hour with nobody watching."""
    account, server, _ = setup
    sign_in(account)
    status = {"active": True, "phase": "CRUISE"}

    def hour(start: float) -> int:
        return sum(account.live({**status, "ete": {"nm": 4000 - int(s / 7.5), "min": 500 - s // 60}}, now=start + s)
                   for s in range(3600))

    assert hour(10_000.0) == 60
    account._relayed = lambda data: None
    account.watchers = 1
    assert hour(20_000.0) > 400  # somebody's watching: the miles as they go
    account.watchers = 0
    assert account.live({**status, "ete": None, "phase": "ARRIVAL"}, now=30_000.0)
    assert account.live({**status, "ete": None, "phase": "LANDED"}, now=30_005.0)  # what changed still goes at once


def test_a_call_handed_over_twice_is_said_once(setup):
    account, _, _ = setup
    call = {"id": "a", "text": "request higher", "to": "atc"}
    assert account.take_in([call]) == ["a"] and account.take_in([call, {"id": "b", "text": "roger"}]) == ["a", "b"]
    assert account.take_calls() == [("request higher", "atc"), ("roger", "atc")]


def test_calls_typed_on_the_phone_or_website_come_with_the_relays_answers(setup):
    """A radio call typed away from the PC's Wi-Fi waits on the server; it comes back with the next live update (or
    the poll while somebody watches), once each."""
    account, server, _ = setup
    sign_in(account)
    server.calls = [{"id": "1", "text": "  Los Angeles Center, ACA795, request higher ", "at": 0}, {"id": "2", "text": ""},
                    {"id": "4", "text": "how much fuel do we have", "to": "crew"}]
    account.frame(own={"lat": 33.0, "lon": -117.0})
    assert account.take_calls() == [("Los Angeles Center, ACA795, request higher", "atc"),
                                    ("how much fuel do we have", "crew")]  # the copilot's, on the intercom
    assert account.take_calls() == []
    server.calls = [{"id": "3", "text": "radio check"}]
    account.poll_calls()
    assert account.watchers == 1 and account.take_calls() == [("radio check", "atc")]


def test_support_messages_need_the_account(setup):
    account, server, _ = setup
    with pytest.raises(AccountError, match="Sign in"):
        account.support({"kind": "bug", "message": "Tower cleared me onto the wrong runway."})
    assert server.requests == []
    sign_in(account)
    assert account.support({"kind": "bug", "message": "Tower cleared me onto the wrong runway."}) == "Sent. Thanks!"
    method, path, body, headers = server.requests[-1]
    assert (method, path) == ("POST", "/v1/support") and headers["Authorization"] == "Bearer good-token"
    assert "email" not in body  # the server answers the account's own address


def test_a_replay_goes_up_only_when_asked_and_its_path_never_does(setup):
    account, server, book = setup
    book.add(record(1))
    book.mark_replay("f1", None)
    with pytest.raises(AccountError):
        account.upload_replay("f1", b"\x1f\x8b")  # signed out: nothing goes anywhere
    sign_in(account)
    account.sync()
    assert "recording" not in server.flights["f1"]  # where the recording is stays on this computer
    account.upload_replay("f1", b"\x1f\x8bgz")
    assert server.replays == {"f1": b"\x1f\x8bgz"}
    account.delete_replay("f1")
    assert server.replays == {}
