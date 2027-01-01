# Puck

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/puck/Puck-Logo-auf-dunkel.svg">
  <img src="assets/brand/puck/Puck-Logo-auf-hell.svg" alt="" width="294" height="100">
</picture>

Puck is a personal agent that runs on a machine of your own. It answers, does things for you, and keeps working when you close the app. It is the same Puck on every device: in the browser, on the iPhone and on Linux.

**New here?** Three short pages, each read in a few minutes:

- [Getting started](docs/getting-started.md): sign in, choose a model, the first message, notifications, VoiceOver
- [What Puck can do, and what it may do](docs/what-puck-can-do.md): functions, the three levels, when it asks
- [Connecting services](docs/connecting-services.md): mail, calendar, messengers and more, and what you need for each

Puck is built on [nanoMuse](https://github.com/nano-muse/nanoMuse) 1.0.12 and shares most of its code. It is a separate project, not affiliated with nanoMuse, and early: expect rough edges.

## What Puck can do today

- **Chat** in one main chat and as many side chats as you like, with photos and files. *Reply* answers a single message or a post. The search finds what was said.
- **Voice messages and calls.** Record a message, or talk with Puck as on the phone and interrupt it. Both use the models for speech that you choose.
- **Tasks.** See what runs, what waits for you and what comes next, and stop it. Routines repeat at a time or when something happens, goals are larger plans with steps.
- **Feed.** Posts about what matters to you, with finds from the web.
- **Memory** that you can read, add to and correct.
- **Services.** Mail, calendar and contacts, more than 80 others from a list, and any MCP server.
- **Messengers.** Talk to Puck from Telegram, Feishu, DingTalk or WeCom. It can write to people through a messenger service you run yourself; Puck brings none.

Puck is built to be used with a screen reader. On the iPhone a message or a post is one element with its actions in the VoiceOver rotor.

## What it may do

You choose one of three levels, and it holds for all your devices:

- **Cautious:** asks before it changes anything or gives something out.
- **Balanced:** reads and creates on its own, asks before commands and before changing what was already there. New installations begin here.
- **Independent:** decides for itself and tells you afterwards.

At every level Puck asks each time before it sends something in your name, buys something, deletes something for good or uses a login from your password vault. For buying and deleting you can ask for more than a yes: Face ID, Touch ID, a passkey or a PIN. [The whole table](docs/sentinel.md#levels)

## What is different from nanoMuse

- One command sets up a server of your own: the agent, its web app and the relay the devices sign in to. There is no default server: nothing goes to a relay you did not choose.
- The server does the thinking. Goals, routines and the feed run there, once, and every device shows the same.
- One choice of model for the chat and one for background work, valid for all devices. Models added on the server, including a ChatGPT subscription, can be used by all of them.

## Install the server

You need a virtual machine or a computer with Debian 13 or a recent Ubuntu, 2 cores, 4 GB of memory and 20 GB of disk, and access to a language model: any address that speaks the OpenAI format, in the cloud or in your own network.

```sh
sudo apt install -y git
git clone https://github.com/FelixSteindorff/PuckAgent.git
cd PuckAgent
sudo bash server/install.sh
```

It asks for your e-mail address, the model and, if you have one, a domain. For a released version it downloads ready images, for x64 and arm64; otherwise it builds them on your machine. At the end it shows the link to the web app and the server address for the apps. [More about the server](server/README.md): updates, backup, access from outside, mail for the sign-in codes.

## Apps

<!-- TestFlight: once Apple has approved it, put the public link at *iPhone* below and in docs/getting-started.md, docs/index.md and docs/ios.md, and take it out of *Not there yet*. -->

- **Web:** the link the installer shows.
- **Linux:** a window for the web app. The [release page](https://github.com/FelixSteindorff/PuckAgent/releases/latest) has it as `.deb`, `.rpm` and archive for x64 ([how to install it](docs/desktop.md#packages)).
- **iPhone:** a public test version through TestFlight is being prepared, its link will stand here. Until then you build the app with Xcode and your own Apple developer account: [release/README.md](release/README.md).
- **Android:** the code is here and carries the Puck name, but is only built automatically so far, not tried on real devices.
- **Windows, macOS:** there is no app yet. The web app works there in the browser.

In every app, enter the server address first, then sign in with your e-mail address and the code.

Version and build are counted alike on every device. *Settings → About* shows them for this device and your others ([how it is counted](docs/every-device.md#versions)).

## Not there yet

- A public test version of the iPhone app.
- Ready-made apps for anything but Linux on x64.

What the next versions are about: [Roadmap](docs/roadmap.md).

## Take part

Issues and pull requests are welcome, in English or German. Please never put keys, addresses or private messages into an issue. Changes that help nanoMuse too are best offered [there](https://github.com/nano-muse/nanoMuse) first; this project merges it regularly.

- `nanomuse/`: the agent and its server (Python). `web/`: the web app (React).
- `cloud/`: the relay. `harness/`: the desktop app. `android/src/ios/`: the iPhone app.
- `server/`: installation. `release/`: building the apps.
- `scripts/puck_brand.py`: run it after merging nanoMuse; it sets the visible names and addresses again. `scripts/gone.py` names what the merge brought back that Puck has taken out.

Tests: `pip install -e ".[dev]"`, then `pytest` here and in `cloud/`, `npm test` in `web/` and `harness/desktop/`.

[docs/index.md](docs/index.md) leads to the other pages, which describe the parts in depth. The pages about research, the design and the releases before 1.1.0 are nanoMuse's own.

## Licence

GPL-3.0-or-later, like nanoMuse. See [LICENSE](LICENSE), [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Thanks to the nanoMuse and OpenMinis authors.
