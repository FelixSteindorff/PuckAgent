// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthError, RequestError, setToken, type MessageState } from "./api";
import { forgetWritten, openDrafts, ownedBy, UNSENT_KEY } from "./drafts";
import { CHAT_GONE, Outbox, readUnsent, STALE_MS, TOO_OLD, type OutboxHooks } from "./outbox";
import type { TimelineEvent } from "./types";

// A server that keeps receipts, behind a line that can be cut at any point.
class Server {
  got = new Map<string, TimelineEvent>();
  turns: string[] = [];
  /** what happens to the next requests to send: nothing left means the line is fine */
  cuts: Array<"before" | "after" | number | "auth"> = [];
  asked = 0;
  post = async (m: { mid: string; text: string; thread: string }): Promise<MessageState> => {
    const cut = this.cuts.shift();
    if (cut === "before") throw new RequestError("away", 0);
    if (cut === "auth") throw new AuthError();
    if (typeof cut === "number") throw new RequestError(`status ${cut}`, cut);
    if (!this.got.has(m.mid)) {
      this.got.set(m.mid, { id: `e-${m.mid}`, type: "user", ts: "", thread: m.thread, text: m.text, mid: m.mid } as TimelineEvent);
      this.turns.push(m.text);
    }
    if (cut === "after") throw new RequestError("away", 0);
    return { state: "accepted", event: this.got.get(m.mid)! };
  };
  ask = async (mid: string): Promise<MessageState> => {
    this.asked++;
    const event = this.got.get(mid);
    return { state: event ? "accepted" : "unknown", event: event ?? null };
  };
}

let server: Server;
const boxes: Outbox[] = [];
const heard = { sent: vi.fn(), waiting: vi.fn(), failed: vi.fn(), auth: vi.fn() };
const open = (more: Partial<OutboxHooks> = {}) => {
  const box = new Outbox({ post: server.post, ask: server.ask, onChange: () => undefined, onSent: heard.sent, onWaiting: heard.waiting, onFailed: heard.failed, onLate: () => undefined, onAuthError: heard.auth, ...more });
  boxes.push(box);
  return box;
};
const words = (text: string, thread = "main") => ({ text, thread, files: [], language: "en", via: "" });
const pass = (ms = 0) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  server = new Server();
  Object.values(heard).forEach((f) => f.mockReset());
});
afterEach(() => {
  boxes.splice(0).forEach((b) => b.close());
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("a message is sent once", () => {
  it("is on the list before it goes out, and off it once it arrived", async () => {
    const box = open();
    box.add(words("hello"));
    expect(readUnsent().map((m) => m.text)).toEqual(["hello"]);
    await pass();
    expect(server.turns).toEqual(["hello"]);
    expect(readUnsent()).toEqual([]);
    expect(localStorage.getItem(UNSENT_KEY)).toBeNull();
    expect(server.asked).toBe(0);
  });

  it("goes out by itself when the line was cut before it", async () => {
    server.cuts = ["before", "before"];
    open().add(words("hello"));
    await pass();
    expect(readUnsent()[0].waiting).toBe(true);
    expect(heard.waiting).toHaveBeenCalledTimes(1);
    await pass(10_000);
    expect(server.turns).toEqual(["hello"]);
    expect(heard.waiting).toHaveBeenCalledTimes(1);
    expect(heard.sent).toHaveBeenCalledTimes(1);
  });

  it("is not put to work twice when only the answer got lost", async () => {
    server.cuts = ["after"];
    open().add(words("pay the bill"));
    await pass(10_000);
    expect(server.turns).toEqual(["pay the bill"]);
    expect(server.asked).toBe(1);
    expect(readUnsent()).toEqual([]);
  });

  it.each(["before", "after"] as const)("survives a reload with the line cut %s it arrived", async (cut) => {
    server.cuts = [cut];
    const first = open();
    first.add(words("hello"));
    await pass();
    first.close();
    void open().run();
    await pass();
    expect(server.turns).toEqual(["hello"]);
    expect(server.asked).toBe(1);
    expect(readUnsent()).toEqual([]);
  });

  it("keeps the order, and asks again for one that is written meanwhile", async () => {
    server.cuts = ["before"];
    const box = open();
    box.add(words("one"));
    await pass();
    box.add(words("two"));
    await pass(10_000);
    expect(server.turns).toEqual(["one", "two"]);
  });

  it("two tabs with the same list make one turn of it", async () => {
    server.cuts = ["before"];
    open().add(words("hello"));
    await pass();
    const other = open();
    void other.run();
    await pass(10_000);
    expect(server.turns).toEqual(["hello"]);
    expect(readUnsent()).toEqual([]);
  });

  it("says why when it is refused, holds nothing else up, and goes again when asked", async () => {
    server.cuts = [400];
    const box = open();
    box.add(words("one"));
    box.add(words("two"));
    await pass();
    expect(readUnsent().map((m) => [m.text, m.failed])).toEqual([["one", "status 400"]]);
    expect(heard.failed).toHaveBeenCalledTimes(1);
    expect(server.turns).toEqual(["two"]);
    box.retry(readUnsent()[0].mid, "main");
    await pass();
    expect(server.turns).toEqual(["two", "one"]);
    expect(heard.sent.mock.lastCall![0].retried).toBe(true);
  });

  it("gets a new id when it goes to another chat, because its own was deleted", async () => {
    server.cuts = [404];
    const box = open();
    const { mid } = box.add(words("hello", "gone"));
    await pass();
    expect(readUnsent()[0].failed).toBe(CHAT_GONE);
    box.retry(mid, "main");
    await pass();
    expect([...server.got.values()].map((e) => e.thread)).toEqual(["main"]);
    expect(server.got.has(mid)).toBe(false);
  });

  it("gives up on a server that stumbles over it three times, not on one that is away", async () => {
    server.cuts = [500, 500, 500];
    open().add(words("hello"));
    await pass(60_000);
    expect(readUnsent()[0].failed).toBe("status 500");
    server.cuts = Array(8).fill(503);
    localStorage.clear();
    open().add(words("again"));
    await pass(300_000);
    expect(server.turns).toEqual(["again"]);
  });

  it("does not start an old message by itself, unless it had arrived", async () => {
    server.cuts = ["before", "after"];
    const box = open();
    box.add(words("lost"));
    await pass();
    box.close();
    vi.setSystemTime(Date.now() + STALE_MS + 1000);
    void open().run();
    await pass();
    expect(server.turns).toEqual([]);
    expect(readUnsent()[0].failed).toBe(TOO_OLD);
  });

  it("waits for a new sign-in without losing anything, and runs again after it", async () => {
    server.cuts = ["auth"];
    const box = open();
    box.add(words("hello"));
    await pass(60_000);
    expect(heard.auth).toHaveBeenCalledTimes(1);
    expect(readUnsent()).toHaveLength(1);
    void box.run();
    await pass();
    expect(server.turns).toEqual(["hello"]);
  });

  it("does not send what was deleted while it waited", async () => {
    server.cuts = ["before"];
    const box = open();
    const { mid } = box.add(words("hello"));
    await pass();
    box.remove(mid);
    await pass(60_000);
    expect(server.turns).toEqual([]);
  });

  it("works as long as the page lasts when the browser stores nothing", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("full");
    });
    server.cuts = ["before"];
    open().add(words("hello"));
    await pass(10_000);
    expect(server.turns).toEqual(["hello"]);
    expect(readUnsent()).toEqual([]);
  });
});

describe("drafts", () => {
  const file = { path: "uploads/a.pdf", name: "a.pdf", size: 3, kind: "pdf" as const, mime: "" };

  it("are there after a reload, text and uploaded files, and go when emptied", () => {
    const now = openDrafts();
    now.texts.set("main", "half a sen");
    now.files.set("main", [file]);
    const later = openDrafts();
    expect(later.texts.get("main")).toBe("half a sen");
    expect(later.files.get("main")).toEqual([file]);
    later.texts.delete("main");
    later.files.delete("main");
    expect(localStorage).toHaveLength(0);
  });

  it("are dropped after a month", () => {
    openDrafts().texts.set("main", "old");
    vi.setSystemTime(Date.now() + 31 * 24 * 3600_000);
    expect(openDrafts().texts.size).toBe(0);
  });

  it("leave with the sign-out, the unsent messages too, and an open page does not write them again", async () => {
    server.cuts = ["before"];
    open().add(words("secret"));
    await pass();
    const page = openDrafts();
    page.texts.set("main", "secret");
    setToken("");
    page.texts.set("main", "secret, and more");
    expect(JSON.stringify({ ...localStorage })).not.toContain("secret");
  });

  it("stay for the same account and for a first sign-in, not for another account", () => {
    openDrafts().texts.set("main", "mine");
    ownedBy({ signed_in: false });
    ownedBy({ signed_in: true, account_id: "a" });
    ownedBy({ signed_in: false });
    ownedBy({ signed_in: true, account_id: "a" });
    expect(openDrafts().texts.get("main")).toBe("mine");
    ownedBy({ signed_in: true, account_id: "b" });
    expect(openDrafts().texts.size).toBe(0);
    forgetWritten();
  });
});
