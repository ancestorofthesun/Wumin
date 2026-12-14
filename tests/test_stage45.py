"""Stage 4.5: cheaper status, and closing Wumin puts back what it started (Forge, LM Studio server, models)."""

import time
import unittest
from unittest import mock

from tests.base import IsolatedTestCase
from tests.fakes import FakeLMStudio


class ExitChoice(IsolatedTestCase):
    def svc(self):
        from engine.api.service import EngineService
        return EngineService()

    def test_unset_means_stop(self):
        self.write_app_settings(forge={"path": str(self.forge_dir)})
        self.assertTrue(self.svc().stop_started_on_exit())

    def test_explicit_choice_is_honoured(self):
        self.write_app_settings(forge={"path": str(self.forge_dir), "stop_owned_on_exit": False})
        self.assertFalse(self.svc().stop_started_on_exit())
        self.write_app_settings(forge={"stop_owned_on_exit": True})
        self.assertTrue(self.svc().stop_started_on_exit())

    def test_new_setting_has_default(self):
        from engine.config import store
        self.assertEqual(store.load_app_settings()["forge"]["idle_unload_minutes"], 0)


class LMStudioRelease(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.lms = FakeLMStudio()
        self.write_app_settings(forge={"path": str(self.forge_dir)}, lmstudio={"url": self.lms.url})
        from engine.api.service import EngineService
        self.s = EngineService()

    def tearDown(self):
        self.lms.close()
        super().tearDown()

    def test_model_loaded_by_wumin_is_unloaded(self):
        lm = self.s.lm()
        self.s.load_llm(lm, "qwen3.5-4b", 8192)
        self.assertIn("qwen3.5-4b", self.lms.loaded)
        res = self.s.release_lmstudio()
        self.assertEqual(res["unloaded"], ["qwen3.5-4b"])
        self.assertEqual(self.lms.loaded, [])
        self.assertFalse(res["server_stopped"])     # the server was already running: not ours to stop

    def test_users_model_is_left_alone(self):
        self.lms.loaded.append("qwen3.5-4b")        # the user loaded it before Wumin did anything
        self.s.load_llm(self.s.lm(), "qwen3.5-4b", 8192)
        res = self.s.release_lmstudio()
        self.assertEqual(res["unloaded"], [])
        self.assertIn("qwen3.5-4b", self.lms.loaded)

    def test_server_started_here_is_stopped(self):
        self.s.lm_server_started_here = True
        with mock.patch("engine.lmstudio.client.LMStudioClient.stop_server", return_value=True) as stop:
            res = self.s.release_lmstudio()
        stop.assert_called_once()
        self.assertTrue(res["server_stopped"])

    def test_require_lm_records_a_server_it_started(self):
        with mock.patch("engine.lmstudio.client.LMStudioClient.ping", side_effect=[False, True]), \
             mock.patch("engine.lmstudio.client.LMStudioClient.ensure_server", return_value={"started": True}):
            self.s.require_lm()
        self.assertTrue(self.s.lm_server_started_here)

    def test_release_never_raises_when_lmstudio_is_gone(self):
        self.lms.close()
        self.s.lm_server_started_here = True
        self.assertEqual(self.s.release_lmstudio()["unloaded"], [])


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CheapStatus(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.lms = FakeLMStudio()
        # a port nothing listens on: a real Forge on 7861 must not change what these tests see
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": _free_port()},
                                lmstudio={"url": self.lms.url})
        from engine.api.service import EngineService
        self.s = EngineService()

    def tearDown(self):
        self.lms.close()
        super().tearDown()

    def test_full_scan_only_now_and_then(self):
        from engine.forge.process import ForgeManager
        full = mock.patch.object(ForgeManager, "status", autospec=True,
                                 return_value={"running": False, "instance": None, "forge_processes": [], "stale_processes": []})
        with full as f:
            self.s._status_uncached(fresh=True)       # first: full scan
            self.s._status_uncached()                 # then light checks
            self.s._status_uncached()
            self.assertEqual(f.call_count, 1)
            self.s._last_full_scan -= self.s.FULL_SCAN_EVERY_S + 1
            self.s._status_uncached()
            self.assertEqual(f.call_count, 2)

    def test_light_status_without_forge(self):
        st = self.s.forge_manager().status_light()
        self.assertEqual(st["running"], False)
        self.assertEqual(st["scan"], "light")

    def test_installed_llms_cached(self):
        from engine.lmstudio.client import LMStudioClient
        with mock.patch.object(LMStudioClient, "llms", autospec=True, return_value=[{"key": "a"}]) as llms:
            self.s._status_uncached(fresh=True)
            first = llms.call_count                   # loaded list + installed list
            self.s._status_uncached()
            self.assertEqual(llms.call_count - first, first - 1)   # loaded list only: installed came from the cache

    def test_gpu_snapshot_falls_back_without_nvml(self):
        from engine.hardware import gpu
        with mock.patch("engine.hardware.nvml.snapshot", return_value=None), \
             mock.patch.object(gpu, "gpus", return_value={"available": False, "gpus": []}):
            self.assertIsNone(gpu.vram_snapshot())
        with mock.patch("engine.hardware.nvml.snapshot",
                        return_value={"memory_total_mib": 12282, "memory_used_mib": 500, "memory_free_mib": 11782,
                                      "utilization_percent": 0, "pstate": "P8", "source": "nvml"}), \
             mock.patch.object(gpu, "gpus") as g:
            snap = gpu.vram_snapshot()
            g.assert_not_called()                     # no nvidia-smi on the fast path
            self.assertEqual(snap["memory_used_mib"], 500)


class IdleUnload(IsolatedTestCase):
    def test_idle_unload_only_once_and_only_owned(self):
        self.write_app_settings(forge={"path": str(self.forge_dir), "idle_unload_minutes": 0.001})
        from engine.api.service import EngineService
        from engine.jobs.queue import JobQueue
        q = JobQueue(EngineService(), runners={})
        try:
            with mock.patch.object(JobQueue, "_unload_owned_checkpoint", return_value={"unloaded": True}) as u:
                q._last_activity = time.monotonic() - 5
                time.sleep(2.5)
                self.assertEqual(u.call_count, 1)
        finally:
            q.shutdown(wait_s=2)


if __name__ == "__main__":
    unittest.main()


class Characters(IsolatedTestCase):
    MEI = {"name": "Mei", "kind": "woman", "appearance": "a young swordswoman", "hair": "long black hair in a high ponytail",
           "eyes": "red", "skin": "pale", "clothing": "a white hanfu", "accessories": "a jade hairpin",
           "custom": [{"label": "Scar", "value": "a thin scar on her left cheek"}]}
    LIAN = {"name": "Lian", "kind": "man", "hair": "short blond", "eyes": "blue", "clothing": "black robes",
            "loras": [{"id": "VelkaTest", "weight": 0.7}]}

    def test_crud_and_duplicate(self):
        from engine import characters as ch
        m = ch.create(self.MEI)
        self.assertTrue(m["id"].startswith("mei-"))
        self.assertEqual([c["name"] for c in ch.list_characters()], ["Mei"])
        u = ch.update(m["id"], {**self.MEI, "eyes": "amber"})
        self.assertEqual(u["eyes"], "amber")
        self.assertEqual(u["created_at"], m["created_at"])
        d = ch.duplicate(m["id"])
        self.assertEqual(d["name"], "Mei (copy)")
        self.assertNotEqual(d["id"], m["id"])
        ch.delete(m["id"])
        self.assertEqual([c["name"] for c in ch.list_characters()], ["Mei (copy)"])

    def test_validation(self):
        from engine import characters as ch
        from engine.errors import ValidationError
        for bad in ({"kind": "woman"}, {"name": "A", "wings": "yes"}, {"name": "A", "kind": "dragon"},
                    {"name": "A", "loras": [{"id": "x", "weight": 9}]}, {"name": "A" * 61}):
            with self.assertRaises(ValidationError):
                ch.create(bad)
        with self.assertRaises(ValidationError):
            ch.get("../etc")

    def test_describe_and_counts(self):
        from engine import characters as ch
        d = ch.describe(self.MEI)
        self.assertIn("long black hair in a high ponytail", d)
        self.assertIn("red eyes", d)
        self.assertIn("pale skin", d)
        self.assertIn("wearing a white hanfu and a jade hairpin", d)
        self.assertIn("scar", d)
        self.assertEqual(ch.count_tags([self.MEI]), ["1girl", "solo"])
        self.assertEqual(ch.count_tags([self.MEI, self.LIAN]), ["1girl", "1boy"])
        self.assertEqual(ch.count_tags([self.MEI, self.MEI]), ["2girls"])
        self.assertEqual(ch.count_tags([{"kind": "other"}]), ["solo"])

    def test_compiled_prompt_keeps_characters_apart(self):
        from engine import characters as ch
        from engine.prompting.compiler import compile_prompt
        from engine.prompting.intent import Intent
        m, l = ch.create(self.MEI), ch.create(self.LIAN)
        scene = {"characters": [{"id": m["id"], "position": "left", "action": "drawing her sword", "expression": ""},
                                {"id": l["id"], "position": "right", "action": "", "expression": "a calm smile"}],
                 "interaction": "they face each other across a stone bridge"}
        text, warns, snap = ch.prepare(scene, architecture="anima", selected=[], registry=_NoRegistry())
        intent = Intent(subject="two duelists", action="", setting="on a misty mountain bridge", composition="full body",
                        lighting="dawn light", mood="tense", tags=["1girl", "2boys", "mist", "bridge"], exclude=[])
        cp = compile_prompt(architecture={"quality_prefix": ["masterpiece"]}, settings={}, loras=[],
                            description="a duel on a misty bridge", intent=intent, characters=text)
        first_line = cp.positive.split("\n")[0]
        self.assertIn("full body, 1girl, 1boy", first_line)
        self.assertNotIn("2boys", first_line)             # the LLM's count tag would contradict the characters
        body = cp.positive.split("\n")[1]
        self.assertIn("On the left, Mei is a young swordswoman with long black hair", body)
        self.assertIn("On the right, Lian is a man with short blond hair, blue eyes", body)
        self.assertIn("They face each other across a stone bridge.", body)
        self.assertLess(body.index("Mei"), body.index("Lian"))
        # Lian's saved LoRA is not added by itself: only a warning that it isn't in this image
        self.assertEqual(cp.lora_tags, [])
        self.assertTrue(any("VelkaTest" in w and "isn't added" in w for w in warns))
        self.assertEqual([c["name"] for c in snap["characters"]], ["Mei", "Lian"])

    def test_scene_validation(self):
        from engine.api import validate as v
        from engine.errors import ValidationError
        ok = v.scene({"characters": [{"id": "mei-1", "position": "left"}]})
        self.assertEqual(ok["characters"][0]["action"], "")
        for bad in ({"characters": [{"id": "a"}, {"id": "a"}]}, {"characters": [{"id": "a", "position": "up"}]},
                    {"characters": [{"id": "x"}] * 5}, {"people": []}):
            with self.assertRaises(ValidationError):
                v.scene(bad)
        self.assertIsNone(v.scene({"characters": []}))

    def test_style_and_character_lora_warnings(self):
        from engine import characters as ch
        m, l = ch.create(self.MEI), ch.create(self.LIAN)
        scene = {"characters": [{"id": m["id"]}, {"id": l["id"]}]}
        sel = [{"id": "VelkaTest", "weight": 0.7, "profile": {"category": "character", "architecture": "anima"}},
               {"id": "s1", "weight": 0.8, "profile": {"category": "style", "architecture": "anima"}},
               {"id": "s2", "weight": 0.8, "profile": {"category": "style", "architecture": "anima"}}]
        _, warns, _ = ch.prepare(scene, architecture="anima", selected=sel, registry=_NoRegistry())
        joined = " ".join(warns)
        self.assertIn("other characters may take on its look", joined)
        self.assertIn("2 style LoRAs", joined)
        self.assertIn("style can wash out", joined)


class _NoRegistry:
    def lora(self, lid):
        from engine.errors import ConfigError
        raise ConfigError("none")


class TestRunSafety(unittest.TestCase):
    """A test once stopped the developer's live Forge. These guards keep the real machine out of reach."""

    def test_real_forge_is_invisible_and_untouchable(self):
        import os
        from engine.forge import process
        from engine.forge.client import ForgeClient
        self.assertEqual(os.environ.get("LIS_TESTING"), "1")
        self.assertIn("lis_tests_", os.environ["LIS_DATA_DIR"])
        self.assertEqual(process.forge_processes(), [])
        with self.assertRaises(AssertionError):
            ForgeClient("http://127.0.0.1:7861").server_stop()
        with self.assertRaises(AssertionError):
            process.kill_tree(4)


class InpaintModes(unittest.TestCase):
    def test_modes_are_really_different(self):
        from engine.jobs import inpaint_modes as im
        sig = {k: (im.area_value(m), m["mask_blur"], m["soft"]) for k, m in im.MODES.items()}
        self.assertEqual(len(set(sig.values())), 4)
        self.assertEqual(sig["precise"][0], True)
        self.assertEqual(sig["regenerate"][0], False)
        self.assertTrue(sig["soft"][2])

    def test_soft_needs_the_forge_script(self):
        from engine.errors import ValidationError
        from engine.jobs import inpaint_modes as im
        p = {"alwayson_scripts": {"adetailer": {"args": [True]}}}
        im.apply_soft(p, ["ADetailer", "Soft Inpainting"])
        self.assertEqual(p["alwayson_scripts"]["soft inpainting"]["args"][0], True)
        self.assertIn("adetailer", p["alwayson_scripts"])          # Face & Hands keeps working alongside
        with self.assertRaises(ValidationError):
            im.apply_soft({}, ["ADetailer"])

    def test_validation(self):
        from engine.api import validate as v
        from engine.errors import ValidationError
        base = {"description": "x", "mode": "inpaint", "source_history_id": "20261207_151846_0d6981",
                "mask_b64": "iVBORw0KGgo="}
        self.assertEqual(v.generate_request({**base, "inpaint_mode": "soft"})["inpaint_mode"], "soft")
        self.assertNotIn("inpaint_mode", v.generate_request(base))
        with self.assertRaises(ValidationError):
            v.generate_request({**base, "inpaint_mode": "blurry"})
        with self.assertRaises(ValidationError):
            v.generate_request({"description": "x", "inpaint_mode": "soft"})


class Adjustments(unittest.TestCase):
    def test_only_tested_installed_sliders_and_weight_mapping(self):
        from engine import adjustments as ad
        allx = ad.all_adjustments()
        self.assertEqual([a["id"] for a in allx], ["light", "age-anima", "age-illustrious", "skin-illustrious"])
        self.assertTrue(all(a["confidence"] == "tested" and a["evidence"] for a in allx))
        # Light only when installed; Age is offered for install; Skin tone has no Anima LoRA at all, so it's absent.
        self.assertEqual([(a["id"], a["installed"]) for a in ad.available("anima", set())], [("age-anima", True)])  # wording only
        self.assertEqual({a["id"] for a in ad.available("illustrious", {"StS_Age_Slider_Illustrious_v1"})},
                         {"age-illustrious", "skin-illustrious"})
        self.assertIsNone(ad.for_control("skin_tone", "anima"))
        # Gentle slider weights (stronger ones changed the art style in the sweeps); every stop tells the assistant.
        for a in allx[1:]:
            self.assertTrue(all(abs(st["weight"]) <= 2.0 and st["llm"] for st in a["stops"]))
        self.assertIsNone(ad.for_control("age", "anima")["lora"])
        self.assertTrue(all(st["weight"] == 0 for st in ad.for_control("age", "anima")["stops"]))
        self.assertEqual(ad.available("sdxl", {"Dark_Slider_Anima"}), [])     # wrong model family: no control
        light = ad.available("anima", {"Dark_Slider_Anima"})[0]
        self.assertEqual(light["id"], "light")
        self.assertEqual(ad.weight_for(light, -1), -3.0)
        self.assertEqual(ad.weight_for(light, 1), 1.5)
        self.assertEqual(ad.weight_for(light, 0), 0.0)
        self.assertEqual(ad.weight_for(light, -0.5), -1.5)
        self.assertAlmostEqual(ad.value_for(light, -1.5), -0.5)
        self.assertAlmostEqual(ad.value_for(light, 0.75), 0.5)


class SettingsRules(IsolatedTestCase):
    def test_idle_unload_and_content_can_be_saved(self):
        from engine.api import validate as v
        self.assertEqual(v.app_settings_patch({"forge": {"idle_unload_minutes": 15}})["forge"]["idle_unload_minutes"], 15)
        self.assertEqual(v.app_settings_patch({"generation": {"content": "mature"}})["generation"]["content"], "mature")
        from engine.errors import ValidationError
        with self.assertRaises(ValidationError):
            v.app_settings_patch({"generation": {"content": "spicy"}})
