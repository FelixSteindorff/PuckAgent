# Roadmap

## Puck: the next versions {#puck}

The order Puck's own versions are planned in, without dates. New functions raise the middle number, fixes alone the last one, and every delivery the build. What turns out to be wrong on the way is changed here.

- **1.3.0, performance.** The same answers with less to read: the tools of connected services described in short and in full only when needed, old tool output shortened for the model, older conversation summed up, a search in all chats that Puck can use too, and a page that says what the models cost in tokens and time. What is stored stays whole.
- **1.4.0, sources.** One place that says for every source and every group of them: off, only when asked, or automatic. The iPhone becomes a source too, also while its app is closed, with the same choice for each of these:
  - Places: arriving, leaving and larger moves, by the location events of iOS that use little battery. They go to your own server only.
  - Events: an action for Shortcuts with which the iPhone quietly tells Puck something, such as getting up, a Focus or the car, without a chat coming of it.
  - Health: new data in the background, as far as iOS allows it.
  - Questions to the iPhone while the app is closed, by silent notifications. iOS decides whether and when they arrive, so this cannot be promised every time.
  - Movement: walking, driving, standing still.
- **1.5.0, new connectors.** More services to connect. Among the first is an account for contacts (CardDAV, for example iCloud or Nextcloud), to read and to write, built like the calendar account (CalDAV). The tool `contacts` that is there learns it; there is no second one.
- **1.6.0, Android as a connection to the server.** The Android app talks to your server, as the iPhone app does. It offers the same sources as the iPhone, and the notifications of all apps and the music that is playing, with the same choice for each.
- **1.7.0, preparing purchases.** Puck gets a purchase ready. Buying stays a step you confirm yourself.

Ideas for later, without a version:

- **Read as text.** A page that reads badly with a screen reader gets a second view: Puck takes its headings, paragraphs, lists and tables out and shows them as a view of its own. The page itself stays closed off as it is, without scripts.

What each version brought is in the [changelog](../CHANGELOG.md). To help with one of these, open an [issue](https://github.com/FelixSteindorff/PuckAgent/issues) first. nanoMuse has a [roadmap of its own](https://github.com/nano-muse/nanoMuse/blob/main/docs/roadmap.md).
