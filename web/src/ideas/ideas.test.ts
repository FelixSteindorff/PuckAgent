import { describe, expect, it } from "vitest";
import { asIdea, catalogue } from "./index";

// The three copies of the catalogue, as text.
const COPIES = import.meta.glob<string>(
  [
    "./ideas.*.json",
    "../../../android/src/android/app/src/main/assets/nanomuse/ideas.*.json",
    "../../../android/src/ios/NanoMuse/Resources/ideas.*.json",
  ],
  { query: "?raw", import: "default", eager: true },
);
const copy = (suffix: string) => Object.entries(COPIES).find(([k]) => k.endsWith(suffix))?.[1];

/**
 * The copies as they are written, line endings aside. `.gitattributes` pins the Android and
 * iPhone assets to LF, while a `core.autocrlf=true` checkout
 * (Windows, the platform whose release is built there too) hands this tree's own copy over
 * with CRLF: the files are one text, and the comparison is about the words in it.
 */
const text = (body: string | undefined): string => (body ?? "").replace(/\r\n/g, "\n");

describe("the Ideas catalogue", () => {
  it.each(["en", "zh", "ja"])("ideas.%s.json matches both phones (contract C5)", (lang) => {
    const ours = copy(`/src/ideas/ideas.${lang}.json`) ?? copy(`./ideas.${lang}.json`);
    const android = copy(`/assets/nanomuse/ideas.${lang}.json`);
    const ios = copy(`/NanoMuse/Resources/ideas.${lang}.json`);
    expect(ours, "our copy").toBeTruthy();
    expect(android, "the Android asset").toBeTruthy();
    expect(ios, "the iPhone asset").toBeTruthy();
    expect(text(ours) === text(android), `web/src/ideas/ideas.${lang}.json differs from the Android asset`).toBe(true);
    expect(text(ours) === text(ios), `web/src/ideas/ideas.${lang}.json differs from the iPhone asset`).toBe(true);
  });

  it("ideas.de.json matches the iPhone", () => {
    const ours = copy("./ideas.de.json");
    expect(ours).toBeTruthy();
    expect(text(ours) === text(copy("/NanoMuse/Resources/ideas.de.json")), "differs from the iPhone asset").toBe(true);
  });

  it("has six sections of four ideas in every language, with the same ids", () => {
    const en = catalogue("en");
    const zh = catalogue("zh-CN");
    const ja = catalogue("ja-JP");
    const de = catalogue("de-DE");
    expect(de.sections.map((s) => s.ideas.map((x) => x.id))).toEqual(en.sections.map((s) => s.ideas.map((x) => x.id)));
    expect(de.sections[0].title).toBe("Reisen");
    expect(catalogue("ja")).toBe(ja);
    expect(ja.sections[0].title).toBe("旅行");
    expect(en.sections.map((s) => s.id)).toEqual(["travel", "work", "life", "learn", "family", "more"]);
    expect(zh.sections.map((s) => s.id)).toEqual(en.sections.map((s) => s.id));
    expect(ja.sections.map((s) => s.id)).toEqual(en.sections.map((s) => s.id));
    for (const [i, s] of en.sections.entries()) {
      expect(s.ideas).toHaveLength(4);
      expect(zh.sections[i].ideas.map((x) => x.id)).toEqual(s.ideas.map((x) => x.id));
      expect(ja.sections[i].ideas.map((x) => x.id)).toEqual(s.ideas.map((x) => x.id));
    }
    expect(catalogue("fr")).toBe(en);
    const marks = (c: typeof en) => c.sections.flatMap((s) => s.ideas.map(({ id, kind, category, time }) => ({ id, kind, category, time })));
    for (const other of [zh, ja, de]) expect(marks(other), "a language changes the words, not what an idea does").toEqual(marks(en));
    for (const idea of marks(en)) {
      if (idea.kind === "ROUTINE") expect(idea.time, idea.id).toMatch(/^\d{2}:\d{2}$/);
      if (idea.kind === "GOAL") expect(idea.category, idea.id).toBeTruthy();
    }
  });

  it("turns a catalogue idea into the page's shape", () => {
    const routine = catalogue("en").sections.flatMap((s) => s.ideas).find((x) => x.kind === "ROUTINE")!;
    const idea = asIdea(routine);
    expect(idea.kind).toBe("routine");
    expect(idea.time).toMatch(/^\d{2}:\d{2}$/);
    expect(idea.detail).toBe(routine.body);
    expect(idea.emoji).toBe(routine.emoji);
  });
});
