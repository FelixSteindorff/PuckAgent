/**
 * Files the person saves from the web app. They land in the download folder and are never opened by
 * themselves; *Open* is a button, and only for kinds of files that are looked at, not run.
 */
import { closeSync, existsSync, lstatSync, openSync, readSync } from "node:fs";
import { basename, extname, join } from "node:path";
import { sameOrigin } from "../navigation";

/** Looked at or listened to. Everything else, a web page and a macro document too, is only shown in its folder. */
const VIEWED = new Set(
  "txt md csv tsv log json yaml yml xml pdf epub png jpg jpeg gif webp avif heic bmp tif tiff mp3 m4a aac ogg oga opus flac wav mp4 m4v webm mkv mov avi docx xlsx pptx odt ods odp rtf ics vcf zip tar gz tgz xz bz2 7z".split(" "),
);

/** The start of a file that a system runs, whatever its name says. */
function runs(head: Buffer): boolean {
  const text = head.toString("latin1");
  return text.startsWith("\x7fELF") || text.startsWith("MZ") || text.startsWith("#!") || /^\s*(#[^\n]*\n\s*)*\[Desktop Entry\]/.test(text) || /^\s*<(!doctype html|html|script|svg)/i.test(text);
}

/** Whether *Open* is offered for the file as it lies there now. */
export function opens(path: string): boolean {
  if (!VIEWED.has(extname(path).slice(1).toLowerCase())) return false;
  try {
    const stat = lstatSync(path);
    if (!stat.isFile() || (stat.mode & 0o111) !== 0) return false;
    const fd = openSync(path, "r");
    try {
      const head = Buffer.alloc(512);
      return !runs(head.subarray(0, readSync(fd, head, 0, head.length, 0)));
    } finally {
      closeSync(fd);
    }
  } catch {
    return false;
  }
}

/** A name without a path, control characters, or signs that turn the reading direction around. */
export function safeName(name: string): string {
  const clean = basename(name.replace(/\\/g, "/"))
    .replace(/[\u0000-\u001f\u007f\u200e\u200f\u202a-\u202e\u2066-\u2069/]/g, "")
    .replace(/^[.\s]+/, "")
    .trim();
  const ext = extname(clean).slice(0, 20);
  return `${clean.slice(0, clean.length - extname(clean).length).slice(0, 120)}${ext}` || "download";
}

/** The next free name in the folder: `report.pdf`, `report (2).pdf`. */
export function freePath(dir: string, name: string, taken: (path: string) => boolean = existsSync): string {
  const ext = extname(name);
  const stem = name.slice(0, name.length - ext.length);
  let path = join(dir, name);
  for (let n = 2; taken(path); n += 1) path = join(dir, `${stem} (${n})${ext}`);
  return path;
}

/** Whether every address the file came through is the server, or something its page made itself. */
export function fromServer(chain: readonly string[], origin: string | null): boolean {
  return chain.length > 0 && chain.every((url) => (url.startsWith("blob:") ? sameOrigin(url.slice("blob:".length), origin) : url.startsWith("data:") || sameOrigin(url, origin)));
}

export type DownloadState = "running" | "done" | "failed" | "refused";

export interface Download {
  id: number;
  name: string;
  path: string;
  state: DownloadState;
}

const MOST = 50;

/** The list of this run of the app, newest first; nothing of it is stored. */
export class DownloadList {
  private items: Download[] = [];
  private last = 0;

  add(name: string, path: string, state: DownloadState): Download {
    const item = { id: (this.last += 1), name, path, state };
    this.items = [item, ...this.items].slice(0, MOST);
    return item;
  }

  find(id: unknown): Download | undefined {
    return this.items.find((item) => item.id === id && item.state === "done");
  }

  taken(path: string): boolean {
    return existsSync(path) || this.items.some((item) => item.path === path && item.state === "running");
  }

  view(): Array<{ id: number; name: string; state: DownloadState; opens: boolean; there: boolean }> {
    return this.items.map(({ id, name, path, state }) => ({ id, name, state, opens: state === "done" && opens(path), there: state === "done" && existsSync(path) }));
  }
}
