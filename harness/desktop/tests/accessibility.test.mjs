// A screen reader reads the window however the app was started (src/accessibility.ts).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ACCESSIBILITY_SWITCH, readableWindow } from "../out/accessibility.js";

function commandLine(...given) {
  const set = [...given];
  return { set, hasSwitch: (name) => set.includes(name), appendSwitch: (name) => set.push(name) };
}

test("Linux gets the switch once, whoever set it first", () => {
  const bare = commandLine();
  readableWindow(bare, "linux");
  assert.deepEqual(bare.set, [ACCESSIBILITY_SWITCH]);
  const script = commandLine(ACCESSIBILITY_SWITCH);
  readableWindow(script, "linux");
  assert.deepEqual(script.set, [ACCESSIBILITY_SWITCH]);
});

test("macOS and Windows say themselves that a screen reader runs", () => {
  for (const platform of ["darwin", "win32"]) {
    const line = commandLine();
    readableWindow(line, platform);
    assert.deepEqual(line.set, []);
  }
});

test("the app sets it before it is ready", () => {
  const main = readFileSync(new URL("../src/thin/main.ts", import.meta.url), "utf8");
  const at = main.indexOf("readableWindow(app.commandLine)");
  assert.ok(at > 0 && at < main.indexOf("app.whenReady()"));
});
