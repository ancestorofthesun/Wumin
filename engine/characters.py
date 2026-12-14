"""Saved characters, and how several of them are put into one prompt.

A character is the user's own description of a person who comes back across images: name, appearance and
optionally the LoRAs that draw them. Files live in data/characters/<id>.json and are only ever written when the
user saves (never edited behind their back).

Putting characters into a picture is deterministic (no LLM): the scene first, then one sentence per character with
the place they stand in the picture, then how they interact. Anima's text encoder reads natural language, so each
character's traits stay in their own sentence, which is the most a single prompt can do to keep them apart. It is not
regional prompting: with the extensions installed, Forge cannot pin a description to an area of the picture, so
traits can still bleed between characters, more often the more alike they are.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path

from engine.errors import NotFound, ValidationError
from engine.paths import data_dir, ensure

SCHEMA_VERSION = 1
MAX_CHARACTERS = 500
MAX_IN_SCENE = 4

# Who the character is, as the count tags anime checkpoints were trained on ("1girl, 1boy", "2girls").
KINDS = {"woman": "girl", "girl": "girl", "man": "boy", "boy": "boy", "other": None}
POSITIONS = {"": "", "left": "on the left", "right": "on the right", "center": "in the middle",
             "foreground": "in the foreground", "background": "in the background"}
TEXT_FIELDS = ("name", "kind", "appearance", "hair", "eyes", "skin", "build", "clothing", "accessories", "features",
               "notes")
_LIMITS = {"name": 60, "appearance": 400, "notes": 1000}


def characters_dir() -> Path:
    return data_dir() / "characters"


def _path(cid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", cid or ""):
        raise ValidationError("Character id is not valid.", details={"field": "id"})
    return characters_dir() / f"{cid}.json"


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "character"
    return f"{s}-{uuid.uuid4().hex[:6]}"


def clean(data: dict) -> dict:
    """Validate and normalise what the app sends. Unknown fields are refused, not silently dropped."""
    if not isinstance(data, dict):
        raise ValidationError("Character must be an object.")
    allowed = set(TEXT_FIELDS) | {"custom", "loras", "reference_history_id"}
    unknown = set(data) - allowed - {"id", "created_at", "updated_at", "schema_version"}
    if unknown:
        raise ValidationError(f"Unknown character fields: {sorted(unknown)}")
    out: dict = {}
    for k in TEXT_FIELDS:
        v = data.get(k, "")
        if v is None:
            v = ""
        if not isinstance(v, str):
            raise ValidationError(f"'{k}' must be text.", details={"field": k})
        v = re.sub(r"\s+", " ", v).strip()
        if len(v) > _LIMITS.get(k, 200):
            raise ValidationError(f"'{k}' is too long (max {_LIMITS.get(k, 200)} characters).", details={"field": k})
        out[k] = v
    if not out["name"]:
        raise ValidationError("A character needs a name.", details={"field": "name"})
    if out["kind"] not in KINDS and out["kind"] != "":
        raise ValidationError(f"'kind' must be one of {sorted(KINDS)}.", details={"field": "kind"})
    custom = data.get("custom") or []
    if not isinstance(custom, list) or len(custom) > 12:
        raise ValidationError("'custom' must be a list of at most 12 {label, value} pairs.", details={"field": "custom"})
    out["custom"] = []
    for c in custom:
        if not isinstance(c, dict) or not isinstance(c.get("label", ""), str) or not isinstance(c.get("value", ""), str):
            raise ValidationError("Each custom attribute needs a label and a value.", details={"field": "custom"})
        lab, val = c.get("label", "").strip()[:40], re.sub(r"\s+", " ", c.get("value", "")).strip()[:200]
        if val:
            out["custom"].append({"label": lab, "value": val})
    loras = data.get("loras") or []
    if not isinstance(loras, list) or len(loras) > 6:
        raise ValidationError("'loras' must be a list of at most 6 entries.", details={"field": "loras"})
    out["loras"] = []
    for lo in loras:
        if not isinstance(lo, dict) or not isinstance(lo.get("id"), str) or not lo["id"].strip():
            raise ValidationError("Each character LoRA needs an id.", details={"field": "loras"})
        w = lo.get("weight", 0.8)
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not -5 <= w <= 5:
            raise ValidationError("A LoRA weight must be a number from -5 to 5.", details={"field": "loras"})
        out["loras"].append({"id": lo["id"].strip()[:200], "weight": round(float(w), 3)})
    ref = data.get("reference_history_id")
    if ref is not None and (not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", ref)):
        raise ValidationError("'reference_history_id' is not valid.", details={"field": "reference_history_id"})
    out["reference_history_id"] = ref or None
    return out


def list_characters() -> list[dict]:
    d = characters_dir()
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue        # a damaged file is skipped, never rewritten
    out.sort(key=lambda c: (c.get("name") or "").lower())
    return out


def get(cid: str) -> dict:
    p = _path(cid)
    if not p.is_file():
        raise NotFound(f"Character '{cid}' was not found.")
    return json.loads(p.read_text(encoding="utf-8"))


def _write(rec: dict) -> dict:
    ensure(characters_dir())
    p = _path(rec["id"])
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
    return rec


def create(data: dict) -> dict:
    if len(list_characters()) >= MAX_CHARACTERS:
        raise ValidationError(f"There are already {MAX_CHARACTERS} characters.")
    c = clean(data)
    now = time.time()
    return _write({"schema_version": SCHEMA_VERSION, "id": _slug(c["name"]), **c, "created_at": now, "updated_at": now})


def update(cid: str, data: dict) -> dict:
    old = get(cid)
    c = clean(data)
    return _write({**old, **c, "id": cid, "schema_version": SCHEMA_VERSION, "updated_at": time.time()})


def duplicate(cid: str) -> dict:
    old = get(cid)
    data = {k: old.get(k) for k in (*TEXT_FIELDS, "custom", "loras", "reference_history_id")}
    data["name"] = (old.get("name") or "Character")[:52] + " (copy)"
    return create(data)


def delete(cid: str) -> None:
    p = _path(cid)
    if not p.is_file():
        raise NotFound(f"Character '{cid}' was not found.")
    p.unlink()


# ---- putting characters into one prompt ---------------------------------------------------------------------------

def _sentence_case(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def describe(c: dict) -> str:
    """'a young woman with long black hair in a high ponytail, red eyes, pale skin, slender build, wearing ...'"""
    kind = (c.get("kind") or "").strip()
    noun = {"woman": "a woman", "girl": "a girl", "man": "a man", "boy": "a boy"}.get(kind, "a person")
    appearance = (c.get("appearance") or "").strip().rstrip(".")
    head = appearance if appearance else noun
    traits = []
    for k, suffix in (("hair", " hair"), ("eyes", " eyes"), ("skin", " skin"), ("build", " build")):
        v = (c.get(k) or "").strip().rstrip(".")
        if v:
            low = v.lower()
            traits.append(v if low.endswith(suffix.strip()) or suffix.strip() in low else v + suffix)
    if c.get("features"):
        traits.append(c["features"].strip().rstrip("."))
    for cu in c.get("custom") or []:
        v = (cu.get("value") or "").strip().rstrip(".")
        if v:
            traits.append(v)
    s = head
    if traits:
        s += (", " if " with " in head.lower() else " with ") + ", ".join(traits)
    wear = [x.strip().rstrip(".") for x in (c.get("clothing"), c.get("accessories")) if x and x.strip()]
    if wear:
        s += ", wearing " + " and ".join(wear)
    return s


def count_tags(chars: list[dict]) -> list[str]:
    """['1girl', '1boy'] / ['2girls'] / ['multiple boys'] ... from the characters' kinds. Unknown kinds add nothing."""
    girls = sum(1 for c in chars if KINDS.get(c.get("kind") or "other") == "girl")
    boys = sum(1 for c in chars if KINDS.get(c.get("kind") or "other") == "boy")
    tags = []
    for n, word in ((girls, "girl"), (boys, "boy")):
        if n == 1:
            tags.append(f"1{word}")
        elif 2 <= n <= 5:
            tags.append(f"{n}{word}s")
        elif n > 5:
            tags.append(f"multiple {word}s")
    if len(chars) == 1:
        tags.append("solo")
    return tags


def scene_text(scene: dict, chars: dict[str, dict]) -> tuple[list[str], str, list[str]]:
    """scene = {"characters": [{"id", "position", "action", "expression"}], "interaction": str}
    -> (tags, sentences, notes). Characters are described in the order given."""
    entries = scene.get("characters") or []
    used = [chars[e["id"]] for e in entries if e.get("id") in chars]
    tags = count_tags(used)
    parts, notes = [], []
    for e in entries:
        c = chars.get(e.get("id"))
        if not c:
            notes.append(f"character '{e.get('id')}' not found; left out")
            continue
        name = c.get("name") or "A character"
        where = POSITIONS.get(e.get("position") or "", "")
        s = f"{_sentence_case(where) + ', ' if where else ''}{name} is {describe(c)}"
        act = (e.get("action") or "").strip().rstrip(".")
        expr = (e.get("expression") or "").strip().rstrip(".")
        if act:
            s += f", {act}"
        if expr:
            s += f", with {expr}" if not expr.lower().startswith(("with ", "looking", "smiling", "frowning")) else f", {expr}"
        parts.append(s + ".")
    inter = (scene.get("interaction") or "").strip().rstrip(".")
    if inter:
        parts.append(_sentence_case(inter) + ".")
    if len(used) >= 2:
        notes.append("several characters: each is described in its own sentence; Forge here has no regional prompting, "
                      "so traits can still mix between them")
    return tags, " ".join(parts), notes


def lora_warnings(scene: dict, chars: dict[str, dict], selected_ids: set[str], profiles: dict[str, dict | None],
                  architecture: str) -> list[str]:
    """Plain-language warnings about the characters' LoRAs. Nothing is added or changed."""
    out = []
    in_scene = [chars[e["id"]] for e in scene.get("characters") or [] if e.get("id") in chars]
    for c in in_scene:
        for lo in c.get("loras") or []:
            prof = profiles.get(lo["id"])
            if lo["id"] not in selected_ids:
                out.append(f"{c['name']} has the LoRA '{lo['id']}' saved, but it isn't added to this image. "
                           "Add it in LoRAs if you want it.")
            if prof and prof.get("architecture") not in (None, "unknown", architecture):
                out.append(f"{c['name']}'s LoRA '{lo['id']}' is for {prof['architecture']}, not this {architecture} model.")
    sel_profiles = [profiles.get(i) or {} for i in selected_ids]
    char_loras = [p for p in sel_profiles if p.get("category") == "character"]
    if len(in_scene) >= 2 and len(char_loras) >= 2:
        out.append("Two or more character LoRAs are active with several characters: each LoRA tends to pull every "
                   "person in the picture towards its character.")
    if in_scene and len(char_loras) == 1 and len(in_scene) >= 2:
        out.append("One character LoRA with several characters: the other characters may take on its look.")
    styles = [p for p in sel_profiles if p.get("category") == "style"]
    if len(styles) >= 2:
        out.append(f"{len(styles)} style LoRAs are active; styles often fight each other. Lower one, or keep one.")
    if styles and char_loras:
        out.append("A style LoRA and a character LoRA are both active: the style can wash out the character's "
                   "look; if it does, lower the style weight.")
    return out


def prepare(scene: dict | None, *, architecture: str, selected: list[dict], registry) -> tuple:
    """For a generation: (compiler input, warnings, snapshot of the characters used for the image's record).
    Returns (None, [], None) when no characters were placed."""
    if not scene or not scene.get("characters"):
        return None, [], None
    chars = {}
    for e in scene["characters"]:
        try:
            chars[e["id"]] = get(e["id"])
        except NotFound:
            pass
    profiles: dict[str, dict | None] = {s["id"]: s.get("profile") for s in selected}
    for c in chars.values():
        for lo in c.get("loras") or []:
            if lo["id"] not in profiles:
                try:
                    profiles[lo["id"]] = registry.lora(lo["id"])
                except Exception:  # noqa: BLE001 - no profile is fine
                    profiles[lo["id"]] = None
    text = scene_text(scene, chars)
    warns = lora_warnings(scene, chars, {s["id"] for s in selected}, profiles, architecture)
    missing = [e["id"] for e in scene["characters"] if e["id"] not in chars]
    if missing:
        warns.append(f"Characters not found (deleted?): {', '.join(missing)}. They were left out.")
    snapshot = {"characters": [{**{k: v for k, v in chars[e["id"]].items() if k not in ("created_at", "updated_at")},
                                "position": e.get("position") or "", "action": e.get("action") or "",
                                "expression": e.get("expression") or ""} for e in scene["characters"] if e["id"] in chars],
                "interaction": scene.get("interaction") or ""}
    return text, warns, snapshot
