import { useMemo, useState } from "react";
import type { LoraInfo, LoraRecommendation } from "@contracts/engine-api";
import { useEngine } from "../../engine/EngineContext";
import { loraCompat, MAX_LORAS, type DraftLora } from "../../workspace/draft";
import { useBatchProgress, useWorkspace } from "../../workspace/WorkspaceContext";
import { IconButton, NumberSlider, Switch } from "../controls";
import { category, LoraThumb } from "./LoraSwatch";

import { t } from "../../i18n";

export const WEIGHT_LIMITS = { min: -4, max: 4 };

export function sliderRange(info: LoraInfo | undefined): [number, number] {
  const w = info?.weight;
  return [Math.min(0, w?.min ?? 0), Math.max(1.5, w?.max ?? 1.5)];
}

/** The right-hand column: the LoRAs in use, their weights, and any suggestions waiting for approval. */
export function LoraPanel() {
  const { catalog, draft, setLoraBrowser } = useWorkspace();
  const byId = useMemo(() => new Map((catalog?.loras ?? []).map((l) => [l.id, l])), [catalog]);
  const on = draft.loras.filter((l) => l.enabled).length;
  return (
    <aside className="loras glass" aria-label={t("LoRAs")}>
      <header className="panel-head">
        <h2>{t("LoRAs")}</h2>
        {draft.loras.length > 0 && <span className="count" data-tip={t("LoRAs switched on for the next image")}>{t("{on} on", { on })}</span>}
        <div className="spacer" />
        <button className="btn small" onClick={() => setLoraBrowser(true)} data-tip={t("Browse your installed LoRAs")}>
          <svg viewBox="0 0 16 16" aria-hidden className="ico"><path d="M8 3v10M3 8h10" /></svg>{t("Add")}
        </button>
      </header>
      <div className="lora-list">
        {draft.loras.length === 0 ? (
          <div className="lora-empty">
            <p>{t("LoRAs add a style, a character or a concept to your images. None are used unless you add them.")}</p>
            <button className="btn" onClick={() => setLoraBrowser(true)}>{t("Browse LoRAs")}</button>
          </div>
        ) : (
          draft.loras.map((l) => <LoraRow key={l.id} lora={l} info={byId.get(l.id)} />)
        )}
        {draft.loras.length >= MAX_LORAS && <p className="hint">{t("That's the most LoRAs one image can use ({MAX_LORAS}).", { MAX_LORAS })}</p>}
      </div>
      <Suggestions byId={byId} />
      {draft.loras.length > 0 && <TriggerNote byId={byId} />}
    </aside>
  );
}

function LoraRow({ lora, info }: { lora: DraftLora; info: LoraInfo | undefined }) {
  const { dispatch, openLoraDetail, arch } = useWorkspace();
  const compat = info ? loraCompat(info, arch?.id) : "unknown";
  const missing = info?.installed === false || !info;
  const [lo, hi] = sliderRange(info);
  const name = info?.display_name ?? lora.id;
  return (
    <div className={`lora-row${lora.enabled ? "" : " off"}`} onDoubleClick={() => openLoraDetail(lora.id)}>
      <div className="lora-row-top">
        <button className="lora-ident" onClick={() => openLoraDetail(lora.id)} data-tip={t("Details and fine-tuning (or double-click)")}>
          <LoraThumb lora={info ?? { id: lora.id, display_name: lora.id, category: "other", civitai: {} }} size={52} dim={!lora.enabled} />
          <span className="lora-names">
            <b title={name}>{name}</b>
            <span className="lora-cat">
              {category(info?.category).label}
              {missing && <em className="tag warn">{t("File not found")}</em>}
              {!missing && compat === "other" && <em className="tag warn">{t("Other model")}</em>}
              {!missing && compat === "unknown" && <em className="tag">{t("Not checked")}</em>}
            </span>
          </span>
        </button>
        <Switch checked={lora.enabled} label={t("{name} on or off", { name })} tip={lora.enabled ? t("On — click to switch off") : t("Off — click to switch on")}
                onChange={() => dispatch({ type: "loraToggle", id: lora.id })} />
        <IconButton label={t("Remove")} onClick={() => dispatch({ type: "loraRemove", id: lora.id })}>
          <path d="M4.5 4.5l7 7M11.5 4.5l-7 7" />
        </IconButton>
      </div>
      <NumberSlider compact label={t("Weight")} value={lora.weight} min={WEIGHT_LIMITS.min} max={WEIGHT_LIMITS.max} step={0.05}
                    decimals={2} sliderMin={lo} sliderMax={hi} disabled={!lora.enabled}
                    band={info ? [info.weight.min, info.weight.max] : undefined}
                    tip={t("How strongly this LoRA applies. The lighter band is its recommended range.")}
                    onChange={(w) => dispatch({ type: "loraSet", id: lora.id, patch: { weight: w } })} />
    </div>
  );
}

function TriggerNote({ byId }: { byId: Map<string, LoraInfo> }) {
  const { draft } = useWorkspace();
  const words = draft.loras.filter((l) => l.enabled).flatMap((l) => byId.get(l.id)?.triggers ?? []);
  if (!words.length) return null;
  return (
    <p className="trigger-note" data-tip={t("Trigger words switch a LoRA on inside the model. Wumin adds them for you.")}>
      
      {t("Adds to your prompt:")}{" "}{words.map((w) => <code key={w}>{w}</code>)}
    </p>
  );
}

/** Advice from the prompt assistant. Nothing changes until you choose "Add" or "Use". */
function Suggestions({ byId }: { byId: Map<string, LoraInfo> }) {
  const { draft, dispatch, toast } = useWorkspace();
  const { settings } = useEngine();
  const { list } = useBatchProgress();
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  if (settings?.ui.recommendations_enabled === false) return null;
  const latest = [...list].reverse().find((j) => j?.recommendations?.length);
  const recs = (latest?.recommendations ?? []).filter((r) => {
    const key = recKey(r);
    if (dismissed.has(key)) return false;
    if (r.type === "suggest_lora") return !!r.lora_id && byId.has(r.lora_id) && !draft.loras.some((l) => l.id === r.lora_id && l.enabled);
    if (r.type === "weight_change") return !!r.lora_id && draft.loras.some((l) => l.id === r.lora_id);
    return r.type === "possible_conflict" || r.type === "note";
  });
  if (!recs.length) return null;
  const dismiss = (r: LoraRecommendation) => setDismissed((s) => new Set(s).add(recKey(r)));
  return (
    <div className="suggestions">
      <h3>{t("Assistant suggestions")}</h3>
      <p className="hint">{t("Only applied if you choose to.")}</p>
      {recs.map((r) => {
        const info = r.lora_id ? byId.get(r.lora_id) : undefined;
        const w = r.suggested_weight ?? info?.weight.default ?? 0.8;
        return (
          <div className="suggestion" key={recKey(r)}>
            {info && <LoraThumb lora={info} size={32} />}
            <div className="sg-text">
              <b>{r.type === "suggest_lora" ? t("Try {v}", { v: info?.display_name }) : r.type === "weight_change" ? t("Adjust {v}", { v: info?.display_name }) : r.type === "possible_conflict" ? t("Possible conflict") : t("Note")}</b>
              <span>{r.reason}</span>
            </div>
            <div className="sg-actions">
              {r.type === "suggest_lora" && r.lora_id && (
                <button className="btn small" onClick={() => { dispatch({ type: "loraAdd", id: r.lora_id!, weight: w }); dismiss(r); toast(t("Added {v}.", { v: info?.display_name }), "ok"); }}>
                  {t("Add at {v}", { v: w.toFixed(2) })}</button>
              )}
              {r.type === "weight_change" && r.lora_id && r.suggested_weight !== null && (
                <button className="btn small" onClick={() => { dispatch({ type: "loraSet", id: r.lora_id!, patch: { weight: r.suggested_weight! } }); dismiss(r); }}>
                  {t("Use {v}", { v: r.suggested_weight.toFixed(2) })}</button>
              )}
              <button className="btn small quiet" onClick={() => dismiss(r)}>{t("Not now")}</button>
            </div>
          </div>
        );
      })}
    </div>
  );
}

const recKey = (r: LoraRecommendation) => `${r.type}:${r.lora_id}:${r.suggested_weight}:${r.reason.slice(0, 40)}`;
