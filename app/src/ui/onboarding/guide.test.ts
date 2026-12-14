import { describe, expect, it } from "vitest";
import { LANGUAGES } from "../../i18n";
import { guideSrc } from "./steps";

// every picture under public/guide, as the paths the app asks for
const FILES = new Set(Object.keys(import.meta.glob("/public/guide/**/*.jpg")).map((p) => p.replace(/^\/public/, "")));
const CALLOUTS = ["civitai-security.jpg", "civitai-api-keys.jpg", "civitai-create-key.jpg", "lmstudio-search.jpg", "lmstudio-server.jpg"];

describe("guide pictures", () => {
  it("use the chosen language's picture for pictures with callouts, and English otherwise", () => {
    expect(guideSrc("/guide/civitai-security.jpg", "en")).toBe("/guide/civitai-security.jpg");
    expect(guideSrc("/guide/civitai-security.jpg", "ja")).toBe("/guide/ja/civitai-security.jpg");
    expect(guideSrc("/guide/lmstudio-install.jpg", "ja")).toBe("/guide/lmstudio-install.jpg");
  });

  it("exist for every language Wumin speaks", () => {
    for (const { code } of LANGUAGES) {
      for (const name of CALLOUTS) {
        expect(FILES.has(guideSrc(`/guide/${name}`, code)), `${code} ${name}`).toBe(true);
      }
    }
  });
});
