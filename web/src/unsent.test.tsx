// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UnsentMessages, UnsentNote } from "./components/Unsent";
import { setLocaleSetting } from "./i18n";
import type { Unsent } from "./outbox";
import { Composer } from "./screens/ChatScreen";
import type { AttachmentInfo } from "./types";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const store = vi.hoisted(() => ({
  state: {} as Record<string, unknown>,
  draft: vi.fn(),
  draftFiles: vi.fn(),
  toast: vi.fn(),
  retryUnsent: vi.fn(),
  dropUnsent: vi.fn(),
}));
vi.mock("./store", () => ({ useStore: () => store }));
const upload = vi.hoisted(() => vi.fn());
vi.mock("./api", async (original) => {
  const real = await original<typeof import("./api")>();
  return { ...real, api: { ...real.api, upload, skills: async () => ({ skills: [] }) } };
});

const message = (more: Partial<Unsent>): Unsent => ({ mid: "m1", thread: "main", text: "Book the table", files: [], language: "en", via: "", at: Date.now(), ...more });
let host: HTMLDivElement;
let root: Root;
const show = (node: ReactNode) => act(async () => root.render(node));
const button = (name: string) => Array.from(host.querySelectorAll("button")).find((b) => (b.getAttribute("aria-label") ?? b.textContent) === name);
const click = (name: string) => act(async () => button(name)!.click());

beforeEach(() => {
  setLocaleSetting("en");
  store.state = { threads: [{ id: "main" }, { id: "t1" }], events: {}, unsent: [], draft: null, draftFiles: null, hub: null, settings: { skills: { enabled: false } } };
  [store.draft, store.draftFiles, store.toast, store.retryUnsent, store.dropUnsent, upload].forEach((f) => f.mockReset());
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
});

describe("a message that has not arrived", () => {
  it("has a heading of its own and says in words that it waits", async () => {
    store.state.unsent = [message({ waiting: true })];
    await show(<UnsentMessages thread="main" />);
    expect(host.querySelector("h3")!.textContent).toMatch(/^You, not sent yet/);
    expect(host.textContent).toContain("Book the table");
    expect(host.textContent).toContain("goes out by itself");
    expect(button("Try again")).toBeUndefined();
  });

  it("gives the reason and three ways on when it was refused", async () => {
    store.state.unsent = [message({ failed: "status 400", files: ["uploads/a.pdf"] })];
    await show(<UnsentMessages thread="main" />);
    const note = document.getElementById(button("Try again")!.getAttribute("aria-describedby")!)!;
    expect(note.textContent).toBe("Not sent: status 400");
    await click("Try again");
    expect(store.retryUnsent).toHaveBeenCalledWith("m1", "main");
    await click("Back to the message field");
    expect(store.draft).toHaveBeenCalledWith("Book the table");
    expect(store.draftFiles.mock.calls[0][0][0]).toMatchObject({ path: "uploads/a.pdf", name: "a.pdf" });
    expect(store.dropUnsent).toHaveBeenCalledTimes(1);
  });

  it("asks before it is deleted", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    store.state.unsent = [message({ waiting: true, tried: true })];
    await show(<UnsentMessages thread="main" />);
    await click("Delete");
    expect(confirm.mock.calls[0][0]).toContain("may have arrived");
    expect(store.dropUnsent).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    await click("Delete");
    expect(store.dropUnsent).toHaveBeenCalledWith("m1");
  });

  it("gives way to its bubble, and shows in the main chat when its own is gone", async () => {
    store.state.unsent = [message({}), message({ mid: "m2", thread: "deleted", text: "Orphan" }), message({ mid: "m3", thread: "t1", text: "Elsewhere" })];
    store.state.events = { main: [{ id: "e1", type: "user", mid: "m1", text: "Book the table" }] };
    await show(<UnsentMessages thread="main" />);
    expect(host.textContent).not.toContain("Book the table");
    expect(host.textContent).toContain("Orphan");
    expect(host.textContent).not.toContain("Elsewhere");
  });

  it("marks its chat in the list, but not while it is simply on its way", async () => {
    store.state.unsent = [message({})];
    await show(<UnsentNote thread="main" />);
    expect(host.textContent).toBe("");
    store.state.unsent = [message({ waiting: true })];
    await show(<UnsentNote thread="main" />);
    expect(host.textContent).toBe("Not sent");
  });
});

describe("files in the message field", () => {
  const pick = (name: string) =>
    act(async () => {
      const input = host.querySelector<HTMLInputElement>('input[type="file"]')!;
      Object.defineProperty(input, "files", { configurable: true, value: [new File(["x"], name)] });
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
  const info: AttachmentInfo = { path: "uploads/a.pdf", name: "a.pdf", size: 1, kind: "pdf", mime: "" };

  it("are kept with the draft once uploaded, and are back when the page is", async () => {
    const files = new Map<string, AttachmentInfo[]>();
    upload.mockResolvedValue(info);
    await show(<Composer key="1" name="Puck" thread="main" fileDrafts={files} busy={false} waiting={false} onSend={async () => undefined} />);
    await pick("a.pdf");
    expect(files.get("main")).toEqual([info]);
    const onSend = vi.fn(async () => undefined);
    await show(<Composer key="2" name="Puck" thread="main" fileDrafts={files} busy={false} waiting={false} onSend={onSend} />);
    await click("Send");
    expect(onSend).toHaveBeenCalledWith("", ["uploads/a.pdf"]);
    expect(files.has("main")).toBe(false);
  });

  it("that did not upload hold the message back and can be tried again", async () => {
    upload.mockRejectedValueOnce(new Error("Cannot reach your Puck right now.")).mockResolvedValue(info);
    const onSend = vi.fn(async () => undefined);
    const drafts = new Map([["main", "Read this"]]);
    await show(<Composer name="Puck" thread="main" drafts={drafts} busy={false} waiting={false} onSend={onSend} />);
    await pick("a.pdf");
    await click("Send");
    expect(onSend).not.toHaveBeenCalled();
    expect(store.toast.mock.lastCall![0]).toContain("“a.pdf” was not uploaded");
    await click("Upload “a.pdf” again");
    expect(document.activeElement).toBe(host.querySelector("textarea"));
    await click("Send");
    expect(onSend).toHaveBeenCalledWith("Read this", ["uploads/a.pdf"]);
  });
});
