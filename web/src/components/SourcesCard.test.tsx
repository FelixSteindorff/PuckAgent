import { act, create, type ReactTestRenderer } from "react-test-renderer";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocaleSetting } from "../i18n";
import type { SourcesView } from "../types";
import { SourcesCard } from "./SourcesCard";

const api = vi.hoisted(() => ({ sources: vi.fn(), setSource: vi.fn(), sourcesSeen: vi.fn(), keepPhoneEvents: vi.fn(), forgetSource: vi.fn() }));
vi.mock("../api", () => ({ api }));
const toast = vi.hoisted(() => vi.fn());
vi.mock("../store", () => ({ useStore: () => ({ state: {}, toast }) }));

const VIEW: SourcesView = {
  groups: [
    { id: "mail", reach: "automatic", sources: [{ id: "mail", name: "", reach: "on_request", own: "on_request", resting: ["Landlord", ""] }] },
    { id: "messages", reach: "on_request", sources: [{ id: "mcp:chats#messages", name: "Chats", reach: "on_request", own: "group", reads: false }] },
    { id: "phone", reach: "automatic", sources: [{ id: "phone.photos", name: "", reach: "automatic", own: "group" }] },
    { id: "other", reach: "automatic", sources: [{ id: "mcp:chats", name: "Chats", reach: "automatic", own: "group", exceptions: ["old_archive"] }] },
  ],
  taken: [],
};
let screen: ReactTestRenderer;
const mount = async (view: SourcesView) => {
  api.sources.mockResolvedValue(view);
  await act(async () => { screen = create(<SourcesCard version={0} />); });
};
const words = () => JSON.stringify(screen.toJSON());
/** The picker a label of this name belongs to. */
const pickers = (name: string) => screen.root.findAllByType("label").filter((l) => l.props.children === name)
  .map((l) => screen.root.findByProps({ id: l.props.htmlFor }));

beforeEach(() => {
  setLocaleSetting("en");
  for (const f of [...Object.values(api), toast]) f.mockReset();
});
afterEach(() => act(() => screen?.unmount()));

it("has a named picker for every group and every source", async () => {
  await mount(VIEW);
  expect(screen.root.findAllByType("select")).toHaveLength(8);
  expect(pickers("Mail")[0].props.value).toBe("automatic");
  expect(pickers("Mailboxes")[0].props.value).toBe("on_request");
  expect(pickers("Photos")[0].findAllByType("option").map((o) => [o.props.children].flat().join(""))).toEqual([
    "Like the group (Automatically)", "Automatically", "Only on request", "Off",
  ]);
  expect(pickers("Private messages")[0].findAllByType("option")).toHaveLength(3);
});

it("says what rests, what has a rule of its own and what a messenger does not say", async () => {
  await mount(VIEW);
  const note = (name: string, nth = 0) => screen.root.findByProps({ id: pickers(name)[nth].props["aria-describedby"] }).props.children;
  expect(note("Mailboxes")).toContain("Landlord, Mail and calendar watch");
  expect(note("Chats")).toContain("does not say which of its tools read messages");
  expect(note("Chats", 1)).toContain("old_archive");
  expect(words()).toContain("While Puck is closed on the iPhone");
});

it("chooses for a group or for one source, and keeps what the server answers", async () => {
  await mount(VIEW);
  const closed = { ...VIEW, groups: VIEW.groups.map((g) => (g.id === "phone" ? { ...g, reach: "off" as const } : g)) };
  api.setSource.mockResolvedValue(closed);
  await act(async () => { pickers("iPhone")[0].props.onChange({ target: { value: "off" } }); });
  expect(api.setSource).toHaveBeenLastCalledWith("group:phone", "off");
  expect(pickers("iPhone")[0].props.value).toBe("off");
  await act(async () => { pickers("Photos")[0].props.onChange({ target: { value: "group" } }); });
  expect(api.setSource).toHaveBeenLastCalledWith("phone.photos", "group");
  api.setSource.mockRejectedValue(new Error("no such source"));
  await act(async () => { pickers("Photos")[0].props.onChange({ target: { value: "off" } }); });
  expect(toast).toHaveBeenCalledWith("no such source");
  expect(pickers("Photos")[0].props.value).toBe("group");
});

it("stays usable while it saves, and saves one thing at a time", async () => {
  await mount(VIEW);
  const answers: { resolve: (v: SourcesView) => void; reject: (e: Error) => void }[] = [];
  api.setSource.mockImplementation(() => new Promise((resolve, reject) => answers.push({ resolve, reject })));
  const pick = (name: string, value: string) => act(async () => { pickers(name)[0].props.onChange({ target: { value } }); });
  const mail = pickers("Mail")[0];
  await pick("Mail", "off");
  await pick("Photos", "off");
  await pick("Photos", "on_request");
  expect(pickers("Mail")[0]).toBe(mail); // the element with the focus is still the same one
  expect(screen.root.findAll((n) => typeof n.type === "string" && n.props.disabled)).toHaveLength(0);
  expect([mail.props.value, pickers("Photos")[0].props.value]).toEqual(["off", "on_request"]);
  expect(api.setSource.mock.calls).toEqual([["group:mail", "off"]]);
  await act(async () => { answers[0].reject(new Error("no answer")); });
  expect(toast).toHaveBeenCalledWith("no answer");
  expect([mail.props.value, pickers("Photos")[0].props.value]).toEqual(["automatic", "on_request"]);
  expect(api.setSource.mock.calls.slice(1)).toEqual([["phone.photos", "on_request"]]);
  const saved = { ...VIEW, groups: VIEW.groups.map((g) => (g.id === "phone" ? { ...g, sources: [{ ...g.sources[0], own: "on_request" as const }] } : g)) };
  await act(async () => { answers[1].resolve(saved); });
  expect(pickers("Photos")[0].props.value).toBe("on_request");
  expect(api.setSource).toHaveBeenCalledTimes(2);
});

it("says once what an earlier switch became", async () => {
  await mount({ ...VIEW, taken: ["mail"] });
  const notice = screen.root.findByProps({ role: "status" });
  expect(JSON.stringify(notice.findByType("p").props.children)).toMatch(/only on request: Mailboxes.*Landlord/);
  api.sourcesSeen.mockResolvedValue(VIEW);
  await act(async () => { notice.findByType("button").props.onClick(); });
  expect(screen.root.findAllByProps({ role: "status" })).toHaveLength(0);
});

it("is not there while nothing is connected", async () => {
  await mount({ groups: [], taken: [] });
  expect(screen.toJSON()).toBeNull();
});

it("keeps what the iPhone told as long as chosen, and deletes it after a question", async () => {
  const told: SourcesView = {
    groups: [{ id: "phone", reach: "automatic", sources: [{ id: "phone.shortcuts", name: "", reach: "automatic", own: "group", kept: 3 }] }],
    taken: [],
    keep: { days: 30, would_go: { "0": 3, "7": 1, "30": 0, "365": 0 } },
  };
  await mount(told);
  const confirm = vi.fn(() => false);
  vi.stubGlobal("window", { ...globalThis.window, confirm });
  const keep = (value: string) => act(async () => { pickers("Keep what the iPhone told")[0].props.onChange({ target: { value } }); });
  api.keepPhoneEvents.mockResolvedValue(told);
  await keep("7");
  expect(confirm).toHaveBeenLastCalledWith("1 entry is older and is deleted at once.");
  expect(api.keepPhoneEvents).not.toHaveBeenCalled();
  await keep("-1"); // nothing goes, nothing is asked
  expect(api.keepPhoneEvents).toHaveBeenLastCalledWith(-1);
  confirm.mockReturnValue(true);
  const gone = { ...told, groups: [{ ...told.groups[0], sources: [{ ...told.groups[0].sources[0], kept: undefined }] }] };
  api.forgetSource.mockResolvedValue(gone);
  const button = () => screen.root.findAllByType("button").filter((b) => b.props.children === "Delete what was told: Shortcuts (3)");
  await act(async () => { button()[0].props.onClick(); });
  expect(api.forgetSource).toHaveBeenCalledWith("phone.shortcuts");
  expect(button()).toHaveLength(0);
  vi.unstubAllGlobals();
});
