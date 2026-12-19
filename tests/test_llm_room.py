"""The language model and the sim's graphics card: on the card only with room left for the sim, never loaded onto it
mid-flight behind the cloud, and the waits doubled wherever it ends up on the CPU."""

import asyncio
import sys

import pytest

from localtc import app
from localtc.config import Config, LlmConfig
from localtc.llm import vram
from localtc.llm.ollama import OllamaStatus, Placement

GB = vram.GB


def card(free_gb: float, total_gb: float = 8.0) -> vram.Card:
    return vram.Card("Card", int(total_gb * GB), int((total_gb - free_gb) * GB))


def test_room_leaves_the_sim_its_reserve():
    qwen = int(1.4 * GB)
    assert vram.room_for(qwen, card(1.8)) is False  # 1.8 GB free with the sim on an 8 GB card: not for 1.85 GB
    assert vram.room_for(qwen, card(3.5)) is True
    assert vram.room_for(qwen, card(4.0, total_gb=24.0)) is False  # a sixth of 24 GB is 4: 4 - 1.85 isn't
    assert vram.room_for(qwen, card(6.0, total_gb=24.0)) is True
    assert vram.room_for(qwen, card(5.0, total_gb=24.0)) is False
    assert vram.room_for(0, card(8.0)) is None and vram.room_for(qwen, None) in (None, True, False)


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setattr(app, "_local_ollama", lambda url: True)
    return LlmConfig()


def test_no_room_on_the_card_puts_the_model_on_the_cpu(monkeypatch, local, caplog):
    caplog.set_level("INFO")
    monkeypatch.setattr(vram, "card", lambda: card(1.8))
    assert app._on_the_cpu(local, None, int(1.4 * GB)) is True
    assert "goes on the CPU" in caplog.text and "1.8 GB free of 8.0 GB" in caplog.text
    monkeypatch.setattr(vram, "card", lambda: card(5.0))
    assert app._on_the_cpu(local, None, int(1.4 * GB)) is False


def test_a_model_already_on_the_card_stays_and_the_settings_have_the_last_word(monkeypatch, local):
    monkeypatch.setattr(vram, "card", lambda: card(0.5))
    assert app._on_the_cpu(local, Placement(int(1.6 * GB), int(1.6 * GB)), int(1.4 * GB)) is False  # no new load
    local.vram_check = False
    assert app._on_the_cpu(local, None, int(1.4 * GB)) is False  # as before: Ollama's choice
    local.cpu_only = True
    assert app._on_the_cpu(local, None, int(1.4 * GB)) is True
    monkeypatch.setattr(vram, "card", lambda: None)  # Windows won't say: the card, as always
    assert app._on_the_cpu(LlmConfig(), None, int(1.4 * GB)) is False


class FakeOllama:
    model = "qwen3:1.7b"
    cpu_only = False

    def __init__(self, placed=None) -> None:
        self.placed = placed
        self.unloaded = 0

    def status(self):
        return OllamaStatus(True, ("qwen3:1.7b",), sizes={"qwen3:1.7b": int(1.4 * GB)})

    def placement(self):
        return self.placed

    def unload(self):
        self.unloaded += 1

    def start_keeping(self):
        pass


@pytest.mark.parametrize("placed, cpu", [(None, True), (Placement(int(1.6 * GB), 0), True),
                                         (Placement(int(1.6 * GB), int(1.6 * GB)), False)])
def test_behind_the_cloud_the_model_never_loads_onto_the_card(monkeypatch, placed, cpu):
    fake = FakeOllama(placed)
    monkeypatch.setattr(app, "ollama_backend", lambda llm: fake)
    monkeypatch.setattr(vram, "card", lambda: card(6.0))  # room or not: not mid-flight
    backend = asyncio.run(app.local_model(Config(), object(), behind_cloud=True))
    assert backend is fake and fake.cpu_only is cpu and fake.unloaded == 0


def test_on_the_cpu_for_want_of_room_the_waits_double(monkeypatch):
    fake = FakeOllama()
    monkeypatch.setattr(app, "ollama_backend", lambda llm: fake)
    monkeypatch.setattr(app, "_local_ollama", lambda url: True)
    monkeypatch.setattr(vram, "card", lambda: card(1.0))
    monkeypatch.setattr(app, "warm_up", lambda *a, **k: None)
    backend = asyncio.run(app.local_model(Config(), object()))
    assert backend.cpu_only is True
    on_cpu = app.build_engine(Config(), backend)
    fake.cpu_only = False
    on_card = app.build_engine(Config(), fake)
    assert on_cpu.interpreter.timeout_s == 2 * on_card.interpreter.timeout_s


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' counters")
def test_the_card_is_read_on_windows():
    found = vram.card()
    if found is not None:  # (a PC with no card: nothing to read)
        assert found.total > 0 and 0 <= found.used and found.free <= found.total
