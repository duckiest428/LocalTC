"""The voices behind one interface (localtc.tts.providers): Piper and Kokoro given the same words, each person the
same voice every time, the radio and intercom as before, and every way a voice can fail falling back in the same order
(Kokoro when chosen, Piper, then text) without ever stopping ATC; the copilot in another language in that language's
own voice.

The real synthesizers aren't needed: Kokoro gets a fake engine. ``-m voices`` runs Piper and Kokoro for real (they
need their downloads) and checks they keep up with speech.
"""

import asyncio
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from localtc.bus import EventBus
from localtc.sim_api import AtcTransmission, AtisBroadcast, CrewSpeech, RadioChatter, Transcript
from localtc.tts import kokoro
from localtc.tts.aviation import digits_in, speakable
from localtc.tts.kokoro import KokoroVoices
from localtc.tts.library import alike, parts
from localtc.tts.persona import Casting, persona_for
from localtc.tts.player import Clip
from localtc.tts.providers import PiperVoices, TtsError, VoiceChain, check_audio
from localtc.tts.service import VoiceOut
from localtc.tts.synth import Speech

RATE = 22050
PHRASES = [
    "Delta 234, climb and maintain FL350, squawk 4521.",
    "Speedbird 12, runway 27L, cleared for takeoff, wind 270 at 8.",
    "American 45, turn left heading 250, descend and maintain 6,000, contact approach 119.2.",
    "Cessna 2LT, taxi to runway 34R via A, B, hold short of runway 34L.",
    "United 9, cleared to land runway 16C, altimeter 29.92.",
    "N172LT, information C is current.",
]


def tone(seconds: float = 0.5, rate: int = RATE) -> np.ndarray:
    return (0.5 * np.sin(np.arange(int(seconds * rate)) / 3)).astype(np.float32)


# --- fakes --------------------------------------------------------------------------------------------------------


@dataclass
class FakeSpeech:
    audio: np.ndarray
    rate: int = RATE
    latency_ms: float = 5.0


class FakeSynth:
    """Piper's synthesizer, deterministic: the audio depends on the words and the speaker."""

    speakers = 904

    def __init__(self) -> None:
        self.said: list[tuple[str, int | None]] = []

    def synthesize(self, text, speaker=None):
        self.said.append((text, speaker))
        seed = (len(text) * 31 + (speaker or 0)) % 97
        return FakeSpeech((0.5 * np.sin(np.arange(2205) / (2 + seed / 50))).astype(np.float32))


class Fake:
    """A provider that does what it's told: speak, fail with a kind, hang, or answer garbage."""

    local = True

    def __init__(self, pid: str, *, fail: str = "", delay: float = 0.0, audio=None, rate: int = 24000) -> None:
        self.id = self.name = pid
        self.fail, self.delay, self.audio, self.rate = fail, delay, audio, rate
        self.said: list[str] = []
        self.not_ready = ""

    def ready(self) -> str:
        return self.not_ready

    def synthesize(self, text, persona):
        self.said.append(text)
        if self.delay:
            time.sleep(self.delay)
        if self.fail == "crash":
            raise RuntimeError("synthesizer bug")
        if self.fail:
            raise TtsError(self.fail, "told to", retry_after=5.0)
        return Speech(tone(0.5, self.rate) if self.audio is None else self.audio, self.rate, 12.0, self.id, "v1")


class FakePlayer:
    def __init__(self) -> None:
        self.played: list[Clip] = []
        self.cuts: list[str] = []

    def play(self, clip: Clip) -> Clip:
        self.played.append(clip)
        threading.Timer(0.01, clip.done.set).start()
        return clip

    def cut(self, kind: str) -> None:
        self.cuts.append(kind)


class FakeTokenizer:
    """kokoro_onnx's tokenizer: the "phonemes" are the words themselves, so a test can read what was said."""

    def __init__(self) -> None:
        self.lang = ""

    def phonemize(self, text, lang="en-us"):
        self.lang = lang
        return text


class FakeKokoro:
    """kokoro_onnx.Kokoro: a style vector per voice, audio from create(). ``calls``: (text or phonemes, the language
    they're in, speed)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, float]] = []
        self.tokenizer = FakeTokenizer()

    def get_voice_style(self, name):
        return np.full((4, 1, 8), float(len(name)), dtype=np.float32)

    def create(self, text, voice, speed=1.0, lang="en-us", is_phonemes=False):
        self.calls.append((text, self.tokenizer.lang if is_phonemes else lang, speed))
        return tone(0.4, 24000), 24000


def speak(events, voices, *, settle: float = 0.15, **kw) -> FakePlayer:
    player = FakePlayer()

    async def main():
        bus = EventBus()
        service = VoiceOut(bus, voices, player, **kw)
        task = asyncio.create_task(service.run())
        await asyncio.sleep(0)
        for event in events:
            bus.publish(event)
            await asyncio.sleep(settle)
        bus.close()
        await task

    asyncio.run(main())
    return player


def atc(text: str, station: str = "Paine Tower", t: float = 1.0, **kw) -> AtcTransmission:
    return AtcTransmission(t=t, station=station, frequency_mhz=120.2, text=text, controller="tower", **kw)


# --- the words: aviation English, the same for every voice --------------------------------------------------------


@pytest.mark.parametrize(("text", "said"), [
    ("altimeter 29.92", "altimeter two niner point niner two"),
    ("maintain 1,500", "maintain one five zero zero"),
    ("climb FL350", "climb flight level three five zero"),
    ("runway 27L", "runway two seven left"),
    ("runway 16C", "runway one six center"),
    ("contact approach 119.2", "contact approach one one niner point two"),
    ("squawk 4521", "squawk four five two one"),
    ("N172LT", "november one seven two lima tango"),
    ("Cessna 2LT", "Cessna two lima tango"),
    ("taxi via A, B, hold short", "taxi via alpha, bravo, hold short"),
    ("information C.", "information charlie."),
    ("heading 090", "heading zero niner zero"),
    ("A Cessna is behind you", "A Cessna is behind you"),  # an article, not a taxiway
    ("I have the field", "I have the field"),
    ("cleared for takeoff", "cleared for takeoff"),
])
def test_aviation_words(text, said):
    assert speakable(text) == said


@pytest.mark.parametrize("text", PHRASES)
def test_no_number_is_left_for_a_voice_to_read_its_own_way_and_none_changes(text):
    words = speakable(text)
    assert not any(c.isdigit() for c in words)
    assert digits_in(words) == digits_in(text)  # every digit kept, in order
    assert speakable(words) == words  # already speakable: unchanged


def test_atcs_own_spoken_words_pass_through():
    spoken = "speedbird one two, runway two seven left, cleared for takeoff, wind two seven zero at eight."
    assert speakable(spoken) == spoken


@pytest.mark.parametrize("text", PHRASES)
def test_every_provider_is_given_the_identical_words(text):
    synth, kokoro_engine = FakeSynth(), FakeKokoro()
    providers = [KokoroVoices(Path("/nonexistent"), engine=kokoro_engine), PiperVoices(synth)]
    words = speakable(text)
    for provider in providers:
        speech = check_audio(provider.synthesize(words, persona_for("Paine Tower", manner="tower")), words)
        assert speech.audio.dtype == np.float32 and speech.audio.ndim == 1
    assert kokoro_engine.calls[0][0] == words
    assert synth.said[0][0] == words


def test_the_service_hands_every_provider_the_same_line_when_the_first_ones_fail():
    first, second, piper = Fake("first", fail="network"), Fake("kokoro", fail="timeout"), FakeSynth()
    chain = VoiceChain([first, second, PiperVoices(piper)])
    speak([atc("Delta 234, climb FL350.")], chain)
    assert first.said == second.said == [piper.said[0][0]] == ["Delta two three four, climb flight level three five zero."]


# --- the people: stable, different, regional ---------------------------------------------------------------------


def test_a_station_is_the_same_person_every_time():
    a = persona_for("Phoenix Tower", "atc", manner="tower:hurried", locale="en-US")
    assert a == persona_for("Phoenix Tower", "atc", manner="tower:hurried", locale="en-US")
    assert a.sex in ("F", "M") and -6 <= a.pitch <= 6
    assert persona_for("phoenix tower").sex == a.sex  # the name, whatever its case


def test_roles_are_different_people():
    keys = {persona_for("", role).key for role in ("copilot", "cabin", "ground_crew")}
    assert len(keys) == 3
    assert persona_for("", "copilot", sex="F").sex == "F" and persona_for("", "copilot", sex="male").sex == "M"
    atis = persona_for("Paine Field ATIS", "atis")
    assert atis.manner == "atis" and atis.pitch == 0  # the recording: even, no manner


def test_the_copilot_keeps_its_sex_in_every_provider():
    from localtc.tts.voices import sex_of

    for speaker in (235, 612, 149, 372):
        p = persona_for("", "copilot", piper_speaker=speaker)
        assert p.sex == sex_of(speaker)
        _, voice = KokoroVoices(Path("/x"), engine=FakeKokoro()).voice_for(p)
        assert voice[1] == p.sex.lower()  # af_/am_/bf_/bm_


def test_casting_gives_each_person_their_own_voice_while_there_are_enough():
    casting = Casting()
    pool = ["v1", "v2", "v3", "v4"]
    stations = ["Paine Tower", "Paine Ground", "Seattle Approach", "Seattle Center"]
    cast = [casting.cast(persona_for(s), pool) for s in stations]
    assert sorted(cast) == pool  # four people, four voices
    assert casting.cast(persona_for("Paine Tower"), pool) == cast[0]  # and each keeps theirs
    again = Casting()
    assert [again.cast(persona_for(s), pool) for s in stations] == cast  # the same flight, the same cast
    # A fifth: a new blend of the pool's voices, unlike the four (Spain's men are two Kokoro voices: Barajas Tower and
    # Madrid Departure were one man)
    fifth = casting.cast(persona_for("Boeing Tower"), pool)
    assert fifth not in cast and "+" in fifth and {name for name, _ in parts(fifth)} <= set(pool)


def test_the_pilots_own_pick_stands():
    casting = Casting()
    pool = ["v1", "v2", "v3"]
    assert casting.cast(persona_for("", "copilot", pick=1), pool) == "v2"
    assert casting.cast(persona_for("", "copilot", pick=1), pool) == "v2"


@pytest.mark.parametrize(("locale", "lang"), [("en-GB", "en-gb"), ("en-AU", "en-gb"), ("en-US", "en-us"), ("", "en-us"),
                                              ("en-CA", "en-us"), ("de-DE", "en-gb"), ("ja-JP", "en-us"),
                                              ("es-MX", "en-us")])
def test_kokoro_speaks_the_regions_english(locale, lang):
    engine = FakeKokoro()
    voices = KokoroVoices(Path("/x"), engine=engine)
    voices.synthesize("cleared to land", persona_for("Heathrow Tower", locale=locale))
    assert engine.calls[0][1] == lang


def test_kokoro_blends_are_voices_of_their_own():
    voices = KokoroVoices(Path("/x"), engine=FakeKokoro())
    blend = voices.style("am_michael+am_fenrir")
    assert np.allclose(blend, 0.6 * len("am_michael") + 0.4 * len("am_fenrir"))


# --- falling back -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["timeout", "quota", "rate_limit", "network", "unavailable", "auth", "error", "crash"])
def test_every_failure_falls_back_to_the_next_voice(kind):
    first, piper = Fake("kokoro", fail=kind), FakeSynth()
    chain = VoiceChain([first, PiperVoices(piper)])
    speech = chain.speak("cleared to land", persona_for("A Tower"))
    assert speech is not None and speech.provider == "piper"
    assert chain.status()[0]["failures"] == {"error" if kind == "crash" else kind: 1}


def test_the_fallback_order_is_the_library_then_piper():
    from localtc.app import voice_chain
    from localtc.config import Config

    cfg = Config()
    assert [p.id for p in voice_chain(cfg, FakeSynth()).providers] == ["kokoro", "piper"]
    cfg.tts.provider = "piper"
    assert [p.id for p in voice_chain(cfg, FakeSynth()).providers] == ["piper"]
    assert voice_chain(cfg, None) is None  # nothing at all: text only


def test_the_voice_library_whatever_was_chosen_before(tmp_path):
    """The voice library is the one voice: a settings file that chose Piper, Kokoro or Azure (taken out) loads with
    it, and so does one that chose a Piper voice that gave every station the same voice."""
    from localtc.config import Config, load_config

    assert Config().tts.provider == "library"
    for saved, provider in (('provider = "azure"\nkokoro = true', "library"), ('provider = "azure"', "library"),
                            ('provider = "piper"', "library"), ('provider = "kokoro"', "library")):
        settings = tmp_path / "settings.toml"
        settings.write_text(f'[tts]\n{saved}\nazure_region = "eastus"\ncache_mb = 10\nchatter_cloud = true\n'
                            'voice = "en_US-ryan-high"\n', encoding="utf-8")
        cfg = load_config(env={}, settings=settings)
        assert cfg.tts.provider == provider and cfg.tts.voice == "en_US-libritts_r-medium"


def test_a_failed_provider_rests_and_comes_back():
    clock = [0.0]
    first, piper = Fake("kokoro", fail="network"), FakeSynth()
    chain = VoiceChain([first, PiperVoices(piper)], clock=lambda: clock[0])
    chain.speak("one", persona_for("A Tower"))
    chain.speak("two", persona_for("A Tower"))
    assert first.said == ["one"]  # resting: not asked again at once
    clock[0] = 31.0
    first.fail = ""
    assert chain.speak("three", persona_for("A Tower")).provider == "kokoro"


def test_a_slow_voice_is_given_up_on_in_time_and_left_to_finish():
    slow, piper = Fake("kokoro", delay=0.6), FakeSynth()
    chain = VoiceChain([slow, PiperVoices(piper)], timeout_s=0.15)
    started = time.monotonic()
    assert chain.speak("one", persona_for("A Tower")).provider == "piper"
    assert time.monotonic() - started < 0.5  # not the slow one's 0.6 s
    assert chain.speak("two", persona_for("A Tower")).provider == "piper"  # resting after its time out
    assert slow.said == ["one"]


@pytest.mark.parametrize(("audio", "why"), [
    (np.zeros(0, dtype=np.float32), "no audio"),
    (np.full(1000, np.nan, dtype=np.float32), "not finite"),
    (np.zeros(24000, dtype=np.float32), "silent"),
    (tone(60, 24000), "for"),  # a minute of audio for a few words
    (np.ones((3, 3, 3), dtype=np.float32), "shape"),
])
def test_bad_audio_is_never_played(audio, why):
    bad, piper = Fake("kokoro", audio=audio), FakeSynth()
    chain = VoiceChain([bad, PiperVoices(piper)])
    assert chain.speak("cleared to land", persona_for("A Tower")).provider == "piper"
    assert why in chain.status()[0]["last_error"]


def test_audio_is_made_mono_float_within_range():
    stereo = np.stack([tone(0.5), tone(0.5)], axis=1) * 3
    speech = check_audio(Speech(stereo, RATE, 1.0, "x", "v"), "cleared to land")
    assert speech.audio.ndim == 1 and speech.audio.dtype == np.float32 and np.abs(speech.audio).max() <= 1.0
    pcm = (tone(0.5) * 32767).astype(np.int16)
    assert check_audio(Speech(pcm, RATE, 1.0, "x", "v"), "cleared").audio.dtype == np.float32


def test_with_no_voice_atc_is_text_and_carries_on():
    chain = VoiceChain([Fake("kokoro", fail="network"), Fake("piper", fail="unavailable")])
    player = speak([atc("cleared to land", t=1.0), atc("contact ground", t=2.0)], chain)
    assert player.played == [] and chain.text_only == 2


def test_a_voice_crashing_never_stops_the_next_line():
    class Flaky(Fake):
        def synthesize(self, text, persona):
            if "first" in text:
                raise MemoryError("out of memory")  # not even a TtsError
            return super().synthesize(text, persona)

    chain = VoiceChain([Flaky("kokoro"), Fake("piper")])
    player = speak([atc("first"), atc("second", t=2.0)], chain)
    assert len(player.played) == 2 and chain.status()[0]["failures"] == {"error": 1}


def test_the_service_survives_a_bug_of_its_own(monkeypatch):
    calls = []

    def render(self, text, who, kind, manner=None, local=False, **radio):
        calls.append(text)
        if len(calls) == 1:
            raise ValueError("bug")
        return Clip(tone(), RATE, kind)

    monkeypatch.setattr(VoiceOut, "render", render)
    player = speak([atc("one"), atc("two", t=2.0)], VoiceChain([Fake("p")]))
    assert len(calls) == 2 and len(player.played) == 1


def test_a_provider_that_isnt_ready_is_skipped_without_counting_as_a_call():
    first = Fake("kokoro")
    first.not_ready = "model not downloaded"
    chain = VoiceChain([first, PiperVoices(FakeSynth())])
    assert chain.speak("x ray", persona_for("A")).provider == "piper"
    row = chain.status()[0]
    assert row["calls"] == 0 and row["why"] == "model not downloaded" and not row["ready"]


def test_kokoro_without_its_download_says_so():
    voices = KokoroVoices(Path("/nonexistent"))
    assert voices.ready()
    with pytest.raises(TtsError) as exc:
        voices.synthesize("x", persona_for("A"))
    assert exc.value.kind == "unavailable"


# --- the radio and the intercom, whoever speaks -------------------------------------------------------------------


@pytest.mark.parametrize("rate", [22050, 24000])
def test_radio_and_intercom_are_kept_for_every_provider(rate):
    chain = VoiceChain([Fake("kokoro", rate=rate)])
    player = speak([
        atc("cleared to land"),
        RadioChatter(t=2.0, station="Paine Tower", frequency_mhz=120.2, speaker="pilot", callsign="Alaska 12", text="Alaska 12, wilco"),
        Transcript(t=3.0, text="Cleared to land, 2LT", source="copilot"),
        CrewSpeech(t=4.0, text="Flaps two."),
    ], chain)
    kinds = [c.kind for c in player.played]
    assert kinds == ["atc", "atc", "pilot", "intercom"]
    n = int(0.5 * rate)
    radio, chatter, pilot, intercom = player.played
    assert len(radio.audio) > n  # key-up and squelch tail
    assert len(pilot.audio) == n and len(intercom.audio) == n  # no squelch on our side, none on the intercom
    assert np.abs(radio.audio).max() == pytest.approx(0.9, abs=1e-3)
    assert np.abs(intercom.audio).max() == pytest.approx(0.8, abs=1e-3)
    assert all(c.rate == rate for c in player.played)


def test_the_atis_still_loops_and_stops():
    from localtc.sim_api import RadioTuned

    synth = FakeSynth()
    atis = AtisBroadcast(t=1.0, airport="EGLL", station="Heathrow", frequency_mhz=128.075, letter="C",
                         text="Heathrow information Charlie.", spoken="heathrow information charlie.", locale="en-GB")
    player = speak([atis, RadioTuned(t=9.0, frequency_mhz=121.9, controller="ground", station="Heathrow Ground")],
                   VoiceChain([PiperVoices(synth)]), settle=2.5)
    assert len(player.played) >= 2 and player.cuts == ["atis"] and len(synth.said) == 1


def test_each_station_speaks_its_regions_english():
    engine = FakeKokoro()
    chain = VoiceChain([KokoroVoices(Path("/x"), engine=engine)])
    speak([atc("cleared to land", station="Heathrow Tower", locale="en-GB"),
           atc("cleared to land", station="Paine Tower", t=2.0, locale="en-US")], chain)
    assert [c[1] for c in engine.calls] == ["en-gb", "en-us"]
    engine2 = FakeKokoro()
    speak([atc("cleared to land", station="Heathrow Tower", locale="en-GB")],
          VoiceChain([KokoroVoices(Path("/x"), engine=engine2)]), regional=False)
    assert engine2.calls[0][1] == "en-us"


def test_the_copilots_voice_is_its_own_in_every_provider():
    engine = FakeKokoro()
    voices = KokoroVoices(Path("/x"), engine=engine)
    chain = VoiceChain([voices])
    speak([CrewSpeech(t=1.0, text="Flaps two."), atc("cleared to land", t=2.0)], chain, crew_sex="F", crew_pick=0)
    assert voices.casting.given["pilot"] == "af_heart"  # the first of the female voices: the pilot's pick
    tower = next(v for k, v in voices.casting.given.items() if k.startswith("Paine Tower"))
    assert not alike(tower, "af_heart")  # (nor a blend with the copilot's voice in it)


# --- replay: the same flight sounds the same ---------------------------------------------------------------------


def flight() -> list:
    return [
        atc("Delta 234, cleared to land runway 27L.", station="Heathrow Tower", t=1.0, locale="en-GB"),
        atc("Delta 234, contact ground 121.9.", station="Heathrow Ground", t=2.0, locale="en-GB"),
        Transcript(t=3.0, text="Ground 121.9, Delta 234", source="copilot"),
        RadioChatter(t=4.0, station="Heathrow Ground", frequency_mhz=121.9, speaker="pilot", callsign="Speedbird 9",
                     text="Speedbird 9, holding short"),
    ]


@pytest.mark.parametrize("make", [lambda: PiperVoices(FakeSynth()), lambda: KokoroVoices(Path("/x"), engine=FakeKokoro())])
def test_a_replay_sounds_the_same(make):
    runs = []
    for _ in range(2):
        provider = make()
        player = speak(flight(), VoiceChain([provider]), settle=0.05)
        runs.append(([c.audio for c in player.played], dict(getattr(provider, "casting", Casting()).given)))
    (audio_a, cast_a), (audio_b, cast_b) = runs
    assert len(audio_a) == 4 and all(np.array_equal(a, b) for a, b in zip(audio_a, audio_b, strict=True))
    assert cast_a == cast_b


def test_the_clips_kept_for_replay_are_the_processed_audio(monkeypatch):
    from localtc.dsp.clips import CLIPS, clip_id

    monkeypatch.setattr(CLIPS, "enabled", True)
    CLIPS.clear()
    ev = atc("cleared to land")
    speak([ev], VoiceChain([Fake("kokoro")]))
    assert CLIPS.get(clip_id(ev)) is not None
    CLIPS.clear()


# --- latency and real time -----------------------------------------------------------------------------------------


def test_the_status_reports_latency_and_real_time_factor():
    chain = VoiceChain([Fake("kokoro")])
    for i in range(3):
        chain.speak(f"line {i}", persona_for("A"))
    row = chain.status()[0]
    assert row["latency_ms"] == 12 and row["rtf"] == pytest.approx(12 / 1000 / 0.5, abs=0.001)
    assert row["ok"] == 3 and row["speaking"]


def _downloaded():
    from localtc.tts.voices import DEFAULT_VOICE, default_voices_dir, installed

    return installed(DEFAULT_VOICE), kokoro.installed(default_voices_dir()) and not kokoro.available()


@pytest.mark.voices
def test_piper_and_kokoro_keep_up_with_speech():
    """On this PC, the real voices: each line synthesized faster than it's spoken (Kokoro's real-time factor about
    0.2-0.3 on a fast CPU, Piper's 0.03)."""
    from localtc.tts.synth import PiperSynth
    from localtc.tts.voices import DEFAULT_VOICE, default_voices_dir, voice_path

    piper_ok, kokoro_ok = _downloaded()
    if not (piper_ok and kokoro_ok):
        pytest.skip("needs the Piper voice and the Kokoro model downloaded")
    providers = [PiperVoices(PiperSynth(voice_path(DEFAULT_VOICE), rate=1.15)),
                 KokoroVoices(default_voices_dir(), rate=1.15, threads=4)]
    for provider in providers:
        if hasattr(provider, "load"):
            provider.load()
        provider.synthesize("radio check", persona_for("warm up"))
        for text in PHRASES[:3]:
            words = speakable(text)
            speech = check_audio(provider.synthesize(words, persona_for("Paine Tower", manner="tower")), words)
            seconds = len(speech.audio) / speech.rate
            assert speech.latency_ms / 1000 / seconds < (0.2 if provider.id == "piper" else 0.8), provider.id
            assert 1.0 < seconds < 15.0


def test_engine_tells_the_voice_its_regions_english():
    from localtc.atc_core.region import accent

    assert accent("EGLL") == "en-GB" and accent("YSSY") == "en-AU" and accent("KSEA") == "en-US"
    assert accent("CYYZ") == "en-CA" and accent("EIDW") == "en-IE" and accent("VIDP") == "en-IN"
    assert accent("LFPG") == "fr-FR" and accent("") == ""  # France's controllers in a French voice; none: none in particular


def test_old_recordings_without_a_locale_still_load():
    import msgspec

    from localtc.sim_api import BusEvent

    raw = b'{"type":"atc_transmission","t":1.0,"station":"Paine Tower","frequency_mhz":120.2,"text":"hi"}'
    ev = msgspec.json.decode(raw, type=BusEvent)
    assert ev.locale == ""


def test_abbreviations_are_said_as_letters_not_the_phonetic_alphabet():
    assert speakable("Transition level, Q N H one zero one five set.") == "Transition level, QNH one zero one five set."
    assert speakable("expect I L S runway two seven left") == "expect ILS runway two seven left"
    assert speakable("taxi via A, B") == "taxi via alpha, bravo"


def test_no_whispering_kokoro_voice():
    """af_nicole whispers: a pilot on the radio with it sounded awful."""
    from localtc.languages import LANGUAGES
    from localtc.tts.library import VOICES

    assert not any("af_nicole" in voice for pools in VOICES.values() for pool in pools.values() for voice in pool)
    assert not any("af_nicole" in voice for lang in LANGUAGES.values() for voice in (*lang.women, *lang.men))


# --- the copilot in the pilot's language ---------------------------------------------------------------------------


def test_every_language_has_a_voice_pack_of_its_own():
    from localtc.languages import LANGUAGES

    packs = set()
    for lang in LANGUAGES.values():
        if lang.code == "en":
            continue
        assert lang.women and lang.men and lang.sample and lang.espeak, lang.code
        assert lang.piper_pool("F") and lang.piper_pool("M"), lang.code  # Piper stands in for the library's
        for voice in lang.voices:
            assert voice.split("-")[0].split("_")[0] == lang.code, voice  # a voice of that language, not English
        packs.add(lang.voices)
    assert len(packs) == len(LANGUAGES) - 1  # no two languages share one


def test_the_copilot_in_another_language_speaks_with_its_packs_voice_of_its_sex(monkeypatch, tmp_path):
    from localtc.languages import LANGUAGES
    from localtc.tts import synth as synth_module

    loaded = []

    class Synth(FakeSynth):
        def __init__(self, path, rate=1.0):
            super().__init__()
            self.voice_file = Path(path)
            loaded.append(Path(path).stem)

    monkeypatch.setattr(synth_module, "PiperSynth", Synth)
    for voice in LANGUAGES["es"].voices + LANGUAGES["de"].voices:
        (tmp_path / f"{voice}.onnx").write_bytes(b"x")
        (tmp_path / f"{voice}.onnx.json").write_text("{}")
    english = FakeSynth()
    piper = PiperVoices(english, voices_dir=tmp_path)
    woman = piper.synthesize("Hola", persona_for("", "copilot", sex="F", language="es"))
    man = piper.synthesize("Hola", persona_for("", "copilot", sex="M", language="es"))
    # (Spanish: the library's voices first; Piper stands in with the pack's first of each sex.)
    assert woman.voice == "es_MX-claude-high" and man.voice == "es_ES-sharvard-medium#0"
    assert piper._spoken["es_ES-sharvard-medium"].said == [("Hola", 0)]
    assert piper.synthesize("Hallo", persona_for("", "copilot", sex="M", language="de")).voice == "de_DE-thorsten-medium"
    assert piper.synthesize("Hallo", persona_for("", "copilot", sex="F", language="de")).voice == "de_DE-kerstin-medium"
    assert english.said == []  # never the English voice reading another language
    with pytest.raises(TtsError):  # and Kokoro steps aside for Piper where it doesn't speak the language well
        KokoroVoices(Path("/x"), engine=FakeKokoro()).synthesize("Hej", persona_for("", "copilot", language="sv"))
    with pytest.raises(TtsError):  # nor where the copilot's own voice is Piper's (German)
        KokoroVoices(Path("/x"), engine=FakeKokoro()).synthesize("Hallo", persona_for("", "copilot", sex="M", language="de"))


def test_the_voice_library_speaks_the_copilots_language_where_kokoro_speaks_it_well():
    engine = FakeKokoro()
    voices = KokoroVoices(Path("/x"), engine=engine)
    speech = voices.synthesize("Ciao, sono il tuo copilota.", persona_for("", "copilot", sex="F", language="it"))
    assert engine.calls[-1][:2] == ("Ciao, sono il tuo copilota.", "it") and speech.voice == "if_sara"
    speech = voices.synthesize("你好", persona_for("", "copilot", sex="M", language="zh"))
    assert engine.calls[-1][1] == "cmn" and speech.voice == "zm_yunjian"  # Mandarin's men: the library's
    assert voices.speaks("fr") and not voices.speaks("nl") and not voices.speaks("ru") and not voices.speaks("sv")


def test_a_language_not_downloaded_yet_is_fetched_meanwhile_and_the_line_is_text(monkeypatch, tmp_path):
    from localtc.languages import LANGUAGES
    from localtc.tts import voices

    fetched = []
    monkeypatch.setattr(voices, "download", lambda voice, d=None, progress=None: fetched.append(voice))
    piper = PiperVoices(FakeSynth(), voices_dir=tmp_path)
    with pytest.raises(TtsError) as exc:
        piper.synthesize("Bonjour", persona_for("", "copilot", sex="F", language="fr"))
    assert exc.value.kind == "unavailable"
    for _ in range(50):
        if len(fetched) == len(LANGUAGES["fr"].voices):
            break
        time.sleep(0.02)
    assert fetched == list(LANGUAGES["fr"].voices)  # the whole pack, every voice


# --- each language's voices: the copilot the best, everyone else their own ----------------------------------------


class Recorder:
    """A provider that says every line, and remembers the voice each persona was cast."""

    id, name, local = "kokoro", "Recorder", True

    def __init__(self) -> None:
        self.cast: dict[str, str] = {}

    def ready(self) -> str:
        return ""

    def synthesize(self, text, persona):
        self.cast[persona.key] = persona.voice
        return Speech(tone(0.4, 24000), 24000, 1.0, self.id, persona.voice)


def test_everyone_speaking_another_language_has_a_voice_of_their_own():
    from localtc.languages import LANGUAGES

    for code in ("de", "fr", "nl", "pl", "ru"):
        lang, rec = LANGUAGES[code], Recorder()
        chain = VoiceChain([rec])
        chain.speak("Hallo", persona_for("", "copilot", sex="M", language=code))
        stations = ["Tower", "Ground", "Radar", "Approach", "Delivery"][:len(lang.pool("M")) - 1]
        for station in stations:
            chain.speak("Hallo", persona_for(f"City {station}", sex="M", language=code))
        assert rec.cast["pilot"] == lang.pool("M")[0], code  # the copilot: the best of its sex
        given = [rec.cast[f"City {s}"] for s in stations]
        assert len(set(given)) == len(given) and lang.pool("M")[0] not in given, (code, given)  # no two alike
        chain.speak("Hallo again", persona_for(f"City {stations[0]}", sex="M", language=code))
        assert rec.cast[f"City {stations[0]}"] == given[0]  # and each keeps theirs


def test_the_cabin_crew_keep_their_own_voice_where_the_library_speaks_the_language():
    from localtc.tts.library import VOICES
    from localtc.tts.providers import OWN_VOICE

    rec = Recorder()
    chain = VoiceChain([rec])
    chain.speak("Mesdames et messieurs", persona_for("purser", "cabin", sex="F", language="fr", locale="fr-FR"))
    assert rec.cast["purser"] == OWN_VOICE
    engine = FakeKokoro()
    purser = chain.in_language(persona_for("purser", "cabin", sex="F", language="fr", locale="fr-FR"))
    speech = KokoroVoices(Path("/x"), engine=engine).synthesize("Mesdames et messieurs", purser)
    assert engine.calls[-1][1] == "fr-fr" and speech.voice in VOICES["fr"]["F"]  # their French accent's voice, as in English


def test_the_voice_library_speaks_only_its_own_voices_of_a_language_and_piper_stands_in(monkeypatch, tmp_path):
    import dataclasses

    from localtc.languages import KOKORO, LANGUAGES
    from localtc.tts import synth as synth_module

    lang = next(lang for lang in LANGUAGES.values() if lang.kokoro)
    library = next(v for v in lang.pool("F") + lang.pool("M") if v.startswith(KOKORO))
    sex = "F" if library in lang.pool("F") else "M"
    engine = FakeKokoro()
    who = dataclasses.replace(persona_for("City Tower", sex=sex, language=lang.code), voice=library)
    assert KokoroVoices(Path("/x"), engine=engine).synthesize("x", who).voice == library.removeprefix(KOKORO)
    assert engine.calls[-1][1] == lang.espeak

    class Synth(FakeSynth):
        def __init__(self, path, rate=1.0):
            super().__init__()
            self.voice_file = Path(path)

    monkeypatch.setattr(synth_module, "PiperSynth", Synth)
    for voice in lang.voices:
        (tmp_path / f"{voice}.onnx").write_bytes(b"x")
        (tmp_path / f"{voice}.onnx.json").write_text("{}")
    stand_in = PiperVoices(FakeSynth(), voices_dir=tmp_path).synthesize("x", who)
    assert stand_in.voice in lang.piper_pool(sex)  # the library's voice stood in for by one of its sex
    piper_only = next((v for v in lang.pool(sex) if not v.startswith(KOKORO)), None)
    if piper_only:
        with pytest.raises(TtsError):  # and a Piper voice of the language is Piper's to speak
            KokoroVoices(Path("/x"), engine=engine).synthesize("x", dataclasses.replace(who, voice=piper_only))


def test_new_voices_of_a_language_on_this_pc_are_offered(tmp_path):
    from localtc import models
    from localtc.config import Config
    from localtc.languages import LANGUAGES

    cfg = Config()
    cfg.tts.voices_dir, cfg.tts.provider, cfg.crew.language = str(tmp_path), "piper", "de"
    lang = LANGUAGES["de"]
    assert models.voice_update(cfg) is None  # never downloaded: not new, it comes when first needed
    for voice in lang.voices[:1]:
        (tmp_path / f"{voice}.onnx").write_bytes(b"x")
        (tmp_path / f"{voice}.onnx.json").write_text("{}")
    update = models.voice_update(cfg)
    assert update["kinds"] == ["voice_lang"] and update["parts"][0]["count"] == len(lang.voices) - 1 and update["mb"] > 0
    for voice in lang.voices:
        (tmp_path / f"{voice}.onnx").write_bytes(b"x")
        (tmp_path / f"{voice}.onnx.json").write_text("{}")
    assert models.voice_update(cfg) is None  # all in


def test_a_new_voice_library_is_offered_where_an_older_one_is(tmp_path):
    from localtc import models
    from localtc.config import Config
    from localtc.tts import kokoro

    cfg = Config()
    cfg.tts.voices_dir, cfg.tts.provider, cfg.crew.language = str(tmp_path), "library", ""
    if kokoro.available():
        pytest.skip(kokoro.available())
    assert models.voice_update(cfg) is None  # none at all: the setup downloads it, nothing new
    (tmp_path / "kokoro").mkdir()
    (tmp_path / "kokoro" / "voices-v0.9.bin").write_bytes(b"x")
    update = models.voice_update(cfg)
    assert update["kinds"] == ["kokoro"] and update["mb"] > 300


def test_a_line_in_a_piper_voice_of_a_language_never_rests_the_voice_library():
    """Kokoro stepping aside for a German line in Piper's voice was a failure: it rested 30 s, English ATC too."""

    class Library(Recorder):
        def takes(self, persona):
            return not persona.foreign or persona.voice.startswith("kokoro:")

    class Pack(Recorder):
        id, name = "piper", "Pack"

    library, pack = Library(), Pack()
    chain = VoiceChain([library, pack])
    chain.speak("Hallo", persona_for("", "copilot", sex="M", language="de"))  # Thorsten: Piper's
    assert pack.cast["pilot"] == "de_DE-thorsten-medium" and "pilot" not in library.cast
    assert chain.states["kokoro"].failures == {} and chain.states["kokoro"].until == 0
    chain.speak("Lufthansa four two one, cleared to land", persona_for("Frankfurt Tower"))
    assert "Frankfurt Tower" in library.cast  # English: the library at once


def test_the_atis_and_the_cabin_are_kept_to_play_again():
    from localtc.dsp.clips import CLIPS, clip_id
    from localtc.sim_api import CabinSpeech

    atis = AtisBroadcast(t=1.0, airport="EGLL", station="Heathrow", frequency_mhz=128.075, letter="C",
                         text="Heathrow information Charlie.", spoken="heathrow information charlie.", locale="en-GB")
    pa = CabinSpeech(t=2.0, text="Ladies and gentlemen, welcome aboard. Please take your seats.", speaker="Claire")
    CLIPS.enabled = True
    try:
        speak([atis, pa], VoiceChain([PiperVoices(FakeSynth())]), settle=1.0)
        assert CLIPS.get(clip_id(atis)) is not None and CLIPS.get(clip_id(pa)) is not None
    finally:
        CLIPS.enabled = False
        CLIPS.clear()
