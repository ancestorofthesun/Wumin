"""UI: Show in folder and Delete on installed models and LoRAs; Delete asks first and the list updates."""

import unittest

from tests.ui.test_desktop_ui import NEEDS, UiHarness


@unittest.skipUnless(*NEEDS)
class LibraryFileUiTests(UiHarness):
    def before_engine(self):
        sd = self.forge_dir / "models" / "Stable-diffusion"
        sd.mkdir(parents=True, exist_ok=True)
        self.model = sd / "extra-model.safetensors"
        self.model.write_bytes(b"x" * 2048)

    def test_delete_a_model_after_confirming(self):
        self.open()
        self.page.locator(".mainnav").get_by_role("button", name="Library").click()
        row = self.page.locator(".lib-row", has_text="extra-model")
        row.wait_for(timeout=10_000)
        self.assertTrue(row.get_by_role("button", name="Show in folder").is_visible())
        row.get_by_role("button", name="Delete").click()
        dialog = self.page.get_by_role("dialog")
        dialog.get_by_text("extra-model.safetensors").wait_for()
        dialog.get_by_role("button", name="Keep it").click()           # nothing happens without confirming
        self.assertTrue(self.model.exists())
        row.get_by_role("button", name="Delete").click()
        self.page.get_by_role("dialog").get_by_role("button", name="Delete", exact=True).click()
        self.page.locator(".lib-row", has_text="extra-model").wait_for(state="detached", timeout=10_000)
        self.assertFalse(self.model.exists())
