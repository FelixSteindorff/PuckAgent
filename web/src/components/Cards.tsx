import {
  AlertTriangle,
  Ban,
  Bell,
  Bot,
  Brain,
  CalendarDays,
  Check,
  ChevronDown,
  ChevronRight,
  CloudSun,
  Code2,
  ExternalLink,
  FileText,
  Globe,
  Hand,
  Loader2,
  Mail,
  MessageCircleQuestion,
  Monitor,
  MonitorSmartphone,
  MousePointerClick,
  Search,
  Send,
  ShieldAlert,
  Smartphone,
  Square,
  Target,
  Terminal,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, fileUrl, frameUrl } from "../api";
import type { AllowInternet } from "../allow-internet";
import { AllowanceWays, limitText } from "./AllowanceWays";
import { localLabel, localReason, t, useT } from "../i18n";
import { useStore } from "../store";
import type {
  ApprovalEvent,
  ArtifactEvent,
  BrowserEvent,
  HandsEvent,
  HoldEvent,
  NoticeEvent,
  QuestionEvent,
  RiskLevel,
  ToolEvent,
} from "../types";
import { WHOLE_CARD, cx, documentName, fileKind, timeShort } from "../util";
import { useCardFocus } from "./useCardFocus";

// ------------------------------------------------------------------ helpers
export function toolIcon(tool: string, size = 15): ReactNode {
  switch (tool) {
    case "web_search":
      return <Search size={size} />;
    case "web_fetch":
    case "browser":
      return <Globe size={size} />;
    case "weather":
      return <CloudSun size={size} />;
    case "files":
      return <FileText size={size} />;
    case "shell":
      return <Terminal size={size} />;
    case "python_execute":
      return <Code2 size={size} />;
    case "read_emails":
    case "send_email":
      return <Mail size={size} />;
    case "goals":
      return <Target size={size} />;
    case "remember":
    case "recall":
    case "forget":
      return <Brain size={size} />;
    case "ask_user":
      return <MessageCircleQuestion size={size} />;
    // the other devices (docs/every-device.md)
    case "devices":
      return <MonitorSmartphone size={size} />;
    case "device_shell":
      return <Terminal size={size} />;
    case "device_files":
    case "device_get":
    case "device_put":
      return <FileText size={size} />;
    case "device_open":
      return <ExternalLink size={size} />;
    case "device_screen":
      return <Monitor size={size} />;
    case "device_notify":
      return <Bell size={size} />;
    case "delegate":
      return <Send size={size} />;
    // this computer's screen, and the phone's
    case "computer_screen":
      return <Monitor size={size} />;
    case "computer_act":
      return <MousePointerClick size={size} />;
    case "computer_task":
    case "computer_app":
      return <Hand size={size} />;
    case "phone_data":
    case "phone_screen":
    case "phone_act":
    case "phone_task":
      return <Smartphone size={size} />;
    default:
      return <Bot size={size} />;
  }
}

/** "on Pixel 8" — the small pill that marks a step or a request that ran on another device. */
export function DevicePill({ device, className }: { device: string; className?: string }) {
  const t = useT();
  return (
    <span className={cx("inline-flex max-w-full items-center gap-1 rounded-full bg-accent/12 px-2 py-0.5 text-[11px] font-medium text-accent", className)}>
      <MonitorSmartphone size={11} className="shrink-0" /> <span className="truncate">{t("on {device}", { device })}</span>
    </span>
  );
}

const RISK_STYLE: Record<RiskLevel, string> = {
  safe: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
  moderate: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
  sensitive: "bg-rose-500/15 text-rose-700 dark:text-rose-300",
};

export function RiskBadge({ risk }: { risk: RiskLevel }) {
  return (
    <span className={cx("px-2 py-0.5 rounded-full text-[11px] font-semibold uppercase tracking-wide", RISK_STYLE[risk])}>
      {t(risk)}
    </span>
  );
}

/** A mail with every word of it and everything else the call has, in place of the arguments, which are cut. */
function MailDetails({ mail }: { mail: NonNullable<ApprovalEvent["mail"]> }) {
  const t = useT();
  const all = (names: string[]) => names.join(", ");
  const rows: [string, string][] = [
    [t("Recipients"), all(mail.to) || t("Puck cannot tell who gets it.")],
    [t("Copy to"), all(mail.cc)],
    [t("Hidden copy to"), all(mail.bcc)],
    [t("Before this"), mail.before ? t("An answer to an earlier mail.") : ""],
    [t("From"), mail.sender],
    [t("Account"), mail.account],
    [t("Answers go to"), mail.answers],
    [t("Subject line"), mail.subject],
    [t("Attachments"), mail.attached.join("\n")],
    [t("Added by the service"), mail.adds ? t("Something of its own, such as the mail it forwards.") : ""],
    ...Object.entries(mail.rest).map(([name, value]): [string, string] => [t("Further detail: {name}", { name }), value]),
    [t("Text of the mail"), mail.text || t("The mail has no text.")],
  ];
  return <Details rows={rows.filter(([, value]) => value)} />;
}

/** The same for a message by a messenger. */
function MessageDetails({ message }: { message: NonNullable<ApprovalEvent["message"]> }) {
  const t = useT();
  const rows: [string, string][] = [
    [t("Recipients"), message.to.join(", ") || t("Puck cannot tell who gets it.")],
    [t("Messenger"), message.via],
    [t("Service"), message.service],
    [t("Before this"), message.again ? t("It may have gone out before, and would then arrive twice.") : ""],
    [t("Added by the service"), message.adds ? t("Something of its own, such as the message it forwards.") : ""],
    ...Object.entries(message.rest).map(([name, value]): [string, string] => [t("Further detail: {name}", { name }), value]),
    [t("Text of the message"), message.text],
  ];
  return <Details rows={rows.filter(([, value]) => value)} />;
}

function ArgsList({ args }: { args: Record<string, unknown> }) {
  const entries = Object.entries(args ?? {}).filter(([, v]) => v !== undefined && v !== null && v !== "");
  return <Details rows={entries.map(([k, v]) => [k, String(v)])} />;
}

function Details({ rows }: { rows: [string, string][] }) {
  if (!rows.length) return null;
  return (
    <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[13px]">
      {rows.map(([name, value], i) => (
        <div key={i} className="contents">
          <dt className="max-w-[9rem] break-words text-muted">{name}</dt>
          <dd className="min-w-0 break-words whitespace-pre-wrap font-mono text-[12.5px] leading-snug">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

// ------------------------------------------------------------------ tool activity chip
const STEP_STATE: Record<ToolEvent["status"], string> = { running: "Running now", ok: "Done", blocked: "Refused", error: "Did not work" };

export function ToolChip({ event }: { event: ToolEvent }) {
  const [open, setOpen] = useState(false);
  const t = useT();
  const icon =
    event.status === "running" ? (
      <Loader2 size={14} className="animate-spin text-accent" />
    ) : event.status === "ok" ? (
      <Check size={14} className="text-emerald-500" />
    ) : event.status === "blocked" ? (
      <Ban size={14} className="text-rose-500" />
    ) : (
      <X size={14} className="text-rose-500" />
    );
  return (
    <div className="rise flex justify-start pr-8">
      <div className="max-w-full rounded-2xl bg-surface-2/80 border border-border/60 text-[13px] text-muted hover:text-fg transition">
        <button type="button" onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex w-full items-center gap-2 px-3 py-1.5 text-left">
          <span className="text-muted">{toolIcon(event.tool)}</span>
          <span className="truncate flex-1">{event.title || event.summary || event.tool}</span>
          {event.device && <DevicePill device={event.device} />}
          {icon}
          <span className="sr-only">{t(STEP_STATE[event.status])}</span>
          {event.output ? open ? <ChevronDown size={13} /> : <ChevronRight size={13} /> : null}
        </button>
        {/* beside the button, not in it: inside, all of this would be the button's name */}
        {open && (
          <div className="px-3 pb-1.5 text-fg">
            <ArgsList args={event.args} />
            {event.output && (
              <pre className="mt-2 max-h-52 overflow-auto whitespace-pre-wrap break-words rounded-xl bg-bg p-2 text-[12px] leading-snug">
                {event.output}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ approval card
/** What a permission is for, in words: "git commands", "email to alice@…", "example.com". */
export function grantSubject(tool: string, target?: string | null, args?: Record<string, unknown>): string {
  if (!target) return tool.replace(/_/g, " ");
  switch (tool) {
    case "shell":
      return t("{what} commands", { what: target.split(",").join(", ") });
    case "send_email":
      return t("email to {who}", { who: target.split(",").join(", ") });
    case "remote_control":
      // another device operating this computer: the grant is bound to the device's id;
      // the card knows its name
      return t("the device {name}", { name: typeof args?.device === "string" && args.device ? args.device : target });
    case "computer_app":
      // the hands in one application ("Let <Muse> use <App>?"): bound to the bundle id or
      // name; the card knows the name as the menu bar shows it
      return t("the hands in {app}", { app: typeof args?.name === "string" && args.name ? args.name : target });
    default:
      return target;
  }
}

export function ApprovalCard({
  event,
  name = "Puck",
  onDecide,
}: {
  event: ApprovalEvent;
  name?: string;
  onDecide: (approved: boolean, reason?: string) => void | Promise<void>;
}) {
  const [showArgs, setShowArgs] = useState(false);
  const [overflows, setOverflows] = useState(false);
  // one decision at a time: the buttons go quiet until the runtime has answered (or the call failed),
  // so a second tap while the first is in flight cannot approve twice or approve and then deny
  const [deciding, setDeciding] = useState(false);
  const [reasonOpen, setReasonOpen] = useState(false);
  const [reason, setReason] = useState("");
  const decide = (approved: boolean) => {
    if (deciding) return;
    setDeciding(true);
    void Promise.resolve(onDecide(approved, approved ? undefined : reason.trim())).finally(() => setDeciding(false));
  };
  const cardRef = useRef<HTMLDivElement>(null);
  const settledRef = useCardFocus(cardRef, event.status === "pending", deciding, reasonOpen);
  const previewRef = useRef<HTMLDivElement>(null);
  const t = useT();
  const pending = event.status === "pending";
  const sensitive = event.risk === "sensitive";
  // "at example.com" for the web, "to alice@…" for mail; a program name (shell) is in the summary already
  const host = event.egress_target || (["web_fetch", "browser", "web_search"].includes(event.tool) ? event.target : null);
  const recipient = event.tool === "send_email" ? event.target : null;
  const hasArgs = !!event.mail || !!event.message || Object.values(event.args ?? {}).some((v) => v !== undefined && v !== null && v !== "");
  // The preview shows the first lines, as on the phone; the rest unfolds on request.
  useEffect(() => {
    const el = previewRef.current;
    if (el && !showArgs) setOverflows(el.scrollHeight > el.clientHeight + 2);
  }, [event.args, event.mail, event.message, showArgs]);
  // Expanding the card near the bottom of the chat must not hide the new buttons under the tab bar.
  useEffect(() => {
    if (showArgs || reasonOpen) cardRef.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [showArgs, reasonOpen]);
  return (
    <div className="rise flex justify-start" ref={cardRef}>
      <div
        className={cx(
          "w-full max-w-[600px] overflow-hidden rounded-[22px] bg-surface shadow-[0_2px_12px_rgba(0,0,0,0.12)] dark:border dark:border-border dark:shadow-none",
          pending && sensitive && "border border-rose-400/60 dark:border-rose-400/60",
        )}
      >
        <div className="flex items-start gap-3 px-4 pt-4 pb-2">
          <div className={cx("flex h-10 w-10 shrink-0 items-center justify-center rounded-full", sensitive ? "bg-rose-500/12 text-rose-500" : "bg-surface-2 text-fg")}>
            {sensitive ? <ShieldAlert size={22} /> : toolIcon(event.tool, 22)}
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5 text-[12.5px] font-medium text-muted">
              <span>{event.remote ? t("{name} on {device} wants to", { name, device: event.remote.name }) : t("{name} wants to", { name })}</span>
              {event.remote && <DevicePill device={event.remote.name} />}
            </div>
            <div className="mt-0.5 break-words text-[17px] font-semibold leading-[22px]">{event.summary}</div>
            {host ? (
              <div className="mt-1 flex items-start gap-1 text-[13px] text-muted">
                <Globe size={12} className="mt-1 shrink-0" /> <span className="min-w-0 wrap-anywhere">{t("at {host}", { host })}</span>
              </div>
            ) : recipient ? (
              <div className="mt-1 flex items-center gap-1 text-[13px] text-muted">
                <Mail size={12} /> <span className="truncate">{t("to {recipient}", { recipient })}</span>
              </div>
            ) : null}
            {event.purpose && <div className="mt-1.5 break-words text-[13px] leading-snug text-muted line-clamp-2">{localLabel(event.purpose)}</div>}
            {sensitive && (
              <div className="mt-1.5">
                <RiskBadge risk={event.risk} />
              </div>
            )}
          </div>
        </div>
        {event.warnings?.length > 0 && (
          <div className="space-y-1 px-4 pb-2">
            {event.warnings.map((w) => (
              <div key={w} className="flex items-start gap-1.5 text-[12.5px] text-rose-600 dark:text-rose-300">
                <AlertTriangle size={13} className="mt-0.5 shrink-0" /> <span>{localReason(w)}</span>
              </div>
            ))}
          </div>
        )}
        {/* the preview, as on the phone: a grey box with exactly what will run, the first lines */}
        {(hasArgs || event.reasons?.length > 0) && (
          <div className="px-4 pb-2">
            <div className="rounded-xl bg-surface-2 px-3 py-2.5">
              <div className="text-[11px] font-medium text-muted">{t("Exactly what will run")}</div>
              <div ref={previewRef} className={cx("-mt-1", !showArgs && "max-h-40 overflow-hidden")}>
                {event.mail ? <MailDetails mail={event.mail} /> : event.message ? <MessageDetails message={event.message} /> : <ArgsList args={event.args} />}
                {event.reasons?.length > 0 && (
                  <div className="mt-1.5 text-[12px] text-muted">{t("Why it asks: {reasons}", { reasons: event.reasons.map(localReason).join(" · ") })}</div>
                )}
              </div>
              {(overflows || showArgs) && (
                <button type="button" className="mt-1 flex items-center gap-1 text-[12.5px] text-accent" onClick={() => setShowArgs((s) => !s)}>
                  {showArgs ? <ChevronDown size={13} /> : <ChevronRight size={13} />} {showArgs ? t("Fewer options") : t("Show all")}
                </button>
              )}
            </div>
          </div>
        )}
        {pending ? (
          <div data-answers tabIndex={-1} className="outline-none flex flex-col gap-2 px-4 pb-4 pt-2">
            <button
              type="button"
              onClick={() => decide(true)}
              disabled={deciding}
              className="h-[46px] w-full rounded-full bg-accent text-[15px] font-semibold text-accent-fg transition active:scale-[0.98] disabled:opacity-60"
            >
              {t("Yes")}
            </button>
            {reasonOpen && (
              <textarea
                autoFocus
                aria-label={t("Reason for declining (optional)")}
                placeholder={t("Reason for declining (optional)")}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                maxLength={400}
                rows={2}
                disabled={deciding}
                className="w-full resize-y rounded-xl border border-border bg-surface px-3 py-2 text-sm"
              />
            )}
            <button
              type="button"
              onClick={() => decide(false)}
              disabled={deciding}
              className="h-11 w-full rounded-full bg-surface-2 text-[15px] font-medium transition active:scale-[0.98] disabled:opacity-60"
            >
              {t("No")}
            </button>
            {!reasonOpen && (
              <button type="button" className="self-center text-[12.5px] text-muted" onClick={() => setReasonOpen(true)}>
                {t("Add a reason for declining")}
              </button>
            )}
            <p className="text-center text-[12px] text-muted">
              {event.covers === "task" ? t("A yes holds for this task and this kind of step.") : t("A yes counts for this one step.")}
            </p>
          </div>
        ) : (
          <div
            ref={settledRef}
            tabIndex={-1}
            className={cx(
              "outline-none flex items-center gap-1.5 border-t border-border px-4 py-2.5 text-[13px] font-medium",
              event.status === "approved" ? "text-emerald-600 dark:text-emerald-300" : "text-muted",
            )}
          >
            {event.status === "approved" ? <Check size={15} /> : <X size={15} />}
            {event.status === "approved"
              ? `${t("Approved")}${event.confirmed ? ` · ${t("with a passkey, PIN or Face ID")}` : ""}${event.covers === "task" ? ` · ${t("for this task")}` : ""}`
              : event.status === "denied"
                ? t("Denied")
                : t("Expired without an answer")}
            <span className="ml-auto font-normal">{timeShort(event.updated_ts ?? event.ts)}</span>
          </div>
        )}
        {event.status === "denied" && event.decline_reason && (
          <p className="px-4 pb-3 text-[13px] text-muted whitespace-pre-wrap break-words">{event.decline_reason}</p>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ question card
export function QuestionCard({ event, name }: { event: QuestionEvent; name: string }) {
  const t = useT();
  return (
    <div className="rise flex justify-start pr-8">
      <div className="max-w-full rounded-[20px] rounded-bl-md border border-accent/30 bg-surface px-4 py-3">
        {/* while it waits, the heading over the card says this */}
        <div aria-hidden={event.status === "pending"} className="flex items-center gap-1.5 text-[12.5px] font-medium text-accent">
          <MessageCircleQuestion size={14} /> {t("{name} asks", { name })}
        </div>
        <div className="mt-1 text-[15px] leading-snug whitespace-pre-wrap break-words">{event.text}</div>
        {event.status === "pending" && <div className="mt-1.5 text-[12.5px] text-muted">{t("Reply below to continue.")}</div>}
        {event.status === "answered" && event.answer && (
          <div className="mt-2 text-[13px] text-muted border-t border-border pt-2">
            {t("You:")} <span className="text-fg">{event.answer}</span>
          </div>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ notice
/** A line from the runtime — in the person's language when the sentence is one we know;
 * a failed run's raw exception stays one tap away for bug reports. */
/**
 * A notice's sentence in the UI language. A reminder, a routine or a tidy-up opens with the
 * run's label ("Reminder: <title>"), a fixed English part and the person's own words: the
 * fixed part is translated and the words stay as written.
 */
function noticeText(event: NoticeEvent): string {
  if (event.code === "allowance") return t(limitText(event.text));
  if (event.source === "reminder" || event.source === "memory") return localLabel(event.text);
  return event.vars ? t(event.text, event.vars) : localLabel(t(event.text));
}

/**
 * A line from the runtime. `onCloudRetry` is *Use nanoMuse Cloud this time* under a failed
 * turn of one's own model (the own-key models contract, section 4): the same words again,
 * one turn on the account's model, the next back on the own key. The chat screen passes it
 * when the person is signed in, the chat is not the account's and the failed turn was not
 * on the account already.
 */
/** The ways on when a model at home did not answer. Plain text and buttons: nothing moves the
 *  focus, and the one status line is empty until something was pressed. */
function AllowButtons({ allow }: { allow: AllowInternet }) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  const press = (go: () => Promise<void>, done: string) => {
    setBusy(true);
    setSaid("");
    go()
      .then(() => setSaid(done))
      .catch((e: Error) => {
        setSaid(t("That did not work: {why}", { why: e.message }));
        setBusy(false);
      });
  };
  const look = "rounded-full bg-accent/12 px-3 py-1 text-[12px] font-medium text-accent disabled:opacity-50";
  return (
    <div className="mt-1.5 flex flex-col items-center gap-1">
      <div className="flex flex-wrap justify-center gap-2">
        {allow.once && (
          <button type="button" aria-disabled={busy} onClick={() => !busy && press(allow.once!, t("Sent again."))} className={look}>
            {t("Allow this time")}
          </button>
        )}
        <button type="button" aria-disabled={busy} onClick={() => !busy && press(allow.always, t("Allowed. You can change it under Settings, Models."))} className={look}>
          {t("Always allow")}
        </button>
      </div>
      <div role="status" className="text-[12px]">{said}</div>
    </div>
  );
}

export function Notice({ event, onCloudRetry, allow }: { event: NoticeEvent; onCloudRetry?: () => Promise<void>; allow?: AllowInternet }) {
  const t = useT();
  const [showDetail, setShowDetail] = useState(false);
  const [busy, setBusy] = useState(false);
  const [cloudError, setCloudError] = useState<string | null>(null);
  const detail = event.detail && event.detail !== event.text ? event.detail : null;
  const retryOnCloud = () => {
    if (!onCloudRetry) return;
    setBusy(true);
    setCloudError(null);
    onCloudRetry()
      .catch((e: Error) => setCloudError(t(e.message || "Could not send")))
      .finally(() => setBusy(false));
  };
  // Puck asks for a saved login: which website and why is in the dialog, not in the chat
  if (event.code === "tresor") {
    return (
      <div className="rise flex flex-col items-center gap-2 px-6">
        <div className="max-w-full rounded-2xl bg-amber-500/12 px-3 py-1.5 text-center text-[12.5px] leading-snug text-amber-700 dark:text-amber-300">
          {t("Puck asked whether it may use a saved login.")}{" "}
          <button type="button" onClick={() => window.dispatchEvent(new Event("puck:tresor"))} className="font-semibold underline underline-offset-2">
            {t("See the request")}
          </button>
        </div>
      </div>
    );
  }
  // the relay refused the turn for a spent allowance: the sentence, then the three ways on
  if (event.code === "allowance" && event.allowance) {
    return (
      <div className="rise flex flex-col items-center gap-2 px-6">
        <div className="max-w-full rounded-2xl bg-amber-500/12 px-3 py-1.5 text-center text-[12.5px] leading-snug text-amber-700 dark:text-amber-300">{noticeText(event)}</div>
        <div className="w-full max-w-[520px]">
          <AllowanceWays info={event.allowance} exhausted compact />
        </div>
      </div>
    );
  }
  return (
    <div className="rise flex justify-center px-6">
      <div
        className={cx(
          "max-w-full rounded-2xl px-3 py-1.5 text-center text-[12.5px] leading-snug",
          event.level === "info" && "bg-surface-2/70 text-muted",
          event.level === "warn" && "bg-amber-500/12 text-amber-700 dark:text-amber-300",
          event.level === "error" && "bg-rose-500/12 text-rose-700 dark:text-rose-300",
        )}
      >
        {noticeText(event)}
        {detail && (
          <>
            {" "}
            <button type="button" onClick={() => setShowDetail((v) => !v)} className="underline decoration-dotted underline-offset-2 opacity-70 hover:opacity-100">
              {showDetail ? t("Hide details") : t("Details")}
            </button>
            {showDetail && <div className="mt-1.5 break-all text-left font-mono text-[11px] opacity-80">{detail}</div>}
          </>
        )}
        {allow && <AllowButtons allow={allow} />}
        {onCloudRetry && (
          <div className="mt-1.5 flex flex-col items-center gap-1">
            <button
              type="button"
              disabled={busy}
              onClick={retryOnCloud}
              className="rounded-full bg-accent/12 px-3 py-1 text-[12px] font-medium text-accent disabled:opacity-50"
            >
              {t("Use Puck Server this time")}
            </button>
            {cloudError && <div className="text-[12px] text-rose-700 dark:text-rose-300">{cloudError}</div>}
          </div>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ browser
/** The agent's browser, as a card: the latest frame, where it is, what it just did. */
export function BrowserCard({ event, onOpen }: { event: BrowserEvent; onOpen: (id: string) => void }) {
  const [gone, setGone] = useState(false);
  const t = useT();
  const live = event.status === "live";
  let host = event.url;
  try {
    host = new URL(event.url).host;
  } catch {
    /* keep the raw url */
  }
  return (
    <div className="rise flex justify-start pr-8">
      <div className="relative w-full max-w-[340px] overflow-hidden rounded-3xl rounded-tl-lg border border-border bg-surface shadow-sm hover:bg-surface-2 transition text-left">
        <div className="relative aspect-[16/10] bg-surface-2">
          {gone ? (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 text-muted">
              <Globe size={22} />
              <span className="text-[12px]">{t("Frame no longer available")}</span>
            </div>
          ) : (
            <img
              key={event.frame}
              src={frameUrl(event.thread, event.frame)}
              alt=""
              onError={() => setGone(true)}
              className="absolute inset-0 h-full w-full object-cover object-top"
            />
          )}
          <div className="absolute left-2.5 top-2.5 flex items-center gap-1.5 rounded-full bg-black/60 px-2 py-0.5 text-[10.5px] font-semibold text-white">
            {live ? (
              <>
                <span className="h-1.5 w-1.5 rounded-full bg-rose-400 animate-pulse" /> {t("LIVE")}
              </>
            ) : (
              <>
                <Globe size={11} /> {t("BROWSER")}
              </>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2 px-3.5 py-2.5">
          <div className="min-w-0 flex-1">
            <button
              type="button"
              onClick={() => onOpen(event.id)}
              aria-label={t("Browser: {title}", { title: event.title || host })}
              className={cx("block w-full truncate text-left text-[13.5px] font-medium", WHOLE_CARD, "after:rounded-3xl after:rounded-tl-lg")}
            >
              {event.title || host}
            </button>
            <div className="text-[12px] text-muted truncate">
              {event.by_user && event.action.startsWith("You") ? t("You") + event.action.slice(3) : event.action} · {host}
            </div>
          </div>
          <ChevronRight size={16} className="text-muted shrink-0" />
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ hands
/**
 * This computer's hands at work: what it is doing on the screen, the last click in words,
 * the window in front, and a Stop that takes the mouse back. The ring around the cursor is
 * drawn by the desktop stage (desktop/app); here the card is the account of it.
 */
export function HandsCard({ event, name = "Puck" }: { event: HandsEvent; name?: string }) {
  const t = useT();
  const { state, toast } = useStore();
  const [stopping, setStopping] = useState(false);
  const [holding, setHolding] = useState(false);
  const live = event.status === "live";
  const last = event.last;
  const where = [event.app, event.title].filter(Boolean).join(" · ");
  // the hold on this computer for this chat, if one is on: the person has the screen
  const hold = state.holds.find((h) => h.thread === event.thread && h.tool === "computer");
  const stop = async () => {
    setStopping(true);
    try {
      await api.stopHands();
    } catch {
      /* the card closes when the runtime says so */
    } finally {
      setStopping(false);
    }
  };
  const takeOver = async () => {
    setHolding(true);
    try {
      await api.openHold(event.thread, "computer");
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setHolding(false);
    }
  };
  return (
    <div className="rise flex justify-start pr-8">
      <div className={cx("w-full max-w-[360px] overflow-hidden rounded-3xl rounded-tl-lg border bg-surface shadow-sm", live ? "border-accent/50" : "border-border/70")}>
        <div className="flex items-start gap-3 px-4 pt-3.5 pb-2">
          <div className={cx("mt-0.5 rounded-full p-2", live ? "bg-accent/12 text-accent" : "bg-surface-2 text-fg/80")}>
            <Hand size={18} />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 text-[12.5px] font-medium text-muted">
              <span>{live ? t("{name} is using your server's screen", { name }) : event.status === "stopped" ? t("Hands stopped") : t("Hands done")}</span>
              {live && (
                <span className="flex items-center gap-1 rounded-full bg-accent/12 px-2 py-0.5 text-[10.5px] font-semibold text-accent">
                  <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" /> {t("LIVE")}
                </span>
              )}
            </div>
            {event.text && <div className="mt-0.5 break-words text-[15px] font-semibold leading-snug">{event.text}</div>}
            {last?.action && (
              <div className="mt-1.5 flex items-center gap-1.5 text-[13px] text-fg/90">
                <MousePointerClick size={13} className="shrink-0 text-muted" />
                <span className="truncate">{describeHandsStep(last, t)}</span>
              </div>
            )}
            {where && <div className="mt-1 truncate text-[12px] text-muted">{where}</div>}
            {event.notice && <div className="mt-1.5 rounded-2xl bg-amber-500/12 px-3 py-1.5 text-[12.5px] text-amber-700 dark:text-amber-300">{event.notice}</div>}
            {live && hold && <HoldStrip hold={hold} />}
          </div>
        </div>
        <div className="flex items-center gap-2 border-t border-border/70 px-4 py-2 text-[12px] text-muted">
          <span>{t("{n} steps", { n: event.steps })}</span>
          <span className="ml-auto">{timeShort(event.updated_ts ?? event.ts)}</span>
          {live && !hold && (
            <button
              type="button"
              onClick={() => void takeOver()}
              disabled={holding}
              className="ml-1 inline-flex items-center gap-1.5 rounded-full bg-accent/12 px-3 py-1 text-[12.5px] font-semibold text-accent transition active:scale-95 disabled:opacity-60"
            >
              <Hand size={11} /> {t("Take over")}
            </button>
          )}
          {live && (
            <button
              type="button"
              onClick={() => void stop()}
              disabled={stopping}
              className="ml-1 inline-flex items-center gap-1.5 rounded-full bg-fg px-3 py-1 text-[12.5px] font-semibold text-bg transition active:scale-95 disabled:opacity-60"
            >
              <Square size={10} fill="currentColor" /> {t("Stop")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

/** One computer action in words: "Clicked “Save”", "Typed 3 words", "Pressed ctrl+s". */
/**
 * "Your turn" inside a live card (the hands card, the browser viewer): the hold's reason and
 * the Done button — the same state the chat's hold card shows, where the person is looking.
 */
export function HoldStrip({ hold, compact }: { hold: HoldEvent; compact?: boolean }) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const done = async () => {
    setBusy(true);
    try {
      await api.doneHold(hold.id);
    } catch {
      /* the strip goes when the hold goes off */
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className={cx("flex items-center gap-2 rounded-2xl bg-amber-500/12 px-3 text-amber-800 dark:text-amber-200", compact ? "py-1.5 text-[12.5px]" : "mt-1.5 py-2 text-[13px]")}>
      <Hand size={14} className="shrink-0" />
      <span className="min-w-0 flex-1 leading-snug">{holdLine(hold, t)}</span>
      <button
        type="button"
        onClick={() => void done()}
        disabled={busy}
        className="shrink-0 rounded-full bg-fg px-3 py-1 text-[12.5px] font-semibold text-bg transition active:scale-95 disabled:opacity-60"
      >
        {busy ? <Loader2 size={13} className="animate-spin" /> : t("Done")}
      </button>
    </div>
  );
}

function holdThing(tool: string, t: (s: string) => string): string {
  return tool === "browser" ? t("the browser") : tool === "phone" ? t("the phone") : t("your server's screen");
}

/** The one line of a hold: "Your turn — sign in to Gmail" or "You took over the browser". */
export function holdLine(hold: HoldEvent, t: (s: string, v?: Record<string, string | number>) => string): string {
  if (hold.by === "agent") return hold.reason ? t("Your turn: {reason}", { reason: hold.reason }) : t("Your turn");
  return t("You took over {thing}", { thing: holdThing(hold.tool, t) });
}

/**
 * A hold in the chat (contract C1). On: the person has the browser, the screen or the
 * phone — "Your turn — <reason>" when the agent asked, "You took over …" when they did —
 * with Done. Off: greyed, with how it ended.
 */
export function HoldCard({ event, name = "Puck", onOpenPage }: { event: HoldEvent; name?: string; onOpenPage?: () => void }) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const on = event.status === "on";
  const thing = holdThing(event.tool, t);
  const done = async () => {
    setBusy(true);
    try {
      await api.doneHold(event.id);
    } catch {
      /* the card updates when the runtime says so */
    } finally {
      setBusy(false);
    }
  };
  const ended = event.timed_out
    ? t("{name} waited ten minutes and went on without you.", { name })
    : event.stale
      ? t("Ended when the runtime restarted.")
      : event.by === "agent"
        ? t("You did it; {name} carried on.", { name })
        : t("Handed back; {name} carried on.", { name });
  return (
    <div className="rise flex justify-start pr-8">
      <div
        id={`hold-${event.id}`}
        tabIndex={-1}
        role="group"
        aria-label={event.tool === "browser" ? t("The browser") : event.tool === "phone" ? t("The phone") : t("Your server's screen")}
        className={cx(
          "w-full max-w-[360px] overflow-hidden rounded-3xl rounded-tl-lg border bg-surface shadow-sm outline-none",
          on ? "border-amber-500/50" : "border-border/70 opacity-70",
        )}
      >
        <div className="flex items-start gap-3 px-4 pt-3.5 pb-3">
          <div className={cx("mt-0.5 rounded-full p-2", on ? "bg-amber-500/15 text-amber-700 dark:text-amber-300" : "bg-surface-2 text-fg/70")}>
            <Hand size={18} />
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[12.5px] font-medium text-muted">
              {event.tool === "browser" ? t("The browser") : event.tool === "phone" ? t("The phone") : t("Your server's screen")}
            </div>
            <div className="mt-0.5 break-words text-[15px] font-semibold leading-snug">{event.by === "agent" ? t("Your turn") : t("You took over {thing}", { thing })}</div>
            {event.by === "agent" && event.reason && <div className="mt-1 break-words text-[13.5px] leading-snug text-fg/90">{event.reason}</div>}
            <div className="mt-1.5 text-[12.5px] leading-snug text-muted">
              {on
                ? event.by === "agent"
                  ? t("Do this part yourself, then press Done. {name} looks again and carries on from there.", { name })
                  : t("{name} waits. Press Done when you are finished and it looks again.", { name })
                : ended}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2 border-t border-border/70 px-4 py-2 text-[12px] text-muted">
          <span className="mr-auto">{timeShort(event.ts)}</span>
          {on && event.tool === "browser" && onOpenPage && (
            <button type="button" onClick={onOpenPage} className="rounded-full bg-surface-2 px-3.5 py-1 text-[12.5px] font-semibold text-fg transition active:scale-95">
              {t("Open the page")}
            </button>
          )}
          {on && (
            <button
              type="button"
              onClick={() => void done()}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-full bg-fg px-3.5 py-1 text-[12.5px] font-semibold text-bg transition active:scale-95 disabled:opacity-60"
            >
              {busy ? <Loader2 size={13} className="animate-spin" /> : <Check size={12} />} {t("Done")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export function describeHandsStep(last: NonNullable<HandsEvent["last"]>, t: (s: string, v?: Record<string, string | number>) => string): string {
  const label = last.label ? `“${last.label}”` : "";
  switch (last.action) {
    case "click":
      return label ? t("Clicked {label}", { label }) : t("Clicked");
    case "double_click":
      return label ? t("Double-clicked {label}", { label }) : t("Double-clicked");
    case "right_click":
      return label ? t("Right-clicked {label}", { label }) : t("Right-clicked");
    case "middle_click":
      return label ? t("Middle-clicked {label}", { label }) : t("Middle-clicked");
    case "move":
      return label ? t("Pointed at {label}", { label }) : t("Moved the mouse");
    case "type":
      return t("Typed {n} characters", { n: (last.text ?? "").length });
    case "key":
      return t("Pressed {keys}", { keys: (last.keys ?? []).join("+") });
    case "scroll":
      return t("Scrolled");
    case "drag":
      return t("Dragged");
    case "open_app":
      return label ? t("Opened {label}", { label }) : t("Opened an application");
    case "wait":
      return t("Waited");
    default:
      return last.action ?? "";
  }
}

// ------------------------------------------------------------------ artifact
/**
 * A file the agent made. Opens in the in-app viewer (pages render sandboxed, never with the app's
 * origin). The card has one button, named after the document; it spreads over the whole card, so
 * a click on the picture of the page lands on it as well.
 */
export function ArtifactCard({ event, onOpen }: { event: ArtifactEvent; onOpen: (path: string, title?: string) => void }) {
  const t = useT();
  const kind = fileKind(event.name);
  const what =
    kind === "html" ? t("Page") : kind === "image" ? t("Image") : kind === "data" ? t("Data") : kind === "code" ? t("Code") : kind === "event" ? t("Event") : t("Document");
  const label = event.action === "update" ? `${what} · ${t("updated")}` : what;
  const preview = kind === "html" || kind === "image";
  const title = documentName(event.path, event.title);
  return (
    <div className="rise flex justify-start pr-8">
      <div
        className={cx(
          "relative max-w-full overflow-hidden rounded-[20px] border border-border bg-surface text-left shadow-[0_4px_20px_-12px_rgba(0,0,0,0.2)] transition hover:bg-surface-2",
          preview ? "w-[300px]" : "",
        )}
      >
        {preview && <ArtifactPreview path={event.path} kind={kind} />}
        <div className="flex items-center gap-3 px-4 py-3">
          {!preview && (
            <div aria-hidden="true" className="rounded-2xl bg-accent/12 p-2.5 text-accent">
              {kind === "code" ? <Code2 size={20} /> : kind === "event" ? <CalendarDays size={20} /> : <FileText size={20} />}
            </div>
          )}
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-semibold uppercase tracking-wide text-muted">{label}</div>
            <button
              type="button"
              onClick={() => onOpen(event.path, event.title)}
              aria-label={t("Open {title}", { title })}
              className={cx("block w-full truncate text-left text-[14.5px] font-medium", WHOLE_CARD, "after:rounded-[20px]")}
            >
              {title}
            </button>
            <div className="truncate text-[12px] text-muted">{event.path}</div>
          </div>
          <ChevronRight aria-hidden="true" size={16} className="ml-1 shrink-0 text-muted" />
        </div>
      </div>
    </div>
  );
}

/** A small look at a page or picture the agent made, for the eyes only: a screen reader and the
 *  keyboard pass it by, with everything in it. */
function ArtifactPreview({ path, kind }: { path: string; kind: "html" | "image" }) {
  if (kind === "image") {
    return <img src={fileUrl(path)} alt="" aria-hidden="true" loading="lazy" className="h-40 w-full object-cover" />;
  }
  return (
    // React 18 does not know `inert` yet and passes it on as it is
    <div aria-hidden="true" {...{ inert: "" }} className="pointer-events-none relative h-40 w-full overflow-hidden bg-white">
      <iframe
        title={path}
        src={fileUrl(path)}
        sandbox=""
        tabIndex={-1}
        loading="lazy"
        scrolling="no"
        className="absolute left-0 top-0 h-[480px] w-[900px] origin-top-left scale-[0.3333] border-0"
      />
    </div>
  );
}
