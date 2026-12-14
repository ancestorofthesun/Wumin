"""Phase 3: example pictures for the plain presets (no style), made the same way as the curated styles' examples:
same descriptions, seed 1357, assistant on, scratch history in data/logs/plain_examples/. Stops what it started."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.api.service import EngineService  # noqa: E402
from engine.jobs import generate as gen  # noqa: E402
from engine.storage.history import History  # noqa: E402

OUT = ROOT / "data" / "logs" / "plain_examples"
WAI = "WAI-Nsfw-Illustrious-17"
DESC = {"anima": "a wandering swordswoman resting on a stone bridge over a misty river at dawn",
        "illustrious": "a young swordsman with a red scarf standing on a cliff above a village at sunset"}
PRESETS = [("anima-default", "anima"), ("illustrious-default", "illustrious")]
# `python tools/make_plain_examples.py style-anima-wumin-enhanced` makes one preset's example the same way.
if len(sys.argv) > 1:
    PRESETS = [(p, "illustrious" if "-ill-" in p or p.startswith("illustrious") else "anima") for p in sys.argv[1:]]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    svc = EngineService(history=History(db_path=OUT / "scratch.db", out_dir=OUT / "images"))
    res = []
    for pid, arch in PRESETS:
        t = time.monotonic()
        ov = {"seed": 1357, **({"checkpoint": WAI} if arch == "illustrious" else {})}
        try:
            r = gen.run_generate(svc, gen.GenerateRequest(description=DESC[arch], preset=pid, assist="on", overrides=ov),
                                 on_event=lambda *_: None)
            out = {"preset": pid, "ok": True, "image": r["image"]["path"], "s": round(time.monotonic() - t, 1),
                   "size": [r["settings"].get("width"), r["settings"].get("height")]}
        except Exception as e:  # noqa: BLE001
            out = {"preset": pid, "ok": False, "error": f"{type(e).__name__}: {e}"}
        res.append(out)
        print(json.dumps(out), flush=True)
    (OUT / "results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps({"forge_stop": svc.forge_manager().stop()}, default=str), flush=True)
    try:
        print(json.dumps({"lmstudio": svc.release_lmstudio()}, default=str), flush=True)
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"lmstudio_error": str(e)}), flush=True)


if __name__ == "__main__":
    main()
