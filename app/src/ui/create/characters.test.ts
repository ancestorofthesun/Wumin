import { describe, expect, it } from "vitest";
import { withWord } from "./Characters";

describe("character summary", () => {
  it("adds the word only when the description doesn't already say it", () => {
    expect(withWord("black", (v) => `${v} hair`)).toBe("black hair");
    expect(withWord("long black hair in a ponytail", (v) => `${v} hair`)).toBe("long black hair in a ponytail");
    expect(withWord("黑色长发，高马尾", (v) => `${v}头发`)).toBe("黑色长发，高马尾");
    expect(withWord("黒", (v) => `${v}の髪`)).toBe("黒の髪");
    expect(withWord("黒髪のロング", (v) => `${v}の髪`)).toBe("黒髪のロング");
  });
});
