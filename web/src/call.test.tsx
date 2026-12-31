// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RequestError } from "./api";
import { CallBar, CallButton } from "./components/Call";
import { ConfirmStep } from "./components/ConfirmStep";
import { setLocaleSetting } from "./i18n";
import { calling, type Link } from "./voice/calling";
import { MicrophoneError } from "./voice/microphone";

// A call as the keyboard and a screen reader meet it; the sound itself is the voice service's test.
(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const store = vi.hoisted(() => ({ state: {} as Record<string, unknown>, toast: vi.fn() }));
vi.mock("./store", () => ({ useStore: () => store }));
const api = vi.hoisted(() => ({ calls: vi.fn(), call: vi.fn(), duringCall: vi.fn(), decide: vi.fn() }));
const byHand = vi.hoisted(() => vi.fn());
const lent = vi.hoisted(() => ({ use: (_: unknown): void => undefined }));
vi.mock("./confirm", async (original) => ({ ...(await original<typeof import("./confirm")>()), confirmByHand: byHand, lendDialog: (ask: unknown) => (lent.use(ask), () => undefined) }));
vi.mock("./api", async (original) => {
  const real = await original<typeof import("./api")>();
  return { ...real, api: { ...real.api, ...api } };
});

let host: HTMLDivElement;
let root: Root;
let lose: () => void;
let links: { microphone: ReturnType<typeof vi.fn>; close: ReturnType<typeof vi.fn> }[];
let tracks: { stop: ReturnType<typeof vi.fn>; onended?: () => void }[];
const cues: string[] = [];
const told: string[] = [];
const show = (node: ReactNode) => act(async () => root.render(node));
const page = () =>
  show(
    <>
      <CallButton thread="main" />
      <CallBar />
      <input aria-label="field" />
    </>,
  );
const button = (name: string) => Array.from(host.querySelectorAll("button")).find((b) => (b.getAttribute("aria-label") ?? b.textContent?.trim()) === name);
const press = (name: string) => act(async () => button(name)!.click());
const alt = (code: string) => act(async () => void window.dispatchEvent(new KeyboardEvent("keydown", { code, altKey: true, cancelable: true })));
const news = (state: string, more: Record<string, string> = {}) => act(async () => calling.news({ kind: "call", id: "call_1", thread: "main", state, ...more } as never));

beforeEach(() => {
  setLocaleSetting("en");
  vi.stubGlobal("AudioWorkletNode", class {});
  vi.stubGlobal("RTCPeerConnection", class {});
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: () => undefined } });
  [links, tracks, cues.length, told.length] = [[], [], 0, 0];
  calling.hooks = {
    open: async () => {
      const track = { stop: vi.fn() };
      tracks.push(track);
      return { getTracks: () => [track], getAudioTracks: () => [track] } as unknown as MediaStream;
    },
    link: async (onLost) => {
      lose = onLost;
      const link = { offer: `offer ${links.length}`, answer: async () => undefined, microphone: vi.fn(async () => undefined), close: vi.fn() };
      links.push(link);
      return link as unknown as Link;
    },
    cue: (name) => void cues.push(name),
    tell: (what) => void told.push(what),
  };
  api.calls.mockResolvedValue({ on: true, missing: "" });
  api.call.mockResolvedValue({ id: "call_1", sdp: "answer" });
  api.duringCall.mockResolvedValue({ sdp: "answer" });
  store.state = { connected: true, tab: "chat", profile: { name: "Puck" }, settings: { voice: { listen: true, speak: true } } };
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => calling.hangUp());
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  [store.toast, ...Object.values(api), byHand].forEach((f) => f.mockReset());
});

describe("a call", () => {
  it("has a button only where this server can make one", async () => {
    api.calls.mockResolvedValue({ on: false, missing: "service" });
    await page();
    expect(button("Call Puck")).toBeUndefined();
    await alt("KeyP");
    expect(api.call).not.toHaveBeenCalled();
  });

  it("begins and ends with the same button in the same place, and with Alt+P", async () => {
    await page();
    const one = button("Call Puck")!;
    one.focus();
    await press("Call Puck");
    expect(api.call).toHaveBeenCalledWith("main", "offer 0", "en");
    expect(button("Hang up")).toBe(one);
    expect(document.activeElement).toBe(one);
    expect(cues).toEqual(["call"]);
    await alt("KeyP");
    expect(api.duringCall).toHaveBeenCalledWith("call_1", "hang-up");
    expect(tracks[0].stop).toHaveBeenCalled();
    expect(links[0].close).toHaveBeenCalled();
    expect([cues, told]).toEqual([["call", "hangup"], []]);
    expect(button("Call Puck")).toBe(one);
  });

  it("closes the microphone when it is muted, and opens it again", async () => {
    await page();
    await press("Call Puck");
    await alt("KeyM");
    expect(button("Mute")!.getAttribute("aria-pressed")).toBe("true");
    expect(tracks[0].stop).toHaveBeenCalled();
    expect(links[0].microphone).toHaveBeenLastCalledWith(null);
    await press("Mute");
    expect(tracks).toHaveLength(2);
    expect(links[0].microphone).toHaveBeenLastCalledWith(tracks[1]);
    await act(async () => tracks[1].onended!());
    expect(button("Mute")!.getAttribute("aria-pressed")).toBe("true");
    expect(told).toEqual(["missing"]);
  });

  it("puts the focus on the yes for a question that was read, and back", async () => {
    await page();
    await press("Call Puck");
    const field = host.querySelector("input")!;
    field.focus();
    await news("ready", { card: "c1", seen: "s1" });
    expect(document.activeElement?.textContent).toBe("Yes, do it");
    await press("Yes, do it");
    expect(api.duringCall).toHaveBeenCalledWith("call_1", "yes", { card: "c1", seen: "s1" });
    expect(document.activeElement).toBe(field);
    await news("ready", { card: "c2", seen: "s2" });
    await news("card_over", { card: "c2" });
    expect(button("Yes, do it")).toBeUndefined();
    expect(document.activeElement).toBe(field);
  });

  it("confirms a purchase during the call, with the microphone closed while that is open", async () => {
    await page();
    await press("Call Puck");
    host.querySelector("input")!.focus();
    await news("proof", { card: "c1" });
    expect(byHand).not.toHaveBeenCalled();
    expect(document.activeElement?.textContent).toBe("Yes, do it");
    let close!: (how: string) => void;
    byHand.mockImplementation(() => new Promise((resolve) => (close = resolve)));
    await press("Yes, do it");
    expect(byHand).toHaveBeenCalledWith("c1");
    expect(api.duringCall).toHaveBeenLastCalledWith("call_1", "output", { confirming: true });
    expect(tracks[0].stop).toHaveBeenCalled();
    expect(host.textContent).toContain("The microphone is off");
    await alt("KeyM");
    await alt("KeyM");
    expect(tracks).toHaveLength(1);
    // closed without an answer: the question waits, and so does its button
    await act(async () => close("left"));
    expect(api.duringCall).toHaveBeenLastCalledWith("call_1", "output", { confirming: false });
    expect([tracks.length, api.decide.mock.calls.length]).toEqual([2, 0]);
    // a spoken yes opens it, and only once
    await act(async () => calling.news({ kind: "call", id: "call_1", thread: "main", state: "proof", card: "c1", yes: true }));
    await act(async () => calling.news({ kind: "call", id: "call_1", thread: "main", state: "proof", card: "c1", yes: true }));
    expect(byHand).toHaveBeenCalledTimes(2);
    await news("card_over", { card: "c1" });
    await act(async () => close("confirmed"));
    expect([button("Yes, do it"), button("Hang up") !== undefined, byHand.mock.calls.length]).toEqual([undefined, true, 2]);
  });

  it("gives the focus back from the real dialog: to the button, or to where it was", async () => {
    const view = { id: "s", key: "k", active: true, pin: true, pin_locked: false, passkeys: [], devices: [{ id: "d", name: "iPhone", added: 0 }] };
    let ask!: (card: string, view: unknown) => Promise<string>;
    // as `confirmByHand`, without the server: the dialog that is on the page
    byHand.mockImplementation((card: string) => ask(card, view));
    store.state = { ...store.state, confirm: { stamp: 0 } };
    const app = () => (
      <>
        <CallButton thread="main" />
        <CallBar />
        <input aria-label="field" />
        <ConfirmStep />
      </>
    );
    lent.use = (dialog) => void (ask = dialog as typeof ask);
    await show(app());
    await press("Call Puck");
    const field = host.querySelector("input")!;
    field.focus();
    await news("proof", { card: "c1" });
    await press("Yes, do it");
    expect(host.querySelector('[role="dialog"]')).not.toBeNull();
    await press("Not now");
    expect(host.querySelector('[role="dialog"]')).toBeNull();
    expect(document.activeElement?.textContent).toBe("Yes, do it");
    await press("Yes, do it");
    await news("card_over", { card: "c1" });
    store.state = { ...store.state, confirm: { stamp: 0, over: { id: "c1", state: "confirmed" } } };
    await show(app());
    await act(async () => new Promise((resolve) => setTimeout(resolve, 150)));
    expect(host.querySelector('[role="dialog"]')).toBeNull();
    expect(document.activeElement).toBe(field);
  });

  it("asks for a plain yes when nothing is set up any more, and says what went wrong", async () => {
    await page();
    await press("Call Puck");
    await news("proof", { card: "c1" });
    byHand.mockResolvedValue("plain");
    await press("Yes, do it");
    expect(api.decide).toHaveBeenCalledWith("c1", true);
    byHand.mockRejectedValue(new Error("no server"));
    await press("Yes, do it");
    expect(store.toast).toHaveBeenCalledWith("no server");
    expect(button("Hang up")).toBeDefined();
  });

  it("tries again with the microphone off when the connection is lost", async () => {
    await page();
    await press("Call Puck");
    vi.useFakeTimers();
    api.duringCall.mockRejectedValueOnce(new RequestError("away", 0));
    await act(async () => lose());
    expect(tracks[0].stop).toHaveBeenCalled();
    expect([cues, told, tracks.length]).toEqual([["call", "lost"], ["away"], 1]);
    await act(async () => void (await vi.advanceTimersByTimeAsync(2100)));
    expect(api.duringCall).toHaveBeenLastCalledWith("call_1", "offer", { sdp: "offer 2" });
    expect([cues, tracks.length]).toEqual([["call", "lost", "call"], 2]);
  });

  it("says why it is over when nobody hung up", async () => {
    await page();
    await press("Call Puck");
    await act(async () => calling.news({ kind: "call", id: "another", thread: "main", state: "end", reason: "lost" }));
    expect(button("Hang up")).toBeDefined();
    await news("end", { reason: "silence" });
    expect([told, button("Hang up")]).toEqual([["silence"], undefined]);
    // the server knows it already
    expect(api.duringCall).not.toHaveBeenCalled();
    // and one that went lost while the server was away
    await press("Call Puck");
    api.duringCall.mockRejectedValue(new RequestError("over", 404));
    await act(async () => lose());
    expect(told).toEqual(["silence", "away", "lost"]);
  });

  it("says why there is none", async () => {
    await page();
    calling.hooks.open = async () => Promise.reject(new MicrophoneError("denied"));
    await press("Call Puck");
    calling.hooks.open = async () => ({ getTracks: () => [], getAudioTracks: () => [] }) as unknown as MediaStream;
    api.call.mockRejectedValue(new RequestError("no", 503, "listen"));
    await press("Call Puck");
    expect(told).toEqual(["denied", "listen"]);
  });

  it("hung up while the server still answers, the call ends there too", async () => {
    await page();
    let answer = (_: unknown) => undefined as void;
    api.call.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    await press("Call Puck");
    await press("Hang up");
    await act(async () => answer({ id: "call_9", sdp: "answer" }));
    expect(api.duringCall).toHaveBeenCalledWith("call_9", "hang-up");
    expect([told, links[0].close.mock.calls.length]).toEqual([[], 1]);
  });
});
