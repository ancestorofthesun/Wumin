"""Generation-settings resolution with explicit precedence and provenance.

Precedence (lowest -> highest):
  1. engine     - hard fallbacks so a request is always complete
  2. architecture profile defaults (e.g. Anima: ER SDE / Beta / CFG 4.5 / Shift 3)
  3. checkpoint profile recommendations
  4. user defaults (global, then per-architecture)
  5. workflow preset
  6. per-generation overrides
Then constraints are enforced and cannot be overridden by any layer:
  - the checkpoint's required modules (VAE / text encoder) are always applied
  - numeric values are clamped to the architecture's allowed ranges (reported as warnings)
  - width/height are snapped to the architecture's multiple
Every resolved key records which layer set it, so a UI can show "from preset" etc.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

from engine.errors import ConfigError

GEN_KEYS = ("checkpoint", "sampler", "scheduler", "steps", "cfg_scale", "shift", "width", "height", "seed",
            "batch_size", "negative_extra", "positive_extra", "loras", "adetailer", "quality_prefix", "intent_locks",
            "negative_prompt")

ENGINE_FALLBACKS = {"steps": 20, "cfg_scale": 5.0, "width": 1024, "height": 1024, "seed": -1, "batch_size": 1,
                    "negative_extra": [], "positive_extra": [], "loras": [], "adetailer": None, "quality_prefix": True,
                    "intent_locks": []}

LAYER_ORDER = ("engine", "architecture", "checkpoint", "user_global", "user_architecture", "preset", "override")


@dataclass
class Resolved:
    settings: dict
    provenance: dict
    required_modules: list[str]
    architecture: str
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"settings": self.settings, "provenance": self.provenance, "required_modules": self.required_modules,
                "architecture": self.architecture, "warnings": self.warnings}


def _only_gen(d: dict | None) -> dict:
    return {k: copy.deepcopy(v) for k, v in (d or {}).items() if k in GEN_KEYS and v is not None}


def resolve(*, architecture: dict, checkpoint: dict, user_defaults: dict, preset: dict | None,
            overrides: dict | None) -> Resolved:
    arch_id = architecture["id"]
    if checkpoint.get("architecture") != arch_id:
        raise ConfigError(f"Checkpoint '{checkpoint.get('id')}' is {checkpoint.get('architecture')}, "
                          f"not {arch_id}.")
    if preset and preset.get("architecture") and preset["architecture"] != arch_id:
        raise ConfigError(f"Preset '{preset.get('id')}' targets {preset['architecture']}, but the checkpoint is {arch_id}.")
    layers = {
        "engine": dict(ENGINE_FALLBACKS),
        "architecture": _only_gen(architecture.get("defaults")),
        "checkpoint": {**_only_gen(checkpoint.get("recommended")), "checkpoint": checkpoint["id"]},
        "user_global": _only_gen(user_defaults.get("global")),
        "user_architecture": _only_gen((user_defaults.get("by_architecture") or {}).get(arch_id)),
        "preset": _only_gen((preset or {}).get("settings")),
        "override": _only_gen(overrides),
    }
    settings: dict = {}
    prov: dict = {}
    for name in LAYER_ORDER:
        for k, v in layers[name].items():
            settings[k] = v
            prov[k] = name
    warnings: list[str] = []
    # A different checkpoint chosen by a preset/override must be of the same architecture.
    if settings.get("checkpoint") != checkpoint["id"]:
        warnings.append(f"checkpoint '{settings['checkpoint']}' requested by {prov['checkpoint']} differs from "
                        f"resolved checkpoint profile '{checkpoint['id']}'; using the profile.")
        settings["checkpoint"] = checkpoint["id"]
        prov["checkpoint"] = "constraint"
    ranges = architecture.get("ranges") or {}
    for k, (lo, hi) in ranges.items():
        v = settings.get(k)
        if isinstance(v, (int, float)) and not (lo <= v <= hi):
            nv = min(max(v, lo), hi)
            warnings.append(f"{k}={v} from {prov.get(k)} is outside {arch_id}'s range [{lo}, {hi}]; clamped to {nv}.")
            settings[k] = type(v)(nv)
            prov[k] = "constraint"
    mult = int(architecture.get("dimension_multiple", 8))
    for k in ("width", "height"):
        v = int(settings[k])
        snapped = max(mult, round(v / mult) * mult)
        if snapped != v:
            warnings.append(f"{k}={v} snapped to {snapped} (multiple of {mult}).")
            settings[k] = snapped
            prov[k] = "constraint"
    for k in ("sampler", "scheduler"):
        if not settings.get(k):
            raise ConfigError(f"No {k} resolved from any layer.")
    return Resolved(settings=settings, provenance=prov, required_modules=list(checkpoint.get("required_modules") or []),
                    architecture=arch_id, warnings=warnings)
