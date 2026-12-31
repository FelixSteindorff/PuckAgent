/**
 * Small gettext-style i18n: the English source text is the key, `t()` looks it up in the
 * dictionary of the current locale and falls back to the key itself. No dependency, no
 * extraction step. Write each string in English and add it to zh-CN.ts, ja.ts and de.ts.
 *
 * The locale is a device setting (localStorage), separate from the agent's reply language
 * in Settings: "auto" follows the browser, otherwise English, Deutsch, 简体中文 or
 * 日本語.
 */
import { useSyncExternalStore } from "react";
import de from "./de";
import ja from "./ja";
import said from "./reasons.json";
import zhCN from "./zh-CN";

export type Locale = "en" | "zh-CN" | "ja" | "de";
export type LocaleSetting = Locale | "auto";

export const LOCALES: Array<{ value: LocaleSetting; label: string }> = [
  { value: "auto", label: "Auto" },
  { value: "en", label: "English" },
  { value: "de", label: "Deutsch" },
  { value: "zh-CN", label: "简体中文" },
  { value: "ja", label: "日本語" },
];

const STORAGE_KEY = "nanomuse_locale";
const DICTS: Record<Locale, Record<string, string>> = { en: {}, "zh-CN": zhCN, ja, de };

function load(): LocaleSetting {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    if (v === "en" || v === "zh-CN" || v === "ja" || v === "de" || v === "auto") return v;
  } catch {
    // private mode / no storage: stay on auto
  }
  return "auto";
}

let setting: LocaleSetting = load();
const listeners = new Set<() => void>();

/** Use the first supported language in the browser's order, including English. */
export function detectLocale(): Locale {
  const langs = typeof navigator === "undefined" ? [] : [navigator.language, ...(navigator.languages ?? [])];
  for (const l of langs) {
    if (/^en\b/i.test(l ?? "")) return "en";
    if (/^de\b/i.test(l ?? "")) return "de";
    if (/^ja\b/i.test(l ?? "")) return "ja";
    if (/^zh\b/i.test(l ?? "")) return "zh-CN";
  }
  return "en";
}

export function getLocaleSetting(): LocaleSetting {
  return setting;
}

export function getLocale(): Locale {
  return setting === "auto" ? detectLocale() : setting;
}

export function setLocaleSetting(next: LocaleSetting): void {
  setting = next;
  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // fine — the choice lasts for this page then
  }
  applyLang();
  listeners.forEach((fn) => fn());
}

/** `<html lang>` follows the locale so fonts, hyphenation and screen readers agree with the text. */
export function applyLang(): void {
  if (typeof document !== "undefined") document.documentElement.lang = getLocale();
}

function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** Re-renders the component when the locale changes. */
export function useLocale(): Locale {
  return useSyncExternalStore(subscribe, getLocale, getLocale);
}

export function useLocaleSetting(): LocaleSetting {
  return useSyncExternalStore(subscribe, getLocaleSetting, getLocaleSetting);
}

export type Vars = Record<string, string | number>;

function interpolate(text: string, vars?: Vars): string {
  if (!vars) return text;
  return text.replace(/\{(\w+)\}/g, (m, k: string) => (k in vars ? String(vars[k]) : m));
}

/**
 * Translate `key` (the English text) into the current locale. `{name}` placeholders are
 * filled from `vars`. Unknown keys come back as themselves, so English never breaks.
 */
export function t(key: string, vars?: Vars): string {
  const dict = DICTS[getLocale()];
  return interpolate(dict[key] ?? key, vars);
}

/** An untitled chat carries a placeholder the server wrote in English; every other title is somebody's own. */
export function chatTitle(title: string): string {
  return ["", "New chat", "Side chat", "Main chat"].includes(title) ? t(title || "New chat") : title;
}

interface Shape {
  like: string;
  say: string;
  parts: string[];
  words?: string[];
}

/** `text` said in one of the known shapes, in the person's language; null when it has none. */
function inShape(text: string, shapes: Shape[]): string | null {
  for (const { like, say, parts, words } of shapes) {
    const m = new RegExp(like).exec(text);
    if (m) return t(say, Object.fromEntries(parts.map((p, i) => [p, words?.includes(p) ? t(m[i + 1]) : m[i + 1]])));
  }
  return null;
}

/**
 * The server labels background work in English ("Working on your goal: Run a 10k",
 * "Check-in: …", "Reminder: …", "Routine: …", "Tidied memory"). Translate the fixed part
 * and keep what the user wrote.
 */
export function localLabel(label: string): string {
  return inShape(label, said.labels) ?? (label === "Tidied memory" ? t("Tidied memory") : label);
}

/**
 * Why the Sentinel asked, in the person's language and words. The runtime's reasons are
 * built from its settings (`'shell' is in always_ask_tools`) and from the step; the shapes it
 * uses stand in reasons.json, which the iPhone app gets as well, so the fixed part is translated
 * and the tool and the destination are kept. A shape not known there is shown as it came.
 */
export function localReason(reason: string): string {
  return inShape(reason, said.shapes) ?? t(reason);
}

/**
 * A sentence from the server that carries a number (`the file is larger than 25 MB`):
 * the fixed part is translated, the number kept. Anything else goes through `t()`.
 */
export function localDetail(detail: string): string {
  const m = /^the file is larger than (\d+) MB$/.exec(detail);
  if (m) return t("The file is larger than {n} MB.", { n: m[1] });
  return t(detail);
}

/** `t` bound to the live locale: the component re-renders when the language changes. */
export function useT(): typeof t {
  useLocale();
  return t;
}

const INTL: Record<Locale, string> = { en: "en-US", "zh-CN": "zh-CN", ja: "ja-JP", de: "de-DE" };

/** Locale tag for Intl / toLocale*String, so dates and numbers follow the UI language. */
export function intlLocale(): string {
  return INTL[getLocale()];
}

/** A number for the eye: the decimal mark of the UI language, `digits` places, no grouping. */
export function num(n: number, digits = 0): string {
  return n.toLocaleString(intlLocale(), { minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: false });
}

/** Names of translated keys, for tests and for spotting strings that lack a translation. */
export function dictionaryKeys(locale: Locale): string[] {
  return Object.keys(DICTS[locale]);
}
