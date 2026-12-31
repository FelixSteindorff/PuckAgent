# Building and delivering Puck

## Purpose

Version and build number, and the scripts that build the Linux and the iPhone app from this repository. No ports. The apps need a [Puck server](../server/README.md).

## How we count

One version and one build number for everything, for example “Puck 1.1.0, build 18”.

- **Version x.y.z:** x for a rebuild, y for new functions, z for fixes only.
- **Build:** goes up by one with every delivery and is never set back. Server, web app, Linux and iPhone carry the same number for the same commit. A device that is left out skips the number.

The source is `nanomuse/version.json`. Everything else is written from it by `scripts/version.py`, and CI runs `scripts/version.py --check`.

- Folders and packages: `1.1.0+18`. Never `1.1.0-18`: after a hyphen it would be older than 1.1.0.
- Docker tags: `1.1.0_18`, because a tag may not hold a plus.
- Android: `versionCode` is 1000 plus the build. nanoMuse stopped at 59 where Puck started, and Android refuses to install a lower code over a higher one.
- The relay's version (`cloud/`, 0.35.0 for example) is the version of its protocol. It moves only with that: `scripts/release-bump.sh relay <old> <new>`.

## A test build

1. `python3 scripts/version.py build`. Leave a device out with `--for server,linux`. When Apple already has the number, take the next free one for all: `--at 21`.
2. Commit, then build every device from this one commit: the apps first, the server last. From then on the server tells the other devices that there is a new build.
3. Linux and iPhone: see below. Server: `git pull`, then `sudo bash server/install.sh`.

No tag and no release: test builds raise only the build.

## An official version

1. `python3 scripts/version.py version 1.2.0`. It takes the next build with it. In `CHANGELOG.md` replace *in progress* with the date.
2. Write the text of the release into `release/notes/1.2.0.md`, a few lines from the changelog.
3. Commit, deliver and try it as above. Merge it to `main` on GitHub and wait until CI is green. *Actions → release → Run workflow* on `main` builds the packages without a tag, to try them.
4. Tag that commit and push this one tag by name: `git tag -a v1.2.0 -m "Puck 1.2.0"`, `git push github v1.2.0`. Never `git push --tags`: this clone may hold nanoMuse's tags.
5. The workflow *release* puts the packages into a **draft**. Read it and try a package from it. Then *Publish release*, or `gh release edit v1.2.0 --draft=false --latest`.
6. Publishing starts the same workflow once more: it writes `index.json`. Check it: `curl -L https://github.com/FelixSteindorff/PuckAgent/releases/latest/download/index.json`.

**What the tag starts on GitHub:**

- *Test Suite*: all checks, also on macOS and Windows.
- *release* (`.github/workflows/release.yml`): the thin app for Linux on x64 as `.deb`, `.rpm` and `.tar.gz`, with `SHA256SUMS.txt`. Before it builds, `release/check-tag.py` checks that the tag is the version of the tree, that the commit is on `main`, that the changelog has a date and that the text is written. It installs the `.deb`, opens the window and removes it again.

When a run failed, start it again from its page: the draft gets the new files. A release that is published is never changed by it.

It starts nothing for Windows, macOS, Android, the iPhone or Docker. *desktop app* and *harness bundle* are nanoMuse's workflows for the full app and its plugin. They check and build, and their files stay with the run. A merge can bring their tags back; `tests/test_release_workflows.py` notices.

**`index.json`** is what every app asks for the newest version, always from the newest release. While it is missing, between publishing and the end of the workflow, the apps ask GitHub's API. By hand, after a release was withdrawn for example: `python3 release/index-json.py > index.json`, then `gh release upload <newest tag> index.json --clobber`. The check compares versions only: a test build is never announced by it.

## After merging nanoMuse

A merge can bring nanoMuse's numbers into files. After it: `python3 scripts/version.py base <their version>`. That names the new base in NOTICE, README and CITATION and puts our numbers back everywhere. Change the commit in `NOTICE` by hand. Fetch with `git fetch --no-tags upstream`.

## Linux

`release/linux-app.sh`. Needs Node 22 or newer, pnpm, uv and Python 3. It installs to `~/.local/opt/puck/<version>+<build>`, next to earlier versions, and adds the command `puck` and a menu entry. A Puck that is running notices this within a minute and offers to restart. Back to an earlier version: `release/linux-app.sh --use <name>`. Your data stays in `~/.nanomuse`.

`release/linux-preview.sh` does the same for the thin app ([docs/desktop-thin.md](../docs/desktop-thin.md#puck-preview)): to `~/.local/opt/puck-preview`, with the command `puck-preview`, and `puck` where that name is free, and its own menu entry. It needs only Node, uv and Python 3. The commit is part of its version (`1.1.0+23.4276f7975`), so a state between two deliveries can be tried without a new build number. Both apps can be installed and open at once, and the packages of a release beside them ([how they keep apart](../docs/desktop-thin.md#packages)).

`npm run dist:release` in `harness/desktop` makes those packages here, after `npm ci` and the helper (`scripts/desktop-app/build-helper.py`). The tool that writes `.deb` and `.rpm` needs `libcrypt.so.1`, which Fedora has only in `libxcrypt-compat`, and `rpmbuild`.

## iPhone

Needs a Mac with Xcode and an Apple developer account.

1. `git submodule update --init --recursive`, then `release/ios-libraries.sh`.
2. In `android/src/ios/Configs`: copy `Local.xcconfig.example` to `Local.xcconfig` and enter your own bundle id and team, and copy the example of `ProviderCustomization.xcconfig`.
3. `release/ios-archive.sh`. The result is in `~/puck-release`.
4. For TestFlight: copy `release.env.example` to `release.env`, enter the app and the group, then `release/ios-upload.sh`. Needs the `asc` command, signed in.

Over ssh the signing key is locked; run the script through `release/gui-run.sh "<command>"`. The app does not run in the simulator, because iSH and FFmpeg are built for devices only.

## Last verified

2026-12-30: version script, its check and the version display; build 18 of 1.1.0 made for the server, Linux and the iPhone. Not tried yet: a tag and a release.

2026-12-31: the three packages built here; `.deb` in Ubuntu 24.04 and `.rpm` in Fedora 43 (containers) installed, updated and removed; the app from the build opened in a screen of its own. Not tried: the workflow *release* on GitHub, and a package on a desktop with a real screen.

## CHANGELOG

- 2026-12-31: A tag builds the packages for Linux and a draft; `index.json` comes with publishing.
- 2026-12-30: One version and build number for all; steps for test builds and releases; `index-json.py`.
- 2026-12-29: Own scripts for Puck; ids and team moved out of the project into `Local.xcconfig`.
