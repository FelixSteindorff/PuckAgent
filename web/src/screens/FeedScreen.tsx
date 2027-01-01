import {
  ArrowRight,
  Bookmark,
  CalendarClock,
  CalendarDays,
  FileText,
  Heart,
  Info,
  Loader2,
  Mail,
  MapPin,
  MessageCircle,
  Moon,
  SlidersHorizontal,
  Sparkles,
  Webhook,
  CornerUpLeft,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../api";
import { ConnectedContextSettings } from "../components/ConnectedContextSettings";
import { FeedDiscovery, feedPace, useReadingPlace } from "../components/FeedDiscovery";
import { PublicWatchSettings } from "../components/PublicWatchSettings";
import { LoadError } from "../components/LoadError";
import { Markdown } from "../components/Markdown";
import { MuseRoundButton } from "../components/MuseHeader";
import { Sheet } from "../components/Sheet";
import { TabHeader } from "../components/TabHeader";
import { intlLocale, localLabel, t, useLocale, useT } from "../i18n";
import { announce } from "../announce";
import { toMessageField } from "../components/Reply";
import { setReply, toPost } from "../replying";
import { useStore } from "../store";
import type { CalendarData, CalendarEvent, FeedFollowup, WaitingFollowup, FeedItem, FeedPost, FeedPostsData } from "../types";
import { Toggle } from "../components/Form";
import { WHOLE_CARD, cx, readStorage, relativeTime, timeShort, writeStorage } from "../util";

/** What is news: a result or a file. What waits, runs or found nothing is under Tasks, or nowhere. */
export function isNews(item: FeedItem): boolean {
  return (item.kind === "background" || item.kind === "artifact") && !item.quiet && !item.running && item.title !== "Tidied memory";
}
const readActivity = () => api.feed(200).then((items) => items.filter(isNews).slice(0, 40));

/** A failed section keeps its last data and retries without refetching its neighbours. */
function useFeedRequest<T>(request: () => Promise<T>, version: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    setError(null);
    request()
      .then((result) => { if (alive) setData(result); })
      .catch((cause: unknown) => {
        if (alive) setError(cause instanceof Error && cause.message ? cause.message : "Could not load.");
      });
    return () => { alive = false; };
  }, [request, version, attempt]);
  return { data, setData, error, retry: () => setAttempt((value) => value + 1) };
}

function FeedRequestError({ label, request }: { label: string; request: { error: string | null; retry: () => void } }) {
  if (!request.error) return null;
  return <div role="group" aria-label={label}><LoadError message={request.error} onRetry={request.retry} /></div>;
}

/**
 * The Feed, the way Muse does it: posts written for you from what it knows, steered by
 * your "feed instructions"; below them the results and files that came while you were away.
 * What waits for you and what runs is under Tasks.
 */
export function FeedScreen() {
  const { state } = useStore();
  const account = state.hub?.account;
  return <AccountFeed key={account?.account_id || account?.hint || "local"} />;
}

function AccountFeed() {
  const { state, dispatch, draft, openGoal, openThread, openFile, markFeedSeen, setTab, changeRooms, toast } = useStore();
  const feedVersion = `${state.feedVersion}:${state.remindersVersion}`;
  const mainMessages = state.events?.main;
  const mainUserId = useMemo(() => mainMessages?.slice().reverse().find((e) => e.type === "user")?.id ?? "", [mainMessages]);
  const activityRequest = useFeedRequest(readActivity, feedVersion);
  const [clock, setClock] = useState(0);
  useEffect(() => {
    if (typeof window === "undefined" || typeof document === "undefined") return;
    const refresh = () => { if (!document.hidden) setClock((n) => n + 1); };
    const timer = window.setInterval(refresh, 60_000);
    document.addEventListener("visibilitychange", refresh);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", refresh); };
  }, []);
  const postsRequest = useFeedRequest(api.feedPosts,
    `${feedVersion}:${mainUserId}:${state.goalsVersion}:${state.memoryVersion}:${state.calendarVersion}:${state.connectionsVersion}:${clock}`);
  const [followupsTick, setFollowupsTick] = useState(0);
  const prevFollowups = useRef<boolean | undefined>(undefined);
  const followupsEnabled = postsRequest.data?.followups_enabled;
  useEffect(() => {
    if (prevFollowups.current !== undefined && followupsEnabled !== undefined && prevFollowups.current !== followupsEnabled) {
      setFollowupsTick((n) => n + 1);
    }
    if (followupsEnabled !== undefined) prevFollowups.current = followupsEnabled;
  }, [followupsEnabled]);
  const upcomingRequest = useFeedRequest(api.upcoming,
    `${feedVersion}:${mainUserId}:${state.goalsVersion}:${state.calendarVersion}:${state.connectionsVersion}:${state.profile?.proactive}:${followupsTick}:${clock}`);
  const calendarRequest = useFeedRequest(api.calendar, `${state.calendarVersion}:${state.connectionsVersion}`);
  const items = activityRequest.data;
  const { data: posts, setData: setPosts } = postsRequest;
  const upcoming = upcomingRequest.data;
  const calendar = calendarRequest.data;
  const name = state.profile?.name ?? "Puck";
  const t = useT();
  const locale = useLocale();

  // Looking at the feed marks it read — the newest item's time is the watermark.
  useEffect(() => {
    if (items && items.length && items[0].ts > state.feedSeenAt) markFeedSeen(items[0].ts);
  }, [items, state.feedSeenAt, markFeedSeen]);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const groups = useMemo(() => groupByDay(items ?? []), [items, locale]);

  const [settingsOpen, setSettingsOpen] = useState(false);
  const [savedOpen, setSavedOpen] = useState(false);
  const [infoPost, setInfoPost] = useState<FeedPost | null>(null);
  const [readItem, setReadItem] = useState<FeedItem | null>(null);
  const [introAck, setIntroAck] = useState(() => readStorage(INTRO_ACK_KEY) === "1");
  const [writing, setWriting] = useState(false);
  const ackIntro = () => {
    writeStorage(INTRO_ACK_KEY, "1");
    setIntroAck(true);
  };
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const writeNow = async (before = posts) => {
    if (!mounted.current || writing || !before) return;
    setWriting(true);
    try {
      const d = await api.refreshFeedPosts(before.revision);
      if (!mounted.current) return;
      setPosts(d);
      if (d.busy) toast(t("A post is already being prepared. Try again in a moment."));
      else if (d.error) toast(t("Could not write posts: {error}", { error: d.error }));
      else if (!d.posts.some((p) => !before.posts.some((old) => old.id === p.id))) {
        toast(t("No new material in your records. Enter a topic in Feed settings to write a post."));
      }
    } catch (e) {
      if (mounted.current) toast((e as Error).message);
    } finally {
      setWriting(false);
    }
  };
  const handlePreparation = async (post: FeedPost) => {
    try {
      await api.handlePreparation(post.id);
      setPosts((old) => old && { ...old, posts: old.posts.filter((p) => p.id !== post.id) });
    } catch (e) { toast((e as Error).message); }
  };
  /** Into the main chat, where the next message answers the post. What was begun there stays. */
  const reply = (p: Pick<FeedPost, "id" | "title" | "body">) => {
    setReply("main", toPost(p));
    if (state.activeThread !== "main") announce(t("You are in the main chat."));
    openThread("main");
    toMessageField();
  };
  /** The same in a new side chat, named after the post. */
  const discuss = async (p: Pick<FeedPost, "id" | "title" | "body">) => {
    try {
      const created = await api.createThread(p.title.slice(0, 60));
      dispatch({ type: "ws", msg: { kind: "thread", thread: created } });
      setReply(created.id, toPost(p));
      announce(t("You are in a new side chat."));
      openThread(created.id);
      toMessageField();
    } catch (e) { toast((e as Error).message); }
  };
  /** A preparation goes into the message field, to be changed before it is sent. */
  const prepare = (p: FeedPost) => {
    openThread("main");
    draft(p.form === "draft" ? p.body : [p.prompt || p.title, p.body].join("\n\n"));
  };
  const postDays = useMemo(() => groupPostsByDay(posts?.posts ?? []), [posts]);
  const followups = state.profile?.proactive === false || posts?.followups_enabled === false ? [] : (upcoming?.followups ?? [])
    // a changed plan waits under Tasks
    .filter((f) => !(f.kind === "review" && f.reason === "proposal"));
  const waiting = state.profile?.proactive === false || posts?.followups_enabled === false ? null : upcoming?.waiting_followup;
  const review = async (item: FeedFollowup | WaitingFollowup) => {
    if (item.kind === "waiting") {
      try {
        const latest = await api.upcoming();
        upcomingRequest.setData(latest);
        if (latest.waiting_followup?.id !== item.id) {
          toast(t("This follow-up has changed."));
          return;
        }
        openThread("main");
        draft(t("Hi, do you have an update on {subject}?", { subject: latest.waiting_followup.subject }));
      } catch (e) { toast((e as Error).message); }
    } else if (item.kind !== "overlap") openGoal(item.goal_id);
    else {
      openThread("main");
      draft(t("Help me plan around the overlap between {first} and {second}.", { first: item.titles[0], second: item.titles[1] }));
    }
  };
  const hide = async (id: string, choice: "tomorrow" | "dismiss") => {
    try {
      await api.hideFeedFollowup(id, choice);
      upcomingRequest.setData((old) => old && { ...old, waiting_followup: old.waiting_followup?.id === id ? null : old.waiting_followup, followups: old.followups?.filter((x) => x.id !== id) });
      upcomingRequest.retry();
    } catch (e) { toast((e as Error).message); }
  };
  // known by its words: the id of a post differs between the devices
  const sameWords = (saved: Pick<FeedPost, "title" | "body">, post: Pick<FeedPost, "title" | "body">) =>
    saved.title === post.title.trim().slice(0, 200) && saved.body === post.body.trim().slice(0, 8000);
  const savedAs = (post: Pick<FeedPost, "title" | "body">) =>
    state.rooms?.posts.find((p) => sameWords(p, post))?.id;
  /** The button changes at once and goes back when the server did not take it. */
  const like = async (post: FeedPost) => {
    const on = !post.liked;
    const show = (from: boolean, to: boolean) =>
      setPosts((old) => old && { ...old, posts: old.posts.map((p) => (p.id === post.id && !!p.liked === from ? { ...p, liked: to } : p)) });
    show(!on, on);
    try {
      await api.likeFeedPost(post.id, on);
    } catch (e) {
      show(on, !on);
      toast((e as Error).message);
    }
  };
  // what the person removed had the focus: it goes to the next post, not to the top of the page
  const page = useRef<HTMLDivElement>(null);
  const savedList = useRef<HTMLDivElement>(null);
  const [focusNext, setFocusNext] = useState<{ list: "page" | "saved"; at: number } | null>(null);
  useEffect(() => {
    if (!focusNext) return;
    const root = focusNext.list === "page" ? page.current : savedList.current;
    const cards = root?.querySelectorAll<HTMLElement>("[data-post]");
    (cards?.[Math.min(focusNext.at, cards.length - 1)] ?? root)?.focus();
    setFocusNext(null);
  }, [focusNext]);
  const save = async (post: Pick<FeedPost, "title" | "body" | "area" | "ts">) => {
    const id = savedAs(post);
    const on = id === undefined;
    try {
      await changeRooms(on ? { op: "post_save", title: post.title, body: post.body, area: post.area, ts: post.ts, on } : { op: "post_save", id, on });
      toast(on ? "Saved" : "Removed from the saved posts");
      return true;
    } catch (e) {
      toast((e as Error).message);
      return false;
    }
  };
  const { scroller, onScroll } = useReadingPlace(posts);
  const noPosts = posts !== null && posts.posts.length === 0;

  return (
    <div className="flex h-full flex-col">
      <TabHeader
        title={t("Feed")}
        trailing={
          <>
            <MuseRoundButton onClick={() => setSavedOpen(true)} label={t("Saved posts")}>
              <Bookmark size={21} />
            </MuseRoundButton>
            <MuseRoundButton onClick={() => setSettingsOpen(true)} label={t("Feed settings")}>
              <SlidersHorizontal size={22} />
            </MuseRoundButton>
          </>
        }
      />

      <div ref={scroller} onScroll={onScroll} className="flex-1 overflow-y-auto px-3.5 pb-7 [overflow-anchor:none]">
        <div ref={page} tabIndex={-1} className="outline-none">
        <FeedRequestError label={t("Feed")} request={postsRequest} />
        {posts?.discovery && <FeedDiscovery view={posts.discovery} posts={posts.posts}
          onChange={(discovery) => setPosts((old) => old && { ...old, discovery })} />}
        {followups.map((item) => <FollowupCard key={item.id} item={item} onReview={() => review(item)} onHide={(choice) => hide(item.id, choice)} />)}
        {waiting && <FollowupCard key={waiting.id} item={waiting} onReview={() => review(waiting)} onHide={(choice) => hide(waiting.id, choice)} />}
        {/* Muse's feed: a day heading, white cards; the first card explains what drives it */}
        {postDays.length === 0 && (
          <>
            <DayTitle text={dayLabel(todayKey(), new Date())} />
            {!introAck && <IntroCard instructions={posts?.instructions ?? ""} onEdit={() => setSettingsOpen(true)} onAck={ackIntro} />}
            {noPosts && (
              <>
                <StaticCard
                  emoji="🖼️"
                  title={t("No new posts yet")}
                  body={t("When something in your goals, calendar or recent conversations is worth following up, a post can appear here.")}
                />
                <StaticCard emoji="📝" title={t("Steer it with one sentence")} body={t("Open Feed settings, enter a topic and select Prepare now.")} />
                {state.settings && !state.settings.llm_ready && (
                  <FeedCard>
                    <button type="button" onClick={() => setTab("you")} className="flex w-full items-center gap-2 p-4 text-left text-[14px] text-muted">
                      <Info size={16} className="shrink-0 text-accent" /> {t("Add a model first; the feed is written by your agent.")}
                    </button>
                  </FeedCard>
                )}
                <FeedCard>
                  <div className="p-4">
                    {writing ? (
                      <div className="flex items-center justify-center gap-2.5 text-[15px]">
                        <Loader2 size={18} className="animate-spin text-accent" /> {t("Writing…")}
                      </div>
                    ) : (
                      <button type="button" onClick={() => void writeNow()} className="h-[46px] w-full rounded-full bg-accent text-[15px] font-semibold text-accent-fg">
                        {t("Prepare now")}
                      </button>
                    )}
                  </div>
                </FeedCard>
              </>
            )}
          </>
        )}
        {postDays.map(([day, list], i) => (
          <section key={day}>
            <DayTitle text={dayLabel(day, new Date(list[0].ts))} />
            {i === 0 && !introAck && <IntroCard instructions={posts?.instructions ?? ""} onEdit={() => setSettingsOpen(true)} onAck={ackIntro} />}
            {i === 0 && writing && (
              <FeedCard>
                <div className="flex items-center gap-2.5 p-4 text-[15px]">
                  <Loader2 size={18} className="animate-spin text-accent" /> {t("Writing…")}
                </div>
              </FeedCard>
            )}
            {list.map((p) => (
              <PostCard key={p.id} post={p} onReply={() => reply(p)} onDiscuss={() => void discuss(p)} onPrepare={() => prepare(p)} onInfo={() => setInfoPost(p)} onHandled={() => void handlePreparation(p)}
                saved={savedAs(p) !== undefined} onSave={() => void save(p)} onLike={() => void like(p)} />
            ))}
          </section>
        ))}

        <div className="space-y-4 px-0.5 pt-3">
        <FeedRequestError label={t("Follow-ups")} request={upcomingRequest} />
        <FeedRequestError label={t("Calendar")} request={calendarRequest} />
        {calendar?.configured && <TodayBlock data={calendar} onAsk={() => openThread("main")} />}
        <FeedRequestError label={t("While you were away")} request={activityRequest} />

        {items && items.length === 0 && followups.length === 0 && posts !== null && posts.posts.length === 0 && (
          <div className="py-10 text-center text-muted text-[14px] px-6">
            <Moon size={28} className="mx-auto mb-2 opacity-60" />
            {t("Nothing new yet. What {name} finds out or finishes by itself shows up here.", { name })}
          </div>
        )}

        {items && items.length > 0 && (
          <h2 className="px-1 pt-1 text-[17px] font-semibold">{t("While you were away")}</h2>
        )}
        {groups.map(([day, list]) => (
          <section key={day}>
            <h3 className="px-1 mb-1.5 text-[12px] uppercase tracking-wide text-muted font-semibold">{day}</h3>
            <ul className="space-y-2">
              {list.map((it) => (
                <li key={it.id}>
                  <FeedRow
                    item={it}
                    unseen={it.ts > state.feedSeenAt}
                    onOpen={() => {
                      if (it.kind === "artifact" && it.path) openFile(it.path);
                      else if (it.thread) openThread(it.thread);
                      else setReadItem(it);
                    }}
                  />
                </li>
              ))}
            </ul>
          </section>
        ))}
        </div>
        </div>
      </div>

      <FeedSettingsSheet
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        data={posts}
        writing={writing}
        onChange={setPosts}
        onWriteNow={(saved) => void writeNow(saved)}
      />
      <Sheet open={savedOpen} onClose={() => setSavedOpen(false)} title={t("Saved posts")}>
        <div ref={savedList} tabIndex={-1} className="space-y-3 px-1 pb-2 outline-none">
          {!state.rooms?.posts.length && <p className="text-[14px] text-muted">{t("Save a post and it stays here, on every device.")}</p>}
          {(state.rooms?.posts ?? []).map((p, at) => {
            // the like belongs to the post in the Feed; a copy whose post is gone has none
            const original = posts?.posts.find((x) => sameWords(p, x));
            return (
            <article key={p.id} data-post tabIndex={-1} aria-label={p.title} className="rounded-[18px] bg-surface-2/60 px-3.5 py-3">
              <h3 className="text-[16px] font-semibold leading-[22px]">{p.title}</h3>
              <div className="md mt-1 text-[15px] leading-[22px]"><Markdown text={p.body} pictures={p.pictures ?? original?.pictures} /></div>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[13.5px] font-medium">
                <button type="button" onClick={() => { setSavedOpen(false); reply({ ...p, id: original?.id ?? p.id }); }} aria-label={t("Reply: {title}", { title: p.title })} className="rounded-full bg-surface px-3.5 py-1.5">{t("Reply")}</button>
                <button type="button" onClick={() => { setSavedOpen(false); void discuss({ ...p, id: original?.id ?? p.id }); }} className="rounded-full bg-surface px-3.5 py-1.5">{t("Discuss in a new side chat")}</button>
                {original && <LikeButton title={p.title} liked={!!original.liked} onLike={() => void like(original)} />}
                <button type="button" aria-label={t("Remove: {name}", { name: p.title })} className="rounded-full px-3.5 py-1.5 text-muted"
                  onClick={() => void save(p).then((ok) => { if (ok) setFocusNext({ list: "saved", at }); })}>{t("Remove")}</button>
              </div>
            </article>
            );
          })}
        </div>
      </Sheet>
      {/* a result from another device whose chat is not here: the text itself */}
      <Sheet open={readItem !== null} onClose={() => setReadItem(null)} title={readItem ? localLabel(readItem.title) : undefined}>
        {readItem && (
          <div className="space-y-3 px-1 pb-2">
            {readItem.device_name && <div className="text-[13px] text-muted">{t("From {device}", { device: readItem.device_name })}</div>}
            <div className="md text-[15px] leading-[22px]"><Markdown text={readItem.text} pictures={readItem.pictures} /></div>
          </div>
        )}
      </Sheet>
      <Sheet open={infoPost !== null} onClose={() => setInfoPost(null)} title={infoPost?.title}>
        {infoPost && (
          <div className="space-y-3 px-1 pb-2">
            <InfoRow label={t("Post type")} value={areaLabel(infoPost.area)} />
            <InfoRow label={t("Written")} value={new Date(infoPost.ts).toLocaleString(intlLocale(), { dateStyle: "medium", timeStyle: "short" })} />
            <button
              type="button"
              onClick={async () => {
                const id = infoPost.id;
                const at = postDays.flatMap(([, list]) => list).findIndex((x) => x.id === id);
                setInfoPost(null);
                try {
                  await api.deleteFeedPost(id);
                  setPosts((d) => (d ? { ...d, posts: d.posts.filter((x) => x.id !== id) } : d));
                  setFocusNext({ list: "page", at });
                } catch (e) {
                  toast((e as Error).message);
                }
              }}
              className="w-full rounded-full bg-surface-2 py-2.5 text-[15px] font-medium text-rose-600 dark:text-rose-300"
            >
              {t("Delete this post")}
            </button>
          </div>
        )}
      </Sheet>
    </div>
  );
}

const INTRO_ACK_KEY = "nanomuse.feed.introAck";

function todayKey(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Posts grouped by local day, newest day first (the posts come newest first already). */
function groupPostsByDay(posts: FeedPost[]): Array<[string, FeedPost[]]> {
  const map = new Map<string, FeedPost[]>();
  for (const p of posts) {
    const d = new Date(p.ts);
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const list = map.get(key);
    if (list) list.push(p);
    else map.set(key, [p]);
  }
  return [...map.entries()];
}

/** "Thursday morning" for today, "Yesterday" for the day before, "Monday · Sep 22" further back. */
function dayLabel(day: string, at: Date): string {
  const today = todayKey();
  const yesterday = new Date();
  yesterday.setDate(yesterday.getDate() - 1);
  const yKey = `${yesterday.getFullYear()}-${String(yesterday.getMonth() + 1).padStart(2, "0")}-${String(yesterday.getDate()).padStart(2, "0")}`;
  const weekday = at.toLocaleDateString(intlLocale(), { weekday: "long" });
  if (day === today) {
    const hour = new Date().getHours();
    const part = hour < 12 ? t("morning") : hour < 18 ? t("afternoon") : t("evening");
    return t("{weekday} {part}", { weekday, part });
  }
  if (day === yKey) return t("Yesterday");
  return `${weekday} · ${at.toLocaleDateString(intlLocale(), { month: "short", day: "numeric" })}`;
}

function DayTitle({ text }: { text: string }) {
  return <h2 className="px-1.5 pt-3.5 pb-2 text-[22px] font-bold leading-7">{text}</h2>;
}

/** White card frame shared by every card on the page. */
function FeedCard({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("my-1.5 overflow-hidden rounded-[18px] bg-surface dark:border dark:border-border", className)}>{children}</div>;
}

const AREA_EMOJI: Record<string, string> = {
  day: "☀️",
  planning: "🗓️",
  research: "🔍",
  goals: "🎯",
  money: "💰",
  health: "🌿",
  home: "🏠",
  learning: "📚",
  people: "👥",
  files: "📄",
  fun: "🎈",
};

function areaLabel(area: string): string {
  switch (area) {
    case "day":
      return t("Your day");
    case "planning":
      return t("Planning");
    case "research":
      return t("Research");
    case "goals":
      return t("Goals");
    case "money":
      return t("Money");
    case "health":
      return t("Health");
    case "home":
      return t("Home");
    case "learning":
      return t("Learning");
    case "people":
      return t("People");
    case "files":
      return t("Files");
    case "fun":
      return t("Fun");
    default:
      return t("Note");
  }
}

/** The heart: its name stays, its state is the pressed one. */
function LikeButton({ title, liked, onLike }: { title: string; liked: boolean; onLike: () => void }) {
  const t = useT();
  return (
    <button type="button" onClick={onLike} aria-pressed={liked} aria-label={t("Like: {title}", { title })}
      className={cx("rounded-full p-2 hover:bg-surface-2", liked && "text-rose-600 dark:text-rose-300")}>
      <Heart size={22} strokeWidth={1.8} fill={liked ? "currentColor" : "none"} />
    </button>
  );
}

/** Muse's post: an emoji tile, the title, the body, a footer of discuss · like · save · info. */
function PostCard({ post, saved, onSave, onLike, onReply, onDiscuss, onPrepare, onInfo, onHandled }: {
  post: FeedPost; saved: boolean; onSave: () => void; onLike: () => void; onReply: () => void; onDiscuss: () => void; onPrepare: () => void; onInfo: () => void; onHandled: () => void;
}) {
  const t = useT();
  return (
    <FeedCard>
      <article data-post tabIndex={-1} aria-label={post.area === "day" ? `${areaLabel("day")}: ${post.title}` : post.title} className="pl-3.5 pr-2.5 pt-3.5 pb-1.5">
        <div className="flex items-start gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-surface-2 text-[22px] leading-none">{AREA_EMOJI[post.area] ?? "📝"}</div>
          <div className="min-w-0 flex-1">
            {post.area === "day" && <p className="text-[12.5px] font-semibold text-accent">{areaLabel("day")}</p>}
            <h3 className="text-[16px] font-semibold leading-[22px]">{post.title}</h3>
            {post.device_name && <p className="mt-0.5 text-[12.5px] text-muted">{t("From {device}", { device: post.device_name })}</p>}
            {post.why_now && <p className="mt-1 text-sm text-muted">{post.why_now}</p>}
            <div className="md mt-1 text-[15px] leading-[22px] text-fg/85">
              <Markdown text={post.body} pictures={post.pictures} />
            </div>
            {post.sources && post.sources.length > 0 && (
              <details className="mt-2 text-sm text-muted">
                <summary className="cursor-pointer">{t("What this is based on")}</summary>
                <ul className="mt-1 space-y-1">
                  {post.sources.map((source, i) => <li key={i}><strong>{({
                    goal: t("Goal"), calendar: t("Calendar"), memory: t("Saved memory"),
                    conversation: t("Your message"), profile: t("Your profile"),
                  })[source.kind]}</strong> · {source.quote}</li>)}
                </ul>
              </details>
            )}
          </div>
        </div>
        <div className="mt-1.5 flex flex-wrap items-center">
          {post.form && (
            <button type="button" onClick={onPrepare} className="rounded-full px-2 py-2 text-[14px] hover:bg-surface-2">
              {post.form === "draft" ? t("Edit draft") : t("Prepare a follow-up")}
            </button>
          )}
          <button type="button" onClick={onReply} aria-label={t("Reply: {title}", { title: post.title })} className="flex items-center gap-1.5 rounded-full px-2 py-2 text-[14px] hover:bg-surface-2">
            <CornerUpLeft size={20} strokeWidth={1.8} aria-hidden /> {t("Reply")}
          </button>
          <button type="button" onClick={onDiscuss} className="flex items-center gap-1.5 rounded-full px-2 py-2 text-[14px] hover:bg-surface-2">
            <MessageCircle size={20} strokeWidth={1.8} aria-hidden /> {t("Discuss in a new side chat")}
          </button>
          {post.form && <button type="button" onClick={onHandled} className="rounded-full px-2 py-2 text-sm text-muted hover:bg-surface-2">{t("Already handled")}</button>}
          <span className="ml-auto" />
          <LikeButton title={post.title} liked={!!post.liked} onLike={onLike} />
          <button type="button" onClick={onSave} aria-pressed={saved} aria-label={t("Save: {title}", { title: post.title })} className={cx("rounded-full p-2 hover:bg-surface-2", saved && "text-waiting-ink")}>
            <Bookmark size={22} strokeWidth={1.8} fill={saved ? "currentColor" : "none"} />
          </button>
          <button type="button" onClick={onInfo} aria-label={t("About this post: {title}", { title: post.title })} className="rounded-full p-2 hover:bg-surface-2">
            <Info size={22} strokeWidth={1.8} />
          </button>
        </div>
      </article>
    </FeedCard>
  );
}

/** Muse's "About the feed" card: what drives it, the sentence itself, Edit / Got it. */
function IntroCard({ instructions, onEdit, onAck }: { instructions: string; onEdit: () => void; onAck: () => void }) {
  const t = useT();
  return (
    <FeedCard>
      <div className="px-4 py-3.5">
        <div className="text-[17px] font-semibold">{t("About the feed")}</div>
        <p className="mt-1 text-[13px] leading-[18px] text-muted">{t("Enter a topic to write your first post. Daily preparations can draw on related goals, calendar events and recent conversations.")}</p>
      </div>
      <div className="border-t border-border/70 px-4 py-3.5">
        <p className="text-[15px] leading-[22px]">{instructions || t("For example, what should I check before a bike ride?")}</p>
        <div className="mt-3.5 flex justify-end gap-2.5">
          <button type="button" onClick={onEdit} className="rounded-full bg-surface-2 px-6 py-2.5 text-[15px] font-medium">
            {t("Edit")}
          </button>
          <button type="button" onClick={onAck} className="rounded-full bg-accent px-6 py-2.5 text-[15px] font-semibold text-accent-fg">
            {t("Got it")}
          </button>
        </div>
      </div>
    </FeedCard>
  );
}

function StaticCard({ emoji, title, body }: { emoji: string; title: string; body: string }) {
  return (
    <FeedCard>
      <div className="flex items-start gap-3 p-3.5">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-surface-2 text-[22px] leading-none">{emoji}</div>
        <div className="min-w-0 flex-1">
          <div className="text-[16px] font-semibold leading-[22px]">{title}</div>
          <p className="mt-1 text-[15px] leading-[22px] text-fg/85">{body}</p>
        </div>
      </div>
    </FeedCard>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start gap-3 text-[14.5px]">
      <span className="w-14 shrink-0 text-muted">{label}</span>
      <span className="min-w-0 flex-1 break-words">{value}</span>
    </div>
  );
}

/** The sliders sheet: the steering sentence, the daily routine (on/off, its time) and "Write it now". */
function FeedSettingsSheet({
  open,
  onClose,
  data,
  writing,
  onChange,
  onWriteNow,
}: {
  open: boolean;
  onClose: () => void;
  data: FeedPostsData | null;
  writing: boolean;
  onChange: (d: FeedPostsData) => void;
  onWriteNow: (saved: FeedPostsData) => void;
}) {
  const { toast, state } = useStore();
  const t = useT();
  // A background Feed refresh or a routine toggle must not replace an unsaved edit.
  const [draft, setDraft] = useState<Pick<FeedPostsData, "instructions" | "revision"> | null>(null);
  const [saving, setSaving] = useState(false);
  const close = () => {
    setDraft(null);
    onClose();
  };
  const save = async (prepare = false) => {
    if (!data || saving || (prepare && writing)) return;
    setSaving(true);
    try {
      const saved = await api.setFeedInstructions(draft ?? { instructions: data.instructions, revision: data.revision });
      onChange(saved);
      close();
      if (prepare) onWriteNow(saved);
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setSaving(false);
    }
  };
  // the daily routine is saved as it is switched or moved — a setting, not part of the sentence
  const routine = async (body: { daily?: boolean; time?: string; followups?: boolean; followup_push?: boolean; chat_followups?: boolean; on_change?: boolean; discover?: boolean }) => {
    try {
      onChange(await api.setFeedInstructions({ ...body, revision: data?.revision }));
    } catch (e) {
      toast((e as Error).message);
    }
  };
  const llmReady = state.settings?.llm_ready !== false;
  return (
    <Sheet open={open} onClose={() => { if (!saving) close(); }} title={t("Feed")}>
      <div className="space-y-3 px-1 pb-2">
        <p className="text-[13px] leading-[18px] text-muted">{t("Prepare now saves your topic and writes one post from it. Leave this blank to use your existing records.")}</p>
        <textarea
          value={draft?.instructions ?? data?.instructions ?? ""}
          disabled={saving || !data}
          onChange={(e) => setDraft({ instructions: e.target.value, revision: draft?.revision ?? data?.revision })}
          rows={4}
          maxLength={2000}
          aria-label={t("Feed instructions")}
          placeholder={t("For example, what should I check before a bike ride?")}
          className="w-full resize-none rounded-2xl bg-surface-2 px-3.5 py-2.5 text-[15px] leading-snug outline-none focus:ring-2 focus:ring-accent/40"
        />
        <div className="space-y-2 rounded-2xl bg-surface-2 px-3.5 py-2.5">
          <Toggle label={t("Follow up on goals, calendar conflicts and expected replies")} checked={data?.followups_enabled !== false}
            onChange={(v) => void routine({ followups: v })} disabled={!data} />
          {data?.followups_enabled !== false &&
            <Toggle label={t("Ask me in the main chat when a reply is due")}
              hint={t("If you mentioned waiting for something, Puck can check in once a day during daytime. You can reply in the chat.")}
              checked={data?.chat_followups === true} disabled={!data}
              onChange={(v) => void routine({ chat_followups: v })} />}
          {data?.followups_enabled !== false &&
            <Toggle label={t("Notify me about time-sensitive follow-ups")}
              hint={t("On devices with notifications enabled, once a day at most between 09:00 and 20:00 server time.")}
              checked={data?.followup_push === true} disabled={!data}
              onChange={(v) => void routine({ followup_push: v })} />}
          {data?.discover !== undefined &&
            <Toggle label={t("Look for new finds by itself")}
              hint={`${t("On the web and in the sources you connected, about what interests you.")} ${feedPace(state.profile?.proactivity ?? "default")}`}
              checked={data.discover} onChange={(v) => void routine({ discover: v })} />}
          {data?.discover !== undefined &&
            <p className="text-[12.5px] leading-snug text-muted">{t("At the level Independent, Puck may go on searching the web after it has asked your private sources, and bring both together. At Balanced and Cautious it searches no more after that.")}</p>}
          <Toggle
            label={t("A post about my day")}
            hint={state.profile?.proactivity === "off" ? t("Not while proactivity is off.")
              : data?.daily === false ? undefined : t("Daily at {time}, when there is something to say.", { time: data?.time ?? "08:00" })}
            checked={data?.daily !== false}
            onChange={(v) => void routine({ daily: v })}
            disabled={!data}
          />
          {data?.daily !== false && (
            <Toggle label={t("Revisit when plans change")}
              hint={t("One extra model review per day at most, when a goal or upcoming event has new context. Quiet hours apply.")}
              checked={data?.on_change === true} disabled={!data}
              onChange={(v) => void routine({ on_change: v })} />
          )}
          {data?.daily !== false && (
            <label className="flex items-center justify-between gap-3 text-[13px] text-muted">
              <span>{t("Time of day")}</span>
              <input
                type="time"
                value={data?.time ?? "08:00"}
                onChange={(e) => e.target.value && void routine({ time: e.target.value })}
                className="rounded-lg bg-surface px-2 py-1 text-[13px] text-fg outline-none focus:ring-2 focus:ring-accent/40"
              />
            </label>
          )}
          {!llmReady && <div className="text-[12.5px] text-muted">{t("Add a model first; the feed is written by your agent.")}</div>}
        </div>
        {open && <>
          <ConnectedContextSettings />
          <PublicWatchSettings />
        </>}
        <button
          type="button"
          onClick={() => void save(true)}
          disabled={saving || writing || !data || !llmReady}
          className="flex w-full items-center justify-center gap-2 rounded-full bg-surface-2 py-2.5 text-[15px] font-medium disabled:opacity-60"
        >
          {writing ? <Loader2 size={16} className="animate-spin" /> : <Sparkles size={16} className="text-accent" />}
          {writing ? t("Writing…") : t("Prepare now")}
        </button>
        <button type="button" onClick={() => void save()} disabled={saving || !data} className="h-[46px] w-full rounded-full bg-accent text-[15px] font-semibold text-accent-fg disabled:opacity-60">
          {t("Save")}
        </button>
      </div>
    </Sheet>
  );
}

function FollowupCard({ item, onReview, onHide }: {
  item: FeedFollowup | WaitingFollowup;
  onReview: () => void;
  onHide: (choice: "tomorrow" | "dismiss") => Promise<void>;
}) {
  const t = useT();
  const [saving, setSaving] = useState(false);
  const hide = async (choice: "tomorrow" | "dismiss") => {
    setSaving(true);
    try { await onHide(choice); } finally { setSaving(false); }
  };
  let heading: string;
  let title: string;
  let detail: string | null;
  switch (item.kind) {
    case "waiting": {
      const date = [item.due, item.time].filter(Boolean).join(" ");
      heading = t("You were waiting for a reply");
      title = item.subject;
      detail = item.sender ? t("Expected from {sender} by {date}", { sender: item.sender, date }) : t("Expected by {date}", { date });
      break;
    }
    case "overlap":
      heading = t("Calendar overlap");
      title = item.titles.join(" · ");
      detail = t("{start} to {end}", { start: timeShort(item.start), end: timeShort(item.end) });
      break;
    case "review":
      heading = item.reason === "proposal" ? t("Plan change to review") : t("A goal step is blocked");
      title = item.title;
      detail = item.detail;
      break;
    case "goal":
      heading = item.days_until === 0 ? t("Due today") : item.days_until === 1
        ? t("Due tomorrow") : t("Was due {date}", { date: item.due });
      title = item.title;
      detail = item.next_step && t("Next step: {step}", { step: item.next_step });
      break;
  }
  return (
    <FeedCard>
      <article aria-label={heading} className="space-y-2 p-4">
        <div className="flex items-center gap-2 text-sm text-muted"><CalendarClock size={16} />{heading}</div>
        <h3 className="font-semibold">{title}</h3>
        {detail && <p className="text-sm">{detail}</p>}
        {item.kind === "waiting" && <details className="text-sm text-muted"><summary className="cursor-pointer">{t("What this is based on")}</summary>
          <p className="mt-1">{item.quote}</p>{item.correction && <p className="mt-1">{item.correction}</p>}</details>}
        {item.kind === "review" && item.note && <p className="text-sm text-muted">{item.note}</p>}
        <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
          <button type="button" onClick={onReview} className="font-medium text-accent">{item.kind === "waiting" ? t("Edit follow-up message") : item.kind === "overlap" ? t("Discuss overlap") : t("Review goal")}</button>
          <button type="button" disabled={saving} onClick={() => void hide("tomorrow")}>{t("Remind me tomorrow")}</button>
          <button type="button" disabled={saving} onClick={() => void hide("dismiss")}>{t("Dismiss")}</button>
        </div>
      </article>
    </FeedCard>
  );
}

/** Today's events (and tomorrow's, when today is done) from the connected calendars. */
function TodayBlock({ data, onAsk }: { data: CalendarData; onAsk: () => void }) {
  const t = useT();
  // the server sends what overlaps today and tomorrow; what began by today is today's
  const isToday = (e: CalendarEvent) => e.start.slice(0, 10) <= data.today;
  const todays = data.events.filter(isToday);
  const later = data.events.filter((e) => !isToday(e));
  const now = new Date();
  const over = (e: CalendarEvent) => !e.all_day && new Date(e.end) < now;
  const broken = data.feeds.filter((f) => f.error);
  const showTomorrow = todays.every(over) && later.length > 0;
  const list = showTomorrow ? later : todays;
  return (
    <div className="rounded-3xl border border-border/70 bg-surface shadow-sm px-4 py-3.5">
      <div className="flex items-center gap-2 text-[12px] uppercase tracking-wide text-muted font-semibold">
        <CalendarDays size={13} /> {showTomorrow ? t("Tomorrow") : t("Today")}
        {list.length > 0 && <span className="ml-auto normal-case tracking-normal font-normal">{t("{n} scheduled", { n: list.length })}</span>}
      </div>
      {list.length === 0 ? (
        <div className="mt-1.5 text-[14px] leading-snug text-muted">{t("Nothing on the calendar today.")}</div>
      ) : (
        <ul className="mt-1.5 space-y-1">
          {list.map((e) => (
            <li key={`${e.uid}-${e.start}`} className={cx("flex items-baseline gap-2.5 text-[14px] leading-snug", !showTomorrow && over(e) && "opacity-50")}>
              <span className="w-[86px] shrink-0 tabular-nums text-[12.5px] text-muted">
                {e.all_day ? t("all day") : `${e.start.slice(11, 16)}–${e.end.slice(11, 16)}`}
              </span>
              <span className="min-w-0 flex-1">
                <span className="font-medium">{e.summary}</span>
                {e.location && (
                  <span className="text-muted text-[12.5px]">
                    {" "}
                    <MapPin size={11} className="inline -mt-0.5" /> {e.location}
                  </span>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
      {broken.length > 0 && <div className="mt-1.5 text-[12px] text-rose-600 dark:text-rose-300">{t("{name} could not be read", { name: broken.map((f) => f.name).join(", ") })}</div>}
      <button type="button" onClick={onAsk} className="mt-2 text-[12.5px] text-accent font-medium">
        {t("Ask about your week")}
      </button>
    </div>
  );
}

/** Markdown down to its words for a three-line preview. */
function plain(md: string): string {
  return md
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/(\*\*|__|`)/g, "")
    .replace(/^\s*[-*+]\s+/gm, "• ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .trim();
}

function FeedRow({ item, unseen, onOpen }: { item: FeedItem; unseen: boolean; onOpen: () => void }) {
  const t = useT();
  const icon =
    item.kind === "artifact" ? (
      <FileText size={18} />
    ) : item.title.startsWith("New mail: ") ? (
      <Mail size={18} />
    ) : item.title.startsWith("Coming up: ") ? (
      <CalendarClock size={18} />
    ) : item.title.startsWith("Webhook: ") ? (
      <Webhook size={18} />
    ) : (
      <Sparkles size={18} />
    );
  return (
    <div
      className={cx(
        "relative w-full text-left rounded-3xl border bg-surface shadow-sm px-4 py-3 active:scale-[0.99] transition",
        unseen ? "border-accent/40" : "border-border/70",
      )}
    >
      <div className="flex items-start gap-3">
        <div aria-hidden="true" className="mt-0.5 rounded-2xl bg-surface-2 p-2 text-muted">{icon}</div>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <button type="button" onClick={onOpen} className={cx("min-w-0 truncate text-left font-semibold text-[14.5px] leading-snug", WHOLE_CARD, "after:rounded-3xl")}>
              {localLabel(item.title)}
            </button>
            {unseen && <span className="h-2 w-2 rounded-full bg-accent shrink-0" />}
          </div>
          {item.text && <div className="mt-0.5 text-[13.5px] text-muted leading-snug line-clamp-3 whitespace-pre-wrap">{plain(item.text)}</div>}
          <div className="mt-1.5 flex items-center gap-2 text-[12px] text-muted">
            <span>{relativeTime(item.ts)}</span>
            <span>·</span>
            <span className="truncate">{item.device_name ? t("From {device}", { device: item.device_name }) : item.thread === "main" ? t(item.thread_title) : item.thread_title}</span>
            <span aria-hidden="true" className="ml-auto flex items-center gap-1 text-accent font-medium">
              {item.kind === "artifact" ? t("Open") : item.thread ? t("Open chat") : t("Read")}
              <ArrowRight size={13} />
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}

function groupByDay(items: FeedItem[]): Array<[string, FeedItem[]]> {
  const today = new Date();
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  const label = (iso: string) => {
    const d = new Date(iso);
    if (d.toDateString() === today.toDateString()) return t("Today");
    if (d.toDateString() === yesterday.toDateString()) return t("Yesterday");
    return d.toLocaleDateString(intlLocale(), { weekday: "long", month: "short", day: "numeric" });
  };
  const map = new Map<string, FeedItem[]>();
  for (const it of items) {
    const k = label(it.ts);
    map.set(k, [...(map.get(k) ?? []), it]);
  }
  return [...map.entries()];
}
