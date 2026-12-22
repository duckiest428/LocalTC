"""Opt-in subscription routing and the desktop account lifecycle without a real ChatGPT account."""

import asyncio
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from localtc import app
from localtc.atc_core.llm import LlmRequest
from localtc.config import CHATGPT_SERVICE, Config, load_config
from localtc.llm import chatgpt_plan as plan, cloud
from localtc.ui.controller import AppController
from localtc.ui.server import AppServer, HttpError


@pytest.fixture
def profile(tmp_path, monkeypatch):
    path = tmp_path / "chatgpt.dpapi"
    monkeypatch.setattr(plan, "supported", lambda: True)
    monkeypatch.setattr(plan, "profile_path", lambda: path)
    monkeypatch.setattr(plan, "protect", lambda text, **kwargs: text)
    plan.save_profile({"id_token": "identity", "client_id": "client", "scope": f"resource.invoke {plan.PLAN_SCOPE}",
                       "access_token": "access", "refresh_token": "refresh", "expires_at": time.time() + 3600})
    return path


def test_saved_sign_in_does_not_override_existing_settings(profile, tmp_path, monkeypatch):
    settings = tmp_path / "settings.toml"
    settings.write_text("[cloud]\nenabled = true\n", encoding="utf-8")
    monkeypatch.setenv("LOCALTC_SETTINGS", str(settings))
    monkeypatch.setattr(app, "cloud_keys", lambda: SimpleNamespace(all=lambda: {"mistral": "test-key"}))
    monkeypatch.setattr(cloud, "discover", lambda routes: routes)
    cfg = load_config(settings=settings)
    assert CHATGPT_SERVICE in cfg.cloud.disabled
    assert type(asyncio.run(app.cloud_model(cfg, None))) is cloud.CloudBackend

    controller = AppController(cfg, plan_path=tmp_path / "plan.json")
    asyncio.run(controller.api_save_settings({"settings": {"cloud": {"disabled": ["groq"]}}}))
    cfg = load_config(settings=settings)
    assert cfg.cloud.disabled == ["groq"]
    backend = asyncio.run(app.cloud_model(cfg, None))
    assert isinstance(backend, plan.ChatGPTBackend)
    assert backend.effort == "none"
    assert [r.provider.id for r in backend.routes] == [CHATGPT_SERVICE] + ["mistral"] * len(cloud.BY_ID["mistral"].models)
    assert app.copilot_model(cfg, backend).session is backend.session
    assert app.copilot_model(cfg, backend).effort == "low"
    assert app.cabin_model(cfg, backend).session is backend.session


def test_chosen_subscription_uses_configured_local_fallback_when_missing(profile, monkeypatch):
    profile.unlink()
    cfg = Config()
    cfg.cloud.order = [CHATGPT_SERVICE]
    cfg.cloud.disabled = ["custom"]
    cfg.cloud.local_fallback = cfg.llm.enabled = True
    fallback = object()
    local = AsyncMock(return_value=fallback)
    monkeypatch.setattr(app, "local_model", local)
    monkeypatch.setattr(app, "cloud_keys", lambda: pytest.fail("Should not read API keys with no API-key routes enabled"))
    assert asyncio.run(app.cloud_model(cfg, None)) is fallback
    local.assert_awaited_once_with(cfg, None, behind_cloud=True)


def test_subscription_and_api_key_services_share_fallback_order(profile, monkeypatch):
    monkeypatch.setattr(app, "cloud_keys", lambda: SimpleNamespace(all=lambda: {"mistral": "test-key"}))
    monkeypatch.setattr(cloud, "discover", lambda routes: routes)
    cfg = Config()
    cfg.cloud.order = ["mistral", CHATGPT_SERVICE, "groq"]
    cfg.cloud.models = {"mistral": [cloud.BY_ID["mistral"].models[0]]}
    cfg.cloud.disabled = ["groq"]
    attempted = []

    def api_key_request(self, route, request, timeout_s):
        attempted.append(route.provider.id)
        raise cloud.CloudError("limit", "test rate limit")

    def subscription_request(url, **kwargs):
        attempted.append(CHATGPT_SERVICE)
        output = [{"type": "message", "content": [{"type": "output_text", "text": '{"ok": true}'}]}]
        return nullcontext([b"data: " + json.dumps({"type": "response.completed", "response": {"output": output}}).encode()])

    monkeypatch.setattr(cloud.CloudBackend, "_ask", api_key_request)
    monkeypatch.setattr(plan, "open_request", subscription_request)
    backend = asyncio.run(app.cloud_model(cfg, None))
    crew = app.copilot_model(cfg, backend)
    request = LlmRequest("test", "Test", (("user", "Test"),), {"type": "object"})
    assert json.loads(crew.complete(request, timeout_s=10).text) == {"ok": True}
    assert attempted == ["mistral", CHATGPT_SERVICE]
    assert [r.provider.id for r in backend.routes] == ["mistral", CHATGPT_SERVICE]


def test_migrate_exclusive_selection_without_enabling_fallbacks(tmp_path):
    settings = tmp_path / "settings.toml"
    settings.write_text('[cloud]\nenabled = true\nbackend = "chatgpt"\n', encoding="utf-8")
    cfg = load_config(settings=settings)
    assert app.cloud_service_order(cfg) == [CHATGPT_SERVICE]


@pytest.mark.parametrize(("effort", "reasoning"), [("high", {"effort": "high"}), ("model", None)])
def test_test_connection_uses_saved_model_and_effort(profile, tmp_path, monkeypatch, effort, reasoning):
    requests = []

    def respond(url, **request):
        requests.append((url, request))
        output = [{"type": "message", "content": [{"type": "output_text", "text": '{"ok": true}'}]}]
        event = {"type": "response.completed", "response": {"output": output}}
        return nullcontext([b"data: " + json.dumps(event).encode()])

    monkeypatch.setattr(plan, "open_request", respond)
    cfg = Config()
    cfg.cloud.chatgpt_model = "subscription-test-model"
    cfg.cloud.chatgpt_atc_effort = cfg.cloud.chatgpt_crew_effort = effort
    controller = AppController(cfg, plan_path=tmp_path / "plan.json")
    result = asyncio.run(controller.api_chatgpt_test({}))["results"][0]
    assert result["ok"]
    assert len(requests) == 1
    url, request = requests[0]
    assert url == plan.RESOURCE + "/responses"
    assert request["payload"]["input"] == [{"role": "user", "content": 'Answer {"ok": true}'}]
    assert request["payload"]["model"] == "subscription-test-model"
    assert request["payload"].get("reasoning") == reasoning
    assert request["payload"]["stream"] is True and request["payload"]["store"] is False
    assert "max_output_tokens" not in request["payload"]  # not taken on this route (OpenAI's "Preview limitations")
    assert result["route"].startswith("ATC and crew")
    assert "access" not in result


def test_connection_checks_both_saved_efforts_when_they_differ(profile, tmp_path, monkeypatch):
    attempts = []

    def respond(url, *, payload, **request):
        attempts.append((payload["model"], payload["reasoning"]["effort"]))
        output = [{"type": "message", "content": [{"type": "output_text", "text": '{"ok": true}'}]}]
        event = {"type": "response.completed", "response": {"output": output}}
        return nullcontext([b"data: " + json.dumps(event).encode()])

    monkeypatch.setattr(plan, "open_request", respond)
    cfg = Config()
    cfg.cloud.chatgpt_model = "test-model"
    cfg.cloud.chatgpt_atc_effort = "low"
    cfg.cloud.chatgpt_crew_effort = "high"
    controller = AppController(cfg, plan_path=tmp_path / "plan.json")
    results = asyncio.run(controller.api_chatgpt_test({}))["results"]
    assert attempts == [("test-model", "low"), ("test-model", "high")]
    assert [(r["route"].split(" · ")[0], r["ok"]) for r in results] == [("ATC", True), ("Crew", True)]


def test_saved_subscription_model_is_shared_but_atc_and_crew_have_separate_efforts(profile, tmp_path, monkeypatch):
    settings = tmp_path / "settings.toml"
    monkeypatch.setenv("LOCALTC_SETTINGS", str(settings))
    monkeypatch.setattr(cloud, "discover", lambda routes: routes)
    controller = AppController(Config(), plan_path=tmp_path / "plan.json")
    changes = {"disabled": ["custom", *Config().cloud.order], "chatgpt_model": "new-model",
               "chatgpt_atc_effort": "minimal", "chatgpt_crew_effort": "medium"}
    asyncio.run(controller.api_save_settings({"settings": {"cloud": changes}}))
    cfg = load_config(settings=settings)
    backend = asyncio.run(app.cloud_model(cfg, None))
    crew = app.copilot_model(cfg, backend)
    assert backend.effort == "minimal"
    assert crew.effort == app.cabin_model(cfg, backend).effort == app.crew_cloud_model(cfg, backend).effort == "medium"
    assert backend.routes[0].model == crew.routes[0].model == "new-model"
    with pytest.raises(HttpError, match="setting not valid"):
        asyncio.run(controller.api_save_settings({"settings": {"cloud": {"chatgpt_model": "  "}}}))


@pytest.mark.parametrize(("legacy", "expected"), [("localtc", ("none", "low")), ("high", ("high", "high"))])
def test_single_effort_migrates_for_both_roles(tmp_path, legacy, expected):
    settings = tmp_path / "settings.toml"
    settings.write_text(f'[cloud]\nchatgpt_effort = "{legacy}"\n', encoding="utf-8")
    cfg = load_config(settings=settings)
    assert (cfg.cloud.chatgpt_atc_effort, cfg.cloud.chatgpt_crew_effort) == expected


def test_model_catalog_lists_only_selectable_models(profile, tmp_path, monkeypatch):
    def read(url, *, access, timeout):
        assert url == plan.RESOURCE + "/models" and access == "access"
        return {"models": [{"slug": "hidden", "visibility": "hidden"},
                           {"slug": "new-model", "visibility": "list", "display_name": "New model"},
                           {"slug": "new-model", "visibility": "list", "display_name": "Duplicate"},
                           {"slug": "another", "visibility": "list"}]}

    monkeypatch.setattr(plan, "read_json", read)
    controller = AppController(Config(), plan_path=tmp_path / "plan.json")
    assert asyncio.run(controller.api_chatgpt_models({})) == {
        "models": [{"slug": "new-model", "label": "New model"}, {"slug": "another", "label": "another"}]}


def test_refresh_rotation_and_disconnect_apply_to_all_flight_sessions(profile, monkeypatch):
    old = plan.load_profile()
    plan.save_profile({**old, "expires_at": 0})
    atc, crew = plan.Session(), plan.Session()
    requests = []

    def refresh(url, *, form, timeout):
        requests.append(form["refresh_token"])
        return {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600}

    monkeypatch.setattr(plan, "read_json", refresh)
    assert atc.access(time.monotonic() + 5) == crew.access(time.monotonic() + 5) == "new-access"
    assert requests == ["refresh"]
    assert plan.load_profile()["refresh_token"] == "new-refresh"

    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(plan, "open_request", offline)
    assert not plan.sign_out()
    assert not profile.exists()
    plan.save_profile({**old, "id_token": "new-id"})
    with pytest.raises(plan.SignInError, match="connection changed"):
        crew.access(time.monotonic() + 5)


def test_cancel_sign_in_and_keep_status_free_of_credentials(profile, tmp_path, monkeypatch):
    profile.unlink()

    def wait_for_cancel(cancel):
        assert cancel.wait(5)

    monkeypatch.setattr(plan, "sign_in", wait_for_cancel)
    controller = AppController(Config(), plan_path=tmp_path / "plan.json")

    async def run():
        assert await controller.api_chatgpt_status({}) == {"state": "disconnected", "detail": ""}
        assert (await controller.api_chatgpt_action({"action": "sign-in"}))["state"] == "signing-in"
        with pytest.raises(HttpError, match="still running"):
            await controller.api_chatgpt_action({"action": "sign-in"})
        assert (await controller.api_chatgpt_action({"action": "cancel"}))["state"] == "cancelling"
        await controller._chatgpt_signin
        assert await controller.api_chatgpt_status({}) == {"state": "disconnected", "detail": "ChatGPT sign-in cancelled."}

    asyncio.run(run())


def test_browser_callback_persists_only_verified_sign_in(profile, tmp_path, monkeypatch):
    profile.unlink()
    monkeypatch.setattr(plan, "data_dir", lambda: tmp_path)
    callback = []
    params = {}

    def open_browser(url):
        params.update(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))

        def visit():
            query = urllib.parse.urlencode({"state": params["state"], "code": "code", "client_id": "oaiapp_test"})
            with urllib.request.urlopen(params["redirect_uri"] + "?" + query, timeout=5) as response:
                callback.append(response.status)

        worker = threading.Thread(target=visit, daemon=True)
        worker.start()
        workers.append(worker)
        return True

    def exchange(url, *, form):
        assert url == plan.TOKEN
        assert form["code"] == "code" and form["client_id"] == "oaiapp_test"
        assert form["redirect_uri"] == params["redirect_uri"]
        return {"id_token": "verified", "access_token": "access", "refresh_token": "refresh", "expires_in": 3600,
                "scope": f"resource.invoke {plan.PLAN_SCOPE}"}

    def verified(token, client, nonce):
        assert (token, client, nonce) == ("verified", "oaiapp_test", params["nonce"])
        return "account"

    workers = []
    monkeypatch.setattr(plan.webbrowser, "open", open_browser)
    monkeypatch.setattr(plan, "read_json", exchange)
    monkeypatch.setattr(plan, "identity", verified)
    plan.sign_in()
    for worker in workers:
        worker.join(5)
    assert callback == [200]
    assert plan.connection_status() == "connected"
    assert plan.load_profile()["subject"] == "account"
    assert CHATGPT_SERVICE in Config().cloud.disabled


def test_revoked_refresh_requires_sign_in_again(profile, monkeypatch):
    plan.save_profile({**plan.load_profile(), "expires_at": 0})

    def reject(url, **kwargs):
        raise urllib.error.HTTPError(url, 400, "invalid_grant", {}, None)

    monkeypatch.setattr(plan, "read_json", reject)
    with pytest.raises(plan.SignInError, match="expired or was revoked"):
        plan.Session().access(time.monotonic() + 5)


def test_chatgpt_account_action_rejects_cross_origin_posts(profile, tmp_path):
    controller = AppController(Config(), plan_path=tmp_path / "plan.json")

    async def run():
        server = AppServer(controller.routes(), controller.stream)
        port = await server.start()
        try:
            for origin, expected in [("https://elsewhere.example", b"403"), (f"http://127.0.0.1:{port}", b"200")]:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                body = b'{"action":"cancel"}'
                writer.write(f"POST /api/cloud/chatgpt HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: {origin}\r\n"
                             f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
                             .encode() + body)
                await writer.drain()
                assert (await reader.readline()).split()[1] == expected
                writer.close()
                await writer.wait_closed()
        finally:
            await server.close()

    asyncio.run(run())


def test_identity_checks_signature_and_nonce(monkeypatch):
    jwt = pytest.importorskip("jwt")
    from cryptography.hazmat.primitives.asymmetric import rsa

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = jwt.PyJWK.from_json(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()), algorithm="RS256")
    monkeypatch.setattr(jwt.PyJWKClient, "get_signing_key_from_jwt", lambda self, token: key)
    claims = {"iss": plan.AUTH, "aud": "client", "exp": time.time() + 60, "nonce": "expected", "sub": "account"}
    token = jwt.encode(claims, private, algorithm="RS256")
    assert plan.identity(token, "client", "expected") == "account"
    with pytest.raises(plan.SignInError, match="verification failed"):
        plan.identity(token, "client", "wrong")
    with pytest.raises(plan.SignInError, match="verification failed"):
        plan.identity(jwt.encode(claims, b"x" * 32, algorithm="HS256"), "client", "expected")


def test_the_streamed_text_is_used_when_the_completed_response_has_no_output():
    lines = [b"data: " + json.dumps(e).encode() for e in (
        {"type": "response.output_text.delta", "delta": '{"ok":'}, {"type": "response.output_text.delta", "delta": " true}"},
        {"type": "response.completed", "response": {"output": []}})]
    assert json.loads(plan.read_completed(lines, time.monotonic() + 5)) == {"ok": True}
