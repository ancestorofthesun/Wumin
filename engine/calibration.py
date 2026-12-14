"""LoRA weight calibration: fixed-seed weight sweeps with organised output (`engine calibrate <lora> | all`).

For each LoRA: one baseline image without the LoRA plus a small set of weights, with the same prompt, seed,
sampler, steps and size. Images are written by the normal generation path (history + sidecars) and copied into
data/calibration/<lora>/<run>/ with a manifest. Nothing here changes a LoRA profile: the profile's weight stays
marked as theoretical until a person has looked at the sweep and recorded a judgement (`record_judgement`).
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from engine.config.store import atomic_write_json, read_json
from engine.paths import data_dir, ensure

PLANS = {
    "anima-highres-aesthetic-boost": {
        "prompt": "a girl in a yellow raincoat standing on a rainy city street at dusk, cowboy shot, neon reflections",
        "weights": [0.3, 0.5, 0.7, 1.0]},
    "Dark_Slider_Anima": {
        "prompt": "a quiet tea house interior with paper lanterns and wooden tables, scenery, no humans",
        "weights": [-2.0, -1.0, 1.0, 2.0]},
}
SEED = 20261206
PRESET = "anima-default"   # architecture defaults: ER SDE / Beta / 30 steps / CFG 4.5 / shift 3 / 1024x1024


def calibration_root() -> Path:
    return ensure(data_dir() / "calibration")


def run_sweep(svc, lora_id: str, *, weights: list[float] | None = None, seed: int = SEED, log=print) -> dict:
    from engine.jobs.generate import GenerateRequest, run_generate  # noqa: PLC0415
    plan = PLANS.get(lora_id)
    if plan is None and weights is None:
        raise ValueError(f"No calibration plan for '{lora_id}'; pass weights explicitly.")
    prompt = (plan or {}).get("prompt", "a portrait of a woman, upper body")
    weights = weights or plan["weights"]
    run_id = time.strftime("%Y%m%d_%H%M%S")
    out_dir = ensure(calibration_root() / lora_id / run_id)
    manifest = {"lora": lora_id, "run_id": run_id, "prompt": prompt, "seed": seed, "preset": PRESET,
                "status": "tested_unjudged", "images": [],
                "note": "Weights are only marked tested once a person records a judgement; nothing is claimed optimal."}
    profile = svc.registry.lora(lora_id)
    manifest["profile_weight_before"] = profile.get("weight")
    manifest["profile_weight_evidence"] = (profile.get("evidence") or {}).get("weight")
    for w in [0.0] + list(weights):
        overrides = {"seed": seed, "loras": [] if w == 0.0 else [{"id": lora_id, "weight": w}]}
        t = time.monotonic()
        rec = run_generate(svc, GenerateRequest(description=prompt, preset=PRESET, overrides=overrides, assist="off"))
        name = "w_baseline.png" if w == 0.0 else f"w_{w:+.2f}.png".replace("+", "p").replace("-", "m")
        shutil.copy2(rec["image"]["path"], out_dir / name)
        item = {"weight": w, "file": name, "history_id": rec["id"], "seconds": round(time.monotonic() - t, 1),
                "positive": rec["positive"], "settings": {k: rec["settings"].get(k) for k in
                                                          ("sampler", "scheduler", "steps", "cfg_scale", "shift", "width", "height")}}
        manifest["images"].append(item)
        log(f"  {lora_id} w={w}: {item['seconds']} s -> {name}")
        atomic_write_json(out_dir / "manifest.json", manifest)
    manifest["dir"] = str(out_dir)
    atomic_write_json(out_dir / "manifest.json", manifest)
    _index_add(lora_id, run_id, out_dir)
    return manifest


def _index_add(lora_id: str, run_id: str, out_dir: Path) -> None:
    p = calibration_root() / "index.json"
    idx = read_json(p, {"schema_version": 1, "loras": {}})
    idx["loras"].setdefault(lora_id, {"runs": [], "judgement": None})["runs"].append({"run_id": run_id, "dir": str(out_dir)})
    atomic_write_json(p, idx)


def record_judgement(lora_id: str, run_id: str, *, usable: list[float], recommended: float | None, notes: str,
                     judged_by: str) -> dict:
    """Store a human/visual judgement of a sweep. Profiles still are not modified automatically."""
    p = calibration_root() / "index.json"
    idx = read_json(p, {"schema_version": 1, "loras": {}})
    entry = idx["loras"].setdefault(lora_id, {"runs": [], "judgement": None})
    entry["judgement"] = {"run_id": run_id, "usable_weights": usable, "recommended_start": recommended,
                          "notes": notes, "judged_by": judged_by, "judged_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                          "evidence": "one prompt, one seed: a starting point, not a proven optimum"}
    atomic_write_json(p, idx)
    return entry["judgement"]


def load_index() -> dict:
    return json.loads((calibration_root() / "index.json").read_text()) if (calibration_root() / "index.json").exists() else {}
