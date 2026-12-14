"""Which text model to suggest for the prompt assistant, from this computer's graphics and system memory.

Measured on an RTX 4060 8 GB (docs/LLM_HARDWARE_PROFILES.md): Qwen3.5-9B Q4_K_M needs ~5.5 GB of video memory and
fits once Forge's model is unloaded (Wumin does that between steps); the 4B needs ~4.1 GB and is twice as fast.
"""
from __future__ import annotations

GIB = 1024**3

MODELS = {
    "qwen3.5-9b": {"key": "qwen3.5-9b", "label": "Qwen3.5 9B", "repo": "lmstudio-community/Qwen3.5-9B-GGUF",
                   "quant": "Q4_K_M", "approx_bytes": 5_627_044_256, "vram_gib": 5.6,
                   "summary": "Understands longer, more detailed descriptions best. About 5 seconds per description."},
    "qwen3.5-4b": {"key": "qwen3.5-4b", "label": "Qwen3.5 4B", "repo": "lmstudio-community/Qwen3.5-4B-GGUF",
                   "quant": "Q4_K_M", "approx_bytes": 2_740_000_000, "vram_gib": 4.1,
                   "summary": "Lighter and about twice as fast. Good for shorter descriptions."},
}


def recommend(vram_bytes: int | None, ram_bytes: int | None) -> dict:
    vram = (vram_bytes or 0) / GIB
    ram = (ram_bytes or 0) / GIB
    if not vram_bytes:
        pick, why = "qwen3.5-4b", ("Wumin couldn't read your graphics card's memory, so it suggests the lighter model. "
                                   "It works on any computer that can run Forge.")
    elif vram >= 7.5 and ram >= 15:
        pick, why = "qwen3.5-9b", (f"Your graphics card has {vram:.0f} GB of memory and your computer {ram:.0f} GB, "
                                   "enough for the larger model. Wumin unloads it while a picture is painted.")
    elif vram >= 5:
        pick, why = "qwen3.5-4b", f"With {vram:.0f} GB of graphics memory, the lighter model leaves room and stays quick."
    else:
        pick, why = "qwen3.5-4b", (f"Your graphics card has {vram:.0f} GB of memory. The lighter model will partly run "
                                   "on the processor, which is slower but works.")
    other = [m for k, m in MODELS.items() if k != pick]
    return {"choice": MODELS[pick], "why": why, "alternatives": other,
            "hardware": {"vram_gib": round(vram, 1) if vram_bytes else None, "ram_gib": round(ram, 1) if ram_bytes else None}}


def matches(model_key: str, llm_keys: list[str]) -> str | None:
    """The installed LM Studio key for a suggested model (LM Studio derives keys from the folder name)."""
    for k in llm_keys:
        if k == model_key or k.split("@")[0] == model_key or k.endswith("/" + model_key):
            return k
    return None
