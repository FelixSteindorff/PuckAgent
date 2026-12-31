// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { VoiceError } from "../api";
import { ChatModel, ModelsPage, type Change, type Look, type PageView, type TaskView } from "./page";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
const none = { provider: "", model: "" };
const task = (over: Partial<TaskView>): TaskView => ({
  id: "speak", needs: "voice", source: "p", provider: "Far", model: "tts", state: "ok", code: "", detail: "", fit: "yes", automatic: none, standin: null, standin_answers: false, voice: "", speed: 1, voices: ["anna", "ben"], ...over,
});
const page = (error: PageView["error"] = null): PageView => ({
  on: true,
  providers: [{ id: "p", kind: "address", label: "Far", address: "https://speech.example/v1", place: "internet", key: "vault", tasks: ["speak", "listen"], keep: "", check: null, models: [{ id: "tts", for: { voice: "yes" } }, { id: "stt", for: { hear: "yes" } }] }],
  tasks: [task({ id: "listen", needs: "hear", source: "", provider: "", model: "", state: "none" }), task({})],
  vendors: [],
  signin: { pending: false, url: "", paste: false, error: "" },
  recall: { state: "idle", done: 0, total: 0, indexed: 0, memories: 0 },
  scan: { state: "idle", range: "", own: [], container: false, done: 0, total: 0, alive: 0, found: [] },
  chat: null,
  error,
});
const look = Object.fromEntries(["section", "heading", "row", "rowHeading", "text", "muted", "label", "field", "button", "primary", "link", "buttons", "list", "ask", "status"].map((k) => [k, {}])) as Look;
let host: HTMLDivElement;
let root: Root;
const asked: Change[] = [];
let speak: Partial<TaskView> = {};
const served = (error: PageView["error"] = null): PageView => {
  const view = page(error);
  return { ...view, tasks: [view.tasks[0], task(speak)] };
};
const hear = vi.fn(async (..._: unknown[]) => undefined);
const button = (text: string) => Array.from(host.querySelectorAll("button")).find((b) => b.textContent === text)!;
const labelled = (text: string) => host.querySelector<HTMLSelectElement>(`[id="${Array.from(host.querySelectorAll("label")).find((l) => l.textContent === text)!.htmlFor}"]`)!;
const set = (field: HTMLSelectElement, value: string) =>
  act(async () => {
    field.value = value;
    field.dispatchEvent(new Event("change", { bubbles: true }));
  });

beforeEach(async () => {
  vi.useFakeTimers();
  asked.length = 0;
  speak = {};
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  const ask = async (change?: Change) => {
    if (!change) return served();
    asked.push(change);
    return served(change.op === "choose" && !change.consent ? { code: "consent", detail: "Far" } : null);
  };
  await act(async () => root.render(<ModelsPage lang="en" look={look} level={2} ask={ask} why={String} hear={hear} />));
  await act(async () => button("Speech").click());
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

it("asks before a voice goes to the internet, in words that fit", async () => {
  expect(labelled("Model for Recognise speech").options[0].text).toBe("Off");
  await set(labelled("Model for Recognise speech"), "p\nstt");
  await act(async () => void vi.advanceTimersByTime(1000));
  const question = host.querySelector('[role="group"]')!;
  expect(question.textContent).toContain("every voice message is sent there as sound");
  expect(question.textContent).not.toContain("memor");
  expect(asked[asked.length - 1]).not.toHaveProperty("consent");
  await act(async () => button("Yes, send it there").click());
  expect(asked[asked.length - 1]).toMatchObject({ op: "choose", task: "listen", source: "p", model: "stt", consent: true });
});

it("saves the voice and its speed", async () => {
  await set(labelled("Voice"), "ben");
  await set(labelled("Speed"), "1.25");
  await act(async () => button("Save").click());
  expect(asked).toEqual([{ op: "voice", voice: "ben", speed: 1.25 }]);
});

it("offers the chat only the levels its model has, and saves the last one passed", async () => {
  const chat = task({ id: "chat", needs: "talk", effort: { levels: ["low", "max"], chosen: "", automatic: "max" } });
  const view = { ...page(), tasks: [chat, task({ id: "background", needs: "talk" })] };
  const ask = async (change?: Change) => {
    if (change) asked.push(change);
    return view;
  };
  await act(async () => root.render(<ModelsPage key="levels" lang="en" look={look} level={2} ask={ask} why={String} />));
  const levels = labelled("Thinking");
  expect(Array.from(levels.options).map((o) => o.text)).toEqual(["Automatic, that is Maximum", "Low", "Maximum"]);
  expect(host.querySelector(`[id="${levels.getAttribute("aria-describedby")}"]`)!.textContent).toContain("thinks longer");
  await set(levels, "low");
  await set(levels, "max");
  await act(async () => void vi.advanceTimersByTime(1000));
  expect(asked).toEqual([{ op: "effort", level: "max" }]);
  expect(Array.from(host.querySelectorAll("label")).filter((l) => l.textContent === "Thinking")).toHaveLength(1);
});

it("reads a vendor's voices by name, with its speeds, and says where the text goes", async () => {
  const speak = task({ voices: ["id1", "id2"], voice: "id1", voice_names: { id1: "Clara" }, speeds: [0.7, 1, 1.2], goes_to: "ElevenLabs" });
  await act(async () => root.render(<ModelsPage key="vendor" lang="en" look={look} level={2} ask={async () => ({ ...page(), tasks: [speak] })} why={String} />));
  await act(async () => button("Speech").click());
  expect(Array.from(labelled("Voice").options).map((o) => o.text)).toEqual(["The service decides", "Clara", "id2"]);
  expect(Array.from(labelled("Speed").options).map((o) => o.value)).toEqual(["0.7", "1", "1.2"]);
  expect(host.textContent).toContain("goes to ElevenLabs on the internet as text");
});

it("asks for a vendor's voices when they are looked at, once", async () => {
  let there = false;
  const ask = async (change?: Change) => {
    if (change) asked.push(change);
    return { ...page(), tasks: [task(there ? { voices: ["id1"], voice: "id1", voice_names: { id1: "Clara" } } : { voices: [], voice: "", voices_wait: true })] };
  };
  await act(async () => root.render(<ModelsPage key="waits" lang="en" look={look} level={2} ask={ask} why={String} />));
  expect(asked).toEqual([]);
  await act(async () => button("Speech").click());
  expect(asked).toEqual([{ op: "voices" }]); // it did not come, and is not asked for in a loop
  await act(async () => button("Speech").click());
  there = true;
  await act(async () => button("Speech").click());
  expect(asked).toHaveLength(2);
  expect(labelled("Voice").selectedOptions[0].text).toBe("Clara");
});

it("gives one chat a model of its own and says when that fails", async () => {
  let own = { source: "", model: "", provider: "" };
  let refuse = false;
  const view = { ...page(), providers: [{ ...page().providers[0], models: [{ id: "big", for: { talk: "yes" as const } }, { id: "tts", for: { voice: "yes" as const } }] }] };
  const ask = async (change?: Change) => {
    if (change?.source !== undefined) {
      asked.push(change);
      if (!refuse) own = { source: String(change.source), model: String(change.model), provider: "Far" };
    }
    return { ...view, thread: own, error: refuse ? { code: "no_model", detail: "" } : null };
  };
  await act(async () => root.render(<ChatModel lang="en" look={look} chat="main" ask={ask} why={String} />));
  const pick = labelled("Model for this chat");
  expect(Array.from(pick.options).map((o) => o.value)).toEqual(["", "p\nbig"]);
  expect(pick.options[0].text).toBe("As under Models");
  await set(pick, "p\nbig");
  await act(async () => void vi.advanceTimersByTime(1000));
  expect(asked).toEqual([{ op: "thread", chat: "main", source: "p", model: "big" }]);
  expect(pick.value).toBe("p\nbig");
  expect(host.querySelector('[role="status"]')!.textContent).toBe("Saved for all devices.");
  refuse = true;
  await set(pick, "");
  await act(async () => void vi.advanceTimersByTime(1000));
  expect(pick.value).toBe("p\nbig");
  expect(host.querySelector('[role="status"]')!.textContent).toContain("That did not work");
});

it("a new address for a service of speech says what goes there", async () => {
  await act(async () => button("Change").click());
  expect(host.textContent).toContain("With another address the old key is not sent along");
});

it("lets a voice be heard before it is saved", async () => {
  await set(labelled("Voice"), "ben");
  await act(async () => button("Listen to this voice").click());
  expect(hear.mock.calls[hear.mock.calls.length - 1].slice(1)).toEqual(["ben", 1]);
  expect(asked).toEqual([]);
  hear.mockRejectedValueOnce(Object.assign(new Error("voice"), { code: "voice" }));
  await act(async () => button("Listen to this voice").click());
  expect(host.querySelector('[role="status"]')!.textContent).toBe("That did not work: The service does not know this voice.");
});

it("says why a voice was not heard, and never a bare code", async () => {
  const status = () => host.querySelector('[role="status"]')!.textContent;
  hear.mockRejectedValueOnce(new VoiceError("other", "only speed 1 is supported"));
  await act(async () => button("Listen to this voice").click());
  expect(status()).toBe("That did not work: Reported by the server: only speed 1 is supported");
  for (const code of ["other", "from_later"]) {
    hear.mockRejectedValueOnce(new VoiceError(code));
    await act(async () => button("Listen to this voice").click());
    expect(status()).toBe("That did not work: No reason was given.");
  }
});

it("follows a speed that was changed elsewhere, not over one chosen here", async () => {
  speak = { speed: 1.25 };
  await act(async () => button("Save").click());
  expect(labelled("Speed").value).toBe("1.25");
  await set(labelled("Speed"), "1.5");
  speak = { speed: 1 };
  await act(async () => button("Save").click());
  expect(asked[asked.length - 1]).toEqual({ op: "voice", voice: "", speed: 1.5 });
  expect(labelled("Speed").value).toBe("1.5");
});

it("sends no speed to a voice that has only one", async () => {
  speak = { speed: 1.25, has_speed: false };
  await act(async () => button("Save").click());
  expect(Array.from(host.querySelectorAll("label")).some((l) => l.textContent === "Speed")).toBe(false);
  await act(async () => button("Listen to this voice").click());
  expect(hear.mock.calls[hear.mock.calls.length - 1].slice(1)).toEqual(["", undefined]);
  await act(async () => button("Save").click());
  expect(asked[asked.length - 1]).toEqual({ op: "voice", voice: "" });
});
