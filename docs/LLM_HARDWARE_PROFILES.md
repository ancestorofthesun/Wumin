# Prompt-assistant models: measured reference

Measured 2026-12-06 with `engine llm profile <key> --cycle`. Raw data is in `data/benchmarks/llm_profiles.json`
and is updated each time the command runs. The GPU arbiter reads the measured VRAM cost from that file.

**Machine:** RTX 4060, 8188 MiB VRAM, driver 621.14 · Ryzen 5 7600 · 31.1 GiB RAM · LM Studio 0.4.29.
**Load settings (LM Studio defaults):** 8192 context, flash attention on, KV cache on the GPU, full GPU offload.

| | Qwen3.5-4B Q4_K_M (fallback) | Qwen3.5-9B Q4_K_M (new) |
|---|---|---|
| File | 3.38 GB (with vision projector) | 5.63 GB (5,627,044,256 B, text only) |
| VRAM when loaded | **+4088 MiB** | **+5469 to 5489 MiB** |
| System RAM when loaded | ~3.0–3.1 GB | ~5.4–5.8 GB |
| Load time (from disk cache) | 2.7–4.2 s | 3.4 s |
| Reload after a Forge job | 2.7 s | 3.4 s |
| Time to first token | 0.07–0.08 s | 0.09–0.10 s |
| Decode speed | **75 tok/s** | **44.7 tok/s** |
| One prompt interpretation (structured JSON) | 2.8–2.9 s | 5.4–5.5 s |
| VRAM released on unload | 4096 MiB (all of it) | 5496 MiB (all of it) |

Baseline VRAM with nothing loaded is about 810–890 MiB (Windows desktop and the Forge process with no checkpoint).
Forge with the Anima checkpoint loaded uses about 6300 MiB in total.

## What this means on an 8 GB card

- **Neither model can share the GPU with Forge's loaded checkpoint.** With the checkpoint in memory, 1.5–1.6 GB is
  free, so the sequential arbiter has to unload one before loading the other. Both directions were tested live and
  passed, for both models:
  - **Before generation:** the LLM is unloaded, VRAM drops from 6338 to 850 MiB, and the generation runs.
  - **After generation:** Forge's checkpoint is unloaded, VRAM drops from 6304 to 866 MiB, the LLM reloads in
    3.4 s and answers at full speed (44.8 tok/s).
- **What happens if the arbiter is skipped.** An earlier run, before the fix described below, loaded the 9B model
  while Forge still held its checkpoint. VRAM rose to 7678 of 8188 MiB, only 279 MiB stayed free, and free system
  RAM dropped by about 10 GB as the driver spilled into shared memory. The cause was that an LLM loaded outside a
  generation job couldn't find the running Forge, so the arbiter skipped the unload. That is now fixed: the arbiter
  locates any running Forge itself, logs `vram_short_for_llm` when it still can't make room, and uses these measured
  costs (+5%) in place of a file-size guess.
- **Cost of switching models:** the 9B adds about 2.6 s per interpretation. A model swap costs about 3–4 s per
  direction. An assisted generation with the quick-test preset (768², 12 steps) took 19.9 s with the 4B and 27.6 s with the
  9B end to end. That covers the LLM load, the interpretation, the unload, Forge reloading its checkpoint and the
  generation itself.

## Recommendation rule for other hardware (derived from these numbers)

Required VRAM ≈ the GGUF size × 1.0–1.2 + 0.6–0.7 GB for an 8k context. With a vision projector, add its size.

| Free VRAM after the image model is unloaded | Suggested text model |
|---|---|
| < 4.5 GB | 4B Q4_K_M, or keep the LLM off the GPU |
| 4.5–6.5 GB | 4B (fast) or 9B Q4_K_M (better; this machine) |
| 6.5–10 GB | 9B Q4_K_M/Q6_K |
| ≥ 12 GB | 9B Q8_0, or a 12–14B Q4 model alongside the image model |

These are starting points measured on one machine. Run `engine llm profile` on new hardware before relying on them.

## Provenance and integrity

- The engine's Hugging Face downloader fetched `lmstudio-community/Qwen3.5-9B-GGUF` / `Qwen3.5-9B-Q4_K_M.gguf` at
  about 87 MiB/s. It skipped the vision projector and every other file.
- SHA-256 `cd76ec205963b3b33350093e6904d9de16c4e666fd104e1f632d25c7f15f2a13` was checked twice: once during the
  download and again by an independent re-hash (`engine llm verify`). Both matched Hugging Face's LFS hash.
- The provenance is recorded in `data/config/llm_models.json`.
- LM Studio found the new model on its own (key `qwen3.5-9b`). There was a short delay: the listing taken right
  after the download still showed only the 4B; the next one included the 9B.
- The 4B was not modified: the before/after file fingerprints (size and mtime) are identical for every other GGUF
  in LM Studio's folder (`other_models_untouched: true`). The configured default model was not changed.
