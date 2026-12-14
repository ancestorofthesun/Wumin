import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { PresetInfo } from "@contracts/engine-api";
import { EngineRequestError } from "../../engine/client";
import { fmtBytes } from "../../engine/downloads";
import { useEngine } from "../../engine/EngineContext";
import { toRequests } from "../../workspace/draft";
import { useWorkspace } from "../../workspace/WorkspaceContext";
import { Dialog, Popover, Segmented } from "../controls";

import { t, tp } from "../../i18n";

export type InstallItem = { versionId: string; name: string; bytes?: number };

/**
 * Installs LoRAs from Civitai after the user confirms (name, size), through the normal download manager.
 * `onDone` gets the installed profile ids once every file is in.
 */
export function InstallButton({ items, label, onDone, small }: {
  items: InstallItem[]; label?: string; onDone?: (profileIds: string[]) => void; small?: boolean;
}) {
  const { client, downloads } = useEngine();
  const w = useWorkspace();
  const [asking, setAsking] = useState(false);
  const [ids, setIds] = useState<string[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useSyncExternalStore(downloads.subscribe, downloads.getVersion);
  const jobs = ids ? downloads.list().filter((d) => ids.includes(d.id)) : [];
  const total = items.reduce((n, x) => n + (x.bytes ?? 0), 0);
  const done = ids !== null && jobs.length === ids.length && jobs.every((j) => j.state === "completed");
  const failed = jobs.find((j) => j.state === "failed");
  useEffect(() => {
    if (!done) return;
    void w.reloadCatalog().then(() => onDone?.(jobs.map((j) => j.result?.profile_id ?? "").filter(Boolean)));
    setIds(null);
  }, [done]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = async () => {
    setAsking(false);
    setErr(null);
    try {
      const started = [];
      for (const it of items) {
        const d = await client!.startDownload({ source: "civitai", version_id: it.versionId });
        downloads.apply(d);
        started.push(d.id);
      }
      setIds(started);
    } catch (e) {
      setErr(e instanceof EngineRequestError ? e.friendly : String(e));
    }
  };
  if (ids && !done) {
    const got = jobs.reduce((n, j) => n + j.bytes_done, 0), want = jobs.reduce((n, j) => n + j.total, 0) || 1;
    return <span className="hint">{failed ? t("Download failed: {v}", { v: failed.error?.message ?? "" }) : t("Installing… {v} %", { v: Math.round((100 * got) / want) })}</span>;
  }
  return (
    <>
      <button className={`btn${small ? " small" : ""}`} onClick={() => setAsking(true)}>
        {label ?? (total ? t("Install ({v})", { v: fmtBytes(total) }) : t("Install"))}
      </button>
      {err && <span className="inline-error">{err}</span>}
      {asking && (
        <Dialog title={t("Install from Civitai?")} onClose={() => setAsking(false)}
                footer={<><div className="spacer" /><button className="btn quiet" onClick={() => setAsking(false)}>{t("Cancel")}</button>
                  <button className="btn primary" onClick={() => void start()}>{t("Download and install")}</button></>}>
          <ul className="install-list">
            {items.map((x) => <li key={x.versionId}><b>{x.name}</b>{x.bytes ? <span className="hint"> {fmtBytes(x.bytes)}</span> : null}</li>)}
          </ul>
          <p className="hint">{t("Goes into Forge's LoRA folder and is checked against Civitai's checksum. Some creators only allow signed-in downloads: add your Civitai key in Settings if Wumin asks for it.")}</p>
        </Dialog>
      )}
    </>
  );
}

/** Families of style presets for the current model: one entry per family, its variants inside. */
export function useStyleFamilies() {
  const { catalog, arch } = useWorkspace();
  return useMemo(() => {
    const fams = new Map<string, PresetInfo[]>();
    for (const p of catalog?.presets ?? []) {
      if (!p.style || (arch && p.architecture && p.architecture !== arch.id)) continue;
      const k = p.style.family;
      fams.set(k, [...(fams.get(k) ?? []), p]);
    }
    return fams;
  }, [catalog, arch]);
}

/** The chosen style: example picture, what it does, its variants, and an install offer for missing LoRAs. */
export function StyleCard() {
  const w = useWorkspace();
  const { client } = useEngine();
  const fams = useStyleFamilies();
  const p = w.catalog?.presets.find((x) => x.id === w.draft.preset);
  const st = p?.style;
  if (!p || !st) return null;
  const variants = fams.get(st.family) ?? [p];
  const missing = st.missing ?? [];
  return (
    <div className="style-card">
      {st.has_example && client && <img src={client.presetExampleUrl(p.id)} alt={t("Example of {family_name}", { family_name: st.family_name })} />}
      <div className="style-body">
        <b>{st.family_name}</b>
        <p className="hint">{st.summary}</p>
        {variants.length > 1 && (
          <Segmented<string> label={t("Variant")} value={p.id} onChange={(id) => void w.choosePreset(id)}
                             options={variants.map((v) => ({ value: v.id, label: v.style?.variant ?? v.name ?? v.id }))} />
        )}
        {missing.length > 0 && (
          <div className="style-missing">
            <span className="inline-error">{tp(missing.length, "Needs a LoRA that isn't installed.", "Needs {n} LoRAs that aren't installed.")}</span>
            {missing.every((m) => m.civitai_version_id)
              ? <InstallButton small items={missing.map((m) => ({ versionId: String(m.civitai_version_id), name: m.name ?? m.lora, bytes: m.bytes }))}
                               onDone={() => void w.choosePreset(p.id)} />
              : <span className="hint">{t("One of them isn't on Civitai; add the file to Forge's LoRA folder.")}</span>}
          </div>
        )}
      </div>
    </div>
  );
}

const slug = (s: string) => s.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 50);

/**
 * Create your own style preset from what's set up now (model family, LoRAs and weights), plus activation tags,
 * sampling, instructions for the prompt assistant and an example picture. "Try it" makes one image with exactly
 * these settings first. Saved styles behave like the curated ones.
 */
export function StyleCreator({ onClose }: { onClose: () => void }) {
  const w = useWorkspace();
  const { client } = useEngine();
  const d = w.draft;
  const [name, setName] = useState("");
  const [summary, setSummary] = useState("");
  const [tags, setTags] = useState("");
  const [llm, setLlm] = useState("");
  const [sampler, setSampler] = useState(d.sampler);
  const [scheduler, setScheduler] = useState(d.scheduler);
  const [steps, setSteps] = useState(d.steps);
  const [cfg, setCfg] = useState(d.cfg);
  const [example, setExample] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const id = slug(name) ? `my-${slug(name)}` : "";
  const loras = d.loras.filter((l) => l.enabled).map((l) => ({ id: l.id, weight: l.weight }));
  const positive = tags.split(",").map((tmp) => tmp.trim()).filter(Boolean).slice(0, 24);
  const settings: Record<string, unknown> = { sampler, scheduler, steps, cfg_scale: cfg, loras, positive_extra: positive };
  if (w.arch?.has_shift && d.shift !== null) settings.shift = d.shift;
  const opts = w.catalog?.forge_options;
  const test = async () => {
    if (!client || !d.prompt.trim()) { setErr(t("Write a description in Create first; it's used for the test picture.")); return; }
    setErr(null);
    setTesting(true);
    const [req] = toRequests({ ...d, batch: 1, sampler, scheduler, steps, cfg }, w.arch);
    const ok = await w.runJob({ kind: "generate", ...req, overrides: { ...req.overrides, positive_extra: positive } }, w.shown ?? "");
    setTesting(false);
    if (ok) w.toast(t("Test picture started. When it's done, pick it below as the example."), "ok");
  };
  const save = async () => {
    if (!client || !id) return;
    try {
      await client.savePreset(id, { name: name.trim(), description: summary.trim(), architecture: w.arch?.id ?? "anima", settings,
                                    style: { summary: summary.trim(), llm: llm.trim(), example_history_id: example } });
      await w.reloadCatalog();
      await w.choosePreset(id);
      w.toast(t("Saved style “{v}”.", { v: name.trim() }), "ok");
      onClose();
    } catch (e) {
      setErr(e instanceof EngineRequestError ? (e.code === "config_error" ? t("A preset with that name already exists. Choose another name.") : e.friendly) : String(e));
    }
  };
  const num = (v: string, lo: number, hi: number) => Math.min(hi, Math.max(lo, Number(v) || lo));
  return (
    <Dialog title={t("Create a style preset")} onClose={onClose} wide
            footer={<><button className="btn" disabled={testing} onClick={() => void test()}>{testing ? t("Starting…") : t("Try it")}</button>
              <div className="spacer" /><button className="btn quiet" onClick={onClose}>{t("Cancel")}</button>
              <button className="btn primary" disabled={!id} onClick={() => void save()}>{t("Save style")}</button></>}>
      <div className="char-form">
        <label className="field"><span className="label">{t("Name")}</span>
          <input className="input" value={name} maxLength={60} data-autofocus placeholder={t("Ink portraits")} onChange={(e) => setName(e.target.value)} /></label>
        <div className="field"><span className="label">{t("Model family")}</span><span className="hint">{w.arch?.display_name ?? w.arch?.id ?? "–"} {t("(the style only shows with this family)")}</span></div>
        <label className="field wide"><span className="label">{t("Description")}</span>
          <input className="input" value={summary} maxLength={300} placeholder={t("What the style looks like, in a sentence")} onChange={(e) => setSummary(e.target.value)} /></label>
        <div className="field wide"><span className="label">{t("LoRAs and weights")}</span>
          <span className="hint">{loras.length ? loras.map((l) => `${w.catalog?.loras.find((x) => x.id === l.id)?.display_name ?? l.id} ${l.weight}`).join(", ")
            : t("None. Add LoRAs in the LoRAs panel first; the ones that are on are saved.")}</span></div>
        <label className="field wide"><span className="label">{t("Activation tags")}</span>
          <input className="input" value={tags} maxLength={400} placeholder={t("trigger words, separated by commas")} onChange={(e) => setTags(e.target.value)} /></label>
        <label className="field"><span className="label">{t("Sampler")}</span>
          <select className="input" value={sampler} onChange={(e) => setSampler(e.target.value)}>
            {[...new Set([sampler, ...(opts?.samplers ?? [])])].map((x) => <option key={x}>{x}</option>)}</select></label>
        <label className="field"><span className="label">{t("Scheduler")}</span>
          <select className="input" value={scheduler} onChange={(e) => setScheduler(e.target.value)}>
            {[...new Set([scheduler, ...(opts?.schedulers ?? [])])].map((x) => <option key={x}>{x}</option>)}</select></label>
        <label className="field"><span className="label">{t("Steps")}</span>
          <input className="input" type="number" min={1} max={150} value={steps} onChange={(e) => setSteps(num(e.target.value, 1, 150))} /></label>
        <label className="field"><span className="label">{t("CFG")}</span>
          <input className="input" type="number" min={1} max={30} step={0.5} value={cfg} onChange={(e) => setCfg(num(e.target.value, 1, 30))} /></label>
        <label className="field wide"><span className="label">{t("Instructions for the prompt assistant")}</span>
          <textarea className="textarea small" value={llm} maxLength={800} placeholder={t("How prompts for this style should be written: medium, lighting, what to avoid")}
                    onChange={(e) => setLlm(e.target.value)} /></label>
        <div className="field wide"><span className="label">{t("Example picture")}</span>
          <div className="example-pick">
            {w.recent.slice(0, 8).map((h) => (
              <button key={h.id} className={`pick${example === h.id ? " on" : ""}`} aria-pressed={example === h.id}
                      onClick={() => setExample(example === h.id ? null : h.id)}>
                {client && <img src={client.imageUrl(h.id)} alt="" />}
              </button>
            ))}
          </div>
          <span className="hint">{t("Pick one of your recent pictures, for example the one \"Try it\" makes.")}</span></div>
      </div>
      {err && <p className="inline-error">{err}</p>}
    </Dialog>
  );
}

const NO_STYLE_ICON = <svg viewBox="0 0 24 24" aria-hidden><rect x="4" y="4" width="16" height="16" rx="3" /><path d="M4 15l4.5-4.5 4 4 2.5-2.5L20 17" /></svg>;

/** What the current preset looks like, for the picker button: the style's example picture and name, or the plain preset. */
export function useCurrentStyle() {
  const w = useWorkspace();
  const { client } = useEngine();
  const p = w.catalog?.presets.find((x) => x.id === w.draft.preset);
  const img = (p?.style?.has_example || p?.has_example) && client ? client.presetExampleUrl(p.id) : null;
  const name = p?.style ? p.style.family_name : (p?.name ?? t("No preset"));
  const variant = p?.style && p.style.variant ? p.style.variant : null;
  return { preset: p, img, name, variant, isStyle: !!p?.style };
}

/**
 * Choosing a style: a gallery of the styles made for the selected model, each with its example picture, then your own
 * styles, then plain setting presets. Picking one sets everything it needs; the picture size stays yours.
 */
export function StylePicker({ compact = false, onCreate, openSignal = 0 }: {
  compact?: boolean; onCreate?: () => void; openSignal?: number;
}) {
  const w = useWorkspace();
  const { client } = useEngine();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const btn = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (openSignal && btn.current) { btn.current.scrollIntoView({ block: "nearest" }); setAnchor(btn.current); } }, [openSignal]);
  const cur = useCurrentStyle();
  const presets = (w.catalog?.presets ?? []).filter((p) => !p.architecture || !w.arch || p.architecture === w.arch.id);
  const fams = new Map<string, PresetInfo[]>();
  for (const p of presets) if (p.style) fams.set(p.style.family, [...(fams.get(p.style.family) ?? []), p]);
  const firstOf = [...fams.values()].map((v) => v.find((x) => x.id === w.draft.preset) ?? v[0]);
  const curated = firstOf.filter((p) => p.source !== "user");
  const mine = firstOf.filter((p) => p.source === "user");
  const plain = presets.filter((p) => !p.style);
  const choose = (id: string) => { setAnchor(null); void w.choosePreset(id); };
  const curFam = cur.preset?.style?.family;
  const item = (p: PresetInfo) => (
    <button key={p.id} role="option" aria-selected={p.style?.family === curFam} className="sg-item" onClick={() => choose(p.id)}
            data-tip={p.style?.summary}>
      <span className="sg-img">{(p.style?.has_example || p.has_example) && client ? <img src={client.presetExampleUrl(p.id)} alt="" loading="lazy" /> : NO_STYLE_ICON}</span>
      <span>{p.style?.family_name ?? p.name}</span>
      {(p.style?.missing.length ?? 0) > 0 && <small>{t("Needs install")}</small>}
    </button>
  );
  return (
    <>
      {compact ? (
        <button ref={btn} type="button" className="pick-chip" aria-haspopup="listbox" aria-expanded={!!anchor}
                onClick={(e) => setAnchor(anchor ? null : e.currentTarget)} data-tour="style" data-tip={t("The style of the picture")}>
          {cur.img ? <img src={cur.img} alt="" /> : <span className="noimg" />}
          <span>{cur.isStyle ? `${cur.name}${cur.variant ? ` · ${cur.variant}` : ""}` : t("Pick a style")}</span>
        </button>
      ) : (
        <button ref={btn} type="button" className="style-pick" aria-haspopup="listbox" aria-expanded={!!anchor}
                onClick={(e) => setAnchor(anchor ? null : e.currentTarget)} data-tour="style">
          {cur.img ? <img src={cur.img} alt="" /> : <span className="noimg">{NO_STYLE_ICON}</span>}
          <span className="sp-text">
            <small>{t("Style")}</small>
            <b>{cur.name}{cur.variant ? ` · ${cur.variant}` : ""}</b>
            <small>{cur.isStyle ? t("Change style") : t("Plain model look. Pick a style")}</small>
          </span>
          <svg className="chev" viewBox="0 0 12 12" aria-hidden><path d="M3 4.5l3 3 3-3" /></svg>
        </button>
      )}
      {anchor && (
        <Popover anchor={anchor} onClose={() => setAnchor(null)} width={540} maxHeight={600}>
          <div className="style-gallery" role="listbox" aria-label={t("Styles")}>
            {curated.length > 0 && <><h4>{w.arch?.display_name ? t("Styles for {model}", { model: w.arch.display_name }) : t("Styles for this model")}</h4><div className="sg-grid">{curated.map(item)}</div></>}
            {mine.length > 0 && <><h4>{t("Your styles")}</h4><div className="sg-grid">{mine.map(item)}</div></>}
            {curated.length === 0 && mine.length === 0 && <p className="hint">{t("No styles are made for this model yet. The presets below set the basics.")}</p>}
            {plain.length > 0 && (
              <>
                <h4>{t("Plain presets")}</h4>
                <div className="sg-grid plain">
                  {plain.map((p) => (
                    <button key={p.id} role="option" aria-selected={p.id === w.draft.preset} className="sg-item" onClick={() => choose(p.id)}
                            data-tip={p.description}>
                      <span className="sg-img">{p.has_example && client ? <img src={client.presetExampleUrl(p.id)} alt="" loading="lazy" /> : NO_STYLE_ICON}</span>
                      <span>{p.name ?? p.id}</span>{p.source === "user" && <small>{t("Yours")}</small>}
                    </button>
                  ))}
                </div>
              </>
            )}
            {onCreate && (
              <button className="btn small" style={{ alignSelf: "flex-start" }} onClick={() => { setAnchor(null); onCreate(); }}
                      data-tip={t("Save the current model, LoRAs, sampling and your own instructions as a style you can pick again")}>
                
                {t("Create your own style…")}
              </button>
            )}
          </div>
        </Popover>
      )}
    </>
  );
}
