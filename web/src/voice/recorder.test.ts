// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import { MicrophoneError, type Take } from "./microphone";
import { MOST_SECONDS, Recorder, type Hooks } from "./recorder";

let seconds = 5;
let lost: () => void;
let take: { [K in keyof Take]: Mock<Take[K]> };
let hooks: { [K in keyof Hooks]: Mock<Hooks[K]> };
let recorder: Recorder;
const told = () => hooks.tell.mock.calls.map((c) => c[0]);
const cues = () => hooks.cue.mock.calls.map((c) => c[0]);
const settle = () => new Promise((r) => setTimeout(r, 0));

beforeEach(() => {
  seconds = 5;
  take = { seconds: vi.fn(() => seconds), finish: vi.fn(() => ({ blob: new Blob(["x"]), seconds })), drop: vi.fn() };
  hooks = {
    open: vi.fn(async (onLost: () => void) => ((lost = onLost), take)),
    cue: vi.fn(),
    deliver: vi.fn(async () => undefined),
    tell: vi.fn(),
  };
  recorder = new Recorder(hooks);
});

describe("holding", () => {
  it("sends when it is let go, with nothing in between", async () => {
    await recorder.start("main", "hold");
    recorder.send();
    expect(recorder.now().phase).toBe("idle");
    await settle();
    expect(hooks.deliver).toHaveBeenCalledTimes(1);
    expect(hooks.deliver.mock.calls[0][0]).toMatchObject({ thread: "main", seconds: 5 });
    expect(recorder.now().kept).toEqual([]);
    expect(cues()).toEqual(["send"]);
    expect(told()).toEqual(["sent"]);
  });
  it("sends nothing that is shorter than a second", async () => {
    seconds = 0.6;
    await recorder.start("main", "hold");
    recorder.send();
    await settle();
    expect(hooks.deliver).not.toHaveBeenCalled();
    expect(take.drop).toHaveBeenCalled();
    expect([cues(), told()]).toEqual([["short"], ["short"]]);
  });
  it("records nothing when the finger was gone before the browser gave the microphone", async () => {
    const opening = recorder.start("main", "hold");
    recorder.send();
    await opening;
    expect(take.drop).toHaveBeenCalled();
    expect(recorder.now().phase).toBe("idle");
    expect(told()).toEqual(["ready"]);
  });
});

describe("a locked recording", () => {
  it("goes on without a finger, and a second click right after the first does not end it", async () => {
    const opening = recorder.start("main", "hold");
    recorder.lock();
    recorder.send();
    await opening;
    expect(recorder.now()).toMatchObject({ phase: "recording", mode: "locked" });
    seconds = 0.2;
    recorder.send();
    expect(recorder.now().phase).toBe("recording");
    seconds = 3;
    recorder.send();
    await settle();
    expect(hooks.deliver).toHaveBeenCalledTimes(1);
    expect(cues()).toEqual(["lock", "send"]);
  });
  it("is gone when it is discarded", async () => {
    await recorder.start("main", "locked");
    recorder.discard();
    await settle();
    expect(take.drop).toHaveBeenCalled();
    expect(hooks.deliver).not.toHaveBeenCalled();
    expect(recorder.now().kept).toEqual([]);
    expect([cues(), told()]).toEqual([["discard"], ["discarded"]]);
  });
});

describe("an interruption is not letting go", () => {
  it.each([
    ["the microphone is taken away", () => lost()],
    ["the page is hidden", () => {
      vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
      document.dispatchEvent(new Event("visibilitychange"));
    }],
    ["the window loses the finger", () => window.dispatchEvent(new Event("blur"))],
  ])("nothing is sent and nothing is lost: %s", async (_what, happens) => {
    await recorder.start("t1", "hold");
    happens();
    await settle();
    expect(hooks.deliver).not.toHaveBeenCalled();
    expect(recorder.now().kept).toMatchObject([{ thread: "t1", seconds: 5, why: "interrupted", sending: false }]);
    expect([cues(), told()]).toEqual([["kept"], ["interrupted"]]);
    // closing the page asks first
    const leaving = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(leaving);
    expect(leaving.defaultPrevented).toBe(true);
    recorder.sendKept(recorder.now().kept[0].id);
    await settle();
    expect(hooks.deliver).toHaveBeenCalledTimes(1);
    expect(recorder.now().kept).toEqual([]);
    vi.restoreAllMocks();
  });
  it("another window in front does not stop a locked one", async () => {
    await recorder.start("t1", "locked");
    window.dispatchEvent(new Event("blur"));
    expect(recorder.now().phase).toBe("recording");
  });
  it("stops after eight minutes and keeps them", async () => {
    vi.useFakeTimers();
    await recorder.start("main", "locked");
    seconds = MOST_SECONDS;
    vi.advanceTimersByTime(300);
    vi.useRealTimers();
    expect(recorder.now()).toMatchObject({ phase: "idle", kept: [{ why: "limit" }] });
  });
});

it("a recording the server did not take is kept with the reason", async () => {
  hooks.deliver.mockRejectedValueOnce(new Error("Cannot reach your Puck right now."));
  await recorder.start("main", "hold");
  recorder.send();
  await settle();
  expect(recorder.now().kept).toMatchObject([{ why: "unsent", sending: false, detail: "Cannot reach your Puck right now." }]);
  expect(told()).toEqual(["unsent"]);
  recorder.dropKept(recorder.now().kept[0].id);
  expect(recorder.now().kept).toEqual([]);
});

it("says nothing while the microphone is open", async () => {
  let arrived = () => undefined as void;
  hooks.deliver.mockImplementationOnce(() => new Promise<void>((r) => (arrived = r)));
  await recorder.start("main", "hold");
  recorder.send();
  await settle();
  await recorder.start("main", "locked");
  arrived();
  await settle();
  expect(told()).toEqual([]);
  recorder.discard();
  expect(told()).toEqual(["sent", "discarded"]);
});

it("why there is no microphone is said, and the next try is free", async () => {
  hooks.open.mockRejectedValueOnce(new MicrophoneError("denied"));
  await recorder.start("main", "hold");
  expect(told()).toEqual(["denied"]);
  await recorder.start("main", "locked");
  expect(recorder.now().phase).toBe("recording");
});
