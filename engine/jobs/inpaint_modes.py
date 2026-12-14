"""Inpaint modes (Stage 4.5): plain choices that map to genuinely different Forge behaviour.

- auto: Stage 4's Automatic: whole picture as context when that is lossless, else the marked area; edge 4 px.
- precise: repaints only the marked area, cropped and worked on at full detail, with a hard 2 px edge. Keeps what is
  there and refines it (a face, hands, a small object's detail). Stage 4 measured that this crop does NOT replace an
  object at 0.75, which is what makes it the careful choice.
- soft: Forge's built-in Soft inpainting script blends the new pixels into the old ones gradually across a wide,
  12 px edge, so there is no visible seam (hair, clothing edges, backgrounds).
- regenerate: the whole picture as context with a high default change, to replace what is in the area with
  something new (a different object, a large area).

The "How much to change" value stays the user's; each mode only suggests a starting value.
"""

from __future__ import annotations

from engine.errors import ValidationError

# Built-in Forge script; args = [enabled, schedule bias, preservation strength, transition contrast boost,
# mask influence, difference threshold, difference contrast] (the script's own defaults after "enabled").
SOFT_SCRIPT = "soft inpainting"
SOFT_ARGS = [True, 1, 0.5, 4, 0, 0.5, 2]

MODES: dict[str, dict] = {
    "auto": {"area": "auto", "mask_blur": 4, "padding": 32, "soft": False, "suggested_denoise": 0.75},
    "precise": {"area": "marked", "mask_blur": 2, "padding": 32, "soft": False, "suggested_denoise": 0.5},
    "soft": {"area": "auto", "mask_blur": 12, "padding": 64, "soft": True, "suggested_denoise": 0.75},
    "regenerate": {"area": "whole", "mask_blur": 4, "padding": 32, "soft": False, "suggested_denoise": 0.9},
}


def mode(name: str | None) -> dict | None:
    if name is None:
        return None
    if name not in MODES:
        raise ValidationError(f"'inpaint_mode' must be one of {sorted(MODES)}.", details={"field": "inpaint_mode"})
    return MODES[name]


def area_value(m: dict):
    """-> GenerateRequest.inpaint_full_res: True = marked area, False = whole picture, "auto"."""
    return {"marked": True, "whole": False, "auto": "auto"}[m["area"]]


def apply_soft(payload: dict, available_scripts: list[str]) -> None:
    """Turn on Forge's Soft inpainting for this one request. Refuses clearly when this Forge doesn't have it."""
    if SOFT_SCRIPT not in {s.lower() for s in available_scripts}:
        raise ValidationError("Soft blend needs Forge's built-in Soft inpainting, which this Forge doesn't offer. "
                              "Choose another mode.", details={"field": "inpaint_mode"})
    payload.setdefault("alwayson_scripts", {})[SOFT_SCRIPT] = {"args": list(SOFT_ARGS)}
