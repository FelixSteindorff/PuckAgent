import { Loader2, Search } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "../api";
import { intlLocale, t, useT } from "../i18n";
import { useStore } from "../store";
import type { FeedDiscoveryView, FeedPost, Proactivity } from "../types";
import { timeShort } from "../util";

/** How often the Feed looks for something new, by proactivity level (nanomuse/server/discovery.py). */
export function feedPace(level: Proactivity): string {
  switch (level) {
    case "off":
      return t("The Feed looks for new finds only when you press the button there.");
    case "low":
      return t("The Feed looks for new finds once a day.");
    case "high":
      return t("The Feed looks for new finds every hour.");
    default:
      return t("The Feed looks for new finds every three hours.");
  }
}

/** The time alone for today, with the weekday for another day. */
export function when(iso: string, now = new Date()): string {
  const at = new Date(iso);
  if (at.toDateString() === now.toDateString()) return timeShort(iso);
  return at.toLocaleString(intlLocale(), { weekday: "long", hour: "2-digit", minute: "2-digit" });
}

/** When the next look comes, or why none does. */
export function nextLook(view: FeedDiscoveryView, now = new Date()): string {
  if (view.running) return t("Looking for new finds…");
  switch (view.paused_by) {
    case "switched_off":
      return t("Looking for new finds is switched off in the Feed settings.");
    case "off":
      return t("Proactivity is off: the Feed looks for new finds only when you ask.");
    case "strict":
      return t("In strict mode the Feed looks for new finds only when you ask.");
    case "no_model":
      return t("Add a model first; the feed is written by your agent.");
    case "nothing_known":
      return t("Say in the Feed settings what interests you, and the Feed looks for news about it.");
  }
  if (!view.next_at) return "";
  if (new Date(view.next_at).getTime() - now.getTime() < 60_000) return t("The next look for new finds starts in a moment.");
  return t("Next look for new finds: {time}", { time: when(view.next_at, now) });
}

/** What the last look brought, when that is not to be seen in the Feed itself. */
export function lastLook(view: FeedDiscoveryView): string {
  if (view.running || !view.last_at) return "";
  if (view.last_result === "failed") return t("The last look at {time} did not work.", { time: when(view.last_at) });
  if (view.last_result === "nothing") return t("Nothing new at {time}.", { time: when(view.last_at) });
  return "";
}

/**
 * The line above the posts, with the button. New posts come in by themselves; a screen reader
 * is told so politely and its focus stays where it is.
 */
export function FeedDiscovery({ view, posts, onChange }: {
  view: FeedDiscoveryView; posts: FeedPost[]; onChange: (view: FeedDiscoveryView) => void;
}) {
  const t = useT();
  const { toast } = useStore();
  const [said, setSaid] = useState("");
  const asked = useRef(false);
  const known = useRef<Set<string> | null>(null);

  useEffect(() => {
    const before = known.current;
    known.current = new Set(posts.map((p) => p.id));
    const fresh = before ? posts.filter((p) => !before.has(p.id)).length : 0;
    if (fresh > 0) {
      asked.current = false;
      setSaid(t("New posts in the Feed: {n}", { n: fresh }));
    } else if (asked.current && !view.running) {
      asked.current = false;
      setSaid(view.last_result === "failed" ? t("The look for new finds did not work.") : t("Nothing new found."));
    }
  }, [posts, view, t]);

  const look = async () => {
    if (view.running) return;
    setSaid(t("Looking for new finds…"));
    try {
      const started = await api.lookForFinds();
      asked.current = true;
      onChange(started);
    } catch (e) {
      setSaid("");
      toast(t((e as Error).message));
    }
  };

  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-1.5 pt-3 text-[13px] leading-[18px] text-muted">
      <p className="min-w-0 flex-1">{[lastLook(view), nextLook(view)].filter(Boolean).join(" ")}</p>
      {/* not `disabled` while it runs: that would take the focus away from whoever pressed it */}
      <button type="button" onClick={() => void look()} aria-disabled={view.running}
        className="flex items-center gap-1.5 rounded-full bg-surface px-3.5 py-2 text-[14px] font-medium text-fg aria-disabled:opacity-60">
        {view.running ? <Loader2 size={15} aria-hidden className="animate-spin" /> : <Search size={15} aria-hidden />} {t("Look now")}
      </button>
      <p role="status" className="sr-only">{said}</p>
    </div>
  );
}

type Place = { card: Element; top: number } | null;

/** The card at the upper edge; none at the very top, where the new posts are what one came for. */
function placeIn(box: HTMLElement | null): Place {
  if (!box || !box.scrollTop) return null;
  const edge = box.getBoundingClientRect().top;
  const card = [...box.querySelectorAll("article")].find((a) => a.getBoundingClientRect().bottom > edge);
  return card ? { card, top: card.getBoundingClientRect().top } : null;
}

/**
 * Posts that arrive above what is being read push it down; this puts it back. Needs
 * `overflow-anchor: none` on the scroller, or a browser that does the same would do it twice.
 */
export function useReadingPlace(content: unknown) {
  const scroller = useRef<HTMLDivElement>(null);
  const place = useRef<Place>(null);
  useLayoutEffect(() => {
    const box = scroller.current;
    const was = place.current;
    if (box && was?.card.isConnected) {
      const moved = was.card.getBoundingClientRect().top - was.top;
      if (moved) box.scrollTop += moved;
    }
    place.current = placeIn(box);
  }, [content]);
  const onScroll = () => { place.current = placeIn(scroller.current); };
  return { scroller, onScroll };
}
