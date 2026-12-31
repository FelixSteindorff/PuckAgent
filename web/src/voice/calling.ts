/**
 * A call with Puck from this page (docs/voice.md). The sound goes over WebRTC to the voice
 * service of one's own server; what is said there comes back over the page's socket as states.
 * One call for the whole page, whichever screen is open. While the connection is away the
 * microphone is closed, and muting closes it too.
 */
import { useSyncExternalStore } from "react";
import { api, RequestError } from "../api";
import type { CallNews } from "../types";
import { cannotRecord, MicrophoneError, type Why } from "./microphone";
import { player } from "./player";
import { recorder } from "./recorder";
import { cue, type Cue } from "./sounds";

/** The server waits as long for a device that is away. */
const AWAY_MS = 30_000;
const AGAIN_MS = 2000;
/** The way of the sound stands within this time, or it does not. */
const LINK_MS = 12_000;
/** Addresses for the offer are there at once; a search that finds no more is not waited for. */
const GATHER_MS = 1500;
/** The voice service takes a device for gone after three seconds without a sign. */
const PING_MS = 1000;

export type CallEnd = "gone" | "lost" | "replaced" | "server" | "silence" | "listen" | "speak" | "service" | "busy" | Why;

export interface CallState {
  phase: "idle" | "opening" | "on" | "away";
  thread: string;
  /** what Puck does, for the eye */
  doing: "" | "listening" | "thinking";
  muted: boolean;
  /** a question that was read to its end and may be answered here with a yes */
  ready: { card: string; seen: string } | null;
  /** one that takes a passkey or the PIN; `yes`: they said yes, so that comes up now */
  proof: { card: string; yes: boolean } | null;
  /** it is open. A screen reader reads it, so the microphone is closed for that long */
  confirming: boolean;
}

/** One connection for the sound. */
export interface Link {
  offer: string;
  /** Takes the answer; done when sound can go both ways. */
  answer: (sdp: string) => Promise<void>;
  microphone: (track: MediaStreamTrack | null) => Promise<void>;
  close: () => void;
}

export interface CallHooks {
  link: (onLost: () => void) => Promise<Link>;
  open: () => Promise<MediaStream>;
  cue: (name: Cue) => void;
  /** Said once: why a call ended by itself, or that the connection is gone. */
  tell: (news: CallEnd | "away") => void;
}

const IDLE: CallState = { phase: "idle", thread: "", doing: "", muted: false, ready: null, proof: null, confirming: false };

export class Calling {
  private state = IDLE;
  private id = "";
  private link: Link | null = null;
  private stream: MediaStream | null = null;
  /** goes up when a call begins or ends: what was started before then is not wanted any more */
  private turn = 0;
  private listeners = new Set<() => void>();

  constructor(public hooks: CallHooks) {}

  subscribe = (fn: () => void) => {
    this.listeners.add(fn);
    return () => void this.listeners.delete(fn);
  };
  now = (): CallState => this.state;

  private set(change: Partial<CallState>): void {
    this.state = { ...this.state, ...change };
    this.listeners.forEach((fn) => fn());
  }

  async start(thread: string, language: string): Promise<void> {
    if (this.state.phase !== "idle") return;
    const mine = ++this.turn;
    this.set({ ...IDLE, phase: "opening", thread });
    try {
      // first the microphone: without it there is no call, and the browser may ask for it
      await this.microphone(mine);
      await this.connect(mine, (sdp) => api.call(thread, sdp, language));
    } catch (e) {
      if (mine === this.turn) this.over(reason(e));
      return;
    }
    if (mine !== this.turn) return;
    this.set({ phase: "on" });
    this.hooks.cue("call");
    window.addEventListener("pagehide", this.hangUp);
  }

  private async microphone(mine: number): Promise<void> {
    const stream = await this.hooks.open();
    if (mine !== this.turn || this.closed || this.stream) return stream.getTracks().forEach((track) => track.stop());
    this.stream = stream;
    const [track] = stream.getAudioTracks();
    // unplugged, or the system took it: `stop` from here does not come this way
    if (track) track.onended = () => {
      if (this.stream !== stream) return;
      this.toggleMuted();
      this.hooks.tell("missing");
    };
    await this.link?.microphone(track ?? null);
  }

  private get closed(): boolean {
    return this.state.muted || this.state.confirming;
  }

  private closeMicrophone(): void {
    this.stream?.getTracks().forEach((track) => track.stop());
    this.stream = null;
    void this.link?.microphone(null).catch(() => undefined);
  }

  private unlink(): void {
    this.link?.close();
    this.link = null;
  }

  private async connect(mine: number, ask: (sdp: string) => Promise<{ id?: string; sdp: string }>): Promise<void> {
    const link = await this.hooks.link(() => {
      if (this.link === link && this.state.phase === "on") void this.lost();
    });
    try {
      if (mine !== this.turn) throw new Error("over");
      const answer = await ask(link.offer);
      if (mine !== this.turn) {
        // hung up while the server was still answering
        if (answer.id) void api.duringCall(answer.id, "hang-up").catch(() => undefined);
        throw new Error("over");
      }
      if (answer.id) this.id = answer.id;
      await link.microphone(this.stream?.getAudioTracks()[0] ?? null);
      await link.answer(answer.sdp);
      if (mine !== this.turn) throw new Error("over");
      this.link = link;
    } catch (e) {
      link.close();
      throw e;
    }
  }

  /** The connection is gone: the microphone closes, and for half a minute it tries again. */
  private async lost(): Promise<void> {
    const mine = this.turn;
    const until = performance.now() + AWAY_MS;
    this.closeMicrophone();
    this.unlink();
    this.set({ phase: "away", doing: "" });
    this.hooks.cue("lost");
    this.hooks.tell("away");
    while (mine === this.turn) {
      try {
        await this.connect(mine, (sdp) => api.duringCall(this.id, "offer", { sdp }));
        if (!this.closed) await this.microphone(mine);
        if (mine !== this.turn) return;
        if (this.state.confirming) this.tellConfirming();
        this.set({ phase: "on" });
        this.hooks.cue("call");
        return;
      } catch (e) {
        if (mine !== this.turn) return;
        this.unlink();
        const over = e instanceof RequestError && e.status === 404;
        if (over || e instanceof MicrophoneError || performance.now() > until) {
          this.end(over ? "lost" : reason(e));
          return;
        }
      }
      await new Promise((resolve) => setTimeout(resolve, AGAIN_MS));
    }
  }

  /** What the server says of a call: this page's, or another one's. */
  news(news: CallNews): void {
    if (!this.id || news.id !== this.id || this.state.phase === "idle") return;
    if (news.state === "end") this.over(news.reason === "hung_up" ? null : (news.reason as CallEnd));
    else if (news.state === "ready") this.set({ ready: { card: news.card ?? "", seen: news.seen ?? "" } });
    else if (news.state === "proof") this.set({ proof: { card: news.card ?? "", yes: !!news.yes } });
    else if (news.state === "card_over") {
      const { ready, proof } = this.state;
      this.set({ ready: ready?.card === news.card ? null : ready, proof: proof?.card === news.card ? null : proof });
    }
    else if (news.state !== "away") this.set({ doing: news.state === "on" ? "" : news.state });
  }

  toggleMuted(): void {
    if (this.state.phase === "idle") return;
    const muted = !this.state.muted;
    this.set({ muted });
    if (muted) this.closeMicrophone();
    else this.listen();
  }

  private listen(): void {
    if (this.closed || this.state.phase !== "on") return;
    const mine = this.turn;
    this.microphone(mine).catch(() => mine === this.turn && this.set({ muted: true }));
  }

  /** `ask` shows what confirms the question. The call goes on meanwhile: the server waits with
   *  what is new, and nothing a screen reader says goes into the microphone. */
  async confirm<T>(ask: (card: string) => Promise<T>): Promise<T | undefined> {
    const { proof, confirming } = this.state;
    if (!proof || confirming) return;
    const mine = this.turn;
    this.set({ confirming: true, proof: { ...proof, yes: false } });
    this.closeMicrophone();
    this.tellConfirming();
    try {
      return await ask(proof.card);
    } finally {
      if (mine === this.turn) {
        this.set({ confirming: false });
        this.tellConfirming();
        this.listen();
      }
    }
  }

  private tellConfirming(): void {
    void api.duringCall(this.id, "output", { confirming: this.state.confirming }).catch(() => undefined);
  }

  yes(): Promise<unknown> {
    const { ready } = this.state;
    if (!ready) return Promise.resolve();
    this.set({ ready: null });
    return api.duringCall(this.id, "yes", ready);
  }

  hangUp = (): void => {
    if (this.state.phase !== "idle") this.end(null);
  };

  /** Ends it here and says so to the server. */
  private end(why: CallEnd | null): void {
    if (this.id) void api.duringCall(this.id, "hang-up").catch(() => undefined);
    this.over(why);
  }

  /** `null`: the person hung up. */
  private over(why: CallEnd | null): void {
    this.turn++;
    this.closeMicrophone();
    this.unlink();
    this.id = "";
    window.removeEventListener("pagehide", this.hangUp);
    this.set(IDLE);
    this.hooks.cue("hangup");
    if (why) this.hooks.tell(why);
  }
}

function reason(e: unknown): CallEnd {
  if (e instanceof MicrophoneError) return e.why;
  if (e instanceof RequestError && e.status === 503) return (e.code || "service") as CallEnd;
  return "lost";
}

/** Why this page cannot make a call at all; empty when it can. */
export function cannotCall(): "" | "insecure" | "unsupported" {
  return cannotRecord() || (typeof RTCPeerConnection === "function" ? "" : "unsupported");
}

async function openForCall(): Promise<MediaStream> {
  const cannot = cannotCall();
  if (cannot) throw new MicrophoneError(cannot);
  try {
    return await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
  } catch (e) {
    const name = (e as DOMException).name;
    throw new MicrophoneError(name === "NotAllowedError" ? "denied" : name === "NotFoundError" ? "missing" : "failed");
  }
}

async function overWebRtc(onLost: () => void): Promise<Link> {
  // no server on the internet is asked for this device's address
  const pc = new RTCPeerConnection({ iceServers: [] });
  const sender = pc.addTransceiver("audio", { direction: "sendrecv" }).sender;
  const pings = pc.createDataChannel("pings");
  const timer = setInterval(() => pings.readyState === "open" && pings.send("ping"), PING_MS);
  const sound = new Audio();
  sound.autoplay = true;
  pc.ontrack = (e) => {
    sound.srcObject = e.streams[0] ?? new MediaStream([e.track]);
    void Promise.resolve(sound.play()).catch(() => undefined);
  };
  const close = () => {
    clearInterval(timer);
    pc.onconnectionstatechange = null;
    pc.close();
    sound.srcObject = null;
  };
  try {
    await pc.setLocalDescription(await pc.createOffer());
    await new Promise<void>((resolve) => {
      const done = () => pc.iceGatheringState === "complete" && resolve();
      pc.onicegatheringstatechange = done;
      setTimeout(resolve, GATHER_MS);
      done();
    });
  } catch (e) {
    close();
    throw e;
  }
  return {
    offer: pc.localDescription?.sdp ?? "",
    microphone: (track) => sender.replaceTrack(track),
    answer: async (sdp) => {
      await new Promise<void>((resolve, reject) => {
        const timeout = setTimeout(() => reject(new Error("no way for the sound")), LINK_MS);
        pc.onconnectionstatechange = () => {
          if (pc.connectionState === "connected") {
            clearTimeout(timeout);
            resolve();
          } else if (pc.connectionState === "failed" || pc.connectionState === "disconnected" || pc.connectionState === "closed") {
            clearTimeout(timeout);
            reject(new Error("no way for the sound"));
            onLost();
          }
        };
        pc.setRemoteDescription({ type: "answer", sdp }).catch(reject);
      });
    },
    close,
  };
}

export const calling = new Calling({
  link: overWebRtc,
  open: () => {
    // one thing is heard at a time, and one thing listens
    player.stop();
    recorder.interrupt();
    return openForCall();
  },
  cue,
  tell: () => undefined,
});

export function useCall(): CallState {
  return useSyncExternalStore(calling.subscribe, calling.now, calling.now);
}
