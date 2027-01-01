/** Whether the desktop app of before 1.2.0 still runs for this user: both would want the same key. */
import { readdirSync, readlinkSync } from "node:fs";
import { basename, join } from "node:path";

const NAME = "nanomuse-desktop";

export function oldAppRuns(proc = "/proc", self = process.pid): boolean {
  let pids: string[];
  try {
    pids = readdirSync(proc).filter((name) => /^\d+$/.test(name) && Number(name) !== self);
  } catch {
    return false;
  }
  return pids.some((pid) => {
    try {
      // an update may have replaced the file under the running program
      return basename(readlinkSync(join(proc, pid, "exe")).replace(/ \(deleted\)$/, "")) === NAME;
    } catch {
      return false; // another user's, or gone meanwhile
    }
  });
}
