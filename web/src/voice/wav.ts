/**
 * What a voice message is made of: 16,000 samples a second, one channel, 16 bits, as a WAV file.
 * Every service for speech takes it, and the server can look for speech in it without a decoder
 * (docs/voice.md). A microphone gives 44,100 or 48,000 samples, so they are brought down here,
 * piece by piece while it runs.
 */
export const RATE = 16_000;
const ZEROS = 16;
const STEPS = 256;

/** A windowed sinc: takes away what a slower rate cannot hold, or it would come back as noise. */
export class Resampler {
  private readonly ratio: number;
  /** the low-pass, half of it, `STEPS` values a sample of the input */
  private readonly table: Float32Array;
  private readonly half: number;
  private held = new Float32Array(0);
  /** where `held` begins and where the next sample is taken, counted in samples of the input */
  private from = 0;
  private next = 0;

  constructor(rate: number) {
    this.ratio = rate / RATE;
    // a little below half the rate, so that the slope of the filter ends in time
    const cut = 0.94 / Math.max(1, this.ratio);
    this.half = Math.ceil(ZEROS / cut);
    this.table = new Float32Array(this.half * STEPS + 2);
    for (let i = 0; i < this.table.length; i++) {
      const t = i / STEPS;
      const x = Math.PI * t * cut;
      const window = t >= this.half ? 0 : 0.42 + 0.5 * Math.cos((Math.PI * t) / this.half) + 0.08 * Math.cos((2 * Math.PI * t) / this.half);
      this.table[i] = (x === 0 ? 1 : Math.sin(x) / x) * cut * window;
    }
  }

  push(piece: Float32Array): Int16Array {
    const all = new Float32Array(this.held.length + piece.length);
    all.set(this.held);
    all.set(piece, this.held.length);
    this.held = all;
    return this.take(this.from + all.length - this.half);
  }

  /** The last samples: what would follow is silence. */
  end(): Int16Array {
    const last = this.from + this.held.length;
    const all = new Float32Array(this.held.length + this.half);
    all.set(this.held);
    this.held = all;
    return this.take(last);
  }

  private take(until: number): Int16Array {
    const out = new Int16Array(Math.max(0, Math.ceil((until - this.next) / this.ratio)));
    let n = 0;
    for (; this.next < until && n < out.length; n++, this.next += this.ratio) {
      const at = this.next - this.from;
      const first = Math.max(0, Math.ceil(at - this.half));
      const last = Math.min(this.held.length - 1, Math.floor(at + this.half));
      let sum = 0;
      for (let k = first; k <= last; k++) {
        const place = Math.abs(at - k) * STEPS;
        const i = Math.floor(place);
        sum += this.held[k] * (this.table[i] + (this.table[i + 1] - this.table[i]) * (place - i));
      }
      out[n] = Math.round(Math.max(-1, Math.min(1, sum)) * 32_767);
    }
    const done = Math.max(0, Math.floor(this.next - this.from - this.half));
    if (done > 0) {
      this.held = this.held.slice(done);
      this.from += done;
    }
    return out.subarray(0, n);
  }
}

export function wavFile(pieces: readonly Int16Array[]): Blob {
  const samples = pieces.reduce((n, p) => n + p.length, 0);
  const head = new DataView(new ArrayBuffer(44));
  const word = (at: number, text: string) => [...text].forEach((c, i) => head.setUint8(at + i, c.charCodeAt(0)));
  word(0, "RIFF");
  head.setUint32(4, 36 + samples * 2, true);
  word(8, "WAVEfmt ");
  head.setUint32(16, 16, true);
  head.setUint16(20, 1, true);
  head.setUint16(22, 1, true);
  head.setUint32(24, RATE, true);
  head.setUint32(28, RATE * 2, true);
  head.setUint16(32, 2, true);
  head.setUint16(34, 16, true);
  word(36, "data");
  head.setUint32(40, samples * 2, true);
  const body = new DataView(new ArrayBuffer(samples * 2));
  let at = 0;
  for (const piece of pieces) for (const value of piece) {
    body.setInt16(at, value, true);
    at += 2;
  }
  return new Blob([head, body], { type: "audio/wav" });
}
