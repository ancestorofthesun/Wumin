"""Hardware profiling for local text models: load time, VRAM/RAM cost, speed, and the GPU arbiter round trip.

Results are recorded in <data>/benchmarks/llm_profiles.json (one entry per model key, latest run wins,
previous runs kept under "history") so they can feed hardware-aware model recommendations later.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.request
from pathlib import Path

from engine.errors import LMStudioError
from engine.hardware import gpu, system
from engine.paths import data_dir, ensure
from engine.util.proc import powershell_json

SPEED_PROMPTS = [
    "Describe a quiet mountain temple at dawn in three sentences.",
    "List five distinct clothing details for a wandering swordswoman, one per line.",
    "Explain in two short paragraphs why soft side lighting flatters a portrait.",
]
INTENT_PROMPT = ("medium close-up of a scarred martial artist in a dark red robe, rain at night, "
                 "lantern light from the left, no hat, serious expression")


def profiles_path() -> Path:
    return ensure(data_dir() / "benchmarks") / "llm_profiles.json"


def sha256_file(path: str | Path, chunk: int = 8 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def file_fingerprint(path: str | Path) -> dict:
    p = Path(path)
    if not p.exists():
        return {"path": str(p), "exists": False}
    s = p.stat()
    return {"path": str(p), "exists": True, "bytes": s.st_size, "mtime": s.st_mtime}


def lmstudio_memory() -> dict:
    """Working set / private bytes of LM Studio's processes (the runtime that holds model weights in RAM)."""
    rows = powershell_json(
        "Get-Process | Where-Object { $_.ProcessName -match 'LM Studio|llmster|^lms$|lm-studio' } | "
        "Select-Object ProcessName,Id,WorkingSet64,PrivateMemorySize64 | ConvertTo-Json -Compress") or []
    if isinstance(rows, dict):
        rows = [rows]
    return {"processes": len(rows),
            "working_set_mib": round(sum(r.get("WorkingSet64") or 0 for r in rows) / 2**20),
            "private_mib": round(sum(r.get("PrivateMemorySize64") or 0 for r in rows) / 2**20)}


def snapshot(label: str) -> dict:
    v = gpu.vram_snapshot() or {}
    m = system.memory_info()
    return {"label": label, "t": time.strftime("%H:%M:%S"),
            "vram_used_mib": v.get("memory_used_mib"), "vram_free_mib": v.get("memory_free_mib"),
            "ram_available_mib": round((m.get("available_bytes") or 0) / 2**20), "lmstudio": lmstudio_memory()}


def stream_speed(base_url: str, model: dict, prompt: str, max_tokens: int = 256, timeout: float = 300) -> dict:
    """One streamed completion: time to first token and decode rate (tokens after the first / time after the first)."""
    body = {"model": model["key"], "temperature": 0.0, "seed": 42, "max_tokens": max_tokens, "stream": True,
            "stream_options": {"include_usage": True}, "messages": [{"role": "user", "content": prompt}]}
    if (model.get("capabilities") or {}).get("reasoning"):
        body["reasoning_effort"] = "none"
    req = urllib.request.Request(base_url.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    t0 = time.monotonic()
    t_first = None
    chunks = 0
    usage = {}
    text = []
    try:
        with opener.open(req, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    ev = json.loads(data)
                except ValueError:
                    continue
                usage = ev.get("usage") or usage
                for ch in ev.get("choices") or []:
                    piece = (ch.get("delta") or {}).get("content")
                    if piece:
                        if t_first is None:
                            t_first = time.monotonic()
                        chunks += 1
                        text.append(piece)
    except OSError as e:
        raise LMStudioError(f"Streaming request failed: {e}") from None
    t_end = time.monotonic()
    tokens = usage.get("completion_tokens") or chunks
    decode_s = (t_end - t_first) if t_first else None
    return {"prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": tokens,
            "ttft_s": round(t_first - t0, 3) if t_first else None, "total_s": round(t_end - t0, 2),
            "decode_tok_s": round((tokens - 1) / decode_s, 1) if decode_s and tokens > 1 else None,
            "chars": sum(len(t) for t in text)}


def _median(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[len(xs) // 2] if xs else None


def profile_model(svc, key: str, *, runs: int = 3, log=print) -> dict:
    """Load `key` (after the arbiter frees VRAM), measure memory and speed, run one real intent extraction, unload."""
    from engine.prompting import intent as intent_mod  # noqa: PLC0415
    lm = svc.require_lm()
    model = lm.get_model(key)
    ctx = int(svc.settings["lmstudio"]["context_length"])
    out: dict = {"model": key, "size_bytes": model.get("size_bytes"), "context_length": ctx,
                 "quantization": (model.get("quantization") or {}).get("name"), "snapshots": []}
    lm.unload_all()
    arb = svc.arbiter()
    arb.prepare_for_llm(model)
    out["snapshots"].append(snapshot("before_load"))
    t = time.monotonic()
    out["load_response"] = lm.load(key, ctx)
    out["load_s"] = round(time.monotonic() - t, 1)
    time.sleep(2)
    out["snapshots"].append(snapshot("after_load"))
    loaded = lm.get_model(key).get("loaded_instances") or [{}]
    out["instance_config"] = loaded[0].get("config")
    log(f"loaded {key} in {out['load_s']} s")
    # warm-up, then measured runs
    stream_speed(lm.base, model, "Say hello.", max_tokens=16)
    speed = []
    for i in range(runs):
        r = stream_speed(lm.base, model, SPEED_PROMPTS[i % len(SPEED_PROMPTS)])
        speed.append(r)
        log(f"  run {i + 1}: ttft {r['ttft_s']} s, {r['decode_tok_s']} tok/s, {r['completion_tokens']} tokens")
    out["speed_runs"] = speed
    out["speed"] = {"ttft_s_median": _median([r["ttft_s"] for r in speed]),
                    "decode_tok_s_median": _median([r["decode_tok_s"] for r in speed])}
    r_res, arch, _ = svc.resolve("anima-default", {})
    t = time.monotonic()
    try:
        intent, recs, meta = intent_mod.extract(lm, model, INTENT_PROMPT, arch, [], svc.lora_catalog(arch["id"]),
                                                locks=r_res.settings.get("intent_locks"))
        out["intent_check"] = {"ok": True, "elapsed_s": round(time.monotonic() - t, 2), "usage": meta.get("usage"),
                               "intent": intent.to_dict()}
    except Exception as e:  # noqa: BLE001 - recorded, not fatal for the profile
        out["intent_check"] = {"ok": False, "error": str(e)}
    out["snapshots"].append(snapshot("after_inference"))
    out["unloaded"] = lm.unload_all()
    time.sleep(2)
    out["snapshots"].append(snapshot("after_unload"))
    s = {x["label"]: x for x in out["snapshots"]}
    if s["before_load"]["vram_used_mib"] is not None and s["after_load"]["vram_used_mib"] is not None:
        out["vram_cost_mib"] = s["after_load"]["vram_used_mib"] - s["before_load"]["vram_used_mib"]
    out["ram_cost_mib"] = s["before_load"]["ram_available_mib"] - s["after_load"]["ram_available_mib"]
    out["lmstudio_private_delta_mib"] = s["after_load"]["lmstudio"]["private_mib"] - s["before_load"]["lmstudio"]["private_mib"]
    out["vram_released_mib"] = (s["after_inference"]["vram_used_mib"] or 0) - (s["after_unload"]["vram_used_mib"] or 0)
    out["arbiter"] = arb.log.events
    return out


def arbiter_cycle(svc, key: str, *, preset: str = "anima-default", log=print) -> dict:
    """LLM-assisted generation (LLM must be unloaded before Forge runs), then reload the LLM and prove it still answers."""
    from engine.jobs.generate import GenerateRequest, run_generate  # noqa: PLC0415
    events = []
    req = GenerateRequest(description="a lone swordsman on a misty bamboo bridge, medium shot", preset=preset,
                          overrides={"seed": 1234}, assist="on", llm_model=key)
    t = time.monotonic()
    rec = run_generate(svc, req, on_event=lambda k, d: events.append(k))
    gen = {"seconds": round(time.monotonic() - t, 1), "image": rec["image"]["path"], "safety": rec["safety"],
           "arbiter": rec["arbiter"], "llm_meta": rec.get("llm")}
    log(f"generation done; llm_loaded_during_generation={rec['safety']['llm_loaded_during_generation']}")
    lm = svc.require_lm()
    model = lm.get_model(key)
    arb = svc.arbiter()
    arb.prepare_for_llm(model)
    before = snapshot("before_reload")
    t = time.monotonic()
    lm.load(key, int(svc.settings["lmstudio"]["context_length"]))
    reload_s = round(time.monotonic() - t, 1)
    after = snapshot("after_reload")
    speed = stream_speed(lm.base, model, SPEED_PROMPTS[0])
    lm.unload_all()
    log(f"reloaded in {reload_s} s, {speed['decode_tok_s']} tok/s")
    unloaded_ok = not lm.loaded_llms()
    return {"generation": gen, "reload": {"seconds": reload_s, "snapshots": [before, after], "speed": speed,
                                          "reload_arbiter": arb.log.events},
            "passed": (not rec["safety"]["llm_loaded_during_generation"]) and bool(speed["completion_tokens"]) and unloaded_ok}


def record(key: str, result: dict, path: Path | None = None) -> Path:
    from engine.config.store import atomic_write_json, read_json  # noqa: PLC0415
    path = path or profiles_path()
    data = read_json(path, {"schema_version": 1, "hardware": None, "models": {}})
    g = (gpu.gpus().get("gpus") or [{}])[0]
    m = system.memory_info()
    data["hardware"] = {"gpu": g.get("name"), "vram_total_mib": g.get("memory_total_mib"), "driver": g.get("driver_version"),
                        "ram_total_gib": round((m.get("total_bytes") or 0) / 2**30, 1),
                        "cpu": (system.cpu_info() or {}).get("name")}
    prev = data["models"].get(key)
    if prev:
        result.setdefault("history", (prev.get("history") or [])[-4:] + [{k: prev.get(k) for k in ("recorded_at", "speed", "vram_cost_mib", "load_s")}])
    result["recorded_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    data["models"][key] = result
    atomic_write_json(path, data)
    return path
