import { Plus } from "lucide-react";
import { useRef, useState } from "react";
import { RequestError } from "../api";
import { MuseRoundButton } from "../components/MuseHeader";
import { TabHeader } from "../components/TabHeader";
import { ConfirmError, confirmByHand, whyNot } from "../confirm";
import { describeCadence } from "../goals";
import { localLabel, localReason, useT } from "../i18n";
import { useStore, type TasksView } from "../store";
import type { TaskRow, TaskSection } from "../types";
import { cx, relativeTime, timeShort } from "../util";
import { GoalsView } from "./GoalsScreen";
import { Segmented } from "./LibraryScreen";
import { RoutinesView } from "./Routines";

const VIEWS: TasksView[] = ["now", "goals", "routines"];

/** What the agent has to do, is doing and has done; the goals; what runs by itself. */
export function TasksScreen() {
  const { state, setTasksView } = useStore();
  const [creating, setCreating] = useState(false);
  const t = useT();
  const view = state.tasksView;
  return (
    <div className="flex h-full flex-col">
      <TabHeader title={t("Tasks")}>
        {view === "goals" && (
          <MuseRoundButton small onClick={() => setCreating(true)} label={t("New goal")}>
            <Plus size={22} />
          </MuseRoundButton>
        )}
      </TabHeader>
      <div className="shrink-0 px-4 pb-2.5 pt-1">
        <Segmented label={t("Tasks")} labels={[t("Now"), t("Goals"), t("Routines")]} selected={VIEWS.indexOf(view)} onSelect={(i) => setTasksView(VIEWS[i])} />
      </div>
      <div className="flex-1 overflow-y-auto">
        {view === "now" && <NowView />}
        {view === "goals" && <GoalsView creating={creating} setCreating={setCreating} />}
        {view === "routines" && <RoutinesView />}
      </div>
    </div>
  );
}

const SECTIONS: Array<{ id: TaskSection; title: string }> = [
  { id: "waiting", title: "Waiting for you" },
  { id: "running", title: "Running now" },
  { id: "planned", title: "Planned or waiting" },
  { id: "done", title: "Done" },
];

type Change = { op: string; [key: string]: unknown };
interface TaskAction {
  label: string;
  primary?: boolean;
  /** what the server is asked to do, and what to say once it is done */
  change?: Change;
  said?: string;
  go?: () => void;
}

/** The overview, in the same order on every device; an empty section is left out. */
export function NowView() {
  const { state, changeRooms, openThread, openGoal, toast } = useStore();
  const [busy, setBusy] = useState("");
  const top = useRef<HTMLDivElement>(null);
  const t = useT();
  const tasks = state.rooms?.tasks;
  if (!tasks) return <p className="px-8 py-10 text-center text-[14px] text-muted">{t("Loading…")}</p>;

  const run = async (row: TaskRow, action: TaskAction) => {
    if (!action.change) return action.go?.();
    const handed = row.by_hand && action.change.approved === true;
    const from = handed ? (document.activeElement as HTMLElement | null) : null;
    setBusy(row.id);
    try {
      const byHand = handed ? await confirmByHand(row.id) : "plain";
      if (byHand === "left") {
        // the buttons were off while the dialog was open
        window.setTimeout(() => (from?.isConnected ? from : top.current)?.focus());
        return;
      }
      if (byHand === "plain") await changeRooms(action.change);
      if (action.said) toast(action.said);
      // the row is gone or has moved: a keyboard or a screen reader goes on from the top of the list
      top.current?.focus();
    } catch (e) {
      toast(e instanceof ConfirmError ? whyNot(e, t) : (e as Error).message);
      if (e instanceof RequestError && e.status === 410) top.current?.focus(); // its row goes away
    } finally {
      setBusy("");
    }
  };

  const actionsOf = (row: TaskRow): TaskAction[] => {
    const out: TaskAction[] = [];
    if (row.kind === "approval") {
      out.push({ label: "Yes", primary: true, change: { op: "approval_decide", id: row.id, approved: true }, said: "Allowed" });
      out.push({ label: "No", change: { op: "approval_decide", id: row.id, approved: false }, said: "Declined" });
    } else if (row.kind === "proposal") {
      out.push({ label: "Use the new plan", primary: true, change: { op: "proposal_decide", id: row.id, approved: true }, said: "Plan updated" });
      out.push({ label: "Keep my plan", change: { op: "proposal_decide", id: row.id, approved: false }, said: "Kept your plan" });
    } else if (row.state === "running" && row.thread) {
      out.push({ label: "Stop", change: { op: "task_stop", thread: row.thread, at: row.at }, said: "Stopped" });
    } else if (row.routine_id) {
      if (row.state !== "paused") out.push({ label: "Run now", change: { op: "routine_run", id: row.routine_id }, said: "Started" });
      out.push(
        row.state === "paused"
          ? { label: "Resume", change: { op: "routine_change", id: row.routine_id, paused: false } }
          : { label: "Pause", change: { op: "routine_change", id: row.routine_id, paused: true } },
      );
      if (!row.repeat) out.push({ label: "Delete", change: { op: "routine_delete", id: row.routine_id }, said: "Deleted" });
    } else if (row.kind === "step" && row.state === "planned") {
      out.push({ label: "Work on it now", change: { op: "goal_run", id: row.goal_id }, said: "Started" });
    }
    if (row.thread && row.state !== "planned" && row.state !== "paused") {
      out.push({ label: row.kind === "question" ? "Answer in the chat" : "Open in chat", primary: row.kind === "question" || row.kind === "hold", go: () => (row.kind === "question" ? openThread(row.thread, row.event) : openThread(row.thread)) });
    }
    if (row.goal_id) out.push({ label: "Show the goal", go: () => openGoal(row.goal_id) });
    return out;
  };

  const sections = SECTIONS.filter((s) => tasks[s.id].length > 0);
  return (
    <div ref={top} tabIndex={-1} className="px-4 pb-6 outline-none">
      {sections.length === 0 && <p className="px-4 py-10 text-center text-[14px] text-muted">{t("Nothing to do right now. What you ask for and what runs by itself shows up here.")}</p>}
      {sections.map((s) => (
        <section key={s.id} aria-labelledby={`tasks-${s.id}`} className="pb-4">
          <h2 id={`tasks-${s.id}`} className="flex items-center gap-2 px-1 pb-1.5 pt-2 text-[17px] font-semibold">
            {s.id === "waiting" && <span aria-hidden="true" className="h-2.5 w-2.5 rounded-full bg-waiting" />}
            {t(s.title)}
          </h2>
          <ul className="space-y-2">
            {tasks[s.id].map((row) => (
              <li key={row.id}>
                <Task row={row} actions={actionsOf(row)} busy={busy !== ""} onAction={(a) => void run(row, a)} />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

const KIND: Partial<Record<TaskRow["kind"], string>> = {
  approval: "Approval",
  question: "Question",
  hold: "Your turn",
  proposal: "Changed plan",
  routine: "Routine",
  reminder: "Reminder",
};

function Task({ row, actions, busy, onAction }: { row: TaskRow; actions: TaskAction[]; busy: boolean; onAction: (a: TaskAction) => void }) {
  const t = useT();
  const title = row.title ? localLabel(row.title) : t("This needs you");
  const chat = row.thread ? (row.thread === "main" ? t("Main chat") : row.thread_title) : "";
  const at = row.at ?? "";
  const when =
    row.state === "paused" ? t("Paused")
    : row.state === "queued" ? (row.asks ? t("Has a question, after the one that is open") : row.held ? t("Waits for its model") : t("Next in line"))
    : row.state === "waiting_for" ? t("Waiting for this") + (at ? `, ${t("asks again {when}", { when: timeShort(at) })}` : "")
    : row.state === "failed" ? `${t("Did not work")}, ${relativeTime(at)}`
    : row.state === "stopped" ? `${t("Stopped")}, ${relativeTime(at)}`
    : row.state === "planned" ? timeShort(at)
    : row.state === "elsewhere" ? t("On {device}", { device: row.detail })
    : relativeTime(at);
  const facts = [
    row.goal ? t("For the goal “{goal}”", { goal: row.goal }) : "",
    KIND[row.kind] ? t(KIND[row.kind]!) : "",
    row.risk === "sensitive" ? t("sensitive") : "",
    when,
    row.repeat ? describeCadence(row.repeat) : "",
    row.kind === "step" || row.state === "planned" ? "" : chat,
  ].filter(Boolean);
  const detail =
    row.state === "elsewhere" ? ""
    : row.kind === "approval" ? [row.purpose ? localLabel(row.purpose) : "", ...row.detail.split("\n").map(localReason)].filter((x, i, all) => x && !(i === 0 && row.goal) && all.indexOf(x) === i).concat(row.covers ? t(row.covers === "task" ? "A yes holds for this task and this kind of step." : "A yes counts for this one step.") : []).join("\n")
    : row.detail;
  const id = `task-${row.id}`;
  return (
    <article aria-labelledby={id} className={cx("rounded-[18px] bg-surface-2/60 px-3.5 py-3", row.state === "waiting" && "ring-1 ring-waiting/70")}>
      <h3 id={id} className="break-words text-[15px] font-semibold leading-snug">{title}</h3>
      <p className="mt-0.5 text-[12.5px] text-muted">{facts.join(" · ")}</p>
      {detail && <p className="mt-1 line-clamp-6 whitespace-pre-line break-words text-[13.5px] leading-snug">{detail}</p>}
      {actions.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-2">
          {actions.map((a) => (
            <button
              key={a.label}
              type="button"
              disabled={busy}
              onClick={() => onAction(a)}
              aria-label={`${t(a.label)}: ${title}`}
              className={cx("rounded-full px-3.5 py-1.5 text-[13.5px] font-medium disabled:opacity-60", a.primary ? "bg-accent text-accent-fg" : "border border-border bg-surface")}
            >
              {t(a.label)}
            </button>
          ))}
        </div>
      )}
    </article>
  );
}
