"""Style presets: ordinary presets with a "style" block (final milestone).

A style preset is a normal preset (same file format, same resolve path, user presets included) with:

    "style": {
      "family": "anima-painterly",          # presets of one family are one choice with variants (Impasto, ...)
      "family_name": "Painterly", "variant": "Impasto",
      "summary": "...",                     # one or two plain sentences for beginners
      "llm": "...",                         # what the prompt assistant should know about writing for this style
      "requires": [{"lora": "<profile id>", "civitai_version_id": 2955844, "weight": 0.9}],
      "source": "https://civitai.com/...", "example": "<file in builtin/preset_images or the user's preset folder>"
    }

The LoRAs it needs are matched to what is installed by their Civitai version first (a renamed file still counts),
then by profile id. Missing LoRAs are reported, never downloaded by themselves: the app offers the install.
Only one style family can be active at a time; character and other non-style LoRAs combine freely.
"""

from __future__ import annotations

from pathlib import Path

from engine.config import store
from engine.errors import ConfigError
from engine.paths import builtin_profile_dirs, builtin_profiles_dir, presets_dir

IMAGES_DIR = builtin_profiles_dir() / "preset_images"


def style_of(preset: dict | None) -> dict | None:
    s = (preset or {}).get("style")
    return s if isinstance(s, dict) else None


def _installed_index(registry, installed_files: set[str] | None) -> tuple[dict[str, str], set[str]]:
    """(civitai version id -> installed profile id, installed profile ids)."""
    by_version, ids = {}, set()
    for pid, prof in registry.all("loras").items():
        f = prof.get("file")
        if installed_files is not None and f not in installed_files:
            continue
        ids.add(pid)
        vid = str(((prof.get("civitai") or {}).get("versionId")) or "")
        if vid:
            by_version.setdefault(vid, pid)
    return by_version, ids


def bind(preset: dict, registry, installed_files: set[str] | None) -> dict:
    """Point the preset's LoRAs at the installed files and report what is missing (in place; returns the style info)."""
    st = style_of(preset)
    if not st:
        return {}
    by_version, ids = _installed_index(registry, installed_files)
    loras, missing = [], []
    for r in st.get("requires") or []:
        vid = str(r.get("civitai_version_id") or "")
        lid = by_version.get(vid) or (r.get("lora") if r.get("lora") in ids else None)
        if lid:
            loras.append({"id": lid, "weight": float(r.get("weight", 1.0))})
        else:
            missing.append({k: r.get(k) for k in ("lora", "civitai_version_id", "weight", "name", "bytes")})
    preset.setdefault("settings", {})["loras"] = loras
    return {"missing": missing, "lora_ids": [l["id"] for l in loras]}


def example_path(preset: dict) -> Path | None:
    st = style_of(preset) or {}
    name = st.get("example") or preset.get("example")      # plain presets (no style) can have one too
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    bases = [presets_dir() / "images"] if preset.get("source") == "user" else [b / "preset_images" for b in builtin_profile_dirs()]
    for base in bases:
        p = base / name
        if p.is_file():
            return p
    return None


def catalog_entries(registry, installed_files: set[str] | None) -> list[dict]:
    """Every preset with its style info, for the app."""
    out = []
    for p in store.list_presets():
        try:
            full = store.load_preset(p["id"])
        except Exception:  # noqa: BLE001 - a damaged preset is skipped
            continue
        info = bind(full, registry, installed_files)
        st = style_of(full)
        entry = {**p, "settings": full.get("settings") or {}, "checkpoint": full.get("checkpoint"),
                 "has_example": example_path(full) is not None}
        if st:
            entry["style"] = {k: st.get(k) for k in ("family", "family_name", "variant", "summary", "llm", "source")}
            entry["style"]["missing"] = info["missing"]
            entry["style"]["has_example"] = example_path(full) is not None
            entry["style"]["lora_ids"] = info["lora_ids"]
        out.append(entry)
    return out


def family_of_loras(registry, installed_files: set[str] | None) -> dict[str, str]:
    """installed LoRA id -> style family, for every LoRA a style preset needs."""
    out = {}
    for p in store.list_presets():
        try:
            full = store.load_preset(p["id"])
        except Exception:  # noqa: BLE001
            continue
        st = style_of(full)
        if st:
            for lid in bind(full, registry, installed_files)["lora_ids"]:
                out.setdefault(lid, st.get("family") or p["id"])
    return out


def check_one_family(selected_ids: list[str], families: dict[str, str]) -> str | None:
    """An error message when LoRAs of two different style presets are combined, else None."""
    fams = sorted({families[i] for i in selected_ids if i in families})
    if len(fams) > 1:
        return (f"These LoRAs belong to different style presets ({', '.join(fams)}) and fight each other. "
                "Keep one style; character and other LoRAs can stay.")
    return None


def llm_context(preset: dict | None) -> str | None:
    st = style_of(preset)
    if not st or not st.get("llm"):
        return None
    name = st.get("family_name") or (preset or {}).get("name")
    return f"{name}{' (' + st['variant'] + ')' if st.get('variant') else ''}: {st['llm']}"


def require_installed(preset: dict, registry, installed_files: set[str] | None) -> None:
    info = bind(preset, registry, installed_files)
    if info.get("missing"):
        names = ", ".join(m.get("name") or m.get("lora") or str(m.get("civitai_version_id")) for m in info["missing"])
        raise ConfigError(f"This style needs LoRAs that aren't installed yet: {names}. Install them from the style card first.",
                          details={"missing": info["missing"]})
