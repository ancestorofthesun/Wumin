import { useMemo, useState } from "react";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { Dialog, NumberSlider, Select, type SelectOption } from "../controls";
import { useRecord } from "./ImageInfo";

import { t } from "../../i18n";

/** Things Forge lists that aren't real upscalers (or need a diffusion pass, which this step doesn't do). */
const NOT_FOR_EXTRAS = new Set(["None", "Latent"]);
const SIMPLE = new Set(["Lanczos", "Nearest"]);
const LONG_SIDE_MAX = 8192;

/**
 * Upscale a finished image as a separate step. The upscalers are the ones Forge reports, under their real names.
 * The original stays as it is; the larger copy is a new image in the gallery with the upscale noted.
 */
export function UpscaleDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const w = useWorkspace();
  const { rec } = useRecord(id);
  const names = (w.catalog?.forge_options.upscalers ?? []).filter((u) => !NOT_FOR_EXTRAS.has(u));
  const source = w.catalog?.forge_options.source;
  const preferred = names.find((n) => /anime/i.test(n)) ?? names.find((n) => !SIMPLE.has(n)) ?? names[0] ?? "";
  const [upscaler, setUpscaler] = useState(preferred);
  const [scale, setScale] = useState(2);
  const [busy, setBusy] = useState(false);
  const opts: SelectOption[] = useMemo(() => names.map((n) => ({
    value: n, label: n,
    note: SIMPLE.has(n) ? t("Simple resize") : /anime/i.test(n) ? t("Anime") : undefined,
    group: SIMPLE.has(n) ? t("Simple resize (fast, softer)") : t("AI upscalers (sharper)"),
  })).sort((a, b) => Number(SIMPLE.has(a.value)) - Number(SIMPLE.has(b.value))), [names]);
  const ow = rec ? Math.round(rec.width! * scale) : null;
  const oh = rec ? Math.round(rec.height! * scale) : null;
  const tooBig = ow !== null && oh !== null && (Math.max(ow, oh) > LONG_SIDE_MAX || ow * oh > 40_000_000);
  const hasAnime4k = names.some((n) => /anime4k/i.test(n));
  const start = async () => {
    if (!upscaler || tooBig) return;
    setBusy(true);
    const ok = await w.runJob({ kind: "upscale", source_history_id: id, upscaler, scale }, id);
    setBusy(false);
    if (ok) onClose();
  };
  return (
    <Dialog title={t("Upscale")} onClose={onClose}
            footer={<>
              <span className="hint">{t("The original is kept. The larger copy is saved as a new image.")}</span>
              <div className="spacer" />
              <button className="btn quiet" onClick={onClose}>{t("Cancel")}</button>
              <button className="btn primary" disabled={!upscaler || tooBig || busy || !rec} onClick={() => void start()}>
                {busy ? t("Starting…") : t("Upscale to {v} × {v2}", { v: ow ?? "…", v2: oh ?? "…" })}
              </button>
            </>}>
      {names.length === 0 ? (
        <p>{source === "none"
          ? t("Wumin hasn't seen Forge's upscaler list yet. Make one image first (that starts the image engine), then try again.")
          : t("Forge didn't report any upscalers. Put upscaler models (.pth) in Forge's models\\ESRGAN folder and restart Forge.")}</p>
      ) : (
        <>
          <div className="field">
            <span className="label">{t("Upscaler")}</span>
            <Select label={t("Upscaler")} value={upscaler} options={opts} onChange={setUpscaler} />
          </div>
          <NumberSlider label={t("Upscale by")} value={scale} min={1.25} max={4} step={0.25} decimals={2} suffix="×"
                        tip={t("4x models do their best work at 2 to 4 times.")} onChange={setScale} />
          <div className="chips" role="group" aria-label={t("Common factors")}>
            {[1.5, 2, 3, 4].map((f) => (
              <button key={f} className="chip small" aria-pressed={scale === f} onClick={() => setScale(f)}>{f}×</button>
            ))}
          </div>
          <dl className="ii-facts">
            <div><dt>{t("Now")}</dt><dd>{rec ? `${rec.width} × ${rec.height}` : "…"}</dd></div>
            <div><dt>{t("After")}</dt><dd className={tooBig ? "warn" : ""}>{ow ? `${ow} × ${oh}` : "…"}</dd></div>
          </dl>
          {tooBig && <p className="inline-error">{t("That's larger than Wumin allows ({LONG_SIDE_MAX} px on the long side). Choose a smaller factor.", { LONG_SIDE_MAX })}</p>}
          <p className="hint">
            
            {t("Upscalers run in small tiles, so they fit comfortably in 8 GB of graphics memory. Forge doesn't report progress for this step, so you'll see the time instead of a percentage. A cancel takes effect when Forge finishes.")}
          </p>
          {!hasAnime4k && (
            <p className="hint">{t("Anime4K isn't installed in your Forge (it isn't a Forge upscaler model). For anime, {name} is the closest choice here.", { name: names.find((n) => /anime/i.test(n)) ?? t("an anime ESRGAN model") })}</p>
          )}
        </>
      )}
    </Dialog>
  );
}
