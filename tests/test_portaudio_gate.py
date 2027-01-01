"""PortAudio is restarted only with nothing playing: restarted under a voice on another thread, the heap was
corrupted and the app vanished (0xc0000374, a second after "Microphone reopened as device 3")."""

import json
import subprocess
import threading
import time

import pytest

from localtc.dsp import portaudio
from localtc.dsp.portaudio import Gate
from localtc.ui import controller


class FakeSd:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def _terminate(self) -> None:
        self.calls.append("terminate")

    def _initialize(self) -> None:
        self.calls.append("initialize")


def test_no_restart_while_a_voice_plays_and_one_once_its_done():
    gate, sd = Gate(), FakeSd()
    with gate.playing():
        assert not gate.restart(sd, wait_s=0.05) and sd.calls == []
    assert gate.restart(sd, wait_s=0.05) and sd.calls == ["terminate", "initialize"]


def test_a_restart_waits_for_the_voice_to_finish():
    gate, sd = Gate(), FakeSd()
    done = threading.Event()

    def voice() -> None:
        with gate.playing():
            time.sleep(0.2)
        done.set()

    threading.Thread(target=voice).start()
    time.sleep(0.05)
    assert gate.restart(sd, wait_s=2.0)
    assert done.is_set() and sd.calls == ["terminate", "initialize"]


def test_a_stream_kept_open_holds_it_off():
    gate, sd = Gate(), FakeSd()
    assert gate.hold()
    assert not gate.restart(sd, wait_s=0.05)
    gate.let_go()
    assert gate.restart(sd, wait_s=0.05)


def test_a_device_connected_later_has_the_list_read_again_once(monkeypatch):
    """AirPods put in with LocalTC open weren't in its settings until it was started again."""
    gate, sd = Gate(), FakeSd()
    here = [((1, 2), (1,), (2,))]
    monkeypatch.setattr(portaudio, "connected", lambda: here[0])
    assert gate.reread(sd) and sd.calls == []  # nothing new
    here[0] = ((1, 2, 3), (3,), (3,))
    assert not gate.current()
    assert gate.reread(sd) and sd.calls == ["terminate", "initialize"] and gate.current()
    assert gate.reread(sd) and len(sd.calls) == 2


def test_it_isnt_read_again_with_a_microphone_open_or_a_voice_playing(monkeypatch):
    gate, sd = Gate(), FakeSd()
    here = ["before"]
    monkeypatch.setattr(portaudio, "connected", lambda: here[0])
    gate.current()
    here[0] = "after"
    gate.listen()
    assert not gate.reread(sd)
    gate.listened()
    with gate.playing():
        assert not gate.reread(sd)
    assert sd.calls == []
    assert gate.reread(sd) and sd.calls == ["terminate", "initialize"]


def test_where_it_cant_be_told_nothing_is_restarted(monkeypatch):
    gate, sd = Gate(), FakeSd()
    monkeypatch.setattr(portaudio, "connected", lambda: None)
    assert gate.current() and gate.reread(sd) and sd.calls == []


def test_in_flight_the_list_is_read_by_a_process_of_its_own_once_a_change(monkeypatch):
    sd = pytest.importorskip("sounddevice")
    ran = []

    def device(name: str, inputs: int, outputs: int) -> dict:
        return {"name": name, "hostapi": 0, "default_samplerate": 48000.0, "max_input_channels": inputs, "max_output_channels": outputs}

    def run(cmd, **kwargs):
        ran.append(cmd)
        listed = [device("Studio Display", 1, 0), device("AirPods Pro", 1, 0), device("AirPods Pro", 0, 2)]
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps([listed, [1, 2], 0]))

    monkeypatch.setattr(portaudio.GATE, "reread", lambda module: False)
    monkeypatch.setattr(portaudio, "connected", lambda: "with AirPods")
    monkeypatch.setattr(controller, "_listed_apart", (None, None))
    monkeypatch.setattr(controller.subprocess, "run", run)
    found = controller._devices()
    assert [d["name"] for d in found["inputs"]] == ["Studio Display", "AirPods Pro"] and found["inputs"][1]["default"]
    assert [d["name"] for d in found["outputs"]] == ["AirPods Pro"]
    controller._devices()
    assert len(ran) == 1 and sd is not None


def test_a_microphone_counts_as_open_until_closed_also_one_that_didnt_open(monkeypatch):
    sd = pytest.importorskip("sounddevice")
    from localtc.stt import audio

    monkeypatch.setattr(audio, "GATE", gate := Gate())
    monkeypatch.setattr(audio, "find_device", lambda spec, after=None: None)
    capture = audio.AudioCapture()
    monkeypatch.setattr(sd, "InputStream", lambda **k: (_ for _ in ()).throw(ValueError("gone")))
    for _ in range(2):
        with pytest.raises(ValueError):
            capture.start()
        assert gate._listening == 1
    capture.close()
    capture.close()
    assert gate._listening == 0
