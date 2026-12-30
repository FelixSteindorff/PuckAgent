/**
 * What the account's always-on runtime keeps for every device, in this app's rooms: the
 * overview of tasks (*Now*), its standing instructions, its ideas, its files and the saved
 * Feed posts. The host reads them (`src/server-rooms.ts`); every change goes to the server,
 * and the answer comes back to all devices alike. Each row is one element with named buttons.
 */
import { createElement as h, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { TASK_SECTIONS, type ServerFile, type ServerIdea, type ServerRooms, type ServerTask, type TaskSection } from '../server-rooms.ts'
import { failureText, type Translate } from './api.ts'
import type { Words } from './locales.ts'
import { nav, roomsCall, useRooms, type Idea } from './rooms.ts'
import { ago, Empty, Markdown, Sheet } from './ui.tsx'
import { IconBulb, IconFolder, IconRefresh } from './icons.tsx'
import { cadenceWords, change, when } from './ServerPlan.tsx'
import { IDEAS_PANEL } from './panels.ts'
import { num } from './numbers.ts'

type Change = { op: string; [key: string]: unknown }

/** A chat of the server, opened beside the room. */
export function openServerChat(chat: string, panel: string): Promise<void> {
  return roomsCall<{ sessionId: string }>('server/chat', { chat }).then(({ sessionId }) => { nav.split(panel); nav.openSession(sessionId) })
}

/** The buttons that switch a room's view. */
export function Tabs<T extends string>({ label, items, selected, onSelect }: { label: string; items: { id: T; label: string }[]; selected: T; onSelect(id: T): void }): ReactNode {
  return h('div', { className: 'nm-seg nm-sr-tabs', role: 'group', 'aria-label': label },
    items.map((item) => h('button', { key: item.id, type: 'button', className: `nm-seg-btn nm-seg-text${item.id === selected ? ' nm-active' : ''}`, 'aria-pressed': item.id === selected, onClick: () => onSelect(item.id) }, item.label)))
}

/** One change at a time; what came of it is said once, and the focus goes on from the list. */
export function useChange(t: Translate) {
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState('')
  const [error, setError] = useState('')
  const top = useRef<HTMLDivElement | null>(null)
  const run = async (work: () => Promise<unknown>, done = ''): Promise<boolean> => {
    if (busy) return false
    setBusy(true)
    setSaid('')
    setError('')
    try {
      await work()
      setSaid(done)
      top.current?.focus()
      return true
    } catch (err) {
      setError(failureText(t, err))
      return false
    } finally {
      setBusy(false)
    }
  }
  const status = h('div', null,
    h('p', { className: said ? 'nm-room-toast' : 'nm-sr-quiet', role: 'status' }, said),
    error ? h('div', { className: 'nm-room-error', role: 'alert' }, error) : null)
  return { busy, run, top, status }
}

const SECTION_TITLE: Record<TaskSection, Words> = { waiting: 'srWaiting', running: 'srRunning', planned: 'srPlanned', done: 'srDone' }
const KIND: Record<string, Words> = { approval: 'srApproval', question: 'srQuestion', hold: 'srYourTurn', proposal: 'srChangedPlan', routine: 'srRoutine', reminder: 'srReminder' }

interface TaskAction { label: Words; primary?: boolean; change?: Change; said?: Words; go?: () => void | Promise<void> }

/** What a row offers, the same on every device. */
export function taskActions(row: ServerTask, go: { chat(chat: string): Promise<void>; goal(): void }): TaskAction[] {
  const out: TaskAction[] = []
  if (row.kind === 'approval') {
    out.push({ label: 'srAllow', primary: true, change: { op: 'approval_decide', id: row.id, approved: true }, said: 'srAllowed' })
    out.push({ label: 'srDecline', change: { op: 'approval_decide', id: row.id, approved: false }, said: 'srDeclined' })
  } else if (row.kind === 'proposal') {
    out.push({ label: 'srUsePlan', primary: true, change: { op: 'proposal_decide', id: row.id, approved: true }, said: 'srPlanUpdated' })
    out.push({ label: 'srKeepPlan', change: { op: 'proposal_decide', id: row.id, approved: false }, said: 'srPlanKept' })
  } else if (row.state === 'running' && row.thread) {
    out.push({ label: 'srStop', change: { op: 'task_stop', thread: row.thread }, said: 'srStopped' })
  } else if (row.routineId) {
    const paused = row.state === 'paused'
    if (!paused) out.push({ label: 'srRunNow', change: { op: 'routine_run', id: row.routineId }, said: 'srStarted' })
    out.push({ label: paused ? 'planResume' : 'planPause', change: { op: 'routine_change', id: row.routineId, paused: !paused } })
    if (!row.repeat) out.push({ label: 'srDelete', change: { op: 'routine_delete', id: row.routineId }, said: 'srDeleted' })
  } else if (row.kind === 'step' && row.state === 'planned') {
    out.push({ label: 'planWorkNow', change: { op: 'goal_run', id: row.goalId }, said: 'srStarted' })
  }
  if (row.chat && row.state !== 'planned' && row.state !== 'paused') {
    out.push({ label: row.kind === 'question' ? 'srAnswer' : 'srOpenChat', primary: row.kind === 'question' || row.kind === 'hold', go: () => go.chat(row.chat) })
  }
  if (row.goalId) out.push({ label: 'srShowGoal', go: go.goal })
  return out
}

/** The overview, in the same order on every device; an empty section is left out. */
export function NowView({ t, rooms, lang, panel, onGoals }: { t: Translate; rooms: ServerRooms; lang: string; panel: string; onGoals(): void }): ReactNode {
  const { busy, run, top, status } = useChange(t)
  const sections = TASK_SECTIONS.filter((s) => rooms.tasks[s].length > 0)
  const act = (a: TaskAction) => void run(async () => { await (a.change ? change(a.change) : a.go?.()) }, a.said ? t(a.said) : '')
  return h('div', { ref: top, tabIndex: -1, className: 'nm-sr-list' }, status,
    sections.length === 0 ? h('p', { className: 'nm-empty-sub' }, t('srNothing')) : null,
    sections.map((s) => h('section', { key: s, 'aria-labelledby': `nm-tasks-${s}` },
      h('h2', { id: `nm-tasks-${s}`, className: 'nm-room-h2' }, s === 'waiting' ? h('span', { className: 'nm-sr-dot', 'aria-hidden': true }) : null, t(SECTION_TITLE[s])),
      h('ul', { className: 'nm-sr-rows' }, rooms.tasks[s].map((row) => h('li', { key: row.id }, h(Row, {
        id: `nm-task-${row.id}`, title: row.title || t('srNeedsYou'), waiting: row.state === 'waiting', facts: taskFacts(t, row, lang),
        text: row.state === 'elsewhere' ? '' : [row.kind === 'approval' ? row.purpose : '', row.detail].filter(Boolean).join('\n'), busy,
        actions: taskActions(row, { chat: (chat) => openServerChat(chat, panel), goal: onGoals }).map((a) => ({ label: t(a.label), primary: a.primary === true, onClick: () => act(a) })),
      }))))) ))
}

function taskFacts(t: Translate, row: ServerTask, lang: string): string[] {
  const at = Date.parse(row.at)
  const past = Number.isNaN(at) ? '' : ago(t, at)
  const state = row.state === 'paused' ? t('serverPlanPaused')
    : row.state === 'queued' ? t('srQueued')
    : row.state === 'waiting_for' ? [t('srWaitingFor'), row.at ? t('srAsksAgain', { when: when(row.at, lang) }) : ''].filter(Boolean).join(', ')
    : row.state === 'failed' ? [t('srFailed'), past].filter(Boolean).join(', ')
    : row.state === 'stopped' ? [t('srStopped'), past].filter(Boolean).join(', ')
    : row.state === 'planned' ? when(row.at, lang)
    : row.state === 'elsewhere' ? t('srElsewhere', { device: row.detail })
    : past
  return [
    row.goal ? t('srForGoal', { goal: row.goal }) : '', KIND[row.kind] ? t(KIND[row.kind]!) : '', row.sensitive ? t('srSensitive') : '', state,
    row.repeat ? cadenceWords(t, row.repeat, lang) : '', row.kind === 'step' || row.state === 'planned' ? '' : row.thread === 'main' ? t('srMainChat') : row.threadTitle,
  ].filter(Boolean)
}

/** One row: what it is, the facts about it, its text and its buttons. */
export function Row({ id, title, facts, text, waiting, busy, actions, children }: { id: string; title: string; facts: string[]; text?: string; waiting?: boolean; busy: boolean; actions: { label: string; primary?: boolean; pressed?: boolean; onClick(): void }[]; children?: ReactNode }): ReactNode {
  return h('article', { className: `nm-sr-row${waiting ? ' nm-waiting' : ''}`, 'aria-labelledby': id },
    h('h3', { id, className: 'nm-goal-title' }, title),
    facts.length ? h('p', { className: 'nm-sr-facts' }, facts.join(' · ')) : null,
    text ? h('p', { className: 'nm-sr-text' }, text) : null,
    actions.length || children ? h('div', { className: 'nm-sr-actions' },
      actions.map((a) => h('button', { key: a.label, type: 'button', disabled: busy, className: `nm-pill nm-pill-sm${a.primary ? '' : ' nm-pill-ghost'}`, 'aria-pressed': a.pressed, 'aria-label': `${a.label}: ${title}`, onClick: a.onClick }, a.label)), children) : null)
}

// ---- ideas -----------------------------------------------------------------------------

/** How many of the built-in list are shown before the person asks for all. */
const FEW = 5

/** The first open ones of each section in turn, so that a few show the breadth. */
export function fewIdeas(items: Idea[], n = FEW): Idea[] {
  const groups = [...new Set(items.map((i) => i.group))].map((g) => items.filter((i) => i.group === g))
  const out: Idea[] = []
  for (let i = 0; out.length < n && groups.some((g) => g.length > i); i++) out.push(...groups.flatMap((g) => (g[i] ? [g[i]!] : [])))
  return out.slice(0, n)
}

/** The server's own proposals; until it has some, a few of the built-in list. */
export function ServerIdeas({ t, rooms, catalogue }: { t: Translate; rooms: ServerRooms; catalogue: Idea[] }): ReactNode {
  const { busy, run, top, status } = useChange(t)
  const [all, setAll] = useState(false)
  const { items: own, answered, busy: thinking, generatedAt } = rooms.ideas
  const open = catalogue.filter((i) => !i.dismissed && !answered.includes(`cat:${i.id}`))
  const shown: { group: string; ideas: { id: string; idea: ServerIdea | Idea }[] }[] = own.length
    ? [{ group: '', ideas: own.map((idea) => ({ id: idea.id, idea })) }]
    : all ? [...new Set(open.map((i) => i.group))].map((group) => ({ group, ideas: open.filter((i) => i.group === group).map((idea) => ({ id: `cat:${idea.id}`, idea })) }))
      : [{ group: '', ideas: fewIdeas(open).map((idea) => ({ id: `cat:${idea.id}`, idea })) }]
  // a built-in idea is only known here, so its words go along
  const about = (id: string, idea: ServerIdea | Idea) => (id.startsWith('cat:') && 'prompt' in idea ? { idea: { title: idea.title, detail: idea.detail, prompt: idea.prompt, kind: idea.kind ?? 'chat', time: idea.time ?? '', category: idea.category ?? '' } } : {})
  const accept = (id: string, idea: ServerIdea | Idea) => void run(async () => {
    const made = (await change({ op: 'idea_accept', id, language: navigator.language, ...about(id, idea) })).id
    if (made.startsWith('chat:')) await openServerChat(made.slice(5), IDEAS_PANEL)
  }, t(idea.kind === 'routine' ? 'idRoutineSet' : idea.kind === 'goal' ? 'idGoalSet' : 'srStarted'))
  const becomes = (idea: ServerIdea | Idea) => idea.kind === 'routine' ? t('idBecomesRoutine', { time: idea.time || '09:00' }) : t(idea.kind === 'goal' ? 'idBecomesGoal' : 'idBecomesTask')
  return h('div', { ref: top, tabIndex: -1, className: 'nm-sr-list' }, status,
    h('div', { className: 'nm-sr-head' },
      h('p', { className: 'nm-sheet-fine', role: 'status' }, thinking ? t('idThinking') : own.length ? t('idFrom', { when: ago(t, Date.parse(generatedAt) || Date.now()) }) : t('idFirst')),
      h('button', { type: 'button', className: 'nm-round-btn', 'aria-label': t('idRefresh'), title: t('idRefresh'), disabled: busy || thinking, onClick: () => void run(() => change({ op: 'idea_refresh' })) }, h(IconRefresh, { size: 18 }))),
    !own.length && !open.length ? h(Empty, { icon: h(IconBulb, { size: 28 }), text: t('ideasEmpty') }) : null,
    shown.map(({ group, ideas }) => h('section', { key: group || 'first' },
      group ? h('h2', { className: 'nm-room-h2' }, group) : null,
      h('ul', { className: 'nm-sr-rows' }, ideas.map(({ id, idea }) => h('li', { key: id }, h(Row, { id: `nm-idea-${id}`, title: idea.title, facts: [becomes(idea)], text: idea.detail, busy, actions: [
        { label: t('idDo'), primary: true, onClick: () => accept(id, idea) },
        { label: t('idNo'), onClick: () => void run(() => change({ op: 'idea_dismiss', id, ...about(id, idea) }), t('idGone')) },
      ] })))))),
    !own.length && !all && open.length > FEW ? h('button', { type: 'button', className: 'nm-pill nm-pill-ghost nm-pill-sm', onClick: () => setAll(true) }, t('idAll', { n: open.length })) : null)
}

// ---- library ---------------------------------------------------------------------------

export type ServerShelf = 'artifact' | 'media' | 'space' | 'starred'
export const SERVER_SHELVES: { id: ServerShelf; label: Words }[] = [{ id: 'artifact', label: 'libArtifacts' }, { id: 'media', label: 'libMedia' }, { id: 'space', label: 'lbSpaces' }, { id: 'starred', label: 'lbFavourites' }]

/** A search goes through every kind; otherwise the shelf decides. */
export function shelfFiles(files: ServerFile[], shelf: ServerShelf, query: string): ServerFile[] {
  const q = query.trim().toLowerCase()
  return files.filter((f) => (q ? `${f.name}\n${f.path}\n${f.threadTitle}`.toLowerCase().includes(q) : shelf === 'starred' ? f.starred : f.kind === shelf))
}

const size = (n: number): string => (n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${Math.round(n / 1024)} KB` : `${num(n / 1024 / 1024, 1)} MB`)

/** The files on the server: a star, a copy to keep, and the way back to the chat. */
export function ServerFiles({ t, shelf, query, panel }: { t: Translate; shelf: ServerShelf; query: string; panel: string }): ReactNode {
  const stamp = useRooms().serverRooms?.stamp
  const { busy, run, status } = useChange(t)
  const [files, setFiles] = useState<ServerFile[]>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let live = true
    roomsCall<{ files: ServerFile[] }>('server/files')
      .then((r) => { if (live) { setFiles(r.files); setError('') } })
      .catch((err: unknown) => { if (live) setError(failureText(t, err)) })
    return () => { live = false }
  }, [stamp, attempt])
  if (!files) {
    return error
      ? h('div', { className: 'nm-room-error', role: 'alert' }, error, ' ', h('button', { type: 'button', className: 'nm-pill nm-pill-ghost nm-pill-sm', onClick: () => setAttempt((n) => n + 1) }, t('lbRetry')))
      : h('p', { className: 'nm-sheet-fine', role: 'status' }, t('loading'))
  }
  const shown = shelfFiles(files, shelf, query)
  const star = (file: ServerFile) => void run(async () => {
    await change({ op: 'file_star', path: file.path, on: !file.starred })
    setFiles((list) => list?.map((f) => (f.path === file.path ? { ...f, starred: !file.starred } : f)))
  })
  return h('div', { className: 'nm-sr-list' }, status,
    h('p', { className: query.trim() ? 'nm-sheet-fine' : 'nm-sr-quiet', role: 'status' }, query.trim() ? t('lbFound', { n: shown.length }) : ''),
    shown.length === 0 && !query.trim() ? h(Empty, { icon: h(IconFolder, { size: 28 }), text: t(shelf === 'starred' ? 'lbNoFavourites' : 'lbNothing') }) : null,
    h('ul', { className: 'nm-sr-rows' }, shown.map((f) => h('li', { key: f.path }, h(Row, {
      id: `nm-file-${f.path}`, title: f.name, facts: [ago(t, Date.parse(f.modified) || Date.now()), size(f.size), f.chat === 'main' ? t('srMainChat') : f.threadTitle].filter(Boolean), busy,
      actions: [
        { label: t('lbFavourite'), pressed: f.starred, onClick: () => star(f) },
        ...(f.chat ? [{ label: t('srOpenChat'), onClick: () => void run(() => openServerChat(f.chat, panel)) }] : []),
      ],
      children: h('a', { className: 'nm-pill nm-pill-ghost nm-pill-sm nm-sr-link', href: `nanomuse/rooms/server/file?path=${encodeURIComponent(f.path)}`, download: f.name, 'aria-label': `${t('lbDownload')}: ${f.name}` }, t('lbDownload')),
    })))))
}

// ---- saved posts -----------------------------------------------------------------------

/** A post is saved when one with its words is: its id differs between the devices. */
export const savedPost = (rooms: ServerRooms | undefined, post: { title: string; body: string }) =>
  rooms?.posts.find((p) => p.title.trim() === post.title.trim().slice(0, 200).trim() && p.body.trim() === post.body.trim().slice(0, 8000).trim())

export function savePost(rooms: ServerRooms | undefined, post: { title: string; body: string; area: string; at: number }): Promise<unknown> {
  const saved = savedPost(rooms, post)
  return change(saved ? { op: 'post_save', id: saved.id, on: false } : { op: 'post_save', title: post.title, body: post.body, area: post.area, ts: new Date(post.at).toISOString(), on: true })
}

export function SavedPosts({ t, rooms, onClose }: { t: Translate; rooms: ServerRooms; onClose(): void }): ReactNode {
  const { busy, run, top, status } = useChange(t)
  return h(Sheet, { title: t('fdSaved'), closeLabel: t('close'), onClose, wide: true },
    h('div', { ref: top, tabIndex: -1, className: 'nm-sr-list' }, status,
      rooms.posts.length === 0 ? h('p', { className: 'nm-sheet-lead' }, t('fdSavedNone')) : null,
      rooms.posts.map((p) => h('article', { key: p.id, className: 'nm-sr-row', 'aria-label': p.title },
        h('h3', { className: 'nm-goal-title' }, p.title),
        h(Markdown, { text: p.body, className: 'nm-post-body' }),
        h('div', { className: 'nm-sr-actions' }, h('button', { type: 'button', disabled: busy, className: 'nm-pill nm-pill-ghost nm-pill-sm', 'aria-label': `${t('feedRemove')}: ${p.title}`, onClick: () => void run(() => change({ op: 'post_save', id: p.id, on: false }), t('fdUnsaved')) }, t('feedRemove')))))))
}
