import { describe, expect, it } from "vitest";
import { heardWords, onEnter, staysOpen, type HeardOutcome } from "./browser-captcha-audio";
import de from "./i18n/de";
import ja from "./i18n/ja";
import zhCN from "./i18n/zh-CN";

const outcomes: HeardOutcome[] = ["ready", "solved", "again", "none", "no_audio", "refused", "gone", "failed"];

describe("listening to a captcha", () => {
  it("says nothing when the first recording is there: the focus is in the field, and that is read", () => {
    expect(heardWords("ready", "listen")).toBe("");
    expect(heardWords("ready", "another")).toBe("Another recording is ready.");
  });
  it("is translated for every outcome", () => {
    for (const outcome of outcomes)
      for (const step of ["listen", "another", "answer"] as const) {
        const word = heardWords(outcome, step);
        if (word) for (const t of [de, ja, zhCN]) expect(t[word as keyof typeof t], word).toBeTruthy();
      }
  });
  it("keeps the field while there is something to hear", () => {
    expect(outcomes.filter(staysOpen)).toEqual(["ready", "again", "failed"]);
  });
  it("plays with Enter in the empty field and sends what is typed", () => {
    expect(onEnter(" ", false)).toBe("play");
    expect(onEnter("7 3 1", false)).toBe("send");
    expect(onEnter("7 3 1", true)).toBe("play");
  });
});
