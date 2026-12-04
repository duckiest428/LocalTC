"""Regressions from a tester's flights out of Bandar Abbas (MSFS 2024, 2026-12-04): the tower, the only controller
there, never gave the IFR clearance however it was asked ("unable, clearance not available"); a squawk asked for as
"our assigned transponder"; and a PC that froze whole, screens black, the moment a call went to Whisper on the graphics
card beside the sim."""

import numpy as np
from test_engine import parked_engine, say, transmissions
from test_kden_klax_fixes import _fake_whisper

from localtc.atc_core.llm.triggers import trigger
from localtc.atc_core.readback import GrammarInterpreter, InterpretContext
from localtc.atc_core.values import Callsign

GB = 1024**3


def test_a_clearance_asked_of_the_tower_is_in_phase():
    """With no delivery or ground, "IFR to Sanandaj, requesting clearance" to the tower went to the model as out of
    phase, and the model's timeout made it "unable"."""
    text = "Bandar Abbass Tower, IRZ534 is requesting clearance IFR to Sanandaj"
    context = InterpretContext(station="Bandar Abbass Tower", station_role="tower", phase="PARKED",
                               callsign=Callsign.named("IRZ534"))
    grammar = GrammarInterpreter().interpret(text, None, context)
    assert grammar.intent == "request_ifr_clearance"
    assert trigger(grammar, text, 0.9, context=context) != "out_of_phase"


def test_the_assigned_transponder_is_the_squawk():
    engine, own = parked_engine(destination="KBFI", cruise_ft=12000)
    transmissions(say(engine, own, 5, "Paine Clearance, 172LT, IFR to Boeing Field, ready to copy"))
    squawk = engine.state.assignments.squawk
    answer = transmissions(say(engine, own, 40, "What is our assigned transponder? 172LT."))
    assert answer and squawk and squawk in answer[0].text, answer


def test_whisper_hears_a_call_on_the_cpu_when_the_sim_needs_the_card(monkeypatch, tmp_path):
    whisper, made = _fake_whisper(monkeypatch, tmp_path, fails_on_card=False)
    free = [6 * GB]
    w = whisper.WhisperTranscriber("small.en", device="cuda", compute_type="float16", models_dir=tmp_path,
                                   card_memory=lambda: (free[0], 8 * GB))
    w.warm_up()
    assert w.choice.device == "cuda" and made == ["cuda"]
    w.transcribe(np.zeros(3 * 16000, dtype=np.float32))
    assert made == ["cuda"]  # room enough: the card
    free[0] = int(1.2 * GB)  # a new airport loading in the sim
    w.transcribe(np.zeros(3 * 16000, dtype=np.float32))
    assert made == ["cuda", "cpu"] and w.choice.device == "cuda"  # this call on the CPU; the card kept for the next
    free[0] = 6 * GB
    w.transcribe(np.zeros(3 * 16000, dtype=np.float32))
    assert made == ["cuda", "cpu"]


def test_whisper_loads_on_the_cpu_when_the_card_has_no_room(monkeypatch, tmp_path):
    whisper, made = _fake_whisper(monkeypatch, tmp_path, fails_on_card=False)
    w = whisper.WhisperTranscriber("small.en", device="cuda", compute_type="float16", models_dir=tmp_path,
                                   card_memory=lambda: (int(1.5 * GB), 8 * GB))
    w.warm_up()
    assert w.choice.device == "cpu" and made == ["cpu"] and not whisper.card_failed()


def test_whisper_on_the_card_when_its_memory_cant_be_told(monkeypatch, tmp_path):
    whisper, made = _fake_whisper(monkeypatch, tmp_path, fails_on_card=False)
    w = whisper.WhisperTranscriber("small.en", device="cuda", compute_type="float16", models_dir=tmp_path,
                                   card_memory=lambda: None)
    w.warm_up()
    w.transcribe(np.zeros(3 * 16000, dtype=np.float32))
    assert made == ["cuda"]


def test_asked_whether_the_plan_is_on_file_atc_says_so_and_offers_the_clearance():
    engine, own = parked_engine(destination="KBFI", cruise_ft=12000)
    (answer,) = transmissions(say(engine, own, 5, "Paine Clearance, do you have our flight plan? 172LT."))
    assert "IFR to Boeing Field on file" in answer.text and "ready to copy" in answer.text, answer.text


def test_a_long_first_call_saying_ifr_asks_for_the_clearance():
    text = "Ground Boeing Echo Papa Sierra Hotel Echo India Romeo Zulu 534 Bandar Abbass International to Sanandaj in the Boeing 707 IFR."
    context = InterpretContext(station="Bandar Abbass Tower", station_role="tower", phase="PARKED",
                               callsign=Callsign.named("IRZ534"))
    assert GrammarInterpreter().interpret(text, None, context).intent == "request_ifr_clearance"
