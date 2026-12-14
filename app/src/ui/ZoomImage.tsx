import type React from "react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

import { t } from "../i18n";

/**
 * An image you can look at properly: it opens fitted inside the space (never stretched, never cropped), the mouse
 * wheel zooms towards the pointer, dragging pans once zoomed in, and "Fit" / "100%" reset it. Only the image area
 * takes the wheel: scrolling elsewhere on the page behaves normally.
 */
export interface ZoomImageProps {
  src: string;
  alt: string;
  /** What double-click does: "toggle" between fit and 100% (default), or a custom action. */
  onDoubleClick?: () => void;
  /** Extra buttons in the corner toolbar. */
  tools?: ReactNode;
  className?: string;
}

const MAX_SCALE = 8;

export function ZoomImage({ src, alt, onDoubleClick, tools, className, badge }: ZoomImageProps & { badge?: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [nat, setNat] = useState<{ w: number; h: number } | null>(null);
  const [size, setSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const [view, setView] = useState<{ s: number; x: number; y: number; fit: boolean }>({ s: 1, x: 0, y: 0, fit: true });
  const drag = useRef<{ px: number; py: number; x: number; y: number; moved: boolean } | null>(null);

  // reset when the image changes
  useEffect(() => { setNat(null); setView({ s: 1, x: 0, y: 0, fit: true }); }, [src]);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);

  const fitScale = nat && size.w && size.h ? Math.min(size.w / nat.w, size.h / nat.h, 1) : 1;

  const clampView = useCallback((s: number, x: number, y: number) => {
    if (!nat) return { s, x, y };
    const iw = nat.w * s, ih = nat.h * s;
    // an axis smaller than the space stays centred; a bigger one can't be dragged past its edges
    const cx = iw <= size.w ? (size.w - iw) / 2 : Math.min(0, Math.max(size.w - iw, x));
    const cy = ih <= size.h ? (size.h - ih) / 2 : Math.min(0, Math.max(size.h - ih, y));
    return { s, x: cx, y: cy };
  }, [nat, size.w, size.h]);

  // stay fitted while fitted (window resizes, image loads)
  const s0 = view.fit ? fitScale : view.s;
  const v = clampView(s0, view.x, view.y);

  const zoomAt = useCallback((ns: number, px: number, py: number) => {
    setView((cur) => {
      const cs = cur.fit ? fitScale : cur.s;
      const cv = clampView(cs, cur.x, cur.y);
      const s = Math.min(MAX_SCALE, Math.max(fitScale, ns));
      if (s <= fitScale + 1e-6) return { s: fitScale, x: 0, y: 0, fit: true };
      // keep the point under the cursor where it is
      const ix = (px - cv.x) / cs, iy = (py - cv.y) / cs;
      const c = clampView(s, px - ix * s, py - iy * s);
      return { s, x: c.x, y: c.y, fit: false };
    });
  }, [fitScale, clampView]);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      if (!nat) return;
      e.preventDefault();   // the wheel belongs to the image only while the pointer is over it
      const r = el.getBoundingClientRect();
      const factor = Math.exp(-Math.max(-120, Math.min(120, e.deltaY)) * 0.0022);
      zoomAt((view.fit ? fitScale : view.s) * factor, e.clientX - r.left, e.clientY - r.top);
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [nat, zoomAt, view.fit, view.s, fitScale]);

  const fit = () => setView({ s: fitScale, x: 0, y: 0, fit: true });
  const actual = (px = size.w / 2, py = size.h / 2) => zoomAt(1, px, py);
  const pct = Math.round(v.s * 100);
  const zoomed = !view.fit && v.s > fitScale + 1e-6;

  return (
    <div
      ref={box}
      className={`zoom-image${zoomed ? " zoomed" : ""}${className ? " " + className : ""}`}
      tabIndex={0}
      aria-label={t("{alt}. Mouse wheel zooms, drag to move, 0 fits, 1 shows actual size.", { alt })}
      onKeyDown={(e) => {
        if (e.key === "0") fit();
        else if (e.key === "1") actual();
        else if (e.key === "+" || e.key === "=") zoomAt(v.s * 1.25, size.w / 2, size.h / 2);
        else if (e.key === "-") zoomAt(v.s / 1.25, size.w / 2, size.h / 2);
        else return;
        e.stopPropagation();
      }}
      onPointerDown={(e) => {
        if (!zoomed || e.button !== 0) return;
        (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
        drag.current = { px: e.clientX, py: e.clientY, x: v.x, y: v.y, moved: false };
      }}
      onPointerMove={(e) => {
        const d = drag.current;
        if (!d) return;
        const dx = e.clientX - d.px, dy = e.clientY - d.py;
        if (Math.abs(dx) + Math.abs(dy) > 2) d.moved = true;
        const c = clampView(v.s, d.x + dx, d.y + dy);
        setView({ s: v.s, x: c.x, y: c.y, fit: false });
      }}
      onPointerUp={() => { drag.current = null; }}
      onDoubleClick={(e) => {
        if (onDoubleClick) { onDoubleClick(); return; }
        const r = box.current!.getBoundingClientRect();
        if (zoomed) fit(); else actual(e.clientX - r.left, e.clientY - r.top);
      }}
    >
      <img
        src={src} alt={alt} draggable={false}
        onLoad={(e) => setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
        style={nat ? {
          width: nat.w, height: nat.h, transform: `translate(${v.x}px, ${v.y}px) scale(${v.s})`,
          imageRendering: v.s >= 3 ? "pixelated" : "auto", visibility: "visible",
        } : { visibility: "hidden" }}
      />
      <div className="zoom-tools glass-strong" onPointerDown={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()}>
        {tools}
        <span className="zoom-pct" data-tip={t("Mouse wheel to zoom, drag to move")}>{nat ? `${pct}%` : ""}</span>
        <button className="btn small quiet" disabled={!zoomed} onClick={fit} data-tip={t("Fit the whole image (0)")}>{t("Fit")}</button>
        <button className="btn small quiet" disabled={!nat || Math.abs(v.s - 1) < 0.01} onClick={() => actual()}
                data-tip={t("Actual pixels (1)")}>100%</button>
      </div>
      {nat && <span className="zoom-size">{nat.w} × {nat.h}</span>}
      {nat && badge && !zoomed && (
        <span className="zoom-badge" style={{ left: v.x + nat.w * v.s - 12, top: v.y + nat.h * v.s - 12 }}>{badge}</span>
      )}
    </div>
  );
}
