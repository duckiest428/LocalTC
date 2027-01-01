"""PortAudio shared by the voices' output and the microphone: restarted only with nothing playing.

Reading the device list again (a microphone Windows reconnected under a new number, a new default input) means
restarting PortAudio. Done while a voice was playing on another thread, it corrupted the heap and the app vanished
(0xc0000374 in ntdll, a second after "Microphone reopened"). Every stream that plays holds ``GATE.playing()``; the
restart waits for none to be open, and doesn't happen at all if one stays open.

On a Mac ``connected()`` says what macOS has now, without PortAudio: AirPods put in with LocalTC open weren't in its
settings, nor used as the system's default, until it was started again. ``GATE.reread`` restarts PortAudio for that only
when something changed and no stream at all is open.
"""

import ctypes
import logging
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager


log = logging.getLogger(__name__)


class _Address(ctypes.Structure):  # CoreAudio's AudioObjectPropertyAddress
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]


def connected() -> tuple | None:
    """macOS' sound devices now, and its default input and output, by their numbers (a device plugged in again gets a new
    one). Takes microseconds. None elsewhere, or when it can't be told."""
    if sys.platform != "darwin":
        return None
    try:
        audio = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
        found = []
        for what in (b"dev#", b"dIn ", b"dOut"):
            address = _Address(int.from_bytes(what, "big"), int.from_bytes(b"glob", "big"), 0)
            size = ctypes.c_uint32(0)
            if audio.AudioObjectGetPropertyDataSize(1, ctypes.byref(address), 0, None, ctypes.byref(size)):
                return None
            numbers = (ctypes.c_uint32 * (size.value // 4))()
            if audio.AudioObjectGetPropertyData(1, ctypes.byref(address), 0, None, ctypes.byref(size), numbers):
                return None
            found.append(tuple(numbers[:size.value // 4]))
        return tuple(found)
    except (OSError, AttributeError) as exc:
        log.debug("Sound devices not watched: %s", exc)
        return None


class Gate:
    def __init__(self) -> None:
        self._listening = 0  # microphones open
        self._seen: tuple | None = None  # ``connected()`` when PortAudio last read its list
        self._lock = threading.Condition()
        self._open = 0
        self._restarting = False
        self.generation = 0  # one more at each restart: device numbers read before it may be another device's now

    @contextmanager
    def playing(self) -> Iterator[None]:
        """Around an output stream's life: never during a restart, and no restart while it's open."""
        with self._lock:
            while self._restarting:
                self._lock.wait()
            self._open += 1
        try:
            yield
        finally:
            with self._lock:
                self._open -= 1
                self._lock.notify_all()

    def hold(self) -> bool:
        """A stream that stays open (the sidetone): counted as open until ``let_go``. False during a restart."""
        with self._lock:
            if self._restarting:
                return False
            self._open += 1
            return True

    def let_go(self) -> None:
        with self._lock:
            self._open = max(0, self._open - 1)
            self._lock.notify_all()

    def listen(self) -> None:
        """A microphone about to be opened (never during a restart): counted until ``listened``."""
        with self._lock:
            while self._restarting:
                self._lock.wait()
            self._listening += 1

    def listened(self) -> None:
        with self._lock:
            self._listening = max(0, self._listening - 1)

    def current(self) -> bool:
        """Whether PortAudio's list is what's connected now, as far as can be told (from the first time it's asked)."""
        now = connected()
        with self._lock:
            if self._seen is None:
                self._seen = now
            return now is None or now == self._seen

    def reread(self, sd) -> bool:
        """PortAudio's list read again if something was connected or taken away since. False when it has to wait: a
        voice is playing or a microphone is open."""
        if self.current():
            return True
        with self._lock:
            if self._open or self._listening or self._restarting:
                return False
        return self.restart(sd, wait_s=0.0)

    def restart(self, sd, wait_s: float = 3.0) -> bool:
        """PortAudio restarted, its device list read again. False (and nothing done) if a stream stayed open."""
        until = time.monotonic() + wait_s
        with self._lock:
            while self._open:
                left = until - time.monotonic()
                if left <= 0:
                    return False
                self._lock.wait(left)
            self._restarting = True
        now = connected()
        try:
            sd._terminate()
            sd._initialize()
        finally:
            with self._lock:
                self.generation += 1
                self._seen = now
                self._restarting = False
                self._lock.notify_all()
        return True


GATE = Gate()
