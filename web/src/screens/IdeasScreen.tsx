import { Clock, Flag, Loader2, MessageCircle, RefreshCw } from "lucide-react";
import { useRef, useState } from "react";
import { TabHeader } from "../components/TabHeader";
import { getLocale, useLocale, useT } from "../i18n";
import { asIdea, catalogue } from "../ideas";
import { useStore } from "../store";
import type { Idea } from "../types";
import { relativeTime } from "../util";

const AREA_EMOJI: Record<string, string> = {
  planning: "🗓️", goals: "🎯", research: "🔍", money: "💰", health: "🌿", home: "🏠", learning: "📚", people: "👥", files: "📄", fun: "🎈",
};
/** how many of the built-in list are shown before the person asks for all */
const FEW = 5;

type Shown = Idea & { id: string; emoji: string };
interface Group {
  id: string;
  title: string;
  ideas: Shown[];
}

/** A few of the built-in ideas: the first of each section that is still open. */
export function someOf(sections: Group[], n: number): Shown[] {
  const out: Shown[] = [];
  for (let i = 0; out.length < n && sections.some((s) => s.ideas.length > i); i += 1) {
    out.push(...sections.flatMap((s) => (s.ideas[i] ? [s.ideas[i]] : [])));
  }
  return out.slice(0, n);
}

/**
 * What the agent could do for you: its own proposals, the same on every device; until it has
 * some, a few of the built-in list (contract C5). One taken up becomes a message, a routine or
 * a goal; one turned down does not come back, on any device.
 */
export function IdeasScreen() {
  const { state, changeRooms, openThread, openGoal, setTab, toast } = useStore();
  const [busy, setBusy] = useState(false);
  const [all, setAll] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const t = useT();
  const locale = useLocale();
  const ideas = state.rooms?.ideas;

  const own: Shown[] = (ideas?.ideas ?? []).map((idea) => ({ ...idea, emoji: AREA_EMOJI[idea.area ?? ""] ?? "💡" }));
  const answered = new Set(ideas?.answered ?? []);
  const sections: Group[] = catalogue(locale)
    .sections.map((s) => ({ id: s.id, title: s.title, ideas: s.ideas.map(asIdea).map((i) => ({ ...i, id: `cat:${i.id}` })).filter((i) => !answered.has(i.id)) }))
    .filter((s) => s.ideas.length > 0);
  const total = sections.reduce((n, s) => n + s.ideas.length, 0);
  const groups: Group[] = own.length > 0 ? [{ id: "own", title: "", ideas: own }] : all ? sections : [{ id: "few", title: "", ideas: someOf(sections, FEW) }];

  const change = async (body: { op: string; [key: string]: unknown }): Promise<string | null> => {
    setBusy(true);
    try {
      return await changeRooms(body);
    } catch (e) {
      toast((e as Error).message);
      return null;
    } finally {
      setBusy(false);
    }
  };
  // a built-in idea is only known here, so its words go along
  const about = (idea: Shown) => (idea.id.startsWith("cat:") ? { idea } : {});
  const accept = async (idea: Shown) => {
    const made = await change({ op: "idea_accept", id: idea.id, language: getLocale(), ...about(idea) });
    if (made === null) return;
    if (made.startsWith("goal:")) openGoal(made.slice(5));
    else if (made.startsWith("routine:")) {
      toast("The routine is set.");
      setTab("tasks", "routines");
    } else openThread("main");
  };
  const dismiss = async (idea: Shown) => {
    if ((await change({ op: "idea_dismiss", id: idea.id, ...about(idea) })) === null) return;
    toast("It will not come back.");
    list.current?.focus();
  };

  return (
    <div className="flex h-full flex-col">
      <TabHeader title={t("Ideas")}>
        <button
          type="button"
          onClick={() => void change({ op: "idea_refresh" })}
          disabled={busy || ideas?.busy}
          aria-label={t("Refresh ideas")}
          className="flex h-10 w-10 items-center justify-center rounded-full bg-surface text-fg shadow-[0_1px_4px_rgba(0,0,0,0.14)] disabled:opacity-60 dark:border dark:border-border dark:shadow-none"
        >
          {ideas?.busy ? <Loader2 size={20} className="animate-spin" /> : <RefreshCw size={19} />}
        </button>
      </TabHeader>
      <div ref={list} tabIndex={-1} className="flex-1 overflow-y-auto px-4 pb-6 outline-none">
        <p role="status" className="px-1 pb-2 text-[13px] text-muted">
          {ideas?.busy ? t("Thinking about what I could do for you…") : own.length > 0 ? t("From your goals, your memory and your chats. Written {when}.", { when: relativeTime(ideas?.generated_at) }) : t("A few things to start with. Your own suggestions come once I know you better.")}
        </p>
        {groups.map(({ id, title, ideas: rows }) => (
          <section key={id} className="pb-3">
            {title && <h2 className="px-1 pb-1.5 pt-3 text-[17px] font-semibold">{title}</h2>}
            <ul className="space-y-2">
              {rows.map((idea) => (
                <li key={idea.id}>
                  <IdeaCard idea={idea} level={title ? 3 : 2} busy={busy} onAccept={() => void accept(idea)} onDismiss={() => void dismiss(idea)} />
                </li>
              ))}
            </ul>
          </section>
        ))}
        {own.length === 0 && !all && total > FEW && (
          <button type="button" onClick={() => setAll(true)} className="px-1 py-2 text-[14px] font-medium text-accent">
            {t("Show all {n} ideas", { n: total })}
          </button>
        )}
      </div>
    </div>
  );
}

function IdeaCard({ idea, level, busy, onAccept, onDismiss }: { idea: Shown; level: 2 | 3; busy: boolean; onAccept: () => void; onDismiss: () => void }) {
  const t = useT();
  const Title = level === 2 ? "h2" : "h3";
  const kind = idea.kind === "routine" ? "routine" : idea.kind === "goal" ? "goal" : "chat";
  const Icon = kind === "routine" ? Clock : kind === "goal" ? Flag : MessageCircle;
  const becomes = kind === "routine" ? t("Becomes a routine, daily at {time}", { time: idea.time || "09:00" }) : kind === "goal" ? t("Becomes a goal") : t("Becomes a task in the chat");
  return (
    <article aria-label={idea.title} className="flex items-start gap-3 rounded-[18px] bg-surface-2/60 px-3.5 py-3">
      <span aria-hidden="true" className="w-9 shrink-0 text-center text-[26px] leading-8">{idea.emoji}</span>
      <div className="min-w-0 flex-1">
        <Title className="text-[16px] font-semibold leading-[22px]">{idea.title}</Title>
        {idea.detail && <p className="mt-0.5 text-[13.5px] leading-[19px]">{idea.detail}</p>}
        <p className="mt-1 flex items-center gap-1.5 text-[12.5px] text-muted">
          <Icon size={14} aria-hidden="true" /> {becomes}
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" disabled={busy} onClick={onAccept} aria-label={`${t("Do it")}: ${idea.title}`} className="rounded-full bg-accent px-3.5 py-1.5 text-[13.5px] font-medium text-accent-fg disabled:opacity-60">
            {t("Do it")}
          </button>
          <button type="button" disabled={busy} onClick={onDismiss} aria-label={`${t("Not interested")}: ${idea.title}`} className="rounded-full border border-border bg-surface px-3.5 py-1.5 text-[13.5px] font-medium disabled:opacity-60">
            {t("Not interested")}
          </button>
        </div>
      </div>
    </article>
  );
}
