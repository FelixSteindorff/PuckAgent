/**
 * What the window of the thin app may show: the stored server and nothing else from the network.
 * The app's own pages are opened by the app alone; no page can lead to them.
 */
import type { Session, WebContents } from "electron";
import { EXTERNAL_URL, navigationVerdict, sameOrigin } from "../navigation";

/** Chromium's own viewer for PDF files sits in a frame with this address. */
const PDF_VIEWER = "chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai/";

/** What a page may load into a frame: the server's own files, and documents the page wrote itself. */
export function frameAllowed(url: string, origin: string | null): boolean {
  if (url === "about:blank" || url === "about:srcdoc" || url.startsWith(PDF_VIEWER)) return true;
  // a blob or data page belongs to the frame that made it, never to a foreign address
  if (url.startsWith("blob:")) return sameOrigin(url.slice("blob:".length), origin);
  return sameOrigin(url, origin);
}

/** Whether a request for a document leaves the server; pictures and sounds may come from elsewhere. */
export function documentBlocked(resourceType: string, url: string, origin: string | null): boolean {
  if (resourceType === "mainFrame") return !sameOrigin(url, origin);
  return resourceType === "subFrame" && !frameAllowed(url, origin);
}

export interface GuardHooks {
  origin(): string | null;
  /** Whether the window shows the server now, and not one of the app's own pages. */
  onServer(): boolean;
  openExternal(url: string): void;
  /** The server itself forwards the window to another address. */
  redirected(): void;
  log(line: string): void;
}

/** Host and scheme only: a path or a query may carry a key. */
export function forLog(url: string): string {
  try {
    const { protocol, host } = new URL(url);
    return host ? `${protocol}//${host}` : protocol;
  } catch {
    return "?";
  }
}

export function guardWindow(contents: WebContents, hooks: GuardHooks): void {
  // no file address stands for "own page" here: the app opens those itself, with loadFile
  const verdict = (url: string) => (hooks.onServer() ? navigationVerdict(url, hooks.origin(), "about:blank") : "deny");

  contents.setWindowOpenHandler(({ url }) => {
    if (hooks.onServer() && EXTERNAL_URL.test(url)) hooks.openExternal(url);
    return { action: "deny" };
  });
  contents.on("will-navigate", (event) => {
    const said = verdict(event.url);
    if (said === "allow") return;
    event.preventDefault();
    hooks.log(`navigation ${said}: ${forLog(event.url)}`);
    if (said === "external") hooks.openExternal(event.url);
  });
  contents.on("will-frame-navigate", (event) => {
    if (event.isMainFrame || frameAllowed(event.url, hooks.origin())) return;
    event.preventDefault();
    hooks.log(`frame denied: ${forLog(event.url)}`);
  });
  contents.on("will-redirect", (event) => {
    if (sameOrigin(event.url, hooks.origin())) return;
    // nobody pressed anything for this address, so it does not go to the browser either
    event.preventDefault();
    hooks.log(`redirect denied: ${forLog(event.url)}`);
    if (event.isMainFrame) hooks.redirected();
  });
  contents.on("will-attach-webview", (event) => event.preventDefault());
}

/** The same rule once more on the network itself, for a document no navigation event announced. */
export function guardRequests(session: Session, origin: () => string | null, log: (line: string) => void): void {
  session.webRequest.onBeforeRequest({ urls: ["http://*/*", "https://*/*"] }, (details, callback) => {
    const cancel = documentBlocked(details.resourceType, details.url, origin());
    if (cancel) log(`request denied: ${forLog(details.url)}`);
    callback({ cancel });
  });
}
