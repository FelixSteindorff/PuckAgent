// The thin app with its window open, hidden and closed: notifications, the number, the key, start
// with the computer, downloads, find, settings, a newer version. Run it through background.sh.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, symlinkSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { basename, dirname, join } from "node:path";
import { kit, program, root, sleep } from "./app.mjs";

if (!process.env.DBUS_SESSION_BUS_ADDRESS || !process.env.DISPLAY) throw new Error("run tests/thin/background.sh");
const work = mkdtempSync(join(tmpdir(), "puck-back-"));
const { App, browser } = kit(work, program, true);

// ---- a server with the line for notifications -----------------------------------------------------
const lines = new Set();
let auth;
const server = createServer((req, res) => {
  const path = req.url.split("?")[0];
  if (path === "/api/health") return res.writeHead(200, { "content-type": "application/json" }).end('{"ok":true,"version":"1.1.0","auth":true}');
  const files = { "/note.txt": "x", "/run.sh": "#!/bin/sh\n", "/fake.pdf": "\x7fELF" };
  if (files[path]) return res.writeHead(200, { "content-type": "application/octet-stream", "content-disposition": `attachment; filename="${path.slice(1)}"` }).end(files[path]);
  res.writeHead(200, { "content-type": "text/html; charset=utf-8" }).end(`<!doctype html><html lang="en"><title>Puck</title><h1>Puck</h1><p>apple pear apple plum apple</p><textarea></textarea>
    <script>window.log = []; localStorage.setItem("nanomuse_token", "secret"); window.nanomuseDesktop.onQuickChat(() => log.push("quick")); addEventListener("hashchange", () => log.push(location.hash));
    navigator.serviceWorker?.addEventListener("message", (m) => log.push("open " + m.data.url));</script>`);
});
server.on("upgrade", (req, socket) => {
  if (req.url !== "/ws/notices") return socket.destroy();
  socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${createHash("sha1").update(`${req.headers["sec-websocket-key"]}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`).digest("base64")}\r\n\r\n`);
  socket.on("error", () => undefined);
  socket.on("end", () => socket.end());
  socket.on("close", () => lines.delete(socket));
  socket.once("data", (frame) => {
    const mask = frame.subarray(2, 6);
    auth = JSON.parse(Buffer.from(frame.subarray(6, 6 + (frame[1] & 127)).map((byte, i) => byte ^ mask[i % 4])).toString());
    lines.add(socket);
    say({ kind: "ready", waiting: 0 });
  });
});
function say(message) {
  const body = Buffer.from(JSON.stringify(message));
  const head = body.length < 126 ? Buffer.from([0x81, body.length]) : Buffer.from([0x81, 126, body.length >> 8, body.length & 255]);
  for (const socket of lines) socket.write(Buffer.concat([head, body]));
}
await new Promise((done) => server.listen(0, "127.0.0.1", done));
const home = `http://127.0.0.1:${server.address().port}`;

// ---- the desktop around the app --------------------------------------------------------------------
const desk = spawn("python3", [join(root, "tests/thin/notifications.py")], { stdio: ["pipe", "pipe", "inherit"] });
let notes = [];
let rest = "";
desk.stdout.on("data", (data) => {
  const parts = (rest + data).split("\n");
  rest = parts.pop();
  notes.push(...parts.map((line) => JSON.parse(line)));
});
const press = (id) => desk.stdin.write(`${id}\n`);
const shown = () => notes.filter((n) => n.kind === "shown");
async function wait(what, find, ms = 8_000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    const found = await find();
    if (found) return found;
    await sleep(100);
  }
  throw new Error(`waited for: ${what}; notifications: ${JSON.stringify(notes)}`);
}
const x = (...args) => {
  try {
    return execFileSync("xdotool", args, { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim();
  } catch {
    return "";
  }
};
/** The visible windows with exactly this title. */
const seen = (title) => x("search", "--onlyvisible", "--name", `^${title}$`).split("\n").filter(Boolean);
const main = () => seen("(.* · )?Puck")[0];
/** A real key in the main window; there is no window manager to hand out the focus. */
async function key(combination, title = "(.* · )?Puck") {
  const id = await wait(`the window ${title}`, () => seen(title)[0]);
  x("windowfocus", "--sync", id);
  await sleep(150);
  x("key", combination);
}
const away = () => x("windowfocus", "--sync", x("search", "--name", "^other$").split("\n")[0]);

let passed = 0;
async function check(name, run) {
  await run();
  passed += 1;
  console.log(`ok ${passed} - ${name}`);
}
const notice = (tag, body, url = "/") => ({ kind: "notice", about: "answer", title: "Puck has answered", body, tag, url, badge: null });
const atHome = `location.origin === ${JSON.stringify(home)} && document.readyState === "complete"`;
const apps = [];
const app = new App("first", { origin: home });
apps.push(app);
let other;
try {
  await wait("the stand-in for notifications", () => notes.some((n) => n.kind === "ready"));
  other = spawn("zenity", ["--info", "--title=other", "--text=other"], { stdio: "ignore" });
  other.on("error", () => undefined);
  await app.open();
  await app.until(atHome, "the server's page");
  await wait("the line", () => lines.size === 1);

  await check("the line signs in with the token of the page", async () => {
    assert.deepEqual(auth, { kind: "auth", token: "secret" });
  });

  await check("window in front: nothing is said twice; behind another: a notification", async () => {
    x("windowfocus", "--sync", main());
    await wait("the focus", () => app.run("document.hasFocus()"));
    say(notice("a", "in front"));
    await sleep(700);
    assert.deepEqual(shown(), []);
    if (!x("search", "--name", "^other$")) return console.log("# no zenity: the case behind another window was not tried");
    away();
    await wait("the focus gone", async () => !(await app.run("document.hasFocus()")));
    say(notice("a", "behind"));
    await wait("the notification", () => shown().length === 1);
    say(notice("a", "behind"));
    await sleep(500);
    assert.equal(shown().length, 1, "the same words again are one message");
    x("windowfocus", "--sync", main());
    await wait("it goes once the window is looked at", () => notes.some((n) => n.kind === "closed"));
    notes = [];
  });

  await check("closing hides the window, says so once and keeps the line", async () => {
    await key("ctrl+w");
    await wait("the window gone", () => !main());
    await app.until("document.activeElement?.textContent === 'Keep running'", "the explanation, with the focus on its first button", 8_000, "question.html");
    assert.deepEqual(await app.run("[document.querySelector('main').getAttribute('role'), document.title]", "question.html"), ["alertdialog", "Puck keeps running"]);
    await app.run("document.activeElement.click()", "question.html").catch(() => undefined);
    await wait("the explanation gone", async () => (await app.pages("question.html")).length === 0);
    assert.equal(app.child.exitCode, null);
    assert.equal(lines.size, 1);
    assert.equal(await app.run("document.visibilityState"), "hidden");
  });

  await check("hidden: a notification, and a press leads to its place in the open page", async () => {
    say(notice("b", "Done.", "/?thread=side"));
    const note = await wait("the notification", () => shown()[0]);
    assert.deepEqual([note.title, note.body, note.actions.includes("default")], ["Puck has answered", "Done.", true]);
    press(note.id);
    await wait("the window", main);
    await app.until("log.includes('open /?thread=side')", "the place");
    notes = [];
  });

  await check("a notification cannot lead out of the web app", async () => {
    await key("ctrl+w");
    await wait("the window gone", () => !main());
    assert.equal((await app.pages("question.html")).length, 0, "explained only once");
    say(notice("c", "Bait", "https://evil.example/?thread=x"));
    press((await wait("the notification", () => shown()[0])).id);
    await app.until("log.at(-1) === 'open /'", "the start page");
    assert.equal(await app.run("location.origin"), home);
    assert.deepEqual(browser(), []);
    notes = [];
  });

  await check("a second start brings the hidden window back, a hidden one does not", async () => {
    await key("ctrl+w");
    await wait("the window gone", () => !main());
    const quiet = app.start("--hidden");
    await new Promise((done) => quiet.once("exit", done));
    await sleep(500);
    assert.ok(!main());
    const second = app.start();
    await new Promise((done) => second.once("exit", done));
    await wait("the window", main);
  });

  await check("the settings: every switch has a name and works at once", async () => {
    await key("ctrl+comma");
    await app.until("document.activeElement?.id === 'background' && document.getElementById('shortcutKey').options.length > 0", "the settings", 8_000, "settings.html");
    const state = await app.run("Object.fromEntries([...document.querySelectorAll('input')].map((i) => [i.labels[0].textContent && i.id, [i.checked, i.disabled]]))", "settings.html");
    const built = process.argv.includes("--app");
    assert.deepEqual(state, { background: [true, false], autostart: [false, !built], notifications: [true, false], shortcut: [false, false], tray: [true, false], newVersions: [true, false], useComputer: [false, false] });
    assert.match(await app.run("document.getElementById('notifications-help').textContent", "settings.html"), /^Puck tells you/);
    await app.run("document.getElementById('shortcut').click()", "settings.html");
    await app.until("document.getElementById('status').textContent.startsWith('Ctrl+Alt+Space opens')", "what the switch led to", 8_000, "settings.html");
  });

  await check("the switch for notifications is one: in the settings and in the web app", async () => {
    const inApp = "document.getElementById('notifications').checked";
    await app.run("window.told = []; nanomuseDesktop.onNotifications((on) => told.push(on)); nanomuseDesktop.notifications()").then((on) => assert.equal(on, true));
    assert.equal(await app.run("nanomuseDesktop.notifications(false)"), false);
    await app.until(`!${inApp}`, "the switch of the app follows", 8_000, "settings.html");
    await app.run("document.getElementById('notifications').click()", "settings.html");
    await app.until("told.at(-1) === true", "the page hears of it");
    assert.equal(await app.run("nanomuseDesktop.notifications()"), true);
    assert.equal(await app.run("nanomuseDesktop.notifications('off')"), true, "only yes or no turns it");
  });

  await check("the key opens Puck in the message field and puts it away again", async () => {
    await key("Escape", "Settings of this app · Puck");
    await wait("the settings closed", async () => (await app.pages("settings.html")).length === 0);
    await key("ctrl+alt+space");
    await wait("the window gone", () => !main());
    x("key", "ctrl+alt+space");
    await wait("the window", main);
    await app.until("log.includes('quick')", "the message field");
  });

  await check("the key rests while the full app runs", async () => {
    const full = join(work, "nanomuse-desktop");
    copyFileSync("/usr/bin/sleep", full);
    execFileSync("chmod", ["755", full]);
    const running = spawn(full, ["60"]);
    try {
      await wait("the key let go", () => app.log().includes("key: old"), 14_000);
    } finally {
      running.kill();
    }
    await wait("the key taken again", () => app.log().trimEnd().split("key: on").length > 2, 14_000);
  });

  await check("find: the number of places, and back into the page", async () => {
    await key("ctrl+f");
    await app.until("document.activeElement?.id === 'text'", "the field", 8_000, "find.html");
    await app.run("(() => { document.getElementById('text').value = 'apple'; document.getElementById('next').click(); })()", "find.html");
    await app.until("document.getElementById('status').textContent === '1 of 3'", "the first place", 8_000, "find.html");
    await app.run("document.getElementById('next').click()", "find.html");
    await app.until("document.getElementById('status').textContent === '2 of 3'", "the second place", 8_000, "find.html");
    await app.run("document.getElementById('close').click()", "find.html").catch(() => undefined);
    await app.until("getSelection().toString() === 'apple'", "the place found is selected");
  });

  await check("downloads: a notification, Open for a text, only the folder for programs", async () => {
    notes = [];
    for (const name of ["note.txt", "run.sh", "fake.pdf"]) {
      await app.touch();
      await app.run(`(() => { const a = document.createElement("a"); a.href = "/${name}"; document.body.append(a); a.click(); })()`);
      await wait(name, () => shown().some((n) => n.title === "Downloaded" && n.body === name));
    }
    press(shown().at(-1).id);
    await app.until("document.querySelectorAll('li').length === 3", "the list", 8_000, "downloads.html");
    assert.deepEqual(await app.run("[...document.querySelectorAll('button')].map((b) => b.getAttribute('aria-label')).filter(Boolean)", "downloads.html"),
      ["Show in folder: fake.pdf", "Show in folder: run.sh", "Open: note.txt", "Show in folder: note.txt"]);
    assert.deepEqual(browser(), [], "nothing opened by itself");
    assert.equal(await app.run("puckWindow.openDownload(2)", "downloads.html"), false, "a program is not opened when asked past the button either");
    await app.run("[...document.querySelectorAll('button')].find((b) => b.getAttribute('aria-label') === 'Open: note.txt').click()", "downloads.html");
    await wait("the text opened", () => browser().length === 1);
    assert.equal(browser()[0], join(work, "Downloads", "note.txt"));
    await app.run("puckWindow.close()", "downloads.html").catch(() => undefined);
  });

  await check("notifications off: silence", async () => {
    notes = [];
    await key("ctrl+comma");
    await app.until("document.getElementById('shortcutKey')?.options.length > 0", "the settings", 8_000, "settings.html");
    await app.run("document.getElementById('notifications').click()", "settings.html");
    await app.until("document.getElementById('status').textContent.startsWith('Puck stays silent')", "what it means", 8_000, "settings.html");
    await app.run("puckWindow.close()", "settings.html").catch(() => undefined);
    await key("ctrl+w");
    await wait("the window gone", () => !main());
    say(notice("d", "Quiet"));
    say({ kind: "waiting", waiting: 2 });
    await sleep(700);
    assert.deepEqual(shown(), []);
  });

  await check("Quit ends everything, also from the hidden state", async () => {
    app.child.removeAllListeners("exit");
    const gone = new Promise((done) => app.child.once("exit", done));
    const second = app.start();
    await new Promise((done) => second.once("exit", done));
    await key("ctrl+q");
    assert.equal(await Promise.race([gone, sleep(8_000).then(() => "still running")]), 0);
    await wait("the line closed", () => lines.size === 0);
  });

  await check("without the background switch closing the window ends Puck", async () => {
    const plain = new App("plain", { origin: home, background: false });
    apps.push(plain);
    await plain.open("--hidden");
    await wait("the window, although started hidden", main);
    plain.child.removeAllListeners("exit");
    const gone = new Promise((done) => plain.child.once("exit", done));
    await key("ctrl+w");
    assert.equal(await Promise.race([gone, sleep(8_000).then(() => "still running")]), 0);
  });

  if (process.argv.includes("--app")) {
    const opt = join(work, "opt");
    const built = dirname(program[0]);
    const place = (name, mark) => {
      cpSync(built, join(opt, name), { recursive: true, verbatimSymlinks: true });
      const file = join(opt, name, "resources/version.json");
      writeFileSync(file, JSON.stringify({ ...JSON.parse(readFileSync(file, "utf8")), mark }));
    };
    const use = (name) => {
      symlinkSync(name, join(opt, "next"));
      renameSync(join(opt, "next"), join(opt, "current"));
    };

    await check("start with the computer: through the current link, hidden, off by itself", async () => {
      mkdirSync(opt);
      place("one", "aaa");
      use("one");
      const id = basename(program[0]);
      program[0] = join(opt, "current", id);
      const installed = new App("installed", { origin: home });
      apps.push(installed);
      await installed.open("--hidden");
      await wait("the line, without a window", () => lines.size === 1);
      await sleep(2_000);
      assert.ok(!main());
      const entry = join(work, `config/autostart/${id}.desktop`);
      assert.ok(!existsSync(entry));
      notes = [];
      say(notice("e", "While hidden", "/?tab=feed"));
      press((await wait("a notification before the window was ever there", () => shown()[0])).id);
      await wait("the window", main);
      await key("ctrl+comma");
      await installed.until("document.getElementById('shortcutKey')?.options.length > 0", "the settings", 8_000, "settings.html");
      await installed.run("document.getElementById('autostart').click()", "settings.html");
      await wait("the entry", () => existsSync(entry));
      assert.match(readFileSync(entry, "utf8"), new RegExp(`^Exec="${join(opt, "current", id)}" --hidden$`, "m"));
      await installed.run("document.getElementById('autostart').click()", "settings.html");
      await wait("the entry gone", () => !existsSync(entry));
      await installed.run("puckWindow.close()", "settings.html").catch(() => undefined);
    });

    await check("a newer version: said once, and the restart starts the new one", async () => {
      const installed = apps.at(-1);
      notes = [];
      place("two", "bbb");
      use("two");
      away();
      x("windowfocus", "--sync", main()); // looks when the window gets the focus, and every minute
      const note = await wait("the notification", () => shown().find((n) => /new version/.test(n.title)), 65_000);
      assert.match(note.body, /\(bbb\) is installed, .*\(aaa\) is still running/);
      press(note.id);
      await installed.until("document.activeElement?.textContent === 'Restart now'", "the question", 8_000, "question.html");
      installed.child.removeAllListeners("exit");
      const gone = new Promise((done) => installed.child.once("exit", done));
      await installed.run("document.activeElement.click()", "question.html").catch(() => undefined);
      assert.equal(await Promise.race([gone, sleep(8_000).then(() => "still running")]), 0);
      await wait("the new one runs", () => /start: \S*bbb/.test(installed.log()), 10_000);
      execFileSync("pkill", ["-f", join(opt, "two")]);
    });
  }
  console.log(`# ${passed} passed`);
} catch (exc) {
  console.error(`not ok ${passed + 1}`, exc);
  for (const a of apps) if (existsSync(join(a.home, "desktop.log"))) console.error(a.log());
  process.exitCode = 1;
} finally {
  await Promise.all(apps.filter((a) => a.child).map((a) => a.close()));
  other?.kill();
  desk.kill();
  server.close();
  server.closeAllConnections();
  // background.sh removes the folder: the app that restarted itself may still write into it here
}
