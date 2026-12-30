import { Loader2, Search, ShoppingBag } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { api } from "../api";
import { getLocale, useT } from "../i18n";
import { useStore } from "../store";
import type { ConnectorCatalogue, ConnectorEntry } from "../types";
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

  useEffect(() => {
    const back = takeReturn();
    if (!back) return;
    setOpen(true);
    toast(back === "failed" ? t("The sign-in did not work. Please try again.") : t("Connected: {name}", { name: back }));
    // once, on the way back from the vendor's page
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (open && !list) api.connectors().then(setList).catch((e: Error) => toast(e.message));
  }, [open, list, toast]);

  const about = (c: ConnectorEntry) => (getLocale().startsWith("zh") ? c.about.zh : (getLocale() === "de" && c.about.de) || c.about.en);
  const groups = useMemo(() => {
    if (!list) return [];
    const wanted = query.trim().toLowerCase();
    const fits = (c: ConnectorEntry) => !wanted || `${c.name} ${c.about.en} ${c.about.zh} ${c.about.de ?? ""}`.toLowerCase().includes(wanted);
    return [
      { id: "own", rows: list.selfHosted.filter(fits) },
      ...list.categories.map((id) => ({ id, rows: list.connectors.filter((c) => c.category === id && fits(c)) })),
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
                      </div>
                      <button
                        type="button"
                        aria-expanded={chosen === c.id}
                        aria-label={added.includes(c.id) ? t("Connect {name} again", { name: c.name }) : t("Connect {name}", { name: c.name })}
                        onClick={() => setChosen(chosen === c.id ? null : c.id)}
                        className={secondaryBtn}
                      >
                        {added.includes(c.id) ? t("Connected") : t("Connect")}
                      </button>
                    </div>
                    {chosen === c.id && (
                      <ConnectForm
                        entry={c}
                        list={list}
                        onDone={() => {
                          setChosen(null);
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

function ConnectForm({ entry, list, onDone }: { entry: ConnectorEntry; list: ConnectorCatalogue; onDone: () => void }) {
  const t = useT();
  const own = !entry.auth;
  const kind = entry.auth?.kind;
  const ownApp = Boolean(entry.auth?.clientIdRequired);
  const [address, setAddress] = useState("");
  const [key, setKey] = useState("");
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [signIn, setSignIn] = useState("");
  const link = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    if (signIn) link.current?.focus();
  }, [signIn]);

  const missing =
    entry.npm && !list.programs ? t("The server needs Node.js 24 for this one.") : (kind === "oauth" && !list.sign_in ? t("Update the server to sign in to this one.") : "");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const out = await api.connect(entry.id, { address, key, client_id: clientId, client_secret: clientSecret });
      if (out.sign_in) setSignIn(out.sign_in);
      else onDone();
    } catch (err) {
      setError((err as Error).message);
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
      {(own || kind === "key") && (
        <>
          {field(t("Key"), key, setKey, { required: true, type: "password" })}
          <p className="text-[12.5px] text-muted">{t("Where to find it: {where}", { where: entry.where ?? entry.auth?.where ?? "" })}</p>
        </>
      )}
      {ownApp && (
        <>
          <p className="text-[12.5px] text-muted">
            {t("This service wants an app of your own. Create one there with this redirect address: {address}", { address: `${window.location.origin}/api/connectors/oauth/callback` })}
          </p>
          {field(t("Client ID"), clientId, setClientId)}
          {field(t("Client secret, if there is one"), clientSecret, setClientSecret, { type: "password" })}
        </>
      )}
      {entry.npm && (
        <p className="text-[12.5px] text-muted">
          {t("Your server installs the open program {name} for this and runs it itself.", { name: `${entry.npm.package} ${entry.npm.version}` })}
        </p>
      )}
      {(missing || error) && (
        <p role="alert" className="text-[13px] text-rose-700 dark:text-rose-300">
          {missing || error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        {signIn ? (
          <a ref={link} href={signIn} className={primaryBtn}>
            {t("Continue at {name}", { name: entry.name })}
          </a>
        ) : (
          <button type="submit" disabled={busy || Boolean(missing)} className={primaryBtn}>
            {busy ? t("Connecting…") : kind === "oauth" ? t("Sign in") : t("Connect")}
          </button>
        )}
        <a href={entry.docs} target="_blank" rel="noreferrer" className="text-[13px] font-medium text-accent">
          {t("About this connector")}
        </a>
      </div>
    </form>
  );
}
