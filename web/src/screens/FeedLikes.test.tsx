// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { setLocaleSetting } from "../i18n";
import type { CalendarData, FeedPost, FeedPostsData, UpcomingData } from "../types";
import { FeedScreen } from "./FeedScreen";

// Like and Save on a post: the name stays, the state is the pressed one, the focus stays.

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const store = vi.hoisted(() => ({
  state: {
    profile: null, status: { state: "idle", detail: "", thread: "main" }, settings: null,
    feedVersion: 0, remindersVersion: 0, calendarVersion: 0, connectionsVersion: 0,
    hub: null, feedSeenAt: "", pendingApprovals: [], loaded: true, connected: true,
    mishapAt: 0, finishedAt: 0, holds: [], working: {},
    rooms: { posts: [] as { id: string; title: string; body: string; area: string; ts: string }[] },
  },
  markFeedSeen: () => {}, toast: vi.fn(), changeRooms: vi.fn(async (_: { op: string; id?: string }) => ""), setTab: () => {}, setDrawer: () => {},
  draft: vi.fn(), openGoal: vi.fn(), send: async () => {}, openThread: vi.fn(), openFile: () => {},
}));
vi.mock("../store", () => ({ useStore: () => store, waitingCount: () => 0 }));
vi.mock("../components/ConnectedContextSettings", () => ({ ConnectedContextSettings: () => null }));
vi.mock("../components/PublicWatchSettings", () => ({ PublicWatchSettings: () => null }));

const post = (id: string, title: string, more: Partial<FeedPost> = {}): FeedPost =>
  ({ id, ts: "2026-10-14T08:00:00Z", title, body: `About ${title}`, area: "other", prompt: "", ...more });
let posts: FeedPost[];
const data = (): FeedPostsData => ({ instructions: "", daily: false, time: "08:00", generated_at: null, posts });

let host: HTMLDivElement;
let root: Root;
const show = () => act(async () => root.render(<FeedScreen />));
const button = (name: string) => Array.from(document.querySelectorAll<HTMLButtonElement>("button"))
  .filter((b) => (b.getAttribute("aria-label") ?? b.textContent) === name);
const click = async (el: HTMLButtonElement) => { el.focus(); await act(async () => el.click()); };
const pressed = (name: string) => button(name).map((b) => b.getAttribute("aria-pressed"));
/** What the page does when the server says the posts changed. */
const changed = async () => { store.state.feedVersion += 1; await show(); };

beforeEach(async () => {
  setLocaleSetting("en");
  store.toast.mockClear();
  store.state.rooms = { posts: [] };
  posts = [post("one", "Ride"), post("pc-1:two", "Rust", { device_name: "iPhone" })];
  vi.spyOn(api, "feed").mockResolvedValue([]);
  vi.spyOn(api, "feedPosts").mockImplementation(async () => data());
  vi.spyOn(api, "upcoming").mockResolvedValue({
    proactive: false, proactivity: "off", interval_minutes: 60, effective_interval_minutes: 60,
    quiet_hours: "", quiet_until: null, next_pass_at: null, queue: [], check_ins: [], reminders: [], busy: false,
    triggers: { items: [], available: { mail: false, event: false, watch: false, hook: true, device: false, phone: false, arrive: false, leave: false }, mail_checked_at: null, mail_error: "", mail_poll_minutes: 5 },
  } as UpcomingData);
  vi.spyOn(api, "calendar").mockResolvedValue({
    enabled: true, configured: false, today: "2026-10-14", events: [], feeds: [], fetched_at: null, stale: false,
  } as CalendarData);
  vi.spyOn(api, "likeFeedPost").mockImplementation(async (id, liked) => {
    posts = posts.map((p) => (p.id === id ? { ...p, liked } : p));
    return { ok: true };
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await show();
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("Like on a post", () => {
  it("is pressed and taken back with the same name, and keeps the focus", async () => {
    expect(pressed("Like: Ride")).toEqual(["false"]);
    expect(pressed("Save: Ride")).toEqual(["false"]);
    for (const on of [true, false]) {
      const heart = button("Like: Ride")[0];
      await click(heart);
      expect(api.likeFeedPost).toHaveBeenLastCalledWith("one", on);
      expect(pressed("Like: Ride")).toEqual([String(on)]);
      await changed();
      expect(pressed("Like: Ride")).toEqual([String(on)]);
      expect(document.activeElement).toBe(heart);
    }
    expect(pressed("Like: Rust")).toEqual(["false"]);
  });

  it("shows a like set on the phone, also on a post of another device", async () => {
    posts = posts.map((p) => ({ ...p, liked: true }));
    await changed();
    expect(pressed("Like: Ride")).toEqual(["true"]);
    await click(button("Like: Rust")[0]);
    expect(api.likeFeedPost).toHaveBeenLastCalledWith("pc-1:two", false);
    expect(pressed("Like: Rust")).toEqual(["false"]);
  });

  it("goes back when it could not be saved, and says why", async () => {
    let fail!: (e: Error) => void;
    vi.mocked(api.likeFeedPost).mockImplementationOnce(() => new Promise((_, reject) => { fail = reject; }));
    const heart = button("Like: Ride")[0];
    await click(heart);
    expect(pressed("Like: Ride")).toEqual(["true"]);
    await act(async () => fail(new Error("no connection")));
    expect(pressed("Like: Ride")).toEqual(["false"]);
    expect(store.toast).toHaveBeenCalledWith("no connection");
    expect(document.activeElement).toBe(heart);
  });
});

describe("the saved posts", () => {
  it("has the like of the post in the Feed, none for a post that is gone, and names what it removes", async () => {
    store.state.rooms = { posts: [
      { id: "s1", title: "Ride", body: "About Ride", area: "other", ts: "" },
      { id: "s2", title: "Old", body: "No longer in the Feed", area: "other", ts: "" },
    ] };
    await changed();
    expect(pressed("Save: Ride")).toEqual(["true"]);
    await click(Array.from(document.querySelectorAll("button")).find((b) => /Saved posts/.test(b.getAttribute("aria-label") ?? b.textContent ?? ""))!);
    const dialog = document.querySelector('[role="dialog"]')!;
    const inside = button("Like: Ride").find((b) => dialog.contains(b))!;
    await click(inside);
    expect(pressed("Like: Ride")).toEqual(["true", "true"]);
    expect(document.activeElement).toBe(inside);
    expect(button("Like: Old")).toEqual([]);

    store.changeRooms.mockImplementationOnce(async ({ id }) => {
      store.state.rooms = { posts: store.state.rooms.posts.filter((p) => p.id !== id) };
      return "";
    });
    await click(button("Remove: Ride")[0]);
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Old");
  });
});

describe("Delete this post", () => {
  it("goes on to the neighbour", async () => {
    vi.spyOn(api, "deleteFeedPost").mockImplementation(async (id) => { posts = posts.filter((p) => p.id !== id); return { ok: true }; });
    await click(button("About this post: Ride")[0]);
    await click(button("Delete this post")[0]);
    expect(button("Like: Ride")).toEqual([]);
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Rust");
  });
});
