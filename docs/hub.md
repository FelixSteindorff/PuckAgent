# The hub: every device is a Muse

> Where this page names Puck Desktop, or the desktop as a place with settings or an agent of its own, it means the former desktop app, the last of which is 1.1.0. The [desktop app](desktop.md) of today shows the web app of your server, so what is said of the web app goes for it.

Coding runs may include `resume_conflict: {process, continuation}` when a Codex session
writer is occupied. This is an optional additive field in `coding.send` results and
the runs returned by `coding.watch` / `coding.runs`; the run ends as `failed` without
an automatic retry. A confirmed new conversation uses the existing gated `coding.send`
with an empty `session_id` and the returned continuation as `text`.

## Persistent device conversations

Signing out of `nanomuse serve` cancels an active device turn even if a progress update arrives at the same time. A network disconnect alone does not cancel the turn. After reconnecting, check its status before starting another one.

Android, desktop and iPhone can open independent conversations from **New chat**. The device list also offers this entry under **Devices** on Android and desktop, and under **Computers** in the iPhone chat drawer. Choose a destination by its stable device ID; its availability is shown separately. You can create a conversation while the device is offline or does not support persistent tasks, keep a draft there, and send only when it reconnects with `task.status`. It never falls back to local execution or automatically resends. Each entry remembers the device ID and its own conversation UUID. The destination uses its own model and tools. The initiator keeps the transcript locally, independently of side-chat sync.

On desktop, each device conversation keeps its own draft while you switch chats. Text edited while a send is waiting stays in the composer when the send returns. Drafts are saved in input order, and a send response clears only the draft that was sent. Android and iPhone also preserve a newer saved draft when an earlier send finishes.

A message beginning with a device mention uses a separate conversation for that turn. The entry shows the one-off destination. Use `@Device Name [device-id] message` when names are ambiguous. The next ordinary message still goes to the bound device.

A computer running `nanomuse serve` can receive these conversations when remote control is enabled. It records accepted turns in its data directory, scoped to the relay address, verified account and sending device. After a disconnect, the sending device can look up the same conversation and turn IDs. If the computer restarted during a turn, its status is `interrupted`; it does not execute that turn again. Reusing a turn ID with different text, language or first-turn intent returns `conflict`.

The runtime checks that its saved conversation history matches the last checkpoint before accepting a follow-up. A failed session save reports `failed` with `error: "storage"`; cleared, missing or stale history requires a new conversation. Normal local follow-ups update the same checkpoint. During acceptance and execution, local sends and clearing cannot replace the remote input, and deleting or stopping the chat cancels the pending turn. Clearing or deleting also removes cached reply text, retaining a terminal record without reply text to prevent replay. Acceptance and execution share the 15-minute task deadline. These checks do not undo external actions that already finished before a failure or interruption.

The first turn sends `task {text, conversation, turn_id, new_conversation: true, stream: true}`. Follow-ups use the same conversation and a fresh turn UUID with `new_conversation: false`. A missing remembered session reports `context_lost`; only a first turn can create a binding. Calls without `turn_id` retain legacy task behavior.

A definite call rejection before acceptance, such as `no_model` or `denied`, leaves a first conversation unbound. After correcting the setup, the caller may send a new turn with `new_conversation: true`. A returned turn result, including `failed`, or an uncertain delivery never grants permission to recreate the context.

The target saves the session binding and turn before executing and emits `event {stage: "accepted", turn_id}` after committing them. The authenticated account and caller device scope the binding. The initiator saves its turn before dispatch. A repeated turn returns its stored state without executing again. A distinct concurrent turn in the same conversation returns `busy`.

After a disconnect, send `task.status {conversation, turn_id}` as a new Hub call. Its `state` is `accepted`, `completed`, `failed`, `cancelled`, `interrupted` or `unknown`. Completed results carry `text`; failures carry `error` and may carry `message`. An accepted result can include an `events` snapshot of recent progress and pending approvals with their remaining timeout. The initiator replaces its snapshot and reconciles the final answer by turn ID.

A missing record means delivery is uncertain. An accepted turn without a terminal record after executor restart is interrupted and may already have had effects. Recovery never resends the turn. `stop {conversation, turn_id}` requests cancellation of the exact live turn. Its `stopped` field acknowledges the request, and the terminal state confirms the outcome. Once a stopped turn ends, it is retained as `cancelled`; late answer text cannot change it to `completed`. On Android, a persistent reply must follow the user message saved for that turn and precede the next user message. A busy or compacting session, a send that did not start, or an empty or errored result reports failure instead of reusing an older reply. Approval scopes follow the existing task rules. The relay forwards calls without storing the transcript or results.

Sign in to the same Puck Server account on a phone, a computer and a browser,
and they see each other. Each device runs its own Muse with its own hands (the
phone's apps and sandbox, the computer's shell and screen), and any of them can
ask any other for something, from any network. The web console has no hands of
its own; it is a front door to the rest.

```
phone ──┐                         ┌── computer (runtime or helper)
        ├──▶  Puck Server  ◀───┤
web  ───┘        /v1/hub          └── another phone / computer
```

Every device opens one outbound WebSocket to the relay and keeps it. Nothing
listens on the device, nothing needs a port forwarded or a shared Wi-Fi; the
relay only routes frames between devices of one account and never looks inside
a task. This is the way to add a computer: run [`nanomuse serve`](app.md) on it and sign in with the same
account, or switch on the helper of the [desktop app](desktop.md#the-helper-steps-on-this-computer).
It is the only way in: the stand-alone host script that paired over the local
network (0.1.13–0.1.23) is gone, so a computer that is missing from the phone's
list has, nearly always, signed in with another account; *Settings → Computers*
on the phone shows which account the phone uses.

When a device reconnects, the relay queues `welcome` before any calls on the new
socket, even while the previous socket is closing. With an older relay, the
desktop and Android clients hold early calls until that socket receives a matching
`welcome`. They discard them on disconnect. On iPhone, a disconnect clears online
indicators and cancels remote approvals. Replies to calls stay on the original
connection, including when you switch accounts. If the computer loses its own
connection, device chats keep their drafts and show that the other device's
status is unknown. Sending resumes when the computer reconnects.

Cleanup from an earlier connection cannot remove the replacement from the
online device list. Deleting or disabling an account takes
effect before its live sockets close, so they cannot reconnect during cleanup.
If reconnect setup is cancelled while the old socket closes, the interrupted
connection is removed without disturbing a newer replacement.
Frames arriving from a stopped or replaced socket are discarded, including late
calls and results; the current connection can continue normally.

## What you can say

On the phone, in any chat:

- "在我 Mac 上列一下下载文件夹": `nanomuse-pc ls ~/Downloads --on mac`
- "让电脑把项目编译一遍，把日志发给我": `nanomuse-pc task "…" --on desk`
- "电脑截个图给我看": `nanomuse-pc screen --on desk`

On the computer, in the web app (or `nanomuse chat` in a terminal):

- "on my Android phone, take a screenshot": `device_screen`
- "tell the Android phone's Puck to read me the last notification": `delegate` (an iPhone offers neither)
- "send the phone a notification: dinner's ready": `device_notify`

In the web console (`/app`): pick a device, type. The task runs on that
device's Puck; approvals show as cards in the page.

Two kinds of request travel over the hub:

- **Actions.** `info`, `shell`, `files`, `file.get`, `file.put`, `open`,
  `screen`, `notify`. Raw and immediate. A `shell` command is judged *on the
  caller* before it is sent, with the same ladder as a local command (the
  phone's ShellGuard, the desktop's `guard.py`): reads and builds go quietly,
  deleting / sending / paying / system commands wait for the approval card on
  the device that asked. An action the target does not announce is refused on the
  caller at once, without a card, with the tools that do work there.
- **Tasks.** `task {text, conversation?, language?, stream?}`: a whole job in words for the target device's own
  Muse, in a conversation of its own (`conversation` names it; the sender's id
  when absent). `language` (runtime 1.0.0, optional) is the BCP-47 tag of the
  asking device's screens; the target answers in it instead of guessing from
  the text. It may take minutes. When that Muse hits
  something that needs approval, it does not decide alone: the question travels
  back as an `event {stage:"approval"}` and the asking device shows its usual
  card (RiskGate on the phone, the terminal prompt on the desktop, a card in the
  web console). The answer goes back as `approve {approval_id, allow, reason?}`.
  A manual decline can include a reason of up to 400 characters for the target
  agent. Clients that do not use the field can still decide the approval.
  The asking device may end a task it started with `stop {call}` (the id of
  its `task` frame) or `stop {conversation}` (the conversation it named, or
  its own per-device one when it named none): the target cancels the run
  after the step in flight, answers `{stopped: true}`, and the `task` call
  itself then fails with `cancelled`. `{stopped: false}` means there was
  nothing of the caller's to stop; a device never stops another device's
  task. The runtime and the phone do this. A `task`
  for a conversation that is already running one fails at once with `busy`
  (the runtime): the caller waits for the first to answer, or stops it, and
  asks again. A task that has not answered within the hub's limit fails with
  `timeout`, one the target's Puck could not run with `failed`. A task that reached its
  conversation but never started (the step was refused before the model was asked) fails
  too, with `failed`, rather than answering with no words: the asking device shows that
  sentence and not an empty result. On Puck Desktop a chat of the conversation that
  was archived since the last delivery is brought back when a task arrives, as opening the
  chat and typing in it does.
  `stream: true` says the caller draws each `text` in place of the text since the last `tool`;
  Puck Desktop then also sends `text {text, interim, partial: true}` with the text of the
  message the model is writing, at most every 250 ms, and the finished message as before. A
  caller that does not ask gets each message once (Android's `nanomuse-pc task` lists every
  `text` as a step); the runtime ignores `stream` for now.

  The runtime and iPhone callers wait up to 15 minutes, matching the desktop and
  runtime task budget. A local deadline or a `timeout` from the relay makes the caller
  send `stop {call}` for the original task, with a separate 15-second cleanup limit.
  Runtime cancellation uses the same exact call id. Cleanup is best effort: a disconnected
  target may not receive it, so the caller keeps the original failure and does not claim
  the remote work stopped. The target's own deadline still applies. An explicit call id
  that is no longer running returns `{stopped: false}`; it must not select a later task
  in that conversation. The frame format is unchanged and older clients still work.

  While a task runs the target sends `event` frames whose `body.stage` tells
  the caller what to draw, so the run reads the same in the caller's chat as in
  the target's own: `tool {id, name, summary}` when a tool starts and
  `tool_result {id, name, ok, summary}` when it ends (same `id`), `approval
  {approval_id, preview, risk, reason, device, timeout, grant_target, covers}` and, once decided on
  either side, `approval_result {approval_id, status}`, `text {text, interim}`
  for what the Muse says along the way, `image` and `file` for things it made,
  `error`. The `result` frame carries the final answer. A caller draws a `text` in place of the
  text since the last `tool`, so a target may send the growing text of one message more than
  once and the caller shows it as it grows; a target that sends each message once is shown the same.
  `covers` says what a yes holds for: `task` (this task and this kind of step) or `once`; a
  target that leaves it out means the one step. The side that asks keeps the answer; the
  side that answers sends `allow` and remembers nothing.
  `grant_target` is the step's complete name, `{version:1, tool, resource, action}`, where
  `resource` is the complete Sentinel target or main argument and `action` is `sha256:` plus the
  digest of the tool and complete canonical arguments. Display-only fields such as `step` do not
  change the digest. An asking device files the reason given for a no under it. A sender that
  cannot recover complete canonical arguments omits it. A client before 1.1.0 may still offer
  lasting answers with it; those stay on that client.
  A `task`, `shell` or any other action one device calls on another may carry `task` in its
  arguments: an id that is the same for all calls of one task on the calling side. At the
  target a yes then holds for this device, this task and this action; dangerous commands and
  sending are asked about each time, and so is everything from a caller that sends no `task`.

- **Coding agents.** `coding.agents`, `coding.sessions`, `coding.session`,
  `coding.send`, `coding.stop`, `coding.runs`: the Cursor / Codex / Claude Code
  sessions on a computer, read from disk and steered through the agents' own
  CLIs by the runtime there. `coding.send {agent, text,
  session_id?, workspace?, wait}` streams the run back as `event` frames
  (`started`, `text`, `tool`, `done`, `error`, each with the run id so the
  caller can `coding.stop`) and answers with the finished run. Only a computer
  announces these actions: a runtime that has the module.
  [coding-agents.md](coding-agents.md). Coding subprotocol 2 adds read-only
  `coding.projects`, `coding.project.validate`, `coding.item`, `coding.diff`,
  and snapshot `coding.watch`; agents announce per-feature capabilities.
  `coding.session` and `coding.sessions` accept versioned cursors.
  `coding.send` accepts an idempotent `request_id` and adds `item` revisions
  alongside the existing event kinds. A gated send may report `authorization`
  before starting. With `wait: false`, the result acknowledges the owned run;
  callers follow its status using `coding.watch` with `run_id`, or `coding.runs`
  on older computers, instead of keeping the send call open.
  Details, limits and compatibility are
  in [the coding contract](coding-agents.md#structured-browsing-protocol-2).

Each device decides what it lets others do. On the phone, *Let other devices
operate this phone* (*Settings → Puck Server → Devices*) off makes the phone
answer `info` and nothing else; it still sees and drives the others. The
runtime's `info` then names the computer and its system only (no account
name, home or working directory, no shell) and lists `info` as the one
action.
With it on, a raw action that does something *to* the device (`shell`, `files`,
`file.get`, `file.put`, `open`, `screen`, `coding.send`, `coding.stop`) is first
agreed to by the person at that device: the usual approval card, yes or no, where a yes
holds for that task and that action. A device allowed without asking by an earlier version stays so
(`remote_control:<device id>` under Permissions) until it is taken back. Puck Desktop asks with the
same card by default; its *Remote control without asking* (*Settings → Devices*)
lets every device of the account run things there without the card. Nobody there, and the caller
hears `not_allowed` when the card expires. `info` and `notify` never ask; a
`task` runs under the device's own Sentinel, whose cards travel back to the
caller as before. A device may `approve` only cards of its own runs that were
sent to it, never the card asking whether it may run something; the one exception is a
computer's own card marked `any_device` ([below](#a-computer-s-own-cards-on-the-phone)), which
any device of the account may answer.

`info` of the Python runtime (1.1.0) also carries `release: {version, build, base, builds}`:
what it runs, the Puck it rests on, and the newest build made for each kind of device
(`server`, `linux`, `ios`). A device asks the account's server for it when it shows versions, since
an older app cannot know of its successor.

The Python runtime sends `notify` titles and messages as literal data to the operating system, including quotes, newlines and leading hyphens. It removes NUL characters and limits each field to 400 characters; an empty title uses `Puck`. The response still reports `shown: false` if the operating system cannot display the notification. This does not change notification permissions or the Hub frame format.

### A computer with a helper

The desktop app can offer a computer on which no Puck thinks: a helper that carries out single
steps ([desktop.md](desktop.md#the-helper-steps-on-this-computer), `nanomuse/helper/`).
It joins as a `computer` with a key the account's server fetched for it
(`POST /api/computer/key`, [app.md](app.md)) and announces `info`, `shell`, `files`, `file.get`,
`file.put`, `open`, `notify` and `level`. There is no `task`, so `delegate` refuses it and says
which tools to use instead.

- Only the server that fetched the key may call it; every other device hears `not_allowed`.
- `level {level}` tells it the safety level (`cautious`, `balanced`, `independent`), at each
  connection and after each change. It answers `{level, wanted}`: a freer level than its own waits
  as `wanted` until a person agrees. The action is what marks a device as a helper.
- `info` also carries `helper: true`, `level` and `wanted`.
- It judges each step itself. `forbidden` is a place that is closed at every level, `not_allowed`
  a no or no answer within 180 s, `busy` too many questions at once, `too_long` a command that
  cannot be shown whole. The caller waits up to 200 s longer for steps that may be asked about.
- `file.put` on a file that exists fails with `exists` without `force`; with it the old file is
  copied first, and the answer names the copy.
- Its questions go to the phones as [pushed cards](#a-computer-s-own-cards-on-the-phone) with
  `scopes: ["once"]`. It takes `approve` from phones only. The relay binds a key to one device
  and its kind, so the server's key, or one it fetches with it, cannot answer. A new sign-in as a
  phone can: [what that means](desktop.md#the-helper-steps-on-this-computer).

### The account's server

One runtime of the account can be its always-on server: the one with `[server] share_url` set, as
`server/install.sh` does. Only that one announces the `chat.` and `connector.` actions, so a phone tells it
from a computer that merely runs the runtime. The iPhone does not think for itself: a message
written there runs in the same synced chat on the server, and the phone shows what happens. A
`task` is something else, with a conversation of its own per device.

- `chat.send {chat {cid, kind, title}, mid, text, attachments[{name, mime, size, sha256}],
  language, attempt}` puts the message into that chat under the `mid` the phone gave it, saves it
  and answers at once: `{state, attempt}`. The files are on the relay already
  (`PUT /v1/blobs/{sha256}`). The same `mid` again never starts a second run; it answers what
  became of the first. Only a higher `attempt`, the person's own *Try again*, runs a message that
  ended once more. The same `mid` with other words is a `conflict`. `via: "internet"` is the
  person's *Allow this time*: a model on the internet may answer this one message in place of the
  one at home ([models.md](models.md#from-home-to-the-internet)).
- `chat.send` with `choice {id, n}` is a tapped answer to the
  [question that is open](app.md#questions): `id` is the question's `mid`, `n` counts from 0, and
  `text` is the answer's words. The error `answered` means that the question is not open any more;
  the message is not in the chat then, and the phone takes its bubble away. A server before 1.4.0
  does not know `choice` and runs the words as a message.
- `chat.reply` is `chat.send` with `reply_to {kind: message | post, id}`: the message answers an
  earlier message of the chat (its `mid`) or an entry of the Feed (its `id`). The server looks up
  the words itself and tells the model what is answered; a post is material and allows nothing.
  A post may come with `whole: true`, `title` and `text` (8,000 characters), which count only when
  the server does not have it: the iPhone keeps some of its posts to itself.
  It closes a question of Puck's that is open. It counts as the answer only when it refers to that
  question; otherwise the model is told of both. With a recording, the whole text of such a post stays in the server's list of
  recordings until the words are there or the recording is deleted; the chat and the relay keep
  280 characters. An older server answers
  `unknown_action`, so the words never run without what they refer to: the phone says so and keeps
  the message.
- `chat.watch {mid}` replays the run's steps and follows it, ten minutes per call; the phone
  calls again while the state is `accepted`. A run itself has no time limit of the hub's. The
  `event` frames carry an `id`, so a repeated one changes a card and adds none. Stages: `status`,
  `tool`, `tool_result`, `text {text, growing, pictures?}` (the whole text so far; empty takes a draft
  away; [`pictures`](cloud.md#pictures) comes with the finished text), `approval`, `approval_result`. A server before 1.4.0 also sends `question {text, pending}` and
  waits for the answer within the run; since then a question ends the run as its answer.
- `chat.status {mid}` answers `{state, attempt}`, where `state` is `unknown`, `accepted`,
  `completed` (with the answer's `mid`, `text`, `attachments` (each with the document's `title` where it has one) and `pictures`, and `stays_here: true` when it
  holds something very personal; `stood_in {model, instead}` when another model answered than the one
  that was asked, `ask {text, options, at}` when the answer is a question that is still open, with
  `at` in seconds by the server's clock), `failed` (with `error` and the sentence `text`; where that has names in it also
  `say`, the sentence with `{name}` in their place, and `names`; `home_only` means that only a model on the
  internet could answer and it was not asked), `cancelled` or
  `interrupted` (the server restarted). A phone that lost the connection asks this first.
- `chat.stop {mid, attempt}` is the stop button. It also counts for a message whose files the
  server is still fetching (`accepted` meanwhile) and for one that has not arrived yet: that
  attempt ends as `cancelled` without a run. `chat.seen {mid}` says the answer is on the screen; without
  it the server sends a notification four seconds after the answer.

**A voice message** is a `chat.send` without `text` and with one attachment that says
`voice: true` and `seconds`. The server answers at once and then turns it into words, which are
the message from there on. `no_recogniser` means that nothing is chosen for that
([models.md](models.md#speech)). `chat.watch` has the stage `heard {state, text, code}` for it, and
`chat.status` and the end of a watch carry the same as `heard`: `state` is `hearing`, `done`, `failed`,
`silent` or `stopped`. When there are no words the message ends as `failed` with the error
`voice_<code>`: `none`, `key`, `model`, `busy`, `timeout`, `unreachable`, `too_large`, `silent`, `gone`
or `other`. *Try again* is a higher `attempt`, as for every message. The server, not the phone,
puts the message on the relay, because it has the words.

- `voice.speak {text, part, language, voice?, speed?}` answers `{parts, audio, mime}`: piece number `part` (from 0)
  of the text as a WAV file in base64, and how many pieces there are. `voice` and `speed`
  try another choice than the saved one. Errors are `voice_<code>`.
- `voice.delete {mid}` deletes the recording of a message on every device. Its words stay.

**Calls.** With a voice service beside it ([self-hosting.md](self-hosting.md#calls)) the server also
announces the `call.` actions. The sound goes straight between the device and that service over
WebRTC; here go only the offer, the answer and what happens. It is the same call as the web app's.
Only the device that began a call acts on it; anybody else, and everybody after its end, gets `over`.

- `call.begin {chat {cid, kind, title}, sdp, language, private}` answers `{call, sdp}`. `private`
  says that headphones are connected. Errors: `listen` or `speak` (nothing is chosen for it),
  `service` (the voice service does not answer), `busy`. A new call ends the one before it.
- `call.watch {call}` first tells how the call stands and then what happens, ten minutes per call,
  as `event` frames with the stage `call` and a `state`: `on`, `listening`, `thinking`, `away` (the
  sound is gone), `ready {card, seen, about}` (a question was read out and takes a yes; `about` is its first line),
  `proof {card, about, yes}` (a question was read out that takes [Face ID, a passkey or the PIN](sentinel.md#by-hand)),
  `card_over {card, status}` with `approved`, `denied` or `expired`. A question gets `ready` or `proof`, never both.
  The device shows what confirms the step over the call, as for any card with `by_hand`. With `yes: true` the
  person has just said yes, so it is to come up if it is closed; that can be the first `proof` of a card. The word itself allows nothing.
  It ends with `{state: "on"}`, and the device asks again, or with `{state: "end", reason}`:
  `hung_up`, `lost`, `replaced`, `silence`, `listen`, `speak`, `gone` or `server`.
- `call.again {call, sdp}` answers `{sdp}`: a new way for the sound, within 30 seconds of losing it.
- `call.output {call, private, away, confirming}` says how it is on the device, always all of it; what is
  missing is `false`. `private`: headphones are connected. `away`: the app is not in front or the device is
  locked, so Puck says to unlock it. `confirming`: what confirms a step is open. Until it is closed, Puck
  begins nothing new and silence does not end the call. It holds only while such a question is open, and
  after a lost connection the device says it again. `call.end {call}` hangs up.
- `call.yes {call, card, seen}` answers `{ok}`. A step that takes more than a yes answers
  `{ok: false, error, message}`; the call goes on and the question waits in the app.
  `call.no {call, card}` answers `{ok}`.

A message sent while the chat is at work joins that run, or answers its question. Cards go back
with `approve`, and only the device that was shown a card may answer it. The question and the
answer also arrive by [conversation sync](cloud.md#conversation-sync) under the same `mid`s, so
every device has them once.

The same server takes the four `connector.` actions, so a service is connected from the phone and
belongs to the server, where it is used:

- `connector.list` answers the [catalogue](app.md) with what is connected (`added`), for reading
  only (`reading_only`) and in need of a new sign-in (`ended`), and which apps of one's own are entered (`registered`). An entry with
  `auth.provider` shares its app with the others of that provider.
- `connector.start {id, address?, key?, client_id?, client_secret?, access?, origin?}` answers
  `{connected}` or `{sign_in}`, the page to open. `origin` is a loopback address of the phone
  (`http://localhost:54546`); the vendor sends the browser back to a path below it.
- `connector.finish {url}` hands that address over. The server trades the code for the token and
  keeps it; the phone never has it. Only the device that started a sign-in can finish it.
- `connector.remove {id}` disconnects.

A failed sign-in answers with the code `sign_in_<why>`: `cancelled`, `expired`, `session`,
`address`, `credentials`, `permission`, `unavailable`, `refused`, `account`, `password`, `public`
or `other`. A service with a
key that could not be connected answers with `connect_<why>`: `unreachable`, `certificate`,
`key`, `missing` (something else answers there, or access is switched off), `trouble` or `tools`.

Five `source.` actions are for the page *Sources* ([what Puck uses](app.md#what-puck-uses)), since runtime 1.4.0:

- `source.list {}` answers `{groups[{id, reach, sources[{id, name, reach, own, resting?, reads?, exceptions?, kept?}]}], taken[], keep?}`, as `GET /api/sources` does. `reach` is `off`, `on_request` or `automatic`. `name` is that of a connected service; the apps have words for the other ids (`mail`, `calendar`, `contacts`, `phone.<part>`).
- `source.set {id, reach}` chooses for a source, or for a group with `group:<id>`; `reach: "group"` puts a source back to its group. It answers the new list, or `not_found`.
- `source.seen {}` says that the person has read what an update took over (`taken`).
- `source.keep {days}` and `source.forget {id}` are for what the iPhone told ([below](#events-of-the-iphone)): for how many days it stays, and deleting it. Both answer the new list.

A phone that does not find `source.list` among the server's actions says that the server is too old. A phone without these actions needs nothing: the server holds to the choices before it asks the phone.

#### Events of the iPhone

What the iPhone tells by itself goes another way than the hub, because its app is closed then and holds no connection: as a change to `POST /v1/me/plan`, since runtime 1.4.0. The relay hands such a body to the runtime unread and keeps nothing of it.

- `{op: "phone_key"}` answers `{key}`, the public key (P-256) this server has for this alone. It lies in `<data_dir>/phone.key`. The phone remembers it the first time. When the server has another one later, the phone sends nothing and asks the person.
- `{op: "phone_sealed", key, nonce, data}` is a message sealed for that key as for the [password vault](../tresor/README.md), with the label `puck-phone-1`: a new key pair for each message, ECDH, HKDF-SHA256, AES-256-GCM. It answers `{sealed: {nonce, data}}`, which opens only for the phone that asked. 400 when it was sealed for another key or came before.

Inside is `{call: "events", device, events[{id, source, at, text?, kind?, place?, lat?, lon?, motion?, ...}]}`, at most 50. `source` is `phone.shortcuts` with a `text` of at most 6000 characters, or `phone.location` with a `kind`: `arrive` and `leave` with the name of the `place`, `move` with `lat` and `lon`. Or `phone.health`: `night` and `workout` with `start`, `end` (seconds) and `minutes`, a night also with `resting` and `steps`, a workout with `name` and `km`, all but the first three optional; a later `night` within twelve hours takes the place of the first. `motion` is `walking`, `running`, `cycling`, `driving` or `still`; the server drops it unless `phone.movement` is on `automatic`. `at` is the time it happened in seconds. The answer is `{taken[], refused {id: why}, reach {source: level}}`. The phone deletes both from what waits; `refused` says `off` (the source is off), `on_request` (a place, a night or a workout, which only comes by itself on `automatic`) or `unknown` (older than eight days, or nothing this server knows). An `id` counts once, so an answer that got lost does no harm.

The relay sees that the phone sent something, when, and how long it is. It cannot read it. It could make up an event, as it could make up any change to the plan, which is one more reason why an event is a hint and never a yes. What Puck then writes into a chat or the Feed is synced like every other message, and the relay can read that ([what it keeps](cloud.md)).

`confirm.status {}` and `confirm.person {key, nonce, data}` belong to the [confirmation for buying and deleting for good](sentinel.md#by-hand): what is set up on this server, and a message sealed for it, answered sealed. The relay can read neither. A card that takes it carries `by_hand: true`, with `kind` and `amount` where known. An `approve` with `allow: true` for such a card answers `{ok: false, error: "confirm_needed", message}` and the card goes on waiting; `message` is a sentence an older app can show.

With a password vault beside it (`tresor/README.md`) the server also takes:

- `tresor.status`: `{available, missing, waiting, open, id, key}`, whether a request waits and the public key of the vault's guard.
- `tresor.person {key, nonce, data, pair?}` passes a message on that the device sealed for the guard and answers with `{nonce, data}`, sealed too. Neither the relay nor the server can read or make one. An error is the guard's own code, such as `wrong_code`, `no_code` or `unreachable`. The iPhone app approves this way ([tresor/IPHONE.md](../tresor/IPHONE.md)); that a request is open it learns from `vault_waits` in the rooms ([cloud.md](cloud.md)).

`phone.tool {area, args[], file? {name, data}}` is the other direction: the server asks the
iPhone for one thing of its own. The areas are `photos`, `location`, `movement`, `health`, `homekit`,
`calendar`, `reminders`, `weather`, `maps`, `clipboard`, `alarm`, `notification` and `device`.
The app runs that one command without its Linux system, behind the permissions given on the
phone, and answers `{ok, output, error?, files[{name, mime, data}]}` with the files in base64.
The agent's tool for it is `phone_data`; what is deleted there or operates the home asks first.
With Puck closed on the phone the tool says so instead of waiting, unless it can ask as below.

#### Questions to the iPhone

Where the person is (`location`, `movement`) never goes open past the relay, and neither does anything a closed phone is asked. The server cannot seal a question first, because it has no key of the phone. So the phone fetches it, since runtime and relay (0.44) of 1.4.0:

1. The server keeps the question and tells the phone to have a look: with `phone.look {}` over the hub while Puck is open there, else with a [silent push](cloud.md#silent-push) that says nothing but `look`.
2. The phone sends `{call: "questions", device_id}` sealed [as above](#events-of-the-iphone) and gets `{questions[{id, area, args}]}`, sealed for it alone.
3. It carries out each as `phone.tool` does and sends `{call: "answers", answers[{id, device, ok, output, error?}]}`, sealed, without files and with at most 20,000 bytes of output each. The answer `{taken}` says how many somebody still waited for.

A closed phone can be asked for `location` and `movement`, and for a look at `health`, `calendar`, `reminders` and `device`. The server waits 30 seconds. An iPhone that was just locked still counts as connected on the relay for more than a minute. So before such a look the server sends `phone.look` over the hub too, and when nobody says within six seconds that it was heard, it wakes the phone. iOS decides whether it delivers a silent push: not when the person closed Puck in the app switcher, when *Background App Refresh* (also in Low Power Mode) or Puck's notifications are off, or when there were too many. Without an answer the tool says so and names the last place the phone told of, with its time. Runs nobody asked for (routines, the Feed, goals) wake the phone at most twice an hour together; a question of the person's in the chat or on a call is always tried.

The relay sees that a question was fetched and answered, when, and how long both are. A relay changed for that could fetch the question in the phone's place and make up an answer, because the server cannot tell who sealed a message for it. It cannot read the phone's answer. An app or a server from before this asks for the location over the hub as before, where the relay can read it. So can it with the other areas while Puck is open: photos, health, HomeKit, calendar and reminders, clipboard and device then pass it unsealed.

### A computer's own cards on the phone

A scheduled task on Puck Desktop runs while nobody may be at the computer, so the cards of
its run also go to the account's phones. No call stands behind such a card, so it travels as a
push (relay 0.31, [below](#frames)); the computer sends it only when `welcome.server.features`
lists `event_push`, and the relay passes it only to devices whose `hello` announces
`approve.any` (the Android app and the iPhone app). That is the whole of it: a card of a
chat somebody is typing in on the computer or in the web console stays where it was asked (a
person is there), a card inside a task another device sent goes back to that device inside the
call ([above](#what-you-can-say)), and the Python runtime (`nanomuse serve`) pushes nothing yet — its
scheduled tasks' cards wait in the web app
([#704](https://github.com/nano-muse/nanoMuse/issues/704)):

```
→ event {to:"*", body:{stage:"approval", approval_id, preview, preview_zh, reason, app,
                      task:{id, title}, chat, scopes:["once", "schedule"?], timeout, device,
                      any_device:true}}
← call  {action:"approve", args:{approval_id, allow, scope?:"once" | "schedule"}}   (to the computer)
→ event {to:"*", body:{stage:"approval_result", approval_id, status, by?:{id, name}}}
```

`preview` and `preview_zh` say what the step does in English and in Chinese (the phone picks
by its language), `app` is the app the hands would act in, `task` and `chat` name the task and
the chat it lives in, `device` the computer, `timeout` is how many seconds the phone shows the
card (600). `scopes` lists what the card may offer besides *Deny*: `schedule` (*Always in this
task*) only for a hands step in a run of one task; that grant is kept on the computer, never on
the phone. `any_device` says any device of the account may answer: the computer takes `approve`
for this card from whichever device sends it first, where every other card is answered only by
the device that started the run. The first answer, on the computer or on any phone, decides;
the computer then pushes `approval_result` with `status` (`approved`, `denied`, or `cancelled`
when the run let the card go) and `by`, the device that answered, and the phones drop the card.
A phone where nobody answers in time only drops its own card and sends nothing, so the card on
the computer keeps waiting. A card that hits a payment word goes too: only phones announce
`approve.any`, and a phone answers behind its screen lock. Nothing runs on the phone, so the
card is shown with *Let other devices operate this phone* off as well. In the background
Android shows the card as a notification; iOS posts a notification while its hub connection is
still open.

### Proposed `proxy_fetch`: the phone uses the computer's connection

Not built yet; written down here so the three implementations agree before
anyone starts. The case: the phone's network does not reach `chatgpt.com` or a
provider's host (the card in [own-key.md](own-key.md#when-the-provider-cannot-be-reached)),
the person's computer does. The computer's runtime would relay the provider
call (only that) the way a proxy would, over the hub.

```
→ call   {id, to, action:"proxy_fetch",
          args:{method, url, headers:{…}, body?, stream?}}     body base64; stream: want SSE chunks as events
← event  {id, from, body:{stage:"headers", status, headers:{…}}}
← event  {id, from, body:{stage:"chunk", data}}                data base64; one per SSE chunk when stream is true
← result {id, ok:true, body:{status, headers:{…}, data?}}      data base64 when stream was false
← result {id, ok:false, error:"not_allowed" | "host_refused" | "too_large" | "upstream", message}
```

The rules that make it acceptable, each one a line of code on the serving
side:

- **Opt-in on the computer.** The desktop plugin announces `proxy_fetch` in its
  `hello` only while *Let my phone use this computer's connection for
  providers* is on (*Settings → Devices*); off, the action is `unknown_call`.
  Same trust as `device_shell`: the device's *Remote control* must be on, and
  the first call from a device raises the usual card.
- **Hosts, not the open internet.** The computer forwards only to hosts of the
  provider catalogue (`providers.json`), `chatgpt.com` and `auth.openai.com`,
  and to the custom base URLs of its own configured providers; anything else
  is `host_refused`. Never the relay, never a LAN address, never `file:`.
- **Headers pass, secrets do not stay.** The phone sends its own
  `Authorization` (the plan's token, its own key); the computer forwards it and
  logs the host, the status and the size, never a header or a body.
- **Bounded.** Request bodies over 8 MB and responses over `HUB_FRAME_LIMIT`
  per frame are `too_large`; a stream is cut at ten minutes; one call at a time
  per asking device.
- **The phone chooses.** The reach card offers *Use my computer's connection*
  only when a computer that announces `proxy_fetch` is online; the choice is
  kept per provider instance and shows on the instance as a line, so nobody
  forgets that their key travels through the computer.

Why it is a design and not code in this change: the hub frame itself is small,
but the serving side is a new trust surface on the computer (a forwarder that
carries the person's provider tokens) and the phone's two HTTP stacks would
each need a transport that turns a request into frames and frames back into a
response: three implementations and a fourth place that must agree on the
host list, which this round's budget did not cover honestly. The proxy setting
([own-key.md](own-key.md#when-the-provider-cannot-be-reached)) covers the
common case meanwhile: a proxy on the computer (Clash, a `ssh -D`) with the
phone pointed at it.

## Frames

JSON text frames over `WS /v1/hub`, `Authorization: Bearer nm_…` (browsers put
the key in `hello` instead).

```
→ hello    {device:{id,name,kind,os,version,actions[],llm?}}   kind: phone | computer | web
           version: `1.1.0+18`, version and build; the desktop app of before 1.2.0 put `dsh-nanomuse ` in front; no build before 1.1.0
           llm (relay 0.28, optional): {provider, model}, the ids the device runs its model under ("cloud",
           "openrouter", a model id); plain ids only, never a key or a URL; kept on the device row for the operator
← welcome  {device_id, devices:[…], server:{version,frame_limit,time,features?}}   features (relay 0.31): ["event_push"]
← devices  {devices:[{id,name,kind,os,version,actions[],online,last_seen,controllable,ip}]}

→ call     {id, to, action, args}
← call     {id, from:{id,name,kind}, action, args}          (delivered to the target)
→ event    {id, body}          ← event  {id, from, body}    progress, approvals, images
→ event    {to, body}          ← event  {from, body}        no id: a push to a device or "*" (relay 0.31, below)
→ result   {id, ok, body | error, message}                  ← result (to the caller)
← error    {code, message, id?}   device_offline · not_controllable · self_call · duplicate_call · unknown_call · timeout
                                  too_large · rate_limited · bad_frame · device_online · bad_key · bad_device

→ devices  {}        → rename {name}        → forget {device_id}        → ping  ← pong
← profile  {rev, device}       the account's name, look or connectors changed (PUT /v1/me/profile); fetch it
← sync     {what:"conversations", cursor, from}   another device pushed or deleted synced conversations, or set a thumb on a reply (relay 0.36); pull /v1/sync/changes
← working  {cid, from, device_name, working, at, state?, detail?}  another device started (true) or finished (false) a turn in that synced conversation; on a true, since relay 0.31, what it is doing (`state`: working | waiting; `detail`: the step, up to 160 characters)
```

Close codes: `4000` hello expected (no hello within 15 s, or a frame that is
not a hello first; a binary frame counts), `4001` bad key (reason `bad_key`
or `account_deleted`; `account_gone` when the account was deleted or disabled
under a live socket; from relay 0.25.0 also `bad_key`
under a live socket whose key was just revoked, by *Sign out everywhere*
from another device, a
session revoked on the account page or the device's own sign-out, so a lost
phone loses its line at once and the other devices see it offline), `4002`
bad device, `4003` replaced
by a newer connection of the same device id, or, with the reason
`hub_paused` (relay 0.22), the operator switched the hub or the whole service
off: a client waits and reconnects later instead of retrying at once
([cloud.md › Controls](cloud.md#controls)); `4008` too many frames (the
rate limit below was ignored) or, with the reason `too_many_connections`
(relay 0.30), too many sockets: one address opened more than 60 in a minute,
or the account already has 32 devices connected (a device taking its own
place again is not counted); and `4009` slow consumer (the relay had 512
frames or 32 MB queued for a socket that was not reading them; the client
reconnects with backoff like after any network close).

A key refused in the `Authorization` header is answered the same way as one
refused in `hello`: the handshake completes, an `error` frame carries the
code, then the close with `4001`. A client that sees `4001` or `4002` leaves
the backoff, shows the hub as refused and asks the person to sign in again (the
runtime still tries once a minute, so a key restored on the relay comes back
without a restart); any other close is the network and is retried with
backoff. A socket that stays open after the network went away (a laptop that
slept, a Wi-Fi that changed) hears no `pong`: the runtime's client uses the
protocol's own ping with a 20 s timeout, the desktop's drops the socket when
nothing at all arrived between two of its `ping` frames (about 50 s) and
reconnects the same way.

Since relay 0.31 an `event` may also be sent without an `id`: a push, not
progress on a call. A computer uses it for its own approval cards, which no
call stands behind, and for the word that one was answered. `to` is one
device id or `"*"`, every device of the account; either way the relay passes
the frame only to devices whose `hello` announced `approve.any`, never back to
the sender, so the sender keeps no list and an older app never sees one. Only
the stages `approval` and `approval_result` pass; any other is dropped and
logged. One device may push 30 a minute (over that, `rate_limited`), each
`body` 16 KB at most (over that, `too_large`). A relay that has this lists
`event_push` in `welcome.server.features`; a client sends a push only when it
sees that, so an older relay hears none.

Frames the relay does not know (`type` it has no handler for, a text frame
that is not a JSON object, a binary frame) are answered with
`error bad_frame` and the socket stays open, so a newer client talking to an
older relay loses one frame, not the connection. Frames over `frame_limit`
get `too_large`; more than 60 frames or 8 MB a second get `rate_limited`
(one warning a second, the extra frames dropped) and, if that goes on,
the close with `4008`. A send to a device never waits on that device: frames
queue per connection and are written in order as the socket drains; a socket
that stops reading is closed with `4009` once 512 frames or 32 MB are waiting,
so one stalled phone cannot hold the computer calling it. A `call` nobody
answers within 15 minutes fails with `timeout` to its caller (the relay checks
when a call or a `ping` arrives, so a caller that pings hears it within a
minute of the deadline); `forget` of a device that is connected right now is
refused with `device_online`.

Device ids are per installation (`phone-…`, `pc-…`); names are for people and
can be changed on the device. A `web` device is never a target and is not
remembered. Bodies for `file.get`, `file.put` and `screen` carry the bytes in
base64 (`data`) with `mime`; the desktop refuses files over 8 MB, the relay
refuses frames over `HUB_FRAME_LIMIT`.

The Python runtime's `files` action returns at most 2,000 directory entries. When more
readable entries exist, the result also includes `truncated: true` and `total`, the number
of names observed in the directory before per-entry reads. An entry that disappears or
cannot be read may be omitted. An exactly full listing is not marked truncated. These
fields are optional additions; clients must also accept responses without them.

From relay 0.27, a credential owns one Hub identity: its `device.id` and
`device.kind` are fixed when the credential is issued with `device_id` and
`device_kind` (`POST /v1/auth/verify` and `/login`), or else at the first
accepted `hello` of a credential that was issued without them. The same
credential may reconnect and replace its own older socket, but `bad_device`
rejects another id or kind. A fresh code or password sign-in that explicitly
names the same id replaces that installation's older credential. The older key
still opens the account but no longer speaks for the device. A revoked or
lapsed key releases its id.

For one compatibility release, an older client may omit both identity fields.
Its credential binds on its first accepted `hello`, but only to an unused id.
It cannot take an id already held by a credential that was bound when issued.
A session key (`/v1/auth/session-key`) is issued with a server-generated
`computer` reservation. The Puck Web gateway does not know the installation
id that its container runtime will create, so the runtime's first `computer`
hello atomically replaces the reservation with its id only when that id is
unused. The credential is then fixed to that callable computer identity. It
cannot claim an existing phone or computer. A session key issued before this
binding existed may use the same free-id path for one compatibility release,
but only as `computer`. No Hub id or kind environment variable is required.

The agent's name and look are the account's, not a device's: `GET` / `PUT
/v1/me/profile` on the relay keep them (the dragon, an emoji on a colour, or a
face drawn in the avatar studio with its five small stills), last writer wins,
and a `profile` frame tells the other devices to fetch the new `rev`. The
runtime does this in `nanomuse/hub/profile.py`, the phone in
`io.github.nanomuse.cloud.ProfileSync`; the device that wrote it skips its own
echo.

The same profile carries **which device connected what** (0.1.34): a
`connectors` list with, per entry, the connector's id and label, its address
when it has one, how it signs in (`oauth`, `key` or `open`), the device's name
and id, whether it is enabled, and when. A device writes only the entries it
holds; the relay keeps the other devices' entries, caps the list at 64 and
refuses any entry that carries a token, secret, key, authorization or password
field; credentials never leave the device that signed in. The other devices
list those entries under the connectors catalogue as *Connected on \<device\>;
sign in here to use it on your server*, and the usual local sign-in is the
action.

Since relay 0.29 the profile can also name the drawn face's **clips**: the
device that animated the face puts each clip up as a file (`PUT
/v1/blobs/{sha256}`, [cloud.md](cloud.md#the-record)) and writes `clips:
{mood: {sha256, mime, bytes}}`; the other devices, told by the same `profile`
frame, download the clips from `GET /v1/blobs/{sha256}` instead of rendering
their own. The clips go with the face: `clips: null`, another avatar or
`DELETE /v1/me/profile` clears them. The apps of 1.0.6 and earlier ignore the
field.

Since 0.1.36 the **conversations** travel too, by a different road: their text
goes to the relay's sync store over REST (`/v1/sync/*`, [cloud.md](cloud.md#conversation-sync)),
and the hub only carries the nudge. After a push that the relay accepted, or a
deletion, every *other* socket of the account gets `sync {what:"conversations",
cursor, from}` (`cursor` is the account's counter after the change, `from` the
device id that made it) and pulls what is new from its own cursor. A device that
sees its own id in `from` ignores the frame. Since 0.1.38 (relay 0.20) the hub
also carries **who is answering**: a device that starts or ends a turn in a
synced conversation posts `/v1/sync/working`, and the other sockets get
`working {cid, from, device_name, working, at}`; the apps show *kwai is
working…* under the last message until `working: false` arrives, the reply
itself lands, or ten minutes pass. Since relay 0.31 a `working: true` also says
what the run is doing: `state` is `working` or `waiting` (the run is parked on a
card for the person), and `detail` is the step's own words, at most 160
characters, so the line reads *kwai is working: opening the booking site* or
*kwai is waiting for you*. A device that posts without the two fields is shown
as plain working; a client that does not know them ignores them. The relay
keeps these in memory only. With conversation sync on, the main chat and side
chats sync by default. Each device can turn off *Also sync side chats*. Nothing else is synchronised:
keys, providers and settings stay where they were entered, and files and images
stay on the device that made them. How the apps use it is in
[every-device.md](every-device.md#the-same-conversations-everywhere).

## The code

How the devices' apps are shaped around these frames (the Devices page, a
side chat addressed to a device, approvals answered on either end, the
computer's own hands) is in [every-device.md](every-device.md).

- Relay: [`cloud/nanomuse_cloud/hub.py`](../cloud/nanomuse_cloud/hub.py):
  per-account registry, routing, `GET /v1/devices`, `DELETE /v1/devices/{id}`;
  the console under [`cloud/nanomuse_cloud/console/`](../cloud/nanomuse_cloud/console/).
- Android: `io.github.nanomuse.hub`: `HubClient` (OkHttp, reconnect),
  `Hub` (state, prefs, `call`/`find`), `HubActions` (what the phone does for
  others, including `task` through the headless chat runner, its `language`
  honoured), `HubService`
  (foreground, `remoteMessaging`). `nanomuse-pc` (`io.github.nanomuse.reach`)
  reaches the hub devices from the phone's sandbox shell.
- The desktop app: no client of its own; its helper (`nanomuse/helper/`) uses the runtime's. See [desktop.md](desktop.md#the-helper-steps-on-this-computer).
- iOS: [`NanoMuse/NanoMuseHub.swift`](../android/src/ios/NanoMuse/NanoMuseHub.swift):
  `info`, `open`, `notify`, `phone.tool`; `screen` is refused (`no_screen`), the shell and files
  actions and `task` with `not_supported`, since the phone does not think for itself
  ([above](#the-account-s-server)). Its own side of that is
  [`NanoMuseServerChat.swift`](../android/src/ios/NanoMuse/NanoMuseServerChat.swift) (sending once,
  following, asking after a disconnect),
  [`NanoMuseServerOutbox.swift`](../android/src/ios/NanoMuse/NanoMuseServerOutbox.swift) (what still
  waits), [`NanoMuseServerReply.swift`](../android/src/ios/NanoMuse/NanoMuseServerReply.swift) (the
  steps in the chat) and
  [`NanoMuseDeviceTools.swift`](../android/src/ios/NanoMuse/NanoMuseDeviceTools.swift) (`phone.tool`).
  The other way round, a `task` the phone sends (`@〈device〉`,
  [`NanoMuseDeviceMention.swift`](../android/src/ios/NanoMuse/NanoMuseDeviceMention.swift))
  has its `approval` events answered on the phone's card
  ([`NanoMuseRemoteApproval.swift`](../android/src/ios/NanoMuse/NanoMuseRemoteApproval.swift))
  and `approve` sent back; `approval_result` closes the card. A computer's pushed card
  ([above](#a-computer-s-own-cards-on-the-phone)) lands on the same card. The answers are yes and no. The reply is drawn while that
  device works ([`NanoMuseDeviceReply.swift`](../android/src/ios/NanoMuse/NanoMuseDeviceReply.swift)):
  `tool`/`tool_result` as step capsules, `text` as it comes; the chat's stop sends `stop {call}`.
- Runtime (`nanomuse serve`): [`nanomuse/cloud.py`](../nanomuse/cloud.py)
  (the account), [`nanomuse/hub/client.py`](../nanomuse/hub/client.py) (the
  socket, reconnect), [`nanomuse/hub/actions.py`](../nanomuse/hub/actions.py)
  (what this computer does for others), [`nanomuse/hub/service.py`](../nanomuse/hub/service.py)
  (incoming `task`s in a visible side chat, the `tool`/`tool_result`/`approval`/
  `approval_result` stages both ways, device threads), [`nanomuse/tools/devices.py`](../nanomuse/tools/devices.py)
  (`devices`, `device_*`, `delegate`), [`nanomuse/hub/chat_turns.py`](../nanomuse/hub/chat_turns.py)
  (`chat.*`), [`nanomuse/tools/phone_data.py`](../nanomuse/tools/phone_data.py) (`phone_data`); `/api/cloud/*` and `/api/hub/*` in
  [`nanomuse/server/api.py`](../nanomuse/server/api.py). Tests:
  `tests/test_hub.py` with a fake relay.
- Web app: `DevicesScreen`, the device chats and the relayed approval cards in
  [`web/src/`](../web/src/); see [every-device.md](every-device.md).

## Trust

The relay authenticates every socket with a credential bound to its device id
and kind, and routes only within the account; it stores device names and
last-seen times, not what was asked. A device answers only devices of its own account, and only while its
*Remote control* switch is on, and, for anything that runs, reads or writes
there, after the person at that device agreed. Commands are judged where they are typed, before they leave; a remote
Muse's approvals are answered by the person who asked, never by the other Muse. Signing out on a device revokes that device's key at
the relay and takes it off the hub; the *Devices* list on the phone and the
console shows every device that has ever signed in, so a device you no longer
recognise is visible, and *Forget* removes it once it is offline.
