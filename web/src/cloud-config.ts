import { useEffect, useState } from "react";
import { api } from "./api";
import type { CloudConfig } from "./types";

/** Password policy advertised by the relay; relay versions before this field used eight. */
export function passwordMinLength(config: CloudConfig): number {
  const value = config.password_min_len;
  return typeof value === "number" && Number.isFinite(value) && value > 0 ? Math.floor(value) : 8;
}

/**
 * Where the relay can send a sign-in code (`sign_in`, relay 0.38). One that does not say is
 * offered with an e-mail address only; a number typed anyway still goes to it.
 */
export function signInWays(config: CloudConfig): { email: boolean; phone: boolean } {
  const ways = Array.isArray(config.sign_in) ? config.sign_in : [];
  const phone = ways.includes("phone");
  return { email: !phone || ways.includes("email"), phone };
}

/**
 * The relay's public figures (relay 0.15, `/api/cloud/config`): how an account
 * signs in, the password rule, the code's lifetime. Read once per page load and shared.
 * Empty until it answers, and from an older relay; callers keep their fallbacks.
 */
let cached: CloudConfig | null = null;
let pending: Promise<CloudConfig> | null = null;
export function useCloudConfig(): CloudConfig {
  const [cfg, setCfg] = useState<CloudConfig>(cached ?? {});
  useEffect(() => {
    if (cached) return;
    pending ??= api
      .cloudConfig()
      .then((c) => (cached = c && typeof c === "object" ? c : {}))
      .catch(() => (cached = {}));
    let live = true;
    pending.then((c) => live && setCfg(c));
    return () => {
      live = false;
    };
  }, []);
  return cfg;
}

/**
 * Whether the server one is signed in to offers any model. True until it has answered (and for
 * an older relay that does not list them), so nothing disappears for lack of an answer.
 */
export function useServerOffersModels(signedIn: boolean): boolean {
  const [offers, setOffers] = useState(true);
  useEffect(() => {
    if (!signedIn) return;
    let live = true;
    void api
      .cloudMe()
      .then((me) => live && setOffers(!me.models || me.models.length > 0))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [signedIn]);
  return offers;
}
