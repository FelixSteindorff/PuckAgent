import {
  Ban,
  Bell,
  Check,
  ClipboardList,
  Clock,
  Fingerprint,
  Loader2,
  Pencil,
  Play,
  Share2,
  ShieldCheck,
  ShieldOff,
  Square,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api";
import { Avatar } from "../components/Avatar";
import { AvatarShareSheet } from "../components/AvatarShareSheet";
import { RiskBadge, grantSubject, scopeLabel, toolIcon } from "../components/Cards";
import { onStopRequested } from "../components/Feedback";
import { LoadError } from "../components/LoadError";
import { Sheet } from "../components/Sheet";
import { SentinelReviewSettings } from "../components/SentinelReviewSettings";
import { SentinelReviewRow } from "../components/SentinelReviewRow";
import { localReason, num, useT } from "../i18n";
import { useStore, waitingCount } from "../store";
import type {
  ActivityData,
  AuditEntry,
  Grant,
  RiskLevel,
  UpcomingData,
} from "../types";
import { cx, relativeTime, timeShort } from "../util";
import { describeCadence } from "../goals";

type Pane = 0 | 1 | 2 | 3;

/**
 * Tap the face: Muse's agent page, the way the Android app draws it — the face with its pen
 * badge, the name, "online" (or what it is doing), and four panes under a glyph switch: what
 * it did (the activity log), the standing permissions, its background work, and its soul &
 * memory. What waits for you, the reminders and the routines are under Tasks.
 */
export function MuseSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { state, setTab, draft, toast } = useStore();
  const [pane, setPane] = useState<Pane>(0);
  const [pen, setPen] = useState(false);
  const [share, setShare] = useState(false);
  const [stopping, setStopping] = useState(false);
  const name = state.profile?.name ?? "Puck";
  const pending = waitingCount(state);
  const t = useT();

  useEffect(() => {
    if (open) {
      setPane(0);
      setPen(false);
      setShare(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const go = (tab: "memory" | "you" | "avatar", hash?: string) => {
    onClose();
    if (hash) history.replaceState(null, "", `${window.location.pathname}${window.location.search}#${hash}`);
    setTab(tab);
  };
  const working = state.status.state === "working";
  const statusLine =
    pending > 0 ? t(pending > 1 ? "{n} waiting for you" : "1 waiting for you", { n: pending })
    : working ? state.status.detail || t("On it")
    : state.status.state === "waiting" ? t("Waiting for you")
    : t("online");
  const stop = async () => {
    setStopping(true);
    try {
      const thread = state.status.thread || "main";
      const stopped = onStopRequested(thread);
      const r = await api.stopThread(thread);
      if (!r.ok) toast(t("Nothing to stop"));
      else stopped();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setStopping(false);
    }
  };

  const panes: Array<{ icon: ReactNode; label: string }> = [
    { icon: <ClipboardList size={22} />, label: t("Activity") },
    { icon: <ShieldCheck size={22} />, label: t("Permissions") },
    { icon: <Clock size={22} />, label: t("Daily") },
    { icon: <Fingerprint size={22} />, label: t("Soul & memory") },
  ];

  return (
    <Sheet open={open} onClose={onClose}>
      <div className="relative flex flex-col items-center px-1 pb-3 text-center">
        {/* the phone's top-right button: the face on a card, to share */}
        <button
          type="button"
          aria-label={t("Share avatar")}
          title={t("Share avatar")}
          onClick={() => setShare(true)}
          className="absolute right-0 top-0 flex h-9 w-9 items-center justify-center rounded-full bg-surface-2/70 text-fg hover:bg-surface-2"
        >
          <Share2 size={16} />
        </button>
        <div className="relative">
          <Avatar profile={state.profile} status={state.status} size={72} />
          {/* the pen badge, bottom-right of the face: the look, the name, the studio */}
          <button
            type="button"
            aria-label={t("Edit")}
            aria-expanded={pen}
            onClick={() => setPen((v) => !v)}
            className="absolute -bottom-0.5 -right-0.5 flex h-6 w-6 items-center justify-center rounded-full bg-surface text-fg shadow-[0_1px_4px_rgba(0,0,0,0.18)] hover:bg-surface-2 dark:border dark:border-border"
          >
            <Pencil size={13} />
          </button>
          {pen && (
            <div className="absolute left-1/2 top-full z-20 mt-2 w-56 -translate-x-1/2 overflow-hidden rounded-2xl border border-border/70 bg-surface py-1 text-left text-[14px] shadow-lg">
              <button
                type="button"
                onClick={() => {
                  // the phone's "Change avatar": the sentence is put in the chat box to finish
                  draft(t("Change your avatar to "));
                  onClose();
                  setTab("chat");
                }}
                className="block w-full px-4 py-2.5 text-left hover:bg-surface-2"
              >
                {t("Change avatar")}
              </button>
              <button type="button" onClick={() => go("you", "who")} className="block w-full px-4 py-2.5 text-left hover:bg-surface-2">
                {t("Edit name")}
              </button>
              <button type="button" onClick={() => go("avatar")} className="block w-full px-4 py-2.5 text-left text-muted hover:bg-surface-2">
                {t("Avatar studio…")}
              </button>
            </div>
          )}
        </div>
        <div className="mt-2.5 text-[21px] font-semibold leading-[26px]">{name}</div>
        <div className={cx("mt-0.5 flex items-center gap-1.5 text-[14px]", working || pending > 0 ? "text-fg" : "text-muted")}>
          {working && <Loader2 size={13} className="animate-spin text-accent" />}
          <span className="line-clamp-2">{statusLine}</span>
        </div>
        {pending > 0 && (
          <button type="button" onClick={() => { onClose(); setTab("tasks"); }} className="mt-2.5 rounded-full bg-accent px-4 py-1.5 text-[13.5px] font-semibold text-accent-fg">
            {t("Show what is waiting")}
          </button>
        )}
        {(working || state.status.state === "waiting") && (
          <button
            type="button"
            onClick={() => void stop()}
            disabled={stopping}
            className="mt-2.5 inline-flex items-center gap-1.5 rounded-full bg-fg px-4 py-1.5 text-[13.5px] font-semibold text-bg transition active:scale-95 disabled:opacity-60"
          >
            <Square size={12} fill="currentColor" /> {t("Stop")}
          </button>
        )}
      </div>

      {/* Muse's four-way switch: glyphs on a bar, a pill under the current one */}
      <div role="tablist" className="mb-5 flex rounded-2xl bg-surface-2/60 p-1">
        {panes.map((p, i) => (
          <button
            key={p.label}
            type="button"
            role="tab"
            aria-selected={pane === i}
            aria-label={p.label}
            title={p.label}
            onClick={() => setPane(i as Pane)}
            className={cx("relative flex h-11 flex-1 items-center justify-center rounded-[13px] text-fg transition", pane === i && "bg-surface shadow-sm")}
          >
            {p.icon}
          </button>
        ))}
      </div>

      {pane === 0 && <ActivityView open={open} />}
      {pane === 1 && <PermissionsView open={open} />}
      {pane === 2 && <UpcomingView onSettings={() => go("you", "proactivity")} onRoutines={() => { onClose(); setTab("tasks", "routines"); }} />}
      {pane === 3 && <SoulPane name={name} onEdit={() => go("you", "who")} onMemory={() => go("memory")} />}
      <AvatarShareSheet open={share} onClose={() => setShare(false)} />
    </Sheet>
  );
}

// ------------------------------------------------------------------ soul & memory
/** The phone's last pane: the name with an Edit button, then the SOUL and Memory cards. */
function SoulPane({ name, onEdit, onMemory }: { name: string; onEdit: () => void; onMemory: () => void }) {
  const { state } = useStore();
  const t = useT();
  const tagline = state.profile?.tagline?.trim() ?? "";
  return (
    <div className="pb-2">
      <div className="px-1 text-[15px]">{name}</div>
      <button type="button" onClick={onEdit} className="mt-2 flex h-[50px] w-full items-center justify-center gap-2 rounded-2xl bg-surface-2/70 text-[15px] font-medium hover:bg-surface-2">
        <Pencil size={18} /> {t("Edit")}
      </button>
      <div className="mt-4 grid grid-cols-2 gap-3">
        <FileCard title="SOUL" caption={t("Handle with care")} foot={tagline} colors="from-[#7d6bc7] to-[#574494]" onClick={onEdit} />
        <FileCard title={t("Memory")} caption={t("Handle with care")} foot={state.settings?.memory_enabled === false ? t("Off") : ""} colors="from-[#b0413e] to-[#7a1f1f]" onClick={onMemory} />
      </div>
    </div>
  );
}

function FileCard({ title, caption, foot, colors, onClick }: { title: string; caption: string; foot: string; colors: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className={cx("flex h-[130px] flex-col items-start rounded-[18px] bg-gradient-to-b p-3.5 text-left text-white transition active:scale-[0.98]", colors)}>
      <span className="text-[17px] font-semibold">{title}</span>
      <span className="mt-0.5 text-[11px] text-white/85">{caption}</span>
      <span className="mt-auto text-[12px] text-white/90">{foot}</span>
    </button>
  );
}

// ------------------------------------------------------------------ upcoming
function UpcomingView({ onSettings, onRoutines }: { onSettings: () => void; onRoutines: () => void }) {
  const { state, refreshSettings, toast } = useStore();
  const [data, setData] = useState<UpcomingData | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const name = state.profile?.name ?? "Puck";
  const t = useT();

  // a finished goal and a neighbouring reminder bump the two versions together: a
  // slower earlier answer must not land over a newer one's view
  const loadGen = useRef(0);
  const active = useRef(false);
  const load = () => {
    if (!active.current) return Promise.resolve();
    const mine = ++loadGen.current;
    return api
      .upcoming()
      .then((d) => {
        if (loadGen.current !== mine) return;
        setData(d);
        setLoadError(null);
      })
      .catch((e: Error) => {
        if (loadGen.current !== mine) return;
        if (data === null) setLoadError(e.message);
        else toast(e.message);
      });
  };
  useEffect(() => {
    active.current = true;
    void load();
    return () => {
      active.current = false;
      loadGen.current += 1;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.goalsVersion, state.remindersVersion, state.profile?.proactive, state.profile?.goal_interval_minutes]);

  const toggle = async () => {
    try {
      await api.updateSettings({ profile: { proactive: !state.profile?.proactive } });
      await refreshSettings();
    } catch (e) {
      toast((e as Error).message);
    }
  };

  const runNow = async (goalId: string) => {
    setBusy(goalId);
    try {
      await api.advanceGoal(goalId);
      toast(t("{name} is working on it in the main chat", { name }));
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  if (!data) {
    if (loadError) return <LoadError message={loadError} onRetry={() => void load()} />;
    return (
      <div className="py-10 flex justify-center text-muted">
        <Loader2 className="animate-spin" size={20} />
      </div>
    );
  }
  return (
    <div className="space-y-4 pb-2">
      <div className="rounded-2xl border border-border p-3.5">
        <div className="flex items-center justify-between gap-3">
          <div>
            <div className="font-medium">{t("Background work")}</div>
            <div className="text-[12.5px] text-muted">
              {data.proactive
                ? `${t(data.proactivity[0].toUpperCase() + data.proactivity.slice(1))} · ${t("every {n} min {name} picks one active goal and works on its next step.", { n: data.effective_interval_minutes, name })}${
                    data.quiet_until
                      ? ` ${t("Quiet hours until {time}.", { time: timeShort(data.quiet_until) })}`
                      : data.next_pass_at
                        ? ` ${t("Next around {time}.", { time: timeShort(data.next_pass_at) })}`
                        : ""
                  }`
                : t("Off. {name} only works when you ask.", { name })}
            </div>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={data.proactive}
            aria-label={t("Background work")}
            onClick={() => void toggle()}
            className={cx("relative h-7 w-12 shrink-0 rounded-full transition", data.proactive ? "bg-accent" : "bg-border")}
          >
            <span className={cx("absolute top-0.5 h-6 w-6 rounded-full bg-white shadow transition", data.proactive ? "left-[26px]" : "left-0.5")} />
          </button>
        </div>
        <button type="button" onClick={onSettings} className="mt-2 text-[12.5px] text-accent font-medium">
          {t("Level, interval and quiet hours in Settings")}
        </button>
      </div>

      <div>
        <div className="text-[12px] uppercase tracking-wide text-muted font-semibold mb-1.5">{t("In line")}</div>
        {data.queue.length === 0 ? (
          <div className="text-[13px] text-muted">{t("No active goal has a next step. Add one in Goals and {name} will pick it up.", { name })}</div>
        ) : (
          <ul className="space-y-1.5">
            {data.queue.map((g, i) => (
              <li key={g.goal_id} className="flex items-center gap-2.5 rounded-2xl bg-surface-2/60 px-3 py-2">
                <span className="w-5 text-center text-[12px] font-semibold text-muted">{i + 1}</span>
                <div className="min-w-0 flex-1">
                  <div className="text-[13.5px] font-medium truncate">{g.title}</div>
                  <div className="text-[11.5px] text-muted truncate">
                    {g.next_step ?? t("No next step")} · {t("{done}/{total} done", { done: g.progress.done, total: g.progress.total })}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void runNow(g.goal_id)}
                  disabled={busy !== null || data.busy}
                  aria-label={t("Work on {title} now", { title: g.title })}
                  className="rounded-full bg-accent/12 p-2 text-accent disabled:opacity-50"
                >
                  {busy === g.goal_id ? <Loader2 size={15} className="animate-spin" /> : <Play size={15} />}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {data.check_ins.length > 0 && (
        <div>
          <div className="text-[12px] uppercase tracking-wide text-muted font-semibold mb-1.5">{t("Check-ins")}</div>
          <ul className="space-y-1.5">
            {data.check_ins.map((c) => (
              <li key={c.goal_id} className="flex items-center gap-2.5 rounded-2xl bg-surface-2/60 px-3 py-2">
                <Bell size={15} className="text-muted shrink-0" />
                <div className="min-w-0 flex-1">
                  <div className="text-[13.5px] font-medium truncate">{c.title}</div>
                  <div className="text-[11.5px] text-muted truncate">
                    {relativeTime(c.at)} · {timeShort(c.at)} · {describeCadence(c.cadence).toLowerCase()}
                  </div>
                </div>
              </li>
            ))}
          </ul>
          <div className="mt-1.5 text-[12px] text-muted">{t("Goal nudges you asked for; they arrive whatever the proactivity level, but wait out quiet hours.")}</div>
        </div>
      )}

      <button type="button" onClick={onRoutines} className="text-[13.5px] font-medium text-accent">
        {t("Reminders and routines are under Tasks")}
      </button>
    </div>
  );
}

// ------------------------------------------------------------------ activity log
function useActivity(open: boolean): [ActivityData | null, () => Promise<void>, string | null] {
  const [data, setData] = useState<ActivityData | null>(null);
  // the first failure is shown; later ones (the poll every four seconds) keep the last good list
  const [error, setError] = useState<string | null>(null);
  const inflightRef = useRef(false);
  const aliveRef = useRef(true);
  const load = async () => {
    if (inflightRef.current) return;
    inflightRef.current = true;
    try {
      const next = await api.activity(150);
      if (!aliveRef.current) return;
      setData(next);
      setError(null);
    } catch (e) {
      if (!aliveRef.current) return;
      setError((e as Error).message || "Could not load.");
    } finally {
      inflightRef.current = false;
    }
  };
  useEffect(() => {
    if (!open) return;
    aliveRef.current = true;
    void load();
    const t = window.setInterval(() => {
      if (!document.hidden) void load();
    }, 4000);
    return () => {
      aliveRef.current = false;
      window.clearInterval(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  return [data, load, error];
}

function ActivityView({ open }: { open: boolean }) {
  const [data, load, error] = useActivity(open);
  const { state } = useStore();
  const t = useT();
  const name = state.profile?.name ?? "Puck";
  const calls = (data?.audit ?? []).filter((e) => e.event === "tool_call");
  const entries = (data?.audit ?? []).filter((e) => e.event === "tool_call" || e.event === "sentinel_review").reverse();
  const gui = calls.filter((e) => e.channel === "gui").length;
  return (
    <div className="pb-2">
      <p className="text-[12.5px] text-muted mb-2">
        {t("Every tool call goes through the Sentinel and is written to the audit log, including the ones it refused.")}
      </p>
      {gui > 0 && (
        <p className="text-[12.5px] text-muted mb-2">
          {t("On the phone's screen: {gui} of {total} steps ({pct}%). The screen is the last resort; a skill, a fetch or the browser comes first.", {
            gui: String(gui),
            total: String(calls.length),
            pct: String(Math.round((gui / calls.length) * 100)),
          })}
        </p>
      )}
      {!data && error && <LoadError message={error} onRetry={() => void load()} />}
      {!data && !error && (
        <div className="py-10 flex justify-center text-muted">
          <Loader2 className="animate-spin" size={20} />
        </div>
      )}
      {data && entries.length === 0 && (
        <div className="py-8 text-center text-muted text-[14px]">{t("Nothing yet today. What you ask for and what {name} does about it shows up here.", { name })}</div>
      )}
      <ul className="space-y-1.5">
        {entries.map((e, i) => (
          e.event === "sentinel_review"
            ? <SentinelReviewRow key={`${e.ts}-${i}`} entry={e} />
            : <AuditRow key={`${e.ts}-${i}`} entry={e} />
        ))}
      </ul>
    </div>
  );
}

// ------------------------------------------------------------------ permissions
function PermissionsView({ open }: { open: boolean }) {
  const { state, toast, refreshSettings } = useStore();
  const t = useT();
  const [data, reload] = useActivity(open);

  const reset = async () => {
    if (!window.confirm(t("Forget every permission you granted? {name} will ask again next time.", { name: state.profile?.name ?? "Puck" }))) return;
    try {
      await api.resetApprovals();
      await reload();
      toast(t("Permissions reset"));
    } catch (e) {
      toast((e as Error).message);
    }
  };

  const revoke = async (g: Grant) => {
    try {
      await api.revokeGrant(g.key);
      await reload();
      toast(t("Revoked: {subject}", { subject: grantSubject(g.tool, g.target) }));
    } catch (e) {
      toast((e as Error).message);
    }
  };

  const mode = state.settings?.sentinel.mode;
  return (
    <div className="space-y-4 pb-2">
      <div className="rounded-2xl border border-border p-3.5">
        <div className="flex items-center gap-2 font-medium">
          <ShieldCheck size={18} className="text-accent" /> {t("Sentinel mode:")} <span className="capitalize">{mode === "ask" ? t("balanced") : mode === "strict" ? t("cautious") : mode === "auto" ? t("hands-off") : mode === "unattended" || mode === "unattended_local" ? t("Unattended") : mode}</span>
        </div>
        <p className="mt-1 text-[12.5px] text-muted">
          {mode === "ask" && t("Safe and moderate actions run freely; anything sensitive (email, shell, purchases) waits for you.")}
          {mode === "strict" && t("Moderate and sensitive actions both wait for your approval.")}
          {mode === "auto" && t("Ordinary actions run automatically. Deny rules still apply; warnings and private data sent to unapproved destinations still need permission.")}
          {mode === "unattended" && t("Select Unattended again to allow first-use actions.")}
          {mode === "unattended_local" && t("No permission cards or questions. Only sign-in or verification on this device can prompt you to take over. Steps that lack permission are skipped and explained.")}
        </p>
        {data?.tainted && (
          <p className="mt-2 text-[12.5px] text-amber-700 dark:text-amber-300 flex items-center gap-1.5">
            <ShieldOff size={14} /> {t("Private data was read this session: network calls to new destinations need approval.")}
          </p>
        )}
      </div>
      {state.settings?.sentinel.review && <SentinelReviewSettings
        value={state.settings.sentinel.review}
        chatModel={state.settings.llm.model}
        onSave={async (review) => {
          const saved = await api.updateSettings({ sentinel_review: review });
          await refreshSettings();
          return saved.sentinel.review!;
        }}
      />}
      <GrantList grants={data?.grants ?? []} onRevoke={revoke} />
      <PermissionList title={t("Always ask (from config)")} tools={state.settings?.sentinel.always_ask_tools ?? []} muted />
      {(data?.grants.length ?? 0) > 0 && (
        <button type="button" onClick={() => void reset()} className="w-full rounded-2xl border border-border py-2.5 text-[14px] font-medium">
          {t("Reset all granted permissions")}
        </button>
      )}
    </div>
  );
}

function grantUntil(g: Grant, t: (key: string, vars?: Record<string, string | number>) => string): string {
  switch (g.scope) {
    case "conversation":
      return t("for this conversation");
    case "session":
      return t("until restart");
    case "24h":
      return g.expires_at ? t("until {time}", { time: timeShort(g.expires_at) }) : t("for 24 hours");
    case "always":
      return t("always");
    default:
      return g.scope;
  }
}

/** The risk classes a tool can carry, the gravest first: the order the grants are listed in. */
const RISK_ORDER = ["sensitive", "moderate", "safe"] as const;

/**
 * Every standing permission you granted, revocable on its own, listed by the risk class of
 * the tool it covers (the phone does the same): the ones that matter most come first, and
 * a glance says which standing allowances touch sending, paying or the shell.
 */
function GrantList({ grants, onRevoke }: { grants: Grant[]; onRevoke: (g: Grant) => void }) {
  const t = useT();
  const { state } = useStore();
  const riskOf = (tool: string): string => state.settings?.tools.find((x) => x.name === tool)?.risk ?? "moderate";
  const groups = RISK_ORDER.map((risk) => ({ risk, rows: grants.filter((g) => riskOf(g.tool) === risk) })).filter((x) => x.rows.length > 0);
  return (
    <div className="space-y-3">
      {grants.length === 0 ? (
        <div>
          <div className="text-[12px] uppercase tracking-wide text-muted font-semibold mb-1.5">{t("Permissions you granted")}</div>
          <div className="text-[13px] text-muted">{t("No standing approvals. When you answer “always allow” to a risky step, it is listed here and can be revoked; approvals you give once are not kept.")}</div>
        </div>
      ) : (
        groups.map((group, i) => (
          <div key={group.risk}>
            <div className="text-[12px] uppercase tracking-wide text-muted font-semibold mb-1.5">
              {i === 0 ? `${t("Permissions you granted")} · ` : ""}
              {t(group.risk)}
            </div>
            <ul className="space-y-1.5">
              {group.rows.map((g) => (
                <li key={JSON.stringify([g.key, g.conversation_id ?? "", g.scope])} className="flex items-center gap-2.5 rounded-2xl bg-surface-2/60 px-3 py-2">
                  <span className="text-accent">{toolIcon(g.tool, 15)}</span>
                  <div className="min-w-0 flex-1">
                    <div className="text-[13.5px] font-medium truncate">{grantSubject(g.tool, g.target)}</div>
                    <div className="text-[11.5px] text-muted">
                      {g.tool} · {grantUntil(g, t)} · {t("granted {time}", { time: timeShort(g.granted_at) })}
                    </div>
                  </div>
                  <button
                    type="button"
                    aria-label={t("Revoke {what}", { what: scopeLabel(g.scope, g.tool, g.target) })}
                    onClick={() => onRevoke(g)}
                    className="rounded-full p-1.5 text-muted hover:bg-surface active:scale-95"
                  >
                    <X size={15} />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))
      )}
    </div>
  );
}

function PermissionList({ title, tools, muted }: { title: string; tools: string[]; muted?: boolean }) {
  const t = useT();
  return (
    <div>
      <div className="text-[12px] uppercase tracking-wide text-muted font-semibold mb-1.5">{title}</div>
      {tools.length === 0 ? (
        <div className="text-[13px] text-muted">{t("None")}</div>
      ) : (
        <div className="flex flex-wrap gap-1.5">
          {tools.map((tool) => (
            <span key={tool} className={cx("rounded-full px-2.5 py-1 text-[12.5px] flex items-center gap-1", muted ? "bg-surface-2 text-muted" : "bg-accent/12 text-accent")}>
              {toolIcon(tool, 12)} {tool}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function AuditRow({ entry }: { entry: AuditEntry }) {
  const t = useT();
  const denied = entry.decision === "deny";
  const failed = entry.ok === false && !denied;
  return (
    <li className="flex items-start gap-2.5 rounded-2xl bg-surface-2/60 px-3 py-2">
      <div className={cx("mt-0.5", denied ? "text-rose-500" : failed ? "text-amber-500" : "text-muted")}>
        {denied || failed ? <Ban size={15} /> : <Check size={15} />}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 text-[13.5px]">
          <span className="text-muted">{toolIcon(entry.tool ?? "", 13)}</span>
          <span className="font-medium truncate">{entry.summary || entry.tool}</span>
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11.5px] text-muted">
          <span>{timeShort(entry.ts)}</span>
          {entry.risk && <RiskBadge risk={entry.risk as RiskLevel} />}
          {entry.approved === true && (
            <span className="text-emerald-600 dark:text-emerald-300">
              {t("approved by you")}{entry.approval_scope && entry.approval_scope !== "once" ? ` (${t(entry.approval_scope)})` : ""}
            </span>
          )}
          {entry.approved == null && entry.approval_scope && entry.approval_scope !== "once" && (
            <span className="text-emerald-600 dark:text-emerald-300">{t("covered by your {scope} permission", { scope: t(entry.approval_scope) })}</span>
          )}
          {denied && <span className="text-rose-600 dark:text-rose-300">{t("blocked")}</span>}
          {failed && <span className="text-amber-700 dark:text-amber-300">{t("failed")}</span>}
          {typeof entry.duration_ms === "number" && <span>{num(entry.duration_ms / 1000, 1)}s</span>}
        </div>
        {denied && entry.reasons && entry.reasons.length > 0 && <div className="mt-0.5 text-[12px] text-muted">{entry.reasons.map(localReason).join(" · ")}</div>}
      </div>
    </li>
  );
}
