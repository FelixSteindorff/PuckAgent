import { ChevronRight, Play } from "lucide-react";
import { useId } from "react";
import { getLocale, useT } from "../i18n";
import type { SettingsView } from "../types";
import { useStore } from "../store";
import { VoiceError } from "../api";
import { cannotRecord } from "../voice/microphone";
import { player } from "../voice/player";
import { setReadAloud, useReadAloud, type ReadAloud } from "../voice/reading";
import { CALL_CUES, cue, CUES, type Cue } from "../voice/sounds";
import { voiceNews, voiceReason } from "../voice/words";

/** *Settings → Voice messages*: what is read aloud here, how long recordings stay, the sounds. */
export function VoiceSettings({ voice, onKeep, onModels }: { voice: NonNullable<SettingsView["voice"]>; onKeep: (days: number) => void; onModels: () => void }) {
  const t = useT();
  const { toast } = useStore();
  const aloud = useReadAloud();
  const [aloudId, keepId, aloudHint, keepHint] = [useId(), useId(), useId(), useId()];
  const cannot = cannotRecord();
  const keep: Record<string, string> = {
    "0": t("Not at all"),
    "7": t("7 days"),
    "30": t("30 days"),
    "365": t("1 year"),
    "-1": t("Always"),
  };
  const read: Record<ReadAloud, string> = {
    never: t("Never"),
    spoken: t("When I sent a voice message"),
    always: t("Always"),
  };
  const sounds: Record<Cue, string> = {
    start: t("Recording begins, speak now"),
    lock: t("Locked, it goes on without a finger"),
    send: t("Sent"),
    discard: t("Discarded"),
    short: t("Too short, nothing was sent"),
    kept: t("Interrupted or not sent, the recording waits"),
    call: t("The call is on, speak now"),
    lost: t("The connection of a call is lost"),
    hangup: t("The call is over"),
  };
  const select = "rounded-2xl bg-surface-2 px-3 py-2 text-[13.5px] outline-none";
  const hint = "block text-[12px] text-muted leading-snug";
  return (
    <>
      {(!voice.listen || !voice.speak) && (
        <button type="button" onClick={onModels} className="flex w-full items-center justify-between gap-2 text-left text-[13.5px]">
          <span className="text-muted">
            {!voice.listen && !voice.speak
              ? t("Choose under Models what recognises speech and what reads aloud. Until then there are no voice messages.")
              : voice.listen
                ? t("No voice for reading aloud is chosen. Choose one under Models.")
                : t("Nothing that recognises speech is chosen, so there is no button for voice messages. Choose it under Models.")}
          </span>
          <ChevronRight size={14} aria-hidden className="shrink-0 text-muted" />
        </button>
      )}
      {voice.listen && cannot && <p className="text-[12.5px] text-muted">{voiceNews(t, cannot)}</p>}
      {voice.speak && (
        <>
          <div className="flex items-center justify-between gap-3">
            <label htmlFor={aloudId} className="text-[13.5px]">
              {t("Read answers aloud")}
              <span id={aloudHint} className={hint}>
                {t("On this device. A screen reader is not also told the text then. Something very personal is only read when you press its button.")}
              </span>
            </label>
            <select id={aloudId} aria-describedby={aloudHint} value={aloud} onChange={(e) => setReadAloud(e.target.value as ReadAloud)} className={select}>
              {(Object.keys(read) as ReadAloud[]).map((k) => (
                <option key={k} value={k}>
                  {read[k]}
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            onClick={() =>
              player
                .read("read:sample", t("This is how your answers sound."), getLocale())
                .catch((e: Error) => toast(e instanceof VoiceError ? voiceReason(t, e.code) : t("The answer could not be read aloud.")))
            }
            className="flex items-center gap-1.5 text-[13.5px] text-accent"
          >
            <Play size={14} aria-hidden /> {t("Hear the voice")}
          </button>
        </>
      )}
      <div className="flex items-center justify-between gap-3">
        <label htmlFor={keepId} className="text-[13.5px]">
          {t("Keep recordings")}
          <span id={keepHint} className={hint}>
            {t("For all your devices. The words always stay. A backup of the server keeps its recordings.")}
          </span>
        </label>
        <select
          id={keepId}
          aria-describedby={keepHint}
          value={voice.keep_days}
          onChange={(e) => {
            const days = Number(e.target.value);
            const gone = voice.would_go[e.target.value] ?? 0;
            const ask = gone === 1 ? t("1 recording is older and is deleted at once, on every device. Its words stay.") : t("{n} recordings are older and are deleted at once, on every device. Their words stay.", { n: gone });
            if (gone > 0 && !window.confirm(ask)) return;
            onKeep(days);
          }}
          className={select}
        >
          {["0", "7", "30", "365", "-1"].map((k) => (
            <option key={k} value={k}>
              {keep[k]}
            </option>
          ))}
        </select>
      </div>
      <div>
        <h3 className="text-[13.5px]">{t("The sounds of a recording and of a call")}</h3>
        <ul className="mt-1.5 flex flex-wrap gap-1.5">
          {[...CUES, ...CALL_CUES].map((name) => (
            <li key={name}>
              <button type="button" onClick={() => cue(name)} className="rounded-full bg-surface-2 px-3 py-1 text-[12.5px] hover:bg-border/60">
                {sounds[name]}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </>
  );
}
