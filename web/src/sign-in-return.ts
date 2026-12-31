/**
 * Where the server sends a browser that a service sent back, when the sign-in began in the desktop
 * app's window (nanomuse/server/handover.py): `#sign-in-code=…` or `#sign-in-failed=…`. It is in the
 * fragment, so it reaches no server and no log. Anybody can write such an address, so only eight
 * digits and the known words count.
 */
export type SignInBack = { code: string } | { failed: string };

const OTHER = "The sign-in did not work. Please try again.";
const WHY = new Map([
  ["cancelled", "The sign-in was cancelled at the service. Nothing was connected."],
  ["expired", "The sign-in took too long or was already used. Please start it again."],
]);

export function signInReturn(hash: string): SignInBack | null {
  const [, what, value = ""] = /^#sign-in-(code|failed)=(.*)$/.exec(hash) ?? [];
  if (what === "code" && /^\d{8}$/.test(value)) return { code: value };
  if (what) return { failed: WHY.get(value) ?? OTHER };
  return null;
}
