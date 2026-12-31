import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import de from "../i18n/de";
import { limitText } from "./AllowanceWays";

/** What a server from before build 26 wrote into a chat when the limit was reached. */
const OLD = [
  "The free allowance is used up. Invite a friend (the relay adds to both your allowances) or add your own model key under Connections; your sign-in and your devices keep working either way.",
  "Today's share of the free allowance is used up; it comes back tomorrow. Your own model key under Connections keeps you going now.",
  "The account's free allowance is used up. Add your own model key under Connections to keep going.",
  "The free allowance is paused on this relay for now, not used up. Your own model key under Connections keeps you going; your sign-in, your devices and what is left stay as they are.",
];

describe("a refusal kept in an old chat", () => {
  it("is shown in today's words, which the server says too and which are translated", () => {
    const server = readFileSync(new URL("../../../nanomuse/server/failures.py", import.meta.url), "utf8");
    const now = OLD.map(limitText);
    for (const text of now) {
      expect(text).not.toMatch(/free allowance|invite/i);
      expect(server).toContain(text);
      expect((de as Record<string, string>)[text]).toBeTruthy();
    }
    expect(now[1]).toMatch(/^Today's share/);
    expect(now[3]).toMatch(/paused/);
  });

  it("leaves every other sentence alone", () => {
    expect(limitText("The showcase has used today's share.")).toBe("The showcase has used today's share.");
  });
});
