import { askedAbove } from "./cloud-retry";
import type { TimelineEvent } from "./types";

/**
 * A model at home did not answer, and one on the internet was not asked (`home_only`), or work in
 * the background waits for that reason (`waits_home`). Under the newest such notice stand the ways
 * on: this time, for the message that got no answer, and always.
 */
export interface AllowInternet {
  once?: () => Promise<void>;
  always: () => Promise<void>;
}

const CODES = ["home_only", "waits_home"];
const asks = (ev: TimelineEvent | undefined): boolean => ev?.type === "notice" && CODES.includes(ev.code ?? "");

export function allowTarget(events: readonly TimelineEvent[], index: number, deviceChat: boolean): { again?: { text: string; files: string[] } } | undefined {
  const ev = events[index];
  if (deviceChat || !asks(ev)) return undefined;
  const later = events.slice(index + 1);
  if (later.some(asks)) return undefined;
  if (ev.source === "background") return {};
  // the person went on: that message is not sent once more
  if (later.some((e) => e.type === "user")) return undefined;
  const again = askedAbove(events, index);
  return again ? { again } : {};
}
