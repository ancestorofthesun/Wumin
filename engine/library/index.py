"""The model library: what is installed in Forge's folders, what each file is, and whether Wumin can use it.

Single source of truth:
  * the files themselves (Forge's models folders), scanned on demand;
  * the profile registry (built-in profiles + data/profiles/<kind>/<id>.json): what Wumin knows about a model.
    A file installed through Wumin, or identified on request, gets a user profile written here; nothing else
    stores model metadata;
  * a cache of expensive facts (SHA-256, header inspection) keyed by path + size + modification time, so a
    changed file is always re-read.

Nothing here modifies, moves or deletes the user's model files.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

from engine.config.store import atomic_write_json, read_json
from engine.library import inspect as insp
from engine.paths import data_dir

LORA_CATEGORY_TAGS = (("character", "character"), ("style", "style"), ("artist", "style"), ("concept", "concept"),
                      ("clothing", "concept"), ("poses", "composition"), ("pose", "composition"), ("background", "concept"),
                      ("slider", "slider"), ("tool", "quality"), ("quality", "quality"), ("detail", "quality"))
DEFAULT_WEIGHT = {"style": (0.8, 0.3, 1.3), "character": (0.8, 0.4, 1.2), "concept": (0.7, 0.2, 1.2),
                  "quality": (0.6, 0.2, 1.0), "composition": (0.7, 0.3, 1.2), "slider": (1.0, -3.0, 3.0)}
# What each checkpoint architecture needs besides the checkpoint (Forge "modules"); None = not set up in Wumin.
ARCH_MODULES = {"anima": ["qwen_image_vae.safetensors", "qwen_3_06b_base.safetensors"],
                "sdxl": [], "illustrious": [], "pony": [], "noobai": [], "sd15": []}
UNSUPPORTED_WHY = {
    "flux": "Flux needs separate text encoders (CLIP-L and T5) and a VAE that Wumin can't set up yet.",
    "chroma": "Chroma needs a separate T5 text encoder and VAE that Wumin can't set up yet.",
    "qwen_image": "Qwen-Image needs its own text encoder and VAE; Wumin can't set these up yet.",
    "wan": "Wan is a video model family; Wumin makes still images only.",
    "sd3": "SD 3 needs separate text encoders that Wumin can't set up yet.",
    "lumina": "Lumina / Z-Image needs its own text encoder and VAE; Wumin can't set these up yet.",
    "sd2": "SD 2.x isn't set up in Wumin (it is rarely used now).",
    "cosmos": "A Cosmos model without Anima's adapter isn't set up in Wumin.",
    "unknown": "Wumin couldn't tell which model family this is.",
}


def slug(stem: str) -> str:
    s = re.sub(r"[^\w.\- ]+", "_", stem).strip(" ._")
    return s[:120] or "model"


SIZE_SLACK = 4096


class FileFacts:
    """sha256 and header inspection per file, cached by (path, size, mtime)."""

    def __init__(self, path: Path | None = None):
        self.path = path or (data_dir() / "cache" / "library_files.json")
        self._lock = threading.Lock()
        self._data = read_json(self.path, {"schema_version": 1, "files": {}})
        self._dirty = False

    @staticmethod
    def key(p: Path) -> str:
        return os.path.normcase(str(Path(p).resolve()))

    def _entry(self, p: Path) -> dict | None:
        try:
            st = p.stat()
        except OSError:
            return None
        e = self._data["files"].get(self.key(p))
        if e and e.get("size") == st.st_size and e.get("mtime_ns") == st.st_mtime_ns:
            return e
        e = {"size": st.st_size, "mtime_ns": st.st_mtime_ns}
        with self._lock:
            self._data["files"][self.key(p)] = e
            self._dirty = True
        return e

    def inspect(self, p: Path) -> dict:
        e = self._entry(p)
        if e is None:
            return {"file": p.name, "format": "missing", "kind": "unknown", "architecture": "unknown"}
        if "inspect" not in e:
            e["inspect"] = insp.inspect_file(p)
            self._dirty = True
        return e["inspect"]

    def sha256(self, p: Path, *, compute: bool = True, on_progress=None) -> str | None:
        e = self._entry(p)
        if e is None:
            return None
        if e.get("sha256") or not compute:
            return e.get("sha256")
        h, done, total = hashlib.sha256(), 0, e["size"]
        with open(p, "rb") as f:
            for b in iter(lambda: f.read(4 * 1024 * 1024), b""):
                h.update(b)
                done += len(b)
                if on_progress:
                    on_progress(done, total)
        e["sha256"] = h.hexdigest()
        self._dirty = True
        self.save()
        return e["sha256"]

    def remember(self, p: Path, sha256: str) -> None:
        e = self._entry(p)
        if e is not None:
            e["sha256"] = sha256
            self._dirty = True
            self.save()

    def save(self) -> None:
        if self._dirty:
            with self._lock:
                atomic_write_json(self.path, self._data)
                self._dirty = False


class Library:
    def __init__(self, svc, facts: FileFacts | None = None, civitai=None):
        self.svc = svc
        self.facts = facts or FileFacts()
        self._civitai = civitai
        self._refresh_lock = threading.Lock()
        self.pending_forge_refresh: set[str] = set()

    # ---- folders ---------------------------------------------------------------------------------------------
    def models_root(self) -> Path:
        return Path(self.svc.forge_path()) / "models"

    def dir_for(self, kind: str) -> Path:
        if kind not in insp.KIND_DIRS:
            raise ValueError(f"unknown kind {kind}")
        return self.models_root() / insp.KIND_DIRS[kind]

    def files(self, kind: str) -> list[Path]:
        d = self.dir_for(kind)
        if not d.is_dir():
            return []
        it = d.rglob("*") if kind in ("checkpoint", "lora") else d.iterdir()
        return sorted((p for p in it if p.is_file() and p.suffix.lower() in insp.MODEL_EXT), key=lambda p: p.name.lower())

    def civitai(self):
        if self._civitai is None:
            from engine.providers.civitai import Civitai  # noqa: PLC0415
            self._civitai = Civitai()
        return self._civitai

    # ---- duplicates --------------------------------------------------------------------------------------------
    def find_duplicate(self, sha256: str, size: int) -> str | None:
        """Name of an installed file with this exact content. Only files of the same size are hashed (cached)."""
        sha256 = (sha256 or "").lower()
        if not sha256:
            return None
        for kind in insp.KIND_DIRS:
            for p in self.files(kind):
                try:
                    # providers give sizes in fractional KB, so allow a few bytes of rounding; the hash decides
                    if size and abs(p.stat().st_size - size) > SIZE_SLACK:
                        continue
                except OSError:
                    continue
                # A profile's stored checksum can confirm a match, but never rule one out: the file may have been
                # replaced under the same name, so a mismatch is checked against the file itself (cached by size+mtime).
                known = (self._profile_sha(kind, p.name) or "").lower()
                if known == sha256:
                    return p.name
                got = self.facts.sha256(p)
                if got and got.lower() == sha256:
                    return p.name
        return None

    def known_hashes(self) -> dict[str, str]:
        """sha256 -> file name for every installed file whose checksum is already known (nothing is hashed here)."""
        out: dict[str, str] = {}
        for kind in insp.KIND_DIRS:
            for p in self.files(kind):
                sha = self._profile_sha(kind, p.name) or self.facts.sha256(p, compute=False)
                if sha:
                    out[sha.lower()] = p.name
        return out

    def hash_next_unknown(self) -> str | None:
        """Checksum one installed file Wumin hasn't hashed yet (smallest first), so Discover can tell what you have."""
        todo = []
        for kind in ("lora", "checkpoint", "vae", "text_encoder", "upscaler", "embedding"):
            for p in self.files(kind):
                if not (self._profile_sha(kind, p.name) or self.facts.sha256(p, compute=False)):
                    try:
                        todo.append((p.stat().st_size, p))
                    except OSError:
                        pass
        if not todo:
            return None
        _, p = min(todo, key=lambda t: t[0])
        self.facts.sha256(p)
        return p.name

    def _profile_sha(self, kind: str, filename: str) -> str | None:
        reg = self.svc.registry
        prof = reg.lora_by_file(filename) if kind == "lora" else reg.checkpoint_for_file(filename) if kind == "checkpoint" else None
        return ((prof or {}).get("hashes") or {}).get("sha256")

    # ---- listings --------------------------------------------------------------------------------------------------
    def checkpoints(self, *, loaded_title: str | None = None) -> list[dict]:
        reg = self.svc.registry
        archs = reg.all("architectures")
        out, seen = [], set()
        for p in self.files("checkpoint"):
            info = self.facts.inspect(p)
            prof = reg.checkpoint_for_file(p.name)
            seen.add(p.name)
            arch = (prof or {}).get("architecture") or info.get("architecture") or "unknown"
            supported = arch in archs and arch in ARCH_MODULES
            status = "ready" if prof and supported else "needs_identify" if supported else "unsupported"
            missing_modules = self._missing_modules(prof, arch) if supported else []
            if status == "ready" and missing_modules:
                status = "missing_parts"
            out.append({
                "id": (prof or {}).get("id"), "file": p.name, "bytes": info.get("bytes"),
                "display_name": (prof or {}).get("display_name") or p.stem.replace("_", " "),
                "architecture": arch, "architecture_label": insp.ARCH_LABELS.get(arch, arch),
                "format": info.get("format"), "evidence": info.get("evidence"), "notes": info.get("notes") or [],
                "status": status, "why": None if status == "ready" else
                ("Wumin hasn't identified this model yet." if status == "needs_identify" else
                 f"Missing parts: {', '.join(missing_modules)}" if status == "missing_parts" else UNSUPPORTED_WHY.get(arch, UNSUPPORTED_WHY["unknown"])),
                "civitai": (prof or {}).get("civitai") or {}, "description": (prof or {}).get("description") or "",
                "preview": (prof or {}).get("preview"), "source": (prof or {}).get("_source"),
                "loaded": bool(loaded_title and (loaded_title.split(" [")[0].replace("\\", "/").split("/")[-1].startswith(p.stem))),
                "fit": self.svc.hardware_fit("checkpoint", arch, info.get("bytes") or 0),
            })
        for prof in reg.all("checkpoints").values():
            if prof.get("file") not in seen:
                out.append({"id": prof["id"], "file": prof.get("file"), "bytes": None, "display_name": prof.get("display_name") or prof["id"],
                            "architecture": prof.get("architecture"), "architecture_label": insp.ARCH_LABELS.get(prof.get("architecture"), ""),
                            "status": "missing", "why": "The model file isn't in Forge's folder any more.", "notes": [],
                            "civitai": prof.get("civitai") or {}, "loaded": False, "fit": None})
        return out

    def _missing_modules(self, prof: dict | None, arch: str) -> list[str]:
        need = (prof or {}).get("required_modules")
        if need is None:
            need = ARCH_MODULES.get(arch) or []
        have = {p.name for k in ("vae", "text_encoder") for p in self.files(k)}
        return [m for m in need if m not in have]

    def components(self) -> dict:
        out = {}
        for kind in ("vae", "text_encoder", "upscaler"):
            out[kind] = [{"file": p.name, "bytes": self.facts.inspect(p).get("bytes"),
                          "architecture": self.facts.inspect(p).get("architecture")} for p in self.files(kind)]
        self.facts.save()
        return out

    # ---- identification and profiles ----------------------------------------------------------------------------
    def identify(self, kind: str, filename: str, *, online: bool = True, on_progress=None) -> dict:
        """Hash a file already in Forge's folder, look it up on Civitai, and write its profile."""
        if "/" in filename or "\\" in filename:
            raise ValueError("bad file name")
        p = next((x for x in self.files(kind) if x.name == filename), None)
        if p is None:
            from engine.errors import NotFound  # noqa: PLC0415
            raise NotFound(f"{filename} isn't in Forge's {insp.KIND_LABELS[kind]} folder.")
        sha = self.facts.sha256(p, on_progress=on_progress)
        info = self.facts.inspect(p)
        civ = None
        if online:
            try:
                civ = self.civitai().by_hash(sha)
            except Exception:  # noqa: BLE001 - offline or Civitai down: identify from the file alone
                civ = None
        return self.write_profile(kind, p, sha, info, civ)

    def write_profile(self, kind: str, path: Path, sha: str, info: dict, civ: dict | None) -> dict:
        """Create or update the user profile for one installed file. Built-in profiles are never modified."""
        reg = self.svc.registry
        existing = reg.lora_by_file(path.name) if kind == "lora" else reg.checkpoint_for_file(path.name) if kind == "checkpoint" else None
        if existing and existing.get("_source") == "builtin":
            return {"profile_id": existing["id"], "created": False}
        arch = info.get("architecture") or "unknown"
        civ_arch = (civ or {}).get("architecture")
        if civ_arch and civ_arch != "unknown" and (arch == "unknown" or (arch == "sdxl" and civ_arch in insp.SDXL_FAMILY)):
            arch = civ_arch
        pid = (existing or {}).get("id") or slug(path.stem)
        common = {"schema_version": 1, "id": pid, "file": path.name, "architecture": arch,
                  "display_name": ((civ or {}).get("model_name") or path.stem.replace("_", " "))[:120],
                  "hashes": {"sha256": sha, "autov2": sha[:10]},
                  "civitai": ({"modelId": int(civ["model_id"]) if str(civ.get("model_id", "")).isdigit() else None,
                               "versionId": int(civ["id"]) if str(civ.get("id", "")).isdigit() else None,
                               "version": civ.get("name"), "base_model": civ.get("base_model")} if civ else None),
                  "description": (civ or {}).get("description") or "", "preview": ((civ or {}).get("images") or [{}])[0].get("url"),
                  "installed_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "source": "auto",
                  "evidence": {"architecture": ("civitai+tensors" if civ_arch and civ_arch != "unknown" else "tensors") if info.get("format") == "safetensors" else "civitai" if civ else "none",
                               "identified_by": "wumin"},
                  "notes": list(info.get("notes") or [])}
        if kind == "lora":
            tags = " ".join((civ or {}).get("tags") or []).lower() + " " + (civ or {}).get("model_name", "").lower()
            cat = next((c for needle, c in LORA_CATEGORY_TAGS if needle in tags), "style")
            d, lo, hi = DEFAULT_WEIGHT[cat]
            words = [w.strip().strip(",").strip() for w in (civ or {}).get("trained_words") or [] if w.strip()]
            prof = {**common, "category": cat, "triggers": words if len(words) <= 3 else [],
                    "weight": {"default": d, "min": lo, "max": hi},
                    "training_tags_top": (info.get("metadata") or {}).get("top_tags") or [],
                    "content_rating": {}, "composition_hint": None, "example_settings": None}
            if len(words) > 3:
                prof["concept_keywords"] = words
                prof["notes"].append("Civitai lists these as keywords; none is added automatically.")
            prof["evidence"].update(triggers="civitai" if words else "none_published", category="civitai_tags" if civ else "default",
                                    weight="engine_default_unverified")
            if info.get("lora_format") in ("loha", "lokr"):
                prof["notes"].append(f"{info['lora_format'].upper()} format (works in Forge like a LoRA).")
            path_ = reg.save_user_override("loras", pid, prof)
        elif kind == "checkpoint":
            mods = ARCH_MODULES.get(arch)
            prof = {**common, "required_modules": mods if mods is not None else [], "recommended": {}}
            if arch not in ARCH_MODULES:
                prof["unsupported"] = UNSUPPORTED_WHY.get(arch, UNSUPPORTED_WHY["unknown"])
            path_ = reg.save_user_override("checkpoints", pid, prof)
        else:
            self.facts.remember(path, sha)
            return {"profile_id": None, "created": False}
        self.facts.remember(path, sha)
        return {"profile_id": pid, "created": True, "profile_path": str(path_), "architecture": arch}

    def after_install(self, job: dict) -> dict:
        """Download manager hook: profile the new file and ask Forge to rescan when it's idle."""
        path = Path(job["installed_path"])
        info = insp.inspect_file(path)
        civ = None
        meta = job.get("meta") or {}
        if meta.get("civitai_version"):
            civ = meta["civitai_version"]
        elif info.get("format") == "safetensors":
            try:
                civ = self.civitai().by_hash(job["sha256"])
            except Exception:  # noqa: BLE001
                civ = None
        out = self.write_profile(job["kind"], path, job["sha256"], info, civ) if job["kind"] in ("lora", "checkpoint") else {}
        self.facts.remember(path, job["sha256"])
        self.pending_forge_refresh.add(job["kind"])
        return out

    def forge_refresh_if_idle(self, idle: bool) -> list[str]:
        """Ask a running Forge to rescan its folders, but never while it's generating."""
        if not self.pending_forge_refresh or not idle:
            return []
        with self._refresh_lock:
            kinds, self.pending_forge_refresh = set(self.pending_forge_refresh), set()
            done = []
            try:
                inst = (self.svc.status(fresh=True).get("forge") or {}).get("instance")
            except Exception:  # noqa: BLE001
                inst = None
            if not inst:
                return []  # Forge scans its folders when it starts
            from engine.forge.client import ForgeClient  # noqa: PLC0415
            c = ForgeClient(inst["url"])
            for kind, fn in (("checkpoint", c.refresh_checkpoints), ("lora", c.refresh_loras)):
                if kind in kinds:
                    try:
                        fn()
                        done.append(kind)
                    except Exception:  # noqa: BLE001
                        self.pending_forge_refresh.add(kind)
            return done


def load_json_safe(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
