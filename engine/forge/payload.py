"""Build a txt2img payload using only the API behaviour verified in Phase 0.

- checkpoint + modules go in per-request override_settings (restored afterwards),
  never through POST /options (which would persist to the user's config.json)
- Anima's Shift is sent as distilled_cfg_scale (verified: infotext shows "Shift: x")
- images are returned as base64 and NOT saved by Forge (save_images=false)
"""

from __future__ import annotations

from pathlib import Path

from engine.util.paths import basename

from engine.errors import ValidationError


def resolve_checkpoint_title(checkpoints: list[dict], filename: str) -> str:
    for c in checkpoints:
        if basename(c.get("filename", "")) == filename or c.get("title", "").startswith(filename):
            return c["title"]
    raise ValidationError(f"Checkpoint '{filename}' is not available in Forge.",
                          details={"available": [c.get("title") for c in checkpoints]})


def resolve_module_paths(modules: list[dict], required: list[str]) -> list[str]:
    by_name = {m.get("model_name"): m.get("filename") for m in modules}
    missing = [r for r in required if r not in by_name]
    if missing:
        raise ValidationError(f"Required module(s) missing in Forge: {missing}",
                              details={"available": sorted(by_name)})
    return [by_name[r] for r in required]


def build_txt2img(*, settings: dict, positive: str, negative: str, checkpoint_title: str,
                  module_paths: list[str], samplers: list[str] | None = None,
                  schedulers: list[str] | None = None, hires: dict | None = None,
                  upscalers: list[str] | None = None) -> dict:
    if samplers is not None and settings["sampler"] not in samplers:
        raise ValidationError(f"Sampler '{settings['sampler']}' is not offered by this Forge.", details={"available": samplers})
    if schedulers is not None and settings["scheduler"] not in schedulers:
        raise ValidationError(f"Scheduler '{settings['scheduler']}' is not offered by this Forge.", details={"available": schedulers})
    payload = {
        "prompt": positive,
        "negative_prompt": negative,
        "seed": int(settings.get("seed", -1)),
        "steps": int(settings["steps"]),
        "cfg_scale": float(settings["cfg_scale"]),
        "sampler_name": settings["sampler"],
        "scheduler": settings["scheduler"],
        "width": int(settings["width"]),
        "height": int(settings["height"]),
        "batch_size": int(settings.get("batch_size", 1)),
        "n_iter": 1,
        "override_settings": {"sd_model_checkpoint": checkpoint_title, "forge_additional_modules": module_paths},
        "override_settings_restore_afterwards": True,
        "send_images": True,
        "save_images": False,
        "do_not_save_samples": True,
        "do_not_save_grid": True,
    }
    if settings.get("shift") is not None:
        payload["distilled_cfg_scale"] = float(settings["shift"])
    ad = settings.get("adetailer")
    if ad:
        # ADetailer API args: [enabled, skip_img2img, unit1, unit2, ...]; one unit per detector (faces, hands)
        units = [dict(u) for u in ad] if isinstance(ad, list) else [dict(ad)]
        payload["alwayson_scripts"] = {"adetailer": {"args": [True, False, *units]}}
    if hires:
        up = hires.get("upscaler", "Latent")
        if upscalers is not None and up not in upscalers and not up.startswith("Latent"):
            raise ValidationError(f"Upscaler '{up}' is not offered by this Forge.", details={"available": upscalers})
        payload.update({
            "enable_hr": True, "hr_scale": float(hires.get("scale", 1.5)), "hr_upscaler": up,
            "denoising_strength": float(hires.get("denoise", 0.35)),
            "hr_second_pass_steps": int(hires.get("steps", 0)),  # 0 = same as first pass
            "hr_cfg": float(settings["cfg_scale"]),
            # keep the second pass on the same shift as the first (Forge otherwise applies its own hires shift)
            **({"hr_distilled_cfg": float(settings["shift"])} if settings.get("shift") is not None else {}),
            "hr_sampler_name": settings["sampler"], "hr_scheduler": settings["scheduler"],
            "hr_checkpoint_name": "Use same checkpoint", "hr_additional_modules": ["Use same choices"],
            "hr_prompt": positive, "hr_negative_prompt": negative,
        })
    return payload


def build_img2img(*, base: dict, init_png: bytes, denoise: float, mask_png: bytes | None = None,
                  mask_blur: int = 4, inpaint_full_res: bool = False, inpaint_padding: int = 32) -> dict:
    """img2img / inpaint payload from a txt2img-style base (same prompts, model, sampler, size, safety flags).
    Only image bytes go to Forge: no filesystem paths are ever sent."""
    import base64 as _b64  # noqa: PLC0415
    p = {k: v for k, v in base.items() if not k.startswith("hr_") and k != "enable_hr"}
    p.update({"init_images": [_b64.b64encode(init_png).decode()], "denoising_strength": float(denoise),
              "resize_mode": 0})
    if mask_png is not None:
        p.update({"mask": _b64.b64encode(mask_png).decode(), "mask_blur": int(mask_blur), "inpainting_fill": 1,
                  "inpaint_full_res": bool(inpaint_full_res), "inpaint_full_res_padding": int(inpaint_padding),
                  "inpainting_mask_invert": 0})
    return p
