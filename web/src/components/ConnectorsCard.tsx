import { Loader2, Search, ShoppingBag } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { api } from "../api";
import { isDesktopApp } from "../desktop";
import { getLocale, useT } from "../i18n";
import { useStore } from "../store";
import type { Access, ConnectorCatalogue, ConnectorEntry } from "../types";
import { Card, inputCls, primaryBtn, secondaryBtn } from "./Form";

const CATEGORY: Record<string, string> = {
  own: "Running at home",
  work: "Notes and tasks",
  talk: "Messages",
  files: "Files",
  dev: "Development",
  data: "Data",
  design: "Design",
  money: "Money",
  search: "Search and web",
  misc: "More",
};

/** A text of the catalogue in the language of the page. */
const say = (text: { en: string; zh: string; de?: string }) => (getLocale().startsWith("zh") ? text.zh : (getLocale() === "de" && text.de) || text.en);

/** What came back from a vendor's sign-in page, once: the connector's id, "failed" or "". */
function takeReturn(): string {
  const url = new URL(window.location.href);
  const back = url.searchParams.get("connector") ?? "";
  if (back) {
    url.searchParams.delete("connector");
    window.history.replaceState(null, "", url);
  }
  return back;
}

/** The catalogue: services that connect with a button, a key or a sign-in. */
export function ConnectorsCard({ added, onChange }: { added: string[]; onChange: () => void }) {
  const t = useT();
  const { toast } = useStore();
  const [open, setOpen] = useState(false);
  const [list, setList] = useState<ConnectorCatalogue | null>(null);
  const [query, setQuery] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const alert = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const back = takeReturn();
    if (!back) return;
    setOpen(true);
    if (back === "failed") setFailed(true);
    else toast(t("Connected: {name}", { name: back }));
    // once, on the way back from the vendor's page
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (open && !list) api.connectors().then(setList).catch((e: Error) => toast(e.message));
  }, [open, list, toast]);
  useEffect(() => {
    if (!failed || !list) return;
    if (list.failure?.id) setChosen(list.failure.id);
    alert.current?.focus();
  }, [failed, list]);

  const about = (c: ConnectorEntry) => say(c.about);
  const groups = useMemo(() => {
    if (!list) return [];
    const wanted = query.trim().toLowerCase();
    const fits = (c: ConnectorEntry) => !wanted || `${c.name} ${c.about.en} ${c.about.zh} ${c.about.de ?? ""}`.toLowerCase().includes(wanted);
    return [
      { id: "own", rows: list.selfHosted.filter(fits) },
      ...list.categories.map((id) => ({ id, rows: [...list.builtIn, ...list.connectors].filter((c) => c.category === id && fits(c)) })),
    ].filter((g) => g.rows.length > 0);
  }, [list, query]);
  const found = groups.reduce((n, g) => n + g.rows.length, 0);

  return (
    <Card
      icon={<ShoppingBag size={19} />}
      title={t("Connectors")}
      summary={t("Home Assistant, Paperless, Notion, GitHub and more, ready to connect")}
      status={{ text: t("Catalogue"), tone: "off" }}
      open={open}
      onToggle={() => setOpen(!open)}
    >
      {!list ? (
        <Loader2 className="animate-spin text-muted" size={18} />
      ) : (
        <div className="space-y-4">
          {failed && (
            <div ref={alert} role="alert" tabIndex={-1} className="rounded-2xl border border-rose-300 p-3 text-[13px] dark:border-rose-800">
              <p className="font-medium">
                {list.failure?.id ? t("Not connected: {name}", { name: [...list.builtIn, ...list.connectors].find((c) => c.id === list.failure?.id)?.name ?? list.failure.id }) : t("Not connected")}
              </p>
              <p>{t(list.failure?.text ?? "The sign-in did not work. Please try again.")}</p>
              {list.failure?.detail && <p className="mt-1 text-muted">{t("The service said: {text}", { text: list.failure.detail })}</p>}
            </div>
          )}
          <div>
            <label className="flex items-center gap-2">
              <Search size={16} className="text-muted" aria-hidden />
              <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} aria-label={t("Search connectors")} placeholder={t("Search connectors")} className={inputCls} />
            </label>
            <p role="status" className="mt-1 text-[12px] text-muted">
              {t("{n} services", { n: found })}
            </p>
          </div>
          {groups.map((g) => (
            <section key={g.id} aria-labelledby={`connectors-${g.id}`}>
              <h3 id={`connectors-${g.id}`} className="mb-1 text-[13.5px] font-semibold">
                {t(CATEGORY[g.id] ?? g.id)}
              </h3>
              <ul className="divide-y divide-border/70">
                {g.rows.map((c) => (
                  <li key={c.id} className="py-2.5">
                    <div className="flex items-center gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="text-[14px] font-medium">{c.name}</div>
                        <div className="text-[12.5px] text-muted leading-snug">{about(c)}</div>
                        {list.ended?.includes(c.id) && <div className="text-[12.5px] font-medium">{t("The sign-in has ended. Connect the service again.")}</div>}
                        {added.includes(c.id) && list.reading_only?.includes(c.id) && <div className="text-[12.5px] text-muted">{t("Connected for reading only")}</div>}
                      </div>
                      <button
                        type="button"
                        id={`connect-${c.id}`}
                        aria-expanded={chosen === c.id}
                        aria-label={added.includes(c.id) ? t("Connect {name} again", { name: c.name }) : t("Connect {name}", { name: c.name })}
                        onClick={() => setChosen(chosen === c.id ? null : c.id)}
                        className={secondaryBtn}
                      >
                        {list.ended?.includes(c.id) ? t("Sign in again") : added.includes(c.id) ? t("Connected") : t("Connect")}
                      </button>
                    </div>
                    {chosen === c.id && (
                      <ConnectForm
                        entry={c}
                        list={list}
                        onDone={() => {
                          setChosen(null);
                          // the form goes, and the focus with it
                          document.getElementById(`connect-${c.id}`)?.focus();
                          toast(t("Connected: {name}", { name: c.name }));
                          onChange();
                        }}
                      />
                    )}
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </Card>
  );
}

/** A vendor sends the code only to https, or to this machine. */
const canSignIn = () => window.location.protocol === "https:" || ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);

const callback = () => `${window.location.origin}/api/connectors/oauth/callback`;

/** The vendor's page for a new app, filled in as far as the vendor allows. Its name has to be
 *  one nobody at the vendor has yet. */
export function setupLink(template: string, name: string): string {
  const values: Record<string, string> = { callback: callback(), origin: window.location.origin, name };
  return template.replace(/\{(callback|origin|name)\}/g, (_, key: string) => encodeURIComponent(values[key]!));
}

/** Who keeps the app: Google for Gmail and its other services. */
const vendorOf = (entry: ConnectorEntry) => entry.auth?.provider?.name ?? entry.name;

/** Where the vendor sends the browser back to, with a button to copy it. */
function RedirectAddress() {
  const t = useT();
  const [copied, setCopied] = useState("");
  const copy = () => {
    // a second press has to be announced as well, so the status is emptied first
    setCopied("");
    navigator.clipboard.writeText(callback()).then(
      () => setCopied(t("Redirect address copied")),
      () => setCopied(t("Copying did not work. Select the address in the field and copy it.")),
    );
  };
  return (
    <>
      <div className="flex flex-wrap items-end gap-2">
        <label className="min-w-0 flex-1">
          {t("Redirect address")}
          <input readOnly value={callback()} onFocus={(e) => e.target.select()} className={inputCls} />
        </label>
        <button type="button" onClick={copy} className={secondaryBtn}>
          {t("Copy redirect address")}
        </button>
      </div>
      <p role="status" className="text-[12.5px] text-muted">
        {copied}
      </p>
    </>
  );
}

/** Creating the app of one's own that some services want, step by step. */
function OwnAppSteps({ entry, access }: { entry: ConnectorEntry; access: Access }) {
  const t = useT();
  const vendor = vendorOf(entry);
  const [name] = useState(() => `Puck ${Math.random().toString(36).slice(2, 8)}`);
  const setup = entry.auth?.setup;
  const link = setup ? setupLink(setup.link[access], name) : entry.auth?.developer;
  const steps = setup ? (getLocale().startsWith("zh") ? setup.steps.zh : getLocale() === "de" ? setup.steps.de : setup.steps.en) : [];
  const id = `setup-${entry.id}`;
  return (
    <section aria-labelledby={id} className="space-y-2.5 text-[13px]">
      <h4 id={id} className="font-medium">
        {t("Set up {name} once", { name: vendor })}
      </h4>
      <p className="text-muted">{t("{name} wants an app of your own for this. You create it there once, it belongs to you alone.", { name: vendor })}</p>
      <RedirectAddress />
      {steps.length > 0 && (
        <ol className="list-decimal space-y-1 pl-5">
          {steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      )}
      {link && (
        <a href={link} target="_blank" rel="noreferrer" className="inline-block font-medium text-accent">
          {t("Open the page at {name} (new tab)", { name: vendor })}
        </a>
      )}
    </section>
  );
}

function ConnectForm({ entry, list, onDone }: { entry: ConnectorEntry; list: ConnectorCatalogue; onDone: () => void }) {
  const t = useT();
  const own = !entry.auth;
  const kind = entry.auth?.kind;
  const ownApp = Boolean(entry.auth?.clientIdRequired);
  const signsIn = kind === "oauth";
  const known = Boolean(list.registered?.includes(entry.id));
  const scopes = entry.auth?.scopes;
  // nothing to choose where the vendor offers reading alone
  const readsOnly = Boolean(scopes && scopes.read.join() === scopes.write.join());
  const noName = Boolean(entry.auth?.setup?.publicName) && list.public_name === false;
  const [access, setAccess] = useState<Access>(list.added.includes(entry.id) && !list.reading_only?.includes(entry.id) ? "write" : "read");
  const [newApp, setNewApp] = useState(false);
  const [address, setAddress] = useState("");
  const [key, setKey] = useState("");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [signIn, setSignIn] = useState("");
  // the desktop app's window: the service opens in the browser, which shows a code at the end
  const [code, setCode] = useState("");
  const codeField = useRef<HTMLInputElement>(null);
  const link = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    if (signIn) link.current?.focus();
  }, [signIn]);

  const account = entry.auth?.account;
  const appPassword = entry.auth?.password;
  const page = signsIn && !(appPassword && key.trim());
  const missing =
    page && noName ? t("This service sends people back only to an address with a public name, such as https://puck.example.org, not to a number or a name like puck.local. Open Puck at such an address, or connect the service in the iPhone app.") : page && !canSignIn() ? (appPassword ? t("To sign in here, open Puck at an address that starts with https://, or use an app password.") : t("To sign in, open Puck at an address that starts with https://")) : entry.npm && !list.programs ? t("The server needs Node.js 24 for this one.") : (kind === "oauth" && !account && !list.sign_in ? t("Update the server to sign in to this one.") : "");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    if (signIn) {
      try {
        await api.connectorCode(code);
        onDone();
      } catch (err) {
        setError(t((err as Error).message));
        codeField.current?.focus();
      } finally {
        setBusy(false);
      }
      return;
    }
    try {
      const out = await api.connect(entry.id, { address, key, client_id: clientId, client_secret: clientSecret, access: signsIn ? access : "", window: signsIn && isDesktopApp() });
      if (out.sign_in) setSignIn(out.sign_in);
      else onDone();
    } catch (err) {
      setError(t((err as Error).message));
    } finally {
      setBusy(false);
    }
  };
  const field = (label: string, value: string, set: (v: string) => void, more: Record<string, unknown> = {}) => (
    <label className="block text-[13px]">
      {label}
      <input value={value} onChange={(e) => set(e.target.value)} autoComplete="off" spellCheck={false} className={inputCls} {...more} />
    </label>
  );

  return (
    <form onSubmit={(e) => void submit(e)} className="mt-2.5 space-y-2.5 rounded-2xl border border-border/70 p-3">
      {own && field(t("Address"), address, setAddress, { required: true, placeholder: entry.example, inputMode: "url" })}
      {account && (
        <>
          {field(say(account.label), address, setAddress, { required: account.required, placeholder: account.example, "aria-describedby": `hint-${entry.id}` })}
          {appPassword && field(say(appPassword.label), key, setKey, { type: "password", "aria-describedby": `hint-${entry.id}` })}
          {entry.hint && (
            <p id={`hint-${entry.id}`} className="text-[12.5px] text-muted">
              {say(entry.hint)}
            </p>
          )}
        </>
      )}
      {(own || kind === "key") && (
        <>
          {field(t("Key"), key, setKey, { required: true, type: "password" })}
          <p className="text-[12.5px] text-muted">{entry.hint ? say(entry.hint) : t("Where to find it: {where}", { where: entry.auth?.where ?? "" })}</p>
        </>
      )}
      {signsIn && !readsOnly && (
        <fieldset className="space-y-1.5 text-[13px]">
          <legend className="font-medium">{t("What may Puck do there?")}</legend>
          <label className="flex items-start gap-2">
            <input type="radio" name={`access-${entry.id}`} checked={access === "read"} onChange={() => setAccess("read")} className="mt-1" />
            <span>{t("Only read")}</span>
          </label>
          <label className="flex items-start gap-2">
            <input type="radio" name={`access-${entry.id}`} checked={access === "write"} onChange={() => setAccess("write")} className="mt-1" />
            <span>{t("Also change and send. Puck asks you before each of these steps.")}</span>
          </label>
        </fieldset>
      )}
      {ownApp && known && !newApp && !noName && (
        <div className="space-y-2.5 text-[13px]">
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-[12.5px] text-muted">{t("Your own app at {name} is already entered.", { name: vendorOf(entry) })}</p>
            <button type="button" onClick={() => setNewApp(true)} className={secondaryBtn}>
              {t("Set the app up again")}
            </button>
          </div>
          <p className="text-[12.5px] text-muted">{t("Did you set it up on another device or at another address? Then add this redirect address to the app there as well.")}</p>
          <RedirectAddress />
        </div>
      )}
      {ownApp && (!known || newApp) && !noName && (
        <>
          <OwnAppSteps entry={entry} access={access} />
          {field(t("Client ID"), clientId, setClientId, { required: true })}
          {field(entry.auth?.clientSecretRequired ? t("Client secret") : t("Client secret, if there is one"), clientSecret, setClientSecret, {
            type: "password",
            required: Boolean(entry.auth?.clientSecretRequired),
          })}
        </>
      )}
      {entry.npm && (
        <p className="text-[12.5px] text-muted">
          {t("Your server installs the open program {name} for this and runs it itself.", { name: `${entry.npm.package} ${entry.npm.version}` })}
        </p>
      )}
      {signIn && isDesktopApp() && (
        <>
          <p id={`code-${entry.id}`} className="text-[13px]">
            {t("The sign-in opens in your browser. At its end the browser shows a code of eight digits. Enter it here.")}
          </p>
          <label className="block text-[13px]">
            {t("Code from the browser")}
            <input
              ref={codeField}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              required
              inputMode="numeric"
              autoComplete="one-time-code"
              spellCheck={false}
              aria-describedby={`code-${entry.id}`}
              className={inputCls}
            />
          </label>
        </>
      )}
      {(missing || error) && (
        <p role="alert" className="text-[13px] text-rose-700 dark:text-rose-300">
          {missing || error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        {signIn ? (
          isDesktopApp() ? (
            <>
              <a ref={link} href={signIn} target="_blank" rel="noreferrer" className={secondaryBtn}>
                {t("Continue at {name} (opens the browser)", { name: entry.name })}
              </a>
              <button type="submit" disabled={busy} className={primaryBtn}>
                {busy ? t("Connecting…") : t("Connect")}
              </button>
              <button type="button" onClick={() => { setSignIn(""); setCode(""); setError(""); }} className={secondaryBtn}>
                {t("Start again")}
              </button>
            </>
          ) : (
            <a ref={link} href={signIn} className={primaryBtn}>
              {t("Continue at {name}", { name: entry.name })}
            </a>
          )
        ) : (
          <button type="submit" disabled={busy || Boolean(missing)} className={primaryBtn}>
            {busy ? t("Connecting…") : page ? t("Sign in") : t("Connect")}
          </button>
        )}
        <a href={entry.docs} target="_blank" rel="noreferrer" className="text-[13px] font-medium text-accent">
          {t("About this connector")}
        </a>
      </div>
    </form>
  );
}
