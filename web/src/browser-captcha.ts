/**
 * Help with a captcha for a person who cannot see it (docs/browser.md): the call, and what is
 * said about how it went. Drawn by `components/BrowserCaptcha.tsx`.
 */
import { request } from "./api";
import type { ConnectionsData } from "./types";

export interface CaptchaHere {
  provider: string;
  /** it has a version to listen to */
  audio: boolean;
  /** its recording can be played here (`browser-captcha-audio.ts`) */
  listen: boolean;
  /** help with captchas is switched on */
  help: boolean;
}
export interface CaptchaResult extends Pick<CaptchaHere, "provider" | "audio"> {
  outcome: string;
  tries: number;
  /** what the picture shows, in words, when it was not solved */
  picture: string;
}

export const captchaApi = {
  solve: (thread: string) => request<CaptchaResult>(`/api/browser/${encodeURIComponent(thread)}/captcha`, { method: "POST" }),
  allow: (enabled: boolean, captcha_help: boolean) =>
    request<ConnectionsData["browser"]>("/api/connections/browser", { method: "PUT", body: JSON.stringify({ enabled, captcha_help }) }),
};

const SAID: Record<string, string> = {
  solved: "The captcha is solved.",
  written: "The characters are typed in. Send the form now; if they were wrong, the page shows a new captcha.",
  none: "There is no captcha here that {name} knows.",
  failed: "The captcha is not solved.",
  used_up: "Three tries on this site did not work. {name} does not try again for now.",
  blocked: "This site has turned the browser away. {name} does not try it again today.",
  too_many: "Enough captchas were solved on this site for now.",
  declined: "The model declined to solve this captcha.",
  no_vision: "The model in use does not take pictures, so it cannot see the captcha.",
  unsupported: "This kind of captcha needs something {name} does not do, such as dragging.",
  off: "Help with captchas is switched off.",
};
const DONE = ["solved", "written", "none", "off"];

/** What to tell the person, in order: how it went, then the ways that are left. English keys. */
export function captchaWords(result: CaptchaResult): string[] {
  const words = [SAID[result.outcome] ?? "The captcha is not solved."];
  if (DONE.includes(result.outcome)) return words;
  if (result.audio && result.provider === "reCAPTCHA") words.push("There is a version to listen to: press “Listen to the captcha”.");
  else if (result.audio) words.push("There is a version to listen to. Its sound plays on the server, not here: open the page on your own device for it.");
  if (result.provider === "hCaptcha") words.push("hCaptcha lets blind people through on request: hcaptcha.com/accessibility.");
  words.push("Or ask the people behind the site for another way.");
  return words;
}
