"""Vetting the prompt assistant's LoRA advice.

The LLM may suggest LoRAs, but a name that sounds related is not a reason. Every suggestion is checked against what
each LoRA is actually for (lora_traits.json) and against what the user asked:

  - a LoRA whose purpose is unknown is never suggested;
  - a suggestion needs a real cue in the user's description (its 'suggest_when' words), not just a vague overlap;
  - mediums must agree: no pixel-art LoRA unless pixel art is asked for, no photographic LoRA for an anime
    illustration, no anime/pixel style when the user asks for photorealism, nothing that clashes with a style LoRA
    the user already chose; a negated cue ("not pixel art") counts against it;
  - character LoRAs: if the user names the character, Wumin suggests it even when the LLM didn't.

Nothing here applies anything: the output is still advice the user approves or dismisses. Deterministic and offline.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

TRAITS_FILE = Path(__file__).resolve().parent.parent / "profiles" / "builtin" / "lora_traits.json"
MAX_SUGGESTIONS = 2
# mediums that a LoRA can define on its own; asked for by name, Wumin may suggest one installed LoRA for it
MEDIUM_LORA_KINDS = {"pixel", "photo", "anime_screencap", "painterly"}

# explicit medium requests in the user's words
MEDIUM_CUES = {
    "pixel": ["pixel art", "pixel-art", "pixelated", "pixel style", "8-bit", "16-bit", "8 bit", "16 bit", "sprite"],
    "photo": ["photorealistic", "photo realistic", "photorealism", "photograph", "realistic photo", "live action",
              "real life", "hyperrealistic", "hyper-realistic", "dslr"],
    "painterly": ["oil painting", "painterly", "watercolor", "watercolour", "ink painting", "ink wash", "gouache"],
}
_NEGATORS = r"(?:no|not|without|never|avoid|non)\s+(?:a\s+|an\s+|the\s+)?"


@lru_cache(maxsize=1)
def load_traits() -> dict:
    from engine.paths import extra_profile_dirs  # noqa: PLC0415
    data: dict = {}
    for f in [TRAITS_FILE, *(d / "lora_traits.json" for d in extra_profile_dirs())]:
        try:
            data.update(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return {k: v for k, v in data.items() if not k.startswith("_")}


def _find(text: str, cue: str) -> str | None:
    """'hit' if the cue appears as words, 'negated' if it appears after no/not/without, else None."""
    c = re.escape(cue.lower())
    if re.search(rf"\b{_NEGATORS}{c}\b", text):
        return "negated"
    if re.search(rf"(?<![\w-]){c}(?![\w])", text):
        return "hit"
    return None


def requested_mediums(description: str) -> tuple[set[str], set[str]]:
    """(asked for, explicitly refused) mediums, from the user's own words."""
    t = f" {description.lower()} "
    want, refuse = set(), set()
    for medium, cues in MEDIUM_CUES.items():
        for cue in cues:
            r = _find(t, cue)
            if r == "hit":
                want.add(medium)
            elif r == "negated":
                refuse.add(medium)
    if re.search(rf"\b{_NEGATORS}(?:realistic|realism)\b", t):
        refuse.add("photo")
    return want - refuse, refuse


def _cue(description: str, traits: dict) -> tuple[str | None, bool]:
    t = f" {description.lower()} "
    negated = False
    for cue in traits.get("suggest_when") or []:
        r = _find(t, cue)
        if r == "hit":
            return cue, False
        if r == "negated":
            negated = True
    return None, negated


def _medium_clash(medium: str, want: set[str], refuse: set[str], selected_mediums: set[str]) -> str | None:
    if medium in ("any", None):
        return None
    if medium in refuse:
        return f"you asked for no {medium} style"
    specific = {"pixel", "photo", "painterly"}
    if want and medium not in want and not (medium in ("anime", "anime_screencap", "mixed") and "painterly" in want):
        return f"you asked for {', '.join(sorted(want))}, this LoRA is {medium}"
    if medium in specific and medium not in want:
        return f"it makes images {medium}, which you didn't ask for"
    if medium == "mixed" and "photo" in refuse:
        return "it adds photographic backgrounds"
    clash = {m for m in selected_mediums if m not in ("any", medium, "mixed")
             and not ({m, medium} <= {"anime", "anime_screencap"})}
    if clash:
        return f"it would clash with the {', '.join(sorted(clash))} style LoRA you chose"
    return None


def vet(recs: list[dict], *, description: str, selected: list[dict], profiles: dict[str, dict],
        architecture: str, traits: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Return (kept, rejected). selected: [{"id", "weight"}]; profiles: id -> LoRA profile (installed ones)."""
    traits = load_traits() if traits is None else traits
    want, refuse = requested_mediums(description)
    sel_ids = {s["id"] for s in selected}
    sel_mediums = {(traits.get(s["id"]) or {}).get("medium") for s in selected
                   if (profiles.get(s["id"]) or {}).get("category") in ("style", "concept")} - {None}
    kept: list[dict] = []
    rejected: list[dict] = []

    def reject(r, why):
        rejected.append({**r, "rejected_because": why})

    for r in recs:
        kind, lid = r.get("type"), r.get("lora_id")
        if kind == "suggest_lora":
            prof, tr = profiles.get(lid or ""), traits.get(lid or "")
            if not prof:
                reject(r, "not installed")
                continue
            if prof.get("architecture") != architecture:
                reject(r, "made for another model")
                continue
            if lid in sel_ids:
                reject(r, "already chosen")
                continue
            if not tr:
                reject(r, "purpose unknown")
                continue
            cue, negated = _cue(description, tr)
            if negated and not cue:
                reject(r, "the description rules it out")
                continue
            if not cue:
                reject(r, "nothing in the description calls for it")
                continue
            clash = _medium_clash(tr.get("medium"), want, refuse, sel_mediums)
            if clash:
                reject(r, clash)
                continue
            w = prof.get("weight") or {}
            sw = r.get("suggested_weight")
            if isinstance(sw, (int, float)) and w:
                sw = min(max(float(sw), float(w.get("min", sw))), float(w.get("max", sw)))
            kept.append({**r, "suggested_weight": sw if sw is not None else w.get("default"), "cue": cue})
        elif kind == "weight_change":
            if lid not in sel_ids:
                reject(r, "not one of your LoRAs")
                continue
            w = (profiles.get(lid) or {}).get("weight") or {}
            sw = r.get("suggested_weight")
            if isinstance(sw, (int, float)) and w:
                sw = min(max(float(sw), float(w.get("min", sw))), float(w.get("max", sw)))
            kept.append({**r, "suggested_weight": sw})
        else:  # possible_conflict, note: advice text only
            if lid and lid not in sel_ids and lid not in profiles:
                reject(r, "unknown LoRA")
                continue
            kept.append(r)

    # Character LoRAs the user named directly: suggest them even if the LLM didn't.
    suggested = {k.get("lora_id") for k in kept if k.get("type") == "suggest_lora"}
    for lid, tr in traits.items():
        if not tr.get("character") or lid in sel_ids or lid in suggested:
            continue
        prof = profiles.get(lid)
        if not prof or prof.get("architecture") != architecture:
            continue
        cue, _ = _cue(description, tr)
        if cue:
            kept.insert(0, {"type": "suggest_lora", "lora_id": lid, "suggested_weight": (prof.get("weight") or {}).get("default"),
                            "reason": f"You mentioned {cue.title()}; this LoRA is trained on that character.",
                            "applied": False, "cue": cue, "source": "wumin"})

    # A medium you asked for in so many words (pixel art, photorealistic, ...) that no LoRA you chose or the assistant
    # suggested covers: offer one installed LoRA made for it. Small local models often stay silent here.
    suggested = {k.get("lora_id") for k in kept if k.get("type") == "suggest_lora"}
    covered = {(traits.get(x) or {}).get("medium") for x in suggested | sel_ids}
    for medium in sorted(want & MEDIUM_LORA_KINDS):
        if medium in covered:
            continue
        cands = []
        for order, (lid, tr) in enumerate(traits.items()):
            prof = profiles.get(lid)
            if tr.get("medium") != medium or tr.get("character") or not prof or prof.get("architecture") != architecture:
                continue
            hits = [c for c in tr.get("suggest_when") or [] if _find(f" {description.lower()} ", c) == "hit"]
            if hits and not _medium_clash(medium, want, refuse, sel_mediums):
                cands.append((-len(hits), order, lid, hits[0], prof))
        if not cands:
            continue
        cands.sort()
        _, _, lid, cue, prof = cands[0]
        others = [profiles[c[2]].get("display_name") or c[2] for c in cands[1:]]
        reason = f"You asked for {cue}; this LoRA is made for that look."
        if others:
            reason += f" You also have {', '.join(others)} for the same look."
        kept.append({"type": "suggest_lora", "lora_id": lid, "suggested_weight": (prof.get("weight") or {}).get("default"),
                     "reason": reason, "applied": False, "cue": cue, "source": "wumin"})

    # Your own LoRAs that fight what you asked for: a note, never a change.
    for s in selected:
        tr = traits.get(s["id"]) or {}
        m = tr.get("medium")
        if m in ("pixel", "photo", "painterly") and want and m not in want:
            kept.append({"type": "possible_conflict", "lora_id": s["id"], "suggested_weight": None, "applied": False,
                         "reason": f"You asked for {', '.join(sorted(want))}, but {profiles.get(s['id'], {}).get('display_name', s['id'])} "
                                   f"makes images {m}.", "source": "wumin"})

    out, n = [], 0
    for k in kept:
        if k.get("type") == "suggest_lora":
            n += 1
            if n > MAX_SUGGESTIONS:
                reject(k, "only the strongest suggestions are shown")
                continue
        out.append(k)
    return out, rejected


def catalog_lines(profiles: dict[str, dict], traits: dict | None = None) -> list[dict]:
    """What the LLM is told about installed LoRAs: purpose and medium, not just a name."""
    traits = load_traits() if traits is None else traits
    out = []
    for lid, p in profiles.items():
        tr = traits.get(lid)
        out.append({"id": lid, "category": p.get("category"), "display_name": p.get("display_name", ""),
                    "medium": (tr or {}).get("medium", "unknown"), "purpose": (tr or {}).get("purpose", "unknown")})
    return out
