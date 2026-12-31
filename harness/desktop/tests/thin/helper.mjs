// "Puck may use this computer", the whole way: a real relay, a real server, the app with its window,
// the helper it starts, and what a screen reader finds. Run it through helper.sh.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { kit, program, root, sleep } from "./app.mjs";

if (!process.env.PUCK_TREE_BUS) throw new Error("run tests/thin/helper.sh");
const python = process.env.PUCK_PYTHON ?? join(root, "..", "..", ".venv", "bin", "python");
const KEYRING = process.env.PUCK_KEYRING ? [] : ["--password-store=basic"];
const work = mkdtempSync(join(tmpdir(), "puck-helper-"));
const { App } = kit(work, program, true);
const x = (...args) => {
  try {
    return execFileSync("xdotool", args, { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim();
  } catch {
    return "";
  }
};
const seen = (title) => x("search", "--onlyvisible", "--name", title).split("\n").filter(Boolean);
async function wait(what, find, ms = 12_000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const found = await find();
    if (found) return found;
    await sleep(100);
  }
  throw new Error(`waited for: ${what}; notifications: ${JSON.stringify(notes)}`);
}

// ---- the notifications, the relay and the server ------------------------------------------------
const notes = [];
const desk = spawn("python3", [join(root, "tests/thin/notifications.py")], { stdio: ["pipe", "pipe", "inherit"] });
createInterface({ input: desk.stdout }).on("line", (line) => notes.push(JSON.parse(line)));
mkdirSync(join(work, "server"));
const server = spawn(python, [join(root, "tests/thin/helper_server.py"), join(work, "server")], { stdio: ["pipe", "pipe", "pipe"], env: { ...process.env, PYTHONPATH: join(root, "..", "..") } });
let link;
let errors = "";
const waiting = new Map();
server.stderr.on("data", (data) => (errors = (errors + data).slice(-3_000)));
createInterface({ input: server.stdout }).on("line", (line) => {
  if (!line.startsWith("@")) return;
  const said = JSON.parse(line.slice(1));
  if (said.ready) link = said.ready;
  else waiting.get(said.id)?.(said);
});
let last = 0;
const ask = (message) => new Promise((done) => {
  const id = (last += 1);
  waiting.set(id, done);
  server.stdin.write(`${JSON.stringify({ id, ...message })}\n`);
});
const call = (action, args = {}) => ask({ call: action, args });

let passed = 0;
async function check(name, run) {
  await run();
  passed += 1;
  console.log(`ok ${passed} - ${name}`);
}
const app = new App("app");
const files = join(work, "files");
mkdirSync(files);
writeFileSync(join(files, "old.txt"), "before");
const state = () => app.run("document.getElementById('computer-state').textContent", "settings.html");
const level = () => app.run("document.getElementById('computer-level').textContent", "settings.html");
const press = (id, page) => app.run(`document.getElementById(${JSON.stringify(id)}).click()`, page).catch(() => undefined);
const asked = async (part = "text") => app.until(`document.activeElement?.id === "deny" && document.getElementById(${JSON.stringify(part)}).textContent`, "the question", 12_000, "allow.html");
const gone = () => wait("the question gone", async () => (await app.pages("allow.html")).length === 0);
const helpers = () => execFileSync("ps", ["-eo", "pid=,args="], { encoding: "utf8" }).split("\n").filter((line) => /nanomuse\.helper|puck-helper$/.test(line)).map((line) => Number.parseInt(line, 10));
const sessions = async () => (await ask({ sessions: true })).body;

try {
  await wait("the server", () => link ?? (server.exitCode !== null && assert.fail(errors)), 40_000);
  // a keyring started for this test would ask for a password
  await app.open(...KEYRING);
  await app.connect(link);
  await app.until(`location.origin === ${JSON.stringify(new URL(link).origin)} && document.readyState === "complete"`, "the web app");
  const before = (await sessions()).length;

  await check("off at the start: no program, no key, no device", async () => {
    assert.deepEqual(helpers(), []);
    assert.equal((await call("info")).error, "device_offline");
    x("windowfocus", "--sync", seen("^(.* · )?Puck$")[0]);
    x("key", "ctrl+comma");
    await app.until("document.getElementById('useComputer')?.checked === false && document.getElementById('computer-state').textContent", "the settings", 8_000, "settings.html");
    assert.match(await state(), /^Off\./);
    assert.equal(await app.run("document.getElementById('computer-buttons').hidden", "settings.html"), true);
  });

  await check("on: the key comes from the server, the helper connects, the level is Cautious", async () => {
    await press("useComputer", "settings.html");
    await wait("connected", async () => /^On and connected/.test(await state()), 20_000);
    assert.match(await level(), /Cautious\.$/);
    const info = await call("info");
    assert.deepEqual([info.body.helper, info.body.level], [true, "cautious"]);
    assert.equal((await sessions()).length, before + 1);
    assert.ok(!app.log().includes(JSON.parse(readFileSync(join(app.home, "computer-key.json"), "utf8")).plain?.now.key ?? "no plain key"));
  });

  const run = { command: "echo done > made.txt; cat old.txt", cwd: files, task: "t1" };
  await check("a question takes no focus, is said without its content, and a screen reader finds all of it", async () => {
    const main = seen("^(.* · )?Puck$")[0];
    x("windowfocus", "--sync", main);
    const focus = x("getwindowfocus");
    const answer = call("shell", run);
    assert.match(await asked(), /cat old\.txt$/);
    await sleep(500);
    assert.equal(x("getwindowfocus"), focus, "the focus stays where it was");
    const note = await wait("the notification", () => notes.findLast((n) => n.kind === "shown" && n.title.includes("Allow Puck")));
    assert.ok(!note.body.includes("old.txt"));
    const tree = execFileSync("python3", [join(root, "tests/thin/helper_tree.py"), "Allow Puck"], { encoding: "utf8", env: { ...process.env, DBUS_SESSION_BUS_ADDRESS: process.env.PUCK_TREE_BUS, AT_SPI_BUS_ADDRESS: process.env.PUCK_TREE_BUS } });
    assert.match(tree, /heading \| Allow Puck to do this on /);
    const button = tree.split("\n").find((line) => /button \| Do not allow \| focused/.test(line));
    assert.ok(button?.includes("cat old.txt") && button.includes("same task"), tree);
    assert.match(tree, /button \| Allow \|/);
    desk.stdin.write(`${note.id}\n`);
    await wait("the notification leads to the window", () => x("getwindowfocus") !== focus);
    x("key", "Return");
    const done = await answer;
    assert.deepEqual([done.ok, done.error], [false, "not_allowed"], "Enter on the first button is a no");
    await gone();
    assert.equal(existsSync(join(files, "made.txt")), false);
  });

  await check("the menu leads to the question by keyboard, Tab and Enter allow it", async () => {
    const answer = call("shell", { ...run, task: "t2" });
    await asked();
    x("windowfocus", "--sync", seen("^(.* · )?Puck$")[0]);
    x("key", "ctrl+shift+a");
    await wait("the focus in the question", () => app.run("document.hasFocus()", "allow.html"));
    x("key", "Tab");
    await sleep(200);
    x("key", "Return");
    const done = await answer;
    assert.deepEqual([done.ok, done.body?.stdout], [true, "before"], JSON.stringify(done));
    assert.equal(readFileSync(join(files, "made.txt"), "utf8"), "done\n");
    await gone();
    assert.equal((await call("shell", { ...run, task: "t2" })).ok, true, "the yes holds for the task");
  });

  await check("Escape and closing the window are a no", async () => {
    for (const no of [() => app.run("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))", "allow.html"), () => app.run("window.puckWindow.close()", "allow.html")]) {
      const answer = call("file.put", { path: join(files, "new.txt"), data: "eA==" });
      await asked();
      await no().catch(() => undefined);
      assert.equal((await answer).error, "not_allowed");
      await gone();
    }
    assert.equal(existsSync(join(files, "new.txt")), false);
  });

  await check("what belongs to the app stays closed, without a question", async () => {
    for (const [action, args] of [["file.get", { path: join(app.home, "settings.json") }], ["files", { path: app.home }], ["file.get", { path: join(app.home, "computer-key.json") }], ["shell", { command: `cat ${app.home}/computer-key.json`, cwd: files }]]) assert.equal((await call(action, args)).error, "forbidden", action);
    assert.equal((await app.pages("allow.html")).length, 0);
  });

  await check("a freer level waits for one yes, and the settings can take it over", async () => {
    await ask({ level: "auto" });
    assert.match(await asked(), /Independent/);
    await press("deny", "allow.html");
    await gone();
    await wait("both levels", async () => /Cautious\. Your server wants Independent\./.test(await level()));
    await press("acceptLevel", "settings.html");
    await wait("the new level", async () => /Independent\.$/.test(await level()));
    const done = await call("file.put", { path: join(files, "old.txt"), data: "bmV3", force: true });
    assert.equal(readFileSync(done.body.copy, "utf8"), "before");
    assert.equal(readFileSync(join(files, "old.txt"), "utf8"), "new");
    await ask({ level: "strict" });
    await wait("careful again at once", async () => /Cautious\.$/.test(await level()));
  });

  await check("a helper that ends is started again, and a question goes with it", async () => {
    const answer = call("shell", { ...run, task: "t3" });
    await asked();
    const [pid] = helpers();
    process.kill(pid, "SIGKILL");
    assert.equal((await answer).ok, false);
    await gone();
    await wait("another one", () => helpers().some((one) => one !== pid));
    await wait("connected again", async () => (await call("info")).ok, 20_000);
  });

  await check("off: no program, no key here, none at the relay", async () => {
    await press("useComputer", "settings.html");
    await wait("the program gone", () => helpers().length === 0);
    await wait("signed out", async () => (await sessions()).length === before);
    assert.match(await state(), /^Off\./);
    assert.deepEqual(readdirSync(app.home).filter((name) => name.startsWith("computer-key")), []);
    assert.equal((await call("info")).error, "device_offline");
  });

  await check("signed out from elsewhere: the switch goes off by itself and says so", async () => {
    await press("useComputer", "settings.html");
    await wait("connected", async () => /^On and connected/.test(await state()), 20_000);
    const mine = (await sessions()).find((s) => s.via === "session" || s.hub_device_id === JSON.parse(readFileSync(join(app.home, "settings.json"), "utf8")).computerId) ?? (await sessions()).at(-1);
    await ask({ sign_out: mine.prefix });
    await wait("off", async () => /^Off\./.test(await state()), 20_000);
    assert.equal(await app.run("document.getElementById('useComputer').checked", "settings.html"), false);
    await wait("the word about it", () => notes.some((n) => n.kind === "shown" && n.title.includes("may no longer use")));
    assert.deepEqual(helpers(), []);
  });

  await check("the end of the app is the end of the helper; the switch stays on", async () => {
    await press("useComputer", "settings.html");
    await wait("connected", async () => /^On and connected/.test(await state()), 20_000);
    await app.close();
    await wait("the program gone", () => helpers().length === 0);
    await app.open("--hidden", ...KEYRING);
    await wait("back without a window", async () => (await call("info")).ok, 20_000);
  });
  console.log(`${passed} checks passed`);
} catch (exc) {
  console.log(`not ok ${passed + 1} - ${exc.stack}`);
  console.log(app.log().slice(-3_000));
  console.log(errors);
  process.exitCode = 1;
} finally {
  await app.close();
  server.stdin.end();
  desk.stdin.end();
  setTimeout(() => process.exit(), 4_000);
  await new Promise((done) => server.once("exit", done));
  process.exit();
}
