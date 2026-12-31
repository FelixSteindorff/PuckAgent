import { KeyRound } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { pageApi, type BrowserSites } from "../browser-page";
import { intlLocale, useT } from "../i18n";
import { useStore } from "../store";
import { Card } from "./Form";

/** The card under Connections; opened, it lists the sites. */
export function BrowserSitesCard() {
  const t = useT();
  const [open, setOpen] = useState(false);
  return (
    <Card
      icon={<KeyRound size={19} />}
      title={t("Signed-in sites")}
      summary={t("Where the browser is signed in, and signing out")}
      status={{ text: "", tone: "" }}
      open={open}
      onToggle={() => setOpen(!open)}
    >
      <SignedInSites />
    </Card>
  );
}

/**
 * Where the server's browser is signed in, with a way out of each. Loaded when it is opened:
 * reading the cookies can start the browser for a moment.
 */
function SignedInSites() {
  const t = useT();
  const name = useStore().state.profile?.name ?? "Puck";
  const [data, setData] = useState<BrowserSites | null>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState("");
  const list = useRef<HTMLDivElement>(null);
  // how many rows went away: the button with the focus went with each
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (left) list.current?.focus();
  }, [left]);

  const load = useCallback(() => {
    void pageApi.sites().then(setData, (e: Error) => setSaid(t(e.message)));
  }, [t]);
  useEffect(load, [load]);

  const signOut = async (site: string) => {
    if (busy || !window.confirm(t("Sign out of {site} in {name}'s browser? What the site keeps there is deleted.", { site, name }))) return;
    setBusy(site);
    try {
      setData(await pageApi.signOut(site));
      setSaid(t("Signed out of {site}.", { site }));
      setLeft((n) => n + 1);
    } catch (e) {
      setSaid(t((e as Error).message));
    } finally {
      setBusy("");
    }
  };

  const rows = (signedIn: boolean) => (
    <ul className="space-y-1.5">
      {data?.sites
        .filter((s) => s.signed_in === signedIn)
        .map((s) => (
          <li key={s.site} className="flex items-center justify-between gap-2">
            <span className="min-w-0 break-words text-[13.5px]">
              {s.site}
              {s.since && <span className="text-muted">, {t("last on {when}", { when: new Date(s.since).toLocaleDateString(intlLocale()) })}</span>}
            </span>
            <button
              type="button"
              onClick={() => void signOut(s.site)}
              aria-disabled={!!busy || undefined}
              aria-label={signedIn ? t("Sign out: {site}", { site: s.site }) : t("Delete: {site}", { site: s.site })}
              className="shrink-0 rounded-full bg-surface-2 px-3 py-1.5 text-[12.5px] font-medium"
            >
              {signedIn ? t("Sign out") : t("Delete")}
            </button>
          </li>
        ))}
    </ul>
  );
  const others = data?.sites.filter((s) => !s.signed_in).length ?? 0;

  return (
    <div ref={list} tabIndex={-1} role="group" aria-label={t("Signed-in sites")} className="space-y-2 outline-none">
      <div role="status" className="sr-only">
        {said}
      </div>
      {!data ? (
        <p className="text-[13px] text-muted">{said || t("Loading…")}</p>
      ) : !data.available ? (
        <p className="text-[13px] text-muted">{t("The phone's own browser keeps its sign-ins on the phone.")}</p>
      ) : (
        <>
          <p className="text-[12.5px] text-muted">
            {t("Sites where a password or a code was entered in this browser and that still keep something here. Signing out here deletes it; the site itself may list the session until it ends.")}
          </p>
          {data.sites.length === others ? <p className="text-[13px]">{t("None at the moment.")}</p> : rows(true)}
          {others > 0 && (
            <details>
              <summary className="cursor-pointer py-1 text-[13px] text-muted">{t("{n} other sites keep something here", { n: others })}</summary>
              {rows(false)}
            </details>
          )}
        </>
      )}
    </div>
  );
}
