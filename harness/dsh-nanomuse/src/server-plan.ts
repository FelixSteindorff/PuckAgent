/**
 * The goals and routines of the account's always-on runtime, as the relay's `plan` document
 * carries them. Every device lists and changes them (`POST /v1/me/plan`); only the runtime
 * carries them out, so nothing runs twice.
 */
import { CATALOGUE } from './connectors-catalogue.ts'
import { isAskLevel, type AskLevel } from './safety-level.ts'

export interface ServerStep {
  index: number
  title: string
  done: boolean
}

export interface ServerGoal {
  id: string
  title: string
  about: string
  status: string
  /** Steps done of all steps, `2/5`; '' without steps. */
  progress: string
  next: string
  due: string
  /** `daily 09:00`, `weekly mon 08:00`, …; '' for none. */
  checkIn: string
  /** How to tell the goal is reached; '' when the steps say it. */
  doneWhen: string
  /** Who or what it is waiting for, and the day to look again; '' when it can go on. */
  waitingFor: string
  recheck: string
  note: string
  steps: ServerStep[]
}

export interface ServerRoutine {
  id: string
  /** Its short name; the text, from a runtime that sends none. */
  title: string
  text: string
  repeat: string
  /** ISO time of the next run. */
  nextAt: string
  paused: boolean
}

/** What the person cares about, ranked: 1 (not interested) to 5 (very important). */
export interface ServerInterest {
  id: string
  topic: string
  level: number
  /** The person set the level; otherwise it follows from what they ask, like and dislike. */
  chosen: boolean
}

export interface ServerPlan {
  /** Missing from a runtime that does not keep interests. */
  interests?: ServerInterest[]
  goals: ServerGoal[]
  routines: ServerRoutine[]
  /** An always-on runtime wrote the document: it also writes the Feed, so the other devices do not. */
  present?: boolean
  /** It takes changes from the account's devices, so new goals and routines go there. */
  writable?: boolean
  /** How often Puck asks, on every device; missing from a runtime that does not say. */
  safetyLevel?: AskLevel
  /** Its other rooms (server-rooms.ts): a stamp that moves when they change, and how much waits for the person. */
  rooms?: { stamp: string; waiting: number }
}

const text = (value: unknown, max: number): string => (typeof value === 'string' ? value.trim().slice(0, max) : '')
const rows = (value: unknown, max = 100): Record<string, unknown>[] =>
  Array.isArray(value) ? value.filter((row): row is Record<string, unknown> => row !== null && typeof row === 'object').slice(0, max) : []

/** Read the document; anything unreadable is an empty plan. */
export function parseServerPlan(content: string): ServerPlan {
  let raw: Record<string, unknown> = {}
  try {
    const parsed: unknown = JSON.parse(content || '{}')
    if (parsed && typeof parsed === 'object') raw = parsed as Record<string, unknown>
  } catch {
    // an older or damaged document: show nothing rather than fail the sync
  }
  const rooms = raw.rooms && typeof raw.rooms === 'object' ? (raw.rooms as Record<string, unknown>) : undefined
  return {
    ...(Array.isArray(raw.goals) ? { present: true } : {}),
    ...(raw.writable === true ? { writable: true } : {}),
    ...(isAskLevel(raw.safety_level) ? { safetyLevel: raw.safety_level } : {}),
    ...(rooms && text(rooms.stamp, 80) ? { rooms: { stamp: text(rooms.stamp, 80), waiting: Math.max(0, Number(rooms.waiting) || 0) } } : {}),
    ...(Array.isArray(raw.interests) ? { interests: rows(raw.interests).filter((i) => text(i.topic, 1)).map((i) => ({ id: text(i.id, 80), topic: text(i.topic, 200), level: Math.min(5, Math.max(1, Number(i.level) || 2)), chosen: i.chosen === true })) } : {}),
    goals: rows(raw.goals).filter((g) => text(g.title, 1)).map((g) => {
      const progress = text(g.progress, 12)
      return {
        id: text(g.id, 80), title: text(g.title, 200), about: text(g.about, 2000), status: text(g.status, 20),
        progress: /\/0$/.test(progress) ? '' : progress, next: text(g.next, 200), due: text(g.due, 20),
        checkIn: text(g.check_in, 40), doneWhen: text(g.done_when, 300), waitingFor: text(g.waiting_for, 300), recheck: text(g.recheck, 20), note: text(g.note, 300),
        steps: rows(g.steps, 20).map((s) => ({ index: Number(s.index) || 0, title: text(s.title, 200), done: s.status === 'done' || s.status === 'skipped' })),
      }
    }),
    routines: rows(raw.routines).filter((r) => text(r.text, 1)).map((r) => ({ id: text(r.id, 80), title: text(r.title, 80) || text(r.text, 2000), text: text(r.text, 2000), repeat: text(r.repeat, 60), nextAt: text(r.next_at, 40), paused: r.status === 'paused' })),
  }
}

/** A device's category as the runtime names it. */
export function serverCategory(category: string): string {
  if (category === 'hobbies') return 'creative'
  return category === 'productivity' ? 'other' : category
}

/** A check every so many hours, or daily, as the runtime's cadence; it works on its goals through the day anyway. */
export function serverCheckIn(everyHours: number, time: string): string {
  return `${everyHours >= 24 * 7 ? 'weekly' : 'daily'} ${/^\d{2}:\d{2}$/.test(time) ? time : '09:00'}`
}

// Services signed in to with an account of the person's: whatever is not clearly reading asks there.
const SIGNED_IN = new Set(CATALOGUE.filter((service) => service.auth.kind === 'oauth').map((service) => service.id))
const READS = new Set(['get', 'list', 'search', 'find', 'read', 'fetch', 'query', 'view', 'show', 'describe', 'lookup', 'count', 'check', 'whoami', 'browse', 'inspect', 'status', 'retrieve', 'download', 'export'])
const CHANGES = /(^|[_-])(add|append|approve|archive|assign|boost|cancel|close|comment|complete|copy|create|delete|deploy|disable|edit|enable|execute|follow|fork|import|insert|invite|like|mark|merge|move|patch|post|publish|push|put|react|remove|rename|reopen|reply|restart|restore|revoke|run|save|schedule|send|set|share|start|stop|submit|sync|transfer|trigger|update|upload|write)([_-]|$)/
const SENDS = /^mcp__(?!nanomuse__).+__(?:\w+_)?(?:send|senden)(?:_\w+)?$/

/** Whether a connector's tool sends something in the person's name: asked about first, at every safety level. */
export function sendsInTheirName(tool: string): boolean {
  if (SENDS.test(tool)) return true
  const [, server = '', name = ''] = /^mcp__(.+?)__(.+)$/.exec(tool) ?? []
  if (!SIGNED_IN.has(server.replace(/[_-]\d+$/, '').replaceAll('_', '-')) && !SIGNED_IN.has(server)) return false
  const words = name.replace(/([a-z])([A-Z])/g, '$1_$2').toLowerCase()
  const first = words.split(/[_-]/).find((word) => READS.has(word) || CHANGES.test(word))
  // "get_comments" reads, "get_or_create_page" does not
  return !first || !READS.has(first) || (/(^|_)(and|or)_/.test(words) && CHANGES.test(words))
}

/** What goes out, one line per argument, for the approval card. */
export function outgoingText(args: unknown): string {
  if (!args || typeof args !== 'object') return ''
  return Object.entries(args as Record<string, unknown>)
    .filter(([, value]) => value !== '' && value !== null && value !== undefined)
    .map(([key, value]) => `${key}: ${typeof value === 'string' ? value : JSON.stringify(value)}`)
    .join('\n')
    .slice(0, 3000)
}
