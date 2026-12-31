/**
 * A message only the server can read, and its answer only this app: what web/src/sealed.ts does in
 * a browser, for the PIN that is typed in a window of the app's own. The other side is
 * tresor/puck_proof/box.py; tresor/tests/examples.json holds all of them to the same bytes.
 */
import { createCipheriv, createDecipheriv, createECDH, hkdfSync, randomBytes } from "node:crypto";

export interface Sealed {
  key: string;
  nonce: string;
  data: string;
}
const TAG = 16;
const b64 = (data: Uint8Array): string => Buffer.from(data).toString("base64url");
const unb64 = (text: unknown): Buffer => Buffer.from(typeof text === "string" ? text : "", "base64url");

/** `fixed` is for the examples only. */
export function seal(server: string, body: unknown, label = "puck-confirm-1", code = "", fixed: { private?: Buffer; nonce?: Buffer } = {}): { message: Sealed; open(answer: unknown): Record<string, unknown> } {
  const mine = createECDH("prime256v1");
  if (fixed.private) mine.setPrivateKey(fixed.private);
  else mine.generateKeys();
  const sender = mine.getPublicKey();
  const theirs = unb64(server);
  const keys = Buffer.from(hkdfSync("sha256", mine.computeSecret(theirs), Buffer.from(code), Buffer.concat([Buffer.from(label), sender, theirs]), 64));
  const nonce = fixed.nonce ?? randomBytes(12);
  const cipher = createCipheriv("aes-256-gcm", keys.subarray(0, 32), nonce);
  const data = Buffer.concat([cipher.update(JSON.stringify(body), "utf8"), cipher.final(), cipher.getAuthTag()]);
  return {
    message: { key: b64(sender), nonce: b64(nonce), data: b64(data) },
    open: (answer) => {
      const { nonce: at, data: sealed } = (answer ?? {}) as Partial<Sealed>;
      const whole = unb64(sealed);
      if (whole.length <= TAG) throw new Error("no answer");
      const plain = createDecipheriv("aes-256-gcm", keys.subarray(32), unb64(at));
      plain.setAuthTag(whole.subarray(-TAG));
      return JSON.parse(Buffer.concat([plain.update(whole.subarray(0, -TAG)), plain.final()]).toString("utf8")) as Record<string, unknown>;
    },
  };
}
