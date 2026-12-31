import { useEffect, useRef, type RefObject } from "react";

const FIELDS = "input, textarea, select, [contenteditable]";
/** A page that takes longer than this to load does not take the focus any more. */
const WAIT_MS = 10_000;

/**
 * A change of page takes the focus to the new page's heading, so a screen reader says where one
 * is and reads on from there. The first page is left alone, and so is a page that has put the
 * cursor somewhere itself (a draft in the message field). Pages arrive as chunks: the heading
 * may come later, and until then a key press elsewhere calls the move off.
 */
export function usePageFocus(main: RefObject<HTMLElement | null>, page: string, ready: boolean): void {
  const shown = useRef<string | null>(null);
  useEffect(() => {
    if (!ready) return;
    const before = shown.current;
    shown.current = page;
    if (before === null || before === page) return;
    const root = main.current;
    if (!root) return;
    const settled = () => {
      const at = document.activeElement as HTMLElement | null;
      if (at?.closest('[aria-modal="true"]')) return true;
      return !!at && root.contains(at) && (at.matches(FIELDS) || at.tabIndex === -1);
    };
    const go = () => {
      if (settled()) return true;
      const heading = root.querySelector<HTMLElement>("h1");
      if (!heading) return false;
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
      return true;
    };
    if (go()) return;
    const stop = () => {
      watch.disconnect();
      window.clearTimeout(timer);
      window.removeEventListener("keydown", stop);
    };
    const watch = new MutationObserver(() => go() && stop());
    const timer = window.setTimeout(stop, WAIT_MS);
    watch.observe(root, { childList: true, subtree: true });
    window.addEventListener("keydown", stop);
    return stop;
  }, [main, page, ready]);
}
