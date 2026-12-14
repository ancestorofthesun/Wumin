"""Deterministic prompt compilation preview: no LLM, no GPU, no generation.

Shows exactly what a generation would send: resolved settings with provenance, LoRA validation, compiled
positive/negative prompts and, when Forge is already running, the full txt2img payload. An intent from a
previous /prompt/interpret call can be passed in so the preview matches an assisted generation.
"""
from __future__ import annotations

from engine.errors import EngineError
from engine.forge.client import ForgeClient
from engine.forge.payload import build_txt2img, resolve_checkpoint_title, resolve_module_paths
from engine.prompting.compiler import compile_prompt
from engine.prompting.intent import Intent
from engine.prompting.validate import check_loras


def compile_preview(svc, body: dict, intent: dict | None = None) -> dict:
    resolved, arch, ckpt = svc.resolve(body.get("preset"), body.get("overrides") or {})
    svc.apply_default_negative(resolved)
    from types import SimpleNamespace  # noqa: PLC0415
    from engine import creative  # noqa: PLC0415
    crea_err = None
    try:
        crea = creative.apply(svc=svc, req=SimpleNamespace(description=body["description"], scene=body.get("scene"),
                                                           appearance=body.get("appearance")),
                              resolved=resolved, arch=arch, ckpt=ckpt)
    except EngineError as e:      # a preview shows the problem instead of failing
        crea, crea_err = {"warnings": [], "content": None, "appearance": {}, "style": None}, e.message
    loras = svc.selected_loras(resolved)
    it = Intent.from_dict(intent) if isinstance(intent, dict) else None
    mgr = svc.forge_manager()
    st = mgr.status_light() or mgr.status()   # previews are frequent: no process scan when Forge answers
    inst = st.get("instance")
    forge = ForgeClient(inst["url"]) if inst else None
    try:
        names, src = svc.forge_lora_names(forge) if forge else svc.forge_lora_names(_NoApi())
    except EngineError:
        names, src = [], "unavailable"
    chk = check_loras(loras, architecture=arch["id"], installed_names=set(names), composition=it.composition if it else None)
    from engine import characters as characters_mod  # noqa: PLC0415
    char_in, char_warn, _ = characters_mod.prepare(body.get("scene"), architecture=arch["id"], selected=loras,
                                                   registry=svc.registry)
    chk.warnings += char_warn + crea["warnings"]
    if crea_err:
        chk.errors.append(crea_err)
    compiled = compile_prompt(architecture=arch, settings=resolved.settings, loras=loras,
                              description=body["description"], intent=it, dynamic=bool(body.get("dynamic")),
                              characters=char_in)
    out = {"settings": resolved.to_dict(), "checkpoint_profile": ckpt.get("id"),
           "loras": [{"id": s["id"], "weight": s["weight"], "category": s["category"],
                      "triggers": ((s.get("profile") or {}).get("triggers") or [])} for s in loras],
           "lora_check": {"errors": chk.errors, "warnings": chk.warnings, "installed_source": src},
           "compiled": compiled.to_dict(), "intent_used": it.to_dict() if it else None, "payload": None}
    if forge and not chk.errors:
        try:
            out["payload"] = build_txt2img(
                settings=resolved.settings, positive=compiled.positive, negative=compiled.negative,
                checkpoint_title=resolve_checkpoint_title(forge.checkpoints(), ckpt["file"]),
                module_paths=resolve_module_paths(forge.modules(), resolved.required_modules),
                samplers=forge.samplers(), schedulers=forge.schedulers())
        except EngineError as e:
            out["payload_error"] = e.to_dict()
    else:
        out["payload_note"] = "Forge is not running; the payload is built when the job runs." if not forge else \
            "LoRA errors must be fixed before a payload is built."
    return out


class _NoApi:
    """Stands in for a Forge client when Forge is down, so forge_lora_names falls back to the filesystem."""

    def loras(self):
        from engine.errors import HttpError  # noqa: PLC0415
        raise HttpError("Forge not running")
