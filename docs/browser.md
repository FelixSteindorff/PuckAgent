# The browser

> **Partly a design record of the Python line.** The Playwright backend, the actions, the
> logged-in `fetch` and the testing below are the Python runtime's and still hold on a
> computer. The phone half (the `device` backend, the virtual display, the protocol under
> *How the phone's browser works*) belonged to the Python-line Android app; in the current
> Android app the browser is OpenMinis's `browser_use` tool, and a page that needs you is
> handed over through its `hand_over` action ([android.md](android.md#what-the-phone-does)).

The agent has one browser tool and two browsers to run it in: Chromium through Playwright on the computer the server runs on, and the phone's own WebView inside the Puck app. The tool is the same either way (the same actions, the same numbered elements on the page, the same pictures in the chat, the same take-over), so a skill written against one works on the other, and a task can move from the desk to the phone without changing a line.

Where the browser sits in the order of things: the agent reaches a service through its API, MCP server or command-line tool first; then through a **logged-in `fetch`** (a request that carries the browser's cookies, no page rendered); then through the browser page itself; and only last through the screen of an app on the phone ([gui.md](gui.md)). The browser is rung two and three of that ladder.

## Two backends

| | `playwright` | `device` |
| --- | --- | --- |
| Runs | on the server, Chromium: headless, or with a window ([below](#headless-or-with-a-window)) | in the Puck app on the phone, an offscreen WebView |
| Needs | `pip install "nanomuse[browser]" && playwright install chromium` (or the `-browser` Docker image) | the app connected, either flavour; the local build always has it |
| Logins live in | `<workspace>/browser-profile/`, a persistent profile, so a login survives a restart (on the server from `server/install.sh`: `browser-profile/` in the data directory, out of reach of the agent's commands); it is never listed, served or sent to another device | the app's WebView cookie store, on the phone |
| Take over | from the browser card: tap the picture to click, type, press Enter | the same WebView slides up in the app: no reload, same cookies, your fingers on the real page |
| Sites see | with a window: Chrome on Linux; headless: the profile's user agent | Android WebView (or the profile's user agent) |

`backend = "auto"` (the default) uses the phone when a Puck app with a browser is connected and Playwright otherwise. On the phone's local build there is no Chromium (PRoot cannot start one), so the WebView is the browser, always.

```toml
[browser]
enabled    = true
backend    = "auto"     # auto | playwright | device
profile    = ""         # mobile | desktop | "" (the backend's own: mobile on the phone, desktop on a computer)
headless   = true       # Playwright only; false: with a window
timeout_ms = 30000
```

`NANOMUSE_BROWSER_ENABLED=1` switches the tool on; `NANOMUSE_BROWSER_BACKEND` picks the backend. On the phone (`NANOMUSE_DEVICE=android`) the tool is on by default.

### Headless or with a window

`headless = true` runs Chromium's small headless build. `headless = false` runs the ordinary browser with a window: on your desktop when the machine has one, else on a virtual screen that only the browser can reach (Xvfb, `apt install xvfb`; without it the browser stays headless and the log says so). The virtual screen runs only while the browser does.

The `-browser` Docker image uses the window. It sets `NANOMUSE_BROWSER_HEADLESS=0`, and this variable wins over `config.toml`; `NANOMUSE_BROWSER_HEADLESS=1` goes back to headless. The profile is the same either way, so sign-ins stay when you change it. Only one running copy can use a profile with a window at a time.

With a window some sites turn the agent away less often, and it needs more memory. Measured on 30 December 2026 in the image, with Chromium 161 and a new profile, from a home connection:

| | headless | with a window |
| --- | --- | --- |
| Memory of the browser and what runs beside it, empty | 254 MB | 380 MB |
| The same with a news page open | 454 MB | 590 MB |
| 14 well-known sites opened twice: refused or asked for a check | 4 sites | 2 sites |

It is no disguise. The browser says that a program drives it (`navigator.webdriver`), and with a window the desktop profile gives Chromium's own user agent. A site can still ask for a check or refuse.

Sites are asked for the language of your screens, or the reply language when you set one.

A program that embeds the runtime and brings a browser of its own (a remote browser service, say) does not need a third setting: it gives the `Browser` tool a `backend_factory`, a callable returning a `BrowserBackend` (`nanomuse/tools/browser_backends.py`, the interface the two built-in backends implement). A new session then takes that backend instead of Playwright or the phone, and from there nothing differs: the same actions drive it, the app shows its frames and can take it over, `close` and the tool's cleanup close it, and the Sentinel sees every URL before it is opened. Until the first session the app is told the kind `custom`; after that, the backend's own `kind`. The factory is asked again only after its backend was closed, so one session keeps one backend.

## What the agent can do

The tool's actions, identical on both backends:

| Action | What it does |
| --- | --- |
| `navigate url` | open a page; the reply lists the interactive elements on it, numbered |
| `extract` | the page's text (the first several thousand characters) |
| `click n` | click element `n` from the last listing (by its centre, what a finger would do) |
| `type n text` | fill element `n`, with the page's own input events so React and Vue forms notice |
| `key key` | press Enter, Tab, Escape … |
| `scroll dy` | scroll by pixels, negative for up |
| `back` | one step back in history |
| `wait [seconds]` | a pause of up to 15 s for a page that is still drawing itself (a single-page app after `load`), then the page state |
| `screenshot` | a fresh picture for the chat card |
| `fetch url [method] [body]` | an HTTP request with the browser's cookies, no page rendered: an order list as JSON, an `.ics` behind a login, a form post |
| `profile name` | present as `mobile` (412×915, a phone's user agent) or `desktop` (1280×900), or a custom user agent and size |
| `close` | close the page; the profile and its cookies stay |

`navigate` accepts public HTTP and HTTPS destinations only. It checks the initial host and
the final URL after navigation, so `localhost`, private addresses and a public URL that
redirects into the local network are refused. Playwright sends browser traffic through a
loopback SOCKS proxy that resolves each host once, rejects the full answer when any address
is not globally routable, and connects to the validated numeric address. Redirects and
subresources use the same path, so DNS cannot change the destination between the check and
the connection.
Local file and custom browser schemes are refused before the agent reads, screenshots or
operates the current page. Blank and inline documents (`about:blank`, `about:srcdoc`),
data URLs and blob resources remain available. The browser's `fetch` follows HTTP(S)
redirects only. The user's own take-over view continues to show the page they are using.

Every action that changes the page sends a frame to the chat: a JPEG of the page, its title and URL, and a caption of what just happened ("Clicked 'Sign in'"). Frames are the size of the profile's viewport in CSS pixels, so a point on the picture is the same point on the page; the take-over relies on that. They stay in memory on the server for the session; the last dozen per chat.

From a script inside the sandbox on the phone the same tool is `nanomuse-browser <action> …` ([local-runtime.md](local-runtime.md#the-python-side-on-a-phone)): `nanomuse-browser fetch https://example.com/api/orders` is rung two from the shell, under the same Sentinel.

The Python runtime saves explicit screenshots under `<workspace>/screenshots/` with a
timestamped filename. Shots taken within the same second get separate names such as
`20260101-120000-2.jpg`, so the earlier picture remains available.

## Logging in

A page that wants a login is the user's job, not the model's. The agent stops at the form and hands the page over (`browser` → `hand_over`, with the reason: *sign in to 12306*, *type the code from the SMS*, *solve the CAPTCHA*, *confirm the payment*); the user does it and presses **Done**; the agent continues with the page as it is. The browser card in the chat is where that happens, and the same card appears when the user takes over first:

- **On the server's Chromium**: *Take over* on the card (or the agent's hand-over), then tap the picture to click, scroll, go back, type into the focused field, press Enter, or open a URL; **Done** returns the page. The frame is the page; the taps are mapped onto it; the picture refreshes every second while you have it. In the web console the frame also takes the keyboard while you have the page: Tab to it, the arrow and Page keys scroll it and Enter presses Enter on the page; the buttons under it do the rest without a pointer.
- **On the phone**: *Take over* slides the real WebView up as a sheet in the app, not a picture of it. Sign in with the phone's keyboard, its autofill and its password manager, and tap **Done**. The view goes back offscreen and the agent is told the page was handed back; its next look shows what you left.

### The page as text and controls

The picture is of no use to a screen reader. *Open the page* on the *Your turn* card, or *Use it as text and controls* in the browser view, shows the same page as headings, text, links, buttons, fields, boxes and lists of the web app itself. Each has the name, the role and the state the site gives it; one without a name says so. It works with the keyboard alone, and what you do there happens on the real page.

- The page is read again after each action and every few seconds. The focus stays where it is. Messages and errors of the site, a new page and a window that opened are announced; the rest changes silently.
- Embedded frames are included, so a sign-in or a payment form inside one can be filled. A window the site opens comes to the front, and *Previous page* closes it.
- A message box of the site (`alert`, `confirm`) is not shown as a box: its text is announced.
- *Show the picture* goes back to the picture. The view you chose last opens the next time.
- Not possible there: uploading a file, and anything the site only draws as a picture without a description. A check that wants pictures picked stays a check for eyes.

### While the page is yours

While the page is yours (a *hold*), every browser action of that conversation waits, and other chats and routines do not read, use or close the page either. The agent waits until ten minutes have passed since you last did something there, then carries on with what it sees and says you did not come back. When the agent hands the page over, devices that take notifications get one with the reason. The chat, the live stage, the capsule and the browser viewer all show the same *Your turn · <reason> · Done* card. Over the API: `POST /api/browser/{thread}/control` with `take_over` / `handed_back`, or `POST /api/holds` and `POST /api/holds/{id}/done`; `GET /api/state` lists the open holds. `GET` and `POST /api/browser/{thread}/page` read and use the page as controls, only while you have it.

Passwords go to the website, never through the model, the chat, the audit log or the log file. What the model sees is the page after you are done. On a site where you typed something, it is told that a field is filled in and not with what; that holds until this browser is closed. In pictures of such a site, those in the chat and those saved to the workspace, its fields are covered. While you have the page you see them uncovered; those pictures are dropped when you hand it back. The value of a password or code field is never read from the page at all, for the model or for you. Chromium's own saving of passwords and form entries is off in this browser. The agent asks in words (`ask_user`) only for things it needs to know (which account, which date), never for a password or a code.

Cookies persist. On the server the Playwright profile is a real Chromium profile directory; on the phone the WebView's cookie store is flushed to disk after every navigation and `fetch`. Session cookies (the kind without an expiry, which a browser drops when it closes) do not survive a server restart on either side, so a site that uses only those asks again after `nanomuse serve` restarts; most sites set a longer "remember me" cookie once you tick the box.

### Signed-in sites

*Connections → Signed-in sites* lists the sites where you entered a password or a code in this browser and that still keep something here. *Sign out* deletes the site's cookies and storage in this browser, subdomains included. The site is not told, so its own list of sessions may show this one until it ends. Sites that only left cookies are under *other sites*; a sign-in from before this list existed is there too. Over the API: `GET /api/browser-sites`, `DELETE /api/browser-sites/{site}`. The phone's own browser is not covered.

### Filling fields from a vault

With the password vault (`tresor/README.md`) set up, the tool `saved_login` signs in for you after your yes: `fill` puts the login into the form and sends it, `code` does the same with a one-time code. `nanomuse/tools/browser_login.py` does it in one step under the browser's lock: find the form, ask the guard for exactly this address, write, send, empty the field. Meanwhile the browser reaches that site alone. It works in the server's own browser, and only where commands have [a user of their own](sentinel.md#commands-of-their-own-user). That browser writes down no history of visited pages, because a title could hold a password. A page that shows what was filled in comes back with `[hidden]` in its place and without a picture.

`Browser.fill_private(fields, origin=…)` in `nanomuse/tools/browser.py` is for code that holds secrets, not a tool action: the model cannot call it. It writes each value into its field directly. A field is named by its `ref` from `Browser.user_page()`, where `purpose` says what it takes (`username`, `password`, `new-password`, `code`, `card`). A value is written only if the document with the field has exactly the given origin at that moment. Until the call returns, no picture is taken and nothing is read from the page. Nothing is submitted, and no error or log line holds a value.

### Help with a captcha

Many captchas are pictures, and a person who cannot see them is locked out. With *Connections → Help with captchas* on (`browser.captcha_help`, off by default) the agent tries one for you when you ask. Some sites and captcha providers forbid this in their terms and can turn the browser or your account away.

There are two ways to ask: say it in the chat ("solve the captcha for me"), or press *Solve the captcha for me* beside the page while you have it. The Sentinel checks this for every single try ([sentinel.md](sentinel.md#captchas)):

- Your wish holds for one captcha on one site and ends with the turn. Routines, goals and other runs nobody typed never get it, and a page, a mail or a document cannot ask for it.
- Three failed tries on a site are all for half an hour, whoever asks. At most three captchas an hour are solved on one site.
- A site that turns the browser away as a whole is left alone for a day.

The model of the chat gets a picture of the captcha alone, not of the page. The picture is deleted after the call. There is no solving service and no disguise: the clicks are ordinary clicks of a browser that says it is driven by a program. It knows the check boxes of reCAPTCHA, hCaptcha and Turnstile, the picture tests of the first two, and a picture with a field beside it. In the last case it types the characters in and leaves sending the form to you or to a step of its own. It does not drag puzzle pieces.

Afterwards it says whether it worked. If not, the page is yours, with the ways that are left: a version to listen to when the captcha has one, hCaptcha's [access for blind people](https://www.hcaptcha.com/accessibility), or asking the people behind the site. The button also gives you the picture in words. reCAPTCHA's version to listen to can be [played in the web app](#listening-to-a-captcha); the sound of any other plays on the server and does not reach you, so that way needs the page on your own device. A model that declines is not asked again, and you are told. A model that takes no pictures can only press a check box.

Over the API: `POST /api/browser/{thread}/captcha`, only while you have the page. It needs the server's Chromium; the phone's browser is not covered.

### Listening to a captcha

reCAPTCHA has a version to listen to, and it hands the recording out as a file. While you have the page, *Listen to the captcha* beside it in the web app opens that version and plays the recording where you are. You listen and type what you hear yourself: no model and no speech recognition takes part, so it needs no switch.

The focus goes into the field *What you hear* and stays there. Enter plays the recording while the field is empty and sends what you typed otherwise; Ctrl and Enter plays it again at any time. There are buttons to play from the beginning, to pause or continue, for another recording and to send, and a box for *Slower*. Nothing is announced while you listen, apart from the answer to something you pressed yourself. When the answer was not enough, a new recording is fetched and you are told; reCAPTCHA sometimes wants several in a row.

- The browser on the server loads the file with the session of the open page, and only from the recording's path on `www.google.com` or `www.recaptcha.net`, the one the captcha itself is on. There is no way to have it fetch another address.
- At most 1 MB and one minute. Puck passes it on and does not cache it or write it to a file, the log or the audit log (the browser on the server treats it like any other part of the page), and the web app drops it when the captcha is solved, when you close it and when you hand the page back.
- reCAPTCHA can refuse a recording to a browser it does not trust, for example on a server in a data centre. The web app says so. Then the page on your own device is the way that is left.
- hCaptcha has no version to listen to and offers [access for blind people](https://www.hcaptcha.com/accessibility) instead. Turnstile's documentation names none either. The recording of a captcha that belongs to the site itself is not fetched.

Over the API, only while you have the page: `POST /api/browser/{thread}/captcha/listen` and `/captcha/answer`.

### What does not work, and why

- **Google accounts cannot sign in inside a WebView.** Google refuses embedded sign-in (`disallowed_useragent`) for good reasons. The take-over sheet has an arrow that opens the same URL in the system browser, but a login made there stays in Chrome, not in Puck's WebView. For Google services use the API path (a calendar's private `.ics` link, an app password for mail) instead of the browser; on the server's Chromium a Google login works but may be challenged as "not secure".
- **A QR code cannot be scanned on the same phone.** Sites that log in by "scan with our app" (微信, 支付宝, 淘宝 …) show the code where the camera would need to be. On the phone's browser this is a dead end; on the server's Chromium you scan the frame in the chat with the phone, which is the one case where the server's browser is the easier one.
- **Passkeys are not portable.** A passkey created in the phone's Chrome belongs to that browser's credential store; the WebView does not see it, and Chromium on a server has none. Password-and-code logins work everywhere.
- **Downloads** land in the workspace: `<workspace>/downloads/` on the server (Playwright) and in the local build on the phone (where the agent can read them); in the connect build, whose agent is on the computer, they go to the phone's Downloads folder.
- One page at a time. On the server's Chromium a window the site opens comes to the front and going back closes it; on the phone a link that wants a new window opens in the same page.

## How the phone's browser works

The WebView must think it is on screen: a hidden WebView throttles `requestAnimationFrame` to nothing and timers to one a second, and many pages never finish loading. The app therefore gives it a screen: a private **virtual display** (an `ImageReader` surface, seen by nobody) with a `Presentation` window on it holding the WebView. Chromium composes frames into that surface at full speed whether or not the app is on screen; the latest frame is what a `screenshot` returns, so video, canvas and WebGL come out as they are. Measured on the emulator with the app in the background: 60 rAF/s, `setInterval(10 ms)` at 100/s, `visibilityState = visible`. On a device that refuses a virtual display the WebView falls back to being measured and drawn by hand.

Taps are injected as touch events at the element's centre, typing goes through the page's own setters plus `input` / `change` events (so frameworks notice), Enter presses the key. The one page is a singleton; the take-over moves that same `WebView` object into the sheet's container and back, so nothing reloads. Cookies, including third-party ones, are on; `CookieManager.flush()` runs after every load and `fetch`.

### The protocol

The phone announces `{"kind": "device", …, "browser": true}` when its socket opens; the server then sends `device_request` messages with `op: "browser"` and answers arrive as `device_result` with the same `id`. The ops, from `nanomuse/tools/browser_backends.py` (`DeviceBackend`), implemented in `android/…/browser/DeviceBrowser.kt`:

```
open      {user_agent, width, height, mobile}  → {url, title, width, height, …}
navigate  {url}                                → {url, title, …}
evaluate  {js, arg}                            → {value, encoded: "json"}   runs (js)(arg)
tap       {x, y}                               → {}                          CSS px of the viewport
type      {text}                               → {}                          into the focused element
key       {key}                                → {}
scroll    {dy}                                 → {}
back      {}                                   → {url, title, …}
settle    {timeout_ms}                         → {}
screenshot {quality}                           → {jpeg: base64, width, height}
state     {}                                   → {url, title, width, height, loading, user_control, host}
fetch     {url, method, headers, body}         → {status, headers, body, url}   with the WebView's cookies
profile   {user_agent, width, height, mobile}  → {}
close     {}                                   → {}
```

An unknown op or a failure comes back as `{"ok": false, "error": "…"}`, a message the model can read. Another app that wants to lend its browser to a Puck server implements these fourteen ops and the hello.

## Testing it

`tests/test_browser.py` runs the tool against a fake backend (parity of the two, frames, the take-over hand-back) and, when Playwright and Chromium are installed, against the real one (the persistent profile, cookies across a restart, `fetch` with a session, the profile switch). The phone side has been driven end to end on an Android 13 emulator: every op above, cookies set by a page arriving in `fetch`, typing landing in the right field, the take-over sheet showing the same live page and the hand-back reaching the server. What still wants a real phone: vendors' battery managers pausing the app's process, and the virtual display on Android 8–10.
