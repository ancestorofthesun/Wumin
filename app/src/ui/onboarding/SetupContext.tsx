import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { SetupStatus, SetupStepId, SideEvent } from "@contracts/engine-api";
import { useEngine } from "../../engine/EngineContext";

/**
 * Setup (onboarding) and the first-picture tour. The engine checks the real installation every time it is asked, and
 * remembers only what the user finished or skipped, so this context just asks, shows, and refreshes while something
 * is happening (an install, a download, LM Studio being installed in another window).
 */
interface SetupCtx {
  status: SetupStatus | null;
  error: string | null;
  refresh: (fresh?: boolean) => Promise<SetupStatus | null>;
  setStatus: (s: SetupStatus) => void;
  /** null = closed; "full" = the whole setup; "repair" = only the steps that stopped working */
  open: "full" | "repair" | null;
  openSetup: (mode?: "full" | "repair", step?: SetupStepId) => void;
  closeSetup: () => void;
  focusStep: SetupStepId | null;
  tour: number | null;            // the tour step being shown (0-based), or null
  startTour: (from?: number) => void;
  setTourStep: (n: number | null) => void;
}

const Ctx = createContext<SetupCtx | null>(null);

export function SetupProvider({ children }: { children: ReactNode }) {
  const { client, onSide } = useEngine();
  const [status, setStatus] = useState<SetupStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<"full" | "repair" | null>(null);
  const [focusStep, setFocusStep] = useState<SetupStepId | null>(null);
  const [tour, setTour] = useState<number | null>(null);
  const decided = useRef(false);

  const refresh = useCallback(async (fresh = false) => {
    if (!client) return null;
    try {
      const s = await client.setup(fresh);
      setStatus(s);
      setError(null);
      return s;
    } catch (e) {
      setError((e as Error).message);
      return null;
    }
  }, [client]);

  // First look after the engine is ready: show setup the first time, nothing afterwards (problems show as a notice).
  useEffect(() => {
    if (!client || decided.current) return;
    void refresh().then((s) => {
      if (!s || decided.current) return;
      decided.current = true;
      if (s.show_onboarding) setOpen("full");
      else if (s.tutorial.started_at && !s.tutorial.completed_at && !s.tutorial.dismissed_at) setTour(s.tutorial.step);
    });
  }, [client, refresh]);

  // Live progress from the engine (installer, text-model download, model downloads)
  useEffect(() => onSide((ev: SideEvent) => {
    if (ev.type === "setup_forge" || ev.type === "setup_llm") {
      setStatus((s) => {
        if (!s) return s;
        const steps = s.steps.map((st) => {
          if (ev.type === "setup_forge" && st.id === "forge") return { ...st, install: ev };
          if (ev.type === "setup_llm" && st.id === "assistant_model") return { ...st, job: ev };
          return st;
        });
        return { ...s, steps };
      });
      if ((ev.type === "setup_forge" && (ev.status === "done" || ev.status === "failed"))
          || (ev.type === "setup_llm" && (ev.status === "done" || ev.status === "failed"))) void refresh(true);
    }
    if (ev.type === "library_changed" || (ev.type === "download" && ["completed", "failed"].includes(ev.download.state))) void refresh();
  }), [onSide, refresh]);

  // While setup is open and something is moving, keep looking (also notices LM Studio installed in another window).
  useEffect(() => {
    if (!open) return;
    const tmp = setInterval(() => { if (!document.hidden) void refresh(); }, 5000);
    return () => clearInterval(tmp);
  }, [open, refresh]);

  const openSetup = useCallback((mode: "full" | "repair" = "full", step?: SetupStepId) => {
    setFocusStep(step ?? null);
    setOpen(mode);
    void refresh(true);
  }, [refresh]);

  const startTour = useCallback((from = 0) => {
    setOpen(null);
    setTour(from);
    void client?.tutorial({ step: from, started_at: Date.now() / 1000, dismissed_at: null }).catch(() => {});
  }, [client]);

  const value = useMemo<SetupCtx>(() => ({
    status, error, refresh, setStatus, open, openSetup, closeSetup: () => setOpen(null), focusStep,
    tour, startTour, setTourStep: setTour,
  }), [status, error, refresh, open, openSetup, focusStep, tour, startTour]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useSetup(): SetupCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useSetup outside SetupProvider");
  return c;
}
