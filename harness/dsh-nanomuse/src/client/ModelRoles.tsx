/**
 * *Models for all devices*: one model for the chat, one for what runs in the background, kept by
 * the account's always-on runtime (`/v1/me/models/roles` on the relay). Native selects, so a
 * screen reader reads and changes them like any other.
 */
import { createElement as h, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { call, errorStyle, failureText, muted, type Translate } from './api.ts'

type Role = 'chat' | 'background'
export interface ModelRolesView {
  on: boolean
  roles: Record<Role, { source: string; model: string; provider: string; failed: string }>
  standin: { model: string; name: string }
  choices: { source: string; label: string; models: string[] }[]
}

/** On a closed select every arrow key is a change: the choice is saved once it rests. */
const REST_MS = 900

const at = (source: string, model: string): string => (source ? `${source}\n${model}` : '')

export function ModelRoles({ t }: { t: Translate }): ReactNode {
  const [view, setView] = useState<ModelRolesView | undefined>()
  const [draft, setDraft] = useState<Partial<Record<Role, string | undefined>>>({})
  const waiting = useRef(new Map<Role, { timer: ReturnType<typeof setTimeout>; save(): void }>())
  const [said, setSaid] = useState('')
  const [failed, setFailed] = useState('')
  useEffect(() => {
    let alive = true
    call<ModelRolesView>('model-roles').then((v) => { if (alive) setView(v) }).catch((err: unknown) => { if (alive) setFailed(failureText(t, err)) })
    return () => { alive = false }
  }, [])
  // leaving the page saves what was still resting
  useEffect(() => {
    const rows = waiting.current
    return () => { for (const row of [...rows.values()]) { clearTimeout(row.timer); row.save() } }
  }, [])
  if (!view?.on) return failed ? h('div', { style: errorStyle }, `${t('mrTitle')}: ${failed}`) : null
  const save = (role: Role, value: string) => {
    const [source = '', model = ''] = value.split('\n')
    call<ModelRolesView>('model-roles', { role, source, model })
      .then((next) => { setView(next); setSaid(t('mrSaved')) })
      .catch((err: unknown) => setFailed(failureText(t, err)))
      // a newer pick made meanwhile stays on screen
      .finally(() => setDraft((d) => (d[role] === value ? { ...d, [role]: undefined } : d)))
  }
  const pick = (role: Role, value: string) => {
    setSaid('')
    setFailed('')
    setDraft((d) => ({ ...d, [role]: value }))
    clearTimeout(waiting.current.get(role)?.timer)
    const run = () => { waiting.current.delete(role); save(role, value) }
    waiting.current.set(role, { timer: setTimeout(run, REST_MS), save: run })
  }
  const field = (role: Role, label: string): ReactNode => {
    const now = view.roles[role]
    const id = `nm-role-${role}`
    return h('div', { key: role, style: { marginTop: 10 } },
      h('label', { htmlFor: id, style: { display: 'block', marginBottom: 4 } }, label),
      h('select', { id, className: 'nm-field', 'data-testid': id, ...(now.failed ? { 'aria-describedby': `${id}-why` } : {}),
        value: draft[role] ?? at(now.source, now.model), onChange: (e: FormEvent<HTMLSelectElement>) => pick(role, e.currentTarget.value) },
        h('option', { value: '' }, t('mrStandIn', { model: view.standin.name })),
        now.source === 'other' ? h('option', { value: at('other', now.model) }, `${now.provider}: ${now.model}`) : null,
        view.choices.map((c) => h('optgroup', { key: c.source, label: c.label },
          c.models.map((m) => h('option', { key: m, value: at(c.source, m) }, `${m} (${c.label})`))))),
      now.failed ? h('div', { id: `${id}-why`, style: muted }, t('mrFailed', { model: now.model, other: view.standin.name, reason: now.failed })) : null)
  }
  return h('section', { 'aria-labelledby': 'nm-roles-title', 'data-testid': 'nm-model-roles', style: { marginBottom: 18 } },
    h('h3', { id: 'nm-roles-title', style: { margin: '0 0 4px', fontSize: 15 } }, t('mrTitle')),
    h('div', { style: muted }, t('mrWhy')),
    field('chat', t('mlChat')),
    field('background', t('mrBackground')),
    h('div', { role: 'status', style: muted }, said),
    failed ? h('div', { role: 'alert', style: errorStyle }, failed) : null)
}
