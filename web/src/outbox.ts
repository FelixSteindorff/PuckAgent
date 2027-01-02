/**
 * What this browser still owes the server: every message from the moment it is sent until the
 * server says it has it. A message has one id for its whole life, so one whose answer got lost is
 * asked about first and never put to work twice (docs/app.md, "A message is sent once"; the
 * iPhone does the same in NanoMuseServerOutbox.swift). The list is in the browser's storage, so
 * it outlives a reload; a message leaves it as soon as it has arrived, and signing out empties it.
 */
import { AuthError, RequestError, type MessageState } from "./api";
import { UNSENT_KEY } from "./drafts";
import type { ReplyTo, TimelineEvent } from "./types";
import { readStorage, writeStorage } from "./util";

export interface Unsent {
  mid: string;
  thread: string;
  text: string;
  /** workspace paths: the files themselves are on the server already */
  files: string[];
  language: string;
  via: string;
  /** the one file is what the person said, so long; there are no other words */
  voice?: boolean;
  seconds?: number;
  /** what it answers (replying.ts) */
  reply_to?: ReplyTo;
  /** it is the tapped answer `n` to the question `id` */
  choice?: { id: string; n: number };
  at: number;
  /** it may have reached the server, so it is asked about before it goes out again */
  tried?: boolean;
  /** the server is out of reach; the message goes out by itself */
  waiting?: boolean;
  /** *Try again* was pressed, so its arrival is worth a word */
  retried?: boolean;
  /** it does not go out by itself: the server's sentence why */
  failed?: string;
}

/** After this long nobody expects the words to go out by themselves any more. */
export const STALE_MS = 24 * 3600_000;
export const CHAT_GONE = "The chat it was written in is no longer there.";
export const TOO_OLD = "It was written more than a day ago.";
const RETRY_MS = [2000, 4000, 8000, 15_000, 30_000];
/** A server that is there but stumbles over a message gets this many tries. */
const STUMBLES = 3;

/** An id of our own making: `crypto.randomUUID` needs https, and a server at home often has none. */
export function newMid(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
}

// the list for a browser whose storage is off or full: it lasts as long as the page then
let kept: Unsent[] | null = null;

export function readUnsent(): Unsent[] {
  if (kept) return kept;
  try {
    const list = JSON.parse(readStorage(UNSENT_KEY) ?? "[]") as Unsent[];
    return Array.isArray(list) ? list.filter((m) => m && typeof m.mid === "string" && typeof m.text === "string" && Array.isArray(m.files)) : [];
  } catch {
    return [];
  }
}

function writeUnsent(list: Unsent[]): void {
  const raw = JSON.stringify(list);
  writeStorage(UNSENT_KEY, list.length ? raw : null);
  kept = (readStorage(UNSENT_KEY) ?? "[]") === raw ? null : list;
}

export interface OutboxHooks {
  post: (m: Unsent) => Promise<MessageState>;
  ask: (mid: string) => Promise<MessageState>;
  /** the list changed, here or in another tab */
  onChange: (list: Unsent[]) => void;
  /** it arrived; `event` is its bubble, null when the chat was cleared since */
  onSent: (m: Unsent, event: TimelineEvent | null) => void;
  /** it could not go out just now, said once per message */
  onWaiting: (m: Unsent) => void;
  onFailed: (m: Unsent) => void;
  /** a tapped answer whose question was settled meanwhile; it is off the list */
  onLate: (m: Unsent) => void;
  onAuthError: () => void;
}

export class Outbox {
  private running = false;
  private again = false;
  private closed = false;
  /** signed out of the server: nothing goes until somebody asks again */
  private halted = false;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private misses = 0;
  private stumbles = new Map<string, number>();
  private told = new Set<string>();

  constructor(private hooks: OutboxHooks) {}

  private change(edit: (list: Unsent[]) => Unsent[]): void {
    writeUnsent(edit(readUnsent()));
    this.hooks.onChange(readUnsent());
  }
  private patch(mid: string, fields: Partial<Unsent>): void {
    this.change((list) => list.map((m) => (m.mid === mid ? { ...m, ...fields } : m)));
  }

  /** On the list first, then on its way. */
  add(m: Omit<Unsent, "mid" | "at">): Unsent {
    const message = { ...m, mid: newMid(), at: Date.now() };
    this.change((list) => [...list, message]);
    if (this.misses > 0) this.wait();
    void this.run();
    return message;
  }

  /** *Try again*, in the chat it was written in or, when that one is gone, in another. */
  retry(mid: string, thread: string): void {
    this.stumbles.delete(mid);
    this.told.delete(mid);
    this.change((list) =>
      list.map((m) => {
        if (m.mid !== mid) return m;
        const fresh = { ...m, at: Date.now(), failed: undefined, retried: true };
        // another chat makes another message of it, and that needs an id of its own
        return m.thread === thread ? fresh : { ...fresh, thread, mid: newMid(), tried: false, choice: undefined };
      }),
    );
    void this.run();
  }

  remove(mid: string): void {
    this.change((list) => list.filter((m) => m.mid !== mid));
  }

  /** The storage was emptied, or another tab changed it. */
  reread(): void {
    kept = null;
    this.hooks.onChange(readUnsent());
  }

  /** A chat that was deleted takes along what was still to be said in it. */
  forget(thread: string): void {
    if (readUnsent().some((m) => m.thread === thread)) this.change((list) => list.filter((m) => m.thread !== thread));
  }

  /** Every message in its order, one at a time. Whoever calls during a pass gets another after it. */
  async run(): Promise<void> {
    if (this.closed) return;
    if (this.running) {
      this.again = true;
      return;
    }
    this.running = true;
    this.halted = false;
    clearTimeout(this.timer);
    let reached: boolean;
    try {
      do {
        this.again = false;
        reached = await this.pass();
      } while (this.again && reached && !this.closed && !this.halted);
    } finally {
      this.running = false;
    }
    if (this.closed || reached) {
      this.misses = 0;
      return;
    }
    this.timer = setTimeout(() => void this.run(), RETRY_MS[Math.min(this.misses++, RETRY_MS.length - 1)]);
  }

  /** The list is walked by id: it changes while a message is on its way. */
  private async pass(): Promise<boolean> {
    const done = new Set<string>();
    for (;;) {
      const m = readUnsent().find((x) => !x.failed && !done.has(x.mid));
      if (!m || this.closed || this.halted) return true;
      done.add(m.mid);
      if (!(await this.deliver(m))) return false;
    }
  }

  /** False when the server is out of reach, so the rest waits too. */
  private async deliver(m: Unsent): Promise<boolean> {
    try {
      if (m.tried) {
        const known = await this.hooks.ask(m.mid);
        if (known.state === "accepted") return this.arrived(m, known.event);
        if (known.state !== "unknown") throw new RequestError("Your Puck could not do that.", 400);
      }
      // from here on it may be there, whatever becomes of the answer; a message that was
      // deleted, or that lay too long, does not start now
      const now = readUnsent().find((x) => x.mid === m.mid);
      if (!now || this.closed) return true;
      if (Date.now() - now.at > STALE_MS) return this.fail(m, TOO_OLD);
      this.patch(m.mid, { tried: true });
      const sent = await this.hooks.post(m);
      return this.arrived(m, sent.event);
    } catch (e) {
      if (this.closed) return true;
      if (e instanceof AuthError) {
        this.hooks.onAuthError();
        this.halted = true;
        return true;
      }
      const status = e instanceof RequestError ? e.status : 0;
      const tries = (this.stumbles.get(m.mid) ?? 0) + 1;
      if (status === 409 && m.choice) {
        this.stumbles.delete(m.mid);
        this.remove(m.mid);
        this.hooks.onLate(m);
        return true;
      }
      // 0: no answer; 502 to 504: whatever stands in front of the server says it is not there
      const away = [0, 408, 425, 429, 502, 503, 504].includes(status);
      if (!away && (status < 500 || tries >= STUMBLES)) return this.fail(m, status === 404 ? CHAT_GONE : (e as Error).message);
      if (!away) this.stumbles.set(m.mid, tries);
      this.wait();
      return false;
    }
  }

  /** Out of reach for one is out of reach for all; each is told of once. */
  private wait(): void {
    this.change((list) => list.map((m) => (m.failed ? m : { ...m, waiting: true })));
    for (const m of readUnsent()) {
      if (m.failed || this.told.has(m.mid)) continue;
      this.told.add(m.mid);
      this.hooks.onWaiting(m);
    }
  }

  private arrived(m: Unsent, event: TimelineEvent | null): boolean {
    this.stumbles.delete(m.mid);
    const now = readUnsent().find((x) => x.mid === m.mid);
    // the bubble first, then the note goes: in between both are there, never neither
    this.hooks.onSent(now ?? m, event);
    this.remove(m.mid);
    return true;
  }

  private fail(m: Unsent, why: string): boolean {
    this.stumbles.delete(m.mid);
    this.patch(m.mid, { failed: why, waiting: false });
    if (readUnsent().some((x) => x.mid === m.mid)) this.hooks.onFailed({ ...m, failed: why });
    return true;
  }

  close(): void {
    this.closed = true;
    clearTimeout(this.timer);
  }
}
