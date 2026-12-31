/** The small windows of the app: settings, downloads, find, questions. Pages from disk, one of each. */
import { BrowserWindow, nativeTheme, type WebContents } from "electron";
import { join } from "node:path";
import { windowTitle } from "./title";

export interface OwnWindowOptions {
  page: string;
  query: Record<string, string | string[]>;
  width: number;
  height: number;
  parent?: BrowserWindow | null;
  /** Shown without taking the focus: the person may be writing something else. */
  quiet?: boolean;
  closed?(): void;
}

export class OwnWindows {
  private readonly open = new Map<string, BrowserWindow>();

  constructor(
    private readonly pages: string,
    private readonly icon: string,
  ) {}

  has(contents: WebContents): boolean {
    return [...this.open.values()].some((win) => !win.isDestroyed() && win.webContents === contents);
  }

  get(name: string): BrowserWindow | undefined {
    const win = this.open.get(name);
    return win && !win.isDestroyed() ? win : undefined;
  }

  send(name: string, channel: string, value?: unknown): void {
    this.get(name)?.webContents.send(channel, value);
  }

  show(name: string, options: OwnWindowOptions): BrowserWindow {
    const there = this.get(name);
    if (there) {
      if (!options.quiet) {
        there.show();
        there.focus();
      }
      return there;
    }
    const win = new BrowserWindow({
      width: options.width,
      height: options.height,
      minWidth: 320,
      minHeight: 200,
      title: windowTitle(""),
      icon: this.icon,
      backgroundColor: nativeTheme.shouldUseDarkColors ? "#181819" : "#ffffff",
      show: false,
      ...(options.parent && options.parent.isVisible() ? { parent: options.parent } : {}),
      webPreferences: { preload: join(__dirname, "preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: true, spellcheck: false },
    });
    this.open.set(name, win);
    // the menu belongs to the main window: its Reload or Find would act on the wrong one here
    win.removeMenu();
    win.on("page-title-updated", (event, title) => {
      event.preventDefault();
      win.setTitle(windowTitle(title));
    });
    win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    win.webContents.on("will-navigate", (event) => event.preventDefault());
    win.once("ready-to-show", () => {
      if (options.quiet) return win.showInactive();
      win.show();
      win.focus();
    });
    win.on("closed", () => {
      if (this.open.get(name) === win) this.open.delete(name);
      options.closed?.();
    });
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(options.query)) for (const one of Array.isArray(value) ? value : [value]) query.append(key, one);
    void win.loadFile(join(this.pages, options.page), { search: query.toString() });
    return win;
  }

  closeAll(): void {
    for (const win of this.open.values()) if (!win.isDestroyed()) win.destroy();
  }
}
