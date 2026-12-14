"""Versioned JSON stores for app settings, user defaults and user presets.

Files (all under data/config/):
  app_settings.json   - how the engine runs (paths, ports, arbiter strategy). Not generation settings.
  user_defaults.json  - the user's normal starting generation settings ("global" + per-architecture).
  presets/<id>.json   - user workflow presets. Built-in presets live in engine/profiles/builtin/presets
                        and are read-only (duplicate them to customise).

Writes are atomic (temp file + os.replace). Saving a preset never touches user_defaults.json.
"""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
from pathlib import Path

from engine.errors import ConfigError
from engine.paths import builtin_profile_dirs, builtin_profiles_dir, config_dir, ensure, presets_dir

SCHEMA_VERSION = 1

APP_SETTINGS_DEFAULTS = {
    "schema_version": SCHEMA_VERSION,
    "forge": {"path": None, "preferred_port": 7861, "startup_timeout_s": 600, "stop_owned_after_job": False,
              "idle_stop_minutes": 0,
              # Minutes without work after which the model is unloaded from video memory (Forge itself keeps
              # running, so the next image needs only the model reload). 0 = never.
              "idle_unload_minutes": 0,
              # When Wumin closes, should what Wumin started itself (its Forge, the LM Studio server and models it
              # loaded) be stopped? True/False = the user's explicit choice in Settings. None = not chosen yet,
              # which since Stage 4.5 means stop (Stage 4 kept it running, which left ~14 GB RAM and ~4 GB VRAM
              # held after closing). A Forge or LM Studio the user started is never stopped either way.
              "stop_owned_on_exit": None},
    "lmstudio": {"url": None, "model": None, "context_length": 8192},
    # Final milestone: what images may contain. "safe" (default) or "mature". Children and teenagers are always safe.
    "generation": {"content": "safe"},
    "arbiter": {"strategy": "sequential"},
    "outputs": {"dir": None},
    # The negative prompt new images start with ("Things to avoid"). Recovered from the saved txt2img default in
    # Forge's ui-config.json on the developer's PC; anyone can change it in Settings.
    "prompt": {"default_negative": "worst quality, low quality, score_1, score_2, score_3, blurry, jpeg artifacts, bad anatomy, bad hands, extra fingers, watermark, text, signature"},
    # Stage 4 downloads: how many at once, where partial files wait (None = Wumin's data folder), and whether
    # Civitai previews rated above PG are shown (off by default).
    "downloads": {"concurrency": 1, "temp_dir": None, "show_mature_previews": False, "show_nsfw": False},
    # Desktop-app preferences live here (not in the webview's storage, which can be reset).
    "ui": {"mode": None, "onboarding_completed": False, "recommendations_enabled": True, "theme": "dark",
           "reduce_motion": False, "reduce_transparency": False,
           "exit_choice_made": False, "language": None},
}

USER_DEFAULTS_EMPTY = {"schema_version": SCHEMA_VERSION, "global": {}, "by_architecture": {}}

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def atomic_write_json(path: Path, data: dict) -> None:
    ensure(path.parent)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: Path, default: dict | None = None) -> dict:
    if not path.exists():
        return copy.deepcopy(default) if default is not None else {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ConfigError(f"{path} is not valid JSON: {e}") from None
    v = data.get("schema_version", SCHEMA_VERSION)
    if v > SCHEMA_VERSION:
        raise ConfigError(f"{path} was written by a newer version (schema {v}).")
    return data


def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


# ---- app settings ----------------------------------------------------------
def app_settings_path() -> Path:
    return config_dir() / "app_settings.json"


def load_app_settings() -> dict:
    return deep_merge(APP_SETTINGS_DEFAULTS, read_json(app_settings_path()))


def save_app_settings(settings: dict) -> None:
    atomic_write_json(app_settings_path(), {**settings, "schema_version": SCHEMA_VERSION})


# ---- user defaults ---------------------------------------------------------
def user_defaults_path() -> Path:
    return config_dir() / "user_defaults.json"


def load_user_defaults() -> dict:
    return deep_merge(USER_DEFAULTS_EMPTY, read_json(user_defaults_path()))


def save_user_defaults(d: dict) -> None:
    atomic_write_json(user_defaults_path(), {**d, "schema_version": SCHEMA_VERSION})


def set_user_default(key: str, value, architecture: str | None = None) -> dict:
    d = load_user_defaults()
    scope = d["by_architecture"].setdefault(architecture, {}) if architecture else d["global"]
    if value is None:
        scope.pop(key, None)
    else:
        scope[key] = value
    save_user_defaults(d)
    return d


# ---- presets ---------------------------------------------------------------
def _builtin_presets_dir() -> Path:
    return builtin_profiles_dir() / "presets"


def _builtin_preset_file(pid: str) -> Path | None:
    """The built-in preset file (shipped first, then test-only extra folders), or None."""
    for base in builtin_profile_dirs():
        f = base / "presets" / f"{pid}.json"
        if f.exists():
            return f
    return None


def validate_preset_id(pid: str) -> str:
    if not _ID_RE.match(pid or ""):
        raise ConfigError(f"Invalid preset id '{pid}': use lowercase letters, digits, '.', '_' or '-'.")
    return pid


def list_presets() -> list[dict]:
    items = {}
    sources = [("builtin", b / "presets") for b in builtin_profile_dirs()] + [("user", presets_dir())]
    for src, d in sources:
        if d.is_dir():
            for f in sorted(d.glob("*.json")):
                data = read_json(f)
                items[f.stem] = {"id": f.stem, "name": data.get("name", f.stem), "source": src,
                                 "architecture": data.get("architecture"), "description": data.get("description", "")}
    return list(items.values())


def load_preset(pid: str) -> dict:
    user = presets_dir() / f"{pid}.json"
    if user.exists():
        return {**read_json(user), "id": pid, "source": "user"}
    builtin = _builtin_preset_file(pid)
    if builtin:
        return {**read_json(builtin), "id": pid, "source": "builtin"}
    raise ConfigError(f"Preset '{pid}' not found.", details={"available": [p["id"] for p in list_presets()]})


def save_preset(pid: str, data: dict, *, overwrite: bool = False) -> Path:
    validate_preset_id(pid)
    if _builtin_preset_file(pid):
        raise ConfigError(f"'{pid}' is a built-in preset; duplicate it under a new id instead.")
    path = presets_dir() / f"{pid}.json"
    if path.exists() and not overwrite:
        raise ConfigError(f"Preset '{pid}' already exists (use overwrite to edit it).")
    clean = {k: v for k, v in data.items() if k not in ("id", "source")}
    atomic_write_json(path, {**clean, "schema_version": SCHEMA_VERSION})
    return path


def duplicate_preset(src: str, new_id: str, name: str | None = None) -> Path:
    data = load_preset(src)
    data["name"] = name or f"{data.get('name', src)} (copy)"
    return save_preset(new_id, data)


def delete_preset(pid: str) -> None:
    path = presets_dir() / f"{pid}.json"
    if not path.exists():
        if _builtin_preset_file(pid):
            raise ConfigError("Built-in presets cannot be deleted.")
        raise ConfigError(f"Preset '{pid}' not found.")
    path.unlink()
    for img in (presets_dir() / "images").glob(f"{pid}.*"):   # a saved style's example picture (a copy Wumin made)
        try:
            img.unlink()
        except OSError:
            pass
