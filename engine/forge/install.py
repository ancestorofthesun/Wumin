"""Locate and describe Forge Neo installations. Read-only: never writes into the Forge folder."""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from engine.paths import home
from engine.util.proc import run

COMMON_ROOTS = [r"C:\Wumin", r"D:\Wumin", r"C:\AI", r"C:\StabilityMatrix\Data\Packages", r"C:\Program Files", "C:\\", r"D:\AI", "D:\\"]
DIR_HINTS = ("forge", "webui")


@dataclass
class ForgeInstall:
    path: str
    is_neo: bool
    remote: str | None = None
    branch: str | None = None
    commit: str | None = None
    version: str | None = None
    venv_python: str | None = None
    venv_python_version: str | None = None
    launcher_args: str | None = None
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def looks_like_forge(path: Path) -> bool:
    return (path / "launch.py").is_file() and (path / "modules_forge").is_dir()


def inspect(path: str | Path) -> ForgeInstall:
    p = Path(path)
    inst = ForgeInstall(path=str(p), is_neo=False)
    git = p / ".git"
    cfg = _read(git / "config")
    m = re.search(r'\[remote "origin"\][^\[]*?url\s*=\s*(\S+)', cfg)
    inst.remote = m.group(1) if m else None
    head = _read(git / "HEAD").strip()
    if head.startswith("ref:"):
        inst.branch = head.split("/")[-1]
        ref = git / head[5:].strip()
        inst.commit = _read(ref).strip()[:12] or None
        if not inst.commit:
            packed = _read(git / "packed-refs")
            m2 = re.search(rf"^([0-9a-f]{{40}}) {re.escape(head[5:].strip())}$", packed, re.M)
            inst.commit = m2.group(1)[:12] if m2 else None
    elif head:
        inst.commit = head[:12]
    pyproject = _read(p / "pyproject.toml")
    inst.is_neo = (inst.branch == "neo") or ('name = "ForgeNeo"' in pyproject) or ("Haoming02" in (inst.remote or ""))
    # Version: git describe is read-only; fall back to None rather than guessing.
    rc, out, _ = run(["git", "-C", str(p), "describe", "--tags", "--always"], timeout=10)
    inst.version = out if rc == 0 and out else None
    vpy = p / "venv" / "Scripts" / "python.exe"
    if not vpy.is_file():
        vpy = p / "venv" / "bin" / "python"
    if vpy.is_file():
        inst.venv_python = str(vpy)
        pv = _read(p / "venv" / "pyvenv.cfg")
        m3 = re.search(r"version(?:_info)?\s*=\s*([\d.]+)", pv)
        inst.venv_python_version = m3.group(1) if m3 else None
    else:
        inst.issues.append("venv not found (Forge has not been set up yet)")
    wu = _read(p / "webui-user.bat")
    m4 = re.search(r"set COMMANDLINE_ARGS=(.*)", wu)
    inst.launcher_args = m4.group(1).strip() if m4 else None
    if not inst.is_neo:
        inst.issues.append("not identified as Forge Neo (branch/remote/pyproject)")
    return inst


def find_installs(extra: list[str] | None = None) -> list[ForgeInstall]:
    """Configured paths first, then a shallow scan of common roots (depth 2)."""
    candidates: list[Path] = []
    for c in (extra or []):
        if c:
            candidates.append(Path(c))
    for root in COMMON_ROOTS + [str(home())]:
        r = Path(root)
        if not r.is_dir():
            continue
        try:
            level1 = [d for d in r.iterdir() if d.is_dir()]
        except OSError:
            continue
        for d in level1:
            name = d.name.lower()
            if any(h in name for h in DIR_HINTS):
                candidates.append(d)
            elif name in ("ai", "stable-diffusion", "sd", "packages"):
                try:
                    candidates += [x for x in d.iterdir() if x.is_dir() and any(h in x.name.lower() for h in DIR_HINTS)]
                except OSError:
                    pass
    seen, out = set(), []
    for c in candidates:
        key = os.path.normcase(str(c.resolve())) if c.exists() else None
        if key and key not in seen and looks_like_forge(c):
            seen.add(key)
            out.append(inspect(c))
    out.sort(key=lambda i: (not i.is_neo, i.path))
    return out


def model_dirs(forge_path: str | Path) -> dict[str, str]:
    p = Path(forge_path) / "models"
    return {"checkpoints": str(p / "Stable-diffusion"), "lora": str(p / "Lora"), "vae": str(p / "VAE"),
            "text_encoder": str(p / "text_encoder"), "esrgan": str(p / "ESRGAN"), "adetailer": str(p / "adetailer")}


def model_files(forge_path: str | Path) -> dict[str, list[dict]]:
    """Inventory of model files with sizes (no hashing here; hashing is expensive)."""
    res: dict[str, list[dict]] = {}
    for kind, d in model_dirs(forge_path).items():
        items = []
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                fp = os.path.join(d, f)
                if os.path.isfile(fp) and f.lower().endswith((".safetensors", ".ckpt", ".pt", ".pth", ".gguf", ".task", ".tflite")):
                    items.append({"file": f, "bytes": os.path.getsize(fp), "mtime": os.path.getmtime(fp)})
        res[kind] = items
    return res
