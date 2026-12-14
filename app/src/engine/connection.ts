import { invoke, isTauri } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";

import { t } from "../i18n";

/** Mirrors EngineSnapshot in src-tauri/src/engine.rs. */
export interface EngineSnapshot {
  status: "starting" | "ready" | "failed" | "stopped";
  url: string | null;
  port: number | null;
  token: string | null;
  mediaToken: string | null;
  instanceId: string | null;
  version: string | null;
  pid: number | null;
  errorCode: string | null;
  errorMessage: string | null;
  errorDetail: string | null;
  logPath: string | null;
  attempt: number;
}

export interface EngineHost {
  current(): Promise<EngineSnapshot>;
  onChange(fn: (s: EngineSnapshot) => void): Promise<() => void>;
  restart(): Promise<void>;
}

/** Inside Wumin's desktop window: the Rust shell owns the engine process. */
export const tauriHost: EngineHost = {
  current: () => invoke<EngineSnapshot>("engine_info"),
  onChange: async (fn) => listen<EngineSnapshot>("engine://state", (e) => fn(e.payload)),
  restart: () => invoke<void>("engine_restart"),
};

/**
 * Outside the desktop shell (UI development and automated UI tests in a browser): connect to an engine that was
 * started separately, given as #engine=<url>&token=<token>&mt=<media token> in the page address.
 */
export function browserHost(hash = typeof location !== "undefined" ? location.hash : ""): EngineHost {
  const p = new URLSearchParams(hash.replace(/^#/, ""));
  const url = p.get("engine");
  const snap: EngineSnapshot = {
    status: url ? "ready" : "failed", url, port: url ? Number(new URL(url).port) : null, token: p.get("token"),
    mediaToken: p.get("mt"), instanceId: null, version: null, pid: null,
    errorCode: url ? null : "engine_missing",
    errorMessage: url ? null : t("Open Wumin from its desktop app, or pass #engine=…&token=… for development."),
    errorDetail: null, logPath: null, attempt: 1,
  };
  return {
    current: async () => snap,
    onChange: async () => () => {},
    restart: async () => location.reload(),
  };
}

export const engineHost: EngineHost = isTauri() ? tauriHost : browserHost();
