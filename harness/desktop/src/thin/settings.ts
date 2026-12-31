/** What the thin app keeps on this computer: where the server is and how the window looked. No token. */
import { join } from "node:path";
import { readPrivateJson, writePrivateJson } from "../private-json";
import { storedOrigin } from "./address";

export interface Bounds {
  x?: number;
  y?: number;
  width: number;
  height: number;
}

/** The keys on offer. A list instead of a free field: it can be chosen without pressing anything. */
export const SHORTCUTS = ["Control+Alt+Space", "Control+Alt+P", "Control+Shift+Space", "Super+P", "F9"] as const;

/** The switches of the settings page. */
export interface Switches {
  /** Closing the window leaves Puck running. */
  background: boolean;
  tray: boolean;
  shortcut: boolean;
  notifications: boolean;
  newVersions: boolean;
  /** Puck may use this computer: the helper runs (helper.ts). */
  useComputer: boolean;
}

export const SWITCHES: Switches = { background: true, tray: true, shortcut: false, notifications: true, newVersions: true, useComputer: false };

export interface Settings extends Partial<Switches> {
  shortcutKey?: string;
  /** The person was told once that closing the window does not end Puck. */
  closeExplained?: boolean;
  origin?: string;
  bounds?: Bounds;
  maximized?: boolean;
  /** The page's last base colour, so that a dark page does not open with a white flash. */
  color?: string;
  /** The key the server's confirmation had when it was last used here: another one is told. */
  confirmKey?: { origin: string; key: string };
  /** This computer's name in the hub, one for good. */
  computerId?: string;
}

const number = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** Takes what is valid and drops the rest. */
export function acceptSettings(value: unknown): Settings | undefined {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return undefined;
  const raw = value as Record<string, unknown>;
  const out: Settings = {};
  const origin = storedOrigin(raw.origin);
  if (origin) out.origin = origin;
  const b = raw.bounds as Record<string, unknown> | undefined;
  if (b && number(b.width) && number(b.height) && b.width >= 300 && b.height >= 300) {
    out.bounds = { width: Math.round(b.width), height: Math.round(b.height), ...(number(b.x) && number(b.y) ? { x: Math.round(b.x), y: Math.round(b.y) } : {}) };
  }
  if (raw.maximized === true) out.maximized = true;
  if (typeof raw.color === "string" && /^#[0-9a-f]{6}$/i.test(raw.color)) out.color = raw.color;
  for (const name of Object.keys(SWITCHES) as Array<keyof Switches>) if (typeof raw[name] === "boolean") out[name] = raw[name];
  if ((SHORTCUTS as readonly unknown[]).includes(raw.shortcutKey)) out.shortcutKey = raw.shortcutKey as string;
  if (typeof raw.computerId === "string" && /^[0-9a-f-]{36}$/.test(raw.computerId)) out.computerId = raw.computerId;
  const known = raw.confirmKey as Record<string, unknown> | undefined;
  if (known && storedOrigin(known.origin) && typeof known.key === "string" && /^[\w-]{40,200}$/.test(known.key)) out.confirmKey = { origin: known.origin as string, key: known.key };
  if (raw.closeExplained === true) out.closeExplained = true;
  return out;
}

export class SettingsFile {
  private readonly path: string;
  private value: Settings;

  constructor(home: string) {
    this.path = join(home, "settings.json");
    this.value = readPrivateJson(this.path, acceptSettings) ?? {};
  }

  get(): Settings {
    return this.value;
  }

  /** One switch, with its value from the start when nobody has touched it. */
  on(name: keyof Switches): boolean {
    return this.value[name] ?? SWITCHES[name];
  }

  set(change: Partial<Settings>): void {
    const next = acceptSettings({ ...this.value, ...change }) ?? {};
    if (JSON.stringify(next) === JSON.stringify(this.value)) return;
    this.value = next;
    writePrivateJson(this.path, next);
  }
}
