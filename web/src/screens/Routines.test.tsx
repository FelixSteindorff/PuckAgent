import { act, create, type ReactTestRenderer } from "react-test-renderer";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setLocaleSetting } from "../i18n";
import type { Reminder, Trigger, TriggersData } from "../types";
import { RoutineList } from "./Routines";

const api = vi.hoisted(() => ({
  fireReminder: vi.fn(async () => ({})), fireTrigger: vi.fn(async () => ({})), pauseReminder: vi.fn(async () => ({})),
  changeTrigger: vi.fn(async () => ({})), editReminder: vi.fn(async () => ({})), createTrigger: vi.fn(async () => ({})),
  createReminder: vi.fn(async () => ({})), cancelTrigger: vi.fn(async () => ({})), cancelReminder: vi.fn(async () => ({})),
}));
vi.mock("../api", () => ({ api }));
vi.mock("../store", () => ({ useStore: () => ({ toast: vi.fn() }) }));

const timed = (over: Partial<Reminder> = {}): Reminder => ({
  id: "r1", title: "News", text: "Read the news", kind: "task", thread: "main", status: "active", next_at: null, repeat: "daily 18:00", created_at: "", last_fired_at: null, fired: 0, ...over,
});
const watch = (over: Partial<Trigger> = {}): Trigger => ({
  id: "t1", title: "", kind: "watch", match: "", text: "My own words", thread: "main", status: "active", lead_minutes: 0, secret: "", created_at: "", last_fired_at: null, fired: 0, ...over,
});
const data = (items: Trigger[]): TriggersData => ({
  items, available: { mail: true, event: true, watch: true, hook: true, device: false, phone: false, arrive: false, leave: false }, mail_checked_at: null, mail_error: "", mail_poll_minutes: 5,
});
let screen: ReactTestRenderer;
const onChange = vi.fn();
const mount = (reminders: Reminder[], triggers: Trigger[]) =>
  act(async () => { screen = create(<RoutineList reminders={reminders} triggers={data(triggers)} name="Puck" onChange={onChange} />); });
const press = (label: string) => act(async () => { screen.root.findByProps({ "aria-label": label }).props.onClick(); });
const button = (words: string) => screen.root.findAllByType("button").find((b) => [b.props.children].flat().some((c) => typeof c === "string" && c.includes(words)));
const words = () => JSON.stringify(screen.toJSON());

beforeEach(() => {
  setLocaleSetting("en");
  vi.stubGlobal("window", { ...globalThis.window, confirm: () => true });
  for (const f of [...Object.values(api), onChange]) f.mockClear();
});
afterEach(() => {
  act(() => screen?.unmount());
  vi.unstubAllGlobals();
});

describe("Routines", () => {
  it("lists what runs at a time and on an event together, with the same actions", async () => {
    await mount([timed()], [watch()]);
    expect(screen.root.findAllByType("li")).toHaveLength(2);
    expect(words()).toContain("On new mail, a changed event or something from the iPhone");
    for (const name of ["News", "Mail and calendar watch"])
      for (const action of ["Edit", "Run now", "Pause", "Delete"]) expect(screen.root.findAllByProps({ "aria-label": `${action}: ${name}` }).length).toBeGreaterThan(0);
    expect(screen.root.findAllByProps({ role: "switch" })).toHaveLength(0);
  });

  it("says at the routine itself when it rests", async () => {
    await mount([timed()], [watch({ rests: ["mail", "calendar"] }), watch({ id: "t2", status: "paused", rests: ["mail"] })]);
    expect(words().match(/Rests for Mailboxes, Calendars: not read automatically/g)).toHaveLength(1);
  });

  it("pauses an event routine without losing it", async () => {
    await mount([], [watch()]);
    await press("Pause: Mail and calendar watch");
    expect(api.changeTrigger).toHaveBeenCalledWith("t1", { paused: true });
    expect(api.cancelTrigger).not.toHaveBeenCalled();
    act(() => screen.unmount());
    await mount([timed()], [watch({ status: "paused" }), watch({ id: "t2", kind: "mail", title: "Landlord" })]);
    // what is paused comes last and offers no run
    expect(screen.root.findAllByType("li").map((li) => JSON.stringify(li.findAllByType("div")[1].props.children))).toEqual(['"News"', '"Landlord"', '"Mail and calendar watch"']);
    expect(screen.root.findAllByProps({ "aria-label": "Run now: Mail and calendar watch" })).toHaveLength(0);
    await press("Resume: Mail and calendar watch");
    expect(api.changeTrigger).toHaveBeenLastCalledWith("t1", { paused: false });
  });

  it("suggests the mail and calendar watch only while there is none, a paused one included", async () => {
    await mount([], []);
    await act(async () => { button("New routine")!.props.onClick(); });
    await act(async () => { button("Add this routine")!.props.onClick(); });
    expect(api.createTrigger).toHaveBeenCalledWith(expect.objectContaining({ kind: "watch", text: "" }));
    act(() => screen.unmount());
    await mount([], [watch({ status: "paused" })]);
    await act(async () => { button("New routine")!.props.onClick(); });
    expect(button("Add this routine")).toBeUndefined();
  });

  it("names the place a routine waits for, and where a place gets its name", async () => {
    await mount([], [watch({ kind: "arrive", match: "Gym", title: "Bag" }), watch({ id: "t2", kind: "leave", title: "Lights" })]);
    expect(words()).toContain("When the iPhone arrives: Gym");
    expect(words()).toContain("When the iPhone leaves a place with a name");
    await press("Edit: Bag");
    expect(words()).toContain("Only this place (empty: every place with a name)");
    expect(words()).toContain("A place gets its name on the iPhone");
  });

  it("does not store the shown name when only the words change", async () => {
    await mount([], [watch()]);
    await press("Edit: Mail and calendar watch");
    await act(async () => { screen.root.findByType("textarea").props.onChange({ target: { value: "Other words" } }); });
    await act(async () => { screen.root.findByType("form").props.onSubmit({ preventDefault: () => undefined }); });
    expect(api.changeTrigger).toHaveBeenCalledWith("t1", { title: undefined, text: "Other words", match: "" });
  });
});
