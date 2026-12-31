import { useState } from "react";
import { useT } from "../i18n";
import type { SentinelReviewUpdate, SentinelReviewView } from "../types";

/** Observation is switched apart from permissions: this never changes Sentinel's mode. Which
 *  model does it is chosen on the page *Models*, with its provider and its key. */
export function SentinelReviewSettings({ value, onSave, onModels }: {
  value: SentinelReviewView;
  onSave: (update: SentinelReviewUpdate) => Promise<SentinelReviewView>;
  onModels: () => void;
}) {
  const t = useT();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const enabled = value.mode === "observe";

  const change = async (on: boolean) => {
    if (saving) return;
    setSaving(true);
    setError("");
    try {
      await onSave({ mode: on ? "observe" : "off" });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-2xl border border-border p-3.5 space-y-3">
      <div>
        <h3 className="font-medium">{t("Model review (observe only)")}</h3>
        <p className="mt-1 text-[12.5px] text-muted">{t("Suggestions are recorded in the audit log. They never approve or block an action, or change your permissions.")}</p>
      </div>
      <label className="flex items-center gap-2 text-[14px]">
        <input type="checkbox" checked={enabled} aria-disabled={saving} onChange={(e) => void change(e.target.checked)} className="accent-accent" />
        {t("Enable observation")}
      </label>
      {enabled && <>
        <p className="text-[12.5px] text-muted">{t("The selected model receives the current operation and its task context, not the full conversation. No extra files are read. Reviews use additional model calls.")}</p>
        <p className="text-[12.5px] text-muted">{t("Which model does this is chosen under Models, Second look at actions.")}</p>
        <button type="button" onClick={onModels} className="text-[13px] text-accent underline">{t("Open Models")}</button>
      </>}
      {error && <p role="alert" className="text-[13px] text-rose-600 dark:text-rose-300">{error}</p>}
    </div>
  );
}
