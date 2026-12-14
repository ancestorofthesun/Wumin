"""Developer tool detection (versions + paths). Read-only probes only."""

from __future__ import annotations

import glob
import json
import os
import re
import sys

from engine.paths import home
from engine.util.proc import IS_WINDOWS, run, which


def _version(cmd: list[str]) -> dict:
    exe = which(cmd[0], _extra_dirs())
    if not exe:
        return {"found": False}
    rc, out, err = run([exe] + cmd[1:])
    text = (out or err).splitlines()[0] if (out or err) else ""
    return {"found": rc == 0, "path": exe, "version": text.strip(), **({"error": err} if rc != 0 else {})}


def _extra_dirs() -> list[str]:
    h = str(home())
    return [os.path.join(h, ".local", "bin"), os.path.join(h, ".cargo", "bin"),
            r"C:\Program Files\Git\cmd", r"C:\Program Files\nodejs"]


def python_installs() -> dict:
    """All Python interpreters we can find, without importing or modifying any of them."""
    found: dict[str, dict] = {}

    def add(path: str, source: str):
        if not path or not os.path.isfile(path):
            return
        key = os.path.normcase(os.path.abspath(path))
        if key in found:
            found[key]["sources"].append(source)
            return
        rc, out, err = run([path, "--version"], timeout=10)
        found[key] = {"path": path, "version": (out or err).replace("Python ", "").strip(), "sources": [source]}

    rc, out, _ = run(["py", "-0p"], timeout=10)
    if rc == 0:
        for line in out.splitlines():
            m = re.search(r"([A-Za-z]:\\.+?python[w]?\.exe)", line, re.I)
            if m:
                add(m.group(1).strip(), "py launcher")
    if IS_WINDOWS:
        for p in glob.glob(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python", "Python3*", "python.exe")):
            add(p, "user install")
        for p in glob.glob(r"C:\Program Files\Python3*\python.exe"):
            add(p, "system install")
        for p in (os.path.join(str(home()), "miniconda3", "python.exe"), os.path.join(str(home()), "anaconda3", "python.exe")):
            add(p, "conda base")
        rc, out, _ = run(["where", "python"], timeout=10)
        if rc == 0:
            for line in out.splitlines():
                if "WindowsApps" not in line:
                    add(line.strip(), "PATH")
    add(sys.executable, "running engine")
    return {"interpreters": list(found.values()), "engine_python": {"path": sys.executable, "version": sys.version.split()[0]}}


def visual_studio() -> dict:
    vswhere = r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe"
    if not os.path.isfile(vswhere):
        return {"found": False, "note": "vswhere.exe not present"}
    rc, out, err = run([vswhere, "-all", "-products", "*", "-format", "json", "-utf8"], timeout=20)
    if rc != 0:
        return {"found": False, "error": err}
    try:
        items = json.loads(out)
    except ValueError:
        return {"found": False, "error": "unparseable vswhere output"}
    insts = []
    for it in items:
        insts.append({"name": it.get("displayName"), "version": it.get("installationVersion"),
                      "path": it.get("installationPath")})
    # Is the MSVC C++ toolset (needed by Rust/Tauri) present?
    rc2, out2, _ = run([vswhere, "-all", "-products", "*", "-requires",
                        "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"], timeout=20)
    return {"found": bool(insts), "installations": insts, "msvc_x64_toolset": bool(rc2 == 0 and out2.strip())}


def webview2() -> dict:
    if not IS_WINDOWS:
        return {"found": False, "note": "not Windows"}
    import winreg  # noqa: PLC0415

    guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    keys = [
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{guid}"),
    ]
    for root, sub in keys:
        try:
            with winreg.OpenKey(root, sub) as k:
                ver, _ = winreg.QueryValueEx(k, "pv")
                if ver and ver != "0.0.0.0":
                    return {"found": True, "version": ver, "registry": sub}
        except OSError:
            continue
    return {"found": False}


def dev_tools() -> dict:
    return {
        "git": _version(["git", "--version"]),
        "node": _version(["node", "--version"]),
        "npm": _version(["npm", "--version"]),
        "uv": _version(["uv", "--version"]),
        "rustc": _version(["rustc", "--version"]),
        "cargo": _version(["cargo", "--version"]),
        "python": python_installs(),
        "visual_studio": visual_studio(),
        "webview2": webview2(),
    }
