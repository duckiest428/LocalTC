def pytest_addoption(parser):
    parser.addoption("--update-goldens", action="store_true", help="rewrite tests/scenarios/*.golden.txt")


import os

# The app's saved settings (on this machine) must never change what the tests see.
os.environ["LOCALTC_SETTINGS"] = ""
# ... nor the real gates fetched from OpenStreetMap: no network, the scenery's gate names.
os.environ["LOCALTC_REAL_GATES"] = ""
os.environ["LOCALTC_METAR"] = ""
# ... nor the EFB's notes and achievements on this machine: kept nowhere.
os.environ["LOCALTC_EFB_DIR"] = ""


import pytest


@pytest.fixture(autouse=True)
def _whisper_fresh():
    """Each test starts with no Whisper loaded and the graphics card not yet failed (both kept for a run of the app)."""
    from localtc.stt import whisper

    whisper._LOADED.clear()
    whisper._CARD_FAILED = ""
    yield
    whisper._LOADED.clear()
    whisper._CARD_FAILED = ""


@pytest.fixture(autouse=True)
def _copilot_short_words_plain(request, monkeypatch):
    """The copilot's short replies ("Check.", "Asking.") in their one standard wording, so a test reads what it decided
    and not which way it said it; tests/test_personalities.py checks the other ways (marked ``short_ways``)."""
    if request.node.get_closest_marker("short_ways") is None:
        from localtc.crew import personalities

        monkeypatch.setattr(personalities, "SHORT_WAYS", {})
    yield


@pytest.fixture(autouse=True)
def _traffic_faults_raise(request, monkeypatch):
    """The traffic passes over a part of its work that fails, in the app; here a fault is a test's failure (except where
    that itself is tested, marked ``faults_passed_over``)."""
    if request.node.get_closest_marker("faults_passed_over") is None:
        from localtc.traffic.manager import TrafficManager

        monkeypatch.setattr(TrafficManager, "strict", True)
    yield
