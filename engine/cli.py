"""Command-line interface:  python -m engine <command>   (or tools\\engine.bat <command>)

  doctor                       Environment report (writes data/doctor/environment_report.*)
  status                       Forge / LM Studio / GPU state
  models [--start-forge]       checkpoints, modules, LoRAs, samplers... and LM Studio models
  generate "text" [options]    full txt2img job into data/outputs (+ history)
  intent "text" [--lora ..]    LLM intent + recommendations only (no image)
  forge status|start|stop|cleanup [--yes]
  llm list|load|unload|plan|download|fallback
  presets list|show|duplicate|delete|save
  defaults show|set|unset
  config show [--preset ..]    resolved settings with provenance
  history list|show
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

from engine import __version__
from engine.errors import EngineError


def _p(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _parse_lora(s: str) -> dict:
    name, _, w = s.rpartition(":")
    if name and w:
        try:
            return {"id": name, "weight": float(w)}
        except ValueError:
            pass
    return {"id": s}


def _value(v: str):
    try:
        return json.loads(v)
    except ValueError:
        return v


def _overrides(a) -> dict:
    o = {}
    for k in ("steps", "width", "height", "seed", "sampler", "scheduler", "checkpoint"):
        if getattr(a, k, None) is not None:
            o[k] = getattr(a, k)
    if getattr(a, "cfg", None) is not None:
        o["cfg_scale"] = a.cfg
    if getattr(a, "shift", None) is not None:
        o["shift"] = a.shift
    if getattr(a, "lora", None):
        o["loras"] = [_parse_lora(x) for x in a.lora]
    if getattr(a, "no_loras", False):
        o["loras"] = []
    if getattr(a, "negative", None):
        o["negative_extra"] = [x.strip() for x in a.negative.split(",") if x.strip()]
    return o


def _gen_args(p):
    p.add_argument("--preset", default="anima-default")
    p.add_argument("--lora", action="append", help="name[:weight]; replaces the preset's LoRAs (repeatable)")
    p.add_argument("--no-loras", action="store_true")
    for k, t in (("steps", int), ("width", int), ("height", int), ("seed", int), ("cfg", float), ("shift", float)):
        p.add_argument(f"--{k}", type=t)
    p.add_argument("--sampler")
    p.add_argument("--scheduler")
    p.add_argument("--checkpoint")
    p.add_argument("--negative", help="extra negative terms, comma separated")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="engine", description=f"Wumin engine {__version__}")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor")
    sub.add_parser("status")
    m = sub.add_parser("models")
    m.add_argument("--start-forge", action="store_true")
    g = sub.add_parser("generate")
    g.add_argument("description")
    _gen_args(g)
    g.add_argument("--assist", choices=["auto", "on", "off"], default="auto")
    g.add_argument("--llm")
    i = sub.add_parser("intent")
    i.add_argument("description")
    _gen_args(i)
    i.add_argument("--llm")
    i.add_argument("--keep-loaded", action="store_true")
    f = sub.add_parser("forge")
    f.add_argument("action", choices=["status", "start", "stop", "cleanup"])
    f.add_argument("--yes", action="store_true", help="confirm cleanup")
    f.add_argument("--include-ui", action="store_true", help="cleanup also covers Forge web UIs running without the API")
    f.add_argument("--include-user", action="store_true", help="stop: also stop a Forge the engine did not start")
    st = sub.add_parser("selftest")
    st.add_argument("which", choices=["interrupt", "api", "workflows"])
    st.add_argument("--llm", help="api: LM Studio model key to use")
    st.add_argument("--after", type=float, default=4.0)
    sv = sub.add_parser("serve", help="run the local HTTP/WebSocket API (127.0.0.1 only)")
    sv.add_argument("--port", type=int, default=0, help="0 = let the OS pick a free port")
    sv.add_argument("--parent-pid", type=int, help="shut down when this process (the desktop app) is gone")
    sv.add_argument("--ready-json", action="store_true", help="print one JSON line per lifecycle event on stdout")
    cb = sub.add_parser("calibrate", help="fixed-seed LoRA weight sweep (baseline + a few weights)")
    cb.add_argument("lora", help="LoRA id, or 'all' for every LoRA with a built-in plan")
    cb.add_argument("--weights", help="comma-separated weights (default: the built-in plan)")
    l = sub.add_parser("llm")
    l.add_argument("action", choices=["list", "load", "unload", "plan", "download", "fallback", "verify", "profile", "bench"])
    l.add_argument("target", nargs="?", help="model key (load) or HF repo publisher/name (plan/download)")
    l.add_argument("--quant", default="Q4_K_M")
    l.add_argument("--file")
    l.add_argument("--no-projector", action="store_true")
    l.add_argument("--yes", action="store_true", help="confirm download")
    l.add_argument("--runs", type=int, default=3, help="profile: measured speed runs")
    l.add_argument("--models", help="bench: comma-separated model keys")
    l.add_argument("--repeats", type=int, default=2, help="bench: runs per golden case")
    l.add_argument("--cycle", action="store_true", help="profile: also run an LLM-assisted generation and reload the LLM")
    pr = sub.add_parser("presets")
    pr.add_argument("action", choices=["list", "show", "duplicate", "delete", "save"])
    pr.add_argument("id", nargs="?")
    pr.add_argument("new_id", nargs="?")
    pr.add_argument("--name")
    pr.add_argument("--from-file")
    pr.add_argument("--overwrite", action="store_true")
    d = sub.add_parser("defaults")
    d.add_argument("action", choices=["show", "set", "unset"])
    d.add_argument("key", nargs="?")
    d.add_argument("value", nargs="?")
    d.add_argument("--architecture")
    c = sub.add_parser("config")
    c.add_argument("action", choices=["show"])
    _gen_args(c)
    h = sub.add_parser("history")
    h.add_argument("action", choices=["list", "show"])
    h.add_argument("id", nargs="?")
    h.add_argument("--limit", type=int, default=20)
    return ap


def _events_printer(as_json: bool):
    last = {"pct": -1}

    def on(kind, data):
        if as_json:
            print(json.dumps({"event": kind, **data}, default=str), flush=True)
            return
        if kind == "progress":
            pct = int((data.get("progress") or 0) * 100)
            if pct != last["pct"] and data.get("steps"):
                last["pct"] = pct
                print(f"  progress {pct:3d}%  step {data.get('step')}/{data.get('steps')}  t={data.get('t')}s", flush=True)
        elif kind == "log":
            print(f"  {data['msg']}", flush=True)
        elif kind == "forge":
            print(f"Forge: {data['url']} ({'engine-owned' if data['owned'] else 'attached, user-started'}; "
                  f"params.txt {'untouched' if data.get('no_prompt_history') else 'rewritten by Forge'})", flush=True)
        elif kind == "settings":
            s = data["settings"]
            print(f"Settings: {s['sampler']}/{s['scheduler']} steps {s['steps']} cfg {s['cfg_scale']} shift {s.get('shift')} "
                  f"{s['width']}x{s['height']} seed {s['seed']}", flush=True)
            for w in data["warnings"]:
                print(f"  warning: {w}")
        elif kind == "intent":
            print("Intent: " + json.dumps(data["intent"], ensure_ascii=False))
            print(f"  ({data['meta'].get('elapsed_s')}s, model {data['meta'].get('model')}, reasoning disabled: {data['meta'].get('reasoning_disabled')})")
            if data["recommendations"]:
                print("Recommendations (advice only - NOT applied):")
                for r in data["recommendations"]:
                    print(f"  - [{r['type']}] {r.get('lora_id') or ''} {r.get('suggested_weight') or ''}: {r['reason']}")
        elif kind == "prompt":
            print("Positive:\n  " + data["positive"].replace("\n", "\n  "))
            print("Negative:\n  " + data["negative"])
            for w in data["warnings"]:
                print(f"  warning: {w}")
        elif kind == "done":
            print(f"Saved: {data['image']}  (seed {data['seed']})")
            print("Safety: " + json.dumps(data["safety"]))
            print("Timings: " + json.dumps(data["timings"]))
        elif kind == "error":
            print(f"ERROR [{data['code']}]: {data['message']}" + (f"\n  hint: {data['hint']}" if data.get("hint") else ""))
    return on


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return _dispatch(a)
    except EngineError as e:
        if a.json:
            _p({"error": e.to_dict()})
        else:
            print(f"ERROR [{e.code}]: {e.message}", file=sys.stderr)
            if e.hint:
                print(f"  hint: {e.hint}", file=sys.stderr)
            if e.details:
                print("  details: " + json.dumps(e.details, default=str)[:1500], file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130


def _dispatch(a) -> int:
    from engine.api.service import EngineService
    from engine.config import store

    if a.cmd == "doctor":
        from engine.diagnostics.doctor import collect, summarize, write_reports
        from engine.paths import PROJECT_ROOT
        r = collect()
        write_reports(r, PROJECT_ROOT / "data" / "doctor" / "environment_report.json", PROJECT_ROOT / "data" / "doctor" / "environment_report.md")
        _p(r) if a.json else print(summarize(r))
        return 0

    if a.cmd == "presets":
        if a.action == "list":
            _p(store.list_presets())
        elif a.action == "show":
            _p(store.load_preset(a.id))
        elif a.action == "duplicate":
            print(store.duplicate_preset(a.id, a.new_id, a.name))
        elif a.action == "delete":
            store.delete_preset(a.id)
            print(f"deleted {a.id}")
        elif a.action == "save":
            data = json.loads(Path(a.from_file).read_text(encoding="utf-8"))
            print(store.save_preset(a.id, data, overwrite=a.overwrite))
        return 0

    if a.cmd == "defaults":
        if a.action == "show":
            _p(store.load_user_defaults())
        elif a.action == "set":
            _p(store.set_user_default(a.key, _value(a.value), a.architecture))
        else:
            _p(store.set_user_default(a.key, None, a.architecture))
        return 0

    svc = EngineService()

    if a.cmd == "status":
        _p(svc.status())
        return 0
    if a.cmd == "models":
        _p(svc.models(start_forge=a.start_forge))
        return 0
    if a.cmd == "config":
        r, arch, ckpt = svc.resolve(a.preset, _overrides(a))
        _p({**r.to_dict(), "checkpoint_profile": ckpt["id"],
            "loras": [{k: v for k, v in s.items() if k != "profile"} for s in svc.selected_loras(r)]})
        return 0
    if a.cmd == "history":
        _p(svc.history.list(a.limit) if a.action == "list" else svc.history.get(a.id))
        return 0

    if a.cmd == "forge":
        mgr = svc.forge_manager()
        if a.action == "status":
            _p(mgr.status())
        elif a.action == "start":
            inst = mgr.ensure_running(on_log=print)
            _p(inst.to_dict())
        elif a.action == "stop":
            _p(mgr.stop(include_user=a.include_user))
        else:
            res = mgr.cleanup_stale(confirm=a.yes, include_ui=a.include_ui)
            if not a.yes:
                print("Forge processes that cleanup would stop" + (" (incl. web UIs without API):" if a.include_ui else " (listening on nothing):"))
                for p in res["would_stop"]:
                    print(f"  pid {p['pid']}  state {p['state']}  ports {p.get('listening_ports')}  age {p.get('age_s')}s  {p.get('command_line')}")
                print("Nothing stopped. Re-run with --yes to stop them." if res["would_stop"] else "  (none)")
            else:
                _p(res)
        return 0

    if a.cmd == "serve":
        from engine.api.runtime import serve_sidecar
        return serve_sidecar(svc, port=a.port, parent_pid=a.parent_pid, ready_json=a.ready_json)

    if a.cmd == "llm":
        from engine.lmstudio.hf_download import HFDownloader, lms_fallback_download
        if a.action in ("plan", "download"):
            dl = HFDownloader()
            plan = dl.plan(a.target, quant=a.quant, filename=a.file, include_projector=not a.no_projector)
            pd = plan.to_dict()
            print(f"Repo {plan.repo} -> {plan.dest_dir}")
            for f in plan.files:
                print(f"  {f.path}: {f.size / 1024**3:.2f} GB [{f.state}]")
            print(f"Total {plan.total_bytes / 1024**3:.2f} GB, to download {plan.remaining_bytes / 1024**3:.2f} GB, "
                  f"free {plan.free_bytes / 1024**3:.1f} GB, enough space: {plan.enough_space}")
            for n in plan.notes:
                print(f"  note: {n}")
            if a.action == "plan":
                return 0
            if not a.yes:
                print("Not downloading: re-run with --yes to confirm.")
                return 1
            res = dl.download(plan, confirm=True, on_progress=lambda e: print(
                f"  {e['file']}: {e['bytes'] / 1024**2:.0f}/{e['total'] / 1024**2:.0f} MiB  {e['rate_bps'] / 1024**2:.1f} MiB/s", flush=True))
            _p(res)
            from engine.lmstudio.hf_download import record_manifest
            print(f"Manifest: {record_manifest(plan, res, quant=a.quant)}")
            lm = svc.lm()
            if lm.ping():
                keys = [m["key"] for m in lm.llms()]
                print(f"LM Studio now lists: {keys}")
            else:
                print("LM Studio server not running: the model will appear when LM Studio next scans its folder.")
            return 0 if res["ok"] else 3
        if a.action == "fallback":
            if not a.yes:
                print("Re-run with --yes to let LM Studio download it.")
                return 1
            _p(lms_fallback_download(a.target, a.quant))
            return 0
        if a.action == "verify":
            # Re-hash every file the engine downloaded for this repo and compare with the Hugging Face SHA-256.
            from engine.config.store import read_json
            from engine.lmstudio import profile as prof
            from engine.paths import config_dir
            entry = read_json(config_dir() / "llm_models.json", {"models": {}})["models"].get(a.target)
            if not entry:
                print(f"No engine download recorded for {a.target}.")
                return 2
            ok = True
            for f in entry["files"]:
                dest = Path(entry["dest_dir"]) / Path(f["path"]).name
                t0 = time.monotonic()
                got = prof.sha256_file(dest) if dest.exists() else None
                match = got == f["sha256"]
                ok &= match
                print(f"  {dest.name}: expected {f['sha256']}\n  {' ' * len(dest.name)}  actual   {got}  -> {'MATCH' if match else 'MISMATCH'} ({time.monotonic() - t0:.0f} s)")
            return 0 if ok else 3
        if a.action == "bench":
            from engine.lmstudio import benchmark
            keys = [k.strip() for k in (a.models or a.target or "").split(",") if k.strip()]
            res = benchmark.run(svc, keys, repeats=a.repeats)
            _p({k: {"load_s": m["load_s"], **m["summary"]} for k, m in res["models"].items()})
            print(f"Report: {res['report']}")
            return 0
        if a.action == "profile":
            from engine.lmstudio import install as lms_install
            from engine.lmstudio import profile as prof
            others = [prof.file_fingerprint(lms_install.models_dir() / g["path"]) for g in lms_install.gguf_files_on_disk()]
            res = prof.profile_model(svc, a.target, runs=a.runs)
            if a.cycle:
                res["arbiter_cycle"] = prof.arbiter_cycle(svc, a.target)
            after = [prof.file_fingerprint(lms_install.models_dir() / g["path"]) for g in lms_install.gguf_files_on_disk()]
            res["other_models_untouched"] = all(o in after for o in others)
            path = prof.record(a.target, res)
            summary = {k: res.get(k) for k in ("model", "load_s", "vram_cost_mib", "ram_cost_mib", "lmstudio_private_delta_mib",
                                               "vram_released_mib", "speed", "other_models_untouched")}
            summary["intent_ok"] = res["intent_check"].get("ok")
            summary["intent_s"] = res["intent_check"].get("elapsed_s")
            summary["gpu_offload"] = (res.get("instance_config") or {}).get("gpu_offload") or (res.get("instance_config") or {})
            if a.cycle:
                c = res["arbiter_cycle"]
                summary["cycle"] = {"passed": c["passed"], "llm_loaded_during_generation": c["generation"]["safety"]["llm_loaded_during_generation"],
                                    "generation_s": c["generation"]["seconds"], "reload_s": c["reload"]["seconds"],
                                    "reload_tok_s": c["reload"]["speed"]["decode_tok_s"], "image": c["generation"]["image"]}
            _p(summary)
            print(f"Recorded: {path}")
            return 0
        lm = svc.require_lm()
        if a.action == "list":
            _p([{k: m.get(k) for k in ("key", "type", "size_bytes", "max_context_length")} | {"loaded": bool(m.get("loaded_instances"))}
                for m in lm.models()])
        elif a.action == "load":
            m = lm.choose_model(a.target or svc.settings["lmstudio"].get("model"))
            _p(lm.load(m["key"], int(svc.settings["lmstudio"]["context_length"])))
        else:
            _p({"unloaded": lm.unload_all()})
        return 0

    if a.cmd == "intent":
        from engine.prompting import intent as intent_mod
        r, arch, _ = svc.resolve(a.preset, _overrides(a))
        loras = svc.selected_loras(r)
        lm = svc.require_lm()
        model = lm.choose_model(a.llm or svc.settings["lmstudio"].get("model"))
        arb = svc.arbiter()
        arb.prepare_for_llm(model)
        lm.load(model["key"], int(svc.settings["lmstudio"]["context_length"]))
        intent, recs, meta = intent_mod.extract(lm, model, a.description, arch,
                                                [{"id": s["id"], "weight": s["weight"], "category": s["category"]} for s in loras],
                                                svc.lora_catalog(arch["id"]), locks=r.settings.get("intent_locks"))
        if not a.keep_loaded:
            lm.unload_all()
        _p({"intent": intent.to_dict(), "recommendations_not_applied": recs, "meta": meta})
        return 0

    if a.cmd == "selftest" and a.which == "workflows":
        from engine.api import smoke
        res = smoke.run_workflows(svc)
        _p(res)
        return 0 if res["passed"] else 3

    if a.cmd == "selftest" and a.which == "api":
        from engine.api import smoke
        res = smoke.run(svc, llm_model=a.llm)
        _p({"passed": res["passed"], "checks": res["checks"], "interpret": res.get("interpret"),
            "cancel_running": res.get("cancel_running"), "images": res.get("images"), "report": res["report"]})
        return 0 if res["passed"] else 3

    if a.cmd == "selftest":
        # Live interrupt test: start a 40-step job, interrupt after N seconds, report. Nothing is saved.
        import time as _t
        from engine.forge.payload import build_txt2img, resolve_checkpoint_title, resolve_module_paths
        inst, forge = svc.ensure_forge(on_log=print)
        r, arch, ckpt = svc.resolve("anima-default", {"steps": 40})
        payload = build_txt2img(settings=r.settings, positive="interrupt test", negative="",
                                checkpoint_title=resolve_checkpoint_title(forge.checkpoints(), ckpt["file"]),
                                module_paths=resolve_module_paths(forge.modules(), r.required_modules))
        svc.arbiter(forge).prepare_for_generation()
        cancel = threading.Event()
        threading.Timer(a.after, cancel.set).start()
        t0 = _t.monotonic()
        res = forge.txt2img(payload, cancel_event=cancel, poll_interval=0.5)
        last = res.progress_log[-1] if res.progress_log else {}
        _p({"interrupt_sent_after_s": a.after, "returned_after_s": round(_t.monotonic() - t0, 1),
            "last_progress": last, "stopped_early": (last.get("step") or 0) < 40, "images_returned": len(res.images)})
        return 0

    if a.cmd == "generate":
        from engine.jobs.generate import GenerateRequest, run_generate
        cancel = threading.Event()
        req = GenerateRequest(description=a.description, preset=a.preset, overrides=_overrides(a),
                              assist=a.assist, llm_model=a.llm)
        try:
            run_generate(svc, req, on_event=_events_printer(a.json), cancel_event=cancel)
        except KeyboardInterrupt:
            cancel.set()
            raise
        return 0
    return 1
