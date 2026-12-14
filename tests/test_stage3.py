"""Stage 3: honest phases (Face & Hands passes), the user's negative prompt, vetted LoRA advice, upscaling as a
separate step, inpainting. Offline: fake Forge / LM Studio, plus progress samples recorded on the real PC."""

import base64
import http.client
import json
import unittest
from pathlib import Path

from tests.base import IsolatedTestCase
from tests.fakes import FakeForge, FakeLMStudio, make_png

ROOT = Path(__file__).resolve().parent.parent
ANIMA = json.loads((ROOT / "engine/profiles/builtin/architectures/anima.json").read_text(encoding="utf-8"))
RECORDED = json.loads((ROOT / "tests/data/forge_progress_adetailer.json").read_text(encoding="utf-8"))
MINE = ("worst quality, low quality, score_1, score_2, score_3, blurry, jpeg artifacts, bad anatomy, bad hands, "
        "extra fingers, watermark, text, signature")


class PhaseTests(unittest.TestCase):
    def replay(self, label, **kw):
        from engine.jobs.phases import PhaseTracker
        tr = PhaseTracker(**kw)
        seen = []
        for t, no, cnt, step, steps, _ in RECORDED[label]:
            ev = tr.update({"t": t, "job_no": no, "job_count": cnt, "step": step, "steps": steps})
            key = (ev["phase"], ev.get("pass_index"), ev.get("pass_count"))
            if not seen or seen[-1] != key:
                seen.append(key)
        return tr, seen

    def test_recorded_face_and_hand_passes_are_named_and_counted(self):
        tr, seen = self.replay("faces_and_hands", refine={"faces": True, "hands": True})
        phases = [s[0] for s in seen]
        self.assertEqual(phases[:3], ["preparing", "image", "detecting"])
        self.assertIn(("faces", 1, 2), seen)
        self.assertIn(("faces", 2, 2), seen)
        self.assertEqual([s for s in seen if s[0] == "hands"][-1], ("hands", 4, 4))
        self.assertEqual(tr.summary()["groups"], [{"name": "faces", "areas": 2}, {"name": "hands", "areas": 4}])
        secs = tr.summary()["seconds"]
        self.assertGreater(secs["hands"], secs["image"])        # what made the job feel like 'many generations'

    def test_plain_image_is_one_pass(self):
        tr, seen = self.replay("no_refine")
        self.assertEqual([s[0] for s in seen], ["preparing", "image"])
        self.assertEqual(tr.summary()["groups"], [])

    def test_forge_fraction_goes_backwards_so_it_is_not_used(self):
        fr = [r[5] for r in RECORDED["faces_and_hands"]]
        self.assertTrue(any(b < a - 0.2 for a, b in zip(fr, fr[1:])))

    def test_hires_second_pass(self):
        from engine.jobs.phases import PhaseTracker
        tr = PhaseTracker(hires=True)
        out = [tr.update({"job_no": 0, "job_count": 1, "step": s, "steps": n})["phase"]
               for s, n in [(1, 30), (30, 30), (1, 15), (8, 15)]]
        self.assertEqual(out, ["image", "image", "hires", "hires"])


class NegativePromptTests(unittest.TestCase):
    def compile(self, **settings):
        from engine.prompting.compiler import compile_prompt
        from engine.prompting.intent import Intent
        it = Intent(subject="a knight", tags=["1boy"], exclude=["hat", "text"])
        return compile_prompt(architecture=ANIMA, settings=settings, loras=[], description="a knight without a hat", intent=it)

    def test_users_negative_is_kept_verbatim_and_description_excludes_are_appended(self):
        c = self.compile(negative_prompt="(worst quality:1.2), text,  blurry ")
        self.assertTrue(c.negative.startswith("(worst quality:1.2), text,  blurry"))
        self.assertEqual(c.negative_added, ["hat"])            # 'text' was already there
        self.assertTrue(c.negative.endswith(", hat"))

    def test_an_empty_negative_stays_empty_apart_from_what_the_description_rules_out(self):
        c = self.compile(negative_prompt="")
        self.assertEqual(c.negative, "hat, text")

    def test_without_one_the_old_base_behaviour_remains(self):
        c = self.compile()
        self.assertTrue(c.negative.startswith("worst quality, low quality, score_1"))

    def test_app_default_is_the_recovered_prompt(self):
        from engine.config.store import APP_SETTINGS_DEFAULTS
        self.assertEqual(APP_SETTINGS_DEFAULTS["prompt"]["default_negative"], MINE)


class AdviceTests(unittest.TestCase):
    def setUp(self):
        from engine.profiles.registry import ProfileRegistry as Registry
        from engine.prompting import lora_advice
        self.adv = lora_advice
        self.profiles = {p["id"]: p for p in Registry().all("loras").values()}

    def vet(self, desc, recs=(), selected=()):
        r = [{"type": "suggest_lora", "lora_id": x, "suggested_weight": 0.7, "reason": "llm", "applied": False}
             if isinstance(x, str) else x for x in recs]
        kept, rejected = self.adv.vet(r, description=desc, selected=[{"id": s, "weight": 0.8} for s in selected],
                                      profiles=self.profiles, architecture="anima")
        return [k.get("lora_id") for k in kept if k["type"] == "suggest_lora"], kept, rejected

    def test_pixel_lora_only_for_pixel_art(self):
        self.assertEqual(self.vet("an anime girl in a garden", ["pixel"])[0], [])
        self.assertEqual(self.vet("a pixel art knight sprite", ["pixel"])[0], ["pixel"])
        self.assertEqual(self.vet("a knight, not pixel art", ["pixel"])[0], [])

    def test_a_medium_asked_for_by_name_gets_one_installed_lora_offered(self):
        ids, kept, _ = self.vet("pixel art of a wandering swordsman at a roadside inn, 16-bit style")
        self.assertEqual(len(ids), 1)
        self.assertEqual(self.profiles[ids[0]].get("architecture"), "anima")
        s = next(k for k in kept if k["type"] == "suggest_lora")
        self.assertEqual((s["source"], s["applied"]), ("wumin", False))
        self.assertIn("You also have", s["reason"])                     # the other pixel LoRAs are named, not added
        self.assertIsNotNone(s["suggested_weight"])
        self.assertEqual(self.vet("a photorealistic portrait of an old fisherman at dawn")[0],
                         ["Anima_in_real_update_v2_epoch_20"])

    def test_no_medium_offer_when_refused_covered_or_not_asked(self):
        self.assertEqual(self.vet("a knight at an inn, not pixel art")[0], [])
        self.assertEqual(self.vet("an anime girl under falling sakura petals")[0], [])
        self.assertEqual(self.vet("a lone swordsman on a misty mountain path")[0], [])
        self.assertEqual(self.vet("pixel art of a knight", selected=["fixpixel_ANI"])[0], [])   # you already have one
        self.assertEqual(self.vet("pixel art of a knight", ["pixel"])[0], ["pixel"])              # the LLM's pick stands

    def test_photo_lora_not_for_anime_with_realistic_lighting(self):
        ids, _, rej = self.vet("anime illustration of a samurai with realistic lighting",
                               ["Anima_in_real_update_v2_epoch_20", "anima-base-1-photo-background-v4"])
        self.assertEqual(ids, [])
        self.assertEqual(len(rej), 2)

    def test_no_anime_or_pixel_style_when_photorealism_is_asked(self):
        ids, _, rej = self.vet("photorealistic portrait of an old fisherman in fixff", ["fixff_v1_epoch30"])
        self.assertEqual(ids, ["Anima_in_real_update_v2_epoch_20"])     # the photo LoRA is offered instead
        self.assertIn("you asked for photo", rej[0]["rejected_because"])

    def test_character_loras_need_the_character_and_are_offered_when_named(self):
        self.assertEqual(self.vet("cherry blossom petals, sakura trees in spring", ["Mira Anima V2"])[0], [])
        ids, kept, _ = self.vet("velka sitting in a cafe")       # the LLM said nothing; Wumin still points it out
        self.assertEqual(ids, ["VelkaTest"])
        self.assertEqual(kept[0]["source"], "wumin")

    def test_unknown_purpose_and_clashes_are_rejected(self):
        traits = dict(self.adv.load_traits())
        traits.pop("FixViolet_mpt_64")
        kept, rej = self.adv.vet([{"type": "suggest_lora", "lora_id": "FixViolet_mpt_64", "reason": "x"}],
                                 description="arcane style portrait", selected=[], profiles=self.profiles,
                                 architecture="anima", traits=traits)
        self.assertEqual(rej[0]["rejected_because"], "purpose unknown")
        _, kept, _ = self.vet("photorealistic street at night", selected=["pixel"])
        self.assertEqual(kept[-1]["type"], "possible_conflict")

    def test_at_most_two_suggestions_and_weights_within_range(self):
        ids, kept, rej = self.vet("highly detailed pixel art sprite with god rays, wide shot",
                                  ["pixel", "fixpixel_ANI", "anima-base-1-light-concepts-v31", "wide_shot-anima"])
        self.assertEqual(len(ids), 2)
        self.assertTrue(any(r["rejected_because"].startswith("only the strongest") for r in rej))
        k = self.vet("a pixel art sprite", [{"type": "suggest_lora", "lora_id": "pixel", "suggested_weight": 9, "reason": "x"}])[1]
        self.assertLessEqual(k[0]["suggested_weight"], self.profiles["pixel"]["weight"]["max"])


class PngTextTests(unittest.TestCase):
    def test_set_text_keeps_a_valid_png(self):
        from engine.storage.png import set_text, verify_png
        p = set_text(set_text(make_png(4, 4), "parameters", "a"), "parameters", "b ✓")
        chk = verify_png(p)
        self.assertTrue(chk["ok"], chk)
        self.assertEqual(p.count(b"parameters"), 1)


class Stage3ApiTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.forge = FakeForge(gen_seconds=0.3)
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

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=30)
        h = {"Host": f"127.0.0.1:{self.api.port}", "Authorization": f"Bearer {self.api.token}"}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, "/api/v1" + path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, json.loads(raw) if raw else None

    def job(self, body):
        st, r = self.call("POST", "/jobs", body)
        self.assertEqual(st, 202, r)
        return self.api.queue.wait(r["job"]["id"], 30)

    def gen(self, **kw):
        j = self.job({"description": "a fox in snow", "preset": "anima-quicktest", "assist": "off", **kw})
        self.assertEqual(j.state, "completed", j.error)
        return j

    def test_default_negative_is_used_and_users_own_wins(self):
        # Safe mode (the default) appends the model's own safe terms after the user's text; Mature sends it as is.
        self.gen()
        self.assertEqual(self.forge.posts("/sdapi/v1/txt2img")[-1][2]["negative_prompt"], MINE + ", nsfw, explicit, nude, nipples, sex")
        st, _ = self.call("PUT", "/settings/app", {"generation": {"content": "mature"}})
        self.assertEqual(st, 200)
        self.gen()
        self.assertEqual(self.forge.posts("/sdapi/v1/txt2img")[-1][2]["negative_prompt"], MINE)
        self.gen(overrides={"negative_prompt": "hat, (text:1.3)"})
        self.assertEqual(self.forge.posts("/sdapi/v1/txt2img")[-1][2]["negative_prompt"], "hat, (text:1.3)")
        st, s = self.call("PUT", "/settings/app", {"prompt": {"default_negative": "  my own  "}})
        self.assertEqual((st, s["prompt"]["default_negative"]), (200, "my own"))
        self.assertEqual(self.call("GET", "/catalog")[1]["default_negative"], "my own")
        self.assertEqual(self.call("PUT", "/settings/app", {"prompt": {"default_negative": 5}})[0], 400)

    def test_upscale_is_a_separate_image_that_keeps_the_source(self):
        src = self.gen(overrides={"seed": 77})
        src_rec = self.call("GET", f"/history/{src.history_id}")[1]
        src_bytes = Path(src_rec["image_path"]).read_bytes()
        up = self.job({"kind": "upscale", "source_history_id": src.history_id, "upscaler": "4x-AnimeSharp", "scale": 2})
        self.assertEqual(up.state, "completed", up.error)
        rec = self.call("GET", f"/history/{up.history_id}")[1]
        self.assertNotEqual(rec["image_path"], src_rec["image_path"])
        self.assertEqual(Path(src_rec["image_path"]).read_bytes(), src_bytes)        # original untouched
        self.assertEqual((rec["description"], rec["seed"]), ("a fox in snow", 77))
        self.assertEqual(rec["settings"]["upscale"]["upscaler"], "4x-AnimeSharp")
        self.assertEqual(rec["settings"]["source_history_id"], src.history_id)
        data = Path(rec["image_path"]).read_bytes()
        self.assertIn(b"Upscaled: 4x-AnimeSharp x2", data)
        self.assertIn(b"Steps:", data)                                                # source parameters carried over
        bad = self.job({"kind": "upscale", "source_history_id": src.history_id, "upscaler": "Anime4K", "scale": 2})
        self.assertEqual(bad.state, "failed")
        self.assertIn("isn't installed", bad.error["message"])

    def test_upscale_refuses_absurd_sizes(self):
        from engine.jobs import queue
        src = self.gen()
        old = queue.UPSCALE_MAX_SIDE
        queue.UPSCALE_MAX_SIDE = 100
        try:
            j = self.job({"kind": "upscale", "source_history_id": src.history_id, "upscaler": "4x-AnimeSharp", "scale": 4})
        finally:
            queue.UPSCALE_MAX_SIDE = old
        self.assertEqual(j.state, "failed")
        self.assertIn("larger than Wumin allows", j.error["message"])

    def test_inpaint_keeps_the_source_saves_the_mask_and_sends_the_options(self):
        src = self.gen(overrides={"width": 64, "height": 64})
        src_rec = self.call("GET", f"/history/{src.history_id}")[1]
        w, h = src_rec["width"], src_rec["height"]
        mask = base64.b64encode(make_png(w, h, (255, 255, 255))).decode()
        j = self.job({"description": "a red scarf", "preset": "anima-quicktest", "assist": "off", "mode": "inpaint",
                      "source_history_id": src.history_id, "mask_b64": mask, "denoise": 0.75,
                      "inpaint_full_res": True, "mask_blur": 8})
        self.assertEqual(j.state, "completed", j.error)
        body = self.forge.posts("/sdapi/v1/img2img")[-1][2]
        self.assertEqual((body["inpaint_full_res"], body["mask_blur"], body["denoising_strength"]), (True, 8, 0.75))
        rec = self.call("GET", f"/history/{j.history_id}")[1]
        self.assertTrue(Path(rec["image_path"].replace(".png", ".mask.png")).exists())
        self.assertEqual(rec["settings"]["inpaint"], {"full_res": True, "mask_blur": 8, "area_mode": "marked area only",
                                                      "mode": "auto", "soft_inpainting": False, "padding": 32})
        self.assertEqual(rec["settings"]["source_history_id"], src.history_id)
        wrong = base64.b64encode(make_png(w + 8, h, (255, 255, 255))).decode()
        st, r = self.call("POST", "/jobs", {"description": "x", "mode": "inpaint", "source_history_id": src.history_id,
                                            "mask_b64": wrong, "preset": "anima-quicktest", "assist": "off"})
        bad = self.api.queue.wait(r["job"]["id"], 20)
        self.assertIn("Mask size must match", bad.error["message"])
        self.assertEqual(self.call("POST", "/jobs", {"description": "x", "mask_blur": 3})[0], 400)

    def test_inpaint_modes_reach_forge_and_the_record(self):
        """Stage 4.5: each mode changes what Forge is asked to do, and the image records which mode was used."""
        src = self.gen(overrides={"width": 64, "height": 64})
        src_rec = self.call("GET", f"/history/{src.history_id}")[1]
        mask = base64.b64encode(make_png(src_rec["width"], src_rec["height"], (255, 255, 255))).decode()
        seen = {}
        for m in ("precise", "soft", "regenerate"):
            j = self.job({"description": "a red scarf", "preset": "anima-quicktest", "assist": "off", "mode": "inpaint",
                          "source_history_id": src.history_id, "mask_b64": mask, "denoise": 0.6, "inpaint_mode": m})
            self.assertEqual(j.state, "completed", j.error)
            body = self.forge.posts("/sdapi/v1/img2img")[-1][2]
            seen[m] = (body["inpaint_full_res"], body["mask_blur"], "soft inpainting" in (body.get("alwayson_scripts") or {}))
            self.assertEqual(body["denoising_strength"], 0.6)          # the user's value is kept
            rec = self.call("GET", f"/history/{j.history_id}")[1]
            self.assertEqual(rec["settings"]["inpaint"]["mode"], m)
        self.assertEqual(seen["precise"], (True, 2, False))
        self.assertEqual(seen["soft"][1:], (12, True))
        self.assertEqual(seen["regenerate"], (False, 4, False))

    def test_automatic_area_uses_the_whole_picture_only_when_that_is_lossless(self):
        # 768 x 1344 is one of the model's own sizes: the whole picture is the context (measured to replace objects
        # far better); 700 x 500 would be resampled, so only the marked area is repainted and pasted back.
        for size, whole in (((768, 1344), True), ((700, 500), False)):
            src_png = make_png(*size)
            st, r = self.call("POST", "/history/import", {"png_b64": base64.b64encode(src_png).decode(), "original": {"name": "p.png"}})
            self.assertEqual(st, 200, r)
            mask = base64.b64encode(make_png(*size, (255, 255, 255))).decode()
            j = self.job({"description": "a jade tassel", "preset": "anima-quicktest", "assist": "off", "mode": "inpaint",
                          "source_history_id": r["item"]["id"], "mask_b64": mask, "denoise": 0.75, "inpaint_full_res": "auto"})
            self.assertEqual(j.state, "completed", j.error)
            body = self.forge.posts("/sdapi/v1/img2img")[-1][2]
            self.assertEqual(body["inpaint_full_res"], not whole, size)
            rec = self.call("GET", f"/history/{j.history_id}")[1]
            self.assertEqual(rec["settings"]["inpaint"]["area_mode"], "automatic: " + ("whole picture" if whole else "marked area only"))

    def test_big_sources_are_worked_on_at_the_models_size(self):
        from engine.jobs.generate import fit_working_size
        self.assertEqual(fit_working_size(4096, 4096, ANIMA, inpaint=True)[:2], (1024, 1024))
        w, h, note = fit_working_size(2048, 1152, ANIMA, inpaint=False)
        self.assertEqual((w % 64, h % 64), (0, 0))
        self.assertLess(abs(w / h - 2048 / 1152), 0.05)
        self.assertIn("result is this size", note)
        self.assertEqual(fit_working_size(832, 1216, ANIMA, inpaint=False), (832, 1216, None))


class PhaseDipTest(unittest.TestCase):
    def test_a_job_count_dip_between_units_is_not_a_new_group(self):
        from engine.jobs.phases import PhaseTracker
        tr = PhaseTracker(refine={"faces": True, "hands": True})
        seq = [(0, 1, 5, 30), (0, 1, 30, 30), (1, 3, 3, 13), (2, 3, 13, 13), (2, 2, 0, 13), (3, 4, 4, 13), (3, 4, 13, 13)]
        phases = [tr.update({"t": i, "job_no": no, "job_count": c, "step": s, "steps": n})["phase"] for i, (no, c, s, n) in enumerate(seq)]
        self.assertEqual(tr.summary()["groups"], [{"name": "faces", "areas": 2}, {"name": "hands", "areas": 1}])
        self.assertEqual(phases[-1], "hands")


if __name__ == "__main__":
    unittest.main()
