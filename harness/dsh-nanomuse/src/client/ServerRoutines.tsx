/**
 * The routines on the account's server, in one list: what runs at a time and what runs when
 * something happens. Each row says when; all have the same actions.
 */
import { createElement as h, useState, type ReactNode } from 'react'
import { inOrder, type ServerRooms, type ServerTrigger } from '../server-rooms.ts'
import type { ServerPlan, ServerRoutine } from '../server-plan.ts'
import type { Translate } from './api.ts'
import { cadenceWords, change, EventForm, eventName, eventWhen, RoutineForm, when } from './ServerPlan.tsx'
import { Row, useChange } from './ServerRooms.tsx'

type Entry = ServerRoutine | ServerTrigger
const isEvent = (entry: Entry): entry is ServerTrigger => 'kind' in entry && 'match' in entry

export function RoutineList({ t, plan, rooms, lang }: { t: Translate; plan: ServerPlan; rooms: ServerRooms; lang: string }): ReactNode {
  const { busy, run, top, status } = useChange(t)
  const [editing, setEditing] = useState<Entry | 'new'>()
  const events = rooms.triggers
  // what comes once is in the overview, under *Planned or waiting*
  const list: Entry[] = inOrder(plan.routines.filter((r) => r.repeat), events.items)
  const close = () => setEditing(undefined)

  const row = (entry: Entry) => {
    const event = isEvent(entry)
    const title = event ? eventName(t, entry) : entry.title
    const ops = event ? 'trigger' : 'routine'
    const facts = [entry.paused ? t('serverPlanPaused') : '', ...(event ? [eventWhen(t, entry)] : [cadenceWords(t, entry.repeat, lang), entry.paused ? '' : when(entry.nextAt, lang)])].filter(Boolean)
    return h('li', { key: entry.id }, h(Row, { id: `nm-routine-${entry.id}`, title, facts, busy, actions: [
      { label: t('planEdit'), onClick: () => setEditing(entry) },
      ...(entry.paused ? [] : [{ label: t('srRunNow'), onClick: () => void run(() => change({ op: `${ops}_run`, id: entry.id }), t('srStarted')) }]),
      { label: t(entry.paused ? 'planResume' : 'planPause'), onClick: () => void run(() => change({ op: `${ops}_change`, id: entry.id, paused: !entry.paused }), t(entry.paused ? 'trResumed' : 'serverPlanPaused')) },
      { label: t('srDelete'), onClick: () => { if (window.confirm(t('planEndConfirm'))) void run(() => change({ op: `${ops}_delete`, id: entry.id }), t('srDeleted')) } },
    ] }))
  }
  return h('section', { 'aria-labelledby': 'nm-routines' },
    h('h2', { id: 'nm-routines', className: 'nm-room-h2' }, t('tasksRoutines')),
    h('p', { className: 'nm-sheet-fine' }, t('trOnce')),
    h('div', { ref: top, tabIndex: -1, className: 'nm-sr-list' }, status,
      plan.writable ? h('button', { type: 'button', className: 'nm-pill nm-pill-ghost nm-pill-sm', onClick: () => setEditing('new') }, t('planNewRoutine')) : null,
      list.length === 0 ? h('p', { className: 'nm-sheet-fine' }, t('trNone')) : null,
      h('ul', { className: 'nm-sr-rows' }, list.map(row))),
    editing === 'new' ? h(RoutineForm, { t, lang, routine: undefined, events, onClose: close })
      : editing && isEvent(editing) ? h(EventForm, { key: editing.id, t, event: editing, onClose: close })
        : editing ? h(RoutineForm, { key: editing.id, t, lang, routine: editing, onClose: close }) : null)
}
