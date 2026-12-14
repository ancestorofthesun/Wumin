"""GPU resource arbiter for an 8 GB card shared by Forge and the LM Studio LLM.

Strategy "sequential" (default, safest):
  before LLM work   -> if VRAM is short, ask Forge to unload its checkpoint
  before generation -> unload every LLM instance in LM Studio, verify it is gone
Strategy "coexist": no unloading (for big GPUs). "llm_cpu" is reserved for later.

Every step records an nvidia-smi snapshot so placement is measured, not guessed.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from engine.errors import ConfigError, EngineError
from engine.hardware import gpu

STRATEGIES = ("sequential", "coexist")


@dataclass
class ArbiterLog:
    events: list[dict] = field(default_factory=list)

    def add(self, step: str, **data) -> None:
        self.events.append({"t": round(time.time(), 2), "step": step, **data})


class GpuArbiter:
    def __init__(self, strategy: str, *, lm_client=None, forge_client_fn: Callable[[], object] | None = None,
                 snapshot_fn: Callable[[], dict | None] = gpu.vram_snapshot):
        if strategy not in STRATEGIES:
            raise ConfigError(f"Unknown arbiter strategy '{strategy}'", details={"supported": STRATEGIES})
        self.strategy = strategy
        self.lm = lm_client
        self.forge_fn = forge_client_fn
        self.snapshot = snapshot_fn
        self.log = ArbiterLog()

    def _snap(self, label: str) -> dict | None:
        s = self.snapshot()
        compact = None if s is None else {"used_mib": s.get("memory_used_mib"), "free_mib": s.get("memory_free_mib")}
        self.log.add(f"vram:{label}", **(compact or {"available": False}))
        return s

    @staticmethod
    def llm_need_mib(model: dict) -> int:
        """VRAM an LLM needs: the measured cost from `engine llm profile` (+5%) when one exists on this machine,
        otherwise an estimate from the file size (weights + 8k-context KV cache + runtime buffers)."""
        try:
            from engine.lmstudio.profile import profiles_path  # noqa: PLC0415
            import json  # noqa: PLC0415
            prof = json.loads(profiles_path().read_text()).get("models", {}).get(model.get("key"), {})
            if prof.get("vram_cost_mib"):
                return int(prof["vram_cost_mib"] * 1.05)
        except (OSError, ValueError):
            pass
        return int((model.get("size_bytes") or 0) / 1024**2 * 1.1) + 700

    def prepare_for_llm(self, model: dict) -> None:
        before = self._snap("before_llm")
        if self.strategy != "sequential" or before is None:
            return
        need_mib = self.llm_need_mib(model)
        free = before.get("memory_free_mib") or 0
        if free < need_mib and self.forge_fn is not None:
            forge = self.forge_fn()
            if forge is not None:
                try:
                    forge.unload_checkpoint()
                    self.log.add("forge_unload_checkpoint", reason=f"free {free} MiB < needed ~{need_mib} MiB")
                except EngineError as e:
                    self.log.add("forge_unload_checkpoint_failed", error=e.message)
                after = self._snap("after_forge_unload")
                free = (after or {}).get("memory_free_mib") or free
            else:
                self.log.add("forge_not_found", reason="no running Forge to free VRAM from")
        if free < need_mib:
            # LM Studio will still load, but on Windows the overflow spills into shared system memory.
            self.log.add("vram_short_for_llm", free_mib=free, needed_mib=need_mib)

    def after_llm_loaded(self) -> None:
        self._snap("llm_loaded")

    def prepare_for_generation(self) -> dict:
        """Returns {"llm_unloaded": [...], "llm_still_loaded": bool}."""
        self._snap("before_generation")
        result = {"llm_unloaded": [], "llm_still_loaded": False}
        if self.strategy == "sequential" and self.lm is not None and self.lm.ping():
            result["llm_unloaded"] = self.lm.unload_all()
            if result["llm_unloaded"]:
                self.log.add("llm_unload", instances=result["llm_unloaded"])
                time.sleep(1.0)  # give the driver a moment to release memory
            result["llm_still_loaded"] = bool(self.lm.loaded_llms())
        self._snap("generation_ready")
        return result

    def after_generation(self) -> None:
        self._snap("after_generation")
