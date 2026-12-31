# The thin desktop app: findings and plan

Status: written 2026-12-30 on `feat/desktop-schlank` at build 23, accepted the same day with the [decisions](#decisions) below. Built so far: stages D1 and D2, the thin window for Linux with its comforts ([how it works](#puck-preview)), and H1, the [helper](#the-helper-steps-on-this-computer). Everything else under *Target* is a plan. Line numbers are of the commit it was written on.

The iPhone already leaves the thinking to the account's server ([hub.md](hub.md#the-account-s-server)). The desktop app still carries an agent of its own on DeepSeek Harness (dsh). This page says what the desktop app can do today, what happens to each part, and in which steps a thin app replaces it.

Short forms: `main.ts` and other shell files are in `harness/desktop/src/`, `client/` is `harness/dsh-nanomuse/src/client/`, `plugin/` is `harness/dsh-nanomuse/src/`, `web/` is `web/src/`.

## In short

1. **The web app already covers most of it.** Chats, feed, goals, routines, memory, skills, providers, connectors, approvals and accounts are there, some of them better than on the desktop. About ten gaps remain.
2. **The helper exists in Python, but not as a small program.** `nanomuse/hub/` and `nanomuse/computer/` have the hub client, eight actions and the hands. Three things are missing: it cannot be loaded without the agent, it enforces no rules of its own, and the hub has no action to move the mouse of another computer.
3. **Electron stays.** With one switch it gives Orca a complete tree; measured below. An installed web app has no tray and no helper, and Tauri would add a second browser engine to test.
4. **Size on Linux:** 894 MB now, about 350 to 370 MB after. Nearly all of the rest is Electron itself (284 MB).
5. **An earlier shell did this once.** `2595636cc^:desktop/app/src/main/index.ts` (494 lines) showed the web app in a window. `web/desktop.ts` was written for it and still waits for its bridge.

## 1. What the desktop app does, and where it goes

Verdicts: **web has it**, **build in web**, **Electron**, **helper**, **drop**.

### Window and system

- Tray with Open, New chat, Quit (`main.ts:938`), off by default on Linux (`main.ts:847`): **Electron**.
- Start with the computer (`main.ts:965`): **Electron**. The Linux entry it writes today starts the binary without the accessibility switch, see [section 5](#5-accessibility).
- Global key for a new chat, can be changed (`main.ts:839-936`): **Electron**. The web handles the event (`web/App.tsx:79`) but only focuses the field and does not start a chat.
- One instance, restart into a newer installed version (`main.ts:1953`, `:2320`): **Electron**.
- Zoom, reload, full screen, copy and paste menu (`main.ts:2255-2317`, `window-permissions.ts:29`): **Electron**. Find in page is missing today and comes with it.
- Several windows, custom links, *open with*: the desktop app has none of these. Nothing to replace. Several windows are cheap later, because each is only a page.
- Updates: Windows updates itself (`windows-updates.ts`), Linux only notices a newer installation: **Electron**, unchanged.
- Loading and failure pages, log file (`main.ts:568-634`): **Electron**, smaller, plus pages for *server address* and *no connection*.
- Quit asks while work runs (`protected-exit.ts`): **drop**. The server keeps working. Only a helper in the middle of an action still asks.
- Provider proxy (`proxy.ts`): **web has it** per provider. The window itself follows the system's proxy.
- Bug report (`main.ts:1001`): **web has it**, without the screenshot.

### Notifications

- The desktop shows system notifications for check-ins only (`client/RemoteBubbles.ts:499`). The web has Web Push for more kinds (`nanomuse/server/service.py:2286`), but **Web Push does not work in Electron**: *Registration failed, push service not available*, measured. So: **Electron** shows them from what the page hears on its socket, also with the window hidden.
- Number on the icon: the web sets it (`web/push.ts:66`). **Electron** takes it over where the system can show one.

### Chat

- New, delete, stop, thumbs, tools shown, questions answered: **web has it**.
- Rename: the route exists (`nanomuse/server/api.py:833`), no button calls it: **build in web**, small.
- Pin, archive, search inside messages, Ctrl+K, Ctrl+comma, list of keys (`client/MuseChats.tsx:214`, `client/SearchModal.tsx:67`, `client/index.ts:516`, `:577`): **build in web**.
- Drop files on the chat, quote a reply (`client/ComposerExtras.tsx:111`): **build in web**. Pasting and choosing files is there (`web/screens/ChatScreen.tsx:1132`).
- Dictation: the desktop uses a local model (sherpa-onnx, 32 MB of the package). The web uses the browser's Web Speech (`web/components/Dictation.tsx:25`), which answered `not-allowed` in the Electron probe and is not expected to work there. **Build in web** with a speech service of the server, or leave it out at first: [decision 4](#decisions).
- Chats bound to a device (`client/DeviceConversationPanel.tsx`): **web has it** in its own way (`@device`, *Ask one of your devices*). To a thin computer there is nobody to talk to; the server's agent uses it as a tool.
- Terminal, plan mode, harness plugins, fork, room beside the chat: **drop**. They belong to dsh.
- Starting offline with local chats: **drop**. In its place: messages are kept and sent later, [section 3](#3-sign-in-connection-and-no-connection).

### Rooms, agent, account

- Feed, ideas, goals, routines, memory, skills, providers, own keys, ChatGPT sign-in, avatar studio, account, usage, export, theme, language, first setup: **web has it**. Mail, calendar and contacts setup, chat apps, the shared browser and the password vault exist only there.
- Library: add and remove files (`client/LibraryPanel.tsx:175`): **build in web**. Open in a local program: **Electron**, by downloading first.
- Document editor with print (`client/DocEditor.tsx`): **drop** at first, ask again after the trial.
- Switch single tools of a connector, search the MCP registry (`client/Connectors.tsx:410`, `:511`): **build in web**, late.
- Coding view: **web has it** (`web/screens/CodingScreen.tsx`), hidden behind the developer switch (`web/components/Sidebar.tsx:61`). Show it when a device offers coding.
- Own video clip as avatar, announcements: **drop**.

### This computer

- Actions for other devices (`plugin/actions.ts`), coding agents of this computer (`plugin/coding*.ts`), mouse and keyboard (`operator.ts`), the macOS app that holds the permissions (`mac-helper.ts`): **helper**, [section 2](#2-the-helper).
- Frame around the screen, capsule with *Stop* and *Take over*, keep awake, keep the own window out of pictures (`main.ts:1131`, `:1165`, `:1519`): **Electron**, fed by the helper and not by the page. They must work with the window closed.
- Remote control switch, trusted devices, allowed folders (`client/DevicesPanel.tsx`, `client/Pages.tsx:196`): **Electron**, in a settings page of its own from disk. A page of the server must not be able to change them.
- In the web app, *this computer* means the server (`web/screens/DevicesScreen.tsx:208`, `web/components/DesktopRemoteHint.tsx`). The texts must say *server* and *this computer* correctly in the new window.

## 2. The helper

### One version, in Python

`plugin/actions.ts` calls itself a port of `nanomuse/hub/actions.py`. The Python one stays, for three reasons: the server needs it anyway, so TypeScript would always be the second copy; nanoMuse goes on maintaining it; and it also runs on a computer without a window. `plugin/hub.ts`, `actions.ts`, `hands-tools.ts` and `coding*.ts` go with dsh.

What it is made of:

- `nanomuse/hub/client.py`: the connection, used as it is.
- `nanomuse/hub/actions.py`: `info`, `shell`, `files`, `file.get`, `file.put`, `open`, `screen`, `notify`.
- `nanomuse/computer/`: pictures and hands. Linux uses `mss` and `xdotool`, Windows `mss` and `pyautogui`. macOS keeps the small Swift app *Computer Use* with its permissions, reached through the shell as today (`mac-helper.ts`, `operator-server.ts`).
- `nanomuse/coding/`: Codex, Claude Code and others that are installed on this computer.
- Not in it: model, agent loop, memory, schedules, `task`, `chat.*`, `connector.*`, vault. Without `task` in its action list no device can ask it to think. `delegate` (`nanomuse/tools/devices.py`) must say so plainly for such a computer, and the server's agent uses `device_*` instead.

**First obstacle.** `actions.py` takes one number helper from `nanomuse.tools.base`, and `nanomuse/tools/__init__.py` then loads every tool, the browser and `openai`. That file must load lazily. With it emptied in a copy, 36 modules load and none of openai, fastapi, httpx, cryptography or mcp.

`nanomuse/sandbox.py` (bubblewrap) protects against commands of an agent that thinks here. For the helper it is a second line for `shell` on Linux: key and password stores are not visible at all. Windows and macOS have no counterpart, so the helper's own refusals carry more weight there.

### What is missing: moving the hands from the server

The hub can fetch a picture (`screen`) but not click. Until now a whole `task` went to the desktop's own agent. New, additive actions are needed, `hands.begin`, `hands.screen`, `hands.act`, `hands.end`, in the shape `ComputerLink` and `PhoneLink` already share (`nanomuse/computer/link.py`, `nanomuse/phone/link.py`), so that `computer_screen` and `computer_act` on the server get a `device` and keep their risk rules. Stop on the computer ends the run at once and needs no network. On Linux this works under Xorg only, as today ([gui.md](gui.md#hands-on-the-computer-the-picture-is-the-unit)).

### Who asks, and what needs no question

Today there are two gates, one on each side:

- The server's Sentinel judges every `device_*` call (`nanomuse/tools/devices.py`). `device_shell`, `device_files` and `device_get` ask by default, `device_put`, `device_open` and `device_notify` pass in the normal mode, `device_screen` counts as safe.
- The computer asks once more, per asking device: *once* or *always* (`nanomuse/hub/service.py:971`, `plugin/cloud.ts:4424`). **Always means everything**: shell, all files of the user and the screen, for good.

With a thin app the asking device is always the server, also for routines at night and for text a web page smuggled in. *Always* for the server would then be a key to the whole computer. So this goes, and one simple rule takes its place, the same for every device:

- **One switch** on this computer: *Puck may use this computer*. Off means the helper announces no action and refuses each one.
- **One shared setting with three levels** for everything Puck does, on the server, on this computer and on the phone: *Careful*, *Balanced*, *Independent*. No lists of folders and no levels per device.
- **Always asked, on every level:** sending something, buying, deleting for good and other dangerous commands (the patterns in `nanomuse/tools/shell.py:88`), anything from the Tresor.
- **Always refused:** key and password stores such as `~/.ssh`, `~/.gnupg`, browser profiles and keyrings, and the data of the helper and of the app itself.
- **A copy first:** before a file is replaced, its old content is kept, so that it can be brought back.
- **Nobody answers:** no. The server gets `not_allowed` and says so in the chat.

What each level asks about is defined once, on the branch `feat/berechtigungen`, and not repeated here. The helper **enforces the same rules itself on the computer**: it judges each call again and does not rely on the server having asked. It keeps the level it was last given. A higher level counts here only after one yes on this computer or on the paired iPhone, so that a server that was taken over cannot raise it alone. That is one dialog and nothing more.

*One question, not two:* the helper names in `info` which actions it asks about itself. For those the server leaves out its routine card, not its refusals and not its warnings. The question comes from the side that carries the risk, and shows the whole command or path, not the first 100 characters.

**The question itself.** The helper is started by the app and talks to it over its standard input and output, no open port. The app shows a dialog of its own from disk, never inside the server's page, with *Deny* as the default button. The page can neither see nor answer it. For the iPhone the relay already has what is needed: a pushed card with `any_device` ([hub.md](hub.md#a-computer-s-own-cards-on-the-phone)), which the app announces as `approve.any` (`NanoMuseHub.swift:120`). The first answer counts. An answer from the device that asked is refused, so the server cannot say yes to itself. The limit: the relay names the sender of each answer, so whoever controls the relay could forge one. With a relay of one's own that is the same trust as today. The card reaches an iPhone while the app is connected; waking it needs an addition to the server's phone notifications.

### Size and delivery

- Measured on Linux with PyInstaller: **66 MB** unpacked, 28 MB compressed, about **47 MB** memory when idle. The full runtime for the hands is 189 MB today. That was an import probe, not the finished helper; with coding and input libraries 70 to 80 MB is a fair guess.
- It ships inside the app, built by the existing `scripts/desktop-app/build-runtime.py` with a second, small spec. Windows and macOS need their own build on their own system, which `.github/workflows/desktop-app.yml` already does. Their sizes are not measured.
- It must also start alone (`nanomuse helper`), for computers without a window. There it has no dialog, so only the iPhone can answer.

## 3. Sign-in, connection and no connection

**The address of the server is enough.** The web app needs the runtime's HTTP routes, its socket, files and pictures. The relay is no proxy for them, and 16 MB frames with rate limits are a poor basis for one. Outside the home it is the same as for the browser and the web app today: an https address or a VPN. The helper goes through the relay and works wherever the relay is reachable.

**First start.** The person pastes the link that `server/install.sh` prints (`https://…/#token=…`) or types the address and signs in on the server's page. The app checks `/api/health`. It keeps the address; the token stays where the browser keeps it, in the storage of that one origin.

**No second sign-in for the helper.** `POST /v1/auth/session-key` (`cloud/nanomuse_cloud/api.py:1430`) already issues a key for one computer that ends by itself after 90 days at most. The server asks for it, the page hands it to the app, the app asks *Let this server use this computer?* in its own dialog, and the helper gets the key. The app fetches a new one before the end. It shows up under *Devices* and can be signed out there. The key goes into the system's keyring (Electron `safeStorage`); where Linux has none, a file only the user can read, and the app says so. No change to the relay.

**Weak spot today:** the web app has **one** token for everybody (`nanomuse/server/service.py:715`). It cannot be revoked for one computer alone. Tokens per device, listed and revocable, belong in the web part and help every browser. This is not needed for the trial, but before the installers for others.

**Without a connection.**

- The web app cannot load without its server, because its service worker keeps no pages (`web/public/sw.js`). The app shows a page of its own from disk: what is wrong, *Try again*, *Change address*. It retries by itself and announces the result once.
- While the page is open, a message goes out on the socket without a receipt (`web/store.tsx:891`) and can be lost when the line drops. Drafts live in memory only. The iPhone's way fits: an id made on the device, a list of unsent messages, ask before sending again. The server side is nearly there: `svc.send` takes a `mid` and drops one it knows (`nanomuse/server/service.py:1410`), the route does not pass it (`api.py:156`).
- With https, or on the computer itself, the service worker can keep the shell of the page, so that one can write with the server away. With plain http in the home network browsers offer no service worker; there the app's own page holds.

**Safety of the window.** The present shell has most of this (`navigation.ts`, `window-permissions.ts`) and it is reused:

- Only the exact origin of the stored server stays in the window. Everything else opens in the browser, http and https only.
- Page in a sandbox, isolated, no Node, no bridge in embedded frames. Pages the agent wrote keep their own CSP (`api.py:2669`).
- The bridge gets the name `nanomuseDesktop` that `web/desktop.ts` expects, and few verbs: version, theme, number on the icon, notification, focus on quick chat, *offer a helper key*. Every call checks the sending frame and its origin. No verb runs a command, reads a file, changes a permission or answers a card.
- A server that was taken over can show anything in its window and send any request to the helper. It then still meets the helper's rules and its dialog. That is the reason for keeping them apart.
- Certificate errors are never waved through. For plain http the app says that the token travels unprotected, and accepts it only for private addresses.
- The app page of the server has no CSP and no frame protection of its own. Adding both is a small gain for browsers too.

## 4. Data that is there already

Home of the desktop app: `~/.nanomuse/desktop` (H), its own part `H/nanomuse` (N). Looked at from the code, folder names only.

**On the server already, when both use the same account:**

- Main chat and side chats (`H/sessions`), through conversation sync. Two catches: a server signed in for the first time fetches only the newest 300 messages (`nanomuse/sync/engine.py:1301`), and steps, pictures and chats with a device stay on the computer. Compare the lists before switching.
- SOUL, USER, IDENTITY, MEMORY (`N/rooms.json`), through document sync. The web page *Memory* shows the server's own store and not the lines of `MEMORY.md`; the agent reads both. That looks like missing memories and needs a view in the web.
- Open goals, name, avatar, providers with keys (`plugin/provider-sync.ts`).
- Shared connectors, and the feed if its sync was switched on (off by default, `plugin/feed-sync.ts:64`).

**To take over once:**

- Own skills (`H/skills`).
- Library: files in `~/nanoMuse/Library`, list in `N/rooms.json`.
- Schedules of the desktop. They belong to dsh; their file was not found in our code. Shown as a list and created again on the server by the person, so that nothing runs twice.
- Connectors with OAuth, with an address on this computer or not shared, and the ChatGPT sign-in: sign in again on the server. An MCP server that runs as a program on this computer stays out of reach of the server; the helper does not start any. Such tools move to the server ([decision 5](#decisions)).

**Stays behind:** finished goals, idea marks, coding runs, drafts to devices, standing permissions (they are to be given anew on purpose), window settings, logs, video clips.

There is no import for the desktop's ZIP: `POST /api/import` takes text, Markdown and memory JSON (`nanomuse/importer.py:113`), and the server's own export has no way back in either.

**Way back.** The new app never writes to `~/.nanomuse`. The old one can be started again at any time and catches up through sync. The old folder is deleted by the person, never by us.

## 5. Accessibility

**Orca and Electron, measured** (Electron of build 21, the web app of the bundled runtime, Xvfb, own D-Bus, tree read through AT-SPI, no Orca running):

- Without anything: 4 nodes, an empty window.
- `app.setAccessibilitySupportEnabled(true)`: 19 nodes, the document without content after about nine seconds.
- Switch `--force-renderer-accessibility`, on the command line or set in the program before start: 67 nodes with heading, buttons and links.

So the new shell sets the switch **in its own code**, not in a start script. Until build 23 only the script `~/.local/bin/puck` set it, not the autostart entry and not the deb; now the full app sets it itself as well (`harness/desktop/src/accessibility.ts`). Whether a running Orca wakes the tree by itself was not tried.

**The desktop has, the web lacks:** the status under the name is announced (`client/MuseHeader.tsx:145`), a request of another device too (`client/Capsule.tsx:134`), Ctrl+K and a list of keys, Escape back to the chat, the current chat is marked and running ones are named (`client/MuseChats.tsx:224`), a named navigation.

**The web has, the desktop lacks:** finished replies announced once and whole (`web/screens/ChatScreen.tsx:783`), a main landmark, dialogs that hold the focus and give it back, menus with arrow keys, the shared browser as headings and buttons, the page language set.

**To repair in the web first**, most important first:

1. An approval card is not announced, and after the decision the focus is lost (`web/components/Cards.tsx`).
2. With suggestions for `/` or `@`, Tab and Shift+Tab take the first one; the others cannot be reached (`web/screens/ChatScreen.tsx:1160`).
3. Changing the page moves no focus and leaves the title as it was (`web/store.tsx:882`).
4. In the list of chats *Delete* and *Clear* do not name the chat, and the current one is marked by colour only.
5. *Reconnecting* and load errors are silent (`web/App.tsx:152`, `web/components/LoadError.tsx`).
6. Steps of a tool show success by icon only; two dialogs have no name (`web/screens/MuseSheet.tsx:100`, `web/screens/GoalsScreen.tsx:167`); Escape closes two stacked dialogs at once (`web/components/Sheet.tsx:26`).

**How we check.** Three layers: component tests for focus, names and announcements; an AT-SPI test that starts the built app with a throwaway server under Xvfb and compares roles and names of the main pages (the probe shows that this works); and a list for a person with Orca and with VoiceOver on macOS and iPhone: sign in, send, hear the reply once, approve, change chat, notification, lose and regain the connection, tray, start with the computer. The person's word decides, not the test.

## 6. Consequences

**Merging nanoMuse.** In the 30 days before our base (`f872ccf1`) 65 of 308 commits touched `harness/`; our own change there is 159 files. Without dsh this work ends: later merges keep our deletion of `harness/dsh-nanomuse`. Git reports a conflict for each deleted file they changed, always answered the same way, so a small script does it. In return we lose their desktop improvements and must read their changelog for things the web should get. Changes to `web/` and `nanomuse/hub/` get more important; there our additions go into files of their own.

**Files that others read.** The connector catalogue, the ideas and the provider list have their source or a copy in `harness/dsh-nanomuse/` (`scripts/connectors-json.mjs`, `providers-json.mjs`, `bundled-skills.mjs`, `tests/test_hub.py` and others). They move before the folder is deleted.

**Installers.** Windows and macOS come with the new app only. Windows is unsigned (warning), macOS without an Apple certificate as well, and there the helper *Computer Use* keeps its own permissions. Both need a try on real devices; the hands on macOS last. The Windows update feed must not lead the old app to the new one by accident: own app id, own feed file until the switch.

**Tests.** With dsh go 94 test files of the plugin and those of the shell that check host, profile and dsh patches. Before deleting, each is read once: does it hold a rule that now applies to web or helper (approvals, sync, safety)? Then it is written anew there. `tests/test_mcp_bridge.py` stays while `nanomuse mcp` exists.

**Licences.** The notices for DeepSeek Harness, the DSH console adapter and libraries that came with it go from `THIRD_PARTY_NOTICES.md`, the ones for UI-TARS stay as long as its code does. New: the licences of the packages inside the helper must ship with it, and those of Electron and Chromium as now.

**Documents** to change at the switch: `desktop.md`, `desktop-muse.md`, `harness.md`, `every-device.md`, `hub.md`, `sentinel.md`, their Chinese pages and the ten READMEs.

## 7. Size, memory and alternatives

Measured on Linux x64, build 21, with `du -sm`; memory as the sum of `Pss` in `/proc/<pid>/smaps_rollup`.

- Now, on disk 894 MB: dsh and plugin 411 (of it LibreOffice as WebAssembly 146, speech 32), Python runtime 189, own resources 12, Electron the rest.
- Now, memory about 625 MB in a session in use: main process 209, page 177, dsh host 153, others 85.
- After, on disk about 350 to 370 MB: Electron 284, helper 66 to 80, own files a few. Dropping unused Chromium languages saves up to 9.
- After, memory: a bare window with the sign-in page took 145 to 255 MB, the helper 47. A long chat needs more, so 300 to 400 MB is an estimate and not a measurement.
- To repeat it: same commands on both apps, same chat open, after ten minutes at rest.

**Alternatives.**

- *Installed web app* (browser): nothing to install, push works, Orca knows the browser. No tray of its own, no global key, no helper, no dialogs apart from the page. It stays a good way for people who only want to chat, and the helper alone can stand beside it.
- *Tauri*: a few MB instead of 284. But on Linux it draws with WebKitGTK, on macOS with WebKit, on Windows with Edge: three engines for sound, dictation, files and screen readers, a tray library of its own, and a second language (Rust). The saving is disk space. Orca with WebKitGTK was not tried here.
- *Electron*: one engine everywhere, the shell's code exists, the tree for Orca is measured. **Recommended.**

## Target

- **Window**: Electron, shows the server's web app; tray, start with the computer, key, notifications, updates, the dialogs of the helper.
- **Helper**: child process, connected to the relay as its own computer; runs, never thinks; enforces the shared rules on this computer itself.
- **Server**: thinks, keeps chats and data, asks the helper.

Where the code lives: the new shell starts as a second entry point in `harness/desktop` (`src/thin/`, `electron-builder.thin.yml`). So it shares Electron version, lock file and the tested modules with the old one, and nothing is copied. Name, app id, data folder (`puck-preview` beside `nanomuse-desktop`), autostart file and hub identity are its own; the default key stays off while the old app runs.

## Stages

Each is one branch from `puck`, checked and undone alone. S, M, L compare the effort.

### Web first: helps every browser at once

**W1. Screen reader repairs (M).** The six points of section 5, plus names for the navigation.
Check: component tests; Orca in the browser; VoiceOver. Back: revert.

**W2. No message gets lost (M).** `mid` through route and socket, list of unsent messages on the device, drafts that survive a reload, *not sent* shown and announced.
Check: cut the line before, during and after sending, never twice, never lost. Back: revert; the server still takes messages without an id.

**W3. Chats (M).** Rename, pin, archive, search in messages, keys and their list, drop files, quote.
Check: tests of routes and store, by keyboard alone. Back: revert; new fields are optional.

**W4. Rest of the gaps (M).** Library upload and removal, coding visible when a device offers it, view of `MEMORY.md`, right words for *server* and *this computer*, room for the Windows buttons.
Check: tests, both themes. Back: revert.

### Window

**D1. Thin window for Linux (M).** Built, see [below](#puck-preview). Address page, web app, navigation guard, offline page, menu, accessibility switch in the code, bridge with version and theme. No helper.
Check: tests of guard and address; foreign pages, redirects, embedded frames and other ports; AT-SPI test; Orca. Installed beside the old app. Back: remove its folder.

**D2. Comforts (M).** Tray (the app stays reachable with the window closed, one *Quit* ends app and helper), autostart, key, notifications, number, downloads and *open*, find in page, notice of a new version.
Check: each with window open, hidden and closed; autostart with Orca. Back: each has a switch.

### Helper

**H1. Helper core (M).** Built, see [below](#the-helper-steps-on-this-computer). It took the pushed cards of H2 with it, because the level needs an answer from the phone; it runs only with the app so far, not alone. Lazy `nanomuse/tools/__init__.py`, `nanomuse helper`, the switch, the rules of `feat/berechtigungen` enforced on this computer, a copy before replacing, `info`, `notify`, `files`, `file.get`, `file.put`, `open`, `shell`, dialog in the app, key from the server. `delegate` refuses a computer without `task`.
Check: throwaway relay and server; for each action and level allowed, asked, refused, no answer; links that lead into a locked store; the copy brings the old file back; server asks at night; no model code loaded (test on the import list). Back: switch off, sign the device out.

**H2. Answer on the iPhone, one question instead of two (S).** Pushed cards and refusal of the asker's own answer came with H1. Left: `info` names what is asked here, so that the server leaves out its own card.
Check: answer on both at once, late, by the wrong device. Back: revert; the dialog on the computer stays.

**H3. Hands (L).** `screen`, new `hands.*` actions, `device` for the server's tools, frame, capsule, Stop.
Check: Xorg in Xvfb, scaled screen, Stop without a network, sensitive words still ask. Back: do not announce the actions.

**H4. Coding agents (S).** `coding.*` from `nanomuse/coding/`.
Check: existing tests, start and stop from the web app. Back: do not announce.

### Move and switch

**M1. Take over the rest (M).** A program that reads the old folder, shows what it found by kind and number, and after a yes sends skills and library to the server and lists the schedules. Keys are never printed.
Check: made-up folder; twice gives nothing twice; the old folder is unchanged byte for byte. Back: imported things are marked and can be removed together.

**P1. Linux delivery (S).** Package, licences of the helper, sizes measured again. **P2. Windows (M). P3. macOS (L)**, with *Computer Use*. Before both: a token per device.
Check: install, update, remove on real systems. Back: no release.

**X1. The old app goes (M).** Only when the person who uses it misses nothing after a trial of at least two weeks. Catalogue sources move, tests are read, `harness/dsh-nanomuse` and the dsh part of the shell are deleted, the preview takes the name *Puck*, documents and notices change.
Back: old builds stay installed (`release/linux-app.sh --use`), the old folder is untouched, the commit can be reverted.

### Order and what can run side by side

- Order: W1, W2, D1, then a first trial. After that D2, and H1 once the rules of `feat/berechtigungen` have landed, then H2, W3, W4, H3, H4, M1, P1, X1. P2 and P3 any time after H2.
- Beside work in `android/src/ios` and `tresor/`: everything. H2 uses the iPhone's card as it is; only waking a closed app may need a change there. `feat/tresor` currently changes a few web files (`TresorCard.tsx`, `tresor.ts`, the translations), so the W stages take its state in first.
- Beside each other: one W stage, one D stage and one H stage. Not two W stages: the built web app under `nanomuse/server/static` is committed and conflicts in every file. After a merge it is built again, not merged.
- The renaming on `puck` touches many texts and the built web app. W1 should start after it has settled.

## Decisions

Taken by the owner on 2026-12-30.

1. **May Puck do anything on this computer without a question?** One switch, *Puck may use this computer*, and one setting with three levels (*Careful*, *Balanced*, *Independent*) shared by everything. No folder lists, no lists per device. Sending, buying, deleting for good, dangerous commands and the Tresor are always asked. Password and key stores are always locked, and a file is copied before it is replaced. This replaces the first proposal, which had folder lists.
2. **Where may the answer be given?** At the computer and on the iPhone, whichever is first.
3. **Does the computer stay reachable with the window closed?** Yes, with one *Quit* that ends both.
4. **Dictation?** Not in the first version; later through the server, for all devices.
5. **Tools that run as programs on this computer?** They move to the server.
6. **May the server raise the level alone?** No. A higher level counts on the computer after one yes, there or on the paired iPhone. One dialog, nothing more.

## The thin app for Linux {#puck-preview}

A window for the web app of your own server, for Linux. It thinks nothing, and it does nothing on the computer unless you switch the [helper](#the-helper-steps-on-this-computer) on. It is called Puck like the full app and can run beside it. There are two forms of it with names of their own on the disk: the [packages of a release](#packages), called `puck-app`, and the preview you build yourself, called `puck-preview`. Neither touches `~/.nanomuse`. Where this page says `puck-preview`, the packages have `puck-app`.

### Packages of a release {#packages}

From 1.1.0 on, the [release page](https://github.com/FelixSteindorff/PuckAgent/releases/latest) has the app for x64. `<version>` stands for the number, `1.1.0` for example.

- **Debian, Ubuntu:** `sudo apt install ./Puck-<version>-linux-x64.deb`
- **Fedora:** `sudo dnf install ./Puck-<version>-linux-x64.rpm`.
- **Other systems:** unpack `Puck-<version>-linux-x64.tar.gz` to a place where it can stay. In the folder `./puck-app` starts it and `./menu-entry.sh` adds an entry to your menu; `./menu-entry.sh --remove` takes it away. `README.txt` in the archive says the same, in English and German. Ubuntu 24.04 and newer do not let a program from an archive set up its own protection, so take the `.deb` there.

A package installs to `/opt/Puck`, with a menu entry called Puck and the command `puck-app`. The packages are not signed; `SHA256SUMS.txt` beside them has their checksums. *About* in the web app says when there is a newer release. Nothing is updated by itself: install the newer package over the old one, and an app that is still open offers to restart into it. `sudo apt remove puck-app` or `sudo dnf remove puck-app` takes it away and leaves the settings in `~/.config/puck-app`.

**Together with the preview.** A package changes nothing of an installed preview, and the preview nothing of the package. Both can be installed and open at once. Then:

- The menu has two entries called Puck. In a terminal `puck-app` starts the package and `puck-preview` the preview. `puck` stays what it was: the packages do not take that name.
- Each has settings of its own, `~/.config/puck-app` and `~/.config/puck-preview` (`PUCK_APP_HOME` and `PUCK_PREVIEW_HOME` move them). So the package asks for the address and the sign-in once more. It takes nothing over from the preview.
- Each has its own switch *Start with the computer* and its own *Puck may use this computer*. With both on, the computer stands under *Devices* twice.
- With both open, a notification can come twice, and the key that opens Puck works in the one that took it first. The other says that the key is taken.
- To go over to the package, connect it, then `release/linux-preview.sh --remove`. The settings of the preview stay until you delete `~/.config/puck-preview`.

The full app of [desktop.md](desktop.md) installed as a package lies in `/opt/Puck` as well, so apt or dnf refuses the second of the two. Installed with `release/linux-app.sh` it lies in your home folder and is not affected.

### The preview

Own id (`io.github.felixsteindorff.puck.preview`), own command and files called `puck-preview`.

**Install:** `release/linux-preview.sh` builds it and installs it for your user. `--build` only builds, `--install` installs what was built, `--remove` takes it away. It starts with `puck-preview`, and with `puck` where nothing else has that name. The commit is part of the version (`1.1.0+23.4276f7975`), so two states with the same build number can be installed next to each other; `--use <name>` changes between them.

### What the window does

**Connect.** The first page asks for the sign-in link or the address of the server.

- Without a scheme, home network addresses get http and all others https.
- Plain http is refused for addresses on the internet. In the home network the page says that others there could read the access token, and asks once more.
- The token of a link goes to the server's page once. The app neither stores nor logs it, and hands it over in memory when it restarts for a new address; the page keeps it, as in a browser.
- *Change address* in the menu *Puck* leads back to this page.
- A plain http address in the home network counts as protected in this window, so that [voice messages](app.md#voice-messages) can be recorded there. That takes a new start: the page says so, and the app restarts once by itself and opens the server. That goes for this one address only, and the recording crosses the home network unencrypted.

**What the window shows.** Only the server at exactly this address, name and port.

- Links to other pages open in the browser. Files and other schemes open nowhere.
- A redirect to another server is stopped. Foreign pages in frames do not load.
- A certificate that is not valid is never waved through. A certificate authority of your own has to be known to the system's Chromium store (`~/.pki/nssdb`).

**No connection.** A page of the app's own says what is wrong, with *Try again* and *Change address*. It also tries by itself, after 2, 4, 8 and 16 seconds and then every 30, silently, and says so once when the server is back. While the server's page is open, a lost connection is shown by that page.

**In the background.** Closing the window leaves Puck running, and the first time a small window says so. Starting Puck again brings the window back; *Quit* in the menu *Puck* (Ctrl+Q) ends everything. The icon in the panel is an addition: whatever its menu has is in the menu *Puck* too.

**Settings of this app** (Ctrl+comma, one page). They are kept on this computer.

- *Keep running when the window is closed*: on. Without it, closing the window quits.
- *Start with the computer*: off. Puck then starts without a window. The entry follows an update.
- *Show notifications*: on. The line below says whether they can come at the moment.
- *Open Puck with a key from anywhere*: off. Five keys to choose from, Ctrl+Alt+Space first. It puts the focus into the message field; pressed again, it puts the window away. While the full app runs, the key rests, because that app may use the same one.
- *Show an icon in the panel*: on.
- *Say when a new version is installed*: on.
- *Puck may use this computer*: off, see [below](#the-helper-steps-on-this-computer).

**Notifications.** For an answer to a message written in the web app, and for everything a browser with Web Push would be told: questions, approvals, news of the feed. Nothing is shown while the window is in front, and the same message is not shown twice. Pressing one opens the chat or tab it is about. There are no buttons in them yet. Electron has no Web Push, so the page holds a second line to the server, `/ws/notices` ([app.md](app.md)); an older server does not have it, and the settings then say so. How many things wait for you is in the menu *Puck*, in the text of the panel icon and, where the desktop supports it, on the icon of the app.

**Downloads** (Ctrl+J) land in the download folder and are never opened by themselves.

- Only files from your server, and only after you pressed something in the page during the last minute. Anything else is stopped and named in the list.
- *Open* is there for kinds of files that are looked at, such as text, PDF, pictures, sound and office documents without macros. Programs, scripts, web pages and everything unknown are only shown in their folder. The content counts too: a program called `invoice.pdf` is not opened.
- A page can open the browser only within ten seconds of something you pressed.

**Find in page** (Ctrl+F) says how many places there are. Escape goes to the place found.

**A newer version** that was installed while the old one runs is announced once and stands in the menu *Puck*. Puck restarts only when you say so.

**For a screen reader** the window is readable however it is started. Every window has Puck in its name. Questions and news of the app are pages in small windows: the message boxes Electron offers on Linux do not appear in the accessibility tree at all, which was measured here and holds for the message boxes of the full app too.

**Signing in to services.** The sign-in page of a service opens in the browser, and the server only accepts the program that began it. So the browser shows a code of eight digits at the end, and you enter it in the window ([app.md](app.md)).

**For the web app.** A notification sends the page the event `puck:open` with the place in `detail.url`; a page that goes there itself calls `preventDefault()`. Without that the app uses the message of the service worker, then the tab in the address, and loads a chat anew only when no message is half written. `nanomuseDesktop` has `platform`, `version`, `build`, `onQuickChat`, and `notifications()` with `onNotifications`: they read and turn the same switch as *Show notifications* above, so *Settings → Notifications* in the web app and the settings of the app always agree.

**Not taken over from the full app yet:** its extra settings for very old Linux systems without a working graphics driver.

**Checks:** `npm run dist:release` makes the packages (the `.rpm` needs `rpmbuild`), `npm test` (addresses, guard, settings, package contents), `npm run check:thin` (the real window against throwaway servers), `npm run check:thin:background` (window open, hidden and closed, with a stand-in for the desktop's notifications), `npm run check:thin:helper` (the helper with a throwaway relay and server, questions by keyboard and in the accessibility tree) and `NANOMUSE_BIN=… npm run check:thin:orca` (the accessibility tree, by keyboard), all in `harness/desktop`. The last four need Xvfb; `-- --app <program>` or, for the last one, `-- <program>` tries a built app.

**Measured** on Linux x64: 275 MB on disk, 112 MB packed (`tar.gz`, before the comforts of D2); 309 MB of memory with the server's first page open, as the sum of `Pss` in Xvfb without a graphics card. Not measured: a long chat, and a real screen. The helper adds 47 MB on disk. Everything ran under X11; Wayland was not tried.

### The PIN for buying and deleting

Where a [confirmation](sentinel.md#by-hand) is set up, a yes to a purchase or a deletion for good opens a small window of the app. It names the step first, a command with its folder and whole up to 8,000 characters, then takes the PIN. *Not now*, Escape and closing answer nothing. The same window sets, replaces and removes the PIN; the buttons for it are in the web app under *Settings*, *Sentinel*.

- The PIN is typed on a page from the app's own files and sealed in the main process (`src/thin/confirm.ts`, `seal.ts`). The server's page can ask for the window, only shortly after somebody pressed something, and hears how it ended. It carries the sealed messages, because it has the token.
- Where the [password vault](sentinel.md#by-hand) confirms, the window takes its PIN and seals it for the guard. The page hands over the guard's key and the word it got when this app was connected to the vault.
- The app keeps the public key the PIN was last sealed for, the server's or the guard's. With another key the window warns first: that is right after `nanomuse confirm reset`, or when another device let the vault take over, and otherwise somebody may stand between the app and the server. Before the first use nothing can be compared.

**No passkeys in the app.** Tried with Electron 44.11.6 on Linux: there is no authenticator of the computer's own (`isUserVerifyingPlatformAuthenticatorAvailable()` is false), and the browser's dialog for a security key or a phone is missing. Without a key plugged in the request waits without a word, longer than its own time limit, and blocks the next one. With a simulated USB key that checks a finger itself it worked; one that would need its PIN typed failed at once. A real key was not tried. So the web app offers no passkey for this inside the app; in a browser on the same computer it does.

**Check:** `npm run check:thin:confirm`, with a real server, the real web app and an invented till.

### The helper: steps on this computer

*Puck may use this computer* in the settings is **off** at first. Switched on, a small program of the app carries out steps the server asks for: list, read and write files, run a command, open something, show a notification. It does not think, has no model in it and runs as long as the app does.

**Switching it on.** The server gives this computer a key of its own that ends after 90 days and is renewed before that; the app fetches it with the sign-in of the open page, so there is nothing to type. The key lies in the system's keyring, or in a file only you can read where there is none, and the settings say so. The computer shows up under *Devices*. Switching off ends the program and signs it out. Changing the address of the server switches it off as well.

**Who decides.** This computer, with the rules of `nanomuse/permissions.py` ([sentinel.md](sentinel.md#levels)). It judges each step anew, whatever the server says about it.

- Only the server that gave the key can ask for steps. Other devices of the account cannot.
- Sending, buying, deleting for good and dangerous commands ask at every level, each time. So does a file in a place that runs by itself, such as the shell's start files, autostart, or `usercustomize.py`, `sitecustomize.py` and `.pth` files of Python.
- A file that covers or replaces a program or a menu entry asks each time too: `~/.local/bin/ls`, or a `firefox.desktop` in your own menu folder. This counts for `~/.local/bin`, `~/bin` and what else of your home folder is in `PATH`. A new program under a name of its own does not ask for this reason. A folder of entries that a command links into your menu folder is taken away again, because its contents can change out of sight; one you linked there yourself stays.
- Any other yes counts for steps of the same kind in the same task, for an hour at most.
- A level that asks more often counts at once. One that asks less often needs a yes, here or on the phone, once. After a no, *Use the server's level here* in the settings takes it over later.
- Closed at every level: stores of passwords and keys, the settings, the rules and the key of the helper, and the folders, commands and menu entries of this app and of the full app. Links are followed first, so a link that leads there is closed too.
- Reading and listing files asks at no level on this computer. The server asks about it before it sends the step.

**Commands** run in a box on Linux (bubblewrap) in which the closed places do not exist and the places that run by themselves cannot be written. When a command is over, the computer looks at what it left: a new file that runs by itself or covers a program goes to the copies, a replaced program or menu entry comes back, and Puck is told. An editable install (`pip install -e`) can lose its `.pth` file this way. Whatever a command left running in the background ends with it, before that look, also at the time limit. If the app ended in between, the look is made up for at the next start. Commands cannot reach the windows of the screen either. Where such a box is not possible, every command is asked about, at every level. A command that deletes or changes files makes no copy of them.

**Copies.** Before a file is replaced, the old one is put into `helper/copies` in the settings folder of the app, below a folder with the date, under the path it had. It stays for 30 days. *Show copies of replaced files* in the settings opens the place. `journal.jsonl` beside it lists what was done and refused, without the contents of files.

**A question** opens a small window that does not take the focus, and a notification names no content. *Answer Puck's question…* in the menu *Puck* (Ctrl+Shift+A) leads to it. The window shows the whole command or path, *Do not allow* has the focus, Escape and closing mean no. Nobody there for three minutes means no as well. The question also goes to the iPhone and the Android app ([hub.md](hub.md#a-computer-s-own-cards-on-the-phone)), and the first answer counts.

**A command confirmed with the PIN** is not asked about a second time. When the server's question is confirmed in the [PIN window](#the-pin-for-buying-and-deleting) of this app and the command is for this computer, the app tells its helper, and the helper takes that very command in that folder once, within a minute. Confirmed anywhere else, the helper asks as always: it takes the server's word for nothing.

**What the yes on the phone protects from.** The key the server holds is a computer's, and the relay binds each key to one device and its kind. Neither with it nor with a key it fetches can the server answer as a phone. So text that misleads Puck, or an error of the server, does not get past the question. It does not protect from somebody who has taken over the server and goes on from there:

- With the password of the account, or with the sign-in codes from a mailbox Puck reads, they can sign in as a new phone. The password passes through the server when you sign in there with it.
- An account without a password takes its first one from any device that is signed in, the server too.
- Whoever controls the relay can say of any answer that it came from a phone. A relay on the same machine as the server falls with it.

A new phone shows up under *Devices*. If a server is no longer yours, switch *Puck may use this computer* off, change the password and sign the other devices out.

## How this was found

Code read at `d1b71a50c`; two of the lists (features, accessibility and data) come from separate read-only passes and were checked by sample. Size and memory of the running app were read from the outside. The Electron and helper probes ran in a throwaway folder with a throwaway server and are not in the repository. Not tried: Windows, macOS, Wayland, Orca with the probe, passkeys in Electron (no built-in authenticator was reported, a security key was not tried).
