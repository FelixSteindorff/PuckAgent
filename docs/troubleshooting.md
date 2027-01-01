# Troubleshooting

## When you use Puck

**The app does not find the server.** Enter the address in full, with `http://` or `https://` and the port, such as `http://192.168.1.20:8790`: that is the server address for the apps. The web app has another one, with port 8787. Away from home the VPN has to be on, unless your server has a domain.

**No sign-in code arrives.** Until mail is set up, the code stands in the relay's log: [Sign-in code](../server/README.md#sign-in-code). Only addresses entered on the server can sign in.

**Puck gives no answer.** Open *Settings → Models* and choose *Check* at the provider. The page says whether the key was refused or the server cannot be reached.

**The button for voice messages or calls is missing.** In a browser both need `https`, or the Linux app. Under *Settings → Models* something has to be chosen that recognises speech, and for calls something that reads aloud. Calls also need [their service](self-hosting.md#calls).

**No notifications.** In a browser they need `https`. On the iPhone look under *Settings → Background & notifications*; your server needs [a key from Apple or a wake-up service](../server/README.md#notifications-on-the-iphone).

**A mailbox refuses the password.** Most providers want an app password, made in your account there, not your usual one ([Mail](connecting-services.md#mail)).

## When you run the server

With `server/install.sh`, run the commands below inside the container, for example `sudo docker compose -f server/docker-compose.yml exec app nanomuse doctor`. The log is `sudo docker compose -f server/docker-compose.yml logs app`.

Start with `nanomuse doctor`: it prints the config file in use, the data directory, the model and endpoint (and whether a key is set), the tools and connectors, and makes one call to the model. Most of the problems below show up there first.

**The phone cannot open the URL.** Start with `--host 0.0.0.0` (the default binds to localhost only), make sure both devices are on the same network, and allow the port through the machine's firewall. The URL shown uses the LAN address the server could detect; if it is wrong, use the machine's address from `ip addr` / `ipconfig` with the same `#token=` part (the token rides in the link's fragment, never in a query string; a `?token=` link from before 0.1.31 is refused with a message saying so).

**"web app not built" on start.** You are running from a checkout without the built front-end. `cd web && npm install && npm run build`, or install the package instead.

**"port 8787 on 127.0.0.1 is already in use by Puck 1.0.1" on start.** A Puck is already serving there (an earlier `nanomuse serve`, the daemon, a container), and `serve` stops before touching the data directory. Open that one in the browser, or stop it before starting another; `--port 8790` runs this one beside it. *By another program* means something else holds the port: stop it or choose another port.

**Replies come back in the wrong language.** With `agent.language = "auto"` the model is told the language of your latest message (detected by script). If a model still drifts, set a fixed language in *You → Reply language* or `agent.language = "English"`.

**The beginning of a streamed reply is missing.** Some proxies that inline `<think>…</think>` into the content drop the first tokens after `</think>` on the server side. Non-streaming responses are complete; set `stream = false` under `[llm]`.

**The model never calls tools.** The endpoint probably ignores the `tools` field without an error (an endpoint that *rejects* it is handled by the default `tool_mode = "auto"`). Set `tool_mode = "prompt"`; tools are then described in the system prompt and parsed from `<tool_call>` blocks.

**"does not support tools" in the log, then the agent carries on.** That is `auto` doing its job: Ollama refused function calling for this model, so tools are described in the prompt from then on. Pick a model with a tool template (`qwen3:8b`, `llama3.1:8b`) for better results on long tasks.

**Empty replies, or Ideas that stay on the starter list, with a reasoning model.** DeepSeek's thinking variants and the OpenAI o-series count their reasoning against `max_tokens`; on a hard prompt they can spend the whole budget thinking and return nothing (`finish_reason = "length"`). Puck asks once more with four times the budget when that happens. If it keeps happening, raise `max_tokens` under `[llm]` (16384 is a sensible value for these models).

**429 / rate limits.** Requests retry with exponential back-off (`max_retries`, default 5). Lower `agent.max_steps`, or add `web_fetch` to `always_ask_tools` to slow the loop down.

**A card in the web console, or in a chat on the desktop, never reaches the phone.** That is the rule, not a broken link: a computer pushes to the account's phones only the cards of a scheduled task running on Puck Desktop, since nobody may be at the computer then; a chat somebody is typing in stays where it is, and the Python runtime (`nanomuse serve`) does not push yet. If a desktop task's card does not arrive either, check that the relay is 0.31 or later (`event_push` in its `welcome`), that the phone is signed in to the same account with the app open or its hub notification on, and that the step actually asked — a step covered by *Always in this task* or by a grant under Settings → Permissions produces no card anywhere ([hub.md](hub.md#a-computer-s-own-cards-on-the-phone)).

**An approval card never appears in the terminal.** `nanomuse daemon` and `--auto` run at the level Independent, and with `nanomuse daemon` nobody is there to ask. Use `nanomuse chat` or the app for interactive approvals.

**"Sentinel blocked" for something you wanted.** Check `nanomuse audit -n 20` for the reason: a deny rule, `deny_tools`, or taint (private data read earlier in the conversation plus a new network destination). Add the host to `egress_allowlist` or approve once.

**Email tool returns nothing useful.** With `scrub_secrets = true` one-time codes and reset links are removed before the model reads a mail; that is intentional. Check IMAP settings with `nanomuse config show` and the vault entries with `nanomuse vault list`.

**Playwright fails to install Chromium.** Older distributions are not supported by recent Playwright builds. Use the Docker image or leave `browser.enabled = false`; `web_fetch` covers most reading tasks.

**The former desktop app** (up to 1.1.0) has its own notes in [this page as of 1.1.0](https://github.com/FelixSteindorff/PuckAgent/blob/v1.1.0/docs/troubleshooting.md). The [desktop app](desktop.md) of today shows the server's page: what is wrong there is wrong in a browser too, and its own page names a connection that fails.

**The Android app says "Refused by the relay; sign in again" under Devices.** The relay no longer accepts this phone's key (signed out everywhere, or the account was deleted). Sign out and in again on the Account screen; the hub joins again on its own.

**The chat says the model provider's content check declined the request.** The provider that answers (Puck Server's upstream, or the vendor behind a key of your own: Alibaba Cloud's `DataInspectionFailed`, for one) read something in the conversation it will not process, and said so before any model ran. It is not an outage and nothing retries it by itself: the card offers *Try again* and *New chat*. Different words usually get through; if the refusal comes back, the words it objects to are probably earlier in the conversation, and a new chat is the way on. On the relay's Health page these refusals are counted apart from upstream errors, since they say nothing about the provider's health.

**Reset everything.** Stop the server and delete `~/.nanomuse` (or your `data_dir`). The vault key lives there too, so export secrets first if you need them.
