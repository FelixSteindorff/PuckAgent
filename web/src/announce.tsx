import { useSyncExternalStore } from "react";

/**
 * What a screen reader is told without the focus moving: one polite live region that is on the
 * page from the start, because a region that arrives together with its text is often not read.
 * Every message is an element of its own, so two that come together are both read, and neither
 * is read again. They leave after a while, or somebody reading the page line by line would
 * find old news at its end.
 */
interface Said {
  id: number;
  text: string;
}

const KEEP_MS = 8000;
/** The same words from several places at once (three lists that cannot load) are said once. */
const REPEAT_MS = 1500;

let said: Said[] = [];
let next = 1;
let last = { text: "", at: 0 };
const listeners = new Set<() => void>();

function set(list: Said[]): void {
  said = list;
  listeners.forEach((fn) => fn());
}

export function announce(text: string): void {
  const words = text.trim();
  const now = Date.now();
  if (!words || (last.text === words && now - last.at < REPEAT_MS)) return;
  last = { text: words, at: now };
  const id = next++;
  set([...said, { id, text: words }]);
  setTimeout(() => set(said.filter((s) => s.id !== id)), KEEP_MS);
}

/** For tests: a page on which nothing has been said. */
export function resetAnnouncements(): void {
  last = { text: "", at: 0 };
  set([]);
}

const subscribe = (fn: () => void) => {
  listeners.add(fn);
  return () => void listeners.delete(fn);
};

export function Announcer() {
  const list = useSyncExternalStore(subscribe, () => said, () => said);
  return (
    <div role="status" aria-live="polite" aria-atomic="false" aria-relevant="additions" className="sr-only">
      {list.map((s) => (
        <p key={s.id}>{s.text}</p>
      ))}
    </div>
  );
}
