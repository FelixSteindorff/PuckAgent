import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { announce } from "../announce";
import { askingApp, canConfirm, confirmStep, ConfirmError, heard, lendDialog, passkeysHere, pinHere, sameStep, showStep, stepOf, vaultWord, whereElse, whyNot, withPasskey, type ConfirmView, type Outcome, type Shown } from "../confirm";
import { useT } from "../i18n";
import { useStore } from "../store";
import type { Proof } from "../sealed";
import { inputCls, primaryBtn, secondaryBtn } from "./Form";
import { Sheet } from "./Sheet";

/** How long before its end a text is replaced by a new one. */
const EARLY_MS = 20_000;

/**
 * The passkey button and the PIN field for one text of the server. The text is good for five
 * minutes: a new one is fetched before that without a word, a move of the focus or a change on
 * the page. Only when the step itself has changed is that said.
 */
export function Prove({ view, shown, again, submit }: { view: ConfirmView; shown: Shown; again?: () => Promise<Shown>; submit: (shown: Shown, proof: Proof) => Promise<void> }) {
  const t = useT();
  const text = useRef(shown);
  const field = useRef<HTMLInputElement>(null);
  const alert = useRef<HTMLDivElement>(null);
  const key = useRef<HTMLButtonElement>(null);
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [locked, setLocked] = useState(view.pin_locked);
  const passkey = passkeysHere(view).length > 0;
  const withPin = pinHere(view) && !locked;

  const fresh = useCallback(async () => {
    if (!again || Date.now() < text.current.until - EARLY_MS) return;
    const next = await again();
    // the old text stays when the step is another one by now: what is confirmed is what was read
    if (!sameStep(next.details, text.current.details)) throw new ConfirmError("changed");
    text.current = next;
  }, [again]);
  const said = useCallback(
    (e: unknown) => (e instanceof ConfirmError && e.code === "changed" ? t("The step has changed in the meantime. Close this and look at the question again.") : whyNot(e, t, view)),
    [t, view],
  );
  useEffect(() => {
    // a page in the background is not woken in time: `fresh` runs before every proof as well
    const timer = window.setInterval(() => void fresh().catch((e) => e instanceof ConfirmError && setError(said(e))), EARLY_MS / 2);
    return () => window.clearInterval(timer);
  }, [fresh, said]);

  useEffect(() => {
    // the PIN field goes, and with it the element that had the focus
    if (locked && !view.pin_locked) (key.current ?? alert.current)?.focus();
  }, [locked, view.pin_locked]);

  const prove = async (make: (shown: Shown) => Promise<Proof>) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await fresh();
      const now = text.current;
      await submit(now, await make(now));
    } catch (e) {
      const code = e instanceof ConfirmError ? e.code : "";
      setPin("");
      setError(said(e));
      if (code === "pin_locked") setLocked(true);
      if (code === "wrong_pin") field.current?.focus();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3">
      <div ref={alert} tabIndex={-1} role="alert" className={error ? "rounded-2xl bg-rose-500/12 px-3 py-2 text-rose-700 dark:text-rose-300" : ""}>
        {error}
      </div>
      {passkey && (
        <button ref={key} type="button" className={primaryBtn} aria-disabled={busy || undefined} onClick={() => void prove((now) => withPasskey(view, now))}>
          {t("Confirm with passkey")}
        </button>
      )}
      {withPin && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            const typed = pin;
            void prove(() => Promise.resolve({ kind: "pin", pin: typed }));
          }}
        >
          <label className="block space-y-1">
            <span>{view.tresor ? t("PIN of the password vault") : t("PIN for buying and deleting")}</span>
            <input ref={field} type="password" value={pin} onChange={(e) => setPin(e.target.value)} autoComplete="off" required className={inputCls} />
          </label>
          <button type="submit" className={passkey ? secondaryBtn : primaryBtn} aria-disabled={busy || undefined}>
            {t("Confirm with PIN")}
          </button>
        </form>
      )}
    </div>
  );
}

/** A dialog that begins with what it is about, read out before any button. */
export function ConfirmSheet({ open, title, about, onClose, children }: { open: boolean; title: string; about: ReactNode; onClose: () => void; children: ReactNode }) {
  const first = useRef<HTMLDivElement>(null);
  const id = useId();
  useEffect(() => {
    if (open) first.current?.focus();
  }, [open]);
  const t = useT();
  return (
    <Sheet open={open} onClose={onClose} title={title}>
      <div className="space-y-4 text-[14px]">
        {/* named by its own words, so that a screen reader says all of them when it gets the focus */}
        <div ref={first} id={id} tabIndex={-1} role="group" aria-labelledby={id} className="space-y-2 outline-none">
          {about}
        </div>
        {children}
        <button type="button" className={secondaryBtn} onClick={onClose}>
          {t("Not now")}
        </button>
      </div>
    </Sheet>
  );
}

interface Asked {
  card: string;
  view: ConfirmView;
  shown: Shown | null;
  done: (how: Outcome) => void;
}

/** Comes up when the person says yes to a purchase or a deletion for good. Closing it answers
 *  nothing: the question in the chat goes on waiting. */
export function ConfirmStep() {
  const t = useT();
  const { over } = useStore().state.confirm;
  const [asked, setAsked] = useState<Asked | null>(null);
  // a proof of this browser is on its way: its answer says how it ended
  const [sent, setSent] = useState(false);
  const last = useRef(over);
  /** Says how it ended elsewhere, and whether that was a yes. */
  const ended = useCallback(() => {
    const how = last.current?.state;
    const yes = how === "confirmed" || how === "allowed";
    announce(yes ? t("Confirmed on another device.") : how === "refused" ? t("Declined on another device. Nothing was done.") : t("The time is up. Nothing was done."));
    return yes ? ("confirmed" as const) : ("left" as const);
  }, [t]);
  useEffect(() => {
    last.current = over;
    if (!over) return;
    askingApp()?.confirmOver?.(over.id);
    if (asked && !sent && asked.card === over.id) asked.done(ended());
  }, [over, asked, sent, ended]);
  useEffect(
    () =>
      lendDialog(async (card, view) => {
        const app = askingApp();
        if (app && canConfirm(view)) {
          const how = heard(await app.confirmStep!(card, vaultWord(view.tresor)));
          if (how === "over") return ended();
          if (how !== "other") return how as Outcome;
        }
        const shown = !app && canConfirm(view) ? await showStep(view, card) : null;
        return new Promise<Outcome>((resolve) =>
          setAsked({
            card,
            view,
            shown,
            done: (how) => {
              setAsked(null);
              resolve(how);
            },
          }),
        );
      }),
    [ended],
  );
  if (!asked) return null;
  const { card, view, shown, done } = asked;
  const step = shown ? stepOf(shown.details) : null;
  return (
    <ConfirmSheet
      open
      title={step?.kind === "destroy" ? t("Delete this for good?") : step ? t("Buy this?") : t("Confirm on another device")}
      onClose={() => done("left")}
      about={
        step ? (
          <>
            <p className="break-words text-[17px] font-semibold">{step.summary}</p>
            {step.command && !step.summary.includes(step.command) && <pre className="whitespace-pre-wrap break-words rounded-xl bg-surface-2 px-3 py-2 text-[12.5px]">{step.command}</pre>}
            {step.command_cut && <p>{t("This is not the whole command: it is longer than 8,000 characters, and only the beginning is shown.")}</p>}
            {step.kind !== "destroy" && <p>{step.amount ? t("Amount on the page: {amount}", { amount: step.amount }) : t("Puck could not read an amount. Look at the page before you confirm.")}</p>}
            {(step.service || step.target) && <p className="break-all">{t("Where: {place}", { place: [step.service, step.target].filter(Boolean).join(", ") })}</p>}
            {step.purpose && <p className="break-words text-muted">{t("You asked for: {text}", { text: step.purpose })}</p>}
            <p className="text-[12.5px] text-muted">{t("This counts for this one step only.")}</p>
          </>
        ) : (
          <p>{whereElse(view, t)}</p>
        )
      }
    >
      {shown && (
        <Prove
          view={view}
          shown={shown}
          again={() => showStep(view, card)}
          submit={async (now, proof) => {
            setSent(true);
            try {
              await confirmStep(view, card, now, proof);
              done("confirmed");
            } finally {
              setSent(false);
            }
          }}
        />
      )}
    </ConfirmSheet>
  );
}
