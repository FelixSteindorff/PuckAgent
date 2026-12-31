/**
 * Messages that nobody between this browser and their reader can read or make, and passkeys:
 * for the password vault (`tresor.ts`) and for the confirmation of a step (`confirm.ts`). The
 * other side is `tresor/puck_proof/`.
 */

export type Proof = { kind: "pin"; pin: string } | ({ kind: "passkey" } & Record<string, string>);

export type Bytes = Uint8Array<ArrayBuffer>;
export const utf8 = (text: string): Bytes => new Uint8Array(new TextEncoder().encode(text));
export function b64(data: ArrayBuffer | Uint8Array): string {
  let raw = "";
  for (const byte of new Uint8Array(data)) raw += String.fromCharCode(byte);
  return btoa(raw).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
export function unb64(text: string): Bytes {
  return Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
}
function join(...parts: Uint8Array[]): Bytes {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}

/* -------------------------------------------------------------------------- sealing */
/** Browsers do this on https and on localhost only. */
export const canSeal = (): boolean => window.isSecureContext && !!globalThis.crypto?.subtle;

/** What a message is for: one for the password vault cannot be read as one for Puck. */
export type Label = "puck-tresor-1" | "puck-confirm-1";

export async function deriveRaw(shared: Bytes, code: string, sender: Bytes, guard: Bytes, label: Label = "puck-tresor-1"): Promise<Bytes> {
  const key = await crypto.subtle.importKey("raw", shared, "HKDF", false, ["deriveBits"]);
  const info = join(utf8(label), sender, guard);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt: utf8(code), info }, key, 512));
}

const P256 = { name: "ECDH", namedCurve: "P-256" } as const;

export async function seal(guard: Bytes, body: unknown, code = "", label: Label = "puck-tresor-1") {
  const mine = await crypto.subtle.generateKey(P256, false, ["deriveBits"]);
  const sender = new Uint8Array(await crypto.subtle.exportKey("raw", mine.publicKey));
  const theirs = await crypto.subtle.importKey("raw", guard, P256, false, []);
  const shared = new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: theirs }, mine.privateKey, 256));
  const raw = await deriveRaw(shared, code, sender, guard, label);
  const there = await crypto.subtle.importKey("raw", raw.slice(0, 32), "AES-GCM", false, ["encrypt"]);
  const back = await crypto.subtle.importKey("raw", raw.slice(32), "AES-GCM", false, ["decrypt"]);
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const data = await crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce }, there, utf8(JSON.stringify(body)));
  return {
    message: { key: b64(sender), nonce: b64(nonce), data: b64(data), pair: !!code },
    open: async (answer: { nonce: string; data: string }): Promise<Record<string, unknown>> => {
      const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: unb64(answer.nonce) }, back, unb64(answer.data));
      return JSON.parse(new TextDecoder().decode(plain)) as Record<string, unknown>;
    },
  };
}

/* -------------------------------------------------------------------------- passkeys */
/** A passkey belongs to a name, not to a number: none on https://192.168.1.20. */
export function canPasskey(): boolean {
  return canSeal() && "PublicKeyCredential" in window && !/^[\d.]+$|:/.test(window.location.hostname.replace(/^\[|\]$/g, ""));
}

/** A browser asks and gives up by itself. The app for the desktop has nothing to ask with: without a
 *  security key that checks a finger the request would wait forever and block the next one. */
const PASSKEY_MS = 90_000;

/** Makes a passkey on this device; null when the browser gave none. */
export async function newPasskey(challenge: string): Promise<{ credential: string; key: string; client_data: string; auth_data: string } | null> {
  const made = (await navigator.credentials.create({
    signal: AbortSignal.timeout(PASSKEY_MS),
    publicKey: {
      challenge: unb64(challenge),
      rp: { name: "Puck" },
      user: { id: crypto.getRandomValues(new Uint8Array(16)), name: "Puck", displayName: "Puck" },
      pubKeyCredParams: [-7, -8, -257].map((alg) => ({ type: "public-key", alg })),
      authenticatorSelection: { userVerification: "required" },
    },
  })) as PublicKeyCredential | null;
  const answer = made?.response as AuthenticatorAttestationResponse | undefined;
  const key = answer?.getPublicKey();
  if (!made || !answer || !key) return null;
  return { credential: b64(made.rawId), key: b64(key), client_data: b64(answer.clientDataJSON), auth_data: b64(answer.getAuthenticatorData()) };
}

/** Has one of these passkeys sign `text`; null when the browser gave nothing. */
export async function provePasskey(text: Bytes, credentials: string[]): Promise<Proof | null> {
  const got = (await navigator.credentials.get({
    signal: AbortSignal.timeout(PASSKEY_MS),
    publicKey: {
      challenge: await crypto.subtle.digest("SHA-256", text),
      userVerification: "required",
      allowCredentials: credentials.map((id) => ({ type: "public-key", id: unb64(id) })),
    },
  })) as PublicKeyCredential | null;
  if (!got) return null;
  const answer = got.response as AuthenticatorAssertionResponse;
  return {
    kind: "passkey",
    credential: b64(got.rawId),
    client_data: b64(answer.clientDataJSON),
    auth_data: b64(answer.authenticatorData),
    signature: b64(answer.signature),
  };
}
