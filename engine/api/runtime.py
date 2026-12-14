"""Running the engine as the desktop app's sidecar.

* EngineLock: one engine per data folder. It is an OS file lock held for the life of the process, so it is released
  by Windows/Linux even when the engine is killed - a stale lock file can never block the next start.
* ParentWatchdog: the engine shuts itself down when the app that started it is gone (crash, Task Manager),
  so no invisible Python process is left behind.
* ready line: one JSON line on stdout that the app reads to learn the port (the token comes from the app itself,
  through the LIS_API_TOKEN environment variable, so it never has to be read from disk).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from engine.paths import ensure, run_dir

MIN_TOKEN_LEN = 32


class EngineAlreadyRunning(Exception):
    def __init__(self, info: dict):
        super().__init__("Another Wumin engine is already running for this data folder.")
        self.info = info


class EngineLock:
    def __init__(self, path: Path | None = None):
        self.path = path or (ensure(run_dir()) / "engine.lock")
        self._fh = None

    def acquire(self, info: dict) -> "EngineLock":
        fh = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt  # noqa: PLC0415
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl  # noqa: PLC0415
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            raise EngineAlreadyRunning(self.read()) from None
        # Byte 0 is the locked byte on Windows; the JSON info is written after it, readable by others.
        fh.seek(0)
        fh.truncate()
        fh.write(b" " + json.dumps(info).encode())
        fh.flush()
        self._fh = fh
        return self

    def read(self) -> dict:
        try:
            with open(self.path, "rb") as f:
                f.seek(1)
                return json.loads(f.read().decode() or "{}")
        except (OSError, ValueError):
            return {}

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt  # noqa: PLC0415
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl  # noqa: PLC0415
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        self._fh.close()
        self._fh = None


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        h = k32.OpenProcess(0x00100000 | 0x1000, False, int(pid))  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            return k32.WaitForSingleObject(h, 0) == 0x102  # WAIT_TIMEOUT = still running
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class ParentWatchdog(threading.Thread):
    def __init__(self, pid: int, on_gone, interval: float = 1.0, alive=pid_alive):
        super().__init__(name="parent-watchdog", daemon=True)
        self.pid, self.on_gone, self.interval, self.alive = pid, on_gone, interval, alive
        self._stop = threading.Event()

    def run(self) -> None:
        while not self._stop.wait(self.interval):
            if not self.alive(self.pid):
                self.on_gone()
                return

    def stop(self) -> None:
        self._stop.set()


def token_from_env() -> str | None:
    tok = os.environ.get("LIS_API_TOKEN")
    if tok is None:
        return None
    if len(tok) < MIN_TOKEN_LEN:
        raise ValueError(f"LIS_API_TOKEN must be at least {MIN_TOKEN_LEN} characters.")
    return tok


def emit_line(obj: dict, stream=None) -> bool:
    """One JSON object per line on stdout, flushed: the desktop app reads these. Never raises: when the app is gone
    its end of the pipe is closed, and a failed write must not stop the engine from shutting down cleanly."""
    stream = stream or sys.stdout
    try:
        stream.write(json.dumps(obj, default=str) + "\n")
        stream.flush()
        return True
    except (OSError, ValueError):
        return False


def _orphan_engine(info: dict) -> bool:
    """The engine holding the lock was started by an app that no longer exists."""
    parent, pid = info.get("parent_pid"), info.get("pid")
    return bool(parent and pid and not pid_alive(int(parent)) and pid_alive(int(pid)))


def _is_engine_process(pid: int) -> bool:
    """Only a process whose command line really is a Wumin engine may ever be ended here."""
    if os.name != "nt":
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            return False
    else:
        from engine.util.proc import list_processes  # noqa: PLC0415
        cmd = next((p.get("CommandLine") or "" for p in list_processes(["python.exe", "pythonw.exe"])
                    if int(p.get("ProcessId") or 0) == pid), "")
    return "-m engine serve" in cmd


def acquire_or_replace_orphan(lock: "EngineLock", info: dict, *, wait_s: float = 8.0, log=lambda *_: None) -> dict | None:
    """Take the engine lock. If an engine left behind by a vanished app still holds it, give its own watchdog a few
    seconds to end it, then end it ourselves (verified to be a Wumin engine first). Returns details of a replaced
    orphan, or None. Raises EngineAlreadyRunning when a live app's engine holds the lock."""
    try:
        lock.acquire(info)
        return None
    except EngineAlreadyRunning as e:
        holder = e.info
        if not _orphan_engine(holder):
            raise
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        time.sleep(0.25)
        try:
            lock.acquire(info)
            return {"orphan_pid": holder.get("pid"), "ended_by": "its own watchdog"}
        except EngineAlreadyRunning:
            pass
    pid = int(holder["pid"])
    if not _is_engine_process(pid):
        raise EngineAlreadyRunning(holder)
    from engine.util.proc import kill_tree  # noqa: PLC0415
    log(f"ending orphaned engine {pid}")
    kill_tree(pid)
    for _ in range(40):
        time.sleep(0.25)
        try:
            lock.acquire(info)
            return {"orphan_pid": pid, "ended_by": "new engine"}
        except EngineAlreadyRunning:
            pass
    raise EngineAlreadyRunning(holder)


def serve_sidecar(svc, *, port: int = 0, parent_pid: int | None = None, ready_json: bool = False,
                  log=print) -> int:
    """Start the API with lock, watchdog and handshake. Blocks until stopped. Returns the process exit code."""
    from engine import __version__  # noqa: PLC0415
    from engine.api.server import EngineAPI, runtime_file  # noqa: PLC0415
    try:
        token = token_from_env()
    except ValueError as e:
        if ready_json:
            emit_line({"event": "error", "code": "bad_token", "message": str(e)})
        else:
            log(str(e))
        return 2
    lock = EngineLock()
    try:
        replaced = acquire_or_replace_orphan(lock, {"pid": os.getpid(), "parent_pid": parent_pid,
                                                    "started_at": time.time(), "version": __version__})
    except EngineAlreadyRunning as e:
        if ready_json:
            emit_line({"event": "error", "code": "engine_already_running", "message": str(e), "running": e.info})
        else:
            log(f"{e} (pid {e.info.get('pid')})")
        return 4
    try:
        # As the app's sidecar the token came from the app and the port goes back on stdout: nothing secret is
        # written to disk. Started by hand (no --ready-json), the usual data/run/api.json is written for tools.
        api = EngineAPI(svc, port=port, token=token, write_runtime_file=not ready_json).start()
        if ready_json:
            emit_line({"event": "ready", "url": api.url, "port": api.port, "pid": os.getpid(), "version": __version__,
                       "instance_id": api.queue.instance_id, "media_token": api.media_token,
                       "token_from_env": token is not None, "recovered_history": len(api.queue.recovered),
                       "replaced_orphan": replaced})
        else:
            log(f"Engine API listening on {api.url}/api/v1  (token in {runtime_file()})")
            if api.queue.recovered:
                log(f"Marked {len(api.queue.recovered)} unfinished history entries as interrupted.")
        dog = None
        if parent_pid:
            def gone():
                threading.Thread(target=api.stop, daemon=True).start()   # first: stopping must not depend on stdout
                if ready_json:
                    emit_line({"event": "parent_gone", "pid": parent_pid})
            dog = ParentWatchdog(parent_pid, gone)
            dog.start()
        api.serve_until_stopped()
        if dog:
            dog.stop()
        if ready_json:
            emit_line({"event": "stopped"})
        return 0
    finally:
        lock.release()
