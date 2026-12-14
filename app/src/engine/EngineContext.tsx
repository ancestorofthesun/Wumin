import { createContext, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import type { AppSettings, Status } from "@contracts/engine-api";
import { EngineClient } from "./client";
import { engineHost, type EngineHost, type EngineSnapshot } from "./connection";
import { EventStream, type StreamStatus } from "./events";
import { JobStore } from "./jobs";
import { DownloadStore, type SideListener } from "./downloads";
import type { SideEvent } from "@contracts/engine-api";

export interface EngineCtx {
  snapshot: EngineSnapshot | null;
  client: EngineClient | null;
  jobs: JobStore;
  downloads: DownloadStore;
  /** Library / download / history-deletion events (not numbered). Returns an unsubscribe function. */
  onSide: (fn: SideListener) => () => void;
  stream: StreamStatus;
  status: Status | null;
  settings: AppSettings | null;
  setSettings: (s: AppSettings) => void;
  refreshStatus: (fresh?: boolean) => Promise<void>;
  restart: () => Promise<void>;
}

const Ctx = createContext<EngineCtx | null>(null);

export function useEngine(): EngineCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useEngine outside EngineProvider");
  return c;
}

export function useJobs(store: JobStore) {
  useSyncExternalStore(store.subscribe, store.getVersion);
  return store;
}

// Status (Forge, LM Studio, VRAM) is re-read every 15 s while the window is visible, at once when it becomes visible
// again, and right after a job finishes. Hidden or minimised, Wumin stops asking.
const STATUS_POLL_MS = 15000;

/** Same JSON = same status: avoids re-rendering every consumer when nothing changed. */
function sameStatus(a: unknown, b: unknown): boolean {
  try { return JSON.stringify(a) === JSON.stringify(b); } catch { return false; }
}

export function EngineProvider({ children, host = engineHost }: { children: ReactNode; host?: EngineHost }) {
  const [snapshot, setSnapshot] = useState<EngineSnapshot | null>(null);
  const [stream, setStream] = useState<StreamStatus>("connecting");
  const [status, setStatus] = useState<Status | null>(null);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const jobs = useMemo(() => new JobStore(), []);
  const downloads = useMemo(() => new DownloadStore(), []);
  const sideSubs = useRef(new Set<SideListener>());
  const onSide = useMemo(() => (fn: SideListener) => {
    sideSubs.current.add(fn);
    return () => { sideSubs.current.delete(fn); };
  }, []);
  const statusBusy = useRef(false);

  // Follow the engine process (Rust shell) from the first frame.
  useEffect(() => {
    let off: (() => void) | undefined;
    let alive = true;
    host.current().then((s) => alive && setSnapshot(s));
    host.onChange((s) => setSnapshot(s)).then((u) => (alive ? (off = u) : u()));
    return () => {
      alive = false;
      off?.();
    };
  }, [host]);

  const ready = snapshot?.status === "ready" && snapshot.url && snapshot.token && snapshot.mediaToken;
  const client = useMemo(
    () => (ready ? new EngineClient({ url: snapshot!.url!, token: snapshot!.token!, mediaToken: snapshot!.mediaToken! }) : null),
    // a new client only when the engine endpoint changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [ready, snapshot?.url, snapshot?.token, snapshot?.mediaToken],
  );

  const refreshStatus = useMemo(() => async (fresh = false) => {
    if (!client || statusBusy.current) return;
    statusBusy.current = true;
    try {
      const next = await client.status(fresh);
      setStatus((prev) => (prev && sameStatus(prev, next) ? prev : next));
    } catch {
      /* the connection indicator already tells the story */
    } finally {
      statusBusy.current = false;
    }
  }, [client]);

  // A new engine process (after a crash and restart) cannot finish the previous one's jobs: say so.
  const hadClient = useRef(false);
  useEffect(() => {
    if (!client) return;
    if (hadClient.current) jobs.markLost();
    hadClient.current = true;
  }, [client, jobs]);

  // Events, the first snapshot of jobs and settings, and a gentle status poll.
  useEffect(() => {
    if (!client) return;
    let cancelled = false;
    const resync = async () => {
      try {
        const list = await client.jobs();
        if (!cancelled) jobs.hydrate(list);
      } catch {
        /* retried on the next resync */
      }
      try {
        const dl = await client.downloads();
        if (!cancelled) downloads.hydrate(dl);
      } catch {
        /* an older engine without downloads, or a hiccup: retried on the next resync */
      }
    };
    const es = new EventStream({
      url: () => client.wsUrl(),
      replay: (after) => client.eventsAfter(after),
      onEvent: (ev) => {
        jobs.apply(ev);
        // A finished job: fetch its final record (result, history id, error) from the engine.
        const st = ev.type === "state" ? (ev.data.state as string) : null;
        if (st === "completed" || st === "failed" || st === "cancelled") {
          client.job(ev.job_id).then((j) => !cancelled && jobs.hydrate([j])).catch(() => {});
          void refreshStatus();
        }
      },
      onSide: (msg) => {
        const ev = msg as unknown as SideEvent;
        if (ev.type === "download") downloads.apply(ev.download);
        for (const fn of sideSubs.current) fn(ev);
      },
      onResync: (why) => {
        if (why === "engine_restarted") jobs.markLost();
        void resync();
      },
      onStatus: (s) => {
        setStream(s);
        if (s === "open") void resync();
      },
    });
    es.start();
    // Settings are read once, and again on every reconnect until that works: a first read that failed (engine still
    // busy starting) must not leave the app without them.
    let haveSettings = false;
    const loadSettings = () => {
      if (haveSettings) return;
      client.settings().then((s) => { if (!cancelled) { haveSettings = true; setSettings(s); } })
        .catch((e) => console.warn("settings", e));
    };
    loadSettings();
    const settingsRetry = setInterval(loadSettings, 5000);
    void refreshStatus(true);
    const poll = setInterval(() => { if (!document.hidden) void refreshStatus(); }, STATUS_POLL_MS);
    const onVis = () => { if (!document.hidden) void refreshStatus(); };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      cancelled = true;
      clearInterval(poll);
      clearInterval(settingsRetry);
      document.removeEventListener("visibilitychange", onVis);
      es.stop();
    };
  }, [client, jobs, downloads, refreshStatus]);

  const value = useMemo<EngineCtx>(() => ({
    snapshot, client, jobs, downloads, onSide, stream, status, settings, setSettings, refreshStatus,
    restart: () => host.restart(),
  }), [snapshot, client, jobs, downloads, onSide, stream, status, settings, refreshStatus, host]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
