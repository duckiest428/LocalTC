"""The crew's voices are theirs alone, each sector is a person of its own, more voices where there are more
controllers, and the voices resampled without losing their top."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

from test_tts_providers import FakeKokoro, FakeSynth, speak  # noqa: E402

from localtc.dsp.radio import resample  # noqa: E402
from localtc.sim_api import CabinSpeech, CrewSpeech, RadioChatter  # noqa: E402
from localtc.tts import library  # noqa: E402
from localtc.tts.accents import ACCENTS, accent_for  # noqa: E402
from localtc.tts.kokoro import KokoroVoices  # noqa: E402
from localtc.tts.persona import Casting, persona_for  # noqa: E402
from localtc.tts.providers import PiperVoices, VoiceChain  # noqa: E402
from localtc.tts.service import VoiceOut  # noqa: E402
from localtc.tts.voices import controller_key  # noqa: E402

KOKORO = {"af_alloy", "af_aoede", "af_bella", "af_heart", "af_jessica", "af_kore", "af_nova", "af_river", "af_sarah",
          "af_sky", "am_adam", "am_echo", "am_eric", "am_fenrir", "am_liam", "am_michael", "am_onyx", "am_puck",
          "am_santa", "bf_alice", "bf_emma", "bf_isabella", "bf_lily", "bm_daniel", "bm_fable", "bm_george", "bm_lewis",
          "ef_dora", "em_alex", "em_santa", "ff_siwis", "hf_alpha", "hf_beta", "hm_omega", "hm_psi", "if_sara",
          "im_nicola", "jf_alpha", "jf_gongitsune", "jf_nezumi", "jf_tebukuro", "jm_kumo", "pf_dora", "pm_alex",
          "pm_santa", "zf_xiaobei", "zf_xiaoni", "zf_xiaoxiao", "zf_xiaoyi", "zm_yunjian", "zm_yunxi", "zm_yunxia",
          "zm_yunyang"}
WOMEN = ("af", "bf", "ef", "ff", "hf", "if", "jf", "pf", "zf")


def test_a_blend_says_how_much_of_each():
    assert library.parts("af_heart") == [("af_heart", 1.0)]
    assert library.parts("am_puck+am_echo") == [("am_puck", 0.6), ("am_echo", 0.4)]
    assert library.parts("am_puck+am_echo@75") == [("am_puck", 0.75), ("am_echo", 0.25)]
    assert library.alike("am_michael", "am_puck+am_michael@75")  # a quarter of the copilot is still the copilot
    assert library.alike("am_michael+am_fenrir", "am_michael")
    assert not library.alike("am_puck+am_echo", "am_fenrir+am_onyx")


def test_kokoro_mixes_a_blend_by_its_shares():
    k = KokoroVoices(Path("/x"), engine=FakeKokoro())
    k.engine.get_voice_style = lambda name: np.full(4, {"a": 1.0, "b": 0.0}[name])
    assert np.allclose(k.style("a+b@75"), 0.75) and np.allclose(k.style("a+b"), 0.6)


def test_no_controller_is_ever_given_the_copilots_voice_or_one_like_it():
    casting = Casting()
    copilot = persona_for("pilot", "copilot", sex="M", pick=0, locale="en-US")
    us = list(library.voices_for(accent_for("en-US"), "M"))
    crew, first = us, len(library.voices_for(accent_for("en-US"), "M", crew=True))
    mine = casting.cast(copilot, crew, first)
    assert mine == "am_michael"
    for i in range(60):  # far more controllers than voices
        voice = casting.cast(persona_for(f"Center {i}", "atc", sex="M", locale="en-US"), us)
        assert not library.alike(voice, mine), (i, voice)
    for i in range(20):  # nor another flight's pilot
        assert not library.alike(casting.cast(persona_for(f"chatter N{i}", "chatter", sex="M", locale="en-US"), us), mine)


def test_the_cabin_and_the_ramp_keep_theirs_and_nobody_after_them_has_it():
    casting = Casting()
    pool = list(library.voices_for(accent_for("en-GB"), "F"))
    purser = casting.cast(persona_for("cabin Grace", "cabin", sex="F", locale="en-GB"), pool, 5)
    for i in range(40):
        assert not library.alike(casting.cast(persona_for(f"Tower {i}", "atc", sex="F", locale="en-GB"), pool), purser)


def test_the_crew_never_takes_a_controllers_voice_either():
    casting = Casting()
    own = list(library.voices_for(accent_for("fr-FR"), "F", crew=True))
    pool = [*own, *(v for v in library.voices_for(accent_for("fr-FR"), "F") if v not in own)]
    held = {casting.cast(persona_for(f"Paris {i}", "atc", sex="F", locale="fr-FR"), own) for i in range(len(own))}
    purser = casting.cast(persona_for("cabin Elise", "cabin", sex="F", locale="fr-FR"), pool, len(own))
    if len(pool) > len(own):  # the controllers took every one of the crew's: the purser has one of the others
        assert purser not in held


def test_the_copilots_voice_is_reserved_before_anyone_speaks_and_moves_when_chosen_anew():
    voices = KokoroVoices(Path("/x"), engine=FakeKokoro())
    chain = VoiceChain([voices])
    import asyncio

    from localtc.bus import EventBus

    out = VoiceOut(EventBus(), chain, object(), crew_sex="M", crew_pick=0, crew_locale="en-US")
    assert voices.casting.given["pilot"] == "am_michael" and "am_michael" in chain.locks
    out.crew_pick = 1
    out.reserve_copilot()
    assert voices.casting.given["pilot"] != "am_michael" and "am_michael" not in chain.locks
    asyncio.run(asyncio.sleep(0))


def test_the_crews_voices_lock_the_same_set_in_every_language():
    voices = KokoroVoices(Path("/x"), engine=FakeKokoro())
    chain = VoiceChain([voices])
    assert voices.casting.locks is chain.locks
    copilot = chain.in_language(persona_for("pilot", "copilot", sex="F", language="de"))
    assert copilot.voice.removeprefix("kokoro:") in chain.locks or not copilot.voice.startswith("kokoro:")


def test_piper_keeps_the_crews_speakers_from_the_controllers():
    piper = PiperVoices(FakeSynth())
    piper.synth.speakers = 904
    copilot = persona_for("pilot", "copilot", sex="M", piper_speaker=piper.speakers[3])
    piper.lock(copilot)
    for i in range(200):
        assert piper.speaker(persona_for(f"Station {i}", "atc")) != piper.speakers[3]


def test_each_sector_is_a_controller_of_its_own_and_its_frequency_one_person():
    assert controller_key("Denver Center", 133.45) != controller_key("Denver Center", 128.5)
    assert controller_key("Denver Center", 133.45) == controller_key("Denver Center", 133.450)
    assert controller_key("Denver Center", 133.45, 2).endswith("#2") and controller_key("X", 0.0) == "X"
    voices = KokoroVoices(Path("/x"), engine=FakeKokoro())
    speak([atc_on("Denver Center", 133.45, "climb flight level three five zero", 1.0),
           atc_on("Denver Center", 128.5, "descend flight level two four zero", 2.0),
           RadioChatter(t=3.0, station="Denver Center", frequency_mhz=133.45, speaker="atc", callsign="United 9",
                        text="United 9, climb flight level three four zero")], VoiceChain([voices]))
    sectors = {k: v for k, v in voices.casting.given.items() if k.startswith("Denver Center")}
    assert len(sectors) == 2 and len(set(sectors.values())) == 2  # two people, the chatter on 133.45 the first of them


def atc_on(station: str, mhz: float, text: str, t: float):
    from localtc.sim_api import AtcTransmission

    return AtcTransmission(t=t, station=station, frequency_mhz=mhz, text=text, controller="center", locale="en-US")


def test_the_copilot_and_the_cabin_crew_are_never_heard_in_a_controllers_voice():
    voices = KokoroVoices(Path("/x"), engine=FakeKokoro())
    chain = VoiceChain([voices])
    events = [CrewSpeech(t=0.5, text="Flaps one."),
              CabinSpeech(t=0.6, text="Cabin crew, doors to automatic.", speaker="Grace", sex="F", channel="pa"),
              *(atc_on(f"Station {i}", 118.0 + i / 10, "contact ground", 1.0 + i) for i in range(12))]
    speak(events, chain, crew_sex="M", crew_pick=0, crew_locale="en-US", settle=0.05)
    crew = [v for k, v in voices.casting.given.items() if voices.casting.roles[k] in ("copilot", "cabin")]
    others = [v for k, v in voices.casting.given.items() if voices.casting.roles[k] not in ("copilot", "cabin")]
    assert crew and others and not any(library.alike(a, b) for a in crew for b in others)


def test_more_voices_where_there_are_more_controllers_and_every_one_kokoros_of_its_sex():
    for accent_id, more in library.MORE.items():
        assert accent_id in ACCENTS
        for sex, extra in more.items():
            base = library.VOICES[accent_id][sex]
            assert not set(extra) & set(base), accent_id
            for voice in extra:
                names = [n for n, _ in library.parts(voice)]
                assert all(n in KOKORO for n in names), voice
                assert all(n.startswith(WOMEN) == (sex == "F") for n in names), voice
                assert "af_nicole" not in voice  # (it whispers)
    us, gb = accent_for("en-US"), accent_for("en-GB")
    assert len(library.voices_for(us, "M")) > len(library.voices_for(gb, "M")) >= len(library.voices_for(accent_for("en-IE"), "M"))
    assert len(library.voices_for(us, "M")) >= 20 and len(library.voices_for(accent_for("de-DE"), "M")) >= 16


def test_the_crews_pools_are_as_they_were_so_a_copilots_voice_never_moves():
    for accent_id, pools in library.VOICES.items():
        for sex in ("F", "M"):
            assert library.voices_for(ACCENTS[accent_id], sex, crew=True) == pools[sex]
            assert library.voices_for(ACCENTS[accent_id], sex)[:len(pools[sex])] == pools[sex]


def test_resampling_keeps_the_voice_band_limited_and_its_length():
    rate = 24000
    t = np.arange(rate) / rate
    for hz in (300.0, 1000.0, 5000.0, 9000.0):
        x = np.sin(2 * np.pi * hz * t).astype(np.float32)
        y = resample(x, rate, 48000)
        ideal = np.sin(2 * np.pi * hz * np.arange(len(y)) / 48000)
        assert len(y) == 48000 and np.max(np.abs(y[1000:-1000] - ideal[1000:-1000])) < 1e-3, hz
    # down: what the new rate can't carry is gone, not folded back as a whistle
    x = (np.sin(2 * np.pi * 1000 * t) + np.sin(2 * np.pi * 10000 * t)).astype(np.float32)
    y = resample(x, rate, 16000)
    spectrum = np.abs(np.fft.rfft(y[1000:-1000]))
    f = np.fft.rfftfreq(len(y) - 2000, 1 / 16000)
    assert spectrum[np.abs(f - 6000) < 50].max() < spectrum[np.abs(f - 1000) < 50].max() * 0.01  # (6 kHz: 10 kHz folded)
    assert len(resample(np.zeros(0, np.float32), rate, 48000)) == 0 and resample(x, rate, rate) is not None


def test_other_flights_pilots_dont_use_up_the_voices_nor_sound_alike():
    """Helsinki, two hours in: every voice had gone to a pilot met once, and three pilots in a row on the tower had
    bm_fable, bm_fable+bm_george and bm_george+bm_fable@75 ("hearing multiple of the same voices, it's rough")."""
    from localtc.tts.accents import ACCENTS
    from localtc.tts.library import parts, voices_for
    from localtc.tts.persona import CHATTER_KEPT, Casting, Persona

    pool = list(voices_for(ACCENTS["fi"], "M"))
    casting = Casting()
    tower = casting.cast(Persona("Helsinki Tower 118.600", role="atc"), pool)
    voices = [casting.cast(Persona(f"Finnair {n}", role="chatter"), pool) for n in range(60)]
    main = [parts(v)[0][0] for v in voices]
    for i in range(1, len(voices)):
        assert main[i] != main[i - 1], (i, voices[i - 1], voices[i])  # never the same main voice twice running
        assert main[i] != parts(tower)[0][0], (i, voices[i], tower)
    assert sum(1 for who in casting.roles.values() if who == "chatter") <= CHATTER_KEPT
