/**
 * What is heard from this page: a voice message, or an answer read aloud. One at a time; pressing
 * the same one again pauses it, another one takes its place. An answer comes from the server in
 * pieces, and the next is fetched while one plays, so the voice begins with the first sentence.
 */
import { useSyncExternalStore } from "react";
import { api } from "../api";

export interface Playing {
  /** the message's id, with what of it is heard: `play:e1`, `read:e2` */
  key: string;
  state: "loading" | "playing" | "paused";
  /** seconds, for the eye */
  at: number;
}

interface Item {
  key: string;
  run: (alive: () => boolean) => Promise<void>;
  done: (error?: Error) => void;
}

/** A tenth of a second of nothing: played in a click, it opens the way for what comes later. */
const SILENCE = `data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAgD4AAAB9AAACABAAZGF0YQAAAAA=`;

export class Player {
  private sound: HTMLAudioElement | null = null;
  private state: Playing | null = null;
  private line: Item[] = [];
  private turn = 0;
  /** ends the wait for the sound that plays now */
  private cut: (() => void) | null = null;
  private listeners = new Set<() => void>();

  constructor(private speak: typeof api.speak = (...a) => api.speak(...a)) {}

  subscribe = (fn: () => void) => {
    this.listeners.add(fn);
    return () => void this.listeners.delete(fn);
  };
  now = (): Playing | null => this.state;

  private set(state: Playing | null): void {
    this.state = state;
    this.listeners.forEach((fn) => fn());
  }
  private element(): HTMLAudioElement {
    if (!this.sound) {
      const sound = (this.sound = new Audio());
      sound.addEventListener("timeupdate", () => {
        if (this.state && !sound.paused) this.set({ ...this.state, at: sound.currentTime });
      });
      // the headphones' button, or a call: the page says what is so
      sound.addEventListener("pause", () => {
        if (this.state?.state === "playing" && !sound.ended) this.set({ ...this.state, state: "paused" });
      });
      sound.addEventListener("play", () => {
        if (this.state?.state === "paused") this.set({ ...this.state, state: "playing" });
      });
    }
    return this.sound;
  }

  prime(): void {
    if (this.state) return;
    const sound = this.element();
    sound.src = SILENCE;
    void Promise.resolve(sound.play()).catch(() => undefined);
  }

  /** Plays, pauses or goes on; `run` only when it is not the one playing. */
  private press(key: string, run: Item["run"]): Promise<void> {
    const sound = this.element();
    if (this.state?.key === key) {
      if (this.state.state === "loading") this.stop();
      else if (this.state.state === "playing") sound.pause();
      else void sound.play();
      return Promise.resolve();
    }
    this.stop();
    return this.add(key, run);
  }

  private add(key: string, run: Item["run"]): Promise<void> {
    return new Promise((resolve, reject) => {
      this.line.push({ key, run, done: (error) => (error ? reject(error) : resolve()) });
      if (!this.state) void this.go();
    });
  }

  private async go(): Promise<void> {
    const mine = this.turn;
    for (let item = this.line.shift(); item; item = this.line.shift()) {
      this.set({ key: item.key, state: "loading", at: 0 });
      let error: Error | undefined;
      try {
        await item.run(() => mine === this.turn);
      } catch (e) {
        error = e as Error;
      }
      item.done(mine === this.turn ? error : undefined);
      if (mine !== this.turn) return;
    }
    this.set(null);
  }

  private async play(url: string, alive: () => boolean): Promise<void> {
    const sound = this.element();
    await new Promise<void>((resolve, reject) => {
      this.cut = resolve;
      sound.onended = () => resolve();
      sound.onerror = () => reject(new Error("The recording could not be played."));
      sound.src = url;
      Promise.resolve(sound.play()).then(
        () => {
          if (alive() && this.state?.state === "loading") this.set({ ...this.state, state: "playing" });
        },
        (e: Error) => (e.name === "AbortError" ? undefined : reject(e)),
      );
    });
  }

  /** A recording: once pressed it plays, pressed again it pauses. */
  toggle(key: string, url: string): Promise<void> {
    return this.press(key, (alive) => this.play(url, alive));
  }

  private reading(text: string, language: string, choice?: { voice: string; speed?: number }): Item["run"] {
    return async (alive) => {
      const load = (part: number) => {
        const piece = this.speak(text, part, language, choice);
        piece.catch(() => undefined); // told when its turn comes
        return piece;
      };
      let next = load(0);
      for (let part = 0, parts = 1; part < parts; part++) {
        const piece = await next;
        if (!alive()) return;
        parts = piece.parts;
        if (part >= parts) return; // nothing in it can be said
        if (part + 1 < parts) next = load(part + 1);
        const url = URL.createObjectURL(piece.sound);
        try {
          await this.play(url, alive);
        } finally {
          URL.revokeObjectURL(url);
        }
        if (!alive()) return;
      }
    };
  }

  /** An answer, because the person pressed its button. */
  read(key: string, text: string, language: string, choice?: { voice: string; speed?: number }): Promise<void> {
    return this.press(key, this.reading(text, language, choice));
  }
  /** An answer that is read by itself: after what is heard already. */
  readNext(key: string, text: string, language: string): Promise<void> {
    return this.add(key, this.reading(text, language));
  }

  stop(): void {
    this.turn++;
    const waiting = this.line;
    this.line = [];
    this.set(null);
    this.sound?.pause();
    this.cut?.();
    this.cut = null;
    waiting.forEach((item) => item.done());
  }
}

export const player = new Player();

export function usePlaying(key: string): Playing | null {
  const now = useSyncExternalStore(player.subscribe, player.now, player.now);
  return now?.key === key ? now : null;
}
