import { t } from "../i18n";
import type { EngineEvent, Job, JobState, LoraRecommendation } from "@contracts/engine-api";

const TERMINAL: JobState[] = ["completed", "cancelled", "failed"];
const RANK: Record<JobState, number> = { queued: 0, running: 1, completed: 2, cancelled: 2, failed: 2 };
export const isTerminal = (s: JobState) => TERMINAL.includes(s);

export interface JobView extends Job {
  /** Latest human-readable line for this job (from engine log events). */
  note: string | null;
  /** Prompt-assistant advice from the "intent" event. Shown to the user, never applied automatically. */
  recommendations?: LoraRecommendation[];
  /** What the engine actually sent (from the "prompt" event). */
  positive?: string;
  negative?: string;
  dynamicMode?: string | null;
  /** What part of the job is running, as worked out by the engine (engine/jobs/phases.py). */
  phase?: Phase;
  /** For face/hand passes: which area of how many found so far. */
  passIndex?: number;
  passCount?: number;
  /** Seconds (engine clock) and step at the start of the current pass: used for an honest per-pass estimate. */
  passStart?: { t: number; step: number };
  /** Areas found per part, kept for the summary ("2 faces, 4 hands"). */
  areas?: Record<string, number>;
  /** Things the user's description ruled out, appended to their negative prompt. */
  negativeAdded?: string[];
}

export type Phase = "preparing" | "image" | "hires" | "inpaint" | "detecting" | "faces" | "hands" | "refine" | "finishing" | "upscaling";

/**
 * Client-side view of the engine's jobs. The engine stays the source of truth: this store only applies its events
 * and its /jobs snapshots, and never invents a state (a job is "completed" only when the engine says so).
 */
export class JobStore {
  private jobs = new Map<string, JobView>();
  private listeners = new Set<() => void>();
  private version = 0;

  subscribe = (fn: () => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  getVersion = () => this.version;

  list(): JobView[] {
    return [...this.jobs.values()].sort((a, b) => b.created_at - a.created_at);
  }

  get(id: string | null | undefined): JobView | undefined {
    return id ? this.jobs.get(id) : undefined;
  }

  /**
   * A /jobs (or /jobs/{id}) snapshot, merged with what events already told us. Events can arrive before the HTTP
   * response that created the job, so a snapshot never moves a job backwards (queued < running < finished) and
   * never erases a field an event already filled in.
   */
  hydrate(snapshot: Job[]): void {
    for (const j of snapshot) {
      const cur = this.jobs.get(j.id);
      if (!cur) {
        this.jobs.set(j.id, { ...j, note: null });
        continue;
      }
      const older = RANK[j.state] < RANK[cur.state];
      const merged: JobView = older
        ? { ...cur, request: Object.keys(cur.request).length ? cur.request : j.request, created_at: j.created_at }
        : {
            ...j,
            note: cur.note,
            history_id: j.history_id ?? cur.history_id,
            started_at: j.started_at ?? cur.started_at,
            stage: j.stage ?? cur.stage,
            progress: Object.keys(j.progress ?? {}).length ? j.progress : cur.progress,
            cancel_requested: j.cancel_requested || cur.cancel_requested,
            recommendations: cur.recommendations, positive: cur.positive, negative: cur.negative,
            dynamicMode: cur.dynamicMode, phase: cur.phase, passIndex: cur.passIndex, passCount: cur.passCount,
            passStart: cur.passStart, areas: cur.areas, negativeAdded: cur.negativeAdded,
          };
      this.jobs.set(j.id, merged);
    }
    this.changed();
  }

  /** After an engine restart, jobs that were not finished can no longer finish: say so instead of spinning forever. */
  markLost(): void {
    for (const [id, j] of this.jobs) {
      if (!isTerminal(j.state)) {
        this.jobs.set(id, { ...j, state: "failed", error: { code: "engine_exited", message: t("The engine restarted before this finished.") } });
      }
    }
    this.changed();
  }

  apply(ev: EngineEvent): void {
    let j = this.jobs.get(ev.job_id);
    if (!j) {
      // An event for a job this window has not seen yet (e.g. submitted elsewhere): keep a minimal record.
      j = {
        id: ev.job_id, kind: ev.job_kind, state: "queued", stage: null, request: {}, created_at: ev.t, started_at: null,
        finished_at: null, progress: {}, history_id: null, result: null, error: null, cancel_requested: false,
        position: null, note: null,
      };
    }
    const d = ev.data;
    const next: JobView = { ...j };
    switch (ev.type) {
      case "state": {
        const s = d.state as JobState;
        if (isTerminal(j.state) && !isTerminal(s)) return;  // never resurrect a finished job
        next.state = s;
        if (s === "running" && !next.started_at) next.started_at = ev.t;
        if (isTerminal(s)) {
          next.finished_at = ev.t;
          next.error = (d.error as Job["error"]) ?? null;
          next.position = null;
        } else if (typeof d.position === "number") {
          next.position = d.position;
        }
        break;
      }
      case "job":
        next.history_id = (d.id as string) ?? next.history_id;
        break;
      case "progress": {
        const p = d as Job["progress"] & { phase?: Phase; pass_index?: number; pass_count?: number; t?: number };
        const prev = j.progress ?? {};
        next.progress = p;
        next.stage = "generating";
        if (p.phase) {
          const newPass = p.phase !== j.phase || p.pass_index !== j.passIndex
            || (typeof p.step === "number" && typeof prev.step === "number" && p.step < prev.step);
          next.phase = p.phase;
          next.passIndex = p.pass_index;
          next.passCount = p.pass_count;
          if ((p.phase === "faces" || p.phase === "hands") && typeof p.pass_count === "number") {
            next.areas = { ...(j.areas ?? {}), [p.phase]: p.pass_count };
          }
          if (typeof p.t === "number" && typeof p.step === "number" && p.step > 0 && (newPass || !j.passStart)) {
            next.passStart = { t: p.t, step: p.step };
          }
        }
        break;
      }
      case "advice":
        if (Array.isArray(d.recommendations)) next.recommendations = d.recommendations as LoraRecommendation[];
        break;
      case "forge":
        next.stage = "forge_ready";
        break;
      case "settings":
        next.stage = "settings";
        break;
      case "assist":
        next.stage = "assisting";
        break;
      case "intent":
        next.stage = "intent";
        if (Array.isArray(d.recommendations)) next.recommendations = d.recommendations as LoraRecommendation[];
        break;
      case "prompt":
        next.stage = "prompt_compiled";
        if (typeof d.positive === "string") next.positive = d.positive;
        if (typeof d.negative === "string") next.negative = d.negative;
        next.dynamicMode = (d.dynamic as string | null | undefined) ?? null;
        if (Array.isArray(d.negative_added)) next.negativeAdded = d.negative_added as string[];
        break;
      case "log":
        next.note = typeof d.msg === "string" ? d.msg : next.note;
        if (typeof d.msg === "string" && d.msg.startsWith("Cancellation requested")) next.cancel_requested = true;
        break;
      default:
        break;
    }
    this.jobs.set(next.id, next);
    this.changed();
  }

  markCancelRequested(id: string): void {
    const j = this.jobs.get(id);
    if (j && !isTerminal(j.state)) {
      this.jobs.set(id, { ...j, cancel_requested: true });
      this.changed();
    }
  }

  private changed() {
    this.version += 1;
    for (const l of this.listeners) l();
  }
}

/**
 * Honest progress for the *current pass*: steps done of steps in this pass, when Forge reports them. Forge's own
 * overall fraction jumps backwards whenever ADetailer finds more areas, so it is never used. Upscaling reports no
 * progress at all: null (the UI shows an indeterminate bar and the elapsed time).
 */
export function progressFraction(j: Pick<JobView, "state" | "stage" | "progress" | "phase">): number | null {
  if (j.state === "completed") return 1;
  if (j.state !== "running" || j.stage !== "generating") return null;
  if (j.phase === "upscaling" || j.phase === "detecting" || j.phase === "finishing" || j.phase === "preparing") return null;
  const p = j.progress ?? {};
  if (typeof p.step === "number" && typeof p.steps === "number" && p.steps > 0 && p.step > 0) return Math.min(1, p.step / p.steps);
  return null;
}

export function stageLabel(j: Pick<JobView, "state" | "stage" | "cancel_requested" | "position" | "kind"> & Partial<JobView>): string {
  if (j.state === "queued") return j.position && j.position > 1 ? t("Waiting, {n} ahead", { n: j.position - 1 }) : t("Waiting to start");
  if (j.state === "completed") return t("Done");
  if (j.state === "cancelled") return t("Stopped");
  if (j.state === "failed") return t("Couldn't finish");
  if (j.cancel_requested) return t("Stopping…");
  if (j.kind === "upscale") return t("Upscaling");
  switch (j.stage) {
    case "forge_ready":
    case "settings": return t("Preparing settings");
    case "assisting": return t("Understanding your description");
    case "intent": return t("Writing the prompt");
    case "prompt_compiled": return t("Loading the image model");
    case "generating":
      switch (j.phase) {
        case "preparing": return t("Loading the image model");
        case "hires": return t("Applying hires fix");
        case "inpaint": return t("Repainting the area you marked");
        case "detecting": {
          const lf = (j.progress as { looking_for?: string } | undefined)?.looking_for;
          if (lf === "faces") return t("Looking for faces");
          if (lf === "hands") return t("Looking for hands");
          return t("Looking for faces and hands");
        }
        case "faces": return t("Improving faces");
        case "hands": return t("Improving hands");
        case "finishing": return t("Finishing");
        case "upscaling": return t("Upscaling");
        default: return t("Creating the image");
      }
    default:
      if (j.kind === "interpret") return t("Understanding your description");
      return /forge/i.test((j as JobView).note ?? "") ? t("Starting the image engine") : t("Getting ready");
  }
}

/** A calm second line for each stage. Engine log lines stay out of sight (they are technical). */
export function stageHint(j: JobView): string {
  if (j.state === "queued") return t("It will start as soon as the current image is finished.");
  if (j.cancel_requested) {
    return j.kind === "upscale" ? t("Forge finishes this upscale first; the result is then discarded.") : t("Waiting for the image engine to stop.");
  }
  const p = (j.progress ?? {}) as Job["progress"] & { upscaler?: string; width?: number; height?: number };
  if (j.kind === "upscale" || j.phase === "upscaling") {
    return p.upscaler ? t("{upscaler} to {width} × {height}. Forge doesn't report progress for this step.",
                          { upscaler: p.upscaler, width: p.width, height: p.height }) : "";
  }
  const hasSteps = typeof p.step === "number" && typeof p.steps === "number" && p.step > 0;
  if ((j.phase === "faces" || j.phase === "hands") && j.passIndex && j.passCount) {
    const v = { i: j.passIndex, n: j.passCount, step: p.step, steps: p.steps };
    if (j.phase === "faces") return hasSteps ? t("Face {i} of {n} found, step {step} of {steps}", v) : t("Face {i} of {n} found", v);
    return hasSteps ? t("Hand {i} of {n} found, step {step} of {steps}", v) : t("Hand {i} of {n} found", v);
  }
  if (j.stage === "generating" && hasSteps) return t("Step {step} of {steps}", { step: p.step, steps: p.steps });
  switch (j.stage) {
    case null:
      return /forge/i.test(j.note ?? "") ? t("The first image after starting can take a minute.") : "";
    case "assisting": return t("The prompt assistant is reading your description.");
    case "prompt_compiled":
    case "generating":
      if (j.phase === "detecting") return t("Each one found gets its own short repaint.");
      if (j.phase === "finishing") return t("Saving the finished image.");
      return t("Loading the model into graphics memory.");
    default: return "";
  }
}


/**
 * Time left in the current pass, from the speed measured in this pass. Shown only for the image itself (and hires
 * fix / inpaint): ADetailer can still find more areas, so no total for the whole job is ever promised.
 */
export function etaSeconds(j: Pick<JobView, "state" | "stage" | "progress" | "phase" | "passStart">): number | null {
  if (j.state !== "running" || j.stage !== "generating") return null;
  if (j.phase && !["image", "hires", "inpaint"].includes(j.phase)) return null;
  const p = (j.progress ?? {}) as Job["progress"] & { t?: number };
  const s0 = j.passStart;
  if (!s0 || typeof p.t !== "number" || typeof p.step !== "number" || typeof p.steps !== "number") return null;
  const done = p.step - s0.step;
  if (done < 2 || p.step / p.steps < 0.1) return null;
  const rate = (p.t - s0.t) / done;
  return Math.max(1, Math.ceil(rate * (p.steps - p.step)));
}

/** "2:05": elapsed time for a running job, from the engine's start time. */
export function elapsedLabel(startedAt: number | null | undefined, now: number): string | null {
  if (!startedAt) return null;
  const s = Math.max(0, Math.round(now / 1000 - startedAt));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
