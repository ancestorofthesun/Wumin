"""Live smoke test of the local API against the real Forge and LM Studio (`engine selftest api`).

Starts the API in-process on a random loopback port and drives it over real HTTP + WebSocket exactly as a UI
would: guards, enumeration, compile preview, LLM interpretation through the queue, a generation streamed over
the WebSocket, queue ordering, cancelling a queued job and a running job, and the Forge safety checks.
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import socket
import struct
import threading
import time
from pathlib import Path

from engine.paths import data_dir, ensure


class _Client:
    def __init__(self, api):
        self.api = api

    def call(self, method, path, body=None, *, token=True, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=600)
        h = {"Host": host or f"127.0.0.1:{self.api.port}"}
        if token:
            h["Authorization"] = f"Bearer {self.api.token}"
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, "/api/v1" + path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, (json.loads(raw) if r.getheader("Content-Type") == "application/json" else raw)


class _WS(threading.Thread):
    def __init__(self, api):
        super().__init__(daemon=True)
        self.events = []
        self.s = socket.create_connection(("127.0.0.1", api.port), timeout=900)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /api/v1/ws?token={api.token} HTTP/1.1\r\nHost: 127.0.0.1:{api.port}\r\n"
                        f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                        "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        self.f = self.s.makefile("rb")
        self.status = self.f.readline().decode().strip()
        while self.f.readline() not in (b"\r\n", b""):
            pass

    def run(self):
        try:
            while True:
                h = self.f.read(2)
                if len(h) < 2:
                    return
                n = h[1] & 0x7F
                if n == 126:
                    n = struct.unpack(">H", self.f.read(2))[0]
                elif n == 127:
                    n = struct.unpack(">Q", self.f.read(8))[0]
                payload = self.f.read(n)
                if h[0] & 0x0F == 0x1:
                    self.events.append(json.loads(payload))
                elif h[0] & 0x0F == 0x8:
                    return
        except OSError:
            return


def _stat(p: Path):
    try:
        s = p.stat()
        return [s.st_size, s.st_mtime]
    except OSError:
        return None


def run(svc, *, llm_model: str | None = None, log=print) -> dict:
    from engine.api.server import EngineAPI  # noqa: PLC0415
    res: dict = {"checks": {}, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    ok = res["checks"]
    forge_path = Path(svc.forge_path())
    safe_before = {n: _stat(forge_path / n) for n in ("config.json", "params.txt")}
    out_before = len(list((forge_path / "output").rglob("*.png"))) if (forge_path / "output").exists() else 0
    api = EngineAPI(svc).start()
    c = _Client(api)
    try:
        res["url"] = api.url
        ok["bound_loopback"] = api.httpd.server_address[0] == "127.0.0.1"
        ok["no_token_401"] = c.call("GET", "/health", token=False)[0] == 401
        ok["bad_host_421"] = c.call("GET", "/health", host="example.com")[0] == 421
        ok["health"] = c.call("GET", "/health")[0] == 200
        st, status = c.call("GET", "/status")
        ok["status"] = st == 200
        res["status_forge_running"] = (status.get("forge") or {}).get("running")
        st, models = c.call("GET", "/models?start_forge=1")
        ok["models"] = st == 200 and bool((models.get("forge") or {}).get("checkpoints"))
        res["models_counts"] = {"checkpoints": len(models["forge"].get("checkpoints", [])), "loras": len(models["forge"].get("loras", [])),
                                "samplers": len(models["forge"].get("samplers", [])), "llms": [m["key"] for m in models.get("lmstudio") or [] if isinstance(m, dict)]}
        ok["presets"] = c.call("GET", "/presets")[0] == 200
        ok["path_preset_rejected"] = c.call("POST", "/jobs", {"description": "x", "preset": "..\\..\\x"})[0] == 400
        st, comp = c.call("POST", "/prompt/compile", {"description": "a fox sprite", "preset": "anima-default"})
        ok["compile_preview"] = st == 200 and comp.get("payload") is not None and not comp["lora_check"]["errors"]
        log(f"compile: {st}")
        t = time.monotonic()
        st, interp = c.call("POST", "/prompt/interpret", {"description": "medium close-up of an old swordmaster, candlelight",
                                                          "preset": "anima-default", "llm_model": llm_model})
        ok["interpret"] = st == 200 and bool(interp.get("intent", {}).get("composition"))
        res["interpret"] = {"status": st, "seconds": round(time.monotonic() - t, 1),
                            "intent": interp.get("intent") if st == 200 else interp, "model": (interp.get("meta") or {}).get("model")}
        log(f"interpret: {st} in {res['interpret']['seconds']} s")

        ws = _WS(api)
        ws.start()
        ok["websocket_upgrade"] = "101" in ws.status
        base = {"preset": "anima-default", "llm_model": llm_model}
        st1, j1 = c.call("POST", "/jobs", {**base, "description": "a lone swordsman on a misty bamboo bridge", "assist": "on",
                                           "overrides": {"seed": 777}})
        st2, j2 = c.call("POST", "/jobs", {**base, "description": "queued then cancelled", "assist": "off"})
        st3, j3 = c.call("POST", "/jobs", {**base, "description": "a red pagoda at dusk", "assist": "off", "overrides": {"seed": 778}})
        j1, j2, j3 = j1["job"]["id"], j2["job"]["id"], j3["job"]["id"]
        ok["submit_202"] = st1 == st2 == st3 == 202
        ok["queued_position"] = c.call("GET", f"/jobs/{j3}")[1]["position"] in (2, 3)
        ok["cancel_queued"] = c.call("POST", f"/jobs/{j2}/cancel")[1]["state"] == "cancelled"
        api.queue.wait(j1, 900)
        api.queue.wait(j3, 900)
        jobs = {j: c.call("GET", f"/jobs/{j}")[1] for j in (j1, j2, j3)}
        res["jobs"] = {j: {k: d.get(k) for k in ("state", "history_id", "started_at", "finished_at", "error")} |
                       {"timings": (d.get("result") or {}).get("timings"), "safety": (d.get("result") or {}).get("safety")}
                       for j, d in jobs.items()}
        ok["job1_completed"] = jobs[j1]["state"] == "completed"
        ok["job3_completed"] = jobs[j3]["state"] == "completed"
        ok["order_and_no_overlap"] = bool(jobs[j1]["finished_at"] and jobs[j3]["started_at"]
                                          and jobs[j3]["started_at"] >= jobs[j1]["finished_at"])
        ok["llm_unloaded_before_generation"] = (jobs[j1].get("result") or {}).get("safety", {}).get("llm_loaded_during_generation") is False
        kinds = [(e["type"], e.get("job_id")) for e in ws.events]
        ok["ws_progress"] = any(k == "progress" and j == j1 for k, j in kinds)
        ok["ws_intent"] = any(k == "intent" and j == j1 for k, j in kinds)
        res["ws_event_count"] = len(ws.events)
        if ok["job1_completed"]:
            st, png = c.call("GET", f"/history/{jobs[j1]['history_id']}/image")
            ok["image_served"] = st == 200 and png[:4] == b"\x89PNG"
            res["images"] = [c.call("GET", f"/history/{jobs[j]['history_id']}")[1].get("image_path") for j in (j1, j3)]

        # cancel a running generation
        st, j4 = c.call("POST", "/jobs", {**base, "description": "to be interrupted", "assist": "off",
                                          "overrides": {"steps": 40, "seed": 779}})
        j4 = j4["job"]["id"]
        t = time.monotonic()
        while c.call("GET", f"/jobs/{j4}")[1]["stage"] != "generating" and time.monotonic() - t < 300:
            time.sleep(0.5)
        time.sleep(3)
        c.call("POST", f"/jobs/{j4}/cancel")
        api.queue.wait(j4, 120)
        d4 = c.call("GET", f"/jobs/{j4}")[1]
        h4 = c.call("GET", f"/history/{d4['history_id']}")[1] if d4.get("history_id") else {}
        ok["cancel_running"] = d4["state"] == "cancelled" and h4.get("status") == "cancelled" and not h4.get("image_path")
        res["cancel_running"] = {"state": d4["state"], "history_status": h4.get("status"), "progress_at_cancel": d4.get("progress"),
                                 "seconds_to_stop": round(time.monotonic() - t, 1)}
        log(f"cancel running: {d4['state']}")
        ok["queue_idle_after"] = api.queue.idle()
        ws.s.close()
    finally:
        api.stop()
    safe_after = {n: _stat(forge_path / n) for n in ("config.json", "params.txt")}
    ok["forge_config_unchanged"] = safe_before["config.json"] == safe_after["config.json"]
    ok["params_txt_unchanged"] = safe_before["params.txt"] == safe_after["params.txt"]
    out_after = len(list((forge_path / "output").rglob("*.png"))) if (forge_path / "output").exists() else 0
    ok["no_new_files_in_forge_output"] = out_after == out_before
    from engine.api.server import runtime_file  # noqa: PLC0415
    ok["runtime_file_removed"] = not runtime_file().exists()
    res["forge_files"] = {"before": safe_before, "after": safe_after}
    res["passed"] = all(ok.values())
    path = ensure(data_dir() / "benchmarks") / "api_smoke_latest.json"
    path.write_text(json.dumps(res, indent=2, default=str))
    res["report"] = str(path)
    return res


def run_workflows(svc, *, log=print) -> dict:
    """Live: txt2img, hires fix, img2img, inpaint and upscale through the API, one after another on the GPU queue."""
    import base64 as b64  # noqa: PLC0415
    from engine.api.server import EngineAPI  # noqa: PLC0415
    from engine.hardware import gpu  # noqa: PLC0415
    from engine.storage.png import encode_gray, verify_png  # noqa: PLC0415
    forge_path = Path(svc.forge_path())
    safe_before = {n: _stat(forge_path / n) for n in ("config.json", "params.txt")}
    api = EngineAPI(svc).start()
    c = _Client(api)
    res: dict = {"steps": {}, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    peak = {"vram_used_mib": 0}
    stop = threading.Event()

    def sampler():
        while not stop.is_set():
            s = gpu.vram_snapshot() or {}
            peak["vram_used_mib"] = max(peak["vram_used_mib"], s.get("memory_used_mib") or 0)
            time.sleep(1.0)

    threading.Thread(target=sampler, daemon=True).start()

    def job(name, body):
        peak["vram_used_mib"] = 0
        t = time.monotonic()
        st, r = c.call("POST", "/jobs", body)
        if st != 202:
            res["steps"][name] = {"ok": False, "status": st, "error": r}
            log(f"{name}: rejected {st} {r}")
            return None
        j = api.queue.wait(r["job"]["id"], 1200)
        d = c.call("GET", f"/jobs/{j.id}")[1]
        out = {"ok": j.state == "completed", "state": j.state, "seconds": round(time.monotonic() - t, 1),
               "peak_vram_mib": peak["vram_used_mib"], "error": j.error, "history_id": d.get("history_id")}
        if out["ok"]:
            h = c.call("GET", f"/history/{d['history_id']}")[1]
            out["image"] = h.get("image_path")
            out["size"] = [h.get("width"), h.get("height")]
        res["steps"][name] = out
        log(f"{name}: {j.state} in {out['seconds']} s, peak VRAM {out['peak_vram_mib']} MiB, size {out.get('size')}")
        return out

    try:
        models = c.call("GET", "/models?start_forge=1")[1]
        ups = models["forge"].get("upscalers") or []
        res["upscalers_available"] = ups
        real_ups = [u for u in ups if u not in ("None", "Lanczos", "Nearest") and not u.startswith("Latent")]
        base = {"preset": "anima-default", "assist": "off"}
        desc = "a lone swordsman in a grey robe standing on a misty bamboo bridge, full body"
        t2i = job("txt2img", {**base, "description": desc, "overrides": {"seed": 4242, "width": 768, "height": 768}})
        job("hires_fix_latent", {**base, "description": desc, "overrides": {"seed": 4242, "width": 768, "height": 768},
                                 "hires": {"scale": 1.5, "upscaler": "Latent", "denoise": 0.5}})
        if real_ups:
            job("hires_fix_model_upscaler", {**base, "description": desc, "overrides": {"seed": 4242, "width": 768, "height": 768},
                                             "hires": {"scale": 1.5, "upscaler": real_ups[0], "denoise": 0.35}})
        if t2i and t2i["ok"]:
            hid = t2i["history_id"]
            job("img2img", {**base, "description": "a lone swordsman in a red robe standing on a misty bamboo bridge, full body",
                            "mode": "img2img", "source_history_id": hid, "denoise": 0.55, "overrides": {"seed": 4243}})
            src = Path(t2i["image"]).read_bytes()
            s = verify_png(src)
            w, h = s["width"], s["height"]
            mask = encode_gray(w, h, lambda x, y: 255 if (w * 0.3 < x < w * 0.7 and h * 0.05 < y < h * 0.45) else 0)
            job("inpaint", {**base, "description": "a lone swordsman wearing a wide straw hat, full body",
                            "mode": "inpaint", "init_image_b64": b64.b64encode(src).decode(),
                            "mask_b64": b64.b64encode(mask).decode(), "denoise": 0.85, "overrides": {"seed": 4244}})
            if real_ups:
                job("upscale_x2", {"kind": "upscale", "source_history_id": hid, "upscaler": real_ups[0], "scale": 2})
            res["source_unchanged"] = Path(t2i["image"]).read_bytes() == src
    finally:
        stop.set()
        api.stop()
    safe_after = {n: _stat(forge_path / n) for n in ("config.json", "params.txt")}
    res["forge_config_unchanged"] = safe_before["config.json"] == safe_after["config.json"]
    res["params_txt_unchanged"] = safe_before["params.txt"] == safe_after["params.txt"]
    res["passed"] = all(s["ok"] for s in res["steps"].values()) and res["forge_config_unchanged"] and res["params_txt_unchanged"]
    path = ensure(data_dir() / "benchmarks") / "workflows_latest.json"
    path.write_text(json.dumps(res, indent=2, default=str))
    res["report"] = str(path)
    return res
