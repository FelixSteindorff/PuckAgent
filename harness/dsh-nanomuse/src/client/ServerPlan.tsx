/**
 * The goals and routines on the account's server, at the top of the Goals room: every device
 * shows and changes the same ones, the server alone works on them. A row is a list entry with
 * its state in words and one menu; Edit opens a form of plain, labelled fields.
 */
import { createElement as h, useState, type FormEvent, type ReactNode } from 'react'
import type { ServerGoal, ServerInterest, ServerPlan, ServerRoutine } from '../server-plan.ts'
import type { ServerRooms, ServerTrigger } from '../server-rooms.ts'
import { failureText, type Translate } from './api.ts'
import type { Words } from './locales.ts'
import { roomsCall } from './rooms.ts'
import { MoreButton, Sheet } from './ui.tsx'

export const change = (body: Record<string, unknown>) => roomsCall<{ id: string }>('plan', body)
const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'] as const

interface Cadence { kind: '' | 'once' | 'daily' | 'weekdays' | 'weekly' | 'monthly'; day: string; time: string }

function readCadence(spec: string): Cadence {
  const [kind = '', ...rest] = spec.split(' ')
  const time = rest.find((part) => part.includes(':')) ?? '09:00'
  const day = rest.find((part) => !part.includes(':')) ?? (kind === 'monthly' ? '1' : 'mon')
  return { kind: kind as Cadence['kind'], day, time: time.padStart(5, '0') }
}

const writeCadence = ({ kind, day, time }: Cadence): string =>
  !kind || kind === 'once' ? '' : [kind, kind === 'weekly' || kind === 'monthly' ? day : '', time].filter(Boolean).join(' ')

const dayName = (index: number, lang: string): string => new Date(2024, 0, 1 + index).toLocaleDateString(lang || undefined, { weekday: 'long' })

export function cadenceWords(t: Translate, spec: string, lang: string): string {
  const { kind, day, time } = readCadence(spec)
  const name: Record<string, Words> = { daily: 'planDaily', weekdays: 'planWeekdays', weekly: 'planWeekly', monthly: 'planMonthly' }
  if (!name[kind]) return ''
  return [t(name[kind]!), kind === 'weekly' ? dayName(Math.max(0, DAYS.indexOf(day as (typeof DAYS)[number])), lang) : kind === 'monthly' ? day : '', time].filter(Boolean).join(', ')
}

export const when = (iso: string, lang: string): string => {
  // a day without a time is that day here, whatever the time zone
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) return new Date(`${iso}T00:00`).toLocaleDateString(lang || undefined, { weekday: 'short', day: 'numeric', month: 'short' })
  const at = new Date(iso)
  return iso && !Number.isNaN(at.getTime()) ? at.toLocaleString(lang || undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
}

type Editing = { goal: ServerGoal } | { routine: ServerRoutine | undefined }

/** `part`: only the goals (with what matters to the person); without it, everything. The routines beside the rooms are in ServerRoutines.tsx. */
export function ServerPlanSection({ t, plan, lang, onFail, part }: { part?: 'goals'; t: Translate; plan: ServerPlan; lang: string; onFail(err: unknown): void }): ReactNode {
  const [editing, setEditing] = useState<Editing>()
  const [said, setSaid] = useState('')
  const writable = plan.writable === true
  if (!writable && !plan.goals.length && !plan.routines.length) return null
  const goals = plan.goals
  const routines = part === 'goals' ? [] : plan.routines
  const act = (body: Record<string, unknown>, done = '') => { setSaid(''); change(body).then(() => setSaid(done)).catch(onFail) }

  const row = (id: string, title: string, sub: string, menu: ReactNode) => h('li', { key: id, className: 'nm-goal' },
    h('div', { className: 'nm-goal-main' }, h('div', { className: 'nm-goal-title' }, title), sub ? h('div', { className: 'nm-goal-sub' }, sub) : null), menu)

  const goalRow = (goal: ServerGoal) => {
    const paused = goal.status === 'paused'
    return row(goal.id, goal.title, [paused ? t('serverPlanPaused') : '', goal.waitingFor ? `${t('planWaitingFor')}: ${goal.waitingFor}${goal.recheck ? `, ${t('planRecheck')} ${goal.recheck}` : ''}` : '', goal.progress, goal.waitingFor ? '' : goal.next, goal.due, goal.note].filter(Boolean).join(' · '),
      writable ? h(MoreButton, { label: `${t('more')}: ${goal.title}`, size: 28, items: [
        { id: 'edit', label: t('planEdit'), onSelect: () => setEditing({ goal }) },
        ...(goal.waitingFor ? [{ id: 'arrived', label: t('planArrived'), onSelect: () => act({ op: 'goal_change', id: goal.id, waiting_for: '' }) }] : []),
        ...(paused ? [] : [{ id: 'run', label: t('planWorkNow'), onSelect: () => act({ op: 'goal_run', id: goal.id }, t('planWorking')) }]),
        { id: 'pause', label: t(paused ? 'planResume' : 'planPause'), onSelect: () => act({ op: 'goal_change', id: goal.id, status: paused ? 'active' : 'paused' }) },
        { id: 'done', label: t('goalMarkDone'), onSelect: () => act({ op: 'goal_change', id: goal.id, status: 'done' }) },
        'sep',
        { id: 'delete', label: t('goalDelete'), danger: true, onSelect: () => { if (window.confirm(t('planGoalDeleteConfirm', { title: goal.title }))) act({ op: 'goal_delete', id: goal.id }) } },
      ] }) : null)
  }
  const routineRow = (routine: ServerRoutine) => row(routine.id, routine.title,
    [routine.paused ? t('serverPlanPaused') : '', cadenceWords(t, routine.repeat, lang), routine.paused ? '' : when(routine.nextAt, lang)].filter(Boolean).join(' · '),
    writable ? h(MoreButton, { label: `${t('more')}: ${routine.title.slice(0, 80)}`, size: 28, items: [
      { id: 'edit', label: t('planEdit'), onSelect: () => setEditing({ routine }) },
      ...(routine.paused ? [] : [{ id: 'run', label: t('planWorkNow'), onSelect: () => act({ op: 'routine_run', id: routine.id }, t('planWorking')) }]),
      { id: 'pause', label: t(routine.paused ? 'planResume' : 'planPause'), onSelect: () => act({ op: 'routine_change', id: routine.id, paused: !routine.paused }) },
      'sep',
      { id: 'delete', label: t('planEnd'), danger: true, onSelect: () => { if (window.confirm(t('planEndConfirm'))) act({ op: 'routine_delete', id: routine.id }) } },
    ] }) : null)

  return h('section', { 'aria-labelledby': 'nm-server-plan' },
    h('h2', { id: 'nm-server-plan', className: 'nm-room-h2' }, t('serverPlan')),
    h('p', { className: 'nm-sheet-fine' }, t(goals.length || routines.length ? 'planWhy' : 'planEmpty')),
    h('ul', { style: { listStyle: 'none', margin: 0, padding: 0 } }, goals.map(goalRow), routines.map(routineRow)),
    h('p', { className: 'nm-sheet-fine', role: 'status' }, said),
    writable && part !== 'goals' ? h('button', { type: 'button', className: 'nm-pill nm-pill-ghost nm-pill-sm', onClick: () => setEditing({ routine: undefined }) }, t('planNewRoutine')) : null,
    plan.interests ? h(InterestList, { t, interests: plan.interests, writable, act }) : null,
    editing && 'goal' in editing ? h(GoalForm, { key: editing.goal.id, t, lang, goal: editing.goal, onClose: () => setEditing(undefined) }) : null,
    editing && 'routine' in editing ? h(RoutineForm, { key: editing.routine?.id ?? 'new', t, lang, routine: editing.routine, onClose: () => setEditing(undefined) }) : null)
}

const LEVELS: [number, Words][] = [[5, 'interestVery'], [4, 'interestImportant'], [3, 'interestYes'], [2, 'interestLittle'], [1, 'interestNo']]

/** What matters to the person, as the server ranks it; a level they choose stays. */
function InterestList({ t, interests, writable, act }: { t: Translate; interests: ServerInterest[]; writable: boolean; act(body: Record<string, unknown>): void }): ReactNode {
  const [topic, setTopic] = useState('')
  const words = (level: number) => t(LEVELS.find(([n]) => n === level)?.[1] ?? 'interestLittle')
  return h('div', { role: 'group', 'aria-labelledby': 'nm-interests' },
    h('h2', { id: 'nm-interests', className: 'nm-room-h2' }, t('interests')),
    h('p', { className: 'nm-sheet-fine' }, t('interestsWhy')),
    h('ul', { style: { listStyle: 'none', margin: 0, padding: 0 } }, interests.map((i) => h('li', { key: i.id, className: 'nm-goal' },
      h('div', { className: 'nm-goal-main' }, h('div', { className: 'nm-goal-title' }, i.topic), writable ? null : h('div', { className: 'nm-goal-sub' }, words(i.level))),
      writable ? h('select', { className: 'nm-field', 'aria-label': `${t('interestLevel')}: ${i.topic}`, value: i.chosen ? String(i.level) : '0', onChange: (e: FormEvent<HTMLSelectElement>) => act({ op: 'interest_level', id: i.id, level: Number(e.currentTarget.value) }) },
        h('option', { value: '0' }, i.chosen ? t('interestAuto') : `${t('interestAuto')}: ${words(i.level)}`),
        LEVELS.map(([level, key]) => h('option', { key: level, value: String(level) }, t(key)))) : null,
      writable ? h('button', { type: 'button', className: 'nm-pill nm-pill-ghost nm-pill-sm', 'aria-label': `${t('goalDelete')}: ${i.topic}`, onClick: () => act({ op: 'interest_delete', id: i.id }) }, t('goalDelete')) : null))),
    writable ? h('form', { className: 'nm-sheet-actions', onSubmit: (e: FormEvent) => { e.preventDefault(); if (topic.trim()) { act({ op: 'interest_new', topic: topic.trim() }); setTopic('') } } },
      h('input', { className: 'nm-field', value: topic, maxLength: 90, 'aria-label': t('interestNew'), placeholder: t('interestNew'), onChange: (e: FormEvent<HTMLInputElement>) => setTopic(e.currentTarget.value) }),
      h('button', { type: 'submit', className: 'nm-pill nm-pill-sm', disabled: !topic.trim() }, t('interestAdd'))) : null)
}

function CadenceFields({ t, lang, label, value, none, onChange }: { t: Translate; lang: string; label: string; value: Cadence; none: 'planNever' | 'planOnce'; onChange(next: Cadence): void }): ReactNode {
  const pick = (patch: Partial<Cadence>) => onChange({ ...value, ...patch })
  const kinds: [Cadence['kind'], Words][] = [['daily', 'planDaily'], ['weekdays', 'planWeekdays'], ['weekly', 'planWeekly'], ['monthly', 'planMonthly'], [none === 'planOnce' ? 'once' : '', none]]
  return h('div', null,
    h('label', null, label, ' ', h('select', { className: 'nm-field', value: value.kind, onChange: (e: FormEvent<HTMLSelectElement>) => { const kind = e.currentTarget.value as Cadence['kind']; pick({ kind, day: kind === 'monthly' ? '1' : 'mon' }) } },
      kinds.map(([kind, words]) => h('option', { key: kind, value: kind }, t(words))))),
    value.kind === 'weekly' || value.kind === 'monthly'
      ? h('label', null, t('planDay'), ' ', h('select', { className: 'nm-field', value: value.day, onChange: (e: FormEvent<HTMLSelectElement>) => pick({ day: e.currentTarget.value }) },
          value.kind === 'weekly' ? DAYS.map((day, i) => h('option', { key: day, value: day }, dayName(i, lang))) : Array.from({ length: 31 }, (_, i) => h('option', { key: i, value: String(i + 1) }, String(i + 1)))))
      : null,
    value.kind ? h('label', null, t('planTime'), ' ', h('input', { className: 'nm-field', type: 'time', required: true, value: value.time, onChange: (e: FormEvent<HTMLInputElement>) => pick({ time: e.currentTarget.value }) })) : null)
}

/** The form's frame: its save button, the error, the wait. */
function EditSheet({ t, title, ready, body, onClose, children }: { t: Translate; title: string; ready: boolean; body(): Record<string, unknown>; onClose(): void; children?: ReactNode }): ReactNode {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const save = (event: FormEvent) => {
    event.preventDefault()
    if (busy || !ready) return
    setBusy(true)
    setError(undefined)
    change(body()).then(onClose).catch((err: unknown) => { setError(failureText(t, err)); setBusy(false) })
  }
  return h(Sheet, { title, closeLabel: t('close'), onClose,
    footer: h('div', { className: 'nm-sheet-actions' },
      h('span', { style: { flex: 1 } }),
      h('button', { type: 'button', className: 'nm-pill nm-pill-ghost nm-pill-sm', onClick: onClose }, t('cancel')),
      h('button', { type: 'submit', form: 'nm-plan-form', className: 'nm-pill nm-pill-sm', disabled: busy || !ready }, busy ? t('planSaving') : t('save'))) },
    h('form', { id: 'nm-plan-form', className: 'nm-sheet-form', onSubmit: save }, children, error ? h('div', { className: 'nm-room-error', role: 'alert' }, error) : null))
}

function GoalForm({ t, lang, goal, onClose }: { t: Translate; lang: string; goal: ServerGoal; onClose(): void }): ReactNode {
  const [title, setTitle] = useState(goal.title)
  const [about, setAbout] = useState(goal.about)
  const [due, setDue] = useState(goal.due)
  const [cadence, setCadence] = useState(() => readCadence(goal.checkIn))
  const [doneWhen, setDoneWhen] = useState(goal.doneWhen)
  const [waitingFor, setWaitingFor] = useState(goal.waitingFor)
  const [recheck, setRecheck] = useState(goal.recheck)
  const [step, setStep] = useState('')
  const [failure, setFailure] = useState<string>()
  const toggle = (index: number, done: boolean) => { change({ op: 'goal_change', id: goal.id, step_index: index, step_status: done ? 'done' : 'pending' }).catch((err: unknown) => setFailure(failureText(t, err))) }
  const [ticked, setTicked] = useState<Record<number, boolean>>({})
  const body = () => {
    const checkIn = writeCadence(cadence)
    return {
      op: 'goal_change', id: goal.id, ...(title.trim() !== goal.title ? { title } : {}), ...(about !== goal.about ? { description: about } : {}),
      ...(due !== goal.due ? { due } : {}), ...(checkIn !== goal.checkIn ? { check_in: checkIn } : {}),
      ...(doneWhen.trim() !== goal.doneWhen ? { done_when: doneWhen.trim() } : {}), ...(waitingFor.trim() !== goal.waitingFor ? { waiting_for: waitingFor.trim() } : {}), ...(waitingFor.trim() && recheck && recheck !== goal.recheck ? { recheck } : {}), ...(step.trim() ? { step_new: step.trim() } : {}),
    }
  }
  return h(EditSheet, { t, title: t('planEditGoal'), ready: Boolean(title.trim()), body, onClose },
    h('label', null, t('planTitle'), h('input', { className: 'nm-field', value: title, maxLength: 200, 'data-modal-autofocus': true, onChange: (e: FormEvent<HTMLInputElement>) => setTitle(e.currentTarget.value) })),
    h('label', null, t('planAbout'), h('textarea', { className: 'nm-textarea', rows: 5, maxLength: 4000, value: about, onChange: (e: FormEvent<HTMLTextAreaElement>) => setAbout(e.currentTarget.value) })),
    h('label', null, t('goalDueDate'), ' ', h('input', { className: 'nm-field', type: 'date', value: due, onChange: (e: FormEvent<HTMLInputElement>) => setDue(e.currentTarget.value) })),
    h(CadenceFields, { t, lang, label: t('planReport'), value: cadence, none: 'planNever', onChange: setCadence }),
    h('label', null, t('planDoneWhen'), h('input', { className: 'nm-field', value: doneWhen, maxLength: 300, onChange: (e: FormEvent<HTMLInputElement>) => setDoneWhen(e.currentTarget.value) })),
    h('label', null, t('planWaitingFor'), h('input', { className: 'nm-field', value: waitingFor, maxLength: 300, onChange: (e: FormEvent<HTMLInputElement>) => setWaitingFor(e.currentTarget.value) })),
    waitingFor.trim() ? h('label', null, t('planRecheck'), ' ', h('input', { className: 'nm-field', type: 'date', value: recheck, onChange: (e: FormEvent<HTMLInputElement>) => setRecheck(e.currentTarget.value) })) : null,
    goal.steps.length ? h('fieldset', null, h('legend', null, t('planSteps')),
      goal.steps.map((s) => h('label', { key: s.index, className: 'nm-feed-routine' },
        h('input', { type: 'checkbox', checked: ticked[s.index] ?? s.done, onChange: (e: FormEvent<HTMLInputElement>) => { const done = e.currentTarget.checked; setTicked((all) => ({ ...all, [s.index]: done })); toggle(s.index, done) } }), s.title))) : null,
    h('label', null, t('planNewStep'), h('input', { className: 'nm-field', value: step, maxLength: 300, onChange: (e: FormEvent<HTMLInputElement>) => setStep(e.currentTarget.value) })),
    failure ? h('div', { className: 'nm-room-error', role: 'alert' }, failure) : null)
}

const EVENTS: [string, Words][] = [['mail', 'trMail'], ['watch', 'trWatchKind'], ['event', 'trEvent'], ['device', 'trDevice']]

/** Its name; a watch nobody named has one in the person's language. */
export const eventName = (t: Translate, event: ServerTrigger): string => event.title || (event.kind === 'watch' ? t('trWatchName') : event.text)

/** When an event routine runs, in words. */
export function eventWhen(t: Translate, event: Pick<ServerTrigger, 'kind' | 'match' | 'leadMinutes'>): string {
  const what = event.kind === 'mail' ? t('trOnMail') : event.kind === 'watch' ? t('trOnWatch') : event.kind === 'event' ? t('trOnEvent', { n: event.leadMinutes }) : event.kind === 'device' ? t('trOnDevice') : t('trOnHook')
  return event.match ? `${what}, ${t('trWith', { match: event.match })}` : what
}

/** An event routine opened for a change. What it waits for was chosen when it was made. */
export function EventForm({ t, event, onClose }: { t: Translate; event: ServerTrigger; onClose(): void }): ReactNode {
  const shown = eventName(t, event).slice(0, 80)
  const [title, setTitle] = useState(shown)
  const [text, setText] = useState(event.text)
  const [match, setMatch] = useState(event.match)
  const [lead, setLead] = useState(String(event.leadMinutes))
  const body = () => ({ op: 'trigger_change', id: event.id, text: text.trim(), match: match.trim(), ...(title.trim() === shown ? {} : { title: title.trim() }), ...(event.kind === 'event' ? { lead_minutes: minutes(lead) } : {}) })
  return h(EditSheet, { t, title: t('planEditRoutine'), ready: Boolean(text.trim()), body, onClose },
    h('p', { className: 'nm-sheet-fine' }, eventWhen(t, { ...event, match: '' })),
    h(NameAndText, { t, title, setTitle, text, setText, max: 4000 }),
    event.kind === 'event' ? h(LeadField, { t, lead, setLead }) : null,
    h(MatchField, { t, match, setMatch }))
}

const minutes = (lead: string) => Math.min(1440, Math.max(0, Math.round(Number(lead) || 0)))

const NameAndText = ({ t, title, setTitle, text, setText, max }: { t: Translate; title: string; setTitle(v: string): void; text: string; setText(v: string): void; max: number }): ReactNode => [
  h('label', { key: 'name' }, t('planName'), h('input', { className: 'nm-field', value: title, maxLength: 80, onChange: (e: FormEvent<HTMLInputElement>) => setTitle(e.currentTarget.value) })),
  h('label', { key: 'text' }, t('planWhat'), h('textarea', { className: 'nm-textarea', rows: 5, maxLength: max, value: text, 'data-modal-autofocus': true, onChange: (e: FormEvent<HTMLTextAreaElement>) => setText(e.currentTarget.value) }))]

const MatchField = ({ t, match, setMatch }: { t: Translate; match: string; setMatch(v: string): void }): ReactNode =>
  h('label', null, t('trMatch'), h('input', { className: 'nm-field', value: match, maxLength: 200, onChange: (e: FormEvent<HTMLInputElement>) => setMatch(e.currentTarget.value) }))

const LeadField = ({ t, lead, setLead }: { t: Translate; lead: string; setLead(v: string): void }): ReactNode =>
  h('label', null, t('trLead'), h('input', { className: 'nm-field', type: 'number', min: 0, max: 1440, value: lead, onChange: (e: FormEvent<HTMLInputElement>) => setLead(e.currentTarget.value) }))

/** A routine at a time, or, with `events` (a server that has them), a new one that waits for something to happen. */
export function RoutineForm({ t, lang, routine, events, onClose }: { t: Translate; lang: string; routine: ServerRoutine | undefined; events?: ServerRooms['triggers']; onClose(): void }): ReactNode {
  const [on, setOn] = useState<'time' | 'event'>('time')
  const [kind, setKind] = useState(() => EVENTS.find(([k]) => events?.available[k])?.[0] ?? 'mail')
  const [match, setMatch] = useState('')
  const [lead, setLead] = useState('30')
  const byEvent = !routine && events !== undefined && on === 'event'
  const missing = byEvent && !events.available[kind]
  // offered while there is none, a paused one included
  const suggest = !routine && events?.available.watch === true && !events.items.some((e) => e.kind === 'watch' && !e.match)
  const [failed, setFailed] = useState('')
  const [adding, setAdding] = useState(false)
  const addWatch = () => {
    setAdding(true)
    change({ op: 'trigger_new', kind: 'watch', text: '', language: navigator.language }).then(onClose).catch((err: unknown) => { setFailed(failureText(t, err)); setAdding(false) })
  }
  const next = routine && !routine.repeat && routine.nextAt ? new Date(routine.nextAt) : undefined
  const two = (n: number) => String(n).padStart(2, '0')
  const [text, setText] = useState(routine?.text ?? '')
  const [title, setTitle] = useState(routine?.title.slice(0, 80) ?? '')
  const [cadence, setCadence] = useState<Cadence>(() => next ? { kind: 'once', day: 'mon', time: `${two(next.getHours())}:${two(next.getMinutes())}` } : readCadence(routine?.repeat || 'daily 09:00'))
  const [date, setDate] = useState(() => { const d = next ?? new Date(); return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}` })
  const body = () => {
    if (byEvent) return { op: 'trigger_new', kind, title: title.trim(), text: text.trim(), match: match.trim(), ...(kind === 'event' ? { lead_minutes: minutes(lead) } : {}), language: navigator.language }
    const repeat = writeCadence(cadence)
    const at = repeat ? '' : new Date(`${date}T${cadence.time}`).toISOString()
    const moved = repeat !== (routine?.repeat ?? '') || (!repeat && at !== next?.toISOString())
    return { op: routine ? 'routine_change' : 'routine_new', ...(routine ? { id: routine.id } : {}), text, title: title.trim(), ...(moved || !routine ? { repeat, ...(at ? { at } : {}) } : {}) }
  }
  return h(EditSheet, { t, title: t(routine ? 'planEditRoutine' : 'planNewRoutine'), ready: Boolean(text.trim() && (byEvent ? !missing : cadence.time && (cadence.kind !== 'once' || date))), body, onClose },
    suggest ? h('div', { role: 'group', 'aria-labelledby': 'nm-routine-suggestion' },
      h('h3', { id: 'nm-routine-suggestion' }, t('trSuggestion', { name: t('trWatchName') })),
      h('p', { className: 'nm-sheet-fine' }, t('trWatchHint')),
      h('button', { type: 'button', className: 'nm-pill nm-pill-ghost nm-pill-sm', disabled: adding, onClick: addWatch }, t('trAddThis')),
      failed ? h('div', { className: 'nm-room-error', role: 'alert' }, failed) : null) : null,
    !routine && events ? h('label', null, t('trWhen'), ' ', h('select', { className: 'nm-field', value: on, onChange: (e: FormEvent<HTMLSelectElement>) => setOn(e.currentTarget.value as 'time' | 'event') },
      h('option', { value: 'time' }, t('trAtTime')), h('option', { value: 'event' }, t('trOnSomething')))) : null,
    h(NameAndText, { t, title, setTitle, text, setText, max: byEvent ? 4000 : 2000 }),
    byEvent ? [
      h('label', { key: 'kind' }, t('trWhat'), ' ', h('select', { className: 'nm-field', value: kind, onChange: (e: FormEvent<HTMLSelectElement>) => setKind(e.currentTarget.value) },
        EVENTS.map(([k, words]) => h('option', { key: k, value: k }, t(words))))),
      missing ? h('p', { key: 'missing', className: 'nm-sheet-fine', role: 'status' }, t('trNeeds')) : null,
      kind === 'event' ? h(LeadField, { key: 'lead', t, lead, setLead }) : null,
      h(MatchField, { key: 'match', t, match, setMatch }),
    ] : [
      h(CadenceFields, { key: 'cadence', t, lang, label: t('planRepeat'), value: cadence, none: 'planOnce', onChange: setCadence }),
      cadence.kind === 'once' ? h('label', { key: 'date' }, t('planDate'), ' ', h('input', { className: 'nm-field', type: 'date', required: true, value: date, onChange: (e: FormEvent<HTMLInputElement>) => setDate(e.currentTarget.value) })) : null,
    ])
}
