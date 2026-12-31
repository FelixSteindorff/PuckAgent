# Approving from a notification

**State: stages 1 (server and relay) and 2 (iPhone, and with it the Apple Watch) are built. The password vault, Android and the stage without text at Apple are a plan.** Nothing has been tried on a real iPhone or watch yet; the list for that is [below](#to-try-on-a-real-iphone-and-watch). "What there was" describes the state before, commit `90497096e`, with its line numbers.

The goal: a question from the server can be answered with *Yes* or *No* in the notification itself, on the iPhone, on the Apple Watch without an app of its own, and on Android, also while the app is closed.

## In short

- The way for the answer exists. `approval_decide` over HTTPS needs no open connection. What is missing is the buttons, a check of what the person was shown, and a clear answer when it did not work.
- *Yes* appears only when the notification says all a yes agrees to. Otherwise there is *No*, and a tap opens the question in Puck.
- The Apple Watch shows the buttons of an iPhone notification without an app of its own, and the iPhone carries the answer out in the background. Apple documents that. What Apple does not document is a *Yes* that needs an unlocked device while the iPhone is locked and the watch is not. That has to be tried on real devices before it is promised.
- *No* comes first in the list, because the double tap gesture of the watch picks the first action.
- Android gets nothing from the server today. It needs that first, then the buttons.
- The password vault keeps its rule: *No* in the notification, *Yes* only in the app with Face ID.

## What was built

- **Which form:** `nanomuse/server/ask_note.py`. *Yes* needs four things: the tool stated what it does (`Whole` in `nanomuse/schema.py`), nothing of it is left out in the notification, it fits, and its kind is not in `APP_ONLY` (`nanomuse/permissions.py`: buying and deleting for good). Today that is a mail, a message by a messenger and the first use of an app on a computer's screen. Every other step gets *No* and a tap.
- **Everyday words:** `nanomuse/plain_step.py`. "Puck wants to send a mail with the service Homelab." The sentence comes from the kind of step, the readable name of the service and everyday things found in the tool's name (mail, event, file). No tool has a sentence of its own, and a tool's name, its arguments, brackets and field types never appear.
- **Words from elsewhere** cannot change that sentence. What a service says about its tool stands after it as a quotation with the service's name, only its first sentence, and only when that is short and plain. The subject of a mail stands on one line in quotation marks it cannot close. A recipient is an address, or a name from the address book with its address; a name the model wrote is not shown.
- **A mail** names recipients, copy, hidden copy, sender or account, service, subject and attachments (number and names), and none of these is ever cut under a *Yes*. Its text comes last, on one line in quotation marks it cannot close. A short one stands there whole. Of a longer one the notification has the beginning and says how many characters are missing and that Puck shows all of it. This differs from the plan below, which had the whole message or no *Yes*.
- **The text is a choice:** *Beginning of a mail's or message's text in the notification*, in the web app and on the iPhone, one setting for all phones and off at first. While it is off, the notification says that the text is not shown and how long it is. *Yes* is there either way.
- **Passwords, codes and values from the vault** in a mail are looked for by pattern before anybody is asked (`nanomuse/mail_step.py`). A find means only *No*, and the text, or the subject when it is in there, stays away. The patterns rather find too much, "Der Code ist 4711" as well as a postcode. They cannot find a secret that looks like an ordinary word, except one that is in the vault.
- **A mail through a connected service** is read by the usual names of its fields, English and German (`to`, `an`, `cc`, `kopie`, `subject`, `betreff`, `body`, `text`, `account`, `konto` and so on). No service is known by name. It counts as a mail only when the tool sends, its name says mail or it has a subject, and every recipient is a whole address. Any other field that is set means only *No* and "The service gets more than this". So does a tool that forwards, or a field its schema does not have. An answer without a recipient says that Puck does not know who gets it, and has only *No*.
- **A message by a messenger** names the messenger, who gets it and the text, like a mail (`nanomuse/message_step.py`). A messenger knows people by an identifier, and the model writes a name beside it. The name is shown only when the service itself gave this name for this identifier in a search, and nobody else there has the same name. Otherwise there is only *No*, and the app shows the identifier as well. How a service has to answer is in [Messengers](messengers.md).
- **The same once more:** when exactly this ran before in the conversation, or may have, the question says so, and *Yes* is there all the same.
- **What a service could do:** it chooses the names of its fields, so it could call one `to` and send elsewhere, or add a recipient of its own. No reading of names can rule that out. That is the trust the person gave when connecting it: every tool here belongs to a service the owner connected on the server or from one of their devices, nothing a web page or a mail says can add one, and after a yes in the app the service gets the very same call.
- **In the app** the question about a mail has every word of it, in the web app and on the iPhone, and everything else the call has: each field that is not one of a mail's own by its name and value, also what the schema fills in, a second text, and an attachment nobody could name. A value beyond 4000 characters is cut and says so. Values from the vault stay blackened.
- **Attachments:** the notification has the name of a file, the app its whole path. One given as an address on the web means only *No*, because what is behind it can be anything; the app shows the address.
- **Warnings** are said when they concern the address book or a step that ran before. Any other is "Careful, Puck sees a risk in this", without *Yes*.
- **A connected service's own question** ("Shall I ...?") is announced without its text and gets no *Yes*. The runtime cannot tell whether it buys something.
- **What a yes covers** is said in the notification when it holds for the whole task.
- **256 characters:** iOS shows no more than the first 256 units (UTF-16) of a notification's text since iOS 14, also when it is opened, and hands the app no more. Apple does not document it, developers [report it](https://developer.apple.com/forums/thread/709671), and the simulator with iOS 27.3 does the same. The plan below had 600. So a question keeps to 250, the relay gives nothing longer a *Yes*, and an answer to a text that was cut on the way does not fit its `seen`.
- **What a yes is bound to:** `seen` also covers a sign for the whole step (`puck.mark`), so a change behind the shown beginning makes it another question. The sign, the reasons and the silent push: [cloud.md](cloud.md#answering-on-the-notification).
- **Taking back:** the iPhone by silent push and whenever it reads the rooms, the thin Linux app over `/ws/notices`, browsers by a push that closes the notification. Safari ends a subscription whose pushes show nothing, so there the web app clears up when it is open.
- **On the iPhone:** `PuckNotificationCategories.swift` (the buttons, and the one place for all categories) and `PuckAnswer.swift` (answering, results, removing). Two tries of ten seconds. When the answer did not arrive, the question comes back word for word with its buttons, a sound and the reason as subtitle.
- **With the app open** a question still shows as a banner beside the sheet, as before.

### To try on a real iPhone and watch

VoiceOver on. A question with *Yes*: ask Puck for a mail to yourself, once through Puck's own mailbox and once through a connected service. One with only *No*: the same with "The code is 4711" in the text.

1. iPhone locked: the order is title, text, *No*, *Yes*. Is all of the text read, and does it make sense by ear? *No* works without unlocking, *Yes* asks for Face ID first. Afterwards "You said yes" is there without a sound.
2. The same with the app open, in the background, swiped away, and with *Show Previews* set to *When Unlocked*: can *Yes* be pressed while the text is hidden?
3. *Show Previews* set to *Never*, then open Puck once: the next question has only *No*. The same with Puck's app lock on.
4. Flight mode on after the question arrived, then *No*: the question comes back with a sound and says that the answer did not arrive. Flight mode off, *No* again: it works.
5. Answer in the web app: does the notification go from the iPhone, and how soon? Then answer an old one: it says with what it was answered and where.
6. A purchase, a deletion for good, a step of a connected service: a sentence in everyday words, only *No*, and a tap opens the question.
7. A Focus on: does the question come through?
8. A mail with a percent sign, an emoji and a long text, with *Beginning of a mail's or message's text in the notification* on: you hear the beginning and how much is missing, and *Yes* works, so the text arrived unchanged. With the switch off: you hear that the text is not shown.
9. iPhone restarted and not unlocked: *No* says to unlock first.
10. **Watch**, iPhone locked beside it: is the whole text there, *No* first? *No* works. **Does *Yes* work while the iPhone is locked**, ask for the iPhone, or do nothing?
11. **Watch**, iPhone in another room: the same two. Then answer on the iPhone: does the watch drop its copy?
12. **Watch**, double tap of the fingers: it must be *No*.

## What there was

### Server and relay

| Part | Where | What it does |
|---|---|---|
| Question | `nanomuse/server/webui.py:566` | makes the card with a random id, waits `approval_timeout` (one hour, `nanomuse/config.py:851`), takes the first answer only (`:626`) |
| Push | `nanomuse/server/service.py:2354` | title, `summary` as text, `tag` `approval-<id>`; cut to 240 characters in `nanomuse/server/push.py:189` |
| To Apple | `cloud/nanomuse_cloud/phone_push.py:153` | the alert, `puck.kind` and `puck.url`; no `category` and no question id except inside the collapse id |
| Preview off | `phone_push.py:155` | only "Puck needs your approval" |
| Another person's relay | `phone_push.py:131`, `:165` | passes the kind and nothing else |
| Answer | `POST /v1/me/plan` (`cloud/nanomuse_cloud/api.py:1129`), `nanomuse/server/rooms.py:254` | `{op: "approval_decide", id, approved}`; a second answer gets 410 `gone` |
| List | `GET /v1/me/rooms`, `nanomuse/server/tasks.py:111` | every question that waits, with title, reasons, risk and time |

What is not right yet:

1. **Nothing tells a phone that a question is over.** Only open apps hear of it.
2. **The notification outlives the question.** Apple keeps it for six hours (`phone_push.py:181`), the question lives for one.
3. **Expired and answered look the same.** Both get "this has been answered already" (`rooms.py:268`).
4. **The text does not say enough.** For a mail it is `send_email to=... subject=...` without the message (`nanomuse/tools/email_tool.py:321`). Without an address book the people in `cc` are missing (`email_tool.py:294`): with buttons that would be a *Yes* to something nobody was told.
5. **The payload says `time-sensitive`** (`phone_push.py:160`), but the app's entitlements do not name that [capability](https://developer.apple.com/help/account/reference/supported-capabilities-ios/). Add it, and try whether a question then comes through a Focus.

### iPhone

- `PuckPush.swift` registers the phone; `PuckServerApprovals.swift` shows and answers a question in the open app.
- A touch on a notification from the server ends in `SendPromptIntent.swift:444`. It looks only at `puck.url`. **An answer button would be taken for a tap** there.
- `AppDelegate.swift` has no handler for a silent push. The background mode `remote-notification` is in `Info.plist` already.
- **Five places set the categories, four of them wipe the others:** `BackgroundKeepAliveManager.swift:876`, `SendPromptIntent.swift:348`, `ShortcutRunTracker.swift:351`, `ConfigConfirmationGate.swift:183`. Only `NotificationOffload.m:343` merges. Apple says the call [replaces all earlier categories](https://developer.apple.com/documentation/usernotifications/unusernotificationcenter/setnotificationcategories(_:)) and belongs at launch. The four categories have no actions, so nobody noticed.
- **The key can be read on a locked iPhone.** The relay's key is stored as `AfterFirstUnlockThisDeviceOnly` (`NanoMuseAccountData.swift:303`), which Apple [recommends for background work](https://developer.apple.com/documentation/security/ksecattraccessibleafterfirstunlock). Only between a restart and the first unlock it cannot.

### Android

- `HubService` holds the connection with a quiet foreground service. `RiskApprovalNotifier` already makes a notification with *Allow* and *Deny*.
- It is used for questions of this phone, for runs this phone started and still follows (`RemoteTaskApprovals.kt`), and for cards of a desktop app (`ComputerCards.kt`).
- **Questions of the server's own runs never arrive.** The runtime pushes nothing over the hub ([hub.md](hub.md#a-computer-s-own-cards-on-the-phone)), and the Android app does not read `/v1/me/rooms`.
- Three things in the notifier need care: *Allow* does not ask for an unlocked phone (`RiskApprovalNotifier.kt:63`), the text is cut to 120 characters while *Allow* stays (`:39`), and an answer is lost when the process has ended, because it only reaches `RiskGate` in memory (`:111`).

## How it should be

### One question, two forms

The runtime decides which form a question gets, never the relay and never the phone.

| Form | Buttons | When |
|---|---|---|
| `puck.ask` | *No*, *Yes* | the tool gave a complete description and it fits |
| `puck.open` | *No* | everything else, preview off, a text only a relay without a key could send |
| `puck.vault` | *No* | the password vault |

There is no *Open* button. A tap on the notification opens the question, and Apple advises [against a button that only opens the app](https://developer.apple.com/design/human-interface-guidelines/notifications). On the watch such a button would even [run on the watch](https://developer.apple.com/documentation/watchos-apps/adding-actions-to-notifications-on-watchos), where there is no Puck yet. The text ends with "Open Puck to see all of it."

"Complete" is something a tool has to state; without it the form is `puck.open`. So a new tool can never get a *Yes* by accident.

- **Sending:** every recipient including `cc`, the subject, the whole message, the names of attachments, and every warning, such as an address nobody knows. No "and 3 more", no "...".
- **Buying:** `puck.open` at first. The runtime often knows only a click on a button, not the shop, the thing and the price.
- **Deleting for good:** `puck.open` at first, for the same reason.
- **Out of a conversation that used a tool [only there when you ask](configuration.md#only-when-asked):** `puck.open`, also for a mail that is stated whole. The notification has no room for the reason, which the app shows.
- **Everything else:** what happens and to what, in the person's language. A shell command is not an explanation and gets `puck.open`.

The limit was planned as 600 characters of text (what the relay let through; it became [250](#what-was-built)) and Apple's [4096 bytes for the whole payload](https://developer.apple.com/documentation/usernotifications/generating-a-remote-notification). `push.py` must not cut a question any more: too long means the other form.

### The answer belongs to what was shown

The app sends `{op: "approval_decide", id, approved, seen, via: "notification"}`. `seen` is a SHA-256 over the id, the title and the text the notification on this phone really had. The runtime keeps the same value for what it sent.

- A *Yes* with another `seen`, or without one while `via` is `notification`, is refused, and the question goes on waiting. Somebody who puts false words over a real question gets nothing.
- A *No* counts even when `seen` does not match. The worst it can do is stop something.
- The notification holds no key and no permission. The answer needs the account's key from the keychain, over HTTPS. Whoever sees or copies the notification cannot answer.
- A *Yes* from a notification always means this one question. Whether it then also holds for the running task is the rule of the new approval model, applied at the server. Sending, buying, deleting and the vault stay single.
- The first answer decides, as today. The same answer from the same device twice is told the same result, so a repeat after a lost connection is harmless.

The refusal gets a reason: `answered` (with what and where), `expired`, `changed`.

### On the iPhone

1. **All categories in one place.** A new file `NanoMuse/PuckNotificationCategories.swift` holds the complete list and sets it in `didFinishLaunching`. The four places call it instead. Those files belong to upstream, so one marked change each.
2. **The buttons.** *No* has no options. *Yes* has [`authenticationRequired`](https://developer.apple.com/documentation/usernotifications/unnotificationactionoptions/authenticationrequired): the system asks for the unlock first and tells the app afterwards. Neither opens the app.
3. **Carrying it out.** Apple [starts the app in the background](https://developer.apple.com/documentation/usernotifications/declaring-your-actionable-notification-types) for it and names no time limit. So: ask for time with `beginBackgroundTask`, one request with a limit of 15 seconds, then call the completion handler, not before. The key is read directly; nothing waits for the chat, the hub or a view.
4. **No late *Yes*.** An answer that did not get through is not kept and sent hours later. The question comes back as a notification that says so.
5. **Puck's own app lock.** With it on, the phone registers for `puck.open`: a *Yes* must not pass a lock the person has set. *No* stays.
6. **Hidden previews.** When iOS shows no previews at all, the phone registers for `puck.open` too ([`showPreviewsSetting`](https://developer.apple.com/documentation/usernotifications/unnotificationsettings/showpreviewssetting)). "When unlocked" is a case for the real device: if *Yes* can be pressed while the text is hidden, that setting has to lead to `puck.open` as well.

The phone sends the relay at registration which forms it can take, so an older app gets the notification it gets today.

### What the person hears afterwards

| Case | What happens |
|---|---|
| It worked | the notification goes, a silent one says "You said yes" with the title of the question and leaves with the next opening of Puck |
| Expired | "This question has expired. Nothing was done." |
| Answered elsewhere | "Already answered with No, in the web app." |
| Other words than sent | "This question has changed. Open Puck to see it." |
| No network | "Your answer did not arrive. The question is still waiting." with the same buttons |
| Not known whether it arrived | the app asks once more; if that fails too, "I do not know whether your answer arrived. Open Puck." |
| Restarted, not unlocked yet | "Unlock the iPhone once, then answer again." |

Everything that did not work makes a sound. A blind person must never have to guess whether silence means yes.

### Gone everywhere

When a question is answered or runs out, the runtime tells the relay `{kind: "settled", ids}`.

- Apple gets a silent push, and the app removes the delivered notifications whose `puck.id` is in the list. Silent pushes are [not guaranteed, and Apple advises no more than two or three an hour](https://developer.apple.com/documentation/usernotifications/pushing-background-updates-to-your-app), so this is a kindness and not a safeguard. The safeguard is the server, which takes one answer.
- If that turns out too unreliable on the real device: replace the notification by one with the same collapse id, silent and without buttons, that says "Answered".
- `apns-expiration` becomes the end of the question.
- Open apps look at their own delivered notifications whenever the rooms change.
- Whether the watch then drops its copy is not documented. Apple only says that [what is dismissed on the watch leaves the iPhone](https://support.apple.com/en-us/108369).

### Who sees what

| | today, preview on | today, preview off | with the last iPhone stage |
|---|---|---|---|
| Apple | the text | only the kind | the kind and a random id |
| The own relay | the text | the text; it leaves it out for Apple | the same |
| Another person's relay that wakes the phone | nothing but the kind | the same | the kind and a random id |

- **Apple can read the text while the preview is on.** For a mail that is recipients and subject, and the beginning of its text for whoever turned that on. The app says so in both places.
- **The last stage changes that:** a [notification service extension](https://developer.apple.com/documentation/usernotifications/modifying-content-in-newly-delivered-notifications) gets only an id from Apple, fetches the question from the person's own server and puts the text in. It has about 30 seconds. If the server cannot be reached, the plain sentence and *No* stay. The extension needs the key through a shared keychain group.
- **The relay stays trusted.** It passes on every answer today and could make one itself, with or without notifications. In Puck's installation it runs beside the server. This plan does not change that; it would take answers signed by the device, as the vault has them.

## Apple Watch without an app

What Apple documents:

- A notification for the iPhone appears [on the watch when the iPhone is locked or its screen is off, and the watch is on the wrist and unlocked](https://developer.apple.com/documentation/watchos-apps/taking-advantage-of-notification-forwarding).
- The buttons come along. The category is defined in the iPhone app "even if the system automatically forwards the notification". A background action [runs on the iPhone](https://developer.apple.com/documentation/watchos-apps/adding-actions-to-notifications-on-watchos). So nobody has to hold the iPhone, but it must be on and [connected to the watch](https://support.apple.com/en-us/108369).
- The double tap of thumb and finger picks [the first action that is not marked as destructive](https://developer.apple.com/design/human-interface-guidelines/notifications). With *Yes* first, a gesture would approve. So ***No* is first, everywhere**. The gesture is [not available](https://support.apple.com/guide/watch/use-tap-gestures-apdabb7b275c/watchos) while accessibility features with hand gestures are on.

What Apple does not document, and only a real device shows:

- **Does *Yes* work with the iPhone locked?** `authenticationRequired` speaks of "the device". It may accept the unlocked watch, ask for the iPhone, or do nothing.

If it does not work, *Yes* on the watch waits for the watch app. **The flag is not dropped for it:** the app is not told whether a button was pressed on the watch or on the iPhone, so without the flag anybody could say *Yes* on the locked iPhone.

This is the first stage for the watch, and it costs no code beyond the iPhone's. The later app: [watch.md](watch.md).

## Android

### The way to a closed app

| Way | For | Against |
|---|---|---|
| Standing connection (`HubService`) | exists, no third party, works at once | some battery; makers' battery savers may end it; no connection after "force stop" |
| [UnifiedPush](https://unifiedpush.org/developers/intro/) | no Google; the person picks the service; uses Web Push with encryption, which `nanomuse/server/push.py` already speaks | needs a second app or a service of one's own |
| FCM | the most reliable one in deep sleep | needs [Google Play services](https://firebase.google.com/docs/cloud-messaging/android/get-started), and everyone who builds the app needs their own Google project |

**Recommendation:** the standing connection first, UnifiedPush after it as a choice, no FCM for now. The connection's service type `remoteMessaging` is [not among those Android 15 forbids to start after a restart](https://developer.android.com/about/versions/15/behavior-changes-15). Whether the app connects again by itself after a restart has to be tried.

### The steps

- The runtime sends its questions over the hub as the `approval` event that exists (`docs/hub.md`), to the account's Android devices by name. Not to `"*"`: iPhones listen there too and would ask twice.
- The answer goes over `approval_decide` as on the iPhone, not over `RiskGate`. Then there is one way and one set of rules, and it also works after the process was ended: the receiver starts a short job with the id and `seen` from the intent.
- *No* first, then *Yes* with [`setAuthenticationRequired`](https://developer.android.com/reference/android/app/Notification.Action.Builder#setAuthenticationRequired(boolean)). That exists from Android 12 on. Puck runs from Android 8 on; below 12 there is no *Yes*, only *No* and a tap.
- On the lock screen the public version names only the kind (`VISIBILITY_PRIVATE`).
- `approval_result` removes the notification.
- Watches with Wear OS [get the phone's notifications by themselves](https://developer.android.com/training/wearables/notifications). Try it before saying it works.
- The cut to 120 characters goes for the phone's own questions too: too long means no *Yes*.

## Password vault

The rule in [tresor/IPHONE.md](../tresor/IPHONE.md) stays: the notification names neither the website nor the reason, and there is no *Yes* in it.

**Could it be better and still safe? No.** The *Yes* is a signature that takes Face ID over exactly the text the person saw. A background action can show neither the text nor Face ID. A button without Face ID would need a second key without that condition, and then the vault would be worth only as much as that key. The watch has no Face ID or Touch ID either.

What gets better:

- ***No* in the notification.** It cannot be sealed for the guard on a locked iPhone, because the `client` word is readable only while unlocked (`PuckTresorKey.swift:84` on `feat/tresor`). It does not have to be: Puck asked, so Puck can take the request back with the `cancel` it already uses (`service.py:2265`). The new op is `vault_refuse`, with a random number for this request, so that an old *No* does not hit a new question.
- **A tap leads straight into the question.** Today it leads to the chat tab. The address becomes `/?open=vault`, and after the app lock the sheet opens at once.
- **On the watch:** *No*, and the sentence "Approve on the iPhone or in the web app."

## VoiceOver and TalkBack

- **Order:** title, whole text, *No*, *Yes*. In the actions of VoiceOver the same order, so *Yes* is never the first thing a swipe finds.
- **Title:** says what it is about, not only that something waits: "Send mail to Anna?". With the preview off: "Puck needs your approval".
- **Text:** full sentences, no field names and no `to=`. The recipient first, then the subject, then the message.
- **Button names:** "Yes" and "No", nothing else. They have to be clear without the text before them, and the title is a question for that reason. No symbols that are read out.
- **After the answer:** the app is in the background and cannot count on an announcement being heard. So the result is a notification, which VoiceOver and TalkBack read themselves.
- **One question, one notification.** A repeat replaces the first one and does not stand beside it.

## Stages

Each one can be delivered and tried alone. The approval model of `feat/berechtigungen` and the vault of `feat/tresor` come first.

### 1. Server and relay

`seen`, `via`, the reasons for a refusal, "complete" from the tools (first `send_email` with `cc` and the message), `settled`, the end of the question for Apple, the forms at registration. Contracts in [cloud.md](cloud.md) and [hub.md](hub.md).

*Checks:* a *Yes* with a wrong, missing or old `seen` is refused, a *No* goes through; two answers at once give one decision; expired and answered differ; after a restart of the server an old question is refused; a mail with `cc`, with a long text, with an unknown address; a payload with emoji below 4096 bytes; an old app gets what it gets today; the relay without a key sends no text.

*Way back:* the runtime sends no form, then every phone shows the notification of today.

### 2. iPhone, and with it the watch

One place for the categories, the buttons, the answer in the background, the results, removing, the time-sensitive capability.

*Checks in the simulator and as unit tests:* all categories are there after each of the five old places has run; a tap still opens the chat; the answer handler with every reply of the server.

*Checks on a real iPhone and watch, with a harmless question:* app open, in the background, ended by the system, swiped away; locked, unlocked, restarted and not unlocked; previews always, when unlocked, never; flight mode; expired; answered in the web app; app lock on; a Focus on; each with VoiceOver. **On the watch:** the order, the whole text, *No* and *Yes* with the iPhone locked and in another room, the double tap gesture, and whether the notification goes.

*Way back:* the switch *Answer in the notification* under *Background & notifications* turns the buttons off.

### 3. Vault

`vault_refuse`, the direct way into the sheet, the words on the watch.

*Checks:* *No* with the iPhone locked; an old *No* after a new request; a tap with the app closed and the lock on; the website is in no notification and no log.

*Way back:* without the category it is the notification of today.

### 4. Android

Questions of the server over the hub, buttons, the answer without a living process, removing. Then UnifiedPush as a stage of its own.

*Checks:* locked and unlocked on Android 11 and on 12 or later; process ended; restart; a night in deep sleep; TalkBack; no second notification on an iPhone. This needs a real Android phone, and nobody has tried the Android app of Puck on one yet.

*Way back:* the runtime stops sending to Android devices.

### 5. Without text at Apple

The notification service extension. After it the preview no longer costs privacy, and phones behind another person's relay get buttons too.

*Checks:* the payload at the relay holds no words of the question; server not reachable; the iPhone restarted and not unlocked; whether the watch shows the text the extension put in.

*Way back:* the payload without `mutable-content` skips the extension.

### Later

- Answering a question of Puck's with a dictated text ([`UNTextInputNotificationAction`](https://developer.apple.com/documentation/usernotifications/untextinputnotificationaction)). The server has no `op` for that yet.
- *Yes* for buying and deleting, once the tools can state shop, thing and price, or exactly what goes.

## Decided

1. The text of a question may pass through Apple readably until stage 5, for whoever has the preview on. The app says so. The beginning of a mail's text only for whoever turns that on, and with *Yes* either way.
2. Buying and deleting for good are allowed only in the app. The notification has *No* and a tap.
