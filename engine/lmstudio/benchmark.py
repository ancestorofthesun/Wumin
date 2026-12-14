"""Text-model benchmark for prompt interpretation (`engine llm bench <model> [<model> ...]`).

Every model gets the same golden cases, the same system prompt, the same JSON schema and the same preset
locks, `repeats` times each. Measured per case: JSON validity, composition, lighting/setting/negative
extraction, recall of the user's specifics, forbidden additions (bloat), lock compliance after compilation,
consistency across repeats, latency and tokens. One model is loaded at a time (the GPU arbiter frees VRAM).
"""
from __future__ import annotations

import json
import statistics
import time

from engine.errors import EngineError
from engine.paths import data_dir, ensure
from engine.prompting import intent as intent_mod
from engine.prompting.compiler import compile_prompt
from engine.prompting.golden import load_cases, score_intent


def _mean(xs):
    xs = [x for x in xs if isinstance(x, (int, float)) and not isinstance(x, bool)]
    return round(statistics.mean(xs), 3) if xs else None


def _rate(xs):
    xs = [x for x in xs if isinstance(x, bool)]
    return round(sum(xs) / len(xs), 3) if xs else None


def bench_model(svc, key: str, *, repeats: int = 2, log=print) -> dict:
    lm = svc.require_lm()
    model = lm.get_model(key)
    lm.unload_all()
    arb = svc.arbiter()
    arb.prepare_for_llm(model)
    t = time.monotonic()
    lm.load(key, int(svc.settings["lmstudio"]["context_length"]))
    load_s = round(time.monotonic() - t, 1)
    cases_out = []
    for case in load_cases():
        r, arch, _ = svc.resolve(case["preset"], case["overrides"])
        loras = svc.selected_loras(r)
        sel = [{"id": s["id"], "weight": s["weight"], "category": s["category"]} for s in loras]
        locks = r.settings.get("intent_locks") or []
        runs = []
        for i in range(repeats):
            t = time.monotonic()
            try:
                it, recs, meta = intent_mod.extract(lm, model, case["description"], arch, sel,
                                                    svc.lora_catalog(arch["id"]), locks=locks)
                comp = compile_prompt(architecture=arch, settings=r.settings, loras=loras,
                                      description=case["description"], intent=it)
                body = comp.positive.split("\n<lora:")[0].lower()
                sc = score_intent(case, it.to_dict())
                from engine.prompting.compiler import _GENDER_TAGS, _states_gender  # noqa: PLC0415
                raw_tags = [x.lower().strip() for x in it.tags]
                sc["invented_gender"] = (not _states_gender(case["description"])) and any(x in _GENDER_TAGS for x in raw_tags)
                sc["negated_tags"] = any(x.startswith(("no ", "without ")) and x != "no humans" for x in raw_tags)
                sc["final_positive_clean"] = not any(f"{k}" in body for k in ("no hat", "no armor", "no people", "1girl")
                                                     if not _states_gender(case["description"]) or k != "1girl")
                if locks:
                    lacks = case["expect"].get("positive_lacks", [])
                    sc["locks_held_after_compile"] = not any(k.lower() in body for k in lacks)
                runs.append({"ok": True, "seconds": round(time.monotonic() - t, 2), "usage": meta.get("usage"),
                             "intent": it.to_dict(), "recommendations": recs, "score": sc, "positive": comp.positive})
            except EngineError as e:
                runs.append({"ok": False, "seconds": round(time.monotonic() - t, 2), "error": e.to_dict()})
        comps = [x["intent"]["composition"] for x in runs if x["ok"]]
        accepted = case["expect"].get("composition_any")
        cases_out.append({"id": case["id"], "kind": case["kind"], "runs": runs,
                          "consistent_composition": len(set(comps)) <= 1 if comps else None,
                          "consistent_within_accepted": (all(c in accepted for c in comps) or len(set(comps)) <= 1)
                          if comps and accepted else (len(set(comps)) <= 1 if comps else None)})
        last = runs[-1]
        log(f"  {key} {case['id']}: " + (f"{last['seconds']} s, {json.dumps(last['score'])}" if last["ok"] else last["error"]["message"]))
    lm.unload_all()
    flat = [run for c in cases_out for run in c["runs"]]
    ok = [x for x in flat if x["ok"]]

    def metric(name):
        return [x["score"].get(name) for x in ok]

    summary = {
        "json_valid_rate": round(len(ok) / len(flat), 3) if flat else None,
        "composition_accuracy": _rate(metric("composition")),
        "lighting_extraction": _rate(metric("lighting")),
        "setting_extraction": _rate(metric("setting")),
        "negative_extraction": _rate(metric("exclude")),
        "details_recall": _mean(metric("details_recall")),
        "no_forbidden_additions": _rate(metric("no_forbidden")),
        "locks_held_after_compile": _rate(metric("locks_held_after_compile")),
        "contradiction_resolved": _rate(metric("contradiction_resolved")),
        "consistency_exact": _rate([c["consistent_composition"] for c in cases_out]),
        "consistency_within_accepted": _rate([c["consistent_within_accepted"] for c in cases_out]),
        "invented_gender_rate": _rate([x["score"].get("invented_gender") for x in ok]),
        "negated_tags_in_raw_output": _rate([x["score"].get("negated_tags") for x in ok]),
        "final_positive_clean": _rate(metric("final_positive_clean")),
        "mean_seconds": _mean([x["seconds"] for x in ok]),
        "mean_completion_tokens": _mean([(x.get("usage") or {}).get("completion_tokens") for x in ok]),
    }
    return {"model": key, "load_s": load_s, "repeats": repeats, "summary": summary, "cases": cases_out,
            "system_prompt_sample": intent_mod.system_prompt(*_sample_prompt_args(svc))}


def _sample_prompt_args(svc):
    r, arch, _ = svc.resolve("anima-default", {})
    return arch, [], svc.lora_catalog(arch["id"]), []


def run(svc, keys: list[str], *, repeats: int = 2, log=print) -> dict:
    res = {"started": time.strftime("%Y-%m-%dT%H:%M:%S"), "models": {}}
    for k in keys:
        log(f"benchmarking {k}")
        res["models"][k] = bench_model(svc, k, repeats=repeats, log=log)
    path = ensure(data_dir() / "benchmarks") / f"llm_bench_{time.strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    (path.parent / "llm_bench_latest.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    res["report"] = str(path)
    return res
