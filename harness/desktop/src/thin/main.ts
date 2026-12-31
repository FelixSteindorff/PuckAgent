/**
 * The thin desktop app (docs/desktop-thin.md, stages D1, D2 and H1): a window for the
 * web app of the person's own server, what a program on the desktop needs around it, and, where the
 * person allows it, the helper that carries out steps on this computer (helper.ts). It thinks
 * nothing and shares no file with the app in ../main.ts; both can be open at once.
 *
 * No message box of Electron's is used: GTK draws them outside the tree a screen reader reads.
 */
import { app, BrowserWindow, globalShortcut, ipcMain, Menu, nativeImage, nativeTheme, Notification, net, powerMonitor, safeStorage, screen, shell, Tray, type DownloadItem, type IpcMainEvent, type IpcMainInvokeEvent, type MenuItemConstructorOptions } from "electron";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { appendFileSync, existsSync, mkdirSync, renameSync, rmSync, statSync } from "node:fs";
import { homedir, hostname } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";
import { readableWindow } from "../accessibility";
import { autostartFile, lastingPath, readAutostart, writeAutostart } from "../autostart";
import { otherInstalled, readRelease, releaseId, releaseLabel, type Installed, type Release } from "../installed";
import { rotateLogIfNeeded } from "../log-rotate";
import { EXTERNAL_URL, ownPage, sameOrigin } from "../navigation";
import { editContextMenu, installWindowPermissions } from "../window-permissions";
import { checkServer, firstUrl, parseAddress, plainHome, problemOf, retryDelay, type Problem } from "./address";
import { ask } from "./ask";
import { acceptVault, acceptWish, ConfirmDesk } from "./confirm";
import { DownloadList, freePath, fromServer, opens, safeName } from "./downloads";
import { forLog, guardRequests, guardWindow } from "./guard";
import { HelperHost, type Child, type Fetched, type Question } from "./helper";
import { acceptIssued, KeyFile } from "./helper-key";
import { APP_IDS, envName, readAppId } from "./identity";
import { acceptNotice, NoticeBoard, placeOf, type Notice } from "./notices";
import { oldAppRuns } from "./old-app";
import { SettingsFile, SHORTCUTS, SWITCHES, type Bounds, type Switches } from "./settings";
import { fill, langOf, WORDS } from "./strings";
import { APP_NAME, windowTitle } from "./title";
import { OwnWindows } from "./windows";

const DOCS_PAGE = "https://github.com/FelixSteindorff/PuckAgent/blob/main/docs/desktop-thin.md";
const ISSUES_PAGE = "https://github.com/FelixSteindorff/PuckAgent/issues";
/** Long enough for a screen reader to say what happened before the page changes. */
const SPOKEN_MS = 1_500;
/** The same for the longer sentence before the app starts again by itself. */
const SPOKEN_RESTART_MS = 4_000;
/** A page may open the browser this long after the person pressed something in it, as in a browser. */
const ASKED_MS = 10_000;
/** A download may take the server a moment to put together. */
const ASKED_DOWNLOAD_MS = 60_000;
const OLD_APP_CHECK_MS = 10_000;
const INSTALLED_CHECK_MS = 60_000;

readableWindow(app.commandLine);
app.setName(APP_NAME);
const APP_ID = readAppId(join(__dirname, "..", ".."));
const givenHome = process.env[envName(APP_ID, "HOME")];
const TOKEN_ENV = envName(APP_ID, "TOKEN");
app.setDesktopName(`${APP_ID}.desktop`);
// its own folder, set before the lock below: the lock lives in it, so both apps can run side by side
const home = givenHome ? resolve(givenHome) : join(app.getPath("appData"), APP_ID);
mkdirSync(home, { recursive: true, mode: 0o700 });
app.setPath("userData", home);
// a switch of Chromium, so an address typed just now needs a new start (`startAgain`)
const plain = plainHome(new SettingsFile(home).get().origin);
if (plain) app.commandLine.appendSwitch("unsafely-treat-insecure-origin-as-secure", plain);

const pages = join(__dirname, "..", "..", "resources", "thin");
const pagesHref = pathToFileURL(pages).href;
const icon = join(__dirname, "..", "..", "resources", "app-icon.png");
const logPath = join(home, "desktop.log");

function log(line: string): void {
  try {
    rotateLogIfNeeded(home, {
      sizeOf: (path) => statSync(path, { throwIfNoEntry: false })?.size,
      remove: (path) => rmSync(path, { force: true }),
      rename: renameSync,
    });
    appendFileSync(logPath, `${new Date().toISOString()} ${line}\n`, { mode: 0o600 });
  } catch {
    /* no log is no reason to stop */
  }
}

let running: Release | undefined;
// Electron's own answer to an error nobody caught is a box a screen reader cannot read
process.on("uncaughtException", (exc) => log(`error: ${exc.stack ?? String(exc)}`));
process.on("unhandledRejection", (exc) => log(`error: ${String(exc)}`));

/** The packaged version.json, or the repository's. Read once: the file may be the next build's later. */
function release(): Release {
  return (running ??= readRelease(app.isPackaged ? process.resourcesPath : join(__dirname, "..", "..", "..", "..", "nanomuse")) ?? { version: app.getVersion() });
}

let settings: SettingsFile;
let window: BrowserWindow | null = null;
/** The token of a pasted link, until the server's page has taken it. Memory only. */
// from a start again after a sign-in link: in memory only, and no child gets it
let token: string | undefined = process.env[TOKEN_ENV];
delete process.env[TOKEN_ENV];
/** Goes up with every page the app opens; what was started for an earlier one is void. */
let step = 0;
let lastCrash = 0;
let quitting = false;
/** Started with the computer: the window stays away until somebody asks for it. */
let hidden = false;
let tray: Tray | null = null;
let waiting = 0;
let line = "lost";
let newer: Installed | undefined;
/** Where a notification leads once the server's page is there again. */
let place: string | undefined;
let shortcutState: "off" | "on" | "old" | "taken" = "off";
const own = new OwnWindows(pages, icon);
const downloads = new DownloadList();

const origin = (): string | null => settings.get().origin ?? null;
const onServer = (): boolean => window !== null && !window.isDestroyed() && sameOrigin(window.webContents.getURL(), origin());
const lang = () => langOf(app.getLocale());
const words = () => WORDS[lang()];
const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

function openExternal(url: string): void {
  if (EXTERNAL_URL.test(url)) void shell.openExternal(url).catch((exc) => log(`browser: ${String(exc)}`));
}

const asked = new Map<number, (ms: number) => void>();
let askedId = 0;

/** How long ago the person did something in the server's page. The preload knows; the page cannot say it. */
function sinceInput(): Promise<number> {
  return new Promise((done) => {
    const id = (askedId += 1);
    const end = (ms: number) => {
      clearTimeout(timer);
      asked.delete(id);
      done(ms);
    };
    const timer = setTimeout(() => end(Number.POSITIVE_INFINITY), 1_000);
    asked.set(id, end);
    if (onServer()) window?.webContents.send("puck:since-input", id);
    else end(Number.POSITIVE_INFINITY);
  });
}

/** For addresses that come from a page: only when the person pressed something for it. */
async function openAsked(url: string): Promise<void> {
  if ((await sinceInput()) <= ASKED_MS) openExternal(url);
  else log(`browser: not asked for, not opened: ${forLog(url)}`);
}

async function openOwn(page: "address.html" | "offline.html", query: Record<string, string>): Promise<void> {
  if (!window || window.isDestroyed()) return;
  await window.loadFile(join(pages, page), { query: { lang: lang(), ...query } }).catch((exc) => log(`own page: ${String(exc)}`));
}

function showAddress(): void {
  step += 1;
  void openOwn("address.html", origin() ? { origin: origin()! } : {});
}

function showServer(): void {
  const at = origin();
  if (!window || window.isDestroyed()) return;
  if (!at) return showAddress();
  step += 1;
  // a failed load arrives as did-fail-load, with its reason
  const url = token || !place ? firstUrl(at, token) : `${at}${place}`;
  place = undefined;
  void window.loadURL(url).catch(() => undefined);
}

function showOffline(problem: Problem): void {
  const mine = ++step;
  log(`no connection: ${problem}`);
  void openOwn("offline.html", { reason: problem, origin: origin() ?? "" });
  void (async () => {
    for (let attempt = 0; ; attempt += 1) {
      await wait(retryDelay(attempt));
      if (mine !== step || !window || window.isDestroyed()) return;
      if ((await tryServer(mine)) === undefined) return;
    }
  })();
}

/** From the server: the page where it is. From a page of the app's own: the server from the start. */
function reload(): void {
  if (onServer()) window?.webContents.reload();
  else showServer();
}

/** Asks the server once; when it answers, says so on the page and goes back to it. */
async function tryServer(mine: number): Promise<Problem | undefined> {
  const at = origin();
  if (!at) return "unreachable";
  const problem = await checkServer(at, ask);
  if (problem || mine !== step) return problem;
  step += 1;
  const next = step;
  window?.webContents.send("puck:reachable");
  void wait(SPOKEN_MS).then(() => {
    if (next === step) showServer();
  });
  return undefined;
}

/** Only the top frame of one of the app's own pages may call. */
function fromOwnPage(event: IpcMainInvokeEvent): void {
  const frame = event.senderFrame;
  if (!window || (event.sender !== window.webContents && !own.has(event.sender)) || !frame || frame !== event.sender.mainFrame || !ownPage(frame.url, pagesHref)) {
    log(`call refused: ${frame ? forLog(frame.url) : "?"}`);
    throw new Error("not allowed");
  }
}

/** Only the preload in the top frame of the server's page may say something. */
function fromServerPage(event: IpcMainEvent | IpcMainInvokeEvent): boolean {
  const frame = event.senderFrame;
  return Boolean(window && !window.isDestroyed() && event.sender === window.webContents && frame && frame === event.sender.mainFrame && sameOrigin(frame.url, origin()));
}

function installCalls(): void {
  ipcMain.handle("puck:connect", async (event, input: unknown, anyway: unknown) => {
    fromOwnPage(event);
    const mine = step;
    const address = parseAddress(typeof input === "string" ? input : "");
    if ("error" in address) return { error: address.error };
    if (address.unprotected && anyway !== true) return { error: "confirm" };
    const problem = await checkServer(address.origin, ask);
    if (problem) return { error: problem };
    if (mine !== step) return { error: "unreachable" };
    // the yes to use this computer was for the server before
    settings.set({ ...(origin() && origin() !== address.origin ? { useComputer: false } : {}), origin: address.origin });
    void helper.tick();
    token = address.token;
    log(`server: ${address.origin}`);
    step += 1;
    const next = step;
    const again = plainHome(address.origin) !== undefined && plainHome(address.origin) !== plain;
    void wait(again ? SPOKEN_RESTART_MS : SPOKEN_MS).then(() => {
      if (next !== step) return;
      if (again) startAgain();
      else showServer();
    });
    return { ok: true, again };
  });
  ipcMain.handle("puck:retry", async (event) => {
    fromOwnPage(event);
    const problem = await tryServer(step);
    return problem ? { error: problem } : { ok: true };
  });
  ipcMain.handle("puck:change-address", (event) => {
    fromOwnPage(event);
    showAddress();
  });
  ipcMain.handle("puck:back", (event) => {
    fromOwnPage(event);
    showServer();
  });
}

// ---- the window and the background ----------------------------------------------------------

function showMain(): BrowserWindow {
  hidden = false;
  if (!window || window.isDestroyed()) {
    window = createWindow();
    showServer();
  }
  const win = window;
  if (!win.isVisible() && settings.get().maximized) win.maximize();
  if (win.isMinimized()) win.restore();
  win.show();
  // some window managers keep a window that was asked for behind the others
  win.moveTop();
  win.setAlwaysOnTop(true);
  win.setAlwaysOnTop(false);
  win.focus();
  return win;
}

/** Shows the place in the web app a notification is about, without losing what is being written. */
function openAt(url: string): void {
  const to = placeOf(url);
  const win = showMain();
  if (!onServer()) {
    place = to;
    return;
  }
  // In order: the page takes it itself; the way its service worker uses; a tab by its hash; and for a
  // chat over plain http a fresh load, unless a message is half written.
  void win.webContents
    .executeJavaScript(
      `((url) => {
        const event = new CustomEvent("puck:open", { detail: { url }, cancelable: true });
        if (!window.dispatchEvent(event)) return "page";
        if (navigator.serviceWorker) {
          navigator.serviceWorker.dispatchEvent(new MessageEvent("message", { data: { type: "open", url } }));
          return "worker";
        }
        const at = new URL(url, location.origin);
        const tab = at.searchParams.get("tab") ?? (at.searchParams.has("thread") ? null : "chat");
        if (tab) { location.hash = tab; return "tab"; }
        if ([...document.querySelectorAll("textarea")].some((field) => field.value.trim())) return "kept";
        location.assign(url);
        return "load";
      })(${JSON.stringify(to)})`,
    )
    .then((how) => log(`opened by ${String(how)}`))
    .catch((exc) => log(`open: ${String(exc)}`));
}

/** A question or news in a window of the app's own; the number of the button, or -1 for none. */
function question(name: string, title: string, text: string, buttons: string[]): Promise<number> {
  return new Promise((done) => {
    // the same question asked again is a new one
    own.get(name)?.destroy();
    let picked = -1;
    const win = own.show(name, { page: "question.html", query: { lang: lang(), title, text, button: buttons }, width: 520, height: 330, closed: () => {
      answers.delete(id);
      done(picked);
    } });
    const id = win.webContents.id;
    answers.set(id, (index) => {
      picked = index;
      win.close();
    });
  });
}
const answers = new Map<number, (index: number) => void>();

function quit(): void {
  quitting = true;
  app.quit();
}

/** Closing the window: into the background, with one word about it the first time. */
function closeWindow(win: BrowserWindow): void {
  own.get("find")?.close();
  win.hide();
  if (settings.get().closeExplained) return;
  keep({ closeExplained: true });
  const w = words();
  void question("closed", w.closeTitle, w.closeText, [w.keep, w.quit]).then((picked) => {
    if (picked === 1) quit();
  });
}

function keep(change: Parameters<SettingsFile["set"]>[0]): void {
  try {
    settings.set(change);
  } catch (exc) {
    log(`settings: ${String(exc)}`);
  }
}

// ---- notifications, the number, the icon in the panel ---------------------------------------

/** Small: the picture goes over the D-Bus whole, and Electron waits for the answer. */
let noteIcon: Electron.NativeImage | undefined;

function show(notice: Notice, clicked: () => void): { close(): void } {
  if (!Notification.isSupported()) return { close: () => undefined };
  const note = new Notification({ title: notice.title, body: notice.body, icon: (noteIcon ??= nativeImage.createFromPath(icon).resize({ width: 64, height: 64 })) });
  note.on("click", clicked);
  note.show();
  return note;
}

const board = new NoticeBoard({
  enabled: () => settings.on("notifications"),
  inFront: () => Boolean(window && !window.isDestroyed() && window.isVisible() && window.isFocused() && onServer()),
  show,
  open: openAt,
  now: Date.now,
});

/** News of the app itself. Shown with the window in front as well: no page says it there. */
const news = new Map<string, { close(): void }>();
function tell(tag: string, title: string, body: string, clicked: () => void): boolean {
  if (!settings.on("notifications") || !Notification.isSupported()) return false;
  news.get(tag)?.close();
  news.set(tag, show({ title, body, tag, url: "/" }, clicked));
  return true;
}

function setWaiting(count: number): void {
  if (count === waiting) return;
  waiting = count;
  app.setBadgeCount(count);
  buildMenus();
}

function applyTray(): void {
  if (!settings.on("tray")) {
    tray?.destroy();
    tray = null;
    return;
  }
  if (tray) return;
  try {
    tray = new Tray(nativeImage.createFromPath(icon).resize({ width: 22, height: 22 }));
    tray.on("click", () => void showMain());
  } catch (exc) {
    log(`tray: ${String(exc)}`);
  }
  buildMenus();
}

// ---- the key ---------------------------------------------------------------------------------

const shortcutKey = (): string => settings.get().shortcutKey ?? SHORTCUTS[0];

function quickChat(): void {
  if (window && !window.isDestroyed() && window.isVisible() && window.isFocused()) {
    if (settings.on("background")) window.hide();
    else window.minimize();
    return;
  }
  showMain().webContents.send("puck:quick-chat");
}

function applyShortcut(): void {
  const before = shortcutState;
  const key = shortcutKey();
  if (!settings.on("shortcut")) shortcutState = "off";
  else if (oldAppRuns()) shortcutState = "old";
  else if (globalShortcut.isRegistered(key)) shortcutState = "on";
  else {
    globalShortcut.unregisterAll();
    let ok = false;
    try {
      ok = globalShortcut.register(key, quickChat);
    } catch (exc) {
      log(`key: ${String(exc)}`);
    }
    shortcutState = ok ? "on" : "taken";
  }
  if (shortcutState === "off" || shortcutState === "old") globalShortcut.unregisterAll();
  if (before === shortcutState) return;
  log(`key: ${shortcutState}`);
  own.send("settings", "puck:settings-changed");
}

// ---- the helper on this computer --------------------------------------------------------------

const pageAnswers = new Map<number, (answer: unknown) => void>();
let pageAsked = 0;

/** Has the preload in the server's page fetch something: it has the token, and the app never holds one. */
async function throughPage(channel: "puck:computer-key" | "puck:confirm-call", what: unknown): Promise<{ status: number; body?: unknown }> {
  if (!onServer()) return { status: 0 };
  const id = (pageAsked += 1);
  const answer = await new Promise<unknown>((done) => {
    const end = (value: unknown) => {
      clearTimeout(timer);
      pageAnswers.delete(id);
      done(value);
    };
    const timer = setTimeout(() => end(undefined), 30_000);
    pageAnswers.set(id, end);
    window?.webContents.send(channel, id, what);
  });
  const { status, body } = (answer ?? {}) as { status?: unknown; body?: unknown };
  return { status: typeof status === "number" ? status : 0, body };
}

async function fetchKey(): Promise<Fetched> {
  const at = origin();
  if (!at || !onServer()) return { error: "waiting" };
  const { status, body } = await throughPage("puck:computer-key", computerName());
  if (status !== 200) log(`helper: no key, ${status || "no answer"}`);
  if (status === 404 || status === 405) return { error: "old" };
  if (status === 409) return { error: "account" };
  const key = status === 200 && origin() === at ? acceptIssued(body, at) : undefined;
  return key ? { key } : { error: "waiting" };
}

const computerName = (): string => hostname().replace(/\.local$/, "").slice(0, 60) || "computer";

function computerId(): string {
  const known = settings.get().computerId;
  if (known) return known;
  const made = randomUUID();
  keep({ computerId: made });
  return made;
}

/** Packaged: the program beside the app. From the repository: the Python of its .venv. */
function helperProgram(): { command: string; args: string[]; cwd: string } | undefined {
  if (app.isPackaged) {
    const command = join(process.resourcesPath, "helper", process.platform === "win32" ? "puck-helper.exe" : "puck-helper");
    return existsSync(command) ? { command, args: [], cwd: homedir() } : undefined;
  }
  const cwd = join(__dirname, "..", "..", "..", "..");
  const command = join(cwd, ".venv", ...(process.platform === "win32" ? ["Scripts", "python.exe"] : ["bin", "python"]));
  return existsSync(command) ? { command, args: ["-m", "nanomuse.helper"], cwd } : undefined;
}

function spawnHelper(line: (text: string) => void, gone: (why: string) => void): Child | undefined {
  const program = helperProgram();
  if (!program) return undefined;
  const child = spawn(program.command, program.args, { cwd: program.cwd, stdio: ["pipe", "pipe", "pipe"], windowsHide: true });
  createInterface({ input: child.stdout }).on("line", line);
  createInterface({ input: child.stderr }).on("line", (text) => log(`helper: ${text.slice(0, 300)}`));
  child.stdin.on("error", () => undefined);
  let over = false;
  const once = (why: string) => {
    if (over) return;
    over = true;
    gone(why);
  };
  child.on("error", (exc) => once(exc.message));
  child.on("exit", (code, signal) => once(String(signal ?? code)));
  return {
    write: (text) => void child.stdin.write(`${text}\n`),
    end: () => void child.stdin.end(),
    kill: () => {
      if (!over) child.kill("SIGKILL");
    },
  };
}

/** What belongs to this app: a step on this computer may neither read nor change it. */
function ownPlaces(): string[] {
  const local = join(homedir(), ".local");
  const places = [home, process.resourcesPath];
  // the settings of the other form of this app: the key of its helper lies there
  for (const id of APP_IDS) places.push(join(app.getPath("appData"), id));
  // what starts them and the full app (release/linux-preview.sh, release/linux-app.sh)
  for (const id of [...APP_IDS, "puck"]) places.push(autostartFile(id), join(local, "bin", id), join(local, "share", "applications", `${id}.desktop`), join(local, "opt", id));
  if (app.isPackaged) {
    const folder = dirname(process.execPath);
    places.push(folder);
    // versions side by side, and the link that says which one starts
    if (existsSync(join(dirname(folder), "current"))) places.push(dirname(folder));
  }
  if (process.env.APPIMAGE) places.push(process.env.APPIMAGE);
  return places;
}

let asking: Question | undefined;
let askNote: { close(): void } | undefined;

/** Shown without taking the focus, and said by a notification, so that nobody types into it. */
function showQuestion(question: Question): void {
  asking = question;
  own.get("allow")?.destroy();
  const { id } = question;
  const win = own.show("allow", {
    page: "allow.html",
    query: { lang: lang() },
    width: 620,
    height: 460,
    quiet: true,
    closed: () => {
      if (asking?.id === id) helper.answer(id, false);
    },
  });
  win.once("show", () => win.flashFrame(true));
  win.once("focus", () => win.flashFrame(false));
  askNote?.close();
  // also with notifications switched off: without a word nobody would know that something waits
  askNote = show({ title: question.title, body: words().questionHint, tag: "allow", url: "/" }, focusQuestion);
  buildMenus();
}

function focusQuestion(): void {
  const win = own.get("allow");
  if (!win) return;
  win.show();
  win.focus();
}

let answeredHere = "";

function questionOver(id: string, status: string): void {
  if (asking?.id !== id) return;
  asking = undefined;
  askNote?.close();
  askNote = undefined;
  const win = own.get("allow");
  // somebody is reading it: the window does not go without a word
  if (win?.isFocused() && answeredHere !== id) {
    const w = words();
    askNote = show({ title: w.questionGone, body: w.questionPhone, tag: "allow", url: "/" }, () => undefined);
  }
  win?.destroy();
  log(`helper: question ${status}`);
  buildMenus();
}

let keys: KeyFile | undefined;
const keyFile = (): KeyFile =>
  (keys ??= new KeyFile(home, {
    possible: async () => (process.platform !== "linux" || !["basic_text", "unknown"].includes(safeStorage.getSelectedStorageBackend())) && (await safeStorage.isAsyncEncryptionAvailable()),
    seal: async (text) => (await safeStorage.encryptStringAsync(text)).toString("base64"),
    open: async (sealed) => (await safeStorage.decryptStringAsync(Buffer.from(sealed, "base64"))).result,
  }));

const helper = new HelperHost({
  spawn: spawnHelper,
  fetchKey,
  signOut: async (key) => {
    try {
      const { status } = await net.fetch(`${key.base}/v1/auth/sign-out`, { method: "POST", headers: { authorization: `Bearer ${key.key}`, "content-type": "application/json" }, body: "{}", credentials: "omit", redirect: "error", signal: AbortSignal.timeout(10_000) });
      return status === 204 || status === 200 || status === 401;
    } catch {
      return false;
    }
  },
  keys: {
    load: () => keyFile().load(),
    get: () => keyFile().get(),
    set: (next) => keyFile().set(next),
    over: () => keyFile().over(),
    signedOut: (key) => keyFile().signedOut(key),
  },
  enabled: () => settings.on("useComputer"),
  newId: () => keep({ computerId: randomUUID() }),
  signedOutElsewhere: () => {
    keep({ useComputer: false });
    const w = words();
    tell("signed-out", w.signedOutTitle, w.signedOutText, showSettings);
    own.send("settings", "puck:settings-changed");
  },
  origin,
  start: () => ({ device: computerId(), name: computerName(), lang: lang(), folder: join(home, "helper"), closed: ownPlaces() }),
  ask: showQuestion,
  asked: questionOver,
  changed: () => own.send("settings", "puck:settings-changed"),
  log,
  now: Date.now,
  later: (ms, run) => {
    const timer = setTimeout(run, ms);
    timer.unref();
    return { cancel: () => clearTimeout(timer) };
  },
});

function installHelperCalls(): void {
  const fromAllow = (event: IpcMainInvokeEvent): boolean => {
    fromOwnPage(event);
    return event.sender === own.get("allow")?.webContents;
  };
  ipcMain.handle("puck:question", (event) => (fromAllow(event) ? asking : undefined));
  ipcMain.handle("puck:allow", (event, id: unknown, allow: unknown) => {
    if (!fromAllow(event) || !asking || asking.id !== id) return;
    answeredHere = asking.id;
    helper.answer(asking.id, allow === true);
  });
  ipcMain.handle("puck:accept-level", (event) => {
    fromOwnPage(event);
    if (event.sender === own.get("settings")?.webContents) helper.acceptLevel();
  });
  ipcMain.handle("puck:show-copies", async (event) => {
    fromOwnPage(event);
    const copies = join(home, "helper", "copies");
    return existsSync(copies) && (await shell.openPath(copies)) === "";
  });
  for (const channel of ["puck:computer-key", "puck:confirm-call"]) {
    ipcMain.on(channel, (event, id: unknown, answer: unknown) => {
      if (fromServerPage(event) && typeof id === "number") pageAnswers.get(id)?.(answer);
    });
  }
}

// ---- the PIN for buying and deleting ------------------------------------------------------------

const desk = new ConfirmDesk({
  call: (message) => throughPage("puck:confirm-call", message),
  knownKey: () => {
    const known = settings.get().confirmKey;
    return known && known.origin === origin() ? known.key : undefined;
  },
  keepKey: (key) => {
    const at = origin();
    if (at) keep({ confirmKey: { origin: at, key } });
  },
  open: (closed) => {
    own.get("confirm")?.destroy();
    own.show("confirm", { page: "confirm.html", query: { lang: lang() }, width: 620, height: 560, parent: window, closed });
  },
  close: () => {
    own.get("confirm")?.destroy();
    // back to the question in the chat; the page puts the focus where it was
    if (window && !window.isDestroyed() && window.isVisible()) {
      window.focus();
      window.webContents.focus();
    }
  },
  computer: () => settings.get().computerId,
  agreed: (command, folder, yes) => helper.agreed(command, folder, yes),
  now: Date.now,
});

function installConfirmCalls(): void {
  // the page may ask for the window only when the person pressed something there
  const fromPage = async (event: IpcMainInvokeEvent): Promise<void> => {
    if (!fromServerPage(event) || (await sinceInput()) > ASKED_MS) throw new Error("not allowed");
  };
  ipcMain.handle("puck:confirm-step", async (event, card: unknown, vault: unknown) => {
    await fromPage(event);
    return typeof card === "string" ? desk.step(card.slice(0, 200), acceptVault(vault)) : { error: "bad_request" };
  });
  ipcMain.handle("puck:confirm-change", async (event, wanted: unknown, vault: unknown) => {
    await fromPage(event);
    const wish = acceptWish(wanted);
    return wish ? desk.change(wish, acceptVault(vault)) : { error: "bad_request" };
  });
  ipcMain.on("puck:confirm-over", (event, card: unknown) => {
    if (fromServerPage(event) && typeof card === "string") desk.over(card);
  });
  const fromWindow = (event: IpcMainInvokeEvent): void => {
    fromOwnPage(event);
    if (event.sender !== own.get("confirm")?.webContents) throw new Error("not allowed");
  };
  ipcMain.handle("puck:confirm", (event) => {
    fromWindow(event);
    return desk.shown();
  });
  ipcMain.handle("puck:confirm-send", (event, pin: unknown, fresh: unknown, otherKeyIsRight: unknown) => {
    fromWindow(event);
    return desk.send(typeof pin === "string" ? pin : "", typeof fresh === "string" ? fresh : "", otherKeyIsRight === true);
  });
}

// ---- downloads -------------------------------------------------------------------------------

function showDownloads(): void {
  own.show("downloads", { page: "downloads.html", query: { lang: lang() }, width: 560, height: 520 });
}

function refuse(item: DownloadItem, name: string, why: string): void {
  log(`download refused: ${why}`);
  // a small file can be complete before the page has said whether anybody asked; it was put at a free
  // path of ours, so what lies there is this file
  const drop = () => {
    if (item.getState() === "completed" && item.getSavePath()) rmSync(item.getSavePath(), { force: true });
  };
  if (item.getState() === "progressing") {
    item.once("done", drop);
    item.cancel();
  } else drop();
  downloads.add(name, "", "refused");
  own.send("downloads", "puck:downloads-changed");
  tell("download", words().downloadRefused, name, showDownloads);
}

function receive(item: DownloadItem): void {
  const name = safeName(item.getFilename());
  if (!fromServer(item.getURLChain(), origin())) return refuse(item, name, "not from the server");
  // without a folder of that name set, Linux answers with the home folder itself
  const set = app.getPath("downloads");
  const folder = set === app.getPath("home") ? join(set, "Downloads") : set;
  mkdirSync(folder, { recursive: true });
  const path = freePath(folder, name, (at) => downloads.taken(at));
  // set at once, or Electron asks with a file dialog of GTK's
  item.setSavePath(path);
  item.pause();
  void sinceInput().then((ms) => {
    if (ms > ASKED_DOWNLOAD_MS) return refuse(item, name, "nobody asked for it");
    const entry = downloads.add(basename(path), path, "running");
    own.send("downloads", "puck:downloads-changed");
    const finished = (state: string) => {
      entry.state = state === "completed" ? "done" : "failed";
      log(`download ${state}`);
      own.send("downloads", "puck:downloads-changed");
      const w = words();
      const said = tell("download", state === "completed" ? w.downloaded : w.downloadFailed, entry.name, showDownloads);
      if (!said && window?.isFocused()) showDownloads();
    };
    if (item.getState() !== "progressing") return finished(item.getState());
    item.once("done", (_event, state) => finished(state));
    item.resume();
  });
}

// ---- a newer version beside the running one ---------------------------------------------------

function relaunch(found: Installed): void {
  app.relaunch({ execPath: found.exec, args: process.argv.slice(1).filter((arg) => arg !== "--hidden") });
  quit();
}

/** The same version once more: only a start makes a plain address at home count as protected. */
function startAgain(): void {
  if (token) process.env[TOKEN_ENV] = token;
  const args = process.argv.slice(1).filter((arg) => arg !== "--hidden");
  if (!window?.isVisible()) args.push("--hidden");
  log("starts again for the address");
  app.relaunch({ execPath: process.env.APPIMAGE || process.execPath, args });
  quit();
}

function askRestart(): void {
  if (!newer) return;
  const found = newer;
  const w = words();
  const text = fill(w.versionText, { next: releaseLabel(found), now: releaseLabel(release()) });
  void question("version", w.versionTitle, text, [w.restart, w.later]).then((picked) => {
    if (picked === 0) relaunch(found);
  });
}

const otherOne = (): Installed | undefined => (app.isPackaged && !process.env.APPIMAGE ? otherInstalled(release(), process.execPath) : undefined);

function lookForNewer(): void {
  const found = otherOne();
  if ((found && releaseId(found)) === (newer && releaseId(newer))) return;
  newer = found;
  log(found ? `installed: ${releaseId(found)}` : "installed: the running version again");
  buildMenus();
  if (!found || !settings.on("newVersions")) return;
  const w = words();
  tell("version", w.versionTitle, fill(w.versionText, { next: releaseLabel(found), now: releaseLabel(release()) }), askRestart);
}

// ---- settings --------------------------------------------------------------------------------

function settingsView(): Record<string, unknown> {
  const switches = Object.fromEntries((Object.keys(SWITCHES) as Array<keyof Switches>).map((name) => [name, settings.on(name)]));
  return { ...switches, autostart: readAutostart(APP_ID), autostartPossible: app.isPackaged, keys: SHORTCUTS, shortcutKey: shortcutKey(), shortcutState, line, computer: { state: settings.on("useComputer") ? helper.state : "off", level: helper.level, wanted: helper.wanted, plain: keyFile().plain } };
}

function change(name: unknown, value: unknown): void {
  if (name === "autostart" && typeof value === "boolean" && app.isPackaged) {
    writeAutostart(value, { id: APP_ID, name: APP_NAME, exec: process.env.APPIMAGE || lastingPath(process.execPath), args: ["--hidden"] });
  } else if (name === "shortcutKey" && (SHORTCUTS as readonly unknown[]).includes(value)) {
    globalShortcut.unregisterAll();
    settings.set({ shortcutKey: value as string });
  } else if (typeof name === "string" && Object.hasOwn(SWITCHES, name) && typeof value === "boolean") {
    settings.set({ [name]: value });
    // the web app shows the same switch (web/src/desktop.ts)
    if (name === "notifications" && onServer()) window?.webContents.send("puck:notifications-changed", value);
  } else throw new Error("no such setting");
  applyTray();
  applyShortcut();
  if (name === "useComputer") void helper.tick();
}

function showSettings(): void {
  own.show("settings", { page: "settings.html", query: { lang: lang() }, width: 600, height: 720 });
}

function showFind(): void {
  if (!onServer()) return;
  const win = showMain();
  own.show("find", {
    page: "find.html",
    query: { lang: lang() },
    width: 460,
    height: 330,
    parent: win,
    closed: () => {
      if (win.isDestroyed()) return;
      // the place found stays selected, and reading goes on from there
      win.webContents.stopFindInPage("keepSelection");
      win.focus();
      win.webContents.focus();
    },
  });
}

/** The calls of the small windows, and what the preload in the server's page says. */
function installMoreCalls(): void {
  const handle = (channel: string, run: (event: IpcMainInvokeEvent, ...args: unknown[]) => unknown) =>
    ipcMain.handle(channel, (event, ...args: unknown[]) => {
      fromOwnPage(event);
      return run(event, ...args);
    });
  handle("puck:settings", settingsView);
  handle("puck:set", (_event, name, value) => {
    change(name, value);
    return settingsView();
  });
  handle("puck:downloads", () => downloads.view());
  handle("puck:download-open", async (_event, id) => {
    const item = downloads.find(id);
    // looked at again now: the file may have changed since the list was drawn
    if (!item || !opens(item.path)) return false;
    return (await shell.openPath(item.path)) === "";
  });
  handle("puck:download-show", (_event, id) => {
    const item = downloads.find(id);
    if (!item || !existsSync(item.path)) return false;
    shell.showItemInFolder(item.path);
    return true;
  });
  handle("puck:find", (_event, text, forward, next) => {
    if (typeof text !== "string" || !text || !onServer()) return;
    window?.webContents.findInPage(text.slice(0, 200), { forward: forward !== false, findNext: next !== true });
  });
  handle("puck:answer", (event, index) => answers.get(event.sender.id)?.(typeof index === "number" ? index : -1));
  handle("puck:close", (event) => {
    if (event.sender !== window?.webContents) BrowserWindow.fromWebContents(event.sender)?.close();
  });
  // the one switch of this app the server's page may read and turn: whether its news are shown
  ipcMain.handle("puck:notifications", (event, on: unknown) => {
    if (!fromServerPage(event)) throw new Error("not allowed");
    if (typeof on === "boolean") {
      change("notifications", on);
      own.send("settings", "puck:settings-changed");
    }
    return settings.on("notifications");
  });
  ipcMain.on("puck:since-input", (event, id: unknown, ms: unknown) => {
    if (fromServerPage(event) && typeof id === "number" && typeof ms === "number") asked.get(id)?.(ms);
  });
  ipcMain.on("puck:line", (event, state: unknown) => {
    if (!fromServerPage(event) || state === line || !["on", "lost", "missing", "signed-out"].includes(state as string)) return;
    line = state as string;
    log(`line for notifications: ${line}`);
    // signed in: the server can give a key now
    if (line === "on" && helper.state !== "on") void helper.tick();
    own.send("settings", "puck:settings-changed");
  });
  ipcMain.on("puck:notice", (event, frame: unknown) => {
    if (!fromServerPage(event) || typeof frame !== "object" || frame === null) return;
    const said = frame as { kind?: unknown; waiting?: unknown; tag?: unknown };
    if (said.kind === "notice") {
      const notice = acceptNotice(frame);
      if (notice) log(`notification: ${board.add(notice)}`);
    } else if (said.kind === "settled") {
      board.settle(said.tag);
    } else if (typeof said.waiting === "number" && said.waiting >= 0) setWaiting(Math.min(999, Math.floor(said.waiting)));
  });
}

/** The stored place, when it is still on a screen. */
function placed(bounds: Bounds | undefined): Partial<Bounds> {
  if (!bounds) return { width: 1200, height: 820 };
  const { x, y, width, height } = bounds;
  if (x === undefined || y === undefined) return { width, height };
  const seen = screen.getAllDisplays().some(({ workArea: a }) => x < a.x + a.width - 80 && x + width > a.x + 80 && y >= a.y - 20 && y < a.y + a.height - 80);
  return seen ? bounds : { width, height };
}

function createWindow(): BrowserWindow {
  const { bounds, color } = settings.get();
  const win = new BrowserWindow({
    ...placed(bounds),
    minWidth: 420,
    minHeight: 420,
    title: APP_NAME,
    icon,
    backgroundColor: color ?? (nativeTheme.shouldUseDarkColors ? "#181819" : "#ffffff"),
    show: false,
    webPreferences: {
      preload: join(__dirname, "preload.js"),
      additionalArguments: [`--puck-release=${releaseId(release())}`],
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webviewTag: false,
      spellcheck: false,
      // Chromium's own PDF viewer, for the files the web app shows in a frame; no other plugin is left
      plugins: true,
    },
  });
  const contents = win.webContents;
  // a compositor that never reports the first frame must not leave an invisible app
  let revealed = false;
  const reveal = () => {
    if (revealed || win.isDestroyed()) return;
    revealed = true;
    if (!hidden && !win.isVisible()) showMain();
  };
  win.once("ready-to-show", reveal);
  setTimeout(reveal, 1_500).unref();

  guardWindow(contents, {
    origin,
    onServer,
    openExternal: (url) => void openAsked(url),
    redirected: () => {
      if (!onServer()) showOffline("redirect");
    },
    log,
  });
  installWindowPermissions(contents, origin);

  win.on("page-title-updated", (event, title) => {
    event.preventDefault();
    win.setTitle(windowTitle(title));
  });
  contents.on("did-change-theme-color", (_event, color) => {
    if (!color || !onServer()) return;
    win.setBackgroundColor(color);
    keep({ color });
  });
  contents.on("did-navigate", (_event, url, status) => {
    if (sameOrigin(url, origin()) && status >= 500) showOffline("server");
  });
  contents.on("did-finish-load", () => {
    if (!onServer()) return;
    token = undefined;
    // a step back must lead neither to the app's own pages nor to the link with the token
    contents.navigationHistory.clear();
  });
  contents.on("did-fail-load", (_event, code, name, _url, isMainFrame) => {
    // -3: another page took over, or the link was a download
    if (!isMainFrame || code === -3) return;
    log(`load failed: ${code} ${name}`);
    showOffline(problemOf(code));
  });
  contents.on("render-process-gone", (_event, details) => {
    log(`page process gone: ${details.reason}`);
    if (details.reason === "clean-exit") return;
    const again = Date.now() - lastCrash < 30_000;
    lastCrash = Date.now();
    setTimeout(showServer, again ? 30_000 : 0);
  });
  // a page that asks to stay open would keep the window from closing without a word
  contents.on("will-prevent-unload", (event) => event.preventDefault());
  contents.on("context-menu", (_event, params) => {
    const items = editContextMenu(params);
    if (items.length) Menu.buildFromTemplate(items).popup({ window: win });
  });
  contents.on("found-in-page", (_event, result) => {
    if (result.finalUpdate) own.send("find", "puck:found", { at: result.activeMatchOrdinal, of: result.matches });
  });
  win.on("focus", () => {
    board.clear();
    if (settings.on("newVersions")) lookForNewer();
  });
  win.on("close", (event) => {
    const { x, y, width, height } = win.getNormalBounds();
    keep({ bounds: { x, y, width, height }, maximized: win.isMaximized() });
    if (quitting) return;
    event.preventDefault();
    // without a server there is nothing to run for in the background
    if (settings.on("background") && origin()) closeWindow(win);
    else quit();
  });
  win.on("closed", () => {
    window = null;
  });
  return win;
}

function about(): void {
  const w = words();
  const text = `${w.aboutText}\n\n${APP_NAME} ${releaseLabel(release())}\n${w.server}: ${origin() ?? w.noServer}\nElectron ${process.versions.electron}, Chromium ${process.versions.chrome}`;
  void question("about", w.about, text, [w.ok]);
}

function buildMenus(): void {
  const w = words();
  // the same for the menu bar and the icon in the panel, so that nothing is only there
  const state: MenuItemConstructorOptions[] = [
    ...(asking ? [{ label: w.answerQuestion, accelerator: "CmdOrCtrl+Shift+A", click: focusQuestion }] : []),
    ...(waiting > 0 ? [{ label: fill(w.waiting, { n: waiting }), click: () => openAt("/?tab=tasks") }] : []),
    ...(newer ? [{ label: fill(w.restartInto, { version: releaseLabel(newer) }), click: askRestart }] : []),
  ];
  const settingsItem: MenuItemConstructorOptions = { label: w.settings, accelerator: "CmdOrCtrl+,", click: showSettings };
  const downloadsItem: MenuItemConstructorOptions = { label: w.downloads, accelerator: "CmdOrCtrl+J", click: showDownloads };
  const quitItem: MenuItemConstructorOptions = { label: w.quit, accelerator: "CmdOrCtrl+Q", click: quit };
  tray?.setToolTip(waiting > 0 ? `${APP_NAME}, ${fill(w.waiting, { n: waiting })}` : APP_NAME);
  tray?.setContextMenu(Menu.buildFromTemplate([{ label: w.open, click: () => void showMain() }, ...state, settingsItem, downloadsItem, { type: "separator" }, quitItem]));
  Menu.setApplicationMenu(
    Menu.buildFromTemplate([
      {
        label: "&Puck",
        submenu: [
          ...state,
          { label: w.changeAddress, click: () => (showMain(), showAddress()) },
          { label: w.reload, accelerator: "CmdOrCtrl+R", click: reload },
          { type: "separator" },
          settingsItem,
          downloadsItem,
          { type: "separator" },
          { label: w.closeWindow, accelerator: "CmdOrCtrl+W", click: () => window?.close() },
          quitItem,
        ],
      },
      {
        label: `&${w.edit}`,
        submenu: [
          { role: "undo", label: w.undo },
          { role: "redo", label: w.redo },
          { type: "separator" },
          { role: "cut", label: w.cut },
          { role: "copy", label: w.copy },
          { role: "paste", label: w.paste },
          { role: "selectAll", label: w.selectAll },
          { type: "separator" },
          { label: w.find, accelerator: "CmdOrCtrl+F", click: showFind },
        ],
      },
      {
        label: `&${w.view}`,
        submenu: [
          { role: "zoomIn", label: w.zoomIn },
          { role: "zoomOut", label: w.zoomOut },
          { role: "resetZoom", label: w.resetZoom },
          { type: "separator" },
          { role: "togglefullscreen", label: w.fullScreen },
          { type: "separator" },
          { role: "toggleDevTools", label: w.devtools },
        ],
      },
      {
        label: `&${w.help}`,
        submenu: [
          { label: w.docs, click: () => openExternal(DOCS_PAGE) },
          { label: w.issue, click: () => openExternal(ISSUES_PAGE) },
          { label: w.logFolder, click: () => shell.showItemInFolder(logPath) },
          { type: "separator" },
          { label: w.about, click: about },
        ],
      },
    ]),
  );
}

if (!app.requestSingleInstanceLock({ version: releaseId(release()) })) {
  app.quit();
} else {
  app.on("second-instance", (_event, argv, _cwd, data) => {
    const found = otherOne();
    // the menu started the new one while the old one runs: the old one hands over
    if (found && (data as { version?: unknown } | null)?.version === releaseId(found)) return relaunch(found);
    if (!argv.includes("--hidden")) showMain();
  });
  app.on("before-quit", () => {
    // also on logout or a signal: then nothing holds the window back
    quitting = true;
    globalShortcut.unregisterAll();
    helper.close();
    own.closeAll();
  });
  app.on("window-all-closed", () => app.quit());
  void app.whenReady().then(() => {
    settings = new SettingsFile(home);
    hidden = process.argv.includes("--hidden") && settings.on("background") && origin() !== null;
    log(`start: ${releaseId(release())}, Electron ${process.versions.electron}${hidden ? ", hidden" : ""}`);
    installCalls();
    installMoreCalls();
    installHelperCalls();
    installConfirmCalls();
    buildMenus();
    window = createWindow();
    const { session } = window.webContents;
    guardRequests(session, origin, log);
    session.on("will-download", (_event, item) => receive(item));
    applyTray();
    applyShortcut();
    setInterval(applyShortcut, OLD_APP_CHECK_MS).unref();
    lookForNewer();
    setInterval(lookForNewer, INSTALLED_CHECK_MS).unref();
    // with a key at hand it needs no page; without one it waits for the page
    void helper.tick();
    // after sleep the wait for the next try may be long; ask at once
    powerMonitor.on("resume", () => {
      if (window && !window.isDestroyed() && ownPage(window.webContents.getURL(), pagesHref) && window.webContents.getURL().includes("offline.html")) void tryServer(step);
    });
    showServer();
  });
}
