/**
 * Listening to a captcha (docs/browser.md): the calls, and what is said about how it went.
 * The person hears the recording and types it in themselves. Drawn by
 * `components/BrowserCaptchaListen.tsx`.
 */
import { request } from "./api";

export type HeardOutcome = "ready" | "solved" | "again" | "none" | "no_audio" | "refused" | "gone" | "failed";
export interface Heard {
  outcome: HeardOutcome;
  /** the recording, MP3 in base64, with `ready` */
  sound: string;
}

const post = (thread: string, what: string, body: unknown) =>
  request<Heard>(`/api/browser/${encodeURIComponent(thread)}/captcha/${what}`, { method: "POST", body: JSON.stringify(body), cache: "no-store" });
export const listenApi = {
  listen: (thread: string, another: boolean) => post(thread, "listen", { another }),
  answer: (thread: string, text: string) => post(thread, "answer", { text }),
};

const SAID: Record<Exclude<HeardOutcome, "ready" | "failed">, string> = {
  solved: "The captcha is solved.",
  again: "That was not enough yet. A new recording is ready.",
  none: "There is no captcha to listen to here any more.",
  no_audio: "This captcha has no version to listen to.",
  refused: "The captcha’s provider does not give this browser a recording right now. Try again later, or open the page on your own device.",
  gone: "The captcha closed or ran out. Start again.",
};

/** What to tell the person; English keys. `step`: what they had just asked for. */
export function heardWords(outcome: HeardOutcome, step: "listen" | "another" | "answer"): string {
  if (outcome === "ready") return step === "another" ? "Another recording is ready." : "";
  if (outcome === "failed") return step === "answer" ? "The answer could not be typed in. Try again." : "The recording could not be fetched. Try again.";
  return SAID[outcome];
}

/** Whether there is still something to listen to afterwards. */
export const staysOpen = (outcome: HeardOutcome): boolean => outcome === "ready" || outcome === "again" || outcome === "failed";

/** What Enter does in the field: play, or send what is typed. */
export const onEnter = (text: string, ctrl: boolean): "play" | "send" => (ctrl || !text.trim() ? "play" : "send");

export function soundUrl(base64: string): string {
  return URL.createObjectURL(new Blob([Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))], { type: "audio/mpeg" }));
}
