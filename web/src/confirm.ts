/**
 * Confirming a purchase, or that something is deleted for good, with a passkey or a PIN
 * (docs/sentinel.md, "Confirming by hand"). The server hands out a text about exactly the step
 * that waits; the proof is made for that text and sealed for the server, so that nobody on the
 * way reads the PIN or uses the proof for something else.
 */
import { request } from "./api";
import { desktopBridge } from "./desktop";
import { b64, canPasskey, canSeal, newPasskey, provePasskey, seal, unb64, utf8, type Proof } from "./sealed";
import { knownHere } from "./tresor";

export interface Means {
  id: string;
  name: string;
  added: number;
}
export interface ConfirmView {
  id: string;
  key: string;
  active: boolean;
  /** the server cannot read its own setup: nothing can be confirmed */
  damaged?: boolean;
  pin: boolean;
  pin_locked: boolean;
  passkeys: Array<Means & { host: string; credential: string }>;
  devices: Means[];
  /** these means are the password vault's, whose guard checks them */
  tresor?: { id: string; key: string };
  /** why that guard confirms nothing now */
  tresor_error?: string;
}
/** A text as the server handed it out, and until when it is good on this browser's clock. */
export interface Shown {
  nonce: string;
  details: string;
  until: number;
  challenge?: string;
  /** what the vault has, when it is to be used from now on */
  means?: Omit<ConfirmView, "active">;
}
export type Wish = { what: "pin" } | { what: "tresor" } | { what: "remove"; kind: "tresor" } | { what: "passkey"; name: string } | { what: "remove"; kind: "pin" | "passkeys" | "devices"; id: string };

export class ConfirmError extends Error {
  constructor(
    public code: string,
    public left = 0,
  ) {
    super(code);
  }
}

export const confirmView = (): Promise<ConfirmView> => request<ConfirmView>("/api/confirm");

export async function tellServer(view: ConfirmView, call: string, body: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
  const sealed = await seal(unb64(view.key), { ...body, call }, "", "puck-confirm-1");
  const { key, nonce, data } = sealed.message;
  const answer = await request<{ nonce: string; data: string }>("/api/confirm", { method: "POST", body: JSON.stringify({ key, nonce, data }) });
  let out: Record<string, unknown>;
  try {
    out = await sealed.open(answer);
  } catch {
    throw new ConfirmError("unreadable");
  }
  if (typeof out.error === "string") throw new ConfirmError(out.error, Number(out.left ?? 0));
  return out;
}

async function handedOut(answer: Promise<Record<string, unknown>>): Promise<Shown> {
  // measured from before the answer came: this browser never takes a text for good too long
  const asked = Date.now();
  const { nonce, details, seconds, challenge, means } = await answer;
  return { nonce: String(nonce), details: String(details), until: asked + Number(seconds) * 1000, ...(challenge ? { challenge: String(challenge) } : {}), ...(means ? { means: means as Shown["means"] } : {}) };
}
export const showStep = (view: ConfirmView, card: string): Promise<Shown> => handedOut(tellServer(view, "step", { id: card }));
export const begin = (view: ConfirmView, wish: Wish): Promise<Shown> => handedOut(tellServer(view, "begin", { ...wish }));
/** What is signed, or named by its fingerprint: the text word for word. */
const signed = (shown: Shown) => utf8(`puck-confirm-step\n${shown.details}`);

/** A proof for the server, or sealed once more for the guard of the vault, for this text only. */
async function proofFor(view: ConfirmView, shown: Shown, proof: Proof): Promise<unknown> {
  if (!view.tresor) return proof;
  const me = knownHere(view.tresor.id);
  const about = b64(await crypto.subtle.digest("SHA-256", signed(shown)));
  const { key, nonce, data } = (await seal(unb64(me?.key ?? view.tresor.key), { client: me?.client ?? "", about, proof }, "", "puck-confirm-1")).message;
  return { kind: "tresor", sealed: { key, nonce, data } };
}
export const confirmStep = async (view: ConfirmView, card: string, shown: Shown, proof: Proof) =>
  tellServer(view, "confirm", { id: card, nonce: shown.nonce, proof: await proofFor(view, shown, proof) });
export const change = async (view: ConfirmView, wish: Wish, shown: Shown, more: Record<string, unknown>, proof?: Proof): Promise<ConfirmView> =>
  (await tellServer(view, "change", { ...wish, ...more, nonce: shown.nonce, proof: proof && (await proofFor(view, shown, proof)) })) as unknown as ConfirmView;
/** What confirms that the vault is used from now on: what is set up, or else the vault itself. */
export function asVault(view: ConfirmView, { means }: Shown): ConfirmView {
  if (view.active || !means) return view;
  const { id, key, pin, pin_locked, passkeys, devices } = means;
  return { ...view, pin, pin_locked, passkeys, devices, tresor: { id, key } };
}

/** The step in a text, without what is new in every text. */
export function stepOf(details: string): Record<string, string> {
  const { nonce: _nonce, until: _until, ...step } = JSON.parse(details) as Record<string, string>;
  return step;
}
export const sameStep = (a: string, b: string): boolean => JSON.stringify(stepOf(a)) === JSON.stringify(stepOf(b));

/** The app for the desktop asks for the PIN in a window of its own: it can over plain http too. */
export const askingApp = () => {
  const bridge = desktopBridge();
  return bridge?.confirmStep && bridge.confirmChange ? bridge : null;
};
/** Passkeys work in browsers. In that app the request for one waits forever and shows nothing
 *  (tried in Electron 44 on Linux, docs/desktop-thin.md). */
export const mayPasskey = (): boolean => !desktopBridge() && canPasskey();
export const passkeysHere = (view: ConfirmView) => (mayPasskey() ? view.passkeys.filter((p) => p.host === window.location.hostname) : []);
/** The vault's PIN is tried only by a browser that once had the code from the server. */
export const pinHere = (view: ConfirmView): boolean => view.pin && (!view.tresor || !!knownHere(view.tresor.id));
/** Whether this browser can confirm something with what is set up. */
export const canConfirm = (view: ConfirmView): boolean => !view.damaged && (!!askingApp() || canSeal()) && ((pinHere(view) && !view.pin_locked) || passkeysHere(view).length > 0);
/** What the app's own window needs to seal for the vault as this page would. */
export function vaultWord(tresor: { id: string } | undefined): { id: string; key: string; client: string } | undefined {
  const me = tresor && knownHere(tresor.id);
  return me ? { id: me.guard, key: me.key, client: me.client } : undefined;
}

export async function makePasskey(shown: Shown): Promise<Record<string, unknown>> {
  const made = await newPasskey(shown.challenge ?? "");
  if (!made) throw new ConfirmError("no_passkey");
  return { passkey: made };
}
export async function withPasskey(view: ConfirmView, shown: Shown): Promise<Proof> {
  const proof = await provePasskey(signed(shown), passkeysHere(view).map((p) => p.credential));
  if (!proof) throw new ConfirmError("no_passkey");
  return proof;
}

/* -------------------------------------------------------------------------- asking */
export type Outcome = "plain" | "confirmed" | "left";
let dialog: ((card: string, view: ConfirmView) => Promise<Outcome>) | null = null;
/** The dialog that is on the page (`components/ConfirmStep.tsx`); returns the way back. */
export function lendDialog(ask: typeof dialog): () => void {
  dialog = ask;
  return () => {
    if (dialog === ask) dialog = null;
  };
}

/**
 * A yes to a card that says `by_hand`. `plain`: nothing is set up, a yes in the app is enough.
 * `confirmed`: the server has the yes. `left`: the person closed the dialog, the step waits on.
 */
export async function confirmByHand(card: string): Promise<Outcome> {
  const view = await confirmView();
  if (!view.active || !dialog) return "plain";
  return dialog(card, view);
}

/** How the app's window ended. */
export function heard(answer: { how?: string; error?: string }): string {
  if (answer.error) throw new ConfirmError(answer.error);
  return answer.how ?? "left";
}

/* -------------------------------------------------------------------------- words */
type T = (text: string, vars?: Record<string, string | number>) => string;

export function whyNot(error: unknown, t: T, view?: ConfirmView): string {
  const e = error as Error;
  if (["NotAllowedError", "AbortError", "TimeoutError"].includes(e?.name)) return t("The passkey was not confirmed. Nothing was done.");
  if (e?.name === "InvalidStateError") return t("There is a passkey for this on this device already.");
  if (!(e instanceof ConfirmError)) return t(e?.message || "That did not work.");
  switch (e.code) {
    case "wrong_pin":
      return t("That PIN is wrong. Tries left: {n}.", { n: e.left });
    case "pin_locked":
      if (view?.tresor) return t("The PIN is blocked after five wrong tries. Confirm once with a passkey or the iPhone and it works again, or set a new one under Connections, Passwords.");
      return t("The PIN is blocked after five wrong tries. Confirm once with a passkey or the iPhone and it works again. Without either, run nanomuse confirm reset on the server.");
    case "weak_pin":
      return t("Choose a PIN with at least six characters that is not a simple row such as 123456 or 111111.");
    case "not_confirmed":
      return t("The server did not accept this confirmation. Nothing was done.");
    case "no_passkey":
      return t("This browser made no passkey.");
    case "too_late":
      return t("This is no longer open, or the time was up. Nothing was done.");
    case "too_many":
      return t("There are twenty of these already. Remove one first.");
    case "code_needed":
      return t("This browser is not connected to the password vault, so its PIN does not count here. Connect it under Connections, Passwords.");
    case "web_off":
      return t("The password vault takes no PIN and no passkey now. Confirm with a connected phone.");
    case "tresor_away":
      return t("The password vault does not answer, and its PIN and passkeys confirm this. Is its container running? Nothing was done.");
    case "tresor_changed":
      return t("Another password vault is there than the one this was set up with. If that is right, run nanomuse confirm reset on the server, restart it, and set this up again.");
    case "tresor_old":
      return t("The password vault on this server is older than Puck and cannot do this yet. Update its container.");
    case "tresor_empty":
      return t("The password vault has no PIN, passkey or phone yet. Set one up under Connections, Passwords.");
    case "damaged":
      return t("The setup on the server is damaged. Buying and deleting for good stay locked. Run nanomuse confirm reset on the server, restart it, and set this up again.");
    default:
      return t("That did not work.");
  }
}

/** Why this browser cannot confirm, and what can. */
export function whereElse(view: ConfirmView, t: T): string {
  if (view.damaged) return whyNot(new ConfirmError("damaged"), t);
  if (view.tresor_error) return whyNot(new ConfirmError(view.tresor_error), t);
  const names = [...view.devices.map((d) => d.name), ...view.passkeys.map((p) => `${p.name} (${p.host})`)].join(", ");
  if (!askingApp() && !canSeal()) return `${t("This page came over http, so a PIN typed here could be read on the way. Confirm on the iPhone, in the Linux app or at the https address of your server.")}${names ? ` ${t("Set up: {names}.", { names })}` : ""}`;
  if (view.pin_locked && !names) return whyNot(new ConfirmError("pin_locked"), t, view);
  if (view.pin && !pinHere(view)) return `${whyNot(new ConfirmError("code_needed"), t)}${names ? ` ${t("Set up: {names}.", { names })}` : ""}`;
  return `${view.pin_locked ? `${t("The PIN is blocked after five wrong tries.")} ` : ""}${t("This browser cannot confirm it. Use one of these: {names}.", { names })}`;
}
