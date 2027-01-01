import { CornerUpLeft, X } from "lucide-react";
import { useT } from "../i18n";
import { setReply, toMessage, useReplyWords } from "../replying";
import { useStore } from "../store";
import type { ReplyTo, TimelineEvent } from "../types";

/** Into the message field, which says what the next message answers (its description). */
export const toMessageField = () => requestAnimationFrame(() => window.dispatchEvent(new Event("nanomuse:quick-chat")));

/** Under a message: the next one answers it. A screen reader reads the message's heading with it. */
export function ReplyButton({ event, thread }: { event: TimelineEvent; thread: string }) {
  const t = useT();
  const about = event.type === "assistant" && event.quiet ? undefined : toMessage(event);
  if (!about) return null;
  return (
    <div className={event.type === "user" ? "flex justify-end" : "flex"}>
      <button
        type="button"
        aria-describedby={`message-${event.id}`}
        onClick={() => {
          setReply(thread, about);
          toMessageField();
        }}
        className="flex items-center gap-1 rounded-full px-2 py-1 text-[12px] text-muted hover:bg-surface-2 hover:text-fg"
      >
        <CornerUpLeft size={13} aria-hidden /> {t("Reply")}
      </button>
    </div>
  );
}

/** Takes the focus to a message: the heading over it, or over the answer it is a part of. */
export function goToMessage(events: TimelineEvent[], id: string): void {
  for (let i = events.findIndex((e) => e.id === id); i >= 0; i--) {
    const heading = document.getElementById(`message-${events[i].id}`);
    if (!heading) continue;
    heading.focus();
    heading.scrollIntoView({ block: "start" });
    return;
  }
}

/** Above a sent message: what it answered, with a way there while that is on the page. */
export function ReplyLine({ about }: { about: ReplyTo }) {
  const { state } = useStore();
  const words = useReplyWords()(about, state.profile?.name ?? "Puck");
  const original = about.kind === "message" ? (state.events[state.activeThread] ?? []).find((e) => e.mid === about.id || e.id === about.id) : undefined;
  const cls = "mb-1 block max-w-full truncate border-l-2 border-accent/50 pl-2 text-left text-[12.5px] text-muted";
  if (!original) return <p className={cls}>{words}</p>;
  return (
    <button
      type="button"
      className={`${cls} hover:text-fg`}
      onClick={() => {
        goToMessage(state.events[state.activeThread] ?? [], original.id);
      }}
    >
      {words}
    </button>
  );
}

/** Above the message field: what the next message answers, and a button that takes it away. */
export function ReplyBar({ about, thread, name, id, onGone }: { about: ReplyTo; thread: string; name: string; id: string; onGone: () => void }) {
  const t = useT();
  const words = useReplyWords()(about, name);
  return (
    <div className="mb-1 flex items-center gap-2 rounded-2xl border border-border/70 bg-surface-2 py-1.5 pl-3 pr-1.5">
      <CornerUpLeft size={15} aria-hidden className="shrink-0 text-accent" />
      <p id={id} className="min-w-0 flex-1 truncate text-[13px]">
        {words}
      </p>
      <button
        type="button"
        aria-label={t("Do not send as a reply")}
        onClick={() => {
          setReply(thread, null);
          onGone();
        }}
        className="rounded-full p-1.5 text-muted hover:bg-border/60"
      >
        <X size={15} aria-hidden />
      </button>
    </div>
  );
}
