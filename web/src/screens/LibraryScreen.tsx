import { CalendarDays, Code2, Download, FileImage, FileSpreadsheet, FileText, Globe, LibraryBig, Loader2, MessageCircle, Search, Star } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api, fileUrl } from "../api";
import { TabHeader } from "../components/TabHeader";
import { LoadError } from "../components/LoadError";
import { num, useT } from "../i18n";
import { useStore } from "../store";
import type { LibraryFile } from "../types";
import { relativeDay } from "../components/ChatsDrawer";
import { cx, fileKind } from "../util";

const KINDS: Array<LibraryFile["kind"]> = ["artifact", "media", "space"];

/** What the agent made or you gave it: the search goes through every kind, the favourites have their own list. */
export function LibraryScreen() {
  const { state, openFile, openThread, changeRooms, toast } = useStore();
  const [files, setFiles] = useState<LibraryFile[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [segment, setSegment] = useState(0);
  const [query, setQuery] = useState("");
  const t = useT();

  // the stamp moves with every change on any device, a new file bumps the feed or the timeline
  const version = Object.values(state.events).reduce((n, list) => n + list.length, 0);
  useEffect(() => {
    let alive = true;
    api.library()
      .then((d) => {
        if (!alive) return;
        setFiles(d);
        setError(null);
      })
      .catch((e: Error) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [version, state.feedVersion, state.rooms?.stamp, attempt]);

  const q = query.trim().toLowerCase();
  const shown = useMemo(
    () => (files ?? []).filter((f) => (q ? `${f.name}\n${f.path}\n${f.thread_title ?? ""}`.toLowerCase().includes(q) : segment === 3 ? f.starred : f.kind === KINDS[segment])),
    [files, segment, q],
  );
  const star = async (file: LibraryFile) => {
    const on = !file.starred;
    const mark = (value: boolean) => setFiles((all) => all && all.map((f) => (f.path === file.path ? { ...f, starred: value } : f)));
    mark(on);
    try {
      await changeRooms({ op: "file_star", path: file.path, on });
    } catch (e) {
      mark(!on);
      toast((e as Error).message);
    }
  };

  return (
    <div className="flex h-full flex-col">
      <TabHeader title={t("Library")} />
      <div className="shrink-0 px-4 pt-1 pb-2.5">
        <label className="mb-2.5 flex items-center gap-2 rounded-full bg-surface-2 px-3.5 py-2">
          <Search size={16} className="text-muted" aria-hidden="true" />
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} aria-label={t("Search files")} placeholder={t("Search files")} className="flex-1 bg-transparent text-[14.5px] outline-none" />
        </label>
        {!q && <Segmented label={t("Library")} labels={[t("Artifacts"), t("Media"), t("Spaces"), t("Favourites")]} selected={segment} onSelect={setSegment} />}
        <p role="status" className={q ? "px-1 pt-1 text-[12.5px] text-muted" : "sr-only"}>
          {q && files ? (shown.length === 1 ? t("1 file found") : t("{n} files found", { n: shown.length })) : ""}
        </p>
      </div>

      <div className="flex-1 overflow-y-auto pb-6">
        {files === null && error && <LoadError message={error} onRetry={() => setAttempt((n) => n + 1)} />}
        {files === null && !error && (
          <div className="flex justify-center py-10 text-muted">
            <Loader2 className="animate-spin" size={20} />
          </div>
        )}
        {files !== null && shown.length === 0 && (
          <div className="flex flex-col items-center px-8 pt-9 text-center">
            <LibraryBig size={34} className="text-muted" aria-hidden="true" />
            <div className="mt-3.5 text-[16px] font-medium text-muted">
              {q ? t("No files match.") : segment === 3 ? t("No favourites yet") : segment === 1 ? t("No media yet") : t("Nothing created yet")}
            </div>
            {!q && (
              <p className="mt-1 text-[12px] text-muted">
                {segment === 3
                  ? t("Mark a file as a favourite and it stays here, on every device.")
                  : segment === 2
                    ? t("Ask me to create a space for a page you want to reopen.")
                    : segment === 0
                      ? t("Documents, tables and pages I write for you will show up here.")
                      : t("Photos, screenshots and recordings I produce will show up here.")}
              </p>
            )}
          </div>
        )}
        <ul>
          {shown.map((f) => (
            <li key={f.path}>
              <FileRow file={f} onOpen={() => openFile(f.path)} onStar={() => void star(f)} onChat={f.thread ? () => openThread(f.thread) : undefined} />
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

/** Muse's pill-shaped control: white track with a hairline, grey pill on the active side. */
export function Segmented({ label, labels, selected, onSelect }: { label?: string; labels: string[]; selected: number; onSelect: (i: number) => void }) {
  return (
    <div role="tablist" aria-label={label} className="flex h-12 w-full rounded-full border border-border bg-surface p-1">
      {labels.map((label, i) => (
        <button
          key={label}
          type="button"
          role="tab"
          aria-selected={i === selected}
          onClick={() => onSelect(i)}
          className={cx("flex-1 rounded-full text-[14px] font-semibold transition", i === selected ? "bg-surface-2" : "bg-transparent")}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

/** One file: a tile, the name, when · size · folder; a star, a copy to keep, and the way back to its chat. */
function FileRow({ file, onOpen, onStar, onChat }: { file: LibraryFile; onOpen: () => void; onStar: () => void; onChat?: () => void }) {
  const t = useT();
  const kind = fileKind(file.path);
  const icon =
    kind === "html" ? (
      <Globe size={22} />
    ) : kind === "image" ? (
      <FileImage size={22} />
    ) : kind === "data" ? (
      <FileSpreadsheet size={22} />
    ) : kind === "code" ? (
      <Code2 size={22} />
    ) : kind === "event" ? (
      <CalendarDays size={22} />
    ) : (
      <FileText size={22} />
    );
  const dir = file.path.includes("/") ? file.path.slice(0, file.path.lastIndexOf("/")) : "";
  const round = "flex h-10 w-9 shrink-0 items-center justify-center rounded-full text-muted hover:bg-surface-2 hover:text-fg";
  const chat = file.thread === "main" ? t("Main chat") : file.thread_title ?? "";
  return (
    <article aria-label={file.name} className="flex items-center pr-2">
      <button type="button" onClick={onOpen} className="flex min-w-0 flex-1 items-center gap-3.5 py-2 pl-4 text-left active:bg-surface-2/70">
        <span aria-hidden="true" className="flex h-[46px] w-[46px] shrink-0 items-center justify-center overflow-hidden rounded-[10px] bg-surface-2 text-muted">
          {kind === "image" ? <img src={fileUrl(file.path)} alt="" loading="lazy" className="h-full w-full object-cover" /> : icon}
        </span>
        <span className="min-w-0 flex-1 space-y-0.5">
          <span className="block truncate text-[15px] font-medium">{file.name}</span>
          <span className="block truncate text-[12px] text-muted">{[relativeDay(file.modified), formatSize(file.size), dir].filter(Boolean).join(" · ")}</span>
        </span>
      </button>
      {onChat && (
        <button type="button" onClick={onChat} aria-label={t("Open its chat “{chat}”: {name}", { chat, name: file.name })} title={chat} className={round}>
          <MessageCircle size={19} />
        </button>
      )}
      <a href={fileUrl(file.path, true)} download aria-label={t("Download: {name}", { name: file.name })} className={round}>
        <Download size={19} />
      </a>
      <button type="button" onClick={onStar} aria-pressed={file.starred} aria-label={t("Favourite: {name}", { name: file.name })} className={cx(round, file.starred && "text-waiting-ink")}>
        <Star size={19} fill={file.starred ? "currentColor" : "none"} />
      </button>
    </article>
  );
}

function formatSize(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${num(n / 1024, n < 10 * 1024 ? 1 : 0)} KB`;
  return `${num(n / 1024 / 1024, 1)} MB`;
}
