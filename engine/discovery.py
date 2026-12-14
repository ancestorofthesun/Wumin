"""Character discovery (final milestone): spot character names in a description and find their LoRAs.

Only text that looks like a name is searched: Capitalised Words (not a sentence's first plain word, not common
capitalised words), "name (series)" as booru prompts write it, and "X from Y". Ordinary lowercase words are never
searched. A Civitai result counts only when it is a character LoRA for the current model family whose name or
trigger words contain the name; LoRAs of real people are left out. Installed LoRAs are found by Civitai version or
model, and by their trigger words, so this also works offline for what you already have.
"""

from __future__ import annotations

import re
import threading
import time

from engine.providers.civitai import ARCH_TO_BASES
from engine.providers.http import get_json

API = "https://civitai.com/api/v1"
_cache: dict[tuple, tuple[float, list]] = {}
_lock = threading.Lock()
CACHE_S = 3600

COMMON = {w.lower() for w in """I A An The In On At Of And Or But With Without From To Into By For As Is Are Was Were Be
This That These Those It Its He She They We You My Your His Her Their Our Me Him Them Us
Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February March April May June July August September
October November December Christmas Halloween Easter Spring Summer Autumn Fall Winter Morning Evening Night Day
North South East West Red Blue Green Yellow Black White Purple Pink Orange Brown Gray Grey Gold Silver
Japanese Chinese Korean English French German Italian Spanish Russian American European Asian African Victorian Gothic
Anime Manga Pixel Art Style Portrait Photo Photograph Painting Drawing Sketch Render Illustration Cinematic
Man Woman Girl Boy Person People King Queen Prince Princess Knight Samurai Ninja Wizard Witch Warrior Soldier
Dragon Cat Dog Fox Wolf Bird City Forest Mountain River Sea Ocean Lake Castle Temple Village Street Room House
Full Body Upper Close Up Wide Shot Background Masterpiece Best Quality""".split()}

NAME_RX = re.compile(r"\b([A-Z][a-zà-ÿ'’-]+(?:\s+[A-Z][a-zà-ÿ'’-]+){0,2})\b")
BOORU_RX = re.compile(r"\b([a-z][\w'’ .-]{1,40}?)\s*\\?\(([\w'’ .:&-]{2,40})\\?\)")
FROM_RX = re.compile(r"\b([A-Za-z][\w'’-]+(?:\s+[A-Z][\w'’-]+)?)\s+from\s+([A-Z][\w'’:-]+(?:\s+[A-Z][\w'’:-]+){0,3})")
STARTERS = {w.lower() for w in """Draw Make Create Show Generate Picture Image Render Paint Imagine Two Three Four Some
Several Many Close Beautiful Cute Young Old Little Big Small Tall Short Happy Sad Angry Lonely Epic Dark Bright
Inside Outside Under Over Behind Near Here There When While After Before Then Now Please""".split()}


def candidates(text: str, limit: int = 3) -> list[dict]:
    """[{"name", "series"|None, "why"}] in the order found, at most `limit`."""
    text = (text or "")[:2000]
    found: list[dict] = []

    def add(name: str, series: str | None, why: str):
        n = re.sub(r"\s+", " ", name).strip(" ,.;:'’")
        if len(n) < 3 or n.lower() in COMMON or all(w.lower() in COMMON for w in n.split()):
            return
        if any(f["name"].lower() == n.lower() for f in found):
            return
        found.append({"name": n, "series": series.strip() if series else None, "why": why})

    for m in BOORU_RX.finditer(text):
        add(m.group(1), m.group(2), "name (series)")
    for m in FROM_RX.finditer(text):
        add(m.group(1), m.group(2), "X from Y")
    series = {f["series"].lower() for f in found if f["series"]}
    for sent in re.split(r"(?<=[.!?\n])\s+", text):
        for m in NAME_RX.finditer(sent):
            words = m.group(1).split()
            if m.group(1).lower() in series:
                continue
            if m.start() < 2:
                # a sentence's first word is capitalised anyway: keep it only when it can't be a plain English word
                first = words[0].lower()
                if first in STARTERS or first.endswith(("ing", "ed", "ly")):
                    if len(words) == 1:
                        continue
                    m_words = words[1:]
                    add(" ".join(m_words), None, "Capitalised name")
                    continue
            add(m.group(1), None, "Capitalised name")
    return found[:limit]


def _words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).split()


def _matches(name: str, model: dict, version: dict) -> bool:
    """The character's name must be in the LoRA's title, and in its trigger words when it has any: a LoRA for
    another character of the same series ("Fern ... Sousou no Frieren") or one that merely mentions the word
    ("Tokyo Ghoul" for "Tokyo") doesn't count."""
    key = _words(name)
    if not key or not all(w in _words(model.get("name") or "") for w in key):
        return False
    trig = [w for t in version.get("trainedWords") or [] for w in _words(t)]
    return not trig or all(w in trig for w in key)


def search(name: str, architecture: str, *, installed_by_version: dict[str, str], installed_by_model: dict[str, str],
           allow_nsfw: bool = False, opener=None) -> list[dict]:
    """Character LoRAs for `name` on Civitai, for this model family, best first (at most 3)."""
    bases = ARCH_TO_BASES.get(architecture)
    if not bases:
        return []
    ck = (name.lower(), architecture, allow_nsfw)
    with _lock:
        hit = _cache.get(ck)
        if hit and time.time() - hit[0] < CACHE_S:
            return hit[1]
    data = get_json("civitai", f"{API}/models", params={"query": name[:80], "types": ["LORA", "LoCon"], "baseModels": bases,
                                                        "limit": 12, "sort": "Most Downloaded",
                                                        "nsfw": "true" if allow_nsfw else "false"}, opener=opener)
    out = []
    for m in (data or {}).get("items") or []:
        if m.get("poi"):
            continue                       # real people: never offered
        tags = [str(t).lower() for t in m.get("tags") or []]
        v = next((mv for mv in m.get("modelVersions") or [] if mv.get("baseModel") in bases), None)
        if not v or not _matches(name, m, v):
            continue
        if tags and "character" not in tags and "characters" not in tags:
            continue
        f = next((x for x in v.get("files") or [] if x.get("primary")), (v.get("files") or [None])[0]) or {}
        vid, mid = str(v.get("id")), str(m.get("id"))
        out.append({"model_id": mid, "version_id": vid, "name": m.get("name"), "version": v.get("name"),
                    "trained_words": (v.get("trainedWords") or [])[:4], "bytes": int((f.get("sizeKB") or 0) * 1024),
                    "downloads": (m.get("stats") or {}).get("downloadCount"),
                    "installed_id": installed_by_version.get(vid) or installed_by_model.get(mid),
                    "page": f"https://civitai.com/models/{mid}?modelVersionId={vid}"})
        if len(out) >= 3:
            break
    with _lock:
        _cache[ck] = (time.time(), out)
    return out


def local_matches(name: str, profiles: dict[str, dict], architecture: str) -> list[dict]:
    """Installed character LoRAs whose name or trigger words contain the name (no network)."""
    key = [w for w in re.sub(r"[^a-z0-9]+", " ", name.lower()).split() if w]
    out = []
    for pid, p in profiles.items():
        if p.get("category") != "character" or p.get("architecture") not in (architecture, None, "unknown"):
            continue
        hay = re.sub(r"[^a-z0-9]+", " ", " ".join([pid, p.get("display_name") or "", *(p.get("triggers") or [])]).lower()).split()
        if key and all(w in hay for w in key):
            out.append({"installed_id": pid, "name": p.get("display_name") or pid, "trained_words": (p.get("triggers") or [])[:4]})
    return out[:3]
