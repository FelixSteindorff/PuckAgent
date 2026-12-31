// The thin app as a person uses it, against throwaway servers on this computer: address page, sign-in
// link, foreign pages, redirects, frames, other ports, certificates, a server that goes and returns.
// Needs a display and openssl: `npm run check:thin` (Xvfb), or with a built app:
//   xvfb-run -a node tests/thin/window.mjs --app dist/thin/linux-unpacked/puck-preview
// The app is not told that it is being tested: it is driven through Chromium's own debugging port, and
// a stand-in for xdg-open writes down what would have gone to the browser.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer as http } from "node:http";
import { createServer as https } from "node:https";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { kit, program, root, sleep } from "./app.mjs";

const work = mkdtempSync(join(tmpdir(), "puck-window-"));
const PDF = "%PDF-1.1\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 99 99]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF";
const TOKEN = "throwaway-token";

// ---- servers ------------------------------------------------------------------------------------
const hits = [];
let mode = "ok";
const listen = (server, port = 0) => new Promise((done, fail) => server.once("error", fail).listen(port, "127.0.0.1", () => done(server.address().port)));
const health = (res) => res.writeHead(200, { "content-type": "application/json" }).end('{"ok":true,"version":"1.1.0","auth":true}');
const html = (res, body, headers = {}) => res.writeHead(200, { "content-type": "text/html; charset=utf-8", ...headers }).end(`<!doctype html><html lang="en"><title>Puck</title>${body}`);

const foreign = http((req, res) => {
  hits.push(`foreign ${req.url}`);
  if (req.url === "/api/health") return res.writeHead(302, { location: `http://127.0.0.1:${puckPort}/api/health` }).end();
  html(res, "<h1>foreign</h1>");
});
const foreignPort = await listen(foreign);
const elsewhere = `http://127.0.0.1:${foreignPort}`;

function puck(req, res) {
  const path = req.url.split("?")[0];
  if (mode === "502") return res.writeHead(502).end("bad gateway");
  if (path === "/api/health") return health(res);
  if (path === "/away" || (path === "/" && mode === "redirect")) return res.writeHead(302, { location: `${elsewhere}/after-redirect` }).end();
  if (path === "/frame-away") return res.writeHead(302, { location: `${elsewhere}/frame-redirect` }).end();
  if (path === "/file.txt") return res.writeHead(200, { "content-type": "text/plain", "content-disposition": "attachment" }).end("x");
  if (path === "/paper.pdf") return res.writeHead(200, { "content-type": "application/pdf" }).end(PDF);
  if (path === "/frame") return html(res, "<p>own frame</p>");
  if (path === "/") return html(res, '<meta name="theme-color" content="#181819"><h1>Puck</h1><script>window.first = location.hash; history.replaceState(null, "", "/")</script>');
  res.writeHead(404).end();
}
let server = http(puck);
const puckPort = await listen(server);
const home = `http://127.0.0.1:${puckPort}`;

execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost", "-keyout", join(work, "key.pem"), "-out", join(work, "cert.pem")], { stdio: "ignore" });
const secure = https({ key: readFileSync(join(work, "key.pem")), cert: readFileSync(join(work, "cert.pem")) }, (req, res) => (hits.push(`secure ${req.url}`), health(res)));
const securePort = await listen(secure);
const stranger = http((_req, res) => html(res, "<h1>router</h1>"));
const strangerPort = await listen(stranger);

// ---- the app ------------------------------------------------------------------------------------
const { App, browser } = kit(work, program);

const problem = (text) => `document.getElementById("problem").textContent.includes(${JSON.stringify(text)})`;
const atHome = `location.origin === ${JSON.stringify(home)} && document.readyState === "complete"`;
let passed = 0;
async function check(name, run) {
  await run();
  passed += 1;
  console.log(`ok ${passed} - ${name}`);
}

const apps = [];
const app = new App("first");
apps.push(app);
try {
  await app.open();

  await check("a first start shows the address page, with the field in focus and only its own bridge", async () => {
    await app.until("document.activeElement?.id === 'address'", "focus in the field");
    assert.deepEqual(await app.run("[location.protocol, document.documentElement.lang, document.querySelector('h1').textContent, typeof window.nanomuseDesktop, typeof window.puckWindow, typeof window.require, typeof window.process]"),
      ["file:", "en", "Connect to your Puck", "undefined", "object", "undefined", "undefined"]);
    assert.equal(await app.run("document.querySelector('label[for=address]').textContent"), "Address or sign-in link");
  });

  await check("each wrong address says what is wrong and gives the focus back", async () => {
    const wrong = [
      ["", "Enter an address first"],
      ["http://8.8.8.8:8787", "Use https"],
      ["https://a:b@puck.example.org", "Leave the name"],
      [`127.0.0.1:${strangerPort}`, "it is not Puck"],
      [`127.0.0.1:${foreignPort}`, "forwards to another"],
      [`https://localhost:${securePort}`, "certificate is not valid"],
      ["127.0.0.1:9", "No answer"],
    ];
    for (const [typed, said] of wrong) {
      await app.connect(typed);
      await app.until(problem(said), `${typed}: ${said}`);
      assert.deepEqual(await app.run("[document.activeElement.id, document.activeElement.getAttribute('aria-invalid')]"), ["address", "true"]);
    }
    assert.ok(!hits.some((h) => h.startsWith("secure")), "nothing was asked of the server with the wrong certificate");
  });

  await check("a home address without encryption asks first", async () => {
    await app.connect("192.0.0.1.lan:8787");
    await app.until(problem("not encrypted"), "the warning");
    assert.deepEqual(await app.run("[document.activeElement.id, document.getElementById('anyway').hidden]"), ["anyway", false]);
    await app.run("(() => { const i = document.getElementById('address'); i.value = 'other'; i.dispatchEvent(new Event('input')); })()");
    assert.equal(await app.run("document.getElementById('anyway').hidden"), true, "another address needs its own yes");
  });

  await check("a sign-in link opens the server, hands the token over once and keeps none", async () => {
    await app.connect(`${home}/#token=${TOKEN}`);
    await app.until(atHome, "the server's page");
    assert.equal(await app.run("window.first"), `#token=${TOKEN}`);
    const bridge = await app.run("({ own: typeof window.puckWindow, node: typeof window.require, keys: Object.keys(window.nanomuseDesktop), platform: window.nanomuseDesktop.platform, version: window.nanomuseDesktop.version })");
    assert.deepEqual({ ...bridge, version: /^\d+\.\d+\.\d+$/.test(bridge.version) }, { own: "undefined", node: "undefined", keys: ["platform", "version", "build", "onQuickChat", "notifications", "onNotifications", "confirmStep", "confirmOver", "confirmChange"], platform: process.platform, version: true });
    await app.run("location.reload()").catch(() => undefined);
    await app.until(`${atHome} && window.first === ""`, "the page again, without a token");
    await sleep(300);
    const kept = JSON.parse(readFileSync(join(app.home, "settings.json"), "utf8"));
    assert.equal(kept.origin, home);
    assert.equal(kept.color, "#181819", "the base colour follows the page's design");
    assert.ok(!JSON.stringify(kept).includes(TOKEN) && !app.log().includes(TOKEN));
    assert.equal(await app.run("history.length"), 1);
  });

  await check("a plain address at home restarts the app once, says so, and can record then", async () => {
    const other = new App("plain");
    apps.push(other);
    await other.open("--host-resolver-rules=MAP puck.lan 127.0.0.1");
    const [port, at] = [other.port, `http://puck.lan:${puckPort}`];
    await other.connect(`${at}/#token=${TOKEN}`);
    await other.until(problem("not encrypted"), "the warning");
    await other.run("document.getElementById('anyway').click()");
    await other.until("document.querySelector('[role=status]').textContent.includes('restarts once')", "the word about the restart");
    await other.again(port);
    await other.until(`location.origin === ${JSON.stringify(at)} && document.readyState === "complete"`, "the server's page");
    assert.deepEqual(await other.run("[isSecureContext, typeof navigator.mediaDevices, window.first, document.visibilityState]"), [true, "object", `#token=${TOKEN}`, "visible"]);
    assert.ok(!readFileSync(join(other.home, "settings.json"), "utf8").includes(TOKEN) && !other.log().includes(TOKEN));
    await sleep(5_000);
    assert.equal(other.log().split("starts again").length, 2, "once");
    await other.close();
  });

  const stays = async (why) => {
    await sleep(500);
    assert.equal(await app.run("location.href"), `${home}/`, why);
    assert.equal((await app.pages()).length, 1, why);
  };
  // a press the page did not make up: without one nothing goes to the browser
  const go = async (url, pressed = true) => {
    if (pressed) await app.touch();
    return app.run(`(() => { const a = document.createElement("a"); a.href = ${JSON.stringify(url)}; document.body.append(a); a.click(); })()`);
  };

  await check("a page opens nothing in the browser by itself", async () => {
    await go(`${elsewhere}/unasked`, false);
    await app.run(`void window.open("${elsewhere}/unasked", "_blank")`);
    await stays("nobody pressed anything");
    assert.deepEqual(browser(), []);
  });

  await check("foreign pages and other ports go to the browser, a file nowhere", async () => {
    await go(`${elsewhere}/linked`);
    await stays("a link to another port");
    await go(`http://localhost:${puckPort}/`);
    await stays("the same server under another name");
    await app.touch();
    await app.run(`void window.open("${elsewhere}/opened", "_blank")`);
    await stays("window.open");
    assert.deepEqual(browser(), [`${elsewhere}/linked`, `http://localhost:${puckPort}/`, `${elsewhere}/opened`]);
    await go("file:///etc/hostname");
    await go("smb://nas/share");
    await app.run("void window.open('file:///etc/hostname')");
    await app.run(`location.href = "file://${root}resources/thin/address.html"`).catch(() => undefined);
    await stays("files and other schemes");
    assert.equal(browser().length, 3);
    assert.ok(!hits.some((h) => h.startsWith("foreign /linked") || h.startsWith("foreign /opened")), "the window itself asked nothing of them");
  });

  await check("a redirect to another server is stopped and the page stays", async () => {
    await go("/away");
    await stays("the redirect");
    assert.equal(browser().length, 3);
    assert.ok(!hits.includes("foreign /after-redirect"));
  });

  await check("frames: the server's own load, without a bridge; foreign ones do not", async () => {
    const own = await app.run(`new Promise((done) => { const f = document.createElement("iframe"); f.id = "own"; f.src = "/frame"; f.onload = () => done([f.contentDocument.body.innerText, typeof f.contentWindow.nanomuseDesktop, typeof f.contentWindow.puckWindow]); document.body.append(f); })`);
    assert.deepEqual(own, ["own frame", "undefined", "undefined"]);
    await app.run(`(() => { for (const src of ["${elsewhere}/in-frame", "/frame-away"]) { const f = document.createElement("iframe"); f.src = src; document.body.append(f); } })()`);
    await sleep(400);
    await app.run(`document.getElementById("own").contentWindow.location.href = "${elsewhere}/frame-moved"`);
    await sleep(500);
    assert.deepEqual(hits.filter((h) => /in-frame|frame-redirect|frame-moved/.test(h)), []);
    await stays("frames");
  });

  await check("a PDF of the server opens in its frame", async () => {
    await app.run(`(() => { const f = document.createElement("iframe"); f.src = "/paper.pdf"; f.style.height = "300px"; document.body.append(f); })()`);
    const end = Date.now() + 8_000;
    let viewer;
    while (!viewer && Date.now() < end) {
      await sleep(200);
      viewer = (await (await fetch(`http://127.0.0.1:${app.port}/json`)).json()).find((t) => t.url.startsWith("chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai/"));
    }
    assert.ok(viewer, "Chromium's viewer is there");
    await stays("the PDF");
  });

  await check("a download lands in the folder without a dialog, an unasked one does not", async () => {
    // a fresh page: nobody has pressed anything in it
    await app.run("window.before = true; location.reload()").catch(() => undefined);
    // the old page answers for a moment longer, and in that one something was pressed
    await app.until(`!window.before && ${atHome}`, "the page again");
    // more than once: a file this small is sometimes complete before the app has decided
    for (let n = 0; n < 12; n += 1) {
      await go("/file.txt", false);
      await sleep(60);
    }
    await stays("the unasked downloads");
    assert.equal(app.log().match(/download refused: nobody asked for it/g).length, 12);
    assert.deepEqual(readdirSync(join(work, "Downloads")), []);
    await go("/file.txt");
    await stays("the download");
    assert.equal(readFileSync(join(work, "Downloads", "file.txt"), "utf8"), "x");
    await go("/file.txt");
    await stays("the second one");
    assert.ok(existsSync(join(work, "Downloads", "file (2).txt")));
  });

  await check("a second start wakes the first and ends", async () => {
    const second = app.start();
    const code = await Promise.race([new Promise((done) => second.once("exit", done)), sleep(10_000).then(() => "still running")]);
    if (code === "still running") second.kill("SIGKILL");
    assert.equal(code, 0);
    await stays("the first one is untouched");
  });

  await check("a server that is gone gives the app's own page, and its return opens Puck again", async () => {
    await new Promise((done) => (server.close(done), server.closeAllConnections()));
    await app.run("location.reload()").catch(() => undefined);
    await app.until("document.activeElement?.id === 'retry'", "the page without a connection");
    assert.deepEqual(await app.run("[document.querySelector('h1').textContent, document.getElementById('reason').textContent.slice(0, 9), typeof window.nanomuseDesktop, document.getElementById('server').textContent]"), ["No connection to your Puck", "No answer", "undefined", `Server: ${home}`]);
    await app.run("document.getElementById('retry').click()");
    await app.until("document.getElementById('status').textContent === 'Still no connection.'", "the answer to Try again");
    server = http(puck);
    await listen(server, puckPort);
    // nobody presses anything: the app notices by itself
    await app.until("document.getElementById('status')?.textContent.startsWith('Connected again')", "the return is announced", 32_000);
    await app.until(atHome, "the server's page");
    assert.equal(await app.run("history.length"), 1);
  });

  await check("an error in front of the server counts as no connection", async () => {
    mode = "502";
    await app.run("location.reload()").catch(() => undefined);
    await app.until("document.getElementById('reason')?.textContent.includes('answers with an error')", "the reason");
    mode = "ok";
    await app.run("document.getElementById('retry').click()");
    await app.until(atHome, "the server's page");
  });
  await app.close();

  await check("a server that forwards everything elsewhere is named, not followed", async () => {
    mode = "redirect";
    await app.open();
    await app.until("document.getElementById('reason')?.textContent.includes('forwards')", "the reason");
    assert.ok(!hits.includes("foreign /after-redirect"));
    assert.equal(browser().length, 3);
    mode = "ok";
    await app.run("document.getElementById('change').click()");
    await app.until("document.getElementById('address')?.value !== undefined && document.getElementById('back').hidden === false", "the address page with a way back");
    assert.equal(await app.run("document.getElementById('address').value"), home);
    await app.run("document.getElementById('back').click()");
    await app.until(atHome, "the server's page");
  });

  await check("a certificate that is not valid is never waved through", async () => {
    const strict = new App("certificate", { origin: `https://localhost:${securePort}` });
    apps.push(strict);
    await strict.open();
    await strict.until("document.getElementById('reason')?.textContent.includes('certificate')", "the reason");
    assert.equal(await strict.run("document.querySelectorAll('button').length"), 2, "no button to go on anyway");
    assert.ok(!hits.some((h) => h.startsWith("secure")));
    await strict.close();
  });

  await check("a damaged settings file leads to the address page", async () => {
    const odd = new App("odd");
    apps.push(odd);
    writeFileSync(join(odd.home, "settings.json"), '{"origin":"file:///etc/passwd"');
    await odd.open();
    await odd.until("document.activeElement?.id === 'address'", "the address page");
    assert.equal(await odd.run("document.getElementById('back').hidden"), true);
    await odd.close();
  });
  assert.ok(!existsSync(join(work, ".nanomuse")), "nothing in the other app's folder");
  console.log(`# ${passed} passed`);
} catch (exc) {
  console.error(`not ok ${passed + 1}`, exc);
  for (const a of apps) if (existsSync(join(a.home, "desktop.log"))) console.error(a.log());
  process.exitCode = 1;
} finally {
  await Promise.all(apps.filter((a) => a.child).map((a) => a.close()));
  for (const s of [server, foreign, secure, stranger]) (s.close(), s.closeAllConnections());
  rmSync(work, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
}
