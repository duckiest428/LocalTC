"""The sim first: Ollama's processes on this PC at below-normal priority, on the graphics card and on the CPU.

On a card the sim already keeps busy, every language model call was a burst of work at the sim's own priority (the
prompt read in big pieces, then the answer token by token), and the sim's frames waited behind it: a stutter at each
transmission. Windows schedules the graphics card's work by each process's GPU priority class (the one OBS raises to
keep recording over a game), so Ollama's is lowered below the sim's: its work fills the gaps between the sim's frames.
An answer may take a little longer. Its CPU priority too, for what it does there (the answer's grammar, feeding the
card).

Ollama starts a new runner process each time it loads a model, so ``yield_to_sim()`` is called again before calls
and lowers only the processes it hasn't yet. Windows only; elsewhere nothing.
"""

import ctypes
import logging
import sys

log = logging.getLogger(__name__)

NAMES = ("ollama.exe", "ollama_llama_server.exe")  # its server and runners (not "ollama app.exe", the tray)
BELOW_NORMAL_PRIORITY_CLASS = 0x4000
D3DKMT_BELOW_NORMAL = 1  # D3DKMT_SCHEDULINGPRIORITYCLASS: idle 0, below normal 1, normal 2, ...
_TH32CS_SNAPPROCESS = 0x2
_PROCESS_SET_INFORMATION = 0x0200
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_done: set[int] = set()  # the processes lowered already


class _Entry(ctypes.Structure):  # PROCESSENTRY32W
    _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32), ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260)]


def processes(names: tuple[str, ...] = NAMES) -> list[int]:
    """The ids of the running processes called one of ``names`` (Windows; elsewhere none)."""
    if sys.platform != "win32":
        return []
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    snap = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return []
    wanted = {n.lower() for n in names}
    found: list[int] = []
    try:
        entry = _Entry()
        entry.dwSize = ctypes.sizeof(_Entry)
        ok = kernel32.Process32FirstW(ctypes.c_void_p(snap), ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() in wanted:
                found.append(int(entry.th32ProcessID))
            ok = kernel32.Process32NextW(ctypes.c_void_p(snap), ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(snap))
    return found


def lower(pid: int, *, cpu: bool = True) -> bool:
    """Process ``pid`` below normal on the graphics card (and on the CPU with ``cpu``). True when the card's took."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(_PROCESS_SET_INFORMATION | _PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        if cpu:
            kernel32.SetPriorityClass(ctypes.c_void_p(handle), BELOW_NORMAL_PRIORITY_CLASS)
        try:
            gdi32 = ctypes.WinDLL("gdi32")
            status = gdi32.D3DKMTSetProcessSchedulingPriorityClass(ctypes.c_void_p(handle), D3DKMT_BELOW_NORMAL)
        except (OSError, AttributeError):
            return False
        return status == 0
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def gpu_priority(pid: int) -> int | None:
    """Process ``pid``'s GPU priority class (1 below normal, 2 normal), or None when Windows won't say."""
    if sys.platform != "win32":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    # (Windows answers only with the right to set it too: access denied otherwise.)
    handle = kernel32.OpenProcess(_PROCESS_SET_INFORMATION | _PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        value = ctypes.c_int(-1)
        status = ctypes.WinDLL("gdi32").D3DKMTGetProcessSchedulingPriorityClass(ctypes.c_void_p(handle),
                                                                                ctypes.byref(value))
        return value.value if status == 0 else None
    except (OSError, AttributeError):
        return None
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def yield_to_sim(*, cpu: bool = True) -> int:
    """Ollama's processes not lowered yet, lowered now: how many. Never fails."""
    if sys.platform != "win32":
        return 0
    try:
        running = processes()
        _done.intersection_update(running)  # (a process gone: its id may come back as another)
        new = [pid for pid in running if pid not in _done]
        lowered = 0
        for pid in new:
            _done.add(pid)  # once each, even if Windows refused (it would refuse again)
            if lower(pid, cpu=cpu):
                lowered += 1
        if lowered:
            log.info("Ollama below the sim's priority on the graphics card%s (%d process%s)",
                     " and the CPU" if cpu else "", lowered, "" if lowered == 1 else "es")
        return lowered
    except Exception as exc:  # noqa: BLE001 (a convenience: never in the way of a call)
        log.debug("Couldn't lower Ollama's priority: %s", exc)
        return 0
