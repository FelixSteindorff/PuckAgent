import { Check, Copy, Loader2 } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { api } from "../api";
import { useT } from "../i18n";
import type { ImportItem, ImportState } from "../types";
import { inputCls, primaryBtn, secondaryBtn } from "./Form";
import { LEVELS } from "./Interests";

const ASK =
  "Please gather everything you remember about me into a concise list of bullet points: who I am, how I like to be addressed, where I live and my timezone, what I do, what I am working on right now, my preferences and habits, and anything you were told to always or never do. Plain text, no headings, no secrets or passwords.";

const GROUPS: [ImportItem["kind"], string][] = [
  ["fact", "About you"],
  ["interest", "What matters to you"],
  ["goal", "Open matters"],
];

async function base64(file: File): Promise<string> {
  const url = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error ?? new Error("read"));
    reader.readAsDataURL(file);
  });
  return url.slice(url.indexOf(",") + 1);
}

/** Moving in from another assistant: hand over its notes, look over what was found, pick. */
export function ImportCard({ name, onDone, onError }: { name: string; onDone: () => Promise<void>; onError: (message: string) => void }) {
  const t = useT();
  const [state, setState] = useState<ImportState>({ status: "none" });
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let live = true;
    api
      .importState()
      .then((s) => {
        if (!live) return;
        setState(s);
        if (s.status !== "none") setOpen(true);
      })
      .catch(() => undefined); // the page says so already when the server cannot be reached
    return () => {
      live = false;
    };
  }, []);
  useEffect(() => {
    if (state.status !== "reading") return;
    const timer = window.setTimeout(() => {
      api
        .importState()
        .then(setState)
        .catch(() => setState({ ...state })); // ask again
    }, 2000);
    return () => window.clearTimeout(timer);
  }, [state]);

  const discard = async () => {
    try {
      await api.importDiscard();
      setState({ status: "none" });
    } catch (e) {
      onError((e as Error).message);
    }
  };

  return (
    <section aria-labelledby="import-title" className="rounded-3xl bg-surface border border-border/70 shadow-sm p-4">
      <h2 id="import-title" className="text-[15px] font-semibold">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="w-full text-left">
          {t("Move in from another assistant")}
        </button>
      </h2>
      <p className="mt-0.5 text-[13px] text-muted">
        {t("{name} reads what OpenClaw, ChatGPT, Claude or another assistant knows about you and shows you a list. Nothing is kept until you pick it.", { name })}
      </p>
      <p role="status" className="mt-2 text-[13.5px] empty:hidden">
        {state.status === "reading" && t("Reading, part {done} of {total}…", { done: state.done ?? 0, total: state.total ?? 0 })}
        {state.status === "ready" && t("{n} things found. Look them over and pick.", { n: state.items?.length ?? 0 })}
      </p>
      {open && state.status === "failed" && (
        <p role="alert" className="mt-2 text-[13px] text-rose-700 dark:text-rose-300">
          {t("Reading did not work: {error}", { error: state.error ?? "" })}
        </p>
      )}
      {open && (state.status === "none" || state.status === "failed") && <HandOver onStart={setState} />}
      {open && state.status === "reading" && (
        <div className="mt-3 flex items-center gap-3">
          <Loader2 className="animate-spin text-muted" size={18} aria-hidden />
          <button type="button" onClick={() => void discard()} className={secondaryBtn}>
            {t("Cancel")}
          </button>
        </div>
      )}
      {open && state.status === "ready" && (
        <Pick
          state={state}
          onDiscard={discard}
          onPicked={async () => {
            setState({ status: "none" });
            setOpen(false);
            await onDone();
          }}
        />
      )}
    </section>
  );
}

function HandOver({ onStart }: { onStart: (state: ImportState) => void }) {
  const t = useT();
  const [origin, setOrigin] = useState("");
  const [text, setText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const sent = await Promise.all(files.map(async (f) => ({ name: f.name, data: await base64(f) })));
      onStart(await api.importRead({ origin, text, files: sent }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} className="mt-3 space-y-3">
      <label className="block text-[13px]">
        {t("Where it comes from (optional), e.g. OpenClaw")}
        <input value={origin} maxLength={60} onChange={(e) => setOrigin(e.target.value)} className={inputCls} />
      </label>
      <label className="block text-[13px]">
        {t("Files: a ZIP of the OpenClaw workspace, a memory export, or text files")}
        <input
          type="file"
          multiple
          accept=".zip,.md,.markdown,.txt,.json"
          onChange={(e) => setFiles([...(e.target.files ?? [])])}
          className="mt-1 block w-full text-[13px]"
        />
      </label>
      <label className="block text-[13px]">
        {t("Or paste what the other assistant wrote about you")}
        <textarea value={text} rows={4} onChange={(e) => setText(e.target.value)} className={inputCls} />
      </label>
      <button
        type="button"
        onClick={() => {
          navigator.clipboard.writeText(ASK).then(
            () => setCopied(true),
            () => setError(t("Copying did not work.")),
          );
        }}
        className={`${secondaryBtn} flex items-center gap-1.5`}
      >
        {copied ? <Check size={15} aria-hidden /> : <Copy size={15} aria-hidden />}
        {copied ? t("Question copied") : t("Copy a question for the other assistant")}
      </button>
      {error && (
        <p role="alert" className="text-[13px] text-rose-700 dark:text-rose-300">
          {error}
        </p>
      )}
      <button type="submit" disabled={busy || (!text.trim() && files.length === 0)} className={primaryBtn}>
        {busy ? t("Sending…") : t("Read and make a list")}
      </button>
    </form>
  );
}

function Pick({ state, onDiscard, onPicked }: { state: ImportState; onDiscard: () => Promise<void>; onPicked: () => Promise<void> }) {
  const t = useT();
  const items = useMemo(() => state.items ?? [], [state.items]);
  const [picked, setPicked] = useState(() => new Set(items.filter((i) => !i.known).map((i) => i.id)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const toggle = (ids: string[], on: boolean) => {
    const next = new Set(picked);
    for (const id of ids) {
      if (on) next.add(id);
      else next.delete(id);
    }
    setPicked(next);
  };
  const detail = (i: ImportItem) =>
    [
      i.known ? t("already known") : "",
      i.kind === "fact" ? t(i.category ?? "general") : "",
      i.kind === "interest" ? t(LEVELS.find(([n]) => n === i.level)?.[1] ?? "") : "",
      i.note ?? "",
      i.waiting_for ? t("waiting for {what}", { what: i.waiting_for }) : "",
      i.due ? t("due {when}", { when: i.due }) : "",
      ...(i.signals ?? []).slice(0, 2).map((s) => `${s.at}: ${s.note}`),
      t("from {file}", { file: i.source }),
    ]
      .filter(Boolean)
      .join(" · ");

  const take = async () => {
    setBusy(true);
    setError("");
    try {
      await api.importApply([...picked]);
      await onPicked();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <div className="mt-3 space-y-4">
      {((state.unread?.length ?? 0) > 0 || (state.left_out?.length ?? 0) > 0) && (
        <p className="text-[12.5px] text-muted">
          {(state.unread?.length ?? 0) > 0 && `${t("Could not be read: {files}", { files: state.unread?.join(", ") ?? "" })} `}
          {(state.left_out?.length ?? 0) > 0 && t("{n} files were left out: daily notes and the other assistant's own instructions.", { n: state.left_out?.length ?? 0 })}
        </p>
      )}
      {GROUPS.map(([kind, title]) => {
        const rows = items.filter((i) => i.kind === kind);
        if (rows.length === 0) return null;
        const all = rows.every((i) => picked.has(i.id));
        return (
          <section key={kind} aria-labelledby={`import-${kind}`}>
            <div className="flex items-center gap-3">
              <h3 id={`import-${kind}`} className="flex-1 text-[13.5px] font-semibold">
                {t(title)} · {rows.length}
              </h3>
              <button
                type="button"
                onClick={() =>
                  toggle(
                    rows.map((i) => i.id),
                    !all,
                  )
                }
                aria-label={`${t(title)}: ${all ? t("Pick none") : t("Pick all")}`}
                className={secondaryBtn}
              >
                {all ? t("Pick none") : t("Pick all")}
              </button>
            </div>
            <ul className="mt-1 divide-y divide-border/70">
              {rows.map((i) => (
                <li key={i.id}>
                  <label className="flex items-start gap-3 py-2.5">
                    <input type="checkbox" checked={picked.has(i.id)} onChange={(e) => toggle([i.id], e.target.checked)} aria-describedby={`${i.id}-about`} className="mt-1" />
                    <span className="min-w-0 flex-1 break-words text-[14px]">{i.text}</span>
                  </label>
                  <div id={`${i.id}-about`} className="-mt-2 break-words pb-2.5 pl-7 text-[12px] text-muted">
                    {detail(i)}
                  </div>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      {error && (
        <p role="alert" className="text-[13px] text-rose-700 dark:text-rose-300">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-3">
        <button type="button" disabled={busy || picked.size === 0} onClick={() => void take()} className={primaryBtn}>
          {t("Take over {n}", { n: picked.size })}
        </button>
        <button type="button" disabled={busy} onClick={() => void onDiscard()} className={secondaryBtn}>
          {t("Discard the list")}
        </button>
      </div>
    </div>
  );
}
