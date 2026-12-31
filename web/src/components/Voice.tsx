import { ArrowUp, Loader2, Lock, Mic, Pause, Play, Trash2, Volume2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type RefObject } from "react";
import { api, fileUrl, VoiceError } from "../api";
import { getLocale, localDetail, useT } from "../i18n";
import { useStore } from "../store";
import type { UserEvent } from "../types";
import { cx } from "../util";
import { player, usePlaying } from "../voice/player";
import { MOST_SECONDS, recorder, useRecorder } from "../voice/recorder";
import { clock, spokenLength, voiceReason } from "../voice/words";

/* Voice messages in the chat (docs/voice.md, section 7). The button works as in other
 * messengers: hold and speak, let go to send, up to lock, to the side to discard. A click, and
 * with it every key and every screen reader, begins a locked recording, and the same button in
 * the same place then sends it. */

/** Shorter than this is a click. */
const TAP_MS = 400;
const LOCK_PX = 60;
const DISCARD_PX = 80;
/** The click a browser sends after a touch belongs to the touch. */
const AFTER_MS = 350;

/** Whether the recording of this chat is under way: the message field makes room for it. */
export function useRecordingHere(thread: string | undefined): boolean {
  const state = useRecorder();
  return state.phase !== "idle" && state.thread === thread;
}

export function VoiceButton({ thread }: { thread: string }) {
  const t = useT();
  const { phase, mode } = useRecorder();
  const on = useRecordingHere(thread);
  const ref = useRef<HTMLButtonElement>(null);
  const press = useRef<{ x: number; y: number; at: number; id: number } | null>(null);
  const pressed = useRef(0);
  /** where the focus was when the key was pressed */
  const from = useRef<HTMLElement | null>(null);

  const toggle = useCallback(() => {
    if (recorder.now().phase !== "idle") return recorder.send();
    ref.current?.focus();
    void recorder.start(thread, "locked");
  }, [thread]);

  // from anywhere in the chat: Alt+R begins and sends, Escape discards
  useEffect(() => {
    const key = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape" && recorder.now().phase !== "idle") {
        e.preventDefault();
        e.stopPropagation();
        recorder.discard();
      } else if (e.code === "KeyR" && e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey && !document.querySelector('[aria-modal="true"]')) {
        e.preventDefault();
        if (e.repeat) return;
        if (recorder.now().phase === "idle") from.current = document.activeElement as HTMLElement | null;
        toggle();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [toggle]);

  // the chat is left: nothing records where nobody sees it
  useEffect(
    () => () => {
      if (recorder.now().thread === thread) recorder.interrupt();
    },
    [thread],
  );

  // over: back to where the person was, or to the button when the one that was pressed is gone
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !on) {
      const back = from.current;
      from.current = null;
      const now = document.activeElement;
      if (back?.isConnected && (now === ref.current || now === document.body)) back.focus();
      else if (now === document.body) ref.current?.focus();
    }
    was.current = on;
  }, [on]);

  const down = (e: PointerEvent) => {
    if (e.button !== 0 || phase !== "idle") return;
    press.current = { x: e.clientX, y: e.clientY, at: performance.now(), id: e.pointerId };
    ref.current?.focus();
    try {
      ref.current?.setPointerCapture(e.pointerId);
    } catch {
      /* the finger is up again already */
    }
    void recorder.start(thread, "hold");
  };
  const move = (e: PointerEvent) => {
    const p = press.current;
    if (!p || p.id !== e.pointerId) return;
    const [x, y] = [Math.abs(e.clientX - p.x), p.y - e.clientY];
    if (y < LOCK_PX && x < DISCARD_PX) return;
    over();
    // whichever way it went further
    if (y >= LOCK_PX && y >= x) recorder.lock();
    else recorder.discard();
  };
  const over = () => {
    press.current = null;
    pressed.current = performance.now();
  };
  const up = (e: PointerEvent) => {
    const p = press.current;
    if (p?.id !== e.pointerId) return;
    over();
    if (performance.now() - p.at < TAP_MS) recorder.lock();
    else recorder.send();
  };
  // taken away by the system: that is not letting go
  const cancel = (e: PointerEvent) => {
    if (press.current?.id !== e.pointerId) return;
    over();
    recorder.interrupt();
  };

  return (
    <button
      ref={ref}
      type="button"
      aria-label={on ? t("Send voice message") : t("Record a voice message")}
      aria-keyshortcuts="Alt+R"
      title={on ? t("Send voice message") : t("Record a voice message: hold and speak, or click (Alt+R)")}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={cancel}
      onLostPointerCapture={cancel}
      onContextMenu={(e) => e.preventDefault()}
      onKeyDown={(e: KeyboardEvent) => {
        // a key held down clicks again and again
        if (e.repeat && (e.key === "Enter" || e.key === " ")) e.preventDefault();
      }}
      onClick={() => {
        if (performance.now() - pressed.current > AFTER_MS) toggle();
      }}
      className={cx(
        "flex h-9 w-9 shrink-0 touch-none select-none items-center justify-center rounded-full transition [-webkit-touch-callout:none]",
        on ? "bg-rose-600 text-white" : "text-fg/70 hover:bg-surface-2",
        on && mode === "hold" && "scale-125",
      )}
    >
      {on && mode === "locked" ? <ArrowUp size={19} strokeWidth={2.5} /> : <Mic size={19} />}
    </button>
  );
}

/** In the place of the message field while a recording runs. No word of it is read out. */
export function RecordingBar() {
  const t = useT();
  const { phase, mode } = useRecorder();
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setSeconds(recorder.seconds()), 200);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <div className="flex min-h-[37px] min-w-0 flex-1 items-center gap-2 px-1">
      <span className="flex min-w-0 flex-1 items-center gap-2 text-[14px]">
        <span aria-hidden className={cx("h-2.5 w-2.5 shrink-0 rounded-full bg-rose-600", phase === "recording" && "animate-pulse")} />
        <span aria-hidden className="shrink-0 tabular-nums">
          {clock(seconds)}
          {seconds > MOST_SECONDS - 60 && ` / ${clock(MOST_SECONDS)}`}
        </span>
        <span className="truncate text-[12.5px] text-muted">
          {phase === "starting" ? t("Opening the microphone…") : mode === "hold" ? t("Up to lock, to the side to discard") : t("Recording")}
        </span>
      </span>
      {mode === "hold" ? (
        <Lock size={15} aria-hidden className="shrink-0 text-muted" />
      ) : (
        <button type="button" onClick={() => recorder.discard()} className="flex shrink-0 items-center gap-1 rounded-full bg-surface-2 px-3 py-1.5 text-[13px] hover:bg-border/60">
          <Trash2 size={14} aria-hidden /> {t("Discard")}
        </button>
      )}
    </div>
  );
}

/** Recordings that were not sent: interrupted, too long, or the server was away. */
export function KeptRecordings({ thread, field }: { thread: string; field: RefObject<HTMLTextAreaElement> }) {
  const t = useT();
  const kept = useRecorder().kept.filter((k) => k.thread === thread);
  if (!kept.length) return null;
  const button = "rounded-full bg-surface-2 px-3 py-1 text-[12.5px] hover:bg-border/60";
  return (
    <ul aria-label={t("Recordings not sent")} className="mb-1 space-y-1 px-1">
      {kept.map((k) => {
        const what = t("Voice message, {length}", { length: spokenLength(t, k.seconds) });
        const id = `kept-${k.id}`;
        return (
          <li key={k.id} className="flex flex-wrap items-center gap-2 rounded-2xl border border-border bg-surface px-3 py-2 text-[13px]">
            {k.sending ? <Loader2 size={15} aria-hidden className="animate-spin text-accent" /> : <Mic size={15} aria-hidden className="text-muted" />}
            <span id={id} className="min-w-0 flex-1">
              {what}
              <span className="block text-[12px] text-muted">
                {k.sending ? t("Sending…") : k.why === "unsent" ? t("Not sent: {reason}", { reason: localDetail(k.detail ?? "") }) : k.why === "limit" ? t("Eight minutes are the most. Not sent yet.") : t("Interrupted, not sent.")}
              </span>
            </span>
            {!k.sending && (
              <>
                <button
                  type="button"
                  className={button}
                  aria-describedby={id}
                  onClick={() => {
                    recorder.sendKept(k.id);
                    field.current?.focus();
                  }}
                >
                  {t("Send")}
                </button>
                <button
                  type="button"
                  className={button}
                  aria-describedby={id}
                  onClick={() => {
                    recorder.dropKept(k.id);
                    field.current?.focus();
                  }}
                >
                  {t("Discard")}
                </button>
              </>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** A voice message in the chat: pressing it plays, pressing again pauses. The words stand below. */
export function VoiceBubble({ event }: { event: UserEvent }) {
  const t = useT();
  const { toast } = useStore();
  const [busy, setBusy] = useState(false);
  const file = (event.files ?? []).find((f) => f.voice);
  const key = `play:${event.id}`;
  const playing = usePlaying(key);
  const touched = useRef<{ x: number; y: number } | null>(null);
  if (!file) return null;
  const here = !file.gone && file.kind !== "remote" && !!file.path;
  const length = spokenLength(t, file.seconds ?? 0);
  const play = () => {
    if (!here) return;
    player.toggle(key, fileUrl(file.path)).catch(() => toast("The recording could not be played."));
  };
  const act = async (what: () => Promise<unknown>) => {
    if (busy) return;
    setBusy(true);
    try {
      await what();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const step = event.voice;
  const failed = step === "failed" || step === "silent" || step === "stopped";
  const active = playing?.state === "playing" || playing?.state === "loading";
  const small = "rounded-full px-2 py-0.5 text-[12px] font-medium text-muted hover:bg-surface-2";
  return (
    <>
      <div
        // beside the button a finger or the mouse may press anywhere on it; a screen reader has the button
        onPointerDown={(e) => (touched.current = { x: e.clientX, y: e.clientY })}
        onPointerUp={(e) => {
          const at = touched.current;
          touched.current = null;
          if (!at || e.button !== 0 || (e.target as Element).closest("button")) return;
          if (Math.hypot(e.clientX - at.x, e.clientY - at.y) < 8 && (window.getSelection()?.isCollapsed ?? true)) play();
        }}
        className={cx("bubble-user max-w-full rounded-[20px] bg-bubble-user px-3 py-2.5 text-bubble-user-fg", here && "cursor-pointer")}
      >
        {here ? (
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={play}
              aria-label={active ? t("Pause voice message, {length}", { length }) : t("Play voice message, {length}", { length })}
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-bubble-user-fg/15"
            >
              {playing?.state === "loading" ? <Loader2 size={17} className="animate-spin" /> : active ? <Pause size={17} fill="currentColor" strokeWidth={0} /> : <Play size={17} fill="currentColor" strokeWidth={0} />}
            </button>
            <span aria-hidden className="h-1 w-28 overflow-hidden rounded-full bg-bubble-user-fg/20">
              <span className="block h-full bg-bubble-user-fg/70" style={{ width: `${Math.min(100, ((playing?.at ?? 0) / Math.max(1, file.seconds ?? 1)) * 100)}%` }} />
            </span>
            <span aria-hidden className="text-[12.5px] tabular-nums">{clock(playing ? playing.at : (file.seconds ?? 0))}</span>
          </div>
        ) : (
          <div className="flex items-center gap-1.5 text-[12.5px] opacity-80">
            <Mic size={14} aria-hidden /> {file.gone ? t("Voice message, {length}. The recording is deleted.", { length }) : t("Voice message, {length}. The recording is not on the server yet.", { length })}
          </div>
        )}
        {event.text && <div className="md mt-1.5 text-[15px] leading-[1.45] whitespace-pre-wrap break-words">{event.text}</div>}
      </div>
      {step === "hearing" && (
        <p className="mt-1 flex items-center gap-1.5 text-[12.5px] text-muted">
          <Loader2 size={12} aria-hidden className="animate-spin" /> {t("The words are being recognised…")}
        </p>
      )}
      {failed && (
        <p id={`voice-${event.id}`} className="mt-1 text-right text-[12.5px] text-muted">
          {step === "stopped" ? t("Stopped before the words were there.") : voiceReason(t, event.voice_code)}
        </p>
      )}
      {here && step !== "hearing" && (
        <div className="mt-0.5 flex gap-1">
          {failed && (
            <button type="button" disabled={busy} className={small} aria-describedby={`voice-${event.id}`} onClick={() => void act(() => api.hearAgain(event.thread, event.id))}>
              {t("Try again")}
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            className={small}
            onClick={() => {
              if (!window.confirm(event.text ? t("Delete this recording on every device? Its words stay.") : t("Delete this recording on every device? It has no words yet."))) return;
              if (playing) player.stop();
              void act(() => api.deleteRecording(event.thread, event.id));
            }}
          >
            {t("Delete recording")}
          </button>
        </div>
      )}
    </>
  );
}

/** Under an answer, when a voice is chosen on the page Models. */
export function ReadAloudButton({ id, text, held }: { id: string; text: string; held: boolean }) {
  const t = useT();
  const { toast } = useStore();
  const key = `read:${id}`;
  const playing = usePlaying(key);
  const active = playing?.state === "playing" || playing?.state === "loading";
  return (
    <span className="inline-flex items-center gap-1.5">
      <button
        type="button"
        aria-label={active ? t("Pause reading aloud") : playing ? t("Go on reading aloud") : t("Read this answer aloud")}
        title={active ? t("Pause reading aloud") : t("Read this answer aloud")}
        onClick={() =>
          player.read(key, text, getLocale()).catch((e: Error) => toast(e instanceof VoiceError ? voiceReason(t, e.code) : t("The answer could not be read aloud.")))
        }
        className={cx("flex h-7 w-7 items-center justify-center rounded-full transition hover:bg-surface-2", playing ? "text-accent" : "text-muted")}
      >
        {active ? <Pause size={14} /> : <Volume2 size={14} />}
      </button>
      {held && !playing && <span className="text-[11.5px] text-muted">{t("Not read aloud by itself: it is very personal.")}</span>}
    </span>
  );
}
