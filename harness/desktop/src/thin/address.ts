/**
 * The address of a person's Puck server: what they type or paste, and whether a Puck answers there.
 * Nothing here touches Electron; the request is handed in, so the tests run without a window.
 */
import { isIP } from "node:net";

export type AddressError = "empty" | "invalid" | "credentials" | "insecure";

export interface Address {
  /** Scheme, host and port, and nothing else of what was typed. */
  origin: string;
  /** The access token of a sign-in link. Handed to the page once, never kept or logged by the app. */
  token?: string;
  /** Plain http to another computer: the token travels readable, so the person is asked first. */
  unprotected: boolean;
}

function ipv4Private(host: string): boolean {
  const [a = 0, b = 0] = host.split(".").map(Number);
  return a === 10 || a === 127 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 169 && b === 254) || (a === 100 && b >= 64 && b <= 127);
}

/** This computer itself. `host` as `URL.hostname` gives it. */
export function isThisComputer(host: string): boolean {
  return host === "localhost" || host.endsWith(".localhost") || host === "[::1]" || (isIP(host) === 4 && host.startsWith("127."));
}

/** A home network, a VPN or this computer: the only places plain http is accepted for. */
export function isPrivateHost(host: string): boolean {
  if (isThisComputer(host)) return true;
  if (isIP(host) === 4) return ipv4Private(host);
  if (host.startsWith("[")) {
    // fc00::/7 (unique local) and fe80::/10 (link local); an IPv4 address inside IPv6 is not taken
    return /^\[(f[cd][0-9a-f]{2}|fe[89ab][0-9a-f]):/.test(host);
  }
  return !host.includes(".") || /\.(local|lan|internal|home\.arpa)$/.test(host);
}

/** The token as the web app reads it: `#token=…`, or `?token=…` from older links. */
function tokenOf(url: URL): string | undefined {
  const part = url.hash.replace(/^#/, "").split("&").find((p) => p.startsWith("token="));
  if (part) {
    try {
      return decodeURIComponent(part.slice("token=".length)) || undefined;
    } catch {
      return undefined;
    }
  }
  return url.searchParams.get("token") || undefined;
}

/** Reads a sign-in link, a full address, or a bare name or number with or without a port. */
export function parseAddress(input: string): Address | { error: AddressError } {
  const text = input.trim();
  if (!text) return { error: "empty" };
  if (/\s/.test(text)) return { error: "invalid" };
  const scheme = /^([a-z][a-z0-9+.-]*):\/\//i.exec(text)?.[1]?.toLowerCase();
  if (scheme && scheme !== "http" && scheme !== "https") return { error: "invalid" };
  let url: URL;
  try {
    url = new URL(scheme ? text : `https://${text}`);
    // without a scheme: the home network speaks http there, everything else https
    if (!scheme && isPrivateHost(url.hostname)) url = new URL(`http://${text}`);
  } catch {
    return { error: "invalid" };
  }
  if (url.username || url.password) return { error: "credentials" };
  if (!url.hostname) return { error: "invalid" };
  if (url.protocol === "http:" && !isPrivateHost(url.hostname)) return { error: "insecure" };
  const token = tokenOf(url);
  return { origin: url.origin, ...(token ? { token } : {}), unprotected: url.protocol === "http:" && !isThisComputer(url.hostname) };
}

/** An origin the app stored earlier, or undefined when the file says anything else. */
export function storedOrigin(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  const parsed = parseAddress(value);
  return "origin" in parsed && parsed.origin === value ? value : undefined;
}

/**
 * A home network's plain http address, or undefined. A browser gives a page the microphone only
 * over a protected line. This app is made for one server, whose address the person typed and was
 * told about, so Chromium may count exactly this one as protected; every other address stays as it is.
 */
export function plainHome(origin: string | undefined): string | undefined {
  if (!origin?.startsWith("http://")) return undefined;
  const parsed = parseAddress(origin);
  return "origin" in parsed && parsed.unprotected && parsed.origin === origin ? origin : undefined;
}

/** What to load first: the origin, with the token in the part of the address no server sees. */
export function firstUrl(origin: string, token?: string): string {
  return token ? `${origin}/#token=${encodeURIComponent(token)}` : `${origin}/`;
}

export type Problem = "unreachable" | "certificate" | "redirect" | "server" | "not_puck";

/** Chromium's network errors by number (net/base/net_error_list.h). */
export function problemOf(code: number): Problem {
  if (code <= -200 && code > -300) return "certificate";
  return "unreachable";
}

/** The same from the text of an error, `net::ERR_CERT_AUTHORITY_INVALID`. */
export function problemOfText(text: string): Problem {
  return /ERR_(CERT|SSL)_/.test(text) ? "certificate" : "unreachable";
}

export type Answer = { status: number; body: string } | { redirect: string } | { failed: string };
export type Ask = (url: string) => Promise<Answer>;

/** Whether a Puck answers at `origin`; undefined when it does. */
export async function checkServer(origin: string, ask: Ask): Promise<Problem | undefined> {
  const answer = await ask(`${origin}/api/health`);
  if ("failed" in answer) return problemOfText(answer.failed);
  if ("redirect" in answer) return "redirect";
  if (answer.status >= 500) return "server";
  try {
    const said = JSON.parse(answer.body) as { ok?: unknown; version?: unknown } | null;
    if (answer.status === 200 && said?.ok === true && typeof said.version === "string") return undefined;
  } catch {
    /* some other page */
  }
  return "not_puck";
}

/** How long to wait before asking again by itself: 2, 4, 8, 16, then every 30 seconds. */
export function retryDelay(attempt: number): number {
  return Math.min(30_000, 2_000 * 2 ** Math.min(attempt, 10));
}
