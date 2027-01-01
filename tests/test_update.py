"""Updates from GitHub Releases, without the network: versions, the daily check, checking and unpacking."""

import hashlib
import io
import json
import re
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

from localtc import __version__, update

ROOT = Path(__file__).resolve().parents[1]


def test_one_version_everywhere():
    assert tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"] == __version__
    assert update.changelog_section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), __version__), "CHANGELOG.md needs this version"


@pytest.mark.parametrize(("a", "b"), [("0.2.0", "0.1.9"), ("1.0.0", "0.99.99"), ("0.2.0", "0.2.0-rc1"), ("v0.10.0", "0.9.0")])
def test_newer(a, b):
    assert update.is_newer(a, b) and not update.is_newer(b, a)


def test_nonsense_is_never_newer():
    assert not update.is_newer("latest", "0.1.0")


def zipped(version: str, files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(f"LocalTC-{version}/{name}", text)
    return buf.getvalue()


class FakeGitHub:
    def __init__(self, version: str = "9.0.0", *, corrupt: bool = False) -> None:
        self.zip = zipped(version, {"pyproject.toml": "[project]\n", "src/localtc/__init__.py": ""})
        digest = hashlib.sha256(b"x" if corrupt else self.zip).hexdigest()
        self.sums = f"{digest}  LocalTC-{version}.zip\n{'0' * 64}  LocalTC-Setup.exe\n".encode()
        self.release = {"tag_name": f"v{version}", "body": "- things", "html_url": "https://example/r",
                        "assets": [{"name": f"LocalTC-{version}.zip", "browser_download_url": "zip"},
                                   {"name": "SHA256SUMS", "browser_download_url": "sums"}]}
        self.calls: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        return {"zip": self.zip, "sums": self.sums}.get(url) or json.dumps(self.release).encode()


def test_a_newer_release_is_found_and_asked_for_once_a_day(tmp_path):
    github = FakeGitHub()
    cache = tmp_path / "latest.json"
    found = update.check(fetch=github, cache=cache, now=1000.0)
    assert found is not None and found.version == "9.0.0"
    update.check(fetch=github, cache=cache, now=1000.0 + 3600)
    assert len(github.calls) == 1
    update.check(fetch=github, cache=cache, now=1000.0 + update.CHECK_EVERY_S)
    assert len(github.calls) == 2


def test_offline_is_quiet(tmp_path):
    def offline(url: str) -> bytes:
        raise OSError("no network")

    assert update.check(fetch=offline, cache=tmp_path / "latest.json", now=0.0) is None


def test_the_same_version_is_not_an_update(tmp_path):
    assert update.check(fetch=FakeGitHub(__version__), cache=tmp_path / "l.json", now=0.0) is None


@pytest.mark.parametrize("installed", ["0.4.0", "0.5.0"])
def test_an_older_copy_is_offered_this_version(tmp_path, installed):
    # What the copies out there check against: this version's release, tagged "v" + the version, its zip and sums.
    found = update.check(fetch=FakeGitHub(__version__), cache=tmp_path / "l.json", now=0.0, current=installed)
    assert found is not None and found.version == __version__


def test_a_tag_with_a_capital_v_is_a_version():
    github = FakeGitHub("9.0.0")
    github.release["tag_name"] = "V9.0.0"
    assert update.parse_release(github.release).version == "9.0.0"


def test_a_release_without_its_zip_is_ignored():
    assert update.parse_release({"tag_name": "v9.0.0", "assets": []}) is None


def test_download_checks_the_hash_and_unpacks(tmp_path):
    github = FakeGitHub()
    release = update.parse_release(github.release)
    payload = update.download(release, fetch=github, into=tmp_path)
    assert (payload / "pyproject.toml").is_file()
    assert update.staged(into=tmp_path, current="0.1.0") == ("9.0.0", payload)
    assert update.staged(into=tmp_path, current="9.0.0") is None


def test_a_tampered_download_is_refused(tmp_path):
    github = FakeGitHub(corrupt=True)
    with pytest.raises(ValueError, match="tampered"):
        update.download(update.parse_release(github.release), fetch=github, into=tmp_path)
    assert update.staged(into=tmp_path, current="0.1.0") is None


def test_a_zip_reaching_outside_its_folder_is_refused(tmp_path):
    github = FakeGitHub()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../../evil.txt", "x")
    github.zip = buf.getvalue()
    github.sums = f"{hashlib.sha256(github.zip).hexdigest()}  LocalTC-9.0.0.zip\n".encode()
    with pytest.raises(ValueError, match="unsafe"):
        update.download(update.parse_release(github.release), fetch=github, into=tmp_path)


def test_a_git_checkout_is_not_updated_over(tmp_path):
    (tmp_path / ".git").mkdir()
    ok, why = update.can_apply(tmp_path, platform="win32")
    assert not ok and "git pull" in why
    assert not update.can_apply(tmp_path, platform="darwin")[0]
    assert not update.can_apply(tmp_path, platform="linux")[0]


def test_an_installed_copy_can_be(tmp_path):
    (tmp_path / ".venv").mkdir()
    (tmp_path / "pyproject.toml").write_text("")
    assert update.can_apply(tmp_path, platform="win32") == (True, "")
    assert update.can_apply(tmp_path, platform="linux") == (True, "")
    assert update.can_apply(tmp_path, platform="darwin") == (True, "")
    assert not update.can_apply(tmp_path, platform="freebsd")[0]


def test_a_linux_copy_not_set_up_by_install_sh_is_told_how(tmp_path):
    for platform in ("linux", "darwin"):
        ok, why = update.can_apply(tmp_path, platform=platform)
        assert not ok and "install.sh" in why


@pytest.mark.skipif(sys.platform == "win32", reason="Linux's updater: os.kill(pid, 0) there asks if LocalTC still runs, "
                                                    "on Windows it's a Ctrl+C (Windows has its own, apply_script)")
def test_the_linux_update_mirrors_the_release_and_keeps_the_environment(tmp_path, monkeypatch):
    """The Python that installs an update on Linux, really run: new files in, old ones out, .venv and the
    recordings untouched, the launcher executable again (a zip keeps no modes), the staged folder removed."""
    import subprocess

    monkeypatch.setattr(update, "updates_dir", lambda: tmp_path / "updates")
    root = tmp_path / "LocalTC"
    for rel, text in {"pyproject.toml": "old", "src/localtc/gone.py": "x", "src/localtc/kept.py": "old",
                      ".venv/bin/python": "py", "recordings/a.jsonl": "rec"}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    staged = tmp_path / "updates" / "9.0.0"
    payload = staged / "tree" / "LocalTC-9.0.0"
    for rel, text in {"pyproject.toml": "new", "src/localtc/kept.py": "new", "src/localtc/added.py": "y",
                      "LocalTC": "#!/bin/sh\n", ".venv/should-not-land": "z"}.items():
        (payload / rel).parent.mkdir(parents=True, exist_ok=True)
        (payload / rel).write_text(text)
    (staged / "ready").write_text("9.0.0")
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    script = update.apply_script_posix(payload, root, gone.pid, relaunch=False, reinstall=False)
    subprocess.run([sys.executable, "-I", "-c", script], check=True, timeout=60)
    assert (root / "pyproject.toml").read_text() == "new" and (root / "src/localtc/kept.py").read_text() == "new"
    assert (root / "src/localtc/added.py").exists() and not (root / "src/localtc/gone.py").exists()
    assert (root / ".venv/bin/python").read_text() == "py" and not (root / ".venv/should-not-land").exists()
    assert (root / "recordings/a.jsonl").read_text() == "rec"
    assert (root / "LocalTC").stat().st_mode & 0o111 and not staged.exists()


def test_the_apply_script_keeps_the_environment_and_recordings(tmp_path):
    staged = tmp_path / "updates" / "9.0.0"
    (staged / "tree" / "LocalTC-9.0.0").mkdir(parents=True)
    (staged / "ready").write_text("9.0.0")
    script = update.apply_script(staged / "tree" / "LocalTC-9.0.0", Path("C:/LocalTC"), 1234, relaunch=True)
    assert "Wait-Process -Id 1234" in script and "/MIR" in script
    assert re.search(r"/XD .*\.venv.*recordings", script) and "unins*.*" in script
    assert "localtc-app.exe" in script
    assert f'Remove-Item -Recurse -Force "{staged}"' in script


def test_release_notes_come_from_the_changelog():
    text = "# Changelog\n\n## [1.1.0] - 2026-10-01\n- new\n\n## [1.0.0] - 2026-09-01\n- old\n"
    assert update.changelog_section(text, "1.1.0") == "- new"
    assert update.changelog_section(text, "1.0.0") == "- old"
    assert update.changelog_section(text, "2.0.0") == ""


def test_a_release_carries_only_what_an_install_runs():
    """The release zip (``git archive``) is what the installer and the updater put on the pilot's PC: LocalTC
    and its setup, not the website, the server, the iOS app or the tests. ``.gitattributes`` is an allowlist."""
    import shutil
    import subprocess

    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    entries = sorted({p.split("/")[0] for p in subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()} | {
        ".claude", "wrangler.jsonc", "something-new"})
    out = subprocess.run(["git", "check-attr", "export-ignore", "--", *entries], cwd=ROOT, capture_output=True,
                         text=True, check=True).stdout
    shipped = {line.split(":")[0] for line in out.splitlines() if not line.endswith(": set")}
    assert shipped == {"src", "config", "install", "pyproject.toml", "LICENSE", "README.md", "CHANGELOG.md",
                       "Install LocalTC.cmd", "LocalTC"}


def test_a_new_version_is_said_in_a_popup_of_its_own():
    # Not only in Settings > Updates: a window that opens by itself, in the popups' queue, and a skip that's kept.
    from localtc.config import UiConfig

    static = Path(__file__).resolve().parent.parent / "src" / "localtc" / "ui" / "static"
    page, script = (static / "index.html").read_text(encoding="utf-8"), (static / "app.js").read_text(encoding="utf-8")
    assert 'id="dlg-update"' in page and 'id="up-go"' in page and 'id="up-skip"' in page
    assert re.search(r'ORDER: \[[^\]]*"update"', script) and "UpdatePopup.update(u)" in script
    assert UiConfig().update_skipped == ""


def test_the_release_notes_tell_the_versions_before_a_broken_updater_what_to_do(capsys):
    """0.5.3 and earlier show the GitHub release's text in their update popup, and pressing its button installs nothing:
    the text sends them to the setup, for this version's own file. The CHANGELOG (what's new, after updating) stays as it is."""
    import importlib.util

    root = Path(__file__).parents[1]
    spec = importlib.util.spec_from_file_location("release_tool", root / "tools" / "release.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    tool.notes("v0.5.5")
    out = capsys.readouterr().out
    assert "releases/download/v0.5.5/LocalTC-Setup.exe" in out and "don't press" in out
    assert "don't press" not in update.changelog_section((root / "CHANGELOG.md").read_text(encoding="utf-8"), "0.5.5")
