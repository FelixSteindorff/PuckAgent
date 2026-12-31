import { useCallback, useEffect, useId, useRef, useState } from "react";
import { announce } from "../announce";
import { askingApp, asVault, begin, canConfirm, change, confirmView, heard, makePasskey, mayPasskey, vaultWord, whereElse, whyNot, type ConfirmView, type Shown, type Wish } from "../confirm";
import { intlLocale, useT } from "../i18n";
import { canSeal } from "../sealed";
import { useStore } from "../store";
import { browserName, tresorInfo, type TresorInfo } from "../tresor";
import { ConfirmSheet, Prove } from "./ConfirmStep";
import { inputCls, secondaryBtn } from "./Form";

const small = "shrink-0 rounded-full bg-surface-2 px-3 py-1.5 text-[12.5px] font-medium";

interface Change {
  /** what is there to confirm it with */
  by: ConfirmView;
  wish: Wish;
  shown: Shown;
  more: Record<string, unknown>;
  about: string;
  said: string;
  done: (ok: boolean) => void;
}

/** The one place where Face ID, a passkey or a PIN for buying and deleting for good is set up. */
export function ConfirmSettings() {
  const t = useT();
  const { state } = useStore();
  const [view, setView] = useState<ConfirmView | null>(null);
  const [vault, setVault] = useState<TresorInfo | null>(null);
  const [asked, setAsked] = useState<Change | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const [hint, hint2, hint3] = [useId(), useId(), useId()];
  useEffect(() => {
    void confirmView().then(setView, () => setView(null)); // a server from before this has none
    void tresorInfo().then(setVault, () => setVault(null));
  }, [state.confirm.stamp]);

  /** Every change after the first takes a means that is there already. */
  const run = useCallback(
    async (now: ConfirmView, wish: Wish, about: string, said: string, make?: (shown: Shown) => Promise<Record<string, unknown>>): Promise<boolean> => {
      setBusy(true);
      setError("");
      try {
        const app = askingApp();
        if (app) {
          const how = heard(await app.confirmChange!(wish, vaultWord(now.tresor ?? (vault?.id ? { id: vault.id } : undefined))));
          if (how === "other") setError(t("This app cannot confirm that. Open Settings on another device."));
          if (how !== "changed") return false;
          setView(await confirmView());
          announce(said);
          return true;
        }
        const shown = await begin(now, wish);
        const more = make ? await make(shown) : {};
        const by = asVault(now, shown);
        if (!now.active && by !== now && !canConfirm(by)) {
          setError(whereElse(by, t));
          return false;
        }
        if (now.active || by !== now) return await new Promise<boolean>((done) => setAsked({ by, wish, shown, more, about, said, done }));
        setView(await change(now, wish, shown, more));
        announce(said);
        return true;
      } catch (e) {
        setError(whyNot(e, t));
        return false;
      } finally {
        setBusy(false);
      }
    },
    [t, vault],
  );
  if (!view) return null;

  const app = !!askingApp();
  const may = !view.active || canConfirm(view);
  const day = (at: number) => new Date(at * 1000).toLocaleDateString(intlLocale());
  const remove = (kind: "pin" | "passkeys" | "devices", id: string, name: string) => {
    const last = Number(view.pin) + view.passkeys.length + view.devices.length === 1;
    const about = last ? t("Remove {name}? Nothing is left then, and a yes in the app is enough again.", { name }) : t("Remove {name}?", { name });
    // the row and its button are gone afterwards
    void run(view, { what: "remove", kind, id }, about, t("Removed: {name}", { name })).then((ok) => ok && title.current?.focus());
  };
  const row = (kind: "pin" | "passkeys" | "devices", id: string, name: string, added?: number) => (
    <li key={kind + id} className="flex items-center justify-between gap-2">
      <span className="min-w-0 break-words">
        {name}
        {added ? `, ${t("since {when}", { when: day(added) })}` : ""}
      </span>
      {may && !view.tresor && (
        <button type="button" className={small} aria-disabled={busy || undefined} aria-label={t("Remove: {name}", { name })} onClick={() => !busy && remove(kind, id, name)}>
          {t("Remove")}
        </button>
      )}
    </li>
  );
  return (
    <section aria-labelledby="confirm-title" className="space-y-3 border-t border-border/70 pt-4 text-[13.5px]">
      <h3 id="confirm-title" ref={title} tabIndex={-1} className="text-[15px] font-medium outline-none">
        {t("Confirm buying and deleting")}
      </h3>
      <p>{t("Before Puck buys something or deletes something of yours for good, it can ask for Face ID, a passkey or a PIN and not only for a yes. Set up once, it holds on every device.")}</p>
      {view.damaged ? (
        <p role="alert">{whereElse(view, t)}</p>
      ) : (
        <>
          <p className="font-medium">{view.active ? t("On. Set up are:") : t("Off. A yes in the app is enough.")}</p>
          {view.active && (
            <ul className="space-y-1.5">
              {view.pin && row("pin", "", view.pin_locked ? t("PIN, blocked after five wrong tries") : t("PIN"))}
              {view.passkeys.map((p) => row("passkeys", p.id, t("Passkey: {name}", { name: `${p.name} (${p.host})` }), p.added))}
              {view.devices.map((d) => row("devices", d.id, t("App: {name}", { name: d.name }), d.added))}
            </ul>
          )}
          <div role="alert" className={error ? "rounded-2xl bg-rose-500/12 px-3 py-2 text-rose-700 dark:text-rose-300" : ""}>
            {error}
          </div>
          {!app && !canSeal() ? (
            <p>{t("This page came over http, so a PIN typed here could be read on the way. Set this up on the iPhone, in the Linux app or at the https address of your server.")}</p>
          ) : !may ? (
            <p>{whereElse(view, t)}</p>
          ) : view.tresor ? (
            <div className="space-y-1">
              <button
                type="button"
                aria-disabled={busy || undefined}
                aria-describedby={hint}
                className={secondaryBtn}
                onClick={() =>
                  !busy &&
                  void run(
                    view,
                    { what: "remove", kind: "tresor" },
                    t("No longer use the PIN and passkeys of the password vault for this? Nothing is left then, and a yes in the app is enough again."),
                    t("The password vault no longer confirms buying and deleting"),
                  ).then((ok) => ok && title.current?.focus())
                }
              >
                {t("No longer use the password vault for this")}
              </button>
              <p id={hint} className="text-[12.5px] text-muted">
                {t("These belong to the password vault. Change them under Connections, Passwords.")}
              </p>
            </div>
          ) : app ? (
            <div className="space-y-1">
              <button type="button" aria-disabled={busy || undefined} aria-describedby={hint} className={secondaryBtn} onClick={() => !busy && void run(view, { what: "pin" }, "", t("PIN set"))}>
                {view.pin ? t("Replace the PIN…") : t("Set a PIN…")}
              </button>
              <p id={hint} className="text-[12.5px] text-muted">
                {t("The app asks for it in a window of its own. A passkey can be added in a browser, Face ID on the iPhone.")}
              </p>
            </div>
          ) : (
            <>
              {mayPasskey() ? (
                <div className="space-y-1">
                  <button
                    type="button"
                    aria-disabled={busy || undefined}
                    aria-describedby={hint}
                    className={secondaryBtn}
                    onClick={() => !busy && void run(view, { what: "passkey", name: browserName() }, t("Add a passkey on this device?"), t("Passkey added"), makePasskey)}
                  >
                    {t("Add a passkey")}
                  </button>
                  <p id={hint} className="text-[12.5px] text-muted">
                    {t("With the fingerprint, face or PIN of this device, or with a security key. It works at this web address.")}
                  </p>
                </div>
              ) : (
                <p className="text-[12.5px] text-muted">{t("This browser or address offers no passkeys: they need a name such as puck.example.org or localhost. A PIN works.")}</p>
              )}
              <form
                className="space-y-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  const form = e.currentTarget;
                  const [pin, again] = ["pin", "pin2"].map((name) => String(new FormData(form).get(name) ?? ""));
                  if (busy) return;
                  if (pin !== again) return setError(t("The two PINs differ."));
                  void run(view, { what: "pin" }, view.pin ? t("Replace the PIN?") : t("Add a PIN?"), t("PIN set"), () => Promise.resolve({ pin })).then((ok) => ok && form.reset());
                }}
              >
                <label className="block space-y-1">
                  <span>{view.pin ? t("New PIN") : t("PIN")}</span>
                  <input name="pin" type="password" required maxLength={128} autoComplete="new-password" aria-describedby={hint2} className={inputCls} />
                </label>
                <p id={hint2} className="text-[12.5px] text-muted">
                  {t("At least six characters, letters allowed. Type it only here, never into the chat: Puck never asks for it there.")}
                </p>
                <label className="block space-y-1">
                  <span>{t("The PIN again")}</span>
                  <input name="pin2" type="password" required maxLength={128} autoComplete="new-password" className={inputCls} />
                </label>
                <button type="submit" aria-disabled={busy || undefined} className={secondaryBtn}>
                  {t("Save PIN")}
                </button>
              </form>
            </>
          )}
          {vault?.confirm && !view.tresor && may && (app || canSeal()) && (
            <div className="space-y-1">
              <button
                type="button"
                aria-disabled={busy || undefined}
                aria-describedby={hint3}
                className={secondaryBtn}
                onClick={() =>
                  !busy &&
                  void run(view, { what: "tresor" }, t("Use the PIN and passkeys of the password vault for buying and deleting too?"), t("The password vault now confirms buying and deleting")).then((ok) => ok && title.current?.focus())
                }
              >
                {t("Use the PIN and passkeys of the password vault")}
              </button>
              <p id={hint3} className="text-[12.5px] text-muted">
                {view.active ? t("One PIN for both, not two. What is set up here is removed.") : t("One PIN for both, not two.")}
              </p>
            </div>
          )}
          <p className="text-[12.5px] text-muted">{t("If everything is lost: run nanomuse confirm reset on the server and restart it.")}</p>
        </>
      )}
      <ConfirmSheet
        open={!!asked}
        title={t("Confirm the change")}
        about={
          <>
            <p className="text-[17px] font-semibold">{asked?.about}</p>
            <p>{asked?.by.active ? t("This takes one of the ways that are set up already.") : t("This takes the PIN or a passkey of the vault.")}</p>
          </>
        }
        onClose={() => {
          asked?.done(false);
          setAsked(null);
        }}
      >
        {asked && (
          <Prove
            view={asked.by}
            shown={asked.shown}
            submit={async (shown, proof) => {
              const next = await change(asked.by, asked.wish, shown, asked.more, proof);
              setAsked(null);
              setView(next);
              announce(asked.said);
              asked.done(true);
            }}
          />
        )}
      </ConfirmSheet>
    </section>
  );
}
