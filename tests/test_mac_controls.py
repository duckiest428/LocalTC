"""A Mac's yokes and sticks (stt/machid.py), IOKit stood in for, and what macOS has to allow (stt/permissions.py)."""

import sys

import pytest

from localtc.stt import joystick, machid, permissions
from localtc.stt.machid import Found, HidReader


class FakeIo:
    """The controllers plugged in; each connection's changes are what the test puts in ``waiting``."""

    def __init__(self, *plugged: Found) -> None:
        self.plugged, self.connections, self.listed = list(plugged), {}, 0

    def controllers(self):
        self.listed += 1
        return list(self.plugged)

    def forget_listing(self):
        pass

    def open(self, found):
        io = self

        class Connection:
            held, count, waiting = 0, 32, []

            def changes(self):
                while self.waiting:
                    yield self.waiting.pop(0)

            def alive(self):
                return found in io.plugged

            def close(self):
                pass

        self.connections[found.entry] = c = Connection()
        c.waiting = []
        return c


THROTTLE = Found(1, 0x044F, 0x040A, "T1", 0x100, "TCA Quadrant")
STICK = Found(2, 0x4098, 0xBC28, "S1", 0x200, "Ursa Minor")


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(machid, "LOOK_EVERY_S", 0.0)
    monkeypatch.setattr(machid, "ALIVE_EVERY_S", 0.0)


def test_controllers_are_numbered_the_same_whatever_order_macos_lists_them_in():
    for plugged in ((THROTTLE, STICK), (STICK, THROTTLE)):
        reader = HidReader(FakeIo(*plugged))
        assert [reader.device(i) for i in range(3)] == [("TCA Quadrant", 32), ("Ursa Minor", 32), None]


def test_a_button_far_up_is_held_and_let_go():
    io = FakeIo(STICK)
    reader = HidReader(io)
    assert reader.buttons(0) == 0
    io.connections[2].waiting += [(127, True), (3, True)]
    assert reader.buttons(0) == 1 << 127 | 1 << 3
    io.connections[2].waiting += [(127, False)]
    assert reader.buttons(0) == 1 << 3


def test_a_controller_unplugged_keeps_its_number():
    """The throttle unplugged: the stick stays controller 1, and the throttle is 0 again when it's back, in another port
    too."""
    io = FakeIo(THROTTLE, STICK)
    reader = HidReader(io)
    io_held = io.connections
    assert reader.buttons(0) == 0
    io_held[1].waiting += [(5, True)]
    assert reader.buttons(0) == 1 << 5
    io.plugged.remove(THROTTLE)
    assert reader.buttons(0) is None and reader.buttons(1) == 0
    io.plugged.append(Found(9, 0x044F, 0x040A, "T1", 0x300, "TCA Quadrant"))
    assert reader.buttons(0) == 0 and reader.device(0) == ("TCA Quadrant", 32)
    io.connections[9].waiting += [(1, True)]
    assert reader.buttons(0) == 2 and reader.buttons(1) == 0


def test_the_controllers_are_not_listed_at_every_read(monkeypatch):
    monkeypatch.setattr(machid, "LOOK_EVERY_S", 60.0)
    io = FakeIo()
    reader = HidReader(io)
    assert [reader.buttons(i) for i in range(16)] == [None] * 16 and io.listed == 1


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS' IOKit")
def test_iokit_answers_on_a_real_mac():
    """Whatever is plugged in here (nothing, on a CI machine): listed, read and closed."""
    found = joystick.devices()
    reader = joystick._reader()
    try:
        assert all(reader.buttons(d.index) is not None for d in found)
        assert reader.buttons(len(found)) is None
    finally:
        reader.close()


def test_what_macos_does_not_allow_is_said(monkeypatch):
    monkeypatch.setenv("TERM_PROGRAM", "Apple_Terminal")
    monkeypatch.setattr(permissions, "ask_keys", lambda: "denied")
    monkeypatch.setattr(permissions, "microphone", lambda: "denied")
    keys, mic = permissions.problems(key=True)
    assert "allow Terminal" in keys and "Input Monitoring" in keys and "Microphone" in mic
    assert permissions.problems(key=False, mic=False) == []
    monkeypatch.setattr(permissions, "ask_keys", lambda: "granted")
    monkeypatch.setattr(permissions, "microphone", lambda: "unknown")  # macOS asks as the microphone opens
    assert permissions.problems(key=True) == []


def test_nothing_to_allow_elsewhere(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert permissions.status() == {} and permissions.problems(key=True) == [] and not permissions.open_settings("keys")
