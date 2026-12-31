import { Ear, Loader2 } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { heardWords, listenApi, onEnter, soundUrl, staysOpen, type Heard } from "../browser-captcha-audio";
import { useT } from "../i18n";

const SLOW = 0.7;

/**
 * The captcha's own recording, for the person who has the page. Made for a screen reader: the
 * focus goes into the field once and stays there, Enter plays, no button changes its name
 * while the recording runs, and nothing is announced into it.
 */
export function CaptchaListen({ thread, here, className, say, onListening }: { thread: string; here: boolean; className: string; say: (words: string) => void; onListening: (on: boolean) => void }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [used, setUsed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [slow, setSlow] = useState(false);
  const [text, setText] = useState("");
  const [words, setWords] = useState("");
  const player = useRef<HTMLAudioElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const url = useRef("");
  const working = useRef(false);
  const alive = useRef(true);
  const id = useId();

  /** The recording leaves the page's memory. */
  const drop = useCallback(() => {
    player.current?.pause();
    player.current?.removeAttribute("src");
    if (url.current) URL.revokeObjectURL(url.current);
    url.current = "";
  }, []);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      drop();
      onListening(false);
    };
    // once, when it goes: given back, closed
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // drawn with the panel, which is there first
  useEffect(() => {
    if (open) field.current?.focus();
  }, [open]);

  if (!here && !used) return null;

  const tell = (line: string) => {
    setWords(line);
    if (line) say(line);
  };
  const close = () => {
    drop();
    onListening(false);
    setText("");
    // before the field goes and would take the focus along
    if (open) opener.current?.focus();
    setOpen(false);
  };
  const take = (heard: Heard, step: "listen" | "another" | "answer") => {
    if (heard.outcome === "ready" && player.current) {
      drop();
      url.current = soundUrl(heard.sound);
      player.current.src = url.current;
      onListening(true);
      setOpen(true);
    }
    if (!staysOpen(heard.outcome)) close();
    tell(t(heardWords(heard.outcome, step)));
  };
  const ask = async (job: () => Promise<void>) => {
    if (working.current) return; // not disabled meanwhile: that would take the focus away
    working.current = true;
    setBusy(true);
    try {
      await job();
    } catch (e) {
      if (alive.current) tell(t((e as Error).message));
    } finally {
      working.current = false;
      if (alive.current) setBusy(false);
    }
  };
  const listen = (step: "listen" | "another") =>
    ask(async () => {
      setUsed(true);
      setWords("");
      player.current?.pause();
      say(t("Fetching the recording…"));
      const heard = await listenApi.listen(thread, step === "another");
      if (alive.current) take(heard, step);
    });
  const send = () =>
    ask(async () => {
      player.current?.pause();
      setWords("");
      const heard = await listenApi.answer(thread, text.trim());
      if (!alive.current) return;
      if (heard.outcome !== "again") return take(heard, "answer");
      // the old recording is no use any more
      drop();
      setText("");
      const next = await listenApi.listen(thread, false);
      if (!alive.current) return;
      if (next.outcome === "ready") {
        take(next, "listen");
        tell(t(heardWords("again", "answer")));
      } else take(next, "listen");
    });
  const start = () => {
    const audio = player.current;
    if (!audio || !url.current) return;
    audio.currentTime = 0;
    void run(audio);
  };
  const run = async (audio: HTMLAudioElement) => {
    audio.defaultPlaybackRate = audio.playbackRate = slow ? SLOW : 1;
    try {
      await audio.play();
    } catch (e) {
      // stopped by the next press is no error
      if (alive.current && (e as Error).name !== "AbortError") tell(t("The recording cannot be played here."));
    }
  };
  const enter = (ctrl: boolean) => (onEnter(text, ctrl) === "play" ? start() : void send());

  return (
    <div className="mt-3 space-y-2">
      <button ref={opener} type="button" className={className} aria-expanded={open} aria-disabled={busy || undefined} onClick={() => (open ? close() : void listen("listen"))}>
        {busy && !open ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Ear size={14} aria-hidden />} {t("Listen to the captcha")}
      </button>
      <audio ref={player} preload="auto" hidden />
      {open && (
        <form
          aria-label={t("Listen to the captcha")}
          className="space-y-2 rounded-xl border border-border px-3 py-2"
          onSubmit={(e) => {
            e.preventDefault();
            enter(false);
          }}
        >
          <p className="text-[12.5px] text-muted">{t("You listen and type it in yourself. The recording comes from the captcha’s provider and is not kept.")}</p>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className={className} onClick={start}>
              {t("Play from the beginning")}
            </button>
            <button
              type="button"
              className={className}
              onClick={() => {
                const audio = player.current;
                if (!audio || !url.current) return;
                if (audio.paused) void run(audio);
                else audio.pause();
              }}
            >
              {t("Pause or continue")}
            </button>
            <label className="flex items-center gap-1.5 text-[13px]">
              <input
                type="checkbox"
                checked={slow}
                onChange={(e) => {
                  setSlow(e.target.checked);
                  if (player.current) player.current.defaultPlaybackRate = player.current.playbackRate = e.target.checked ? SLOW : 1;
                }}
              />
              {t("Slower")}
            </label>
          </div>
          <div>
            <label htmlFor={id} className="text-[14px] font-medium">
              {t("What you hear")}
            </label>
            <input
              ref={field}
              id={id}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key !== "Enter" || e.nativeEvent.isComposing || !(e.ctrlKey || e.metaKey)) return;
                e.preventDefault();
                enter(true);
              }}
              aria-describedby={`${id}-how`}
              maxLength={200}
              autoComplete="off"
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              className="mt-0.5 block w-full rounded-xl border border-border bg-surface px-3 py-2 text-[15px]"
            />
            <p id={`${id}-how`} className="mt-1 text-[12.5px] text-muted">
              {t("Enter plays the recording while the field is empty, and sends what you typed. Ctrl and Enter plays it again at any time.")}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={className} aria-disabled={busy || !text.trim() || undefined} onClick={() => text.trim() && void send()}>
              {t("Send the answer")}
            </button>
            <button type="button" className={className} aria-disabled={busy || undefined} onClick={() => void listen("another")}>
              {t("Another recording")}
            </button>
          </div>
        </form>
      )}
      {words && <p className="text-[13.5px]">{words}</p>}
    </div>
  );
}
