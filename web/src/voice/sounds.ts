/**
 * What the eye would see while a message is recorded, as sounds and vibrations: nothing is said
 * while the microphone is open, because it would be in the recording. Each of them can be heard
 * under *Settings → Voice messages*.
 */
export type Cue = "start" | "lock" | "send" | "discard" | "short" | "kept" | "call" | "lost" | "hangup";
export const CUES: readonly Cue[] = ["start", "lock", "send", "discard", "short", "kept"];
export const CALL_CUES: readonly Cue[] = ["call", "lost", "hangup"];

/** [pitch, begin, length] in Hz and seconds; and the vibration in milliseconds. */
const TONES: Record<Cue, { tones: [number, number, number][]; shake: number[] }> = {
  start: { tones: [[880, 0, 0.09]], shake: [30] },
  lock: { tones: [[880, 0, 0.06], [880, 0.1, 0.06]], shake: [20, 50, 20] },
  send: { tones: [[660, 0, 0.08], [990, 0.08, 0.12]], shake: [60] },
  discard: { tones: [[520, 0, 0.09], [330, 0.09, 0.14]], shake: [20, 40, 20, 40, 20] },
  short: { tones: [[220, 0, 0.16]], shake: [120] },
  kept: { tones: [[440, 0, 0.1], [440, 0.2, 0.1], [440, 0.4, 0.1]], shake: [80, 80, 80] },
  call: { tones: [[523, 0, 0.1], [659, 0.11, 0.1], [784, 0.22, 0.16]], shake: [30, 50, 60] },
  lost: { tones: [[392, 0, 0.2], [392, 0.3, 0.2]], shake: [150, 100, 150] },
  hangup: { tones: [[784, 0, 0.1], [523, 0.11, 0.1], [330, 0.22, 0.18]], shake: [60, 50, 60] },
};

let context: AudioContext | null = null;

export function cue(name: Cue): void {
  const { tones, shake } = TONES[name];
  try {
    navigator.vibrate?.(shake);
  } catch {
    /* not on this device */
  }
  try {
    context ??= new AudioContext();
    void context.resume();
    for (const [pitch, begin, length] of tones) {
      const from = context.currentTime + begin;
      const tone = context.createOscillator();
      const loud = context.createGain();
      tone.frequency.value = pitch;
      loud.gain.setValueAtTime(0, from);
      loud.gain.linearRampToValueAtTime(0.16, from + 0.01);
      loud.gain.setValueAtTime(0.16, from + length - 0.02);
      loud.gain.linearRampToValueAtTime(0, from + length);
      tone.connect(loud).connect(context.destination);
      tone.start(from);
      tone.stop(from + length);
    }
  } catch {
    /* no sound here; the words after the recording say it too */
  }
}
