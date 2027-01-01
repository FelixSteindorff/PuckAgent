# The thin desktop app: findings and plan

How the app works and how to install it is in [desktop.md](desktop.md). This page is the plan behind it.

Status: written 2026-12-30 on `feat/desktop-schlank` at build 23, accepted the same day with the [decisions](#decisions) below. Built so far: W1 and W2 in the web app, W3 and W4 in part (renaming, pinning and archiving a chat and adding files to the Library are still missing), D1 and D2, the thin window for Linux with its comforts, H1, the [helper](desktop.md#the-helper-steps-on-this-computer), and P1, the packages. **X1 is done with 1.2.0:** the full app is gone from the repository. Its last state is the tag `v1.1.0` ([code](https://github.com/FelixSteindorff/PuckAgent/tree/v1.1.0/harness), [page](https://github.com/FelixSteindorff/PuckAgent/blob/v1.1.0/docs/desktop.md)). Open are the rest of W3 and W4, H2, H3, H4, P2 and P3. M1 was left out: what to [take along by hand](desktop.md#former-app) is listed instead.

Sections 1 to 7 describe the full app as it was when this was written. Line numbers are of that commit, and the files they name are in the tag.

The iPhone already left the thinking to the account's server ([hub.md](hub.md#the-account-s-server)). The desktop app still carried an agent of its own on DeepSeek Harness (dsh). This page says what it could do, what happened to each part, and in which steps a thin app replaces it.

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

**D1. Thin window for Linux (M).** Built, see [desktop.md](desktop.md#puck-preview). Address page, web app, navigation guard, offline page, menu, accessibility switch in the code, bridge with version and theme. No helper.
Check: tests of guard and address; foreign pages, redirects, embedded frames and other ports; AT-SPI test; Orca. Installed beside the old app. Back: remove its folder.

**D2. Comforts (M).** Tray (the app stays reachable with the window closed, one *Quit* ends app and helper), autostart, key, notifications, number, downloads and *open*, find in page, notice of a new version.
Check: each with window open, hidden and closed; autostart with Orca. Back: each has a switch.

### Helper

**H1. Helper core (M).** Built, see [desktop.md](desktop.md#the-helper-steps-on-this-computer). It took the pushed cards of H2 with it, because the level needs an answer from the phone; it runs only with the app so far, not alone. Lazy `nanomuse/tools/__init__.py`, `nanomuse helper`, the switch, the rules of `feat/berechtigungen` enforced on this computer, a copy before replacing, `info`, `notify`, `files`, `file.get`, `file.put`, `open`, `shell`, dialog in the app, key from the server. `delegate` refuses a computer without `task`.
Check: throwaway relay and server; for each action and level allowed, asked, refused, no answer; links that lead into a locked store; the copy brings the old file back; server asks at night; no model code loaded (test on the import list). Back: switch off, sign the device out.

**H2. Answer on the iPhone, one question instead of two (S).** Pushed cards and refusal of the asker's own answer came with H1. Left: `info` names what is asked here, so that the server leaves out its own card.
Check: answer on both at once, late, by the wrong device. Back: revert; the dialog on the computer stays.

**H3. Hands (L).** `screen`, new `hands.*` actions, `device` for the server's tools, frame, capsule, Stop.
The card that asks to use an app names it by what the system knows about it (bundle id, path of the program, signature), not only by the name it shows: an app may not pass itself off as another by its display name. The former app had this rule in its tests.
What is kept for it: `nanomuse/computer/` and, for macOS, the Swift app in `harness/desktop/mac/computer-use`. The operator of the former app (`operator.ts`) is in the tag.
Check: Xorg in Xvfb, scaled screen, Stop without a network, sensitive words still ask. Back: do not announce the actions.

**H4. Coding agents (S).** `coding.*` from `nanomuse/coding/`.
Check: existing tests, start and stop from the web app. Back: do not announce.

### Move and switch

**M1. Take over the rest (M).** A program that reads the old folder, shows what it found by kind and number, and after a yes sends skills and library to the server and lists the schedules. Keys are never printed.
Check: made-up folder; twice gives nothing twice; the old folder is unchanged byte for byte. Back: imported things are marked and can be removed together.

**P1. Linux delivery (S).** Package, licences of the helper, sizes measured again. **P2. Windows (M). P3. macOS (L)**, with *Computer Use*. Before both: a token per device.
Check: install, update, remove on real systems. Back: no release.

**X1. The old app goes (M).** Done with 1.2.0. The plan asked for a trial of at least two weeks first; the owner ended it early. Catalogue sources moved, the tests were read and those with a rule that still holds were written anew, `harness/dsh-nanomuse` and the dsh part of the shell are deleted, documents and notices changed.
Back: an installed old app stays installed, its folder is untouched, and the tag `v1.1.0` has everything.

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

## How this was found

Code read at `d1b71a50c`; two of the lists (features, accessibility and data) come from separate read-only passes and were checked by sample. Size and memory of the running app were read from the outside. The Electron and helper probes ran in a throwaway folder with a throwaway server and are not in the repository. Not tried: Windows, macOS, Wayland, Orca with the probe, passkeys in Electron (no built-in authenticator was reported, a security key was not tried).
