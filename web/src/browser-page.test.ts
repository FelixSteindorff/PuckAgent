import { describe, expect, it } from "vitest";
import { pageTexts, whatChanged, type BrowserPageData, type PageNode } from "./browser-page";

const text = (s: string): PageNode => ({ k: "text", id: s, text: s });
const page = (items: PageNode[], over: Partial<BrowserPageData> = {}): BrowserPageData => ({ url: "https://a.example/", title: "A", lang: "de", doc: "d1", cut: false, items, said: [], ...over });
const alert = (s: string): PageNode => ({ k: "alert", id: `a${s}`, items: [text(s)] });
const word: PageNode = { k: "field", id: "f", name: "Password", type: "password", purpose: "password", filled: true, secret: true };

describe("what is said when the page changed", () => {
  it("names a new page by its errors, not by all its words", () => {
    expect(whatChanged(null, page([text("Welcome")]), "no")).toEqual({ kind: "page", text: "" });
    expect(whatChanged(page([]), page([text("Welcome"), alert("Wrong password")], { doc: "d2" }), "now")).toEqual({ kind: "page", text: "Wrong password" });
  });

  it("says only the new words after an action, an error of a field and a message box included", () => {
    const before = page([text("Welcome"), word]);
    const after = page([text("Welcome"), { ...word, invalid: true, error: "Too short" }, text("2 tries left")], { said: ["Careful"] });
    expect(whatChanged(before, after, "now")).toEqual({ kind: "text", text: "Careful Too short 2 tries left" });
    expect(whatChanged(before, before, "now").kind).toBe("same");
  });

  it("says the same error again when the page sets it up again", () => {
    const again: PageNode = { k: "alert", id: "another", items: [text("Wrong password")] };
    expect(whatChanged(page([alert("Wrong password")]), page([again]), "now").text).toBe("Wrong password");
    expect(whatChanged(page([alert("Wrong password")]), page([again]), "no").kind).toBe("same");
  });

  it("does not read a clock aloud, but does say a number that answers an action", () => {
    const [a, b] = [page([text("59 seconds")]), page([text("58 seconds")])];
    expect(whatChanged(a, b, "lately").kind).toBe("same");
    expect(whatChanged(a, b, "now").text).toBe("58 seconds");
  });

  it("interrupts a page left alone only for an error", () => {
    const before = page([]);
    expect(whatChanged(before, page([text("An advertisement")]), "no").kind).toBe("same");
    expect(whatChanged(before, page([alert("Session ended")]), "no").text).toBe("Session ended");
  });

  it("keeps long news short and never reads a value", () => {
    const long = whatChanged(page([]), page([text("word ".repeat(200))]), "now").text;
    expect(long.length).toBeLessThan(230);
    expect(pageTexts([{ ...word, value: "secret" } as PageNode])).toEqual([]);
  });
});
