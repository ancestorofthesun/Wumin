import type { LoraInfo } from "@contracts/engine-api";
import { loraCompat, MAX_LORAS } from "../../workspace/draft";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { Dialog, NumberSlider, Switch } from "../controls";
import { sliderRange, WEIGHT_LIMITS } from "./LoraPanel";
import { category, LoraThumb } from "./LoraSwatch";

import { t } from "../../i18n";

const mb = (b: number | null) => (b && b > 1024 * 1024 ? `${(b / 1024 / 1024).toFixed(0)} MB` : "");

/** Everything about one LoRA, and the finer weight controls. */
export function LoraDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const { catalog, draft, dispatch, arch, toast } = useWorkspace();
  const info: LoraInfo | undefined = catalog?.loras.find((l) => l.id === id);
  const sel = draft.loras.find((l) => l.id === id);
  const name = info?.display_name ?? id;
  const cat = category(info?.category);
  const compat = info ? loraCompat(info, arch?.id) : "unknown";
  const [lo, hi] = sliderRange(info);
  const w = info?.weight ?? { default: 0.8, min: 0, max: 1.5 };
  const setWeight = (v: number) => (sel
    ? dispatch({ type: "loraSet", id, patch: { weight: v } })
    : dispatch({ type: "loraAdd", id, weight: v }));
  const addTag = (tag: string) => {
    const p = draft.prompt.trim();
    if (p.toLowerCase().includes(tag.toLowerCase())) return;
    dispatch({ type: "set", patch: { prompt: p ? `${p}, ${tag}` : tag } });
    toast(t("Added “{tag}” to your description.", { tag }));
  };
  const ex = info?.example_settings ?? {};
  return (
    <Dialog title={name} onClose={onClose} className="lora-detail"
            footer={<>
              {sel ? (
                <button className="btn quiet" onClick={() => { dispatch({ type: "loraRemove", id }); onClose(); }}>{t("Remove from image")}</button>
              ) : (
                <button className="btn" disabled={draft.loras.length >= MAX_LORAS}
                        onClick={() => dispatch({ type: "loraAdd", id, weight: w.default })}>{t("Use this LoRA")}</button>
              )}
              <div className="spacer" />
              <button className="btn primary" onClick={onClose} data-autofocus>{t("Done")}</button>
            </>}>
      <div className="ld-hero">
        <LoraThumb lora={info ?? { id, display_name: id, category: "other", civitai: {} }} size={120} />
        <div className="ld-id">
          <span className="ld-cat" style={{ color: cat.hue }}>{cat.label}</span>
          <p>{cat.about}</p>
          <p className={compat === "match" ? "ok" : "warn"}>
            {compat === "match" && t("Made for {v}, the model you've selected.", { v: arch?.display_name ?? "this model" })}
            {compat === "other" && t("Made for a different model type ({architecture}). It probably won't work well here.", { architecture: info?.architecture })}
            {compat === "unknown" && t("Wumin hasn't checked which model this was made for.")}
          </p>
          {info?.file && <p className="hint">{info.file}{info.bytes ? `, ${mb(info.bytes)}` : ""}</p>}
        </div>
        {sel && (
          <label className="inline-switch ld-on">
            <Switch checked={sel.enabled} onChange={() => dispatch({ type: "loraToggle", id })} label={t("Use in the next image")} />
            <span>{sel.enabled ? "On" : t("Off")}</span>
          </label>
        )}
      </div>

      <div className="ld-block">
        <NumberSlider label={t("Weight")} value={sel?.weight ?? w.default} min={WEIGHT_LIMITS.min} max={WEIGHT_LIMITS.max}
                      step={0.05} decimals={2} sliderMin={lo} sliderMax={hi} band={[w.min, w.max]}
                      tip={t("Type any value from -4 to 4, or use the arrow keys (Shift for bigger steps).")}
                      onChange={setWeight} />
        <div className="weight-presets" role="group" aria-label={t("Weight presets")}>
          <button className="chip" onClick={() => setWeight(w.min)}>{t("Subtle {v}", { v: w.min.toFixed(2) })}</button>
          <button className="chip" onClick={() => setWeight(w.default)}>{t("Recommended {v}", { v: w.default.toFixed(2) })}</button>
          <button className="chip" onClick={() => setWeight(w.max)}>{t("Strong {v}", { v: w.max.toFixed(2) })}</button>
        </div>
        {info?.evidence?.weight?.includes("unverified") && (
          <p className="hint">{t("The recommended range is a starting point; it hasn't been tested on your PC yet.")}</p>
        )}
      </div>

      {info && info.triggers.length > 0 && (
        <div className="ld-block">
          <h3>{t("Trigger words")}</h3>
          <p className="hint">{t("Wumin adds these to your prompt automatically while this LoRA is on.")}</p>
          <div className="tags">{info.triggers.map((tmp) => <code key={tmp}>{tmp}</code>)}</div>
        </div>
      )}
      {info && info.training_tags.length > 0 && (
        <div className="ld-block">
          <h3>{t("What it was trained on")}</h3>
          <p className="hint">{t("The most common tags in its training images. Click one to add it to your description.")}</p>
          <div className="tags">
            {info.training_tags.map((tmp) => <button key={tmp} className="chip small" onClick={() => addTag(tmp)}>{tmp}</button>)}
          </div>
        </div>
      )}
      {info && (info.description || info.notes.length > 0 || info.composition_hint) && (
        <div className="ld-block">
          <h3>{t("Notes")}</h3>
          {info.description && <p>{info.description}</p>}
          {info.composition_hint && <p>{t("Tends towards a {composition_hint} framing.", { composition_hint: info.composition_hint })}</p>}
          {info.notes.map((n) => <p key={n} className="hint">{n}</p>)}
        </div>
      )}
      {info && (Object.keys(ex).length > 0 || info.civitai.modelId) && (
        <div className="ld-block ld-facts">
          {Object.keys(ex).length > 0 && (
            <div><h3>{t("Its author used")}</h3><p>{Object.entries(ex).map(([k, v]) => `${k} ${v}`).join(", ")}</p></div>
          )}
          {info.civitai.modelId && (
            <div><h3>{t("Source")}</h3><p>{info.civitai.version ? t("Civitai model {id}, version {v}", { id: info.civitai.modelId, v: info.civitai.version }) : t("Civitai model {id}", { id: info.civitai.modelId })}</p></div>
          )}
        </div>
      )}
    </Dialog>
  );
}
