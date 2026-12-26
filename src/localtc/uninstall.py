"""What LocalTC leaves on a PC beside its own folder, taken away when it's uninstalled (Windows Settings > Apps).

``installer/localtc.nsi``'s uninstaller runs this with LocalTC's own Python before its folder goes:

    python -m localtc.uninstall --root <install folder> [--models] [--data]

Always: LocalTC's packages in the sims' Community folders. ``--models``: the speech recognition, the voices, the
downloads and the language models it uses in Ollama. ``--data``: the settings, the logbook, the recordings and the
sign-ins and keys in the Windows credential store. Without ``--data`` the recordings, which are in LocalTC's own folder,
move to the data folder with the logbook.

Only what's LocalTC's by name is touched: a models or voices folder of the pilot's own choosing loses the models LocalTC
downloads and nothing else, and Ollama stays, with every other model in it.
"""

import argparse
import logging
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

from localtc.config import Config, ConfigError, data_dir, load_config

log = logging.getLogger("localtc.uninstall")
MODEL_DIRS = ("models", "voices", "tts_cache", "downloads", "updates")  # in the data folder: fetched or made again
VOICE_FILES = re.compile(r"[a-z]{2}_[A-Z]{2}-.+\.onnx(?:\.json)?")  # Piper's ("en_US-libritts_r-medium.onnx")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _remove(path: Path) -> bool:
    """The folder or file gone (True), or not there; False and a word about it when it can't be."""
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()
        else:
            return True
    except OSError as exc:
        print(f"Couldn't remove {path}: {exc}")
        return False
    print(f"Removed {path}")
    return True


def sim_packages(roots: list[Path] | None = None) -> None:
    from localtc import simpkg

    for community in simpkg.community_folders(roots):
        for package in (simpkg.PANEL.name, simpkg.PACKAGE.name):
            if (community / package).is_dir():
                _remove(community / package)


def models(cfg: Config, folder: Path) -> None:
    for name in MODEL_DIRS:
        _remove(folder / name)
    # A folder of the pilot's own: only the files LocalTC puts there, whatever else is in it stays.
    if cfg.voice.models_dir and (own := Path(cfg.voice.models_dir)).is_dir():
        for path in own.glob("faster-whisper-*"):
            _remove(path)
    if cfg.tts.voices_dir and (own := Path(cfg.tts.voices_dir)).is_dir():
        _remove(own / "kokoro")
        for path in own.iterdir():
            if path.is_file() and VOICE_FILES.fullmatch(path.name):
                _remove(path)


def ollama_models(cfg: Config, backend=None) -> None:
    """The language model the settings name and LocalTC's default, taken out of Ollama. Never on another computer."""
    from localtc import components
    from localtc.app import ollama_backend
    from localtc.models import DEFAULT_LLM

    if urlsplit(cfg.llm.base_url).hostname not in LOCAL_HOSTS:
        print(f"The language model is on another computer ({cfg.llm.base_url}): left there")
        return
    backend = backend or ollama_backend(cfg.llm)
    status = backend.status()
    if not status.reachable and components.ollama_exe() is not None and components.start_ollama(wait_s=20):
        status = backend.status()
    if not status.reachable:
        return
    for model in dict.fromkeys((cfg.llm.model, DEFAULT_LLM)):
        if status.has(model) and backend.delete(model):
            print(f"Removed {model} from Ollama")


def sign_ins(store=None) -> None:
    """The account's sign-in and the services' keys, out of the system's credential store."""
    from localtc.account import TokenStore
    from localtc.llm.cloud import CUSTOM, PROVIDERS
    from localtc.ops import keys

    store = store or TokenStore()
    for name in ("token", "email", *(f"cloud:{p.id}" for p in PROVIDERS), f"cloud:{CUSTOM}",
                 *(f"data:{n}" for n in keys.NAMES)):
        store.delete(name)


def keep_recordings(root: Path, folder: Path) -> None:
    """The recordings out of LocalTC's own folder, which goes, to the data folder, which stays."""
    here, there = root / "recordings", folder / "recordings"
    if not here.is_dir():
        return
    there.mkdir(parents=True, exist_ok=True)
    for session in here.iterdir():
        if (there / session.name).exists():
            continue
        try:
            shutil.move(str(session), str(there / session.name))
        except OSError as exc:
            print(f"Couldn't keep the recording {session.name}: {exc}")
    print(f"The recordings are in {there}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="localtc.uninstall", description="What LocalTC leaves beside its own folder, removed.")
    parser.add_argument("--root", type=Path, required=True, help="LocalTC's own folder")
    parser.add_argument("--models", action="store_true", help="the downloaded models and voices, the ones in Ollama too")
    parser.add_argument("--data", action="store_true", help="the settings, the logbook, the recordings and the sign-ins")
    args = parser.parse_args(argv)
    folder = data_dir()
    try:
        cfg = load_config(args.root / "config" / "localtc.toml")
    except (ConfigError, OSError) as exc:
        print(f"The settings can't be read ({exc}): the usual folders")
        cfg = Config()

    def ollama() -> None:
        ollama_models(cfg)

    steps = [sim_packages]
    if args.models:
        steps += [ollama, lambda: models(cfg, folder)]
    if args.data:
        steps += [sign_ins]
        steps += [lambda: _remove(folder)] if args.models else [lambda: [
            _remove(p) for p in (folder.iterdir() if folder.is_dir() else ()) if p.name not in MODEL_DIRS]]
    else:
        steps += [lambda: keep_recordings(args.root, folder)]
    failed = 0
    for step in steps:  # each on its own: one that fails never keeps the rest on the PC
        try:
            step()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"Not finished: {type(exc).__name__}: {exc}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
