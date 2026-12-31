# Puck on the Apple Watch

**State: a plan for later, nothing of it is built.** Written on 2026-12-30 against commit `90497096e`.

Approvals on the wrist come first [without an app](notifications-approvals.md#apple-watch-without-an-app), through the iPhone's notifications. This page is about what an app of its own adds. The watch does not think: the server does everything, the watch asks, speaks and shows.

## What it is good for

| | Worth it | Why |
|---|---|---|
| Approve and refuse | yes, first | the whole question with room to scroll, also when no notification came through |
| Answer a question of Puck's | yes, first | dictate a sentence, done |
| Tell Puck something and hear the answer | yes, first | the main reason for an app: the iPhone stays in the pocket |
| The last messages | yes, a few | to hear an answer again |
| Your day | yes, second | the post *Your day* from the Feed, once that is delivered |
| Complication | yes, second | opens Puck ready to listen, and says how many questions wait |
| The Feed, the Library, Ideas | no | reading for a long time is for the iPhone |
| Settings, connectors, models | no | set up once, elsewhere |
| Approving a login from the vault | no | that takes Face ID or Touch ID, and the watch has neither; *No* and a hint to the iPhone or the web app |
| The screen of a computer, browsing | no | too small, and of no use without seeing |

## How it connects

**Straight to the server over HTTPS, with the iPhone only for signing in.** watchOS picks the way itself: [through the iPhone, over Wi-Fi or over its own mobile connection](https://developer.apple.com/documentation/watchos-apps/keeping-your-watchos-app-s-content-up-to-date). So one kind of request works with the iPhone near and without it. Apple also says not to rely on Watch Connectivity as the only source.

**The hub cannot be used.** It is a WebSocket, and watchOS [blocks WebSockets for normal apps](https://developer.apple.com/documentation/technotes/tn3135-low-level-networking-on-watchos). The simulator allows them, so a test there proves nothing.

| Needed | There today |
|---|---|
| Questions that wait | `GET /v1/me/rooms` |
| Answering an approval | `POST /v1/me/plan`, `approval_decide` |
| Last messages | [conversation sync](cloud.md#conversation-sync) |
| Sending a message to the server's Puck | **only over the hub** (`chat.send`, `chat.status`) |
| Answering a question of Puck's | **no way of its own** |

So the relay needs two small additions that pass on what the runtime already does for the hub: send a message with its `mid` and ask what became of it, and answer a question. They must follow the same rules, above all that the same `mid` never starts a second run.

A server that is reachable only through a VPN on the iPhone may be out of reach for the watch on its own. The app says that instead of "no connection". It has to be tried.

## Signing in

1. The person taps *Set up the watch* in Puck on the iPhone. No typing on the watch.
2. The relay makes **a key of the watch's own**. The iPhone's key is never copied. Then the watch stands in the list of sessions with its name and can be signed out alone.
3. The iPhone hands it over with [Watch Connectivity](https://developer.apple.com/documentation/watchconnectivity/wcsession/transferuserinfo(_:)), and the watch keeps it in its keychain, for this device only.

Two things to know before building: `POST /v1/auth/session-key` makes such keys today, but for at most 90 days and as a computer (`cloud/nanomuse_cloud/service.py:1336`). The watch needs a kind of its own, with a renewal while it is in use. And it should be allowed less than an iPhone: read rooms, answer, send a message, nothing about the account.

A key works only while the watch is unlocked. Without a passcode on the watch there is no *Yes*, only *No*; how reliably the app can tell has to be checked first.

## How it is used

One page, from top to bottom: what waits, *Tell Puck*, the last answer, *Your day*.

- **Speaking:** the system's own input with [`TextFieldLink`](https://developer.apple.com/documentation/swiftui/textfieldlink), which brings dictation, keyboard and scribble. No own recording, no speech server.
- **Sending:** the message goes out and the watch may be put down. The server goes on. If the answer takes longer, it comes as a notification, as on the iPhone.
- **Reading aloud:** a button, with [`AVSpeechSynthesizer`](https://developer.apple.com/documentation/avfaudio/avspeechsynthesizer). Never by itself while VoiceOver is on: two voices at once help nobody.
- **Long answers:** the first lines, then *More*, and *Open on the iPhone*.

## VoiceOver on the watch

- What waits is first and is a heading: "2 questions".
- In a question: title, text, *No*, *Yes*, the same order as in the notification. *Yes* is not the [primary action of the double tap gesture](https://developer.apple.com/documentation/watchos-apps/enabling-double-tap). *Tell Puck* on the first page may be.
- After an answer the result is said and the focus goes to the next question or to the heading.
- While Puck works, VoiceOver hears it once and not every second. A tap on the wrist comes with the answer.
- Every state has words, not only a colour or a haptic.
- The complication says "Puck, 2 questions, double-tap to talk" and not a number alone.

## Building it

- **A target in the project there is:** [a watch app for the existing iOS app](https://developer.apple.com/documentation/watchos-apps/setting-up-a-watchos-project), new files in `android/src/ios/PuckWatch/`, id `$(APP_BUNDLE_ID).watchkitapp`. The project file belongs to upstream, so the change there stays as small as the ones for the widget and the share extension.
- **Independent:** [marked as such](https://developer.apple.com/documentation/watchos-apps/creating-independent-watchos-apps), so that it also works with the iPhone away.
- **watchOS 10 or later.** Complications then come from [WidgetKit](https://developer.apple.com/documentation/widgetkit/creating-accessory-widgets-and-watch-complications).
- **Size:** small. No iSH, no FFmpeg, no libraries, only SwiftUI, a client for a handful of requests and the words. Apple's limit is [75 MB](https://developer.apple.com/help/app-store-connect/reference/app-uploads/maximum-build-file-sizes). Because it needs none of the libraries, it can run in the watch simulator.
- **Version and build:** `scripts/version.py` writes every `MARKETING_VERSION` and `CURRENT_PROJECT_VERSION` in the project, so the new target follows by itself.
- **TestFlight:** the watch app is inside the iPhone app; `release/ios-archive.sh` and `release/ios-upload.sh` stay as they are. New ids are made at the first signed build (`-allowProvisioningUpdates`). This needs the Mac, and is untested until then.
- **Notifications:** the iPhone's are shown on the watch, and their buttons go on running on the iPhone. Pushes of the watch's own only come in stage 4: the watch has [a token of its own](https://developer.apple.com/documentation/watchkit/wkapplication/registerforremotenotifications()), and the relay knows a single topic today (`APNS_TOPIC`).
- **Words** in every language the iPhone app has.

## Stages

### 0. Notifications

[Without an app](notifications-approvals.md#apple-watch-without-an-app). What it shows on a real watch decides how much the app has to do for approvals.

### 1. The smallest useful app

Signing in through the iPhone, what waits with *No* and *Yes*, *Tell Puck*, the answer as text and read aloud. No complication, no history.

*Checks:* iPhone near, iPhone off with Wi-Fi, mobile connection; a message sent twice runs once; the watch put down while Puck works; signed out from the web app; a question answered elsewhere meanwhile; an expired key; everything with VoiceOver and the screen curtain.

*Way back:* take the target out of the iPhone app and sign the watch's session out. Nothing at the server depends on it.

### 2. Questions and history

Answering Puck's questions by dictation, the last ten messages.

*Checks:* a question answered in the web app while dictating; long messages; a chat with pictures says that there is one.

### 3. Complication and your day

*Checks:* the number is right after an answer on another device, or says how old it is; the complication opens dictation with VoiceOver on. watchOS [limits background updates](https://developer.apple.com/documentation/watchos-apps/keeping-your-watchos-app-s-content-up-to-date), so the number is a hint and not a promise.

### 4. Pushes of its own

Only if the watch is often used without the iPhone.

*Checks:* no question twice, on the wrist and on the iPhone; the topic of the watch app at the relay; the watch leaves the list when its session is signed out.

Each stage goes to TestFlight alone. The next one starts when the one before has been used for a few days.

## To decide

Nothing yet. After stage 0 it is clear whether *Yes* already works on the wrist without the app, and that decides how soon this is worth building.
