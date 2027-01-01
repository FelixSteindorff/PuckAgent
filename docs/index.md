---
layout: home
title: Puck docs
hero:
  text: A personal agent on a machine of your own.
  tagline: Your server thinks, uses the tools and keeps the chat. The browser, the iPhone and Linux show the same Puck. It keeps going when the app is closed, remembers you in files you can read, and asks before anything you could not undo. GPL-3.0-or-later.
  actions:
    - theme: brand
      text: Install the server
      link: https://github.com/FelixSteindorff/PuckAgent/blob/main/server/README.md
    - theme: alt
      text: The parts one by one
      link: /self-hosting
    - theme: alt
      text: GitHub
      link: https://github.com/FelixSteindorff/PuckAgent
---

## Install

| | |
|---|---|
| **Server** | `sudo bash server/install.sh` on Debian 13 or a recent Ubuntu: the agent, its web app and the relay the devices sign in to · [the guide](../server/README.md) |
| **Web** | the link the installer shows |
| **Linux** | from 1.1.0 on `.deb`, `.rpm` and archive for x64 on the [release page](https://github.com/FelixSteindorff/PuckAgent/releases/latest) · [the app](desktop.md#packages) |
| **iPhone** | built with Xcode and your own Apple developer account · [how](../release/README.md) · [the iPhone app](ios.md) |
| **Android** | the code is here, but it is only built automatically so far, not tried on real devices |
| **Windows, macOS** | no app yet; the web app works there in the browser |

Ready-made downloads exist for the server and for the app on Linux.

[What leaves a device](privacy.md) · [Bring your own model key](own-key.md) · [One Puck on every device](every-device.md) · [All settings](configuration.md)

## Where these pages come from

Puck is built on [nanoMuse](https://github.com/nano-muse/nanoMuse) 1.0.12 and is a separate project. Most pages here were written for nanoMuse. The guides carry Puck's name and addresses; version numbers in them before 1.1.0 are nanoMuse's. The pages about research, the roadmap, the community, the design and the comparison of the clients are nanoMuse's own and keep its name.

If you cite the work in a paper, please cite nanoMuse's: *nanoMuse: An Open-Source Personal Agent for Every Device You Own*, [arXiv 2610.08699](https://arxiv.org/abs/2610.08699).
