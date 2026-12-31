/**
 * The page in the agent's browser as controls (docs/browser.md): the shapes the runtime sends,
 * the calls, and what to say when a page changed. Drawn by `components/BrowserPage.tsx`.
 */
import { request } from "./api";
import type { CaptchaHere } from "./browser-captcha";

interface Base {
  id: string;
  name?: string;
  /** what to call it when the page gives it no name */
  hint?: string;
  desc?: string;
  disabled?: boolean;
  expanded?: boolean | "mixed";
  pressed?: boolean | "mixed";
  selected?: boolean | "mixed";
  current?: boolean;
}
interface Checked extends Base {
  required?: boolean;
  invalid?: boolean;
  error?: string;
}
export type PageNode =
  | (Base & { k: "text"; text: string })
  | (Base & { k: "heading"; level: number; items: PageNode[] })
  | (Base & { k: "link" | "image" | "file" })
  | (Base & { k: "button"; value?: string })
  | FieldNode
  | TickNode
  | SelectNode
  | (Base & { k: "region"; role: string; items: PageNode[] })
  | (Base & { k: "group" | "frame" | "alert" | "status"; items: PageNode[] })
  | (Base & { k: "list"; ordered: boolean; rows: Array<{ id: string; items: PageNode[] }> })
  | (Base & { k: "table"; rows: Array<{ id: string; cells: Array<{ id: string; head: boolean; items: PageNode[] }> }> });
export interface FieldNode extends Checked {
  k: "field";
  type: string;
  purpose: "" | "username" | "password" | "new-password" | "code" | "card";
  filled: boolean;
  /** a password, a code: its content is never sent, only that there is one */
  secret?: boolean;
  value?: string;
  lines?: boolean;
  readonly?: boolean;
  placeholder?: string;
  max?: number;
  min?: string;
  upto?: string;
  step?: string;
  inputmode?: string;
}
export interface TickNode extends Checked {
  k: "checkbox" | "radio" | "switch";
  checked: boolean | "mixed";
  group?: string;
}
export interface SelectNode extends Checked {
  k: "select";
  multiple: boolean;
  options: Array<{ v: number; label: string; selected: boolean; disabled?: boolean; group?: string }>;
}

export interface BrowserPageData {
  url: string;
  title: string;
  lang: string;
  /** changes with every loaded document */
  doc: string;
  /** the page is longer than what was read */
  cut: boolean;
  items: PageNode[];
  /** what the page said in message boxes */
  said: string[];
  note?: string;
  /** a captcha the person can listen to or ask for help with */
  captcha?: CaptchaHere | null;
}

export interface PageAction {
  action: "fill" | "click" | "select" | "key" | "back" | "reload" | "navigate";
  ref?: string;
  text?: string;
  values?: number[];
  key?: string;
  enter?: boolean;
  url?: string;
}

export interface BrowserSites {
  available: boolean;
  sites: Array<{ site: string; signed_in: boolean; since: string }>;
}

const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });
const pagePath = (thread: string) => `/api/browser/${encodeURIComponent(thread)}/page`;
export const pageApi = {
  read: (thread: string) => request<BrowserPageData>(pagePath(thread)),
  act: (thread: string, body: PageAction) => request<BrowserPageData>(pagePath(thread), post(body)),
  sites: () => request<BrowserSites>("/api/browser-sites"),
  signOut: (site: string) => request<BrowserSites>(`/api/browser-sites/${encodeURIComponent(site)}`, { method: "DELETE" }),
};

/** Every readable text of a page: words, error messages, the errors of fields. Never a value. */
export function pageTexts(items: PageNode[], out: string[] = []): string[] {
  for (const n of items) {
    if (n.k === "text") out.push(n.text);
    else {
      if ("error" in n && n.error) out.push(n.error);
      if (n.desc) out.push(n.desc);
    }
    if ("items" in n) pageTexts(n.items, out);
    if (n.k === "list") n.rows.forEach((r) => pageTexts(r.items, out));
    if (n.k === "table") n.rows.forEach((r) => r.cells.forEach((c) => pageTexts(c.items, out)));
  }
  return out;
}

/** The error messages. With `old`, only the messages of the page itself that are set up anew. */
function alerts(items: PageNode[], out: string[] = [], old?: PageNode[]): string[] {
  const known = old && alertIds(old);
  const walk = (list: PageNode[]) => {
    for (const n of list) {
      if (n.k === "alert") {
        if (!known?.has(n.id)) pageTexts(n.items, out);
        continue;
      }
      if (!known && "error" in n && n.error) out.push(n.error);
      if ("items" in n) walk(n.items);
    }
  };
  walk(items);
  return out;
}

function alertIds(items: PageNode[], out = new Set<string>()): Set<string> {
  for (const n of items) {
    if (n.k === "alert") out.add(n.id);
    if ("items" in n) alertIds(n.items, out);
  }
  return out;
}

const SHORT = 220;
const brief = (texts: string[]): string => {
  const all = texts.join(" ");
  return all.length > SHORT ? `${all.slice(0, SHORT).replace(/\s\S*$/, "")} …` : all;
};

export interface PageChange {
  /** another document, new words on the same one, or nothing worth a word */
  kind: "page" | "text" | "same";
  text: string;
}

/**
 * What a person who does not see the page should hear about the step from one state to the
 * next: a new page by its title and its errors, on the same page only the words that are new.
 * `acted`: this is the answer to something they did ("now"), or comes a moment after it
 * ("lately"), when a counter that ticks is no answer; else only errors are worth interrupting.
 */
export function whatChanged(before: BrowserPageData | null, after: BrowserPageData, acted: "now" | "lately" | "no"): PageChange {
  const said = after.said;
  if (!before || before.doc !== after.doc) return { kind: "page", text: brief([...said, ...alerts(after.items)]) };
  const same = (x: string) => (acted === "now" ? x : x.replace(/\d+/g, "0"));
  const known = new Set(pageTexts(before.items).map(same));
  const fresh = [...new Set(acted === "no" ? alerts(after.items) : pageTexts(after.items))].filter((x) => !known.has(same(x)));
  // "wrong password" for the second time: a message set up anew answers this action, too
  if (!fresh.length && acted === "now") alerts(after.items, fresh, before.items);
  return said.length + fresh.length ? { kind: "text", text: brief([...said, ...fresh]) } : { kind: "same", text: "" };
}

const PREF = "nanomuse_browser_view";
/** Which view of a page this device showed last: the picture or the controls. */
export function pagePreferred(): boolean {
  try {
    return localStorage.getItem(PREF) === "page";
  } catch {
    return false;
  }
}
export function preferPage(on: boolean): void {
  try {
    localStorage.setItem(PREF, on ? "page" : "picture");
  } catch {
    // private mode: the choice lasts for this view
  }
}
