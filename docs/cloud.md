# Puck Server

The admin console distinguishes an invalid token from a service failure. Only a 401 rejects the token; network and server errors keep the entered token for retry, and a late rejection from an older request cannot lock a newer sign-in.

Daily analytics labels and tooltips use the site's configured timezone offset, including UTC, regardless of the operator's browser timezone.
Unchanged settings polls preserve unsaved allowance edits. A changed server value still refreshes the corresponding editor.
Changing an Activity filter discards pending responses from the previous filter. Automatic refresh pauses while older event pages are being read, so it cannot discard a pending or already loaded More page.
The admin console counts each demo visit once in its daily chart, including visits present in both the active and recent lists. Days follow the site's configured timezone offset.
The admin console classifies legacy Python runtime sessions with an `AsyncOpenAI/Python` user agent as runtime sessions, matching the relay.

The "start now" path: sign up with an e-mail address and use the models your server offers, within the allowance its operator set, without an API key of your own.
Bringing your own key still works exactly as before: this is one more
provider, not a replacement.

If a saved numeric admin-console preference is blank or is not a finite number, the console uses that setting’s default value.

Admin-console refreshes keep the newest response for each URL. Responses from before sign-out cannot repopulate the cleared cache or replace a later account’s data.

## In the app

Since 0.1.20 the account is where every app starts: the first screen asks for an
e-mail address and sends a six-digit code (or, once you have
set one, takes your password) and then asks which model answers: the account's
own (the Cloud) or a key of your own. A phone number is offered only on a
server that sends SMS (`sign_in` in `/v1/config`, relay 0.38: `["email"]` or
`["email", "phone"]`). Codes by SMS reach mainland China numbers
only (号码认证服务 sends nowhere else); there, a Hong Kong, Taiwan or overseas number is
told so at once (`phone_region`) and signs in with an e-mail address instead.
Signing out brings that screen back
(self-hosters: `[cloud] required = false` or `NANOMUSE_CLOUD_REQUIRED=0` on the
runtime). The screen is a door, not a wall: *Use your own API key instead* steps
past it into setup's own-key path, and with a key of your own the app works
signed out (chat, hands, pictures, clips); the sign-in waits under
*Connections* (phones: *Settings → Puck Server*) for the Cloud models, sync
and your devices. After the code the app has:

- a provider called **Puck Server** under *Settings → Providers*, an
  ordinary OpenAI-compatible provider whose key is the token the relay issued;
- the account's chat model, `deepseek-v4.1-flash-1017`, and its screen model,
  `qwen3.5-397b-a17b`, under *Settings → Models* (web console: *Connections*).
  The hosted relay calls Baidu Qianfan. Existing sessions and account balances carry over.
  A row you have not set follows one
  order: the chat model's provider when it is a key of yours that can do the
  job, else Puck Server while signed in, else the first key of yours that
  can; the *Automatic* entry of the row says what that gives right now, and a
  key you add later asks *Use it for* before any row moves
  ([own-key.md](own-key.md#which-model-does-what)).

Android, iPhone and desktop 1.0.10 hide the hosted media entries in their native pickers. With those installed versions, open your server's image page (`/app/?image=generate`) or video page (`/app/?video=wizshot`) in a browser and sign in with your existing account. No reinstall or provider key is needed.

For a picture from text, the account uses `musesteamer-air-image` and returns one picture per request. Editing a reference image, including redrawing an avatar in different poses, requires an image-editing provider of your own.

To make a short character video, sign in to your server's video page (`/app/?video=wizshot`) with the same account. Describe the action and supply accessible HTTPS links to a portrait and 10 to 60 seconds of reference speech in WAV format. An optional shot image must have a short edge of at least 720 pixels. If omitted, the portrait serves as the shot image. The page requests four seconds of silent performance from `ernie-wizshot-me`. Reopening the page in the same browser checks the same task. Download the finished clip while its link is valid. Older apps that can send only a prompt or an initial frame can use this page or their own video provider.

*Settings → Puck Server* (the *Account* screen) shows who is signed in (a
masked hint, never the number) and since when; sets, changes or removes the
**password** (the relay sets the minimum, eight characters by default; scrypt on the relay; locked for a while
after repeated wrong attempts, and a fresh code sign-in opens it again); today's
use, and how much of the limit is used when the operator set one; **usage by kind** (chat,
pictures, video) today and in all, and **by model**; the
**sign-ins**: every device holding a key, how it signed in (code or password),
when it was last used, each revocable; the account's own **history** (sign-ins,
password changes, refusals; never message content); and the ways
out: *Sign out* on this device, *Sign out everywhere*, *Delete the account*.
The limit belongs to the address: signing in again, on
this phone or another, gives a new key for the same account and does not start
the count over.

**What a sign-out leaves on the phone** (0.1.40, contract C12). A sign-out (on
this device, everywhere, or to use a different server) asks one question,
*Keep this account's chats on this device*, off by default. Off, the account's
chats, memory, feed, goals, routines and face are removed from the phone (with
sync on, the relay still has the chats for the next sign-in); on, they are put
aside and come back when the account signs in again. Signing in as another
account goes through the same sign-out. *Delete the account* removes the account
at the relay and everything of it on the phone; what your own server keeps, chats,
memory, goals, tasks, files and connections, stays and is deleted in its web app. The next
sign-in with the same address is a new account that starts empty. A key the
relay refuses (`401 bad_key`: *Sign out everywhere* from another device, a
relay reset, a relay bug) is a sign-out nobody on the phone could answer, so
the phone keeps the account's data aside as *Keep* would, removes the key, and
the sign-in page says *Your sign-in on this phone was ended. Sign in again to
continue; your chats are kept on this device until then*; the next sign-in as
the same account restores it, another account sees nothing of it. Only
`401 account_deleted` (the relay's answer, from 0.1.40, to a key whose account
was deleted) lets the phone remove the data, since there is nothing to come
back to. Every piece of state, where it lives and what happens to it on each
event is the table in [sync.md](sync.md). The one addition to the wire is that
error code; an older relay answers `bad_key` for both and the phone keeps the
data.

Signing in a second provider next to it (your own Model Studio key, DeepSeek,
a local server) works as always; the relay's models can be mixed with yours
in a model group.

## What the relay keeps

The relay is the code in [`cloud/`](../cloud/README.md). It stores:

- a salted hash (HMAC-SHA256) of the e-mail address or the mainland China
  phone number, a masked hint such as `so***@example.com`, and
  the address itself encrypted (AES-GCM, key derived from the relay's secret)
  so the operator can see who an account belongs to on the admin page (the
  database file alone shows nothing);
- the hash of each key issued, with the device name you signed in from, how
  (code or password), when it was last used and, once registered, its Hub
  device id and kind; revoked keys keep their row so the sign-ins list can say
  so;
- the password, if you set one, as an scrypt hash, never the password;
- per request: the kind (chat, picture, video), the model, the token counts
  and the amount charged;
- since relay 0.28, per chat request, how it went (the `calls` table): how
  long it waited for a slot at the provider, the time to the first token and
  the whole, how it ended (ok, a provider error or timeout, a content-check
  refusal, a broken connection, an allowance refusal), how many messages and
  pictures the request carried, which tools the client offered and which the
  reply called (names only), whether it was a screen-operation turn, the
  client platform and, from relay 0.31, how many of the prompt tokens the
  provider served from its cache. Never a word of the conversation. Rows older than
  `CALLS_KEEP_DAYS` (90) are removed, and the operator's *Live* and *Usage*
  pages read these rows in aggregate (how busy the model endpoint is, how
  fast it answers, which platforms queue);
- since relay 0.28, a device may say in its hub hello which model it runs on
  (`llm {provider, model}`, the two ids and nothing else: never a key, an
  address or a setting), so the operator can see which providers people
  configure for themselves. The apps of 1.0.6 and earlier say nothing; from
  1.0.7 every client says `cloud` while the account's models answer and the
  catalogue's vendor id (`openrouter`, `bailian`) with the model id on a key
  of its own;
- a timeline of account events (signed in, failed sign-in, password set or
  changed, signed out, refused for budget, upstream error) with a
  device name, a model or an error code as the detail, never message content;
- video-task rows belonging to the account, including the reserved cost and the provider's latest status, for polling and billing;
- the agent's name and look (`/v1/me/profile`): which face it wears (the dragon,
  an emoji on a colour, or one drawn in the avatar studio, with that face's five
  stills as small WebP pictures), so every device of the account shows the same
  one. The write is partial from relay 0.25: a device sends what changed on it,
  the name alone for a rename, the face with its pictures for a new look, and
  every field it leaves out keeps its stored value (a blank name too), so a
  phone that renames the muse before it has pulled the account's face no
  longer sends the dragon in the name's place and takes the face off every
  other device; an `avatar` other than `face` drops the stored pictures, so no
  device reads `has_face` as a face still worn. The clients of 1.0.3 send the
  whole look on every write and are read exactly as before. Since 0.1.34 the
  same profile lists the account's **connectors**: which
  device connected which service (a label; how it signed in: OAuth, a key, or
  open; and when), so another device can say "connected on your Mac". The
  credential itself stays on the device that holds it; the relay refuses an
  entry that carries anything named like one. Never a key or a setting.
- the agent's living Markdown documents (`/v1/me/docs`): `SOUL.md` (body only on mobile so local icon frontmatter stays on the device), `USER.md`, `MEMORY.md` (`GLOBAL.md` on mobile), `IDENTITY.md`, and `AGENTS.md`. The relay returns a list with a name and revision for each document. To change a document, send its revision as `base_rev`. Omitting it or sending `0` only creates a missing document or repeats identical content. A different copy returns `409 doc_conflict` with the current document. The relay accepts up to 256 KiB for `soul` and `memory`, 128 KiB for `agents`, and 64 KiB for `user` and `identity`. It rejects obvious API keys or private keys (`400 no_secrets_in_docs`). When one device saves a change, the Hub broadcasts `{"type": "docs", "rev", "names", "device"}` so other signed-in devices pull it (`plan` is the goals and routines of the always-on runtime as JSON: written by it, only shown elsewhere); conflicting `memory` updates merge deterministically by bullet union. Deleting the account deletes all stored documents.
- the account's **synced own-key API providers** (`/v1/me/providers`, *Sync API providers between my devices*, on by default under Data controls): API-key-based catalogue vendors and custom OpenAI/Anthropic/Gemini-compatible endpoints (label, protocol, base URL, `append_v1`, API key, model list, capabilities, custom User-Agent, Azure mode, enabled flag). Every payload is encrypted at rest with AES-256-GCM using a domain-separated key bound to the account and provider ID (`aad = "<account_id>:provider:<provider_id>"`); local loopback URLs (`localhost`, `127.0.0.0/8`, `::1`, `0.0.0.0`, `*.localhost`), OAuth/device-code subscriptions, and `Puck Server` itself are never synced. Changes broadcast `{"type": "providers", "rev", "ids", "device", "enabled"?}` over the Hub. Turning the switch off, calling `DELETE /v1/me/providers`, or deleting the account immediately deletes every encrypted provider row from the relay while leaving local device configurations intact. An iPhone app hands over once what the account does not have and then leaves this sync ([models.md](models.md#providers)). Because an older iPhone app with the same Apple ID can lose its key and still send its entry, an empty `api_key` from an iPhone keeps the stored key (relay 0.40), but only while address and protocol are the same; with another address the old key is dropped, never sent there. `keeps_keys: true` in the list says that the relay does this.
- since relay 0.19, the **synced conversations** (*Sync conversations between
  my devices*, on by default): the text of the account's chats (each
  conversation's title, kind and which device started it, each message's role,
  text, time and device, the names and sizes of attached files, and the files
  themselves where the server or the iPhone sent them), so every device shows the same ones. Turning the switch
  off deletes all of it; so does deleting the account. The section
  [Conversation sync](#conversation-sync) below has the shape.

- since relay 0.29, **the record**: every chat turn the relay answered, in
  full: the request as the relay sent it to the model (every message: the
  system prompt with your memory, SOUL and instructions, what you wrote, what
  tools returned; the tool definitions; the sampling fields) and the answer as
  the model gave it (content, reasoning, tool calls, finish reason, usage).
  Pictures, audio and clips are taken out and kept once each as files named by
  their SHA-256, a `blob:sha256:` reference standing where each was; a
  screenshot the app resends with every turn of a screen operation is one
  file. With the turn: the model, the platform, the device and conversation
  the app named (`X-NanoMuse-Device`, `X-NanoMuse-Conversation`, 1.0.7 on),
  the token counts (from relay 0.31 with the cached part of the prompt), and
  the address and client software like every request. From relay 0.31 also
  where the turn came from as the app says it: who started it (a person, a
  scheduled task, the feed's routine, a goal's check, another device), its
  turn and step in the conversation, the screen-operation task and step it
  belongs to, and the script of what the person wrote (one word: `zh`,
  `latin`, `ja`, …; never the text itself). The section
  [Provenance](#provenance) has the headers.
  It is the account's own data, so its devices can read it back and the
  operator can see a problem whole; it does not depend on either switch
  below. The section [The record](#the-record) says what is kept, who reads
  it and how it goes.

- since relay 0.31, **what the apps report around a turn**: short records of
  codes and numbers, never a message — what the Sentinel decided about a tool
  call and at which risk, how an approval went, why a reply was stopped by
  hand, a thumb up or down on an answer, how a screen-operation step went.
  Each is tied to the turn's id when the app knows it; the section [Client
  events](#client-events) lists them. They go with the kept turns when the
  person deletes them, and with the account.

Message content is kept as *The record*, *Data controls* and *Conversation
sync* below say, and not otherwise: the request is forwarded to the
operator-configured upstream model and the reply is streamed back. On Qianfan, the operator can set `CHAT_MODEL_CONCURRENCY` to give chat and screen operation separate queues. At 60 slots per model, 60 simultaneous chats can run while the screen model handles up to 60 requests of its own. A saved model ID uses the queue of the upstream model it resolves to. Relays without this setting and self-hosted relays using another provider keep the shared `CHAT_CONCURRENCY` limit (12 by default).
These limits count active calls in one relay process. Each account also has its own per-minute request limit. A model request counts when it is admitted, including requests that later fail or are cancelled before output. Chat, image and video submissions share that account limit, which survives relay restarts; an internal provider retry does not count again. A `429 rate_limited` response includes `Retry-After` and `error.retry_after` in seconds. The relay queues excess concurrent calls and retries an upstream 429 or 5xx only before output starts. Every response carries an
`X-Nanomuse-Request` id so a problem report
can be matched to a ledger row without any content being logged. Deleting the
account (`POST /v1/auth/delete` with the account's key) removes all of it: the
account, keys, devices, profile, ledger, events, kept conversations, video
tasks, the synced conversations and cursors, the hub connections and the live
*working* notes; the relay's tests check every table for the account afterwards,
and that the same address signing up again is a new, empty account. See
[privacy.md](privacy.md).

## Data controls

Puck collects no conversations to train models. The switch *Help improve* that
nanoMuse has under *Settings → Data controls* is not in Puck, and since relay 0.38
the relay has nothing behind it: it keeps no copy for training, exports none and shows
the operator no conversation.

Two things stay because existing installations need them:

- **Older apps.** `POST /v1/me/contribute` still answers, whatever is asked for, with
  `on: false`, and `/v1/me.contribute` says the same, so an app from before shows the
  switch as off and nothing is kept.
- **What an older version kept.** Turns somebody gave before the update stay in the
  database until that person deletes them: nothing is removed without being asked.
  *Settings → Data controls → Delete saved records* removes them together with
  [the record](#the-record) (`DELETE /v1/me/samples` answers `{deleted, turns, files}`),
  and so does deleting the account. `contribute.samples` counts what is left.

The relay does not receive a location (the
apps never send one), but from relay 0.10 it records the network address and
the client software (`User-Agent`: the Android app and its version, the
runtime on Windows / macOS / Linux, a browser) with each sign-in, request,
event and device, and keeps the account's first and last address; the admin
page shows them per account and per address (`GET /v1/admin/address?ip=`), and
they are deleted with the account. From relay 0.11 the admin page also says
where an address is (country, province, city), looked up in an offline copy
of ip2region's database on the relay's own disk; no third party is asked, and
nothing more is stored (the place is computed when the page is drawn).

## The record

Since relay 0.29 the relay keeps every chat turn it answered, in full, as the
account's own data, so that a person's devices show the same history with the
screenshots in it, and the operator can see a problem whole instead of
guessing from counts. A turn is:

- the request as the relay sent it to the model: every message (the system
  prompt with your memory, SOUL and instructions; what you wrote; what tools
  returned), the tool definitions, the sampling fields and the relay's
  defaults, with the model named as the app knows it and the relay's own
  `user` and `stream_options` left out;
- the answer as the model gave it: the assistant's message whole (content,
  reasoning, tool calls, finish reason), assembled from the stream when it
  streamed, with the usage; a stream that broke off is kept with what arrived
  and `status: partial`, and `meta.ended` says why (relay 0.30):
  `client_gone` is the app closing the stream (the person stopped it, or the
  app gave up waiting), `upstream_timeout` and `broken` are the provider's
  end;
- the pictures, audio and clips, taken out of the messages and written once
  each to a file named by its SHA-256 (`MEDIA_DIR`, next to the database);
  `blob:sha256:<hex>` stands where each was and the turn's `meta.media` lists
  them with type and size. A screenshot that an app resends with every turn
  of a screen operation is one file however many turns name it;
- the model, the platform, the device and conversation the app named
  (`X-NanoMuse-Device`, `X-NanoMuse-Conversation` on the chat request, 1.0.7
  on), the token counts, the client software and language, and the address
  the request came from (the operator's view only).

It is written after the answer has left, off the request's path, and is never
the reason a chat fails. It does not depend on *Sync conversations* (that is the apps' own
copy of a chat). The record is off unless the relay's operator sets `RECORD_TURNS=1`; in
earlier versions it was on unless set to 0. While it is off, `POST /v1/turns` answers 404 and the apps
stop sending; turns kept before can still be read and deleted. The console's
figures on people's own model keys (`own_keys`) come from it and only grow with `RECORD_TURNS=1`. The files of synced
chats still travel there; one that no chat or profile names any more goes after seven days.
The timestamp is captured when the reply finishes. Records from the same account
are saved in that order, including replies with media, while other accounts can
record independently. A failed write does not block that account's later turns.

If two accounts send the same picture at once, each keeps its own reference
to one file. After one account deletes its record, the other can still open
the picture.

**Who reads it.** The account's devices: `GET /v1/turns` (newest first; paged
with `before` and `before_id`; `conversation=` for one chat), `GET
/v1/turns/{id}`, and the files at `GET /v1/blobs/{sha256}`; a file opens
only for an account that holds a reference to it (one of its turns, its
profile's clips, an upload of its own); knowing a hash opens nothing. Naming a
`blob:sha256:` hash in a chat message only attaches a file the account already
holds; another account's hash neither grants access nor prevents deletion. The
person's view leaves the address out. The operator sees figures only, `GET
/v1/admin/record`: turns and files in all and per day, the store against its cap.
There is no route that shows the operator what was said; whoever runs the server can
still read its database, because a turn is stored compressed, not encrypted.

History pages use the existing timestamp indexes to skip newer seconds before applying the insertion-order tie-break.

**Turns on your own key.** From 1.0.7 an app that ran a turn on a key of its
own sends it up afterwards, so the record is whole wherever the model was:
`PUT /v1/blobs/{sha256}` for each picture (raw body with its `Content-Type`;
the hash is checked; `HEAD` first, or `known: true` in the answer, says
another device already sent it), then `POST /v1/turns` with `model`,
`messages` (references, or data URLs inline), `response: {message, usage?}`,
and `provider`, `ts`, `conversation`, `id` and `status` as the app has
them (with `status: partial`, `ended` in the app's word: `aborted`, `error`,
`abandoned`), and from relay 0.31 `run`, `turn`, `step`, `trajectory`,
`trajectory_step` and `platform` as [Provenance](#provenance) defines them;
the row says `source: own`. The Python runtime does this
for every model call that does not go to the relay — a configured provider,
the ChatGPT sign-in, the hands' own model — while an account is signed in on
the computer: the call is sent up afterwards from a queue in memory, with
the request as it went (less the key), the reply, the usage and the
provenance; pictures past two megabytes go as files first. Signing out
drops the queue; nothing is sent without an account. A reference to a file the account
never put up is a 400 `unknown_blob`. One account sends at most
`RECORD_UPLOADS_PER_MINUTE` turns and files a minute (120; a 429
`rate_limited` says to send the rest later) and holds at most
`MEDIA_ACCOUNT_MAX_MB` of files (2048; a 413 `quota_exceeded`); past
`MEDIA_MAX_GB` in all, nothing is taken from anyone until the hourly trim
has run (507 `store_full`). Both are written off the request's loop.

**The face's clips.** The same files carry the drawn face's clips between
devices: the device that animated it puts the clips up and names them in the
profile (`clips: {mood: {sha256, mime, bytes}}` on `PUT /v1/me/profile`),
the others download them instead of rendering their own. The clips go with
the face: `clips: null`, another avatar or `DELETE /v1/me/profile` clears
them.

**How it goes.** *Settings → Data controls*' delete removes the record:
every turn of the account and every file only those turns
referenced. The files of synced chats and the face's clips stay; deleting the account
takes them too. `RECORD_KEEP_DAYS` (0, the
default: kept until you delete it; it also holds for turns of a record since switched off) sweeps older turns once an
hour. The files are bounded by `MEDIA_MAX_GB`: past it the least recently
used go first, the turns stay and show a reference to nothing where those
pictures were; a clip a profile wears is never trimmed. A file the disk would
not let go of at the moment of a delete is tried again at every sweep until
it is gone. `/v1/me.contribute.record` tells the apps what is held:
`{on, turns, own, files, media_bytes, keep_days}`, and the answer to `POST
/v1/me/contribute` carries the same `record`. The account page at `/app`
shows the record (turns, own-key turns, files, how long the relay keeps
them) and offers the delete whenever it holds anything. Each file counts once per account, even when several
conversations reference it. The relay looks up the account’s calls and file
references without reading conversation bodies.

**Questions and calls (0.31).** A person's one message often takes the
agent several model calls: it asks for a screenshot, taps, reads the screen
again, answers. The record keeps one row per call, so counting rows
overstates what people asked; the relay now counts both ways. Each row says
whether it *opened a question* (`turn_start`): the app's `step` settles it
(1 opens); without one, the last message of the request does — from the
person it opens, from a tool or the assistant it continues; a request with
no message of either kind opens. Every row carries `turn_key`, the id of the
row that opened its question (a continuation finds it by the conversation's
`turn` number, or failing that the nearest earlier opener in the same
conversation), so the question's calls group in SQL. Rows from before get theirs from a
backfill in the analytics loop, oldest first; until it reaches them they are
counted in neither figure and `GET /v1/admin/record` reports them as
`questions.pending`. The figures: `/v1/admin/record` has `questions` beside
`n` for the whole, the period and each day, and a `questions` block (how
many, how many carried a picture or ran the hands by the trajectory the app
named, how many calls each took as buckets `1`, `2-3`, `4-7`, `8-15`,
`16+`, and the mean).

**What that costs.** A turn's row carries its request, and the columns the
figures sum sit after it in the row, so a sum that read them walked every
body: half a minute for a week of turns on a 30 GB file, more with the
cache cold. The figures read an index of
those columns instead (`turns_figures`, built at the first start after the
upgrade in one pass over the record) and answer in well under a second. The
backfill reads and rewrites the record's rows a hundred at a time, writes
them twenty-five per transaction, and pauses after each page for as long as
the page took, so the console and the apps keep their share of the disk
while it runs: an hour or so for a hundred thousand calls.

## Provenance

A model call is one of many in a conversation, and the app knows things about
it that the request body does not say. From relay 0.31 the apps say them in a
few headers on the chat request, and in fields of the same names on a turn
they send up from a key of their own (`POST /v1/turns`; the headers fill in
what the body leaves out). Each is optional; an app from before sends none,
and the relay stores *not said*, never a guess.

| header | body field | what it says |
| --- | --- | --- |
| `X-NanoMuse-Run` | `run` | who started the turn: `person` (someone typed or tapped), `schedule` (a scheduled task), `feed` (the feed's daily routine), `goal` (a goal's check or evaluation), `hub` (this device ran it for another device's request). Lower case, `[a-z][a-z0-9_]{0,23}`; a word the relay has not met is kept as said |
| `X-NanoMuse-Turn` | `turn` | the turn's number in the conversation, from 1: the person's first message is turn 1, the reply to their second message is turn 2 |
| `X-NanoMuse-Step` | `step` | the model call's number within the turn, from 1: a turn that calls tools makes several |
| `X-NanoMuse-Trajectory` | `trajectory` | the id of the screen-operation task this call belongs to (`[A-Za-z0-9_.:-]{1,80}`), the same on every step of it |
| `X-NanoMuse-Trajectory-Step` | `trajectory_step` | the step's number within the task, from 1 |
| `X-NanoMuse-Platform` | `platform` | the app's own word on its platform when its user agent would not say (the desktop's uploads go out from Node; the runtime's calls from an SDK): one of `android`, `ios`, `desktop`, `windows`, `macos`, `linux`, `runtime`, `browser`. Anything else is ignored and the user agent decides |

`X-NanoMuse-Device` and `X-NanoMuse-Conversation` (1.0.7) are unchanged and
go with these. The relay keeps the six in the turn's row of the record
(`run`, `turn`, `step`, `trajectory`, `trajectory_step`, read back on `GET
/v1/turns` when said) and in the
call's telemetry row (`run`, so the Usage and Platforms pages can tell a
person's turn from a routine's). The
record's row also carries `script`, one word for the script of the person's
last message (`zh`, `ja`, `ko`, `ru`, `ar`, `th`, `hi`, `he`, `el`, `latin`,
or none), computed as the turn is written and kept instead of the
`Accept-Language` header most apps leave empty.

## Client events

From relay 0.31 the apps report what happened around a turn that the request
itself does not show, as short records of codes and numbers: `POST /v1/events`
with `{"events": [{kind, ts?, turn?, conversation?, data}]}`, at most 100 per
request and 60 requests a minute from one account (a 429 says to send the rest
later); the answer is `202 {kept, dropped}`. `kind` is dotted lower case;
`turn` is the record's id for the turn (the `x-nanomuse-request` header of a
Cloud turn; an own-key turn's `id` with `"source": "own"` beside it, which the
relay turns into the record's `own-…` form); `data` is a flat object of at
most 16 short codes, numbers and booleans. A value that looks like prose (over
120 characters, or not of `[A-Za-z0-9_.:/ -]`) is left out, a nested object is
left out, an event of the wrong shape is dropped and counted, not refused:
this is how the relay keeps the promise that no message travels here. The
kinds and what their `data` holds:

| kind | data |
| --- | --- |
| `sentinel.decision` | `tool`, `risk` (`safe`, `moderate`, `sensitive`, `critical`), `decision` (`allow`, `ask`, `deny`), `grant?` (`once`, `schedule`, `conversation`, `always`: the permission that covered it), `policy?` (what the policy said before anyone was asked), `by?` (who settled it: `policy`, `auto`, `grant`, `person`, `timeout`), `channel?`, `tainted?` (bool), `warnings?` (count), `ok?` (bool: whether the tool then ran without an error; the desktop sends it, the runtime does not), `class?` (the phone's own class of the step: Android's risk gate says `safe`, `install`, `destructive`, `outbound`, `remote` or `money`; the iPhone's permission check says `privacy`, `media` or `system`, the category of the `apple-*` command) |
| `approval.result` | `tool?`, `risk?`, `allow` (bool), `scope?` (`once`, `schedule`, `conversation`, `always`), `by?` (`person`, `timeout`, `other_device`, `auto`: the app answered no itself, as the iPhone does for a hub task while it is not on screen), `waited_s?`, `channel?`, `warnings?` |
| `turn.stopped` | `reason`: `wrong`, `slow`, `changed_mind`, `done`, `other`, `skipped` (the person stopped a reply and said, or did not say, why), `turn_no?` |
| `turn.feedback` | `vote` (`up`, `down`, `none` when taken back), `reason?` (`wrong`, `unhelpful`, `unsafe`, `slow`, `other`), `turn_no?` |
| `turn.ended` | `ended`: `aborted` (the person pressed Stop), `error`, `abandoned` (a turn kept short, in the app's word; the runtime sends `aborted` for every stopped run, whichever key it ran on), `turn_no?` |
| `hands.step` | `trajectory`, `step`, `action` (the action's kind: `tap`, `type`, `open_app`, …; `end` closes the run), `outcome?` (`ok`, `failed`, `refused`, `stopped`, `handed_over`; on `end`, the run's status: `done`, `ask`, `blocked`, `stopped`, `failed`, `max_steps`), `latency_ms?` (the model's time on the step) |
| `app.opened`, `screen.viewed` | `screen?` (a screen's code name) |

The operator reads them at `GET /v1/admin/client-events` (newest first;
`kind=` a comma list, `account_id=`, `before=` the last id shown) and sees the figures on the admin
page's *Data controls* panel (`/v1/admin/client-events/summary?days=`: by day
and kind, and the split of each kind's codes: what the Sentinel decided, how
approvals went, why replies were stopped, how the thumbs fell). *Settings →
Data controls*' delete removes them with the turns; deleting the account
removes them too.

## Deletions

When a person
deletes their kept data (`DELETE /v1/me/samples`) or their account (`POST
/v1/auth/delete`), the relay writes one line to a ledger — the account's
`subject` pseudonym, the time and the scope (`samples` or `account`) — and
nothing else about them stays. `GET /v1/admin/deletions?since=` lists the
lines, oldest first. A relay from before 0.38 could export turns under that
pseudonym; whoever has such an export drops every line of those subjects. The pseudonym names nobody
without the relay's secret, and the ledger is all that outlives the account on
purpose.

## Conversation sync

*Settings → Data controls → Sync conversations between my devices* (0.1.36,
relay 0.19) is the other switch on that page, **on by default** for a signed-in
account. With it on, each device pushes the text of its turns to the relay and
pulls what the others pushed, so the phone, the computer and the web app show
the same chats: the title of each conversation, who started it, and each
message's role, text, time and device. Files and images are not uploaded; a
synced message carries only the names and sizes of what was attached, and the
files stay on the device that made them. Deleting a chat on one device deletes
it on all of them; renaming does the same. Chats addressed to another device
or run for one (*From Pixel 8*) are not synced at all.

**One thread** (0.1.37). An account has one main conversation, and every
device's main chat *is* it: the first device to push names its id, the others
adopt it (`main_exists` → `cid_main`, pull first on sign-in), and the main chat
on each device shows the union of what was said on all of them, ordered by
time (a tie keeps the local message first, a message is known by its `mid`, so
nothing shows twice and a device's own messages coming back are ignored). A
message written on another device is a read-only bubble with *From Pixel 8*
under it, and the model reads it with the rest of the conversation. A side
chat pulled from the relay is a chat on the device at once, with its title and
time, and continues there under the same conversation id. The person's message
goes up the moment it is sent (the other devices see it in real time, before
the reply) and the assistant's final text when the turn ends; signing in or
turning the switch on sends the device's whole eligible history, oldest first,
200 messages a request. The muse's name is part of the account's profile: a
rename on any device, including the first conversation's naming, reaches the
others on the next pull.

**Side chats** (C9, relay 0.20). With conversation sync on, version 1.0.12
includes side chats by default (`scope=all`). *Settings → Data controls → Also
sync side chats* applies to this device. The relay has no account-wide switch
for side chats. Both devices must have the setting on. A saved off setting
survives upgrades and limits this device to the main chat (`scope=main`).
When the scope expands, the first pull requests recent messages from zero
and the client catches up from the saved cursor. If the first request fails,
the device retries after a restart. When you turn it back on, the device also checks for
deletions since it last synced side chats.

Two kinds of chat never
travel, switch or no switch: a chat the desktop runs for another device's task
(*From Pixel 8*, that device's conversation) and a chat the desktop's rooms run
for themselves, the feed's daily batch among them (*Feed · <date>*, archived
when it is done) — those are the agent's workbench, not conversations of the
person's, and through 1.0.9 the batches did reach the phones as side chats
once a day ([#713](https://github.com/nano-muse/nanoMuse/issues/713)).

A new device starts with the most recent 300 messages in the selected scope.
If side chats fill that page and older messages exist, it also requests the
latest 300 messages from the main chat. Older history stays on the relay.
After a disconnect, clients check for missed changes when the hub reconnects.
A reconnect also checks for changes to the profile and shared documents.
Clients that sync providers check their catalogues as well.

A message that reaches the web runtime during a reply appears in the chat right away. The model reads it after the current turn finishes.

While a device is answering, the others show *kwai is working…* under the last message:
a `working` note that goes through the relay's memory and the hub, is never
stored, and dies after ten minutes if the device never says it is done.

The relay imposes no per-account cap on synced conversations or messages by
default (`limits.conversations` and `limits.messages` are `null`), while
keeping a 16 384-byte per-message text limit (longer text is cut and marked
`truncated`). If an operator explicitly configures a positive limit, the oldest
conversations' messages are trimmed first (their titles stay) and new side
conversations past the cap are refused with `conversation_limit`. Turning the switch off on any device tells
the relay, which deletes everything stored and refuses the other devices with
`sync_off` until the switch is turned on again; their switches follow.
*Delete synced conversations* on the same page empties the store and leaves the
switch as it is. Nobody but the account's devices can read the store: the
operator's admin page shows counts only (accounts with it on and off, how many
conversations and messages, their size), never a text, never which account
(`GET /v1/admin/sync`). The pulls are triggered by the hub's `sync` frame
([hub.md](hub.md#frames)), at launch, when the hub socket reconnects or the
desktop window comes back to the front, and once a minute; on the desktop a
turn already received from another device stays above any prompt sent on this
computer after it arrived, even if the two devices' clocks disagree.

**Titles the server makes (relay 0.40).** The runtime names a side chat nobody
has named, after its first exchange ([app.md](app.md#what-is-on-the-screen)). It pushes
the title with `title_auto: true` and `instead_of`, the name the chat had when it
looked. The relay takes it only while the chat is still called that or has no
title, and keeps the mark; a person's own name then replaces it whatever the
clocks say, also one given on a device that was offline. A device that pulls a
row with `title_auto` keeps a name given there that has not gone up yet. An older
app shows the title like any other; an older relay drops both fields and treats
the title as a rename.

The API, all under the account's key (401 without one; 409 `sync_off` while the
switch is off, for reads as well as writes):

```
GET    /v1/sync/state                   → {enabled, cursor, counts{conversations, messages}, limits{messages, text_bytes, conversations}, working[]}
PUT    /v1/sync/state   {enabled}       → the same; false deletes everything stored, the counter keeps counting
GET    /v1/sync/changes ?since=0&limit=500&scope=all|main&tail=K   → {cursor, more, conversations[], messages[], feedback[], recordings[], skipped?}
POST   /v1/sync/changes {device, conversations[], messages[]}   → {cursor, accepted, rejected[{cid | mid, reason, cid_main?}]}
POST   /v1/sync/feedback {device, feedback[{mid, vote, reason?, at?}]}   → {cursor, accepted, rejected[{mid, reason}]}   the thumbs on replies (0.36)
POST   /v1/sync/recordings {device, recordings[{mid?, sha256?}]}   → {cursor, accepted}   recordings of voice messages deleted, their words stay (0.39)
POST   /v1/sync/working {cid, working, device?, state?, detail?}   → 204; the hub tells the other devices (0.31: state and step ride along)   404 no_conversation
DELETE /v1/sync/changes                 → the state, counts at zero     everything stored, switch unchanged
DELETE /v1/sync/conversations/{cid}     → {cursor, deleted: true}      a tombstone the other devices apply; 404 no_conversation
```

`scope` (relay 0.20) is `all` unless said; `main` returns only the main
conversation and its messages, and an account with no main yet gets an empty
page whose `cursor` is the account's counter. `tail=K` (K ≤ 500, honoured with
`since=0` only) returns the newest K messages in `seq` order, the conversations
they belong to, `cursor` at the account's counter, `more: false` and `skipped`
(how many older messages were left out). From relay 0.25 the tail page also
carries the account's main conversation's row whenever it exists, even with no
message of its own among the K, so a fresh device adopts `cid_main` from its
first pull instead of minting a second main and learning the id from a
`main_exists` refusal (a 1.0.3 client reads the extra row as any conversation
row and behaves the same). Any other `scope` is 400 `bad_scope`.
`POST /v1/sync/working` says the device named in `device` (or in
`X-Nanomuse-Device`) is answering in `cid` (`working: true`) or has finished
(`false`); the relay keeps the live ones in memory for ten minutes (never in
the database, so a restart forgets them), lists them under `working` in the
state (`[{cid, from, device_name, working, at}]`) and sends a `working` frame
to the account's other sockets ([hub.md](hub.md#frames)). Since 0.31 a
`working: true` may also say `state` (`working` | `waiting`) and `detail` —
the run's current step in the model's own words, capped at 160 characters —
and the frame and the state's `working` rows carry both, so the other devices
see the run move between its start and its end. Request bodies over
`MAX_REQUEST_BYTES` (16 MiB by default since 0.20) are 413 `too_large` with
*Request body is N MB; this relay accepts up to M MB*.

A retry keeps the original `mid`, including when the relay accepted the message but
its response was lost. The desktop derives new message IDs from the device, local
session and local line ID; existing persisted message IDs remain recognized. The
accepted ID format and other clients' UUIDs are unchanged. The desktop saves its
conversation mapping before upload, so a lost response followed by a restart also
keeps the same conversation ID.

A conversation is `{cid, kind: main | side, title, device, device_name,
created_at, updated_at, deleted, seq, title_auto?}` and a message `{mid, cid, seq, device,
device_name, role: user | assistant, text, truncated, attachments[{name, mime,
size, sha256?, title?}], created_at, deleted, stays_here?, pictures?, reply_to?, ask?}` (`sha256` names the file at `/v1/blobs`;
`title`, relay 0.43, is what a document Puck made calls itself, at most 100 characters;
`stays_here: true`, relay 0.37, marks a message of a conversation that used a tool with
[`only_when_asked`](configuration.md#only-when-asked): the device that pulls it shows it and
neither learns from it nor posts it by itself; an older relay drops the field); `cid` and `mid` are opaque IDs the device makes (4–64
characters of `a-z 0-9 . _ : -`, folded to lower case), times are Unix seconds.
Every accepted change takes the account's next `seq`; a device keeps the
highest `cursor` it has pulled and asks for `since=` that. A push is idempotent
(a known `mid` is left alone unless the new row is a tombstone, a known `cid`
takes the newer title; a time more than a week past the relay's clock, or
before the conversation began, is read as the conversation's `created_at`,
relay 0.25, where earlier relays measured the week from `created_at` and so
dropped every rename of a chat older than a week; a header without a title takes
none away, relay 0.40) and at most 200 messages or
conversations long (413 `too_many_messages`). A page lists its conversations and messages in `seq`
order, and the relay adds the conversation of every message in the page even
when that conversation's own `seq` lies ahead (a rename moves it), so a client
applies the page's conversations first, then its messages, and is never handed
an orphan. Refusals name the row: `main_exists` with `cid_main` when a second
`main` is pushed (the device then re-sends under `cid_main`), `conversation_limit`
(relay 0.23, the account's side conversations are at their cap), `unknown_cid`,
`conversation_deleted`, `bad_cid`, `bad_mid`, `bad_kind`, `bad_role`. A
tombstone keeps its row for 30 days and is then swept. After an accepted push
or a deletion the hub tells the account's other devices with a `sync` frame
(`DELETE` from the console carries the deleting device in `X-Nanomuse-Device`
so it can skip its own echo).

<a id="pictures"></a>**Pictures that load by themselves (relay 0.41).** A reply and a Feed entry may carry
`pictures`, a list of whole addresses. An app loads what stands in the text as `![…](address)`
from another site by itself only when the address is in that list, and shows anything else as
its description with a button ([sentinel.md](sentinel.md#seen-addresses)). No list means no
address. It holds for a picture, for the first frame of a video and for a sound alike, because all three are
requested the same way. The address is compared as it is requested, in one
spelling: host in lower case, no fragment, escapes in capitals. `?auto_play=true` is part of it, so a sound the model made start by itself
was not seen in that form and waits. The list may also name addresses the text only links to.

Only the account's own runtime makes the list, from what the conversation has seen. The relay
takes `pictures` from `POST /v1/sync/changes` and `POST /v1/sync/feed` only when the key belongs
to the `device` named in the request and that device is a computer that offers `chat.send`
([hub.md](hub.md)). From any other device the row is kept and the field left out, without a
refusal. At most 50 addresses are kept, and only on `assistant` messages. The runtime itself does not
believe the field in another device's row either: it goes by what it has seen. An older relay
drops the field, and an older app does not know it.

<a id="replies"></a>**What a message answers (relay 0.42).** A message of the person's may carry
`reply_to {kind: message | post, id, by?, title?, text?}`: the `mid` of an earlier message, or the
`id` of a Feed entry, with who wrote it (`puck` or `user`), its title and the first 300 characters
of its text as they were then. A device shows that above the message, also where it does not have
the original. The relay keeps the field on `user` messages only, drops anything else in it and
removes it with the message. An older relay drops the field; the message arrives without it.

<a id="ask"></a>**A question with answers to tap (relay 0.44).** An `assistant` message that is an
[open question](app.md#questions) carries `ask {text, options}`: the question without the list its
`text` ends with, and two to five answers of at most 120 characters, or none. The relay takes the field
from the account's own runtime only, as it does with [`pictures`](#pictures). A conversation has one
open question at most: a later message of the person's, or a later question, takes `ask` away from
the earlier ones, and so does the question's own deletion. The rows get no new `seq` for that. A device
that has the question already closes it by the same rule, and does not open it again when a message
is deleted afterwards. An older relay drops the field; the question arrives with the list in its text.

**The thumbs on replies (relay 0.36).** A thumb belongs to the reply, not to the
device it was set on. `POST /v1/sync/feedback` puts `up`, `down` or `""` (taken
back) on the assistant message `mid`, with one of the reason codes `wrong`,
`unhelpful`, `unsafe`, `slow`, `other` after a thumb down and `at`, when it was
set; the later one stands. At most 100 in one request (413 above that). A row is
refused with `bad_mid`, `unknown_mid` (the reply has not arrived yet),
`not_a_reply` or `bad_vote`. The change takes the account's next `seq`, the other
devices get a `sync` frame, and `GET /v1/sync/changes` hands it out as
`feedback[{mid, cid, vote, reason, at, seq}]` beside the messages, which stay as
they are; a client applies it after the page's messages. A device keeps a thumb
set without a network and sends it later, and tries again for an hour while the
relay does not know the reply. An older relay answers 404, and the thumb stays on
that device. The runtime learns interests from these thumbs ([app.md](app.md)).
The `turn.feedback` record ([client events](#client-events)) is sent as before and
is only a code for the relay's own counts.

**Voice messages (relay 0.39).** An attachment with `voice: true` and `seconds` is the
recording of a message whose `text` is what was recognised. The runtime that recognised it
pushes the message, also one that was recorded on a phone, and only once the words are there.
How long recordings stay is the account's setting on its server; when one is deleted,
`POST /v1/sync/recordings` names it by its message (`mid`), by its file (`sha256`) or both, at most
200 in one request. The attachment then says `gone: true` and has no `sha256`, the words stay, and the
relay removes the file unless another message has it. The change takes the account's next `seq` and
comes back in `changes` as `recordings[{mid, cid, seq}]`; the message itself does not come again, so an
older client keeps showing the recording and finds nothing when it is played. `DELETE
/v1/blobs/{sha256}` does the same for a file while conversation sync is off; a file that a message, a
turn or the profile names stays. An older relay answers 404 or 405, and the runtime tells it again
every hour.

If another device clears the synced copy while the Python runtime is offline,
the relay may answer `unknown_cid` for a new message in an existing chat.
The runtime retries once with the chat ID and the same message ID, without
restoring the cleared title. It
does not resend earlier messages or recreate a chat marked `conversation_deleted`.
If another device has already started a new main chat, only pending and new
messages go into it. Previously synced messages stay on this device.

## Allowance

The admin console's Usage dates, day picker and People sign-up chart follow the
relay's `DAY_OFFSET_H` calendar. Viewing them from a different browser timezone
does not shift a day's label or move its sign-ups into an adjacent day.

Puck charges nothing and runs no public relay. Whoever runs a server pays for the
models it offers, so the operator can set a limit for each account, for its lifetime, not
by the day (relay 0.5). These are the defaults; the operator sets all of them:

| | Default |
|---|---|
| sign-up | open to anyone with an e-mail address, and with a mainland China mobile number where the operator set up SMS |
| limit | `ALLOWANCE_CNY`, 10 by default, counted in yuan at the list prices of the models: hosted chat, screen operation, picture and video generation draw on it; it does not reset. 0 means no limit. The amount is between the operator and the provider; people see only how much of the limit is used |
| when it is gone | bring your own key or a plan you already pay for: in mainland China, [Alibaba Cloud Bailian](own-key.md) first (one key covers chat, the hands, pictures and clips); elsewhere, [OpenRouter](https://openrouter.ai/keys) or OpenAI first (Bailian only signs up accounts from mainland China); a ChatGPT, Claude or Kimi plan signs in where the client has the flow; any OpenAI-compatible endpoint works; sign-in and your devices are unaffected |
| members | the people the operator lists have no limit and use the same hosted models |
| rate | 30 requests per minute |
| tokens | no ceiling; usage is metered and shown |

Chat and screen calls are metered using the provider's token usage. Text-to-image calls are priced per picture. Video uses the provider's reported running time and resolution, which can differ from the requested duration. Model entries in `/v1/models` carry the relay's rates, and `/v1/estimate` previews a media request. The account keeps its existing balance when the relay changes providers.

*Settings → Puck Server* shows how much of the limit is used, in percent, only
when there is a limit and the server offers models. At 80 % the app says so
once; when the limit is reached the relay refuses with `allowance_exhausted`
and the app shows the ways on: your own key or a plan you already pay for. The
operator can raise the limit. Which provider comes first
follows where you are (0.1.34: the relay's `region`, read from the number's
country code or from an offline copy of ip2region on its own disk; nothing is
sent anywhere): a mainland China account is pointed to Alibaba Cloud Bailian
(the provider form opens pre-filled, [guide](own-key.md)) and everyone else to
OpenRouter or OpenAI, since Bailian only signs up accounts from the mainland.

Since relay 0.21 the refusal and `/v1/me` carry the whole card as data, not
only two links (contract C11): `spend.guidance` (and `guidance` beside the
`allowance_exhausted` error) lists the region's providers in order with what
each one's key covers (`covers: chat | vision | image | video`, from the shared
catalogue [`nanomuse/llm/providers.json`](../nanomuse/llm/providers.json), of
which the relay ships its own copy), the plans a person may already pay for and
which clients can sign in with them (`plans`: ChatGPT everywhere, Claude and
Kimi on the phones, OpenRouter on the phones), the local servers (`local`), the
docs link and the honest line about the ChatGPT sign-in (`caveats.chatgpt`,
`caveats.chatgpt_zh`). The 0.17 `ways` rows are still sent, each now with the
provider's `name`, `name_zh`, `key_url`, `covers` and `auth`, so a 0.1.38
client draws the same two buttons it always did. The console at `/app` draws
the card from `guidance` and falls back to the two links on an older relay.
A provider whose vendor wants one stable id per conversation (the catalogue's
`session_header`, OpenCode Go) is listed apart, under `session_providers`, with
that header named: the phone apps of 1.0.1 and before read `providers` only and
do not send the id, so they never offer it; the apps that send it append the
list to `providers`.
The rules are the operator's
(`ALLOWANCE_CNY`, `SIGNUP_OPEN`, `ALLOWED_IDENTIFIERS`;
the first two adjustable while the relay runs, relay 0.15; see
[`cloud/README.md`](../cloud/README.md)).

Up to relay 0.37 people could invite others with a code and both got credit for
it. Since 0.38 no code is made or taken. An older app that sends one signs in as
if it had not, `GET /v1/me/invite` answers with an empty code, and the bonus
amounts in `/v1/config` and `/v1/me` are 0. Credit that was earned stays, and a
bonus still open from before is paid by the old rule: once the invited account
has made real requests (`INVITE_SETTLE_MIN_SPENT_UY`, 200 micro-yuan by default)
from another network address. A code never decided who may sign in. That is done
by `SIGNUP_OPEN=0` with `ALLOWED_IDENTIFIERS`, which stays.

Password sign-in reserves a network attempt before checking a password, so
concurrent guesses share the `LOGIN_FAIL_PER_IP_HOUR` limit. Successful checks
release their reservation; incorrect passwords remain counted for one hour.
This network limit is local to one relay process. Code sign-in remains available.

Gmail `+tag` and dot aliases, including `googlemail.com`, map to the same
account. Other providers' `+tag` addresses remain distinct. Accounts stored
under an untagged address by relay 0.26 must be accessed with that address;
a code for a tagged address does not prove ownership of it. Existing sessions
and account data are unchanged. Disposable mail domains (`DEFAULT_SIGNUP_DOMAIN_BLOCK` plus
`SIGNUP_DOMAIN_BLOCK`) are refused, new accounts from a mail domain that is
not a well-known provider are limited per day (`SIGNUP_PER_DOMAIN_DAY`, 5 by
default; the refusal is `domain_limited`), and the health check raises two
alerts, an inviter whose code brought more than ten accounts in a day and an
inviter with twenty or more invitees of whom almost none ever made a request.
Each unfolded inviter in the *Invites* view, and the *Brought* card of its
account page, has one action that reclaims the invite credit (what was
already spent stays), and may disable the account and delete the invited
accounts that never made a request (`POST /v1/admin/invites/abuse`).
Every operator action on an account is on record: disabling or enabling it,
making or unmaking a member, a grant, a credit, a pool change, a settings change
and a deletion each write a line in the audit log of the Controls section (who,
from where, which account by the first eight characters of its id) and, where the
account keeps a timeline, a line on it too; a deletion is counted on the Stats
page. A disabled account that asks for a sign-in code gets the same `204` as anyone
and no message is sent: the request counts towards the usual limits, nothing goes
out, and the route says nothing about whether the number has an account or whether
it is off; the person is told `403 account_disabled` when they sign in with a code,
or with the right password (a wrong one is answered like any wrong password).


## Controls

In the admin console, a People table or a Usage day's top accounts expanded with
*More* keeps its visible rows when polling refreshes the data. If the list becomes
shorter, the expansion shrinks with it.

The operator can pause parts of the relay without a restart or a deploy
(relay 0.22, *Controls* on the admin console; `nanomuse-cloud admin controls
…` on the command line; see [`cloud/README.md`](../cloud/README.md#controls-022)).
Six switches, each on by default, each kept in the database so a restart
keeps it, each with a line in an audit log saying who flipped it, when and
why. What an app sees when one of the five pauses is off:

| switch | what the app gets while it is off |
|---|---|
| **Shared models** (`free_allowance`) | a limited account (no key of its own, not a member) asking a model gets **429 `allowance_exhausted`** with `paused: true` and `reason: "allowance_paused"`, the same shape as a spent pool, so every app shows its own-key card as it does today, with a message saying the operator has paused the models for now. Members, sign-in, devices and sync are unaffected |
| **Sign-ups** | a phone number or an e-mail address that has no account yet gets **403 `signup_closed`** from `POST /v1/auth/code` and from `/v1/auth/verify`, before any code is sent; `signup_open` in `/v1/config` turns false. Every existing account signs in and works as before |
| **Cloud service** | every API call answers **503 `service_paused`** with `paused: true`, except the health check, `/v1/config`, the admin console and `/v1/admin/*`; every hub socket is closed with `4003 hub_paused`. Nothing is deleted; a signed-in app keeps its key and signs back in when the switch returns |
| **Conversation sync** | `/v1/sync/*` pushes and pulls answer **503 `sync_paused`**; `GET /v1/sync/state` still answers and says `paused: true`. What is stored stays; each device keeps working on its own |
| **Device hub** | `WS /v1/hub` accepts and closes at once with **4003 `hub_paused`**, the open sockets are closed the same way, `GET /v1/devices` answers 503 `hub_paused`. Each device keeps working on its own |

The switches that are off are listed under `paused` in `/healthz`,
`/v1/config` (public, a minute's cache) and `/v1/me`, so a client can say why
before it tries. The apps handle the codes as any refusal: the phones and the
console show the relay's sentence; the `allowance_exhausted` shape is the one
they already draw a card for.

The sixth switch, **Puck clients only** (relay 0.28, on by default), works
the other way round: while it is on, the models answer the Puck apps, the
desktop app, the Python runtime and the web console in a browser, and any
other software calling `/v1/chat/completions` with a Puck key (a pool
worker, an SDK, a script, the unbranded upstream app) gets **403
`client_not_supported`** with the client's name under `client` and a sentence
saying to use a key of its own there. The relay reads the `User-Agent` for
this, so it stops honest programs, not impostors. Members are answered from
anything; sign-in, the account page, sync and the hub are not affected; a
refusal costs nothing and is a `client.refused` line on the account's
timeline. The apps never see this code: every one of them names itself, and
the runtime of 1.0.6 and earlier, whose model calls carried the OpenAI SDK's
own string, is recognised by that string (the runtime names itself from
1.0.7). Off, the relay answers any client with a valid key, as it did before
0.28.

Client-identification headers are self-reported and can be copied. This
filter does not prove application identity; account authentication, allowance
checks and request limits still apply.

**Thresholds.** A rule says *when the account count reaches N, do one
thing*: close sign-ups, pause the shared models, pause sync, or only notify. Rules
are checked when an account is created and once a minute; a rule fires once
(the count it fired at and the time are kept and shown), and *re-arm* or a
changed threshold lets it fire again. Every firing writes an audit line and a
line on the activity timeline; *notify* also sends an e-mail to the relay's
`ADMIN_EMAIL` through the SMTP settings (counts and the relay's address only,
nothing about any person). The state of the switches and the next threshold
are the first line of the admin dashboard.

## Running your own

Keep the existing SQLite layout when upgrading. Leave `CLOUD_RECORDS_DB` unset for a single database. Split installations need both `CLOUD_DB` and `CLOUD_RECORDS_DB` from the same snapshot. Back up the media and the original `CLOUD_SECRET` as well. The relay stops if the configured databases overlap or a paired file is missing.

If a hosted runtime starts with an empty vault, it can take its account key from `NANOMUSE_CLOUD_KEY`. A saved Cloud chat model on that relay uses the new key on its first request.
An account key already in the vault takes precedence over this environment variable. Own-key models and saved models pointing to another relay are left unchanged.

API and error counters are written through the relay's worker pool. The response awaits these writes, while the event loop remains available if a counter write waits for a database lock.

Anyone can run a relay (for a family, a class, a company) and point the app
at it. The server is a single Python process over SQLite; a VPS with Docker and
a domain name is enough:

```bash
cd cloud
cp .env.example .env    # domain, secrets, upstream key, how codes are sent
docker compose up -d    # Caddy fetches the TLS certificate
```

[`cloud/README.md`](../cloud/README.md) has the settings, the sender options
(SMTP for e-mail, Aliyun SMS for mainland phones), the admin endpoints for
topping up, and the test suite.

A relay for one person, or a few: `SIGNUP_OPEN=0` with
`ALLOWED_IDENTIFIERS=139…, me@example.com` lets only those numbers and
addresses sign in; everyone else gets `not_invited` before any code is sent.
The trial deployments ran this way. With sign-up open, the same list names
the members who have no daily cap; the admin page can add more.

For an app store's review, `REVIEW_ADDRESSES` and `REVIEW_CODE` give the
reviewer a way in: a code request for one of those e-mail addresses sends
nothing and answers as if it had, and the six-digit `REVIEW_CODE` signs in,
under the same code lifetime, attempt and rate limits as anyone's. The
account is an ordinary one; the admin page tags it *review* and leaves it out
of the sign-up counts. Both empty (the default) and nothing changes. The
details are in [`cloud/README.md`](../cloud/README.md#for-app-store-review).

The relay is also the meeting point for the account's devices: the **hub** at
`/v1/hub` and the web console at `/app`; see [hub.md](hub.md). `HUB_ENABLED`
turns it off, `HUB_FRAME_LIMIT` caps one frame (files and screenshots travel
inside frames, 16 MB by default).

The apps have no server built in and ask for the address of yours. On a phone it is
the first thing the start asks for ([android.md](android.md), [ios.md](ios.md)); the [desktop app](desktop.md) asks for the address of the server with
the web app and the web console is
whatever relay serves it at `/app`.

## Protocol

The app's calls, all JSON:

```
GET  /healthz                                                 → {ok, version, models[], paused[]}; no key
GET  /v1/config                                               → {version, signup_open, paused[], allowance_cny, allowance_usd, invite_bonus_cny, invitee_bonus_cny, usd_cny, invite_url, own_key_docs, openrouter_url, privacy_url, repo_url, improve_default, code_ttl_s, password_min_len, sign_in}; no key, a minute's cache
POST /v1/auth/code          {identifier}                      → 204 (a disabled account gets the same 204 and nothing is sent); 400 bad_identifier | phone_region | channel_unsupported, 403 not_invited | signup_closed, 429 code_too_often | domain_limited, 502 send_failed
POST /v1/auth/verify        {identifier, code, device, device_id?, device_kind?} → {api_key, base_url, account, tokens, models, created, region}; the optional identity binds the key to that Hub device (hub.md); 400 code_wrong | code_expired | bad_device, 403 account_disabled
POST /v1/auth/login         {identifier, password, device, device_id?, device_kind?} → the same; 401 bad_credentials, 429 locked, 400 bad_device
POST /v1/auth/password      Bearer  {password, current?}      → 204; "" with current removes it; 400 password_short | password_long | password_weak | password_wrong | password_required
POST /v1/auth/session-key   Bearer  {device?, ttl_s?}         → {api_key, expires_at}; a key that lapses on its own (90 days at most), issued with a computer Hub reservation that its runtime may replace once with a free id; 403 session_from_session
GET  /v1/me                 Bearer                            → {region: cn | intl | unknown, account{…, has_password, sessions, signed_in_via}, usage{today, total by kind / model}, tokens, spend{…, ways, guidance}, invite, contribute, models, defaults, base_url, clips, recent, nudges, paused[]}
GET  /v1/me/invite          Bearer                            → for older apps: no code, no address, every count and bonus 0
GET  /v1/estimate           Bearer  ?images=5&clips=4&image_model=&video_model=&size=  → {cny, usd, parts[{kind, model, count, seconds?, cny}], left_cny, grant_cny, unlimited, affordable}; nothing charged
POST /v1/me/contribute      Bearer  {on}                      → {on: false, samples, …}; for older apps, always off
DELETE /v1/me/samples       Bearer                            → {deleted, turns, files}; the record, and what an older version kept
GET  /v1/nudges                                               → for older apps that ask when to ask for a star: never; no key, cached an hour
GET  /v1/me/profile         Bearer  ?face=false               → {rev, device, name, avatar, …, face?, connectors: [{id, label, url, auth, device, device_id, enabled, at}]}
PUT  /v1/me/profile         Bearer  {device, name?, avatar?, …, face?, connectors?}  → {rev, device}; a field that is absent keeps what is stored (relay 0.25); a device's connectors replace only its own; 400 no_secrets_in_profile, too_many_connectors
DELETE /v1/me/profile       Bearer                            → 204
GET  /v1/me/docs            Bearer  ?since_rev=0&meta=false   → {rev, docs: [{name, rev, content?, sha256, updated_at, device}]}
PUT  /v1/me/docs/{name}     Bearer  {content, base_rev?, device?} → {name, rev, sha256, updated_at, device, changed}; 400 bad_doc_name, no_secrets_in_docs; 409 doc_conflict (with current); 413 too_large
DELETE /v1/me/docs          Bearer                            → {deleted}; deletes all synced documents
GET  /v1/me/push            Bearer                             → {available, settled, look, phones: [{device, preview, updated_at, end}]}; `settled: true`: `send` can take a notification back; `look: true` (0.44): it can have a phone look for a question
PUT  /v1/me/push/phone      Bearer  {token, environment, preview, device, forms?} → the same; an iPhone's APNs token; `forms` are the forms of a question it has buttons for, `ask` and `open` ([below](#answering-on-the-notification)), and `look` for an app that knows the [silent push](#silent-push) of that name
POST /v1/me/push/phone/remove  Bearer  {token}                 → the same
POST /v1/me/push/send       Bearer  {title, body, kind, tag, url, badge, id?, form?, until?} → {sent, phones, error?}; kind: approval, question, background, test; or {kind: "settled", ids, badge?} when questions were answered or ran out; or {kind: "look"}, [silent](#silent-push)
POST /v1/push/wake          -       {token, environment, kind} → {sent}; only with PUSH_GATEWAY_OPEN=1: another relay wakes a phone, without any text
POST /v1/push/look          -       {token, environment} → {sent}; 0.44, the same for a silent `look`; an address of its own, because an older relay would show a notification for it
GET  /v1/me/connectors      Bearer  ?kind=phone (iPhone apps before 1.2.0) → {connectors: [{name, note?, label?, url, headers?, shared?, device?}], can_share, share_new}; the MCP servers this device connects to: those a self-hosted relay's operator set up in the CLOUD_CONNECTORS file, by account and device kind, and those the person shared from any device (`shared`). For the same name or address the operator's comes, so a device keeps its own key
PUT  /v1/me/connectors/{name}  Bearer  {url, headers?, label?, note?} → {ok}; shares one HTTP server with every device of the account, encrypted at rest like provider keys; 400 bad_name, bad_url, url_userinfo, local_url, bad_headers; 409 connector_limit (32)
DELETE /v1/me/connectors/{name}  Bearer                      → {deleted}; the devices that got it from here drop it. Either change sends the Hub frame `{"type": "connectors", "device"}` to the other devices
DELETE /v1/me/docs/{name}   Bearer                            → {deleted}
GET  /v1/me/models/roles    Bearer                            → which model answers the chat and which the background work; only with `CLOUD_MODEL_ROLES=1` and a runtime's `/models/v1` as `UPSTREAM_BASE`
PUT  /v1/me/models/roles    Bearer  {role, source, model}     → the same view; `role` is `chat` or `background`, an empty `source` goes back to the stand-in
GET  /v1/me/models/page     Bearer  ?speech=1&standin=1&call=1 → the page *Models*: every provider and every task of the runtime; same conditions as the model roles. The three flags say which newer tasks the app has words for, `call` (relay 0.41) the model for calls ([models.md](models.md#for-developers))
POST /v1/me/models/page     Bearer  {op, ...}                 → one change and the page afterwards, with `error {code, detail}` when it was refused ([models.md](models.md#for-developers)); a key in it goes to the runtime's vault and is not kept here
GET  /v1/me/plan             Bearer                            → the goals, routines and reminders the runtime keeps and carries out; same conditions as the model roles
POST /v1/me/plan             Bearer  {op, id?, ...}            → the plan after the change; `op` is `goal_new`, `goal_change`, `goal_delete`, `goal_run` or the same with `routine_`, or one of the rooms' changes below; 400 bad change, 410 `gone`: the entry is gone or already answered; for `approval_decide` with `reason`, `approved` and `on` ([below](#answering-on-the-notification))
GET  /v1/me/avatar           Bearer                            → {available, image_model, video_model, worn, current}; the runtime's [avatar studio](avatar.md#on-the-iphone) and the drawing under way (relay 0.40); 404 `too_old`: the server behind this relay needs an update
POST /v1/me/avatar           Bearer  {op, ...}                 → one step and the studio afterwards, with `error` when it was refused (`no_model`, `no_video`, `no_face`, `busy`, `over`); `op` is `begin`, `start`, `fill`, `choose`, `cancel`, `moods` or `clips`
GET  /v1/me/avatar/{session}/{index}  Bearer                   → one of the pictures to choose from, passed through and not kept here; 410 for one that is gone
GET  /v1/me/watches          Bearer                            → {enabled, revision, watches: [{id, kind, target, label, status, origin, last_checked, unavailable}]}; the public sources the runtime follows (relay 0.40); 404 `too_old` with an older server
POST /v1/me/watches          Bearer  {op, ...}                 → one change and the list afterwards; `op` is `edit` (with the `revision` that was seen; `error` says why it was refused) or `take_over` with `watches`, the list a phone kept itself, answered by `results`: `taken`, `known`, `full` or `invalid` for each
GET  /v1/me/rooms            Bearer                            → {stamp, tasks{waiting[], running[], planned[], done[]}, ideas{source, busy, ideas[], answered[]}, triggers{items[], available}, posts[], feed, firstrun, vault_waits?}; what the runtime works on, proposes and keeps, the same on every device
GET  /v1/me/files            Bearer                            → {files: [{path, name, size, modified, kind, starred, thread, thread_title, chat}]}; what the runtime made, and what is starred; never the browser's profile
GET  /v1/me/files/{path}     Bearer                            → the file's bytes; 410 for one that is gone, hidden or in the browser's profile
GET  /v1/me/providers       Bearer  ?since_rev=0              → {enabled, rev, count, keeps_keys, providers: [{id, rev, updated_at, device, deleted, provider?, label?, protocol?, base_url?, append_v1?, api_key?, models?, custom_models?, capabilities?, custom_user_agent?, azure_mode?, enabled?}]}
PUT  /v1/me/providers/state Bearer  {enabled, device?}        → {enabled, rev, count}; false deletes every stored provider entry immediately
PUT  /v1/me/providers/{id}  Bearer  {provider, label, protocol, base_url, api_key, ...} → {id, rev, updated_at, device, deleted, changed}; AES-256-GCM at rest; 400 local_url, url_userinfo, bad_api_key; 409 providers_sync_off, provider_limit
DELETE /v1/me/providers     Bearer                            → {deleted, enabled, rev, count}; wipes all synced providers while keeping the switch unchanged
DELETE /v1/me/providers/{id} Bearer                           → {id, rev, updated_at, device, deleted, changed}; tombstones one provider across devices
GET  /v1/me/sessions        Bearer                            → {sessions: [{prefix, device, via, created_at, last_used_at, expires_at, current}]}
DELETE /v1/me/sessions/{prefix}  Bearer                       → 204; 404 no_session
GET  /v1/me/events          Bearer  ?limit=50                 → {events: [{ts, kind, detail}]}
POST /v1/auth/sign-out      Bearer                            → 204
POST /v1/auth/sign-out-all  Bearer  {all?}                    → {signed_out}
POST /v1/auth/delete        Bearer                            → 204
GET  /v1/devices            Bearer                            → {devices: [{id, name, kind, os, version, actions[], online, last_seen, controllable, ip}]}; 503 hub_paused
DELETE /v1/devices/{id}     Bearer                            → 204; 409 device_online
```

The rooms' changes go to `POST /v1/me/plan` as well, so a device has one way to change anything:
`approval_decide {id, approved, reason?, device?, via?, seen?}` (yes or no; `by_hand: true` in that row says that a yes may take a [confirmation](sentinel.md#by-hand), with `amount` where a sum could be read; `covers` of the row in `tasks.waiting` says what a
yes holds for, `task` or `once`, `whole` has a mail with every word, and `timeout` how many seconds the card waits),
`safety_level_set {level}` (`cautious`, `balanced` or `independent`: how often Puck asks, on every device,
[sentinel.md](sentinel.md#levels); the plan carries the level as `safety_level`, and an older runtime leaves it out),
`notify_mail_text_set {on}` (whether a question about a mail shows on a phone how its text begins; the plan
carries it as `notify_mail_text`, false until somebody turns it on),
`voice_keep_set {days}` (how long recordings of voice messages stay: 0, 7, 30, 365 or -1 for always; the plan
carries `voice {listen, speak, keep_days, kept, would_go}`, where `would_go` says how many each choice deletes at once),
`proposal_decide {id, approved}`, `task_stop {thread, at?}` (`at` as the row in `tasks.running` has it: only that run ends, and a 410 with
`reason: "over"` says that it is over already; without it, what runs in the chat is stopped and what waits there is dropped),
`idea_accept {id, idea?, language?}` (answers with `chat:<thread>`, `routine:<id>` or `goal:<id>`),
`idea_dismiss {id, idea?}`, `idea_refresh`, `trigger_new`, `trigger_change`, `trigger_delete`,
`trigger_run`,
`phone_key` and `phone_sealed {key, nonce, data}` (what the iPhone tells by itself, sealed for the runtime and answered by it alone, [hub.md](hub.md#events-of-the-iphone)),
`locks {phone, sign_in, chats}` (the ids of all conversations locked on this phone, sent again whenever that changes and when the
app comes to the front, so that the [search](app.md#searching-the-chats) leaves them out; `phone` is its id on the hub, `sign_in` the first
ten characters of its key, by which the runtime sees in `GET /v1/me/sessions` whether it is still signed in),
`file_star {path, on}`, `post_save {id?, title, body, area, ts, on}`, `feed_look` (look for
new finds now), `feed_wishes {text, before}` (what the Feed is about, at most 2000 characters; `before` is the
text the device showed, and a 400 says that it was changed meanwhile) and `proactivity_set {level}` (`off`, `low`, `default` or `high`),
`firstrun_start {lang}` (*Start* in the setup of a phone) and `firstrun_pick {name}` (a name for the agent was picked; 410 when none is
being chosen). `firstrun {phase, opening, chips}` in `/v1/me/rooms` says where the first conversation stands
([app.md](app.md)); an older runtime leaves it out, and the phone then shows no opening. `feed` in `/v1/me/rooms` is
the `discovery` of `GET /api/feed/posts` ([app.md](app.md#feed-discovery)) with that text as `wishes`; an older runtime leaves either out. A routine carries a short `title`
beside its `text`; `routine_new` and `routine_change` take one, and an empty one goes back to the
name from the text. A routine that runs when something happens is a `trigger`: its row in `/v1/me/rooms`
carries `title` (empty for a watch nobody named, which each client calls by its own word) and `status`
(`active` or `paused`), and `trigger_change` takes `text`, `match`, `title`, `lead_minutes` and `paused`. An answer
counts once: the second device gets 410 and shows that it has been answered. The synced `plan`
document carries `rooms {stamp, waiting}`; a device reads `/v1/me/rooms` again when the stamp changes,
and `waiting` is the number in the tab's name. With a password vault beside the runtime the rooms also hold
`vault_waits`, since when (Unix time) a request for a saved login is open, 0 when none is: it names neither the website
nor the reason, and moves the stamp, so that a device knows when to ask the vault ([hub.md](hub.md)).

`code_ttl_s` and `password_min_len` in `/v1/config` are the relay's `CODE_TTL_S`
and `PASSWORD_MIN_LEN`; the web console prints them in its sign-in and password
forms, so a relay that sets other figures is described rightly, and an older
relay without the two fields is read as ten minutes and eight characters.

**Model capacities.** Each model may disclose `context_length` (combined input and output)
and `max_output_tokens`, both positive integer token counts up to 2147483647. Operators
can set these fields on each entry in `CLOUD_MODELS`. Unknown capacities are omitted,
not guessed from a model's name or copied from its billing reference. The configured
menu uses the same representation in sign-in replies, `/v1/me`, the model list and
individual model lookups. Additional models discovered for eligible members retain
these fields when the upstream provider supplies them.

Before sending a chat request upstream, the relay caps an explicit `max_tokens` or
`max_completion_tokens` at the selected model's known output limit, after routing and
model defaults. This also applies when a screen-operation request switches from the
chat model to the screen model. Smaller budgets remain unchanged; an omitted budget
or an unknown model capacity does not acquire a new default.

Android uses these values when a model's capacity field is blank. A manual
model override wins; group context limits still apply. Refresh updates inherited values
without another sign-in and preserves manual overrides. An older relay without these
fields retains the client's existing fallback. Context capacity is not accumulated
usage: cached input still occupies context. If an upstream stream omits `usage`, the
relay estimates consumption for its ledger but does not label that estimate as measured
usage in the stream, so conversation statistics may differ from the account ledger.

Everything else is the OpenAI API: `GET /v1/models` (with `architecture`
modalities so the picture model is recognisable, and a `nanomuse` block per
model with its `kind`, prices, `for` (the lane(s) a chat model is for: `chat`
and / or `gui`) and `recommended_for`), `GET /v1/models/{id}?kind=chat` (a
member checks a typed id: `listed`, `priced_as`), `POST /v1/chat/completions`
with streaming, and `POST /v1/images/generations` for a single picture from text (`data[0].b64_json`).
`POST /v1/images/edits` returns `400 image_edit_unsupported` on the hosted model.

`POST /v1/videos/generations` accepts `model`, `prompt`, a portrait `avatar_url`, `reference_audio_url`, and an optional `shot_image`. The URLs must be HTTPS. With no dialogue, `duration` requests 4 to 16 seconds of silent performance. An accepted request returns `output.task_id`. Poll `GET /api/v1/tasks/{id}` with the same account until `output.task_status` is `SUCCEEDED`, then download `output.video_url`. Poll an existing task ID after a timeout. Older clients using the DashScope-shaped submit or upload calls with missing materials receive `400 wizshot_materials_required` and `error.open` for the input form. Self-hosters running the DashScope media proxy retain its original routes.

A provider error or an empty chat reply costs the account nothing. A reply interrupted after delivering text, reasoning or tool calls is charged for the work delivered.

Errors have the form `{"error": {"message", "type": "nanomuse_cloud", "code"}}`.
Relay 0.22 adds the codes of the
operator's [switches](#controls): `403 signup_closed`, `503 service_paused`,
`503 sync_paused`, `503 hub_paused` (and the hub's close code `4003
hub_paused`), and `allowance_exhausted` with `paused: true` when the shared
models are paused; `/healthz`, `/v1/config` and `/v1/me`
list the switches that are off under `paused`.

**Before the model says anything (relay 0.31).** A streamed chat turn may begin with
chunks that have no `choices`: `{"object": "chat.completion.chunk", "model", "created",
"choices": [], "nanomuse": {"phase", "waited_ms", "ahead"?}}`. While the request waits for
a slot in its provider queue, one comes every five seconds with
`phase: "queued"` and `ahead`, how many requests are in front of it; when its slot comes,
one with `phase: "working"`; a request that never waited gets none. While the provider
takes its time over the first bytes, a comment line (`: keepalive`) goes out every ten
seconds. An SSE parser skips comment lines by definition, and a chunk without choices is
the shape of the usage-only chunk every client already handles, so a client that knows
nothing of either sees the reply it always saw; the apps read the field and say how many
are ahead and how long the turn has waited. Nothing of this is in a non-streamed turn,
and nothing of it is charged or recorded.

A key the relay does not know answers
`401 bad_key`; from 0.1.40, a key whose account was deleted answers
`401 account_deleted` instead, on every call that takes a key (`/v1/me`,
`/v1/models`, `/v1/chat/completions`, the sync and hub calls), for 90 days
after the deletion; the relay keeps the hashes of a deleted account's keys that
long, and nothing else. A client that does not know the code sees the same
`401` as before; a client that does (the phones) removes the account's local
data on `account_deleted` and keeps it aside on anything else
([sync.md](sync.md)). The full table of codes is in
[`cloud/README.md`](../cloud/README.md).

Devices: `GET /v1/devices` lists the account's devices (online or last seen),
`DELETE /v1/devices/{id}` forgets an offline one, and `WS /v1/hub` is the hub
itself; the frames are in [hub.md](hub.md). Conversations: `/v1/sync/state`,
`/v1/sync/changes` and `/v1/sync/conversations/{cid}`; see the section
[Conversation sync](#conversation-sync) above.


#### Answering on the notification

The runtime sends a question with its `id`, the end of its waiting as `until` (seconds since 1970, also
Apple's expiry) and a `form`:

- `ask`: *No* and *Yes*, the category `puck.ask`. Only when the tool stated everything a yes agrees to,
  nothing but a mail's text is left out and the rest fits (title 120 characters, text 250, 4096 bytes in all), and never for buying or
  deleting for good.
- `open`: *No*, the category `puck.open`; a tap opens the question.

Title and text are a question in everyday words, in German or English. They hold no tool names and no
arguments; for a mail they hold recipients, sender, subject and
attachments, and the beginning of its text only while `notify_mail_text` is on. `mark` (64 hex digits)
stands for the whole step, also for what the words leave out; it goes along with `ask` only.

The relay turns `ask` into `open` for a phone without the preview and whenever it would have to cut,
and sends no category and no id to a phone that registered no `forms`, or through `PUSH_GATEWAY`. The
notification carries `puck: {kind, url, id, mark?}`.

The phone answers with `approval_decide {id, approved, device, via: "notification", seen}`. `seen` is
the SHA-256 (hex) of id, title and text of the notification it shows, and of `mark` when it has one,
joined by line feeds. With this
`via` a yes counts only when `seen` fits the question that is waiting; a no always counts. An answer
that does not count gets 410 `gone` with a `reason`:

- `answered`, with `approved` (what it was) and `on` (the device, `web` for the web app, or empty). The
  same answer again from the same `device` gets 200: the first reply may have been lost.
- `expired`: nobody waits for it any more, also after a restart of the runtime.
- `changed`: the notification showed something else. The question goes on waiting.
- `app`: this one can be allowed only in the app. The question goes on waiting.

When a question ends, `settled` reaches the phones with `forms` as a silent push,
`puck: {kind: "settled", ids, badge?}`, and the app removes their notifications. Apple promises no
delivery for these, so nothing depends on it.

<a id="silent-push"></a>`look` (0.44) is the other silent push, `puck: {kind: "look"}` and nothing else: the
runtime has a question for the phone itself, which fetches it sealed
([hub.md](hub.md#questions-to-the-iphone)). Only phones with `look` among their `forms` get it. Apple
drops it after a minute.

## Official announcements

Android, iOS and desktop builds with announcement support read official notices from
`GET /v1/announcements` on their configured relay. No account key is sent. Notices appear
outside chat history, can be dismissed, and remain available in Settings → Announcements.
Clients check when entering the foreground, at most once every 15 minutes; a failed
request does not interrupt a conversation. Installing a build with this feature is
required once. Later content updates do not require an app update.

The Cloud console's **Announcements** page lets an operator preview English and Chinese
text, publish immediately or schedule a start, set an optional expiry, and withdraw a
notice by saving it as unpublished. Edits create a new revision. Dismissals are local to
the relay, account, notice ID and revision, so a changed notice can appear again.

The public response is `{announcements: [...], server_time: <Unix seconds>}`. Each notice
has `id`, positive `revision`, `published_at`, nullable `expires_at`, `title` and `body`
maps keyed by `en` and `zh`, and nullable `action: {url, label: {en, zh}}`. Only enabled,
currently active notices are returned, newest first. Text is plain text, never HTML;
actions use HTTPS URLs without embedded credentials and open only after a user tap.
There are at most 20 enabled notices, titles have at most 160 characters, bodies 4,000,
and action labels 80. The feed is not cached by HTTP intermediaries.

`GET /v1/admin/announcements` lists all notices. Authenticated operators use
`PUT /v1/admin/announcements/{id}` with the notice fields, `enabled` and
`expected_revision` (0 when creating). The server increments revisions atomically,
returns 409 for stale edits, and records changes in the operator audit log. IDs use
lowercase letters, digits, underscores and hyphens, at most 64 characters. The relay
stores at most 100 notices. Times are Unix seconds; expiry must follow publication.
Older clients keep working and simply do not request this endpoint.

Setting `allowance_cny` to 0 in the console removes the limit per account;
`signup_tokens=0` and `daily_cap_tokens=0` remove their respective token ceilings.
Request frequency, concurrent-request limits, account restrictions and service controls
continue to apply. The switch *Shared models* still pauses non-member accounts when
there is no limit.
