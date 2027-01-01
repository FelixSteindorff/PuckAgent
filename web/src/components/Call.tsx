import { Mic, MicOff, Phone, PhoneOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { ConfirmError, confirmByHand, whyNot } from "../confirm";
import { getLocale, useT } from "../i18n";
import { useStore } from "../store";
import { cx } from "../util";
import { calling, cannotCall, useCall } from "../voice/calling";
import { MuseRoundButton } from "./MuseHeader";
import { focusLost } from "./useLayer";

/* A call with Puck (docs/voice.md, section 7). The button in the chat calls and hangs up and
 * keeps its place and the focus; sounds say what happens, because a screen reader's voice would
 * go into the open microphone. The bar is on every page of the app while the call is on. */

/** Whether this server can make calls; asked again when what is chosen under Models changes. */
function useCallsOn(): boolean {
  const { state } = useStore();
  const [on, setOn] = useState(false);
  const voice = state.settings?.voice;
  const possible = !!voice?.listen && !!voice.speak && !cannotCall();
  useEffect(() => {
    if (!possible || !state.connected) return;
    let here = true;
    api.calls().then(
      (calls) => here && setOn(calls.on),
      () => undefined,
    );
    return () => void (here = false);
  }, [possible, state.connected]);
  return on && possible;
}

/** Alt and a key, from anywhere on the page. */
function onAlt(keys: Record<string, () => unknown>): () => void {
  const key = (e: KeyboardEvent) => {
    if (!keys[e.code] || !e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    if (!e.repeat) keys[e.code]();
  };
  window.addEventListener("keydown", key, true);
  return () => window.removeEventListener("keydown", key, true);
}

export function CallButton({ thread }: { thread: string }) {
  const t = useT();
  const possible = useCallsOn();
  const on = useCall().phase !== "idle";
  const shown = possible || on;
  useEffect(() => {
    if (!shown || on) return; // during a call the keys are the bar's
    return onAlt({ KeyP: () => !document.querySelector('[aria-modal="true"]') && void calling.start(thread, getLocale()) });
  }, [shown, on, thread]);
  if (!shown) return null;
  return (
    <MuseRoundButton
      label={on ? t("Hang up") : t("Call Puck")}
      shortcut="Alt+P"
      onClick={() => (on ? calling.hangUp() : void calling.start(thread, getLocale()))}
      className={cx(on && "!bg-rose-600 !text-white")}
    >
      {on ? <PhoneOff size={20} /> : <Phone size={20} />}
    </MuseRoundButton>
  );
}

export function CallBar() {
  const t = useT();
  const { state, toast } = useStore();
  const { phase, doing, muted, ready, proof, confirming } = useCall();
  const yes = useRef<HTMLButtonElement>(null);
  /** where the focus was before the question took it */
  const from = useRef<HTMLElement | null>(null);
  const card = (ready ?? proof)?.card;
  useEffect(() => {
    const button = yes.current;
    if (!card || !button) return;
    from.current = document.activeElement as HTMLElement | null;
    button.focus();
    return () => {
      if (document.activeElement === button || document.activeElement === document.body) from.current?.focus();
    };
  }, [card]);
  const confirm = () =>
    void calling
      .confirm(async (step) => {
        if ((await confirmByHand(step)) === "plain") await api.decide(step, true);
      })
      .catch((e: Error) => toast(e instanceof ConfirmError ? whyNot(e, t) : e.message || t("Could not send decision")))
      .finally(() => {
        // the button is gone by now when it was confirmed, and with it the place to go back to
        setTimeout(() => focusLost() && from.current?.focus(), 100);
      });
  const said = !!proof?.yes && !confirming;
  const open = useRef(confirm);
  useEffect(() => void (open.current = confirm));
  useEffect(() => {
    if (said) open.current();
  }, [said]);
  useEffect(() => {
    if (phase !== "idle") return onAlt({ KeyP: calling.hangUp, KeyM: () => calling.toggleMuted() });
  }, [phase]);
  if (phase === "idle") return null;
  const name = state.profile?.name ?? "Puck";
  const words =
    phase === "opening" ? t("Calling…") : phase === "away" ? t("Connection lost, trying again…") : doing === "thinking" ? t("{name} is thinking", { name }) : muted || confirming ? t("The microphone is off") : doing === "listening" ? t("{name} is listening", { name }) : t("On a call with {name}", { name });
  const button = "flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 text-[13px]";
  return (
    <section aria-label={t("Call")} className="flex flex-wrap items-center gap-2 border-b border-border bg-surface px-3 py-2">
      <span className="flex min-w-0 flex-1 items-center gap-2 text-[13.5px]">
        <span aria-hidden className={cx("h-2.5 w-2.5 shrink-0 rounded-full", phase === "on" && !muted && !confirming ? "bg-rose-600" : "bg-muted")} />
        <span className="truncate">{words}</span>
      </span>
      {(ready || proof) && (
        <button
          ref={yes}
          type="button"
          className={cx(button, "bg-ink font-medium text-ink-fg")}
          onClick={() => {
            if (ready) calling.yes().catch((e: Error) => toast(e.message));
            else confirm();
          }}
        >
          {t("Yes, do it")}
        </button>
      )}
      <button type="button" aria-pressed={muted} aria-keyshortcuts="Alt+M" title={`${t("Mute")} (Alt+M)`} onClick={() => calling.toggleMuted()} className={cx(button, muted ? "bg-fg/15" : "bg-surface-2 hover:bg-border/60")}>
        {muted ? <MicOff size={15} aria-hidden /> : <Mic size={15} aria-hidden />} {t("Mute")}
      </button>
      {state.tab !== "chat" && (
        <button type="button" aria-keyshortcuts="Alt+P" onClick={calling.hangUp} className={cx(button, "bg-rose-600 text-white")}>
          <PhoneOff size={15} aria-hidden /> {t("Hang up")}
        </button>
      )}
    </section>
  );
}
