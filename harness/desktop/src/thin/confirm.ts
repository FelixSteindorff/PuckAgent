/**
 * Confirming a purchase or a deletion for good with the PIN (docs/sentinel.md, "Confirming by
 * hand"), and changing that PIN. The PIN is typed in a window of the app's own and sealed here, so
 * neither the server's page nor anybody on a plain http connection can read it. The page only
 * carries the sealed messages, because it holds the token.
 */
import { createHash } from "node:crypto";
import { seal, type Sealed } from "./seal";

export interface View {
  id: string;
  key: string;
  active: boolean;
  damaged?: boolean;
  pin: boolean;
  pin_locked: boolean;
  /** the PIN is the password vault's, whose guard checks it */
  tresor?: { id: string; key: string };
}
export type Wish = { what: "pin" } | { what: "tresor" } | { what: "remove"; kind: "pin" | "passkeys" | "devices" | "tresor"; id: string };
/** What the page keeps since it was connected to the vault: the guard's key, and who it is there. */
export interface Vault {
  id: string;
  key: string;
  client: string;
}
/** `plain`: nothing is set up. `other`: only another device can confirm it. `left`: closed without an answer. */
export interface Outcome {
  how?: "confirmed" | "changed" | "left" | "over" | "plain" | "other";
  error?: string;
}
/** What the window shows. */
export interface Shown {
  mode: "step" | "pin" | "remove" | "tresor";
  /** the server's key is another one than last time */
  otherKey: boolean;
  /** the PIN that is there is asked for */
  current: boolean;
  /** and it is the password vault's */
  vault: boolean;
  step?: { kind: string; summary: string; command: string; cut: boolean; folder: string; place: string; amount: string; purpose: string };
  name?: string;
}
export interface ConfirmHooks {
  /** `GET /api/confirm`, or with a message `POST`; through the page. */
  call(message?: Sealed): Promise<{ status: number; body?: unknown }>;
  /** The server's key as this computer saw it when the setup was last used. */
  knownKey(): string | undefined;
  keepKey(key: string): void;
  open(closed: () => void): void;
  close(): void;
  /** This computer's id in the hub, and the word to its helper that this command was agreed to. */
  computer(): string | undefined;
  agreed(command: string, folder: string, yes: boolean): void;
  now(): number;
}

interface Text {
  nonce: string;
  details: string;
  until: number;
  means?: { id: string; key: string; pin: boolean; pin_locked: boolean };
}
interface Open {
  view: View;
  vault?: Vault;
  shown: Shown;
  card?: string;
  wish?: Wish;
  text: Text;
  busy: boolean;
  finish(outcome: Outcome): void;
}

const EARLY_MS = 20_000;
const string = (value: unknown, most = 2_000): string => (typeof value === "string" ? value.slice(0, most) : "");

class Refused extends Error {
  constructor(
    readonly code: string,
    readonly left?: number,
  ) {
    super(code);
  }
}

export function acceptWish(value: unknown): Wish | undefined {
  const { what, kind, id } = (value ?? {}) as Record<string, unknown>;
  if (what === "pin" || what === "tresor") return { what };
  if (what === "remove" && (kind === "pin" || kind === "passkeys" || kind === "devices" || kind === "tresor")) return { what, kind, id: string(id, 100) };
  return undefined;
}

export function acceptVault(value: unknown): Vault | undefined {
  const { id, key, client } = (value ?? {}) as Record<string, unknown>;
  return typeof key === "string" && /^[\w-]{40,200}$/.test(key) && typeof client === "string" && client ? { id: string(id, 100), key, client: string(client, 200) } : undefined;
}
/** Whether this window can take the PIN: the vault's only with the word of a connected page. */
const takesPin = (view: View, vault?: Vault): boolean => !view.damaged && view.pin && !view.pin_locked && (!view.tresor || view.tresor.id === vault?.id);
/** Whose key the PIN is sealed for. */
const reader = (view: View, vault?: Vault): string => (view.tresor && vault ? vault.key : view.key);

function stepOf(details: string): Record<string, unknown> {
  const { nonce: _nonce, until: _until, ...step } = JSON.parse(details) as Record<string, unknown>;
  return step;
}
const same = (a: string, b: string): boolean => JSON.stringify(stepOf(a)) === JSON.stringify(stepOf(b));

export class ConfirmDesk {
  private open: Open | undefined;

  constructor(private readonly hooks: ConfirmHooks) {}

  /** Asks for the PIN for one waiting step. */
  step(card: string, vault?: Vault): Promise<Outcome> {
    return this.answer(async () => {
      const view = await this.view();
      if (!view.active) return { how: "plain" };
      if (!takesPin(view, vault)) return { how: "other" };
      const text = await this.text(view, { call: "step", id: card });
      const step = stepOf(text.details);
      const place = [step.service, step.target].map((one) => string(one, 500)).filter(Boolean).join(", ");
      return this.show({
        view,
        vault,
        card,
        text,
        shown: {
          mode: "step",
          otherKey: this.otherKey(view, vault),
          current: true,
          vault: !!view.tresor,
          step: { kind: string(step.kind), summary: string(step.summary), command: string(step.command, 8_000), cut: step.command_cut === true, folder: string(step.folder), place, amount: string(step.amount, 100), purpose: string(step.purpose) },
        },
      });
    });
  }

  /** Sets, replaces or removes something of the setup. */
  change(wish: Wish, vault?: Vault): Promise<Outcome> {
    return this.answer(async () => {
      let view = await this.view();
      if (view.active && !takesPin(view, vault)) return { how: "other" };
      const text = await this.text(view, { call: "begin", ...wish });
      if (wish.what === "tresor" && !view.active && text.means) {
        // nothing is set up yet: the vault itself says that it is them
        const { id, key, pin, pin_locked } = text.means;
        view = { ...view, pin, pin_locked, tresor: { id, key } };
        if (!takesPin(view, vault)) return { how: "other" };
      }
      const name = string(stepOf(text.details).name, 200);
      const current = view.active || !!view.tresor;
      return this.show({ view, vault, wish, text, shown: { mode: wish.what, otherKey: this.otherKey(view, vault), current, vault: !!view.tresor, ...(name ? { name } : {}) } });
    });
  }

  /** Answered on another device: there is nothing left to confirm here. */
  over(card: string): boolean {
    if (this.open?.card !== card || this.open.busy) return false;
    this.open.finish({ how: "over" });
    return true;
  }

  shown(): Shown | undefined {
    return this.open?.shown;
  }

  /** The person pressed the button in the window. Answers with what is wrong, for the page to say. */
  async send(pin: string, fresh: string, otherKeyIsRight: boolean): Promise<{ ok?: true; error?: string; left?: number }> {
    const mine = this.open;
    if (!mine) return { error: "too_late" };
    if (mine.busy) return {};
    if (mine.shown.otherKey && !otherKeyIsRight) return { error: "other_key" };
    mine.busy = true;
    try {
      if (this.hooks.now() > mine.text.until - EARLY_MS) {
        const next = await this.text(mine.view, mine.card !== undefined ? { call: "step", id: mine.card } : { call: "begin", ...mine.wish });
        // what is confirmed is what was read
        if (!same(next.details, mine.text.details)) throw new Refused("changed");
        mine.text = next;
      }
      const { nonce } = mine.text;
      const proof = mine.shown.current ? this.proof(mine, pin) : undefined;
      if (mine.card !== undefined) await this.confirm(mine, nonce, proof);
      else await this.ask(mine.view, { call: "change", ...mine.wish, nonce, proof, ...(mine.shown.mode === "pin" ? { pin: fresh } : {}) });
      // from now on the PIN goes to whoever checks it after this change
      const ends = mine.wish?.what === "remove" && mine.wish.kind === "tresor";
      const begins = mine.wish?.what === "tresor" && mine.vault;
      this.hooks.keepKey(begins ? begins.key : ends ? mine.view.key : reader(mine.view, mine.vault));
      mine.finish({ how: mine.card !== undefined ? "confirmed" : "changed" });
      return { ok: true };
    } catch (exc) {
      if (!(exc instanceof Refused)) throw exc;
      return { error: exc.code, ...(exc.left === undefined ? {} : { left: exc.left }) };
    } finally {
      mine.busy = false;
    }
  }

  /** The PIN as the server takes it; the vault's sealed once more, for its guard and this text. */
  private proof({ view, vault, text }: Open, pin: string): unknown {
    const proof = { kind: "pin", pin };
    if (!view.tresor || !vault) return proof;
    const about = createHash("sha256").update(`puck-confirm-step\n${text.details}`).digest("base64url");
    return { kind: "tresor", sealed: seal(vault.key, { client: vault.client, about, proof }).message };
  }

  /** A command for this very computer: its helper would ask once more. It hears of the yes first,
   * because the command may come right after it, and hears it taken back when the PIN was wrong. */
  private async confirm(mine: Open, nonce: string, proof: unknown): Promise<void> {
    const step = stepOf(mine.text.details);
    const here = typeof step.command === "string" && step.command !== "" && step.command_cut !== true && step.device !== undefined && step.device === this.hooks.computer();
    const say = (yes: boolean) => here && this.hooks.agreed(string(step.command, 8_000), string(step.folder), yes);
    say(true);
    try {
      await this.ask(mine.view, { call: "confirm", id: mine.card, nonce, proof });
    } catch (exc) {
      say(false);
      throw exc;
    }
  }

  private show(open: Omit<Open, "finish" | "busy">): Promise<Outcome> {
    this.open?.finish({ how: "left" });
    return new Promise((done) => {
      const mine: Open = {
        ...open,
        busy: false,
        finish: (outcome) => {
          if (this.open !== mine) return;
          this.open = undefined;
          this.hooks.close();
          done(outcome);
        },
      };
      this.open = mine;
      this.hooks.open(() => mine.finish({ how: "left" }));
    });
  }

  private async answer(run: () => Promise<Outcome>): Promise<Outcome> {
    try {
      return await run();
    } catch (exc) {
      if (exc instanceof Refused) return { error: exc.code };
      throw exc;
    }
  }

  private otherKey(view: View, vault?: Vault): boolean {
    const known = this.hooks.knownKey();
    return known !== undefined && known !== reader(view, vault);
  }

  private async view(): Promise<View> {
    const { status, body } = await this.hooks.call();
    const view = body as View | undefined;
    if (status !== 200 || typeof view?.key !== "string") throw new Refused(status === 404 ? "old_server" : "unreachable");
    return view;
  }

  private async text(view: View, body: Record<string, unknown>): Promise<Text> {
    const asked = this.hooks.now();
    const { nonce, details, seconds, means } = await this.ask(view, body);
    return { nonce: String(nonce), details: String(details), until: asked + Number(seconds) * 1_000, ...(means ? { means: means as Text["means"] } : {}) };
  }

  private async ask(view: View, body: Record<string, unknown>): Promise<Record<string, unknown>> {
    const sealed = seal(view.key, body);
    const { status, body: answer } = await this.hooks.call(sealed.message);
    if (status !== 200) throw new Refused(status === 400 ? "unreadable" : "unreachable");
    let out: Record<string, unknown>;
    try {
      out = sealed.open(answer);
    } catch {
      throw new Refused("unreadable");
    }
    if (typeof out.error === "string") throw new Refused(out.error, typeof out.left === "number" ? out.left : undefined);
    return out;
  }
}
