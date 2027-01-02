# CLI

Every command accepts `--config PATH` (`-c`). `--auto` sets the level Independent for that run ([sentinel.md](sentinel.md#levels)); explicit deny rules still apply.

## Talking to the agent

```bash
nanomuse serve [--host 0.0.0.0] [--port 8787] [--no-qr] [--no-auth]
```

The always-on agent with the phone app. See [app.md](app.md). `--no-auth` is for local development only.

```bash
nanomuse chat [--resume] [--show-thinking] [--auto]
```

Interactive session in the terminal with approvals inline. Slash commands:

| Command | Effect |
|---|---|
| `/help` | list commands |
| `/reset` | clear the conversation and the taint flag |
| `/memory`, `/goals` | list memories / goals |
| `/audit [n]` | recent audit entries |
| `/tools` | tools the agent can use right now |
| `/tainted` | whether the conversation has read private data |
| `/permissions` | devices that may use this computer without asking |
| `/revoke <key>` | take one back |
| `/forget-approvals` | forget every yes and no given so far, and those devices |
| `/exit` | quit (also `/quit`, `/q`) |

`--resume` continues the most recent session (`<data_dir>/sessions/`).

```bash
nanomuse run "Summarise the top three Hacker News stories into hn.md" [--auto]
```

One task, then exit. Non-zero exit if the agent fails.

```bash
nanomuse daemon [--interval 3600] [--once]
```

Advance every active goal in its own one-off session, sleep, repeat; what each pass did is printed here. Runs at the level Independent (`auto`), with nobody to ask: a step that asks at every level is declined. So pair it with deny rules and a tight `egress_allowlist`. It is the plain, unattended cousin of the app's *Background work* switch inside `nanomuse serve`: that one picks one goal per interval, runs it in the chat's own context with the chat's Sentinel, posts the progress to the chat and remembers across restarts what it owes ([app.md](app.md#background-work)); the daemon has no chat and no memory of passes, it just runs.

## Goals

```bash
nanomuse goals list [--status active|paused|done|cancelled] [--category health|finance|career|learning|…]
nanomuse goals show g_1a2b3c
nanomuse goals add "Learn Rust" -s "Read the book, ch. 1–4" -s "Build a CLI" -s "Publish a crate" \
    --category learning --due 2026-12-31 --check-in "weekly sun 19:00"
nanomuse goals run g_1a2b3c            # one background pass now
nanomuse goals status g_1a2b3c paused
nanomuse goals delete g_1a2b3c
nanomuse goals contract show g_1a2b3c
nanomuse goals contract set g_1a2b3c --file contract.json
nanomuse goals contract clear g_1a2b3c
```

`goals contract set` attaches a host-confirmed evaluation contract (`goal_id`, monotonic `revision`, and `criteria`) read by the shadow observer. If `revision` is omitted in JSON, it increments past the highest prior revision (even after `clear`). A minimal workspace deliverable check (`size_bytes >= 1`, 16 MiB cap) looks like:

```json
{
  "criteria": [
    {
      "id": "report_ready",
      "subject": "workspace://weekly-report.md",
      "metric": "size_bytes",
      "op": "gte",
      "target": 1,
      "unit": "bytes",
      "collectors": ["file.bytes.v1"],
      "tier": 1
    }
  ]
}
```

Use `file.sha256.v1` (`metric: "sha256"`, `unit: "digest"`) when the exact target file digest is known in advance. The agent's `goals` tool has no contract write actions; `shell` runs remain governed by Sentinel rules.

## Reminders and routines

```bash
nanomuse reminders list [--all]                                  # --all includes the recently fired
nanomuse reminders add "Call mum" --at "2026-10-01 18:00"        # one message at that time
nanomuse reminders add "Summarise unread email" --repeat "weekdays 07:30" --task   # the agent does it, then reports
nanomuse reminders cancel r_1a2b3c
```

A reminder says one thing at the time you named; a routine (`--task`) is work the agent does at that time with its tools. Both fire from the running `nanomuse serve`: those set from the terminal land in the main chat, those set in a side chat stay there. Cadence grammar as for goal check-ins: `daily HH:MM`, `weekdays HH:MM`, `weekly <mon…sun> HH:MM`, `monthly <day> HH:MM`.

## Triggers

```bash
nanomuse triggers list [--all]                                                   # --all includes cancelled ones
nanomuse triggers add mail  "Summarise it and draft a reply" --match "landlord"   # a new mail whose sender/subject has every word
nanomuse triggers add event "Put together a one-page brief"  --match "review" --lead 30   # 30 min before a matching event
nanomuse triggers add watch "Tell me only what matters"                         # any new mail, any changed event, as it happens
nanomuse triggers add hook  "Check that the site is up"      --match "deploy"    # prints the URL to POST to
nanomuse triggers add device "Say the phone is back"         --match "pixel"     # a device of the account comes online
nanomuse triggers add phone "Say where I parked"             --match "parked"    # a shortcut on the iPhone tells something
nanomuse triggers cancel t_1a2b3c
```

A trigger fires when something happens rather than at a time: `mail` needs the email connector (the running server hears of new mail at once, or looks every `triggers.mail_poll_minutes`, by IMAP UID, so nothing is replayed and nothing fires twice), `phone` is for [what a shortcut on the iPhone tells](app.md#the-iphone-tells-something), `event` needs a calendar feed, `watch` either of them and covers every new mail and every changed event, and what the iPhone tells, `hook` is a URL with a key that any program can `POST` to; the body becomes the agent's context, and `device` needs this computer signed in to Puck Server with the hub on, and fires when a device of the account comes online (matched on the words in its name and kind; this computer never announces itself, and the devices already online when the app started are not an arrival). Each firing is a background run in the chat the trigger was set from, shown in the Feed as *New mail: …*, *Coming up: …*, *Webhook: …*, *iPhone: …* or *Device online: …*. The mail or the request is handed to the model as data, with the instruction that only your standing text says what to do.

## Calendar

```bash
nanomuse calendar add Work "https://calendar.google.com/calendar/ical/…/basic.ics"   # link goes to the vault as CALENDAR_WORK
nanomuse calendar add Family ~/family.ics                                            # or an .ics file on disk
nanomuse calendar agenda --days 7                                                    # what is on, grouped by day
nanomuse calendar free --day tomorrow --minutes 45                                   # gaps in the working hours
nanomuse calendar feeds                                                              # each feed: events, last read, error
nanomuse calendar remove Family
```

Feeds are re-read every `refresh_minutes` by the running server; `agenda --refresh` fetches now. The agent has the same view through its `calendar` tool, plus `draft`, which writes an `.ics` the app shows as an *Add to calendar* card; it never writes to your calendar directly.

## Contacts

```bash
nanomuse contacts search "ali"                          # by name, nickname, company, email or phone
nanomuse contacts list -n 20                            # the first people alphabetically
nanomuse contacts add "Bob Li" -e bob@example.com --note landlord   # into the agent's own book
nanomuse contacts sources                               # each address book: people, last read, error
nanomuse contacts add-source Google ~/Downloads/contacts.vcf         # a .vcf file, or a link (→ vault CONTACTS_GOOGLE)
nanomuse contacts remove-source Google
```

The agent has the same view through its `contacts` tool; `doctor` reports how many people it knows and from where.

## Skills

```bash
nanomuse skills list                                    # built-in and yours, on or off
nanomuse skills show trip-plan                          # the SKILL.md, as the model reads it
nanomuse skills new standup-notes                       # a SKILL.md to fill in, printed with its path
nanomuse skills add ./my-skill/                         # a folder or a SKILL.md file …
nanomuse skills add https://github.com/anthropics/skills/tree/main/skills/pdf   # … or a raw link / GitHub folder page
nanomuse skills disable inbox-triage                    # out of the model's list; the folder stays
nanomuse skills enable inbox-triage
nanomuse skills remove standup-notes                    # one of yours (built-in ones are disabled, not removed)
```

Skills are folders with a `SKILL.md` in the [Agent Skills](https://agentskills.io) format; yours live in `<data_dir>/skills/` and one with the same name as a built-in replaces it. In chat, `/name` at the start of a message runs one; `doctor` lists what is loaded and any folder it could not read.

## Memory

```bash
nanomuse memory list
nanomuse memory add "Prefers short answers" --category preference
nanomuse memory recall "写邮件给房东"    # what the agent would recall for this, with closeness
nanomuse memory forget m_9f8e7d        # id or a phrase to search for
nanomuse memory clear --yes
nanomuse memory tidy --dry-run         # what a tidy-up would merge and drop
nanomuse memory tidy                   # do it; every change is logged
nanomuse memory changes                # the log, newest first
nanomuse memory restore c_1a2b3c4d     # undo one change
```

`memory forget "MÜNCHEN"` removes every memory containing “München”, regardless of case. `%` and `_` match literally. Use `memory changes` and `memory restore` to undo the deletion.

`memory recall` shows the ranking the agent would get for a message: keyword hits and, when an embedding endpoint is set up ([configuration → memory](configuration.md#memory)), hits by meaning fused in, each with its cosine closeness, the way to see whether "写邮件给房东" finds "the landlord is Bob Li" before relying on it. `doctor` says whether recall by meaning is on, with which model, and how many memories are indexed.

## Vault

```bash
nanomuse vault set EMAIL_PASSWORD      # prompted; or --value for scripts
nanomuse vault list                    # names only, never values
nanomuse vault delete EMAIL_PASSWORD
```

Reference secrets as `{{vault:EMAIL_PASSWORD}}` in the config (connectors only; a command never receives a secret). See [sentinel.md](sentinel.md#credential-vault).

## Chat apps

```bash
nanomuse channels status [--json]              # what is switched on, connected, and who is paired
nanomuse channels pending                      # pairing codes people were shown and that wait for a yes
nanomuse channels approve 482913               # let the person who got this code talk to the Muse
nanomuse channels deny 482913
nanomuse channels login feishu [--lark]        # create the Feishu bot by scanning a QR code
nanomuse channels test feishu [--chat <id>]    # send a test message (default: the first paired chat)
```

With `nanomuse serve` running, these commands go through its API; otherwise they edit the files under the data directory and the server picks them up when it starts. The apps, pairing and what each one needs: [channels.md](channels.md).

## ChatGPT sign-in

```bash
nanomuse chatgpt login [--no-browser] [--port 1455] [--timeout 600]   # the browser opens OpenAI's sign-in page
nanomuse chatgpt status                        # who is signed in and until when; never touches the network
nanomuse chatgpt usage                         # what is left of the plan's usage windows
nanomuse chatgpt logout                        # forget the sign-in; nothing is revoked upstream
nanomuse chatgpt proxy [--port 0] [--token …]  # an OpenAI-compatible server on the loopback interface
```

Every subcommand takes `--json` (one JSON object per line) and, where it reaches chatgpt.com, `--proxy` (default: `[llm] proxy` from the config). What the sign-in covers and where the tokens live: [own-key.md](own-key.md#sign-in-with-a-plan-you-already-pay-for).

## Phone

```bash
nanomuse phone traces [--limit 20]                 # every phone_task on record: id, when, status, steps, goal
nanomuse phone trace pt-20260923-230710-5be7       # one task step by step: screen, latency, action, what was sent
nanomuse phone trace pt-20260923-230710-5be7 -o trace.html   # a self-contained page with every screen and tap drawn on it
```

Traces are written whenever the agent operates the phone ([gui.md](gui.md#traces)); the HTML page is one file with the screenshots inlined, made to be attached to an issue.

## Audit and config

```bash
nanomuse audit [-n 20] [--json]        # recent decisions, approvals, tool calls
nanomuse usage [--days 7] [--json]     # tokens, share from the cache and times, per model and kind
nanomuse config init [--path config/config.toml] [--force]
nanomuse config show                   # effective settings, secrets masked
nanomuse config path                   # which file is in use
nanomuse doctor [--no-model]           # config, data dir, model, connectors, one screen
nanomuse confirm reset                 # end the confirmation for buying and deleting, when every means is lost; then restart
nanomuse version                       # also: nanomuse --version / -V
nanomuse mcp                           # this computer's screen and hands as an MCP server on stdio, for another host
```

`nanomuse usage` says one sentence per model and kind of call. The kinds are `chat`, `call`, `routine`, `feed`, `goal`, `device` (another device asked through the hub), `screen` (the hands) and `background` (titles, reviews and other helpers). The times are medians, the first word is counted from the moment the request goes out, and a provider that says nothing about its cache is named as such. The numbers are in `usage.jsonl` in the data directory, without any text, title or name of a chat, and nothing of it is sent anywhere. A call that got no answer is counted apart with its reason in one word (`network`, `busy`, `key`), beside the second tries and the answers given in place of another model. Calls of other devices that use this server's models are not in it. The app shows the same under [*Models*](models.md#usage).

`nanomuse mcp` is for a host that is not our runtime, DeepSeek Harness for example, and serves `computer_screen` and `computer_act` with the runtime's descriptions; a step the Sentinel would ask about (Enter, a submit, a heavy shortcut, a click on a sensitive word) is refused with the reason until the call carries `confirmed: true`, which the model may set only after the person agreed in the conversation.

`nanomuse doctor` is the first thing to run when something is off, and what to paste into a bug report: which config file is in use (and any key in it nothing reads), where the data lives, which model and endpoint are configured and whether a key is set, whether recall by meaning is on and how many memories are indexed, which web search provider answers and whether it has its key or URL, whether commands run in the sandbox (and why not, if not), the tools the agent has, connector state (mailbox, calendar feeds, address books), and a one-line call to the model with its latency (`--no-model` skips that). It exits non-zero when something needs fixing and says what.
