"""Hugging Face: model search, repository details and file lists through the public Hub API.

A repository is not "a model": it can hold one single-file checkpoint, several variants, a Diffusers folder layout
(which Forge doesn't load), LoRAs, VAEs, text encoders, GGUF quantisations, PDFs and pictures. Wumin lists the
files one by one, says what each is likely to be and why, and downloads only the file the user picks. What a file
really is gets confirmed by reading its safetensors header before (remote) and after (local) the download.

Gated repositories (the authors require accepting terms) need the user's token and the terms accepted on the
website; Wumin says so instead of failing vaguely.
"""

from __future__ import annotations

import re
import urllib.parse

from engine.errors import ProviderError
from engine.providers.civitai import plain_text, safe_filename
from engine.providers.http import get_json

HUB = "https://huggingface.co"
REPO_RE = re.compile(r"^[A-Za-z0-9][\w.-]{0,95}/[\w.-]{1,96}$")
DIFFUSERS_PARTS = {"unet", "transformer", "text_encoder", "text_encoder_2", "text_encoder_3", "vae", "tokenizer",
                   "tokenizer_2", "scheduler", "feature_extractor", "safety_checker", "image_encoder"}
MODEL_EXT = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf", ".sft")


def check_repo(repo: str) -> str:
    repo = (repo or "").strip().strip("/")
    if not REPO_RE.match(repo) or ".." in repo:
        raise ProviderError("That isn't a Hugging Face model name (it looks like 'owner/name').",
                            details={"provider": "huggingface", "reason": "not_found"})
    return repo


def parse_link(text: str) -> dict | None:
    """huggingface.co/owner/name[/blob|resolve/<rev>/<path>] -> {repo, file?}."""
    m = re.search(r"huggingface\.co/([A-Za-z0-9][\w.-]*/[\w.-]+)(?:/(?:blob|resolve)/[^/]+/(.+))?", text or "")
    if not m:
        return None
    path = urllib.parse.unquote(m.group(2).split("?")[0]) if m.group(2) else None
    return {"repo": m.group(1), "file": path}


def arch_hint(tags: list[str], repo_id: str = "") -> tuple[str, str]:
    """Best guess from repository tags and name. Always labelled as a guess in the UI."""
    t = " ".join(tags or []).lower() + " " + repo_id.lower()
    for needle, arch in (("anima", "anima"), ("illustrious", "illustrious"), ("noobai", "noobai"), ("pony", "pony"),
                         ("flux", "flux"), ("chroma", "chroma"), ("qwen-image", "qwen_image"), ("wan2", "wan"),
                         ("stable-diffusion-xl", "sdxl"), ("sdxl", "sdxl"), ("-xl", "sdxl"), ("stable-diffusion-v1-5", "sd15"),
                         ("sd-1.5", "sd15"), ("sd15", "sd15"), ("stable-diffusion-3", "sd3")):
        if needle in t:
            return arch, f"repository tags / name mention '{needle}'"
    return "unknown", "nothing in the tags says which model family"


def classify(path: str, size: int, repo_tags: list[str]) -> dict:
    """What a file in a repo probably is, and whether Wumin would install it."""
    low = path.lower()
    parts = low.split("/")
    name = parts[-1]
    ext = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    out = {"usable": False, "kind": None, "why": ""}
    if ext not in MODEL_EXT:
        out["why"] = "not a model file"
        return out
    if len(parts) > 1 and parts[-2] in DIFFUSERS_PARTS and "split_files" not in parts:
        out["why"] = f"part of a Diffusers-format model ('{parts[-2]}' folder), which Forge doesn't load on its own"
        return out
    if ext in (".bin", ".pth", ".pt", ".ckpt"):
        out.update(kind=None, why="pickle format: Wumin doesn't install these from the internet (they can run code)")
        return out
    if ext == ".gguf":
        out.update(why="GGUF quantised file: Wumin can't set these up yet")
        return out
    folder = "/".join(parts[:-1])
    if "lora" in folder or "loras" in folder:
        out.update(usable=True, kind="lora", why="in a LoRA folder")
    elif "vae" in folder:
        out.update(usable=True, kind="vae", why="in a VAE folder")
    elif "text_encoder" in folder or "clip" in folder:
        out.update(usable=True, kind="text_encoder", why="in a text-encoder folder")
    elif "diffusion_models" in folder or "checkpoints" in folder or "unet" in folder:
        out.update(usable=True, kind="checkpoint", why="in a diffusion-model folder")
    elif "lora" in " ".join(repo_tags).lower() and size < 1_500_000_000:
        out.update(usable=True, kind="lora", why="the repository is tagged LoRA and the file is LoRA-sized")
    elif size >= 1_500_000_000:
        out.update(usable=True, kind="checkpoint", why="a single large .safetensors file (usually a full model)")
    else:
        out.update(usable=True, kind="lora", why="a small .safetensors file (usually a LoRA); confirmed before installing")
    if "fp32" in name and size > 10_000_000_000:
        out["note"] = "full-precision variant: very large; an fp16 file gives the same images"
    return out


class HuggingFace:
    def __init__(self, *, hub: str = HUB, opener=None):
        self.hub = hub.rstrip("/")
        self.opener = opener

    def _get(self, path: str, params: dict | None = None, what: str = ""):
        try:
            return get_json("huggingface", self.hub + path, params=params, opener=self.opener)
        except ProviderError as e:
            if e.details.get("reason") == "not_found" and what:
                e.message = f"Hugging Face didn't find {what}. It may not exist, or it may be private."
                e.args = (e.message,)
            raise

    def search(self, *, query: str = "", kind: str = "checkpoint", limit: int = 30, sort: str = "popular") -> dict:
        params = {"search": (query or "").strip()[:120] or None, "limit": max(1, min(int(limit), 50)),
                  "sort": {"popular": "downloads", "liked": "likes", "newest": "lastModified"}.get(sort, "downloads"),
                  "direction": "-1", "filter": "lora" if kind == "lora" else "text-to-image"}
        data = self._get("/api/models", params)
        if not isinstance(data, list):
            raise ProviderError("Hugging Face sent an answer Wumin couldn't read.", details={"provider": "huggingface", "reason": "bad_response"})
        items = []
        for m in data:
            if not isinstance(m, dict) or not REPO_RE.match(str(m.get("id", ""))):
                continue
            tags = [str(t)[:60] for t in (m.get("tags") or [])][:30]
            if any(t in ("text-to-video", "video-to-video", "image-to-video") for t in tags + [str(m.get("pipeline_tag"))]):
                continue  # video models are out of scope for an image app
            arch, why = arch_hint(tags, m["id"])
            items.append({"provider": "huggingface", "id": m["id"], "name": m["id"].split("/", 1)[1], "creator": m["id"].split("/", 1)[0],
                          "type": kind, "architecture": arch, "architecture_guess": why, "downloads": m.get("downloads"),
                          "likes": m.get("likes"), "gated": bool(m.get("gated")), "tags": [t for t in tags if ":" not in t][:8],
                          "updated": m.get("lastModified"), "url": f"{HUB}/{m['id']}", "cover": None})
        return {"items": items, "next_cursor": None}

    def repo(self, repo: str) -> dict:
        repo = check_repo(repo)
        info = self._get(f"/api/models/{repo}", {"blobs": "true"}, what=f"'{repo}'")
        if not isinstance(info, dict):
            raise ProviderError("Hugging Face sent an answer Wumin couldn't read.", details={"provider": "huggingface", "reason": "bad_response"})
        tags = [str(t)[:60] for t in (info.get("tags") or [])][:40]
        files, skipped = [], {"not a model file": 0}
        for s in info.get("siblings") or []:
            path = str(s.get("rfilename") or "")
            if not path or ".." in path.split("/") or path.startswith("/"):
                continue
            lfs = s.get("lfs") or {}
            size = int(lfs.get("size") or s.get("size") or 0)
            c = classify(path, size, tags)
            if c["why"] == "not a model file":
                skipped["not a model file"] += 1
                continue
            files.append({"path": path, "name": safe_filename(path.split("/")[-1]), "bytes": size,
                          "sha256": (lfs.get("sha256") or lfs.get("oid") or None), **c,
                          "download_url": f"{HUB}/{repo}/resolve/{info.get('sha') or 'main'}/{urllib.parse.quote(path)}"})
        files.sort(key=lambda f: (not f["usable"], f["kind"] != "checkpoint", -f["bytes"]))
        arch, why = arch_hint(tags, repo)
        card = info.get("cardData") or {}
        return {"provider": "huggingface", "id": repo, "name": repo.split("/", 1)[1], "creator": repo.split("/", 1)[0],
                "architecture": arch, "architecture_guess": why, "gated": info.get("gated") or False,
                "private": bool(info.get("private")), "license": card.get("license_name") or card.get("license"),
                "downloads": info.get("downloads"), "likes": info.get("likes"), "updated": info.get("lastModified"),
                "tags": [t for t in tags if ":" not in t][:12], "files": files, "skipped_files": skipped["not a model file"],
                "diffusers_layout": any("Diffusers-format" in f["why"] for f in files),
                "url": f"{HUB}/{repo}", "revision": info.get("sha")}

    def readme(self, repo: str, revision: str = "main") -> str:
        """The model card as plain text (front matter and markup removed), shortened."""
        repo = check_repo(repo)
        import urllib.request  # noqa: PLC0415
        from engine.providers.http import UA, auth_headers  # noqa: PLC0415
        req = urllib.request.Request(f"{self.hub}/{repo}/raw/{urllib.parse.quote(revision)}/README.md",
                                     headers={"User-Agent": UA, **auth_headers("huggingface")})
        try:
            with (self.opener or urllib.request.build_opener()).open(req, timeout=15) as r:
                text = r.read(400_000).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - a missing card is normal
            return ""
        text = re.sub(r"(?s)^---\n.*?\n---\n", "", text)
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
        text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
        text = re.sub(r"(?m)^#+\s*", "", text)
        text = re.sub(r"```.*?```", "", text, flags=re.S)
        return plain_text(text, 3000)
