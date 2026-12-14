import { useEffect, useState } from "react";
import { EngineProvider, useEngine } from "./engine/EngineContext";
import { BootScreen } from "./ui/BootScreen";
import { Workspace } from "./ui/Workspace";
import { WorkspaceProvider } from "./workspace/WorkspaceContext";
import { SetupProvider } from "./ui/onboarding/SetupContext";
import { getLanguage, isLang, setLanguage, useLanguage } from "./i18n";

function Shell() {
  const { snapshot, client, settings } = useEngine();
  // Every component reads its text through t(); re-rendering from here shows a new language everywhere at once,
  // without losing what's open or typed.
  useLanguage();
  useEffect(() => {
    const saved = settings?.ui?.language;
    if (isLang(saved)) setLanguage(saved);
    else if (settings && client) {
      // first run: keep the language Wumin started in (the computer's), so the engine writes its messages in it too
      void client.updateSettings({ ui: { language: getLanguage() } }).catch(() => {});
    }
  }, [settings?.ui?.language, !!settings, client]); // eslint-disable-line react-hooks/exhaustive-deps
  // Once the workspace has been shown it stays mounted: if the engine restarts, what the user typed is kept and the
  // engine state is shown as an overlay on top of it.
  const [everReady, setEverReady] = useState(false);
  useEffect(() => { if (client) setEverReady(true); }, [client]);
  useEffect(() => {
    const ui = settings?.ui;
    document.documentElement.classList.toggle("reduce-motion", !!ui?.reduce_motion);
    if (ui) {
      const light = ui.theme === "light";
      document.documentElement.classList.toggle("theme-light", light);
      try { localStorage.setItem("wumin.theme", light ? "light" : "dark"); } catch { /* storage can be unavailable */ }
    }
  }, [settings?.ui]);
  const ready = snapshot?.status === "ready" && !!client;
  if (!everReady) return ready ? <Workspace /> : <BootScreen snapshot={snapshot} />;
  return (
    <>
      <Workspace />
      {!ready && <BootScreen snapshot={snapshot} overlay />}
    </>
  );
}

export default function App() {
  return (
    <EngineProvider>
      {/* above the shell: the draft survives engine restarts and view changes */}
      <WorkspaceProvider>
        <SetupProvider>
          <Shell />
        </SetupProvider>
      </WorkspaceProvider>
    </EngineProvider>
  );
}
