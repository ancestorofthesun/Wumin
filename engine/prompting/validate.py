"""Deterministic LoRA checks. They produce errors/warnings; they never change the selection."""

from __future__ import annotations

from dataclasses import dataclass, field

from engine.errors import ValidationError

CLOSE_COMPOSITIONS = {"close-up", "portrait", "upper body", "cowboy shot"}  # anything tighter than full body


@dataclass
class LoraCheck:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def check_loras(selected: list[dict], *, architecture: str, installed_names: set[str] | None,
                composition: str | None) -> LoraCheck:
    """selected: [{"id", "weight", "profile": dict|None}]"""
    res = LoraCheck()
    seen = set()
    for s in selected:
        lid, w, prof = s["id"], s["weight"], s.get("profile")
        if lid in seen:
            res.errors.append(f"LoRA '{lid}' is selected more than once.")
            continue
        seen.add(lid)
        if installed_names is not None and s.get("forge_name", lid) not in installed_names:
            res.errors.append(f"LoRA '{lid}' is not installed in Forge.")
            continue
        if prof is None:
            res.warnings.append(f"LoRA '{lid}' has no profile: architecture, triggers and weight range are unknown.")
            continue
        arch = prof.get("architecture")
        if arch and arch != "unknown" and arch != architecture:
            from engine.library.inspect import SDXL_FAMILY  # noqa: PLC0415
            if arch in SDXL_FAMILY and architecture in SDXL_FAMILY:
                res.warnings.append(f"LoRA '{lid}' was made for {arch}; it works on {architecture} models (both SDXL), "
                                    "but may look different.")
            else:
                res.errors.append(f"LoRA '{lid}' is for {arch}, but the checkpoint is {architecture}.")
        wr = prof.get("weight") or {}
        lo, hi = wr.get("min"), wr.get("max")
        if lo is not None and hi is not None and not (lo <= w <= hi):
            res.warnings.append(f"LoRA '{lid}' weight {w} is outside its profile range [{lo}, {hi}].")
        hint = prof.get("composition_hint")
        if hint == "wide shot" and composition in CLOSE_COMPOSITIONS:
            res.warnings.append(f"LoRA '{lid}' pushes wide shots, but the requested composition is '{composition}'.")
    chars = [s for s in selected if (s.get("profile") or {}).get("category") == "character"]
    if len(chars) > 2:
        res.warnings.append(f"{len(chars)} character LoRAs selected; more than two usually blend identities.")
    return res


def raise_if_errors(chk: LoraCheck) -> None:
    if chk.errors:
        raise ValidationError("; ".join(chk.errors), details={"errors": chk.errors, "warnings": chk.warnings})
