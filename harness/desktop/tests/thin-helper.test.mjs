// The app's side of the helper without a window: the key, the switch, the questions, the end.
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, readdirSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { HelperHost, RENEW_BEFORE } from "../out/thin/helper.js";
import { acceptIssued, KeyFile } from "../out/thin/helper-key.js";

const DAY = 86_400_000;
const origin = "https://puck.example.org";
const issued = (more = {}) => ({ api_key: "k1", expires_at: 90 * 86_400, base_url: "https://relay.example.org/", hub: "wss://relay.example.org/v1/hub", server: "server-1", ...more });

test("a key is taken only whole and with real addresses", () => {
  assert.deepEqual(acceptIssued(issued(), origin), { key: "k1", ends: 90 * DAY, base: "https://relay.example.org", hub: "wss://relay.example.org/v1/hub", server: "server-1", origin });
  for (const bad of [null, "x", {}, issued({ api_key: "" }), issued({ api_key: 5 }), issued({ expires_at: "soon" }), issued({ hub: "https://relay.example.org" }), issued({ base_url: "file:///etc" }), issued({ server: "" })]) assert.equal(acceptIssued(bad, origin), undefined);
});

const folder = async (run) => {
  const home = mkdtempSync(join(tmpdir(), "puck-key-"));
  try {
    await run(home);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
};
const ring = { possible: async () => true, seal: async (text) => Buffer.from(text).reverse().toString("base64"), open: async (sealed) => Buffer.from(sealed, "base64").reverse().toString() };

for (const [name, safe] of [["the keyring", ring], ["a private file", { ...ring, possible: async () => false }]]) {
  test(`the key is kept in ${name}, and an old one leaves nothing behind`, () => folder(async (home) => {
    const file = new KeyFile(home, safe);
    const one = acceptIssued(issued({ api_key: "first-key" }), origin);
    await file.load();
    await file.set(one);
    const again = new KeyFile(home, safe);
    await again.load();
    assert.deepEqual([again.get(), again.plain], [one, name !== "the keyring"]);
    const path = join(home, "computer-key.json");
    if (process.platform !== "win32") assert.equal(statSync(path).mode & 0o777, 0o600);
    assert.equal(readFileSync(path, "utf8").includes("first-key"), !(await safe.possible()));
    await file.set(acceptIssued(issued({ api_key: "second-key" }), origin));
    assert.deepEqual(file.over().map((k) => k.key), ["first-key"]);
    await file.signedOut("first-key");
    assert.deepEqual([file.over(), file.get().key], [[], "second-key"]);
    await file.set(undefined);
    await file.signedOut("second-key");
    assert.deepEqual(readdirSync(home), []);
  }));
}

function host(more = {}) {
  const said = { asked: [], closed: [], out: [], log: [], elsewhere: 0, ids: 0 };
  const children = [];
  const later = [];
  let now = 0;
  let on = true;
  const kept = { now: undefined, over: [] };
  const hooks = {
    spawn: (line, gone) => {
      const child = { lines: [], ended: false, killed: false, say: (message) => line(JSON.stringify(message)), raw: line, gone, write: (text) => child.lines.push(JSON.parse(text)), end: () => { child.ended = true; }, kill: () => { child.killed = true; } };
      children.push(child);
      return child;
    },
    fetchKey: async () => ({ key: acceptIssued(issued({ api_key: `k${children.length + 1}`, expires_at: now / 1000 + 90 * 86_400 }), origin) }),
    signOut: async (key) => (said.out.push(key.key), true),
    keys: {
      load: async () => undefined,
      get: () => kept.now,
      set: async (next) => { if (kept.now && kept.now.key !== next?.key) kept.over.push(kept.now); kept.now = next; },
      over: () => [...kept.over],
      signedOut: async (key) => { kept.over = kept.over.filter((k) => k.key !== key); },
    },
    enabled: () => on,
    newId: () => { said.ids += 1; },
    signedOutElsewhere: () => { said.elsewhere += 1; on = false; },
    origin: () => origin,
    start: () => ({ device: "d", name: "Desk" }),
    ask: (question) => said.asked.push(question),
    asked: (id, status) => said.closed.push([id, status]),
    changed: () => undefined,
    log: (line) => said.log.push(line),
    now: () => now,
    later: (ms, run) => { const one = { ms, run, off: false, cancel: () => { one.off = true; } }; later.push(one); return one; },
    ...more,
  };
  const it = new HelperHost(hooks);
  return { it, said, children, kept, later, switch: (value) => { on = value; }, pass: (ms) => { now += ms; }, last: () => children.at(-1) };
}

test("off, nothing runs; on, the helper gets its key over its input", async () => {
  const h = host();
  h.switch(false);
  await h.it.tick();
  assert.deepEqual([h.children.length, h.it.state], [0, "off"]);
  h.switch(true);
  await h.it.tick();
  assert.deepEqual(h.last().lines, [{ type: "start", hub: "wss://relay.example.org/v1/hub", key: "k1", server: "server-1", device: "d", name: "Desk" }]);
  assert.equal(h.it.state, "starting");
  h.last().say({ type: "state", state: "connected" });
  assert.equal(h.it.state, "on");
  await h.it.tick();
  assert.equal(h.children.length, 1, "once is enough");
  assert.ok(!h.said.log.join().includes("k1"), "no key in the log");
});

test("off again ends the program and signs its key out, later if the relay is away", async () => {
  let reachable = false;
  const h = host({ signOut: async () => reachable });
  await h.it.tick();
  h.switch(false);
  await h.it.tick();
  assert.deepEqual([h.last().ended, h.it.state, h.kept.now], [true, "off", undefined]);
  assert.equal(h.kept.over.length, 1);
  h.later.find((l) => l.ms === 3_000).run();
  assert.equal(h.last().killed, true);
  reachable = true;
  await h.it.tick();
  assert.equal(h.kept.over.length, 0);
});

test("the switch moved while the key was on its way", async () => {
  let give;
  const h = host({ fetchKey: () => new Promise((done) => { give = () => done({ key: acceptIssued(issued(), origin) }); }) });
  const first = h.it.tick();
  await new Promise((done) => setImmediate(done));
  h.switch(false);
  give();
  await first;
  assert.deepEqual([h.children.length, h.kept.now, h.it.state], [0, undefined, "off"]);
});

test("each reason for no key has its name, and a good key outlasts a missing server", async () => {
  for (const error of ["waiting", "old", "account"]) {
    const h = host({ fetchKey: async () => ({ error }) });
    await h.it.tick();
    assert.deepEqual([h.it.state, h.children.length], [error, 0]);
    assert.ok(h.later.some((l) => !l.off), "it tries again");
  }
  const none = host({ spawn: () => undefined });
  await none.it.tick();
  assert.equal(none.it.state, "missing");
});

test("a new key comes before the old one ends, and the old one goes first", async () => {
  const h = host();
  await h.it.tick();
  h.pass(90 * DAY - RENEW_BEFORE + 1);
  await h.it.tick();
  assert.deepEqual([h.children.length, h.children[0].ended, h.last().lines[0].key, h.said.out], [2, true, "k2", ["k1"]]);
  const away = host({ fetchKey: async () => (away.children.length ? { error: "waiting" } : { key: acceptIssued(issued(), origin) }) });
  await away.it.tick();
  away.pass(80 * DAY);
  await away.it.tick();
  assert.deepEqual([away.children.length, away.children[0].ended], [1, false], "still good for ten days");
  away.pass(11 * DAY);
  await away.it.tick();
  assert.deepEqual([away.children[0].ended, away.it.state], [true, "waiting"]);
});

test("a question is passed on, answered once, and closed with the program", async () => {
  const h = host();
  await h.it.tick();
  const child = h.last();
  child.say({ type: "ask", id: "q1", title: "T", text: "rm x", note: "", scope: "S", seconds: 180 });
  assert.deepEqual(h.said.asked, [{ id: "q1", title: "T", text: "rm x", note: "", scope: "S" }]);
  h.it.answer("other", true);
  h.it.answer("q1", true);
  assert.deepEqual(child.lines.slice(1), [{ type: "answer", id: "q1", allow: true }]);
  child.say({ type: "closed", id: "q1", status: "approved" });
  h.it.answer("q1", true);
  assert.equal(child.lines.length, 2);
  child.say({ type: "ask", id: "q2", title: "T" });
  child.gone("1");
  assert.deepEqual(h.said.closed, [["q1", "approved"], ["q2", "cancelled"]]);
  child.say({ type: "ask", id: "q3" });
  child.raw("no json");
  assert.equal(h.said.asked.length, 2, "an ended program asks nothing");
});

test("a program that ends is started again, more slowly each time", async () => {
  const h = host();
  await h.it.tick();
  const waits = [];
  for (let i = 0; i < 5; i += 1) {
    h.last().gone("1");
    const next = h.later.findLast((l) => !l.off);
    waits.push(next.ms);
    await h.it.tick();
  }
  assert.deepEqual(waits, [2_000, 10_000, 60_000, 300_000, 300_000]);
});

test("signed out elsewhere, the switch goes off and no new key is fetched", async () => {
  const h = host();
  await h.it.tick();
  h.last().say({ type: "state", state: "refused", detail: "bad_key" });
  await new Promise((done) => setImmediate(done));
  assert.deepEqual([h.said.elsewhere, h.it.state, h.children.length, h.kept.now], [1, "off", 1, undefined]);
});

test("an ended key is no sign-out, and a name in use is changed once", async () => {
  const h = host();
  await h.it.tick();
  h.last().say({ type: "state", state: "refused", detail: "bad_device" });
  assert.deepEqual([h.said.ids, h.children.length, h.last().lines[0].key], [1, 2, "k1"]);
  h.last().say({ type: "state", state: "connected" });
  h.pass(91 * DAY);
  h.last().say({ type: "state", state: "refused", detail: "bad_key" });
  await new Promise((done) => setImmediate(done));
  assert.deepEqual([h.said.elsewhere, h.children.length, h.it.state], [0, 3, "starting"]);
});

test("the level the server wants is shown, and nothing odd is believed", async () => {
  const h = host();
  await h.it.tick();
  h.last().say({ type: "level", level: "cautious", wanted: "balanced" });
  assert.deepEqual([h.it.level, h.it.wanted], ["cautious", "balanced"]);
  h.it.acceptLevel();
  assert.deepEqual(h.last().lines.at(-1), { type: "accept_level" });
  h.it.agreed("rm x", "/home", true);
  assert.deepEqual(h.last().lines.at(-1), { type: "agreed", command: "rm x", folder: "/home", yes: true });
  h.last().say({ type: "level", level: "free" });
  assert.equal(h.it.level, "cautious");
});

test("a locked keyring is named, and nothing starts before it opens", async () => {
  let open;
  const h = host();
  const { keys } = h.it.hooks;
  keys.load = () => new Promise((done) => { open = done; });
  const first = h.it.tick();
  h.later.find((l) => l.ms === 1_500).run();
  assert.deepEqual([h.it.state, h.children.length], ["keyring", 0]);
  open();
  await first;
  assert.equal(h.it.state, "starting");
});

test("a sealed key that cannot be opened counts as none", () => folder(async (home) => {
  const file = new KeyFile(home, ring);
  await file.load();
  await file.set(acceptIssued(issued(), origin));
  const locked = new KeyFile(home, { ...ring, open: async () => { throw new Error("locked"); } });
  await locked.load();
  assert.equal(locked.get(), undefined);
}));

test("the end of the app ends the helper and keeps switch and key", async () => {
  const h = host();
  await h.it.tick();
  h.it.close();
  await h.it.tick();
  assert.deepEqual([h.last().ended, h.children.length, h.kept.now.key, h.said.out], [true, 1, "k1", []]);
});
