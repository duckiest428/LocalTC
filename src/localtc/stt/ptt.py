"""A keyboard key as the push-to-talk switch, working while another window (the sim) has focus.

Uses pynput's global keyboard hook. Windows needs nothing; macOS asks to allow Input Monitoring
for the terminal the first time. Joystick buttons are read from the system instead (``stt/joystick.py``), and
``ptt = "enter"`` uses the terminal with no permissions at all.
"""

import logging
from collections.abc import Callable

log = logging.getLogger(__name__)


# Other names for the keys pynput knows: the app's own ("shift_l" for Left Shift, which pynput calls "shift").
ALIASES = {"shift_l": "shift", "cmd_l": "cmd", "win": "cmd", "escape": "esc", "return": "enter", "del": "delete",
           "ins": "insert", "pgup": "page_up", "pgdn": "page_down", "print": "print_screen", "prtsc": "print_screen"}
# The numeric keypad's keys by Windows' virtual-key codes: "num_5", "num_add" (with Num Lock on or off, the same key).
NUMPAD = {**{f"num_{d}": 0x60 + d for d in range(10)}, "num_multiply": 0x6A, "num_add": 0x6B,
          "num_subtract": 0x6D, "num_decimal": 0x6E, "num_divide": 0x6F}


def _vk_of_char(char: str) -> int | None:
    """The Windows virtual-key code of the key that types ``char`` in this keyboard layout ("1" on QWERTY and the
    "&" key on AZERTY are both VK 0x31); None elsewhere or where no key types it."""
    import sys

    if sys.platform != "win32":
        return None
    try:
        import ctypes

        scan_of = ctypes.windll.user32.VkKeyScanW
        scan_of.argtypes, scan_of.restype = [ctypes.c_wchar], ctypes.c_short
        scan = scan_of(char)
    except Exception:  # noqa: BLE001 - no layout to ask: matched by the character alone
        return None
    return None if scan == -1 or scan & 0xFF == 0xFF else scan & 0xFF


def parse_key(name: str):
    """ "ctrl_r", "f13", "scroll_lock", "num_5", "vk_186", or a single character: a letter, a digit or a sign ("t", "1",
    ";"). A character is matched by its key (its virtual-key code) as well as by what it types, so it works with
    Shift or Ctrl held and in any keyboard layout."""
    from pynput import keyboard

    name = ALIASES.get(name.strip().lower(), name.strip().lower())
    if len(name) == 1:
        vk = _vk_of_char(name)
        return keyboard.KeyCode(vk=vk, char=name) if vk is not None else keyboard.KeyCode.from_char(name)
    if name in NUMPAD:
        return keyboard.KeyCode.from_vk(NUMPAD[name])
    if name.startswith("vk_") and name[3:].isdigit() and 0 < int(name[3:]) < 255:
        return keyboard.KeyCode.from_vk(int(name[3:]))
    try:
        return keyboard.Key[name]
    except KeyError:
        raise ValueError(f"unknown push-to-talk key {name!r}; use e.g. ctrl_r, alt_r, f13, scroll_lock, num_0, or a "
                         "letter, digit or sign") from None


MODIFIERS = ("alt", "ctrl", "shift", "cmd")


def _same_vk(a, b) -> bool:
    """The same physical key under two names: pressed, Right Alt comes as ``alt_gr`` on Windows, and ``alt_r`` (what the setting
    says) never compared equal to it, so the key did nothing at all."""
    a_vk, b_vk = (getattr(getattr(k, "value", k), "vk", None) for k in (a, b))
    return a_vk is not None and a_vk == b_vk


def _is_modifier(key) -> bool:
    """Shift, Ctrl, Alt (AltGr too) or the Windows key, left or right."""
    return str(getattr(key, "name", "") or "").startswith(MODIFIERS)


class KeyboardPtt:
    """A key held to talk. A modifier key (Alt, Ctrl ...) pressed together with another key is a shortcut, not talking:
    ``on_cancel`` then, instead of ``on_up`` (Alt+Tab with Left Alt as the intercom key made Whisper hear words in the
    noise)."""

    def __init__(self, key: str, on_down: Callable[[], None], on_up: Callable[[], None], *,
                 what: str = "Push-to-talk", on_cancel: Callable[[], None] | None = None) -> None:
        self.key = parse_key(key)
        self.key_name = key
        self.what = what
        self._on_cancel = on_cancel
        self._modifier = ALIASES.get(key.strip().lower(), key.strip().lower()).startswith(MODIFIERS)
        self._combo = None  # the other key pressed while this one was held (a shortcut), if any
        self._on_down, self._on_up = on_down, on_up
        self._held = False
        self._listener = None

    def start(self) -> None:
        from pynput import keyboard

        self._listener = keyboard.Listener(on_press=self._press, on_release=self._release)
        self._listener.daemon = True
        self._listener.start()
        log.info("%s: hold %s", self.what, self.key_name, extra={"console": True})

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()

    def _matches(self, key) -> bool:
        """The key held: by its key code where both have one (the top row's "1" isn't the keypad's, and a letter
        is the same key with Shift or Ctrl held), else by its name or the character it types."""
        held, own = (getattr(getattr(k, "value", k), "vk", None) for k in (key, self.key))
        if held is not None and own is not None:
            return held == own
        return key == self.key or bool(getattr(key, "char", None) and getattr(self.key, "char", None)
                                       and key.char.lower() == self.key.char)

    def _press(self, key, injected: bool = False) -> None:
        if self._matches(key):
            if not self._held:  # ignore auto-repeat while held
                self._held, self._combo = True, None
                self._on_down()
        elif self._held and self._modifier and not injected and not _is_modifier(key):
            # Only a real key makes it a shortcut (Alt+Tab). Another modifier doesn't: Right Alt on a keyboard with
            # AltGr (German, French, Polish ...) comes with a Left Ctrl of Windows' own, again at every auto-repeat while
            # it's held, and every press of the intercom key was thrown away as a shortcut, the copilot hearing nothing.
            # Nor does a key a program sent (a sim's own, a head tracker's).
            self._combo = key

    def _release(self, key, injected: bool = False) -> None:
        if self._matches(key) and self._held:
            self._held = False
            if self._combo is not None and self._on_cancel is not None:
                log.info("%s: %s pressed with %s, a shortcut: nothing sent", self.what, self.key_name,
                         getattr(self._combo, "name", None) or getattr(self._combo, "char", None) or self._combo)
                self._on_cancel()
            else:
                self._on_up()
