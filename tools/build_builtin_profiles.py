"""Generate built-in LoRA profiles from docs/model_inventory.json (Phase 0 audit).

Every field records its evidence source. Weights that nobody has tested are marked
`engine_default_unverified` so the UI can flag them until the user calibrates them.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures" / "dev_profiles" / "loras"  # dev PC inventory: test fixtures only, never shipped

CATEGORY = {"style": "style", "style (merged LoRA)": "style", "slider": "slider", "character": "character",
            "character (2)": "character", "concept": "concept", "quality": "quality",
            "composition (LoCon/LoHa)": "composition"}
DEFAULT_WEIGHT = {"style": (0.8, 0.3, 1.3), "character": (0.8, 0.4, 1.2), "concept": (0.7, 0.2, 1.2),
                  "quality": (0.6, 0.2, 1.0), "composition": (0.7, 0.3, 1.2), "slider": (1.0, -3.0, 3.0)}


def build(inv_path: Path) -> int:
    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    n = 0
    for lo in inv["loras"]:
        civ = lo.get("civitai") or {}
        cat = CATEGORY.get(civ.get("category_guess", ""), "style")
        d, lo_w, hi_w = DEFAULT_WEIGHT[cat]
        wsrc = "engine_default_unverified"
        ex = civ.get("example_settings") or {}
        note = ex.get("note")
        if note and "<lora:" in note:  # e.g. "example uses <lora:pixel:2>"
            try:
                w = float(note.split("<lora:")[1].split(":")[1].split(">")[0])
                d, hi_w, wsrc = min(w, 2.0), max(hi_w, w), "civitai_example"
            except (IndexError, ValueError):
                pass
        stem = Path(lo["file"]).stem
        triggers = [t.strip().rstrip(",").strip() for t in civ.get("trainedWords", []) if t.strip()]
        prof = {
            "schema_version": 1,
            "id": stem,
            "file": lo["file"],
            "display_name": civ.get("model") or stem,
            "architecture": "anima" if "Anima" in (lo.get("arch_from_tensors") or "") or civ.get("baseModel") == "Anima" else "unknown",
            "category": cat,
            "triggers": triggers,
            "weight": {"default": d, "min": lo_w, "max": hi_w},
            "content_rating": {"civitai_nsfw_level": civ.get("nsfwLevel")},
            "composition_hint": "wide shot" if cat == "composition" and "wide" in stem.lower() else None,
            "civitai": {k: civ.get(k) for k in ("modelId", "versionId", "version")} if civ else None,
            "hashes": {"sha256": lo.get("sha256")},
            "training_tags_top": lo.get("top_training_tags") or [],
            "example_settings": ex or None,
            "evidence": {
                "architecture": "safetensors_tensors+civitai",
                "triggers": "civitai" if triggers else "none_published",
                "category": "civitai_name_heuristic",
                "weight": wsrc,
            },
            "notes": [],
        }
        if cat == "concept" and len(triggers) > 3:
            # A list of concept words (e.g. Light Concepts), not activation triggers: adding all of them to every
            # prompt would bloat it. The user (or the LLM's tags) uses the ones that fit the image.
            prof["concept_keywords"], prof["triggers"] = triggers, []
            prof["evidence"]["triggers"] = "civitai_keywords_not_auto_added"
            prof["notes"].append("Civitai lists these as concept keywords; none is added automatically.")
        if lo["file"].startswith("Natsuki"):
            prof["notes"].append("Filename says Illustrious but tensors and Civitai say Anima.")
        if (lo.get("meta_claims") or {}).get("modelspec.architecture", "").startswith("stable-diffusion-v1"):
            prof["notes"].append("Embedded metadata wrongly claims SD1; tensors and Civitai say Anima.")
        (OUT / f"{stem}.json").write_text(json.dumps(prof, indent=2, ensure_ascii=False), encoding="utf-8")
        n += 1
    return n


if __name__ == "__main__":
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "model_inventory.json"
    print(build(src), "LoRA profiles written to", OUT)
