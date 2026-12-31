// The PIN window for buying and deleting, with a real server and the real web app in the window: set
// up, a wrong PIN, a purchase, "Not now", an answer from elsewhere, and where the focus is each time.
//   npm run check:thin:confirm
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { kit, program, root, sleep } from "./app.mjs";

const python = process.env.PUCK_PYTHON ?? join(root, "..", "..", ".venv", "bin", "python");
const work = mkdtempSync(join(tmpdir(), "puck-confirm-"));
const port = await new Promise((done) => {
  const free = createServer().listen(0, "127.0.0.1", () => {
    const { port } = free.address();
    free.close(() => done(port));
  });
});
const at = `http://127.0.0.1:${port}`;
let errors = "";
const server = spawn(python, [join(root, "tests/thin/confirm_server.py"), work, String(port)], { stdio: ["ignore", "ignore", "pipe"], env: { ...process.env, HOME: work } });
server.stderr.on("data", (data) => (errors = (errors + data).slice(-3_000)));
const bought = async () => (await fetch(`${at}/test/bought`)).json();
const api = (path, body) => fetch(at + path, { method: "POST", headers: { authorization: "Bearer throwaway-token", "content-type": "application/json" }, body: JSON.stringify(body) });

const { App } = kit(work, program);
const app = new App("app");
let passed = 0;
async function check(name, run) {
  await run();
  console.log(`ok ${(passed += 1)} - ${name}`);
}
const PIN = "confirm.html";
const button = (text) => `[...document.querySelectorAll("button")].filter((b) => b.offsetParent && (b.textContent.trim() === ${JSON.stringify(text)} || b.getAttribute("aria-label") === ${JSON.stringify(text)})).at(-1)`;
/** As a keyboard does it: the button has the focus, then Enter. */
async function press(text, page) {
  await app.until(`!!${button(text)} && !${button(text)}.disabled`, `the button ${text}`, 12_000, page);
  await app.run(`${button(text)}.focus()`, page);
  await enter(page);
}
async function enter(page) {
  for (const type of ["keyDown", "keyUp"]) await app.command("Input.dispatchKeyEvent", { type, key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, ...(type === "keyDown" ? { text: "\r" } : {}) }, page).catch(() => undefined);
}
async function fill(id, text) {
  await app.run(`document.getElementById("${id}").focus()`, PIN);
  await app.command("Input.insertText", { text }, PIN);
}
const focus = (page) => app.run(`document.activeElement.id || document.activeElement.textContent.trim()`, page);
const gone = async () => {
  for (let i = 0; i < 60 && (await app.pages(PIN)).length; i += 1) await sleep(100);
  if ((await app.pages(PIN)).length) assert.fail(`the window is still there: ${await app.run("document.body.innerText", PIN)}`);
};
const opened = () => app.until(`document.activeElement?.id === "about" && document.getElementById("about").innerText`, "the PIN window", 12_000, PIN);
async function buy() {
  await fetch(`${at}/test/buy`);
  await api("/api/threads/main/send", { text: "buy it" });
  await app.until(`!!${button("Yes")}`, "the question");
}

try {
  for (let i = 0; i < 160 && !(await fetch(`${at}/api/health`).then((r) => r.ok, () => false)); i += 1) await sleep(250);
  await app.open("--password-store=basic");
  await app.connect(`${at}/#token=throwaway-token`);
  await app.until(`!!localStorage.getItem("nanomuse_token")`, "signed in");
  await api("/api/onboarded", { onboarded: true });
  await app.run(`localStorage.setItem("nanomuse_locale", "en"); location.reload()`);

  await check("the first PIN is set in a window of the app's own, and the page has no field for it", async () => {
    await press("Settings");
    await press("Set a PIN…");
    await app.until(`document.activeElement?.id === "about"`, "the text has the focus", 12_000, PIN);
    assert.equal(await app.run(`document.getElementById("now").hidden`, PIN), true);
    await fill("fresh", "123456");
    await fill("again", "123456");
    await enter(PIN);
    await app.until(`document.getElementById("problem").textContent.includes("simple row") && document.activeElement.id === "fresh"`, "the weak PIN refused", 12_000, PIN);
    await fill("fresh", "83-tulip");
    await fill("again", "83-tulip");
    await enter(PIN);
    await gone();
    await app.until(`document.body.innerText.includes("On. Set up are:")`, "the setup in the page");
    assert.equal(await app.run(`document.querySelectorAll("#confirm-title ~ * input").length`), 0);
    assert.ok(!app.log().includes("tulip"));
  });

  await check("a purchase: the step is read first, a wrong PIN is said, the right one buys", async () => {
    await press("Chat");
    await buy();
    await press("Yes");
    assert.match(await opened(), /press “Order” 1[\s\S]*49\.90 €[\s\S]*shop\.example/);
    await fill("pin", "wrong-1");
    await enter(PIN);
    await app.until(`document.getElementById("problem").textContent === "That PIN is wrong. Tries left: 4." && document.activeElement.id === "pin" && !document.activeElement.value`, "the wrong PIN said", 12_000, PIN);
    assert.deepEqual(await bought(), []);
    await fill("pin", "83-tulip");
    await enter(PIN);
    await gone();
    await app.until(`document.activeElement.textContent.includes("Approved")`, "the focus on the settled line");
    assert.deepEqual(await bought(), [1]);
  });

  await check("Not now answers nothing and leads back to the button", async () => {
    await buy();
    await press("Yes");
    await opened();
    await press("Not now", PIN);
    await gone();
    await app.until(`document.activeElement.textContent === "Yes"`, "the focus on the button");
    assert.deepEqual(await bought(), [1]);
  });

  await check("answered elsewhere, the window closes and the card says how", async () => {
    await press("Yes");
    await opened();
    const { waiting } = (await (await fetch(`${at}/api/rooms`, { headers: { authorization: "Bearer throwaway-token" } })).json()).tasks;
    assert.equal((await api(`/api/approvals/${waiting[0].id}`, { approved: false })).status, 200);
    await gone();
    await app.until(`document.activeElement.textContent.includes("Denied")`, "the focus on the settled line");
    assert.deepEqual(await bought(), [1]);
  });

  await check("the vault takes over with the PIN that is set up, and its own PIN buys from then on", async () => {
    await press("Settings");
    const row = `[...document.querySelectorAll("button")].find((b) => b.textContent.trim().startsWith("Connections"))`;
    await app.until(`!!${row}`, "the way to the connections");
    await app.run(`${row}.click()`);
    await app.until(`!![...document.querySelectorAll("button")].find((b) => b.textContent.includes("Logins from your password manager"))`, "the vault's card");
    await app.run(`[...document.querySelectorAll("button")].find((b) => b.textContent.includes("Logins from your password manager")).click()`);
    await app.until(`!!document.querySelector("[name=code]")`, "the field for the code");
    await app.run(`document.querySelector("[name=code]").focus()`);
    await app.command("Input.insertText", { text: await (await fetch(`${at}/test/code`)).json() });
    await press("Connect");
    await app.until(`document.body.innerText.includes("For the next 15 minutes")`, "connected to the vault");
    await press("Settings");
    await press("Use the PIN and passkeys of the password vault");
    await app.until(`document.activeElement?.id === "about"`, "the text has the focus", 12_000, PIN);
    assert.match(await app.run("document.body.innerText", PIN), /One PIN for both[\s\S]*PIN for buying and deleting/);
    await fill("pin", "83-tulip");
    await enter(PIN);
    await gone();
    await app.until(`document.body.innerText.includes("These belong to the password vault")`, "the vault in the settings");

    const before = (await bought()).length;
    await press("Chat");
    await buy();
    await press("Yes");
    await opened();
    assert.match(await app.run("document.body.innerText", PIN), /PIN of the password vault/);
    assert.equal(await app.run(`document.getElementById("other").hidden`, PIN), true);
    await fill("pin", "83-tulip");
    await enter(PIN);
    await app.until(`document.getElementById("problem").textContent.includes("Tries left: 4")`, "the old PIN refused", 12_000, PIN);
    await fill("pin", "olive-52");
    await enter(PIN);
    await gone();
    await app.until(`document.activeElement.textContent.includes("Approved")`, "the focus on the settled line");
    assert.equal((await bought()).length, before + 1);
    assert.equal((await (await fetch(`${at}/test/opened`)).json()).at(-1), "confirmed");
    assert.ok(!/olive|tulip/.test(app.log() + errors));
  });

  await check("the page gets no window without somebody pressing something", async () => {
    await sleep(10_500);
    const refused = await app.command("Runtime.evaluate", { expression: `window.nanomuseDesktop.confirmChange({ what: "pin" }).then(() => "opened", () => "refused")`, awaitPromise: true, returnByValue: true });
    assert.equal(refused.result.value, "refused");
    assert.equal((await app.pages(PIN)).length, 0);
  });
  console.log(`1..${passed}`);
} catch (exc) {
  console.error(exc, errors, app.child ? app.log() : "");
  process.exitCode = 1;
} finally {
  await app.close().catch(() => undefined);
  server.kill();
  process.exit();
}
