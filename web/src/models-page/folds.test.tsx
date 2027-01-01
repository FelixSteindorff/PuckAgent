// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ModelsPage, type Look, type PageView, type TaskView, type Usage } from "./page";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
const none = { provider: "", model: "" };
const task = (id: TaskView["id"], needs: TaskView["needs"], over: Partial<TaskView> = {}): TaskView => ({
  id, needs, source: "p", provider: "Box", model: `${id}-model`, state: "ok", code: "", detail: "", fit: "yes", automatic: none, standin: null, standin_answers: false, ...over,
});
const view = (over: Partial<PageView> = {}): PageView => ({
  on: true,
  providers: [{ id: "p", kind: "address", label: "Box", address: "http://192.168.7.9:11434/v1", place: "home", key: "none", tasks: ["chat"], keep: "", check: null, models: [{ id: "a", for: { talk: "yes", stand: "yes" } }] }],
  tasks: [
    task("chat", "talk"), task("background", "talk"), task("standin", "stand"), task("recall", "recall"), task("image", "image"), task("video", "video", { state: "none", model: "" }),
    task("hands", "see"), task("review", "talk"), task("listen", "hear", { state: "none", model: "", source: "" }), task("speak", "voice"),
  ],
  vendors: [],
  signin: { pending: false, url: "", paste: false, error: "" },
  recall: { state: "idle", done: 0, total: 0, indexed: 0, memories: 0 },
  scan: { state: "idle", range: "", own: [], container: false, done: 0, total: 0, alive: 0, found: [] },
  chat: null,
  ...over,
});
const look = new Proxy({}, { get: () => ({}) }) as Look;
let host: HTMLDivElement;
let root: Root;
let now: PageView;
const button = (text: string) => Array.from(host.querySelectorAll("button")).find((b) => b.textContent === text)!;
const headings = () => Array.from(host.querySelectorAll("h2")).map((e) => e.textContent);
const show = async (next: PageView) => {
  now = next;
  await act(async () => root.render(<ModelsPage lang="en" look={look} level={2} ask={async () => now} why={String} />));
};
beforeEach(() => {
  vi.useFakeTimers();
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

it("starts with chat and background, then folded groups, then the providers", async () => {
  await show(view());
  expect(headings(), "no usage from a server from before").toEqual(["Chat and background", "Speech", "More abilities", "Advanced", "Providers"]);
  expect(host.querySelectorAll("select[id*=task]").length).toBe(2);
  expect(host.textContent).toContain("Recognise speech: Off, Read aloud: speak-model");
  const levels = Array.from(host.querySelectorAll("h1,h2,h3,h4")).map((e) => Number(e.tagName[1]));
  levels.forEach((level, i) => expect(level - (levels[i - 1] ?? 1)).toBeLessThanOrEqual(1));
});

it("has the model for calls with speech, as in the chat until one is chosen", async () => {
  await show(view({ tasks: [task("chat", "talk"), task("speak", "voice"), task("call", "talk", { source: "", model: "a", automatic: { provider: "Box", model: "a" } })] }));
  expect(host.textContent).toContain("Talking on a call: a");
  await act(async () => button("Speech").click());
  const select = host.querySelector<HTMLSelectElement>("select[id*=task-call]")!;
  expect(Array.from(select.options).map((o) => o.text)).toEqual(["As in the chat: a (Box)", "a (Box)"]);
  expect(select.value).toBe("");
});

it("says whether a group is open, and keeps the focus on its button", async () => {
  await show(view());
  const advanced = button("Advanced");
  expect(advanced.closest("h2")).not.toBeNull();
  expect(advanced.getAttribute("aria-expanded")).toBe("false");
  const inside = document.getElementById(advanced.getAttribute("aria-controls")!)!;
  expect(inside.hidden).toBe(true);
  advanced.focus();
  await act(async () => advanced.click());
  expect(advanced.getAttribute("aria-expanded")).toBe("true");
  expect(inside.hidden).toBe(false);
  expect(Array.from(inside.querySelectorAll("h3")).map((e) => e.textContent)).toEqual(["Stand-in model", "Memory search", "Second look at actions"]);
  expect(document.activeElement).toBe(advanced);
});

it("says above what is wrong in a folded group, and leads there", async () => {
  const tasks = view().tasks.map((t) => (t.id === "speak" ? { ...t, state: "failed" as const, code: "unreachable" } : t.id === "recall" ? { ...t, state: "untried" as const, unlisted: true } : t));
  await show(view({ tasks }));
  expect(headings()[0]).toBe("Needs attention");
  expect(host.textContent).toContain("Read aloud: speak-model from Box does not answer.");
  expect(host.textContent).toContain("list does not name this model");
  await act(async () => button("Show Read aloud").click());
  await act(async () => void vi.advanceTimersByTime(1));
  expect(button("Speech").getAttribute("aria-expanded")).toBe("true");
  expect((document.activeElement as HTMLElement).id).toContain("task-speak-model");
});

it("tells once of new models, when the lists were read", async () => {
  await show(view({ reading: true }));
  const status = host.querySelector('[role="status"]')!;
  expect(status.textContent).toBe("");
  now = view();
  now.providers[0].models.push({ id: "b", for: { talk: "yes" } }, { id: "c", for: { talk: "yes" } });
  await act(async () => void vi.advanceTimersByTime(1300));
  expect(status.textContent).toBe("New models to choose from: 2.");
});

it("has one switch for a model at home, a named checkbox outside the folds", async () => {
  const held = { provider: "Gate", model: "far" };
  await show(view({ standin_internet: false, tasks: [task("chat", "talk", { standin_held: held }), task("background", "talk")] }));
  const box = host.querySelector<HTMLInputElement>("input[type=checkbox]")!;
  expect(box.labels?.[0]?.textContent?.trim()).toBe("When a model at home does not answer, one on the internet may step in.");
  expect(document.getElementById(box.getAttribute("aria-describedby")!)?.textContent).toContain("Off:");
  expect(box.checked).toBe(false);
  expect(host.textContent).toContain("nobody steps in: far from Gate is on the internet");
  now = view({ standin_internet: true });
  await act(async () => box.click());
  expect(host.querySelector<HTMLInputElement>("input[type=checkbox]")!.checked).toBe(true);
  // a server from before does not have it
  await act(async () => root.unmount());
  root = createRoot(host);
  await show(view());
  expect(host.querySelector("input[type=checkbox]")).toBeNull();
});

const usage = (over: Partial<Usage> = {}): Usage => ({ calls: 12, in: 1234567, out: 800, cached_percent: 91, first_word_s: 1.4, total_s: 3, retries: 0, errors: {}, instead: {}, ...over });

it("says at the end what the models were asked, in sentences", async () => {
  const row = { ...usage({ calls: 1, retries: 2, errors: { busy: 2, later: 1 }, instead: { small: 1 } }), model: "big", kind: "chat" };
  await show(view({ usage: { today: { all: usage(), each: [row, { ...usage(), model: "unknown", kind: "feed" }] } } }));
  expect(headings().slice(-1)).toEqual(["Usage"]);
  expect(host.textContent).toContain("Today: All together: 12 answers. 1,230,000 tokens read, 800 written. 91 percent of what was read came from the cache.");
  expect(host.textContent).not.toContain("The last seven days");
  await act(async () => button("Usage").click());
  const spans = Array.from(host.querySelectorAll("h3")).map((e) => e.textContent).slice(-2);
  expect(spans).toEqual(["Today", "The last seven days"]);
  const rows = Array.from(host.querySelectorAll("li")).map((e) => e.textContent).slice(-4);
  expect(rows[1]).toMatch(/^big, Chat: 1 answer\..*Stepped in for small: 1\. Asked again after a failed try: 2\. No answer: 3 \(too busy 2, another reason 1\)\.$/);
  expect(rows[2]).toContain("a model without a name, Feed: 12 answers.");
  expect(rows[3]).toBe("No model was asked.");
});
