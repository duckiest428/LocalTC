"""``localtc`` command line: run, record, replay, inspect."""

import argparse
import asyncio
import logging
import sys
import time
from pathlib import Path

import msgspec
from typing import TextIO

from localtc import __version__
from localtc.airports import AirportCache, dump_airport, load_airport_dir
from localtc.atc_core.phase import PhaseThresholds, PhaseTracker
from localtc.app import debug_airport, run_session
from localtc.config import ConfigError, data_dir, load_config
from localtc.replay import Recording, RecordingFormatError
from localtc.replay.inspect import format_summary, summarize
from localtc.sim_api import (
    AircraftIdentity,
    AirportData,
    AtcAlert,
    PhaseChanged,
    RadioTuned,
    ReadbackEvaluated,
    AtcTransmission,
    BusEvent,
    ConnectionStatus,
    LlmExchange,
    OwnshipState,
    PttPressed,
    PttReleased,
    SimLifecycle,
    SourceUnavailable,
    TrafficSnapshot,
    Transcript,
    CrewAction,
    CrewSpeech,
    IntercomHeard,
)


def format_event(ev: BusEvent) -> str:
    if isinstance(ev, OwnshipState):
        flags = " GND" if ev.on_ground else ""
        flags += " TX" if ev.com1_tx else ""
        body = (
            f"OWN   {ev.lat:9.5f},{ev.lon:10.5f}  ALT {ev.alt_indicated_ft:6.0f}ft  "
            f"HDG {ev.hdg_mag:03.0f}  IAS {ev.ias_kt:3.0f}kt  VS {ev.vs_fpm:+5.0f}  "
            f"SQ {ev.squawk} {ev.xpdr_mode}  COM1 {ev.com1_mhz:.3f}{flags}"
        )
    elif isinstance(ev, AircraftIdentity):
        from localtc.atc_core.values import clean_sim_name

        body = f"ACFT  {ev.atc_id} {clean_sim_name(ev.atc_type)} {clean_sim_name(ev.atc_model)} '{ev.title}'"
    elif isinstance(ev, TrafficSnapshot):
        names = ", ".join(tgt.atc_id or str(tgt.object_id) for tgt in ev.targets[:6])
        body = f"TFC   {len(ev.targets)} targets" + (f": {names}" if names else "")
    elif isinstance(ev, SimLifecycle):
        body = f"SIM   {ev.kind} {ev.detail}".rstrip()
    elif isinstance(ev, ConnectionStatus):
        body = f"CONN  {'up' if ev.connected else 'down'}: {ev.detail}"
    elif isinstance(ev, PttPressed):
        body = f"PTT   down COM{ev.radio}"
    elif isinstance(ev, PttReleased):
        body = f"PTT   up COM{ev.radio} audio={ev.audio_ref}"
    elif isinstance(ev, Transcript):
        how = ""
        if ev.source == "voice":
            how = f"  (voice, {ev.stt_ms:.0f} ms" + (f", confidence {ev.confidence:.2f})" if ev.confidence is not None else ")")
        elif ev.source == "copilot":
            how = "  (copilot)"
        body = f'PILOT "{ev.text}"{how}' if ev.text else "PILOT (no speech heard)"
    elif isinstance(ev, IntercomHeard):
        body = f'IC    pilot "{ev.text}"'
    elif isinstance(ev, CrewSpeech):
        body = f'IC    copilot "{ev.text}" ({ev.kind})'
    elif isinstance(ev, CrewAction):
        body = f"CREW  {ev.action} {ev.value}: {ev.outcome}" + (f" ({ev.detail})" if ev.detail else "")
    elif isinstance(ev, AtcTransmission):
        body = f'ATC   {ev.station} {ev.frequency_mhz:.3f}: "{ev.text}"'
    elif isinstance(ev, PhaseChanged):
        body = f"PHASE {ev.previous or '-'} -> {ev.phase} ({ev.reason})"
    elif isinstance(ev, ReadbackEvaluated):
        extra = f" missing={','.join(ev.missing)}" if ev.missing else ""
        extra += f" heard={ev.mismatched}" if ev.mismatched else ""
        body = f"RDBK  {ev.instruction_id}: {ev.status}{extra}"
    elif isinstance(ev, RadioTuned):
        who = ev.station or "no ATC on this frequency"
        body = f"TUNE  COM{ev.radio} {ev.frequency_mhz:.3f} -> {who}"
    elif isinstance(ev, AtcAlert):
        body = f"ALERT {ev.kind}: {ev.detail}"
    elif isinstance(ev, AirportData):
        body = f"APT   {ev.airport.icao} {ev.airport.name}"
    elif isinstance(ev, LlmExchange):
        detail = f" ({ev.detail})" if ev.detail else ""
        body = f"LLM   {ev.purpose} {ev.outcome} {ev.latency_ms:.0f} ms{detail}: {ev.response}"
    else:
        body = repr(ev)
    return f"[{ev.t:8.2f}] {body}"


class EventPrinter:
    """Prints events, limiting own-ship lines to one per ``ownship_every_s`` of session time."""

    def __init__(self, ownship_every_s: float = 1.0, out: TextIO | None = None, *, skip_traffic: bool = False) -> None:
        self._every = ownship_every_s
        self._skip_traffic = skip_traffic
        self._out = out
        self._last_own: float | None = None

    def __call__(self, ev: BusEvent) -> None:
        if self._skip_traffic and isinstance(ev, (TrafficSnapshot, OwnshipState)):
            return
        if isinstance(ev, OwnshipState):
            if self._last_own is not None and ev.t - self._last_own < self._every:
                return
            self._last_own = ev.t
        print(format_event(ev), file=self._out or sys.stdout, flush=True)


def _cmd_run(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    if args.source:
        cfg.source.kind = args.source
    record = cfg.recorder.enabled and not args.no_record
    if args.destination:
        cfg.flight.destination = args.destination
    if args.cruise_ft:
        cfg.flight.cruise_ft = args.cruise_ft
    if args.callsign:
        cfg.flight.callsign = args.callsign
    if args.no_atc:
        cfg.atc.enabled = False
    if args.no_llm:
        cfg.llm.enabled = False
    if args.llm_model:
        cfg.llm.model = args.llm_model
    if args.copilot:
        cfg.copilot.mode = args.copilot
    if args.voice or args.ptt:
        cfg.voice.enabled = True
    if args.ptt:
        cfg.voice.ptt = args.ptt
    if args.ptt_key:
        cfg.voice.ptt_key = args.ptt_key
    if args.whisper_model:
        cfg.voice.model = args.whisper_model
    if args.mic:
        cfg.voice.input_device = args.mic
    if args.no_tts:
        cfg.tts.enabled = False
    if args.events:
        printer = EventPrinter(skip_traffic=True)
    else:
        from localtc.console import FlightConsole

        printer = FlightConsole()
    return _run(cfg, record, printer, typed_input=args.type)


def _cmd_record(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    cfg.source.kind = "live"
    return _run(cfg, True, EventPrinter() if args.print else None)


def _cmd_replay(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    cfg.source.kind = "replay"
    cfg.replay.path = args.path
    cfg.replay.speed = args.speed
    cfg.replay.start_at = args.start_at
    cfg.replay.end_at = args.end_at
    cfg.replay.loop = args.loop
    cfg.replay.include_radio = not args.no_radio
    cfg.atc.enabled = args.atc
    if args.destination:
        cfg.flight.destination = args.destination
    if args.cruise_ft:
        cfg.flight.cruise_ft = args.cruise_ft
    if args.callsign:
        cfg.flight.callsign = args.callsign
    cfg.llm.replay = args.llm
    printer = None if args.quiet else EventPrinter(args.ownship_every, skip_traffic=args.atc)
    return _run(cfg, args.record, printer, typed_input=args.type)


def _cmd_phases(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    destination = (args.destination or cfg.flight.destination or "").upper() or None
    cruise_ft = args.cruise_ft if args.cruise_ft is not None else (cfg.flight.cruise_ft or None)
    tracker = PhaseTracker(
        destination=destination, cruise_ft=cruise_ft, thresholds=msgspec.convert(cfg.atc.phase, PhaseThresholds)
    )
    for directory in [*cfg.atc.airport_dirs, *(args.airports or [])]:
        for airport in load_airport_dir(directory):
            tracker.context_builder.add_airport(airport)
    if destination and destination not in tracker.context_builder.airports:
        if (cached := AirportCache().get(destination)) is not None:
            tracker.context_builder.add_airport(cached)
    recording = Recording(args.path)
    count = 0
    for event in recording.events():
        if isinstance(event, AirportData):
            print(f"[{event.t:8.1f}] airport data: {event.airport.icao}")
        if (change := tracker.handle(event)) is not None:
            count += 1
            print(f"[{change.t:8.1f}] {change.previous or '-':>11} -> {change.phase:<11} {change.reason}")
    if destination and destination not in tracker.context_builder.airports:
        print(f"note: no airport data for destination {destination}; arrival phases use telemetry only")
    return 0 if count else 1


def _cmd_inspect(args: argparse.Namespace) -> int:
    print(format_summary(summarize(Recording(args.path))))
    return 0


def _cmd_debug_airport(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    report = asyncio.run(debug_airport(cfg, args.icao, raw_path=args.raw, timeout=args.timeout))
    print(f"Sim: {report.session.sim_product} {report.session.sim_version}")
    print("Facility messages (id, Type field, bytes after 40-byte header): count")
    for key, count in sorted(report.messages.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0, kv[0][2])):
        print(f"  {key}: {count}")
    airport = report.airport
    if airport is None:
        print(f"No airport data received for {args.icao or 'nearest airport'} within {args.timeout:.0f} s")
        return 1
    print(format_airport(airport))
    if args.json:
        dump_airport(airport, args.json)
        print(f"Wrote {args.json}")
    if args.raw:
        print(f"Raw messages in {args.raw}")
    return 0


def _cmd_debug_check(args: argparse.Namespace) -> int:
    """``localtc debug aircraft|hands|traffic``: a check against the live sim, printed and written as JSON."""
    from localtc import simcheck
    from localtc.app import sim_check

    cfg = load_config(args.config)
    kw: dict = {}
    if args.check == "hands":
        kw = {"autopilot": args.autopilot, "only": tuple(args.only)}
    elif args.check == "traffic":
        kw = {"spawn": not args.no_spawn, "title": args.title, "live": args.live, "watch_s": args.watch}
    report = asyncio.run(sim_check(cfg, args.check, **kw))
    print(report.text())
    if args.check == "aircraft" and report.input_events:
        print(f"Input events ({len(report.input_events)}): {', '.join(report.input_events)}")
    print(f"Report: {simcheck.write(report, args.out)}")
    return 1 if report.failed else 0


def format_airport(airport) -> str:
    hold_shorts = sum(p.is_hold_short for p in airport.taxi_points)
    names = sorted({p.name for p in airport.taxi_paths if p.name})
    lines = [
        f"{airport.icao} {airport.name} ({airport.region})  {airport.lat:.5f},{airport.lon:.5f}  "
        f"elev {airport.elev_ft:.0f} ft  magvar {airport.magvar:+.1f}",
        "Runways:",
        *(f"  {r.name:<9} hdg {r.heading_true:5.1f}T  {r.length_m:5.0f} x {r.width_m:3.0f} m  "
          f"ILS {r.primary.ils_ident or '-'}/{r.secondary.ils_ident or '-'}" for r in airport.runways),
        "Frequencies:",
        *(f"  {f.kind:<12} {f.mhz:7.3f}  {f.name}" for f in airport.frequencies),
        f"Taxi points: {len(airport.taxi_points)} ({hold_shorts} hold-short)   paths: {len(airport.taxi_paths)}   "
        f"parking: {len(airport.parking)}",
        f"Taxiway names: {', '.join(names) or '(none)'}",
    ]
    return "\n".join(lines)


def _cmd_atc(args: argparse.Namespace) -> int:
    from localtc.app import build_engine, ollama_backend, warm_up
    from localtc.config import FlightConfig, with_recorded
    from localtc.scenario import Scenario, ScenarioMeta, load_scenario, run

    cfg = load_config(args.config)
    if args.scenario:
        scenario, base = load_scenario(args.scenario), Path(args.scenario).parent
    elif args.path and (args.copilot or args.pilot == "recorded"):
        flight, atc = FlightConfig(), cfg.atc
        if args.pilot == "recorded":
            recorded = with_recorded(cfg, Recording(args.path).header.config)
            flight, atc = recorded.flight, recorded.atc
        scenario = Scenario(scenario=ScenarioMeta(recording=str(Path(args.path).resolve()), airports=[]),
                            flight=flight, atc=atc)
        base = Path.cwd()
    else:
        print("localtc atc: give --scenario, or a recording and --copilot or --pilot recorded", file=sys.stderr)
        return 2
    if args.destination:
        scenario.flight.destination = args.destination
    if args.cruise_ft:
        scenario.flight.cruise_ft = args.cruise_ft
    if args.callsign:
        scenario.flight.callsign = args.callsign
    scenario.scenario.airports = [*scenario.scenario.airports, *(str(Path(a).resolve()) for a in args.airports or [])]
    interpreter = phraser = None
    if args.llm == "live":
        backend = ollama_backend(cfg.llm)
        if not backend.status().reachable:
            print(f"localtc atc: Ollama isn't running at {cfg.llm.base_url}", file=sys.stderr)
            return 2
        warm_up(backend)  # a cold model times out on the first calls
        engine = build_engine(cfg, backend)
        interpreter, phraser = engine.interpreter, engine.phraser
    result = run(scenario, base, recording=args.path, interpreter=interpreter, phraser=phraser, copilot=args.copilot,
                 recorded_pilot=args.pilot == "recorded")
    sys.stdout.write(result.transcript)
    if args.snapshot:
        print(msgspec.json.format(msgspec.json.encode(result.engine.snapshot()), indent=2).decode())
    return 0


def _cmd_llm_check(args: argparse.Namespace) -> int:
    """Is Ollama there, where does it put the model, and how long is a cold call and a warm one."""
    from localtc.app import ollama_backend
    from localtc.atc_core.llm import build_request
    from localtc.atc_core.llm.phrase import phrase_request
    from localtc.atc_core.llm.understand import load_examples
    from localtc.atc_core.readback import InterpretContext

    cfg = load_config(args.config)
    if args.model:
        cfg.llm.model = args.model
    if args.cpu is not None:
        cfg.llm.cpu_only = args.cpu
    backend = ollama_backend(cfg.llm)
    status = backend.status()
    if not status.reachable:
        print(f"Ollama isn't running at {cfg.llm.base_url} ({status.error}). Start the Ollama app and try again.")
        return 1
    print(f"Ollama {status.version} at {cfg.llm.base_url}; models: {', '.join(status.models) or '(none)'}")
    if not status.has(cfg.llm.model):
        print(f"Model {cfg.llm.model} isn't installed. Run: ollama pull {cfg.llm.model}")
        return 1
    where = backend.placement()
    print(f"Before: {cfg.llm.model} {'is loaded: ' + where.describe() if where else 'is not loaded'}")
    print(f"Unloading it, then loading it {'on the CPU only' if cfg.llm.cpu_only else 'where Ollama puts it'} ...")
    backend.unload()

    examples = load_examples()
    backend.loading = True  # the first call loads it: that's what's measured, not a warning
    calls = [("cold: load + read the prompt", build_request("radio check", None, InterpretContext(phase="PARKED"), examples)),
             ("warm: understanding", build_request("ready to taxi", None, InterpretContext(phase="PARKED"), examples)),
             ("first phrasing", phrase_request("say again the frequency", "answer", {"callsign": "November 1 2 3"})),
             ("warm: understanding", build_request("request flight level 360", None, InterpretContext(phase="CRUISE"), examples)),
             ("warm: phrasing", phrase_request("can we get direct", "decline", {"callsign": "November 1 2 3"}))]
    warm, prompt_s = [], []
    for label, request in calls:
        reply = backend.complete(request, timeout_s=300)
        st = backend.last_stats
        if reply.text is None:
            print(f"  {label:30s} failed: {reply.error}")
            return 1
        print(f"  {label:30s} {reply.latency_ms / 1000:5.1f} s   (load {st.get('load_ms', 0) / 1000:4.1f} s, "
              f"prompt {st.get('prompt_tokens', 0)} tokens in {st.get('prompt_ms', 0) / 1000:4.1f} s, "
              f"answer {st.get('tokens', 0)} tokens in {st.get('gen_ms', 0) / 1000:4.1f} s)")
        if label.startswith("warm"):
            warm.append(reply.latency_ms / 1000)
        prompt_s.append(st.get("prompt_ms", 0) / 1000)
    where = backend.placement()
    print(f"Now: {where.describe() if where else 'not loaded (odd: Ollama unloaded it straight away)'}"
          + (f", context {where.context}" if where and where.context else ""))
    on_disk = status.sizes.get(cfg.llm.model) or status.sizes.get(f"{cfg.llm.model}:latest") or 0
    if where and on_disk and where.size > 3.4 * on_disk:
        print(f"  Ollama holds {where.size / 1e9:.1f} GB for a {on_disk / 1e9:.1f} GB model: room for several contexts "
              "(OLLAMA_NUM_PARALLEL above 3). Three is all LocalTC uses: OLLAMA_NUM_PARALLEL=3 frees the rest.")
    if where and where.gpu and where.on_gpu < 0.99:
        print("  The model is split between the graphics card and the CPU: there wasn't room for it all. That's the slowest"
              " way to run it. Try --cpu (and [llm] cpu_only = true), or a smaller model.")
    # The understanding call after the first phrasing call: still read from Ollama's cache, or read again?
    after_phrase, before_phrase = prompt_s[3], prompt_s[1]
    if after_phrase > max(1.0, 5 * before_phrase):
        print(f"  Phrasing pushed the understanding prompt out of Ollama's cache: it was read again ({after_phrase:.1f} s). "
              "Ollama is keeping one context: set the environment variable OLLAMA_NUM_PARALLEL=3 and restart Ollama.")
    else:
        print("  Ollama keeps both prompts (understanding and phrasing) read: switching between them costs nothing.")
    limit = cfg.llm.timeout_s * (2 if cfg.llm.cpu_only else 1)
    slowest = max(warm) if warm else 0
    print(f"Timeout per call in a flight: {limit:.0f} s{' (doubled on the CPU)' if cfg.llm.cpu_only else ''}. "
          f"Slowest warm call here: {slowest:.1f} s{', too slow with the sim running too' if slowest > limit * 0.6 else ''}.")
    print("Run this again with the sim loaded and flying: that's when it counts. --cpu / --gpu try the other way.")
    return 0


def _cmd_llm_eval(args: argparse.Namespace) -> int:
    from localtc.app import ollama_backend
    from localtc.atc_core.llm import LlmInterpreter
    from localtc.llm.eval import format_results, load_cases, run_cases

    cfg = load_config(args.config)
    if args.model:
        cfg.llm.model = args.model
    backend = ollama_backend(cfg.llm)
    if not backend.status().reachable:
        print(f"Ollama isn't running at {cfg.llm.base_url}. Start the Ollama app and try again.")
        return 1
    cases = load_cases(args.cases)
    from localtc.app import warm_up

    warm_up(backend)  # a flight starts warm: the first case shouldn't measure the load
    print(f"Running {len(cases)} cases against {cfg.llm.model} (timeout {cfg.llm.timeout_s} s per call) ...")
    interpreter = LlmInterpreter(backend, mode="llm", timeout_s=cfg.llm.timeout_s, budget_s=cfg.llm.budget_s,
                                 max_attempts=cfg.llm.max_attempts)
    results = run_cases(interpreter, cases)
    print(format_results(results))
    return 0 if all(r.passed for r in results) else 1


def _transcriber(cfg, model: str | None = None):
    from localtc.stt.whisper import WhisperTranscriber

    v = cfg.voice
    return WhisperTranscriber(model or v.model, device=v.device, compute_type=v.compute_type,
                              models_dir=v.models_dir or None, beam_size=v.beam_size)


def _cmd_voice_devices(args: argparse.Namespace) -> int:
    from localtc.stt.audio import input_devices

    import sounddevice as sd

    default = sd.default.device[0]
    for index, name, rate in input_devices():
        print(f"{'*' if index == default else ' '} {index:3}  {name}  ({rate} Hz)")
    print("\n* = default. Set [voice] input_device to a number or part of a name.")
    return 0


def _cmd_voice_test(args: argparse.Namespace) -> int:
    """Talk, and see what Whisper hears and how long each step takes: the input-latency check for a new PC."""
    import threading

    from localtc.stt.audio import SAMPLE_RATE, AudioCapture
    from localtc.stt.vocabulary import VocabularyHints, build_prompt, fixup

    import sounddevice as sd

    cfg = load_config(args.config)
    device = args.device if args.device is not None else (cfg.voice.input_device or None)
    transcriber = _transcriber(cfg, args.whisper_model)
    print(f"Loading {transcriber.description} ...")
    print(f"Ready in {transcriber.warm_up():.1f} s")
    capture = AudioCapture(device, pre_roll_s=cfg.voice.pre_roll_ms / 1000)
    capture.start()
    latency = getattr(capture._stream, "latency", 0.0) or 0.0
    index = capture.device if capture.device is not None else sd.default.device[0]
    print(f"Microphone: [{index}] {sd.query_devices(index)['name']} at {capture.rate} Hz, "
          f"input latency {latency * 1000:.0f} ms")
    print("  (a different one: --device <number or part of its name>; list them: localtc voice devices)")
    prompt = build_prompt(VocabularyHints(callsign=cfg.flight.callsign or ""))
    released = threading.Event()

    def transcribe_clip() -> None:
        import numpy as np

        audio = capture.end()
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        bar = "#" * min(40, int(peak * 40 / 0.5))
        print(f"  level: {bar or '(nothing)'}  peak {peak:.3f}")
        if peak == 0.0:
            print("  The microphone sent pure silence. On macOS: System Settings > Privacy & Security > Microphone,")
            print("  allow your terminal app (Terminal, iTerm, Claude...), then restart it. Otherwise pick another")
            print("  microphone with --device (localtc voice devices).")
            return
        if peak < 0.01:
            print("  Very quiet: is this the microphone you're talking into? Try --device (localtc voice devices).")
        result = transcriber.transcribe(audio, prompt=prompt)
        print(f"  heard: {fixup(result.text)!r}")
        print(f"  {len(audio) / SAMPLE_RATE:.1f} s of speech, transcribed in {result.latency_ms:.0f} ms "
              f"(+{cfg.voice.tail_ms} ms tail after release), confidence {result.confidence:.2f}\n")

    try:
        if args.ptt == "keyboard":
            from localtc.stt.ptt import KeyboardPtt

            ptt = KeyboardPtt(cfg.voice.ptt_key, capture.begin, lambda: (time.sleep(cfg.voice.tail_ms / 1000),
                                                                         transcribe_clip()))
            ptt.start()
            print(f"Hold {cfg.voice.ptt_key} and talk; Ctrl-C to quit.")
            released.wait()
        while True:
            input("Press Enter, talk, then press Enter again (Ctrl-C to quit) ")
            capture.begin()
            input("  talking... Enter to stop ")
            time.sleep(cfg.voice.tail_ms / 1000)
            transcribe_clip()
    except (KeyboardInterrupt, EOFError):
        return 0
    finally:
        capture.close()


def _cmd_voice_eval(args: argparse.Namespace) -> int:
    from localtc.atc_core.llm import LlmInterpreter
    from localtc.voice import evaluate_clips, format_clip_results, token_error_rate, transcribe_recording

    cfg = load_config(args.config)
    transcriber = _transcriber(cfg, args.whisper_model)
    print(f"Loading {transcriber.description} ...")
    transcriber.warm_up()
    vocabulary = not args.no_vocabulary
    backend = None
    if args.llm == "live":
        from localtc.app import ollama_backend

        backend = ollama_backend(cfg.llm)
        if not backend.status().reachable:
            print("Ollama isn't running: understanding with the grammar only")
            backend = None
    if args.path is None:
        from importlib import resources

        folder = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "voice_clips"
        if not folder.is_dir():
            folder = Path(str(resources.files("localtc"))) / "voice_clips"
        interpreter = LlmInterpreter(backend, timeout_s=cfg.llm.timeout_s, budget_s=cfg.llm.budget_s)
        print(format_clip_results(evaluate_clips(folder, transcriber, interpreter, vocabulary=vocabulary)))
        return 0
    from localtc.app import build_engine
    from localtc.scenario import format_output

    from localtc.config import with_recorded

    recording = Recording(args.path)
    engine = build_engine(with_recorded(cfg, recording.header.config), backend)  # as the flight was flown
    engine.cfg.await_transcripts = True
    run = transcribe_recording(recording, transcriber, engine=engine, vocabulary=vocabulary)
    for line in filter(None, (format_output(o) for o in run.outputs)):
        print(line)
    print()
    changes = []
    for clip in run.clips:
        wer = token_error_rate(clip.reference, clip.heard)
        changes.append(wer)
        print(f"[{clip.released_t:8.1f}] {clip.stt_ms:5.0f} ms  wer {wer:4.0%}  {clip.heard}")
        if wer:
            print(f"{'':12}recorded: {clip.reference}")
    if run.clips:
        times = sorted(c.stt_ms for c in run.clips)
        print(f"\n{transcriber.description}: {len(run.clips)} clips, median {times[len(times) // 2]:.0f} ms, "
              f"slowest {times[-1]:.0f} ms; words different from the flight's transcripts: "
              f"{sum(changes) / len(changes):.0%} (listen to audio/*.wav to judge which model heard you right)")
    return 0


def _cmd_setup(args: argparse.Namespace) -> int:
    """Everything a flight needs offline: Whisper model(s), the Ollama model, a microphone."""
    from localtc.stt.whisper import choose, default_models_dir, download

    cfg = load_config(args.config)
    if args.profile:
        from localtc import models as catalog
        from localtc.config import save_settings

        hw = catalog.detect_hardware()
        chosen = catalog.recommend(hw) if args.profile == "auto" else catalog.profile(args.profile)
        print(f"This computer: {hw.cpu_cores} CPU threads, {hw.ram_gb} GB RAM, "
              f"{hw.gpu or 'no NVIDIA GPU'}. Profile: {chosen.label} ({chosen.description})")
        catalog.apply_profile(cfg, chosen)
        cfg.voice.enabled = True
        if args.no_llm:
            cfg.llm.enabled = False
        print(f"  language model {chosen.llm}, Whisper {chosen.whisper}, voice {chosen.voice}")
        print(f"  saved to {save_settings(cfg, base=load_config(args.config, settings=None))} (change them in the app)")
    ok = True
    models = args.whisper_model or [choose(cfg.voice.model, cfg.voice.device, cfg.voice.compute_type).model]
    models_dir = Path(cfg.voice.models_dir) if cfg.voice.models_dir else default_models_dir()
    for model in models:
        print(f"Whisper {model}: downloading to {models_dir} (once) ...")
        print(f"  ready: {download(model, models_dir)}")
    choice = choose(cfg.voice.model, cfg.voice.device, cfg.voice.compute_type)
    print(f"Speech-to-text will run on {choice.device.upper()} ({choice.model})")
    try:
        from localtc.tts.voices import download as download_voice

        print(f"ATC voice {cfg.tts.voice}: downloading (about 80 MB, once) ...")
        print(f"  ready: {download_voice(cfg.tts.voice, Path(cfg.tts.voices_dir) if cfg.tts.voices_dir else None)}")
    except Exception as exc:
        print(f"ATC voice download failed: {exc}")
        ok = False
    try:
        from localtc.stt.audio import input_devices

        mics = input_devices()
        print(f"Microphones: {len(mics)} found" + (f", e.g. {mics[0][1]}" if mics else " - plug one in"))
        ok &= bool(mics)
    except Exception as exc:
        print(f"Microphone check failed: {exc}")
        ok = False
    if not args.no_llm:
        from localtc.app import ollama_backend

        backend = ollama_backend(cfg.llm)
        status = backend.status()
        if not status.reachable:
            print(f"Ollama isn't running at {cfg.llm.base_url}: install it from https://ollama.com and run setup again")
            ok = False
        elif status.has(cfg.llm.model):
            print(f"Ollama model {cfg.llm.model}: installed")
        else:
            print(f"Ollama model {cfg.llm.model}: downloading (about 2 GB, once) ...")
            ok &= backend.pull(print_progress=True)
    print("Setup complete." if ok else "Setup finished with problems (see above).")
    return 0 if ok else 1


def _cmd_tts_devices(args: argparse.Namespace) -> int:
    import sounddevice as sd

    from localtc.tts.player import output_devices

    default = sd.default.device[1]
    for index, name, rate in output_devices():
        print(f"{'*' if index == default else ' '} {index:3d}  {name}  ({rate} Hz)")
    print("* = system default. Choose one with [tts] output_device (part of its name).")
    return 0


def _tts_chain(cfg, provider: str | None):
    """The voices as a flight would have them ([tts] provider, or ``provider`` alone)."""
    from localtc.app import voice_chain
    from localtc.tts.synth import PiperSynth
    from localtc.tts.voices import download

    if provider:
        cfg.tts.provider = "library" if provider == "kokoro" else cfg.tts.provider
        cfg.tts.light = cfg.tts.light and provider != "kokoro"
    piper = None
    if provider in (None, "piper"):
        piper = PiperSynth(download(cfg.tts.voice, Path(cfg.tts.voices_dir) if cfg.tts.voices_dir else None),
                           rate=cfg.tts.rate)
    chain = voice_chain(cfg, piper)
    if chain is not None and provider:
        chain.providers = [p for p in chain.providers if p.id == provider] or chain.providers
        chain.states = {p.id: chain.states[p.id] for p in chain.providers}
    return chain


def _cmd_tts_say(args: argparse.Namespace) -> int:
    from localtc.dsp.radio import clean, radio_effect
    from localtc.stt.audio import write_wav
    from localtc.tts.aviation import speakable
    from localtc.tts.persona import persona_for
    from localtc.tts.player import AudioPlayer, Clip

    cfg = load_config(args.config)
    chain = _tts_chain(cfg, args.provider)
    who = persona_for(args.station, "atc", locale=args.locale or "")
    speech = chain.speak(speakable(args.text), who) if chain else None
    if speech is None:
        for row in chain.status() if chain else []:
            print(f"{row['name']}: {row['why'] or row['last_error'] or 'failed'}")
        print("No voice could speak it.")
        return 1
    audio = clean(speech.audio) if args.no_effect else radio_effect(speech.audio, speech.rate, static=cfg.tts.static)
    print(f"{args.station}: {speech.provider} {speech.voice}, {len(speech.audio) / speech.rate:.1f} s of speech in "
          f"{speech.latency_ms:.0f} ms")
    if args.out:
        write_wav(args.out, audio, speech.rate)
        print(f"Wrote {args.out}")
        return 0
    player = AudioPlayer(args.device or cfg.tts.output_device or None, volume=cfg.tts.volume)
    print(f"Playing on {player.name} ...")
    player.play(Clip(audio, speech.rate)).done.wait()
    return 0


def _cmd_tts_kokoro(args: argparse.Namespace) -> int:
    from localtc.models import install

    cfg = load_config(args.config)
    if args.model:
        cfg.tts.kokoro_model = args.model
    ok = install(cfg, "kokoro", lambda message, fraction: print(
        f"\r{message} {'' if fraction is None else f'{fraction * 100:.0f} %'}   ", end="", flush=True))
    print()
    print("The voice library is ready." if ok else "The voice library isn't ready.")
    return 0 if ok else 1


def _cmd_tts_bench(args: argparse.Namespace) -> int:
    """Each provider on the same ATC lines: load time, latency, real-time factor, memory; with --whisper, how well
    Whisper understands it through the radio (the word error rate)."""
    from localtc.ttsbench import bench

    cfg = load_config(args.config)
    for line in bench(cfg, providers=args.provider or None, whisper=args.whisper):
        print(line, flush=True)
    return 0


def _cmd_tts_accents(args: argparse.Namespace) -> int:
    """Each accent of the voice library through the radio: how well Whisper understands it; WAVs to listen to."""
    from localtc.ttsbench import accents

    cfg = load_config(args.config)
    for line in accents(cfg, only=args.accent or None, out=Path(args.out) if args.out else None,
                        whisper=not args.no_whisper):
        print(line, flush=True)
    return 0


def _cmd_app(args: argparse.Namespace) -> int:
    from localtc.ui import run_app

    return run_app(config_path=args.config, port=args.port, browser=args.browser, open_page=not args.no_open)


def _run(cfg, record: bool, printer: EventPrinter | None, *, typed_input: bool = False) -> int:
    started = time.monotonic()
    out_dir = asyncio.run(run_session(cfg, record=record, on_event=printer, typed_input=typed_input))
    if out_dir:
        print(f"Recording saved to {out_dir} ({time.monotonic() - started:.0f} s)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="localtc", description="Offline ATC for MSFS 2020 and 2024")
    parser.add_argument("--version", action="version", version=f"localtc {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = parser.add_subparsers(dest="command")

    def with_config(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
        p.add_argument("--config", help="config TOML (default: $LOCALTC_CONFIG or config/localtc.toml)")
        return p

    run = with_config(sub.add_parser("run", help="run with the configured source"))
    run.add_argument("--source", choices=["live", "replay"], help="override source.kind")
    run.add_argument("--no-record", action="store_true", help="don't record this session")
    run.add_argument("--print", action="store_true", help=argparse.SUPPRESS)  # the flight console is always on now
    run.add_argument("--events", action="store_true", help="print every event (debugging) instead of the flight console")
    run.add_argument("--no-tts", action="store_true", help="don't speak ATC (text only)")
    run.add_argument("--type", action="store_true", help="type pilot transmissions on stdin (implies --print)")
    run.add_argument("--destination", help="destination ICAO (overrides [flight])")
    run.add_argument("--cruise-ft", type=int, help="planned cruise altitude (overrides [flight])")
    run.add_argument("--callsign", help="callsign to use instead of the sim's (e.g. N738B on an airline livery)")
    run.add_argument("--no-atc", action="store_true", help="don't run the ATC engine")
    run.add_argument("--copilot", choices=["assist", "full"],
                     help="copilot works the radio: assist = readbacks + frequency changes, full = every call")
    run.add_argument("--no-llm", action="store_true", help="don't use the language model (grammar only)")
    run.add_argument("--llm-model", help="Ollama model (overrides [llm] model)")
    run.add_argument("--voice", action="store_true", help="talk to ATC: push-to-talk + Whisper ([voice] config)")
    run.add_argument("--ptt", choices=["keyboard", "joystick", "enter"], help="push-to-talk switch (implies --voice)")
    run.add_argument("--ptt-key", help="keyboard push-to-talk key, e.g. ctrl_r, alt_r, f13")
    run.add_argument("--whisper-model", help="tiny.en, base.en, small.en, ... (default: auto)")
    run.add_argument("--mic", help="microphone: its number or part of its name (see: localtc voice devices)")
    run.set_defaults(func=_cmd_run)

    record = with_config(sub.add_parser("record", help="record a live MSFS session (Windows)"))
    record.add_argument("--print", action="store_true", help="print events while recording")
    record.set_defaults(func=_cmd_record)

    replay = with_config(sub.add_parser("replay", help="play back a recording"))
    replay.add_argument("path", help="recording directory or session.jsonl[.gz]")
    replay.add_argument("--speed", type=float, default=1.0, help="playback speed; 0 = as fast as possible")
    replay.add_argument("--start-at", type=float, default=0.0, metavar="SECONDS")
    replay.add_argument("--end-at", type=float, default=None, metavar="SECONDS")
    replay.add_argument("--loop", action="store_true")
    replay.add_argument("--no-radio", action="store_true", help="skip recorded PTT/transcript/ATC events")
    replay.add_argument("--record", action="store_true", help="also record the replayed session")
    replay.add_argument("--quiet", action="store_true", help="don't print events")
    replay.add_argument("--atc", action="store_true", help="run the ATC engine on the replayed flight")
    replay.add_argument("--type", action="store_true", help="type pilot transmissions on stdin (use with --atc)")
    replay.add_argument("--destination", help="destination ICAO for --atc")
    replay.add_argument("--cruise-ft", type=int, help="planned cruise altitude for --atc")
    replay.add_argument("--callsign", help="callsign to use instead of the sim's")
    replay.add_argument("--llm", choices=["recorded", "live", "off"], default="recorded",
                        help="language model answers: as recorded (default), from the live model, or none")
    replay.add_argument("--ownship-every", type=float, default=1.0, metavar="SECONDS",
                        help="print at most one own-ship line per this much session time")
    replay.set_defaults(func=_cmd_replay)

    debug = sub.add_parser("debug", help="live SimConnect diagnostics (Windows)")
    debug_sub = debug.add_subparsers(dest="debug_command", required=True)
    airport = with_config(debug_sub.add_parser("airport", help="fetch an airport's layout and show raw message stats"))
    airport.add_argument("icao", nargs="?", help="airport ICAO; omit for the nearest airport")
    airport.add_argument("--json", type=Path, help="write the parsed airport as JSON")
    airport.add_argument("--raw", type=Path, help="write raw facility messages (length-prefixed) to this file")
    airport.add_argument("--timeout", type=float, default=60.0)
    airport.set_defaults(func=_cmd_debug_airport)
    for name, text in (("aircraft", "the user aircraft, its copilot profile and its input events"),
                       ("hands", "the copilot's hands: move each control, see the sim show it, put it back (parked only)"),
                       ("traffic", "the AI traffic as LocalTC sees it; create one aircraft beside yours and remove it")):
        check = with_config(debug_sub.add_parser(name, help=text))
        check.add_argument("--out", type=Path, help="write the JSON report here (default: simcheck-<check>-<time>.json)")
        if name == "hands":
            check.add_argument("--autopilot", action="store_true", help="also turn the autopilot on and off")
            check.add_argument("--only", action="append", default=[], metavar="WORD",
                               help="only the controls whose name has this word (repeatable): light, flaps, squawk ...")
        if name == "traffic":
            check.add_argument("--no-spawn", action="store_true", help="only watch, create nothing")
            check.add_argument("--title", default="", help="the model to create (default: the user aircraft's)")
            check.add_argument("--live", action="store_true",
                               help="also LocalTC's traffic for --watch seconds: the real flights around, the gates filled")
            check.add_argument("--watch", type=float, default=120.0, metavar="SECONDS")
        check.set_defaults(func=_cmd_debug_check, check=name)

    phases = with_config(sub.add_parser("phases", help="print the flight phase timeline of a recording"))
    phases.add_argument("path", help="recording directory or session.jsonl[.gz]")
    phases.add_argument("--destination", help="destination ICAO (default: [flight] destination)")
    phases.add_argument("--cruise-ft", type=float, help="planned cruise altitude (default: [flight] cruise_ft)")
    phases.add_argument("--airports", action="append", help="folder of <ICAO>.json airport files (repeatable)")
    phases.set_defaults(func=_cmd_phases)

    atc = with_config(sub.add_parser("atc", help="run ATC offline on a recording: a scripted scenario or the copilot"))
    atc.add_argument("path", nargs="?", help="recording (default: the scenario's recording)")
    atc.add_argument("--scenario", help="scenario TOML (see localtc/scenario.py)")
    atc.add_argument("--copilot", choices=["assist", "full"], help="let the copilot work the radio")
    atc.add_argument("--destination", help="destination ICAO")
    atc.add_argument("--cruise-ft", type=int, help="planned cruise altitude")
    atc.add_argument("--callsign", help="callsign to use instead of the sim's")
    atc.add_argument("--airports", action="append", help="folder of <ICAO>.json airport files (repeatable)")
    atc.add_argument("--llm", choices=["off", "live"], default="off", help="use the live language model (Ollama)")
    atc.add_argument("--pilot", choices=["recorded"],
                     help="replay the pilot's recorded calls (voice or typed) and let today's ATC answer them")
    atc.add_argument("--snapshot", action="store_true", help="print the final session snapshot as JSON")
    atc.set_defaults(func=_cmd_atc)

    llm = sub.add_parser("llm", help="the local language model (Ollama)")
    llm_sub = llm.add_subparsers(dest="llm_command", required=True)
    check = with_config(llm_sub.add_parser("check", help="is Ollama running, is the model there, how fast is it"))
    check.add_argument("--model", help="model to check (default: [llm] model)")
    where = check.add_mutually_exclusive_group()
    where.add_argument("--cpu", dest="cpu", action="store_const", const=True, help="load the model on the CPU only")
    where.add_argument("--gpu", dest="cpu", action="store_const", const=False, help="let Ollama use the graphics card")
    check.set_defaults(func=_cmd_llm_check, cpu=None)
    evaluate = with_config(llm_sub.add_parser("eval", help="run the seeded edge cases against the model"))
    evaluate.add_argument("--model", help="model to test (default: [llm] model)")
    evaluate.add_argument("--cases", help="cases TOML (default: the built-in set)")
    evaluate.set_defaults(func=_cmd_llm_eval)

    voice = sub.add_parser("voice", help="microphone and speech-to-text")
    voice_sub = voice.add_subparsers(dest="voice_command", required=True)
    devices = voice_sub.add_parser("devices", help="list microphones")
    devices.set_defaults(func=_cmd_voice_devices)
    vtest = with_config(voice_sub.add_parser("test", help="talk and see what Whisper hears, and how fast"))
    vtest.add_argument("--ptt", choices=["enter", "keyboard"], default="enter")
    vtest.add_argument("--whisper-model", help="default: [voice] model")
    vtest.add_argument("--device", help="microphone: its number or part of its name (default: [voice] input_device)")
    vtest.set_defaults(func=_cmd_voice_test)
    veval = with_config(voice_sub.add_parser("eval", help="re-transcribe a recording's audio (or the spoken edge cases)"))
    veval.add_argument("path", nargs="?", help="recording with audio; omit for the built-in spoken edge cases")
    veval.add_argument("--whisper-model", help="default: [voice] model")
    veval.add_argument("--no-vocabulary", action="store_true", help="without the aviation prompt, for comparison")
    veval.add_argument("--llm", choices=["off", "live"], default="live", help="understand with the model (default) or not")
    veval.set_defaults(func=_cmd_voice_eval)

    tts = sub.add_parser("tts", help="ATC's voice (the voice library, Piper)")
    tts_sub = tts.add_subparsers(dest="tts_command", required=True)
    tdevices = tts_sub.add_parser("devices", help="list speakers and headsets")
    tdevices.set_defaults(func=_cmd_tts_devices)
    tsay = with_config(tts_sub.add_parser("say", help="speak a line as ATC would (or write it to a WAV file)"))
    tsay.add_argument("text", nargs="?", default="Skyhawk one seven two lima tango, runway three four left, "
                      "wind three three zero at eight, cleared for takeoff.")
    tsay.add_argument("--station", default="Paine Tower", help="whose voice (each station has its own)")
    tsay.add_argument("--no-effect", action="store_true", help="without the radio effect")
    tsay.add_argument("--out", help="write a WAV file instead of playing it")
    tsay.add_argument("--device", help="output: its number or part of its name (default: [tts] output_device)")
    tsay.add_argument("--provider", choices=["piper", "kokoro"], help="this voice only (default: [tts] provider)")
    tsay.add_argument("--locale", help="the station's region, for its accent: en-GB, en-AU, de-DE, ja-JP, es-MX ... (default: none in particular)")
    tsay.set_defaults(func=_cmd_tts_say)
    tkokoro = with_config(tts_sub.add_parser("kokoro", help="download the Kokoro voice model (once, 340 MB)"))
    tkokoro.add_argument("--model", choices=["fp32", "int8"], help="default: [tts] kokoro_model")
    tkokoro.set_defaults(func=_cmd_tts_kokoro)
    tbench = with_config(tts_sub.add_parser("bench", help="time each voice on the same ATC lines"))
    tbench.add_argument("--provider", action="append", choices=["piper", "kokoro"],
                        help="only this one (repeatable; default: Piper, and Kokoro when it can speak)")
    tbench.add_argument("--whisper", action="store_true", help="also score how well Whisper understands each, through the radio")
    tbench.set_defaults(func=_cmd_tts_bench)
    taccents = with_config(tts_sub.add_parser("accents", help="each accent of the voice library through the radio"))
    taccents.add_argument("--accent", action="append", help="only this one (repeatable: fr, de, ja, latam ...)")
    taccents.add_argument("--out", help="write each to a WAV file in this folder, to listen to")
    taccents.add_argument("--no-whisper", action="store_true", help="don't score them with Whisper")
    taccents.set_defaults(func=_cmd_tts_accents)

    setup = with_config(sub.add_parser("setup", help="download the speech, voice and language models; check the microphone"))
    setup.add_argument("--whisper-model", action="append", help="model(s) to download (default: the one [voice] uses)")
    setup.add_argument("--no-llm", action="store_true", help="don't pull the Ollama model")
    setup.add_argument("--profile", choices=["auto", "least", "light", "balanced", "quality"],
                       help="pick the models for this computer (auto: from its RAM and GPU) and save them as settings")
    setup.set_defaults(func=_cmd_setup)

    app = with_config(sub.add_parser("app", help="the LocalTC app window (the default with no command)"))
    app.add_argument("--port", type=int, help="serve on this port (default: [ui] port, 0 = any free port)")
    app.add_argument("--browser", action="store_true", help="open in the default browser instead of a window")
    app.add_argument("--no-open", action="store_true", help="don't open anything; print the address")
    app.set_defaults(func=_cmd_app)

    inspect = sub.add_parser("inspect", help="summarize a recording")
    inspect.add_argument("path", help="recording directory or session.jsonl[.gz]")
    inspect.set_defaults(func=_cmd_inspect)
    return parser


def crash_trace(path: Path) -> None:
    """Where a crash below Python goes (a graphics driver, the speech model's native code): the app just vanishes
    otherwise, with nothing in its log to say why. In the logs' folder, so a report carries it."""
    import faulthandler

    try:
        faulthandler.enable(open(path, "a", encoding="utf-8"))  # noqa: SIM115 - open until the process ends
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # e.g. a redirected Windows console in cp1252
    args = build_parser().parse_args(argv)
    if args.command is None:  # plain `localtc`: the app
        args = build_parser().parse_args([*(argv or sys.argv[1:]), "app"])
    from localtc.console import log_dir, setup_logging
    from localtc.folders import bring_over

    bring_over()
    flying = args.command in ("run", "app") and not getattr(args, "events", False)
    log_file = setup_logging(verbose=args.verbose, quiet_console=flying,
                             log_file=log_dir() / "localtc.log" if args.command in ("run", "record", "app") else None)
    if flying and log_file is not None and not args.verbose:
        print(f"Details go to {log_file} (-v shows them here)")
    if log_file is not None:
        crash_trace(log_file.parent / "crash.log")
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130
    except (ConfigError, RecordingFormatError, FileNotFoundError, SourceUnavailable) as exc:
        print(f"localtc: error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
