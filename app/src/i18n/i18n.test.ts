import { afterEach, describe, expect, it } from "vitest";
import strings from "./strings.json";
import keep from "../../../tools/i18n/keep_english.json";
import { CATALOGS, LANGUAGES, pluralOne, setLanguage, systemLanguage, t, tp } from "./index";

const KEEP = new Set<string>(keep);
const placeholders = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort().join(",");

afterEach(() => setLanguage("en"));

describe("catalogs", () => {
  it("has a catalog for every language but English", () => {
    expect(Object.keys(CATALOGS).sort()).toEqual(LANGUAGES.map((l) => l.code).filter((c) => c !== "en").sort());
  });

  for (const [lang, cat] of Object.entries(CATALOGS)) {
    it(`${lang} translates every UI string (or keeps it in English on purpose)`, () => {
      const missing = (strings as string[]).filter((s) => !(s in cat) && !KEEP.has(s));
      expect(missing).toEqual([]);
    });

    it(`${lang} keeps the same {placeholders}`, () => {
      const bad = Object.entries(cat).filter(([en, tr]) => placeholders(en) !== placeholders(tr)).map(([en]) => en);
      expect(bad).toEqual([]);
    });

    it(`${lang} has no stale or empty entries`, () => {
      const known = new Set(strings as string[]);
      expect(Object.keys(cat).filter((k) => !known.has(k))).toEqual([]);
      expect(Object.entries(cat).filter(([, v]) => !v.trim()).map(([k]) => k)).toEqual([]);
    });
  }
});

describe("t and tp", () => {
  it("translates and fills variables", () => {
    setLanguage("sv");
    expect(t("Your styles")).toBe("Dina stilar");
    expect(t("{done} of {total}", { done: 2, total: 5 })).toBe("2 av 5");
  });

  it("falls back to English for unknown text", () => {
    setLanguage("ja");
    expect(t("Not a catalog string {x}", { x: 1 })).toBe("Not a catalog string 1");
  });

  it("uses each language's plural rule", () => {
    expect(pluralOne(1, "en")).toBe(true);
    expect(pluralOne(0, "fr")).toBe(true);
    expect(pluralOne(1, "ja")).toBe(false);
    setLanguage("ko");
    expect(tp(1, "{n} reaction", "{n} reactions")).toBe("반응 1개");
  });

  it("picks the computer's language", () => {
    expect(systemLanguage(["zh-TW"])).toBe("zh-CN");
    expect(systemLanguage(["sv-SE", "en"])).toBe("sv");
    expect(systemLanguage(["de-DE"])).toBe("en");
  });
});
