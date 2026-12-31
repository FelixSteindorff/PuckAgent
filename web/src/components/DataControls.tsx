import { Download, Loader2, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import { useStore } from "../store";
import type { CloudMe, SyncState } from "../types";
import { cx } from "../util";
import { MuseCaption, MuseCard, MuseDivider, MuseRow, MuseSwitchRow } from "./MuseList";

/** The policy the apps link when the relay has not said where its own is. */
export const PRIVACY_URL = "https://github.com/FelixSteindorff/PuckAgent/blob/main/docs/privacy.md";

/**
 * Settings → Data controls: what goes between the person's devices, what the server keeps of
 * this account beside that, with one delete for it, and the download of everything here.
 * Nothing is collected to train models, so there is no switch for it.
 */
export function DataControls({ me: given, onChanged, flush = false }: { me?: CloudMe | null; onChanged?: () => void; /** the parent already pads 16px: pull the cards out to its edge */ flush?: boolean }) {
  const t = useT();
  const { state, toast } = useStore();
  const signedIn = !!state.hub?.account.signed_in;
  const [loaded, setLoaded] = useState<CloudMe | null>(null);
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState(false);
  const me = given ?? loaded;

  const load = async () => {
    if (!signedIn || given) return;
    try {
      setLoaded(await api.cloudMe());
    } catch {
      /* offline: the card stays away */
    }
  };
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signedIn, given]);

  const kept = me?.contribute;
  const held = signedIn && ((kept?.samples ?? 0) > 0 || (kept?.record?.turns ?? 0) > 0 || !!kept?.on);
  const privacy = kept?.privacy_url || PRIVACY_URL;

  const wipe = async () => {
    if (!window.confirm(t("Your saved records will be removed from the server. This cannot be undone."))) return;
    setBusy(true);
    try {
      await api.cloudDeleteSamples();
      toast(t("Saved records deleted."));
      if (given) onChanged?.();
      else await load();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  /** *Download your agent data* (parity note 37): the runtime answers with the zip. */
  const download = async () => {
    setExporting(true);
    try {
      const { blob, name } = await api.exportData();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = name;
      link.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className={cx(flush && "-mx-4")}>
      <SyncControls signedIn={signedIn} />
      <MuseCaption>
        {t("Puck does not collect your chats to train models.")}{" "}
        <a href={privacy} target="_blank" rel="noopener noreferrer" className="text-accent underline-offset-2 hover:underline">
          {t("Privacy policy")}
        </a>
      </MuseCaption>
      {held && (
        <MuseCard className="mt-3">
          <MuseRow icon={busy ? <Loader2 size={22} className="animate-spin" /> : <Trash2 size={22} />} label={t("Delete saved records")} onClick={() => void wipe()} chevron={false} />
          <MuseDivider inset={16} />
          <MuseCaption className="px-4 pb-2.5 pt-2">{t("Removes the copies of your turns this server keeps beside the synced chats. The chats stay.")}</MuseCaption>
        </MuseCard>
      )}
      <MuseCard className="mt-3">
        <MuseRow icon={exporting ? <Loader2 size={22} className="animate-spin" /> : <Download size={22} />} label={t("Download your agent data")} onClick={() => void download()} chevron={false} />
        <MuseDivider inset={16} />
        <MuseCaption className="px-4 pb-2.5 pt-2">{t("A zip of what this runtime keeps about you: the memory, the goals, the reminders, the triggers, the address book and the chats. It never contains the keys themselves.")}</MuseCaption>
      </MuseCard>
    </div>
  );
}

/**
 * The first card of Data controls (contract C7): *Sync conversations between my devices*, on
 * by default while signed in. Off tells the relay, which deletes what it stores; on pushes
 * this device's chats again. *Delete synced conversations* empties the relay's store and
 * keeps the switch and the chats on every device.
 */
export function SyncControls({ signedIn }: { signedIn: boolean }) {
  const t = useT();
  const { toast } = useStore();
  const [sync, setSync] = useState<SyncState | null>(null);
  const [busy, setBusy] = useState(false);
  const counts = sync?.relay?.counts ?? { conversations: 0, messages: 0 };
  const stored = signedIn && (counts.conversations > 0 || counts.messages > 0);

  const load = async () => {
    try {
      setSync(await api.syncState());
    } catch {
      /* an older runtime without sync: the card shows the switch as unavailable */
    }
  };
  useEffect(() => {
    void load();
  }, [signedIn]);

  const run = async (what: () => Promise<SyncState>, said: string) => {
    setBusy(true);
    try {
      setSync(await what());
      toast(said);
    } catch (e) {
      toast((e as Error).message);
      await load();
    } finally {
      setBusy(false);
    }
  };
  const flip = (on: boolean) => {
    if (!on && stored && !window.confirm(t("Off deletes the synced conversations from Puck Server. The chats on each device stay."))) return;
    void run(
      () => api.syncSetState(on),
      on ? t("On. Your devices show the same conversations from now on.") : t("Off. Nothing is kept on Puck Server any more."),
    );
  };
  const wipe = () => {
    if (!window.confirm(t("The synced conversations are removed from Puck Server. The chats on each device stay. This cannot be undone."))) return;
    void run(() => api.syncDelete(), t("Synced conversations deleted."));
  };
  // C9: the runtime supplies the saved preference or its configured default.
  const flipSide = (on: boolean) => {
    void run(
      () => api.syncSetSideChats(on),
      on ? t("On. Your server's side chats go to the account; the other devices' are on their way.") : t("Off. Side chats stay on your server from now on."),
    );
  };
  const flipFeed = (on: boolean) => {
    void run(
      () => api.syncSetFeed(on),
      on ? t("On. Your server's Feed goes to your other devices, and theirs appears here.") : t("Off. Your server's Feed stays there from now on."),
    );
  };
  const syncOn = signedIn && !!sync?.enabled;

  return (
    <div className="mb-6">
      <MuseCard>
        <MuseSwitchRow label={t("Sync conversations between my devices")} checked={syncOn} disabled={busy || !signedIn || !sync} onChange={flip} />
      </MuseCard>
      <MuseCaption>
        {t("The text of your chats is kept on Puck Server so every device shows the same conversations. Files and images stay on the device they were made on.")}{" "}
        {!signedIn ? t("Sign in to Puck Server to use it.") : sync?.paused ? t("Paused: sign in again to continue.") : stored && t("{c} chats, {m} messages kept so far.", { c: String(counts.conversations), m: String(counts.messages) })}
      </MuseCaption>
      {sync && "side_chats" in sync && (
        <>
          <MuseCard className="mt-3">
            <MuseSwitchRow label={t("Also sync side chats")} checked={syncOn && !!sync.side_chats} disabled={busy || !syncOn} onChange={flipSide} />
          </MuseCard>
          <MuseCaption>{t("Side chats sync through your account between devices with this setting on. Turning it off keeps existing copies.")}</MuseCaption>
        </>
      )}
      {sync && "feed" in sync && (
        <>
          <MuseCard className="mt-3">
            <MuseSwitchRow label={t("Show the Feed on all my devices")} checked={syncOn && !!sync.feed} disabled={busy || !syncOn} onChange={flipFeed} />
          </MuseCard>
          <MuseCaption>{t("The text of posts and background results, including quiet ones, is kept on Puck Server for devices with this setting on. Files and approvals stay where they are.")}</MuseCaption>
        </>
      )}
      {stored && (
        <MuseCard className="mt-3">
          <MuseRow icon={busy ? <Loader2 size={22} className="animate-spin" /> : <Trash2 size={22} />} label={t("Delete synced conversations")} value={t("{n} chats", { n: String(counts.conversations) })} onClick={wipe} chevron={false} />
          <MuseDivider inset={16} />
          <MuseCaption className="px-4 pb-2.5 pt-2">{t("Removes what Puck Server stores for this account; the chats on each device stay, and the switch stays on. Deleting a chat on one device deletes it on all of them.")}</MuseCaption>
        </MuseCard>
      )}
    </div>
  );
}
