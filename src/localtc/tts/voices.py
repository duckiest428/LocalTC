"""Piper voice files: where they live, fetching them, and which speaker says what.

A multi-speaker voice (``en_US-libritts_r-medium`` has 904 speakers) gives every controller
their own voice from one download. ``SPEAKERS`` are the ones Whisper understood best when they
read ATC phraseology (``tools/pick_speakers.py``); each station gets one of them, the same one
every time.
"""

import json
import logging
import os
import sys
import urllib.parse
import urllib.request
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from localtc.folders import data_dir

log = logging.getLogger(__name__)

DEFAULT_VOICE = "en_US-libritts_r-medium"
# Picked by tools/pick_speakers.py: clearest to Whisper reading ATC phraseology, at a brisk pace.
SPEAKERS: tuple[int, ...] = (
    235, 612, 149, 372, 122, 299, 685, 517, 458, 408, 825, 226, 803, 172, 453, 313, 95, 349, 830, 716,
    4, 63, 748, 530, 689, 381, 626, 576, 367, 444, 721, 875, 72, 535, 376, 539, 0, 254, 503, 558,
)
PILOT_SPEAKER_SALT = "pilot"

# Who each speaker of DEFAULT_VOICE is ("F"/"M", by speaker index), for choosing the copilot's voice: LibriSpeech's
# SPEAKERS.TXT through the voice's speaker_id_map.
CREW_PICKS = 8  # voices offered per sex in the copilot settings


def _sex_table() -> str:
    path = Path(__file__).with_name("libritts_sex.txt")
    try:
        return "".join(line.strip() for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith("#"))
    except OSError:
        return ""


SPEAKER_SEX = _sex_table()


def sex_of(speaker: int | None, voice: str = DEFAULT_VOICE) -> str:
    """"F", "M", or "" when unknown."""
    if speaker is None:
        return ""
    return SPEAKER_SEX[speaker] if voice == DEFAULT_VOICE and 0 <= speaker < len(SPEAKER_SEX) else ""


def crew_choices(sex: str, count: int, voice: str = DEFAULT_VOICE) -> list[int]:
    """The speakers offered for the copilot: the clearest (SPEAKERS order) of that sex first, then the rest of
    that sex, CREW_PICKS of them. ``sex`` "any": both. Empty for a single-speaker voice."""
    if count <= 1:
        return []
    want = sex.upper()[:1] if sex.lower() in ("female", "male", "f", "m") else ""
    pool = [s for s in (*SPEAKERS, *range(count)) if s < count]
    picked = [s for s in dict.fromkeys(pool) if not want or sex_of(s, voice) == want]
    return picked[:CREW_PICKS]


def crew_speaker(sex: str, pick: int, count: int, voice: str = DEFAULT_VOICE) -> int | None:
    """The copilot's speaker: choice ``pick`` (0-based, wrapping) of ``sex``'s voices; None for a single voice."""
    choices = crew_choices(sex, count, voice)
    return choices[pick % len(choices)] if choices else None


def default_voices_dir() -> Path:
    if sys.platform == "darwin":
        return data_dir() / "voices"
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) / "LocalTC" / "voices") if base else Path.home() / ".cache" / "localtc" / "voices"


def voice_path(voice: str, voices_dir: Path | None = None) -> Path:
    return (voices_dir or default_voices_dir()) / f"{voice}.onnx"


def installed(voice: str, voices_dir: Path | None = None) -> bool:
    path = voice_path(voice, voices_dir)
    return path.is_file() and path.with_suffix(".onnx.json").is_file()


VOICES_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
# The same collection on Hugging Face's public mirror, for where huggingface.co can't be reached (China).
VOICES_URLS = (VOICES_URL, "https://hf-mirror.com/rhasspy/piper-voices/resolve/main/")


def download(voice: str = DEFAULT_VOICE, voices_dir: Path | None = None,
             progress: Callable[[float], None] | None = None) -> Path:
    """Fetch a voice (once) from the Piper voices collection; returns the .onnx path. Each file is written beside
    its place and moved there whole (a download cut short is never taken for the voice), and the address is quoted
    ("pt_PT-tugão-medium": piper's own downloader can't ask for it). ``progress``: 0-1 as the model comes."""
    target = voices_dir or default_voices_dir()
    target.mkdir(parents=True, exist_ok=True)
    if installed(voice, target):
        return voice_path(voice, target)
    lang, name, quality = voice.split("-", 2)
    log.info("Downloading Piper voice %s to %s", voice, target)
    for ext in (".onnx.json", ".onnx"):
        file = urllib.parse.quote(f"{lang.split('_')[0]}/{lang}/{name}/{quality}/{voice}{ext}")
        path = target / f"{voice}{ext}"
        part = path.with_name(path.name + ".part")
        for i, base in enumerate(VOICES_URLS):
            try:
                with urllib.request.urlopen(base + file, timeout=30) as response, open(part, "wb") as out:
                    size, got = int(response.headers.get("Content-Length") or 0), 0
                    while chunk := response.read(1 << 20):
                        out.write(chunk)
                        got += len(chunk)
                        if progress and size and ext == ".onnx":
                            progress(got / size)
                break
            except OSError as exc:  # URLError and timeouts are OSErrors
                if i == len(VOICES_URLS) - 1:
                    raise
                log.warning("Piper voice %s not downloaded from %s (%s); trying its mirror", voice, base, exc)
        part.replace(path)
    return voice_path(voice, target)


def speaker_count(voice_file: Path) -> int:
    config = json.loads(voice_file.with_suffix(".onnx.json").read_text(encoding="utf-8"))
    return int(config.get("num_speakers", 1))


def shift_key(station: str, shift: int = 0) -> str:
    """The voice of whoever is on shift at ``station`` (the same key as atc_core.personality.shift_key)."""
    return f"{station} #{shift}" if shift else station


def controller_key(station: str, frequency_mhz: float = 0.0, shift: int = 0) -> str:
    """The voice of the controller on ``station``'s ``frequency_mhz``: each sector of a centre and each frequency of an
    approach or a ground a person of their own, as in the real thing (one Denver Center voice from Utah to Kansas
    wasn't); whoever is on shift there."""
    return shift_key(f"{station} {frequency_mhz:.3f}" if frequency_mhz else station, shift)


def speaker_for(key: str, count: int, speakers: tuple[int, ...] = SPEAKERS) -> int | None:
    """A stable speaker for a station ("Phoenix Tower") or role; None for a single-speaker voice."""
    if count <= 1:
        return None
    pool = [s for s in speakers if s < count] or list(range(count))
    return pool[zlib.crc32(key.lower().encode()) % len(pool)]


# --- how each controller speaks ---------------------------------------------------------------------------------
#
# Piper's three knobs, per call: ``length_scale`` (the pace: under 1 faster), ``noise_scale`` (how much the voice
# varies, its expressiveness) and ``noise_w`` (how uneven the timing is: pauses, rhythm). Each kind of controller
# has a manner of its own, and each station a little on top, so pacing tells them apart as much as the words do.

@dataclass(frozen=True)
class Delivery:
    pace: float = 1.0  # multiplies the configured speaking rate: over 1 faster
    noise_scale: float = 0.667  # Piper's defaults
    noise_w: float = 0.8


DELIVERY: dict[str, Delivery] = {
    "clearance": Delivery(0.98, 0.62, 0.75),  # a long clearance, read steadily
    "ground": Delivery(0.95, 0.72, 0.9),  # conversational
    "tower": Delivery(1.08, 0.6, 0.6),  # quick and clipped: a busy runway
    "departure": Delivery(1.04, 0.64, 0.7),
    "approach": Delivery(1.02, 0.64, 0.72),
    "center": Delivery(0.94, 0.62, 0.85),  # slower, measured: long hours, a big sector
    "atis": Delivery(1.0, 0.25, 0.2),  # the recording: flat and even, nearly a machine
    "chatter": Delivery(1.0, 0.7, 0.85),  # other pilots on the frequency
    "pilot": Delivery(1.0, 0.667, 0.8),
}


# The controller's own manner on top of the role's (atc_core.personality's kinds): how fast, how much life in it.
KIND_DELIVERY = {"calm": (0.96, 0.0), "formal": (0.98, -0.05), "friendly": (1.0, 0.05), "strict": (1.03, -0.03),
                 "hurried": (1.08, 0.0), "dry": (1.01, -0.06), "conversational": (0.97, 0.06)}
BUSY_PACE = 1.04  # a busy frequency: a little quicker still


LONG_WORDS, LONG_PACE = 16, 0.84  # this many words to write down and read back: said this much slower


def unhurried(text: str) -> float:
    """The pace of one call to the pilot, times the controller's own: a taxi route or a clearance is said to be written
    down (Dubai's ground read eight taxiways at 245 words a minute), "contact tower" isn't."""
    return LONG_PACE if len(text.split()) >= LONG_WORDS else 1.0


def delivery_for(key: str, kind: str) -> Delivery:
    """``kind``: the role ("tower"), or "role:manner[:busy]" from the transmission ("tower:hurried:busy")."""
    role, _, rest = kind.partition(":")
    manner, _, load = rest.partition(":")
    base = _delivery_for(key, role)
    if manner not in KIND_DELIVERY:
        return base
    pace, life = KIND_DELIVERY[manner]
    pace *= BUSY_PACE if load == "busy" else 1.0
    return Delivery(round(base.pace * pace, 3), round(max(0.2, base.noise_scale + life), 3), base.noise_w)


def _delivery_for(key: str, kind: str) -> Delivery:
    """The manner of a controller (``kind``: clearance ... center, atis, pilot) with this station's own touch
    (``key``: its name): up to 5 % on the pace and a little on the rest, the same every time."""
    base = DELIVERY.get(kind, Delivery())
    if kind in ("atis", "pilot"):
        return base
    h = zlib.crc32(("delivery" + key.lower()).encode())
    pace = base.pace * (0.95 + (h % 101) / 1000)
    return Delivery(round(pace, 3), round(base.noise_scale + ((h >> 8) % 11 - 5) / 100, 3),
                    round(base.noise_w + ((h >> 16) % 11 - 5) / 100, 3))
