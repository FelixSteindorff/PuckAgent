/**
 * The key the helper on this computer signs in to the hub with. It is the server's page that fetches
 * it (preload.ts), it ends by itself, and it lies in the system's keyring where there is one, else in
 * a file only this person can read.
 */
import { rmSync } from "node:fs";
import { join } from "node:path";
import { readPrivateJson, writePrivateJson } from "../private-json";

export interface HelperKey {
  key: string;
  /** Milliseconds; the relay counts in seconds. */
  ends: number;
  /** Where the relay is, for signing out. */
  base: string;
  hub: string;
  /** The one device that may call the helper: the server that gave the key. */
  server: string;
  /** The address of the server it came from. */
  origin: string;
}

const text = (value: unknown): value is string => typeof value === "string" && value.length > 0 && value.length <= 4_000;
const address = (value: unknown, schemes: string[]): value is string => {
  try {
    return text(value) && schemes.includes(new URL(value).protocol);
  } catch {
    return false;
  }
};

/** What `POST /api/computer/key` answers, checked. */
export function acceptIssued(value: unknown, origin: string): HelperKey | undefined {
  if (typeof value !== "object" || value === null) return undefined;
  const raw = value as Record<string, unknown>;
  if (!text(raw.api_key) || !text(raw.server) || !address(raw.base_url, ["https:", "http:"]) || !address(raw.hub, ["wss:", "ws:"])) return undefined;
  if (typeof raw.expires_at !== "number" || !Number.isFinite(raw.expires_at)) return undefined;
  return { key: raw.api_key, ends: raw.expires_at * 1_000, base: raw.base_url.replace(/\/+$/, ""), hub: raw.hub, server: raw.server, origin };
}

function acceptKept(value: unknown): HelperKey | undefined {
  if (typeof value !== "object" || value === null) return undefined;
  const raw = value as Record<string, unknown>;
  if (!text(raw.key) || !text(raw.server) || !text(raw.origin) || !address(raw.base, ["https:", "http:"]) || !address(raw.hub, ["wss:", "ws:"]) || typeof raw.ends !== "number") return undefined;
  return { key: raw.key, ends: raw.ends, base: raw.base, hub: raw.hub, server: raw.server, origin: raw.origin };
}

/** Electron's `safeStorage`, as far as it is used here. Only its calls that wait in the background:
 * a locked keyring asks the person for its password, and the app must not stand still until then. */
export interface Safe {
  possible(): Promise<boolean>;
  seal(text: string): Promise<string>;
  open(sealed: string): Promise<string>;
}

interface Kept {
  now?: HelperKey;
  /** Keys that are over but could not be signed out yet: the relay was not reachable. */
  over: HelperKey[];
}

function acceptAll(value: unknown): Kept {
  const { now, over } = (value ?? {}) as { now?: unknown; over?: unknown };
  const key = acceptKept(now);
  return { ...(key ? { now: key } : {}), over: Array.isArray(over) ? over.map(acceptKept).filter((k) => k !== undefined) : [] };
}

export class KeyFile {
  private readonly path: string;
  private kept: Kept | undefined;
  /** The key lies in a plain file, because the system has no keyring. */
  plain = false;

  constructor(
    home: string,
    private readonly safe: Safe,
  ) {
    this.path = join(home, "computer-key.json");
  }

  /** Reads the file, once. Without one the keyring is not touched. */
  async load(): Promise<void> {
    if (this.kept) return;
    const raw = readPrivateJson(this.path, (value) => (typeof value === "object" && value !== null ? (value as { sealed?: unknown; plain?: unknown }) : undefined));
    let inner = raw?.plain;
    this.plain = inner !== undefined;
    try {
      if (typeof raw?.sealed === "string") inner = JSON.parse(await this.safe.open(raw.sealed)) as unknown;
    } catch {
      /* a keyring that was emptied or stays locked: a new key is fetched */
    }
    this.kept ??= acceptAll(inner);
  }

  private async write(kept: Kept): Promise<void> {
    this.kept = kept;
    const empty = !kept.now && !kept.over.length;
    const safe = !empty && (await this.safe.possible());
    const value = safe ? { sealed: await this.safe.seal(JSON.stringify(kept)) } : { plain: kept };
    this.plain = !empty && !safe;
    // the copy of the last state too: an old key has no business there
    for (const path of [this.path, `${this.path}.bak`]) rmSync(path, { force: true });
    if (!empty) writePrivateJson(this.path, value);
  }

  get(): HelperKey | undefined {
    return this.kept?.now;
  }

  over(): HelperKey[] {
    return this.kept?.over ?? [];
  }

  /** The new key counts, the one before is over. Without a new one, nothing counts any more. */
  async set(next: HelperKey | undefined): Promise<void> {
    const now = this.get();
    await this.write({ ...(next ? { now: next } : {}), over: now && now.key !== next?.key ? [...this.over(), now].slice(-5) : this.over() });
  }

  async signedOut(key: string): Promise<void> {
    const now = this.get();
    await this.write({ ...(now ? { now } : {}), over: this.over().filter((one) => one.key !== key) });
  }
}
