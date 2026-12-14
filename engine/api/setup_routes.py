"""Phase 3 API: onboarding. Every 'ready' is checked against the real installation each time it is asked for;
engine.setup.state only remembers what the user finished or skipped, so a step that breaks later is offered again
on its own ("needs repair") instead of restarting setup.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from engine.errors import EngineError, ForgeNotFound, ValidationError
from engine.setup import recommend as rec
from engine.setup import starter
from engine.setup import state as st
from engine.setup.forge_installer import InstallError, default_target, ForgeInstaller
from engine.util import credentials

LM_DOWNLOAD_URL = "https://lmstudio.ai/download"
CIVITAI_KEYS_URL = "https://civitai.com/user/account/security"


def _api_error():
    from engine.api.server import ApiError  # noqa: PLC0415
    return ApiError


class SetupRoutes:
    def _init_setup(self):
        self.forge_installer = ForgeInstaller(self.svc, self._broadcast)
        self._llm = {"status": "idle"}
        self._llm_thread: threading.Thread | None = None
        self._lm_info: tuple[float, dict] | None = None
        self._civitai_ok: tuple[float, dict] | None = None

    # ---- checks ----------------------------------------------------------------------------------------------------
    def _check_forge(self) -> dict:
        from engine.forge import install as fi  # noqa: PLC0415
        configured = self.svc.settings["forge"].get("path")
        path = None
        try:
            path = self.svc.forge_path()
        except ForgeNotFound:
            pass
        found = [i for i in fi.find_installs([configured] if configured else None)]
        out = {"path": path, "configured": bool(configured), "default_target": default_target(),
               "found": [{"path": i.path, "is_neo": i.is_neo, "set_up": bool(i.venv_python), "version": i.version}
                         for i in found[:6]],
               "install": self.forge_installer.public()}
        if not path:
            out.update(state="missing", summary="Forge Neo isn't installed yet.")
            return out
        inst = fi.inspect(path)
        out["version"] = inst.version
        if not inst.is_neo:
            out.update(state="attention", summary="This Forge isn't Forge Neo, which Wumin needs.")
        elif not inst.venv_python:
            out.update(state="attention", summary="Forge Neo is here but hasn't finished setting itself up.")
        else:
            out.update(state="ready", summary=(f"Forge Neo {inst.version} at {path}" if inst.version else f"Forge Neo at {path}"))
            out["face_hands"] = self.svc.refine_capability()
        return out

    def _lm_app(self, fresh: bool) -> dict:
        from engine.lmstudio import install as li  # noqa: PLC0415
        now = time.monotonic()
        if fresh or not self._lm_info or now - self._lm_info[0] > 30:
            self._lm_info = (now, li.app_info())
        return self._lm_info[1]

    def _check_lmstudio(self, fresh: bool) -> dict:
        info = self._lm_app(fresh)
        ok = bool(info.get("app_installed") or info.get("cli"))
        return {"state": "ready" if ok else "missing", "download_url": LM_DOWNLOAD_URL,
                "summary": ((f"LM Studio {v} is installed." if (v := info.get("cli_version")) and re.match(r"^\d+\.\d+", v)
                             else "LM Studio is installed.") if ok
                            else "LM Studio isn't installed yet."),
                "app_path": info.get("app_path"), "cli": bool(info.get("cli")),
                "opened_once": bool(info.get("home_exists"))}

    def _check_civitai(self) -> dict:
        s = credentials.status().get("civitai") or {}
        tested = self._civitai_ok[1] if self._civitai_ok else None
        if not s.get("set"):
            return {"state": "missing", "summary": "No Civitai key saved yet.", "keys_url": CIVITAI_KEYS_URL}
        if tested and not tested.get("ok"):
            return {"state": "attention", "summary": tested.get("message") or "Civitai didn't accept the key.",
                    "hint": s.get("hint"), "keys_url": CIVITAI_KEYS_URL}
        hint = s.get("hint") or "…"
        return {"state": "ready", "summary": (f"A Civitai key ending in {hint} is saved and works." if tested
                                              else f"A Civitai key ending in {hint} is saved."), "hint": s.get("hint"), "verified": bool(tested), "keys_url": CIVITAI_KEYS_URL}

    def _check_models(self, forge_ready: bool) -> dict:
        if not forge_ready:
            return {"state": "blocked", "summary": "Set up Forge Neo first: the models go into its folders.", "models": []}
        models = starter.status(self.svc.library, self.svc.registry, self.downloads.list())
        have = [m for m in models if m["state"] == "installed"]
        working = any(m["state"] in ("working", "paused") for m in models)
        failed = any(m["state"] == "failed" for m in models)
        state = "ready" if have and not working else "working" if working else "attention" if failed else "missing"
        names = ", ".join(m["label"] for m in have)
        summary = f"Installed: {names}." if have else "No starter model installed yet."
        return {"state": state, "summary": summary, "models": models}

    def _llm_keys(self) -> tuple[list[str], bool]:
        lm = self.svc.lm()
        if lm.ping():
            try:
                return [m["key"] for m in lm.llms()], True
            except EngineError:
                pass
        from engine.lmstudio import install as li  # noqa: PLC0415
        keys = []
        for g in li.gguf_files_on_disk():
            if not g["is_projector"]:
                keys.append(Path(g["path"]).parent.name.lower().replace("-gguf", ""))
        return keys, False

    def _check_assistant_model(self, lm_ready: bool) -> dict:
        hw = self.svc.hardware()
        r = rec.recommend(hw.get("vram_bytes"), hw.get("ram_bytes"))
        out = {"recommendation": r, "job": self._llm}
        if not lm_ready:
            return {**out, "state": "blocked", "summary": "Install LM Studio first."}
        keys, live = self._llm_keys()
        chosen = self.svc.settings["lmstudio"].get("model")
        have = rec.matches(chosen, keys) if chosen else None
        have = have or rec.matches(r["choice"]["key"], keys) or next((rec.matches(m["key"], keys) for m in r["alternatives"]
                                                                      if rec.matches(m["key"], keys)), None)
        have = have or (keys[0] if keys else None)
        out.update(installed=keys, model=have, listed_live=live)
        if self._llm.get("status") == "running":
            return {**out, "state": "working", "summary": "Downloading the text model…"}
        if have:
            return {**out, "state": "ready", "summary": f"Using {have}."}
        return {**out, "state": "attention" if self._llm.get("status") == "failed" else "missing",
                "summary": "No text model in LM Studio yet."}

    def _check_assistant_server(self, model: str | None, lm_ready: bool) -> dict:
        if not lm_ready:
            return {"state": "blocked", "summary": "Install LM Studio first."}
        lm = self.svc.lm()
        up = lm.ping()
        if not up:
            from engine.lmstudio import install as li  # noqa: PLC0415
            verified = (st.load()["steps"].get("assistant_server") or {}).get("status") == "done"
            if verified and model and li.lms_cli():
                # Wumin stops a server it started when it closes and starts it again when needed: not a fault
                return {"state": "ready", "summary": "Wumin starts LM Studio's server when it needs the assistant.",
                        "url": lm.base}
            return {"state": "missing", "summary": "LM Studio's local server isn't running.", "url": lm.base}
        if not model:
            return {"state": "blocked", "summary": "The server is running; it needs a text model.", "url": lm.base}
        return {"state": "ready", "summary": f"Wumin is connected to LM Studio at {lm.base}.", "url": lm.base,
                "verified_at": (st.load()["steps"].get("assistant_server") or {}).get("at")}

    def _setup_status(self, fresh: bool = False) -> dict:
        saved = st.load()
        f = self._check_forge()
        lmst = self._check_lmstudio(fresh)
        civ = self._check_civitai()
        mod = self._check_models(f["state"] == "ready")
        am = self._check_assistant_model(lmst["state"] == "ready")
        srv = self._check_assistant_server(am.get("model"), lmst["state"] == "ready")
        checks = {"forge": f, "lmstudio": lmst, "civitai": civ, "models": mod, "assistant_model": am, "assistant_server": srv}
        steps = []
        for sid in st.STEPS:
            c = checks[sid]
            rec_ = saved["steps"].get(sid) or {}
            needs_repair = rec_.get("status") == "done" and c["state"] not in ("ready", "working")
            steps.append({"id": sid, "required": sid in st.REQUIRED, "saved": rec_.get("status"), "saved_at": rec_.get("at"),
                          "needs_repair": needs_repair, **c})
        ready_required = all(s["state"] == "ready" for s in steps if s["required"])
        # a step waiting on another ("blocked") isn't a problem of its own: the one it waits for is listed
        attention = [s["id"] for s in steps if (s["needs_repair"] and s["state"] != "blocked")
                     or (s["required"] and s["state"] in ("missing", "attention"))]
        return {"steps": steps, "completed_at": saved["completed_at"], "started_at": saved["started_at"],
                "tutorial": saved["tutorial"], "choices": saved["choices"], "can_make_images": ready_required,
                "attention": attention,
                "show_onboarding": saved["completed_at"] is None}

    # ---- routes ----------------------------------------------------------------------------------------------------
    def r_setup(self, req):
        return self._setup_status(fresh=req.query.get("fresh") == "1")

    def r_setup_step(self, req, step):
        if step not in st.STEPS:
            raise ValidationError("Unknown setup step.")
        what = req.json(dict).get("status")
        if what == "reset":
            st.unmark(step)
        elif what == "skipped":
            st.mark(step, "skipped")
        elif what == "done":
            status = self._setup_status()
            cur = next(s for s in status["steps"] if s["id"] == step)
            if cur["state"] != "ready":
                raise _api_error()(409, "not_ready", "That step isn't working yet, so it can't be marked done.",
                                   {"summary": cur.get("summary")})
            st.mark(step, "done")
            # only the saved part changed: no need to check the whole installation a second time
            saved = st.load()
            for s_ in status["steps"]:
                rec_ = saved["steps"].get(s_["id"]) or {}
                s_["saved"], s_["saved_at"] = rec_.get("status"), rec_.get("at")
                s_["needs_repair"] = rec_.get("status") == "done" and s_["state"] not in ("ready", "working")
            return status
        else:
            raise ValidationError("status must be done, skipped or reset.")
        return self._setup_status()

    def r_setup_complete(self, req):
        # Parts that work now count as done, so if one stops working later only that part is offered again.
        for s_ in self._setup_status()["steps"]:
            if s_["state"] == "ready" and s_["saved"] != "done":
                st.mark(s_["id"], "done")
        st.complete()
        return self._setup_status()

    def r_setup_reopen(self, req):
        st.reopen()
        return self._setup_status()

    def r_setup_choice(self, req):
        b = req.json(dict)
        key = b.get("key")
        if key not in ("models", "assistant_key"):
            raise ValidationError("Unknown choice.")
        st.set_choice(key, b.get("value"))
        return self._setup_status()

    def r_setup_tutorial(self, req):
        try:
            st.tutorial(req.json(dict))
        except ValueError as e:
            raise ValidationError(str(e)) from None
        return st.load()["tutorial"]

    # Forge
    def r_setup_forge_use(self, req):
        from engine.forge import install as fi  # noqa: PLC0415
        p = str(req.json(dict).get("path") or "").strip()
        if not p or not fi.looks_like_forge(Path(p)):
            raise ValidationError("That folder doesn't contain Forge (no launch.py and modules_forge).")
        inst = fi.inspect(p)
        if not inst.is_neo:
            raise ValidationError("That's Forge, but not Forge Neo. Wumin needs the Neo version.")
        if not inst.venv_python:
            raise ValidationError("Forge Neo is there, but it hasn't been started once to set itself up. "
                                  "Start it once with webui-user.bat, or let Wumin install a fresh copy.")
        if not self.queue.idle():
            raise _api_error()(409, "busy", "Wait until the current picture is finished.")
        self.svc.update_app_settings({"forge": {"path": inst.path}})
        st.mark("forge", "done", {"path": inst.path})
        return self._setup_status()

    def r_setup_forge_install(self, req):
        target = str(req.json(dict).get("path") or default_target()).strip()
        try:
            return self.forge_installer.start(target)
        except InstallError as e:
            raise ValidationError(e.message) from None

    def r_setup_forge_install_get(self, req):
        q = req.query.get("check")
        return {**self.forge_installer.public(), **({"check": self.forge_installer.check_target(q)} if q else {})}

    def r_setup_forge_adetailer(self, req):
        """Add Face & Hands (ADetailer-Neo and its detector models) to the Forge Neo Wumin uses."""
        try:
            path = self.svc.forge_path()
        except ForgeNotFound:
            raise ValidationError("Set up Forge Neo first.") from None
        try:
            return self.forge_installer.add_adetailer(path)
        except InstallError as e:
            raise ValidationError(e.message) from None

    def r_setup_forge_install_cancel(self, req):
        return self.forge_installer.cancel()

    # Civitai
    def r_setup_civitai_test(self, req):
        out = self.r_credentials_test(type("R", (), {"json": lambda self_, t=None: {"provider": "civitai"}})())
        self._civitai_ok = (time.monotonic(), out)
        if out.get("ok"):
            st.mark("civitai", "done")
        return {**out, "setup": self._setup_status()}

    # Starter models
    def r_setup_models(self, req):
        body = req.json(dict)
        ids = body.get("models")
        with_styles = body.get("styles", True) is not False
        if not isinstance(ids, list) or not ids or not all(isinstance(x, str) for x in ids):
            raise ValidationError("Choose at least one model.")
        if not self._check_forge()["state"] == "ready":
            raise ValidationError("Set up Forge Neo first.")
        st.set_choice("models", ids)
        started, skipped, problems = [], [], []
        current = {m["id"]: m for m in starter.status(self.svc.library, self.svc.registry, self.downloads.list())}
        for m in starter.STARTER:
            if m["id"] not in ids:
                continue
            style_defs = {f["id"]: f for f in starter.style_files(m["family"], self.svc.registry)}
            wanted = list(current[m["id"]]["files"]) + (list(current[m["id"]]["styles"]["files"]) if with_styles else [])
            for fs in wanted:
                f = style_defs.get(fs["id"]) or starter.find(fs["id"])
                if fs["state"] == "installed":
                    skipped.append({"file": f["file_name"], "why": "already installed"})
                    continue
                if fs["state"] in ("queued", "downloading", "verifying", "installing"):
                    skipped.append({"file": f["file_name"], "why": "already downloading"})
                    continue
                if fs["state"] in ("paused", "failed") and fs.get("job"):
                    try:
                        self.downloads.resume(fs["job"]["id"]) if fs["state"] == "paused" else self.downloads.retry(fs["job"]["id"])
                        started.append({"file": f["file_name"], "how": "continued"})
                        continue
                    except EngineError:
                        pass
                try:
                    p = self._plan({**starter.plan_body(f), "peek": False})
                except EngineError as e:
                    problems.append({"file": f["file_name"], "message": e.message,
                                     "reason": (e.details or {}).get("reason") if isinstance(e.details, dict) else None})
                    continue
                if p.get("duplicate_of"):
                    skipped.append({"file": f["file_name"], "why": f"you already have it as {p['duplicate_of']}"})
                    continue
                if not p["enough_space"]:
                    problems.append({"file": f["file_name"], "message": "Not enough free disk space for this file."})
                    continue
                self.downloads.add(p)
                started.append({"file": f["file_name"], "how": "started", "bytes": p.get("total")})
        return {"started": started, "skipped": skipped, "problems": problems, "setup": self._setup_status()}

    # Prompt assistant: model download (Wumin's own resumable Hugging Face downloader into LM Studio's folder)
    def r_setup_assistant_download(self, req):
        key = str(req.json(dict).get("key") or "")
        m = rec.MODELS.get(key)
        if not m:
            raise ValidationError("Unknown model.")
        if self._llm_thread and self._llm_thread.is_alive():
            return self._llm
        self._llm = {"status": "running", "key": key, "label": m["label"], "bytes": 0, "total": m["approx_bytes"],
                     "message": "Preparing…", "started": time.time()}
        self._llm_thread = threading.Thread(target=self._llm_download, args=(m,), name="setup-llm", daemon=True)
        self._llm_thread.start()
        return self._llm

    def _llm_download(self, m: dict) -> None:
        from engine.lmstudio.hf_download import HFDownloader  # noqa: PLC0415

        def prog(p):
            self._llm.update(bytes=p.get("bytes", 0), total=p.get("total") or self._llm["total"], rate_bps=p.get("rate_bps"),
                             message="Downloading")
            self._broadcast({"type": "setup_llm", **self._llm})
        try:
            dl = HFDownloader()
            plan = dl.plan(m["repo"], quant=m["quant"], include_projector=False)
            self._llm.update(total=plan.total_bytes, bytes=plan.total_bytes - plan.remaining_bytes)
            res = dl.download(plan, confirm=True, on_progress=prog)
            if not res.get("ok"):
                raise EngineError("The download finished but didn't verify: " + ", ".join(r["status"] for r in res["files"]))
            self.svc.update_app_settings({"lmstudio": {"model": m["key"]}})
            self._llm.update(status="done", message="Downloaded and checked.", bytes=plan.total_bytes)
        except EngineError as e:
            self._llm.update(status="failed", message=e.message, hint=e.hint)
        except Exception as e:  # noqa: BLE001
            self._llm.update(status="failed", message=f"The download stopped: {e}. Choose Try again to continue it.")
        self._broadcast({"type": "setup_llm", **self._llm})

    def r_setup_assistant_use(self, req):
        key = str(req.json(dict).get("key") or "")
        keys, _ = self._llm_keys()
        if key not in keys:
            raise ValidationError("That model isn't in LM Studio.")
        self.svc.update_app_settings({"lmstudio": {"model": key}})
        st.mark("assistant_model", "done", {"model": key})
        return self._setup_status()

    def r_setup_assistant_server(self, req):
        """Start LM Studio's local server if it isn't running, then prove Wumin can use it: list models and load the
        chosen one (and unload it again if this check loaded it)."""
        lm = self.svc.lm()
        try:
            res = lm.ensure_server()
        except EngineError as e:
            raise _api_error()(503, "lmstudio_unavailable", e.message, {"hint": e.hint})
        if res.get("started"):
            self.svc.lm_server_started_here = True
        status = self._setup_status(fresh=True)
        model = next(s for s in status["steps"] if s["id"] == "assistant_model").get("model")
        test = {"server": True, "model": model, "loaded": False}
        if model:
            try:
                m = lm.get_model(model)
                was_loaded = bool(m.get("loaded_instances"))
                if not was_loaded:
                    self.svc.arbiter().prepare_for_llm(m)     # frees Forge's model first if video memory is short
                    out = lm.load(model, int(self.svc.settings["lmstudio"].get("context_length") or 8192))
                    test["loaded"] = True
                    iid = out.get("instance_id")
                    if iid:
                        lm.unload_instance(iid)
                test["ok"] = True
            except EngineError as e:
                test.update(ok=False, message=e.message)
        if test.get("ok"):
            st.mark("assistant_server", "done", {"started_by_wumin": bool(res.get("started"))})
            if model:
                st.mark("assistant_model", "done", {"model": model})
        return {"test": test, "started": bool(res.get("started")), "setup": self._setup_status()}

    def r_setup_open(self, req):
        """Open one of the guide's web pages in the default browser (only these fixed addresses)."""
        which = req.json(dict).get("page")
        url = {"lmstudio": LM_DOWNLOAD_URL, "civitai_keys": CIVITAI_KEYS_URL,
               "civitai_signup": "https://civitai.com/login"}.get(which)
        if not url:
            raise ValidationError("Unknown page.")
        import webbrowser  # noqa: PLC0415
        return {"opened": bool(webbrowser.open(url)), "url": url}


SETUP_ROUTES = [
    ("GET", r"/setup", "r_setup"), ("POST", r"/setup/steps/([a-z_]+)", "r_setup_step"),
    ("POST", r"/setup/complete", "r_setup_complete"), ("POST", r"/setup/reopen", "r_setup_reopen"),
    ("POST", r"/setup/choice", "r_setup_choice"), ("PUT", r"/setup/tutorial", "r_setup_tutorial"),
    ("POST", r"/setup/forge/use", "r_setup_forge_use"), ("GET", r"/setup/forge/install", "r_setup_forge_install_get"),
    ("POST", r"/setup/forge/install", "r_setup_forge_install"),
    ("POST", r"/setup/forge/install/cancel", "r_setup_forge_install_cancel"),
    ("POST", r"/setup/forge/adetailer", "r_setup_forge_adetailer"),
    ("POST", r"/setup/civitai/test", "r_setup_civitai_test"), ("POST", r"/setup/models", "r_setup_models"),
    ("POST", r"/setup/assistant/download", "r_setup_assistant_download"),
    ("POST", r"/setup/assistant/use", "r_setup_assistant_use"),
    ("POST", r"/setup/assistant/server", "r_setup_assistant_server"), ("POST", r"/setup/open", "r_setup_open"),
]
