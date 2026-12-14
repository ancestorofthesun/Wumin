"""Integration tests against fake Forge / LM Studio / Hugging Face servers."""

import hashlib
import json
import threading
import time
from pathlib import Path
from unittest import mock

from engine.errors import DownloadError, InsufficientDiskSpace, StructuredOutputError, ValidationError
from engine.forge.client import ForgeClient
from engine.forge.process import ForgeManager, find_running
from engine.hardware.arbiter import GpuArbiter
from engine.lmstudio.client import LMStudioClient
from engine.lmstudio.hf_download import HFDownloader
from tests.base import IsolatedTestCase
from tests.fakes import FakeForge, FakeHF, FakeLMStudio


class ForgeTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.forge = FakeForge()

    def tearDown(self):
        self.forge.close()
        super().tearDown()

    def test_attach_to_running_instance(self):
        inst, procs = find_running(str(self.forge_dir), [self.forge.port])
        self.assertIsNotNone(inst)
        self.assertEqual(inst.port, self.forge.port)
        self.assertFalse(inst.owned)
        self.assertFalse(inst.rewrites_params_txt)

    def test_ensure_running_attaches_instead_of_launching(self):
        mgr = ForgeManager(str(self.forge_dir), preferred_port=self.forge.port)
        with mock.patch.object(ForgeManager, "launch", side_effect=AssertionError("must not launch")):
            inst = mgr.ensure_running()
        self.assertEqual(inst.url, self.forge.url)

    def test_stop_refuses_user_instance(self):
        mgr = ForgeManager(str(self.forge_dir), preferred_port=self.forge.port)
        res = mgr.stop()
        self.assertFalse(res["stopped"])
        self.assertFalse(self.forge.posts("/sdapi/v1/server-stop"))

    def test_enumeration(self):
        c = ForgeClient(self.forge.url)
        self.assertTrue(c.is_forge_neo())
        self.assertEqual(c.samplers(), ["ER SDE", "Euler a"])
        self.assertEqual(c.schedulers(), ["Beta", "Normal"])
        self.assertNotIn("metadata", c.loras()[0])
        self.assertEqual(c.alwayson_scripts(), ["adetailer", "soft inpainting"])

    def test_txt2img_progress_and_interrupt(self):
        c = ForgeClient(self.forge.url)
        events = []
        r = c.txt2img({"prompt": "x", "steps": 8, "width": 64, "height": 64}, poll_interval=0.15, on_progress=events.append)
        self.assertEqual(len(r.images), 1)
        self.assertTrue(any(e["step"] for e in events))
        self.forge.gen_seconds = 5
        cancel = threading.Event()
        threading.Timer(0.5, cancel.set).start()
        t0 = time.monotonic()
        c.txt2img({"prompt": "x", "steps": 50, "width": 64, "height": 64}, poll_interval=0.2, cancel_event=cancel)
        self.assertTrue(self.forge.interrupted)
        self.assertLess(time.monotonic() - t0, 4)

    def test_attach_when_cmd_flags_is_broken(self):
        broken = FakeForge(cmd_flags_broken=True)
        try:
            inst, _ = find_running(str(self.forge_dir), [broken.port])
            self.assertIsNotNone(inst)
            # flags unknown and no process command line -> assume Forge rewrites params.txt (conservative)
            self.assertTrue(inst.rewrites_params_txt)
            self.assertTrue(ForgeClient(broken.url).health()["ok"])
        finally:
            broken.close()

    def test_engine_signature(self):
        from engine.forge.process import is_engine_signature
        self.assertTrue(is_engine_signature('"x\\python.exe" launch.py --nowebui --api-server-stop --no-prompt-history --port 7861'))
        self.assertFalse(is_engine_signature('"x\\python.exe" launch.py'))

    def test_unreachable_is_clear_error(self):
        h = ForgeClient("http://127.0.0.1:1").health()
        self.assertFalse(h["ok"])
        self.assertIn("error", h)


class LMStudioTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.lms = FakeLMStudio()
        self.c = LMStudioClient(self.lms.url)

    def tearDown(self):
        self.lms.close()
        super().tearDown()

    def test_choose_load_unload(self):
        m = self.c.choose_model(None)
        self.assertEqual(m["key"], "qwen3.5-4b")
        self.c.load(m["key"])
        self.assertEqual([x["key"] for x in self.c.loaded_llms()], ["qwen3.5-4b"])
        self.assertEqual(self.c.unload_all(), ["qwen3.5-4b"])
        self.assertEqual(self.c.loaded_llms(), [])

    def test_reasoning_disabled_and_schema_sent(self):
        m = self.c.choose_model(None)
        data, meta = self.c.chat_json(m, "sys", "user", {"type": "object"})
        body = self.lms.posts("/v1/chat/completions")[-1][2]
        self.assertEqual(body["reasoning_effort"], "none")
        self.assertEqual(body["response_format"]["type"], "json_schema")
        self.assertTrue(meta["reasoning_disabled"])
        self.assertEqual(data["composition"], "full body")

    def test_empty_content_is_structured_error(self):
        self.lms.empty_content = True
        with self.assertRaises(StructuredOutputError) as cm:
            self.c.chat_json(self.c.choose_model(None), "s", "u", {"type": "object"})
        self.assertIn("reasoning", cm.exception.hint)

    def test_missing_model(self):
        from engine.errors import ModelNotAvailable
        with self.assertRaises(ModelNotAvailable):
            self.c.get_model("nope")


class ArbiterTests(IsolatedTestCase):
    def test_sequential(self):
        lms = FakeLMStudio()
        forge = FakeForge()
        try:
            lm = LMStudioClient(lms.url)
            fc = ForgeClient(forge.url)
            snaps = iter([{"memory_used_mib": 5000, "memory_free_mib": 2900}] + [{"memory_used_mib": 1000, "memory_free_mib": 7000}] * 10)
            arb = GpuArbiter("sequential", lm_client=lm, forge_client_fn=lambda: fc, snapshot_fn=lambda: next(snaps))
            model = lm.choose_model(None)
            arb.prepare_for_llm(model)                     # 2.9 GB free < ~4.6 GB needed -> unload Forge checkpoint
            self.assertTrue(forge.posts("/sdapi/v1/unload-checkpoint"))
            lm.load(model["key"])
            res = arb.prepare_for_generation()             # LLM must be unloaded before generation
            self.assertEqual(res["llm_unloaded"], ["qwen3.5-4b"])
            self.assertFalse(res["llm_still_loaded"])
            steps = [e["step"] for e in arb.log.events]
            self.assertIn("forge_unload_checkpoint", steps)
            self.assertIn("llm_unload", steps)
        finally:
            lms.close()
            forge.close()


class HFDownloadTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.blob = bytes(range(256)) * 4096          # 1 MiB
        self.proj = b"P" * 300_000
        self.models = self.tmp / "lms_models"

    def _dl(self, **kw):
        hf = FakeHF({"Model-Q4_K_M.gguf": self.blob, "Model-Q8_0.gguf": self.blob[:1000], "mmproj-Model-f16.gguf": self.proj}, **kw)
        self.addCleanup(hf.close)
        return hf, HFDownloader(self.models, base_url=hf.url)

    def test_plan_reports_sizes_and_layout(self):
        _, d = self._dl()
        p = d.plan("pub/Model-GGUF")
        self.assertEqual([f.path for f in p.files], ["Model-Q4_K_M.gguf", "mmproj-Model-f16.gguf"])
        self.assertEqual(p.total_bytes, len(self.blob) + len(self.proj))
        self.assertTrue(p.dest_dir.replace("\\", "/").endswith("lms_models/pub/Model-GGUF"))
        self.assertFalse(Path(p.dest_dir).exists())        # plan is read-only

    def test_requires_confirmation(self):
        _, d = self._dl()
        with self.assertRaises(DownloadError):
            d.download(d.plan("pub/Model-GGUF"), confirm=False)

    def test_download_verify_and_no_duplicate(self):
        _, d = self._dl()
        res = d.download(d.plan("pub/Model-GGUF"), confirm=True)
        self.assertTrue(res["ok"])
        f = self.models / "pub" / "Model-GGUF" / "Model-Q4_K_M.gguf"
        self.assertEqual(hashlib.sha256(f.read_bytes()).hexdigest(), hashlib.sha256(self.blob).hexdigest())
        p2 = d.plan("pub/Model-GGUF")
        self.assertTrue(all(x.state == "installed" for x in p2.files))
        self.assertEqual(p2.remaining_bytes, 0)
        res2 = d.download(p2, confirm=True)
        self.assertEqual({r["status"] for r in res2["files"]}, {"already_installed"})

    def test_resume_after_interruption(self):
        hf, d = self._dl(cut_after=300_000)
        with self.assertRaises(DownloadError):
            d.download(d.plan("pub/Model-GGUF", include_projector=False), confirm=True)
        part = self.models / "pub" / "Model-GGUF" / "Model-Q4_K_M.gguf.part"
        self.assertTrue(part.exists())
        p = d.plan("pub/Model-GGUF", include_projector=False)
        self.assertEqual(p.files[0].state, "partial")
        res = d.download(p, confirm=True)
        self.assertTrue(res["ok"])
        self.assertTrue(hf.range_requests and hf.range_requests[0].startswith("bytes="))

    def test_corrupt_download_not_installed(self):
        _, d = self._dl(bad_hash_for="Model-Q4_K_M.gguf")
        with self.assertRaises(DownloadError):
            d.download(d.plan("pub/Model-GGUF", include_projector=False), confirm=True)
        self.assertFalse((self.models / "pub" / "Model-GGUF" / "Model-Q4_K_M.gguf").exists())
        self.assertTrue((self.models / "pub" / "Model-GGUF" / "Model-Q4_K_M.gguf.corrupt").exists())

    def test_existing_different_file_never_overwritten(self):
        _, d = self._dl()
        dest = self.models / "pub" / "Model-GGUF"
        dest.mkdir(parents=True)
        (dest / "Model-Q4_K_M.gguf").write_bytes(b"user file")
        res = d.download(d.plan("pub/Model-GGUF", include_projector=False), confirm=True)
        self.assertEqual(res["files"][0]["status"], "skipped_conflict")
        self.assertEqual((dest / "Model-Q4_K_M.gguf").read_bytes(), b"user file")

    def test_disk_space_check(self):
        _, d = self._dl()
        p = d.plan("pub/Model-GGUF")
        p.free_bytes = 10
        with self.assertRaises(InsufficientDiskSpace):
            d.download(p, confirm=True)


class PipelineTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.forge = FakeForge(gen_seconds=2.5)
        self.lms = FakeLMStudio()
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": self.forge.port},
                                lmstudio={"url": self.lms.url})

    def tearDown(self):
        self.forge.close()
        self.lms.close()
        super().tearDown()

    def _run(self, **kw):
        from engine.api.service import EngineService
        from engine.jobs.generate import GenerateRequest, run_generate
        events = []
        svc = EngineService()
        rec = run_generate(svc, GenerateRequest(**kw), on_event=lambda k, d: events.append((k, d)))
        return svc, rec, events

    def test_full_generation_with_assist(self):
        cfg_before = (self.forge_dir / "config.json").read_bytes()
        svc, rec, events = self._run(description="A young martial artist standing beneath a moonlit forest canopy",
                                     preset="anima-quicktest", overrides={"loras": [{"id": "FixStyleA_anima_lora", "weight": 0.8}]},
                                     assist="on")
        img = Path(rec["image"]["path"])
        self.assertTrue(img.exists() and img.with_suffix(".json").exists())
        self.assertTrue(str(img).startswith(str(self.tmp / "data" / "outputs")))
        side = json.loads(img.with_suffix(".json").read_text())
        self.assertEqual(side["settings"]["steps"], 12)
        self.assertEqual(side["provenance"]["steps"], "preset")
        # the assistant suggested wide_shot, but nothing in the description asks for a wide shot: Wumin drops it
        # (recorded, never shown), and the LoRA selection is unchanged either way
        self.assertEqual(side["loras"], [{"id": "FixStyleA_anima_lora", "weight": 0.8}])
        self.assertNotIn("wide_shot-anima", [r.get("lora_id") for r in side["recommendations"]])
        self.assertEqual(side["llm"]["recommendations_rejected"][0]["lora_id"], "wide_shot-anima")
        self.assertIn("f1xst4", side["positive"])
        # safety
        self.assertFalse(self.forge.posts("/sdapi/v1/options"))
        self.assertEqual((self.forge_dir / "config.json").read_bytes(), cfg_before)
        self.assertEqual((self.forge_dir / "params.txt").read_text(), "user's last prompt\n")
        self.assertTrue(side["safety"]["png_verified"])
        self.assertFalse(side["safety"]["llm_loaded_during_generation"])
        # LLM unloaded strictly before txt2img was submitted
        unload_t = self.lms.posts("/api/v1/models/unload")[-1][3]
        gen_t = self.forge.posts("/sdapi/v1/txt2img")[-1][3]
        self.assertLess(unload_t, gen_t)
        payload = self.forge.posts("/sdapi/v1/txt2img")[-1][2]
        self.assertEqual(payload["override_settings"]["forge_additional_modules"],
                         [r"C:\m\qwen_image_vae.safetensors", r"C:\m\qwen_3_06b_base.safetensors"])
        h = svc.history.get(rec["id"])
        self.assertEqual(h["status"], "done")
        self.assertEqual(h["seed"], 1234)
        kinds = [k for k, _ in events]
        for k in ("forge", "settings", "intent", "prompt", "progress", "done"):
            self.assertIn(k, kinds)

    def test_lora_listing_falls_back_to_filesystem(self):
        self.forge.loras_route = False            # Forge --nowebui without --api has no /loras route
        lora_dir = self.forge_dir / "models" / "Lora"
        lora_dir.mkdir(parents=True)
        (lora_dir / "FixStyleA_anima_lora.safetensors").write_bytes(b"x")
        _, rec, _ = self._run(description="a fox", preset="pixel-sprite", assist="off", overrides={"steps": 4, "width": 256, "height": 256})
        self.assertEqual(rec["loras"], [{"id": "FixStyleA_anima_lora", "weight": 0.8}])

    def test_assist_auto_falls_back_when_llm_fails(self):
        self.lms.empty_content = True
        _, rec, events = self._run(description="a cat", preset="anima-quicktest", assist="auto")
        self.assertIsNone(rec["intent"])
        self.assertIn("skipped", rec["llm"])
        self.assertEqual(rec["positive"].splitlines()[-1], "a cat")

    def test_invalid_lora_fails_cleanly_and_is_recorded(self):
        from engine.api.service import EngineService
        from engine.jobs.generate import GenerateRequest, run_generate
        svc = EngineService()
        with self.assertRaises(ValidationError):
            run_generate(svc, GenerateRequest(description="x", preset="anima-quicktest", assist="off",
                                              overrides={"loras": [{"id": "not-installed", "weight": 1}]}))
        last = svc.history.list(1)[0]
        self.assertEqual(last["status"], "failed")
        self.assertFalse(self.forge.posts("/sdapi/v1/txt2img"))

    def test_outputs_never_overwritten(self):
        from engine.storage.history import History
        h = History()
        jid = h.create("x", None)
        h.save_image(jid, b"1")
        with self.assertRaises(FileExistsError):
            h.save_image(jid, b"2")


class BenchmarkHarnessTest(IsolatedTestCase):
    def test_bench_runs_all_cases_and_summarises(self):
        from engine.api.service import EngineService
        from engine.lmstudio import benchmark
        forge, lms = FakeForge(), FakeLMStudio()
        try:
            self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": forge.port},
                                    lmstudio={"url": lms.url})
            res = benchmark.run(EngineService(), ["qwen3.5-4b"], repeats=1, log=lambda *_: None)
            m = res["models"]["qwen3.5-4b"]
            self.assertEqual(len(m["cases"]), 10)
            self.assertEqual(m["summary"]["json_valid_rate"], 1.0)
            for k in ("composition_accuracy", "details_recall", "consistency_exact", "mean_seconds"):
                self.assertIn(k, m["summary"])
            self.assertTrue(Path(res["report"]).exists())
        finally:
            forge.close()
            lms.close()


class CalibrationTest(IsolatedTestCase):
    def test_sweep_is_organised_and_does_not_touch_profiles(self):
        from engine import calibration
        from engine.api.service import EngineService
        forge = FakeForge(gen_seconds=0.2)
        try:
            self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": forge.port})
            svc = EngineService()
            before = json.dumps(svc.registry.lora("FixStyleA_anima_lora"), sort_keys=True)
            m = calibration.run_sweep(svc, "FixStyleA_anima_lora", weights=[0.5, 1.0], log=lambda *_: None)
            files = sorted(p.name for p in Path(m["dir"]).iterdir())
            self.assertEqual(files, ["manifest.json", "w_baseline.png", "w_p0.50.png", "w_p1.00.png"])
            seeds = {forge.posts("/sdapi/v1/txt2img")[i][2]["seed"] for i in range(3)}
            self.assertEqual(seeds, {calibration.SEED})
            self.assertNotIn("<lora:", forge.posts("/sdapi/v1/txt2img")[0][2]["prompt"])
            self.assertIn("<lora:FixStyleA_anima_lora:0.5>", forge.posts("/sdapi/v1/txt2img")[1][2]["prompt"])
            self.assertEqual(json.dumps(EngineService().registry.lora("FixStyleA_anima_lora"), sort_keys=True), before)
            self.assertEqual(m["status"], "tested_unjudged")
            j = calibration.record_judgement("FixStyleA_anima_lora", m["run_id"], usable=[0.5, 1.0], recommended=0.5,
                                             notes="test", judged_by="test")
            self.assertIn("not a proven optimum", j["evidence"])
        finally:
            forge.close()
