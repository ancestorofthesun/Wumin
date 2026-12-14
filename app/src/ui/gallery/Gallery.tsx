import { useCallback, useEffect, useRef, useState } from "react";
import type { HistoryItem } from "@contracts/engine-api";
import { useEngine } from "../../engine/EngineContext";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { EmptyState, isTyping } from "../controls";
import { ImageInfo } from "./ImageInfo";

import { t } from "../../i18n";

const PAGE = 60;
export const KIND_TAG = (): Record<string, string> => ({ import: t("Imported"), upscale: t("Upscaled"), inpaint: t("Repainted"), img2img: t("From reference") });

/** Every image you've made: search, browse, open large, and take settings back into Create. */
export function Gallery({ visible }: { visible: boolean }) {
  const { client } = useEngine();
  const w = useWorkspace();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const grid = useRef<HTMLDivElement>(null);
  const gen = useRef(0);

  useEffect(() => {
    const tmp = setTimeout(() => setQuery(q.trim()), 250);
    return () => clearTimeout(tmp);
  }, [q]);

  const load = useCallback(async (reset: boolean) => {
    if (!client) return;
    const my = ++gen.current;
    setLoading(true);
    try {
      const page = await client.historyPage({ limit: PAGE, offset: reset ? 0 : items.length, q: query || undefined, status: "done" });
      if (my !== gen.current) return;
      setItems((cur) => (reset ? page.items : [...cur, ...page.items.filter((i) => !cur.some((c) => c.id === i.id))]));
      setTotal(page.total);
    } catch {
      /* keep what is shown */
    } finally {
      if (my === gen.current) setLoading(false);
    }
  }, [client, query, items.length]);

  // first open, a new search, or a new image saved: start from the top
  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => { if (visible) void loadRef.current(true); }, [visible, query, w.historyVersion, client]);

  // keep a selection that is visible: after a search the first match is selected
  useEffect(() => {
    if (items.length && !items.some((i) => i.id === selected)) setSelected(items[0].id);
  }, [items, selected]);

  useEffect(() => {
    const el = sentinel.current;
    if (!el || !visible) return;
    const io = new IntersectionObserver((es) => {
      if (es.some((e) => e.isIntersecting) && !loading && total !== null && items.length < total) void loadRef.current(false);
    }, { rootMargin: "400px" });
    io.observe(el);
    return () => io.disconnect();
  }, [visible, loading, total, items.length]);

  // Arrow keys move the selection; Enter opens it. Never while typing, and never under a dialog.
  useEffect(() => {
    if (!visible) return;
    const key = (e: KeyboardEvent) => {
      if (isTyping(e.target) || w.viewer || document.querySelector(".dialog")) return;
      const i = items.findIndex((x) => x.id === selected);
      if (i < 0) return;
      const cols = grid.current ? Math.max(1, Math.round(grid.current.clientWidth / 176)) : 4;
      const move = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: cols, ArrowUp: -cols }[e.key];
      if (move) {
        e.preventDefault();
        const n = Math.max(0, Math.min(items.length - 1, i + move));
        setSelected(items[n].id);
        grid.current?.querySelector<HTMLElement>(`[data-id="${items[n].id}"]`)?.scrollIntoView({ block: "nearest" });
      } else if (e.key === "Enter") {
        w.openViewer(items, i, true);
      } else if (e.key === "Delete") {
        w.askDelete(items[i].id);
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [visible, items, selected, w]);

  const sel = items.find((i) => i.id === selected) ?? null;
  return (
    <div className="gallery" hidden={!visible}>
      <section className="gallery-main glass">
        <header className="gallery-tools">
          <h2>{t("Gallery")}</h2>
          {total !== null && <span className="count">{total}</span>}
          <div className="spacer" />
          <input className="input search" placeholder={t("Search descriptions, prompts and LoRAs")} value={q}
                 onChange={(e) => setQ(e.target.value)} aria-label={t("Search images")} />
          <button className="btn small" onClick={() => w.openImport("gallery")}
                  data-tip={t("Bring a picture from your computer into Wumin (your file isn't changed)")}>{t("Import picture")}</button>
        </header>
        <div className="gallery-grid" ref={grid}>
          {items.map((h, i) => (
            <button key={h.id} data-id={h.id} className="tile" aria-current={h.id === selected}
                    onClick={() => setSelected(h.id)} onDoubleClick={() => w.openViewer(items, i, true)}
                    data-tip={t("Double-click to open large")}>
              {client && <img src={client.imageUrl(h.id)} alt={h.description ?? ""} loading="lazy" decoding="async" draggable={false} />}
              {h.kind && h.kind !== "generated" && <span className={`tile-tag k-${h.kind}`}>{KIND_TAG()[h.kind] ?? h.kind}</span>}
            </button>
          ))}
          <div ref={sentinel} className="sentinel" />
        </div>
        {!loading && items.length === 0 && (
          query ? <EmptyState title={t("No images match “{query}”", { query })}>{t("The search looks at descriptions, prompts and LoRA names.")}</EmptyState>
            : <EmptyState title={t("Your pictures will live here")} action={<button className="btn primary" onClick={() => w.setView("create")}>{t("Make a picture")}</button>}>
                
                {t("Every picture you make is kept here with everything needed to make it again: the description, style, LoRAs and settings.")}
              </EmptyState>
        )}
      </section>
      <aside className="gallery-side glass">
        {sel && client ? (
          <>
            <button className="side-preview" onClick={() => w.openViewer(items, items.indexOf(sel), false)}
                    data-tip={t("Open large")}>
              <img key={sel.id} src={client.imageUrl(sel.id)} alt={sel.description ?? ""} draggable={false} />
            </button>
            <div className="side-scroll"><ImageInfo id={sel.id} /></div>
          </>
        ) : (
          <p className="hint pad">{t("Select an image to see how it was made.")}</p>
        )}
      </aside>
    </div>
  );
}
