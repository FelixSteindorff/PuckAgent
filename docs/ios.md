# iOS

Puck on the iPhone is the iOS half of OpenMinis 1.13 under Puck's name, built by CI on a
Mac runner. This page describes what it does in detail, what is in the tree and how it is built. To
begin with: [Getting started](getting-started.md#on-the-iphone).

**Install.** The [public test version on TestFlight](https://testflight.apple.com/join/WqaHE1qv). It can be somewhat behind a new
version of the server, because Apple reviews each new version first. You can also build the app yourself on a Mac with Xcode
and your own Apple developer account: [release/README.md](../release/README.md).

## Your own server does the work

Puck on the iPhone needs a server of your own ([server/README.md](../server/README.md)). The first
start leads straight to it: enter its address, then sign in with the code. From then on the
server thinks, uses the tools and keeps the chat; the iPhone shows it, takes what you write and
lends the server its own data. There is no switch and no local answer in its place.

- **Chat.** Answer, steps, questions, approvals and the stop button are in the normal chat. What
  you write while Puck works goes to it at once. Photos and files go along, 25 MB each.
- **Questions with answers to tap.** When Puck needs a decision, the answers it proposes stand under
  its question, each a button of its own ([app.md](app.md#questions)). VoiceOver reads the question
  and comes to the buttons next; nothing moves the focus. What you have begun to write stays in the
  message field when you tap one. *Answer in the chat* under *Tasks* leads to the question itself.
  With a server from before 1.4.0 a question has no buttons, and you answer in words.
- **Approvals of other runs.** A step that waits for your yes in something you started in the web
  app, in the desktop app or as a goal comes up on the iPhone too, as the same sheet, while the main
  chat is open. *Later* puts it away; the button *Puck is waiting for you* over the message field
  opens it again. Answered on another device, the sheet goes and VoiceOver says so.
- **Saved logins.** With a [password vault](../tresor/README.md) beside the server, *Connectors*,
  *Passwords* pairs this iPhone with a code from the server. When Puck needs a login, a sheet shows
  the website, the reason and your last message, whatever is on the screen. *Approve* takes Face ID or
  Touch ID, never the passcode; *Refuse* takes neither. How it works, and what has not yet been
  tried on a real iPhone: [tresor/IPHONE.md](../tresor/IPHONE.md).
- **Confirming by hand.** Where the server asks for more than a yes before it buys something or
  deletes something for good, the iPhone shows the step first: what it is, for a command the whole
  command, its folder and its computer, then the amount, the place and what you asked for. Below that
  you confirm with Face ID or Touch ID, or with the PIN, typed in the app and sealed for the server.
  The device passcode does not count, and *Refuse* takes neither. The text behind the sheet is good
  for five minutes and is renewed without a word and without moving VoiceOver's cursor; when the
  price or the step itself has changed, the sheet says so and nothing is confirmed until you try
  again. A wrong PIN says how many tries are left. The iPhone remembers the server's key from the
  first time. If the server shows another one, nothing is confirmed until you set it up anew.
  Where the [password vault](../tresor/README.md) confirms, the iPhone uses the key from its pairing
  with the vault, or the vault's PIN, sealed once more for the vault's guard. An iPhone that is not
  paired says so and where to pair it. Changing over to the vault, and back, is done in the web app.
  Passkeys work in the web app only. It is set up under **Settings → Confirm buying and
  deleting**, below *Permissions*. During a call the same sheet comes up over whatever page is open and
  the call goes on. *Hang up* stands above it, and the two-finger double tap hangs up there as well. The
  call hears nothing while the sheet is open, nor while you type a password anywhere in the app, because
  VoiceOver reads both aloud. With
  *Later* the step waits, and *Look and confirm* in the call's bar opens it again. On a locked iPhone Puck
  says that it has to be unlocked, and the sheet is there when you open Puck. Not yet tried on a real iPhone (`PuckConfirm.swift`, `PuckConfirmSheet.swift`,
  `PuckConfirmPage.swift`).
- **Server out of reach.** The chat says so and keeps the message. It is sent once, by itself, as
  soon as the server answers again, also after the app was closed. After a lost connection the
  app first asks what became of the message, so nothing is done twice.
- **Closed app.** The server works on. When the answer is ready and the chat is not on the screen,
  you get a notification, if you allowed those under **Settings → Background & notifications**.
- **Answering in the notification.** A question from the server comes with *No* and *Yes*, also on an
  Apple Watch, which shows the iPhone's notifications without an app of its own. *Yes* asks for the
  unlock first. It is there for a mail and for the use of an app on a computer, when nothing but a mail's
  text is left out; otherwise there is *No*, and a tap opens the question. The text is a sentence in
  everyday words. For a mail it names recipients, subject and attachments. How the text begins is
  there too when you turn on *Beginning of a mail's or message's text in the notification*; that part passes
  through Apple in readable form. A mail with a password or a code in it is allowed in Puck. Buying and deleting for good
  are allowed only in the app, and with Puck's app lock on or previews off in iOS nothing is
  allowed from outside. When an answer did not arrive, the question comes back with a sound.
  Answered on another device, its notification goes. The switch *Answer in the notification* is
  under **Settings → Background & notifications**. What has yet to be tried on real devices:
  [notifications-approvals.md](notifications-approvals.md#to-try-on-a-real-iphone-and-watch).
- **The first conversation.** *Start* at the end of the setup begins it on the server, the same one the
  web app has ([web.md](web.md#the-first-run-and-the-chat-s-opening)). The empty main chat shows a greeting
  and asks for a name that is still missing, yours or the agent's; VoiceOver reads it once. Two names for
  the agent stand as buttons over the message field, and you can write one of your own. When there is a
  conversation already, or both names are known, nothing is asked (`NanoMuseFirstConversation.swift`).
- **Notifications are asked about once**, on the page of the setup. *Skip* counts as well; the switch is under
  **Settings → Background & notifications**. When the server cannot notify at that moment, the app tries
  again by itself later.
- **The iPhone's own data.** Photos, location, health, HomeKit, calendar, reminders, weather, maps,
  clipboard, alarms and notifications, one command at a time, without the built-in Linux and with
  the permissions you gave Puck in iOS. The first time, iOS asks, and the command waits up to 30 seconds
  for your answer. This needs Puck to be open; closed, the server says so.
- **Tasks, Ideas, Library, Feed.** The same content as in the web app and the desktop app, because
  the server keeps it. Under Tasks, *Now* starts with *Waiting for you*; the tab's name says how
  many wait, and an approval answered on one device is gone on the others. *Not interested* puts an
  idea away for good. Favourites and saved posts are on every device too. The menu of the Library
  still has *Files on this iPhone*. With VoiceOver each entry is one element with its actions in the
  rotor, and the sections are headings.
- **The Feed's next look.** Above the posts stands when your server looks for new finds next, or why
  it does not, and *Look now* starts a look and says under it how that ended. When Puck does not know yet what interests
  you, *What the feed is about* stands there. The post about your day says *Your day* first. New posts
  come in while the Feed is open: VoiceOver says how many after what it is reading, and stays where it
  is. In the Feed settings you choose the server's proactivity, with a sentence for each level on how
  often it looks. All of this needs a server that offers it; with an older one, or without a server,
  the Feed is as before ([what the server does](app.md#feed-discovery)).
- **What a reply did.** The bar over the message field pages through the steps. With VoiceOver it
  is not among the stops there; each reply that took steps has *Show steps* among its rotor
  actions instead, also while it is still running. That is a list of the steps of this reply: name,
  how it went, how long it took, and the details after a double tap. A reply says at its end when a
  step failed.
- **The chat with VoiceOver.** It is made of messages only, and a message is one element, however many
  blocks a reply was written in. The element stays the same while the reply grows, when it is stored
  and while you scroll in it with three fingers, so the place in the conversation stays too; a finger
  anywhere on the reply finds it. A double tap reads it in parts. Three fingers up go on to later
  messages, three fingers down to earlier ones, as in every list. The rotor has what one does with this
  message: copy, *Read this reply*, edit, retry, the links and pictures in it, *Read in parts* where there
  is more than one, the steps, the rating, *Delete From Here* and last *Share as Image*, which shows a
  picture of the message to copy, share or save. What is about the whole chat is not there. The steps are no stops, also with *Settings → Chat → Steps* on and also while
  they run: then the one line "Puck is on it" stands for them; what Puck thought is in the list of the
  steps. A reply that has steps but no words, or that was stopped before the first word, is one
  element, "No answer in words, only steps", with *Show steps*. *Good reply* and *Bad reply*
  are actions of every reply instead of two buttons under the newest one; how you rated it is the
  element's value, the same action again takes it back, and after *Bad reply* the same
  element offers the reasons, which can be left out. A message written on another device says so
  itself, "You, from Linux computer". Approvals, errors, cards and the question after a stop are
  elements of their own, a card in a reply too. The look is the same with and without VoiceOver.
  The view around the message list does this (`PuckReader.swift`, `PuckReaderRows.swift`).
- **What a message sounds like.** In a list inside a list the level is said where it changes, "Level 2: Train".
  An entry of a task list says *done* or *open*, and a quote begins with *Quote*. `<br>` and the numbers of
  footnotes are not read. Code of five lines and more is named in the message, "Code, 40 lines", and read in
  full under *Read in parts*, which begins at the first part and not at *Close*. What you copy is always what
  was written (`NanoMuseSpokenMessage.swift`).
- **One line says what Puck does.** While it works, the element under the last message says "Puck is on
  it" and, as its value, what it is at: the name of the running step, *Thinking about it*, *Writing the
  reply* or *Waiting for you*. Only the words of this one element change, no step adds another. If
  VoiceOver is on that line when the reply is finished, it goes on to the reply; from anywhere else it
  does not move, and *Reply complete* is announced as before.
- **Two rotors for the conversation.** *My messages* and *Replies from Puck* go from one message of that
  side to the next, also to those far off the screen. They are there while VoiceOver is in the conversation.
- **Links, pictures and files with VoiceOver.** What a message links to and what it shows are actions
  of the message: *Open link*, *Open image*, *Open audio*, *Open video*, *Open file*, each with its
  name. They open the way a tap on them does, so a file or a space opens in the chat and a picture in
  the chat's viewer. With more than six, *Show all links* lists them; that list and *Read in parts*
  give the whole address of each and can copy it. What you sent along says what it is, "Image: roof.jpg"
  (`PuckLinks.swift`).
- **Pictures from other sites.** A picture in an answer or a Feed post is requested as soon as it is
  drawn, so an address written on the instructions of a prepared page could carry private things out.
  A picture from another site therefore loads by itself only when the server says its whole address
  did not come from the model. Any other shows its description and *Load picture from* with the name of
  the site; with VoiceOver that is an action of the message, the cursor stays, and you hear when the
  picture is there or could not be loaded. While the answer is still being written there is no button.
  The same goes for the first frame of a video. A sound from another site is fetched only when you play
  it, and never plays by itself. The chat's viewer leaves out what is not loaded. Your own files and
  your own relay load as before. Without that list from the server, in older answers too, the button is
  there (`PuckPictures.swift`).
- **Web pages among your files.** A page the agent wrote for you opens in the app and looks as it was
  made, with the pictures, styles and scripts that lie beside it or that it carries itself. It loads
  nothing from other sites, no picture, font, script or frame, sends nothing to them and cannot take
  you there by itself, for the same reason as above. A page built on a script from another site
  therefore stays incomplete, as in the web app. A link asks first and shows the whole address, then opens outside the
  app. Its scripts can read the files beside the page and below, and no others. Pages you put on the Home Screen still load from other sites (`PuckOwnPage.swift`).
  A formula in an answer is set in such a page too: it loads no picture and carries no link.
- **Around the message field.** VoiceOver reads the field first, then what is attached, then the plus
  menu, the microphone and send or stop. An attachment is one element that says what it is, its name
  and whether it is still loading or failed; a double tap shows it, *Remove* is an action. The two round
  buttons beside the conversation are *My previous message* and *Latest message*. A player comes last
  (`PuckComposer.swift`, `PuckReading` in `PuckLook.swift`, which also keeps the first place for a
  running call).
- **Nothing moves by itself.** With VoiceOver the keyboard does not come up after a reply; a new chat
  still opens it. While VoiceOver is on an older message, the list stays there, whatever comes in below.
  It goes along again when VoiceOver is on the latest message, on the line that says what Puck does or in
  the message field. The two round buttons take VoiceOver to the message they scroll to. When something
  a message opened is closed, the steps, a file, a picture, VoiceOver is back at that message, not at
  the top (`PuckWayBack` in `PuckReader.swift`).
- **Where VoiceOver goes when something is gone.** After the side menu it is at the menu's button when nothing
  was chosen, at the name of the chat that was chosen, or at the first thing of a room. The name of the chat is
  also where it goes when a chat is opened from anywhere else. *Send* and *Stop generating* are one button that
  changes, so VoiceOver stays on it; for about a second after sending it does not stop, in case the
  double tap came twice. (`PuckPlace.swift`)
- **Tables with VoiceOver.** The first line of a table names its columns, then every row is read with
  the column before each cell, "Monday, Rain: none, Wind: weak"; an empty cell is left out. *View table
  full screen* is an action of the message, and in that view each cell says its column too (`PuckTable.swift`).
- **Audio with VoiceOver.** The bar of a player is one element, *Playback position*, that says where the
  recording is in words, "35 seconds of 3 minutes, 20 seconds"; a swipe up or down moves it by ten
  seconds. Every button of the players has a name (`PuckAudio.swift`).
- **Sources in the Feed.** A post lists the addresses it has its news from under *Sources*, each to be
  opened. With VoiceOver they are actions of the card too. The card says whether you like or saved the
  post, and liking it or taking that back is announced (`PuckFeed.swift`).
- **The thumbs count on every device.** They are kept on the reply on the server, show on all
  devices and are part of what Puck learns your interests from. Set without a network, they go up
  later (`NanoMuseReplyVotes.swift`, [cloud.md](cloud.md#conversation-sync)).
- **Installed again, still the same iPhone.** The id this phone has among your devices is in its
  keychain (`NanoMuseInstallation.swift`), so your own older messages are not shown as another
  iPhone's after a new installation. A backup restored on another phone does not bring it along:
  that is another device.
- **What an earlier version left on the iPhone.** Environment variables and tool connections of the
  agent that ran here, with their keys and sign-ins, are used by nothing any more. They stay until you
  delete them: *Settings → Old variables and connections*, shown while there is something. A value is
  hidden until you tap *Show* or *Copy*, VoiceOver does not read it by itself, and a copy leaves the
  clipboard after five minutes. Deleting changes nothing on the server. Signing out takes along what had
  come to this iPhone through the account (`PuckOldSecrets.swift`). Set up what you still need on the
  server, under **Connectors**; model providers under **Models**.

The iPhone has no agent loop of its own: every message goes to your server, and so does every
shortcut and routine. What only that loop used, a chat's own model, thinking intensity,
compacting and token count, is gone with it; *Settings → Models* decides who answers. A chat an
older version compacted keeps its line and all its messages.

## Models, dictation and reading aloud

**Settings → Models** is the page of your server, the same as in the web app
([models.md](models.md)): providers and which model does what, for all your devices. The iPhone
has no models, providers or model groups of its own beside it any more. Links to the old pages
(`minis://settings/providers`, `minis://settings/model-groups`) open this one. Signed out, the page
offers the sign-in; with a server from before the page it shows the choices that server knows.

Every link into the settings (`minis://settings/<page>`, from outside `nanomuse://settings/<page>`)
opens its page over the chat, with *Done* to come back (`NanoMuse/PuckSettingsLinks.swift`). The
shortcuts *Send Prompt* and *Quick Task* still have their field *Model*, so that shortcuts made
before keep running. It has no effect: the server chooses the model. Their notifications and
answers name no model, and *Model* in their result stays but is empty, because the server does not
say which one answered. `minis://views/alarm` opens the alarms and timers Puck set on this iPhone
the same way.

*Settings → Puck Server* keeps the sign-in, the sync and the account. Renaming a chat by hand stays;
the title is otherwise written by the server. Suggested folder names, a new title on request,
compacting by hand, the correction of dictation by a model, its word lists and the command
`minis-model-use` are gone. Dictation uses Apple's recognition and reading aloud a voice of this iPhone; which of
Apple's voices reads is still chosen here, on the page the waveform symbol opens (`NanoMuse/PuckVoicePicker.swift`), and can be tried there. What was stored for the old functions is not deleted.

## Where it lives

`android/` is the whole OpenMinis repository as a `git subtree`, not just the Android app. The
iOS half is at `android/src/ios`, where upstream keeps it. Since 1.2.0 it no longer follows upstream: what
served the agent on the phone is gone, so a pull brings nothing for the iPhone by itself. Look through
upstream's changes by hand and take over what fits. `python scripts/gone.py` says what a pull brought back.

```
android/src/ios/                 the Xcode project: Minis.xcodeproj, app, extensions, tests
android/src/ios/NanoMuse/        ours: Puck Server client and screens (a synchronized folder
                                 of the Minis target; drop a .swift file in, it is compiled)
android/src/ios/fastlane/        the TestFlight lane
android/deps/build_rclone_ios.sh rclone, for backups to other places
scripts/rebrand.py               the `ios()` step: ids, names, versions, strings, links, colours
scripts/puck_icons.py            the two alternate app icons, the launch mark and the previews
release/ios-archive.sh            the archive for TestFlight (release/README.md)
```

The rules of [CONTRIBUTING.md](../CONTRIBUTING.md) apply unchanged: new code in new files (here:
the `NanoMuse/` folder), an edit inside an upstream Swift file carries a `// Puck:` comment,
and rebranding is the script, never a hand edit.

## The app lock

*Settings → Lock the app and chats* asks for Face ID, Touch ID or the device passcode when the app
is opened, and has the time after which it locks again. The menu of a chat in the drawer locks that
one ([Side chats in the drawer](#side-chats-in-the-drawer)). The lock keeps others out of what is on this iPhone and confirms nothing: buying and deleting for good
have their own check, *Settings → Confirm buying and deleting*.

## Side chats in the drawer

The drawer's search finds what was said and what a chat is called, in the main chat and in the side
chats. A new phone gets only the newest 300 messages of the account; the older ones stay on the
server. The search reads those too, keeps them in memory only, and marks a chat that is not on the
iPhone yet with *On the server*. Opening one brings all of it onto the iPhone. It opens at its end,
not at the words found. Without a connection, or with *Also sync side chats* off, a line under the
results says what was not searched.

Hold a side chat, or use VoiceOver's actions on it, for *Lock chat*, *Export as text*, renaming and
deleting. A locked chat stands in the drawer only as *Locked chat* with its date. It is left out of
the search and cannot be exported before it is unlocked. The export is one text file for the share
sheet: who wrote, when, the words and the names of the files. Messages that are only on the server
are fetched first; if that fails, the file says so on its second line (`PuckChatSearch.swift`).
Your server hears the ids of the locked chats, so that [its own search](app.md#searching-the-chats)
leaves them out as well (`PuckChatLocks.swift`).

The menu of the main chat has *Export as text* too. A chat that was locked in an earlier version can have
become the main one: then, and only then, the menu also has *Remove the lock*.

## The old Linux on the iPhone

Earlier versions had a small Linux system on the iPhone (iSH with Alpine), a terminal for it and
commands the agent on the phone called there. Puck runs on your server now, so the system, the
terminal and the command `minis-config` are gone. An update deletes nothing of it: it stays in the
app's folder `Documents/alpine-rootfs`.

*Settings → Storage* has a row for it while it is there. Puck looks only into the personal folders `/root`,
`/home` and `/var/minis`. With files of your own there, the row is called *Files from the old Linux* and shows their size.
Its page has two actions:

- *Copy to the Files app* puts a copy into the folder `Linux` in the Files app under Puck, or
  `Linux 2` when that name is taken. The originals stay. The folder appears once everything is in
  it; without enough room, or cancelled, there is none. Links are left out, wherever they lead,
  and the page says how many files were. The copies are part of the app's backups from then on, keys
  and passwords among them too. Your server cannot read that folder; Puck sees a file when you attach it.
- *Delete the old Linux* removes the whole system with everything in it, after asking.

When nothing of your own was found in those folders, the row is called *The old Linux* and only offers
to delete it. Files of yours can still be elsewhere in it: the page says which folders were searched, and the
question before deleting always says that everything in it goes (`PuckOldLinux.swift`).

## The browser in a chat

*Open Browser* in the menu of a chat opens a browser on the phone for you, with up to three tabs for
each chat. Puck does not use it: its own browser runs on the server. Downloads land among the files of
the chat. The gear opens *Browser Settings*: whether the browser introduces itself like an iPhone, like
a computer or with a text of your own, and the websites that keep cookies. They can be deleted one by
one or all together, which signs you out there; copies of cookies an earlier version kept for its agent
go too (`Agent/BrowserUse/BrowserManagementView.swift`).

## Interface language

Choose **Settings → Appearance → Language** to set the iPhone app's interface language.
A regional name an older build saved, such as `zh-CN`, is read as the language it stands for.
This setting controls the interface; it does not force the language of model replies.

## Chat images

Chat checks the format of a photo when sending or syncing it. If the app resizes it and saves a JPEG, it sends a JPEG even if the original name ends in `.png`.

## Thinking intensity

The iPhone does not offer this setting any more: the server answers, with the model and the thinking set there.

## Clearing synced conversations

Clearing the cloud copy keeps the chats on your iPhone. When you reconnect, only pending and new messages are sent, even if another device has started a new main chat. Turning conversation sync off and back on explicitly uploads this phone’s eligible history again.

## Device chats

In the Muse layout, open **New Chat** and choose one of your account's devices. You can also
start a device chat under **Computers** in the chat drawer. Command-N opens the same destination
picker. Reopen a device chat from **Side chats**.
Follow-ups go to the selected device, and each device chat has its own context and draft.
You can create the chat while the target is offline. Sending requires the target to be online
and support `task.status`.

A leading `@Device Name` delegates that turn to another compatible device. Use
`@Device Name [device-id]` if two devices have the same name. After a disconnect, reopening the
chat or tapping **Refresh** checks the saved turn on the target. The iPhone keeps the transcript
on the initiating device. Removing a device chat only removes this iPhone's copy. If delivery
is uncertain, confirmation warns that the remote turn may still be running and that removing
the chat loses this iPhone's saved recovery information. It does not stop the remote turn.
See [the Hub protocol](hub.md#persistent-device-conversations).

## Public sources on this phone

Your server follows public sources for all your devices: new issues, papers and feed entries. *Feed settings → Public sources* on the iPhone shows its list and adds, confirms, pauses or removes a source there (`/v1/me/watches`, relay 0.40). The iPhone checks nothing itself any more and asks no model about it. What an earlier version followed on this iPhone is handed over once: a source leaves the phone only when the server has it, one the server knows already is not added twice, and one it cannot take (it follows 16 at once) stays listed under *Only on this iPhone*. A list that was switched off arrives as paused. Without a server, or with an older one, everything stays and is tried again later. [What is followed, and when a message comes](app.md#following-public-sources-over-time)

## Service announcements

Current service announcements appear above the main chat. Tap a notice to read it or close its card. **Settings → Announcements** keeps current notices available after closing them. Closing a card applies to that account and relay on this iPhone; a revised notice can appear again.

## How often Puck asks {#safety-level}

**Settings → Permissions** shows the level your server keeps for all your devices: Cautious, Balanced or Independent, each with a line on what it means. Choosing another one changes it on the server, so it holds in the web app and on your computers too ([sentinel.md](sentinel.md#levels)). The phone has no level of its own any more. With an older server the page says so, and an earlier choice of Cautious on this phone goes on until the server names one; an earlier Unattended acts as Balanced.

A question on the phone has two answers, *Yes* and *No*, and says what a yes covers. A question of the server's can also be put off with *Later*. The "always" answers of earlier versions are gone. A kind of data you had limited on this phone stays limited and is listed until you lift it; everything else is decided in the iOS settings, under Puck.

The app checks its configured relay on launch and when returning to the foreground, at most once every 15 minutes. The Announcements page also has a refresh button. Notices use Chinese for a Chinese interface and English otherwise. They contain plain text and optional HTTPS links that open only when tapped. They stay outside conversation history and model context, disappear after expiry, and are hidden while the app is locked. A failed check does not interrupt chats.

## What is Puck here

A goal can have a local deadline chosen at creation or in Goals. The Feed shows one approaching or recently missed deadline with its next unfinished step. Mark the step done there, open the goal, show it again tomorrow, or hide that deadline. The card works offline when you open the Feed. On-device deadline notifications are on by default unless you previously turned them off in Feed settings. System notification permission is still required. Turn off regular check-ins for any goal you want to use deadline notifications for. iPhone schedules just the next eligible local 09:00 alert on the due date (or the day you snoozed it to). The lock screen only says to check the Feed. Completing or changing the goal updates the pending alert when the app runs. If the app stays suspended, iOS can deliver the one already scheduled.

Your server writes the Feed. The iPhone shows it, starts a look for new finds with *Look now*, and writes no post itself any more; posts it wrote earlier stay. *What the feed is about*, in Feed settings, shows and changes the server's text, the same as in the web app. While the server has none, the text that steered the phone's own posts is offered there; it counts only once you save it.

Cards an earlier version prepared for a goal or an appointment stay and include their source excerpts.

*Prepare from my chats* is on by default in Feed settings. An earlier saved choice to turn it off stays off after an update. It includes new text you send on this iPhone in unlocked chats with memory enabled. A commitment with a date can then become a question in the main chat. A card an earlier version made from a chat is shown only while its source still stands: it goes when you change the date or say you already sent the message. Turning the setting off removes these cards.

Main chat check-ins are on by default. Puck can ask about an unfinished goal due today or a dated commitment in a new message you sent in your unlocked main chat with memory enabled. It checks the original message on this iPhone. Previously saved choices still apply, including a decision to exclude chat text. You can turn check-ins off under *Feed settings → Message me in my main chat*. Answer in the main chat to continue. It waits for an idle conversation and checks between 09:00 and 20:00, at most once a day per account on this device. Checks run while the app is active and when iOS grants a background refresh. Notification permission lets the app alert you when it delivers a message in the background.

**Settings → Sources** says for your mail, calendars, contacts, messengers, connected services and for what this iPhone holds (photos, location, movement, health, HomeKit, calendar and reminders, clipboard) when Puck may read it: *Automatically*, *Only on request* or *Off*, for a group or for one of them. The server keeps the choices for all your devices ([what Puck uses](app.md#what-puck-uses)). With a server older than 1.4.0 the page says that it is too old. While Puck is closed on the iPhone, the server can [wake it with a question](hub.md#questions-to-the-iphone) by a silent push (`PuckPhoneEvents.look`); nothing that needs a yes of iOS or of the person is asked then, it fails with a sentence instead (`nm_app_is_closed`), and the location needs *Always*. What it tells by itself is below. What a shortcut says with *Tell Puck* arrives all the same (`PuckPhoneEvents.swift`, [the iPhone tells something](app.md#the-iphone-tells-something)); the page shows what still waits on this iPhone, for how long the server keeps it, and deletes it. The action needs iOS 17. What waits lies in a file that is readable after the first unlock and is in no backup. A routine that rests because of a choice says so in the list of routines (`PuckSources.swift`).

<a id="places"></a>**Places** (`PuckPlaces.swift`, [what Puck makes of them](app.md#places)). The app has iOS watch up to 20 circles of 150 metres (region monitoring) and larger moves (significant location changes). Both start the app again when it is closed, without the background mode *location* and without tracking in between. iOS notices a circle after a few minutes, and only with *Always*, *Precise Location* and *Background App Refresh*; the page *Sources* names the one that is missing. Low Power Mode switches *Background App Refresh* off for as long as it lasts: the circles stay, and afterwards iOS is asked again where the iPhone is, without telling the server. *Allow in the background* asks iOS first for *While Using* and then for *Always*. Nobody is asked before. When *Location* was taken off *Automatically* on another device, the next answer of the server stops the watching. Movement is read from the motion history of the last ten minutes at that moment (`CMMotionActivityManager`), so nothing runs for it. The names and circles lie in `puck-places.json`, readable after the first unlock. They belong to the account: another one has its own, and deleting the data of the account on the iPhone deletes them.

<a id="health"></a>**Health** (`PuckHealth.swift`, [what Puck makes of it](app.md#health)). Two observer queries, for sleep and for workouts, with background delivery (`com.apple.developer.healthkit.background-delivery`, at most hourly). iOS starts the app for them; it reads the night since six in the evening and the workouts of the last two weeks it has not told yet, and sends a few numbers, never samples. Overlapping sleep of several devices counts once, two hours awake end a night, less than two hours of sleep is none. The yes of iOS is asked for by the button *Allow in the background*. iOS never tells an app whether reading was refused, so the page says where to look when nothing comes. What was told is remembered in `puck-health.json`, as the day, the minutes and the ids of the workouts.

In Feed settings, open *Calendar changes in chat*, allow calendar access and choose individual calendars. The first read is silent. A new overlap or a start time moved by at least 15 minutes in the next 24 hours can prompt a message with the affected times, even without a prior chat request. iPhone checks timed busy events while active or during a background refresh granted by iOS. It compares times and opaque event identifiers on the device and shares the same daytime and daily message limit as chat check-ins. With conversation sync enabled, the resulting message and its times can appear on your other devices. Remove a calendar or tap *Stop watching calendars* to reset the comparison. It rests while the iPhone's calendar is not read automatically under *Sources*; without a connection the server's last answer counts.

Applied by `python scripts/rebrand.py` (idempotent; run after every upstream pull):

- **Identity.** Bundle ids `io.github.nanomuse.app` (+ `.ShareExtension`, `.AgentWidget`,
  `.FileProvider`), the app group `group.io.github.nanomuse.app`, the iCloud container
  `iCloud.io.github.nanomuse.app`, the background-task, UTType and URL-scheme ids that carry the
  bundle id. Unlike Android there is no source-package constraint on iOS, so the whole family
  moves. The URL scheme the system knows the app by is `nanomuse` (the share extension opens
  `nanomuse://share`), so a phone that also has OpenMinis installed never has
  two apps claiming one scheme. Inside the app, links stay `minis://…`: that is upstream's
  contract with its own sandbox, the system prompt and the model; a `nanomuse://` link arriving
  from the system is read as its `minis://` form (`NanoMuse/NanoMuseOwnScheme.swift`), and a
  button of ours outside the chat opens such a link through the deep-link router, never through
  the system.
- **Names.** Display name Puck, "Share to Puck", "Puck Files"; "Minis" → "Puck"
  in Swift string literals, in `Localizable.xcstrings` (keys renamed, all nine translations
  updated) and in the Info.plist usage descriptions in every language. The OpenRouter
  `HTTP-Referer` keeps pointing at OpenMinis, as on Android: it is attribution, not identity.
- **Versions.** `MARKETING_VERSION` and `CURRENT_PROJECT_VERSION` come from
  `nanomuse/version.json` like every other version here ([release/README.md](https://github.com/FelixSteindorff/PuckAgent/blob/main/release/README.md)).
- **Look.** AccentColor `#015CFB` / `#58A6FF` instead of iOS blue; the one-stroke N as the app
  icon (white tile, brand gradient; a dark tile for the dark appearance) and as the four skins of
  the in-app icon picker; the agent's header glyph 🐾 instead of ✨.
- **About.** Links to this repository and its issues, the privacy page, Puck's own tagline,
  and a Credits section: based on OpenMinis 1.13 (GPL-3.0), not affiliated with Meta.

Ours, in `NanoMuse/`:

- **Puck Server.** An e-mail address and a code sign this iPhone in to the relay ([cloud.md](cloud.md)).
  The account is stored the way a provider was, one per relay, and is never one the chat talks to:
  a 401 on refresh removes it (and keeps the account's data aside, Contract C12 below).
  Any build can point at another relay (*Use a different server*, below). Since 0.1.32 the page is the whole account: the
  password as the other way in, how much of the operator's limit is used with a link to *Models*
  when it runs low, usage by kind and by model, the devices
  holding a key, the timeline, deletion, the same sections as the phone's `CloudAccountScreen`.
- **The agent's steps, the status line.** *Settings → Appearance* keeps the tool capsules out of
  finished messages unless asked for; the typing line reads *〈name〉 is on it*, not *is thinking*.
  Both are one-line edits in upstream's `AssistantBlockView`, marked `// Puck:`.
- **The wait under the dots** (`NanoMuseWaitLine.swift`). While a step has nothing to show yet, the
  line under the typing dots says nothing for ten seconds, then *Waiting for the model, 15 s so
  far* with *Cancel* (the chat's stop).
- **The Muse shell (0.1.33; iPad too since 0.1.34).** `NanoMuseRoot` replaces upstream's
  `ContentView` at the root. Since Puck 1.2.0 that one, the classic chat list with its own list
  of settings, is out of the app: whoever had *Muse home* switched off sees the normal pages after
  the update. *Settings → Appearance* has the switch *Face and name in the chat header*. The chat's
  navigation title becomes **face · name · status line** (`NanoMuseHeader.swift`): the status
  reads *waiting for you* while a question or an approval is up, then the running tool's
  `tool_title` (the model's own words for the step, *打开携程网站*), then *writing the reply*,
  then *On it: 〈brief〉*, and nothing of the model; while a new face is being drawn it
  reads the avatar flow's line. The face (`NanoMuseFaces.swift`, the drawn face from Application
  Support, else an emoji on its colour when the desktop or the web console set one (kept in
  `avatar/emoji.json`, rendered as a still; the phone has no picker for it yet), else the dragon
  from the bundle, five moods with the breath, bob, tilt, pop and shake of
  the other clients; with Reduce Motion on the still keeps still and only the mood's crossfade
  remains) is tapped into **the agent's page**. A short clip of your own can play as the
  face instead (`NanoMuseOwnClip.swift`: *Your own clip…* under the pen on the agent's page and in
  the avatar studio, from Photos or Files; MP4 or MOV with H.264 or HEVC video, or an animated GIF,
  up to 15 seconds and 30 MB, previewed before it is used, kept on that phone only under
  `Application Support/nanomuse/avatar/own-clip.mp4` or `own-clip.gif`
  and left out of the iCloud and computer backups with its still, and *Default face* removes it;
  the section in [avatar.md](avatar.md) has the fallback rule).
  After choosing a video, the photo picker closes before the preview appears. The preview stays
  open until *Use* or *Cancel* is tapped, so closing animations cannot discard the pending clip.
  The drawer holds the sessions, search,
  a new side chat, *Pin as the main chat*, *All chats* and the Puck settings; it opens from
  the round button and, on the main chat, from a swipe in at the left edge
  (`NanoMuseEdgeSwipe.swift`, a screen-edge pan on the window, as Android's drawer on the Chat
  tab; a pushed side chat keeps the system's back swipe).
- **The agent's page (0.1.34)** (`NanoMuseAgentPage.swift`, Android `ui/profile`): the big face
  with the pen badge (*Change avatar* puts "Change your avatar to " in the main chat's composer,
  *Edit name*, *Avatar studio*), the name, *online*, and four panes, **Activity** (what you asked
  and what the agent did, from the last two days of sessions), **Approvals** (how often Puck
  asks, and the way to change it), **Daily** (the routines and the goal check-ins with their
  next run, *Manage routines*), **Soul & memory** (SOUL.md and GLOBAL.md, editable), and the
  share sheet (`NanoMuseAvatarShareSheet`, Android `ui/avatar/AvatarShareSheet.kt`).
- **The avatar, from the chat (0.1.34)** (`NanoMuseAvatarFlow.swift`, Android `avatar/AvatarFlow.kt`):
  "换成一只橘猫" / "change your avatar to a red panda" is read before the model sees it (the same
  regexes, tested in `MinisTests/NanoMuseLogicTests.swift`); four candidates come up as a card in
  the chat, picked by tap or by words (*the second one*, *第三个*, *regenerate*); then *Finalizing
  poses…*, the new face on, a line in the memory, the share card. Since Puck 1.1.0 the server's
  studio draws (`NanoMuseAvatarStudio.swift`, `/v1/me/avatar`), with the models chosen on the
  page *Models*; the phone shows and chooses ([avatar.md](avatar.md#on-the-iphone)).
- **The scheduler (0.1.34)** (`NanoMuseScheduler.swift`): routines (a label, a prompt, a time,
  daily / weekdays / once or every N hours) run as a headless turn in a conversation of their own
  (`NanoMuseHeadless`). Honestly: the iPhone runs them only while the app is open (every due
  one on becoming active, then a check every minute), and posts a local notification at each
  due time (*Check-in: 〈goal〉. Open to run it*) whose tap opens the conversation. The
  `BGAppRefreshTask` it asks for when it goes to the background
  (`io.github.nanomuse.app.scheduler`) never runs a routine: when iOS grants it, the handler
  posts the reminder for whatever came due and asks for the next slot, nothing more. Every piece
  of copy about routines says so. *Settings → Puck → Scheduled tasks* lists them all, the
  goal check-ins and the feed's included.
- **Goals (0.1.34)** (`NanoMuseGoals.swift`, Android `goals/`): *Create a goal › category* sends
  the opener to the main chat with a system addendum for a few turns; the model's
  ` ```nanomuse-goal ` block becomes the goal and its check-in routine, ` ```nanomuse-goal-update `
  blocks move the progress; cards in the chat (*Goal created*, *Goal update*), the Goals room
  with progress, steps, pause / check now / done / delete, and the routines beneath.
- **Feed (0.1.34)** (`NanoMuseFeed.swift`, Android `feed/`): a daily routine writes a few short
  posts from the memory, the diary and the goals into `feed/<day>/<n>.md` with front matter; the
  ` ```nanomuse-feed ` fence is how the model hands them over. The Feed room shows them by day, a day's newest batch first,
  *Reply* and *Discuss in a new side chat* make the next message an answer to the post ([Replies](#replies)). The server writes the feed now; the iPhone no longer writes posts itself. **Ideas** gained *Create routine* (scheduled at the idea's time, the
  editor opens) and *Start goal* beside *Send to chat*.
- **First run and settings (0.1.34)** (`NanoMuseFirstRun.swift`, `NanoMuseSettings.swift`,
  `NanoMuseCoding.swift`, `NanoMuseSystemFiles.swift`): the pages of the first run
  (welcome → sign in → a password once for a fresh account → notifications → meet
  〈name〉). *Settings → Puck*: the account, **Coding agents**
  (Cursor / Codex / Claude Code sessions on the computers of the account over the hub's
  `coding.*` actions, a message to any of them), **Scheduled tasks**, **System files** (SOUL,
  GLOBAL, the diary, the feed's instruction, the routines' schedule, *Import memory* from another
  assistant), Connectors, Data controls, the two shell switches.
- **Connectors** (`NanoMuseServerConnectors.swift`): the page lists the server's catalogue, the
  services at home included, and connects them **for the server** (`connector.` calls in
  [hub.md](hub.md)). The vendor's sign-in page opens in the app and comes back to
  `http://localhost:54546` on the phone, which hands the address on; the token never reaches the
  phone. Slack takes only https addresses and is connected in the web app.
- **Data controls** (`NanoMuseDataControls.swift`): what the relay's record holds of the account
  (turns, pictures, how long this relay keeps a turn; relay 0.29), the
  privacy page and one deletion with a confirmation that removes it. From 1.0.7 the phone takes part in the
  record itself ([cloud.md](cloud.md#the-record)): the face's clips travel with the
  face through the profile's `clips` (`NanoMuseProfile.swift`: a clip drawn here is put up for
  the other devices, theirs land in the motion folder, so a face is animated once per account).
  **What happened around a turn** (relay 0.31; `NanoMuseClientEvents.swift`, `NanoMuseFeedback.swift`,
  `NanoMuseGateEvents.swift`): while signed in, the phone sends short records
  (`POST /v1/events`): what the permission check decided on each `apple-*` command and how its
  sheet was answered, a turn stopped by hand or ended in an error, and the two thumbs under the
  newest reply and the one question after a Stop (*Why did you stop it?*, five one-word answers
  and *Skip*; both sit above the composer; a routine's or another device's turn is not asked
  about). Codes and numbers only: the command's name, its class, who answered, how long; never
  its arguments or any words of the conversation ([cloud.md](cloud.md#client-events)); *Data
  controls*' delete removes them with the turns. **Reach** (`NanoMuseReach.swift`): a sheet per device
  of the account (open a link, send a note, a shell line, a screenshot) over the hub.
  **A task for another device** (`NanoMuseDeviceMention.swift`, `NanoMuseRemoteApproval.swift`):
  a message that starts with `@〈device〉` goes to that device's Puck as a hub `task` (the `@` menu
  lists the online devices above the files when the `@` opens the message). While it runs, the
  reply is drawn in the chat (`NanoMuseDeviceReply.swift`): "〈device〉 is working…", each step as
  a capsule, what that Muse says as it comes, the answer in place at the end; the chat is busy
  meanwhile, its stop ends the task there too, and a line queued meanwhile goes when it ends.
  A timeout or disconnect marks unfinished steps failed; Stop cancels them. A final answer
  does not mark a step successful unless its result arrived. When a step
  there needs a yes, the `approval` event is answered here, where the task was typed
  ([hub.md](hub.md)), on a card with *Yes* and *No*. No
  answer within the time the other side names (180 seconds when it names none) is a no, and a
  question the person at the other device answered first (`approval_result`) leaves the card
  without an answer from here. The card is a sheet at the root, so one already open (Settings,
  the studio) covers it until it closes. Up to 1.0.3 the phone declined every such question.
- **When the provider cannot be reached** (`NanoMuseProviderReach.swift`,
  `NanoMuseProviderReachCard.swift`): a failed turn whose error is the transport's (*Could not
  connect to the server*, *A server with the specified hostname could not be found*, a TLS or
  timeout line) or OpenAI's *region not supported* shows a card instead of the red banner: what
  happened, what helps (a VPN, another provider with a key
  of your own), *Try again*, the raw line behind *Details*. The phone calls no provider any more,
  so these cards belong to chats from before 1.2.0: the failed turn's line (`nm_reach:`) is stored
  with the message, and an expired ChatGPT sign-in still reads *Sign in again*, a spent plan window
  *The ChatGPT plan has nothing left for now* with OpenAI's sentence and the reset time. The same
  kinds and lines as Android's `ProviderReach`.
- **When the relay refused a turn** (`NanoMuseRelayRefusal.swift`,
  `NanoMuseRelayRefusalCard.swift`): also from before 1.2.0, a refusal of Puck Server is stored as an
  `nm_relay:` line, and the card shows one plain sentence in the phone's language and the button
  that fits, never a status code or the relay's JSON. The sentence is `NanoMuseCloud.describe`'s,
  the same the sign-in and account pages use, in all nine locales.
- **The allowance in the chat** (`NanoMuseAllowance.swift`, `NanoMuseAllowanceCard.swift`): at
  80 % of the limit (`spend.warn` from `/v1/me`) one line sits above the composer in
  `NanoMuseChatCardsHost`, how much of the limit is used, once per limit (a raised one says it
  again), waved away with the ×. A refused answer is shown like any other refusal, above.
- **The provider catalogue** (`NanoMuseCatalogue.swift`): the bundled
  `NanoMuse/Resources/providers.json` (`node scripts/providers-json.mjs` keeps it current, `--check`
  in CI) names the vendors on the cards about a failed answer. A key of your own is entered under
  *Settings → Models* and kept on the server ([own-key.md](own-key.md)).
- **No provider is asked from the phone** (`NanoMuseProviderFile.swift`,
  `NanoMuseOldProviders.swift`, `NanoMuseProxyRemains.swift`): the server asks the providers for
  their models. The clients for Anthropic, OpenAI, Gemini, OpenRouter, xAI and Kimi, their sign-ins and
  the pages for them are gone from the app, and so is the HTTP proxy for such requests. Its address, user name and password are
  deleted at every launch. A file with a provider's settings, shared to Puck or opened with it, is
  not taken over: the app says that providers are set up under *Models* and offers to open the
  page; the file goes neither into the chat nor into the app's storage. Providers in a restored
  backup are handed to the server as an earlier version's were, now or when it can be reached
  again: what the server has is not overwritten, and what was removed there does not come back.
  A key in this iPhone's keychain is deleted only together with its provider, when you delete that
  under *Old providers on this iPhone*.
- **The phone's chrome (0.1.35)** (`NanoMuseChrome.swift`, `NanoMuseAppearance.swift`, Android
  `ui/chat/MuseHeader.kt` and `ui/settings`): the Muse header (the face disc, the name pill with
  the live status line under it, round drawer and ••• buttons) on the chat and on Feed, Ideas,
  Goals and Library; the side drawer after Android's; the agent's grey bubble for its replies
  (`NanoMuseAssistantBubble` in `NanoMuseChatCards.swift`); the agent page's toolbar as round
  buttons; *Settings → Puck* rebuilt as Muse cards in the Android order
  (`NanoMuseSettingsHomeView`: Models, Avatar, Computers, Appearance (avatar size,
  the steps, the theme), Notifications, Account, Coding, Scheduled
  tasks, Shared folders, Chat files, System files, Version). A `nmOnChange` helper keeps
  `onChange` on iOS 16, the app's deployment target. *New Chat* in the ••• menu, ⌘N, the
  *Context Full* alert and the refusal cards all post upstream's `.newChatRequested`;
  `NanoMuseHomeView` answers it with a fresh draft side chat, the same as the drawer's new chat
  button (1.0.2 had no listener there, so the entry did nothing, #392). Since Puck 1.2.0 it also
  answers the menu under the app's icon on the Home Screen (*New Chat*, and one that listens or
  opens the camera) and *Move to…* over something shared, which only the classic list did.
- **Motion clips (0.1.35)** (`NanoMuseAvatarMotion.swift`; Android `avatar/VideoGen.kt`, `avatar/AvatarMotion.kt`): a drawn
  face gets four short clips (idle, working, waiting, happy), since Puck 1.1.0 made by the
  server with the video model chosen on the page *Models*, kept per
  device under `avatar/motion/`; the face plays them with an `AVQueuePlayer`
  and an `AVPlayerLooper` (suspended in the background), the dragon's clips come from the bundle.
  The avatar studio has *Make / Redo clips*.
- **Version, the feed's first day (0.1.35)** (`NanoMuseUpdateCheck.swift`): the Version row shows the installed build and the latest release
  (`releases/latest/download/index.json` first, GitHub second, a day's cache that ends with another version or build: *Latest 1.3.0. You have it*
  / *You have a test version, 1.2.0 is published* / *1.4.0 is out. It comes through TestFlight* / *Could not check. Tap to try again*). A Notifications page joined the
  first run. The feed's intro card and first day of that version are gone: the server writes the feed.
- **The composer (0.1.38, 0.1.40)** (`NanoMuseShell.swift` → `NanoMuseHomeView.body`,
  `NanoMuseChatModifiers.swift`, `NanoMuseComposerField.swift`, `NanoMuseComposerWatch.swift`,
  `NanoMuseComposerCheck.swift`, the `// Puck:` lines in `Views/Chat/AIChatView.swift`). Four
  releases reported a chat with no input field (0.1.36 and 0.1.37 on the maintainer's iPhone after
  the first conversation's naming, 0.1.39 on the iPad), and the 0.1.37 watchdog, the 0.1.38 native
  field and the 0.1.38 fail-safe (a second host when the overlay reported nothing) were all written
  against screenshots of a composer that was, in fact, there. What the maintainer saw in the end:
  the field shows when the app opens and is gone for good once the keyboard has been dismissed; the
  0.1.36 screenshot has the top edge of the composer peeking out above the bottom bar. The shell's
  bottom bar was a `safeAreaInset` on the `NavigationStack`'s ancestor, hidden while the keyboard is
  up; the chat respected that inset at launch and no longer after the bar had left and come back,
  so the whole chat ran under the bar and the composer, bottom-aligned, laid out, healthy by every
  measure the watchdog had, sat behind it. Since 0.1.40 the **bar is never an inset of the chat's
  ancestor** (a `VStack` row in 0.1.40; bottom padding of the bar's height on the chat layer from
  the floating pill bar to 1.0.3; since then the bar's height reaches the chat as an environment
  value, `nmBottomOverlay`, and the chat stands its composer that much above the bottom). From
  0.1.40 to 1.0.3 the composer column (the cards, the tool strip, the input bar) was a row under a
  shorter message list, which left a plain canvas behind the pill bar's glass; **since 1.0.4 the
  column is a layer over the list's bottom edge again**: `NanoMuseComposerHost` is a `ZStack`, the
  list keeps the chat's full height and is passed a bottom inset of the column's measured height
  plus the bar, so the rows scroll under the column and the bar and the last row stops above the
  column at rest; the `/` and `@` popup shares a `VStack` with the column and so stands on its top
  edge by layout. Behind the composer pill, Android's rounded vignette (`NanoMuseComposerVignette`):
  once the list is scrolled away from the latest row, a 90 pt rounded halo of the canvas colour
  follows the composer pill's 26 pt contour and fades to clear in the gap above the bar so the
  glass keeps its rows without a solid rectangular strip. There is no second host to
  switch to. The watch stays as the last net (a column that detaches or measures 0
  while the chat is on screen is rebuilt through `.id(rebuildTick)`, at most twice per appearance so
  a mis-measured healthy composer cannot take the keyboard away repeatedly), and it keeps what it
  sees: **Settings → Appearance → Composer check** draws a red frame around the column (the probe
  view in its background) and writes a report (the window and its safe area, the column's frame,
  every UIKit ancestor of the probe with its frame, hidden flag and alpha, the text fields and
  collection views in the window, the watch's events) with a *Copy* row for a bug report. That
  page is the view hierarchy a device can give without a Mac. The pill's field is SwiftUI's own
  `TextField(axis: .vertical)` with `@FocusState` and `lineLimit(1...6)`, not upstream's
  `UIViewRepresentable` text view. What the representable did and the native field does not: an
  image pasted straight into the field (the plus menu has *Paste image* when the pasteboard holds
  one), the select-and-replace capture for the correction learner, the exact caret for the `@` menu
  (now the end of the text), swipe-to-send on texts estimated longer than six lines, and hardware
  arrow / Tab navigation of the popups on iOS 16 (iOS 17+ has them via `onKeyPress`). Return on a
  hardware keyboard sends, Shift+Return breaks the line, the on-screen Return follows *Settings →
  Appearance → Return Key*; dictation still ends in *Back to typing*.
- **The launch screen (0.1.38)** (`NanoMuse/NanoMuseLaunch.storyboard`,
  `NanoMuse/NanoMuseLaunch.xcassets`): the mark on the system background, no words, light and
  dark. Upstream's storyboard stays in the tree; `scripts/rebrand.py` points
  `INFOPLIST_KEY_UILaunchStoryboardName` at ours. iOS caches launch screens per install: after
  an update the old one can show a few more times, a reinstall shows the new one at once.
- **Side chats and presence (0.1.38, Contract C9)** (`NanoMuseSync.swift`, `NanoMusePresence.swift`,
  `NanoMuseSyncSettings.swift`, `NanoMuseFromDeviceCaption.swift`): *Data controls → Also sync
  side chats* is on by default for each device. Turning it off limits sync to the main chat
  (`scope=main`) and ignores incoming side chats. Turning it back on pulls once from
  `since=0&scope=all&tail=300` (idempotent by `mid`) and the side chats go up with the next push;
  turning it off narrows the traffic again and deletes nothing. A table's first pull is
  `since=0&tail=300`: the newest 300 texts, not the whole history. Presence: `POST
  /v1/sync/working {cid, working}` after the user line is pushed and after the turn's end is;
  the hub's `working` frame and `/v1/sync/state`'s `working` list fill a map that expires after
  ten minutes, and the chat shows *〈device〉 is working…* under the last message when it is
  another device's user line (`ChatMessage.nmWorkingDevice` holds the sentence; with the frame's
  `state` and `detail`, relay 0.31, it reads *〈device〉 is working: 〈step〉* or *〈device〉 is
  waiting for you*, `NanoMusePresence.sentence`). A remote user line as the tail is
  never this phone's interrupted turn: `recheckCanResumeFromHistory` leaves `canResume` off for
  it, so no banner, no Resume, nothing re-sent.
- **Sign-in and the relay (0.1.38)** (`NanoMuseCloud.swift`, `NanoMuseCloudView.swift`,
  `NanoMuseRelayPicker.swift`): on a server that sends SMS, a phone number with a country code other than +86 is told
  *Text-message codes reach mainland-China numbers only. Use an e-mail address instead.* before
  the code is requested, and the relay's `phone_region` error reads the same. *Use a different
  server* on the sign-in page opens a sheet: the address, *Check* (`GET /healthz`), *Use this
  server*. Switching servers clears the previous code and resend timer, then loads the new
  server's settings. Request a new code from the selected server. The check requires a healthy
  JSON response with the relay version. It does not test sign-in.
  If the check passes but the sign-in sheet reports HTTP 404 or 405, check the
  displayed host and port and whether the server accepts POST requests under `/v1/auth/`.
  HTTPS is required unless the host is on one's own network, judged by one rule
  (`NanoMuseHosts.isLocal`, Android's `LanOnly`): the address is
  parsed first, so `10.foo.example.com` is a public name; the private ranges, the carrier-grade
  `100.64/10` Tailscale hands out, loopback, link-local, IPv6 ULA, `localhost`, a name without a
  dot and the suffixes `.local`, `.lan`, `.home`, `.internal`, `.home.arpa`, `.localdomain`,
  `.ts.net` count as one's own. Signed in, the account page shows *Server:
  〈host〉* with *Change*, which signs this phone out first: a key belongs to the relay that
  issued it.
- **One account's conversations, not the last person's (0.1.39, Contract C10)**
  (`NanoMuseSync.swift`, `NanoMuseShell.swift`): a conversation belongs to the account that first
  pushed or pulled it: the sync table that maps it is that account's, and every account that has
  synced on the phone keeps its table (`nanomuse-sync-accounts.json`, keyed by the relay's opaque
  `account.id`, never the phone number or e-mail). Signed in, the chat lists and the Chat tab show
  the account's own conversations and the ones no account has synced yet; another account's stay
  on the phone, hidden, and are never pushed under the signed-in account; an unowned one becomes
  the account's with its first push. Signing in as a different account than last time starts
  that account's cursor over (the `tail=300` pull) and forgets presence; signing back in as the
  first account brings its conversations and its main chat back. Signed out, everything on the
  phone shows and nothing moves. The agent's name and look already follow the account; the local
  memory files do not yet.
- **Nothing of one account for the next (0.1.40, Contract C12)** (`NanoMuseAccountData.swift`,
  `NanoMuseSignOutSheet.swift`): every chat has an owner row (`nanomuse-owners.json`), synced or
  not, and the lists, the Chat tab, the Library, *Today's chats*, the Siri shortcuts and the
  push show the signed-in owner's only; signed out, only the chats made while signed out. A
  sign-out (here, everywhere, *Use a different server*) is a sheet with one switch, *Keep this
  account's chats on this device*, off by default: off, the account's chats, memory, feed, goals,
  routines and face leave the phone (its sync table too, so a later sign-in never tombstones
  them on its other devices); on, they are put aside under `MinisConfig/nanomuse/accounts/<hash>/`
  and come back with the account. Signing in as another account goes through the same path.
  *Delete the account* removes all of it from the phone and the account from the relay. What your own
  server keeps stays there; the question before it says so and where to delete it. A key the relay refuses on a refresh
  (`401 bad_key`: revoked from another device, a relay reset) takes the *keep* path instead:
  the data goes aside, the key goes, and the sign-in form says *Your sign-in on this phone was
  ended. Sign in again to continue; your chats are kept on this device until then* until the
  next sign-in (`NanoMuseCloud.signInEnded`); only `401 account_deleted` deletes
  (`NanoMuseAccountData.keepOnRefusedKey`, tested in `NanoMuseAccountsTests`). The relay's key is saved on this
  device only (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`, never iCloud Keychain); a
  fresh install with no marker, no provider and no chat sweeps the device-only Keychain items a
  previous install left. The full table is [sync.md](sync.md).
- **The audit's small things (round 9)** (`NanoMuseCloudView.swift`, `NanoMuseFirstRun.swift`,
  `NanoMuseAvatarFlow.swift`, `NanoMuseDevicesSection.swift`, `NanoMuseShell.swift`): the
  sign-in sheet opens with the app's mark above the field, the field says *E-mail address*, or *E-mail or mainland China
  phone number* on a server that sends SMS, and there a number with another country code gets *Text-message codes reach
  mainland-China numbers only…* under the field while it is typed, not after a tap; the footer
  carries Android's fine print (what the relay keeps: an account id, a masked identifier, usage
  counts, the agent's name and look) and links the privacy policy, not the GitHub page. The
  Notifications page of the first run shows the mark, as the welcome and sign-in do. After a
  new face is picked with a video model set, the reply says the four clips follow in the
  background (Android's sentence). In the account's Devices list an offline device shows when
  it was last seen and a tap on an online one opens the main chat with `@〈name〉 ` in the
  composer (the Reach sheet's *Ask this device*). `NanoMuseRoot` draws nothing until it knows
  whether the setup is due, so a fresh install never shows the shell for a frame before the
  welcome page.
- **The audit's second pass (round 10)** (`NanoMuseHub.swift`, `NanoMuseDevicesSection.swift`,
  `NanoMuseScheduler.swift`, `NanoMuseSync.swift`, `NanoMuseAccountData.swift`): the hub client
  reads the relay's close codes ([hub.md](hub.md)): 4001 and 4002 end the attempts until a new
  sign-in and the Devices row says *Sign in again*; 4003 waits 30 s; a close with the reason
  `hub_paused` waits two minutes and the row says *Paused by the relay*; everything else keeps
  the 1 → 30 s backoff and reads *Reconnecting…*. An `open` call from another device opens
  `http` and `https` links only, so a `tel:` or another app's scheme is refused with `usage`;
  a call's timeout timer ends with its answer. A one-off routine made after its time of day
  runs the next day instead of never. The sync side tables (`nanomuse-sync-accounts.json`,
  `nanomuse-owners.json`) use the default data-protection class like the chats themselves, and
  when the file is there but cannot be read (the phone locked, the app woken in the background)
  the store waits for the next call rather than starting empty and writing that over every
  account's table.
- **The audit's third pass (round 11)** (`NanoMuseHub.swift`): a relay `error` frame about one frame
  (`too_large`, `rate_limited`, `bad_frame`) while the socket stays open is logged and the
  Devices row keeps saying *Connected* instead of showing the relay's sentence until the next
  reconnect. The header's name and status lines (`NanoMuseNamePill`, `NanoMuseHeaderTitle`) and
  the height reserved for the pill follow Dynamic Type up to 1.35 times their base
  (`NanoMuseHeaderMetrics`); the side drawer measures its width from the window it is in
  (`GeometryReader`) rather than `UIScreen.main`, so an iPad window narrower than the screen gets
  a drawer that fits; the model pickers' rows carry the *selected* trait for VoiceOver and the
  tick is not read as a symbol name.
- **The audit's strings and layout pass (round 10)** (`NanoMuseChrome.swift`,
  `NanoMuseFirstRun.swift`, `NanoMuseProviderReachCard.swift`, `NanoMuseSystemFiles.swift`,
  `*.lproj/InfoPlist.strings`, `Localizable.xcstrings`): `NanoMuseFlowLayout`, a wrapping row
  (iOS 16 `Layout`), holds the buttons under the
  provider card, so *Try again · Add a key of your own* fit an iPhone SE and a large text size instead of being cut off at the
  right edge; a setup page's fine print is one paragraph with *Learn more* at its end. The
  permission prompts for NFC, Bluetooth and Face ID are in all nine languages (they fell back
  to the English `Info.plist` text; since 1.2.0 the app asks for neither NFC nor Bluetooth), and the local-network prompt describes this app, not a
  virtual machine. In 简体中文 the relay is *Puck Server* everywhere, as the Settings row
  that the sentences point to is named (it was *Puck Server* or *Puck 云端* in 16 places).
  HEARTBEAT.md renders each routine's cadence with the Routines list's words (*Daily · 08:00*,
  *Checks every 6 hours*) instead of English *daily*, *once*, *every 6 h*; the memory import
  prompt follows an in-app language change.
- **The audit's follow-ups (round 11)** (`Localizable.xcstrings`,
  `NanoMuseFeed.swift`, `NanoMuseAppearance.swift`, `MinisTests/NanoMuseCopyTests.swift`): no sentence a person reads
  carries a dash any more, in any of the nine languages: 73 keys were rewritten as two
  sentences, a comma, a colon or a middle dot (*Before we start, what should I call you?*,
  *Sign in · free*, *Done. My new look is on.*), the rows of HEARTBEAT.md and the diagnostics
  report with them, and ten keys nothing referenced were dropped; upstream OpenMinis keys are
  not ours and stay. 繁體中文 says *Puck Server* as the other languages do, Russian says
  *Эл. почта*. `NanoMuseCopyTests` reads the catalogue and the `NanoMuse/` sources on the Mac
  and fails on a dash, an exclamation mark or a translated relay name in our keys. `Retry-After` from a
  plan's 429 reaches the reach card, so *Resets in …* shows for a ChatGPT or Claude plan. A
  post's detail rows are a `Grid` whose label column takes the longest label; the avatar size
  is a menu, not five segments.
- **The third audit: the version row (1.0.x)** (`NanoMuseUpdateCheck.swift`,
  `MinisTests/NanoMuseLogicTests.swift`): the download index at `releases/latest/download/index.json` is
  `{"releases": [{"tag": "v1.0.0", …}, …]}`, newest first, and that is what the row reads now,
  as Android's `UpdateCheck.parseIndex` does; the shapes the row used to look for (`ios.version`,
  `latest`) were never written, so on a phone that cannot reach GitHub the row always said *Could
  not check*. A release found through the index leads to `releases/latest/download/`; one found through
  GitHub leads to its release page. `parseIndex` and `parseGitHubLatest` are pure and tested.
- **The third audit: the sign-in sheet (1.0.x)** (`NanoMuseFirstRun.swift`): *Sign in · free* on
  the welcome page opens the account page as a sheet; once the code or password goes through, the
  sheet closes on its own (`nmOnChange` on the signed-in state) and the setup is on its next page,
  the password or the notifications. Before, the sheet stayed open on the signed-in account page, with
  its Devices and sync rows, and the person had to swipe it away to find the setup had moved on.
- **The third audit: Chinese words (1.0.x)** (`Localizable.xcstrings`, `NanoMuseShell.swift`,
  `NanoMuseAccountView.swift`, `MinisTests/NanoMuseCopyTests.swift`): the Chinese copy says what
  Android says. The agent is 智能体 (繁體 智慧體) in the 19 keys where it was still "agent" in
  English (the system files' notes, the routines, *About the agent*, the avatar's failure line) or
  代理, which means a proxy; the relay is 中继 / 中繼 in the seven
  relay sentences that said 中转 / 中轉 (*The relay says*, *Paused by the relay*, the paused
  sign-ups, allowance, sync and hub, the private relay); *Hands* stays in English as Android's
  设置 → Hands does; the chat tab has its own key, `tab.chat` (聊天, Android's `nm_tab_chat`),
  instead of upstream's *Chat* (闲聊), and the account page's usage rows say 对话 for the chat
  kind (`models.slot.chat`, Android's `nm_usage_kind_chat`). `NanoMuseCopyTests` fails on
  "agent" in a Chinese value, 代理 where the English says agent, 中转 and 双手.
- **The bottom bar is a floating pill** (`NanoMuseShell.swift` → `NanoMuseBottomBar`,
  `NanoMuseTones.tabIndicator` / `tabIndicatorGlyph` in `NanoMuseFaces.swift`; Android's
  `MuseBottomBar`, #329 by @Ichiro786): the five tabs sit in a `Capsule` 12 pt above the bottom
  safe area, as wide as the composer above it (the same 16 pt margins; 420 pt at most on a compact
  width, which no phone reaches; on a regular width, the iPad, it is the chat column's width less
  the margins, 728 pt, as the composer is, see the column note below), icons only, with the five
  tab shapes aligned to Android's `MuseBottomBar` (`bubble.left`, `doc.text`, `lightbulb`,
  `checkmark.square`, and the three-shape `Category` glyph for Library) and the same accessibility
  labels and selected trait as before. The pill is `.ultraThinMaterial` under the shell's surface tone at 55 percent opacity (the
  tint carries the contrast, the material carries the blur, as Android's 55 percent surface over its
  backdrop blur) with a 1 pt `NanoMuseTones.hairline` edge; the old full-width strip and its hairline
  on top are gone. The five tabs share the pill's width equally, each slot tappable across; the
  current one shows the filled symbol in `tabIndicatorGlyph` on a 60 by 46 pt capsule of
  `tabIndicator` (the chat's ink: black with a white symbol in light, white with a black symbol
  in dark, as Android's `MuseBottomBar`) that slides to the tab tapped next with a spring
  (`matchedGeometryEffect`; with Reduce Motion on it moves without the spring); the others show
  the outlined symbol in the secondary colour. The bar
  still leaves while the keyboard or the chat's voice panel is up. Layout: the pill lies over the
  rooms and the chat in a `ZStack` aligned to the bottom. The chat gets the bar's height (70 pt: 46
  plus 6 above and below plus the 12 pt gap) as the `nmBottomOverlay` environment value, stands its
  composer that much above the bottom and scrolls its rows under both (the composer note above);
  nothing is an inset of the `NavigationStack`'s ancestor. The rooms, plain SwiftUI scroll views,
  take the same height as a `safeAreaInset`. Either way the glass has the transcript or the room
  behind it to blur; up to 1.0.3 the chat was padded above the bar instead, and over the plain
  canvas the pill read as a white one (seen on the iPad on 1.0.3).
- **The chat is monochrome** (`NanoMuseTones.ink` / `onInk` / `agentPill` in `NanoMuseFaces.swift`,
  `NanoMuseHeaderScrim` in `NanoMuseHeader.swift`, `NanoMuseComposer.swift`,
  `NanoMuseChatCards.swift`, and `// Puck:` lines in `Views/Chat/ChatMessageViews.swift` and
  `Views/Chat/AIChatView.swift`; Android's #331 by @Ichiro786). With the Muse shell on, your
  messages are pills in the ink colour with text in the canvas colour: black with white text on
  the white canvas in light, white with black text on the black canvas in dark, no blue and no
  grey. The agent's replies sit in a pill a shade off
  the canvas, `#F2F2F7` in light and `#1C1C1E` in dark, in the theme's text colour; code, tables
  and raw markup stay bare as before. The send arrow in the composer pill is a 30 pt disc of the
  same ink with the arrow in the canvas colour (a faint wash of the ink and a 40 percent arrow
  while there is nothing to send), and the stop square while the agent answers sits on the same
  disc; the composer pill itself keeps its grey. The scroll-to-latest
  disc under the list is the same ink with the chevron in the canvas colour; the walk-back
  button above it keeps its light disc. The header over the main chat is no longer a blur: a
  scrim of the canvas colour from 80 percent at the top edge, 35 percent a little past the
  middle, to clear at the bottom, so the conversation scrolls under the face and dissolves
  instead of stopping at a line, and while the list is scrolled away from the latest message a
  second fade in the full canvas colour comes in over 250 ms from the top edge (the shell's
  `safeAreaInset` background, bound to the main chat's `isNearBottom` the way the header binds
  its mood). A queued message keeps upstream's dashed outline and grey text, the *From {device}*
  caption and the attachments stay outside the pill, and the long-press preview is the opaque
  card it was. Side chats pushed from the drawer keep the system bar for the back button and
  the title, but since 1.0.4 the bar's own background and hairline are hidden and the same
  scrim stands behind it (`NavBarStyleModifier` in `AIChatView.swift`, switched on by the
  `nmSystemBarScrim` environment value the shell sets on the pushed chat; up to 1.0.3 the bar sat
  on `.ultraThinMaterial`). The rooms since 1.0.4 stand on the chat's canvas, white and black,
  as Android's tabs and [design.md](design.md): Ideas as plain rows with a hairline under each,
  Goals with its cards outlined by a hairline, Library as a plain list; only the Feed keeps the
  grey page its white cards sit on, as Android's FeedTab does. Written on Linux without a Mac:
  the iOS check compiles it, and no device has shown it yet.
- **The iPad's chat is one column** (`NanoMuseColumn` in `NanoMuseShell.swift`; the
  `maxContentWidth` line and the composer's frame in `AIChatView.swift`, the agent's pill in
  `NanoMuseChatCards.swift`). 1.0.3 on an iPad in portrait showed three widths: upstream caps
  the message list and the composer at 900 pt on a regular width, so the composer ran across
  the 768 pt window, the pill bar sat 420 pt wide under it, and the agent's replies stayed in
  their 340 pt pill at the left edge. On a regular width size class the list, the composer and
  the pill bar now share one centred column of 760 pt, the web console's chat column
  (`max-w-[760px]`); the rows keep their 16 pt padding inside it, the composer and the pill bar
  are both the column less the margins, 728 pt, so their edges meet the bubbles' and each other's,
  and the agent's pill grows to 600 pt, the web's wide value. A compact width, every iPhone and
  a narrow Split View pane, is unchanged. The cells of the message list are hosted by
  `UIHostingConfiguration`, which does not carry our environment objects but does carry the
  size class from the cell's traits; the agent's pill reads it from there. In 1.0.4 the
  agent's rows alone padded outside the column, so their pill began 16 pt left of the
  composer's edge; the three assistant cells in `CollectionViewMessageListV3.swift` (header,
  block, footer) now pad inside it, as the user's rows always did.
- **The rows pass under the header.** The shell measures its Puck header and hands the height
  to the chat as the `nmTopOverlay` environment value (`NanoMuseChatModifiers.swift`); the
  message list ignores the container safe area at its top and keeps its rows down by that much
  (`topOverlay` on `CollectionViewMessageListV3`, added to `contentInset.top`), the way it
  already runs under the composer and the pill bar. So the rows scroll under the face and the
  scrim behind the header fades them, as on Android. 1.0.3 and 1.0.4 had the header as a
  `safeAreaInset` and nothing more, which is enough for a SwiftUI `ScrollView` but shortens a
  UIKit view: the list ended under the header and the rows were cut at a hard edge there,
  with the scrim fading nothing. A pushed side chat, which keeps the system bar, has the value
  at 0 and instead runs its content up under the bar the way upstream's iOS 26 layout does
  (`NavBarStyleModifier`); the bar is UIKit's, so the list's own inset adjustment keeps the
  first row below it, and its rows fade under the scrim behind the bar too.
- **The feed is written quietly, and a routine speaks first** (`NanoMuseRoutineWakes.swift`;
  `NanoMuseSync.shows`, `NanoMuseHeadless.run`, the `nmRoutine` spots of `ChatModels.swift`,
  `AIChatViewModel.swift`, `AIChatViewModel+Persistence.swift` and `ChatMessageViews.swift`).
  Up to 1.0.4 the daily feed was a conversation titled *Feed* in the drawer, with *Write
  today's feed.* as a bubble in the person's voice and the model's answer under it, and every
  routine the person set up began its turn the same way. The feed's conversation is the agent's
  working room now and the lists leave it out (`shows` says no to it, as it does to another
  account's chats); the posts arrive in the Feed room as before. A routine's turn is marked as the
  routine's: the row that carried its prompt is one quiet line, *Routine · 〈label〉 · 08:00*
  (`NanoMuseRoutineWakeRow`, kept under the row's id so it stays after a reload), and the model
  gets a one-turn addendum (`NanoMuseSessionAddenda`) saying the person did not type it, so it
  opens with the result instead of thanking them for asking. The prompt's text is unchanged, so
  the turn runs as it did.
- **The fourth audit (1.0.x)** (`*.lproj/AppShortcuts.strings`, `NanoMuseChrome.swift`,
  `NanoMuseShell.swift`, `NanoMuseAgentPage.swift`, `NanoMuseHub.swift`,
  `NanoMuseBackgroundSettings.swift`, `Localizable.xcstrings`): the Siri phrases are in all nine
  languages (they were in English and the two Chinese tables; a phone in Japanese, Korean, German,
  Spanish, French or Russian got the English ones). The Muse pages' titles and the agent's name in
  the drawer and on the agent's page follow Dynamic Type, capped at 1.35 times their base as the
  header's lines are (`NanoMuseHeaderMetrics`); before, they were fixed at 17 and 24 pt. *Create
  routine* on an idea opens the routine's editor as it was meant to: the shell owns that sheet
  now, where before the Goals room was asked to open it and that room is not on screen while the
  Ideas room is, so the routine was made at the idea's time and nothing opened. *Background &
  notifications* says what the phone does: a notification is a routine's reminder or a note from
  another device, and Background App Refresh lets iOS post the reminder, never run the routine
  (the page used to say the app got slots to finish a routine). A failure from the hub or a
  computer (*Coding agents*, the Reach sheet, an `@device` message) is one sentence in the phone's
  language from the hub's code, as Android's `HubErrors.describe` (`NanoMuseHubErrors`): *That
  computer is offline.*, *The computer did not answer in time.*, *The computer runs an older
  Puck that does not know this action.*; before, the English line the relay or the runtime
  sent was shown as it came. The Library's and the account page's segmented pickers and the •••
  menus of a goal, a routine and a feed post carry a VoiceOver label.

## Replies

A message can answer another message of the chat or a post of the Feed (`PuckReply.swift`).

- **On a message**: *Reply*, right after *Copy* in VoiceOver's actions, and in the menu of a long press.
  The keyboard opens, and the message field says in its name what is answered: *Message, Reply to Puck:
  "…"*. The same line stands above the field; the button there is *Do not send as a reply*, and the text
  you wrote stays.
- **On a post**: *Reply* goes to the main chat. VoiceOver says so when you were in a side chat before. A
  text you had begun there stays. *Discuss in a new side chat* opens one, named after the post. Nothing
  is sent before you send it. *Saved posts* have *Reply* too.
- **A sent reply** says first what it answered, then your words. *Copy* gives your words only.
- **A voice message** can be a reply: choose *Reply*, then record.
- **Puck gets the words of what you answer** from the server's own copy; what counts as an answer to an
  open question is in [app.md](app.md#replies). A server from before 1.2.0 does not know replies: the
  app says that the server is too old, and the message is kept for *Retry*.

## Voice messages

A voice message is a recording whose words your server recognises; what happens to it there, how long
it stays and what counts as your words is in [app.md](app.md#voice-messages). The button stands in the
message field once *Recognising speech* is chosen under [Models](models.md#speech).

- **Hold** the button to record and **let go** to send. **Slide up** to lock the recording, so it runs
  without the finger; **slide to the side** to discard it. A **tap** starts a locked recording, and the
  same button in the same place sends it.
- **With VoiceOver** double tap and hold does the same: hold, slide, let go. Without holding: a double
  tap on the button, its action *Record hands-free* or the two-finger double tap anywhere in the chat
  start a locked recording, and the same again sends it. The two-finger scrub on the button and
  *Discard recording* in the rotor discard. Nothing is announced while the microphone is open.
- Begin, lock, send, discard, too short and interrupted have a sound and a vibration each. *Settings →
  Voice messages* lets you hear and feel them.
- **An interruption is not letting go.** A phone call, the app leaving the screen or a touch the system
  takes away stops the recording and sends nothing. It waits above the message field with *Send* and
  *Discard*, also after the app was closed. So does one the chat could not take. Less than a second is
  never sent, and a recording stops after eight minutes.
- **A tap on a voice message** plays it, another one pauses. With VoiceOver the message is one element
  with its length and its words; *Read the words*, *Try again* and *Delete recording* are in the rotor.
- **Read answers aloud**, in *Settings → Voice messages*: when I sent a voice message, always or never,
  for this phone. *Always* is the same switch as *Read replies* in the chat's menu. The voice chosen
  under Models reads; without one, the phone's own voice does. The text is not announced by VoiceOver
  as well.
- **Something very personal** is read by itself only with headphones. Otherwise the line "The answer is
  very personal. Read it aloud?" stands above the message field. iOS does not tell a Bluetooth
  loudspeaker from headphones, so that counts as headphones.

How it is built: the button (`NanoMuseVoiceButton.swift`) works on the touches themselves, not with a
gesture recogniser, and has the trait `startsMediaSession`, with which VoiceOver falls silent.
`NanoMuseVoiceRecorder.swift` decides what becomes of a recording and keeps it under Application
Support, without a backup, until it is in the chat; `NanoMuseMicrophone.swift` writes WAV, 16 kHz, one
channel. The row in the chat is the file with its marks and the words (`NanoMuseVoiceNote.swift`), and
the message goes to the server as `chat.send` ([hub.md](hub.md#the-accounts-server)). Tests:
`MinisTests/PuckVoiceTests.swift`. `MinisTests/PuckVoiceLiveTests.swift` goes the whole way against a
throwaway relay, server and speech service whose addresses are in the environment, and is skipped
without them. Holding with VoiceOver, the vibrations and headphones can only be tried on a real iPhone.

## Calls

*Call Puck* is a button in the head of the chat, before *More*, when your server takes calls ([self-hosting.md](self-hosting.md#calls)).
An empty draft does not have it, and during a call *Hang up* takes its place at the top.
On a real iPhone a call has come about and Puck answered, also with its tools. Before the first call the app opens nothing for it: no call
of the system, no audio session, no question for the microphone or the local network. What is planned and why
is in [voice.md](voice.md#calls-on-the-iphone-the-plan-for-2-3).

- For the iPhone it is a call like any other: *End* and *Mute* stand on the lock screen, a phone call
  puts it on hold, and Puck's call comes back afterwards. It is not in the list of recent calls.
- *Hang up*, *Mute* and how the call stands are above every page and the first thing VoiceOver reads.
  When Puck has read a question that takes a yes, *Yes, do it* and *No* stand behind them, and say as their hint what it is about.
- The two-finger double tap hangs up. During a call it does not begin a voice message.
- When the connection is gone, a sound and VoiceOver say so once, within about four seconds, and Puck tries
  again for half a minute. A question that waits for a yes stays. When it is back there is a sound, and the line
  says at once how the call stands. A change of the network that leaves the connection standing is not heard.
- In a weak network a gap of a few seconds is waited out for a minute after the first loss, instead of
  connecting again each time, and only the first loss is spoken.
- Whoever is on one of the buttons above the page when the call ends is back where they were before the call,
  or at *Call Puck*. Whoever reads, types or has a sheet open stays there and hears the reason, if there is one.
  After *Yes, do it* or *No* VoiceOver is on the line that says how the call stands, not on *Hang up*.
- After a phone call the line says that Puck's call comes back. If the iPhone does not give it its sound
  within five seconds, it ends and says why, instead of being silent.
- During a call nothing is read aloud by itself, and VoiceOver does not announce a finished answer, because
  Puck says it. *Read this reply aloud* says that nothing else is played during a call. Errors and requests for a yes are still announced.
- The sound comes from the loudspeaker, or from headphones when they are connected. It goes straight to
  your server, so away from home the VPN has to be on.

How it is built: `NanoMuse/PuckCall.swift` is the call and the only file that knows CallKit,
`PuckCallSound.swift` the only one that knows WebRTC ([stasel/WebRTC](https://github.com/stasel/WebRTC),
one commit, which names the checksum of the binary), `PuckCallBar.swift` what is on the screen. The
server is reached with the `call.` actions of the [hub](hub.md#the-account-s-server). CallKit opens the
audio session, so `AudioSessionCoordinator` leaves it alone during a call (`hold`). Muting closes the
way of the sound; the microphone stays open for the system, and the orange dot with it. Tests:
`MinisTests/PuckCallTests.swift`, one of them against a real voice service, and `PuckCallWayTests.swift`,
where the call loses a real other side and finds it again.

## Reply voices

The phone's own voices are listed on the page the waveform symbol opens, and each can be tried there.
*System Voice (Auto)* reads with the voice for the language of the text. One you choose reads every
answer and stays chosen after a restart. A model that speaks is chosen for all devices under
*Settings → Models*.

## Voice prompts from the Action Button

*Voice Prompt* is a Shortcut the app registers (`NanoMuse/VoicePromptIntent.swift`): it opens
Puck and starts listening, so a prompt can be spoken instead of typed. Bind it once in the
Shortcuts app, to the Action Button (Settings › Action Button › Shortcut), to Back Tap or to a
widget; one press and the composer is in voice mode with the mic running, and what you say
appears in the composer as it is recognised. Sending stays a tap on the send button: a sentence
the recogniser misheard must not start the agent on a pause. The Shortcut takes an optional
*Session*; left empty, the prompt goes to the chat that is open, which in the Muse layout is the
main chat (a side chat pushed over it is popped first). The first press asks for the microphone
and for speech recognition the way the mic button does; a refusal shows in the panel, nothing is
recorded.

How it is built: the intent cannot drive the voice panel itself (on a cold start it runs before
the window exists, and SwiftUI owns the panel), so it leaves a request in `NanoMuseVoicePrompt`
and, when a session is named, routes to it the way a notification tap does
(`NotificationNavigationStore`, `.openSessionFromIntent`). The chat's hooks
(`NanoMuseChatHooks`) take the request addressed to their chat, switch the composer into the
inline voice panel on the mic button's path and press the panel's mic once it is up, through
`VoiceInputViewModel.handleMainButtonTap` and its permission flow. One recording path, one
transcription stack; the transcript reaches `inputText` the way it always does. A request older
than 30 seconds is dropped. iOS gives an App Intent no way to take free-form speech, which is
why this is a voice entry rather than "ask Puck something" in one breath, and why the app
opens: a microphone running with nothing on screen would read as a fault. The Siri phrases are
in the nine `AppShortcuts.strings` tables (one per `<lang>.lproj`, legacy `.strings` because the
deployment target is iOS 16), the intent's own strings in `Localizable.xcstrings` (#296, #298).

## Crash and exit diagnostics

Reports in **Settings → Logs** distinguish a leftover launch marker from a MetricKit
diagnostic. A marker means that no clean-exit callback removed it; it does not prove a
crash, SIGKILL, watchdog termination or memory failure. Its phase and memory values are
the last recorded observations. Session-restore protection still uses repeated foreground
exit markers as a recovery heuristic.

The report date is its generation time. MetricKit reports also name their diagnostic
period, which is not an exact incident timestamp, and label the log tail as belonging to
the process writing the report. They do not attach that process's shell commands, signal
file or hang snapshot as evidence of the earlier incident. Reports delivered in the same
second keep separate files. To diagnose a reported trap, use the system `.ips` and the
matching build's symbols; for a SIGKILL, inspect its
[Termination Reason](https://developer.apple.com/documentation/xcode/sigkill).

## Building on a Mac

Requirements are upstream's, in [android/BUILDING.md](../android/BUILDING.md): a recent Xcode
(the project is on the iOS 26 SDK) and Go 1.25 for rclone.

```bash
git clone --recurse-submodules https://github.com/FelixSteindorff/PuckAgent.git && cd PuckAgent/android
./deps/build_rclone_ios.sh                              # Rclone.xcframework
open src/ios/Minis.xcodeproj
```

Pick the **Minis** scheme, set your team under *Signing & Capabilities* (the project ships with an
empty `DEVELOPMENT_TEAM`), and build.

One rule of the chat screen, learnt from build 9 of 0.1.38: **nothing new goes on the end of
`AIChatView.body`'s modifier chain.** The body is one expression of some sixty chained
modifiers; its getter keeps copies of the growing value on the stack, and the four links 0.1.38
added were enough to overflow the main thread's 1 MB on an iPad the moment the chat appeared
after onboarding: a crash on every launch, in `AIChatView.body.getter` →
`__swift_instantiateConcreteTypeFromMangledNameV2`. Chat-wide behaviour of ours lives in
`NanoMuse/NanoMuseChatModifiers.swift` (`NanoMuseChatHooks`, `NanoMuseComposerHost`): add to
those, or add a third modifier, one link. The composer stack is an `AnyView` there on purpose.
`MinisTests/NanoMuseRound6Tests.swift` measures the body's value size and type depth and fails
when either grows past its ceiling. Known: `testTheGroupedLinksAreShortThemselves` fails
with 9 levels against its ceiling of 8 in `NanoMuseChatHooks`, and did before build 16.

## TestFlight

Puck's own builds are made and uploaded on a Mac with the scripts in [release/README.md](../release/README.md); you need an Apple developer account of your own. What follows is how nanoMuse does it on GitHub: the account, the groups and the public link it speaks of are nanoMuse's. The link to Puck's test version stands [at the top of this page](#ios).

<!-- puck-brand: off (nanoMuse's own, told under its name) -->

**Internal testers** are the people you add as users of your App Store
Connect team (up to 100), who get every build minutes after it is processed, with no App Review.
An external group (public link, up to 10,000 testers) needs Apple's beta review once per version;
the group *nanoMuse Beta* and its public link exist. A build is handed to it by the *iOS · Beta
group* workflow (`.github/workflows/ios-beta-external.yml`, *Run workflow*, the build number from
the TestFlight run and a "What to Test" note; an empty build number takes the newest): the
`external` lane of the Fastfile adds the build to the group, writes the note and submits it for
the beta review, with the three App Store Connect secrets and nothing else. The testers are
notified when the review has passed. The pipeline is the same either way.

### Where it stands

This section records the October 2026 setup and early build history. Check TestFlight for the
build currently available to you.

Set up on 2026-10-03, all of it under the account holder's developer account (team
`TN43QYW8K4`), nothing of which is in the repository:

- the app record *nanoMuse*, iOS, bundle id `io.github.nanomuse.app`, SKU `nanomuse-ios`,
  Apple ID `6818802049`; the three extension bundle ids `…app.ShareExtension`,
  `…app.FileProvider`, `…app.AgentWidget`; the app group `group.io.github.nanomuse.app` and the
  iCloud container `iCloud.io.github.nanomuse.app`; the capabilities the four `.entitlements`
  ask for (App Groups, HealthKit with clinical records, HomeKit, iCloud/CloudKit, NFC tag
  reading, WeatherKit) turned on on the identifiers;
- the API key *nanoMuse CI* (role App Manager), the Apple Distribution certificate
  *Apple Distribution: Guangyi Liu* (valid to 2027-10-03) and the four App Store profiles
  *nanoMuse App Store*, *nanoMuse ShareExtension App Store*, *nanoMuse FileProvider App Store*,
  *nanoMuse AgentWidget App Store*;
- the six repository secrets of the table below;
- the internal TestFlight group *nanoMuse Core* with automatic distribution, so every processed
  build reaches its testers by itself; the device list is empty on purpose (nothing here needs
  one);
- **the first build**: 0.1.31 (2), archived and uploaded by the workflow on 2026-10-03, processed
  by App Store Connect (`VALID`, export compliance answered by the Info.plist key) and in beta
  testing with the internal group: the first thing that can be installed from TestFlight;
- the test information an external group needs, in English and Simplified Chinese: the beta app
  description, the feedback address, the marketing and privacy-policy links, and *What to Test*
  on each build (none of it names other products); the external group *nanoMuse Beta* with its
  public link; the beta-review contact and a
  review account on the relay in *Beta App Review Information*;
- **build 16 (1.0.0)** was added to *nanoMuse Beta* and submitted to Apple's beta review on
  2026-10-09 and passed it, making it available through the public link (build 14, 0.1.41, was what the link
  delivered before); build 17, 1.0.0 with the fixes merged after the tag, went to the internal
  testers only. **Build 18 (1.0.1)** was added to *nanoMuse Beta* and submitted to the review on
  2026-10-10 and **build 19 (1.0.2)** on 2026-10-11; both passed on 2026-10-12, when the public link offered build 19. **Build 22 (1.0.3)** was submitted on 2026-10-12 and **build 26 (1.0.4)** on 2026-10-13; both passed on 2026-10-13, when the public link offered build 26. **Build 28 (1.0.5)** was submitted on 2026-10-14. **Build 29 (1.0.6)** was uploaded on 2026-10-24 from the tag `v1.0.6` for internal testing first. Builds 20 and 21 (1.0.2), 23, 24 and 25 (1.0.3 with fixes merged after the tag) and 27 (1.0.4 the same way) went to the internal testers only. The public link delivers a build only
  once a review has passed, and each new version repeats the step (the review is per version;
  later builds of an approved version need none).
  Nothing towards the App Store: the app is not going there.

### Once, in App Store Connect

1. **The app record.** *Apps → + → New App*: platform iOS, name nanoMuse, bundle id
   `io.github.nanomuse.app`, a SKU. Automatic signing registers identifiers, but the app record
   itself is created once, by hand. If the bundle id is not offered in the list, register it first
   under *Certificates, Identifiers & Profiles → Identifiers*.
2. **Capabilities on the identifier.** The entitlements ask for App Groups,
   HealthKit (with clinical records), HomeKit, push notifications, time-sensitive notifications and WeatherKit. Automatic signing
   turns most of these on by itself; if the first archive fails on a capability, enable it on the
   identifier by hand, and create the
   app group `group.io.github.nanomuse.app` there. WeatherKit also has to be enabled on the
   *Services* tab of the identifier.
   The App Store Connect API has no type for time-sensitive notifications, so an API key cannot turn
   them on: *Identifiers*, the app's identifier (not the ones of its extensions), tick *Time Sensitive
   Notifications*, *Save*, *Confirm*. The provisioning profiles then have to be made anew, which
   automatic signing does with the next archive.
   Until then a signed build with a profile from before stops with *doesn't include the Time Sensitive
   Notifications capability*. To build without it, take the entry out for the archive and put it back
   afterwards: `/usr/libexec/PlistBuddy -c "Delete :com.apple.developer.usernotifications.time-sensitive" android/src/ios/Minis.entitlements`,
   then `git checkout android/src/ios/Minis.entitlements`. Questions still arrive then, but not
   through a Focus.
3. **An API key.** *Users and Access → Integrations → App Store Connect API → Team Keys → +*,
   role **App Manager** (Developer is not enough to upload). Download the `.p8` once; note the
   Key ID and the Issuer ID shown above the table.
4. **Testers.** *TestFlight → Internal Testing → +*: a group, and the team members in it.

### Repository secrets

| Secret | What |
|---|---|
| `APP_STORE_CONNECT_KEY_ID` | The key's ID, 10 characters |
| `APP_STORE_CONNECT_ISSUER_ID` | The issuer ID, a UUID |
| `APP_STORE_CONNECT_KEY_P8` | The full text of `AuthKey_<ID>.p8`, `-----BEGIN PRIVATE KEY-----` to the end |
| `APPLE_TEAM_ID` | The 10-character team id (*Membership details* in the developer account) |
| `IOS_DIST_P12_BASE64` | The team's *Apple Distribution* certificate with its private key, a `.p12`, base64 in one line |
| `IOS_DIST_P12_PASSWORD` | That `.p12`'s password |

### The certificate, and why signing is manual

Xcode's automatic signing (`-allowProvisioningUpdates` with the key) was the first plan and does
not work for a team like this one: an archive is signed with an *iOS App Development* profile
before the export re-signs it for the store, and a development profile has to list at least one
device; a team that only ships through TestFlight has registered none, so the archive stops at
*Your team has no devices from which to generate a provisioning profile*. The lane therefore
signs manually with the store's own material, which needs no devices: the Apple Distribution
certificate from the two secrets above, and the four *App Store* provisioning profiles (the app
and its three extensions) that `get_provisioning_profile` downloads from the account with the key
at the start of every run, and repairs there if the certificate they name is not the one in the
keychain.

The certificate was made without a Mac, and can be made again the same way when it expires or
the key is lost (a team may hold two or three distribution certificates; revoke the old one in
*Certificates, Identifiers & Profiles → Certificates* first if the limit is reached):

```sh
umask 077 && cd ~/.private/apple/dist                                # anywhere outside the repository
openssl genrsa -out dist.key 2048
openssl req -new -key dist.key -out dist.csr -subj "/emailAddress=<account e-mail>/CN=nanoMuse CI distribution/C=CN"
# POST /v1/certificates { certificateType: DISTRIBUTION, csrContent: <dist.csr> } with a JWT signed
# by the API key (the key's role must be App Manager or Admin); save certificateContent, base64, as dist.cer
openssl x509 -inform DER -in dist.cer -out dist.pem
openssl rand -base64 24 | tr -d '\n' > dist.p12.pass
openssl pkcs12 -export -inkey dist.key -in dist.pem -out dist.p12 -passout file:dist.p12.pass   # with OpenSSL 3 add -legacy
base64 -w0 dist.p12 | gh secret set IOS_DIST_P12_BASE64 -R nano-muse/nanoMuse
gh secret set IOS_DIST_P12_PASSWORD -R nano-muse/nanoMuse < dist.p12.pass
```

The private key stays in that folder on the maintainer's machine (and in the secret); nothing
of it goes into the repository, a log or a chat. The profiles were created once in the account
with the same API (`POST /v1/profiles`, type `IOS_APP_STORE`, one per bundle id, each naming the
certificate); the lane makes them again if they are missing.

### Does it compile?

*iOS · build check* (`.github/workflows/ios-check.yml`) builds the app for a device on a Mac
runner with signing turned off: no Apple account, no secrets. It runs on every pull request
that touches `android/src/ios/`, and *Actions → iOS · build check → Run workflow* starts it by
hand for anything else (a change under `android/deps/`, a branch without a pull request). It
shares the native-dependency cache with the TestFlight workflow, so let it go green first: a
compile error costs minutes there, not an upload. The full `xcodebuild` log is attached to the run. The run fails
when a warning is reported in a file under `NanoMuse/` (upstream's files are not held to this),
so the zero-warnings rule above is checked, not just asked for.

The job also executes cross-device approval grant logic as a standalone Swift program and uses
`build-for-testing` to compile its XCTest for an iOS 16 or later device target. The standalone
check runs on Linux and macOS.

The strings catalogue has a check of its own that runs on every pull request, on Linux:
`tests/test_ios_strings.py` parses `Localizable.xcstrings` with every key pair in hand and fails
when a key is listed twice (a JSON parser keeps one of the two entries and drops the other
without a word, Xcode included, so the translations that ship would depend on which one won).

### Running it

*Actions → iOS · TestFlight → Run workflow*, or push a tag `ios-<anything>`. The job builds the
native dependencies (cached on the script and the rclone sources), archives with `fastlane beta`
(`android/src/ios/fastlane/Fastfile`), uploads, and attaches the `.ipa` and the dSYMs to the run.
The build number is the workflow run number, so every upload is newer than the last; the version
is `MARKETING_VERSION` from the project. `ITSAppUsesNonExemptEncryption` is already `false` in the
Info.plist, so builds do not wait for the export-compliance question.

The runner is `macos-26`; if the label is not available on your GitHub plan, `macos-15` with
`xcode-version: latest-stable` is the fallback, at the cost of the iOS 26 SDK the project asks for.

On an iPhone Duo look at a changed screen closed and unfolded, and scroll it: closed, the system lets
a navigation bar scroll away with the page (iOS 27), which took *Cancel* and *Save* off the forms.
`NanoMuse/PuckBars.swift` keeps every bar in place, and `MinisTests/PuckBarsTests` checks the forms:
the buttons of the bar are on the screen, nothing lies on them and the bar was told to stay. Add a
new form there. Run them on the closed iPhone Duo simulator.
A half sheet is `.puckHalf`, not `.medium`: on a short screen it takes the whole height. The list of elements VoiceOver gives is
not enough, a covered button is in it too.

<!-- puck-brand: on -->


## What follows

The Android app is where Puck's shape lives; since 0.1.34 the iPhone carries the same shape
over OpenMinis (the agent's page, the chat-driven avatar, goals, feed, routines, the first run),
with iOS's limits on background work spelled out in the copy. Where the Android code is, and
what became of it here:

| Android (`io.github.nanomuse.*`) | On iOS |
|---|---|
| `cloud`: relay client, sign-in, account | Done: `NanoMuse/NanoMuseCloud*.swift`, `NanoMuseAccount*.swift` (0.1.32: password, the limit, usage, sessions, timeline, delete) |
| `ui.onboarding`: the first run with *Sign in · free* | Done (0.1.34): `NanoMuseFirstRun.swift`; 0.1.35 the Notifications page; no Hands page on iOS |
| `community.StarPrompt`, `community.Nudges`: the star asks from the relay's policy | Not in Puck: nobody is asked for a star |
| `community.UpdateCheck`, the Version row | Done (0.1.35): `NanoMuseUpdateCheck.swift` (installed and latest, `releases/latest/download/index.json` then GitHub) |
| `avatar.VideoGen`, `avatar.AvatarMotion`: the motion clips | Done (0.1.35): `NanoMuseAvatarMotion.swift`; since Puck 1.1.0 the server makes them |
| `nm.show_steps`: the agent's steps, on by default since 0.1.37 | 0.1.32: `NanoMuseSteps.swift`; finished messages keep to the conversation, including after the main chat is reset or restored on launch; a running one shows its steps |
| `connectors`: the catalogue, `SharedConnectors` | The server's: `NanoMuseServerConnectors.swift` shows its catalogue and connects for it. Since 1.2.0 the phone has no connections of its own and shares none |
| `ui.home`, `ui.chat`, `ui.settings`, `ui.profile`: the shell, header, agent page | Done: `NanoMuseShell.swift`, `NanoMuseHeader.swift`, `NanoMuseAgentPage.swift`, `NanoMuseSettings.swift`; 0.1.35 the Muse header on every room, the settings as Muse cards (`NanoMuseChrome.swift`, `NanoMuseAppearance.swift`) |
| `avatar`: the drawn face, the chat-driven change, the studio | Done (0.1.34): `NanoMuseAvatarFlow.swift`, `NanoMuseAvatarStudio.swift`; since Puck 1.1.0 the server draws |
| `goals`, `feed`, the scheduler | Done (0.1.34) as far as iOS allows: foreground catch-up, `BGAppRefreshTask`, local notifications. No alarm-exact runs while the app is asleep; the copy says so |
| `coding`: the computers' coding agents over the hub | Done (0.1.34): `NanoMuseCoding.swift`; the computer must run Puck signed in with the same account |
| `reach`: the phone drives the computer | Done: `NanoMuseReach.swift` over the hub |
| `hands`: the phone's own screen | No equivalent: iOS does not let an app drive another. App Intents / Shortcuts are the door there |
| Widgets | Upstream's `AgentWidget` as it is |

Still to check on a device, in order: the first run end to end with a fresh account; check hosted picture generation and the link to the character-video page, then make a chat-driven avatar change
through a Bailian key and the four clips it draws afterwards; a routine coming due with the app in
the background (does iOS grant the refresh on the tester's phone, and how often); a coding session
against a computer of the account; the connectors list after a second device signs in.

Not in the plan: the App Store. TestFlight is the distribution: the internal group, and the
public link once Apple's beta review of a version has passed.
