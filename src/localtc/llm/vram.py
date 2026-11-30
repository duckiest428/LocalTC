"""The graphics card's video memory: how much it has and how much every program on it is using now (Windows).

Ollama puts a model on the card when it fits in the memory free at that moment. With the sim running, free memory is
what the sim hasn't taken yet: a model loaded into it took what the sim was about to need. The sim froze within a
second of a 2.5 GB model loading mid-flight and closed a minute later, and a warm-up on a full card held it at 7 fps.
So before a model loads with the sim on, ``room_for()`` says whether it leaves the sim enough; if not, it goes on the
CPU.

The total comes from DXGI (the largest card's dedicated memory), what's used from the "GPU Adapter Memory" counters
for that card (every process's dedicated memory on it). Anything Windows won't say: None, and the caller does as it
always did.
"""

import ctypes
import logging
import sys
from ctypes import wintypes
from dataclasses import dataclass

log = logging.getLogger(__name__)

GB = 1024**3
RESERVE_GB = 1.5  # left free for the sim at least (and a sixth of the card, if more)
CONTEXT_GB = 0.45  # a model's context, compute buffers and overhead, on top of its weights (qwen3:1.7b: 0.4 at 3072)
_PDH_FMT_LARGE = 0x400
_PDH_MORE_DATA = 0x800007D2


@dataclass(frozen=True)
class Card:
    name: str
    total: int  # bytes of dedicated video memory
    used: int  # bytes in use on it, every process together

    @property
    def free(self) -> int:
        return max(0, self.total - self.used)


class _Luid(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class _Desc1(ctypes.Structure):  # DXGI_ADAPTER_DESC1
    _fields_ = [("Description", ctypes.c_wchar * 128), ("VendorId", ctypes.c_uint), ("DeviceId", ctypes.c_uint),
                ("SubSysId", ctypes.c_uint), ("Revision", ctypes.c_uint), ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t), ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid", _Luid), ("Flags", ctypes.c_uint)]


class _Guid(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]


_IID_FACTORY1 = _Guid(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))


def _method(obj: ctypes.c_void_p, index: int, *argtypes):
    """A COM object's method by its place in the vtable."""
    vtable = ctypes.cast(ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[index])


def _largest_card() -> tuple[str, int, str] | None:
    """The card with the most dedicated memory: its name, bytes, and LUID as the counters spell it."""
    factory = ctypes.c_void_p()
    if ctypes.WinDLL("dxgi").CreateDXGIFactory1(ctypes.byref(_IID_FACTORY1), ctypes.byref(factory)) != 0:
        return None
    best = None
    try:
        enum = _method(factory, 12, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))  # IDXGIFactory1::EnumAdapters1
        i = 0
        while True:
            adapter = ctypes.c_void_p()
            if enum(factory, i, ctypes.byref(adapter)) != 0:
                break
            try:
                desc = _Desc1()
                if _method(adapter, 10, ctypes.POINTER(_Desc1))(adapter, ctypes.byref(desc)) == 0 \
                        and not desc.Flags & 2:  # (not the software one)
                    luid = f"luid_0x{desc.AdapterLuid.HighPart & 0xFFFFFFFF:08X}_0x{desc.AdapterLuid.LowPart:08X}"
                    if best is None or desc.DedicatedVideoMemory > best[1]:
                        best = (desc.Description, int(desc.DedicatedVideoMemory), luid)
            finally:
                _method(adapter, 2)(adapter)  # Release
            i += 1
    finally:
        _method(factory, 2)(factory)
    return best


class _Item(ctypes.Structure):  # PDH_FMT_COUNTERVALUE_ITEM_W, the value as a 64-bit integer
    _fields_ = [("szName", ctypes.c_wchar_p), ("CStatus", wintypes.DWORD), ("largeValue", ctypes.c_longlong)]


def _dedicated_usage() -> dict[str, int]:
    """Every card's dedicated memory in use, by its counter instance ("luid_0x..._0x..._phys_0")."""
    pdh = ctypes.WinDLL("pdh")
    query, counter = ctypes.c_void_p(), ctypes.c_void_p()
    if pdh.PdhOpenQueryW(None, None, ctypes.byref(query)) != 0:
        return {}
    try:
        if pdh.PdhAddEnglishCounterW(query, r"\GPU Adapter Memory(*)\Dedicated Usage", None, ctypes.byref(counter)) != 0 \
                or pdh.PdhCollectQueryData(query) != 0:
            return {}
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        status = pdh.PdhGetFormattedCounterArrayW(counter, _PDH_FMT_LARGE, ctypes.byref(size), ctypes.byref(count), None)
        if status & 0xFFFFFFFF != _PDH_MORE_DATA or not size.value:
            return {}
        buffer = (ctypes.c_byte * size.value)()
        if pdh.PdhGetFormattedCounterArrayW(counter, _PDH_FMT_LARGE, ctypes.byref(size), ctypes.byref(count), buffer) != 0:
            return {}
        items = ctypes.cast(buffer, ctypes.POINTER(_Item))
        return {items[i].szName: int(items[i].largeValue) for i in range(count.value) if items[i].szName}
    finally:
        pdh.PdhCloseQuery(query)


def card() -> Card | None:
    """The largest graphics card and what's in use on it now, or None (not Windows, or Windows won't say)."""
    if sys.platform != "win32":
        return None
    try:
        found = _largest_card()
        if found is None or found[1] < 512 * 1024**2:  # (a virtual display adapter: no card to speak of)
            return None
        name, total, luid = found
        usage = _dedicated_usage()
        mine = [v for k, v in usage.items() if k.upper().startswith(luid.upper())]
        if not mine:
            return None
        return Card(name, total, sum(mine))
    except Exception as exc:  # noqa: BLE001 (a precaution: never in the way of the flight)
        log.debug("Couldn't read the graphics card's memory: %s", exc)
        return None


def reserve(total: int) -> int:
    return max(int(RESERVE_GB * GB), total // 6)


def need(model_bytes: int) -> int:
    """What a model of ``model_bytes`` on disk takes on the card: its weights and its context."""
    return model_bytes + int(CONTEXT_GB * GB)


def room_for(model_bytes: int, found: Card | None = None) -> bool | None:
    """Whether a model of ``model_bytes`` on disk fits on the card and leaves the sim its reserve (None: can't tell)."""
    found = found if found is not None else card()
    if found is None or model_bytes <= 0:
        return None
    return found.free - need(model_bytes) >= reserve(found.total)
