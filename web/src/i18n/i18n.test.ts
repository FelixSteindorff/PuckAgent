import { afterEach, describe, expect, it, vi } from "vitest";
import { dictionaryKeys, getLocale, intlLocale, LOCALES, num, setLocaleSetting, t } from "./index";
import de from "./de";
import ja from "./ja";
import zhCN from "./zh-CN";

// The app's source, as text, so the dictionary can be checked against what is actually rendered.
const SOURCES = import.meta.glob<string>(["../**/*.ts", "../**/*.tsx", "!../**/*.test.ts", "!../i18n/**"], {
  query: "?raw",
  import: "default",
  eager: true,
});

afterEach(() => {
  vi.unstubAllGlobals();
  setLocaleSetting("en");
});

describe("automatic language", () => {
  it.each([
    [["en-US", "ja-JP"], "en"],
    [["en-GB", "zh-CN"], "en"],
    [["fr-FR", "ja-JP", "en"], "ja"],
    [["de-DE", "ja-JP", "en"], "de"],
    [["de-AT"], "de"],
    [["den"], "en"],
    [["zh-TW", "ja-JP"], "zh-CN"],
    [["fr"], "en"],
  ] as const)("uses the first supported browser preference in %j", (languages, expected) => {
    vi.stubGlobal("navigator", { language: languages[0], languages });
    setLocaleSetting("auto");
    expect(getLocale()).toBe(expected);
  });
});

describe("t", () => {
  it("returns the English key when there is no translation", () => {
    setLocaleSetting("en");
    expect(t("Nothing here")).toBe("Nothing here");
    expect(t("Hi, {name}", { name: "Sam" })).toBe("Hi, Sam");
  });

  it("translates and keeps placeholders", () => {
    setLocaleSetting("zh-CN");
    expect(getLocale()).toBe("zh-CN");
    expect(t("Feed")).toBe("动态");
    expect(t("Hi, I'm {name}.", { name: "Muse" })).toBe("你好，我是 Muse。");
    expect(t("{n} frames", { n: 3 })).toBe("3 帧");
  });

  it("translates into Japanese and keeps placeholders", () => {
    setLocaleSetting("ja");
    expect(getLocale()).toBe("ja");
    expect(t("Feed")).toBe("フィード");
    expect(t("Hi, I'm {name}.", { name: "Muse" })).toBe("こんにちは、Muse です。");
    expect(t("{n} frames", { n: 3 })).toBe("3 フレーム");
  });

  it("translates into German, with the words of the iPhone app, and keeps placeholders", () => {
    setLocaleSetting("de");
    expect(getLocale()).toBe("de");
    expect(["Chat", "Feed", "Ideas", "Tasks", "Now", "Goals", "Routines", "Library"].map((k) => t(k))).toEqual([
      "Chat", "Feed", "Ideen", "Aufgaben", "Aktuell", "Ziele", "Routinen", "Bibliothek",
    ]);
    expect(t("{n} waiting for you", { n: 3 })).toBe("3 warten auf dich");
  });

  it("writes dates and numbers as the language does", () => {
    setLocaleSetting("de");
    expect(intlLocale()).toBe("de-DE");
    expect(num(1234.5, 2)).toBe("1234,50");
    setLocaleSetting("en");
    expect(num(1234.5, 2)).toBe("1234.50");
    expect(num(10)).toBe("10");
  });

  it("tells the page its language, so a screen reader takes the right voice", () => {
    const html = { lang: "" };
    vi.stubGlobal("document", { documentElement: html });
    for (const { value } of LOCALES) {
      setLocaleSetting(value);
      expect(html.lang).toBe(getLocale());
    }
  });

  it("leaves unknown placeholders alone rather than printing undefined", () => {
    setLocaleSetting("en");
    expect(t("Due in {n} days")).toBe("Due in {n} days");
  });
});

/** Every `t("...")` literal in the app source. */
function sourceKeys(): Set<string> {
  const keys = new Set<string>();
  const re = /\bt\(\s*"((?:[^"\\]|\\.)*)"/g;
  for (const src of Object.values(SOURCES)) {
    for (const m of src.matchAll(re)) keys.add(m[1].replace(/\\"/g, '"'));
  }
  // the task rows pass their words on as data
  const tasks = SOURCES["../screens/TasksScreen.tsx"] ?? "";
  for (const m of tasks.matchAll(/\b(?:label|title|said|approval|question|hold|proposal|routine|reminder): "([A-Z][^"]*)"/g)) keys.add(m[1]);
  for (const src of Object.values(SOURCES)) for (const m of src.matchAll(/\btoast\(\s*(?:\w+ \? )?"([^"]+)"(?: : "([^"]+)")?/g)) for (const k of m.slice(1)) if (k) keys.add(k);
  return keys;
}

describe("zh-CN dictionary", () => {
  it("sees the app source", () => {
    expect(Object.keys(SOURCES).length).toBeGreaterThan(10);
  });

  it("covers every literal string the app translates", () => {
    const missing = [...sourceKeys()].filter((k) => !(k in zhCN)).sort();
    expect(missing, `strings without a 简体中文 translation:\n${missing.join("\n")}`).toEqual([]);
  });

  it("keeps the same placeholders as the English text", () => {
    const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    const broken = dictionaryKeys("zh-CN").filter((k) => JSON.stringify(vars(k)) !== JSON.stringify(vars(zhCN[k])));
    expect(broken, `placeholders differ:\n${broken.join("\n")}`).toEqual([]);
  });

  it("has no empty translations", () => {
    expect(dictionaryKeys("zh-CN").filter((k) => !zhCN[k].trim())).toEqual([]);
  });
});

describe("ja dictionary", () => {
  it("covers the same keys as Chinese, including notices sent by the runtime", () => {
    expect(dictionaryKeys("ja").sort()).toEqual(dictionaryKeys("zh-CN").sort());
  });

  it("covers every literal string the app translates", () => {
    const missing = [...sourceKeys()].filter((k) => !(k in ja)).sort();
    expect(missing, `strings without a 日本語 translation:\n${missing.join("\n")}`).toEqual([]);
  });

  it("keeps the same placeholders as the English text", () => {
    const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    const broken = dictionaryKeys("ja").filter((k) => JSON.stringify(vars(k)) !== JSON.stringify(vars(ja[k])));
    expect(broken, `placeholders differ:\n${broken.join("\n")}`).toEqual([]);
  });

  it("has no empty translations", () => {
    expect(dictionaryKeys("ja").filter((k) => !ja[k].trim())).toEqual([]);
  });
});

describe("de dictionary", () => {
  it("covers the same keys as Chinese and Japanese, including notices sent by the runtime", () => {
    expect(dictionaryKeys("de").sort()).toEqual(dictionaryKeys("zh-CN").sort());
  });

  it("covers every literal string the app translates", () => {
    const missing = [...sourceKeys()].filter((k) => !(k in de)).sort();
    expect(missing, `strings without a German translation:\n${missing.join("\n")}`).toEqual([]);
  });

  it("keeps the same placeholders as the English text", () => {
    const vars = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    const broken = dictionaryKeys("de").filter((k) => JSON.stringify(vars(k)) !== JSON.stringify(vars(de[k])));
    expect(broken, `placeholders differ:\n${broken.join("\n")}`).toEqual([]);
  });

  it("has no empty translations", () => {
    expect(dictionaryKeys("de").filter((k) => !de[k].trim())).toEqual([]);
  });

  it("says du", () => {
    expect(dictionaryKeys("de").filter((k) => /(?<![.:?„] )(?<!^)\b(Sie|Ihnen|Ihrer?|Ihrem)\b/.test(de[k]))).toEqual([]);
  });
});

describe("localLabel", () => {
  it("translates the fixed part of a server label and keeps the user's words", async () => {
    const { localLabel } = await import("./index");
    setLocaleSetting("zh-CN");
    expect(localLabel("Working on your goal: Run a 10k")).toBe("推进目标：Run a 10k");
    expect(localLabel("Reminder: call mum")).toBe("提醒：call mum");
    expect(localLabel("Tidied memory")).toBe("整理了记忆");
    expect(localLabel("Something else")).toBe("Something else");
    setLocaleSetting("ja");
    expect(localLabel("Working on your goal: Run a 10k")).toBe("目標に取り組み中: Run a 10k");
    expect(localLabel("Tidied memory")).toBe("記憶を整理しました");
    setLocaleSetting("en");
    expect(localLabel("Check-in: Japanese")).toBe("Check-in: Japanese");
  });
});

describe("localReason", () => {
  it("says why the Sentinel asked in the person's words, keeping the tool and the target", async () => {
    const { localReason } = await import("./index");
    setLocaleSetting("en");
    expect(localReason("'shell' is in always_ask_tools")).toBe("shell is on your always-ask list");
    expect(localReason("it runs a command")).toBe("it runs a command");
    expect(localReason("matched rule tool='shell' match=rm")).toBe("matched rule tool='shell' match=rm");
    setLocaleSetting("zh-CN");
    expect(localReason("'shell' is in always_ask_tools")).toBe("shell 在你的「总是询问」列表里");
    expect(localReason("it runs a command")).toBe("要运行一条命令");
    expect(
      localReason("private data was read earlier in this conversation and 'web_fetch' can send data to example.org, which is not on sentinel.egress_allowlist"),
    ).toBe("这段对话早些时候读取过私密数据，而 web_fetch 可能把它发给 example.org，这个地址不在你的允许列表里");
    setLocaleSetting("de");
    expect(localReason("command looks dangerous: recursive force delete")).toBe("gefährlicher Befehl: löscht Ordner samt Inhalt ohne Nachfrage");
    expect(localReason("kim@example.org is not in the address book")).toBe("nicht in deinen Kontakten: kim@example.org");
  });
});

describe("localDetail", () => {
  it("translates a server sentence that carries a number", async () => {
    const { localDetail } = await import("./index");
    setLocaleSetting("zh-CN");
    expect(localDetail("the file is larger than 25 MB")).toBe("文件超过了 25 MB。");
    expect(localDetail("empty file")).toBe("文件是空的");
    setLocaleSetting("ja");
    expect(localDetail("the file is larger than 25 MB")).toBe("ファイルが 25 MB より大きいです。");
    expect(localDetail("empty file")).toBe("空のファイル");
    setLocaleSetting("en");
    expect(localDetail("the file is larger than 25 MB")).toBe("The file is larger than 25 MB.");
  });
});

describe("the way the app speaks", () => {
  it.each([
    ["zh-CN", zhCN],
    ["ja", ja],
    ["de", de],
  ] as const)("%s and its English have no dashes and no exclamation marks", (_, words) => {
    const loud = Object.entries(words).filter((pair) => pair.some((text) => /[—–]|[!！](?=\s|$|[」”“"])/.test(text)));
    expect(loud).toEqual([]);
  });
});
