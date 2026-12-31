import examples from "../../tresor/tests/examples.json";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { approval, askOf, browserName, change, deriveRaw, historyText, isKnown, pair, seal, takeOff, tell, tidyCode, unb64, b64, whyNot, TresorError, type TresorView } from "./tresor";

const bytes = (n: number, fill: number, head?: number) => {
  const out = new Uint8Array(n).fill(fill);
  if (head !== undefined) out[0] = head;
  return out;
};
const P256 = { name: "ECDH", namedCurve: "P-256" } as const;

/** The guard's half, as tresor/puck_proof/box.py has it. */
async function guard(code = "") {
  const pairKeys = await crypto.subtle.generateKey(P256, false, ["deriveBits"]);
  const pub = new Uint8Array(await crypto.subtle.exportKey("raw", pairKeys.publicKey));
  const seen: Array<Record<string, unknown>> = [];
  const answer = async (message: { key: string; nonce: string; data: string }, reply: unknown) => {
    const sender = unb64(message.key);
    const theirs = await crypto.subtle.importKey("raw", sender, P256, false, []);
    const shared = new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: theirs }, pairKeys.privateKey, 256));
    const raw = await deriveRaw(shared, code, sender, pub);
    const there = await crypto.subtle.importKey("raw", raw.slice(0, 32), "AES-GCM", false, ["decrypt"]);
    const back = await crypto.subtle.importKey("raw", raw.slice(32), "AES-GCM", false, ["encrypt"]);
    seen.push(JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv: unb64(message.nonce) }, there, unb64(message.data)))) as Record<string, unknown>);
    const iv = bytes(12, 7);
    return { nonce: b64(iv), data: b64(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, back, new TextEncoder().encode(JSON.stringify(reply)))) };
  };
  return { pub, seen, answer };
}

const kept = new Map<string, string>();
beforeEach(() => {
  kept.clear();
  vi.stubGlobal("window", { location: { href: "http://localhost/", origin: "http://localhost" } });
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => kept.get(k) ?? null,
    setItem: (k: string, v: string) => kept.set(k, v),
    removeItem: (k: string) => kept.delete(k),
  });
});

describe("sealing for the guard", () => {
  it("derives the keys the guard derives", async () => {
    // the same numbers are in tresor/tests/test_desk.py
    const raw = await deriveRaw(bytes(32, 1), "0123456789ABCDEF", bytes(65, 2, 4), bytes(65, 3, 4));
    expect([...raw].map((b) => b.toString(16).padStart(2, "0")).join("")).toBe("20f2dc5569bfd1286f71da99b8a66eddd22271f627705003023ae3c8a3045fe6739b1cf9edcb37e8959eead09267f502db809458f2cc3060e76e941f79dca47f");
  });

  it("makes the bytes of the fixed examples the guard and the iPhone app are held to", async () => {
    for (const one of examples.seals) {
      const [x, y] = [unb64(one.message.key).slice(1, 33), unb64(one.message.key).slice(33)].map(b64);
      const mine = await crypto.subtle.importKey("jwk", { kty: "EC", crv: "P-256", d: one.private, x, y }, P256, false, ["deriveBits"]);
      const publicKey = await crypto.subtle.importKey("raw", unb64(one.message.key), P256, true, []);
      vi.spyOn(crypto.subtle, "generateKey").mockResolvedValueOnce({ privateKey: mine, publicKey } as never);
      vi.spyOn(crypto, "getRandomValues").mockImplementationOnce(((out: Uint8Array) => (out.set(unb64(one.message.nonce)), out)) as never);
      const sealed = await seal(unb64(examples.guard.key), JSON.parse(one.body), tidyCode(one.typed));
      expect(sealed.message).toEqual(one.message);
      expect(await sealed.open(one.answer)).toEqual(JSON.parse(one.answer_text));
    }
    const { request, minutes, signed } = examples.approval;
    expect(b64(approval(request, minutes))).toBe(signed);
    vi.restoreAllMocks();
  });

  it("is read by the guard alone, and by nobody without the code", async () => {
    const real = await guard();
    const sealed = await seal(real.pub, { call: "state", secret: "s3cret" });
    expect(JSON.stringify(sealed.message)).not.toContain("s3cret");
    expect(await sealed.open(await real.answer(sealed.message, { ok: 1 }))).toEqual({ ok: 1 });
    expect(real.seen[0].secret).toBe("s3cret");
    const coded = await seal(real.pub, {}, "ABCD");
    await expect(real.answer(coded.message, {})).rejects.toThrow();
  });

  it("connects this browser once and then knows the guard by its key", async () => {
    const real = await guard("ABCD0011");
    let reply: unknown = { client: "me", missing: "not_set_up" };
    const fetched = vi.fn(async (_: string, init: RequestInit) => new Response(JSON.stringify(await real.answer(JSON.parse(String(init.body)), reply))));
    vi.stubGlobal("fetch", fetched);
    const info = { available: true, id: "g1", key: b64(real.pub) };
    expect(isKnown(info)).toBe(false);
    await pair(info, "abcd-oOlI", "Firefox");
    expect(real.seen[0]).toMatchObject({ call: "pair", name: "Firefox" });
    expect(isKnown(info)).toBe(true);
    expect(isKnown({ ...info, id: "g2" })).toBe(false);
    // somebody else answers from now on: the message was sealed for the first one
    const other = await guard();
    reply = {};
    fetched.mockImplementation(async (_: string, init: RequestInit) => {
      const message = JSON.parse(String(init.body)) as { key: string; nonce: string; data: string };
      await expect(other.answer(message, {})).rejects.toThrow();
      return new Response(JSON.stringify({ nonce: b64(bytes(12, 1)), data: b64(bytes(40, 1)) }));
    });
    await expect(tell("state")).rejects.toMatchObject({ code: "not_the_guard" });
  });

  it("asks for a code before anything else", async () => {
    await expect(change("pin", { pin: "482913" })).rejects.toMatchObject({ code: "code_needed" });
  });
});

describe("taking something off the list", () => {
  it("needs no code where the guard allows that, and goes the old way where it does not", async () => {
    const real = await guard("ABCD0011");
    kept.set("puck_tresor", JSON.stringify({ guard: "g1", key: b64(real.pub), client: "me" }));
    const sent: Array<Record<string, unknown>> = [];
    vi.stubGlobal("fetch", vi.fn(async (_: string, init: RequestInit) => {
      sent.push(JSON.parse(String(init.body)) as Record<string, unknown>);
      return new Response(JSON.stringify({ error: "x" }), { status: 400 });
    }));
    const sealed = vi.spyOn(JSON, "stringify");
    for (const paired of [true, undefined]) await takeOff({ paired } as TresorView, "devices", "d1").catch(() => undefined);
    const bodies = sealed.mock.calls.map(([v]) => v as Record<string, unknown>).filter((v) => v?.client === "me");
    sealed.mockRestore();
    expect(sent).toHaveLength(2);
    expect(bodies.map(({ call, what, kind, id }) => ({ call, what, kind, id }))).toEqual([
      { call: "remove", what: undefined, kind: "devices", id: "d1" },
      { call: "change", what: "remove", kind: "devices", id: "d1" },
    ]);
  });
  it("is told in the history, with who did it", () => {
    const t = (s: string, v?: Record<string, string | number>) => s.replace(/\{(\w+)\}/g, (_, k: string) => String(v?.[k]));
    expect(historyText({ at: 1, what: "removed", name: "iPhone", by: "Firefox" }, t)).toBe("Removed: iPhone, by Firefox");
    expect(historyText({ at: 1, what: "refused", why: "not_confirmed", times: 3 }, t)).toMatch(/refused \(3 times\)$/);
  });
});

describe("words and shapes", () => {
  it("reads a code the way it is spoken or copied", () => {
    expect(tidyCode(" abcd-oOlI uv ")).toBe("ABCD0011VV");
  });
  it("signs the request as the guard wrote it", () => {
    const details = '{"site": "tea-shop.example", "reason": "für Tee"}';
    expect(new TextDecoder().decode(approval(details, 30))).toBe(`puck-tresor-approve\n30\n${details}`);
    expect(askOf({ request: details } as TresorView)?.site).toBe("tea-shop.example");
    expect(askOf(null)).toBeNull();
  });
  it("names the browser", () => {
    expect(browserName("Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0")).toBe("Firefox, Linux");
    expect(browserName("")).toBe("Browser");
  });
  it("has a sentence for every refusal", () => {
    const t = (s: string, v?: Record<string, string | number>) => s.replace("{n}", String(v?.n));
    expect(whyNot(new TresorError("wrong_pin", 3), t)).toContain("3");
    expect(whyNot(Object.assign(new Error(), { name: "NotAllowedError" }), t)).toContain("not confirmed");
    expect(whyNot(new TresorError("something_new"), t)).toBe("That did not work.");
  });
});
