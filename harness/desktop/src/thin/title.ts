/** What the app is called wherever a person reads it. Its files, folders and ids say `puck-app` or `puck-preview` (identity.ts). */
export const APP_NAME = "Puck";

/** Every window says whose it is, once: a title that names Puck already stays as it is. */
export function windowTitle(page: string): string {
  const title = page.trim();
  if (!title) return APP_NAME;
  return /(^|[^\p{L}\p{N}])Puck($|[^\p{L}\p{N}])/u.test(title) ? title : `${title} · ${APP_NAME}`;
}
