"""UI tests: the real Wumin frontend (app/dist) in a real browser, against the real engine API with fake Forge/LM Studio.

They run where Playwright, Chrome and a built frontend exist; elsewhere they are skipped.
The Tauri shell itself is covered by Rust unit tests and the live desktop check.
"""

import functools
import re
import http.server
import threading
import time
import unittest
from pathlib import Path

from tests.base import IsolatedTestCase
from tests.fakes import FakeForge, FakeLMStudio

DIST = Path(__file__).resolve().parents[2] / "app" / "dist"

try:
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except ImportError:  # pragma: no cover
    HAVE_PW = False


def _chrome():
    for p in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"):
        if Path(p).exists():
            return p
    return None


NEEDS = (HAVE_PW and _chrome() and (DIST / "index.html").exists(), "needs Playwright, Chrome and app/dist")


class UiHarness(IsolatedTestCase):
    """The app in Chrome against a real engine with fake Forge and LM Studio. No tests of its own."""
    COMPLETE_SETUP = True        # most tests start after setup and the tour (as an existing user)
    @classmethod
    def setUpClass(cls):
        handler = functools.partial(_Quiet, directory=str(DIST))
        cls.static = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.static.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=_chrome(), args=["--no-sandbox", "--disable-background-networking", "--disable-sync", "--no-first-run",
                                                                 "--disable-component-update", "--disable-domain-reliability"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.static.shutdown()
        cls.static.server_close()

    def setUp(self):
        super().setUp()
        self.forge = FakeForge(gen_seconds=2.5)
        self.lms = FakeLMStudio()
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": self.forge.port},
                                lmstudio={"url": self.lms.url})
        if self.COMPLETE_SETUP:
            from engine.setup import state
            state.complete()
            state.tutorial({"dismissed_at": 1.0})
        self.before_engine()
        from engine.api.server import EngineAPI
        from engine.api.service import EngineService
        self.api = EngineAPI(EngineService()).start()
        self.page = self.browser.new_page(viewport=self.VIEWPORT)
        # the app only ever talks to its own engine here; anything else (remote previews, fonts) is refused
        self.page.route(re.compile(r"^(?!https?://(127\.0\.0\.1|localhost)[:/]|data:|blob:).*"), lambda r: r.abort())
        self.console_errors = []
        self.page.on("pageerror", lambda e: self.console_errors.append(str(e)))

    def tearDown(self):
        self.page.close()
        self.api.stop()
        self.forge.close()
        self.lms.close()
        super().tearDown()
        self.assertEqual(self.console_errors, [], "uncaught errors in the page")

    VIEWPORT = {"width": 1440, "height": 900}

    def before_engine(self):
        pass

    def connected(self):
        """The one status line has stopped saying it's connecting: the live stream is up."""
        self.page.locator(".status").wait_for(timeout=10_000)
        self.page.wait_for_function("() => { const s = document.querySelector('.status'); return s && !/onnecting/.test(s.textContent) }",
                                    timeout=10_000)

    def to_create(self):
        self.connected()
        self.page.locator(".mainnav").get_by_role("button", name="Create").click()

    def open(self):
        a = self.api
        url = (f"http://127.0.0.1:{self.static.server_address[1]}/#engine={a.url}&token={a.token}&mt={a.media_token}")
        self.page.goto(url)
        self.page.locator(".home-greet h1").wait_for(timeout=10_000)       # Wumin opens on Home
        self.to_create()

    def generate(self, text="a red fox in fresh snow"):
        box = self.page.get_by_placeholder("Describe what you want generated")
        box.fill(text)
        self.page.get_by_role("button", name="Generate").click()


@unittest.skipUnless(*NEEDS)
class DesktopUiTests(UiHarness):

    def test_full_generation_loop(self):
        self.open()
        self.page.get_by_text("Your picture will appear here").wait_for()
        gen = self.page.get_by_role("button", name="Generate")
        self.assertTrue(gen.is_disabled(), "Generate must wait for a description")
        self.generate()
        self.page.get_by_text("Creating the image").wait_for(timeout=15_000)
        self.page.locator(".progress-card").get_by_text("Step ", exact=False).wait_for(timeout=10_000)   # real step counts
        img = self.page.locator(".result-wrap .zoom-image img")
        img.wait_for(timeout=20_000)
        self.page.wait_for_function("() => { const i = document.querySelector('.result-wrap .zoom-image img'); return i && i.naturalWidth > 0 }")
        self.page.locator(".recent .thumb img").first.wait_for()
        self.assertEqual(len(self.api.queue.list()), 1)

    def test_enter_alone_does_not_submit_but_ctrl_enter_does(self):
        self.open()
        box = self.page.get_by_placeholder("Describe what you want generated")
        box.fill("a quiet harbour")
        box.press("Enter")
        time.sleep(0.4)
        self.assertEqual(self.api.queue.list(), [])
        self.assertIn("\n", box.input_value())          # Enter is just a new line while typing
        box.press("Control+Enter")
        self.page.get_by_role("progressbar").wait_for(timeout=10_000)
        self.assertEqual(len(self.api.queue.list()), 1)

    def test_rapid_clicks_submit_once(self):
        self.open()
        self.page.get_by_placeholder("Describe what you want generated").fill("a lantern")
        btn = self.page.get_by_role("button", name="Generate")
        btn.click()
        for _ in range(5):
            try:
                btn.click(timeout=200, force=True)
            except Exception:  # noqa: BLE001 - disabled button: exactly what we want
                pass
        time.sleep(0.6)
        self.assertEqual(len(self.api.queue.list()), 1)

    def test_cancel_shows_stopping_then_stopped_and_keeps_no_image(self):
        self.forge.gen_seconds = 8
        self.open()
        self.generate("a long exposure of city lights")
        self.page.get_by_text("Creating the image").wait_for(timeout=15_000)
        self.page.get_by_role("button", name="Cancel").click()
        self.page.get_by_role("button", name="Stopping…").wait_for(timeout=2_000)
        self.page.get_by_text("Nothing was saved", exact=False).wait_for(timeout=20_000)
        job = self.api.queue.list()[0]
        self.assertEqual(job["state"], "cancelled")
        self.assertIsNone(self.api.svc.history.get(job["history_id"]).get("image_path"))
        self.assertEqual(self.page.locator(".recent .thumb").count(), 0)

    def test_websocket_drop_during_job_recovers(self):
        self.forge.gen_seconds = 5
        self.open()
        self.generate("a koi pond")
        self.page.get_by_text("Creating the image").wait_for(timeout=15_000)
        with self.api._ws_lock:                       # the engine drops every WebSocket
            for q in list(self.api._ws_clients):
                q.put(None)
        self.page.get_by_text("Reconnecting", exact=False).wait_for(timeout=5_000)
        self.connected()
        self.page.locator(".result-wrap .zoom-image img").wait_for(timeout=20_000)

    def test_boot_screen_explains_missing_engine(self):
        self.page.goto(f"http://127.0.0.1:{self.static.server_address[1]}/")
        self.page.get_by_text("Wumin couldn't get ready").wait_for(timeout=5_000)
        self.page.get_by_text("Show details").click()
        self.page.get_by_text("engine_missing", exact=False).wait_for()

    def test_lora_picker_falls_back_to_swatches_without_previews(self):
        """Phase 3: no Civitai preview (here: no network) shows the LoRA's swatch, never a broken image."""
        self.open()
        self.page.get_by_role("button", name="Browse LoRAs").click()
        self.page.locator(".lora-card .lc-image").first.wait_for()
        # every card shows something deliberate at once: its swatch, or its picture once loaded; never a broken image
        ok = self.page.evaluate("""() => [...document.querySelectorAll('.lora-card .lc-image')].every(c =>
            c.querySelector('.swatch') || c.querySelector('img.shown'))""")
        self.assertTrue(ok)
        # the visible cards (images further down load lazily) settle on their swatch once Civitai can't be reached
        self.page.wait_for_function("""() => [...document.querySelectorAll('.lora-card .lc-image')].slice(0, 4)
            .every(c => !c.querySelector('img') && c.querySelector('.swatch'))""", timeout=30_000)

    def test_failed_generation_is_explained_not_marked_done(self):
        from engine.config import store
        store.duplicate_preset("anima-default", "deleted-since", "Deleted since")
        self.open()
        # a preset that existed when the page loaded but was deleted since (another window): the engine refuses
        # the job, the UI explains it calmly (set before the page's scripts run: on reload the app saves its draft)
        self.page.add_init_script("""localStorage.setItem('wumin.draft.v1', JSON.stringify({prompt: 'x', preset: 'deleted-since'}))""")
        self.page.reload()
        self.to_create()
        store.delete_preset("deleted-since")
        self.page.get_by_role("button", name="Generate").click()
        self.page.get_by_text("couldn't be finished", exact=False).wait_for(timeout=15_000)
        self.assertEqual(self.api.queue.list()[0]["state"], "failed")
        self.assertEqual(self.page.locator(".result-wrap .zoom-image img").count(), 0)

    def test_a_preset_gone_before_start_is_replaced(self):
        # final milestone: an older draft naming a preset an update removed failed every picture in the installed app
        self.open()
        self.page.add_init_script("""localStorage.setItem('wumin.draft.v1', JSON.stringify({prompt: 'x', preset: 'anima-quicktest-gone'}))""")
        self.page.reload()
        self.to_create()
        self.page.wait_for_function("""() => JSON.parse(localStorage.getItem('wumin.draft.v1') || '{}').preset === 'anima-default'""",
                                    timeout=15_000)

    # ---------------------------------------------------------------- Stage 2: the creative workspace
    def last_request(self):
        return self.api.queue.list()[0]["request"]

    def wait_done(self, n=1, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            jobs = self.api.queue.list()
            if len(jobs) >= n and all(j["state"] in ("completed", "failed", "cancelled") for j in jobs):
                return jobs
            time.sleep(0.2)
        raise AssertionError(f"jobs not finished: {self.api.queue.list()}")

    def test_no_lora_is_used_until_chosen_then_weight_and_toggle_reach_the_engine(self):
        self.forge.gen_seconds = 0.4
        self.open()
        self.generate("a lone samurai")
        self.wait_done(1)
        self.assertEqual(self.last_request()["overrides"]["loras"], [])
        self.page.get_by_role("button", name="Add", exact=True).click()
        self.page.locator(".lora-card", has_text="Wideshot - Anima").click()
        self.page.locator(".lora-card", has_text="Retro game art (pixel, 8-bit)").click()
        self.page.get_by_role("button", name="Done").click()
        rows = self.page.locator(".lora-row")
        self.assertEqual(rows.count(), 2)
        num = rows.first.locator("input.num")
        num.fill("0.45")
        num.press("Enter")
        rows.nth(1).get_by_role("switch").click()                  # second one off: kept in the list, not sent
        self.page.get_by_role("button", name="Generate").click()
        self.wait_done(2)
        self.assertEqual(self.last_request()["overrides"]["loras"], [{"id": "wide_shot-anima", "weight": 0.45}])
        self.assertIn("<lora:wide_shot-anima:0.45>", self.forge.posts("/sdapi/v1/txt2img")[-1][2]["prompt"])

    def test_assistant_suggestion_needs_approval(self):
        self.forge.gen_seconds = 0.4
        self.open()
        self.generate("a tiny swordswoman on a cliff, wide shot of the vast valley")
        self.wait_done(1)
        sug = self.page.locator(".suggestion")
        sug.first.wait_for(timeout=10_000)
        self.assertEqual(self.page.locator(".lora-row").count(), 0)       # nothing applied on its own
        sug.first.get_by_role("button", name="Add at", exact=False).click()
        self.assertEqual(self.page.locator(".lora-row").count(), 1)

    def test_dynamic_face_and_hands_and_batch(self):
        self.forge.gen_seconds = 0.3
        (self.forge_dir / "extensions" / "ADetailer-Neo").mkdir(parents=True)
        (self.forge_dir / "models" / "adetailer").mkdir(parents=True)
        (self.forge_dir / "models" / "adetailer" / "face_yolov8n.pt").write_bytes(b"f")
        self.open()
        self.page.get_by_text("Improve faces").wait_for()
        self.assertTrue(self.page.locator(".check", has_text="Improve hands").locator("input").is_disabled())
        self.page.get_by_placeholder("Describe what you want generated").fill("a monk leaping across rooftops")
        self.page.get_by_role("button", name="Dynamic").click()
        self.page.get_by_text("Improve faces").click()
        self.page.get_by_role("button", name="More images").click()
        self.page.get_by_role("button", name="Generate 2").click()
        jobs = self.wait_done(2)
        self.assertTrue(all(j["state"] == "completed" for j in jobs), jobs)
        for j in jobs:
            self.assertTrue(j["request"]["dynamic"])
            self.assertEqual(j["request"]["refine"], {"faces": True, "hands": False})
        body = self.forge.posts("/sdapi/v1/txt2img")[-1][2]
        self.assertIn("dynamic pose", body["prompt"])
        self.assertEqual(body["alwayson_scripts"]["adetailer"]["args"][2]["ad_model"], "face_yolov8n.pt")

    def test_draft_survives_view_switches_and_dialogs(self):
        self.open()
        box = self.page.get_by_placeholder("Describe what you want generated")
        box.fill("ink-wash mountains")
        self.page.get_by_role("button", name="Gallery").click()
        self.page.get_by_role("heading", name="Gallery").wait_for()
        self.page.get_by_role("button", name="Settings").click()
        self.page.keyboard.press("Escape")
        self.page.get_by_role("button", name="Create", exact=True).click()
        self.assertEqual(box.input_value(), "ink-wash mountains")
        self.page.reload()                                              # and an app restart
        self.to_create()
        self.assertEqual(self.page.get_by_placeholder("Describe what you want generated").input_value(), "ink-wash mountains")

    def test_gallery_reuse_settings_and_viewer_navigation(self):
        self.forge.gen_seconds = 0.3
        self.open()
        self.page.get_by_role("button", name="Sampling").click()
        steps = self.page.locator(".nslider", has_text="Steps").locator("input.num")
        steps.fill("18")
        steps.press("Enter")
        self.generate("a red fox")
        self.wait_done(1)
        steps.fill("22")
        steps.press("Enter")
        self.generate("a blue heron")
        self.wait_done(2)
        self.page.get_by_role("button", name="Gallery").click()
        tiles = self.page.locator(".tile")
        tiles.nth(1).wait_for()
        self.assertEqual(tiles.count(), 2)
        tiles.nth(1).click()                                            # the older image: the fox
        self.page.locator(".gallery-side").get_by_text("a red fox").wait_for()
        tiles.nth(1).dblclick()
        viewer = self.page.locator(".viewer")
        viewer.wait_for()
        self.page.keyboard.press("ArrowLeft")
        viewer.get_by_text("a blue heron").wait_for()
        self.page.keyboard.press("ArrowRight")
        viewer.get_by_text("a red fox").wait_for()
        viewer.get_by_role("button", name="Reuse all settings").click()
        self.page.get_by_placeholder("Describe what you want generated").wait_for()
        self.assertEqual(self.page.get_by_placeholder("Describe what you want generated").input_value(), "a red fox")
        self.assertEqual(steps.input_value(), "18")
        fox_seed = self.api.svc.history.list(5)[1]["seed"]
        self.page.get_by_role("button", name="Generate").click()
        self.wait_done(3)
        self.assertEqual(self.last_request()["overrides"]["seed"], fox_seed)

    def test_lora_detail_opens_on_double_click_and_closes_with_escape(self):
        self.open()
        self.page.get_by_role("button", name="Add", exact=True).click()
        self.page.locator(".lora-card", has_text="Wideshot - Anima").click()
        self.page.keyboard.press("Escape")
        self.page.locator(".lora-row").dblclick()
        d = self.page.locator(".lora-detail")
        d.wait_for()
        d.get_by_text("Made for Anima", exact=False).wait_for()
        d.get_by_role("button", name="Strong 1.20").click()
        self.page.keyboard.press("Escape")
        d.wait_for(state="detached")
        self.assertEqual(self.page.locator(".lora-row input.num").input_value(), "1.20")


    # ---------------------------------------------------------------- Stage 3
    def test_negative_prompt_default_is_sent_verbatim_and_can_be_restored(self):
        self.forge.gen_seconds = 0.3
        self.open()
        self.page.get_by_role("button", name="Things to avoid").click()
        neg = self.page.locator("textarea.neg")
        self.assertTrue(neg.input_value().startswith("worst quality, low quality, score_1, score_2, score_3"))
        neg.fill("(blurry:1.3), text")
        self.generate("a lantern")
        self.wait_done(1)
        # The user's text goes first, verbatim; Safe mode (the default) only appends the model's safe terms after it.
        self.assertEqual(self.forge.posts("/sdapi/v1/txt2img")[-1][2]["negative_prompt"],
                         "(blurry:1.3), text, nsfw, explicit, nude, nipples, sex")
        self.page.get_by_role("button", name="Restore default").click()
        self.assertTrue(neg.input_value().startswith("worst quality"))

    def test_image_zooms_with_the_wheel_and_fits_again(self):
        self.forge.gen_seconds = 0.3
        self.open()
        self.generate("a lantern")
        self.wait_done(1)
        z = self.page.locator(".result-wrap .zoom-image")
        z.wait_for()
        self.page.wait_for_function("document.querySelector('.zoom-pct') && document.querySelector('.zoom-pct').textContent.endsWith('%')")
        before = self.page.locator(".zoom-pct").inner_text()
        box = z.bounding_box()
        self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        for _ in range(3):
            self.page.mouse.wheel(0, -300)
        self.page.wait_for_timeout(200)
        after = self.page.locator(".zoom-pct").inner_text()
        self.assertGreater(int(after.rstrip("%")), int(before.rstrip("%")))
        scroll_before = self.page.evaluate("document.querySelector('.create-scroll').scrollTop")
        self.page.get_by_role("button", name="Fit").click()
        self.assertEqual(self.page.locator(".zoom-pct").inner_text(), before)
        self.assertEqual(self.page.evaluate("document.querySelector('.create-scroll').scrollTop"), scroll_before)

    def test_inpaint_sends_a_mask_of_the_images_size_and_keeps_the_original(self):
        import base64 as b64
        from engine.storage.png import verify_png
        self.forge.gen_seconds = 0.3
        self.open()
        self.generate("a lantern")
        self.wait_done(1)
        src = self.api.svc.history.list(1)[0]
        src_bytes = Path(src["image_path"]).read_bytes()
        self.page.locator(".result-wrap").hover()
        self.page.get_by_role("button", name="Fix an area").first.click()
        repaint = self.page.get_by_role("button", name="Repaint marked area")
        self.assertTrue(repaint.is_disabled())                     # nothing painted yet
        c = self.page.locator(".inpaint-fit canvas")
        c.wait_for()
        cb = c.bounding_box()
        self.page.mouse.move(cb["x"] + cb["width"] * 0.25, cb["y"] + cb["height"] * 0.25)
        self.page.mouse.down()
        self.page.mouse.move(cb["x"] + cb["width"] * 0.5, cb["y"] + cb["height"] * 0.4, steps=6)
        self.page.mouse.up()
        self.page.keyboard.press("Control+z")                      # undo, then redo
        self.assertTrue(repaint.is_disabled())
        self.page.keyboard.press("Control+y")
        self.page.locator(".inpaint-side textarea").fill("a glowing paper lantern")
        repaint.click()
        jobs = self.wait_done(2)
        self.assertEqual(jobs[0]["state"], "completed", jobs[0])
        req = jobs[0]["request"]
        self.assertEqual((req["mode"], req["source_history_id"], req["assist"]), ("inpaint", src["id"], "off"))
        mask = b64.b64decode(req["mask_b64"])
        mc, sc = verify_png(mask), verify_png(src_bytes)
        self.assertEqual((mc["width"], mc["height"]), (sc["width"], sc["height"]))
        self.assertEqual(Path(src["image_path"]).read_bytes(), src_bytes)
        self.assertEqual(len(self.forge.posts("/sdapi/v1/img2img")), 1)

    def test_upscale_from_the_gallery_makes_a_new_image(self):
        self.forge.gen_seconds = 0.3
        self.open()
        self.generate("a lantern")
        self.wait_done(1)
        self.page.get_by_role("button", name="Gallery").click()
        self.page.locator(".gallery-side").get_by_role("button", name="Upscale").click()
        dlg = self.page.locator(".dialog")
        dlg.get_by_text("4x-AnimeSharp").first.wait_for()
        dlg.get_by_role("button", name="3×").click()
        dlg.get_by_role("button", name="Upscale to", exact=False).click()
        jobs = self.wait_done(2)
        self.assertEqual((jobs[0]["kind"], jobs[0]["state"]), ("upscale", "completed"))
        self.assertEqual(jobs[0]["request"]["scale"], 3)
        self.assertEqual(len(self.api.svc.history.list(10, status="done")), 2)


    # ---------------------------------------------------------------- Stage 4
    def test_drop_files_install_and_see_them_in_the_library(self):
        from tests.test_stage4 import SDXL_CKPT, SDXL_LORA, st_bytes
        drop = self.tmp / "dropped"
        drop.mkdir()
        (drop / "ink style.safetensors").write_bytes(st_bytes(SDXL_LORA))
        (drop / "my model.safetensors").write_bytes(st_bytes(SDXL_CKPT))
        (drop / "notes.txt").write_text("x")
        self.open()
        self.page.evaluate("p => window.__wuminDrop(p, 'lora')", [str(drop / n) for n in ("ink style.safetensors", "my model.safetensors", "notes.txt")])
        dlg = self.page.locator(".install-dialog")
        dlg.get_by_text("isn't a model format", exact=False).wait_for(timeout=10_000)
        self.assertTrue(dlg.get_by_text("it goes to the right folder", exact=False).is_visible())   # dropped on LoRAs, but it's a model
        dlg.get_by_role("button", name="Install 2").click()
        self.page.locator(".lib-downloads").get_by_text("Installed", exact=True).first.wait_for(timeout=15_000)
        self.page.wait_for_function("document.querySelectorAll('.dl[data-state=completed]').length === 2", timeout=15_000)
        self.assertTrue((self.forge_dir / "models" / "Lora" / "ink style.safetensors").exists())
        self.assertTrue((self.forge_dir / "models" / "Stable-diffusion" / "my model.safetensors").exists())
        self.assertTrue((drop / "ink style.safetensors").exists())                          # originals kept
        self.page.get_by_role("button", name="Models", exact=True).click()
        row = self.page.locator(".lib-row", has_text="my model")
        row.get_by_text("Ready").wait_for(timeout=10_000)
        row.get_by_role("button", name="Use this model").click()
        self.page.get_by_text("its own default settings were loaded", exact=False).wait_for(timeout=10_000)
        self.page.get_by_role("button", name="Library").click()
        self.page.get_by_role("button", name="LoRAs", exact=True).click()
        self.page.locator(".lib-row", has_text="ink style").wait_for(timeout=10_000)
        # installing never switches a LoRA on
        self.assertEqual(self.page.evaluate("JSON.parse(localStorage.getItem('wumin.draft.v1') || '{}').loras || []"), [])

    def test_import_a_picture_use_it_and_delete_it(self):
        from tests.fakes import make_png
        pic = self.tmp / "holiday.png"
        pic.write_bytes(make_png(320, 200))
        before = pic.read_bytes()
        self.open()
        self.page.get_by_role("button", name="Gallery").click()
        with self.page.expect_file_chooser() as fc:
            self.page.get_by_role("button", name="Import picture").click()
        fc.value.set_files(str(pic))
        self.page.locator(".dialog").get_by_text("320 × 200").wait_for(timeout=10_000)
        self.page.locator(".dialog").get_by_role("button", name="Import", exact=True).click()
        self.page.locator(".tile .tile-tag", has_text="Imported").wait_for(timeout=10_000)
        self.assertEqual(pic.read_bytes(), before)
        item = self.api.svc.history.list(5)[0]
        self.assertEqual(item["kind"], "import")
        self.page.locator(".gallery-side").get_by_role("button", name="Use as reference").click()
        self.page.locator(".card.reference").get_by_text("Imported picture", exact=False).wait_for(timeout=10_000)
        self.page.get_by_role("button", name="Gallery").click()
        self.page.locator(".gallery-side").get_by_role("button", name="Delete").click()
        self.page.locator(".dialog").get_by_text("Your original file on your computer isn't touched").wait_for()
        self.page.locator(".dialog").get_by_role("button", name="Delete", exact=True).click()
        self.page.get_by_text("Your pictures will live here", exact=False).wait_for(timeout=10_000)
        self.assertFalse(Path(item["image_path"]).exists())
        self.assertEqual(self.page.locator(".card.reference").count(), 0)                    # no longer the reference
        self.assertTrue(pic.exists())

    def test_community_post_gives_prompt_seed_and_what_it_used(self):
        import json as _json
        from unittest import mock
        fx = _json.loads((Path(__file__).resolve().parents[1] / "data" / "stage4" / "civitai_images_wai.json").read_text())["json"]
        fx["items"][0]["meta"]["civitaiResources"] = [{"type": "lora", "weight": 0.65, "modelVersionId": 555}]
        model = {"provider": "civitai", "id": "827184", "name": "WAI", "type": "checkpoint", "creator": "x", "tags": [],
                 "architecture": "illustrious", "cover": None, "url": "u", "_hashes": [],
                 "versions": [{"id": "2883731", "name": "v17", "base_model": "Illustrious", "architecture": "illustrious",
                               "trained_words": [], "description": "", "files": [], "images": [], "hidden_images": 0}]}
        lora = {"id": "555", "name": "v1", "model_id": "9", "model_name": "Ink Wash LoRA", "type": "lora", "architecture": "illustrious",
                "trained_words": ["inkwash"], "files": [{"id": 1, "name": "ink.safetensors", "bytes": 1000, "format": "safetensors",
                                                         "primary": True, "sha256": "c" * 64, "download_url": "https://civitai.com/api/download/models/555"}]}
        from engine.providers import civitai as civ
        real_images = civ.Civitai.images
        with mock.patch.object(civ.Civitai, "model", lambda self_, mid: _json.loads(_json.dumps(model))), \
             mock.patch.object(civ.Civitai, "version", lambda self_, vid, real_names=True: lora), \
             mock.patch.object(civ.Civitai, "_get", lambda self_, path, params=None, what="": fx), \
             mock.patch.object(civ.Civitai, "images", lambda self_, vid, **kw: real_images(self_, vid, **kw)):
            self.open()
            self.page.get_by_role("button", name="Library").click()
            self.page.get_by_role("button", name="Discover").click()
            box = self.page.get_by_placeholder("Search by name, or paste a Civitai / Hugging Face link")
            box.fill("https://civitai.red/models/827184")
            self.page.get_by_role("button", name="Open link").click()
            self.page.locator(".c-thumb").first.click()
            post = self.page.locator(".post-dialog")
            post.get_by_text("424011486").wait_for(timeout=10_000)
            res = post.locator(".pd-res li", has_text="Ink Wash LoRA")
            res.get_by_text("weight 0.65", exact=False).wait_for(timeout=10_000)
            self.assertTrue(res.get_by_role("button", name="Download…").is_visible())
            post.get_by_role("button", name="Use prompt & settings").click()
            self.page.get_by_text("Model and LoRAs weren't changed", exact=False).wait_for(timeout=5_000)
        self.page.wait_for_function("(JSON.parse(localStorage.getItem('wumin.draft.v1') || '{}').prompt || '').startsWith('1girl')", timeout=5_000)
        d = self.page.evaluate("JSON.parse(localStorage.getItem('wumin.draft.v1') || '{}')")
        self.assertTrue(d["prompt"].startswith("1girl, hatsune miku"))
        self.assertEqual((d["seed"], d["steps"], d["width"], d["height"]), (424011486, 30, 1024, 1344))
        self.assertEqual(d["loras"], [])                                    # someone else's LoRAs are never switched on


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass
