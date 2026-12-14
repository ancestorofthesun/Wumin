import { useEffect, useState } from "react";
import { EngineRequestError } from "../engine/client";
import { useEngine } from "../engine/EngineContext";
import { elapsedLabel, etaSeconds, isTerminal, progressFraction, stageHint, stageLabel, type JobView } from "../engine/jobs";
import { friendlyError } from "../engine/messages";
import { useBatchProgress, useWorkspace } from "../workspace/WorkspaceContext";
import { IconButton } from "./controls";
import { Seal } from "./Mark";
import { ZoomImage } from "./ZoomImage";

import { t } from "../i18n";

/** The centre: the image being made, the image you picked, or an invitation to start. */
export function Stage() {
  const w = useWorkspace();
  const { client } = useEngine();
  const { active, index, total, list } = useBatchProgress();
  const failed = !active && !w.shown ? list.find((j) => j && (j.state === "failed" || j.state === "cancelled")) : undefined;
  const shownItem = w.recent.find((h) => h.id === w.shown);
  // The seal is pressed onto a picture once, when it has just been finished (not when an older one is reopened).
  const [sealed, setSealed] = useState<string | null>(null);
  useEffect(() => {
    if (w.shown && shownItem && Date.now() - Date.parse(shownItem.created_at) < 20_000) setSealed(w.shown);
  }, [w.shown, shownItem?.created_at]); // eslint-disable-line react-hooks/exhaustive-deps

  let body;
  // While a batch continues, the image just finished stays visible (dimmed) behind the progress card.
  if (active && w.shown && client) {
    body = (
      <>
        <figure className="result-wrap behind"><img className="result" src={client.imageUrl(w.shown)} alt="" draggable={false} /></figure>
        <div className="progress-over"><ProgressCard job={active} index={index} total={total} /></div>
      </>
    );
  } else if (active) body = <ProgressCard job={active} index={index} total={total} />;
  else if (failed) body = <FinishedNote job={failed} />;
  else if (w.shown && client) {
    const id = w.shown;
    body = (
      <figure className="result-wrap">
        <ZoomImage key={id} src={client.imageUrl(id)} alt={shownItem?.description ?? t("Generated image")}
                   onDoubleClick={() => openShown()}
                   badge={sealed === id ? <span className="finish-seal" aria-label={t("Finished")}><Seal size={26} /></span> : undefined} />
        <figcaption className="result-bar glass-strong">
          <button className="btn small quiet" onClick={() => w.openInpaint(id)} data-tip={t("Paint over a part and describe the change")}>
            
            {t("Fix an area")}</button>
          <button className="btn small quiet" onClick={() => w.openUpscale(id)} data-tip={t("Make a larger copy")}>
            
            {t("Upscale")}</button>
          <button className="btn small quiet" onClick={() => void w.reuse(id, "reference")} data-tip={t("Start the next image from this one")}>
            
            {t("Use as reference")}</button>
          <button className="btn small quiet" onClick={() => void w.reuse(id, "settings")} data-tip={t("Copy its prompt, LoRAs and settings into Create")}>
            
            {t("Reuse settings")}</button>
          <IconButton label={t("Open in the viewer, with details (or double-click the image)")} onClick={() => openShown()}>
            <path d="M9.5 2.5h4v4M6.5 13.5h-4v-4M13.5 2.5L9 7M2.5 13.5L7 9" />
          </IconButton>
        </figcaption>
      </figure>
    );
  } else {
    body = (
      <div className="stage-empty">
        <Seal size={36} color="var(--seal-faint)" />
        <h3>{t("Your picture will appear here")}</h3>
        <p>{t("Pick a style, describe what you'd like on the left, then choose Generate.")}</p>
      </div>
    );
  }

  function openShown() {
    const i = w.recent.findIndex((h) => h.id === w.shown);
    if (i >= 0) w.openViewer(w.recent, i, true);
    else if (w.shown) void w.openViewerById(w.shown);
  }

  return (
    <div className="stage glass">
      {body}
      <ExitChoice />
    </div>
  );
}

function ProgressCard({ job, index, total }: { job: JobView; index: number; total: number }) {
  const { client, jobs } = useEngine();
  const { batch } = useWorkspace();
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const tmp = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(tmp);
  }, []);
  const frac = progressFraction(job);
  const eta = etaSeconds(job);
  const elapsed = elapsedLabel(job.started_at, now);
  const waiting = batch.map((id) => jobs.get(id)).filter((j) => j && j.id !== job.id && !isTerminal(j.state));
  const cancel = async (all: boolean) => {
    if (!client) return;
    const targets = all ? [job, ...waiting] : [job];
    for (const j of targets) {
      if (!j) continue;
      jobs.markCancelRequested(j.id);
      try {
        jobs.hydrate([await client.cancel(j.id)]);
      } catch (e) {
        setCancelError(e instanceof EngineRequestError ? e.friendly : String(e));
      }
    }
  };
  return (
    <div className="progress-card glass-strong" aria-live="polite">
      <div className="pc-top">
        <div className="title">{stageLabel(job)}</div>
        {total > 1 && <span className="count">{t("{i} of {n}", { i: index + 1, n: total })}</span>}
      </div>
      <div className={`bar${frac === null ? " indeterminate" : ""}`} role="progressbar"
           aria-valuemin={0} aria-valuemax={100} aria-valuenow={frac === null ? undefined : Math.round(frac * 100)}>
        <i style={frac === null ? undefined : { width: `${Math.round(frac * 100)}%` }} />
      </div>
      <div className="sub" title={job.note ?? undefined}>
        <span>{stageHint(job) || "\u00a0"}</span>
        <span className="times">
          {eta !== null && <span>{t("about {eta} s left", { eta })}</span>}
          {elapsed && <span data-tip={t("Time since this job started")}>{elapsed}</span>}
        </span>
      </div>
      <Journey job={job} />
      <PhaseList job={job} />
      {job.dynamicMode && <p className="hint">{t("Dynamic:")}{" "}{DYN()[job.dynamicMode] ?? job.dynamicMode}</p>}
      {cancelError && <div className="inline-error">{cancelError}</div>}
      <div className="pc-actions">
        <button className="btn" disabled={job.cancel_requested} onClick={() => void cancel(false)}>
          {job.cancel_requested ? t("Stopping…") : total > 1 ? t("Skip this one") : t("Cancel")}
        </button>
        {waiting.length > 0 && (
          <button className="btn quiet" onClick={() => void cancel(true)}>{t("Cancel all")}{" "}{waiting.length + 1}</button>
        )}
      </div>
    </div>
  );
}

/** Where this picture is on its way: preparing (engine, prompt), painting, finishing. Honest about which step is now. */
function Journey({ job }: { job: JobView }) {
  if (job.kind !== "generate" || job.state === "queued") return null;
  const finishing = job.phase === "finishing" || job.phase === "detecting" || job.phase === "faces" || job.phase === "hands";
  const painting = job.stage === "generating" && !finishing && job.phase !== "preparing";
  const at = finishing ? 2 : painting ? 1 : 0;
  const steps = [t("Prepare"), t("Paint"), t("Finish")];
  return (
    <ol className="journey" aria-label={t("Progress")}>
      {steps.map((x, i) => <li key={x} className={i < at ? "done" : i === at ? "now" : ""} aria-current={i === at ? "step" : undefined}>{x}</li>)}
    </ol>
  );
}

/**
 * The parts of this job, so it's clear why an image with Face & Hands takes longer: each face and each hand found
 * gets its own short repaint after the image is made.
 */
function PhaseList({ job }: { job: JobView }) {
  const req = (job.request ?? {}) as { hires?: unknown; refine?: { faces?: boolean; hands?: boolean } | null; mode?: string };
  if (job.kind !== "generate" || job.stage !== "generating") return null;
  const order: Array<{ key: string; label: string }> = [
    { key: req.mode === "inpaint" ? "inpaint" : "image", label: req.mode === "inpaint" ? t("Repaint the marked area") : t("Create the image") },
  ];
  if (req.hires && req.mode !== "inpaint" && req.mode !== "img2img") order.push({ key: "hires", label: t("Hires fix") });
  if (req.refine?.faces) order.push({ key: "faces", label: t("Improve faces") });
  if (req.refine?.hands) order.push({ key: "hands", label: t("Improve hands") });
  if (order.length < 2) return null;
  const cur = job.phase === "detecting" ? ((job.progress as { looking_for?: string })?.looking_for ?? "faces") : job.phase;
  const curIdx = order.findIndex((o) => o.key === cur);
  return (
    <ol className="phase-list">
      {order.map((o, i) => {
        const state = curIdx < 0 ? (job.phase === "finishing" ? "done" : i === 0 ? "now" : "next")
          : i < curIdx ? "done" : i === curIdx ? "now" : "next";
        const n = job.areas?.[o.key];
        const detail = (o.key === "faces" || o.key === "hands") && state !== "next"
          ? n ? " " + t("({n} found)", { n }) : state === "done" ? " " + t("(none found)") : ""
          : "";
        return <li key={o.key} className={state}>{o.label}{detail}</li>;
      })}
    </ol>
  );
}

const DYN = (): Record<string, string> => ({
  action: t("movement reinforced"),
  neutral: t("a livelier pose and camera"),
  scenery: t("a more dramatic camera"),
  calm: t("your description is calm, so nothing was added"),
});

function FinishedNote({ job }: { job: JobView }) {
  const cancelled = job.state === "cancelled";
  return (
    <div className="stage-empty" role="status">
      <h3>{cancelled ? t("Stopped") : t("This image couldn't be finished")}</h3>
      <p>{cancelled ? t("Nothing was saved. You can generate again whenever you're ready.") : readable(job)}</p>
      {!cancelled && job.error && (
        <details className="details"><summary>{t("Show details")}</summary><pre>{JSON.stringify(job.error, null, 2)}</pre></details>
      )}
    </div>
  );
}

/** Engine validation and configuration messages are written for people; show them as they are. */
function readable(job: JobView): string {
  const code = job.error?.code ?? "generation_error";
  const msg = job.error?.message;
  if (msg && ["validation_error", "config_error"].includes(code) && msg.length < 220) return msg;
  return friendlyError(code, msg);
}

/**
 * Asked once, after Wumin has started the image engine itself: keep it running when Wumin closes (faster next
 * start) or stop it (frees memory). Never decided silently; changeable later in Settings.
 */
function ExitChoice() {
  const { client, settings, setSettings, status } = useEngine();
  const { batch } = useWorkspace();
  const { jobs } = useEngine();
  const [later, setLater] = useState(false);
  const owned = !!(status?.forge as { instance?: { owned?: boolean } } | undefined)?.instance?.owned;
  const anyDone = batch.some((id) => jobs.get(id)?.state === "completed");
  if (!client || !settings || settings.ui.exit_choice_made || later || !owned || !anyDone) return null;
  const choose = async (stop: boolean) => {
    try {
      setSettings(await client.updateSettings({ forge: { stop_owned_on_exit: stop }, ui: { exit_choice_made: true } }));
    } catch {
      setLater(true);
    }
  };
  return (
    <div className="exit-choice glass-strong" role="dialog" aria-label={t("Image engine when Wumin closes")}>
      <div>
        <b>{t("Wumin started the image engine for you.")}</b>
        <p>{t("When you close Wumin it will stop it, along with anything Wumin started in LM Studio, so the memory is freed. You can keep it running instead: the next image then starts in seconds, but it keeps holding several GB of RAM and video memory until you restart the PC or stop it in Settings, which can make other apps feel slow.")}</p>
      </div>
      <div className="ec-actions">
        <button className="btn small" onClick={() => void choose(true)}>{t("Stop it when Wumin closes")}</button>
        <button className="btn small" onClick={() => void choose(false)}>{t("Keep it running")}</button>
        <button className="btn small quiet" onClick={() => setLater(true)}>{t("Decide later")}</button>
      </div>
    </div>
  );
}

/** Recent images under the stage. Click shows one; double-click opens it large. */
export function Filmstrip() {
  const w = useWorkspace();
  const { client } = useEngine();
  return (
    <div className="recent glass" aria-label={t("Recent images")}>
      <div className="recent-head">
        <span>{t("Recent")}</span>
        <button className="link" onClick={() => w.setView("gallery")}>{t("All images")}</button>
      </div>
      <div className="recent-strip" onWheel={(e) => {
        // a mouse wheel scrolls the strip sideways
        if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) e.currentTarget.scrollLeft += e.deltaY;
      }}>
        {w.recent.length === 0 && <span className="hint">{t("Nothing yet. Your first image will show up here.")}</span>}
        {w.recent.map((h, i) => (
          <button key={h.id} className="thumb" aria-current={h.id === w.shown} data-tip={h.description ?? undefined}
                  onClick={(e) => { if (e.detail <= 1) w.setShown(h.id); }}
                  onDoubleClick={() => w.openViewer(w.recent, i, true)}>
            {client ? <img src={client.imageUrl(h.id)} alt="" loading="lazy" decoding="async" draggable={false} /> : <span className="ph">…</span>}
          </button>
        ))}
      </div>
    </div>
  );
}
