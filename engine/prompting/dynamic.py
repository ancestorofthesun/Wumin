"""Dynamic composition: an optional, deterministic nudge towards livelier images.

The user ticks "Dynamic". This module reads what they described (and, if the prompt assistant ran, the action it
extracted) and decides how much movement fits *that* description:

  action  - the description already moves (jumping, fighting, running...): reinforce it strongly
  neutral - a subject with no stated motion or stillness: a more expressive pose and camera, no invented action
  scenery - places without a focus character: a more dramatic camera only
  calm    - the user asked for stillness (peaceful portrait, sleeping, meditating...): change nothing

Same input, same output. The LLM never decides this, and the user's own words always win: anything the user
excluded is never added, and a preset that locks composition keeps its framing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# word stems: "jump" matches jump/jumps/jumping/jumped
_ACTION = ("jump", "leap", "run ", "runs", "running", "sprint", "dash", "fight", "battl", "strik", "kick", "punch",
           "slash", "swing", "attack", "charging", "chas", "fly", "flies", "flying", "falling", "dive", "diving",
           "spin", "twirl", "danc", "throw", "duel", "clash", "sparring", "lunge", "lunging", "parry", "dodg", "flip",
           "vault", "racing", "gallop", "surf", "skat", "climb", "explod", "rush", "soar", "swoop", "unsheath",
           "midair", "mid-air", "in motion", "action", "combat", "escap", "tackl", "stab", "shoot", "sword fight")
_CALM = ("peaceful", "calm", "serene", "tranquil", "quiet", "sleep", "asleep", "resting", "rest ", "meditat",
         "relax", "still life", "sitting quietly", "gentle ", "soft smile", "reading", "praying", "lying", "idle",
         "standing still", "motionless", "pensive", "contemplat", "stillness", "napping", "lounging")
_PORTRAIT = ("portrait", "headshot", "close-up", "close up", "bust")
_SCENERY = ("no humans", "scenery", "landscape", "cityscape", "building", "interior", "room", "street", "forest",
            "mountain", "village", "temple", "castle", "skyline", "still life")
_PERSON = re.compile(r"\b(\d?(girl|boy)s?|woman|women|man|men|person|people|character|warrior|knight|monk|ninja|"
                     r"samurai|swordsman|swordswoman|martial artist|fighter|hero|heroine|soldier|wizard|witch|dancer|"
                     r"child|kid|he|she|they|cat|dog|dragon|horse|bird|wolf|fox|creature|figure|someone|cultivator)\b")
_AERIAL = ("jump", "leap", "fly", "flies", "flying", "fall", "dive", "diving", "midair", "mid-air", "soar", "flip",
           "vault", "rooftop")

TAGS = {
    "action": ["dynamic pose", "dynamic angle", "motion blur", "motion lines"],
    "neutral": ["dynamic pose", "dynamic angle"],
    "scenery": ["dynamic angle"],
    "calm": [],
}
SENTENCE = {"action": "Strong sense of movement and momentum.", "neutral": "", "scenery": "", "calm": ""}
_ANGLE_TAGS = {"dynamic angle"}


@dataclass
class DynamicResult:
    mode: str                       # action | neutral | scenery | calm
    tags: list[str] = field(default_factory=list)
    sentence: str = ""
    notes: list[str] = field(default_factory=list)


def _has(text: str, stems) -> list[str]:
    hits = []
    for s in stems:
        if " " in s or "-" in s:
            if s in text:
                hits.append(s)
        elif re.search(r"\b" + re.escape(s), text):
            hits.append(s)
    return hits


def classify(description: str, action: str = "") -> str:
    """The user's own words decide. The assistant's extracted action is only consulted when the description itself
    says nothing about motion or stillness, so the LLM can never turn a jump into a rest (or the other way round)."""
    mode = _classify(description)
    if mode == "neutral" and action:
        alt = _classify(f"{description} {action}")
        return alt if alt in ("action", "calm") else mode
    return mode


def _classify(text: str) -> str:
    t = f" {text} ".lower()
    act = _has(t, _ACTION)
    calm = _has(t, _CALM)
    if act and not calm:
        return "action"
    if act and calm:
        # "calm before the battle", "resting after the fight": the stated stillness of the subject wins
        return "calm"
    if calm:
        return "calm"
    if _has(t, _SCENERY) and not _PERSON.search(t):
        return "scenery"
    if _has(t, _PORTRAIT):
        return "calm"   # a portrait without stated motion stays a portrait
    return "neutral"


def apply(description: str, *, action: str = "", exclude: list[str] | None = None,
          locks: list[str] | None = None) -> DynamicResult:
    mode = classify(description, action)
    tags = list(TAGS[mode])
    t = f" {description} {action if mode == 'action' and not _has(f' {description} '.lower(), _ACTION) else ''} ".lower()
    if mode == "action" and _has(t, _AERIAL):
        tags.append("midair")
    notes = [f"dynamic: {mode}"]
    if locks and "composition" in locks:
        dropped = [x for x in tags if x in _ANGLE_TAGS]
        if dropped:
            tags = [x for x in tags if x not in _ANGLE_TAGS]
            notes.append("dynamic: camera angle left to the preset (composition is locked)")
    ex = {e.strip().lower() for e in (exclude or [])}
    if ex:
        kept = [x for x in tags if x not in ex and not any(e and e in x for e in ex)]
        if len(kept) != len(tags):
            notes.append(f"dynamic: skipped what you excluded: {[x for x in tags if x not in kept]}")
        tags = kept
    if mode == "calm":
        notes.append("dynamic: the description asks for stillness, so nothing was added")
    return DynamicResult(mode=mode, tags=tags, sentence=SENTENCE[mode], notes=notes)


DESCRIPTIONS = {
    "action": "Movement reinforced: dynamic pose, camera angle and motion.",
    "neutral": "A livelier pose and camera angle, without inventing an action.",
    "scenery": "A more dramatic camera angle for the scene.",
    "calm": "Your description is calm, so Dynamic kept it calm.",
}
