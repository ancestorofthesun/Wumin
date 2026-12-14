"""Direct Hugging Face GGUF downloader that installs into LM Studio's model folder.

Layout LM Studio indexes:  <models_dir>/<publisher>/<repo>/<file>.gguf

Guarantees:
  - plan() is read-only and reports exact sizes before anything is downloaded
  - refuses to start without explicit confirmation (confirm=True)
  - checks free disk space (remaining bytes + safety margin)
  - skips files already present with the expected size and SHA-256 (no duplicates)
  - resumable: data goes to <file>.part (+ .part.json with expected hash/size); a rerun continues
    with an HTTP Range request and re-hashes the existing part first
  - verifies SHA-256 (from the Hugging Face LFS metadata) before an atomic rename into place
  - corrupted or mismatched downloads are kept as .part for inspection, never installed
  - falls back to LM Studio's own downloader (`lms get`) when asked
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from engine.errors import DownloadError, InsufficientDiskSpace
from engine.lmstudio import install
from engine.util.proc import run

HF_BASE = "https://huggingface.co"
SAFETY_MARGIN = 1 * 1024**3
CHUNK = 1024 * 1024


@dataclass
class FilePlan:
    path: str                 # path inside the repo
    size: int
    sha256: str | None
    dest: str
    state: str = "missing"    # missing | partial | installed | size_mismatch
    have_bytes: int = 0

    @property
    def remaining(self) -> int:
        return 0 if self.state == "installed" else max(0, self.size - self.have_bytes)


@dataclass
class DownloadPlan:
    repo: str
    revision: str
    files: list[FilePlan]
    dest_dir: str
    free_bytes: int
    notes: list[str] = field(default_factory=list)

    @property
    def total_bytes(self) -> int:
        return sum(f.size for f in self.files)

    @property
    def remaining_bytes(self) -> int:
        return sum(f.remaining for f in self.files)

    @property
    def enough_space(self) -> bool:
        return self.free_bytes >= self.remaining_bytes + SAFETY_MARGIN

    def to_dict(self) -> dict:
        d = asdict(self)
        d.update(total_bytes=self.total_bytes, remaining_bytes=self.remaining_bytes, enough_space=self.enough_space)
        return d


def _get_json(url: str, timeout: float = 30):
    req = urllib.request.Request(url, headers={"User-Agent": "local-image-studio"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise DownloadError(f"Hugging Face API error {e.code} for {url}",
                            hint="Check the repo name; gated repos need a token (not supported yet).") from None
    except urllib.error.URLError as e:
        raise DownloadError(f"Cannot reach Hugging Face: {e.reason}") from None


def sha256_file(path: Path, upto: int | None = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        left = upto
        while True:
            n = CHUNK if left is None else min(CHUNK, left)
            if n == 0:
                break
            b = f.read(n)
            if not b:
                break
            h.update(b)
            if left is not None:
                left -= len(b)
    return h.hexdigest()


class HFDownloader:
    def __init__(self, models_dir: Path | None = None, base_url: str = HF_BASE):
        self.models_dir = Path(models_dir) if models_dir else install.models_dir()
        self.base = base_url.rstrip("/")

    def list_files(self, repo: str, revision: str = "main") -> list[dict]:
        data = _get_json(f"{self.base}/api/models/{repo}/tree/{revision}?recursive=true")
        out = []
        for e in data:
            if e.get("type") != "file":
                continue
            lfs = e.get("lfs") or {}
            out.append({"path": e["path"], "size": int(lfs.get("size") or e.get("size") or 0), "sha256": lfs.get("oid")})
        return out

    def plan(self, repo: str, *, quant: str | None = "Q4_K_M", filename: str | None = None,
             include_projector: bool = True, revision: str = "main") -> DownloadPlan:
        if repo.count("/") != 1:
            raise DownloadError(f"Repo must look like 'publisher/name', got '{repo}'.")
        files = [f for f in self.list_files(repo, revision) if f["path"].lower().endswith(".gguf")]
        if not files:
            raise DownloadError(f"No GGUF files in {repo}.")
        if filename:
            chosen = [f for f in files if f["path"] == filename]
        else:
            q = (quant or "").lower()
            chosen = [f for f in files if q in f["path"].lower() and not os.path.basename(f["path"]).lower().startswith("mmproj")]
            if len(chosen) > 1:  # e.g. split files or variants: prefer the shortest/plainest name
                chosen = sorted(chosen, key=lambda f: len(f["path"]))[:1] if not any("-of-" in f["path"] for f in chosen) else chosen
        if not chosen:
            raise DownloadError(f"No GGUF matching quant '{quant}' in {repo}.",
                                details={"available": [f["path"] for f in files]})
        notes = []
        if include_projector:
            proj = [f for f in files if os.path.basename(f["path"]).lower().startswith("mmproj")]
            if proj:
                pick = sorted(proj, key=lambda f: f["size"])[0]  # smallest projector is enough for our use
                chosen.append(pick)
                notes.append(f"includes vision projector {pick['path']}")
        pub, name = repo.split("/")
        dest_dir = self.models_dir / pub / name
        fps = []
        for f in chosen:
            dest = dest_dir / os.path.basename(f["path"])
            fp = FilePlan(path=f["path"], size=f["size"], sha256=f["sha256"], dest=str(dest))
            part = Path(str(dest) + ".part")
            if dest.exists():
                fp.state = "installed" if dest.stat().st_size == f["size"] else "size_mismatch"
                fp.have_bytes = dest.stat().st_size if fp.state == "installed" else 0
                if fp.state == "size_mismatch":
                    notes.append(f"{dest.name} exists with a different size; it will NOT be overwritten")
            elif part.exists():
                fp.state, fp.have_bytes = "partial", part.stat().st_size
            fps.append(fp)
        ensure_dir = dest_dir if dest_dir.exists() else self.models_dir
        free = shutil.disk_usage(ensure_dir if ensure_dir.exists() else Path(self.models_dir).anchor or ".").free
        return DownloadPlan(repo=repo, revision=revision, files=fps, dest_dir=str(dest_dir), free_bytes=free, notes=notes)

    def download(self, plan: DownloadPlan, *, confirm: bool, verify_installed: bool = True,
                 on_progress: Callable[[dict], None] | None = None, timeout: float = 60) -> dict:
        if not confirm:
            raise DownloadError("Download not confirmed.", hint="Show the plan to the user and pass confirm=True.")
        if not plan.enough_space:
            raise InsufficientDiskSpace(
                f"Need {plan.remaining_bytes / 1024**3:.2f} GB (+1 GB margin) but only {plan.free_bytes / 1024**3:.2f} GB is free.")
        Path(plan.dest_dir).mkdir(parents=True, exist_ok=True)
        results = []
        for fp in plan.files:
            dest = Path(fp.dest)
            if fp.state == "size_mismatch":
                results.append({"file": dest.name, "status": "skipped_conflict"})
                continue
            if fp.state == "installed":
                if verify_installed and fp.sha256 and sha256_file(dest) != fp.sha256:
                    results.append({"file": dest.name, "status": "installed_but_hash_mismatch"})
                else:
                    results.append({"file": dest.name, "status": "already_installed"})
                continue
            results.append(self._download_file(plan, fp, on_progress, timeout))
        return {"repo": plan.repo, "dest_dir": plan.dest_dir, "files": results,
                "ok": all(r["status"] in ("downloaded", "already_installed") for r in results)}

    def _download_file(self, plan: DownloadPlan, fp: FilePlan, on_progress, timeout) -> dict:
        dest = Path(fp.dest)
        part = Path(str(dest) + ".part")
        meta_path = Path(str(dest) + ".part.json")
        url = f"{self.base}/{plan.repo}/resolve/{plan.revision}/{urllib.parse.quote(fp.path)}"
        meta = {"url": url, "size": fp.size, "sha256": fp.sha256}
        if meta_path.exists():
            try:
                old = json.loads(meta_path.read_text(encoding="utf-8"))
                if old.get("sha256") != fp.sha256 or old.get("size") != fp.size:
                    part.unlink(missing_ok=True)  # upstream file changed: our partial is for another file
            except (OSError, ValueError):
                pass
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        have = part.stat().st_size if part.exists() else 0
        if have > fp.size:
            part.unlink()
            have = 0
        h = hashlib.sha256()
        if have:
            with open(part, "rb") as f:
                for b in iter(lambda: f.read(CHUNK), b""):
                    h.update(b)
        t0, last = time.monotonic(), 0.0
        if have < fp.size:
            req = urllib.request.Request(url, headers={"User-Agent": "local-image-studio",
                                                       **({"Range": f"bytes={have}-"} if have else {})})
            try:
                resp = urllib.request.urlopen(req, timeout=timeout)
            except urllib.error.HTTPError as e:
                raise DownloadError(f"HTTP {e.code} downloading {fp.path}") from None
            except urllib.error.URLError as e:
                raise DownloadError(f"Network error downloading {fp.path}: {e.reason}") from None
            with resp:
                if have and resp.status != 206:
                    # Server ignored Range: restart cleanly.
                    have, h = 0, hashlib.sha256()
                    mode = "wb"
                else:
                    mode = "ab"
                try:
                    with open(part, mode) as f:
                        start_have = have
                        while True:
                            b = resp.read(CHUNK)
                            if not b:
                                break
                            f.write(b)
                            h.update(b)
                            have += len(b)
                            now = time.monotonic()
                            if on_progress and now - last > 0.5:
                                last = now
                                rate = (have - start_have) / max(now - t0, 1e-6)
                                on_progress({"file": dest.name, "bytes": have, "total": fp.size, "rate_bps": rate})
                except OSError as e:
                    raise DownloadError(f"Interrupted while downloading {fp.path} ({have}/{fp.size} bytes kept for resume): {e}") from None
        if have != fp.size:
            raise DownloadError(f"{fp.path} incomplete: {have}/{fp.size} bytes (resume by running again).")
        digest = h.hexdigest()
        if fp.sha256 and digest != fp.sha256:
            bad = part.with_suffix(".corrupt")
            os.replace(part, bad)
            raise DownloadError(f"SHA-256 mismatch for {fp.path}; file kept as {bad.name} and not installed.",
                                details={"expected": fp.sha256, "got": digest})
        if dest.exists():
            raise DownloadError(f"{dest} appeared during download; refusing to overwrite.")
        os.replace(part, dest)
        meta_path.unlink(missing_ok=True)
        return {"file": dest.name, "status": "downloaded", "bytes": have, "sha256_verified": bool(fp.sha256),
                "seconds": round(time.monotonic() - t0, 1)}


def lms_fallback_download(repo: str, quant: str | None = None) -> dict:
    """Fallback: let LM Studio's own downloader fetch the model (`lms get`)."""
    cli = install.lms_cli()
    if not cli:
        raise DownloadError("LM Studio CLI not found for fallback download.")
    target = f"https://huggingface.co/{repo}" + (f"@{quant.lower()}" if quant else "")
    rc, out, err = run([cli, "get", target, "--yes"], timeout=6 * 3600)
    return {"ok": rc == 0, "rc": rc, "output": (out or err)[-800:]}


def record_manifest(plan: DownloadPlan, result: dict, *, quant: str | None, path: Path | None = None) -> Path:
    """Record where an LLM came from (source, repo, quant, files, sizes, sha256) in the app's data dir.
    LM Studio's own folders are not used for our bookkeeping."""
    from engine.config.store import atomic_write_json, read_json  # noqa: PLC0415
    from engine.paths import config_dir  # noqa: PLC0415
    path = path or (config_dir() / "llm_models.json")
    data = read_json(path, {"schema_version": 1, "models": {}})
    data["models"][plan.repo] = {
        "source": "huggingface", "repo": plan.repo, "revision": plan.revision, "quant": quant,
        "dest_dir": plan.dest_dir, "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "files": [{"path": f.path, "bytes": f.size, "sha256": f.sha256,
                   "status": next((r["status"] for r in result.get("files", []) if r["file"] == Path(f.dest).name), None)}
                  for f in plan.files],
        "ok": result.get("ok"),
    }
    atomic_write_json(path, data)
    return path
