import { renderToStaticMarkup } from "react-dom/server";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { chatHeadings, headingLabel, headingShift, headingTime } from "./chat-headings";
import { Markdown } from "./components/Markdown";
import { setLocaleSetting } from "./i18n";
import { ChatScreen } from "./screens/ChatScreen";
import type { TimelineEvent } from "./types";

const store = vi.hoisted(() => ({ state: {} as Record<string, unknown> }));
vi.mock("./store", () => ({ useStore: () => store, waitingCount: () => 0 }));

const NOW = new Date(2026, 11, 30, 18, 0);
const ts = (h: number, m: number, day = 30) => new Date(2026, 11, day, h, m).toISOString();
let n = 0;
const ev = (type: string, time: string, more: Record<string, unknown> = {}) => ({ id: `e${++n}`, type, ts: time, thread: "main", text: "words", ...more }) as unknown as TimelineEvent;
/** The labels of a chat's headings, in order. */
const list = (events: TimelineEvent[]) => {
  const h = chatHeadings(events);
  return events.filter((e) => h.has(e.id)).map((e) => headingLabel(e, h.get(e.id)!, "Juno"));
};

beforeAll(() => {
  setLocaleSetting("de");
  vi.useFakeTimers({ now: NOW, toFake: ["Date"] });
});

describe("the headings of a chat", () => {
  it("names who speaks and when, with the day when it was another", () => {
    expect(
      list([
        ev("user", ts(9, 5, 24)),
        ev("user", ts(14, 5, 29), { via_device_name: "iPhone" }),
        ev("user", ts(14, 5), { via_device_name: "iPhone" }),
        ev("assistant", ts(14, 6)),
        ev("user", ts(14, 7), { via: "Linux-Rechner" }),
        ev("user", ts(14, 8), { via: "call" }),
      ]),
    ).toEqual(["Du, 24. Dez. 9:05", "Du, vom iPhone, Gestern 14:05", "Du, vom iPhone, 14:05", "Juno, 14:06", "Du, vom Linux-Rechner, 14:07", "Du, 14:08"]);
    expect(headingTime("nonsense")).toBe("");
  });

  it("gives an answer in several blocks with steps between them one heading", () => {
    expect(
      list([
        ev("user", ts(14, 5)),
        ev("tool", ts(14, 5)),
        ev("assistant", ts(14, 6)),
        ev("tool", ts(14, 6), { updated_ts: ts(14, 40) }),
        ev("notice", ts(14, 40), { level: "warn" }),
        ev("artifact", ts(14, 41)),
        ev("assistant", ts(14, 42)),
        ev("approval", ts(14, 43), { status: "approved" }),
        ev("assistant", ts(14, 44)),
      ]),
    ).toEqual(["Du, 14:05", "Juno, 14:06"]);
  });

  it("starts a new one after a pause and for a run of its own", () => {
    expect(
      list([
        ev("assistant", ts(8, 0)),
        ev("assistant", ts(9, 0)),
        ev("notice", ts(9, 1), { level: "info", source: "reminder" }),
        ev("assistant", ts(9, 2), { source: "background", about: "Reminder: tea" }),
        ev("assistant", ts(9, 3), { quiet: true }),
        ev("assistant", ts(9, 4), { text: "" }),
      ]),
    ).toEqual(["Juno, 8:00", "Juno, 9:00", "Juno, 9:02"]);
  });

  it("heads what waits for the person, and the words after it again", () => {
    expect(
      list([
        ev("assistant", ts(14, 6)),
        ev("approval", ts(14, 7), { status: "pending" }),
        ev("assistant", ts(14, 8)),
        ev("question", ts(14, 9), { status: "pending" }),
        ev("hold", ts(14, 10), { status: "on", by: "agent", tool: "browser" }),
        ev("avatar", ts(14, 11), { stage: "choose" }),
        ev("notice", ts(14, 12), { level: "error" }),
      ]),
    ).toEqual(["Juno, 14:06", "Freigabe nötig, 14:07", "Juno, 14:08", "Juno fragt, 14:09", "Du bist dran, 14:10", "Ein neues Aussehen für Juno, 14:11", "Fehler, 14:12"]);
  });
});

describe("headings inside an answer", () => {
  it("move below the message's own, never past h6, and are drawn as written", () => {
    const tags = (text: string) => [...renderToStaticMarkup(<Markdown text={text} shift={headingShift(text)} />).matchAll(/<h(\d) data-level="(\d)"/g)].map((m) => `${m[2]}>${m[1]}`);
    expect(tags("# A\n\n## B\n\n### C\n\n#### D")).toEqual(["1>4", "2>5", "3>6", "4>6"]);
    expect(tags("## B\n\n### C")).toEqual(["2>4", "3>5"]);
    expect(tags("##### E")).toEqual(["5>4"]);
    expect(tags("```\n# not one\n```\n\n### C")).toEqual(["3>4"]);
    expect(tags("Title\n=====\n\n## B")).toEqual(["1>4", "2>5"]);
    expect(renderToStaticMarkup(<Markdown text="# A" />)).toContain("<h1>A</h1>");
  });
});

describe("the chat as a page", () => {
  const page = (events: TimelineEvent[], more: Record<string, unknown> = {}) => {
    store.state = {
      profile: { name: "Juno" }, status: { state: "idle" }, activeThread: "main", threads: [{ id: "main", title: "Main chat" }],
      events: { main: events }, streams: {}, working: {}, hasMore: {}, holds: [], pendingApprovals: [], unsent: [], browserPage: null,
      settings: { skills: { enabled: false }, llm: {} }, hub: null, firstrun: null, draft: null, draftFiles: null, ...more,
    };
    return renderToStaticMarkup(<ChatScreen drafts={new Map()} />);
  };
  const outline = (html: string) =>
    [...html.matchAll(/<h(\d)[^>]*>(.*?)<\/h\1>/g)].map((m) => `${m[1]} ${m[2].replace(/<[^>]*>/g, "")}`);

  it("is an h1, days as h2 and messages as h3, with an answer's headings below", () => {
    const html = page([
      ev("user", ts(14, 5, 29), { via_device_name: "iPhone" }),
      ev("assistant", ts(14, 6, 29), { text: "One moment." }),
      ev("tool", ts(14, 6, 29), { tool: "web_search", summary: "x", args: {}, status: "ok" }),
      ev("assistant", ts(14, 7, 29), { text: "## Plan\n\nwords\n\n### Detail\n\nwords" }),
      ev("user", ts(9, 0)),
    ]);
    expect(outline(html)).toEqual([
      "1 Chat mit Juno", "2 Gestern 14:05", "3 Du, vom iPhone, Gestern 14:05", "3 Juno, Gestern 14:06", "4 Plan", "5 Detail", "2 Heute 9:00", "3 Du, 9:00",
    ]);
    // the visible line says the same as the heading: it is not read a second time
    expect(html).toMatch(/<span aria-hidden="true"[^>]*>Von iPhone<\/span>/);
  });

  it("heads a reply still being written once, outside the live region", () => {
    const html = page([ev("user", ts(17, 0))], { streams: { main: { id: "s1", text: "words so far", reasoning: "", ended: false, ts: ts(17, 1) } } });
    expect(outline(html).slice(-2)).toEqual(["3 Du, 17:00", "3 Juno, 17:01"]);
    expect(html).toContain('<h3 id="message-s1"');
    expect(html.match(/aria-live="polite"[^>]*>(.*?)<\/div>/)?.[1]).toBe("");
  });

  it("carries a side chat's name", () => {
    expect(outline(page([], { activeThread: "side", threads: [{ id: "side", title: "Packing list" }], events: { side: [ev("user", ts(9, 0))] } }))[0]).toBe("1 Packing list");
  });
});
