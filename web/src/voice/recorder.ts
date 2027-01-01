/**
 * One recording at a time for the whole page, whichever button began it. Holding, locking,
 * letting go and discarding are the buttons' (components/Voice.tsx); what becomes of the
 * recording is decided here: it is sent, it is gone because the person said so, or it is kept.
 * An interruption is not letting go: nothing is sent then and nothing is lost.
 */
import { useSyncExternalStore } from "react";
import { MicrophoneError, openMicrophone, type Take, type Why } from "./microphone";
import { player } from "./player";
import { takeReply } from "../replying";
import type { ReplyTo } from "../types";
import { cue, type Cue } from "./sounds";

/** The sync takes files up to 16 MB, and a minute has 1.9. */
export const MOST_SECONDS = 8 * 60;
/** Shorter is a slip of the finger. */
export const LEAST_SECONDS = 1;

export interface Kept {
  id: number;
  thread: string;
  blob: Blob;
  seconds: number;
  why: "interrupted" | "limit" | "unsent";
  /** what it answers, chosen before it was spoken */
  about?: ReplyTo;
  /** on its way to the server */
  sending: boolean;
  /** why it did not get there */
  detail?: string;
}

export interface VoiceState {
  phase: "idle" | "starting" | "recording";
  mode: "hold" | "locked";
  thread: string;
  kept: readonly Kept[];
}

export type News = "sent" | "discarded" | "short" | "ready" | "interrupted" | "limit" | "unsent" | Why;

export interface Hooks {
  open: (onLost: () => void) => Promise<Take>;
  cue: (name: Cue) => void;
  /** Brings it to the server and puts the message on the list of what goes out. */
  deliver: (item: Kept) => Promise<void>;
  /** A word to the person; never said while the microphone is open. */
  tell: (news: News, detail?: string) => void;
}

export class Recorder {
  private state: VoiceState = { phase: "idle", mode: "hold", thread: "", kept: [] };
  private take: Take | null = null;
  /** goes up with every recording, and when one that is still opening is not wanted any more */
  private turn = 0;
  private ids = 1;
  private clock: ReturnType<typeof setInterval> | undefined;
  private line: Promise<unknown> = Promise.resolve();
  private listeners = new Set<() => void>();

  constructor(public hooks: Hooks) {}

  subscribe = (fn: () => void) => {
    this.listeners.add(fn);
    return () => void this.listeners.delete(fn);
  };
  now = (): VoiceState => this.state;
  seconds = (): number => this.take?.seconds() ?? 0;

  private set(change: Partial<VoiceState>): void {
    this.state = { ...this.state, ...change };
    this.guard();
    this.listeners.forEach((fn) => fn());
  }

  async start(thread: string, mode: VoiceState["mode"]): Promise<void> {
    if (this.state.phase !== "idle") return;
    const mine = ++this.turn;
    this.set({ phase: "starting", mode, thread });
    let take: Take;
    try {
      take = await this.hooks.open(() => this.interrupt());
    } catch (e) {
      if (mine !== this.turn) return;
      this.set({ phase: "idle" });
      this.tell(e instanceof MicrophoneError ? e.why : "failed");
      return;
    }
    if (mine !== this.turn) {
      take.drop();
      if (this.state.phase === "idle") this.tell("ready");
      return;
    }
    this.take = take;
    this.set({ phase: "recording" });
    this.clock = setInterval(() => {
      if (this.seconds() >= MOST_SECONDS) this.interrupt("limit");
    }, 250);
  }

  /** From here on it runs without a finger. */
  lock(): void {
    if (this.state.phase === "idle" || this.state.mode === "locked") return;
    this.set({ mode: "locked" });
    this.hooks.cue("lock");
  }

  /** The microphone is closed; answers what was recording, or nothing. */
  private end(): Take | null {
    const take = this.take;
    this.take = null;
    this.turn++;
    clearInterval(this.clock);
    this.set({ phase: "idle" });
    return take;
  }

  /** The finger lets go, or the button is pressed once more. */
  send(): void {
    if (this.state.phase === "starting") {
      // the browser was still asking for the microphone; a locked one goes on opening
      if (this.state.mode === "hold") this.end();
      return;
    }
    if (this.state.phase !== "recording") return;
    if (this.seconds() < LEAST_SECONDS) {
      if (this.state.mode === "locked") return; // a double click: the first one began it
      this.end()?.drop();
      this.hooks.cue("short");
      this.tell("short");
      return;
    }
    const { thread } = this.state;
    const done = this.end()!.finish();
    this.hooks.cue("send");
    this.deliver(this.keep({ thread, ...done, about: takeReply(thread), why: "unsent", sending: true }));
  }

  discard(): void {
    if (this.state.phase === "idle") return;
    this.end()?.drop();
    this.hooks.cue("discard");
    this.tell("discarded");
  }

  /** A call, a hidden page, a touch the system took away: it stops and waits for the person. */
  interrupt(why: "interrupted" | "limit" = "interrupted"): void {
    if (this.state.phase === "idle") return;
    const { thread } = this.state;
    const take = this.end();
    if (!take) return;
    if (take.seconds() < LEAST_SECONDS) return take.drop();
    this.keep({ thread, ...take.finish(), about: takeReply(thread), why, sending: false });
    this.hooks.cue("kept");
    this.tell(why);
  }

  /** What there is to say waits until the microphone is closed. */
  private later: [News, string?][] = [];
  private tell(news: News, detail?: string): void {
    this.later.push([news, detail]);
    if (this.state.phase === "idle") this.later.splice(0).forEach((words) => this.hooks.tell(...words));
  }

  private keep(item: Omit<Kept, "id">): Kept {
    const kept = { ...item, id: this.ids++ };
    this.set({ kept: [...this.state.kept, kept] });
    return kept;
  }

  private patch(id: number, change: Partial<Kept>): void {
    this.set({ kept: this.state.kept.map((k) => (k.id === id ? { ...k, ...change } : k)) });
  }

  /** One after the other: two messages keep their order. */
  private deliver(item: Kept): void {
    this.line = this.line.then(async () => {
      if (!this.state.kept.some((k) => k.id === item.id)) return;
      try {
        await this.hooks.deliver(item);
        this.set({ kept: this.state.kept.filter((k) => k.id !== item.id) });
        this.tell("sent");
      } catch (e) {
        const detail = (e as Error).message;
        this.patch(item.id, { sending: false, why: "unsent", detail });
        this.hooks.cue("kept");
        this.tell("unsent", detail);
      }
    });
  }

  sendKept(id: number): void {
    const item = this.state.kept.find((k) => k.id === id && !k.sending);
    if (!item) return;
    this.patch(id, { sending: true, detail: undefined });
    this.hooks.cue("send");
    this.deliver(item);
  }

  dropKept(id: number): void {
    this.set({ kept: this.state.kept.filter((k) => k.id !== id) });
    this.hooks.cue("discard");
    this.tell("discarded");
  }

  /** Signed out: nothing that was said stays in this page. */
  forget(): void {
    this.end()?.drop();
    this.set({ kept: [] });
  }

  // ---- what takes the page away while something is only here
  private guarding = false;
  private hidden = () => {
    if (document.visibilityState === "hidden") this.interrupt();
  };
  private blurred = () => {
    if (this.state.phase === "recording" && this.state.mode === "hold") this.interrupt();
  };
  private leaving = (e: BeforeUnloadEvent) => e.preventDefault();
  private guard(): void {
    const on = this.state.phase !== "idle" || this.state.kept.length > 0;
    if (on === this.guarding || typeof document === "undefined") return;
    this.guarding = on;
    const change = on ? "addEventListener" : "removeEventListener";
    document[change]("visibilitychange", this.hidden);
    window[change]("blur", this.blurred);
    window[change]("beforeunload", this.leaving as EventListener);
  }
}

export const recorder = new Recorder({
  open: (onLost) => {
    // still in the click: later the browser would not let the answer be read aloud
    player.stop();
    player.prime();
    return openMicrophone(onLost);
  },
  cue,
  deliver: () => Promise.reject(new Error("Could not send")),
  tell: () => undefined,
});

export function useRecorder(): VoiceState {
  return useSyncExternalStore(recorder.subscribe, recorder.now, recorder.now);
}
