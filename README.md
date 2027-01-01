# Puck

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/brand/puck/Puck-Logo-auf-dunkel.svg">
  <img src="assets/brand/puck/Puck-Logo-auf-hell.svg" alt="" width="294" height="100">
</picture>

Puck is a personal agent that runs on a machine of your own. It thinks ahead, keeps goals and routines, writes you a feed of things it found, and is the same Puck on every device: in the browser, on the iPhone and on Linux.

[Deutsche Kurzfassung](docs/readme/PUCK_de.md)

Puck is built on [nanoMuse](https://github.com/nano-muse/nanoMuse) 1.0.12 and shares most of its code. It is a separate project, not affiliated with nanoMuse, and early: expect rough edges.

## What is different from nanoMuse

- One command sets up a server of your own: the agent, its web app and the relay the devices sign in to. No default server: nothing goes to a relay you did not choose.
- The server does the thinking. Goals, routines and the feed run there, once, and every device shows the same.
- One choice of model for the chat and one for background work, valid for all devices. Models added on the server, including a ChatGPT subscription, can be used by all of them.
- Built to be used with a screen reader. On the iPhone a message or a feed post is one element with its actions in the VoiceOver rotor.

## Install the server

You need a virtual machine or a computer with Debian 13 or a recent Ubuntu, 2 cores, 4 GB of memory and 20 GB of disk, and access to a language model: any address that speaks the OpenAI format, in the cloud or in your own network.

```sh
sudo apt install -y git
git clone https://github.com/FelixSteindorff/PuckAgent.git
cd PuckAgent
sudo bash server/install.sh
```

It asks for your e-mail address, the model and, if you have one, a domain. For a released version it downloads ready images, for x64 and arm64; otherwise it builds them on your machine. At the end it shows the link to the web app and the server address for the apps. [More about the server](server/README.md): updates, backup, access from outside, mail for the sign-in codes.

## Mail, calendar and more

In the web app under Settings, Connections:

- **Mail:** address and app-specific password, for as many mailboxes as you like. Gmail, Outlook, iCloud, GMX, WEB.DE, T-Online, mailbox.org and Fastmail are filled in for you. Sending asks first.
- **Calendar:** an account on iCloud, Nextcloud, Fastmail, GMX, WEB.DE, mailbox.org or any other CalDAV server, to read, add, change and delete events; the last changes can be taken back. Or a private link, read only.
- **Everything else:** as an MCP server.

Under Upcoming there is a switch *React to mail and events as they happen*. With it on, Puck goes through each new mail and each changed event within about a minute, does what can be taken back, and tells you only what matters. You can change the instruction it follows.

Notifications reach a browser when the web app runs over HTTPS, and the iPhone app when your server has a key from Apple ([how](server/README.md#notifications-on-the-iphone)).

## Apps

- **Web:** the link the installer shows.
- **Linux:** a window for the web app. From 1.1.0 on, the [release page](https://github.com/FelixSteindorff/PuckAgent/releases/latest) has it as `.deb`, `.rpm` and archive for x64 ([how to install it](docs/desktop.md#packages)). `release/linux-preview.sh` builds it from this repository and installs it for your user.
- **iPhone:** built with Xcode and your own Apple developer account, see [release/README.md](release/README.md).
- **Android:** the code is here and carries the Puck name, but is only built automatically so far, not tried on real devices.
- **Windows, macOS:** there is no app yet. The web app works there in the browser.

In every app, enter the server address first, then sign in with your e-mail address and the code.

Every app shows the same line, “Puck 1.1.0, build 18” for example, and *Settings → About* lists your other devices with theirs ([how it is counted](docs/every-device.md#versions)).

## Not there yet

- A public test version of the iPhone app. For now you build it yourself.
- Ready-made apps for anything but Linux on x64.

## Take part

Issues and pull requests are welcome, in English or German. Please never put keys, addresses or private messages into an issue. Changes that help nanoMuse too are best offered [there](https://github.com/nano-muse/nanoMuse) first; this project merges it regularly.

- `nanomuse/`: the agent and its server (Python). `web/`: the web app (React).
- `cloud/`: the relay. `harness/`: the desktop app. `android/src/ios/`: the iPhone app.
- `server/`: installation. `release/`: building the apps.
- `scripts/puck_brand.py`: run it after merging nanoMuse; it sets the visible names and addresses again. `scripts/gone.py` names what the merge brought back that Puck has taken out.

Tests: `pip install -e ".[dev]"`, then `pytest` here and in `cloud/`, `npm test` in `web/` and `harness/desktop/`.

The other pages in `docs/` describe the parts in depth. The guides carry Puck's name; the pages about research, plans and past releases are nanoMuse's own.

## Licence

GPL-3.0-or-later, like nanoMuse. See [LICENSE](LICENSE), [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Thanks to the nanoMuse and OpenMinis authors.
