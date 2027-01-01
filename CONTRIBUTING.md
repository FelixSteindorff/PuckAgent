# Contributing

**Puck in short:** issues and pull requests are welcome in English or German. Sign your commits (`git commit -s`), keep keys and private addresses out, and describe how you tested. Puck is built on [nanoMuse](https://github.com/nano-muse/nanoMuse): an improvement that is not about Puck alone can be reported or sent there as well, and comes back here with the next merge. Run `python scripts/puck_brand.py --check` when you touched visible text. This page began as nanoMuse's guide; its roadmap and the nightly workflows named below belong to that project.

Open an issue or send a pull request; either one helps Puck get better: [github.com/FelixSteindorff/PuckAgent](https://github.com/FelixSteindorff/PuckAgent/issues). Use Puck for a real task, report what broke, then pick something focused. For anything larger than a fix, open an issue first so we can agree on the shape. nanoMuse's [roadmap](https://github.com/nano-muse/nanoMuse/blob/main/docs/roadmap.md) says where help is wanted there.

[AGENTS.md](AGENTS.md) is the short version of this file for coding agents and for people in a hurry: the layout, the check commands per area, and the conventions below in one screen. The two must agree; when they do not, fix both.

## Two trees

- **`android/`**: the phone apps. A modified copy of [OpenMinis](https://github.com/OpenMinis/OpenMinis) 1.13 imported with `git subtree` (GPL-3.0): the Android app under `android/src/android`, the iOS app under `android/src/ios`. Upstream's rules apply here (below), so that the subtree stays pullable.
- **Everything else is ours**: the Python runtime (`nanomuse/`), the relay (`cloud/`), the web console (`web/`), the desktop app (`harness/desktop/`), the showcase (`demo/`), the docs (`docs/`, served by `website/`) and the scripts. One set of conventions, the ones in this file; [AGENTS.md](AGENTS.md) has the check command for each area and [docs/architecture.md](docs/architecture.md) explains how the pieces fit. [CHANGELOG.md](CHANGELOG.md) says which version brought what, [docs/roadmap.md](docs/roadmap.md) what the next ones are about.

## Licence and sign-off

Puck is **GPL-3.0-or-later**, like nanoMuse ([LICENSE](LICENSE), [NOTICE](NOTICE)). By contributing you agree that your contribution is licensed the same way. Every commit must carry a [Developer Certificate of Origin](https://developercertificate.org) sign-off; `git commit -s` adds the line:

```
Signed-off-by: Your Name <you@example.com>
```

CI checks it. Not accepted, ever:

- code under a licence that cannot be combined with GPL-3.0 (GPL-2.0-*only*, SSPL, BUSL, "source-available", proprietary SDKs);
- anything obtained by decompiling, unpacking, intercepting or scraping the Meta Muse app (its system prompt included), or the OpenMinis binaries beyond what their source already shows;
- the OpenMinis or Meta Muse names and logos as part of Puck's own identity (attribution in the About screen and NOTICE is required and stays), and Meta's brand screenshots;
- internal planning: budgets, capacity estimates, promotion drafts. The repository holds what runs and what explains it.

## Working in `android/`

Upstream is a mirror of a private tree, squashed roughly monthly, and does not take pull requests. We have to be able to `git subtree pull` each release, so:

1. **Do not rename the Kotlin package** `com.openminis.app` or the Gradle `namespace`. Only the `applicationId` (`io.github.felixsteindorff.puck`) is ours.
2. **Do not rename sandbox paths or CLI names** inside the root file system (`/var/minis`, `minis-global`, `minis-open`, `minis-mcp-cli`, `android-*`). They are upstream's contract with itself.
3. **New code goes in new files**: package `io.github.nanomuse.*` or a new file next to the upstream one. When an upstream file must change, add a `// nanoMuse:` comment at the spot, and make one change per spot.
4. **Rebranding is a script, not hand edits.** `scripts/rebrand.py` (names, ids, colours, links; Android and iOS), `scripts/puck_icons.py` (icons) are idempotent; run them after every upstream pull. Do not fix a rebranding miss by hand; fix the script.
5. **Binary resources** (icon PNGs) are overwritten under the upstream name; on a pull conflict take ours (`git checkout --ours`).
6. **iOS no longer follows upstream.** Since 1.2.0 what served the agent on the phone is gone from `android/src/ios` (see [docs/ios.md](docs/ios.md)). A pull brings nothing for the iPhone by itself: look through upstream's changes and take over what fits. `python scripts/gone.py` names the files a pull brought back. Our Swift goes in `android/src/ios/NanoMuse/`, an edit inside an upstream Swift file carries a `// nanoMuse:` comment.

Build steps are in [android/BUILDING.md](android/BUILDING.md) (upstream) and, for the toolchain this repository is built with, in `scripts/android/`: JDK 21, SDK CMake 3.22.1, NDK r27c, Go 1.25+, `gomobile`; `android/deps/build_proot.sh` builds proot from the `android/deps/proot` submodule (our fork; portable `awk`, no gawk needed) and must run before `android/scripts/prepare_android_sandbox.sh`.

### Pulling an upstream release

```bash
git fetch openminis --tags
git subtree pull --prefix=android openminis 1.14 -m "Merge OpenMinis 1.14"
git checkout --ours -- 'android/src/android/app/src/main/res/mipmap-*' \
    'android/src/ios/Assets.xcassets/AppIcon.appiconset' 'android/src/ios/Resources/AlternateIcons'
python scripts/rebrand.py && python scripts/puck_icons.py
# resolve the remaining conflicts at the `// nanoMuse:` marks, build, run the smoke list
```

## Working in the runtime, the relay and the web console

```bash
git clone https://github.com/FelixSteindorff/PuckAgent.git && cd PuckAgent
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"            # add ",browser" for the Playwright tool
nanomuse config init                  # config/config.toml is git-ignored
```

Before you push:

```bash
ruff check nanomuse tests scripts && ruff format nanomuse tests scripts
mypy                                           # types; config in pyproject.toml
python -m pytest -q                            # MockLLM only, no network
cd web && npm run check && npm run build       # if you touched web/; commit the build
cd cloud && pip install -e ".[dev]" && ruff check . && ruff format --check . && pytest   # if you touched the relay
```

The desktop app and the docs site have their own lines in [AGENTS.md](AGENTS.md). Guidelines that apply everywhere: everything that acts goes through the Sentinel with an honest `risk`; secrets never reach the model (`{{vault:NAME}}`); test with `MockLLM`; no internal endpoints or keys in the repo; Ruff, line length 100, type hints; docs are part of the change.

## Every string in every language

Puck is used in more than one country, so a user-visible string is never added in one language. Write it in English first, then in 简体中文, then in every other locale the file already has: `res/values-*/nm_strings.xml` on Android (keys start with `nm_`; upstream's `strings.xml` is not ours to edit), `Localizable.xcstrings` on iOS, `zh-CN.ts` and `ja.ts` for the English keys in `web/src/i18n/`, the console and e-mail templates in `cloud/`. Dates, numbers and currency use the person's locale. Do not assume a +86 phone number, a Chinese app or Beijing time: SMS codes reach mainland-China numbers only, so a sign-in screen says that and offers e-mail. The voice is the same in every language (plain, specific, no marketing words, no exclamation marks), and Meta's own UI text is never copied verbatim. New text, in the apps and in the docs, has no em or en dashes: a comma, a colon, a pair of parentheses or a full stop does the work; a dash stays only where it is data (a number range in a table, a code sample, a quoted log line). Chinese copy is written as Chinese, not rendered word for word from the English, and does without 颠覆, 王炸, 保姆级, 一键 and 赋能; its terms are the glossary's below.

## Translating the docs

The docs site (built by `website/` from `docs/`) is in English and 简体中文. The Chinese pages live in `docs/zh/` with the **same file names** as the English ones (`docs/zh/android.md` is the twin of `docs/android.md`), and `website/.vitepress/config.mts` holds the Chinese nav and sidebar. A change to an English page updates its Chinese twin in the same pull request; a new English page gets a Chinese page and a line in both sidebars. `cd website && npm run docs:build` is the dead-link check for both languages.

Rules for a Chinese page:

- Facts are identical to the English page: version numbers, paths, commands, config keys, URLs, code blocks, table shapes and link targets. Nothing is added, softened or inflated.
- Every heading below the title keeps the English anchor: `## 安装 {#install}`. Links between pages (`android.md`, `configuration.md#connectors`) then work in both languages, and so do the sidebar's anchors.
- Paths: pages link to pages by bare name (`android.md`); images and other files under `docs/` are one level up (`../screenshots/feed.png`); the repository is two levels up (`../../nanomuse/config.py`).
- Voice as everywhere else: plain, specific, human; Chinese idiom, never a word-for-word rendering of the English sentence; no exclamation marks, no marketing words. Second person 你, the agent is 它; menu paths as 设置 → 账号 → 设备, button and switch names in 「」.
- Things are called what the apps' Chinese screens call them. The glossary below is derived from `res/values-zh/nm_strings.xml`, the `zh` block of `locales.ts`, `Localizable.xcstrings` (zh-Hans), `web/src/i18n/zh-CN.ts` and the relay console; when a screen and the glossary disagree, the screen wins and the glossary is corrected.
- Punctuation stays outside a bold or italic run: `**轨迹**：` and `*提议*：`, not `**轨迹：**` or `*提议：*`. Under CommonMark a run that closes right after a colon or a bracket and is followed by a character is not closed, and the asterisks show on the site; `tests/test_docs_markup.py` renders every page and fails on one.

| English | 简体中文 | English | 简体中文 |
|---|---|---|---|
| agent | 智能体 | the relay / Puck Server | 中继 / Puck Server |
| free, open-source, non-profit | 免费、开源、非营利 | allowance, free allowance | 额度，免费额度 |
| sign in / sign out | 登录 / 退出登录 | one-time code | 验证码 |
| your own key | 自己的 key | provider | 服务商 |
| a plan you already pay for | 你已经在付费的套餐 | model group | 模型组 |
| Data controls | 数据控制 | sync conversations across my devices | 在我的设备之间同步对话 |
| the hub | hub（设备互联） | Devices | 设备 |
| remote control | 远程控制 | trusted (ask-free) devices | 免询问的设备 |
| Reach | Reach | Hands / the hands | 「手」/ 手；动手 |
| the hands' model | 手的模型 | the operator | 操作器 |
| computer use | 电脑操作 | the capsule | 胶囊 |
| the stage / the glow / the marker | 舞台 / 光晕 / 标记 | the trajectory | 轨迹 |
| accessibility service / overlay | 无障碍服务 / 悬浮窗权限 | Accessibility / Screen Recording (macOS) | 辅助功能 / 录屏 |
| Sentinel | 哨兵（Sentinel） | approval, approval card | 审批，审批卡片 |
| Allow once / for this session / always / Deny | 允许一次 / 本次对话都允许 / 总是允许 / 拒绝 | destructive / outbound / money / install | 删除 / 发送 / 付款 / 安装 |
| Permissions | 权限 | workspace / shared folders | 工作区 / 共享文件夹 |
| the vault | 保险库 | taint, tainted | 污染，已污染 |
| Feed / Ideas / Goals / Library | 动态 / 点子 / 目标 / 资源库 | Artifacts / Media | 构件 / 影音内容 |
| Routines / goal check | 例程 / 目标检查 | the rail / the rooms | 侧栏 / 房间 |
| main chat | 主要聊天 | side chats | 旁聊 |
| memory / daily log | 记忆 / 日记 | SOUL, IDENTITY.md, MEMORY.md | unchanged |
| avatar / the avatar studio | 形象 / 形象工作室 | moods (idle, working, waiting, happy, error) | 状态（待命、干活中、等你回复、搞定、出了点问题） |
| picture model / video model | 图像模型 / 视频模型 | skills / MCP server | 技能 / MCP 服务器 |
| Models (Chat / Operating the screen / Making pictures / Making clips) | 模型（对话 / 操作屏幕 / 生成图片 / 生成视频） | Automatic | 自动 |
| Use it for | 用它来做什么 | Use Puck Server this time | 这次改用 Puck Server |
| connectors | 连接器 | coding agents | 编程助手 |
| channels (Feishu, DingTalk, WeCom, Telegram) | 聊天入口 | deliver here | 推送到这里 |
| the web console / the web app | 网页控制台 / 网页版 | the desktop app | 桌面版 |
| the phone app | 手机 App | the runtime / the local runtime | 运行时 / 本地运行时 |
| the showcase | 展示站 | self-hosting | 自己部署 |
| quick chat / dictation | 快速唤起 / 听写 | roadmap / changelog / release notes | 路线图 / 更新日志 / 发布说明 |

Two that go wrong most often: 非营利, never 非盈利; and `Puck Server`, the product's name, which is never translated (not 云, not 云端).

## Facts come from the repository

Every feature, number and count in a README, a docs page or a release note is something a reader could check in this repository: a provider count is the length of `nanomuse/llm/providers.json`, a locale count is the `values-*` directories, a connector count is the catalogue. A feature that ships is described as what it does, never as a demo, a preview or something coming soon; a feature that does not ship yet is on the [roadmap](docs/roadmap.md) or named as missing, not in the install table. Copy about the avatar says what it does and does not state how many pictures or poses it has, since that number is the studio's and changes.

## The README and the pages for users

There is one README, in English. It and the three pages for users, `docs/getting-started.md`, `docs/what-puck-can-do.md` and `docs/connecting-services.md`, can each be read in a few minutes and with a screen reader: short paragraphs and lists, no picture that carries a fact, and a link where another page has the detail. nanoMuse's README in nine languages is not kept here, nor are its site, its promo film and the pages about its groups and its public relay. A merge from nanoMuse may bring them back; `scripts/gone.py` names them, and takes them out again with `--remove`. The same goes for everything else Puck has taken out; the list is `scripts/gone.txt`.

## Commits and pull requests

- The subject line follows [Conventional Commits](https://www.conventionalcommits.org): `type(scope): what changed`, in the imperative, no full stop: `feat(android): hands capsule shows the model's thought`, `fix(relay): keep the face a device drew when another renames`, `docs(readme): move the translations to docs/readme/`, `test(gateway): sighted model for the operator lane`. Types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`; the scope is the part of the tree (`runtime`, `android`, `web`, `desktop`, `relay`, `showcase`, `mobilegym`, `harness`, `docs`, `deps`…). The body says why, in plain words. The *Commits* check on a pull request fails on a subject that does not fit; merge commits are exempt.
- One pull request, one topic. Screenshots for anything visible in the app, with order numbers, names, addresses, hostnames and keys masked; the same for every screenshot the project publishes.
- Say which device and Android version you tested on. Phone-side features are tested on real hardware; the emulator is x86_64 and cannot run the arm64 APK.
- `main` is protected. Code lands through a pull request, and the merge waits for four checks: the Python runtime on Ubuntu / Python 3.12, the web app build, the Android debug APK, and the DCO sign-off. Each workflow first works out which tree the change touched and skips the jobs that do not apply, so a docs-only pull request is not held up by a build it never needed. The rest of the matrix (other Python versions, macOS, Windows) runs and shows up, but does not gate the merge; the Python runtime's Windows job is marked experimental (its shell tool assumes a POSIX shell) and cannot fail the build; the Windows desktop app is built and released by its own workflow and is supported. GitHub runs no `pull_request` workflow at all while the branch conflicts with `main` (`gh pr checks` says "no checks reported", and it stays that way), so a pull request that shows no checks needs a rebase on `main` first, not a longer wait.
- Merges are **rebase** or **merge commit**, never squash: the `Signed-off-by` on each commit is the record, and squashing would drop it. A merge commit is also what `git subtree pull` needs for the `android/` tree.
- Maintainers work the same way: one branch and one pull request per version (`0.1.39`, `0.1.40`, …), merged when green, tagged and released from `main` (the recipe is below). Documentation and copy (READMEs, `docs/`, release notes) may go straight to `main`.
- Dependabot opens its pull requests once a month, grouped; they are merged when the checks are green, and a bump that changes a committed build (the web app under `nanomuse/server/static/`, the relay's admin console under `cloud/nanomuse_cloud/console/admin/`) gets its rebuild right after.

## Issues and pull requests (maintainers)

- Every issue gets labels: its kind (`bug`, `enhancement`, `question`, `documentation`), its platform (`android`, `ios`, `desktop`, `web`, `runtime`, `cloud`), and `fixed on main` once the fix is merged or `duplicate` with a link to the first report.
- Every pull request gets labels too, and the *Labels* workflow adds them: the platforms from the files it touches (`.github/labeler.yml`) and its kind from the title (`feat` is `enhancement`, `fix` is `bug`, `docs` is `documentation`, `ci` is `ci`, `build(release)` is `release`, the other types are `maintenance`). It checks unlabelled and recently updated pull requests every half hour. Run **Actions → Labels → Run workflow** on `main` to check all open pull requests. It only adds labels. A maintainer adjusts them when the title or the paths do not tell the whole story.
- A fix references its issue as `For #N` in the pull request and the commit body, never `Fixes #N`, `Closes #N` or `Resolves #N`: those close the issue when the pull request merges, and no issue in this project is closed automatically. When the fix lands, the issue gets the `fixed on main` label and a reply saying so; it stays open until a maintainer decides to close it, usually once the fix has shipped in a release, with the version named.
- Replies on issues and pull requests are in English, one to three plain sentences, no lists, no sign-offs; say what was found and what happens next.
- A contributor's commit is never amended, rebased with edits or rewritten by a maintainer: it carries their `Signed-off-by`. What needs adjusting goes in a separate maintainer commit on the same branch (or a follow-up pull request), and the branch is merged with a merge commit. When a pull request cannot be taken, the reason is written on the issue it was for, so the conclusion can be found later.

## Releasing (maintainers)

Version and build number have one source, `nanomuse/version.json`; `scripts/version.py` writes them everywhere else and CI checks that nothing drifts apart. How they are counted, how a test build and an official release are made and what a tag starts is in [release/README.md](release/README.md). nanoMuse's release scripts (`scripts/release-docs.py`, `scripts/release-apk.sh`) stay in the tree so that merges stay small; Puck does not use them.

## Security issues

Open a private security advisory on GitHub rather than a public issue.
