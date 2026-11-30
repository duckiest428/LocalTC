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
    assert ptt("num_1")._matches(KeyCode(vk=0x61, char="1"))
    assert ptt("num_1")._matches(KeyCode(vk=0x61, char=None))  # Num Lock off
    assert not ptt("num_1")._matches(KeyCode(vk=0x31, char="1"))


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
