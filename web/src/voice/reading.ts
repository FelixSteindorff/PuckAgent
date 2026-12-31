/**
 * Which answers this device reads aloud by itself: a setting of the device, because it is about
 * who else is in the room. Without a choice: an answer to something that was spoken.
 */
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { announce } from "../announce";
import { stripNamingFence } from "../fences";
import { getLocale, useT } from "../i18n";
import type { TimelineEvent } from "../types";
import { readStorage, writeStorage } from "../util";
import { player } from "./player";
import { useRecorder } from "./recorder";
import { voiceReason } from "./words";

export type ReadAloud = "never" | "spoken" | "always";
const KEY = "puck_read_aloud";
const listeners = new Set<() => void>();
const stored = (): ReadAloud => {
  const value = readStorage(KEY);
  return value === "never" || value === "always" ? value : "spoken";
};

export function setReadAloud(value: ReadAloud): void {
  writeStorage(KEY, value === "spoken" ? null : value);
  listeners.forEach((fn) => fn());
}
export function useReadAloud(): ReadAloud {
  return useSyncExternalStore((fn) => (listeners.add(fn), () => void listeners.delete(fn)), stored, stored);
}

/** The ids of the messages spoken in this page: a message from the phone is answered there. */
const spokenHere = new Set<string>();
export const noteSpoken = (mid: string): void => void spokenHere.add(mid);

/** Whether the next answer in this list belongs to something spoken here. */
function afterSpeech(events: readonly TimelineEvent[]): boolean {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e.type === "user") return !!e.mid && spokenHere.has(e.mid);
  }
  return false;
}

/**
 * Reads the answers that arrive in this chat while it is open. Answers `aloud`: the next one is
 * read, so nothing else needs to say it; and `private`: the answers that were not read by
 * themselves, because they hold something very personal and the page cannot know who listens.
 */
export function useReadAnswers(thread: string, events: readonly TimelineEvent[], loaded: boolean, canSpeak: boolean): { aloud: boolean; private: ReadonlySet<string> } {
  const t = useT();
  const pref = useReadAloud();
  const recording = useRecorder().phase !== "idle";
  const [quiet, setQuiet] = useState<ReadonlySet<string>>(new Set());
  const seen = useRef<{ thread: string; ids: Set<string>; hearing: Set<string> } | null>(null);
  const on = canSpeak && pref !== "never";
  useEffect(() => {
    if (!loaded || recording) return;
    if (seen.current?.thread !== thread) {
      seen.current = { thread, ids: new Set(events.map((e) => e.id)), hearing: new Set(events.filter((e) => e.type === "user" && e.voice === "hearing").map((e) => e.id)) };
      return;
    }
    const { ids, hearing } = seen.current;
    if (events.length === 0) ids.clear(); // the chat was emptied: what comes now is news
    // earlier messages that were loaded are no news
    let first = events.length;
    while (first > 0 && !ids.has(events[first - 1].id)) first--;
    if (first === 0 && ids.size > 0 && events.length > 0) first = events.length;
    events.forEach((e, i) => {
      const news = i >= first && !ids.has(e.id);
      ids.add(e.id);
      if (e.type === "user" && e.mid && spokenHere.has(e.mid)) {
        if (e.voice === "hearing") hearing.add(e.id);
        else if (hearing.delete(e.id) && (e.voice === "failed" || e.voice === "silent")) announce(voiceReason(t, e.voice_code));
      }
      if (!news || !on || e.type !== "assistant" || e.quiet || e.via === "call") return;
      if (pref !== "always" && !afterSpeech(events.slice(0, i))) return;
      const text = stripNamingFence(e.text);
      if (!text.trim()) return;
      if (e.stays_here) {
        setQuiet((old) => new Set(old).add(e.id));
        announce(text);
        return;
      }
      player.readNext(`read:${e.id}`, text, getLocale()).catch(() => announce(text));
    });
  }, [thread, events, loaded, recording, on, pref, t]);
  return { aloud: on && (pref === "always" || afterSpeech(events)), private: quiet };
}
