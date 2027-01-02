# Sentinel

Meta describes Muse's safety model as a separate *Sentinel* agent that sits between the model and its tools, approves sensitive actions, keeps credentials out of the model's reach and records what happened. Puck implements the same split. The agent never executes a tool itself; it hands the call to `Sentinel.guard()`:

```
agent ──► Sentinel.guard() ──► policy ──► approval (if needed) ──► vault.resolve ──► execute
agent ◄── redact(result)   ◄── taint bookkeeping ◄─────────────────────────────────────┘
```

Code: `nanomuse/permissions.py` (the levels and the kinds of step), `nanomuse/sentinel/gate.py` (the gate), `policy.py` (decisions), `audit.py` (log). The vault is `nanomuse/vault/`.

## How often Puck asks {#levels}

There is one setting, **How often should Puck ask?**, for the server, the web app, the phone and the computers. The server keeps it and holds to it; every device shows the same choice.

| Kind of step | Cautious | Balanced (new installations) | Independent |
|---|---|---|---|
| read, search, open a page | does it | does it | does it |
| create something, change what can be taken back | asks | does it | does it |
| overwrite or change what others put there, change standing instructions | asks | asks | does it |
| run a command or a script, set a coding agent to work | asks | asks | does it |
| use a phone's or a computer's screen, or another device's files | asks | asks | does it |
| pass private data on to a place you did not name or set | asks | asks | asks |
| **send or publish in your name** | asks each time | asks each time | asks each time |
| **buy, order, book** | asks each time | asks each time | asks each time |
| **delete for good, or a dangerous command** | asks each time | asks each time | asks each time |
| **a login from the password vault** | its guard asks each time | its guard asks each time | its guard asks each time |

**A question has two answers, yes and no.** A yes holds for the task under way and that kind of step: after a yes to one command, the other commands of the same task run without a question. For private data it holds for the one place named on the card. For the kinds in bold it counts once. A no holds for the task too, until you write again; the agent does without the step and says so. Answers are kept in memory only. A deletion that can be undone, such as an event that goes into the calendar's trash, is a change and not a deletion for good.

In Independent, the agent decides and tells you briefly afterwards what it did. One thing it decides only on your word: it saves a skill without a question when you started the run and nothing from outside (a page, a mail, a file, a service) was read in the conversation. Otherwise it asks, because a skill is an instruction for good, and that is what a stranger's text would like to write.

**Only you change the level**, in the settings of one of your devices. The agent has no tool for it, a routine cannot, a task from another device cannot, and a command that touches Puck's own settings counts as dangerous. `safety_level_set` ([cloud.md](cloud.md)) wants the sign-in of the account.

**In the background** nothing stands still for a question. A step of a routine or a goal that needs a yes waits as an approval on every device, for up to a day, and the rest of the run goes on. After a yes the step is carried out exactly as it was asked about, and the conversation hears of it. Several steps that one yes covers share one question. A step that cannot be put aside, such as a click in the browser, holds the run until you answer. Questions that wait are lost when the server restarts; their cards are then shown as expired.

**On a call** ([voice.md](voice.md#the-servers-side-as-built)) questions wait beside the conversation in the same way. On the level *independent* a clear spoken yes, right after Puck asked, allows that one step; on the others the button does. Buying and deleting for good stay in the app, and where a [confirmation](#by-hand) is set up they take it there while the call goes on. Work the call hands to a chat of its own keeps what was read, allowed and refused in the conversation it comes from, and what it read counts there once its result is told.

**In your language.** The reasons on a card are said in the app's language. The web app, the desktop window and the iPhone share one set of words (German, Chinese, Japanese, English for the rest); the iPhone's copy is made by `scripts/reasons_json.py`. What you wrote yourself, such as the reason of a rule in `config.toml`, stays as it is.

**What counts as buying.** A button is known by its words, a verb and what it closes ("Kauf abschließen", "Confirm booking"), in the browser, on a phone and on a computer. *Continue*, *Confirm*, *Done* or *Checkout* say nothing by themselves; where a total, a payment method or fields for a card stand in the same part of the page, or the page is a till, they count as the purchase. In doubt a till asks. Putting something into the cart, going to the till, searching, filtering and cookie notices do not ask. Giving a tip counts as buying wherever it is offered; *Let's go* only at a till, because introductions end with it too. Words are known in German, English, Chinese and Japanese.

**What counts as deleting for good.** On a computer or phone of yours, every `rm`, `git rm`, `del`, `Remove-Item`, `truncate` and the like, also from a script (`perl -e 'unlink …'`); the agent is told to use the trash instead, which is a change and does not ask in Balanced or Independent. In the agent's own workspace a single file may go with an ordinary command. A folder, a pattern, a path outside, and anything under `attachments` or `from-devices` asks each time, and so does a deletion that a command carries out on another machine or in another system: `ssh host rm …`, `adb shell rm …`, `docker exec … rm …`. A download that is run at once is a dangerous command however it is written (`curl … | sh`, `| python3`, `bash -c "$(curl …)"`, or saved and then started).

**Connected services.** `risk = "safe"` on a server you added yourself does not make its tools for sending, buying or deleting for good silent; they still ask. If a deletion there lands in a trash, say so for that one tool with a `risk` of its own ([configuration.md](configuration.md#mcp-servers)), and it counts as a change. A tool whose name says it sends or buys asks even then; only an `allow` rule changes that.

**Coming from an earlier version:**

| Before | Now |
|---|---|
| Cautious (`strict`) | Cautious. Reading web pages and searching no longer asks |
| Balanced (`ask`) | Balanced. One yes covers the commands of a task; before, each program had its own |
| Hands-off (`auto`) | Independent. It now asks before each message and each publication |
| Unattended | Balanced. It never becomes Independent by itself |
| "always", "24 hours", "until restart", "for this conversation" | gone. The old file is kept as `approvals.old.json` and is not read. Only a device you allowed to use this computer without asking stays, and can be taken back under Permissions |

Experts keep `deny_tools`, `rules`, `always_ask_tools` and `always_allow_tools` in `config.toml` ([decision order](#decision-order)).

The rules are plain data in `nanomuse/permissions.py`, which needs nothing but Python's standard library. A small helper on a computer can load that file alone and hold to the same level without the agent: `on_computer()` also closes the places where passwords and keys are kept, at every level, and says when a copy has to be put aside before a file is replaced.

## Risk levels

Every tool also declares a static `risk`, shown on the card and in the log. Whether Puck asks follows from the kind of step above, not from the risk:

| Level | Meaning | Examples |
|---|---|---|
| `safe` | reversible, local | `files` (inside the workspace), `goals`, `reminders` and `triggers` (list, get, the step-by-step bookkeeping of a goal's plan), `contacts` (search, get, list), `skills` (list, use), `phone_screen`, `computer_screen` |
| `moderate` | reaches outside or changes state | `web_fetch`, `web_search` (the query goes to the search service), `python_execute`, `read_emails`, `browser`, `remember` and `forget` (what is remembered shapes every later turn), `contacts` (add, remove), `phone_act`, `goals`, `reminders` and `triggers` (create: standing work the model takes up later on its own; cancel, and a goal's `set_status` and `update`: the standing work changes or stops) |
| `sensitive` | hard to undo or externally visible | `shell`, `send_email`, `skills` (save, remove; a skill is standing instructions the model will follow later) |

A tool can raise the level for a particular call in `assess()`: `shell` attaches a warning on patterns such as `rm -rf`, `sudo`, `curl | sh`; `python_execute` is `moderate` for plain computation and files in the workspace (inside a working sandbox; without one, on macOS, Windows or a Linux box without bubblewrap, every script is `sensitive`, since the static check is then the only wall) and `sensitive` with the reason on the card when the code reaches the network, starts other programs, reads environment variables, deletes files or touches paths outside the workspace; `web_fetch` refuses private and loopback addresses outright, on every redirect hop; `phone_act` is `sensitive` with a warning when the `label` of a tap (the operator's words for what is under the finger) contains 确认支付, 转账, 提交订单, 发送, 删除 or another of `[gui] sensitive_words`, or when a step types and submits at once; a tap with no label carries a warning of its own ([gui.md](gui.md)). Tools also declare `reads_private_data` (taints the conversation) and `egress` with an optional `egress_target` (the host a call sends data to; unknown for `shell` and `python_execute`; the app's id for the phone), used by taint tracking.

Subprocesses started by `shell` and `python_execute` get a scrubbed environment: variables whose names look like credentials (`*KEY*`, `*TOKEN*`, `*SECRET*`, `*PASSW*`, `*CREDENTIAL*`, `*AUTH*`, `*COOKIE*`, `*SESSION*`), everything under `NANOMUSE_`, `AWS_`, `AZURE_`, `GOOGLE_`, `GH_`, `GITHUB_`, `NPM_`, plus `SSH_AUTH_SOCK`, are removed before the child starts, so code the model wrote cannot read the model's own API key or the vault key out of `os.environ`. Neither tool takes `{{vault:NAME}}` placeholders: a command that carries one is refused with the reason instead of running with the literal text; the vault's values reach only the connectors configured with them. The coding CLIs (`coding_tool`: Codex, Claude Code, Cursor) get the same scrubbed environment plus their own account variables (`OPENAI_*`/`CODEX_*`, `ANTHROPIC_*`/`CLAUDE_*` with the cloud credentials when `CLAUDE_CODE_USE_BEDROCK`/`_VERTEX` says so, `CURSOR_*`), nothing else of the runtime's.

The recursive deletion warning recognizes combined flags such as `rm -rf` and separate flags such as `rm -r -f` or `rm --recursive --force`. A flag in a later command, a different long option or a filename after `--` does not complete that combination. Before checking dangerous patterns, the scan joins backslash-newline continuations, including those splitting a command name or an option. The command shown for approval and sent to the shell stays unchanged. These checks identify common command patterns, not every possible shell program; quoted literal text can also trigger a warning.
Directory removal through `Path(...).rmdir()` carries the same deletion warning as `Path(...).unlink()` and `os.rmdir()`. Inside a working sandbox, this raises the Python call to `sensitive`; a yes given earlier in the task does not cover it. The Python scan also checks comma-separated and `from` imports, deletion through a variable such as `path.unlink()`, and workspace-prefixed absolute paths containing `..`. It recognizes common syntax; static checks do not replace the operating-system sandbox.

## The sandbox

Meta Muse gives each user's agent a VM of its own. Puck runs on your machine, so it does the next best thing on Linux: every `shell` and `python_execute` call runs in its own namespace, made with [bubblewrap](https://github.com/containers/bubblewrap) (the tool behind Flatpak; unprivileged, `apt install bubblewrap` / `dnf install bubblewrap`). Inside the box:

- the workspace (and `agent.extra_roots`) are the only writable places: `/usr`, `/etc`, `/opt`, `/var` are read-only, `/tmp` is private to the call, `/proc` and `/dev` are fresh;
- your home directory does not exist, and with it the vault, the data directory, ssh keys, cloud credentials and browser profiles. The only exceptions are the directory the running Python lives in (a venv or a `uv`-managed interpreter is often under home), read-only, so `python_execute` runs with the same interpreter and packages as Puck, even when you start it with `../venv/bin/python`; the skill folders (built-in and yours), read-only, so a skill's scripts and reference files can be run and read from inside; and what you share on purpose: `[sandbox] share_read_only` for programs (`~/.nvm` with node and the Feishu CLI in it), `share` for the state a tool must also write (its login, `~/.lark-cli` and `~/.local/share/lark-cli`). Shared directories under your home are also visible at the same place under the box's own home, so a tool that looks in `$HOME` finds them; the rest of home stays out. A data directory that sits inside the workspace is masked;
- there is **no network** unless the call was assessed as needing it: a `shell` command that runs a network program (`curl`, `wget`, `pip`, `git`, `ssh`, `npm`, `docker` …) or contains a URL or hostname, or says `network=true`; a `python_execute` script that imports a network module (`requests`, `httpx`, `socket`, `urllib` …), starts other programs or says `network=true`. Everything else runs with only the loopback interface. A command that fails for want of the network gets a note in its result saying so, and the model can run it again with `network=true`, which is then an egress call and goes through the same review as any other;
- the process tree, IPC, UTS and cgroup namespaces are separate; `HOME` and `TMPDIR` point into the private `/tmp`; `NANOMUSE_SANDBOX=bwrap` is set so a script can tell.

This changes what *egress* means for `shell` and `python_execute`: without a sandbox, or when the sandbox cannot isolate the network, every call is treated as one that may reach the network. After private data has been read, it asks at every level, `always_allow_tools` or not, and unknown-destination code cannot receive a lasting grant. With working network isolation, here or [in the server's container](#commands-without-the-network), only calls that are given network access count as egress. A boxed `ls` after reading mail cannot send anything anywhere, so it does not ask on that ground; it is still `sensitive` and still asks in `ask` mode, as every shell command does.

`[sandbox] mode` is `auto` (the default: use bubblewrap when it is installed and can create a namespace here), `bwrap` (insist: `nanomuse doctor` fails and the log says why when it cannot) or `off`. Where it does not work, on macOS, Windows and most Docker containers (the default seccomp profile blocks unprivileged user namespaces, which is fine: the container is the box), commands run as before, with the scrubbed environment and the workspace as working directory, and *Settings → Safety* says so. `nanomuse doctor` prints the sandbox line; the settings API has it under `sandbox`.

### A user of their own for commands, in the server's container {#commands-of-their-own-user}

On the server set up with `server/install.sh`, everything the agent starts runs as the user `agent`: `shell` and `python_execute`, the programs of connectors, MCP servers over stdio, the coding CLIs and commands sent from your other devices. Puck itself and its browser are the user `muse`. The kernel keeps the two apart, so a command cannot read the data directory with the vault's key, the browser's profile or memory, watch its screen, type into it, or stop it. The workspace belongs to both. In the data directory commands reach two folders only: `connectors`, and `skills` for reading.

- A small helper starts the commands and stays root for it. It takes orders from Puck's user alone and can start programs as `agent`, nothing else. If it ever ends, commands fail; they never run as Puck instead.
- Puck opens files in the workspace without following a link that a command may have put there.
- Commands share one user. One can read what another has in memory, such as the key of a connector whose program is running.
- Your other devices reach the workspace through the hub, and none of Puck's own files.

This needs the container to start as root and `NANOMUSE_RUN_AS=muse`, as `server/docker-compose.yml` has it. A plain `docker run` of the image, and every installation outside Docker, works as before. How to go back: [server/README.md](https://github.com/FelixSteindorff/PuckAgent/blob/main/server/README.md).

### A command that needs no network gets none {#commands-without-the-network}

In that container, with [the home network closed](#commands-and-the-home-network), a command gets the network only when it needs it, as in the [box](#the-sandbox) on a Linux computer: by what it runs or imports, by an address in it, or because Puck says so. Every other command reaches nothing, neither the internet, nor a name server, nor a program in the same container. So listing files, converting one or calculating something asks nothing on the ground that private data was read. When such a command fails for want of the network, Puck is told and can run it again with it, and only that is a question in a chat that holds private data.

- The kernel refuses the packets, by the group the command runs in. What the command starts is in the same group and cannot leave it, and it cannot look into a program that has the network.
- What a command started ends with it, also what it put in the background. So nothing with the network stays behind that could pass on what a later command writes.
- Programs of connectors, MCP servers and coding CLIs keep their network. They and a command that runs at the same moment share the workspace with it.
- One way stays open. All commands share the workspace and the agent's home folder, and one without the network may write there. It could leave private data together with a file that a later program reads by itself when it starts, such as `~/.curlrc`, `~/.gitconfig`, a repository's `.git/config` or `~/.local/bin/curl`. A later command with the network then carries it out. Its card does not show that, and in a chat that read nothing private there is none. The same was possible before, when every command had the network.
- Where `guard_commands` is off or the rules cannot be set, nothing of this holds: every command counts as one that may reach the network.

### Commands stay out of the home network {#commands-and-the-home-network}

In that container the user `agent` reaches the internet and not what is near: private addresses, the container's own networks and gateway, and the addresses of the machine it runs on. That covers the router, the devices at home, the relay and the password vault. It holds for `shell`, `python_execute`, the coding CLIs, and also for connectors and MCP servers that run as a program there. Puck itself keeps its ways to the model, the mail server and the connected services.

- The rule looks at the address a packet goes to. A name that leads into the home network opens nothing, whoever answers for it.
- IPv6 is refused as a whole, because devices at home have addresses there that look like any other.
- What a command needs at home is released by address in [`[network]`](configuration.md#network), for example a smart home at `192.168.1.20:8123`. When a command is refused, Puck gets told so and can name the address to you. It cannot release it itself.
- The rules are set at the start, before anything else runs. After that no program in the container has the right to change them.
- If they cannot be set, no command runs, and the log, `nanomuse doctor` and *Settings → Safety* say why.

It is on in new installations with `server/install.sh`. One from before stays as it is until you decide, and says so in the same three places. How to turn it on: [server/README.md](https://github.com/FelixSteindorff/PuckAgent/blob/main/server/README.md).

What it does not do: stop a command from sending something to the internet, that is what the questions are for; keep away a service at home that your router opens to the internet; and hold back Puck's browser, which is not a command and has [checks of its own](#addresses-the-conversation-has-seen).

**Ubuntu 24.04 and its derivatives** restrict unprivileged user namespaces with AppArmor: `kernel.apparmor_restrict_unprivileged_userns=1` leaves a namespace made by a program with no AppArmor profile of its own without capabilities. Depending on the machine, bubblewrap then fails outright (`bwrap: setting up uid map: Permission denied`) or makes the box but cannot set up its network namespace (`bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted`). In the second case Puck keeps the box for the file system and gives up on the network: the status line says *the network is not blocked*, and `shell` and `python_execute` calls are judged as they are without network isolation: every one may reach out. In both cases the fix is the stock profile for `/usr/bin/bwrap`, which Ubuntu 25.04 ships in `apparmor` and 24.04 has in `apparmor-profiles` (it was pulled from the default set after a Flatpak regression):

```bash
sudo apt install apparmor-profiles
sudo install -m 0644 /usr/share/apparmor/extra-profiles/bwrap-userns-restrict /etc/apparmor.d/
sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict
```

`nanomuse doctor` says when this is the situation. Turning the restriction off (`sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`) also works but weakens the whole machine, not just the box.

## Decision order

For each call, the first of steps 1 to 4 that matches sets the decision; steps 5 and 6 then run on every decision:

1. **`deny_tools`** → deny.
2. **`[[sentinel.rules]]`**: `tool` (glob, `*` for any) plus `match`, a map of argument name → glob pattern matched against `str(value)`. The first rule that matches wins and yields its `action`. A rule that asks, asks each time.
3. **`always_ask_tools`** asks each time, **`always_allow_tools`** never, step 5 excepted.
4. **The level × the kind of step**, as in the [table above](#levels). In `config.toml` the level is `[sentinel] mode`: `strict` is Cautious, `ask` is Balanced, `auto` is Independent.
5. **Sending, buying, deleting for good and dangerous commands** ask whatever 3 and 4 said. Only an explicit `allow` rule answers them.
6. **Taint**: private data was read in the conversation **and** the call can carry it to a place that is neither on `egress_allowlist` nor named by you → a question of its own, at every level, even after a yes to commands or to the screen. Reading a web page is the exception: it never asks for this reason, it opens [an address the conversation has seen](#seen-addresses) and passes over any other.

A tool can also say that only a person may set it off (`person_only`). `saved_login`, which asks for a login from the password vault (`tresor/README.md`), does. Such a call is denied in a routine, a goal, a trigger, and a task from another device, and once private data was read in the conversation unless the person wrote the website's name there themselves. No rule, answer or level changes that. The yes itself is not a card of the Sentinel's: the vault's guard asks for it and checks it. Filling the login in is refused wherever commands have [no user of their own](#commands-of-their-own-user). What was filled in is replaced by `[hidden]` in every tool result, the audit and the log (`nanomuse/unseen.py`).

An identical sensitive call that already succeeded in this conversation carries a warning.
It asks at every level, and a yes given earlier does not cover it. An explicit `allow`
rule can still override the warning. The check lasts while the runtime holds the conversation.
Concurrent identical sensitive calls wait for the first execution to finish before this
check runs. Cancellation after execution starts leaves an unknown outcome, so a retry
also asks rather than assuming the action did not happen. A reported failure does not
count as a successful action; this is an approval safeguard, not an exactly-once guarantee.
Repeated-call fingerprints and cancelled outcomes are held in memory and reset when the
runtime restarts. Saved successful-result markers can rebuild the model's action note
after loading a conversation, but do not restore these approval fingerprints.

`nanomuse daemon` has nobody at the keyboard: a step that asks there is declined with a note, and the model goes on with what it can.

## Captchas

`browser_captcha` solves a captcha for a person who cannot see it ([browser.md](browser.md#help-with-a-captcha)). The Sentinel refuses it in every mode, whatever the rules allow, unless the switch is on and a person asked for it in the words of the running turn, said yes to the question about it, or pressed the button while they have the page. Quoted text does not count, and a run nobody typed never gets it. Every try is a `captcha_try` line in the audit log with the site, the provider, the number, the outcome and how it was asked for, never with the picture, the task or the answer.

## Bounded workspace write retries

The Python runtime retries a failed `files.write` at most twice (after short pauses of
200 ms and 500 ms) when its target is an ordinary file inside the workspace, or is still
absent. Every attempt passes through Sentinel and the current task budget. The tool
result and reply report the retry count and outcome. This does not add retries to the
phones' native agent loops.

Append operations, links in the target or its workspace parents, hardlinked files,
special files, outward actions and sensitive calls are excluded. The target and parent
directory identities and the target's file metadata must still match before a retry and
after any approval wait. If a failed attempt created a previously absent file or changed
an existing file, automatic retry stops. A denied call is never retried. These are filesystem
checks, not isolation from another process changing the workspace during a write.

## Approvals

When you decline an approval, you can add a short reason. The agent gets that
reason with the failed step. With memory enabled, the runtime saves it under
**Memory → Approval notes** and brings it back for a later matching request.
You can remove it from Memory. The note supplies context to a future decision.
Automatically skipped approvals create no notes.

When the decision is *ask*, the UI (console, or a card in the app) shows the tool, the summarised call, what you asked for that led to it (the *purpose*), the exact arguments and the reasons, and says what a yes covers: this task and this kind of step, or this one step. The answers are **Yes** and **No**. After a no the tool is not run; the model gets a "Sentinel blocked" result and is told not to try the same thing another way.

Concurrent calls of one task that ask about the same kind of step wait for the pending question and then go by its answer, so one question does not become five. Another conversation does not wait for that card.

A computer or phone you allowed to use this computer without asking is listed under Permissions with a button to take it back; `DELETE /api/approvals/grants/{key}` and `DELETE /api/approvals` do the same from the API, and `/forget-approvals` in `nanomuse chat`.

In the app an unanswered card times out after `server.approval_timeout` seconds (default one hour) and counts as a no; a step of a background run waits up to a day. The agent keeps accepting new messages while a card is waiting. Cards that were still pending when the server stopped are marked expired on restart; the run behind them is gone.

## Confirming by hand {#by-hand}

A yes in the app says that somebody holds a device that is signed in. For two kinds of step that can be too little, so you can set up a confirmation with Face ID, a passkey or a PIN. Until you do, everything stays as described above. Once one of them is set up, on whatever device, it counts everywhere.

**Setting it up.** In the web app under *Settings*, *Sentinel*, *Confirm buying and deleting*: a PIN typed twice, or a passkey. When you say yes to such a step, a dialog names the step and the sum first and then takes the passkey or the PIN. Closing it answers nothing, the question goes on waiting. A passkey belongs to the address it was made at. Browsers make passkeys and seal a PIN only on `https` and on `localhost`; a page that came over plain `http` says so and names what can confirm instead.

The Linux app asks for the PIN in a window of its own and seals it there, so it works over plain `http` as well, and the page in the app never has a field for it. It remembers the server's key and warns before a PIN goes to another one. It has no passkeys ([why](desktop.md#the-pin-for-buying-and-deleting)). If a step is answered on another device while a dialog is open, the dialog closes and says how.

**With the password vault.** Who runs the [vault](https://github.com/FelixSteindorff/PuckAgent/blob/main/tresor/README.md) has a PIN, passkeys and phones there already. *Use the PIN and passkeys of the password vault*, in the same place in the settings, lets those count here too, so there is one PIN and not two. Nothing does this by itself. It takes a proof: of what is set up here, or, where nothing is, of the vault. What was set up here is then removed, and each browser, app and phone has to be connected to the vault once, with a code from the server. From then on the guard checks every proof, for the same text, and its history says *confirmed* with the name of the means. It opens nothing by that. The PIN, passkeys and phones are changed in the vault, by its rules. If the guard does not answer, or another one is in its place, nothing is confirmed: buying and deleting for good wait until it is back. *No longer use the password vault for this* ends it, with a proof of the vault; without the vault only the command on the server does.

| Asks for the confirmation | Stays a yes in the app |
|---|---|
| buying, ordering, booking, wherever it happens | sending and publishing |
| a button whose own words say that something is deleted for good, or an account closed: browser, phone, computer | a click where the page or the screen names no element |
| a contact that is deleted, or a photo on the iPhone | a single event, reminder or notification on the iPhone; ending a contract, unsubscribing, cancelling, uninstalling |
| a tool of a connected service named *delete*, *erase*, *purge*, *wipe* or *destroy* | one named *remove* or *drop*, which mostly takes a label off or a song out of a list; one that uses the trash |
| | a button that empties a field, a search, a filter or the cart; *Delete* on an on-screen keyboard |
| a command that deletes outside the agent's own workspace, wipes a disk or a database, or empties the trash | tidying in the agent's own workspace and in `/tmp`; a path that only running the command would tell |
| a command that deletes on another computer of yours | code: `python_execute`, a downloaded script, `sudo` |

The line is drawn in one function, `confirmed_by_hand` in `nanomuse/permissions.py`. It goes by the button, the screen, the tool's name and the command, never by what the model says about them.

**How it is checked.** The server hands out a text about exactly the step that waits: what it is, where, for how much where a sum could be read, a fingerprint of its arguments and a random number. The device shows the step, and the proof is made for that text. It is good for five minutes, once, and for no other question. The server checks it itself. Before the step is carried out, the Sentinel looks at it again; if the price, the button or the target has changed since, the step is refused.

**A yes without it is turned down on every way**: the app, the API, another device, the relay, a chat app, a call, an app from before this. The question goes on waiting, and the chat says once what is missing. A no never needs anything. A notification could not answer these questions before either.

**The PIN** has at least six characters and may contain letters; easy ones are refused. It reaches the server sealed, is kept only as a salted scrypt value in `confirm.json`, and is in no log and no message to a model. After five wrong tries it is locked, also over a restart, until another means has confirmed something or the setup was ended on the server.

**Changing the setup** takes a means that is already there, for every addition, change and removal. The very first one does not, so every device is told of it.

**If everything is lost**, end it on the machine the server runs on and restart the server:

```bash
nanomuse confirm reset
```

It has to run as the user the server runs as, in Docker inside the container. The agent's own commands cannot do it with a plain yes: a command, a script or a file that names this needs the confirmation itself. That is a look at the words, and a script can hide them. Where commands run in the [sandbox](#the-sandbox) or as [a user of their own](#commands-of-their-own-user) they cannot reach the file at all; without either, the confirmation holds only as far as you read the scripts you say yes to.

**If `confirm.json` is damaged**, Puck starts all the same. Buying and deleting for good then stay locked, on every device, and a message names the command above. The file is left as it is until you run it; `GET /api/confirm` says `damaged: true`.

**What it does not cover.** Somebody who has the token but no means can still read, chat, send in your name after a yes, and answer every other question. They can add a connected service or call one harmless; its tools for buying and deleting ask all the same as long as their names say what they do. They can set the confirmation up first where nobody has, which is why every device hears of it. They can lock the PIN with five wrong tries, but not get past it; a passkey or a phone still works then. An `allow` rule in `config.toml` answers a question before it is asked, here as everywhere. And whoever controls the machine the server runs on controls this too.

### For apps {#by-hand-for-apps}

`GET /api/confirm` gives `{id, key, active, pin, pin_locked, passkeys, devices}`; `POST /api/confirm` takes `{key, nonce, data}` and answers `{nonce, data}`. From another device it is `confirm.status` and `confirm.person` over the hub ([hub.md](hub.md)). The message is sealed for the server's `key` as in the password vault (P-256, HKDF-SHA256, AES-256-GCM, `tresor/puck_proof/box.py`), with the label `puck-confirm-1`. Inside is one call:

| `call` | with | answer |
|---|---|---|
| `state` | | as `GET /api/confirm` |
| `step` | `id` of the card | `{nonce, details, seconds}`; `details` is the text, JSON: `kind`, `summary`, `target`, `amount`, `service`, `purpose`, and for a command `command`, `folder` and, on another computer, `device`, its id in the hub. A command over 8,000 characters is cut and comes with `command_cut: true`: say that it is not the whole one |
| `confirm` | `id`, `nonce`, `proof` | `{confirmed: true}`; the card is answered with yes by it |
| `begin` | `what`: `pin`, `passkey` (`name`), `device` (`name`, `key`), `tresor`, `remove` (`kind`: `pin`, `passkeys`, `devices`, `tresor`; `id`) | `{nonce, details, seconds}`, for a passkey `challenge` too, for `tresor` `means` |
| `change` | the same, `nonce`, `proof`; `pin`, or `passkey {client_data, auth_data, key, credential}` | the new state |

`proof` is `{kind: "pin", pin}`, `{kind: "device", id, signature}` or `{kind: "passkey", credential, client_data, auth_data, signature}`. What is signed is `puck-confirm-step`, a line break and `details` as it came; a passkey's challenge is the SHA-256 of that. For the first setup there is no `proof`, except for `tresor`.

**Where the vault confirms**, the state has `tresor: {id, key}`, and `pin`, `passkeys` and `devices` are the vault's; a `device` is an app paired with it, by the id it has there. `tresor_error` says why nothing can be confirmed now: `tresor_away`, `tresor_changed`, `tresor_old`. `GET /api/tresor` says `confirm: true` where a vault could take over. Then:

- `proof` is `{kind: "tresor", sealed: {key, nonce, data}}`. Sealed, with the label `puck-confirm-1`, but for the guard's key, is `{client, about, proof}`: the word the guard gave this device when it was connected, the SHA-256 of what is signed (base64url, no padding), and one of the three proofs above. Use the guard's key you kept when you were connected, and `tresor.key` only where you have none.
- A PIN needs `client`; a passkey and a phone's signature do not.
- Taking over (`what: "tresor"`): where something is set up, `proof` is one of that. Where nothing is, it is one of the vault: `means` in the answer to `begin` has its `id`, `key`, `pin`, `pin_locked`, `passkeys` and `devices`. Ending it is `remove` with `kind: "tresor"`.

Errors come as `{error}`: `not_set_up`, `too_late` (the text or the question is no longer good, get a new one), `not_confirmed`, `wrong_pin` with `left`, `pin_locked`, `weak_pin`, `too_many` (twenty of a kind), `damaged`, `bad_request`; with the vault also `code_needed` (not connected to it), `web_off`, `tresor_away`, `tresor_old`, `tresor_empty` (it has no means yet) and `in_tresor` (to be changed there). A message that cannot be opened is a `400` with `unreadable`.

A card that needs it carries `by_hand: true`, and `amount` where a sum could be read. A plain yes to it is a `403` with `code: "confirm_needed"`, on the WebSocket an `error` with the same `code`.

**For a call, or anything else that runs beside the chat:** `ui.waiting_by_hand(thread)` names the cards that wait for it. The bus says `{kind: "confirm", state, id, thread}` with `state` `waiting`, then `confirmed`, `refused` or `expired` (`allowed` when the setup was ended meanwhile and a plain yes was enough). So a call can say the step aloud, the app shows Face ID or the PIN over it, and the call hears how it ended. `{kind: "confirm", state: "setup"}` says that the setup changed. A [call](app.md#calls) does so: a spoken yes there opens the dialog and is no confirmation by itself. How that reaches another device stands in [hub.md](hub.md#the-account-s-server), under `proof`.

## Optional model observations

The Python runtime can ask a model to observe tool permission decisions. Open
**Permissions → Model review (observe only)** in the web app and switch it on, or set
`[sentinel.review] mode = "observe"` in `config.toml`. The default is `off`.
This setting is separate from Sentinel's `ask`, `strict` and `auto` policies.
It applies to the Python runtime, not the phones' native permission gates or DSH's
own approval system.

An observation is an additional, isolated model request. Empty model settings reuse
the active execution model, including a model selected for one turn. To use another
model, choose it under [*Models*](models.md), *Second look at actions*, listed there while
the observation is on, or configure `provider`, `model`, `base_url` and its optional
`api_key` under `[sentinel.review]`. Switching the observation off keeps the choice. A
model-only override can use the current provider's credentials. Changing provider or
endpoint does not carry the previous endpoint's key to the new destination. Keys entered
in the web app go into the vault. A separate key in `config.toml` must name an explicit provider
or address, so it cannot follow a chat model to a different endpoint. A failed
settings save preserves the active endpoint and its original key.

The reviewer receives a bounded task-purpose excerpt, risk flags and a snapshot
of the actual tool arguments before vault substitution. Known credentials and
common credential fields are redacted. It does not receive the full conversation,
tool outputs, or additional file contents. Script dependencies and remote MCP
implementations are not available to it. Missing or truncated context is marked;
an `allow` suggestion with incomplete input becomes `ask`. Enabling observation
shares this limited input with the selected provider and uses additional model
calls. Redaction is not a guarantee that arbitrary task text contains no private
information.

Suggestions never grant permission, reject an operation, or answer an approval
card. Reviews run in the background with a five-second timeout by default, a
6,000-character input limit and a requested 1,024-token output budget. Some
provider adapters, including ChatGPT sign-in, do not enforce that token budget;
the review deadline and the accepted response limit of 256 characters still apply.
At most four reviews
run at once; excess work is recorded as skipped. Provider errors, timeouts and
invalid responses are recorded without changing the normal decision.

**Activity** and `audit.jsonl` show `sentinel_review` records with the suggestion,
actual permission decision, decision source, model, status and a hash of the
full call snapshot. Reported token usage is recorded when available. The hash
identifies the reviewed arguments; it does not certify script dependencies or
remote code. Raw reviewer reasoning, responses and provider errors are not
stored in these records. This first mode gathers evidence for evaluating a
reviewer; it does not offer automatic model approval.

<a id="connected-services"></a>

## Connected services

For a connected service the kind of step comes from what the tool says of itself and from its name:

- a tool that reads runs without a question, also after private data was read: you connected the service yourself, and the model cannot redirect it. A tool counts as reading when the service marks it so (`readOnlyHint`) and its name does not say otherwise, or, without a mark, when its name begins with a reading word such as `list` or `search`;
- sending, posting, replying, inviting, sharing, following and voting asks each time, and so does a change that names guests or recipients;
- buying, ordering and booking asks each time, deleting for good too;
- any other change in a service you signed in to changes what is kept there: Balanced asks once in a task, Independent does it;
- a service running at home is operated without a question (a lamp, a tag on a letter, an announcement on your own speakers, a shopping list), except in Cautious. What reaches a person or costs money there asks each time all the same: a message, a mail, an invitation, an order. Puck tells by the tool's name and by its fields, such as a recipient. A tool that can do anything at all, such as *Call action* of Home Assistant, asks each time.

Through HomeKit on the iPhone, lamps and scenes are switched the same way; door locks, gates and alarms ask each time.

A service signed in to for reading only has just the reading tools, so the others cannot be called at all. `[mcp.servers.tools.<name>] risk = "sensitive"` makes a tool ask each time. A server added by hand is judged by the names of its tools in the same way.

Some services ask on their own before they go on, as Google does before it sends or shares. Such a question comes after Puck's and is shown as a card with the service's words. Only a person answers it, at every level, and with nobody there the answer is no. If the service offers *Always allow*, the service remembers it, not Puck. The audit log has it as `service_question`, without the service's words. Forms that want more than a yes or no are not answered, and the call ends.

## Taint tracking

Reading private data (`read_emails`, `recall`, another chat through `chats`, `contacts`, files outside the workspace, MCP servers marked `reads_private_data`) marks the conversation as tainted. From then on, a call in that conversation that can carry data to a place outside `egress_allowlist` asks once for that place in a task, at every level. A site whose address you wrote out yourself in the conversation counts as named by you and does not ask. Reading web pages never asks: an address nobody named is passed over instead ([below](#seen-addresses)). Taint is kept per conversation: a side chat that read your mail does not make the chat next to it ask, and clearing or deleting a conversation drops only its own taint. It is saved with the conversation and outlives a restart; a conversation saved before version 1.3.0 is judged once by the tools it used. The mark does not end when the mail itself has moved out of what the model sees, because Puck's later answers, and what it [wrote down of a long chat](configuration.md#long-chats), may repeat it. So the main chat, once it has read something private, stays marked until it is cleared. It does not follow data that crosses conversations through a memory or a workspace file. This is the practical defence against prompt injection: a web page cannot instruct the agent to post your inbox somewhere without you seeing the destination first.

For each source of yours you choose when it may be read at all: automatically, only on request or not ([*What Puck uses*](app.md#what-puck-uses)). The Sentinel looks that up before every call and once more right before it runs, so a choice you change counts at once, also while a question waits. A source that is read automatically needs no yes for looking, also in a routine. That does not hold for a tool declared public, which looks elsewhere, nor for a call to an MCP server with an address that neither you nor a public page named. Where what was read may go is decided as before.

Only on request, and a tool with `only_when_asked = true`, runs only when you ask for it in the chat, and what the conversation holds from then on is not learned, posted or handed on without a question ([configuration.md](configuration.md#only-when-asked)). This mark outlives a restart as well. It ends with your first message after a pause of an hour, and the model then no longer has that part.

`nanomuse chat` shows the state with `/tainted`; `/reset` clears it with the conversation and leaves other conversations as they were. The default allowlist covers search, Wikipedia, GitHub and PyPI; edit `egress_allowlist` to fit your own connectors. A destination you set yourself in the settings (the search provider under `[connectors.search]`, whichever it is) counts like the allowlist: the model cannot redirect it, so a search after private data was read goes through as it does with DuckDuckGo.

<a id="seen-addresses"></a>

### Addresses the conversation has seen

An address can carry data out: `https://example.net/?d=<your mail>` is a message to `example.net`. An address the model did not write cannot. So `web_fetch`, and the browser's `fetch` with a plain GET, open an address, whatever the conversation has read, when exactly this address came up in it before in one of these places:

- a message the person wrote, on any of their devices, or the words they gave a routine or a goal;
- a result of `web_search`;
- a link or a written-out address on a public page `web_fetch` read, or the address that page was finally served from;
- the result of an MCP tool declared `public_source = true` ([configuration.md](configuration.md#mcp-servers)), such as a news tool.

The whole address has to match. Only spellings of one and the same request are joined: letter case of scheme and host, the standard port, a missing `/` after the host, the escaping of characters, and the fragment after `#`, which is never sent. One more parameter, another path or another subdomain is another address.

After private data was read, any other address is not opened by them, and nobody is asked:

- an address the model put together or changed;
- an address that came only from mail, contacts, a file, a private or an undeclared tool: A page read with the browser's `fetch` does not vouch for its links either, because the browser may be signed in there.

The model is told why, and to find the page with `web_search` or to use another source, and the work goes on, in the chat as in a routine. The audit log has the call as denied, with the reason and `address_seen: false`. To have such an address opened anyway, write it in the chat: then it is yours.

**Pages opened for you.** When the browser goes to an address, or `device_open` opens one on another device, in a run you started yourself, you are asked instead of refused, once for that place in a task. No question at all is needed for an address that stands word for word in a mail, a file or a service's answer read in this conversation: the agent wrote none of it, so "open the link in the DHL mail" simply works. Three limits keep that from being a way out:

- *An address that acts.* A link to unsubscribe, confirm, sign in or reset does something as soon as it is opened, and the browser may be signed in there. When the address says so, you are asked each time. A link that hides behind a tracking address cannot be told apart and opens.
- *Several addresses.* A mail could hold one address for each letter and have a secret spelled out by which are opened. So one opens in a task without a question; another place asks.
- *Text the agent put there itself.* Once the conversation has written to a service, or run a command, what is read from there teaches no addresses. What an earlier conversation wrote there is not covered.

In a routine, a goal, the Feed or a task from another device nobody is asked and such an address stays closed. A round of the Feed is stricter than that: it opens only seen addresses from its start. Whether it may search on after something private follows the level ([app.md](app.md#feed-discovery)). `web_fetch` and the browser's `fetch` never ask.

Two things are opened although the exact address never came up: any page of a site whose address you wrote out yourself, and the bare front page of a site you named. 

This is about taint alone. If you want to be asked before a page, `always_ask_tools` and a rule with `action = "ask"` do that. Everything else that can carry data asks as described above: typing and submitting in the browser, a POST, `send_email`, the shell.

**Why this and not more questions.** Text slipped into a mail or a page can tell the model to do something; it cannot answer a card, and it cannot make an address one that you wrote. So the way out by reading is closed without asking you, and the ways out by writing are either sending, which asks each time at every level, or a new place for private data, which asks once. In everyday work the first never shows and the second is rare, because your own services, the search and the sites you name count as chosen by you.

An address that also stands in the call's own arguments is not learned from its result, so text the model wrote does not come back as a seen address. The same goes for the links of a page the model opened at an address of its own making because the host is on the allowlist.

**Redirects.** A seen address may lead to another public host: the model wrote none of it, and private addresses are refused on every hop as always. An address of the model's own making that was let through for its host alone (the allowlist) may not: a redirect to a host that is neither allowed nor the same site is refused, and nothing is sent there. An allowed host with an open redirect is thus no way around the rule. An address you approved on a card is followed as before.

**Pictures.** A picture in an answer is requested as soon as somebody looks at it, so its address can carry data out like any other, without a tool and without a question. The web app, the desktop app and the app on iPhone and iPad therefore load a picture from another site by itself only when its whole address is one the conversation has seen. Otherwise its description stands there with a button that names the site and loads the picture when you press it. This holds for the chat and for posts in the Feed, whether or not private data was read. `web_fetch` leaves the pictures of a web page out of what the agent reads, so a picture address it names from such a page mostly has the button. The server names the addresses to every device of the account in the field `pictures` of a reply or a post, also through the relay and for posts you kept; what another device says about its own posts does not count ([cloud.md](cloud.md)). The list goes by the address, whatever stands behind it: a video's first frame and a sound are requested like a picture and wait like one. The web app and the desktop app show neither from a text and start nothing by itself. On iPhone and iPad loading such a picture is an action of the message with VoiceOver, and a sound from another site is fetched only when you play it ([ios.md](ios.md)). The Android app does the same in the chat and the Feed; what the phone itself answers or posts comes with no list, so a picture from another site always has the button there.

Seen addresses belong to one conversation and go when it is cleared or deleted. They are kept as digests in `<data_dir>/links.db`, so they outlive a restart and the summarising of a long chat, and the file does not list what you read. After 60 days without coming up or being opened again an address is forgotten.

What remains: a page can offer many links, and which of them is opened next says something. That is a few bits a request to a page already open, not the text of a mail; the same goes for a page that names many pictures and has one of them shown; `taint_tracking` never covered more than the address itself.

## Credential vault

```bash
nanomuse vault set EMAIL_PASSWORD        # prompted; stored Fernet-encrypted in <data_dir>/vault.enc
nanomuse vault list                      # names only
nanomuse vault delete EMAIL_PASSWORD
```

Config values (the model's key, mail, calendar and contact links, the search key) reference secrets as `{{vault:NAME}}`; the placeholder is what the model sees, and the connector is built with the real value. Tool arguments do **not** carry secrets: no production tool opts in (`accepts_secrets`), so a `{{vault:NAME}}` in a `shell` or `python_execute` call is refused with the reason rather than run with the literal text (a tool of your own may opt in; Sentinel then substitutes immediately before execution). If a secret shows up in any tool's output it is replaced with `[REDACTED:NAME]` before the model reads it. The key is `<data_dir>/vault.key` (created on first use, mode 600) or `NANOMUSE_VAULT_KEY`.

## Audit log

Every user message, model turn, decision, approval, tool call and result is appended to `<data_dir>/audit.jsonl` with a UTC timestamp:

```bash
nanomuse audit -n 50          # table
nanomuse audit --json         # raw lines
```

The app's activity sheet (tap the avatar) reads the same file.

## What this does and does not protect against

Meta Muse runs each user's agent in its own cloud VM with the Sentinel outside it. Puck runs on your machine, as your user, and its Sentinel is a module in the same process. That changes what the safeguards can promise. Honest summary:

**Covered**

- *The model acting beyond what you asked.* Every tool call goes through the policy; what your level asks about stops for a decision, and sending, buying and deleting for good stop at every level.
- *Prompt injection that tries to exfiltrate.* Once private data has been read, egress to any host not on the allowlist asks first, with the destination on the card; a web page is read only at an address that came from you, a search or a public source, and otherwise passed over ([seen addresses](#seen-addresses)). `web_fetch` cannot be pointed at loopback, link-local, private, carrier-grade NAT (100.64.0.0/10, a Tailscale network) or cloud-metadata addresses, in IPv4 or IPv6, including through redirects.
- *The model seeing your secrets.* Keys and passwords live in the encrypted vault and enter tool calls as placeholders; they are substituted after approval and redacted from results. Subprocesses do not inherit credential-looking environment variables, and in the sandbox cannot read the vault, the data directory or anything else under your home. The model never sees the access token of the app.
- *Not knowing what happened.* Everything is in `audit.jsonl` and the Activity view.

**Not covered: know this before you run it**

- *OS-level isolation, where the sandbox does not run.* On Linux with bubblewrap a boxed command sees only the workspace, cannot reach your home directory and has no network unless the call says so (see [The sandbox](#the-sandbox)); a bubblewrap namespace is not a VM, and a kernel vulnerability or a `network=true` call you approve is still what it is. Everywhere else `shell` and `python_execute` run as you: a command you approve can do anything you can, and the pattern checks are a tripwire an adversarial script can evade. Run Puck in a container or a dedicated user account there if the workspace touches anything you would miss (the Docker image is one such setup).
- *The vault key on disk.* By default the Fernet key sits next to the vault (`vault.key`, mode 600). Anyone who can read your data directory can decrypt the vault. Set `NANOMUSE_VAULT_KEY` from a secret manager if that matters to you.
- *DNS rebinding.* `web_fetch` checks the resolved address before the request; a hostile DNS server answering differently a moment later can still point the request at an internal address. The taint rule and the allowlist limit what such a fetch could be combined with.
- *What a command really does.* Commands are judged by what is written in them. A script file that sends or deletes, or a command that hides it by a detour, is a command like any other, so in Independent it runs, and in Balanced a yes to commands covers it.
- *What a button really does.* In the browser a button is judged by its words and its form as the page gives them. A page that labels a purchase *Continue*, and shows neither a total nor how you pay, gets past that.
- *The network the app is on.* The API is protected by a bearer token over plain HTTP by default. Do not expose the port to the internet; use Tailscale or a TLS reverse proxy. Secrets typed into the Connections screen travel over that connection.
- *What the model providers see.* The memories that fit a message go to the chat model with it; that is what memory is for. A picture attached in chat goes to the chat model as image content when it takes images (`llm.vision`); a document does not go anywhere until the agent reads it with `files`, and then its text goes the way every tool result does. With recall by meaning, the text of every memory also goes to the embedding endpoint, once each, and each message once. When that is the model's own endpoint nothing new is shared; when it is another service (`memory.embedding_base_url`), that service sees your memories and messages too; a local Ollama is the choice that shares them with nobody. Embedding calls are not tool calls, so they are outside the taint rule; they never carry vault values.
- *Approval fatigue.* If cards are approved without reading them, none of this helps.

Report anything that contradicts the "covered" list; see [SECURITY.md](../SECURITY.md).

## Writing a safe tool

- Set an honest `risk`; when in doubt, `moderate`.
- Set `reads_private_data = True` if the output can contain the user's private data, and `egress = True` (with `egress_target` from `assess()` when the host is known) if the call sends data anywhere.
- Override `assess()` to raise the level for dangerous argument patterns and to produce a short human-readable `summary`; it is what the approval card shows.
- Never read secrets yourself. A tool that genuinely needs one opts in with `accepts_secrets = True` and lets Sentinel resolve `{{vault:NAME}}` placeholders; the built-in tools do not.
- Return errors as `ToolResult(error=...)` rather than raising; `safe_execute` catches the rest.
