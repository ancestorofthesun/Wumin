"""NVIDIA GPU memory and load read straight from the driver's NVML library (nvml.dll / libnvidia-ml.so).

Why: reading the same numbers through nvidia-smi starts a helper process every time. The status poll and the GPU
arbiter ask often, so they use this; nvidia-smi stays the fallback and the source for one-off facts.
Read-only: only query functions are called. No new dependency: NVML ships with the NVIDIA driver.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading

_lock = threading.Lock()
_lib = None
_handle = None
_failed = False


class _Mem(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class _Util(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


def _load():
    global _lib, _handle, _failed
    if _lib is not None or _failed:
        return _lib
    try:
        if sys.platform == "win32":
            names = [os.path.join(os.environ.get("SystemRoot", r"C:\\Windows"), "System32", "nvml.dll"),
                     r"C:\\Program Files\\NVIDIA Corporation\\NVSMI\\nvml.dll", "nvml.dll"]
        else:
            names = ["libnvidia-ml.so.1", "libnvidia-ml.so"]
        lib = None
        for n in names:
            try:
                lib = ctypes.CDLL(n)
                break
            except OSError:
                continue
        if lib is None or lib.nvmlInit_v2() != 0:
            _failed = True
            return None
        h = ctypes.c_void_p()
        if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h)) != 0:
            _failed = True
            return None
        _lib, _handle = lib, h
        return _lib
    except (OSError, AttributeError):
        _failed = True
        return None


def snapshot() -> dict | None:
    """GPU 0: memory (MiB), load (%) and power state, or None when NVML isn't available."""
    with _lock:
        lib = _load()
        if lib is None:
            return None
        mem = _Mem()
        if lib.nvmlDeviceGetMemoryInfo(_handle, ctypes.byref(mem)) != 0:
            return None
        util = _Util()
        util_ok = lib.nvmlDeviceGetUtilizationRates(_handle, ctypes.byref(util)) == 0
        ps = ctypes.c_int()
        ps_ok = lib.nvmlDeviceGetPerformanceState(_handle, ctypes.byref(ps)) == 0
        mib = 1024 * 1024
        return {"memory_total_mib": round(mem.total / mib), "memory_used_mib": round(mem.used / mib),
                "memory_free_mib": round(mem.free / mib), "utilization_percent": util.gpu if util_ok else None,
                "pstate": f"P{ps.value}" if ps_ok else None, "source": "nvml"}
