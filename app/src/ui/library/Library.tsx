import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { Download, Library as LibraryData, LibraryCheckpoint, LoraInfo } from "@contracts/engine-api";
import { EngineRequestError } from "../../engine/client";
import { ACTIVE_STATES, fmtBytes, fmtEta } from "../../engine/downloads";
import { useEngine } from "../../engine/EngineContext";
import { loraCompat } from "../../workspace/draft";
import { useWorkspace, type LibraryTab } from "../../workspace/WorkspaceContext";
import { Dialog, EmptyState, Segmented } from "../controls";
import { CATEGORIES, category, LoraSwatch } from "../loras/LoraSwatch";
import { Discover } from "./Discover";

import { t } from "../../i18n";

/**
 * Your models and LoRAs, finding new ones, and what's downloading. Everything here comes from Wumin's engine,
 * which reads Forge's folders; nobody has to know where those folders are.
 */
export function LibraryView({ visible }: { visible: boolean }) {
  const w = useWorkspace();
  const { downloads } = useEngine();
  useSyncExternalStore(downloads.subscribe, downloads.getVersion);
  const active = downloads.active().length;
  return (
    <div className="library" hidden={!visible}>
      <header className="library-head">
        <h1>{t("Library")}</h1>
        <span data-tour="library-tabs"><Segmented<LibraryTab> label={t("Library section")} value={w.libraryTab} onChange={w.setLibraryTab}
          options={[{ value: "models", label: t("Models") }, { value: "loras", label: "LoRAs" },
            { value: "discover", label: t("Discover"), tip: t("Find models and LoRAs on Civitai and Hugging Face") },
            { value: "downloads", label: active ? t("Downloads ({n})", { n: active }) : t("Downloads") }]} /></span>
        <p className="hint lib-drop-hint">{t("Drop model or LoRA files anywhere on this window to install them.")}</p>
      </header>
      <div className="library-body">
        {visible && w.libraryTab === "models" && <Models />}
        {visible && w.libraryTab === "loras" && <Loras />}
        <div hidden={w.libraryTab !== "discover"} className="library-pane"><Discover visible={visible && w.libraryTab === "discover"} /></div>
        {visible && w.libraryTab === "downloads" && <Downloads />}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------------- file actions
type FileKind = "checkpoint" | "lora";
type DeleteTarget = { kind: FileKind; file: string; name: string; bytes: number | null; inUse: boolean };

/** Show in folder and Delete for one installed model or LoRA file. Delete asks first (DeleteFileDialog). */
function FileActions({ kind, file, name, bytes, inUse, onDelete }: {
  kind: FileKind; file: string; name: string; bytes: number | null; inUse: boolean; onDelete: (d: DeleteTarget) => void;
}) {
  const { client } = useEngine();
  const w = useWorkspace();
  const reveal = async () => {
    if (!client) return;
    try {
      await client.revealLibraryFile(kind, file);
    } catch (e) {
      w.toast(e instanceof EngineRequestError ? e.friendly : String(e), "bad");
    }
  };
  return (
    <>
      <button className="btn small quiet" onClick={() => void reveal()} data-tip={t("Open the folder that holds this file")}>{t("Show in folder")}</button>
      <button className="btn small quiet danger-text" onClick={() => onDelete({ kind, file, name, bytes, inUse })}
              data-tip={t("Delete this file from your computer (asks first)")}>{t("Delete")}</button>
    </>
  );
}

function DeleteFileDialog({ target, onClose, onDeleted }: { target: DeleteTarget; onClose: () => void; onDeleted: () => Promise<void> | void }) {
  const { client } = useEngine();
  const w = useWorkspace();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const del = async () => {
    if (!client) return;
    setBusy(true);
    setErr(null);
    try {
      await client.deleteLibraryFile(target.kind, target.file);
      await onDeleted();
      w.toast(t("{name} deleted.", { name: target.name }), "ok");
      onClose();
    } catch (e) {
      setErr(e instanceof EngineRequestError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog title={target.kind === "lora" ? t("Delete this LoRA?") : t("Delete this model?")} onClose={onClose}
      footer={<>
        <button className="btn quiet" onClick={onClose} data-autofocus>{t("Keep it")}</button>
        <button className="btn danger" disabled={busy} onClick={() => void del()}>{busy ? t("Deleting…") : t("Delete")}</button>
      </>}>
      <p>{t("This deletes {file} ({size}) from Forge's folder on your computer. It can't be undone, but you can download it again.",
            { file: target.file, size: fmtBytes(target.bytes) })}</p>
      {target.inUse && <p className="note">{target.kind === "lora"
        ? t("It's in your LoRAs in Create. Wumin takes it out of there.")
        : t("It's the model selected in Create. Choose another model there afterwards.")}</p>}
      {err && <p className="inline-error">{err}</p>}
    </Dialog>
  );
}

// ---------------------------------------------------------------------------------------------------- models
function useLibrary() {
  const { client, onSide } = useEngine();
  const [lib, setLib] = useState<LibraryData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = useCallback(async () => {
    if (!client) return;
    try {
      setLib(await client.library());
      setErr(null);
    } catch (e) {
      setErr(e instanceof EngineRequestError ? e.friendly : String(e));
    }
  }, [client]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => onSide((ev) => { if (ev.type === "library_changed") void load(); }), [onSide, load]);
  return { lib, err, load };
}

const STATUS = (): Record<LibraryCheckpoint["status"], string> => ({
  ready: t("Ready"), needs_identify: t("Not identified yet"), unsupported: t("Not supported yet"), missing: t("File missing"),
  missing_parts: t("Missing parts"),
});

function Models() {
  const { client } = useEngine();
  const w = useWorkspace();
  const { lib, err, load } = useLibrary();
  const [busy, setBusy] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<DeleteTarget | null>(null);
  const selected = w.draft.checkpoint ?? w.catalog?.checkpoints[0]?.id ?? null;

  const refresh = async () => {
    if (!client) return;
    setBusy("refresh");
    try {
      const r = await client.refreshLibrary();
      await load();
      await w.reloadCatalog();
      w.toast(r.forge_refresh_waiting ? t("Lists refreshed. Forge rescans its folders after the current image.") : t("Lists refreshed."), "ok");
    } catch (e) {
      w.toast(e instanceof EngineRequestError ? e.friendly : String(e), "bad");
    } finally {
      setBusy(null);
    }
  };
  const identify = async (m: LibraryCheckpoint) => {
    if (!client) return;
    setBusy(m.file);
    try {
      await client.identify("checkpoint", m.file);
      await load();
      await w.reloadCatalog();
      w.toast(t("{display_name} is identified.", { display_name: m.display_name }), "ok");
    } catch (e) {
      w.toast(e instanceof EngineRequestError ? e.friendly : String(e), "bad");
    } finally {
      setBusy(null);
    }
  };
  const use = (m: LibraryCheckpoint) => {
    if (!m.id) return;
    void w.chooseCheckpoint(m.id);
    w.setView("create");
  };

  if (err) return <p className="inline-error pad">{err}</p>;
  if (!lib) return <div className="info-loading" aria-busy="true" />;
  const hw = lib.hardware;
  return (
    <div className="library-pane lib-models" data-drop-kind="checkpoint">
      <div className="lib-toolbar">
        <h2>{t("Image models")}</h2>
        <span className="count">{lib.checkpoints.filter((c) => c.status !== "missing").length}</span>
        <div className="spacer" />
        {hw.gpu && <span className="hint">{t("{gpu}, {v} graphics memory, {v2} system memory", { gpu: hw.gpu, v: fmtBytes(hw.vram_bytes), v2: fmtBytes(hw.ram_bytes) })}</span>}
        <button className="btn small" disabled={busy === "refresh"} onClick={() => void refresh()}
                data-tip={t("Read Forge's folders again (for files you added yourself)")}>{busy === "refresh" ? t("Refreshing…") : t("Refresh")}</button>
        <button className="btn small primary" onClick={() => { w.setLibraryTab("discover"); }}>{t("Find models")}</button>
      </div>
      <ul className="lib-list">
        {lib.checkpoints.map((m) => {
          const isSel = !!m.id && m.id === selected;
          return (
            <li key={m.file} className={`lib-row${isSel ? " selected" : ""}`}>
              <button className="lib-row-main" onClick={() => setOpen(open === m.file ? null : m.file)} aria-expanded={open === m.file}>
                <span className="lib-name">{m.display_name}</span>
                <span className="lib-meta">{m.architecture_label} · {fmtBytes(m.bytes)}</span>
                <span className={`badge st-${m.status}`}>{STATUS()[m.status]}</span>
                {isSel && <span className="badge on">{t("Selected in Create")}</span>}
                {m.loaded && <span className="badge">{t("Loaded in Forge")}</span>}
              </button>
              <div className="lib-row-actions">
                {m.status === "ready" && !isSel && <button className="btn small" onClick={() => use(m)}>{t("Use this model")}</button>}
                {m.status === "needs_identify" && (
                  <button className="btn small" disabled={!!busy} onClick={() => void identify(m)}
                          data-tip={t("Reads the file's checksum and looks it up on Civitai, then sets the model up")}>
                    {busy === m.file ? t("Identifying…") : t("Identify")}</button>
                )}
                {m.status !== "missing" && m.file && (
                  <FileActions kind="checkpoint" file={m.file} name={m.display_name} bytes={m.bytes} inUse={isSel} onDelete={setToDelete} />
                )}
              </div>
              {open === m.file && (
                <div className="lib-detail">
                  {m.why && <p className="note">{m.why}</p>}
                  {m.fit && <p className={`fit fit-${m.fit.level}`}>{m.fit.label}</p>}
                  {m.fit?.notes?.map((n) => <p key={n} className="hint">{n}</p>)}
                  {m.description && <p className="lib-desc">{m.description.slice(0, 600)}{m.description.length > 600 ? "…" : ""}</p>}
                  <dl className="ii-facts">
                    <div className="wide"><dt>{t("File")}</dt><dd>{m.file}</dd></div>
                    {m.evidence && <div className="wide"><dt>{t("How Wumin knows the family")}</dt><dd>{m.evidence}</dd></div>}
                    {m.civitai?.modelId && <div className="wide"><dt>{t("Civitai")}</dt><dd>{m.civitai.version ? t("Model {id}, version {v}", { id: m.civitai.modelId, v: m.civitai.version }) : t("Model {id}", { id: m.civitai.modelId })}</dd></div>}
                  </dl>
                  {m.notes.map((n) => <p key={n} className="hint">{n}</p>)}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {toDelete && <DeleteFileDialog target={toDelete} onClose={() => setToDelete(null)}
        onDeleted={async () => { await load(); await w.reloadCatalog(); }} />}
      <details className="lib-components">
        <summary>{t("Supporting files (VAEs, text encoders, upscalers)")}</summary>
        {(["vae", "text_encoder", "upscaler"] as const).map((k) => (
          <div key={k}>
            <h3>{lib.folders[k]}</h3>
            <ul>{lib.components[k].map((c) => <li key={c.file}>{c.file} <span className="hint">{fmtBytes(c.bytes)}</span></li>)}
              {lib.components[k].length === 0 && <li className="hint">{t("None")}</li>}</ul>
          </div>
        ))}
      </details>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------------- LoRAs
function Loras() {
  const w = useWorkspace();
  const { client } = useEngine();
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("all");
  const [fam, setFam] = useState<"fits" | "all">("fits");
  const [busy, setBusy] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<(DeleteTarget & { id: string }) | null>(null);
  const all = useMemo(() => (w.catalog?.loras ?? []).filter((l) => l.installed !== false), [w.catalog]);
  const selected = new Map(w.draft.loras.map((l) => [l.id, l]));
  const list = useMemo(() => {
    const n = q.trim().toLowerCase();
    return all
      .filter((l) => fam === "all" || loraCompat(l, w.arch?.id) !== "other")
      .filter((l) => cat === "all" || l.category === cat)
      .filter((l) => !n || [l.display_name, l.id, l.file ?? "", ...l.triggers, ...l.training_tags].some((s) => s.toLowerCase().includes(n)))
      .sort((a, b) => a.display_name.localeCompare(b.display_name));
  }, [all, q, cat, fam, w.arch?.id]);
  const identify = async (l: LoraInfo) => {
    if (!client || !l.file) return;
    setBusy(l.file);
    try {
      await client.identify("lora", l.file);
      await w.reloadCatalog();
      w.toast(t("{display_name} is identified.", { display_name: l.display_name }), "ok");
    } catch (e) {
      w.toast(e instanceof EngineRequestError ? e.friendly : String(e), "bad");
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="library-pane lib-loras" data-drop-kind="lora">
      <div className="lib-toolbar">
        <h2>{t("LoRAs")}</h2>
        <span className="count">{all.length}</span>
        <input className="input search" placeholder={t("Search names, trigger words and tags")} value={q} onChange={(e) => setQ(e.target.value)}
               aria-label={t("Search LoRAs")} />
        <Segmented<"fits" | "all"> label={t("Which LoRAs")} value={fam} onChange={setFam}
          options={[{ value: "fits", label: t("For this model"), tip: t("LoRAs made for {v}", { v: w.arch?.display_name ?? "the selected model" }) }, { value: "all", label: t("All") }]} />
        <div className="spacer" />
        <button className="btn small primary" onClick={() => w.setLibraryTab("discover")}>{t("Find LoRAs")}</button>
      </div>
      <div className="chip-row">
        {["all", ...Object.keys(CATEGORIES()).filter((c) => all.some((l) => l.category === c))].map((c) => (
          <button key={c} className={`toggle-chip${cat === c ? " on" : ""}`} aria-pressed={cat === c} onClick={() => setCat(c)}>
            {c === "all" ? t("All kinds") : category(c).label}</button>
        ))}
      </div>
      <ul className="lib-list loras">
        {list.map((l) => {
          const sel = selected.get(l.id);
          const compat = loraCompat(l, w.arch?.id);
          return (
            <li key={l.id} className="lib-row">
              <div className="lib-row-main static">
                <LoraSwatch lora={l} size={34} />
                <span className="lib-name">{l.display_name}</span>
                <span className="lib-meta">{category(l.category).label} · {l.architecture ? archLabel(l.architecture) : t("family unknown")} · {fmtBytes(l.bytes ?? null)}</span>
                {sel && <span className="badge on">{sel.enabled === false ? t("In use, switched off") : t("In use, weight {w}", { w: sel.weight.toFixed(2) })}</span>}
                {compat === "other" && <span className="badge warn">{t("For another model family")}</span>}
                {!l.profiled && <span className="badge">{t("Not identified")}</span>}
              </div>
              {l.triggers.length > 0 && <p className="lib-triggers">{t("Trigger words: {v}", { v: l.triggers.join(", ") })}</p>}
              <div className="lib-row-actions">
                <button className="btn small quiet" onClick={() => w.openLoraDetail(l.id)}>{t("Details")}</button>
                {!l.profiled && l.file && (
                  <button className="btn small" disabled={!!busy} onClick={() => void identify(l)}>{busy === l.file ? t("Identifying…") : t("Identify")}</button>
                )}
                {!sel && compat !== "other" && (
                  <button className="btn small" onClick={() => { w.dispatch({ type: "loraAdd", id: l.id, weight: l.weight.default }); w.toast(t("{display_name} added to your LoRAs in Create.", { display_name: l.display_name }), "ok"); }}
                          data-tip={t("Adds it to the LoRA panel in Create. You choose its weight there.")}>{t("Add to Create")}</button>
                )}
                {l.file && (
                  <FileActions kind="lora" file={l.file} name={l.display_name} bytes={l.bytes ?? null} inUse={!!sel}
                               onDelete={(d) => setToDelete({ ...d, id: l.id })} />
                )}
              </div>
            </li>
          );
        })}
        {toDelete && <DeleteFileDialog target={toDelete} onClose={() => setToDelete(null)}
          onDeleted={async () => { if (toDelete.inUse) w.dispatch({ type: "loraRemove", id: toDelete.id }); await w.reloadCatalog(); }} />}
        {list.length === 0 && <li><EmptyState title={t("No LoRAs match")}>{fam === "fits" ? t("Try All to see LoRAs for other models too.") : t("Try another word or kind.")}</EmptyState></li>}
      </ul>
    </div>
  );
}

const ARCH: Record<string, string> = { anima: "Anima", sdxl: "SDXL", illustrious: "Illustrious", pony: "Pony", noobai: "NoobAI",
  sd15: "SD 1.5", flux: "Flux", unknown: "Unknown" };
export const archLabel = (a: string | null | undefined) => (a ? ARCH[a] ?? a : t("Unknown"));

// ---------------------------------------------------------------------------------------------------- downloads
const DL_STATE = (): Record<Download["state"], string> => ({
  queued: t("Waiting"), downloading: t("Downloading"), copying: t("Copying"), verifying: t("Checking the file"), installing: t("Installing"),
  paused: t("Paused"), completed: t("Installed"), failed: t("Failed"), cancelled: t("Cancelled"),
});

export function Downloads() {
  const { client, downloads } = useEngine();
  const w = useWorkspace();
  useSyncExternalStore(downloads.subscribe, downloads.getVersion);
  const list = downloads.list();
  const pending = useRef(new Set<string>());
  const act = async (d: Download, a: "pause" | "resume" | "retry" | "cancel" | "remove") => {
    if (!client || pending.current.has(d.id)) return; // repeated clicks while a request is in flight are ignored
    pending.current.add(d.id);
    try {
      if (a === "remove") {
        await client.removeDownload(d.id);
        downloads.remove(d.id);
      } else {
        downloads.apply(await client.downloadAction(d.id, a));
      }
    } catch (e) {
      w.toast(e instanceof EngineRequestError ? e.friendly : String(e), "bad");
    } finally {
      pending.current.delete(d.id);
    }
  };
  return (
    <div className="library-pane lib-downloads">
      <div className="lib-toolbar"><h2>{t("Downloads and installs")}</h2></div>
      {list.length === 0 && <EmptyState title={t("No downloads yet")} action={<button className="btn" onClick={() => w.setLibraryTab("discover")}>{t("Find models and LoRAs")}</button>}>{t("Downloads from Discover, and model files you drop on the window, show their progress here.")}</EmptyState>}
      <ul className="lib-list">
        {list.map((d) => {
          const pct = d.total ? Math.min(100, (d.bytes_done / d.total) * 100) : null;
          const running = ACTIVE_STATES.has(d.state);
          return (
            <li key={d.id} className={`lib-row dl dl-${d.state}`} data-state={d.state}>
              <div className="lib-row-main static">
                <span className="lib-name">{d.title}</span>
                <span className="lib-meta">{d.source === "local" ? t("From your computer") : d.source === "civitai" ? "Civitai" : t("Hugging Face")} · {d.kind === "lora" ? "LoRA" : d.kind === "checkpoint" ? t("Image model") : d.kind}</span>
                <span className={`badge dl-${d.state}`}>{DL_STATE()[d.state]}</span>
              </div>
              {(running || d.state === "paused") && (
                <div className="dl-progress">
                  <div className="bar" role="progressbar" aria-valuenow={pct ?? undefined} aria-valuemin={0} aria-valuemax={100}>
                    <i style={{ width: `${pct ?? 0}%` }} className={d.state === "verifying" || d.state === "installing" ? "indeterminate" : ""} />
                  </div>
                  <span className="hint">
                    {t("{done} of {total}", { done: fmtBytes(d.bytes_done), total: fmtBytes(d.total) })}
                    {d.state === "downloading" || d.state === "copying" ? `${d.rate_bps ? ` · ${fmtBytes(d.rate_bps)}/s` : ""}${d.eta_s ? ` · ${fmtEta(d.eta_s)}` : ""}` : ""}
                  </span>
                </div>
              )}
              {d.state === "completed" && d.result && (
                <p className="hint">{d.result.duplicate_of ? t("You already have this file ({duplicate_of}); nothing was copied.", { duplicate_of: d.result.duplicate_of })
                  : t("Installed as {file}. {v}", { file: d.result.file, v: d.verified === "sha256" ? t("Checksum verified.") : t("Checked by reading its model header.") })}
                  {" "}{t("It isn't switched on anywhere; add it when you want it.")}</p>
              )}
              {d.error && <p className="inline-error">{d.error.message}</p>}
              {d.notes.map((n) => <p key={n} className="hint">{n}</p>)}
              <div className="lib-row-actions">
                {d.state === "downloading" && <button className="btn small" onClick={() => void act(d, "pause")}>{t("Pause")}</button>}
                {d.state === "paused" && <button className="btn small" onClick={() => void act(d, "resume")}>{t("Resume")}</button>}
                {d.state === "failed" && <button className="btn small" onClick={() => void act(d, "retry")}
                    data-tip={d.resumable ? t("Continues from what was already downloaded") : t("Starts again")}>{t("Retry")}</button>}
                {(running || d.state === "paused" || d.state === "failed") && d.state !== "installing" && d.state !== "verifying" && (
                  <button className="btn small quiet" onClick={() => void act(d, "cancel")}
                          data-tip={d.source === "local" ? t("Stops copying. Your own file is untouched.") : t("Stops and deletes the partial file")}>{t("Cancel")}</button>
                )}
                {d.state === "completed" && d.kind === "checkpoint" && !d.result?.duplicate_of && (
                  <button className="btn small" onClick={() => w.setLibraryTab("models")}>{t("Show in Models")}</button>
                )}
                {d.state === "completed" && d.kind === "lora" && !d.result?.duplicate_of && (
                  <button className="btn small" onClick={() => w.setLibraryTab("loras")}>{t("Show in LoRAs")}</button>
                )}
                {["completed", "failed", "cancelled"].includes(d.state) && (
                  <button className="btn small quiet" onClick={() => void act(d, "remove")}>{t("Remove from list")}</button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
