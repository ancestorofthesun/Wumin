"""OS, CPU, RAM and disk facts (read-only)."""

from __future__ import annotations

import ctypes
import os
import platform
import shutil

from engine.util.proc import IS_WINDOWS, powershell_json


def os_info() -> dict:
    info = {
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "machine": platform.machine(),
        "architecture": platform.architecture()[0],
    }
    if IS_WINDOWS:
        data = powershell_json(
            "Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,BuildNumber,OSArchitecture | ConvertTo-Json -Compress"
        )
        if isinstance(data, dict):
            info.update({"caption": data.get("Caption"), "build": data.get("BuildNumber"),
                         "os_architecture": data.get("OSArchitecture"), "version": data.get("Version")})
    return info


def cpu_info() -> dict:
    info = {"name": platform.processor(), "logical_processors": os.cpu_count()}
    if IS_WINDOWS:
        data = powershell_json(
            "Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed | ConvertTo-Json -Compress"
        )
        if isinstance(data, list):
            data = data[0]
        if isinstance(data, dict):
            info.update({"name": (data.get("Name") or "").strip(), "cores": data.get("NumberOfCores"),
                         "logical_processors": data.get("NumberOfLogicalProcessors"),
                         "max_clock_mhz": data.get("MaxClockSpeed")})
    return info


class _MemStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def memory_info() -> dict:
    if IS_WINDOWS:
        st = _MemStatus()
        st.dwLength = ctypes.sizeof(_MemStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):  # type: ignore[attr-defined]
            return {"total_bytes": st.ullTotalPhys, "available_bytes": st.ullAvailPhys, "load_percent": st.dwMemoryLoad}
    try:
        pages, size = os.sysconf("SC_PHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
        avail = os.sysconf("SC_AVPHYS_PAGES")
        return {"total_bytes": pages * size, "available_bytes": avail * size}
    except (ValueError, OSError, AttributeError):
        return {}


def disk_info(path: str) -> dict:
    try:
        u = shutil.disk_usage(path)
        return {"path": path, "total_bytes": u.total, "free_bytes": u.free, "used_bytes": u.used}
    except OSError as e:
        return {"path": path, "error": str(e)}


def gb(n: int | float | None) -> float | None:
    return None if n is None else round(n / 1024**3, 2)
