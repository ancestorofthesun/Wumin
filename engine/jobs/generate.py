"""End-to-end txt2img job:

  detect/attach/launch Forge -> resolve settings -> (optional) LLM intent with arbiter
  -> validate LoRAs -> compile prompt -> unload LLM -> Forge txt2img with progress
  -> save PNG + sidecar in the app's own outputs -> verify PNG -> record history + safety checks

params.txt policy: the engine never reads, snapshots or restores Forge's params.txt.
  * Forge instances the engine launches use --no-prompt-history, so they never write it.
  * A user-started Forge we attach to will rewrite it (Forge's behaviour); the job records
    this ("params_txt": "rewritten_by_attached_forge") so it is visible, but we do not touch
    the file: restoring it could clobber an edit made by another Forge session meanwhile.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from engine.errors import EngineError, GenerationError, ValidationError
from engine.forge.payload import build_img2img, build_txt2img, resolve_checkpoint_title, resolve_module_paths
from engine.jobs.phases import PhaseTracker
from engine.prompting import intent as intent_mod
from engine.prompting import lora_advice
from engine.prompting.compiler import compile_prompt
from engine.prompting.validate import check_loras, raise_if_errors
from engine.storage.png import verify_png


@dataclass
class GenerateRequest:
    description: str
    preset: str | None = "anima-default"
    overrides: dict = field(default_factory=dict)
    assist: str = "auto"          # auto | on | off
    llm_model: str | None = None
    mode: str = "txt2img"         # txt2img | img2img | inpaint
    source_history_id: str | None = None   # source image from this app's own history ...
    init_image_b64: str | None = None      # ... or uploaded PNG bytes (never a filesystem path)
    mask_b64: str | None = None            # inpaint: white = repaint, black = keep (PNG)
    denoise: float = 0.5
    hires: dict | None = None              # txt2img hires fix: {scale, upscaler, denoise, steps}
    inpaint_full_res: bool | str = True    # inpaint: True = only the painted area (at full detail, pasted back);
                                           # False = the whole picture; "auto" = whole picture when that is lossless
                                           # (the picture is already at a size the model works at), else painted area
    mask_blur: int = 4                     # inpaint: soften the mask edge (pixels)
    dynamic: bool = False                  # "Dynamic composition" (deterministic, engine.prompting.dynamic)
    refine: dict | None = None             # "Face & Hands": {"faces": bool, "hands": bool} -> ADetailer
    scene: dict | None = None              # saved characters placed in the picture (engine.characters)
    inpaint_mode: str | None = None        # inpaint: auto | precise | soft | regenerate (engine.jobs.inpaint_modes)
    appearance: dict | None = None         # {"age": stop id, "skin_tone": stop id} (engine.adjustments)


def _stat(p: Path) -> dict | None:
    try:
        s = p.stat()
        return {"mtime": s.st_mtime, "bytes": s.st_size}
    except OSError:
        return None


def _png_from_b64(b64: str, what: str) -> bytes:
    import base64  # noqa: PLC0415
    try:
        data = base64.b64decode(b64.split(",", 1)[-1], validate=True)
    except ValueError:
        raise ValidationError(f"{what} is not valid base64.") from None
    chk = verify_png(data)
    if not chk["ok"]:
        raise ValidationError(f"{what} must be a valid PNG.", details=chk)
    return data


def fit_working_size(w: int, h: int, arch: dict, *, inpaint: bool) -> tuple[int, int, str | None]:
    """The size Forge works at for img2img/inpaint, keeping the source's aspect ratio.

    The model is trained around its default area (Anima: 1024x1024). A big source (an upscaled 4096 image) is worked
    on at that area instead of at full size, which would not fit in 8 GB of VRAM and gives worse results. When
    inpainting the painted area only, this is the size of the crop being repainted; the finished image keeps the
    source's full size and every unpainted pixel."""
    d = arch.get("defaults") or {}
    mult = int(arch.get("dimension_multiple") or 64)
    target = int(d.get("width", 1024)) * int(d.get("height", 1024))
    lo, hi = (arch.get("ranges") or {}).get("width", [256, 2048])
    note = None
    if w * h > target * 1.15 or max(w, h) > hi:
        k = (target / (w * h)) ** 0.5
        nw, nh = w * k, h * k
        note = "working size reduced to the model's native area" + ("" if inpaint else "; the result is this size")
    else:
        nw, nh = w, h
    snap = lambda v: int(min(hi, max(lo, round(v / mult) * mult)))  # noqa: E731
    return snap(nw), snap(nh), note


def load_history_image(svc, history_id: str) -> bytes:
    """Read an image the app itself produced. Paths outside the app's outputs folder are refused."""
    rec = svc.history.get(history_id)
    if not rec or not rec.get("image_path"):
        raise ValidationError(f"History entry '{history_id}' has no image.")
    if not svc.history.is_own_image(rec["image_path"]):
        raise ValidationError("Source image is outside the app's outputs folder.")
    return Path(rec["image_path"]).read_bytes()


def _source_images(svc, req: GenerateRequest) -> tuple[bytes | None, bytes | None]:
    if req.mode == "txt2img":
        return None, None
    if bool(req.source_history_id) == bool(req.init_image_b64):
        raise ValidationError("img2img/inpaint needs exactly one source: source_history_id or init_image_b64.")
    src = load_history_image(svc, req.source_history_id) if req.source_history_id else _png_from_b64(req.init_image_b64, "init_image")
    mask = None
    if req.mode == "inpaint":
        if not req.mask_b64:
            raise ValidationError("Inpainting needs a mask (mask_b64).")
        mask = _png_from_b64(req.mask_b64, "mask")
        ms, ss = verify_png(mask), verify_png(src)
        if (ms["width"], ms["height"]) != (ss["width"], ss["height"]):
            raise ValidationError("Mask size must match the source image.",
                                  details={"mask": [ms["width"], ms["height"]], "source": [ss["width"], ss["height"]]})
    return src, mask


def run_generate(svc, req: GenerateRequest, on_event: Callable[[str, dict], None] | None = None,
                 cancel_event: threading.Event | None = None) -> dict:
    emit = on_event or (lambda kind, data: None)
    hist = svc.history
    jid = hist.create(req.description, req.preset)
    timings: dict = {}
    t_job = time.monotonic()
    emit("job", {"id": jid})
    try:
        # 1. Forge
        t0 = time.monotonic()
        inst, forge = svc.ensure_forge(on_log=lambda m: emit("log", {"msg": m}))
        timings["forge_ready_s"] = round(time.monotonic() - t0, 1)
        forge_path = Path(svc.forge_path())
        cfg_before = _stat(forge_path / "config.json")
        params_before = _stat(forge_path / "params.txt")
        emit("forge", inst.to_dict())

        # 2. settings (img2img/inpaint default to the source image's size, snapped to the architecture's multiple)
        src_png, mask_png = _source_images(svc, req)
        from engine.jobs import inpaint_modes  # noqa: PLC0415
        imode = inpaint_modes.mode(req.inpaint_mode) if mask_png is not None else None
        if imode:
            # the mode decides the area and the edge; "how much to change" stays the user's
            req.inpaint_full_res = inpaint_modes.area_value(imode)
            req.mask_blur = imode["mask_blur"]
        overrides = dict(req.overrides)
        size_note = None
        inpaint_requested = req.inpaint_full_res
        if src_png is not None and not ({"width", "height"} & set(overrides)):
            s = verify_png(src_png)
            arch_d = svc.resolve(req.preset, {k: v for k, v in overrides.items() if k == "checkpoint"})[1]
            if mask_png is not None and req.inpaint_full_res == "auto":
                # Stage 4 measurement (final measurements, December 2026): repainting with the whole picture as context replaces
                # objects far more reliably than repainting a cropped strip. It's used only when the picture already
                # has a size the model works at, so no pixel outside the mask is resampled or resized.
                req.inpaint_full_res = fit_working_size(s["width"], s["height"], arch_d, inpaint=False)[:2] != (s["width"], s["height"])
            overrides["width"], overrides["height"], size_note = fit_working_size(
                s["width"], s["height"], arch_d, inpaint=mask_png is not None and req.inpaint_full_res)
        if req.inpaint_full_res == "auto":
            req.inpaint_full_res = True
        resolved, arch, ckpt = svc.resolve(req.preset, overrides)
        svc.apply_default_negative(resolved)
        if req.refine:
            # Face & Hands is the user's explicit choice; the engine checks Forge can really do it before starting.
            resolved.settings["adetailer"] = svc.refine_args(req.refine, forge)
        from engine import creative  # noqa: PLC0415
        crea = creative.apply(svc=svc, req=req, resolved=resolved, arch=arch, ckpt=ckpt)
        loras = svc.selected_loras(resolved)
        names, lora_src = svc.forge_lora_names(forge, {s["forge_name"] for s in loras})
        installed = set(names)
        pre = check_loras(loras, architecture=arch["id"], installed_names=installed, composition=None)
        raise_if_errors(pre)
        if size_note:
            resolved.warnings.append(size_note)
        emit("settings", {"settings": resolved.settings, "warnings": resolved.warnings})

        # 3. optional LLM intent (advisory recommendations kept separate)
        intent = None
        recs: list = []
        llm_meta = None
        arb = svc.arbiter(forge)
        if req.assist != "off":
            hist.update(jid, status="assisting")
            emit("assist", {"mode": req.assist})   # the UI shows "understanding your description" from here
            try:
                lm = svc.require_lm()
                model = lm.choose_model(req.llm_model or svc.settings["lmstudio"].get("model"))
                arb.prepare_for_llm(model)
                t0 = time.monotonic()
                svc.load_llm(lm, model["key"], int(svc.settings["lmstudio"]["context_length"]))
                arb.after_llm_loaded()
                intent, recs, llm_meta = intent_mod.extract(
                    lm, model, req.description, arch,
                    [{"id": s["id"], "weight": s["weight"], "category": s["category"]} for s in loras],
                    svc.lora_catalog(arch["id"], installed), locks=resolved.settings.get("intent_locks"),
                    extra=crea["llm_extra"])
                timings["llm_s"] = round(time.monotonic() - t0, 1)
                recs, rejected = lora_advice.vet(recs, description=req.description, selected=loras,
                                                 profiles=svc.lora_profiles(arch["id"], installed), architecture=arch["id"])
                llm_meta = {**(llm_meta or {}), "recommendations_rejected": rejected}
                emit("intent", {"intent": intent.to_dict(), "recommendations": recs, "meta": llm_meta})
            except EngineError as e:
                if req.assist == "on":
                    raise
                emit("log", {"msg": f"Prompt assistance skipped: {e.message}"})
                llm_meta = {"skipped": e.to_dict()}

        if req.assist == "off" or intent is None:
            # Without the assistant there is no LLM advice, but a character the user named is still worth pointing out.
            recs, _ = lora_advice.vet([], description=req.description, selected=loras,
                                      profiles=svc.lora_profiles(arch["id"], installed), architecture=arch["id"])
        if recs:
            emit("advice", {"recommendations": recs})

        # 4. validate with composition, compile
        chk = check_loras(loras, architecture=arch["id"], installed_names=installed,
                          composition=intent.composition if intent else None)
        raise_if_errors(chk)
        from engine import characters as characters_mod  # noqa: PLC0415
        char_in, char_warn, char_snap = characters_mod.prepare(req.scene, architecture=arch["id"], selected=loras,
                                                               registry=svc.registry)
        chk.warnings += char_warn + crea["warnings"]
        compiled = compile_prompt(architecture=arch, settings=resolved.settings, loras=loras,
                                  description=req.description, intent=intent, dynamic=req.dynamic, characters=char_in)
        title = resolve_checkpoint_title(forge.checkpoints(), ckpt["file"])
        mod_paths = resolve_module_paths(forge.modules(), resolved.required_modules)
        samplers, schedulers = forge.samplers(), forge.schedulers()
        upscalers = forge.upscalers()
        svc.remember_forge_options(samplers=samplers, schedulers=schedulers, upscalers=upscalers)
        payload = build_txt2img(settings=resolved.settings, positive=compiled.positive, negative=compiled.negative,
                                checkpoint_title=title, module_paths=mod_paths,
                                samplers=samplers, schedulers=schedulers,
                                hires=req.hires if req.mode == "txt2img" else None,
                                upscalers=upscalers if req.hires else None)
        if src_png is not None:
            payload = build_img2img(base=payload, init_png=src_png, denoise=req.denoise, mask_png=mask_png,
                                    mask_blur=req.mask_blur, inpaint_full_res=req.inpaint_full_res,
                                    inpaint_padding=imode["padding"] if imode else 32)
            if imode and imode["soft"]:
                inpaint_modes.apply_soft(payload, forge.alwayson_scripts())
        warnings = resolved.warnings + chk.warnings
        hist.update(jid, intent=intent.to_dict() if intent else None, recommendations=recs, positive=compiled.positive,
                    negative=compiled.negative, checkpoint=title, modules=mod_paths,
                    loras=[{"id": s["id"], "weight": s["weight"]} for s in loras],
                    sampler=resolved.settings["sampler"], scheduler=resolved.settings["scheduler"],
                    cfg_scale=resolved.settings["cfg_scale"], shift=resolved.settings.get("shift"),
                    steps=resolved.settings["steps"], width=resolved.settings["width"], height=resolved.settings["height"],
                    settings={**resolved.to_dict(), "warnings": warnings, "compiled_notes": compiled.notes,
                              "mode": req.mode, "source_history_id": req.source_history_id,
                              "denoise": req.denoise if src_png is not None else None, "hires": req.hires,
                              "dynamic": req.dynamic, "dynamic_mode": compiled.dynamic,
                              "dynamic_tags": compiled.dynamic_tags, "refine": req.refine, "scene": char_snap,
                              "style": crea["style"], "content": crea["content"], "appearance": crea["appearance"],
                              "negative_user": resolved.settings.get("negative_prompt"),
                              "negative_added": compiled.negative_added,
                              "inpaint": {"full_res": req.inpaint_full_res, "mask_blur": req.mask_blur,
                                          "mode": req.inpaint_mode or "auto",
                                          "soft_inpainting": bool(imode and imode["soft"]),
                                          "padding": imode["padding"] if imode else 32,
                                          "area_mode": ("automatic: " if inpaint_requested == "auto" else "") +
                                          ("marked area only" if req.inpaint_full_res else "whole picture")} if mask_png else None})
        emit("prompt", {"positive": compiled.positive, "negative": compiled.negative, "warnings": warnings,
                        "dynamic": compiled.dynamic, "refine": req.refine, "negative_added": compiled.negative_added})

        # 5. free the GPU for Forge
        arb_result = arb.prepare_for_generation()
        if arb_result["llm_still_loaded"]:
            emit("log", {"msg": "WARNING: an LLM is still loaded in LM Studio during generation."})

        # 6. generate
        hist.update(jid, status="generating")
        gen = forge.txt2img if req.mode == "txt2img" else forge.img2img
        tracker = PhaseTracker(hires=bool(req.hires) and req.mode == "txt2img", refine=req.refine, inpaint=mask_png is not None)
        result = gen(payload, on_progress=lambda ev: emit("progress", tracker.update(ev)), cancel_event=cancel_event)
        phases = tracker.summary()
        timings["generate_s"] = result.elapsed_s
        if phases["seconds"]:
            timings["phases_s"] = phases["seconds"]
        arb.after_generation()
        if cancel_event is not None and cancel_event.is_set():
            # Forge returns a partial image after an interrupt; a cancelled job keeps no image and is not "done".
            raise GenerationError("Generation was cancelled.", details={"elapsed_s": result.elapsed_s,
                                                                       "last_progress": (result.progress_log or [None])[-1]})

        # 7. store + verify
        seed = result.info.get("seed", resolved.settings.get("seed"))
        img_path = hist.save_image(jid, result.images[0])
        check = verify_png(img_path.read_bytes())
        if not check["ok"]:
            raise GenerationError(f"Saved PNG failed verification: {check.get('error')}", details=check)

        cfg_after = _stat(forge_path / "config.json")
        params_after = _stat(forge_path / "params.txt")
        safety = {
            "forge_config_json_unchanged": cfg_before == cfg_after,
            "params_txt_policy": "not_written (engine-launched Forge uses --no-prompt-history)"
            if not inst.rewrites_params_txt else "rewritten_by_attached_forge (engine does not snapshot/restore it)",
            "params_txt_changed": params_before != params_after,
            "llm_loaded_during_generation": arb_result["llm_still_loaded"],
            "png_verified": check["ok"],
        }
        forge_info = {**inst.to_dict(), "infotext_version": (result.infotext or "").rsplit("Version: ", 1)[-1][:30]}
        timings["total_s"] = round(time.monotonic() - t_job, 1)
        record = {
            "id": jid, "description": req.description, "preset": req.preset, "overrides": req.overrides,
            "mode": req.mode, "source_history_id": req.source_history_id,
            "source_uploaded": bool(req.init_image_b64), "inpaint": bool(mask_png),
            "denoise": req.denoise if src_png is not None else None, "hires": req.hires if req.mode == "txt2img" else None,
            "dynamic": req.dynamic, "dynamic_mode": compiled.dynamic, "refine": req.refine, "phases": phases,
            "scene": char_snap,
            "intent": intent.to_dict() if intent else None, "recommendations": recs, "llm": llm_meta,
            "positive": compiled.positive, "negative": compiled.negative,
            "negative_user": resolved.settings.get("negative_prompt"), "negative_added": compiled.negative_added,
            "checkpoint": title, "modules": mod_paths, "loras": [{"id": s["id"], "weight": s["weight"]} for s in loras],
            "settings": resolved.settings, "provenance": resolved.provenance, "seed": seed,
            "image": {"path": str(img_path), "width": check["width"], "height": check["height"], "bytes": check["bytes"]},
            "infotext": result.infotext, "forge": forge_info, "timings": timings, "safety": safety,
            "arbiter": arb.log.events, "warnings": warnings, "progress_samples": result.progress_log[-5:],
        }
        if mask_png is not None:
            mask_path = img_path.with_name(img_path.stem + ".mask.png")
            mask_path.write_bytes(mask_png)
            record["mask_path"] = str(mask_path)
        sidecar = hist.save_sidecar(jid, img_path, record)
        row = hist.get(jid) or {}
        if isinstance(row.get("settings"), dict):
            hist.update(jid, settings={**row["settings"], "phases": phases})
        hist.update(jid, status="done", seed=seed, image_path=str(img_path), sidecar_path=str(sidecar),
                    width=check["width"], height=check["height"],  # actual output size (hires fix changes it)
                    infotext=result.infotext, forge=forge_info, timings=timings, arbiter=arb.log.events)
        if svc.settings["forge"].get("stop_owned_after_job") and inst.owned:
            svc.forge_manager().stop(inst)
        emit("done", {"image": str(img_path), "seed": seed, "safety": safety, "timings": timings})
        return record
    except EngineError as e:
        hist.update(jid, status="cancelled" if (cancel_event and cancel_event.is_set()) else "failed", error=e.to_dict())
        emit("error", e.to_dict())
        raise
    except Exception as e:  # noqa: BLE001 - recorded, then re-raised
        hist.update(jid, status="failed", error={"code": "unexpected", "message": f"{type(e).__name__}: {e}"})
        raise
