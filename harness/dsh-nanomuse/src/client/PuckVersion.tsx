/**
 * Which Puck runs where, in plain sentences: this computer, the account's other devices, and the
 * case that a newer Puck is installed here while the old one is still running (the shell notices
 * it, harness/desktop/src/installed.ts).
 */
import { createElement as h, useEffect, useState, type ReactNode } from 'react'
import { RELEASE } from '../release.ts'
import { newerBuild, platformOf, running, type Builds, type Running } from '../versions.ts'
import { call, type Translate } from './api.ts'
import { bridge } from './bridge.ts'
import { useLive, type LiveDevice } from './live.ts'
import { RelaunchButton } from './RelaunchButton.tsx'

/** "Puck 1.1.0, build 18"; before 1.1.0 there was no build number. */
export function puckLabel(t: Translate, r: Running): string {
  return r.build === undefined ? `Puck ${r.version}` : t('pvLabel', { version: r.version, build: r.build })
}

/** What a device runs, in words; what it sent when there is no number in it. */
export function deviceVersion(t: Translate, d: Pick<LiveDevice, 'version'>): string {
  const now = running(d.version)
  return now ? puckLabel(t, now) : d.version
}

/** The sentence for a device whose Puck is older than the newest build for it; '' otherwise. */
export function outdatedText(t: Translate, d: LiveDevice, builds: Builds | undefined): string {
  const build = newerBuild(d, builds)
  const now = running(d.version)
  if (!build || !now) return ''
  const platform = platformOf(d)
  const todo = platform === 'linux' ? t('pvDoLinux') : platform === 'ios' ? t('pvDoIos') : t('pvDoServer')
  return `${t(d.online ? 'pvOld' : 'pvOldOffline', { name: d.name, now: puckLabel(t, now), build })} ${todo}`
}

/** The newest build per kind of device: what this app knows, and what the account's server knows. */
export function useBuilds(): Builds | undefined {
  const live = useLive()
  const [builds, setBuilds] = useState<Builds | undefined>(RELEASE.builds)
  useEffect(() => {
    let on = true
    call<{ builds?: Builds }>('versions').then((r) => { if (on && r.builds) setBuilds(r.builds) }).catch(() => undefined)
    return () => { on = false }
  }, [live.hub.connected])
  return builds
}

/** The other Puck that is installed here while this one runs; undefined in a browser and in an older shell. */
function useInstalled(): Running | undefined {
  const [installed, setInstalled] = useState<Running | undefined>()
  useEffect(() => {
    const b = bridge()
    let on = true
    void b?.info().then((i) => { if (on && i.installed) setInstalled(i.installed) }).catch(() => undefined)
    const off = b?.onInstalled?.((i) => setInstalled(i ?? undefined))
    return () => { on = false; off?.() }
  }, [])
  return installed
}

const installedText = (t: Translate, next: Running): string => t('pvInstalled', { next: puckLabel(t, next), now: puckLabel(t, RELEASE) })
const restart = (): Promise<boolean | void> => bridge()?.relaunchInstalled?.() ?? Promise.resolve(false)

/** Over the conversation, once per version; *Later* leaves it to Settings, About. */
export function InstalledNotice({ t }: { t: Translate }): ReactNode {
  const installed = useInstalled()
  const [later, setLater] = useState('')
  const id = installed ? `${installed.version}+${installed.build ?? ''}` : ''
  if (!installed || later === id) return null
  return h('div', { className: 'nm-hc-black-notice', role: 'alert', style: { pointerEvents: 'auto' } },
    h('div', { className: 'nm-hc-black-text' }, h('strong', null, t('pvRestartTitle')), h('span', { className: 'nm-wrap' }, installedText(t, installed))),
    h('div', { className: 'nm-hc-actions' },
      h(RelaunchButton, { t, relaunch: restart, label: t('pvRestart') }),
      h('button', { type: 'button', className: 'nm-pill nm-pill-ghost nm-pill-sm', onClick: () => setLater(id) }, t('pmBlackLater'))))
}

/** What this computer runs, below the version line: what it rests on, and what keeps it from being the newest. */
export function OwnVersionLines({ t }: { t: Translate }): ReactNode {
  const installed = useInstalled()
  const live = useLive()
  const builds = useBuilds()
  const self = live.hub.devices.find((d) => d.id === live.hub.deviceId)
  const newest = self && newerBuild(self, builds)
  return [
    RELEASE.base ? h('span', { key: 'base', className: 'nm-row-sub nm-version-line' }, t('pvBase', { base: RELEASE.base })) : null,
    installed
      ? h('span', { key: 'installed', className: 'nm-row-title nm-wrap' }, installedText(t, installed), ' ', h(RelaunchButton, { t, relaunch: restart, label: t('pvRestart') }))
      : newest ? h('span', { key: 'newest', className: 'nm-row-title nm-wrap' }, t('pvSelfOld', { build: newest })) : null,
  ]
}

/** The versions of the account's other devices. */
export function DeviceVersions({ t }: { t: Translate }): ReactNode {
  const live = useLive()
  const builds = useBuilds()
  const others = live.hub.devices.filter((d) => d.id !== live.hub.deviceId && d.kind !== 'web' && running(d.version))
  if (others.length === 0) return null
  return h('div', { className: 'nm-card', role: 'group', 'aria-label': t('pvDevices') },
    h('div', { className: 'nm-row' }, h('div', { className: 'nm-row-main' },
      h('span', { className: 'nm-row-title' }, t('pvDevices')),
      others.map((d) => {
        const old = outdatedText(t, d, builds)
        return h('div', { key: d.id, className: `${old ? 'nm-row-title' : 'nm-row-sub'} nm-wrap` }, old || `${d.name}: ${deviceVersion(t, d)}`)
      }))))
}
