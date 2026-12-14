"""One download manager for everything Wumin installs: Civitai and Hugging Face downloads and files the user drops
onto the window. It is the single source of truth for those jobs; the UI only shows what it reports.

A job moves through
    queued -> downloading | copying -> verifying -> installing -> completed
and can end in failed, cancelled or (pause) paused. Jobs are saved to <data>/downloads/jobs.json, so a restart
never loses them: anything that was running is shown as paused and can be resumed.

Safety rules:
  * nothing starts without the user's explicit confirmation (the API requires confirm=true);
  * disk space is checked before starting and before installing, keeping a reserve (2 GiB or 2 % of the drive,
    whichever is larger), so a big model never fills the disk;
  * data goes to a temporary '.part' file; it becomes a model only after its size and SHA-256 match what the
    provider published (or, without a published hash, after its header proves it's a real model file);
  * the finished file is moved into Forge's folder under a temporary name and renamed at the end, so Forge never
    sees half a file; an existing file is never replaced: a different file with the same name gets a new name,
    the same file is reported as a duplicate and not copied again;
  * pause keeps the .part (resumed with an HTTP Range request); cancel stops the transfer and deletes the .part;
  * the user's own dropped file is read, never moved or changed, and deleted only if they ask for that;
  * provider keys travel only in an Authorization header to the provider itself; a redirect to another host
    (Civitai's CDN) drops it, and keys never appear in jobs, events or logs.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Callable

from engine.errors import DownloadError, InsufficientDiskSpace, UserError as ValidationError
from engine.library import inspect as insp
from engine.providers.http import UA, auth_headers, http_error
from engine.util import credentials

CHUNK = 1024 * 1024
TEMP_SUFFIX = ".wumin-part"
TERMINAL = ("completed", "failed", "cancelled")
ACTIVE = ("downloading", "copying", "verifying", "installing")


def reserve_bytes(path: Path) -> int:
    try:
        total = shutil.disk_usage(path).total
    except OSError:
        total = 0
    return max(2 * 1024**3, int(total * 0.02))


def free_bytes(path: Path) -> int:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free


def same_volume(a: Path, b: Path) -> bool:
    try:
        return os.stat(_existing(a)).st_dev == os.stat(_existing(b)).st_dev
    except OSError:
        return False


def _existing(p: Path) -> Path:
    p = Path(p)
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


class _NoAuthOnHostChange(urllib.request.HTTPRedirectHandler):
    """Follow redirects, but never carry the Authorization header to a different host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlparse(newurl).hostname != urllib.parse.urlparse(req.full_url).hostname:
            for h in ("Authorization", "authorization"):
                new.headers.pop(h, None)
                new.unredirected_hdrs.pop(h, None)
        return new


def opener():
    return urllib.request.build_opener(_NoAuthOnHostChange())


def provider_of(url: str) -> str | None:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return "civitai" if host == "civitai.com" else "huggingface" if host == "huggingface.co" else None


def open_url(url: str, *, start: int = 0, end: int | None = None, timeout: float = 60, op=None):
    prov = provider_of(url)
    headers = {"User-Agent": UA, **(auth_headers(prov) if prov else {})}
    if start or end is not None:
        headers["Range"] = f"bytes={start}-{'' if end is None else end}"
    req = urllib.request.Request(url, headers=headers)
    try:
        return (op or opener()).open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        body = e.read(2000).decode("utf-8", "replace")
        raise http_error(prov or "download", e.code, body, dict(e.headers or {}), has_key=bool(headers.get("Authorization")),
                         what="that file") from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise DownloadError(f"The connection failed: {credentials.scrub(str(getattr(e, 'reason', e)))}",
                            details={"reason": "network"}) from None


def remote_header(url: str, *, op=None) -> dict:
    """Read a remote .safetensors header with two small Range requests (a few KB to a few MB), so Wumin can say
    what a file is before downloading it."""
    import struct  # noqa: PLC0415
    with open_url(url, start=0, end=7, timeout=30, op=op) as r:
        if r.status != 206:
            raise DownloadError("The server doesn't allow partial reads.", details={"reason": "no_range"})
        first = r.read(8)
    if len(first) != 8:
        raise DownloadError("The file is too small to be a model.", details={"reason": "not_model"})
    n = struct.unpack("<Q", first)[0]
    if n < 2 or n > insp.MAX_HEADER:
        raise DownloadError("The file doesn't start with a safetensors header.", details={"reason": "not_model"})
    with open_url(url, start=8, end=8 + n - 1, timeout=60, op=op) as r:
        head = r.read(n + 1)
    try:
        h = json.loads(head[:n])
    except ValueError:
        raise DownloadError("The file's header isn't valid.", details={"reason": "not_model"}) from None
    meta = h.pop("__metadata__", None) or {}
    tensors = {k: v for k, v in h.items() if isinstance(v, dict) and "shape" in v}
    if not tensors:
        raise DownloadError("The file contains no tensors.", details={"reason": "not_model"})
    return insp.detect(tensors, {str(k): str(v) for k, v in meta.items()}) | {"metadata": insp.useful_metadata(
        {str(k): str(v) for k, v in meta.items()})}


class DownloadManager:
    PUBLIC = ("id", "source", "kind", "title", "file_name", "state", "bytes_done", "total", "rate_bps", "eta_s",
              "error", "created", "updated", "resumable", "notes", "result", "architecture", "provider",
              "delete_original", "verified", "expected_sha256")

    def __init__(self, *, data_dir: Path, dest_dir_for: Callable[[str], Path], find_duplicate: Callable[[str, int], str | None] | None = None,
                 on_installed: Callable[[dict], None] | None = None, concurrency: int = 1, temp_dir: Path | None = None,
                 url_opener=None):
        self.root = Path(data_dir) / "downloads"
        self.temp_dir = Path(temp_dir) if temp_dir else self.root
        self.state_file = self.root / "jobs.json"
        self.dest_dir_for = dest_dir_for
        self.find_duplicate = find_duplicate or (lambda sha, size: None)
        self.on_installed = on_installed
        self.concurrency = max(1, min(int(concurrency or 1), 3))
        self.op = url_opener
        self.jobs: dict[str, dict] = {}
        self._flags: dict[str, str] = {}          # id -> "pause" | "cancel"
        self._streams: dict = {}                  # id -> open HTTP response, so pause/cancel can end a stalled read
        self._lock = threading.RLock()
        self._cv = threading.Condition(self._lock)
        self._subs: list[Callable[[dict], None]] = []
        self._workers: list[threading.Thread] = []
        self._stop = False
        self._last_emit: dict[str, float] = {}
        self._last_save = 0.0
        self.root.mkdir(parents=True, exist_ok=True)
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self._load()

    # ---- persistence ---------------------------------------------------------------------------------------
    def _load(self) -> None:
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        for j in data.get("jobs") or []:
            if not isinstance(j, dict) or "id" not in j:
                continue
            if j.get("state") in ACTIVE or j.get("state") == "queued":
                # Wumin stopped while this ran: keep what was downloaded, let the user resume.
                j["state"] = "paused"
                j["rate_bps"], j["eta_s"] = None, None
                j.setdefault("notes", []).append("Wumin was closed while this was running. Resume to continue.")
            self.jobs[j["id"]] = j
        # temp files that no job owns any more (cancelled while Wumin was closing): ours, safe to delete
        owned = {self._part(j).name for j in self.jobs.values()}
        for p in self.temp_dir.glob("*" + TEMP_SUFFIX):
            if p.name not in owned:
                try:
                    p.unlink()
                except OSError:
                    pass
        self._save(force=True)

    def _save(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_save < 2.0:
            return
        self._last_save = now
        from engine.config.store import atomic_write_json  # noqa: PLC0415
        with self._lock:
            data = json.loads(json.dumps({"schema_version": 1, "jobs": list(self.jobs.values())}, default=str))
            atomic_write_json(self.state_file, data)

    # ---- events ------------------------------------------------------------------------------------------------
    def subscribe(self, fn: Callable[[dict], None]) -> Callable[[], None]:
        self._subs.append(fn)
        return lambda: self._subs.remove(fn) if fn in self._subs else None

    def public(self, j: dict) -> dict:
        return {k: j.get(k) for k in self.PUBLIC}

    def _emit(self, j: dict, *, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_emit.get(j["id"], 0) < 0.25:
            return
        self._last_emit[j["id"]] = now
        ev = {"type": "download", "download": self.public(j)}
        for fn in list(self._subs):
            try:
                fn(ev)
            except Exception:  # noqa: BLE001 - a broken subscriber never stops a download
                pass

    def _set(self, j: dict, **kw) -> None:
        with self._lock:
            j.update(kw)
            j["updated"] = time.time()
        terminal = kw.get("state") is not None
        self._emit(j, force=terminal)
        self._save(force=terminal)

    # ---- queue ---------------------------------------------------------------------------------------------------
    def start(self) -> "DownloadManager":
        for i in range(self.concurrency):
            t = threading.Thread(target=self._worker, name=f"download-{i}", daemon=True)
            t.start()
            self._workers.append(t)
        return self

    def stop(self) -> None:
        with self._cv:
            self._stop = True
            for jid, j in self.jobs.items():
                if j["state"] in ACTIVE:
                    self._flags[jid] = "pause"
            self._cv.notify_all()
        for t in self._workers:
            t.join(timeout=5)
        self._save(force=True)

    def list(self) -> list[dict]:
        with self._lock:
            return [self.public(j) for j in sorted(self.jobs.values(), key=lambda j: -j["created"])]

    def get(self, jid: str) -> dict:
        with self._lock:
            j = self.jobs.get(jid)
        if not j:
            raise ValidationError("No such download.", details={"id": jid})
        return j

    def busy(self) -> bool:
        with self._lock:
            return any(j["state"] in ACTIVE + ("queued",) for j in self.jobs.values())

    def add(self, spec: dict) -> dict:
        """spec (already resolved and confirmed by the service): source, kind, title, file_name, url | local_path,
        total, expected_sha256, provider (ids), meta (for the library profile), delete_original."""
        kind = spec["kind"]
        if kind not in insp.KIND_DIRS:
            raise ValidationError(f"Wumin can't install '{kind}' files.")
        name = spec["file_name"]
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise ValidationError("Unsafe file name.")
        jid = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
        j = {"id": jid, "source": spec["source"], "kind": kind, "title": spec.get("title") or name, "file_name": name,
             "url": spec.get("url"), "local_path": spec.get("local_path"), "total": int(spec.get("total") or 0),
             "expected_sha256": (spec.get("expected_sha256") or "").lower() or None, "provider": spec.get("provider") or {},
             "meta": spec.get("meta") or {}, "architecture": spec.get("architecture"), "state": "queued", "bytes_done": 0,
             "rate_bps": None, "eta_s": None, "error": None, "created": time.time(), "updated": time.time(),
             "resumable": spec["source"] != "local", "notes": list(spec.get("notes") or []), "result": None,
             "delete_original": bool(spec.get("delete_original")), "verified": None}
        j["part_path"] = str(self._part(j))
        self._check_space(j)
        with self._cv:
            self.jobs[jid] = j
            self._cv.notify()
        self._emit(j, force=True)
        self._save(force=True)
        return self.public(j)

    def pause(self, jid: str) -> dict:
        j = self.get(jid)
        if j["source"] == "local":
            raise ValidationError("Copying a file can't be paused; cancel it instead (your file is untouched).")
        with self._cv:
            if j["state"] == "queued":
                self._set(j, state="paused")
            elif j["state"] == "downloading":
                if self._flags.get(jid) != "cancel":    # a pending cancel is never downgraded; repeats are no-ops
                    self._flags[jid] = "pause"
                self._abort_stream(jid)
            elif j["state"] in ("verifying", "installing"):
                raise ValidationError("It's almost done; it can't be paused now.")
        return self.public(j)

    def resume(self, jid: str) -> dict:
        j = self.get(jid)
        if j["state"] not in ("paused", "failed"):
            return self.public(j)
        self._check_space(j)
        with self._cv:
            self._set(j, state="queued", error=None)
            self._cv.notify()
        return self.public(j)

    retry = resume

    def cancel(self, jid: str) -> dict:
        j = self.get(jid)
        with self._cv:
            if j["state"] in ("queued", "paused", "failed"):
                self._discard_part(j)
                self._set(j, state="cancelled", rate_bps=None, eta_s=None)
            elif j["state"] in ACTIVE:
                if j["state"] == "installing":
                    raise ValidationError("It's being installed; it can't be cancelled now.")
                self._flags[jid] = "cancel"
                self._abort_stream(jid)
        return self.public(j)

    def remove(self, jid: str) -> None:
        j = self.get(jid)
        if j["state"] not in TERMINAL:
            raise ValidationError("Cancel it first.")
        with self._lock:
            self.jobs.pop(jid, None)
        self._save(force=True)

    # ---- helpers ------------------------------------------------------------------------------------------------
    def _part(self, j: dict) -> Path:
        if j.get("part_path"):
            return Path(j["part_path"])
        if j["source"] == "local":
            return self.dest_dir_for(j["kind"]) / (j["id"] + TEMP_SUFFIX)
        return self.temp_dir / (j["id"] + TEMP_SUFFIX)

    def _discard_part(self, j: dict) -> None:
        try:
            self._part(j).unlink()
        except (OSError, KeyError):
            pass

    def _check_space(self, j: dict) -> None:
        remaining = max(0, int(j.get("total") or 0) - (self._part(j).stat().st_size if self._part(j).exists() else 0))
        dest = self.dest_dir_for(j["kind"])
        checks = [(self.temp_dir if j["source"] != "local" else dest, remaining)]
        if j["source"] != "local" and not same_volume(self.temp_dir, dest):
            checks.append((dest, int(j.get("total") or 0)))
        for where, need in checks:
            free, keep = free_bytes(where), reserve_bytes(where)
            if need and free - need < keep:
                gb = 1024**3
                raise InsufficientDiskSpace(
                    f"Not enough free space: this needs {need / gb:.1f} GB and Wumin keeps {keep / gb:.0f} GB free, "
                    f"but the drive has {free / gb:.1f} GB left.",
                    details={"needed": need, "free": free, "reserve": keep})

    def _abort_stream(self, jid: str) -> None:
        """End a stalled network read at once (the worker then sees the flag); never blocks, safe to repeat."""
        r = self._streams.pop(jid, None)
        try:
            sock = r.fp.raw._sock
        except Exception:  # noqa: BLE001 - no stream, or already closed
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:                                     # Windows only wakes a blocked recv when the handle itself is closed
            socket.close(sock.detach())
        except OSError:
            pass

    def _flag(self, jid: str) -> str | None:
        with self._lock:
            return self._flags.get(jid)

    # ---- worker ---------------------------------------------------------------------------------------------------
    def _next(self) -> dict | None:
        with self._cv:
            while not self._stop:
                for j in sorted(self.jobs.values(), key=lambda j: j["created"]):
                    if j["state"] == "queued":
                        j["state"] = "copying" if j["source"] == "local" else "downloading"
                        return j
                self._cv.wait(timeout=1.0)
            return None

    def _worker(self) -> None:
        while True:
            j = self._next()
            if j is None:
                return
            self._flags.pop(j["id"], None)
            try:
                self._run(j)
            except _Stopped as s:
                with self._lock:                       # decide and settle together, so a Cancel that lands meanwhile wins
                    how = self._flags.get(j["id"]) or s.how
                    if how == "cancel":
                        self._discard_part(j)
                        self._set(j, state="cancelled", rate_bps=None, eta_s=None)
                    else:
                        self._set(j, state="paused", rate_bps=None, eta_s=None)
            except Exception as e:  # noqa: BLE001 - every failure ends in a visible 'failed' state
                from engine.errors import EngineError  # noqa: PLC0415
                if isinstance(e, EngineError):
                    err = {"message": credentials.scrub(e.message), "reason": (e.details or {}).get("reason") or e.code}
                else:
                    err = {"message": credentials.scrub(f"{type(e).__name__}: {e}"), "reason": "internal"}
                if j["source"] == "local":
                    self._discard_part(j)
                self._set(j, state="failed", error=err, rate_bps=None, eta_s=None)
            finally:
                with self._lock:
                    self._streams.pop(j["id"], None)
                    self._flags.pop(j["id"], None)

    def _run(self, j: dict) -> None:
        self._set(j, state=j["state"])
        sha = self._transfer(j)
        self._set(j, state="verifying", rate_bps=None, eta_s=None)
        self._verify(j, sha)
        self._set(j, state="installing")
        self._install(j, sha)

    def _progress(self, j: dict, done: int, t0: float, start_done: int) -> None:
        now = time.monotonic()
        rate = (done - start_done) / max(now - t0, 1e-6)
        eta = (j["total"] - done) / rate if rate > 0 and j["total"] else None
        with self._lock:
            j.update(bytes_done=done, rate_bps=round(rate), eta_s=round(eta) if eta is not None else None, updated=time.time())
        self._emit(j)
        self._save()

    def _transfer(self, j: dict) -> str:
        part = self._part(j)
        h = hashlib.sha256()
        if j["source"] == "local":
            src = Path(j["local_path"])
            if not src.is_file():
                raise DownloadError("The file you dropped isn't there any more.", details={"reason": "source_missing"})
            total = src.stat().st_size
            j["total"] = total
            t0, done = time.monotonic(), 0
            part.parent.mkdir(parents=True, exist_ok=True)
            with open(src, "rb") as fi, open(part, "wb") as fo:
                while True:
                    if self._flag(j["id"]):
                        raise _Stopped("cancel")
                    b = fi.read(CHUNK)
                    if not b:
                        break
                    fo.write(b)
                    h.update(b)
                    done += len(b)
                    self._progress(j, done, t0, 0)
            if done != total:
                raise DownloadError("The file changed while it was being copied.", details={"reason": "source_changed"})
            return h.hexdigest()

        have = part.stat().st_size if part.exists() else 0
        if j["total"] and have > j["total"]:
            part.unlink()
            have = 0
        if have:
            with open(part, "rb") as f:
                for b in iter(lambda: f.read(CHUNK), b""):
                    h.update(b)
        if j["total"] and have == j["total"]:
            return h.hexdigest()
        r = open_url(j["url"], start=have, op=self.op)
        with self._lock:
            self._streams[j["id"]] = r
        if self._flag(j["id"]):
            self._abort_stream(j["id"])
        with r:
            status = r.status
            if have and status != 206:
                have, h = 0, hashlib.sha256()            # the server ignored the range: start over
                j["notes"].append("The server couldn't continue the earlier download, so it started over.")
            total = None
            cr = r.headers.get("Content-Range") or ""
            if "/" in cr and cr.rsplit("/", 1)[1].isdigit():
                total = int(cr.rsplit("/", 1)[1])
            elif r.headers.get("Content-Length", "").isdigit():
                total = have + int(r.headers["Content-Length"])
            if total and j["total"] and total != j["total"]:
                j["notes"].append(f"The provider listed {j['total']} bytes but serves {total}; using the real size.")
            if total:
                j["total"] = total
            if not r.headers.get("Accept-Ranges") and status != 206:
                j["resumable"] = False
            ctype = (r.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype or "application/json" in ctype:
                raise DownloadError("The provider sent a web page instead of the file (it may need you to sign in).",
                                    details={"reason": "not_model"})
            t0, start_done, done = time.monotonic(), have, have
            with open(part, "ab" if have else "wb") as f:
                while True:
                    flag = self._flag(j["id"])
                    if flag:
                        raise _Stopped(flag)
                    try:
                        b = r.read(CHUNK)
                    except (OSError, TimeoutError, ValueError) as e:
                        if self._flag(j["id"]):
                            raise _Stopped(self._flag(j["id"])) from None
                        raise DownloadError(f"The connection dropped ({credentials.scrub(str(e))}). "
                                            "What arrived is kept; retry to continue.", details={"reason": "network"}) from None
                    if not b:
                        if self._flag(j["id"]):
                            raise _Stopped(self._flag(j["id"]))
                        break
                    f.write(b)
                    h.update(b)
                    done += len(b)
                    self._progress(j, done, t0, start_done)
        if j["total"] and done < j["total"]:
            raise DownloadError(f"The download stopped early ({done} of {j['total']} bytes). What arrived is kept; "
                                "retry to continue.", details={"reason": "incomplete"})
        return h.hexdigest()

    def _verify(self, j: dict, sha: str) -> None:
        part = self._part(j)
        exp = j.get("expected_sha256")
        if exp:
            if sha != exp:
                self._discard_part(j)
                raise DownloadError("The downloaded file doesn't match the checksum the provider published, so it "
                                    "wasn't installed. Retry to download it again.", details={"reason": "hash_mismatch"})
            j["verified"] = "sha256"
        else:
            j["verified"] = "header"
            if j["source"] != "local":
                j["notes"].append("The provider published no checksum; the file was checked by reading its model header.")
        if j["file_name"].lower().endswith(".safetensors"):
            try:
                tensors, meta = insp.read_header(part)
            except (insp.NotSafetensors, OSError) as e:
                if j["source"] != "local":
                    self._discard_part(j)
                raise DownloadError(f"The file isn't a usable model: {e}", details={"reason": "not_model"}) from None
            det = insp.detect(tensors, meta)
            if det["kind"] not in ("unknown", j["kind"]):
                j["notes"].append(f"The file turned out to be a {insp.KIND_LABELS.get(det['kind'], det['kind'])}, "
                                  f"so it goes to that folder instead.")
                j["kind"] = det["kind"]
            if det["architecture"] != "unknown" and not (j.get("architecture") in insp.SDXL_FAMILY and det["architecture"] == "sdxl"):
                j["architecture"] = det["architecture"]
            j["detected"] = det

    def _install(self, j: dict, sha: str) -> None:
        part = self._part(j)
        dest_dir = self.dest_dir_for(j["kind"])
        dest_dir.mkdir(parents=True, exist_ok=True)
        existing = self.find_duplicate(sha, int(j["total"] or 0))
        if existing:
            self._discard_part(j)
            self._finish_original(j)
            j["notes"].append("You already have this exact file, so nothing was copied.")
            self._set(j, state="completed", result={"duplicate_of": existing, "sha256": sha, "path": None},
                      bytes_done=j["total"])
            return
        target = dest_dir / j["file_name"]
        n = 2
        while target.exists():
            if target.stat().st_size == j["total"] and _sha256(target) == sha:
                self._discard_part(j)
                self._finish_original(j)
                j["notes"].append("You already have this exact file, so nothing was copied.")
                self._set(j, state="completed", result={"duplicate_of": target.name, "sha256": sha, "path": None})
                return
            stem, ext = os.path.splitext(j["file_name"])
            target = dest_dir / f"{stem}-{n}{ext}"
            n += 1
        if target.name != j["file_name"]:
            j["notes"].append(f"A different file called {j['file_name']} is already installed, so this one was saved "
                              f"as {target.name}. Nothing was replaced.")
        staging = dest_dir / (j["id"] + TEMP_SUFFIX)
        if part != staging:
            if not same_volume(part, dest_dir):
                self._check_space({**j, "source": "local"})
            shutil.move(str(part), str(staging))
        if target.exists():   # appeared meanwhile: never replace it
            raise DownloadError(f"{target.name} appeared while installing; nothing was replaced.", details={"reason": "conflict"})
        os.rename(staging, target)
        result = {"path": str(target), "file": target.name, "sha256": sha, "duplicate_of": None}
        self._finish_original(j)
        j["result"] = result
        if self.on_installed:
            try:
                result.update(self.on_installed({**j, "installed_path": str(target), "sha256": sha}) or {})
            except Exception as e:  # noqa: BLE001 - the file is installed; a profile problem is reported, not fatal
                j["notes"].append(f"Installed, but Wumin couldn't prepare its details: {credentials.scrub(str(e))}")
        self._set(j, state="completed", result=result, bytes_done=j["total"])

    def _finish_original(self, j: dict) -> None:
        if j["source"] == "local" and j.get("delete_original"):
            try:
                Path(j["local_path"]).unlink()
                j["notes"].append("Your original file was deleted, as you asked.")
            except OSError as e:
                j["notes"].append(f"Your original file couldn't be deleted ({e}); it's still there.")


class _Stopped(Exception):
    def __init__(self, how: str):
        super().__init__(how)
        self.how = how


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()
