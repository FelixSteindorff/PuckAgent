import { useEffect, useRef } from "react";
import { announce } from "../announce";
import { chatTitle, useT } from "../i18n";
import { useStore } from "../store";
import type { TimelineEvent } from "../types";

/** A line that drops and comes back within this time is not worth a word. */
const DROP_MS = 2000;

/**
 * What a screen reader is told on every page: that something waits for an answer, and that the
 * connection is gone or back. Each of them once, and nothing of it moves the focus: whoever is
 * writing goes on writing. Draws nothing.
 */
export function LiveNews() {
  const { state } = useStore();
  const t = useT();

  // lost for a while: said once, however often the browser tries again
  const lost = state.loaded && !state.connected && !state.gone;
  const saidLost = useRef(false);
  useEffect(() => {
    if (state.gone) {
      announce(t(state.lite ? "This demo has ended." : "This Puck has stopped. Reload the page once it is running again."));
      return;
    }
    if (!lost) {
      if (saidLost.current && state.connected) announce(t("Connected again."));
      saidLost.current = false;
      return;
    }
    const timer = window.setTimeout(() => {
      saidLost.current = true;
      announce(t("Reconnecting to your Puck…"));
    }, DROP_MS);
    return () => window.clearTimeout(timer);
  }, [lost, state.connected, state.gone, state.lite, t]);

  // cards that need the person: approvals of every chat, questions of the open one, "your turn"
  const known = useRef<Set<string> | null>(null);
  const opened = state.events[state.activeThread];
  const seen = useRef<unknown>(undefined);
  useEffect(() => {
    if (!state.loaded) return;
    const name = state.profile?.name ?? "Puck";
    const where = (thread: string) => {
      if (thread === state.activeThread && state.tab === "chat") return "";
      const chat = state.threads.find((th) => th.id === thread);
      return thread === "main" || !chat ? t("Main chat") : chatTitle(chat.title);
    };
    const cards = [
      ...state.pendingApprovals.map((a) => ({ id: a.id, thread: a.thread, text: `${t("Approval needed")}: ${a.summary}` })),
      ...state.holds.filter((h) => h.by === "agent").map((h) => ({ id: h.id, thread: h.thread, text: h.reason ? t("Your turn: {reason}", { reason: h.reason }) : t("Your turn") })),
    ];
    const asks = (e: TimelineEvent) => {
      if (e.type !== "assistant" || !e.ask?.open) return [];
      const answers = e.ask.options.length ? ` ${t("Answers to tap")}: ${e.ask.options.join(", ")}` : "";
      return [{ id: e.id, thread: e.thread, text: `${t("{name} asks", { name })}: ${e.ask.text}${answers}` }];
    };
    const questions = (opened ?? []).flatMap((e) => (e.type === "question" && e.status === "pending" ? [{ id: e.id, thread: e.thread, text: `${t("{name} asks", { name })}: ${e.text}` }] : asks(e)));
    // a chat that has just been opened: its questions are read there, they are no news
    const fresh = seen.current === state.activeThread;
    if (opened) seen.current = state.activeThread;
    if (known.current === null) {
      known.current = new Set([...cards, ...questions].map((c) => c.id));
      const n = state.pendingApprovals.length;
      if (n > 0) announce(n > 1 ? t("{n} approvals waiting for you", { n }) : t("1 approval waiting for you"));
      return;
    }
    for (const card of [...cards, ...questions]) {
      if (known.current.has(card.id)) continue;
      known.current.add(card.id);
      if (!fresh && questions.includes(card)) continue;
      const chat = where(card.thread);
      announce(card.text + (chat ? ` (${chat})` : ""));
    }
  }, [state.loaded, state.pendingApprovals, state.holds, opened, state.activeThread, state.tab, state.threads, state.profile?.name, t]);

  return null;
}
