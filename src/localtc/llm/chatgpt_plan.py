"""The pilot's own ChatGPT plan answering for ATC and the crew, by OpenAI's published flow for open-source apps on the
user's own computer: developers.openai.com/siwc/token-sharing-open-source ("Sign in with ChatGPT", plan usage). The sign-in
is in the browser, the credentials stay on this PC (encrypted by Windows for this user), and the calls go to the public
Responses API, which takes less on this route than with an API key ("Preview limitations" there: no max_output_tokens)."""
import argparse
import base64
import ctypes
from ctypes import wintypes
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from localtc.config import CHATGPT_DEFAULT_MODEL, CHATGPT_SERVICE, ChatGPTEffort, data_dir
from localtc.llm.cloud import CloudBackend, CloudError, Provider, Route, extract_json, system_prompt

AUTH = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
TOKEN = AUTH + "/api/accounts/oauth/token"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
PROVIDER = Provider(CHATGPT_SERVICE, "ChatGPT subscription", RESOURCE, (CHATGPT_DEFAULT_MODEL,), key="sign-in")
LOCK = threading.Lock()
PROFILE = "chatgpt-plan.dpapi"


class SignInError(RuntimeError):
    """A sign-in or account error whose message can be shown in Settings."""


def supported():
    return sys.platform == "win32"


def profile_path():
    return data_dir() / PROFILE


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(text)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def protect(text, *, decrypt=False):
    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    payload = base64.b64decode(text, validate=True) if decrypt else text.encode("ascii")
    buffer = ctypes.create_string_buffer(payload)
    source, target = Blob(len(payload), ctypes.addressof(buffer)), Blob()
    dpapi = ctypes.WinDLL("crypt32", use_last_error=True)
    operation = dpapi.CryptUnprotectData if decrypt else dpapi.CryptProtectData
    operation.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    operation.restype = wintypes.BOOL
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise SignInError("Windows could not access the saved ChatGPT credentials.")
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes, free.restype = [ctypes.c_void_p], ctypes.c_void_p
    try:
        result = ctypes.string_at(target.data, target.size)
    finally:
        ctypes.memset(target.data, 0, target.size)
        free(target.data)
    return result.decode("ascii") if decrypt else base64.b64encode(result).decode("ascii")


def open_request(url, *, payload=None, form=None, access=None, timeout=15):
    headers = {"Accept": "application/json"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    elif form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urllib.parse.urlencode(form).encode()
    if access:
        headers["Authorization"] = "Bearer " + access
    return urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers), timeout=timeout)


def read_json(url, **kwargs):
    with open_request(url, **kwargs) as response:
        return json.load(response)


def save_profile(profile):
    atomic_write(profile_path(), protect(json.dumps(profile)))


def load_profile():
    profile = json.loads(protect(profile_path().read_text(encoding="ascii"), decrypt=True))
    if not isinstance(profile, dict) or not isinstance(profile.get("scope"), str):
        raise SignInError("The saved ChatGPT connection is unreadable. Disconnect and sign in again.")
    return profile


def credentials(old, tokens):
    scopes = tokens.get("scope", old.get("scope", ""))
    return {**old, "scope": scopes, "access_token": tokens["access_token"],
            "refresh_token": tokens.get("refresh_token") or old.get("refresh_token"),
            "expires_at": time.time() + float(tokens["expires_in"])}


def plan_enabled(profile):
    return {"resource.invoke", PLAN_SCOPE} <= set(profile["scope"].split())


def connection_status():
    if not supported():
        return "unsupported"
    try:
        return "connected" if plan_enabled(load_profile()) else "consent"
    except FileNotFoundError:
        return "disconnected"
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return "unreadable"


def identity(token, client, nonce):
    try:
        import jwt
    except ImportError:
        raise SignInError("The ChatGPT sign-in dependency is missing. Update the LocalTC installation.") from None
    try:
        keys = jwt.PyJWKClient(AUTH + "/.well-known/jwks.json", timeout=10)
        key = keys.get_signing_key_from_jwt(token)
        claims = jwt.decode(token, key.key, algorithms=["RS256"], audience=client, issuer=AUTH,
                            options={"require": ["iss", "aud", "exp", "nonce", "sub"]})
    except jwt.PyJWTError:
        raise SignInError("OpenAI ID token verification failed.") from None
    audience = claims["aud"]
    if (claims.get("azp", client) != client or
            (isinstance(audience, list) and len(audience) > 1 and claims.get("azp") != client) or
            claims["nonce"] != nonce or not claims["sub"]):
        raise SignInError("OpenAI ID token verification failed.")
    return claims["sub"]


def sign_in(cancel: threading.Event | None = None):
    if not supported():
        raise SignInError("ChatGPT subscription is available on Windows.")
    cancel = cancel if cancel is not None else threading.Event()
    host_path = data_dir() / "chatgpt-plan-host.txt"
    if not host_path.exists():
        atomic_write(host_path, uuid.uuid4().urn)
    host = host_path.read_text(encoding="ascii").strip()
    previous = load_profile() if profile_path().exists() else None
    client = previous["client_id"] if previous else "dynamic_agent_client"
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    callback = {}

    class Callback(BaseHTTPRequestHandler):
        timeout = 5  # a browser opens connections ahead and sends nothing on them: the real callback waited behind one

        def log_message(self, *args):
            pass  # The URL contains an authorization code.

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(url.query)
            if url.path != "/auth/callback" or not secrets.compare_digest(query.get("state", [""])[0], state):
                self.send_error(400, "Invalid callback")
                return
            callback.update((key, values[0]) for key, values in query.items())
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"LocalTC received the sign-in response. Return to LocalTC to check the result.")

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        redirect = f"http://127.0.0.1:{server.server_port}/auth/callback"
        params = dict(client_id=client, ext_agent_host_id=host, response_type="code", redirect_uri=redirect,
                      scope=f"openid profile email offline_access resource.invoke {PLAN_SCOPE}", resource=RESOURCE,
                      state=state, nonce=nonce, code_challenge_method="S256",
                      code_challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("="))
        if previous:
            params["id_token_hint"] = previous["id_token"]
            if not plan_enabled(previous):
                params["prompt"] = "consent"
        else:
            params["agent_name_hint"] = "LocalTC"
        if cancel.is_set():
            return
        if not webbrowser.open(AUTH + "/api/accounts/authorize?" + urllib.parse.urlencode(params)):
            raise SignInError("Could not open your browser for ChatGPT sign-in.")
        server.timeout = 1
        deadline = time.monotonic() + 300
        while not callback and not cancel.is_set() and time.monotonic() < deadline:
            server.handle_request()
    if cancel.is_set():
        return
    if "code" not in callback or "error" in callback:
        raise SignInError("ChatGPT sign-in was declined or timed out.")
    issued = callback.get("client_id", client)
    if (previous and issued != client) or not issued.startswith("oaiapp_"):
        raise SignInError("OpenAI did not return the expected client registration.")
    tokens = read_json(TOKEN, form=dict(grant_type="authorization_code", client_id=issued, code=callback["code"],
                                        code_verifier=verifier, redirect_uri=redirect, resource=RESOURCE))
    subject = identity(tokens["id_token"], issued, nonce)
    if previous and previous["subject"] != subject:
        raise SignInError("Disconnect your saved ChatGPT account before connecting a different one.")
    profile = credentials(dict(client_id=issued, subject=subject, id_token=tokens["id_token"]), tokens)
    with LOCK:
        if not cancel.is_set():
            save_profile(profile)


def sign_out():
    with LOCK:
        try:
            old = load_profile()
        except (OSError, ValueError, KeyError, TypeError, SignInError):
            old = {}
        profile_path().unlink(missing_ok=True)
    if old.get("refresh_token"):
        try:
            with open_request(AUTH + "/api/accounts/oauth/revoke", form=dict(
                    token=old["refresh_token"], token_type_hint="refresh_token", client_id=old["client_id"])):
                pass
        except OSError:
            return False  # Local requests have stopped even if OpenAI could not be reached.
    return True


def sign_in_problem(exc):
    if isinstance(exc, SignInError):
        return str(exc)
    if isinstance(exc, FileNotFoundError):
        return "Sign in with ChatGPT in Cloud language models."
    if isinstance(exc, urllib.error.HTTPError):
        return f"OpenAI returned HTTP {exc.code}. Try signing in again."
    if isinstance(exc, urllib.error.URLError):
        return "Could not reach OpenAI. Check your connection and try again."
    return "Could not read the ChatGPT connection. Sign in again in Cloud language models."


class Session:
    """Shared credentials for ATC and crew, including refresh-token rotation."""

    def __init__(self):
        if not supported():
            raise SignInError("ChatGPT subscription is available on Windows.")
        profile = load_profile()
        if not plan_enabled(profile):
            raise SignInError("Enable ChatGPT plan usage in Cloud language models.")
        self.id_token = profile["id_token"]

    def access(self, deadline):
        with LOCK:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            try:
                profile = load_profile()
            except FileNotFoundError:
                raise SignInError("ChatGPT account disconnected in Cloud language models.") from None
            if profile["id_token"] != self.id_token:
                raise SignInError("ChatGPT connection changed. Start a new flight to use it.")
            if not plan_enabled(profile):
                raise SignInError("Enable ChatGPT plan usage in Cloud language models.")
            if time.time() + 45 >= profile["expires_at"]:
                if not profile["refresh_token"]:
                    raise SignInError("ChatGPT session expired. Sign in again in Cloud language models.")
                try:
                    tokens = read_json(TOKEN, timeout=remaining,
                                       form=dict(grant_type="refresh_token", client_id=profile["client_id"],
                                                 refresh_token=profile["refresh_token"], resource=RESOURCE))
                except urllib.error.HTTPError as exc:
                    if exc.code in (400, 401, 403):
                        raise SignInError("ChatGPT session expired or was revoked. Sign in again.") from None
                    raise
                # Retain the verified sign-in ID token as the account hint.
                profile = credentials(profile, tokens)
                save_profile(profile)
                if not plan_enabled(profile):
                    raise SignInError("Enable ChatGPT plan usage in Cloud language models.")
            return profile["access_token"]


def subscription_provider(model: str) -> Provider:
    return replace(PROVIDER, models=(model,))


def available_models(session: Session) -> list[dict[str, str]]:
    """List selectable slugs for the current account using its subscription token."""
    deadline = time.monotonic() + 15
    access = session.access(deadline)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    catalog = read_json(RESOURCE + "/models", access=access, timeout=remaining)["models"]
    if not isinstance(catalog, list):
        raise SignInError("OpenAI returned an unreadable model list.")
    models = {}
    for item in catalog:
        if not isinstance(item, dict) or item.get("visibility") != "list":
            continue
        slug = item.get("slug")
        if not isinstance(slug, str) or not slug:
            continue
        label = item.get("display_name")
        models.setdefault(slug, label if isinstance(label, str) and label else slug)
    return [{"slug": slug, "label": label} for slug, label in models.items()]


class ChatGPTBackend(CloudBackend):
    """The standard provider chain with Responses API routing for the subscription service."""

    def __init__(self, session, effort: ChatGPTEffort, fallback=None, *, routes=None,
                 model: str = CHATGPT_DEFAULT_MODEL):
        super().__init__([Route(subscription_provider(model), model)] if routes is None else routes, fallback=fallback)
        self.session = session
        self.effort = None if effort == "model" else effort

    def _ask(self, route, request, timeout_s):
        if route.provider.id != CHATGPT_SERVICE:
            return super()._ask(route, request, timeout_s)
        deadline = time.monotonic() + timeout_s
        body = dict(model=route.model, store=False, stream=True,
                    instructions=system_prompt(request),
                    input=[{"role": role, "content": text} for role, text in request.messages])
        if self.effort is not None:
            body["reasoning"] = {"effort": self.effort}
        try:
            access = self.session.access(deadline)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            with open_request(RESOURCE + "/responses", payload=body, access=access, timeout=remaining) as response:
                return read_completed(response, deadline)
        except urllib.error.HTTPError as exc:
            kind = {401: "auth", 403: "auth", 404: "model", 429: "limit"}.get(exc.code, "down")
            detail = {"auth": "ChatGPT authorization failed. Sign in again and check plan access.",
                      "model": f"{route.model} is unavailable with this ChatGPT plan.",
                      "limit": "ChatGPT plan limit reached. Check ChatGPT usage settings."}
            if exc.code == 400:
                effort = self.effort if self.effort is not None else "model default"
                raise CloudError("down", f"OpenAI rejected {route.model} with effort {effort} (HTTP 400). "
                                         "Check the model and effort settings.") from None
            raise CloudError(kind, detail.get(kind, f"ChatGPT plan HTTP {exc.code}")) from None
        except SignInError as exc:
            raise CloudError("auth", str(exc)) from None
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            timed_out = isinstance(getattr(exc, "reason", exc), TimeoutError)
            raise CloudError("timeout" if timed_out else "down", "timeout" if timed_out else "ChatGPT plan unreachable") from None
        except (ValueError, KeyError, TypeError, RuntimeError):
            raise CloudError("garbled", "ChatGPT plan response or credentials could not be read") from None


def read_completed(response, deadline):
    said = []  # the text as it streams: used where the completed response comes without its output
    for line in response:
        if time.monotonic() >= deadline:
            raise TimeoutError
        if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
            continue
        event = json.loads(line[5:])
        if event.get("type") == "response.output_text.delta":
            said.append(event.get("delta") or "")
        if event.get("type") == "response.completed":
            output = event["response"].get("output") or []
            text = "".join(piece["text"] for item in output if item.get("type") == "message"
                           for piece in item["content"] if piece.get("type") == "output_text")
            if found := extract_json(text or "".join(said)):
                return found
            raise CloudError("garbled", "ChatGPT plan answer was not JSON")
        if event.get("type") in ("error", "response.failed", "response.incomplete"):
            raise CloudError("down", f"ChatGPT plan returned {event['type']}")
    raise CloudError("down", "ChatGPT plan stream ended without a completed response")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("sign-in", "sign-out"))
    args = parser.parse_args()
    try:
        if args.action == "sign-in":
            print("Finish ChatGPT sign-in in your browser.", flush=True)
            sign_in()
            print("Select ChatGPT subscription in Cloud language models to use it in the next flight.")
        else:
            revoked = sign_out()
            print("ChatGPT disconnected from LocalTC." if revoked else
                  "Removed from LocalTC. To revoke access, remove LocalTC in ChatGPT settings.")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        parser.exit(1, f"{sign_in_problem(exc)}\n")


if __name__ == "__main__":
    main()
