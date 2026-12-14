import { useEffect, useMemo, useRef, useState } from "react";
import { EngineRequestError } from "../../engine/client";
import { useEngine } from "../../engine/EngineContext";
import { aspectOf, MAX_BATCH, snap, toRequests, type Assist } from "../../workspace/draft";
import { CharactersSection } from "./Characters";
import { AdjustmentsSection } from "./Adjustments";
import { StyleCard, StyleCreator, StylePicker } from "./Styles";
import { CharacterHints } from "./CharacterHints";
import { useRecord } from "../gallery/ImageInfo";
import { useBatchProgress, useWorkspace } from "../../workspace/WorkspaceContext";
import { useSetup } from "../onboarding/SetupContext";
import { Check, Dialog, IconButton, Info, NumberSlider, Section, Segmented, Select, Switch, type SelectOption } from "../controls";

import { t } from "../../i18n";

const ASPECT_ORDER = ["1:1", "2:3", "3:4", "9:16", "3:2", "4:3", "16:9"];
const ASPECT_NAMES = (): Record<string, string> => ({
  "1:1": t("Square"), "2:3": t("Portrait"), "3:4": t("Portrait"), "9:16": t("Tall"), "3:2": t("Landscape"), "4:3": t("Landscape"), "16:9": t("Wide"),
});

type SectionId = "avoid" | "size" | "sampling" | "hires" | "characters" | "adjust";

/** The left column: everything that decides the next image, grouped so the important parts are always in view. */
export function CreatePanel() {
  const w = useWorkspace();
  const { draft, dispatch, catalog, arch } = w;
  const [open, setOpen] = useState<Record<SectionId, boolean>>({ avoid: false, size: false, sampling: false, hires: false,
    characters: false, adjust: false });
  const toggle = (s: SectionId) => setOpen((o) => ({ ...o, [s]: !o[s] }));
  const [savingPreset, setSavingPreset] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);

  const ranges = arch?.ranges ?? {};
  const r = (k: string, lo: number, hi: number): [number, number] => (ranges[k] ? [ranges[k][0], ranges[k][1]] : [lo, hi]);
  const [stepsLo, stepsHi] = r("steps", 1, 150);
  const [cfgLo, cfgHi] = r("cfg_scale", 1, 30);
  const [shiftLo, shiftHi] = r("shift", 0, 20);
  const [dimLo, dimHi] = r("width", 256, 2048);
  const mult = arch?.dimension_multiple ?? 64;
  const defaults = (arch?.defaults ?? {}) as Record<string, string | number>;

  const opts = catalog?.forge_options;
  const withCurrent = (list: string[], cur: string, rec: unknown): SelectOption[] => {
    const all = list.includes(cur) || !cur ? list : [cur, ...list];
    return all.map((x) => ({ value: x, label: x, note: x === rec ? t("Recommended") : undefined }));
  };
  const samplerOpts = withCurrent(opts?.samplers ?? [], draft.sampler, defaults.sampler);
  const schedulerOpts = withCurrent(opts?.schedulers ?? [], draft.scheduler, defaults.scheduler);
  const upscalerOpts = withCurrent(opts?.upscalers?.length ? ["Latent", ...opts.upscalers.filter((u) => u !== "None")] : ["Latent"],
    draft.hires.upscaler, "Latent");
  const listsNote = opts?.source === "none" ? t("More choices appear after the first image, once the image engine has started.") : null;

  const ckOpts: SelectOption[] = [
    ...(catalog?.checkpoints ?? []).map((c) => ({ value: c.id, label: c.display_name, note: c.installed === false ? t("Not installed") : undefined,
      disabled: c.installed === false })),
    ...(catalog?.unprofiled_checkpoints ?? []).map((f) => ({ value: `file:${f}`, label: f, note: t("Not set up yet"), disabled: true })),
  ];

  const setSize = (width: number, height: number) =>
    dispatch({ type: "set", patch: { width, height, aspect: aspectOf(width, height) } });
  const buckets = arch?.aspect_buckets ?? {};
  const refine = catalog?.refine;
  const setup = useSetup();
  const lastSeed = useMemo(() => w.recent.find((h) => h.id === w.shown)?.seed ?? w.recent[0]?.seed ?? null, [w.recent, w.shown]);

  // Arriving from Home ("Characters", "Styles"): open that part once.
  const [styleSignal, setStyleSignal] = useState(0);
  useEffect(() => {
    if (!w.createFocus) return;
    if (w.createFocus === "characters") setOpen((o) => ({ ...o, characters: true }));
    if (w.createFocus === "styles") setStyleSignal((n) => n + 1);
    w.focusCreate(null);
  }, [w.createFocus]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <aside className="create glass" aria-label={t("Create")}>
      <div className="create-scroll">
        <StylePicker onCreate={() => setSavingPreset(true)} openSignal={styleSignal} />
        <StyleCard />

        <div className="prompt-block">
          <label className="label" htmlFor="prompt">{t("Description")}</label>
          <textarea
            id="prompt" ref={area} className="textarea prompt" placeholder={t("Describe what you want generated")}
            value={draft.prompt} spellCheck data-tour="describe-create"
            onChange={(e) => dispatch({ type: "set", patch: { prompt: e.target.value } })}
            onKeyDown={(e) => {
              // Ctrl+Enter generates; only here, so typing never triggers app-wide shortcuts.
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
                e.preventDefault();
                e.stopPropagation();
                void w.generate();
              }
            }}
          />
          <CharacterHints />
          <div className="prompt-options">
            <button type="button" className={`toggle-chip${draft.dynamic ? " on" : ""}`} aria-pressed={draft.dynamic}
                    data-tip={t("Adds movement and a livelier pose and camera where your description allows it. A calm description stays calm.")}
                    onClick={() => dispatch({ type: "set", patch: { dynamic: !draft.dynamic } })}>
              <svg viewBox="0 0 16 16" aria-hidden><path d="M2 11c3-1 4-6 7-6 2 0 2 3 5 2M3 14c3-1 5-3 9-3" /></svg>
              
              {t("Dynamic")}
            </button>
            <div className="assist">
              <span className="label" data-tip={t("LM Studio can turn your description into a prompt written for this model.")}>{t("Assistant")}</span>
              <Segmented<Assist> label={t("Prompt assistant")} value={draft.assist}
                                 onChange={(a) => dispatch({ type: "set", patch: { assist: a } })}
                                 options={[
                                   { value: "auto", label: t("Auto"), tip: t("Use the assistant when LM Studio is available") },
                                   { value: "on", label: t("Always"), tip: t("Always use it; stop if LM Studio isn't available") },
                                   { value: "off", label: t("Off"), tip: t("Use your description exactly as written") },
                                 ]} />
            </div>
          </div>
        </div>

        <div className="field" data-tour="shape-create">
          <span className="label">{t("Shape")}{" "}<span className="hint">{draft.width} × {draft.height}</span></span>
          <div className="aspects" role="group" aria-label={t("Picture shape")}>
            {ASPECT_ORDER.filter((a) => buckets[a]).map((a) => {
              const [bw, bh] = buckets[a];
              const k = 22 / Math.max(bw, bh);
              return (
                <button key={a} type="button" className="aspect" aria-pressed={draft.aspect === a} data-tip={`${ASPECT_NAMES()[a]}, ${bw} × ${bh}`}
                        onClick={() => setSize(bw, bh)}>
                  <i style={{ width: bw * k, height: bh * k }} />
                  <span>{a}</span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="model-line" data-tour="model">
          <span>{t("Model")}</span>
          <Select label={t("Model")} value={draft.checkpoint ?? catalog?.checkpoints[0]?.id ?? null} options={ckOpts}
                  tip={t("The image model. Styles, LoRAs and settings adapt to it.")} onChange={(v) => void w.chooseCheckpoint(v)} />
        </div>

        <p className="create-group-label" data-tour="more-control" data-tour-span="4">{t("More control")}</p>
        <CharactersSection open={open.characters} onToggle={() => toggle("characters")} />
        <AdjustmentsSection open={open.adjust} onToggle={() => toggle("adjust")} />

        <Section title={t("Things to avoid")} open={open.avoid} onToggle={() => toggle("avoid")}
                 tip={t("The negative prompt, sent exactly as written")}
                 action={open.avoid && catalog && draft.negative !== catalog.default_negative
                   ? <button className="link" onClick={() => dispatch({ type: "set", patch: { negative: catalog.default_negative } })}
                             data-tip={t("Go back to the default from Settings")}>{t("Restore default")}</button>
                   : undefined}
                 summary={draft.negative.trim() ? <span className="sum-text">{draft.negative}</span> : <span className="sum-muted">{t("Nothing (empty negative prompt)")}</span>}>
          <textarea className="textarea small neg" placeholder={t("For example: worst quality, blurry, text")} value={draft.negative}
                    onChange={(e) => dispatch({ type: "set", patch: { negative: e.target.value, negativeInit: true } })} spellCheck={false} />
          <p className="hint">
            
            {t("Sent to the model exactly as you write it, weights like (blurry:1.2) included. The prompt assistant never changes it; things your description rules out (\"no hat\") are added after it and shown with the image.")}
            {catalog && draft.negative === catalog.default_negative && " " + t("This is your default (change it in Settings).")}
          </p>
        </Section>

        <Section title={t("Exact size")} open={open.size} onToggle={() => toggle("size")}
                 summary={<span className="chip-s">{draft.width} × {draft.height}</span>}>
          <div className="dims">
            <DimInput label={t("Width")} value={draft.width} lo={dimLo} hi={dimHi} mult={mult} onChange={(v) => setSize(v, draft.height)} />
            <IconButton label={t("Swap width and height")} onClick={() => setSize(draft.height, draft.width)}>
              <path d="M4 6h8l-2.5-2.5M12 10H4l2.5 2.5" />
            </IconButton>
            <DimInput label={t("Height")} value={draft.height} lo={dimLo} hi={dimHi} mult={mult} onChange={(v) => setSize(draft.width, v)} />
          </div>
          <p className="hint">{t("Sizes snap to multiples of {mult}. This model was trained around 1 megapixel.", { mult })}</p>
        </Section>

        <Section title={t("Sampling")} open={open.sampling} onToggle={() => toggle("sampling")}
                 tip={t("How the image is worked out: quality, prompt strength and randomness")}
                 action={open.sampling ? <button className="link" onClick={() => void w.resetSampling()}>{t("Reset")}</button> : undefined}
                 summary={<>
                   <span className="chip-s">{t("{steps} steps", { steps: draft.steps })}</span>
                   <span className="chip-s">{t("CFG {cfg}", { cfg: draft.cfg })}</span>
                   {draft.shift !== null && arch?.has_shift && <span className="chip-s">{t("Shift {shift}", { shift: draft.shift })}</span>}
                   <span className="chip-s">{draft.sampler}</span>
                   <span className="chip-s">{draft.scheduler}</span>
                   <span className="chip-s">{draft.seed < 0 ? t("Random seed") : t("Seed {v}", { v: draft.seed })}</span>
                 </>}>
          <NumberSlider label={t("Steps")} value={draft.steps} min={stepsLo} max={stepsHi} step={1} sliderMax={Math.min(stepsHi, 60)}
                        band={[Math.max(stepsLo, Number(defaults.steps ?? 30) - 6), Number(defaults.steps ?? 30) + 6]}
                        tip={t("More steps give more detail and take longer. Around 30 suits this model.")}
                        onChange={(v) => dispatch({ type: "set", patch: { steps: v } })} />
          <NumberSlider label={t("CFG scale")} value={draft.cfg} min={cfgLo} max={cfgHi} step={0.5} decimals={1}
                        band={[Math.max(cfgLo, Number(defaults.cfg_scale ?? 4.5) - 1), Number(defaults.cfg_scale ?? 4.5) + 1]}
                        tip={t("How closely the image follows the prompt. Too high looks harsh; too low drifts.")}
                        onChange={(v) => dispatch({ type: "set", patch: { cfg: v } })} />
          {arch?.has_shift && draft.shift !== null && (
            <NumberSlider label={t("Shift")} value={draft.shift} min={shiftLo} max={shiftHi} step={0.1} decimals={1}
                          tip={t("This model's balance between overall composition and fine detail.")}
                          onChange={(v) => dispatch({ type: "set", patch: { shift: v } })} />
          )}
          <div className="two">
            <div className="field">
              <span className="label">{t("Sampler")}{" "}<Info tip={t("The method that turns noise into an image. The recommended one suits this model.")} /></span>
              <Select label={t("Sampler")} value={draft.sampler} options={samplerOpts} onChange={(v) => dispatch({ type: "set", patch: { sampler: v } })} />
            </div>
            <div className="field">
              <span className="label">{t("Scheduler")}{" "}<Info tip={t("How the sampler spaces its steps.")} /></span>
              <Select label={t("Scheduler")} value={draft.scheduler} options={schedulerOpts} onChange={(v) => dispatch({ type: "set", patch: { scheduler: v } })} />
            </div>
          </div>
          {listsNote && <p className="hint">{listsNote}</p>}
          <SeedField seed={draft.seed} lastSeed={lastSeed} onChange={(s) => dispatch({ type: "set", patch: { seed: s } })} />
          <label className="inline-switch" data-tip={t("Adds the model's usual quality words (masterpiece, best quality…) to the prompt.")}>
            <Switch checked={draft.qualityTags} onChange={(v) => dispatch({ type: "set", patch: { qualityTags: v } })} label={t("Quality words")} />
            <span>{t("Add the model's quality words")}</span>
          </label>
        </Section>

        <Section title={t("Hires fix")} open={open.hires} onToggle={() => toggle("hires")}
                 tip={t("Renders a second, larger pass for sharper detail. Takes longer.")}
                 action={<Switch checked={draft.hires.enabled && !draft.reference} disabled={!!draft.reference}
                                 label={t("Hires fix on or off")} tip={draft.reference ? t("Not available with a reference image") : t("Hires fix on or off")}
                                 onChange={(v) => dispatch({ type: "hires", patch: { enabled: v } })} />}
                 summary={draft.hires.enabled && !draft.reference
                   ? <><span className="chip-s">{draft.hires.scale}×</span><span className="chip-s">{draft.hires.upscaler}</span>
                     <span className="chip-s">{Math.round(draft.width * draft.hires.scale)} × {Math.round(draft.height * draft.hires.scale)}</span></>
                   : <span className="sum-muted">{draft.reference ? t("Not used with a reference image") : t("Off")}</span>}>
          <NumberSlider label={t("Upscale by")} value={draft.hires.scale} min={1} max={4} sliderMax={2} step={0.05} decimals={2} suffix="×"
                        disabled={!draft.hires.enabled}
                        tip={t("The final image will be {v} × {v2}.", { v: Math.round(draft.width * draft.hires.scale), v2: Math.round(draft.height * draft.hires.scale) })}
                        onChange={(v) => dispatch({ type: "hires", patch: { scale: v } })} />
          <NumberSlider label={t("Change")} value={draft.hires.denoise} min={0} max={1} step={0.05} decimals={2} disabled={!draft.hires.enabled}
                        band={[0.25, 0.45]} tip={t("How much the second pass may change the image (denoising strength).")}
                        onChange={(v) => dispatch({ type: "hires", patch: { denoise: v } })} />
          <div className="two">
            <div className="field">
              <span className="label">{t("Upscaler")}</span>
              <Select label={t("Upscaler")} value={draft.hires.upscaler} options={upscalerOpts} disabled={!draft.hires.enabled}
                      onChange={(v) => dispatch({ type: "hires", patch: { upscaler: v } })} />
            </div>
            <NumberSlider compact label={t("Steps")} value={draft.hires.steps} min={0} max={150} sliderMax={40} step={1} disabled={!draft.hires.enabled}
                          tip={t("Steps for the second pass. 0 uses the same number as the first.")}
                          onChange={(v) => dispatch({ type: "hires", patch: { steps: v } })} />
          </div>
          {!draft.hires.enabled && <p className="hint">{t("Switch it on with the toggle above.")}</p>}
        </Section>

        <div className="card face-hands">
          <div className="card-head">
            <h3>{t("Face & Hands")}</h3>
            <Info tip={t("After the image is made, Wumin finds faces and hands and redraws just those areas at higher detail. Adds a few seconds each.")} />
          </div>
          {refine && !refine.available ? (
            <div className="hint-row">
              <p className="hint">{t("{reason} Face & Hands needs Forge's ADetailer extension and its detector models.", { reason: refine.reason })}</p>
              <button className="btn small" onClick={() => setup.openSetup("repair", "forge")}>{t("Add Face & Hands")}</button>
            </div>
          ) : (
            <div className="checks">
              <Check checked={draft.refine.faces} disabled={!refine?.faces} title={t("Improve faces")}
                     onChange={(v) => dispatch({ type: "refine", patch: { faces: v } })}>
                {refine?.faces ? t("Clearer eyes and features, especially on small faces.") : t("The face detector isn't installed.")}
              </Check>
              <Check checked={draft.refine.hands} disabled={!refine?.hands} title={t("Improve hands")}
                     onChange={(v) => dispatch({ type: "refine", patch: { hands: v } })}>
                {refine?.hands ? t("Fewer twisted or extra fingers. Works best on visible hands.") : t("The hand detector isn't installed.")}
              </Check>
            </div>
          )}
        </div>

        {draft.reference ? <ReferenceCard /> : (
          <button className="link start-from" onClick={() => w.openImport("reference")}
                  data-tip={t("Import a picture from your computer and make the next image from it")}>{t("Start from a picture on your computer…")}</button>
        )}
      </div>
      <GenerateBar />
      {savingPreset && <StyleCreator onClose={() => setSavingPreset(false)} />}
    </aside>
  );
}

function DimInput({ label, value, lo, hi, mult, onChange }: {
  label: string; value: number; lo: number; hi: number; mult: number; onChange: (v: number) => void;
}) {
  const [text, setText] = useState<string | null>(null);
  const commit = () => {
    if (text === null) return;
    const v = Number(text);
    if (Number.isFinite(v) && v > 0) onChange(snap(v, mult, lo, hi));
    setText(null);
  };
  return (
    <label className="dim">
      <span>{label}</span>
      <input className="num" inputMode="numeric" value={text ?? String(value)} aria-label={label}
             onFocus={(e) => e.target.select()} onChange={(e) => setText(e.target.value)} onBlur={commit}
             onKeyDown={(e) => {
               if (e.key === "Enter") (e.target as HTMLInputElement).blur();
               if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                 e.preventDefault();
                 onChange(snap(value + (e.key === "ArrowUp" ? mult : -mult), mult, lo, hi));
               }
             }} />
    </label>
  );
}

function SeedField({ seed, lastSeed, onChange }: { seed: number; lastSeed: number | null; onChange: (s: number) => void }) {
  const [text, setText] = useState<string | null>(null);
  const commit = () => {
    if (text === null) return;
    const tmp = text.trim();
    const v = Number(tmp);
    onChange(tmp === "" || tmp.toLowerCase() === "random" || v < 0 ? -1 : Number.isInteger(v) && v <= 2 ** 32 - 1 ? v : seed);
    setText(null);
  };
  return (
    <div className="field">
      <span className="label">{t("Seed")}{" "}<Info tip={t("The starting noise. The same seed and settings give the same image; Random gives a new one each time.")} /></span>
      <div className="seed">
        <input className="input" value={text ?? (seed < 0 ? "Random" : String(seed))} inputMode="numeric" aria-label={t("Seed")}
               onFocus={(e) => e.target.select()} onChange={(e) => setText(e.target.value)} onBlur={commit}
               onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
        <IconButton label={t("Random seed")} active={seed < 0} onClick={() => onChange(-1)}>
          <rect x="2.5" y="2.5" width="11" height="11" rx="2.5" /><circle cx="5.5" cy="5.5" r=".9" /><circle cx="10.5" cy="10.5" r=".9" /><circle cx="8" cy="8" r=".9" />
        </IconButton>
        <IconButton label={lastSeed !== null ? t("Use the seed of the image on screen ({lastSeed})", { lastSeed }) : t("No image yet")} disabled={lastSeed === null}
                    onClick={() => lastSeed !== null && onChange(lastSeed)}>
          <path d="M3 8a5 5 0 1 0 1.6-3.7M3 3v3h3" />
        </IconButton>
      </div>
    </div>
  );
}

function ReferenceCard() {
  const { draft, dispatch, openImport } = useWorkspace();
  const { client } = useEngine();
  const ref = draft.reference!;
  const { rec } = useRecord(ref.historyId);
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => { el.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [ref.historyId]);
  return (
    <div className="card reference" ref={el}>
      <div className="card-head">
        <h3>{t("Reference image")}</h3>
        <IconButton label={t("Stop using the reference")} onClick={() => dispatch({ type: "set", patch: { reference: null } })}>
          <path d="M4.5 4.5l7 7M11.5 4.5l-7 7" />
        </IconButton>
      </div>
      <div className="ref-body">
        {client && <img src={client.imageUrl(ref.historyId)} alt={t("Reference")} draggable={false} />}
        <NumberSlider label={t("How much to change")} value={ref.strength} min={0.05} max={1} step={0.05} decimals={2}
                      band={[0.4, 0.7]} tip={t("Low keeps the reference almost as it is; high uses it only as a loose guide.")}
                      onChange={(v) => dispatch({ type: "set", patch: { reference: { ...ref, strength: v } } })} />
      </div>
      <p className="hint">{rec?.kind === "import" ? t("Imported picture{v}. ", { v: rec.description ? ` “${rec.description}”` : "" }) : ""}
        
        {t("The new image starts from this one, at the reference's size.")}</p>
      <button className="link" onClick={() => openImport("reference")}>{t("Use a different picture from your computer…")}</button>
    </div>
  );
}

function GenerateBar() {
  const w = useWorkspace();
  const { client } = useEngine();
  const { active, index, total } = useBatchProgress();
  const { draft, dispatch } = w;
  const canGo = !!client && draft.prompt.trim().length > 0 && !w.submitting;
  const busyText = active ? (total > 1 ? t("Making {i} of {n}…", { i: index + 1, n: total }) : t("Creating…")) : null;
  const [preview, setPreview] = useState(false);
  return (
    <div className="generate-bar">
      {preview && <PromptPreview onClose={() => setPreview(false)} />}
      {w.submitError && (
        <div role="alert" className="gen-error">
          <div className="inline-error">{w.submitError.friendly}</div>
          <details className="details"><summary>{t("Show details")}</summary><pre>{w.submitError.technical}</pre></details>
        </div>
      )}
      <div className="gen-row">
        <div className="batch" data-tip={t("How many images to make. Each gets its own seed.")}>
          <button type="button" aria-label={t("Fewer images")} disabled={draft.batch <= 1}
                  onClick={() => dispatch({ type: "set", patch: { batch: draft.batch - 1 } })}>−</button>
          <span aria-live="polite" aria-label={`${draft.batch} ${draft.batch === 1 ? "image" : "images"}`}>{draft.batch}<small>{draft.batch === 1 ? " image" : " images"}</small></span>
          <button type="button" aria-label={t("More images")} disabled={draft.batch >= MAX_BATCH}
                  onClick={() => dispatch({ type: "set", patch: { batch: draft.batch + 1 } })}>+</button>
        </div>
        <button className="btn primary large generate" disabled={!canGo} onClick={() => void w.generate()} data-tour="generate"
                data-tip={draft.prompt.trim() ? t("Ctrl + Enter in the description also generates") : t("Describe what you want first")}>
          {w.submitting ? t("Starting…") : active ? t("Add to queue") : draft.batch > 1 ? t("Generate {n}", { n: draft.batch }) : t("Generate")}
        </button>
      </div>
      <div className="gen-sub">
        <button className="link" disabled={!canGo} onClick={() => setPreview(true)}
                data-tip={t("See the exact prompt this would send (characters, LoRAs and adjustments included), without generating")}>{t("Preview prompt")}</button>
        <span className="hint"><span className="kbd">{t("Ctrl")}</span> <span className="kbd">{t("Enter")}</span></span>
      </div>
      {busyText && <p className="hint center">{t("{busyText} New images join the queue.", { busyText })}</p>}
    </div>
  );
}


/** The exact prompt the current settings compile to. Deterministic: without the assistant's rewording (that needs
 * LM Studio and happens when you generate), everything else is exactly what would be sent. */
function PromptPreview({ onClose }: { onClose: () => void }) {
  const w = useWorkspace();
  const { client } = useEngine();
  const [res, setRes] = useState<Awaited<ReturnType<NonNullable<typeof client>["compilePreview"]>> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!client) return;
    const [req] = toRequests({ ...w.draft, batch: 1 }, w.arch);
    client.compilePreview({ ...req, assist: "off" }).then(setRes)
      .catch((e) => setErr(e instanceof EngineRequestError ? e.friendly : String(e)));
  }, [client]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Dialog title={t("Prompt preview")} onClose={onClose} wide footer={<><div className="spacer" /><button className="btn primary" onClick={onClose}>{t("Close")}</button></>}>
      {!res && !err && <p className="hint">{t("Putting the prompt together…")}</p>}
      {err && <p className="inline-error">{err}</p>}
      {res && (
        <>
          {w.draft.assist !== "off" && <p className="hint">{t("Shown without the prompt assistant: when you generate, LM Studio may reword your description. Characters, LoRAs and adjustments stay exactly as shown.")}</p>}
          <div className="field"><span className="label">{t("Prompt")}</span><pre className="prompt-pre">{res.compiled.positive}</pre></div>
          <div className="field"><span className="label">{t("Things to avoid")}</span><pre className="prompt-pre">{res.compiled.negative || "(empty)"}</pre></div>
          {[...res.lora_check.errors, ...res.lora_check.warnings].length > 0 && (
            <ul className="preview-warn">
              {res.lora_check.errors.map((x) => <li key={x} className="inline-error">{x}</li>)}
              {res.lora_check.warnings.map((x) => <li key={x}>{x}</li>)}
            </ul>
          )}
        </>
      )}
    </Dialog>
  );
}
