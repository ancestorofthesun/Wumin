"""Civitai: public REST API (https://civitai.com/api/v1), no scraping.

Browsing works without an account. Some creators allow downloads only for signed-in users; those need the user's
API key (Settings), sent as a Bearer header and never put in a URL that is logged or shown.

Everything returned to the app is normalised here: the UI never sees raw API objects, and every string from
Civitai is treated as untrusted (HTML descriptions are reduced to plain text, file names are sanitised, URLs are
checked against the hosts Civitai uses).
"""

from __future__ import annotations

import html
import re
import urllib.parse

from engine.errors import ProviderError
from engine.providers.http import get_json

API = "https://civitai.com/api/v1"
# civitai.red is Civitai's adult-content domain: same API and files, its own download host.
DOWNLOAD_HOSTS = ("civitai.com", "civitai.red")
IMAGE_HOSTS = ("image.civitai.com",)

# Civitai "baseModel" -> Wumin architecture id. Anything else is shown but marked unsupported.
BASE_TO_ARCH = {
    "anima": "anima", "illustrious": "illustrious", "noobai": "noobai", "pony": "pony",
    "sdxl 1.0": "sdxl", "sdxl 0.9": "sdxl", "sdxl turbo": "sdxl", "sdxl lightning": "sdxl", "sdxl hyper": "sdxl",
    "sd 1.5": "sd15", "sd 1.5 lcm": "sd15", "sd 1.5 hyper": "sd15", "sd 1.4": "sd15",
    "sd 2.0": "sd2", "sd 2.1": "sd2", "flux.1 d": "flux", "flux.1 s": "flux", "flux.1 kontext": "flux",
    "flux.2 d": "flux", "chroma": "chroma", "sd 3": "sd3", "sd 3.5": "sd3", "sd 3.5 medium": "sd3",
    "sd 3.5 large": "sd3", "qwen": "qwen_image", "wan video": "wan", "wan video 2.2 t2v-a14b": "wan",
    "lumina": "lumina", "zimageturbo": "lumina", "hidream": "hidream",
}
# Wumin architecture -> Civitai baseModels filter values
ARCH_TO_BASES = {
    "anima": ["Anima"], "illustrious": ["Illustrious"], "noobai": ["NoobAI"], "pony": ["Pony"],
    "sdxl": ["SDXL 1.0", "SDXL Turbo", "SDXL Lightning", "SDXL Hyper"], "sd15": ["SD 1.5"],
}
TYPES = {"checkpoint": ["Checkpoint"], "lora": ["LORA", "LoCon", "DoRA"]}
TYPE_FROM_API = {"checkpoint": "checkpoint", "lora": "lora", "locon": "lora", "dora": "lora",
                 "textualinversion": "embedding", "vae": "vae", "upscaler": "upscaler", "controlnet": "controlnet"}
SORTS = {"popular": "Most Downloaded", "rated": "Highest Rated", "newest": "Newest"}
# Image nsfwLevel is a bit flag: 1 PG, 2 PG-13, 4 R, 8 X, 16 XXX.
SAFE_LEVEL, MATURE_LEVEL, ALL_LEVELS = 1, 4, 31
LEVEL_NAMES = {"none": 1, "pg": 1, "soft": 2, "pg13": 2, "mature": 4, "r": 4, "x": 8, "xxx": 16}
IMAGE_SORTS = {"reactions": "Most Reactions", "newest": "Newest", "comments": "Most Comments"}


def level_of(im: dict) -> int:
    """An image's rating as Civitai's bit value. Unknown ratings count as the strictest, so they stay hidden."""
    lvl = im.get("nsfwLevel")
    if isinstance(lvl, int) and not isinstance(lvl, bool) and lvl > 0:
        return lvl
    if isinstance(lvl, str) and lvl.strip().lower() in LEVEL_NAMES:
        return LEVEL_NAMES[lvl.strip().lower()]
    if im.get("nsfw") is False and lvl is None:
        return 1
    return 16


def arch_of_base(base: str | None) -> str:
    return BASE_TO_ARCH.get((base or "").strip().lower(), "unknown")


def plain_text(desc: str | None, limit: int = 4000) -> str:
    """Civitai descriptions are HTML written by uploaders: keep the words, drop all markup."""
    if not desc:
        return ""
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", desc)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", t)
    t = re.sub(r"(?i)<li[^>]*>", "• ", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    t = re.sub(r"\n\s*\n\s*\n+", "\n\n", t).strip()
    return t[:limit] + ("…" if len(t) > limit else "")


_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_filename(name: str, fallback: str = "model.safetensors") -> str:
    """A file name that is safe to create inside a Forge model folder: no path parts, no reserved characters."""
    n = (name or "").replace("\\", "/").split("/")[-1]
    n = _BAD_NAME.sub("_", n).strip(" .")
    stem, dot, ext = n.rpartition(".")
    if not dot:
        stem, ext = n, ""
    if stem.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        stem = "_" + stem
    n = f"{stem[:150]}.{ext[:16]}" if ext else stem[:150]
    return n if n and n not in (".", "..") else fallback


def _host_ok(url: str, hosts) -> bool:
    try:
        p = urllib.parse.urlparse(url)
    except ValueError:
        return False
    return p.scheme == "https" and (p.hostname or "").lower() in hosts


def preview_url(url: str | None, width: int = 450) -> str | None:
    """A resized preview instead of the original upload (Civitai's image CDN takes width=N in the path)."""
    if not url or not _host_ok(url, IMAGE_HOSTS):
        return None
    return re.sub(r"/(original=true|width=\d+)/", f"/width={int(width)}/", url, count=1)


def _images(raw_images, max_level: int) -> tuple[list[dict], int]:
    out, hidden = [], 0
    for im in raw_images or []:
        if (im.get("type") or "image") != "image":
            continue
        lvl = level_of(im)
        u = preview_url(im.get("url"))
        if not u:
            continue
        if lvl > max_level:
            hidden += 1
            continue
        out.append({"url": u, "width": im.get("width"), "height": im.get("height")})
    return out[:12], hidden


def _file(f: dict, version_id) -> dict:
    meta = f.get("metadata") or {}
    hashes = {k.lower(): str(v).lower() for k, v in (f.get("hashes") or {}).items() if isinstance(v, str)}
    fmt = {"safetensor": "safetensors", "pickletensor": "pickle", "gguf": "gguf"}.get(str(meta.get("format", "")).lower(),
                                                                                       str(meta.get("format") or "other").lower())
    url = f.get("downloadUrl") or f"https://civitai.com/api/download/models/{version_id}"
    return {"id": f.get("id"), "name": safe_filename(f.get("name") or ""), "bytes": int(float(f.get("sizeKB") or 0) * 1024),
            "format": fmt, "precision": meta.get("fp"), "size_variant": meta.get("size"), "primary": bool(f.get("primary")),
            "type": f.get("type") or "Model", "sha256": hashes.get("sha256"), "autov2": hashes.get("autov2"),
            "scan": {"pickle": f.get("pickleScanResult"), "virus": f.get("virusScanResult")},
            "download_url": url if _host_ok(url, DOWNLOAD_HOSTS) else None}


def _version(v: dict, max_level: int, model_type: str | None = None) -> dict:
    files = [_file(f, v.get("id")) for f in v.get("files") or []]
    files.sort(key=lambda f: (not f["primary"], f["format"] != "safetensors"))
    imgs, hidden = _images(v.get("images"), max_level)
    base = v.get("baseModel")
    return {"id": str(v.get("id")), "name": str(v.get("name") or "")[:120], "base_model": base, "architecture": arch_of_base(base),
            "published": v.get("publishedAt") or v.get("createdAt"), "trained_words": [str(w)[:200] for w in (v.get("trainedWords") or [])][:40],
            "description": plain_text(v.get("description"), 2000), "files": files, "images": imgs, "hidden_images": hidden,
            "early_access": bool(v.get("earlyAccessEndsAt") or (v.get("availability") == "EarlyAccess")),
            "downloads": (v.get("stats") or {}).get("downloadCount"), "type": model_type}


def _model(m: dict, max_level: int, *, full: bool) -> dict:
    typ = TYPE_FROM_API.get(str(m.get("type") or "").lower(), "other")
    versions = [_version(v, max_level, typ) for v in (m.get("modelVersions") or [])]
    latest = versions[0] if versions else None
    stats = m.get("stats") or {}
    cover = next((v["images"][0] for v in versions if v["images"]), None)
    out = {"provider": "civitai", "id": str(m.get("id")), "name": str(m.get("name") or "")[:200], "type": typ,
           "creator": ((m.get("creator") or {}).get("username") or "")[:80], "tags": [str(t)[:40] for t in (m.get("tags") or [])][:10],
           "architecture": latest["architecture"] if latest else "unknown", "base_model": latest["base_model"] if latest else None,
           "downloads": stats.get("downloadCount"), "likes": stats.get("thumbsUpCount"),
           "nsfw": bool(m.get("nsfw")), "real_person": bool(m.get("poi")), "cover": cover,
           "latest_version": {k: latest[k] for k in ("id", "name", "base_model", "architecture")} | {
               "bytes": (latest["files"][0]["bytes"] if latest["files"] else None)} if latest else None,
           "url": f"https://civitai.com/models/{m.get('id')}",
           # (sha256, bytes) of every file, so the engine can mark what's installed; removed before reaching the app
           "_hashes": [(f["sha256"], f["bytes"]) for v in versions for f in v["files"] if f.get("sha256")]}
    if full:
        out["description"] = plain_text(m.get("description"))
        out["versions"] = versions
    return out


class Civitai:
    def __init__(self, *, api: str = API, opener=None, max_image_level: int = SAFE_LEVEL):
        self.api = api.rstrip("/")
        self.opener = opener
        self.max_level = max_image_level

    def _get(self, path: str, params: dict | None = None, what: str = ""):
        try:
            return get_json("civitai", self.api + path, params=params, opener=self.opener)
        except ProviderError as e:
            if e.details.get("reason") == "not_found" and what:
                e.message = f"Civitai doesn't have {what} (it may have been removed)."
                e.args = (e.message,)
            raise

    def search(self, *, query: str = "", kind: str = "lora", architecture: str | None = None, sort: str = "popular",
               cursor: str | None = None, limit: int = 24, allow_nsfw: bool = False) -> dict:
        params = {"limit": max(1, min(int(limit), 60)), "types": TYPES.get(kind, ["LORA"]), "sort": SORTS.get(sort, SORTS["popular"]),
                  "nsfw": "true" if allow_nsfw else "false", "query": (query or "").strip()[:120] or None,
                  "baseModels": ARCH_TO_BASES.get(architecture or "", None), "cursor": cursor or None}
        data = self._get("/models", params)
        if not isinstance(data, dict):
            raise ProviderError("Civitai sent an answer Wumin couldn't read.", details={"provider": "civitai", "reason": "bad_response"})
        items = [_model(m, self.max_level, full=False) for m in data.get("items") or [] if isinstance(m, dict)]
        meta = data.get("metadata") or {}
        nxt = meta.get("nextCursor")
        return {"items": items, "next_cursor": str(nxt) if nxt not in (None, "") else None}

    def model(self, model_id: str) -> dict:
        if not str(model_id).isdigit():
            raise ProviderError("That isn't a Civitai model number.", details={"provider": "civitai", "reason": "not_found"})
        return _model(self._get(f"/models/{model_id}", what="that model"), self.max_level, full=True)

    def version(self, version_id: str, *, real_names: bool = True) -> dict:
        if not str(version_id).isdigit():
            raise ProviderError("That isn't a Civitai version number.", details={"provider": "civitai", "reason": "not_found"})
        v = self._get(f"/model-versions/{version_id}", what="that version")
        out = _version(v, self.max_level, TYPE_FROM_API.get(str((v.get("model") or {}).get("type", "")).lower()))
        out.update(model_id=str(v.get("modelId")), model_name=str((v.get("model") or {}).get("name") or "")[:200],
                   type=out.get("type") or TYPE_FROM_API.get(str((v.get("model") or {}).get("type", "")).lower()))
        if real_names:
            self._real_file_names(out)
        return out

    def _real_file_names(self, out: dict) -> None:
        """Civitai's /model-versions endpoint can report a generic file name ("Checkpoint.safetensors") where /models
        has the creator's real one (seen live for WAI-Illustrious v17). Take the real names by file id when we can."""
        mid = out.get("model_id")
        if not str(mid or "").isdigit():
            return
        try:
            m = self._get(f"/models/{mid}", what="that model")
        except ProviderError:
            return
        names = {}
        for mv in m.get("modelVersions") or []:
            if str(mv.get("id")) == out["id"]:
                names = {f.get("id"): safe_filename(f.get("name") or "") for f in mv.get("files") or [] if f.get("name")}
        for f in out["files"]:
            if names.get(f["id"]):
                f["name"] = names[f["id"]]

    def images(self, version_id: str, *, sort: str = "reactions", cursor: str | None = None, allow_nsfw: bool = False,
               limit: int = 24) -> dict:
        """Pictures people posted with this version, with the prompts and settings they used when they shared them."""
        if not str(version_id).isdigit():
            raise ProviderError("That isn't a Civitai version number.", details={"provider": "civitai", "reason": "not_found"})
        data = self._get("/images", {"modelVersionId": version_id, "withMeta": "true", "limit": max(1, min(int(limit), 60)),
                                     "sort": IMAGE_SORTS.get(sort, IMAGE_SORTS["reactions"]), "nsfw": "X" if allow_nsfw else "None",
                                     "cursor": cursor or None}, what="pictures for that version")
        if not isinstance(data, dict):
            raise ProviderError("Civitai sent an answer Wumin couldn't read.", details={"provider": "civitai", "reason": "bad_response"})
        items, hidden = [], 0
        for im in data.get("items") or []:
            if not isinstance(im, dict) or (im.get("type") or "image") != "image" or not str(im.get("id") or "").isdigit():
                continue
            lvl = level_of(im)
            if lvl > self.max_level:
                hidden += 1
                continue
            thumb, full = preview_url(im.get("url"), 450), preview_url(im.get("url"), 1280)
            if not thumb:
                continue
            st = im.get("stats") or {}
            items.append({"id": str(im["id"]), "thumb": thumb, "full": full, "width": _num(im.get("width"), int),
                          "height": _num(im.get("height"), int), "user": _txt(im.get("username"), 80), "level": lvl,
                          "reactions": sum(int(st.get(k) or 0) for k in ("likeCount", "heartCount", "laughCount", "cryCount")),
                          "page": f"https://civitai.com/images/{im['id']}", "meta": image_meta(im.get("meta"))})
        nxt = (data.get("metadata") or {}).get("nextCursor")
        return {"items": items, "hidden": hidden, "next_cursor": str(nxt)[:120] if nxt not in (None, "") else None}

    def by_hash(self, sha256: str) -> dict | None:
        """The Civitai version a file belongs to, or None if Civitai doesn't know the file."""
        if not re.fullmatch(r"[0-9a-fA-F]{8,64}", sha256 or ""):   # SHA256, AutoV2 (10), CRC32, Blake3 all work there
            return None
        try:
            v = self._get(f"/model-versions/by-hash/{sha256}")
        except ProviderError as e:
            if e.details.get("reason") == "not_found":
                return None
            raise
        out = _version(v, self.max_level, TYPE_FROM_API.get(str((v.get("model") or {}).get("type", "")).lower()))
        out.update(model_id=str(v.get("modelId")), model_name=str((v.get("model") or {}).get("name") or "")[:200],
                   real_person=bool((v.get("model") or {}).get("poi")))
        return out


def _txt(v, limit: int = 200) -> str | None:
    if v is None or isinstance(v, (dict, list)):
        return None
    t = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", str(v)).strip()
    return t[:limit] or None


def _num(v, typ=float):
    try:
        n = typ(float(str(v).strip()))
    except (TypeError, ValueError):
        return None
    return n if abs(n) < 1e15 else None


# Keys image_meta() reads itself; everything else that is a plain value goes to "more"
_META_USED = {"prompt", "negativePrompt", "seed", "steps", "cfgScale", "sampler", "Schedule type", "scheduler", "clipSkip",
              "Clip skip", "width", "height", "Size", "Model", "Hires upscaler", "Hires upscale", "Hires steps",
              "Denoising strength", "resources", "civitaiResources", "hashes", "Model hash", "Created Date", "workflow",
              "Version", "ecosystem", "extra", "priority", "quantity", "outputFormat", "aspectRatio", "enhancedCompatibility",
              "TI hashes", "Lora hashes", "comfy", "nodes"}


def image_meta(meta) -> dict | None:
    """The generation data people post with their images, reduced to plain, bounded values. None when there is none."""
    if not isinstance(meta, dict):
        return None
    if "prompt" not in meta and isinstance(meta.get("meta"), dict):      # the modelId feed nests it once more
        meta = meta["meta"]
    prompt = _txt(meta.get("prompt"), 6000)
    if not prompt:
        return None
    w, h = _num(meta.get("width"), int), _num(meta.get("height"), int)
    size = _txt(meta.get("Size"), 20)
    if (not w or not h) and size and re.fullmatch(r"\d{2,5}x\d{2,5}", size):
        w, h = (int(x) for x in size.split("x"))
    resources, seen = [], set()
    for r in (meta.get("resources") or []) + (meta.get("civitaiResources") or []):
        if not isinstance(r, dict):
            continue
        name = _txt(r.get("name") or r.get("modelVersionName") or r.get("modelName"), 120)
        typ = (_txt(r.get("type"), 30) or "").lower()
        key = (name or str(r.get("modelVersionId")), typ)
        if key in seen or (not name and not r.get("modelVersionId")):
            continue
        seen.add(key)
        hsh = str(r.get("hash") or "").strip().lower()
        resources.append({"name": name, "type": typ or None, "weight": _num(r.get("weight") if r.get("weight") is not None else r.get("strength")),
                          "version_id": str(r["modelVersionId"]) if str(r.get("modelVersionId") or "").isdigit() else None,
                          "hash": hsh if re.fullmatch(r"[0-9a-f]{8,64}", hsh) else None})
    # A1111/Forge posts: "hashes": {"model": "...", "lora:name": "..."} and "Lora hashes": "name: hash, name2: hash2"
    extra_hashes = {}
    if isinstance(meta.get("hashes"), dict):
        for k, v in meta["hashes"].items():
            extra_hashes[str(k)] = str(v)
    if isinstance(meta.get("Lora hashes"), str):
        for part in meta["Lora hashes"].split(","):
            if ":" in part:
                n, hv = part.rsplit(":", 1)
                extra_hashes["lora:" + n.strip()] = hv.strip()
    have = {r["hash"] for r in resources if r["hash"]}
    for k, v in extra_hashes.items():
        hv = v.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{8,64}", hv) or hv in have:
            continue
        typ, _, nm = k.partition(":")
        if typ not in ("model", "lora", "embed"):
            continue
        have.add(hv)
        resources.append({"name": _txt(nm or meta.get("Model"), 120), "type": "model" if typ == "model" else typ,
                          "weight": None, "version_id": None, "hash": hv})
    hires = None
    if meta.get("Hires upscaler") or meta.get("Hires upscale"):
        hires = {"upscaler": _txt(meta.get("Hires upscaler"), 80), "scale": _num(meta.get("Hires upscale")),
                 "steps": _num(meta.get("Hires steps"), int), "denoise": _num(meta.get("Denoising strength"))}
    more = []
    for k, v in meta.items():
        if k in _META_USED or k.startswith("ADetailer") or not isinstance(k, str):
            continue
        t = _txt(v, 200)
        if t:
            more.append([k[:60], t])
    return {"prompt": prompt, "negative": _txt(meta.get("negativePrompt"), 4000), "seed": _num(meta.get("seed"), int),
            "steps": _num(meta.get("steps"), int), "cfg": _num(meta.get("cfgScale")), "sampler": _txt(meta.get("sampler"), 60),
            "scheduler": _txt(meta.get("Schedule type") or meta.get("scheduler"), 60),
            "clip_skip": _num(meta.get("clipSkip") or meta.get("Clip skip"), int), "width": w, "height": h,
            "model": _txt(meta.get("Model"), 120), "hires": hires, "resources": resources[:20],
            "face_fix": any(k.startswith("ADetailer") for k in meta), "more": more[:30]}


def parse_link(text: str) -> dict | None:
    """civitai.com/models/123 or …/models/123?modelVersionId=456 -> ids."""
    m = re.search(r"civitai\.(?:com|red)/models/(\d+)", text or "")
    if not m:
        return None
    v = re.search(r"modelVersionId=(\d+)", text)
    return {"model_id": m.group(1), "version_id": v.group(1) if v else None}
