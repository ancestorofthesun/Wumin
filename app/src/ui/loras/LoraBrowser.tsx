import { useMemo, useState } from "react";
import type { LoraInfo } from "@contracts/engine-api";
import { loraCompat, MAX_LORAS } from "../../workspace/draft";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { Dialog, Switch } from "../controls";
import { CATEGORIES, category, LoraThumb } from "./LoraSwatch";

import { t } from "../../i18n";

/** Browse installed LoRAs. Click to add or remove; double-click for details. */
export function LoraBrowser({ onClose }: { onClose: () => void }) {
  const { catalog, draft, dispatch, arch, openLoraDetail, toast } = useWorkspace();
  const [q, setQ] = useState("");
  const [cat, setCat] = useState<string>("all");
  const [allModels, setAllModels] = useState(false);
  const all = catalog?.loras ?? [];
  const selected = new Set(draft.loras.map((l) => l.id));

  const visible = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return all
      .filter((l) => l.installed !== false)
      .filter((l) => allModels || loraCompat(l, arch?.id) !== "other")
      .filter((l) => cat === "all" || l.category === cat)
      .filter((l) => !needle || [l.display_name, l.id, ...l.triggers, ...l.training_tags].some((s) => s.toLowerCase().includes(needle)))
      .sort((a, b) => Number(loraCompat(b, arch?.id) === "match") - Number(loraCompat(a, arch?.id) === "match")
        || a.display_name.localeCompare(b.display_name));
  }, [all, q, cat, allModels, arch?.id]);

  const cats = useMemo(() => {
    const present = new Set(all.filter((l) => l.installed !== false).map((l) => l.category));
    return Object.keys(CATEGORIES()).filter((c) => present.has(c));
  }, [all]);
  const hiddenOther = all.filter((l) => l.installed !== false && loraCompat(l, arch?.id) === "other").length;

  const toggle = (l: LoraInfo) => {
    if (selected.has(l.id)) dispatch({ type: "loraRemove", id: l.id });
    else if (draft.loras.length >= MAX_LORAS) toast(t("One image can use up to {MAX_LORAS} LoRAs.", { MAX_LORAS }), "bad");
    else dispatch({ type: "loraAdd", id: l.id, weight: l.weight.default });
  };

  return (
    <Dialog title={t("Your LoRAs")} onClose={onClose} wide className="lora-browser"
            footer={<>
              <span className="hint">{draft.loras.length ? t("{n} selected. Double-click a LoRA for details.", { n: draft.loras.length }) : t("Nothing selected yet. Double-click a LoRA for details.")}</span>
              <div className="spacer" />
              <button className="btn primary" onClick={onClose}>{t("Done")}</button>
            </>}>
      <div className="browser-tools">
        <input className="input search" placeholder={t("Search names, trigger words or tags")} value={q} data-autofocus
               onChange={(e) => setQ(e.target.value)} aria-label={t("Search LoRAs")} />
        <div className="chips" role="group" aria-label={t("Category")}>
          <button className="chip" aria-pressed={cat === "all"} onClick={() => setCat("all")}>{t("All")}</button>
          {cats.map((c) => (
            <button key={c} className="chip" aria-pressed={cat === c} onClick={() => setCat(c)} data-tip={CATEGORIES()[c].about}>
              <i style={{ background: CATEGORIES()[c].hue }} />{CATEGORIES()[c].label}
            </button>
          ))}
        </div>
        <label className="inline-switch" data-tip={t("LoRAs made for other model types usually don't work with this model.")}>
          <Switch checked={allModels} onChange={setAllModels} label={t("Show LoRAs for other models")} />
          <span>{t("Other models")}{hiddenOther ? ` (${hiddenOther})` : ""}</span>
        </label>
      </div>
      {visible.length === 0 ? (
        <div className="browser-empty">
          {all.length === 0 ? (
            <p>{t("No LoRAs found. Put .safetensors files in Forge's {folder} folder and they'll show up here.", { folder: "models\\Lora" })}</p>
          ) : (
            <p>{t("No LoRAs match that. Try another word or category.")}</p>
          )}
        </div>
      ) : (
        <div className="lora-grid">
          {visible.map((l) => {
            const on = selected.has(l.id);
            const compat = loraCompat(l, arch?.id);
            return (
              <button key={l.id} className={`lora-card${on ? " on" : ""}`} aria-pressed={on}
                      onClick={(e) => { if (e.detail <= 1) toggle(l); }}
                      onDoubleClick={() => { toggle(l); openLoraDetail(l.id); }}>
                <span className="lc-image"><LoraThumb lora={l} className="cover" /></span>
                <span className="lc-body">
                  <b title={l.display_name}>{l.display_name}</b>
                  <span className="lc-meta">
                    <span className="lc-cat" style={{ color: category(l.category).hue }}>{category(l.category).label}</span>
                    {compat === "other" && <em className="tag warn">{t("Other model")}</em>}
                    {compat === "unknown" && <em className="tag">{t("Not checked")}</em>}
                  </span>
                  {l.triggers.length > 0 && <span className="lc-trig" title={l.triggers.join(", ")}>{l.triggers.slice(0, 2).join(", ")}</span>}
                </span>
                <span className="lc-check" aria-hidden>
                  <svg viewBox="0 0 12 12"><path d="M2.5 6.2l2.3 2.3 4.7-5" /></svg>
                </span>
              </button>
            );
          })}
        </div>
      )}
    </Dialog>
  );
}
