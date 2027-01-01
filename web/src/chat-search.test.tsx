// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Announcer, resetAnnouncements } from "./announce";
import { ChatHits } from "./components/ChatHits";
import { goToMessage } from "./components/Reply";
import { setLocaleSetting } from "./i18n";
import { initial, reducer } from "./store";
import type { ChatSearchResult, TimelineEvent } from "./types";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const searchChats = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => {
  const real = await original<typeof import("./api")>();
  return { ...real, api: { ...real.api, searchChats } };
});
vi.mock("./store", async (original) => ({ ...(await original<typeof import("./store")>()), useStore: () => ({ state: { profile: { name: "Puck" } } }) }));

const found = (more: Partial<ChatSearchResult> = {}): ChatSearchResult => ({ hits: [], locked: 0, silent: [], ...more });
const hit = { thread: "t1", title: "Trip to Kyoto", event: "e7", role: "user", excerpt: "the inn by the river", at: "2026-07-01T10:00:00Z" };
let host: HTMLDivElement;
let root: Root;
const show = async (node: ReactNode) => {
  await act(async () => root.render(<>{node}<Announcer /></>));
  await act(async () => void (await vi.advanceTimersByTimeAsync(400)));
};

beforeEach(() => {
  vi.useFakeTimers();
  setLocaleSetting("en");
  resetAnnouncements();
  searchChats.mockReset();
  Element.prototype.scrollIntoView = () => undefined;
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

it("shows what was said with the chat it was said in, and leads to the message", async () => {
  searchChats.mockResolvedValue(found({ hits: [hit], locked: 2 }));
  const pick = vi.fn();
  await show(<ChatHits query=" river " onPick={pick} />);
  expect(searchChats).toHaveBeenCalledWith("river");
  const row = host.querySelector("button")!;
  expect(row.textContent).toContain("Trip to Kyoto");
  expect(row.textContent).toContain("You: the inn by the river");
  expect(host.textContent).toContain("locked on a phone: 2");
  expect(host.querySelector('[aria-live="polite"]')?.textContent).toContain("Found in the messages of 1 chat.");
  await act(async () => row.click());
  expect(pick).toHaveBeenCalledWith("t1", "e7");
});

it("says why chats were not searched, and does not call a failure an empty result", async () => {
  searchChats.mockResolvedValue(found({ silent: ["Old phone"] }));
  await show(<ChatHits query="river" onPick={() => undefined} />);
  expect(host.textContent).toContain("Old phone has not said yet");
  searchChats.mockRejectedValue(new Error("offline"));
  await show(<ChatHits query="lake" onPick={() => undefined} />);
  expect(host.querySelector('[role="alert"]')?.textContent).toBe("The messages could not be searched.");
  expect(host.querySelector("section")?.textContent).not.toContain("Nothing found");
});

it("asks once for what was typed, not for every letter", async () => {
  searchChats.mockResolvedValue(found());
  for (const words of ["r", "ri", "river"]) await act(async () => root.render(<ChatHits query={words} onPick={() => undefined} />));
  await show(<ChatHits query="river" onPick={() => undefined} />);
  expect(searchChats.mock.calls).toEqual([["river"]]);
});

it("keeps the message a search led to until the chat has gone there", () => {
  const there = reducer(initial, { type: "activeThread", thread: "t1", event: "e7" });
  expect(there.jump).toEqual({ thread: "t1", event: "e7" });
  expect(reducer(there, { type: "landed" }).jump).toBeNull();
  expect(reducer(there, { type: "activeThread", thread: "main" }).jump).toBeNull();
});

it("goes to the heading of the answer a message is a part of", async () => {
  await show(<h3 id="message-a1" tabIndex={-1}>Puck, 10:00</h3>);
  goToMessage([{ id: "a1" }, { id: "a2" }] as TimelineEvent[], "a2");
  expect(document.activeElement?.id).toBe("message-a1");
});
