import { useEffect, useState } from "react";
import type { HistoryRecord } from "@contracts/engine-api";
import { EngineRequestError, type EngineClient } from "../../engine/client";
import { useEngine } from "../../engine/EngineContext";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { category, LoraSwatch } from "../loras/LoraSwatch";

import { t } from "../../i18n";

const cache = new Map<string, HistoryRecord>();

const INPAINT_MODE_NAMES = (): Record<string, string> => ({ auto: t("Automatic"), precise: t("Precise edit"), soft: t("Soft blend"), regenerate: t("Regenerate area") });

export function useRecord(id: string | null) {
  const { client } = useEngine();
  const [rec, setRec] = useState<HistoryRecord | null>(id ? cache.get(id) ?? null : null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setError(null);
    if (!id || !client) { setRec(null); return; }
    const hit = cache.get(id);
    setRec(hit ?? null);
    if (hit) return;
    let alive = true;
    loadRecord(client, id).then((r) => alive && setRec(r))
      .catch((e) => alive && setError(e instanceof EngineRequestError ? e.friendly : String(e)));
    return () => { alive = false; };
  }, [id, client]);
  return { rec, error };
}

async function loadRecord(client: EngineClient, id: string) {
  const r = await client.historyRecord(id);
  cache.set(id, r);
  return r;
}

function when(iso: string) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const DYN = (): Record<string, string> => ({
  action: t("Dynamic, movement reinforced"), neutral: t("Dynamic, livelier pose and camera"),
  scenery: t("Dynamic, dramatic camera"), calm: t("Dynamic was on; the description was calm"),
});

/** What made an image, and what you can do with it. */
export function ImageInfo({ id, compact }: { id: string; compact?: boolean }) {
  const w = useWorkspace();
  const { client } = useEngine();
  const { rec, error } = useRecord(id);
  const [showPrompt, setShowPrompt] = useState(false);
  const byId = new Map((w.catalog?.loras ?? []).map((l) => [l.id, l]));
  if (error) return <p className="inline-error">{error}</p>;
  if (!rec) return <div className="info-loading" aria-busy="true" />;
  const st = rec.settings ?? {};
  const s = (st.settings ?? {}) as Record<string, unknown>;
  const copy = async (text: string, what: string) => {
    try {
      await navigator.clipboard.writeText(text);
      w.toast(t("{v} copied.", { v: what }), "ok");
    } catch {
      w.toast(t("Couldn't reach the clipboard."), "bad");
    }
  };
  const reveal = async () => {
    try {
      await client?.reveal(id);
    } catch (e) {
      w.toast(e instanceof EngineRequestError ? e.friendly : t("Couldn't open the folder."), "bad");
    }
  };
  const options = [
    st.mode === "img2img" ? t("From a reference image, change {denoise}", { denoise: st.denoise }) : null,
    st.mode === "inpaint" ? t("Repainted a marked area ({v}), change {denoise}", { v: INPAINT_MODE_NAMES()[(st.inpaint as { mode?: string } | null)?.mode ?? "auto"] ?? "Automatic", denoise: st.denoise }) : null,
    st.upscale ? t("Upscaled {scale}× with {upscaler} from {from}", { scale: st.upscale.scale, upscaler: st.upscale.upscaler, from: st.upscale.from?.join(" × ") }) : null,
    st.hires ? t("Hires fix {scale}×, {upscaler}", { scale: st.hires.scale, upscaler: st.hires.upscaler }) : null,
    st.refine?.faces ? t("Improved faces") : null,
    st.refine?.hands ? t("Improved hands") : null,
    st.dynamic_mode ? DYN()[st.dynamic_mode] : null,
  ].filter(Boolean) as string[];
  const secs = rec.timings?.total_s;
  const ph = st.phases;
  const phaseSecs = (rec.timings as { phases_s?: Record<string, number> } | null)?.phases_s ?? ph?.seconds ?? {};
  const NAMES: Record<string, string> = { image: t("image"), inpaint: t("repaint"), hires: t("hires fix"), faces: t("faces"), hands: t("hands") };
  const breakdown = Object.entries(phaseSecs).filter(([k, v]) => NAMES[k] && v >= 1).map(([k, v]) => {
    const g = ph?.groups.find((x) => x.name === k);
    return g ? t("{name} {s} s ({n} found)", { name: NAMES[k] ?? k, s: Math.round(v), n: g.areas }) : t("{name} {s} s", { name: NAMES[k] ?? k, s: Math.round(v) });
  });
  return (
    <div className={`image-info${compact ? " compact" : ""}`}>
      <p className="ii-desc">{rec.description || <span className="sum-muted">{t("No description")}</span>}</p>
      <div className="ii-actions">
        <button className="btn small" onClick={() => w.openInpaint(id)} data-tip={t("Paint over a part and describe the change")}>{t("Fix an area")}</button>
        <button className="btn small" onClick={() => w.openUpscale(id)} data-tip={t("Make a larger copy with one of Forge's upscalers")}>{t("Upscale")}</button>
        <button className="btn small" onClick={() => void w.reuse(id, "reference")}>{t("Use as reference")}</button>
        {rec.kind !== "import" && <button className="btn small" onClick={() => void w.reuse(id, "settings")}
                data-tip={t("Prompt, model, LoRAs, sampling, size, seed and options")}>{t("Reuse all settings")}</button>}
        {rec.kind !== "import" && <button className="btn small quiet" onClick={() => void w.reuse(id, "prompt")}>{t("Reuse prompt")}</button>}
        <button className="btn small quiet" onClick={() => void reveal()}>{t("Show in folder")}</button>
        <button className="btn small quiet danger-text" onClick={() => w.askDelete(id)} data-tip={t("Delete this image (asks first)")}>{t("Delete")}</button>
      </div>
      {rec.kind === "import" && (
        <p className="hint ii-kind">{(st as { original?: { name?: string } }).original?.name ? t("Imported from your computer ({name}). Wumin keeps a copy; your file wasn't changed.", { name: (st as { original?: { name?: string } }).original!.name }) : t("Imported from your computer. Wumin keeps a copy; your file wasn't changed.")}</p>
      )}
      {rec.source_id && (
        <p className="hint ii-kind"><button className="link" onClick={() => void w.openViewerById(rec.source_id!)}>{t("Made from an earlier image.")}</button></p>
      )}
      {rec.kind === "import" ? (
        <dl className="ii-facts">
          <div><dt>{t("Size")}</dt><dd>{rec.width} × {rec.height}</dd></div>
          <div className="wide"><dt>{t("Imported")}</dt><dd>{when(rec.created_at)}</dd></div>
        </dl>
      ) : (
      <dl className="ii-facts">
        <div><dt>{t("Size")}</dt><dd>{rec.width} × {rec.height}</dd></div>
        <div><dt>{t("Seed")}</dt><dd><button className="link" onClick={() => void copy(String(rec.seed), t("Seed"))} data-tip={t("Copy")}>{rec.seed}</button></dd></div>
        <div><dt>{t("Steps")}</dt><dd>{rec.steps}</dd></div>
        <div><dt>{t("CFG")}</dt><dd>{rec.cfg_scale}</dd></div>
        {rec.shift !== null && rec.shift !== undefined && <div><dt>{t("Shift")}</dt><dd>{rec.shift}</dd></div>}
        <div><dt>{t("Sampler")}</dt><dd>{rec.sampler} / {rec.scheduler}</dd></div>
        <div className="wide"><dt>{t("Model")}</dt><dd>{String(s.checkpoint ?? rec.checkpoint ?? "")}</dd></div>
        <div className="wide"><dt>{t("Made")}</dt><dd>{when(rec.created_at)}{typeof secs === "number" ? t(", in {v} s", { v: Math.round(secs) }) : ""}</dd></div>
        {breakdown.length > 1 && <div className="wide"><dt>{t("Time spent")}</dt><dd>{breakdown.join(", ")}</dd></div>}
        {(st.negative_added?.length ?? 0) > 0 && (
          <div className="wide"><dt>{t("Also avoided (from your description)")}</dt><dd>{st.negative_added!.join(", ")}</dd></div>
        )}
      </dl>
      )}
      {(rec.loras?.length ?? 0) > 0 && (
        <div className="ii-loras">
          {rec.loras!.map((l) => {
            const info = byId.get(l.id);
            return (
              <button key={l.id} className="ii-lora" onClick={() => w.openLoraDetail(l.id)} data-tip={category(info?.category).label}>
                <LoraSwatch lora={info ?? { id: l.id, display_name: l.id, category: "other" }} size={22} />
                <span>{info?.display_name ?? l.id}</span>
                <b>{l.weight?.toFixed(2)}</b>
              </button>
            );
          })}
        </div>
      )}
      {options.length > 0 && <div className="ii-options">{options.map((o) => <span className="chip-s" key={o}>{o}</span>)}</div>}
      {rec.positive && (
        <div className="ii-prompt">
          <button className="link" onClick={() => setShowPrompt((v) => !v)}>{showPrompt ? t("Hide the prompt Wumin sent") : t("Show the prompt Wumin sent")}</button>
          {showPrompt && (
            <>
              <pre>{rec.positive}</pre>
              {rec.negative && <pre className="neg">{rec.negative}</pre>}
              <button className="link" onClick={() => void copy(rec.positive ?? "", t("Prompt"))}>{t("Copy prompt")}</button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
