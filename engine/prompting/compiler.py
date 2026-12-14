"""Deterministic prompt compiler: (architecture dialect, intent or raw text, LoRAs, settings) -> prompts.

Same inputs always give the same prompt. The LLM's role ends at `intent`.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from engine.prompting.intent import Intent


@dataclass
class CompiledPrompt:
    positive: str
    negative: str
    lora_tags: list[str] = field(default_factory=list)
    triggers_added: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    negative_added: list[str] = field(default_factory=list)   # appended to the user's negative (from the description)
    dynamic: str | None = None          # action | neutral | scenery | calm, when the option was on
    dynamic_tags: list[str] = field(default_factory=list)
    character_text: str = ""            # the per-character sentences, when characters were placed in the scene

    def to_dict(self) -> dict:
        return asdict(self)


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t.strip().strip(",").replace("_", " ")).lower()


def _dedupe(items: list[str], drop: set[str] | None = None) -> list[str]:
    out, seen = [], set(drop or ())
    for it in items:
        if not it or not it.strip():
            continue
        k = _norm(it)
        if k and k not in seen:
            seen.add(k)
            out.append(it.strip().strip(","))
    return out


def _escape_parens(t: str) -> str:
    # In A1111/Forge prompt syntax () are emphasis; literal parentheses must be escaped.
    return re.sub(r"(?<!\\)([()])", r"\\\1", t)


_PREPOSITIONS = ("on ", "in ", "over ", "under ", "at ", "by ", "near ", "inside ", "beneath ", "above ", "across ",
                 "through ", "beside ", "behind ", "among ", "atop ", "along ", "against ", "within ")


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", s.lower()) if len(w) > 3}


def _sentence(intent: Intent) -> str:
    """One readable natural-language line: subject, action, setting, then light and mood.
    Words of the action already said by the subject are not repeated ("in a fighting stance, fighting")."""
    subject = (intent.subject or "").strip().rstrip(".")
    action = (intent.action or "").strip().rstrip(".")
    if action and _words(action) and _words(action) <= _words(subject):
        action = ""
    # "a swordswoman with long black hair, standing" reads better than "...long black hair standing"
    s = (subject + (", " if " with " in subject.lower() else " ") + action) if subject and action else (subject or action)
    setting = (intent.setting or "").strip().rstrip(".")
    if setting and not (_words(setting) and _words(setting) <= _words(s)):
        if not s:
            s = setting
        elif setting.lower().startswith(_PREPOSITIONS):
            s += " " + setting
        else:
            s += ", " + setting
    extra = ", ".join(p.strip().rstrip(".") for p in (intent.lighting, intent.mood) if p and p.strip())
    if extra:
        s += (". " if s else "") + extra[0].upper() + extra[1:]
    return (s[0].upper() + s[1:] + ".") if s else ""


_COMPOSITION_TERMS = {"full body", "cowboy shot", "upper body", "portrait", "close-up", "close up", "wide shot",
                      "scenery", "medium shot", "long shot", "extreme close-up", "from above", "from below", "bust shot"}
_LIGHTING_WORDS = ("light", "lighting", "shadow", "backlit", "glow", "dark", "bright", "sunset", "sunrise", "golden hour")


def _locked_tag(tag: str, locks: set[str]) -> bool:
    """Deterministic vocabulary check: does an LLM tag touch a field the preset locked?"""
    n = _norm(tag)
    if "composition" in locks and n in _COMPOSITION_TERMS:
        return True
    if "lighting" in locks and any(w in n for w in _LIGHTING_WORDS):
        return True
    return False


_FRAMING_RE = re.compile(r"\b(close[- ]?up|medium (close[- ]?up|shot)|long shot|full shot|wide angle shot|establishing shot|headshot)\b")


def _clean_text(s: str) -> str:
    """LLM free text: drop parenthetical asides ('(implied by ...)') and stray whitespace."""
    return re.sub(r"\s+", " ", re.sub(r"\s*\([^)]*\)", "", s or "")).strip(" ,;")


_NEG_TAG_RE = re.compile(r"^(no|without|not)\s+(.+)$")
_KEEP_NO_TAGS = {"no humans", "no pupils", "no mouth", "no nose", "no eyes", "no shoes", "no headwear"}
_GENDER_TAGS = {"1girl", "2girls", "1boy", "2boys", "multiple girls", "multiple boys"}
_GENDER_RE = re.compile(r"\b(\w*(?:woman|women|girl|lady|ladies|female|man|men|boy|male|guy|king|queen|prince|princess|"
                        r"monk|nun|father|mother|brother|sister|son|daughter|husband|wife)s?|she|her|hers|he|his|him)\b")


def _states_gender(description: str) -> bool:
    words = [w for w in _GENDER_RE.findall(description.lower()) if w not in ("human", "humans")]
    return bool(words)


def compile_prompt(*, architecture: dict, settings: dict, loras: list[dict], description: str,
                   intent: Intent | None, dynamic: bool = False,
                   characters: tuple[list[str], str, list[str]] | None = None) -> CompiledPrompt:
    """loras: [{"id", "weight", "profile": dict|None}] in user order.
    dynamic: the user's "Dynamic composition" option (engine.prompting.dynamic); deterministic, never the LLM's call.
    characters: (count tags, sentences, notes) from engine.characters.scene_text, when characters were placed.
    The description then describes the scene; who is in it, and how many, comes from the characters."""
    notes: list[str] = []
    char_tags, char_text = (characters[0], characters[1]) if characters else ([], "")
    if characters:
        notes += characters[2]
    quality = list(architecture.get("quality_prefix") or []) if settings.get("quality_prefix", True) else []
    triggers: list[str] = []
    for lo in loras:
        for t in (lo.get("profile") or {}).get("triggers") or []:
            triggers += [x for x in (p.strip() for p in t.split(",")) if x]
    exclude = set(_norm(x) for x in (intent.exclude if intent else []))
    locks = set(settings.get("intent_locks") or [])
    locked_text: list[str] = []
    if intent and locks:
        # The user's preset outranks the LLM: locked intent fields are ignored, and so are tags that just repeat them.
        locked_text = [getattr(intent, k) for k in locks if k in ("setting", "mood") and getattr(intent, k)]
        intent = Intent(**{**intent.to_dict(), **{k: "" for k in locks if k in ("composition", "setting", "lighting", "mood")}})
        notes.append(f"intent fields locked by preset: {sorted(locks)}")
    if intent:
        intent = Intent(**{**intent.to_dict(), **{k: _clean_text(getattr(intent, k))
                                                  for k in ("subject", "action", "setting", "lighting", "mood")}})
        body_tags = [tg.strip() for tg in intent.tags]  # tags keep parentheses: "name (series)" is a real tag form
        # "no hat" in a positive prompt still says "hat": negations go to the negative prompt instead.
        neg_tags = [tg for tg in body_tags if _NEG_TAG_RE.match(tg.lower()) and _norm(tg) not in _KEEP_NO_TAGS]
        if neg_tags:
            moved = [_NEG_TAG_RE.match(tg.lower()).group(2) for tg in neg_tags]
            intent = Intent(**{**intent.to_dict(), "exclude": list(intent.exclude) + moved})
            body_tags = [tg for tg in body_tags if tg not in neg_tags]
            notes.append(f"moved negated tags to the negative prompt: {moved}")
        if characters:
            # Who is in the picture comes from the placed characters; the LLM's own count tags would contradict them.
            dropped_g = [tg for tg in body_tags if _norm(tg) in _GENDER_TAGS | {"solo", "no humans"}]
            body_tags = [tg for tg in body_tags if tg not in dropped_g]
            if dropped_g:
                notes.append(f"count tags come from the characters; dropped {dropped_g}")
        # The model may not invent a gender the user never gave.
        elif not _states_gender(description):
            invented = [tg for tg in body_tags if _norm(tg) in _GENDER_TAGS]
            if invented:
                body_tags = [tg for tg in body_tags if tg not in invented]
                nobody = {"people", "person", "human", "humans", "1girl", "1boy", "character", "characters"}
                if "no humans" in [_norm(x) for x in body_tags]:
                    pass
                elif nobody & {_norm(x) for x in intent.exclude} or (intent.composition or "") == "scenery":
                    body_tags.insert(0, "no humans")
                else:
                    body_tags.insert(0, "solo")
                notes.append(f"description states no gender; removed {invented}")
        framing = [tg for tg in body_tags if _FRAMING_RE.search(tg.lower()) and _norm(tg) != _norm(intent.composition or "")]
        if framing:
            notes.append(f"dropped framing tags (composition is set separately): {framing}")
            body_tags = [tg for tg in body_tags if tg not in framing]
        if locks:
            kept = [tg for tg in body_tags if not _locked_tag(tg, locks)
                    and not any(_norm(tg) in _norm(x) for x in locked_text)]
            if len(kept) != len(body_tags):
                notes.append(f"dropped LLM tags that touch locked fields: {[tg for tg in body_tags if tg not in kept]}")
            body_tags = kept
        if intent.composition:
            body_tags.insert(0, intent.composition)
        sentence = _sentence(intent)
    else:
        body_tags = []
        sentence = description.strip()
        notes.append("no intent: the description is used verbatim as natural language")
    dyn = None
    if dynamic:
        from engine.prompting import dynamic as dynamic_mod  # noqa: PLC0415
        dyn = dynamic_mod.apply(description, action=(intent.action if intent else ""),
                                exclude=list(intent.exclude) if intent else [], locks=sorted(locks))
        body_tags = body_tags + dyn.tags
        notes += dyn.notes
        if dyn.sentence:
            s = sentence.rstrip()
            if s and s[-1] not in ".!?":
                s += "."
            sentence = (s + " " + dyn.sentence).strip()
    if char_text:
        s = sentence.rstrip()
        if s and s[-1] not in ".!?":
            s += "."
        sentence = (s + " " + char_text).strip()
    if char_tags:
        # after the composition tag (when there is one), like a hand-written prompt: "full body, 1girl, 1boy, ..."
        at = 1 if intent and intent.composition and body_tags[:1] == [intent.composition] else 0
        body_tags = body_tags[:at] + char_tags + body_tags[at:]
    tags = _dedupe(quality + triggers + list(settings.get("positive_extra") or []) + body_tags, drop=exclude)
    dropped = [t for t in body_tags if _norm(t) in exclude]
    if dropped:
        notes.append(f"removed tags also listed in exclude: {dropped}")
    lora_tags = [f"<lora:{lo.get('forge_name') or lo['id']}:{float(lo['weight']):g}>" for lo in loras]
    pieces = [", ".join(_escape_parens(t) for t in tags)]
    if sentence:
        pieces.append(sentence)
    positive = "\n".join(p for p in pieces if p)
    if lora_tags:
        positive += "\n" + " ".join(lora_tags)
    user_neg = settings.get("negative_prompt")
    neg_added: list[str] = []
    if user_neg is not None:
        # The user's own negative prompt is used exactly as written. Things the description itself rules out
        # ("no hat") are appended after it, and recorded, but nothing of the user's text is changed or removed.
        base = user_neg.strip().rstrip(",").strip()
        have = {_norm(x) for x in re.split(r"[,\n]", re.sub(r"[()\[\]]|:[\d.]+", "", base))}
        extra = _dedupe(list(settings.get("negative_extra") or []) + (list(intent.exclude) if intent else []))
        neg_added = [x for x in extra if _norm(x) not in have]
        negative = ", ".join([p for p in [base, ", ".join(_escape_parens(t) for t in neg_added)] if p])
    else:
        neg = _dedupe(list(architecture.get("negative_base") or []) + list(settings.get("negative_extra") or [])
                      + (list(intent.exclude) if intent else []))
        negative = ", ".join(_escape_parens(t) for t in neg)
    return CompiledPrompt(positive=positive, negative=negative, lora_tags=lora_tags, negative_added=neg_added,
                          triggers_added=_dedupe(triggers), notes=notes, dynamic=dyn.mode if dyn else None,
                          dynamic_tags=list(dyn.tags) if dyn else [], character_text=char_text)
