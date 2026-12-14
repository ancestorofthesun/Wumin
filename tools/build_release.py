"""Build the Windows release installer: dist\\WuminSetup.exe.

    python tools\\build_release.py            # runtime + app + installer + content audit
    python tools\\build_release.py --runtime  # only assemble app\\src-tauri\\resources\\runtime

Steps
1. Python runtime: the official Windows "embeddable" Python from python.org (stdlib only; Wumin's engine needs no
   third-party package). The exact version and its SHA-256 are pinned in tools\\python_runtime.lock.json; the first
   build records them, every later build refuses a file that doesn't match.
2. Engine: a copy of engine\\ (source only: no __pycache__, no data), precompiled with the bundled Python so the
   installed program folder never gets written to at run time.
3. App: `tauri build` (NSIS, per-user install, no admin prompt), then dist\\WuminSetup.exe.
4. Audit: tools\\audit_release.py checks the runtime folder for personal data and development files.

Nothing here reads the user's Forge folders, LoRAs or data\\ folder.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
TAURI = APP / "src-tauri"
RUNTIME = TAURI / "resources" / "runtime"
CACHE = ROOT / "build" / "cache"
DIST = ROOT / "dist"
LOCK = ROOT / "tools" / "python_runtime.lock.json"
CANDIDATES = [f"3.13.{n}" for n in range(20, 8, -1)]   # newest 3.13 that still has an embeddable build
EXCLUDE_DIRS = {"__pycache__", ".pytest_cache"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".log", ".sqlite3", ".bak"}


def log(msg: str) -> None:
    print(f"[build] {msg}", flush=True)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(url: str, dest: Path) -> bool:
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Wumin-build"})
        with urllib.request.urlopen(req, timeout=60) as r, tmp.open("wb") as f:
            shutil.copyfileobj(r, f)
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        log(f"  not available: {url} ({e.__class__.__name__})")
        return False
    tmp.replace(dest)
    return True


def python_zip() -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    lock = json.loads(LOCK.read_text()) if LOCK.exists() else None
    versions = [lock["version"]] if lock else CANDIDATES
    for v in versions:
        name = f"python-{v}-embed-amd64.zip"
        dest = CACHE / name
        if not dest.exists() and not fetch(f"https://www.python.org/ftp/python/{v}/{name}", dest):
            continue
        digest = sha256(dest)
        if lock and digest != lock["sha256"]:
            dest.unlink()
            sys.exit(f"{name}: SHA-256 {digest} doesn't match the pinned {lock['sha256']}. Refusing to build.")
        if not lock:
            LOCK.write_text(json.dumps({"version": v, "file": name, "sha256": digest,
                                        "source": f"https://www.python.org/ftp/python/{v}/{name}"}, indent=2) + "\n")
            log(f"pinned Python {v} ({digest})")
        log(f"Python runtime: {name} {digest[:16]}…")
        return dest
    sys.exit("No embeddable Python 3.13 could be downloaded from python.org.")


def copy_engine(dst: Path) -> int:
    n = 0
    src = ROOT / "engine"
    for p in src.rglob("*"):
        rel = p.relative_to(src)
        if any(part in EXCLUDE_DIRS for part in rel.parts) or p.suffix in EXCLUDE_SUFFIXES or p.is_dir():
            continue
        out = dst / "engine" / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, out)
        n += 1
    return n


def assemble_runtime() -> None:
    zp = python_zip()
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    py_dir = RUNTIME / "python"
    py_dir.mkdir(parents=True)
    with zipfile.ZipFile(zp) as z:
        z.extractall(py_dir)
    # The ._pth file decides sys.path for the embeddable Python (environment variables are ignored). Add the runtime
    # folder itself, so `python -m engine` finds runtime\engine wherever Wumin is installed.
    pth = next(py_dir.glob("python3*._pth"))
    lines = [ln for ln in pth.read_text().splitlines() if ln.strip()]
    if ".." not in lines:
        lines.insert(1, "..")
    pth.write_text("\n".join(lines) + "\n")
    n = copy_engine(RUNTIME)
    log(f"engine: {n} files")
    pyexe = py_dir / "python.exe"
    # -s/-p: tracebacks name "wumin\engine\..." instead of this build folder; unchecked-hash: the files stay valid
    # whatever timestamps the installer gives them, so Python never rewrites them in the program folder.
    r = subprocess.run([str(pyexe), "-I", "-m", "compileall", "-q", "-j", "0", "-s", str(RUNTIME), "-p", "wumin",
                        "--invalidation-mode", "unchecked-hash", str(RUNTIME / "engine")])
    if r.returncode:
        sys.exit("compileall failed")
    # smoke: the bundled Python imports the engine with nothing from the developer's environment
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    env["PATH"] = os.environ.get("SystemRoot", r"C:\Windows") + r"\System32"
    r = subprocess.run([str(pyexe), "-I", "-c", "import engine, sqlite3, ssl, ctypes, zlib; print(engine.__version__)"],
                       cwd=str(RUNTIME.parent.parent), env=env, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"bundled Python can't import the engine:\n{r.stderr}")
    log(f"bundled runtime imports engine {r.stdout.strip()}")


def npm(*args: str) -> None:
    cmd = ["npm.cmd" if os.name == "nt" else "npm", *args]
    log(" ".join(cmd))
    r = subprocess.run(cmd, cwd=str(APP))
    if r.returncode:
        sys.exit(f"{' '.join(cmd)} failed ({r.returncode})")


def build_installer() -> Path:
    npm("run", "tauri", "--", "build", "--bundles", "nsis")
    conf = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
    out = TAURI / "target" / "release" / "bundle" / "nsis" / f"Wumin_{conf['version']}_x64-setup.exe"
    if not out.exists():
        sys.exit(f"installer not found: {out}")
    DIST.mkdir(exist_ok=True)
    final = DIST / "WuminSetup.exe"
    shutil.copy2(out, final)
    log(f"{final}  {final.stat().st_size} bytes  sha256 {sha256(final)}")
    return final


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runtime", action="store_true", help="only assemble the bundled runtime")
    ap.add_argument("--probe", action="store_true", help="development probe build: report audit problems, keep going")
    a = ap.parse_args()
    assemble_runtime()
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "audit_release.py"), "--runtime", str(RUNTIME)])
    if r.returncode and not a.probe:
        sys.exit("release audit failed")
    if a.runtime:
        return
    build_installer()


if __name__ == "__main__":
    main()
