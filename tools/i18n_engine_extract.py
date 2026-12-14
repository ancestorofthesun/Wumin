"""Collect the engine's user-facing English text into tools/i18n/engine_strings.json.

Sources: messages in the engine's Python code (raised errors, summaries, hints; f-strings become {name} templates)
and the readable fields of the shipped profiles (preset descriptions and summaries, adjustment labels).
Developer-only modules and the prompt assistant's own instructions are skipped. `--check` fails when the list is stale.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "engine"
OUT = ROOT / "tools" / "i18n" / "engine_strings.json"
SKIP_FILES = {"cli.py", "api/smoke.py", "calibration.py", "diagnostics/doctor.py", "lmstudio/profile.py",
              "lmstudio/benchmark.py", "hardware/tools.py", "prompting/intent.py", "prompting/golden.py", "i18n.py",
              "__main__.py"}
SKIP_TEXT = re.compile(r"Output JSON|Rules:|^You turn|Content preference|Style chosen by the user|Installed LoRAs you may"
                       r"|Selected LoRAs|\\\\|SOFTWARE|\(\?|^[A-Z_]+$|Usage:|https?://|^(SELECT|INSERT|UPDATE|CREATE|DELETE|ALTER|PRAGMA) "
                       r"|^[A-Z][a-z]+(-[A-Z][a-z]+)+$|\(\w+\|\w+\)|^\{\w+\} \{\w+\}|returned non-JSON|\.py$|\||Get-CimInstance|\[\^")


def template(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.replace("{", "{{").replace("}", "}}") if "{" in node.value else node.value
    if isinstance(node, ast.JoinedStr):
        out, used = [], set()
        for v in node.values:
            if isinstance(v, ast.Constant):
                out.append(v.value)
            elif isinstance(v, ast.FormattedValue):
                e = v.value
                nm = e.id if isinstance(e, ast.Name) else e.attr if isinstance(e, ast.Attribute) else "v"
                if isinstance(e, ast.Subscript) and isinstance(e.slice, ast.Constant) and isinstance(e.slice.value, str):
                    nm = e.slice.value
                if not re.match(r"^[A-Za-z_]\w*$", nm):
                    nm = "v"
                k, i = nm, 2
                while k in used:
                    k, i = f"{nm}{i}", i + 1
                used.add(k)
                out.append("{" + k + "}")
            else:
                return None
        return "".join(out)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = template(node.left), template(node.right)
        return a + b if a is not None and b is not None else None
    return None


def from_code() -> set[str]:
    found = set()
    for f in ENGINE.rglob("*.py"):
        rel = f.relative_to(ENGINE).as_posix()
        if rel in SKIP_FILES or "__pycache__" in rel:
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"))
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        parents = {}
        for p in ast.walk(tree):
            for c in ast.iter_child_nodes(p):
                parents[id(c)] = p
        for n in ast.walk(tree):
            if id(n) in docs or not isinstance(n, (ast.Constant, ast.JoinedStr, ast.BinOp)):
                continue
            if isinstance(parents.get(id(n)), (ast.BinOp, ast.JoinedStr)):
                continue                      # part of a longer expression: the whole one is collected
            s = template(n)
            if not isinstance(s, str):
                continue
            s = s.strip()
            core = re.sub(r"\{\w+\}", "", s)
            if (len(re.findall(r"[A-Za-z]{2,}", core)) >= 2 or ("{" in s and re.match(r"^[A-Z][a-z]+:? \{\w+\}\.$", s))) and re.match(r"^[A-Z“\"({]", s) and not SKIP_TEXT.search(s):
                found.add(s)
    return found


# Technical names that look like text: protocol headers, Forge's own parameter names, Civitai API values, paths.
NOT_TEXT = {"C:\\Wumin\\Forge-Neo", "Bingsu/adetailer", "{name}: {st_size} bytes, sha256 {got}",
    "Patched {rel}: ADetailer's controls load even before a checkpoint is installed", "Access-Control-Allow-Methods", "Sec-WebSocket-Accept", "Sec-WebSocket-Key", "Switching Protocols",
            "X-Content-Type-Options", "Created Date", "Most Comments", "Most Downloaded", "Most Reactions", "Highest Rated",
            "Lora hashes", "TI hashes", "Model hash", "Schedule type", "Clip skip", "Hires steps", "Hires upscale",
            "Hires upscaler", "Denoising strength", "Use same checkpoint", "Use same choices", "PID eq {pid}",
            "Scripts/python.exe", "Stable-diffusion", "C:\\Program Files",
            "C:\\Windows\\System32", "Wumin API key", "Hugging Face", "LLM {key} loaded"}


def from_profiles() -> set[str]:
    b = ENGINE / "profiles" / "builtin"
    found = set()
    for f in (b / "presets").glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        found |= {d.get("description") or ""}
        st = d.get("style") or {}
        found |= {st.get("summary") or "", st.get("variant") or ""}
        if not st:
            found.add(d.get("name") or "")
    for a in json.loads((b / "adjustments.json").read_text(encoding="utf-8"))["adjustments"]:
        found |= {a.get("label") or "", a.get("low_label") or "", a.get("high_label") or ""}
        found |= {s.get("label") or "" for s in a.get("stops") or []}
    return {x for x in found if x.strip()}


def main() -> None:
    strings = sorted((from_code() | from_profiles()) - NOT_TEXT)
    if "--check" in sys.argv:
        cur = json.loads(OUT.read_text(encoding="utf-8"))
        if cur != strings:
            sys.exit("tools/i18n/engine_strings.json is out of date: run python tools/i18n_engine_extract.py")
        return
    OUT.write_text(json.dumps(strings, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(strings)} engine strings")


if __name__ == "__main__":
    main()
