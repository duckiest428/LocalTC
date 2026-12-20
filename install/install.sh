#!/usr/bin/env bash
# LocalTC for development and daily use on Linux (the sim itself runs here: X-Plane 12).
#   ./install/install.sh            Python environment, all packages, X-Plane bridge, desktop shortcut
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# --- 0. Prerequisites ---------------------------------------------------------------------------------
if ! command -v python3 >/dev/null; then
  echo "Python 3 is needed. Install it (e.g. sudo dnf install python3) then run this again."
  exit 1
fi
PY_VER=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
echo "Using Python $PY_VER"

# --- 1. Virtual environment ---------------------------------------------------------------------------
PY="python3"
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade --quiet pip

# --- 2. LocalTC + all runtime dependencies ------------------------------------------------------------
#   msgspec, faster-whisper, numpy, sounddevice, pynput (X11 on Linux), piper-tts, keyring, zeroconf
#   dev: pytest, import-linter
#   pywebview for the native window (GTK/WebKitGTK on Linux)
.venv/bin/python -m pip install --quiet -e ".[dev]"
.venv/bin/python -m pip install --quiet "pywebview>=5.3"

# PyGObject (gi) is a system package on many distros; make it importable from the venv
# so pywebview can use GTK/WebKitGTK for the native window on Linux.
if ! .venv/bin/python -c "import gi" 2>/dev/null; then
  VENV_SITE=$(.venv/bin/python -c "import site; print(site.getsitepackages()[0])")
  GI_DIR=$(find /usr/lib -maxdepth 4 -type d -name gi 2>/dev/null | head -1)
  if [ -n "$GI_DIR" ]; then
    GI_PARENT="$(dirname "$GI_DIR")"
    echo "$GI_PARENT" > "$VENV_SITE/system_site.pth"
    echo "Added system PyGObject ($GI_PARENT) to venv"
  fi
fi

# --- 3. Desktop shortcut ------------------------------------------------------------------------------
DESKTOP_SRC="$ROOT"/src/localtc/ui/static/localtc.desktop
if [ -f "$DESKTOP_SRC" ]; then
  DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  mkdir -p "$DESKTOP_DIR"
  sed "s|__INSTALL_ROOT__|$ROOT|g" "$DESKTOP_SRC" > "$DESKTOP_DIR/localtc.desktop"
  chmod +x "$DESKTOP_DIR/localtc.desktop"
  echo "Desktop shortcut installed to $DESKTOP_DIR/localtc.desktop"
fi

# --- 4. Ollama (optional, for the language model) -----------------------------------------------------
if command -v ollama >/dev/null 2>&1; then
  echo "Ollama already installed"
else
  echo "Ollama not found. Install it from https://ollama.com/download for the language model,"
  echo "or LocalTC will run with grammar-only handling (still fully functional)."
fi

# --- 5. Done ------------------------------------------------------------------------------------------
echo ""
echo "LocalTC is installed."
echo "  Start it:         the LocalTC shortcut in your app menu, or run:"
echo "                      PYTHONPATH=src .venv/bin/localtc app"
echo "  Browser mode:     PYTHONPATH=src .venv/bin/localtc app --browser"
echo "  X-Plane:          start X-Plane 12 (12.1.4 or later), then LocalTC connects automatically"
echo "  Models:           .venv/bin/localtc setup   (downloads Whisper, Piper voices, Ollama model)"
echo ""
echo "Logs: ~/.cache/localtc/logs/localtc.log"
