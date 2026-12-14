import { useEffect } from "react";
import { useEngine } from "../engine/EngineContext";
import { useBatchProgress, useWorkspace, type View } from "../workspace/WorkspaceContext";
import { TooltipLayer } from "./controls";
import { CreatePanel } from "./create/CreatePanel";
import { Gallery } from "./gallery/Gallery";
import { InpaintEditor } from "./gallery/InpaintEditor";
import { UpscaleDialog } from "./gallery/UpscaleDialog";
import { Viewer } from "./gallery/Viewer";
import { LoraBrowser } from "./loras/LoraBrowser";
import { LoraDetail } from "./loras/LoraDetail";
import { LoraPanel } from "./loras/LoraPanel";
import { Seal } from "./Mark";
import { Home } from "./Home";
import { SettingsDialog } from "./SettingsDialog";
import { Filmstrip, Stage } from "./Stage";
import { DeleteDialog, ImportDialog } from "./gallery/ImportDelete";
import { DropLayer, InstallDialog } from "./library/Install";
import { LibraryView } from "./library/Library";
import { Onboarding } from "./onboarding/Onboarding";
import { Tour } from "./onboarding/Tour";
import { useSetup } from "./onboarding/SetupContext";

import { t } from "../i18n";

/**
 * The creative workspace. Create and Gallery are both always mounted (only one is shown), so switching never resets
 * what you typed, where you scrolled, or what you selected. Dialogs and the viewer float above in one overlay layer.
 */
export function Workspace() {
  const w = useWorkspace();
  return (
    <div className="app">
      <TopBar />
      <Home visible={w.view === "home"} />
      <div className="create-view view" hidden={w.view !== "create"}>
        <CreatePanel />
        <Stage />
        <LoraPanel />
        <Filmstrip />
      </div>
      <Gallery visible={w.view === "gallery"} />
      <LibraryView visible={w.view === "library"} />
      {w.loraBrowser && <LoraBrowser onClose={() => w.setLoraBrowser(false)} />}
      {w.loraDetail && <LoraDetail id={w.loraDetail} onClose={() => w.openLoraDetail(null)} />}
      {w.settingsOpen && <SettingsDialog onClose={() => w.setSettingsOpen(false)} />}
      {w.upscaleId && <UpscaleDialog id={w.upscaleId} onClose={() => w.openUpscale(null)} />}
      {w.inpaintId && <InpaintEditor id={w.inpaintId} onClose={() => w.openInpaint(null)} />}
      {w.installDrop && <InstallDialog paths={w.installDrop.paths} hint={w.installDrop.hint} onClose={() => w.setInstallDrop(null)} />}
      {w.importFor && <ImportDialog purpose={w.importFor} onClose={() => w.openImport(null)} />}
      {w.deleteId && <DeleteDialog id={w.deleteId} onClose={() => w.askDelete(null)} />}
      <DropLayer />
      <Viewer />
      <Onboarding />
      <Tour />
      <Toasts />
      <TooltipLayer />
    </div>
  );
}

function TopBar() {
  const { stream, status, settings } = useEngine();
  const w = useWorkspace();
  // Ctrl+, opens Settings (the usual desktop shortcut)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === ",") { e.preventDefault(); w.setSettingsOpen(true); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [w]);
  const mature = settings?.generation?.content === "mature";
  const views: { id: View; label: string }[] = [
    { id: "home", label: t("Home") }, { id: "create", label: t("Create") }, { id: "gallery", label: t("Gallery") }, { id: "library", label: t("Library") },
  ];
  return (
    <header className="topbar">
      <div className="wordmark"><Seal size={26} title={t("Wumin")} />{t("Wumin")}</div>
      <nav className="mainnav" aria-label={t("Main")}>
        {views.map((v) => (
          <button key={v.id} aria-current={w.view === v.id ? "page" : undefined} onClick={() => w.setView(v.id)} data-tour={`nav-${v.id}`}>{v.label}</button>
        ))}
      </nav>
      <div className="top-right">
        <SetupNotice />
        <EngineStatus stream={stream} status={status} owned={settings?.forge.stop_owned_on_exit === false} onOpen={() => w.setSettingsOpen(true)} />
        <button type="button" className="content-pill" onClick={() => w.setSettingsOpen(true)}
                data-tip={mature ? t("Mature: adult content when your description asks for it (children are always Safe). Change in Settings.")
                  : t("Safe: no nudity or sexual content. Change in Settings.")}>
          {mature ? t("Mature") : t("Safe")}
        </button>
        <button type="button" className="icon-btn" onClick={() => w.setSettingsOpen(true)} aria-label={t("Settings")}
                data-tour="settings" data-tip={t("Settings (Ctrl+,)")}>
          <svg viewBox="0 0 24 24" aria-hidden><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" /></svg>
        </button>
      </div>
    </header>
  );
}

/** After setup: a quiet notice when something set up earlier stopped working, leading straight to that one fix. */
function SetupNotice() {
  const s = useSetup();
  const st = s.status;
  if (!st || st.show_onboarding || s.open) return null;
  const broken = st.steps.filter((x) => st.attention.includes(x.id));
  if (!broken.length) return null;
  const first = broken[0];
  return (
    <button type="button" className="setup-notice" onClick={() => s.openSetup("repair", first.id)}
            data-tip={broken.map((x) => x.summary).join(" ")}>
      <span className="dot bad" />{broken.length === 1 ? t("Fix setup") : t("Fix setup ({length})", { length: broken.length })}
    </button>
  );
}

/**
 * One line that says the one thing worth knowing about Wumin's engines right now: reconnecting, a problem that needs
 * you, work in progress, or ready. The details (which engine, who started it, graphics memory) are in its tooltip.
 */
function EngineStatus({ stream, status, owned, onOpen }: {
  stream: string; status: ReturnType<typeof useEngine>["status"]; owned: boolean; onOpen: () => void;
}) {
  const forge = status?.forge;
  const inst = forge?.instance as { owned?: boolean } | null | undefined;
  const { active, total } = useBatchProgress();
  const polled = (status?.queue.jobs ?? []).filter((j) => j.state === "running" || j.state === "queued").length;
  const busy = Math.max(polled, active ? Math.max(1, total) : 0);
  const lm = !!status?.lmstudio?.server_running;
  const gpu = status?.gpu;
  const gb = (mib?: number) => (typeof mib === "number" ? (mib / 1024).toFixed(1) : "–");
  let tone = "", dot = "ok", text = t("Ready");
  if (stream !== "open") { dot = "busy"; text = stream === "reconnecting" ? t("Reconnecting…") : t("Connecting…"); }
  else if (forge?.error) { tone = "problem"; dot = "bad"; text = t("Image engine needs attention"); }
  else if (busy > 0) { dot = "busy"; text = busy === 1 ? t("Working on a picture") : t("Working on {busy} pictures", { busy }); }
  const tip = [
    forge?.running ? (inst?.owned ? (owned ? t("Image engine (Forge) running, started by Wumin, stays after closing.") : t("Image engine (Forge) running, started by Wumin."))
      : t("Image engine (Forge) running, started by you: Wumin never stops it.")) : t("Image engine (Forge) starts with your next picture, in about a minute."),
    lm ? t("Prompt assistant (LM Studio) is available.") : t("Prompt assistant (LM Studio) is off."),
    gpu && typeof gpu.memory_total_mib === "number" ? t("Graphics memory: {v} of {v2} GB in use.", { v: gb(gpu.memory_used_mib), v2: gb(gpu.memory_total_mib) }) : "",
    t("Details in Settings."),
  ].filter(Boolean).join(" ");
  return (
    <button type="button" className={`status${tone ? " " + tone : ""}`} onClick={onOpen} data-tip={tip} aria-live="polite">
      <span className={`dot ${dot}`} />{text}
    </button>
  );
}

function Toasts() {
  const { toasts } = useWorkspace();
  return (
    <div className="toasts" aria-live="polite">
      {toasts.map((tmp) => <div key={tmp.id} className={`toast glass-strong${tmp.tone ? " " + tmp.tone : ""}`}>{tmp.text}</div>)}
    </div>
  );
}
