import {
  createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef, useState, type ReactNode,
} from "react";
import type { ArchitectureInfo, Catalog, HistoryItem } from "@contracts/engine-api";
import { EngineRequestError } from "../engine/client";
import { useEngine, useJobs } from "../engine/EngineContext";
import { isTerminal } from "../engine/jobs";
import { friendlyError } from "../engine/messages";
import {
  archOf, draftFromRecord, draftReducer, EMPTY_DRAFT, loadStoredDraft, storeDraft, toRequests,
  type Draft, type DraftAction,
  presetStillThere,
} from "./draft";

import { t } from "../i18n";

export type View = "home" | "create" | "gallery" | "library";
export type LibraryTab = "models" | "loras" | "discover" | "downloads";

export interface ViewerState { items: HistoryItem[]; index: number; showInfo: boolean }

export interface Toast { id: number; text: string; tone?: "ok" | "bad" }

interface WorkspaceCtx {
  catalog: Catalog | null;
  catalogError: string | null;
  reloadCatalog: () => Promise<void>;
  arch: ArchitectureInfo | undefined;
  draft: Draft;
  dispatch: (a: DraftAction) => void;
  choosePreset: (id: string) => Promise<void>;
  chooseCheckpoint: (id: string) => Promise<void>;
  resetSampling: () => Promise<void>;
  view: View;
  setView: (v: View) => void;
  /** Open Create with one of its groups unfolded (e.g. "characters"); Create clears it once it has opened it. */
  createFocus: string | null;
  focusCreate: (section: string | null) => void;
  batch: string[];                         // job ids of the latest Generate press
  generate: () => Promise<void>;
  submitting: boolean;
  submitError: EngineRequestError | null;
  shown: string | null;                    // history id shown on the stage
  setShown: (id: string | null) => void;
  recent: HistoryItem[];
  reloadRecent: () => Promise<void>;
  historyVersion: number;                  // bumps when a new image is saved (the gallery refreshes)
  viewer: ViewerState | null;
  openViewer: (items: HistoryItem[], index: number, showInfo?: boolean) => void;
  closeViewer: () => void;
  setViewerIndex: (i: number) => void;
  toggleViewerInfo: () => void;
  reuse: (historyId: string, what: "prompt" | "settings" | "reference") => Promise<void>;
  toasts: Toast[];
  toast: (text: string, tone?: Toast["tone"]) => void;
  loraDetail: string | null;
  openLoraDetail: (id: string | null) => void;
  loraBrowser: boolean;
  setLoraBrowser: (open: boolean) => void;
  settingsOpen: boolean;
  setSettingsOpen: (open: boolean) => void;
  /** Image being edited (inpaint) or upscaled, if that dialog is open. */
  inpaintId: string | null;
  openInpaint: (id: string | null) => void;
  upscaleId: string | null;
  openUpscale: (id: string | null) => void;
  /** Submit an inpaint/upscale job; its progress shows on the stage over the source image. */
  runJob: (body: Record<string, unknown>, sourceId: string) => Promise<boolean>;
  openViewerById: (id: string) => Promise<void>;
  // ---- Stage 4
  libraryTab: LibraryTab;
  setLibraryTab: (tmp: LibraryTab) => void;
  /** Ask to delete an image (opens the confirmation). */
  askDelete: (id: string | null) => void;
  deleteId: string | null;
  /** Files dropped on the window (or a library section), waiting for the install confirmation. */
  installDrop: { paths: string[]; hint: "checkpoint" | "lora" | null } | null;
  setInstallDrop: (d: { paths: string[]; hint: "checkpoint" | "lora" | null } | null) => void;
  /** Open the picture importer; after importing, do what was asked with the new entry. */
  importFor: ImportPurpose | null;
  openImport: (p: ImportPurpose | null) => void;
  afterImport: (id: string, purpose: ImportPurpose) => void;
  forgetDeleted: (id: string) => void;
}

export type ImportPurpose = "reference" | "inpaint" | "gallery";

const Ctx = createContext<WorkspaceCtx | null>(null);

export function useWorkspace(): WorkspaceCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useWorkspace outside WorkspaceProvider");
  return c;
}

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { client, jobs } = useEngine();
  useJobs(jobs);
  const stored = useRef(loadStoredDraft());
  const [draft, dispatch] = useReducer(draftReducer, stored.current ?? EMPTY_DRAFT);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const catalogRef = useRef<Catalog | null>(null);
  catalogRef.current = catalog;
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [view, setView] = useState<View>("home");
  const [createFocus, setCreateFocus] = useState<string | null>(null);
  const focusCreate = useCallback((section: string | null) => {
    setCreateFocus(section);
    if (section) setView("create");
  }, []);
  const [batch, setBatch] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<EngineRequestError | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const [recent, setRecent] = useState<HistoryItem[]>([]);
  const [historyVersion, setHistoryVersion] = useState(0);
  const [viewer, setViewer] = useState<ViewerState | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [loraDetail, openLoraDetail] = useState<string | null>(null);
  const [loraBrowser, setLoraBrowser] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [inpaintId, openInpaint] = useState<string | null>(null);
  const [upscaleId, openUpscale] = useState<string | null>(null);
  const [libraryTab, setLibraryTab] = useState<LibraryTab>("models");
  const [deleteId, askDelete] = useState<string | null>(null);
  const [installDrop, setInstallDrop] = useState<{ paths: string[]; hint: "checkpoint" | "lora" | null } | null>(null);
  const [importFor, openImport] = useState<ImportPurpose | null>(null);
  const { onSide } = useEngine();
  const draftRef = useRef(draft);
  draftRef.current = draft;

  useEffect(() => {
    const tmp = setTimeout(() => storeDraft(draft), 300);
    return () => clearTimeout(tmp);
  }, [draft]);
  useEffect(() => {
    // closing or reloading the window must not lose the last few keystrokes
    const flush = () => storeDraft(draftRef.current);
    window.addEventListener("pagehide", flush);
    window.addEventListener("beforeunload", flush);
    return () => { window.removeEventListener("pagehide", flush); window.removeEventListener("beforeunload", flush); };
  }, []);

  const toast = useCallback((text: string, tone?: Toast["tone"]) => {
    const id = Date.now() + Math.random();
    setToasts((ts) => [...ts.slice(-2), { id, text, tone }]);
    setTimeout(() => setToasts((ts) => ts.filter((tmp) => tmp.id !== id)), 3200);
  }, []);

  const reloadCatalog = useCallback(async () => {
    if (!client) return;
    try {
      const cat = await client.catalog();
      setCatalog(cat);
      // A preset saved in the draft may have been removed by an update or deleted elsewhere: go back to a plain one
      const kept = presetStillThere(draftRef.current.preset, (cat.presets ?? []).map((p) => p.id));
      if (kept !== draftRef.current.preset) dispatch({ type: "set", patch: { preset: kept } });
      // First time: "Things to avoid" starts from the default negative prompt (Settings). Never overwritten after.
      if (!draftRef.current.negativeInit) {
        dispatch({ type: "set", patch: { negative: cat.default_negative ?? "", negativeInit: true } });
      }
      setCatalogError(null);
    } catch (e) {
      setCatalogError(e instanceof EngineRequestError ? e.friendly : String(e));
    }
  }, [client]);

  const reloadRecent = useCallback(async () => {
    if (!client) return;
    try {
      setRecent((await client.historyPage({ limit: 40, status: "done" })).items);
    } catch {
      /* the strip keeps what it had */
    }
  }, [client]);

  // First load: the catalog, recent images, and (for a fresh draft) the default preset's settings.
  const seeded = useRef(false);
  useEffect(() => {
    if (!client) return;
    void reloadCatalog();
    void reloadRecent();
    if (!seeded.current && !stored.current) {
      seeded.current = true;
      client.resolve(draftRef.current.preset, {}).then((r) => dispatch({ type: "applyResolved", resolved: r }))
        .catch(() => {});
    }
  }, [client, reloadCatalog, reloadRecent]);

  const arch = useMemo(() => archOf(catalog, draft), [catalog, draft.checkpoint]); // eslint-disable-line react-hooks/exhaustive-deps

  const choosePreset = useCallback(async (id: string) => {
    dispatch({ type: "set", patch: { preset: id } });
    if (!client) return;
    try {
      const ck = draftRef.current.checkpoint;
      const r = await client.resolve(id, ck ? { checkpoint: ck } : {});
      const styleLoraIds = (catalogRef.current?.presets ?? []).flatMap((p) => p.style?.lora_ids ?? []);
      dispatch({ type: "applyResolved", resolved: r, styleLoraIds });
    } catch (e) {
      toast(e instanceof EngineRequestError ? e.friendly : t("That preset couldn't be loaded."), "bad");
    }
  }, [client, toast]);

  const chooseCheckpoint = useCallback(async (id: string) => {
    dispatch({ type: "set", patch: { checkpoint: id } });
    if (!client) return;
    try {
      const r = await client.resolve(draftRef.current.preset, { checkpoint: id });
      if (r.preset_used && r.preset_used !== draftRef.current.preset) {
        // a model of another family: its own default preset (sampler, size, quality tags) replaces the old one
        dispatch({ type: "set", patch: { preset: r.preset_used } });
        toast(t("This model is from another family, so its own default settings were loaded."), "ok");
      }
      dispatch({ type: "applyResolved", resolved: r });
    } catch (e) {
      toast(e instanceof EngineRequestError ? e.friendly : t("That model couldn't be selected."), "bad");
    }
  }, [client, toast]);

  const resetSampling = useCallback(async () => {
    if (!client) return;
    const d = draftRef.current;
    try {
      const r = await client.resolve(d.preset, d.checkpoint ? { checkpoint: d.checkpoint } : {});
      const s = r.settings;
      dispatch({ type: "set", patch: { steps: s.steps, cfg: s.cfg_scale, sampler: s.sampler, scheduler: s.scheduler,
        shift: typeof s.shift === "number" ? s.shift : null } });
      toast(t("Sampling reset to the preset's values."));
    } catch {
      toast(t("Couldn't load the defaults."), "bad");
    }
  }, [client, toast]);

  const generate = useCallback(async () => {
    const d = draftRef.current;
    if (!client || !d.prompt.trim() || submitting) return;
    setSubmitting(true);
    setSubmitError(null);
    const ids: string[] = [];
    try {
      for (const req of toRequests(d, archOf(catalog, d))) {
        const job = await client.submit(req);
        jobs.hydrate([job]);
        ids.push(job.id);
        setBatch([...ids]);
      }
      setShown(null);
      setView("create");
    } catch (e) {
      setSubmitError(e instanceof EngineRequestError ? e : new EngineRequestError(0, "unexpected", friendlyError("unexpected"), String(e)));
    } finally {
      setSubmitting(false);
    }
  }, [client, jobs, submitting, catalog]);

  // When a job of the batch finishes with an image: show it, refresh the strip and the gallery.
  const seenDone = useRef(new Set<string>());
  const batchJobs = batch.map((id) => jobs.get(id));
  const doneKey = batchJobs.map((j) => (j ? `${j.id}:${j.state}:${j.history_id}` : "")).join("|");
  useEffect(() => {
    let fresh = false;
    for (const j of batchJobs) {
      if (j && j.state === "completed" && j.history_id && !seenDone.current.has(j.id)) {
        seenDone.current.add(j.id);
        setShown(j.history_id);
        fresh = true;
      }
    }
    if (fresh) {
      void reloadRecent();
      setHistoryVersion((v) => v + 1);
      if (catalog && catalog.forge_options.source !== "live") void reloadCatalog();
    }
  }, [doneKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const reuse = useCallback(async (historyId: string, what: "prompt" | "settings" | "reference") => {
    if (what === "reference") {
      dispatch({ type: "set", patch: { reference: { historyId, strength: draftRef.current.reference?.strength ?? 0.55 } } });
      setView("create");
      setViewer(null);
      toast(t("Set as reference image."), "ok");
      return;
    }
    if (!client) return;
    try {
      const rec = await client.historyRecord(historyId);
      dispatch({ type: "replace", draft: draftFromRecord(draftRef.current, rec, { seed: true, promptOnly: what === "prompt" }) });
      setShown(historyId);
      setView("create");
      setViewer(null);
      toast(what === "prompt" ? t("Prompt copied into Create.") : t("Prompt and settings copied into Create."), "ok");
    } catch (e) {
      toast(e instanceof EngineRequestError ? e.friendly : t("That image's settings couldn't be read."), "bad");
    }
  }, [client, toast]);

  const runJob = useCallback(async (body: Record<string, unknown>, sourceId: string) => {
    if (!client) return false;
    try {
      const job = await client.submitJob(body);
      jobs.hydrate([job]);
      setBatch([job.id]);
      setShown(sourceId);
      setView("create");
      setViewer(null);
      return true;
    } catch (e) {
      toast(e instanceof EngineRequestError ? e.friendly : String(e), "bad");
      return false;
    }
  }, [client, jobs, toast]);

  const openViewerById = useCallback(async (id: string) => {
    if (!client) return;
    try {
      const rec = await client.historyRecord(id);
      setViewer({ items: [rec], index: 0, showInfo: true });
    } catch {
      /* nothing to open */
    }
  }, [client]);

  // Library changes (a model installed, Forge rescanned) refresh the catalog everywhere; a deleted image
  // disappears from the strip and never stays on the stage or as the reference.
  const forgetDeleted = useCallback((id: string) => {
    setRecent((r) => r.filter((x) => x.id !== id));
    setShown((s) => (s === id ? null : s));
    if (draftRef.current.reference?.historyId === id) dispatch({ type: "set", patch: { reference: null } });
    setViewer((v) => {
      if (!v) return v;
      const items = v.items.filter((x) => x.id !== id);
      return items.length ? { ...v, items, index: Math.min(v.index, items.length - 1) } : null;
    });
    setHistoryVersion((v) => v + 1);
  }, []);
  useEffect(() => onSide((ev) => {
    if (ev.type === "library_changed") void reloadCatalog();
    if (ev.type === "history_deleted") forgetDeleted(ev.id);
  }), [onSide, reloadCatalog, forgetDeleted]);

  const afterImport = useCallback((id: string, purpose: ImportPurpose) => {
    void reloadRecent();
    setHistoryVersion((v) => v + 1);
    if (purpose === "reference") {
      dispatch({ type: "set", patch: { reference: { historyId: id, strength: draftRef.current.reference?.strength ?? 0.55 } } });
      setShown(id);
      setView("create");
      toast(t("Imported and set as the reference image."), "ok");
    } else if (purpose === "inpaint") {
      openInpaint(id);
    } else {
      toast(t("Picture imported into your gallery."), "ok");
    }
  }, [reloadRecent, toast]);

  const value: WorkspaceCtx = {
    catalog, catalogError, reloadCatalog, arch, draft, dispatch, choosePreset, chooseCheckpoint, resetSampling,
    view, setView, createFocus, focusCreate, batch, generate, submitting, submitError, shown, setShown, recent, reloadRecent, historyVersion,
    viewer,
    openViewer: (items, index, showInfo = true) => setViewer({ items, index, showInfo }),
    closeViewer: () => setViewer(null),
    setViewerIndex: (i) => setViewer((v) => (v ? { ...v, index: Math.max(0, Math.min(v.items.length - 1, i)) } : v)),
    toggleViewerInfo: () => setViewer((v) => (v ? { ...v, showInfo: !v.showInfo } : v)),
    reuse, toasts, toast, loraDetail, openLoraDetail, loraBrowser, setLoraBrowser, settingsOpen, setSettingsOpen,
    inpaintId, openInpaint, upscaleId, openUpscale, runJob, openViewerById,
    libraryTab, setLibraryTab, askDelete, deleteId, installDrop, setInstallDrop, importFor, openImport, afterImport,
    forgetDeleted,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** The job of the latest batch that is running or waiting, and how far the batch is. */
export function useBatchProgress() {
  const { batch } = useWorkspace();
  const { jobs } = useEngine();
  useJobs(jobs);
  const list = batch.map((id) => jobs.get(id)).filter(Boolean);
  const active = list.find((j) => j && !isTerminal(j.state)) ?? null;
  const index = active ? list.indexOf(active) : -1;
  return { active, index, total: list.length, list };
}
