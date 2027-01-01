/**
 * The Puck that is installed against the one that runs. On Linux an update never stops the running
 * app: a package replaces its files, `release/linux-preview.sh` puts the new build into a folder of its
 * own and turns the `current` link to it. The app stays in the tray, so without this somebody works
 * for days with the old one and believes it is the new one.
 */
import { lstatSync, readFileSync, realpathSync } from "node:fs";
import { basename, dirname, join } from "node:path";

export interface Release {
  version: string;
  build?: number;
  base?: string;
  /** Tells two builds with the same number apart: the commit of a preview (release/linux-preview.sh). */
  mark?: string;
}

export interface Installed extends Release {
  /** What to start for it. */
  exec: string;
}

/** What `resources/version.json` says; undefined when it is missing (before 1.1.0) or being replaced. */
export function readRelease(resources: string): Release | undefined {
  try {
    const v = JSON.parse(readFileSync(join(resources, "version.json"), "utf8")) as Partial<Release>;
    if (typeof v.version !== "string" || !v.version) return undefined;
    return {
      version: v.version,
      ...(typeof v.build === "number" ? { build: v.build } : {}),
      ...(typeof v.base === "string" ? { base: v.base } : {}),
      ...(typeof v.mark === "string" && /^[0-9A-Za-z.-]+$/.test(v.mark) ? { mark: v.mark } : {}),
    };
  } catch {
    return undefined;
  }
}

/** `1.1.0+18`, the form for programs: folder names, the hub, a second start of the app. */
export function releaseId(r: Release): string {
  const parts = [r.build, r.mark].filter((part) => part !== undefined);
  return parts.length ? `${r.version}+${parts.join(".")}` : r.version;
}

/** `1.1.0, Build 18`, the form for people; "build" is the same word in every language of the app. */
export function releaseLabel(r: Release): string {
  const label = r.build === undefined ? r.version : `${r.version}, Build ${r.build}`;
  return r.mark ? `${label} (${r.mark})` : label;
}

/** The other Puck that is installed while `running` is still open, or undefined. */
export function otherInstalled(running: Release, execPath: string): Installed | undefined {
  const dir = dirname(execPath);
  let target = dir;
  const link = join(dirname(dir), "current");
  try {
    if (lstatSync(link).isSymbolicLink()) target = realpathSync(link);
  } catch {
    /* installed as a package: its files are replaced where they are */
  }
  const exec = join(target, basename(execPath));
  const found = readRelease(join(target, "resources"));
  if (found) return releaseId(found) === releaseId(running) ? undefined : { ...found, exec };
  // one from before 1.1.0 has no version.json: its folder has the number
  const named = /^\d+\.\d+\.\d+/.exec(basename(target));
  return target !== dir && named ? { version: named[0], exec } : undefined;
}
