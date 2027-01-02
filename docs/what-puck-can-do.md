# What Puck can do, and what it may do

The first half of this page lists what Puck does for you. The second half says what it may do on its own and when it asks.

Puck runs on your server. The browser, the iPhone and the Linux app show the same chats, tasks and settings.

## What Puck can do

### Talk with you

- **Answer and do.** Puck searches the web, reads pages, writes and changes files, and runs commands on the server. You can send it photos and files.
- **Reply to one message.** *Reply* under a message or a post tells Puck exactly what you mean.
- **Questions.** When Puck needs a decision from you, it offers answers to tap. The question stays open until you answer or write something else, also for days.
- **Side chats** keep separate matters apart. *Discuss in a new side chat* takes a post from the Feed along.
- **Search** finds chats by what was said in them. Puck can look something up in an earlier chat too, when you ask.
- **Voice messages.** You record, your server turns it into words, and the recording stays beside them as long as you choose. This needs a model that recognises speech: [Models](models.md#speech).
- **Calls.** You talk with Puck as on the phone and can interrupt it. This needs the service for calls on the server: [Calls](app.md#calls).

### Take work off you

- **Tasks.** The page shows what is running, what comes next and what waits for you. *Stop* ends a task.
- **Routines** repeat: at a time, or when something happens, such as a new mail or your iPhone arriving at a place you named. Say "every Friday at four, remind me to write down my hours".
- **Goals** are larger plans with steps. Puck works on them, asks how it is going and adjusts the plan with you.
- **The Feed** has posts about what matters to you: finds from the web, open matters, your day. Under *Feed settings* you say what it should be about.
- **Ideas** are suggestions for what you could ask.
- **The Library** keeps the files and pages Puck made for you.

### Know you

- **Memory.** Puck remembers what you tell it. *Settings → Memory* shows every entry. You can add some, have Puck forget others and undo changes.
- **Name and personality** are yours to choose.

### Use your services and devices

- **Mail, calendar, contacts, messengers** and other services: [Connecting services](connecting-services.md).
- **Web sites.** Puck uses a browser on the server. Where a page wants a sign-in or a check, it hands the page to you.
- **The iPhone's data,** each only after you allowed it in iOS: photos, location, health, home, calendar and reminders among others, while the app is open. From app 1.4.0 on the iPhone can also tell something while the app is closed: that you came to a place you named or left it, your nights and workouts, and what you let a shortcut say. Puck can then also ask the closed iPhone, for example where it is, though iOS does not always let the question through: [What the iPhone tells](app.md#the-iphone-tells-something).
- **Your Linux computer:** files and commands, once you switch on *Puck may use this computer* in the Linux app: [The helper](desktop.md#the-helper-steps-on-this-computer).

### What it does not do yet

- There is no app for Windows or macOS. The web app works there in the browser.
- The Android app is an older line of its own. It is not offered ready-made and has not been tried on real devices.
- The Linux app cannot use the mouse, keyboard or screen of the computer.
- Puck brings no ready connection for Signal or WhatsApp: [Messengers](connecting-services.md#messengers).

## What Puck may do

### Three levels

One setting decides: **How often should Puck ask?** In the web app it is under *Settings → Safety · Sentinel*, on the iPhone under *Settings → Permissions*. It holds for all your devices. Only you can change it, Puck cannot.

- **Cautious.** Asks before it changes anything or gives something out. Reading and searching is free.
- **Balanced.** Reads and creates on its own. Asks before commands, before changing what was already there and before using a screen. New installations begin here.
- **Independent.** Decides for itself and tells you briefly afterwards what it did.

### What Puck may read

For each source, or for a whole group, you choose one of three:

- **Automatically.** Routines, the Feed and Puck's own thinking may read it too.
- **Only on request.** Only when you ask in the chat or on a call, and what was read stays in that conversation.
- **Off.** Not at all.

In the web app this is *What Puck uses* at the top of *Settings → Connections*, on the iPhone *Settings → Sources* (app 1.4.0 or newer). Everything begins on *Automatically*, except private messages of a messenger: those begin on *Only on request*. [The details](app.md#what-puck-uses)

### When Puck asks {#when-puck-asks}

**Each time, at every level:**

- before it sends or publishes something in your name, such as a mail, a message or a post
- before it buys, orders or books
- before it deletes something for good, or runs a dangerous command
- before it uses a login from your password vault

**Also at every level, once in a task for each place:** before it passes private data on to a place you did not name or choose. Private is, for example, what it read in your mail.

Everything else depends on the level. The whole table: [How often Puck asks](sentinel.md#levels).

### What a yes means

- A question has two answers, *Yes* and *No*, and says what the yes covers.
- A yes holds for the task under way and that kind of step. For the steps in the first list it holds once.
- With a no, Puck does without the step and says so.
- When you are away, the question waits on all your devices for up to a day. The rest of the work goes on. A restart of the server ends the waiting, and Puck has to ask again.
- What a stranger writes in a mail or on a web page can never say yes for you.

### More certainty for buying and deleting

You can have Puck ask for more than a yes before it buys or deletes for good: Face ID, Touch ID or a PIN on the iPhone, a passkey or a PIN in the web app. Set it up under *Settings → Confirm buying and deleting* on the iPhone, or under *Settings → Safety · Sentinel* in the web app. How it works: [Confirming by hand](sentinel.md#by-hand).

### Your data

- Keys and passwords are stored encrypted on your server. The model does not see them.
- What you write goes to the model you chose. With a model at home it stays at home, unless you allow one on the internet to [step in](models.md#from-home-to-the-internet).
- *Settings → Data controls* in the web app has *Download your agent data*, and switches for what your devices share.

The details, also what leaves your devices: [Privacy](privacy.md).

No safeguard is perfect: a model can misunderstand you. So begin with *Balanced*, and read the question before you say yes. What the protection covers and what it does not: [What this does and does not protect against](sentinel.md#what-this-does-and-does-not-protect-against).
