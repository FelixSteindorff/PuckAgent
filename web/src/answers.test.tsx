// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RequestError } from "./api";
import { chatHeadings } from "./chat-headings";
import { Answers } from "./components/Answers";
import { LiveNews } from "./components/LiveNews";
import { forgetWritten } from "./drafts";
import { setLocaleSetting } from "./i18n";
import { Outbox, readUnsent } from "./outbox";
import type { AssistantEvent, TimelineEvent } from "./types";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const store = vi.hoisted(() => ({ state: {} as Record<string, unknown>, answer: vi.fn() }));
vi.mock("./store", () => ({ useStore: () => store }));
const announce = vi.hoisted(() => vi.fn());
vi.mock("./announce", () => ({ announce }));

const asked = (open = true, options = ["Kyoto", "Osaka"]) =>
  ({ id: "q1", type: "assistant", ts: "2026-12-31T10:00:00Z", thread: "main", text: "Where to?\n\n1. Kyoto\n2. Osaka", ask: { text: "Where to?", options, open } }) as unknown as AssistantEvent;

let host: HTMLDivElement;
let root: Root;
const show = (node: ReactNode) => act(async () => root.render(node));
const names = () => Array.from(host.querySelectorAll("button")).map((b) => b.textContent);
const answers = (open = true) => <><Answers event={asked(open)} thread="main" /><textarea /></>;

beforeEach(() => {
  setLocaleSetting("en");
  store.answer.mockReset();
  announce.mockReset();
  store.state = { loaded: true, connected: true, unsent: [], threads: [{ id: "main" }], events: { main: [] }, activeThread: "main", tab: "chat", pendingApprovals: [], holds: [], profile: { name: "Puck" } };
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  forgetWritten();
});

describe("a question with answers to tap", () => {
  it("has a button for every answer, and the focus stays where it is", async () => {
    await show(<textarea />);
    host.querySelector("textarea")!.focus();
    await show(answers());
    expect(names()).toEqual(["Kyoto", "Osaka"]);
    expect(document.activeElement?.closest("[role=group]")).toBeNull();
  });

  it("sends the tapped one, and the buttons are gone while it is on its way", async () => {
    await show(answers());
    const osaka = host.querySelectorAll("button")[1];
    osaka.focus();
    await act(async () => osaka.click());
    expect(store.answer).toHaveBeenCalledWith("main", { id: "q1", n: 1 }, "Osaka");
    store.state = { ...store.state, unsent: [{ mid: "m", thread: "main", text: "Osaka", files: [] }] };
    await show(answers());
    expect(names()).toEqual([]);
    expect(document.activeElement?.textContent).toBe("Your answer: Osaka");
  });

  it("leaves somebody who is writing where they are when another device answers", async () => {
    await show(answers());
    const field = host.querySelector("textarea")!;
    field.focus();
    await show(answers(false));
    expect(names()).toEqual([]);
    expect(document.activeElement).toBe(field);
  });

  it("shows nothing under one that was settled before", async () => {
    await show(<Answers event={asked(false)} thread="main" />);
    expect(host.textContent).toBe("");
  });

  it("is headed as a question only while it is open", () => {
    expect(chatHeadings([asked() as TimelineEvent]).get("q1")).toBe("question");
    expect(chatHeadings([asked(false) as TimelineEvent]).get("q1")).toBe("agent");
  });

  it("is read out when it comes, with its answers", async () => {
    await show(<LiveNews />);
    store.state = { ...store.state, events: { main: [asked()] } };
    await show(<LiveNews />);
    expect(announce).toHaveBeenCalledWith("Puck asks: Where to? Answers to tap: Kyoto, Osaka");
  });
});

describe("a tapped answer that comes too late", () => {
  it("is off the list and said to be late, not kept as a message that failed", async () => {
    const late = vi.fn();
    const failed = vi.fn();
    const box = new Outbox({
      post: async () => { throw new RequestError("this question is not open any more", 409); },
      ask: async () => ({ state: "unknown", event: null }),
      onChange: () => undefined, onSent: () => undefined, onWaiting: () => undefined, onAuthError: () => undefined, onFailed: failed, onLate: late,
    });
    box.add({ thread: "main", text: "Osaka", files: [], language: "en", via: "", choice: { id: "q1", n: 1 } });
    await vi.waitFor(() => expect(late).toHaveBeenCalledOnce());
    expect(readUnsent()).toEqual([]);
    expect(failed).not.toHaveBeenCalled();
    box.close();
  });
});
