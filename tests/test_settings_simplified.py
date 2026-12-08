"""Settings LocalTC decides itself now (2026-12-04): what a saved file can't turn off, the language model's waits by its
pace on this PC, the cabin repeating in the radio's language, the companion's network options with the companion."""

from types import SimpleNamespace

from localtc.atc_core.llm.backend import MIN_WAIT_S, patience, waits
from localtc.config import load_config


def test_a_saved_file_cant_turn_off_what_is_always_on(tmp_path, monkeypatch):
    saved = tmp_path / "settings.toml"
    saved.write_text("[atc]\nchatter = false\nradio_range = false\npersonalities = false\nhumanize = false\n[cabin]\nenglish_too = false\n"
                     "[cloud]\ncopilot = false\n[crew]\nbeyond_facts = false\nllm = \"off\"\n[llm]\ntimeout_s = 30.0\n"
                     "[account]\ncompanion = false\ncompanion_lan = true\n", encoding="utf-8")
    cfg = load_config(settings=saved)
    assert cfg.atc.chatter and cfg.atc.radio_range and cfg.atc.personalities and cfg.atc.humanize and cfg.cabin.english_too
    assert cfg.cloud.copilot and cfg.crew.beyond_facts and cfg.crew.llm != "off" and cfg.llm.timeout_s != 30.0
    assert not cfg.account.companion_lan and not cfg.account.companion_remote_map  # with the companion, off


def test_the_waits_follow_the_models_pace_both_ways():
    quick, slow = SimpleNamespace(pace_s=0.8), SimpleNamespace(pace_s=9.8)
    assert waits(quick, 4.0, 6.0, 15.0)[0] == MIN_WAIT_S  # a quick PC: less than the old fixed 4 s
    timeout, budget = waits(slow, 4.0, 6.0, 15.0)
    assert timeout > 20.0 and budget >= timeout  # a slow one: more, past the old 15 s cap
    assert patience(slow, 15.0) > 15.0 and patience(quick, 15.0) == 15.0
    assert waits(SimpleNamespace(), 4.0, 6.0, 15.0) == (4.0, 6.0)  # not measured yet: the defaults


def test_announcements_repeat_in_the_radios_language():
    from localtc.crew.cabin import CabinCrew, CabinSettings, Facts

    def crew(airline: str, repeat: str) -> CabinCrew:
        c = CabinCrew(CabinSettings(repeat_in=repeat), lambda: Facts(callsign=airline + "123"), seed=1)
        return c

    assert crew("BAW", "de").languages()[:2] == ("en", "de")  # an English airline, ATC in German: then German
    assert crew("DLH", "").languages()[-1] == "en"  # Lufthansa, ATC in English: German, then English
    assert crew("DLH", "de").languages() == ("de",)  # ... and in German: once is enough


def test_an_existing_pilots_file_loses_what_isnt_theirs_any_more_and_keeps_the_rest(tmp_path):
    import msgspec

    from localtc.config import tidy_settings

    saved = tmp_path / "settings.toml"
    saved.write_text("[llm]\ntimeout_s = 20.0\nbudget_s = 25.0\npatience_s = 35.0\n[cloud]\ncopilot = false\n"
                     "[crew]\npersonality = \"marcus\"\n[atc]\nhumanize = false\nstrict_callsign = true\n", encoding="utf-8")
    before = load_config(settings=saved)
    assert tidy_settings(path=saved) and not tidy_settings(path=saved)  # (once: then there's nothing to take out)
    text = saved.read_text(encoding="utf-8")
    assert "timeout_s" not in text and "copilot" not in text and "humanize" not in text
    assert 'personality = "marcus"' in text and "strict_callsign = true" in text
    assert msgspec.to_builtins(load_config(settings=saved)) == msgspec.to_builtins(before)


def test_speakers_the_built_in_simconnect_and_the_voices_speed_are_always_used(tmp_path):
    saved = tmp_path / "settings.toml"
    saved.write_text("[live]\nconnection = \"dll\"\n[mixer]\nsidetone = 0.4\n[tts]\nrate = 1.4\n", encoding="utf-8")
    cfg = load_config(settings=saved)
    assert cfg.live.connection == "builtin" and cfg.mixer.sidetone == 0.0 and cfg.tts.rate == 1.15
