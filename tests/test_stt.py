"""Voice input without Whisper or a microphone: vocabulary, audio handling, the voice service, the engine's wait
for transcripts, joystick push-to-talk, and speaking scenarios. Real Whisper: tests/test_stt_whisper.py."""

import asyncio
import wave
from dataclasses import dataclass
from pathlib import Path

import msgspec
import numpy as np
import pytest

from localtc.atc_core.engine import STT_WAIT_S, AtcEngine, EngineConfig
from localtc.atc_core.llm import trigger
from localtc.atc_core.readback import GrammarInterpreter, InterpretContext
from localtc.bus import EventBus
from localtc.config import Config, with_recorded
from localtc.replay import Recording
from localtc.scenario import load_scenario, run
from localtc.sim_api import AtcTransmission, PttPressed, PttReleased, Transcript
from localtc.stt.audio import AudioCapture, read_wav, resample, trim_silence, write_wav
from localtc.stt.service import VoiceService
from localtc.stt.vocabulary import VocabularyHints, build_prompt, fixup
from localtc.voice import flight_hints, recorded_clips, spoken_callsign, token_error_rate

HERE = Path(__file__).parent
FIXTURES = HERE / "fixtures"
HAPPY = HERE / "scenarios" / "ifr_happy_path.toml"


# --- vocabulary ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("heard", "fixed"), [
    ("Whole short runway 16R", "hold short runway 16R"),
    ("Squak 4521", "squawk 4521"),
    ("Decent and maintain 3,000", "descend and maintain 3,000"),
    ("Climate maintain 5,000", "climb and maintain 5,000"),
    ("Runaway 34L", "runway 34L"),
    ("Expect 12,000,000 minutes after", "Expect 12,000, 10 minutes after"),
    ("Up to 1-2000, DP69", "Up to 12000, DP69"),
    ("Level 1, 2000.", "Level 12000."),
    ("Rolling 0-6 left, Delta Papa 6-9er", "Rolling 06 left, Delta Papa 69"),
    ("squawk 5-0-1-5", "squawk 5015"),
    ("FL240", "flight level 240"),
    ("We are on short file right now.", "We are on short final right now."),
    ("Expect RNA runway 08", "Expect RNAV runway 08"),
    ("for the R-NAF 08", "for the RNAV 08"),
    ("Time maintain 1500", "climb and maintain 1500"),
    ("Cleared for takeoff runway 34L", "Cleared for takeoff runway 34L"),  # nothing to fix
])
def test_fixups(heard, fixed):
    assert fixup(heard) == fixed


def test_the_prompt_names_the_flight_but_never_the_numbers_to_read_back():
    """Priming Whisper with the expected squawk could make it hear it when the pilot said another."""
    result = run(load_scenario(HAPPY), HAPPY.parent, voice=None)
    engine = result.engine
    hints = flight_hints(engine)
    prompt = build_prompt(hints)
    assert hints.callsign == "N172LT" and hints.callsign_spoken == "November 172 Lima Tango"
    assert "Paine Clearance" in prompt and "Boeing Tower" in prompt and "34L" in prompt and "14R" in prompt
    assert engine.state.assignments.squawk not in prompt
    assert "124.675" not in prompt.replace("Contact departure 124.675", "")  # only in the fixed style sentence
    assert prompt.endswith("This is Cessna N172LT (November 172 Lima Tango).")  # (the type, as said before it)


def test_spoken_callsign():
    assert spoken_callsign("DP69") == "Delta Papa 69"
    assert spoken_callsign("C-GABC") == "Charlie Golf Alpha Bravo Charlie"


def test_token_error_rate_ignores_number_writing():
    assert token_error_rate("climb and maintain five thousand", "Climb and maintain 5,000.") == 0.0
    assert token_error_rate("squawk four five two one", "squawk 4512") == 0.5  # one wrong of two tokens


# --- audio -------------------------------------------------------------------------------------------------


def test_resample_and_wav_round_trip(tmp_path):
    tone = np.sin(np.linspace(0, 440 * 2 * np.pi, 48000)).astype(np.float32) * 0.5
    assert len(resample(tone, 48000)) == 16000
    assert len(resample(tone[:44100], 44100)) == 16000
    write_wav(tmp_path / "a.wav", resample(tone, 48000, 8000), 8000)
    back = read_wav(tmp_path / "a.wav")  # 8 kHz on disk, 16 kHz when read
    assert len(back) == 16000 and abs(np.max(np.abs(back)) - 0.5) < 0.02


def test_capture_keeps_the_moment_before_the_key_went_down():
    capture = AudioCapture(None, pre_roll_s=0.3)  # no device opened: blocks are fed by hand
    block = lambda value: np.full((1600, 1), value, dtype=np.float32)  # 0.1 s  # noqa: E731
    for n in range(10):
        capture._callback(block(n), 1600, None, None)  # 1 s of speech-free audio
    capture.begin()
    for n in range(10, 15):
        capture._callback(block(n), 1600, None, None)
    clip = capture.end()
    assert len(clip) == 8 * 1600  # 0.3 s of pre-roll + the 0.5 s held
    assert clip[0] == 7 and clip[-1] == 14
    assert len(capture.end()) == 0  # nothing until the next press


# --- the voice service -------------------------------------------------------------------------------------


@dataclass
class Result:
    text: str
    confidence: float = 0.9
    no_speech: float = 0.01
    latency_ms: float = 120.0
    audio_s: float = 2.0


class FakeTranscriber:
    def __init__(self, text: str = "Whole short runway 16R, Cessna 2LT") -> None:
        self.text, self.calls = text, []

    def transcribe(self, audio, *, prompt="", hotwords=""):
        self.calls.append((len(audio), prompt, hotwords))
        if self.text == "boom":
            raise RuntimeError("model crashed")
        return Result(self.text)


class FakeCapture:
    def __init__(self, seconds: float, level: float = 0.1) -> None:
        self.audio = np.full(int(seconds * 16000), level, dtype=np.float32)
        self.began = 0

    def begin(self):
        self.began += 1

    def end(self):
        return self.audio


class FakeRecorder:
    def __init__(self):
        self.saved = []

    def save_audio(self, pcm, *, sample_rate):
        self.saved.append((len(pcm), sample_rate))
        return f"audio/{len(self.saved):04d}.wav"


def talk(capture, transcriber, recorder=None, hints=None) -> list[Transcript]:
    async def main():
        bus = EventBus()
        clock = iter(range(100))
        service = VoiceService(bus, lambda: float(next(clock)), transcriber, capture, recorder=recorder,
                               hints=hints, tail_s=0.0)
        heard = bus.subscribe(Transcript)
        task = asyncio.create_task(service.run())
        await asyncio.sleep(0)
        service.press()
        await asyncio.sleep(0.01)
        service.release()
        await asyncio.sleep(0.05)
        bus.close()
        await task
        return [e async for e in heard]

    return asyncio.run(main())


def test_push_to_talk_to_transcript():
    capture, transcriber, recorder = FakeCapture(2.0), FakeTranscriber(), FakeRecorder()
    hints = lambda: VocabularyHints(callsign="N172LT", stations=("Paine Ground",))  # noqa: E731
    [transcript] = talk(capture, transcriber, recorder, hints)
    assert transcript.text == "hold short runway 16R, Cessna 2LT"  # fixed up
    assert (transcript.source, transcript.audio_ref, transcript.stt_ms) == ("voice", "audio/0001.wav", 120.0)
    assert recorder.saved == [(2 * 32000, 16000)]  # the clip, as 16-bit PCM beside the recording
    assert capture.began == 1
    _, prompt, hotwords = transcriber.calls[0]
    assert "Paine Ground" in prompt and "N172LT" in hotwords


class LoopingOnHints(FakeTranscriber):
    """Whisper with O'Hare's taxiways in its prompt, on a 22 s clearance readback: "United 318, A15, A15, A15, ..."."""

    def transcribe(self, audio, *, prompt="", hotwords=""):
        self.calls.append((len(audio), prompt, hotwords))
        if prompt or hotwords:
            return Result("United 318, " + ", ".join(["A15"] * 14))
        return Result("Cleared to Denver as filed, climb and maintain 8,000, squawk 6547, United 318", audio_s=22.0)


def test_a_transcription_caught_in_a_loop_is_heard_again_without_the_airports_words():
    transcriber = LoopingOnHints()
    hints = lambda: VocabularyHints(callsign="UAL318", taxiways=("A15", "B"))  # noqa: E731
    [transcript] = talk(FakeCapture(22.0), transcriber, hints=hints)
    assert transcript.text.startswith("Cleared to Denver as filed")
    assert len(transcriber.calls) == 2 and transcriber.calls[1][1:] == ("", "")


class StoppingShort(FakeTranscriber):
    """Whisper with the whole prompt gave "Fiumicino Clearance, Emirates 98." for 11 s of "... request IFR to Dubai"."""

    def transcribe(self, audio, *, prompt="", hotwords=""):
        self.calls.append((len(audio), prompt, hotwords))
        if len(prompt) > 60:
            return Result("Fiumicino Clearance, Emirates 98.", audio_s=11.0)
        return Result("Fiumicino Clearance, Emirates 98, request IFR to Dubai as filed.", audio_s=11.0)


def test_a_long_call_heard_as_a_few_words_is_heard_again():
    transcriber = StoppingShort()
    hints = lambda: VocabularyHints(callsign="UAE98", callsign_spoken="Emirates 98",  # noqa: E731
                                    stations=("Fiumicino Clearance",), taxiways=("A", "B"))
    [transcript] = talk(FakeCapture(11.0), transcriber, hints=hints)
    assert transcript.text == "Fiumicino Clearance, Emirates 98, request IFR to Dubai as filed."
    assert len(transcriber.calls) == 2


@pytest.mark.parametrize("capture", [FakeCapture(0.1), FakeCapture(2.0, level=0.0)], ids=["click", "silence"])
def test_no_speech_gives_an_empty_transcript(capture):
    transcriber = FakeTranscriber()
    [transcript] = talk(capture, transcriber)
    assert transcript.text == "" and transcriber.calls == []


class SilentMic(FakeCapture):
    """The Windows default input pointed at a device with nothing plugged in; then the pilot fixed it."""

    def __init__(self) -> None:
        super().__init__(2.0, level=0.0)
        self.name, self.refreshed = "Line In (nothing connected)", 0

    def refresh(self, *, another: bool = False) -> str:
        self.refreshed += 1
        self.name = "Headset Microphone"
        return self.name


def test_a_silent_microphone_is_reopened_to_follow_the_system_default(caplog):
    capture = SilentMic()
    [transcript] = talk(capture, FakeTranscriber())
    assert transcript.text == "" and capture.refreshed == 1
    assert "Line In (nothing connected) heard nothing" in caplog.text
    assert "now Headset Microphone" in caplog.text


def test_the_quiet_around_the_words_is_trimmed():
    rng = np.random.default_rng(0)
    quiet = lambda s: (rng.standard_normal(int(s * 16000)) * 0.002).astype(np.float32)  # noqa: E731
    words = (np.sin(np.arange(int(1.5 * 16000)) / 5) * 0.3).astype(np.float32)
    trimmed = trim_silence(np.concatenate([quiet(6.0), words, quiet(8.0)]))
    assert 1.5 <= len(trimmed) / 16000 <= 2.4  # the words plus a little on each side
    assert len(trim_silence(quiet(3.0))) == 3 * 16000  # nothing louder than the rest: left alone


def test_a_failing_model_does_not_stop_voice_input():
    [transcript] = talk(FakeCapture(2.0), FakeTranscriber("boom"))
    assert transcript.text == ""


# --- the engine waits for the transcript --------------------------------------------------------------------------


def _parked_engine(await_transcripts: bool):
    from localtc.airports import load_airport_dir

    engine = AtcEngine(EngineConfig(destination="KBFI", cruise_ft=5000, callsign="N172LT", seed=7,
                                    await_transcripts=await_transcripts))
    from localtc.sim_api import AirportData, OwnshipState

    for airport in load_airport_dir(FIXTURES / "airports"):
        engine.handle(AirportData(t=0.0, airport=airport))
    own = next(e for e in Recording(FIXTURES / "ifr_kpae_kbfi").events() if isinstance(e, OwnshipState))
    own = msgspec.structs.replace(own, com1_mhz=127.25)  # clearance delivery
    engine.handle(own)
    return engine, own


def test_atc_waits_while_the_pilot_is_transcribed():
    engine, own = _parked_engine(True)
    tick = lambda dt: [o for o in engine.handle(msgspec.structs.replace(own, t=own.t + dt))  # noqa: E731
                       if isinstance(o, AtcTransmission)]
    engine.handle(Transcript(t=own.t + 1, text="Paine Clearance, N172LT, IFR to Boeing Field, ready to copy"))
    engine.handle(PttPressed(t=own.t + 4))  # the pilot keys up again before ATC answers...
    engine.handle(PttReleased(t=own.t + 6))
    assert tick(7) == [] and tick(12) == []  # ...and ATC waits for what they said
    assert tick(30) == []  # (a long readback on a busy processor took 15 s to write down)
    assert tick(6 + STT_WAIT_S + 1) != []  # up to STT_WAIT_S; the transcript never came


def test_an_empty_transcript_gets_no_reply():
    engine, own = _parked_engine(True)
    engine.handle(PttPressed(t=own.t + 1))
    engine.handle(PttReleased(t=own.t + 2))
    assert engine.handle(Transcript(t=own.t + 3, text="", source="voice")) == []
    assert [o for o in engine.handle(msgspec.structs.replace(own, t=own.t + 10)) if isinstance(o, AtcTransmission)] == []
    assert engine.state.exchanges == type(engine.state.exchanges)(maxlen=30) or not engine.state.exchanges


def test_low_speech_confidence_asks_the_model():
    context = InterpretContext(phase="PARKED")
    grammar = GrammarInterpreter().interpret("Paine Ground, 2LT, ready to taxi", None, context)
    assert trigger(grammar, "Paine Ground, 2LT, ready to taxi", confidence=0.9) is None
    assert trigger(grammar, "Paine Ground, 2LT, ready to taxi", confidence=0.3) == "low_confidence"
    assert trigger(grammar, "Paine Ground, 2LT, ready to taxi") is None  # typed: no confidence


# --- joystick push-to-talk through the sim -----------------------------------------------------------------------


def test_joystick_button_names():
    from localtc.stt.joystick import button_name, parse_button

    assert parse_button("joystick:0:button:3") == (0, 3)
    assert parse_button(" Joystick:1 : button:12 ") == (1, 12)
    assert button_name(0, 1) == "joystick:0:button:1"
    with pytest.raises(ValueError):
        parse_button("ctrl_r")


def test_joystick_buttons_are_read_from_windows(monkeypatch):
    """MSFS 2024 never sends a button bound through SimConnect: they're polled from Windows, pressed and released
    once each, and a controller unplugged while held lets go."""
    import threading
    import time

    from localtc.stt import joystick

    states = [0b00, 0b10, 0b10, 0b00, 0b01, None]  # button 1 down, up; button 0 down; unplugged
    polled = threading.Event()

    class FakeWinmm:
        def buttons(self, device):
            assert device == 0
            if len(states) > 1:
                return states.pop(0)
            polled.set()
            return states[0]

        def close(self):
            pass

    monkeypatch.setattr(joystick, "_reader", FakeWinmm)
    got = []
    buttons = joystick.JoystickButtons()
    buttons.bind("joystick:0:button:1", lambda: got.append("ic down"), lambda: got.append("ic up"), "Intercom")
    buttons.bind("joystick:0:button:0", lambda: got.append("ptt down"), lambda: got.append("ptt up"), "PTT")
    thread = threading.Thread(target=buttons._run, daemon=True)
    thread.start()
    assert polled.wait(3)
    time.sleep(0.05)
    buttons.stop()
    thread.join(2)
    assert got == ["ic down", "ic up", "ptt down", "ptt up"]


@pytest.fixture
def js(tmp_path, monkeypatch):
    """A Linux joystick (js0) as a pipe: what's written to it is what the kernel would send."""
    import os
    import struct

    from localtc.stt import joystick

    if not hasattr(os, "mkfifo"):
        pytest.skip("no pipes in the file system on Windows")
    monkeypatch.setattr(joystick, "_reader", lambda: joystick._LinuxJs(f"{tmp_path}/js"))

    class Js:
        def plug(self):
            os.mkfifo(tmp_path / "js0")
            self.fd = os.open(tmp_path / "js0", os.O_RDWR)

        def unplug(self):
            os.unlink(tmp_path / "js0")
            os.close(self.fd)

        def send(self, *events):
            os.write(self.fd, b"".join(struct.pack("<IhBB", 0, value, kind, number) for value, kind, number in events))

    return Js()


def _until(true, timeout_s=3.0):
    import time

    end = time.monotonic() + timeout_s
    while not true() and time.monotonic() < end:
        time.sleep(0.005)
    return true()


def test_linux_joystick_buttons_held_released_unplugged_and_back(js, monkeypatch):
    import threading

    from localtc.stt import joystick

    monkeypatch.setattr(joystick, "RETRY_S", 0.05)
    js.plug()
    js.send((0, 0x81, 0), (0, 0x81, 1), (500, 0x82, 0))  # the state on opening: nothing held
    got = []
    buttons = joystick.JoystickButtons()
    buttons.bind("joystick:0:button:1", lambda: got.append("down"), lambda: got.append("up"), "PTT")
    thread = threading.Thread(target=buttons._run, daemon=True)
    thread.start()
    js.send(*[(n, 0x02, 0) for n in range(200)], (1, 0x01, 1))  # the press behind a moving axis
    assert _until(lambda: got == ["down"])
    js.send((1, 0x01, 0), (0, 0x01, 1))  # (another button is nobody's)
    assert _until(lambda: got == ["down", "up"])
    js.send((1, 0x01, 1))
    assert _until(lambda: got[2:] == ["down"])
    js.unplug()  # while held: let go
    assert _until(lambda: got[2:] == ["down", "up"])
    js.plug()
    js.send((0, 0x81, 1), (1, 0x01, 1))
    assert _until(lambda: got[4:] == ["down"])
    buttons.stop()
    thread.join(2)
    assert not thread.is_alive()


def test_linux_joystick_detects_a_new_press_not_a_held_button(js):
    import threading

    from localtc.stt import joystick

    js.plug()
    js.send((1, 0x81, 3), *[(0, 0x81, n) for n in range(4, 40)])  # button 3 (a gear lever's) is held
    threading.Timer(0.1, lambda: js.send(*[(n, 0x02, 0) for n in range(200)], (1, 0x01, 35))).start()
    assert joystick.detect(3.0) == "joystick:0:button:35"


def test_without_a_controller_the_time_for_a_key_is_still_given(js):
    """No controller: "nothing pressed in 15 s" came at once, and no keyboard key could be set either."""
    import time

    from localtc.stt import joystick

    began = time.monotonic()
    assert joystick.detect(0.2) is None and time.monotonic() - began >= 0.2


# --- speaking scenarios and voice recordings ------------------------------------------------------------------------


class ScriptVoice:
    """Speaks at 3 words a second and is heard perfectly."""

    def speak(self, text, t):
        class Clip:
            duration_s = round(len(text.split()) / 3, 1)
            audio_ref = None
            confidence = 0.9

        Clip.text = text
        return Clip


def test_a_transmission_belongs_to_the_frequency_it_was_keyed_on():
    """Reading back "... Boeing Tower 120.6" and switching to tower before the transcript arrives must not send
    the readback to tower (it was said to approach). Found by flying the whole scenario with speech."""
    spoken = run(load_scenario(HAPPY), HAPPY.parent, voice=ScriptVoice()).outputs
    assert not [o for o in spoken if isinstance(o, AtcTransmission) and o.instruction_id == "common.say_again"]


def test_spoken_transmissions_take_time():
    typed = run(load_scenario(HAPPY), HAPPY.parent).outputs
    fed = []
    spoken = run(load_scenario(HAPPY), HAPPY.parent, voice=ScriptVoice(), on_input=fed.append).outputs
    # (Handed to tower 300 m from the hold short: spoken, the check-in comes as the aircraft reaches the line, and
    # tower clears it at once rather than "continue taxi, hold short".)
    readbacks = lambda outs: [(o.instruction_id, o.status) for o in outs if type(o).__name__ == "ReadbackEvaluated"  # noqa: E731
                              and o.instruction_id != "tower.continue_hold_short"]
    assert readbacks(spoken) == readbacks(typed) and all(s == "correct" for _, s in readbacks(spoken))
    ptt = [e for e in fed if isinstance(e, (PttPressed, PttReleased, Transcript))]
    first = ptt[:3]
    assert [type(e).__name__ for e in first] == ["PttPressed", "PttReleased", "Transcript"]
    assert first[1].t - first[0].t == pytest.approx(len(first[2].text.split()) / 3, abs=0.1)


def test_the_voice_recording_pairs_audio_with_what_was_said():
    recording = Recording(FIXTURES / "voice_kpae")
    clips = recorded_clips(recording)
    assert len(clips) == 10 and all(c.audio.is_file() for c in clips)
    assert clips[0].reference.startswith("Paine Clearance, november one seven two lima tango")
    assert all(c.released_t > c.pressed_t for c in clips)
    with wave.open(str(clips[0].audio)) as wav:
        assert (wav.getframerate(), wav.getnchannels()) == (8000, 1)


def test_replays_use_the_recorded_flight_settings():
    recording = Recording(FIXTURES / "voice_kpae")
    cfg = with_recorded(Config(), recording.header.config)
    assert (cfg.flight.destination, cfg.flight.callsign, cfg.atc.seed) == ("KBFI", "", 7)


def test_words_whisper_made_up_are_dropped():
    from localtc.stt.service import made_up

    noise = ("The Air Portugal Command Zone Opener, A,B4, A5, A7, B7, A7, A9, B2, A7, A6, B8, A7, B8, B7, A7, A7, A6, B6, "
             "B8, B7, B7, A6, B8, B7, A9, B9, A8, B7, A7, A6, B8, B7, A7, A7, A7, A9")
    assert made_up(noise, 0.8)  # from 0.8 s of noise
    assert not made_up("Air Portugal 248 request clearance to Lisbon airport as filed.", 4.0)
    assert not made_up("Clear to Lisbon via the OSHNN1 departure, climb maintain 8,000, expect 330 26 minutes after "
                       "departure, departure frequency 125.2, squawk 1041, Air Portugal 248.", 11.0)


class StalledMic(FakeCapture):
    """A stream that stopped calling back without an error: every press held only the same 0.3 s of the ring buffer."""

    def __init__(self) -> None:
        super().__init__(2.0)
        self.name, self.refreshed, self.idle_s = "Microphone (K66)", 0, 600.0

    def refresh(self, *, another: bool = False) -> str:
        self.refreshed += 1
        self.idle_s = 0.0
        return self.name


def test_a_microphone_that_stopped_sending_is_reopened_before_the_press(caplog):
    capture = StalledMic()
    [transcript] = talk(capture, FakeTranscriber("Paris Control, Transat 250"))
    assert capture.refreshed == 1 and capture.began == 1
    assert transcript.text == "Paris Control, Transat 250"
    assert "stopped sending audio" in caplog.text


def test_the_capture_says_how_long_its_stream_has_been_quiet():
    capture = AudioCapture.__new__(AudioCapture)
    capture._stream, capture._last_block, capture._lost = None, 0.0, False
    assert capture.idle_s == 0.0  # not open
    capture._stream, capture._last_block = object(), 1.0
    assert capture.idle_s > 1.0


def test_whisper_is_never_asked_for_more_than_it_can_hold():
    """A 21 s call with a long prompt asked for 195 words on a prompt of 260: over Whisper's 448, and the call was lost."""
    from localtc.stt.whisper import MAX_LENGTH, WhisperTranscriber

    class Ids:
        def __init__(self, n):
            self.ids = list(range(n))

    class Tokenizer:
        def encode(self, text, add_special_tokens=False):
            return Ids(len(text.split()))

    t = WhisperTranscriber.__new__(WhisperTranscriber)
    t._model = type("M", (), {"hf_tokenizer": Tokenizer()})()
    prompt, hot = " ".join(["word"] * 300), " ".join(["hot"] * 100)
    tokens, max_new = t.budget(prompt, hot, 195)
    assert max_new == 195 and 100 + len(tokens) + max_new <= MAX_LENGTH - 8
    assert t.budget("", "", 40) == ("", 40)


def test_an_nvidia_card_without_the_cuda_libraries_is_not_used(monkeypatch):
    # The driver says there's a card, but the CUDA libraries (Quick Settings > Models) aren't installed: the CPU.
    import importlib.util

    from localtc.stt import whisper

    monkeypatch.setattr(whisper.sys, "platform", "win32")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name.startswith("nvidia") else object())
    assert not whisper.cuda_libraries() and not whisper.cuda_available()
    assert whisper.choose().device == "cpu"


def test_a_cuda_library_missing_at_the_first_words_moves_whisper_to_the_cpu(monkeypatch, tmp_path):
    import sys
    import types

    import numpy as np

    from localtc.stt import whisper

    class Segment:
        text, start, end, avg_logprob, no_speech_prob = "ready for departure", 0.0, 1.0, -0.1, 0.01

    class Model:
        def __init__(self, path, device, compute_type):
            self.device, self.hf_tokenizer = device, None

        def transcribe(self, audio, **kw):
            if self.device == "cuda":
                raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
            return iter([Segment()]), None

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    (tmp_path / "faster-whisper-small.en").mkdir()
    (tmp_path / "faster-whisper-small.en" / "model.bin").write_bytes(b"")
    stt = whisper.WhisperTranscriber("small.en", device="cuda", compute_type="float16", models_dir=tmp_path)
    result = stt.transcribe(np.zeros(16000, dtype=np.float32))
    assert result.text == "ready for departure" and stt.choice.device == "cpu"


class DeadFromTheStart(FakeCapture):
    """A microphone that sent nothing from the moment it was opened, one of Windows's ways to it working (or none)."""

    def __init__(self, works_after: int | None) -> None:
        super().__init__(2.0)
        self.name, self.works_after, self.tries, self.idle_s = "Microphone (K66)", works_after, 0, 60.0

    def refresh(self, *, another: bool = False) -> str:
        self.tries += 1
        self.idle_s = 0.0 if self.works_after is not None and self.tries >= self.works_after else 60.0
        return self.name


def _started(capture, monkeypatch) -> None:
    import localtc.stt.service as service_module

    monkeypatch.setattr(service_module, "START_CHECK_S", 0.02)
    monkeypatch.setattr(service_module, "DEAD_CHECK_S", 0.005)

    async def main():
        bus = EventBus()
        task = asyncio.create_task(VoiceService(bus, lambda: 0.0, FakeTranscriber(), capture, tail_s=0.0).run())
        await asyncio.sleep(0.3)
        bus.close()
        await task

    asyncio.run(main())


def test_a_microphone_dead_from_the_start_is_found_then_not_at_the_first_press(caplog, monkeypatch):
    """The K66 sent nothing for the whole flight, and the first word of it came 48 minutes in, at the first press."""
    capture = DeadFromTheStart(works_after=2)
    _started(capture, monkeypatch)
    assert capture.tries == 2 and "isn't sending any audio" not in caplog.text  # the second way round heard it
    capture = DeadFromTheStart(works_after=None)
    _started(capture, monkeypatch)
    assert capture.tries == 4 and "isn't sending any audio to Windows at all" in caplog.text
