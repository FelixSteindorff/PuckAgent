import { createContext, useContext, useEffect, useRef, useState } from "react";
import { announce } from "../announce";
import { useT } from "../i18n";

/**
 * Pictures in a text the agent wrote. A picture loads as soon as somebody looks at it, and its
 * address goes out with the request, so a page the agent read could have it write one that
 * carries private things. The server names the addresses that did not come from the model
 * (`pictures`); any other is shown as its description, with a button that loads it.
 */
export const Pictures = createContext<{ known: readonly string[]; writing: boolean }>({ known: [], writing: false });
export const InLink = createContext(false);

/** What the person had loaded in this window; the address went out already. */
const asked = new Set<string>();
export const forgetAsked = (): void => asked.clear();

/** One spelling per request, as `canonical` in nanomuse/links.py: no fragment, escapes in capitals. */
function request(src: string, base: string): string | null {
  try {
    const url = new URL(src, base);
    url.hash = "";
    return url.href.replace(/%[0-9a-f]{2}/gi, (e) => e.toUpperCase());
  } catch {
    return null;
  }
}

const here = (): string => globalThis.location?.href ?? "http://localhost/";

export function mayLoad(src: string, known: readonly string[], base = here()): boolean {
  const address = request(src, base);
  if (!address) return false;
  if (new URL(address).origin === new URL(base).origin || asked.has(address)) return true;
  return known.some((k) => request(k, base) === address);
}

interface Drawn { src?: string; alt?: string; title?: string }
interface Node { tagName?: string; properties?: Record<string, unknown>; children?: unknown[] }

/** The pictures inside an element of the parsed text. */
export function picturesIn(node: unknown): Drawn[] {
  const el = node as Node | undefined;
  if (el?.tagName === "img") return [{ src: String(el.properties?.src ?? ""), alt: String(el.properties?.alt ?? "") }];
  return (el?.children ?? []).flatMap(picturesIn);
}

export function Picture({ src, alt, title, afterLink = false }: Drawn & { afterLink?: boolean }) {
  const t = useT();
  const { known, writing } = useContext(Pictures);
  const inLink = useContext(InLink);
  const [failed, setFailed] = useState(false);
  const [pressed, setPressed] = useState(false);
  const place = useRef<HTMLSpanElement>(null);
  const picture = useRef<HTMLImageElement>(null);
  const free = !!src && mayLoad(src, known);
  // the button is gone once pressed: the focus goes on to what stands in its place
  useEffect(() => {
    if (!pressed) return;
    if (failed) {
      place.current?.focus();
    } else if (free) picture.current?.focus();
  }, [free, failed, pressed]);

  const name = alt || t("Picture");
  if (!src) return <>{name}</>;
  if (free && !failed) {
    // the link already shows the picture itself
    if (afterLink && !pressed) return null;
    return (
      <img
        ref={picture}
        src={src}
        alt={alt ?? ""}
        title={title}
        tabIndex={pressed ? -1 : undefined}
        referrerPolicy="no-referrer"
        onError={() => {
          // the sentence takes the picture's focus with it, or is said if the person moved on
          if (pressed && document.activeElement !== picture.current) {
            setPressed(false);
            announce(t("The picture could not be loaded."));
          }
          setFailed(true);
        }}
      />
    );
  }
  if (failed) {
    return (
      <span ref={place} tabIndex={-1} className="text-muted">
        {afterLink ? "" : `${name}: `}
        {t("The picture could not be loaded.")}
      </span>
    );
  }
  if (inLink || writing) return <>{afterLink ? "" : name}</>;
  const address = request(src, here());
  const host = address ? new URL(address).host : "";
  if (!address || !host) return <>{afterLink ? "" : name}</>;
  return (
    <span className="inline-flex max-w-full flex-wrap items-center gap-x-2 gap-y-1">
      {!afterLink && <span>{name}</span>}
      <button
        type="button"
        className="min-h-8 max-w-full rounded-full bg-surface-2 px-3 py-1 text-left text-[13px] font-medium break-all"
        title={address}
        aria-label={t("Load picture: {name}, from {host}", { name, host })}
        onClick={() => {
          asked.add(address);
          setPressed(true);
        }}
      >
        {t("Load picture from {host}", { host })}
      </button>
    </span>
  );
}
