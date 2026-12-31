"""Where LocalTC keeps its files on each system, and the move out of macOS's cache folder."""

import sys
import tomllib
from pathlib import Path

import pytest

from localtc import folders


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    return tmp_path


def test_each_system_has_its_folder(home, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert folders.data_dir() == home / ".cache" / "localtc"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert folders.data_dir() == home / "Library" / "Application Support" / "LocalTC"
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(home / "Local"))
    assert folders.data_dir() == home / "Local" / "LocalTC"


def test_on_a_mac_everything_is_in_the_one_folder(home, monkeypatch):
    from localtc.airports import default_cache_dir
    from localtc.console import log_dir
    from localtc.stt.whisper import default_models_dir
    from localtc.tts.voices import default_voices_dir

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / "elsewhere"))
    assert [d.relative_to(folders.data_dir()).as_posix() for d in
            (default_cache_dir(), log_dir(), default_models_dir(), default_voices_dir())] == \
        ["airports", "logs", "models", "voices"]


def test_a_macs_old_folder_is_moved_once_and_never_over_a_new_file(home, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    old, new = home / ".cache" / "localtc", folders.data_dir()
    (old / "models").mkdir(parents=True)
    (old / "models" / "a.bin").write_text("m")
    (old / "logbook.db").write_text("flights")
    (old / "settings.toml").write_text("old")
    new.mkdir(parents=True)
    (new / "settings.toml").write_text("new")
    assert folders.bring_over() == ["logbook.db", "models"]
    assert (new / "logbook.db").read_text() == "flights" and (new / "models" / "a.bin").exists()
    assert (new / "settings.toml").read_text() == "new" and (old / "settings.toml").read_text() == "old"
    assert folders.bring_over() == []


def test_nothing_is_moved_on_linux(home, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    (home / ".cache" / "localtc" / "logs").mkdir(parents=True)
    assert folders.bring_over() == [] and (home / ".cache" / "localtc" / "logs").is_dir()


def test_every_spoken_clip_names_a_case():
    """A case renamed left its clip behind, and the test on real Whisper stopped at it."""
    from localtc.llm.eval import load_cases

    cases = {c.name for c in load_cases()}
    clips = Path(__file__).parent / "fixtures" / "voice_clips" / "clips.toml"
    named = {clip["case"] for clip in tomllib.loads(clips.read_text(encoding="utf-8"))["clip"]}
    assert named <= cases, named - cases
