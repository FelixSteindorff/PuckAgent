import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { busy, ModelsPage, news, offers, recallText, scanHint, taskState, type Look, type PageView, type TaskView } from "./page";
import { WORDS, words } from "./words";

// no Node types in this app: the module's name is kept from the type checker, as in theme.test.ts
const fs = "node:fs";
const { readFileSync } = (await import(/* @vite-ignore */ fs)) as { readFileSync: (path: URL, encoding: string) => string };
const say = words("en");
const task = (over: Partial<TaskView> = {}): TaskView => ({
  id: "chat", needs: "talk", source: "ep-1", provider: "Gate", model: "big", state: "untried", code: "", detail: "", fit: "yes",
  automatic: { provider: "Box", model: "local" }, standin: { provider: "Box", model: "local" }, standin_answers: false, ...over,
});
const view = (over: Partial<PageView> = {}): PageView => ({
  on: true,
  providers: [{
    id: "ep-1", kind: "address", label: "Gate", address: "https://gateway.example/v1", place: "internet", key: "vault", tasks: ["chat"], keep: "", check: null,
    models: [{ id: "odd", for: { talk: "unknown", recall: "unknown" } }, { id: "big", for: { talk: "yes" } }, { id: "embed", for: { recall: "yes" } }],
  }],
  tasks: [task()],
  vendors: [],
  signin: { pending: false, url: "", paste: false, error: "" },
  recall: { state: "idle", done: 0, total: 0, indexed: 3, memories: 9 },
  scan: { state: "idle", range: "", own: ["192.168.7.0/24"], container: false, done: 0, total: 0, alive: 0, found: [] },
  chat: null,
  ...over,
});

describe("the words", () => {
  it("say the same with the same placeholders in every language", () => {
    const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join();
    for (const [key, all] of Object.entries(WORDS)) {
      expect(all.every((s) => s.trim()), key).toBe(true);
      expect(new Set(all.map(vars)).size, key).toBe(1);
      expect(all.join(" "), key).not.toMatch(/[–—!！]|Embedding|Endpoint|Slot\b/i);
    }
  });
  it("are the ones the iPhone says", () => {
    const { strings } = JSON.parse(readFileSync(new URL("../../../android/src/ios/Localizable.xcstrings", import.meta.url), "utf8"));
    const ours = Object.keys(strings).filter((k) => k.startsWith("modelspage."));
    expect(ours.length).toBeGreaterThan(150);
    for (const key of ours) {
      const say = (lang: string) => strings[key].localizations[lang].stringUnit.value;
      const all = WORDS[key.slice("modelspage.".length) as keyof typeof WORDS];
      expect(["en", "de", "zh-Hans", "ja"].map(say), key).toEqual([...all]);
      const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join();
      expect(new Set(["es", "fr", "ko", "ru", "zh-Hant", "en"].map((l) => vars(say(l)))).size, key).toBe(1);
    }
  });
  it("follow the app's language, English otherwise", () => {
    expect([words("zh-CN")("providers"), words("de")("providers"), words("fr")("providers")]).toEqual(["服务商", "Anbieter", "Providers"]);
  });
});

describe("a task", () => {
  it("is offered only what fits, and what nobody knows about last and marked", () => {
    const chat = offers(say, view(), task());
    expect(chat[0].models.map((m) => m.text)).toEqual(["big (Gate)", "odd (Gate), fit not known"]);
    const recall = offers(say, view(), task({ id: "recall", needs: "recall" }));
    expect(recall[0].models.map((m) => m.value)).toEqual(["ep-1\nembed", "ep-1\nodd"]);
    expect(offers(say, view(), task({ needs: "video" }))).toEqual([]);
  });
  it("says why it does not answer in plain words, the server's own only when there are none", () => {
    expect(taskState(say, task({ state: "failed", code: "key" }))).toContain("was refused");
    expect(taskState(say, task({ state: "failed", code: "other", detail: "HTTP 500" }))).toContain("HTTP 500");
    expect(taskState(say, task({ state: "ok", code: "listed_only" }))).toContain("cost nothing");
  });
});

describe("the status line", () => {
  it("hears results, not every step", () => {
    const before = view({ tasks: [task({ state: "checking" })], recall: { state: "running", done: 1, total: 100, indexed: 1, memories: 100 } });
    expect(busy(before)).toBe(true);
    expect(news(say, view(), before)).toBe("Reading memories in: 1 of 100");
    const step = view({ ...before, recall: { ...before.recall, done: 20 } });
    expect(news(say, before, step)).toBe("");
    const quarter = view({ tasks: [task({ state: "ok" })], recall: { ...before.recall, done: 25 } });
    expect(news(say, before, quarter)).toBe("Chat: Now: big from Gate. It answers. Reading memories in: 25 of 100");
    const done = view({ recall: { ...before.recall, state: "done", done: 100 } });
    expect(news(say, quarter, done)).toBe("All 100 memories are read in.");
    const signing = view({ signin: { pending: true, url: "https://example.com", paste: true, error: "" } });
    expect(news(say, signing, view())).toBe("Sign-in stopped.");
    expect(news(say, signing, view({ signin: { pending: false, url: "", paste: false, error: "no" } }))).toBe("That did not work: no");
    expect(recallText(say, view().recall)).toBe("3 of 9 memories are read in.");
  });
  it("tells a container that sees nobody from a network without a server", () => {
    const scan = { ...view().scan, state: "done" as const };
    expect(scanHint(say, scan)).toContain("No model server answered");
    expect(scanHint(say, { ...scan, container: true })).toContain("Docker");
    expect(scanHint(say, { ...scan, container: true, alive: 1 })).toContain("Docker");
    expect(scanHint(say, { ...scan, container: true, alive: 2, range: "192.168.9.0/24" })).not.toContain("Docker");
    expect(scanHint(say, { ...scan, container: true, alive: 2, range: "192.168.7.0/24" })).toContain("Docker");
  });
});

it("has its status line from the start", () => {
  const look = new Proxy({}, { get: () => ({}) }) as Look;
  const html = renderToStaticMarkup(createElement(ModelsPage, { lang: "en", look, level: 2, ask: async () => view(), why: String }));
  expect(html).toContain('role="status">Loading');
});

describe("the tasks for speech", () => {
  const speak = task({ id: "speak", needs: "voice", model: "tts", voice: "anna", speed: 1.25, voices: ["anna", "ben"], standin: null, automatic: { provider: "", model: "" } });
  const listen = task({ id: "listen", needs: "hear", source: "", provider: "", model: "", state: "none", standin: null, automatic: { provider: "", model: "" } });
  const page = view({
    providers: [{ ...view().providers[0], models: [{ id: "tts", for: { voice: "yes" } }, { id: "stt", for: { hear: "yes" } }, { id: "big", for: { talk: "yes" } }] }],
    tasks: [listen, speak],
  });
  it("are offered what hears and what speaks", () => {
    expect(offers(say, page, listen)[0].models.map((m) => m.text)).toEqual(["stt (Gate)"]);
    expect(offers(say, page, speak)[0].models.map((m) => m.text)).toEqual(["tts (Gate)"]);
  });
});
