/**
 * A page that stayed open over a server update still names the old page files, and those are gone.
 * Loading the page again fetches the new ones; nothing else helps, React keeps the failed import.
 */
const KEY = "nanomuse.reloaded-for-update";
/** Failed again this soon after a reload: the server has a fault, so the error is shown. */
const AGAIN_MS = 60_000;

/** Chromium, Firefox and Safari each word a failed `import()` their own way. */
export function isMissingPage(error: unknown): boolean {
  const message = error instanceof Error ? error.message : "";
  return /dynamically imported module|importing a module script failed|unable to preload css/i.test(message);
}

/** Loads the app again and opens `page` there (App reads the address's `#`). */
function load(page: string): void {
  if (page) window.history.replaceState(null, "", `#${page}`);
  window.location.reload();
}

/** Loads the page again, once; false when that was just tried. */
export function reloadForUpdate(page = "", now = Date.now(), reload = load): boolean {
  try {
    const last = Number(sessionStorage.getItem(KEY) ?? 0);
    if (now - last < AGAIN_MS) return false;
    sessionStorage.setItem(KEY, String(now));
  } catch {
    return false; // without the note it could go round for ever
  }
  reload(page);
  return true;
}
