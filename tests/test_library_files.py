"""Show in folder and Delete for installed model and LoRA files: found by name among Forge's own files only,
refused while busy or in use, and the lists refresh afterwards. Offline: fake Forge, temporary Forge folder."""

import json
from unittest import mock

from tests.test_setup import SetupApiBase


class LibraryFileTests(SetupApiBase):
    def setUp(self):
        super().setUp()
        self.ckpt = self.forge_dir / "models" / "Stable-diffusion" / "sub" / "my-model.safetensors"
        self.ckpt.parent.mkdir(parents=True, exist_ok=True)
        self.ckpt.write_bytes(b"x" * 100)
        self.lora = self.forge_dir / "models" / "Lora" / "my-style.safetensors"
        self.lora.write_bytes(b"y" * 50)
        self.events = []
        real = self.api._broadcast
        self.api._broadcast = lambda ev: (self.events.append(ev), real(ev))

    def test_show_in_folder_finds_the_file_by_name(self):
        code, d = self.call("POST", "/library/files/reveal", {"kind": "checkpoint", "file": "my-model.safetensors"})
        self.assertEqual(code, 200, d)
        self.assertEqual(d["path"], str(self.ckpt))           # found in a subfolder too
        win = mock.Mock()
        win.name = "nt"                                      # as on Windows, without changing os for everything else
        with mock.patch("engine.api.library_routes.os", win), mock.patch("subprocess.Popen") as popen:
            code, d = self.call("POST", "/library/files/reveal", {"kind": "lora", "file": "my-style.safetensors"})
        self.assertEqual(code, 200, d)
        self.assertEqual(popen.call_args[0][0], ["explorer.exe", "/select,", str(self.lora)])

    def test_delete_removes_the_file_and_refreshes_the_lists(self):
        code, d = self.call("POST", "/library/files/delete", {"kind": "lora", "file": "my-style.safetensors"})
        self.assertEqual(code, 200, d)
        self.assertEqual(d, {"deleted": "my-style.safetensors", "kind": "lora", "bytes": 50})
        self.assertFalse(self.lora.exists())
        self.assertTrue(self.ckpt.exists())                    # nothing else touched
        self.assertIn({"type": "library_changed"}, self.events)
        code, d = self.call("GET", "/catalog")
        self.assertNotIn("my-style.safetensors", [l.get("file") for l in d["loras"] if l.get("installed") is not False])

    def test_only_forges_own_files_by_name_never_a_path(self):
        outside = self.forge_dir.parent / "elsewhere.safetensors"
        outside.write_bytes(b"z")
        for body in ({"kind": "lora", "file": str(outside)}, {"kind": "lora", "file": "../../elsewhere.safetensors"},
                     {"kind": "vae", "file": "my-style.safetensors"}, {"kind": "lora", "file": ""}, {"kind": "lora"}):
            code, d = self.call("POST", "/library/files/delete", body)
            self.assertIn(code, (400, 404), (body, d))
        self.assertTrue(outside.exists())
        self.assertTrue(self.lora.exists())

    def test_a_file_that_is_already_gone_says_so(self):
        self.lora.unlink()
        code, d = self.call("POST", "/library/files/delete", {"kind": "lora", "file": "my-style.safetensors"})
        self.assertEqual(code, 404)
        self.assertIn("Refresh", json.dumps(d))

    def test_refused_while_an_image_is_being_made(self):
        with mock.patch.object(self.api.queue, "idle", return_value=False):
            code, d = self.call("POST", "/library/files/delete", {"kind": "lora", "file": "my-style.safetensors"})
        self.assertEqual(code, 409)
        self.assertTrue(self.lora.exists())

    def test_the_model_forge_has_loaded_is_not_deleted(self):
        with mock.patch.object(self.api, "_loaded_title", return_value="sub\\my-model.safetensors [abc123]"):
            code, d = self.call("POST", "/library/files/delete", {"kind": "checkpoint", "file": "my-model.safetensors"})
        self.assertEqual(code, 409)
        self.assertIn("loaded", json.dumps(d))
        self.assertTrue(self.ckpt.exists())

    def test_a_file_in_use_is_reported_not_crashed_on(self):
        from pathlib import Path
        with mock.patch.object(Path, "unlink", side_effect=PermissionError(13, "in use")):
            code, d = self.call("POST", "/library/files/delete", {"kind": "lora", "file": "my-style.safetensors"})
        self.assertEqual(code, 409)
        self.assertIn("another program", json.dumps(d))
        self.assertTrue(self.lora.exists())

    def test_wumins_own_identification_goes_with_the_file_builtin_profiles_stay(self):
        reg = self.api.svc.registry
        prof = reg.save_user_override("checkpoints", "my-model", {"file": "my-model.safetensors", "source": "auto",
                                                                  "architecture": "sdxl"})
        builtin = [p for p in reg.all("loras").values() if p.get("_source") == "builtin"][:1]
        code, d = self.call("POST", "/library/files/delete", {"kind": "checkpoint", "file": "my-model.safetensors"})
        self.assertEqual(code, 200, d)
        self.assertFalse(prof.exists())
        self.assertEqual([p["id"] for p in builtin], [p["id"] for p in [reg.all("loras")[b["id"]] for b in builtin]])
        code, d = self.call("GET", "/library")
        self.assertNotIn("my-model.safetensors", [c["file"] for c in d["checkpoints"]])
