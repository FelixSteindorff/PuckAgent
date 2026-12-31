import { describe, expect, it } from "vitest";
import { RATE, Resampler, wavFile } from "./wav";

/** A tone as a microphone gives it, cut into the pieces a worklet sends. */
function through(rate: number, pitch: number, seconds: number, size = 128): Int16Array {
  const resampler = new Resampler(rate);
  const out: number[] = [];
  const total = Math.round(rate * seconds);
  for (let at = 0; at < total; at += size) {
    const piece = Float32Array.from({ length: Math.min(size, total - at) }, (_, i) => 0.5 * Math.sin((2 * Math.PI * pitch * (at + i)) / rate));
    out.push(...resampler.push(piece));
  }
  out.push(...resampler.end());
  return Int16Array.from(out);
}
const loud = (sound: Int16Array) => Math.sqrt(sound.slice(800, -800).reduce((sum, v) => sum + v * v, 0) / (sound.length - 1600)) / 32_767;

describe("a recording as 16 kHz", () => {
  it.each([48_000, 44_100, 96_000, 24_000, 16_000, 8_000])("has the right length and loudness from %i", (rate) => {
    const sound = through(rate, 440, 1);
    expect(Math.abs(sound.length - RATE)).toBeLessThan(3);
    expect(loud(sound)).toBeCloseTo(0.5 / Math.SQRT2, 2);
    // the tone is still the tone: it crosses zero twice in each of its 440 waves
    let crossings = 0;
    for (let i = 1; i < sound.length; i++) if (sound[i - 1] < 0 !== sound[i] < 0) crossings++;
    expect(Math.abs(crossings - 880)).toBeLessThan(4);
  });
  it("leaves out what the lower rate cannot hold", () => {
    expect(loud(through(48_000, 11_000, 1))).toBeLessThan(0.001);
  });
  it("does not depend on the size of the pieces", () => {
    expect(through(44_100, 300, 0.4, 128)).toEqual(through(44_100, 300, 0.4, 4096));
  });
});

it("a WAV file says what is in it", async () => {
  const file = wavFile([Int16Array.of(1, -2), Int16Array.of(300)]);
  const bytes = await new Promise<ArrayBuffer>((resolve) => {
    if (typeof file.arrayBuffer === "function") return void file.arrayBuffer().then(resolve);
  });
  const view = new DataView(bytes);
  const word = (at: number) => String.fromCharCode(...new Uint8Array(bytes, at, 4));
  expect([word(0), word(8), word(12), word(36)]).toEqual(["RIFF", "WAVE", "fmt ", "data"]);
  expect([view.getUint32(4, true), view.getUint16(22, true), view.getUint32(24, true), view.getUint16(34, true), view.getUint32(40, true)]).toEqual([42, 1, RATE, 16, 6]);
  expect([44, 46, 48].map((at) => view.getInt16(at, true))).toEqual([1, -2, 300]);
});
