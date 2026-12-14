"""Natural language -> structured image intent (LLM), plus *separate* advisory recommendations.

The LLM never decides the generation configuration. Its output has two parts:
  intent           - what the image should contain; used by the compiler for prompt text only
  recommendations  - optional advice about LoRAs/weights/conflicts; stored and shown to the
                     user, never applied automatically
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

COMPOSITIONS = ["full body", "cowboy shot", "upper body", "portrait", "close-up", "wide shot", "scenery"]
ASPECTS = ["1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9"]
REC_TYPES = ["suggest_lora", "possible_conflict", "weight_change", "note"]


def intent_schema(lora_ids: list[str]) -> dict:
    lora_ref = {"type": "string", "enum": lora_ids} if lora_ids else {"type": "string"}
    return {
        "type": "object", "additionalProperties": False,
        "required": ["subject", "action", "setting", "composition", "lighting", "mood", "tags", "exclude",
                     "aspect_suggestion", "recommendations"],
        "properties": {
            "subject": {"type": "string"},
            "action": {"type": "string"},
            "setting": {"type": "string"},
            "composition": {"type": "string", "enum": COMPOSITIONS},
            "lighting": {"type": "string"},
            "mood": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 24},
            "exclude": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
            "aspect_suggestion": {"type": "string", "enum": ASPECTS},
            "recommendations": {
                "type": "array", "maxItems": 4,
                "items": {"type": "object", "additionalProperties": False,
                          "required": ["type", "lora_id", "suggested_weight", "reason"],
                          "properties": {"type": {"type": "string", "enum": REC_TYPES},
                                         "lora_id": {"anyOf": [lora_ref, {"type": "null"}]},
                                         "suggested_weight": {"anyOf": [{"type": "number"}, {"type": "null"}]},
                                         "reason": {"type": "string"}}},
            },
        },
    }


@dataclass
class Intent:
    subject: str = ""
    action: str = ""
    setting: str = ""
    composition: str = ""
    lighting: str = ""
    mood: str = ""
    tags: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    aspect_suggestion: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Intent":
        return cls(**{k: d.get(k) for k in cls.__dataclass_fields__ if d.get(k) is not None})


LOCK_TEXT = {"composition": "framing/shot type", "setting": "background/location", "lighting": "lighting/time of day",
             "mood": "mood"}


def system_prompt(architecture: dict, selected: list[dict], catalog: list[dict], locks: list[str] | None = None,
                  extra: list[str] | None = None) -> str:
    sel = "\n".join(f"- {s['id']} ({s.get('category')}), weight {s['weight']}" for s in selected) or "- none"
    cat = "\n".join(f"- {c['id']}: {c.get('category')}, medium {c.get('medium', 'unknown')}; {c.get('display_name', '')[:50]}"
                    f" - {c.get('purpose', 'unknown')[:90]}" for c in catalog) or "- none"
    return (
        "You turn a user's image idea into a structured intent for the "
        f"{architecture.get('display_name', architecture['id'])} image model.\n"
        f"Prompt style of this model: {architecture.get('dialect_notes', '')}\n"
        "Rules:\n"
        "- Describe only what the user asked for. Do not invent characters, franchises, rooms, props or backstory.\n"
        "- 'subject': who or what is shown, with the user's visible details (age, hair, clothing, colours). "
        "No framing words and no lighting here.\n"
        "- 'action': only an action the user stated; otherwise empty. Never explain or speculate, no parentheses.\n"
        "- 'setting': only a place the user stated or clearly implied (rain at night -> 'rainy night'); "
        "otherwise empty. Do not invent a background.\n"
        "- 'composition' (pick one): extreme close-up/close-up/headshot -> close-up; portrait/bust/head and shoulders -> "
        "portrait; medium close-up/chest up/waist up -> upper body; medium shot/knees or thighs up -> cowboy shot; "
        "full body/head to toe -> full body; a place or building without a focus character -> scenery; a small figure "
        "in a large environment -> wide shot. If the user gives no framing, pick what suits the subject.\n"
        "- 'lighting' and 'mood': only what the user said or what directly follows from it; keep them short.\n"
        "- 'tags': short danbooru-style tags (lowercase, no weights, no <lora:...> syntax, no quality tags) for the "
        "visible details the user gave: subject count (1girl/1boy/no humans), clothing, colours, objects, weather. "
        "Use 1girl/1boy only when the user states or clearly implies the gender; otherwise use 'solo'. Never write "
        "negated tags like 'no hat' (put 'hat' in 'exclude'); the only exception is 'no humans' for scenes without people. "
        "Do not put framing in tags (that is 'composition'). Do not add generic filler such as 'scenery', "
        "'detailed background' or 'landscape' unless the user describes a place.\n"
        "- 'exclude': things the user said must not appear ('no hat' -> 'hat', 'not realistic' -> 'realistic'). "
        "If the user both forbids something and asks for something, keep what they ask to show and exclude the rest.\n"
        "- The user has already chosen the LoRAs below. You do NOT choose LoRAs. You may add at most 2 "
        "'recommendations' (advice only): suggest an installed LoRA, flag a possible conflict between a selected LoRA "
        "and the request, or suggest a weight change, each with a one-sentence reason. Only suggest a LoRA whose "
        "stated purpose clearly matches something the user explicitly asked for. Never suggest a LoRA because a word "
        "merely resembles its name. Never suggest a pixel-art, photographic or painterly LoRA unless the user asked "
        "for that medium; never suggest an anime or pixel style when the user asks for photorealism. Character "
        "LoRAs only when the user names that character. If unsure, return an empty list: fewer, correct "
        "suggestions are better than many weak ones.\n"
        + (f"- The user's preset already fixes: {', '.join(LOCK_TEXT.get(k, k) for k in locks)}. "
           "Do not add tags about those aspects.\n" if locks else "")
        + "".join(f"- {x}\n" for x in (extra or []))
        + f"Selected LoRAs:\n{sel}\nInstalled LoRAs you may refer to:\n{cat}\n"
        "Output JSON only."
    )


def extract(client, model: dict, description: str, architecture: dict, selected: list[dict],
            catalog: list[dict], locks: list[str] | None = None, extra: list[str] | None = None) -> tuple[Intent, list[dict], dict]:
    """Run the LLM. Returns (intent, recommendations, meta). Recommendations are sanitised but never applied."""
    ids = [c["id"] for c in catalog]
    data, meta = client.chat_json(model, system_prompt(architecture, selected, catalog, locks, extra), description,
                                  intent_schema(ids), schema_name="image_intent")
    recs = []
    for r in data.pop("recommendations", []) or []:
        if r.get("lora_id") and r["lora_id"] not in ids:
            continue  # defensive: schema should prevent this
        recs.append({**r, "applied": False})
    return Intent.from_dict(data), recs, meta
