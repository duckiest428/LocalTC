"""Any key can be the push-to-talk, intercom or cabin key (stt/ptt.py): letters, digits, signs, the keypad, the arrows,
Enter, Left Shift; matched by the key itself, whatever the keyboard layout or the Shift and Ctrl held with it."""

import sys

import pytest

pynput = pytest.importorskip("pynput.keyboard")
from pynput.keyboard import Key, KeyCode  # noqa: E402

from localtc.stt.ptt import KeyboardPtt, parse_key  # noqa: E402


def ptt(name: str) -> KeyboardPtt:
    return KeyboardPtt(name, lambda: None, lambda: None)


@pytest.mark.parametrize("name", ["t", "1", ";", "-", "/", "num_5", "num_add", "shift_l", "up", "enter", "backspace",
                                  "num_lock", "print_screen", "menu", "cmd", "vk_186", "f13", "ctrl_r"])
def test_every_key_the_app_can_bind_is_known(name):
    parse_key(name)


def test_a_name_nobody_knows_is_refused():
    with pytest.raises(ValueError):
        parse_key("hyperdrive")


def test_the_keypad_is_its_own_key():
    keypad, top_row = (0x53, 0x12) if sys.platform == "darwin" else (0x61, 0x31)
    assert ptt("num_1")._matches(KeyCode(vk=keypad, char="1"))
    assert ptt("num_1")._matches(KeyCode(vk=keypad, char=None))  # Num Lock off
    assert not ptt("num_1")._matches(KeyCode(vk=top_row, char="1"))


def test_left_shift_and_the_right_alt():
    assert ptt("shift_l")._matches(Key.shift) and not ptt("shift_l")._matches(Key.shift_r)
    assert ptt("alt_r")._matches(Key.alt_gr)


@pytest.mark.skipif(sys.platform != "win32", reason="the key under a character is Windows' (VkKeyScan)")
def test_a_digit_or_sign_is_its_key_with_shift_or_ctrl_held():
    one = ptt("1")
    assert one._matches(KeyCode(vk=0x31, char="1"))
    assert one._matches(KeyCode(vk=0x31, char="!"))  # Shift held
    assert one._matches(KeyCode(vk=0x31, char=None))  # Ctrl held
    assert not one._matches(KeyCode(vk=0x61, char="1"))  # the keypad's 1
    assert ptt("t")._matches(KeyCode(vk=0x54, char="\x14"))  # Ctrl+T
    assert ptt(";")._matches(KeyCode(vk=parse_key(";").vk, char=":"))


def test_right_alt_on_an_altgr_keyboard_isnt_a_shortcut():
    """Right Alt with AltGr (German, French, Polish ... layouts) comes with a Left Ctrl of Windows' own at the press and
    every auto-repeat: the intercom key's every press was thrown away as a shortcut, and the copilot heard nothing."""
    calls = []
    key = KeyboardPtt("alt_r", lambda: calls.append("down"), lambda: calls.append("up"),
                      on_cancel=lambda: calls.append("cancel"))
    for _ in range(3):  # held: auto-repeat
        key._press(Key.ctrl_l), key._press(Key.alt_gr)
    key._release(Key.alt_gr), key._release(Key.ctrl_l)
    assert calls == ["down", "up"]
    key._press(Key.alt_gr), key._press(Key.tab), key._release(Key.tab), key._release(Key.alt_gr)  # Alt+Tab
    assert calls[-2:] == ["down", "cancel"]
    key._press(Key.alt_gr), key._press(Key.tab, True), key._release(Key.alt_gr)  # a key a program sent
    assert calls[-2:] == ["down", "up"]


mac = pytest.mark.skipif(sys.platform != "darwin", reason="macOS' key codes and listener")


@mac
def test_a_macs_keypad_and_a_pc_keyboards_keys_there():
    """The keypad's 5 by Windows' code was F9 on a Mac."""
    assert parse_key("num_5").vk == 0x57 != Key.f9.value.vk
    assert ptt("print_screen")._matches(Key.f13) and ptt("scroll_lock")._matches(Key.f14)
    assert ptt("cmd_r")._matches(Key.cmd_r) and not ptt("cmd_r")._matches(Key.cmd)


@mac
def test_a_letter_or_digit_is_its_key_on_a_mac_too():
    one = ptt("1")
    assert one.key.vk is not None and one._matches(KeyCode(vk=one.key.vk, char="!"))
    assert not one._matches(KeyCode(vk=0x53, char="1"))  # the keypad's


@mac
def test_the_watch_lets_go_of_a_key_and_wakes_its_listener(monkeypatch):
    """macOS switched the listener off (a busy Mac), or hid the key's release: the pilot isn't left transmitting."""
    import Quartz

    from localtc.stt import permissions
    from localtc.stt.ptt import _MacWatch

    calls, enabled, started = [], [], []
    key = KeyboardPtt("cmd_r", lambda: calls.append("down"), lambda: calls.append("up"))
    watch = _MacWatch(key)
    watch._listener = type("L", (), {"tap": object(), "is_alive": lambda self: True})()
    monkeypatch.setattr(Quartz, "CGEventTapIsEnabled", lambda tap: bool(enabled))
    monkeypatch.setattr(Quartz, "CGEventTapEnable", lambda tap, on: enabled.append(on))
    monkeypatch.setattr(watch, "_down", lambda: False)
    key._press(Key.cmd_r)
    watch.look()
    assert calls == ["down", "up"] and enabled == [True]
    key._release(Key.cmd_r)  # the release after all
    assert calls == ["down", "up"]
    watch._listener.__class__.is_alive = lambda self: False  # no permission: no listener, until there is
    monkeypatch.setattr(watch, "_listen", lambda: started.append(1))
    monkeypatch.setattr(permissions, "keys", lambda: "denied")
    watch.look()
    monkeypatch.setattr(permissions, "keys", lambda: "granted")
    watch.look()
    assert started == [1]


def test_a_mac_talks_on_right_cmd_unless_a_key_is_chosen(tmp_path, monkeypatch):
    """A MacBook has no Right Ctrl. Chosen in the settings (another keyboard), it stays."""
    from localtc.config import load_config, save_settings

    path = tmp_path / "settings.toml"
    monkeypatch.setattr(sys, "platform", "linux")
    assert load_config(settings=None).voice.ptt_key == "ctrl_r"
    monkeypatch.setattr(sys, "platform", "darwin")
    cfg = load_config(settings=None)
    assert cfg.voice.ptt_key == "cmd_r"
    cfg.voice.ptt_key = "ctrl_r"
    save_settings(cfg, path=path)
    assert load_config(settings=path).voice.ptt_key == "ctrl_r"
