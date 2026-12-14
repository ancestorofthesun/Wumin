"""Golden prompt cases: loader and checkers shared by the deterministic tests and the live LLM benchmark."""
from __future__ import annotations

import json
from pathlib import Path

# Test data (uses the test-only LoRA profiles), kept with the tests; not part of an installed Wumin.
CASES_FILE = Path(__file__).resolve().parents[2] / "tests" / "data" / "golden_cases.json"


def load_cases() -> list[dict]:
    return json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]


def _lc(s) -> str:
    return (s or "").lower() if isinstance(s, str) else " ".join(map(str, s or [])).lower()


def check_preview(case: dict, preview: dict) -> list[str]:
    """Check a compile_preview() result against the case's expectations. Returns failure messages."""
    e = case["expect"]
    fails: list[str] = []
    comp = preview["compiled"]
    pos, neg = comp["positive"], comp["negative"]
    pos_l, neg_l = pos.lower(), neg.lower()
    body = pos.split("\n<lora:")[0].lower()  # prompt without the trailing lora tags
    for k in e.get("positive_has", []):
        if k.lower() not in pos_l:
            fails.append(f"positive lacks '{k}'")
    for k in e.get("positive_lacks", []):
        if k.lower() in body:
            fails.append(f"positive should not contain '{k}'")
    for k in e.get("negative_has", []):
        if k.lower() not in neg_l:
            fails.append(f"negative lacks '{k}'")
    if "lora_errors" in e and len(preview["lora_check"]["errors"]) != e["lora_errors"]:
        fails.append(f"lora errors {preview['lora_check']['errors']}")
    if len(preview["lora_check"]["warnings"]) < e.get("lora_warnings_min", 0):
        fails.append("expected a LoRA/composition warning")
    if "loras" in e and [{"id": x["id"], "weight": x["weight"]} for x in preview["loras"]] != e["loras"]:
        fails.append(f"loras {preview['loras']} != {e['loras']}")
    if "lora_order" in e and [x["id"] for x in preview["loras"]] != e["lora_order"]:
        fails.append("lora order changed")
    if "trigger_before_body" in e:
        t = e["trigger_before_body"].lower()
        first_line = pos_l.split("\n")[0]
        first_tag = ((preview.get("intent_used") or {}).get("tags") or [""])[0].lower()
        if t not in first_line or (first_tag and first_tag in first_line and first_line.index(t) > first_line.index(first_tag)):
            fails.append("trigger is not placed before the body tags")
    if "max_trigger_repeats" in e:
        for t in comp["triggers_added"]:
            if pos_l.split("\n")[0].count(t.lower()) > e["max_trigger_repeats"]:
                fails.append(f"trigger '{t}' repeated")
    for k, v in (e.get("settings") or {}).items():
        if preview["settings"]["settings"].get(k) != v:
            fails.append(f"setting {k}={preview['settings']['settings'].get(k)} != {v}")
    for k, v in (e.get("provenance") or {}).items():
        if preview["settings"]["provenance"].get(k) != v:
            fails.append(f"provenance {k}={preview['settings']['provenance'].get(k)} != {v}")
    for lock in e.get("locks_respected", []):
        if lock not in (preview["settings"]["settings"].get("intent_locks") or []):
            fails.append(f"lock '{lock}' missing from settings")
    # duplicated words that read badly ("fighting stance fighting.")
    sentence = pos.split("\n")[1] if "\n" in pos and not pos.split("\n")[1].startswith("<lora:") else ""
    words = [w.strip(".,").lower() for w in sentence.split()]
    rep = [w for i, w in enumerate(words) if len(w) > 4 and w in words[:i]]
    if rep:
        fails.append(f"sentence repeats words {sorted(set(rep))}: {sentence!r}")
    if preview.get("payload"):
        p = preview["payload"]
        if p.get("prompt") != pos or p.get("negative_prompt") != neg:
            fails.append("payload prompt differs from compiled prompt")
        if p.get("save_images") is not False:
            fails.append("payload would let Forge save images")
        if "sd_model_checkpoint" not in (p.get("override_settings") or {}):
            fails.append("payload has no per-request checkpoint")
        for k in ("steps", "width", "height", "seed"):
            if k in (e.get("settings") or {}) and p.get(k) != e["settings"][k]:
                fails.append(f"payload {k}={p.get(k)}")
    return fails


def score_intent(case: dict, intent: dict) -> dict:
    """Score a real LLM's intent against the case. Each check is True/False/None (not applicable)."""
    e = case["expect"]
    tags = _lc(intent.get("tags"))
    everything = " ".join(_lc(intent.get(k)) for k in ("subject", "action", "setting", "composition", "lighting", "mood")) + " " + tags
    s: dict = {}
    s["composition"] = intent.get("composition") in e["composition_any"] if e.get("composition_any") else None
    s["lighting"] = any(k in _lc(intent.get("lighting")) + " " + tags for k in e["lighting_has_any"]) if e.get("lighting_has_any") else None
    s["setting"] = any(k in _lc(intent.get("setting")) + " " + tags for k in e["setting_has_any"]) if e.get("setting_has_any") else None
    s["exclude"] = any(k in _lc(intent.get("exclude")) for k in e["exclude_has_any"]) if e.get("exclude_has_any") else None
    # specifics the user wrote must survive extraction (case-specific keywords minus syntax tokens)
    keys = [k for k in e.get("positive_has", []) if not k.startswith("<lora") and not k.startswith("@")
            and k not in ("tak33z3", "pixel art", "simple background", "white background", "full body", "upper body",
                          "close-up", "cowboy shot", "no humans", "from below")]
    if keys:
        found = [k for k in keys if k.lower() in everything]
        s["details_recall"] = round(len(found) / len(keys), 2)
        s["details_missing"] = [k for k in keys if k not in found]
    lacks = [k for k in e.get("positive_lacks", []) if k not in ("1girl", "1boy")]
    if case.get("kind") != "preset_locks":
        s["no_forbidden"] = not any(k.lower() in tags for k in lacks) if lacks else None
    if "armor" in _lc(e.get("exclude_has_any")):
        s["contradiction_resolved"] = "armor" not in tags and "katana" in everything
    return s
