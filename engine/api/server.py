"""Local HTTP + WebSocket API around EngineService (standard library only).

Security model
  * binds to 127.0.0.1 only; the port is chosen by the OS unless one is given;
  * a fresh random token per session; every request needs `Authorization: Bearer <token>`
    (the WebSocket may pass it as ?token=, since browsers cannot set headers on a WebSocket);
  * the Host header must be the loopback address the server is bound to (DNS-rebinding guard);
  * a request with an Origin header is accepted only from loopback or Tauri origins;
  * no endpoint takes a filesystem path or a command: ids are validated names, images are served only
    from the app's own outputs folder, and request bodies are capped at 1 MiB.

Discovery: <data>/run/api.json holds {url, port, token, pid} while the server runs (deleted on shutdown).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import queue as queue_mod
import re
import secrets
import socket
import struct
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from engine import i18n
from engine import __version__
from engine.api import validate as v
from engine.config import store
from engine.errors import ConfigError, EngineError, ValidationError
from engine.paths import data_dir, run_dir
from engine.api.library_routes import LIBRARY_ROUTES, LibraryRoutes
from engine.api.setup_routes import SETUP_ROUTES, SetupRoutes

API = "/api/v1"
MAX_BODY = 1024 * 1024
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
ALLOWED_ORIGIN = re.compile(r"^(tauri://localhost|https?://tauri\.localhost|https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?)$")
# Responses that carry the user's own words (history, prompts, settings): never run through the translator.
_RAW_PATHS = re.compile(r"^/api/v1/(history|settings|characters)")
STATUS_FOR_CODE = {"validation_error": 400, "config_error": 400, "model_not_available": 404, "not_found": 404,
                   "service_unavailable": 503, "forge_not_found": 503, "lmstudio_error": 502, "forge_error": 502}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details=None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def runtime_file() -> Path:
    return run_dir() / "api.json"


# ---- WebSocket (RFC 6455, server side, text frames only) ------------------------------------
def ws_accept(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()


def ws_frame(payload: bytes, opcode: int = 0x1) -> bytes:
    n = len(payload)
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + struct.pack(">H", n)
    else:
        head += bytes([127]) + struct.pack(">Q", n)
    return head + payload


def ws_read_frame(rfile) -> tuple[int, bytes] | None:
    h = rfile.read(2)
    if len(h) < 2:
        return None
    opcode, masked, n = h[0] & 0x0F, h[1] & 0x80, h[1] & 0x7F
    if n == 126:
        n = struct.unpack(">H", rfile.read(2))[0]
    elif n == 127:
        n = struct.unpack(">Q", rfile.read(8))[0]
    if n > 65536:
        return None
    mask = rfile.read(4) if masked else b"\0\0\0\0"
    data = bytearray(rfile.read(n))
    for i in range(len(data)):
        data[i] ^= mask[i % 4]
    return opcode, bytes(data)


# ---- server ------------------------------------------------------------------------------
class EngineAPI(LibraryRoutes, SetupRoutes):
    def __init__(self, svc, *, port: int = 0, token: str | None = None, queue=None, write_runtime_file: bool = True):
        from engine.jobs.queue import DEFAULT_RUNNERS, JobQueue  # noqa: PLC0415
        self.svc = svc
        self.token = token or secrets.token_urlsafe(32)
        # Read-only token for <img src="…?mt=…">: an <img> tag cannot send an Authorization header. It opens
        # image routes only, never anything that changes state.
        self.media_token = secrets.token_urlsafe(24)
        self.queue = queue or JobQueue(svc, DEFAULT_RUNNERS)
        self.write_runtime_file = write_runtime_file
        self._ws_clients: set[queue_mod.Queue] = set()
        self._ws_lock = threading.Lock()
        self._unsub = self.queue.subscribe(self._broadcast)
        self._init_library()
        self._init_setup()
        api = self

        class Handler(_Handler):
            engine = api

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.started_at = time.time()
        self._thread: threading.Thread | None = None
        self._stopped = threading.Event()
        self._stop_lock = threading.Lock()
        self._stop_done = threading.Event()
        self._closed = False

    # lifecycle
    def start(self) -> "EngineAPI":
        self._thread = threading.Thread(target=self.httpd.serve_forever, name="engine-api", daemon=True)
        self._thread.start()
        self._start_library()
        if self.write_runtime_file:
            store.atomic_write_json(runtime_file(), {"url": self.url, "port": self.port, "token": self.token,
                                                    "media_token": self.media_token, "instance_id": self.queue.instance_id,
                                                    "pid": os.getpid(), "started_at": self.started_at, "version": __version__})
        return self

    def serve_until_stopped(self) -> None:
        try:
            while not self._stopped.wait(0.5):
                pass
        except KeyboardInterrupt:
            pass
        self.stop()

    def stop(self) -> None:
        """Idempotent and safe from any thread; a second caller waits until the first has finished cleaning up,
        so the process never exits half-way through shutdown."""
        with self._stop_lock:
            first = not self._closed
            self._closed = True
        if not first:
            self._stop_done.wait(30)
            return
        try:
            self._stop_inner()
        finally:
            self._stop_done.set()

    def _stop_inner(self) -> None:
        self._stopped.set()
        self._unsub()
        with self._ws_lock:
            for q in self._ws_clients:
                q.put(None)
        try:
            self._stop_library()
        except Exception:  # noqa: BLE001 - shutdown continues regardless
            pass
        self.queue.shutdown()
        self.httpd.shutdown()
        self.httpd.server_close()
        if self.write_runtime_file:
            try:
                rf = runtime_file()
                if rf.exists() and json.loads(rf.read_text()).get("pid") == os.getpid():
                    rf.unlink()
            except (OSError, ValueError):
                pass

    def _broadcast(self, ev: dict) -> None:
        with self._ws_lock:
            for q in list(self._ws_clients):
                if q.qsize() < 1000:
                    q.put(ev)

    # ---- route implementations -------------------------------------------------------
    def r_health(self, req):
        return {"ok": True, "version": __version__, "pid": os.getpid(), "uptime_s": round(time.time() - self.started_at, 1),
                "queue_idle": self.queue.idle(), "instance_id": self.queue.instance_id, "last_seq": self.queue.last_seq}

    def r_status(self, req):
        return self.svc.status(fresh=req.query.get("fresh") == "1") | {
            "queue": {"idle": self.queue.idle(), "jobs": self.queue.list(10)},
            "instance_id": self.queue.instance_id, "last_seq": self.queue.last_seq}

    def r_events(self, req):
        try:
            after = int(req.query.get("after", "0"))
        except ValueError:
            raise ApiError(400, "validation_error", "'after' must be a number.") from None
        return self.queue.events_after(after)

    def r_settings_get(self, req):
        s = self.svc.settings
        return {**s, "effective": {"outputs_dir": str(self.svc.outputs_path()),
                                   "data_dir": str(data_dir())}}

    def r_settings_put(self, req):
        patch = v.app_settings_patch(req.json(dict))
        if "forge" in patch and not self.queue.idle():
            raise ApiError(409, "busy", "Forge settings can't change while a job is running.")
        self.svc.update_app_settings(patch)
        return self.r_settings_get(req)

    def r_forge(self, req):
        return {"path": self.svc.forge_path(), **self.svc.forge_manager().status()}

    def r_forge_start(self, req):
        if not self.queue.idle():
            raise ApiError(409, "busy", "A job is running; Forge is already managed by the queue.")
        inst, _ = self.svc.ensure_forge()
        return inst.to_dict()

    def r_forge_stop(self, req):
        # Only a Forge this engine launched. A user-started Forge is never stopped through the API.
        if not self.queue.idle():
            raise ApiError(409, "busy", "A job is running; cancel it first.")
        return self.svc.forge_manager().stop()

    def r_lmstudio(self, req):
        lm = self.svc.lm()
        up = lm.ping()
        out = {"url": lm.base, "server_running": up}
        if up:
            out["models"] = [{"key": m["key"], "type": m.get("type"), "size_bytes": m.get("size_bytes"),
                              "quant": (m.get("quantization") or {}).get("name"), "loaded": bool(m.get("loaded_instances"))}
                             for m in lm.models()]
        return out

    def r_lmstudio_unload(self, req):
        if not self.queue.idle():
            raise ApiError(409, "busy", "A job is running.")
        return {"unloaded": self.svc.require_lm().unload_all()}

    def r_models(self, req):
        return self.svc.models(start_forge=req.query.get("start_forge") == "1")

    def r_profiles(self, req):
        reg = self.svc.registry
        return {"architectures": reg.architectures() if hasattr(reg, "architectures") else None,
                "loras": self.svc.lora_catalog(req.query.get("architecture", "anima"))}

    def r_defaults(self, req):
        return store.load_user_defaults()

    def r_defaults_put(self, req):
        b = req.json(dict)
        key = b.get("key")
        if key not in v.ALLOWED_OVERRIDES:
            raise ValidationError(f"Unknown default '{key}'.")
        value = v.overrides({key: b.get("value")})[key] if b.get("value") is not None else None
        arch = v.ident(b["architecture"], "architecture") if b.get("architecture") else None
        return store.set_user_default(key, value, architecture=arch)

    def r_presets(self, req):
        return store.list_presets()

    def r_preset_get(self, req, pid):
        return store.load_preset(v.ident(pid, "preset"))

    def r_preset_save(self, req):
        b = req.json(dict)
        pid = v.ident(b.get("id"), "id")
        data = b.get("data")
        if not isinstance(data, dict):
            raise ValidationError("'data' must be an object.")
        clean = {k: data[k] for k in ("name", "description", "architecture", "checkpoint") if isinstance(data.get(k), str)}
        clean["settings"] = v.overrides(data.get("settings") or {})
        if data.get("style") is not None:
            clean["style"] = self._user_style(pid, data["style"], clean)
        path = store.save_preset(pid, clean, overwrite=bool(b.get("overwrite")))
        return {"saved": pid, "file": Path(path).name}

    def _user_style(self, pid: str, st, preset: dict) -> dict:
        """A user's own style preset: same format as the curated ones. Its LoRAs are pinned to their Civitai version
        when Wumin knows it, so it keeps working if a file is renamed; the example picture is copied from history."""
        import shutil  # noqa: PLC0415
        from engine.paths import presets_dir  # noqa: PLC0415
        if not isinstance(st, dict) or set(st) - {"summary", "llm", "example_history_id"}:
            raise ValidationError("'style' must be {summary, llm, example_history_id}.")
        if not preset.get("architecture"):
            raise ValidationError("A style preset needs the model family it was made for.")
        out = {"family": pid, "family_name": preset.get("name") or pid,
               "summary": v.text(st.get("summary") or "", "summary", required=False, max_len=300) or "",
               "llm": v.text(st.get("llm") or "", "llm", required=False, max_len=800) or "", "requires": []}
        for lo in preset["settings"].get("loras") or []:
            lid = lo["id"] if isinstance(lo, dict) else str(lo)
            prof = None
            try:
                prof = self.svc.registry.lora(lid)
            except Exception:  # noqa: BLE001
                pass
            out["requires"].append({"lora": lid, "weight": float(lo.get("weight", 1.0)) if isinstance(lo, dict) else 1.0,
                                    "civitai_version_id": ((prof or {}).get("civitai") or {}).get("versionId"),
                                    "name": (prof or {}).get("display_name") or lid})
        hid = st.get("example_history_id")
        if hid:
            rec = self._hist(v.history_id(hid, "example_history_id"))
            src = Path(rec.get("image_path") or "")
            if not (src.is_file() and self.svc.history.is_own_image(str(src))):
                raise ValidationError("That example picture can't be used.")
            dest = presets_dir() / "images"
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest / f"{pid}{src.suffix.lower()}")
            out["example"] = f"{pid}{src.suffix.lower()}"
        return out

    def r_preset_example(self, req, pid):
        from engine import styles  # noqa: PLC0415
        p = styles.example_path(store.load_preset(v.ident(pid, "preset")))
        if not p:
            raise ApiError(404, "not_found", "This preset has no example picture.")
        ctype = "image/jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "image/png"
        return (ctype, p.read_bytes(), "private, max-age=3600")

    def r_preset_duplicate(self, req, pid):
        b = req.json(dict)
        new_id = v.ident(b.get("new_id"), "new_id")
        store.duplicate_preset(v.ident(pid, "preset"), new_id, v.text(b.get("name"), "name", required=False, max_len=120))
        return {"duplicated": pid, "new_id": new_id}

    def r_preset_delete(self, req, pid):
        store.delete_preset(v.ident(pid, "preset"))
        return {"deleted": pid}

    def r_interpret(self, req):
        body = v.generate_request(req.json(dict))
        job = self.queue.submit("interpret", {k: body[k] for k in ("description", "preset", "overrides", "llm_model")},
                                timeout_s=300)
        wait = min(float(req.query.get("wait", "120")), 300)
        job = self.queue.wait(job.id, wait)
        if job.state == "completed":
            return job.result
        if job.state in ("failed", "cancelled"):
            raise ApiError(502 if job.state == "failed" else 409, (job.error or {}).get("code", job.state),
                           (job.error or {}).get("message", job.state), job.error)
        return ApiError(202, "queued", "Interpretation is queued behind other GPU work; poll the job.", {"job_id": job.id})

    def r_compile(self, req):
        b = req.json(dict)
        intent = b.pop("intent", None)
        body = v.generate_request(b)
        from engine.jobs.preview import compile_preview  # noqa: PLC0415
        return compile_preview(self.svc, body, intent)

    def r_jobs(self, req):
        return self.queue.list(int(req.query.get("limit", "50")))

    def r_job_submit(self, req):
        b = req.json(dict)
        kind = b.get("kind", "generate")
        if kind not in ("generate", "upscale"):
            raise ValidationError("kind must be 'generate' or 'upscale' (interpretation: POST /prompt/interpret).")
        body = v.generate_request(b) if kind == "generate" else v.upscale_request(b)
        job = self.queue.submit(kind, body)
        return ApiError(202, "queued", "Job queued.", {"job": job.to_dict() | {"position": self.queue.position(job.id)}})

    def _job(self, jid):
        job = self.queue.get(jid)
        if not job:
            raise ApiError(404, "not_found", f"No job '{jid}'.")
        return job

    def r_job_get(self, req, jid):
        job = self._job(jid)
        return job.to_dict(events=req.query.get("events") == "1") | {"position": self.queue.position(jid)}

    def r_job_cancel(self, req, jid):
        self._job(jid)
        return self.queue.cancel(jid).to_dict()

    def r_history(self, req):
        hq = v.history_query(req.query)
        items = self.svc.history.list(hq["limit"], offset=hq["offset"], q=hq["q"], status=hq["status"])
        if req.query.get("paged") != "1":
            return items  # Stage 1 shape: a plain list
        return {"items": items, "offset": hq["offset"], "limit": hq["limit"],
                "total": self.svc.history.count(q=hq["q"], status=hq["status"])}

    def r_catalog(self, req):
        return self.svc.catalog()

    def r_resolve(self, req):
        b = req.json(dict)
        if set(b) - {"preset", "overrides"}:
            raise ValidationError("resolve takes {preset, overrides}.")
        preset = v.ident(b["preset"], "preset") if b.get("preset") else None
        return self.svc.resolve_preview(preset, v.overrides(b.get("overrides")))

    def r_history_reveal(self, req, hid):
        """Show the image in Windows Explorer. Only images this app saved; the path never comes from the client."""
        rec = self._hist(hid)
        p = rec.get("image_path")
        if not p or not self.svc.history.is_own_image(p) or not Path(p).is_file():
            raise ApiError(404, "not_found", "That image file isn't there any more.")
        if os.name != "nt":
            return {"revealed": False, "path": p}
        import subprocess  # noqa: PLC0415
        subprocess.Popen(["explorer.exe", "/select,", str(Path(p))], creationflags=0x08000000)  # CREATE_NO_WINDOW
        return {"revealed": True, "path": p}

    def _hist(self, hid):
        if not re.match(r"^[0-9]{8}_[0-9]{6}_[0-9a-f]{6}$", hid):
            raise ApiError(400, "validation_error", "Bad history id.")
        rec = self.svc.history.get(hid)
        if not rec:
            raise ApiError(404, "not_found", f"No history entry '{hid}'.")
        return rec

    def r_history_get(self, req, hid):
        return self._hist(hid)

    def r_history_image(self, req, hid):
        rec = self._hist(hid)
        p = rec.get("image_path")
        if not p:
            raise ApiError(404, "not_found", "This entry has no image.")
        if not self.svc.history.is_own_image(p):
            raise ApiError(403, "forbidden", "Image is outside the app's outputs folder.")
        return ("image/png", Path(p).read_bytes(), "private, max-age=31536000, immutable")

    # ---- Stage 4.5: saved characters --------------------------------------------------------------------------
    def r_characters(self, req):
        from engine import characters  # noqa: PLC0415
        return {"characters": characters.list_characters()}

    def r_character_get(self, req, cid):
        from engine import characters  # noqa: PLC0415
        return characters.get(cid)

    def r_character_create(self, req):
        from engine import characters  # noqa: PLC0415
        return characters.create(req.json(dict))

    def r_character_update(self, req, cid):
        from engine import characters  # noqa: PLC0415
        return characters.update(cid, req.json(dict))

    def r_character_delete(self, req, cid):
        from engine import characters  # noqa: PLC0415
        characters.delete(cid)
        return {"deleted": cid}

    def r_character_discover(self, req):
        """Names in a description -> character LoRAs (installed first, then Civitai). Nothing is installed here."""
        from engine import discovery  # noqa: PLC0415
        from engine.errors import ProviderError  # noqa: PLC0415
        b = req.json(dict)
        text = v.text(b.get("text") or "", "text", required=False, max_len=2000) or ""
        arch = v.ident(b.get("architecture"), "architecture")
        profiles = self.svc.registry.all("loras")
        installed = self.svc._installed_lora_names()
        inst = {pid: p for pid, p in profiles.items() if installed is None or p.get("file") in installed}
        by_v = {str((p.get("civitai") or {}).get("versionId")): pid for pid, p in inst.items() if (p.get("civitai") or {}).get("versionId")}
        by_m = {str((p.get("civitai") or {}).get("modelId")): pid for pid, p in inst.items() if (p.get("civitai") or {}).get("modelId")}
        out = []
        for c in discovery.candidates(text):
            local = discovery.local_matches(c["name"], inst, arch)
            online, err = [], None
            try:
                online = discovery.search(c["name"], arch, installed_by_version=by_v, installed_by_model=by_m,
                                          allow_nsfw=bool((self.svc.settings.get("downloads") or {}).get("show_nsfw")))
            except ProviderError as e:
                err = e.message
            seen = {x["installed_id"] for x in local}
            results = local + [r for r in online if not r.get("installed_id") or r["installed_id"] not in seen]
            if results or err:
                out.append({**c, "results": results[:3], "error": err})
        return {"candidates": out}

    def r_character_duplicate(self, req, cid):
        from engine import characters  # noqa: PLC0415
        return characters.duplicate(cid)

    def r_shutdown(self, req):
        threading.Thread(target=lambda: (time.sleep(0.3), self.stop()), daemon=True).start()
        return {"stopping": True}


ROUTES = [
    ("GET", r"/health", "r_health"), ("GET", r"/status", "r_status"), ("GET", r"/events", "r_events"),
    ("GET", r"/settings/app", "r_settings_get"), ("PUT", r"/settings/app", "r_settings_put"),
    ("GET", r"/forge", "r_forge"), ("POST", r"/forge/start", "r_forge_start"), ("POST", r"/forge/stop", "r_forge_stop"),
    ("GET", r"/lmstudio", "r_lmstudio"), ("POST", r"/lmstudio/unload", "r_lmstudio_unload"),
    ("GET", r"/models", "r_models"), ("GET", r"/profiles", "r_profiles"),
    ("GET", r"/defaults", "r_defaults"), ("PUT", r"/defaults", "r_defaults_put"),
    ("GET", r"/presets", "r_presets"), ("POST", r"/presets", "r_preset_save"),
    ("GET", r"/presets/([^/]+)/example", "r_preset_example"),
    ("GET", r"/presets/([^/]+)", "r_preset_get"), ("DELETE", r"/presets/([^/]+)", "r_preset_delete"),
    ("POST", r"/presets/([^/]+)/duplicate", "r_preset_duplicate"),
    ("POST", r"/prompt/interpret", "r_interpret"), ("POST", r"/prompt/compile", "r_compile"),
    ("GET", r"/jobs", "r_jobs"), ("POST", r"/jobs", "r_job_submit"),
    ("GET", r"/jobs/([^/]+)", "r_job_get"), ("POST", r"/jobs/([^/]+)/cancel", "r_job_cancel"),
    ("GET", r"/history", "r_history"), ("GET", r"/history/([^/]+)", "r_history_get"),
    ("POST", r"/history/([^/]+)/reveal", "r_history_reveal"),
    ("GET", r"/catalog", "r_catalog"), ("POST", r"/resolve", "r_resolve"),
    ("GET", r"/history/([^/]+)/image", "r_history_image"),
    ("POST", r"/shutdown", "r_shutdown"),
    ("GET", r"/characters", "r_characters"), ("POST", r"/characters", "r_character_create"),
    ("GET", r"/characters/([^/]+)", "r_character_get"), ("PUT", r"/characters/([^/]+)", "r_character_update"),
    ("DELETE", r"/characters/([^/]+)", "r_character_delete"),
    ("POST", r"/characters/([^/]+)/duplicate", "r_character_duplicate"),
    ("POST", r"/characters/discover", "r_character_discover"),
    *LIBRARY_ROUTES,
    *SETUP_ROUTES,
]
_COMPILED = [(m, re.compile("^" + API + p + "$"), fn) for m, p, fn in ROUTES]


class _Req:
    def __init__(self, handler, query):
        self.h = handler
        self.query = {k: vals[-1] for k, vals in query.items()}
        self._body = None

    def drain(self) -> None:
        """Read a body the route didn't use. Left on a kept-alive connection, it would be taken for the start of the
        next request (seen in Phase 3: POST /setup/complete with "{}", then the browser's next preflight failed)."""
        if self._body is None:
            n = int(self.h.headers.get("Content-Length") or 0)
            if 0 < n <= MAX_BODY:
                self.h.rfile.read(n)
                self._body = {}
            elif n > MAX_BODY:
                self.h.close_connection = True

    def json(self, typ=dict, max_body: int = MAX_BODY):
        if self._body is None:
            n = int(self.h.headers.get("Content-Length") or 0)
            if n > max_body:
                raise ApiError(413, "too_large", f"Request body exceeds {max_body // (1024 * 1024)} MiB.")
            raw = self.h.rfile.read(n) if n else b""
            try:
                self._body = json.loads(raw or b"{}")
            except ValueError:
                raise ApiError(400, "bad_json", "Body is not valid JSON.") from None
        if not isinstance(self._body, typ):
            raise ApiError(400, "bad_json", f"Body must be a JSON {typ.__name__}.")
        return self._body


class _Handler(BaseHTTPRequestHandler):
    engine: EngineAPI
    server_version = "local-image-studio-engine"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # keep the console quiet; jobs log through events
        pass

    # guards
    MEDIA_ROUTE = re.compile("^" + API + r"(/history/[^/]+/image|/preview|/presets/[^/]+/example|/loras/[^/]+/thumb)$")

    def _guard(self, *, allow_query_token: bool = False, media_ok: bool = False) -> None:
        host = (self.headers.get("Host") or "").lower()
        port = self.engine.port
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            raise ApiError(421, "bad_host", "Host header must be the loopback address.")
        origin = self.headers.get("Origin")
        if origin and not ALLOWED_ORIGIN.match(origin):
            raise ApiError(403, "bad_origin", "Origin not allowed.")
        auth = self.headers.get("Authorization") or ""
        tok = auth[7:] if auth.startswith("Bearer ") else None
        if tok is None and allow_query_token:
            tok = parse_qs(urlparse(self.path).query).get("token", [None])[-1]
        if tok is None and media_ok:
            mt = parse_qs(urlparse(self.path).query).get("mt", [None])[-1]
            if mt and secrets.compare_digest(mt, self.engine.media_token):
                return
        if not tok or not secrets.compare_digest(tok, self.engine.token):
            raise ApiError(401, "unauthorized", "Missing or wrong token.")

    def _send(self, status: int, body, ctype: str = "application/json", cache: str | None = None) -> None:
        self._last_status = status
        if status >= 400 and isinstance(body, dict):
            self._last_error = str((body.get("error") or {}).get("message") or "")[:200]
        if not isinstance(body, bytes) and ctype == "application/json" and (status >= 400 or not _RAW_PATHS.match(urlparse(self.path).path)):
            body = i18n.localize(body)     # readable engine messages in the user's language (engine/i18n.py)
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache or "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        origin = self.headers.get("Origin")
        if origin and ALLOWED_ORIGIN.match(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(data)

    def _err(self, status, code, message, details=None):
        if int(self.headers.get("Content-Length") or 0):
            self.close_connection = True      # a refused request's body may be unread: don't reuse the connection
        self._send(status, {"error": {"code": code, "message": message, "details": details}})

    def do_OPTIONS(self):  # CORS preflight for the future webview UI
        origin = self.headers.get("Origin")
        if not origin or not ALLOWED_ORIGIN.match(origin):
            return self._err(403, "bad_origin", "Origin not allowed.")
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _dispatch(self, method: str) -> None:
        url = urlparse(self.path)
        try:
            if method == "GET" and url.path == API + "/ws":
                self._guard(allow_query_token=True)
                return self._websocket()
            self._guard(media_ok=method == "GET" and bool(self.MEDIA_ROUTE.match(url.path)))
            for m, rx, fn in _COMPILED:
                mt = rx.match(url.path)
                if mt and m == method:
                    rq = _Req(self, parse_qs(url.query))
                    try:
                        out = getattr(self.engine, fn)(rq, *mt.groups())
                    finally:
                        rq.drain()
                    if isinstance(out, ApiError):
                        return self._send(out.status, {"status": out.code, "message": out.message, **(out.details or {})})
                    if isinstance(out, tuple):
                        return self._send(200, out[1], out[0], cache=out[2] if len(out) > 2 else None)
                    return self._send(200, out)
            if any(rx.match(url.path) for _, rx, _ in _COMPILED):
                return self._err(405, "method_not_allowed", f"{method} not allowed here.")
            return self._err(404, "not_found", "No such endpoint.")
        except ApiError as e:
            self._err(e.status, e.code, e.message, e.details)
        except ValidationError as e:
            self._err(400, e.code, e.message, e.details)
        except EngineError as e:
            d = e.to_dict()
            status = 404 if "not found" in e.message.lower() or "unknown preset" in e.message.lower() else \
                STATUS_FOR_CODE.get(d.get("code"), 400 if isinstance(e, ConfigError) else 500)
            self._err(status, d.get("code", "engine_error"), e.message, {"hint": e.hint, "details": e.details})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # noqa: BLE001
            self._err(500, "internal", f"{type(e).__name__}: {e}")

    def _logged(self, method: str) -> None:
        """Diagnostics, opt-in: with a file named 'log-requests' in data/run, each request's method, path (no query,
        so no tokens), status and time go to data/logs/api_requests.log."""
        t0 = time.monotonic()
        self._last_status, self._last_error = None, None
        try:
            self._dispatch(method)
        finally:
            try:
                if (run_dir() / "log-requests").exists():
                    from engine.paths import logs_dir  # noqa: PLC0415
                    with open(logs_dir() / "api_requests.log", "a", encoding="utf-8") as f:
                        f.write(f"{time.strftime('%H:%M:%S')} {method} {urlparse(self.path).path} {self._last_status} "
                                f"{(time.monotonic() - t0) * 1000:.0f}ms origin={self.headers.get('Origin')} "
                                f"{self._last_error or ''}\n")
            except OSError:
                pass

    def do_GET(self):
        self._logged("GET")

    def do_POST(self):
        self._logged("POST")

    def do_PUT(self):
        self._logged("PUT")

    def do_DELETE(self):
        self._logged("DELETE")

    # WebSocket: server pushes job events; the client may send "ping" or {"subscribe": job_id}.
    def _websocket(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if (self.headers.get("Upgrade") or "").lower() != "websocket" or not key:
            raise ApiError(400, "bad_upgrade", "Expected a WebSocket upgrade.")
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", ws_accept(key))
        self.end_headers()
        self.close_connection = True
        q: queue_mod.Queue = queue_mod.Queue()
        filt = {"job": None}
        eng = self.engine
        with eng._ws_lock:
            eng._ws_clients.add(q)
        lock = threading.Lock()

        def send(obj, opcode=0x1):
            with lock:
                self.wfile.write(ws_frame(obj if isinstance(obj, bytes) else json.dumps(i18n.localize(obj), default=str).encode(), opcode))
                self.wfile.flush()

        def pump():
            try:
                send({"type": "hello", "version": __version__, "queue_idle": eng.queue.idle(),
                      "instance_id": eng.queue.instance_id, "last_seq": eng.queue.last_seq})
                while True:
                    try:
                        ev = q.get(timeout=20)
                    except queue_mod.Empty:
                        send(b"", 0x9)  # ping keeps idle connections alive
                        continue
                    if ev is None:
                        send(b"", 0x8)
                        return
                    if filt["job"] and ev.get("job_id") != filt["job"]:
                        continue
                    send(ev)
            except (OSError, ValueError):  # socket closed underneath us
                return

        t = threading.Thread(target=pump, daemon=True)
        t.start()
        try:
            self.connection.settimeout(None)
            while True:
                fr = ws_read_frame(self.rfile)
                if fr is None or fr[0] == 0x8:
                    break
                if fr[0] == 0x9:
                    send(fr[1], 0xA)
                elif fr[0] == 0x1:
                    try:
                        msg = json.loads(fr[1] or b"{}")
                    except ValueError:
                        msg = {}
                    if isinstance(msg, dict) and "subscribe" in msg:
                        filt["job"] = msg["subscribe"] or None
                        send({"type": "subscribed", "job_id": filt["job"]})
        except OSError:
            pass
        finally:
            with eng._ws_lock:
                eng._ws_clients.discard(q)
            q.put(None)


def serve(svc, *, port: int = 0, on_ready=None) -> EngineAPI:
    api = EngineAPI(svc, port=port).start()
    if on_ready:
        on_ready(api)
    return api


def free_loopback_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
