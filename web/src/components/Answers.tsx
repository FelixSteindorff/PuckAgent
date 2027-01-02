import { useRef, useState } from "react";
import { useT } from "../i18n";
import { useStore } from "../store";
import type { AssistantEvent } from "../types";
import { useCardFocus } from "./useCardFocus";

/**
 * Under a question that is open: every answer Puck proposes, as a button of its own. A tap sends
 * its words as the person's next message. They go as soon as anything is said in the chat, here or
 * on another device, and already while a message is on its way: one question, one answer.
 */
export function Answers({ event, thread }: { event: AssistantEvent; thread: string }) {
  const { state, answer } = useStore();
  const t = useT();
  const [tapped, setTapped] = useState("");
  const [seen, setSeen] = useState(false);
  const options = event.ask?.options ?? [];
  const open = !!event.ask?.open && !state.unsent.some((m) => m.thread === thread && !m.failed);
  const card = useRef<HTMLDivElement>(null);
  const settled = useCardFocus(card, open, false, false);
  if (open && !seen) setSeen(true);
  if (options.length === 0 || (!open && !seen)) return null;
  return (
    <div ref={card}>
      {open ? (
        <div role="group" aria-label={t("Answers to tap")} tabIndex={-1} data-answers className="flex flex-wrap gap-2 pr-8 outline-none">
          {options.map((option, n) => (
            <button
              key={option}
              type="button"
              onClick={() => {
                setTapped(option);
                answer(thread, { id: event.id, n }, option);
              }}
              className="max-w-full rounded-[20px] border border-accent/50 bg-surface px-4 py-2 text-left text-[15px] font-medium text-accent break-words hover:bg-surface-2"
            >
              {option}
            </button>
          ))}
        </div>
      ) : (
        // where the focus goes when the button it was on is gone
        <div ref={settled} tabIndex={-1} className="sr-only">
          {tapped ? t("Your answer: {answer}", { answer: tapped }) : t("This question is no longer open.")}
        </div>
      )}
    </div>
  );
}
