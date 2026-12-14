"""Check release content for personal or development data.

    python tools/audit_release.py --runtime app/src-tauri/resources/runtime
    python tools/audit_release.py --installed "%LOCALAPPDATA%\\Wumin"     (an installed copy)

Fails (exit 1) when it finds:
- development or user data: data\\ folders, history databases, logs, credential files, caches, tests;
- any LoRA profile, preset or preset picture beyond the curated release set;
- the test-only LoRA names (taken from tests/fixtures/dev_profiles) anywhere in the files;
- developer paths (any C:\\Users\\<name>\\ folder, the build user's name, C:\\Projects, /home/...) inside the shipped engine.
Prints a summary with file counts and sizes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "dev_profiles"
GENERIC = {"pixel"}   # fixture ids that are ordinary words used everywhere ("pixel art")

FORBIDDEN_NAMES = re.compile(r"(?i)(^|[\\/])(data|tests?|fixtures|node_modules|\.git|__pycache__[\\/].*\.log)([\\/]|$)")
FORBIDDEN_FILES = re.compile(r"(?i)\.(sqlite3|db|bak.*|log|env|pem|key)$|credentials\.(json|txt)$|api[_-]?key\.|onboarding\.json$|app_settings\.json$")
# any real user folder (C:\Users\<someone>\, not the Public or Default profiles), the build machine's user and folders
_USER = re.escape(os.environ.get("USERNAME") or os.environ.get("USER") or "\0")
DEV_PATHS = [re.compile(p) for p in (r"(?i)c:[\\/]+users[\\/]+(?!public[\\/]|default[\\/]|<)[\w.-]+[\\/]",
                                     rf"(?i)[\\/]users[\\/]+{_USER}\b", r"(?i)c:[\\/]+projects[\\/]",
                                     r"/home/claude", r"/mnt/user-data")]


def personal_names() -> set[str]:
    names = set()
    for f in (FIXTURES / "loras").glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        for k in ("id", "file"):
            v = d.get(k)
            if v and len(Path(v).stem) >= 4 and Path(v).stem.lower() not in GENERIC:
                names.add(Path(v).stem)
    for f in (FIXTURES / "presets").glob("*.json"):
        names.add(f.stem)
    return names


def curated(builtin: Path) -> tuple[set[str], set[str], set[str]]:
    presets = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (builtin / "presets").glob("*.json")}
    loras, images = set(), set()
    for p in presets.values():
        st = p.get("style") or {}
        loras |= {r["lora"] for r in st.get("requires") or []}
        if st.get("example") or p.get("example"):
            images.add(st.get("example") or p.get("example"))
    adj = json.loads((builtin / "adjustments.json").read_text(encoding="utf-8"))["adjustments"]
    loras |= {a["lora"] for a in adj if a.get("lora")}
    return set(presets), loras, images


def audit(base: Path, engine_root: Path) -> list[str]:
    problems = []
    files = [p for p in base.rglob("*") if p.is_file()]
    names = personal_names()
    name_res = [re.compile(re.escape(n).encode()) for n in sorted(names)]
    for p in files:
        rel = p.relative_to(base).as_posix()
        if FORBIDDEN_NAMES.search(rel) and "/__pycache__/" not in f"/{rel}":
            problems.append(f"development/user folder in release: {rel}")
        if FORBIDDEN_FILES.search(p.name):
            problems.append(f"data or secret file in release: {rel}")
        if p.suffix.lower() in {".exe", ".dll", ".pyd", ".zip", ".jpg", ".png", ".ico", ".cat"}:
            continue
        b = p.read_bytes()
        for rx, n in zip(name_res, sorted(names)):
            if rx.search(b):
                problems.append(f"personal LoRA name '{n}' in {rel}")
        if rel.startswith("engine/") or "/engine/" in rel:
            t = b.decode("utf-8", "replace")
            for rx in DEV_PATHS:
                if rx.search(t):
                    problems.append(f"developer path {rx.pattern} in {rel}")
    builtin = engine_root / "engine" / "profiles" / "builtin"
    if builtin.is_dir():
        presets, loras, images = curated(builtin)
        shipped_loras = {json.loads(f.read_text(encoding="utf-8"))["id"] for f in (builtin / "loras").glob("*.json")}
        if shipped_loras != loras:
            problems.append(f"LoRA profiles differ from the curated set: extra {sorted(shipped_loras - loras)}, "
                            f"missing {sorted(loras - shipped_loras)}")
        shipped_imgs = {f.name for f in (builtin / "preset_images").glob("*")}
        if shipped_imgs - images:
            problems.append(f"preset pictures not used by any preset: {sorted(shipped_imgs - images)}")
        if images - shipped_imgs:
            problems.append(f"preset pictures missing: {sorted(images - shipped_imgs)}")
        styles = {(json.loads((builtin / 'presets' / f'{p}.json').read_text(encoding='utf-8')).get('style') or {}).get('family')
                  for p in presets} - {None}
        print(f"[audit] {len(presets)} presets ({len(styles)} style families), {len(shipped_loras)} LoRA profiles, "
              f"{len(shipped_imgs)} preset pictures")
    else:
        problems.append(f"no engine profiles under {engine_root}")
    total = sum(p.stat().st_size for p in files)
    print(f"[audit] {len(files)} files, {total} bytes under {base}")
    return problems


def main() -> None:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--runtime", type=Path)
    g.add_argument("--installed", type=Path)
    a = ap.parse_args()
    if a.runtime:
        problems = audit(a.runtime, a.runtime)
    else:
        problems = audit(a.installed, a.installed / "runtime")
    for p in problems:
        print(f"[audit] PROBLEM {p}")
    print(f"[audit] {'FAILED' if problems else 'OK'}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
