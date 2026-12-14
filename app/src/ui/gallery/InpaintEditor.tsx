import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useEngine } from "../../engine/EngineContext";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import type { InpaintMode } from "@contracts/engine-api";
import { IconButton, Info, isTyping, NumberSlider, overlayRoot, Segmented } from "../controls";

const MODE_INFO = (): Record<InpaintMode, { label: string; tip: string; change: number }> => ({
  auto: { label: t("Automatic"), change: 0.75,
    tip: t("Wumin picks: the whole picture as context when that loses nothing, otherwise the marked area.") },
  precise: { label: t("Precise edit"), change: 0.5,
    tip: t("Refines what's already there (a face, a hand, a small detail) at full detail, with a crisp edge. It won't swap an object for a different one.") },
  soft: { label: t("Soft blend"), change: 0.75,
    tip: t("Blends the new part gradually into what's around it, with no visible seam. Good for hair, clothing edges and backgrounds.") },
  regenerate: { label: t("Regenerate area"), change: 0.9,
    tip: t("Replaces what's in the marked area with something new, using the whole picture for context. For a different object or a large area.") },
});
import { useRecord } from "./ImageInfo";

import { t } from "../../i18n";

type Stroke = { erase: boolean; size: number; pts: Array<[number, number]> };

/**
 * Fix part of an image: paint over the area to change, say what should be there, and only that area is repainted.
 * The original stays as it is; the result is a new image. The mask is made at the image's exact size.
 */
export function InpaintEditor({ id, onClose }: { id: string; onClose: () => void }) {
  const w = useWorkspace();
  const { client } = useEngine();
  const { rec } = useRecord(id);
  const [nat, setNat] = useState<{ w: number; h: number } | null>(null);
  const [strokes, setStrokes] = useState<Stroke[]>([]);
  const [redo, setRedo] = useState<Stroke[]>([]);
  const [erase, setErase] = useState(false);
  const [inverted, setInverted] = useState(false);
  const [showMask, setShowMask] = useState(true);
  const [brush, setBrush] = useState(64);
  const [desc, setDesc] = useState<string | null>(null);
  const [change, setChange] = useState(0.75);
  // Stage 4.5 modes: each one asks Forge for something different (engine/jobs/inpaint_modes.py)
  const [mode, setMode] = useState<InpaintMode>("auto");
  const chooseMode = (m: InpaintMode) => { setMode(m); setChange(MODE_INFO()[m].change); };
  // "auto": the whole picture as context when that keeps every other pixel exact (measured in Stage 4 to replace
  // objects far more reliably), else only the marked area. The engine decides and records its choice.
  const [areaMode, setAreaMode] = useState<"auto" | "whole" | "marked">("auto");
  const fullRes: boolean | "auto" = areaMode === "auto" ? "auto" : areaMode === "marked";
  const [blur, setBlur] = useState(4);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmClose, setConfirmClose] = useState(false);
  const [cursor, setCursor] = useState<{ x: number; y: number } | null>(null);
  const mask = useRef<HTMLCanvasElement | null>(null);       // white where painted, transparent elsewhere (image px)
  const view = useRef<HTMLCanvasElement>(null);              // what you see: the mask tinted, over the image
  const stage = useRef<HTMLDivElement>(null);
  const current = useRef<Stroke | null>(null);
  const area = useRef<HTMLDivElement>(null);
  const [areaSize, setAreaSize] = useState<{ w: number; h: number } | null>(null);
  useEffect(() => {
    const el = area.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setAreaSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // the image and the mask share one box with the image's exact proportions, fitted into the space (never stretched)
  const fit = nat && areaSize ? (() => {
    const k = Math.min(areaSize.w / nat.w, areaSize.h / nat.h);
    return { w: Math.floor(nat.w * k), h: Math.floor(nat.h * k) };
  })() : null;

  // an imported picture's "description" is only its file name: start empty and let the user say what's in it
  useEffect(() => { if (rec && desc === null) setDesc(rec.kind === "import" ? "" : rec.description ?? ""); }, [rec, desc]);

  const drawStroke = (ctx: CanvasRenderingContext2D, s: Stroke) => {
    ctx.globalCompositeOperation = s.erase ? "destination-out" : "source-over";
    ctx.strokeStyle = "#fff";
    ctx.fillStyle = "#fff";
    ctx.lineWidth = s.size;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    if (s.pts.length === 1) {
      ctx.beginPath();
      ctx.arc(s.pts[0][0], s.pts[0][1], s.size / 2, 0, Math.PI * 2);
      ctx.fill();
      return;
    }
    ctx.beginPath();
    ctx.moveTo(s.pts[0][0], s.pts[0][1]);
    for (const p of s.pts.slice(1)) ctx.lineTo(p[0], p[1]);
    ctx.stroke();
  };

  const paintView = useCallback(() => {
    const v = view.current, m = mask.current;
    if (!v || !m) return;
    const ctx = v.getContext("2d")!;
    ctx.clearRect(0, 0, v.width, v.height);
    if (!showMask) return;
    ctx.globalCompositeOperation = "source-over";
    if (inverted) {
      ctx.fillStyle = "rgba(196, 110, 92, 0.5)";
      ctx.fillRect(0, 0, v.width, v.height);
      ctx.globalCompositeOperation = "destination-out";
      ctx.drawImage(m, 0, 0);
    } else {
      ctx.drawImage(m, 0, 0);
      ctx.globalCompositeOperation = "source-in";
      ctx.fillStyle = "rgba(196, 110, 92, 0.55)";
      ctx.fillRect(0, 0, v.width, v.height);
    }
    ctx.globalCompositeOperation = "source-over";
  }, [inverted, showMask]);

  const rebuild = useCallback((list: Stroke[]) => {
    const m = mask.current;
    if (!m) return;
    const ctx = m.getContext("2d")!;
    ctx.clearRect(0, 0, m.width, m.height);
    for (const s of list) drawStroke(ctx, s);
    paintView();
  }, [paintView]);

  useEffect(() => {
    if (!nat) return;
    const m = document.createElement("canvas");
    m.width = nat.w;
    m.height = nat.h;
    mask.current = m;
    if (view.current) { view.current.width = nat.w; view.current.height = nat.h; }
    setBrush(Math.round(Math.max(nat.w, nat.h) / 16));
    rebuild([]);
  }, [nat]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { paintView(); }, [paintView]);

  const toImage = (e: { clientX: number; clientY: number }): [number, number] | null => {
    const v = view.current;
    if (!v || !nat) return null;
    const r = v.getBoundingClientRect();
    return [((e.clientX - r.left) / r.width) * nat.w, ((e.clientY - r.top) / r.height) * nat.h];
  };
  const shownScale = () => {
    const v = view.current;
    return v && nat ? v.getBoundingClientRect().width / nat.w : 1;
  };

  const undo = useCallback(() => {
    if (!strokes.length) return;
    const next = strokes.slice(0, -1);
    setRedo([...redo, strokes[strokes.length - 1]]);
    setStrokes(next);
    rebuild(next);
  }, [strokes, redo, rebuild]);
  const redoOne = useCallback(() => {
    if (!redo.length) return;
    const next = [...strokes, redo[redo.length - 1]];
    setRedo(redo.slice(0, -1));
    setStrokes(next);
    rebuild(next);
  }, [strokes, redo, rebuild]);
  const clear = () => { setStrokes([]); setRedo([]); setInverted(false); rebuild([]); };

  const tryClose = useCallback(() => {
    if (strokes.length && !confirmClose) setConfirmClose(true);
    else onClose();
  }, [strokes.length, confirmClose, onClose]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); tryClose(); return; }
      if (isTyping(e.target)) return;
      const k = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && k === "z" && !e.shiftKey) { e.preventDefault(); undo(); }
      else if ((e.ctrlKey || e.metaKey) && (k === "y" || (k === "z" && e.shiftKey))) { e.preventDefault(); redoOne(); }
      else if (k === "[") setBrush((b) => Math.max(4, Math.round(b / 1.2)));
      else if (k === "]") setBrush((b) => Math.min(1024, Math.round(b * 1.2)));
      else if (k === "e") setErase((x) => !x);
      else return;
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [undo, redoOne, tryClose]);

  const hasMask = strokes.some((s) => !s.erase) || inverted;

  const maskPng = (): string | null => {
    const m = mask.current;
    if (!m || !nat) return null;
    const src = m.getContext("2d")!.getImageData(0, 0, nat.w, nat.h).data;
    const out = document.createElement("canvas");
    out.width = nat.w;
    out.height = nat.h;
    const octx = out.getContext("2d")!;
    const img = octx.createImageData(nat.w, nat.h);
    let any = false;
    for (let i = 0; i < src.length; i += 4) {
      // white = repaint, black = keep; fully opaque so the engine sees a plain mask, never transparency
      const on = (src[i + 3] > 127) !== inverted;
      const v = on ? 255 : 0;
      if (on) any = true;
      img.data[i] = img.data[i + 1] = img.data[i + 2] = v;
      img.data[i + 3] = 255;
    }
    if (!any) return null;
    octx.putImageData(img, 0, 0);
    return out.toDataURL("image/png").split(",", 2)[1];
  };

  const submit = async () => {
    if (!rec || !hasMask || busy) return;
    const b64 = maskPng();
    if (!b64) return;
    setBusy(true);
    const s = (rec.settings?.settings ?? {}) as Record<string, unknown>;
    const overrides: Record<string, unknown> = { seed: -1, loras: rec.loras ?? [] };
    for (const k of ["checkpoint", "sampler", "scheduler", "steps", "cfg_scale", "shift", "quality_prefix"]) {
      if (s[k] !== undefined && s[k] !== null) overrides[k] = s[k];
    }
    overrides.negative_prompt = typeof rec.settings?.negative_user === "string" ? rec.settings.negative_user : w.draft.negative;
    // an imported picture has no model of its own: use the one chosen in Create, said plainly in the panel
    if (rec.kind === "import" && w.draft.checkpoint) overrides.checkpoint = w.draft.checkpoint;
    const ok = await w.runJob({
      kind: "generate", mode: "inpaint", source_history_id: id, mask_b64: b64, description: (desc ?? "").trim() || (rec.kind === "import" ? "" : rec.description ?? ""),
      preset: rec.preset ?? w.draft.preset, assist: "off", denoise: change, inpaint_full_res: fullRes, mask_blur: blur, overrides,
      ...(mode !== "auto" ? { inpaint_mode: mode } : {}),
    }, id);
    setBusy(false);
    if (ok) onClose();
  };

  if (!client) return null;
  const px = Math.round(brush * shownScale());
  return createPortal(
    <div className="inpaint" role="dialog" aria-modal="true" aria-label={t("Fix an area")}>
      <div className="inpaint-stage" ref={stage}>
        <div className="inpaint-canvas" ref={area}>
         <div className="inpaint-fit" style={fit ? { width: fit.w, height: fit.h } : { visibility: "hidden" }}>
          <img src={client.imageUrl(id)} alt={rec?.description ?? ""} draggable={false}
               onLoad={(e) => setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} />
          <canvas
            ref={view}
            onPointerDown={(e) => {
              if (e.button !== 0 || !nat) return;
              const p = toImage(e);
              if (!p) return;
              (e.target as HTMLElement).setPointerCapture(e.pointerId);
              current.current = { erase, size: brush, pts: [p] };
              drawStroke(mask.current!.getContext("2d")!, current.current);
              paintView();
            }}
            onPointerMove={(e) => {
              const r = view.current?.getBoundingClientRect();
              if (r) setCursor({ x: e.clientX - r.left, y: e.clientY - r.top });
              const s = current.current;
              if (!s) return;
              const p = toImage(e);
              if (!p) return;
              s.pts.push(p);
              const ctx = mask.current!.getContext("2d")!;
              drawStroke(ctx, { ...s, pts: s.pts.slice(-2) });
              paintView();
            }}
            onPointerUp={() => {
              const s = current.current;
              current.current = null;
              if (s) { setStrokes((list) => [...list, s]); setRedo([]); }
            }}
            onPointerLeave={() => setCursor(null)}
          />
          {cursor && (
            <i className={`brush-cursor${erase ? " erase" : ""}`}
               style={{ left: cursor.x, top: cursor.y, width: px, height: px }} />
          )}
         </div>
        </div>
        <div className="inpaint-tools glass-strong">
          <Segmented<"paint" | "erase"> label={t("Brush")} value={erase ? "erase" : "paint"} onChange={(v) => setErase(v === "erase")}
                                         options={[{ value: "paint", label: t("Paint"), tip: t("Mark what should change") },
                                           { value: "erase", label: t("Erase"), tip: t("Unmark (E)") }]} />
          <div className="brush-size">
            <NumberSlider compact label={t("Brush")} value={brush} min={4} max={1024} sliderMin={8} sliderMax={Math.max(64, Math.round((nat ? Math.max(nat.w, nat.h) : 1024) / 4))}
                          step={1} suffix="px" tip={t("Brush size in image pixels ([ and ] keys)")} onChange={setBrush} />
          </div>
          <IconButton label={t("Undo (Ctrl+Z)")} disabled={!strokes.length} onClick={undo}><path d="M5 6H10a3.5 3.5 0 010 7H7M5 6l2.5-2.5M5 6l2.5 2.5" /></IconButton>
          <IconButton label={t("Redo (Ctrl+Y)")} disabled={!redo.length} onClick={redoOne}><path d="M11 6H6a3.5 3.5 0 000 7h3M11 6L8.5 3.5M11 6L8.5 8.5" /></IconButton>
          <IconButton label={t("Invert: change everything except what you painted")} active={inverted} onClick={() => setInverted((x) => !x)}>
            <rect x="2.5" y="2.5" width="11" height="11" rx="2" /><path d="M8 2.5v11" /><path d="M2.5 13.5L8 8" />
          </IconButton>
          <IconButton label={showMask ? t("Hide the mask") : t("Show the mask")} active={!showMask} onClick={() => setShowMask((x) => !x)}>
            <path d="M1.5 8s2.5-4.5 6.5-4.5S14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8z" /><circle cx="8" cy="8" r="2" />
          </IconButton>
          <button className="btn small quiet" disabled={!strokes.length && !inverted} onClick={clear}>{t("Clear")}</button>
        </div>
      </div>
      <aside className="inpaint-side glass-strong">
        <header className="dialog-head">
          <h2>{t("Fix an area")}</h2>
          <IconButton label={t("Close (Esc)")} onClick={tryClose}><path d="M4 4l8 8M12 4l-8 8" /></IconButton>
        </header>
        <div className="inpaint-side-body">
          <ol className="steps-hint">
            <li className={hasMask ? "done" : "now"}>{t("Paint over what should change.")}</li>
            <li className={hasMask ? "now" : ""}>{t("Describe what should be there.")}</li>
            <li>{t("Repaint. Everything you didn't paint stays exactly as it is.")}</li>
          </ol>
          <label className="field">
            <span className="label">{t("Description")}{" "}<Info tip={t("Describe what the painted area should show. Keeping the rest of the original description helps the new part blend in.")} /></span>
            <textarea className="textarea small" value={desc ?? ""} onChange={(e) => setDesc(e.target.value)} spellCheck
                      placeholder={t("For example: a red silk scarf")} />
          </label>
          <div className="field">
            <span className="label">{t("How to repaint")}</span>
            <Segmented<InpaintMode> label={t("How to repaint")} value={mode} onChange={chooseMode}
              options={(Object.keys(MODE_INFO()) as InpaintMode[]).map((m) => ({ value: m, label: MODE_INFO()[m].label, tip: MODE_INFO()[m].tip }))} />
            <p className="hint">{MODE_INFO()[mode].tip}</p>
          </div>
          <NumberSlider label={t("How much to change")} value={change} min={0.1} max={1} step={0.05} decimals={2} band={[0.6, 0.85]}
                        tip={t("Low keeps the painted area close to what's there; high replaces it.")} onChange={setChange} />
          {mode === "auto" && <button className="link" onClick={() => setMore((m) => !m)} aria-expanded={more}>{more ? t("Fewer options") : t("More options")}</button>}
          {more && mode === "auto" && (
            <div className="more-opts">
              <div className="opt-row">
                <span className="label">{t("What the model looks at")}</span>
                <Segmented<"auto" | "whole" | "marked"> label={t("What the model looks at")} value={areaMode} onChange={setAreaMode}
                  options={[{ value: "auto", label: t("Automatic"), tip: t("The whole picture when it's at the model's own size; otherwise only the marked area") },
                    { value: "whole", label: t("Whole picture"), tip: t("Best for replacing or recolouring something. Large pictures are worked on at the model's size.") },
                    { value: "marked", label: t("Marked area"), tip: t("Repaints the marked area at full detail and pastes it back: good for small fixes like a hand or a face") }]} />
              </div>
              <NumberSlider compact label={t("Edge softness")} value={blur} min={0} max={64} step={1} suffix="px"
                            tip={t("How softly the repainted part blends into the rest.")} onChange={setBlur} />
            </div>
          )}
          <p className="hint">{rec?.kind === "import"
            ? t("Uses the model chosen in Create ({v}) without LoRAs, with a new random seed. Your picture is kept; the result is a new image.", { v: w.catalog?.checkpoints.find((c) => c.id === w.draft.checkpoint)?.display_name ?? w.draft.checkpoint ?? "none" })
            : t("Uses this image's model, LoRAs and settings, with a new random seed. The original is kept; the result is a new image.")}</p>
        </div>
        <footer className="dialog-foot">
          {confirmClose ? (
            <>
              <span className="hint">{t("Discard what you painted?")}</span>
              <div className="spacer" />
              <button className="btn quiet" onClick={() => setConfirmClose(false)}>{t("Keep editing")}</button>
              <button className="btn" onClick={onClose}>{t("Discard")}</button>
            </>
          ) : (
            <>
              <div className="spacer" />
              <button className="btn quiet" onClick={tryClose}>{t("Cancel")}</button>
              <button className="btn primary" disabled={!hasMask || busy || !rec || (rec.kind === "import" && !(desc ?? "").trim())}
                      data-tip={hasMask ? undefined : t("Paint over the area to change first")} onClick={() => void submit()}>
                {busy ? t("Starting…") : t("Repaint marked area")}
              </button>
            </>
          )}
        </footer>
      </aside>
    </div>,
    overlayRoot(),
  );
}
