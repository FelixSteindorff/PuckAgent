/**
 * *Models for all devices*: one model for the chat, one for what runs in the background
 * (`GET`/`PUT /api/models/roles`). Native selects, so a screen reader reads and changes them
 * like any other. Nothing is shown on a runtime that does not serve its devices.
 */
import { useEffect, useId, useRef, useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import type { ModelRole, ModelRolesView } from "../types";
import { inputCls } from "./Form";

/** On a closed select every arrow key is a change: the choice is saved once it rests. */
const REST_MS = 900;

const at = (source: string, model: string) => (source ? `${source}\n${model}` : "");

export function ModelRoles({ refresh }: { refresh?: string }) {
  const t = useT();
  const id = useId();
  const [view, setView] = useState<ModelRolesView>();
  const [draft, setDraft] = useState<Partial<Record<ModelRole, string>>>({});
  const waiting = useRef(new Map<ModelRole, { timer: number; save: () => void }>());
  const [note, setNote] = useState("");
  useEffect(() => {
    let alive = true;
    api.modelRoles().then((v) => alive && setView(v)).catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [refresh]);
  // leaving the page saves what was still resting
  useEffect(() => {
    const rows = waiting.current;
    return () => {
      for (const row of [...rows.values()]) {
        clearTimeout(row.timer);
        row.save();
      }
    };
  }, []);
  if (!view?.on) return null;

  const save = async (role: ModelRole, value: string) => {
    const [source = "", model = ""] = value.split("\n");
    try {
      setView(await api.chooseModelRole({ role, source, model }));
      setNote(t("Saved for all devices"));
    } catch (e) {
      setNote(e instanceof Error ? e.message : String(e));
    }
    // a newer pick made meanwhile stays on screen
    setDraft((d) => (d[role] === value ? { ...d, [role]: undefined } : d));
  };
  const pick = (role: ModelRole, value: string) => {
    setNote("");
    setDraft((d) => ({ ...d, [role]: value }));
    clearTimeout(waiting.current.get(role)?.timer);
    const run = () => {
      waiting.current.delete(role);
      void save(role, value);
    };
    waiting.current.set(role, { timer: window.setTimeout(run, REST_MS), save: run });
  };

  const field = (role: ModelRole, label: string) => {
    const now = view.roles[role];
    return (
      <div className="space-y-1">
        <label htmlFor={`${id}-${role}`} className="block text-[13px]">{label}</label>
        <select
          id={`${id}-${role}`}
          className={inputCls}
          aria-describedby={now.failed ? `${id}-${role}-why` : undefined}
          value={draft[role] ?? at(now.source, now.model)}
          onChange={(e) => pick(role, e.target.value)}
        >
          <option value="">{t("{model} (stand-in)", { model: view.standin.name })}</option>
          {now.source === "other" && <option value={at("other", now.model)}>{`${now.provider}: ${now.model}`}</option>}
          {view.choices.map((c) => (
            <optgroup key={c.source} label={c.label}>
              {c.models.map((m) => <option key={m} value={at(c.source, m)}>{`${m} (${c.label})`}</option>)}
            </optgroup>
          ))}
        </select>
        {now.failed && (
          <p id={`${id}-${role}-why`} className="text-[12.5px] text-muted">
            {t("{model} does not answer right now, {other} does. Reason: {reason}", { model: now.model, other: view.standin.name, reason: now.failed })}
          </p>
        )}
      </div>
    );
  };

  return (
    <section aria-labelledby={`${id}-title`} className="space-y-3 rounded-3xl bg-surface p-4">
      <h2 id={`${id}-title`} className="text-[15px] font-semibold">{t("Models for all devices")}</h2>
      <p className="text-[12.5px] text-muted">{t("One choice for every device, from the next message on. A chat where you picked another model yourself keeps it.")}</p>
      {field("chat", t("Chat"))}
      {field("background", t("Background: Feed, goals and routines"))}
      <p role="status" className="text-[12.5px]">{note}</p>
    </section>
  );
}
