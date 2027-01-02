import { act, create, type ReactTestRenderer } from "react-test-renderer";
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { RequestError } from "../api";
import { setLocaleSetting } from "../i18n";
import de from "../i18n/de";
import type { TaskRow } from "../types";
import { IdeasScreen, someOf } from "./IdeasScreen";
import { NowView } from "./TasksScreen";

const row = (over: Partial<TaskRow>): TaskRow => ({
  id: "x", kind: "chat", title: "Title", detail: "", goal_id: "", goal: "", at: "2026-10-14T08:00:00Z", state: "running", thread: "main", thread_title: "Main chat", event: "", ...over,
});
const store = vi.hoisted(() => ({
  state: { rooms: null as unknown }, changeRooms: vi.fn(async (_: unknown) => ""), openThread: vi.fn(), openGoal: vi.fn(), setTab: vi.fn(), toast: vi.fn(),
}));
vi.mock("../store", () => ({ useStore: () => store, waitingCount: () => 0 }));
vi.mock("../components/TabHeader", () => ({ TabHeader: () => null }));

const none = { waiting: [], running: [], planned: [], done: [] };
let screen: ReactTestRenderer;
const mount = (el: JSX.Element) => act(async () => { screen = create(el); });
const press = (label: string) => act(async () => { screen.root.findByProps({ "aria-label": label }).props.onClick(); });
beforeEach(() => {
  setLocaleSetting("en");
  for (const f of [store.changeRooms, store.openThread, store.openGoal, store.setTab, store.toast]) f.mockClear();
});
afterEach(() => act(() => screen?.unmount()));

describe("Tasks, now", () => {
  it("keeps the order, leaves out what is empty and names the goal of a step", async () => {
    store.state.rooms = { tasks: { ...none, done: [row({ id: "d", state: "done" })], waiting: [row({ id: "a", kind: "approval", title: "Send the mail", state: "waiting" })], planned: [row({ id: "g", kind: "step", title: "Buy shoes", goal: "Run 10k", goal_id: "g1", state: "planned", thread: "" })] } };
    await mount(<NowView />);
    expect(screen.root.findAllByType("section").map((s) => s.props["aria-labelledby"])).toEqual(["tasks-waiting", "tasks-planned", "tasks-done"]);
    expect(JSON.stringify(screen.toJSON())).toContain("For the goal “Run 10k”");
  });

  it("answers an approval once, here", async () => {
    store.state.rooms = { tasks: { ...none, waiting: [row({ id: "a", kind: "approval", title: "Send the mail", state: "waiting", thread: "t2" })] } };
    await mount(<NowView />);
    await press("No: Send the mail");
    expect(store.changeRooms).toHaveBeenCalledWith({ op: "approval_decide", id: "a", approved: false });
    await press("Open in chat: Send the mail");
    expect(store.openThread).toHaveBeenCalledWith("t2");
  });

  it("leads to the question itself, and says what comes after it", async () => {
    store.state.rooms = { tasks: { ...none, waiting: [row({ id: "q", kind: "question", title: "Where to?", state: "waiting", thread: "t2", event: "q" })], planned: [row({ id: "g", kind: "step", title: "Buy shoes", goal_id: "g1", state: "queued", asks: true })] } };
    await mount(<NowView />);
    await press("Answer in the chat: Where to?");
    expect(store.openThread).toHaveBeenCalledWith("t2", "q");
    expect(JSON.stringify(screen.toJSON())).toContain("Has a question, after the one that is open");
  });

  it("stops the run of its card, and says when that one is over", async () => {
    store.state.rooms = { tasks: { ...none, running: [row({ thread: "t2" })] } };
    await mount(<NowView />);
    store.changeRooms.mockRejectedValueOnce(new RequestError("This task is already over.", 410));
    await press("Stop: Title");
    expect(store.changeRooms).toHaveBeenCalledWith({ op: "task_stop", thread: "t2", at: "2026-10-14T08:00:00Z" });
    expect(store.toast.mock.calls).toEqual([["This task is already over."]]);
    expect(de["This task is already over."]).toBe("Diese Aufgabe ist schon vorbei.");
  });

  it("offers no Stop for work another device does", async () => {
    store.state.rooms = { tasks: { ...none, running: [row({ state: "elsewhere", detail: "Laptop" })] } };
    await mount(<NowView />);
    expect(screen.root.findAllByProps({ "aria-label": "Stop: Title" })).toHaveLength(0);
    expect(JSON.stringify(screen.toJSON())).toContain("On Laptop");
  });
});

describe("Ideas", () => {
  const idea = { id: "idea_1", title: "Plan the trip", detail: "", prompt: "p", kind: "goal", area: "planning" };
  it("shows the server's proposals and turns one down", async () => {
    store.state.rooms = { ideas: { generated_at: null, source: "model", busy: false, ideas: [idea], answered: [] } };
    await mount(<IdeasScreen />);
    expect(screen.root.findAllByType("article")).toHaveLength(1);
    await press("Not interested: Plan the trip");
    expect(store.changeRooms).toHaveBeenCalledWith({ op: "idea_dismiss", id: "idea_1" });
    store.changeRooms.mockResolvedValueOnce("goal:g7");
    await press("Do it: Plan the trip");
    expect(store.openGoal).toHaveBeenCalledWith("g7");
  });

  it("starts with a few built-in ones, without those answered", async () => {
    store.state.rooms = { ideas: { generated_at: null, source: "starter", busy: false, ideas: [], answered: [] } };
    await mount(<IdeasScreen />);
    const first = screen.root.findAllByType("article")[0].props["aria-label"];
    expect(screen.root.findAllByType("article")).toHaveLength(5);
    await press(`Not interested: ${first}`);
    const sent = store.changeRooms.mock.calls[0][0] as { id: string; idea: { title: string } };
    expect(sent.id).toMatch(/^cat:/);
    expect(sent.idea.title).toBe(first);
    store.state.rooms = { ideas: { generated_at: null, source: "starter", busy: false, ideas: [], answered: [sent.id] } };
    await act(async () => { screen.update(<IdeasScreen key="again" />); });
    expect(screen.root.findAllByType("article").map((a) => a.props["aria-label"])).not.toContain(first);
  });

  it("takes them from every section in turn", () => {
    const s = (id: string, n: number) => ({ id, title: id, ideas: Array.from({ length: n }, (_, i) => ({ id: `${id}${i}`, title: "", detail: "", prompt: "", emoji: "" })) });
    expect(someOf([s("a", 3), s("b", 1)], 3).map((i) => i.id)).toEqual(["a0", "b0", "a1"]);
  });
});
