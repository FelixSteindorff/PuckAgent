import { Eye, Loader2 } from "lucide-react";
import { useState } from "react";
import { captchaApi, captchaWords, type CaptchaHere, type CaptchaResult } from "../browser-captcha";
import { useT } from "../i18n";
import { useStore } from "../store";
import { Card, Toggle } from "./Form";

/** The switch under Connections. Off unless somebody turns it on. */
export function CaptchaHelpCard({ on, onChange }: { on: boolean; onChange: () => void }) {
  const t = useT();
  const { state, toast } = useStore();
  const name = state.profile?.name ?? "Puck";
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const flip = async (value: boolean) => {
    if (busy) return; // not disabled meanwhile: that would take the focus away
    setBusy(true);
    try {
      await captchaApi.allow(true, value);
      onChange();
    } catch (e) {
      toast(t((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card
      icon={<Eye size={19} />}
      title={t("Help with captchas")}
      summary={t("For people who cannot see them")}
      status={{ text: on ? t("On") : t("Off"), tone: on ? "ok" : "off" }}
      open={open}
      onToggle={() => setOpen(!open)}
    >
      <div className="space-y-2">
        <Toggle label={t("{name} solves a captcha when I ask for it", { name })} checked={on} onChange={(v) => void flip(v)} />
        <p className="text-[12.5px] text-muted">
          {t("Only when you ask for it in the chat or press the button while you have the page, never in routines or in the background. At most three tries, then the page is yours. The model you chat with gets a picture of the captcha alone.")}
        </p>
        <p className="text-[12.5px] text-muted">{t("Some sites and captcha providers forbid this in their terms. They can turn the browser or your account away.")}</p>
      </div>
    </Card>
  );
}

/**
 * The button beside the page while a captcha stands on it, and how it went. The words stay on
 * the screen until the next try, so they can be read again.
 */
export function CaptchaButton({ thread, here, className, onStart, onDone }: { thread: string; here: CaptchaHere | null; className: string; onStart: (words: string) => void; onDone: (words: string) => void }) {
  const t = useT();
  const name = useStore().state.profile?.name ?? "Puck";
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CaptchaResult | null>(null);
  if (!here && !result && !busy) return null;
  const words = result ? captchaWords(result).map((w) => t(w, { name })) : [];
  const solve = async () => {
    if (busy) return;
    setBusy(true);
    setResult(null);
    onStart(t("{name} looks at the captcha. This can take a minute or two.", { name }));
    try {
      const next = await captchaApi.solve(thread);
      setResult(next);
      onDone(captchaWords(next).map((w) => t(w, { name })).join(" "));
    } catch (e) {
      onDone(t((e as Error).message));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mt-3 space-y-2">
      {/* it stays after a solved one: the focus is on it */}
      <button type="button" className={className} onClick={() => void solve()} aria-disabled={busy || undefined}>
        {busy ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Eye size={14} aria-hidden />} {busy ? t("Looking at the captcha…") : t("Solve the captcha for me")}
      </button>
      {words.length > 0 && <p className="text-[13.5px]">{words.join(" ")}</p>}
      {result?.picture && (
        <p className="whitespace-pre-line text-[13.5px]">
          <strong>{t("What the picture shows:")}</strong> {result.picture}
        </p>
      )}
    </div>
  );
}
