import { stripNamingFence } from "./fences";
import type { TimelineEvent } from "./types";
import { dateShort } from "./util";
import { intlLocale, t } from "./i18n";

/**
 * The headings of a conversation, for a screen reader's heading keys (H, or 1 to 6): the chat
 * is the page's h1, a new day an h2, every message an h3, and what an answer brings along in
 * headings of its own sits below that. Nothing here changes what is drawn.
 */
export const CHAT_LEVEL = { day: 2, message: 3 } as const;

export type HeadingKind = "you" | "agent" | "approval" | "question" | "turn" | "look" | "error";

/** Silence after which the agent's next words are a message of their own, not the same answer. */
const ANSWER_GAP_MS = 10 * 60 * 1000;

const at = (ts: string | undefined): number => (ts ? new Date(ts).getTime() : Number.NaN);

/** Whether the event is a card the person has to act on now. */
function waitingCard(e: TimelineEvent): HeadingKind | null {
  if (e.type === "approval" && e.status === "pending") return "approval";
  if (e.type === "question" && e.status === "pending") return "question";
  if (e.type === "assistant" && e.ask?.open) return "question";
  if (e.type === "hold" && e.status === "on" && e.by === "agent") return "turn";
  if (e.type === "avatar" && (e.stage === "estimate" || e.stage === "choose")) return "look";
  if (e.type === "notice" && (e.level === "error" || e.code === "allowance")) return "error";
  return null;
}

/**
 * Which events open with a heading. One per message, one per answer: the agent's blocks with
 * steps between them share the first block's. Steps, status lines and settled cards get none;
 * after a card that has a heading, the agent's next words get one again, or they would be read
 * as part of the card. Give it every event of the chat, the hidden steps too: they show that
 * a long answer is still the same one.
 */
export function chatHeadings(events: readonly TimelineEvent[]): Map<string, HeadingKind> {
  const out = new Map<string, HeadingKind>();
  // the answer under way: whose run it is, or null when the next words start a new one
  let answer: string | null = null;
  let last = Number.NaN;
  for (const e of events) {
    const card = waitingCard(e);
    const gap = at(e.ts) - last;
    const latest = Math.max(at(e.ts) || 0, at(e.updated_ts) || 0);
    if (latest) last = latest;
    if (card) {
      out.set(e.id, card);
      answer = null;
    } else if (e.type === "user") {
      out.set(e.id, "you");
      answer = null;
    } else if (e.type === "notice") {
      // a routine, a reminder or a goal opens its run with a notice; the others are status lines
      if (e.source) answer = null;
    } else if (e.type === "assistant" || e.type === "question") {
      if (e.type === "assistant" && e.quiet) {
        answer = null;
        continue;
      }
      if (e.type === "assistant" && !e.reasoning && !stripNamingFence(e.text).trim()) continue;
      const run = `${e.source ?? ""}|${e.about ?? ""}`;
      if (answer !== run || gap >= ANSWER_GAP_MS) out.set(e.id, "agent");
      answer = run;
    }
  }
  return out;
}

/** The time as a heading says it: the hour today, with the day before it when it was another. */
export function headingTime(ts: string | undefined, now = new Date()): string {
  if (!ts) return "";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return "";
  const time = d.toLocaleTimeString(intlLocale(), { hour: "numeric", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return time;
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  return `${d.toDateString() === yesterday.toDateString() ? t("Yesterday") : dateShort(ts)} ${time}`;
}

/** "You, from iPhone, 2:05 PM", "Puck, 2:06 PM", "Approval needed, 2:07 PM". */
export function headingLabel(event: TimelineEvent, kind: HeadingKind, name: string): string {
  const who = (() => {
    switch (kind) {
      case "you": {
        const device = event.type === "user" ? (event.via && event.via !== "call" ? event.via : event.via ? "" : event.via_device_name || event.via_device) : "";
        return device ? t("You, from {device}", { device }) : t("You");
      }
      case "approval":
        return t("Approval needed");
      case "question":
        return t("{name} asks", { name });
      case "turn":
        return t("Your turn");
      case "look":
        return t("A new look for {name}", { name });
      case "error":
        return t("Error");
      default:
        return name;
    }
  })();
  const time = headingTime(event.ts);
  return time ? `${who}, ${time}` : who;
}

/** Whether two moments lie on different days here: the divider between them is a day's heading. */
export function newDay(before: string | undefined, ts: string | undefined): boolean {
  if (!ts) return false;
  return !before || new Date(before).toDateString() !== new Date(ts).toDateString();
}

/**
 * The level the headings inside an answer move down by, so its highest one lands right below
 * the message's own: 3 for an answer that starts at "#", 2 for one that starts at "##".
 */
export function headingShift(text: string): number {
  let top = 0;
  let fence: string | null = null;
  const lines = text.split("\n");
  lines.forEach((line, i) => {
    const mark = /^\s*(```|~~~)/.exec(line)?.[1];
    if (mark) fence = fence === null ? mark : fence === mark ? null : fence;
    if (mark || fence) return;
    const hashes = /^ {0,3}(#{1,6})\s/.exec(line)?.[1].length;
    // the underlined kind: a line of words with === or --- right under it
    const under = i > 0 && lines[i - 1].trim() && !/^\s*([-*>|]|\d+\.)/.test(lines[i - 1]) ? (/^ {0,3}=+\s*$/.test(line) ? 1 : /^ {0,3}-+\s*$/.test(line) ? 2 : 0) : 0;
    const level = hashes ?? under;
    if (level && (!top || level < top)) top = level;
  });
  return top ? CHAT_LEVEL.message + 1 - top : 0;
}
