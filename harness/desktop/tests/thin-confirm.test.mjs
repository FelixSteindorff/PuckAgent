// The PIN window's side of buying and deleting: sealed as the server reads it, asked about exactly
// what waits, and the word to the helper on this computer.
import assert from "node:assert/strict";
import { createCipheriv, createDecipheriv, createECDH, hkdfSync } from "node:crypto";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { acceptVault, acceptWish, ConfirmDesk } from "../out/thin/confirm.js";
import { seal } from "../out/thin/seal.js";
import { acceptSettings } from "../out/thin/settings.js";

const examples = JSON.parse(readFileSync(new URL("../../../tresor/tests/examples.json", import.meta.url), "utf8"));
const raw = (text) => Buffer.from(text, "base64url");

test("seals the bytes the server, the browser and the iPhone are held to", () => {
  for (const one of examples.seals) {
    const { message, open } = seal(examples.guard.key, JSON.parse(one.body), "puck-tresor-1", one.code, { private: raw(one.private), nonce: raw(one.message.nonce) });
    assert.deepEqual(message, { key: one.message.key, nonce: one.message.nonce, data: one.message.data });
    assert.deepEqual(open(one.answer), JSON.parse(one.answer_text));
  }
});

/** The server's half, with one step that waits. */
function world(view = {}) {
  const keys = createECDH("prime256v1");
  const key = keys.generateKeys().toString("base64url");
  const w = {
    view: { id: "s", key, active: true, pin: true, pin_locked: false, ...view },
    step: { kind: "destroy", summary: "on Desk: rm -rf ~/old", command: "rm -rf ~/old", folder: "/home", device: "pc-1" },
    calls: [], agreed: [], time: 1_000_000, windows: 0, known: undefined, texts: 0,
    answers: { confirm: () => ({ confirmed: true }), change: () => w.view },
  };
  const text = (step) => ({ nonce: `n${(w.texts += 1)}`, seconds: 300, details: JSON.stringify({ nonce: `n${w.texts}`, until: w.texts, ...step }) });
  w.answers.step = () => text(w.step);
  w.answers.begin = () => text({ name: "Laptop" });
  w.desk = new ConfirmDesk({
    call: async (message) => {
      if (!message) return { status: 200, body: w.view };
      const sender = raw(message.key);
      const own = Buffer.from(hkdfSync("sha256", keys.computeSecret(sender), "", Buffer.concat([Buffer.from("puck-confirm-1"), sender, raw(key)]), 64));
      const data = raw(message.data);
      const plain = createDecipheriv("aes-256-gcm", own.subarray(0, 32), raw(message.nonce));
      plain.setAuthTag(data.subarray(-16));
      const body = JSON.parse(plain.update(data.subarray(0, -16), undefined, "utf8") + plain.final("utf8"));
      w.calls.push(body);
      const nonce = Buffer.alloc(12, 7);
      const back = createCipheriv("aes-256-gcm", own.subarray(32), nonce);
      const sealed = Buffer.concat([back.update(JSON.stringify(w.answers[body.call](body))), back.final(), back.getAuthTag()]);
      return { status: 200, body: { nonce: nonce.toString("base64url"), data: sealed.toString("base64url") } };
    },
    knownKey: () => w.known,
    keepKey: (one) => (w.known = one),
    open: (closed) => ((w.windows += 1), (w.closed = closed)),
    close: () => (w.windows -= 1),
    computer: () => "pc-1",
    agreed: (command, folder, yes) => w.agreed.push([command, folder, yes]),
    now: () => w.time,
  });
  return w;
}
const settled = () => new Promise((done) => setTimeout(done, 5));

test("a step is shown whole and confirmed once; a wrong PIN says how many tries are left", async () => {
  const w = world();
  const outcome = w.desk.step("c1");
  await settled();
  assert.equal(w.desk.shown().step.command, "rm -rf ~/old");
  assert.equal(w.windows, 1);
  w.answers.confirm = () => ({ error: "wrong_pin", left: 4 });
  assert.deepEqual(await w.desk.send("wrong-1", "", false), { error: "wrong_pin", left: 4 });
  assert.equal(w.windows, 1);
  w.answers.confirm = () => ({ confirmed: true });
  assert.deepEqual(await w.desk.send("83-tulip", "", false), { ok: true });
  assert.deepEqual(await outcome, { how: "confirmed" });
  assert.deepEqual(w.calls.at(-1), { call: "confirm", id: "c1", nonce: "n1", proof: { kind: "pin", pin: "83-tulip" } });
  // the helper on this computer hears it before the command can arrive, and that a wrong PIN was no yes
  assert.deepEqual(w.agreed, [["rm -rf ~/old", "/home", true], ["rm -rf ~/old", "/home", false], ["rm -rf ~/old", "/home", true]]);
  assert.equal(w.windows, 0);
  assert.deepEqual(await w.desk.send("83-tulip", "", false), { error: "too_late" });
});

test("a command for another computer is none of this helper's business", async () => {
  const w = world();
  w.step.device = "pc-2";
  void w.desk.step("c1");
  await settled();
  await w.desk.send("83-tulip", "", false);
  assert.deepEqual(w.agreed, []);
});

test("an old text is replaced without a word, and a step that has changed is not confirmed", async () => {
  const w = world();
  void w.desk.step("c1");
  await settled();
  w.time += 290_000;
  w.answers.confirm = () => ({ error: "wrong_pin", left: 4 });
  await w.desk.send("wrong-1", "", false);
  assert.equal(w.calls.at(-1).nonce, "n2");
  w.time += 290_000;
  w.step.command = "rm -rf ~/new";
  assert.deepEqual(await w.desk.send("83-tulip", "", false), { error: "changed" });
  assert.equal(w.calls.filter((c) => c.call === "confirm").length, 1);
});

test("closing answers nothing, and an answer from elsewhere closes the window", async () => {
  const w = world();
  const left = w.desk.step("c1");
  await settled();
  w.closed();
  assert.deepEqual(await left, { how: "left" });
  const over = w.desk.step("c1");
  await settled();
  assert.equal(w.desk.over("c2"), false);
  assert.equal(w.desk.over("c1"), true);
  assert.deepEqual(await over, { how: "over" });
  assert.ok(!w.calls.some((c) => c.call === "confirm"));
});

test("without a PIN the page goes on by itself", async () => {
  assert.deepEqual(await world({ active: false, pin: false }).desk.step("c1"), { how: "plain" });
  for (const view of [{ pin: false }, { pin_locked: true }, { damaged: true }]) assert.deepEqual(await world(view).desk.step("c1"), { how: "other" });
});

test("a server with another key than before gets no PIN until the person says that it is right", async () => {
  const w = world();
  w.known = "another";
  const outcome = w.desk.step("c1");
  await settled();
  assert.equal(w.desk.shown().otherKey, true);
  const before = w.calls.length;
  assert.deepEqual(await w.desk.send("83-tulip", "", false), { error: "other_key" });
  assert.equal(w.calls.length, before);
  await w.desk.send("83-tulip", "", true);
  assert.deepEqual(await outcome, { how: "confirmed" });
  assert.equal(w.known, w.view.key);
});

test("the first PIN needs no proof, every change after it does", async () => {
  const w = world({ active: false, pin: false });
  const first = w.desk.change({ what: "pin" });
  await settled();
  assert.equal(w.desk.shown().current, false);
  await w.desk.send("", "83-tulip", false);
  assert.deepEqual(await first, { how: "changed" });
  assert.deepEqual(w.calls.at(-1), { call: "change", what: "pin", nonce: "n1", pin: "83-tulip" });
  w.view = { ...w.view, active: true, pin: true };
  void w.desk.change({ what: "remove", kind: "passkeys", id: "p1" });
  await settled();
  assert.deepEqual([w.desk.shown().name, w.desk.shown().current], ["Laptop", true]);
  await w.desk.send("83-tulip", "", false);
  assert.deepEqual(w.calls.at(-1), { call: "change", what: "remove", kind: "passkeys", id: "p1", nonce: "n2", proof: { kind: "pin", pin: "83-tulip" } });
});

test("the page can wish for these changes only, and the key is kept with its server", () => {
  assert.deepEqual(acceptWish({ what: "pin", pin: "123456" }), { what: "pin" });
  assert.deepEqual(acceptWish({ what: "remove", kind: "devices", id: "d" }), { what: "remove", kind: "devices", id: "d" });
  for (const bad of [null, "pin", {}, { what: "passkey" }, { what: "device" }, { what: "remove", kind: "key" }]) assert.equal(acceptWish(bad), undefined);
  const confirmKey = { origin: "https://puck.example.org", key: "B".repeat(87) };
  assert.deepEqual(acceptSettings({ confirmKey }).confirmKey, confirmKey);
  for (const bad of [{ ...confirmKey, key: "<b>" }, { ...confirmKey, origin: "file:///x" }, 5]) assert.equal(acceptSettings({ confirmKey: bad }).confirmKey, undefined);
});

test("a command that is shown only in part says so, and the helper asks for it again", async () => {
  const w = world();
  w.step.command_cut = true;
  void w.desk.step("c1");
  await settled();
  assert.equal(w.desk.shown().step.cut, true);
  await w.desk.send("83-tulip", "", false);
  assert.deepEqual(w.agreed, []);
});

const guard = createECDH("prime256v1");
const guardKey = guard.generateKeys().toString("base64url");
const vault = { id: "g", key: guardKey, client: "word" };
/** What only the guard of the password vault can read. */
function inside(proof) {
  assert.equal(proof.kind, "tresor");
  const { key, nonce, data } = proof.sealed;
  const own = Buffer.from(hkdfSync("sha256", guard.computeSecret(raw(key)), "", Buffer.concat([Buffer.from("puck-confirm-1"), raw(key), raw(guardKey)]), 64));
  const plain = createDecipheriv("aes-256-gcm", own.subarray(0, 32), raw(nonce));
  plain.setAuthTag(raw(data).subarray(-16));
  return JSON.parse(plain.update(raw(data).subarray(0, -16), undefined, "utf8") + plain.final("utf8"));
}

test("the vault's PIN is sealed for its guard and for this text", async () => {
  const w = world({ tresor: { id: "g", key: guardKey } });
  assert.deepEqual(await w.desk.step("c1"), { how: "other" }); // a page that is not connected to it
  assert.deepEqual(await w.desk.step("c1", { ...vault, id: "another" }), { how: "other" });
  void w.desk.step("c1", vault);
  await settled();
  assert.equal(w.desk.shown().vault, true);
  assert.deepEqual(await w.desk.send("olive-52", "", false), { ok: true });
  const sent = inside(w.calls.at(-1).proof);
  assert.deepEqual([sent.client, sent.proof], ["word", { kind: "pin", pin: "olive-52" }]);
  assert.equal(raw(sent.about).length, 32);
  assert.equal(w.known, guardKey);
});

test("changing to the vault asks what is there, and afterwards its key is the known one", async () => {
  const w = world({ active: false, pin: false });
  const text = w.answers.begin;
  w.answers.begin = () => ({ ...text(), means: { id: "g", key: guardKey, pin: true, pin_locked: false } });
  void w.desk.change({ what: "tresor" }, vault);
  await settled();
  assert.deepEqual([w.desk.shown().mode, w.desk.shown().vault], ["tresor", true]);
  await w.desk.send("olive-52", "", false);
  assert.equal(inside(w.calls.at(-1).proof).proof.pin, "olive-52");
  assert.equal(w.known, guardKey);
  // with a PIN of its own it is that one, and no word is lost about another key afterwards
  const own = world();
  own.answers.begin = w.answers.begin;
  void own.desk.change({ what: "tresor" }, vault);
  await settled();
  await own.desk.send("83-tulip", "", false);
  assert.deepEqual(own.calls.at(-1).proof, { kind: "pin", pin: "83-tulip" });
  own.view.tresor = { id: "g", key: guardKey };
  void own.desk.change({ what: "remove", kind: "tresor", id: "" }, vault);
  await settled();
  assert.equal(own.desk.shown().otherKey, false);
  await own.desk.send("olive-52", "", false);
  assert.equal(own.known, own.view.key);
  assert.equal(acceptVault({ id: "g", key: "x", client: "word" }), undefined);
});
