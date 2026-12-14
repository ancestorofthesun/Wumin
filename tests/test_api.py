"""Job queue (stub runners) and local HTTP/WebSocket API (fake Forge + fake LM Studio). All mocked, no GPU."""

import base64
from pathlib import Path
import http.client
import json
import os
import socket
import struct
import threading
import time
import unittest

from engine.errors import EngineError
from engine.jobs.queue import JobQueue
from tests.base import IsolatedTestCase
from tests.fakes import FakeForge, FakeLMStudio


def _wait_state(q, jid, states, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if q.get(jid).state in states:
            return q.get(jid)
        time.sleep(0.02)
    raise AssertionError(f"{jid} stuck in {q.get(jid).state}")


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.running = 0
        self.max_running = 0
        self.order = []
        self.lock = threading.Lock()

        def work(svc, req, on_event, cancel):
            with self.lock:
                self.running += 1
                self.max_running = max(self.max_running, self.running)
                self.order.append(req["n"])
            try:
                for i in range(int(req.get("steps", 3))):
                    if cancel.is_set():
                        raise EngineError("interrupted")
                    on_event("progress", {"step": i + 1})
                    time.sleep(req.get("dt", 0.02))
                if req.get("boom"):
                    raise RuntimeError("runner crashed")
                if req.get("fail"):
                    raise EngineError("forge said no")
                return {"n": req["n"]}
            finally:
                with self.lock:
                    self.running -= 1

        self.q = JobQueue(None, {"generate": work}, recover_history=False)

    def tearDown(self):
        self.q.shutdown(wait_s=5)

    def test_one_at_a_time_in_order(self):
        jobs = [self.q.submit("generate", {"n": i}) for i in range(5)]
        for j in jobs:
            self.q.wait(j.id, 10)
        self.assertEqual(self.order, [0, 1, 2, 3, 4])
        self.assertEqual(self.max_running, 1)
        self.assertTrue(all(j.state == "completed" for j in jobs))
        self.assertEqual(jobs[2].progress, {"step": 3})

    def test_cancel_queued_and_running(self):
        a = self.q.submit("generate", {"n": 1, "steps": 200, "dt": 0.01})
        b = self.q.submit("generate", {"n": 2})
        _wait_state(self.q, a.id, ("running",))
        self.assertEqual(self.q.position(b.id), 1)
        self.q.cancel(b.id)
        self.assertEqual(b.state, "cancelled")
        self.q.cancel(a.id)
        self.q.wait(a.id, 5)
        self.assertEqual(a.state, "cancelled")
        self.assertNotIn(2, self.order)

    def test_failures_do_not_stop_the_worker(self):
        f = self.q.submit("generate", {"n": 1, "fail": True})
        c = self.q.submit("generate", {"n": 2, "boom": True})
        ok = self.q.submit("generate", {"n": 3})
        self.q.wait(ok.id, 10)
        self.assertEqual((f.state, c.state, ok.state), ("failed", "failed", "completed"))
        self.assertEqual(f.error["message"], "forge said no")
        self.assertEqual(c.error["code"], "unexpected")

    def test_timeout_interrupts_and_fails(self):
        j = self.q.submit("generate", {"n": 1, "steps": 1000, "dt": 0.01}, timeout_s=0.5)
        self.q.wait(j.id, 10)
        self.assertEqual(j.state, "failed")
        self.assertEqual(j.error["code"], "timeout")

    def test_events_reach_listeners(self):
        seen = []
        self.q.subscribe(seen.append)
        j = self.q.submit("generate", {"n": 1})
        self.q.wait(j.id, 5)
        kinds = [(e["type"], e["data"].get("state")) for e in seen if e["job_id"] == j.id]
        self.assertIn(("state", "queued"), kinds)
        self.assertIn(("state", "running"), kinds)
        self.assertIn(("state", "completed"), kinds)
        self.assertTrue(any(k == "progress" for k, _ in kinds))


class HistoryRecoveryTest(IsolatedTestCase):
    def test_half_finished_rows_marked_interrupted(self):
        from engine.storage.history import History
        h = History()
        a = h.create("x", None)
        h.update(a, status="generating")
        b = h.create("y", None)
        h.update(b, status="done")
        self.assertEqual(h.mark_interrupted(), [a])
        self.assertEqual(h.get(a)["status"], "interrupted")
        self.assertEqual(h.get(b)["status"], "done")


class ApiTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.forge = FakeForge(gen_seconds=1.5)
        self.lms = FakeLMStudio()
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": self.forge.port},
                                lmstudio={"url": self.lms.url})
        from engine.api.server import EngineAPI
        from engine.api.service import EngineService
        self.api = EngineAPI(EngineService()).start()

    def tearDown(self):
        self.api.stop()
        self.forge.close()
        self.lms.close()
        super().tearDown()

    def call(self, method, path, body=None, *, token=True, host=None, origin=None):
        c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=15)
        h = {"Host": host or f"127.0.0.1:{self.api.port}"}
        if token:
            h["Authorization"] = f"Bearer {self.api.token}"
        if origin:
            h["Origin"] = origin
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        c.request(method, "/api/v1" + path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        if r.getheader("Content-Type") == "application/json":
            return r.status, json.loads(raw)
        return r.status, raw

    def test_runtime_file_and_loopback_only(self):
        from engine.api.server import runtime_file
        info = json.loads(runtime_file().read_text())
        self.assertEqual(info["port"], self.api.port)
        self.assertEqual(info["token"], self.api.token)
        self.assertEqual(self.api.httpd.server_address[0], "127.0.0.1")

    def test_guards(self):
        self.assertEqual(self.call("GET", "/health", token=False)[0], 401)
        self.assertEqual(self.call("GET", "/health", host="evil.example:80")[0], 421)
        self.assertEqual(self.call("GET", "/health", origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/health", origin="tauri://localhost")[0], 200)
        self.assertEqual(self.call("GET", "/nope")[0], 404)
        self.assertEqual(self.call("DELETE", "/health")[0], 405)

    def test_messages_follow_the_chosen_language(self):
        self.assertEqual(self.call("PUT", "/settings/app", {"ui": {"language": "sv"}})[0], 200)
        s, b = self.call("GET", "/nope")
        self.assertEqual((s, b["error"]["message"]), (404, "Den slutpunkten finns inte."))
        self.assertEqual(b["error"]["code"], "not_found")                     # codes stay English
        s, b = self.call("GET", "/settings/app")
        self.assertEqual(b["ui"]["language"], "sv")                           # stored as given, not translated
        self.assertEqual(self.call("PUT", "/settings/app", {"ui": {"language": "xx"}})[0], 400)
        self.assertEqual(self.call("PUT", "/settings/app", {"ui": {"language": "en"}})[0], 200)
        self.assertEqual(self.call("GET", "/nope")[1]["error"]["message"], "No such endpoint.")

    def test_validation_rejects_paths_and_unknown_keys(self):
        s, b = self.call("POST", "/jobs", {"description": "x", "preset": "../../Windows/system32"})
        self.assertEqual(s, 400)
        s, b = self.call("POST", "/jobs", {"description": "x", "overrides": {"rm_rf": True}})
        self.assertEqual(s, 400)
        s, b = self.call("POST", "/jobs", {"description": "x", "overrides": {"steps": 9999}})
        self.assertEqual((s, b["error"]["details"]["field"]), (400, "overrides.steps"))
        s, b = self.call("POST", "/jobs", {"description": ""})
        self.assertEqual(s, 400)
        self.assertEqual(self.call("GET", "/presets/..%5C..%5Cx")[0], 400)

    def test_presets_crud_and_builtin_protection(self):
        s, lst = self.call("GET", "/presets")
        self.assertIn("anima-default", [p["id"] for p in lst])
        self.assertEqual(self.call("POST", "/presets/anima-default/duplicate", {"new_id": "mine"})[0], 200)
        s, p = self.call("GET", "/presets/mine")
        self.assertEqual(s, 200)
        self.assertEqual(self.call("POST", "/presets", {"id": "mine", "data": {"settings": {"steps": 9}}})[0], 400)
        self.assertEqual(self.call("POST", "/presets", {"id": "mine", "overwrite": True,
                                                       "data": {"architecture": "anima", "settings": {"steps": 9}}})[0], 200)
        self.assertEqual(self.call("GET", "/presets/mine")[1]["settings"]["steps"], 9)
        self.assertEqual(self.call("DELETE", "/presets/mine")[0], 200)
        self.assertNotEqual(self.call("DELETE", "/presets/anima-default")[0], 200)
        self.assertEqual(self.call("GET", "/presets/mine")[0], 404)

    def test_compile_preview_is_deterministic_and_does_not_generate(self):
        body = {"description": "a fox in snow", "preset": "pixel-sprite"}
        s1, a = self.call("POST", "/prompt/compile", body)
        s2, b = self.call("POST", "/prompt/compile", body)
        self.assertEqual((s1, s2), (200, 200))
        self.assertEqual(a["compiled"], b["compiled"])
        self.assertIn("f1xst4", a["compiled"]["positive"])
        self.assertIsNotNone(a["payload"])
        self.assertFalse(self.forge.posts("/sdapi/v1/txt2img"))

    def _ws(self, path):
        s = socket.create_connection(("127.0.0.1", self.api.port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        s.sendall((f"GET /api/v1{path} HTTP/1.1\r\nHost: 127.0.0.1:{self.api.port}\r\nUpgrade: websocket\r\n"
                   f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        f = s.makefile("rb")
        status = f.readline()
        while f.readline() not in (b"\r\n", b""):
            pass
        return s, f, status

    @staticmethod
    def _read(f):
        h = f.read(2)
        n = h[1] & 0x7F
        if n == 126:
            n = struct.unpack(">H", f.read(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", f.read(8))[0]
        return h[0] & 0x0F, f.read(n)

    def test_websocket_requires_token(self):
        s, f, status = self._ws("/ws")
        self.assertIn(b"401", status)
        s.close()

    def test_generation_job_end_to_end_with_websocket(self):
        s, f, status = self._ws(f"/ws?token={self.api.token}")
        self.assertIn(b"101", status)
        op, hello = self._read(f)
        self.assertEqual(json.loads(hello)["type"], "hello")
        st, resp = self.call("POST", "/jobs", {"description": "a cat on a roof", "preset": "anima-quicktest", "assist": "off"})
        self.assertEqual(st, 202)
        jid = resp["job"]["id"]
        types = []
        end = time.monotonic() + 20
        while time.monotonic() < end:
            op, payload = self._read(f)
            if op != 1:
                continue
            ev = json.loads(payload)
            types.append((ev["type"], ev["data"].get("state")))
            if ev["type"] == "state" and ev["data"].get("state") in ("completed", "failed", "cancelled"):
                break
        s.close()
        self.assertIn(("state", "completed"), types)
        self.assertTrue(any(t == "progress" for t, _ in types))
        st, job = self.call("GET", f"/jobs/{jid}")
        self.assertEqual(job["state"], "completed")
        hid = job["history_id"]
        st, png = self.call("GET", f"/history/{hid}/image")
        self.assertEqual(st, 200)
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertEqual(self.call("GET", f"/history/{hid}")[1]["status"], "done")

    def test_cancel_running_job_interrupts_forge(self):
        self.forge.gen_seconds = 6
        st, resp = self.call("POST", "/jobs", {"description": "slow", "preset": "anima-quicktest", "assist": "off"})
        jid = resp["job"]["id"]
        end = time.monotonic() + 15
        while self.call("GET", f"/jobs/{jid}")[1]["stage"] != "generating" and time.monotonic() < end:
            time.sleep(0.1)
        self.assertEqual(self.call("POST", f"/jobs/{jid}/cancel")[0], 200)
        self.api.queue.wait(jid, 15)
        job = self.call("GET", f"/jobs/{jid}")[1]
        self.assertEqual(job["state"], "cancelled")
        self.assertTrue(self.forge.posts("/sdapi/v1/interrupt"))
        self.assertEqual(self.call("GET", f"/history/{job['history_id']}")[1]["status"], "cancelled")

    def test_image_endpoint_refuses_paths_outside_outputs(self):
        h = self.api.svc.history
        jid = h.create("x", None)
        h.update(jid, status="done", image_path=str(self.forge_dir / "config.json"))
        self.assertEqual(self.call("GET", f"/history/{jid}/image")[0], 403)
        self.assertEqual(self.call("GET", "/history/not-an-id/image")[0], 400)

    def test_interpret_runs_through_queue_and_does_not_apply_recommendations(self):
        st, r = self.call("POST", "/prompt/interpret", {"description": "a martial artist in a moonlit forest",
                                                        "preset": "anima-quicktest"})
        self.assertEqual(st, 200)
        self.assertIn("intent", r)
        self.assertTrue(all(not x["applied"] for x in r["recommendations_not_applied"]))
        self.assertEqual(self.api.queue.list(1)[0]["kind"], "interpret")


class ArbiterDiscoveryTest(IsolatedTestCase):
    def test_service_arbiter_finds_running_forge_and_uses_measured_profile(self):
        forge = FakeForge()
        try:
            self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": forge.port})
            from engine.api.service import EngineService
            from engine.config.store import atomic_write_json
            from engine.hardware.arbiter import GpuArbiter
            from engine.lmstudio.profile import profiles_path
            svc = EngineService()
            arb = svc.arbiter()
            arb.snapshot = lambda: {"memory_used_mib": 6400, "memory_free_mib": 1500}
            arb.prepare_for_llm({"key": "m", "size_bytes": 5 * 1024**3})
            self.assertTrue(forge.posts("/sdapi/v1/unload-checkpoint"))
            steps = [e["step"] for e in arb.log.events]
            self.assertIn("forge_unload_checkpoint", steps)
            self.assertIn("vram_short_for_llm", steps)       # fake VRAM never frees up
            self.assertEqual(GpuArbiter.llm_need_mib({"key": "m", "size_bytes": 5 * 1024**3}), 5 * 1024 + int(5 * 1024 * 0.1) + 700)
            atomic_write_json(profiles_path(), {"models": {"m": {"vram_cost_mib": 5000}}})
            self.assertEqual(GpuArbiter.llm_need_mib({"key": "m", "size_bytes": 5 * 1024**3}), 5250)
        finally:
            forge.close()


class WorkflowApiTests(ApiTests):
    """img2img, inpaint, hires fix and upscaling through the API (fake Forge)."""

    def _txt2img(self, **extra):
        st, r = self.call("POST", "/jobs", {"description": "a cat", "preset": "anima-quicktest", "assist": "off",
                                             "overrides": {"width": 512, "height": 384}, **extra})
        self.assertEqual(st, 202, r)
        job = self.api.queue.wait(r["job"]["id"], 20)
        self.assertEqual(job.state, "completed", job.error)
        return job

    def test_hires_fix_payload(self):
        job = self._txt2img(hires={"scale": 1.5, "upscaler": "4x-AnimeSharp", "denoise": 0.3})
        p = self.forge.posts("/sdapi/v1/txt2img")[-1][2]
        self.assertTrue(p["enable_hr"])
        self.assertEqual((p["hr_scale"], p["hr_upscaler"], p["denoising_strength"]), (1.5, "4x-AnimeSharp", 0.3))
        self.assertEqual(p["hr_checkpoint_name"], "Use same checkpoint")
        self.assertFalse(p["save_images"])
        self.assertEqual(self.call("POST", "/jobs", {"description": "x", "hires": {"scale": 9}})[0], 400)
        st, r = self.call("POST", "/jobs", {"description": "x", "preset": "anima-quicktest", "assist": "off",
                                             "hires": {"upscaler": "NotThere"}})
        self.assertEqual(self.api.queue.wait(r["job"]["id"], 10).state, "failed")

    def test_img2img_from_history_and_upload(self):
        import base64
        from tests.fakes import make_png
        src = self._txt2img()
        hid = src.history_id
        st, r = self.call("POST", "/jobs", {"description": "same cat, watercolor", "preset": "anima-quicktest", "assist": "off",
                                             "mode": "img2img", "source_history_id": hid, "denoise": 0.45})
        job = self.api.queue.wait(r["job"]["id"], 20)
        self.assertEqual(job.state, "completed", job.error)
        p = self.forge.posts("/sdapi/v1/img2img")[-1][2]
        self.assertEqual(p["denoising_strength"], 0.45)
        self.assertEqual((p["width"], p["height"]), (512, 384))      # source size, not the preset's
        self.assertTrue(base64.b64decode(p["init_images"][0]).startswith(b"\x89PNG"))
        self.assertNotIn("enable_hr", p)
        side = self.call("GET", f"/history/{job.history_id}")[1]
        self.assertEqual(side["settings"]["mode"], "img2img")
        self.assertEqual(side["settings"]["source_history_id"], hid)
        up = base64.b64encode(make_png(64, 64)).decode()
        st, r = self.call("POST", "/jobs", {"description": "x", "preset": "anima-quicktest", "assist": "off",
                                             "mode": "img2img", "init_image_b64": up})
        self.assertEqual(self.api.queue.wait(r["job"]["id"], 20).state, "completed")

    def test_inpaint_requires_matching_mask(self):
        import base64
        from tests.fakes import make_png
        src = base64.b64encode(make_png(64, 64)).decode()
        good = base64.b64encode(make_png(64, 64)).decode()
        bad = base64.b64encode(make_png(32, 32)).decode()
        st, r = self.call("POST", "/jobs", {"description": "x", "preset": "anima-quicktest", "assist": "off",
                                             "mode": "inpaint", "init_image_b64": src, "mask_b64": good, "denoise": 0.8})
        job = self.api.queue.wait(r["job"]["id"], 20)
        self.assertEqual(job.state, "completed", job.error)
        p = self.forge.posts("/sdapi/v1/img2img")[-1][2]
        self.assertIn("mask", p)
        self.assertEqual(p["inpainting_fill"], 1)
        st, r = self.call("POST", "/jobs", {"description": "x", "preset": "anima-quicktest", "assist": "off",
                                             "mode": "inpaint", "init_image_b64": src, "mask_b64": bad})
        self.assertEqual(self.api.queue.wait(r["job"]["id"], 10).state, "failed")
        self.assertEqual(self.call("POST", "/jobs", {"description": "x", "mode": "inpaint", "init_image_b64": src})[0], 400)
        self.assertEqual(self.call("POST", "/jobs", {"description": "x", "mode": "img2img", "init_image_b64": "!!notb64"})[0], 202)
        self.assertEqual(self.call("POST", "/jobs", {"description": "x", "mode": "img2img"})[0], 400)
        self.assertEqual(self.call("POST", "/jobs", {"description": "x", "mode": "img2img",
                                                     "source_history_id": "C:/Windows/win.ini"})[0], 400)

    def test_upscale_creates_new_entry_and_keeps_source(self):
        src = self._txt2img()
        before = Path(self.call("GET", f"/history/{src.history_id}")[1]["image_path"]).read_bytes()
        st, r = self.call("POST", "/jobs", {"kind": "upscale", "source_history_id": src.history_id,
                                             "upscaler": "4x-AnimeSharp", "scale": 2})
        self.assertEqual(st, 202)
        job = self.api.queue.wait(r["job"]["id"], 20)
        self.assertEqual(job.state, "completed", job.error)
        self.assertNotEqual(job.result["history_id"], src.history_id)
        self.assertEqual(Path(self.call("GET", f"/history/{src.history_id}")[1]["image_path"]).read_bytes(), before)
        self.assertEqual(self.call("GET", f"/history/{job.result['history_id']}/image")[0], 200)
        st, r = self.call("POST", "/jobs", {"kind": "upscale", "source_history_id": src.history_id, "upscaler": "Nope"})
        self.assertEqual(self.api.queue.wait(r["job"]["id"], 10).state, "failed")
