/**
 * The page *Models*: every provider and every task that needs a model, for the whole server
 * (`nanomuse/server/models_page.py`). The server keeps everything; this shows it and asks for one
 * change at a time.
 *
 * Built for the ear as much as for the eye: a heading per section and per row, native labelled
 * selects, one status line that says what happened, and the focus stays where it was.
 */
/* eslint-disable react-hooks/refs -- the rule takes a handler given to createElement for a call during the render */
import { createElement as h, useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { words, type Say, type Word } from './words.ts'

export type Kind = 'talk' | 'see' | 'recall' | 'image' | 'video' | 'hear' | 'voice' | 'stand'
export type TaskId = 'chat' | 'background' | 'standin' | 'recall' | 'image' | 'video' | 'hands' | 'review' | 'listen' | 'speak' | 'call'

export interface Check {
  state: string
  code: string
  detail: string
}
export interface ProviderView {
  id: string
  kind: 'signin' | 'address' | 'file' | 'account'
  label: string
  address: string
  place: 'here' | 'home' | 'internet'
  key: string
  models: { id: string; for: Partial<Record<Kind, 'yes' | 'unknown'>> }[]
  tasks: TaskId[]
  keep: '' | 'config' | 'chat'
  check: Check | null
  /** how the last reading of its model list went; `at` in seconds, 0 for never */
  list?: { at: number; code: string; detail: string }
}
export interface TaskView {
  id: TaskId
  needs: Kind
  source: string
  provider: string
  model: string
  state: 'untried' | 'checking' | 'ok' | 'failed' | 'none' | 'off'
  code: string
  detail: string
  fit: 'yes' | 'unknown' | 'no'
  automatic: { provider: string; model: string }
  standin: { provider: string; model: string } | null
  standin_answers: boolean
  /** it is on the internet and may not step in for this model at home */
  standin_held?: { provider: string; model: string } | null
  /** the provider's list does not name the model, and it has not answered since */
  unlisted?: boolean
  /** the chat: how long its model can think, what is chosen ('' for automatic) and what automatic is */
  effort?: { levels: string[]; chosen: string; automatic: string }
  /** reading aloud: the voice, its speed, and the voices the service named when it was checked */
  voice?: string
  speed?: number
  voices?: string[]
  /** false: this service speaks at one speed only */
  has_speed?: boolean
  /** the account's voices are read when somebody looks at them: `op: voices` */
  voices_wait?: boolean
  /** what a person reads for a voice, where that is not its name for the service */
  voice_names?: Record<string, string>
  /** the speeds this service has; empty for the usual ones */
  speeds?: number[]
  /** reading aloud sends the text to this provider on the internet */
  goes_to?: string
}
export interface Found {
  address: string
  host: string
  port: number
  kind: string
  models: string[]
  needs_key: boolean
}
/** What the models were asked and what it took: of all, or of one model for one purpose. */
export interface Usage {
  calls: number
  in: number
  out: number
  cached_percent: number | null
  first_word_s: number | null
  total_s: number | null
  /** asked once more after a failed try */
  retries: number
  /** why nobody answered → how often */
  errors: Record<string, number>
  /** the model it answered for → how often */
  instead: Record<string, number>
}
export interface UsageSpan {
  all: Usage
  each: (Usage & { model: string; kind: string })[]
}
export interface PageView {
  on: boolean
  /** empty while nothing was asked; absent on a server from before */
  usage?: { today?: UsageSpan; week?: UsageSpan }
  providers: ProviderView[]
  tasks: TaskView[]
  /** the providers' model lists are being read again */
  reading?: boolean
  vendors: { id: string; name: string; key_url: string; regions: boolean }[]
  signin: { pending: boolean; url: string; paste: boolean; error: string }
  recall: { state: 'idle' | 'running' | 'done' | 'failed' | 'stopped'; done: number; total: number; indexed: number; memories: number; code?: string; detail?: string }
  scan: { state: 'idle' | 'running' | 'done' | 'stopped'; range: string; own: string[]; near?: string[]; container: boolean; done: number; total: number; alive: number; found: Found[] }
  chat: { proxy: string; tool_mode: string } | null
  /** a model on the internet may step in for one at home; absent on a server from before */
  standin_internet?: boolean
  error?: { code: string; detail: string } | null
  /** the answer to `op: thread`: the model of that chat, empty for the choice above */
  thread?: { source: string; model: string; provider: string } | null
}
export type Change = { op: string } & Record<string, unknown>

/** What each app dresses the page in: props for the plain elements. */
export type Look = Record<'section' | 'heading' | 'row' | 'rowHeading' | 'text' | 'muted' | 'label' | 'field' | 'button' | 'primary' | 'fold' | 'link' | 'buttons' | 'list' | 'ask' | 'status', Record<string, unknown>>

export interface PageProps {
  lang: string
  look: Look
  /** The level of the page's section headings: under an h1 in the web app, an h2 on Linux. */
  level: 2 | 3
  /** A provider to connect, when the person came for that. */
  start?: string | undefined
  /** Without a change: the page as it is. */
  ask(change?: Change): Promise<PageView>
  /** What a failed call says, in the app's words. */
  why(error: unknown): string
  /** Lets a voice be heard before it is saved, where the app can play sound from the server. */
  hear?(text: string, voice: string, speed?: number): Promise<void>
  /** Something else in the app may show what changed here. */
  changed?(): void
}

/** On a closed select every arrow key is a change: the choice is saved once it rests. */
const REST_MS = 900
const POLL_MS = 1200
const OWN = 'own'
const CHATGPT = 'chatgpt'

export const at = (source: string, model: string): string => (source ? `${source}\n${model}` : '')

/** Whether something runs on the server that the page should follow. */
export function busy(view: PageView): boolean {
  return (
    view.scan.state === 'running' ||
    view.recall.state === 'running' ||
    view.signin.pending ||
    view.reading === true ||
    view.tasks.some((t) => t.state === 'checking') ||
    view.providers.some((p) => p.check?.state === 'checking')
  )
}

export function reason(say: Say, code: string, detail: string): string {
  const word = `e_${code}` as Word
  const known = code !== 'other' && say.has(word)
  if (known) return say(word)
  return detail && detail !== code ? say('e_other', { detail }) : say('e_unknown')
}

/** The tasks for speech: off until something is chosen. */
const SPEECH: readonly TaskId[] = ['listen', 'speak']

/** What stands where: the first group is always open, the others are folded. */
const GROUPS: readonly { id: 'speech' | 'more' | 'advanced'; tasks: readonly TaskId[] }[] = [
  { id: 'speech', tasks: [...SPEECH, 'call'] },
  { id: 'more', tasks: ['image', 'video', 'hands'] },
  { id: 'advanced', tasks: ['recall', 'review', 'standin'] },
]

/** Whether something is wrong with a task that the person should hear of. */
export const troubled = (task: TaskView): boolean => task.state === 'failed' || (task.unlisted === true && task.state !== 'checking')

/** A folded group in one line. */
export function summary(say: Say, tasks: readonly TaskView[]): string {
  const what = (t: TaskView) => (t.state === 'off' || (t.state === 'none' && SPEECH.includes(t.id)) ? say('offSpeech') : t.model || say('sumNone'))
  return tasks.map((t) => `${taskName(say, t.id)}: ${what(t)}`).join(', ')
}

/** Three figures are enough to hear. */
const figure = (lang: string, n: number): string => Number(n.toPrecision(3)).toLocaleString(lang)

/** One row of the usage, in whole sentences. */
export function usageText(say: Say, lang: string, what: string, usage: Usage): string {
  const times = (row: Record<string, number>, name: (key: string) => string) => Object.entries(row).map(([key, n]) => `${name(key)} ${n}`).join(', ')
  const failed = Object.values(usage.errors).reduce((sum, n) => sum + n, 0)
  return [
    usage.calls === 1 ? say('usageOne', { what }) : say('usageMany', { what, n: figure(lang, usage.calls) }),
    usage.calls > 0 && say('usageTokens', { in: figure(lang, usage.in), out: figure(lang, usage.out) }),
    usage.cached_percent !== null && say('usageCached', { percent: usage.cached_percent }),
    usage.first_word_s !== null && say('usageFirst', { s: usage.first_word_s.toLocaleString(lang) }),
    usage.total_s !== null && say('usageWhole', { s: usage.total_s.toLocaleString(lang) }),
    ...Object.entries(usage.instead).map(([model, n]) => say('usageInstead', { model, n })),
    usage.retries > 0 && say('usageRetries', { n: usage.retries }),
    failed > 0 && say('usageErrors', { n: failed, why: times(usage.errors, (code) => say(say.has(`u_${code}`) ? (`u_${code}` as Word) : 'u_unknown')) }),
  ].filter(Boolean).join(' ')
}

/** The rows of a span: all together first, where there is more than one. */
export function usageRows(say: Say, lang: string, span: UsageSpan | undefined): string[] {
  const each = span?.each ?? []
  if (!span || !each.length) return [say('usageNone')]
  const kind = (id: string) => (say.has(`k_${id}`) ? say(`k_${id}` as Word) : id)
  return [
    ...(each.length > 1 ? [usageText(say, lang, say('usageAll'), span.all)] : []),
    ...each.map((row) => usageText(say, lang, say('usageOf', { model: row.model === 'unknown' ? say('unknownModel') : row.model, kind: kind(row.kind) }), row)),
  ]
}

export const taskName = (say: Say, id: TaskId): string => say(`t_${id}`)

const count = (say: Say, n: number): string => (n === 1 ? say('modelsOne') : say('modelsMany', { n }))

export function taskState(say: Say, task: TaskView): string {
  const names = { model: task.model, provider: task.provider }
  if (task.state === 'off') return say('s_off')
  if (task.state === 'none') return say('s_none')
  if (task.state === 'checking') return say('s_checking', names)
  if (task.state === 'failed') return say('s_failed', { ...names, why: reason(say, task.code, task.detail) })
  if (task.state === 'untried') return say('s_untried', names)
  return say(task.code === 'listed_only' ? 's_listed' : task.code === 'not_listed' ? 's_unlisted' : 's_ok', names)
}

function standinLine(say: Say, task: TaskView): string {
  if (task.state === 'off' || task.state === 'none') return ''
  if (task.id === 'recall') return say('standinWords')
  if (task.id === 'standin' || SPEECH.includes(task.id)) return '' // that nothing steps in is no news here
  if (!task.standin) return task.standin_held ? say('standinHeld', task.standin_held) : say('standinNone')
  return say(task.standin_answers ? 'standinNow' : 'standin', task.standin)
}

function checkText(say: Say, provider: ProviderView): string {
  const check = provider.check
  if (!check) return ''
  if (check.state === 'checking') return say('checking')
  return check.state === 'ok' ? say('reached', { models: count(say, provider.models.length) }) : reason(say, check.code, check.detail)
}

export function recallText(say: Say, recall: PageView['recall']): string {
  const n = { done: recall.done, total: recall.total }
  if (recall.state === 'running') return say('rereadRuns', n)
  if (recall.state === 'done') return say('rereadDone', n)
  if (recall.state === 'stopped') return say('rereadStopped', n)
  if (recall.state === 'failed') return say('rereadFailed', { ...n, why: reason(say, recall.code ?? 'other', recall.detail ?? '') })
  return say('rereadHave', { done: recall.indexed, total: recall.memories })
}

/** What became known between two views, for the status line: results, and every quarter of a long run. */
export function news(say: Say, before: PageView, now: PageView): string {
  const out: string[] = []
  for (const task of now.tasks) {
    const was = before.tasks.find((t) => t.id === task.id)
    if (was?.state === 'checking' && task.state !== 'checking') out.push(`${taskName(say, task.id)}: ${taskState(say, task)}`)
  }
  for (const provider of now.providers) {
    const was = before.providers.find((p) => p.id === provider.id)
    if (was?.check?.state === 'checking' && provider.check && provider.check.state !== 'checking') out.push(`${provider.label}: ${checkText(say, provider)}`)
  }
  if (before.reading && !now.reading) {
    const had = new Map(before.providers.map((p) => [p.id, new Set(p.models.map((m) => m.id))]))
    const fresh = now.providers.reduce((n, p) => n + (had.has(p.id) ? p.models.filter((m) => !had.get(p.id)?.has(m.id)).length : 0), 0)
    if (fresh) out.push(say('listsNew', { n: fresh }))
    for (const task of now.tasks) {
      if (task.unlisted && !before.tasks.find((t) => t.id === task.id)?.unlisted) out.push(`${taskName(say, task.id)}: ${say('unlisted')}`)
    }
  }
  const quarter = (r: PageView['recall']) => (r.total ? Math.floor((r.done * 4) / r.total) : 0)
  if (before.recall.state !== 'running' && now.recall.state === 'running') out.push(recallText(say, now.recall))
  if (before.recall.state === 'running' && (now.recall.state !== 'running' || quarter(now.recall) > quarter(before.recall))) out.push(recallText(say, now.recall))
  if (before.scan.state === 'running' && now.scan.state !== 'running') {
    out.push(say(now.scan.state === 'done' ? 'scanDone' : 'scanStopped', { n: now.scan.found.length }))
    const hint = scanHint(say, now.scan)
    if (hint) out.push(hint)
  }
  if (before.signin.pending && !now.signin.pending) {
    if (now.providers.some((p) => p.id === CHATGPT)) out.push(say('signInDone'))
    else out.push(now.signin.error ? say('failed', { why: now.signin.error }) : say('signInStopped'))
  }
  return out.join(' ')
}

export function scanHint(say: Say, scan: PageView['scan']): string {
  if (scan.state !== 'done' || scan.found.length) return ''
  // in a container the host's end of its network always answers, and the range of its own is
  // most often that network
  const inside = scan.container && (scan.alive <= 1 || (scan.own.includes(scan.range) && !scan.near?.includes(scan.range)))
  return say(inside ? 'scanContainer' : 'scanNothing')
}

export interface Group {
  id: string
  label: string
  models: { value: string; text: string }[]
}

/** The models a task is offered: the ones made for it, and those nobody knows about, marked. */
export function offers(say: Say, view: PageView, task: Pick<TaskView, 'needs'>): Group[] {
  return view.providers
    .map((p) => ({
      id: p.id,
      label: p.label,
      models: p.models
        .filter((m) => m.for[task.needs])
        .sort((a, b) => Number(a.for[task.needs] === 'unknown') - Number(b.for[task.needs] === 'unknown'))
        .map((m) => ({ value: at(p.id, m.id), text: say(m.for[task.needs] === 'yes' ? 'option' : 'unsure', { model: m.id, provider: p.label }) })),
    }))
    .filter((g) => g.models.length)
}

/** After the next paint: what is focused may only just have been made. */
const focus = (id: string): void => {
  setTimeout(() => document.getElementById(id)?.focus(), 0)
}

export function ModelsPage(props: PageProps): ReactNode {
  const { ask, why, changed, hear, look } = props
  const say = words(props.lang)
  const base = useId()
  const [view, setView] = useState<PageView | undefined>()
  const [said, setSaid] = useState('')
  const [vendor, setVendor] = useState(props.start ?? OWN)
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const latest = useRef<PageView | undefined>(undefined)
  /** changes under way: a poll that began before one ends says something old */
  const turn = useRef(0)
  const alive = useRef(true)
  const calls = useRef({ ask, why, changed, say })
  useEffect(() => {
    calls.current = { ask, why, changed, say }
  })

  const take = useCallback((next: PageView, note: string) => {
    if (!alive.current) return
    const heard = latest.current ? news(calls.current.say, latest.current, next) : ''
    latest.current = next
    setView(next)
    if (note || heard) setSaid([note, heard].filter(Boolean).join(' '))
  }, [])

  const run = useCallback(async (change: Change, note = ''): Promise<PageView | undefined> => {
    turn.current += 1
    const mine = turn.current
    try {
      const next = await calls.current.ask(change)
      const refused = next.error && next.error.code !== 'consent' ? reason(calls.current.say, next.error.code, next.error.detail) : ''
      if (mine === turn.current) take(next, refused || (next.error ? '' : note))
      else if (alive.current) setSaid(refused || note)
      if (!next.error) calls.current.changed?.()
      return next
    } catch (error) {
      if (alive.current) setSaid(calls.current.say('failed', { why: calls.current.why(error) }))
      return undefined
    }
  }, [take])

  const refresh = useCallback(async (first: boolean) => {
    const mine = turn.current
    try {
      const next = await calls.current.ask()
      if (mine === turn.current) take(next, '')
    } catch (error) {
      if (first && alive.current) setSaid(calls.current.say('failed', { why: calls.current.why(error) }))
    }
  }, [take])

  useEffect(() => {
    alive.current = true
    void refresh(true)
    return () => {
      alive.current = false
    }
  }, [refresh])

  const follow = view !== undefined && busy(view)
  useEffect(() => {
    if (!follow) return
    const timer = setInterval(() => void refresh(false), POLL_MS)
    return () => clearInterval(timer)
  }, [follow, refresh])

  const ids = { providers: `${base}-providers`, address: `${base}-address`, vendor: `${base}-vendor` }
  const shown = view !== undefined
  useEffect(() => {
    if (shown && props.start) focus(`${base}-vendor`)
  }, [shown, props.start, base])
  const byHand = () => {
    setVendor(OWN)
    focus(ids.address)
  }
  const big = `h${props.level}`
  const shared = { say, look, run, hear, why, tell: setSaid, big, small: `h${props.level + 1}` }
  const inner = { ...shared, big: shared.small, small: `h${props.level + 2}` }
  const place = (id: TaskId) => `${base}-task-${id}`
  const rows = (tasks: readonly TaskView[]) => (view ? tasks.map((task) => h(TaskRow, { key: task.id, id: place(task.id), task, view, ...shared })) : [])
  const folded = GROUPS.map((group) => ({ id: group.id, tasks: (view?.tasks ?? []).filter((t) => group.tasks.includes(t.id)) })).filter((g) => g.tasks.length)
  const main = (view?.tasks ?? []).filter((t) => !folded.some((g) => g.tasks.includes(t)))
  const trouble = folded.flatMap((g) => g.tasks.filter(troubled).map((task) => ({ group: g.id, task })))
  const show = (group: string, task: TaskId) => {
    setOpen((now) => ({ ...now, [group]: true }))
    focus(`${place(task)}-model`)
  }
  // a button in the heading: found by headings, and it says whether it is open
  const fold = (id: 'speech' | 'more' | 'advanced' | 'usage') => h(big, look.heading, button({
    ...look.fold,
    id: `${base}-${id}`,
    'aria-expanded': open[id] === true,
    'aria-controls': `${base}-${id}-in`,
    onClick: () => setOpen({ ...open, [id]: !open[id] }),
  }, say(`g_${id}`)))
  return h('div', null,
    h('p', look.muted, say('intro')),
    // always there, so that a screen reader hears what is put into it
    h('p', { ...look.status, role: 'status' }, said || (view ? '' : say('loading'))),
    view?.on && h('div', null,
      trouble.length > 0 && h('section', { ...look.section, 'aria-labelledby': `${base}-trouble` },
        h(big, { ...look.heading, id: `${base}-trouble` }, say('trouble')),
        h('ul', look.list, trouble.map(({ group, task }) => h('li', { key: task.id, ...look.row },
          h('p', look.text, `${taskName(say, task.id)}: ${[taskState(say, task), task.unlisted ? say('unlisted') : ''].filter(Boolean).join(' ')}`),
          h('div', look.buttons, button({ ...look.button, onClick: () => show(group, task.id) }, say('show', { task: taskName(say, task.id) }))),
        ))),
      ),
      h('section', { ...look.section, 'aria-labelledby': `${base}-main` },
        h(big, { ...look.heading, id: `${base}-main` }, say('g_main')),
        h('p', look.muted, say('tasksWhy')),
        rows(main),
        typeof view.standin_internet === 'boolean' && h(FromHome, { id: `${base}-from-home`, allowed: view.standin_internet, ...shared }),
        view.chat && h(ChatMore, { chat: view.chat, ...shared }),
      ),
      folded.map((group) => h('section', { key: group.id, ...look.section, 'aria-labelledby': `${base}-${group.id}` },
        fold(group.id),
        !open[group.id] && h('p', look.muted, summary(say, group.tasks)),
        h('div', { id: `${base}-${group.id}-in`, hidden: !open[group.id] }, open[group.id] && rows(group.tasks)),
      )),
      h('section', { ...look.section, 'aria-labelledby': ids.providers },
        h(big, { ...look.heading, id: ids.providers, tabIndex: -1 }, say('providers')),
        h('p', look.muted, say('providersWhy')),
        view.providers.length
          ? h('ul', look.list, view.providers.map((provider) => h(ProviderRow, { key: provider.id, provider, memories: searches(view, provider), section: ids.providers, ...shared })))
          : h('p', look.text, say('noProviders')),
        h(Connect, { view, vendor, setVendor, ids, ...shared }),
        h(Scan, { view, byHand, ...inner }),
      ),
      view.usage && h('section', { ...look.section, 'aria-labelledby': `${base}-usage` },
        fold('usage'),
        !open.usage && h('p', look.muted, usageRows(say, props.lang, view.usage.today).slice(0, 1).map((text) => `${say('usageToday')}: ${text}`)),
        h('div', { id: `${base}-usage-in`, hidden: !open.usage }, open.usage && [
          h('p', { key: 'why', ...look.muted }, say('usageWhy')),
          ...(['today', 'week'] as const).map((span) => h('div', { key: span, ...look.row },
            h(shared.small, look.rowHeading, say(span === 'today' ? 'usageToday' : 'usageWeek')),
            h('ul', look.list, usageRows(say, props.lang, view.usage?.[span]).map((text, i) => h('li', { key: i }, h('p', look.text, text)))),
          )),
        ]),
      ),
    ),
  )
}

/** The one switch for a model at home that does not answer. */
function FromHome({ id, allowed, say, look, run }: Shared & { id: string; allowed: boolean }): ReactNode {
  return h('div', look.row,
    h('label', { ...look.label, htmlFor: id },
      h('input', { id, type: 'checkbox', checked: allowed, 'aria-describedby': `${id}-hint`, onChange: (e: { target: HTMLInputElement }) => void run({ op: 'standin_internet', allow: e.target.checked }) }),
      ' ', say('fromHome')),
    h('p', { ...look.muted, id: `${id}-hint` }, say('fromHomeHint')))
}

interface Shared {
  say: Say
  look: Look
  run(change: Change, note?: string): Promise<PageView | undefined>
  tell(text: string): void
  hear?: PageProps['hear']
  why: PageProps['why']
  /** The elements for the headings of a section and of a row in it. */
  big: string
  small: string
}

const button = (props: Record<string, unknown>, text: string): ReactNode => h('button', { type: 'button', ...props }, text)

function field(look: Look, id: string, label: string, input: ReactNode, hint = ''): ReactNode {
  return h('div', look.row, h('label', { ...look.label, htmlFor: id }, label), input, hint && h('p', { ...look.muted, id: `${id}-hint` }, hint))
}

/** What a change needs a yes for: where the memories' texts, a recording or an answer would go. */
type Answer = 'yes' | 'off' | 'no'
/** `speech`: with the memory search off, what is spoken and read still goes there. */
const agreed = (answer?: Answer, speech = false): Record<string, unknown> =>
  answer === 'yes' ? { consent: true } : answer === 'off' ? { recall: 'off', ...(speech ? { consent: true } : {}) } : {}

/** Whether the memory search uses this provider, by itself or along with the chat. */
function searches(view: PageView, provider: ProviderView): boolean {
  const recall = view.tasks.find((t) => t.id === 'recall')
  if (!recall || recall.state === 'off' || recall.state === 'none') return false
  return provider.tasks.includes(recall.source ? 'recall' : 'chat')
}

/** What moves to `provider`, in one sentence for each kind of thing. */
function moving(say: Say, tasks: readonly TaskId[], memories: boolean, provider: string): string {
  return [
    tasks.includes('listen') && say('consentListen', { provider }),
    tasks.includes('speak') && say('consentSpeak', { provider }),
    memories && say('consentMove', { provider }),
  ].filter(Boolean).join(' ')
}

function Question({ id, text, moves, speech = false, answer, say, look }: Pick<Shared, 'say' | 'look'> & { id: string; text: string; moves: boolean; speech?: boolean; answer(a: Answer): void }): ReactNode {
  return h('div', { ...look.ask, role: 'group', 'aria-labelledby': id },
    h('p', { ...look.text, id, tabIndex: -1 }, text),
    h('div', look.buttons,
      button({ ...look.primary, onClick: () => answer('yes') }, say(speech ? 'consentSend' : 'consentYes')),
      moves && button({ ...look.button, onClick: () => answer('off') }, say('consentOff')),
      button({ ...look.button, onClick: () => answer('no') }, say('consentNo')),
    ),
  )
}

function ProviderRow({ provider, memories, section, say, look, run, small }: Shared & { provider: ProviderView; memories: boolean; section: string }): ReactNode {
  const id = useId()
  const [open, setOpen] = useState<'' | 'change' | 'remove'>('')
  const [draft, setDraft] = useState({ label: '', address: '', key: '' })
  /** the provider the memories would move to, while that is asked */
  const [asking, setAsking] = useState<string | undefined>()
  const name = provider.label
  const tasks = provider.tasks.map((t) => taskName(say, t)).join(', ')
  const speech = provider.tasks.some((t) => SPEECH.includes(t))
  const signin = provider.kind === 'signin'
  const key = { signin: 'signedIn', none: 'keyNone', config: 'keyConfig', missing: 'keyMissing' }[provider.key] ?? 'keyVault'
  const facts = [
    provider.address,
    say(provider.place),
    say(key as Word),
    ...(provider.kind === 'file' ? [say('fromConfig')] : []),
    count(say, provider.models.length),
  ].filter(Boolean)
  const close = (back: string) => {
    setOpen('')
    setAsking(undefined)
    focus(`${id}-${back}`)
  }
  const asks = (next: PageView | undefined): boolean => {
    if (next?.error?.code !== 'consent') return false
    setAsking(next.error.detail)
    focus(`${id}-move`)
    return true
  }
  const answer = (a: Answer) => {
    setAsking(undefined)
    if (a === 'no') focus(open === 'change' ? `${id}-address` : `${id}-sure`)
    else void (open === 'change' ? change(a) : remove(a))
  }
  const change = async (a?: Answer) => {
    const next = await run(
      {
        op: 'change',
        provider: provider.id,
        ...(draft.label.trim() !== name ? { label: draft.label.trim() } : {}),
        ...(draft.address.trim() !== provider.address ? { address: draft.address.trim() } : {}),
        ...(draft.key ? { key: draft.key } : {}),
        ...agreed(a, speech),
      },
      say('saved'),
    )
    if (asks(next)) return
    if (next && !next.error) close('change')
    else if (a) focus(`${id}-address`)
  }
  const remove = async (a?: Answer) => {
    const next = await run({ op: 'remove', provider: provider.id, tasks: provider.tasks, ...agreed(a) }, say('removed', { name }))
    if (asks(next)) return
    if (next && !next.error) focus(section)
    else if (a) focus(`${id}-sure`)
  }
  const input = (what: 'label' | 'address' | 'key', label: string, hint = '') =>
    field(look, `${id}-${what}`, label, h('input', {
      ...look.field,
      id: `${id}-${what}`,
      type: what === 'key' ? 'password' : 'text',
      autoComplete: 'off',
      value: draft[what],
      ...(hint ? { 'aria-describedby': `${id}-${what}-hint` } : {}),
      onChange: (e: { target: { value: string } }) => setDraft({ ...draft, [what]: e.target.value }),
    }), hint)
  // removing only ever moves the memories, along with the chat
  const spoken = speech && open === 'change'
  const question = asking !== undefined && h(Question, {
    id: `${id}-move`,
    text: spoken ? moving(say, provider.tasks, memories, asking) : say('consentMove', { provider: asking }),
    moves: !spoken || memories,
    speech: spoken && !memories,
    answer, say, look,
  })
  return h('li', look.row,
    h(small, look.rowHeading, name),
    h('p', look.text, facts.join(', ')),
    h('p', look.text, tasks ? say('usedFor', { tasks }) : say('notUsed')),
    provider.check && h('p', look.text, checkText(say, provider)),
    provider.list?.code && !provider.check && h('p', look.text, say('listOld', { why: reason(say, provider.list.code, provider.list.detail) })),
    h('div', look.buttons,
      button({ ...look.button, 'aria-label': say('checkOne', { name }), onClick: () => void run({ op: 'check', provider: provider.id }, say('checking')) }, say('check')),
      provider.kind === 'address' && button({
        ...look.button,
        id: `${id}-change`,
        'aria-label': say('changeOne', { name }),
        'aria-expanded': open === 'change',
        onClick: () => {
          setDraft({ label: name, address: provider.address, key: '' })
          setAsking(undefined)
          setOpen(open === 'change' ? '' : 'change')
          if (open !== 'change') focus(`${id}-label`)
        },
      }, say('change')),
      !provider.keep && button({
        ...look.button,
        id: `${id}-remove`,
        'aria-label': say(signin ? 'signOutOne' : 'removeOne', { name }),
        'aria-expanded': open === 'remove',
        onClick: () => {
          setAsking(undefined)
          setOpen(open === 'remove' ? '' : 'remove')
          if (open !== 'remove') focus(`${id}-sure`)
        },
      }, say(signin ? 'signOut' : 'remove')),
    ),
    provider.keep && h('p', look.muted, say(provider.keep === 'chat' ? 'e_needed' : 'e_config')),
    open === 'change' && h('form', { ...look.ask, onSubmit: (e: FormEvent) => { e.preventDefault(); void change() } },
      input('label', say('name')),
      input('address', say('address'), say('keyMoves')),
      input('key', say('keyNew')),
      question || h('div', look.buttons,
        h('button', { ...look.primary, type: 'submit' }, say('save')),
        button({ ...look.button, onClick: () => close('change') }, say('cancel')),
      ),
    ),
    open === 'remove' && h('div', { ...look.ask, role: 'group', 'aria-labelledby': `${id}-sure` },
      h('p', { ...look.text, id: `${id}-sure`, tabIndex: -1 }, [
        tasks ? say('removeUsed', { name, tasks }) : say('removeUnused', { name }),
        ...(provider.tasks.includes('recall') ? [say('removeRecall')] : []),
      ].join(' ')),
      question || h('div', look.buttons,
        button({ ...look.primary, onClick: () => void remove() }, say(signin ? 'signOutOne' : 'removeOne', { name })),
        button({ ...look.button, onClick: () => close('remove') }, say('keep')),
      ),
    ),
  )
}

function Connect({ view, vendor, setVendor, ids, say, look, run, small }: Shared & { view: PageView; vendor: string; setVendor(id: string): void; ids: { address: string; vendor: string } }): ReactNode {
  const id = useId()
  const [draft, setDraft] = useState({ address: '', label: '', key: '', models: '', region: 'global', url: '' })
  const waits = useRef(false)
  const entry = view.vendors.find((v) => v.id === vendor)
  const canSignIn = !view.providers.some((p) => p.id === CHATGPT)
  const signin = vendor === CHATGPT && canSignIn
  // The sign-in ends by itself, and its form goes: a focus that was in there goes to the select.
  const inside = useRef(false)
  const pending = view.signin.pending
  useEffect(() => {
    if (pending) return
    if (inside.current && document.activeElement === document.body) focus(ids.vendor)
    inside.current = false
  }, [pending, ids.vendor])
  const start = async () => {
    const next = await run({ op: 'signin' }, say('signInWaits'))
    if (next?.signin.pending) focus(`${id}-open`)
  }
  const connect = async (event: FormEvent) => {
    event.preventDefault()
    if (waits.current) return
    waits.current = true
    const own = entry ? {} : { address: draft.address, label: draft.label, models: draft.models }
    const known = new Set(view.providers.map((p) => p.id))
    const next = await run({ op: 'connect', ...(entry ? { vendor, region: draft.region } : own), key: draft.key })
    waits.current = false
    if (!next || next.error) return
    setDraft({ ...draft, address: '', label: '', key: '', models: '' })
    const made = next.providers.find((p) => !known.has(p.id))
    if (made) await run({ op: 'check', provider: made.id }, say('connected', { name: made.label }))
  }
  const input = (what: 'address' | 'label' | 'key' | 'models' | 'url', label: string, hint = '', input_ = `${id}-${what}`) =>
    field(look, input_, label, h('input', {
      ...look.field,
      id: input_,
      type: what === 'key' ? 'password' : 'text',
      autoComplete: 'off',
      autoCapitalize: 'none',
      spellCheck: false,
      value: draft[what],
      ...(hint ? { 'aria-describedby': `${input_}-hint` } : {}),
      onChange: (e: { target: { value: string } }) => setDraft({ ...draft, [what]: e.target.value }),
    }), hint)
  return h('div', look.row,
    h(small, look.rowHeading, say('connectTitle')),
    field(look, ids.vendor, say('provider'), h('select', { ...look.field, id: ids.vendor, value: signin || entry ? vendor : OWN, onChange: (e: { target: { value: string } }) => setVendor(e.target.value) },
      h('option', { value: OWN }, say('ownAddress')),
      canSignIn && h('option', { value: CHATGPT }, say('chatgpt')),
      view.vendors.map((v) => h('option', { key: v.id, value: v.id }, v.name)),
    )),
    signin
      ? h('div', null,
        h('p', look.muted, say('signInWhy')),
        view.signin.pending
          ? h('form', { onFocus: () => { inside.current = true }, onSubmit: (e: FormEvent) => { e.preventDefault(); if (draft.url.trim()) void run({ op: 'signin', url: draft.url.trim() }, say('signInWaits')) } },
            h('p', look.text, h('a', { ...look.link, id: `${id}-open`, href: view.signin.url, target: '_blank', rel: 'noopener noreferrer' }, say('signInOpen'))),
            input('url', say('signInPaste'), say('signInThen')),
            h('div', look.buttons,
              h('button', { ...look.primary, type: 'submit' }, say('signInUse')),
              button({ ...look.button, onClick: () => { void run({ op: 'signin', stop: true }); focus(ids.vendor) } }, say('cancel')),
            ))
          : button({ ...look.primary, onClick: () => void start() }, say('signIn')),
      )
      : h('form', { onSubmit: (e: FormEvent) => void connect(e) },
        !entry && input('address', say('address'), say('addressHint'), ids.address),
        entry?.regions && field(look, `${id}-region`, say('region'), h('select', { ...look.field, id: `${id}-region`, value: draft.region, onChange: (e: { target: { value: string } }) => setDraft({ ...draft, region: e.target.value }) },
          h('option', { value: 'global' }, say('regionGlobal')),
          h('option', { value: 'cn' }, say('regionCn')),
        )),
        input('key', say(entry ? 'key' : 'keyOptional')),
        entry?.key_url && h('p', look.text, h('a', { ...look.link, href: entry.key_url, target: '_blank', rel: 'noopener noreferrer' }, say('keyPage', { name: entry.name }))),
        !entry && input('label', say('name')),
        !entry && input('models', say('modelNames')),
        h('div', look.buttons, h('button', { ...look.primary, type: 'submit' }, say('connect'))),
      ),
  )
}

/** Whether a task without a choice is done by the config file's model. */
function fromFile(view: PageView, task: TaskView): boolean {
  if (task.id === 'chat' || task.id === 'standin') return true
  return task.id === 'background' && view.tasks.find((t) => t.id === 'chat')?.automatic.model === task.automatic.model
}

/** A pick waits a moment, so that going through a list with the arrow keys saves only the last. */
function useResting(): (save: () => void) => void {
  const waiting = useRef<{ timer: ReturnType<typeof setTimeout>; save(): void } | undefined>(undefined)
  // leaving the page saves what was still resting
  useEffect(() => () => {
    const row = waiting.current
    if (row) {
      clearTimeout(row.timer)
      row.save()
    }
  }, [])
  return (save) => {
    clearTimeout(waiting.current?.timer)
    const go = () => {
      waiting.current = undefined
      save()
    }
    waiting.current = { timer: setTimeout(go, REST_MS), save: go }
  }
}

/**
 * The model of one chat, for its menu: a labelled select that starts with *As under Models*. A pick
 * is saved at once a moment later, and the line below says so.
 */
export function ChatModel({ lang, look, chat, ask, why }: Pick<PageProps, 'lang' | 'look' | 'ask' | 'why'> & { chat: string }): ReactNode {
  const say = words(lang)
  const id = useId()
  const [view, setView] = useState<PageView | undefined>()
  const [draft, setDraft] = useState<string | undefined>()
  const [said, setSaid] = useState('')
  const rest = useResting()
  useEffect(() => {
    let alive = true
    ask({ op: 'thread', chat }).then((v) => {
      if (!alive) return
      setView(v)
      if (v.error) setSaid(reason(say, v.error.code, v.error.detail))
    }).catch((error: unknown) => { if (alive) setSaid(say('failed', { why: why(error) })) })
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per chat: the words and ways stay
  }, [chat])
  const pick = (value: string) => {
    setSaid('')
    setDraft(value)
    rest(() => {
      const [source = '', model = ''] = value.split('\n')
      ask({ op: 'thread', chat, source, model }).then((v) => {
        setView(v)
        setSaid(v.error ? say('failed', { why: reason(say, v.error.code, v.error.detail) }) : say('saved'))
      }).catch((error: unknown) => setSaid(say('failed', { why: why(error) }))).finally(() => setDraft((d) => (d === value ? undefined : d)))
    })
  }
  const own = view?.thread
  const now = own?.source ? at(own.source, own.model) : ''
  const groups = view ? offers(say, view, { needs: 'talk' }) : []
  const listed = groups.some((g) => g.models.some((m) => m.value === now))
  return h('div', null,
    view ? own && field(look, id, say('chatModel'), h('select', { ...look.field, id, 'aria-describedby': `${id}-hint`, value: draft ?? now, onChange: (e: { target: { value: string } }) => pick(e.target.value) },
      h('option', { value: '' }, say('chatModelAuto')),
      now && !listed && h('option', { value: now }, say('option', { model: own.model, provider: own.provider })),
      groups.map((g) => h('optgroup', { key: g.id, label: g.label }, g.models.map((m) => h('option', { key: m.value, value: m.value }, m.text)))),
    ), say('chatModelWhy')) : !said && h('p', look.text, say('loading')),
    h('p', { ...look.status, role: 'status' }, said),
  )
}

function TaskRow({ id, task, view, say, look, run, hear, why, tell, small }: Shared & { id: string; task: TaskView; view: PageView }): ReactNode {
  const [draft, setDraft] = useState<string | undefined>()
  const [asking, setAsking] = useState<{ value: string; provider: string } | undefined>()
  const rest = useResting()
  const name = taskName(say, task.id)
  const speech = SPEECH.includes(task.id)
  const now = at(task.source, task.source === 'off' ? '' : task.model)
  const save = async (value: string, a?: Answer) => {
    const [source = '', model = ''] = value.split('\n')
    const next = await run({ op: 'choose', task: task.id, source, model, ...agreed(a) }, say('saved'))
    if (next?.error?.code === 'consent') {
      setAsking({ value, provider: next.error.detail })
      focus(`${id}-sure`)
      return
    }
    // a newer pick made meanwhile stays on screen
    setDraft((d) => (d === value ? undefined : d))
  }
  const pick = (value: string) => {
    tell('')
    setAsking(undefined)
    setDraft(value)
    rest(() => void save(value))
  }
  const answer = (a: Answer) => {
    setAsking(undefined)
    if (a !== 'no' && asking) void save(asking.value, a)
    else setDraft(undefined)
    focus(`${id}-model`)
  }
  const groups = offers(say, view, task)
  const listed = groups.some((g) => g.models.some((m) => m.value === now))
  const auto = task.automatic
  const automatic = auto.model
    ? say(task.id === 'call' ? 'asInChat' : fromFile(view, task) ? 'standinOption' : 'auto', auto)
    : task.id === 'chat' ? say('nothingChosen') : speech ? say('offSpeech') : say('autoNone')
  const about = [taskState(say, task), task.source && task.fit !== 'yes' && task.state !== 'off' ? say(task.fit === 'no' ? 'fitNo' : 'fitUnknown') : '', task.unlisted ? say('unlisted') : '', standinLine(say, task)]
  const recall = view.recall
  return h('div', look.row,
    h(small, look.rowHeading, name),
    h('p', { ...look.muted, id: `${id}-why` }, say(`w_${task.id}`)),
    h('label', { ...look.label, htmlFor: `${id}-model` }, say('modelFor', { task: name })),
    h('select', { ...look.field, id: `${id}-model`, 'aria-describedby': `${id}-now`, value: draft ?? now, onChange: (e: { target: { value: string } }) => pick(e.target.value) },
      (task.id !== 'chat' || auto.model || !task.source) && h('option', { value: '' }, automatic),
      task.id === 'recall' && h('option', { value: 'off\n' }, say('offOption')),
      now && !listed && task.source !== 'off' && h('option', { value: now }, say('option', { model: task.model, provider: task.provider })),
      groups.map((g) => h('optgroup', { key: g.id, label: g.label }, g.models.map((m) => h('option', { key: m.value, value: m.value }, m.text)))),
    ),
    h('p', { ...look.text, id: `${id}-now` }, about.filter(Boolean).join(' ')),
    !groups.length && h('p', look.text, say('noneFits')),
    asking && h(Question, {
      id: `${id}-sure`,
      text: speech ? moving(say, [task.id], false, asking.provider) : say(task.id === 'recall' ? 'consent' : 'consentMove', asking),
      moves: !speech && task.id !== 'recall',
      speech, answer, say, look,
    }),
    !!task.effort?.levels.length && h(Effort, { effort: task.effort, say, look, run, tell }),
    task.id === 'speak' && task.source && h(Voice, { key: `${task.source} ${task.model}`, task, say, look, run, hear, why, tell }),
    task.state !== 'off' && task.state !== 'none' && h('div', look.buttons,
      button({ ...look.button, 'aria-label': say('checkOne', { name }), onClick: () => void run({ op: 'check', task: task.id }, say('checking')) }, say('check')),
      task.id === 'recall' && button({ ...look.button, onClick: () => void run(recall.state === 'running' ? { op: 'recall', stop: true } : { op: 'recall' }) }, say(recall.state === 'running' ? 'rereadStop' : 'reread')),
    ),
    task.id === 'recall' && task.state !== 'off' && task.state !== 'none' && h('p', look.text, recallText(say, recall)),
  )
}

/** How long the chat's model thinks before it answers: only the levels it has. */
function Effort({ effort, say, look, run, tell }: Pick<Shared, 'say' | 'look' | 'run' | 'tell'> & { effort: NonNullable<TaskView['effort']> }): ReactNode {
  const id = useId()
  const [draft, setDraft] = useState<string | undefined>()
  const rest = useResting()
  const level = (name: string) => say(`lv_${name}` as Word)
  const pick = (value: string) => {
    tell('')
    setDraft(value)
    rest(() => void run({ op: 'effort', level: value }, say('saved')).then(() => setDraft((d) => (d === value ? undefined : d))))
  }
  return field(look, id, say('effort'), h('select', { ...look.field, id, 'aria-describedby': `${id}-hint`, value: draft ?? effort.chosen, onChange: (e: { target: { value: string } }) => pick(e.target.value) },
    h('option', { value: '' }, effort.automatic ? say('effortAutoIs', { level: level(effort.automatic) }) : say('effortAuto')),
    effort.levels.map((name) => h('option', { key: name, value: name }, level(name))),
  ), say('effortHint'))
}

const SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2]

/** The voice and its speed. The names come from the service where it lists them. */
function Voice({ task, say, look, run, hear, why, tell }: Pick<Shared, 'say' | 'look' | 'run' | 'hear' | 'why' | 'tell'> & { task: TaskView }): ReactNode {
  const id = useId()
  const [voice, setVoice] = useState(task.voice ?? '')
  const [speed, setSpeed] = useState(String(task.speed || 1))
  const waits = task.voices_wait === true
  useEffect(() => {
    if (waits) void run({ op: 'voices' })
  }, [waits, run])
  // the account's first voice, once the list is there and nothing was written meanwhile
  const kept = useRef(task.voice ?? '')
  useEffect(() => {
    const before = kept.current
    kept.current = task.voice ?? ''
    setVoice((now) => (now === before ? kept.current : now))
  }, [task.voice])
  // the same for the speed: it may have been changed on another device
  const keptSpeed = useRef(String(task.speed || 1))
  useEffect(() => {
    const before = keptSpeed.current
    keptSpeed.current = String(task.speed || 1)
    setSpeed((now) => (now === before ? keptSpeed.current : now))
  }, [task.speed])
  // a voice with one speed gets none; the server keeps the saved one for other voices
  const chosen = task.has_speed === false ? undefined : Number(speed)
  const names = [...new Set([...(task.voices ?? []), ...(task.voices?.length && task.voice ? [task.voice] : [])])]
  const save = async (event: FormEvent) => {
    event.preventDefault()
    await run({ op: 'voice', voice: voice.trim(), ...(chosen === undefined ? {} : { speed: chosen }) }, say('saved'))
  }
  const set = (e: { target: { value: string } }) => setVoice(e.target.value)
  const listen = () => {
    tell('')
    hear?.(say('sample'), voice.trim(), chosen).catch((error: unknown) => {
      const { code, message } = error as { code?: string; message?: string }
      tell(say('failed', { why: code ? reason(say, code, message ?? '') : why(error) }))
    })
  }
  const speeds = [...new Set([...(task.speeds?.length ? task.speeds : SPEEDS), ...(task.speed ? [task.speed] : [])])].sort((a, b) => a - b)
  return h('form', { onSubmit: (e: FormEvent) => void save(e) },
    field(look, `${id}-voice`, say('voice'), names.length
      ? h('select', { ...look.field, id: `${id}-voice`, value: voice, onChange: set },
          h('option', { value: '' }, say('voiceAny')),
          names.map((n) => h('option', { key: n, value: n }, task.voice_names?.[n] || n)))
      : h('input', { ...look.field, id: `${id}-voice`, type: 'text', autoComplete: 'off', 'aria-describedby': `${id}-voice-hint`, value: voice, onChange: set }),
    names.length ? '' : say('voiceHint')),
    task.has_speed !== false && field(look, `${id}-speed`, say('speed'), h('select', { ...look.field, id: `${id}-speed`, 'aria-describedby': `${id}-speed-hint`, value: speed, onChange: (e: { target: { value: string } }) => setSpeed(e.target.value) },
      speeds.map((n) => h('option', { key: n, value: String(n) }, say('speedTimes', { n }))),
    ), say('speedHint')),
    task.goes_to && h('p', look.text, say('speakGoes', { provider: task.goes_to })),
    h('div', look.buttons,
      hear && button({ ...look.button, onClick: listen }, say('try')),
      h('button', { ...look.button, type: 'submit' }, say('save')),
    ),
  )
}

function ChatMore({ chat, say, look, run }: Shared & { chat: { proxy: string; tool_mode: string } }): ReactNode {
  const id = useId()
  const [proxy, setProxy] = useState<string | undefined>()
  const [mode, setMode] = useState<string | undefined>()
  const save = async (event: FormEvent) => {
    event.preventDefault()
    // the server shows a password in it as dots: sent only once edited
    const next = await run({ op: 'chat', ...(proxy !== undefined ? { proxy } : {}), ...(mode !== undefined ? { tool_mode: mode } : {}) }, say('saved'))
    if (next && !next.error) {
      setProxy(undefined)
      setMode(undefined)
    }
  }
  return h('details', look.row,
    h('summary', look.label, say('more')),
    h('form', { onSubmit: (e: FormEvent) => void save(e) },
      field(look, `${id}-mode`, say('toolMode'), h('select', { ...look.field, id: `${id}-mode`, value: mode ?? chat.tool_mode, onChange: (e: { target: { value: string } }) => setMode(e.target.value) },
        h('option', { value: 'auto' }, say('toolAuto')),
        h('option', { value: 'native' }, say('toolNative')),
        h('option', { value: 'prompt' }, say('toolPrompt')),
      )),
      field(look, `${id}-proxy`, say('proxy'), h('input', { ...look.field, id: `${id}-proxy`, type: 'text', autoComplete: 'off', value: proxy ?? chat.proxy, onChange: (e: { target: { value: string } }) => setProxy(e.target.value) })),
      h('div', look.buttons, h('button', { ...look.primary, type: 'submit' }, say('save'))),
    ),
  )
}

function Scan({ view, byHand, say, look, run, big, small }: Shared & { view: PageView; byHand(): void }): ReactNode {
  const id = useId()
  const [range, setRange] = useState('')
  const scan = view.scan
  const runs = scan.state === 'running'
  const own = scan.own[0]
  const hint = scanHint(say, scan)
  const label = own ? say('scanRange', { own }) : say('scanRangeNone')
  return h('div', look.row,
    h(big, look.rowHeading, say('scanTitle')),
    h('p', look.muted, say('scanWhy')),
    h('form', { onSubmit: (e: FormEvent) => { e.preventDefault(); void run(runs ? { op: 'scan', stop: true } : { op: 'scan', range: range.trim() }, runs ? '' : say('scanStarted')) } },
      field(look, `${id}-range`, label, h('input', { ...look.field, id: `${id}-range`, type: 'text', autoComplete: 'off', value: range, onChange: (e: { target: { value: string } }) => setRange(e.target.value) })),
      // one button for both, so the focus stays on it
      h('div', look.buttons, h('button', { ...look.primary, type: 'submit' }, say(runs ? 'scanStop' : 'scanStart'))),
    ),
    scan.state !== 'idle' && h('p', look.text,
      runs
        ? say('scanRuns', { range: scan.range, percent: scan.total ? Math.floor((scan.done * 100) / scan.total) : 0 })
        : say(scan.state === 'done' ? 'scanDone' : 'scanStopped', { n: scan.found.length })),
    scan.found.length > 0 && h('ul', look.list, scan.found.map((found) => h(FoundRow, { key: found.address, found, view, say, look, run, small }))),
    hint && h('p', look.text, hint),
    hint && h('div', look.buttons, button({ ...look.button, onClick: byHand }, say('scanByHand'))),
  )
}

function FoundRow({ found, view, say, look, run, small }: Omit<Shared, 'tell' | 'big' | 'hear' | 'why'> & { found: Found; view: PageView }): ReactNode {
  const id = useId()
  const [key, setKey] = useState('')
  const waits = useRef(false)
  const have = view.providers.some((p) => p.address.replace(/\/$/, '') === found.address)
  const name = say('scanFound', { kind: found.kind, host: `${found.host}:${found.port}` })
  const connect = async (event: FormEvent) => {
    event.preventDefault()
    if (have || waits.current) return
    waits.current = true
    await run({ op: 'connect', address: found.address, label: name, key }, say('connected', { name }))
    waits.current = false
  }
  const what = found.needs_key ? say('scanNeedsKey') : found.models.length ? `${count(say, found.models.length)}: ${found.models.join(', ')}` : say('scanEmpty')
  return h('li', look.row,
    h(small, look.rowHeading, name),
    h('p', look.text, what),
    h('form', { onSubmit: (e: FormEvent) => void connect(e) },
      found.needs_key && !have && field(look, `${id}-key`, say('scanKey', { name }), h('input', { ...look.field, id: `${id}-key`, type: 'password', autoComplete: 'off', value: key, onChange: (e: { target: { value: string } }) => setKey(e.target.value) })),
      (found.models.length > 0 || found.needs_key) && h('div', look.buttons, h('button', { ...look.button, type: 'submit', 'aria-disabled': have }, say(have ? 'scanHave' : 'scanConnect', { name }))),
    ),
  )
}
