import { t } from "../../i18n";
import { useState } from "react";
import type { LoraInfo } from "@contracts/engine-api";
import { useEngine } from "../../engine/EngineContext";

/**
 * A LoRA without a preview picture (no Civitai page, or none within your preview rating) gets an ink-wash swatch: its category's colour, laid down in a pattern that is always the same for
 * the same LoRA, with its initials. You learn to recognise them at a glance.
 */
export const CATEGORIES = (): Record<string, { label: string; hue: string; ink: string; about: string }> => ({
  style: { label: t("Style"), hue: "#c4a07c", ink: "#3a2c1f", about: t("Changes how the whole image is drawn.") },
  character: { label: t("Character"), hue: "#c99a9a", ink: "#3b2224", about: t("Adds a specific character.") },
  concept: { label: t("Concept"), hue: "#93aac4", ink: "#1f2a38", about: t("Adds an idea, effect or element.") },
  composition: { label: t("Composition"), hue: "#9ccbb5", ink: "#1a2e26", about: t("Changes framing or camera.") },
  quality: { label: t("Quality"), hue: "#c9bd88", ink: "#36321c", about: t("Improves detail or finish.") },
  slider: { label: t("Slider"), hue: "#a9a2c9", ink: "#26233a", about: t("Turns one quality up or down; negative weights reverse it.") },
  other: { label: t("Other"), hue: "#a8a59c", ink: "#2a2a27", about: t("Not categorised yet.") },
});

export function category(c: string | null | undefined) {
  return CATEGORIES()[c ?? "other"] ?? CATEGORIES().other;
}

function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

export function initials(name: string): string {
  const words = name.replace(/[^\p{L}\p{N} ]+/gu, " ").split(/\s+/).filter((w) => w && !/^(the|of|and|a|anima|lora|v\d.*)$/i.test(w));
  const w = words.length ? words : [name];
  return ((w[0]?.[0] ?? "") + (w[1]?.[0] ?? w[0]?.[1] ?? "")).toUpperCase();
}

export function LoraSwatch({ lora, size = 48, dim }: { lora: Pick<LoraInfo, "id" | "display_name" | "category">; size?: number; dim?: boolean }) {
  const c = category(lora.category);
  const h = hash(lora.id);
  const r = (n: number, lo: number, hi: number) => lo + (((h >>> n) & 0xff) / 255) * (hi - lo);
  const gid = `sw-${h.toString(36)}`;
  return (
    <span className={`swatch${dim ? " dim" : ""}`} style={{ width: size, height: size }} aria-hidden>
      <svg viewBox="0 0 64 64">
        <defs>
          <radialGradient id={`${gid}-a`} cx="50%" cy="50%" r="50%">
            <stop offset="0" stopColor={c.hue} stopOpacity="0.95" />
            <stop offset="1" stopColor={c.hue} stopOpacity="0" />
          </radialGradient>
          <radialGradient id={`${gid}-b`} cx="50%" cy="50%" r="50%">
            <stop offset="0" stopColor={c.hue} stopOpacity="0.55" />
            <stop offset="1" stopColor={c.hue} stopOpacity="0" />
          </radialGradient>
        </defs>
        <rect width="64" height="64" fill={c.ink} />
        <ellipse cx={r(0, 14, 50)} cy={r(8, 14, 50)} rx={r(16, 22, 34)} ry={r(24, 16, 28)} fill={`url(#${gid}-a)`}
                 transform={`rotate(${r(4, -40, 40)} 32 32)`} />
        <ellipse cx={r(12, 8, 56)} cy={r(20, 8, 56)} rx={r(2, 10, 20)} ry={r(10, 8, 16)} fill={`url(#${gid}-b)`} />
        <path d={`M${r(6, 4, 26)} ${r(14, 40, 60)} Q ${r(9, 14, 50)} ${r(18, 14, 50)} ${r(22, 38, 60)} ${r(26, 4, 26)}`}
              stroke={c.hue} strokeOpacity="0.38" strokeWidth={r(3, 1.5, 3.5)} fill="none" strokeLinecap="round"
              transform={`rotate(${Math.round(r(11, 0, 3)) * 90} 32 32)`} />
      </svg>
      <b>{initials(lora.display_name)}</b>
    </span>
  );
}

/**
 * Phase 3: the LoRA's own first preview from Civitai (chosen within the preview rating set in Settings, kept on disk
 * by the engine), over its swatch. The swatch stays as the deliberate fallback: shown while the picture loads, and for
 * LoRAs with no Civitai page or no preview within that rating.
 */
export function LoraThumb({ lora, className, size, dim }: {
  lora: Pick<LoraInfo, "id" | "display_name" | "category" | "civitai">; className?: string; size?: number; dim?: boolean;
}) {
  const { client } = useEngine();
  const [state, setState] = useState<"loading" | "ok" | "none">(lora.civitai?.versionId && client ? "loading" : "none");
  const px = size ?? 64;
  return (
    <span className={`lora-thumb${dim ? " dim" : ""}${className ? " " + className : ""}`} style={size ? { width: size, height: size } : undefined}>
      {state !== "ok" && <LoraSwatch lora={lora} size={px} />}
      {state !== "none" && client && (
        <img src={client.loraThumbUrl(lora.id)} alt="" loading="lazy" draggable={false} className={state === "ok" ? "shown" : ""}
             onLoad={() => setState("ok")} onError={() => setState("none")} />
      )}
    </span>
  );
}
