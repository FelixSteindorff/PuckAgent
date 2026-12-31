// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UnsentMessages } from "./components/Unsent";
import { ReadAloudButton, VoiceBubble } from "./components/Voice";
import { VoiceSettings } from "./components/VoiceSettings";
import { setLocaleSetting } from "./i18n";
import { Composer } from "./screens/ChatScreen";
import type { TimelineEvent, UserEvent } from "./types";
import { player } from "./voice/player";
import { noteSpoken, setReadAloud, useReadAnswers } from "./voice/reading";
import { recorder } from "./voice/recorder";

// Voice messages as the hand, the keyboard and a screen reader meet them.
(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const store = vi.hoisted(() => ({
  state: {} as Record<string, unknown>,
  draft: () => undefined,
  draftFiles: () => undefined,
  toast: vi.fn(),
  retryUnsent: vi.fn(),
  dropUnsent: vi.fn(),
}));
vi.mock("./store", () => ({ useStore: () => store }));
const api = vi.hoisted(() => ({ hearAgain: vi.fn(), deleteRecording: vi.fn(), speak: vi.fn(), skills: async () => ({ skills: [] }) }));
vi.mock("./api", async (original) => {
  const real = await original<typeof import("./api")>();
  return { ...real, api: { ...real.api, ...api } };
});
const said = vi.hoisted(() => vi.fn());
vi.mock("./announce", async (original) => ({ ...(await original<typeof import("./announce")>()), announce: said }));

let host: HTMLDivElement;
let root: Root;
let seconds = 4;
const drop = vi.fn();
const deliver = vi.fn(async () => undefined);
const show = (node: ReactNode) => act(async () => root.render(node));
const button = (name: string) => Array.from(host.querySelectorAll("button")).find((b) => (b.getAttribute("aria-label") ?? b.textContent?.trim()) === name)!;
const settle = () => act(async () => void (await new Promise((r) => setTimeout(r, 0))));
const pointer = (type: string, x = 0, y = 0, target: Element = record()) =>
  act(async () => {
    const e = new MouseEvent(type, { bubbles: true, button: 0, clientX: x, clientY: y });
    Object.defineProperty(e, "pointerId", { value: 1 });
    target.dispatchEvent(e);
  });
const key = (init: KeyboardEventInit, target: EventTarget = document.activeElement ?? window) => act(async () => void target.dispatchEvent(new KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...init })));
const record = () => host.querySelector<HTMLButtonElement>('button[aria-keyshortcuts="Alt+R"]')!;
const composer = () => show(<Composer name="Puck" thread="main" busy={false} waiting={false} onSend={async () => undefined} />);
let clock = 0;
const wait = (ms: number) => (clock += ms);

/** jsdom plays nothing: it begins at once and ends when the test says so. */
const sound = { play: vi.fn(async () => undefined), pause: vi.fn() };

beforeEach(() => {
  setLocaleSetting("en");
  seconds = 4;
  clock = 10_000;
  vi.spyOn(performance, "now").mockImplementation(() => clock);
  vi.stubGlobal("AudioWorkletNode", class {});
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: () => undefined } });
  vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(sound.play);
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(function (this: HTMLMediaElement) {
    sound.pause();
    this.dispatchEvent(new Event("pause"));
  });
  URL.createObjectURL = () => "blob:sound";
  URL.revokeObjectURL = () => undefined;
  recorder.hooks.open = async () => ({ seconds: () => seconds, finish: () => ({ blob: new Blob(["x"]), seconds }), drop });
  recorder.hooks.cue = () => undefined;
  recorder.hooks.deliver = deliver;
  store.state = { threads: [{ id: "main" }], events: {}, unsent: [], draft: null, draftFiles: null, hub: null, settings: { skills: { enabled: false }, voice: { listen: true, speak: true } } };
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  recorder.forget();
  player.stop();
  setReadAloud("spoken");
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  [drop, deliver, store.toast, said, sound.play, sound.pause, ...Object.values(api)].forEach((f) => "mockClear" in f && f.mockClear());
});

describe("the button", () => {
  it("is there when something recognises speech, and dictation is not", async () => {
    await composer();
    expect(record().getAttribute("aria-label")).toBe("Record a voice message");
    store.state = { ...store.state, settings: { voice: { listen: false } } };
    await composer();
    expect(record()).toBeNull();
  });
  it("sends when it is let go", async () => {
    await composer();
    await pointer("pointerdown");
    wait(2000);
    await pointer("pointerup");
    await settle();
    expect(deliver).toHaveBeenCalledTimes(1);
  });
  it("locks upwards, and the same button in the same place then sends", async () => {
    await composer();
    const before = record();
    await pointer("pointerdown");
    wait(2000);
    await pointer("pointermove", 10, -70);
    await pointer("pointerup", 10, -70);
    expect(recorder.now()).toMatchObject({ phase: "recording", mode: "locked" });
    expect(record()).toBe(before);
    expect(record().getAttribute("aria-label")).toBe("Send voice message");
    wait(2000);
    await act(async () => record().click());
    await settle();
    expect(deliver).toHaveBeenCalledTimes(1);
  });
  it("discards to the side", async () => {
    await composer();
    await pointer("pointerdown");
    wait(2000);
    await pointer("pointermove", -90, -10);
    await pointer("pointerup", -90, -10);
    await settle();
    expect(drop).toHaveBeenCalled();
    expect(deliver).not.toHaveBeenCalled();
    expect(recorder.now().phase).toBe("idle");
  });
  it("a short press begins a locked recording; its click does not end it", async () => {
    await composer();
    await pointer("pointerdown");
    wait(90);
    await pointer("pointerup");
    await act(async () => record().click());
    expect(recorder.now()).toMatchObject({ phase: "recording", mode: "locked" });
  });
  it("a touch the system takes away sends nothing and loses nothing", async () => {
    await composer();
    await pointer("pointerdown");
    wait(2000);
    await pointer("pointercancel");
    await settle();
    expect(deliver).not.toHaveBeenCalled();
    const list = host.querySelector('[aria-label="Recordings not sent"]')!;
    expect(list.textContent).toContain("Voice message, 4 seconds");
    expect(list.textContent).toContain("Interrupted, not sent.");
    await act(async () => button("Send").click()); // of the kept one: it stands first
    await settle();
    expect(deliver).toHaveBeenCalledTimes(1);
  });
  it("leaving the chat keeps the recording", async () => {
    await composer();
    await act(async () => record().click());
    await show(null);
    expect(recorder.now()).toMatchObject({ phase: "idle", kept: [{ thread: "main", why: "interrupted" }] });
  });
});

describe("with the keyboard", () => {
  it("a click without a finger, as Enter, Space and screen readers make it, begins and sends", async () => {
    await composer();
    await act(async () => record().click());
    expect(recorder.now()).toMatchObject({ phase: "recording", mode: "locked" });
    // what is written stays where it is, only out of the way; the discard button comes first
    expect(host.querySelector("textarea")!.className).toContain("hidden");
    expect(button("Discard").compareDocumentPosition(record()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(document.activeElement).toBe(record());
    await act(async () => record().click());
    await settle();
    expect(deliver).toHaveBeenCalledTimes(1);
  });
  it("a key held down counts once", async () => {
    await composer();
    const held = new KeyboardEvent("keydown", { key: "Enter", repeat: true, bubbles: true, cancelable: true });
    await act(async () => void record().dispatchEvent(held));
    expect(held.defaultPrevented).toBe(true);
  });
  it("Alt+R begins from the message field, sends, and the focus comes back", async () => {
    await composer();
    const field = host.querySelector("textarea")!;
    field.focus();
    await key({ code: "KeyR", key: "®", altKey: true });
    expect(recorder.now().phase).toBe("recording");
    expect(document.activeElement).toBe(record());
    await key({ code: "KeyR", key: "®", altKey: true, repeat: true });
    expect(recorder.now().phase).toBe("recording");
    await key({ code: "KeyR", key: "®", altKey: true });
    await settle();
    expect(deliver).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(field);
  });
  it("AltGr is another key", async () => {
    await composer();
    await key({ code: "KeyR", altKey: true, ctrlKey: true });
    expect(recorder.now().phase).toBe("idle");
  });
  it("Escape discards", async () => {
    await composer();
    await act(async () => record().click());
    await key({ key: "Escape" });
    await settle();
    expect(recorder.now().phase).toBe("idle");
    expect(deliver).not.toHaveBeenCalled();
    expect(drop).toHaveBeenCalled();
  });
});

const spoken = (more: Partial<UserEvent> = {}, file: Record<string, unknown> = {}): UserEvent => ({
  id: "e1", ts: "2026-07-01T10:00:00Z", thread: "main", type: "user", text: "What is on tomorrow?", voice: "done", ...more,
  files: [{ path: "attachments/voice/voice.wav", name: "voice.wav", size: 9, kind: "audio", mime: "audio/wav", voice: true, seconds: 65, ...file }],
});

describe("a voice message in the chat", () => {
  it("plays when it is pressed and pauses when it is pressed again; the words stay", async () => {
    await show(<VoiceBubble event={spoken()} />);
    expect(host.textContent).toContain("What is on tomorrow?");
    await act(async () => button("Play voice message, 1 minute 5 seconds").click());
    expect(sound.play).toHaveBeenCalledTimes(1);
    await act(async () => button("Pause voice message, 1 minute 5 seconds").click());
    expect(sound.pause).toHaveBeenCalled();
    expect(player.now()?.state).toBe("paused");
    await act(async () => button("Play voice message, 1 minute 5 seconds").click());
    expect(sound.play).toHaveBeenCalledTimes(2);
  });
  it("plays from anywhere on it, but not when its words are being marked", async () => {
    await show(<VoiceBubble event={spoken()} />);
    const words = host.querySelector(".md")!;
    await pointer("pointerdown", 10, 10, words);
    await pointer("pointerup", 60, 10, words);
    expect(player.now()).toBeNull();
    await pointer("pointerdown", 10, 10, words);
    await pointer("pointerup", 11, 10, words);
    expect(player.now()?.key).toBe("play:e1");
  });
  it("says why there are no words, and offers another try and to delete it", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    await show(<VoiceBubble event={spoken({ text: "", voice: "failed", voice_code: "unreachable" })} />);
    expect(host.textContent).toContain("The service cannot be reached.");
    await act(async () => button("Try again").click());
    expect(api.hearAgain).toHaveBeenCalledWith("main", "e1");
    await act(async () => button("Delete recording").click());
    expect(api.deleteRecording).toHaveBeenCalledWith("main", "e1");
  });
  it("offers nothing while the words are awaited, and says it", async () => {
    await show(<VoiceBubble event={spoken({ text: "", voice: "hearing" })} />);
    expect(host.textContent).toContain("The words are being recognised…");
    expect(button("Delete recording")).toBeUndefined();
  });
  it("keeps its words when the recording is deleted", async () => {
    await show(<VoiceBubble event={spoken({}, { gone: true, path: "" })} />);
    expect(host.textContent).toContain("The recording is deleted.");
    expect(host.textContent).toContain("What is on tomorrow?");
    expect(host.querySelector("button")).toBeNull();
  });
  it("one that waits for the server has no way back into the message field", async () => {
    store.state = { ...store.state, unsent: [{ mid: "m", thread: "main", text: "", files: ["attachments/voice/v.wav"], voice: true, seconds: 3, language: "en", via: "", at: Date.now(), failed: "x" }] };
    await show(<UnsentMessages thread="main" />);
    expect(host.textContent).toContain("Voice message, 3 seconds");
    expect(button("Try again")).toBeTruthy();
    expect(button("Back to the message field")).toBeUndefined();
  });
});

function Answers({ events }: { events: TimelineEvent[] }) {
  const { aloud, private: quiet } = useReadAnswers("main", events, true, true);
  return <p>{`${aloud} ${[...quiet].join()}`}</p>;
}
const answer = (id: string, more: object = {}): TimelineEvent => ({ id, ts: "2026-07-01T10:01:00Z", thread: "main", type: "assistant", text: `Answer ${id}`, ...more });

describe("reading answers aloud", () => {
  const old = [spoken({ id: "u0", mid: "old" }), answer("a0")];
  beforeEach(() => {
    api.speak.mockResolvedValue({ sound: new Blob(["x"]), parts: 1 });
  });

  it("reads the answer to what was spoken here, and only that", async () => {
    await show(<Answers events={old} />);
    expect(host.textContent).toContain("false");
    noteSpoken("here");
    const asked = [...old, spoken({ id: "u1", mid: "here" })];
    await show(<Answers events={asked} />);
    expect(host.textContent).toContain("true"); // nothing else says it too
    await show(<Answers events={[...asked, answer("a1")]} />);
    expect(api.speak.mock.calls.map((c) => c[0])).toEqual(["Answer a1"]);
    player.stop();
    await show(<Answers events={[...asked, answer("a1"), { ...spoken({ id: "u2", mid: "typed", files: [], voice: undefined }) }, answer("a2")]} />);
    expect(api.speak).toHaveBeenCalledTimes(1);
  });
  it("leaves a very personal answer to the person, and the screen reader gets it", async () => {
    noteSpoken("p");
    const asked = [spoken({ id: "u1", mid: "p" })];
    await show(<Answers events={asked} />);
    await show(<Answers events={[...asked, answer("a1", { stays_here: true })]} />);
    expect(api.speak).not.toHaveBeenCalled();
    expect(said).toHaveBeenCalledWith("Answer a1");
    expect(host.textContent).toContain("a1");
  });
  it("a voice that fails gives the text to the screen reader", async () => {
    api.speak.mockRejectedValue(new Error("x"));
    noteSpoken("f");
    const asked = [spoken({ id: "u1", mid: "f" })];
    await show(<Answers events={asked} />);
    await show(<Answers events={[...asked, answer("a1")]} />);
    await settle();
    expect(said).toHaveBeenCalledWith("Answer a1");
  });
  it("never means never, always means every new one", async () => {
    setReadAloud("never");
    noteSpoken("n");
    await show(<Answers events={[spoken({ id: "u1", mid: "n" })]} />);
    await show(<Answers events={[spoken({ id: "u1", mid: "n" }), answer("a1")]} />);
    expect(api.speak).not.toHaveBeenCalled();
    await act(async () => setReadAloud("always"));
    // earlier messages that are loaded are not read
    await show(<Answers events={[answer("a-1"), spoken({ id: "u1", mid: "n" }), answer("a1"), answer("a2")]} />);
    expect(api.speak.mock.calls.map((c) => c[0])).toEqual(["Answer a2"]);
  });
  it("says why nothing was understood", async () => {
    noteSpoken("s");
    await show(<Answers events={[spoken({ id: "u1", mid: "s", voice: "hearing" })]} />);
    await show(<Answers events={[spoken({ id: "u1", mid: "s", voice: "silent", voice_code: "silent" })]} />);
    expect(said).toHaveBeenCalledWith("Nothing was heard in this recording.");
  });
  it("goes through the pieces one after the other and fetches the next while one plays", async () => {
    api.speak.mockImplementation(async () => ({ sound: new Blob(["x"]), parts: 3 }));
    await show(<ReadAloudButton id="a9" text="Long" held={false} />);
    await act(async () => button("Read this answer aloud").click());
    await settle();
    expect(api.speak.mock.calls.map((c) => c[1])).toEqual([0, 1]);
    const element = (player as unknown as { sound: HTMLAudioElement }).sound;
    await act(async () => void element.dispatchEvent(new Event("ended")));
    await settle();
    expect(api.speak.mock.calls.map((c) => c[1])).toEqual([0, 1, 2]);
    expect(button("Pause reading aloud")).toBeTruthy();
  });
});

describe("the settings", () => {
  const voice = { listen: true, speak: true, keep_days: 30, kept: 9, would_go: { "0": 9, "7": 1, "30": 0, "365": 0 } };
  const choose = (label: string, value: string) =>
    act(async () => {
      const id = Array.from(host.querySelectorAll("label")).find((l) => l.textContent!.startsWith(label))!.htmlFor;
      const select = host.querySelector<HTMLSelectElement>(`[id="${id}"]`)!;
      select.value = value;
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
  it("say how many recordings a shorter time deletes, and wait for the yes", async () => {
    const keep = vi.fn();
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    await show(<VoiceSettings voice={voice} onKeep={keep} onModels={() => undefined} />);
    await choose("Keep recordings", "0");
    expect(ask.mock.calls[0][0]).toMatch(/^9 recordings are older/);
    expect(keep).not.toHaveBeenCalled();
    ask.mockReturnValue(true);
    await choose("Keep recordings", "7");
    expect(ask.mock.calls[1][0]).toMatch(/^1 recording is older/);
    expect(keep).toHaveBeenLastCalledWith(7);
    await choose("Keep recordings", "365");
    expect(ask).toHaveBeenCalledTimes(2);
  });
  it("lead to the models when nothing is chosen", async () => {
    const models = vi.fn();
    await show(<VoiceSettings voice={{ ...voice, listen: false, speak: false }} onKeep={() => undefined} onModels={models} />);
    await act(async () => host.querySelector("button")!.click());
    expect(models).toHaveBeenCalled();
    expect(host.textContent).not.toContain("Read answers aloud");
  });
});
