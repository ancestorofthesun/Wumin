"""The two starter models onboarding offers, and what is installed or downloading of each.

With each model come the LoRA files of its curated styles and adjustment sliders. The style presets themselves are
part of Wumin (settings only, nothing to download); these are the weights they use, downloaded only if the user
leaves "with its styles" ticked.

Anima comes as three files (the model, its text encoder and its VAE); WAI-Illustrious v17 is one file. They are the
models the curated style presets were tested with. Downloads go through the normal download manager, so they resume,
are checked against the published checksum, and a file you already have is never fetched again.
"""
from __future__ import annotations

STARTER = [
    {"id": "anima", "label": "Anima", "family": "anima",
     "summary": "A modern anime model that follows plain-English descriptions closely. Six of the curated styles use it.",
     "files": [
         {"id": "anima-model", "label": "Anima model", "kind": "checkpoint", "source": "civitai", "version_id": "2945208",
          "file_name": "anima-base-v1.0.safetensors",
          "sha256": "bd43b7cffe1ed1153d9c41e7beb2f18cb1273eafbaa3af3edd6a173dc90a006e", "approx_bytes": 4_180_000_000},
         {"id": "anima-text-encoder", "label": "Its text encoder", "kind": "text_encoder", "source": "huggingface",
          "repo": "circlestone-labs/Anima", "path": "split_files/text_encoders/qwen_3_06b_base.safetensors",
          "file_name": "qwen_3_06b_base.safetensors", "approx_bytes": 1_190_000_000},
         {"id": "anima-vae", "label": "Its VAE", "kind": "vae", "source": "huggingface",
          "repo": "circlestone-labs/Anima", "path": "split_files/vae/qwen_image_vae.safetensors",
          "file_name": "qwen_image_vae.safetensors", "approx_bytes": 254_000_000},
     ]},
    {"id": "illustrious", "label": "Illustrious XL (WAI v17)", "family": "illustrious",
     "summary": "A widely used anime model with a huge range of characters and styles. Five of the curated styles use it.",
     "files": [
         {"id": "wai-model", "label": "WAI-Illustrious v17", "kind": "checkpoint", "source": "civitai",
          "version_id": "2883731", "file_name": "WAI-Nsfw-Illustrious-17.safetensors",
          "sha256": "f116b0c78ff441467b0cdc8f1936e1ed18ea31e9997c7b132b1b8db533f0bd04", "approx_bytes": 6_938_040_682},
     ]},
]


def style_files(family: str, registry) -> list[dict]:
    """The LoRA files the curated styles and adjustment sliders of a model family use (one entry per file)."""
    import glob  # noqa: PLC0415
    import json  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415
    from engine import adjustments  # noqa: PLC0415
    from engine.paths import builtin_profiles_dir  # noqa: PLC0415
    out: dict[str, dict] = {}

    def add(lora_id: str | None, vid, uses: str, name: str | None = None, approx: int | None = None):
        prof = registry.all("loras").get(lora_id or "") or {}
        vid = str(vid or (prof.get("civitai") or {}).get("versionId") or "")
        if not vid:
            return
        e = out.setdefault(vid, {"id": f"lora-{vid}", "label": name or prof.get("display_name") or lora_id or vid,
                                 "kind": "lora", "source": "civitai", "version_id": vid,
                                 "file_name": prof.get("file") or f"{lora_id}.safetensors", "approx_bytes": approx or 0,
                                 "uses": []})
        if uses not in e["uses"]:
            e["uses"].append(uses)

    for f in sorted(glob.glob(str(builtin_profiles_dir() / "presets" / "*.json"))):
        try:
            d = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        st = d.get("style") or {}
        if d.get("architecture") != family or not st:
            continue
        for r in st.get("requires") or []:
            add(r.get("lora"), r.get("civitai_version_id"), st.get("family_name") or d.get("name"), r.get("name"), r.get("bytes"))
    for a in adjustments.all_adjustments():
        if a.get("architecture") == family and a.get("lora"):
            add(a["lora"], a.get("civitai_version_id"), a.get("label"), None, a.get("bytes"))
    return list(out.values())


def plan_body(f: dict) -> dict:
    """What the library's download planner needs for this file."""
    if f["source"] == "civitai":
        return {"source": "civitai", "version_id": f["version_id"]}
    return {"source": "huggingface", "repo": f["repo"], "path": f["path"]}


def _job_matches(job: dict, f: dict) -> bool:
    p = job.get("provider") or {}
    if f["source"] == "civitai":
        return str(p.get("civitai_version_id") or "") == f["version_id"]
    return p.get("hf_repo") == f["repo"] and p.get("hf_path") == f["path"]


def _installed_as(lib, registry, f: dict) -> str | None:
    """The installed file for this starter file: same name in its folder, or a checkpoint profile with its checksum,
    or (a LoRA) any installed file whose profile has the same Civitai version."""
    names = {p.name: p for p in lib.files(f["kind"])}
    if f["file_name"] in names:
        return f["file_name"]
    if f["kind"] == "lora":
        for prof in registry.all("loras").values():
            if str((prof.get("civitai") or {}).get("versionId") or "") == f["version_id"] and prof.get("file") in names:
                return prof["file"]
        return None
    if f.get("sha256") and f["kind"] == "checkpoint":
        for prof in registry.all("checkpoints").values():
            if ((prof.get("hashes") or {}).get("sha256") or "").lower() == f["sha256"] and prof.get("file") in names:
                return prof["file"]
    return None


def _file_states(lib, registry, jobs: list[dict], files_in: list[dict]) -> list[dict]:
    files = []
    for f in files_in:
        have = _installed_as(lib, registry, f)
        job = next((j for j in sorted(jobs, key=lambda j: -j.get("created", 0)) if _job_matches(j, f)), None)
        st = "installed" if have else "missing"
        if not have and job:
            st = {"queued": "queued", "downloading": "downloading", "verifying": "verifying", "installing": "installing",
                  "paused": "paused", "failed": "failed"}.get(job["state"], "missing")
        files.append({k: f[k] for k in ("id", "label", "kind", "file_name", "approx_bytes", "source")}
                     | {"state": st, "installed_as": have, "uses": f.get("uses"),
                        "job": {k: job.get(k) for k in ("id", "state", "bytes_done", "total", "rate_bps", "eta_s", "error")}
                        if job and not have else None})
    return files


def _overall(files: list[dict]) -> str:
    states = {x["state"] for x in files}
    if not files:
        return "installed"
    return "installed" if states == {"installed"} else "failed" if "failed" in states else \
        "working" if states & {"queued", "downloading", "verifying", "installing"} else \
        "paused" if "paused" in states else "partial" if "installed" in states else "missing"


def status(lib, registry, jobs: list[dict]) -> list[dict]:
    out = []
    for m in STARTER:
        sf = _file_states(lib, registry, jobs, style_files(m["family"], registry))
        files = []
        for f in m["files"]:
            have = _installed_as(lib, registry, f)
            job = next((j for j in sorted(jobs, key=lambda j: -j.get("created", 0)) if _job_matches(j, f)), None)
            st = "installed" if have else "missing"
            if not have and job:
                st = {"queued": "queued", "downloading": "downloading", "verifying": "verifying", "installing": "installing",
                      "paused": "paused", "failed": "failed"}.get(job["state"], "missing")
            files.append({k: f[k] for k in ("id", "label", "kind", "file_name", "approx_bytes", "source")}
                         | {"state": st, "installed_as": have,
                            "job": {k: job.get(k) for k in ("id", "state", "bytes_done", "total", "rate_bps", "eta_s", "error")}
                            if job and not have else None})
        states = {x["state"] for x in files}
        overall = "installed" if states == {"installed"} else "failed" if "failed" in states else \
            "working" if states & {"queued", "downloading", "verifying", "installing"} else \
            "paused" if "paused" in states else "partial" if "installed" in states else "missing"
        out.append({"id": m["id"], "label": m["label"], "family": m["family"], "summary": m["summary"],
                    "state": overall, "files": files,
                    "styles": {"state": _overall(sf), "files": sf,
                               "presets": sorted({u for f in sf for u in (f.get("uses") or [])})}})
    return out


def find(file_id: str) -> dict | None:
    return next((f for m in STARTER for f in m["files"] if f["id"] == file_id), None)
