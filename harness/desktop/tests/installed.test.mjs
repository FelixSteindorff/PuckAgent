import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { staleInstance } from "../out/glow.js";
import { otherInstalled, readRelease, releaseId, releaseLabel } from "../out/installed.js";

function put(root, name, release) {
  mkdirSync(join(root, name, "resources"), { recursive: true });
  if (release) writeFileSync(join(root, name, "resources", "version.json"), JSON.stringify(release));
  return join(root, name, "nanomuse-desktop");
}

test("a newer Puck next to the running one is noticed, and it is the one to start", { skip: process.platform === "win32" }, () => {
  const root = mkdtempSync(join(tmpdir(), "puck-installed-"));
  try {
    const old = put(root, "1.1.0+18", { version: "1.1.0", build: 18, base: "1.0.12" });
    const next = put(root, "1.1.0+19", { version: "1.1.0", build: 19 });
    const link = join(root, "current");
    symlinkSync("1.1.0+18", link);
    const running = readRelease(join(root, "1.1.0+18", "resources"));
    assert.equal(releaseId(running), "1.1.0+18");
    assert.equal(releaseLabel(running), "1.1.0, Build 18");
    assert.equal(otherInstalled(running, old), undefined);
    unlinkSync(link);
    symlinkSync("1.1.0+19", link);
    assert.deepEqual(otherInstalled(running, old), { version: "1.1.0", build: 19, exec: next });
    // back to one from before 1.1.0, which has no version.json: its folder says it
    const before = put(root, "1.0.12-11");
    unlinkSync(link);
    symlinkSync("1.0.12-11", link);
    assert.deepEqual(otherInstalled(running, old), { version: "1.0.12", exec: before });
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a package that replaced the files of the running app is noticed too", () => {
  const root = mkdtempSync(join(tmpdir(), "puck-installed-"));
  try {
    const exec = put(root, "Puck", { version: "1.1.0", build: 18 });
    const running = readRelease(join(root, "Puck", "resources"));
    assert.equal(otherInstalled(running, exec), undefined);
    put(root, "Puck", { version: "1.2.0", build: 25 });
    assert.deepEqual(otherInstalled(running, exec), { version: "1.2.0", build: 25, exec });
    writeFileSync(join(root, "Puck", "resources", "version.json"), "{"); // half written
    assert.equal(otherInstalled(running, exec), undefined);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("the same version with another build is another Puck for the running one", () => {
  assert.equal(staleInstance("1.1.0+18", { version: "1.1.0+19" }), true);
  assert.equal(staleInstance("1.1.0+18", { version: "1.1.0+18" }), false);
});

test("a preview carries its commit, so two states with one build number are told apart", () => {
  const root = mkdtempSync(join(tmpdir(), "puck-installed-"));
  try {
    const exec = put(root, "Puck", { version: "1.1.0", build: 23, mark: "4276f7975" });
    const running = readRelease(join(root, "Puck", "resources"));
    assert.equal(releaseId(running), "1.1.0+23.4276f7975");
    assert.equal(releaseLabel(running), "1.1.0, Build 23 (4276f7975)");
    put(root, "Puck", { version: "1.1.0", build: 23, mark: "aa0422bea" });
    assert.equal(otherInstalled(running, exec).mark, "aa0422bea");
    put(root, "Puck", { version: "1.1.0", build: 23, mark: "../x" });
    assert.equal(readRelease(join(root, "Puck", "resources")).mark, undefined);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
