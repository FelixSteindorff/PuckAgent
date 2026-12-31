import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { announce } from "../announce";
import { t } from "../i18n";
import { cx } from "../util";

export interface Suggestion {
  id: string;
  name: string;
  detail: string;
  icon: ReactNode;
  pick: () => void;
}

/**
 * What a message field offers while a name is being typed. The focus stays in the field: the
 * arrow keys walk the list, Enter takes the chosen one, Escape puts the list away until the next
 * name, and Tab leaves the field as it does everywhere. Nothing is chosen until an arrow key
 * says so, so Enter still sends a name that was typed out.
 */
export function useSuggestions(offered: Suggestion[]) {
  const listId = useId();
  const [chosen, setChosen] = useState<string | null>(null);
  const [away, setAway] = useState(false);
  const any = offered.length > 0;
  const open = any && !away;
  const at = open ? offered.findIndex((s) => s.id === chosen) : -1;
  useEffect(() => {
    if (any) return;
    setAway(false);
    setChosen(null);
  }, [any]);
  // how many there are is said when the list comes up, not again with every letter
  const count = useRef(offered.length);
  useEffect(() => {
    count.current = offered.length;
  }, [offered.length]);
  useEffect(() => {
    if (!open) return;
    const n = count.current;
    announce(n > 1 ? t("{n} suggestions. Choose with the arrow keys, take one with Enter.", { n }) : t("1 suggestion. Choose with the arrow keys, take it with Enter."));
  }, [open]);

  const optionId = (i: number) => `${listId}-${i}`;
  /** Whether the key was for the list. */
  const onKeyDown = (e: KeyboardEvent): boolean => {
    if (!open || e.nativeEvent.isComposing || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return false;
    const n = offered.length;
    if (e.key === "ArrowDown") setChosen(offered[(at + 1) % n].id);
    else if (e.key === "ArrowUp") setChosen(offered[at < 0 ? n - 1 : (at - 1 + n) % n].id);
    else if (e.key === "Enter" && at >= 0) offered[at].pick();
    else if (e.key === "Escape") setAway(true);
    else return false;
    e.preventDefault();
    return true;
  };
  return {
    items: open ? offered : [],
    at,
    listId,
    optionId,
    onKeyDown,
    field: {
      "aria-autocomplete": "list" as const,
      "aria-controls": open ? listId : undefined,
      "aria-activedescendant": at >= 0 ? optionId(at) : undefined,
    },
  };
}

export function Suggestions({ label, list }: { label: string; list: ReturnType<typeof useSuggestions> }) {
  const chosen = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (list.at >= 0) chosen.current?.scrollIntoView?.({ block: "nearest" });
  }, [list.at]);
  if (list.items.length === 0) return null;
  return (
    <ul id={list.listId} role="listbox" aria-label={label} className="mb-2 max-h-72 overflow-y-auto rounded-3xl border border-border/70 bg-surface shadow-lg divide-y divide-border/70">
      {list.items.map((s, i) => (
        <li
          key={s.id}
          id={list.optionId(i)}
          ref={i === list.at ? chosen : undefined}
          role="option"
          aria-selected={i === list.at}
          onMouseDown={(e) => e.preventDefault()}
          onClick={s.pick}
          className={cx("flex w-full cursor-pointer items-center gap-3 px-4 py-2.5 text-left hover:bg-surface-2/70 active:bg-surface-2", i === list.at && "bg-surface-2")}
        >
          <span aria-hidden="true" className="shrink-0 text-accent">
            {s.icon}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-[14px] font-medium">{s.name}</span>
            <span className="block truncate text-[12.5px] text-muted">{s.detail}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}
