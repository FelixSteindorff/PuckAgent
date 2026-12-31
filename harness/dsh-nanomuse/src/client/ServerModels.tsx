/**
 * The page *Models* of the account's always-on runtime (`models-page/`, the same as in the web
 * app), asked through the relay (`/v1/me/models/page`). Nothing is shown when signed out or
 * without a runtime behind the relay.
 */
import { createElement as h, useEffect, useState, type ReactNode } from 'react'
import { call, errorStyle, failureText, muted, type Translate } from './api.ts'
import { ModelsPage, type Change, type Look, type PageView } from './models-page/page.ts'

const small = { fontSize: 13, lineHeight: 1.5, margin: '4px 0 0', overflowWrap: 'anywhere' }
const LOOK: Look = {
  section: { style: { marginBottom: 24 } },
  heading: { style: { margin: '0 0 4px', fontSize: 16 } },
  row: { style: { marginTop: 14 } },
  rowHeading: { style: { margin: 0, fontSize: 14 } },
  text: { style: small },
  muted: { style: { ...muted, margin: '4px 0 0' } },
  label: { style: { display: 'block', margin: '8px 0 4px' } },
  field: { className: 'nm-field', style: { width: '100%' } },
  button: { className: 'nm-pill nm-pill-ghost nm-pill-sm' },
  primary: { className: 'nm-pill nm-pill-sm' },
  fold: { className: 'nm-pill nm-pill-ghost nm-pill-sm' },
  link: {},
  buttons: { style: { display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 8 } },
  list: { style: { listStyle: 'none', margin: 0, padding: 0 } },
  ask: { className: 'nm-card', style: { marginTop: 10, padding: 12 } },
  status: { style: { ...small, minHeight: 20, fontWeight: 600 } },
}

const ask = (change?: Change): Promise<PageView> => call<PageView>('server-models', change)

export function ServerModels({ t }: { t: Translate }): ReactNode {
  const [on, setOn] = useState(false)
  const [failed, setFailed] = useState('')
  useEffect(() => {
    let alive = true
    ask().then((v) => { if (alive) setOn(v.on) }).catch((err: unknown) => { if (alive) setFailed(failureText(t, err)) })
    return () => { alive = false }
  }, [])
  if (!on) return failed ? h('div', { role: 'alert', style: errorStyle }, failed) : null
  return h('div', { 'data-testid': 'nm-server-models' },
    h(ModelsPage, { lang: t('langTag'), look: LOOK, level: 3, ask, why: (err: unknown) => failureText(t, err) }),
    h('h3', { style: { margin: '0 0 4px', fontSize: 16 } }, t('mlThisComputer')))
}
