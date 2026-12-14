"""Safe, read-only subprocess helpers (version probes, process listing)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

IS_WINDOWS = sys.platform == "win32"
_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # CREATE_NO_WINDOW


def run(cmd: list[str], timeout: float = 15.0, cwd: str | None = None) -> tuple[int, str, str]:
    """Run a command, never raising. Returns (returncode, stdout, stderr); rc=-1 if not runnable."""
    try:
        cp = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd,
            encoding="utf-8", errors="replace", creationflags=_NO_WINDOW,
        )
        return cp.returncode, cp.stdout.strip(), cp.stderr.strip()
    except FileNotFoundError:
        return -1, "", "not found"
    except subprocess.TimeoutExpired:
        return -1, "", f"timeout after {timeout}s"
    except OSError as e:
        return -1, "", str(e)


def which(name: str, extra_dirs: list[str] | None = None) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for d in extra_dirs or []:
        for ext in ("", ".exe", ".cmd", ".bat"):
            p = os.path.join(d, name + ext)
            if os.path.isfile(p):
                return p
    return None


def powershell_json(script: str, timeout: float = 20.0):
    """Run a PowerShell snippet that ends in ConvertTo-Json; returns parsed JSON or None."""
    if not IS_WINDOWS:
        return None
    rc, out, _ = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=timeout)
    if rc != 0 or not out:
        return None
    try:
        data = json.loads(out)
    except ValueError:
        return None
    return data


def list_processes(names: list[str]) -> list[dict]:
    """Processes whose image name matches one of `names` (case-insensitive), with command lines."""
    if not IS_WINDOWS:
        return []
    flt = " or ".join(f"Name='{n}'" for n in names)
    script = (
        f"Get-CimInstance Win32_Process -Filter \"{flt}\" | "
        "Select-Object ProcessId,ParentProcessId,Name,ExecutablePath,CommandLine,CreationDate | "
        "ConvertTo-Json -Depth 3 -Compress"
    )
    data = powershell_json(script)
    if data is None:
        return []
    if isinstance(data, dict):
        data = [data]
    return data


def _pid_alive_win32(pid: int) -> bool | None:
    """Ask Windows directly (no helper process). None when the API itself is unavailable."""
    try:
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            # 5 = access denied: the process exists but belongs to someone else
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return None
            return code.value == 259                    # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    except (OSError, AttributeError):
        return None


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if IS_WINDOWS:
        fast = _pid_alive_win32(pid)
        if fast is not None:
            return fast
        rc, out, _ = run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], timeout=10)
        return rc == 0 and f'"{pid}"' in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def kill_tree(pid: int) -> bool:
    """Terminate a process tree. Only ever used on processes this engine started."""
    if IS_WINDOWS:
        rc, _, _ = run(["taskkill", "/PID", str(pid), "/T", "/F"], timeout=20)
        return rc == 0
    try:
        os.kill(pid, 15)
        return True
    except OSError:
        return False
