"""Find a running Forge, attach to it, or launch exactly one API-only instance.

Duplicate prevention, in order:
 1. Probe candidate ports for a Forge API (fast path).
 2. Inspect python.exe processes running Forge's launch.py (catches a Forge that is
    still starting up and not listening yet, or one started without --api).
 3. A run file (data/run/forge.json) records instances *we* launched, so a second
    engine process attaches instead of launching again.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import shlex
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from engine.errors import ForgeError, ForgeLaunchError, ForgeNotFound
from engine.forge.client import ForgeClient
from engine.paths import ensure, logs_dir, run_dir
from engine.util.http import free_port, port_open
from engine.util.proc import IS_WINDOWS, kill_tree, list_processes, pid_alive, powershell_json

DEFAULT_PORTS = [7860, 7861, 7862, 7863, 7864, 7865]
# --api is needed with --nowebui: Forge's LoRA extension registers /sdapi/v1/loras only when cmd_opts.api is set.
LAUNCH_FLAGS = ["--nowebui", "--api", "--api-server-stop", "--no-prompt-history"]
# Ownership signature (subset that only this engine combines); kept stable across engine versions.
SIGNATURE_FLAGS = ["--nowebui", "--api-server-stop", "--no-prompt-history"]


def with_git(env: dict) -> dict:
    """Forge imports GitPython at start and exits if no git is on PATH (found on a PC without Git, final milestone).
    Use the computer's git, else the portable MinGit Wumin's setup downloads, else tell GitPython to stay quiet:
    Forge only needs git to update extensions, never to make pictures."""
    if shutil.which("git", path=env.get("PATH")):
        return env
    from engine.setup.forge_installer import tools_dir  # noqa: PLC0415
    portable = tools_dir() / "mingit" / "cmd"
    if (portable / ("git.exe" if os.name == "nt" else "git")).is_file():
        env["PATH"] = str(portable) + os.pathsep + env.get("PATH", "")
    else:
        env.setdefault("GIT_PYTHON_REFRESH", "quiet")
    return env


@dataclass
class ForgeInstance:
    url: str
    port: int
    owned: bool               # True only if this engine launched it
    pid: int | None = None
    api_only: bool | None = None
    no_prompt_history: bool | None = None
    server_stop_enabled: bool | None = None
    source: str = "probe"     # probe | process | runfile | launched

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def rewrites_params_txt(self) -> bool:
        """Forge writes params.txt after every generation unless --no-prompt-history is set."""
        return not bool(self.no_prompt_history)


def _runfile() -> Path:
    return run_dir() / "forge.json"


def _read_runfile() -> dict | None:
    try:
        return json.loads(_runfile().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_runfile(data: dict) -> None:
    ensure(run_dir())
    _runfile().write_text(json.dumps(data, indent=1), encoding="utf-8")


def _clear_runfile() -> None:
    try:
        _runfile().unlink()
    except OSError:
        pass


def _flags_from_cmd(cmd: str | None) -> dict:
    if not cmd:
        return {}
    return {"api_only": "--nowebui" in cmd, "no_prompt_history": "--no-prompt-history" in cmd,
            "server_stop_enabled": "--api-server-stop" in cmd}


def is_engine_signature(cmd: str | None) -> bool:
    """A Forge started by this engine carries all of its launch flags."""
    return bool(cmd) and all(f in cmd for f in SIGNATURE_FLAGS)


def _instance_from(url: str, port: int, owned: bool, pid: int | None, source: str,
                   cmd: str | None = None) -> ForgeInstance | None:
    c = ForgeClient(url, timeout=4)
    h = c.health()
    if not h.get("ok") or not c.is_forge_neo():
        return None
    flags = {k: h.get(k) for k in ("api_only", "no_prompt_history", "server_stop_enabled")} if h.get("flags_known") else {}
    for k, v in _flags_from_cmd(cmd).items():
        flags.setdefault(k, v)
        if flags[k] is None:
            flags[k] = v
    return ForgeInstance(url=url, port=port, owned=owned, pid=pid, api_only=flags.get("api_only"),
                         no_prompt_history=flags.get("no_prompt_history"),
                         server_stop_enabled=flags.get("server_stop_enabled"), source=source)


def forge_processes(forge_path: str | None = None) -> list[dict]:
    """python.exe processes running Forge's launch.py/webui.py, with the port they will use."""
    if os.environ.get("LIS_TESTING"):
        # Engines started by the test suite must never see (and so never adopt or stop) the machine's real Forge.
        return []
    out = []
    for p in list_processes(["python.exe", "pythonw.exe"]):
        cmd = p.get("CommandLine") or ""
        exe = p.get("ExecutablePath") or ""
        if not re.search(r"(launch|webui)\.py", cmd, re.I):
            continue
        hay = (cmd + " " + exe).lower()
        if forge_path and os.path.normcase(forge_path).lower() not in os.path.normcase(hay):
            if "forge" not in hay:
                continue
        m = re.search(r"--port[ =](\d+)", cmd)
        api_only = "--nowebui" in cmd
        port = int(m.group(1)) if m else (7861 if api_only else 7860)
        cd = re.search(r"\d{10,}", str(p.get("CreationDate") or ""))
        age = round(time.time() - int(cd.group(0)) / 1000) if cd else None
        out.append({"pid": p.get("ProcessId"), "parent_pid": p.get("ParentProcessId"), "port": port, "api_only": api_only,
                    "api_enabled": api_only or "--api" in cmd, "command_line": cmd, "exe": exe, "age_s": age})
    # A Windows venv python.exe is a launcher that spawns the real interpreter as a child:
    # report one entry per Forge (the outermost process).
    pids = {o["pid"] for o in out}
    return [o for o in out if o["parent_pid"] not in pids]


def listening_ports(pid: int) -> list[int]:
    """TCP ports a process (or its children) is listening on. Empty list = listening on nothing."""
    if not IS_WINDOWS or not pid:
        return []
    script = (
        f"$ids=@({int(pid)}) + @(Get-CimInstance Win32_Process -Filter 'ParentProcessId={int(pid)}' | "
        "ForEach-Object {$_.ProcessId}); "
        "Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | "
        "Where-Object { $ids -contains $_.OwningProcess } | Select-Object -ExpandProperty LocalPort | "
        "Sort-Object -Unique | ConvertTo-Json -Compress"
    )
    data = powershell_json(script)
    if data is None:
        return []
    return [int(x) for x in (data if isinstance(data, list) else [data])]


def classify_processes(procs: list[dict]) -> list[dict]:
    """Label each Forge process:
       api         - serves the Forge API: attachable
       ui_only     - listens (web UI) but no API: the user may be using it; never stopped by us
       starting    - API flags set, not listening yet, younger than 10 min
       unresponsive- listens on nothing (stuck/leftover console); safe cleanup candidate after confirmation
    """
    out = []
    for p in procs:
        ports = listening_ports(p["pid"])
        state = "unresponsive"
        api_port = None
        for port in ports:
            if ForgeClient(f"http://127.0.0.1:{port}", timeout=3).health().get("ok"):
                state, api_port = "api", port
                break
        if state != "api" and ports:
            state = "ui_only"
        age = p.get("age_s")
        if state == "unresponsive" and p.get("api_enabled") and age is not None and age < 600:
            state = "starting"
        out.append({**p, "listening_ports": ports, "state": state, "api_port": api_port})
    return out


def extension_flags(root: Path) -> list[str]:
    """ADetailer-Neo downloads ten detector models when Forge starts unless told not to; Wumin installs the four it
    uses itself (checked against their checksums). The flag only exists when that extension is installed."""
    pre = root / "extensions" / "adetailer" / "preload.py"
    try:
        return ["--ad-no-huggingface"] if pre.is_file() and "--ad-no-huggingface" in pre.read_text(encoding="utf-8") else []
    except OSError:
        return []


def find_running(forge_path: str | None = None, extra_ports: list[int] | None = None) -> tuple[ForgeInstance | None, list[dict]]:
    """Return (attachable instance or None, list of Forge processes seen)."""
    rf = _read_runfile()
    if rf and rf.get("pid") and pid_alive(int(rf["pid"])):
        inst = _instance_from(rf["url"], rf["port"], True, int(rf["pid"]), "runfile", " ".join(LAUNCH_FLAGS))
        if inst:
            return inst, forge_processes(forge_path)
    elif rf:
        _clear_runfile()  # stale record from a crashed run
    procs = forge_processes(forge_path)
    actual = [port for p in procs for port in listening_ports(p["pid"])]
    # The configured port comes first: with two Forges running, the one the user pointed the app at wins.
    ports = list(dict.fromkeys((extra_ports or []) + actual + [p["port"] for p in procs] + DEFAULT_PORTS))
    for port in ports:
        if not port_open("127.0.0.1", port):
            continue
        proc = next((p for p in procs if p["port"] == port or port in listening_ports(p["pid"])), None)
        pid = proc["pid"] if proc else None
        cmd = proc["command_line"] if proc else None
        owned = is_engine_signature(cmd)  # adopt an engine-launched Forge even if the run file was lost
        inst = _instance_from(f"http://127.0.0.1:{port}", port, owned, pid,
                              ("adopted" if owned else "process") if proc else "probe", cmd)
        if inst:
            if owned:
                _write_runfile({"pid": pid, "port": port, "url": inst.url, "adopted": True, "started": None})
            return inst, procs
    return None, procs


# The last Forge a full scan found (url, port, owned, pid). The status poll re-checks just that one, cheaply.
_last_seen: dict = {}


def _remember(inst: "ForgeInstance | None") -> None:
    if inst is not None:
        _last_seen.update(url=inst.url, port=inst.port, owned=inst.owned, pid=inst.pid)
    else:
        _last_seen.clear()


class ForgeManager:
    def __init__(self, forge_path: str | None, *, preferred_port: int = 7861, startup_timeout: float = 600.0):
        self.forge_path = forge_path
        self.preferred_port = preferred_port
        self.startup_timeout = startup_timeout

    def status_light(self) -> dict | None:
        """Cheap check for the status poll: no process listing and no helper processes, only a pid check, a TCP
        connect and Forge's own HTTP health. Returns None when something is unclear and the full scan is needed
        (a Forge that is starting or not answering, or an unknown program listening on a Forge port)."""
        rf = _read_runfile()
        cands = []
        if rf and rf.get("pid"):
            cands.append((rf["url"], int(rf["port"]), True, int(rf["pid"]), "runfile"))
        if _last_seen.get("url"):
            cands.append((_last_seen["url"], int(_last_seen["port"]), bool(_last_seen["owned"]), _last_seen.get("pid"), "seen"))
        for url, port, owned, pid, src in cands:
            if pid and not pid_alive(int(pid)):
                continue
            if not port_open("127.0.0.1", port):
                if pid:
                    return None          # alive but not listening: starting or stuck -> full scan decides
                continue
            inst = _instance_from(url, port, owned, pid, src, " ".join(LAUNCH_FLAGS) if owned else None)
            if inst is None:
                return None
            _remember(inst)
            return {"running": True, "instance": inst.to_dict(), "forge_processes": [], "stale_processes": [], "scan": "light"}
        if any(port_open("127.0.0.1", p, 0.15) for p in dict.fromkeys([self.preferred_port] + DEFAULT_PORTS)):
            return None
        _remember(None)
        return {"running": False, "instance": None, "forge_processes": [], "stale_processes": [], "scan": "light"}

    def status(self) -> dict:
        inst, procs = find_running(self.forge_path, [self.preferred_port])
        _remember(inst)
        cls = classify_processes(procs) if (procs and inst is None) else procs
        return {"running": inst is not None, "instance": inst.to_dict() if inst else None,
                "forge_processes": [{k: v for k, v in p.items() if k not in ("command_line", "exe")} for p in cls],
                "stale_processes": [p["pid"] for p in cls if p.get("state") == "unresponsive"]}

    def ensure_running(self, on_log=None) -> ForgeInstance:
        inst, procs = find_running(self.forge_path, [self.preferred_port])
        if inst:
            return inst
        if procs:
            cls = classify_processes(procs)
            starting = [p for p in cls if p["state"] == "starting"]
            if starting:
                # A Forge with the API is still starting: wait for it instead of launching a duplicate.
                return self._wait_for(starting[0]["port"], starting[0]["pid"], owned=False, on_log=on_log)
            ui = [p for p in cls if p["state"] == "ui_only"]
            if ui:
                raise ForgeLaunchError(
                    "Forge is open with its web UI but without the API.",
                    hint="Close that Forge (or restart it with --api) so the engine can attach or start its own.",
                    details={"processes": [{k: p[k] for k in ("pid", "listening_ports")} for p in ui]})
            stuck = [p for p in cls if p["state"] == "unresponsive"]
            if stuck:
                err = ForgeError(
                    f"{len(stuck)} leftover Forge process(es) are running but not responding.",
                    hint="Run 'engine forge cleanup' to review them and stop them after confirmation.",
                    details={"processes": [{k: p.get(k) for k in ("pid", "age_s", "command_line")} for p in stuck]})
                err.code = "forge_stale_process"
                raise err
        return self.launch(on_log=on_log)

    def launch(self, on_log=None) -> ForgeInstance:
        if not self.forge_path:
            raise ForgeNotFound("No Forge Neo installation configured or found.")
        root = Path(self.forge_path)
        py = root / "venv" / "Scripts" / "python.exe"
        if not py.is_file():
            raise ForgeNotFound(f"Forge venv python not found at {py}", hint="Run Forge once normally so it can set up its venv.")
        port = free_port(self.preferred_port, self.preferred_port + 10)
        if port is None:
            raise ForgeLaunchError("No free port for Forge in range", details={"start": self.preferred_port})
        args = [str(py), "launch.py", *LAUNCH_FLAGS, "--port", str(port), *extension_flags(root)]
        env = os.environ.copy()
        env.update({"VIRTUAL_ENV": str(root / "venv"), "SD_WEBUI_RESTART": "tmp/restart", "ERROR_REPORTING": "FALSE",
                    "PATH": str(root / "venv" / "Scripts") + os.pathsep + env.get("PATH", "")})
        env.pop("PYTHONHOME", None)
        # Forge logs each API request to its console. Without UTF-8 output, a request naming a LoRA with Chinese,
        # Japanese or emoji characters fails with HTTP 500 (cp1252 can't encode them). Only this process's settings.
        env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
        with_git(env)
        ensure(logs_dir())
        log_path = logs_dir() / f"forge_{time.strftime('%Y%m%d_%H%M%S')}.log"
        logf = open(log_path, "ab")  # noqa: SIM115 - handed to the child process
        flags = 0
        if IS_WINDOWS:
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x08000000  # CREATE_NO_WINDOW: no console, no browser
        try:
            proc = subprocess.Popen(args, cwd=str(root), env=env, stdout=logf, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, creationflags=flags)
        except OSError as e:
            raise ForgeLaunchError(f"Could not start Forge: {e}") from None
        url = f"http://127.0.0.1:{port}"
        _write_runfile({"pid": proc.pid, "port": port, "url": url, "log": str(log_path),
                        "started": time.time(), "args": " ".join(shlex.quote(a) for a in args[1:])})
        if on_log:
            on_log(f"Launched Forge (pid {proc.pid}) on port {port}; log: {log_path}")
        try:
            return self._wait_for(port, proc.pid, owned=True, on_log=on_log, proc=proc, log_path=log_path)
        except ForgeLaunchError:
            # Never leave an orphan behind: stop what we started, then report.
            if proc.poll() is None:
                kill_tree(proc.pid)
            _clear_runfile()
            raise

    def _wait_for(self, port, pid, owned, on_log=None, proc=None, log_path=None) -> ForgeInstance:
        url = f"http://127.0.0.1:{port}"
        t0 = time.monotonic()
        last_note = 0.0
        while time.monotonic() - t0 < self.startup_timeout:
            if proc is not None and proc.poll() is not None:
                tail = ""
                if log_path:
                    try:
                        tail = Path(log_path).read_text(encoding="utf-8", errors="replace")[-1500:]
                    except OSError:
                        pass
                raise ForgeLaunchError(f"Forge exited during startup (code {proc.returncode})", details={"log_tail": tail})
            if pid and proc is None and not pid_alive(int(pid)):
                raise ForgeLaunchError("The Forge process we were waiting for has exited.")
            if port_open("127.0.0.1", port):
                inst = _instance_from(url, port, owned, pid, "launched" if owned else "process",
                                      " ".join(LAUNCH_FLAGS) if owned else None)
                if inst:
                    if on_log:
                        on_log(f"Forge ready at {url} after {time.monotonic() - t0:.0f}s")
                    return inst
            if on_log and time.monotonic() - last_note > 15:
                on_log(f"Waiting for Forge on port {port}... ({time.monotonic() - t0:.0f}s)")
                last_note = time.monotonic()
            time.sleep(2)
        raise ForgeLaunchError(f"Forge did not become ready within {self.startup_timeout:.0f}s", details={"port": port})

    def stop(self, inst: ForgeInstance | None = None, *, include_user: bool = False) -> dict:
        """Stop Forge if this engine launched it. A user-started Forge is only stopped with include_user=True."""
        if inst is None:
            inst, _ = find_running(self.forge_path, [self.preferred_port])
        rf = _read_runfile()
        if inst is None:
            _clear_runfile()
            return {"stopped": False, "reason": "not running"}
        if not inst.owned and not include_user:
            return {"stopped": False, "reason": "attached to a Forge the user started; leaving it running"}
        client = ForgeClient(inst.url)
        graceful = client.server_stop() if inst.server_stop_enabled else False
        if not graceful and inst.server_stop_enabled is None:
            graceful = client.server_stop()  # flags unknown: try anyway
        pid = inst.pid or (rf or {}).get("pid")
        # Forge's server-stop only acts in web-UI mode; in --nowebui mode we fall back to stopping the process.
        t0 = time.monotonic()
        while pid and pid_alive(int(pid)) and time.monotonic() - t0 < (8 if graceful else 1):
            time.sleep(1)
        forced = False
        if pid and pid_alive(int(pid)):
            forced = kill_tree(int(pid))
        _clear_runfile()
        return {"stopped": True, "graceful": graceful, "forced": forced}

    def find_stale(self) -> list[dict]:
        _, procs = find_running(self.forge_path, [self.preferred_port])
        return [p for p in classify_processes(procs) if p["state"] == "unresponsive"]

    def cleanup_stale(self, *, confirm: bool, pids: list[int] | None = None, include_ui: bool = False) -> dict:
        """Stop leftover Forge processes. By default only ones that listen on nothing.
        include_ui=True (explicit user choice) also covers Forge web-UI instances without the API.
        Each process is re-verified right before stopping; a Forge serving the API is never touched."""
        allowed = {"unresponsive", "ui_only"} if include_ui else {"unresponsive"}
        _, procs = find_running(self.forge_path, [self.preferred_port])
        stale = [p for p in classify_processes(procs) if p["state"] in allowed]
        if pids:
            stale = [p for p in stale if p["pid"] in pids]
        if not confirm:
            return {"stopped": [], "would_stop": stale, "confirmed": False}
        stopped, skipped = [], []
        for p in stale:
            again = classify_processes([p])[0]
            if again["state"] not in allowed or not pid_alive(int(p["pid"])):
                skipped.append({"pid": p["pid"], "reason": f"state changed to {again['state']}"})
                continue
            ok = kill_tree(int(p["pid"]))
            (stopped if ok else skipped).append({"pid": p["pid"], **({} if ok else {"reason": "taskkill failed"})})
        return {"stopped": stopped, "skipped": skipped, "confirmed": True}
