"""EngineService: the single facade used by the CLI today and by the desktop app's
local HTTP API later. All orchestration lives here or in engine/jobs, never in the UI."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from engine import i18n
from engine.util.paths import basename

from engine.config import store
from engine.config.resolve import Resolved, resolve
from engine.errors import EngineError, ConfigError, ForgeNotFound, HttpError, ServiceUnavailable
from engine.forge import install as forge_install
from engine.forge.client import ForgeClient
from engine.forge.process import ForgeInstance, ForgeManager
from engine.hardware import gpu
from engine.hardware.arbiter import GpuArbiter
from engine.lmstudio.client import LMStudioClient
from engine.paths import outputs_dir
from engine.profiles.registry import ProfileRegistry
from engine.storage.history import History


def forge_lora_name(prof: dict | None, lid: str) -> str:
    """The name Forge knows a LoRA by: its file name without the extension. Usually the same as Wumin's id, but not
    when the file name has characters an id can't keep (emoji, brackets, "&"), or a doubled extension."""
    f = (prof or {}).get("file")
    return Path(f).stem if f else lid


class EngineService:
    STATUS_TTL_S = 2.0

    def __init__(self, registry: ProfileRegistry | None = None, history: History | None = None):
        self.settings = store.load_app_settings()
        i18n.set_language((self.settings.get("ui") or {}).get("language"))
        self.registry = registry or ProfileRegistry()
        self.history = history or History(out_dir=self.outputs_path())
        self._forge_path: str | None = None
        self._status_cache: tuple[float, dict] | None = None
        self._status_lock = threading.Lock()
        self._last_full_scan = -1e9
        # What this engine started in LM Studio, so closing Wumin can put it back the way it found it.
        self.lm_server_started_here = False
        self.llms_loaded_here: set[str] = set()
        self._installed_llms: tuple[float, list | None] = (0.0, None)
        self._hw_cache: tuple[float, dict] | None = None
        self._library = None

    @property
    def library(self):
        if self._library is None:
            from engine.library.index import Library  # noqa: PLC0415
            self._library = Library(self)
        return self._library

    def hardware(self) -> dict:
        """GPU memory and system memory, cached for a minute (nvidia-smi is slow on Windows)."""
        now = time.monotonic()
        if self._hw_cache and now - self._hw_cache[0] < 60:
            return self._hw_cache[1]
        from engine.hardware import system  # noqa: PLC0415
        hw: dict = {"vram_bytes": None, "gpu": None, "ram_bytes": None}
        try:
            g = (gpu.gpus().get("gpus") or [None])[0]
            if g:
                hw.update(vram_bytes=int(g["memory_total_mib"]) * 1024 * 1024, gpu=g.get("name"))
        except Exception:  # noqa: BLE001
            pass
        try:
            hw["ram_bytes"] = system.memory_info().get("total_bytes")
        except Exception:  # noqa: BLE001
            pass
        self._hw_cache = (now, hw)
        return hw

    def hardware_fit(self, kind: str, architecture: str, file_bytes: int) -> dict:
        from engine.library.fit import estimate  # noqa: PLC0415
        hw = self.hardware()
        return estimate(kind, architecture, file_bytes, vram_bytes=hw.get("vram_bytes"), ram_bytes=hw.get("ram_bytes"),
                        llm_bytes=3 * 1024**3)

    def outputs_path(self) -> Path:
        out = self.settings["outputs"].get("dir")
        return Path(out) if out else outputs_dir()

    # ---- app settings (validated in engine.api.validate.app_settings_patch) -------------------------------
    def update_app_settings(self, patch: dict) -> dict:
        """Apply an already-validated patch, save atomically and make it live. Returns the new settings."""
        new = store.deep_merge(self.settings, patch)
        if "outputs" in patch:
            out = new["outputs"].get("dir")
            target = Path(out) if out else outputs_dir()
            _check_writable(target)
        if (patch.get("downloads") or {}).get("temp_dir"):
            _check_writable(Path(patch["downloads"]["temp_dir"]))
        if patch.get("forge", {}).get("path"):
            if not forge_install.looks_like_forge(Path(patch["forge"]["path"])):
                raise ConfigError("That folder doesn't look like a Forge installation.",
                                  details={"path": patch["forge"]["path"]})
        store.save_app_settings(new)
        self.settings = store.load_app_settings()
        i18n.set_language((self.settings.get("ui") or {}).get("language"))
        if "forge" in patch:
            self._forge_path = None
        if "outputs" in patch:
            self.history = History(out_dir=self.outputs_path())
        self._status_cache = None
        return self.settings

    # ---- Forge -------------------------------------------------------------
    def forge_path(self) -> str:
        if self._forge_path:
            return self._forge_path
        configured = self.settings["forge"].get("path")
        if configured:
            if not forge_install.looks_like_forge(Path(configured)):
                raise ForgeNotFound(f"Configured Forge path is not a Forge install: {configured}")
            self._forge_path = configured
            return configured
        found = [i for i in forge_install.find_installs() if i.is_neo]
        if not found:
            raise ForgeNotFound("No Forge Neo installation found.",
                                hint="Set forge.path in data/config/app_settings.json.")
        self._forge_path = found[0].path
        return self._forge_path

    def forge_manager(self) -> ForgeManager:
        f = self.settings["forge"]
        return ForgeManager(self.forge_path(), preferred_port=int(f["preferred_port"]),
                            startup_timeout=float(f["startup_timeout_s"]))

    def forge_lora_names(self, client: ForgeClient, wanted: set[str] | None = None) -> tuple[list[str], str]:
        """LoRA names as Forge knows them. /sdapi/v1/loras exists only when Forge runs with --api;
        otherwise fall back to scanning models/Lora (Forge names LoRAs by file stem).

        Forge reads its LoRA folder when it starts and when asked to rescan. A LoRA installed while Forge was running
        is on disk but not in Forge's list yet: then Forge is asked to rescan before the list is trusted."""
        try:
            names = [x["name"] for x in client.loras()]
            on_disk = {Path(f["file"]).stem for f in self.installed_lora_files()}
            if wanted and any(w not in names and w in on_disk for w in wanted):
                client.refresh_loras()
                self.library.pending_forge_refresh.discard("lora")
                names = [x["name"] for x in client.loras()]
            return names, "api"
        except HttpError:
            root = Path(self.forge_path()) / "models" / "Lora"
            names = sorted({p.stem for p in root.rglob("*") if p.suffix.lower() in (".safetensors", ".pt", ".ckpt")})
            return names, "filesystem"

    def ensure_forge(self, on_log=None) -> tuple[ForgeInstance, ForgeClient]:
        inst = self.forge_manager().ensure_running(on_log=on_log)
        return inst, ForgeClient(inst.url)

    # ---- LM Studio -----------------------------------------------------------
    def lm(self) -> LMStudioClient:
        return LMStudioClient(self.settings["lmstudio"].get("url"))

    def arbiter(self, forge_client: ForgeClient | None = None) -> GpuArbiter:
        return GpuArbiter(self.settings["arbiter"]["strategy"], lm_client=self.lm(),
                          forge_client_fn=(lambda: forge_client) if forge_client else self._running_forge_client)

    def _running_forge_client(self) -> ForgeClient | None:
        """Client for whatever Forge is running now (engine- or user-started), found when the arbiter needs it.
        Without this, an LLM loaded outside a generation job could not free Forge's checkpoint first."""
        try:
            inst = self.forge_manager().status().get("instance")
        except EngineError:
            return None
        return ForgeClient(inst["url"]) if inst else None

    # ---- status / models -------------------------------------------------------
    def status(self, *, fresh: bool = False) -> dict:
        """Cached for STATUS_TTL_S: the Forge part scans processes (PowerShell) and the GPU part runs nvidia-smi,
        which together take about a second on Windows; a UI that polls must not pay that on every call."""
        now = time.monotonic()
        with self._status_lock:
            if not fresh and self._status_cache and now - self._status_cache[0] < self.STATUS_TTL_S:
                return {**self._status_cache[1], "cached": True}
            t0 = time.perf_counter()
            res = self._status_uncached(fresh=fresh)
            res["took_ms"] = round((time.perf_counter() - t0) * 1000)
            self._status_cache = (time.monotonic(), res)
            return {**res, "cached": False}

    FULL_SCAN_EVERY_S = 120.0       # leftover/stuck Forge processes are looked for at most this often
    INSTALLED_LLMS_TTL_S = 60.0

    def _status_uncached(self, *, fresh: bool = False) -> dict:
        res: dict = {}
        try:
            mgr = self.forge_manager()
            now = time.monotonic()
            light = None
            if not fresh and now - self._last_full_scan < self.FULL_SCAN_EVERY_S:
                light = mgr.status_light()
            if light is None:
                light = mgr.status()
                self._last_full_scan = now
            res["forge"] = {"path": self.forge_path(), **light}
        except ForgeNotFound as e:
            res["forge"] = {"error": e.to_dict()}
        lm = self.lm()
        up = lm.ping()
        res["lmstudio"] = {"url": lm.base, "server_running": up}
        if up:
            res["lmstudio"]["loaded_llms"] = [m["key"] for m in lm.loaded_llms()]
            t, keys = self._installed_llms
            if fresh or keys is None or time.monotonic() - t > self.INSTALLED_LLMS_TTL_S:
                keys = [m["key"] for m in lm.llms()]
                self._installed_llms = (time.monotonic(), keys)
            res["lmstudio"]["installed_llms"] = keys
        res["gpu"] = gpu.vram_snapshot()
        res["arbiter_strategy"] = self.settings["arbiter"]["strategy"]
        return res

    def models(self, *, start_forge: bool = False) -> dict:
        res: dict = {"forge": None, "lmstudio": None}
        path = self.forge_path()
        mgr = self.forge_manager()
        inst = mgr.ensure_running() if start_forge else mgr.status()["instance"]
        if inst:
            url = inst.url if isinstance(inst, ForgeInstance) else inst["url"]
            c = ForgeClient(url)
            lora_names, lora_src = self.forge_lora_names(c)
            res["forge"] = {
                "source": "api", "url": url,
                "checkpoints": [{"title": x["title"], "profile": (self.registry.checkpoint_for_file(basename(x["filename"])) or {}).get("id")}
                                for x in c.checkpoints()],
                "modules": [m["model_name"] for m in c.modules()],
                "loras_source": lora_src,
                "loras": [{"name": n, "profile": (self.registry.lora_by_file(n + ".safetensors") or {}).get("id")} for n in lora_names],
                "samplers": c.samplers(), "schedulers": c.schedulers(), "upscalers": c.upscalers(),
                "alwayson_scripts": c.alwayson_scripts(),
            }
        else:
            files = forge_install.model_files(path)
            res["forge"] = {"source": "filesystem (Forge not running)", "files": {k: [f["file"] for f in v] for k, v in files.items()}}
        lm = self.lm()
        if lm.ping():
            res["lmstudio"] = [{"key": m["key"], "type": m.get("type"), "quant": (m.get("quantization") or {}).get("name"),
                                "size_gb": round((m.get("size_bytes") or 0) / 1024**3, 2), "loaded": bool(m.get("loaded_instances")),
                                "max_context": m.get("max_context_length")} for m in lm.models()]
        else:
            res["lmstudio"] = "server not running"
        return res

    # ---- configuration resolution -------------------------------------------------
    def select_checkpoint(self, preset: dict | None, overrides: dict) -> dict:
        ud = store.load_user_defaults()
        cid = overrides.get("checkpoint") or ((preset or {}).get("settings") or {}).get("checkpoint") \
            or ud["global"].get("checkpoint")
        if cid:
            return self.registry.checkpoint(cid)
        arch = (preset or {}).get("architecture")
        cands = self.registry.checkpoints_for_architecture(arch) if arch else list(self.registry.all("checkpoints").values())
        if not cands:
            raise ConfigError("No checkpoint profile available for this preset.")
        return cands[0]

    def resolve(self, preset_id: str | None, overrides: dict | None = None) -> tuple[Resolved, dict, dict]:
        overrides = dict(overrides or {})
        preset = store.load_preset(preset_id) if preset_id else None
        ckpt = self.select_checkpoint(preset, overrides)
        if ckpt.get("unsupported"):
            raise ConfigError(f"Wumin can't use {ckpt.get('display_name') or ckpt['id']} yet: {ckpt['unsupported']}")
        arch = self.registry.architecture(ckpt["architecture"])
        if preset and preset.get("architecture") and preset["architecture"] != arch["id"]:
            # The user picked a model of another family: start from that family's default preset instead of
            # failing. The caller sees which preset was used (Resolved.preset_used).
            fallback = f"{arch['id']}-default"
            preset_id, preset = fallback, store.load_preset(fallback)
        if preset:
            from engine import styles  # noqa: PLC0415
            styles.bind(preset, self.registry, self._installed_lora_names())
        r = resolve(architecture=arch, checkpoint=ckpt, user_defaults=store.load_user_defaults(),
                    preset=preset, overrides=overrides)
        r.preset_used = preset_id
        r.preset = preset
        return r, arch, ckpt

    def _installed_lora_names(self) -> set[str] | None:
        """File names in Forge's Lora folder, or None when Forge's folder isn't known (then every profile counts).
        An empty folder is an empty set: nothing is installed (it used to count as "unknown", so every curated style
        looked ready and Forge then reported its LoRAs missing)."""
        if not self.lora_folder_known():
            return None
        return {f["file"] for f in self.installed_lora_files()}

    def lora_folder_known(self) -> bool:
        try:
            return (Path(self.forge_path()) / "models").is_dir()
        except EngineError:
            return False

    def selected_loras(self, resolved: Resolved) -> list[dict]:
        out = []
        for item in resolved.settings.get("loras") or []:
            lid = item["id"] if isinstance(item, dict) else str(item)
            prof = None
            try:
                prof = self.registry.lora(lid)
            except ConfigError:
                pass
            w = item.get("weight") if isinstance(item, dict) else None
            if w is None:
                w = ((prof or {}).get("weight") or {}).get("default", 0.8)
            out.append({"id": lid, "weight": float(w), "profile": prof, "forge_name": forge_lora_name(prof, lid),
                        "category": (prof or {}).get("category")})
        return out

    def lora_profiles(self, architecture: str, installed: set[str] | None = None) -> dict[str, dict]:
        """Profiles of LoRAs for this architecture (only installed ones when the installed names are known)."""
        return {p["id"]: p for p in self.registry.all("loras").values()
                if p.get("architecture") == architecture and (installed is None or forge_lora_name(p, p["id"]) in installed)}

    def lora_catalog(self, architecture: str, installed: set[str] | None = None) -> list[dict]:
        from engine.prompting.lora_advice import catalog_lines  # noqa: PLC0415
        return catalog_lines(self.lora_profiles(architecture, installed))

    # ---- Stage 2: workspace catalog -----------------------------------------------------------------------
    FORGE_OPTIONS_FILE = "forge_options.json"

    def _forge_options_path(self) -> Path:
        from engine.paths import data_dir  # noqa: PLC0415
        return data_dir() / "cache" / self.FORGE_OPTIONS_FILE

    def remember_forge_options(self, *, samplers: list[str], schedulers: list[str], upscalers: list[str]) -> None:
        """Keep the last lists Forge reported, so the workspace can offer them before Forge is started."""
        try:
            store.atomic_write_json(self._forge_options_path(), {
                "samplers": list(samplers), "schedulers": list(schedulers), "upscalers": list(upscalers),
                "saved_at": time.time()})
        except OSError:
            pass  # a cache; never fail a job over it

    def forge_options(self) -> dict:
        """Samplers/schedulers/upscalers: live from a running Forge, else the last ones seen, else none."""
        inst = None
        try:
            inst = (self.status().get("forge") or {}).get("instance")
        except EngineError:
            pass
        if inst:
            try:
                c = ForgeClient(inst["url"])
                opts = {"samplers": c.samplers(), "schedulers": c.schedulers(), "upscalers": c.upscalers()}
                self.remember_forge_options(**opts)
                return {**opts, "source": "live"}
            except EngineError:
                pass
        cached = store.read_json(self._forge_options_path())
        if cached.get("samplers"):
            return {"samplers": cached["samplers"], "schedulers": cached.get("schedulers", []),
                    "upscalers": cached.get("upscalers", []), "source": "cached", "saved_at": cached.get("saved_at")}
        return {"samplers": [], "schedulers": [], "upscalers": [], "source": "none"}

    REFINE_MODELS = {"faces": ("face_yolov8s.pt", "face_yolov8n.pt"), "hands": ("hand_yolov8s.pt", "hand_yolov8n.pt")}

    def refine_capability(self) -> dict:
        """Can this Forge do Face & Hands? Needs the ADetailer extension and a detector model per part.
        Checked on disk, so it works before Forge is started; the job re-checks against the running Forge."""
        try:
            root = Path(self.forge_path())
        except EngineError as e:
            return {"available": False, "reason": e.message, "faces": None, "hands": None}
        ext_dir = root / "extensions"
        has_ext = ext_dir.is_dir() and any("adetailer" in p.name.lower() and p.is_dir() for p in ext_dir.iterdir())
        models = root / "models" / "adetailer"
        found = {part: next((m for m in names if (models / m).is_file()), None) for part, names in self.REFINE_MODELS.items()}
        if not has_ext:
            return {"available": False, "reason": "The ADetailer extension isn't installed in Forge.", **found}
        if not any(found.values()):
            return {"available": False, "reason": "No face or hand detector models were found.", **found}
        return {"available": True, "reason": None, **found}

    def refine_args(self, refine: dict, forge_client: ForgeClient | None = None) -> list[dict]:
        """Turn the user's Face & Hands choice into ADetailer units. Raises if Forge can't do what was asked."""
        cap = self.refine_capability()
        if not cap["available"]:
            raise ConfigError(f"Face & Hands isn't available: {cap['reason']}", details=cap)
        if forge_client is not None:
            try:
                scripts = forge_client.alwayson_scripts()
            except EngineError:
                scripts = None
            if scripts is not None and "adetailer" not in [s.lower() for s in scripts]:
                raise ConfigError("Face & Hands isn't available: Forge didn't load the ADetailer extension.",
                                  details={"alwayson_scripts": scripts})
        units = []
        for part in ("faces", "hands"):
            if not refine.get(part):
                continue
            if not cap.get(part):
                raise ConfigError(f"Improve {part} needs a detector model that isn't installed.", details=cap)
            units.append({"ad_model": cap[part], "ad_confidence": 0.3, "ad_denoising_strength": 0.4,
                          "ad_mask_blur": 4, "ad_inpaint_only_masked": True, "ad_inpaint_only_masked_padding": 32})
        return units

    def installed_lora_files(self) -> list[dict]:
        try:
            root = Path(self.forge_path()) / "models" / "Lora"
        except EngineError:
            return []
        out = []
        if root.is_dir():
            for p in sorted(root.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".safetensors", ".pt", ".ckpt"):
                    try:
                        size = p.stat().st_size
                    except OSError:
                        size = None
                    out.append({"file": p.name, "stem": p.stem, "bytes": size,
                                "folder": str(p.parent.relative_to(root)).replace("\\", "/") if p.parent != root else ""})
        return out

    def catalog(self) -> dict:
        """Everything the workspace needs to draw its controls, without starting Forge."""
        reg = self.registry
        try:
            files = forge_install.model_files(self.forge_path())
        except EngineError:
            files = {}
        ckpt_files = {f["file"] for f in files.get("checkpoints", [])}
        archs = {}
        for a in reg.all("architectures").values():
            archs[a["id"]] = {k: a.get(k) for k in ("id", "display_name", "defaults", "ranges", "aspect_buckets",
                                                    "dimension_multiple", "dialect_notes")}
            archs[a["id"]]["has_shift"] = "shift" in (a.get("defaults") or {})
        archs_known = set(reg.all("architectures"))
        checkpoints = [{"id": c["id"], "display_name": c.get("display_name") or c["id"], "architecture": c.get("architecture"),
                        "file": c.get("file"), "installed": (c.get("file") in ckpt_files) if ckpt_files else None}
                       for c in reg.all("checkpoints").values()
                       if not c.get("unsupported") and c.get("architecture") in archs_known]
        profiled = {c.get("file") for c in reg.all("checkpoints").values()}
        unprofiled = [f["file"] for f in files.get("checkpoints", []) if f["file"] not in profiled]
        lora_files = self.installed_lora_files()
        known = self.lora_folder_known()
        by_file = {f["file"]: f for f in lora_files}
        loras, seen = [], set()
        for p in reg.all("loras").values():
            f = by_file.get(p.get("file") or "")
            seen.add(p.get("file"))
            loras.append({
                "id": p["id"], "file": p.get("file"), "display_name": p.get("display_name") or p["id"],
                "architecture": p.get("architecture"), "category": p.get("category") or "other",
                "triggers": p.get("triggers") or [], "weight": p.get("weight") or {"default": 0.8, "min": 0.0, "max": 1.5},
                "training_tags": (p.get("training_tags_top") or [])[:16], "composition_hint": p.get("composition_hint"),
                "example_settings": p.get("example_settings") or {}, "notes": p.get("notes") or [],
                "description": p.get("description") or "", "civitai": p.get("civitai") or {},
                "content_rating": p.get("content_rating") or {}, "evidence": p.get("evidence") or {},
                "installed": (f is not None) if known else None, "bytes": (f or {}).get("bytes"), "profiled": True})
        for f in lora_files:
            if f["file"] not in seen:
                loras.append({"id": f["stem"], "file": f["file"], "display_name": f["stem"].replace("_", " "),
                              "architecture": None, "category": "other", "triggers": [],
                              "weight": {"default": 0.8, "min": 0.0, "max": 1.5}, "training_tags": [],
                              "composition_hint": None, "example_settings": {}, "notes": [], "description": "",
                              "civitai": {}, "content_rating": {}, "evidence": {}, "installed": True,
                              "bytes": f["bytes"], "profiled": False})
        from engine import styles  # noqa: PLC0415
        presets = styles.catalog_entries(self.registry, {f["file"] for f in lora_files} if known else None)
        return {"default_negative": self.default_negative(),
                "architectures": archs, "checkpoints": checkpoints, "unprofiled_checkpoints": unprofiled,
                "presets": presets, "loras": loras, "forge_options": self.forge_options(),
                "refine": self.refine_capability(), "user_defaults": store.load_user_defaults(),
                "adjustments": self._adjustments(loras)}

    @staticmethod
    def _adjustments(loras: list[dict]) -> list[dict]:
        """Slider controls whose LoRA is installed (Stage 4.5). The app shows those for the current model family."""
        from engine import adjustments  # noqa: PLC0415
        installed = {lo["id"] for lo in loras if lo.get("installed") is not False}
        versions = {str((lo.get("civitai") or {}).get("versionId")) for lo in loras
                    if lo.get("installed") is not False and (lo.get("civitai") or {}).get("versionId")}
        return adjustments.available(None, installed, versions)

    def default_negative(self) -> str:
        return ((self.settings.get("prompt") or {}).get("default_negative") or "").strip()

    def apply_default_negative(self, resolved) -> None:
        """No negative prompt given (CLI, older clients): start from the user's default, as the app does."""
        if resolved.settings.get("negative_prompt") is None and self.default_negative():
            resolved.settings["negative_prompt"] = self.default_negative()
            resolved.provenance["negative_prompt"] = "app_default"

    def resolve_preview(self, preset_id: str | None, overrides: dict) -> dict:
        """Settings a preset + model would start from (no Forge, no LLM): fills the workspace controls."""
        r, arch, ckpt = self.resolve(preset_id, overrides)
        return {**r.to_dict(), "checkpoint_profile": ckpt["id"], "preset_used": getattr(r, "preset_used", preset_id)}

    def stop_started_on_exit(self) -> bool:
        """The effective "When Wumin closes" choice. Unset (never chosen) means stop."""
        v = self.settings["forge"].get("stop_owned_on_exit")
        return True if v is None else bool(v)

    def load_llm(self, lm: LMStudioClient, key: str, context_length: int) -> dict:
        """Load an LLM and remember that Wumin did, so it can be unloaded when Wumin closes."""
        already = any(m.get("key") == key and m.get("loaded_instances") for m in lm.loaded_llms())
        out = lm.load(key, context_length=context_length)
        if not already:
            self.llms_loaded_here.add(key)
        return out

    def release_lmstudio(self) -> dict:
        """Undo what this engine did in LM Studio: unload models it loaded, and stop the server if it started it.
        A server or model the user started is left alone."""
        res: dict = {"unloaded": [], "server_stopped": False}
        try:
            lm = self.lm()
            if not lm.ping():
                return res
            for m in lm.loaded_llms():
                if self.lm_server_started_here or m.get("key") in self.llms_loaded_here:
                    for inst in m.get("loaded_instances", []):
                        try:
                            lm.unload_instance(inst["id"])
                            res["unloaded"].append(inst["id"])
                        except Exception:  # noqa: BLE001 - best effort
                            pass
            self.llms_loaded_here.clear()
            if self.lm_server_started_here:
                res["server_stopped"] = lm.stop_server()
                self.lm_server_started_here = not res["server_stopped"]
        except Exception as e:  # noqa: BLE001 - closing must never fail on this
            res["error"] = str(e)
        return res

    def require_lm(self) -> LMStudioClient:
        lm = self.lm()
        if not lm.ping():
            if lm.ensure_server().get("started"):
                self.lm_server_started_here = True
        if not lm.ping():
            raise ServiceUnavailable("LM Studio server is not available.")
        return lm


def _check_writable(folder: Path) -> None:
    """Create the folder if needed and prove a file can be written there (then remove the probe)."""
    import uuid  # noqa: PLC0415
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f".wumin-write-test-{uuid.uuid4().hex[:8]}"
        probe.write_bytes(b"ok")
        probe.unlink()
    except OSError as e:
        raise ConfigError("Wumin can't save images in that folder.", hint="Choose a folder you can write to.",
                          details={"path": str(folder), "error": str(e)}) from None

