"""The yokes, sticks and throttles connected to a Mac, read through IOKit's HID manager (ctypes: nothing to install).

Each controller has a queue macOS fills with its buttons' changes: reading it costs nothing while nothing is pressed,
and works whichever window has focus. It asks for no permission (that's for keyboards). ``HidReader`` is what
``stt/joystick.py`` polls; the calls to macOS are ``IoKit``'s, so the tests stand in for them.
"""

import ctypes
import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

log = logging.getLogger(__name__)

P, U32 = ctypes.c_void_p, ctypes.c_uint32
UTF8 = 0x08000100
GENERIC_DESKTOP, KINDS = 1, (4, 5, 8)  # a joystick, a game pad, a multi-axis controller
BUTTON_PAGE = 9
BUTTON_TYPES = (1, 2)  # kIOHIDElementTypeInput_Misc, _Button
ALIVE_EVERY_S = 0.5  # is it still plugged in
LOOK_EVERY_S = 1.0  # the controllers connected are listed again no more often than this


@dataclass(frozen=True)
class Found:
    """A controller connected now: ``entry`` is this plugging-in of it, ``model`` and ``where`` which one it is."""

    entry: int
    vendor: int
    product: int
    serial: str
    where: int  # the USB port
    name: str
    handle: Any = field(compare=False, default=None)

    @property
    def model(self) -> tuple[int, int, str]:
        return self.vendor, self.product, self.serial


class IoKit:
    """The few IOKit calls used. Everything opened is kept until ``close``."""

    def __init__(self) -> None:
        self._kept: list[int] = []

    @cached_property
    def f(self) -> Any:
        io = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        long, true = ctypes.c_long, ctypes.c_bool

        class F:
            pass

        for lib, name, result, *args in (
            (io, "IOHIDManagerCreate", P, P, U32), (io, "IOHIDManagerSetDeviceMatching", None, P, P),
            (io, "IOHIDManagerCopyDevices", P, P), (io, "IOHIDDeviceConformsTo", true, P, U32, U32),
            (io, "IOHIDDeviceGetProperty", P, P, P), (io, "IOHIDDeviceOpen", ctypes.c_int, P, U32),
            (io, "IOHIDDeviceClose", ctypes.c_int, P, U32), (io, "IOHIDDeviceGetService", U32, P),
            (io, "IOHIDDeviceCopyMatchingElements", P, P, P, U32), (io, "IOHIDElementGetUsagePage", U32, P),
            (io, "IOHIDElementGetUsage", U32, P), (io, "IOHIDElementGetType", U32, P),
            (io, "IOHIDQueueCreate", P, P, P, long, U32), (io, "IOHIDQueueAddElement", None, P, P),
            (io, "IOHIDQueueStart", None, P), (io, "IOHIDQueueStop", None, P),
            (io, "IOHIDQueueCopyNextValueWithTimeout", P, P, ctypes.c_double),
            (io, "IOHIDDeviceGetValue", ctypes.c_int, P, P, ctypes.POINTER(P)),
            (io, "IOHIDValueGetElement", P, P), (io, "IOHIDValueGetIntegerValue", long, P),
            (io, "IORegistryEntryInPlane", ctypes.c_int, U32, ctypes.c_char_p),
            (io, "IORegistryEntryGetRegistryEntryID", ctypes.c_int, U32, ctypes.POINTER(ctypes.c_uint64)),
            (cf, "CFSetGetCount", long, P), (cf, "CFSetGetValues", None, P, P), (cf, "CFArrayGetCount", long, P),
            (cf, "CFArrayGetValueAtIndex", P, P, long), (cf, "CFRelease", None, P),
            (cf, "CFStringCreateWithCString", P, P, ctypes.c_char_p, U32),
            (cf, "CFStringGetCString", true, P, ctypes.c_char_p, long, U32), (cf, "CFNumberGetValue", true, P, long, P),
        ):
            call = getattr(lib, name)
            call.restype, call.argtypes = result, list(args)
            setattr(F, name, staticmethod(call))
        return F

    def _property(self, device: int, key: str) -> int | None:
        name = self.f.CFStringCreateWithCString(None, key.encode(), UTF8)
        try:
            return self.f.IOHIDDeviceGetProperty(device, name)
        finally:
            self.f.CFRelease(name)

    def _text(self, device: int, key: str) -> str:
        value, out = self._property(device, key), ctypes.create_string_buffer(256)
        return out.value.decode("utf-8", "replace").strip() if value and self.f.CFStringGetCString(value, out, 256, UTF8) else ""

    def _number(self, device: int, key: str) -> int:
        value, out = self._property(device, key), ctypes.c_int64()
        return out.value if value and self.f.CFNumberGetValue(value, 4, ctypes.byref(out)) else 0  # 4: 64 bits

    def controllers(self) -> list[Found]:
        f = self.f
        manager = f.IOHIDManagerCreate(None, 0)
        self._kept.append(manager)  # its devices live as long as it does
        f.IOHIDManagerSetDeviceMatching(manager, None)
        found = f.IOHIDManagerCopyDevices(manager)
        if not found:
            return []
        self._kept.append(found)
        devices = (P * f.CFSetGetCount(found))()
        f.CFSetGetValues(found, devices)
        out = []
        for device in devices:
            if not any(f.IOHIDDeviceConformsTo(device, GENERIC_DESKTOP, kind) for kind in KINDS):
                continue
            entry = ctypes.c_uint64()
            f.IORegistryEntryGetRegistryEntryID(f.IOHIDDeviceGetService(device), ctypes.byref(entry))
            out.append(Found(entry.value, self._number(device, "VendorID"), self._number(device, "ProductID"),
                             self._text(device, "SerialNumber"), self._number(device, "LocationID"),
                             self._text(device, "Product"), device))
        return out

    def forget_listing(self) -> None:
        """The last ``controllers()`` had nothing new to open: what it holds let go."""
        while self._kept:
            self.f.CFRelease(self._kept.pop())

    def open(self, found: Found) -> "Connection | None":
        kept, self._kept = self._kept, []
        code = self.f.IOHIDDeviceOpen(found.handle, 0)
        if code != 0:
            log.warning("%s can't be read (IOKit 0x%08x)", found.name or "A controller", code & 0xFFFFFFFF)
            self._kept = kept
            return None
        # (What the listing holds stays for good: two small objects for each time a controller is plugged in)
        return Connection(self.f, found.handle)


class Connection:
    """One controller open: its buttons' changes, from a queue macOS fills."""

    def __init__(self, f: Any, device: int) -> None:
        self.f, self.device = f, device
        self.queue = f.IOHIDQueueCreate(None, device, 1024, 0)
        self.held = 0  # what's held on opening: a queue tells changes only
        elements = f.IOHIDDeviceCopyMatchingElements(device, None, 0)
        self.elements = elements  # (kept: the values name their element by it)
        numbers = []
        for i in range(f.CFArrayGetCount(elements) if elements else 0):
            element = f.CFArrayGetValueAtIndex(elements, i)
            if f.IOHIDElementGetUsagePage(element) != BUTTON_PAGE or f.IOHIDElementGetType(element) not in BUTTON_TYPES:
                continue
            number = f.IOHIDElementGetUsage(element)
            if number < 1:
                continue
            numbers.append(number)
            f.IOHIDQueueAddElement(self.queue, element)
            value = P()
            if f.IOHIDDeviceGetValue(device, element, ctypes.byref(value)) == 0 and value.value \
                    and f.IOHIDValueGetIntegerValue(value):
                self.held |= 1 << (number - 1)
        self.count = max(numbers, default=0)
        f.IOHIDQueueStart(self.queue)

    def changes(self) -> Iterable[tuple[int, bool]]:
        """(button counted from 0, held) for each change waiting."""
        f = self.f
        while value := f.IOHIDQueueCopyNextValueWithTimeout(self.queue, 0.0):
            number = f.IOHIDElementGetUsage(f.IOHIDValueGetElement(value))
            down = f.IOHIDValueGetIntegerValue(value) != 0
            f.CFRelease(value)
            yield number - 1, down

    def alive(self) -> bool:
        return bool(self.f.IORegistryEntryInPlane(self.f.IOHIDDeviceGetService(self.device), b"IOService"))

    def close(self) -> None:
        self.f.IOHIDQueueStop(self.queue)
        self.f.IOHIDDeviceClose(self.device, 0)
        self.f.CFRelease(self.queue)
        if self.elements:
            self.f.CFRelease(self.elements)


@dataclass
class _Slot:
    """A controller's number, its own for as long as this reader runs: unplugged and back, it's the same one."""

    found: Found
    connection: Any = None
    bits: int = 0
    checked: float = 0.0


class HidReader:
    """The controllers by number, in an order that's the same at every start (by maker, model, serial and port)."""

    def __init__(self, io: Any = None) -> None:
        self.io = io or IoKit()
        self._slots: list[_Slot] = []
        self._looked = float("-inf")

    def _look(self) -> None:
        now = time.monotonic()
        if now - self._looked < LOOK_EVERY_S:
            return
        self._looked = now
        have = {s.found.entry for s in self._slots if s.connection is not None}
        opened = False
        for found in sorted(self.io.controllers(), key=lambda d: (*d.model, d.where)):
            if found.entry in have:
                continue
            gone = [s for s in self._slots if s.connection is None and s.found.model == found.model]
            slot = next((s for s in gone if s.found.where == found.where), gone[0] if gone else None)
            connection = self.io.open(found)
            if connection is None:
                continue
            opened = True
            if slot is None:
                slot = _Slot(found)
                self._slots.append(slot)
            slot.found, slot.connection, slot.bits, slot.checked = found, connection, connection.held, now
        if not opened:
            self.io.forget_listing()

    def _slot(self, device: int) -> _Slot | None:
        if device >= len(self._slots) or self._slots[device].connection is None:
            self._look()
        slot = self._slots[device] if device < len(self._slots) else None
        return slot if slot is not None and slot.connection is not None else None

    def buttons(self, device: int) -> int | None:
        """The device's buttons as bits (button 0 is bit 0), or None if it isn't there (or was unplugged)."""
        slot = self._slot(device)
        if slot is None:
            return None
        now = time.monotonic()
        if now - slot.checked >= ALIVE_EVERY_S:
            slot.checked = now
            if not slot.connection.alive():
                slot.connection.close()
                slot.connection, slot.bits = None, 0
                return None
        for button, down in slot.connection.changes():
            slot.bits = slot.bits | 1 << button if down else slot.bits & ~(1 << button)
        return slot.bits

    def device(self, device: int) -> tuple[str, int] | None:
        """Its name and how many buttons it has."""
        slot = self._slot(device)
        return (slot.found.name or f"Controller {device}", slot.connection.count) if slot is not None else None

    def close(self) -> None:
        for slot in self._slots:
            if slot.connection is not None:
                slot.connection.close()
                slot.connection = None
        self._slots.clear()
