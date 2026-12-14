import type {
  ArchitectureInfo, Catalog, GenerateRequest, HistoryRecord, ResolvePreview,
} from "@contracts/engine-api";

/**
 * The workspace's draft: everything the user has set up for the next generation. It lives above every view (Create,
 * Gallery, dialogs) so switching views, opening settings or an engine restart never resets it. The engine stays
 * the authority on what is valid; the draft only turns the user's choices into a request.
 */
export type Assist = "auto" | "on" | "off";

export interface DraftLora { id: string; weight: number; enabled: boolean }

/** A saved character placed in this picture. Its description lives in the character; these are per-picture. */
export interface SceneCharacter { id: string; position: "" | "left" | "right" | "center" | "foreground" | "background";
  action: string; expression: string }
export const MAX_SCENE_CHARACTERS = 4;

export interface Draft {
  prompt: string;
  /** "Things to avoid": the negative prompt, sent exactly as written. Starts from the default in Settings. */
  negative: string;
  /** False until the negative has been filled from the default (or the user typed one). */
  negativeInit: boolean;
  checkpoint: string | null;
  preset: string;
  assist: Assist;
  dynamic: boolean;
  aspect: string;               // "1:1" | ... | "custom"
  width: number;
  height: number;
  steps: number;
  cfg: number;
  shift: number | null;         // only for architectures that have it (Anima)
  sampler: string;
  scheduler: string;
  seed: number;                 // -1 = random
  batch: number;                // how many images, one job each
  qualityTags: boolean;
  hires: { enabled: boolean; scale: number; upscaler: string; denoise: number; steps: number };
  refine: { faces: boolean; hands: boolean };
  loras: DraftLora[];
  reference: { historyId: string; strength: number } | null;
  /** Saved characters in this picture (empty: the description says who is in it). */
  scene: { characters: SceneCharacter[]; interaction: string };
  /** Appearance controls (stop ids of engine/profiles/builtin/adjustments.json); empty = off. */
  appearance: { age: string; skin_tone: string };
}

export const MAX_LORAS = 8;
export const MAX_BATCH = 8;

export const EMPTY_DRAFT: Draft = {
  prompt: "", negative: "", negativeInit: false, checkpoint: null, preset: "anima-default", assist: "auto", dynamic: false,
  aspect: "1:1", width: 1024, height: 1024, steps: 30, cfg: 4.5, shift: 3, sampler: "ER SDE", scheduler: "Beta",
  seed: -1, batch: 1, qualityTags: true,
  hires: { enabled: false, scale: 1.5, upscaler: "Latent", denoise: 0.35, steps: 0 },
  refine: { faces: false, hands: false },
  loras: [],
  reference: null,
  scene: { characters: [], interaction: "" },
  appearance: { age: "", skin_tone: "" },
};

export type DraftAction =
  | { type: "set"; patch: Partial<Draft> }
  | { type: "hires"; patch: Partial<Draft["hires"]> }
  | { type: "refine"; patch: Partial<Draft["refine"]> }
  | { type: "loraAdd"; id: string; weight: number }
  | { type: "loraToggle"; id: string }
  | { type: "loraRemove"; id: string }
  | { type: "loraSet"; id: string; patch: Partial<DraftLora> }
  | { type: "applyResolved"; resolved: ResolvePreview; keepLoras?: boolean; styleLoraIds?: string[] }
  | { type: "sceneAdd"; id: string }
  | { type: "sceneSet"; id: string; patch: Partial<SceneCharacter> }
  | { type: "sceneRemove"; id: string }
  | { type: "sceneInteraction"; text: string }
  | { type: "replace"; draft: Draft };

export function draftReducer(d: Draft, a: DraftAction): Draft {
  switch (a.type) {
    case "set": return { ...d, ...a.patch };
    case "hires": return { ...d, hires: { ...d.hires, ...a.patch } };
    case "refine": return { ...d, refine: { ...d.refine, ...a.patch } };
    case "loraAdd":
      if (d.loras.some((l) => l.id === a.id)) return { ...d, loras: d.loras.map((l) => (l.id === a.id ? { ...l, enabled: true } : l)) };
      if (d.loras.length >= MAX_LORAS) return d;
      return { ...d, loras: [...d.loras, { id: a.id, weight: a.weight, enabled: true }] };
    case "loraToggle": return { ...d, loras: d.loras.map((l) => (l.id === a.id ? { ...l, enabled: !l.enabled } : l)) };
    case "loraRemove": return { ...d, loras: d.loras.filter((l) => l.id !== a.id) };
    case "loraSet": return { ...d, loras: d.loras.map((l) => (l.id === a.id ? { ...l, ...a.patch } : l)) };
    case "applyResolved": return applyResolved(d, a.resolved, a.keepLoras ?? true, a.styleLoraIds ?? []);
    case "sceneAdd": {
      const cs = d.scene.characters;
      if (cs.some((c) => c.id === a.id) || cs.length >= MAX_SCENE_CHARACTERS) return d;
      // first two go left and right, the way people describe a pair
      const position = cs.length === 0 ? "" : cs.length === 1 ? "right" : "";
      const first = cs.length === 1 && !cs[0].position ? [{ ...cs[0], position: "left" as const }] : cs;
      return { ...d, scene: { ...d.scene, characters: [...first, { id: a.id, position, action: "", expression: "" }] } };
    }
    case "sceneSet": return { ...d, scene: { ...d.scene, characters: d.scene.characters.map((c) => (c.id === a.id ? { ...c, ...a.patch } : c)) } };
    case "sceneRemove": return { ...d, scene: { ...d.scene, characters: d.scene.characters.filter((c) => c.id !== a.id) } };
    case "sceneInteraction": return { ...d, scene: { ...d.scene, interaction: a.text } };
    case "replace": return a.draft;
  }
}

/** Fill the controls from what a preset + model resolve to. The prompt is never touched. */
export function applyResolved(d: Draft, r: ResolvePreview, keepLoras = true, styleLoraIds: string[] = []): Draft {
  const s = r.settings;
  const w = num(s.width, d.width), h = num(s.height, d.height);
  const presetLoras = Array.isArray(s.loras) ? (s.loras as Array<{ id: string; weight?: number }>) : [];
  return {
    ...d,
    checkpoint: typeof s.checkpoint === "string" ? s.checkpoint : d.checkpoint,
    width: w, height: h, aspect: aspectOf(w, h),
    steps: num(s.steps, d.steps), cfg: num(s.cfg_scale, d.cfg),
    shift: typeof s.shift === "number" ? s.shift : null,
    sampler: typeof s.sampler === "string" ? s.sampler : d.sampler,
    scheduler: typeof s.scheduler === "string" ? s.scheduler : d.scheduler,
    qualityTags: s.quality_prefix !== false,
    // The user's negative prompt is theirs: a preset's own extra negatives are added by the engine and recorded.
    // A style preset swaps style LoRAs only: character and other LoRAs you added stay (final milestone).
    loras: (() => {
      const fromPreset = presetLoras.map((l) => ({ id: l.id, weight: typeof l.weight === "number" ? l.weight : 0.8, enabled: true }));
      if (!keepLoras) return fromPreset;
      const drop = new Set([...styleLoraIds, ...fromPreset.map((l) => l.id)]);
      const kept = d.loras.filter((l) => !drop.has(l.id));
      if (!fromPreset.length && !styleLoraIds.length) return d.loras;
      return [...fromPreset, ...kept];
    })(),
  };
}

const num = (v: unknown, fallback: number) => (typeof v === "number" && Number.isFinite(v) ? v : fallback);

const ASPECTS: Record<string, number> = { "1:1": 1, "2:3": 2 / 3, "3:2": 3 / 2, "3:4": 3 / 4, "4:3": 4 / 3, "9:16": 9 / 16, "16:9": 16 / 9 };

export function aspectOf(w: number, h: number): string {
  const r = w / h;
  for (const [k, v] of Object.entries(ASPECTS)) if (Math.abs(r - v) < 0.03) return k;
  return "custom";
}

export function snap(v: number, mult: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, Math.round(v / mult) * mult));
}

/** Negative prompt text → the engine's list form. Commas and new lines separate entries. */
export function splitNegative(text: string): string[] {
  return text.split(/[\n,]/).map((x) => x.trim()).filter(Boolean).slice(0, 64).map((x) => x.slice(0, 200));
}

/**
 * The draft as engine requests: one job per image in the batch. A fixed seed counts up (1234, 1235, …) so a batch
 * gives different images that can each be reproduced; a random seed stays random.
 */
export function toRequests(d: Draft, arch: ArchitectureInfo | undefined): GenerateRequest[] {
  const overrides: Record<string, unknown> = {
    sampler: d.sampler, scheduler: d.scheduler, steps: d.steps, cfg_scale: d.cfg, quality_prefix: d.qualityTags,
    negative_prompt: d.negative,
    loras: d.loras.filter((l) => l.enabled).map((l) => ({ id: l.id, weight: round2(l.weight) })),
  };
  // With a reference image the engine works at the reference's own shape (and a safe size for the model).
  if (!d.reference) {
    overrides.width = d.width;
    overrides.height = d.height;
  }
  if (d.checkpoint) overrides.checkpoint = d.checkpoint;
  if (arch?.has_shift && d.shift !== null) overrides.shift = d.shift;
  const refine = d.refine.faces || d.refine.hands ? { ...d.refine } : null;
  const n = Math.max(1, Math.min(MAX_BATCH, d.batch));
  return Array.from({ length: n }, (_, i) => {
    const req: GenerateRequest = {
      description: d.prompt.trim(), preset: d.preset, assist: d.assist, dynamic: d.dynamic, refine,
      overrides: { ...overrides, seed: d.seed < 0 ? -1 : (d.seed + i) % 2 ** 32 },
    };
    const scene = sceneRequest(d);
    if (scene) req.scene = scene;
    const ap = { ...(d.appearance.age ? { age: d.appearance.age } : {}), ...(d.appearance.skin_tone ? { skin_tone: d.appearance.skin_tone } : {}) };
    if (Object.keys(ap).length) req.appearance = ap;
    if (d.reference) {
      req.mode = "img2img";
      req.source_history_id = d.reference.historyId;
      req.denoise = round2(d.reference.strength);
    } else if (d.hires.enabled) {
      req.hires = { scale: d.hires.scale, upscaler: d.hires.upscaler, denoise: d.hires.denoise, steps: d.hires.steps };
    }
    return req;
  });
}

const round2 = (x: number) => Math.round(x * 100) / 100;

export function sceneRequest(d: Draft): GenerateRequest["scene"] {
  if (!d.scene.characters.length) return undefined;
  return { characters: d.scene.characters.map((c) => ({ id: c.id, position: c.position, action: c.action.trim(), expression: c.expression.trim() })),
    interaction: d.scene.interaction.trim() };
}

/** "Reuse settings" from a finished image: its prompt, model, sampling, size, seed, LoRAs and options. */
export function draftFromRecord(d: Draft, rec: HistoryRecord, opts: { seed: boolean; promptOnly?: boolean }): Draft {
  if (opts.promptOnly) return { ...d, prompt: rec.description ?? d.prompt };
  const s = (rec.settings?.settings ?? {}) as Record<string, unknown>;
  const w = num(s.width, num(rec.width, d.width)), h = num(s.height, num(rec.height, d.height));
  const hires = rec.settings?.hires;
  return {
    ...d,
    prompt: rec.description ?? d.prompt,
    preset: rec.preset ?? d.preset,
    checkpoint: typeof s.checkpoint === "string" ? s.checkpoint : d.checkpoint,
    sampler: (rec.sampler ?? s.sampler ?? d.sampler) as string,
    scheduler: (rec.scheduler ?? s.scheduler ?? d.scheduler) as string,
    steps: num(rec.steps, num(s.steps, d.steps)), cfg: num(rec.cfg_scale, num(s.cfg_scale, d.cfg)),
    shift: typeof rec.shift === "number" ? rec.shift : d.shift,
    // hires changes the saved size; the first pass size is in the resolved settings
    width: w, height: h, aspect: aspectOf(w, h),
    seed: opts.seed && typeof rec.seed === "number" ? rec.seed : d.seed,
    negative: typeof rec.settings?.negative_user === "string" ? rec.settings.negative_user : d.negative,
    negativeInit: true,
    qualityTags: s.quality_prefix !== false,
    loras: (rec.loras ?? []).map((l) => ({ id: l.id, weight: typeof l.weight === "number" ? l.weight : 0.8, enabled: true })),
    dynamic: !!rec.settings?.dynamic,
    refine: { faces: !!rec.settings?.refine?.faces, hands: !!rec.settings?.refine?.hands },
    hires: hires ? { enabled: true, scale: hires.scale ?? 1.5, upscaler: hires.upscaler ?? "Latent",
      denoise: hires.denoise ?? 0.35, steps: hires.steps ?? 0 } : { ...d.hires, enabled: false },
    reference: null,
    scene: sceneFromRecord(rec) ?? { characters: [], interaction: "" },
    appearance: { age: String((rec.settings?.appearance as Record<string, { stop?: string }> | undefined)?.age?.stop ?? ""),
                  skin_tone: String((rec.settings?.appearance as Record<string, { stop?: string }> | undefined)?.skin_tone?.stop ?? "") },
  };
}

function sceneFromRecord(rec: HistoryRecord): Draft["scene"] | null {
  const sc = rec.settings?.scene as { characters?: Array<Record<string, string>>; interaction?: string } | null | undefined;
  if (!sc || !Array.isArray(sc.characters) || !sc.characters.length) return null;
  return { interaction: sc.interaction ?? "", characters: sc.characters.slice(0, MAX_SCENE_CHARACTERS).map((c) => ({
    id: String(c.id), position: (c.position ?? "") as SceneCharacter["position"], action: c.action ?? "", expression: c.expression ?? "" })) };
}

/** LoRAs that belong to the selected model's architecture come first; unknown ones are allowed but marked.
 * The SDXL fine-tune families (SDXL, Illustrious, Pony, NoobAI) share one layout: their LoRAs work across them. */
const SDXL_FAMILY = new Set(["sdxl", "illustrious", "pony", "noobai"]);
export function loraCompat(l: { architecture: string | null }, arch: string | undefined): "match" | "other" | "unknown" {
  if (!l.architecture || l.architecture === "unknown") return "unknown";
  if (!arch) return "match";
  if (l.architecture === arch || (SDXL_FAMILY.has(l.architecture) && SDXL_FAMILY.has(arch))) return "match";
  return "other";
}

export function archOf(cat: Catalog | null, d: Draft): ArchitectureInfo | undefined {
  if (!cat) return undefined;
  const ck = cat.checkpoints.find((c) => c.id === d.checkpoint) ?? cat.checkpoints[0];
  return ck ? cat.architectures[ck.architecture] : Object.values(cat.architectures)[0];
}

/** A preset stored in the draft may have been removed by an update or deleted in another window (final milestone:
 *  the installed app failed every picture with "Preset 'anima-quicktest' not found"). Keep it if it still exists,
 *  else fall back to a plain preset. */
export function presetStillThere(preset: string, ids: string[]): string {
  if (!ids.length || ids.includes(preset)) return preset;
  return ids.includes("anima-default") ? "anima-default" : ids[0];
}

const KEY = "wumin.draft.v1";

/** Light per-window convenience: the draft survives an app restart. Storage may be unavailable; that's fine. */
export function loadStoredDraft(): Draft | null {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return null;
    const d = JSON.parse(raw) as Partial<Draft>;
    if (typeof d !== "object" || !d) return null;
    return { ...EMPTY_DRAFT, ...d, negativeInit: d.negativeInit === true, hires: { ...EMPTY_DRAFT.hires, ...(d.hires ?? {}) },
      refine: { ...EMPTY_DRAFT.refine, ...(d.refine ?? {}) }, loras: Array.isArray(d.loras) ? d.loras : [],
      scene: d.scene && Array.isArray(d.scene.characters) ? { characters: d.scene.characters, interaction: d.scene.interaction ?? "" } : EMPTY_DRAFT.scene,
      appearance: { ...EMPTY_DRAFT.appearance, ...(d.appearance ?? {}) },
      batch: 1, reference: null };
  } catch {
    return null;
  }
}

export function storeDraft(d: Draft): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(d));
  } catch {
    /* private mode or quota: the draft still lives in memory */
  }
}
