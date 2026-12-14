"""Project-owned locations. The engine only ever writes inside `data_dir()`."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    # LIS_DATA_DIR lets tests (and later the installed app) relocate all writable state.
    return Path(os.environ.get("LIS_DATA_DIR", PROJECT_ROOT / "data"))


def config_dir() -> Path:
    return data_dir() / "config"


def presets_dir() -> Path:
    return config_dir() / "presets"


def user_profiles_dir() -> Path:
    return data_dir() / "profiles"


def outputs_dir() -> Path:
    """Default image folder. The installed app sets LIS_OUTPUTS_DIR (Pictures\\Wumin); app_settings outputs.dir,
    when set, wins over both (see EngineService)."""
    env = os.environ.get("LIS_OUTPUTS_DIR")
    return Path(env) if env else data_dir() / "outputs"


def logs_dir() -> Path:
    return data_dir() / "logs"


def run_dir() -> Path:
    return data_dir() / "run"


def history_db() -> Path:
    return data_dir() / "history.sqlite3"


def builtin_profiles_dir() -> Path:
    return Path(__file__).resolve().parent / "profiles" / "builtin"


def extra_profile_dirs() -> list[Path]:
    """Extra read-only profile folders (same layout as builtin/: loras/, presets/, preset_images/, lora_traits.json).

    Only the test suite and developer tools set LIS_EXTRA_PROFILES_DIR; it holds test-only LoRA
    profiles (invented names), which are never part of an installed Wumin."""
    raw = os.environ.get("LIS_EXTRA_PROFILES_DIR", "")
    return [Path(p) for p in raw.split(os.pathsep) if p.strip()]


def builtin_profile_dirs() -> list[Path]:
    """The shipped built-in profiles first, then any extra (test-only) folders."""
    return [builtin_profiles_dir(), *extra_profile_dirs()]


def ensure(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def home() -> Path:
    return Path(os.environ.get("USERPROFILE") or os.path.expanduser("~"))
