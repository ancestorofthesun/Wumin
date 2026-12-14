"""Engine messages in the user's language (final milestone).

The engine writes its messages in English, as before. At the API boundary (JSON responses and WebSocket events)
user-facing text is translated with engine/locales/<lang>.json. A catalog key is an English template: plain text, or
text with {placeholders} where the engine fills in names, sizes and so on. A message that matches a template is
rewritten with the translation, and the filled-in values are carried over unchanged (file names, model names, sizes).

Only the fields people read are touched (see FREE_TEXT_KEYS and EXACT_KEYS). Anything that matches no template stays as
it is, so nothing technical (ids, paths, prompts, model output) is ever altered. The language is app_settings
ui.language; English, or no catalog, leaves everything as it is.
"""
from __future__ import annotations

import json
import re
import threading
from functools import lru_cache
from pathlib import Path

LOCALES_DIR = Path(__file__).resolve().parent / "locales"
LANGS = ("en", "es", "fr", "sv", "zh-CN", "ja", "ko")

# Free text written for people: full templates (with placeholders) may apply.
FREE_TEXT_KEYS = {"message", "summary", "why", "hint", "note", "notes", "reason", "skipped", "warnings", "warning",
                  "errors", "explanation", "advice", "detail_text", "status_text", "text", "problems", "changes"}
# Labels and descriptions from Wumin's own data (presets, adjustments, steps): exact matches only.
EXACT_KEYS = {"label", "low_label", "high_label", "description", "summary", "name", "title", "sub", "variant", "about", "uses"}
_PH = re.compile(r"\{(\w+)\}")

_lock = threading.Lock()
_lang = "en"


def set_language(lang: str | None) -> None:
    global _lang
    with _lock:
        _lang = lang if lang in LANGS else "en"


def language() -> str:
    return _lang


@lru_cache(maxsize=8)
def _catalog(lang: str):
    """(exact map, [(regex, names, translation)] sorted most specific first)."""
    try:
        data = json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, []
    exact, patterns = {}, []
    for src, dst in data.items():
        if not isinstance(dst, str) or not dst or src.startswith("_"):
            continue
        names = _PH.findall(src)
        if not names:
            exact[src] = dst
            continue
        literal = _PH.sub("", src)
        if len(re.findall(r"[A-Za-z]{2,}", literal)) < 2:       # too little fixed text to recognise safely
            continue
        parts, pos, seen = [], 0, set()
        for m in _PH.finditer(src):
            parts.append(re.escape(src[pos:m.start()]))
            n = m.group(1)
            parts.append(f"(?P=g_{n})" if n in seen else f"(?P<g_{n}>.+?)")
            seen.add(n)
            pos = m.end()
        parts.append(re.escape(src[pos:]))
        try:
            rx = re.compile("^" + "".join(parts) + "$", re.S)
        except re.error:
            continue
        patterns.append((len(literal), rx, dst))
    patterns.sort(key=lambda x: -x[0])
    return exact, [(rx, dst) for _, rx, dst in patterns]


def _one(s: str, lang: str, templates: bool) -> str | None:
    exact, patterns = _catalog(lang)
    if s in exact:
        return exact[s]
    if not templates:
        return None
    for rx, dst in patterns:
        m = rx.match(s)
        if m:
            vals = {k[2:]: v for k, v in m.groupdict().items()}
            return _PH.sub(lambda mm: vals.get(mm.group(1), mm.group(0)), dst)
    return None


def tr(s: str, lang: str | None = None, *, templates: bool = True) -> str:
    """Translate one English message; unchanged when nothing matches."""
    lang = lang or _lang
    if lang == "en" or not isinstance(s, str) or not s.strip() or len(s) > 2000:
        return s
    hit = _one(s, lang, templates)
    if hit is not None:
        return hit
    if templates:
        # messages joined from several sentences: translate the pieces that are known
        parts = re.split(r"(?<=[.!?:])\s+(?=[A-Z“\"(])", s)
        if len(parts) > 1:
            out = [_one(p, lang, True) for p in parts]
            if any(o is not None for o in out):
                sep = "" if lang in ("zh-CN", "ja") else " "
                return sep.join(o if o is not None else p for o, p in zip(out, parts))
    return s


def localize(obj, lang: str | None = None, _key: str | None = None, _depth: int = 0):
    """A copy of a JSON-like response with its readable fields translated."""
    lang = lang or _lang
    if lang == "en" or _depth > 12:
        return obj
    if isinstance(obj, dict):
        return {k: localize(v, lang, k, _depth + 1) for k, v in obj.items()}
    if isinstance(obj, list):
        return [localize(v, lang, _key, _depth + 1) for v in obj]
    if isinstance(obj, str) and _key:
        if _key in FREE_TEXT_KEYS:
            return tr(obj, lang)
        if _key in EXACT_KEYS:
            return tr(obj, lang, templates=False)
    return obj


def catalog_keys(lang: str) -> set[str]:
    try:
        return set(json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()
