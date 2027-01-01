"""A keyboard key as the push-to-talk switch, working while another window (the sim) has focus.

Uses pynput's global keyboard hook. Windows needs nothing; macOS asks to allow Input Monitoring for the terminal the
first time (``stt/permissions.py``), and has its own ways to lose a key (``_MacWatch``). Joystick buttons are read from the system instead (``stt/joystick.py``), and
``ptt = "enter"`` uses the terminal with no permissions at all.
"""

import logging
import sys
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)


# Other names for the keys pynput knows: the app's own ("shift_l" for Left Shift, which pynput calls "shift").
ALIASES = {"shift_l": "shift", "cmd_l": "cmd", "win": "cmd", "escape": "esc", "return": "enter", "del": "delete",
           "ins": "insert", "pgup": "page_up", "pgdn": "page_down", "print": "print_screen", "prtsc": "print_screen"}
# The numeric keypad's keys by Windows' virtual-key codes: "num_5", "num_add" (with Num Lock on or off, the same key).
NUMPAD = {**{f"num_{d}": 0x60 + d for d in range(10)}, "num_multiply": 0x6A, "num_add": 0x6B,
          "num_subtract": 0x6D, "num_decimal": 0x6E, "num_divide": 0x6F}
# The same on a Mac, by its key codes (Windows' 0x65, the keypad's 5, is F9 there).
MAC_NUMPAD = {"num_0": 0x52, "num_1": 0x53, "num_2": 0x54, "num_3": 0x55, "num_4": 0x56, "num_5": 0x57, "num_6": 0x58,
              "num_7": 0x59, "num_8": 0x5B, "num_9": 0x5C, "num_multiply": 0x43, "num_add": 0x45, "num_subtract": 0x4E,
              "num_decimal": 0x41, "num_divide": 0x4B}
# A PC keyboard's keys that macOS knows by another name: Print Screen, Scroll Lock and Pause are F13 to F15 on it.
MAC_KEYS = {"num_lock": 0x47, "print_screen": 0x69, "scroll_lock": 0x6B, "pause": 0x71, "insert": 0x72, "menu": 0x6E}
MAC_KEYPAD = frozenset(MAC_NUMPAD.values()) | {0x47, 0x4C, 0x51}  # (and Clear, Enter, =)


def _vk_of_char(char: str) -> int | None:
    """The key code of the key that types ``char`` in this keyboard layout (Windows: "1" on QWERTY and the "&" key on
    AZERTY are both VK 0x31); None on Linux or where no key types it."""
    if sys.platform == "darwin":
        return _mac_vk_of_char(char)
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


def _mac_vk_of_char(char: str) -> int | None:
    """Asked of Core Graphics, not of the layout itself as pynput does (``keycode_context``): macOS ends the app when
    that is read anywhere but on the main thread, which is the window's."""
    try:
        import Quartz

        def types(vk: int) -> str:
            event = Quartz.CGEventCreateKeyboardEvent(None, vk, True)
            Quartz.CGEventSetFlags(event, 0)  # (whatever is held at this moment)
            return Quartz.CGEventKeyboardGetUnicodeString(event, 8, None, None)[1]

        return next((vk for vk in range(128) if vk not in MAC_KEYPAD and types(vk) == char), None)
    except Exception:  # noqa: BLE001 - no layout to ask: matched by the character alone
        return None


def parse_key(name: str):
    """ "ctrl_r", "f13", "scroll_lock", "num_5", "vk_186", or a single character: a letter, a digit or a sign ("t", "1",
    ";"). A character is matched by its key (its virtual-key code) as well as by what it types, so it works with
    Shift or Ctrl held and in any keyboard layout."""
    from pynput import keyboard

    name = ALIASES.get(name.strip().lower(), name.strip().lower())
    if len(name) == 1:
        vk = _vk_of_char(name)
        return keyboard.KeyCode(vk=vk, char=name) if vk is not None else keyboard.KeyCode.from_char(name)
    numpad = MAC_NUMPAD if sys.platform == "darwin" else NUMPAD
    if name in numpad:
        return keyboard.KeyCode.from_vk(numpad[name])
    if sys.platform == "darwin" and name in MAC_KEYS:
        return keyboard.KeyCode.from_vk(MAC_KEYS[name])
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

    _letting_go = threading.Lock()  # (macOS: the listener and the watch may both see the key let go)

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
        self._watch: _MacWatch | None = None

    def start(self) -> None:
        if sys.platform == "darwin":
            self._watch = _MacWatch(self)
            self._watch.start()
            log.info("%s: hold %s", self.what, self.key_name, extra={"console": True})
            return
        from pynput import keyboard

        self._listener = keyboard.Listener(on_press=self._press, on_release=self._release)
        self._listener.daemon = True
        self._listener.start()
        log.info("%s: hold %s", self.what, self.key_name, extra={"console": True})

    def stop(self) -> None:
        if self._watch is not None:
            self._watch.stop()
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
        if self._matches(key):
            self.let_go()

    def let_go(self) -> None:
        with self._letting_go:
            held, self._held = self._held, False
        if held:
            if self._combo is not None and self._on_cancel is not None:
                log.info("%s: %s pressed with %s, a shortcut: nothing sent", self.what, self.key_name,
                         getattr(self._combo, "name", None) or getattr(self._combo, "char", None) or self._combo)
                self._on_cancel()
            else:
                self._on_up()


def _not_accessibility(record: logging.LogRecord) -> bool:
    """pynput's "This process is not trusted!" left out of the log: it asks about Accessibility, and hearing a key needs
    Input Monitoring only, so it said so at every flight's start with the key working."""
    return "not trusted" not in record.getMessage()


class _MacWatch:
    """The key's listener on macOS, and a look at it every second. macOS switches a listener off when the Mac is too busy
    to answer it in time (a sim loading), and says so with an event pynput stops at: the key was dead from then on. It
    hides keys while a password is typed, and Right Cmd let go with Left Cmd held looks held: a key held is asked about.
    Without the permission there's no listener at all: tried again until there is."""

    LOOK_S = 1.0
    OFF = (0xFFFFFFFE, 0xFFFFFFFF)  # kCGEventTapDisabledByTimeout, ...ByUserInput

    def __init__(self, ptt: KeyboardPtt) -> None:
        self.ptt = ptt
        self._listener = None
        self._refused = False  # said that macOS gave no listener (it's tried again every second)
        self._stop = threading.Event()

    def start(self) -> None:
        self._listen()
        threading.Thread(target=self._run, name="localtc-key-watch", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        if self._listener is not None:
            self._listener.stop()

    def _listen(self) -> None:
        import Quartz
        from pynput import keyboard

        watch = self

        class Listener(keyboard.Listener):
            tap = None

            def _run(self):
                # pynput's own reads the keyboard's layout first, on this thread: macOS ended LocalTC there, at a
                # flight's start. What it reads is used for nothing here (a key is known by its code).
                super(keyboard.Listener, self)._run()

            def _create_event_tap(self):
                self.tap = super()._create_event_tap()
                if self.tap is None and not watch._refused:
                    log.warning("%s: macOS doesn't let LocalTC hear the key (System Settings > Privacy & Security > "
                                "Input Monitoring)", watch.ptt.what)
                watch._refused = self.tap is None
                return self.tap

            def _handler(self, proxy, event_type, event, refcon):
                if event_type & 0xFFFFFFFF in watch.OFF:
                    Quartz.CGEventTapEnable(self.tap, True)
                    return event
                return super()._handler(proxy, event_type, event, refcon)

        self._listener = Listener(on_press=self.ptt._press, on_release=self.ptt._release)
        self._listener.daemon = True
        self._listener._log.addFilter(_not_accessibility)
        self._listener.start()

    def _run(self) -> None:
        while not self._stop.wait(self.LOOK_S):
            try:
                self.look()
            except Exception:  # noqa: BLE001  the switch must keep working
                log.exception("%s: the key's watch failed", self.ptt.what)

    def look(self) -> None:
        import Quartz

        if self.ptt._held and not self._down():
            self.ptt.let_go()
        listener = self._listener
        if not listener.is_alive():
            from localtc.stt import permissions

            if permissions.keys() != "denied":
                self._listen()
        elif listener.tap is not None and not Quartz.CGEventTapIsEnabled(listener.tap):
            log.info("%s: macOS had switched the key's listener off, on again", self.ptt.what)
            Quartz.CGEventTapEnable(listener.tap, True)

    def _down(self) -> bool:
        """Whether the key is held, asked of the keyboard itself (True when it can't be told)."""
        import Quartz

        vk = getattr(getattr(self.ptt.key, "value", self.ptt.key), "vk", None)
        return vk is None or bool(Quartz.CGEventSourceKeyState(Quartz.kCGEventSourceStateHIDSystemState, vk))
