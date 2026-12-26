"""Background-only resource checks. No subprocess or resource probe on the hot path."""
from pathlib import Path
import sys


def available_mib():
    if sys.platform=="win32":
        import ctypes
        from ctypes import wintypes

        class Status(ctypes.Structure):
            _fields_ = [("size",wintypes.DWORD),("load",wintypes.DWORD)]+[
                (k,ctypes.c_ulonglong) for k in (
                    "total","available","swap","swap_available","virtual","virtual_available","extended")]
        value=Status()
        value.size=ctypes.sizeof(value)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):
            return value.available//1048576
    if sys.platform.startswith("linux"):
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1])//1024
    return None


def room_for_work():
    try:
        free=available_mib()
        return free is not None and free>=1024
    except (OSError,ValueError,AttributeError):
        return False
