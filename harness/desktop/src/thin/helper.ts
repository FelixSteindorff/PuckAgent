/**
 * The helper on this computer (nanomuse/helper): started here while "Puck may use this computer" is
 * on, spoken to over its standard input and output, one JSON object a line. It judges the steps; this
 * class gives it its key, shows its questions and ends it. The server's page has no part in it but to
 * fetch the key.
 */
import type { HelperKey } from "./helper-key";

export const LEVELS = ["cautious", "balanced", "independent"] as const;
export type Level = (typeof LEVELS)[number];

/** off; the system's keyring is locked; no server page to fetch a key; server too old; server without an
 * account; no helper program. */
export type HelperState = "off" | "keyring" | "waiting" | "old" | "account" | "missing" | "starting" | "on" | "lost";

export interface Question {
  id: string;
  title: string;
  text: string;
  note: string;
  scope: string;
}

export interface Child {
  write(line: string): void;
  end(): void;
  kill(): void;
}

export type Fetched = { key: HelperKey } | { error: "waiting" | "old" | "account" };

export interface HelperHooks {
  /** The helper as a child process, or undefined where the program is not there. */
  spawn(line: (text: string) => void, gone: (why: string) => void): Child | undefined;
  fetchKey(): Promise<Fetched>;
  /** True when the relay has let the key go, or no longer knows it. */
  signOut(key: HelperKey): Promise<boolean>;
  keys: { load(): Promise<void>; get(): HelperKey | undefined; set(next: HelperKey | undefined): Promise<void>; over(): HelperKey[]; signedOut(key: string): Promise<void> };
  enabled(): boolean;
  /** Another name for this computer in the hub. */
  newId(): void;
  /** Turns the switch off, because the key was signed out elsewhere. */
  signedOutElsewhere(): void;
  origin(): string | null;
  start(key: HelperKey): Record<string, unknown>;
  ask(question: Question): void;
  asked(id: string, status: string): void;
  changed(): void;
  log(line: string): void;
  now(): number;
  later(ms: number, run: () => void): { cancel(): void };
}

const DAY = 86_400_000;
/** A new key this long before the old one ends: time for a computer that is off for a while. */
export const RENEW_BEFORE = 14 * DAY;
const AGAIN_MS = 60_000;
const BACKOFF = [2_000, 10_000, 60_000, 300_000];

const words = (value: unknown, most: number): string => (typeof value === "string" ? value.slice(0, most) : "");

export class HelperHost {
  state: HelperState = "off";
  level: Level = "cautious";
  wanted: Level = "cautious";
  private child: Child | undefined;
  /** Goes up with each start and end; what an earlier child still says is void. */
  private turn = 0;
  private open = new Set<string>();
  private crashes = 0;
  private startedAt = 0;
  private busy = false;
  private closed = false;
  private renamed = false;
  private timer: { cancel(): void } | undefined;

  constructor(private readonly hooks: HelperHooks) {}

  /** Brings what runs in line with the switch. Also called now and then, and when the page is back. */
  async tick(): Promise<void> {
    if (this.busy || this.closed) return;
    this.busy = true;
    try {
      this.timer?.cancel();
      await this.patient(this.hooks.keys.load());
      if (this.closed) return;
      if (this.hooks.enabled()) await this.keepUp();
      else await this.end();
      await this.signOutOld();
    } finally {
      this.busy = false;
      const waits = this.hooks.enabled() || this.hooks.keys.over().length > 0;
      if (waits) this.timer = this.hooks.later(this.child ? 3_600_000 : AGAIN_MS, () => void this.tick());
    }
    // the switch was moved while a key was on its way
    if (!this.hooks.enabled() && (this.child || this.hooks.keys.get())) await this.tick();
  }

  /** The keyring may ask for its password first. */
  private async patient(work: Promise<void>): Promise<void> {
    const timer = this.hooks.later(1_500, () => {
      if (!this.child && this.hooks.enabled()) this.become("keyring");
    });
    await work;
    timer.cancel();
  }

  private async keepUp(): Promise<void> {
    const { keys, origin, now } = this.hooks;
    let key = keys.get();
    if (key && key.origin !== origin()) {
      // another server now; the yes was for the one before
      this.stop();
      await keys.set((key = undefined));
    }
    if (!key || key.ends - now() < RENEW_BEFORE) {
      const got = await this.hooks.fetchKey();
      if (!this.hooks.enabled()) return;
      if ("key" in got) {
        // first the old one goes: the hub holds this computer's name for it until then
        this.stop();
        await this.patient(keys.set(got.key));
        if (this.closed || !this.hooks.enabled()) return;
        await this.signOutOld();
        key = got.key;
        this.hooks.log("helper: new key");
      } else if (!key || key.ends <= now()) {
        this.stop();
        return this.become(got.error);
      }
    }
    if (key && !this.child) this.launch(key);
  }

  private async signOutOld(): Promise<void> {
    for (const key of this.hooks.keys.over()) {
      if (key.ends <= this.hooks.now() || (await this.hooks.signOut(key))) await this.hooks.keys.signedOut(key.key);
    }
  }

  private launch(key: HelperKey): void {
    const mine = ++this.turn;
    this.startedAt = this.hooks.now();
    this.child = this.hooks.spawn(
      (line) => {
        if (mine === this.turn) this.hear(line);
      },
      (why) => {
        if (mine === this.turn) this.gone(why);
      },
    );
    if (!this.child) return this.become("missing");
    this.become("starting");
    this.child.write(JSON.stringify({ type: "start", hub: key.hub, key: key.key, server: key.server, ...this.hooks.start(key) }));
  }

  private gone(why: string): void {
    this.hooks.log(`helper ended: ${why}`);
    this.child = undefined;
    this.turn += 1;
    this.closeQuestions();
    if (this.hooks.now() - this.startedAt > 600_000) this.crashes = 0;
    const wait = BACKOFF[Math.min(this.crashes, BACKOFF.length - 1)]!;
    this.crashes += 1;
    this.become("lost");
    this.timer?.cancel();
    this.timer = this.hooks.later(wait, () => void this.tick());
  }

  private hear(line: string): void {
    let said: Record<string, unknown>;
    try {
      said = JSON.parse(line) as Record<string, unknown>;
    } catch {
      return;
    }
    if (said.type === "state") {
      if (said.state === "connected") {
        this.renamed = false;
        this.become("on");
      }
      else if (said.state === "refused") this.refused(words(said.detail, 100));
      else if (said.state === "disconnected") this.become("lost");
    } else if (said.type === "level") {
      const known = (value: unknown): Level => LEVELS.find((one) => one === value) ?? "cautious";
      this.level = known(said.level);
      this.wanted = known(said.wanted);
      this.hooks.changed();
    } else if (said.type === "ask" && typeof said.id === "string") {
      this.open.add(said.id);
      this.hooks.ask({ id: said.id, title: words(said.title, 500), text: words(said.text, 60_000), note: words(said.note, 2_000), scope: words(said.scope, 500) });
    } else if (said.type === "closed" && typeof said.id === "string" && this.open.delete(said.id)) {
      this.hooks.asked(said.id, words(said.status, 20));
    }
  }

  /** The hub does not take the key: it has ended, or somebody signed this computer out. */
  private refused(why: string): void {
    const key = this.hooks.keys.get();
    this.stop();
    if (key && !this.renamed && /device/.test(why)) {
      // the name is still held by a key this app no longer has (a keyring that was emptied)
      this.renamed = true;
      this.hooks.newId();
      this.hooks.log("helper: another name in the hub");
      return this.launch(key);
    }
    this.hooks.log("helper: the key is refused");
    void this.hooks.keys.set(undefined).then(() => {
      if (key && key.ends > this.hooks.now()) this.hooks.signedOutElsewhere();
      return this.tick();
    });
  }

  private become(state: HelperState): void {
    if (state === this.state) return;
    this.state = state;
    this.hooks.log(`helper: ${state}`);
    this.hooks.changed();
  }

  answer(id: string, allow: boolean): void {
    if (this.open.has(id)) this.child?.write(JSON.stringify({ type: "answer", id, allow }));
  }

  /** The person confirmed this command with their PIN in a window of this app: the helper does not ask again. */
  agreed(command: string, folder: string, yes: boolean): void {
    this.child?.write(JSON.stringify({ type: "agreed", command, folder, yes }));
  }

  acceptLevel(): void {
    this.child?.write(JSON.stringify({ type: "accept_level" }));
  }

  private closeQuestions(): void {
    for (const id of this.open) this.hooks.asked(id, "cancelled");
    this.open.clear();
  }

  /** Ends the program; the key stays. */
  stop(): void {
    const child = this.child;
    this.child = undefined;
    this.turn += 1;
    if (child) {
      child.end();
      this.hooks.later(3_000, () => child.kill());
    }
    this.closeQuestions();
  }

  /** The app ends; the switch and the key stay as they are. */
  close(): void {
    this.closed = true;
    this.timer?.cancel();
    this.stop();
  }

  /** The switch is off: no program, and a key that is over. */
  private async end(): Promise<void> {
    this.stop();
    if (this.hooks.keys.get()) await this.hooks.keys.set(undefined);
    this.become("off");
  }
}
