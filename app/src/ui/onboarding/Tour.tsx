import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useEngine } from "../../engine/EngineContext";
import { overlayRoot } from "../controls";
import { useBatchProgress, useWorkspace, type View } from "../../workspace/WorkspaceContext";
import { useSetup } from "./SetupContext";

import { t } from "../../i18n";

/**
 * The first-picture tour: nine short steps that point at the real controls. Each step takes you to its screen, scrolls
 * the control into view and highlights it. Where a step asks for something (pick a style, write a description, choose
 * a shape, press Generate) it says so once you've done it, but it only ever moves on when you choose Next: nothing
 * you change in the app, and nothing Wumin changes by itself, advances the tour. The app stays usable underneath.
 */
interface TourStep {
  target: string;               // data-tour value
  view?: View;                  // the screen this step is about: Next (or Back) takes you there
  title: string;
  body: string;
  doThis?: string;              // what to try; the tour notes when it's done and still waits for Next
}

export const TOUR = (): TourStep[] => ([
  { target: "style", view: "create", title: t("Start with a style"),
    body: t("A style sets the look of the picture: the model, any LoRAs and the settings, tuned together. You can always change it."),
    doThis: t("Open the list and pick a style.") },
  { target: "describe-create", view: "create", title: t("Describe your picture"),
    body: t("Write it the way you'd tell a friend: who or what, where, the mood. The prompt assistant turns it into words the model understands."),
    doThis: t("Write a sentence, for example “a fox asleep under a paper lantern”.") },
  { target: "shape-create", view: "create", title: t("Choose a shape"),
    body: t("Square, portrait or landscape. Each shape uses a size the model was trained for, so pictures stay sharp."),
    doThis: t("Pick a shape.") },
  { target: "more-control", view: "create", title: t("Extra controls, when you want them"),
    body: t("Characters you've saved, adjustments like age or light, and things to avoid. Leave them closed until you need them: the style already covers the basics.") },
  { target: "generate", view: "create", title: t("Make the picture"),
    body: t("Wumin prepares the model, paints, then finishes. The line over the picture shows which part it's on. The first picture takes longest because the model has to load."),
    doThis: t("Press Generate (or Ctrl + Enter).") },
  { target: "nav-gallery", view: "gallery", title: t("Every picture is kept"),
    body: t("This is Gallery. It holds everything you've made, with exactly how each one was made. From here you can fix part of a picture, make it larger, or reuse its settings.") },
  { target: "library-tabs", view: "library", title: t("Models and LoRAs live in Library"),
    body: t("This is Library. LoRAs add a style, a character or a concept. Library lists what you have; Discover finds more on Civitai and installs them for you, checked and in the right folder.") },
  { target: "style", view: "create", title: t("Make a style your own"),
    body: t("When you've found settings you like, open the style list and choose “Create your own style…”. It keeps the model, LoRAs and settings together under your own name.") },
  { target: "settings", title: t("Settings"),
    body: t("Theme, what pictures may contain, how Wumin handles Forge and LM Studio, your accounts, and this tour, if you want it again.") },
]);

type Rect = { x: number; y: number; w: number; h: number };

function findTarget(name: string): Rect | null {
  const els = [...document.querySelectorAll<HTMLElement>(`[data-tour="${name}"]`)];
  const el = els.find((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
  if (!el) return null;
  let r = el.getBoundingClientRect();
  let x1 = r.left, y1 = r.top, x2 = r.right, y2 = r.bottom;
  const span = Number(el.dataset.tourSpan ?? 1);
  let sib = el.nextElementSibling as HTMLElement | null;
  for (let i = 1; i < span && sib; i++, sib = sib.nextElementSibling as HTMLElement | null) {
    r = sib.getBoundingClientRect();
    if (r.width && r.height) { x1 = Math.min(x1, r.left); y1 = Math.min(y1, r.top); x2 = Math.max(x2, r.right); y2 = Math.max(y2, r.bottom); }
  }
  return { x: x1, y: y1, w: x2 - x1, h: y2 - y1 };
}

export function Tour() {
  const s = useSetup();
  const step = s.tour;
  if (step === null || step < 0 || step >= TOUR().length) return null;
  return <TourCard index={step} />;
}

function TourCard({ index }: { index: number }) {
  const s = useSetup();
  const { client } = useEngine();
  const w = useWorkspace();
  const { active } = useBatchProgress();
  const st = TOUR()[index];
  const [rect, setRect] = useState<Rect | null>(null);
  const [quiet, setQuiet] = useState(false);
  const card = useRef<HTMLDivElement>(null);
  const [cardSize, setCardSize] = useState({ w: 340, h: 200 });

  const go = useCallback((n: number | null, how?: "done" | "skip") => {
    s.setTourStep(n);
    if (!client) return;
    if (how === "done") void client.tutorial({ completed_at: Date.now() / 1000, step: TOUR().length }).catch(() => {});
    else if (how === "skip") void client.tutorial({ dismissed_at: Date.now() / 1000, step: index }).catch(() => {});
    else if (n !== null) void client.tutorial({ step: n }).catch(() => {});
  }, [s, client, index]);
  const next = useCallback(() => (index + 1 < TOUR().length ? go(index + 1) : go(null, "done")), [index, go]);

  // go to the right place for this step: its screen, then its control scrolled into view (never while a dialog or
  // menu is open over the app, which would mean closing something the user is working in)
  useEffect(() => {
    if (document.querySelector(".dialog-scrim, .popover")) return;
    if (st.view && w.view !== st.view) w.setView(st.view);
    const tmp = setTimeout(() => {
      const el = [...document.querySelectorAll<HTMLElement>(`[data-tour="${st.target}"]`)]
        .find((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
      if (!el) return;
      const r = el.getBoundingClientRect();
      if (r.top < 0 || r.bottom > window.innerHeight) el.scrollIntoView({ block: "center", behavior: "smooth" });
    }, 120);
    return () => clearTimeout(tmp);
  }, [index]); // eslint-disable-line react-hooks/exhaustive-deps

  // follow the target as the layout changes; dim less while a menu or dialog is open over it
  useLayoutEffect(() => {
    let raf = 0;
    const tick = () => {
      setRect(findTarget(st.target));
      setQuiet(!!document.querySelector(".popover, .dialog-scrim, .viewer, .onboarding, .progress-card"));
      raf = window.setTimeout(tick, 200) as unknown as number;
    };
    tick();
    return () => clearTimeout(raf);
  }, [st.target]);
  useLayoutEffect(() => {
    if (card.current) setCardSize({ w: card.current.offsetWidth, h: card.current.offsetHeight });
  }, [index]);

  // notice when the step's action is done, but never move on by itself: only Next does that
  const snap = () => ({ preset: w.draft.preset, aspect: w.draft.aspect, prompt: w.draft.prompt, history: w.historyVersion,
    started: false });
  const start = useRef(snap());
  const [done, setDone] = useState(false);
  const [painting, setPainting] = useState(false);
  useEffect(() => { start.current = snap(); setDone(false); setPainting(false); },
    [index]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const b = start.current;
    if (index === 0 && w.draft.preset !== b.preset) setDone(true);
    // a description already there doesn't count: one written (or changed) now does
    if (index === 1 && w.draft.prompt !== b.prompt && w.draft.prompt.trim().length >= 12) setDone(true);
    if (index === 2 && w.draft.aspect !== b.aspect) setDone(true);
    if (index === 4) {
      if (active) { b.started = true; setPainting(true); }
      if (b.started && w.historyVersion !== b.history) { setPainting(false); setDone(true); }
    }
  }, [index, w.draft.preset, w.draft.prompt, w.draft.aspect, w.historyVersion, active]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !document.querySelector(".dialog-scrim, .popover")) go(null, "skip"); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go]);

  // where the card goes: beside the target if there's room, else below or above it
  const vw = window.innerWidth, vh = window.innerHeight, gap = 16, pad = 8;
  let left = vw - cardSize.w - 24, top = vh - cardSize.h - 24;
  if (rect) {
    if (rect.x + rect.w + gap + cardSize.w < vw - 12) left = rect.x + rect.w + gap;
    else if (rect.x - gap - cardSize.w > 12) left = rect.x - gap - cardSize.w;
    else left = Math.min(Math.max(12, rect.x), vw - cardSize.w - 12);
    const beside = left >= rect.x + rect.w || left + cardSize.w <= rect.x;
    if (beside) top = Math.min(Math.max(12, rect.y + rect.h / 2 - cardSize.h / 2), vh - cardSize.h - 12);
    else top = rect.y + rect.h + gap + cardSize.h < vh ? rect.y + rect.h + gap : Math.max(12, rect.y - gap - cardSize.h);
  }

  return createPortal(
    <div className={`tour${quiet ? " quiet" : ""}`}>
      {rect && <div className="tour-spot" style={{ left: rect.x - pad, top: rect.y - pad, width: rect.w + pad * 2, height: rect.h + pad * 2 }} />}
      <div ref={card} className="tour-card" role="dialog" aria-label={t("Tour, step {v} of {length}: {title}", { v: index + 1, length: TOUR().length, title: st.title })}
           style={{ left, top }} key={index}>
        <p className="tour-count">{t("{i} of {n}", { i: index + 1, n: TOUR().length })}</p>
        <h2>{st.title}</h2>
        <p>{st.body}</p>
        {st.doThis && !done && <p className="tour-do">{painting && index === 4 ? t("Painting… choose Next whenever you're ready, or wait to see the picture.") : st.doThis}</p>}
        {done && <p className="tour-do ok" role="status">{t("Done. Choose Next when you're ready.")}</p>}
        <div className="tour-actions">
          <button className="btn quiet small" onClick={() => go(null, "skip")}>{t("Leave the tour")}</button>
          <div className="spacer" />
          {index > 0 && <button className="btn small" onClick={() => go(index - 1)}>{t("Back")}</button>}
          {index + 1 === TOUR().length && <button className="btn small" onClick={() => { go(null, "done"); w.setSettingsOpen(true); }}>{t("Open Settings")}</button>}
          <button className={`btn primary small${done ? " pulse" : ""}`} onClick={next} data-autofocus>{index + 1 === TOUR().length ? t("Finish") : t("Next")}</button>
        </div>
      </div>
    </div>,
    overlayRoot(),
  );
}
