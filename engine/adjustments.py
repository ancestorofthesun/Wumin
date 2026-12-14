"""Slider adjustments: plain controls (for example "Light") that set the weight of a real slider LoRA.

Only LoRAs shown to behave as sliders are listed, each with the evidence for it: the creator's published
description, and a same-seed weight sweep run on this kind of setup. A control is offered only when its LoRA is
installed and made for the current model family. Nothing is applied by itself: moving the control adds the LoRA at
that weight to the picture's LoRAs, where it stays visible and can be edited or removed like any other.
"""

from __future__ import annotations

import json
from pathlib import Path

_FILE = Path(__file__).resolve().parent / "profiles" / "builtin" / "adjustments.json"


def all_adjustments() -> list[dict]:
    try:
        return json.loads(_FILE.read_text(encoding="utf-8"))["adjustments"]
    except (OSError, ValueError, KeyError):
        return []


# Age stops that mean a child or a teenager: such images are always made Safe (engine.creative).
MINOR_STOPS = {"toddler", "child", "teen"}


def available(architecture: str | None, installed_lora_ids: set[str], installed_versions: set[str] | None = None) -> list[dict]:
    """Controls for the model family. Light only when installed; Age and Skin tone also when they can be installed
    (then with "installed": False, so the app offers the download). A control with no LoRA for the family is absent."""
    out = []
    for a in all_adjustments():
        if architecture is not None and a["architecture"] != architecture:
            continue
        # A control backed by wording only (no LoRA) always works.
        inst = (not a.get("lora")) or a["lora"] in installed_lora_ids or str(a.get("civitai_version_id")) in (installed_versions or set())
        if inst or a.get("control") in ("age", "skin_tone"):
            out.append({**a, "installed": inst})
    return out


def for_control(control: str, architecture: str) -> dict | None:
    return next((a for a in all_adjustments() if a.get("control") == control and a["architecture"] == architecture), None)


def weight_for(adj: dict, value: float) -> float:
    """Control position -> LoRA weight. -1 gives the tested low-end weight, +1 the high-end one, 0 means off."""
    v = max(-1.0, min(1.0, float(value)))
    end = adj["weights"]["low_end"] if v < 0 else adj["weights"]["high_end"]
    return round(abs(v) * end, 2)


def value_for(adj: dict, weight: float) -> float:
    """LoRA weight -> control position (for a weight the user typed by hand; may lie outside -1..1)."""
    lo, hi = adj["weights"]["low_end"], adj["weights"]["high_end"]
    if weight == 0:
        return 0.0
    if (weight < 0) == (lo < 0) and lo:
        return round(-weight / lo, 3)
    return round(weight / hi, 3) if hi else 0.0
