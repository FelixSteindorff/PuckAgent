/**
 * Headings in the chat for a screen reader's heading keys (H, or 1 to 6): the chat is an h2,
 * every message an h3 with who speaks and when ("You, from iPhone, 14:05"), and the headings
 * inside an answer move below it. The eye sees nothing new. The web app draws the same
 * (`web/src/chat-headings.ts`).
 *
 * The transcript is the harness's. Like `RemoteBubbles.ts`: a MutationObserver over the
 * document and idempotent sweeps. A heading goes *inside* its row, before what React keeps
 * there, so the rows stay neighbours (the bubbles from other devices are placed between
 * them); a heading that already stands where it belongs is not touched, so a reply being
 * written neither moves it nor has it read again, and no live region holds one.
 */
import { useEffect } from 'react'
import type { Translate } from './api.ts'
import { peekLive } from './live.ts'
import { HEADING, rowText } from './row-text.ts'
import { clockLabel, dayLabel } from './ui.tsx'

const CHAT_LEVEL = 2
const MESSAGE_LEVEL = 3
const SWEEP_DELAY_MS = 100
/** Two replies from another device further apart than this are two messages. */
const ANSWER_GAP_MS = 10 * 60_000

interface ChatNode { kind?: string; time?: number; data?: { time?: number } }
export interface ChatNodes { get(key: string): ChatNode | undefined; values?(): Iterable<ChatNode> }
/** Asks the running watcher for a sweep. */
let wake: (() => void) | undefined
/** The nodes of the chats on screen, by session; `ChatNodeReader` below keeps them. */
const readers = new Map<string, ChatNodes>()
const waiting = new Set<() => void>()
/** The nodes of a chat on screen, for the pictures in it (`Pictures.tsx`). */
export const readerOf = (session: string): ChatNodes | undefined => readers.get(session)
export function onChatNodes(look: () => void): () => void {
  waiting.add(look)
  return () => { waiting.delete(look) }
}

/** "14:05" today, "Yesterday 14:05", "December 24 14:05". */
export function headingTime(t: Translate, at: number, now = Date.now()): string {
  if (!(at > 0)) return ''
  const lang = t('langTag')
  const clock = clockLabel(at, lang)
  return new Date(at).toDateString() === new Date(now).toDateString() ? clock : `${dayLabel(t, at, lang)} ${clock}`
}

export function headingLabel(t: Translate, who: string, device: string, at: number): string {
  const speaker = device ? t('chHeadingFrom', { who, device }) : who
  const time = headingTime(t, at)
  return time ? `${speaker}, ${time}` : speaker
}

/** The headings inside an answer, below the message's own: the highest at `base` + 1, none past 6. */
export function lowerHeadings(answer: Element, base = MESSAGE_LEVEL): void {
  const inside = [...answer.querySelectorAll('h1, h2, h3, h4, h5, h6')].filter((h) => !h.classList.contains(HEADING))
  if (!inside.length) return
  const written = (h: Element) => Number(h.tagName[1])
  const top = Math.min(...inside.map(written))
  for (const h of inside) {
    const level = String(Math.min(6, written(h) - top + base + 1))
    if (h.getAttribute('aria-level') !== level) h.setAttribute('aria-level', level)
  }
}

function put(host: Element, level: number, text: string): void {
  const first = host.firstElementChild
  const heading = first?.classList.contains(HEADING) ? first : document.createElement(`h${level}`)
  if (heading.textContent !== text) heading.textContent = text
  if (heading === first) return
  heading.className = HEADING
  host.prepend(heading)
}

const drop = (host: Element): void => {
  if (host.firstElementChild?.classList.contains(HEADING)) host.firstElementChild.remove()
}

/** On screen for the person: the skin shows rows the harness marks `hidden`, and hides others. */
const visible = (row: HTMLElement): boolean => row.getClientRects().length > 0

export function dressChat(content: HTMLElement, t: Translate, nodes: ChatNodes | undefined, name: string): void {
  const timeOf = (row: HTMLElement): number => {
    const node = nodes?.get(row.getAttribute('data-chat-node-key') ?? '')
    return node?.time ?? node?.data?.time ?? 0
  }
  put(content, CHAT_LEVEL, t('chHeadingChat', { name }))
  // the answer under way: which row carries its heading, and when it began
  let answer: { turn: string; at: number; done: boolean } | undefined
  let remote: { device: string; at: number } | undefined
  for (const row of content.querySelectorAll<HTMLElement>('[data-chat-flow-kind], .nm-remote-user, .nm-remote-assistant')) {
    if (row.classList.contains('nm-remote')) {
      if (row.style.display === 'none') continue
      const at = Number(row.getAttribute('data-nm-remote-at')) || 0
      const device = row.getAttribute('data-nm-remote-from') ?? ''
      answer = undefined
      if (row.classList.contains('nm-remote-user')) {
        remote = undefined
        put(row, MESSAGE_LEVEL, headingLabel(t, t('chHeadingYou'), device, at))
        continue
      }
      const checkIn = row.hasAttribute('data-nm-checkin')
      if (!checkIn && remote?.device === device && at - remote.at < ANSWER_GAP_MS) drop(row)
      else put(row, MESSAGE_LEVEL, headingLabel(t, checkIn ? t('chatCheckIn') : name, device === name ? '' : device, at))
      remote = checkIn ? undefined : { device, at }
      lowerHeadings(row)
      continue
    }
    const kind = row.getAttribute('data-chat-flow-kind')
    if (kind === 'user' || kind === 'steering') {
      answer = undefined
      remote = undefined
      if (visible(row) && rowText(row).trim()) put(row, MESSAGE_LEVEL, headingLabel(t, t('chHeadingYou'), row.getAttribute('data-nm-asked') ?? '', timeOf(row)))
      else drop(row)
      // the clock under the bubble says what the heading said
      row.querySelector('[data-clock="start"] [class*="_timeStart"]')?.setAttribute('aria-hidden', 'true')
    } else if (kind === 'turn-error') {
      answer = undefined
      remote = undefined
      if (visible(row)) put(row, MESSAGE_LEVEL, headingLabel(t, t('chHeadingError'), '', timeOf(row)))
    } else if (kind === 'assistant-step') {
      // one per answer: its first block with words; the time is the answer's, whichever block shows
      const turn = row.getAttribute('data-chat-turn') ?? ''
      if (answer?.turn !== turn) answer = { turn, at: timeOf(row), done: false }
      remote = undefined
      if (!answer.done && visible(row) && rowText(row).trim()) {
        answer.done = true
        put(row, MESSAGE_LEVEL, headingLabel(t, name, '', answer.at))
      } else drop(row)
      lowerHeadings(row)
    }
  }
}

/** The harness's cards that wait for the person: the line they open with becomes a heading of the messages' level. */
function dressCards(): void {
  const mark = (el: Element | null | undefined) => {
    if (!el) return
    if (!/^H[1-6]$/.test(el.tagName)) el.setAttribute('role', 'heading')
    el.setAttribute('aria-level', String(MESSAGE_LEVEL))
  }
  for (const card of document.querySelectorAll('[data-approval-key]')) mark(card.firstElementChild?.firstElementChild)
  for (const card of document.querySelectorAll('[data-question-key], [data-plan-review-key]')) mark(card.querySelector('h2, h3'))
}

/** Watch the document and keep the chats' headings; returns the stop function. */
export function renderChatHeadings(t: Translate): () => void {
  let scheduled: ReturnType<typeof setTimeout> | undefined
  let stopped = false
  const sweep = () => {
    scheduled = undefined
    if (stopped) return
    const name = peekLive().profile.name || 'Puck'
    for (const content of document.querySelectorAll<HTMLElement>('[data-conversation-content][data-conversation-session]')) {
      dressChat(content, t, readers.get(content.getAttribute('data-conversation-session') ?? ''), name)
    }
    dressCards()
  }
  const schedule = () => {
    if (!scheduled && !stopped) scheduled = setTimeout(sweep, SWEEP_DELAY_MS)
  }
  wake = schedule
  const own = (n: Node): boolean => (n instanceof Element ? n : n.parentElement)?.closest(`.${HEADING}`) != null
  const observer = new MutationObserver((records) => {
    if (records.some((m) => !own(m.target) && ![...m.addedNodes, ...m.removedNodes].every((n) => own(n)))) schedule()
  })
  observer.observe(document.body, { childList: true, subtree: true })
  schedule()
  return () => {
    stopped = true
    wake = undefined
    observer.disconnect()
    if (scheduled) clearTimeout(scheduled)
    for (const node of document.querySelectorAll(`.${HEADING}`)) node.remove()
  }
}

export interface ChatNodeReaderProps {
  sessionId?: string | undefined
  useChat?: (<T>(select: (chat: { nodes: ChatNodes }) => T) => T) | undefined
}

/** In a chat's own slot, where the harness hands out its nodes: draws nothing, lends them to the headings. */
export function ChatNodeReader({ sessionId, useChat }: ChatNodeReaderProps): null {
  const nodes = useChat?.((chat) => chat.nodes)
  useEffect(() => {
    if (!sessionId || !nodes) return undefined
    readers.set(sessionId, nodes)
    wake?.()
    for (const look of waiting) look()
    return () => { if (readers.get(sessionId) === nodes) readers.delete(sessionId) }
  }, [sessionId, nodes])
  return null
}
