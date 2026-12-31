/**
 * Which Puck a device runs, and whether there is a newer build for it. Every device tells the hub
 * its version as `1.1.0+18` (the desktop app with its own name in front); before 1.1.0 it had no
 * build number. `builds` is the newest build made for each kind of device (nanomuse/version.json):
 * a delivery may leave one out, and then nobody is told to look for a build that does not exist.
 *
 * web/src/versions.ts and harness/dsh-nanomuse/src/versions.ts are the same file.
 */
export type Platform = 'server' | 'linux' | 'ios'
export type Builds = Partial<Record<Platform, number>>

export interface VersionedDevice {
  kind: string
  os?: string
  version?: string
  actions?: readonly string[]
}

export interface Running {
  version: string
  /** Absent before 1.1.0. */
  build?: number
}

/** The first version that was counted with builds. */
const COUNTED: readonly number[] = [1, 1, 0]

/** `dsh-nanomuse 1.1.0+18` → 1.1.0 and 18; undefined when there is no number in it. */
export function running(text: string | undefined): Running | undefined {
  const m = /(?:^|\s)v?(\d+\.\d+\.\d+)(?:\+(\d+))?(?![\w.+-])/.exec(text ?? '')
  if (!m?.[1]) return undefined
  return m[2] ? { version: m[1], build: Number(m[2]) } : { version: m[1] }
}

/** The kind of device a delivery is made for; undefined for the ones Puck only builds from source. */
export function platformOf(d: VersionedDevice): Platform | undefined {
  const os = (d.os ?? '').toLowerCase()
  if (d.kind === 'phone') return os.startsWith('ios') || os.startsWith('ipados') ? 'ios' : undefined
  if (d.kind !== 'computer') return undefined
  if ((d.version ?? '').startsWith('dsh-nanomuse ')) return os.startsWith('linux') ? 'linux' : undefined
  // the runtime by itself answers the account's chats: that is the server
  return d.actions?.includes('chat.send') ? 'server' : undefined
}

/** The newer build there is for this device, or undefined: up to date, or nothing to compare. */
export function newerBuild(d: VersionedDevice, builds: Builds | undefined): number | undefined {
  const platform = platformOf(d)
  const newest = platform && builds?.[platform]
  const now = running(d.version)
  if (!newest || !now) return undefined
  if (now.build !== undefined) return now.build < newest ? newest : undefined
  const parts = now.version.split('.').map(Number)
  for (let i = 0; i < COUNTED.length; i++) {
    const d = (parts[i] ?? 0) - (COUNTED[i] ?? 0)
    if (d !== 0) return d < 0 ? newest : undefined
  }
  return undefined
}

/** The newest build of each kind that either side knows of: the older of two devices knows less. */
export function newestOf(a: Builds | undefined, b: Builds | undefined): Builds {
  const out: Builds = { ...a }
  for (const [k, n] of Object.entries(b ?? {}) as [Platform, number][]) {
    if (typeof n === 'number' && n > (out[k] ?? 0)) out[k] = n
  }
  return out
}
