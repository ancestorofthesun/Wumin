"""Phase 3 UI: setup (onboarding) in the real frontend, for an existing installation and for a clean computer."""

import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.ui.test_desktop_ui import NEEDS, UiHarness

GIB = 1024**3


def make_neo(root: Path) -> None:
    (root / "modules_forge").mkdir(parents=True, exist_ok=True)
    (root / "launch.py").write_text("# fake\n")
    (root / "pyproject.toml").write_text('[project]\nname = "ForgeNeo"\n')
    py = root / "venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("")
    for d in ("Stable-diffusion", "Lora", "VAE", "text_encoder"):
        (root / "models" / d).mkdir(parents=True, exist_ok=True)


class SetupHarness(UiHarness):
    COMPLETE_SETUP = False
    LM_INSTALLED = True

    def before_engine(self):
        if os.environ.get("ONBOARDING_THEME") == "light":       # screenshots of the Paper theme
            self.write_app_settings(ui={"theme": "light"})
        self.lm_info = {"app_installed": self.LM_INSTALLED, "cli": "lms" if self.LM_INSTALLED else None,
                        "cli_version": "0.4.29", "home_exists": self.LM_INSTALLED}
        self._sp = [mock.patch("engine.lmstudio.install.app_info", side_effect=lambda: dict(self.lm_info)),
                    mock.patch("engine.forge.install.COMMON_ROOTS", []),
                    mock.patch("engine.api.service.EngineService.hardware",
                               return_value={"vram_bytes": 8 * GIB, "ram_bytes": 32 * GIB, "gpu": "RTX 4060"})]
        for p in self._sp:
            p.start()

    def tearDown(self):
        from engine.util import credentials
        credentials.set("civitai", "")          # the key store is shared by all tests: leave it empty
        super().tearDown()
        for p in self._sp:
            p.stop()

    def load(self):
        a = self.api
        self.page.goto(f"http://127.0.0.1:{self.static.server_address[1]}/#engine={a.url}&token={a.token}&mt={a.media_token}")

    def rail(self, title):
        return self.page.locator(".ob-step", has_text=title)

    def shot(self, name):
        out = os.environ.get("ONBOARDING_SHOTS")
        if out:
            Path(out).mkdir(parents=True, exist_ok=True)
            time.sleep(0.45)                       # let the opening fade finish
            self.page.screenshot(path=str(Path(out) / f"{name}.png"))


@unittest.skipUnless(*NEEDS)
class ExistingInstallTests(SetupHarness):
    """The developer's situation: Forge Neo, LM Studio with a model and the starter models are already there."""

    def before_engine(self):
        super().before_engine()
        make_neo(self.forge_dir)
        m = self.forge_dir / "models"
        for d, f in (("Stable-diffusion", "anima-base-v1.0.safetensors"), ("text_encoder", "qwen_3_06b_base.safetensors"),
                     ("VAE", "qwen_image_vae.safetensors")):
            (m / d / f).write_bytes(b"x")

    def test_everything_found_then_finish_and_remembered(self):
        self.load()
        self.page.get_by_role("heading", name="Welcome to Wumin").wait_for(timeout=15_000)
        self.page.locator(".ob-glance").get_by_text("Already here").first.wait_for()
        self.shot("01-welcome-existing")
        # Civitai has no key, so not everything is here: the welcome offers the remaining steps
        self.page.get_by_role("button", name="Set up the remaining").click()
        self.page.get_by_role("heading", name="Civitai").wait_for()
        self.assertIn("Optional", self.page.locator(".ob-kicker").inner_text())
        self.page.get_by_role("button", name="Skip for now").click()
        # every other step is ready already, so there is nothing more to click through
        self.page.get_by_role("heading", name="Ready to paint").wait_for(timeout=10_000)
        self.shot("02-finish")
        self.page.get_by_role("button", name="I'll explore on my own").click()
        self.page.locator(".onboarding").wait_for(state="detached")
        self.page.locator(".home-greet h1").wait_for()
        from engine.setup import state
        d = state.load()
        self.assertIsNotNone(d["completed_at"])
        self.assertEqual(d["steps"]["civitai"]["status"], "skipped")
        self.assertEqual(d["steps"]["forge"]["status"], "done")        # what works was recorded at the end
        self.assertIsNotNone(d["tutorial"]["dismissed_at"])
        # a restart of the app: no setup again
        self.page.reload()
        self.page.locator(".home-greet h1").wait_for(timeout=15_000)
        time.sleep(1.0)
        self.assertEqual(self.page.locator(".onboarding").count(), 0)

    def tour_at(self, n, title):
        card = self.page.locator(".tour-card")
        card.get_by_text(f"{n} of 9").wait_for(timeout=20_000)
        card.get_by_role("heading", name=title).wait_for()
        return card

    def test_tour_waits_for_next_and_takes_the_user_to_each_place(self):
        from engine.setup import state
        self.load()
        self.page.get_by_role("button", name="Set up the remaining").click()
        self.page.get_by_role("button", name="Skip for now").click()
        self.page.get_by_role("button", name="Show me how to make a picture").click()
        self.tour_at(1, "Start with a style")
        self.page.locator(".tour-spot").wait_for()
        self.shot("20-tour-style")
        card = self.page.locator(".tour-card")

        def next_():
            card.get_by_role("button", name="Next").click()

        def stays(n, title):
            time.sleep(1.2)                                    # longer than any old auto-advance delay
            self.tour_at(n, title)
        # 1: pick a style in the real picker: the step says it's done but waits for Next
        self.page.locator(".create-view [data-tour=style]").click()
        self.page.locator(".popover").get_by_text("Anima quick test").click()
        card.get_by_text("Done. Choose Next when you're ready.").wait_for()
        stays(1, "Start with a style")
        next_()
        self.tour_at(2, "Describe your picture")
        self.page.get_by_placeholder("Describe what you want generated").fill("a fox asleep under a paper lantern")
        stays(2, "Describe your picture")
        next_()
        self.tour_at(3, "Choose a shape")
        self.shot("21-tour-shape")
        self.page.locator("[data-tour=shape-create] button").nth(1).click()
        stays(3, "Choose a shape")
        next_()
        self.tour_at(4, "Extra controls, when you want them")
        next_()
        self.tour_at(5, "Make the picture")
        self.page.get_by_role("button", name="Generate").click()
        card.get_by_text("Painting…", exact=False).wait_for(timeout=15_000)
        self.shot("22-tour-painting")
        card.get_by_text("Done. Choose Next when you're ready.").wait_for(timeout=30_000)   # the picture was saved
        stays(5, "Make the picture")
        # Next takes the user to Gallery, then Library, and back to Create for the style step
        next_()
        self.tour_at(6, "Every picture is kept")
        self.page.locator(".mainnav button[aria-current=page]", has_text="Gallery").wait_for(timeout=5_000)
        next_()
        self.tour_at(7, "Models and LoRAs live in Library")
        self.page.locator("[data-tour=library-tabs]").wait_for(timeout=5_000)
        next_()
        self.tour_at(8, "Make a style your own")
        self.page.locator(".create-view [data-tour=style]").wait_for(timeout=5_000)
        self.shot("23-tour-own-style")
        # Back goes back to Library
        card.get_by_role("button", name="Back").click()
        self.tour_at(7, "Models and LoRAs live in Library")
        self.page.locator("[data-tour=library-tabs]").wait_for(timeout=5_000)
        next_()
        self.tour_at(8, "Make a style your own")
        next_()
        self.tour_at(9, "Settings")
        # opening Settings by itself doesn't end the tour; "Open Settings" in the card does, and opens it
        card.get_by_role("button", name="Open Settings").click()
        self.page.locator(".tour-card").wait_for(state="detached", timeout=10_000)
        self.page.locator(".settings-nav").wait_for(timeout=5_000)
        time.sleep(0.5)
        self.assertIsNotNone(state.load()["tutorial"]["completed_at"])
        # revisit from Settings
        self.page.locator(".settings-nav").get_by_role("button", name="Setup and tour").click()
        self.page.get_by_role("button", name="Start the tour").click()
        self.tour_at(1, "Start with a style")
        self.page.locator(".tour-card").get_by_role("button", name="Leave the tour").click()
        self.page.locator(".tour-card").wait_for(state="detached")
        time.sleep(0.4)
        self.assertIsNotNone(state.load()["tutorial"]["dismissed_at"])

    def test_broken_part_offers_only_that_repair(self):
        from engine.setup import state
        state.mark("forge", "done")
        state.complete()
        state.tutorial({"dismissed_at": 1.0})
        self.load()
        self.page.locator(".home-greet h1").wait_for(timeout=15_000)
        import shutil
        shutil.rmtree(self.forge_dir / "venv")                     # Forge's environment disappears
        self.api.svc._forge_path = None
        self.page.reload()
        notice = self.page.locator(".setup-notice")
        notice.wait_for(timeout=15_000)
        notice.click()
        self.page.get_by_role("heading", name="Image engine").wait_for()
        self.assertEqual(self.page.locator(".ob-step").count(), 1)  # only the broken step, not the whole setup
        self.assertIn("hasn't finished setting itself up", self.page.locator(".ob-state").inner_text())
        self.shot("05-repair")
        make_neo(self.forge_dir)
        self.api.svc._forge_path = None
        self.page.get_by_role("heading", name="Image engine").wait_for()
        self.page.locator(".ob-state.ok").wait_for(timeout=15_000)  # noticed by the periodic check
        self.page.get_by_role("button", name="Done").click()
        self.page.get_by_role("heading", name="All fixed").wait_for()


@unittest.skipUnless(*NEEDS)
class CleanComputerTests(SetupHarness):
    """Nothing installed: no Forge, no LM Studio, no key, no models."""
    LM_INSTALLED = False

    def before_engine(self):
        super().before_engine()
        import shutil
        shutil.rmtree(self.forge_dir)
        self.write_app_settings(forge={"path": None})
        self._sp.append(mock.patch("engine.forge.install.home", return_value=self.tmp / "nohome"))
        self._sp[-1].start()

    def test_install_forge_with_progress_then_lm_studio_guide(self):
        self.load()
        self.page.get_by_role("heading", name="Welcome to Wumin").wait_for(timeout=15_000)
        self.page.get_by_role("button", name="Start setting up").click()
        self.page.get_by_role("heading", name="Image engine").wait_for()
        self.page.get_by_text("Forge Neo isn't installed yet.").wait_for()
        target = self.tmp / "AI" / "forge-neo"
        field = self.page.get_by_label("Install into")
        field.fill(str(target))
        btn = self.page.get_by_role("button", name="Install Forge Neo")
        self.page.wait_for_function("() => [...document.querySelectorAll('button')].some(b => b.textContent === 'Install Forge Neo' && !b.disabled)")
        self.shot("10-clean-forge")
        # stand-in tools: each phase takes a moment so the progress can be seen
        inst = self.api.forge_installer

        def fake_run(args, *, cwd, env, timeout, on_line):
            time.sleep(0.6)
            on_line("Collecting torch==2.13.0")
            if "clone" in args:
                make_neo(Path(args[-1]))
                import shutil
                shutil.rmtree(Path(args[-1]) / "venv")
            if "venv" in args:
                make_neo(Path(cwd))
            return 0
        inst._run_cmd = fake_run
        inst._which = lambda n: f"/usr/bin/{n}"
        inst._phase_verify = lambda t: self.api.svc.update_app_settings({"forge": {"path": str(t)}})
        inst._phase_adetailer = lambda t: time.sleep(0.6)       # its own tests are in tests/test_setup.py
        btn.click()
        self.page.locator(".install-progress .ob-phases li.current").wait_for(timeout=10_000)
        self.shot("11-installing")
        self.page.get_by_text("Forge Neo is installed, started once and answered").wait_for(timeout=20_000)
        self.page.locator(".ob-state.ok").wait_for(timeout=15_000)
        self.shot("12-installed")
        self.page.get_by_role("button", name="Continue").click()
        # LM Studio: the guide, then noticing it once installed
        self.page.get_by_role("heading", name="LM Studio").wait_for()
        self.page.get_by_text("Download LM Studio for Windows", exact=False).wait_for()
        self.shot("13-lmstudio-guide")
        self.lm_info.update(app_installed=True, cli="lms", home_exists=True)
        self.page.get_by_role("button", name="Check now").click()
        self.page.get_by_text("LM Studio is installed", exact=False).first.wait_for(timeout=10_000)

    def test_failed_key_is_not_reported_as_working(self):
        from engine.setup import state
        state.mark("forge", "skipped")
        self.load()
        self.page.locator(".onboarding .ob-step").first.wait_for(timeout=15_000)
        self.rail("Civitai").click()
        self.page.get_by_label("Civitai API key").fill("0123456789abcdef0123")
        with mock.patch("engine.providers.http.get_json", side_effect=__import__("engine.errors", fromlist=["ProviderError"]).ProviderError(
                "Civitai didn't accept that key.", details={"provider": "civitai", "reason": "auth_failed"})):
            self.page.get_by_role("button", name="Save and check").click()
            self.page.get_by_text("Civitai didn't accept that key.").first.wait_for(timeout=10_000)
        self.shot("14-civitai-bad-key")
        self.assertNotEqual(state.load()["steps"].get("civitai", {}).get("status"), "done")
        self.assertEqual(self.page.locator(".ob-state.ok").count(), 0)
        # the key itself never reaches the page again
        self.assertNotIn("0123456789abcdef0123", self.page.content())

    def test_models_wait_for_forge_and_layout_fits_small_window(self):
        self.page.set_viewport_size({"width": 1024, "height": 700})
        self.load()
        self.page.get_by_role("heading", name="Welcome to Wumin").wait_for(timeout=15_000)
        self.rail("Starter models").click()
        self.page.get_by_text("Set up Forge Neo first", exact=False).first.wait_for()
        overflow = self.page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
        self.assertFalse(overflow)
        self.shot("15-small-window")


if __name__ == "__main__":
    unittest.main()
