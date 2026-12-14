"""Forge Neo REST client. Only endpoints verified in Phase 0 are used.

Rule: never call POST /sdapi/v1/options; it persists to the user's config.json.
All generation settings go through per-request `override_settings`.
"""

from __future__ import annotations

import base64
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from engine.errors import ForgeError, HttpError, ServiceUnavailable
from engine.util.http import get_json, post_json


@dataclass
class Txt2ImgResult:
    images: list[bytes]
    info: dict
    parameters: dict
    elapsed_s: float
    progress_log: list[dict] = field(default_factory=list)

    @property
    def infotext(self) -> str | None:
        texts = self.info.get("infotexts") or []
        return texts[0] if texts else None


_NO_CMD_FLAGS: set[str] = set()


class ForgeClient:
    def __init__(self, base_url: str, timeout: float = 10.0):
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def _u(self, path: str) -> str:
        return f"{self.base}{path}"

    # ---- identity / health -------------------------------------------------
    def cmd_flags(self) -> dict:
        return get_json(self._u("/sdapi/v1/cmd-flags"), timeout=self.timeout)

    def is_forge_neo(self) -> bool:
        """Forge-specific route /sdapi/v1/sd-modules distinguishes Forge from A1111.
        (cmd-flags is not used: Forge Neo 2.33 returns HTTP 500 for it when launched with --port.)"""
        try:
            get_json(self._u("/sdapi/v1/sd-modules"), timeout=self.timeout)
            return True
        except (HttpError, ServiceUnavailable):
            return False

    def health(self) -> dict:
        t0 = time.monotonic()
        try:
            get_json(self._u("/sdapi/v1/progress?skip_current_image=true"), timeout=self.timeout)
        except ServiceUnavailable as e:
            return {"ok": False, "url": self.base, "error": e.message}
        except HttpError as e:
            return {"ok": False, "url": self.base, "error": e.message,
                    "hint": "Something answers on this port but the /sdapi API is not enabled (missing --api/--nowebui?)"}
        res = {"ok": True, "url": self.base, "latency_ms": round((time.monotonic() - t0) * 1000), "flags_known": False}
        if self.base in _NO_CMD_FLAGS:
            return res
        try:
            flags = self.cmd_flags()
            res.update(flags_known=True, api_only=bool(flags.get("nowebui")),
                       no_prompt_history=bool(flags.get("no_prompt_history")),
                       server_stop_enabled=bool(flags.get("api_server_stop")))
        except HttpError:
            # Forge Neo answers this route with HTTP 500 and a stack trace in its log when started with --port.
            # Asked once per Forge address; the flags then come from the process command line.
            _NO_CMD_FLAGS.add(self.base)
        except ServiceUnavailable:
            pass
        return res

    # ---- enumeration -------------------------------------------------------
    def checkpoints(self) -> list[dict]:
        return get_json(self._u("/sdapi/v1/sd-models"), timeout=self.timeout)

    def modules(self) -> list[dict]:
        return get_json(self._u("/sdapi/v1/sd-modules"), timeout=self.timeout)

    def loras(self, with_metadata: bool = False) -> list[dict]:
        items = get_json(self._u("/sdapi/v1/loras"), timeout=30)
        if not with_metadata:
            items = [{k: v for k, v in i.items() if k != "metadata"} for i in items]
        return items

    def samplers(self) -> list[str]:
        return [s["name"] for s in get_json(self._u("/sdapi/v1/samplers"), timeout=self.timeout)]

    def schedulers(self) -> list[str]:
        return [s.get("label") or s.get("name") for s in get_json(self._u("/sdapi/v1/schedulers"), timeout=self.timeout)]

    def upscalers(self) -> list[str]:
        return [u["name"] for u in get_json(self._u("/sdapi/v1/upscalers"), timeout=self.timeout)]

    def alwayson_scripts(self) -> list[str]:
        info = get_json(self._u("/sdapi/v1/script-info"), timeout=self.timeout)
        return sorted({s["name"] for s in info if s.get("is_alwayson")})

    def memory(self) -> dict:
        return get_json(self._u("/sdapi/v1/memory"), timeout=self.timeout)

    def options_read(self) -> dict:
        """GET only (read). Writing options is deliberately not implemented."""
        return get_json(self._u("/sdapi/v1/options"), timeout=self.timeout)

    def refresh_checkpoints(self) -> None:
        post_json(self._u("/sdapi/v1/refresh-checkpoints"), timeout=60)

    def refresh_loras(self) -> None:
        try:
            post_json(self._u("/sdapi/v1/refresh-loras"), timeout=60)
        except HttpError:
            pass  # route may not exist on all builds; a fresh GET /loras rescans anyway

    # ---- generation --------------------------------------------------------
    def progress(self) -> dict:
        return get_json(self._u("/sdapi/v1/progress?skip_current_image=true"), timeout=self.timeout)

    def interrupt(self) -> None:
        post_json(self._u("/sdapi/v1/interrupt"), timeout=self.timeout)

    def unload_checkpoint(self) -> None:
        post_json(self._u("/sdapi/v1/unload-checkpoint"), timeout=60)

    def server_stop(self) -> bool:
        try:
            post_json(self._u("/sdapi/v1/server-stop"), timeout=10)
            return True
        except (HttpError, ServiceUnavailable):
            return False

    def txt2img(self, payload: dict, **kw) -> Txt2ImgResult:
        """Submit txt2img on a worker thread and poll /progress until it returns."""
        return self._generate("/sdapi/v1/txt2img", payload, **kw)

    def img2img(self, payload: dict, **kw) -> Txt2ImgResult:
        """img2img and inpainting (payload carries init_images and optionally mask)."""
        return self._generate("/sdapi/v1/img2img", payload, **kw)

    def extra_single_image(self, image_png: bytes, *, upscaler: str, scale: float, timeout: float = 600.0) -> bytes:
        """Upscale one image with a Forge upscaler (no diffusion). Returns PNG bytes."""
        body = {"image": base64.b64encode(image_png).decode(), "upscaling_resize": float(scale), "upscaler_1": upscaler,
                "resize_mode": 0, "show_extras_results": True}
        try:
            resp = post_json(self._u("/sdapi/v1/extra-single-image"), body, timeout=timeout)
        except HttpError as e:
            raise ForgeError(f"Forge rejected the upscale: {e.message}", details=e.details) from None
        img = resp.get("image")
        if not img:
            raise ForgeError("Forge returned no upscaled image", details={"html_info": resp.get("html_info")})
        return base64.b64decode(img.split(",", 1)[-1])

    def _generate(
        self,
        route: str,
        payload: dict,
        *,
        timeout: float = 1800.0,
        poll_interval: float = 1.0,
        on_progress: Callable[[dict], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> Txt2ImgResult:
        holder: dict = {}

        def worker():
            try:
                holder["resp"] = post_json(self._u(route), payload, timeout=timeout)
            except Exception as e:  # noqa: BLE001 - surfaced below
                holder["err"] = e

        t0 = time.monotonic()
        th = threading.Thread(target=worker, daemon=True)
        th.start()
        log: list[dict] = []
        interrupted = False
        while th.is_alive():
            th.join(poll_interval)
            if not th.is_alive():
                break
            if cancel_event is not None and cancel_event.is_set() and not interrupted:
                try:
                    self.interrupt()
                except ForgeError:
                    pass
                interrupted = True
            try:
                p = self.progress()
            except (HttpError, ServiceUnavailable):
                continue
            st = p.get("state") or {}
            ev = {"t": round(time.monotonic() - t0, 1), "progress": round(float(p.get("progress") or 0), 3),
                  "step": st.get("sampling_step"), "steps": st.get("sampling_steps"), "eta_s": p.get("eta_relative"),
                  "job": st.get("job"), "job_no": st.get("job_no"), "job_count": st.get("job_count")}
            log.append(ev)
            if on_progress:
                on_progress(ev)
            if time.monotonic() - t0 > timeout:
                break
        elapsed = round(time.monotonic() - t0, 2)
        if "err" in holder:
            e = holder["err"]
            if isinstance(e, HttpError):
                raise ForgeError(f"Forge rejected the request: {e.message}", details=e.details) from None
            if isinstance(e, ServiceUnavailable):
                raise ForgeError("Forge stopped responding during generation", details=e.details) from None
            raise ForgeError(f"Generation failed: {e}") from None
        resp = holder.get("resp")
        if not resp:
            raise ForgeError("Generation timed out", details={"timeout_s": timeout})
        info = resp.get("info")
        if isinstance(info, str):
            try:
                info = json.loads(info)
            except ValueError:
                info = {"raw": info}
        images = [base64.b64decode(b.split(",", 1)[-1]) for b in (resp.get("images") or [])]
        if not images:
            raise ForgeError("Forge returned no images", details={"info": info})
        return Txt2ImgResult(images=images, info=info or {}, parameters=resp.get("parameters") or {},
                             elapsed_s=elapsed, progress_log=log)
