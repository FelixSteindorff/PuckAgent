import { act, create, type ReactTestRenderer } from "react-test-renderer";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api";
import { setLocaleSetting } from "../i18n";
import type { LibraryFile } from "../types";
import { LibraryScreen } from "./LibraryScreen";

const store = vi.hoisted(() => ({ state: { events: {} }, openFile: vi.fn(), openThread: vi.fn(), changeRooms: vi.fn(async () => ""), toast: vi.fn() }));
vi.mock("../store", () => ({ useStore: () => store }));
vi.mock("../components/TabHeader", () => ({ TabHeader: () => null }));
vi.mock("../api", async (real) => ({ ...(await real<typeof import("../api")>()), fileUrl: (path: string) => path }));

const file = (over: Partial<LibraryFile>): LibraryFile => ({
  path: "plan.md", name: "plan.md", size: 18, modified: "2026-09-01T10:00:00Z", kind: "artifact", starred: false, thread: "", ...over,
});
const space = file({ name: "目录", path: "spaces/目录/index.html", kind: "space" });
let screen: ReactTestRenderer;
beforeEach(async () => {
  setLocaleSetting("en");
  vi.spyOn(api, "library").mockResolvedValue([file({ thread: "t1", thread_title: "Trip" }), space, file({ path: "a/cat.png", name: "cat.png", kind: "media", starred: true })]);
  await act(async () => { screen = create(<LibraryScreen />); });
});
afterEach(() => {
  act(() => screen.unmount());
  vi.restoreAllMocks();
});
const tab = (i: number) => act(async () => { screen.root.findAllByProps({ role: "tab" })[i].props.onClick(); });
const names = () => screen.root.findAllByType("article").map((a) => a.props["aria-label"]);

it("shows a space by its name and opens its page", async () => {
  await tab(2);
  expect(names()).toEqual(["目录"]);
  act(() => screen.root.findByType("li").findAllByType("button")[0].props.onClick());
  expect(store.openFile).toHaveBeenCalledWith(space.path);
});

it("searches every kind at once", async () => {
  await act(async () => { screen.root.findByType("input").props.onChange({ target: { value: "CAT" } }); });
  expect(names()).toEqual(["cat.png"]);
});

it("lists the favourites, marks one for every device and leads back to the chat", async () => {
  await tab(3);
  expect(names()).toEqual(["cat.png"]);
  await tab(0);
  await act(async () => { screen.root.findByProps({ "aria-label": "Favourite: plan.md" }).props.onClick(); });
  expect(store.changeRooms).toHaveBeenCalledWith({ op: "file_star", path: "plan.md", on: true });
  act(() => screen.root.findByProps({ "aria-label": "Open its chat “Trip”: plan.md" }).props.onClick());
  expect(store.openThread).toHaveBeenCalledWith("t1");
});
