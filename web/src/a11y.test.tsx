// @vitest-environment jsdom
import { act, useRef, useState, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { announce, Announcer, resetAnnouncements } from "./announce";
import { ApprovalCard, ToolChip } from "./components/Cards";
import { ChatsDrawer } from "./components/ChatsDrawer";
import { LiveNews } from "./components/LiveNews";
import { LoadError } from "./components/LoadError";
import { Sheet } from "./components/Sheet";
import { usePageFocus } from "./components/usePageFocus";
import { setLocaleSetting } from "./i18n";
import { Composer, ThreadList } from "./screens/ChatScreen";
import type { ApprovalEvent, SkillsData, ToolEvent } from "./types";

// What a keyboard and a screen reader get: where the focus is, what things are called, and
// what is said without the focus moving.

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const chat = (id: string, title: string, busy = false) => ({ id, title, events: 3, updated_at: "2026-07-01T10:00:00Z", busy, queued: 0 });
const base = () => ({
  loaded: true,
  connected: true,
  gone: false,
  lite: false,
  drawer: false,
  tab: "chat",
  activeThread: "main",
  threads: [chat("main", "Main chat"), chat("t1", "Trip to Kyoto", true), chat("t2", "Taxes")],
  events: {} as Record<string, unknown[]>,
  holds: [] as unknown[],
  pendingApprovals: [] as unknown[],
  unsent: [] as unknown[],
  profile: { name: "Puck" },
  draft: null,
  draftFiles: null,
  settings: { skills: { enabled: true } },
  hub: null as unknown,
  skillsVersion: 0,
});
const store = vi.hoisted(() => ({
  state: {} as Record<string, unknown>,
  dispatch: () => undefined,
  draft: () => undefined,
  draftFiles: () => undefined,
  toast: () => undefined,
  setDrawer: () => undefined,
  setTab: () => undefined,
  openThread: () => undefined,
}));
vi.mock("./store", () => ({ useStore: () => store, waitingCount: () => 0 }));
const deleteThread = vi.hoisted(() => vi.fn(async () => ({ ok: true })));
const skills = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => {
  const real = await original<typeof import("./api")>();
  return { ...real, api: { ...real.api, deleteThread, skills } };
});

let host: HTMLDivElement;
let root: Root;
const show = (node: ReactNode) => act(async () => root.render(<>{node}<Announcer /></>));
const said = () => Array.from(host.querySelectorAll('[aria-live="polite"][aria-relevant] p')).map((p) => p.textContent);
const button = (name: string) => Array.from(host.querySelectorAll("button")).find((b) => (b.getAttribute("aria-label") ?? b.textContent) === name)!;
const press = (el: Element, key: string, more: KeyboardEventInit = {}) => {
  const e = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...more });
  act(() => void el.dispatchEvent(e));
  return e;
};
const type = (el: HTMLTextAreaElement, text: string) =>
  act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(el, text);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });

beforeEach(() => {
  setLocaleSetting("en");
  resetAnnouncements();
  store.state = base();
  skills.mockResolvedValue({ skills: [] });
  Element.prototype.scrollIntoView = () => undefined;
  // jsdom lays nothing out: every element counts as drawn
  Object.defineProperty(HTMLElement.prototype, "offsetParent", { configurable: true, get: () => document.body });
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const approval = (more: Partial<ApprovalEvent> = {}) =>
  ({ type: "approval", id: "a1", ts: "2026-07-01T10:00:00Z", thread: "main", tool: "shell", summary: "Run git push", status: "pending", risk: "moderate", args: {}, warnings: [], reasons: [], grant_options: ["once", "conversation"], ...more }) as ApprovalEvent;

describe("announcements", () => {
  it("reads each message once, two at a time, and forgets them", async () => {
    vi.useFakeTimers();
    await show(null);
    act(() => {
      announce("One");
      announce("Two");
      announce("Two");
    });
    expect(said()).toEqual(["One", "Two"]);
    act(() => vi.advanceTimersByTime(10_000));
    expect(said()).toEqual([]);
  });

  it("tells of a new approval without taking the focus from the message being written", async () => {
    await show(<><LiveNews /><textarea /></>);
    host.querySelector("textarea")!.focus();
    store.state = { ...store.state, pendingApprovals: [approval()] };
    await show(<><LiveNews /><textarea /></>);
    expect(said()).toEqual(["Approval needed: Run git push"]);
    expect(document.activeElement).toBe(host.querySelector("textarea"));
    // the same card again, after a reconnect, is no news; one in another chat names the chat
    store.state = { ...store.state, pendingApprovals: [approval(), approval({ id: "a2", thread: "t1", summary: "Send a mail" })] };
    await show(<><LiveNews /><textarea /></>);
    expect(said()).toEqual(["Approval needed: Run git push", "Approval needed: Send a mail (Trip to Kyoto)"]);
  });

  it("says a lost connection once, not a short drop, and says when it is back", async () => {
    vi.useFakeTimers();
    await show(<LiveNews />);
    const connected = async (on: boolean, ms: number) => {
      store.state = { ...store.state, connected: on };
      await show(<LiveNews />);
      act(() => vi.advanceTimersByTime(ms));
    };
    await connected(false, 500);
    await connected(true, 100);
    expect(said()).toEqual([]);
    await connected(false, 2500);
    await connected(false, 3000);
    expect(said()).toEqual(["Reconnecting to your Puck…"]);
    await connected(true, 100);
    expect(said()).toEqual(["Reconnecting to your Puck…", "Connected again."]);
  });

  it("says once that lists could not load", async () => {
    await show(<><LoadError message="Cannot reach your Puck right now." onRetry={() => undefined} /><LoadError message="Cannot reach your Puck right now." onRetry={() => undefined} /></>);
    expect(said()).toEqual(["Cannot reach your Puck right now."]);
  });
});

describe("an approval", () => {
  it("shows a mail with every word in place of the arguments, which are cut", async () => {
    const mail = { to: ["anna@example.com"], cc: [], bcc: [], sender: "", account: "", subject: "Friday", attached: ["/home/me/map.png"], answers: "", before: true, adds: false, rest: { send_at: "2027-01-01", "Text of the mail": "second" }, text: "word ".repeat(200) + "end" };
    await show(<ApprovalCard event={approval({ tool: "send_email", args: { body: "word… [+600 chars]" }, mail })} onDecide={() => undefined} />);
    const text = document.body.textContent ?? "";
    for (const words of ["anna@example.com", "Friday", "/home/me/map.png", "word end", "send_at", "2027-01-01", "second", "An answer to an earlier mail."]) expect(text).toContain(words);
    expect(text).not.toContain("chars]");
  });

  it("shows a message with who gets it, by what and every word", async () => {
    const message = { to: ["Anna Berg"], via: "Signal", service: "messenger", text: "word ".repeat(200) + "end", again: true, adds: false, rest: { expires: "3600" } };
    await show(<ApprovalCard event={approval({ tool: "messenger__send_message", args: { recipient_id: "0f3a", text: "word… [+600 chars]" }, message })} onDecide={() => undefined} />);
    const text = document.body.textContent ?? "";
    for (const words of ["Anna Berg", "Signal", "word end", "expires", "3600", "arrive twice"]) expect(text).toContain(words);
    expect(text).not.toContain("0f3a");
  });

  it("gives the focus to the outcome once it is answered", async () => {
    await show(<ApprovalCard event={approval()} onDecide={() => undefined} />);
    button("Yes").focus();
    await act(async () => button("Yes").click());
    await show(<ApprovalCard event={approval({ status: "approved" })} onDecide={() => undefined} />);
    expect(document.activeElement?.textContent).toContain("Approved");
  });

  it("gives the focus back to the button when the answer did not get through", async () => {
    let fail = () => undefined as void;
    await show(<ApprovalCard event={approval()} onDecide={() => new Promise<void>((done) => (fail = done))} />);
    const allow = button("Yes");
    allow.focus();
    await act(async () => allow.click());
    allow.blur(); // what a browser does with a button that is switched off
    await act(async () => fail());
    expect(document.activeElement).toBe(allow);
  });

  it("leaves somebody who writes where they are when it is answered elsewhere", async () => {
    const view = (status: "pending" | "approved") => <><ApprovalCard event={approval({ status })} onDecide={() => undefined} /><textarea /></>;
    await show(view("pending"));
    button("Yes").focus();
    host.querySelector("textarea")!.focus();
    await show(view("approved"));
    expect(document.activeElement).toBe(host.querySelector("textarea"));
  });
});

describe("suggestions while writing", () => {
  const field = () => host.querySelector("textarea")!;
  const chosen = () => document.getElementById(field().getAttribute("aria-activedescendant") ?? "none")?.textContent;
  const onSend = vi.fn(async () => undefined);
  beforeEach(async () => {
    onSend.mockClear();
    skills.mockResolvedValue({ skills: [{ name: "plan", description: "Plans", enabled: true }, { name: "post", description: "Posts", enabled: true }] } as unknown as SkillsData);
    await show(<Composer name="Puck" busy={false} waiting={false} onSend={onSend} />);
    field().focus();
    await type(field(), "/p");
  });

  it("reaches every one with the arrow keys and takes it with Enter", async () => {
    expect(said()).toEqual(["2 suggestions. Choose with the arrow keys, take one with Enter."]);
    expect(chosen()).toBeUndefined();
    press(field(), "ArrowDown");
    expect(chosen()).toBe("/planPlans");
    press(field(), "ArrowDown");
    expect(chosen()).toBe("/postPosts");
    press(field(), "ArrowDown");
    press(field(), "ArrowUp");
    expect(host.querySelector('[aria-selected="true"]')?.textContent).toBe("/postPosts");
    press(field(), "Enter");
    expect(field().value).toBe("/post ");
    expect(onSend).not.toHaveBeenCalled();
  });

  it("lets Tab and Shift+Tab leave the field", () => {
    expect(press(field(), "Tab").defaultPrevented).toBe(false);
    expect(press(field(), "Tab", { shiftKey: true }).defaultPrevented).toBe(false);
    expect(field().value).toBe("/p");
  });

  it("goes away with Escape, and Enter sends what was typed", async () => {
    press(field(), "Escape");
    expect(host.querySelector('[role="listbox"]')).toBeNull();
    await act(async () => void press(field(), "Enter"));
    expect(onSend).toHaveBeenCalledWith("/p", []);
  });
});

describe("a change of page", () => {
  function Pages({ page, children }: { page: string; children: ReactNode }) {
    const main = useRef<HTMLElement>(null);
    usePageFocus(main, page, true);
    return <><button type="button">Tab</button><main ref={main}>{children}</main></>;
  }

  it("goes to the heading, also when the page arrives later, and leaves the first page alone", async () => {
    await show(<Pages page="chat"><h1>Chat</h1></Pages>);
    expect(document.activeElement).toBe(document.body);
    button("Tab").focus();
    await show(<Pages page="feed"><p>Loading</p></Pages>);
    expect(document.activeElement).toBe(button("Tab"));
    await show(<Pages page="feed"><h1>Feed</h1></Pages>);
    expect(document.activeElement?.textContent).toBe("Feed");
  });

  it("leaves the cursor in a field the page put it in", async () => {
    await show(<Pages page="feed"><h1>Feed</h1></Pages>);
    await show(<Pages page="chat"><h1>Chat</h1><textarea key="t" autoFocus /></Pages>);
    expect(document.activeElement).toBe(host.querySelector("textarea"));
  });
});

describe("the list of chats", () => {
  it("names the chat on Clear and Delete, marks the open one and tells of the running one", async () => {
    await show(<ThreadList threads={store.state.threads as never} active="t1" onPick={() => undefined} />);
    expect(button("Delete “Taxes”")).toBeDefined();
    expect(button("Clear “Main chat”")).toBeDefined();
    const current = host.querySelectorAll('[aria-current="true"]');
    expect(current).toHaveLength(1);
    expect(current[0].textContent).toContain("Trip to Kyoto");
    expect(current[0].textContent).toContain("Running now");
  });

  it("asks by name, and goes on to the neighbour once the chat is gone", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(true);
    const all = store.state.threads as Array<{ id: string }>;
    await show(<ThreadList threads={all as never} active="main" onPick={() => undefined} />);
    button("Delete “Trip to Kyoto”").focus();
    await act(async () => button("Delete “Trip to Kyoto”").click());
    expect(ask).toHaveBeenCalledWith("Delete “Trip to Kyoto” and its history?");
    await show(<ThreadList threads={all.filter((c) => c.id !== "t1") as never} active="main" onPick={() => undefined} />);
    expect(document.activeElement?.textContent).toContain("Taxes");
  });

  it("does the same in the drawer, with the question in place of the row", async () => {
    store.state = { ...store.state, drawer: true, activeThread: "t2" };
    await show(<ChatsDrawer />);
    expect(host.querySelector('[aria-current="true"]')?.textContent).toContain("Taxes");
    const bin = button("Delete “Trip to Kyoto”");
    bin.focus();
    await act(async () => bin.click());
    const keep = document.activeElement as HTMLElement;
    expect(keep.textContent).toBe("Keep");
    expect(document.getElementById(keep.getAttribute("aria-describedby")!)?.textContent).toBe("Delete “Trip to Kyoto” and its history?");
    await act(async () => keep.click());
    expect(document.activeElement).toBe(button("Delete “Trip to Kyoto”"));
  });
});

describe("dialogs", () => {
  function Two() {
    const [lower, setLower] = useState(true);
    const [upper, setUpper] = useState(true);
    return (
      <>
        <Sheet open={lower} onClose={() => setLower(false)} label="Activity"><button type="button">Below</button></Sheet>
        <Sheet open={upper} onClose={() => setUpper(false)} title="Share"><button type="button">One</button><button type="button">Two</button></Sheet>
      </>
    );
  }

  it("closes the topmost only with Escape, and has a name with or without a title", async () => {
    await show(<Two />);
    const [lower, upper] = Array.from(host.querySelectorAll('[role="dialog"]'));
    expect(lower.getAttribute("aria-label")).toBe("Activity");
    expect(document.getElementById(upper.getAttribute("aria-labelledby")!)?.textContent).toBe("Share");
    await act(async () => void document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })));
    expect(host.querySelectorAll('[role="dialog"]')).toHaveLength(1);
    await act(async () => void document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })));
    expect(host.querySelectorAll('[role="dialog"]')).toHaveLength(0);
  });

  it("lets Tab walk in the upper one", async () => {
    await show(<Two />);
    button("One").focus();
    expect(press(button("One"), "Tab").defaultPrevented).toBe(false);
    button("Two").focus();
    press(button("Two"), "Tab");
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Close");
    expect(host.querySelectorAll('[role="dialog"]')[1].contains(document.activeElement)).toBe(true);
  });
});

describe("a step", () => {
  it.each([["running", "Running now"], ["ok", "Done"], ["error", "Did not work"], ["blocked", "Refused"]])("says how it went: %s", async (status, words) => {
    await show(<ToolChip event={{ type: "tool", id: "s", ts: "", thread: "main", tool: "shell", title: "git status", status, args: {}, output: "clean" } as unknown as ToolEvent} />);
    const step = host.querySelector("button")!;
    expect(step.textContent).toBe(`git status${words}`);
    await act(async () => step.click());
    // the output is beside the button and can be read line by line
    expect(step.textContent).not.toContain("clean");
    expect(host.querySelector("pre")?.textContent).toBe("clean");
  });
});
