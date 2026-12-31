"""LocalTC beside X-Plane on a Mac: Whisper on the Apple GPU (the CPU when that fails), and the least load."""

import asyncio
import re
from pathlib import Path

import numpy as np
import pytest

from localtc import app, models
from localtc.config import load_config, save_settings
from localtc.stt import whisper

ROOT = Path(__file__).resolve().parents[1]
CALL = np.zeros(3 * whisper.SAMPLE_RATE, dtype=np.float32)


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """A Mac's Whisper with no model behind it: what was loaded where, and a GPU that fails when it's told to."""
    import faster_whisper

    made, fail = [], {"load": "", "hear": ""}

    class Model:
        hf_tokenizer = None

        def __init__(self, path, device, compute_type):
            made.append((device, compute_type))
            self.device = device
            if device == "mps" and fail["load"]:
                raise ValueError(fail["load"])

        def transcribe(self, audio, **_):
            if self.device == "mps" and fail["hear"]:
                raise RuntimeError(fail["hear"])
            return iter(()), None

    monkeypatch.setattr(faster_whisper, "WhisperModel", Model)
    monkeypatch.setattr(whisper, "_CARD_FAILED", "")
    monkeypatch.setattr(whisper, "metal_available", lambda: True)
    monkeypatch.setattr(whisper, "light_pc", lambda: False)
    (tmp_path / "faster-whisper-base.en").mkdir()
    (tmp_path / "faster-whisper-base.en" / "model.bin").write_bytes(b"")
    return tmp_path, made, fail


def _transcriber(folder):
    return whisper.WhisperTranscriber("auto", device="metal", models_dir=folder)


def test_the_apple_gpu_is_only_used_when_its_chosen(monkeypatch):
    monkeypatch.setattr(whisper, "_CARD_FAILED", "")
    monkeypatch.setattr(whisper, "cuda_available", lambda: False)
    monkeypatch.setattr(whisper, "light_pc", lambda: False)
    monkeypatch.setattr(whisper, "metal_available", lambda: True)
    assert whisper.choose("auto", "auto") == whisper.Choice("base.en", "cpu", "int8")
    assert whisper.choose("auto", "metal") == whisper.Choice("base.en", "mps", "float16")
    monkeypatch.setattr(whisper, "metal_available", lambda: False)  # a settings file taken to a PC, or an Intel Mac
    assert whisper.choose("auto", "metal") == whisper.Choice("base.en", "cpu", "int8")


def test_a_call_is_heard_on_the_apple_gpu(mac):
    folder, made, _ = mac
    w = _transcriber(folder)
    asyncio.run(app.warm_whisper(w))
    w.transcribe(CALL)
    assert made == [("mps", "float16")] and w.choice.device == "mps"


@pytest.mark.parametrize("when", ["load", "hear"])
def test_the_cpu_hears_the_call_when_the_apple_gpu_fails(mac, when):
    folder, made, fail = mac
    fail[when] = "Metal: command buffer failed"
    w = _transcriber(folder)
    asyncio.run(app.warm_whisper(w))
    assert made == [("mps", "float16"), ("cpu", "int8")] and w.choice.device == "cpu"
    assert "command buffer" in whisper.card_failed()
    assert _transcriber(folder).choice.device == "cpu"  # not tried again in this run


def test_it_fails_mid_flight_and_the_same_call_is_heard(mac):
    folder, made, fail = mac
    w = _transcriber(folder)
    w.transcribe(CALL)
    fail["hear"] = "out of memory"
    assert w.transcribe(CALL).text == "" and w.choice.device == "cpu"


def test_the_least_load_is_kept_and_needs_no_kokoro_and_no_ollama(tmp_path):
    saved = tmp_path / "settings.toml"
    cfg = load_config(ROOT / "config" / "localtc.toml", settings=None)
    cfg.tts.provider = "library"
    models.apply_profile(cfg, models.profile("least"))
    assert cfg.tts.light and not cfg.llm.enabled and cfg.voice.device == "auto"
    assert [p.id for p in app.voice_chain(cfg, object()).providers] == ["piper"]
    assert not {"llm", "kokoro"} & {s.kind for s in models.status(cfg)}
    save_settings(cfg, path=saved, base=load_config(ROOT / "config" / "localtc.toml", settings=None))
    again = load_config(ROOT / "config" / "localtc.toml", settings=saved)
    assert again.tts.light and not again.llm.enabled
    models.apply_profile(again, models.profile("balanced"))
    assert not again.tts.light


def test_no_computer_is_recommended_the_least_load_by_itself():
    for hw in (models.Hardware("darwin", 8, 8.0, chip="Apple M1"), models.Hardware("darwin", 16, 48.0, chip="Apple M4 Max")):
        assert models.recommend(hw).id != "least"


def test_the_page_offers_the_apple_gpu_on_a_mac_and_nvidias_elsewhere():
    js = (ROOT / "src/localtc/ui/static/app.js").read_text(encoding="utf-8")
    assert re.search(r'"auto", "cpu", onMac\(\) \? "metal" : "cuda"', js) and 'metal: "Apple GPU"' in js
