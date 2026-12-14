"""UI: ticking a Face & Hands option never scrolls a container the user can't scroll back."""

import unittest

from tests.ui.test_desktop_ui import NEEDS, UiHarness

TRAPPED = """() => [...document.querySelectorAll('*')].filter(e => e.scrollTop > 0 &&
    !['auto', 'scroll'].includes(getComputedStyle(e).overflowY)).map(e => e.className || e.tagName)"""


@unittest.skipUnless(*NEEDS)
class FaceHandsScrollUiTests(UiHarness):
    def test_toggling_face_and_hands_keeps_the_window_scrollable(self):
        (self.forge_dir / "extensions" / "ADetailer-Neo").mkdir(parents=True)
        (self.forge_dir / "models" / "adetailer").mkdir(parents=True)
        (self.forge_dir / "models" / "adetailer" / "face_yolov8n.pt").write_bytes(b"f")
        (self.forge_dir / "models" / "adetailer" / "hand_yolov8n.pt").write_bytes(b"h")
        self.page.set_viewport_size({"width": 1280, "height": 600})
        self.open()
        faces = self.page.locator(".check", has_text="Improve faces")
        faces.wait_for()
        for name in ("Improve faces", "Improve hands", "Improve faces", "Improve hands"):
            self.page.locator(".check", has_text=name).click()
            self.page.wait_for_timeout(150)
            self.assertEqual(self.page.evaluate(TRAPPED), [], f"after {name}")
        self.assertEqual(self.page.evaluate("document.scrollingElement.scrollTop"), 0)
        self.assertTrue(faces.locator("input").is_checked() is False)


if __name__ == "__main__":
    unittest.main()
