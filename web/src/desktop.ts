/**
 * The desktop app (harness/desktop/src/thin/) shows this web app in an Electron window and exposes
 * a little of itself as `window.nanomuseDesktop` (preload.ts there). What a window does not offer is
 * not in the bridge, and the page then says nothing about it. Knowing it is in that shell, the app lays itself out like a desktop program at any window width — the sidebar
 * always, the content across the window — and on a Mac leaves the traffic lights room.
 */
export interface DesktopBridge {
  /** Node's process.platform: "darwin", "win32", "linux" */
  platform: string;
  version: string;
  /** its build number, when it has one */
  build?: number;
  /** whether the app starts with the computer (Electron's login item) */
  loginItem?: () => Promise<boolean>;
  setLoginItem?: (on: boolean) => void;
  /** the app's own switch for notifications: read it, or turn it; answers with what it is then */
  notifications?: (on?: boolean) => Promise<boolean>;
  /** that switch was turned in the settings of the app */
  onNotifications?: (cb: (on: boolean) => void) => void | (() => void);
  /** the quick-chat shortcut was pressed: the window is up, the composer should take focus */
  /** asks for the PIN for a waiting purchase or deletion, in a window of the app's own */
  confirmStep?: (card: string, vault?: unknown) => Promise<{ how?: string; error?: string }>;
  /** the same for a change of what is set up: `{what: "pin"}` or `{what: "remove", kind, id}` */
  confirmChange?: (wish: unknown, vault?: unknown) => Promise<{ how?: string; error?: string }>;
  /** the question was answered elsewhere: the window closes */
  confirmOver?: (card: string) => void;
  onQuickChat?: (cb: () => void) => void | (() => void);
}

declare global {
  interface Window {
    nanomuseDesktop?: DesktopBridge;
  }
}

export function desktopBridge(): DesktopBridge | null {
  return window.nanomuseDesktop ?? null;
}

export function isDesktopApp(): boolean {
  return !!window.nanomuseDesktop;
}

/** The desktop title bar is hidden on macOS ("hiddenInset"): the window's controls sit over our page. */
export function hasInsetTitleBar(): boolean {
  return window.nanomuseDesktop?.platform === "darwin";
}

/** Marks <html> so the stylesheet's `wide:` variant and the title-bar spacing apply (index.css). */
export function markDesktopShell(): void {
  const bridge = desktopBridge();
  if (!bridge) return;
  document.documentElement.classList.add("desktop");
  document.documentElement.dataset.platform = bridge.platform;
}
