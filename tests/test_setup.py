"""Phase 3: onboarding state, checks, the Forge installer (with stand-in tools) and the setup API."""

from __future__ import annotations

import http.client
import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.base import IsolatedTestCase
from tests.fakes import FakeForge, FakeLMStudio

GIB = 1024**3


# the line of ADetailer-Neo's lib_adetailer/ui.py (pinned commit) that fails when Forge has no checkpoint yet
ADETAILER_UI = ("                w.ad_checkpoint = gr.Dropdown(\n"
                "                    choices=webui_info.checkpoints_list,\n"
                "                    value=webui_info.checkpoints_list[0],\n"
                "                    visible=False,\n")


def make_neo(root: Path) -> None:
    (root / "modules_forge").mkdir(parents=True, exist_ok=True)
    (root / "launch.py").write_text("# fake\n")
    (root / "pyproject.toml").write_text('[project]\nname = "ForgeNeo"\n')
    py = root / "venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("")
    for d in ("Stable-diffusion", "Lora", "VAE", "text_encoder"):
        (root / "models" / d).mkdir(parents=True, exist_ok=True)


class StateTests(IsolatedTestCase):
    def test_progress_survives_a_restart(self):
        from engine.setup import state as st
        st.mark("forge", "done", {"path": "C:/AI/forge"})
        st.mark("civitai", "skipped")
        st.tutorial({"step": 3, "started_at": 1.0})
        # a new process reads the same file
        d = json.loads(st.path().read_text(encoding="utf-8"))
        self.assertEqual(d["steps"]["forge"]["status"], "done")
        self.assertEqual(st.load()["steps"]["civitai"]["status"], "skipped")
        self.assertEqual(st.load()["tutorial"]["step"], 3)
        st.complete()
        first = st.load()["completed_at"]
        st.complete()                                   # finishing twice keeps the first time
        self.assertEqual(st.load()["completed_at"], first)
        st.reopen()
        self.assertIsNone(st.load()["completed_at"])
        self.assertEqual(st.load()["steps"]["forge"]["status"], "done")   # reopening keeps progress

    def test_rejects_unknown_steps_and_tutorial_range(self):
        from engine.setup import state as st
        with self.assertRaises(ValueError):
            st.mark("nope", "done")
        with self.assertRaises(ValueError):
            st.tutorial({"step": 99})


class RecommendTests(unittest.TestCase):
    def test_choice_follows_memory(self):
        from engine.setup.recommend import recommend
        self.assertEqual(recommend(8 * GIB, 32 * GIB)["choice"]["key"], "qwen3.5-9b")   # the developer's RTX 4060
        self.assertEqual(recommend(8 * GIB, 8 * GIB)["choice"]["key"], "qwen3.5-4b")    # too little system memory
        self.assertEqual(recommend(6 * GIB, 32 * GIB)["choice"]["key"], "qwen3.5-4b")
        low = recommend(4 * GIB, 16 * GIB)
        self.assertEqual(low["choice"]["key"], "qwen3.5-4b")
        self.assertIn("processor", low["why"])
        self.assertEqual(recommend(None, None)["choice"]["key"], "qwen3.5-4b")
        self.assertEqual(len(recommend(12 * GIB, 32 * GIB)["alternatives"]), 1)

    def test_matches_lm_studio_keys(self):
        from engine.setup.recommend import matches
        self.assertEqual(matches("qwen3.5-9b", ["qwen3.5-4b", "qwen3.5-9b"]), "qwen3.5-9b")
        self.assertEqual(matches("qwen3.5-9b", ["lmstudio-community/qwen3.5-9b"]), "lmstudio-community/qwen3.5-9b")
        self.assertIsNone(matches("qwen3.5-9b", ["qwen3.5-4b"]))


class StarterTests(IsolatedTestCase):
    class Lib:
        def __init__(self, root):
            self.root = root

        def files(self, kind):
            d = self.root / {"checkpoint": "Stable-diffusion", "text_encoder": "text_encoder", "vae": "VAE", "lora": "Lora"}[kind]
            return sorted(p for p in d.iterdir() if p.is_file()) if d.is_dir() else []

    class Reg:
        def __init__(self, ckpts):
            self.c = ckpts

        def all(self, kind):
            return self.c if kind == "checkpoints" else {}

    # the starter files also carry the style LoRAs; a Lora folder is part of a Forge

    def test_installed_partial_downloading_and_renamed(self):
        from engine.setup import starter
        root = self.tmp / "models"
        for d in ("Stable-diffusion", "text_encoder", "VAE"):
            (root / d).mkdir(parents=True)
        (root / "Stable-diffusion" / "anima-base-v1.0.safetensors").write_bytes(b"x")
        (root / "VAE" / "qwen_image_vae.safetensors").write_bytes(b"x")
        # WAI renamed by the user: found by the checksum in its profile
        (root / "Stable-diffusion" / "my-wai.safetensors").write_bytes(b"x")
        reg = self.Reg({"w": {"file": "my-wai.safetensors", "hashes": {"sha256": starter.STARTER[1]["files"][0]["sha256"]}}})
        jobs = [{"id": "j1", "created": 1, "state": "downloading", "bytes_done": 5, "total": 10,
                 "provider": {"hf_repo": "circlestone-labs/Anima", "hf_path": "split_files/text_encoders/qwen_3_06b_base.safetensors"}}]
        out = {m["id"]: m for m in starter.status(self.Lib(root), reg, jobs)}
        self.assertEqual(out["anima"]["state"], "working")
        te = next(f for f in out["anima"]["files"] if f["id"] == "anima-text-encoder")
        self.assertEqual((te["state"], te["job"]["bytes_done"]), ("downloading", 5))
        self.assertEqual(out["illustrious"]["state"], "installed")
        self.assertEqual(out["illustrious"]["files"][0]["installed_as"], "my-wai.safetensors")


class InstallerBase(IsolatedTestCase):
    """The installer's five phases with stand-in tools: no network, no real Git, uv or Forge."""

    def setUp(self):
        super().setUp()
        self.calls = []
        self.fetched = []
        self.import_rc = []
        self.fail_at = None
        self.target = self.tmp / "new-forge"

    def fake_run(self, args, *, cwd, env, timeout, on_line):
        self.calls.append(args[1] if len(args) > 1 else args[0])
        cmd = ("clone" if "clone" in args else "venv" if "venv" in args else "launch" if "launch.py" in args
               else "checkout" if "checkout" in args else "import" if "-c" in args else "?")
        on_line(f"running {cmd}")
        if cmd == self.fail_at:
            return 1
        if cmd == "clone":
            dest = Path(args[-1])
            make_neo(dest)
            for d in ("venv",):
                import shutil
                shutil.rmtree(dest / d, ignore_errors=True)
            (dest / ".git").mkdir()
        elif cmd == "venv":
            py = Path(cwd) / "venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
            py.parent.mkdir(parents=True, exist_ok=True)
            py.write_text("")
        elif cmd == "checkout":                   # ADetailer-Neo at its pinned commit
            (Path(cwd) / "scripts").mkdir(parents=True, exist_ok=True)
            (Path(cwd) / "scripts" / "adetailer.py").write_text("")
            (Path(cwd) / "preload.py").write_text('parser.add_argument("--ad-no-huggingface")')
            (Path(cwd) / "lib_adetailer").mkdir(exist_ok=True)
            (Path(cwd) / "lib_adetailer" / "ui.py").write_text(ADETAILER_UI)
        elif cmd == "import":
            return self.import_rc.pop(0) if self.import_rc else 0
        return 0

    DET = b"detector"

    def fetch(self, url, dest):
        self.fetched.append(url)
        Path(dest).write_bytes(self.DET)

    def hashes(self):
        import hashlib
        from engine.setup.forge_installer import DETECTORS
        return {n: hashlib.sha256(self.DET).hexdigest() for n in DETECTORS}

    def installer(self, svc):
        from engine.setup.forge_installer import ForgeInstaller
        events = []
        inst = ForgeInstaller(svc, events.append, run=self.fake_run, fetch=self.fetch,
                              which=lambda n: f"/usr/bin/{n}", detector_hashes=self.hashes)
        return inst, events

    def svc(self):
        verified = []

        class Mgr:
            def launch(self_, on_log=None):
                verified.append("started")
                return mock.Mock(url="http://x", owned=True)

            def stop(self_, inst):
                verified.append("stopped")

        class Svc:
            settings_patch = None

            def update_app_settings(self_, patch):
                Svc.settings_patch = patch

            def forge_manager(self_):
                return Mgr()

            def refine_capability(self_):
                return {"available": True, "reason": None, "faces": "face_yolov8s.pt", "hands": "hand_yolov8s.pt"}
        return Svc(), verified

    def wait(self, inst):
        for _ in range(200):
            if not inst.public()["running"]:
                return inst.public()
            time.sleep(0.02)
        self.fail("installer didn't finish")


class InstallerTests(InstallerBase):
    def test_full_install_then_resume_after_failure(self):
        svc, verified = self.svc()
        inst, events = self.installer(svc)
        self.fail_at = "launch"
        with mock.patch("engine.forge.client.ForgeClient") as fc, \
                mock.patch("engine.forge.process.find_running", return_value=(None, [])):
            fc.return_value.samplers.return_value = ["Euler a"]
            fc.return_value.alwayson_scripts.return_value = ["ADetailer", "Refiner"]
            inst.start(str(self.target))
            s = self.wait(inst)
            self.assertEqual(s["status"], "failed")
            self.assertEqual(s["done"], ["tools", "clone", "python"])
            self.assertIn("exit code 1", s["error"])
            self.assertTrue(any(e["type"] == "setup_forge" for e in events))
            # a restart of Wumin: the saved state comes back as interrupted/failed, and continuing skips done phases
            self.calls.clear()
            self.fail_at = None
            from engine.setup.forge_installer import ForgeInstaller
            again = ForgeInstaller(svc, events.append, run=self.fake_run, fetch=self.fetch, which=lambda n: f"/x/{n}",
                                   detector_hashes=self.hashes)
            self.assertEqual(again.public()["done"], ["tools", "clone", "python"])
            again.start(str(self.target))
            s = self.wait(again)
        self.assertEqual(s["status"], "done", s)
        # only the unfinished phases ran (tools are only looked up): Forge's packages, then ADetailer-Neo at its pinned
        # commit, its packages already importable, and the four detector models
        self.assertEqual(self.calls, ["launch.py", "init", "fetch", "checkout", "-c"])
        self.assertTrue((self.target / "extensions" / "adetailer" / "scripts" / "adetailer.py").is_file())
        self.assertEqual(sorted(p.name for p in (self.target / "models" / "adetailer").iterdir()),
                         ["face_yolov8n.pt", "face_yolov8s.pt", "hand_yolov8n.pt", "hand_yolov8s.pt"])
        self.assertEqual(len([u for u in self.fetched if u.startswith("https://huggingface.co/Bingsu/adetailer/resolve/main/")]), 4)
        self.assertEqual(verified, ["started", "stopped"])           # Forge proved to work, then stopped again
        self.assertEqual(svc.settings_patch, {"forge": {"path": str(self.target)}})
        self.assertTrue((self.target / ".wumin-install.json").exists())

    def test_portable_tools_are_preferred_over_the_computers(self):
        # final release: a developer's own Git/uv must not decide how Forge is set up; they are only a fallback
        from engine.setup import forge_installer as fi
        svc, _ = self.svc()
        inst, _ = self.installer(svc)
        portable = fi.tools_dir() / "mingit" / "cmd" / ("git.exe" if sys.platform == "win32" else "git")
        self.assertEqual(inst._tool("git", lambda: str(portable)), str(portable))          # downloaded, not /usr/bin
        portable.parent.mkdir(parents=True, exist_ok=True)
        portable.write_text("")
        self.assertEqual(inst._tool("git", lambda: self.fail("no download when the portable copy exists")), str(portable))

        def offline():
            raise OSError("offline")
        self.assertEqual(inst._tool("uv", offline), "/usr/bin/uv")                         # only then the computer's
        inst._which = lambda n: None
        with self.assertRaises(OSError):
            inst._tool("uv", offline)

    def test_default_folder_is_wumins_own(self):
        from engine.setup.forge_installer import default_target
        self.assertIn("Wumin", default_target())
        self.assertNotIn(" ", default_target())

    def test_refuses_a_folder_with_someone_elses_files(self):
        from engine.setup.forge_installer import InstallError
        svc, _ = self.svc()
        inst, _ = self.installer(svc)
        self.target.mkdir()
        (self.target / "my-notes.txt").write_text("keep me")
        self.assertFalse(inst.check_target(str(self.target))["ok"])
        with self.assertRaises(InstallError):
            inst.start(str(self.target))
        self.assertEqual((self.target / "my-notes.txt").read_text(), "keep me")
        self.assertFalse(inst.check_target("relative/path")["ok"])

    def test_needs_free_space(self):
        svc, _ = self.svc()
        inst, _ = self.installer(svc)
        with mock.patch("shutil.disk_usage", return_value=mock.Mock(free=5 * GIB)):
            c = inst.check_target(str(self.target))
        self.assertFalse(c["ok"])
        self.assertIn("20 GB", c["why"])

    def test_interrupted_by_closing_wumin(self):
        from engine.config import store
        from engine.setup.forge_installer import ForgeInstaller, state_path
        state_path().parent.mkdir(parents=True, exist_ok=True)
        store.atomic_write_json(state_path(), {"target": str(self.target), "status": "running", "done": ["tools"]})
        svc, _ = self.svc()
        inst = ForgeInstaller(svc, run=self.fake_run)
        self.assertEqual(inst.public()["status"], "interrupted")
        self.assertFalse(inst.public()["running"])


class SetupApiBase(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        make_neo(self.forge_dir)
        self.forge = FakeForge()
        self.lms = FakeLMStudio()
        self.write_app_settings(forge={"path": str(self.forge_dir), "preferred_port": self.forge.port},
                                lmstudio={"url": self.lms.url})
        self._p = [mock.patch("engine.lmstudio.install.app_info",
                              return_value={"app_installed": True, "cli": "lms", "cli_version": "0.4.29", "home_exists": True}),
                   mock.patch("engine.forge.install.COMMON_ROOTS", []),
                   mock.patch("engine.api.service.EngineService.hardware",
                              return_value={"vram_bytes": 8 * GIB, "ram_bytes": 32 * GIB, "gpu": "RTX"})]
        for p in self._p:
            p.start()
        from engine.api.server import EngineAPI
        from engine.api.service import EngineService
        self.api = EngineAPI(EngineService()).start()

    def tearDown(self):
        self.api.stop()
        for p in self._p:
            p.stop()
        self.forge.close()
        self.lms.close()
        super().tearDown()

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=15)
        h = {"Host": f"127.0.0.1:{self.api.port}", "Authorization": f"Bearer {self.api.token}"}
        data = json.dumps(body).encode() if body is not None else None
        if data:
            h["Content-Type"] = "application/json"
        c.request(method, "/api/v1" + path, body=data, headers=h)
        r = c.getresponse()
        out = json.loads(r.read() or b"{}")
        c.close()
        return r.status, out

    def steps(self, d):
        return {s["id"]: s for s in d["steps"]}


class SetupApiTests(SetupApiBase):
    def test_existing_installation_is_recognised(self):
        code, d = self.call("GET", "/setup")
        self.assertEqual(code, 200)
        s = self.steps(d)
        self.assertEqual(s["forge"]["state"], "ready")
        self.assertEqual(s["lmstudio"]["state"], "ready")
        self.assertEqual(s["assistant_server"]["state"], "ready")      # fake LM Studio answers and has a model
        self.assertEqual(s["models"]["state"], "missing")              # no starter model files in the fake Forge
        self.assertEqual(s["assistant_model"]["recommendation"]["choice"]["key"], "qwen3.5-9b")
        self.assertTrue(d["show_onboarding"])
        self.assertFalse(d["can_make_images"])
        self.assertIn("models", d["attention"])

    def test_done_only_when_verified_and_repair_when_broken(self):
        code, d = self.call("POST", "/setup/steps/models", {"status": "done"})
        self.assertEqual(code, 409)                                   # not installed: can't be marked done
        code, d = self.call("POST", "/setup/steps/forge", {"status": "done"})
        self.assertEqual(code, 200)
        self.assertEqual(self.steps(d)["forge"]["saved"], "done")
        # the Forge folder disappears later: only that step asks for repair
        import shutil
        shutil.rmtree(self.forge_dir)
        self.api.svc._forge_path = None
        code, d = self.call("GET", "/setup")
        f = self.steps(d)["forge"]
        self.assertNotEqual(f["state"], "ready")
        self.assertTrue(f["needs_repair"])
        self.assertFalse(self.steps(d)["lmstudio"]["needs_repair"])
        self.assertEqual(self.steps(d)["models"]["state"], "blocked")

    def test_skip_complete_reopen_and_tutorial(self):
        self.call("POST", "/setup/steps/civitai", {"status": "skipped"})
        code, d = self.call("POST", "/setup/complete")
        self.assertFalse(d["show_onboarding"])
        self.assertEqual(self.steps(d)["civitai"]["saved"], "skipped")
        code, t = self.call("PUT", "/setup/tutorial", {"step": 4})
        self.assertEqual(t["step"], 4)
        code, _ = self.call("PUT", "/setup/tutorial", {"step": -1})
        self.assertEqual(code, 400)
        code, d = self.call("POST", "/setup/reopen")
        self.assertTrue(d["show_onboarding"])
        self.assertEqual(d["tutorial"]["step"], 4)

    def test_use_an_existing_forge_folder(self):
        other = self.tmp / "other-forge"
        code, d = self.call("POST", "/setup/forge/use", {"path": str(other)})
        self.assertEqual(code, 400)
        make_neo(other)
        code, d = self.call("POST", "/setup/forge/use", {"path": str(other)})
        self.assertEqual(code, 200, d)
        self.assertEqual(self.steps(d)["forge"]["path"], str(other))
        self.assertEqual(self.steps(d)["forge"]["saved"], "done")
        # not Neo
        classic = self.tmp / "classic"
        make_neo(classic)
        (classic / "pyproject.toml").write_text('[project]\nname = "Forge"\n')
        code, d = self.call("POST", "/setup/forge/use", {"path": str(classic)})
        self.assertEqual(code, 400, d)
        self.assertIn("Neo", json.dumps(d))

    def test_starter_downloads_skip_installed_and_reuse_jobs(self):
        (self.forge_dir / "models" / "Stable-diffusion" / "WAI-Nsfw-Illustrious-17.safetensors").write_bytes(b"x")
        planned = []

        def fake_plan(body):
            planned.append(body)
            return {"source": body["source"], "kind": "vae", "title": "t", "file_name": "f.safetensors", "url": "https://x",
                    "total": 10, "expected_sha256": None, "provider": {}, "meta": {}, "duplicate_of": None,
                    "enough_space": True}
        with mock.patch.object(self.api, "_plan", side_effect=fake_plan), \
                mock.patch.object(self.api.downloads, "add", return_value={"id": "j"}) as add:
            code, d = self.call("POST", "/setup/models", {"models": ["anima", "illustrious"], "styles": False})
        self.assertEqual(code, 200, d)
        self.assertEqual(len(d["started"]), 3)                        # Anima's three files
        self.assertEqual(add.call_count, 3)
        self.assertEqual([s["why"] for s in d["skipped"]], ["already installed"])
        self.assertEqual({p["source"] for p in planned}, {"civitai", "huggingface"})
        code, d = self.call("POST", "/setup/models", {"models": []})
        self.assertEqual(code, 400)

    def test_assistant_server_check_loads_and_unloads(self):
        code, d = self.call("POST", "/setup/assistant/server")
        self.assertEqual(code, 200, d)
        self.assertTrue(d["test"]["ok"], d)
        s = self.steps(d["setup"])
        self.assertEqual(s["assistant_server"]["saved"], "done")
        self.assertEqual(s["assistant_model"]["saved"], "done")

    def test_lora_thumb_takes_first_safe_preview_and_caches(self):
        from engine.config import store
        from engine.paths import user_profiles_dir
        d = user_profiles_dir() / "loras"
        d.mkdir(parents=True, exist_ok=True)
        store.atomic_write_json(d / "Zelda style.json", {"schema_version": 1, "id": "Zelda style", "file": "z.safetensors",
                                                         "civitai": {"versionId": 1461900}})
        store.atomic_write_json(d / "local.json", {"schema_version": 1, "id": "local", "file": "l.safetensors"})
        self.api.svc.registry = type(self.api.svc.registry)()
        jpeg = b"\xff\xd8\xff\xe0" + b"0" * 100
        calls = []

        def version(self_, vid, real_names=True):
            calls.append((vid, self_.max_level))
            return {"images": [{"url": "https://image.civitai.com/a/width=450/1.jpeg"}], "hidden_images": 2}
        with mock.patch("engine.providers.civitai.Civitai.version", version), \
                mock.patch.object(self.api, "_preview_bytes", return_value=("image/jpeg", jpeg, "private")):
            c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=15)
            for _ in range(2):
                c.request("GET", "/api/v1/loras/Zelda%20style/thumb?mt=" + self.api.media_token,
                          headers={"Host": f"127.0.0.1:{self.api.port}"})
                r = c.getresponse()
                body = r.read()
                self.assertEqual((r.status, body[:2]), (200, b"\xff\xd8"))
            c.request("GET", "/api/v1/loras/local/thumb?mt=" + self.api.media_token, headers={"Host": f"127.0.0.1:{self.api.port}"})
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, 404)                              # no Civitai page: the app shows its fallback
            c.close()
        self.assertEqual(calls, [("1461900", 1)])                       # asked once, at the Safe rating

    def test_unused_body_does_not_break_the_next_request(self):
        """POST /setup/complete ignores its body; on a kept-alive connection the next request must still work."""
        c = http.client.HTTPConnection("127.0.0.1", self.api.port, timeout=15)
        h = {"Host": f"127.0.0.1:{self.api.port}", "Authorization": f"Bearer {self.api.token}", "Content-Type": "application/json"}
        c.request("POST", "/api/v1/setup/complete", body=b'{"ignored": true}', headers=h)
        r = c.getresponse(); r.read()
        self.assertEqual(r.status, 200)
        c.request("PUT", "/api/v1/setup/tutorial", body=b'{"dismissed_at": 5}', headers=h)
        r = c.getresponse()
        self.assertEqual((r.status, json.loads(r.read())["dismissed_at"]), (200, 5))
        c.close()

    def test_stopped_server_is_fine_once_verified(self):
        """Wumin stops the LM Studio server it started when it closes; that mustn't ask for a repair afterwards."""
        from engine.setup import state
        state.mark("assistant_server", "done")
        self.lms.close()
        with mock.patch("engine.lmstudio.install.lms_cli", return_value="lms"), \
                mock.patch("engine.lmstudio.install.gguf_files_on_disk",
                           return_value=[{"path": "lmstudio-community/Qwen3.5-9B-GGUF/x.gguf", "bytes": 1, "is_projector": False}]):
            code, d = self.call("GET", "/setup")
        srv = self.steps(d)["assistant_server"]
        self.assertEqual(srv["state"], "ready", srv)
        self.assertFalse(srv["needs_repair"])
        self.assertNotIn("assistant_server", d["attention"])

    def test_open_only_known_pages(self):
        with mock.patch("webbrowser.open", return_value=True) as wb:
            code, d = self.call("POST", "/setup/open", {"page": "lmstudio"})
            self.assertEqual((code, d["url"]), (200, "https://lmstudio.ai/download"))
            code, d = self.call("POST", "/setup/open", {"page": "https://evil.example"})
            self.assertEqual(code, 400)
        self.assertEqual(wb.call_count, 1)


if __name__ == "__main__":
    unittest.main()
