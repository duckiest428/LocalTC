"""Voice input on the bus: push-to-talk events in, ``Transcript`` events out.

Whatever the switch (keyboard, joystick via SimConnect, Enter in the terminal), it publishes
``PttPressed``/``PttReleased``. This service records the clip between them, saves it beside the
recording, transcribes it off the event loop, and publishes the transcript. The ATC engine
waits for it before answering.

The intercom key (``radio`` 0) works the same with the same microphone and model, but it's the copilot listening:
``IntercomPressed``/``IntercomReleased`` in, ``IntercomHeard`` out, primed with crew words, never ATC's. The cabin's key
(``radio`` -1) is the same again, for the cabin crew (``to`` "cabin").
"""

import asyncio
import logging
import math
import re
from collections.abc import Callable
from typing import Any

from localtc.bus import EventBus
from localtc.dsp.clips import CLIPS, clip_id
from localtc.stt.audio import SAMPLE_RATE, rms, to_pcm16, trim_silence
from localtc.stt.vocabulary import (
    CREW_STYLE_IN,
    RADIO_STYLE_IN,
    VocabularyHints,
    build_prompt,
    echoes_prompt,
    fixup,
    hotwords,
    match_names,
    without_prompt,
)
from localtc.sim_api import AtcAlert, IntercomHeard, IntercomPressed, IntercomReleased, PttPressed, PttReleased, Transcript

log = logging.getLogger(__name__)

MIN_CLIP_S = 0.3  # shorter: a click on the switch, not speech
SILENCE_RMS = 0.003  # below this the mic heard nothing
DEAD_CHECK_S = 0.5  # after reopening it, this long for its first audio
STALLED_S = 1.0  # the microphone sent nothing for this long: it has stopped, reopen it before a press
START_CHECK_S = 5.0  # this long into the flight, a microphone that has sent nothing at all is looked into
START_TRIES = 4  # Windows lists a microphone up to four ways (MME, DirectSound, WASAPI, WDM-KS)
SHORT_FROM_S, SHORT_WORDS_PER_S = 6.0, 0.6  # this much speech heard as fewer words than this a second: heard again
NO_SPEECH = 0.8  # Whisper's no-speech probability above which the clip is ignored
# Below this confidence on a short clip, Whisper made it up from noise ("Exhale.", "Be careful.", "There you go." on a
# key pressed for a shortcut, at 0.17-0.34): heard as nothing.
GUESSED_CONFIDENCE, GUESSED_MAX_S = 0.35, 3.0
WORDS_PER_S = 6.0  # more words a second than this: made up
# A word, or two or three, said this many times in a row: Whisper in a loop. (One word needs more: "squawk two two two
# two" is a real call.)
LOOP_TIMES = {1: 6, 2: 4, 3: 4}
INTERCOM = 0  # the "radio" of the intercom key: the copilot, not a COM radio
CABIN = -1  # ... and of the cabin's key: the cabin crew
# What Whisper is primed with on the intercom: the words a pilot says to the copilot.
CREW_STYLE = (
    "Gear up. Gear down. Flaps 1. Flaps 2, flaps 3, flaps full, flaps up. Landing lights on. Taxi lights off. "
    "Strobes on. Beacon on. Arm the spoilers. Autopilot on. Autopilot off. Heading mode. Approach mode. "
    "Set heading 270. Altitude 10,000. Flight level 240. Speed 250. Vertical speed minus 1,500. Squawk 4521. "
    "Tune 121.9. Set standby 118.7. Altimeter 29.92. Standard. Parking brake set. Confirm. Negative. Cancel. "
    "How do you hear me? Check. Set. Before start checklist. Your radios. My radios. "
    "Ramp, catering, fuel and a GPU please. Jetway. Lavatory. Tune ramp."
)



# What Whisper says when it hears nothing much: the credits and captions of the videos it learned from. "NASA Jet
# Propulsion Laboratory, California Institute of Technology" came out of 1.1 s of a key pressed by mistake, and
# Ground answered it ("say again") when the pilot hadn't said a word.
CAPTIONS = re.compile(
    r"\b(?:jet propulsion laboratory|california institute of technology|thanks? (?:you )?for watching|"
    r"subscribe to (?:my|the|our) channel|please subscribe|like and subscribe|subtitles? by|captions? by|"
    r"transcribed by|amara\.org|translated by|www\.|copyright|all rights reserved|see you in the next video)", re.I)
QUICK_WORDS_PER_S = 5.0  # this fast from a short, doubtful clip: made up too
DOUBTFUL_CONFIDENCE, SHORT_CLIP_S = 0.5, 2.0


def made_up(text: str, audio_s: float, confidence: float | None = None) -> bool:
    """Words Whisper made up: more than anyone says in that long (a fast call is 4 words a second), a few words
    over and over ("A7, B7, A7, A9, B2, A7, ..." from 0.8 s of noise), a video's credits, or a whole sentence out of a
    second of doubtful sound."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    if len(words) > WORDS_PER_S * audio_s + 6 or CAPTIONS.search(text):
        return True
    if confidence is not None and confidence < DOUBTFUL_CONFIDENCE and audio_s <= SHORT_CLIP_S \
            and len(words) > QUICK_WORDS_PER_S * audio_s:
        return True
    if any(words[i:i + n] * times == words[i:i + n * times] for n, times in LOOP_TIMES.items()
           for i in range(len(words) - n * times + 1)):
        return True  # "Tabriz Ground, Tabriz Ground, ..." seven times from half a second of speech
    return len(words) >= 16 and len(set(words)) < len(words) / 4


def _to(radio: int) -> str:
    return "cabin" if radio == CABIN else ""


def _radio_of(event: Any) -> int:
    if isinstance(event, IntercomPressed | IntercomReleased):
        return CABIN if event.to == "cabin" else INTERCOM
    return event.radio


OWN_LANGUAGE_SURE = 0.95  # French, Spanish, Italian, Portuguese, Mandarin on the radio read 0.99 and up; English in a French accent up to 0.90
KEPT_LANGUAGE_SURE = 0.8  # ... the pilot's language chosen in the settings, or their last call in it: this sure is enough
ENGLISH_SURE = 0.8  # a call this surely English puts the radio back in English


class VoiceService:
    def __init__(
        self,
        bus: EventBus,
        now: Callable[[], float],
        transcriber: Any,  # WhisperTranscriber, or anything with transcribe(audio, prompt=, hotwords=)
        capture: Any,  # AudioCapture, or anything with begin()/end()
        *,
        recorder: Any = None,  # Recorder: clips are saved beside the recording
        hints: Callable[[], VocabularyHints] | None = None,
        vocabulary: bool = True,
        tail_s: float = 0.25,
        intercom_language: str = "",  # the copilot talked to in this language ("de"); "" English
        intercom_transcriber: Any = None,  # the model that knows it (None: ``transcriber``); the radio keeps its own
        radio_language: str = "",  # ATC answers in this language when called in it ("fr"); "" English only
        radio_language_chosen: bool = False,  # picked in the settings ("French"), not "auto"
    ) -> None:
        self.bus, self.now, self.transcriber, self.capture = bus, now, transcriber, capture
        self.recorder, self.hints, self.vocabulary, self.tail_s = recorder, hints, vocabulary, tail_s
        self.intercom_language = intercom_language
        self.intercom_transcriber = intercom_transcriber or transcriber
        self.radio_language = radio_language
        self.radio_language_chosen = radio_language_chosen
        self._radio_last = ""  # the language the last radio call was heard in ("en", "fr"; "" none yet)
        self._said_in = ""  # the language of the words being heard ("": English)
        self._inputs = bus.subscribe(PttPressed, PttReleased, IntercomPressed, IntercomReleased)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._radio = 1
        self._held: int | None = None  # the key being held (a radio, or INTERCOM): the other one waits for it
        self._cancelled = False  # the key was part of a shortcut (Alt+Tab): the clip is dropped
        self._off: set[int] = set()  # the keys let go that way
        self._silent_presses = 0  # presses in a row the microphone sent only silence
        # True while the radio's words aren't LocalTC's to hear (COM1 on a VATSIM/IVAO controller: the pilot is talking
        # to a person through the network's own client). The radio key then records and transcribes nothing.
        self.skip_radio: Callable[[], bool] | None = None
        self._skipping = False

    # Called from the push-to-talk source's thread. ``radio`` INTERCOM: the intercom key.
    def press(self, radio: int = 1) -> None:
        if self._loop is not None:
            event = IntercomPressed(t=self.now(), to=_to(radio)) if radio <= INTERCOM else PttPressed(t=self.now(), radio=radio)
            self._loop.call_soon_threadsafe(lambda: self.bus.publish(event))

    def cancel(self, radio: int = 1) -> None:
        """The key came up after being used in a shortcut (another key pressed while it was held): nothing was said."""
        self._off.add(radio)  # (that key's own clip: Alt, the intercom's, in a shortcut while the push-to-talk on the
        # joystick was held dropped 27 seconds of a call to ground)
        self.release(radio)

    def release(self, radio: int = 1) -> None:
        if self._loop is not None:
            event = IntercomReleased(t=self.now(), to=_to(radio)) if radio <= INTERCOM else PttReleased(t=self.now(), radio=radio)
            self._loop.call_soon_threadsafe(lambda: self.bus.publish(event))

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        check = self._loop.create_task(self._check_at_start()) \
            if hasattr(self.capture, "refresh") and hasattr(self.capture, "idle_s") else None
        try:
            await self._listen()
        finally:
            if check is not None:
                check.cancel()  # (the flight over: the microphone isn't reopened after it)

    async def _listen(self) -> None:
        async for event in self._inputs:
            if isinstance(event, (PttPressed, IntercomPressed)):
                radio = _radio_of(event)
                if self._held is not None:  # one microphone: the second key waits for the first to come up
                    continue
                self._held = self._radio = radio
                self._skipping = radio > INTERCOM and self.skip_radio is not None and self.skip_radio()
                if self._skipping:
                    continue  # (the microphone left alone: nothing recorded, nothing transcribed)
                if getattr(self.capture, "idle_s", 0.0) > STALLED_S:
                    await self._stalled_microphone()
                self.capture.begin()
            elif isinstance(event, (PttReleased, IntercomReleased)):
                radio = _radio_of(event)
                cancelled = radio in self._off
                self._off.discard(radio)
                if self._held != radio:
                    continue
                self._cancelled = cancelled
                self._held = None
                if self._skipping:
                    self._skipping = self._cancelled = False
                    log.info("Push-to-talk on the online network's frequency: not transcribed")
                    self.bus.publish(Transcript(t=self.now(), text="", radio=radio, source="cancelled"))
                    continue
                if self._cancelled:
                    self._cancelled = False
                    self.capture.end()
                    log.info("Push-to-talk key used in a shortcut: nothing sent")
                    if radio > INTERCOM:  # ATC is waiting for this transmission: it was nothing
                        self.bus.publish(Transcript(t=self.now(), text="", radio=radio, source="cancelled"))
                    else:
                        self._unheard(radio, "the key was used in a shortcut with another key, so nothing was sent")
                    continue
                await asyncio.sleep(self.tail_s)  # the last word often ends as the switch is let go
                audio = self.capture.end()
                try:
                    self.bus.publish(await self._transcribe(audio))
                except Exception:
                    log.exception("Speech-to-text failed")
                    self.bus.publish(self._heard("", None, None, 0.0))

    def _unheard(self, radio: int, why: str) -> None:
        """A press of the intercom (or the cabin's) key that came to nothing: the pilot is told why. The copilot said
        nothing and the app showed nothing, so it looked like the key didn't work."""
        who = "The cabin crew" if radio < INTERCOM else "The copilot"
        self.bus.publish(AtcAlert(t=self.now(), kind="intercom", detail=f"{who} heard nothing: {why}"))

    def _heard(self, text: str, confidence: float | None, ref: str | None, stt_ms: float,
               why: str = "no words were made out") -> Transcript | IntercomHeard:
        if self._radio <= INTERCOM:
            if not text:
                self._unheard(self._radio, why)
            return IntercomHeard(t=self.now(), text=text, confidence=confidence, audio_ref=ref, stt_ms=stt_ms,
                                 to=_to(self._radio))
        return Transcript(t=self.now(), text=text, radio=self._radio, confidence=confidence, audio_ref=ref, stt_ms=stt_ms,
                          source="voice", language=self._said_in or ("en" if self.radio_language else ""))

    async def _check_at_start(self) -> None:
        """The microphone sending nothing from the start: found out then, not at the first press 48 minutes into the
        flight. Each of Windows's ways to it tried (one can be stuck while the others hear); none: the pilot's told."""
        await asyncio.sleep(START_CHECK_S)
        if self.capture.idle_s < START_CHECK_S * 0.8 or self._held is not None:
            return
        name = getattr(self.capture, "name", "The microphone")
        for _ in range(START_TRIES):
            try:
                await asyncio.to_thread(self.capture.refresh, another=True)
            except Exception as exc:  # noqa: BLE001
                log.info("Couldn't reopen the microphone: %s", exc)
                break
            await asyncio.sleep(DEAD_CHECK_S * 2)
            if self.capture.idle_s < DEAD_CHECK_S * 1.6:
                log.info("%s: hearing it now, another way round (it sent nothing at first)", name)
                return
        log.warning("%s isn't sending any audio at all: unplug it and plug it back in (or pick another in "
                    "Settings > Push-to-talk)", name)

    async def _stalled_microphone(self) -> None:
        """The microphone stopped sending audio without an error: reopened, so this press is heard."""
        log.warning("%s stopped sending audio %.0f s ago; reopening it", getattr(self.capture, "name", "The microphone"),
                    self.capture.idle_s)
        try:
            await asyncio.to_thread(self.capture.refresh)
        except Exception as exc:  # a missing device: keep going, the next press tries again
            log.warning("Could not reopen the microphone: %s", exc)
            return
        asyncio.get_running_loop().create_task(self._still_dead())  # the press goes on meanwhile

    async def _still_dead(self) -> None:
        """Reopened and still nothing: Windows isn't giving the microphone any audio, to any program (a USB
        microphone's stream stuck). "Too short for speech" on every press said nothing of that."""
        await asyncio.sleep(DEAD_CHECK_S)
        if self.capture.idle_s >= DEAD_CHECK_S * 0.8:
            log.warning("%s isn't sending any audio at all: unplug it and plug it back in (or pick another "
                        "in Settings > Push-to-talk), then press again", getattr(self.capture, "name", "The microphone"))

    async def _silent_microphone(self, audio_s: float) -> None:
        """The microphone sent silence. Reopen it: if the system default input was changed (Windows
        Settings > Sound > Input) the new one is used from the next transmission."""
        before = getattr(self.capture, "name", "the microphone")
        log.warning("Push-to-talk for %.1f s but %s heard nothing", audio_s, before)
        if not hasattr(self.capture, "refresh"):
            return
        self._silent_presses += 1
        try:
            # Twice silent: the same microphone another way (Windows lists each one several times, and one can go
            # quiet while the others still hear).
            again = self._silent_presses >= 2
            after = await asyncio.to_thread(self.capture.refresh, another=again) if again else \
                await asyncio.to_thread(self.capture.refresh)
        except Exception as exc:  # a missing device: keep going, the next press tries again
            log.warning("Could not reopen the microphone: %s", exc)
            return
        log.info("Microphone reopened as device %s", getattr(self.capture, "device", None))
        if after != before:
            log.warning("Microphone is now %s (the system default input)", after)
        else:
            log.warning("Still using %s. Check that it's the right input in your sound settings, or pick one "
                        "with --mic (see: localtc voice devices)", after)

    def _radio_sure(self) -> float:
        """How sure the language heard must be to take a radio call as in the pilot's own: less sure once they chose it
        in the settings, or their last call was in it. French on the ramp, mixed with aviation's English words ("demande
        clearance pour LFPZ"), was read under the bar, heard as English ("Demand clearance to LFPZ", "Charge the wall
        battery") and every call was "say again", round and round."""
        if self._radio_last == self.radio_language or (self.radio_language_chosen and self._radio_last != "en"):
            return KEPT_LANGUAGE_SURE
        return OWN_LANGUAGE_SURE

    async def _transcribe(self, audio) -> Transcript | IntercomHeard:
        audio_s = len(audio) / SAMPLE_RATE
        if audio_s < MIN_CLIP_S:
            log.info("Push-to-talk too short for speech (%.1f s)", audio_s)
            return self._heard("", None, None, 0.0, why=f"the key was held only {audio_s:.1f} s")
        if rms(audio) < SILENCE_RMS:
            # All zeros: the system sent nothing (a headset still changing to its microphone, a microphone not allowed).
            # A little noise: it hears, but very faintly.
            peak = float(abs(audio).max())
            log.info("The microphone's loudest in that: %s", f"{20 * math.log10(peak):.0f} dB" if peak else "nothing at all")
            await self._silent_microphone(audio_s)
            return self._heard("", None, None, 0.0, why=f"{getattr(self.capture, 'name', 'the microphone')} sent only silence")
        self._silent_presses = 0
        ref = self.recorder.save_audio(to_pcm16(audio), sample_rate=SAMPLE_RATE) if self.recorder else None
        hints = self.hints() if (self.hints and self.vocabulary) else VocabularyHints()
        if self._radio <= INTERCOM:  # the words a pilot says to the crew, never ATC's names and numbers
            hints = VocabularyHints(style=CREW_STYLE)
        prompt = build_prompt(hints) if self.vocabulary else ""
        speech = trim_silence(audio)
        words = hotwords(hints)
        kwargs = {}
        transcriber = self.transcriber
        in_language = self._radio <= INTERCOM
        self._said_in = ""
        if self.radio_language and not in_language and (tell := getattr(self.intercom_transcriber, "language_of", None)):
            # ATC in the pilot's own language: a call in it is heard as it was said, and ATC answers in it.
            code, sure = await asyncio.to_thread(tell, speech)
            if code == "en" and sure >= ENGLISH_SURE:
                self._radio_last = "en"
            if code == self.radio_language and sure >= self._radio_sure():
                log.info("The radio call was in %s (%.2f): ATC answers in it", code, sure)
                self._said_in = self._radio_last = code
                radio = VocabularyHints(callsign=hints.callsign, callsign_spoken="", type_word=hints.type_word,
                                        stations=hints.stations,
                                        airports=hints.airports, runways=hints.runways, taxiways=hints.taxiways,
                                        procedures=hints.procedures, fixes=hints.fixes,
                                        style=RADIO_STYLE_IN.get(code, " "))
                hints = radio
                prompt, words, kwargs = (build_prompt(radio).strip() if self.vocabulary else ""), "", {"language": code}
                transcriber = self.intercom_transcriber
        elif self.intercom_language and not in_language and (tell := getattr(self.intercom_transcriber, "language_of", None)):
            # The pilot's own language on the radio: heard as English it was English of a sort ("Remove the brake of the
            # steering wheel"), so ATC only said "say again" and nobody could tell them why. Heard as it was said.
            code, sure = await asyncio.to_thread(tell, speech)
            in_language = code == self.intercom_language and sure >= OWN_LANGUAGE_SURE
            if in_language:
                log.info("The radio call was in %s (%.2f)", code, sure)
        if in_language and self.intercom_language:
            # The copilot talked to in the pilot's language: heard as that language, listening for the crew's words in it.
            hints = VocabularyHints(style=CREW_STYLE_IN.get(self.intercom_language, " "))
            prompt, words, kwargs = (build_prompt(hints).strip() if self.vocabulary else ""), "", {"language": self.intercom_language}
            transcriber = self.intercom_transcriber
        result = await asyncio.to_thread(transcriber.transcribe, speech, prompt=prompt, hotwords=words, **kwargs)
        text = fixup(result.text) if result.no_speech < NO_SPEECH else ""
        text = match_names(without_prompt(text, hints) if prompt else text, hints)
        if text and prompt and echoes_prompt(text, hints):
            log.info("Dropped %r: only the prompt's own words, read back from a press without speech", text[:80])
            text = ""
        if text and made_up(text, audio_s) and (prompt or words):
            # Caught in a loop on the airport's names it was given ("United 318, A15, A15, A15, ..." for a 22 s
            # clearance readback, dropped, and ATC asked "how do you read?"): heard again without them.
            log.info("Heard %r, the same few over and over: once more without the airport's words", text[:80])
            again = await asyncio.to_thread(transcriber.transcribe, speech, prompt="", hotwords="", **kwargs)
            if again.no_speech < NO_SPEECH and (redone := fixup(again.text)) and not made_up(redone, audio_s):
                result, text = again, redone
                prompt = ""  # (heard without it already)
        if text and prompt and result.audio_s >= SHORT_FROM_S and len(text.split()) < result.audio_s * SHORT_WORDS_PER_S:
            # Far fewer words than the speech holds: Whisper stopped after the first sentence ("Fiumicino Clearance,
            # Emirates 98." from 11 s of "... request IFR to Dubai as filed"). Heard again with only the callsign and
            # the stations to go on, and the longer kept.
            short = build_prompt(VocabularyHints(callsign=hints.callsign, callsign_spoken=hints.callsign_spoken,
                                                 type_word=hints.type_word,
                                                 stations=hints.stations, style=" "))
            again = await asyncio.to_thread(transcriber.transcribe, speech, prompt=short.strip(), hotwords="", **kwargs)
            redone = match_names(fixup(again.text), hints) if again.no_speech < NO_SPEECH else ""
            if len(redone.split()) >= 1.5 * len(text.split()) and not made_up(redone, audio_s, again.confidence):
                log.info("Heard only %r in %.1f s of speech: heard again as %r", text, result.audio_s, redone)
                result, text = again, redone
        if text and result.confidence < GUESSED_CONFIDENCE and audio_s <= GUESSED_MAX_S:
            log.info("Dropped %r: confidence %.2f on %.1f s of audio, made up from noise", text, result.confidence, audio_s)
            text = ""
        elif text and made_up(text, audio_s, result.confidence):
            log.info("Dropped %r: more words than %.1f s of audio holds, or the same few over and over", text[:80], audio_s)
            text = ""
        log.info("Heard %r in %.1f s of audio (%.1f s with speech, %.0f ms, confidence %.2f)", text, audio_s,
                 result.audio_s, result.latency_ms, result.confidence)
        heard = self._heard(text, result.confidence, ref, result.latency_ms)
        if text and CLIPS.enabled:  # what was said, to play again from the radio log
            await asyncio.to_thread(CLIPS.put, clip_id(heard), speech, SAMPLE_RATE)
        return heard
