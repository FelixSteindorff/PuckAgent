# The desktop app

A window for the web app of your own server, for Linux. Puck thinks on the server; the app shows it and does nothing on the computer unless you switch the [helper](#the-helper-steps-on-this-computer) on. There are two forms of it with names of their own on the disk: the [packages of a release](#packages), called `puck-app`, and the preview you build yourself, called `puck-preview`. Where this page says `puck-preview`, the packages have `puck-app`.

For Windows and macOS there is no app yet. The web app of your server works there in any browser.

## What it cannot do yet {#open}

- **Mouse, keyboard and screen of this computer.** The server's agent cannot look at the screen or press anything there. The helper reads and writes files, runs commands and opens things.
- **Coding agents of this computer** (Codex, Claude Code, Cursor). The server shows and runs [those installed beside it](coding-agents.md).
- **Running without the window.** The helper runs only as long as the app does.
- **Windows and macOS.**
- **Messages of the operator of the relay.** The iPhone and the Android app show them, the web app and so this app do not.

What is planned for these is in [desktop-thin.md](desktop-thin.md#stages).

## Coming from the former desktop app {#former-app}

Up to 1.1.0 there was another desktop app, for Linux, Windows and macOS, with an agent of its own on the computer. It is no longer built and gets no more updates. Its last state is the version 1.1.0: [code](https://github.com/FelixSteindorff/PuckAgent/tree/v1.1.0/harness), [what it did](https://github.com/FelixSteindorff/PuckAgent/blob/v1.1.0/docs/desktop.md).

Nothing of it is deleted. Installed, it stays and starts as before, and its data stays in `~/.nanomuse/desktop` (`NANOMUSE_DESKTOP_HOME` moved it). This app neither reads nor changes that folder. Take along what you need by hand, then remove both yourself:

- **Chats** are on the server when both used the same account with sync on. A server that was signed in for the first time fetched only the newest 300 messages, so compare the lists first. The chats on the computer are in `sessions`.
- **Your own skills** are in `skills`, one folder each. Paste the text of a `SKILL.md` under *Skills* in the web app.
- **Files of the Library** are in `~/nanoMuse/Library`. Attach those you want on the server to a message.
- **Memory** travels with the account's sync. What is only on the computer is in `nanomuse/rooms.json`.
- **Schedules** of that app ran on the computer. Ask Puck for them again on the server, and switch them off in the old app first, or they run twice.
- **Connectors and the sign-in with ChatGPT:** sign in again on the server. A tool that ran as a program on the computer has to run on the server now.

The folder also holds keys and sign-ins. Delete it when you are done with it.

## Packages of a release {#packages}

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

The [former desktop app](#former-app) installed as a package lies in `/opt/Puck` as well, so apt or dnf refuses this one until that one is removed. Its data stays. Built from the repository it lies in your home folder and is not affected.

## The preview {#puck-preview}

Own id (`io.github.felixsteindorff.puck.preview`), own command and files called `puck-preview`.

**Install:** `release/linux-preview.sh` builds it and installs it for your user. `--build` only builds, `--install` installs what was built, `--remove` takes it away. It starts with `puck-preview`, and with `puck` where nothing else has that name. The commit is part of the version (`1.1.0+23.4276f7975`), so two states with the same build number can be installed next to each other; `--use <name>` changes between them.

## What the window does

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
- *Open Puck with a key from anywhere*: off. Five keys to choose from, Ctrl+Alt+Space first. It puts the focus into the message field; pressed again, it puts the window away. While the former desktop app runs, the key rests, because that app may use the same one.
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

**For a screen reader** the window is readable however it is started. Every window has Puck in its name. Questions and news of the app are pages in small windows: the message boxes Electron offers on Linux do not appear in the accessibility tree at all, which was measured here.

**Signing in to services.** The sign-in page of a service opens in the browser, and the server only accepts the program that began it. So the browser shows a code of eight digits at the end, and you enter it in the window ([app.md](app.md)).

**For the web app.** A notification sends the page the event `puck:open` with the place in `detail.url`; a page that goes there itself calls `preventDefault()`. Without that the app uses the message of the service worker, then the tab in the address, and loads a chat anew only when no message is half written. `nanomuseDesktop` has `platform`, `version`, `build`, `onQuickChat`, and `notifications()` with `onNotifications`: they read and turn the same switch as *Show notifications* above, so *Settings → Notifications* in the web app and the settings of the app always agree.

**Checks:** `npm run dist:release` makes the packages (the `.rpm` needs `rpmbuild`), `npm test` (addresses, guard, settings, package contents), `npm run check:thin` (the real window against throwaway servers), `npm run check:thin:background` (window open, hidden and closed, with a stand-in for the desktop's notifications), `npm run check:thin:helper` (the helper with a throwaway relay and server, questions by keyboard and in the accessibility tree) and `NANOMUSE_BIN=… npm run check:thin:orca` (the accessibility tree, by keyboard), all in `harness/desktop`. The last four need Xvfb; `-- --app <program>` or, for the last one, `-- <program>` tries a built app.

**Measured** on Linux x64: 275 MB on disk, 112 MB packed (`tar.gz`, before the comforts of D2); 309 MB of memory with the server's first page open, as the sum of `Pss` in Xvfb without a graphics card. Not measured: a long chat, and a real screen. The helper adds 47 MB on disk. Everything ran under X11; Wayland was not tried.

## The PIN for buying and deleting

Where a [confirmation](sentinel.md#by-hand) is set up, a yes to a purchase or a deletion for good opens a small window of the app. It names the step first, a command with its folder and whole up to 8,000 characters, then takes the PIN. *Not now*, Escape and closing answer nothing. The same window sets, replaces and removes the PIN; the buttons for it are in the web app under *Settings*, *Sentinel*.

- The PIN is typed on a page from the app's own files and sealed in the main process (`src/thin/confirm.ts`, `seal.ts`). The server's page can ask for the window, only shortly after somebody pressed something, and hears how it ended. It carries the sealed messages, because it has the token.
- Where the [password vault](sentinel.md#by-hand) confirms, the window takes its PIN and seals it for the guard. The page hands over the guard's key and the word it got when this app was connected to the vault.
- The app keeps the public key the PIN was last sealed for, the server's or the guard's. With another key the window warns first: that is right after `nanomuse confirm reset`, or when another device let the vault take over, and otherwise somebody may stand between the app and the server. Before the first use nothing can be compared.

**No passkeys in the app.** Tried with Electron 44.11.6 on Linux: there is no authenticator of the computer's own (`isUserVerifyingPlatformAuthenticatorAvailable()` is false), and the browser's dialog for a security key or a phone is missing. Without a key plugged in the request waits without a word, longer than its own time limit, and blocks the next one. With a simulated USB key that checks a finger itself it worked; one that would need its PIN typed failed at once. A real key was not tried. So the web app offers no passkey for this inside the app; in a browser on the same computer it does.

**Check:** `npm run check:thin:confirm`, with a real server, the real web app and an invented till.

## The helper: steps on this computer

*Puck may use this computer* in the settings is **off** at first. Switched on, a small program of the app carries out steps the server asks for: list, read and write files, run a command, open something, show a notification. It does not think, has no model in it and runs as long as the app does.

**Switching it on.** The server gives this computer a key of its own that ends after 90 days and is renewed before that; the app fetches it with the sign-in of the open page, so there is nothing to type. The key lies in the system's keyring, or in a file only you can read where there is none, and the settings say so. The computer shows up under *Devices*. Switching off ends the program and signs it out. Changing the address of the server switches it off as well.

**Who decides.** This computer, with the rules of `nanomuse/permissions.py` ([sentinel.md](sentinel.md#levels)). It judges each step anew, whatever the server says about it.

- Only the server that gave the key can ask for steps. Other devices of the account cannot.
- Sending, buying, deleting for good and dangerous commands ask at every level, each time. So does a file in a place that runs by itself, such as the shell's start files, autostart, or `usercustomize.py`, `sitecustomize.py` and `.pth` files of Python.
- A file that covers or replaces a program or a menu entry asks each time too: `~/.local/bin/ls`, or a `firefox.desktop` in your own menu folder. This counts for `~/.local/bin`, `~/bin` and what else of your home folder is in `PATH`. A new program under a name of its own does not ask for this reason. A folder of entries that a command links into your menu folder is taken away again, because its contents can change out of sight; one you linked there yourself stays.
- Any other yes counts for steps of the same kind in the same task, for an hour at most.
- A level that asks more often counts at once. One that asks less often needs a yes, here or on the phone, once. After a no, *Use the server's level here* in the settings takes it over later.
- Closed at every level: stores of passwords and keys, the settings, the rules and the key of the helper, and the folders, commands and menu entries of this app and of the former desktop app. Links are followed first, so a link that leads there is closed too.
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
