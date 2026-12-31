import { describe, expect, it } from "vitest";
import { captchaWords, type CaptchaResult } from "./browser-captcha";
import de from "./i18n/de";
import ja from "./i18n/ja";
import zhCN from "./i18n/zh-CN";

const result = (outcome: string, more: Partial<CaptchaResult> = {}): CaptchaResult => ({ outcome, provider: "", audio: false, tries: 1, picture: "", ...more });

describe("captchaWords", () => {
  it("says only that it worked when it did", () => {
    expect(captchaWords(result("solved", { audio: true }))).toEqual(["The captcha is solved."]);
  });
  it("names the ways that are left when it did not", () => {
    const words = captchaWords(result("failed", { audio: true, provider: "reCAPTCHA" }));
    expect(words[0]).toBe("The captcha is not solved.");
    expect(words[1]).toContain("listen");
    expect(captchaWords(result("failed", { provider: "hCaptcha" }))[1]).toContain("hcaptcha.com/accessibility");
    expect(captchaWords(result("declined"))).toHaveLength(2);
  });
  it("is translated for every outcome", () => {
    const outcomes = ["solved", "written", "none", "failed", "used_up", "blocked", "too_many", "declined", "no_vision", "unsupported", "off"];
    for (const outcome of outcomes)
      for (const provider of ["hCaptcha", "reCAPTCHA"])
        for (const word of captchaWords(result(outcome, { audio: true, provider }))) for (const t of [de, ja, zhCN]) expect(t[word as keyof typeof t], word).toBeTruthy();
  });
});
