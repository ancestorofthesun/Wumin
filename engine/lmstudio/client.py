"""LM Studio client: native REST v1 for model management, OpenAI-compatible chat for
schema-constrained structured output.

Verified live in Phase 0 (LM Studio 0.4.29): GET /api/v1/models, POST /api/v1/models/load,
POST /api/v1/models/unload, POST /v1/chat/completions with response_format=json_schema and
reasoning_effort="none".
"""

from __future__ import annotations

import json
import time

from engine.errors import (HttpError, LMStudioError, ModelNotAvailable, ServiceUnavailable,
                           StructuredOutputError)
from engine.lmstudio import install
from engine.util.http import get_json, port_open, post_json
from engine.util.proc import run


class LMStudioClient:
    def __init__(self, base_url: str | None = None, timeout: float = 10.0):
        if base_url is None:
            cfg = install.server_config()
            base_url = f"http://127.0.0.1:{cfg['port']}"
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def _u(self, p: str) -> str:
        return f"{self.base}{p}"

    # ---- server ------------------------------------------------------------
    def ping(self) -> bool:
        # A local port nobody listens on takes Windows about 2 s to refuse (it retries the connection), which made
        # every setup check wait. A server on this computer accepts a connection within milliseconds.
        from urllib.parse import urlsplit  # noqa: PLC0415
        u = urlsplit(self.base)
        if (u.hostname or "") in ("127.0.0.1", "localhost", "::1") and u.port and not port_open(u.hostname, u.port, 0.25):
            return False
        try:
            get_json(self._u("/api/v1/models"), timeout=3)
            return True
        except (ServiceUnavailable, HttpError):
            return False

    def ensure_server(self, wait_s: float = 45.0, on_log=None) -> dict:
        """Start the local server via the lms CLI if it is not answering. Does not change settings."""
        if self.ping():
            return {"started": False, "already_running": True}
        cli = install.lms_cli()
        if not cli:
            raise ServiceUnavailable("LM Studio server is not running and the lms CLI was not found.",
                                     hint="Open LM Studio and enable Developer > Local Server.")
        port = self.base.rsplit(":", 1)[-1]
        steps = []
        rc, out, err = run([cli, "server", "start", "--port", port], timeout=60)
        steps.append({"cmd": "lms server start", "rc": rc, "out": (out or err)[-400:]})
        if on_log:
            on_log(f"lms server start -> rc {rc}")
        t0 = time.monotonic()
        while time.monotonic() - t0 < wait_s:
            if self.ping():
                return {"started": True, "steps": steps}
            time.sleep(1.5)
        raise ServiceUnavailable("LM Studio server did not come up.", details={"steps": steps},
                                 hint="Open LM Studio once (it starts its background service), then retry.")

    # ---- models ------------------------------------------------------------
    def models(self) -> list[dict]:
        return get_json(self._u("/api/v1/models"), timeout=self.timeout).get("models", [])

    def llms(self) -> list[dict]:
        return [m for m in self.models() if m.get("type") == "llm"]

    def loaded_llms(self) -> list[dict]:
        return [m for m in self.llms() if m.get("loaded_instances")]

    def get_model(self, key: str) -> dict:
        for m in self.models():
            if m.get("key") == key:
                return m
        raise ModelNotAvailable(f"Model '{key}' is not installed in LM Studio.",
                                details={"installed": [m.get("key") for m in self.llms()]})

    def choose_model(self, preferred: str | None = None) -> dict:
        """Preferred key if installed; else an already-loaded LLM; else the smallest installed LLM."""
        llms = self.llms()
        if not llms:
            raise ModelNotAvailable("No language model is installed in LM Studio.",
                                    hint="Download one (engine llm plan/download) before using prompt assistance.")
        if preferred:
            for m in llms:
                if m.get("key") == preferred:
                    return m
        loaded = [m for m in llms if m.get("loaded_instances")]
        if loaded:
            return loaded[0]
        return sorted(llms, key=lambda m: m.get("size_bytes") or 0)[0]

    def load(self, key: str, context_length: int = 8192) -> dict:
        m = self.get_model(key)
        if m.get("loaded_instances"):
            return {"instance_id": m["loaded_instances"][0]["id"], "status": "already_loaded"}
        try:
            return post_json(self._u("/api/v1/models/load"), {"model": key, "context_length": context_length}, timeout=300)
        except HttpError as e:
            raise LMStudioError(f"Could not load '{key}': {e.message}", details=e.details) from None

    def unload_instance(self, instance_id: str) -> None:
        post_json(self._u("/api/v1/models/unload"), {"instance_id": instance_id}, timeout=60)

    def stop_server(self) -> bool:
        """Stop the local server via the lms CLI (only called for a server this engine started)."""
        cli = install.lms_cli()
        if not cli:
            return False
        rc, _, _ = run([cli, "server", "stop"], timeout=30)
        for _ in range(10):
            if not self.ping():
                return True
            time.sleep(0.5)
        return rc == 0 and not self.ping()

    def unload_all(self) -> list[str]:
        """Unload every loaded LLM instance (embeddings are left alone)."""
        done = []
        for m in self.loaded_llms():
            for inst in m.get("loaded_instances", []):
                post_json(self._u("/api/v1/models/unload"), {"instance_id": inst["id"]}, timeout=60)
                done.append(inst["id"])
        return done

    # ---- structured chat ---------------------------------------------------
    @staticmethod
    def supports_reasoning_off(model: dict) -> bool:
        r = (model.get("capabilities") or {}).get("reasoning")
        return bool(r) and "off" in (r.get("allowed_options") or [])

    def chat_json(self, model: dict, system: str, user: str, schema: dict, *, schema_name: str = "result",
                  temperature: float = 0.2, max_tokens: int = 1200) -> tuple[dict, dict]:
        """Schema-constrained completion. Returns (parsed_json, meta). Reasoning is disabled when the model allows it."""
        body = {
            "model": model["key"], "temperature": temperature, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {"name": schema_name, "strict": True, "schema": schema}},
        }
        reasoning_disabled = False
        if (model.get("capabilities") or {}).get("reasoning"):
            body["reasoning_effort"] = "none"
            reasoning_disabled = True
        t0 = time.monotonic()
        try:
            resp = post_json(self._u("/v1/chat/completions"), body, timeout=300)
        except HttpError as e:
            raise LMStudioError(f"LM Studio chat request failed: {e.message}", details=e.details) from None
        elapsed = round(time.monotonic() - t0, 2)
        choice = (resp.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        content = msg.get("content") or ""
        usage = resp.get("usage") or {}
        meta = {"model": model["key"], "elapsed_s": elapsed, "usage": usage, "finish_reason": choice.get("finish_reason"),
                "reasoning_disabled": reasoning_disabled,
                "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")}
        if not content.strip():
            hint = "The model spent its budget on reasoning; disable reasoning or raise max_tokens." \
                if msg.get("reasoning_content") else None
            raise StructuredOutputError("The model returned no content.", hint=hint, details=meta)
        try:
            return json.loads(content), meta
        except ValueError:
            raise StructuredOutputError("The model's output was not valid JSON.", details={**meta, "content": content[:800]}) from None
