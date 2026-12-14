"""Request validation for the local HTTP API. Everything coming over the wire is checked here before it reaches
the engine: known keys only, bounded strings and numbers, ids that cannot be paths."""
from __future__ import annotations

import re

from engine.errors import ValidationError

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\- ]{0,127}$")
MAX_TEXT = 4000

NUM_RULES = {  # key: (type, min, max)
    "steps": (int, 1, 150), "width": (int, 64, 4096), "height": (int, 64, 4096), "seed": (int, -1, 2**32 - 1),
    "batch_size": (int, 1, 8), "cfg_scale": (float, 0.0, 30.0), "shift": (float, 0.0, 20.0),
}
STR_KEYS = ("checkpoint", "sampler", "scheduler")
LIST_STR_KEYS = ("negative_extra", "positive_extra", "intent_locks")
BOOL_KEYS = ("quality_prefix",)
ALLOWED_OVERRIDES = set(NUM_RULES) | set(STR_KEYS) | set(LIST_STR_KEYS) | set(BOOL_KEYS) | {"loras", "adetailer",
                                                                                     "negative_prompt"}
NEGATIVE_MAX = 4000
LOCKS = ("composition", "setting", "lighting", "mood")  # = prompting.intent.LOCK_TEXT


def _fail(msg: str, field: str | None = None):
    raise ValidationError(msg, details={"field": field} if field else None)


def ident(v, field: str) -> str:
    if not isinstance(v, str) or not ID_RE.match(v) or ".." in v or "/" in v or "\\" in v:
        _fail(f"'{field}' must be a simple name (letters, digits, . _ - space), not a path.", field)
    return v


def text(v, field: str, *, required: bool = True, max_len: int = MAX_TEXT) -> str | None:
    if v is None and not required:
        return None
    if not isinstance(v, str) or (required and not v.strip()):
        _fail(f"'{field}' must be a non-empty string.", field)
    if len(v) > max_len:
        _fail(f"'{field}' is longer than {max_len} characters.", field)
    return v


def _num(v, key, field=None):
    field = field or key
    typ, lo, hi = NUM_RULES[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        _fail(f"'{field}' must be a number.", field)
    if typ is int and float(v) != int(v):
        _fail(f"'{field}' must be a whole number.", field)
    v = typ(v)
    if not lo <= v <= hi:
        _fail(f"'{field}' must be between {lo} and {hi}.", field)
    return v


def overrides(d) -> dict:
    if d is None:
        return {}
    if not isinstance(d, dict):
        _fail("'overrides' must be an object.", "overrides")
    unknown = set(d) - ALLOWED_OVERRIDES
    if unknown:
        _fail(f"Unknown override keys: {sorted(unknown)}", "overrides")
    out: dict = {}
    for k, v in d.items():
        f = f"overrides.{k}"
        if k in NUM_RULES:
            out[k] = _num(v, k, f)
        elif k in STR_KEYS:
            out[k] = text(v, f, max_len=256)
        elif k in BOOL_KEYS:
            if not isinstance(v, bool):
                _fail(f"'{f}' must be true or false.", f)
            out[k] = v
        elif k in LIST_STR_KEYS:
            if not isinstance(v, list) or len(v) > 64 or not all(isinstance(x, str) and len(x) <= 200 for x in v):
                _fail(f"'{f}' must be a list of short strings.", f)
            if k == "intent_locks" and set(v) - set(LOCKS):
                _fail(f"'{f}' may only contain {list(LOCKS)}.", f)
            out[k] = list(v)
        elif k == "negative_prompt":
            # the user's "Things to avoid", verbatim (weights like (bad:1.2) are kept as written); may be empty
            if not isinstance(v, str) or len(v) > NEGATIVE_MAX or "\0" in v:
                _fail(f"'{f}' must be text of at most {NEGATIVE_MAX} characters.", f)
            out[k] = v
        elif k == "loras":
            out[k] = loras(v)
        elif k == "adetailer":
            if v is not None and not isinstance(v, (bool, dict)):
                _fail(f"'{f}' must be null, a boolean or an object.", f)
            out[k] = v
    return out


def loras(v) -> list[dict]:
    if not isinstance(v, list) or len(v) > 8:
        _fail("'loras' must be a list of at most 8 items.", "loras")
    out = []
    for i, item in enumerate(v):
        f = f"loras[{i}]"
        if isinstance(item, str):
            item = {"id": item}
        if not isinstance(item, dict) or set(item) - {"id", "weight"}:
            _fail(f"'{f}' must be {{id, weight?}}.", f)
        e = {"id": ident(item.get("id"), f + ".id")}
        if item.get("weight") is not None:
            w = item["weight"]
            if isinstance(w, bool) or not isinstance(w, (int, float)) or not -4.0 <= w <= 4.0:
                _fail(f"'{f}.weight' must be a number between -4 and 4.", f)
            e["weight"] = float(w)
        out.append(e)
    return out


HISTORY_ID_RE = re.compile(r"^[0-9]{8}_[0-9]{6}_[0-9a-f]{6}$")
MAX_IMAGE_B64 = 40 * 1024 * 1024  # ~30 MB of PNG


def history_id(v, field: str) -> str:
    if not isinstance(v, str) or not HISTORY_ID_RE.match(v):
        _fail(f"'{field}' must be a history id.", field)
    return v


def _b64(v, field: str) -> str:
    if not isinstance(v, str) or not v or len(v) > MAX_IMAGE_B64:
        _fail(f"'{field}' must be base64 PNG data (max ~30 MB).", field)
    return v


def _hires(v) -> dict | None:
    if v is None:
        return None
    if not isinstance(v, dict) or set(v) - {"scale", "upscaler", "denoise", "steps"}:
        _fail("'hires' must be {scale, upscaler, denoise, steps}.", "hires")
    out = {"scale": 1.5, "upscaler": "Latent", "denoise": 0.35, "steps": 0}
    for k, (lo, hi) in {"scale": (1.0, 4.0), "denoise": (0.0, 1.0), "steps": (0, 150)}.items():
        if k in v:
            x = v[k]
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not lo <= x <= hi:
                _fail(f"'hires.{k}' must be between {lo} and {hi}.", f"hires.{k}")
            out[k] = int(x) if k == "steps" else float(x)
    if "upscaler" in v:
        out["upscaler"] = text(v["upscaler"], "hires.upscaler", max_len=120)
    return out


def appearance(body) -> dict | None:
    """{"age": stop id, "skin_tone": stop id}; which stops exist is checked against the model at generation."""
    if body is None:
        return None
    if not isinstance(body, dict) or set(body) - {"age", "skin_tone"}:
        _fail("'appearance' must be {age, skin_tone}.", "appearance")
    out = {}
    for k in ("age", "skin_tone"):
        val = body.get(k)
        if val in (None, ""):
            continue
        if not isinstance(val, str) or not re.fullmatch(r"[a-z_]{1,24}", val):
            _fail(f"'appearance.{k}' is not a valid setting.", "appearance")
        out[k] = val
    return out or None


def scene(body) -> dict | None:
    """Characters placed in the picture: {"characters": [{"id", "position", "action", "expression"}], "interaction"}."""
    from engine.characters import MAX_IN_SCENE, POSITIONS  # noqa: PLC0415
    if body is None:
        return None
    if not isinstance(body, dict) or set(body) - {"characters", "interaction"}:
        _fail("'scene' must be {characters, interaction}.", "scene")
    chars = body.get("characters") or []
    if not isinstance(chars, list) or len(chars) > MAX_IN_SCENE:
        _fail(f"A scene can hold at most {MAX_IN_SCENE} characters.", "scene")
    out, seen = [], set()
    for c in chars:
        if not isinstance(c, dict) or set(c) - {"id", "position", "action", "expression"}:
            _fail("Each scene character is {id, position, action, expression}.", "scene")
        cid = ident(c.get("id"), "scene.characters.id")
        if cid in seen:
            _fail("The same character is placed twice.", "scene")
        seen.add(cid)
        pos = c.get("position") or ""
        if pos not in POSITIONS:
            _fail(f"'position' must be one of {sorted(p for p in POSITIONS if p)}.", "scene")
        out.append({"id": cid, "position": pos,
                    "action": text(c.get("action") or "", "action", required=False, max_len=200) or "",
                    "expression": text(c.get("expression") or "", "expression", required=False, max_len=100) or ""})
    inter = text(body.get("interaction") or "", "interaction", required=False, max_len=300) or ""
    return {"characters": out, "interaction": inter} if out else None


def generate_request(body) -> dict:
    if not isinstance(body, dict):
        _fail("Request body must be a JSON object.")
    unknown = set(body) - {"kind", "description", "preset", "overrides", "assist", "llm_model", "mode",
                           "source_history_id", "init_image_b64", "mask_b64", "denoise", "hires", "dynamic", "refine",
                           "inpaint_full_res", "mask_blur", "scene", "inpaint_mode",
                           "appearance"}
    if unknown:
        _fail(f"Unknown fields: {sorted(unknown)}")
    assist = body.get("assist", "auto")
    if assist not in ("auto", "on", "off"):
        _fail("'assist' must be auto, on or off.", "assist")
    mode = body.get("mode", "txt2img")
    if mode not in ("txt2img", "img2img", "inpaint"):
        _fail("'mode' must be txt2img, img2img or inpaint.", "mode")
    out = {"description": text(body.get("description"), "description"),
           "preset": ident(body["preset"], "preset") if body.get("preset") is not None else None,
           "overrides": overrides(body.get("overrides")), "assist": assist,
           "llm_model": ident(body["llm_model"], "llm_model") if body.get("llm_model") else None, "mode": mode,
           "dynamic": _bool(body.get("dynamic", False), "dynamic"), "refine": refine(body.get("refine")),
           "scene": scene(body.get("scene")), "appearance": appearance(body.get("appearance"))}
    if mode == "txt2img":
        for k in ("source_history_id", "init_image_b64", "mask_b64", "denoise", "inpaint_full_res", "mask_blur",
                  "inpaint_mode"):
            if body.get(k) is not None:
                _fail(f"'{k}' is only for img2img/inpaint.", k)
        out["hires"] = _hires(body.get("hires"))
        return out
    if body.get("hires") is not None:
        _fail("'hires' is only for txt2img.", "hires")
    if bool(body.get("source_history_id")) == bool(body.get("init_image_b64")):
        _fail("Give exactly one source: source_history_id or init_image_b64.", "source")
    if body.get("source_history_id"):
        out["source_history_id"] = history_id(body["source_history_id"], "source_history_id")
    else:
        out["init_image_b64"] = _b64(body["init_image_b64"], "init_image_b64")
    if mode == "inpaint":
        out["mask_b64"] = _b64(body.get("mask_b64"), "mask_b64")
        fr = body.get("inpaint_full_res", True)
        out["inpaint_full_res"] = "auto" if fr == "auto" else _bool(fr, "inpaint_full_res")
        mb = body.get("mask_blur", 4)
        if isinstance(mb, bool) or not isinstance(mb, int) or not 0 <= mb <= 64:
            _fail("'mask_blur' must be a whole number from 0 to 64.", "mask_blur")
        out["mask_blur"] = mb
        if body.get("inpaint_mode") is not None:
            from engine.jobs.inpaint_modes import mode as _imode  # noqa: PLC0415
            _imode(body["inpaint_mode"])           # raises a clear error for an unknown mode
            out["inpaint_mode"] = body["inpaint_mode"]
    else:
        for k in ("mask_b64", "inpaint_full_res", "mask_blur", "inpaint_mode"):
            if body.get(k) is not None:
                _fail(f"'{k}' is only for inpaint.", k)
    d = body.get("denoise", 0.5)
    if isinstance(d, bool) or not isinstance(d, (int, float)) or not 0.0 <= d <= 1.0:
        _fail("'denoise' must be between 0 and 1.", "denoise")
    out["denoise"] = float(d)
    return out


def refine(v) -> dict | None:
    """Face & Hands: {"faces": bool, "hands": bool}. None or both false = off."""
    if v is None:
        return None
    if not isinstance(v, dict) or set(v) - {"faces", "hands"}:
        _fail("'refine' must be {faces, hands}.", "refine")
    out = {k: _bool(v.get(k, False), f"refine.{k}") for k in ("faces", "hands")}
    return out if any(out.values()) else None


def history_query(q: dict) -> dict:
    """GET /history?limit=&offset=&q=&status= (status: done | all)."""
    def _i(name, default, lo, hi):
        try:
            x = int(q.get(name, default))
        except ValueError:
            _fail(f"'{name}' must be a number.", name)
        return max(lo, min(x, hi))
    text_q = q.get("q") or None
    if text_q is not None and len(text_q) > 200:
        _fail("'q' is too long.", "q")
    status = q.get("status", "all")
    if status not in ("all", "done"):
        _fail("'status' must be all or done.", "status")
    return {"limit": _i("limit", 20, 1, 500), "offset": _i("offset", 0, 0, 10**7), "q": text_q, "status": status}


def upscale_request(body) -> dict:
    if not isinstance(body, dict) or set(body) - {"kind", "source_history_id", "upscaler", "scale"}:
        _fail("Upscale takes {source_history_id, upscaler, scale}.")
    s = body.get("scale", 2.0)
    if isinstance(s, bool) or not isinstance(s, (int, float)) or not 1.0 <= s <= 4.0:
        _fail("'scale' must be between 1 and 4.", "scale")
    return {"source_history_id": history_id(body.get("source_history_id"), "source_history_id"),
            "upscaler": text(body.get("upscaler"), "upscaler", max_len=120), "scale": float(s)}


# ---- app settings -------------------------------------------------------------------------------
def _url(v, field):
    from urllib.parse import urlparse  # noqa: PLC0415
    if v is None:
        return None
    u = urlparse(text(v, field, max_len=200))
    if u.scheme not in ("http", "https") or not u.hostname or u.path not in ("", "/") or u.query:
        _fail(f"'{field}' must look like http://127.0.0.1:1234", field)
    return v.rstrip("/")


def _abs_path(v, field):
    import ntpath  # noqa: PLC0415
    import posixpath  # noqa: PLC0415
    if v is None:
        return None
    s = text(v, field, max_len=400)
    if not (ntpath.isabs(s) or posixpath.isabs(s)) or ".." in s.replace("\\", "/").split("/") or "\0" in s:
        _fail(f"'{field}' must be a full folder path.", field)
    return s


def _int(lo, hi):
    def f(v, field):
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            _fail(f"'{field}' must be a whole number between {lo} and {hi}.", field)
        return v
    return f


def _bool(v, field):
    if not isinstance(v, bool):
        _fail(f"'{field}' must be true or false.", field)
    return v


def _neg_text(v, field):
    if not isinstance(v, str) or len(v) > NEGATIVE_MAX or "\0" in v:
        _fail(f"'{field}' must be text of at most {NEGATIVE_MAX} characters.", field)
    return v.strip()


def _nullable_bool(v, field):
    return None if v is None else _bool(v, field)


def _enum(*opts, nullable=False):
    def f(v, field):
        if v is None and nullable:
            return None
        if v not in opts:
            _fail(f"'{field}' must be one of {list(opts)}.", field)
        return v
    return f


def _opt_ident(v, field):
    return None if v is None else ident(v, field)


APP_SETTINGS_RULES = {
    "forge": {"path": _abs_path, "preferred_port": _int(1024, 65535), "startup_timeout_s": _int(60, 3600),
              "idle_stop_minutes": _int(0, 1440), "idle_unload_minutes": _int(0, 1440),
              "stop_owned_on_exit": _nullable_bool, "stop_owned_after_job": _bool},
    "lmstudio": {"url": _url, "model": _opt_ident, "context_length": _int(2048, 32768)},
    "arbiter": {"strategy": _enum("sequential", "coexist")},
    "outputs": {"dir": _abs_path},
    "generation": {"content": _enum("safe", "mature")},
    "prompt": {"default_negative": lambda v, f: _neg_text(v, f)},
    "downloads": {"concurrency": _int(1, 3), "temp_dir": _abs_path, "show_mature_previews": _bool, "show_nsfw": _bool},
    "ui": {"mode": _enum("simple", "advanced", nullable=True), "onboarding_completed": _bool,
           "recommendations_enabled": _bool, "theme": _enum("dark", "light"), "reduce_motion": _bool,
           "reduce_transparency": _bool, "exit_choice_made": _bool,
           "language": _enum("en", "es", "fr", "sv", "zh-CN", "ja", "ko", nullable=True)},
}


def app_settings_patch(body) -> dict:
    """Only known sections and keys, each with its own rule. Nothing else reaches app_settings.json."""
    if not isinstance(body, dict) or not body:
        _fail("Send an object with the settings to change, e.g. {\"ui\": {\"mode\": \"simple\"}}.")
    out: dict = {}
    for sec, vals in body.items():
        rules = APP_SETTINGS_RULES.get(sec)
        if rules is None:
            _fail(f"Unknown settings section '{sec}'.", sec)
        if not isinstance(vals, dict) or not vals:
            _fail(f"'{sec}' must be an object.", sec)
        unknown = set(vals) - set(rules)
        if unknown:
            _fail(f"Unknown keys in '{sec}': {sorted(unknown)}", sec)
        out[sec] = {k: rules[k](v, f"{sec}.{k}") for k, v in vals.items()}
    return out

