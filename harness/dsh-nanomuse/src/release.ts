/** Which Puck this is: nanomuse/version.json, baked in by build.mjs. */
import type { Builds } from './versions.ts'

export interface Release {
  version: string
  build?: number
  /** The nanoMuse this Puck rests on. */
  base?: string
  /** The newest build made for each kind of device. */
  builds?: Builds
}

export const RELEASE: Release = JSON.parse(process.env.PUCK_RELEASE ?? '{"version":"0.0.0"}') as Release

/** `1.1.0+18`, the form for the hub. */
export const RELEASE_ID = RELEASE.build === undefined ? RELEASE.version : `${RELEASE.version}+${RELEASE.build}`
