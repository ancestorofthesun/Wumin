"""Profile registry: built-in profiles (shipped, read-only) with optional user overrides.

User overrides live in data/profiles/<kind>/<id>.json and are deep-merged over the
built-in profile of the same id (or define a brand-new profile).
kinds: architectures, checkpoints, loras.
"""

from __future__ import annotations

import json
from pathlib import Path

from engine.config.store import atomic_write_json, deep_merge, read_json
from engine.errors import ConfigError
from engine.paths import builtin_profiles_dir, extra_profile_dirs, user_profiles_dir

KINDS = ("architectures", "checkpoints", "loras")


class ProfileRegistry:
    def __init__(self, builtin_dir: Path | None = None, user_dir: Path | None = None):
        self.builtin_dir = builtin_dir or builtin_profiles_dir()
        self.extra_dirs = [] if builtin_dir else extra_profile_dirs()
        self.user_dir = user_dir or user_profiles_dir()
        self._cache: dict[str, dict[str, dict]] = {}

    def _load_kind(self, kind: str) -> dict[str, dict]:
        if kind in self._cache:
            return self._cache[kind]
        items: dict[str, dict] = {}
        sources = [("builtin", self.builtin_dir)] + [("builtin", d) for d in self.extra_dirs] + [("user", self.user_dir)]
        for src_name, base in sources:
            d = base / kind
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*.json")):
                data = read_json(f)
                pid = data.get("id") or f.stem
                if pid in items:
                    items[pid] = deep_merge(items[pid], data)
                    items[pid]["_source"] = "builtin+user"
                else:
                    items[pid] = {**data, "id": pid, "_source": src_name}
        self._cache[kind] = items
        return items

    def all(self, kind: str) -> dict[str, dict]:
        if kind not in KINDS:
            raise ConfigError(f"Unknown profile kind {kind}")
        return self._load_kind(kind)

    def get(self, kind: str, pid: str) -> dict:
        items = self.all(kind)
        if pid not in items:
            raise ConfigError(f"No {kind[:-1]} profile '{pid}'.", details={"available": sorted(items)})
        return items[pid]

    def architecture(self, pid: str) -> dict:
        return self.get("architectures", pid)

    def checkpoint(self, pid: str) -> dict:
        return self.get("checkpoints", pid)

    def lora(self, pid: str) -> dict:
        return self.get("loras", pid)

    def lora_by_file(self, filename: str) -> dict | None:
        stem = Path(filename).stem
        for p in self.all("loras").values():
            if p.get("file") == filename or p["id"] == stem:
                return p
        return None

    def checkpoint_for_file(self, filename: str) -> dict | None:
        for p in self.all("checkpoints").values():
            if p.get("file") == filename:
                return p
        return None

    def checkpoints_for_architecture(self, arch: str) -> list[dict]:
        return [p for p in self.all("checkpoints").values() if p.get("architecture") == arch]

    def save_user_override(self, kind: str, pid: str, patch: dict) -> Path:
        """Write a user-side override (e.g. a calibrated LoRA weight). Built-ins are never modified."""
        path = self.user_dir / kind / f"{pid}.json"
        current = read_json(path) if path.exists() else {"schema_version": 1, "id": pid}
        atomic_write_json(path, deep_merge(current, patch))
        self._cache.pop(kind, None)
        return path

    @staticmethod
    def dump(p: dict) -> str:
        return json.dumps({k: v for k, v in p.items() if not k.startswith("_")}, indent=2, ensure_ascii=False)
