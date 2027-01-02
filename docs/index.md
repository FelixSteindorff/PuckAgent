---
layout: home
title: Puck docs
hero:
  text: A personal agent on a machine of your own.
  tagline: Your server thinks, uses the tools and keeps the chat. The browser, the iPhone and Linux show the same Puck. It keeps going when the app is closed, remembers you in files you can read, and asks before anything you could not undo. GPL-3.0-or-later.
  actions:
    - theme: brand
      text: Getting started
      link: /getting-started
    - theme: alt
      text: Install the server
      link: https://github.com/FelixSteindorff/PuckAgent/blob/main/server/README.md
    - theme: alt
      text: GitHub
      link: https://github.com/FelixSteindorff/PuckAgent
---

## For everybody who uses Puck

- [Getting started](getting-started.md): sign in, choose a model, the first message, notifications, VoiceOver
- [What Puck can do, and what it may do](what-puck-can-do.md): functions, the three levels, when it asks
- [Connecting services](connecting-services.md): mail, calendar, messengers and more, and what you need for each

Each takes a few minutes to read. The other pages have the details.

## Install

| | |
|---|---|
| **Server** | `sudo bash server/install.sh` on Debian 13 or a recent Ubuntu: the agent, its web app and the relay the devices sign in to · [the guide](../server/README.md) |
| **Web** | the link the installer shows |
| **Linux** | `.deb`, `.rpm` and archive for x64 on the [release page](https://github.com/FelixSteindorff/PuckAgent/releases/latest) · [the app](desktop.md#packages) |
| **iPhone** | the [public test version on TestFlight](https://testflight.apple.com/join/WqaHE1qv), which can be somewhat behind a new version of the server, because Apple reviews each new version first · [build it yourself](../release/README.md) · [the iPhone app](ios.md) |
| **Android** | the code is here, but it is only built automatically so far, not tried on real devices |
| **Windows, macOS** | no app yet; the web app works there in the browser |

Ready-made versions exist for the server and for the apps on Linux and the iPhone.

[What leaves a device](privacy.md) · [Bring your own model key](own-key.md) · [One Puck on every device](every-device.md) · [All settings](configuration.md) · [The parts one by one](self-hosting.md) · [Troubleshooting](troubleshooting.md)

## Where these pages come from

Puck is built on [nanoMuse](https://github.com/nano-muse/nanoMuse) 1.0.12 and is a separate project. Most pages here were written for nanoMuse. The guides carry Puck's name and addresses; version numbers in them before 1.1.0 are nanoMuse's. The pages about research, the design and the releases before 1.1.0 are nanoMuse's own and keep its name.

If you cite the work in a paper, please cite nanoMuse's: *nanoMuse: An Open-Source Personal Agent for Every Device You Own*, [arXiv 2610.08699](https://arxiv.org/abs/2610.08699).
