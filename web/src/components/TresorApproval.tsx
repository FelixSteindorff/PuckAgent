import { useCallback, useEffect, useRef, useState } from "react";
import { announce } from "../announce";
import { useT } from "../i18n";
import { useStore } from "../store";
import { ASK_EVENT, askOf, canPasskey, canSeal, isKnown, passkeyProof, passkeysHere, tell, TresorError, tresorInfo, whyNot, type Proof, type TresorView } from "../tresor";
import { inputCls, primaryBtn, secondaryBtn } from "./Form";
import { Sheet } from "./Sheet";

/** Whether somebody is in the middle of a text: the cursor is in a field with words in it. */
export function writing(): boolean {
  const at = document.activeElement;
  return (at instanceof HTMLTextAreaElement || (at instanceof HTMLInputElement && !["checkbox", "radio", "button", "submit"].includes(at.type))) && at.value.trim() !== "";
}

/**
 * May Puck use a saved login? Comes up by itself while a request waits, on every page. Closing
 * it answers nothing: the button in the chat opens it again until the time is up.
 */
export function TresorApproval() {
  const t = useT();
  const { state, setTab, toast } = useStore();
  const [open, setOpen] = useState(false);
  const [known, setKnown] = useState(true);
  const [view, setView] = useState<TresorView | null>(null);
  // the request this browser already closed: it does not come up again by itself
  const closed = useRef("");
  // the wait for somebody who is writing, see `writing`
  const later = useRef(0);
  const [retry, setRetry] = useState(0);
  const stamp = state.tresor.stamp;

  const look = useCallback(async (asked: boolean) => {
    window.clearTimeout(later.current);
    try {
      const info = await tresorInfo();
      if (!info.available || !info.waiting) {
        setOpen(false);
        if (asked) toast(t("The request is no longer open."));
        return;
      }
      const mine = canSeal() && isKnown(info);
      const now = mine ? await tell("state").catch((e: Error) => (e instanceof TresorError ? null : Promise.reject(e))) : null;
      const id = askOf(now)?.id ?? "";
      if (!asked && id && closed.current === id) return;
      // a browser that cannot answer says so only when somebody wants to
      if (!asked && !id) return;
      if (!asked && writing()) {
        // a dialog that comes up now would swallow the next words: say it, and wait
        announce(t("Puck asks whether it may use a saved login. The request opens when you stop writing."));
        const wait = () => {
          later.current = window.setTimeout(() => (writing() ? wait() : setRetry((n) => n + 1)), 1000);
        };
        wait();
        return;
      }
      setKnown(!!now);
      setView(now);
      setOpen(true);
    } catch (e) {
      if (asked) toast(whyNot(e, t));
    }
  }, [t, toast]);

  useEffect(() => {
    if (state.loaded && !state.lite) void look(false);
    return () => window.clearTimeout(later.current);
  }, [look, stamp, retry, state.loaded, state.lite]);
  useEffect(() => {
    const again = () => void look(true);
    window.addEventListener(ASK_EVENT, again);
    return () => window.removeEventListener(ASK_EVENT, again);
  }, [look]);

  const close = useCallback(() => {
    closed.current = askOf(view)?.id ?? "";
    setOpen(false);
  }, [view]);
  const ask = askOf(view);
  return (
    <Sheet open={open} onClose={close} title={t("May Puck use a saved login?")}>
      {ask && view ? (
        <Request
          key={ask.id}
          view={view}
          onDone={(text) => {
            setOpen(false);
            toast(text);
          }}
        />
      ) : (
        <div className="space-y-3 text-[14px]">
          <p>{known ? t("The request is no longer open.") : t("This browser is not connected to the vault, so it cannot show or answer the request. Answer on a device that is connected, or connect this one with a code from the server.")}</p>
          <button
            type="button"
            className={primaryBtn}
            onClick={() => {
              setOpen(false);
              setTab("connections");
            }}
          >
            {t("Open the settings")}
          </button>
        </div>
      )}
    </Sheet>
  );
}

function Request({ view, onDone }: { view: TresorView; onDone: (text: string) => void }) {
  const t = useT();
  const ask = askOf(view)!;
  const about = useRef<HTMLDivElement>(null);
  const choices = [15, 30, 60, 120, 240].filter((n) => n < ask.minutes).concat(ask.minutes);
  const [minutes, setMinutes] = useState(choices.includes(30) ? 30 : choices[0]);
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // read out first: which website and why, before any button
  useEffect(() => about.current?.focus(), []);

  const decide = async (approve: boolean, prove?: () => Promise<Proof>) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const proof = prove && (await prove());
      await tell("decide", { id: ask.id, approve, minutes, proof });
      onDone(approve ? t("Approved for {site}.", { site: ask.site }) : t("Refused. Puck does not ask again for this."));
    } catch (e) {
      setPin("");
      setError(whyNot(e, t));
      if (e instanceof TresorError && ["too_late", "unavailable"].includes(e.code)) onDone(whyNot(e, t));
    } finally {
      setBusy(false);
    }
  };
  const passkey = view.web && canPasskey() && passkeysHere(view).length > 0;
  const withPin = view.web && view.pin && !view.pin.locked;

  return (
    <div className="space-y-4 text-[14px]">
      <div ref={about} tabIndex={-1} className="space-y-2 outline-none">
        <p>
          {t("Website:")} <strong className="break-all text-[17px]">{ask.site}</strong>
        </p>
        {!ask.named && <p className="rounded-2xl bg-amber-500/12 px-3 py-2 text-amber-800 dark:text-amber-200">{t("Careful: you did not name this website in the chat. Refuse if you do not know why it is asked for.")}</p>}
        <p>
          {t("Puck's reason:")} {ask.reason || t("none given")}
        </p>
        {ask.words && (
          <p>
            {t("Your last message:")} <q>{ask.words}</q>
          </p>
        )}
        <p className="break-all text-[12.5px] text-muted">
          {t("Page:")} {ask.page}
        </p>
        <p className="text-[12.5px] text-muted">{t("Your yes counts for this website and this task only. Puck's model does not get to see the password.")}</p>
      </div>
      <label className="flex flex-wrap items-center gap-2">
        {t("Lock again after at most")}
        <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} className="rounded-2xl bg-surface-2 px-3 py-2">
          {choices.map((n) => (
            <option key={n} value={n}>
              {t("{n} minutes", { n })}
            </option>
          ))}
        </select>
      </label>
      <div role="alert" className={error ? "rounded-2xl bg-rose-500/12 px-3 py-2 text-rose-700 dark:text-rose-300" : ""}>
        {error}
      </div>
      {passkey && (
        <button type="button" className={primaryBtn} aria-disabled={busy || undefined} onClick={() => void decide(true, () => passkeyProof(view, minutes))}>
          {t("Approve with passkey")}
        </button>
      )}
      {withPin && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            void decide(true, () => Promise.resolve({ kind: "pin", pin }));
          }}
        >
          <label className="block space-y-1">
            <span>{t("Approval PIN")}</span>
            <input type="password" value={pin} onChange={(e) => setPin(e.target.value)} autoComplete="off" required className={inputCls} />
          </label>
          <button type="submit" className={passkey ? secondaryBtn : primaryBtn} aria-disabled={busy || undefined}>
            {t("Approve with PIN")}
          </button>
        </form>
      )}
      {!passkey && !withPin && (
        <p>{view.web ? t("There is no way to approve in this browser. Use a device with a passkey for it, or set one up under Connections, Passwords.") : t("Approving in the web app is switched off. Use the paired app.")}</p>
      )}
      <button type="button" className={secondaryBtn} aria-disabled={busy || undefined} onClick={() => void decide(false)}>
        {t("Refuse")}
      </button>
    </div>
  );
}
