"""Locate LM Studio and read its (user-owned) configuration. Read-only."""

from __future__ import annotations

import glob
import json
import os
import re
from pathlib import Path

from engine.paths import home
from engine.util.proc import run


def lmstudio_home() -> Path:
    return home() / ".lmstudio"


def _load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def lms_cli() -> str | None:
    p = lmstudio_home() / "bin" / ("lms.exe" if os.name == "nt" else "lms")
    return str(p) if p.is_file() else None


def models_dir() -> Path:
    s = _load(lmstudio_home() / "settings.json") or {}
    d = s.get("downloadsFolder")
    return Path(d) if d else lmstudio_home() / "models"


def server_config() -> dict:
    c = _load(lmstudio_home() / ".internal" / "http-server-config.json") or {}
    return {"port": c.get("port", 1234), "network_interface": c.get("networkInterface", "127.0.0.1"),
            "cors": c.get("cors"), "jit_loading": c.get("justInTimeModelLoading"),
            "auth_required": bool(c.get("requireAuth") or c.get("authEnabled"))}


def app_info() -> dict:
    h = lmstudio_home()
    info: dict = {"home": str(h), "home_exists": h.is_dir(), "cli": lms_cli(), "models_dir": str(models_dir())}
    loc = _load(h / ".internal" / "app-install-location.json") or {}
    info["app_path"] = loc.get("path")
    if not info["app_path"]:
        cand = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "LM Studio" / "LM Studio.exe"
        info["app_path"] = str(cand) if cand.is_file() else None
    info["app_installed"] = bool(info["app_path"] and Path(info["app_path"]).is_file())
    ver = _load(h / ".internal" / "historical-version-info.json")
    if isinstance(ver, dict):
        info["version_history"] = ver
    if info["cli"]:
        rc, out, err = run([info["cli"], "version"], timeout=20)
        text = re.sub(r"\x1b\[[0-9;]*m", "", out or err)
        m = re.search(r"(?:CLI commit|Version|version)[:\s]+(\S+)", text)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not set(ln.strip()) <= set("/\\_|() ")]
        info["cli_version"] = m.group(1) if m else (lines[-1][:120] if lines else None)
        info["cli_ok"] = rc == 0
    return info


def gguf_files_on_disk() -> list[dict]:
    """Scan LM Studio's models folder for GGUF weights (excluding vision projectors)."""
    root = models_dir()
    items = []
    for p in glob.glob(str(root / "*" / "*" / "*.gguf")):
        name = os.path.basename(p)
        rel = os.path.relpath(p, root).replace("\\", "/")
        items.append({"path": rel, "bytes": os.path.getsize(p), "is_projector": name.lower().startswith("mmproj")})
    return items
