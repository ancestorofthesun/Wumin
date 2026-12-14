import { describe, expect, it } from "vitest";
import type { EngineEvent, Job } from "@contracts/engine-api";
import { JobStore, etaSeconds, progressFraction, stageHint, stageLabel } from "./jobs";

const ev = (seq: number, type: EngineEvent["type"], data: Record<string, unknown> = {}, job = "j1"): EngineEvent =>
  ({ seq, type, job_id: job, job_kind: "generate", t: seq, data });

describe("JobStore", () => {
  it("follows a job through its stages and never invents completion", () => {
    const s = new JobStore();
    s.apply(ev(1, "state", { state: "queued", position: 1 }));
    s.apply(ev(2, "state", { state: "running" }));
    s.apply(ev(3, "assist", {}));
    expect(stageLabel(s.get("j1")!)).toBe("Understanding your description");
    s.apply(ev(4, "prompt", {}));
    expect(progressFraction(s.get("j1")!)).toBeNull();          // model loading: indeterminate
    s.apply(ev(5, "progress", { step: 0, steps: 12, progress: 0 }));
    expect(progressFraction(s.get("j1")!)).toBeNull();
    s.apply(ev(6, "progress", { step: 6, steps: 12 }));
    expect(progressFraction(s.get("j1")!)).toBe(0.5);
    expect(s.get("j1")!.state).toBe("running");
    s.apply(ev(7, "done", {}));
    expect(s.get("j1")!.state).toBe("running");                 // "done" is not the terminal state event
    s.apply(ev(8, "state", { state: "completed" }));
    expect(s.get("j1")!.state).toBe("completed");
  });

  it("shows 'Stopping…' until the engine confirms the cancel", () => {
    const s = new JobStore();
    s.apply(ev(1, "state", { state: "running" }));
    s.markCancelRequested("j1");
    expect(stageLabel(s.get("j1")!)).toBe("Stopping…");
    expect(s.get("j1")!.state).toBe("running");
    s.apply(ev(2, "state", { state: "cancelled", error: { code: "cancelled", message: "Cancelled." } }));
    expect(stageLabel(s.get("j1")!)).toBe("Stopped");
  });

  it("does not move a finished job back on a stale snapshot or late event", () => {
    const s = new JobStore();
    s.apply(ev(1, "state", { state: "completed" }));
    s.hydrate([{ id: "j1", kind: "generate", state: "running" } as Job]);
    expect(s.get("j1")!.state).toBe("completed");
    s.apply(ev(2, "state", { state: "running" }));
    expect(s.get("j1")!.state).toBe("completed");
  });

  it("marks unfinished jobs as lost after an engine restart", () => {
    const s = new JobStore();
    s.apply(ev(1, "state", { state: "running" }));
    s.apply(ev(2, "state", { state: "completed" }, "j2"));
    s.markLost();
    expect(s.get("j1")!.state).toBe("failed");
    expect(s.get("j2")!.state).toBe("completed");
  });

  it("keeps event-derived state when the submit response arrives late", () => {
    const s = new JobStore();
    s.apply(ev(1, "state", { state: "running" }));
    s.apply(ev(2, "job", { id: "20261207_000000_abcdef" }));
    s.apply(ev(3, "progress", { step: 4, steps: 10 }));
    s.hydrate([{ id: "j1", kind: "generate", state: "queued", stage: null, request: { description: "x" }, created_at: 0,
                 started_at: null, finished_at: null, progress: {}, history_id: null, result: null, error: null,
                 cancel_requested: false, position: 1 }]);
    const j = s.get("j1")!;
    expect(j.state).toBe("running");
    expect(j.history_id).toBe("20261207_000000_abcdef");
    expect(progressFraction(j)).toBe(0.4);
    expect(j.request).toEqual({ description: "x" });
  });

  it("takes the engine's final record when the job finishes", () => {
    const s = new JobStore();
    s.apply(ev(1, "job", { id: "h1" }));
    s.apply(ev(2, "state", { state: "completed" }));
    s.hydrate([{ id: "j1", kind: "generate", state: "completed", stage: "generating", request: {}, created_at: 0,
                 started_at: 1, finished_at: 2, progress: {}, history_id: "h1", result: { history_id: "h1" } as never,
                 error: null, cancel_requested: false, position: null }]);
    expect(s.get("j1")!.result).toEqual({ history_id: "h1" });
  });

  it("hides Forge's early time estimate and engine log lines", () => {
    const s = new JobStore();
    s.apply(ev(1, "state", { state: "running" }));
    s.apply(ev(2, "log", { msg: "Waiting for Forge on port 7861... (0s)" }));
    expect(stageLabel(s.get("j1")!)).toBe("Starting the image engine");
    expect(stageHint(s.get("j1")!)).not.toContain("7861");
    s.apply(ev(3, "progress", { phase: "image", step: 1, steps: 12, progress: 0.01, eta_s: 709, t: 1 }));
    expect(etaSeconds(s.get("j1")!)).toBeNull();               // Forge's 709 s is never shown
    s.apply(ev(4, "progress", { phase: "image", step: 6, steps: 12, progress: 0.5, eta_s: 4.2, t: 6 }));
    expect(etaSeconds(s.get("j1")!)).toBe(6);                 // measured: 1 s per step, 6 steps left
    expect(stageHint(s.get("j1")!)).toBe("Step 6 of 12");
  });
});

describe("phases from the engine", () => {
  const base = { id: "j", kind: "generate", state: "running", stage: null, request: { refine: { faces: true, hands: true } },
    created_at: 1, started_at: 1, finished_at: null, progress: {}, history_id: null, result: null, error: null,
    cancel_requested: false, position: 0 };
  const ev = (seq: number, data: Record<string, unknown>) => ({ seq, type: "progress", job_id: "j", job_kind: "generate", t: seq, data }) as never;

  it("names each pass and never shows Forge's backwards-jumping fraction", () => {
    const s = new JobStore();
    s.hydrate([base as never]);
    s.apply(ev(1, { phase: "image", step: 10, steps: 30, t: 10, progress: 0.9 }));
    s.apply(ev(2, { phase: "image", step: 20, steps: 30, t: 20, progress: 0.3 }));
    let j = s.get("j")!;
    expect(stageLabel(j)).toBe("Creating the image");
    expect(progressFraction(j)).toBeCloseTo(20 / 30);      // steps, not Forge's 0.3
    expect(etaSeconds(j)).toBe(10);                         // 1 s per step measured in this pass
    s.apply(ev(3, { phase: "detecting", looking_for: "faces", step: 0, steps: 30, t: 40 }));
    expect(stageLabel(s.get("j")!)).toBe("Looking for faces");
    expect(progressFraction(s.get("j")!)).toBeNull();
    s.apply(ev(4, { phase: "faces", pass_index: 2, pass_count: 2, step: 5, steps: 13, t: 60 }));
    j = s.get("j")!;
    expect(stageLabel(j)).toBe("Improving faces");
    expect(stageHint(j)).toBe("Face 2 of 2 found, step 5 of 13");
    expect(etaSeconds(j)).toBeNull();                       // more areas may still be found: no promise
    s.apply(ev(5, { phase: "hands", pass_index: 1, pass_count: 4, step: 1, steps: 13, t: 80 }));
    expect(s.get("j")!.areas).toEqual({ faces: 2, hands: 4 });
  });

  it("upscaling has no invented percentage", () => {
    const s = new JobStore();
    s.hydrate([{ ...base, kind: "upscale" } as never]);
    s.apply(ev(1, { phase: "upscaling", upscaler: "4x-AnimeSharp", width: 2048, height: 2048 }));
    const j = s.get("j")!;
    expect(stageLabel(j)).toBe("Upscaling");
    expect(progressFraction(j)).toBeNull();
    expect(stageHint(j)).toContain("4x-AnimeSharp to 2048 × 2048");
  });

  it("elapsed time", async () => {
    const { elapsedLabel } = await import("./jobs");
    expect(elapsedLabel(100, 225_000)).toBe("2:05");
    expect(elapsedLabel(null, 1)).toBeNull();
  });
});
