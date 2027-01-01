// @vitest-environment jsdom
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { setLocaleSetting } from "../i18n";
import type { ArtifactEvent } from "../types";
import { documentName } from "../util";
import { ArtifactCard } from "./Cards";
import { FileViewer, parseCsv } from "./FileViewer";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
vi.mock("../api", async (real) => ({ ...(await real<typeof import("../api")>()), fileUrl: (path: string) => `/api/files/${path}` }));

const made = (path: string, over: Partial<ArtifactEvent> = {}): ArtifactEvent => ({
  id: path, ts: "2027-01-01T10:00:00Z", thread: "main", type: "artifact", path, name: path.split("/").pop()!, action: "write", ...over,
});

let host: HTMLDivElement;
let root: Root;
/** The elements a screen reader gets: without what is hidden, and nothing below a hidden one. */
const reachable = (selector: string) => [...host.querySelectorAll<HTMLElement>(selector)].filter((el) => !el.closest("[aria-hidden=true], [inert]"));
const names = (selector = "button") => reachable(selector).map((el) => el.getAttribute("aria-label") ?? el.textContent);
const at = () => document.activeElement as HTMLElement;
const click = (el: HTMLElement) => act(async () => { el.focus(); el.click(); });
const key = (name: string) => act(async () => { at().dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true })); });

function Chat({ events }: { events: ArtifactEvent[] }) {
  const [open, setOpen] = useState<{ path: string; title?: string } | null>(null);
  return (
    <>
      {events.map((e) => <ArtifactCard key={e.id} event={e} onOpen={(path, title) => setOpen({ path, title })} />)}
      <FileViewer path={open?.path ?? null} title={open?.title} onClose={() => setOpen(null)} />
    </>
  );
}
const show = (...events: ArtifactEvent[]) => act(async () => root.render(<Chat events={events} />));

beforeAll(() => setLocaleSetting("en"));
beforeEach(() => {
  // jsdom lays nothing out, and the focus trap asks whether an element is drawn
  Object.defineProperty(HTMLElement.prototype, "offsetParent", { configurable: true, get() { return this.parentNode; } });
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  delete (HTMLElement.prototype as { offsetParent?: unknown }).offsetParent;
  vi.restoreAllMocks();
});

describe("a document in the chat", () => {
  it("is one button with its name; the preview is there for the eyes only", async () => {
    await show(made("money/fixed-term.html", { title: "Fixed-term deposit", action: "update" }), made("trip/old-town.png"), made("notes.md", { title: "Notes" }));
    expect(names()).toEqual(["Open Fixed-term deposit", "Open old town", "Open Notes"]);
    expect(host.querySelectorAll("iframe")).toHaveLength(1);
    expect(reachable("iframe, img")).toEqual([]);
    expect(host.querySelector("iframe")?.tabIndex).toBe(-1);
    for (const b of host.querySelectorAll("button")) expect(b.querySelector("iframe, img")).toBeNull();
    // the kind and "updated" are text beside the button
    expect(host.textContent).toContain("Page · updated");
  });

  it("without a title it is named after the file, and a title is only ever text", async () => {
    await show(made("a/budget-2027-01-15.csv"), made("b.html", { title: "" }), made("c.html", { title: "<img src=x onerror=alert(1)><b>Hi</b>" }));
    expect(names()).toEqual(["Open budget 2027-01-15", "Open b", "Open <img src=x onerror=alert(1)><b>Hi</b>"]);
    expect(host.querySelector("b, img")).toBeNull();
  });

  it("opens with the focus on its name, lets Tab lead out of it, and gives the focus back", async () => {
    await show(made("fixed.html", { title: "Fixed-term deposit" }));
    const card = reachable("button")[0];
    await click(card);
    const dialog = host.querySelector<HTMLElement>("[role=dialog]")!;
    expect(at().tagName).toBe("H1");
    expect(at().textContent).toBe("Fixed-term deposit");
    expect(document.getElementById(dialog.getAttribute("aria-labelledby")!)).toBe(at());
    const frame = dialog.querySelector("iframe")!;
    expect([frame.title, frame.getAttribute("sandbox")]).toEqual(["Fixed-term deposit", ""]);
    // Close stands before the document and once more behind it
    const controls = [...dialog.querySelectorAll<HTMLElement>("button, a, iframe")];
    expect(controls.map((el) => el.getAttribute("aria-label") ?? el.textContent)).toEqual(["Close", "Download", "", "Close"]);
    await click(controls[3]);
    expect(host.querySelector("[role=dialog]")).toBeNull();
    expect(at()).toBe(card);
    await click(card);
    await key("Escape");
    expect(at()).toBe(card);
  });

  it("opened without a title it asks for it, and keeps the file's name when there is none", async () => {
    const ask = vi.spyOn(api, "fileTitle").mockResolvedValueOnce("Rent").mockResolvedValueOnce("");
    await show(made("old-one.html"), made("other-one.html"));
    await click(reachable("button")[0]);
    expect(at().textContent).toBe("Rent");
    await key("Escape");
    await click(reachable("button")[1]);
    expect(at().textContent).toBe("other one");
    expect(ask.mock.calls).toEqual([["old-one.html"], ["other-one.html"]]);
  });

  it("shows a CSV file as a table with named columns", async () => {
    vi.spyOn(api, "fileText").mockResolvedValue('Name,Note\n"Miller, Ann","says ""hi"""\n');
    await show(made("people.csv"));
    await click(reachable("button")[0]);
    expect([...host.querySelectorAll("th")].map((th) => [th.scope, th.textContent])).toEqual([["col", "Name"], ["col", "Note"]]);
    expect([...host.querySelectorAll("td")].map((td) => td.textContent)).toEqual(["Miller, Ann", 'says "hi"']);
    expect(host.querySelector("table")?.getAttribute("aria-label")).toBe("people");
  });
});

it("reads quoted values, line breaks in them and other separators", () => {
  expect(parseCsv('\uFEFFa;b\r\n"1,5";"two\r\nlines"\r\n\r\n;x')).toEqual([["a", "b"], ["1,5", "two\r\nlines"], ["", "x"]]);
  expect(parseCsv('"a, b; c; d",e\n1"2,3')).toEqual([["a, b; c; d", "e"], ['1"2', "3"]]);
  expect(parseCsv("a\tb\n1\t2\n3\t4", 2)).toEqual([["a", "b"], ["1", "2"]]);
  expect(parseCsv(" \n")).toEqual([]);
  expect(parseCsv('a,"open')).toEqual([["a", "open"]]);
});

it("makes a file's name readable", () => {
  expect(documentName("x/kyoto-trip_2.html")).toBe("kyoto trip 2");
  expect(documentName("spaces/recipes/index.html")).toBe("recipes");
  expect(documentName("index.html")).toBe("index");
  expect(documentName("2027-01-15-report.md")).toBe("2027-01-15 report");
  expect(documentName(".env")).toBe(".env");
  expect(documentName("a.md", "  Two\n lines ")).toBe("Two lines");
  expect(documentName("a.md", "x".repeat(300))).toHaveLength(100);
});
