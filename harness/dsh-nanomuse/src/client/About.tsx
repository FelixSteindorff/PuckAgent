/**
 * About nanoMuse and the version (C2). The installed line reads
 * "Puck 1.1.0, build 18" and what it rests on; the same source feeds the Electron shell and
 * this bundle (nanomuse/version.json). Below it stand the account's other devices. The host
 * reads the latest release from nanomuse.cn's index (GitHub when the index is out of
 * reach), compares, and the second line says "0.1.x is out" with Update — the
 * installer for this computer — or "Latest 0.1.x — you have it". The host checks once
 * a day by itself; the result puts a dot on ••• and an "Update to 0.1.x" row in the menu.
 */
import { createElement as h, Fragment, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react'
import { pickAsset } from '../desk.ts'
import { call, type Translate } from './api.ts'
import { bridge, openLink } from './bridge.ts'
import { useLive, type UpdateInfo } from './live.ts'
import { openStar } from './AccountPage.tsx'
import { DOCS_URL, ISSUES_URL, REPO_URL } from './panels.ts'
import { RELEASE } from '../release.ts'
import { DeviceVersions, OwnVersionLines, puckLabel } from './PuckVersion.tsx'
import { Sheet } from './ui.tsx'
import { useWindowsUpdates, updatePresentation, requestWindowsUpdate } from './windows-updates.ts'

export const RELEASES_URL = 'https://github.com/FelixSteindorff/PuckAgent/releases'

interface AppInfo {
  version: string
  build?: number
  platform: string
  arch: string
  /** The Linux build runs from an AppImage (shell 1.0.0); absent from older shells. */
  appImage?: boolean
}

let appInfo: AppInfo | undefined
let appInfoAsked = false
const infoListeners = new Set<() => void>()

/** The shell's version, platform and arch; undefined in a plain browser or until the shell answers. */
export function useAppInfo(): AppInfo | undefined {
  return useSyncExternalStore(
    (l) => {
      infoListeners.add(l)
      if (!appInfoAsked) {
        appInfoAsked = true
        void bridge()?.info().then((i) => { appInfo = i; for (const x of infoListeners) x() }).catch(() => undefined)
      }
      return () => infoListeners.delete(l)
    },
    () => appInfo,
    () => appInfo,
  )
}

/** What runs: the shell's number; the bundle's in a browser and under a shell from before 1.1.0. */
export function versionLine(t: Translate, bundle: string, app: AppInfo | undefined): string {
  return puckLabel(t, app?.build === undefined ? { ...RELEASE, version: bundle || RELEASE.version } : { version: app.version, build: app.build })
}

/** The About sheet's open/close, for the ••• menu. */
export const aboutBus: { open?: (() => void) | undefined } = {}

export function useUpdateCheck(): { info: UpdateInfo | null; checking: boolean; check(): void } {
  const live = useLive()
  const [checking, setChecking] = useState(false)
  const [fresh, setFresh] = useState<UpdateInfo | null>(null)
  const check = () => {
    setChecking(true)
    call<UpdateInfo>('update?force=1').then(setFresh).catch(() => undefined).finally(() => setChecking(false))
  }
  return { info: fresh ?? live.update, checking, check }
}

/**
 * The version (C2), two lines that are always there: what is installed
 * ("Puck 1.1.0, build 18"), and what the check found — "Checking…",
 * "Latest release 0.1.35", "0.1.35 is out" with Update, or "Could not check — Check
 * now". A check runs when the rows appear and nothing is known yet.
 */
let autoChecked = false

export function UpdateRow({ t, bundle }: { t: Translate; bundle: string }): ReactNode {
  const app = useAppInfo()
  const desktop = useWindowsUpdates()
  const { info, checking, check } = useUpdateCheck()
  const asset = info && app ? pickAsset(info.assets, app.platform, app.arch, app.appImage === true) : undefined
  // nothing known yet (the host's daily check has not run): one check per window, on sight
  useEffect(() => { if (desktop === null && !info && !checking && !autoChecked) { autoChecked = true; check() } }, [info === null, desktop === null])
  const installed = versionLine(t, bundle, app)
  let found: ReactNode
  let action: ReactNode = null
  if (desktop) {
    const view = updatePresentation(desktop, t)
    found = view.status
    action = h('button', { type: 'button', className: 'nm-ob-link nm-inline', disabled: view.busy, onClick: () => requestWindowsUpdate('check') }, t('vrCheckNow'))
  } else if (desktop === undefined || checking || !info) {
    found = t('vrChecking')
  } else if (info.source === 'none') {
    found = h(Fragment, null, t('vrFailed'), ' · ', h('button', { type: 'button', className: 'nm-ob-link nm-inline', onClick: check }, t('vrCheckNow')))
  } else if (info.newer) {
    found = t('vrOut', { version: info.latest })
    action = h('button', { type: 'button', className: 'nm-pill nm-pill-sm', onClick: () => openLink(asset?.url ?? info.page) }, t('vrUpdate'))
  } else {
    found = t('vrPublished', { version: info.latest })
  }
  return h('div', { className: 'nm-row nm-version-row' },
    h('div', { className: 'nm-row-main' },
      h('span', { className: 'nm-row-title' }, t('vrTitle')),
      h('span', { className: 'nm-row-sub nm-version-line' }, installed),
      h(OwnVersionLines, { t }),
      h('span', { className: 'nm-row-sub nm-version-line' }, found)),
    action)
}

/** Settings alone offers the saved switch; actions stay in the corner menu. */
export function AutomaticUpdateRow({ t }: { t: Translate }): ReactNode {
  const desktop = useWindowsUpdates()
  const [failed, setFailed] = useState(false)
  const updates = bridge()?.updates
  if (!desktop || desktop.autoDownload === undefined || !updates?.setAutoDownload) return null
  return h('div', { className: 'nm-row' },
    h('div', { className: 'nm-row-main' },
      h('span', { className: 'nm-row-title' }, t('wuAutomatic')),
      h('span', { className: 'nm-row-sub nm-wrap', role: failed ? 'alert' : undefined }, t(failed ? 'wuSettingFailed' : 'wuAutomaticDetail'))),
    h('button', { type: 'button', role: 'switch', className: 'nm-switch', 'aria-label': t('wuAutomatic'), 'aria-checked': desktop.autoDownload,
      onClick: () => { setFailed(false); void updates.setAutoDownload!(!desktop.autoDownload).catch(() => setFailed(true)) } }))
}

export function makeAboutSheet(t: Translate, bundle: string) {
  return function AboutSheet(): ReactNode {
    const [open, setOpen] = useState(false)
    useEffect(() => {
      aboutBus.open = () => setOpen(true)
      return () => { aboutBus.open = undefined }
    }, [])
    if (!open) return null
    return h(Sheet, { title: t('aboutTitle'), onClose: () => setOpen(false), closeLabel: t('close') },
      h('p', { className: 'nm-fine' }, t('abLead')),
      h('div', { className: 'nm-card' },
        h(UpdateRow, { t, bundle }),
        h('div', { className: 'nm-row' },
          h('div', { className: 'nm-row-main' },
            h('span', { className: 'nm-row-title' }, t('legalLicense')),
            h('span', { className: 'nm-row-sub nm-wrap' }, t('legalLicenseText'))))),
      h(DeviceVersions, { t }),
      h('div', { className: 'nm-card' },
        // going to GitHub from here counts as the star being done: the asks stop (C1)
        link(t('gnStar'), REPO_URL, () => openStar(REPO_URL)),
        link(t('abReleases'), RELEASES_URL),
        link(t('abDocs'), DOCS_URL),
        link(t('abIssues'), ISSUES_URL)))
  }
}

function link(label: string, url: string, onClick: () => void = () => openLink(url)): ReactNode {
  return h('button', { type: 'button', className: 'nm-row nm-row-button', onClick },
    h('div', { className: 'nm-row-main' }, h('span', { className: 'nm-row-title' }, label), h('span', { className: 'nm-row-sub' }, url.replace(/^https:\/\//, ''))))
}
