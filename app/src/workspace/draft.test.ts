import { describe, expect, it } from "vitest";
import type { ArchitectureInfo, HistoryRecord, ResolvePreview } from "@contracts/engine-api";
import { applyResolved, aspectOf, draftFromRecord, draftReducer, EMPTY_DRAFT, MAX_LORAS, presetStillThere, snap, sceneRequest, splitNegative, toRequests } from "./draft";

const ANIMA = { id: "anima", has_shift: true } as ArchitectureInfo;

describe("draft → engine requests", () => {
  it("sends only switched-on LoRAs, never invents one", () => {
    let d = { ...EMPTY_DRAFT, prompt: "a fox" };
    expect(toRequests(d, ANIMA)[0].overrides!.loras).toEqual([]);
    d = draftReducer(d, { type: "loraAdd", id: "a", weight: 0.7 });
    d = draftReducer(d, { type: "loraAdd", id: "b", weight: 0.8 });
    d = draftReducer(d, { type: "loraToggle", id: "b" });
    d = draftReducer(d, { type: "loraSet", id: "a", patch: { weight: 0.333 } });
    expect(toRequests(d, ANIMA)[0].overrides!.loras).toEqual([{ id: "a", weight: 0.33 }]);
  });

  it("caps LoRAs and does not duplicate them", () => {
    let d = EMPTY_DRAFT;
    for (let i = 0; i < 12; i++) d = draftReducer(d, { type: "loraAdd", id: `l${i}`, weight: 1 });
    d = draftReducer(d, { type: "loraAdd", id: "l0", weight: 1 });
    expect(d.loras.length).toBe(MAX_LORAS);
  });

  it("makes one job per image; a fixed seed counts up, a random one stays random", () => {
    const fixed = toRequests({ ...EMPTY_DRAFT, prompt: "x", batch: 3, seed: 41 }, ANIMA);
    expect(fixed.map((r) => r.overrides!.seed)).toEqual([41, 42, 43]);
    const rnd = toRequests({ ...EMPTY_DRAFT, prompt: "x", batch: 2, seed: -1 }, ANIMA);
    expect(rnd.map((r) => r.overrides!.seed)).toEqual([-1, -1]);
  });

  it("maps reference, hires, dynamic, Face & Hands and the negative prompt", () => {
    const d = { ...EMPTY_DRAFT, prompt: " a fox ", dynamic: true, refine: { faces: true, hands: false },
      negative: "hat,\n text , ", hires: { ...EMPTY_DRAFT.hires, enabled: true } };
    const [r] = toRequests(d, ANIMA);
    expect(r.description).toBe("a fox");
    expect(r.dynamic).toBe(true);
    expect(r.refine).toEqual({ faces: true, hands: false });
    expect(r.overrides!.negative_prompt).toBe("hat,\n text , ");     // sent exactly as typed
    expect(r.overrides!.width).toBe(1024);
    expect(r.hires).toBeTruthy();
    const [ref] = toRequests({ ...d, reference: { historyId: "20261207_101010_abcdef", strength: 0.55 } }, ANIMA);
    expect(ref.mode).toBe("img2img");
    expect(ref.hires).toBeUndefined();          // not allowed with a reference
    expect(ref.denoise).toBe(0.55);
    expect(ref.overrides!.width).toBeUndefined();          // the engine uses the reference's own shape
    const [off] = toRequests({ ...d, refine: { faces: false, hands: false } }, ANIMA);
    expect(off.refine).toBeNull();
  });

  it("sends shift only for architectures that have it", () => {
    expect(toRequests({ ...EMPTY_DRAFT, prompt: "x" }, { ...ANIMA, has_shift: false })[0].overrides!.shift).toBeUndefined();
    expect(toRequests({ ...EMPTY_DRAFT, prompt: "x" }, ANIMA)[0].overrides!.shift).toBe(3);
  });
});

describe("presets and reuse", () => {
  const resolved = (s: Record<string, unknown>) => ({ settings: s } as unknown as ResolvePreview);

  it("a preset fills the controls but never touches the description or the negative prompt", () => {
    const d = applyResolved({ ...EMPTY_DRAFT, prompt: "keep me", loras: [{ id: "x", weight: 1, enabled: true }] },
      resolved({ steps: 12, width: 832, height: 1216, sampler: "ER SDE", scheduler: "Beta", cfg_scale: 4, shift: 3 }));
    expect(d.prompt).toBe("keep me");
    expect(applyResolved({ ...EMPTY_DRAFT, negative: "mine" }, resolved({ negative_extra: ["x"] })).negative).toBe("mine");
    expect(d.steps).toBe(12);
    expect(d.aspect).toBe("2:3");
    expect(d.loras.map((l) => l.id)).toEqual(["x"]);        // a preset without LoRAs keeps yours
    // the preset's LoRAs come first; yours (a character, a concept) stay
    const p = applyResolved(d, resolved({ loras: [{ id: "FixStyleA_anima_lora", weight: 0.8 }] }));
    expect(p.loras).toEqual([{ id: "FixStyleA_anima_lora", weight: 0.8, enabled: true }, { id: "x", weight: 1, enabled: true }]);
  });

  it("switching style presets swaps the style LoRAs and keeps the others", () => {
    const styles = ["flat", "paint"];
    const start = { ...EMPTY_DRAFT, loras: [{ id: "flat", weight: 1, enabled: true }, { id: "velka", weight: 0.7, enabled: true }] };
    const p = applyResolved(start, resolved({ loras: [{ id: "paint", weight: 0.9 }] }), true, styles);
    expect(p.loras.map((l) => l.id)).toEqual(["paint", "velka"]);
    const plain = applyResolved(p, resolved({}), true, styles);           // back to a plain preset
    expect(plain.loras.map((l) => l.id)).toEqual(["velka"]);
  });

  it("reuse settings restores prompt, sampling, seed, LoRAs and options", () => {
    const rec = {
      description: "a red fox", preset: "anima-default", sampler: "Euler a", scheduler: "Normal", steps: 18, cfg_scale: 5,
      shift: 2.5, seed: 777, width: 1536, height: 1536, loras: [{ id: "a", weight: 0.6 }],
      settings: { settings: { width: 1024, height: 1024, checkpoint: "anima-base-v1.0" }, negative_user: "hat",
        dynamic: true, refine: { faces: true, hands: false }, hires: { scale: 1.5, upscaler: "Latent", denoise: 0.3, steps: 0 } },
    } as unknown as HistoryRecord;
    const d = draftFromRecord({ ...EMPTY_DRAFT, prompt: "old" }, rec, { seed: true });
    expect(d).toMatchObject({ prompt: "a red fox", sampler: "Euler a", steps: 18, cfg: 5, shift: 2.5, seed: 777, width: 1024,
      height: 1024, negative: "hat", dynamic: true, refine: { faces: true, hands: false } });
    expect(d.hires.enabled).toBe(true);
    expect(d.loras).toEqual([{ id: "a", weight: 0.6, enabled: true }]);
    expect(draftFromRecord({ ...EMPTY_DRAFT, steps: 30 }, rec, { seed: true, promptOnly: true })).toMatchObject({ prompt: "a red fox", steps: 30 });
  });
});

describe("helpers", () => {
  it("aspect and snapping", () => {
    expect(aspectOf(1344, 768)).toBe("16:9");
    expect(aspectOf(1000, 700)).toBe("custom");
    expect(snap(1000, 64, 256, 2048)).toBe(1024);
    expect(snap(99999, 64, 256, 2048)).toBe(2048);
    expect(splitNegative(" , ,")).toEqual([]);
  });
});

describe("scene (Stage 4.5 characters)", () => {
  it("adds up to four characters, puts a pair left and right, and sends them", () => {
    let d = draftReducer({ ...EMPTY_DRAFT, prompt: "a duel" }, { type: "sceneAdd", id: "mei" });
    expect(d.scene.characters[0].position).toBe("");
    d = draftReducer(d, { type: "sceneAdd", id: "lian" });
    expect(d.scene.characters.map((c) => c.position)).toEqual(["left", "right"]);
    d = draftReducer(d, { type: "sceneAdd", id: "lian" });           // no duplicates
    expect(d.scene.characters).toHaveLength(2);
    for (const id of ["a", "b", "c"]) d = draftReducer(d, { type: "sceneAdd", id });
    expect(d.scene.characters).toHaveLength(4);
    d = draftReducer(d, { type: "sceneSet", id: "mei", patch: { action: " drawing a sword " } });
    d = draftReducer(d, { type: "sceneInteraction", text: "facing each other" });
    const req = sceneRequest(d)!;
    expect(req.characters[0]).toEqual({ id: "mei", position: "left", action: "drawing a sword", expression: "" });
    expect(req.interaction).toBe("facing each other");
    d = draftReducer(d, { type: "sceneRemove", id: "mei" });
    expect(d.scene.characters.map((c) => c.id)).not.toContain("mei");
  });

  it("sends no scene when nobody is placed, and never adds a character's LoRA by itself", () => {
    const d = draftReducer(EMPTY_DRAFT, { type: "sceneAdd", id: "mei" });
    expect(d.loras).toEqual([]);
    expect(sceneRequest(EMPTY_DRAFT)).toBeUndefined();
  });
});

describe("a stored preset that no longer exists", () => {
  it("falls back to a plain preset, and keeps one that still exists", () => {
    const ids = ["illustrious-default", "anima-default", "style-anima-flat-color"];
    expect(presetStillThere("anima-quicktest", ids)).toBe("anima-default");
    expect(presetStillThere("style-anima-flat-color", ids)).toBe("style-anima-flat-color");
    expect(presetStillThere("gone", ["illustrious-default"])).toBe("illustrious-default");
    expect(presetStillThere("anything", [])).toBe("anything");   // catalog not loaded yet: leave it alone
  });
});
