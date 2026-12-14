import type { Adjustment } from "@contracts/engine-api";
import { fmtBytes } from "../../engine/downloads";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { Section } from "../controls";
import { InstallButton } from "./Styles";

import { t } from "../../i18n";

const weightFor = (a: Adjustment, v: number) => Math.round(Math.abs(v) * (v < 0 ? a.weights.low_end : a.weights.high_end) * 100) / 100;
function valueFor(a: Adjustment, w: number): number {
  if (!w) return 0;
  const lo = a.weights.low_end, hi = a.weights.high_end;
  if (lo && Math.sign(w) === Math.sign(lo)) return -w / lo;
  return hi ? w / hi : 0;
}

/** "Adjustments": plain sliders that set the weight of a tested slider LoRA. Each shows which LoRA it uses and its
 * weight; the LoRA also appears in this picture's LoRAs, where its weight can be typed exactly. */
export function AdjustmentsSection({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  const { draft, dispatch, catalog, arch } = useWorkspace();
  const all = (catalog?.adjustments ?? []).filter((a) => !arch || a.architecture === arch.id);
  const list = all.filter((a) => !a.control);                // Light (LoRA weight sliders)
  const looks = all.filter((a) => a.control);                // Age, Skin tone (stops; the engine applies them)
  if (!list.length && !looks.length) return null;            // nothing for this model: no control pretends to work
  const loraOf = (a: Adjustment) => draft.loras.find((l) => l.id === a.lora && l.enabled);
  const active = list.filter((a) => loraOf(a));
  const name = (id: string) => catalog?.loras.find((l) => l.id === id)?.display_name ?? id;

  return (
    <Section title={t("Adjustments")} open={open} onToggle={onToggle}
             tip={t("Sliders backed by slider LoRAs you have installed. Each one only changes that LoRA's weight.")}
             summary={active.length || draft.appearance.age || draft.appearance.skin_tone
               ? <>{active.map((a) => <span key={a.id} className="chip-s">{a.label} {loraOf(a)!.weight}</span>)}
                   {looks.map((a) => { const sv = draft.appearance[a.control!]; const stop = a.stops?.find((x) => x.id === sv);
                     return stop ? <span key={a.id} className="chip-s">{a.label}: {stop.label}</span> : null; })}</>
               : <span className="sum-muted">{t("None in use")}</span>}>
      {looks.map((a) => <AppearanceControl key={a.id} a={a} />)}
      {list.map((a) => {
        const l = loraOf(a);
        const w = l?.weight ?? 0;
        const v = Math.max(-1, Math.min(1, valueFor(a, w)));
        const set = (nv: number) => {
          const nw = weightFor(a, nv);
          if (nw === 0) { if (l) dispatch({ type: "loraRemove", id: a.lora! }); return; }
          if (draft.loras.some((x) => x.id === a.lora!)) dispatch({ type: "loraSet", id: a.lora!, patch: { weight: nw, enabled: true } });
          else dispatch({ type: "loraAdd", id: a.lora!, weight: nw });
        };
        return (
          <div className="adjust-row" key={a.id}>
            <div className="adjust-head">
              <b>{a.label}</b>
              <span className="hint" data-tip={a.evidence.join(" ")}>
                {t("{name}, weight {w}", { name: name(a.lora!), w })}{a.confidence === "tested" ? "" : " " + t("(range from the creator, not tested here)")}
              </span>
              {l && <button className="link" onClick={() => dispatch({ type: "loraRemove", id: a.lora! })}>{t("Reset")}</button>}
            </div>
            <div className="adjust-slider">
              <span className="hint">{a.low_label}</span>
              <input type="range" min={-1} max={1} step={0.05} value={v} aria-label={t("{label}: {low} to {high}", { label: a.label, low: a.low_label, high: a.high_label })}
                     aria-valuetext={w ? t("{v} at weight {w}", { v: name(a.lora!), w }) : "off"}
                     onChange={(e) => set(Number(e.target.value))}
                     onDoubleClick={() => set(0)} />
              <span className="hint">{a.high_label}</span>
            </div>
            {a.activation.length > 0 && <p className="hint">{t("The creator suggests also writing: {v}. Wumin doesn't add it for you.", { v: a.activation.join(", ") })}</p>}
          </div>
        );
      })}
      <p className="hint">{t("The weight you set here shows in LoRAs and in Preview prompt. Double-click a slider to switch it off.")}</p>
    </Section>
  );
}

/** Age or Skin tone: a row of plain choices. The engine turns a choice into the slider LoRA's tested weight plus a
 * plain tag, and leaves it out (with a message) when your description already says something about it. */
function AppearanceControl({ a }: { a: Adjustment }) {
  const { draft, dispatch, catalog } = useWorkspace();
  const key = a.control!;
  const value = draft.appearance[key];
  const stops = a.stops ?? [];
  const stop = stops.find((x) => x.id === value);
  const set = (v: string) => dispatch({ type: "set", patch: { appearance: { ...draft.appearance, [key]: v } } });
  const name = catalog?.loras.find((l) => l.id === a.lora)?.display_name ?? a.name ?? a.lora;
  return (
    <div className="adjust-row">
      <div className="adjust-head">
        <b>{a.label}</b>
        <span className="hint" data-tip={a.evidence.join(" ")}>
          {a.installed === false ? t("Needs {v}{v2}", { v: a.name ?? t("a slider LoRA"), v2: a.bytes ? ` (${fmtBytes(a.bytes)})` : "" })
            : !stop ? t("Off: the model decides")
            : !a.lora ? t("Adds “{v}”; the prompt assistant describes it (no LoRA: on this model one changed the art style)", { v: stop.tags.join(", ") })
            : (stop.tags.length ? t("{name}, weight {w} + “{tags}”", { name, w: stop.weight, tags: stop.tags.join(", ") }) : t("{name}, weight {w}", { name, w: stop.weight }))}
        </span>
        {value && <button className="link" onClick={() => set("")}>{t("Reset")}</button>}
      </div>
      {a.installed === false
        ? <InstallButton small items={[{ versionId: String(a.civitai_version_id), name: a.name ?? a.label, bytes: a.bytes }]} />
        : (
          <div className="stops" role="radiogroup" aria-label={a.label}>
            {stops.map((x) => (
              <button key={x.id} role="radio" aria-checked={value === x.id} className={`stop${value === x.id ? " on" : ""}`}
                      onClick={() => set(value === x.id ? "" : x.id)}>{x.label}</button>
            ))}
          </div>
        )}
    </div>
  );
}
