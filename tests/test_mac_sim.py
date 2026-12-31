"""LocalTC on a Mac: the X-Plane that's running (of two installed), Ollama's app, and MSFS's things left out."""

import subprocess
import sys
from pathlib import Path

import pytest

from localtc import app, components, models
from localtc.sim_bridge.xplane import aptdat

ROOT = Path(__file__).resolve().parents[1]


def _xplane(folder: Path) -> Path:
    (folder / aptdat.GLOBAL_APT).parent.mkdir(parents=True)
    (folder / aptdat.GLOBAL_APT).write_text("I\n1100 Version\n99\n", encoding="utf-8")
    return folder


def _processes(monkeypatch, *paths: str) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    out = "\n".join(("/sbin/launchd", *paths, "/usr/bin/ssh")) + "\n"
    monkeypatch.setattr(aptdat.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out))


def test_the_x_plane_running_is_the_one_read(tmp_path, monkeypatch):
    beta = _xplane(tmp_path / "X-Plane 12 Beta")
    _processes(monkeypatch, "/Applications/Plane Maker.app/Contents/MacOS/Plane Maker", f"{beta}{aptdat.MAC_APP}")
    assert aptdat.running_path() == beta


def test_none_running_or_not_a_whole_install_leaves_the_list_to_it(tmp_path, monkeypatch):
    _processes(monkeypatch)
    assert aptdat.running_path() is None
    _processes(monkeypatch, f"{tmp_path}/elsewhere{aptdat.MAC_APP}")  # (no airports in it)
    assert aptdat.running_path() is None


def test_ps_not_answering_isnt_an_error(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")

    def late(*a, **k):
        raise subprocess.TimeoutExpired("ps", 5)

    monkeypatch.setattr(aptdat.subprocess, "run", late)
    assert aptdat.running_path() is None


def test_elsewhere_no_process_is_looked_for(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(aptdat.subprocess, "run", lambda *a, **k: pytest.fail("ps on Windows"))
    assert aptdat.running_path() is None


def test_ollamas_mac_app_is_found_without_its_command(tmp_path, monkeypatch):
    exe = tmp_path / "Applications" / "Ollama.app" / "Contents" / "Resources" / "ollama"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(components.shutil, "which", lambda name: None)
    monkeypatch.setattr(components.Path, "home", lambda: tmp_path)
    found = components.ollama_exe()
    assert found is not None and found.name == "ollama" and "Ollama.app" in str(found)


def test_only_this_macs_ollama_is_started(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert app._local_ollama("http://127.0.0.1:11434") and not app._local_ollama("http://192.168.1.9:11434")
    monkeypatch.setattr(sys, "platform", "linux")
    assert not app._local_ollama("http://127.0.0.1:11434")


def test_the_computer_is_named_by_its_chip_on_a_mac_only(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert models._mac_chip() == ""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(models.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="Apple M4 Max\n"))
    assert models._mac_chip() == "Apple M4 Max"


def test_what_only_msfs_has_isnt_shown_on_a_mac():
    js = (ROOT / "src/localtc/ui/static/app.js").read_text(encoding="utf-8")
    css = (ROOT / "src/localtc/ui/static/app.css").read_text(encoding="utf-8")
    assert ".mac .msfs-only { display: none !important; }" in css
    for part in ('card msfs-only" data-section="crew"', 'card msfs-only" data-section="traffic"',
                 'msfs-only"><input type="checkbox" id="s-taxi-ribbon"', 'msfs-only"><input type="checkbox" id="s-sim-panel"',
                 'msfs-only">Simulator<select id="s-sim"'):
        assert part in js, part
    assert js.count('id !== "traffic" || !onMac()') == 2  # nor its page in Settings, nor its step in the setup guide
