"""In-process fake Forge, LM Studio and Hugging Face servers for offline tests."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import struct
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def make_png(w: int = 8, h: int = 8, rgb=(200, 30, 30)) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class _Server:
    handler_cls: type

    def __init__(self):
        self.calls: list[tuple[str, str, dict | None, float]] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None, raw: bytes | None = None, headers=None, ctype="application/json"):
                body = raw if raw is not None else (json.dumps(obj).encode() if obj is not None else b"")
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                outer.calls.append(("GET", self.path, None, time.monotonic()))
                outer.handle(self, "GET", self.path, None)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
                outer.calls.append(("POST", self.path, body, time.monotonic()))
                outer.handle(self, "POST", self.path, body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def handle(self, h, method, path, body):  # pragma: no cover - overridden
        h._send(404, {"detail": "not found"})

    def posts(self, path):
        return [c for c in self.calls if c[0] == "POST" and c[1].startswith(path)]


class FakeForge(_Server):
    def __init__(self, *, gen_seconds: float = 1.2, no_prompt_history=True, cmd_flags_broken=False, loras_route=True):
        self.loras_route = loras_route
        self.gen_seconds = gen_seconds
        self.cmd_flags_broken = cmd_flags_broken
        self.no_prompt_history = no_prompt_history
        self.state = {"job": "", "step": 0, "steps": 0, "progress": 0.0}
        self.interrupted = False
        super().__init__()

    def handle(self, h, method, path, body):
        p = path.split("?")[0]
        if p == "/sdapi/v1/cmd-flags":
            if self.cmd_flags_broken:  # Forge Neo 2.33 bug when launched with --port
                return h._send(500, {"error": "ResponseValidationError", "detail": "port: Input should be a valid string"})
            return h._send(200, {"api": True, "nowebui": True, "no_prompt_history": self.no_prompt_history,
                                 "api_server_stop": True, "port": self.port})
        if p == "/sdapi/v1/sd-models":
            return h._send(200, [{"title": "anima-base-v1.0.safetensors [bd43b7cffe]", "model_name": "anima-base-v1.0",
                                  "filename": r"C:\AI\forge\models\Stable-diffusion\anima-base-v1.0.safetensors"}])
        if p == "/sdapi/v1/sd-modules":
            return h._send(200, [{"model_name": "qwen_3_06b_base.safetensors", "filename": r"C:\m\qwen_3_06b_base.safetensors"},
                                 {"model_name": "qwen_image_vae.safetensors", "filename": r"C:\m\qwen_image_vae.safetensors"}])
        if p == "/sdapi/v1/loras" and self.loras_route:
            return h._send(200, [{"name": n, "path": rf"C:\m\{n}.safetensors", "metadata": {"x": 1}}
                                 for n in ("FixStyleA_anima_lora", "wide_shot-anima", "pixel", "FixUncle_AnimaB_v02",
                                           "anima-base-1-light-concepts-v31", "anima-highres-aesthetic-boost", "Dark_Slider_Anima")])
        if p == "/sdapi/v1/samplers":
            return h._send(200, [{"name": "ER SDE"}, {"name": "Euler a"}])
        if p == "/sdapi/v1/schedulers":
            return h._send(200, [{"name": "beta", "label": "Beta"}, {"name": "normal", "label": "Normal"}])
        if p == "/sdapi/v1/upscalers":
            return h._send(200, [{"name": "None"}, {"name": "4x-AnimeSharp"}])
        if p == "/sdapi/v1/script-info":
            return h._send(200, [{"name": "adetailer", "is_alwayson": True}, {"name": "soft inpainting", "is_alwayson": True}])
        if p == "/sdapi/v1/memory":
            return h._send(200, {"cuda": {"system": {"free": 3e9, "used": 5e9, "total": 8e9}}})
        if p == "/sdapi/v1/progress":
            return h._send(200, {"progress": self.state["progress"], "eta_relative": 1.0,
                                 "state": {"job": self.state["job"], "sampling_step": self.state["step"],
                                           "sampling_steps": self.state["steps"]}})
        if p == "/sdapi/v1/interrupt" and method == "POST":
            self.interrupted = True
            return h._send(200, {})
        if p == "/sdapi/v1/options":
            if method == "POST":
                return h._send(500, {"detail": "TEST FAILURE: options must never be posted"})
            return h._send(200, {"sd_model_checkpoint": "x"})
        if p in ("/sdapi/v1/unload-checkpoint", "/sdapi/v1/server-stop") and method == "POST":
            return h._send(200, {})
        if p == "/sdapi/v1/extra-single-image" and method == "POST":
            if body.get("upscaler_1") not in ("None", "4x-AnimeSharp"):
                return h._send(422, {"detail": "unknown upscaler"})
            return h._send(200, {"image": base64.b64encode(make_png(16, 16)).decode(), "html_info": ""})
        if p in ("/sdapi/v1/txt2img", "/sdapi/v1/img2img") and method == "POST":
            steps = int(body.get("steps", 10))
            self.state.update(job="scripts_txt2img" if p.endswith("txt2img") else "scripts_img2img", steps=steps, step=0, progress=0.0)
            self.interrupted = False
            for i in range(steps):
                if self.interrupted:
                    break
                time.sleep(self.gen_seconds / steps)
                self.state.update(step=i + 1, progress=(i + 1) / steps)
            self.state.update(job="", progress=0.0)
            png = base64.b64encode(make_png(min(body.get("width", 64), 512), min(body.get("height", 64), 512))).decode()
            info = {"seed": 1234 if body.get("seed", -1) == -1 else body["seed"],
                    "infotexts": [f"{body['prompt']}\nSteps: {steps}, Shift: {body.get('distilled_cfg_scale')}, Version: neo-2.33"]}
            return h._send(200, {"images": [png], "parameters": body, "info": json.dumps(info)})
        return h._send(404, {"detail": "Not Found"})


class FakeLMStudio(_Server):
    def __init__(self, content: dict | None = None, reasoning=True):
        self.loaded: list[str] = []
        self.content = content
        self.reasoning = reasoning
        self.empty_content = False
        super().__init__()

    def _models(self):
        cap = {"vision": True, "reasoning": {"allowed_options": ["off", "on"], "default": "on"}} if self.reasoning else {}
        return [{"type": "llm", "key": "qwen3.5-4b", "size_bytes": 3_383_082_464, "max_context_length": 262144,
                 "quantization": {"name": "Q4_K_M"}, "capabilities": cap,
                 "loaded_instances": [{"id": k} for k in self.loaded if k == "qwen3.5-4b"]},
                {"type": "embedding", "key": "nomic", "size_bytes": 84_000_000, "loaded_instances": []}]

    def handle(self, h, method, path, body):
        if path == "/api/v1/models":
            return h._send(200, {"models": self._models()})
        if path == "/api/v1/models/load":
            self.loaded.append(body["model"])
            return h._send(200, {"instance_id": body["model"], "status": "loaded"})
        if path == "/api/v1/models/unload":
            self.loaded = [k for k in self.loaded if k != body["instance_id"]]
            return h._send(200, {"instance_id": body["instance_id"]})
        if path == "/v1/chat/completions":
            if self.empty_content:
                return h._send(200, {"choices": [{"message": {"content": "", "reasoning_content": "thinking..."}}],
                                     "usage": {"completion_tokens_details": {"reasoning_tokens": 900}}})
            c = self.content or {
                "subject": "a young martial artist", "action": "standing calmly", "setting": "beneath a moonlit forest canopy",
                "composition": "full body", "lighting": "moonlight", "mood": "serene",
                "tags": ["1boy", "solo", "martial arts", "forest", "night", "moon", "1boy"], "exclude": ["text"],
                "aspect_suggestion": "2:3",
                "recommendations": [{"type": "suggest_lora", "lora_id": "wide_shot-anima", "suggested_weight": 0.6,
                                     "reason": "Emphasises the large forest canopy."}]}
            return h._send(200, {"choices": [{"message": {"content": json.dumps(c)}, "finish_reason": "stop"}],
                                 "usage": {"completion_tokens": 120, "completion_tokens_details": {"reasoning_tokens": 0}}})
        return h._send(404, {"error": "not found"})


class FakeHF(_Server):
    def __init__(self, files: dict[str, bytes], repo="pub/Model-GGUF", bad_hash_for: str | None = None,
                 cut_after: int | None = None):
        self.files = files
        self.repo = repo
        self.bad_hash_for = bad_hash_for
        self.cut_after = cut_after  # simulate a dropped connection after N bytes (first request only)
        self.range_requests: list[str] = []
        super().__init__()

    def handle(self, h, method, path, body):
        if path.startswith(f"/api/models/{self.repo}/tree/"):
            items = []
            for name, data in self.files.items():
                sha = hashlib.sha256(data).hexdigest()
                if name == self.bad_hash_for:
                    sha = "0" * 64
                items.append({"type": "file", "path": name, "size": len(data), "lfs": {"oid": sha, "size": len(data)}})
            items.append({"type": "file", "path": "README.md", "size": 10})
            return h._send(200, items)
        m = re.match(rf"^/{re.escape(self.repo)}/resolve/main/(.+)$", path)
        if m and m.group(1) in self.files:
            data = self.files[m.group(1)]
            rng = h.headers.get("Range")
            if rng:
                self.range_requests.append(rng)
                start = int(rng.split("=")[1].split("-")[0])
                part = data[start:]
                return h._send(206, raw=part, ctype="application/octet-stream",
                               headers={"Content-Range": f"bytes {start}-{len(data) - 1}/{len(data)}"})
            if self.cut_after is not None:
                cut, self.cut_after = self.cut_after, None
                h.send_response(200)
                h.send_header("Content-Length", str(len(data)))
                h.end_headers()
                h.wfile.write(data[:cut])
                h.wfile.flush()
                h.connection.shutdown(2)
                return
            return h._send(200, raw=data, ctype="application/octet-stream")
        return h._send(404, {"error": "nf"})
