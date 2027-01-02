import { ChevronDown, ChevronUp } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import { useStore } from "../store";
import type { PuckSource, Reach, SourceGroup, SourcesView } from "../types";
import { inputCls, primaryBtn } from "./Form";

type Words = ReturnType<typeof useT>;
/** by the id of a source, or `group:` and that of a group */
type Picked = Record<string, Reach | "group">;

const GROUPS: Record<string, string> = {
  mail: "Mail",
  calendar: "Calendar and contacts",
  messages: "Private messages",
  phone: "iPhone",
  home: "At home",
  other: "Other services",
};
const SOURCES: Record<string, string> = {
  mail: "Mailboxes",
  calendar: "Calendars",
  contacts: "Contacts",
  "phone.photos": "Photos",
  "phone.location": "Location",
  "phone.movement": "Movement",
  "phone.health": "Health",
  "phone.homekit": "HomeKit",
  "phone.calendar": "Calendar and reminders",
  "phone.clipboard": "Clipboard",
  "phone.shortcuts": "Shortcuts",
};
const LEVELS: [Reach, string][] = [
  ["automatic", "Automatically"],
  ["on_request", "Only on request"],
  ["off", "Off"],
];

const levelName = (reach: Reach, t: Words): string => t(LEVELS.find(([r]) => r === reach)?.[1] ?? reach);
const groupName = (id: string, t: Words): string => (GROUPS[id] ? t(GROUPS[id]) : id);
export const sourceName = (source: Pick<PuckSource, "id" | "name">, t: Words): string =>
  SOURCES[source.id] ? t(SOURCES[source.id]) : source.name || source.id;

const restingOf = (s: PuckSource, t: Words): string[] => (s.resting ?? []).map((title) => title || t("Mail and calendar watch"));

/** What Puck may read, and when: a level for each group, and for one source where it differs. */
export function SourcesCard({ version }: { version: number }) {
  const { state, toast } = useStore();
  const t = useT();
  const [view, setView] = useState<SourcesView | null>(null);
  /** what was picked and is not answered yet; the pickers stay usable meanwhile */
  const [picked, setPicked] = useState<Picked>({});
  const waiting = useRef(new Map<string, () => Promise<SourcesView>>());
  const sending = useRef(false);
  const title = useRef<HTMLHeadingElement>(null);
  const name = state.profile?.name ?? "Puck";

  useEffect(() => {
    let live = true;
    api.sources().then((v) => { if (live) setView(v); }).catch((e) => { if (live) toast((e as Error).message); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version]);

  /** One request at a time, in the order of the picks; of several for one picker the last counts. */
  const act = async (id: string, work: () => Promise<SourcesView>) => {
    waiting.current.set(id, work);
    if (sending.current) return;
    sending.current = true;
    for (let next; (next = waiting.current.entries().next().value);) {
      const [key, send] = next;
      waiting.current.delete(key);
      try { setView(await send()); }
      catch (e) {
        toast((e as Error).message);
        // it may have been saved all the same
        await api.sources().then(setView).catch(() => undefined);
      }
      if (!waiting.current.has(key)) setPicked(({ [key]: _, ...rest }) => rest);
    }
    sending.current = false;
  };
  const choose = (id: string, reach: Reach | "group") => {
    setPicked((p) => ({ ...p, [id]: reach }));
    void act(id, () => api.setSource(id, reach));
  };
  const understood = () => {
    title.current?.focus(); // the button goes
    void act("seen", api.sourcesSeen);
  };
  const keep = (days: number, gone: number) => {
    const ask = gone === 1 ? t("1 entry is older and is deleted at once.") : t("{n} entries are older and are deleted at once.", { n: gone });
    if (gone === 0 || window.confirm(ask)) void act("keep", () => api.keepPhoneEvents(days));
  };
  const forget = (source: PuckSource) => {
    if (!window.confirm(t("Delete what the iPhone told here ({name})?", { name: sourceName(source, t) }))) return;
    title.current?.focus(); // the button goes
    void act(`forget:${source.id}`, () => api.forgetSource(source.id));
  };
  if (!view?.groups.length) return null;
  const all = view.groups.flatMap((g) => g.sources);
  const taken = all.filter((s) => view.taken.includes(s.id));
  const resting = [...new Set(taken.flatMap((s) => restingOf(s, t)))];
  return (
    <section aria-labelledby="what-puck-uses" className="space-y-3 rounded-3xl border border-border/70 bg-surface px-4 py-3.5 shadow-sm">
      <h2 id="what-puck-uses" ref={title} tabIndex={-1} className="text-[15px] font-semibold outline-none">{t("What {name} uses", { name })}</h2>
      <p className="text-[12.5px] text-muted">
        {t("Automatically: also for routines, the Feed and its own thinking. Only on request: when you ask in the chat or on a call, and what it reads stays in that conversation. Off: not at all. This is about reading; sending, buying and deleting are asked about as before.")}
      </p>
      {taken.length > 0 && (
        <div role="status" className="space-y-2 rounded-2xl bg-surface-2 px-3.5 py-3 text-[13px]">
          <p>
            {t("You had switched off the background check for this, so it is now read only on request: {names}.", { names: taken.map((s) => sourceName(s, t)).join(", ") })}
            {resting.length > 0 && ` ${t("These routines rest because of it: {names}.", { names: resting.join(", ") })}`}
          </p>
          <button type="button" onClick={understood} className={primaryBtn}>{t("Understood")}</button>
        </div>
      )}
      {view.groups.map((g) => (
        <Group key={g.id} group={g} picked={picked} choose={choose} forget={forget}>
          {g.id === "phone" && view.keep && <Keep keep={view.keep} onKeep={keep} />}
        </Group>
      ))}
    </section>
  );
}

const KEEP: [number, string][] = [[0, "Not at all"], [7, "7 days"], [30, "30 days"], [365, "1 year"], [-1, "Always"]];

/** For how long what the iPhone told by itself stays. */
function Keep({ keep, onKeep }: { keep: NonNullable<SourcesView["keep"]>; onKeep: (days: number, gone: number) => void }) {
  const t = useT();
  const id = useId();
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={id} className="min-w-32 flex-1 text-[13.5px]">{t("Keep what the iPhone told")}</label>
        <select id={id} value={keep.days} aria-describedby={`${id}-hint`} className={`${inputCls} !w-auto max-w-full`}
          onChange={(e) => onKeep(Number(e.target.value), keep.would_go[e.target.value] ?? 0)}>
          {KEEP.map(([days, words]) => <option key={days} value={days}>{t(words)}</option>)}
        </select>
      </div>
      <p id={`${id}-hint`} className="text-[12px] text-muted">{t("On your own server. Not at all: a routine still hears of it, then it is deleted. What a routine wrote about it stays in its chat.")}</p>
    </div>
  );
}

function Group({ group, picked, choose, forget, children }: {
  group: SourceGroup;
  picked: Picked;
  choose: (id: string, reach: Reach | "group") => void;
  forget: (source: PuckSource) => void;
  children?: ReactNode;
}) {
  const t = useT();
  const [open, setOpen] = useState(group.sources.some((s) => s.own !== "group"));
  const list = useId();
  const title = groupName(group.id, t);
  const all = `group:${group.id}`;
  const reach = (picked[all] ?? group.reach) as Reach;
  return (
    <div className="space-y-2 border-t border-border/70 pt-3">
      <Level title={title} heading value={reach} onChange={(level) => choose(all, level)} />
      <button type="button" aria-expanded={open} aria-controls={list} onClick={() => setOpen(!open)} className="flex items-center gap-1 text-[13px] text-muted">
        {t("Single sources: {names}", { names: group.sources.map((s) => sourceName(s, t)).join(", ") })}
        {open ? <ChevronUp size={15} className="shrink-0" /> : <ChevronDown size={15} className="shrink-0" />}
      </button>
      <ul id={list} hidden={!open} className="space-y-3 pl-3">
        {group.sources.map((s) => (
          <li key={s.id}>
            <Level title={sourceName(s, t)} value={picked[s.id] ?? s.own} group={reach} notes={notesOf(s, t)} onChange={(level) => choose(s.id, level)} />
            {!!s.kept && (
              <button type="button" onClick={() => forget(s)} className="mt-1 text-[12.5px] text-accent">
                {t("Delete what was told: {name} ({n})", { name: sourceName(s, t), n: s.kept })}
              </button>
            )}
          </li>
        ))}
      </ul>
      {children}
      {group.id === "phone" && (
        <p className="text-[12.5px] text-muted">{t("While Puck is closed on the iPhone, what your shortcuts tell Puck arrives all the same, and so do places once you allow them in the background there. Puck can then also ask the iPhone for the location, movement, health and the calendar. iOS decides whether that works, and the iPhone has to be set to get notifications from Puck. What iOS does not allow Puck stays shut, whatever is chosen here.")}</p>
      )}
    </div>
  );
}

function notesOf(s: PuckSource, t: Words): string[] {
  const notes: string[] = [];
  if (s.resting?.length) notes.push(t("These routines rest because of it: {names}.", { names: restingOf(s, t).join(", ") }));
  if (s.exceptions?.length) notes.push(t("A rule of its own in config.toml: {names}.", { names: s.exceptions.join(", ") }));
  if (s.reads === false) notes.push(t("This service does not say which of its tools read messages. They count under Other services."));
  return notes;
}

function Level({ title, heading = false, value, group, notes = [], onChange }: {
  title: string;
  heading?: boolean;
  value: Reach | "group";
  /** the level of its group, for one source */
  group?: Reach;
  notes?: string[];
  onChange: (reach: Reach) => void;
}) {
  const t = useT();
  const id = useId();
  const label = <label htmlFor={id}>{title}</label>;
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        {heading
          ? <h3 className="min-w-32 flex-1 text-[14px] font-medium">{label}</h3>
          : <div className="min-w-32 flex-1 text-[13.5px]">{label}</div>}
        <select id={id} value={value} aria-describedby={notes.length ? `${id}-notes` : undefined}
          onChange={(e) => onChange(e.target.value as Reach)} className={`${inputCls} !w-auto max-w-full`}>
          {group && <option value="group">{t("Like the group ({level})", { level: levelName(group, t) })}</option>}
          {LEVELS.map(([reach, words]) => <option key={reach} value={reach}>{t(words)}</option>)}
        </select>
      </div>
      {notes.length > 0 && <p id={`${id}-notes`} className="text-[12px] text-muted">{notes.join(" ")}</p>}
    </div>
  );
}
