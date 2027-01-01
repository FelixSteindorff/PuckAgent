/**
 * What is written and not sent, by chat. It is in the browser's storage so a reload, or an app the
 * phone put away, does not lose it; it goes when the message is sent, when the chat is deleted,
 * when somebody signs out, and by itself after a month.
 */
import { forgetReplies } from "./replying";
import type { AttachmentInfo } from "./types";
import { readStorage, writeStorage } from "./util";

/** The messages on their way, see outbox.ts; here because signing out empties both. */
export const UNSENT_KEY = "puck_unsent";
const TEXT_KEY = "puck_draft_text";
const FILES_KEY = "puck_draft_files";
const OWNER_KEY = "puck_draft_owner";
/** Goes up when everything is dropped: a map from before must not write it down again. */
let generation = 0;
const KEEP_MS = 30 * 24 * 3600_000;

/** A map that is written down with every change. */
class StoredMap<V> extends Map<string, V> {
  private times = new Map<string, number>();
  private ready = false;
  private born = generation;

  constructor(private storageKey: string) {
    super();
    try {
      const saved = JSON.parse(readStorage(storageKey) ?? "{}") as Record<string, { at: number; value: V }>;
      for (const [k, entry] of Object.entries(saved)) {
        if (!entry?.value || Date.now() - entry.at > KEEP_MS) continue;
        super.set(k, entry.value);
        this.times.set(k, entry.at);
      }
    } catch {
      /* not ours, or damaged: begin again */
    }
    this.ready = true;
  }

  private write(key: string): void {
    if (!this.ready || this.born !== generation) return;
    // another tab may have written in another chat since: only this chat is ours to change
    let all: Record<string, unknown> = {};
    try {
      all = JSON.parse(readStorage(this.storageKey) ?? "{}") as Record<string, unknown>;
    } catch {
      /* begin again */
    }
    if (this.has(key)) all[key] = { at: this.times.get(key), value: this.get(key) };
    else delete all[key];
    writeStorage(this.storageKey, Object.keys(all).length ? JSON.stringify(all) : null);
  }

  override set(key: string, value: V): this {
    if (this.get(key) === value) return this;
    super.set(key, value);
    if (this.ready) {
      this.times.set(key, Date.now());
      this.write(key);
    }
    return this;
  }

  override delete(key: string): boolean {
    const had = super.delete(key);
    if (had) this.write(key);
    return had;
  }
}

export interface Drafts {
  texts: Map<string, string>;
  /** files that are on the server already and wait in the message field */
  files: Map<string, AttachmentInfo[]>;
}

export function openDrafts(): Drafts {
  return { texts: new StoredMap<string>(TEXT_KEY), files: new StoredMap<AttachmentInfo[]>(FILES_KEY) };
}

const listeners = new Set<() => void>();

/** Called when everything written here was dropped, for what the page still holds of it. */
export function onForgotten(fn: () => void): () => void {
  listeners.add(fn);
  return () => void listeners.delete(fn);
}

/** Signed out: nothing of what was written stays in this browser. */
export function forgetWritten(): void {
  generation++;
  for (const key of [TEXT_KEY, FILES_KEY, OWNER_KEY, UNSENT_KEY]) writeStorage(key, null);
  forgetReplies();
  listeners.forEach((fn) => fn());
}

/**
 * Whose words these are: called with the account the server is signed in to. Signing in keeps what
 * was written before it, and a sign-in that ran out keeps it for the same account; another account
 * must not see it.
 */
export function ownedBy(account: { signed_in?: boolean; account_id?: string; hint?: string } | null | undefined): void {
  if (!account?.signed_in) return;
  const now = account.account_id ? `id:${account.account_id}` : `hint:${account.hint ?? ""}`;
  const before = readStorage(OWNER_KEY);
  if (before === now) return;
  // the id became known later than the name: the same account, as far as anybody can tell
  if (before && before.split(":")[0] === now.split(":")[0]) forgetWritten();
  writeStorage(OWNER_KEY, now);
}
