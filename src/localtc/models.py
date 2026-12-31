"""The local models a flight uses, what they cost, and which suit this computer.

Three models, each a trade between quality and speed:
- the language model (Ollama) that reads pilot calls,
- Whisper (faster-whisper) that hears them,
- the Piper voice that speaks for ATC.

``PROFILES`` bundles one of each for light, balanced and quality setups. ``recommend``
picks a profile from the hardware (RAM, NVIDIA GPU). The installer (``localtc setup --profile``)
and the app's Settings both use this module, and both download with ``install``.
"""

import ctypes
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelOption:
    id: str
    label: str
    size_mb: int
    speed: str  # how fast, in words a pilot understands
    quality: str
    note: str = ""
    tested: bool = False  # LocalTC's edge cases were run against it


LLM_MODELS = (
    # The one LocalTC is built around now, and the one it was before 0.6.1 (its prompts and checks were tuned to it, and it
    # reads calls a little more surely). Measured on LocalTC's cases and pilots' own off-script calls: Qwen3 1.7B 1.8 GB
    # and about 30% quicker on a CPU, 0.5 s a call on a graphics card.
    ModelOption("qwen3:1.7b", "Qwen3 1.7B", 1400, "fast", "good",
                "Recommended: light and quick (1.8 GB of memory, about half a second per call on a graphics card). "
                "Answers off-script calls well; the script checks every reading.", tested=True),
    ModelOption("llama3.2:3b", "Llama 3.2 3B", 2000, "fast", "good",
                "LocalTC's model before Qwen3 1.7B: reads calls a little more surely, bigger (2.5 GB) and slower.",
                tested=True),
)
DEFAULT_LLM = LLM_MODELS[0].id
FORMER_LLM = "llama3.2:3b"  # the default before 0.6.1: a pilot who has it is asked once whether to keep it (``model_move``)
WHISPER_MODELS = (
    ModelOption("tiny.en", "Tiny", 75, "instant", "basic", "Misses numbers more often."),
    ModelOption("base.en", "Base", 145, "fast", "good", "Recommended without an NVIDIA GPU. About 1 s per call.",
                tested=True),
    ModelOption("small.en", "Small", 480, "medium on CPU", "better",
                "Recommended with an NVIDIA GPU. 2-4 s per call on a CPU.", tested=True),
    ModelOption("medium.en", "Medium", 1500, "slow on CPU", "best", "Needs an NVIDIA GPU for live use."),
)
PIPER_VOICES = (
    ModelOption("en_US-libritts_r-medium", "LibriTTS (every controller a different voice)", 80, "fast", "good",
                "904 speakers in one download: each station keeps its own voice.", tested=True),
)


@dataclass(frozen=True)
class Profile:
    id: str
    label: str
    llm: str
    whisper: str
    voice: str
    description: str
    local_llm: bool = True  # False: the model on this computer off (a cloud model that's on stays on)
    light_voices: bool = False


PROFILES = (
    Profile("light", "Light", DEFAULT_LLM, "tiny.en", "en_US-libritts_r-medium",
            "Older or busy computers: the quickest speech recognition, a few more misheard calls."),
    Profile("balanced", "Balanced", DEFAULT_LLM, "base.en", "en_US-libritts_r-medium",
            "Most computers: what LocalTC is tested with."),
    Profile("quality", "Quality", DEFAULT_LLM, "small.en", "en_US-libritts_r-medium",
            "An NVIDIA GPU: Whisper hears more accurately at the same speed."),
    Profile("least", "Least load", DEFAULT_LLM, "auto", "en_US-libritts_r-medium",
            "The least work beside the sim: the simpler voices, and no language model on this computer.",
            local_llm=False, light_voices=True),
)


@dataclass(frozen=True)
class Hardware:
    os: str
    cpu_cores: int
    ram_gb: float
    gpu: str = ""  # NVIDIA card name, "" without one
    gpu_vram_gb: float = 0.0
    chip: str = ""  # a Mac's ("Apple M4 Max")

    def to_dict(self) -> dict:
        return asdict(self)


def detect_hardware() -> Hardware:
    gpu, vram = _nvidia()
    return Hardware(os=sys.platform, cpu_cores=os.cpu_count() or 1, ram_gb=round(_ram_bytes() / 2**30, 1),
                    gpu=gpu, gpu_vram_gb=vram, chip=_mac_chip())


def _mac_chip() -> str:
    if sys.platform != "darwin":
        return ""
    try:
        return subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def recommend(hw: Hardware) -> Profile:
    by_id = {p.id: p for p in PROFILES}
    if hw.gpu and hw.gpu_vram_gb >= 4:
        return by_id["quality"]
    if 0 < hw.ram_gb < 12 or hw.cpu_cores < 6:
        return by_id["light"]
    return by_id["balanced"]


def profile(profile_id: str) -> Profile:
    for p in PROFILES:
        if p.id == profile_id:
            return p
    raise ValueError(f"unknown profile {profile_id!r}; one of: {', '.join(p.id for p in PROFILES)}")


def apply_profile(cfg, chosen: Profile) -> None:
    cfg.llm.model = chosen.llm
    cfg.voice.model = chosen.whisper
    cfg.tts.voice = chosen.voice
    cfg.tts.light = chosen.light_voices
    if not chosen.local_llm:
        cfg.llm.enabled = False


def _ram_bytes() -> int:
    try:
        if sys.platform == "win32":
            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
            return int(status.ullTotalPhys)
        if sys.platform == "darwin":
            return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return 0


def _nvidia() -> tuple[str, float]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return "", 0.0
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        name, memory = out.stdout.strip().splitlines()[0].rsplit(",", 1)
        return name.strip(), round(float(memory) / 1024, 1)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return "", 0.0


# --- what's installed, and installing it ------------------------------------------------------------------------


@dataclass
class ModelStatus:
    kind: str  # llm, whisper, voice
    id: str
    installed: bool
    detail: str = ""


def status(cfg) -> list[ModelStatus]:
    """Are this config's models downloaded?"""
    from localtc.stt.whisper import default_models_dir, model_path
    from localtc.tts.voices import installed as voice_installed

    out = []
    if cfg.llm.enabled:
        state = _ollama(cfg).status(timeout_s=1.5)
        out.append(ModelStatus("llm", cfg.llm.model, state.reachable and state.has(cfg.llm.model),
                               "" if state.reachable else "Ollama isn't running"))
    whisper = whisper_model(cfg)
    models_dir = Path(cfg.voice.models_dir) if cfg.voice.models_dir else default_models_dir()
    out.append(ModelStatus("whisper", whisper, (model_path(whisper, models_dir) / "model.bin").exists()))
    voices_dir = Path(cfg.tts.voices_dir) if cfg.tts.voices_dir else None
    out.append(ModelStatus("voice", cfg.tts.voice, voice_installed(cfg.tts.voice, voices_dir)))
    if cfg.tts.enabled and cfg.tts.provider == "library" and not cfg.tts.light:
        from localtc.tts import kokoro
        from localtc.tts.voices import default_voices_dir

        # The voice library: Kokoro's model and voices (the accents are LocalTC's own, nothing more to fetch).
        out.append(ModelStatus("kokoro", "LocalTC voice library",
                               kokoro.installed(voices_dir or default_voices_dir(), cfg.tts.kokoro_model),
                               kokoro.available()))
    from localtc.languages import language, radio_language

    lang = (language(cfg.crew.language) if cfg.crew.enabled else None) or language(radio_language(cfg))
    if lang is not None and lang.voices:
        # The copilot talking in the pilot's language, or ATC in it: that language's voice pack on this PC.
        out.append(ModelStatus("voice_lang", ", ".join(lang.voices),
                               all(voice_installed(v, voices_dir) for v in lang.voices)))
    return out


def radio_model(cfg) -> str:
    """The model that hears the radio, English whatever the copilot is talked to in: the multilingual one of the same
    size heard "Frontier 603" as "Frontier 600 and 3", and "IFR" as "IFO"."""
    from localtc.stt.whisper import auto_model, cuda_libraries

    return cfg.voice.model if cfg.voice.model != "auto" else \
        auto_model(cfg.voice.device == "cuda" or (cfg.voice.device == "auto" and bool(_nvidia()[0]) and cuda_libraries()))


def whisper_model(cfg) -> str:
    """The Whisper model a flight will load ("auto" resolved without importing the GPU libraries). An NVIDIA card
    counts only with its CUDA libraries installed: without them Whisper runs on the CPU."""
    from localtc.languages import language, radio_language

    model = radio_model(cfg)

    # The copilot talked to in another language, or ATC in yours: the same size that knows them all (English on the
    # radio still heard by the English model).
    return model.removesuffix(".en") if language(cfg.crew.language) is not None or radio_language(cfg) else model


Progress = Callable[[str, float | None], None]  # (message, fraction 0-1 or None when unknown)


def install(cfg, kind: str, progress: Progress | None = None) -> bool:
    """Download one of this config's models. Returns True when it's ready."""
    say = progress or (lambda message, fraction: None)
    if kind == "whisper":
        from localtc.stt.whisper import download

        model = whisper_model(cfg)
        say(f"Downloading Whisper {model} ...", None)
        download(model, Path(cfg.voice.models_dir) if cfg.voice.models_dir else None)
        if (radio := radio_model(cfg)) != model:
            say(f"Downloading Whisper {radio} ...", None)
            download(radio, Path(cfg.voice.models_dir) if cfg.voice.models_dir else None)
        say(f"Whisper {model} ready", 1.0)
        return True
    if kind == "voice":
        from localtc.tts.voices import download, voice_path

        voices_dir = Path(cfg.tts.voices_dir) if cfg.tts.voices_dir else None
        say(f"Downloading voice {cfg.tts.voice} ...", None)
        path = download(cfg.tts.voice, voices_dir)
        say(f"Voice ready ({path.stat().st_size // 2**20} MB)" if path.exists() else "Voice ready", 1.0)
        return voice_path(cfg.tts.voice, voices_dir).exists()
    if kind == "voice_lang":
        from localtc.languages import language, radio_language
        from localtc.tts.voices import download, installed

        lang = language(cfg.crew.language) or language(radio_language(cfg))
        if lang is None or not lang.voices:
            return True
        voices_dir = Path(cfg.tts.voices_dir) if cfg.tts.voices_dir else None
        for i, voice in enumerate(lang.voices):
            say(f"Downloading the {lang.english} voices ...", i / len(lang.voices))
            download(voice, voices_dir, lambda f, i=i: say(f"Downloading the {lang.english} voices ...",
                                                           (i + f) / len(lang.voices)))
        say(f"The {lang.english} voices are ready", 1.0)
        return all(installed(v, voices_dir) for v in lang.voices)
    if kind == "kokoro":
        from localtc.tts import kokoro
        from localtc.tts.voices import default_voices_dir

        if why := kokoro.available():
            say(f"The voice library can't run: {why}", None)
            return False
        voices_dir = Path(cfg.tts.voices_dir) if cfg.tts.voices_dir else default_voices_dir()
        kokoro.download(voices_dir, cfg.tts.kokoro_model, say)
        say("The voice library is ready", 1.0)
        return kokoro.installed(voices_dir, cfg.tts.kokoro_model)
    if kind == "llm":
        from localtc import components

        backend = _ollama(cfg)
        state = backend.status()
        if not state.reachable and sys.platform == "win32":
            # Ollama first: installed if it isn't (the setup leaves it to the app), started if it is.
            if not components.install_ollama(say):
                return False
            state = backend.status()
        elif not state.reachable and sys.platform == "darwin" and components.start_ollama(wait_s=20):  # (installed, not open)
            state = backend.status()
        if not state.reachable:
            say("Ollama isn't running: install it from ollama.com and start it", None)
            return False
        if state.has(cfg.llm.model):
            say(f"{cfg.llm.model} is installed", 1.0)
            return True
        return backend.pull(on_progress=lambda text, fraction: say(f"{cfg.llm.model}: {text}", fraction))
    raise ValueError(f"unknown model kind {kind!r}")


def model_move(cfg, state) -> dict | None:
    """What to ask a pilot whose LocalTC moved from Llama 3.2 3B to Qwen3 1.7B, once (``[ui] model_moved``): whether to
    download the new one (when it isn't there) and whether to keep the old one. None: nothing to ask (asked already, the
    model chosen isn't the new default, Ollama can't say, or the old one isn't installed)."""
    if cfg.ui.model_moved or not cfg.llm.enabled or cfg.llm.model != DEFAULT_LLM or not state.reachable             or not state.has(FORMER_LLM):
        return None
    new = next(m for m in LLM_MODELS if m.id == DEFAULT_LLM)
    return {"new": new.id, "new_label": new.label, "new_mb": new.size_mb, "download": not state.has(DEFAULT_LLM),
            "old": FORMER_LLM, "old_label": "Llama 3.2 3B",
            "old_gb": round((state.sizes.get(FORMER_LLM) or 2_019_000_000) / 1e9, 1)}


def voice_update(cfg) -> dict | None:
    """New voices for what this PC already has, to ask about at the start: the voice pack of the language spoken (the
    copilot's, or ATC's) with voices LocalTC has added since it was downloaded (some of its voices here, not all), and
    the voice library's files, when a new LocalTC carries new ones (an older model or voices file in its folder, not
    the current one). None: nothing new. Asked at every start until they're in (a pack never downloaded isn't new: it's
    downloaded when it's first needed, or from Settings)."""
    from localtc.languages import language, radio_language, voice_mb
    from localtc.tts.voices import default_voices_dir, installed

    voices_dir = Path(cfg.tts.voices_dir) if cfg.tts.voices_dir else default_voices_dir()
    kinds, mb, parts = [], 0, []
    lang = language(cfg.crew.language) or language(radio_language(cfg))
    if cfg.tts.enabled and lang is not None:
        missing = [v for v in lang.voices if not installed(v, voices_dir)]
        if missing and len(missing) < len(lang.voices):
            kinds.append("voice_lang")
            mb += sum(voice_mb(v) for v in missing)
            parts.append({"kind": "voice_lang", "language": lang.native, "english": lang.english, "count": len(missing)})
    if cfg.tts.enabled and cfg.tts.provider == "library" and not cfg.tts.light:
        from localtc.tts import kokoro

        folder = voices_dir / "kokoro"
        wanted = (kokoro.MODELS.get(cfg.tts.kokoro_model, kokoro.MODELS["fp32"]), kokoro.VOICES_FILE)
        if not kokoro.available() and not kokoro.installed(voices_dir, cfg.tts.kokoro_model) and folder.is_dir() \
                and any(f.suffix in (".onnx", ".bin") for f in folder.iterdir()):
            kinds.append("kokoro")
            mb += sum(kokoro.FILES[n][0] for n in wanted if not ((folder / n).is_file()
                                                                and (folder / n).stat().st_size == kokoro.FILES[n][0])) // 2**20
            parts.append({"kind": "kokoro"})
    return {"kinds": kinds, "mb": mb, "parts": parts} if kinds else None


def _ollama(cfg):
    from localtc.llm import OllamaBackend

    return OllamaBackend(model=cfg.llm.model, base_url=cfg.llm.base_url, keep_alive=cfg.llm.keep_alive, num_ctx=cfg.llm.num_ctx)


def catalog() -> dict:
    return {"llm": [asdict(m) for m in LLM_MODELS], "whisper": [asdict(m) for m in WHISPER_MODELS],
            "voice": [asdict(m) for m in PIPER_VOICES], "profiles": [asdict(p) for p in PROFILES]}
