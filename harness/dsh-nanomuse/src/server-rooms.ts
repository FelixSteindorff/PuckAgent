/**
 * The rooms of the account's always-on runtime, the same on every device: what it has to do,
 * is doing and has done, its ideas, its standing instructions and the saved Feed posts
 * (`GET /v1/me/rooms`), and its files (`GET /v1/me/files`). The `plan` document says when to
 * look again; every change is an `op` of `POST /v1/me/plan`.
 */
export type TaskSection = 'waiting' | 'running' | 'planned' | 'done'
export const TASK_SECTIONS: readonly TaskSection[] = ['waiting', 'running', 'planned', 'done']

export interface ServerTask {
  id: string
  /** approval, question, hold, proposal, step, routine, reminder, event, chat */
  kind: string
  title: string
  detail: string
  purpose: string
  goalId: string
  goal: string
  /** ISO time; '' for none */
  at: string
  /** waiting, running, elsewhere, queued, planned, paused, waiting_for, done, failed, stopped */
  state: string
  thread: string
  threadTitle: string
  /** The conversation as the devices know it: `main` or its sync id; '' when it is not synced. */
  chat: string
  sensitive: boolean
  routineId: string
  repeat: string
}

export interface ServerIdea {
  id: string
  title: string
  detail: string
  /** chat, routine or goal: what it becomes */
  kind: string
  time: string
}

/** A routine that runs when something happens. */
export interface ServerTrigger {
  id: string
  /** '' for a watch nobody named */
  title: string
  paused: boolean
  kind: string
  match: string
  text: string
  leadMinutes: number
}

export interface ServerPost {
  id: string
  title: string
  body: string
  area: string
  ts: string
}

export interface ServerRooms {
  stamp: string
  tasks: Record<TaskSection, ServerTask[]>
  ideas: { generatedAt: string; busy: boolean; items: ServerIdea[]; answered: string[] }
  triggers: { items: ServerTrigger[]; available: Record<string, boolean> }
  posts: ServerPost[]
}

export interface ServerFile {
  path: string
  name: string
  size: number
  modified: string
  /** artifact, media or space */
  kind: string
  starred: boolean
  threadTitle: string
  chat: string
}

type Row = Record<string, unknown>
const text = (value: unknown, max: number): string => (typeof value === 'string' ? value.slice(0, max) : '')
const record = (value: unknown): Row => (value && typeof value === 'object' && !Array.isArray(value) ? (value as Row) : {})
const rows = (value: unknown, max: number): Row[] => (Array.isArray(value) ? value.filter((row): row is Row => row !== null && typeof row === 'object').slice(0, max) : [])

function task(r: Row): ServerTask {
  return {
    id: text(r.id, 120), kind: text(r.kind, 20), title: text(r.title, 400), detail: text(r.detail, 2000), purpose: text(r.purpose, 300),
    goalId: text(r.goal_id, 80), goal: text(r.goal, 200), at: text(r.at, 40), state: text(r.state, 20), thread: text(r.thread, 120),
    threadTitle: text(r.thread_title, 200), chat: text(r.chat, 80), sensitive: r.risk === 'sensitive', routineId: text(r.routine_id, 80), repeat: text(r.repeat, 60),
  }
}

/** Read the answer; a part that is missing or damaged is empty. */
export function parseServerRooms(value: unknown): ServerRooms {
  const raw = record(value)
  const [tasks, ideas, triggers] = [record(raw.tasks), record(raw.ideas), record(raw.triggers)]
  return {
    stamp: text(raw.stamp, 80),
    tasks: Object.fromEntries(TASK_SECTIONS.map((s) => [s, rows(tasks[s], 200).map(task).filter((t) => t.id)])) as Record<TaskSection, ServerTask[]>,
    ideas: {
      generatedAt: text(ideas.generated_at, 40), busy: ideas.busy === true,
      items: rows(ideas.ideas, 20).map((i) => ({ id: text(i.id, 80), title: text(i.title, 200), detail: text(i.detail, 1000), kind: text(i.kind, 20), time: text(i.time, 5) })).filter((i) => i.id && i.title),
      answered: (Array.isArray(ideas.answered) ? ideas.answered : []).filter((i): i is string => typeof i === 'string').slice(0, 400),
    },
    triggers: {
      items: rows(triggers.items, 100).map((t) => ({ id: text(t.id, 80), title: text(t.title, 80), paused: t.status === 'paused', kind: text(t.kind, 20), match: text(t.match, 200), text: text(t.text, 4000), leadMinutes: Number(t.lead_minutes) || 0 })).filter((t) => t.id),
      available: Object.fromEntries(Object.entries(record(triggers.available)).map(([k, v]) => [k, v === true])),
    },
    posts: rows(raw.posts, 200).map((p) => ({ id: text(p.id, 80), title: text(p.title, 200), body: text(p.body, 8000), area: text(p.area, 40), ts: text(p.ts, 40) })).filter((p) => p.id && p.title),
  }
}

export function parseServerFiles(value: unknown): ServerFile[] {
  return rows(record(value).files, 2000)
    .map((f) => ({ path: text(f.path, 1000), name: text(f.name, 300), size: Number(f.size) || 0, modified: text(f.modified, 40), kind: text(f.kind, 20), starred: f.starred === true, threadTitle: text(f.thread_title, 200), chat: text(f.chat, 80) }))
    .filter((f) => f.path && f.name)
}

/** Every routine in one order: running ones first, those at a time before those on an event, the paused ones last. */
export function inOrder<A extends { paused: boolean }, B extends { paused: boolean }>(timed: A[], events: B[]): (A | B)[] {
  const all = [...timed, ...events]
  return [...all.filter((r) => !r.paused), ...all.filter((r) => r.paused)]
}
