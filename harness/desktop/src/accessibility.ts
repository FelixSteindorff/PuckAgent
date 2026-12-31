/**
 * The tree a screen reader reads. On Linux Electron leaves the window empty for Orca unless
 * Chromium is told before the start to build it: `app.setAccessibilitySupportEnabled` comes too
 * late for a page that is loading. The start script sets the switch, but the entry in the
 * autostart folder, the .deb's launcher and the AppImage start the program itself, so the
 * program sets it. macOS and Windows tell Chromium on their own that a screen reader runs.
 */
export const ACCESSIBILITY_SWITCH = "force-renderer-accessibility";

/** The part of Electron's `app.commandLine` this needs. */
export interface CommandLine {
  hasSwitch(name: string): boolean;
  appendSwitch(name: string): void;
}

/** Call before the app is ready. */
export function readableWindow(commandLine: CommandLine, platform: NodeJS.Platform = process.platform): void {
  if (platform === "linux" && !commandLine.hasSwitch(ACCESSIBILITY_SWITCH)) commandLine.appendSwitch(ACCESSIBILITY_SWITCH);
}
