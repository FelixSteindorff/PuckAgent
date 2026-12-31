/**
 * What becomes a notification of the system. The server's page keeps the line (preload.ts), the main
 * process decides here. Text comes from the server and is shown as text only; the address in it can
 * lead to a place in the web app and nowhere else.
 */
export interface Notice {
  title: string;
  body: string;
  tag: string;
  url: string;
}

const text = (value: unknown, most: number): string => (typeof value === "string" ? value.replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, "").slice(0, most) : "");

/** A place in the web app: a chat or a tab. Anything else is its start page. */
export function placeOf(url: unknown): string {
  try {
    const at = new URL(typeof url === "string" ? url : "/", "http://puck.invalid");
    if (at.origin !== "http://puck.invalid" || at.pathname !== "/") return "/";
    for (const name of ["thread", "tab"]) {
      const value = at.searchParams.get(name);
      if (value && value.length <= 200) return `/?${new URLSearchParams({ [name]: value }).toString()}`;
    }
  } catch {
    /* not an address */
  }
  return "/";
}

export function acceptNotice(value: unknown): Notice | undefined {
  if (typeof value !== "object" || value === null) return undefined;
  const raw = value as Record<string, unknown>;
  const title = text(raw.title, 120);
  if (!title) return undefined;
  return { title, body: text(raw.body, 240), tag: text(raw.tag, 200), url: placeOf(raw.url) };
}

export interface Shown {
  close(): void;
}

export interface BoardHooks {
  enabled(): boolean;
  /** The window is in front: what the notification would say is on the screen already. */
  inFront(): boolean;
  show(notice: Notice, clicked: () => void): Shown;
  open(url: string): void;
  now(): number;
}

/** The same words under the same tag inside this time are one message that came two ways. */
const SAME_MS = 60_000;

export class NoticeBoard {
  private readonly shown = new Map<string, Shown>();
  private readonly said = new Map<string, number>();
  private count = 0;

  constructor(private readonly hooks: BoardHooks) {}

  /** What became of it. */
  add(notice: Notice): "shown" | "said already" | "off" | "in front" {
    const now = this.hooks.now();
    for (const [key, at] of this.said) if (now - at > SAME_MS) this.said.delete(key);
    const key = JSON.stringify([notice.tag, notice.body]);
    const known = this.said.has(key);
    this.said.set(key, now);
    if (known) return "said already";
    if (!this.hooks.enabled()) return "off";
    if (this.hooks.inFront()) return "in front";
    const tag = notice.tag || `#${(this.count += 1)}`;
    this.shown.get(tag)?.close();
    this.shown.set(
      tag,
      this.hooks.show(notice, () => {
        this.shown.delete(tag);
        this.hooks.open(notice.url);
      }),
    );
    return "shown";
  }

  /** The question behind it was answered or has run out. */
  settle(tag: unknown): void {
    if (typeof tag !== "string") return;
    this.shown.get(tag)?.close();
    this.shown.delete(tag);
  }

  /** The person looks at the window now. */
  clear(): void {
    for (const note of this.shown.values()) note.close();
    this.shown.clear();
  }
}
