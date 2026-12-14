"""Unit tests: PNG, config precedence, presets, profiles, compiler, validation, payload."""

import json
import unittest
from pathlib import Path

from engine.config import store
from engine.config.resolve import resolve
from engine.errors import ConfigError, ValidationError
from engine.forge.payload import build_txt2img, resolve_checkpoint_title, resolve_module_paths
from engine.profiles.registry import ProfileRegistry
from engine.prompting.compiler import compile_prompt
from engine.prompting.intent import Intent, intent_schema
from engine.prompting.validate import check_loras, raise_if_errors
from engine.storage.png import verify_png
from tests.base import IsolatedTestCase
from tests.fakes import make_png


class PngTests(unittest.TestCase):
    def test_valid(self):
        r = verify_png(make_png(16, 9))
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["width"], r["height"]), (16, 9))

    def test_truncated(self):
        self.assertFalse(verify_png(make_png()[:-20])["ok"])

    def test_crc(self):
        b = bytearray(make_png())
        b[40] ^= 0xFF
        self.assertFalse(verify_png(bytes(b))["ok"])

    def test_not_png(self):
        self.assertFalse(verify_png(b"hello")["ok"])


class ProfileTests(unittest.TestCase):
    def setUp(self):
        # built-ins only: never read the real user profiles folder (on a used machine it holds installed models' profiles)
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.reg = ProfileRegistry(user_dir=Path(self._tmp.name))

    def test_builtin_counts(self):
        self.assertEqual(len(self.reg.all("loras")), 35)   # 15 shipped + 20 development-PC fixtures
        self.assertIn("anima", self.reg.all("architectures"))
        self.assertEqual(self.reg.checkpoint("anima-base-v1.0")["architecture"], "anima")

    def test_misleading_filename_is_anima(self):
        p = self.reg.lora_by_file("Ilo Marsh & Toren Vale - LoopSagaBlessWorld - (Illustrious) [Fixture].safetensors")
        self.assertEqual(p["architecture"], "anima")
        self.assertTrue(p["notes"])

    def test_triggers_and_weight_evidence(self):
        t = self.reg.lora("FixStyleA_anima_lora")
        self.assertIn("f1xst4", ",".join(t["triggers"]))
        self.assertEqual(t["evidence"]["weight"], "engine_default_unverified")
        self.assertEqual(self.reg.lora("pixel")["evidence"]["weight"], "civitai_example")


class ConfigTests(IsolatedTestCase):
    def _res(self, preset=None, overrides=None):
        reg = ProfileRegistry()
        return resolve(architecture=reg.architecture("anima"), checkpoint=reg.checkpoint("anima-base-v1.0"),
                       user_defaults=store.load_user_defaults(), preset=preset, overrides=overrides)

    def test_precedence_and_provenance(self):
        store.set_user_default("steps", 25)
        store.set_user_default("sampler", "Euler a")
        preset = {"id": "p", "architecture": "anima", "settings": {"steps": 12, "width": 768}}
        r = self._res(preset, {"seed": 42})
        s, p = r.settings, r.provenance
        self.assertEqual((s["steps"], p["steps"]), (12, "preset"))           # preset > user default
        self.assertEqual((s["sampler"], p["sampler"]), ("Euler a", "user_global"))  # user default > architecture
        self.assertEqual((s["scheduler"], p["scheduler"]), ("Beta", "architecture"))
        self.assertEqual((s["seed"], p["seed"]), (42, "override"))
        self.assertEqual(r.required_modules, ["qwen_image_vae.safetensors", "qwen_3_06b_base.safetensors"])

    def test_override_beats_preset(self):
        r = self._res({"id": "p", "architecture": "anima", "settings": {"steps": 12}}, {"steps": 7})
        self.assertEqual((r.settings["steps"], r.provenance["steps"]), (7, "override"))

    def test_per_architecture_defaults_beat_global(self):
        store.set_user_default("cfg_scale", 6.0)
        store.set_user_default("cfg_scale", 4.0, architecture="anima")
        self.assertEqual(self._res().provenance["cfg_scale"], "user_architecture")

    def test_constraints(self):
        r = self._res(None, {"cfg_scale": 99, "width": 1000})
        self.assertEqual(r.settings["cfg_scale"], 12.0)
        self.assertEqual(r.settings["width"], 1024)
        self.assertEqual(r.provenance["cfg_scale"], "constraint")
        self.assertTrue(r.warnings)

    def test_wrong_architecture_preset(self):
        with self.assertRaises(ConfigError):
            self._res({"id": "x", "architecture": "sdxl", "settings": {}})

    def test_preset_does_not_touch_defaults(self):
        store.set_user_default("steps", 30)
        before = store.user_defaults_path().read_text()
        store.save_preset("my-pixel", {"name": "Mine", "architecture": "anima", "settings": {"steps": 8}})
        store.duplicate_preset("pixel-sprite", "pixel-copy")
        store.delete_preset("my-pixel")
        self.assertEqual(store.user_defaults_path().read_text(), before)

    def test_builtin_presets_protected(self):
        with self.assertRaises(ConfigError):
            store.save_preset("anima-default", {"settings": {}})
        with self.assertRaises(ConfigError):
            store.delete_preset("anima-default")
        with self.assertRaises(ConfigError):
            store.save_preset("Bad Id!", {})

    def test_preset_crud(self):
        store.duplicate_preset("pixel-sprite", "pix2", "Pixel 2")
        self.assertEqual(store.load_preset("pix2")["name"], "Pixel 2")
        with self.assertRaises(ConfigError):
            store.save_preset("pix2", {"settings": {}})
        store.save_preset("pix2", {"name": "edited", "settings": {}}, overwrite=True)
        self.assertEqual(store.load_preset("pix2")["name"], "edited")
        self.assertIn("pix2", [p["id"] for p in store.list_presets()])
        store.delete_preset("pix2")
        self.assertNotIn("pix2", [p["id"] for p in store.list_presets()])

    def test_user_profile_override_keeps_builtin(self):
        reg = ProfileRegistry()
        reg.save_user_override("loras", "FixStyleA_anima_lora", {"weight": {"default": 0.65}, "evidence": {"weight": "user_tested"}})
        p = ProfileRegistry().lora("FixStyleA_anima_lora")
        self.assertEqual(p["weight"]["default"], 0.65)
        self.assertEqual(p["weight"]["max"], 1.3)  # rest of builtin kept
        self.assertEqual(p["_source"], "builtin+user")


class CompilerTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.reg = ProfileRegistry(user_dir=Path(self._tmp.name))  # built-ins only, never the real user folder
        self.arch = self.reg.architecture("anima")
        self.settings = {"quality_prefix": True, "positive_extra": [], "negative_extra": ["3d"]}

    def _loras(self, *pairs):
        return [{"id": i, "weight": w, "profile": self.reg.lora(i)} for i, w in pairs]

    def test_intent_compile_deterministic(self):
        it = Intent(subject="a young martial artist", action="standing", setting="beneath a moonlit forest canopy",
                    composition="full body", lighting="moonlight", mood="calm",
                    tags=["1boy", "Forest", "forest", "night", "text"], exclude=["text"])
        a = compile_prompt(architecture=self.arch, settings=self.settings, loras=self._loras(("FixStyleA_anima_lora", 0.8)),
                           description="x", intent=it)
        b = compile_prompt(architecture=self.arch, settings=self.settings, loras=self._loras(("FixStyleA_anima_lora", 0.8)),
                           description="x", intent=it)
        self.assertEqual(a.positive, b.positive)
        self.assertTrue(a.positive.startswith("masterpiece, best quality, score_7, newest, f1xst4, pixel art, full body, solo, Forest, night"))
        self.assertNotIn(", text", a.positive.split("\n")[0])
        self.assertIn("<lora:FixStyleA_anima_lora:0.8>", a.positive)
        self.assertIn("A young martial artist standing beneath a moonlit forest canopy. Moonlight, calm.", a.positive)
        self.assertIn("3d", a.negative)
        self.assertIn("text", a.negative)

    def test_preset_locks_beat_llm(self):
        it = Intent(subject="swordsman", setting="dark forest", composition="wide shot", lighting="dark",
                    tags=["sword", "wide shot", "dark lighting", "moonlight", "black robe"])
        c = compile_prompt(architecture=self.arch, settings={"quality_prefix": False, "positive_extra": ["full body", "white background"],
                                                            "intent_locks": ["composition", "setting", "lighting"]},
                           loras=[], description="", intent=it)
        self.assertNotIn("wide shot", c.positive)
        self.assertNotIn("dark forest", c.positive)
        self.assertIn("full body", c.positive)
        self.assertNotIn("dark lighting", c.positive)
        self.assertNotIn("moonlight", c.positive)
        self.assertIn("black robe", c.positive)   # unrelated tags survive
        self.assertTrue(any("locked" in n for n in c.notes))

    def test_no_intent_uses_description(self):
        c = compile_prompt(architecture=self.arch, settings={"quality_prefix": False}, loras=[],
                           description="a cat (orange)", intent=None)
        self.assertEqual(c.positive, "a cat (orange)")

    def test_parentheses_in_tags_escaped(self):
        it = Intent(tags=["furina (genshin impact)"])
        c = compile_prompt(architecture=self.arch, settings={"quality_prefix": False}, loras=[], description="", intent=it)
        self.assertIn(r"furina \(genshin impact\)", c.positive)


class ValidationTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.reg = ProfileRegistry(user_dir=Path(self._tmp.name))  # built-ins only, never the real user folder

    def _sel(self, *pairs):
        return [{"id": i, "weight": w, "profile": self.reg.lora(i) if i in self.reg.all("loras") else None} for i, w in pairs]

    def test_duplicate_is_error(self):
        chk = check_loras(self._sel(("pixel", 1.0), ("pixel", 1.0)), architecture="anima", installed_names=None, composition=None)
        with self.assertRaises(ValidationError):
            raise_if_errors(chk)

    def test_not_installed_is_error(self):
        chk = check_loras(self._sel(("pixel", 1.0)), architecture="anima", installed_names={"other"}, composition=None)
        self.assertTrue(chk.errors)

    def test_arch_mismatch_is_error(self):
        sel = [{"id": "x", "weight": 1.0, "profile": {"architecture": "sdxl", "weight": {}}}]
        self.assertTrue(check_loras(sel, architecture="anima", installed_names=None, composition=None).errors)

    def test_wide_shot_conflict_and_weight_warnings(self):
        chk = check_loras(self._sel(("wide_shot-anima", 0.7), ("FixStyleA_anima_lora", 2.5)), architecture="anima",
                          installed_names=None, composition="close-up")
        self.assertFalse(chk.errors)
        self.assertEqual(len(chk.warnings), 2)

    def test_unknown_lora_warns(self):
        chk = check_loras([{"id": "mystery", "weight": 1, "profile": None}], architecture="anima", installed_names=None, composition=None)
        self.assertTrue(chk.warnings and not chk.errors)


class PayloadTests(unittest.TestCase):
    def test_payload(self):
        settings = {"sampler": "ER SDE", "scheduler": "Beta", "steps": 12, "cfg_scale": 4.5, "shift": 3.5,
                    "width": 768, "height": 768, "seed": 5, "adetailer": {"ad_model": "face_yolov8n.pt"}}
        title = resolve_checkpoint_title([{"title": "anima-base-v1.0.safetensors [bd43]", "filename": r"C:\x\anima-base-v1.0.safetensors"}],
                                         "anima-base-v1.0.safetensors")
        mods = resolve_module_paths([{"model_name": "a.safetensors", "filename": "C:/a"}, {"model_name": "b.safetensors", "filename": "C:/b"}],
                                    ["b.safetensors", "a.safetensors"])
        p = build_txt2img(settings=settings, positive="p", negative="n", checkpoint_title=title, module_paths=mods,
                          samplers=["ER SDE"], schedulers=["Beta"])
        self.assertEqual(p["override_settings"]["sd_model_checkpoint"], title)
        self.assertEqual(p["override_settings"]["forge_additional_modules"], ["C:/b", "C:/a"])
        self.assertTrue(p["override_settings_restore_afterwards"])
        self.assertEqual(p["distilled_cfg_scale"], 3.5)
        self.assertFalse(p["save_images"])
        self.assertEqual(p["alwayson_scripts"]["adetailer"]["args"][2]["ad_model"], "face_yolov8n.pt")

    def test_missing_module_and_sampler(self):
        with self.assertRaises(ValidationError):
            resolve_module_paths([], ["x.safetensors"])
        with self.assertRaises(ValidationError):
            build_txt2img(settings={"sampler": "Nope", "scheduler": "Beta", "steps": 1, "cfg_scale": 1, "width": 64, "height": 64},
                          positive="", negative="", checkpoint_title="t", module_paths=[], samplers=["ER SDE"])


class IntentSchemaTests(unittest.TestCase):
    def test_schema_enums(self):
        s = intent_schema(["a", "b"])
        rec = s["properties"]["recommendations"]["items"]["properties"]["lora_id"]["anyOf"][0]
        self.assertEqual(rec["enum"], ["a", "b"])
        json.dumps(s)


if __name__ == "__main__":
    unittest.main()


class ProfileHelpersTest(unittest.TestCase):
    def test_stream_speed_parses_sse(self):
        import http.server, threading
        from engine.lmstudio.profile import stream_speed

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
                for w in ["Hel", "lo", " there"]:
                    self.wfile.write(f'data: {{"choices":[{{"delta":{{"content":"{w}"}}}}]}}\n\n'.encode()); self.wfile.flush()
                self.wfile.write(b'data: {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":3}}\n\ndata: [DONE]\n\n')
            def log_message(self, *a): pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            r = stream_speed(f"http://127.0.0.1:{srv.server_address[1]}", {"key": "m"}, "hi")
        finally:
            srv.shutdown()
        self.assertEqual(r["completion_tokens"], 3)
        self.assertEqual(r["prompt_tokens"], 5)
        self.assertEqual(r["chars"], len("Hello there"))
        self.assertIsNotNone(r["ttft_s"])

    def test_sha256_and_fingerprint(self):
        import hashlib, tempfile
        from engine.lmstudio.profile import file_fingerprint, sha256_file
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.gguf"; p.write_bytes(b"abc" * 1000)
            self.assertEqual(sha256_file(p), hashlib.sha256(b"abc" * 1000).hexdigest())
            self.assertEqual(file_fingerprint(p)["bytes"], 3000)
            self.assertFalse(file_fingerprint(Path(d) / "nope")["exists"])


class CompilerSanitizeTests(unittest.TestCase):
    def test_llm_asides_and_framing_tags_removed(self):
        from engine.prompting.compiler import compile_prompt
        from engine.prompting.intent import Intent
        arch = {"quality_prefix": [], "negative_base": []}
        it = Intent(subject="an old swordmaster", action="holding a sword (implied by 'swordmaster')", composition="upper body",
                    tags=["medium close-up", "old man", "upper body", "close-up shot"])
        c = compile_prompt(architecture=arch, settings={}, loras=[], description="x", intent=it)
        self.assertNotIn("implied", c.positive)
        self.assertNotIn("medium close-up", c.positive)
        self.assertNotIn("close-up shot", c.positive)
        self.assertIn("upper body", c.positive)
        self.assertIn("old man", c.positive)


class CompilerGuardTests(unittest.TestCase):
    def _c(self, description, tags, exclude=()):
        from engine.prompting.compiler import compile_prompt
        from engine.prompting.intent import Intent
        return compile_prompt(architecture={"quality_prefix": [], "negative_base": []}, settings={}, loras=[],
                              description=description, intent=Intent(subject="x", tags=list(tags), exclude=list(exclude)))

    def test_negated_tags_move_to_negative(self):
        c = self._c("a monk, no hat", ["1boy", "no hat", "no humans"])
        self.assertNotIn("no hat", c.positive)
        self.assertIn("hat", c.negative)
        self.assertIn("no humans", c.positive)

    def test_invented_gender_removed_only_when_unstated(self):
        c = self._c("a scarred martial artist in a red robe", ["1girl", "red robe"])
        self.assertNotIn("1girl", c.positive)
        self.assertIn("solo", c.positive)
        c = self._c("an old woman with braids", ["1girl", "braid"])
        self.assertIn("1girl", c.positive)
        c = self._c("a lone swordsman", ["1boy"])
        self.assertIn("1boy", c.positive)


class CompilerSceneryGuardTest(unittest.TestCase):
    def test_scene_without_people_gets_no_humans_not_solo(self):
        from engine.prompting.compiler import compile_prompt
        from engine.prompting.intent import Intent
        c = compile_prompt(architecture={"quality_prefix": [], "negative_base": []}, settings={}, loras=[],
                           description="a pagoda on a cliff, no people",
                           intent=Intent(subject="pagoda", composition="scenery", tags=["1girl", "pagoda"], exclude=["people"]))
        self.assertIn("no humans", c.positive)
        self.assertNotIn("solo", c.positive)
        self.assertNotIn("1girl", c.positive)
