import { ArrowLeft, Check, Image as ImageIcon, RefreshCw } from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api";
import { pageApi, whatChanged, type BrowserPageData, type FieldNode, type PageAction, type PageNode, type SelectNode, type TickNode } from "../browser-page";
import { useT } from "../i18n";
import { useStore } from "../store";
import { cx } from "../util";
import { CaptchaButton } from "./BrowserCaptcha";
import { CaptchaListen } from "./BrowserCaptchaListen";
import { holdLine } from "./Cards";
import { Sheet } from "./Sheet";

/** How often a page that is left alone is read again (ms). */
const POLL_MS = 2500;
/** How long after an action new words on the page count as its answer (ms). */
const ANSWER_MS = 12_000;

const KEYS: Array<[string, string]> = [
  ["Enter", "Enter"],
  ["Escape", "Escape"],
  ["Tab", "Tab"],
  ["Shift+Tab", "Shift and Tab"],
  ["Space", "Space bar"],
  ["Backspace", "Backspace"],
  ["ArrowUp", "Arrow up"],
  ["ArrowDown", "Arrow down"],
  ["ArrowLeft", "Arrow left"],
  ["ArrowRight", "Arrow right"],
  ["PageUp", "Page up"],
  ["PageDown", "Page down"],
];

/** `quiet`: the control itself says what became of it, as a check box does. */
type Act = (body: PageAction, quiet?: boolean) => Promise<boolean>;
const ActContext = createContext<Act>(async () => false);

/**
 * The page in the agent's browser, drawn with controls of our own instead of a picture, for
 * whoever has taken it over: with a screen reader, with the keyboard, or because a picture is
 * hard to hit on a phone. What is typed goes to the page when the field is left, before the
 * next press, or with Enter; it is kept nowhere here.
 */
export function BrowserPageSheet({ thread, onClose, onPicture }: { thread: string; onClose: () => void; onPicture?: () => void }) {
  const { state } = useStore();
  const t = useT();
  const hold = state.holds.find((h) => h.thread === thread && h.tool === "browser");
  const held = !!hold;
  const name = state.profile?.name ?? "Puck";
  const [page, setPage] = useState<BrowserPageData | null>(null);
  const [said, setSaid] = useState("");
  const [busy, setBusy] = useState(false);
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("Enter");
  const latest = useRef<BrowserPageData | null>(null);
  const actedAt = useRef(0);
  const running = useRef(0);
  // somebody listens to a captcha: nothing the page does by itself is said into it
  const listening = useRef(false);
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const alive = useRef(true);
  const keyId = useId();

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  // the same words twice in a row are said twice: the odd one ends in a space that is not read
  const say = useCallback((text: string) => setSaid((old) => (old === text ? `${text}\u00a0` : text)), []);

  const show = useCallback(
    (next: BrowserPageData, answer?: "said" | "quiet") => {
      const change = whatChanged(latest.current, next, answer ? "now" : Date.now() - actedAt.current < ANSWER_MS ? "lately" : "no");
      const still = JSON.stringify(latest.current?.items) === JSON.stringify(next.items);
      latest.current = next;
      setPage(next);
      if (listening.current && !answer) return;
      if (next.note) say(t(next.note));
      else if (change.kind === "page") say([t("Page: {title}", { title: next.title || next.url }), change.text].filter(Boolean).join(". "));
      else if (change.kind === "text") say(change.text);
      // a press without new words on the page is still answered
      else if (answer === "said") say(still ? t("Nothing changed on the page.") : t("The page changed."));
    },
    [say, t],
  );

  /** One after the other: a field left by a click is written before the click arrives. */
  const act = useCallback<Act>(
    (body, quiet) => {
      const run = async (): Promise<boolean> => {
        running.current++;
        setBusy(true);
        actedAt.current = Date.now();
        try {
          const next = await pageApi.act(thread, body);
          actedAt.current = Date.now();
          if (alive.current) show(next, quiet || body.action === "fill" ? "quiet" : "said");
          return true;
        } catch (e) {
          if (alive.current) say(t((e as Error).message));
          return false;
        } finally {
          running.current--;
          if (alive.current && !running.current) setBusy(false);
        }
      };
      const mine = queue.current.then(run, run);
      queue.current = mine;
      return mine;
    },
    [say, show, t, thread],
  );

  useEffect(() => {
    if (!held) return;
    let stop = false;
    const look = async (first: boolean) => {
      if (running.current || (!first && document.hidden)) return;
      try {
        const next = await pageApi.read(thread);
        // an action that began meanwhile brings its own, newer answer
        if (!stop && !running.current) show(next);
      } catch (e) {
        if (first && !stop) say(t((e as Error).message));
      }
    };
    void look(true);
    const timer = window.setInterval(() => void look(false), POLL_MS);
    return () => {
      stop = true;
      window.clearInterval(timer);
    };
  }, [held, say, show, t, thread]);

  // ---- the focus stays where it is. A control that went away gives it to the one now in its
  // place, a new page to its title.
  const content = useRef<HTMLDivElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const focused = useRef<{ el: HTMLElement; index: number; doc: string } | null>(null);
  const controls = () => Array.from(content.current?.querySelectorAll<HTMLElement>("[data-page]") ?? []);
  useLayoutEffect(() => {
    const last = focused.current;
    if (!last || !page || last.el.isConnected) return;
    focused.current = null;
    const list = controls();
    const next = last.doc === page.doc ? list[Math.min(last.index, list.length - 1)] : undefined;
    (next ?? title.current)?.focus();
  }, [page]);

  const takeOver = () => void api.browserControl(thread, { action: "take_over" }).catch((e: Error) => say(t(e.message)));
  const done = () => {
    // what was typed last is written first
    void queue.current
      .then(() => api.browserControl(thread, { action: "handed_back" }))
      .then(() => {
        const id = hold?.id;
        onClose();
        // the button that opened this went with the hold; its card says how it goes on
        window.setTimeout(() => {
          if (document.activeElement === document.body) document.getElementById(`hold-${id}`)?.focus();
        }, 0);
      })
      .catch((e: Error) => say(t(e.message)));
  };
  const small = "inline-flex items-center gap-1.5 rounded-full bg-surface-2 px-3.5 py-2 text-[13px] font-medium text-fg";

  return (
    <Sheet
      open
      onClose={onClose}
      title={t("Page in the browser")}
      footer={
        held ? (
          <button type="button" onClick={done} className="flex w-full items-center justify-center gap-1.5 rounded-full bg-fg px-4 py-2.5 text-[14px] font-semibold text-bg">
            <Check size={15} aria-hidden /> {t("Done, back to {name}", { name })}
          </button>
        ) : undefined
      }
    >
      <div role="status" aria-live="polite" className="sr-only">
        {said}
      </div>
      {!held ? (
        <div className="space-y-3 py-2">
          <p className="text-[14px]">{t("{name} has the page. Take it over to use it yourself; {name} waits meanwhile.", { name })}</p>
          <button type="button" onClick={takeOver} className="rounded-full bg-accent px-4 py-2 text-[14px] font-semibold text-accent-fg">
            {t("Take over")}
          </button>
        </div>
      ) : (
        <>
          <p className="text-[14px] font-medium">{hold.by === "agent" ? holdLine(hold, t) : t("You have the page. Press Done when you are finished.")}</p>
          <p className="mt-1 text-[12.5px] text-muted">{t("What you type goes to the website only. {name} does not see it.", { name })}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button type="button" className={small} onClick={() => void act({ action: "back" })}>
              <ArrowLeft size={14} aria-hidden /> {t("Previous page")}
            </button>
            <button type="button" className={small} onClick={() => void act({ action: "reload" })}>
              <RefreshCw size={14} aria-hidden /> {t("Load again")}
            </button>
            {onPicture && (
              <button type="button" className={small} onClick={onPicture}>
                <ImageIcon size={14} aria-hidden /> {t("Show the picture")}
              </button>
            )}
          </div>
          <CaptchaButton
            thread={thread}
            here={page?.captcha?.help ? page.captcha : null}
            className={small}
            onStart={(words) => {
              // the page is not read meanwhile: the answer comes with it
              running.current++;
              say(words);
            }}
            onDone={(words) => {
              running.current--;
              actedAt.current = 0;
              say(words);
            }}
          />
          <CaptchaListen
            thread={thread}
            here={!!page?.captcha?.listen}
            className={small}
            say={say}
            onListening={(on) => {
              listening.current = on;
            }}
          />
          <details className="mt-2 text-[13px]">
            <summary className="cursor-pointer py-1 text-muted">{t("Address and keys")}</summary>
            <form
              className="mt-1 flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (url.trim()) void act({ action: "navigate", url: url.trim() }).then((ok) => ok && setUrl(""));
              }}
            >
              <input value={url} onChange={(e) => setUrl(e.target.value)} aria-label={t("Address")} placeholder={t("Address")} inputMode="url" autoCapitalize="off" autoComplete="off" className={cx(FIELD, "min-w-0 flex-1")} />
              <button type="submit" className={small}>
                {t("Open")}
              </button>
            </form>
            <div className="mt-2 flex items-center gap-2">
              <label htmlFor={keyId}>{t("Key")}</label>
              <select id={keyId} value={key} onChange={(e) => setKey(e.target.value)} className={cx(FIELD, "min-w-0 flex-1")}>
                {KEYS.map(([value, label]) => (
                  <option key={value} value={value}>
                    {t(label)}
                  </option>
                ))}
              </select>
              <button type="button" className={small} onClick={() => void act({ action: "key", key })}>
                {t("Press the key")}
              </button>
            </div>
          </details>
          <div className={cx("mt-4 border-t border-border pt-3", busy && "opacity-70")} aria-busy={busy}>
            {page ? (
              <>
                <h2 ref={title} tabIndex={-1} className="text-[18px] font-semibold outline-none">
                  {page.title || page.url}
                </h2>
                <p className="break-all text-[12px] text-muted">{page.url}</p>
                <ActContext.Provider value={act}>
                  <div
                    ref={content}
                    lang={/^[a-z]{2,3}(-[a-z0-9]{2,8})*$/i.test(page.lang) ? page.lang : undefined}
                    className="mt-3 space-y-2.5 text-[15px] leading-relaxed"
                    onFocus={(e) => {
                      const el = (e.target as HTMLElement).closest<HTMLElement>("[data-page]");
                      if (el) focused.current = { el, index: controls().indexOf(el), doc: page.doc };
                    }}
                    onBlur={(e) => {
                      // a control that was left, not one that was taken away: nothing to give back
                      const el = e.target as HTMLElement;
                      window.requestAnimationFrame(() => {
                        if (el.isConnected && document.activeElement !== el && focused.current?.el === el) focused.current = null;
                      });
                    }}
                  >
                    <Nodes items={page.items} />
                    {page.items.length === 0 && <p>{t("There is nothing to read on this page.")}</p>}
                    {page.cut && <p>{t("The page is longer than this. The rest is not shown.")}</p>}
                  </div>
                </ActContext.Provider>
              </>
            ) : (
              <p className="text-[14px] text-muted">{t("Reading the page…")}</p>
            )}
          </div>
        </>
      )}
    </Sheet>
  );
}

const FIELD = "rounded-xl border border-border bg-surface px-3 py-2 text-[15px]";
const H = { 1: "text-[20px]", 2: "text-[18px]", 3: "text-[16.5px]", 4: "text-[15.5px]", 5: "text-[15px]", 6: "text-[15px]" } as Record<number, string>;

/** `inline`: inside a heading or a cell, where a paragraph does not belong. */
function Nodes({ items, inline }: { items: PageNode[]; inline?: boolean }) {
  return (
    <>
      {items.map((n) => (
        <Node key={n.id} n={n} inline={inline} />
      ))}
    </>
  );
}

function Node({ n, inline }: { n: PageNode; inline?: boolean }): ReactNode {
  const t = useT();
  switch (n.k) {
    case "text":
      return inline ? <span>{n.text} </span> : <p className="break-words">{n.text}</p>;
    case "heading": {
      const Tag = `h${n.level}` as "h1";
      return (
        <Tag className={cx("font-semibold", H[n.level])}>
          <Nodes items={n.items} inline />
        </Tag>
      );
    }
    case "link":
    case "button":
      return <Press n={n} />;
    case "field":
      return <Field n={n} />;
    case "checkbox":
    case "radio":
    case "switch":
      return <Tick n={n} />;
    case "select":
      return <Choice n={n} />;
    case "image":
      return (
        <span role="img" aria-label={n.name || t("Picture without a description")} className="inline-block rounded-lg bg-surface-2 px-2 py-0.5 text-[13px] text-muted">
          {n.name || t("Picture without a description")}
        </span>
      );
    case "file":
      return <p>{t("File upload: {name}. That is not possible here.", { name: n.name || t("no name") })}</p>;
    case "alert":
    case "status":
      // said once by the line above when it is new; a live region of its own would say it twice
      return (
        <div className={cx("rounded-xl px-3 py-2", n.k === "alert" ? "bg-rose-500/10 text-rose-800 dark:text-rose-200" : "bg-surface-2")}>
          {n.k === "alert" && <strong>{t("Message from the page:")} </strong>}
          <Nodes items={n.items} inline={inline} />
        </div>
      );
    case "region":
      return (
        <section aria-label={[t(REGION[n.role] ?? "Section"), n.name].filter(Boolean).join(": ")} className="space-y-2">
          <Nodes items={n.items} />
        </section>
      );
    case "group":
      return (
        <fieldset className="space-y-2 rounded-xl border border-border px-3 py-2">
          <legend className="px-1 font-medium">{n.name}</legend>
          <Nodes items={n.items} />
        </fieldset>
      );
    case "frame":
      return (
        <section aria-label={t("Embedded: {name}", { name: n.name || t("no name") })} className="space-y-2 rounded-xl border border-border px-3 py-2">
          <Nodes items={n.items} />
        </section>
      );
    case "list": {
      const Tag = n.ordered ? "ol" : "ul";
      return (
        <Tag className={cx("space-y-1.5 pl-5", n.ordered ? "list-decimal" : "list-disc")}>
          {n.rows.map((r) => (
            <li key={r.id}>
              <Nodes items={r.items} inline />
            </li>
          ))}
        </Tag>
      );
    }
    case "table":
      return (
        <div className="overflow-x-auto">
          <table className="text-[14px]">
            {n.name && <caption className="text-left font-medium">{n.name}</caption>}
            <tbody>
              {n.rows.map((r) => (
                <tr key={r.id}>
                  {r.cells.map((c) => {
                    const Cell = c.head ? "th" : "td";
                    return (
                      <Cell key={c.id} className="border border-border px-2 py-1 text-left align-top">
                        <Nodes items={c.items} inline />
                      </Cell>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
  }
}

const REGION: Record<string, string> = {
  main: "Main content",
  navigation: "Navigation",
  banner: "Top of the page",
  contentinfo: "End of the page",
  complementary: "Beside the content",
  search: "Search",
  form: "Form",
  dialog: "Dialog",
  alertdialog: "Dialog",
};

/** A control that is off stays in the tab order and says so: it may come on while one is on it. */
function useOff(n: { disabled?: boolean }) {
  return n.disabled ? { "aria-disabled": true as const } : {};
}

function Press({ n }: { n: Extract<PageNode, { k: "link" | "button" | "image" | "file" }> }) {
  const act = useContext(ActContext);
  const t = useT();
  const off = useOff(n);
  const desc = useId();
  const value = n.k === "button" ? n.value : undefined;
  const label = n.name || (n.k === "link" ? t("Link without a name") : t("Button without a name")) + (n.hint ? ` (${n.hint})` : "");
  const shared = {
    ...off,
    "data-page": n.id,
    "aria-expanded": n.expanded === undefined ? undefined : n.expanded === true,
    "aria-current": n.current || n.selected === true ? (true as const) : undefined,
    "aria-describedby": n.desc ? desc : undefined,
    onClick: (e: React.MouseEvent) => {
      e.preventDefault();
      if (!n.disabled) void act({ action: "click", ref: n.id });
    },
  };
  const words = value ? `${label}: ${value}` : label;
  return (
    <>
      {n.k === "link" ? (
        <a href="#page" {...shared} className="mr-2 inline-block break-words py-0.5 text-accent underline aria-disabled:opacity-50">
          {words}
        </a>
      ) : (
        <button type="button" {...shared} aria-pressed={n.pressed} className="mr-2 rounded-xl border border-border bg-surface-2 px-3 py-1.5 text-left font-medium aria-disabled:opacity-50">
          {words}
        </button>
      )}
      {n.desc && (
        <span id={desc} className="text-[13px] text-muted">
          {n.desc}{" "}
        </span>
      )}
    </>
  );
}

/** What stands under a control: its description and its error, tied to it by `aria-describedby`. */
function Notes({ id, n, extra }: { id: string; n: { desc?: string; error?: string; invalid?: boolean }; extra?: string }) {
  const t = useT();
  const error = n.error || (n.invalid ? t("The page does not accept this.") : "");
  if (!error && !n.desc && !extra) return null;
  return (
    <div id={id} className="text-[13px]">
      {error && <p className="font-medium text-rose-700 dark:text-rose-300">{t("Error: {text}", { text: error })}</p>}
      {n.desc && <p className="text-muted">{n.desc}</p>}
      {extra && <p className="text-muted">{extra}</p>}
    </div>
  );
}

const TYPES = new Set(["text", "email", "tel", "url", "search", "password", "number", "date", "time", "month", "week", "datetime-local", "color"]);
const FILLS: Record<string, string> = { username: "username", password: "current-password", "new-password": "new-password", code: "one-time-code" };

function Field({ n }: { n: FieldNode }) {
  const act = useContext(ActContext);
  const t = useT();
  const id = useId();
  const el = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  // "typed": not on the page yet; "sent": on its way, what the page said last is older
  const own = useRef<"" | "typed" | "sent">("");

  // the page has the last word on what is in a field, except while somebody is typing. Of a
  // secret one it only says whether there is something
  const now = useRef(n);
  const sync = useCallback(() => {
    const field = el.current;
    if (!field || own.current) return;
    const { secret, filled, value = "" } = now.current;
    const next = secret ? (filled ? field.value : "") : value;
    if (field.value !== next) field.value = next;
  }, []);
  useEffect(() => {
    now.current = n;
    sync();
  }, [n, sync]);

  const write = (enter: boolean) => {
    const field = el.current;
    if (!field || n.disabled || n.readonly || (!enter && own.current !== "typed")) return;
    if (enter && own.current !== "typed") return void act({ action: "key", key: "Enter", ref: n.id });
    own.current = "sent";
    void act({ action: "fill", ref: n.id, text: field.value, enter }).then((ok) => {
      if (own.current !== "sent") return; // typed on meanwhile
      own.current = ok ? "" : "typed";
      // after the answer was drawn
      window.setTimeout(sync, 0);
    });
  };
  const extra = n.secret && n.filled ? t("Filled in") : "";
  const notes = !!(n.desc || n.error || n.invalid || extra);
  const shared = {
    ref: el,
    id,
    "data-page": n.id,
    defaultValue: n.secret ? "" : n.value,
    readOnly: n.readonly || n.disabled,
    "aria-disabled": n.disabled || undefined,
    "aria-required": n.required || undefined,
    "aria-invalid": n.invalid || undefined,
    "aria-describedby": notes ? `${id}-notes` : undefined,
    placeholder: n.placeholder,
    // the longer code of a row of one-letter boxes may go into the first
    maxLength: n.max && n.max > 1 ? n.max : undefined,
    autoCapitalize: "off",
    autoCorrect: "off",
    spellCheck: false,
    onChange: () => {
      own.current = "typed";
    },
    onBlur: () => write(false),
    className: cx(FIELD, "mt-0.5 block w-full aria-disabled:opacity-50"),
  };
  return (
    <div>
      <label htmlFor={id} className="font-medium">
        {n.name || t("Field without a label") + (n.hint ? ` (${n.hint})` : "")}
      </label>
      {n.lines ? (
        <textarea {...shared} rows={3} />
      ) : (
        <input
          {...shared}
          type={n.type === "range" ? "number" : TYPES.has(n.type) ? n.type : "text"}
          autoComplete={FILLS[n.purpose] ?? "off"}
          inputMode={n.inputmode as "numeric" | undefined}
          min={n.min}
          max={n.upto}
          step={n.step}
          onKeyDown={(e) => {
            if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
            e.preventDefault();
            write(true);
          }}
        />
      )}
      <Notes id={`${id}-notes`} n={n} extra={extra} />
    </div>
  );
}

function Tick({ n }: { n: TickNode }) {
  const act = useContext(ActContext);
  const t = useT();
  const id = useId();
  const el = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (el.current) el.current.indeterminate = n.checked === "mixed";
  }, [n.checked]);
  return (
    <div>
      <label className="flex items-start gap-2">
        <input
          ref={el}
          type={n.k === "radio" ? "radio" : "checkbox"}
          role={n.k === "switch" ? "switch" : undefined}
          name={n.group}
          data-page={n.id}
          checked={n.checked === true}
          aria-disabled={n.disabled || undefined}
          aria-required={(n.k !== "radio" && n.required) || undefined}
          aria-invalid={n.invalid || undefined}
          aria-describedby={n.desc || n.invalid ? `${id}-notes` : undefined}
          className="mt-1.5 h-4 w-4 shrink-0"
          onChange={() => {
            if (!n.disabled) void act({ action: "click", ref: n.id }, true);
          }}
        />
        <span>{n.name || t("Box without a label")}</span>
      </label>
      <Notes id={`${id}-notes`} n={n} />
    </div>
  );
}

function Choice({ n }: { n: SelectNode }) {
  const act = useContext(ActContext);
  const t = useT();
  const id = useId();
  const picked = n.options.filter((o) => o.selected).map((o) => String(o.v));
  // groups as the page has them, in its order
  const groups: Array<{ name: string; options: SelectNode["options"] }> = [];
  for (const o of n.options) {
    const last = groups[groups.length - 1];
    if (last && last.name === (o.group ?? "")) last.options.push(o);
    else groups.push({ name: o.group ?? "", options: [o] });
  }
  const option = (o: SelectNode["options"][number]) => (
    <option key={o.v} value={o.v} disabled={o.disabled}>
      {o.label}
    </option>
  );
  return (
    <div>
      <label htmlFor={id} className="font-medium">
        {n.name || t("List without a label") + (n.hint ? ` (${n.hint})` : "")}
      </label>
      <select
        id={id}
        data-page={n.id}
        multiple={n.multiple}
        value={n.multiple ? picked : (picked[0] ?? "")}
        aria-disabled={n.disabled || undefined}
        aria-required={n.required || undefined}
        aria-invalid={n.invalid || undefined}
        aria-describedby={n.desc || n.invalid ? `${id}-notes` : undefined}
        className={cx(FIELD, "mt-0.5 block w-full aria-disabled:opacity-50")}
        onChange={(e) => {
          if (!n.disabled) void act({ action: "select", ref: n.id, values: Array.from(e.target.selectedOptions, (o) => Number(o.value)) }, true);
        }}
      >
        {groups.map((g) =>
          g.name ? (
            <optgroup key={`${g.name}${g.options[0].v}`} label={g.name}>
              {g.options.map(option)}
            </optgroup>
          ) : (
            g.options.map(option)
          ),
        )}
      </select>
      <Notes id={`${id}-notes`} n={n} />
    </div>
  );
}
