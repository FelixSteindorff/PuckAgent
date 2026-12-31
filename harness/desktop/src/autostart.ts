/** Start with the computer on Linux: an entry in the freedesktop autostart folder. */
import { lstatSync, mkdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, join } from "node:path";

export interface AutostartEntry {
  /** The file's name without `.desktop`; the icon carries the same one. */
  id: string;
  name: string;
  /** The program, without quotes. */
  exec: string;
  args?: string[];
}

export function autostartFile(id: string, env: NodeJS.ProcessEnv = process.env): string {
  return join(env.XDG_CONFIG_HOME || join(homedir(), ".config"), "autostart", `${id}.desktop`);
}

/** One argument of an `Exec` line: quoted, with the characters the standard names escaped. */
function quoted(arg: string): string {
  return `"${arg.replace(/(["`$\\])/g, "\\\\$1").replace(/%/g, "%%")}"`;
}

export function writeAutostart(on: boolean, entry: AutostartEntry, file = autostartFile(entry.id)): void {
  if (!on) return rmSync(file, { force: true });
  mkdirSync(dirname(file), { recursive: true });
  const exec = [quoted(entry.exec), ...(entry.args ?? [])].join(" ");
  writeFileSync(file, `[Desktop Entry]\nType=Application\nName=${entry.name}\nExec=${exec}\nIcon=${entry.id}\nX-GNOME-Autostart-enabled=true\nTerminal=false\n`);
}

/** Whether the entry is there and the desktop's own settings have not switched it off. */
export function readAutostart(id: string, file = autostartFile(id)): boolean {
  try {
    return !/^(Hidden\s*=\s*true|X-(GNOME|MATE)-Autostart-enabled\s*=\s*false)\s*$/im.test(readFileSync(file, "utf8"));
  } catch {
    return false;
  }
}

/** The path that still starts Puck after an update: through the `current` link where the build scripts made one. */
export function lastingPath(execPath: string): string {
  const dir = dirname(execPath);
  const link = join(dirname(dir), "current");
  try {
    if (lstatSync(link).isSymbolicLink() && realpathSync(link) === realpathSync(dir)) return join(link, basename(execPath));
  } catch {
    /* installed as a package */
  }
  return execPath;
}
