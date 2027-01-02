import { ArrowUp, ChevronDown, FileText, Loader2, Menu, MessageSquarePlus, Monitor, MonitorSmartphone, Moon, Phone, Plus, Smartphone, Square, Table2, Trash2, Wand2, X } from "lucide-react";
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { announce } from "../announce";
import { api, fileUrl } from "../api";
import { AllowanceHeadsUp } from "../components/AllowanceWays";
import { chatHeadings, headingLabel, headingShift, newDay } from "../chat-headings";
import { cloudRetryTarget } from "../cloud-retry";
import { allowTarget, type AllowInternet } from "../allow-internet";
import { ConfirmError, confirmByHand, whyNot } from "../confirm";
import { AvatarOptionsCard } from "../components/AvatarOptionsCard";
import { pagePreferred, preferPage } from "../browser-page";
import { BrowserPageSheet } from "../components/BrowserPage";
import { BrowserViewer } from "../components/BrowserViewer";
import { BusyDot } from "../components/ChatsDrawer";
import { MicButton, useDictation } from "../components/Dictation";
import { Answers } from "../components/Answers";
import { ApprovalCard, ArtifactCard, BrowserCard, HandsCard, HoldCard, Notice, QuestionCard, ToolChip } from "../components/Cards";
import { IntroLines, NamingCard } from "../components/FirstConversation";
import { Markdown, splitBlocks } from "../components/Markdown";
import { MuseHeader, MuseRoundButton } from "../components/MuseHeader";
import { ChatModelSheet } from "../components/ChatModelSheet";
import { MoreMenu } from "../components/TabHeader";
import { goToMessage, ReplyBar, ReplyButton, ReplyLine } from "../components/Reply";
import { Suggestions, useSuggestions, type Suggestion } from "../components/Suggestions";
import { UnsentMessages, UnsentNote } from "../components/Unsent";
import { CallButton } from "../components/Call";
import { KeptRecordings, ReadAloudButton, RecordingBar, useRecordingHere, VoiceBubble, VoiceButton } from "../components/Voice";
import { focusLost } from "../components/useLayer";
import { stripNamingFence } from "../fences";
import { chatTitle, localDetail, localLabel, num, useLocale, useT } from "../i18n";
import { mentionSuggestions, mentionTarget } from "../mention";
import { WORKING_TTL_MS } from "../presence";
import { setReply, takeReply, useReply } from "../replying";
import { useStore, type Stream } from "../store";
import type { AssistantEvent, AttachmentInfo, HubDevice, ReplyTo, SkillInfo, ThreadMeta, TimelineEvent, UserEvent, WorkingPresence } from "../types";
import { cx, timeDivider, timeShort } from "../util";
import { MuseSheet } from "./MuseSheet";
import { noteStopped, StopAskCard, Thumbs, useStopAsk } from "../components/Feedback";
import { useShowSteps } from "../steps";
import { cannotRecord } from "../voice/microphone";
import { useCall } from "../voice/calling";
import { player } from "../voice/player";
import { useReadAnswers } from "../voice/reading";

export function ChatScreen({ drafts, fileDrafts }: { drafts: Map<string, string>; fileDrafts?: Map<string, AttachmentInfo[]> }) {
  const { state, send, sendViaCloud, sendViaInternet, decide, loadEvents, openFile, toast, setDrawer, setTab, dispatch } = useStore();
  const t = useT();
  const { profile, status, activeThread, threads } = state;
  // undefined until the first fetch for this thread has returned — don't flash the empty state
  const loaded = state.events[activeThread];
  const events = useMemo(() => loaded ?? [], [loaded]);
  const eventsLoaded = loaded !== undefined;
  const stream = state.streams[activeThread];
  const thread = threads.find((t) => t.id === activeThread);
  const canSpeak = !!state.settings?.voice?.speak;
  const reading = useReadAnswers(activeThread, events, eventsLoaded, canSpeak);
  // what is said there is not told a second time, by a voice the microphone would hear
  const onCall = useCall().thread === activeThread;
  // Escape ends what is read aloud or played, unless something else on the page took it
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && player.now()) player.stop();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const [activityOpen, setActivityOpen] = useState(false);
  const [modelOpen, setModelOpen] = useState(false);
  // the browser card being watched (or driven) full-screen
  const [browserView, setBrowserView] = useState<string | null>(null);
  // the same page as controls instead of a picture; the last view chosen here opens first
  const [browserPage, setBrowserPage] = useState(false);
  const showPage = (on: boolean) => {
    preferPage(on);
    setBrowserPage(on);
  };
  const lastBrowser = events.filter((e) => e.type === "browser").pop()?.id;
  const name = profile?.name ?? "Puck";
  // a chat addressed to another device: is that device still on the hub?
  const deviceOnline = thread?.device ? (state.hub?.devices.find((d) => d.id === thread.device)?.online ?? null) : null;
  // another device of the account is working on this chat (C9): the quiet line under its message
  const working = useLiveWorking(state.working[activeThread]);

  const listRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const stickToBottom = useRef(true);
  // where the reader was when earlier messages were asked for, until those have arrived
  const readingAt = useRef<{ thread: string; first: string; height: number; top: number; focus: boolean } | null>(null);
  const [showJump, setShowJump] = useState(false);
  // away from the latest message by any amount: the top edge fades into the canvas
  const [scrolledUp, setScrolledUp] = useState(false);
  const [loadingEarlier, setLoadingEarlier] = useState(false);

  // The header lies over the list as a scrim rather than above it, so the conversation scrolls
  // under the face and dissolves. The list keeps the header's height clear at its top, measured
  // here because the header grows with the chip under the name tag and the safe area.
  const headerRef = useRef<HTMLDivElement>(null);
  const [headerHeight, setHeaderHeight] = useState(0);
  useLayoutEffect(() => {
    const el = headerRef.current;
    if (!el) return;
    setHeaderHeight(el.offsetHeight);
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setHeaderHeight(el.offsetHeight));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // The first conversation (contract C4), when it is bound to this chat: the runtime's state,
  // the opening lines it speaks, the chooser. `fr` is null on an older runtime.
  const fr = state.firstrun;
  const bound = !!fr && fr.phase !== "none" && fr.session_id === activeThread;
  const locale = useLocale();
  const lang = locale === "zh-CN" ? "zh" : locale === "de" ? "de" : "en";
  const [intro, setIntro] = useState<{ lang: string; lines: string[] } | null>(null);
  useEffect(() => {
    if (!bound || intro?.lang === lang) return;
    let live = true;
    api
      .firstrun(lang)
      .then((v) => live && v.intro && setIntro({ lang, lines: v.intro }))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [bound, lang, intro?.lang]);
  const pickName = (picked: string) => {
    api
      .firstrunPick(picked)
      .then(() => send(activeThread, picked))
      .catch((e: Error) => toast(e.message || t("Could not send")));
  };
  // the stop the activity sheet offers, from the composer: end the run in progress and
  // drop what was queued behind it; ok:false means the race went to the run finishing
  const stopActive = async () => {
    try {
      const r = await api.stopThread(activeThread);
      if (!r.ok) toast(t("Nothing to stop"));
      else noteStopped(activeThread);
    } catch (e) {
      toast((e as Error).message);
    }
  };
  const stopAsk = useStopAsk(activeThread);
  // The newest finished reply, the one the thumbs go under (a reply voted on earlier keeps
  // its mark): the last bubble with words, with nothing of the person's after it, once the
  // run has ended. A quiet background line is not a reply.
  const newestReplyId = useMemo(() => {
    if (thread?.busy || stream) return null;
    for (let i = events.length - 1; i >= 0; i--) {
      const e = events[i];
      if (e.type === "assistant") return e.text && !e.quiet ? e.id : null;
      if (e.type === "user") return null;
    }
    return null;
  }, [events, thread?.busy, stream]);

  // Pinned to the bottom while the person is there (within 120px of it); the *Latest* pill
  // only once they have scrolled more than 400px away. The pin is redone whenever the list
  // or its content changes size (a bubble finding its height, an image or a code block
  // arriving after the render, the window resized): the first version pinned once per
  // event and left the gap that opened afterwards, so the view sat short of the bottom and
  // the pill showed with nobody having scrolled.
  const pin = useCallback(() => {
    const el = listRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    setShowJump(false);
    setScrolledUp(false);
  }, []);

  const measure = useCallback(() => {
    const el = listRef.current;
    if (!el) return;
    const gap = el.scrollHeight - el.scrollTop - el.clientHeight;
    stickToBottom.current = gap < 120;
    if (readingAt.current) readingAt.current.top = el.scrollTop;
    setShowJump(gap > 400);
    setScrolledUp(gap > 8);
  }, []);

  // Earlier messages arrive above what is being read: the view stays on the message it was on,
  // and a screen reader that pressed the button lands on that message's heading, with the
  // older ones above it.
  const loadEarlier = () => {
    const el = listRef.current;
    const first = events[0]?.id;
    const content = contentRef.current;
    if (loadingEarlier || !el || !content || !first) return;
    readingAt.current = { thread: activeThread, first, height: content.offsetHeight, top: el.scrollTop, focus: el.contains(document.activeElement) };
    setLoadingEarlier(true);
    void loadEvents(activeThread, first).finally(() => setLoadingEarlier(false));
  };
  useLayoutEffect(() => {
    const was = readingAt.current;
    const el = listRef.current;
    // the messages alone: the *Latest* pill comes and goes in the same list
    const content = contentRef.current;
    if (!was || !el || !content) return;
    if (was.first === events[0]?.id) {
      was.height = content.offsetHeight; // something was added at the end in the meantime
      return;
    }
    readingAt.current = null;
    if (was.thread !== activeThread || !events.some((e) => e.id === was.first)) return;
    stickToBottom.current = false;
    if (was.focus) {
      // the message may have turned out to continue an answer: then that answer's heading
      let heading: HTMLElement | null = null;
      for (const e of events) {
        heading = document.getElementById(`message-${e.id}`) ?? heading;
        if (e.id === was.first) break;
      }
      heading?.focus({ preventScroll: true });
    }
    el.scrollTop = was.top + content.offsetHeight - was.height;
    measure();
  }, [events, stream?.text, activeThread, measure]);
  useEffect(() => {
    if (!loadingEarlier) readingAt.current = null; // the load failed or brought nothing
  }, [loadingEarlier]);

  // a chat opens at its latest message whatever the previous chat's position was; the pill
  // of the previous chat never carries over
  const shownThread = useRef<string | null>(null);
  useLayoutEffect(() => {
    if (shownThread.current !== activeThread) {
      shownThread.current = activeThread;
      stickToBottom.current = true;
    }
    if (stickToBottom.current) pin();
  }, [events, stream?.text, stream?.reasoning, activeThread, pin]);

  useEffect(() => {
    const el = listRef.current;
    const content = contentRef.current;
    if (!el || !content || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      // the list grew while earlier messages are on their way: not by them, so not theirs to make up for
      if (readingAt.current) readingAt.current.height = content.offsetHeight;
      if (stickToBottom.current) pin();
      else measure();
    });
    ro.observe(el);
    ro.observe(content);
    return () => ro.disconnect();
  }, [pin, measure]);

  // a search led to a message here. Not before the drawer it was found in has given the focus back
  const { jump } = state;
  useEffect(() => {
    if (jump?.thread !== activeThread || !events.some((e) => e.id === jump.event)) return;
    stickToBottom.current = false;
    goToMessage(events, jump.event);
    dispatch({ type: "landed" });
  }, [jump, events, activeThread, dispatch]);

  const jumpToBottom = () => {
    const el = listRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  };

  const waitingHere = state.pendingApprovals.filter((a) => a.thread === activeThread).length;
  // The status under the name is about this chat; what waits in other chats is under Tasks.
  const statusLine = useMemo(() => {
    const here = !status.thread || status.thread === activeThread;
    if (waitingHere > 0 && !(here && status.state === "working")) {
      return waitingHere > 1 ? t("{n} approvals waiting for you", { n: waitingHere }) : t("1 approval waiting for you");
    }
    // Idle shows nothing under the name, as on the phone: the tag is just the name.
    if (!here) return thread?.busy ? t("On it") : undefined;
    if (status.state === "idle" && !thread?.busy) return undefined;
    if (status.detail) return status.detail;
    if (status.state === "waiting") return t("Waiting for you");
    // Between steps the line names the job, not a state of mind: "On it: book the table".
    const brief = requestBrief(events);
    return brief ? t("On it: {request}", { request: brief }) : t("On it");
  }, [status, thread, activeThread, waitingHere, events, t]);

  const pendingApprovals = events.filter((e) => e.type === "approval" && e.status === "pending").length;
  // the steps (tool chips) stay out of the chat unless asked for; everything else always shows
  const steps = useShowSteps();
  // the reply being written sits in the list under the id it will keep, so its heading and
  // its words stay the same elements when it is finished
  const live = stream && (stream.text || stream.reasoning) && !events.some((e) => e.id === stream.id) ? stream : null;
  const withLive = useMemo(
    () => (live ? [...events, { type: "assistant", id: live.id, ts: live.ts ?? "", thread: activeThread, text: live.text, reasoning: live.reasoning } satisfies AssistantEvent] : events),
    [events, live, activeThread],
  );
  const shown = useMemo(() => (steps ? withLive : withLive.filter((e) => e.type !== "tool")), [withLive, steps]);
  const headings = useMemo(() => chatHeadings(withLive), [withLive]);
  // *Use nanoMuse Cloud this time* under a failed turn of one's own model (see cloud-retry.ts)
  const cloudRetryCtx = { signedIn: Boolean(state.hub?.account.signed_in), chatOnCloud: Boolean(state.settings?.llm.cloud), deviceChat: Boolean(thread?.device) };
  const cloudRetryFor = (i: number): (() => Promise<void>) | undefined => {
    const target = cloudRetryTarget(shown, i, cloudRetryCtx);
    return target ? () => sendViaCloud(activeThread, target.text, target.files, target.about) : undefined;
  };
  // a model at home did not answer, and one on the internet may only when it is allowed
  const allowFor = (i: number): AllowInternet | undefined => {
    const target = allowTarget(shown, i, Boolean(thread?.device));
    if (!target) return undefined;
    const again = target.again;
    const send = again ? () => sendViaInternet(activeThread, again.text, again.files, again.about) : undefined;
    return {
      once: send,
      always: async () => {
        const page = await api.changeModelsPage({ op: "standin_internet", allow: true });
        if (page.error) throw new Error(page.error.detail || page.error.code);
        await send?.();
      },
    };
  };
  // files made in this chat: a reply that names one ("saved to `plan.md`") opens it on tap
  const files = useMemo(
    () => Array.from(new Set(events.flatMap((e) => (e.type === "artifact" ? [e.path] : [])))),
    [events],
  );

  return (
    <div className="relative flex h-full flex-col">
      <h1 className="sr-only">{thread && thread.id !== "main" ? chatTitle(thread.title) : t("Chat with {name}", { name })}</h1>
      {/* Muse's header: the face on its disc, the name tag with what it is doing, the round hamburger
          and menu. A scrim over the list, which scrolls under it; no bar and no line below it. */}
      <div ref={headerRef} className="pointer-events-none absolute inset-x-0 top-0 z-10">
        <MuseHeader
          scrim
          profile={profile}
          status={status}
          name={name}
          statusLine={statusLine}
          statusTone={status.state === "idle" && !thread?.busy ? "muted" : "accent"}
          spinning={((status.state === "working" && status.thread === activeThread) || !!thread?.busy) && waitingHere === 0}
          onAvatar={() => setActivityOpen(true)}
          leading={
            <MuseRoundButton onClick={() => setDrawer(true)} label={t("Chats")} dot={threads.length > 1 && activeThread !== "main"} className="wide:invisible">
              <Menu size={22} />
            </MuseRoundButton>
          }
          trailing={
            <>
              {thread && !thread.device && <CallButton thread={activeThread} />}
              <MoreMenu actions={[...(thread?.device ? [] : [{ label: t("Model for this chat"), onClick: () => setModelOpen(true) }]), { label: t("Coding agents"), onClick: () => setTab("coding") }]} />
            </>
          }
          under={
            thread && thread.id !== "main" ? (
              thread.device ? (
                <span className="flex max-w-full items-center gap-1 rounded-full bg-accent/12 px-2.5 py-0.5 text-[11.5px] font-medium text-accent">
                  {deviceOnline === false ? <span className="h-1.5 w-1.5 rounded-full bg-border" /> : <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />}
                  <span className="truncate">{t("on {device}", { device: thread.device_name || thread.device })}</span>
                </span>
              ) : thread.remote_from ? (
                <span className="flex max-w-full items-center gap-1 rounded-full bg-surface-2 px-2.5 py-0.5 text-[11.5px] font-medium text-fg/80">
                  <MonitorSmartphone size={11} /> <span className="truncate">{t("from {device}", { device: thread.remote_from.name })}</span>
                </span>
              ) : (
                <span className="truncate rounded-full bg-surface-2 px-2.5 py-0.5 text-[11.5px] font-medium text-fg/80">{chatTitle(thread.title)}</span>
              )
            ) : undefined
          }
        />
      </div>
      {/* while reading older messages the top edge fades fully into the canvas, under the header */}
      <div aria-hidden className="list-fade-top pointer-events-none absolute inset-x-0 top-0 z-[5] h-20" style={{ opacity: scrolledUp ? 1 : 0 }} />

      {/* Timeline */}
      <div ref={listRef} onScroll={measure} style={{ scrollPaddingTop: headerHeight }} className="relative flex-1 overflow-y-auto px-3 pb-3">
        <div ref={contentRef} className="space-y-2.5">
          {/* the room the header takes; the first message starts under it, not behind it */}
          <div aria-hidden style={{ height: headerHeight }} />
          {state.hasMore[activeThread] && events.length > 0 && (
            <div className="flex justify-center">
              <button
                type="button"
                aria-disabled={loadingEarlier}
                className="text-[12.5px] text-accent px-3 py-1 rounded-full bg-surface-2 aria-disabled:opacity-50"
                onClick={loadEarlier}
              >
                {t("Load earlier messages")}
              </button>
            </div>
          )}
          {/* The first conversation's opening, where the history begins: the app speaks first */}
          {bound && eventsLoaded && !state.hasMore[activeThread] && intro && <IntroLines lines={intro.lines} name={name} />}
          {eventsLoaded && events.length === 0 && !stream && !bound && !state.unsent.some((m) => m.thread === activeThread) && (
            <EmptyChat
              name={name}
              device={thread?.device ? thread.device_name || thread.device : undefined}
              onSend={(text) => send(activeThread, text).catch((e: Error) => toast(e.message || t("Could not send")))}
            />
          )}
          {shown.map((ev, i) => (
            <EventView
              key={ev.id}
              event={ev}
              prev={shown[i - 1]}
              streaming={ev.id === live?.id}
              heading={headings.has(ev.id) ? headingLabel(ev, headings.get(ev.id)!, name) : undefined}
              name={name}
              onDecide={(approved, reason) =>
                (approved && ev.type === "approval" && ev.by_hand ? confirmByHand(ev.id) : Promise.resolve("plain"))
                  .then((how) => (how === "plain" ? decide(ev.id, approved, reason) : undefined))
                  .catch((e: Error) => toast(e instanceof ConfirmError ? whyNot(e, t) : e.message || t("Could not send decision")))
              }
              onOpenFile={openFile}
              onOpenBrowser={(id) => {
                setBrowserView(id);
                setBrowserPage(pagePreferred());
              }}
              onOpenPage={() => setBrowserPage(true)}
              files={files}
              onCloudRetry={cloudRetryFor(i)}
              allow={allowFor(i)}
              thread={activeThread}
              newestReplyId={newestReplyId}
              canSpeak={canSpeak}
              held={reading.private.has(ev.id)}
              canReply={!thread?.device && ev.id !== live?.id}
            />
          ))}
          <UnsentMessages thread={activeThread} />
          <LiveReply stream={stream} name={name} aloud={reading.aloud || onCall} />
          {(thread?.busy || status.state !== "idle") && !(stream?.text || stream?.reasoning) && status.state !== "waiting" && (
            <TypingIndicator label={thread?.queued ? t("{n} queued", { n: thread.queued }) : undefined} />
          )}
          {/* the chooser for the agent's name, under the latest reply, until a pick or a typed name */}
          {bound && fr.phase === "ask_agent_name" && !thread?.busy && (
            <NamingCard chips={fr.chips} chosen={fr.chosen} onPick={pickName} />
          )}
          {/* A message written on another device is never this device's unfinished turn (C9):
              nothing here ever offers to continue it. While that device works, this says so. */}
          {working && !thread?.busy && <WorkingLine who={working} />}
          {/* the person pressed Stop a moment ago: one question, why, until answered, skipped or stale */}
          {stopAsk && !thread?.busy && <StopAskCard ask={stopAsk} className="mx-1 my-2" />}
        </div>
        {showJump && (
          <button
            type="button"
            onClick={jumpToBottom}
            className="sticky bottom-2 left-1/2 -translate-x-1/2 rounded-full bg-ink text-ink-fg shadow px-3 py-1.5 text-[12.5px] font-medium flex items-center gap-1"
          >
            <ChevronDown size={14} /> {t("Latest")}
            {pendingApprovals ? ` · ${pendingApprovals > 1 ? t("{n} approvals", { n: pendingApprovals }) : t("1 approval")}` : ""}
          </button>
        )}
      </div>

      <AllowanceHeadsUp />
      <Composer
        key={activeThread}
        thread={activeThread}
        drafts={drafts}
        fileDrafts={fileDrafts}
        name={name}
        busy={!!thread?.busy && pendingApprovals === 0}
        waiting={events.some((e) => (e.type === "question" && e.status === "pending") || (e.type === "assistant" && !!e.ask?.open && !thread?.busy))}
        onStop={stopActive}
        onSend={(text, files, about) =>
          send(activeThread, text, files, about).catch((e: Error) => {
            toast(e.message || t("Could not send"));
            throw e;
          })
        }
      />

      <ChatModelSheet chat={activeThread} open={modelOpen} onClose={() => setModelOpen(false)} />
      <MuseSheet open={activityOpen} onClose={() => setActivityOpen(false)} />
      {browserPage ? (
        <BrowserPageSheet
          key={activeThread}
          thread={activeThread}
          onClose={() => {
            setBrowserPage(false);
            setBrowserView(null);
          }}
          onPicture={
            lastBrowser
              ? () => {
                  setBrowserView(browserView ?? lastBrowser);
                  showPage(false);
                }
              : undefined
          }
        />
      ) : (
        browserView && <BrowserViewer thread={activeThread} eventId={browserView} onClose={() => setBrowserView(null)} onPage={() => showPage(true)} />
      )}
    </div>
  );
}

// ------------------------------------------------------------------ pieces
/** The heading a screen reader jumps to; the bubble's side and shape say the same to the eye. */
function MessageHeading({ id, children }: { id: string; children: ReactNode }) {
  return (
    <h3 id={`message-${id}`} tabIndex={-1} className="sr-only">
      {children}
    </h3>
  );
}

function EventView({
  event,
  prev,
  streaming,
  heading,
  name,
  onDecide,
  onOpenFile,
  onOpenBrowser,
  onOpenPage,
  files,
  onCloudRetry,
  allow,
  thread,
  newestReplyId,
  canSpeak,
  held = false,
  canReply = false,
}: {
  event: TimelineEvent;
  prev?: TimelineEvent;
  /** the reply is still being written */
  streaming?: boolean;
  /** the words of the heading over it, when it starts a message */
  heading?: string;
  name: string;
  onDecide: (approved: boolean, reason?: string) => void | Promise<void>;
  onOpenFile: (path: string, title?: string) => void;
  onOpenBrowser: (id: string) => void;
  onOpenPage: () => void;
  files: readonly string[];
  /** a failed turn's *Use nanoMuse Cloud this time*, when it applies */
  onCloudRetry?: () => Promise<void>;
  /** under the notice that a model at home did not answer: let one on the internet do it */
  allow?: AllowInternet;
  /** the chat this list is of, and the reply the thumbs go under (none while a run is on) */
  thread?: string;
  newestReplyId?: string | null;
  /** a voice is chosen on the page Models; `held`: this answer was not read by itself */
  canSpeak?: boolean;
  held?: boolean;
  /** not in a chat of another device: what is answered is known here alone */
  canReply?: boolean;
}) {
  // a small centred time, iMessage style, when the conversation pauses for a while
  const divider = needsDivider(prev, event) ? <TimeDivider ts={event.ts} day={newDay(prev?.ts, event.ts)} /> : null;
  const body = (() => {
    switch (event.type) {
      case "user":
        return <UserBubble event={event} onOpenFile={onOpenFile} />;
      case "assistant":
        if (event.quiet) return <QuietLine text={event.text} about={event.about} ts={event.ts} />;
        return (
          <>
          <AssistantBubble
            text={event.ask?.open ? event.ask.text : event.text}
            reasoning={event.reasoning}
            streaming={streaming}
            continued={!streaming && prev?.type === "assistant"}
            files={files}
            onOpenFile={onOpenFile}
            pictures={event.pictures}
            spoken={event.via === "call"}
            modelUsed={event.model_used}
            stoodIn={event.stood_in}
            aloud={canSpeak && !streaming ? { id: event.id, held } : undefined}
            thumbs={thread && !streaming ? { thread, eventId: event.id, vote: event.feedback ?? "", newest: event.id === newestReplyId } : undefined}
          />
          {event.ask && thread && <Answers event={event} thread={thread} />}
          </>
        );
      case "tool":
        return <ToolChip event={event} />;
      case "approval":
        return <ApprovalCard event={event} name={name} onDecide={onDecide} />;
      case "question":
        return <QuestionCard event={event} name={name} />;
      case "notice":
        return <Notice event={event} onCloudRetry={onCloudRetry} allow={allow} />;
      case "artifact":
        return <ArtifactCard event={event} onOpen={onOpenFile} />;
      case "browser":
        return <BrowserCard event={event} onOpen={onOpenBrowser} />;
      case "hands":
        return <HandsCard event={event} name={name} />;
      case "hold":
        return <HoldCard event={event} name={name} onOpenPage={onOpenPage} />;
      case "avatar":
        return <AvatarOptionsCard event={event} name={name} />;
      default:
        return null;
    }
  })();
  if (!body) return null;
  return (
    <>
      {divider}
      {heading && <MessageHeading id={event.id}>{heading}</MessageHeading>}
      {body}
      {canReply && thread && <ReplyButton event={event} thread={thread} />}
    </>
  );
}

const DIVIDER_GAP_MS = 10 * 60 * 1000;

function needsDivider(prev: TimelineEvent | undefined, event: TimelineEvent): boolean {
  if (!event.ts) return false;
  if (!prev?.ts) return true;
  return new Date(event.ts).getTime() - new Date(prev.ts).getTime() >= DIVIDER_GAP_MS;
}

/** The first of a day is that day's heading; the others repeat the time the next message's heading says. */
function TimeDivider({ ts, day }: { ts?: string; day: boolean }) {
  const label = timeDivider(ts);
  if (!label) return null;
  const cls = "pt-2 pb-0.5 text-center text-[11.5px] font-medium text-muted";
  return day ? <h2 className={cls}>{label}</h2> : <div aria-hidden className={cls}>{label}</div>;
}

function UserBubble({ event, onOpenFile }: { event: UserEvent; onOpenFile: (path: string) => void }) {
  const t = useT();
  const files = (event.files ?? []).filter((f) => !f.voice);
  const spoken = !!event.voice || files.length < (event.files?.length ?? 0);
  const pictures = files.filter((f) => f.kind === "image");
  const others = files.filter((f) => f.kind !== "image");
  return (
    <div className="rise flex flex-col items-end pl-12">
      {event.via === "call" ? (
        <span className="mb-1 flex items-center gap-1 text-[11.5px] font-medium text-muted">
          <Phone size={11} /> {t("said on a call")}
        </span>
      ) : event.via ? (
        <span aria-hidden className="mb-1 text-[11.5px] font-medium text-muted">{t("asked from {device}", { device: event.via })}</span>
      ) : event.to_device_name || event.to_device ? (
        <span className="mb-1 flex items-center gap-1 text-[11.5px] font-medium text-accent">
          <MonitorSmartphone size={11} /> {t("to {device}", { device: event.to_device_name || event.to_device || "" })}
        </span>
      ) : (
        (event.via_device_name || event.via_device) && (
          <span aria-hidden className="mb-1 text-[11.5px] font-medium text-muted">{t("From {device}", { device: event.via_device_name || event.via_device || "" })}</span>
        )
      )}
      {event.reply_to && <ReplyLine about={event.reply_to} />}
      {pictures.length > 0 && (
        <div className="mb-1 flex max-w-full flex-wrap justify-end gap-1.5">
          {pictures.map((f) => (
            <button
              key={f.path}
              type="button"
              onClick={() => onOpenFile(f.path)}
              aria-label={f.name}
              className={cx("overflow-hidden rounded-2xl border border-border/60 bg-surface-2 shadow-sm active:scale-[0.98] transition", pictures.length === 1 ? "max-h-64 max-w-[240px]" : "h-28 w-28")}
            >
              <img src={fileUrl(f.path)} alt={f.name} loading="lazy" className={cx("object-cover", pictures.length === 1 ? "max-h-64 w-auto max-w-full" : "h-full w-full")} />
            </button>
          ))}
        </div>
      )}
      {others.map((f) => (
        <button
          key={f.path}
          type="button"
          onClick={() => onOpenFile(f.path)}
          className="mb-1 flex max-w-full items-center gap-2.5 rounded-2xl border border-border bg-surface px-3 py-2 text-left shadow-sm hover:bg-surface-2 active:scale-[0.98] transition"
        >
          <span className="rounded-xl bg-accent/12 p-2 text-accent">{f.kind === "data" ? <Table2 size={17} /> : <FileText size={17} />}</span>
          <span className="min-w-0">
            <span className="block truncate text-[14px] font-medium">{f.name}</span>
            <span className="block text-[11.5px] text-muted">{fileSize(f.size)}</span>
          </span>
        </button>
      ))}
      {spoken && <VoiceBubble event={event} />}
      {event.text && !spoken && (
        <div className="bubble-user max-w-full rounded-[20px] bg-bubble-user px-4 py-2.5 text-bubble-user-fg">
          <div className="md text-[15px] leading-[1.45] whitespace-pre-wrap break-words">{event.text}</div>
        </div>
      )}
    </div>
  );
}

function fileSize(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${num(n / (1024 * 1024), 1)} MB`;
}

/** A file picked in the composer: uploading, uploaded, or failed. */
interface Pending {
  key: string;
  file: File;
  preview: string | null;
  info: AttachmentInfo | null;
  error: string | null;
}

/** The chip of a file the server has already: shared from another app, or kept with the draft. */
function uploaded(info: AttachmentInfo): Pending {
  return { key: `shared-${info.path}`, file: new File([], info.name), preview: info.kind === "image" ? fileUrl(info.path) : null, info, error: null };
}

function chipKind(name: string): "data" | "other" {
  const ext = name.toLowerCase().split(".").pop() ?? "";
  return ["csv", "tsv", "json", "xlsx", "xls"].includes(ext) ? "data" : "other";
}

const ACCEPT = "image/*,.pdf,.txt,.md,.csv,.tsv,.json,.log,.html,.xml,.yaml,.yml,.toml,.ics,.vcf,.xlsx,.xls,.docx";

function AssistantBubble({
  text,
  reasoning,
  streaming,
  continued,
  files,
  onOpenFile,
  pictures,
  spoken,
  modelUsed,
  stoodIn,
  thumbs,
  aloud,
}: {
  text: string;
  reasoning?: string;
  streaming?: boolean;
  continued?: boolean;
  files?: readonly string[];
  /** addresses whose pictures load by themselves */
  pictures?: readonly string[];
  /** said aloud on a call rather than written */
  spoken?: boolean;
  /** *Use nanoMuse Cloud this time*: the account's model this reply came from */
  modelUsed?: string;
  stoodIn?: { model: string; instead: string };
  /** the lightest feedback: two thumbs under the newest reply, the mark kept on one voted on */
  thumbs?: { thread: string; eventId: string; vote: "up" | "down" | ""; newest: boolean };
  /** the button that reads it aloud */
  aloud?: { id: string; held: boolean };
  onOpenFile?: (path: string) => void;
}) {
  // live stream: thinking is open while it streams; a finished bubble keeps it folded
  const [showReasoning, setShowReasoning] = useState(!!streaming);
  useEffect(() => {
    if (!streaming) setShowReasoning(false);
  }, [streaming]);
  const t = useT();
  // the model's block for the app (the first conversation's names) is never shown — not even
  // the half of it a stream has delivered so far
  const blocks = useMemo(() => splitBlocks(stripNamingFence(text, !!streaming)), [text, streaming]);
  const shift = useMemo(() => headingShift(text), [text]);
  if (blocks.length === 0 && !streaming && !reasoning) return null;
  return (
    <div className={cx("rise flex items-end gap-2 pr-10", continued && "-mt-1")}>
      <div className="min-w-0 max-w-full">
        {reasoning && (
          <button type="button" className="mb-1 ml-1 text-[12px] text-muted" onClick={() => setShowReasoning((s) => !s)}>
            {showReasoning ? t("Hide thinking") : t("Show thinking")}
          </button>
        )}
        {reasoning && showReasoning && (
          <div className="mb-1.5 rounded-2xl bg-surface-2/70 px-3 py-2 text-[13px] text-muted whitespace-pre-wrap break-words">
            {reasoning}
          </div>
        )}
        {/* the agent's pills, a step off the canvas: one per block of the reply; code and tables carry their own frame */}
        {blocks.map((b, i) =>
          b.bare ? (
            <div key={i} className="my-1 max-w-full">
              <Markdown text={b.text} files={files} onOpenFile={onOpenFile} shift={shift} pictures={pictures} writing={streaming} />
            </div>
          ) : (
            <div key={i} className={cx("my-1 max-w-[340px] rounded-[20px] bg-bubble-agent px-3.5 py-2.5 wide:max-w-[600px]", spoken && "border border-accent/15")}>
              {spoken && i === 0 && (
                <div className="mb-0.5 flex items-center gap-1 text-[11px] font-medium text-accent/80">
                  <Phone size={10} /> {t("said on a call")}
                </div>
              )}
              <Markdown text={b.text} files={files} onOpenFile={onOpenFile} shift={shift} pictures={pictures} writing={streaming} />
              {streaming && i === blocks.length - 1 && <span className="inline-block w-1.5 h-4 ml-0.5 align-middle bg-accent/70 animate-pulse rounded-sm" />}
            </div>
          ),
        )}
        {blocks.length === 0 && streaming && (
          <div className="my-1 rounded-[20px] bg-bubble-agent px-3.5 py-2.5">
            <span className="inline-block w-1.5 h-4 align-middle bg-accent/70 animate-pulse rounded-sm" />
          </div>
        )}
        {modelUsed && !streaming && <div className="ml-1 text-[11px] text-muted">{t("Answered by Puck Server this time ({model})", { model: modelUsed })}</div>}
        {stoodIn && !streaming && <div className="ml-1 text-[11px] text-muted">{t("Answered by {model}, because {instead} did not answer", stoodIn)}</div>}
        {aloud && !streaming && blocks.length > 0 && <ReadAloudButton {...aloud} text={stripNamingFence(text)} />}
        {thumbs && !streaming && blocks.length > 0 && <Thumbs {...thumbs} />}
      </div>
    </div>
  );
}

/** A background pass that found nothing worth interrupting you for: one muted line, not a bubble. */
function QuietLine({ text, about, ts }: { text: string; about?: string; ts?: string }) {
  const [open, setOpen] = useState(false);
  const t = useT();
  const label = about ? localLabel(about.replace(/^Working on your goal: /, "")) : t("background check");
  return (
    <div className="rise flex justify-center px-6">
      <button type="button" onClick={() => setOpen((o) => !o)} className="max-w-full rounded-2xl px-3 py-1.5 text-[12px] text-muted text-center leading-snug">
        <span className="inline-flex items-center gap-1.5">
          <Moon size={12} /> {t("Checked on {label}: nothing new", { label })}{ts ? ` · ${timeShort(ts)}` : ""}
        </span>
        {open && <span className="block mt-1 text-left whitespace-pre-wrap text-[12.5px]">{text}</span>}
      </button>
    </div>
  );
}

function TypingIndicator({ label }: { label?: string }) {
  const t = useT();
  return (
    <div className="flex items-center gap-2" role="status">
      <div aria-hidden className="rounded-[20px] rounded-bl-md bg-bubble-agent px-3.5 py-2.5 flex items-center gap-1">
        <span className="typing-dot h-2 w-2 rounded-full bg-muted" />
        <span className="typing-dot h-2 w-2 rounded-full bg-muted" />
        <span className="typing-dot h-2 w-2 rounded-full bg-muted" />
      </div>
      <span className="sr-only">{t("On it")}</span>
      {label && <span className="text-[12px] text-muted">{label}</span>}
    </div>
  );
}

/**
 * What a screen reader hears of a streamed reply: one line when the agent starts writing,
 * and the whole reply once it is complete. The tokens in between are not read out; a
 * live region that changed on every token would talk over itself. Sighted readers see the
 * bubble fill as before. `aloud`: Puck's own voice reads it, so it is not said twice.
 */
function LiveReply({ stream, name, aloud }: { stream: Stream | undefined; name: string; aloud: boolean }) {
  const t = useT();
  const [said, setSaid] = useState("");
  // which announcement was made last, so a delta does not repeat it
  const last = useRef<string | null>(null);
  useEffect(() => {
    if (!stream) {
      // a stream dropped without a reply (discarded or empty) leaves nothing to read
      if (last.current?.endsWith(":start")) setSaid("");
      last.current = null;
      return;
    }
    const key = `${stream.id}:${stream.ended ? "end" : "start"}`;
    if (last.current === key) return;
    last.current = key;
    setSaid(!stream.ended ? t("{name} is writing a reply", { name }) : aloud ? "" : stripNamingFence(stream.text));
  }, [stream, name, t, aloud]);
  return (
    <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">
      {said}
    </div>
  );
}

/**
 * The presence line for this chat while it is worth showing (C9): the entry as the store
 * holds it, or null once it is ten minutes old. Re-renders at the moment it expires, so the
 * line goes on its own when the other device never said it was done.
 */
function useLiveWorking(who: WorkingPresence | undefined): WorkingPresence | null {
  const expiresAt = who ? who.at * 1000 + WORKING_TTL_MS : 0;
  // the moment this entry went stale (0 while it is live); set by the timer below
  const [expired, setExpired] = useState(0);
  useEffect(() => {
    if (!expiresAt) return;
    const left = expiresAt - Date.now();
    if (left <= 0) {
      setExpired(expiresAt);
      return;
    }
    const timer = window.setTimeout(() => setExpired(expiresAt), left + 50);
    return () => window.clearTimeout(timer);
  }, [expiresAt]);
  if (!who || expired === expiresAt) return null;
  return who;
}

/** "Pixel 8 is working…" — quiet, under the message the other device is answering. With
 * 0.31 the frame says what the run is doing: the step's own words ride the presence, and
 * a run paused on a question or an approval reads as waiting rather than working. */
export function WorkingLine({ who }: { who: WorkingPresence }) {
  const t = useT();
  const device = who.device_name || who.device;
  const label =
    who.state === "waiting"
      ? t("{device} is waiting for you", { device })
      : who.detail
        ? t("{device} is working: {detail}", { device, detail: who.detail })
        : t("{device} is working…", { device });
  return (
    <div className="flex items-center gap-1.5 px-1 text-[12px] text-muted">
      <Loader2 size={12} className="animate-spin" />
      <span>{label}</span>
    </div>
  );
}

function EmptyChat({ name, device, onSend }: { name: string; device?: string; onSend: (text: string) => void }) {
  const t = useT();
  const starters = device
    ? [t("What is on your screen right now?"), t("Which folder are you in, and what is in it?"), t("Check for updates and tell me what needs a restart")]
    : [
        t("What can you do for me?"),
        t("Plan my week: ask me what's on my plate"),
        t("Research and compare two options for me"),
        t("Set up a long-term goal and track it"),
      ];
  // The face is already in the header above; here the agent speaks, as it does on the phone.
  return (
    <div className="flex flex-col items-center text-center px-6 pt-10 pb-6 gap-3">
      <h2 className="text-[20px] font-semibold">{device ? t("This chat goes to {device}.", { device }) : t("Hi, I'm {name}.", { name })}</h2>
      <p className="text-muted text-[14.5px] leading-snug max-w-sm">
        {device
          ? t("Whatever you ask here, the {name} on {device} does where it is: its shell, its files, its screen. Every step shows up here, and anything that needs an approval asks you here.", { name, device })
          : t("I don't just answer; I get things done: research, plans, files, code, email, long-running goals. Everything I do shows up here, and anything hard to undo waits for your approval.")}
      </p>
      <div className="mt-2 flex flex-wrap justify-center gap-2">
        {starters.map((s) => (
          <button
            key={s}
            type="button"
            onClick={() => onSend(s)}
            className="rounded-full bg-surface-2 px-3.5 py-1.5 text-[13.5px] hover:bg-border/60"
          >
            {s}
          </button>
        ))}
      </div>
    </div>
  );
}

export function Composer({
  name,
  busy,
  waiting,
  onSend,
  onStop,
  drafts,
  fileDrafts,
  thread,
}: {
  drafts?: Map<string, string>;
  fileDrafts?: Map<string, AttachmentInfo[]>;
  thread?: string;
  name: string;
  busy: boolean;
  waiting: boolean;
  onSend: (text: string, files: string[], about?: ReplyTo) => Promise<void>;
  onStop?: () => Promise<void>;
}) {
  const { state, draft, draftFiles, toast } = useStore();
  const [text, setText] = useState(() => thread ? drafts?.get(thread) ?? "" : "");
  useEffect(() => {
    if (!thread || !drafts) return;
    if (text) drafts.set(thread, text);
    else drafts.delete(thread);
  }, [drafts, text, thread]);
  const about = useReply(thread);
  const aboutId = useId();
  const [sending, setSending] = useState(false);
  const [stopping, setStopping] = useState(false);
  // a voice message, when a model here turns speech into words; without one the browser's own
  // dictation stays. A chat that belongs to another device takes no recordings.
  const voice = !!thread && !!state.settings?.voice?.listen && !cannotRecord() && !state.threads?.find((th) => th.id === thread)?.device;
  const recording = useRecordingHere(thread) && voice;
  // voice input: the words recognised so far replace what dictation put in the box, after
  // whatever was typed before the mic was tapped
  const typedBefore = useRef("");
  const dictation = useDictation(
    useCallback((final: string, interim: string) => {
      const lead = typedBefore.current;
      const sep = lead && !/\s$/.test(lead) ? " " : "";
      setText(lead + sep + final + interim);
    }, []),
    useCallback((message: string) => toast(message), [toast]),
  );
  const toggleDictation = () => {
    if (!dictation.listening) typedBefore.current = text;
    dictation.toggle();
  };
  const [skills, setSkills] = useState<SkillInfo[]>([]);
  const [pending, setPending] = useState<Pending[]>(() => (thread ? fileDrafts?.get(thread) ?? [] : []).map(uploaded));
  // files that are on the server are part of the draft; one still on its way is not
  useEffect(() => {
    if (!thread || !fileDrafts) return;
    const infos = pending.flatMap((p) => (p.info ? [p.info] : []));
    if (infos.length) fileDrafts.set(thread, infos);
    else fileDrafts.delete(thread);
  }, [fileDrafts, pending, thread]);
  // the chat was left while a file was going up: it waits in that chat's draft
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
    };
  }, []);

  // files shared from another app on the phone: uploaded already, they only need chips
  useEffect(() => {
    if (!state.draftFiles) return;
    const items: Pending[] = state.draftFiles.map(uploaded);
    setPending((cur) => [...cur.filter((p) => !items.some((i) => i.key === p.key)), ...items].slice(0, 10));
    draftFiles(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.draftFiles]);
  const ref = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const t = useT();

  // previews are object URLs; let them go when the chip goes (remove, a sent message) and
  // whatever is still waiting when the composer goes away
  const revoke = (items: Pending[]) =>
    items.forEach((p) => p.preview?.startsWith("blob:") && URL.revokeObjectURL(p.preview));
  const pendingRef = useRef<Pending[]>([]);
  useEffect(() => {
    pendingRef.current = pending;
  }, [pending]);
  useEffect(() => () => revoke(pendingRef.current), []);

  // the desktop's quick-chat shortcut: the window is up, the cursor goes here
  useEffect(() => {
    const focus = () => ref.current?.focus();
    window.addEventListener("nanomuse:quick-chat", focus);
    return () => window.removeEventListener("nanomuse:quick-chat", focus);
  }, []);

  const addFiles = (list: FileList | File[]) => {
    const files = Array.from(list).slice(0, Math.max(0, 10 - pending.length));
    if (files.length === 0) return;
    const items: Pending[] = files.map((file) => ({
      key: `${file.name}-${file.size}-${file.lastModified}-${Math.random().toString(36).slice(2, 7)}`,
      file,
      preview: file.type.startsWith("image/") ? URL.createObjectURL(file) : null,
      info: null,
      error: null,
    }));
    setPending((cur) => [...cur, ...items]);
    upload(items);
  };
  const upload = (items: Pending[]) => {
    for (const item of items) {
      api.upload(item.file)
        .then((info) => {
          if (here.current) setPending((cur) => cur.map((p) => (p.key === item.key ? { ...p, info } : p)));
          else if (thread) fileDrafts?.set(thread, [...(fileDrafts.get(thread) ?? []), info]);
        })
        .catch((e: Error) => {
          const why = e.message ? localDetail(e.message) : t("Upload failed");
          setPending((cur) => cur.map((p) => (p.key === item.key ? { ...p, error: why } : p)));
          toast(why);
        });
    }
  };
  const again = (item: Pending) => {
    setPending((cur) => cur.map((p) => (p.key === item.key ? { ...p, error: null } : p)));
    upload([item]);
    ref.current?.focus();
  };
  const remove = (key: string) => {
    revoke(pending.filter((p) => p.key === key));
    setPending((cur) => cur.filter((p) => p.key !== key));
    ref.current?.focus();
  };
  const uploading = pending.some((p) => !p.info && !p.error);
  const attached = pending.flatMap((p) => (p.info ? [p.info.path] : []));

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [text]);

  // text handed over from another screen (a skill's "Use" button)
  useEffect(() => {
    if (state.draft === null) return;
    const incoming = state.draft;
    setText((existing) => existing.trim() && existing !== incoming ? `${existing}\n\n${incoming}` : incoming);
    draft(null);
    const el = ref.current;
    if (el) {
      el.focus();
      requestAnimationFrame(() => el.setSelectionRange(el.value.length, el.value.length));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.draft]);

  // "/" at the start of the message offers the skills; the list is small and cached
  const skillsOn = state.settings?.skills?.enabled !== false;
  useEffect(() => {
    if (!skillsOn) return;
    // the version moves when a skill is saved: a slower earlier answer must not land
    // over a newer one's list, and a failed refresh keeps the list it has — an empty
    // menu would say the skills are gone when they are not
    let alive = true;
    api.skills()
      .then((d) => {
        if (alive) setSkills(d.skills.filter((sk) => sk.enabled));
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [skillsOn, state.skillsVersion]);
  const slash = /^\/([a-z0-9-]*)$/i.exec(text);
  const matches = skillsOn && slash ? skills.filter((sk) => sk.name.startsWith(slash[1].toLowerCase())).slice(0, 6) : [];
  const pick = (sk: SkillInfo) => {
    setText(`/${sk.name} `);
    ref.current?.focus();
  };
  // "@" at the start names another device of the account: the turn runs there (contract C7 rule 8)
  const hubDevices = state.hub?.devices ?? [];
  const mentions = mentionSuggestions(text, hubDevices);
  const target = mentions.length === 0 ? mentionTarget(text, hubDevices) : null;
  const pickDevice = (d: HubDevice) => {
    setText(`@${d.name} `);
    ref.current?.focus();
  };
  const offered: Suggestion[] = matches.length
    ? matches.map((sk) => ({ id: sk.name, name: `/${sk.name}`, detail: sk.description, icon: <Wand2 size={16} />, pick: () => pick(sk) }))
    : mentions.map((d) => ({
        id: d.id,
        name: `@${d.name}`,
        detail: d.online ? t("Runs this there and reports back") : t("Offline"),
        icon: d.kind === "computer" ? <Monitor size={16} /> : <Smartphone size={16} />,
        pick: () => pickDevice(d),
      }));
  const suggestions = useSuggestions(offered);

  // while the agent works with an empty box, the send disc becomes a stop disc: the same
  // stop the activity sheet offers, one tap closer. Text in the box keeps send — what is
  // sent while busy is queued and picked up, not lost.
  const canStop = busy && !!onStop && !text.trim() && attached.length === 0 && !uploading && !sending;
  const stop = () => {
    if (!onStop || stopping) return;
    setStopping(true);
    onStop().finally(() => setStopping(false));
  };

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const trimmed = text.trim();
    if (uploading) {
      toast(t("A file is still being uploaded."));
      return;
    }
    // without this the message would go out and leave the file behind, unsaid
    const broken = pending.find((p) => p.error);
    if (broken) {
      toast(t("“{name}” was not uploaded. Try it again or remove it, then send.", { name: broken.file.name }));
      return;
    }
    if ((!trimmed && attached.length === 0) || sending) return;
    if (dictation.listening) dictation.stop();
    // the draft leaves the box at once (it feels sent) and comes back if sending failed
    const files = pending;
    setSending(true);
    setText("");
    setPending([]);
    ref.current?.focus();
    const answered = thread ? takeReply(thread) : undefined;
    onSend(trimmed, attached, ...(answered ? [answered] : []))
      .then(() => revoke(files))
      .catch(() => {
        if (thread && answered) setReply(thread, answered);
        setText((cur) => cur || trimmed);
        setPending((cur) => (cur.length ? cur : files));
      })
      .finally(() => setSending(false));
  };

  return (
    <form onSubmit={submit} className="shrink-0 bg-bg px-3 pt-1.5 pb-1">
      {busy && !waiting && (
        <div className="px-2 pb-1 text-[12px] text-muted">{t("{name} is working; anything you send now is picked up right away.", { name })}</div>
      )}
      <Suggestions label={matches.length ? t("Skills") : t("Devices")} list={suggestions} />
      {target && (
        <div className="flex items-center gap-1.5 px-2 pb-1 text-[12px] text-muted">
          <MonitorSmartphone size={12} /> {t("This goes to {device}.", { device: target.name })}
        </div>
      )}
      {about && thread && <ReplyBar about={about} thread={thread} name={name} id={aboutId} onGone={() => ref.current?.focus()} />}
      {pending.length > 0 && (
        <div className="mb-1 flex gap-2.5 overflow-x-auto px-1 pt-2.5 pb-1 pr-3" role="list" aria-label={t("Attachments")}>
          {pending.map((p) => (
            <div key={p.key} role="listitem" className={cx("relative shrink-0 rounded-2xl border bg-surface-2", p.error ? "border-rose-500/60" : "border-border/70")}>
              {p.preview ? (
                <img src={p.preview} alt={p.file.name} className="h-16 w-16 rounded-2xl object-cover" />
              ) : (
                <div className="flex h-16 w-40 items-center gap-2 px-2.5">
                  <span className="rounded-xl bg-accent/12 p-1.5 text-accent">{chipKind(p.file.name) === "data" ? <Table2 size={16} /> : <FileText size={16} />}</span>
                  <span className="min-w-0">
                    <span className="block truncate text-[12.5px] font-medium">{p.file.name}</span>
                    <span className="block text-[11px] text-muted">{p.error ? t("Upload failed") : (p.info?.size ?? p.file.size) > 0 ? fileSize(p.info?.size ?? p.file.size) : ""}</span>
                  </span>
                </div>
              )}
              {p.error && (
                <button
                  type="button"
                  onClick={() => again(p)}
                  aria-label={t("Upload “{name}” again", { name: p.file.name })}
                  className="block w-full px-2 pb-1 text-center text-[11.5px] font-medium text-accent"
                >
                  {t("Try again")}
                </button>
              )}
              {!p.info && !p.error && (
                <div className="absolute inset-0 flex items-center justify-center rounded-2xl bg-bg/50">
                  <Loader2 size={18} className="animate-spin text-accent" />
                </div>
              )}
              <button
                type="button"
                onClick={() => remove(p.key)}
                aria-label={t("Remove “{name}”", { name: p.file.name })}
                className="absolute -right-1.5 -top-1.5 flex h-6 w-6 items-center justify-center rounded-full border border-border bg-surface text-muted shadow-sm"
              >
                <X size={13} />
              </button>
            </div>
          ))}
        </div>
      )}
      {thread && <KeptRecordings thread={thread} field={ref} />}
      <div className="flex items-end gap-2 rounded-[26px] border border-border bg-surface px-1.5 py-1.5 shadow-[0_2px_12px_-6px_rgba(0,0,0,0.12)] focus-within:border-fg/20">
        <input
          ref={fileRef}
          type="file"
          multiple
          accept={ACCEPT}
          className="hidden"
          onChange={(e) => {
            if (e.target.files) addFiles(e.target.files);
            e.target.value = "";
          }}
        />
        <button
          type="button"
          onClick={() => fileRef.current?.click()}
          aria-label={t("Attach a file")}
          className={cx(recording && "invisible", "flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-fg/70 transition hover:bg-surface-2 active:scale-95")}
        >
          <Plus size={22} />
        </button>
        {recording && <RecordingBar />}
        <textarea
          ref={ref}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onPaste={(e) => {
            const files = Array.from(e.clipboardData?.files ?? []);
            if (files.length > 0) {
              e.preventDefault();
              addFiles(files);
            }
          }}
          onKeyDown={(e) => {
            if (suggestions.onKeyDown(e)) return;
            if (e.key === "Escape" && about && thread && !e.nativeEvent.isComposing) {
              e.preventDefault();
              setReply(thread, null);
              announce(t("No longer a reply. Your text is still there."));
              return;
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          rows={1}
          placeholder={waiting ? t("Answer {name}…", { name }) : pending.length > 0 ? t("Say what to do with it…") : t("Message")}
          aria-label={t("Message")}
          aria-describedby={about ? aboutId : undefined}
          {...suggestions.field}
          className={cx(recording && "hidden", "flex-1 resize-none bg-transparent px-1 py-2 text-[15px] leading-[1.4] outline-none placeholder:text-muted")}
        />
        {voice ? <VoiceButton thread={thread} /> : dictation.supported && <MicButton listening={dictation.listening} onClick={toggleDictation} />}
        {/* keeps its room while recording, so the button beside it stays where the finger is */}
        <span className={cx("shrink-0", recording && "invisible")}>
        {canStop ? (
          <button
            type="button"
            onClick={stop}
            disabled={stopping}
            aria-label={t("Stop")}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-ink text-ink-fg transition active:scale-95 disabled:opacity-60"
          >
            <Square size={15} fill="currentColor" strokeWidth={0} />
          </button>
        ) : (
          <button
            type="submit"
            disabled={(!text.trim() && attached.length === 0) || uploading}
            aria-label={t("Send")}
            className={cx(
              // the ink disc of the phone: black with a white arrow in the light theme, inverted in the dark
              "flex h-9 w-9 shrink-0 items-center justify-center rounded-full transition active:scale-95",
              text.trim() || attached.length > 0 ? "bg-ink text-ink-fg" : "bg-surface-2 text-muted",
              "disabled:opacity-60",
            )}
          >
            <ArrowUp size={19} strokeWidth={2.5} />
          </button>
        )}
        </span>
      </div>
    </form>
  );
}

/** The list of chats with the devices a chat can be addressed to and the new-chat row; the sheet on the phone, the sidebar on a wide screen. */
export function ThreadList({
  threads,
  active,
  onPick,
  onCleared,
  compact = false,
  grouped = false,
}: {
  threads: ThreadMeta[];
  active: string;
  onPick: (id: string) => void;
  onCleared?: () => void;
  compact?: boolean;
  /** the main chat on its own, then the side chats under their own heading with a + (the desktop's chats column) */
  grouped?: boolean;
}) {
  const { state, toast, dispatch } = useStore();
  const t = useT();
  const [title, setTitle] = useState("");
  const [creating, setCreating] = useState(false);
  const newInput = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  // the chat that was deleted here: the focus went with its row and goes on to a neighbour
  const gone = useRef<{ id: string; next: string } | null>(null);
  useEffect(() => {
    if (!gone.current || threads.some((th) => th.id === gone.current?.id)) return;
    const { next } = gone.current;
    gone.current = null;
    const rows = Array.from(list.current?.querySelectorAll<HTMLElement>("[data-chat]") ?? []);
    if (focusLost()) (rows.find((el) => el.dataset.chat === next) ?? rows[0])?.focus();
  }, [threads]);
  // devices of yours on the hub that a chat can be addressed to
  const devices: HubDevice[] = (state.hub?.devices ?? []).filter((d) => !d.this && d.kind !== "web" && d.online);
  const kindOf = (id: string) => state.hub?.devices.find((d) => d.id === id)?.kind ?? "phone";

  const ask = async (d: HubDevice) => {
    try {
      const r = await api.askDevice(d.id);
      dispatch({ type: "ws", msg: { kind: "thread", thread: r.thread } });
      onPick(r.thread.id);
    } catch (e) {
      toast((e as Error).message);
    }
  };

  const create = async () => {
    setCreating(true);
    try {
      const created = await api.createThread(title.trim() || t("Side chat"));
      dispatch({ type: "ws", msg: { kind: "thread", thread: created } });
      setTitle("");
      onPick(created.id);
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setCreating(false);
    }
  };

  const nameOf = (id: string) => {
    const th = threads.find((x) => x.id === id);
    return !th || id === "main" ? t("Main chat") : chatTitle(th.title);
  };

  const remove = async (id: string) => {
    if (!window.confirm(t("Delete “{title}” and its history?", { title: nameOf(id) }))) return;
    try {
      await api.deleteThread(id);
      const at = threads.findIndex((th) => th.id === id);
      gone.current = { id, next: (threads[at + 1] ?? threads[at - 1])?.id ?? "main" };
      dispatch({ type: "ws", msg: { kind: "thread_deleted", thread: id } });
    } catch (e) {
      toast((e as Error).message);
    }
  };

  const clear = async (id: string) => {
    if (!window.confirm(t("Clear “{title}”? Memory and goals are kept.", { title: nameOf(id) }))) return;
    try {
      await api.clearThread(id);
      dispatch({ type: "ws", msg: { kind: "thread_cleared", thread: id } });
      toast("Cleared");
      onCleared?.();
    } catch (e) {
      toast((e as Error).message);
    }
  };

  const row = (th: ThreadMeta) => (
          <li key={th.id} className={cx("group flex items-center gap-2 px-3", compact ? "py-2 rounded-xl hover:bg-surface-2/60" : "py-2.5", th.id === active && "bg-surface-2/60")}>
            <button type="button" data-chat={th.id} aria-current={th.id === active ? "true" : undefined} onClick={() => onPick(th.id)} className="flex-1 text-left min-w-0">
              <div className={cx("font-medium truncate flex items-center gap-2", compact ? "text-[13.5px]" : "text-[15px]")}>
                {th.device ? (
                  <span className="text-accent">{kindOf(th.device) === "computer" ? <Monitor size={14} /> : <Smartphone size={14} />}</span>
                ) : th.remote_from ? (
                  <MonitorSmartphone size={14} className="text-muted" />
                ) : null}
                <span className="truncate">{th.id === "main" ? t(th.title) : chatTitle(th.title)}</span>
                <UnsentNote thread={th.id} />
                {th.busy && <BusyDot />}
              </div>
              <div className={cx("text-muted", compact ? "text-[11.5px]" : "text-[12px]")}>
                {t("{n} events", { n: th.events })}{th.queued ? ` · ${t("{n} queued", { n: th.queued })}` : ""} · {timeShort(th.updated_at)}
              </div>
            </button>
            <button type="button" aria-label={t("Clear “{title}”", { title: nameOf(th.id) })} onClick={() => void clear(th.id)} className={cx("p-2 text-muted hover:text-fg", compact && "opacity-0 group-hover:opacity-100 focus:opacity-100")}>
              <X size={16} />
            </button>
            {th.id !== "main" && (
              <button
                type="button"
                aria-label={t("Delete “{title}”", { title: nameOf(th.id) })}
                onClick={() => void remove(th.id)}
                className={cx("p-2 text-muted hover:text-rose-500", compact && "opacity-0 group-hover:opacity-100 focus:opacity-100")}
              >
                <Trash2 size={16} />
              </button>
            )}
          </li>
  );
  const listCls = cx("divide-y divide-border overflow-hidden", compact ? "rounded-xl" : "rounded-2xl border border-border");
  const heading = "px-3 pb-1 pt-3 text-[11.5px] font-semibold uppercase tracking-wide text-muted";

  return (
    <div ref={list}>
      {grouped ? (
        <>
          <div className={heading}>{t("Main chat")}</div>
          <ul className={listCls}>{threads.filter((th) => th.id === "main").map(row)}</ul>
          <div className={cx(heading, "flex items-center justify-between pr-1")}>
            <span>{t("Side chats")}</span>
            <button
              type="button"
              aria-label={t("New side chat")}
              onClick={() => newInput.current?.focus()}
              className="flex h-6 w-6 items-center justify-center rounded-full text-muted hover:bg-surface-2 hover:text-fg"
            >
              <Plus size={15} />
            </button>
          </div>
          <ul className={listCls}>{threads.filter((th) => th.id !== "main").map(row)}</ul>
          {threads.every((th) => th.id === "main") && <p className="px-3 py-2 text-[12px] text-muted">{t("A side chat keeps one topic apart from the rest.")}</p>}
        </>
      ) : (
        <ul className={listCls}>{threads.map(row)}</ul>
      )}
      {devices.length > 0 && (
        <div className="mt-4">
          <div className="mb-1.5 text-[12px] font-medium text-muted">{t("Ask one of your devices")}</div>
          <div className="flex flex-wrap gap-2">
            {devices.map((d) => (
              <button
                key={d.id}
                type="button"
                onClick={() => void ask(d)}
                className="flex items-center gap-1.5 rounded-full border border-border bg-surface px-3 py-1.5 text-[13px] font-medium hover:bg-surface-2"
              >
                {d.kind === "phone" ? <Smartphone size={14} className="text-accent" /> : <Monitor size={14} className="text-accent" />}
                {d.name}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className={cx("flex gap-2", compact ? "mt-3" : "mt-4")}>
        <input
          ref={newInput}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing && !creating) void create();
          }}
          placeholder={compact ? t("New side chat") : t("New side chat, e.g. “Trip to Kyoto”")}
          aria-label={t("New side chat")}
          className={cx("min-w-0 flex-1 bg-surface-2 outline-none focus:ring-2 focus:ring-accent/40", compact ? "rounded-xl px-3 py-2 text-[13px]" : "rounded-2xl px-3.5 py-2.5 text-[14px]")}
        />
        <button
          type="button"
          disabled={creating}
          onClick={() => void create()}
          aria-label={t("New")}
          className={cx("flex items-center gap-1.5 bg-accent text-accent-fg font-medium disabled:opacity-50", compact ? "rounded-xl px-2.5" : "rounded-2xl px-3.5 py-2.5")}
        >
          <MessageSquarePlus size={18} /> {!compact && t("New")}
        </button>
      </div>
    </div>
  );
}

/** The person's request, briefly, for "On it: …": its first line, folded, cut at a word. */
function requestBrief(events: TimelineEvent[]): string {
  const last = [...events].reverse().find((e) => e.type === "user");
  const text = last?.type === "user" ? last.text : "";
  const line = (text || "").split(/\r?\n/).map((l) => l.trim()).find((l) => l.length > 0) ?? "";
  const folded = line.replace(/\s+/g, " ");
  if (folded.length <= 36) return folded;
  const cut = folded.slice(0, 36);
  const at = cut.lastIndexOf(" ");
  return (at > 16 ? cut.slice(0, at) : cut).trimEnd() + "…";
}
