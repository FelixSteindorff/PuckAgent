import { afterEach, describe, expect, it, vi } from "vitest";
import { takeLink } from "./link";

/** The test runs in node: a window whose address changes with `replaceState`, and a storage. */
function open(href: string, kept: string | null = null) {
  let url = new URL(href);
  const stored = new Map<string, string>(kept === null ? [] : [["nanomuse_token", kept]]);
  const entries = [href];
  const location = {
    get href() { return url.href; },
    get hash() { return url.hash; },
    get pathname() { return url.pathname; },
    get search() { return url.search; },
  };
  const put = (to: string) => { url = new URL(to || url.pathname, url); };
  vi.stubGlobal("window", {
    location,
    history: {
      replaceState: (_: unknown, __: string, to: string) => { put(to); entries[entries.length - 1] = url.href; },
      pushState: (_: unknown, __: string, to: string) => { put(to); entries.push(url.href); },
    },
  });
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => void stored.set(key, value),
    removeItem: (key: string) => void stored.delete(key),
  });
  return { entries, stored };
}

afterEach(() => vi.unstubAllGlobals());

describe("takeLink", () => {
  it("signs a new device in and leaves no token in the address or the history", () => {
    const { entries, stored } = open("http://192.168.1.20:8787/#token=abc");
    expect(takeLink()).toEqual({ token: "abc", named: null });
    expect([...stored.values()]).toEqual(["abc"]);
    expect(entries).toEqual(["http://192.168.1.20:8787/"]);
  });

  it("opens the section a link names next to its token", () => {
    const { entries } = open("http://192.168.1.20:8787/#devices&token=abc");
    expect(takeLink()).toEqual({ token: "abc", named: { tab: "devices" } });
    expect(entries).toEqual(["http://192.168.1.20:8787/"]);
  });

  it("takes a new token over the one kept so far", () => {
    const { stored } = open("http://192.168.1.20:8787/#token=new", "old");
    expect(takeLink().token).toBe("new");
    expect([...stored.values()]).toEqual(["new"]);
  });

  it("keeps the token when a link only names a section", () => {
    const { entries } = open("http://192.168.1.20:8787/?x=1#routines", "old");
    expect(takeLink()).toEqual({ token: "old", named: { tab: "tasks", view: "routines" } });
    expect(entries).toEqual(["http://192.168.1.20:8787/?x=1"]);
  });
});
