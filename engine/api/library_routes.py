"""Stage 4 API: model library, discovery (Civitai, Hugging Face), downloads and installs, credentials, image import
and history deletion. Mixed into EngineAPI (engine.api.server).

Security notes (in addition to the server's token / Host / Origin checks):
  * provider requests are built by the engine from ids; a URL from the client is only ever parsed for ids;
  * preview images are fetched only from Civitai's image host and cached; nothing else can be proxied;
  * /library/files/reveal and /library/files/delete take a kind and a file *name* only: the file is looked up among
    Forge's own model files of that kind, so they can't reach anything else on the computer;
  * the only routes that take a filesystem path are /install/inspect and /downloads with source=local (files
    dropped on the window). The path must be an existing, regular model file; it is only read, never changed
    (deleted only when the user explicitly ticks "delete the original"), and it can't point into Forge's own
    model folders;
  * API keys go in, never out: only "set" and the last 4 characters are returned.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from engine.errors import DownloadError, EngineError, NotFound, ProviderError, UserError as ValidationError
from engine.library import inspect as insp
from engine.util import credentials

IMPORT_MAX_BODY = 96 * 1024 * 1024
IMPORT_MAX_SIDE = 8192
IMPORT_MAX_PIXELS = 40_000_000
PREVIEW_MAX = 6 * 1024 * 1024


def _api_error():
    from engine.api.server import ApiError  # noqa: PLC0415
    return ApiError


class LibraryRoutes:
    # set up by EngineAPI.__init__ -> _init_library()
    def _init_library(self):
        from engine.downloads.manager import DownloadManager  # noqa: PLC0415
        from engine.paths import data_dir  # noqa: PLC0415
        svc = self.svc
        dl = (svc.settings.get("downloads") or {})
        temp = Path(dl["temp_dir"]) if dl.get("temp_dir") else None
        self.downloads = DownloadManager(data_dir=data_dir(), dest_dir_for=lambda k: svc.library.dir_for(k),
                                         find_duplicate=lambda sha, size: svc.library.find_duplicate(sha, size),
                                         on_installed=self._on_installed, concurrency=int(dl.get("concurrency") or 1),
                                         temp_dir=temp)
        self._dl_unsub = self.downloads.subscribe(self._broadcast)
        self._lib_stop = threading.Event()
        self._hashing_on = True
        self._lib_thread = threading.Thread(target=self._library_loop, name="library-refresh", daemon=True)
        self._identify_lock = threading.Lock()

    def _start_library(self):
        self.downloads.start()
        self._lib_thread.start()

    def _stop_library(self):
        self._lib_stop.set()
        self._dl_unsub()
        self.downloads.stop()

    def _on_installed(self, job: dict) -> dict:
        out = self.svc.library.after_install(job)
        self._hashing_on = True
        self._broadcast({"type": "library_changed", "kind": job["kind"], "file": Path(job["installed_path"]).name})
        return out

    def _library_loop(self):
        """Rescan Forge's lists after an install, but only between generations (never interrupts one)."""
        while not self._lib_stop.wait(3.0):
            try:
                idle = self.queue.idle()
                done = self.svc.library.forge_refresh_if_idle(idle)
                if done:
                    self._broadcast({"type": "library_changed", "forge_refreshed": done})
                # checksum one not-yet-hashed file per pass, only while nothing generates or downloads (disk is free)
                if idle and not self.downloads.busy() and self._hashing_on:
                    if self.svc.library.hash_next_unknown() is None:
                        self._hashing_on = False          # all known; re-armed when the library changes
                    else:
                        self.svc.library.facts.save()
            except Exception:  # noqa: BLE001
                pass

    # ---- library ---------------------------------------------------------------------------------------------------
    def _loaded_title(self) -> str | None:
        try:
            inst = (self.svc.status().get("forge") or {}).get("instance")
            if not inst:
                return None
            from engine.forge.client import ForgeClient  # noqa: PLC0415
            return ForgeClient(inst["url"], timeout=3).options_read().get("sd_model_checkpoint")
        except Exception:  # noqa: BLE001
            return None

    def r_library(self, req):
        lib = self.svc.library
        loaded = self._loaded_title()
        cks = lib.checkpoints(loaded_title=loaded)
        comps = lib.components()
        hw = self.svc.hardware()
        lib.facts.save()
        return {"checkpoints": cks, "components": comps, "forge_loaded": loaded, "hardware": hw,
                "folders": {k: insp.KIND_LABELS[k] for k in insp.KIND_DIRS}, "pending_forge_refresh": sorted(lib.pending_forge_refresh)}

    def r_library_refresh(self, req):
        lib = self.svc.library
        lib.facts = type(lib.facts)()                 # re-read the cache from disk
        lib.pending_forge_refresh |= {"checkpoint", "lora"}
        self._hashing_on = True
        done = lib.forge_refresh_if_idle(self.queue.idle())
        self.svc.registry._cache.clear()
        self._broadcast({"type": "library_changed", "forge_refreshed": done})
        return {"refreshed": True, "forge_refreshed": done,
                "forge_refresh_waiting": not self.queue.idle()}

    def r_library_identify(self, req):
        b = req.json(dict)
        kind = b.get("kind")
        if kind not in ("checkpoint", "lora"):
            raise ValidationError("kind must be checkpoint or lora.")
        name = str(b.get("file") or "")
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise ValidationError("Bad file name.")
        if not self._identify_lock.acquire(blocking=False):
            raise _api_error()(409, "busy", "Wumin is already identifying a model; wait a moment.")
        try:
            out = self.svc.library.identify(kind, name, online=bool(b.get("online", True)))
        finally:
            self._identify_lock.release()
        self.svc.registry._cache.clear()
        self._broadcast({"type": "library_changed", "kind": kind, "file": name})
        return out

    # ---- discovery -------------------------------------------------------------------------------------------------
    def _civitai(self):
        from engine.providers.civitai import ALL_LEVELS, SAFE_LEVEL, Civitai  # noqa: PLC0415
        nsfw = bool((self.svc.settings.get("downloads") or {}).get("show_nsfw"))
        return Civitai(max_image_level=ALL_LEVELS if nsfw else SAFE_LEVEL), nsfw

    def _mark_installed(self, items: list[dict]) -> None:
        """Which of these you already have, by checksum (only checksums Wumin already knows; nothing is hashed here)."""
        known = self.svc.library.known_hashes()
        for it in items:
            hs = it.pop("_hashes", None) or []
            it["installed"] = sorted({known[h.lower()] for h, _ in hs if h and h.lower() in known})

    def r_discover_civitai(self, req):
        q = req.query
        kind = q.get("kind", "lora")
        if kind not in ("lora", "checkpoint"):
            raise ValidationError("kind must be lora or checkpoint.")
        arch = q.get("arch") or None
        if arch and not re.fullmatch(r"[a-z0-9_]{1,24}", arch):
            raise ValidationError("Bad architecture.")
        cursor = q.get("cursor") or None
        if cursor and not re.fullmatch(r"[\w|.\-]{1,120}", cursor):
            raise ValidationError("Bad cursor.")
        c, mature = self._civitai()
        res = c.search(query=q.get("q", "")[:120], kind=kind, architecture=arch, sort=q.get("sort", "popular"),
                       cursor=cursor, allow_nsfw=mature)
        self._annotate(res["items"])
        self._mark_installed(res["items"])
        res["nsfw"] = mature
        return res

    def r_discover_civitai_model(self, req, mid):
        c, _ = self._civitai()
        m = c.model(mid)
        self._annotate([m])
        self._mark_installed([m])
        for v in m.get("versions") or []:
            for f in v["files"]:
                f["installed_as"] = self.svc.library.find_duplicate(f["sha256"], f["bytes"]) if f.get("sha256") else None
        return m

    def r_discover_civitai_images(self, req, vid):
        q = req.query
        cursor = q.get("cursor") or None
        if cursor and not re.fullmatch(r"[\w|:.\-]{1,120}", cursor):
            raise ValidationError("Bad cursor.")
        sort = q.get("sort", "reactions")
        if sort not in ("reactions", "newest", "comments"):
            raise ValidationError("sort must be reactions, newest or comments.")
        c, nsfw = self._civitai()
        res = c.images(vid, sort=sort, cursor=cursor, allow_nsfw=nsfw)
        res["nsfw"] = nsfw
        return res

    def r_discover_civitai_resources(self, req):
        """Turn the models and LoRAs named in someone's post into Civitai entries: what each is, and whether you have it."""
        raw = req.json(dict).get("resources")
        if not isinstance(raw, list) or len(raw) > 16:
            raise ValidationError("resources must be a list of at most 16 items.")
        c, _ = self._civitai()
        cache = self.__dict__.setdefault("_resource_cache", {})
        out = []
        for r in raw:
            r = r if isinstance(r, dict) else {}
            vid = str(r.get("version_id") or "")
            hsh = str(r.get("hash") or "").lower()
            key = f"v:{vid}" if vid.isdigit() else f"h:{hsh}" if re.fullmatch(r"[0-9a-f]{8,64}", hsh) else None
            item = {"name": str(r.get("name") or "")[:120] or None, "weight": r.get("weight") if isinstance(r.get("weight"), (int, float)) else None,
                    "found": False}
            if key is None:
                item["why"] = "The post doesn't say which Civitai file this is."
                out.append(item)
                continue
            if key not in cache:
                try:
                    v = c.version(vid, real_names=False) if key.startswith("v:") else c.by_hash(hsh)
                    cache[key] = v
                except ProviderError as e:
                    if e.details.get("reason") in ("rate_limited", "unavailable"):
                        raise
                    cache[key] = None
            v = cache.get(key)
            if not v:
                item["why"] = "Civitai doesn't know this file (it may be private or removed)."
                out.append(item)
                continue
            f = next((x for x in v["files"] if x.get("primary")), v["files"][0] if v["files"] else None)
            have = self.svc.library.find_duplicate(f["sha256"], f["bytes"]) if f and f.get("sha256") else None
            if not have and f:
                for x in v["files"]:
                    if x.get("sha256") and (have := self.svc.library.find_duplicate(x["sha256"], x["bytes"])):
                        break
            kind = v.get("type")
            lora_id = None
            checkpoint_id = None
            if have and kind == "lora":
                lora_id = (self.svc.registry.lora_by_file(have) or {}).get("id")
            elif have and kind == "checkpoint":
                checkpoint_id = (self.svc.registry.checkpoint_for_file(have) or {}).get("id")
            item.update(found=True, version_id=v["id"], model_id=v.get("model_id"), model_name=v.get("model_name"),
                        version_name=v.get("name"), type=kind, architecture=v.get("architecture"), installed_as=have,
                        lora_id=lora_id, checkpoint_id=checkpoint_id, bytes=f["bytes"] if f else None,
                        downloadable=bool(f and f.get("download_url") and f.get("format") == "safetensors" and kind in ("lora", "checkpoint")),
                        trained_words=v.get("trained_words", [])[:10])
            out.append(item)
        if len(cache) > 400:
            cache.clear()
        return {"resources": out}

    def r_discover_hf(self, req):
        from engine.providers.huggingface import HuggingFace  # noqa: PLC0415
        kind = req.query.get("kind", "checkpoint")
        if kind not in ("lora", "checkpoint"):
            raise ValidationError("kind must be lora or checkpoint.")
        res = HuggingFace().search(query=req.query.get("q", "")[:120], kind=kind, sort=req.query.get("sort", "popular"))
        self._annotate(res["items"])
        return res

    def r_discover_hf_repo(self, req):
        from engine.providers.huggingface import HuggingFace  # noqa: PLC0415
        hf = HuggingFace()
        repo = hf.repo(req.query.get("repo", ""))
        repo["readme"] = hf.readme(repo["id"], repo.get("revision") or "main")
        for f in repo["files"]:
            f["installed_as"] = self.svc.library.find_duplicate(f["sha256"], f["bytes"]) if f.get("sha256") else None
        self._annotate([repo])
        return repo

    def r_discover_link(self, req):
        from engine.providers import civitai, huggingface  # noqa: PLC0415
        text = str(req.json(dict).get("link") or "")[:500]
        c = civitai.parse_link(text)
        if c:
            return {"provider": "civitai", **c}
        h = huggingface.parse_link(text)
        if h:
            return {"provider": "huggingface", **h}
        raise ValidationError("That isn't a Civitai or Hugging Face model link.")

    def _annotate(self, items: list[dict]) -> None:
        """Whether Wumin can use each result, in plain words."""
        from engine.library.index import ARCH_MODULES, UNSUPPORTED_WHY  # noqa: PLC0415
        have = {c.get("architecture") for c in self.svc.library.checkpoints() if c.get("status") == "ready"}
        for it in items:
            a = it.get("architecture") or "unknown"
            if it.get("type") == "checkpoint":
                ok = a in ARCH_MODULES and a in self.svc.registry.all("architectures")
                it["compat"] = {"ok": ok, "label": f"Works in Wumin ({insp.ARCH_LABELS.get(a, a)})" if ok
                                else UNSUPPORTED_WHY.get(a, UNSUPPORTED_WHY["unknown"])}
            else:
                fam = insp.SDXL_FAMILY if a in insp.SDXL_FAMILY else {a}
                if a == "unknown":
                    it["compat"] = {"ok": None, "label": "Model family not stated; Wumin checks the file before installing."}
                elif have & fam:
                    it["compat"] = {"ok": True, "label": f"For {insp.ARCH_LABELS.get(a, a)}: works with a model you have."}
                else:
                    it["compat"] = {"ok": False, "label": f"For {insp.ARCH_LABELS.get(a, a)}: you have no model of that family."}

    def r_preview(self, req):
        """Civitai preview pictures, fetched by the engine (the app's page may load images only from Wumin)."""
        from engine.providers.civitai import IMAGE_HOSTS  # noqa: PLC0415
        url = req.query.get("u", "")
        if not url.startswith("https://") or (urllib.request.urlparse(url).hostname or "") not in IMAGE_HOSTS or len(url) > 600:
            raise _api_error()(403, "forbidden", "Only Civitai preview images can be shown.")
        return self._preview_bytes(url)

    THUMB_RECHECK_S = 86400.0

    def r_lora_thumb(self, req, lid):
        """Phase 3: an installed LoRA's first preview picture from Civitai, chosen within the preview rating allowed in
        Settings (Safe by default) and kept on disk, so the LoRA picker in Create shows what the LoRA does."""
        from engine.config import store  # noqa: PLC0415
        from engine.paths import data_dir  # noqa: PLC0415
        lid = urllib.parse.unquote(lid)
        prof = self.svc.registry.all("loras").get(lid)
        vid = str(((prof or {}).get("civitai") or {}).get("versionId") or "")
        if not vid.isdigit():
            raise _api_error()(404, "no_preview", "This LoRA has no Civitai page to take a preview from.")
        mature = bool((self.svc.settings.get("downloads") or {}).get("show_mature_previews"))
        key = f"{vid}:{'m' if mature else 's'}"
        idx_path = data_dir() / "cache" / "lora_thumbs.json"
        lock = self.__dict__.setdefault("_thumb_lock", threading.Lock())
        with lock:
            hit = store.read_json(idx_path).get(key)
        if not hit or (hit.get("url") is None and time.time() - hit.get("t", 0) > self.THUMB_RECHECK_S):
            from engine.providers.civitai import MATURE_LEVEL, SAFE_LEVEL, Civitai  # noqa: PLC0415
            failed = getattr(self, "_thumb_fail", {})
            # Civitai unreachable: don't ask again for this LoRA for ten minutes, nor for any LoRA for one minute
            # (a picker full of LoRAs would otherwise wait on each request in turn)
            if time.time() - failed.get(key, 0) < 600 or time.time() < getattr(self, "_thumb_offline_until", 0):
                raise _api_error()(502, "preview_unavailable", "Civitai couldn't be reached for a preview.")
            try:
                ver = Civitai(max_image_level=MATURE_LEVEL if mature else SAFE_LEVEL).version(vid, real_names=False)
            except EngineError as e:
                failed[key] = time.time()
                self._thumb_fail = failed
                if (getattr(e, "details", None) or {}).get("reason") in ("unavailable", "rate_limited"):
                    self._thumb_offline_until = time.time() + 60
                raise _api_error()(502, "preview_unavailable", "Civitai couldn't be reached for a preview.") from None
            civ = Civitai(max_image_level=MATURE_LEVEL if mature else SAFE_LEVEL)
            imgs = ver.get("images") or []
            url = imgs[0]["url"] if imgs else None
            if not url:
                # every preview on the LoRA's page is rated above the setting: the first picture people posted
                # with it that is within the setting, if there is one
                try:
                    posts = civ.images(vid, sort="reactions", allow_nsfw=False, limit=20).get("items") or []
                    url = posts[0]["thumb"] if posts else None
                except EngineError:
                    url = None
            hit = {"url": url, "t": time.time(), "hidden": ver.get("hidden_images", 0)}
            # several pictures are looked up at once: one writer at a time (Windows refuses a replace while
            # another is under way), and a failed save only means asking Civitai again next time
            with lock:
                idx = store.read_json(idx_path)
                idx[key] = hit
                try:
                    store.atomic_write_json(idx_path, idx)
                except OSError:
                    pass
        if not hit.get("url"):
            raise _api_error()(404, "no_preview", "Civitai has no preview for this LoRA within your preview setting.")
        return self._preview_bytes(hit["url"])

    def _preview_bytes(self, url: str):
        from engine.paths import data_dir  # noqa: PLC0415
        cache = data_dir() / "cache" / "previews"
        cache.mkdir(parents=True, exist_ok=True)
        f = cache / (hashlib.sha1(url.encode()).hexdigest() + ".img")
        if f.is_file():
            data = f.read_bytes()
        else:
            from engine.providers.http import UA  # noqa: PLC0415
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
                    ctype = r.headers.get("Content-Type", "")
                    data = r.read(PREVIEW_MAX + 1)
            except Exception:  # noqa: BLE001
                raise _api_error()(502, "preview_unavailable", "The preview couldn't be loaded.") from None
            if len(data) > PREVIEW_MAX or not ctype.startswith("image/"):
                raise _api_error()(502, "preview_unavailable", "The preview isn't a usable picture.")
            try:
                f.write_bytes(data)
            except OSError:
                pass                      # another request is saving the same picture
        ctype = "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/webp" if data[8:12] == b"WEBP" else \
            "image/gif" if data[:4] == b"GIF8" else "image/jpeg" if data[:2] == b"\xff\xd8" else None
        if not ctype:
            raise _api_error()(502, "preview_unavailable", "The preview isn't a usable picture.")
        return (ctype, data, "private, max-age=604800")

    # ---- downloads ---------------------------------------------------------------------------------------------------
    def _plan(self, b: dict) -> dict:
        """Turn {source, ids…} into a concrete file plan. All facts come from the provider or the disk, not the client."""
        from engine.downloads.manager import free_bytes, remote_header, reserve_bytes, same_volume  # noqa: PLC0415
        lib = self.svc.library
        src = b.get("source")
        plan: dict = {"source": src, "notes": []}
        if src == "civitai":
            from engine.providers.civitai import Civitai  # noqa: PLC0415
            vid = str(b.get("version_id") or "")
            ver = Civitai().version(vid)
            files = ver["files"]
            fid = b.get("file_id")
            f = next((x for x in files if str(x["id"]) == str(fid)), None) if fid is not None else (files[0] if files else None)
            if not f:
                raise ValidationError("That version has no downloadable file.")
            if f["format"] != "safetensors":
                raise ValidationError(f"This file is in {f['format']} format. Wumin installs only .safetensors files "
                                      "from the internet (other formats can run code when loaded).")
            if not f.get("download_url"):
                raise ValidationError("Civitai gave no usable download address for this file.")
            kind = {"lora": "lora", "checkpoint": "checkpoint", "vae": "vae", "upscaler": "upscaler"}.get(ver.get("type") or "", None)
            if kind is None:
                raise ValidationError("Wumin installs checkpoints and LoRAs from Civitai.")
            plan.update(kind=kind, title=f"{ver.get('model_name')} · {ver['name']}", file_name=f["name"], url=f["download_url"],
                        total=f["bytes"], expected_sha256=f.get("sha256"), architecture=ver["architecture"],
                        provider={"civitai_model_id": ver.get("model_id"), "civitai_version_id": ver["id"]},
                        meta={"civitai_version": {k: ver.get(k) for k in ("id", "name", "model_id", "model_name", "base_model",
                                                                          "architecture", "trained_words", "description", "images")}
                              | {"tags": []}},
                        scan=f.get("scan"), early_access=ver.get("early_access"))
            if (f.get("scan") or {}).get("virus") not in (None, "Success") or (f.get("scan") or {}).get("pickle") not in (None, "Success"):
                plan["notes"].append("Civitai's safety scan of this file isn't marked as passed.")
        elif src == "huggingface":
            from engine.providers.huggingface import HuggingFace  # noqa: PLC0415
            repo = HuggingFace().repo(str(b.get("repo") or ""))
            f = next((x for x in repo["files"] if x["path"] == b.get("path")), None)
            if not f:
                raise ValidationError("That file isn't in the repository.")
            if not f["usable"]:
                raise ValidationError(f"Wumin can't install this file: {f['why']}.")
            if repo.get("gated") and not credentials.get("huggingface"):
                raise ProviderError("This model is gated: accept its terms on Hugging Face and add your token in Settings.",
                                    details={"provider": "huggingface", "reason": "gated"})
            plan.update(kind=f["kind"], title=f"{repo['id']} · {f['name']}", file_name=f["name"], url=f["download_url"],
                        total=f["bytes"], expected_sha256=f.get("sha256"), architecture=repo["architecture"],
                        provider={"hf_repo": repo["id"], "hf_path": f["path"]}, meta={})
        elif src == "local":
            p = self._local_path(b.get("path"))
            info = insp.inspect_file(p)
            kind = b.get("kind") or info.get("kind")
            if kind not in insp.KIND_DIRS:
                raise ValidationError("Choose what kind of file this is.")
            plan.update(kind=kind, title=p.name, file_name=_safe_name(p.name), local_path=str(p), total=info["bytes"],
                        expected_sha256=None, architecture=info.get("architecture"), provider={}, meta={},
                        delete_original=bool(b.get("delete_original")))
        else:
            raise ValidationError("source must be civitai, huggingface or local.")
        plan["file_name"] = forge_name(plan["file_name"], plan["kind"])
        # an exact copy already installed? (the provider's checksum answers this without touching the file, so a
        # file you already have never asks for a sign-in or a header peek)
        plan["duplicate_of"] = lib.find_duplicate(plan["expected_sha256"], plan.get("total") or 0) if plan.get("expected_sha256") else None
        # what is it, really? (remote: read its header with two small range requests)
        if src != "local" and not plan["duplicate_of"] and plan["file_name"].lower().endswith(".safetensors") and b.get("peek", True):
            try:
                det = remote_header(plan["url"])
                plan["detected"] = det
                if det["kind"] not in ("unknown", plan["kind"]):
                    plan["notes"].append(f"The file is actually a {insp.KIND_LABELS.get(det['kind'], det['kind'])}; it will go to that folder.")
                    plan["kind"] = det["kind"]
                if det["architecture"] != "unknown" and not (plan.get("architecture") in insp.SDXL_FAMILY and det["architecture"] == "sdxl"):
                    if plan.get("architecture") not in (None, "unknown", det["architecture"]):
                        plan["notes"].append(f"The provider says {insp.ARCH_LABELS.get(plan['architecture'])}, but the file is "
                                             f"{insp.ARCH_LABELS.get(det['architecture'])}.")
                    plan["architecture"] = det["architecture"]
            except ProviderError:
                raise
            except DownloadError as e:
                plan["notes"].append(f"Wumin couldn't look inside the file before downloading ({e.message}); it will check it afterwards.")
        dest = lib.dir_for(plan["kind"])
        temp = self.downloads.temp_dir if src != "local" else dest
        free = free_bytes(temp)
        keep = reserve_bytes(temp)
        plan.update(destination=insp.KIND_LABELS[plan["kind"]] + " folder", free_bytes=free, reserve_bytes=keep,
                    enough_space=free - (plan.get("total") or 0) >= keep,
                    hash_available=bool(plan.get("expected_sha256")),
                    resumable=src != "local", architecture_label=insp.ARCH_LABELS.get(plan.get("architecture") or "unknown"))
        if src != "local" and not same_volume(temp, dest):
            dfree = free_bytes(dest)
            plan["enough_space"] = plan["enough_space"] and dfree - (plan.get("total") or 0) >= reserve_bytes(dest)
        plan["name_taken"] = (dest / plan["file_name"]).exists()
        plan["fit"] = self.svc.hardware_fit(plan["kind"], plan.get("architecture") or "unknown", plan.get("total") or 0)
        if plan["kind"] == "checkpoint":
            from engine.library.index import ARCH_MODULES, UNSUPPORTED_WHY  # noqa: PLC0415
            a = plan.get("architecture") or "unknown"
            plan["usable_in_wumin"] = a in ARCH_MODULES
            if a not in ARCH_MODULES:
                plan["notes"].append(UNSUPPORTED_WHY.get(a, UNSUPPORTED_WHY["unknown"]) + " It would be installed in Forge but not offered in Wumin.")
        plan["large"] = (plan.get("total") or 0) >= 1024**3
        return plan

    def r_download_plan(self, req):
        p = self._plan(req.json(dict))
        return {k: v for k, v in p.items() if k not in ("url", "meta")}

    def r_download_create(self, req):
        b = req.json(dict)
        if b.get("confirm") is not True:
            raise ValidationError("Downloads start only after you confirm them (confirm: true).")
        p = self._plan({**b, "peek": False})
        if p.get("duplicate_of") and not b.get("allow_duplicate"):
            raise _api_error()(409, "duplicate", f"You already have this file ({p['duplicate_of']}).", {"duplicate_of": p["duplicate_of"]})
        if not p["enough_space"]:
            gb = 1024**3
            raise _api_error()(507, "insufficient_disk_space",
                               f"Not enough free space: it needs {p['total'] / gb:.1f} GB and Wumin keeps {p['reserve_bytes'] / gb:.0f} GB free.",
                               {"free_bytes": p["free_bytes"], "needed": p["total"]})
        return self.downloads.add(p)

    def r_downloads(self, req):
        return self.downloads.list()

    def r_download_action(self, req, did, action):
        fn = {"pause": self.downloads.pause, "resume": self.downloads.resume, "retry": self.downloads.retry,
              "cancel": self.downloads.cancel}.get(action)
        if not fn:
            raise ValidationError("Unknown action.")
        return fn(did)

    def r_download_delete(self, req, did):
        self.downloads.remove(did)
        return {"removed": did}

    # ---- drag and drop ---------------------------------------------------------------------------------------------------
    def _local_path(self, raw) -> Path:
        if not isinstance(raw, str) or not raw or len(raw) > 1024 or "\x00" in raw:
            raise ValidationError("Bad file path.")
        p = Path(raw)
        if not p.is_absolute():
            raise ValidationError("Bad file path.")
        try:
            rp = p.resolve(strict=True)
        except (OSError, RuntimeError):
            raise NotFound(f"{p.name} isn't there any more.") from None
        if not rp.is_file():
            raise ValidationError(f"{p.name} isn't a file.")
        try:
            models = self.svc.library.models_root().resolve()
            if models in rp.parents:
                raise ValidationError(f"{p.name} is already in Forge's model folders.", details={"reason": "already_installed"})
        except ValidationError:
            raise
        except Exception:  # noqa: BLE001
            pass
        return rp

    def r_install_inspect(self, req):
        """What are these dropped files? Read-only: headers only, no hashing, nothing copied."""
        b = req.json(dict)
        paths = b.get("paths")
        if not isinstance(paths, list) or not paths or len(paths) > 20:
            raise ValidationError("Drop between 1 and 20 files at a time.")
        out = []
        lib = self.svc.library
        for raw in paths:
            item = {"path": raw if isinstance(raw, str) else None, "name": Path(str(raw)).name}
            try:
                p = self._local_path(raw)
                info = insp.inspect_file(p)
                item.update(name=p.name, bytes=info["bytes"], format=info.get("format"), kind=info.get("kind"),
                            architecture=info.get("architecture"), architecture_label=insp.ARCH_LABELS.get(info.get("architecture"), ""),
                            evidence=info.get("evidence"), notes=info.get("notes") or [], error=info.get("error"))
                if info.get("format") in ("unsupported", "invalid"):
                    item["status"] = "unsupported"
                elif info.get("format") != "safetensors" or info.get("kind") == "unknown":
                    item["status"] = "choose_kind"           # Wumin isn't sure: the user decides
                else:
                    item["status"] = "ok"
                if item.get("kind") in insp.KIND_DIRS:
                    dest = lib.dir_for(item["kind"])
                    item["destination"] = insp.KIND_LABELS[item["kind"]] + " folder"
                    item["name_taken"] = (dest / _safe_name(p.name)).exists()
                    from engine.downloads.manager import free_bytes, reserve_bytes  # noqa: PLC0415
                    item["enough_space"] = free_bytes(dest) - info["bytes"] >= reserve_bytes(dest)
                    if item["kind"] == "checkpoint":
                        from engine.library.index import ARCH_MODULES, UNSUPPORTED_WHY  # noqa: PLC0415
                        if item["architecture"] not in ARCH_MODULES:
                            item["notes"].append(UNSUPPORTED_WHY.get(item["architecture"], UNSUPPORTED_WHY["unknown"]))
                        item["fit"] = self.svc.hardware_fit("checkpoint", item["architecture"], info["bytes"])
            except ValidationError as e:
                item.update(status="already_installed" if (e.details or {}).get("reason") == "already_installed" else "unsupported",
                            error=e.message)
            except NotFound as e:
                item.update(status="missing", error=e.message)
            out.append(item)
        return {"files": out, "kinds": insp.KIND_LABELS}

    # ---- credentials ---------------------------------------------------------------------------------------------------
    def r_credentials(self, req):
        return credentials.status()

    def r_credentials_put(self, req):
        b = req.json(dict)
        prov = b.get("provider")
        if prov not in credentials.PROVIDERS:
            raise ValidationError("provider must be civitai or huggingface.")
        key = b.get("key")
        if key is not None and not isinstance(key, str):
            raise ValidationError("key must be text.")
        try:
            credentials.set(prov, key or "")
        except credentials.CredentialError as e:
            raise ValidationError(str(e)) from None
        return credentials.status()

    def r_credentials_test(self, req):
        prov = req.json(dict).get("provider")
        if prov not in credentials.PROVIDERS:
            raise ValidationError("provider must be civitai or huggingface.")
        if not credentials.get(prov):
            return {"ok": False, "message": "No key is saved."}
        from engine.providers.http import get_json  # noqa: PLC0415
        try:
            if prov == "huggingface":
                who = get_json("huggingface", "https://huggingface.co/api/whoami-v2")
                return {"ok": True, "message": f"Signed in to Hugging Face as {str((who or {}).get('name') or 'your account')[:60]}."}
            get_json("civitai", "https://civitai.com/api/v1/models", params={"favorites": "true", "limit": 1})
            return {"ok": True, "message": "Civitai accepted your key."}
        except ProviderError as e:
            return {"ok": False, "message": e.message, "reason": e.details.get("reason")}

    # ---- history: import and delete ----------------------------------------------------------------------------------
    def r_history_import(self, req):
        b = req.json(dict, max_body=IMPORT_MAX_BODY)
        try:
            png = base64.b64decode(str(b.get("png_b64") or ""), validate=True)
        except ValueError:
            raise ValidationError("The picture data isn't valid.") from None
        from engine.storage.png import verify_png  # noqa: PLC0415
        chk = verify_png(png)
        if not chk.get("ok"):
            raise ValidationError(f"The picture couldn't be read: {chk.get('error')}")
        if max(chk["width"], chk["height"]) > IMPORT_MAX_SIDE or chk["width"] * chk["height"] > IMPORT_MAX_PIXELS:
            raise ValidationError(f"The picture is {chk['width']} × {chk['height']}; Wumin takes up to {IMPORT_MAX_SIDE} px "
                                  "on the long side. Import a scaled-down copy instead.", details={"reason": "too_large"})
        orig = b.get("original") if isinstance(b.get("original"), dict) else {}
        original = {"name": str(orig.get("name") or "")[:200], "type": str(orig.get("type") or "")[:60],
                    "bytes": int(orig["bytes"]) if isinstance(orig.get("bytes"), int) else None,
                    "width": int(orig["width"]) if isinstance(orig.get("width"), int) else None,
                    "height": int(orig["height"]) if isinstance(orig.get("height"), int) else None,
                    "scaled": bool(orig.get("scaled")), "imported_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        row, created = self.svc.history.import_image(png, name=original["name"] or "picture", original=original)
        return {"item": row, "created": created}

    def r_history_dependents(self, req, hid):
        self._hist(hid)
        return {"dependents": self.svc.history.dependents(hid)}

    def r_history_delete(self, req, hid):
        rec = self._hist(hid)
        if rec.get("status") in ("pending", "assisting", "generating"):
            raise _api_error()(409, "busy", "This image is still being made; cancel it first.")
        for j in self.queue.list(200):
            r = j.get("request") or {}
            if j.get("state") in ("queued", "running") and r.get("source_history_id") == hid:
                raise _api_error()(409, "busy", "A job in the queue uses this image; wait for it or cancel it first.")
        deps = self.svc.history.dependents(hid)
        force = req.query.get("force") == "1"
        if deps and not force:
            raise _api_error()(409, "has_dependents",
                               f"{len(deps)} other image{'s were' if len(deps) > 1 else ' was'} made from this one. "
                               "Deleting it keeps them, but they lose the link back to it.", {"dependents": deps})
        out = self.svc.history.delete(hid)
        self._broadcast({"type": "history_deleted", "id": hid})
        return out


    # ---- one installed model or LoRA file: show it in Explorer, or delete it ------------------------------------
    FILE_KINDS = ("checkpoint", "lora")

    def _library_file(self, req) -> tuple[str, Path]:
        """The file the user means, found by name among Forge's files of that kind (never a path from the client)."""
        b = req.json(dict)
        kind, name = b.get("kind"), b.get("file")
        if kind not in self.FILE_KINDS or not isinstance(name, str) or not name or len(name) > 260:
            raise ValidationError("Choose a model or LoRA file.")
        try:
            hits = [p for p in self.svc.library.files(kind) if p.name == name]
        except EngineError:
            hits = []
        if not hits:
            raise _api_error()(404, "not_found", "That file isn't in Forge's folder any more. Choose Refresh to update the list.")
        if len(hits) > 1:
            raise _api_error()(409, "ambiguous", "There are several files with this name in Forge's folder, so Wumin won't "
                                                 "guess which one you mean. Use Show in folder to remove the one you don't want.")
        return kind, hits[0]

    def r_library_file_reveal(self, req):
        kind, p = self._library_file(req)
        if os.name != "nt":
            return {"revealed": False, "path": str(p)}
        import subprocess  # noqa: PLC0415
        subprocess.Popen(["explorer.exe", "/select,", str(p)], creationflags=0x08000000)  # CREATE_NO_WINDOW
        return {"revealed": True, "path": str(p)}

    def r_library_file_delete(self, req):
        kind, p = self._library_file(req)
        if not self.queue.idle():
            raise _api_error()(409, "busy", "Wumin is making an image. Delete the file when it has finished.")
        if kind == "checkpoint":
            loaded = self._loaded_title() or ""
            if loaded and loaded.split(" [")[0].replace("\\", "/").split("/")[-1].startswith(p.stem):
                raise _api_error()(409, "in_use", "Forge has this model loaded. Choose another model in Create and make an "
                                                  "image with it, or stop Forge in Settings, then delete it.")
        size = p.stat().st_size
        try:
            p.unlink()
        except FileNotFoundError:
            pass                                        # already gone: the list just needs refreshing
        except PermissionError:
            raise _api_error()(409, "in_use", "Windows says another program is using this file (Forge, or a program that "
                                              "has it open). Close it or stop Forge in Settings, then try again.") from None
        except OSError as e:
            raise _api_error()(500, "delete_failed", f"Wumin couldn't delete the file: {e.strerror or e}") from None
        lib, reg = self.svc.library, self.svc.registry
        prof = reg.lora_by_file(p.name) if kind == "lora" else reg.checkpoint_for_file(p.name)
        if prof and prof.get("_source") == "user" and prof.get("source") == "auto":
            # the profile Wumin wrote when it identified the file goes with it; built-in profiles are never touched
            (reg.user_dir / ("loras" if kind == "lora" else "checkpoints") / f"{prof['id']}.json").unlink(missing_ok=True)
        reg._cache.clear()
        lib.pending_forge_refresh.add(kind)
        lib.forge_refresh_if_idle(self.queue.idle())
        self._broadcast({"type": "library_changed"})
        return {"deleted": p.name, "kind": kind, "bytes": size}


def forge_name(name: str, kind: str) -> str:
    """The name the file is saved under. A doubled extension ("x.safetensors.safetensors", as some Civitai uploads
    have) becomes one. For LoRAs the name without extension must equal the LoRA's id in Wumin, because Forge calls
    a LoRA by that name in the prompt: characters the id can't keep (emoji, brackets) are replaced the same way."""
    stem, dot, ext = name.rpartition(".")
    if not dot:
        return name
    while stem.lower().endswith("." + ext.lower()):
        stem = stem[: -len(ext) - 1]
    if kind == "lora":
        from engine.library.index import slug  # noqa: PLC0415
        stem = slug(stem)
    return f"{stem}.{ext}"


def _safe_name(name: str) -> str:
    from engine.providers.civitai import safe_filename  # noqa: PLC0415
    return safe_filename(name)


LIBRARY_ROUTES = [
    ("GET", r"/loras/([^/]+)/thumb", "r_lora_thumb"),
    ("GET", r"/library", "r_library"), ("POST", r"/library/refresh", "r_library_refresh"),
    ("POST", r"/library/identify", "r_library_identify"),
    ("POST", r"/library/files/reveal", "r_library_file_reveal"), ("POST", r"/library/files/delete", "r_library_file_delete"),
    ("GET", r"/discover/civitai", "r_discover_civitai"), ("GET", r"/discover/civitai/models/(\d{1,12})", "r_discover_civitai_model"),
    ("GET", r"/discover/civitai/versions/(\d{1,12})/images", "r_discover_civitai_images"),
    ("POST", r"/discover/civitai/resources", "r_discover_civitai_resources"),
    ("GET", r"/discover/huggingface", "r_discover_hf"), ("GET", r"/discover/huggingface/repo", "r_discover_hf_repo"),
    ("POST", r"/discover/link", "r_discover_link"), ("GET", r"/preview", "r_preview"),
    ("GET", r"/downloads", "r_downloads"), ("POST", r"/downloads", "r_download_create"),
    ("POST", r"/downloads/plan", "r_download_plan"),
    ("POST", r"/downloads/([0-9_a-f]{20,40})/(pause|resume|retry|cancel)", "r_download_action"),
    ("DELETE", r"/downloads/([0-9_a-f]{20,40})", "r_download_delete"),
    ("POST", r"/install/inspect", "r_install_inspect"),
    ("GET", r"/settings/credentials", "r_credentials"), ("PUT", r"/settings/credentials", "r_credentials_put"),
    ("POST", r"/settings/credentials/test", "r_credentials_test"),
    ("POST", r"/history/import", "r_history_import"),
    ("GET", r"/history/([^/]+)/dependents", "r_history_dependents"), ("DELETE", r"/history/([^/]+)", "r_history_delete"),
]
