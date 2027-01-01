import { useEffect, useState } from "react";
import { announce } from "../announce";
import { api } from "../api";
import { chatTitle, useT } from "../i18n";
import { useStore } from "../store";
import type { ChatSearchResult } from "../types";
import { relativeDay } from "./ChatsDrawer";

/** While somebody types, the server is asked once they pause this long. */
const PAUSE_MS = 300;

/** What the server found for the words in the search field; null while there are none or it looks. */
export function useChatHits(query: string): { found: ChatSearchResult | null; failed: boolean } {
  const t = useT();
  const words = query.trim();
  const [answer, setAnswer] = useState<{ words: string; found: ChatSearchResult | null }>({ words: "", found: null });
  useEffect(() => {
    if (!words) return;
    let live = true;
    const timer = window.setTimeout(() => {
      api.searchChats(words).then(
        (found) => {
          if (!live) return;
          setAnswer({ words, found });
          const n = found.hits.length;
          announce(n === 0 ? t("Nothing found in the messages.") : n === 1 ? t("Found in the messages of 1 chat.") : t("Found in the messages of {n} chats.", { n }));
        },
        () => live && setAnswer({ words, found: null }),
      );
    }, PAUSE_MS);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [words, t]);
  const current = words !== "" && answer.words === words;
  return { found: current ? answer.found : null, failed: current && !answer.found };
}

/** Under the chats whose title matches: those in which the words were said. */
export function ChatHits({ query, onPick }: { query: string; onPick: (thread: string, event: string) => void }) {
  const { state } = useStore();
  const t = useT();
  const { found, failed } = useChatHits(query);
  const note = "px-3 py-2 text-[13px] leading-snug text-muted";
  if (!query.trim()) return null;
  return (
    <section aria-label={t("In the messages")}>
      <h3 className="px-3 pt-3 pb-1 text-[14px] font-medium text-muted">{t("In the messages")}</h3>
      {failed && <p role="alert" className={note}>{t("The messages could not be searched.")}</p>}
      {!failed && !found && <p className={note}>{t("Searching…")}</p>}
      {found && found.hits.length === 0 && <p className={note}>{t("Nothing found in the messages.")}</p>}
      {found && found.hits.length > 0 && (
        <ul>
          {found.hits.map((hit) => (
            <li key={hit.thread}>
              <button type="button" onClick={() => onPick(hit.thread, hit.event)} className="block w-full rounded-xl px-3 py-2 text-left hover:bg-surface-2/60">
                <span className="flex items-baseline gap-2">
                  <span className="min-w-0 flex-1 truncate text-[14px] font-medium">{hit.thread === "main" ? t("Main chat") : chatTitle(hit.title)}</span>
                  <span className="shrink-0 text-[12px] text-muted">{relativeDay(hit.at)}</span>
                </span>
                <span className="line-clamp-2 text-[13px] leading-snug text-muted">
                  {hit.role === "user" ? t("You") : (state.profile?.name ?? "Puck")}: {hit.excerpt}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {found && found.locked > 0 && <p className={note}>{t("Not searched because they are locked on a phone: {n}", { n: found.locked })}</p>}
      {found && found.silent.length > 0 && (
        <p className={note}>
          {t("Chats that are also on your phones were not searched: {names} has not said yet which of them are locked. Open the current Puck app there, or remove the phone under Devices if it is no longer used.", { names: found.silent.join(", ") })}
        </p>
      )}
    </section>
  );
}
