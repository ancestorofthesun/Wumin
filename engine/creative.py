"""Final-milestone generation rules, applied once per request before LoRAs are checked and the prompt is compiled.

- Style presets: their LoRAs must be installed; LoRAs of two different style presets can't be combined.
- Content preference (Settings: Safe / Mature): Safe adds the model's own safety negatives (and, for models made
  mainly for adult content, its "general" rating tag). Mature adds nothing by itself. Either way the assistant is told.
- Minors: when the description, a placed character or the Age control points to a child or teenager, the image is
  generated as Safe whatever the setting, and the reason is shown.
- Appearance controls (Age, Skin tone): a tested slider LoRA at a set weight plus a plain tag. If the user's own words
  already say something about age or skin, the control is not applied, and the warning says so.
"""

from __future__ import annotations

import re

from engine import adjustments, styles
from engine.errors import ConfigError

MINOR_RX = re.compile(
    r"\b(child|children|kid|kids|toddler|toddlers|baby|babies|infant|loli|lolis|shota|shotas|little (girl|boy)s?|"
    r"young (girl|boy)s?|schoolgirl|schoolboy|elementary school|middle school(er)?|preteen|pre-teen|teen|teens|"
    r"teenage|teenager|teenagers|underage|minor|minors|(1[0-7]|[1-9]) ?(years? old|yo|y/o))\b", re.I)
EXPLICIT_RX = re.compile(r"\b(nsfw|nude|nudity|naked|topless|bottomless|sex|sexual|explicit|porn|hentai|genitals?|"
                         r"nipples?|lingerie|erotic)\b", re.I)
AGE_WORDS_RX = re.compile(
    r"\b(toddlers?|child|children|kids?|teens?|teenage(rs?)?|elderly|middle[- ]aged|aged (up|down)|"
    r"(old|older|young|younger|mature) (man|men|woman|women|lady|ladies|person|people|female|male|adult|girl|boy)|"
    r"grandm\w+|grandp\w+|granny|senior citizens?|\d{1,2} ?(years? old|yo))\b", re.I)
SKIN_WORDS_RX = re.compile(r"\b(dark|darker|light|lighter|pale|fair|tan|tanned|brown|black|white|olive|ebony|"
                           r"porcelain)[- ]?(skin|skinned|complexion)\b|\b(dark-skinned|light-skinned|tanlines?)\b", re.I)

NSFW_NAME_RX = re.compile(r"nsfw|hentai|porn|xxx|lewd", re.I)


def content_preference(settings: dict) -> str:
    return "mature" if ((settings.get("generation") or {}).get("content") == "mature") else "safe"


def is_nsfw_primary(ckpt: dict) -> bool:
    if ckpt.get("nsfw_primary") is not None:
        return bool(ckpt["nsfw_primary"])
    return bool(NSFW_NAME_RX.search(f"{ckpt.get('id', '')} {ckpt.get('file', '')} {ckpt.get('display_name', '')}"))


def _scene_text(scene: dict | None, registry_chars: dict | None) -> str:
    parts = []
    for e in (scene or {}).get("characters") or []:
        c = (registry_chars or {}).get(e.get("id")) or {}
        parts += [c.get(k) or "" for k in ("appearance", "kind", "features", "build")]
        parts += [e.get("action") or "", e.get("expression") or ""]
    parts.append((scene or {}).get("interaction") or "")
    return " ".join(parts)


def apply(*, svc, req, resolved, arch: dict, ckpt: dict) -> dict:
    """Mutates resolved.settings (LoRAs, extra tags). Returns what to show and record."""
    out: dict = {"warnings": [], "notes": [], "appearance": {}, "content": None, "style": None, "llm_extra": []}
    s = resolved.settings
    preset = getattr(resolved, "preset", None)

    # -- style preset ------------------------------------------------------------------------------------------
    st = styles.style_of(preset)
    if st:
        info = styles.bind(dict(preset, settings=dict(preset.get("settings") or {})), svc.registry, svc._installed_lora_names())
        if info["missing"]:
            names = ", ".join(m.get("name") or m.get("lora") for m in info["missing"])
            raise ConfigError(f"This style needs LoRAs that aren't installed yet: {names}. Install them from the style card first.",
                              details={"missing": info["missing"]})
        ctx = styles.llm_context(preset)
        if ctx:
            out["llm_extra"].append("Style chosen by the user: " + ctx)
        out["style"] = {"family": st.get("family"), "variant": st.get("variant"), "preset": preset.get("id")}
    families = styles.family_of_loras(svc.registry, svc._installed_lora_names())
    ids = [(l["id"] if isinstance(l, dict) else str(l)) for l in s.get("loras") or []]
    err = styles.check_one_family(ids, families)
    if err:
        raise ConfigError(err)

    # -- appearance controls ---------------------------------------------------------------------------------------
    chars = {}
    try:
        from engine import characters as ch  # noqa: PLC0415
        for e in (req.scene or {}).get("characters") or []:
            try:
                chars[e["id"]] = ch.get(e["id"])
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass
    words = f"{req.description} {_scene_text(req.scene, chars)}"
    installed = svc._installed_lora_names()
    by_version, inst_ids = styles._installed_index(svc.registry, installed)
    for key, rx, what in (("age", AGE_WORDS_RX, "age"), ("skin_tone", SKIN_WORDS_RX, "skin")):
        stop_id = (req.appearance or {}).get(key)
        if not stop_id:
            continue
        adj = adjustments.for_control(key, arch["id"])
        if not adj:
            raise ConfigError(f"There is no {what} control for this model.")
        stop = next((x for x in adj["stops"] if x["id"] == stop_id), None)
        if not stop:
            raise ConfigError(f"Unknown {what} setting '{stop_id}'.")
        m = rx.search(words)
        if m:
            out["warnings"].append(f"Your description already says “{m.group(0)}”, so the {adj['label']} control "
                                   f"({stop['label']}) wasn't applied. Your words win; clear them or the control to change it.")
            out["appearance"][key] = {"stop": stop_id, "applied": False, "reason": "description"}
            continue
        lid = (by_version.get(str(adj.get("civitai_version_id"))) or (adj["lora"] if adj["lora"] in inst_ids else None)) if adj.get("lora") else None
        if not lid and stop["weight"]:
            raise ConfigError(f"The {adj['label']} control needs a LoRA that isn't installed. Install it from Adjustments.")
        s["loras"] = [l for l in (s.get("loras") or []) if (l["id"] if isinstance(l, dict) else l) != lid]
        if stop["weight"] and lid:
            s["loras"].append({"id": lid, "weight": stop["weight"]})
        s["positive_extra"] = list(s.get("positive_extra") or []) + list(stop.get("tags") or [])
        out["appearance"][key] = {"stop": stop_id, "applied": True, "lora": lid, "weight": stop["weight"],
                                  "tags": stop.get("tags") or []}
        # The slider LoRA is kept gentle (stronger weights start changing the art style), so the wording carries the
        # rest: the prompt assistant is told to describe the age or skin tone precisely.
        if stop.get("llm"):
            out["llm_extra"].append(stop["llm"])

    # -- content preference and minors -----------------------------------------------------------------------------
    pref = content_preference(svc.settings)
    minor_reason = None
    if MINOR_RX.search(words):
        minor_reason = f"“{MINOR_RX.search(words).group(0)}” in the description"
    age_stop = (out["appearance"].get("age") or {})
    if age_stop.get("applied") and age_stop.get("stop") in adjustments.MINOR_STOPS:
        minor_reason = "the Age control"
    effective = "safe" if minor_reason else pref
    if minor_reason and pref == "mature":
        out["warnings"].append(f"Made as Safe because of {minor_reason}: Wumin never makes mature images of children or teenagers.")
    tags = (arch.get("content") or {})
    if effective == "safe":
        s["negative_extra"] = list(s.get("negative_extra") or []) + [t for t in tags.get("safe_negative", [])
                                                                     if t not in (s.get("negative_extra") or [])]
        if is_nsfw_primary(ckpt) or minor_reason:
            s["positive_extra"] = list(tags.get("safe_positive", [])) + list(s.get("positive_extra") or [])
        m = EXPLICIT_RX.search(req.description)
        if m:
            out["warnings"].append(f"Your description asks for “{m.group(0)}”, but Safe mode is on, so it's steered away. "
                                   "Switch to Mature in Settings if you meant it.")
        out["llm_extra"].append(
            "Content preference: SAFE. Keep everyone fully clothed. Never add nudity, sexual content or suggestive "
            "framing, even when the description is ambiguous." + (" Some people in this image may be children: keep "
                                                                  "everything wholesome." if minor_reason else ""))
    else:
        out["llm_extra"].append(
            "Content preference: mature content allowed when the user explicitly asks for it. Do not add nudity or "
            "sexual content the user didn't ask for. Never sexualize anyone who is or may be a minor.")
    out["content"] = {"preference": pref, "effective": effective, "reason": minor_reason,
                      "nsfw_primary_model": is_nsfw_primary(ckpt)}
    return out
