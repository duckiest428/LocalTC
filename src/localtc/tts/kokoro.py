"""Kokoro-82M on this PC: more natural voices than Piper, offline, at a cost in time (about 0.3 s of work per second of
speech on a fast CPU, where Piper takes 0.03).

The model is hexgrad's Kokoro-82M (Apache-2.0), run through ONNX Runtime by the ``kokoro-onnx`` package (MIT; it
brings ``phonemizer`` and espeak-ng, both GPL-3.0, as Piper does). The model files are kokoro-onnx's conversions
of the v1.0 weights, downloaded once to the voices folder (``[tts] voices_dir``) and checked against their SHA-256:
``kokoro-v1.0.onnx`` (310 MB, full precision: the quicker of the two on the CPUs tried) or ``kokoro-v1.0.int8.onnx``
(88 MB), and ``voices-v1.0.bin`` (27 MB, every voice).

Kokoro is the LocalTC voice library: every person on the radio speaks English with the accent of where they're
from (``accents.py``: the English phonemes moved onto their language's sounds) in voices of their region
(``library.py``: Kokoro's own French, Spanish, Italian, Portuguese, Hindi, Japanese and Mandarin voices, and blends
of two for the rest). Stations are cast from the pool of their accent and sex (``persona.Casting``): no two people
share a voice while another is free, and each person's pitch moves it a little more their own. Someone talking in
another language (the copilot in yours, ATC in it where you choose, the cabin crew) speaks it with Kokoro where the
language's voices are Kokoro's (``languages.py``: ``"kokoro:<voice>"``), reading it as it's written.
"""

import hashlib
import logging
import re
import time
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

from localtc.dsp.radio import resample
from localtc.tts.accents import Accent, accent_for, accented
from localtc.tts.library import parts, voices_for
from localtc.tts.persona import Casting, Persona
from localtc.tts.providers import TtsError
from localtc.tts.synth import Speech

log = logging.getLogger(__name__)
# espeak's phonemizer warns "words count mismatch" on most lines (harmless: the line is still spoken), filling the log.
# (A filter, as phonemizer sets its own logger's level when it makes its backend, after this.)
logging.getLogger("phonemizer").setLevel(logging.ERROR)
logging.getLogger("phonemizer").addFilter(lambda record: "words count mismatch" not in record.getMessage())

RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = {  # name: (bytes, sha256)
    "kokoro-v1.0.onnx": (325532387, "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"),
    "kokoro-v1.0.int8.onnx": (92361271, "6e742170d309016e5891a994e1ce1559c702a2ccd0075e67ef7157974f6406cb"),
    "voices-v1.0.bin": (28214398, "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
}
MODELS = {"fp32": "kokoro-v1.0.onnx", "int8": "kokoro-v1.0.int8.onnx"}
VOICES_FILE = "voices-v1.0.bin"
SAMPLE_RATE = 24000
USER_AGENT = "LocalTC (+https://localtc.tech)"

PITCH = 0.01  # a person's pitch (persona.pitch, percent) moved this much a step: each a voice a little their own


def model_path(voices_dir: Path, model: str = "fp32") -> Path:
    return voices_dir / "kokoro" / MODELS.get(model, MODELS["fp32"])


def voices_path(voices_dir: Path) -> Path:
    return voices_dir / "kokoro" / VOICES_FILE


def installed(voices_dir: Path, model: str = "fp32") -> bool:
    return all(p.is_file() and p.stat().st_size == FILES[p.name][0]
               for p in (model_path(voices_dir, model), voices_path(voices_dir)))


def available() -> str:
    """"" when the kokoro-onnx package is installed; else what to install."""
    try:
        import kokoro_onnx  # noqa: F401
    except ImportError:
        return "the kokoro-onnx package isn't installed (run Install LocalTC again)"
    return ""


def download(voices_dir: Path, model: str = "fp32", progress=None) -> Path:
    """The model and the voices, once, checked against their SHA-256; returns the model's path."""
    folder = voices_dir / "kokoro"
    folder.mkdir(parents=True, exist_ok=True)
    for name in (MODELS.get(model, MODELS["fp32"]), VOICES_FILE):
        size, digest = FILES[name]
        target = folder / name
        if target.is_file() and target.stat().st_size == size:
            continue
        part = target.with_suffix(target.suffix + ".part")
        h = hashlib.sha256()
        req = urllib.request.Request(RELEASE + name, headers={"User-Agent": USER_AGENT})
        log.info("Downloading Kokoro %s (%d MB) ...", name, size // 2**20)
        with urllib.request.urlopen(req, timeout=60) as resp, part.open("wb") as out:
            got = 0
            while chunk := resp.read(1 << 20):
                out.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(f"Downloading the voice library ({name}) ...", got / size)
        if h.hexdigest() != digest:
            part.unlink(missing_ok=True)
            raise OSError(f"{name}: the download doesn't match its checksum")
        part.replace(target)
    return model_path(voices_dir, model)


def pool_for(persona: Persona) -> tuple[str, Accent | None, list[str]]:
    """Kokoro's English for a persona ("en-us"/"en-gb"), its accent (accents.py: its region's, None for none in
    particular) and the voices it's cast from (library.py: its accent's, of its sex)."""
    accent = accent_for(persona.locale)
    lang = "en-gb" if accent is not None and accent.english == "gb" else "en-us"
    return lang, accent, list(voices_for(accent, persona.sex))


def crew_pool(persona: Persona) -> tuple[list[str], int]:
    """The crew's voices: their first pool (the copilot's pick is one of it, the cabin's and the ramp's first choice
    too), then the controllers' others, for when the controllers have taken all of it; and how many are the first."""
    accent = accent_for(persona.locale)
    own = voices_for(accent, persona.sex, crew=True)
    return [*own, *(v for v in voices_for(accent, persona.sex) if v not in own)], len(own)


# Places (a centre's, a city's) espeak reads by English spelling, and how they're said. "ed-MON-ton" isn't Edmonton:
# "it's pronounced ed-men-ten".
PLACES = {
    "Edmonton": "ˈɛdməntən", "Moncton": "mˈʌŋktən", "Kelowna": "kəlˈoʊnə", "Iqaluit": "ɪkˈæluːɪt", "Saguenay": "sˈæɡəneɪ",
    "Reykjavik": "ɹˈeɪkjəvˌiːk", "Maastricht": "mˈɑːstɹɪkt", "Langen": "lˈɑːŋən", "Bremen": "bɹˈeɪmən", "Rhein": "ɹˈaɪn",
    "Karlsruhe": "kˈɑːɹlzɹuːə", "Wien": "vˈiːn", "Warszawa": "vɑːɹʃˈɑːvə", "Beograd": "bˈeɪoʊɡɹˌɑːd", "Stavanger": "stəvˈæŋɚ",
    "Dubai": "duːbˈaɪ", "Chennai": "tʃənˈaɪ", "Kolkata": "koʊlkˈɑːtə", "Fukuoka": "fˌuːkuːˈoʊkə", "Ho Chi Minh": "hˈoʊ tʃˈiː mˈɪn",
    "Nadi": "nˈændi", "Ezeiza": "ɛzˈeɪzə", "Curitiba": "kˌʊɹɪtʃˈiːbə", "Recife": "ɹɛsˈiːfi", "Mazatlan": "mˌɑːzətlˈɑːn",
    "Monterrey": "mˌɑːntəɹˈeɪ",
}
PLACE_NAMES = re.compile(r"\b(" + "|".join(PLACES) + r")\b")


class KokoroVoices:
    id = "kokoro"
    name = "Kokoro"
    local = True

    def __init__(self, voices_dir: Path, *, model: str = "fp32", rate: float = 1.0, threads: int = 4,
                 engine: Any = None) -> None:
        """``rate``: the speaking speed (1 Kokoro's own: about Piper's 1.15). ``threads``: the CPU threads it may
        use (the sim needs the rest). ``engine``: a loaded ``kokoro_onnx.Kokoro`` (tests)."""
        self.voices_dir, self.model, self.rate, self.threads = voices_dir, model, rate, threads
        self.engine = engine
        self.casting = Casting()
        self._styles: dict[str, Any] = {}
        self._read: dict[tuple[str, str], str] = {}  # a place (and the English) as espeak reads it: ``_places``
        self.load_s = 0.0
        self.error = ""

    def ready(self) -> str:
        if self.engine is not None:
            return ""
        if self.error:
            return self.error
        if why := available():
            return why
        if not installed(self.voices_dir, self.model):
            return "the Kokoro model isn't downloaded (Settings > Voices, or localtc tts kokoro)"
        return ""

    def load(self) -> None:
        """Load the model (about half a second; a few hundred MB of memory)."""
        if self.engine is not None:
            return
        import onnxruntime as ort
        from kokoro_onnx import Kokoro

        started = time.monotonic()
        try:
            options = ort.SessionOptions()
            if self.threads:
                options.intra_op_num_threads = self.threads
            # Its threads sleep between one step and the next instead of spinning: beside the sim, on the same cores, a
            # line was made an eighth quicker, and the sim has the time they'd have burnt.
            options.add_session_config_entry("session.intra_op.allow_spinning", "0")
            session = ort.InferenceSession(str(model_path(self.voices_dir, self.model)), options,
                                           providers=["CPUExecutionProvider"])
            self.engine = Kokoro.from_session(session, str(voices_path(self.voices_dir)))
        except Exception as exc:
            self.error = f"Kokoro didn't load: {type(exc).__name__}: {exc}"
            raise
        self.load_s = time.monotonic() - started
        log.info("Kokoro %s loaded (%.1f s, %d threads)", self.model, self.load_s, self.threads)

    def style(self, voice: str) -> Any:
        """A voice's style vector (a blend's mixed from its two)."""
        if voice not in self._styles:
            self._styles[voice] = sum(share * self.engine.get_voice_style(name) for name, share in parts(voice))
        return self._styles[voice]

    def voice_for(self, persona: Persona) -> tuple[str, str]:
        lang, accent, pool = pool_for(persona)
        if persona.crew:
            pool, first = crew_pool(persona)
            return lang, self.casting.cast(persona, pool, first)
        if persona.role == "chatter":
            # Another flight's pilot: from its accent's voices of either sex, so there's a free one before a
            # controller's is shared (a small accent's voices ran out, and Roma Radar spoke for KNE 660 too)
            pool = [*pool, *(v for v in voices_for(accent, "F" if persona.sex == "M" else "M") if v not in pool)]
        return lang, self.casting.cast(persona, pool)

    def speaks(self, language: str) -> bool:
        """Kokoro speaks ``language`` well enough itself (some of its voices in languages.py are Kokoro's); else
        that language's Piper."""
        from localtc.languages import language as language_of

        lang = language_of(language)
        return lang is not None and lang.kokoro

    def takes(self, persona: Persona) -> bool:
        """It speaks for ``persona``: in English, or in another language with one of its own voices of it."""
        return not persona.foreign or bool(self.foreign_voice(persona))

    @staticmethod
    def foreign_voice(persona: Persona) -> str:
        """The Kokoro voice of the persona's language it was cast ("" one of Piper's: Piper speaks it)."""
        from localtc.languages import KOKORO, language

        spec = persona.voice
        if not spec and (lang := language(persona.language)) is not None and lang.pool(persona.sex):
            spec = lang.pool(persona.sex)[0]  # (not cast by a chain: the copilot's, the first)
        return spec.removeprefix(KOKORO) if spec.startswith(KOKORO) else ""

    def phonemes(self, text: str, persona: Persona) -> str:
        """The line's phonemes as the persona says them: its English, in its accent."""
        lang, accent, _ = pool_for(persona)
        return accented(self._places(text, self.engine.tokenizer.phonemize(text, lang), lang), accent)

    def _places(self, text: str, phonemes: str, lang: str) -> str:
        """The places its English reads wrong, as they're said (``PLACES``)."""
        for place in PLACE_NAMES.findall(text):
            if (key := (place, lang)) not in self._read:
                self._read[key] = self.engine.tokenizer.phonemize(place, lang).strip()
            right = PLACES[place]
            if lang == "en-gb":
                for us, gb in (("oʊ", "əʊ"), ("æ", "a"), ("ɚ", "ə"), ("ɑːɹ", "ɑː")):
                    right = right.replace(us, gb)
            if self._read[key]:
                phonemes = phonemes.replace(self._read[key], right)
        return phonemes

    def synthesize(self, text: str, persona: Persona) -> Speech:
        if persona.foreign and not self.foreign_voice(persona):
            raise TtsError("unavailable", f"a Piper voice speaks {persona.language}")  # the next voice: Piper's
        if why := self.ready():
            raise TtsError("unavailable", why)
        self.load()
        started = time.monotonic()
        # A person's pitch: the voice spoken that much slower and played back faster (its pace kept, its pitch and
        # its formants moved), so two people cast the same voice still don't sound like one.
        shift = 1.0 + PITCH * persona.pitch
        speed = float(np.clip(self.rate * persona.pace / shift, 0.6, 1.8))
        if persona.foreign:  # another language: the voice of it they were cast, reading it as it's written
            from localtc.languages import language

            espeak, voice = language(persona.language).espeak, self.foreign_voice(persona)
            if voice == "*":  # their own (the cabin crew, the ramp): the same person in both languages
                voice = self.voice_for(persona)[1]
            # (At its natural pace, as Piper's packs: ATC's brisk rate made another language hard to follow.)
            speed = float(np.clip(persona.pace / shift, 0.6, 1.8))
            audio, rate = self.engine.create(text, self.style(voice), speed=speed, lang=espeak)
        else:
            _, voice = self.voice_for(persona)
            audio, rate = self.engine.create(self.phonemes(text, persona), self.style(voice), speed=speed,
                                             is_phonemes=True)
        audio = np.asarray(audio, dtype=np.float32)
        if shift != 1.0 and len(audio) > 1:  # (band-limited: straight lines between samples dulled the voice)
            audio = resample(audio, rate, rate / shift)
        return Speech(audio, int(rate), (time.monotonic() - started) * 1000, "kokoro", voice)
