import { FileText, Mic } from "lucide-react";
import { headingTime } from "../chat-headings";
import { localDetail, useT } from "../i18n";
import type { Unsent } from "../outbox";
import { useStore } from "../store";
import { setReply } from "../replying";
import type { AttachmentInfo } from "../types";
import { spokenLength } from "../voice/words";
import { ReplyLine } from "./Reply";
import { focusLost } from "./useLayer";

const baseName = (path: string) => path.split("/").pop() || path;

/** The chip of a file the server has: the message kept its path, and that is enough to show it. */
function attachment(path: string): AttachmentInfo {
  const image = /\.(png|jpe?g|gif|webp|bmp|heic|svg)$/i.test(path);
  return { path, name: baseName(path), size: 0, kind: image ? "image" : "other", mime: "" };
}

/** Back to writing, when the button that was pressed is gone. */
const toField = () =>
  requestAnimationFrame(() => {
    if (focusLost()) window.dispatchEvent(new Event("nanomuse:quick-chat"));
  });

/**
 * The messages of this chat that are not known to have arrived, under the conversation, each with
 * what becomes of it. One whose chat is gone shows in the main chat, so it is never out of sight.
 */
export function UnsentMessages({ thread }: { thread: string }) {
  const { state } = useStore();
  const there = new Set((state.events[thread] ?? []).map((e) => e.mid).filter(Boolean));
  const lost = (m: Unsent) => !state.threads.some((th) => th.id === m.thread);
  return (
    <>
      {state.unsent
        .filter((m) => !there.has(m.mid) && (m.thread === thread || (thread === "main" && lost(m))))
        .map((m) => (
          <UnsentMessage key={m.mid} message={m} thread={thread} />
        ))}
    </>
  );
}

function UnsentMessage({ message: m, thread }: { message: Unsent; thread: string }) {
  const { retryUnsent, dropUnsent, draft, draftFiles } = useStore();
  const t = useT();
  const note = m.failed
    ? t("Not sent: {reason}", { reason: localDetail(m.failed) })
    : m.waiting
      ? t("Not sent yet. The message goes out by itself as soon as Puck can be reached.")
      : t("Sending…");
  const time = headingTime(new Date(m.at).toISOString());
  const button = "rounded-full bg-surface-2 px-3 py-1 text-[12.5px] hover:bg-border/60";
  const noteId = `unsent-note-${m.mid}`;
  return (
    <div className="flex flex-col items-end pl-12">
      <h3 id={`unsent-${m.mid}`} tabIndex={-1} className="sr-only">
        {t("You, not sent yet")}
        {time ? `, ${time}` : ""}
      </h3>
      {m.reply_to && <ReplyLine about={m.reply_to} />}
      {m.voice && (
        <span className="bubble-user flex items-center gap-2 rounded-[20px] bg-bubble-user px-4 py-2.5 text-[15px] text-bubble-user-fg opacity-75">
          <Mic size={16} aria-hidden /> {t("Voice message, {length}", { length: spokenLength(t, m.seconds ?? 0) })}
        </span>
      )}
      {!m.voice && m.files.map((path) => (
        <span key={path} className="mb-1 flex max-w-full items-center gap-2 rounded-2xl border border-border bg-surface px-3 py-2 text-[14px]">
          <FileText size={17} aria-hidden className="shrink-0 text-accent" />
          <span className="truncate">{baseName(path)}</span>
        </span>
      ))}
      {m.text && (
        <div className="bubble-user max-w-full rounded-[20px] bg-bubble-user px-4 py-2.5 text-bubble-user-fg opacity-75">
          <div className="md text-[15px] leading-[1.45] whitespace-pre-wrap break-words">{m.text}</div>
        </div>
      )}
      <p id={noteId} className="mt-1 text-right text-[12.5px] text-muted">
        {note}
      </p>
      {(m.failed || m.waiting) && (
        <div className="mt-1 flex flex-wrap justify-end gap-2">
          {m.failed && (
            <>
              <button
                type="button"
                className={button}
                aria-describedby={noteId}
                onClick={() => {
                  retryUnsent(m.mid, thread);
                  toField();
                }}
              >
                {t("Try again")}
              </button>
              {!m.voice && <button
                type="button"
                className={button}
                aria-describedby={noteId}
                onClick={() => {
                  // into the field first, off the list after: at no moment is it in neither
                  draft(m.text);
                  if (m.reply_to) setReply(thread, m.reply_to);
                  if (m.files.length) draftFiles(m.files.map(attachment));
                  dropUnsent(m.mid);
                  toField();
                }}
              >
                {t("Back to the message field")}
              </button>}
            </>
          )}
          <button
            type="button"
            className={button}
            aria-describedby={noteId}
            onClick={() => {
              const sure = m.waiting && m.tried ? t("Delete this message? It may have arrived already.") : t("Delete this message? It was not sent.");
              if (!window.confirm(sure)) return;
              dropUnsent(m.mid);
              toField();
            }}
          >
            {t("Delete")}
          </button>
        </div>
      )}
    </div>
  );
}

/** In the lists of chats: something written there has not gone out. */
export function UnsentNote({ thread }: { thread: string }) {
  const { state } = useStore();
  const t = useT();
  if (!state.unsent.some((m) => m.thread === thread && (m.waiting || m.failed))) return null;
  return <span className="shrink-0 text-[12px] font-medium text-rose-600 dark:text-rose-400">{t("Not sent")}</span>;
}
