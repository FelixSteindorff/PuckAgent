import { ChevronDown, ChevronUp, ExternalLink, KeyRound, LogIn, Sparkles, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api";
import { getLocale, useT } from "../i18n";
import { useStore } from "../store";
import { coversLine, OWN_KEY_DOCS_URL, plans, presetFor, providerName, providersFor, regionOf } from "../providers";
import { ownKeyLine, ownKeyWay } from "../region";
import type { CloudMe, Guidance } from "../types";
import { cx } from "../util";
import { ChatGptSignIn } from "./ChatGptSignIn";
import { primaryBtn, secondaryBtn } from "./Form";

/**
 * What the relay says beside a `429 allowance_exhausted` (and what `/v1/me.spend` carries):
 * what is left of the limit and where the ways on lead. Every field is optional so a card can be
 * drawn from an older relay's reply too; `guidance` (relay 0.21) carries the relay's own
 * list of providers for the region, used when present, else the bundled catalogue.
 */
export interface AllowanceInfo {
  left?: number | null;
  grant?: number;
  own_key_docs?: string;
  guidance?: Guidance;
}

/**
 * How much of the operator's limit the account has used, in percent; null when the operator
 * set none. The relay counts in money because its prices are; a person is only shown the share.
 */
export function limitUsed(spend: CloudMe["spend"]): number | null {
  const grant = spend.grant ?? spend.daily_cap ?? 0;
  if (spend.unlimited || grant <= 0) return null;
  const spent = spend.grant !== undefined ? spend.total : spend.today;
  return Math.max(0, Math.min(100, Math.round((spent / grant) * 100)));
}

/** A refusal in today's words. Chats from before build 26 keep the sentences of that time. */
export function limitText(text: string): string {
  if (!/free allowance/i.test(text)) return text;
  if (/^Today/.test(text)) return "Today's share of this account's usage limit is used up; it comes back tomorrow. Your own model key under Connections keeps you going now.";
  if (/paused/.test(text)) return "The operator of this server has paused its models for now; your limit is not used up. Your own model key under Connections keeps you going; your sign-in and your devices stay as they are.";
  return "The usage limit the operator of this server set for your account is reached. They can raise it, or you add your own model key under Connections; your sign-in and your devices keep working either way.";
}

export const OWN_KEY_DOCS = OWN_KEY_DOCS_URL;
/** The preset the page Models opens with when someone comes here for their own key. */
const PRESET_HINT = "nm.connections.preset";

/**
 * Send the person to Models with the region's own-key provider preselected (contract
 * C5): Alibaba Cloud Bailian on the mainland, OpenRouter elsewhere.
 */
export function openOwnKeySetup(setTab: (tab: "models") => void, preset: string = ownKeyWay().preset): void {
  try {
    sessionStorage.setItem(PRESET_HINT, preset);
  } catch {
    /* private mode: the page still opens, on the current preset */
  }
  setTab("models");
}

/** The preset a card asked Models (or the first setup) to open with, once. */
export function takePresetHint(): string | null {
  try {
    const v = sessionStorage.getItem(PRESET_HINT);
    if (v) sessionStorage.removeItem(PRESET_HINT);
    return v;
  } catch {
    return null;
  }
}

/**
 * The ways on when the operator's limit is (nearly) reached (contracts C5 and C11): one's own
 * model key (Alibaba Cloud Bailian first on the mainland — free quota for new accounts,
 * one key for chat, the hands, pictures and clips; OpenRouter first elsewhere, since
 * Bailian only signs up mainland accounts; the rest of the catalogue folded under "more",
 * each with what its key covers), or a plan one already pays for (ChatGPT here, through the
 * runtime; Claude and Kimi on the phones). Sign-in and the devices keep working whichever is
 * chosen: the limit only gates the model.
 */
export function AllowanceWays({
  info,
  exhausted,
  used,
  compact,
}: {
  info: AllowanceInfo;
  /** true = the limit is reached (the card leads with that); false = the 80 % heads-up */
  exhausted: boolean;
  /** how much of the limit is used, in percent, for the heads-up */
  used?: number;
  /** inside the chat, under the line that says what happened: the ways alone */
  compact?: boolean;
  /** kept for the callers of 0.5 (nothing on the card changes the account any more) */
  onChanged?: () => void;
}) {
  const t = useT();
  const { setTab, state } = useStore();
  const account = state.hub?.account;
  const way = ownKeyWay(account);
  const region = regionOf(account);
  const locale = getLocale();
  const docs = info.own_key_docs || info.guidance?.docs || OWN_KEY_DOCS;
  const [more, setMore] = useState(false);
  const [signIn, setSignIn] = useState(false);
  // the other providers with a key: the relay's list for the region when it sent one, else the catalogue's
  const others = (info.guidance?.providers ?? providersFor(region)).filter((p) => p.id !== way.id).map((p) => ({
    id: p.id,
    name: providerName(p, locale),
    keyUrl: p.key_url,
    covers: "covers" in p ? p.covers : p.capabilities,
  }));
  const planNames = plans().map((p) => p.name);

  const lead = exhausted
    ? t("The usage limit of your account is reached.")
    : t("{n}% of your usage limit is used.", { n: used ?? 80 });

  return (
    <div className={cx("space-y-2.5", !compact && "pt-1")}>
      {/* in the chat the line above the card has said it */}
      {!compact && <div>
        <div className="text-[15px] font-semibold">{lead}</div>
        <div className="mt-0.5 text-[12.5px] text-muted">{t("The operator of this server can raise it. You can also use your own model access. Sign-in and your devices keep working either way.")}</div>
      </div>}

      <Way icon={<KeyRound size={16} />} tone="bg-accent/12 text-accent" title={t("Use your own model key")}>
        <p className="text-[12.5px] text-muted">{ownKeyLine(t, account)}</p>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => openOwnKeySetup(setTab, way.preset)} className={cx(primaryBtn, "inline-flex items-center gap-1.5 py-2")}>
            <KeyRound size={14} /> {t("Set it up")}
          </button>
          <a href={way.keyUrl} target="_blank" rel="noopener noreferrer" className={cx(secondaryBtn, "inline-flex items-center gap-1.5")}>
            <ExternalLink size={14} /> {t("Get a key from {vendor}", { vendor: way.label })}
          </a>
          <a href={docs} target="_blank" rel="noopener noreferrer" className={cx(secondaryBtn, "inline-flex items-center gap-1.5")}>
            <ExternalLink size={14} /> {t("Step-by-step guide")}
          </a>
        </div>
        {others.length > 0 && (
          <div>
            <button type="button" onClick={() => setMore(!more)} className="inline-flex items-center gap-1 text-[12px] text-muted">
              {more ? <ChevronUp size={13} /> : <ChevronDown size={13} />} {t("Other providers and what each key covers")}
            </button>
            {more && (
              <ul className="mt-1.5 space-y-1 text-[12.5px]">
                {others.map((p) => (
                  <li key={p.id} className="flex flex-wrap items-baseline justify-between gap-x-3">
                    <span>
                      <span className="font-medium">{p.name}</span> <span className="text-muted">· {coversLine(t, p.covers)}</span>
                    </span>
                    <span className="flex gap-2">
                      <button type="button" onClick={() => openOwnKeySetup(setTab, presetFor(p.id))} className="text-accent">
                        {t("Set it up")}
                      </button>
                      <a href={p.keyUrl} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-0.5 text-accent">
                        {t("Get a key")} <ExternalLink size={11} />
                      </a>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </Way>

      <Way icon={<LogIn size={16} />} tone="bg-emerald-500/12 text-emerald-600 dark:text-emerald-300" title={t("Sign in with a plan you already pay for")}>
        <p className="text-[12.5px] text-muted">
          {t("{plans}: the plan's models answer here, no key to make. ChatGPT works on every device, the others on the phones. A ChatGPT sign-in covers chat and the hands; pictures and clips still want a key.", { plans: planNames.join(t(", ")) })}
        </p>
        {signIn ? (
          <ChatGptSignIn compact onChanged={() => setSignIn(false)} />
        ) : (
          <button type="button" onClick={() => setSignIn(true)} className={cx(secondaryBtn, "inline-flex items-center gap-1.5")}>
            <LogIn size={14} /> {t("Sign in with ChatGPT")}
          </button>
        )}
      </Way>

    </div>
  );
}

function Way({ icon, tone, title, children }: { icon: ReactNode; tone: string; title: string; children: ReactNode }) {
  return (
    <div className="flex gap-3 rounded-2xl bg-surface-2/60 p-3">
      <span className={cx("flex h-8 w-8 shrink-0 items-center justify-center rounded-xl", tone)}>{icon}</span>
      <div className="min-w-0 flex-1 space-y-2">
        <div className="text-[13px] font-medium leading-snug">{title}</div>
        {children}
      </div>
    </div>
  );
}

/** The limit the heads-up was last shown for: the strip comes back only once it was raised. */
const WARNED_KEY = "nm.cloud.warned_grant";

/**
 * The 80 % heads-up, once: after a turn finishes on the account's model, ask the runtime for
 * the account and, when the relay says `warn` (from 80 %) and the strip has
 * not been shown for this limit yet, show one dismissible line above the composer that
 * leads to the account page. Never a modal; nothing while the limit is reached (the card in the
 * chat says that) or without limit.
 */
export function AllowanceHeadsUp() {
  const t = useT();
  const { state, setTab } = useStore();
  const [info, setInfo] = useState<{ grant: number; used: number } | null>(null);
  const lastCheck = useRef(0);
  const account = state.hub?.account;
  const eligible = !!account?.signed_in && !!account.is_model;
  const finishedAt = state.finishedAt;

  useEffect(() => {
    if (!eligible || !finishedAt || info) return;
    if (Date.now() - lastCheck.current < 60_000) return;
    lastCheck.current = Date.now();
    let cancelled = false;
    api
      .cloudMe()
      .then((me) => {
        if (cancelled) return;
        const s = me.spend;
        const grant = s.grant ?? s.allowance_cny ?? 0;
        const left = s.left ?? null;
        if (s.unlimited || !s.warn || left === null || left <= 0) return;
        let warnedFor: string | null = null;
        try {
          warnedFor = localStorage.getItem(WARNED_KEY);
        } catch {
          /* private mode: show it; it will show again next load */
        }
        if (warnedFor === String(grant)) return;
        setInfo({ grant, used: limitUsed(s) ?? 80 });
      })
      .catch(() => {
        /* offline or signed out meanwhile: no strip */
      });
    return () => {
      cancelled = true;
    };
  }, [eligible, finishedAt, info]);

  if (!info) return null;
  const dismiss = () => {
    try {
      localStorage.setItem(WARNED_KEY, String(info.grant));
    } catch {
      /* ignore */
    }
    setInfo(null);
  };
  return (
    <div className="rise mx-3 mb-1.5 flex items-start gap-2 rounded-2xl bg-amber-500/12 px-3 py-2 text-[12.5px] leading-snug text-amber-800 dark:text-amber-200">
      <Sparkles size={14} className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1">
        {t("{n}% of your usage limit is used.", { n: info.used })}{" "}
        {t("The operator of this server can raise it, or you bring your own key.")}{" "}
        <button
          type="button"
          onClick={() => {
            dismiss();
            setTab("account");
          }}
          className="font-semibold underline decoration-dotted underline-offset-2"
        >
          {t("See the ways")}
        </button>
      </div>
      <button type="button" onClick={dismiss} aria-label={t("Dismiss")} className="shrink-0 rounded-full p-0.5 opacity-70 hover:opacity-100">
        <X size={14} />
      </button>
    </div>
  );
}
