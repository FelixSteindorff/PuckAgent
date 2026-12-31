# AGENTS.md

Puck is an open-source personal agent on a server of one's own, shown on every device a person owns: a phone app (Android and iOS, built on OpenMinis), a desktop app (a DeepSeek Harness plugin in an Electron shell), a Python runtime for the hands, a web console, and the relay that signs people in and lets their devices talk. It is built on [nanoMuse](https://github.com/nano-muse/nanoMuse), which is merged regularly; the Python package, the commands and the folders keep its name. Contributions go to [FelixSteindorff/PuckAgent](https://github.com/FelixSteindorff/PuckAgent); an improvement that is not about Puck alone can be reported to nanoMuse as well. Everything is GPL-3.0-or-later; read [CONTRIBUTING.md](CONTRIBUTING.md) first and [docs/architecture.md](docs/architecture.md) before touching the runtime.

## Repository layout

```
nanomuse/               Python runtime: agent loop, Sentinel, tools, hands (phone/computer operators), server for the web app
cloud/                  Puck Server, the relay: FastAPI + SQLite; sign-in, models, hub, conversation sync, console at /app
tresor/                 the guard in front of a password manager, an optional container beside the server; see its README
voice/                  the sound of a call (WebRTC, speech detection), an optional container beside the server: docs/voice.md
web/                    the web console (Vite + React); `npm run build` writes nanomuse/server/static/, which is committed
harness/dsh-nanomuse/   the desktop app proper: a DeepSeek Harness plugin (TypeScript, React client, i18n in src/client/locales.ts)
harness/desktop/        the Electron shell around dsh + the plugin; ships the Python runtime for the hands; src/thin/ is the thin app (docs/desktop-thin.md)
android/                OpenMinis 1.13 subtree (GPL-3.0); do not restructure
android/src/android     the Android app; ours lives in io.github.nanomuse.* and res/values*/nm_strings.xml
android/src/ios         the iOS app; ours lives in NanoMuse/ (Swift), strings in Localizable.xcstrings
demo/                   the showcase (recorded traces, pages under site/)
docs/                   user and contributor docs; the VitePress site in website/ projects this directory
scripts/                release, rebrand, icon and catalogue generators; self-host.sh
tests/                  pytest for the Python runtime (MockLLM only, no network)
website/                VitePress config for the docs site (srcDir ../docs)
```

## Commands

Run the checks for the area you changed. CI runs the same lines on Node 22; the Python matrix also runs on macOS and Windows runners.

```sh
# Python runtime (nanomuse/, tests/, scripts/)
uv venv && uv pip install -e ".[dev]"
ruff check nanomuse tests scripts && ruff format --check nanomuse tests scripts
mypy && mypy --platform win32 && mypy --platform darwin
python -m pytest -q -m "not live"   # before a release also with Python 3.11, the oldest supported

# Relay (cloud/); its admin console under cloud/console/ builds into nanomuse_cloud/console/admin/, which is committed
cd cloud && pip install -e ".[dev]" && ruff check . && ruff format --check . && pytest
cd cloud/console && npm ci && npm run check && npm run build

# Tresor (tresor/); TRESOR_LIVE=1 pytest tests/live runs it against a throwaway Vaultwarden (Docker)
cd tresor && pip install -e ".[dev]" && ruff check . && ruff format --check . && mypy && pytest

# Voice service (voice/); after a change of its dependencies: bash lock.sh. tests/image_call_check.py calls the container (Docker)
cd voice && pip install -e ".[dev]" && ruff check . && ruff format --check . && mypy && pytest

# Web console (web/); the built app under nanomuse/server/static/ is committed; rebuild and commit it
cd web && npm ci && npm run check && npm run build

# Desktop plugin (harness/dsh-nanomuse/)
cd harness/dsh-nanomuse && pnpm install --frozen-lockfile && pnpm build && pnpm typecheck && pnpm test
# from the repository root (the scripts live in scripts/, not in the plugin)
node scripts/connectors-json.mjs --check        # the phones' copies of the connectors catalogue are current
node scripts/providers-json.mjs --check         # the clients' copies of the provider catalogue are current
python scripts/reasons_json.py --check          # the iPhone's copy of the web app's words for Puck's questions (a test too)

# Desktop shell (harness/desktop/)
cd harness/desktop && npm ci && npm run typecheck && npm test

# Android (android/src/android); JDK 21, NDK r27c; natives first: bash scripts/android/build-natives.sh
cd android/src/android && ./gradlew :app:assembleDebug --console=plain --no-daemon
./gradlew :app:testDebugUnitTest --tests 'io.github.nanomuse.*' --tests 'com.openminis.app.provider.*' --tests 'com.openminis.app.sandbox.*' --console=plain --no-daemon # our unit tests and the two upstream packages we edit; CI runs them too

# iOS (android/src/ios); macOS only; the device build must finish with zero warnings in NanoMuse/
xcodebuild build -project Minis.xcodeproj -scheme Minis -configuration Debug -destination 'generic/platform=iOS' CODE_SIGNING_ALLOWED=NO

# Docs site (website/)
cd website && npm ci && npm run docs:build       # also the dead-link check; `npm run docs:dev` serves it
```

## Conventions

- **Two trees, two sets of rules.** `android/` is an upstream subtree we must keep pullable: new code in new files (`io.github.nanomuse.*`, `NanoMuse/*.swift`); an edit inside an upstream file carries a `// nanoMuse:` comment, one change per spot; never rename the Kotlin package, the Gradle namespace or the sandbox paths. Rebranding is `scripts/rebrand.py` (plus `gen-android-icons.py`, `gen-ios-icons.py`), idempotent; fix the script, not the miss. Details in [CONTRIBUTING.md](CONTRIBUTING.md).
- **Our Android strings** live in `res/values*/nm_strings.xml` with `nm_` keys; upstream's `strings.xml` stays theirs.
- **Generated files are regenerated, not edited.** The connectors catalogue is `harness/dsh-nanomuse/src/connectors-catalogue.ts`; `node scripts/connectors-json.mjs` writes the phones' `connectors.json` and CI runs `--check`. The own-key provider catalogue is `nanomuse/llm/providers.json` (ids, base URLs, key pages, capabilities, defaults, verified against the vendors' docs); `node scripts/providers-json.mjs` writes the desktop's and the phones' `providers.json` and CI runs `--check`. Keep `ideas.{en,zh,ja}.json` identical in `harness/dsh-nanomuse/assets/`, `web/src/ideas/`, Android's `app/src/main/assets/nanomuse/` and iPhone's `NanoMuse/Resources/` (`tests/fences.test.mjs` and `ideas.test.ts` check); `ideas.de.json` is the same in all but Android. The web build writes `nanomuse/server/static/`; commit it with the change.
- **Lock files resolve against the public registry only.** After any `npm install`, every `resolved` URL in the lock file must point at `https://registry.npmjs.org/`; CI greps for anything else. A private mirror's host never lands in the repository.
- **Every string in every locale.** A user-visible string is added in English first, then 简体中文, then every other locale the file already has: `nm_strings.xml` per `values-*`, `Localizable.xcstrings`, `locales.ts` (`en`, `zh`, `ja`, `de`), `web/src/i18n/` (`zh-CN.ts`, `ja.ts`, `de.ts`), the relay's console and e-mail templates. Never assume a +86 number, a Chinese app or Beijing time; a sign-in screen asks for an e-mail address and offers a phone number only where the relay sends SMS (`sign_in` in `/v1/config`), saying then that codes reach mainland-China numbers only.
- **Voice.** Plain, specific, human sentences; say what a thing does. No marketing words, no exclamation marks, no superlatives. No em or en dashes in new text: commas, colons and full stops instead (a dash stays where it is data: a number range in a table, code). Chinese copy is written as Chinese, not word for word from the English, follows the same rule, avoids 颠覆, 王炸, 保姆级, 一键 and 赋能, and uses the terms of the [glossary in CONTRIBUTING.md](CONTRIBUTING.md#translating-the-docs) (非营利, never 非盈利; `Puck Server` is never translated). Never copy Meta's UI text verbatim; describe the same behaviour in our words.
- **Facts come from the repository.** Every feature, number and provider count in a README, a page or a release note must be verifiable in the code or a catalogue; a shipped feature is never called a demo or coming soon; copy about the avatar does not say how many pictures or poses it has.
- **Two READMEs move together:** `README.md` and the short German `docs/readme/PUCK_de.md`. nanoMuse's own pages (its README in nine languages, its site and film, its groups) are not kept here; `scripts/puck_brand.py` removes them again after a merge.
- **Docs accompany code.** A change that alters what a person sees or does updates the page under `docs/` in the same change, and adds a line to the topmost version, *in progress*, in `CHANGELOG.md` (past tense, concrete, user-facing).
- **One source for version and build:** `nanomuse/version.json`. `scripts/version.py` writes every other place that names them, and CI runs its `--check`; never edit one by hand. `build` goes up with every delivery and is never set back; the relay's own number (`cloud/`) is its protocol's version and moves only with it. How a delivery and a release go: [release/README.md](release/README.md).
- **Commits** follow Conventional Commits (`feat(android): …`, `fix(relay): …`), carry a DCO sign-off (`git commit -s`), and are merged by rebase or merge commit, never squash.
- **No secrets, ever.** No keys, tokens, phone numbers, e-mail addresses or private hosts in code, docs, tests or fixtures; the one address allowed is the maintainer's contact in the READMEs' *Maintainers* table, there at his request. `config/config.toml` and `cloud/.env` are git-ignored; secrets reach the model as `{{vault:NAME}}` and nothing else.
- **Some material stays out of the repository.** Muse's system prompt, Meta's brand screenshots, anything decompiled or intercepted from the Muse app, and internal planning (budgets, capacity estimates, promotion drafts). A screenshot we publish has order numbers, names, addresses, hostnames and keys masked.
- **Issues and outside pull requests** are handled as [CONTRIBUTING.md](CONTRIBUTING.md#issues-and-pull-requests-maintainers) says: labels on every issue and every pull request (the *Labels* workflow adds the platform and the kind), a fix says `For #N` (never `Fixes`, `Closes` or `Resolves`, which would close the issue on merge), a landed fix gets the `fixed on main` label and a reply, the issue stays open until a maintainer decides to close it, a contributor's commit is never rewritten.
- **Everything that acts goes through the Sentinel** with an honest `risk`; tests use `MockLLM`; Ruff line length 100; type hints everywhere.

## Wire contracts

The three protocols are documented and versioned; change the doc in the same change as the code, and keep old clients working for one release.

- **Hub frames**: devices of one account talking through the relay (`/v1/hub`): [docs/hub.md](docs/hub.md); implementations in `nanomuse/hub/`, `harness/dsh-nanomuse/src/hub.ts`, the phones' `Hub*` files.
- **Conversation sync and accounts**: [docs/cloud.md](docs/cloud.md); the relay's own README is [cloud/README.md](cloud/README.md).
- **The operator**: how the hands see a screen and act on it, phone and computer alike: [docs/gui.md](docs/gui.md).

## Platform notes

- **iOS** targets iOS 16; use the `.nmOnChange(of:)` helper, not the two-parameter `onChange` (iOS 17+). The device build treats warnings in `NanoMuse/` as failures. Xcode and TestFlight details: [docs/ios.md](docs/ios.md).
- **Android** builds with JDK 21, SDK CMake 3.22.1, NDK r27c, Go 1.25+; phone features are tested on real arm64 hardware (the emulator cannot run the APK).
- **Desktop** is a dsh plugin: profile overlays in `cordis.patch.yml`, the relay URL in the plugin's `config.baseURL`; [docs/desktop.md](docs/desktop.md). The Electron shell and the plugin carry the same version.
- **CI** uses Node 22 for every JavaScript job; keep `engines` and lock files compatible with it even when you develop on a newer Node.

## Writing a release

[release/README.md](release/README.md) has the way from a commit to the devices: `scripts/version.py build` for a test delivery, `scripts/version.py version x.y.z` for a new version, a tag `v<version>` and a GitHub release only for an official one, which the maintainer decides. nanoMuse's own recipe (`scripts/release-docs.py`, `scripts/release-apk.sh`, codenames, News lines) stays in the tree for merges and is not used for Puck. Never push nanoMuse's tags: push one tag by name, never `--tags`.

## Editing these instructions

`CLAUDE.md` is a symlink to this file; edit `AGENTS.md`. Keep it under 150 lines: one fact, one home; link the page that owns the detail rather than restating it.
