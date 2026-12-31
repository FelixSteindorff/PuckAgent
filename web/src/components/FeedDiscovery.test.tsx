import { act } from "react";
import { create, type ReactTestRenderer } from "react-test-renderer";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { setLocaleSetting } from "../i18n";
import type { FeedDiscoveryView, FeedPost } from "../types";
import { FeedDiscovery, feedPace, lastLook, nextLook, useReadingPlace } from "./FeedDiscovery";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
const toast = vi.fn();
vi.mock("../store", () => ({ useStore: () => ({ toast }) }));

const NOW = new Date(2026, 11, 30, 12, 0);
const at = (hours: number) => new Date(NOW.getTime() + hours * 3600_000).toISOString();
const view: FeedDiscoveryView = {
  enabled: true, running: false, paused_by: "", every_minutes: 180, next_at: at(3),
  last_at: null, last_result: "", last_posts: 0,
};
const post = (id: string): FeedPost => ({ id, ts: at(0), title: id, body: "", area: "research", prompt: "" });
let render: ReactTestRenderer;
const said = () => render.root.findByProps({ role: "status" }).children.join("");
const line = () => render.root.findAllByType("p")[0].children.join("");
const button = () => render.root.findByType("button");
const show = (v: FeedDiscoveryView, posts: FeedPost[], onChange = () => {}) =>
  act(async () => {
    const element = <FeedDiscovery view={v} posts={posts} onChange={onChange} />;
    if (render) render.update(element);
    else render = create(element);
  });

beforeEach(() => {
  setLocaleSetting("en");
  vi.useFakeTimers({ now: NOW, toFake: ["Date"] }); // "today" is what the clock says, not the day the tests run
});
afterEach(() => {
  vi.useRealTimers();
  act(() => render?.unmount());
  render = undefined as unknown as ReactTestRenderer;
  vi.restoreAllMocks();
  toast.mockReset();
});

describe("when the Feed looks for something new", () => {
  it("has a sentence for every level", () => {
    const all = (["off", "low", "default", "high"] as const).map(feedPace);
    expect(new Set(all).size).toBe(4);
    expect(all[3]).toContain("every hour");
  });

  it("names the time of the next look, and the day when it is not today", () => {
    expect(nextLook(view, NOW)).toMatch(/^Next look for new finds: \D*0?3:00/);
    expect(nextLook({ ...view, next_at: at(20) }, NOW)).toContain("Thursday");
    expect(nextLook({ ...view, next_at: at(0) }, NOW)).toContain("in a moment");
  });

  it.each(["switched_off", "off", "strict", "no_model", "nothing_known"] as const)("says why none comes: %s", (paused_by) => {
    const text = nextLook({ ...view, paused_by, next_at: null }, NOW);
    expect(text).not.toBe("");
    expect(text).not.toContain("Next look");
  });

  it("says when the last one failed or found nothing, and not when posts came", () => {
    expect(lastLook({ ...view, last_at: at(-1), last_result: "failed" })).toContain("did not work");
    expect(lastLook({ ...view, last_at: at(-1), last_result: "nothing" })).toContain("Nothing new");
    expect(lastLook({ ...view, last_at: at(-1), last_result: "posted" })).toBe("");
  });
});

describe("the line in the Feed", () => {
  it("tells a screen reader of posts that come in, not of those already there", async () => {
    await show({ ...view, next_at: new Date(Date.now() + 3600_000).toISOString() }, [post("a")]);
    expect(said()).toBe("");
    expect(line()).toContain("Next look");
    await show({ ...view }, [post("c"), post("b"), post("a")]);
    expect(said()).toBe("New posts in the Feed: 2");
    await show({ ...view }, [post("b"), post("a")]); // one was deleted: nothing to say about it
    expect(said()).toBe("New posts in the Feed: 2");
  });

  it("stays quiet about a look nobody asked for that found nothing", async () => {
    await show({ ...view, running: true }, [post("a")]);
    await show({ ...view, last_result: "nothing", last_at: at(0) }, [post("a")]);
    expect(said()).toBe("");
  });

  it("answers the button, also when nothing was found, and keeps the focus on it", async () => {
    const running = { ...view, running: true };
    const look = vi.spyOn(api, "lookForFinds").mockResolvedValue(running);
    const onChange = vi.fn();
    await show(view, [post("a")], onChange);
    await act(async () => { button().props.onClick(); });
    expect(onChange).toHaveBeenCalledWith(running);
    await show(running, [post("a")]);
    expect(button().props.disabled).toBeUndefined();
    expect(button().props["aria-disabled"]).toBe(true);
    await act(async () => { button().props.onClick(); });
    expect(look).toHaveBeenCalledTimes(1);
    await show({ ...view, last_result: "nothing", last_at: at(0) }, [post("a")]);
    expect(said()).toBe("Nothing new found.");
  });

  it("says what is missing when no look can start", async () => {
    vi.spyOn(api, "lookForFinds").mockRejectedValue(new Error("Say what interests you first, in the Feed settings or under Memory."));
    setLocaleSetting("de");
    await show({ ...view, paused_by: "nothing_known", next_at: null }, []);
    await act(async () => { button().props.onClick(); });
    expect(toast).toHaveBeenCalledWith(expect.stringContaining("was dich interessiert"));
    expect(said()).toBe("");
  });
});

describe("the reading place", () => {
  /** a scroller of cards 100 high, the way the browser lays them out */
  function page(cards: string[]) {
    const box = {
      scrollTop: 0,
      cards: [] as { id: string; isConnected: boolean; getBoundingClientRect: () => { top: number; bottom: number } }[],
      getBoundingClientRect: () => ({ top: 0 }),
      querySelectorAll: () => box.cards,
      set(ids: string[]) {
        const old = new Map(box.cards.map((c) => [c.id, c]));
        for (const c of box.cards) c.isConnected = ids.includes(c.id);
        box.cards = ids.map((id) => old.get(id) ?? {
          id, isConnected: true,
          getBoundingClientRect: () => {
            const top = box.cards.findIndex((c) => c.id === id) * 100 - box.scrollTop;
            return { top, bottom: top + 100 };
          },
        });
      },
    };
    box.set(cards);
    return box;
  }

  it.each([[250, 450], [0, 0]])("from %i to %i when two posts come in above", async (from, to) => {
    const box = page(["a", "b", "c", "d"]);
    let note = () => {};
    function Probe({ n }: { n: number }) {
      const { scroller, onScroll } = useReadingPlace(n);
      note = onScroll;
      return <div ref={scroller} />;
    }
    await act(async () => { render = create(<Probe n={0} />, { createNodeMock: () => box }); });
    box.scrollTop = from;
    note();
    box.set(["y", "z", "a", "b", "c", "d"]);
    await act(async () => { render.update(<Probe n={1} />); });
    expect(box.scrollTop).toBe(to);
  });
});
