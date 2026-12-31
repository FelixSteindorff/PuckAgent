/**
 * The person's side of the password vault (tresor/README.md): messages sealed here for the
 * guard, so that neither Puck nor a relay in between can read or make one, and the proof that
 * it is them. Drawn by `components/TresorCard.tsx` and `components/TresorApproval.tsx`.
 */
import { request } from "./api";
import { b64, canPasskey, canSeal, deriveRaw, newPasskey, provePasskey, seal, unb64, utf8, type Bytes, type Proof } from "./sealed";
import { readStorage, writeStorage } from "./util";

export { b64, canPasskey, canSeal, deriveRaw, seal, unb64, type Proof };

const STORED = "puck_tresor";
/** The window event that opens the waiting request again. */
export const ASK_EVENT = "puck:tresor";

export interface TresorInfo {
  available: boolean;
  waiting?: boolean;
  /** its PIN, passkeys and phones can confirm buying and deleting too */
  confirm?: boolean;
  id?: string;
  key?: string;
  error?: string;
}
interface Key {
  id: string;
  name: string;
  added: number;
  /** when it was last used, from a guard that writes it down */
  used?: number | null;
}
/** A connected browser, or the side of a paired app that sees requests (`device` is its key). */
export interface Client extends Key {
  device?: string | null;
  you?: boolean;
}
export interface Passkey extends Key {
  host: string;
  credential: string;
}
export interface TresorView {
  /** a guard that lets a connected browser take others off the list without a code */
  paired?: boolean;
  missing: "" | "not_set_up" | "no_way_to_approve";
  may_change: boolean;
  account: { server: string; email: string } | null;
  collection: string | null;
  pin: { locked: boolean } | null;
  passkeys: Passkey[];
  devices: Key[];
  clients: Client[];
  web: boolean;
  vault: { open: boolean; site?: string; locks_in?: number };
  today: number;
  per_day: number;
  idle_minutes: number;
  /** the request as the guard wrote it: signed word for word */
  request: string | null;
  collections?: Array<{ id: string; name: string }>;
}
export interface Ask {
  id: string;
  site: string;
  page: string;
  reason: string;
  words: string;
  named: boolean;
  until: number;
  minutes: number;
}
export interface HistoryLine {
  at: number;
  what: string;
  [more: string]: string | number;
}

export class TresorError extends Error {
  constructor(
    public code: string,
    public left = 0,
  ) {
    super(code);
  }
}

/** The code as it was meant: capitals, no dashes, the letters that look like digits as digits. */
export function tidyCode(code: string): string {
  return code.toUpperCase().replace(/[^0-9A-Z]/g, "").replace(/O/g, "0").replace(/[IL]/g, "1").replace(/U/g, "V");
}

/* -------------------------------------------------------------------------- this browser */
/** What this browser knows since the code was typed: the guard's key, and who it is to it. */
interface Known {
  guard: string;
  key: string;
  client: string;
}
function known(): Known | null {
  try {
    const saved = JSON.parse(readStorage(STORED) ?? "null") as Known | null;
    return saved?.key && saved.client ? saved : null;
  } catch {
    return null;
  }
}
/** What this browser needs to speak to that guard, when it was introduced to it. */
export const knownHere = (guard: string): Known | null => {
  const me = known();
  return me?.guard === guard ? me : null;
};
/** This browser was introduced to the guard that is there now. */
export const isKnown = (info: TresorInfo): boolean => known()?.guard === info.id;

export const tresorInfo = (): Promise<TresorInfo> => request<TresorInfo>("/api/tresor");

async function send(key: string, body: Record<string, unknown>, code = ""): Promise<Record<string, unknown>> {
  const sealed = await seal(unb64(key), body, code);
  let answer: { nonce: string; data: string };
  try {
    answer = await request("/api/tresor", { method: "POST", body: JSON.stringify(sealed.message) });
  } catch (e) {
    // the guard's word for why not is in place of a sentence
    const said = (e as Error).message;
    throw /^[a-z_]+$/.test(said) ? new TresorError(said) : e;
  }
  let out: Record<string, unknown>;
  try {
    out = await sealed.open(answer);
  } catch {
    // somebody answered who is not the guard this was sealed for
    throw new TresorError("not_the_guard");
  }
  if (typeof out.error === "string") throw new TresorError(out.error, Number(out.left ?? 0));
  return out;
}

export async function tell<T = TresorView>(call: string, body: Record<string, unknown> = {}): Promise<T> {
  const me = known();
  if (!me) throw new TresorError("code_needed");
  return (await send(me.key, { ...body, call, client: me.client })) as T;
}
export const change = (what: string, body: Record<string, unknown> = {}): Promise<TresorView> => tell("change", { ...body, what });

/** Takes a browser, an app or a passkey off the list: at once, for when one was stolen. */
export const takeOff = (view: TresorView, kind: "clients" | "devices" | "passkeys", id: string): Promise<TresorView> =>
  view.paired ? tell("remove", { kind, id }) : change("remove", { kind, id });

/** Introduces this browser with the code from the server, which also allows changes for a while. */
export async function pair(info: TresorInfo, code: string, name: string): Promise<TresorView> {
  const out = await send(info.key ?? "", { call: "pair", name, client: known()?.client ?? "" }, tidyCode(code));
  writeStorage(STORED, JSON.stringify({ guard: info.id, key: info.key, client: out.client }));
  return out as unknown as TresorView;
}
export const forgetHere = (): void => writeStorage(STORED, null);

export function askOf(view: TresorView | null): Ask | null {
  return view?.request ? (JSON.parse(view.request) as Ask) : null;
}

/** What is signed: the request word for word as the guard wrote it, and for how long. */
export const approval = (details: string, minutes: number): Bytes => utf8(`puck-tresor-approve\n${minutes}\n${details}`);

/* -------------------------------------------------------------------------- passkeys */
export const passkeysHere = (view: TresorView): Passkey[] => view.passkeys.filter((p) => p.host === window.location.hostname);

export async function addPasskey(name: string): Promise<TresorView> {
  const { challenge } = (await change("passkey_new")) as unknown as { challenge: string };
  const made = await newPasskey(challenge);
  if (!made) throw new TresorError("no_passkey");
  return change("passkey", { name, ...made });
}

export async function passkeyProof(view: TresorView, minutes: number): Promise<Proof> {
  const proof = await provePasskey(approval(view.request ?? "", minutes), passkeysHere(view).map((p) => p.credential));
  if (!proof) throw new TresorError("no_passkey");
  return proof;
}

/* -------------------------------------------------------------------------- words */
type T = (text: string, vars?: Record<string, string | number>) => string;

/** A name for this browser in the guard's list: "Firefox, Linux". */
export function browserName(agent = navigator.userAgent): string {
  const which = [/Edg/, /OPR/, /Firefox|FxiOS/, /Electron/, /Chrome|CriOS/, /Safari/].findIndex((r) => r.test(agent));
  const os = [/iPhone|iPad/, /Android/, /Windows/, /Mac OS/, /Linux/].findIndex((r) => r.test(agent));
  return [["Edge", "Opera", "Firefox", "Puck", "Chrome", "Safari"][which], ["iOS", "Android", "Windows", "Mac", "Linux"][os]].filter(Boolean).join(", ") || "Browser";
}

export function whyNot(error: unknown, t: T): string {
  const e = error as Error;
  if (["NotAllowedError", "AbortError"].includes(e?.name)) return t("The passkey was not confirmed. Nothing was approved.");
  if (e?.name === "InvalidStateError") return t("There is a passkey for this on this device already.");
  if (!(e instanceof TresorError)) return t(e?.message || "That did not work.");
  switch (e.code) {
    case "wrong_pin":
      return t("That PIN is wrong. Tries left: {n}.", { n: e.left });
    case "pin_locked":
      return t("The PIN is blocked after five wrong tries. Approve with a passkey or the paired app, or set a new PIN with a code from the server.");
    case "weak_pin":
      return t("Choose a PIN with at least six characters that is not a simple row such as 123456 or 111111.");
    case "wrong_code":
      return t("That code is wrong. Check it and try again.");
    case "no_code":
      return t("There is no valid code. A code works once and for ten minutes: have the server show a new one.");
    case "code_needed":
      return t("This takes a new code from the server.");
    case "not_confirmed":
      return t("The vault did not accept this passkey. Nothing was approved.");
    case "no_passkey":
      return t("This browser made no passkey.");
    case "too_late":
      return t("The request is no longer open.");
    case "web_off":
      return t("Approving in the web app is switched off.");
    case "sign_in_failed":
      return t("Signing in to the password manager failed. Check the address, the e-mail and the master password. If it mails a code to new devices, use the API key.");
    case "wrong_password":
      return t("The master password is wrong.");
    case "bad_server":
      return t("The address of the password manager has to begin with https.");
    case "bad_request":
      return t("Something is missing or not valid.");
    case "unavailable":
      return t("The password manager could not be opened. Is it running, and is the master password still the same?");
    case "unreachable":
      return t("The vault does not answer. Is its container running?");
    case "not_the_guard":
    case "unreadable":
      return t("This browser and the vault do not know each other any more. Connect it again with a code from the server.");
    default:
      return t("That did not work.");
  }
}

const WHY: Record<string, string> = {
  person: "by you",
  puck: "by Puck when it was done",
  time: "the time was up",
  idle: "nobody used it",
  next: "another task began",
  changed: "a setting changed",
  limit: "too many requests in one approval",
  error: "after an error",
  stop: "the vault was shut down",
};
const REFUSED: Record<string, string> = {
  wrong_pin: "Wrong PIN entered",
  not_confirmed: "An approval that was not genuine was refused",
  wrong_site: "Login refused: the page belongs to another website",
  limit_day: "Refused: too many requests today",
};
const CHANGED: Record<string, string> = {
  account: "Password manager signed in",
  collection: "Collection chosen",
  forget: "Stored password deleted",
  pin: "PIN set",
  passkey: "Passkey added",
  device: "App paired",
  remove: "A way to approve or a browser removed",
  web: "Approving in the web app switched on or off",
  web_off: "Approving in the web app switched off",
};

/** One line of the history as a sentence. */
export function historyText(line: HistoryLine, t: T): string {
  const text = oneLine(line, t);
  return Number(line.times) > 1 ? t("{text} ({n} times)", { text, n: line.times }) : text;
}

function oneLine(line: HistoryLine, t: T): string {
  const [site, entry, by] = [line.site, line.entry, line.by].map((v) => String(v ?? ""));
  switch (line.what) {
    case "started":
      return t("The vault started, locked");
    case "asked":
      return t("Puck asked for {site}", { site });
    case "approved":
      return t("Approved for {site} with {by}, at most {n} minutes", { site, by, n: String(line.minutes) });
    case "denied":
      return t("Refused by you: {site}", { site });
    case "expired":
      return t("Nobody answered: {site}", { site });
    case "withdrawn":
      return t("Puck took the request back: {site}", { site });
    case "failed":
      return t("Approved, but the password manager could not be opened: {site}", { site });
    case "login":
      return t("Login {entry} used on {site}", { entry, site });
    case "code":
      return t("One-time code of {entry} used on {site}", { entry, site });
    case "locked":
      return t("Locked: {why}", { why: t(WHY[String(line.why)] ?? "after an error") });
    case "refused":
      return t(REFUSED[String(line.why)] ?? "A login was refused");
    case "confirmed":
      return t("Buying or deleting confirmed for Puck, by {by}", { by });
    case "paired":
      return t("Connected with a code: {name}", { name: String(line.name ?? "") });
    case "removed":
      return line.by ? t("Removed: {name}, by {by}", { name: String(line.name ?? ""), by }) : t("Removed: {name}", { name: String(line.name ?? "") });
    case "changed":
      return t(CHANGED[String(line.which)] ?? "A setting changed");
    default:
      return line.what;
  }
}
