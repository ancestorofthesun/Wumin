"""Single-GPU job queue.

One worker thread runs GPU jobs strictly one at a time, in submission order. Every job has a state
(queued -> running -> completed | cancelled | failed), live progress, a bounded event log, and a cancel flag.

Failure handling:
  * a job that raises is marked failed; the worker keeps going with the next job;
  * a job that exceeds its timeout is cancelled (Forge is interrupted) and marked failed with code "timeout";
  * history rows are written by the job itself (run_generate); on start-up the queue marks rows that a crashed
    process left half-way (pending/assisting/generating) as "interrupted", so history never claims work is in flight.

Forge lifecycle: the engine-owned Forge stays running between jobs by default. Optional, off by default:
  forge.idle_stop_minutes > 0  -> stop the engine-owned Forge after that much idle time;
  forge.stop_owned_on_exit     -> stop it when the queue shuts down.
A Forge the user started is never stopped by the queue.
"""
from __future__ import annotations

import collections
import itertools
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Callable

from engine.errors import EngineError

EVENT_BUFFER = 2000
STATES = ("queued", "running", "completed", "cancelled", "failed")
TERMINAL = ("completed", "cancelled", "failed")
_seq = itertools.count(1)


@dataclass
class Job:
    kind: str
    request: dict
    id: str = field(default_factory=lambda: "job_" + uuid.uuid4().hex[:10])
    seq: int = field(default_factory=lambda: next(_seq))
    state: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    progress: dict = field(default_factory=dict)
    stage: str | None = None
    history_id: str | None = None
    result: dict | None = None
    error: dict | None = None
    events: collections.deque = field(default_factory=lambda: collections.deque(maxlen=300))
    cancel_event: threading.Event = field(default_factory=threading.Event)
    timeout_s: float = 1800.0

    def to_dict(self, *, events: bool = False) -> dict:
        d = {"id": self.id, "kind": self.kind, "state": self.state, "stage": self.stage, "request": self.request,
             "created_at": self.created_at, "started_at": self.started_at, "finished_at": self.finished_at,
             "progress": self.progress, "history_id": self.history_id, "result": self.result, "error": self.error,
             "cancel_requested": self.cancel_event.is_set()}
        if events:
            d["events"] = list(self.events)
        return d


class JobQueue:
    def __init__(self, svc, runners: dict[str, Callable] | None = None, *, default_timeout_s: float = 1800.0,
                 recover_history: bool = True):
        self.svc = svc
        self.runners = runners or {}
        self.default_timeout_s = default_timeout_s
        self._jobs: dict[str, Job] = {}
        self._pending: collections.deque[str] = collections.deque()
        self._cv = threading.Condition()
        self._listeners: list[Callable[[dict], None]] = []
        self._stop = False
        self._current: Job | None = None
        self._last_activity = time.monotonic()
        self._idle_unloaded = False
        self.idle_unload_report: dict | None = None
        self.exit_report: dict | None = None
        # Every event gets a sequence number; the newest EVENT_BUFFER events are kept so a UI that lost its WebSocket
        # can ask for exactly what it missed (GET /events?after=<seq>). instance_id changes on every engine start.
        self.instance_id = uuid.uuid4().hex[:12]
        self._seq = 0
        self._seq_lock = threading.Lock()
        self._recent: collections.deque = collections.deque(maxlen=EVENT_BUFFER)
        self.recovered = self._recover_history() if recover_history else []
        self._worker = threading.Thread(target=self._loop, name="gpu-worker", daemon=True)
        self._worker.start()
        self._watchdog = threading.Thread(target=self._watch, name="job-watchdog", daemon=True)
        self._watchdog.start()

    # ---- public --------------------------------------------------------------
    def submit(self, kind: str, request: dict, *, timeout_s: float | None = None) -> Job:
        if kind not in self.runners:
            raise EngineError(f"Unknown job kind '{kind}'.")
        job = Job(kind=kind, request=request, timeout_s=timeout_s or self.default_timeout_s)
        with self._cv:
            if self._stop:
                raise EngineError("The job queue is shutting down.")
            self._jobs[job.id] = job
            self._pending.append(job.id)
            self._cv.notify_all()
        self._emit(job, "state", {"state": "queued", "position": self.position(job.id)})
        return job

    def get(self, jid: str) -> Job | None:
        return self._jobs.get(jid)

    def list(self, limit: int = 50) -> list[dict]:
        jobs = sorted(self._jobs.values(), key=lambda j: j.seq, reverse=True)[:limit]
        return [j.to_dict() | {"position": self.position(j.id)} for j in jobs]

    def position(self, jid: str) -> int | None:
        """0 = running, 1.. = place in line, None = finished."""
        j = self._jobs.get(jid)
        if not j or j.state in TERMINAL:
            return None
        if j.state == "running":
            return 0
        with self._cv:
            try:
                return list(self._pending).index(jid) + 1
            except ValueError:
                return None

    def cancel(self, jid: str) -> Job:
        job = self._jobs.get(jid)
        if not job:
            raise KeyError(jid)
        with self._cv:
            if job.state == "queued":
                try:
                    self._pending.remove(jid)
                except ValueError:
                    pass
                job.cancel_event.set()
                self._finish(job, "cancelled", error={"code": "cancelled", "message": "Cancelled before it started."})
                return job
        if job.state == "running":
            job.cancel_event.set()
            self._emit(job, "log", {"msg": "Cancellation requested; interrupting."})
        return job

    def wait(self, jid: str, timeout: float | None = None) -> Job:
        end = None if timeout is None else time.monotonic() + timeout
        with self._cv:
            while self._jobs[jid].state not in TERMINAL:
                left = None if end is None else end - time.monotonic()
                if left is not None and left <= 0:
                    break
                self._cv.wait(left if left is not None else 1.0)
        return self._jobs[jid]

    @property
    def last_seq(self) -> int:
        return self._seq

    def events_after(self, seq: int) -> dict:
        """Events newer than `seq`. `complete` is False when some were already dropped from the buffer; the UI then
        re-reads /jobs instead of trusting the replay."""
        with self._seq_lock:
            evs = [e for e in self._recent if e["seq"] > seq]
            oldest = self._recent[0]["seq"] if self._recent else self._seq + 1
        return {"instance_id": self.instance_id, "last_seq": self._seq, "events": evs,
                "complete": seq >= oldest - 1}

    def subscribe(self, fn: Callable[[dict], None]) -> Callable[[], None]:
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def idle(self) -> bool:
        return self._current is None and not self._pending

    def shutdown(self, *, cancel_running: bool = True, wait_s: float = 30.0) -> None:
        with self._cv:
            self._stop = True
            for jid in list(self._pending):
                job = self._jobs[jid]
                self._finish(job, "cancelled", error={"code": "shutdown", "message": "Engine shut down before it started."})
            self._pending.clear()
            self._cv.notify_all()
        if cancel_running and self._current:
            self._current.cancel_event.set()
        self._worker.join(wait_s)
        if self.svc is not None and self.svc.stop_started_on_exit():
            self.exit_report = {"forge": self._stop_owned_forge("shutdown"), "lmstudio": self.svc.release_lmstudio()}

    # ---- internals ----------------------------------------------------------
    def _emit(self, job: Job, kind: str, data: dict) -> None:
        with self._seq_lock:
            self._seq += 1
            ev = {"seq": self._seq, "type": kind, "job_id": job.id, "job_kind": job.kind, "t": round(time.time(), 3),
                  "data": data}
            self._recent.append(ev)
        job.events.append(ev)
        for fn in list(self._listeners):
            try:
                fn(ev)
            except Exception:  # noqa: BLE001 - a broken listener must not break the job
                pass

    def _finish(self, job: Job, state: str, *, result=None, error=None) -> None:
        job.state = state
        job.finished_at = time.time()
        job.result = result
        job.error = error
        self._last_activity = time.monotonic()
        self._idle_unloaded = False
        self._emit(job, "state", {"state": state, "error": error})
        with self._cv:
            self._cv.notify_all()

    def _on_event(self, job: Job, kind: str, data: dict) -> None:
        if kind == "job":
            job.history_id = data.get("id")
        elif kind == "progress":
            job.progress = data
        if kind in ("forge", "settings", "assist", "intent", "prompt", "progress"):
            job.stage = {"forge": "forge_ready", "settings": "settings", "assist": "assisting", "intent": "intent",
                         "prompt": "prompt_compiled", "progress": "generating"}[kind]
        self._emit(job, kind, data)

    def _loop(self) -> None:
        while True:
            with self._cv:
                while not self._pending and not self._stop:
                    self._cv.wait(1.0)
                if self._stop and not self._pending:
                    return
                job = self._jobs[self._pending.popleft()]
                if job.state != "queued":
                    continue
                job.state = "running"
                job.started_at = time.time()
                self._current = job
            self._emit(job, "state", {"state": "running"})
            runner = self.runners[job.kind]
            try:
                result = runner(self.svc, job.request, lambda k, d, j=job: self._on_event(j, k, d), job.cancel_event)
                if job.cancel_event.is_set() and job.error is None:
                    self._finish(job, "cancelled", result=result, error={"code": "cancelled", "message": "Cancelled."})
                else:
                    self._finish(job, "completed", result=result)
            except EngineError as e:
                err = job.error or e.to_dict()
                state = "failed" if err.get("code") == "timeout" else ("cancelled" if job.cancel_event.is_set() else "failed")
                self._finish(job, state, error=err)
            except Exception as e:  # noqa: BLE001 - never let one job kill the worker
                self._finish(job, "failed", error={"code": "unexpected", "message": f"{type(e).__name__}: {e}",
                                                   "trace": traceback.format_exc(limit=6)})
            finally:
                self._current = None

    def _watch(self) -> None:
        while not self._stop:
            time.sleep(1.0)
            job = self._current
            if job and job.started_at and time.time() - job.started_at > job.timeout_s and not job.cancel_event.is_set():
                job.error = {"code": "timeout", "message": f"Job exceeded {job.timeout_s:.0f} s and was interrupted."}
                job.cancel_event.set()
                self._emit(job, "log", {"msg": job.error["message"]})
            if self.svc is not None and self.idle():
                f = self.svc.settings["forge"]
                quiet = time.monotonic() - self._last_activity
                mins = float(f.get("idle_stop_minutes") or 0)
                if mins > 0 and quiet > mins * 60:
                    self._stop_owned_forge("idle")
                    self._last_activity = time.monotonic()
                    self._idle_unloaded = False
                    continue
                umins = float(f.get("idle_unload_minutes") or 0)
                if umins > 0 and quiet > umins * 60 and not self._idle_unloaded:
                    self._idle_unloaded = True
                    self.idle_unload_report = self._unload_owned_checkpoint()

    def _unload_owned_checkpoint(self) -> dict:
        """Idle release: free the video memory held by the model of the Forge Wumin started. Forge keeps running;
        the next image reloads the model. A user-started Forge is left exactly as it is."""
        try:
            from engine.forge.client import ForgeClient  # noqa: PLC0415
            st = self.svc.forge_manager().status_light() or self.svc.forge_manager().status()
            inst = st.get("instance") or {}
            if not (st.get("running") and inst.get("owned")):
                return {"unloaded": False, "reason": "no Forge started by Wumin"}
            ForgeClient(inst["url"], timeout=60).unload_checkpoint()
            return {"unloaded": True, "t": time.time()}
        except Exception as e:  # noqa: BLE001 - best effort
            return {"unloaded": False, "error": str(e)}

    def _stop_owned_forge(self, reason: str) -> dict | None:
        """Stop Forge only if this engine launched it (ForgeManager.stop refuses a user-started Forge)."""
        try:
            mgr = self.svc.forge_manager()
            st = mgr.status_light() or mgr.status()   # no process scan when the answer is already clear
            if st.get("running") and (st.get("instance") or {}).get("owned"):
                return {"reason": reason, **mgr.stop()}
        except Exception:  # noqa: BLE001 - best effort
            return None
        return {"stopped": False, "reason": reason}

    def _recover_history(self) -> list[str]:
        hist = getattr(self.svc, "history", None)
        if hist is None:
            return []
        return hist.mark_interrupted()


# ---- runners --------------------------------------------------------------------
def run_generate_job(svc, request: dict, on_event, cancel_event) -> dict:
    from engine.jobs.generate import GenerateRequest, run_generate  # noqa: PLC0415
    rec = run_generate(svc, GenerateRequest(**request), on_event=on_event, cancel_event=cancel_event)
    return {"history_id": rec["id"], "image": rec["image"], "seed": rec["seed"], "positive": rec["positive"],
            "negative": rec["negative"], "timings": rec["timings"], "safety": rec["safety"], "warnings": rec["warnings"],
            "recommendations": rec["recommendations"]}


def run_interpret_job(svc, request: dict, on_event, cancel_event) -> dict:
    """LLM intent extraction only (GPU work, so it goes through the queue). Recommendations are never applied."""
    from engine.prompting import intent as intent_mod  # noqa: PLC0415
    r, arch, _ = svc.resolve(request.get("preset"), request.get("overrides") or {})
    loras = svc.selected_loras(r)
    lm = svc.require_lm()
    model = lm.choose_model(request.get("llm_model") or svc.settings["lmstudio"].get("model"))
    arb = svc.arbiter()
    arb.prepare_for_llm(model)
    svc.load_llm(lm, model["key"], int(svc.settings["lmstudio"]["context_length"]))
    on_event("log", {"msg": f"LLM {model['key']} loaded"})
    from types import SimpleNamespace  # noqa: PLC0415
    from engine import creative  # noqa: PLC0415
    _, _, ckpt = svc.resolve(request.get("preset"), request.get("overrides") or {})
    crea = creative.apply(svc=svc, req=SimpleNamespace(description=request["description"], scene=None, appearance=None),
                          resolved=r, arch=arch, ckpt=ckpt)
    intent, recs, meta = intent_mod.extract(lm, model, request["description"], arch,
                                            [{"id": s["id"], "weight": s["weight"], "category": s["category"]} for s in loras],
                                            svc.lora_catalog(arch["id"]), locks=r.settings.get("intent_locks"),
                                            extra=crea["llm_extra"])
    from engine.prompting import lora_advice  # noqa: PLC0415
    recs, rejected = lora_advice.vet(recs, description=request["description"], selected=loras,
                                     profiles=svc.lora_profiles(arch["id"]), architecture=arch["id"])
    meta = {**(meta or {}), "recommendations_rejected": rejected}
    on_event("intent", {"intent": intent.to_dict(), "recommendations": recs, "meta": meta})
    return {"intent": intent.to_dict(), "recommendations_not_applied": recs, "meta": meta, "llm_left_loaded": True}


def run_upscale_job(svc, request: dict, on_event, cancel_event) -> dict:
    """Upscale an image from this app's history with a Forge upscaler (ESRGAN-type, no diffusion).

    The source is never modified; the result is a new history entry that keeps the source's description, seed,
    model, sampling and LoRAs (so "Reuse settings" still works) plus the upscale settings. Forge's extras endpoint
    reports no progress and cannot be interrupted part-way: a cancel takes effect when Forge returns, and the
    result is then discarded."""
    from engine.errors import GenerationError, ValidationError  # noqa: PLC0415
    from engine.jobs.generate import load_history_image  # noqa: PLC0415
    from engine.storage.png import set_text, verify_png  # noqa: PLC0415
    hist = svc.history
    src_id = request["source_history_id"]
    src = load_history_image(svc, src_id)
    src_row = hist.get(src_id) or {}
    s = verify_png(src)
    out_w, out_h = round(s["width"] * request["scale"]), round(s["height"] * request["scale"])
    if max(out_w, out_h) > UPSCALE_MAX_SIDE or out_w * out_h > UPSCALE_MAX_PIXELS:
        raise ValidationError(f"{out_w} x {out_h} is larger than Wumin allows ({UPSCALE_MAX_SIDE} px on the long side). "
                              "Choose a smaller factor.", details={"width": out_w, "height": out_h})
    jid = hist.create(src_row.get("description") or f"upscale of {src_id}", src_row.get("preset"))
    on_event("job", {"id": jid})
    try:
        inst, forge = svc.ensure_forge(on_log=lambda m: on_event("log", {"msg": m}))
        ups = forge.upscalers()
        if request["upscaler"] not in ups:
            raise ValidationError(f"The upscaler '{request['upscaler']}' isn't installed in Forge.",
                                  details={"available": ups})
        arb = svc.arbiter(forge)
        arb.prepare_for_generation()
        hist.update(jid, status="generating")
        on_event("progress", {"phase": "upscaling", "upscaler": request["upscaler"], "scale": request["scale"],
                              "width": out_w, "height": out_h})
        t = time.time()
        out = forge.extra_single_image(src, upscaler=request["upscaler"], scale=request["scale"])
        arb.after_generation()
        if cancel_event.is_set():
            raise GenerationError("Upscale was cancelled.")
        chk = verify_png(out)
        if not chk["ok"]:
            raise GenerationError(f"Upscaled PNG failed verification: {chk.get('error')}", details=chk)
        # keep the source's generation parameters in the file, with the upscale noted after them
        params = (src_row.get("infotext") or "").strip()
        note = f"Upscaled: {request['upscaler']} x{request['scale']:g} from {s['width']}x{s['height']} (Wumin, source {src_id})"
        out = set_text(out, "parameters", f"{params}\n{note}" if params else note)
        path = hist.save_image(jid, out)
        rec = {"id": jid, "mode": "upscale", "source_history_id": src_id, "upscaler": request["upscaler"],
               "scale": request["scale"], "seconds": round(time.time() - t, 2),
               "source": {"width": s["width"], "height": s["height"], "seed": src_row.get("seed")},
               "image": {"path": str(path), "width": chk["width"], "height": chk["height"], "bytes": chk["bytes"]},
               "forge": inst.to_dict()}
        side = hist.save_sidecar(jid, path, rec)
        src_settings = src_row.get("settings") if isinstance(src_row.get("settings"), dict) else {}
        keep = {k: src_row.get(k) for k in ("seed", "checkpoint", "sampler", "scheduler", "steps", "cfg_scale", "shift",
                                            "positive", "negative", "infotext") if src_row.get(k) is not None}
        hist.update(jid, status="done", image_path=str(path), sidecar_path=str(side), width=chk["width"],
                    height=chk["height"], loras=src_row.get("loras"), timings={"total_s": rec["seconds"]}, **keep,
                    settings={**src_settings, "mode": "upscale", "source_history_id": src_id,
                              "upscale": {"upscaler": request["upscaler"], "scale": request["scale"],
                                          "from": [s["width"], s["height"]]}})
        on_event("done", {"image": str(path)})
        return {"history_id": jid, "image": rec["image"], "seconds": rec["seconds"]}
    except EngineError as e:
        hist.update(jid, status="cancelled" if cancel_event.is_set() else "failed", error=e.to_dict())
        raise


UPSCALE_MAX_SIDE = 8192
UPSCALE_MAX_PIXELS = 40_000_000


DEFAULT_RUNNERS = {"generate": run_generate_job, "interpret": run_interpret_job, "upscale": run_upscale_job}
