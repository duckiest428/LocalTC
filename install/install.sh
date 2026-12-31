#!/usr/bin/env bash
# LocalTC on Linux and on Macs with Apple Silicon (X-Plane 12). Run it from a release (unzip LocalTC-X.Y.Z.zip,
# then `bash install/install.sh`) or from a git checkout. Run it again after every `git pull`: it only adds
# what changed. A release installed this way updates itself from the app.
#
#   ./install/install.sh              everything: Python environment, LocalTC, the app's window, models, shortcut
#   ./install/install.sh --no-models  leave the speech and voice models for later (`./LocalTC` asks for them)
#   ./install/install.sh --cpu        Whisper on the processor even with an NVIDIA card
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
MODELS=1 CPU=0
for arg in "$@"; do
  case "$arg" in
    --no-models) MODELS=0 ;;
    --cpu) CPU=1 ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "Unknown option $arg (try --help)"; exit 1 ;;
  esac
done
OS="$(uname -s)"

# --- A Mac with Apple Silicon, on macOS 14 or later (what the speech packages are built for) ------------------------
if [ "$OS" = Darwin ]; then
  if [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" != 1 ]; then
    echo "LocalTC needs a Mac with Apple Silicon (M1 or later); this one has an Intel processor."
    exit 1
  fi
  if [ "$(uname -m)" != arm64 ]; then
    echo "This Terminal runs under Rosetta. In Finder, Get Info on it, untick \"Open using Rosetta\", and run this again."
    exit 1
  fi
  MACOS="$(sw_vers -productVersion)"
  if [ "${MACOS%%.*}" -lt 14 ]; then
    echo "LocalTC needs macOS 14 or later (this is macOS $MACOS)."
    exit 1
  fi
fi

# --- What the system needs to give: the packages' names on each family of distributions ---------------------------
distro() {
  local id=""
  [ -r /etc/os-release ] && id="$(. /etc/os-release; echo "${ID:-} ${ID_LIKE:-}")"
  case " $id " in
    *" arch "*|*" manjaro "*|*" endeavouros "*) echo arch ;;
    *" fedora "*|*" rhel "*|*" centos "*|*" nobara "*) echo fedora ;;
    *" suse "*|*" opensuse "*) echo suse ;;
    *" debian "*|*" ubuntu "*) echo debian ;;
    *) echo other ;;
  esac
}
packages_for() {  # $1: build | audio | window
  case "$(distro):$1" in
    debian:build) echo "build-essential python3-dev python3-venv" ;;
    debian:audio) echo "libportaudio2" ;;
    debian:window) echo "python3-gi gir1.2-webkit2-4.1" ;;
    fedora:build) echo "gcc python3-devel" ;;
    fedora:audio) echo "portaudio" ;;
    fedora:window) echo "python3-gobject webkit2gtk4.1" ;;
    arch:build) echo "base-devel" ;;
    arch:audio) echo "portaudio" ;;
    arch:window) echo "python-gobject webkit2gtk-4.1" ;;
    suse:build) echo "gcc python3-devel" ;;
    suse:audio) echo "portaudio" ;;
    suse:window) echo "python3-gobject typelib-1_0-WebKit2-4_1" ;;
    *:build) echo "a C compiler and Python's headers (python3-dev)" ;;
    *:audio) echo "PortAudio (libportaudio2)" ;;
    *:window) echo "PyGObject and WebKitGTK 4.1" ;;
  esac
}
install_command() {
  case "$(distro)" in
    debian) echo "sudo apt install $*" ;;
    fedora) echo "sudo dnf install $*" ;;
    arch) echo "sudo pacman -S --needed $*" ;;
    suse) echo "sudo zypper install $*" ;;
    *) echo "install: $*" ;;
  esac
}

# --- 1. Python 3.11 to 3.13 ---------------------------------------------------------------------------------------
# (On a Mac an arm64 one: Homebrew's for Intel, in /usr/local, would bring Intel packages.)
supported() { "$1" -c 'import platform, sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] <= (3, 13) and (sys.platform != "darwin" or platform.machine() == "arm64") else 1)' 2>/dev/null; }
# A Mac comes without a Python LocalTC can use: one of LocalTC's own, in runtime/ (an update leaves it alone), fetched
# by uv (python-build-standalone). uv itself goes there too when it isn't installed; nothing else on the Mac changes.
own_python() {
  local uv
  export UV_PYTHON_INSTALL_DIR="$ROOT/runtime/python"
  uv="$(command -v uv || true)"
  if [ -z "$uv" ]; then
    uv="$ROOT/runtime/uv/uv"
    [ -x "$uv" ] || curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$ROOT/runtime/uv" sh >&2 || return 1
  fi
  "$uv" python install --quiet --no-bin 3.12 >&2 || return 1
  "$uv" python find --managed-python --no-project 3.12
}
PY=""
if [ -x .venv/bin/python ]; then
  PY=".venv/bin/python"  # (set up before: kept, packages and all)
else
  if [ "$OS" = Linux ]; then
    # The system's own Python first: its GTK bindings (python3-gi) are built for it, and the app's window needs them.
    CANDIDATES="python3 python3.12 python3.13 python3.11"
  else
    CANDIDATES="python3.12 python3.13 python3.11 python3"
  fi
  for c in $CANDIDATES; do
    if command -v "$c" >/dev/null && supported "$(command -v "$c")"; then PY="$(command -v "$c")"; break; fi
  done
  if [ -z "$PY" ]; then
    if [ "$OS" = Darwin ]; then
      echo "Getting Python 3.12 for LocalTC (into runtime/, about 50 MB) ..."
      PY="$(own_python)" || PY=""
      if [ -z "$PY" ] || ! supported "$PY"; then
        echo "Python couldn't be fetched. Check the connection and run this again, or: brew install python@3.12"
        exit 1
      fi
    else
      echo "Python 3.11 to 3.13 is needed (your python3 is $(python3 --version 2>&1 || echo missing))."
      exit 1
    fi
  fi
fi
echo "Python: $("$PY" --version) ($PY)"

# --- 2. What Linux itself must have: checked first, all named at once ---------------------------------------------
if [ "$OS" = Linux ]; then
  missing=""
  # pynput (the push-to-talk key) builds evdev from source: a compiler and Python's headers.
  if ! command -v cc >/dev/null && ! command -v gcc >/dev/null; then missing="$missing $(packages_for build)"
  elif ! "$PY" -c 'import os, sysconfig; raise SystemExit(0 if os.path.exists(os.path.join(sysconfig.get_paths()["include"], "Python.h")) else 1)'; then
    missing="$missing $(packages_for build)"
  elif [ ! -x .venv/bin/python ] && ! "$PY" -c 'import ensurepip' 2>/dev/null; then
    missing="$missing $(packages_for build)"  # (Debian's python3-venv)
  fi
  # sounddevice (the microphone and the speaker) uses the system's PortAudio.
  if ! "$PY" -c 'import ctypes.util; raise SystemExit(0 if ctypes.util.find_library("portaudio") else 1)'; then
    missing="$missing $(packages_for audio)"
  fi
  if [ -n "$missing" ]; then
    echo ""
    echo "LocalTC needs a few things from your system first:"
    echo "  $(install_command $(echo "$missing" | tr ' ' '\n' | awk 'NF && !seen[$0]++' | tr '\n' ' '))"
    echo "Then run this again."
    exit 1
  fi
fi

# --- 3. The environment and LocalTC ---------------------------------------------------------------------------------
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade --quiet pip
EXTRAS=""
[ -d .git ] && EXTRAS="dev"  # (a checkout: the tests and the import rules)
if [ "$OS" = Linux ] && [ "$CPU" = 0 ] && command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1; then
  EXTRAS="${EXTRAS:+$EXTRAS,}cuda"  # Whisper on the NVIDIA card: CUDA 12's cuBLAS and cuDNN, from pip
  echo "NVIDIA card: $(nvidia-smi -L | head -1)"
fi
echo "Installing LocalTC and its packages (the first time takes a few minutes) ..."
if ! .venv/bin/python -m pip install --quiet -e ".${EXTRAS:+[$EXTRAS]}"; then
  echo ""
  echo "pip couldn't install everything (above)."
  if [ "$OS" = Linux ]; then
    echo "This is most often the compiler or Python's headers:"
    echo "  $(install_command $(packages_for build))"
  fi
  exit 1
fi

# --- 4. The app's window (Linux): the system's GTK and WebKitGTK, linked into the environment ---------------------
if [ "$OS" = Linux ]; then
  SITE="$(.venv/bin/python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
  if ! .venv/bin/python -c 'import gi' 2>/dev/null; then
    # PyGObject is the system's (it can't come from pip without GTK's headers). Only it and pycairo are linked in,
    # from the Python the environment was made with, not every system package.
    BASE="$(.venv/bin/python -c 'import sys; print(sys._base_executable)')"
    for module in gi cairo; do
      dir="$(cd / && "$BASE" -I -c "import importlib.util, os; s = importlib.util.find_spec('$module'); print(os.path.dirname(s.origin) if s and s.origin else '')" 2>/dev/null || true)"
      [ -n "$dir" ] && [ -d "$dir" ] && ln -sfn "$dir" "$SITE/$module"
    done
  fi
  if .venv/bin/python -c "import gi; gi.require_version('Gtk', '3.0'); gi.require_version('WebKit2', '4.1')" 2>/dev/null \
     || .venv/bin/python -c "import gi; gi.require_version('Gtk', '3.0'); gi.require_version('WebKit2', '4.0')" 2>/dev/null; then
    echo "The app's window: GTK and WebKitGTK"
  else
    echo "No app window without GTK's WebKit: LocalTC opens in your browser instead. For its own window:"
    echo "  $(install_command $(packages_for window)), then run this again."
  fi
fi

# --- 5. The launcher, and on Linux the shortcut in the app menu -----------------------------------------------------
chmod +x LocalTC install/install.sh 2>/dev/null || true  # (a release zip keeps no file modes)
if [ "$OS" = Linux ]; then
  APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  mkdir -p "$APPS"
  sed "s|__INSTALL_ROOT__|$ROOT|g" install/localtc.desktop > "$APPS/localtc.desktop"
  command -v update-desktop-database >/dev/null && update-desktop-database -q "$APPS" 2>/dev/null || true
  echo "Shortcut: LocalTC in your app menu"
fi

# --- 6. The speech and voice models (and the language model, with Ollama) -------------------------------------------
if [ "$MODELS" = 1 ]; then
  SETUP_ARGS=()
  if ! command -v ollama >/dev/null; then
    SETUP_ARGS+=(--no-llm)
    echo "Ollama isn't installed (https://ollama.com/download): no language model on this computer for now."
    echo "LocalTC understands you with its grammar, or with a cloud model set in the app."
  fi
  .venv/bin/localtc setup "${SETUP_ARGS[@]+"${SETUP_ARGS[@]}"}" || echo "(The models can be downloaded later: .venv/bin/localtc setup)"
fi

echo ""
echo "LocalTC is installed."
echo "  Start it:  ./LocalTC$([ "$OS" = Linux ] && echo ", or LocalTC in your app menu")"
echo "  Browser:   ./LocalTC --browser"
if [ "$OS" = Linux ]; then
  [ "${XDG_SESSION_TYPE:-}" = wayland ] && echo "  Wayland:   the push-to-talk key is heard while an X11 window has focus (X-Plane is one); otherwise use the app's mic button."
  echo "  Logs:      ~/.cache/localtc/logs/localtc.log"
fi
if [ "$OS" = Darwin ]; then
  echo "  The first flight: macOS asks to let the Terminal use the microphone; allow it."
  echo "  Logs:      ~/Library/Application Support/LocalTC/logs/localtc.log"
fi
if [ -d .git ]; then echo "  After a git pull, run ./install/install.sh again."; fi
