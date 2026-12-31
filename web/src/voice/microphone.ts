import { cue } from "./sounds";
import { Resampler, wavFile, RATE } from "./wav";

/** One recording under way. */
export interface Take {
  /** seconds recorded so far */
  seconds: () => number;
  /** The microphone is closed and the recording is a file. */
  finish: () => { blob: Blob; seconds: number };
  /** The microphone is closed and nothing stays. */
  drop: () => void;
}

export type Why = "insecure" | "unsupported" | "denied" | "missing" | "failed";

export class MicrophoneError extends Error {
  constructor(public why: Why) {
    super(why);
  }
}

/** Why this page cannot record at all; empty when it can. */
export function cannotRecord(): "" | "insecure" | "unsupported" {
  if (typeof window === "undefined") return "unsupported";
  // a browser gives no microphone to a page that came over plain http
  if (window.isSecureContext === false) return "insecure";
  return typeof navigator.mediaDevices?.getUserMedia === "function" && typeof AudioWorkletNode === "function" ? "" : "unsupported";
}

/** So long the sound that says "speak" takes; it is not part of the recording. */
const CUE_MS = 110;
/** A track is silent for a moment now and then; for longer, a call has taken the microphone. */
const MUTE_MS = 1500;

/** Opens the microphone. `onLost`: it was taken away, by a call, a cable or the system. */
export async function openMicrophone(onLost: () => void): Promise<Take> {
  const cannot = cannotRecord();
  if (cannot) throw new MicrophoneError(cannot);
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
  } catch (e) {
    const name = (e as DOMException).name;
    throw new MicrophoneError(name === "NotAllowedError" ? "denied" : name === "NotFoundError" ? "missing" : "failed");
  }
  let context: AudioContext | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let open = true;
  const close = () => {
    open = false;
    clearTimeout(timer);
    stream.getTracks().forEach((track) => track.stop());
    void context?.close().catch(() => undefined);
  };
  try {
    context = new AudioContext();
    await context.audioWorklet.addModule("/voice-recorder.js");
    await context.resume();
    const node = new AudioWorkletNode(context, "puck-recorder", { numberOfInputs: 1, numberOfOutputs: 1 });
    const rate = new Resampler(context.sampleRate);
    const pieces: Int16Array[] = [];
    let samples = 0;
    const add = (piece: Int16Array) => {
      if (!piece.length) return;
      pieces.push(piece);
      samples += piece.length;
    };
    cue("start");
    const from = performance.now() + CUE_MS;
    node.port.onmessage = (e: MessageEvent<Float32Array>) => {
      if (open && performance.now() >= from) add(rate.push(e.data));
    };
    context.createMediaStreamSource(stream).connect(node);
    // a node that leads nowhere may never be asked for sound; what it passes on is silence
    node.connect(context.destination);
    const lost = () => {
      if (open) onLost();
    };
    for (const track of stream.getAudioTracks()) {
      track.onended = lost;
      track.onmute = () => (timer = setTimeout(lost, MUTE_MS));
      track.onunmute = () => clearTimeout(timer);
    }
    context.onstatechange = () => {
      if (open && context?.state !== "running") lost();
    };
    return {
      seconds: () => samples / RATE,
      finish: () => {
        close();
        add(rate.end());
        return { blob: wavFile(pieces), seconds: samples / RATE };
      },
      drop: close,
    };
  } catch {
    close();
    throw new MicrophoneError("failed");
  }
}
