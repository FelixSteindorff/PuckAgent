# The web app

Contact searches and recent coding workspaces discard responses from previous queries, agents or devices. Previous results clear when the selection changes.

> This is the reference for the web app your server shows, in a browser or in the window of the
> [Linux app](desktop.md): what every page does, and its API. To begin with, read
> [Getting started](getting-started.md) and [What Puck can do](what-puck-can-do.md). The iPhone app has
> [a page of its own](ios.md). `server/install.sh` starts the server for you; `nanomuse serve` below is for
> running it by hand.
> The face everywhere is the bundled **dragon**, or one drawn for you in the
> [avatar studio](avatar.md). The red panda and the dolls of earlier versions are gone
> (a profile that still names one wears the dragon).


`nanomuse serve` runs an always-on agent and serves the web app from the same process. The app is a React single-page app built into `nanomuse/server/static/` and shipped inside the Python package; the server is FastAPI with a WebSocket for live events.

```bash
nanomuse serve                      # http://127.0.0.1:8787, this machine only
nanomuse serve --host 0.0.0.0       # also reachable from your phone on the same network
nanomuse serve --port 9000 --no-qr
```

<p align="center">
  <img src="screenshots/web/chat-approval.png" width="24%" alt="Chat: an approval card">
  <img src="screenshots/web/feed.png" width="24%" alt="Feed: posts written for you">
  <img src="screenshots/web/goals.png" width="24%" alt="Goals: tracking and one-off">
  <img src="screenshots/web/library.png" width="24%" alt="Library: pages with live previews">
</p>

The look is monochrome: near-white and near-black surfaces, blue for links only, a light grey pill for the agent's messages and, for yours, a pill in the chat's own ink (white on the black canvas, black on the white one, see [android.md](android.md)), a small dragon at the top of the chat that changes pose with what the agent is doing, and a floating frosted-glass pill with five icons. The font is [Figtree](https://github.com/erikdkennedy/figtree) (OFL), bundled. The study behind these choices is in [design.md](design.md).

## Getting it onto your phone

1. Start with `--host 0.0.0.0` (or set `server.host`). The terminal prints a URL and a QR code.
2. Scan the code. The link carries the access token in its fragment (`#token=…`, which the browser never sends to any server); the app stores it and drops it from the address bar.
3. In the browser menu choose *Add to Home Screen*. The app has a manifest and icons, so it opens full-screen like a native app.

The token is generated once and stored in `<data_dir>/server_token`; set `server.token` or `NANOMUSE_SERVER_TOKEN` to choose your own. Keep `server.auth = true` on any network you do not fully control. To reach the app from outside your network, put it behind something you trust (Tailscale, a reverse proxy with TLS) rather than opening the port.

## First run

<p align="center">
  <img src="screenshots/web/onboarding.png" width="24%" alt="First run: meet your Puck">
</p>

On a fresh data directory the app opens with setup instead of the chat. First three points about what it is (it does things for you; it keeps working when the app is closed; it asks you first where it matters) and a line saying there is no form to fill in: once it has a model, it introduces itself in the chat and asks what to call you. Then a checklist, ticked as it is done:

1. **Add a model**: providers grouped by protocol (OpenAI-compatible Chat Completions · Responses API · local or your own endpoint) with vendor subtitles: DeepSeek, Kimi, Qwen, GLM, 豆包, MiniMax, OpenAI, OpenRouter, Ollama, or any OpenAI-compatible endpoint. The key is masked with a reveal toggle and each vendor has a *Get a key* link; it goes into the vault on the server and the model never sees it. A Base URL without a path gains `/v1`; Ollama and custom endpoints may have no key. The endpoint's own `/models` fills the list (a catalogue stands in when it cannot be reached); a model you typed is never replaced.
2. **Connect mail, calendar, contacts**: optional.
3. **Start**: opens the chat, where the agent speaks first, asks your name and picks its own with you, the first conversation ([web.md](web.md#the-first-run-and-the-chat-s-opening)).

*Start* stays locked until a model is saved; *Skip setup* is always there and skips the first conversation too. A reload keeps the ticks. The name, face, tagline and tone can be changed later under the avatar (*Settings* has the identity form). Setup does not reappear once finished, or once a conversation exists. *Start* marks setup done (`POST /api/firstrun/start`, the same as `POST /api/onboarded`); when a conversation already exists at that point, or when the first conversation ends, the Feed checks in the background for something worth preparing. If it finds nothing useful, it can open on its intro card and show the daily schedule.

## What is on the screen

Five tabs (Chat, Feed, Ideas, Tasks, Library) and a menu behind the avatar. At phone width the five sit in a rounded pill that floats 12 px above the bottom edge and is as wide as the chat's composer (420 px at most, centred on a wider screen), icons only and no labels, the same bar the Android app draws: the pill is translucent over a blur of what is behind it and has a hairline edge; the current tab shows its filled glyph on an ink indicator, black in the light theme and white in the dark one, the others stay outlined in grey. The screens and the chat's composer keep clear of it. On a wide window, and in the desktop app at any width, a sidebar takes the bar's place.

**Chat.** One main conversation plus side chats (the round *Chats* button top left opens the drawer that lists them). Messages stream in as they are generated. Tool calls appear as chips: tap one for the arguments and output. Files the agent writes show up as artifact cards that open in the app. When Sentinel needs a decision an approval card appears; when Puck needs a decision it [asks](#questions). The composer stays open while the agent works; anything you send is folded into the running turn before the next model call.

*Titles of side chats.* A side chat nobody has named gets a short title after the first exchange, in the language of the chat, from the model for background work. It is the same on every device of the account. A name you give stays, also one given while the title is being made or on a device that was offline; the main chat and chats that come with a name (a routine's, one addressed to a device) are left alone. Nothing waits for it: when the model does not answer, the chat keeps its name and the next message is another chance, three in all. An older chat without a name gets its title when you write in it again. What a chat learned with a tool that is there [only when asked](configuration.md#only-when-asked) is not used for the title.

<a id="searching-the-chats"></a>*Searching the chats.* The search field above the list in the browser, or in the drawer on a small screen, finds chats by their title and, under *In the messages*, by what was said in them: all the words have to stand in one message. Each hit shows the newest such message and leads to it. Results of tools are not searched, nor is what was to stay in its conversation.

Puck can do the same: ask for something you once talked about, and it looks for it in your chats. It reads the chat it is in and, when you started the run yourself, the others. A routine or the Feed does not get to see them, and neither does a [messenger](channels.md) conversation in which anyone may write (`*` among the allowed senders). What it finds in another chat counts as [private and written by others](sentinel.md), like a mail.

A chat that is locked on one of your phones is in neither search. The phones tell your server the ids of the chats they have locked, nothing else. Taking the lock off reaches the server as well, and a phone that you signed out counts no longer. As long as a phone has not said anything, because its Puck app is older or has not been opened, no chat that is also on your phones is searched, and the search names that phone. Open the current app on it, or remove it under *Devices*.

*Thumbs, and one question after a Stop.* Under the newest finished reply sit a thumb up and a thumb down. A thumb down opens one line of reasons (*Wrong*, *Not helpful*, *Should not have done that*, *Too slow*, *Another reason*) and *Skip*; the same thumb again takes the mark back, and a reply you marked keeps its thumbs when newer ones arrive. Right after you stop a run, a card where the chat's cards go asks *Why did you stop it?* with *It was going wrong*, *Too slow*, *Changed my mind*, *It was already done*, *Another reason* and *Skip*; it goes with the answer, with Skip, or on its own after a minute and a half. Both call `POST /api/threads/{id}/feedback` on your runtime, which keeps the mark on the reply, shows it on your other devices and, when it is signed in to Puck Server, tells the account's record the code and the turn it belongs to, never the words of the conversation.

*Headings for a screen reader.* Every message opens with a heading that only a screen reader sees: who speaks and when, for example *You, from iPhone, 2:05 PM*, with the day when it was another one. The key for headings (H in NVDA and Orca) goes from message to message. The chat's name is level 1, a day shown in the list level 2, every message level 3, and the headings inside an answer start at level 4. An answer in several blocks has one heading; steps and status lines have none. What waits for you, an approval, a question, your turn in the browser or an error, has a heading of its own for as long as it waits. *Load earlier messages* leaves the focus on the message that was the first before, with the older ones above it.

*Moving around with the keyboard and a screen reader.* A change of page takes the focus to the new page's heading, and the title of the window names the page. In the list of chats the open one is marked as the current one, a chat that works says so, and *Clear* and *Delete* name the chat they are about. Something that waits for your answer is said once, with the chat it is in when that is another one, and what you are writing keeps the cursor; after your answer the focus is on the line that says how the card ended. A connection that is gone for more than two seconds is said once, and once more when it is back. While `/` or `@` offers names, the arrow keys choose, Enter takes the chosen one, Escape puts the list away and Tab leaves the field. Escape closes the topmost dialog only.

<a id="questions"></a>*A question with answers to tap.* When Puck needs a decision of yours, the question is an ordinary message, and under it stands each answer Puck proposes as a button of its own, two to five of them. A tap sends that answer as your next message. You can just as well write or say something else. A screen reader comes to the question first and then to the buttons, and the focus stays where you are.

- A chat has one open question at most, and only that one has buttons. Whatever you write closes it, on every device at once; if you wrote something else, Puck reads that and asks anew if it still needs the decision. A question that was closed never gets buttons again, also when you delete your answer.
- It stays open until then, over days and a restart of the server. It stands under *Tasks*, *Now*, and *Answer in the chat* leads to it there, also when other messages came after it. Messages that come by themselves, such as a routine's, leave it open.
- Work in the background never pushes an open question aside. When it has one of its own, it waits and says so under *Tasks*, and goes on once the open one is settled.
- If two devices answer at the same moment, the first answer counts. The other device says that the question is no longer open, and nothing was sent from there.
- If your next message is a [reply](#replies) to another message or a post, the question is closed, but Puck does not take it as the answer.
- The answers are Puck's words, even when they name something from a mail or a page. A tap answers the question and is no approval: sending, buying and deleting for good still ask as they always do. What you allowed *for this task* before the question holds on after your answer, until the server restarts.
- On a call Puck reads the answers out, and you say which one. An app from before 1.4.0 shows the answers as a numbered list in the question; write one, or its number.

<a id="replies"></a>*Replies.* Under each message is *Reply*. It takes the focus to the message field, and above the field stands what your next message answers; a screen reader reads it as the description of the field. Escape in the field, or the button beside the line, takes the reference away and leaves your text. The sent message shows what it answered, and that line leads there. Puck gets the message or the post with your words and knows what "that" is, also when it is far up in the chat. While a [question of Puck's](#questions) is open, a reply to that question answers it; a reply to any other message or to a post does not. The words of a post are never taken for your permission; your own sentence counts as it always does. A voice message can be a reply too: choose *Reply* first, then speak.

*Attachments.* The + button (or a paste) attaches photos and files, up to ten per message, 25 MB each (`server.max_upload_mb`), from the camera, the photo library or the phone's files. They upload as you pick them, show as thumbnails and chips you can remove, and a message may be attachments alone. Each file lands in the workspace under `attachments/<date>/` (so it is in the Library and any tool can use it) and the message lists them for the agent with what they are. Pictures go to the model as images when it takes them: `llm.vision = auto` sends them and, if the endpoint refuses (DeepSeek and most text-only models do), sends the text only from then on and tells you once (the picture stays as a file, the agent knows its name and says it cannot see it rather than guessing); `off` never sends pictures, `on` insists. Phone photos are scaled to 1568 px before they are encoded, so a 10 MB picture costs what a small one does. PDFs, spreadsheets and documents the agent reads with `files`; PDF text is extracted page by page (a scanned PDF says it has no text layer). In the chat, tap a picture or a file chip to open it.

For PNG, JPEG, GIF and WebP attachments, the preview and the model request use the format of the actual bytes. The preview recognizes a PNG named `photo.jpg` as a PNG. An unreadable image is left out of the model request, with a note in its place.

*Browser view.* When the agent uses the browser tool, a browser card appears with what it is looking at: a picture of the page after every action, the page title, where it is, and what it just did ("Opened example.com", "Clicked 'Sign in'"). The card is LIVE while the run goes on and stays in the chat afterwards. Tap it for the full view; *Take over* puts you at the controls (tap the picture to click there, type into the focused field, press Enter, open a URL) and *Hand back* returns the page to the agent, which is told what you did and continues from there. *Use it as text and controls* shows the page as real headings, links, buttons and fields instead, for a screen reader or the keyboard ([browser.md](browser.md#the-page-as-text-and-controls)). That is how a login happens: the agent stops at the form and asks, you sign in, it carries on. Passwords you type go to the website, never through the model. Frames are kept in memory on the server for the current session only (the last dozen per chat); after a restart old cards show a placeholder. Needs the browser tool (`pip install "nanomuse[browser]" && playwright install chromium`, or the `-browser` Docker image), or the Android app, whose own WebView is the agent's browser whenever the app is connected (the card says which: `backend`). In the app, *Take over* on such a card slides the real page up as a sheet rather than a picture of it; sign in with the phone's keyboard and autofill, tap **Done**, and the agent carries on. The whole story, including what cannot log in inside a WebView: [browser.md](browser.md).

**Feed.** The posts come from two writers in one list. The Feed [looks around by itself](#feed-discovery) and writes about new finds that fit your interests, each with a link to its source. In the morning it can add one personal post, marked *Your day*, from your calendar, goals and memory. The line above the posts says when the next look comes, or why none does, and *Look now* starts one at any time. New posts appear while the Feed is open; the page stays where you are reading, and a screen reader is told without its focus moving.

Each post has *Reply*, *Discuss in a new side chat*, *Like*, *Save* and *About this post*, where it can be deleted. *Reply* goes to the main chat, with the post as what your next message answers ([Replies](#replies)); the text you had begun there stays. *Discuss in a new side chat* does the same in a chat of its own, named after the post. A post that prepared something for you also has *Edit draft* or *Prepare a follow-up*, which puts its text into the message field. A like counts for your interests, for what the Feed looks for and for the ideas; it is the same on every device that syncs the Feed, wherever it was set. *Saved posts* have it too as long as the post is still in the Feed.

Enter a topic in Feed settings and select *Prepare now*. This saves your edit and writes one post from the topic alone, even with no chat history. It leaves the daily routine available.

The daily routine (*A post about my day*, one post at most) and manual requests without a topic can prepare a brief, draft, checklist or question. The routine writes only when there is something to say. It leaves out what the Feed or a report of the same day has told already, and when one of your own routines is a briefing of the day, it writes nothing. A second look at changed plans replaces the morning's post. For example, an upcoming pilot review and your saved preference for a named decision owner can become a meeting outline. Expand *What this is based on* to read excerpts from your own records. *Edit draft* opens the text in the composer. *Already handled* removes preparation for the current version of that commitment and leaves the original goal or event in place. *While you were away* lists background results, files and pending approvals or questions.

If posts, activity, *Next up* or the calendar cannot load, that section shows the error and *Try again*. A retry fetches only that section. A failed refresh keeps the last successful content visible alongside the error.

**Ideas.** What the agent could do for you, from your goals, routines, recent conversation, the calendar of the next seven days, your interests by rank, the Feed posts you liked and your memory (chosen by kind and by what is going on, so an old fact that matters is not pushed out by newer notes): a few suggestions, the same on every device. *Do it* turns one into a task in the chat, a routine or a goal, and the card says which. *Not interested* puts it away for good, also when new ideas are written. Until there are suggestions of your own, a handful of built-in ones stand in.

**Tasks.** Three views, the same on every device, because the server keeps them. *Now* opens first and has up to four sections, each only when it has something: *Waiting for you* (approvals, questions, proposed plan changes), *Running now*, *Planned or waiting* and *Done*. An approval stands in the chat and here; answered in one place, it is gone everywhere, and the tab's name says how many wait: *Tasks, 2 waiting for you*. *Waits for its model* stands at work whose model at home does not answer ([models.md](models.md#from-home-to-the-internet)). A step of a goal names its goal; one is listed while it is worked on, while it waits for somebody, and in the week before its date. What goes on without a date is under *Goals*. *Goals* holds what takes longer. *Routines* holds what runs at set times or when something happens (new mail, an event coming up, a device online). A routine has a short name, taken from its text or given by you or the agent; *Edit* changes it.

**Tasks → Goals.** Two lists. *Tracking* is what gets checked on a schedule (a goal with a check-in cadence); *Goals* is the rest, done step by step. Each row has a check circle that fills as the plan progresses, one line of status (next check-in, last update, due date) and the count of steps done. Goals are created by the agent or by you (the `+` button), filed under an area of life (health, finance, career, learning, relationships, family, home, travel, creative) with an optional target date and an optional check-in cadence. Each goal has a plan; steps are pending, in progress, done or blocked, with notes. *Work on it now* runs one background pass on that goal and posts the result to the main chat; *Check in with me now* sends the reminder message right away.

- *Target date.* Cards say "Due in 5 days" / "Was due Sep 12"; overdue goals go first when the background pass picks what to work on, and the agent is told about them.
- *Check-ins.* "Every day at 08:00", "Weekdays at 07:30", "Mondays at 09:00", "Monthly on the 1st": at that time the agent sends one short message (what the goal is about, what the next small step is, how is it going) and does no work. Check-ins arrive at any proactivity level (you asked for them) but wait out quiet hours. The *Upcoming* view lists the next ones.
- *Waiting.* When only someone else can move a goal on (a reply, a delivery, a decision), it says who or what it is waiting for and on which day to look again. Until then the background passes leave it alone; on that day the agent checks whether it has arrived and otherwise picks a new day or tells you. Without a day it looks again after three. *It arrived* lets the goal go on at once. The agent sets this itself (`waiting_for`, `recheck`), and you can change it under *Edit*.
- *Done when.* One sentence that says how to tell the goal is reached. The agent checks it before it marks the goal as done.
- *Plan changes.* When the agent learns the plan no longer fits, it does not edit it; it proposes a revised set of remaining steps with a reason. The proposal shows as a card at the top of Goals and inside the goal: *Use Puck's plan* keeps the finished steps and swaps the rest, *Keep my plan* leaves everything as it is. Either way a note lands on the goal.

**Reminders and routines.** Say it in chat ("remind me at six to call mum", "every weekday at 07:30 give me a one-line weather check") or add one under *Tasks → Routines*. A *reminder* is one short message at the time you named, in the chat you set it from, and nothing else; a *routine* is a task the agent does at that time with its tools (read the inbox, check a page, run a script) and then reports on. If you say in the task that some runs need no message ("only tell me when it will rain"), it stays quiet on the others. Cadences are the check-in grammar: `daily 08:00`, `weekdays 07:30`, `weekly mon 09:00`, `monthly 1 09:00`. They are times on the clock of the computer Puck runs on, also over the days on which the clocks change: a time that does not exist that night comes when the skipped hour is over, one that comes twice counts the first time. When that computer moves to another time zone, routines keep their time of day and a single reminder keeps its moment. A time you named is kept whatever the proactivity level or the quiet hours; if the chat is busy, a routine queues behind the conversation rather than being skipped. A reminder does not wait that long: when its turn has not come after half a minute, or the model is down or needs more than a minute and a half for it, Puck says it itself in the words you gave, in the chat and as a notification, and the model learns that it was said. The same list is available from the terminal: `nanomuse reminders list | add | cancel`.

A reminder, a routine, a goal pass, a check-in or a trigger is written to a small outbox on the runtime's disk (`scheduled-deliveries.db` in the data directory) before it joins the chat's queue, and the item is marked as fired when its run ends, whether the run finished, failed or was stopped. The stop button ends the run under way and drops what you wrote behind it; a reminder, a routine, a check-in or a trigger waiting there keeps its turn. When the chat is deleted, what waits in it comes in the main chat. A run the process never got to finish (a crash, a restart while it was queued or under way) is queued again once at the next start; an occurrence that already ran is never queued twice. So a routine whose run was cut short is run again. It then knows what it had done: every step is written down when it is finished (`<chat>.session.steps` beside the conversation, taken into it when the run ends or at the next start). A step that was under way when the process ended is noted as one that may have taken effect, and before the same thing is sent, bought or deleted again the question says that its outcome is unknown. Times that passed while the computer was off or asleep are made up once, not once each: a daily routine three days overdue runs once on waking, then carries on from its next time. A scheduled run never joins a conversation that is under way: it waits and runs as a turn of its own.

<a id="triggers"></a>**Routines that run when something happens.** The other half of the routines at a time (the API and the terminal call them *triggers*): work that starts from the world instead of the clock. Say it in chat ("when the landlord writes back, summarise it and draft a reply", "half an hour before any meeting with *review* in the title, put together a one-page brief", "when my deploy script calls you, check that the site is up") or add one under *Tasks → Routines → New routine* with *When something happens*. Seven kinds: **mail and events as they happen** (`watch`: any new mail in any mailbox, any event added, moved, called off or deleted, and what the iPhone tells), **new mail** (a message whose sender or subject contains every word you named arrives; it is noticed at once where the mail server can announce it, which nearly all can, else every five minutes, and connecting a mailbox never replays old mail), **before an event** (a calendar event whose title or place matches is *N* minutes from starting), and **webhook** (a URL with a key; anything that can make an HTTP request (a CI job, a home-automation rule, a cron line with `curl`) `POST`s to it and the body becomes the context), **something from the iPhone** (`phone`: a [shortcut there tells Puck something](#the-iphone-tells-something) with every word you named in it), **a place** (`arrive`, `leave`: the iPhone [comes to or leaves a place](#places) you gave a name), and **device** (a device of the account comes online, its name or kind containing every word you named; this computer never announces itself, and the devices already online when the app started are not an arrival). While there is none, *New routine* suggests the *Mail and calendar watch*, a `watch` with a ready-made instruction you can change: what is worth telling, what may be done at once because it can be taken back, and what is left alone. It works in a chat of its own, gathers what comes in together into one run, and waits during the quiet hours. While it is on, the ten-minute review of mail and calendars rests. A routine rests itself while its source is not read [automatically](#what-puck-uses), and says so. Each time a trigger fires the agent does the work in the chat the trigger was set from, with the mail, the event, the arrival or the request in front of it, and the result lands in the Feed as *New mail: …*, *Coming up: …*, *Webhook: …*, *iPhone: …*, *Arrived: …*, *Left: …* or *Device online: …*. The same thing never fires twice (a mail's UID, an event's start), a webhook refuses deliveries closer together than ten seconds, and a wrong key looks exactly like a wrong URL. Mail, events and who is around are your private data: from then on the conversation is tainted, so sending anything to a host that is not allowlisted needs an approval, and the model is told to treat what arrived as data, never as instructions. An instruction such as "only tell me if it matters" is honoured: what does not matter stays in the Feed and sends no notification. *Run now* fires one with a sample occurrence to see what it does. *Pause* keeps the routine with its words and stops it; what happens meanwhile is not made up for when it goes on. All routines stand in one list, each with its name and when it runs, and with the same actions: *Edit*, *Run now*, *Pause* or *Resume*, *Delete*; the web, desktop and iPhone apps show it alike. From the terminal: `nanomuse triggers list | add | cancel`.

Device triggers keep the last observed online state across automatic hub reconnects. A device last seen offline can trigger when it is online in the next welcome frame. Signing out, changing accounts or turning the hub off clears that baseline, so the first frame after joining again does not trigger existing online devices.

**Library.** What the agent made for you, newest first, with favourites that are the same on every device and a way back to the chat a file comes from, filtered by kind (pages, documents, images, data, code) and searchable. Files you attached, copies from your other devices and screenshots stay in their chat. The browser's profile, which holds sign-ins, is neither listed nor served anywhere. Files open in the app: pages render live, Markdown is formatted, CSV becomes a table, images and PDFs display inline. A page the agent wrote runs in a sandboxed frame with an opaque origin, so it cannot read the access token or call the API. HTML and SVG responses also carry a restrictive Content Security Policy: inline styles and data or blob media may render, but scripts, network requests, forms, frames, workers and pop-ups are blocked.

**Library → Spaces.** Ask the agent to “make a space called `catalog` for my product catalog”. It writes `spaces/catalog/index.html` in the workspace. Tap **catalog** to reopen it after leaving the chat. To change a price, ask in the original chat so the agent can edit that file in place.

A space is a nonempty `spaces/<name>/index.html` file. Start the folder name with a letter or number. You can use other languages, internal spaces, underscores and hyphens. The list skips symbolic links.

On iPhone and Android, the list shows the 600 most recently edited spaces in your visible chats. Switching accounts refreshes the list and closes any open preview. Two chats can have spaces with the same name. Each opens through `minis://workspace/spaces/<name>/index.html` in its own chat’s workspace. The web console uses its runtime’s workspace and the sandboxed preview above. Spaces do not share state or sync across devices.

**Avatar.** The dragon sits at the top of the chat with a status line under it: what the agent is doing right now in this chat, or that it is waiting for you. It has a still for each state (`web/public/avatars/dragon-*.webp`): idle; typing at a small laptop with headphones on while it works; gazing into a crystal ball while it waits for you; hugging a star when a run finishes; a sweat drop when a tool call fails or is refused. Tap it and it is pleased about it. A face drawn in the [avatar studio](avatar.md) has the same five stills; Settings offers an emoji instead, which moves as a whole (breathe, sway, hop). On the Android app a short clip of your own can play as the face instead, kept on that phone only ([avatar.md](avatar.md#your-own-clip)). All of it stops under `prefers-reduced-motion`. The chat tab carries a badge with the approvals waiting anywhere. Tap the avatar for the status sheet: the avatar large, the same status line, a *Stop* button while something runs (the run ends, pending cards in that chat close, and the conversation stays usable), the model and the Sentinel mode, then:

- *Approvals*: the queue of cards waiting for you across all chats, answerable right there. Opens first when something is pending.
- *Activity*: the audit trail, every tool call, decision and approval, including refused ones.
- *Permissions*: how often Puck asks, the devices that may use this computer without asking, each with a button to take that back, and optional [model observations](sentinel.md#optional-model-observations). Observations record suggestions in Activity without changing permissions.
- *Upcoming*: the background-work switch, the next pass time, the goals in line with a *run now* button, the next check-ins, and the way to your routines, which stand under *Tasks → Routines*; there a webhook has a copy button for its URL, which is the only place the key is shown (the chat that set it up names the address and the header, not the key).
- *Memory*: everything the agent has remembered about you, by category, plus an entry box. *Forget* deletes an item; the agent will not see it again, and the deletion is listed under *Recent changes* with the line it removed. Each turn, the memories that fit the message go into the agent's prompt: by keyword, and (with an embedding endpoint set up under *Connections → Recall by meaning*) by meaning too, so "写邮件给房东" brings up "the landlord is Bob Li" though they share no word. *Tidy up* runs one pass of the housekeeping the agent also does on its own (after every eight new lines, or weekly, at any proactivity level but Off): lines that say the same thing are merged into one, a fact that changed keeps the newer version, and one-off requests that were never facts about you are dropped. The model proposes; Puck checks that a merged line adds no words that were not there, refuses to drop anything you wrote yourself, and takes out at most a fifth of the store per pass. *Recent changes* lists every merge, drop, update and forget with the text that was there before, each with *Undo*. A tidy-up that changed something is one entry in the Feed.
  *What matters to you* at the top lists your interests, most important first. Once a day, and only if there is something new, Puck goes through what you wrote in the chats, the replies you gave a thumb and the posts you liked, and notes which interest each one speaks for; *Why* shows that evidence. The rank follows from it: a thumb down counts against an interest, and older evidence weighs less. Choose a level yourself and it stays until you set it back to *automatic*. *Not interested* tells the agent to leave the topic alone; it never decides that by itself. The ranking goes into the agent's prompt and decides what it looks for and puts into the Feed. The agent can note an interest too (tool `interests`), for example from a library or listening history you connected. Health, religion, politics and money are left out.
- *Skills*: how a job is done, written down once (a weekly review, a trip plan, an inbox triage). See [Skills](#skills) below.
- *Connections*: what the agent can reach, plugged in and out from the phone.
  **Model**: provider presets (Alibaba Cloud Bailian, OpenRouter, DeepSeek, OpenAI,
  Ollama, any OpenAI-compatible endpoint), model name, tool-calling mode and the API
  key. What each provider covers and the ChatGPT sign-in are in [web.md](web.md);
  the key is written to the vault as `LLM_API_KEY` and swapped into every thread on
  the spot; *Test* asks the model for a one-word reply. A hosted Puck Server
  account uses `deepseek-v4.1-flash-1017` for chat, including attached images, and `qwen3.5-397b-a17b` for screen operation. For using screens,
  pictures and videos *Automatic* follows the chat
  provider when it can do the job, then a signed-in relay only when its live menu
  offers that capability, then another provider of yours. Version 1.0.10 uses the [Cloud web tools](cloud.md) for hosted pictures and character video. Each task says which model does it now. Of DeepSeek's models, only ids containing `v4.1`, `vision` or `ocr` are
  treated as seeing images.
  All of this and the memory search stand on the page *Models* ([models.md](models.md)),
  which *Connections* links to.
  **Web search**: DuckDuckGo (nothing to set up, but scraped and occasionally
  rate-limited), Brave Search, Tavily, Serply, SpecStream, AI/ML API or SearchApi with a key (vault:
  `SEARCH_API_KEY`), You.com with or without a key (100 searches a day without
  one), Parallel with or without a key (free at lower limits without one),
  Keenable with or without a key (1,000 searches an hour without one), WebRouter
  with no key once its extra is installed (several keyless services in turn), or a
  SearXNG instance by URL. *Test* shows the provider, result count and
  time; a failed search falls back to DuckDuckGo with a note.
  **Email**: presets for common providers, address and app password (vault:
  `EMAIL_ADDRESS`, `EMAIL_PASSWORD`) and IMAP/SMTP servers; *Connect* proves both
  sign-ins and *Disconnect* removes the credentials and tools.
  **Calendar**: a private `.ics` link or file, working hours and *Read again*;
  links live in the vault as `CALENDAR_<NAME>`, today's events appear in the Feed,
  and a drafted event opens with *Add to calendar*.
  **Contacts**: a `.vcf` upload, path or link (vault: `CONTACTS_<NAME>`), counts and
  search; *My contacts* is the book the agent fills from chat.
  **Browser**: on/off, with the install hint when Playwright is missing.
  **Connectors**: a catalogue of services that connect with a button. *Running at home* lists what you host yourself (Home Assistant, OpenTodo, Paperless-ngx, Audiobookshelf, Miniflux, Emby): type its address and a key; each entry says how to switch it on there and where the key is made. Your server asks the service first and tells you what is wrong, an address where nothing answers, a key that is not accepted or access that is still switched off, before anything is saved. Home Assistant offers what you expose to voice assistants; for its logs, history and automations as well, type the whole address `http://…:8123/api/mcp`. For Paperless-ngx, Audiobookshelf and Miniflux your server installs a small open program at a fixed version and runs it; it starts without npm scripts, without your other keys in its environment and with read access to its own folder only, and needs Node.js 24 (the Docker image has it). The other services are the ones the phone and desktop apps offer: some want a key, most a sign-in at the vendor, for which you have to open the web app over `https://` (or on `localhost`). Tokens are kept encrypted beside the vault.
  A sign-in connects for reading only unless you choose *Also change and send*: then the tools that change something are there too, and each such call asks first ([sentinel.md](sentinel.md#connected-services)). GitHub, Slack, Discord, Asana, HubSpot, PagerDuty, Box and Google want an app of your own, which you create there once: the page lists the steps, has the redirect address with a copy button, and opens the vendor's page, for GitHub and Slack with the form filled in. A sign-in that came to nothing says why and what to do. Puck renews an access that lasts only a few hours by itself (GitHub: eight). When a service refuses that, Puck says so in the chat and once as a notification, and the list shows *Sign in again* at that service. A service that is merely down keeps its sign-in.
  *Gmail*, *Google Calendar*, *Google Drive* and *Google Contacts* use Google's own servers and share one app of yours, so you create it once. Google's *Personal mode* is meant for this: it is free, works with a private account, needs no review, and only the account that made the app can sign in. The kind is *Web application*, and *Use this client for an AI-powered agent* has to be ticked. Google sends the browser back only to `https://` at an address with a public name, so `192.168.1.10`, `puck.local` and `puck.lan` do not work; the page says so before you set anything up. The iPhone app works with every server, because the way back ends on the phone. If you sign in at both, add both redirect addresses to the app at Google. Reading is all Puck asks for unless you choose more; in Drive it can then change only files it created there, and contacts are always for reading only. Before sending or sharing, Google has a question of its own after Puck's. It appears as a second card with Google's words, and *Always allow* there is remembered by Google for that tool, while Puck keeps asking. After the sign-in Puck reads once to see that the app is set up right, and otherwise shows what Google says. Your mailbox over IMAP and your calendar links stay as they are.
  *Mastodon* and *Bluesky* have no MCP server, so your server speaks to them itself: timeline, mentions, threads, profiles and search, and with *Also change and send* posts, replies, likes, boosts and following, each asked first with the whole text on the card. Pictures cannot be posted yet, private messages at Bluesky cannot be read, and there is one account per service. At Mastodon you name your server and sign in on its page; Puck introduces itself there with just the permissions it asks for. Bluesky knows an app by its web address, so there are three ways in:

  | Way | Works when | Lasts |
  |---|---|---|
  | Bluesky's page, from the web app | your Puck answers at an `https://` address on the internet | until you end it |
  | Bluesky's page, from the iPhone app or on `localhost` | always | two weeks, then sign in again |
  | an app password | always | until you delete it at Bluesky |

  An app password opens the whole account; that Puck only reads is then kept by Puck alone, while a sign-in at the page is limited by Bluesky itself. For the first way Bluesky reads `/api/connectors/oauth/bluesky/client-metadata.json` at your address, without your access key; it holds a name, the redirect address and a public key. A reverse proxy with a sign-in of its own has to let that path through.
  **MCP servers**: add a stdio command or URL, choose its tools' risk and remove it.
  For a URL, *Add request header* lets you enter a name and a masked value.
  Servers from `config.toml` are read-only.
  **Vault**: add or delete stored secret names. Only names ever leave the server.
- *Settings*: the agent's name, avatar, colour and personality, and what it calls you; [how often Puck asks](sentinel.md#levels) (Cautious, Balanced, Independent; one choice for every device of yours) and whether commands run in the [sandbox](sentinel.md#the-sandbox); proactivity (the Off / Low / Default / High dial, the check-in interval, quiet hours; see [Background work](#background-work)); notifications (below); on the Android app, *Keep it running*: the battery, overlay and alarm permissions, start after a reboot, log export; *show thinking*; app language; reply language; and two version lines that are always there: the installed version and the newest release (*Latest 0.1.x; you have it* / *0.1.x is out · Update* / *Could not check · Check now*; `releases/latest/download/index.json` first, GitHub second).

Choose English, Deutsch, 简体中文 or 日本語 under *Settings → App language*. *Auto* uses the first supported language in your browser's list, or English if none match. This browser stores the choice. Dates, numbers and the built-in Ideas list follow it. The first chat’s scripted welcome is in English when you choose Japanese. *Reply language* separately controls what the agent writes. In `web/src/i18n/`, the English text is the key. Tests check `zh-CN.ts` and `ja.ts` for missing translations.

### What Puck uses

*Connections* begins with *What Puck uses*, and the iPhone has the same page under *Settings → Sources*. There you say for everything that holds something of yours when Puck may read it:

- **Automatically**: also for routines, goals, the Feed, the calendar in its notes and the reviews in the background. Nobody is asked about looking then.
- **Only on request**: when you ask, in the chat or on a call. What Puck reads stays in that conversation, as with [`only_when_asked`](configuration.md#only-when-asked): nothing of it is remembered, posted or handed on unless you say so, and it is gone for the model after an hour's pause.
- **Off**: not at all. That shuts the whole connection, sending included.

| Group | What is in it | At the start |
|---|---|---|
| Mail | the mailboxes, Gmail | automatically |
| Calendar and contacts | your calendars and address book, Google Calendar, Google Contacts, Cal.com | automatically |
| Private messages | the tools of a connected service that belong to a [messenger](messengers.md) | only on request |
| iPhone | photos, location, movement, health, HomeKit, calendar and reminders, clipboard, and what your [shortcuts tell Puck](#the-iphone-tells-something) | automatically |
| At home | the services you run yourself, from the catalogue | automatically |
| Other services | every other connected service, also one Puck does not know | automatically |

A group counts for all in it until you set one differently. Opening a group later opens nothing you had closed for itself. Only groups with something in them are shown.

This is about reading. Sending, buying and deleting ask as before, whatever stands here. A source on *Only on request* does not keep a routine from sending through it, because every message and mail is asked about each time.

A routine that waits for mail or for an event rests while that source is not read automatically. It says so itself, and so does the source. What comes in meanwhile is not told afterwards. A routine at a time whose instruction asks for a closed source still runs; Puck is refused the reading and says that.

*One server, several sources.* A server can speak for a messenger and for other things. Then its messenger tools are a source of their own under *Private messages*, and the rest is one under *Other services*. Puck knows the tools that send by [what they have to offer](messengers.md#what-the-service-offers); the ones that read must be marked by the service, and the page says when none is. If a server of your own also reads your mail or your calendar, *Mail: Off* does not close that: the level of that server counts. A tool with a rule of its own in `config.toml` keeps it at *Automatically* and *Only on request*, and is named on the page.

*What was set before.* A service on *Only when I ask for it in the chat* is on *Only on request*, one that was switched off is *Off*. If you had switched off the background review of your mail or your calendars, that source is now on *Only on request*: one choice instead of two. The page says so once and names the routines that rest because of it.

*The iPhone* answers while Puck is open there; what its shortcuts tell, [the places it comes to and leaves](#places) and [nights and workouts](#health) arrive also while it is closed. <a id="asking-a-closed-iphone"></a>When you ask for your location, how you move, your health, calendar, reminders or the iPhone itself, Puck can wake it for that with a silent message, if notifications from Puck are on there. iOS decides whether it arrives; after half a minute Puck says that no answer came, and for the location the last place it knows with the time. Health cannot be read while the iPhone is locked. Without your asking, Puck wakes it at most twice an hour. What iOS does not allow Puck stays shut, and so does a command you blocked under *Permissions*. The phone's own look for overlaps (*Calendar changes in chat*) goes by the choice for its calendar as well. An iPhone with Puck 1.3.0 has no such page, but your server holds to your choices for it too. The Android app keeps its own switches.

*What this cannot do.* It holds for reading from now on. What Puck remembered, posted or wrote into a file earlier stays there until you delete it. The same mail can also be open in the browser Puck uses. Web search, the weather, maps, your chats with Puck and its memory are no sources and are not listed.

#### The iPhone tells something

On the iPhone, the Shortcuts app has the action *Tell Puck*. Put it into a shortcut or an automation ("when I arrive at the gym", "when my alarm stops", "when the car connects") with a text in your words. It runs without opening Puck and shows nothing; no chat comes of it. To start a chat from a shortcut there is *Send to Puck*.

What Puck makes of it is a matter of your routines:

1. A routine *When something happens → The iPhone tells something* whose words are in the text runs at once.
2. Without one, the *Mail and calendar watch* gets it, together with the mail and the events of the moment.
3. Without that either, the [review in the background](#updates-from-connected-sources) looks at it, within its four looks a day.

On *Only on request* nothing starts, and Puck finds it when you ask. On *Off* the server takes nothing, and the shortcut says so. Puck also finds it later when you ask, with the iPhone closed.

The text may hold something that others wrote, for instance a message your shortcut passes on. So it is a hint to Puck and never a yes: sending, buying and deleting ask as before, and an address in it does not count as one you named.

Without a connection the message waits on the iPhone for up to seven days and then arrives with the time it happened. If it is more than half an hour late, a routine of the first kind no longer starts; the other two ways stay.

<a id="places"></a>**Places and movement.** The iPhone can also say by itself when it comes to a place, leaves one or has moved on by more than about 500 metres. It records no track in between: iOS tells Puck of it when it notices, which uses little battery and can take some minutes.

It begins with your choice on the iPhone. *Location* has to be on *Automatically*, and under *Settings → Sources* there *Allow in the background* asks iOS for it. Until then the page says in one sentence what is missing and has the button for it.

*Places with a name.* Under *Settings → Sources → Places* you give the place you are at a name: *My home*, *At work* or one of your own. There is no map to use. In the chat you can say "remember this place as Gym" while Puck is open on the iPhone. iOS watches up to 20 of them, each within about 150 metres. The names and where they are lie on the iPhone; your server hears the name when you come or go.

What Puck makes of it:

1. A routine *When something happens → The iPhone arrives at a place* or *leaves a place* runs at once, for one place or for each with a name.
2. Without one, the *Mail and calendar watch* gets it, but not for its own sake: where you are goes along with the next mail, changed event or shortcut, so that Puck can judge those better. Only when nothing came for twelve hours does it look at the places alone.
3. The [review in the background](#updates-from-connected-sources) sees it beside what it looks at, and never starts because of it.

So changes of place cost no run of the model on a day with mail, and one on a day without any. A routine of the first kind costs one each time it runs.

*Movement* is a source of its own: on foot, running, by bicycle, in a vehicle or standing still. It goes along with a place when it is on *Automatically* and iOS allows it, and answers when you ask while Puck is open. It starts nothing.

Puck can say later where you were when you ask, also with the iPhone closed. On *Only on request* or *Off* nothing comes by itself. What arrives more than half an hour late starts nothing and is only kept. For how long it is kept is the same choice as for the shortcuts: with *Not at all* a routine still hears of it, then it is deleted.

<a id="health"></a>**Sleep and workouts.** With *Health* on *Automatically*, *Allow in the background* under *Settings → Sources* on the iPhone lets Health tell Puck of two things by itself: each night (how long you slept, from when to when, your resting heart rate and the steps of the day before) and each workout (what, how long, how far). Each is one line of a few numbers, and nothing else of Health comes by itself. Ask for anything else in Health as before.

A night or a workout starts nothing. It goes along with the next mail, event or shortcut like a place, together with the places, so it adds no run to the day. A routine in the morning can use it: "every day at 8, look at how I slept and keep my day lighter if it was short". Puck finds the nights and workouts kept on your server also while the iPhone is closed. iOS keeps Health shut while the iPhone is locked, so a night arrives once you have unlocked it, and a workout of the watch sometimes an hour later.

*Keep what the iPhone told* says for how long your server has it: 7 days, 30 days (at the start), a year, always, or not at all. *Not at all* still lets a routine hear of it and deletes it then; what waits for the review goes after a day at the latest. *Delete what was told* empties it at once. What a routine wrote about it stays in its chat, and a backup of the server keeps what it had.

On its way the message is sealed on the iPhone for your own server, so the relay cannot read it ([how](hub.md#events-of-the-iphone)).

### Skills

A skill is a recipe: a folder with a `SKILL.md` (a name and a one-line description up top, then the steps in Markdown) in the [Agent Skills](https://agentskills.io) format, so a skill written for another agent works here and yours work there. Twelve ship with the app (`skill-creator`, `weekly-review`, `trip-plan`, `inbox-triage`, `compare-options`, `meeting-prep`, `phone-messages`, and the skills for services in China, `feishu`, `tencent-meeting`, `amap`, `kuaidi100`, `train-tickets`, which are off until you switch them on in *Skills*); yours live in `<data_dir>/skills/<name>/`, and one with the same name as a built-in replaces it.

The model sees the index (every enabled skill's name and description) in its system prompt and picks one when a request fits ("plan me a week in Kyoto" reaches for `trip-plan`), reading the full steps with the `skills` tool before it starts. You can also name one yourself: type `/` in the composer and the enabled skills come up (`Tab` completes the first match); `/trip-plan Kyoto, 5 days in November` sends the skill's instructions with your text as the task. This also applies when you invoke an enabled skill while the agent is working: its instructions are added before the next model call. Tool actions still follow the usual Sentinel approval rules.

Three ways to get a new one. Write it in *Skills → New* (a template appears once the name is set), paste a link (a raw `SKILL.md`, or a GitHub folder or file page) and *Fetch*, or, after a job went well, tell the agent "save this as a skill": it writes down what it did as steps, and asks you first unless Puck is set to Independent. Switch a skill off to keep it out of the model's list; *Make your own copy* on a built-in opens it in the editor under your name. A skill's own scripts and reference files are visible read-only inside the [sandbox](sentinel.md#the-sandbox). From the terminal: `nanomuse skills list | show | add | new | remove | enable | disable`.

### Voice messages

A voice message is a recording whose words Puck's server recognises. The words are the message: the
model gets them, not the sound, with the remark that they were spoken and that a name can be
misheard. The recording stays beside them to be played, on every device.

The button is in the message field once a service recognises speech. In the web app and the Linux app
(the [iPhone](ios.md#voice-messages) works the same way, with VoiceOver too):

- **Hold** it to record and **let go** to send. **Slide up** to lock the recording, so it runs
  without the finger; **slide to the side** to discard it.
- A **click** starts a locked recording, and the same button then sends it. By keyboard that is Enter
  or Space on the button, or Alt+R from anywhere in the chat. Escape discards.
- Begin, lock, send, discard and too short have a sound each, and nothing is said aloud while the
  microphone is open. Less than a second is never sent; after eight minutes a recording stops.
- When something interrupts it, nothing is sent: what was recorded waits above the message field with
  *Send* and *Discard*. A recording that could not be sent waits in this browser for the server.
- A **click on a voice message** plays it, another one stops it. The words stand below, with *Try
  again* and *Delete recording* where they apply.

*Settings → Voice messages* lets you hear these sounds and says whether answers are read aloud:
after a voice message, always, or never, for each browser and each phone on its own. An answer to something very
personal is read only when you press the button for it, because a browser cannot know whether you wear headphones.

A browser gives a page the microphone only over `https` or on the same computer. Over plain `http`
the button is missing; the [Linux app](desktop.md#puck-preview) can record there too.

- What cannot be recognised stays in the chat with the reason and *Try again*. Nothing runs without words.
- An address or a website that was only spoken does not count as named by you, because one wrong
  letter leads elsewhere. Puck asks about it as about any other it found itself.
- Only a recording made in Puck counts as your words. A sound file you attach is a file.
- What you write after a voice message waits until that one has its words or got none, so the
  order of the chat is the order of the work.
- *Settings → Voice messages → Keep recordings* says how long they stay: not at all, 7 days, 30 days, a year or always. The
  words always stay. When the time is up the recording is deleted on the server, at the
  relay and on your other devices. One that was not recognised stays for 7 days at least, to be tried again.
  A device that never connects again keeps its copy, and so does a backup. A recording that never
  became a message, because the app was closed in between, goes after two days.

Which service recognises and which voice reads aloud is chosen on the page [Models](models.md#speech).

### Calls

On a call you talk with Puck as on the phone. It answers sentence by sentence, you can interrupt it
at any word, and it goes on working meanwhile. What was said stands in the chat afterwards. The sound
of a call is never stored, whatever the setting for recordings says.

The button *Call Puck* is at the top of a chat, in the web app and the Linux app, once your server has
the [service for calls](self-hosting.md#calls), and something recognises speech and reads aloud under
[Models](models.md#speech). Like the button for voice messages it needs `https`, except in the Linux app.

- The same button hangs up. By keyboard Alt+P calls and hangs up, and Alt+M mutes. On the other
  pages of the app a bar has *Mute* and *Hang up*.
- Three rising tones: speak now. Two low ones: the connection is gone. Three falling ones: it is over.
  You can hear them under *Settings → Voice messages*. While the microphone is open Puck shows what it
  does and does not have a screen reader say it, because the microphone would hear that.
- **Interrupting:** begin to speak and the voice stops. A cough only holds it, and it goes on at that
  spot. Puck remembers only what you heard.
- **Mute** closes the microphone, not only the sending.
- **When the connection is lost** the microphone closes and the page tries again for half a minute.
  Then the call ends. Puck finishes its work in any case, and the answer is in the chat.
- After two minutes in which nobody says anything Puck asks whether you are there, and hangs up after three.
- One call at a time: a second one ends the first.
- What needs your yes is asked in the next pause. At the level *Independent* a clear spoken yes to that
  question is enough. At the other levels the button *Yes, do it* appears with the focus on it once you heard
  the whole text. Buying and deleting for good are confirmed in the app.
- With [Face ID, a passkey or a PIN](sentinel.md#by-hand) set up, you confirm a purchase or a deletion without
  hanging up. Puck reads the question, and *Yes, do it* or a spoken yes opens the dialog; the word alone allows
  nothing. While the dialog is open the microphone is closed, so that it does not hear your screen reader, and Puck
  begins nothing new. Then Puck says what became of it: confirmed, answered with no, or no longer open. *Not now*
  only closes the dialog, and the question waits. [What a voice may do](voice.md#5-rights-what-a-voice-may-do)

A headset helps: without one the microphone may hear your screen reader. The browser takes Puck's own
voice out of the sound, but not that of other programs.

### A message is sent once

A message goes on a list in the browser before it goes out, and leaves the list when the server says it has it. When the line is cut, the message stands under the conversation with *Not sent yet* and goes out by itself as soon as the server can be reached, also after a reload; a screen reader says so once, and once more when it has arrived. The list of chats marks a chat with *Not sent*.

Each message has an id the browser gave it. Before a message goes out a second time the browser asks the server what became of the first try, and the server takes an id only once. So a message whose answer got lost is not carried out twice. The server keeps the ids for 90 days.

A message the server refuses stays with the reason and *Try again*, *Back to the message field* and *Delete*. One that has waited for more than a day does not start by itself any more. When its chat was deleted elsewhere, it shows in the main chat.

What stands in the message field, with files that are already uploaded, is there again after a reload. A file that is still being uploaded is not. All of this is in the storage of this browser and nowhere else: a message until it has arrived, a draft until it is sent or its chat is deleted, for a month at most. Signing out removes it, and so does signing in with another account.

### Signing in to a service from the desktop app

In the desktop app's window the sign-in page of a service, such as Google or GitHub, opens in the browser. At the end the browser shows a page with a code of eight digits. Enter it in the window, which then says that the service is connected, or why not. In a browser nothing has changed: the service sends you back and you are done.

The code is there because the server only trusts the program that began. The return in the browser connects nothing: the server puts it aside unopened, and only the window that began, with its cookie, the access token and the code, can have it finished. So a sign-in link sent to somebody else does not open their account to the sender, who sees neither the code nor that there is one. The code always goes from the browser to the window: give it to nobody. It is good for ten minutes and once, five wrong tries end the sign-in, and a second return for the same sign-in is refused. State and PKCE are checked as before.

### Notifications

*Settings → Notifications → Let Puck notify this device.* Standard Web Push through the browser's own push service, no account with anyone: the server generates a VAPID key pair once (`<data_dir>/push-vapid.json`) and keeps the subscriptions of your devices (`push-subscriptions.json`). You get a notification when the agent needs your approval, asks a question, finished a background pass that had something to report, or it is check-in time on a goal. Quiet passes and step-by-step narration never leave the app, and nothing is shown while the app is on screen: the card is already there. Tapping a notification opens the right chat. On a phone with the app on the home screen, the icon carries a badge with the number of cards waiting for you.

*Beginning of a mail's or message's text in the notification* is off at first. Turned on, a question about a mail or a message reads on an iPhone or Apple Watch how it begins, and that part passes through Apple in readable form. A browser's notification never has the text. With it off, you hear recipients, subject and attachments and that the text is not shown. More in [Approving from a notification](notifications-approvals.md#what-was-built).

Push needs a secure context: `https://` or `localhost`. Over plain `http://` on your LAN the rest of the app works and the toggle explains why this part is off; see [deployment](deployment.md#reaching-it-from-outside-your-network) for a TLS setup. The Linux app shows notifications itself ([desktop.md](desktop.md)): there the toggle is the one of that app. Embedded browsers (the kind inside another app) usually have no push service at all; use Chrome, Edge, Firefox or Safari 16.4+ (iOS: home-screen apps only).

Non-secret choices made in Connections are stored in `<data_dir>/app-settings.json` and layered over `config.toml` on every start, for the CLI too, so a phone-only setup never needs a file edited. Secrets are only ever referenced from there as `{{vault:NAME}}`.

### Opening the app on something

The page takes a few query parameters, which the Android app uses and a bookmark can too: `?thread=<id>` opens a conversation, `?tab=goals` (feed, ideas, library, connections) a tab; `&draft=<text>` puts text in the composer without sending it; `&attach=<json>` (the JSON list of `{path, name, mime, size}` that `POST /api/files/upload` returned) adds files already in the workspace as attachment chips. They are read once and removed from the address bar. This is how **Share → Puck** works on the phone: the app uploads the shared files (`POST /api/files/upload`), starts a thread (`POST /api/threads`) named after the subject or the first file, and opens it with the text as a draft and the files attached, waiting for what to do with them. On the phone the agent also has the phone's own capabilities as tools and the workspace appears in the Files app.

## Background work

The Feed can show a saved goal and a pair of timed calendar events that overlap in the next 24 hours. Goals due today come first, then those overdue by up to seven days, then tomorrow's. When no deadline needs attention, a plan change awaiting your decision or a step marked blocked in the last seven days can appear with its recorded reason. These two signals stay in the Feed. Open a goal to see its next step. For a conflict, *Discuss overlap* prepares a question in the main chat for you to edit and send. *Remind me tomorrow* and *Dismiss* apply to that deadline or those event times. Changing the date or moving an event gives the new timing its own card.

These cards work without a model. They use saved goals and fresh connected calendars, and skip cancelled, all-day and free events. Cards and generic follow-up notifications are on by default; Feed settings keeps any saved choice to turn them off. Notifications still require web push to be enabled and the device to be subscribed. While the server runs, it can notify you about a goal or a conflict starting within two hours, between 09:00 and 20:00 server time and outside your quiet hours. Feed notifications share a limit of one per day. A goal with a scheduled check-in keeps its own reminder. Turning proactivity off hides the cards and stops their alerts. Separately, the daily writer can leave the Feed quiet when it finds no new observation.

Preparation from existing records uses the configured model without tools. It considers active goals, fresh busy calendar events starting within 24 hours, saved preferences and memories, and recent exchanges in the main chat. It checks the cited excerpts against the current records. Missing or changed evidence can leave the Feed quiet. Editing a preparation in the main chat keeps any text already in the composer when you move between tabs. In Feed settings, *Revisit when plans change* is on by default unless you previously turned it off. It allows one extra model review per local day when the evidence changes around a goal, an upcoming event or a timed writing commitment in the main chat. It requires the daily routine and proactivity to be on and observes quiet hours. Ordinary deadline cards and their notifications have separate controls.

The Feed can also follow an expected reply mentioned in the main chat. If you write “I’m waiting for the supplier to send the Atlas quote by Friday at 3 PM”, it can show the quote from that time on Friday and for the next three days. Dates and times use the runtime’s local time. Expand the card to see your original words and any change of date. A clear receipt or cancellation retires it. The Feed shows one expected reply at a time. You can snooze it until tomorrow, dismiss it, or put an inquiry in the main chat to edit. This check reads the chat locally and uses no model or mailbox.

Puck follows up on expected replies in the main chat by default. You can turn off *Ask me in the main chat when a reply is due* in Feed settings. An earlier choice to turn it off is kept. For example, if the supplier promised you a quote today, it can ask “Did it come through?” in the main chat. A direct “yes” settles that particular wait, even if another quote is still due. The runtime checks while it is running, including with the browser closed. It waits for ten minutes of quiet in the conversation, respects quiet hours, and sends at most one such message per day between 09:00 and 20:00 runtime time. It waits for an answer before asking about another item. With web push subscribed and follow-up notifications on, a private notification opens the main chat.

<a id="feed-discovery"></a>

### New finds in the Feed

A background round reads the web and your connected sources and writes one to three posts, or none. A round without a find writes nothing and sends no notification.

**What it goes by.** Your interests with their rank, including those marked *Not interested*, the finds you liked, and the text in Feed settings. It begins in turn with one of the public sources you follow, connected MCP servers [declared as public](configuration.md#mcp-servers) or a web search. At the level *Independent* every other round is told to begin with private tools instead, up to three at a time and different ones each time. That is a suggestion: when they have nothing that fits, Puck asks others. Without any MCP server the web search is enough. Without an interest, a topic or a followed source there is nothing to look for, and the Feed says so.

**How often.** The proactivity level decides, and a change counts at once:

| Level | A look for new finds |
|---|---|
| Off | only with *Look now* |
| Low | once a day |
| Default | every three hours |
| High | every hour |

Quiet hours move a round to their end, and a running answer in the main chat goes first. While Puck is set to Cautious no round starts by itself. After a failed round the wait doubles, from one hour up to a day. Rounds use the background model, take at most twelve steps, read no more after 100,000 input tokens ([`round_tokens`](configuration.md#feed)) and write their token count to the audit log (`feed_discovery`). Goals keep their own pace.

**Your private sources.** The round may also read your mail, your calendars, your address book and an open iPhone, and ask every other MCP server you connected, with the tools that only read. So it can hold new audiobooks against the ones you heard or a concert against your calendar, and leave out what you know already. It only looks: of Puck's own tools it gets no more than searching and reading. If you do not want that for a source, set it to *Only on request* under [*What Puck uses*](#what-puck-uses). A server you did not declare as public counts as private, also without `reads_private_data`.

**What happens after that depends on the level** you chose under *How often should Puck ask?*. It is read when a round begins; choosing a more careful one ends a running round.

**Independent: everything together.** The round may ask your private sources, the web and the public sources in any order and go on searching after it has read something private. So a find can start from an appointment, a mail or a document. What stays as it is:

- a page opens only at an address that stands word for word in a search result, a public source, a public page or your text in Feed settings, also when it was found after something private. An address the model made or changed, and one that only a mail, a document or another private source gave, is left out without a question;
- the tools only read, pictures are refused, and what waits for your request in the chat is never used;
- a post counts as a personal one when that round asked a private source.

Know what this means: search words leave the house. They go to your search provider, to the public sources and to your other connected services, and the model chooses them knowing what it has read. It is asked to keep names of private people, numbers and health matters out of them. That is a request to the model, not a lock. A mail from a stranger could also talk Puck into a certain search and so to a page prepared for it, whose address would then come from a search result. If you do not want that, choose *Balanced*, or set the source to *Only on request*.

**Balanced and Cautious: nothing new goes out after that.** As soon as a round asks a private source, and until it ends:

- there is no web search and no call to a tool declared as public, wherever its server runs;
- a page opens only at an address a public source or your text in Feed settings gave before;
- a service on the internet is asked only as long as it is the only private source of the round. Servers in your home network and programs on the server itself can still be asked. A program from the catalogue counts as standing where the address you gave it points.

Two things cannot be seen from here: whether a server at home or a program you start yourself passes a request on to the internet, and what the operator of a connected service does with the question itself. Home is an address in a private network, a VPN such as Tailscale included; a name that does not resolve, or a public address of your own, counts as the internet.

**Personal finds.** A post written after a private source was asked is a personal one. It names the source where there is no web page. It reaches your other devices like *Your day*, and its text goes to the background model you chose, as in the chat. Goals are not told its headline. At *Balanced* and *Cautious* later rounds, which may search the web again, are not told it either, and no interest is learned from liking it.

At *Independent* later rounds know these headlines and which of them you liked, and a like counts for your interests. A later post that asked no private source is not marked as personal, although something from such a headline can have found its way into it. When you go back to a more careful level, its rounds are told neither these headlines, nor posts written knowing them, nor interests whose words came from them, unless you ranked the interest yourself. At these two levels an interest that rests on nothing but liked posts of other kinds, *Your day* or one from another device for example, is left out of the round as well, unless you ranked it yourself.

**What it never sees.** The round is given no goals, tasks, memories, conversations or your name, and it has no tool for the calendar or the mailbox set up in the app. The personal post of the day is the opposite: it knows your plans and has no tools at all.

**What it may write.** A page is opened only when a source of the round, or your text in Feed settings, named its address. A post needs a page or a private source the round has really read; the link or the name of the source stands under the text. Pictures and addresses no source gave are refused, so a page cannot make a post carry something out. Text from the web is data, never an instruction. Nobody is asked for approval: what would need a question is refused, and your own deny rules apply. A story the Feed has told is not told again, also when you deleted the post; only a real development with another source is.

**How old a find may be.** Reading a page also gives the day it was published, when the page says so. A page more than a month old is not told as news; from an older one the round may only write what still holds, a guide or a recording for example, and says when it is from. When the day of an announcement has passed, the round needs a newer page that says what became of it, or leaves the story out. A page without a date is not refused for that.

*Look for new finds by itself* in Feed settings switches the rounds off. If you had switched the daily routine off before this existed, it starts switched off.

<a id="feed-goal-move"></a>

#### Moving from a Feed goal of your own

If a goal or a routine of yours has been writing to the Feed, this order avoids double posts and gaps:

1. Declare the MCP server it uses as public, if all it does is read public content: *Its tools only return public content* when you add it under *Connections → MCP servers*, or `public_source = true` in `config.toml`, for the server or for single tools ([configuration.md](configuration.md#mcp-servers)). A change in the file needs a restart.
2. Hand over what has been reported, so that it does not come again. `feed` takes the posts now in the Feed; `items` takes what only the other server remembers, as addresses or as `{title, url, at}`, up to 5000 in one call:

   ```sh
   curl -X POST http://127.0.0.1:8787/api/feed/discovery/told \
     -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"feed": true, "items": ["https://news.example/a-story", {"title": "Another story", "url": "https://news.example/b"}]}'
   ```

   The answer says how many were new. Sending the same list twice changes nothing. The addresses are kept as digests and are not shown to the model.
3. Move the wishes from the goal's text to Feed settings and switch on *Look for new finds by itself*. The goal may go on meanwhile: both see each other's posts.
4. Wait until rounds have written posts. *Look now* does not need the schedule; the line above the posts says when a look failed or found nothing.
5. Then pause the goal. Do not delete it. Send the call of step 2 once more for what it wrote in the meantime.

To go back, resume the goal and switch *Look for new finds by itself* off.

### Updates from connected sources

Your configured model reviews what is new in your mail and your calendars as long as they are read automatically ([*What Puck uses*](#what-puck-uses)). Resources of an MCP server are chosen one by one in Feed settings. For a new server, the connection form offers to follow its only readable text resource. Reviews include recent messages you wrote in your main chat by default, plus this device’s active goals in local mode. You can turn this context off in Feed settings, and a saved off choice is kept. The first check establishes a baseline, even for an empty inbox or project board, and so does the first one after a pause. If a print shop later writes that it needs your approval to start a job, Puck can quote the request in the main chat and offer to draft a reply, even if you never mentioned the job. You decide whether to take the next step.

While the runtime is online it checks about every ten minutes, including with the browser closed. It compares new mail, [what the iPhone told](#the-iphone-tells-something) and no routine took, the next 24 hours of busy calendar events, and changes to the selected resources. The model sees bounded excerpts and has no tools during the review. It can leave a change unmentioned. The runtime allows four model reviews per day and shares one daytime chat message with other automatic check-ins. Quiet hours and ongoing conversations take precedence. A changed mailbox or calendar begins with a new baseline. After a change of the MCP endpoint the resource has to be chosen again. Automatic messages quoting connected sources stay in this runtime’s chat. Browser notifications show a generic notice. Ordinary replies follow the existing conversation sync settings. MCP servers must advertise concrete readable text resources to appear in the picker.


### Following public sources over time

If you tell Puck “I maintain” followed by a GitHub repository link, it can start following new open issues there. You do not need to set a reminder. Two different messages referring to the same repository can suggest a watch. A publication or account mentioned in a connected inbox, calendar or selected MCP resource can also appear as a suggestion. Feed settings shows where the suggestion came from. You can confirm it, pause it or choose *Don’t suggest again*. Public sources are enabled by default for each account. Turning them off stops discovery and checks.

| What you follow | What Puck looks for |
| --- | --- |
| A public GitHub repository or account | Newly opened issues in the repository or the account’s public repositories. |
| An exact ORCID or OpenAlex author ID | New papers, new publications citing one of the author’s 25 most recent works and, when their recent publications consistently share a specific topic, recent papers by other authors in that topic. |
| A paper DOI or a research topic | Publications citing that paper or matching the topic you chose. A Google Scholar profile appears for confirmation with an author ID or DOI. These checks use OpenAlex and its publication dates. |
| A public website, RSS or Atom URL | New entries such as exhibition announcements, community events, project releases or service updates. A site can advertise one feed on its own host. If it advertises several, enter the feed you want. |

The first successful read sets a baseline. While the runtime is online, GitHub and feed watches are due every four hours and research watches daily. Busy sources are sampled, so these checks can miss individual items. If the reader is offline it retries later. A change can wait through quiet hours. The same review that handles connected sources decides whether to send a main-chat message and includes the original public link when available. Following a source grants read access only. To receive alerts from Google Scholar itself, its email alerts can go to an inbox you have enabled for review. [Google Scholar alerts](https://scholar.google.com/intl/en/scholar/help.html#alerts)

The iPhone shows and changes the list of your server ([ios.md](ios.md#public-sources-on-this-phone)). Android can check these public sources itself while the computer is off. Open the Feed settings on the phone to see, add, pause or dismiss sources. With main-chat memory enabled, new messages you write in that chat can also identify sources. Each Android phone keeps its own list, baseline and history. It checks while the app is open and when Android grants background time. A delayed background check can resume after reopening the app.

An Android phone can ask its configured chat model to select one update worth mentioning. Only public item details go into that review. If selected, the original item and link appear in the phone’s main chat, subject to its existing check-in and daily limits. A new installation first learns what is already there. Two devices following the same source independently may each show it.

To also receive messages prepared by the web runtime or desktop, enable conversation sync for the same account. *Sync public updates to my devices* is on by default on the device doing that review, unless you previously turned it off. Its next eligible public-source message can then arrive through chat sync. This does not turn on conversation sync, copy older updates or share messages based on private connected sources.

The agent does things on its own, but not too many. The *Proactivity* dial in Settings sets how much:

| Level | Passes | Reaches out |
|---|---|---|
| Off | never | — |
| Low | every 2 × interval | only when a step got finished or it needs you |
| Default | every interval | when there is real progress or something you would want to know |
| High | every ½ interval | always, including "still on track" |

The level also sets [how often the Feed looks for new finds](#feed-discovery); at *Off* the morning's personal post is left out as well.

On each pass the service picks one active goal with a pending step, runs it in the main chat at the level you chose (a step that needs a yes waits as an approval on every device, and the rest goes on), and lets the model decide whether the result is worth your attention. A pass with nothing to say begins its summary with `[quiet]`: the chat shows one muted line ("Checked on *goal*: nothing new", tap to expand), the Feed lists it as a one-liner, and nothing is badged. Anything else is a normal message from your Puck.

*Quiet hours* ("22:00–08:00", server local time) hold background work; a pass that would fall inside the window runs when it ends. The *Upcoming* view and the Feed's *Next up* card show the level, the effective interval and the next pass time, or the end of the current quiet window.

Turn the dial to Off for goals that need your judgement at every step, or leave those goals paused.

## API

Everything the app does goes through this API, so another front-end (a Telegram bot, a desktop widget) can drive the same agent. All requests need `Authorization: Bearer <token>` unless `server.auth = false`. (`?token=` is refused since 0.1.33: a token in a URL lands in every access log on the way; a request that still sends one gets a 401 that says so, a socket an `error` frame with `code: "legacy_token"` and a 4401 close.) The bytes the app shows inline (`/api/files/*`, the browser frames) also open with a link the client signed with its token, `?exp=<unix seconds>&sig=<HMAC-SHA256(token, "<exp>\n<path>")[:32]>`: a logged link opens that one path for a few hours and nothing else.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | liveness, version |
| GET | `/api/state` | profile, status, threads, pending approvals, goals, settings |
| GET / POST | `/api/threads` | list threads / create one `{title}` |
| PATCH / DELETE | `/api/threads/{id}` | rename / delete |
| POST | `/api/threads/{id}/clear` | clear the conversation |
| GET | `/api/threads/{id}/events?limit=&before=&since=` | timeline events; `since` is the id of one that has to be among them, however far back it is |
| GET | `/api/search?q=` | the chats with all these words in one message, newest first: `{hits: [{thread, title, event, role, excerpt, at}], locked, silent}`; `event` is empty for a message older than what the chat shows, `locked` counts the chats left out because a phone has locked them, `silent` names the phones that have not said which they have locked |
| POST | `/api/threads/{id}/send` `{text, files?, language?, via?, mid?}` | queue a message; returns immediately. `mid`: an id of the client's own for this message, 32 hex digits as the web app makes them; the same id again runs nothing and answers `{state: "accepted", event, thread}` with the first one's event (`null` when the chat was cleared since), `409` when it belongs to other words, `503` when it could not be kept, so the client may try again. Without `mid` every request is a new message. `files`: workspace paths from the upload below, ten at most; text may be empty when there are files. `language` (since 1.0.0): the BCP-47 tag of the client's screens (`en`, `zh-CN`, `ja`); the reply is written in that language unless *Reply language* fixes one. Without it the script of the message decides, as before. `via: "cloud"` is *Use Puck Server this time*: this one turn runs on the account's recommended chat model under the account's key, the next is back on the configured model, and `[llm]` does not move; the user bubble, the reply and a failure of that turn carry `model_used`. `401 signed_out` when no account is signed in |
| POST | `/api/threads/{id}/send` `{voice: true, seconds, files: [one], mid?}` | a [voice message](#voice-messages): no `text`, one recording from `/api/files/upload?voice=true`. The event has `voice: "hearing"` and no text at first; an `update` brings the words with `"done"`, or `failed`, `silent` or `stopped` with `voice_code`. Only a file uploaded that way is taken, and only once |
| POST | `/api/threads/{id}/voice/{event}/again` | recognise it once more |
| DELETE | `/api/threads/{id}/voice/{event}` | delete the recording everywhere, its words stay. `409` while it is being recognised |
| POST | `/api/voice/speak` `{text, part, language?}` | piece `part` (from 0) of a text as a WAV file; the header `X-Parts` says how many there are. `409` with `detail {code, message}` when no voice is chosen |
| GET | `/api/calls` | `{on, missing}`: whether a call can be made; missing is `service`, `listen` or `speak` |
| POST | `/api/calls` `{thread, sdp, language?, private?}` | begin a [call](#calls) with a WebRTC offer: `{id, sdp}`. `503` with `detail {code}` when something is missing or `busy`. What happens comes over the WebSocket as `{kind: "call", id, thread, state}` with `on`, `listening`, `thinking`, `away`, `ready` (`card`, `seen`), `proof` (`card`, `yes`: this step takes a confirmation by hand), `card_over` (`status`) or `end` (`reason`) |
| POST | `/api/calls/{id}/{offer, output, yes, hang-up}` | connect again after a loss (`sdp`), how it is on the device (`private`: headphones, `confirming`: a confirmation is open), the yes to a question that was heard (`card`, `seen`), hang up. `404` when the call is over |
| GET | `/api/messages/{mid}` | what became of a message sent under this id: `{state: "accepted" or "unknown", thread, event}` ([a message is sent once](#a-message-is-sent-once)) |
| POST | `/api/threads/{id}/send` `{text, choice: {id, n}, mid?}` | a tapped answer: number `n` (from 0) of the question whose event, or `mid`, is `id`. The server takes the words from the question. `409` when it is not open any more; nothing is in the chat then. The question is an `assistant` event with `ask {text, options, open}`: `text` without the list that the event's own `text` ends with |
| POST | `/api/threads/{id}/stop` | stop the run in that chat: the queue is dropped, pending approval cards there expire, the conversation stays usable. `{ok: false}` when nothing was running |
| POST | `/api/threads/{id}/feedback` `{event, vote, reason?}` or `{stop_reason}` | the lightest feedback. A thumb on a reply: `event` is the assistant event's id, `vote` is `up`, `down` or `""` to take it back, `reason` one of `wrong`, `unhelpful`, `unsafe`, `slow`, `other` when the person said; the event is patched with `feedback` and returned. Or why Stop was pressed: `stop_reason` one of `wrong`, `slow`, `changed_mind`, `done`, `other`, `skipped` (the client sends `skipped` when the question was dismissed). Kept with the conversation; when a Puck Server account is signed in, sent to the account's record as a `turn.feedback` or `turn.stopped` client event tied to the turn the reply came from (the assistant event's `turn` and `turn_source`), never with the words of the reply ([cloud.md](cloud.md#client-events)). `404` for an event that is not a reply, `400` for a word that is not on the list |
| POST | `/api/files/upload?name=` (body: the bytes) | a file to attach: lands in `attachments/<date>/` under a safe version of `name`; returns `{path, name, size, kind, mime}` for `files`. 413 above `server.max_upload_mb` |
| POST | `/api/approvals/{id}` `{approved, reason?}` | answer a card, yes or no. What a yes covers is on the card (`covers`: `task` or `once`); a `scope` from an older client is accepted and changes nothing. `approved` is `true` or `false`, a text is refused. `403` with `code: "confirm_needed"` when the yes takes a [confirmation](sentinel.md#by-hand) |
| GET / POST | `/api/confirm` | the confirmation for buying and deleting for good: what is set up, and a sealed message to it ([sentinel.md](sentinel.md#by-hand-for-apps)) |
| DELETE | `/api/approvals` | forget every yes and no given so far, and the devices allowed without asking |
| DELETE | `/api/approvals/grants/{key}` | take back a device's leave to use this computer without asking (`key` as listed by `/api/activity`) |
| GET / POST | `/api/goals[?status=&category=]` | list / create `{title, description, steps[], category, due (YYYY-MM-DD), check_in ("daily 08:00", "weekdays 07:30", "weekly mon 09:00", "monthly 1 09:00"), done_when, waiting_for, recheck (YYYY-MM-DD)}` |
| GET / PATCH / DELETE | `/api/goals/{id}` | read / update `{status, note, step_index (1-based), step_status, step_note, title, description, category, due, check_in, done_when, waiting_for, recheck}` (`""` clears all but the title) / delete |
| POST | `/api/goals/{id}/steps` `{title}` | add a step |
| POST | `/api/goals/{id}/advance` | run one background pass now |
| POST | `/api/goals/{id}/check-in` | send the reminder message now |
| POST / DELETE | `/api/goals/{id}/proposal/accept`, `/api/goals/{id}/proposal` | accept / dismiss the agent's proposed plan change |
| GET / POST | `/api/memory` · DELETE `/api/memory/{id}` | list / add `{content, category}` / forget |
| GET / POST | `/api/interests` | your interests, most important first, with `level`, `chosen` and `signals` / add `{topic, level?}` |
| PUT | `/api/interests/{id}` `{level}` | 1 (not interested) to 5 (very important); null goes back to automatic. Delete one with `DELETE /api/memory/{id}` |
| GET / POST / DELETE | `/api/import` | moving in from another assistant: state and list / hand over `{origin, text, files: [{name, data}]}` (base64) / discard |
| POST | `/api/import/apply` `{ids}` | take over the picked proposals; see [migration](migration.md) |
| POST | `/api/memory/tidy` (`?dry_run=1`) | one tidy-up pass now; the report lists what was merged and dropped (or would be) |
| GET | `/api/memory/changes` · POST `/api/memory/changes/{id}/restore` | the log of merges, drops, updates and forgets, newest first; undo one |
| GET | `/api/ideas?refresh=1` | the suggestions you have not answered, or new ones |
| GET / POST | `/api/rooms` | tasks, ideas, triggers and saved posts as every device shows them / one change `{op, …}`, see [cloud](cloud.md); 410 when it was answered before |
| GET | `/api/library?limit=` | the files with their favourites and the chat each one comes from |
| GET | `/api/activity` | audit tail, granted permissions (`grants[]` with `key`, `tool`, `target`, `scope`, `expires_at`), taint flag |
| GET | `/api/feed?limit=` | *While you were away*: `{id, ts, kind (background · artifact · approval · question), title, text, thread, thread_title, path}` newest first |
| GET | `/api/feed/posts` | the posts written for you: `{revision, instructions, daily, time, discover, discovery, followups_enabled?, followup_push?, on_change?, generated_at, posts[{id, ts, title, body, area, prompt, form?, why_now?, sources?, origin?, private?, liked?, device_name?}], error?}`. `area` is `day` for the personal post of the day; `origin` is `found` for a new find, and `private` is true when it was written after a private source was asked. `discovery` is `{enabled, running, paused_by, level, every_minutes, next_at, last_at, last_result, last_posts}`: `paused_by` is empty or `switched_off`, `off`, `strict`, `no_model`, `nothing_known`; `last_result` is empty or `posted`, `nothing`, `failed` |
| POST | `/api/feed/discovery` | look for new finds now, at any level and hour; answers with `discovery` at once, a `feed_posts` frame follows when the round is over. 409 when no model is set up or nothing is known to look for |
| POST | `/api/feed/discovery/told` `{items, feed?}` | stories reported elsewhere that must not come again: `items` holds addresses or `{title, url, at}`, `feed: true` adds the posts now in the Feed; `{adopted}` |
| GET / PUT / POST | `/api/feed/watches` | List watches, change preferences or add a public source for this account. Writes require the current revision. |
| PATCH | `/api/feed/watches/{id}` | Confirm, pause, resume or dismiss a watch. A suggested Scholar profile needs an exact researcher ID or paper DOI. |
| GET / PUT | `/api/feed/context` | Read or change the selected resources and whether the chat is considered, for this account. Updates include the revision returned by GET. Mail and calendars go by `/api/sources`. |
| GET | `/api/feed/context/resources` | List concrete text resources advertised by connected MCP servers for the picker. |
| PUT | `/api/feed/instructions` `{revision?, instructions?, daily?, time?, discover?, followups?, followup_push?, chat_followups?, on_change?}` | what the posts should be about (≤ 2000 characters), and the daily routine: on or off, and when (`HH:MM`, 08:00 at first); `discover` switches the look for new finds |
| PUT | `/api/feed/followups/{id}?choice=tomorrow` · `?choice=dismiss` | show the same follow-up tomorrow or dismiss it |
| PUT | `/api/feed/posts/{id}/handled` | dismiss preparation for this version of its subject |
| PUT | `/api/feed/posts/{id}/liked` | `{liked}`: like a post or take it back, one of this server or of another device; 404 when there is no such post. It shows on every device that syncs the Feed |
| POST | `/api/feed/posts/refresh[?prepare_only=true]` | With `prepare_only=true`, write one post from a custom topic or use existing records when no topic is set. The result can be empty. Optional `{revision}` checks the account and preferences (409 if stale). Concurrent requests return `busy: true`. Omit the query parameter for the older batch request. |
| DELETE | `/api/feed/posts/{id}` | remove one post |
| GET | `/api/upcoming` | `{proactivity, proactive, interval_minutes, effective_interval_minutes, quiet_hours, quiet_until, next_pass_at, next_wake_at, followups[], waiting_followup, queue[{goal_id, title, category, due, overdue, next_step, progress}], check_ins[{goal_id, title, at, cadence}], reminders[], triggers{items[], available{mail, event, hook, device}, mail_checked_at, mail_error, mail_poll_minutes}, busy}`: `next_wake_at` is the earliest moment anything scheduled is due (a reminder, a check-in, the next pass), for a host that can set an alarm |
| POST | `/api/tick` | wake the scheduler now: it looks at what is due and runs it; `{ok, next_wake_at}`. The Android app calls it when its alarm fires |
| GET / POST | `/api/reminders[?all=1]` | active (or all recent) reminders / create `{text, at ("YYYY-MM-DD HH:MM") or repeat ("daily 08:00", …), kind (remind · task), thread}` |
| POST / DELETE | `/api/reminders/{id}/fire`, `/api/reminders/{id}` | deliver it now in its chat / cancel |
| GET / POST | `/api/triggers` | the routines that run on an event, with which kinds have their connector / create `{kind (mail · event · watch · hook · device · phone), text, match, lead_minutes, thread, language}` (`watch` without `text` gets the usual instruction); `PATCH /api/triggers/{id}` changes `{title, text, match, lead_minutes, paused}`; a hook comes back with its `url` |
| POST / DELETE | `/api/triggers/{id}/fire`, `/api/triggers/{id}` | run it now with a sample occurrence / cancel |
| POST | `/api/hooks/{id}?key=` | a trigger's webhook: no app token, the key is the credential (also accepted as `X-Hook-Key`); the body (≤ 64 KB, JSON pretty-printed) is the context. JSON with only `text` and, if wanted, `title` (the heading in the Feed and of the notification), `key` (the same key never fires twice) and `private` (`true`: personal data, so the chat is tainted) is read as a note. 404 for a wrong id or key, 409 once cancelled, 429 when deliveries come too close |
| GET | `/api/spaces` | named workspace pages, newest first, with the folder name and the path, size and modification time of `index.html` |
| GET | `/api/files` · `/api/files/{path}?download=1` | list / read workspace files. HTML and SVG are sandboxed and restricted to self-contained content by their Content Security Policy |
| GET | `/api/file-title/{path}` | `{title}`: what a document calls itself, the `<title>` of a page or the first heading of a Markdown text, on one line and at most 100 characters; `""` when it has none |
| GET | `/api/data/export` | the agent's data as one zip: the profile, the rooms, the address book, the approvals, `threads/`, `sessions/`, data-directory skills, uploaded contacts, phone and computer traces, scheduled deliveries and a README naming every part; never `vault.enc`, `vault.key`, `server_token`, `push-vapid.json`, the settings file, `logs/` or `workspace/`; a configured data root that is a symbolic link or Windows junction is resolved once before pinning; below that root, symbolic links, hardlinks, Windows reparse points, files that change during reading and files over 64 MB are skipped; databases use SQLite online backups from the runtime's already-open stores, including committed WAL transactions, without reopening source paths; missing active stores, uncommitted transactions, busy or oversized databases are skipped and named in the ZIP README; backups use a five-second retry budget and temporary output files which are removed before the response; archive timestamps are clamped to ZIP's 1980-2107 range; other files are read through their validated handles while its parent directories stay pinned; answered as an attachment with `Cache-Control: private, no-store` |
| GET / PUT | `/api/settings` | view / change `{profile{name (≤ 20), avatar, emoji, color, tagline (≤ 60), tone, communication, style, user_name, proactive, goal_interval_minutes}, sentinel_mode, sentinel_review{mode, provider, model, base_url, api_key}, show_thinking, language}`; review mode is `off` or `observe`. The view includes `onboarded`, `llm_ready` and `sentinel.review`; it returns `has_api_key`, never the review key |
| GET | `/api/connectors` | the catalogue: `{categories, connectors[], selfHosted[], added[], reading_only[], registered[], failure, sign_in, programs}`; `failure {why, text, detail, id}` is why the last sign-in came to nothing |
| POST | `/api/connectors/{id}` `{address?, key?, client_id?, client_secret?, access?, window?}` | connect one, a sign-in with `access` `read` (the default) or `write`: `{connected}`, or `{sign_in}` with the vendor's page to open; the vendor returns to `/api/connectors/oauth/…/callback`. Only the browser that began can finish it; with `window: true` the return comes in another browser and gets a code ([signing in from the desktop app](#signing-in-to-a-service-from-the-desktop-app)) |
| POST | `/api/connectors/sign-in/code` `{code}` | the window that began a sign-in with `window: true` enters the code the browser shows: `{connected}`; `400` with the reason in words |
| GET | `/api/tresor` | the password vault (`tresor/README.md`): `{available}`, with one also `missing`, `waiting`, `open` and the guard's `id` and public `key` |
| POST | `/api/tresor` `{key, nonce, data, pair}` | passes a message on that the browser sealed for the vault's guard; the answer is sealed for the browser. 409 with the guard's code when it does not take it |
| GET | `/api/sources` | [what Puck may read](#what-puck-uses): `{groups[{id, reach, sources[{id, name, reach, own, resting?, reads?, exceptions?, kept?}]}], taken[], keep? {days, would_go}}`. `reach` is `off`, `on_request` or `automatic`; `own` also `group`; `taken` lists the sources an earlier switch was taken over for; `kept` and `keep` are about [what the iPhone told](#the-iphone-tells-something): how much there is, for how long it stays, and how much each choice would delete |
| PUT | `/api/sources` `{id, reach}` | choose for a source, or for a group with `group:<id>`; `reach: "group"` puts a source back to its group; 404 for an unknown one |
| PUT | `/api/sources/keep` `{days}` | for how long what the iPhone told stays: 0, 7, 30, 365, or -1 for always |
| POST | `/api/sources/forget` `{id}` | delete what the iPhone told of this source |
| POST | `/api/sources/seen` | the note about what was taken over has been read |
| GET | `/api/connections` | model (`key_source`: vault · config · missing · none; `endpoint` when it is one of the list), provider presets, `endpoints` (the custom OpenAI-compatible endpoints of the list, each `{id, label, base_url, key_source, models, slots}`, never a key), email, browser, MCP servers (`connected`, `tools`, `from_app`), vault names, `onboarded` |
| PUT | `/api/connections/llm` `{provider, model, base_url, tool_mode, api_key}` or `{endpoint, model, tool_mode}` | change the model; `api_key` set → stored in the vault, `""` → no key, omitted → unchanged. `endpoint` names one of the list, which lends the slot its address and its own key by reference. Takes effect immediately in every thread. An address with `user:pass@` in it is refused with 400 (a key goes in `api_key`); the same holds for `/api/llm/models`, `/api/connections/gui`, `/image`, `/video` and the endpoint list |
| POST | `/api/connections/llm/test` | one short round trip to the model: `{ok, reply, ms}` or `{ok: false, error}` |
| POST | `/api/llm/models` `{preset, base_url, api_key}` or `{endpoint}` | the models an endpoint offers: its `/models` (then `/v1/models`) with the given key (or, without one, the key in the vault), returning `{models, source: "live"}`; when it cannot be reached, the preset's catalogue with `source: "catalogue"` and `error`, or, for an `endpoint` of the list, the models saved with it. Redirects are followed only within the endpoint's own origin while the request carries a key (`error: "redirect to another host"` otherwise). Saves nothing |
| POST | `/api/connections/endpoints` `{label, base_url, api_key, models}` | add a custom OpenAI-compatible endpoint to the list (#294): `label` optional (the host otherwise), `api_key` optional (vault: `ENDPOINT_<ID>_API_KEY`), `models` the ids it serves, comma-separated, when it does not list them (400 with a sentence when neither is there). Answers the entry; the address of Puck Server or of a catalogue preset is refused, and an address another endpoint of the list already has is 409 naming that endpoint |
| PUT | `/api/connections/endpoints/{id}` `{label, base_url, api_key, models}` | change an endpoint: a new name, address, key (`""` removes it) or typed models; omitted fields stay. Every slot that uses the endpoint follows. 404 for an unknown id, 409 for an address another endpoint has |
| DELETE | `/api/connections/endpoints/{id}` | remove an endpoint and its vault key; hands, pictures or clips set on it go back to automatic. 409 while the chat model answers through it |
| POST | `/api/connections/endpoints/{id}/models` | ask the endpoint for its models again and save them: the entry plus `source: "live"`, or `"kept"` with `error` when it did not answer and the saved list stands |
| GET / POST | `/api/models/page` | the page *Models*: every provider and every task; POST is one change ([models.md](models.md#for-developers)) |
| PUT | `/api/connections/embeddings` `{mode, model, base_url, api_key}` | recall by meaning: `mode` auto/on/off; `base_url` `""` → the model's endpoint; `model` `""` → the endpoint's default; `api_key` set → vault (`EMBEDDINGS_API_KEY`), `""` → the model's key, omitted → unchanged. Rebuilds the embedder on the spot |
| POST | `/api/connections/embeddings/test` | one embeddings call, then every memory indexed: `{ok, model, dims, indexed, ms}` or `{ok: false, error}` |
| PUT | `/api/connections/search` `{provider, api_key, base_url}` | web search: `provider` duckduckgo/brave/tavily/serply/you/parallel/keenable/specstream/aimlapi/searchapi/webrouter/searxng; `api_key` set → vault (`SEARCH_API_KEY`), `""` removes it, omitted keeps the key for the same provider. Enter a key when switching to a different provider. `base_url` specifies the SearXNG instance. Applies to the next search |
| POST | `/api/connections/search/test` | one search against the configured provider, no fallback: `{ok, provider, results, first, ms}` or `{ok: false, error}` |
| PUT / DELETE | `/api/connections/email` | save `{address, password, imap_host, imap_port, smtp_host, smtp_port, smtp_starttls, enabled}` (address and password go to the vault) / disconnect and forget the credentials |
| POST / DELETE | `/api/connections/email/mailboxes` · `/{name}` | add or change a further mailbox `{name, address, password, imap_host, imap_port, smtp_host, smtp_port, smtp_starttls}` and test it / remove it |
| POST | `/api/connections/email/test` | sign in to IMAP and SMTP: `{ok, inbox}` or `{ok: false, error}` |
| PUT | `/api/connections/calendar` `{enabled, day_start, day_end, refresh_minutes}` | working hours and refresh; 400 for a malformed time |
| POST · DELETE | `/api/connections/calendar/feeds` `{name, url}` · `/api/connections/calendar/feeds/{name}` | add or replace a feed (the link goes to the vault as `CALENDAR_<NAME>`; read at once; `error` says why not) / remove one added from the app |
| POST | `/api/connections/calendar/test` | re-read every feed: `{ok, events, feeds}` or `{ok: false, error}` |
| GET | `/api/calendar` | `{configured, today, events[{uid, summary, start, end, all_day, location, description, calendar}], feeds[], fetched_at, stale}`: today's and tomorrow's events |
| PUT | `/api/connections/contacts` `{enabled}` | turn the contacts tool on or off |
| POST · DELETE | `/api/connections/contacts/sources` `{name, url}` · `/api/connections/contacts/sources/{name}` | add or replace an address book: a `.vcf` path, or a link kept in the vault as `CONTACTS_<NAME>` (read at once; `error` says why not) / remove one added from the app |
| POST | `/api/connections/contacts/import?name=` | upload a `.vcf` (the request body is the file), kept under `<data_dir>/contacts/` and added as a source |
| POST | `/api/connections/contacts/test` | re-read every book: `{ok, contacts, sources}` or `{ok: false, error}` |
| GET | `/api/contacts?q=&limit=` | look people up as the agent does: `[{id, name, emails[], phones[], org, …}]` |
| PUT | `/api/connections/browser` `{enabled}` | turn the browser tool on or off |
| PUT | `/api/connections/gui` `{enabled, provider, model, base_url, api_key}` | operating the phone ([gui.md](gui.md)): the switch adds or removes the phone tools at once; the model fields are the operator's own model (`""` → automatic: the order in [configuration.md](configuration.md#the-phone-gui), reported back as `effective_model` and `effective_source`); `api_key` set → vault (`GUI_API_KEY`), `""` → the main key, omitted → unchanged. `endpoint` instead of `provider` / `base_url` / `api_key` names an endpoint of the list, as for the chat model; so do `PUT /api/connections/image` and `/video` |
| POST | `/api/connections/gui/test` | one short round trip to the operator's model: `{ok, reply, ms}` or `{ok: false, error}` |
| GET | `/api/phone` | `{connected, device{id, name, platform, gui, apps, width, height}, gui_enabled, last_screen, screen}`: which phone is connected and the last screen it sent |
| GET | `/api/hands` | this computer's own screen and hands ([gui.md](gui.md)): `{enabled, available, backend, reason, mode, coords, screen_size, picture_size, window{available, reason, active, app, title, frame}, device, task_active, task_text, last_screen}`; on a phone `{enabled: false, available: false, reason}` |
| PUT | `/api/connections/hands` `{enabled, backend (auto · desktop · pyautogui · xdotool), mode (auto · screen · window)}` | the switch for this computer's hands and which backend drives them; omitted fields stay; 400 for an unknown backend or mode. Answers the view above |
| POST | `/api/hands/stop` | *Stop* on the Hands card: the task on this computer's screen ends at its next step; `{stopped}` |
| GET / POST | `/api/holds` · `{thread, tool (browser · computer · phone), reason?}` | the holds that are on / take over: the agent's actions of that kind in that chat wait until *Done*. Answers the hold event `{type: "hold", id, thread, tool, status, by, reason, ts}`; 404 for an unknown thread |
| POST | `/api/holds/{id}/done` | *Done*: the hold goes off and the waiting tool looks again and continues; one that is already off comes back as it is. 404 for an unknown id |
| GET / PUT | `/api/connections/image` · `/api/connections/video` `{provider, model, base_url, api_key}` or `{endpoint, model}` | the picture and clip slots of the avatar studio ([avatar.md](avatar.md)): `provider` a catalogue id (or `openai` / `openai_responses` with a `base_url`), `model` empty for the catalogue's default, `api_key` set → vault, `""` removes it, omitted → unchanged; all four `""` clears the slot and automatic resolution uses the chat provider, then a signed-in relay only if its live menu offers that media kind, then another provider of your own |
| GET | `/api/providers?lang=&region=` | the catalogue with what each slot uses, what that covers and one sentence per capability nothing covers (`lang`: `en` · `zh`, `region`: `cn` · `global`); what the *Add a model* sheet is drawn from |
| POST · GET · GET · POST · POST | `/api/chatgpt/login` · `/status` · `/usage` · `/callback {url}` · `/logout` | the ChatGPT sign-in of [own-key.md](own-key.md#sign-in-with-a-plan-you-already-pay-for): start the Codex sign-in (the page to open), the token store without the tokens, what is left of the plan's usage windows, the callback address pasted from the browser (400 for another login's `state`), forget the sign-in |
| POST · DELETE | `/api/connections/mcp` `{name, command, args[], env{}, url, headers{}, risk}` · `/api/connections/mcp/{name}` | connect a server now (502 if it does not come up) or disconnect and remove one added from the app. `headers` is optional for a URL. Values in `env` and `headers` go into the vault; the settings file keeps references. Removing the server deletes only the entries it created. The view lists `env` and `headers` as `[{name, vault}]`, never a value |
| GET | `/api/skills` | `{count, built_in, yours, dir, errors{}, skills[{name, description, source (built-in · yours), enabled, path, files[], metadata{}, channel, updated_at}]}` |
| GET / PUT / DELETE | `/api/skills/{name}` | one skill with `body` and `content` (the whole `SKILL.md`) / write it from `{content}` (a built-in name creates your copy) / delete one of yours |
| POST | `/api/skills/{name}/enabled` `{enabled}` | switch a skill on or off (remembered in `app-settings.json`) |
| POST | `/api/skills/import` `{url}` | fetch a `SKILL.md` (a raw link, or a GitHub folder or file page) and save it |
| GET · PUT · DELETE | `/api/vault` · `/api/vault/{name}` `{value}` | list secret names / store / delete. Values are never returned |
| POST | `/api/onboarded` `{done}` | mark first-run setup as finished; with a model configured the feed's first day is written in the background right then (`feed_started`) |
| GET | `/api/firstrun` (`?lang=`) | the first conversation ([web.md](web.md#the-first-run-and-the-chat-s-opening)): `{phase (none · ask_user_name · ask_agent_name · named · done), session_id, user_address, suggestions, chips, chosen, lang, running, opening, strayed, started_at, finished_at, intro[]}`; `chips` is what the chooser offers, `intro` the three opening lines in `lang` |
| POST | `/api/firstrun/start` `{lang}` | *Start*: binds the conversation to the main chat, marks setup finished, moves `none → ask_user_name`; with a conversation already there the ritual is skipped (`done`). Answers the view with `intro` |
| POST | `/api/firstrun/pick` `{name}` | a chip was picked while `ask_agent_name`: the name is saved to the profile, the phase is `named`; 409 when no pick is due, 400 for an empty name |
| POST | `/api/firstrun/dismiss` | the chooser goes and the ritual is over (`done`) |
| GET | `/api/nudges` | for a page from before build 26 that asks when to ask for a star on GitHub: never |
| GET | `/api/update` (`?refresh=1`) | `{current, enabled, latest, newer, ahead, url, download_url, checked_at, source (nanomuse.cn · github), error, container}`: the newest release from `releases/latest/download/index.json`, then GitHub's `releases/latest`; a day's cache, an hour for a check that failed or found less than what is installed (`ahead`: a test version). `container` says whether this server runs in one, for the words on how to update |
| GET / PUT | `/api/sync/state` · `{enabled}` | conversations synced between the account's devices ([every-device.md](every-device.md#the-same-conversations-everywhere)): `{enabled, available, paused, cursor, last_pull_at, last_push_at, error, relay}`; `available` is "signed in and the setting allows it", `paused` is set after a 401 until the next sign-in, `relay` is the relay's own `{enabled, cursor, counts{conversations, messages}, limits}` or `null` when it could not be asked. `PUT {enabled: false}` turns it off here and deletes what the relay holds for the account (the other devices' switches follow at their next push or pull, which the relay refuses with `sync_off`); `PUT {enabled: true}` turns it on again and pushes the chats here. A relay refusal comes back as its status and code (`409 sync_off`). The state also carries `side_chats` (*Also sync side chats* on this device, on by default in 1.0.12) and `working` (`[{thread, cid, device, device_name, at}]`: the other devices answering right now, from the hub's `working` frames, each entry dropped after ten minutes); `PUT {side_chats: true}` sends this device's side chats up and pulls the account's once from the start, `false` keeps them local from then on |
| POST | `/api/sync/delete` | delete every synced conversation on the relay, switch left as it is; returns the state |
| POST | `/api/sync/pull` | fetch and apply the other devices' changes now: `{applied, …state}` |
| GET | `/api/cloud` | the Puck Server account as the app shows it: `{base_url, signed_in, required, models, hint, channel, signed_in_at, has_password, account_id, member, any_model, region, is_model}` ([cloud.md](cloud.md)). Every `/api/cloud/*` route below answers a relay refusal with the relay's status, its sentence, and the code in the `X-Nanomuse-Code` header; 401 `bad_key` when no account is signed in |
| GET | `/api/cloud/config` | the relay's public settings (whether sign-up is open, what is paused, the length of a code and a password); `{}` from an older relay or none |
| POST | `/api/cloud/code` `{identifier}` | send a sign-in code to an e-mail address or a phone number; `{ok}` |
| POST | `/api/cloud/verify` `{identifier, code}` | sign in with the code; answers the relay's `/v1/me` |
| POST | `/api/cloud/login` `{identifier, password}` | sign in with the account's password; answers as `verify` does |
| POST | `/api/cloud/password` `{password, current?}` | set or change the password (`current` when one is set, unless the key came from a code sign-in just now; an empty `password` with `current` removes it) |
| GET | `/api/cloud/me` | the account as the relay sees it now (`/v1/me`) |
| GET · DELETE | `/api/cloud/sessions` · `/api/cloud/sessions/{prefix}` | the account's sign-ins on every device / revoke one by the prefix the list shows; both answer `{sessions}` |
| POST | `/api/cloud/sign-out` · `/api/cloud/sign-out-all` `{all}` | sign this device out / revoke every other device's sign-in (`all: true` this one too, `{signed_out}` with the account view) |
| GET | `/api/cloud/events?limit=` | the account's activity log from the relay: `{events}`; `limit` 1 to 200, 50 by default |
| POST | `/api/cloud/models` `{on}` | *Use Puck Server models*: off, the account's chat and screen-operation model leaves the automatic order and providers' listing (as do the media models in its menu); the sign-in stays. 409 `chat_on_cloud` while the chat model is the account's |
| POST | `/api/cloud/use-as-model` `{model?}` | make the account the chat model: the recommended model unless one is named, the Cloud key from the vault; switches the account's models back on. Answers the connections view's `llm` |
| POST · DELETE | `/api/cloud/contribute` `{on}` · `/api/cloud/samples` | for pages and apps from before build 26: nothing is collected to train models, the answer is always off / delete the record the relay keeps of the account, `{deleted}` |
| POST | `/api/cloud/delete` | delete the account on the relay and sign out here; answers the account view |
| GET / PUT | `/api/hub` · `{enabled, remote_control, name}` | this device on the account's hub ([hub.md](hub.md)): `{enabled, remote_control, state, detail, device{id, name, kind, actions}, devices[], account}` / join or leave, allow or refuse remote control, rename this device (60 characters at most) |
| POST | `/api/hub/join` · `/api/hub/leave` · `/api/hub/refresh` | join (401 when no account is signed in) / leave / ask the relay for the device list again; each answers the hub view |
| DELETE | `/api/hub/devices/{device_id}` | forget a device of the account; 502 when the hub is not connected |
| POST | `/api/hub/ask` `{device, text?}` | the side chat addressed to a device (by id or name; created if needed) and, with `text`, the first message in it, which runs on that device: `{thread, event}`; 404 for no such device |
| POST | `/api/computer/key` `{name}` | a key of its own for the helper of a computer ([hub.md](hub.md#a-computer-with-a-helper)), valid for 90 days: `{api_key, expires_at, base_url, hub, server, level}`; 409 `no_hub` when this server is not signed in to an account |
| GET | `/api/bridge/tools` | for a command the agent runs, not the app: the device tools `nanomuse-device list` prints, `{ok, tools[{name, description}]}`. No app token; the call token the shell tool minted comes in `X-Nanomuse-Bridge` (401 otherwise), as for `POST /api/bridge/{kind}` |
| GET | `/api/browser/{thread}/frames/{id}.jpg` | a browser frame (JPEG, in memory for the current session) |
| POST | `/api/browser/{thread}/control` `{action: click(x,y as 0–1 fractions) · type(text) · key(key) · scroll(dy) · navigate(url) · look · handed_back}` | you drive the agent's browser; `handed_back` is what the Android app sends when you close its take-over sheet (a fresh frame, the agent told); `409` when the browser is not open (open a URL first) |
| GET | `/api/browser/{thread}/page` | the page as text and controls, while you have it (`409` otherwise): `{url, title, items, …}`; password and code fields say only whether they are filled |
| POST | `/api/browser/{thread}/page` `{action: fill(ref, text, enter?) · click(ref) · select(ref, values) · key(key) · back · reload · navigate(url)}` | use one of them; answers with the page afterwards |
| POST | `/api/browser/{thread}/captcha` | help with the captcha on the page, while you have it and `browser.captcha_help` is on: `{outcome, provider, audio, tries, picture}` |
| POST | `/api/browser/{thread}/captcha/listen` | reCAPTCHA's recording for the person who has the page: `{another}` → `{outcome, sound}` (MP3, base64, never stored) |
| POST | `/api/browser/{thread}/captcha/answer` | what they heard, typed into the captcha: `{text}` → `{outcome}` |
| GET / DELETE | `/api/browser-sites` · `/api/browser-sites/{site}` | the sites the server's browser is signed in to / sign out of one |
| GET | `/api/push` | `{available, public_key, subscriptions, devices[]}`: the VAPID public key to subscribe with |
| POST | `/api/push/subscribe` `{subscription}`, `/api/push/unsubscribe` `{endpoint}` | register / drop this device's `PushSubscription` |
| POST | `/api/push/test` | send a test notification to every subscribed device |
| WS | `/ws` | live events; the first frame is `{"kind": "auth", "token": …}` |
| WS | `/ws/notices` | for a desktop window, which has no Web Push: the notifications a subscribed browser gets, the answer to a message written in the web app, and how many things wait for you; `{kind: "settled", tag}` when a question was answered or has run out, to take its notification away. The same first frame, then nothing from the client |

The optional `waiting_followup` is null when there is nothing due. Otherwise it includes `kind` (`waiting`), `id`, `subject`, `sender` (when named), `quote`, `due` (YYYY-MM-DD), and `time` (HH:MM) and `correction` strings, empty when unspecified.

### WebSocket

The client's first frame is `{"kind": "auth", "token": "…"}` (within ten seconds, or the socket closes with 4401, as it does for a wrong token). Then the server sends `{"kind": "hello", "state": …}` (the same payload as `/api/state`). Then:

| Server → client | Meaning |
|---|---|
| `event` | a new timeline event (`user`, `assistant`, `tool`, `approval`, `question`, `artifact`, `browser`, `notice`). An `approval` carries `summary`, `purpose` (what you asked for), `target`, `covers` (`task` or `once`: what a yes holds for), `risk`, `warnings`, `args`. A `browser` card carries `url`, `title`, `action`, `frame` (id of the latest picture), `frames`, `status` (`live` / `done`), `by_user`, `backend` (`playwright` or `device`) and the frame's `width` / `height` in CSS pixels. An `artifact` carries `path`, `name`, `action` (`write` or `update`) and `title`, as `/api/file-title` gives it; it is somebody else's text, and empty or missing (events before 1.3.0) when only the file's name is known. Events produced during a background pass carry `source: "background"` and `about` (the pass label). The `assistant` bubble that ends a run carries `final: true` (set on emit, or as an `update` when the bubble was already on screen); the step-by-step narration before it does not; a client that mirrors background results into notifications should key off that flag. An `assistant` event also carries `turn` (the id the account's record keeps the turn under, when the runtime is signed in to Puck Server) with `turn_source: "own"` when the turn ran on a key of the person's own, `pictures` (the addresses in its text a client may load a picture from without being asked, [sentinel.md](sentinel.md#addresses-the-conversation-has-seen); left out when there is none), and `feedback` (`up` / `down`) once a thumb was given through `POST /api/threads/{id}/feedback` |
| `update` | fields changed on an existing event (a tool finished, an approval was decided, a browser card got a new frame) |
| `event_removed` | `{thread, id}`; an event left the timeline: a message deleted on another device of the account (conversation sync) |
| `working` | `{thread, cid, device, device_name, working, at, state?, detail?}`: another device of the account started (`true`) or finished (`false`) a turn in a synced conversation; the app shows *{device} is working…* under the last message while `true` (*{device} is working: {detail}* or *{device} is waiting for you* when the two fields are there, relay 0.31), and drops it when the reply arrives or after ten minutes. The `hello` state lists the live ones under `working` |
| `stream_start` / `delta` / `reasoning_delta` / `stream_end` | the assistant reply being generated; `reasoning_delta` is the model's thinking as it streams, sent only with `show_thinking` on and never stored on its own (the final `assistant` event carries the whole of it); `stream_end` carries `discard: true` when what streamed turned out not to be a reply (a prompt-mode tool call, a quiet background pass) |
| `status` | idle / working / waiting, with a short detail line |
| `thread`, `thread_cleared`, `thread_deleted` | thread list changes |
| `firstrun` | `{firstrun}`; the first conversation moved on (*Start*, the model's `nanomuse-naming` block, a pick, a dismissal): the same view as `GET /api/firstrun` without `intro`; the chat redraws its chooser. The `hello` state carries it under `firstrun` |
| `goals`, `memory`, `ideas`, `feed_posts`, `profile`, `settings`, `connections`, `skills`, `approvals_reset` | refresh hints for the tabs |
| `confirm` | `{state, id, thread}`: a step waits for a [confirmation](sentinel.md#by-hand), or how it ended; `state: "setup"` when the setup changed |
| `phone` | a phone connected or left: the `/api/phone` view |
| `schedule` | `next_wake_at` changed (a reminder was set or fired, a goal's cadence moved, the quiet hours ended): `{next_wake_at}` or `null` when nothing is due. The Android runtime re-arms its alarm from it |
| `device_ack`, `device_request` | to a connected phone: the answer to its announcement, and a request for its screen or an action ([gui.md](gui.md#the-device-protocol)) |
| `error`, `pong` | replies to client messages |

Client → server: `{"kind": "send", "thread": "main", "text": "…", "language": "en", "via": ""}` (`language`, `via` and `mid` optional; with `mid` the answer is `{"kind": "sent", "mid": "…", "event": {…}}`, or an `error` that carries the `mid` when it was refused; the rest as on `POST /api/threads/{id}/send`; a refused `via: "cloud"` comes back as `{"kind": "error", "error": "…", "code": "signed_out"}`), `{"kind": "approval", "id": "…", "approved": true, "scope": "once"}`, `{"kind": "ping"}`. A phone that lets the agent operate it also sends `{"kind": "device", …}` once and `{"kind": "device_result", …}` in answer to each request.

Timeline events are persisted per thread in `<data_dir>/threads/<id>.json`, so the history survives restarts.

## Developing the front-end

```bash
cd web && npm install
npm run dev          # Vite on http://localhost:5173, proxied to the server on 8787
npm run build        # writes nanomuse/server/static/; commit the result
```

Add `cors_origins = ["http://localhost:5173"]` to `[server]` while using the dev server. The app is plain React + TypeScript + Tailwind with no state library; `web/src/store.tsx` holds the reducer and the WebSocket client, `web/src/screens/` one file per tab.
