import { useEffect, type RefObject } from "react";
import { traps } from "./useLayer";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Keeps keyboard focus inside a dialog while it is open and gives it back to whatever had
 * it before when the dialog closes. The first focusable element (or the dialog itself)
 * takes focus on open, or `start` where the dialog is something to read; Tab and Shift+Tab wrap
 * at the ends. With a dialog on top of another one the upper holds the Tab key.
 */
export function useFocusTrap(ref: RefObject<HTMLElement | null>, active: boolean, start?: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    if (!active) return;
    const root = ref.current;
    if (!root) return;
    const before = document.activeElement as HTMLElement | null;
    const focusables = () => Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => el.offsetParent !== null || el === document.activeElement);
    // an autofocused field inside the dialog keeps its focus; otherwise the first control
    if (!root.contains(document.activeElement)) {
      const first = start?.current ?? focusables()[0];
      if (first) first.focus();
      else {
        root.tabIndex = -1;
        root.focus();
      }
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Tab" || traps[traps.length - 1] !== ref) return;
      const items = focusables();
      if (items.length === 0) {
        e.preventDefault();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const current = document.activeElement as HTMLElement | null;
      if (e.shiftKey && (current === first || !root.contains(current))) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (current === last || !root.contains(current))) {
        e.preventDefault();
        first.focus();
      }
    };
    traps.push(ref);
    document.addEventListener("keydown", onKey, true);
    return () => {
      traps.splice(traps.indexOf(ref), 1);
      document.removeEventListener("keydown", onKey, true);
      if (before && before.isConnected && typeof before.focus === "function") before.focus();
    };
  }, [ref, active, start]);
}
