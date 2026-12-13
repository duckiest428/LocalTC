"""Speech synthesizers behind one interface, and the chain that falls back through them.

A *provider* turns words into mono float audio for a ``Persona`` (persona.py): Piper (always there, and the voice of
the copilot's language: ``languages.py``) and Kokoro (more natural, slower; kokoro.py), both on this PC. Each says
whether it's ready, and fails with a ``TtsError`` of a known kind.

``VoiceChain`` asks them in a fixed order (Kokoro when it's chosen, then Piper) and the first
good audio is spoken. Every answer is checked (``check_audio``: mono, finite, not silent, not far too long for its
words) before it's used. A provider that fails steps aside for a while, the same way each time:

- timeout, network, service down: 30 s, doubling to 10 min;
- rate limited: its ``Retry-After``, else 60 s;
- out of quota: until the quota resets (the provider says when);
- key refused: until the key is changed;
- bad audio: just that line (three in a row: 60 s);
- still working on a line it ran out of time for: skipped until it's done.

When every provider fails, the chain answers None and ATC carries on as text: a voice failing never stops ATC.
"""

import dataclasses
import logging
import re
import statistics
import threading
import time
import zlib
from collections import Counter, OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np

from localtc.markup import unmarked
from localtc.tts.accents import accent_for
from localtc.tts.persona import Casting, Persona
from localtc.tts.synth import Speech
from localtc.tts.voices import DEFAULT_VOICE, SPEAKERS, delivery_for, sex_of, speaker_for

log = logging.getLogger(__name__)

KINDS = ("timeout", "quota", "rate_limit", "network", "auth", "invalid_audio", "unavailable", "busy", "error")
# Time for a long line beside the sim: an ATIS's 400 characters ran out of 8 s, the voice went to another, and that ran out
# too: text only.
SECONDS_PER_CHAR = 0.06
CABIN_PATIENCE = 3.0  # a cabin announcement waits this many times longer for its voice before another stands in
REST_S = 30.0
TIMEOUTS_BEFORE_REST = 2  # a voice that ran out of time this many lines running rests; once, it doesn't
REST_MAX_S = 600.0
RATE_LIMIT_S = 60.0
QUOTA_S = 3600.0
INVALID_RUN = 3
MAX_S_PER_CHAR = 0.2  # audio longer than this per character (and over MIN_LIMIT_S) isn't speech of these words
MIN_LIMIT_S = 5.0


class TtsError(Exception):
    def __init__(self, kind: str, detail: str = "", retry_after: float | None = None) -> None:
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind if kind in KINDS else "error"
        self.detail = detail
        self.retry_after = retry_after


class Provider(Protocol):
    id: str  # "piper", "kokoro"
    name: str
    local: bool  # runs on this PC (nothing leaves it)

    def ready(self) -> str:
        """"" when it can speak; else why not ("no key", "model not downloaded")."""
        ...

    def synthesize(self, text: str, persona: Persona) -> Speech:
        """``text`` (already speakable: tts.aviation) in ``persona``'s voice; raises TtsError."""
        ...


def check_audio(speech: Speech, text: str) -> Speech:
    """``speech`` as mono float32 within -1..1, or TtsError("invalid_audio") when it can't be what was asked for."""
    try:
        audio = np.asarray(speech.audio)
        rate = int(speech.rate)
    except (TypeError, ValueError, AttributeError) as exc:
        raise TtsError("invalid_audio", f"not audio ({exc})") from None
    if audio.dtype == np.int16:
        audio = audio.astype(np.float32) / 32768.0
    if audio.ndim == 2:
        audio = audio.mean(axis=1 if audio.shape[1] <= 2 else 0)
    if audio.ndim != 1 or not np.issubdtype(audio.dtype, np.number):
        raise TtsError("invalid_audio", f"shape {audio.shape}")
    audio = audio.astype(np.float32)
    if not 8000 <= rate <= 96000:
        raise TtsError("invalid_audio", f"sample rate {rate}")
    if len(audio) == 0:
        raise TtsError("invalid_audio", "no audio")
    if not np.all(np.isfinite(audio)):
        raise TtsError("invalid_audio", "not finite")
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-4:
        raise TtsError("invalid_audio", "silent")
    limit = max(MIN_LIMIT_S, MAX_S_PER_CHAR * len(text))
    if len(audio) / rate > limit:
        raise TtsError("invalid_audio", f"{len(audio) / rate:.1f} s for {len(text)} characters")
    if peak > 1.0:
        audio = audio / peak
    return Speech(audio, rate, float(speech.latency_ms), speech.provider, speech.voice)


@dataclass
class ProviderState:
    calls: int = 0
    ok: int = 0
    failures: Counter = field(default_factory=Counter)
    last_error: str = ""
    until: float = 0.0  # resting until (the chain's clock)
    strikes: int = 0  # failures in a row
    invalid_run: int = 0
    dead: str = ""  # out until reset (the key refused)
    not_ready: str = ""  # why it can't speak at all
    latency_ms: deque = field(default_factory=lambda: deque(maxlen=50))
    rtf: deque = field(default_factory=lambda: deque(maxlen=50))


OWN_VOICE = "kokoro:*"  # the voice library's voice of the person's own accent, reading the other language
KEEP_CHARS = 48  # a line this short ("Gear up", "V1") is kept once made ...
AHEAD_LINES = 40  # ... and lines made ahead of their time, waiting to be said: this many at most
KEEP_LINES = 200  # ... this many of them


class VoiceChain:
    """``providers`` in fallback order (the first is the one chosen). ``timeout_s``: the longest one may take for a
    line before the next is asked."""

    def __init__(self, providers: list[Any], *, timeout_s: float = 8.0, clock: Callable[[], float] = time.monotonic) -> None:
        if not providers:
            raise ValueError("no providers")
        self.providers = list(providers)
        self.timeout_s = timeout_s
        self.clock = clock
        self.states = {p.id: ProviderState() for p in self.providers}
        self._locks = {p.id: threading.Lock() for p in self.providers}
        self._abandoned: set[str] = set()  # providers still on a line they ran out of time for
        self.last_via = ""  # who spoke the last line ("" none: text only)
        self.text_only = 0  # lines nobody could speak
        self._ahead: OrderedDict[tuple[str, Persona], Speech] = OrderedDict()  # lines made before they're due, said once
        self._kept: OrderedDict[tuple[str, Persona], Speech] = OrderedDict()  # the short lines said before
        self._tongues: dict[str, Casting] = {}  # each other language's voices handed out (in_language)
        # The crew's voices (the copilot's, the cabin's, the ramp's), every provider's and language's: never anyone else's
        self.locks: set[str] = set()
        for provider in self.providers:
            if isinstance(getattr(provider, "casting", None), Casting):
                provider.casting.locks = self.locks

    def reserve(self, persona: Persona) -> None:
        """The copilot's voice taken before anyone else speaks, in every provider (and its language's): no controller
        is cast it first. Again when the copilot's voice is chosen anew (the old one freed)."""
        persona = self.in_language(persona)
        for provider in self.providers:
            try:
                if persona.foreign:
                    continue  # (its language's voice: locked by in_language)
                if hasattr(provider, "voice_for"):
                    provider.voice_for(persona)
                elif hasattr(provider, "lock"):
                    provider.lock(persona)
            except Exception:  # noqa: BLE001 - only a reservation: the line itself still casts
                log.debug("Couldn't reserve %s's voice in %s", persona.key, provider.id, exc_info=True)

    def in_language(self, persona: Persona) -> Persona:
        """A persona speaking another language, cast one of its voices (languages.py): the copilot the first of its
        sex, everyone else (the controllers, the cabin crew, the ramp) from the rest, no two sharing one while
        another is free."""
        from localtc.languages import KOKORO, language

        if not persona.foreign or persona.voice or (lang := language(persona.language)) is None:
            return persona
        pool = list(lang.pool(persona.sex))
        if not pool:
            return persona
        if persona.role in ("cabin", "ground_crew") and lang.kokoro:
            # Their own voice in the other language too, where the voice library speaks it: Swiss's purser read the
            # German PA in another voice than the English one, one after the other, two people.
            voice = OWN_VOICE
        elif persona.role == "copilot" or len(pool) == 1:
            voice = pool[0]
            if persona.role == "copilot":
                self.locks.add(voice.removeprefix(KOKORO))  # (no controller speaking English in it either)
        else:
            voice = self._tongues.setdefault(lang.code, Casting(self.locks)).cast(dataclasses.replace(persona, pick=None),
                                                                                   pool[1:])
        return dataclasses.replace(persona, voice=voice)

    @property
    def selected(self) -> Any:
        return self.providers[0]

    def has(self, text: str, persona: Persona) -> bool:
        """``text`` in this voice is made already."""
        key = (unmarked(text), self.in_language(persona))
        return key in self._kept or key in self._ahead

    def speak(self, text: str, persona: Persona, *, local: bool = False, ahead: bool = False) -> Speech | None:
        """The first provider's good audio for ``text``, or None (text only). ``local``: only those on this PC (none
        there: the cloud's after all)."""
        providers = [p for p in self.providers if getattr(p, "local", True)] if local else self.providers
        text = unmarked(text)  # ("*shaken, not stirred*" was read as "asterisk shaken ...")
        persona = self.in_language(persona)
        key = (text, persona)
        if len(text) <= KEEP_CHARS and (kept := self._kept.get(key)) is not None:
            return dataclasses.replace(kept, audio=kept.audio.copy(), latency_ms=0.0)
        if not ahead and (made := self._ahead.pop(key, None)) is not None:
            return dataclasses.replace(made, latency_ms=0.0)
        for provider in providers or self.providers:
            st = self.states[provider.id]
            if not getattr(provider, "takes", lambda _: True)(persona):
                # Not its voice (another language's Piper voice): the next one's, and no failure (it rested the
                # library for everyone, English ATC too, after a German line).
                continue
            if self._resting(provider, st):
                continue
            st.calls += 1
            try:
                # The cabin's announcements wait longer for their voice: nothing waits on them, and Kokoro timing out
                # (the sim busy with the push) read the rest of Grace's French safety briefing in another voice.
                patience = CABIN_PATIENCE if persona.role == "cabin" else 1.0
                speech = check_audio(self._run(provider, text, persona,
                                               patience * max(self.timeout_s, len(text) * SECONDS_PER_CHAR)), text)
            except TtsError as exc:
                self._failed(provider, st, exc)
                continue
            except Exception as exc:  # noqa: BLE001 - a synthesizer's own bug is a failure like any other
                self._failed(provider, st, TtsError("error", f"{type(exc).__name__}: {exc}"))
                continue
            st.ok += 1
            st.strikes = st.invalid_run = 0
            st.latency_ms.append(speech.latency_ms)
            seconds = len(speech.audio) / speech.rate
            if seconds > 0:
                st.rtf.append(speech.latency_ms / 1000 / seconds)
            if provider.id != self.last_via:
                if self.last_via or provider is not self.selected:
                    log.info("Voices: %s speaking%s", provider.name,
                             "" if provider is self.selected else f" in place of {self.selected.name}")
                self.last_via = provider.id
            if len(text) <= KEEP_CHARS:
                self._kept[key] = dataclasses.replace(speech, audio=speech.audio.copy())
                while len(self._kept) > KEEP_LINES:
                    self._kept.popitem(last=False)
            elif ahead:
                self._ahead[key] = speech
                while len(self._ahead) > AHEAD_LINES:
                    self._ahead.popitem(last=False)
            return speech
        if self.last_via:
            log.warning("Voices: no provider could speak; ATC is text only until one can")
        self.last_via = ""
        self.text_only += 1
        return None

    def _resting(self, provider: Any, st: ProviderState) -> bool:
        if st.dead:
            return True
        try:
            st.not_ready = provider.ready() or ""
        except Exception as exc:  # noqa: BLE001
            st.not_ready = f"{type(exc).__name__}: {exc}"
        return bool(st.not_ready) or self.clock() < st.until

    def _run(self, provider: Any, text: str, persona: Persona, timeout_s: float | None = None) -> Speech:
        """``provider.synthesize`` in its own thread, given at most ``timeout_s``. A line it ran out of time for is
        left to finish on its own (its provider skipped until it has: ``busy``)."""
        timeout_s = self.timeout_s if timeout_s is None else timeout_s
        lock = self._locks[provider.id]
        if provider.id in self._abandoned or not lock.acquire(timeout=timeout_s):
            raise TtsError("busy", "still on an earlier line")
        box: dict[str, Any] = {}
        done = threading.Event()

        def work() -> None:
            try:
                box["speech"] = provider.synthesize(text, persona)
            except BaseException as exc:  # noqa: BLE001 - handed to the caller
                box["error"] = exc
            finally:
                self._abandoned.discard(provider.id)
                lock.release()
                done.set()

        threading.Thread(target=work, name=f"localtc-tts-{provider.id}", daemon=True).start()
        if not done.wait(timeout_s):
            self._abandoned.add(provider.id)
            if done.is_set():  # finished just now
                self._abandoned.discard(provider.id)
            raise TtsError("timeout", f"no audio in {timeout_s:.0f} s")
        if "error" in box:
            raise box["error"]
        return box["speech"]

    def _failed(self, provider: Any, st: ProviderState, exc: TtsError) -> None:
        st.failures[exc.kind] += 1
        st.last_error = str(exc)
        now = self.clock()
        if exc.kind == "auth":
            st.dead = exc.detail or "key refused"
        elif exc.kind == "busy":
            pass
        elif exc.kind == "invalid_audio":
            st.invalid_run += 1
            if st.invalid_run >= INVALID_RUN:
                st.until, st.invalid_run = now + RATE_LIMIT_S, 0
        elif exc.kind == "quota":
            st.until = now + (exc.retry_after or QUOTA_S)
        elif exc.kind == "rate_limit":
            st.until = now + (exc.retry_after or RATE_LIMIT_S)
        elif exc.kind == "timeout":
            # One slow line (the sim busy a moment) isn't a voice to rest: the next line is its again, not another
            # voice's for half a minute ("don't have voices switch, it's creepy, let it have extra time"). Twice running:
            # rested as before.
            st.strikes += 1
            if st.strikes >= TIMEOUTS_BEFORE_REST:
                st.until = now + min(REST_S * 2 ** (st.strikes - TIMEOUTS_BEFORE_REST), REST_MAX_S)
        else:  # network, unavailable, error
            st.strikes += 1
            st.until = now + min(REST_S * 2 ** (st.strikes - 1), REST_MAX_S)
        log.info("Voices: %s failed (%s)%s", provider.name, exc,
                 f"; resting {st.until - now:.0f} s" if st.until > now else "")

    def reset(self, provider_id: str) -> None:
        """A provider back in (its key changed): no rest, no strikes."""
        if provider_id in self.states:
            self.states[provider_id] = ProviderState()

    def status(self) -> list[dict]:
        """Each provider: ready or why not, resting, how it has done this flight (latency, real-time factor)."""
        now = self.clock()
        out = []
        for i, p in enumerate(self.providers):
            st = self.states[p.id]
            try:
                not_ready = p.ready() or ""
            except Exception as exc:  # noqa: BLE001
                not_ready = str(exc)
            row = {"id": p.id, "name": p.name, "local": bool(p.local), "order": i, "ready": not not_ready and not st.dead,
                   "why": st.dead or not_ready, "resting_s": max(0, round(st.until - now)), "calls": st.calls, "ok": st.ok,
                   "failures": dict(st.failures), "last_error": st.last_error,
                   "latency_ms": round(statistics.median(st.latency_ms)) if st.latency_ms else None,
                   "latency_p95_ms": round(sorted(st.latency_ms)[int(0.95 * (len(st.latency_ms) - 1))]) if st.latency_ms else None,
                   "rtf": round(statistics.median(st.rtf), 3) if st.rtf else None, "speaking": p.id == self.last_via}
            out.append(row)
        return out


class PiperVoices:
    """Piper (``synth.PiperSynth``, or anything with ``synthesize(text, speaker)``) as a provider: every station one
    of the multi-speaker voice's speakers, chosen from its name as always (``voices.speaker_for``), the copilot the
    one picked in the settings, and each manner of controller its own pace and expressiveness (voices.DELIVERY)."""

    id = "piper"
    name = "Piper"
    local = True

    def __init__(self, synth: Any, *, speakers: tuple[int, ...] = SPEAKERS, voices_dir: Any = None) -> None:
        self.synth = synth
        self.speakers = speakers
        self.voices_dir = voices_dir  # where the voice packs of the copilot's language are kept (None: the default)
        self._spoken: dict[str, Any] = {}  # each language's voices, loaded once
        self._fetching: set[str] = set()
        self.locked: set[int] = set()  # the crew's speakers (the copilot's, the cabin's, the ramp's): theirs alone

    def lock(self, persona: Persona) -> None:
        """A crew member's speaker kept from everyone else."""
        if persona.crew and (speaker := self.speaker(persona)) is not None:
            self.locked.add(speaker)

    def voice_of(self, code: str, sex: str, spec: str = "", who: str = "") -> tuple[Any, int | None]:
        """A voice of the language ``code`` (languages.py), loaded once, and its speaker: ``spec`` (one of its Piper
        voices, "" its first of ``sex``), or, for one of the voice library's or one not downloaded, another of its
        Piper voices on this PC of the same sex (the same one each time for the same voice). None on this PC yet:
        the pack is fetched meanwhile, and this line is text only (an English voice reading German was no use)."""
        from localtc.languages import KOKORO, language, piper_voice
        from localtc.tts.voices import installed, voice_path

        lang = language(code)
        if lang is None or not lang.voices:
            raise TtsError("unavailable", f"no Piper voice for {code}")
        own = lang.piper_pool(sex)
        if not spec or spec.startswith(KOKORO):  # (the voice library's: one of the pack's stands in)
            spec = own[zlib.crc32((spec + who).encode()) % len(own)] if spec else own[0]
        here = [v for v in (spec, *own, *(piper_voice(v)[0] for v in lang.voices))
                if piper_voice(v)[0] in self._spoken or installed(piper_voice(v)[0], self.voices_dir)]
        if not here:
            if lang.code not in self._fetching:
                self._fetching.add(lang.code)
                threading.Thread(target=self._fetch, args=(lang,), daemon=True, name="piper-voice").start()
            raise TtsError("unavailable", f"the {lang.english} voices are downloading")
        name, speaker = piper_voice(here[0])
        if name not in self._spoken:
            from localtc.tts.synth import PiperSynth

            # (At its natural pace: ATC's brisk rate made the smaller voices of a language hard to follow.)
            self._spoken[name] = PiperSynth(voice_path(name, self.voices_dir), rate=1.0)
        return self._spoken[name], speaker

    def _fetch(self, lang: Any) -> None:
        from localtc.tts.voices import download, installed

        try:
            for voice in lang.voices:
                if not installed(voice, self.voices_dir):
                    download(voice, self.voices_dir)
        except Exception as exc:  # noqa: BLE001 - a pack that can't be fetched: text only, as now
            log.warning("Couldn't download the %s voices: %s", lang.english, exc)
        finally:
            self._fetching.discard(lang.code)

    def ready(self) -> str:
        return ""

    def speaker(self, persona: Persona) -> int | None:
        count = getattr(self.synth, "speakers", 1)
        if persona.piper_speaker is not None and persona.piper_speaker < count:
            return persona.piper_speaker
        free = tuple(s for s in self.speakers if s not in self.locked) if not persona.crew else self.speakers
        if count > 1 and persona.sex in ("F", "M") and persona.role in ("atc", "atis", "chatter"):
            # A speaker of the person's sex, where the voice's speakers' sexes are known (the default voice's).
            voice_file = getattr(self.synth, "voice_file", None)
            voice = voice_file.stem if voice_file is not None else DEFAULT_VOICE
            same = tuple(s for s in free if s < count and sex_of(s, voice) == persona.sex)
            if same:
                return speaker_for(persona.key, count, same)
        return speaker_for(persona.key, count, free or self.speakers)

    def synthesize(self, text: str, persona: Persona) -> Speech:
        if persona.foreign:  # the copilot in the pilot's language: that language's voice, at its own pace
            synth, speaker = self.voice_of(persona.language, persona.sex, persona.voice,
                                          persona.key if persona.voice == OWN_VOICE else "")
            if persona.language.split("-")[0].lower() == "ru":  # Latin names ("Aeroflot") in letters its voice reads
                from localtc.languages import cyrillic

                text = re.sub(r"[A-Za-z]+", lambda m: cyrillic(m.group(0)), text)
            speech = synth.synthesize(text, speaker)
            return Speech(speech.audio, speech.rate, speech.latency_ms, "piper",
                          synth.voice_file.stem + (f"#{speaker}" if speaker is not None else ""))
        speaker = self.speaker(persona)
        if persona.crew and speaker is not None:
            self.locked.add(speaker)
        how = delivery_for(persona.key, persona.manner)
        noise_scale, noise_w = how.noise_scale, how.noise_w
        if persona.expressive is not None:  # the copilot's personality: flat and even to lively
            noise_scale, noise_w = 0.25 + 0.75 * persona.expressive, 0.5 + 0.5 * persona.expressive
        rate = getattr(self.synth, "rate", None)
        try:
            kwargs = {"accent": accent} if (accent := accent_for(persona.locale)) is not None else {}
            speech = self.synth.synthesize(text, speaker, rate=rate * persona.pace if rate else None,
                                           noise_scale=noise_scale, noise_w=noise_w, **kwargs)
        except TypeError:  # a synthesizer without the knobs (tests' fakes): its own manner
            speech = self.synth.synthesize(text, speaker)
        voice_file = getattr(self.synth, "voice_file", None)
        voice = f"{voice_file.stem if voice_file else 'piper'}#{speaker}" if speaker is not None else \
            (voice_file.stem if voice_file else "piper")
        return Speech(speech.audio, speech.rate, speech.latency_ms, "piper", voice)
