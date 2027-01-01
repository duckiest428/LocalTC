"""LocalTC's own folder on this computer: the settings, the logbook, the models, the voices, the airports and the logs.

``%LOCALAPPDATA%\\LocalTC`` on Windows, ``~/Library/Application Support/LocalTC`` on macOS, ``~/.cache/localtc``
(``$XDG_CACHE_HOME``) on Linux. Imports nothing of LocalTC's: the speech packages use it too.
"""

import os
import shutil
import sys
from pathlib import Path


def data_dir() -> Path:
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "LocalTC"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "LocalTC"
    return _cache_dir()


def mac_app(of: Path | None = None) -> Path | None:
    """The LocalTC.app this runs from (tools/build_mac_app.py), or None: a checkout, a release's folder, another system.
    Nothing in it may be written to: it's signed, and in Applications."""
    here = (of or Path(__file__)).resolve()
    return next((p for p in here.parents if p.suffix == ".app" and (p / "Contents" / "Info.plist").is_file()), None)


def _cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "localtc"


def bring_over() -> list[str]:
    """macOS: what an earlier LocalTC kept in ``~/.cache/localtc`` (a cache, which a cleaner may empty: the logbook was in
    it) moved to its folder now, once. What's already there stays as it is. The names moved."""
    if sys.platform != "darwin":
        return []
    new, moved = data_dir(), []
    for old in dict.fromkeys((_cache_dir(), Path.home() / ".cache" / "localtc")):
        if not old.is_dir():
            continue
        for item in sorted(old.iterdir()):
            if (new / item.name).exists():
                continue
            try:
                new.mkdir(parents=True, exist_ok=True)
                shutil.move(str(item), str(new / item.name))
                moved.append(item.name)
            except OSError as exc:  # left where it was: tried again at the next start
                print(f"Couldn't move {item} to {new}: {exc}", file=sys.stderr)
        try:
            old.rmdir()  # (only when empty)
        except OSError:
            pass
    return moved
