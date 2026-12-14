"""CLI smoke tests against fake services."""

import contextlib
import io
import json

from engine.cli import main
from tests.base import IsolatedTestCase
from tests.fakes import FakeForge, FakeLMStudio


class CliTests(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.forge = FakeForge(gen_seconds=0.3)
        self.lms = FakeLMStudio()
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": self.forge.port},
                                lmstudio={"url": self.lms.url})

    def tearDown(self):
        self.forge.close()
        self.lms.close()
        super().tearDown()

    def run_cli(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = main(list(args))
        return rc, buf.getvalue()

    def test_config_show(self):
        rc, out = self.run_cli("config", "show", "--preset", "pixel-sprite", "--steps", "9")
        self.assertEqual(rc, 0)
        d = json.loads(out)
        self.assertEqual(d["provenance"]["steps"], "override")
        self.assertEqual(d["loras"][0]["id"], "FixStyleA_anima_lora")

    def test_status_models(self):
        rc, out = self.run_cli("status")
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(out)["forge"]["running"])
        rc, out = self.run_cli("models")
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("{"), repr(out[:400]))
        self.assertIn("ER SDE", json.loads(out)["forge"]["samplers"])

    def test_generate_and_history(self):
        rc, out = self.run_cli("generate", "a quiet shrine at dawn", "--preset", "anima-quicktest", "--assist", "off")
        self.assertEqual(rc, 0, out)
        self.assertIn("Saved:", out)
        rc, out = self.run_cli("history", "list")
        self.assertEqual(json.loads(out)[0]["status"], "done")

    def test_defaults_and_presets(self):
        self.assertEqual(self.run_cli("defaults", "set", "steps", "28")[0], 0)
        self.assertEqual(self.run_cli("presets", "duplicate", "pixel-sprite", "my-sprite")[0], 0)
        rc, out = self.run_cli("presets", "list")
        self.assertIn("my-sprite", out)
        self.assertEqual(self.run_cli("presets", "delete", "my-sprite")[0], 0)

    def test_errors_are_reported_with_code(self):
        rc, out = self.run_cli("generate", "x", "--preset", "does-not-exist", "--assist", "off")
        self.assertEqual(rc, 2)
        self.assertIn("config_error", out)
