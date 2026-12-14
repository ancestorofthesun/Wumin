import {
  useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode,
} from "react";
import { createPortal } from "react-dom";

import { t } from "../../i18n";

/**
 * Wumin's shared controls. Every control in the app comes from here, so sliders, numbers, switches, menus and
 * dialogs look and behave the same everywhere. Popovers and dialogs render into one overlay layer (#overlay-root)
 * above the workspace, so nothing is clipped by a scrolling panel and stacking stays predictable.
 */

export function overlayRoot(): HTMLElement {
  let el = document.getElementById("overlay-root");
  if (!el) {
    el = document.createElement("div");
    el.id = "overlay-root";
    document.body.appendChild(el);
  }
  return el;
}

/** True while the user is typing somewhere: app shortcuts must not fire then. */
export function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el) return false;
  const tag = el.tagName;
  return tag === "TEXTAREA" || (tag === "INPUT" && !["range", "checkbox", "radio", "button"].includes((el as HTMLInputElement).type))
    || el.isContentEditable;
}

// ---------------------------------------------------------------- number + slider
export interface NumberSliderProps {
  label: string;
  value: number;
  onChange: (v: number) => void;
  min: number;              // hard limits for typed values
  max: number;
  step: number;
  sliderMin?: number;       // the slider's comfortable range (defaults to min/max)
  sliderMax?: number;
  band?: [number, number];  // recommended range, drawn on the track
  decimals?: number;
  tip?: string;
  suffix?: string;
  disabled?: boolean;
  compact?: boolean;
  onDoubleClick?: () => void;
}

export function NumberSlider(p: NumberSliderProps) {
  const id = useId();
  const smin = p.sliderMin ?? p.min, smax = p.sliderMax ?? p.max;
  const dec = p.decimals ?? (p.step < 1 ? (String(p.step).split(".")[1]?.length ?? 2) : 0);
  const fmt = (v: number) => v.toFixed(dec);
  const [text, setText] = useState(fmt(p.value));
  const editing = useRef(false);
  useEffect(() => { if (!editing.current) setText(fmt(p.value)); }, [p.value]); // eslint-disable-line react-hooks/exhaustive-deps

  const clamp = (v: number) => Math.min(p.max, Math.max(p.min, Math.round(v / p.step) * p.step));
  const commit = () => {
    editing.current = false;
    const v = Number(text.replace(",", "."));
    if (Number.isFinite(v)) {
      const c = Number(clamp(v).toFixed(dec));
      p.onChange(c);
      setText(fmt(c));
    } else setText(fmt(p.value));
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") (e.target as HTMLInputElement).blur();
    if (e.key === "Escape") { editing.current = false; setText(fmt(p.value)); (e.target as HTMLInputElement).blur(); }
    if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      const m = e.shiftKey ? 10 : 1;
      const c = Number(clamp(p.value + (e.key === "ArrowUp" ? 1 : -1) * p.step * m).toFixed(dec));
      p.onChange(c);
      setText(fmt(c));
    }
  };
  const pct = (v: number) => ((Math.min(smax, Math.max(smin, v)) - smin) / (smax - smin)) * 100;
  return (
    <div className={`nslider${p.compact ? " compact" : ""}${p.disabled ? " disabled" : ""}`} onDoubleClick={p.onDoubleClick}>
      <div className="nslider-head">
        <label htmlFor={id} data-tip={p.tip}>{p.label}</label>
        <span className="nslider-num">
          <input
            className="num" value={text} inputMode="decimal" disabled={p.disabled} aria-label={t("{v} value", { v: p.label })}
            onFocus={(e) => { editing.current = true; e.target.select(); }}
            onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={onKey}
          />
          {p.suffix && <span className="suffix">{p.suffix}</span>}
        </span>
      </div>
      <div className="track-wrap" style={{ ["--fill" as string]: `${pct(p.value)}%` }}>
        {p.band && <i className="band" style={{ left: `${pct(p.band[0])}%`, width: `${pct(p.band[1]) - pct(p.band[0])}%` }} />}
        <input
          id={id} type="range" className="range" min={smin} max={smax} step={p.step} disabled={p.disabled}
          value={Math.min(smax, Math.max(smin, p.value))}
          onChange={(e) => p.onChange(Number(Number(e.target.value).toFixed(dec)))}
        />
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- switch / check
export function Switch({ checked, onChange, label, disabled, tip }: {
  checked: boolean; onChange: (v: boolean) => void; label?: string; disabled?: boolean; tip?: string;
}) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} disabled={disabled} data-tip={tip}
            className="switch" onClick={(e) => { e.stopPropagation(); onChange(!checked); }}
            onDoubleClick={(e) => e.stopPropagation()}>
      <i />
    </button>
  );
}

export function Check({ checked, onChange, title, children, disabled }: {
  checked: boolean; onChange: (v: boolean) => void; title: string; children?: ReactNode; disabled?: boolean;
}) {
  return (
    <label className={`check${disabled ? " disabled" : ""}${checked ? " on" : ""}`}>
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="box" aria-hidden><svg viewBox="0 0 12 12"><path d="M2.5 6.2l2.3 2.3 4.7-5" /></svg></span>
      <span className="check-text"><b>{title}</b>{children && <span>{children}</span>}</span>
    </label>
  );
}

// ---------------------------------------------------------------- segmented
export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: Array<{ value: T; label: string; tip?: string }>; onChange: (v: T) => void; label: string;
}) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={value === o.value} data-tip={o.tip} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- select (popover list)
export interface SelectOption { value: string; label: string; note?: string; disabled?: boolean; group?: string }

export function Select({ value, options, onChange, label, placeholder, tip, disabled, className }: {
  value: string | null; options: SelectOption[]; onChange: (v: string) => void; label: string;
  placeholder?: string; tip?: string; disabled?: boolean; className?: string;
}) {
  const [open, setOpen] = useState(false);
  const btn = useRef<HTMLButtonElement>(null);
  const cur = options.find((o) => o.value === value);
  return (
    <>
      <button ref={btn} type="button" className={`select${className ? " " + className : ""}`} aria-haspopup="listbox"
              aria-expanded={open} aria-label={label} data-tip={tip} disabled={disabled}
              onClick={() => setOpen((o) => !o)}
              onKeyDown={(e) => { if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setOpen(true); } }}>
        <span className="select-value">{cur?.label ?? value ?? placeholder ?? t("Choose…")}</span>
        <svg className="chev" viewBox="0 0 12 12" aria-hidden><path d="M3 4.5l3 3 3-3" /></svg>
      </button>
      {open && (
        <Popover anchor={btn.current} onClose={() => setOpen(false)} matchWidth>
          <Listbox options={options} value={value} label={label}
                   onPick={(v) => { onChange(v); setOpen(false); btn.current?.focus(); }} />
        </Popover>
      )}
    </>
  );
}

function Listbox({ options, value, onPick, label }: {
  options: SelectOption[]; value: string | null; onPick: (v: string) => void; label: string;
}) {
  const enabled = options.filter((o) => !o.disabled);
  const [active, setActive] = useState(Math.max(0, enabled.findIndex((o) => o.value === value)));
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  useEffect(() => {
    ref.current?.querySelector<HTMLElement>(`[data-i="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);
  let lastGroup: string | undefined;
  let i = -1;
  return (
    <div ref={ref} className="listbox" role="listbox" aria-label={label} tabIndex={-1}
         onKeyDown={(e) => {
           if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(enabled.length - 1, a + 1)); }
           if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
           if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (enabled[active]) onPick(enabled[active].value); }
         }}>
      {options.map((o) => {
        const head = o.group && o.group !== lastGroup ? <div className="lb-group" key={`g-${o.group}`}>{o.group}</div> : null;
        lastGroup = o.group;
        const idx = o.disabled ? -1 : ++i;
        return (
          <div key={o.value} style={{ display: "contents" }}>
            {head}
            <div role="option" aria-selected={o.value === value} aria-disabled={o.disabled} data-i={idx}
                 className={`lb-opt${idx === active ? " active" : ""}`}
                 onMouseEnter={() => idx >= 0 && setActive(idx)}
                 onClick={() => !o.disabled && onPick(o.value)}>
              <span>{o.label}</span>
              {o.note && <span className="lb-note">{o.note}</span>}
              {o.value === value && <svg className="tick" viewBox="0 0 12 12" aria-hidden><path d="M2.5 6.2l2.3 2.3 4.7-5" /></svg>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------- popover + dialog
export function Popover({ anchor, onClose, children, matchWidth, placement = "below", width, maxHeight = 360 }: {
  anchor: HTMLElement | null; onClose: () => void; children: ReactNode; matchWidth?: boolean; placement?: "below" | "above";
  /** Expected width, so the popover stays inside the window; maxHeight caps its height. */
  width?: number; maxHeight?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ left: number; top: number; width?: number; maxH: number } | null>(null);
  useLayoutEffect(() => {
    if (!anchor) return;
    const place = () => {
      const r = anchor.getBoundingClientRect();
      const vh = window.innerHeight;
      const below = vh - r.bottom - 12, above = r.top - 12;
      const goUp = placement === "above" || (below < 220 && above > below);
      setPos({ left: Math.max(8, Math.min(r.left, window.innerWidth - (width ?? (matchWidth ? r.width : 280)) - 8)),
        top: goUp ? -1 : r.bottom + 6, width: matchWidth ? r.width : undefined, maxH: Math.min(maxHeight, goUp ? above : below) });
      if (goUp) requestAnimationFrame(() => {
        const h = ref.current?.offsetHeight ?? 0;
        setPos((p) => (p ? { ...p, top: r.top - h - 6 } : p));
      });
    };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [anchor, matchWidth, placement, width, maxHeight]);
  useEffect(() => {
    const down = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node) && !anchor?.contains(e.target as Node)) onClose();
    };
    const key = (e: globalThis.KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    document.addEventListener("mousedown", down);
    document.addEventListener("keydown", key, true);
    return () => { document.removeEventListener("mousedown", down); document.removeEventListener("keydown", key, true); };
  }, [anchor, onClose]);
  if (!pos) return null;
  return createPortal(
    <div ref={ref} className="popover" style={{ left: pos.left, top: pos.top < 0 ? -9999 : pos.top, minWidth: pos.width, maxHeight: pos.maxH }}>
      {children}
    </div>,
    overlayRoot(),
  );
}

/** A dialog over the workspace. The workspace behind it stays mounted and keeps its state. */
export function Dialog({ title, onClose, children, footer, wide, className }: {
  title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean; className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const prev = useRef<Element | null>(null);
  const openedAt = useRef(performance.now());
  useEffect(() => {
    prev.current = document.activeElement;
    (ref.current?.querySelector<HTMLElement>("[data-autofocus]") ?? ref.current?.querySelector<HTMLElement>(".dialog-body button, .dialog-body input, .dialog-foot button"))?.focus();
    const key = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape" || document.querySelector(".popover")) return;
      const dialogs = document.querySelectorAll(".dialog");
      if (dialogs[dialogs.length - 1] !== ref.current) return;   // only the topmost dialog closes
      e.stopPropagation();
      onClose();
    };
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("keydown", key);
      (prev.current as HTMLElement | null)?.focus?.();
    };
  }, [onClose]);
  return createPortal(
    // the second click of the double-click that opened a dialog must not close it again
    <div className="dialog-scrim" onMouseDown={(e) => { if (e.target === e.currentTarget && performance.now() - openedAt.current > 450) onClose(); }}>
      <div ref={ref} className={`dialog glass-strong${wide ? " wide" : ""}${className ? " " + className : ""}`}
           role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : undefined}>
        <header className="dialog-head">
          <h2>{title}</h2>
          <IconButton label={t("Close")} onClick={onClose}><path d="M4 4l8 8M12 4l-8 8" /></IconButton>
        </header>
        <div className="dialog-body">{children}</div>
        {footer && <footer className="dialog-foot">{footer}</footer>}
      </div>
    </div>,
    overlayRoot(),
  );
}

export function IconButton({ label, onClick, children, active, disabled, className }: {
  label: string; onClick: () => void; children: ReactNode; active?: boolean; disabled?: boolean; className?: string;
}) {
  return (
    <button type="button" className={`icon-btn${active ? " active" : ""}${className ? " " + className : ""}`}
            aria-label={label} data-tip={label} disabled={disabled} onClick={onClick}>
      <svg viewBox="0 0 16 16" aria-hidden>{children}</svg>
    </button>
  );
}

/** A small "?" that explains something on hover or focus. */
export function Info({ tip }: { tip: string }) {
  return <span className="info" tabIndex={0} role="note" aria-label={tip} data-tip={tip}>?</span>;
}

// ---------------------------------------------------------------- tooltips
/**
 * One tooltip for the whole app: any element with data-tip shows it after a short pause, positioned in the overlay
 * layer so scrolling panels never clip it.
 */
export function TooltipLayer() {
  const [tip, setTip] = useState<{ text: string; x: number; y: number; below: boolean } | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const show = useCallback((el: HTMLElement) => {
    const text = el.getAttribute("data-tip");
    if (!text) return;
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      if (!el.isConnected) return;
      const r = el.getBoundingClientRect();
      const below = r.top < 70;
      setTip({ text, x: Math.min(window.innerWidth - 150, Math.max(150, r.left + r.width / 2)), y: below ? r.bottom + 8 : r.top - 8, below });
    }, 450);
  }, []);
  const hide = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    setTip(null);
  }, []);
  useEffect(() => {
    const over = (e: Event) => {
      const el = (e.target as HTMLElement)?.closest?.("[data-tip]") as HTMLElement | null;
      if (el) show(el); else hide();
    };
    // keyboard focus shows tips too; focus that comes from a mouse click doesn't
    const focus = (e: FocusEvent) => {
      const tmp = e.target as HTMLElement;
      if (tmp?.matches?.(":focus-visible")) over(e); else hide();
    };
    document.addEventListener("mouseover", over);
    document.addEventListener("focusin", focus);
    document.addEventListener("mousedown", hide);
    document.addEventListener("keydown", hide);
    document.addEventListener("scroll", hide, true);
    return () => {
      document.removeEventListener("mouseover", over);
      document.removeEventListener("focusin", focus);
      document.removeEventListener("mousedown", hide);
      document.removeEventListener("keydown", hide);
      document.removeEventListener("scroll", hide, true);
    };
  }, [show, hide]);
  if (!tip) return null;
  return createPortal(
    <div className={`tooltip${tip.below ? " below" : ""}`} role="tooltip" style={{ left: tip.x, top: tip.y }}>{tip.text}</div>,
    overlayRoot(),
  );
}

// ---------------------------------------------------------------- section
/**
 * A group of related settings. Collapsed, it shows a one-line summary of the current values, so nothing important is
 * hidden; open it (click the title, or double-click the summary) to adjust.
 */
export function Section({ title, summary, open, onToggle, action, children, tip, id }: {
  title: string; summary?: ReactNode; open: boolean; onToggle: () => void; action?: ReactNode; children: ReactNode;
  tip?: string; id?: string;
}) {
  return (
    <section className={`section${open ? " open" : ""}`} id={id}>
      <div className="section-head">
        <button type="button" className="section-title" aria-expanded={open} onClick={onToggle}
                data-tip={tip ?? (open ? undefined : t("Click to adjust"))}>
          <svg className="chev" viewBox="0 0 12 12" aria-hidden><path d="M4.5 3l3 3-3 3" /></svg>
          <span>{title}</span>
        </button>
        {action}
      </div>
      {!open && summary && (
        <div className="section-summary" onDoubleClick={onToggle} data-tip={t("Double-click to adjust")}>{summary}</div>
      )}
      {open && <div className="section-body">{children}</div>}
    </section>
  );
}

/**
 * An empty list or a failed load, said once and calmly: what's missing or what went wrong, why it matters in a
 * sentence, and the one thing to do about it.
 */
export function EmptyState({ title, children, action, tone = "empty" }: {
  title: string; children?: ReactNode; action?: ReactNode; tone?: "empty" | "error";
}) {
  return (
    <div className={`empty-state ${tone}`} role={tone === "error" ? "alert" : undefined}>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action && <div className="es-action">{action}</div>}
    </div>
  );
}
