/** What a link into the app carries behind its `#`: the token that signs a browser in, and the
 *  section to open (`#devices`, `#devices&token=…`). */
import { getToken } from "./api";
import { namedTab } from "./store";

/** Read the address and empty its hash. The token comes first: emptying the hash before it is
 *  kept would lose it, and leaving it there would show it in the address bar and the history. */
export function takeLink(): { token: string; named: ReturnType<typeof namedTab> } {
  const token = getToken();
  const tab = window.location.hash.slice(1);
  // said once: the next reload opens where the app opens, and the same link works again
  if (tab) window.history.replaceState(null, "", window.location.pathname + window.location.search);
  return { token, named: namedTab(tab) };
}
