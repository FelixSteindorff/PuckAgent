import { useEffect, useRef, type RefObject } from "react";

/**
 * What lies on top of what: dialogs, the chats drawer, the file viewer and open menus. Escape
 * closes the topmost only, and only the topmost dialog holds the Tab key. There is one listener
 * for all of them: with one each, the page may render between two listeners of the same key
 * press, and the dialog below would take itself for the topmost.
 */
type Layer = { close: () => void };

const layers: Layer[] = [];

function onKey(e: KeyboardEvent): void {
  if (e.key !== "Escape" || e.defaultPrevented || e.isComposing) return;
  const top = layers[layers.length - 1];
  if (!top) return;
  e.preventDefault();
  top.close();
}

/** While `active`, this is a layer on top of those that were there before; Escape calls `close`. */
export function useEscape(active: boolean, close: () => void): void {
  const closeRef = useRef(close);
  useEffect(() => {
    closeRef.current = close;
  }, [close]);
  useEffect(() => {
    if (!active) return;
    const layer: Layer = { close: () => closeRef.current() };
    if (layers.length === 0) window.addEventListener("keydown", onKey);
    layers.push(layer);
    return () => {
      layers.splice(layers.indexOf(layer), 1);
      if (layers.length === 0) window.removeEventListener("keydown", onKey);
    };
  }, [active]);
}

/** Whether the focus went away with the element that had it. */
export function focusLost(): boolean {
  if (typeof document === "undefined") return false;
  const at = document.activeElement;
  return !at || at === document.body;
}

/** The dialogs that hold the focus, the topmost last. */
export const traps: Array<RefObject<HTMLElement | null>> = [];
