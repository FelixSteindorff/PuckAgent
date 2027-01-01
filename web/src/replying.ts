/**
 * What the next message of a chat answers: another message, or a post of the Feed. It is chosen
 * with a button, stands above the message field and goes with the message. Like a draft it is kept
 * per chat in the browser's storage and outlives a reload; the server needs only the id
 * (nanomuse/replies.py), the words here are for the person.
 */
import { useSyncExternalStore } from "react";
import { useT } from "./i18n";
import type { FeedPost, ReplyTo, TimelineEvent } from "./types";
import { readStorage, writeStorage } from "./util";

export const REPLY_KEY = "puck_reply";
const EXCERPT = 280;
/** The one line over the field or the message, which a screen reader reads as a whole. */
const LINE = 100;

const listeners = new Set<() => void>();
let all: Record<string, ReplyTo> | null = null;

function read(): Record<string, ReplyTo> {
  if (all) return all;
  try {
    const saved = JSON.parse(readStorage(REPLY_KEY) ?? "{}") as Record<string, ReplyTo>;
    all = Object.fromEntries(Object.entries(saved).filter(([, r]) => (r?.kind === "message" || r?.kind === "post") && typeof r.id === "string"));
  } catch {
    all = {};
  }
  return all;
}

export function setReply(thread: string, about: ReplyTo | null): void {
  const { [thread]: before, ...rest } = read();
  if (!before && !about) return;
  all = about ? { ...rest, [thread]: about } : rest;
  writeStorage(REPLY_KEY, Object.keys(all).length ? JSON.stringify(all) : null);
  listeners.forEach((fn) => fn());
}

/** For the message that goes out now: it takes the reference along. */
export function takeReply(thread: string): ReplyTo | undefined {
  const about = read()[thread];
  setReply(thread, null);
  return about;
}

/** Signed out: nothing of it stays in this browser. */
export function forgetReplies(): void {
  all = {};
  writeStorage(REPLY_KEY, null);
  listeners.forEach((fn) => fn());
}

const subscribe = (fn: () => void) => {
  listeners.add(fn);
  return () => void listeners.delete(fn);
};

export const useReply = (thread: string | undefined): ReplyTo | undefined => {
  const now = () => (thread ? read()[thread] : undefined);
  return useSyncExternalStore(subscribe, now, now);
};

const shorten = (text: string, most: number) => {
  const line = text.replace(/\s+/g, " ").trim();
  return line.length > most ? `${line.slice(0, most - 1).trimEnd()}…` : line;
};

export function toMessage(event: TimelineEvent): ReplyTo | undefined {
  if ((event.type !== "assistant" && event.type !== "user") || !event.text.trim()) return undefined;
  return { kind: "message", id: event.mid ?? event.id, by: event.type === "user" ? "user" : "puck", text: shorten(event.text, EXCERPT) };
}

export const toPost = (post: Pick<FeedPost, "id" | "title" | "body">): ReplyTo => ({ kind: "post", id: post.id, title: post.title, text: shorten(post.body, EXCERPT) });

/** What is answered, in one line, for the eye and the ear alike. */
export function useReplyWords(): (about: ReplyTo, name: string) => string {
  const t = useT();
  return (about, name) => {
    const words = shorten(about.title || about.text || "", LINE);
    if (about.kind === "post") return words ? t("Reply to the post “{words}”", { words }) : t("Reply to a post");
    if (!words) return t("Reply to an earlier message");
    return about.by === "user" ? t("Reply to your message “{words}”", { words }) : t("Reply to {name}: “{words}”", { name, words });
  };
}
