# Building the apps

## Purpose

Scripts that build the Linux and the iPhone app from this repository. No ports. The apps need a [Puck server](../server/README.md).

## Linux

`release/linux-app.sh <name>`, for example `1.0.12-1`. Needs Node 22 or newer, pnpm and uv. It installs to `~/.local/opt/puck/<name>`, next to earlier versions, and adds the command `puck` and a menu entry. Back to an earlier version: `release/linux-app.sh --use <name>`. Your data stays in `~/.nanomuse`.

## iPhone

Needs a Mac with Xcode and an Apple developer account.

1. `git submodule update --init --recursive`, then `release/ios-libraries.sh`.
2. In `android/src/ios/Configs`: copy `Local.xcconfig.example` to `Local.xcconfig` and enter your own bundle id and team, and copy the example of `ProviderCustomization.xcconfig`.
3. `release/ios-archive.sh <build number>`. The result is in `~/puck-release`.
4. For TestFlight: copy `release.env.example` to `release.env`, enter the app and the group, then `release/ios-upload.sh <build number>`. Needs the `asc` command, signed in.

Over ssh the signing key is locked; run the script through `release/gui-run.sh "<command>"`. The app does not run in the simulator, because iSH and FFmpeg are built for devices only.

## Last verified

2026-12-29: Linux app built and started on Fedora 45.

## CHANGELOG

- 2026-12-29: Own scripts for Puck; ids and team moved out of the project into `Local.xcconfig`.
