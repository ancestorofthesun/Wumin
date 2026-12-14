import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { ForgeInstallState, SetupStep, StarterFile, StarterModel } from "@contracts/engine-api";
import { useEngine } from "../../engine/EngineContext";
import { EngineRequestError } from "../../engine/client";
import { fmtBytes, fmtEta } from "../../engine/downloads";
import { Check } from "../controls";
import { useSetup } from "./SetupContext";

import { t, tp, useLanguage } from "../../i18n";
import { useWorkspace } from "../../workspace/WorkspaceContext";

const msg = (e: unknown) => (e instanceof EngineRequestError ? e.friendly : (e as Error)?.message ?? String(e));

/** Guide pictures whose callouts are drawn in each language (the app shown in them stays as it really is). */
const LOCALIZED_GUIDES = new Set(["civitai-security.jpg", "civitai-api-keys.jpg", "civitai-create-key.jpg",
                                  "lmstudio-search.jpg", "lmstudio-server.jpg"]);

export function guideSrc(img: string, lang: string): string {
  const name = img.split("/").pop() ?? "";
  return lang !== "en" && LOCALIZED_GUIDES.has(name) ? img.replace(/[^/]+$/, `${lang}/${name}`) : img;
}

function Guide({ n, title, children, img, alt }: { n: number; title: string; children?: ReactNode; img?: string; alt?: string }) {
  const lang = useLanguage();
  const [failed, setFailed] = useState<string[]>([]);
  const local = img ? guideSrc(img, lang) : undefined;
  // the language's own picture, then the English one, then nothing (never a broken image)
  const src = local && !failed.includes(local) ? local : img && !failed.includes(img) ? img : undefined;
  return (
    <li className="guide-step">
      <span className="guide-n" aria-hidden>{n}</span>
      <div className="guide-text">
        <b>{title}</b>
        {children}
        {src && (
          <figure className="guide-fig"><img src={src} alt={alt ?? title} loading="lazy" onError={() => setFailed((f) => [...f, src])} /></figure>
        )}
      </div>
    </li>
  );
}

function Explain({ children }: { children: ReactNode }) {
  return <p className="ob-explain">{children}</p>;
}

// ---- 1. Forge Neo ----------------------------------------------------------------------------------------------------
export function ForgeStep({ step, onDone }: { step: SetupStep; onDone: () => void }) {
  const { client } = useEngine();
  const s = useSetup();
  const inst = step.install;
  const installing = !!inst && inst.status !== "idle" && inst.status !== "done";
  const [other, setOther] = useState("");
  const [showOther, setShowOther] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const use = async (path: string) => {
    setBusy(true); setErr(null);
    try { s.setStatus(await client!.setupForgeUse(path)); onDone(); } catch (e) { setErr(msg(e)); } finally { setBusy(false); }
  };
  const others = (step.found ?? []).filter((f) => f.path !== step.path);
  return (
    <>
      <Explain>{t("Forge Neo is the free program that paints the pictures. Wumin starts and stops it in the background, so you never need to open it yourself. It needs an NVIDIA graphics card and about 20 GB of disk space.")}</Explain>
      {step.state === "ready" && (
        <div className="ob-card ok">
          <div><b>{t("Using Forge Neo")}{step.version ? ` ${step.version}` : ""}</b><p className="mono dim">{step.path}</p></div>
        </div>
      )}
      {step.state === "ready" && !installing && step.face_hands && !step.face_hands.available && <AddFaceHands />}
      {others.length > 0 && (
        <div className="ob-list">
          <p className="label">{step.state === "ready" ? t("Also found on this computer") : t("Found on this computer")}</p>
          {others.map((f) => (
            <div className="ob-card" key={f.path}>
              <div><b>{f.is_neo ? t("Forge Neo") : t("Forge (not Neo)")}{f.version ? ` ${f.version}` : ""}</b><p className="mono dim">{f.path}</p>
                {!f.set_up && <p className="hint">{t("Not started yet, so it hasn't set itself up.")}</p>}</div>
              {f.is_neo && f.set_up && <button className="btn small" disabled={busy} onClick={() => void use(f.path)}>{t("Use this one")}</button>}
            </div>
          ))}
        </div>
      )}
      {!installing && (
        <details className="ob-more" open={showOther} onToggle={(e) => setShowOther((e.target as HTMLDetailsElement).open)}>
          <summary>{step.state === "ready" ? t("Use Forge Neo from another folder") : t("I already have Forge Neo in another folder")}</summary>
          <div className="ob-row">
            <input className="input mono" value={other} onChange={(e) => setOther(e.target.value)} placeholder={"C:\\Wumin\\Forge-Neo"}
                   aria-label={t("Forge Neo folder")} spellCheck={false} />
            <button className="btn" disabled={!other.trim() || busy} onClick={() => void use(other.trim())}>{t("Use this folder")}</button>
          </div>
        </details>
      )}
      {err && <p className="inline-error" role="alert">{err}</p>}
      {step.state !== "ready" && !installing && <InstallForge defaultTarget={step.default_target ?? ""} />}
      {inst && (installing || inst.status === "done") && <InstallProgress inst={inst} />}
    </>
  );
}

/** A Forge Neo set up before Face & Hands was part of setup (or the user's own): add ADetailer and its detectors. */
function AddFaceHands() {
  const { client } = useEngine();
  const s = useSetup();
  const [err, setErr] = useState<string | null>(null);
  const start = async () => {
    setErr(null);
    try { await client!.forgeAddAdetailer(); void s.refresh(); } catch (e) { setErr(msg(e)); }
  };
  return (
    <div className="ob-card column install-card">
      <div><b>{t("Add Face & Hands")}</b>
        <p className="hint">{t("Face & Hands redraws faces and hands in more detail after each picture. It needs Forge's ADetailer extension and four small detector models (about 60 MB). Wumin installs them into this Forge, then starts Forge once to check it loads them.")}</p></div>
      {err && <p className="inline-error" role="alert">{err}</p>}
      <div><button className="btn primary" onClick={() => void start()}>{t("Add Face & Hands")}</button></div>
    </div>
  );
}

function InstallForge({ defaultTarget }: { defaultTarget: string }) {
  const { client } = useEngine();
  const s = useSetup();
  const [target, setTarget] = useState(defaultTarget);
  const [check, setCheck] = useState<ForgeInstallState["check"] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!client || !target.trim()) return;
    const tmp = setTimeout(() => { client.forgeInstall(target.trim()).then((r) => setCheck(r.check ?? null)).catch(() => setCheck(null)); }, 400);
    return () => clearTimeout(tmp);
  }, [client, target]);
  const start = async () => {
    setErr(null);
    try { await client!.forgeInstallStart(target.trim()); void s.refresh(); } catch (e) { setErr(msg(e)); }
  };
  return (
    <div className="ob-card column install-card">
      <div><b>{t("Install Forge Neo")}</b>
        <p className="hint">{t("Wumin downloads Forge Neo, sets up its own copy of Python 3.13, installs PyTorch, and adds Face & Hands (the ADetailer extension and its detector models). That's about 6–10 GB and usually takes 15–40 minutes. Nothing else on your computer is changed.")}</p></div>
      <label className="field"><span className="label">{t("Install into")}</span>
        <input className="input mono" value={target} onChange={(e) => setTarget(e.target.value)} spellCheck={false} /></label>
      {check && !check.ok && <p className="note">{check.why}</p>}
      {check?.ok && <p className="hint">{t("{size} free on that drive.", { size: fmtBytes(check.free_bytes) })}{check.resume ? " " + t("An unfinished install is here; Wumin continues it.") : ""}</p>}
      {err && <p className="inline-error" role="alert">{err}</p>}
      <div><button className="btn primary" disabled={!check?.ok} onClick={() => void start()}>
        {check?.resume ? t("Continue installing") : t("Install Forge Neo")}</button></div>
    </div>
  );
}

function useElapsed(since?: number, running?: boolean) {
  const [, tick] = useState(0);
  useEffect(() => { if (!running) return; const tmp = setInterval(() => tick((x) => x + 1), 1000); return () => clearInterval(tmp); }, [running]);
  if (!since) return "";
  const s = Math.max(0, Math.round(Date.now() / 1000 - since));
  return s < 60 ? `${s} s` : t("{m} min {s} s", { m: Math.floor(s / 60), s: s % 60 });
}

function InstallProgress({ inst }: { inst: ForgeInstallState }) {
  const { client } = useEngine();
  const s = useSetup();
  const running = inst.status === "running";
  const elapsed = useElapsed(inst.started, running);
  const resume = async () => {
    try {
      if (inst.only?.length) await client!.forgeAddAdetailer();
      else await client!.forgeInstallStart(inst.target!);
      void s.refresh();
    } catch { /* shown by refresh */ }
  };
  return (
    <div className={`ob-card column install-progress ${inst.status}`} aria-live="polite">
      <ol className="ob-phases">
        {inst.phases.map((p) => {
          const cur = running && inst.phase === p.id;
          return (
            <li key={p.id} className={p.done ? "done" : cur ? "current" : ""}>
              <span className="ph-mark">{p.done ? <svg viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" /></svg> : cur ? <i className="spin" /> : null}</span>
              {p.label}
            </li>
          );
        })}
      </ol>
      {running && <div className="bar indeterminate" role="progressbar" aria-label={t("Installing")}><i /></div>}
      {running && <p className="hint">{inst.message} {elapsed && `· ${elapsed}`}</p>}
      {running && inst.detail && <p className="mono dim ob-detail">{inst.detail}</p>}
      {inst.status === "done" && <p className="ok-text">{inst.only?.length
        ? t("Face & Hands is installed. Forge started once and loaded ADetailer; Wumin stopped it again until you need it.")
        : t("Forge Neo is installed, started once and answered. Wumin stopped it again until you need it.")}</p>}
      {["failed", "interrupted", "cancelled"].includes(inst.status) && (
        <div className="ob-problem" role="alert">
          <b>{inst.status === "interrupted" ? t("The install was interrupted") : inst.status === "cancelled" ? t("Install stopped") : t("The install didn't finish")}</b>
          <p>{inst.error ?? inst.message}</p>
          {inst.hint && <p className="hint">{inst.hint}</p>}
          {inst.log && <p className="mono dim ob-detail">{t("Log: {log}", { log: inst.log })}</p>}
        </div>
      )}
      <div className="ob-row">
        {running && <button className="btn quiet" onClick={() => void client?.forgeInstallCancel()}>{t("Stop installing")}</button>}
        {["failed", "interrupted", "cancelled"].includes(inst.status) && <button className="btn primary" onClick={() => void resume()}>{t("Continue where it stopped")}</button>}
      </div>
    </div>
  );
}

// ---- 2. LM Studio ----------------------------------------------------------------------------------------------------
// LM Studio has its own installer and terms, so Wumin can't install it silently: it guides each click with real
// screenshots (LM Studio 0.4.31, captured 14 December 2026) and notices by itself when LM Studio is there.
function FirstLaunchGuide({ from }: { from: number }) {
  return (
    <>
      <Guide n={from} title={t("In LM Studio, click Get Started, then Skip for now")} img="/guide/lmstudio-skip-model.jpg"
             alt={t("LM Studio's first-model screen with Skip for now marked")}>
        <p>{t("LM Studio offers to download a model of its own. Skip it: Wumin downloads the one that suits your computer in a later step.")}</p>
      </Guide>
      <Guide n={from + 1} title={t("Click Continue to LM Studio")} img="/guide/lmstudio-continue.jpg"
             alt={t("LM Studio's advanced settings screen with Continue to LM Studio marked")}>
        <p>{t("You can leave both settings as they are. Wumin starts LM Studio's server itself whenever it needs the assistant.")}</p>
      </Guide>
    </>
  );
}

export function LmStudioStep({ step }: { step: SetupStep }) {
  const { client } = useEngine();
  const s = useSetup();
  const [checking, setChecking] = useState(false);
  const check = async () => { setChecking(true); await s.refresh(true); setChecking(false); };
  const comeBack = (n: number) => (
    <Guide n={n} title={t("Come back here")}>
      <p>{t("Wumin notices LM Studio by itself.")}{" "}<span className="watching"><i className="spin" /> {" "}{t("Watching for LM Studio")}</span></p>
      <button className="btn small" disabled={checking} onClick={() => void check()}>{checking ? t("Checking…") : t("Check now")}</button>
    </Guide>
  );
  return (
    <>
      <Explain>{t("LM Studio runs Wumin's prompt assistant: a small language model that turns what you write into the words each image model understands best. It's free and runs on your computer. Without it, Wumin uses your description exactly as written.")}</Explain>
      {step.state === "ready" ? (
        <>
          <div className="ob-card ok"><div><b>{t("LM Studio is installed")}</b>
            {step.app_path && <p className="mono dim">{step.app_path}</p>}
            {!step.opened_once && <p className="hint">{t("Open LM Studio once so it can finish setting itself up.")}</p>}</div></div>
          {!step.opened_once && <ol className="guide"><FirstLaunchGuide from={1} /></ol>}
        </>
      ) : (
        <>
          <p className="hint">{t("LM Studio comes with its own installer and terms of use, so you install it yourself. It takes about two minutes; these pictures show every click.")}</p>
          <ol className="guide">
            <Guide n={1} title={t("Open LM Studio's download page")} img="/guide/lmstudio-download.jpg"
                   alt={t("LM Studio's download page with the classic LM Studio download button marked")}>
              <p>{t("The page starts with LM Studio Bionic, their newer agent app. Wumin needs the classic LM Studio: scroll down to “Download LM Studio for Windows”.")}</p>
              <button className="btn" onClick={() => void client?.setupOpen("lmstudio")}>{t("Open the download page")}</button>
            </Guide>
            <Guide n={2} title={t("Run the installer: I Agree, Only for me, Next, Install")} img="/guide/lmstudio-install.jpg"
                   alt={t("LM Studio's installer with Only for me and Next marked")}>
              <p>{t("Read and accept LM Studio's terms of use, choose “Only for me” (no administrator rights needed), then click Next and Install.")}</p>
            </Guide>
            <Guide n={3} title={t("Keep “Run LM Studio” ticked and click Finish")} img="/guide/lmstudio-finish.jpg"
                   alt={t("The last page of LM Studio's installer with Run LM Studio and Finish marked")} />
            <FirstLaunchGuide from={4} />
            {comeBack(6)}
          </ol>
        </>
      )}
    </>
  );
}

// ---- 3. Civitai --------------------------------------------------------------------------------------------------------
export function CivitaiStep({ step }: { step: SetupStep }) {
  const { client } = useEngine();
  const s = useSetup();
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [replace, setReplace] = useState(false);
  const save = async () => {
    if (!client) return;
    setBusy(true); setResult(null);
    try {
      if (key.trim()) await client.setCredential("civitai", key.trim());
      setKey("");
      const r = await client.setupCivitaiTest();
      s.setStatus(r.setup);
      setResult(r);
      if (r.ok) setReplace(false);
    } catch (e) {
      setResult({ ok: false, message: msg(e) });
    } finally {
      setBusy(false);
    }
  };
  const showForm = step.state !== "ready" || replace;
  return (
    <>
      <Explain>{t("Civitai is the community site where most anime models, LoRAs and styles are shared. A free account and its API key let Wumin download them for you, including the ones creators share only with signed-in people. The key stays in Windows' own credential store; Wumin never shows it again.")}</Explain>
      {step.state === "ready" && !replace && (
        <div className="ob-card ok"><div><b>{t("Key saved")}</b><p className="dim">{step.verified ? t("Ends in {hint}. Civitai accepted it.", { hint: step.hint ?? "…" }) : t("Ends in {hint}.", { hint: step.hint ?? "…" })}</p></div>
          <div className="ob-row">{!step.verified && <button className="btn small" disabled={busy} onClick={() => void save()}>{t("Check it works")}</button>}
            <button className="btn small quiet" onClick={() => setReplace(true)}>{t("Use a different key")}</button></div></div>
      )}
      {showForm && (
        <ol className="guide">
          <Guide n={1} title={t("Sign in to Civitai, or make a free account")} img="/guide/civitai-sign-in.jpg"
                 alt={t("Civitai's sign-in window: Discord, Google, GitHub, Reddit or email")}>
            <p>{t("Any of the sign-in choices works. Making an account is free.")}</p>
            <button className="btn" onClick={() => void client?.setupOpen("civitai_signup")}>{t("Open Civitai")}</button>
          </Guide>
          <Guide n={2} title={t("Open your account settings, then Security & Apps")} img="/guide/civitai-security.jpg"
                 alt={t("Civitai account settings with the Security & Apps card marked")}>
            <button className="btn" onClick={() => void client?.setupOpen("civitai_keys")}>{t("Open account settings")}</button>
          </Guide>
          <Guide n={3} title={t("Under API keys, choose Add API key")} img="/guide/civitai-api-keys.jpg"
                 alt={t("Civitai's API keys section with the Add API key button marked")} />
          <Guide n={4} title={t("Name it “Wumin” and save")} img="/guide/civitai-create-key.jpg"
                 alt={t("Civitai's Create API Key window with the name field and the Save button marked")}>
            <p>{t("Civitai shows the key once, right after saving. Copy it straight away.")}</p>
          </Guide>
          <Guide n={5} title={t("Paste it here")}>
            <div className="ob-row">
              <input className="input mono" type="password" autoComplete="off" spellCheck={false} value={key}
                     onChange={(e) => setKey(e.target.value)} placeholder={t("Paste your Civitai API key")} aria-label={t("Civitai API key")}
                     onKeyDown={(e) => { if (e.key === "Enter" && key.trim()) void save(); }} />
              <button className="btn primary" disabled={busy || !key.trim()} onClick={() => void save()}>{busy ? t("Checking…") : t("Save and check")}</button>
            </div>
          </Guide>
        </ol>
      )}
      {result && <p className={result.ok ? "ok-text" : "inline-error"} role="status">{result.message}</p>}
    </>
  );
}

// ---- 4. Starter models -----------------------------------------------------------------------------------------------
const EXAMPLES: Record<string, string> = { anima: "style-anima-flat-color", illustrious: "style-ill-botw" };

export function ModelsStep({ step }: { step: SetupStep }) {
  const { client } = useEngine();
  const s = useSetup();
  const w = useWorkspace();
  const models = useMemo(() => step.models ?? [], [step.models]);
  const complete = (m: StarterModel) => m.state === "installed" && m.styles.state === "installed";
  const [pick, setPick] = useState<Set<string>>(() => new Set(models.filter((m) => !complete(m)).map((m) => m.id)));
  const [withStyles, setWithStyles] = useState(true);
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState<{ started: number; skipped: string[]; problems: Array<{ file: string; message: string; reason?: string | null }> } | null>(null);
  const todo = (m: StarterModel) => [...m.files, ...(withStyles ? m.styles.files : [])].filter((f) => f.state === "missing" || f.state === "failed" || f.state === "paused");
  const toGet = models.filter((m) => pick.has(m.id) && todo(m).length > 0);
  const bytes = toGet.reduce((n, m) => n + todo(m).reduce((a, f) => a + f.approx_bytes, 0), 0);
  const go = async () => {
    setBusy(true); setReport(null);
    try {
      const r = await client!.setupModels(toGet.map((m) => m.id), withStyles);
      s.setStatus(r.setup);
      setReport({ started: r.started.length, skipped: r.skipped.map((x) => `${x.file}: ${x.why}`), problems: r.problems });
    } catch (e) {
      setReport({ started: 0, skipped: [], problems: [{ file: "", message: msg(e) }] });
    } finally {
      setBusy(false);
    }
  };
  if (step.state === "blocked") return <Explain>{step.summary}</Explain>;
  return (
    <>
      <Explain>{t("Image models are the painters: each has its own look and knowledge. Wumin's curated styles are tuned for these two. You can add more later from Library.")}</Explain>
      <div className="starter-grid">
        {models.map((m) => (
          <StarterCard key={m.id} m={m} checked={pick.has(m.id)} withStyles={withStyles}
                       onToggle={() => setPick((p) => { const n = new Set(p); if (n.has(m.id)) n.delete(m.id); else n.add(m.id); return n; })}
                       img={client ? client.presetExampleUrl(EXAMPLES[m.id]) : undefined} />
        ))}
      </div>
      <div className="ob-card column">
        <Check checked={withStyles} onChange={setWithStyles} title={t("Also download the LoRAs of the curated styles")}>
          <span className="hint">{t("The 11 curated styles and the plain defaults are already part of Wumin and ready to choose. Most styles also need a small style file (a LoRA) from Civitai; with this ticked, Wumin downloads them now with the model, so every style works straight away. You can also leave it and install a style's LoRA when you first pick it.")}</span>
        </Check>
      </div>
      {toGet.length > 0 && (
        <div className="ob-row">
          <button className="btn primary" disabled={busy} onClick={() => void go()}>
            {busy ? t("Starting…") : (toGet.length === 2 ? t("Download both (about {v})", { v: fmtBytes(bytes) })
              : toGet[0].state === "installed" ? t("Download the styles for {name} (about {v})", { name: toGet[0].label, v: fmtBytes(bytes) })
              : t("Download {name} (about {v})", { name: toGet[0].label, v: fmtBytes(bytes) }))}</button>
          <span className="hint">{t("Downloads resume if interrupted and are checked before they're installed.")}</span>
        </div>
      )}
      {models.some((m) => [m.state, m.styles.state].some((x) => x === "working" || x === "paused")) && (
        <p className="hint">{t("Downloads carry on in the background, also when you close setup. Their progress is in Library → Downloads.")}
          {" "}<button className="btn small quiet" onClick={() => { w.setView("library"); w.setLibraryTab("downloads"); s.closeSetup(); }}>{t("Show downloads")}</button></p>)}
      {report && (
        <div className="ob-report" role="status">
          {report.started > 0 && <p className="ok-text">{tp(report.started, "Started {n} download.", "Started {n} downloads.")}</p>}
          {report.skipped.map((x) => <p key={x} className="hint">{x}</p>)}
          {report.problems.map((p) => (
            <p key={p.file + p.message} className="inline-error">{p.file ? `${p.file}: ` : ""}{p.message}
              {p.reason === "auth_required" || p.reason === "auth_failed" ? " " + t("Add your Civitai key in the Civitai step, then try again.") : ""}</p>
          ))}
        </div>
      )}
    </>
  );
}

function StarterCard({ m, checked, onToggle, img, withStyles }: { m: StarterModel; checked: boolean; onToggle: () => void; img?: string; withStyles: boolean }) {
  const installed = m.state === "installed" && (!withStyles || m.styles.state === "installed");
  const total = [...m.files, ...(withStyles ? m.styles.files : [])].filter((f) => f.state !== "installed").reduce((a, f) => a + f.approx_bytes, 0);
  const styleDone = m.styles.files.filter((f) => f.state === "installed").length;
  return (
    <div className={`starter-card ${m.state}`}>
      {img && <img src={img} alt="" className="starter-img" loading="lazy" />}
      <div className="starter-body">
        <div className="starter-top">
          <b>{m.label}</b>
          {installed ? <span className="tag ok">{t("Installed")}</span>
            : <Check checked={checked} onChange={onToggle} title={t("Download {v}", { v: m.label })}><span className="hint">{t("About {v}", { v: fmtBytes(total) })}</span></Check>}
        </div>
        <p className="hint">{m.summary}</p>
        <ul className="starter-files">{m.files.map((f) => <FileRow key={f.id} f={f} />)}</ul>
        {m.styles.files.length > 0 && (
          <details className="starter-styles">
            <summary>{t("Style LoRAs: {done} of {n} installed", { done: styleDone, n: m.styles.files.length })}</summary>
            <ul className="starter-files">{m.styles.files.map((f) => <FileRow key={f.id} f={{ ...f, label: (f.uses ?? []).map((u) => t(u)).join(", ") || f.label }} />)}</ul>
          </details>
        )}
      </div>
    </div>
  );
}

const FILE_STATE = (): Record<StarterFile["state"], string> => ({
  installed: t("Installed"), missing: t("Not downloaded"), queued: t("Waiting"), downloading: t("Downloading"), verifying: t("Checking"),
  installing: t("Installing"), paused: t("Paused"), failed: t("Failed"),
});

function FileRow({ f }: { f: StarterFile }) {
  const j = f.job;
  const pct = j && j.total ? Math.min(100, (j.bytes_done / j.total) * 100) : null;
  return (
    <li className={`starter-file ${f.state}`}>
      <span className="sf-name">{f.label}</span>
      <span className="sf-state">{FILE_STATE()[f.state]}{f.state === "downloading" && j ? " · " + t("{done} of {total}", { done: fmtBytes(j.bytes_done), total: fmtBytes(j.total) }) + (j.eta_s ? ` · ${fmtEta(j.eta_s)}` : "") : ""}</span>
      {j && ["downloading", "verifying", "installing", "paused"].includes(f.state) && (
        <div className="bar" role="progressbar" aria-valuenow={pct ?? undefined}>
          <i style={{ width: `${pct ?? 0}%` }} className={f.state === "verifying" || f.state === "installing" ? "indeterminate" : ""} /></div>)}
      {f.state === "failed" && j?.error && <span className="inline-error">{j.error.message}</span>}
    </li>
  );
}

// ---- 5. Assistant model ---------------------------------------------------------------------------------------------
export function AssistantModelStep({ step }: { step: SetupStep }) {
  const { client } = useEngine();
  const s = useSetup();
  const r = step.recommendation;
  const [choice, setChoice] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const job = step.job;
  if (step.state === "blocked") return <Explain>{t("{summary} Without it, Wumin uses your descriptions exactly as written.", { summary: step.summary })}</Explain>;
  if (!r) return null;
  const options = [r.choice, ...r.alternatives];
  const sel = options.find((o) => o.key === (choice ?? r.choice.key)) ?? r.choice;
  const running = job?.status === "running";
  const download = async () => { setErr(null); try { await client!.assistantDownload(sel.key); void s.refresh(); } catch (e) { setErr(msg(e)); } };
  const use = async (key: string) => { setErr(null); try { s.setStatus(await client!.assistantUse(key)); } catch (e) { setErr(msg(e)); } };
  return (
    <>
      <Explain>{t("The prompt assistant is a small language model that runs inside LM Studio. Wumin chose one that suits this computer.")}</Explain>
      {(step.installed?.length ?? 0) > 0 && (
        <div className="ob-list">
          <p className="label">{t("Already in LM Studio")}</p>
          {step.installed!.map((k) => (
            <div className="ob-card" key={k}><div><b className="mono">{k}</b></div>
              {step.model === k ? <span className="tag ok">{t("Wumin uses this")}</span> : <button className="btn small" onClick={() => void use(k)}>{t("Use this one")}</button>}</div>
          ))}
        </div>
      )}
      <div className="ob-card column">
        <p className="label">{t("Suggested for this computer")}
          {r.hardware.vram_gib != null && <span className="dim"> · {r.hardware.ram_gib != null ? t("{vram} GB graphics memory, {ram} GB system memory", { vram: r.hardware.vram_gib, ram: Math.round(r.hardware.ram_gib) }) : t("{vram} GB graphics memory", { vram: r.hardware.vram_gib })}</span>}</p>
        <div className="radio-cards" role="radiogroup" aria-label={t("Assistant model")}>
          {options.map((o) => (
            <button key={o.key} className="radio-card" role="radio" aria-checked={sel.key === o.key} onClick={() => setChoice(o.key)} disabled={running}>
              <b>{o.key === r.choice.key ? t("{v} (suggested)", { v: o.label }) : o.label}</b>
              <span>{o.summary}</span><span>{t("About {v}", { v: fmtBytes(o.approx_bytes) })}</span>
            </button>
          ))}
        </div>
        <p className="hint">{r.why}</p>
        {!running && !(step.installed ?? []).some((k) => k === sel.key || k.endsWith("/" + sel.key)) && (
          <div className="ob-row"><button className="btn primary" onClick={() => void download()}>
            {job?.status === "failed" ? t("Try again") : t("Download {v}", { v: sel.label })}</button>
            <span className="hint">{t("Straight from Hugging Face into LM Studio's model folder, then checked.")}</span></div>
        )}
        {running && job && (
          <div className="dl-progress" aria-live="polite">
            <div className="bar" role="progressbar"><i style={{ width: `${job.total ? Math.min(100, ((job.bytes ?? 0) / job.total) * 100) : 0}%` }} /></div>
            <span className="hint">{job.label}: {t("{done} of {total}", { done: fmtBytes(job.bytes), total: fmtBytes(job.total) })}{job.rate_bps ? ` · ${fmtBytes(job.rate_bps)}/s` : ""}</span>
          </div>
        )}
        {job?.status === "done" && <p className="ok-text">{t("{label} is downloaded and checked.", { label: job.label })}</p>}
        <details className="ob-more">
          <summary>{t("Prefer to download it in LM Studio yourself?")}</summary>
          <ol className="guide">
            <Guide n={1} title={t("In LM Studio, open Model Search and search for {model}", { model: sel.repo.split("/")[1]?.replace("-GGUF", "") ?? sel.label })}
                   img="/guide/lmstudio-search.jpg" alt={t("LM Studio's Model Search with the search box, the Q4_K_M option and Download marked")}>
              <p>{t("Pick the {quant} download option, then click Download. Wumin finds the model by itself and lists it above under “Already in LM Studio”.", { quant: sel.quant })}</p>
            </Guide>
          </ol>
        </details>
        {job?.status === "failed" && <p className="inline-error" role="alert">{job.message}</p>}
        {err && <p className="inline-error" role="alert">{err}</p>}
      </div>
    </>
  );
}

// ---- 6. Connect ----------------------------------------------------------------------------------------------------------
export function ConnectStep({ step }: { step: SetupStep }) {
  const { client } = useEngine();
  const s = useSetup();
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<{ ok: boolean; text: string; hint?: string } | null>(null);
  const once = useRef(false);
  const run = async () => {
    setBusy(true); setRes(null);
    try {
      const r = await client!.assistantServer();
      s.setStatus(r.setup);
      const tmp = r.test;
      setRes(tmp.ok ? { ok: true, text: (r.started ? t("Started LM Studio's server.") : t("LM Studio's server is running.")) + " " + (tmp.model
        ? (tmp.loaded ? t("Loaded {model} and unloaded it again: it works.", { model: tmp.model }) : t("{model} is already loaded and answering.", { model: tmp.model }))
        : t("It needs a text model (previous step).")) } : { ok: false, text: tmp.message ?? t("The model didn't load.") });
    } catch (e) {
      const d = (e as EngineRequestError).details as { hint?: string } | undefined;
      setRes({ ok: false, text: msg(e), hint: d?.hint });
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => { if (step.state === "missing" && !once.current) { once.current = true; } }, [step.state]);
  if (step.state === "blocked" && step.summary.includes(t("Install"))) return <Explain>{step.summary}</Explain>;
  return (
    <>
      <Explain>{t("LM Studio runs a small server that only this computer can reach. Wumin starts it when it needs the assistant, and stops it again when you close Wumin (unless you started it yourself). Here it checks that everything works together.")}</Explain>
      <div className="ob-row">
        <button className="btn primary" disabled={busy} onClick={() => void run()}>{busy ? t("Starting and checking…") : step.state === "ready" ? t("Check again") : t("Start and check")}</button>
        {busy && <span className="hint">{t("Loading the model can take a few seconds.")}</span>}
      </div>
      <details className="ob-more">
        <summary>{t("Where is this in LM Studio?")}</summary>
        <ol className="guide">
          <Guide n={1} title={t("Model Server, then the Status switch")} img="/guide/lmstudio-server.jpg"
                 alt={t("LM Studio's Model Server page with the server switch marked")}>
            <p>{t("Wumin flips this switch for you. If you start the server here yourself, Wumin leaves it running when you close Wumin.")}</p>
          </Guide>
        </ol>
      </details>
      {res && (
        <div className={res.ok ? "ob-card ok" : "ob-problem"} role="status">
          <div><b>{res.ok ? t("Connected") : t("Not connected yet")}</b><p>{res.text}</p>{res.hint && <p className="hint">{res.hint}</p>}</div>
        </div>
      )}
    </>
  );
}
