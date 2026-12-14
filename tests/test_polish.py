"""1.0.0 polish: setup checks that don't stall, Face & Hands installed with Forge, style LoRAs with the starter models,
and LoRA status that matches what Forge can use. Offline: fake Forge, fake LM Studio, stand-in tools."""

import socket
import time
import unittest
from unittest import mock

from tests.fakes import FakeForge
from tests.test_setup import InstallerBase, SetupApiBase, make_neo


def closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class SetupSpeedTests(SetupApiBase):
    def test_lm_studio_check_on_a_closed_port_is_quick(self):
        # Windows takes about 2 s to refuse a connection to a port nobody listens on; the check must not wait for that
        from engine.lmstudio.client import LMStudioClient
        c = LMStudioClient(f"http://127.0.0.1:{closed_port()}")
        with mock.patch("engine.lmstudio.client.get_json", side_effect=AssertionError("no HTTP to a closed port")):
            t0 = time.monotonic()
            self.assertFalse(c.ping())
        self.assertLess(time.monotonic() - t0, 0.5)

    def test_marking_a_step_done_checks_the_installation_once(self):
        calls = []
        real = self.api._setup_status

        def counted(*a, **k):
            calls.append(1)
            return real(*a, **k)
        with mock.patch.object(self.api, "_setup_status", side_effect=counted):
            code, d = self.call("POST", "/setup/steps/forge", {"status": "done"})
        self.assertEqual(code, 200, d)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.steps(d)["forge"]["saved"], "done")
        self.assertFalse(self.steps(d)["forge"]["needs_repair"])

    def test_setup_status_answers_quickly_without_lm_studio_running(self):
        from engine.lmstudio.client import LMStudioClient
        off = LMStudioClient(f"http://127.0.0.1:{closed_port()}")
        mock.patch.object(self.api.svc, "lm", return_value=off).start()
        self.addCleanup(mock.patch.stopall)
        t0 = time.monotonic()
        code, d = self.call("GET", "/setup")
        self.assertEqual(code, 200, d)
        self.assertLess(time.monotonic() - t0, 1.5)


class FaceHandsInstallTests(InstallerBase):
    def svc_with(self, running=None, scripts=("ADetailer",)):
        svc, verified = self.svc()
        stopped = []

        class Mgr:
            def launch(self_, on_log=None):
                verified.append("started")
                return mock.Mock(url="http://x", owned=True)

            def stop(self_, inst):
                stopped.append(inst)
                verified.append("stopped")
        svc.forge_manager = lambda: Mgr()
        self.patches = [mock.patch("engine.forge.process.find_running", return_value=(running, [])),
                        mock.patch("engine.forge.client.ForgeClient")]
        for p in self.patches:
            p.start()
        from engine.forge import client as fcmod
        fcmod.ForgeClient.return_value.samplers.return_value = ["Euler a"]
        fcmod.ForgeClient.return_value.alwayson_scripts.return_value = list(scripts)
        self.addCleanup(lambda: [p.stop() for p in self.patches])
        return svc, verified, stopped

    def existing_neo(self):
        make_neo(self.target)
        return self.target

    def test_adds_face_and_hands_to_a_forge_that_is_already_set_up(self):
        from engine.forge.process import extension_flags
        running = mock.Mock(owned=True)              # Wumin's own Forge: restarted so it loads the extension
        svc, verified, stopped = self.svc_with(running=running)
        inst, _ = self.installer(svc)
        self.assertEqual(extension_flags(self.existing_neo()), [])
        inst.add_adetailer(str(self.target))
        s = self.wait(inst)
        self.assertEqual(s["status"], "done", s)
        self.assertEqual(s["only"], ["tools", "adetailer", "verify"])
        self.assertNotIn("clone", self.calls)        # Forge itself isn't touched
        self.assertNotIn("launch.py", self.calls)    # its packages were importable already
        self.assertIs(stopped[0], running)           # stopped before the check, then the check's own Forge after it
        self.assertEqual(len(stopped), 2)
        self.assertEqual(verified[-2:], ["started", "stopped"])
        self.assertEqual(extension_flags(self.target), ["--ad-no-huggingface"])

    def test_extension_packages_are_installed_by_forge_when_missing(self):
        svc, _, _ = self.svc_with()
        inst, _ = self.installer(svc)
        self.import_rc = [1, 0]                      # not importable, then importable after launch.py --exit
        inst.add_adetailer(str(self.existing_neo()))
        s = self.wait(inst)
        self.assertEqual(s["status"], "done", s)
        self.assertEqual(self.calls[-2:], ["launch.py", "-c"])

    def test_packages_that_still_dont_import_fail_with_a_way_forward(self):
        svc, _, _ = self.svc_with()
        inst, _ = self.installer(svc)
        self.import_rc = [1, 1]
        inst.add_adetailer(str(self.existing_neo()))
        s = self.wait(inst)
        self.assertEqual(s["status"], "failed")
        self.assertIn("packages didn't install", s["error"])
        self.assertIn("Continue", s["hint"])

    def test_a_detector_with_the_wrong_checksum_is_removed_and_reported(self):
        svc, _, _ = self.svc_with()
        self.hashes = lambda: {n: "0" * 64 for n in ("face_yolov8n.pt", "face_yolov8s.pt", "hand_yolov8n.pt", "hand_yolov8s.pt")}
        from engine.setup.forge_installer import ForgeInstaller
        inst = ForgeInstaller(svc, lambda e: None, run=self.fake_run, fetch=self.fetch, which=lambda n: f"/x/{n}",
                              detector_hashes=self.hashes)
        inst.add_adetailer(str(self.existing_neo()))
        s = self.wait(inst)
        self.assertEqual(s["status"], "failed")
        self.assertIn("checksum", s["error"])
        self.assertFalse((self.target / "models" / "adetailer" / "face_yolov8n.pt").exists())

    def test_forge_that_doesnt_load_adetailer_isnt_reported_as_working(self):
        svc, _, _ = self.svc_with(scripts=("Refiner",))
        inst, _ = self.installer(svc)
        inst.add_adetailer(str(self.existing_neo()))
        s = self.wait(inst)
        self.assertEqual(s["status"], "failed")
        self.assertIn("didn't load ADetailer", s["error"])

    # ---- fresh Forge, no checkpoint yet (the first real fresh install failed here) ------------------------------
    FORGE_LOG_NO_MODEL = ("You do not have any model! Please download models to \"models/Stable-diffusion\"\r\n"
                          "[ADetailer]: Initialized - Version: Neo ; 4 Models\r\n")
    FORGE_LOG_UI_ERROR = ("*** Error calling: C:\\Wumin\\Forge-Neo\\extensions\\adetailer\\scripts\\adetailer.py/ui\r\n"
                          "    Traceback (most recent call last):\r\n"
                          "      File \"lib_adetailer\\ui.py\", line 516, in inpainting\r\n"
                          "        value=webui_info.checkpoints_list[0],\r\n"
                          "    IndexError: list index out of range\r\n")

    def with_forge_log(self, text):
        log = self.target.parent / "forge_test.log"
        log.write_text(text, encoding="utf-8")
        p = mock.patch("engine.forge.process._read_runfile", return_value={"log": str(log)})
        p.start()
        self.addCleanup(p.stop)

    def ui_py(self):
        return (self.target / "extensions" / "adetailer" / "lib_adetailer" / "ui.py").read_text()

    def test_adetailer_is_patched_to_load_its_controls_without_a_checkpoint(self):
        from engine.setup.forge_installer import ADETAILER_PATCH
        svc, _, _ = self.svc_with()
        inst, _ = self.installer(svc)
        self.with_forge_log(self.FORGE_LOG_NO_MODEL)            # fresh Forge: no model, ADetailer initialized
        inst.add_adetailer(str(self.existing_neo()))
        s = self.wait(inst)
        self.assertEqual(s["status"], "done", s)
        text = self.ui_py()
        self.assertNotIn(ADETAILER_PATCH[1], text)
        self.assertIn(ADETAILER_PATCH[2], text)
        # the guarded value works with no checkpoint and keeps the first checkpoint when there is one
        expr = ADETAILER_PATCH[2].split("=", 1)[1].split("#")[0].strip().rstrip(",")
        info = mock.Mock(checkpoints_list=[])
        self.assertIsNone(eval(expr, {"webui_info": info}))
        info.checkpoints_list = ["anima-base-v1.0"]
        self.assertEqual(eval(expr, {"webui_info": info}), "anima-base-v1.0")
        self.assertEqual(s["checks"], {"extension_installed": True, "detectors_installed": True,
                                       "extension_initialized": True, "forge_recognizes": True, "ui_initialized": True})
        self.assertEqual(len(list((self.target / "models" / "adetailer").iterdir())), 4)

    def test_an_extension_installed_unpatched_earlier_is_patched_once(self):
        from engine.setup.forge_installer import ADETAILER_PATCH
        from tests.test_setup import ADETAILER_UI
        ext = self.existing_neo() / "extensions" / "adetailer"
        (ext / "scripts").mkdir(parents=True)
        (ext / "scripts" / "adetailer.py").write_text("")
        (ext / "lib_adetailer").mkdir()
        (ext / "lib_adetailer" / "ui.py").write_text(ADETAILER_UI)
        svc, _, _ = self.svc_with()
        for _ in range(2):
            inst, _ = self.installer(svc)
            inst.add_adetailer(str(self.target))
            self.assertEqual(self.wait(inst)["status"], "done")
        self.assertNotIn("checkout", self.calls)                 # not downloaded again
        self.assertEqual(self.ui_py().count(ADETAILER_PATCH[2]), 1)

    def test_adetailer_code_wumin_doesnt_recognise_is_reported_not_guessed(self):
        ext = self.existing_neo() / "extensions" / "adetailer"
        (ext / "scripts").mkdir(parents=True)
        (ext / "scripts" / "adetailer.py").write_text("")
        (ext / "lib_adetailer").mkdir()
        (ext / "lib_adetailer" / "ui.py").write_text("# some other version\n")
        svc, _, _ = self.svc_with()
        inst, _ = self.installer(svc)
        inst.add_adetailer(str(self.target))
        s = self.wait(inst)
        self.assertEqual(s["status"], "failed")
        self.assertIn("aren't the version Wumin installs", s["error"])
        self.assertIn(str(ext), s["hint"])

    def test_a_failing_adetailer_ui_is_named_as_such_not_as_a_missing_extension(self):
        svc, _, _ = self.svc_with(scripts=("Refiner",))           # Forge skipped ADetailer's controls
        inst, _ = self.installer(svc)
        self.with_forge_log(self.FORGE_LOG_NO_MODEL + self.FORGE_LOG_UI_ERROR)
        inst.add_adetailer(str(self.existing_neo()))
        s = self.wait(inst)
        self.assertEqual(s["status"], "failed")
        self.assertIn("couldn't set up its controls (IndexError: list index out of range)", s["error"])
        self.assertEqual(s["checks"]["extension_initialized"], True)
        self.assertEqual(s["checks"]["detectors_installed"], True)
        self.assertEqual(s["checks"]["forge_recognizes"], False)

    def test_adetailer_that_never_initialized_is_reported(self):
        svc, _, _ = self.svc_with(scripts=("Refiner",))
        inst, _ = self.installer(svc)
        self.with_forge_log("Startup time: 9.1s\r\n")
        inst.add_adetailer(str(self.existing_neo()))
        s = self.wait(inst)
        self.assertEqual(s["status"], "failed")
        self.assertIn("ADetailer didn't initialize", s["error"])

    def test_pinned_adetailer_neo_and_the_detectors_wumin_uses(self):
        from engine.api.service import EngineService
        from engine.setup import forge_installer as fi
        self.assertEqual(fi.ADETAILER_REPO, "https://github.com/Haoming02/ADetailer-Neo")
        self.assertRegex(fi.ADETAILER_COMMIT, r"^[0-9a-f]{40}$")
        used = {m for names in EngineService.REFINE_MODELS.values() for m in names}
        self.assertEqual(used, set(fi.DETECTORS))
        self.assertIn("adetailer", fi.PHASES)
        self.assertLess(fi.PHASES.index("adetailer"), fi.PHASES.index("verify"))


class FaceHandsApiTests(SetupApiBase):
    def test_forge_step_reports_face_and_hands_and_offers_to_add_it(self):
        code, d = self.call("GET", "/setup")
        fh = self.steps(d)["forge"]["face_hands"]
        self.assertFalse(fh["available"])
        self.assertIn("ADetailer", fh["reason"])
        with mock.patch.object(self.api.forge_installer, "add_adetailer", return_value={"status": "running"}) as add:
            code, d = self.call("POST", "/setup/forge/adetailer", {})
        self.assertEqual(code, 200, d)
        add.assert_called_once_with(str(self.forge_dir))
        # once the extension and its detectors are there, Face & Hands is offered
        (self.forge_dir / "extensions" / "adetailer").mkdir(parents=True)
        det = self.forge_dir / "models" / "adetailer"
        det.mkdir(parents=True)
        for n in ("face_yolov8n.pt", "hand_yolov8n.pt"):
            (det / n).write_bytes(b"x")
        code, d = self.call("GET", "/catalog")
        self.assertTrue(d["refine"]["available"], d["refine"])


class StyleLoraTests(SetupApiBase):
    def test_starter_models_carry_their_style_loras(self):
        code, d = self.call("GET", "/setup")
        models = {m["id"]: m for m in self.steps(d)["models"]["models"]}
        anima = models["anima"]["styles"]
        self.assertEqual(anima["state"], "missing")
        self.assertEqual(set(anima["presets"]), {"Anime Through the Lens", "Flat Color", "Madruga3D", "MeMaAni",
                                                 "Painterly", "Wumin's Enhanced", "Light"})
        ill = models["illustrious"]["styles"]
        self.assertEqual(set(ill["presets"]), {"Marvel Rivals", "Xu Er Thick Paint", "Disney Golden Age",
                                               "Breath of the Wild", "Pixel Art", "Age", "Skin tone"})
        self.assertTrue(all(f["kind"] == "lora" and f["approx_bytes"] > 0 for f in anima["files"] + ill["files"]))

    def test_downloading_a_model_also_gets_its_style_loras_unless_asked_not_to(self):
        planned = []

        def fake_plan(body):
            planned.append(body)
            return {"source": body["source"], "kind": "lora", "title": "t", "file_name": "f.safetensors", "url": "https://x",
                    "total": 10, "expected_sha256": None, "provider": {}, "meta": {}, "duplicate_of": None,
                    "enough_space": True}
        with mock.patch.object(self.api, "_plan", side_effect=fake_plan), \
                mock.patch.object(self.api.downloads, "add", return_value={"id": "j"}):
            code, d = self.call("POST", "/setup/models", {"models": ["anima"]})
        self.assertEqual(code, 200, d)
        self.assertEqual(len(d["started"]), 3 + 7)       # the model's three files and seven style / slider LoRAs
        versions = {p.get("version_id") for p in planned if p["source"] == "civitai"}
        self.assertTrue({"3202009", "2947255", "2947300", "3309374", "2955844", "2855073", "3078972"} <= versions)

    def test_a_style_lora_counts_as_installed_by_its_civitai_version_under_any_name(self):
        from engine.config import store
        from engine.paths import user_profiles_dir
        d = user_profiles_dir() / "loras"
        d.mkdir(parents=True, exist_ok=True)
        store.atomic_write_json(d / "renamed.json", {"schema_version": 1, "id": "renamed", "file": "my flat color.safetensors",
                                                     "civitai": {"versionId": 2947255}})
        (self.forge_dir / "models" / "Lora" / "my flat color.safetensors").write_bytes(b"x")
        code, s = self.call("GET", "/setup")
        files = {f["id"]: f for f in {m["id"]: m for m in self.steps(s)["models"]["models"]}["anima"]["styles"]["files"]}
        self.assertEqual(files["lora-2947255"]["state"], "installed")
        self.assertEqual(files["lora-2947255"]["installed_as"], "my flat color.safetensors")


class LoraStatusTests(SetupApiBase):
    def test_empty_lora_folder_means_nothing_installed(self):
        # The bug: an empty Lora folder counted as "unknown", so every style looked ready and Forge then said its
        # LoRAs were missing.
        svc = self.api.svc
        self.assertEqual(list((self.forge_dir / "models" / "Lora").iterdir()), [])
        self.assertEqual(svc._installed_lora_names(), set())
        code, cat = self.call("GET", "/catalog")
        self.assertEqual(code, 200)
        flat = next(p for p in cat["presets"] if p["id"] == "style-anima-flat-color")
        self.assertEqual([m["civitai_version_id"] for m in flat["style"]["missing"]], [2947255])
        self.assertEqual(flat["style"]["lora_ids"], [])
        builtin = next(lo for lo in cat["loras"] if lo["id"] == "anima-base-1-flat-color-v3")
        self.assertIs(builtin["installed"], False)
        # the file arrives: now it counts
        (self.forge_dir / "models" / "Lora" / "anima-base-1-flat-color-v3.safetensors").write_bytes(b"x")
        code, cat = self.call("GET", "/catalog")
        flat = next(p for p in cat["presets"] if p["id"] == "style-anima-flat-color")
        self.assertEqual(flat["style"]["missing"], [])
        self.assertEqual(next(lo for lo in cat["loras"] if lo["id"] == "anima-base-1-flat-color-v3")["installed"], True)

    def test_unknown_forge_folder_is_still_unknown(self):
        with mock.patch.object(type(self.api.svc), "forge_path", side_effect=__import__("engine.errors", fromlist=["x"]).ForgeNotFound("x")):
            self.assertIsNone(self.api.svc._installed_lora_names())

    def test_a_lora_installed_while_forge_runs_is_rescanned_before_use(self):
        svc = self.api.svc
        (self.forge_dir / "models" / "Lora" / "new-style.safetensors").write_bytes(b"x")
        client = mock.Mock()
        client.loras.side_effect = [[{"name": "old"}], [{"name": "old"}, {"name": "new-style"}]]
        names, src = svc.forge_lora_names(client, {"new-style"})
        client.refresh_loras.assert_called_once()
        self.assertIn("new-style", names)
        self.assertEqual(src, "api")
        # nothing wanted that Forge lacks: no rescan
        client2 = mock.Mock()
        client2.loras.return_value = [{"name": "old"}]
        svc.forge_lora_names(client2, {"old"})
        client2.refresh_loras.assert_not_called()
        # wanted but not on disk at all: no rescan, the job reports it missing
        client3 = mock.Mock()
        client3.loras.return_value = [{"name": "old"}]
        names, _ = svc.forge_lora_names(client3, {"gone"})
        client3.refresh_loras.assert_not_called()
        self.assertNotIn("gone", names)


class ForgeLogNoiseTests(unittest.TestCase):
    def test_broken_cmd_flags_is_asked_only_once(self):
        f = FakeForge(cmd_flags_broken=True)
        try:
            from engine.forge.client import ForgeClient
            hits = []
            real = ForgeClient.cmd_flags

            def counted(self_):
                hits.append(1)
                return real(self_)
            with mock.patch.object(ForgeClient, "cmd_flags", counted):
                c = ForgeClient(f"http://127.0.0.1:{f.port}")
                for _ in range(3):
                    self.assertTrue(c.health()["ok"])
            self.assertEqual(len(hits), 1)
        finally:
            f.close()


if __name__ == "__main__":
    unittest.main()
