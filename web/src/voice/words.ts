import type { t } from "../i18n";
import type { CallEnd } from "./calling";
import type { News } from "./recorder";

type Words = typeof t;

/** "12 seconds", "2 minutes 5 seconds": a length as it is said. */
export function spokenLength(t: Words, seconds: number): string {
  const all = Math.max(1, Math.round(seconds));
  const [m, s] = [Math.floor(all / 60), all % 60];
  const minutes = m === 1 ? t("1 minute") : t("{n} minutes", { n: m });
  const rest = s === 1 ? t("1 second") : t("{n} seconds", { n: s });
  return m === 0 ? rest : s === 0 ? minutes : `${minutes} ${rest}`;
}

/** "0:12", for the eye. */
export const clock = (seconds: number): string => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

/** Why a recording has no words, or an answer no voice (docs/app.md, "Voice messages"). */
export function voiceReason(t: Words, code: string | undefined): string {
  switch (code) {
    case "silent":
      return t("Nothing was heard in this recording.");
    case "none":
      return t("No model for this is chosen. Choose one under Models.");
    case "key":
      return t("The service did not accept its key. Check it under Models.");
    case "model":
      return t("The service does not have the chosen model. Choose another one under Models.");
    case "busy":
      return t("The service has too much to do right now.");
    case "timeout":
      return t("The service took too long.");
    case "unreachable":
      return t("The service cannot be reached.");
    case "too_large":
      return t("The recording is too long for the service.");
    case "gone":
      return t("The recording is no longer there.");
    case "restart":
      return t("Puck was restarted in between.");
    default:
      return t("The service could not do it.");
  }
}

export function voiceNews(t: Words, news: News, detail = ""): string {
  switch (news) {
    case "sent":
      return t("Voice message sent.");
    case "discarded":
      return t("Recording discarded.");
    case "short":
      return t("Too short, nothing was sent. Hold the button while you speak, or press it once and press it again to send.");
    case "ready":
      return t("Nothing was recorded. The microphone is ready now.");
    case "interrupted":
      return t("The recording was interrupted. Nothing was sent; it waits above the message field.");
    case "limit":
      return t("Eight minutes are the most. The recording waits above the message field.");
    case "unsent":
      return t("The voice message was not sent and waits above the message field: {reason}", { reason: detail });
    case "insecure":
      return t("The browser gives a page the microphone only over https.");
    case "unsupported":
      return t("This browser cannot record.");
    case "denied":
      return t("The microphone is not allowed. Allow it in the browser and try again.");
    case "missing":
      return t("No microphone was found.");
    default:
      return t("The microphone could not be opened.");
  }
}

/** Why a call is over, when nobody hung up; and that its connection is gone. */
export function callNews(t: Words, news: CallEnd | "away"): string {
  switch (news) {
    case "away":
      return t("The connection is lost. Trying again for half a minute, with the microphone off.");
    case "lost":
      return t("The connection to the call was lost. What Puck was doing goes on, and the answer is in the chat.");
    case "replaced":
      return t("The call ended here because another one began.");
    case "gone":
      return t("The call ended because its chat was deleted.");
    case "server":
      return t("The call ended because Puck was stopped.");
    case "silence":
      return t("The call ended because nobody spoke for a while.");
    case "listen":
      return t("The call ended because speech is not recognised right now. Check it under Models.");
    case "speak":
      return t("The call ended because Puck's voice does not work right now. The answer is in the chat.");
    case "busy":
      return t("Another call is still on.");
    case "service":
      return t("The service for calls cannot be reached.");
    default:
      return voiceNews(t, news);
  }
}
