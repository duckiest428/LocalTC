"""Microphone capture for push-to-talk, plus WAV helpers. Uses sounddevice (PortAudio, bundled on
Windows and macOS).

The stream stays open for the whole session and keeps a short ring buffer, so pressing the
push-to-talk key a moment after starting to speak doesn't cut the first syllable.

A stream can stop calling back without an error (six hours into a flight every press held the same 0.3 s of the
ring buffer and nothing else): ``idle_s`` says how long since it last sent anything, and the voice service reopens it
before a press when it has gone quiet.
"""

import logging
import re
import threading
import time
import wave
from collections import deque
from pathlib import Path

import numpy as np

from localtc.dsp.portaudio import GATE

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000


def resample(audio: np.ndarray, rate: int, target: int = SAMPLE_RATE) -> np.ndarray:
    if rate == target or len(audio) == 0:
        return audio.astype(np.float32)
    if rate % target == 0:  # 48 kHz -> 16 kHz: average each group (a crude low-pass, fine for speech)
        n = rate // target
        usable = len(audio) - len(audio) % n
        return audio[:usable].reshape(-1, n).mean(axis=1).astype(np.float32)
    duration = len(audio) / rate
    t_new = np.linspace(0, duration, int(duration * target), endpoint=False)
    return np.interp(t_new, np.arange(len(audio)) / rate, audio).astype(np.float32)


def to_pcm16(audio: np.ndarray) -> bytes:
    return (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def read_wav(path: str | Path) -> np.ndarray:
    """Mono float32 at 16 kHz from a 16-bit PCM WAV of any rate and channel count."""
    with wave.open(str(path), "rb") as wav:
        rate, channels, width = wav.getframerate(), wav.getnchannels(), wav.getsampwidth()
        frames = wav.readframes(wav.getnframes())
    if width != 2:
        raise ValueError(f"{path}: only 16-bit PCM is supported")
    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return resample(audio, rate)


def write_wav(path: str | Path, audio: np.ndarray, rate: int = SAMPLE_RATE) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(to_pcm16(audio))


def rms(audio: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0


def trim_silence(audio: np.ndarray, rate: int = SAMPLE_RATE, pad_s: float = 0.4) -> np.ndarray:
    """The clip without the quiet before and after the words (the switch held while thinking).
    Whisper is faster on less audio, and makes up fewer words from silence."""
    frame = int(rate * 0.02)
    if len(audio) < frame * 10:
        return audio
    usable = len(audio) - len(audio) % frame
    levels = np.sqrt(np.mean(np.square(audio[:usable].reshape(-1, frame)), axis=1))
    threshold = max(float(np.percentile(levels, 10)) * 3, float(levels.max()) * 0.05, 0.002)
    loud = np.flatnonzero(levels > threshold)
    if len(loud) == 0:
        return audio
    pad = int(pad_s * rate)
    start, end = max(0, loud[0] * frame - pad), min(len(audio), (loud[-1] + 1) * frame + pad)
    return audio[start:end]


def input_devices() -> list[tuple[int, str, int]]:
    """(index, name, default sample rate) of every device with an input."""
    import sounddevice as sd

    return [(i, d["name"], int(d["default_samplerate"])) for i, d in enumerate(sd.query_devices())
            if d["max_input_channels"] > 0]


def find_device(spec: str | int | None, *, after: int | None = None) -> int | None:
    """``spec``: None/"" for the system default, an index, or part of a device name. ``after``: the next device with
    that name after this one (each of Windows's ways to it: MME, DirectSound, WASAPI), round to the first."""
    if spec in (None, ""):
        return None
    if isinstance(spec, int) or str(spec).isdigit():
        return int(spec)
    devices = input_devices()
    matches = [i for i, name, _ in devices if str(spec).lower() in name.lower()]
    if not matches and len(core := _core_name(str(spec))) >= 3:
        # Plugged back in, Windows renames it: "Microphone (K66)" comes back as "Microphone (2- K66)", and the
        # name saved no longer matches (a flight's last hour unheard, every press "too short").
        matches = [i for i, name, _ in devices if core in _core_name(name)]
    if not matches:
        raise ValueError(f"no input device matching {spec!r}; see: localtc voice devices")
    if after is not None:
        return next((i for i in matches if i > after), matches[0])
    return matches[0]


def _core_name(name: str) -> str:
    """The microphone itself in a Windows device name: "k66" from "Microphone (2- K66)" or "Microphone (K66)"."""
    inner = m.group(1) if (m := re.search(r"\((.*)\)", name)) else name
    return re.sub(r"^\s*\d+\s*-\s*", "", inner).strip().lower()


def _find_at_start(spec: str | int | None) -> int | None:
    """The microphone for a flight: PortAudio's list is the one read when the app started, so a microphone plugged in
    (or woken by Windows) since isn't on it: read again and looked for once more. Still not there, the system's default
    input, and the flight goes on ("no input device matching 'Microphone (K66)'" stopped every start while Windows
    showed the K66 working)."""
    import sounddevice as sd

    GATE.reread(sd)  # (a Mac's: the system's default may be another since, too)
    try:
        return find_device(spec)
    except ValueError:
        pass
    if GATE.restart(sd):
        try:
            return find_device(spec)
        except ValueError:
            pass
    log.warning("%s isn't in the system's list of microphones: using the system's default input", spec)
    return None


class AudioCapture:
    _counted = False  # as an open microphone (GATE)

    def __init__(self, device: str | int | None = None, *, pre_roll_s: float = 0.3, max_clip_s: float = 30.0,
                 gain: float = 1.0) -> None:
        self.spec = device  # None/"": whatever the system's default input is
        self.device = _find_at_start(device)
        self.pre_roll_s = pre_roll_s
        self.max_clip_s = max_clip_s
        self.rate = SAMPLE_RATE
        self.gain = gain  # the mixer's microphone gain: a quiet microphone brought up for Whisper (and the sidetone)
        self.on_block = None  # the sidetone: called with each block and its rate (gain applied) while the key is held
        self._lock = threading.Lock()
        self._pre: deque[np.ndarray] = deque()
        self._pre_len = 0
        self._clip: list[np.ndarray] | None = None
        self._clip_len = 0
        self._stream = None
        self._last_block = 0.0  # monotonic time of the last block the stream sent
        self._lost = False  # a reopen found no microphone at all: the next press tries again

    @property
    def idle_s(self) -> float:
        """Seconds since the open stream last sent audio (0 when it isn't open)."""
        if self._lost:
            return float("inf")
        if self._stream is None or not self._last_block:
            return 0.0
        return time.monotonic() - self._last_block

    def start(self) -> None:
        import sounddevice as sd

        if not self._counted:
            GATE.listen()
            self._counted = True
        try:
            self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", device=self.device,
                                          callback=self._callback)
        except sd.PortAudioError:
            # Some devices (WASAPI) only run at their own rate: capture at that and resample.
            self.rate = int(sd.query_devices(self.device, "input")["default_samplerate"])
            self._stream = sd.InputStream(samplerate=self.rate, channels=1, dtype="float32", device=self.device,
                                          callback=self._callback)
        self._last_block = time.monotonic()
        self._stream.start()

    def close(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:  # a stream that died on its own may not stop cleanly
                pass
            self._stream = None
        if self._counted:  # (one that didn't open too)
            GATE.listened()
            self._counted = False
        with self._lock:
            self._pre.clear()
            self._pre_len = 0

    @property
    def name(self) -> str:
        """The microphone in use."""
        import sounddevice as sd

        try:
            return str(sd.query_devices(self.device, "input")["name"])
        except (sd.PortAudioError, ValueError):
            return "unknown microphone"

    def refresh(self, *, another: bool = False) -> str:
        """Reopen the microphone, the device list read again (PortAudio reads it once): a default changed since the
        start is picked up, and so is a named microphone Windows has just reconnected under a new number (it sent
        only silence for the rest of a flight from the old one). ``another``: the same microphone by Windows's next
        way to it. Returns the microphone's name."""
        import sounddevice as sd

        self.close()
        # (Only with no voice playing: restarted under one, the heap was corrupted and the app vanished.)
        if not GATE.restart(sd):
            log.info("Microphone reopened without reading the device list again: a voice was playing")
        self._lost = True
        if self.spec not in (None, ""):
            try:
                self.device = find_device(self.spec, after=self.device if another else None)
            except ValueError:
                # The one chosen is gone from Windows's list: the system's default input meanwhile (better heard on
                # another microphone than not at all), the chosen one again at a later reopen once it's back.
                log.warning("%s isn't connected: using the system's default input until it is", self.spec)
                self.device = None
        self.rate = SAMPLE_RATE
        self.start()
        self._lost = False
        return self.name

    def begin(self) -> None:
        """Push-to-talk pressed: start a clip with the last ``pre_roll_s`` already in it."""
        with self._lock:
            self._clip = list(self._pre)
            self._clip_len = self._pre_len

    def end(self) -> np.ndarray:
        """Push-to-talk released: the clip at 16 kHz."""
        with self._lock:
            blocks, self._clip = self._clip or [], None
        audio = np.concatenate(blocks) if blocks else np.zeros(0, dtype=np.float32)
        if self.gain != 1.0:
            audio = np.clip(audio * self.gain, -1.0, 1.0)
        return resample(audio, self.rate)

    def _callback(self, indata, frames, time_info, status) -> None:
        block = indata[:, 0].copy()
        self._last_block = time.monotonic()
        with self._lock:
            taking = self._clip is not None
            if self._clip is not None and self._clip_len < self.max_clip_s * self.rate:
                self._clip.append(block)
                self._clip_len += len(block)
            self._pre.append(block)
            self._pre_len += len(block)
            while self._pre and self._pre_len - len(self._pre[0]) >= self.pre_roll_s * self.rate:
                self._pre_len -= len(self._pre.popleft())
        if taking and self.on_block is not None:
            try:
                self.on_block(np.clip(block * self.gain, -1.0, 1.0), self.rate)
            except Exception:  # noqa: BLE001 - the sidetone failing never loses the transmission
                self.on_block = None
