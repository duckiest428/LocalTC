"""LocalTC provider for the official Sign in with ChatGPT plan usage flow."""
import argparse
import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from localtc.config import data_dir
from localtc.llm.cloud import CLOUD_TOKENS, CloudBackend, CloudError, Provider, Route, extract_json, system_prompt

AUTH = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
TOKEN = AUTH + "/api/accounts/oauth/token"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
MODEL = "gpt-6-luna"
PROVIDER = Provider("chatgpt-plan", "ChatGPT plan", RESOURCE, (MODEL,), key="none")
LOCK = threading.Lock()
PROFILE = "chatgpt-plan.dpapi"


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
        raise RuntimeError("Windows could not access this user's ChatGPT credentials.")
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
    return json.loads(protect(profile_path().read_text(encoding="ascii"), decrypt=True))


def credentials(old, tokens):
    scopes = tokens.get("scope", old.get("scope", ""))
    if not {"resource.invoke", PLAN_SCOPE} <= set(scopes.split()):
        raise RuntimeError("The ChatGPT account did not grant plan usage.")
    return {**old, "scope": scopes, "access_token": tokens["access_token"],
            "refresh_token": tokens.get("refresh_token") or old["refresh_token"],
            "expires_at": time.time() + float(tokens["expires_in"])}


# Use Node's native public-key verification against OpenAI's JWKS at login.
VERIFY_ID = """
const crypto = require('node:crypto');
const fs = require('node:fs');
const {token, keys, client, nonce, issuer} = JSON.parse(fs.readFileSync(0, 'utf8'));
const [h, p, s, ...extra] = token.split('.');
const parse = v => JSON.parse(Buffer.from(v, 'base64url'));
const header = parse(h);
const claims = parse(p);
const key = keys.find(k => k.kid === header.kid && k.kty === 'RSA' &&
    (!k.use || k.use === 'sig') && (!k.alg || k.alg === 'RS256'));
if (extra.length || header.alg !== 'RS256' || !key ||
    !crypto.verify('RSA-SHA256', Buffer.from(h + '.' + p), crypto.createPublicKey({key, format: 'jwk'}),
                   Buffer.from(s, 'base64url')) ||
    claims.iss !== issuer || ![claims.aud].flat().includes(client) ||
    (Array.isArray(claims.aud) && claims.aud.length > 1 && claims.azp !== client) ||
    (claims.azp && claims.azp !== client) ||
    typeof claims.exp !== 'number' || claims.exp <= Date.now() / 1000 ||
    claims.nonce !== nonce || typeof claims.sub !== 'string' || !claims.sub) process.exit(1);
process.stdout.write(JSON.stringify(claims.sub));
"""


def identity(token, client, nonce):
    keys = read_json(AUTH + "/.well-known/jwks.json")["keys"]
    result = subprocess.run(["node.exe", "-e", VERIFY_ID], text=True, encoding="ascii", capture_output=True, timeout=10,
                            input=json.dumps(dict(token=token, keys=keys, client=client, nonce=nonce, issuer=AUTH)))
    if result.returncode:
        raise RuntimeError("OpenAI ID token verification failed.")
    return json.loads(result.stdout)


def sign_in():
    host_path = data_dir() / "chatgpt-plan-host.txt"
    if not host_path.exists():
        atomic_write(host_path, uuid.uuid4().urn)
    host = host_path.read_text(encoding="ascii").strip()
    previous = load_profile() if profile_path().exists() else None
    client = previous["client_id"] if previous else "dynamic_agent_client"
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    callback = {}

    class Callback(BaseHTTPRequestHandler):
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
        else:
            params["agent_name_hint"] = "LocalTC"
        if not webbrowser.open(AUTH + "/api/accounts/authorize?" + urllib.parse.urlencode(params)):
            raise RuntimeError("Could not open your browser for ChatGPT sign-in.")
        print("Finish ChatGPT sign-in and approve plan usage in your browser.", flush=True)
        server.timeout = 1
        deadline = time.monotonic() + 300
        while not callback and time.monotonic() < deadline:
            server.handle_request()
    if "code" not in callback or "error" in callback:
        raise RuntimeError("ChatGPT sign-in was cancelled or timed out.")
    issued = callback.get("client_id", client)
    if (previous and issued != client) or not issued.startswith("oaiapp_"):
        raise RuntimeError("OpenAI did not return the expected client registration.")
    tokens = read_json(TOKEN, form=dict(grant_type="authorization_code", client_id=issued, code=callback["code"],
                                        code_verifier=verifier, redirect_uri=redirect, resource=RESOURCE))
    subject = identity(tokens["id_token"], issued, nonce)
    if previous and previous["subject"] != subject:
        raise RuntimeError("The signed-in account differs from the stored account.")
    profile = credentials(dict(client_id=issued, subject=subject, id_token=tokens["id_token"]), tokens)
    catalog = read_json(RESOURCE + "/models", access=profile["access_token"])
    if not any(item.get("slug") == MODEL for item in catalog["models"]):
        raise RuntimeError("GPT-6 Luna is unavailable in this ChatGPT account's model list.")
    save_profile(profile)
    print("ChatGPT plan connected. Restart LocalTC to use GPT-6 Luna.")


class Session:
    """Shared credentials for ATC and crew, including refresh-token rotation."""

    def __init__(self):
        self.profile = load_profile()

    def access(self, deadline):
        with LOCK:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            if time.time() + 45 >= self.profile["expires_at"]:
                old = self.profile
                tokens = read_json(TOKEN, timeout=remaining,
                                   form=dict(grant_type="refresh_token", client_id=old["client_id"],
                                             refresh_token=old["refresh_token"], resource=RESOURCE))
                updated = credentials(old, tokens)
                # Retain the verified sign-in ID token as the account hint.
                self.profile = updated
                save_profile(updated)
            return self.profile["access_token"]


class ChatGPTBackend(CloudBackend):
    def __init__(self, session, effort, fallback=None):
        super().__init__([Route(PROVIDER, MODEL)], fallback=fallback)
        self.session = session
        self.effort = effort
        self.model = MODEL

    def _ask(self, route, request, timeout_s):
        deadline = time.monotonic() + timeout_s
        body = dict(model=route.model, store=False, stream=True,
                    reasoning={"effort": self.effort},
                    instructions=system_prompt(request),
                    input=[{"role": role, "content": text} for role, text in request.messages],
                    max_output_tokens=max(CLOUD_TOKENS, request.max_tokens))
        try:
            access = self.session.access(deadline)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            with open_request(RESOURCE + "/responses", payload=body, access=access, timeout=remaining) as response:
                return read_completed(response, deadline)
        except urllib.error.HTTPError as exc:
            kind = {401: "auth", 403: "auth", 404: "model", 429: "limit"}.get(exc.code, "down")
            raise CloudError(kind, f"ChatGPT plan HTTP {exc.code}") from None
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            timed_out = isinstance(getattr(exc, "reason", exc), TimeoutError)
            raise CloudError("timeout" if timed_out else "down", "timeout" if timed_out else "ChatGPT plan unreachable") from None
        except (ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
            raise CloudError("garbled", "ChatGPT plan response or credentials could not be read") from None


def read_completed(response, deadline):
    for line in response:
        if time.monotonic() >= deadline:
            raise TimeoutError
        if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
            continue
        event = json.loads(line[5:])
        if event.get("type") == "response.completed":
            output = event["response"]["output"]
            text = "".join(piece["text"] for item in output if item.get("type") == "message"
                           for piece in item["content"] if piece.get("type") == "output_text")
            if found := extract_json(text):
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
            sign_in()
        else:
            old = load_profile()
            with open_request(AUTH + "/api/accounts/oauth/revoke", form=dict(
                    token=old["refresh_token"], token_type_hint="refresh_token", client_id=old["client_id"])):
                pass
            profile_path().unlink()
            print("ChatGPT plan disconnected. Restart LocalTC to return to its configured cloud providers.")
    except urllib.error.HTTPError as exc:
        parser.exit(1, f"OpenAI sign-in or session request returned HTTP {exc.code}.\n")
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        # Never print exception text for malformed payloads or subprocess failures.
        detail = str(exc) if type(exc) is RuntimeError else type(exc).__name__
        parser.exit(1, f"ChatGPT plan setup failed. {detail}\n")


if __name__ == "__main__":
    main()
