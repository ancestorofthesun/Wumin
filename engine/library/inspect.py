"""What is this model file? Read from the file itself, never from its name.

A .safetensors file starts with an 8-byte little-endian header length and a JSON header that lists every tensor
(name, dtype, shape) plus optional string metadata. Reading it costs a few kilobytes to a few megabytes, never the
weights. Tensor names reveal the network layout, which identifies

  * the kind: checkpoint, LoRA (incl. LoCon/LoHa/LoKr), VAE, text encoder, upscaler;
  * the architecture: Anima (Cosmos-Predict2), SDXL, SD 1.5, SD 2.x, Flux, Chroma, SD3, Qwen-Image, Wan, Lumina.

Training metadata (ss_base_model_version, modelspec.architecture) is used only as supporting evidence: it is
written by training scripts and is sometimes wrong (two of the user's Anima LoRAs claim SD1).

SDXL fine-tune families (Illustrious, Pony, NoobAI) share one layout and can't be told apart by tensors; the
Civitai lookup by hash settles that (engine.library.index).

Pickle formats (.ckpt/.pt/.pth/.bin) are never unpickled: loading a pickle can run code. They are reported as
'unverifiable' and installed only if the user says what they are.
"""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path

MAX_HEADER = 64 * 1024 * 1024
SAFE_EXT = (".safetensors",)
PICKLE_EXT = (".ckpt", ".pt", ".pth", ".bin")
GGUF_EXT = (".gguf",)
MODEL_EXT = SAFE_EXT + PICKLE_EXT + GGUF_EXT

# Kinds Wumin can install, with the Forge folder each goes to (relative to <forge>/models).
KIND_DIRS = {"checkpoint": "Stable-diffusion", "lora": "Lora", "vae": "VAE", "text_encoder": "text_encoder",
             "upscaler": "ESRGAN", "embedding": "embeddings"}
KIND_LABELS = {"checkpoint": "Image model (checkpoint)", "lora": "LoRA", "vae": "VAE", "text_encoder": "Text encoder",
               "upscaler": "Upscaler", "embedding": "Embedding"}

ARCH_LABELS = {"anima": "Anima", "sdxl": "SDXL", "illustrious": "Illustrious (SDXL)", "pony": "Pony (SDXL)",
               "noobai": "NoobAI (SDXL)", "sd15": "SD 1.5", "sd2": "SD 2.x", "flux": "Flux", "chroma": "Chroma",
               "sd3": "SD 3", "qwen_image": "Qwen-Image", "wan": "Wan", "lumina": "Lumina / Z-Image",
               "cosmos": "Cosmos", "unknown": "Unknown"}
SDXL_FAMILY = {"sdxl", "illustrious", "pony", "noobai"}


class NotSafetensors(ValueError):
    pass


def read_header(path: Path) -> tuple[dict, dict]:
    """(tensors, metadata). Raises NotSafetensors for anything that isn't a well-formed safetensors file."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        raw = f.read(8)
        if len(raw) != 8:
            raise NotSafetensors("The file is too small to be a model.")
        n = struct.unpack("<Q", raw)[0]
        if n < 2 or n > MAX_HEADER or n + 8 > size:
            raise NotSafetensors("The file doesn't start with a safetensors header.")
        head = f.read(n)
    try:
        h = json.loads(head)
    except ValueError:
        raise NotSafetensors("The safetensors header isn't valid JSON.") from None
    if not isinstance(h, dict):
        raise NotSafetensors("The safetensors header isn't a JSON object.")
    meta = h.pop("__metadata__", None) or {}
    if not isinstance(meta, dict):
        meta = {}
    tensors = {k: v for k, v in h.items() if isinstance(v, dict) and "shape" in v}
    if not tensors:
        raise NotSafetensors("The file contains no tensors.")
    end = max((v.get("data_offsets") or [0, 0])[1] for v in tensors.values())
    if 8 + n + end > size:
        raise NotSafetensors("The file is shorter than its header says (an incomplete download?).")
    return tensors, {str(k): str(v) for k, v in meta.items()}


_LORA_MARK = re.compile(r"(lora_down|lora_up|lora_A|lora_B|\.alpha$|hada_w|lokr_w|oft_|\.dora_scale$|lora\.down|lora\.up)")


def _shape(t: dict, key: str):
    v = t.get(key)
    return v.get("shape") if v else None


def _ctx_dim(tensors: dict) -> int | None:
    """Cross-attention context width of a UNet LoRA: 768 SD1, 1024 SD2, 2048 SDXL."""
    for k, v in tensors.items():
        if ("attn2" in k and ("to_k" in k or "to_v" in k)) and ("lora_down" in k or "lora_A" in k or "lora.down" in k):
            s = v.get("shape") or []
            if len(s) == 2:
                return int(s[1])
    return None


def _meta_arch(meta: dict) -> str | None:
    s = " ".join(str(meta.get(k, "")) for k in ("ss_base_model_version", "modelspec.architecture",
                                                 "ss_sd_model_name")).lower()
    if not s.strip():
        return None
    for needle, arch in (("anima", "anima"), ("flux", "flux"), ("chroma", "chroma"), ("sdxl", "sdxl"),
                         ("stable-diffusion-xl", "sdxl"), ("illustrious", "illustrious"), ("pony", "pony"),
                         ("noob", "noobai"), ("sd3", "sd3"), ("qwen", "qwen_image"), ("wan", "wan"),
                         ("sd_v2", "sd2"), ("stable-diffusion-v2", "sd2"), ("sd_v1", "sd15"),
                         ("stable-diffusion-v1", "sd15")):
        if needle in s:
            return arch
    return None


def detect(tensors: dict, meta: dict | None = None) -> dict:
    """{kind, architecture, evidence, lora_format?, meta_architecture?, notes[]} from a parsed header."""
    meta = meta or {}
    keys = list(tensors)
    ks = set(keys)
    joined = "\n".join(keys)
    out: dict = {"kind": "unknown", "architecture": "unknown", "evidence": "", "notes": []}
    m_arch = _meta_arch(meta)
    if m_arch:
        out["meta_architecture"] = m_arch

    def has(sub: str) -> bool:
        return sub in joined

    if any(_LORA_MARK.search(k) for k in keys[:400]) or any(_LORA_MARK.search(k) for k in keys[-400:]):
        out["kind"] = "lora"
        out["lora_format"] = "loha" if has("hada_w") else "lokr" if has("lokr_w") else "lora"
        if has("adaln_modulation") or re.search(r"(lora_unet_blocks_\d+_(cross_attn|self_attn)_\w+_proj|"
                                                r"diffusion_model\.blocks\.\d+\.(cross_attn|self_attn)\.\w+_proj)", joined):
            out.update(architecture="anima", evidence="Cosmos/Anima block names (blocks.N.*_proj, adaln_modulation)")
        elif has("double_blocks") or has("single_blocks") or has("single_transformer_blocks"):
            arch = "chroma" if m_arch == "chroma" else "flux"
            out.update(architecture=arch, evidence="Flux-style double/single blocks")
        elif has("joint_blocks"):
            out.update(architecture="sd3", evidence="SD3 joint blocks")
        elif re.search(r"(lora_unet_|unet\.|diffusion_model\.)(input_blocks|output_blocks|down_blocks|up_blocks|middle_block|mid_block)", joined):
            ctx = _ctx_dim(tensors)
            if has("lora_te2_") or has("text_encoder_2") or ctx == 2048:
                out.update(architecture="sdxl", evidence=f"UNet LoRA, second text encoder or 2048-wide cross-attention")
            elif ctx == 1024:
                out.update(architecture="sd2", evidence="UNet LoRA, 1024-wide cross-attention")
            elif ctx == 768 or has("lora_te_text_model"):
                out.update(architecture="sd15", evidence="UNet LoRA, 768-wide cross-attention")
            else:
                out.update(architecture=m_arch or "unknown", evidence="UNet LoRA; width not readable, using metadata" if m_arch else "UNet LoRA of unknown width")
        elif re.search(r"blocks[._]\d+[._](self_attn|cross_attn)[._][qkvo]\b", joined) or has("ffn_0") or has("ffn.0"):
            out.update(architecture="wan", evidence="Wan block names")
        elif has("transformer_blocks") and (has("img_mod") or has("txt_mod")):
            out.update(architecture="qwen_image", evidence="Qwen-Image transformer blocks")
        else:
            out.update(architecture=m_arch or "unknown", evidence="from training metadata only" if m_arch else "layout not recognised")
        if m_arch and out["architecture"] not in ("unknown", m_arch) and not (
                m_arch in SDXL_FAMILY and out["architecture"] in SDXL_FAMILY):
            out["notes"].append(f"The training metadata says {ARCH_LABELS.get(m_arch, m_arch)}, but the tensors are "
                                f"{ARCH_LABELS.get(out['architecture'], out['architecture'])}; the tensors decide.")
        return out

    # full models
    if any(k.startswith("net.blocks.") for k in keys[:2000]) or "net.x_embedder.proj.1.weight" in ks:
        arch = "anima" if any(k.startswith("net.llm_adapter") for k in keys) else "cosmos"
        out.update(kind="checkpoint", architecture=arch, evidence="Cosmos-Predict2 network (net.blocks)" +
                   (" with Anima's LLM adapter" if arch == "anima" else ""))
        return out
    dm = "model.diffusion_model."
    if any(k.startswith(dm) for k in keys[:5000]) or any(k.startswith(dm) for k in keys[-5000:]):
        if has(dm + "double_blocks"):
            arch = "chroma" if has("distilled_guidance_layer") else "flux"
            out.update(kind="checkpoint", architecture=arch, evidence="Flux-style double blocks")
        elif has(dm + "joint_blocks"):
            out.update(kind="checkpoint", architecture="sd3", evidence="SD3 joint blocks")
        elif has(dm + "input_blocks"):
            if has("conditioner.embedders.1") or has(dm + "label_emb"):
                out.update(kind="checkpoint", architecture="sdxl", evidence="SDXL UNet with two text encoders")
            else:
                k = next((k for k in keys if k.startswith(dm) and "attn2.to_k.weight" in k), None)
                ctx = (_shape(tensors, k) or [0, 0])[1] if k else None
                arch = "sd2" if ctx == 1024 else "sd15"
                out.update(kind="checkpoint", architecture=arch, evidence=f"UNet with {ctx or 768}-wide cross-attention")
        elif has(dm + "transformer_blocks") and (has("img_mod") or has("txt_mod")):
            out.update(kind="checkpoint", architecture="qwen_image", evidence="Qwen-Image transformer")
        elif has(dm + "layers.") and has("cap_embedder"):
            out.update(kind="checkpoint", architecture="lumina", evidence="Lumina-style transformer")
        elif has(dm + "blocks.") and has("head.modulation"):
            out.update(kind="checkpoint", architecture="wan", evidence="Wan transformer")
        else:
            out.update(kind="checkpoint", architecture="unknown", evidence="diffusion model of unknown layout")
        if out["kind"] == "checkpoint" and not (has("first_stage_model.") or has("vae.")):
            out["notes"].append("No VAE inside the file; it needs a separate VAE.")
        return out
    # diffusion-only files (no "model.diffusion_model." prefix)
    if has("double_blocks.") and has("single_blocks."):
        out.update(kind="checkpoint", architecture="chroma" if has("distilled_guidance_layer") else "flux",
                   evidence="Flux-style transformer only (needs separate text encoders and VAE)")
        out["notes"].append("Diffusion model only: it needs separate text encoders and a VAE.")
        return out
    if has("transformer_blocks.") and (has("img_mod") or has("txt_mod")):
        out.update(kind="checkpoint", architecture="qwen_image", evidence="Qwen-Image transformer only")
        out["notes"].append("Diffusion model only: it needs a separate text encoder and VAE.")
        return out
    if has("input_blocks.") and has("label_emb"):
        out.update(kind="checkpoint", architecture="sdxl", evidence="SDXL UNet only")
        out["notes"].append("UNet only: it needs separate text encoders and a VAE.")
        return out
    # components
    if (has("decoder.up") or has("decoder.upsamples") or has("decoder.mid")) and (has("encoder.down") or has("encoder.downsamples") or has("encoder.mid")) \
            and not has("diffusion"):
        out.update(kind="vae", evidence="encoder/decoder pair")
        out["architecture"] = "qwen_image" if has("upsamples") else "unknown"
        if out["architecture"] == "qwen_image":
            out["notes"].append("Qwen-Image style VAE (also used by Anima and Wan).")
        return out
    if has("text_model.encoder.layers") or has("encoder.block.0.layer") or (has("model.layers.") and has("embed_tokens")):
        out.update(kind="text_encoder", evidence="language-model / CLIP / T5 layers")
        return out
    if any(k.startswith(("model.0.weight", "conv_first.", "body.0.")) for k in keys) or has("RRDB"):
        out.update(kind="upscaler", evidence="ESRGAN-style network")
        return out
    if "emb_params" in ks or "string_to_param" in joined or ("clip_l" in ks and "clip_g" in ks):
        out.update(kind="embedding", evidence="textual-inversion vectors")
        return out
    out["evidence"] = "layout not recognised"
    return out


def inspect_file(path: Path) -> dict:
    """Everything Wumin can tell about a model file without loading its weights (no hashing here)."""
    path = Path(path)
    st = path.stat()
    info: dict = {"file": path.name, "bytes": st.st_size, "ext": path.suffix.lower(), "format": None,
                  "kind": "unknown", "architecture": "unknown", "evidence": "", "notes": [], "metadata": {}}
    ext = path.suffix.lower()
    if ext in SAFE_EXT:
        try:
            tensors, meta = read_header(path)
        except (NotSafetensors, OSError) as e:
            info.update(format="invalid", error=str(e))
            return info
        info["format"] = "safetensors"
        info["tensor_count"] = len(tensors)
        info.update(detect(tensors, meta))
        info["metadata"] = useful_metadata(meta)
        return info
    if ext in PICKLE_EXT:
        info.update(format="pickle", evidence="pickle formats can't be inspected safely")
        info["notes"].append("This file is in a pickle format. Wumin doesn't open pickles (they can run code), "
                             "so it can't confirm what the file is.")
        return info
    if ext in GGUF_EXT:
        with open(path, "rb") as f:
            ok = f.read(4) == b"GGUF"
        info.update(format="gguf" if ok else "invalid", evidence="GGUF container" if ok else "not a GGUF file")
        if ok:
            info["notes"].append("A GGUF (quantised) model. Forge Neo can load some GGUF diffusion models, "
                                 "but Wumin can't identify their architecture yet.")
        return info
    info.update(format="unsupported", error=f"'{ext or path.name}' isn't a model format Wumin installs.")
    return info


_META_KEEP = ("ss_base_model_version", "modelspec.architecture", "modelspec.title", "modelspec.description",
              "modelspec.author", "modelspec.trigger_phrase", "modelspec.resolution", "ss_network_module",
              "ss_network_dim", "ss_network_alpha", "ss_output_name", "ss_sd_model_name", "ss_resolution")


def useful_metadata(meta: dict) -> dict:
    """The few metadata fields worth showing (shortened); training logs and tag dumps are left out."""
    out = {k: meta[k][:300] for k in _META_KEEP if meta.get(k)}
    tags = meta.get("ss_tag_frequency")
    if tags:
        try:
            freq: dict[str, int] = {}
            for folder in json.loads(tags).values():
                for t, n in folder.items():
                    freq[t.strip()] = freq.get(t.strip(), 0) + int(n)
            out["top_tags"] = [t for t, _ in sorted(freq.items(), key=lambda x: -x[1])[:16]]
        except (ValueError, AttributeError, TypeError):
            pass
    return out
