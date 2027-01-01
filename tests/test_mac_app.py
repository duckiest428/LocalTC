"""LocalTC.app (tools/build_mac_app.py): run from inside it nothing in it is written to, its updates replace it whole, and
macOS gives the microphone and the keys to it. Nothing here builds the app: that's the builder's own check."""

import hashlib
import json
import os
import plistlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import types
from pathlib import Path

import pytest

from localtc import components, discord_rpc, folders, macapp, ui, update
from localtc.stt import permissions
from localtc.ui.updates import Updates

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_mac_app  # noqa: E402
import make_icons  # noqa: E402

mac = pytest.mark.skipif(sys.platform != "darwin", reason="macOS' own tools")


def _program(at: Path) -> None:
    at.write_bytes(Path("/usr/bin/true").read_bytes())
    at.chmod(0o755)


def app_at(folder: Path, version: str = "1.0.0", *, sign: bool = False) -> Path:
    """A LocalTC.app with a program in it that does nothing."""
    app = folder / "LocalTC.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Resources" / "app" / "src").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(build_mac_app.info(version)))
    (app / "Contents" / "Resources" / "app" / "pyproject.toml").write_text("", encoding="utf-8")
    if sign:
        _program(app / "Contents" / "MacOS" / "LocalTC")
        subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True, capture_output=True)
    return app


@pytest.fixture
def in_app(tmp_path, monkeypatch):
    app = app_at(tmp_path / "Applications")
    for module in (update, permissions):
        monkeypatch.setattr(module, "mac_app", lambda of=None: app)
    monkeypatch.setattr(update, "updates_dir", lambda: tmp_path / "updates")
    (tmp_path / "updates").mkdir()
    return app


def release(**more) -> update.Release:
    return update.Release(**{"version": "9.0.0", "zip_url": "https://x/z", "sums_url": "https://x/s", "mac_url": "https://x/mac",
                             "mac_sums_url": "https://x/macsums", "notes": "", "page": "", **more})


def test_the_app_is_found_from_a_file_in_it_and_a_checkout_has_none(tmp_path):
    app = app_at(tmp_path)
    assert folders.mac_app(app / "Contents" / "Resources" / "app" / "src" / "localtc" / "folders.py") == app.resolve()
    assert folders.mac_app() is None
    (tmp_path / "Some.app").mkdir()  # a folder only named like one
    assert folders.mac_app(tmp_path / "Some.app" / "src" / "x.py") is None


def test_run_from_the_app_it_works_in_its_data_folder(tmp_path, monkeypatch):
    """The recordings went beside the code: in the app that can't be written, and breaks its signature where it can."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LOCALTC_CONFIG", raising=False)
    monkeypatch.setattr(folders, "mac_app", lambda of=None: tmp_path / "LocalTC.app")
    monkeypatch.setattr(folders, "data_dir", lambda: tmp_path / "data")
    try:
        ui.use_project_folder()
        assert Path.cwd() == (tmp_path / "data").resolve()
        assert Path(os.environ["LOCALTC_CONFIG"]) == ROOT / "config" / "localtc.toml"
    finally:
        os.environ.pop("LOCALTC_CONFIG", None)


def test_the_launcher_opens_the_app_or_runs_a_command(monkeypatch):
    ran = []
    monkeypatch.setattr(ui, "use_project_folder", lambda: None)
    monkeypatch.setattr(ui, "main", lambda: ran.append("app") or 0)
    monkeypatch.setattr("localtc.cli.main", lambda args: ran.append(args) or 0)
    for argv in (["LocalTC"], ["LocalTC", "-psn_0_12345"], ["LocalTC", "--version"]):
        monkeypatch.setattr(sys, "argv", argv)
        assert macapp.main() == 0
    assert ran == ["app", "app", ["--version"]]


def test_macos_is_told_about_localtc_not_the_terminal(in_app, monkeypatch):
    monkeypatch.setenv("TERM_PROGRAM", "Apple_Terminal")
    assert permissions.host() == "LocalTC"


def test_the_microphone_is_asked_for_by_the_app_only(monkeypatch):
    """An app that doesn't say what the microphone is for (a Terminal's Python) is ended by macOS for asking."""
    monkeypatch.setattr(permissions, "mac_app", lambda: None)
    monkeypatch.setattr(permissions, "microphone", lambda: "unknown")
    monkeypatch.setattr(permissions, "_capture_device", lambda: pytest.fail("asked"))
    assert permissions.ask_microphone() == "unknown"
    info = build_mac_app.info("1.0.0")
    assert info["NSMicrophoneUsageDescription"] and info["NSLocalNetworkUsageDescription"]


def test_an_app_that_can_be_replaced_updates_itself(in_app, monkeypatch):
    assert update.can_apply() == (True, "")
    ok, why = update.can_apply(release=release(mac_url=""))
    assert not ok and "no Mac app" in why
    monkeypatch.setattr(update.os, "access", lambda *a, **k: False)  # opened from the disk image
    ok, why = update.can_apply()
    assert not ok and "Applications" in why


def test_the_page_offers_no_download_a_release_doesnt_have(in_app):
    updates = Updates(lambda: "notify", lambda *a: None, lambda: False)
    updates.release = release(mac_url="")
    assert not updates.view()["can_apply"]
    updates.release = release()
    assert updates.view()["can_apply"]


def test_a_releases_mac_files_are_read():
    names = ["LocalTC-9.0.0.zip", "SHA256SUMS", "LocalTC-9.0.0-mac.zip", "SHA256SUMS-mac"]
    data = {"tag_name": "v9.0.0", "assets": [{"name": n, "browser_download_url": f"https://x/{n}"} for n in names]}
    found = update.parse_release(data)
    assert found.mac_url.endswith("-mac.zip") and found.mac_sums_url.endswith("SHA256SUMS-mac")
    assert found.zip_url.endswith("LocalTC-9.0.0.zip") and found.sums_url.endswith("SHA256SUMS")


def _zipped(app: Path, out: Path) -> bytes:
    subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app), str(out)], check=True)
    return out.read_bytes()


@mac
def test_an_update_is_checked_before_its_kept(tmp_path, in_app):
    data = _zipped(app_at(tmp_path / "new", "9.0.0", sign=True), tmp_path / "new.zip")

    def fetch(url: str, body: bytes = data) -> bytes:
        return f"{hashlib.sha256(data).hexdigest()}  LocalTC-9.0.0-mac.zip\n".encode() if url.endswith("macsums") else body

    payload = update.download(release(), fetch=fetch)
    assert payload.name == "LocalTC.app" and os.access(payload / "Contents" / "MacOS" / "LocalTC", os.X_OK)
    assert update.staged() == ("9.0.0", payload)
    with pytest.raises(ValueError, match="corrupt"):
        update.download(release(), fetch=lambda url: fetch(url, data + b"x"))


@mac
def test_an_update_changed_after_signing_or_of_another_version_is_refused(tmp_path, in_app):
    app = app_at(tmp_path / "new", "9.0.0", sign=True)
    with pytest.raises(ValueError, match="not 8.0.0"):
        update.check_app(app, "8.0.0", in_app)
    update.check_app(app, "9.0.0", in_app)
    (app / "Contents" / "Resources" / "app" / "pyproject.toml").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="signature is broken"):
        update.check_app(app, "9.0.0", in_app)


@mac
def test_a_signed_apps_update_must_be_its_developers(tmp_path, in_app, monkeypatch):
    app = app_at(tmp_path / "new", "9.0.0", sign=True)
    monkeypatch.setattr(update, "signed_by", lambda a: "TEAM123456" if a == in_app else "")
    with pytest.raises(ValueError, match="same developer"):
        update.check_app(app, "9.0.0", in_app)


def _swap(tmp_path: Path, payload: Path, app: Path) -> str:
    """The script run for an app that closes after a second."""
    closing = subprocess.Popen(["sleep", "1"])
    threading.Thread(target=closing.wait).start()  # (reaped, or its number stays taken)
    script = tmp_path / "apply.sh"
    script.write_text(update.apply_script_app(payload, app, closing.pid, relaunch=False), encoding="utf-8")
    subprocess.run(["/bin/sh", str(script)], check=True, timeout=30)
    return (tmp_path / "updates" / "apply.log").read_text(encoding="utf-8")


def _version(app: Path) -> str:
    return plistlib.loads((app / "Contents" / "Info.plist").read_bytes())["LocalTCVersion"]


@mac
def test_the_new_app_takes_the_old_ones_place_once_it_has_closed(tmp_path, in_app):
    kept = tmp_path / "updates" / "9.0.0"
    payload = app_at(kept / "tree", "9.0.0")
    (kept / "ready").write_text("9.0.0", encoding="utf-8")
    assert "installed" in _swap(tmp_path, payload, in_app)
    assert _version(in_app) == "9.0.0" and not kept.exists()
    assert [p.name for p in in_app.parent.iterdir()] == ["LocalTC.app"]


@mac
def test_an_update_that_cant_be_copied_leaves_the_app_as_it_was(tmp_path, in_app):
    assert "nothing changed" in _swap(tmp_path, tmp_path / "updates" / "gone" / "LocalTC.app", in_app)
    assert _version(in_app) == "1.0.0"
    assert [p.name for p in in_app.parent.iterdir()] == ["LocalTC.app"]


@mac
def test_discord_on_a_mac_is_a_socket(monkeypatch):
    folder = tempfile.mkdtemp(dir="/tmp")  # (a socket's path may be 104 characters long)
    try:
        monkeypatch.setenv("TMPDIR", folder)
        assert discord_rpc._open_pipe() is None
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(f"{folder}/discord-ipc-1")
        server.listen(1)
        pipe = discord_rpc._open_pipe()
        peer, _ = server.accept()
        discord_rpc._send(pipe, discord_rpc.HANDSHAKE, {"v": 1})
        op, size = struct.unpack("<II", peer.recv(8))
        assert op == discord_rpc.HANDSHAKE and json.loads(peer.recv(size)) == {"v": 1}
        discord_rpc._send(types.SimpleNamespace(write=peer.sendall, flush=lambda: None), discord_rpc.FRAME, {"evt": "READY"})
        assert discord_rpc._receive(pipe) == {"evt": "READY"}
        pipe.close()
        assert peer.recv(1) == b""  # closed for Discord too
        peer.close()
        server.close()
    finally:
        shutil.rmtree(folder)


def test_ollama_is_offered_on_a_mac_and_found_in_homebrews_folder(monkeypatch):
    parts = {c.id: c for c in components.status(platform="darwin", gpu="")}
    assert parts["ollama"].supported and not parts["gpu"].supported and not parts["webview2"].supported
    monkeypatch.setattr(components.sys, "platform", "darwin")
    monkeypatch.setattr(components.shutil, "which", lambda name: None)
    monkeypatch.setattr(Path, "is_file", lambda self: self.as_posix() == "/opt/homebrew/bin/ollama")
    assert components.ollama_exe().as_posix() == "/opt/homebrew/bin/ollama"


@mac
def test_ollamas_app_is_kept_only_if_ollama_signed_it(tmp_path, monkeypatch):
    made = tmp_path / "made" / "Ollama.app" / "Contents"
    (made / "MacOS").mkdir(parents=True)
    _program(made / "MacOS" / "Ollama")
    (made / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "Ollama", "CFBundleIdentifier": "x.y"}))
    subprocess.run(["codesign", "--force", "--sign", "-", str(made.parent)], check=True, capture_output=True)
    downloads = tmp_path / "downloads"
    downloads.mkdir()

    def download(url, name, what, say):
        _zipped(made.parent, downloads / name)
        return downloads / name

    monkeypatch.setattr(components, "_download", download)
    with pytest.raises(RuntimeError, match="isn't signed by Ollama"):
        components._ollama_mac_app(lambda *a: None, (tmp_path / "Applications",))
    assert not (tmp_path / "Applications").exists() and not list(downloads.iterdir())


def test_the_icon_has_every_size_and_is_the_one_kept():
    kept = (ROOT / "install" / "localtc.icns").read_bytes()
    assert kept[:4] == b"icns" and struct.unpack(">I", kept[4:8])[0] == len(kept)
    assert {b"ic07", b"ic08", b"ic09", b"ic10", b"ic11", b"ic12", b"ic13", b"ic14"} <= set(re.findall(rb"ic[01]\d", kept))
    assert make_icons.png(make_icons.render(64), 64)[:4] == b"\x89PNG"


def test_the_version_a_mac_shows_is_numbers_only():
    info = build_mac_app.info("0.7.0-rc1")
    assert info["CFBundleShortVersionString"] == "0.7.0" and info["LocalTCVersion"] == "0.7.0-rc1"
