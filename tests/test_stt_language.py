"""The radio heard with the English model, the pilot's language with its own, and that language told on the radio."""

import asyncio

import numpy as np
import pytest

from localtc.bus import EventBus
from localtc.stt.service import INTERCOM, VoiceService


class Ear:
    def __init__(self, name, language=None):
        self.name, self.language, self.calls = name, language, []

    def transcribe(self, audio, *, prompt="", hotwords="", language="en"):
        from localtc.stt.whisper import SttResult

        self.calls.append(language)
        return SttResult(text=f"{self.name} words here", confidence=0.9, no_speech=0.0, audio_s=3.0, latency_ms=1.0)

    def language_of(self, audio):
        return self.language


class Capture:
    def __init__(self):
        self.audio = 0.2 * np.sin(np.arange(48000) / 5.0).astype(np.float32)


def service(language):
    radio, own = Ear("radio"), Ear("own", language)
    s = VoiceService(EventBus(), lambda: 0.0, radio, Capture(), vocabulary=False, intercom_language="es", intercom_transcriber=own)
    return s, radio, own


def hear(s, channel):
    s._radio = channel
    return asyncio.run(s._transcribe(s.capture.audio))


def test_english_on_the_radio_goes_to_the_english_model():
    s, radio, own = service(("en", 0.6))
    hear(s, 1)
    assert radio.calls == ["en"] and own.calls == []


@pytest.mark.parametrize("sure", [0.6, 0.9])
def test_a_strong_accent_isnt_taken_for_the_language(sure):
    """An English readback in a French accent read as French at 0.90 (measured): still heard as English."""
    s, radio, own = service(("es", sure))
    hear(s, 1)
    assert radio.calls == ["en"] and own.calls == []


def test_spanish_on_the_radio_is_heard_as_spanish():
    s, radio, own = service(("es", 0.98))
    hear(s, 1)
    assert radio.calls == [] and own.calls == ["es"]


def test_the_intercom_goes_to_the_languages_model():
    s, radio, own = service(("es", 0.98))
    hear(s, INTERCOM)
    assert radio.calls == [] and own.calls == ["es"]


def test_the_multilingual_model_tells_the_language_itself():
    """language_of called a method that wasn't there: every radio call was "can't tell", so a call in the pilot's own
    language was never noticed."""
    from localtc.stt.whisper import WhisperTranscriber

    class Model:
        def detect_language(self, audio):
            return "de", 0.97, [("de", 0.97)]

    whisper = WhisperTranscriber("base", device="cpu", compute_type="int8", allow_download=False)
    whisper._model = Model()  # (loaded: load() leaves it as it is)
    assert whisper.language_of(np.zeros(16000, dtype=np.float32)) == ("de", 0.97)
    assert WhisperTranscriber("base.en", device="cpu", compute_type="int8").language_of(np.zeros(16000, dtype=np.float32)) == ("", 0.0)


def radio_service(chosen: bool):
    radio, own = Ear("radio"), Ear("own")
    s = VoiceService(EventBus(), lambda: 0.0, radio, Capture(), vocabulary=False, intercom_transcriber=own,
                     radio_language="fr", radio_language_chosen=chosen)
    return s, radio, own


def test_french_chosen_for_atc_is_heard_as_french_less_sure():
    """French on the ramp mixed with aviation's English words was read under the bar, heard as English ("Demand
    clearance to LFPZ", "Charge the wall battery"), and the ramp said "Tu peux répéter ?" round and round."""
    s, radio, own = radio_service(chosen=True)
    own.language = ("fr", 0.85)
    hear(s, 1)
    assert own.calls == ["fr"] and radio.calls == []


def test_auto_is_sure_first_then_keeps_to_the_language_spoken():
    s, radio, own = radio_service(chosen=False)
    own.language = ("fr", 0.85)
    hear(s, 1)
    assert radio.calls == ["en"]  # the first call, not sure enough: English
    own.language = ("fr", 0.99)
    hear(s, 1)
    own.language = ("fr", 0.85)
    hear(s, 1)
    assert own.calls == ["fr", "fr"]  # once a call was in French, the next less sure one is too
    own.language = ("en", 0.95)
    hear(s, 1)
    own.language = ("fr", 0.85)
    hear(s, 1)
    assert radio.calls == ["en", "en", "en"]  # a clearly English call: back to English, and sure again


def test_an_intercom_press_that_comes_to_nothing_says_why():
    """The copilot's key pressed in the sim, nothing heard: the copilot said nothing and the app showed nothing, so the
    key looked broken. The radio's own empty calls are ATC's to answer ("say again")."""
    from localtc.sim_api import AtcAlert

    s, _, _ = service(None)
    alerts = s.bus.subscribe(AtcAlert)
    s._radio = INTERCOM
    asyncio.run(s._transcribe(np.zeros(800, dtype=np.float32)))  # 0.05 s
    s._radio = 1
    asyncio.run(s._transcribe(np.zeros(800, dtype=np.float32)))
    got = []
    while not alerts._queue.empty():
        got.append(alerts._queue.get_nowait())
    assert [a.kind for a in got] == ["intercom"] and "held only" in got[0].detail
