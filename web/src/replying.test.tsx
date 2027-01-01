// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ReplyButton, ReplyLine } from "./components/Reply";
import { UnsentMessages } from "./components/Unsent";
import { forgetWritten } from "./drafts";
import { setLocaleSetting } from "./i18n";
import { REPLY_KEY, setReply, takeReply, toPost } from "./replying";
import { Composer } from "./screens/ChatScreen";
import type { TimelineEvent } from "./types";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const store = vi.hoisted(() => ({ state: {} as Record<string, unknown>, draft: vi.fn(), draftFiles: vi.fn(), toast: vi.fn(), retryUnsent: vi.fn(), dropUnsent: vi.fn() }));
vi.mock("./store", () => ({ useStore: () => store }));
vi.mock("./api", async (original) => {
  const real = await original<typeof import("./api")>();
  return { ...real, api: { ...real.api, skills: async () => ({ skills: [] }) } };
});
const announce = vi.hoisted(() => vi.fn());
vi.mock("./announce", async (original) => ({ ...(await original<typeof import("./announce")>()), announce }));

const answer = { id: "a1", type: "assistant", ts: "2026-12-31T10:00:00Z", text: "The train leaves\n\nat nine.", mid: "m-a" } as unknown as TimelineEvent;
const mine = { id: "u1", type: "user", ts: "2026-12-31T09:00:00Z", text: "When?", mid: "m-u" } as unknown as TimelineEvent;
const post = { id: "p1", title: "A new bakery", body: "It opened." };

let host: HTMLDivElement;
let root: Root;
const show = (node: ReactNode) => act(async () => root.render(node));
const button = (name: string) => Array.from(host.querySelectorAll("button")).find((b) => (b.getAttribute("aria-label") ?? b.textContent!.trim()) === name)!;
const click = (name: string) => act(async () => button(name).click());
const field = () => host.querySelector("textarea")!;
const press = (key: string) => act(async () => void field().dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true })));
const described = () => document.getElementById(field().getAttribute("aria-describedby") ?? "")?.textContent;
const composer = (onSend: (...a: unknown[]) => Promise<void>, thread = "main") => (
  <Composer key={thread} name="Puck" thread={thread} drafts={new Map([[thread, "And back?"]])} busy={false} waiting={false} onSend={onSend} />
);

beforeEach(() => {
  setLocaleSetting("en");
  announce.mockReset();
  store.state = { threads: [{ id: "main" }, { id: "t1" }], events: { main: [mine, answer] }, activeThread: "main", unsent: [], draft: null, draftFiles: null, hub: null, profile: { name: "Puck" }, settings: { skills: { enabled: false } } };
  [store.draft, store.draftFiles, store.dropUnsent].forEach((f) => f.mockReset());
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  forgetWritten();
});

describe("answering a message", () => {
  it("is a button that belongs to the message's heading, and the field says what is answered", async () => {
    await show(<><h3 id="message-a1">Puck, 10:00</h3><ReplyButton event={answer} thread="main" />{composer(async () => undefined)}</>);
    expect(button("Reply").getAttribute("aria-describedby")).toBe("message-a1");
    expect(described()).toBeUndefined();
    await click("Reply");
    expect(described()).toBe("Reply to Puck: “The train leaves at nine.”");
  });

  it("goes with the one message that is sent, and with no other", async () => {
    setReply("main", { kind: "message", id: "m-u", by: "user", text: "When?" });
    const onSend = vi.fn(async () => undefined);
    await show(composer(onSend));
    expect(described()).toBe("Reply to your message “When?”");
    await click("Send");
    expect(onSend).toHaveBeenCalledWith("And back?", [], { kind: "message", id: "m-u", by: "user", text: "When?" });
    expect(described()).toBeUndefined();
    expect(takeReply("main")).toBeUndefined();
  });

  it("is back with the words when the message could not be taken", async () => {
    setReply("main", toPost(post));
    await show(composer(async () => { throw new Error("no"); }));
    await click("Send");
    expect(field().value).toBe("And back?");
    expect(described()).toBe("Reply to the post “A new bakery”");
  });

  it("is given up with Escape or the button; the text stays", async () => {
    await show(composer(async () => undefined));
    await act(async () => setReply("main", toPost(post)));
    await press("Escape");
    expect(described()).toBeUndefined();
    expect(field().value).toBe("And back?");
    expect(announce).toHaveBeenCalledWith("No longer a reply. Your text is still there.");
    await act(async () => setReply("main", toPost(post)));
    await click("Do not send as a reply");
    expect(described()).toBeUndefined();
    expect(document.activeElement).toBe(field());
    expect(field().value).toBe("And back?");
  });

  it("belongs to its own chat, and signing out forgets it", async () => {
    setReply("main", toPost(post));
    await show(composer(async () => undefined, "t1"));
    expect(described()).toBeUndefined();
    expect(localStorage.getItem(REPLY_KEY)).toContain("p1");
    forgetWritten();
    expect(localStorage.getItem(REPLY_KEY)).toBeNull();
    expect(takeReply("main")).toBeUndefined();
  });
});

describe("a message that answered something", () => {
  it("says so and leads to what it answered", async () => {
    await show(<><h3 id="message-a1" tabIndex={-1}>Puck, 10:00</h3><ReplyLine about={{ kind: "message", id: "m-a", by: "puck", text: "The train leaves at nine." }} /></>);
    Element.prototype.scrollIntoView = vi.fn();
    await click("Reply to Puck: “The train leaves at nine.”");
    expect(document.activeElement!.id).toBe("message-a1");
  });

  it("is plain text when that is not on the page", async () => {
    await show(<ReplyLine about={{ kind: "message", id: "gone", by: "puck", text: "Older" }} />);
    expect(host.querySelector("button")).toBeNull();
    expect(host.textContent).toBe("Reply to Puck: “Older”");
  });

  it("gives the reference back with the words when it was refused", async () => {
    store.state.unsent = [{ mid: "m1", thread: "main", text: "Tell me more", files: [], language: "en", via: "", at: Date.now(), failed: "status 400", reply_to: toPost(post) }];
    await show(<UnsentMessages thread="main" />);
    expect(host.textContent).toContain("Reply to the post “A new bakery”");
    await click("Back to the message field");
    expect(takeReply("main")).toEqual(toPost(post));
  });
});
