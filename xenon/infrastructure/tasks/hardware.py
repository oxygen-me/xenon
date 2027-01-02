"""Read local hardware without subprocesses, networking or optional packages."""

import ctypes
import os
import sys

from xenon.shared.tasks.recommendations import HardwareCapacity


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32),
        ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def _windows_total_memory() -> int | None:
    if sys.platform != "win32":
        return None
    try:
        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(status)
        get_status = ctypes.WinDLL("kernel32", use_last_error=True).GlobalMemoryStatusEx
        get_status.argtypes = [ctypes.POINTER(_MemoryStatusEx)]
        get_status.restype = ctypes.c_int
        if get_status(ctypes.byref(status)) and status.ullTotalPhys > 0:
            return int(status.ullTotalPhys)
    except (AttributeError, OSError, ValueError):
        # A failed native query must never prevent setup or settings loading.
        pass
    return None


def _logical_processors() -> int | None:
    # Python 3.13's process count observes the process's usable CPUs.
    for get_count in (os.process_cpu_count, os.cpu_count):
        try:
            count = get_count()
        except (OSError, NotImplementedError):
            continue
        if type(count) is int and count > 0:
            return count
    return None


def detect_task_hardware() -> HardwareCapacity:
    return HardwareCapacity(_logical_processors(), _windows_total_memory())
