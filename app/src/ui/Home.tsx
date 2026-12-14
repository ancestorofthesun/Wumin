import { useEffect, useRef, useState } from "react";
import { useEngine } from "../engine/EngineContext";
import { aspectOf } from "../workspace/draft";
import { useWorkspace } from "../workspace/WorkspaceContext";
import { Popover } from "./controls";
import { StylePicker } from "./create/Styles";
import { Seal } from "./Mark";

import { t } from "../i18n";

const SHAPES = ["1:1", "2:3", "3:4", "9:16", "3:2", "4:3", "16:9"];
const SHAPE_NAMES = (): Record<string, string> => ({
  "1:1": t("Square"), "2:3": t("Portrait"), "3:4": t("Portrait"), "9:16": t("Tall"), "3:2": t("Landscape"), "4:3": t("Landscape"), "16:9": t("Wide"),
});

const ICON = {
  people: <><circle cx="9" cy="8" r="3.5" /><path d="M2.5 20c.8-3.4 3.4-5.5 6.5-5.5s5.7 2.1 6.5 5.5" /><path d="M16 4.8a3.5 3.5 0 0 1 0 6.4M18.5 14.8c1.5.9 2.6 2.7 3 5.2" /></>,
  styles: <><rect x="4" y="4" width="7" height="9" rx="1.5" /><rect x="13" y="4" width="7" height="6" rx="1.5" /><rect x="13" y="12" width="7" height="8" rx="1.5" /><rect x="4" y="15" width="7" height="5" rx="1.5" /></>,
  library: <><path d="M5 4h4v16H5zM10 4h4v16h-4z" /><path d="M15.5 5.2l3.8-1 4 15.4-3.8 1z" transform="translate(-2 0)" /></>,
  arrow: <path d="M5 12h14M13 6l6 6-6 6" />,
};
const Icon = ({ d }: { d: keyof typeof ICON }) => <svg viewBox="0 0 24 24" aria-hidden>{ICON[d]}</svg>;

/**
 * Home: a greeting, one place to start a picture, the latest pictures, and the ways into the rest of Wumin. Typing
 * here is the same draft as in Create, so nothing is lost by moving between them.
 */
export function Home({ visible }: { visible: boolean }) {
  const w = useWorkspace();
  const { client } = useEngine();
  const { draft, dispatch } = w;
  const [chars, setChars] = useState<number | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (!visible || !client) return;
    let live = true;
    client.characters().then((l) => live && setChars(l.length)).catch(() => {});
    return () => { live = false; };
  }, [visible, client]);
  useEffect(() => { if (visible) box.current?.focus({ preventScroll: true }); }, [visible]);

  const latest = w.recent.find((h) => h.image_path && h.status !== "failed") ?? null;
  const strip = w.recent.filter((h) => h.id !== latest?.id && h.image_path).slice(0, 5);
  const styles = new Set((w.catalog?.presets ?? []).filter((p) => p.style && (!p.architecture || p.architecture === w.arch?.id)).map((p) => p.style!.family)).size;
  const loras = (w.catalog?.loras ?? []).filter((l) => l.installed !== false).length;
  const canGo = !!client && draft.prompt.trim().length > 0 && !w.submitting;
  const go = () => { if (!canGo) return; w.setView("create"); void w.generate(); };
  const firstTime = w.recent.length === 0;
  // Before the first picture, the frame shows a real example: a style made for this model, made with Wumin.
  const forModel = (w.catalog?.presets ?? []).filter((p) => p.style?.has_example && (!p.architecture || p.architecture === w.arch?.id));
  const example = forModel.find((p) => p.id === w.draft.preset) ?? forModel.find((p) => p.source !== "user") ?? null;

  return (
    <section className="home view" hidden={!visible} aria-label={t("Home")}>
      <div className="home-inner">
        <div className="home-greet">
          <h1>{t("Hello")}</h1>
          <div className="rule" />
          <p className="sub">
            {firstTime
              ? t("Describe a picture, pick a style, and Wumin paints it here on your computer. Your first one is a sentence away.")
              : t("Describe a picture, pick a style, and Wumin paints it here on your computer.")}
          </p>
          <div className="composer" data-tour="describe">
            <label htmlFor="home-prompt" className="hint" style={{ position: "absolute", left: -9999 }}>{t("Description")}</label>
            <textarea id="home-prompt" ref={box} rows={3} placeholder={t("What would you like to see? For example: a lantern-lit tea house in the rain")}
                      value={draft.prompt} spellCheck
                      onChange={(e) => dispatch({ type: "set", patch: { prompt: e.target.value } })}
                      onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); go(); } }} />
            <div className="composer-row">
              <StylePicker compact />
              <ShapeChip />
              <button className="btn primary large" disabled={!canGo} onClick={go}
                      data-tip={draft.prompt.trim() ? t("Makes the picture and opens Create to watch it") : t("Describe what you'd like first")}>
                
                {t("Generate")}{" "}<svg viewBox="0 0 24 24" aria-hidden>{ICON.arrow}</svg>
              </button>
            </div>
          </div>
          <p className="home-keys"><span className="kbd">Ctrl</span><span className="kbd">Enter</span> {t("also generates.")}{" "}<button className="link" onClick={() => w.setView("create")}>{t("More controls are in Create.")}</button></p>
        </div>

        <figure className="home-hero">
          {latest && client ? (
            <>
              <button onClick={() => void w.openViewerById(latest.id)} aria-label={t("Open your latest picture")}>
                <img src={client.imageUrl(latest.id)} alt={latest.description ?? t("Your latest picture")} />
                <span className="stamp"><Seal size={22} /></span>
              </button>
              <figcaption>
                <span>{latest.description || t("Your latest picture")}</span>
                <span className="mono">{latest.width}×{latest.height}</span>
              </figcaption>
            </>
          ) : example && client ? (
            <>
              <button onClick={() => void w.choosePreset(example.id)} aria-label={t("Use the {family_name} style", { family_name: example.style!.family_name })}
                      data-tip={t("Use this style for your picture")}>
                <img src={client.presetExampleUrl(example.id)} alt={t("An example of the {family_name} style", { family_name: example.style!.family_name })} />
              </button>
              <figcaption>
                <span>{t("An example of the {family_name} style, made with Wumin", { family_name: example.style!.family_name })}</span>
                <button className="link" onClick={() => void w.choosePreset(example.id)}>{t("Use this style")}</button>
              </figcaption>
            </>
          ) : (
            <div className="first-frame">
              <div>
                <Seal size={32} color="var(--seal-faint)" />
                <p>{t("Your first picture will be framed here, with the seal on it once it's finished.")}</p>
              </div>
            </div>
          )}
        </figure>

        <section className="home-recent" aria-label={t("Recent pictures")}>
          <h2>{t("Recent pictures")}{" "}{w.recent.length > 0 && <button className="link" onClick={() => w.setView("gallery")}>{t("See all in Gallery")}</button>}</h2>
          <div className="home-strip">
            {strip.map((h) => (
              <button key={h.id} className="home-thumb" onClick={() => void w.openViewerById(h.id)}>
                <div className="frame">{client && <img src={client.imageUrl(h.id)} alt="" loading="lazy" />}</div>
                <span>{h.description || t("Untitled")}</span>
              </button>
            ))}
            {strip.length === 0 && (
              <p className="home-none">{latest ? t("Your next pictures will gather here.") : t("Pictures you make will gather here, newest first.")}</p>
            )}
            <nav className="places" aria-label={t("More of Wumin")}>
              <button onClick={() => w.focusCreate("characters")}><Icon d="people" />{t("Characters")}<span className="n">{chars ?? "–"}</span></button>
              <button onClick={() => w.focusCreate("styles")}><Icon d="styles" />{t("Styles")}<span className="n">{styles}</span></button>
              <button onClick={() => w.setView("library")}><Icon d="library" />{t("LoRAs and models")}<span className="n">{loras}</span></button>
            </nav>
          </div>
        </section>
      </div>
    </section>
  );
}

/** The picture's shape, as a small chip with a menu of shapes the model was trained on. */
function ShapeChip() {
  const { draft, dispatch, arch } = useWorkspace();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const buckets = arch?.aspect_buckets ?? {};
  const name = draft.aspect === "custom" ? t("Custom") : `${SHAPE_NAMES()[draft.aspect] ?? ""} ${draft.aspect}`;
  const k = (a: string) => { const [bw, bh] = buckets[a]; return 18 / Math.max(bw, bh); };
  return (
    <>
      <button type="button" className="pick-chip plain" aria-haspopup="listbox" aria-expanded={!!anchor} onClick={(e) => setAnchor(anchor ? null : e.currentTarget)}
              data-tour="shape" data-tip={`${draft.width} × ${draft.height}`}>
        <svg viewBox="0 0 24 24" aria-hidden><rect x="6" y="3" width="12" height="18" rx="2" /></svg><span>{name}</span>
      </button>
      {anchor && (
        <Popover anchor={anchor} onClose={() => setAnchor(null)} width={320}>
          <div className="aspects" role="listbox" aria-label={t("Picture shape")} style={{ width: 312, padding: 4 }}>
            {SHAPES.filter((a) => buckets[a]).map((a) => {
              const [bw, bh] = buckets[a];
              return (
                <button key={a} type="button" role="option" className="aspect" aria-pressed={draft.aspect === a} aria-selected={draft.aspect === a}
                        data-tip={`${SHAPE_NAMES()[a]}, ${bw} × ${bh}`}
                        onClick={() => { dispatch({ type: "set", patch: { width: bw, height: bh, aspect: aspectOf(bw, bh) } }); setAnchor(null); }}>
                  <i style={{ width: bw * k(a), height: bh * k(a) }} /><span>{a}</span>
                </button>
              );
            })}
          </div>
        </Popover>
      )}
    </>
  );
}
