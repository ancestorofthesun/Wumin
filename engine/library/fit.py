"""Will a model run well on this PC? A rough, clearly labelled estimate, never a promise.

Inputs are facts Wumin can measure: the model file's size (the weights Forge must hold), the architecture (how much
working memory generation needs on top, at about 1 megapixel), the GPU's total memory and the system memory.

Forge Neo can keep part of a model in system memory and stream it to the GPU, so "doesn't fit" usually means
"runs, but slower", up to the point where system memory runs out too.

The numbers below are working estimates for ~1 MP images in half precision. They are not measured per model and
the UI always says "estimate".
"""

from __future__ import annotations

GB = 1024**3
# extra working memory during generation (activations, VAE decode) per family, GB, at ~1 MP: estimates
WORKING_GB = {"anima": 1.5, "sdxl": 1.5, "illustrious": 1.5, "pony": 1.5, "noobai": 1.5, "sd15": 0.8, "sd2": 1.0,
              "flux": 3.0, "chroma": 3.0, "qwen_image": 3.0, "sd3": 2.5, "lumina": 2.5, "wan": 4.0}


# Share of a checkpoint file that stays on the GPU while sampling. SDXL / SD 1.5 files also hold their text
# encoders (and VAE), which Forge moves off the GPU once the prompt is encoded; Anima's file is the diffusion model only.
ON_GPU_SHARE = {"sdxl": 0.75, "illustrious": 0.75, "pony": 0.75, "noobai": 0.75, "sd15": 0.8, "sd2": 0.8}


def estimate(kind: str, architecture: str, file_bytes: int, *, vram_bytes: int | None, ram_bytes: int | None,
             llm_bytes: int | None = None) -> dict:
    if kind != "checkpoint":
        return {"level": "good", "label": "Small add-on; memory isn't a concern.", "estimate": True}
    if not vram_bytes:
        return {"level": "unknown", "label": "Wumin couldn't read your graphics card's memory.", "estimate": True}
    weights = file_bytes / GB
    need = weights * ON_GPU_SHARE.get(architecture, 1.0) + WORKING_GB.get(architecture, 2.0)
    vram, ram = vram_bytes / GB, (ram_bytes or 0) / GB
    out = {"estimate": True, "need_gb": round(need, 1), "vram_gb": round(vram, 1), "notes": []}
    if need <= vram * 0.95:
        out.update(level="good", label=f"Fits in your {vram:.0f} GB of graphics memory (estimate: about {need:.0f} GB while generating).")
    elif need <= vram * 1.6 and (not ram or ram >= weights * 1.5 + 4):
        out.update(level="slow", label=f"Larger than your {vram:.0f} GB of graphics memory (estimate: about {need:.0f} GB). "
                                     "Forge moves parts to system memory, so it runs, but more slowly.")
    else:
        out.update(level="heavy", label=f"Much larger than your {vram:.0f} GB of graphics memory (estimate: about {need:.0f} GB). "
                                      "It may be very slow or fail to load.")
    if llm_bytes and need + llm_bytes / GB > vram and out["level"] == "good":
        out["notes"].append("While it generates, the prompt assistant's model is unloaded from the graphics card "
                            "(Wumin does this automatically).")
    if weights > 9:
        out["notes"].append("A full-precision or merged file: a half-precision (fp16) version of the same model, if "
                            "offered, gives the same images at about half the size.")
    return out
