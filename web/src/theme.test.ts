import { describe, expect, it } from "vitest";

// vitest hands out style sheets empty, so the file is read as it is
const fs = "node:fs";
const { readFileSync } = (await import(/* @vite-ignore */ fs)) as { readFileSync: (path: URL, encoding: string) => string };
const css = readFileSync(new URL("./index.css", import.meta.url), "utf8");

function colours(selector: string): Record<string, string> {
  const block = css.slice(css.indexOf(`${selector} {`)).split("}")[0];
  return Object.fromEntries([...block.matchAll(/--om-([\w-]+):\s*(#[0-9a-f]{6})/g)].map((m) => [m[1], m[2]]));
}
function light(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(a: string, b: string): number {
  const [x, y] = [light(a), light(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

describe.each([["light", ":root"], ["dark", 'html[data-theme="dark"]']])("%s colours", (_name, selector) => {
  const c = colours(selector);
  it.each([
    ["accent", "bg"], ["accent", "surface-2"], ["accent-fg", "accent"], ["accent-soft-fg", "accent-soft"],
    ["waiting-fg", "waiting"], ["waiting-ink", "bg"], ["waiting-ink", "surface-2"], ["muted", "bg"], ["fg", "surface-2"],
  ])("%s reads on %s", (ink, ground) => {
    expect(contrast(c[ink], c[ground])).toBeGreaterThanOrEqual(4.5);
  });
});
