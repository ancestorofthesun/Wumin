"""Stage 2 engine features: Dynamic composition, Face & Hands, workspace catalog, resolve preview, gallery queries,
the engine-on-exit preference. All offline (fake Forge)."""

import http.client
import json
import os
import unittest
import unittest.mock
from pathlib import Path

from tests.base import IsolatedTestCase
from tests.fakes import FakeForge

ROOT = Path(__file__).resolve().parent.parent
ANIMA = json.loads((ROOT / "engine/profiles/builtin/architectures/anima.json").read_text(encoding="utf-8"))


class DynamicCompositionTests(unittest.TestCase):
    def setUp(self):
        from engine.prompting import dynamic
        self.d = dynamic

    def test_classifies_from_the_users_words(self):
        cases = {
            "a martial artist jumping between rooftops": "action",
            "two swordsmen clashing in the rain": "action",
            "a peaceful portrait of an old monk": "calm",
            "portrait of a knight": "calm",
            "a girl reading in a sunny cafe": "calm",
            "warriors resting after the battle": "calm",      # stated stillness wins over "battle"
            "a samurai on a cliff": "neutral",
            "a misty mountain temple at dawn": "scenery",
            "a swordswoman in a sparkling dress": "neutral",  # 'sparkling' is not 'sparring'
        }
        for text, mode in cases.items():
            self.assertEqual(self.d.classify(text), mode, text)

    def test_the_users_words_outrank_the_assistant(self):
        # the assistant's action only helps when the description says nothing about motion or stillness
        self.assertEqual(self.d.classify("a ninja leaping over a wall", action="sitting quietly"), "action")
        self.assertEqual(self.d.classify("a peaceful portrait", action="fighting"), "calm")
        self.assertEqual(self.d.classify("a samurai", action="running across a bridge"), "action")

    def test_peaceful_portrait_is_never_turned_into_action(self):
        r = self.d.apply("a peaceful portrait of an old monk")
        self.assertEqual((r.mode, r.tags, r.sentence), ("calm", [], ""))

    def test_rooftop_jump_gets_movement_and_midair(self):
        r = self.d.apply("a martial artist jumping between rooftops at night")
        self.assertIn("dynamic pose", r.tags)
        self.assertIn("motion blur", r.tags)
        self.assertIn("midair", r.tags)
        self.assertTrue(r.sentence)

    def test_respects_exclusions_and_locked_composition(self):
        r = self.d.apply("a ninja leaping", exclude=["motion blur"], locks=["composition"])
        self.assertNotIn("motion blur", r.tags)
        self.assertNotIn("dynamic angle", r.tags)
        self.assertIn("dynamic pose", r.tags)

    def test_compiler_is_deterministic_and_off_by_default(self):
        from engine.prompting.compiler import compile_prompt
        kw = dict(architecture=ANIMA, settings={}, loras=[], description="a fox running through snow", intent=None)
        off = compile_prompt(**kw)
        self.assertNotIn("dynamic pose", off.positive)
        self.assertIsNone(off.dynamic)
        on1, on2 = compile_prompt(**kw, dynamic=True), compile_prompt(**kw, dynamic=True)
        self.assertEqual(on1.positive, on2.positive)
        self.assertIn("dynamic pose", on1.positive)
        self.assertEqual(on1.dynamic, "action")
        self.assertTrue(on1.positive.splitlines()[1].startswith("a fox running through snow."))

    def test_uses_intent_excludes(self):
        from engine.prompting.compiler import compile_prompt
        from engine.prompting.intent import Intent
        it = Intent(subject="a ninja", action="leaping across rooftops", tags=["1boy"], exclude=["motion lines"])
        c = compile_prompt(architecture=ANIMA, settings={}, loras=[], description="a ninja leaping across rooftops",
                           intent=it, dynamic=True)
        self.assertIn("dynamic pose", c.positive.splitlines()[0])
        self.assertNotIn("motion lines", c.positive.splitlines()[0])


class ValidationTests(unittest.TestCase):
    def test_refine_dynamic_and_history_query(self):
        from engine.api import validate as v
        from engine.errors import ValidationError
        r = v.generate_request({"description": "x", "dynamic": True, "refine": {"faces": True}})
        self.assertEqual((r["dynamic"], r["refine"]), (True, {"faces": True, "hands": False}))
        self.assertIsNone(v.generate_request({"description": "x", "refine": {"faces": False, "hands": False}})["refine"])
        for bad in ({"refine": {"feet": True}}, {"refine": {"faces": "yes"}}, {"dynamic": "on"}):
            with self.assertRaises(ValidationError):
                v.generate_request({"description": "x", **bad})
        self.assertEqual(v.history_query({"limit": "9999", "offset": "-3"})["limit"], 500)
        self.assertEqual(v.history_query({"offset": "-3"})["offset"], 0)
        with self.assertRaises(ValidationError):
            v.history_query({"status": "deleted"})

    def test_adetailer_units_in_payload(self):
        from engine.forge.payload import build_txt2img
        s = {"sampler": "ER SDE", "scheduler": "Beta", "steps": 10, "cfg_scale": 4, "width": 64, "height": 64,
             "adetailer": [{"ad_model": "face_yolov8s.pt"}, {"ad_model": "hand_yolov8s.pt"}]}
        p = build_txt2img(settings=s, positive="a", negative="b", checkpoint_title="c", module_paths=[])
        args = p["alwayson_scripts"]["adetailer"]["args"]
        self.assertEqual(args[:2], [True, False])
        self.assertEqual([u["ad_model"] for u in args[2:]], ["face_yolov8s.pt", "hand_yolov8s.pt"])


class Stage2ApiTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.forge = FakeForge(gen_seconds=0.3)
        (self.forge_dir / "models" / "Lora").mkdir(parents=True)
        (self.forge_dir / "models" / "Lora" / "wide_shot-anima.safetensors").write_bytes(b"x" * 10)
        (self.forge_dir / "models" / "Lora" / "my_own_lora.safetensors").write_bytes(b"y" * 5)
        (self.forge_dir / "models" / "Stable-diffusion").mkdir(parents=True)
        (self.forge_dir / "models" / "Stable-diffusion" / "anima-base-v1.0.safetensors").write_bytes(b"z")
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": self.forge.port})
        from engine.api.server import EngineAPI
        from engine.api.service import EngineService
        self.api = EngineAPI(EngineService()).start()

    def tearDown(self):
        self.api.stop()
        self.forge.close()
        super().tearDown()

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=20)
        h = {"Host": f"127.0.0.1:{self.api.port}", "Authorization": f"Bearer {self.api.token}"}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, "/api/v1" + path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw) if raw else None

    def _add_adetailer(self, faces=True, hands=True):
        (self.forge_dir / "extensions" / "ADetailer-Neo").mkdir(parents=True, exist_ok=True)
        d = self.forge_dir / "models" / "adetailer"
        d.mkdir(parents=True, exist_ok=True)
        if faces:
            (d / "face_yolov8n.pt").write_bytes(b"f")
        if hands:
            (d / "hand_yolov8s.pt").write_bytes(b"h")

    def test_catalog_without_starting_forge(self):
        st, cat = self.call("GET", "/catalog")
        self.assertEqual(st, 200)
        self.assertIn("anima", cat["architectures"])
        self.assertTrue(cat["architectures"]["anima"]["has_shift"])
        self.assertEqual(cat["checkpoints"][0]["installed"], True)
        by_id = {lo["id"]: lo for lo in cat["loras"]}
        self.assertTrue(by_id["wide_shot-anima"]["installed"])
        self.assertFalse(by_id["VelkaTest"]["installed"])             # profiled but file not on disk
        self.assertEqual(by_id["my_own_lora"]["profiled"], False)       # file without a profile still listed
        self.assertIsNone(by_id["my_own_lora"]["architecture"])
        self.assertIn("anima-default", [p["id"] for p in cat["presets"]])
        # the fake Forge answers on its port, so the lists come live (and are cached for the next start)
        self.assertEqual((cat["forge_options"]["source"], cat["forge_options"]["samplers"]), ("live", ["ER SDE", "Euler a"]))
        self.assertFalse(cat["refine"]["available"])
        self.assertFalse(self.forge.posts("/sdapi/v1/txt2img"))

    def test_refine_capability_reads_disk(self):
        self._add_adetailer(faces=True, hands=False)
        cap = self.call("GET", "/catalog")[1]["refine"]
        self.assertEqual((cap["available"], cap["faces"], cap["hands"]), (True, "face_yolov8n.pt", None))

    def test_face_and_hands_reach_forge_and_history(self):
        self._add_adetailer()
        st, r = self.call("POST", "/jobs", {"description": "a knight leaping over a wall", "preset": "anima-quicktest",
                                            "assist": "off", "dynamic": True, "refine": {"faces": True, "hands": True}})
        job = self.api.queue.wait(r["job"]["id"], 20)
        self.assertEqual(job.state, "completed", job.error)
        body = self.forge.posts("/sdapi/v1/txt2img")[-1][2]
        args = body["alwayson_scripts"]["adetailer"]["args"]
        self.assertEqual([u["ad_model"] for u in args[2:]], ["face_yolov8n.pt", "hand_yolov8s.pt"])
        self.assertIn("dynamic pose", body["prompt"])
        rec = self.call("GET", f"/history/{job.history_id}")[1]
        self.assertEqual(rec["settings"]["dynamic_mode"], "action")
        self.assertEqual(rec["settings"]["refine"], {"faces": True, "hands": True})
        # the forge options seen during the job are remembered for the next start, even with Forge gone
        self.forge.close()
        self.api.svc._status_cache = None
        with unittest.mock.patch.object(type(self.api.svc), "status", return_value={"forge": {"instance": None}}):
            opts = self.call("GET", "/catalog")[1]["forge_options"]
        self.assertEqual((opts["source"], opts["samplers"]), ("cached", ["ER SDE", "Euler a"]))
        self.forge = FakeForge(gen_seconds=0.3)   # tearDown closes it

    def test_refine_refused_when_unavailable_and_nothing_generated(self):
        st, r = self.call("POST", "/jobs", {"description": "a knight", "preset": "anima-quicktest", "assist": "off",
                                            "refine": {"hands": True}})
        job = self.api.queue.wait(r["job"]["id"], 20)
        self.assertEqual(job.state, "failed")
        self.assertIn("Face & Hands", job.error["message"])
        self.assertFalse(self.forge.posts("/sdapi/v1/txt2img"))

    def test_no_lora_is_enabled_unless_requested(self):
        st, r = self.call("POST", "/jobs", {"description": "a cat", "preset": "anima-quicktest", "assist": "off"})
        job = self.api.queue.wait(r["job"]["id"], 20)
        self.assertEqual(job.state, "completed", job.error)
        self.assertNotIn("<lora:", self.forge.posts("/sdapi/v1/txt2img")[-1][2]["prompt"])

    def test_resolve_preview_and_gallery_queries(self):
        st, res = self.call("POST", "/resolve", {"preset": "anima-default", "overrides": {"steps": 12}})
        self.assertEqual(st, 200)
        self.assertEqual((res["settings"]["steps"], res["provenance"]["steps"]), (12, "override"))
        self.assertEqual(res["settings"]["sampler"], "ER SDE")
        self.assertEqual(self.call("POST", "/resolve", {"preset": "../x"})[0], 400)
        ids = []
        for d in ("a red fox", "a blue whale", "a red panda"):
            r = self.call("POST", "/jobs", {"description": d, "preset": "anima-quicktest", "assist": "off"})[1]
            ids.append(self.api.queue.wait(r["job"]["id"], 20).history_id)
        st, page = self.call("GET", "/history?paged=1&status=done&limit=2")
        self.assertEqual((page["total"], len(page["items"])), (3, 2))
        self.assertEqual(page["items"][0]["id"], ids[-1])                # newest first
        self.assertIn("sampler", page["items"][0])
        st, page2 = self.call("GET", "/history?paged=1&status=done&limit=2&offset=2")
        self.assertEqual([i["id"] for i in page2["items"]], [ids[0]])
        st, found = self.call("GET", "/history?paged=1&q=red")
        self.assertEqual(sorted(i["id"] for i in found["items"]), sorted([ids[0], ids[2]]))
        st, found = self.call("GET", "/history?paged=1&q=100%25")       # LIKE wildcards are literal
        self.assertEqual(found["total"], 0)
        self.assertIsInstance(self.call("GET", "/history")[1], list)     # Stage 1 shape still works
        with unittest.mock.patch("subprocess.Popen") as popen:   # never open a real Explorer window in tests
            st, rev = self.call("POST", f"/history/{ids[0]}/reveal")
        self.assertEqual(st, 200)
        if os.name == "nt":
            self.assertEqual(popen.call_args[0][0][:2], ["explorer.exe", "/select,"])
        self.assertEqual(self.call("POST", "/history/20990101_000000_abcdef/reveal")[0], 404)

    def test_engine_exit_preference(self):
        from engine.config import store
        s = self.call("GET", "/settings/app")[1]
        self.assertFalse(s["ui"]["exit_choice_made"])
        st, s = self.call("PUT", "/settings/app", {"forge": {"stop_owned_on_exit": True}, "ui": {"exit_choice_made": True}})
        self.assertEqual((st, s["forge"]["stop_owned_on_exit"], s["ui"]["exit_choice_made"]), (200, True, True))
        self.assertTrue(store.load_app_settings()["forge"]["stop_owned_on_exit"])
        self.assertEqual(self.call("PUT", "/settings/app", {"forge": {"stop_owned_on_exit": "yes"}})[0], 400)


if __name__ == "__main__":
    unittest.main()
