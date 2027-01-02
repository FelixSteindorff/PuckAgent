import {
  Bell,
  CalendarClock,
  Clock,
  Copy,
  Loader2,
  Mail,
  MapPin,
  Pause,
  Pencil,
  Play,
  Plus,
  RotateCcw,
  Smartphone,
  Trash2,
  Webhook,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { LoadError } from "../components/LoadError";
import { sourceName } from "../components/SourcesCard";
import { describeCadence } from "../goals";
import { intlLocale, useT } from "../i18n";
import { useStore } from "../store";
import type { Reminder, ReminderKind, Trigger, TriggerKind, TriggersData, UpcomingData } from "../types";
import { cx, relativeTime, timeShort } from "../util";

type Words = (k: string, v?: Record<string, string | number>) => string;
/** One entry of the list: work at a time (a repeating reminder) or when something happens (a trigger). */
export type Routine = { at: Reminder; on?: undefined } | { on: Trigger; at?: undefined };

/** What runs by itself, in one list; each entry says when. What comes only once is under *Now*. */
export function RoutinesView() {
  const { state, toast } = useStore();
  const [data, setData] = useState<Pick<UpcomingData, "reminders" | "triggers"> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const name = state.profile?.name ?? "Puck";
  const generation = useRef(0);
  const load = async () => {
    const mine = ++generation.current;
    try {
      const next = await api.upcoming();
      if (generation.current !== mine) return;
      setData(next);
      setError(null);
    } catch (e) {
      if (generation.current !== mine) return;
      if (data) toast((e as Error).message);
      else setError((e as Error).message);
    }
  };
  useEffect(() => {
    void load();
    return () => {
      generation.current += 1;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.remindersVersion, state.connectionsVersion]);

  if (!data) {
    if (error) return <LoadError message={error} onRetry={() => void load()} />;
    return (
      <div className="flex justify-center py-10 text-muted">
        <Loader2 className="animate-spin" size={20} />
      </div>
    );
  }
  return (
    <div className="px-4 pb-6 pt-1">
      <RoutineList reminders={data.reminders.filter((r) => r.repeat)} triggers={data.triggers} name={name} onChange={() => void load()} />
    </div>
  );
}

/** Running ones first, those at a time before those on an event; the paused ones last. */
export function routinesOf(reminders: Reminder[], triggers: Trigger[]): Routine[] {
  const all: Routine[] = [
    ...reminders.filter((r) => r.status === "active" || r.status === "paused").map((at) => ({ at })),
    ...triggers.filter((r) => r.status !== "cancelled").map((on) => ({ on })),
  ];
  return [...all.filter((r) => !isPaused(r)), ...all.filter(isPaused)];
}

const isPaused = (r: Routine): boolean => (r.at ?? r.on).status === "paused";
const idOf = (r: Routine): string => (r.at ?? r.on).id;

export function nameOf(r: Routine, t: Words): string {
  if (r.at) return r.at.title || r.at.text;
  return r.on.title || (r.on.kind === "watch" ? t("Mail and calendar watch") : r.on.text);
}

/** When an event routine runs, in words. */
export function describeTrigger(tr: Pick<Trigger, "kind" | "match" | "lead_minutes">, t: Words): string {
  if (tr.kind === "arrive" || tr.kind === "leave") {
    if (tr.match) return tr.kind === "arrive" ? t("When the iPhone arrives: {place}", { place: tr.match }) : t("When the iPhone leaves: {place}", { place: tr.match });
    return tr.kind === "arrive" ? t("When the iPhone arrives at a place with a name") : t("When the iPhone leaves a place with a name");
  }
  const what =
    tr.kind === "mail"
      ? t("On new mail")
      : tr.kind === "event"
        ? t("{n} minutes before an event", { n: tr.lead_minutes })
        : tr.kind === "watch"
          ? t("On new mail, a changed event or something from the iPhone")
          : tr.kind === "device"
            ? t("When a device comes online")
            : tr.kind === "phone"
              ? t("When the iPhone tells something")
              : t("When its webhook is called");
  return tr.match ? `${what}, ${t("with: {match}", { match: tr.match })}` : what;
}

function whenOf(r: Routine, t: Words): string {
  const paused = isPaused(r) ? [t("Paused")] : [];
  if (r.on) return [...paused, describeTrigger(r.on, t)].join(" · ");
  const next = r.at.next_at && !isPaused(r) ? [`${relativeTime(r.at.next_at)}, ${timeShort(r.at.next_at)}`] : [];
  return [...paused, describeCadence(r.at.repeat), ...next].join(" · ");
}

/** Why it does not hear of anything, or not of all it waits for. */
function restsOf(tr: Trigger, t: Words): string {
  const names = (tr.rests ?? []).map((id) => sourceName({ id, name: "" }, t)).join(", ");
  return t("Rests for {names}: not read automatically. You can change that under Connections.", { names });
}

const EVENT_ICON: Record<TriggerKind, typeof Mail> = { mail: Mail, event: CalendarClock, watch: Bell, hook: Webhook, device: Smartphone, phone: Smartphone, arrive: MapPin, leave: MapPin };

export function RoutineList({ reminders, triggers, name, onChange }: { reminders: Reminder[]; triggers: TriggersData; name: string; onChange: () => void }) {
  const { toast } = useStore();
  const t = useT();
  const [busy, setBusy] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const list = routinesOf(reminders, triggers.items);
  const looksAtMail = triggers.items.some((r) => r.status === "active" && (r.kind === "mail" || (r.kind === "watch" && triggers.available.mail)));
  const done = () => {
    setOpen(null);
    onChange();
  };
  const act = async (id: string, work: () => Promise<unknown>, said = "") => {
    setBusy(id);
    try {
      await work();
      if (said) toast(said);
      onChange();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const run = (r: Routine) =>
    act(idOf(r), () => (r.at ? api.fireReminder(r.at.id) : api.fireTrigger(r.on.id)), r.at?.kind === "remind" ? t("{name} will say it now", { name }) : t("{name} is on it", { name }));
  const pause = (r: Routine) => act(idOf(r), () => (r.at ? api.pauseReminder(r.at.id, !isPaused(r)) : api.changeTrigger(r.on.id, { paused: !isPaused(r) })));
  const remove = (r: Routine) => {
    if (!window.confirm(t("Delete the routine “{name}”? It stops on every device.", { name: nameOf(r, t) }))) return;
    void act(idOf(r), () => (r.at ? api.cancelReminder(r.at.id) : api.cancelTrigger(r.on.id)));
  };
  const copy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      toast(t("Webhook URL copied"));
    } catch {
      toast(url);
    }
  };
  const round = "rounded-full p-2 text-muted hover:text-fg disabled:opacity-50";

  return (
    <section aria-labelledby="routines">
      <h2 id="routines" className="mb-1 text-[17px] font-semibold">
        {t("Routines")}
      </h2>
      <p className="mb-2.5 text-[12.5px] text-muted">{t("{name} does these by itself: at a time, or when something happens. What comes only once is under Now.", { name })}</p>
      {open === "new" ? (
        <RoutineForm triggers={triggers} onDone={done} onCancel={() => setOpen(null)} />
      ) : (
        <button type="button" onClick={() => setOpen("new")} className="mb-2.5 inline-flex items-center gap-1.5 rounded-full bg-surface-2 px-3.5 py-1.5 text-[13px] font-medium">
          <Plus size={14} /> {t("New routine")}
        </button>
      )}
      {list.length === 0 && open !== "new" && (
        <div className="text-[13px] text-muted">
          {t("Nothing yet. Tell {name} “every weekday morning, summarise my unread email” or “when the landlord writes back, draft a reply”.", { name })}
        </div>
      )}
      <ul className="space-y-1.5">
        {list.map((r) => {
          const id = idOf(r);
          const title = nameOf(r, t);
          const Icon = r.on ? EVENT_ICON[r.on.kind] : Clock;
          const url = r.on?.kind === "hook" ? r.on.url : "";
          if (open === id)
            return (
              <li key={id}>
                <RoutineForm item={r} triggers={triggers} onDone={done} onCancel={() => setOpen(null)} />
              </li>
            );
          return (
            <li key={id} className="flex items-center gap-1 rounded-2xl bg-surface-2/60 px-3 py-2">
              <Icon size={15} className="mr-1.5 shrink-0 text-muted" />
              <div className="min-w-0 flex-1">
                <div className="truncate text-[13.5px] font-medium">{title}</div>
                <div className="text-[11.5px] text-muted">{whenOf(r, t)}</div>
                {!isPaused(r) && r.on?.rests?.length && (
                  <div className="text-[11.5px] text-amber-700 dark:text-amber-300">{restsOf(r.on, t)}</div>
                )}
              </div>
              {url && (
                <button type="button" onClick={() => void copy(url)} aria-label={t("Copy the webhook URL: {text}", { text: title })} className={round}>
                  <Copy size={15} />
                </button>
              )}
              <button type="button" onClick={() => setOpen(id)} aria-label={t("Edit: {text}", { text: title })} className={round}>
                <Pencil size={15} />
              </button>
              {!isPaused(r) && (
                <button type="button" onClick={() => void run(r)} disabled={busy !== null} aria-label={t("Run now: {text}", { text: title })} className={round}>
                  {busy === id ? <Loader2 size={15} className="animate-spin" /> : <Play size={15} />}
                </button>
              )}
              <button
                type="button"
                onClick={() => void pause(r)}
                disabled={busy !== null}
                aria-label={isPaused(r) ? t("Resume: {text}", { text: title }) : t("Pause: {text}", { text: title })}
                className={round}
              >
                {isPaused(r) ? <RotateCcw size={15} /> : <Pause size={15} />}
              </button>
              <button type="button" onClick={() => remove(r)} disabled={busy !== null} aria-label={t("Delete: {text}", { text: title })} className={round}>
                <Trash2 size={15} />
              </button>
            </li>
          );
        })}
      </ul>
      {looksAtMail && (
        <div className={cx("mt-2 text-[12px]", triggers.mail_error ? "text-rose-600 dark:text-rose-300" : "text-muted")}>
          {triggers.mail_error
            ? t("The inbox could not be read: {error}", { error: triggers.mail_error })
            : triggers.mail_live
              ? t("New mail is noticed at once.")
              : triggers.mail_checked_at
                ? t("Inbox checked {when}; {name} looks every {n} min.", { when: relativeTime(triggers.mail_checked_at), name, n: triggers.mail_poll_minutes })
                : t("{name} will look at the inbox shortly, then every {n} min.", { name, n: triggers.mail_poll_minutes })}
        </div>
      )}
    </section>
  );
}

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const CADENCE = /^(daily|weekdays|weekly|monthly)(?: (\w+))? (\d\d:\d\d)$/;

/** A new routine, or one opened for a change. What it waits for (a time, an event) is chosen once. */
function RoutineForm({ item, triggers, onDone, onCancel }: { item?: Routine; triggers: TriggersData; onDone: () => void; onCancel: () => void }) {
  const { toast } = useStore();
  const t = useT();
  const known = CADENCE.exec(item?.at?.repeat ?? "");
  const ownName = item ? nameOf(item, t).slice(0, 80) : "";
  const [when, setWhen] = useState<"time" | "event">(item?.on ? "event" : "time");
  const [title, setTitle] = useState(ownName);
  const [text, setText] = useState(item ? (item.at ?? item.on).text : "");
  // at a time
  const [does, setDoes] = useState<ReminderKind>(item?.at?.kind ?? "task");
  const [cadence, setCadence] = useState(known?.[1] ?? (item?.at ? "as is" : "daily"));
  const [time, setTime] = useState(known?.[3] ?? "09:00");
  const [weekday, setWeekday] = useState(known?.[1] === "weekly" && known[2] ? known[2] : "mon");
  const [day, setDay] = useState(known?.[1] === "monthly" && known[2] ? known[2] : "1");
  const [once, setOnce] = useState(() => defaultAt());
  // when something happens
  const kinds: Array<[TriggerKind, string]> = [
    ["mail", t("New mail")],
    ["watch", t("New mail, a changed event or something from the iPhone")],
    ["event", t("Before an event")],
    ["arrive", t("The iPhone arrives at a place")],
    ["leave", t("The iPhone leaves a place")],
    ["phone", t("The iPhone tells something")],
    ["device", t("A device comes online")],
    ["hook", t("Webhook")],
  ];
  const [kind, setKind] = useState<TriggerKind>(item?.on?.kind ?? kinds.find(([k]) => triggers.available[k])?.[0] ?? "hook");
  const [match, setMatch] = useState(item?.on?.match ?? "");
  const [lead, setLead] = useState(String(item?.on?.lead_minutes ?? 30));
  const [saving, setSaving] = useState(false);
  const [made, setMade] = useState<Trigger | null>(null);

  const place = kind === "arrive" || kind === "leave";
  const missing = when === "event" && !item && !triggers.available[kind];
  const template = !item && triggers.available.watch && !triggers.items.some((r) => r.status !== "cancelled" && r.kind === "watch" && !r.match);
  const repeat = cadence === "weekly" ? `weekly ${weekday} ${time}` : cadence === "monthly" ? `monthly ${day} ${time}` : `${cadence} ${time}`;
  // a name left as it was goes on following the text, or the language
  const named = title.trim() === ownName ? undefined : title.trim();
  const minutes = Math.min(1440, Math.max(0, Math.round(Number(lead) || 0)));

  const save = async (work: () => Promise<Trigger | Reminder>) => {
    setSaving(true);
    try {
      const saved = await work();
      if ("url" in saved && saved.kind === "hook" && saved.url && !item) setMade(saved);
      else {
        if (when === "time" && cadence === "once") toast(t("Set. You find it under Now."));
        onDone();
      }
    } catch (e) {
      toast((e as Error).message);
      setSaving(false);
    }
  };
  const submit = () => {
    const words = text.trim();
    if (!words || missing || saving) return;
    void save(() => {
      if (item?.at) return api.editReminder(item.at.id, { title: named, text: words, ...(cadence === "as is" || repeat === item.at.repeat ? {} : { repeat }) });
      if (item) return api.changeTrigger(item.on.id, { title: named, text: words, match: match.trim(), ...(kind === "event" ? { lead_minutes: minutes } : {}) });
      if (when === "event") return api.createTrigger({ kind, title: title.trim(), text: words, match: match.trim(), lead_minutes: minutes });
      return api.createReminder({ title: title.trim(), text: words, kind: does, ...(cadence === "once" ? { at: once.replace("T", " ") } : { repeat }) });
    });
  };

  const field = "h-9 rounded-xl bg-surface border border-border px-3 text-[13px] outline-none focus:border-accent";
  const wide = "mt-1 block w-full rounded-xl bg-surface border border-border px-3 py-2 text-[13.5px] outline-none focus:border-accent";
  if (made) {
    return (
      <div className="mb-2.5 space-y-2 rounded-2xl border border-border p-3">
        <div className="text-[13.5px] font-medium">{t("Webhook ready")}</div>
        <div className="text-[12.5px] text-muted">{t("POST anything to this URL and the work starts. The key is in the URL; share it only with the program that will call it.")}</div>
        <code className="block break-all rounded-xl bg-surface-2 px-3 py-2 text-[12px]">{made.url}</code>
        <div className="flex justify-end gap-2 pt-0.5">
          <button
            type="button"
            onClick={() => void navigator.clipboard.writeText(made.url ?? "").then(() => toast(t("Webhook URL copied")), () => toast(made.url ?? ""))}
            className="rounded-full px-3 py-1.5 text-[13px] text-accent font-medium"
          >
            {t("Copy")}
          </button>
          <button type="button" onClick={onDone} className="rounded-full bg-accent px-3.5 py-1.5 text-[13px] font-medium text-accent-fg">
            {t("Done")}
          </button>
        </div>
      </div>
    );
  }
  return (
    <form
      aria-label={item ? t("Edit: {text}", { text: ownName }) : t("New routine")}
      className="mb-2.5 space-y-2.5 rounded-2xl border border-border p-3 text-[12.5px]"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      {template && (
        <div className="rounded-xl bg-surface-2/60 px-3 py-2">
          <div className="text-[13.5px] font-medium">{t("Suggestion: {name}", { name: t("Mail and calendar watch") })}</div>
          <div className="text-muted">{t("Goes through each new mail and each changed event, does what can be taken back, and tells you only what matters. Quiet hours apply.")}</div>
          <button
            type="button"
            disabled={saving}
            onClick={() => void save(() => api.createTrigger({ kind: "watch", text: "", language: navigator.language }))}
            className="mt-1 font-medium text-accent disabled:opacity-50"
          >
            {t("Add this routine")}
          </button>
        </div>
      )}
      {!item && <Segment label={t("When it runs")} options={[["time", t("At a time")], ["event", t("When something happens")]]} value={when} onChange={(v) => setWhen(v as "time" | "event")} />}
      {when === "time" ? (
        <>
          <div className="flex flex-wrap gap-1.5">
            <select value={cadence} onChange={(e) => setCadence(e.target.value)} aria-label={t("How often")} className={field}>
              {cadence === "as is" && <option value="as is">{describeCadence(item?.at?.repeat ?? "")}</option>}
              <option value="daily">{t("Every day")}</option>
              <option value="weekdays">{t("Weekdays")}</option>
              <option value="weekly">{t("Weekly")}</option>
              <option value="monthly">{t("Monthly")}</option>
              {!item && <option value="once">{t("Once")}</option>}
            </select>
            {cadence === "weekly" && (
              <select value={weekday} onChange={(e) => setWeekday(e.target.value)} aria-label={t("Weekday")} className={field}>
                {DAYS.map((d, i) => (
                  <option key={d} value={d}>
                    {new Date(2024, 0, 1 + i).toLocaleDateString(intlLocale(), { weekday: "long" })}
                  </option>
                ))}
              </select>
            )}
            {cadence === "monthly" && (
              <select value={day} onChange={(e) => setDay(e.target.value)} aria-label={t("Day of the month")} className={field}>
                {Array.from({ length: 28 }, (_, i) => String(i + 1)).map((d) => (
                  <option key={d} value={d}>
                    {t("Day {d}", { d })}
                  </option>
                ))}
              </select>
            )}
            {cadence === "once" ? (
              <input type="datetime-local" value={once} onChange={(e) => setOnce(e.target.value)} aria-label={t("Date and time")} className={field} />
            ) : (
              cadence !== "as is" && <input type="time" required value={time} onChange={(e) => setTime(e.target.value)} aria-label={t("Time")} className={field} />
            )}
          </div>
          {!item && <Segment label={t("What it does")} options={[["task", t("Do it for me")], ["remind", t("Remind me")]]} value={does} onChange={(v) => setDoes(v as ReminderKind)} />}
        </>
      ) : (
        <>
          {item ? (
            <div className="text-muted">{describeTrigger({ kind, match: "", lead_minutes: minutes }, t)}</div>
          ) : (
            <select value={kind} onChange={(e) => setKind(e.target.value as TriggerKind)} aria-label={t("What has to happen")} className={field}>
              {kinds.map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </select>
          )}
          {missing && (
            <div role="status" className="text-rose-600 dark:text-rose-300">
              {kind === "mail"
                ? t("Connect a mailbox under Connections first.")
                : kind === "event"
                  ? t("Add a calendar under Connections first.")
                  : kind === "watch"
                    ? t("Connect a mailbox, a calendar or an iPhone first.")
                    : kind === "phone" || place
                      ? t("Sign in to this server on the iPhone first.")
                      : t("Join the hub under Devices first.")}
            </div>
          )}
          {kind === "event" && (
            <label className="block">
              {t("Minutes before")}
              <input type="number" min={0} max={1440} value={lead} onChange={(e) => setLead(e.target.value)} className={wide} />
            </label>
          )}
          {kind === "phone" && <div className="text-muted">{t("Add the action Tell Puck to a shortcut on the iPhone. What it says comes here.")}</div>}
          {place && <div className="text-muted">{t("A place gets its name on the iPhone: under Settings, Sources, Places, or in the chat there, such as: remember this place as Gym.")}</div>}
          <label className="block">
            {place ? t("Only this place (empty: every place with a name)") : kind === "hook" ? t("A name for this hook") : t("Only with these words (empty: always)")}
            <input value={match} maxLength={200} onChange={(e) => setMatch(e.target.value)} className={wide} />
          </label>
        </>
      )}
      <label className="block">
        {t("Name (empty: taken from the text)")}
        <input value={title} maxLength={80} onChange={(e) => setTitle(e.target.value)} className={wide} />
      </label>
      <label className="block">
        {t("What to do")}
        <textarea value={text} rows={5} maxLength={when === "event" ? 4000 : 2000} onChange={(e) => setText(e.target.value)} className={wide} />
      </label>
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} className="rounded-full px-3 py-1.5 text-[13px] text-muted">
          {t("Cancel")}
        </button>
        <button type="submit" disabled={saving || !text.trim() || missing} className="rounded-full bg-accent px-3.5 py-1.5 text-[13px] font-medium text-accent-fg disabled:opacity-50">
          {saving ? t("Saving…") : t("Save")}
        </button>
      </div>
    </form>
  );
}

function Segment({ label, options, value, onChange }: { label: string; options: Array<[string, string]>; value: string; onChange: (v: string) => void }) {
  return (
    <div role="group" aria-label={label} className="flex w-fit rounded-full bg-surface-2 p-0.5">
      {options.map(([v, label]) => (
        <button
          key={v}
          type="button"
          aria-pressed={value === v}
          onClick={() => onChange(v)}
          className={cx("rounded-full px-2.5 py-1 transition", value === v ? "bg-surface shadow-sm font-medium" : "text-muted")}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

/** An hour from now, on the next full hour, as datetime-local wants it (local time, no zone). */
function defaultAt(): string {
  const d = new Date(Date.now() + 60 * 60 * 1000);
  d.setMinutes(0, 0, 0);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

