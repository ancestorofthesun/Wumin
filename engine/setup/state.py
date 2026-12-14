"""Onboarding progress, remembered across restarts (data/config/onboarding.json).

What is stored is only what the user did: a step finished or skipped, and when. Whether a step is *ready* is
never read from this file: engine.setup.checks looks at the real installation every time. A step that was done
but no longer checks out is reported as needing repair, so only that step is shown again.
"""
from __future__ import annotations

import threading
import time

from engine.config import store
from engine.paths import config_dir

STEPS = ("forge", "lmstudio", "civitai", "models", "assistant_model", "assistant_server")
# Steps Wumin can't make images without. The others make it better (prompt assistant, downloads).
REQUIRED = ("forge", "models")
TUTORIAL_STEPS = 9

_lock = threading.Lock()
EMPTY = {"schema_version": 1, "steps": {}, "started_at": None, "completed_at": None, "choices": {},
         "tutorial": {"step": 0, "completed_at": None, "dismissed_at": None, "started_at": None}}


def path():
    return config_dir() / "onboarding.json"


def load() -> dict:
    return store.deep_merge(EMPTY, store.read_json(path()))


def _save(d: dict) -> dict:
    store.atomic_write_json(path(), d)
    return d


def update(fn) -> dict:
    with _lock:
        d = load()
        fn(d)
        return _save(d)


def mark(step: str, status: str, details: dict | None = None) -> dict:
    if step not in STEPS or status not in ("done", "skipped"):
        raise ValueError("unknown step or status")

    def f(d):
        d["started_at"] = d["started_at"] or time.time()
        d["steps"][step] = {"status": status, "at": time.time(), **({"details": details} if details else {})}
    return update(f)


def unmark(step: str) -> dict:
    return update(lambda d: d["steps"].pop(step, None))


def set_choice(key: str, value) -> dict:
    return update(lambda d: d["choices"].__setitem__(key, value))


def complete() -> dict:
    return update(lambda d: d.__setitem__("completed_at", d["completed_at"] or time.time()))


def reopen() -> dict:
    """The user asked to see setup again (Settings): progress stays, only the 'finished' flag is cleared."""
    return update(lambda d: d.__setitem__("completed_at", None))


def tutorial(patch: dict) -> dict:
    allowed = {k: patch[k] for k in ("step", "completed_at", "dismissed_at", "started_at") if k in patch}
    if "step" in allowed and not (isinstance(allowed["step"], int) and 0 <= allowed["step"] <= TUTORIAL_STEPS):
        raise ValueError("step out of range")
    return update(lambda d: d["tutorial"].update(allowed))
