import { useEffect, useRef, type RefObject } from "react";
import { focusLost } from "./useLayer";

/**
 * The focus of a card with buttons that go away once one of them is pressed. While the answer is
 * on its way the pressed button is off; if the answer did not get through, the focus returns to
 * it. Once the card is settled, here or on another device, the line that says how takes the
 * focus, so a screen reader reads the outcome and stays at this place in the chat. Whoever is
 * somewhere else on the page is left there. Returns the ref for that line.
 */
export function useCardFocus(card: RefObject<HTMLElement | null>, pending: boolean, deciding: boolean, more: boolean): RefObject<HTMLDivElement> {
  const settled = useRef<HTMLDivElement>(null);
  // the element in the card that had the focus last, until the focus went elsewhere
  const last = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (typeof document === "undefined") return;
    const root = card.current;
    if (!root) return;
    const onFocus = (e: FocusEvent) => {
      const at = e.target as HTMLElement;
      // a dialog that belongs to the answer gives the focus back to this card
      if (!root.contains(at) && at.closest?.("[role=dialog]")) return;
      last.current = root.contains(at) ? at : null;
    };
    document.addEventListener("focusin", onFocus);
    return () => document.removeEventListener("focusin", onFocus);
  }, [card]);
  useEffect(() => {
    if (!last.current || !focusLost()) return;
    if (!pending) settled.current?.focus({ preventScroll: true });
    else if (!deciding) {
      // back to the button, or to the answers as a group when that button made room for more of them
      const back = last.current.isConnected ? last.current : card.current?.querySelector<HTMLElement>("[data-answers]");
      back?.focus({ preventScroll: true });
    }
  }, [card, pending, deciding, more]);
  return settled;
}
