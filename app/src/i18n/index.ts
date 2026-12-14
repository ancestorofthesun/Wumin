/**
 * Wumin's localization.
 *
 * English text is the key: `t("Generate")`. Each language has a catalog (locales/<code>.json) that maps the English
 * text to its translation; English needs none. Variables use {name}: `t("{n} pictures", { n: 3 })`.
 * Counts that change the wording use `tp(n, "{n} picture", "{n} pictures")`, with each language's plural rule.
 *
 * The language is chosen at the start of setup and in Settings, kept in the engine's settings (ui.language) and in
 * localStorage (so the very first frame after a restart is already in the right language).
 * A missing translation falls back to English: tests/i18n_coverage checks that no catalog has gaps.
 */
import { useSyncExternalStore } from "react";
import es from "./locales/es.json";
import fr from "./locales/fr.json";
import sv from "./locales/sv.json";
import zhCN from "./locales/zh-CN.json";
import ja from "./locales/ja.json";
import ko from "./locales/ko.json";

export type Lang = "en" | "es" | "fr" | "sv" | "zh-CN" | "ja" | "ko";

/** In the order shown in the language pickers; each name is written in its own language. */
export const LANGUAGES: { code: Lang; name: string; english: string }[] = [
  { code: "en", name: "English", english: "English" },
  { code: "es", name: "Español", english: "Spanish" },
  { code: "fr", name: "Français", english: "French" },
  { code: "sv", name: "Svenska", english: "Swedish" },
  { code: "zh-CN", name: "简体中文", english: "Chinese (Simplified)" },
  { code: "ja", name: "日本語", english: "Japanese" },
  { code: "ko", name: "한국어", english: "Korean" },
];

export const CATALOGS: Record<Exclude<Lang, "en">, Record<string, string>> = {
  es, fr, sv, "zh-CN": zhCN, ja, ko,
};

const STORAGE_KEY = "wumin.language";
let current: Lang = "en";
const listeners = new Set<() => void>();

export function isLang(x: unknown): x is Lang {
  return typeof x === "string" && LANGUAGES.some((l) => l.code === x);
}

/** The best match for the computer's own language, used until the user picks one. */
export function systemLanguage(list: readonly string[] = typeof navigator !== "undefined" ? navigator.languages ?? [navigator.language] : []): Lang {
  for (const raw of list) {
    const l = (raw || "").toLowerCase();
    if (l.startsWith("zh")) return "zh-CN";
    const base = l.split("-")[0];
    const hit = LANGUAGES.find((x) => x.code === base);
    if (hit) return hit.code;
  }
  return "en";
}

export function storedLanguage(): Lang | null {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    return isLang(v) ? v : null;
  } catch {
    return null;
  }
}

export function getLanguage(): Lang {
  return current;
}

export function setLanguage(lang: Lang): void {
  if (!isLang(lang)) return;
  try { localStorage.setItem(STORAGE_KEY, lang); } catch { /* storage can be unavailable */ }
  if (lang === current) return;
  current = lang;
  if (typeof document !== "undefined") document.documentElement.lang = lang;
  listeners.forEach((f) => f());
}

/** Re-render when the language changes. */
export function useLanguage(): Lang {
  return useSyncExternalStore((f) => { listeners.add(f); return () => listeners.delete(f); }, () => current, () => current);
}

function fill(s: string, vars?: Record<string, string | number | null | undefined>): string {
  if (!vars) return s;
  return s.replace(/\{(\w+)\}/g, (m, k) => (k in vars && vars[k] != null ? String(vars[k]) : m));
}

/** Translate English UI text. */
export function t(en: string, vars?: Record<string, string | number | null | undefined>): string {
  const cat = current === "en" ? undefined : CATALOGS[current];
  const s = (cat && cat[en]) || en;
  return fill(s, vars);
}

/** Mark English text for translation without translating it yet (module-level constants); call t() when showing it. */
export function tx<T extends string>(en: T): T {
  return en;
}

/** "one" form when the language uses it for n, else "other". */
export function pluralOne(n: number, lang: Lang = current): boolean {
  if (lang === "zh-CN" || lang === "ja" || lang === "ko") return false;
  if (lang === "fr") return n === 0 || n === 1;
  return n === 1;
}

export function tp(n: number, one: string, other: string, vars?: Record<string, string | number>): string {
  const useOne = pluralOne(n);
  // languages without a singular form translate the "other" key only
  return t(useOne ? one : other, { n, ...vars });
}

/** Numbers in the user's language (1 234,5 / 1,234.5). */
export function num(n: number, opts?: Intl.NumberFormatOptions): string {
  try { return new Intl.NumberFormat(current, opts).format(n); } catch { return String(n); }
}

/** Initialise once, before the first render. */
export function initLanguage(): Lang {
  const l = storedLanguage() ?? systemLanguage();
  current = l;
  if (typeof document !== "undefined") document.documentElement.lang = l;
  return l;
}
