import { t } from "../i18n";
import type { Download, SideEvent } from "@contracts/engine-api";

/**
 * Downloads as the engine reports them. The engine's download manager is the only source of truth: this store
 * only mirrors its list (GET /downloads) and applies its live events, newest first.
 */
export class DownloadStore {
  private items = new Map<string, Download>();
  private version = 0;
  private subs = new Set<() => void>();

  subscribe = (fn: () => void) => {
    this.subs.add(fn);
    return () => { this.subs.delete(fn); };
  };

  getVersion = () => this.version;

  private bump() {
    this.version += 1;
    for (const fn of this.subs) fn();
  }

  hydrate(list: Download[]) {
    this.items = new Map(list.map((d) => [d.id, d]));
    this.bump();
  }

  apply(d: Download) {
    const cur = this.items.get(d.id);
    if (cur && cur.updated > d.updated) return;   // an older event arriving late
    this.items.set(d.id, d);
    this.bump();
  }

  remove(id: string) {
    if (this.items.delete(id)) this.bump();
  }

  list(): Download[] {
    return [...this.items.values()].sort((a, b) => b.created - a.created);
  }

  active(): Download[] {
    return this.list().filter((d) => ["queued", "downloading", "copying", "verifying", "installing"].includes(d.state));
  }
}

export type SideListener = (ev: SideEvent) => void;

export const ACTIVE_STATES = new Set(["queued", "downloading", "copying", "verifying", "installing"]);

export function fmtBytes(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "–";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)} ${u[i]}`;
}

export function fmtEta(s: number | null | undefined): string {
  if (s === null || s === undefined || !Number.isFinite(s)) return "";
  if (s < 60) return t("{n} s left", { n: Math.max(1, Math.round(s)) });
  if (s < 3600) return t("{n} min left", { n: Math.round(s / 60) });
  return t("{h} h {m} min left", { h: Math.floor(s / 3600), m: Math.round((s % 3600) / 60) });
}
