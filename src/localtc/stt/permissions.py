"""What macOS lets LocalTC do: hear keys while another window has focus (Input Monitoring), and use the microphone.

macOS gives both to LocalTC.app, or to the app LocalTC was started from (the Terminal), and says nothing when it
doesn't: the push-to-talk key did nothing, the microphone sent silence. Each is "granted", "denied" or "unknown" (not asked yet); ""
where there's nothing to allow (Windows, Linux).
"""

import ctypes
import logging
import os
import subprocess
import sys
import threading

from localtc.folders import mac_app

log = logging.getLogger(__name__)

LISTEN = 1  # kIOHIDRequestTypeListenEvent
HOSTS = {"Apple_Terminal": "Terminal", "iTerm.app": "iTerm", "vscode": "Visual Studio Code", "WarpTerminal": "Warp",
         "ghostty": "Ghostty"}
PANES = {"keys": "Privacy_ListenEvent", "microphone": "Privacy_Microphone"}


def _iokit() -> ctypes.CDLL:
    lib = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
    lib.IOHIDCheckAccess.restype, lib.IOHIDCheckAccess.argtypes = ctypes.c_uint32, [ctypes.c_uint32]
    lib.IOHIDRequestAccess.restype, lib.IOHIDRequestAccess.argtypes = ctypes.c_bool, [ctypes.c_uint32]
    return lib


def keys() -> str:
    if sys.platform != "darwin":
        return ""
    try:
        return {0: "granted", 1: "denied"}.get(_iokit().IOHIDCheckAccess(LISTEN), "unknown")
    except (OSError, AttributeError):
        return ""


def ask_keys() -> str:
    """Have macOS ask the pilot, if it hasn't yet (it asks once; after that it's in System Settings)."""
    if keys() == "unknown":
        _iokit().IOHIDRequestAccess(LISTEN)
    return keys()


def _capture_device():
    import objc

    found: dict = {}
    objc.loadBundle("AVFoundation", found, bundle_path="/System/Library/Frameworks/AVFoundation.framework")
    return found["AVCaptureDevice"]


def microphone() -> str:
    if sys.platform != "darwin":
        return ""
    try:
        status = _capture_device().authorizationStatusForMediaType_("soun")
        return {0: "unknown", 3: "granted"}.get(int(status), "denied")
    except Exception as exc:  # noqa: BLE001 - only to say it better: the microphone is tried all the same
        log.debug("Microphone access can't be told: %s", exc)
        return ""


def ask_microphone(wait_s: float = 60.0) -> str:
    """Have macOS ask for the microphone before it's opened (opened first, it sends silence until the pilot answers, and
    the first calls were lost). LocalTC.app only: an app that doesn't say what it wants the microphone for is ended by
    macOS for asking, and the Terminals needn't say."""
    if mac_app() is None or microphone() != "unknown":
        return microphone()
    try:
        import objc

        objc.registerMetaDataForSelector(
            b"AVCaptureDevice", b"requestAccessForMediaType:completionHandler:",
            {"arguments": {3: {"callable": {"retval": {"type": b"v"},
                                            "arguments": {0: {"type": b"^v"}, 1: {"type": b"Z"}}}}}})
        answered = threading.Event()
        _capture_device().requestAccessForMediaType_completionHandler_("soun", lambda granted: answered.set())
        answered.wait(wait_s)
    except Exception as exc:  # noqa: BLE001 - macOS asks by itself when it's opened
        log.info("Couldn't ask for the microphone: %s", exc)
    return microphone()


def host() -> str:
    """The app macOS asks about: LocalTC.app, or the one LocalTC was started from."""
    if mac_app() is not None:
        return "LocalTC"
    return HOSTS.get(os.environ.get("TERM_PROGRAM", ""), "Terminal")


def status() -> dict:
    return {"keys": keys(), "microphone": microphone(), "app": host()} if sys.platform == "darwin" else {}


def open_settings(which: str) -> bool:
    if sys.platform != "darwin" or which not in PANES:
        return False
    subprocess.Popen(["open", f"x-apple.systempreferences:com.apple.preference.security?{PANES[which]}"])
    return True


def problems(*, key: bool, mic: bool = True) -> list[str]:
    """What to tell the pilot as a flight starts: each thing LocalTC needs and macOS doesn't allow."""
    said = []
    if key and ask_keys() not in ("granted", ""):
        said.append(f"macOS doesn't let LocalTC hear your push-to-talk key: allow {host()} in System Settings > Privacy & "
                    "Security > Input Monitoring, then start LocalTC again. The app's own Talk button works meanwhile.")
    if mic and microphone() == "denied":
        said.append(f"macOS doesn't let LocalTC use the microphone: allow {host()} in System Settings > Privacy & Security "
                    "> Microphone, then start LocalTC again.")
    return said
