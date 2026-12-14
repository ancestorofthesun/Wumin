"""Phase 1 environment diagnostics. Read-only: inspects, never changes anything."""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import traceback
from pathlib import Path

from engine import __version__
from engine.forge import install as forge_install
from engine.forge.process import find_running
from engine.hardware import gpu, system, tools
from engine.lmstudio import install as lms_install
from engine.lmstudio.client import LMStudioClient
from engine.paths import PROJECT_ROOT
from engine.util.proc import list_processes


def _safe(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception as e:  # noqa: BLE001 - a diagnostic must never crash
        return {"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc(limit=3)}


def _project_tree(root: Path, max_depth: int = 2) -> list[str]:
    out = []
    skip = {"__pycache__", ".git", "outputs", "logs"}
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        depth = len(rel.parts)
        dirnames[:] = sorted(d for d in dirnames if d not in skip)
        if depth > max_depth:
            dirnames[:] = []
            continue
        out.append(str(rel).replace("\\", "/") + "/" if str(rel) != "." else "./")
        if depth < max_depth:
            out += [str(rel / f).replace("\\", "/") for f in sorted(filenames)]
    return out


def _lmstudio_section() -> dict:
    info = _safe(lms_install.app_info)
    info["server_config"] = _safe(lms_install.server_config)
    client = LMStudioClient()
    running = client.ping()
    info["server_running"] = running
    info["gguf_on_disk"] = _safe(lms_install.gguf_files_on_disk)
    if running:
        models = _safe(client.models)
        if isinstance(models, list):
            info["installed_models"] = [{k: m.get(k) for k in ("type", "key", "display_name", "architecture", "quantization",
                                                                "size_bytes", "max_context_length", "capabilities")}
                                        | {"loaded": bool(m.get("loaded_instances"))} for m in models]
        else:
            info["installed_models"] = models
    else:
        info["installed_models_note"] = "server not running: model list taken from disk scan only"
    procs = _safe(list_processes, ["LM Studio.exe", "lms.exe", "llmster.exe", "node.exe"])
    if isinstance(procs, list):
        info["processes"] = [{"pid": p.get("ProcessId"), "name": p.get("Name")} for p in procs
                             if "lm" in (p.get("ExecutablePath") or "").lower() or p.get("Name") != "node.exe"]
    return info


def _forge_section(configured: str | None) -> dict:
    installs = _safe(forge_install.find_installs, [configured] if configured else None)
    res: dict = {"installs": [i.to_dict() for i in installs] if isinstance(installs, list) else installs}
    primary = installs[0].path if isinstance(installs, list) and installs else configured
    if primary:
        files = _safe(forge_install.model_files, primary)
        res["model_files"] = files
        try:
            cfg = Path(primary) / "config.json"
            st = cfg.stat()
            res["config_json"] = {"bytes": st.st_size, "mtime": st.st_mtime}
            pt = Path(primary) / "params.txt"
            res["params_txt"] = {"exists": pt.exists(), "mtime": pt.stat().st_mtime if pt.exists() else None}
        except OSError as e:
            res["config_json"] = {"error": str(e)}
    running = _safe(find_running, primary)
    if isinstance(running, tuple):
        inst, procs = running
        res["running_instance"] = inst.to_dict() if inst else None
        res["forge_processes"] = [{**p, "command_line": (p.get("command_line") or "")[:400]} for p in procs]
    else:
        res["running_instance"] = running
    return res


def collect(configured_forge: str | None = None) -> dict:
    mem = _safe(system.memory_info)
    report = {
        "schema_version": 1,
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "engine_version": __version__,
        "host": platform.node(),
        "os": _safe(system.os_info),
        "cpu": _safe(system.cpu_info),
        "memory": mem,
        "disk_c": _safe(system.disk_info, "C:\\" if os.name == "nt" else "/"),
        "gpu": _safe(gpu.gpus),
        "gpu_processes": _safe(gpu.compute_processes),
        "tools": _safe(tools.dev_tools),
        "forge": _forge_section(configured_forge),
        "lmstudio": _lmstudio_section(),
        "project": {"root": str(PROJECT_ROOT), "tree": _safe(_project_tree, PROJECT_ROOT)},
    }
    return report


def _fmt_gb(b):
    return f"{system.gb(b)} GB" if isinstance(b, (int, float)) else "?"


def summarize(r: dict) -> str:
    """Human-readable Markdown summary of a doctor report."""
    L = []
    os_ = r.get("os", {})
    cpu = r.get("cpu", {})
    mem = r.get("memory", {})
    disk = r.get("disk_c", {})
    L.append(f"# Environment report ({r.get('generated_at')})\n")
    L.append("## Machine")
    L.append(f"- **OS:** {os_.get('caption') or os_.get('system')} {os_.get('version')} (build {os_.get('build')}, {os_.get('os_architecture') or os_.get('architecture')})")
    L.append(f"- **CPU:** {cpu.get('name')} ({cpu.get('cores')} cores / {cpu.get('logical_processors')} logical)")
    L.append(f"- **RAM:** {_fmt_gb(mem.get('total_bytes'))} total, {_fmt_gb(mem.get('available_bytes'))} available")
    L.append(f"- **C: drive:** {_fmt_gb(disk.get('free_bytes'))} free of {_fmt_gb(disk.get('total_bytes'))}")
    g = r.get("gpu", {})
    for x in g.get("gpus", []) or []:
        L.append(f"- **GPU {x.get('index')}:** {x.get('name')}, {x.get('memory_total_mib')} MiB VRAM "
                 f"({x.get('memory_used_mib')} used), driver {x.get('driver_version')}, CUDA {g.get('cuda_version')}, "
                 f"compute {x.get('compute_capability')}")
    if not g.get("available"):
        L.append(f"- **GPU:** unavailable ({g.get('error')})")
    t = r.get("tools", {})
    L.append("\n## Developer tools")
    for k in ("git", "node", "npm", "uv", "rustc", "cargo"):
        v = t.get(k, {})
        L.append(f"- **{k}:** {v.get('version') if v.get('found') else 'not found'}" + (f" (`{v.get('path')}`)" if v.get("found") else ""))
    py = t.get("python", {})
    for i in py.get("interpreters", []) if isinstance(py, dict) else []:
        L.append(f"- **Python {i.get('version')}:** `{i.get('path')}` ({', '.join(i.get('sources', []))})")
    vs = t.get("visual_studio", {})
    L.append(f"- **Visual Studio:** " + ("; ".join(f"{x['name']} {x['version']}" for x in vs.get("installations", [])) or "not found")
             + f"; MSVC x64 toolset: {vs.get('msvc_x64_toolset')}")
    wv = t.get("webview2", {})
    L.append(f"- **WebView2:** {wv.get('version') if wv.get('found') else 'not found'}")
    f = r.get("forge", {})
    L.append("\n## Forge Neo")
    for i in f.get("installs", []) if isinstance(f.get("installs"), list) else []:
        L.append(f"- `{i['path']}`: neo={i['is_neo']}, branch `{i.get('branch')}`, commit `{i.get('commit')}`, "
                 f"version `{i.get('version')}`, venv Python {i.get('venv_python_version')}")
    ri = f.get("running_instance")
    L.append(f"- **Running:** {'yes at ' + ri['url'] + (' (owned by engine)' if ri.get('owned') else ' (user-started)') if isinstance(ri, dict) and ri.get('url') else 'no'}")
    L.append(f"- **Forge processes seen:** {len(f.get('forge_processes') or [])}")
    for fp in f.get("forge_processes") or []:
        L.append(f"  - pid {fp.get('pid')} port {fp.get('port')} api={fp.get('api_enabled')}: `{fp.get('command_line')}`")
    mf = f.get("model_files") or {}
    if isinstance(mf, dict):
        L.append("- **Models:** " + ", ".join(f"{k}: {len(v)}" for k, v in mf.items()))
    lm = r.get("lmstudio", {})
    L.append("\n## LM Studio")
    L.append(f"- **App:** {lm.get('app_path')} (installed: {lm.get('app_installed')})")
    L.append(f"- **CLI:** {lm.get('cli')} (version {lm.get('cli_version')})")
    L.append(f"- **Server running:** {lm.get('server_running')} (config port {lm.get('server_config', {}).get('port')})")
    for m in lm.get("installed_models", []) or []:
        if isinstance(m, dict):
            q = (m.get("quantization") or {}).get("name")
            L.append(f"- model `{m.get('key')}` ({m.get('type')}, {q}, {_fmt_gb(m.get('size_bytes'))}, loaded={m.get('loaded')})")
    for m in lm.get("gguf_on_disk", []) or []:
        if isinstance(m, dict):
            L.append(f"- on disk: `{m.get('path')}` {_fmt_gb(m.get('bytes'))}{' (projector)' if m.get('is_projector') else ''}")
    return "\n".join(L) + "\n"


def write_reports(report: dict, json_path: Path, md_path: Path) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    md_path.write_text(summarize(report), encoding="utf-8")
