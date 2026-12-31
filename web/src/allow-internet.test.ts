import { expect, it } from "vitest";
import { allowTarget } from "./allow-internet";
import { cloudRetryTarget } from "./cloud-retry";
import type { TimelineEvent } from "./types";

const ev = (id: string, over: Record<string, unknown>): TimelineEvent => ({ id, ts: "", thread: "main", ...over }) as unknown as TimelineEvent;
const user = ev("u", { type: "user", text: "hello", files: [{ path: "a.png" }] });
const held = ev("n", { type: "notice", level: "error", text: "", code: "home_only" });

it("sends the words that got no answer once more", () => {
  expect(allowTarget([user, held], 1, false)).toEqual({ again: { text: "hello", files: ["a.png"] } });
  expect(allowTarget([user, held], 0, false)).toBeUndefined();
  // of a chat with another device nothing runs here
  expect(allowTarget([user, held], 1, true)).toBeUndefined();
  // that button leads to the internet too, and two ways are enough
  expect(cloudRetryTarget([user, held], 1, { signedIn: true, chatOnCloud: false, deviceChat: false })).toBeUndefined();
});

it("stands under the newest notice only, and goes when the person went on", () => {
  expect(allowTarget([user, held, user, held], 1, false)).toBeUndefined();
  expect(allowTarget([user, held, user, held], 3, false)).toBeDefined();
  expect(allowTarget([user, held, user], 1, false)).toBeUndefined();
});

it("offers only the lasting yes for work in the background", () => {
  const waits = ev("w", { type: "notice", level: "warn", text: "", code: "waits_home", source: "background" });
  expect(allowTarget([user, waits], 1, false)).toEqual({});
  expect(allowTarget([user, waits, user], 1, false)).toEqual({});
});
