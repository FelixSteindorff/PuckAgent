import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import type { Interest } from "../types";
import { relativeTime } from "../util";

/** The levels of nanomuse/memory/interests.py, strongest first. */
export const LEVELS: [number, string][] = [
  [5, "very important"],
  [4, "important"],
  [3, "interested"],
  [2, "a little"],
  [1, "not interested"],
];

const KINDS: Record<string, string> = {
  said: "you said so",
  used: "you used it",
  asked: "you asked about it",
  liked: "you liked it",
  disliked: "you disliked it",
};

/** What the agent thinks matters to the person: how much, why, and a way to correct both. */
export function Interests({
  items,
  name,
  onChange,
  onError,
}: {
  items: Interest[];
  name: string;
  onChange: () => Promise<void>;
  onError: (message: string) => void;
}) {
  const t = useT();
  const [topic, setTopic] = useState("");
  const [busy, setBusy] = useState(false);

  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await work();
      await onChange();
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const levelName = (level: number) => t(LEVELS.find(([n]) => n === level)?.[1] ?? "");

  return (
    <section aria-labelledby="interests-title">
      <h2 id="interests-title" className="px-1 mb-1 text-[15px] font-semibold">
        {t("What matters to you")}
      </h2>
      <p className="px-1 mb-2 text-[13px] text-muted">
        {t("{name} learns this from what you ask, like and dislike, and brings up what ranks high. Set a level yourself and it stays.", { name })}
      </p>
      <form
        className="mb-2 flex items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          const next = topic.trim();
          if (next) void run(async () => {
            await api.addInterest(next);
            setTopic("");
          });
        }}
      >
        <input
          value={topic}
          onChange={(e) => setTopic(e.target.value)}
          maxLength={90}
          aria-label={t("New interest")}
          placeholder={t("New interest")}
          className="min-w-0 flex-1 rounded-2xl bg-surface border border-border/70 px-3.5 py-2 text-[14.5px] outline-none focus:ring-2 focus:ring-accent/40"
        />
        <button
          type="submit"
          disabled={!topic.trim() || busy}
          className="rounded-2xl bg-accent text-accent-fg px-3.5 py-2 text-[14px] font-medium flex items-center gap-1.5 disabled:opacity-50"
        >
          <Plus size={16} aria-hidden /> {t("Add interest")}
        </button>
      </form>
      {items.length > 0 && (
        <ul className="rounded-3xl bg-surface border border-border/70 shadow-sm divide-y divide-border/70 overflow-hidden">
          {items.map((i) => (
            <li key={i.id} className="px-4 py-3">
              <div className="flex items-center gap-3">
                <div className="min-w-0 flex-1 text-[14.5px] leading-snug break-words">{i.topic}</div>
                <select
                  value={i.chosen ? String(i.level) : ""}
                  disabled={busy}
                  aria-label={t("How much {topic} matters", { topic: i.topic })}
                  onChange={(e) => {
                    const level = e.target.value ? Number(e.target.value) : null;
                    void run(() => api.setInterest(i.id, level));
                  }}
                  className="max-w-[45%] rounded-2xl bg-surface-2 px-2.5 py-1.5 text-[13px] outline-none focus:ring-2 focus:ring-accent/40"
                >
                  <option value="">
                    {i.chosen ? t("automatic") : t("automatic: {level}", { level: levelName(i.level) })}
                  </option>
                  {LEVELS.map(([n, label]) => (
                    <option key={n} value={n}>
                      {t(label)}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={busy}
                  aria-label={t("Forget {topic}", { topic: i.topic })}
                  onClick={() => void run(() => api.forgetMemory(i.id))}
                  className="p-1.5 text-muted hover:text-rose-500"
                >
                  <Trash2 size={17} aria-hidden />
                </button>
              </div>
              {i.signals.length > 0 && (
                <details className="mt-1 text-[12.5px] text-muted">
                  <summary className="cursor-pointer" aria-label={t("Why {topic}", { topic: i.topic })}>
                    {t("Why")}
                  </summary>
                  <ul className="mt-1 space-y-0.5">
                    {i.signals.slice(0, 5).map((s) => (
                      <li key={`${s.at}${s.kind}${s.note}`} className="break-words">
                        {t(KINDS[s.kind] ?? s.kind)}
                        {s.note ? `: ${s.note}` : ""} · {relativeTime(s.at)}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
