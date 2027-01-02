# Building and delivering Puck

## Purpose

Version and build number, and the scripts that build the Linux and the iPhone app from this repository. No ports. The apps need a [Puck server](../server/README.md).

## How we count

One version and one build number for everything, for example “Puck 1.1.0, build 18”.

- **Version x.y.z:** x for a rebuild, y for new functions, z for fixes only.
- **Build:** goes up by one with every delivery and is never set back. Server, web app, Linux and iPhone carry the same number for the same commit. A device that is left out skips the number.

The source is `nanomuse/version.json`. Everything else is written from it by `scripts/version.py`, and CI runs `scripts/version.py --check`.

- Folders and packages: `1.1.0+18`. Never `1.1.0-18`: after a hyphen it would be older than 1.1.0.
- Docker tags: `1.1.0_18`, because a tag may not hold a plus. The ready images are `ghcr.io/felixsteindorff/puckagent/app`, `/relay` and `/voice` with that tag. There is no `latest`: an installation asks for the version it has the source of.
- Android: `versionCode` is 1000 plus the build. nanoMuse stopped at 59 where Puck started, and Android refuses to install a lower code over a higher one.
- The relay's version (`cloud/`, 0.35.0 for example) is the version of its protocol. It moves only with that: `scripts/release-bump.sh relay <old> <new>`.

## A test build

1. `python3 scripts/version.py build`. Leave a device out with `--for server,linux`. When Apple already has the number, take the next free one for all: `--at 21`.
2. Commit, then build every device from this one commit: the apps first, the server last. From then on the server tells the other devices that there is a new build.
3. Linux and iPhone: see below. Server: `git pull`, then `sudo bash server/install.sh`.

No tag and no release: test builds raise only the build. They have no ready images, so the server builds them itself.

## An official version

1. `python3 scripts/version.py version 1.2.0`. It takes the next build with it. In `CHANGELOG.md` replace *in progress* with the date. In `README.md`, under *Apps*, the line *iPhone* names the version of the app and of the server (“at the moment app 1.2.0, server 1.3.0”): put in the new server version, and for the app the one Apple has approved by then.
2. Write the text of the release into `release/notes/1.2.0.md`, a few lines from the changelog.
3. Commit, deliver and try it as above. Merge it to `main` on GitHub and wait until CI is green. A new push to `main` cancels the checks still running there, so let them finish first. *Actions → release → Run workflow* on `main` builds the packages and the server images without a tag, to try them ([more](#the-server-images)).
4. Tag that commit and push this one tag by name: `git tag -a v1.2.0 -m "Puck 1.2.0"`, `git push github v1.2.0`. Never `git push --tags`: this clone may hold nanoMuse's tags.
5. The workflow *release* puts the packages into a **draft**. Read it and try a package from it. The first time, make the images public now ([once by hand](#the-server-images)). Then *Publish release*, or `gh release edit v1.2.0 --draft=false --latest`.
6. Publishing starts the same workflow once more: it writes `index.json` and gives the server images their name. Check it: `curl -L https://github.com/FelixSteindorff/PuckAgent/releases/latest/download/index.json`.

**What the tag starts on GitHub:**

- *Test Suite*: all checks, also on macOS and Windows.
- *release* (`.github/workflows/release.yml`): the app for Linux on x64 as `.deb`, `.rpm` and `.tar.gz`, with `SHA256SUMS.txt`. Before it builds, `release/check-tag.py` checks that the tag is the version of the tree, that the commit is on `main`, that the changelog has a date and that the text is written. It installs the `.deb`, opens the window and removes it again.
  The server images for x64 and arm64 come from the same workflow, see [below](#the-server-images). The draft is written only when they are uploaded.

When a run failed, start it again from its page: the draft gets the new files. A release that is published is never changed by it.

It starts nothing for Windows, macOS, Android or the iPhone. nanoMuse's own release workflows are not kept; `tests/test_release_workflows.py` notices when a merge brings one back.

**`index.json`** is what every app asks for the newest version, always from the newest release. While it is missing, between publishing and the end of the workflow, the apps ask GitHub's API. By hand, after a release was withdrawn for example: `python3 release/index-json.py > index.json`, then `gh release upload <newest tag> index.json --clobber`. The check compares versions only: a test build is never announced by it.

## The server images

`release/images.sh` does the work and explains itself with `--help`; the workflow only calls it.

1. **Build and try**, on one machine of each processor, nothing emulated: app, relay and voice are built, looked through for what may not be passed on (Chrome, Widevine, Bitwarden's program) and for licences that are missing, and `release/images-try.sh` installs Puck with them from a registry of its own: first installation, sign-in, the browser's window, an update, changed files, a registry that is away.
2. **On a tag** they are uploaded as `draft-1.2.0_36`. `install.sh` never asks for that name.
3. **On publishing** the same images, not new ones, get the name `1.2.0_36`. A name that is given is never moved. The last step checks that everybody can download them.

Only the jobs of 2 and 3 may write to the registry (`packages: write`), with the token GitHub makes for the run. No secret has to be stored.

**Once by hand, at the first release with images:** GitHub makes new packages private, even in a public repository. After the draft is there and before you publish it, open each of the three packages `puckagent/app`, `puckagent/relay` and `puckagent/voice` under *Your profile → Packages*, then *Package settings → Change visibility → Public*. GitHub does not take that back. If it was forgotten, the job *images of the release* fails and says so, and installations build by themselves meanwhile; make them public and start the job again.

**A run without publishing:** *Actions → release → Run workflow*. It does step 1 for both processors and uploads nothing to the registry. The images are at the run's page for seven days, as `puck-images-amd64` and `puck-images-arm64`; `release/images.sh load <file>` takes one in. Steps 2 and 3 can be played through here with a registry in a container:

```sh
docker run -d --name try-registry -p 127.0.0.1:5000:5000 registry:2
export PUCK_IMAGES=localhost:5000/puck
release/images.sh build && release/images.sh check
release/images.sh upload amd64 && release/images.sh publish && release/images.sh public
```

`release/images-try.sh` installs Puck on the machine it runs on, as root. Use a virtual machine.

**When a version is withdrawn:** delete its version of the three packages on GitHub. Installations of it that are updated or set up again build by themselves.

**What may be in an image** is in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md#the-ready-server-images). A new dependency with a program inside belongs there and in `release/images/SOURCES.md`.

## After merging nanoMuse

First `python3 scripts/gone.py`: it lists what the merge brought back of files Puck has taken out. `--remove` takes them out again. What is wanted again loses its line in `scripts/gone.txt`. After a larger removal, `python3 scripts/gone.py --add <commit before it>` extends the list.

A merge can bring nanoMuse's numbers into files. After it: `python3 scripts/version.py base <their version>`. That names the new base in NOTICE, README and CITATION and puts our numbers back everywhere. Change the commit in `NOTICE` by hand. Fetch with `git fetch --no-tags upstream`.

## Linux

`release/linux-preview.sh` builds the app and installs it ([docs/desktop.md](../docs/desktop.md#puck-preview)): to `~/.local/opt/puck-preview`, next to earlier versions, with the command `puck-preview`, and `puck` where that name is free, and a menu entry. It needs Node 22 or newer, uv and Python 3. A Puck that is running notices a new version within a minute and offers to restart. Back to an earlier version: `release/linux-preview.sh --use <name>`. The commit is part of its version (`1.1.0+23.4276f7975`), so a state between two deliveries can be tried without a new build number. The packages of a release can be installed and open beside it ([how they keep apart](../docs/desktop.md#packages)).

`npm run dist:release` in `harness/desktop` makes those packages here, after `npm ci` and the helper (`scripts/desktop-app/build-helper.py`). The tool that writes `.deb` and `.rpm` needs `libcrypt.so.1`, which Fedora has only in `libxcrypt-compat`, and `rpmbuild`.

## iPhone

Needs a Mac with Xcode and an Apple developer account.

1. `git submodule update --init --recursive`, then `release/ios-libraries.sh`.
2. In `android/src/ios/Configs`: copy `Local.xcconfig.example` to `Local.xcconfig` and enter your own bundle id and team.
3. `release/ios-archive.sh`. The result is in `~/puck-release`.
4. For TestFlight: copy `release.env.example` to `release.env`, enter the app and the group, then `release/ios-upload.sh`. Needs the `asc` command, signed in.
5. When Apple has approved a version for the public link, put its number into the same line of `README.md`. When app and server are the same again, take the bracket out.

Over ssh the signing key is locked; run the script through `release/gui-run.sh "<command>"`.

## Last verified

2026-12-30: version script, its check and the version display; build 18 of 1.1.0 made for the server, Linux and the iPhone. Not tried yet: a tag and a release.

2026-12-31: the three packages built here; `.deb` in Ubuntu 24.04 and `.rpm` in Fedora 43 (containers) installed, updated and removed; the app from the build opened in a screen of its own. Not tried: the workflow *release* on GitHub, and a package on a desktop with a real screen.

2026-12-31, Puck 1.1.0, the first official version: the workflow *release* started by hand on `main`, then the tag `v1.1.0`, the draft with its packages, publishing it and `index.json` all worked. The `.deb` in Ubuntu 24.04 and the `.rpm` in Fedora 43 (containers), as GitHub built them in the run by hand, were installed, started and removed. *Test Suite* needed a second run for the tag, because the check of calls in `voice/` failed by chance; that is corrected for 1.2.0. Not tried: a package on a desktop with a real screen.

2027-01-01: the server images built here; upload as a draft, publishing, the refusal to do it twice and the check for everybody against a registry in a container; `release/images-try.sh` and an update from 1.1.0 and back in a fresh Debian 13 on x64. `images-try.sh` also in an emulated Debian 13 on arm64, images built there; both processors together as one image. Not tried: the workflow's jobs for images on GitHub, `ghcr.io` itself and making the packages public.

2027-01-01, Puck 1.2.0: published on GitHub with the packages for Linux and the server images. The images for the app, the relay and calls answer on `ghcr.io` as `1.2.0_36` without signing in.

## CHANGELOG

- 2027-01-02: The app's and the server's version in `README.md` belong to every release.
- 2027-01-01: Ready server images for x64 and arm64, `images.sh` and `images-try.sh`.
- 2026-12-31: First official version, 1.1.0; a push to `main` cancels the checks running there.
- 2026-12-31: A tag builds the packages for Linux and a draft; `index.json` comes with publishing.
- 2026-12-30: One version and build number for all; steps for test builds and releases; `index-json.py`.
- 2026-12-29: Own scripts for Puck; ids and team moved out of the project into `Local.xcconfig`.
