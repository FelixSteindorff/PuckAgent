import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { isMissingPage, reloadForUpdate } from "./new-version";

describe("a page left open over an update", () => {
  beforeEach(() => {
    const kept = new Map<string, string>();
    vi.stubGlobal("sessionStorage", {
      getItem: (k: string) => kept.get(k) ?? null,
      setItem: (k: string, v: string) => void kept.set(k, v),
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  it("knows a missing page file in every browser's words", () => {
    expect(isMissingPage(new TypeError("error loading dynamically imported module: https://x/assets/a.js"))).toBe(true);
    expect(isMissingPage(new TypeError("Failed to fetch dynamically imported module: https://x/assets/a.js"))).toBe(true);
    expect(isMissingPage(new TypeError("Importing a module script failed."))).toBe(true);
    expect(isMissingPage(new Error("x is undefined"))).toBe(false);
  });

  it("reloads once, not in a circle", () => {
    const reload = vi.fn();
    expect(reloadForUpdate("memory", 1_000_000, reload)).toBe(true);
    expect(reloadForUpdate("memory", 1_005_000, reload)).toBe(false);
    expect(reloadForUpdate("memory", 1_100_000, reload)).toBe(true);
    expect(reload).toHaveBeenCalledTimes(2);
    expect(reload).toHaveBeenCalledWith("memory");
  });
});
