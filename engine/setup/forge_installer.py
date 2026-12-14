"""Installs Forge Neo for someone who doesn't have it, the way its README describes, without asking them to install
Git or Python themselves:

  1. tools     Git and uv: portable copies in Wumin's data folder (downloaded once); the computer's own copies only
               when a download isn't possible, so a developer's tools never decide how Forge is set up
  2. clone     git clone --branch neo https://github.com/Haoming02/sd-webui-forge-classic <folder>
  3. python    uv venv venv --python 3.13 --seed   (uv fetches its own Python 3.13; nothing system-wide changes)
  4. packages  venv python launch.py --exit        (Forge installs PyTorch and its requirements, then exits)
  5. adetailer ADetailer-Neo (Haoming02's ADetailer for Forge Neo) into extensions\adetailer at a pinned commit,
               its packages installed by Forge itself (launch.py --exit runs extension installers), and the four
               face and hand detector models downloaded into models\adetailer and checked against their checksums
  6. verify    Wumin points at the folder, starts Forge, checks Forge loaded ADetailer, then stops it again

Every phase checks whether it is already done, so an interrupted install continues where it stopped (after closing
Wumin or restarting Windows). Nothing outside the chosen folder and Wumin's data folder is written. An existing
folder that isn't Wumin's unfinished install is never touched.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from engine.config import store
from engine.paths import data_dir, ensure, logs_dir

REPO = "https://github.com/Haoming02/sd-webui-forge-classic"
BRANCH = "neo"
PHASES = ("tools", "clone", "python", "packages", "adetailer", "verify")
PHASE_LABELS = {"tools": "Getting the install tools (Git and uv)", "clone": "Downloading Forge Neo",
                "python": "Setting up Python 3.13 for Forge", "packages": "Installing PyTorch and Forge's packages",
                "adetailer": "Adding Face & Hands support (ADetailer)",
                "verify": "Starting Forge to check it works"}
MARKER = ".wumin-install.json"
MIN_FREE = 20 * 1024**3
IS_WINDOWS = sys.platform == "win32"
UV_ZIP = "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"
GIT_RELEASE_API = "https://api.github.com/repos/git-for-windows/git/releases/latest"
UA = "Wumin/1.0 (+local desktop app)"
# ADetailer for Forge Neo (the original Bing-su/adetailer isn't made for Neo). Pinned, so every install is the same.
ADETAILER_REPO = "https://github.com/Haoming02/ADetailer-Neo"
ADETAILER_COMMIT = "af228eba7a3f3691a25bcd1fc94aa95e600dd3e6"
# ADetailer-Neo builds its "separate checkpoint" dropdown from webui_info.checkpoints_list[0]. On a fresh Forge with
# no checkpoint yet that list is empty, the extension's ui() raises IndexError, and Forge then skips its controls:
# ADetailer isn't listed in /sdapi/v1/script-info and can't take API arguments until Forge restarts with a model.
# The pinned commit is upstream's latest; the open upstream PR #8 ("Fix IndexError when checkpoints_list or
# vae_list is empty") guards the same line but targets older code, so Wumin applies the equivalent one-line guard.
# Drop this once upstream merges a fix and ADETAILER_COMMIT moves past it.
ADETAILER_PATCH = ("lib_adetailer/ui.py", "value=webui_info.checkpoints_list[0],",
                   "value=webui_info.checkpoints_list[0] if webui_info.checkpoints_list else None,  # Wumin: no checkpoint yet")
DETECTOR_REPO = "Bingsu/adetailer"
DETECTORS = ("face_yolov8n.pt", "face_yolov8s.pt", "hand_yolov8n.pt", "hand_yolov8s.pt")
_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


def _sha256(path: Path) -> str:
    import hashlib  # noqa: PLC0415
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class InstallError(Exception):
    def __init__(self, message: str, *, hint: str | None = None):
        super().__init__(message)
        self.message, self.hint = message, hint


def tools_dir() -> Path:
    return data_dir() / "tools"


def state_path() -> Path:
    return data_dir() / "setup" / "forge_install.json"


def default_target() -> str:
    # A short, space-free folder of its own: Forge's Python packages and its models live here (tens of GB), so it is
    # kept apart from Wumin's program folder (replaced on every update) and from Wumin's data folder.
    return r"C:\Wumin\Forge-Neo" if IS_WINDOWS else str(Path.home() / "Wumin" / "Forge-Neo")


MANAGED_LIST = "managed_forge.txt"


def remember_managed(target: Path) -> None:
    """Record a Forge folder Wumin installed, so the uninstaller's full cleanup can find it (it only ever deletes a
    listed folder that still holds Wumin's marker). One path per line, no duplicates."""
    f = data_dir() / MANAGED_LIST
    lines = [l for l in f.read_text(encoding="utf-8").splitlines() if l.strip()] if f.exists() else []
    if str(target) not in lines:
        ensure(data_dir())
        f.write_text("\r\n".join(lines + [str(target)]) + "\r\n", encoding="utf-8", newline="")


def venv_python(target: Path) -> Path:
    return target / "venv" / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


class ForgeInstaller:
    """One install at a time. Progress is saved to disk and pushed to the app as 'setup_forge' events."""

    def __init__(self, svc, broadcast=lambda ev: None, *, run=None, fetch=None, which=None, detector_hashes=None):
        self.svc = svc
        self.broadcast = broadcast
        self._run_cmd = run or self._run_process
        self._fetch = fetch or self._download
        self._which = which or shutil.which
        self._hashes = detector_hashes or self._detector_hashes
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None
        self.state = self._load()
        if self.state.get("status") == "running":          # Wumin closed mid-install: resumable, not running
            self.state.update(status="interrupted", message="Stopped when Wumin closed. You can continue.")
            self._save()

    # ---- state -------------------------------------------------------------------------------------------------
    def _load(self) -> dict:
        d = store.read_json(state_path())
        return d if d.get("target") else {"status": "idle"}

    def _save(self) -> None:
        ensure(state_path().parent)
        store.atomic_write_json(state_path(), self.state)

    def _set(self, **kw) -> None:
        self.state.update(kw, updated=time.time())
        self._save()
        self.broadcast({"type": "setup_forge", **self.public()})

    def public(self) -> dict:
        s = dict(self.state)
        s["phases"] = [{"id": p, "label": PHASE_LABELS[p], "done": p in (s.get("done") or [])} for p in PHASES]
        s["running"] = bool(self._thread and self._thread.is_alive())
        return s

    # ---- control -------------------------------------------------------------------------------------------------
    def check_target(self, target: str) -> dict:
        """Can Wumin install into this folder? Read-only."""
        p = Path(target).expanduser()
        if not p.is_absolute():
            return {"ok": False, "why": "Choose a full folder path, like D:\\Wumin\\Forge."}
        if p.exists() and any(p.iterdir()) and not (p / MARKER).exists():
            return {"ok": False, "why": "That folder already has files in it. Choose a new or empty folder."}
        probe = p
        while not probe.exists():
            probe = probe.parent
        free = shutil.disk_usage(probe).free
        ok = free >= MIN_FREE
        return {"ok": ok, "free_bytes": free, "needs_bytes": MIN_FREE, "resume": (p / MARKER).exists(),
                "why": None if ok else f"Forge needs about 20 GB free on that drive; {free / 1024**3:.0f} GB is free."}

    def start(self, target: str) -> dict:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return self.public()
            chk = self.check_target(target)
            if not chk["ok"]:
                raise InstallError(chk["why"])
            same = self.state.get("target") and os.path.normcase(self.state["target"]) == os.path.normcase(target)
            done = list(self.state.get("done") or []) if same else []
            return self._begin(target, done, only=None)

    def add_adetailer(self, target: str) -> dict:
        """Face & Hands for a Forge Neo that is already set up (installed by an older Wumin, or the user's own)."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return self.public()
            from engine.forge.install import inspect  # noqa: PLC0415
            inst = inspect(target)
            if not (inst.is_neo and inst.venv_python):
                raise InstallError("Face & Hands can only be added to a Forge Neo that is set up.")
            return self._begin(target, [p for p in PHASES if p not in ("tools", "adetailer", "verify")],
                               only=("tools", "adetailer", "verify"))

    def _begin(self, target: str, done: list[str], only) -> dict:
        if True:  # called with self._lock held
            self.state = {"target": str(Path(target)), "status": "running", "done": done, "started": time.time(),
                          "only": list(only) if only else None,
                          "phase": None, "message": "Starting…", "error": None, "hint": None,
                          "log": str(ensure(logs_dir()) / f"forge_install_{time.strftime('%Y%m%d_%H%M%S')}.log")}
            self._cancel.clear()
            self._save()
            self._thread = threading.Thread(target=self._main, name="forge-install", daemon=True)
            self._thread.start()
            return self.public()

    def cancel(self) -> dict:
        self._cancel.set()
        p = self._proc
        if p and p.poll() is None:
            from engine.util.proc import kill_tree  # noqa: PLC0415
            kill_tree(p.pid)
        return self.public()

    # ---- the work -------------------------------------------------------------------------------------------------
    def _main(self) -> None:
        target = Path(self.state["target"])
        try:
            ensure(target)
            if not self.state.get("only") and not (target / MARKER).exists() and not any(target.iterdir()):
                (target / MARKER).write_text(json.dumps({"by": "wumin", "started": self.state["started"]}), encoding="utf-8")
            if (target / MARKER).exists():
                remember_managed(target)
            for ph in PHASES:
                if self.state.get("only") and ph not in self.state["only"]:
                    continue
                # finding the tools is quick and always repeated, so a continued install knows where they are
                if ph in self.state["done"] and ph != "tools":
                    continue
                if self._cancel.is_set():
                    raise InstallError("Install stopped. You can continue it later.")
                self._set(phase=ph, message=PHASE_LABELS[ph] + "…")
                getattr(self, "_phase_" + ph)(target)
                if ph not in self.state["done"]:
                    self._set(done=[*self.state["done"], ph])
            self._set(status="done", phase=None, message="Forge Neo is installed and working.", finished=time.time())
        except InstallError as e:
            self._set(status="cancelled" if self._cancel.is_set() else "failed", message=e.message, error=e.message, hint=e.hint)
        except Exception as e:  # noqa: BLE001 - reported to the user, with the log path
            self._set(status="failed", message="The install stopped unexpectedly.", error=f"{type(e).__name__}: {e}",
                      hint="The install log has the details. Continuing usually picks up where it stopped.")

    def _log(self, line: str) -> None:
        if not self.state.get("log"):
            return
        try:
            with open(self.state["log"], "a", encoding="utf-8") as f:
                f.write(line.rstrip() + "\n")
        except OSError:
            pass

    def _phase_tools(self, target: Path) -> None:
        self.state["git"] = self._tool("git", self._get_git)
        self.state["uv"] = self._tool("uv", self._get_uv)
        self._save()

    def _tool(self, name: str, getter) -> str:
        local = tools_dir() / name / (f"{name}.exe" if IS_WINDOWS else name)
        if name == "git":
            local = tools_dir() / "mingit" / "cmd" / ("git.exe" if IS_WINDOWS else "git")
        if local.is_file():
            self._log(f"using Wumin's portable {name} at {local}")
            return str(local)
        self._set(message=f"Downloading a portable copy of {'Git' if name == 'git' else 'uv'}…")
        try:
            return getter()
        except Exception as e:  # noqa: BLE001  (offline, GitHub rate limit): fall back to the computer's own copy
            found = self._which(name)
            if found:
                self._log(f"portable {name} unavailable ({e}); using {found}")
                return found
            raise

    def _get_uv(self) -> str:
        zp = ensure(tools_dir()) / "uv.zip"
        self._fetch(UV_ZIP, zp)
        dest = ensure(tools_dir() / "uv")
        with zipfile.ZipFile(zp) as z:
            for n in z.namelist():
                if n.lower().endswith(("uv.exe", "uvx.exe")):
                    (dest / Path(n).name).write_bytes(z.read(n))
        zp.unlink(missing_ok=True)
        exe = dest / "uv.exe"
        if not exe.is_file():
            raise InstallError("The uv download didn't contain uv.exe.")
        return str(exe)

    def _get_git(self) -> str:
        req = urllib.request.Request(GIT_RELEASE_API, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            rel = json.loads(r.read())
        asset = next((a for a in rel.get("assets", []) if a["name"].startswith("MinGit-") and a["name"].endswith("-64-bit.zip")
                      and "busybox" not in a["name"]), None)
        if not asset:
            raise InstallError("Couldn't find a portable Git to download.", hint="Install Git for Windows, then continue.")
        zp = ensure(tools_dir()) / asset["name"]
        self._fetch(asset["browser_download_url"], zp)
        dest = tools_dir() / "mingit"
        shutil.rmtree(dest, ignore_errors=True)
        with zipfile.ZipFile(zp) as z:
            z.extractall(dest)
        zp.unlink(missing_ok=True)
        exe = dest / "cmd" / "git.exe"
        if not exe.is_file():
            raise InstallError("The portable Git download looks incomplete.")
        return str(exe)

    def _phase_clone(self, target: Path) -> None:
        from engine.forge.install import looks_like_forge  # noqa: PLC0415
        if looks_like_forge(target) and (target / ".git").is_dir():
            return
        tmp = target / "_clone"
        shutil.rmtree(tmp, ignore_errors=True)
        self._cmd([self.state["git"], "clone", "--branch", BRANCH, "--single-branch", "--depth", "1", "--progress", REPO,
                   str(tmp)], cwd=target, what="Downloading Forge Neo")
        for item in tmp.iterdir():                       # move into the folder (which already holds our marker)
            shutil.move(str(item), str(target / item.name))
        tmp.rmdir()
        if not looks_like_forge(target):
            raise InstallError("The download finished, but it doesn't look like Forge Neo.")

    def _phase_python(self, target: Path) -> None:
        if venv_python(target).is_file():
            return
        env = {"UV_PYTHON_INSTALL_DIR": str(ensure(tools_dir() / "python"))}
        self._cmd([self.state["uv"], "venv", "venv", "--python", "3.13", "--seed"], cwd=target, env=env,
                  what="Setting up Python 3.13")
        if not venv_python(target).is_file():
            raise InstallError("Python was set up, but Forge's environment is missing its python.")

    def _phase_packages(self, target: Path) -> None:
        py = venv_python(target)
        self._cmd([str(py), "launch.py", "--exit"], cwd=target, env=self._forge_env(target),
                  what="Installing Forge's packages", timeout=3 * 3600)

    def _phase_adetailer(self, target: Path) -> None:
        ext = target / "extensions" / "adetailer"
        if not (ext / "scripts" / "adetailer.py").is_file():
            tmp = target / "extensions" / "_adetailer_download"
            shutil.rmtree(tmp, ignore_errors=True)
            ensure(tmp)
            git = self.state["git"]
            self._set(message="Downloading ADetailer for Forge Neo…")
            self._cmd([git, "init", "-q"], cwd=tmp, what="Preparing the ADetailer download")
            self._cmd([git, "fetch", "--depth", "1", ADETAILER_REPO, ADETAILER_COMMIT], cwd=tmp,
                      what="Downloading ADetailer")
            self._cmd([git, "checkout", "-q", "FETCH_HEAD"], cwd=tmp, what="Unpacking ADetailer")
            if not (tmp / "scripts" / "adetailer.py").is_file():
                raise InstallError("The ADetailer download looks incomplete.",
                                   hint="Check your internet connection, then choose Continue.")
            shutil.rmtree(ext, ignore_errors=True)
            os.replace(tmp, ext)
        self._patch_adetailer(ext)       # also fixes an extension that an earlier Wumin installed unpatched
        # Forge installs an extension's packages itself (its install.py: ultralytics and mediapipe)
        py = venv_python(target)
        if self._run_cmd([str(py), "-c", "import ultralytics, mediapipe"], cwd=target, env=self._forge_env(target),
                         timeout=300, on_line=self._log) != 0:
            self._set(message="Installing ADetailer's packages…")
            self._cmd([str(py), "launch.py", "--exit"], cwd=target, env=self._forge_env(target),
                      what="Installing ADetailer's packages", timeout=3600)
            if self._run_cmd([str(py), "-c", "import ultralytics, mediapipe"], cwd=target, env=self._forge_env(target),
                             timeout=300, on_line=self._log) != 0:
                raise InstallError("ADetailer's packages didn't install.",
                                   hint=f"Choose Continue to try again. The install log is at {self.state['log']}.")
        self._get_detectors(target / "models" / "adetailer")

    def _patch_adetailer(self, ext: Path) -> None:
        """Apply ADETAILER_PATCH (see there). Refuses, rather than guessing, if the code isn't the pinned version's."""
        rel, old, new = ADETAILER_PATCH
        f = ext / rel
        text = f.read_text(encoding="utf-8") if f.is_file() else ""
        if new in text:
            return
        if text.count(old) != 1:
            raise InstallError("ADetailer's files aren't the version Wumin installs, so Wumin can't make it work "
                               "before a model is downloaded.",
                               hint=f"Delete the folder {ext} and choose Continue to download it again.")
        f.write_text(text.replace(old, new), encoding="utf-8")
        self._log(f"Patched {rel}: ADetailer's controls load even before a checkpoint is installed")

    def _get_detectors(self, folder: Path) -> None:
        """The face and hand detectors Wumin uses, checked against the SHA-256 Hugging Face lists for each file."""
        ensure(folder)
        want = self._hashes()
        for i, name in enumerate(DETECTORS, 1):
            dest = folder / name
            if dest.is_file() and (not want.get(name) or _sha256(dest) == want[name]):
                continue
            self._set(message=f"Downloading detector models ({i} of {len(DETECTORS)})…")
            self._fetch(f"https://huggingface.co/{DETECTOR_REPO}/resolve/main/{name}", dest)
            got = _sha256(dest)
            if want.get(name) and got != want[name]:
                dest.unlink(missing_ok=True)
                raise InstallError(f"The detector model {name} didn't match its checksum.",
                                   hint="Choose Continue to download it again.")
            self._log(f"{name}: {dest.stat().st_size} bytes, sha256 {got}")

    def _detector_hashes(self) -> dict:
        url = f"https://huggingface.co/api/models/{DETECTOR_REPO}?blobs=true"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                info = json.loads(r.read())
        except Exception as e:  # noqa: BLE001
            raise InstallError("Couldn't reach Hugging Face for the detector models.",
                               hint="Check your internet connection, then choose Continue.") from e
        out = {}
        for sib in info.get("siblings") or []:
            sha = ((sib.get("lfs") or {}).get("sha256") or "").lower()
            if sib.get("rfilename") in DETECTORS and sha:
                out[sib["rfilename"]] = sha
        if set(out) != set(DETECTORS):
            raise InstallError("Hugging Face didn't list the detector models Wumin expects.",
                               hint="Choose Continue to try again later.")
        return out

    def _forge_env(self, target: Path) -> dict:
        py = venv_python(target)
        return {"VIRTUAL_ENV": str(target / "venv"), "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
                "PATH": str(py.parent) + os.pathsep + str(Path(self.state["uv"]).parent) + os.pathsep
                        + os.environ.get("PATH", ""), "ERROR_REPORTING": "FALSE"}

    def _phase_verify(self, target: Path) -> None:
        from engine.forge.process import find_running  # noqa: PLC0415
        running, _ = find_running(None, [])
        if running and running.owned and self.state.get("only"):
            self.svc.forge_manager().stop(running)       # Wumin's own Forge loads new extensions only when it starts
            running = None
        if running:
            # Attaching to that one would "prove" nothing about the new install, and it isn't ours to stop.
            raise InstallError("Forge Neo is installed, but another Forge is running, so Wumin can't test the new one yet.",
                               hint="Close the other Forge (or Wumin's own, from Settings → Engines), then choose Continue.")
        self.svc.update_app_settings({"forge": {"path": str(target)}})
        mgr = self.svc.forge_manager()
        inst = mgr.launch(on_log=self._log)            # a fresh process from the new folder, nothing else
        try:
            from engine.forge.client import ForgeClient  # noqa: PLC0415
            c = ForgeClient(inst.url)
            c.samplers()
            self._check_adetailer(target, c)
        finally:
            if inst.owned:
                mgr.stop(inst)

    def _check_adetailer(self, target: Path, c) -> None:
        """Face & Hands, one check at a time, so a failure names the part that failed (all recorded in state["checks"]).
        Having no checkpoint yet is not a failure: ADetailer's controls load without one (see ADETAILER_PATCH)."""
        from engine.forge.process import _read_runfile  # noqa: PLC0415
        checks: dict = {}
        self.state["checks"] = checks
        ext = target / "extensions" / "adetailer"
        checks["extension_installed"] = (ext / "scripts" / "adetailer.py").is_file()
        cap = self.svc.refine_capability()
        checks["detectors_installed"] = bool(cap.get("faces") and cap.get("hands"))
        log = ""
        try:
            lp = (_read_runfile() or {}).get("log")
            log = Path(lp).read_text(encoding="utf-8", errors="replace") if lp else ""
        except OSError:
            pass
        checks["extension_initialized"] = "[ADetailer]: Initialized" in log if log else None
        scripts = [x.lower() for x in c.alwayson_scripts()]
        checks["forge_recognizes"] = "adetailer" in scripts
        # Forge reports a failed ui() as "Error calling: …adetailer.py/ui", then the traceback
        at = re.search(r"Error calling: [^\r\n]*adetailer[^\r\n]*/ui", log)
        exc = re.search(r"^\s*(\w+(?:Error|Exception): [^\r\n]*)", log[at.end():at.end() + 4000], re.M) if at else None
        checks["ui_initialized"] = checks["forge_recognizes"] and not at
        self._log("Face & Hands checks: " + ", ".join(f"{k}={v}" for k, v in checks.items()))
        if not checks["extension_installed"]:
            raise InstallError("The ADetailer extension isn't in Forge's extensions folder.",
                               hint="Choose Continue to download it again.")
        if not cap.get("available"):
            raise InstallError(f"Face & Hands isn't ready: {cap.get('reason')}",
                               hint="Choose Continue to download what's missing.")
        if not checks["detectors_installed"]:
            raise InstallError("A face or hand detector model is missing.",
                               hint="Choose Continue to download what's missing.")
        if checks["extension_initialized"] is False:
            raise InstallError("Forge started, but ADetailer didn't initialize, so Face & Hands won't work.",
                               hint=f"Choose Continue to try again. The Forge log is in Wumin's logs folder; "
                                    f"the install log is at {self.state['log']}.")
        if not checks["forge_recognizes"] and not at:
            raise InstallError("Forge started, but it didn't load ADetailer, so Face & Hands won't work.",
                               hint=f"Choose Continue to try again. The Forge log is in Wumin's logs folder; "
                                    f"the install log is at {self.state['log']}.")
        if not checks["ui_initialized"]:
            why = f" ({exc.group(1)})" if exc else ""
            raise InstallError(f"ADetailer loaded, but Forge couldn't set up its controls{why}, so Face & Hands "
                               f"can't be used yet.",
                               hint=f"Choose Continue to try again. The Forge log is in Wumin's logs folder; "
                                    f"the install log is at {self.state['log']}.")

    # ---- helpers ---------------------------------------------------------------------------------------------------
    def _cmd(self, args: list[str], *, cwd: Path, what: str, env: dict | None = None, timeout: float = 3600) -> None:
        self._log("$ " + " ".join(args))
        rc = self._run_cmd(args, cwd=cwd, env=env, timeout=timeout, on_line=self._line)
        if self._cancel.is_set():
            raise InstallError("Install stopped. You can continue it later.")
        if rc != 0:
            raise InstallError(f"{what} failed (exit code {rc}).",
                               hint="Check your internet connection and free disk space, then choose Continue. "
                                    f"The install log is at {self.state['log']}.")

    def _line(self, line: str) -> None:
        self._log(line)
        s = line.strip()
        if s and not s.startswith(("[", "  ")) and len(s) < 200:
            self.state["detail"] = s
            now = time.time()
            if now - self.state.get("_last_emit", 0) > 1.0:
                self.state["_last_emit"] = now
                self.broadcast({"type": "setup_forge", **self.public()})

    def _run_process(self, args, *, cwd, env, timeout, on_line) -> int:
        full_env = os.environ.copy()
        # download caches stay in Wumin's data folder (PyTorch alone is ~3 GB), not in the user's profile
        full_env.update({"PIP_CACHE_DIR": str(ensure(tools_dir() / "cache" / "pip")),
                         "UV_CACHE_DIR": str(ensure(tools_dir() / "cache" / "uv"))})
        full_env.update(env or {})
        full_env.pop("PYTHONHOME", None)
        self._proc = subprocess.Popen(args, cwd=str(cwd), env=full_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
        t0 = time.monotonic()
        buf = b""
        while True:
            chunk = self._proc.stdout.read1(4096) if hasattr(self._proc.stdout, "read1") else self._proc.stdout.read(4096)
            if not chunk:
                break
            buf += chunk
            *lines, buf = buf.replace(b"\r", b"\n").split(b"\n")
            for ln in lines:
                on_line(ln.decode("utf-8", "replace"))
            if time.monotonic() - t0 > timeout:
                self._proc.kill()
                raise InstallError("This step took too long and was stopped.")
        return self._proc.wait()

    def _download(self, url: str, dest: Path) -> None:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        tmp = dest.with_suffix(dest.suffix + ".part")
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f, 1024 * 1024)
        os.replace(tmp, dest)
