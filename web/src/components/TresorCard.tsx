import { LockKeyhole } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { intlLocale, useT } from "../i18n";
import { useStore } from "../store";
import {
  addPasskey,
  ASK_EVENT,
  browserName,
  canPasskey,
  canSeal,
  change,
  forgetHere,
  historyText,
  isKnown,
  pair,
  takeOff,
  tell,
  TresorError,
  tresorInfo,
  whyNot,
  type Client,
  type HistoryLine,
  type TresorInfo,
  type TresorView,
} from "../tresor";
import { Card, inputCls, primaryBtn, secondaryBtn, Toggle } from "./Form";

const small = "shrink-0 rounded-full bg-surface-2 px-3 py-1.5 text-[12.5px] font-medium";
const COMMAND = "sudo bash server/tresor-code.sh";

/** Connections, Passwords. Not there on a server without the vault. */
export function TresorCard() {
  const t = useT();
  const { state } = useStore();
  const [info, setInfo] = useState<TresorInfo | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    void tresorInfo().then(setInfo, () => setInfo(null));
  }, [state.tresor.stamp]);
  if (!info?.available) return null;
  return (
    <Card
      icon={<LockKeyhole size={19} />}
      title={t("Passwords")}
      summary={t("Logins from your password manager, used only when you approve")}
      status={{ text: info.waiting ? t("Waiting for you") : "", tone: "warn" }}
      open={open}
      onToggle={() => setOpen(!open)}
    >
      {info.error ? <p className="text-[13.5px]">{whyNot(new TresorError(info.error), t)}</p> : !canSeal() ? <NeedsHttps /> : <Vault info={info} />}
    </Card>
  );
}

/** Without https the browser offers no encryption, and a password would travel readable. */
function NeedsHttps() {
  const t = useT();
  const { hostname, port } = window.location;
  return (
    <div className="space-y-2 text-[13.5px]">
      <p>{t("This page came over http, so what you type here could be read on the way. Setting up and approving work over https or on localhost only. Two ways:")}</p>
      <ol className="list-decimal space-y-2 pl-5">
        <li>{t("With a domain of your own: run install.sh on the server again and enter the domain. Puck then has an https address.")}</li>
        <li>
          {t("Without one: on your computer, open a tunnel with this command, with your user name on the server in place of USER. Then open http://localhost:8787 and enter your access token.")}
          <code className="mt-1 block break-all rounded-xl bg-surface-2 px-3 py-2">{`ssh -L 8787:${hostname}:${port || "80"} USER@${hostname}`}</code>
        </li>
      </ol>
    </div>
  );
}

function Vault({ info }: { info: TresorInfo }) {
  const t = useT();
  const { state } = useStore();
  const [view, setView] = useState<TresorView | null>(null);
  const [connected, setConnected] = useState(() => isKnown(info));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [said, setSaid] = useState("");
  const top = useRef<HTMLDivElement>(null);

  /** Runs one step, shows its result and says it; the form that was used may be gone then. */
  const run = useCallback(
    async (step: () => Promise<TresorView>, done = ""): Promise<boolean> => {
      setBusy(true);
      setError("");
      setSaid("");
      try {
        setView(await step());
        setConnected(true);
        setSaid(done);
        if (done) top.current?.focus();
        return true;
      } catch (e) {
        if (e instanceof TresorError && e.code === "code_needed") setView((v) => v && { ...v, may_change: false });
        if (e instanceof TresorError && e.code === "not_the_guard") setConnected(false);
        setError(whyNot(e, t));
        return false;
      } finally {
        setBusy(false);
      }
    },
    [t],
  );
  useEffect(() => {
    if (!connected) return;
    tell("state").then(
      // what a step just answered is newer than the list of collections it does not repeat
      (now) => setView((v) => ({ ...now, collections: v?.collections })),
      (e: Error) => {
        // taken off the list, or another vault
        if (e instanceof TresorError && ["code_needed", "not_the_guard", "unreadable"].includes(e.code)) {
          forgetHere();
          setConnected(false);
        } else setError(whyNot(e, t));
      },
    );
  }, [connected, state.tresor.stamp, t]);

  const step = { run, busy };
  return (
    <div ref={top} tabIndex={-1} role="group" aria-label={t("Passwords")} className="space-y-4 text-[13.5px] outline-none">
      <div role="status" className={said ? "rounded-2xl bg-emerald-500/12 px-3 py-2 text-emerald-800 dark:text-emerald-200" : ""}>
        {said}
      </div>
      <div role="alert" className={error ? "rounded-2xl bg-rose-500/12 px-3 py-2 text-rose-700 dark:text-rose-300" : ""}>
        {error}
      </div>
      {!connected ? (
        <>
          <p>{t("Puck can sign in to websites for you with logins from a password manager. Every time, it asks you first, and its model never sees a password. Connect this browser to begin.")}</p>
          <Code info={info} {...step} />
        </>
      ) : !view ? (
        !error && <p className="text-muted">{t("Loading…")}</p>
      ) : (
        <>
          <Now view={view} {...step} />
          {!view.may_change && (
            <details>
              <summary className="cursor-pointer py-1 font-medium">{t("Change something")}</summary>
              <Code info={info} {...step} />
            </details>
          )}
          <AccountPart view={view} {...step} />
          <Ways
            view={view}
            {...step}
            leave={() => {
              forgetHere();
              setView(null);
              setConnected(false);
            }}
          />
          <History />
        </>
      )}
    </div>
  );
}

type Step = { run: (step: () => Promise<TresorView>, done?: string) => Promise<boolean>; busy: boolean };

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="space-y-2 border-t border-border/70 pt-3">
      <h3 className="text-[14px] font-semibold">{title}</h3>
      {children}
    </section>
  );
}

function Field({ label, hint, ...input }: { label: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block">
        {label}
      </label>
      {hint && (
        <p id={`${id}-hint`} className="text-[12.5px] text-muted">
          {hint}
        </p>
      )}
      <input id={id} aria-describedby={hint ? `${id}-hint` : undefined} className={inputCls} autoComplete="off" autoCapitalize="none" spellCheck={false} {...input} />
    </div>
  );
}

const read = (e: FormEvent<HTMLFormElement>): Record<string, string> => {
  e.preventDefault();
  return Object.fromEntries([...new FormData(e.currentTarget)].map(([k, v]) => [k, String(v)]));
};

function Code({ info, run, busy }: { info: TresorInfo } & Step) {
  const t = useT();
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        const { code, name } = read(e);
        void run(() => pair(info, code, name), t("Connected. For the next 15 minutes you can change things here."));
      }}
    >
      <p>{t("On the server, in Puck's folder, run this command. It shows a code that works once, for ten minutes. Type it only here, never into the chat.")}</p>
      <code className="block break-all rounded-xl bg-surface-2 px-3 py-2">{COMMAND}</code>
      <Field label={t("Code from the server")} name="code" required maxLength={40} />
      <Field label={t("Name for this browser")} name="name" required maxLength={60} defaultValue={browserName()} />
      <button type="submit" disabled={busy} className={primaryBtn}>
        {t("Connect")}
      </button>
    </form>
  );
}

function Now({ view, run, busy }: { view: TresorView } & Step) {
  const t = useT();
  const { vault } = view;
  return (
    <div className="space-y-2">
      <p>
        {view.missing === "not_set_up"
          ? t("Not set up yet: sign in to the password manager and choose a collection below.")
          : view.missing
            ? t("Nearly done: set up a way to approve below.")
            : vault.open
              ? t("Open for {site}. Locks in {n} minutes at the latest.", { site: vault.site ?? "", n: Math.ceil((vault.locks_in ?? 0) / 60) })
              : t("Locked. Puck asks when it needs a login.")}{" "}
        {!view.missing && t("Requests today: {n} of {max}.", { n: view.today, max: view.per_day })}
      </p>
      <div className="flex flex-wrap gap-2">
        {view.request && (
          <button type="button" className={primaryBtn} onClick={() => window.dispatchEvent(new Event(ASK_EVENT))}>
            {t("Answer the request")}
          </button>
        )}
        {vault.open && (
          <button type="button" disabled={busy} className={primaryBtn} onClick={() => void run(() => tell("lock").then(() => tell("state")), t("Locked."))}>
            {t("Lock now")}
          </button>
        )}
      </div>
    </div>
  );
}

function AccountPart({ view, run, busy }: { view: TresorView } & Step) {
  const t = useT();
  const { account } = view;
  const [again, setAgain] = useState(false);
  const form = view.may_change && (!account || again);
  return (
    <Part title={t("Password manager")}>
      {account && (
        <p className="break-words">
          {account.email}, {account.server}. {view.collection ? t("Collection: {name}.", { name: view.collection }) : t("No collection chosen yet.")}
        </p>
      )}
      {account && view.collections && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            const { id } = read(e);
            void run(() => change("collection", { id }), t("Collection chosen"));
          }}
        >
          {view.collections.length ? (
            <>
              <label className="block space-y-1">
                <span>{t("Puck may use the logins of this collection")}</span>
                <select name="id" className={inputCls}>
                  {view.collections.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </label>
              <button type="submit" disabled={busy} className={primaryBtn}>
                {t("Choose this collection")}
              </button>
            </>
          ) : (
            <p>{t("This account sees no collection. Share one with it in your password manager, then sign in here again.")}</p>
          )}
        </form>
      )}
      {!view.may_change && !account && <p>{t("Signing in takes a new code from the server, see above.")}</p>}
      {form && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            const target = e.currentTarget;
            const values = read(e);
            void run(() => change("account", values), t("Signed in. Now choose the collection.")).then((ok) => {
              const password = target.elements.namedItem("password");
              if (password instanceof HTMLInputElement) password.value = "";
              if (ok) setAgain(false);
            });
          }}
        >
          <p>{t("Works with Bitwarden and Vaultwarden. Give Puck an account of its own there and share one collection with it that holds only the logins it may use. Leave out your bank and your main mail account: whoever has your mail can reset your other passwords.")}</p>
          <Field label={t("Address of the password manager")} name="server" type="url" required defaultValue={account?.server ?? "https://vault.bitwarden.eu"} />
          <Field label={t("E-mail of Puck's account there")} name="email" type="email" required defaultValue={account?.email} />
          <Field label={t("Master password of Puck's account")} hint={t("It is kept encrypted on your server so that your approval can open the vault. Type it only here, never into the chat.")} name="password" type="password" required />
          <details className="space-y-2">
            <summary className="cursor-pointer py-1 text-muted">{t("Two-step login or API key")}</summary>
            <Field label={t("Code from the authenticator app")} name="code" inputMode="numeric" />
            <Field label={t("API key: client_id")} hint={t("Bitwarden mails a code to new devices. With the API key from the account's security settings none is needed.")} name="client_id" />
            <Field label={t("API key: client_secret")} name="client_secret" type="password" />
          </details>
          <button type="submit" disabled={busy} className={primaryBtn}>
            {busy ? t("Signing in…") : t("Sign in and store")}
          </button>
        </form>
      )}
      {view.may_change && account && !again && (
        <div className="flex flex-wrap gap-2">
          <button type="button" className={small} onClick={() => setAgain(true)}>
            {t("Change password or account")}
          </button>
          <button
            type="button"
            className={small}
            onClick={() => window.confirm(t("Delete the stored master password and sign out of the password manager? Puck cannot use any login after that.")) && void run(() => change("forget"), t("Stored password deleted"))}
          >
            {t("Delete the stored password")}
          </button>
        </div>
      )}
    </Part>
  );
}

function Ways({ view, run, busy, leave }: { view: TresorView; leave: () => void } & Step) {
  const t = useT();
  const day = (at: number) => new Date(at * 1000).toLocaleDateString(intlLocale());
  // taking one off needs no code: when a phone was stolen, nobody has one at hand
  const may = view.may_change || !!view.paired;
  const row = (kind: "clients" | "devices" | "passkeys", one: Client, what: string) => (
    <li key={one.id} className="flex items-center justify-between gap-2">
      <span className="min-w-0 break-words">
        {what}: {one.name}
        {one.you && ` (${t("this browser")})`}, {t("since {when}", { when: day(one.added) })}
        {one.used ? `, ${t("last used {when}", { when: day(one.used) })}` : ""}
      </span>
      {may && (
        <button
          type="button"
          className={small}
          disabled={busy}
          aria-label={t("Remove: {name}", { name: `${what}, ${one.name}` })}
          onClick={() => {
            const sure = one.you ? t("Disconnect this browser? To connect it again you need a code from the server.") : t("Remove {name}? It can then no longer approve or see requests. To add it again you need a code from the server.", { name: one.name });
            if (window.confirm(sure)) void run(() => takeOff(view, kind, one.id), t("Removed: {name}", { name: one.name })).then((ok) => ok && one.you && leave());
          }}
        >
          {t("Remove")}
        </button>
      )}
    </li>
  );
  return (
    <>
      <Part title={t("How you approve")}>
        {!view.passkeys.length && !view.pin && !view.devices.length && <p>{t("Nothing set up yet. Choose a passkey or a PIN.")}</p>}
        <ul className="space-y-1.5">
          {view.passkeys.map((p) => row("passkeys", { id: p.id, added: p.added, used: p.used, name: `${p.name} (${p.host})` }, t("Passkey")))}
          {view.pin && (
            <li className="flex items-center justify-between gap-2">
              <span>{view.pin.locked ? t("PIN, blocked after five wrong tries") : t("PIN is set")}</span>
              {view.may_change && (
                <button type="button" className={small} onClick={() => window.confirm(t("Remove {name}?", { name: t("the PIN") })) && void run(() => change("remove", { kind: "pin" }), t("Removed: {name}", { name: t("the PIN") }))}>
                  {t("Remove PIN")}
                </button>
              )}
            </li>
          )}
          {view.devices.map((d) => row("devices", d, t("App")))}
        </ul>
        {view.may_change && (
          <>
            {canPasskey() ? (
              <div className="space-y-1">
                <button type="button" disabled={busy} className={secondaryBtn} onClick={() => void run(() => addPasskey(browserName()), t("Passkey added"))}>
                  {t("Add a passkey")}
                </button>
                <p className="text-[12.5px] text-muted">{t("With the fingerprint, face or PIN of this device, or with a security key. It works at this web address.")}</p>
              </div>
            ) : (
              <p className="text-[12.5px] text-muted">{t("This browser or address offers no passkeys: they need a name such as puck.example.org or localhost. A PIN works.")}</p>
            )}
            <form
              className="space-y-2"
              onSubmit={(e) => {
                const target = e.currentTarget;
                const { pin, pin2 } = read(e);
                void run(() => (pin === pin2 ? change("pin", { pin }) : Promise.reject(new Error("The two PINs differ."))), t("PIN set")).then((ok) => ok && target.reset());
              }}
            >
              <Field label={view.pin ? t("New approval PIN") : t("Approval PIN")} hint={t("At least six characters, letters allowed. Not your master password. Type it only in this web app, never into the chat: Puck never asks for it there.")} name="pin" type="password" required minLength={6} maxLength={128} autoComplete="new-password" />
              <Field label={t("The PIN again")} name="pin2" type="password" required autoComplete="new-password" />
              <button type="submit" disabled={busy} className={secondaryBtn}>
                {t("Save PIN")}
              </button>
            </form>
          </>
        )}
        <Toggle
          label={t("Approve in the web app")}
          hint={view.web && !view.may_change ? t("Switching it off works at once. Switching it on again takes a code from the server.") : !view.web && !view.may_change ? t("Switching it on takes a code from the server, see above.") : t("Off: only a paired app can approve.")}
          checked={view.web}
          disabled={busy || (!view.web && !view.may_change)}
          onChange={(on) => void run(() => (on ? change("web", { on }) : tell("web_off")), on ? t("Approving in the web app is on.") : t("Approving in the web app is switched off."))}
        />
      </Part>
      <Part title={t("Connected browsers")}>
        <ul className="space-y-1.5">{view.clients.filter((c) => !c.device).map((c) => row("clients", c, t("Browser")))}</ul>
      </Part>
    </>
  );
}

function History() {
  const t = useT();
  const { state } = useStore();
  const [open, setOpen] = useState(false);
  const [lines, setLines] = useState<HistoryLine[] | null>(null);
  useEffect(() => {
    if (open) void tell<{ history: HistoryLine[] }>("history").then((h) => setLines(h.history), () => setLines([]));
  }, [open, state.tresor.stamp]);
  return (
    <Part title={t("History")}>
      <button type="button" aria-expanded={open} className={small} onClick={() => setOpen(!open)}>
        {open ? t("Hide the history") : t("Show the history")}
      </button>
      {open && lines && (
        <ul className="space-y-1">
          {lines.map((line, i) => (
            <li key={i} className="break-words">
              <span className="text-muted">{new Date(line.at * 1000).toLocaleString(intlLocale(), { dateStyle: "short", timeStyle: "short" })}:</span> {historyText(line, t)}
            </li>
          ))}
        </ul>
      )}
    </Part>
  );
}
