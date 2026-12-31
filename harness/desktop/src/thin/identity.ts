/**
 * Which of the two packaged forms of this app runs: the one of a release (`puck-app`,
 * electron-builder.release.yml) or the preview somebody builds from the repository
 * (`puck-preview`, electron-builder.thin.yml). Each has its own command, menu entry, autostart
 * entry and settings folder, so that installing one never changes the other.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

export const APP_IDS = ["puck-app", "puck-preview"] as const;
export type AppId = (typeof APP_IDS)[number];

/** The name electron-builder wrote into the packaged package.json; the repository's own counts as the preview. */
export function readAppId(root: string): AppId {
  try {
    const { name } = JSON.parse(readFileSync(join(root, "package.json"), "utf8")) as { name?: unknown };
    return APP_IDS.find((id) => id === name) ?? "puck-preview";
  } catch {
    return "puck-preview";
  }
}

/** `PUCK_APP_HOME` for `puck-app`: a variable set for one of them does not reach the other. */
export function envName(id: AppId, what: "HOME" | "TOKEN"): string {
  return `${id.toUpperCase().replaceAll("-", "_")}_${what}`;
}
