// The thin app without a window: addresses, the navigation guard, settings, titles, words and what
// the package carries. The window itself: tests/thin/window.mjs (needs a display).
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, copyFileSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { validAccelerator } from "../out/accelerator.js";
import { lastingPath, readAutostart, writeAutostart } from "../out/autostart.js";
import { checkServer, firstUrl, isPrivateHost, parseAddress, plainHome, problemOf, retryDelay, storedOrigin } from "../out/thin/address.js";
import { DownloadList, freePath, fromServer, opens, safeName } from "../out/thin/downloads.js";
import { documentBlocked, forLog, frameAllowed, guardWindow } from "../out/thin/guard.js";
import { envName, readAppId } from "../out/thin/identity.js";
import { acceptNotice, NoticeBoard, placeOf } from "../out/thin/notices.js";
import { oldAppRuns } from "../out/thin/old-app.js";
import { acceptSettings, SettingsFile, SHORTCUTS, SWITCHES } from "../out/thin/settings.js";
import { fill, langOf, WORDS } from "../out/thin/strings.js";
import { windowTitle } from "../out/thin/title.js";

const root = fileURLToPath(new URL("..", import.meta.url));

test("a sign-in link gives the origin and the token, and nothing else of it", () => {
  assert.deepEqual(parseAddress(" https://puck.example.org/#token=a%2Fb "), { origin: "https://puck.example.org", token: "a/b", unprotected: false });
  assert.deepEqual(parseAddress("https://puck.example.org:8443/chat?token=old#devices"), { origin: "https://puck.example.org:8443", token: "old", unprotected: false });
  assert.equal(parseAddress("https://puck.example.org/#token=%E0%A4%A").token, undefined);
  assert.equal(firstUrl("https://puck.example.org", "a/b"), "https://puck.example.org/#token=a%2Fb");
  assert.equal(firstUrl("https://puck.example.org"), "https://puck.example.org/");
});

test("only a plain address at home counts as protected for the microphone", () => {
  assert.equal(plainHome("http://192.168.1.20:8787"), "http://192.168.1.20:8787");
  assert.equal(plainHome("http://puck.local:8787"), "http://puck.local:8787");
  for (const origin of [undefined, "https://puck.example.org", "http://localhost:8787", "http://puck.example.org", "http://192.168.1.20:8787/,http://other.example"]) assert.equal(plainHome(origin), undefined, String(origin));
});

test("without a scheme the home network gets http and everything else https", () => {
  const origins = {
    "192.168.1.20:8787": "http://192.168.1.20:8787",
    "localhost:8787": "http://localhost:8787",
    puck: "http://puck",
    "puck.local:8787": "http://puck.local:8787",
    "puck.example.org": "https://puck.example.org",
    "puck.example.org:8787": "https://puck.example.org:8787",
    "8.8.8.8": "https://8.8.8.8",
    "PUCK.Example.org": "https://puck.example.org",
  };
  for (const [typed, origin] of Object.entries(origins)) assert.equal(parseAddress(typed).origin, origin, typed);
});

test("plain http is refused on the internet and asks first in the home network", () => {
  assert.deepEqual(parseAddress("http://puck.example.org"), { error: "insecure" });
  assert.deepEqual(parseAddress("http://8.8.8.8:8787"), { error: "insecure" });
  assert.equal(parseAddress("http://192.168.1.20:8787").unprotected, true);
  assert.equal(parseAddress("http://127.0.0.1:8787").unprotected, false);
  assert.equal(parseAddress("http://[::1]:8787").unprotected, false);
  assert.equal(parseAddress("https://192.168.1.20").unprotected, false);
});

test("what is private is read from the parsed address, not from how it looks", () => {
  for (const host of ["10.0.0.1", "172.16.0.1", "172.31.9.9", "192.168.0.1", "169.254.1.1", "100.64.0.1", "[fd00::1]", "[fe80::1]", "nas", "nas.home.arpa"]) assert.equal(isPrivateHost(host), true, host);
  for (const host of ["172.32.0.1", "100.128.0.1", "11.0.0.1", "[2001:db8::1]", "[::ffff:808:808]", "192.168.0.1.example.org", "local.example.org", "10.example.org"]) assert.equal(isPrivateHost(host), false, host);
  // a number written another way is the same number
  assert.deepEqual(parseAddress("http://134744072/"), { error: "insecure" });
});

test("other schemes, credentials and nonsense are turned away", () => {
  assert.deepEqual(parseAddress("  "), { error: "empty" });
  for (const bad of ["file:///etc/passwd", "ftp://nas", "javascript://x", "http://", "two words", "https://[::1"]) assert.deepEqual(parseAddress(bad), { error: "invalid" }, bad);
  for (const bad of ["https://me:secret@puck.example.org", "https://puck.example.org@evil.example"]) assert.deepEqual(parseAddress(bad), { error: "credentials" }, bad);
});

test("the answer of the server decides, and each failure has its own name", async () => {
  const at = (answer) => checkServer("https://puck.example.org", async (url) => (assert.equal(url, "https://puck.example.org/api/health"), answer));
  assert.equal(await at({ status: 200, body: '{"ok":true,"version":"1.1.0","auth":true}' }), undefined);
  assert.equal(await at({ status: 200, body: "<html>router</html>" }), "not_puck");
  assert.equal(await at({ status: 200, body: "null" }), "not_puck");
  assert.equal(await at({ status: 404, body: '{"ok":true,"version":"1"}' }), "not_puck");
  assert.equal(await at({ status: 502, body: "" }), "server");
  assert.equal(await at({ redirect: "https://elsewhere.example/" }), "redirect");
  assert.equal(await at({ failed: "net::ERR_CERT_AUTHORITY_INVALID" }), "certificate");
  assert.equal(await at({ failed: "net::ERR_SSL_PROTOCOL_ERROR" }), "certificate");
  assert.equal(await at({ failed: "net::ERR_CONNECTION_REFUSED" }), "unreachable");
  assert.equal(problemOf(-202), "certificate");
  assert.equal(problemOf(-102), "unreachable");
});

test("the wait between two tries grows to half a minute", () => {
  assert.deepEqual([0, 1, 2, 3, 4, 5, 500].map(retryDelay), [2000, 4000, 8000, 16000, 30000, 30000, 30000]);
});

const server = "https://puck.example.org";

test("frames hold the server's files and what the page wrote itself", () => {
  for (const url of [`${server}/api/files/a.html`, "about:blank", "about:srcdoc", `blob:${server}/1`]) assert.equal(frameAllowed(url, server), true, url);
  for (const url of ["https://evil.example/", `${server}:8443/`, "http://puck.example.org/", "https://puck.example.org@evil.example/", "blob:https://evil.example/1", "file:///etc/passwd", "data:text/html,x", "chrome-extension://other/x"]) assert.equal(frameAllowed(url, server), false, url);
  assert.equal(documentBlocked("mainFrame", "about:blank", server), true);
  assert.equal(documentBlocked("mainFrame", `${server}/x`, server), false);
  assert.equal(documentBlocked("subFrame", "https://evil.example/", server), true);
  assert.equal(documentBlocked("image", "https://pictures.example/a.png", server), false);
  assert.equal(documentBlocked("mainFrame", `${server}/`, null), true);
});

function guarded(onServer = true) {
  const handlers = {}, opened = [], lines = [];
  let open, redirected = 0;
  guardWindow({ setWindowOpenHandler: (h) => { open = h; }, on: (name, h) => { handlers[name] = h; } }, {
    origin: () => server, onServer: () => onServer, openExternal: (url) => opened.push(url), redirected: () => { redirected += 1; }, log: (line) => lines.push(line),
  });
  const fire = (name, url, isMainFrame = true) => {
    let stopped = false;
    handlers[name]({ url, isMainFrame, preventDefault: () => { stopped = true; } });
    return stopped;
  };
  return { fire, opened, lines, open: (url) => open({ url }), redirected: () => redirected };
}

test("a foreign address or another port goes to the browser, other schemes nowhere", () => {
  const g = guarded();
  assert.equal(g.fire("will-navigate", `${server}/chat`), false);
  for (const url of ["https://evil.example/?key=1", `${server}:8443/`, "http://puck.example.org/"]) assert.equal(g.fire("will-navigate", url), true);
  assert.equal(g.opened.length, 3);
  for (const url of ["file:///etc/passwd", "javascript:alert(1)", "smb://nas/x", "data:text/html,x"]) assert.equal(g.fire("will-navigate", url), true);
  assert.deepEqual(g.open("https://evil.example/"), { action: "deny" });
  assert.deepEqual(g.open("file:///etc/passwd"), { action: "deny" });
  assert.equal(g.opened.length, 4);
  assert.ok(g.lines.every((line) => !line.includes("key")), "no query in the log");
  assert.equal(forLog("https://puck.example.org/a?b#token=c"), "https://puck.example.org");
});

test("a redirect off the server is stopped and opens nothing", () => {
  const g = guarded();
  assert.equal(g.fire("will-redirect", `${server}/b`), false);
  assert.equal(g.fire("will-redirect", "https://evil.example/"), true);
  assert.equal(g.fire("will-redirect", "https://evil.example/", false), true);
  assert.equal(g.redirected(), 1);
  assert.deepEqual(g.opened, []);
  assert.equal(g.fire("will-frame-navigate", "https://evil.example/", false), true);
  assert.equal(g.fire("will-frame-navigate", `${server}/a.html`, false), false);
  assert.equal(g.fire("will-attach-webview", ""), true);
});

test("the app's own pages lead nowhere", () => {
  const g = guarded(false);
  assert.equal(g.fire("will-navigate", `${server}/`), true);
  assert.equal(g.fire("will-navigate", "https://evil.example/"), true);
  g.open("https://evil.example/");
  assert.deepEqual(g.opened, []);
});

test("settings keep what is valid, private, and never a token", () => {
  const home = mkdtempSync(join(tmpdir(), "puck-thin-"));
  try {
    const file = new SettingsFile(home);
    file.set({ origin: "http://192.168.1.20:8787", bounds: { x: 1, y: 2, width: 900, height: 700 }, color: "#181819", token: "secret" });
    const path = join(home, "settings.json");
    assert.ok(!readFileSync(path, "utf8").includes("secret"));
    if (process.platform !== "win32") assert.equal(statSync(path).mode & 0o777, 0o600);
    assert.equal(new SettingsFile(home).get().origin, "http://192.168.1.20:8787");
    writeFileSync(path, '{"origin":"https://evil.example/#x","bounds":{"width":1,"height":1},"color":"red","shortcut":"yes","shortcutKey":"Return"}');
    assert.deepEqual(new SettingsFile(home).get(), {});
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
  assert.equal(acceptSettings([]), undefined);
  assert.equal(storedOrigin("http://puck.example.org"), undefined);
});

/** A folder of its own for `run`. */
function inFolder(run) {
  const dir = realpathSync(mkdtempSync(join(tmpdir(), "puck-thin-")));
  try {
    run(dir);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

test("the switches: start with the computer and the key are off until somebody turns them on", () => inFolder((home) => {
  const file = new SettingsFile(home);
  assert.deepEqual(SWITCHES, { background: true, tray: true, shortcut: false, notifications: true, newVersions: true, useComputer: false });
  assert.equal(file.on("shortcut"), false);
  assert.equal(readAutostart("puck-preview", join(home, "none.desktop")), false);
  file.set({ shortcut: true, tray: false, shortcutKey: SHORTCUTS[1] });
  const again = new SettingsFile(home);
  assert.deepEqual([again.on("shortcut"), again.on("tray"), again.on("background"), again.get().shortcutKey], [true, false, true, SHORTCUTS[1]]);
  assert.ok(SHORTCUTS.every(validAccelerator));
  for (const bad of ["A", "Space", "Control+", "Control+Alt+Nothing", ""]) assert.equal(validAccelerator(bad), false, bad);
}));

test("start with the computer: the entry, and what the desktop's own settings switch off", () => inFolder((dir) => {
  const file = join(dir, "autostart/puck-preview.desktop");
  writeAutostart(true, { id: "puck-preview", name: "Puck", exec: '/opt/a "b"/100%/puck', args: ["--hidden"] }, file);
  const text = readFileSync(file, "utf8");
  assert.match(text, /^Exec="\/opt\/a \\\\"b\\\\"\/100%%\/puck" --hidden$/m);
  assert.equal(readAutostart("puck-preview", file), true);
  // the file's name is what makes the entry this app's, not the name it shows
  for (const name of ["Puck Preview", "My Puck"]) {
    writeFileSync(file, text.replace("Name=Puck", `Name=${name}`));
    assert.equal(readAutostart("puck-preview", file), true, name);
  }
  for (const off of ["Hidden=true", "X-GNOME-Autostart-enabled=false", "X-MATE-Autostart-enabled=false"]) {
    writeFileSync(file, `[Desktop Entry]\nName=Puck\n${off}\n`);
    assert.equal(readAutostart("puck-preview", file), false, off);
  }
  writeAutostart(false, { id: "puck-preview", name: "Puck", exec: "/x" }, file);
  assert.equal(readAutostart("puck-preview", file), false);
}));

test("the entry leads through the current link, but only when that is the running version", { skip: process.platform === "win32" }, () => inFolder((dir) => {
  for (const name of ["1", "2"]) mkdirSync(join(dir, name));
  assert.equal(lastingPath(join(dir, "1/puck")), join(dir, "1/puck"));
  symlinkSync("1", join(dir, "current"));
  assert.equal(lastingPath(join(dir, "1/puck")), join(dir, "current/puck"));
  assert.equal(lastingPath(join(dir, "2/puck")), join(dir, "2/puck"));
}));

test("a notification leads to a chat or a tab of the web app and nowhere else", () => {
  assert.equal(placeOf("/?thread=a%2Fb"), "/?thread=a%2Fb");
  assert.equal(placeOf("/?tab=feed&token=x"), "/?tab=feed");
  for (const bad of ["https://evil.example/?tab=feed", "//evil.example/?tab=feed", "/api/files?tab=x", "javascript:alert(1)", "/?token=x", `/?thread=${"a".repeat(201)}`, 7, undefined]) assert.equal(placeOf(bad), "/", String(bad));
  assert.equal(acceptNotice({ body: "no title" }), undefined);
  assert.equal(acceptNotice("x"), undefined);
  assert.deepEqual(acceptNotice({ title: "a\u0000b", body: "c".repeat(999), tag: 5, url: "/" }), { title: "ab", body: "c".repeat(240), tag: "", url: "/" });
});

test("notifications: silent in front, never twice, replaced by their tag, gone when looked at", () => {
  let enabled = true, front = false, now = 0;
  const shown = [], closed = [], opened = [];
  const board = new NoticeBoard({
    enabled: () => enabled, inFront: () => front, now: () => now, open: (url) => opened.push(url),
    show: (notice, clicked) => (shown.push({ body: notice.body, clicked }), { close: () => closed.push(notice.body) }),
  });
  const say = (tag, body) => board.add({ title: "Puck", body, tag, url: "/?tab=feed" });
  front = true;
  assert.equal(say("a", "1"), "in front");
  front = false;
  assert.equal(say("a", "1"), "said already", "read in the window, so not again");
  assert.equal(say("a", "2"), "shown");
  assert.equal(say("a", "3"), "shown");
  assert.deepEqual(closed, ["2"]);
  assert.equal(say("", "4"), "shown");
  assert.equal(say("", "5"), "shown");
  assert.deepEqual(closed, ["2"], "without a tag nothing is replaced");
  shown[1].clicked();
  assert.deepEqual(opened, ["/?tab=feed"]);
  board.clear();
  assert.deepEqual(closed, ["2", "4", "5"]);
  now = 61_000;
  assert.equal(say("a", "3"), "shown", "a minute later it is a new message");
  enabled = false;
  assert.equal(say("a", "6"), "off");
  enabled = true;
  assert.equal(say("approval-1", "7"), "shown");
  board.settle("approval-2");
  board.settle(undefined);
  assert.equal(closed.includes("7"), false, "another question");
  board.settle("approval-1");
  assert.equal(closed.at(-1), "7", "answered elsewhere: it goes");
});

test("downloads: opened is only what is looked at, by name and by content", () => inFolder((dir) => {
  const put = (name, text, mode = 0o644) => (writeFileSync(join(dir, name), text), chmodSync(join(dir, name), mode), join(dir, name));
  assert.equal(opens(put("a.txt", "x")), true);
  assert.equal(opens(put("a.PDF", "%PDF-1.7")), true);
  for (const name of ["a.sh", "a.desktop", "a.html", "a.svg", "a.docm", "a.AppImage", "a", "a.pdf.exe"]) assert.equal(opens(put(name, "x")), false, name);
  assert.equal(opens(put("elf.pdf", "\x7fELF")), false);
  assert.equal(opens(put("script.txt", "#!/bin/sh\n")), false);
  assert.equal(opens(put("page.txt", " <!DOCTYPE html>")), false);
  assert.equal(opens(put("entry.txt", "# x\n[Desktop Entry]\n")), false);
  if (process.platform !== "win32") {
    assert.equal(opens(put("run.txt", "x", 0o755)), false);
    symlinkSync(join(dir, "a.txt"), join(dir, "link.txt"));
    assert.equal(opens(join(dir, "link.txt")), false);
  }
  assert.equal(opens(join(dir, "none.txt")), false);
  assert.equal(freePath(dir, "a.txt"), join(dir, "a (2).txt"));
}));

test("downloads: names and where they came from", () => inFolder((dir) => {
  assert.equal(safeName("../../.bashrc"), "bashrc");
  assert.equal(safeName("C:\\x\\a.txt"), "a.txt");
  assert.equal(safeName("invoice\u202Efdp.exe"), "invoicefdp.exe");
  assert.equal(safeName("..."), "download");
  assert.ok(safeName(`${"a".repeat(500)}.pdf`).endsWith("a.pdf"));
  assert.equal(fromServer([`${server}/a`, `blob:${server}/1`, "data:text/plain,x"], server), true);
  for (const chain of [[], ["https://evil.example/a"], [`${server}/a`, "https://evil.example/a"], ["blob:https://evil.example/1"], ["file:///etc/passwd"]]) assert.equal(fromServer(chain, server), false, chain.join());
  const list = new DownloadList();
  const running = list.add("a.txt", join(dir, "a.txt"), "running");
  assert.equal(list.taken(join(dir, "a.txt")), true, "a running one keeps its name");
  assert.equal(list.find(running.id), undefined);
  running.state = "done";
  assert.deepEqual(list.view(), [{ id: 1, name: "a.txt", state: "done", opens: false, there: false }]);
}));

test("the full app is found by its program, also while an update replaced it", { skip: process.platform === "win32" }, () => inFolder((proc) => {
  const run = (pid, exe) => (mkdirSync(join(proc, String(pid))), symlinkSync(exe, join(proc, String(pid), "exe")));
  run(1, "/usr/bin/bash");
  run(2, "/opt/nanomuse-desktop/other");
  assert.equal(oldAppRuns(proc, 9), false);
  run(3, "/opt/puck/nanomuse-desktop (deleted)");
  assert.equal(oldAppRuns(proc, 9), true);
  assert.equal(oldAppRuns(proc, 3), false);
  assert.equal(oldAppRuns(join(proc, "none")), false);
}));

test("every window title names the preview", () => {
  for (const [page, title] of Object.entries({
    "": "Puck",
    Puck: "Puck",
    "Ada · Puck": "Ada · Puck",
    "No connection to your Puck": "No connection to your Puck",
    "Puck stays in the background": "Puck stays in the background",
    "Über Puck": "Über Puck",
    "让 Puck 少问一些吗？": "让 Puck 少问一些吗？",
    Settings: "Settings · Puck",
    Puckster: "Puckster · Puck",
  })) assert.equal(windowTitle(page), title);
});

test("every word is there in English, German and Chinese", () => {
  const source = readFileSync(join(root, "resources/thin/strings.js"), "utf8");
  const scope = { location: { search: "" } };
  new Function("location", "globalThis", source)(scope.location, scope);
  for (const all of [scope.puckStrings, WORDS]) {
    for (const lang of ["de", "zh"]) {
      assert.deepEqual(Object.keys(all[lang]), Object.keys(all.en));
      assert.ok(Object.values(all[lang]).every(Boolean));
    }
  }
  const files = readdirSync(join(root, "resources/thin"));
  const text = (end) => files.filter((f) => f.endsWith(end) && f !== "strings.js").map((f) => readFileSync(join(root, "resources/thin", f), "utf8")).join("");
  const used = [...text(".html").matchAll(/data-t="([^"]+)"/g), ...text(".js").matchAll(/"((?:settings|downloads|find)\.[\w.-]+)"/g)].map((m) => m[1]);
  for (const line of ["on", "off", "lost", "missing", "signed-out"]) used.push(`settings.line.${line}`);
  for (const state of ["off", "on", "old", "taken"]) used.push(`settings.shortcut.${state}`);
  for (const state of ["running", "done", "failed", "refused"]) used.push(`downloads.${state}`);
  assert.ok(used.length > 40);
  for (const key of used) assert.ok(scope.puckStrings.en[key], key);
  assert.equal(fill("{a} of {b}, {c}", { a: 1, b: 2 }), "1 of 2, {c}");
  for (const error of ["empty", "invalid", "credentials", "insecure", "confirm", "unreachable", "certificate", "redirect", "server", "not_puck"]) assert.ok(scope.puckStrings.en[`error.${error}`], error);
  assert.deepEqual(["de-AT", "zh-TW", "fr"].map(langOf), ["de", "zh", "en"]);
});

test("the package carries every file the thin app loads, and nothing of the other app", () => {
  const config = readFileSync(join(root, "electron-builder.thin.yml"), "utf8");
  const listed = new Set([...config.matchAll(/^ {2}- (out\/[\w-]+\.js)$/gm)].map((m) => m[1]));
  const needed = new Set();
  const visit = (file) => {
    for (const [, name] of readFileSync(file, "utf8").matchAll(/require\("(\.[^"]+)"\)/g)) {
      const target = join(file, "..", `${name}.js`);
      const path = relative(root, target).replaceAll("\\", "/");
      if (path.startsWith("out/thin/") || needed.has(path)) continue;
      needed.add(path);
      visit(target);
    }
  };
  for (const file of readdirSync(join(root, "out/thin"))) if (file.endsWith(".js")) visit(join(root, "out/thin", file));
  assert.deepEqual([...listed].sort(), [...needed].sort());
  const other = readFileSync(join(root, "electron-builder.yml"), "utf8");
  assert.match(config, /^appId: io\.github\.felixsteindorff\.puck\.preview$/m);
  assert.doesNotMatch(other, /puck\.preview/);
  assert.match(other, /"!out\/thin\/\*\*"/);
});

test("the packages of a release and the preview share no name on the disk", () => {
  const read = (file) => readFileSync(join(root, file), "utf8");
  const release = read("electron-builder.release.yml");
  assert.match(release, /^extends: \.\/electron-builder\.thin\.yml$/m);
  assert.match(release, /^appId: io\.github\.felixsteindorff\.puck\.app$/m);
  assert.match(release, /^ {2}name: puck-app$/m);
  assert.match(release, /^ {2}desktopName: puck-app\.desktop$/m);
  assert.match(release, /^ {2}executableName: puck-app$/m);
  assert.equal(release.match(/^ {2}packageName: puck-app$/gm)?.length, 2);
  assert.match(release, /^ {2}output: dist\/release$/m);
  assert.doesNotMatch(release.replace(/^#.*$/gm, ""), /puck-preview|puck\.preview/i);
  const folder = mkdtempSync(join(tmpdir(), "puck-id-"));
  try {
    const named = (text) => (writeFileSync(join(folder, "package.json"), text), readAppId(folder));
    assert.equal(named('{"name":"puck-app"}'), "puck-app");
    assert.equal(named('{"name":"puck-preview"}'), "puck-preview");
    // never a folder name from outside
    assert.equal(named('{"name":"../puck"}'), "puck-preview");
    assert.equal(named("{"), "puck-preview");
  } finally {
    rmSync(folder, { recursive: true });
  }
  assert.equal(readAppId(root), "puck-preview");
  assert.equal(envName("puck-app", "HOME"), "PUCK_APP_HOME");
  assert.equal(envName("puck-preview", "TOKEN"), "PUCK_PREVIEW_TOKEN");
});

test("the archive's menu entry starts its own folder and goes away again", { skip: process.platform !== "linux" }, () => {
  const work = mkdtempSync(join(tmpdir(), "puck-entry-"));
  try {
    const folder = join(work, "Puck 1.1.0");
    mkdirSync(folder);
    copyFileSync(join(root, "resources/archive/menu-entry.sh"), join(folder, "menu-entry.sh"));
    copyFileSync(join(root, "resources/icons/512x512.png"), join(folder, "app-icon.png"));
    const run = (...args) => execFileSync("bash", [join(folder, "menu-entry.sh"), ...args], { env: { PATH: process.env.PATH, HOME: work }, encoding: "utf8" });
    run();
    const share = join(work, ".local/share");
    assert.deepEqual(readdirSync(join(share, "applications")), ["puck-app.desktop"]);
    assert.ok(readFileSync(join(share, "applications/puck-app.desktop"), "utf8").includes(`Exec="${realpathSync(folder)}/puck-app"\n`));
    assert.deepEqual(readdirSync(join(share, "icons/hicolor/512x512/apps")), ["puck-app.png"]);
    run("--remove");
    assert.deepEqual(readdirSync(join(share, "applications")), []);
  } finally {
    rmSync(work, { recursive: true });
  }
});
