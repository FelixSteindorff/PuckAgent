/**
 * Two bridges, never both. The server's page gets facts about the app, the call for the quick-chat
 * key and the switch for notifications, but no other verb; the app's own pages from disk get the calls they need. Runs in the top
 * frame only, and the main process checks the sender of every call again.
 */
import { contextBridge, ipcRenderer } from "electron";

if (process.isMainFrame) {
  if (location.protocol === "file:") ownPage();
  else if (location.protocol === "http:" || location.protocol === "https:") serverPage();
}

function ownPage(): void {
  const listen = (channel: string) => (listener: (value: unknown) => void): void => void ipcRenderer.on(channel, (_event, value: unknown) => listener(value));
  contextBridge.exposeInMainWorld("puckWindow", {
    connect: (input: string, anyway: boolean): Promise<unknown> => ipcRenderer.invoke("puck:connect", input, anyway),
    retry: (): Promise<unknown> => ipcRenderer.invoke("puck:retry"),
    changeAddress: (): Promise<void> => ipcRenderer.invoke("puck:change-address"),
    back: (): Promise<void> => ipcRenderer.invoke("puck:back"),
    onBack: listen("puck:reachable"),
    // settings, downloads, find, questions
    settings: (): Promise<unknown> => ipcRenderer.invoke("puck:settings"),
    set: (name: string, value: unknown): Promise<unknown> => ipcRenderer.invoke("puck:set", name, value),
    onSettings: listen("puck:settings-changed"),
    downloads: (): Promise<unknown> => ipcRenderer.invoke("puck:downloads"),
    onDownloads: listen("puck:downloads-changed"),
    openDownload: (id: number): Promise<boolean> => ipcRenderer.invoke("puck:download-open", id),
    showDownload: (id: number): Promise<boolean> => ipcRenderer.invoke("puck:download-show", id),
    find: (text: string, forward: boolean, next: boolean): Promise<void> => ipcRenderer.invoke("puck:find", text, forward, next),
    onFound: listen("puck:found"),
    answer: (index: number): Promise<void> => ipcRenderer.invoke("puck:answer", index),
    // a step on this computer that waits for a yes
    question: (): Promise<unknown> => ipcRenderer.invoke("puck:question"),
    allow: (id: string, allow: boolean): Promise<void> => ipcRenderer.invoke("puck:allow", id, allow),
    // the PIN for a purchase or a deletion
    confirm: (): Promise<unknown> => ipcRenderer.invoke("puck:confirm"),
    confirmSend: (pin: string, fresh: string, otherKeyIsRight: boolean): Promise<unknown> => ipcRenderer.invoke("puck:confirm-send", pin, fresh, otherKeyIsRight),
    acceptLevel: (): Promise<void> => ipcRenderer.invoke("puck:accept-level"),
    showCopies: (): Promise<boolean> => ipcRenderer.invoke("puck:show-copies"),
    close: (): Promise<void> => ipcRenderer.invoke("puck:close"),
  });
}

function serverPage(): void {
  const release = process.argv.find((a) => a.startsWith("--puck-release="))?.slice("--puck-release=".length) ?? "";
  const [version = "", build = ""] = release.split("+");
  const number = Number.parseInt(build, 10);
  // the name web/src/desktop.ts looks for
  contextBridge.exposeInMainWorld("nanomuseDesktop", {
    platform: process.platform,
    version,
    ...(Number.isInteger(number) ? { build: number } : {}),
    onQuickChat: (listener: () => void): (() => void) => {
      const handler = () => listener();
      ipcRenderer.on("puck:quick-chat", handler);
      return () => void ipcRenderer.off("puck:quick-chat", handler);
    },
    notifications: (on?: boolean): Promise<boolean> => ipcRenderer.invoke("puck:notifications", on),
    onNotifications: (listener: (on: boolean) => void): (() => void) => {
      const handler = (_event: unknown, on: boolean) => listener(on);
      ipcRenderer.on("puck:notifications-changed", handler);
      return () => void ipcRenderer.off("puck:notifications-changed", handler);
    },
    // a window of the app's own asks for the PIN; the page hears only how it ended
    confirmStep: (card: string, vault?: unknown): Promise<unknown> => ipcRenderer.invoke("puck:confirm-step", card, vault),
    confirmOver: (card: string): void => ipcRenderer.send("puck:confirm-over", card),
    confirmChange: (wish: unknown, vault?: unknown): Promise<unknown> => ipcRenderer.invoke("puck:confirm-change", wish, vault),
  });

  // When the person last did something here. A page can pretend a click, but not `isTrusted`; a
  // screen reader's click is a trusted one.
  let touched = Number.NEGATIVE_INFINITY;
  for (const type of ["pointerup", "click", "auxclick", "keydown"]) {
    addEventListener(type, (event) => { if (event.isTrusted) touched = performance.now(); }, { capture: true, passive: true });
  }
  ipcRenderer.on("puck:since-input", (_event, id: number) => ipcRenderer.send("puck:since-input", id, performance.now() - touched));

  ipcRenderer.on("puck:computer-key", (_event, id: number, name: string) => {
    void computerKey(name).then((answer) => ipcRenderer.send("puck:computer-key", id, answer));
  });

  ipcRenderer.on("puck:confirm-call", (_event, id: number, message: unknown) => {
    void confirmCall(message).then((answer) => ipcRenderer.send("puck:confirm-call", id, answer));
  });

  keepLine();
}

/** The token the page keeps in its own storage: so the app itself never has to hold one. */
function pageToken(): string {
  try {
    return localStorage.getItem("nanomuse_token") ?? "";
  } catch {
    return "";
  }
}

/** A key for the helper on this computer, from the server the page is of. Only the app asks for it. */
const computerKey = (name: string): Promise<{ status: number; body?: unknown }> => askServer("/api/computer/key", { name });

/** What is set up for buying and deleting, or a sealed message about it. The PIN in it is sealed. */
const confirmCall = (message: unknown): Promise<{ status: number; body?: unknown }> => askServer("/api/confirm", message);

async function askServer(path: string, body?: unknown): Promise<{ status: number; body?: unknown }> {
  try {
    const response = await fetch(path, {
      method: body ? "POST" : "GET",
      headers: { "content-type": "application/json", authorization: `Bearer ${pageToken()}` },
      ...(body ? { body: JSON.stringify(body) } : {}),
      cache: "no-store",
      redirect: "error",
    });
    return { status: response.status, ...(response.ok ? { body: await response.json() } : {}) };
  } catch {
    return { status: 0 };
  }
}

/**
 * The line for notifications (nanomuse/server/notices.py). It runs beside the page, not in it.
 */
function keepLine(): void {
  let failed = 0;
  const say = (state: string) => ipcRenderer.send("puck:line", state);
  const connect = () => {
    let ready = false;
    const socket = new WebSocket(`${location.origin.replace(/^http/, "ws")}/ws/notices`);
    socket.onopen = () => socket.send(JSON.stringify({ kind: "auth", token: pageToken() }));
    socket.onmessage = (event) => {
      let frame: unknown;
      try {
        frame = JSON.parse(String(event.data));
      } catch {
        return;
      }
      if (!ready) {
        ready = true;
        failed = 0;
        say("on");
      }
      ipcRenderer.send("puck:notice", frame);
    };
    socket.onclose = async (event) => {
      if (ready || event.code === 4401) {
        say(event.code === 4401 ? "signed-out" : "lost");
        setTimeout(connect, event.code === 4401 ? 10_000 : 2_000);
        return;
      }
      failed += 1;
      // the server answers but has no such line: it is older than this app
      const there = await fetch("/api/health", { cache: "no-store" }).then((r) => r.ok, () => false);
      const old = there && failed >= 3;
      say(old ? "missing" : "lost");
      setTimeout(connect, old ? 300_000 : Math.min(30_000, 1_000 * 2 ** Math.min(failed, 5)));
    };
  };
  connect();
}
