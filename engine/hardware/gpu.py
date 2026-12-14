"""NVIDIA GPU facts via nvidia-smi (read-only)."""

from __future__ import annotations

import functools
import re

from engine.hardware import nvml
from engine.util.proc import run, which

_FIELDS = ["index", "name", "uuid", "driver_version", "memory.total", "memory.used", "memory.free",
           "utilization.gpu", "temperature.gpu", "pstate", "compute_cap"]


def _smi() -> str | None:
    return which("nvidia-smi", [r"C:\Windows\System32", r"C:\Program Files\NVIDIA Corporation\NVSMI"])


def _num(v: str):
    v = v.strip()
    if v in ("[N/A]", "N/A", "[Not Supported]", ""):
        return None
    try:
        return float(v) if "." in v else int(v)
    except ValueError:
        return v


def gpus() -> dict:
    """Returns {"available": bool, "gpus": [...], "cuda_version": str|None, "error": str|None}. MiB units."""
    smi = _smi()
    if not smi:
        return {"available": False, "gpus": [], "error": "nvidia-smi not found"}
    rc, out, err = run([smi, f"--query-gpu={','.join(_FIELDS)}", "--format=csv,noheader,nounits"])
    if rc != 0:
        # compute_cap is unsupported on older drivers: retry without it
        fields = _FIELDS[:-1]
        rc, out, err = run([smi, f"--query-gpu={','.join(fields)}", "--format=csv,noheader,nounits"])
    else:
        fields = _FIELDS
    if rc != 0:
        return {"available": False, "gpus": [], "error": err or out}
    result = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        row = {f.replace(".", "_"): (_num(v) if f not in ("name", "uuid", "driver_version", "pstate") else v)
               for f, v in zip(fields, parts)}
        result.append({
            "index": row.get("index"), "name": row.get("name"), "uuid": row.get("uuid"),
            "driver_version": row.get("driver_version"),
            "memory_total_mib": row.get("memory_total"), "memory_used_mib": row.get("memory_used"),
            "memory_free_mib": row.get("memory_free"), "utilization_percent": row.get("utilization_gpu"),
            "temperature_c": row.get("temperature_gpu"), "pstate": row.get("pstate"),
            "compute_capability": row.get("compute_cap"),
        })
    return {"available": True, "gpus": result, "cuda_version": cuda_driver_version(smi), "error": None}


@functools.lru_cache(maxsize=4)
def cuda_driver_version(smi: str | None = None) -> str | None:
    """Highest CUDA version the driver supports (from the nvidia-smi banner or -q output). Fixed for the session,
    so it is asked once (it used to cost up to two nvidia-smi runs on every status poll)."""
    smi = smi or _smi()
    if not smi:
        return None
    for args in ([smi], [smi, "-q"]):
        rc, out, _ = run(args)
        if rc == 0:
            m = re.search(r"CUDA(?: Driver)? Version\s*:\s*([\d.]+)", out)
            if m:
                return m.group(1)
    return None


def compute_processes() -> dict:
    """Per-process GPU memory. On Windows (WDDM) used_memory is often unavailable -> None."""
    smi = _smi()
    if not smi:
        return {"available": False, "processes": []}
    rc, out, err = run([smi, "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"])
    if rc != 0:
        return {"available": False, "processes": [], "error": err or out}
    procs = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3:
            procs.append({"pid": _num(parts[0]), "name": parts[1], "used_mib": _num(parts[2])})
    return {"available": True, "processes": procs}


def vram_snapshot(*, detail: bool = False) -> dict | None:
    """Compact snapshot of GPU 0 memory, for the status poll, the arbiter and job logs.

    Read from the driver (NVML) without starting any process; nvidia-smi is the fallback, and the per-process list
    (which Windows can't fill in anyway) is only gathered when detail=True."""
    if not detail:
        fast = nvml.snapshot()
        if fast is not None:
            return {**fast, "per_process_vram_note": "Windows (WDDM) does not report per-process VRAM; totals are authoritative"}
    g = gpus()
    if not g.get("available") or not g["gpus"]:
        return None
    first = g["gpus"][0]
    snap = {k: first.get(k) for k in ("memory_total_mib", "memory_used_mib", "memory_free_mib")}
    relevant = ("python", "lm studio", "llmster", "lms", "node")
    snap["processes"] = [pr for pr in compute_processes().get("processes", [])
                         if any(r in str(pr.get("name", "")).lower() for r in relevant)]
    snap["per_process_vram_note"] = "Windows (WDDM) does not report per-process VRAM; totals are authoritative"
    return snap
