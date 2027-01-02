# Configuration

Puck reads one TOML file. `nanomuse config init` writes a commented copy of [`config/config.example.toml`](../config/config.example.toml) to `config/config.toml`; `nanomuse config show` prints the effective settings with secrets masked.

Search order:

1. `--config PATH` / `NANOMUSE_CONFIG`
2. `./config/config.toml`
3. `~/.nanomuse/config.toml`

Any string value may contain `${VAR}` or `${VAR:-default}`; it is replaced with the environment variable when the file is loaded, so API keys never need to be written down. `api_key`, `address` and `password` may also be `{{vault:NAME}}`: the value is read from the encrypted vault when the client is built, never shown to the model.

Three layers, later ones win: the file, then environment overrides, then whatever was changed in the app's *Connections* screen (`<data_dir>/app-settings.json`: model, email servers, browser switch, MCP servers added from the phone). That last file only ever refers to secrets as `{{vault:NAME}}`.

A key the runtime has no setting for (a misspelt `modle`, a key from another version) is ignored and the default applies; the loader says so in the log with the key's path (`llm.modle`), and `nanomuse doctor` lists such keys as a problem. Free-form tables (`[llm.extra_headers]`, an MCP server's `env` and `headers`) and the `[channels.<name>]` tables of [channels.md](channels.md) take any key.

Calendar drafts with the same day and title receive numbered filenames such as `calendar/<date>-<title>-2.ics`; earlier drafts stay intact.

On Windows, private runtime files such as saved configuration, credentials and calendar
caches receive access permissions for the current process user's SID, avoiding ambiguous
account names. If the process token cannot be read, Puck uses `USERDOMAIN\USERNAME`,
or `USERNAME` when no domain is available. POSIX systems continue to use mode `0600`.

## Environment overrides

These win over the file. They cover the settings people change most often and what Docker needs.

| Variable | Setting |
|---|---|
| `NANOMUSE_LLM_PROVIDER`, `NANOMUSE_LLM_MODEL`, `NANOMUSE_LLM_BASE_URL`, `NANOMUSE_LLM_API_KEY`, `NANOMUSE_LLM_TOOL_MODE`, `NANOMUSE_LLM_VISION`, `NANOMUSE_LLM_IMAGE_MODEL`, `NANOMUSE_LLM_VIDEO_MODEL`, `NANOMUSE_LLM_VIDEO_BASE_URL` | `[llm]` (`video_base_url`: the asynchronous video API on another host than the chat model's; a relaying host such as the showcase gateway names itself here) |
| `DEEPSEEK_API_KEY`, `OPENAI_API_KEY` | used as `llm.api_key` when it is empty: DeepSeek's for a `*.deepseek.com` `base_url`, OpenAI's for every other host (OpenAI itself, OpenRouter, a gateway, vLLM) |
| `NANOMUSE_DATA_DIR` | `data_dir` (default `~/.nanomuse`) |
| `NANOMUSE_WORKSPACE` | `agent.workspace` (default: `./workspace` when the current directory has one, else `<data_dir>/workspace`) |
| `NANOMUSE_SENTINEL_MODE` | `sentinel.mode` |
| `NANOMUSE_SEARCH_PROVIDER`, `NANOMUSE_SEARCH_API_KEY`, `NANOMUSE_SEARCH_BASE_URL` | `[connectors.search]` |
| `NANOMUSE_SERVER_HOST`, `NANOMUSE_SERVER_PORT`, `NANOMUSE_SERVER_TOKEN` | `[server]` |
| `NANOMUSE_BROWSER_ENABLED=1` | `browser.enabled = true` (only ever turns it on; the browser Docker image sets it; the phone sets it through `NANOMUSE_DEVICE`) |
| `NANOMUSE_BROWSER_BACKEND` | `browser.backend`: `auto`, `playwright` or `device` |
| `NANOMUSE_BROWSER_HEADLESS` | `browser.headless`: `1` or `0`; the Docker image sets `0`, a window on a virtual screen ([browser.md](browser.md#headless-or-with-a-window)) |
| `NANOMUSE_GUI_ENABLED=1`, `NANOMUSE_GUI_PROVIDER`, `NANOMUSE_GUI_MODEL`, `NANOMUSE_GUI_BASE_URL`, `NANOMUSE_GUI_API_KEY` | `[gui]`: operating the phone, and the model that does it |
| `NANOMUSE_IMAGE_PROVIDER`, `NANOMUSE_IMAGE_MODEL`, `NANOMUSE_IMAGE_BASE_URL`, `NANOMUSE_IMAGE_API_KEY`; the same with `VIDEO` | the [`[image]` and `[video]` slots](#image-and-video): where pictures and clips come from |
| `NANOMUSE_LISTEN_MODEL`, `NANOMUSE_LISTEN_BASE_URL`, `NANOMUSE_LISTEN_API_KEY`; the same with `SPEAK` | the [`[listen]` and `[speak]` slots](#listen-and-speak): recognising speech and reading aloud |
| `NANOMUSE_VAULT_KEY` | Fernet key for the vault (default: `<data_dir>/vault.key`) |
| `NANOMUSE_CLOUD_BASE_URL`, `NANOMUSE_CLOUD_REQUIRED`, `NANOMUSE_CLOUD_SYNC` | `[cloud]`: the relay a hosted runtime signs in against, whether a Puck Server account is required, and the default for *Sync conversations between my devices* (`sync`, on unless set to `0`; the person's switch in *Settings → Data controls*, once touched, is what counts; [every-device.md](every-device.md#the-same-conversations-everywhere)) ([cloud.md](cloud.md); the relay's own variables are in [cloud/README.md](../cloud/README.md)) |
| `NANOMUSE_HUB_NAME` | `hub.name`, what this device is called on the other devices |
| `NANOMUSE_CLOUD_KEY`, `NANOMUSE_CLOUD_HINT`, `NANOMUSE_CLOUD_CHANNEL`, `NANOMUSE_ONBOARDED` | a hosted runtime (Puck Web) starts signed in: the gateway that made the container hands over the account key (it goes into the vault like one typed in), the masked identifier and channel for the account page, and whether the first run is already done; nothing happens when the vault already holds a key |
| `NANOMUSE_RUN_AS`, `NANOMUSE_COMMANDS_AS` | in a container that starts as root: the user Puck runs as (`muse`), and the one the agent's commands run as (`agent` when not set; empty: Puck's own), see [sentinel.md](sentinel.md#commands-of-their-own-user) |
| `NANOMUSE_IN_CONTAINER=1` | says the runtime is inside a container (the image sets it; `/.dockerenv` is read too), so `sandbox.mode = auto` treats the container as the box instead of reporting bubblewrap missing |
| `NANOMUSE_CODING_HOME` | where the coding CLIs' own homes (`~/.codex`, `~/.claude`, …) are looked for, default the user's home ([coding-agents.md](coding-agents.md)) |
| `NANOMUSE_LOG_LEVEL` | `log_level` |

For the root Docker compose file, `NANOMUSE_RUNTIME_PORT` selects the web app's published host port (default 8787). It is a compose variable, not a runtime setting or a replacement for `NANOMUSE_SERVER_PORT`; see [deployment.md](deployment.md#docker).

## `[llm]`

```toml
[llm]
provider      = "openai"           # "openai" = Chat Completions, "openai_responses" = Responses API;
                                   # "chatgpt" = a ChatGPT plan (below); or a catalogue id such as "bailian"
model         = "deepseek-flash"
base_url      = "https://api.deepseek.com"
api_key       = "${DEEPSEEK_API_KEY}"
max_tokens    = 4096
temperature   = 0.3
timeout       = 180                # seconds per request
max_retries   = 5                  # exponential back-off on 429 / 5xx / timeouts
stream        = true
tool_mode     = "auto"             # "auto" | "native" | "prompt"; see below
vision        = "auto"             # pictures attached in chat go to the model: "auto" | "on" | "off"
pass_reasoning = false             # send reasoning_content back with assistant turns (some DeepSeek endpoints)
extra_headers = {}                 # e.g. { "X-End-User-Id" = "nanomuse" }
extra_body    = {}                 # e.g. { "thinking" = { "type" = "enabled" } }
proxy         = ""                 # an HTTP(S) or SOCKS proxy for this slot only, e.g. "http://127.0.0.1:7890"
image_model   = ""                 # the older way to name the avatar studio's picture model on this host; see [image] below
video_model   = ""                 # the same for clips
video_base_url = ""                # the asynchronous video API when it is not on this host (a relaying gateway)
```

`proxy` sends this slot's requests (and, for a `chatgpt` slot, the sign-in's token refresh) through that proxy and ignores the environment's `HTTPS_PROXY` for them; empty, the environment decides. It never applies to Puck Server or the hub. (The phones have the same switch under *Settings → Network*; [own-key.md](own-key.md#when-the-provider-cannot-be-reached).)

Provider recipes:

For Chat Completions and Responses requests to `api.openai.com`, the Python runtime sends a stable `prompt_cache_key` per conversation, or per client instance for calls outside a conversation. An explicit `extra_body.prompt_cache_key` takes precedence. With `[server] share_url` set, calls go through the runtime's own `/models/v1`; it hands an opaque key of the conversation on to `api.openai.com` and to the ChatGPT sign-in. A chat that comes from a device without a key, through Puck Server, gets one from the account and its first message. Other API hosts receive no automatically generated cache key. For `openai_responses` at `api.openai.com` and for the ChatGPT sign-in, the system text is sent as the first item of the conversation, a `developer` message, and not as `instructions`; every other host gets `instructions` as before. This groups related requests for [OpenAI prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching); cache hits and savings depend on the model, matching prompt prefixes and the provider's cache state.

| Provider | `model` | `base_url` | Notes |
|---|---|---|---|
| DeepSeek | `deepseek-flash` | `https://api.deepseek.com` | default |
| Kimi (Moonshot) | `kimi-k3` | `https://api.moonshot.cn/v1` | |
| 阿里云百炼 (Alibaba Cloud Bailian) | `deepseek-v4.1-flash` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | mainland China; the hands model `qwen3.8-27b` is on the same endpoint |
| GLM (智谱) | `glm-5.3` | `https://open.bigmodel.cn/api/paas/v4` | |
| 豆包 (火山方舟) | your endpoint id | `https://ark.cn-beijing.volces.com/api/v3` | models are versioned deployments; the app lists yours |
| MiniMax | `MiniMax-M3` | `https://api.minimaxi.com/v1` | |
| OpenAI | `gpt-5.4-mini` | `https://api.openai.com/v1` | `provider = "openai_responses"` also works |
| OpenRouter | `deepseek/deepseek-v4.1-flash` | `https://openrouter.ai/api/v1` | outside mainland China; the hands model `qwen/qwen3.8-27b` is on the same endpoint |
| Ollama | `qwen3:8b` | `http://localhost:11434/v1` | `api_key = "ollama"`; see [Local models](#local-models) |
| vLLM / LM Studio | your served name | `http://localhost:8000/v1` | set `tool_mode = "prompt"` if the server ignores `tools` |
| Company gateway | as required | as required | use `extra_headers` / `extra_body`; pick the provider by the API shape the gateway speaks |

The same presets are offered in the web console (the page [*Models*](models.md), and on first run), each with a link to where its key comes from; the exact hostnames live in `PROVIDERS` in `nanomuse/server/connections.py`. A `base_url` saved from the app that has no path gains `/v1` (`http://host:8000` → `http://host:8000/v1`); the presets' own hosts are kept as they are. Ollama and custom endpoints may have no key. Custom endpoints added from the web console are a list (`endpoints` in `app-settings.json`, each `{id, label, base_url, api_key, models}` with the key in the vault as `ENDPOINT_<ID>_API_KEY`); a slot set on one of them carries its address and that vault reference, so this file never needs to know about the list ([web.md](web.md#where-it-shows)). A `[llm]` chat model set here on an unlisted host stays as it is; only one set from the app is moved into the list.

`provider` may also be an id from the provider catalogue, [`nanomuse/llm/providers.json`](../nanomuse/llm/providers.json) (`bailian`, `deepseek`, `moonshot`, `zhipu`, `openrouter`, `openai`, `gemini`, …), in which case `base_url` and, when empty, `model` fill in from the catalogue and only `api_key` is yours. The catalogue also says what each provider's key covers (chat, the hands, pictures, clips); `GET /api/providers` on the server reports which slots use which provider and what that leaves uncovered, and the app shows one sentence for a feature nothing covers ([own-key.md](own-key.md)).

### A ChatGPT plan instead of a key

```toml
[llm]
provider = "chatgpt"     # the sign-in from `nanomuse chatgpt login`; no base_url, no api_key
model    = ""            # empty → gpt-5.6-sol (also gpt-6.1-sol, gpt-6-sol, gpt-6-luna, gpt-6-astra, gpt-5.4, gpt-5.4-mini)
```

A person with a ChatGPT plan (Plus, Pro, Team) can let Puck use it for chat and for the hands, the way OpenAI's own Codex CLI does: `nanomuse chatgpt login` opens OpenAI's sign-in page in the browser (PKCE, the same client id, scopes and redirect as Codex), waits for the callback on port 1455 of the machine the runtime runs on, and stores the tokens in `<data_dir>/chatgpt.json` (mode 0600), refreshed before they expire. `nanomuse chatgpt status` says who is signed in and until when (never the tokens); `nanomuse chatgpt logout` deletes the store. The same three steps are on the web console's *Connections* screen (*Or sign in with a ChatGPT plan*), which calls `POST /api/chatgpt/login`, `GET /api/chatgpt/status` and `POST /api/chatgpt/logout` on the runtime ([web.md](web.md)). After a sign-in nothing switches by itself: set `provider = "chatgpt"` here, pick *Use it for the chat* on the web, or `PUT /api/connections/llm {"provider": "chatgpt"}`. `[gui] provider = "chatgpt"` works the same way for the hands.

What it covers: chat and vision (the hands read screenshots). The Codex backend has no image or video endpoints, so pictures and clips still want a key: an `[image]` or `[video]` slot below, or a chat provider whose host draws. `base_url` and `api_key` in a `chatgpt` slot are ignored, with a warning in the log.

**The honest line**, printed on every login: *OpenAI's terms cover using a ChatGPT plan inside OpenAI's own Codex; other apps have had this access cut off before (OpenCode, January 2026). If it stops working, an API key does.*

**The callback has to reach the runtime.** OpenAI sends the browser back to `http://localhost:1455/auth/callback`, so the browser must be on the machine the runtime runs on (or forward that port to it). When it is not (a runtime on a server, the console open on a laptop), the sign-in page still works; the browser then lands on an address that does not answer. Copy that whole address (`http://localhost:1455/auth/callback?code=…&state=…`) out of the address bar and give it to the runtime: the CLI asks for it when the port is busy or nothing arrives in time; with `--json` it reads one line from stdin; the web console's card has a box for it; the server takes `POST /api/chatgpt/callback {"url": "<the address>"}` while a login started from `/api/chatgpt/login` is waiting. A `state` that is not the pending login's is refused (400 `state_mismatch`) and nothing is exchanged. `nanomuse chatgpt proxy` serves the sign-in as a loopback OpenAI-compatible endpoint (`GET /v1/models`, `POST /v1/chat/completions`, `GET /v1/usage`, a local bearer token) for other programs on the same machine; `--proxy` (or `[llm] proxy`) sends its upstream calls through a proxy.

On desktop, completing browser authorization saves the sign-in; the ChatGPT models appear after the local proxy starts. `nanomuse chatgpt proxy --json` reports a `ready` event containing its model list, which the desktop uses to register the provider. The list comes from OpenAI when available, with the built-in list as a fallback.

**What is left of the plan.** OpenAI counts a plan's use in two windows (a few hours and a week) and says so in the response headers of every Codex call (`x-codex-primary-used-percent`, `…-window-minutes`, `…-reset-after-seconds`, the same for `secondary`) and on `GET https://chatgpt.com/backend-api/wham/usage`, the endpoint Codex CLI's `/status` reads. `nanomuse chatgpt usage` prints both windows (`--json` for the raw `{label, plan, limits}`), the runtime serves them at `GET /api/chatgpt/usage` for the console, and the loopback proxy at `GET /v1/usage`; the runtime also keeps the headers of the last call (`CodexClient.limits`). Nothing is cached longer than a minute.

**When it fails.** A Codex call that cannot get through is one of a few sentences, never the socket's text: *chatgpt.com cannot be reached from this network* (DNS, connect, TLS, a timeout, or an HTML page where JSON was due: an interception page), *OpenAI does not serve this region* (HTTP 403 `unsupported_country_region_territory`), *The ChatGPT sign-in is no longer valid. Sign in again* (401), *The ChatGPT plan has nothing left for now* (a 429 that names a usage limit, with OpenAI's own words and `Retry-After` after it) and *Too many requests at once* (any other 429). The loopback proxy returns them with a machine code in `error.code` (`unreachable`, `region_blocked`, `not_signed_in`, `quota`, `rate_limited`, `upstream`) so a client can act on them; the phones show the same sentences as a card ([own-key.md](own-key.md#when-the-provider-cannot-be-reached)).

### Tool calling modes

| `tool_mode` | What happens |
|---|---|
| `auto` (default) | The API's function calling. If the endpoint *rejects* the `tools` field (Ollama for a model without a tool template ("does not support tools"), vLLM started without a tool parser), Puck logs one warning and describes the tools in the prompt for the rest of the run. |
| `native` | Always the function-calling API; a rejection is an error. |
| `prompt` | Tools are described in the system prompt and calls are parsed from `<tool_call>` blocks. The only mode that works with endpoints that silently *ignore* `tools` (no error, the model just never calls anything); some "agent app" gateways do this. |

In `prompt` mode, and in `auto` after it falls back, earlier tool calls and results are sent as plain text. This includes requests that offer no tools, such as the summary at `max_steps`.

### Pictures

Pictures the user attaches in chat are sent to the model as image content (Chat Completions `image_url` parts, Responses `input_image`), scaled to 1568 px on the long side first. `vision = "auto"` (the default) sends them and, when the endpoint refuses a request with images (DeepSeek, Ollama for a model without vision: "model does not support multimodal requests"), sends the same request with the text only, drops pictures for the rest of the run, and the app tells the user once; the message the model gets then says which pictures it cannot see, so it does not describe what it never saw. `on` sends them always and a refusal is an error. `off` never sends them: the model gets the file names, and text files, PDFs and spreadsheets it reads with `files` either way. Vision models that work here: GPT-4o and later, Claude through an OpenAI-compatible gateway, Gemini, Qwen-VL, `qwen3.8-*`, `gemma3` and `llava` on Ollama. Some ids are known in advance, so no request is wasted: DeepSeek models are text-only unless the id contains `v4.1`, `vision` or `ocr`; `qwen*-vl` and `qwen3.8-*` see.

### Local models

Ollama serves an OpenAI-compatible API at `http://localhost:11434/v1`; models with a tool template (Qwen 3, Llama 3.1+, Mistral, DeepSeek-R1 distills) call tools natively, the rest work through `auto`'s prompt fallback. [`scripts/provider_check.py`](../scripts/provider_check.py) runs five everyday tasks (chat, a calculation through `python_execute`, writing a file, remembering a preference, a multi-step job) against any model; results on an RTX 4070 (12 GB), Ollama 0.34:

| Model | Tool calling | provider_check | Notes |
|---|---|---|---|
| `qwen3:8b` | native (also 5/5 with `tool_mode = "prompt"`) | 5/5 | the default preset; 7–20 s per task |
| `llama3.2:3b` | native | 5/5 | often writes the call as a bare JSON object in the text and double-escapes newlines in file content; both are repaired (see below) |
| `gemma3:4b` | prompt, via the `auto` fallback | 5/5 | Ollama rejects `tools` for it; emits ```` ```tool_call ```` fences, which the prompt parser accepts |
| DeepSeek V4.1 Flash (hosted) | native | 5/5 | 1–4 s per task |

Small models bend the protocol in predictable ways, and Puck meets them halfway rather than failing the task: a reply that is a bare or fenced JSON object naming one of the tools (with an arguments object) counts as a tool call in every mode; JSON strings may contain real newlines; `files.write` turns a one-line text with two or more spelled-out `\n` into lines (code, which has real newlines, is never touched). A quoted JSON object with other keys stays text.

Set `max_tokens` to what the model can produce in one turn (4096 is fine for these) and keep `agent.max_context_messages` modest: a local 8B model with an 8k context window fills up fast once tool results start coming back.

Models that emit `<think>…</think>` inside the content are handled: the reasoning is separated and shown only with `agent.show_thinking = true`. With that switch on, reasoning a provider streams (`reasoning_content` on a Chat Completions chunk, the reasoning deltas of the Responses API) is shown while the model thinks, in the console under a dim `⌗` line and in the web console's bubble, and folds into *Show thinking* once the answer begins; only the finished reasoning is kept with the reply.

## `[image]` and `[video]`

Where the avatar studio's pictures and the avatar's clips come from when it is not the chat model's host. Both slots empty (the default) follow one order (the Models contract, 0.1.41): the chat provider's own media model when it has one (any catalogue provider with `image` / `video`, using its corresponding default; `[llm] image_model` / `video_model` still name another), then a signed-in relay only when its live menu explicitly offers that media kind, then the first provider of your own that does. Version 1.0.10 uses the [Cloud web tools](cloud.md) for hosted pictures and character video. A self-hosted relay can enable its own media proxy. Set a slot to draw somewhere else, or to draw at all when the chat model is DeepSeek, a ChatGPT plan or a local model:

```toml
[image]
provider = "zhipu"                    # a catalogue id: bailian | zhipu | siliconflow | volcengine | openai | gemini | openrouter | xai
model    = ""                         # empty → the catalogue's default for that provider
api_key  = "{{vault:IMAGE_API_KEY}}"  # empty → the chat model's key when the host is the same
```

```toml
[video]
provider = "bailian"                  # clips speak Bailian's video API this round; the other vendors' video models are behind task APIs not wired yet
model    = ""                         # empty → the catalogue's default (wan2.2-i2v-flash)
api_key  = "{{vault:VIDEO_API_KEY}}"
```

`base_url` may be given instead of `provider` for a host the catalogue does not list; `api_key` goes to that host (a `[video]` host of its own gets the `[video]` key, not the picture host's). A capability nothing configured covers is unavailable with one sentence that names who could (*Pictures need a provider with image models: Alibaba Cloud Bailian, Zhipu GLM, SiliconFlow or Volcengine Ark (how: docs/own-key.md)* on the mainland, OpenRouter, OpenAI, Google Gemini or xAI Grok elsewhere, in English or Chinese after `[agent] language`), in the avatar studio, under *Making pictures* and *Making clips* in Connections, and in `GET /api/providers`. The sentences and the capabilities come from the catalogue, so they change when it does.

The app layer sets the same slots: `PUT /api/connections/image` and `PUT /api/connections/video` take `provider` (a catalogue id, or `openai` / `openai_responses` with a `base_url`), `model` (empty: the catalogue's default), `base_url` and `api_key` (into the vault as `IMAGE_API_KEY` / `VIDEO_API_KEY`, or a `{{vault:NAME}}` reference kept as written; `""` removes it), write the `image` / `video` objects of `app-settings.json` with the same four keys, layered over this file like the rest, and answer the slot as set plus what it resolves to (`effective_provider`, `effective_model`, `effective_source`: `app`, `config`, `chat` or `cloud`); `GET /api/connections/image` and `/video` answer the same, and `GET /api/connections` carries both. All four empty clears the slot. A provider the catalogue lists without the capability is refused with 400 and the one sentence (`DeepSeek has no image models; Pictures need …`), as is the ChatGPT sign-in; a local server or a host the catalogue does not know passes, since it has what you installed. The web console's *Making pictures* and *Making clips* rows are these routes ([web.md](web.md)).

## `[listen]` and `[speak]`

What recognises speech and what reads aloud; both are off without a model. They are chosen on the page [Models](models.md#speech), and the file takes them too:

```toml
[listen]
model    = "whisper-small"                # any service with /v1/audio/transcriptions
base_url = "http://127.0.0.1:8000/v1"
api_key  = ""                             # or "{{vault:NAME}}"

[speak]
model    = "piper"                        # any service with /v1/audio/speech that answers with WAV
base_url = "http://127.0.0.1:8000/v1"
voice    = ""                             # empty: the service's own choice
speed    = 1.0
```

## `[agent]`

```toml
[agent]
name                 = "Puck"      # what the agent calls itself (the app's profile overrides this)
max_steps            = 30              # tool calls per turn before it must wrap up
# workspace          = "./workspace"   # the only directory the files tool can touch; default ./workspace if present here, else <data_dir>/workspace
extra_roots          = []              # directories outside the workspace the files tool may read and write, e.g. ["~/Documents/notes"]; writable inside the sandbox too
language             = "auto"          # or a fixed language: "English", "中文", ...
max_context_messages = 80
max_context_images   = 4               # screenshots kept in the request: the newest N; 0 keeps all
show_thinking        = false
user_profile         = ""              # free text injected into the system prompt
instructions         = ""              # extra rules appended to the system prompt
```

On Windows, the runtime's `files` tool and hub file actions reject reserved device names
(including `NUL.txt`) and path components ending in a dot or space. Choose another name
instead of relying on Windows to rename it. Other platforms retain their own filename rules.

With `language = "auto"` the system prompt names the reply language and tells the model to answer in it: the language of the client's screens when the client sends one with the message (the web console does, as `language` on `POST /api/threads/{id}/send`; a `task` over the hub may), else the language of the latest user message, detected by script and named in the note that goes along with it. A generic "reply in the user's language" instruction turned out to be unreliable with some models; naming it works. A fixed `language` wins over both.

`max_context_images` is for the hands. A run on a screen appends a screenshot per step and the whole conversation goes up again on every step, so a dozen full-size pictures had passed the relay's body limit (413 `too_large`, 0.1.37). Only the newest four travel now, each downscaled to at most two megapixels; the older ones are replaced by a one-line note so the model still knows a screenshot was there.

`max_context_messages` is the most of the history that goes along with a request. Up to it nothing is left out. Beyond it the beginning moves on by a quarter, from 80 messages to about 60, and stays there until 80 are full again, so that a provider can keep using what it has read. It begins with a message of the person's if one is near; otherwise, as in a long turn, with a complete tool exchange, which can take the count a little over the limit. `max_context_tokens` takes precedence when it is set: tool results are shortened first, then the beginning moves on in large steps as well. The person's requests for the current turn and the one before it stay in view even when they fall outside the window, so a long turn does not forget what it was asked and "carry on" after one still means something, and the wrap-up at `max_steps` still sees the turn's work. Stored conversation history is unchanged. Long tool results of earlier turns go along shortened, with their beginning and their end; those of the last two turns are whole. Where that ends moves only together with the steps of the beginning, every quarter of `max_context_messages`. The whole result stays in the chat, and Puck can read it there again when it needs what was left out.

<a id="long-chats"></a>*Long chats on your server.* There the beginning is not simply left out. When what goes along of a chat passes about 40,000 tokens, 500 for each of `max_context_messages`, or three quarters of what the model takes beside its instructions if that is less, the chat's own model writes down for Puck what matters from the older half: what you want and decided, what was found out, what is still open. That happens in the background, nobody waits for it, and the newer half goes along word for word. The next time it goes on from what it wrote before. Until it is there, or when the model does not answer, up to half as much again goes along, and then the beginning moves on as described above. On a call only the newest `max_context_messages` go along, with what was written down.

What was written down is kept with its chat and is not shown in it. Every message stays in the chat, and Puck can look each one up. No search finds it, no other chat and no other device gets it, and it goes when the chat is cleared. A chat in which private data was read stays marked as such. What is to stay in its conversation is kept from routines there too, and when that part is over, what was written down with it is deleted. A message you change, or an answer you ask for anew on a phone, goes from your server as well: its words leave what the model reads, and whatever was written down after it is deleted and written anew when needed. What Puck did for it, its tool calls and their results, stays known.

You do not have to tell Puck how much a small model takes. When a model refuses a request because it is too long, and says how many tokens it takes, as llama.cpp, vLLM and oMLX do, Puck asks it again at once with a shorter history: old tool results are cut first, then the beginning moves on. This holds for the rest of the run. No other model is asked for it, and a model at home stays the one that answers. Only when the instructions, the tools and your request alone are more than the model takes does the [stand-in](models.md) answer, where there is one that may. Otherwise the chat says that this is too long for this model.

At `max_steps`, the agent asks for a summary without tools. It saves the prompt and reply together only after the request succeeds. If you stop the summary or the request fails, the next turn still has the completed work without the instruction to stop using tools. The agent ignores any tool calls in the summary. If the model runs out of output tokens before it writes anything, it is asked once more with a larger output limit, within the task budget. A reply without text is saved as "(step limit reached)". The summary's usage is kept with the message and in the audit log, where the entry is marked `wrap_up`.

## `[sync]`

```toml
[sync]
side_chats = true   # Set to false to sync only the main chat.
```

The account-wide sync switch is in *Data controls → Sync*. With sync on, this device includes side chats by default. A choice saved in *Also sync side chats* takes precedence over this file and is kept in `sync.json`. [every-device.md](every-device.md#the-same-conversations-everywhere) has the whole picture.

## `[feed]`

```toml
[feed]
round_tokens = 100000   # input tokens one look for new finds may use; 0: no limit
```

Counted is what the provider reports as input, the cached part included. Each step sends everything read so far again, so the number grows faster than the text. A round that has reached the limit may only write what it has, in two more steps at most; these and the step that crosses the limit come on top. [app.md](app.md#feed-discovery) says what a round does.

## `[cloud]` and `[hub]`

```toml
[cloud]
base_url = "https://puck-server.invalid"   # a relay you run yourself goes here
required = true
sync = true
models = true        # the account's models as a source; the console's "Use Puck Server models"

[hub]
enabled = true
remote_control = true
name = ""            # empty: the host name
```

`[server] voice_url` (`NANOMUSE_VOICE_URL`) is where the [service for calls](self-hosting.md#calls) answers inside your own network, such as `http://voice:8791`. Empty (the default): no calls, and no app shows the button.

`[server] share_url` (`NANOMUSE_SHARE_URL`) is the address your other devices reach this runtime at, for example `http://192.168.1.20:8787`. With it, a ChatGPT sign-in made on the runtime appears on them as the provider *ChatGPT (subscription)*. The runtime alone holds and refreshes the sign-in; the devices get a key that opens `/chatgpt/v1` and nothing else. Empty (the default) keeps the sign-in on the runtime.

The same setting opens `/models/v1`, an OpenAI-compatible address with two models: `chat`, the chat model chosen in the app, and `background`, the one for goals, routines and the Feed; both are chosen on the page [*Models*](models.md). When the chosen model does not answer, the one under `[llm]` in the config file does. Give a self-hosted relay this address as `UPSTREAM_BASE` and the vault's `MODEL_GATEWAY_KEY` as `UPSTREAM_KEY`, with `chat` as a menu model's `upstream`, and every device on the account's model follows the choice.

`[cloud]` is the relay this runtime signs in to ([cloud.md](cloud.md)): `base_url` is its public address (your own relay's, after [self-hosting.md](self-hosting.md)); `required = false` lets the first run finish without an account, for a runtime that uses no relay at all; `sync` is the default of the account-wide *Data controls → Sync* switch, and the person's choice, once made, is what counts; `models = false` (the console's *Use Puck Server models* switch, kept in app-settings) takes every model advertised by that relay out of the automatic order and the providers' listing while sign-in stays, so nothing spends the allowance but an explicit *Use Puck Server this time*. The public relay offers distinct chat, GUI, picture and clip models. A self-hosted relay may advertise different capabilities. The account key itself is `NANOMUSE_CLOUD_KEY` in the vault.

`[hub]` is this computer as one of the account's devices ([hub.md](hub.md)): `enabled` joins the hub whenever the account is signed in; `remote_control = false` answers other devices with `info` and nothing else; `name` is what the other devices call this one (empty: the host name). `device_id` is per installation and written by the app.

## `[sentinel]`

```toml
[sentinel]
mode               = "ask"           # strict: Cautious | ask: Balanced | auto: Independent
always_ask_tools   = []              # sending, buying, deleting for good ask anyway
always_allow_tools = []
deny_tools         = []
taint_tracking     = true
egress_allowlist   = ["duckduckgo.com", "*.duckduckgo.com", "wikipedia.org", "*.wikipedia.org",
                      "github.com", "*.github.com", "*.githubusercontent.com", "pypi.org", "*.pypi.org"]
audit_file         = ""              # default <data_dir>/audit.jsonl

[[sentinel.rules]]                   # first match wins; values are glob patterns matched against str(arg)
tool   = "shell"
match  = { command = "*rm -rf*" }
action = "deny"                      # allow | ask | deny
reason = "recursive deletes are not allowed"
```

How the pieces combine is described in [sentinel.md](sentinel.md).

## `[sandbox]`

```toml
[sandbox]
mode = "auto"                        # auto | bwrap | off
```

On Linux with [bubblewrap](https://github.com/containers/bubblewrap) installed (`apt install bubblewrap`, `dnf install bubblewrap`), every `shell` and `python_execute` call runs in its own namespace: the workspace and `agent.extra_roots` are the only writable places, your home directory is not there, `/tmp` is private, and there is no network unless the call was assessed as needing it. `auto` uses it when it works here and says so in the log when it does not; `bwrap` insists (`nanomuse doctor` fails otherwise); `off` runs commands unboxed, with the scrubbed environment only. `share_read_only` lists directories the box may read (a CLI you want the agent to use: `["~/.nvm"]` for node and lark-cli), `share` those a tool must also write (its login: `["~/.lark-cli", "~/.local/share/lark-cli"]`); a shared directory under your home is visible at the same place under the box's home too, so a tool that looks in `$HOME` finds it. Details and what changes for the Sentinel in [sentinel.md → The sandbox](sentinel.md#the-sandbox).

## `[network]`

```toml
[network]
guard_commands = true                # keep commands out of the home network; not set: they reach it
commands_may_reach = ["192.168.1.20:8123", "192.168.1.0/28", "[fd00::5]:443"]
```

Works in the container of `server/docker-compose.yml` only, and is read when it starts. With `guard_commands` the agent's commands, coding CLIs and connector programs reach the internet, but no private address, not the container's networks and not the machine it runs on. IPv6 is closed as a whole. `commands_may_reach` releases single addresses or networks, for all ports or for one or a range (`:8000-8100`), over TCP and UDP. Names are not taken, because what a name leads to can change: `nanomuse doctor` and *Settings → Safety* list such entries. The machine's own public address is found by `server/install.sh` and stands in `app.env` as `NANOMUSE_HOST_ADDRESSES`. What it covers and what it does not: [sentinel.md](sentinel.md#commands-and-the-home-network).

## `[memory]`

```toml
[memory]
enabled            = true
max_inject         = 20        # memories that go along with a message
embeddings         = "auto"    # recall by meaning: auto | on | off
embedding_model    = ""        # empty → the endpoint's default (see below)
embedding_base_url = ""        # empty → the model's endpoint and key; none when the model is a sign-in
embedding_api_key  = ""        # the key for embedding_base_url, "{{vault:EMBEDDINGS_API_KEY}}" from the app
```

Recall is by keyword (rare words weigh more, Chinese is matched by character pairs) and, with an embedding endpoint, by meaning too: every memory is embedded once (the vector is kept in `memory.db` next to a hash of the text, so a changed line is embedded again and a switch back to a model is free), the message is embedded per turn, and the memories closest in meaning are fused with the keyword ranking, so "写邮件给房东" recalls "the landlord is Bob Li" though they share no word. Any OpenAI-compatible `/embeddings` works: OpenAI (`text-embedding-3-small` is the default there and on most gateways), [Ollama](https://ollama.com) with an embedding model pulled (`ollama pull qwen3-embedding:0.6b`, the default on `:11434`, small, reads Chinese and English), OpenRouter (`openai/text-embedding-3-small`). DeepSeek has none, so with it point `embedding_base_url` somewhere that has (Ollama next to DeepSeek is the usual pairing) or leave recall by keyword.

Editing the text of a memory or forgetting it removes its old vectors for all models. Searches in progress skip the old text. The next recall by meaning builds a new vector for an edited or restored memory. Approval notes stay out of this index.

`auto` tries the endpoint once per start and falls back to keyword recall when the call fails, saying why in the log: one failed call, not one per turn; an endpoint that was unreachable is tried again after five minutes. `on` insists: recall still falls back, but the failure is a warning and `nanomuse doctor` fails on it. `off` never embeds. A key and an address go together: without `embedding_base_url` the model's address gets the model's key; with one, that server gets `embedding_api_key`, and the model's key only when it is the model's own server. A key in this file without an address is for the server of this file's `[llm]`. When the chat model is a sign-in (`chatgpt`, `gemini_oauth`), nothing is asked and recall stays by keyword until an address is set. The same holds for `[gui]`, `[image]` and `[video]`: a key is never sent to a server it was not given for. Set from the app, `embedding_api_key` is a `{{vault:EMBEDDINGS_API_KEY}}` reference. The gateway headers in `llm.extra_headers` go to the model's endpoint only, not to another one named here. *Connections → Recall by meaning* in the app sets all of this and tests it; `nanomuse memory recall "…"` shows what would be recalled, with each memory's closeness.

## `[skills]`

```toml
[skills]
enabled  = true
dir      = ""                        # your skills; empty → <data_dir>/skills
disabled = ["inbox-triage"]          # built-in ones to leave out of the model's list
on       = ["train-tickets"]         # built-in ones that are off until you want them
```

A skill is a folder with a `SKILL.md` (YAML front matter with `name` and `description`, then the steps in Markdown) in the [Agent Skills](https://agentskills.io) format, so skills written for other agents work here. Puck reads one more key, `channel`: which rung of the [ladder](gui.md#the-ladder) the skill works on: `api` (an MCP server or connector), `cli`, `web` (a fetch), `browser`, `gui` (the phone's screen; `app-only` is accepted) or `mixed`. A `gui` skill is marked *on the phone's screen* in the agent's index, so it knows the job needs the phone before it starts; `metadata.channel` works too for skills that must stay strictly in the shared format. Twelve are built in (`skill-creator`, `weekly-review`, `trip-plan`, `inbox-triage`, `compare-options`, `meeting-prep`; `phone-messages` for the phone's screen; five for Chinese services that need no screen, off until you switch them on: `feishu` through lark-cli, `tencent-meeting` through tmeet, `amap` through the 高德 MCP server, `kuaidi100` through the 快递100 server, and `train-tickets`, which searches through the 12306 server and books on the phone only when told to); a folder in `dir` with the same name as a built-in replaces it. The model gets the index (name and description of every enabled skill) in its system prompt and reads a skill's steps with the `skills` tool when a request fits; `/name` at the start of a chat message runs one directly. Saving or removing a skill from chat is a sensitive call: it asks first, whatever the Sentinel mode. Skills switched on or off in the app are remembered in `app-settings.json`; the lists here and those are merged. An installation from before 1.1.0 keeps on what it has used: the first start looks once at the audit log, the kept chats and the servers set up under `[[mcp.servers]]`. Inside the [sandbox](sentinel.md#the-sandbox) a skill's folder (its scripts and reference files) is visible read-only. See [the app → Skills](app.md#skills) and `nanomuse skills` in the [CLI](cli.md#skills).

## Connectors

### Email

```toml
[connectors.email]
enabled       = true
imap_host     = "imap.gmail.com"
imap_port     = 993
smtp_host     = "smtp.gmail.com"
smtp_port     = 587
smtp_starttls = true
address       = "{{vault:EMAIL_ADDRESS}}"
password      = "{{vault:EMAIL_PASSWORD}}"
scrub_secrets = true   # remove one-time codes and reset links before the model reads a mail

[[connectors.email.more]]          # more mailboxes; one section each
name      = "Work"
imap_host = "imap.example.com"
smtp_host = "smtp.example.com"
address   = "{{vault:WORK_ADDRESS}}"
password  = "{{vault:WORK_PASSWORD}}"
```

Store the values with `nanomuse vault set EMAIL_ADDRESS` and `nanomuse vault set EMAIL_PASSWORD`. The web app stores further mailboxes under *Connections → Email → More mailboxes*. `read_emails` goes through all of them unless one is named, and `send_email` uses the first unless another is named; the approval card shows which. `read_emails` marks the conversation as tainted; `send_email` asks each time, at every level.

### Calendar

Any calendar that offers a private iCalendar link (Google (*Settings → Integrate calendar → Secret address in iCal format*), Outlook (*Shared calendars → Publish*), iCloud (*Share Calendar → Public Calendar*), Fastmail, Nextcloud) or an `.ics` file on disk. `webcal://` links are fetched over HTTPS. The feed text is cached in `<data_dir>/calendar-cache.json` (mode 0600) so the agenda is there at startup and between refreshes.

The agenda includes dates added to a recurring event with `RDATE`, including all-day dates. Duplicate dates appear once, and `EXDATE` still removes an occurrence. `RDATE` entries with their own duration (`VALUE=PERIOD`) are not supported and are skipped.

```toml
[connectors.calendar]
enabled         = true
refresh_minutes = 30          # how often feeds are re-read in the background
day_start       = "09:00"     # working hours, for "when am I free"
day_end         = "18:00"

[[connectors.calendar.feeds]]
name = "Work"
url  = "{{vault:CALENDAR_WORK}}"   # the link is the secret: nanomuse vault set CALENDAR_WORK

[[connectors.calendar.feeds]]
name = "Family"
url  = "~/family.ics"

[[connectors.calendar.feeds]]     # a calendar account (CalDAV), read and written
name     = "iCloud"
url      = "https://caldav.icloud.com"
user     = "you@example.com"
password = "{{vault:CALENDAR_ICLOUD}}"   # an app-specific password
```

With a `user`, `url` is the server of a calendar account. The tool then also has `add`, `change`, `delete` and `undo`; deleting asks first, and the state before each of the last changes is kept in the data directory so it can be brought back. An event changed elsewhere in the meantime is never overwritten, by `undo` neither: it says what is different now. With an `id`, `undo` takes back the last change to that event. The start of a repeating event cannot be moved. The password goes to the configured host only, or to a sibling of it (`p42-caldav.icloud.com`), over the same scheme.

The `calendar` tool reads (agenda, search, free time) and *drafts*: an event it proposes is written as `calendar/<date>-<title>.ics` in the workspace, and the app shows it as a card with an *Add to calendar* button. To a calendar given by link it never writes. Today's and tomorrow's events go along with your message; the Feed shows them under *Today*. `nanomuse calendar add NAME URL` does the same as the Connections screen.

### Contacts

Who is who. The agent looks people up before writing to them and never guesses an address; the approval card for an email names the recipient from the address book and warns when it does not know them. Sources are `.vcf` files (Google Contacts (*Export → vCard*), iCloud, Outlook (*People → Manage → Export*), Nextcloud, an iPhone (*Contacts → select all → Share*) and Android all export one), as a path, an upload from the phone (kept under `<data_dir>/contacts/`), or a link (kept in the vault). vCard 2.1, 3.0 and 4.0 are read, including Apple's `item1.` label groups and quoted-printable names from old phones. Link text is cached in `<data_dir>/contacts-cache.json` (mode 0600).

```toml
[connectors.contacts]
enabled = true                    # on by default: the agent's own book needs no source

[[connectors.contacts.sources]]
name = "Google"
url  = "~/Downloads/contacts.vcf"

[[connectors.contacts.sources]]
name = "Nextcloud"
url  = "{{vault:CONTACTS_NEXTCLOUD}}"   # a link, kept in the vault: nanomuse vault set CONTACTS_NEXTCLOUD
```

Besides the sources there is always *My contacts*, `<data_dir>/contacts.vcf`: the people the agent was told about in chat ("the landlord is Bob Li, bob@example.com") through `contacts` action=add, the only book it writes to, and the only one it can remove people from. The `contacts` tool searches by name, nickname, company, email or phone (every word must match, prefixes count, a character inside a Chinese name counts); a look-up is private data and taints the conversation. `nanomuse contacts search | list | add | sources | add-source | remove-source` from the CLI.

### Web search

Who answers `web_search`. DuckDuckGo needs nothing and is the default, but it is scraped rather than served: it rate-limits and breaks now and then. For searches that always work, name a provider with an API: [Brave Search](https://brave.com/search/api/), [Tavily](https://app.tavily.com/) or [Serply](https://serply.io/) (for Google results) or [SpecStream](https://specstream.ai/docs/search-api), [AI/ML API](https://docs.aimlapi.com/quickstart/toolbox) or [SearchApi](https://www.searchapi.io/docs/google) (for Google results) with a key, [You.com](https://you.com/platform/api-keys), [Parallel](https://docs.parallel.ai/integrations/mcp/search-mcp) or [Keenable](https://docs.keenable.ai/api-reference) with or without one, [WebRouter](https://docs.webrouter.net/) with no key (an optional extra that tries several keyless services in turn), or a [SearXNG](https://docs.searxng.org/) instance you run yourself (with `json` among its `search.formats`). The same choice is on the phone under *Connections → Web search*, where the key goes to the vault as `SEARCH_API_KEY` and *Test* runs one search.

```toml
[connectors.search]
provider = "duckduckgo"          # duckduckgo | brave | tavily | serply | you | parallel | keenable | specstream | aimlapi | searchapi | webrouter | searxng
api_key  = "{{vault:SEARCH_API_KEY}}"   # brave / tavily / serply / specstream / aimlapi / searchapi, and you, parallel or keenable if you have one: nanomuse vault set SEARCH_API_KEY
base_url = ""                    # searxng: your instance, e.g. "http://127.0.0.1:8080"
fallback = true                  # false: a failed search fails instead of going to DuckDuckGo
```

You.com without a key goes to `api.you.com` and allows 100 searches a day per address, with no account; past that the search says so and DuckDuckGo answers once. With a key it goes to `ydc-index.io`, the keyed Search API with higher limits; the Sentinel shows whichever host the search really uses. Requests to You.com carry the user agent `youdotcom-integration/nano-muse-nanomuse`, at the vendor's request, so they can tell Puck's traffic apart; nothing else is sent, and no other provider gets it.

Parallel is reached through the `web_search` tool of its [Search MCP](https://docs.parallel.ai/integrations/mcp/search-mcp) at `search.parallel.ai`, one call per search with the query as both the objective and the one keyword query. Without a key it is free, in Parallel's Fast mode, at lower rate limits, with no account; a random session id, the same for every search until the runtime restarts, lets Parallel count that free use. A key from [platform.parallel.ai](https://platform.parallel.ai/) is sent as a Bearer token for higher limits. Each result's snippet is its excerpts joined on one line. When Parallel answers with an error (a tool error, a rate limit, a refused key, a reply with no results), the error is what the note or the failed search says.

Keenable without a key goes to `api.keenable.ai/v1/search/public` and allows 1,000 searches an hour per address, with no account; past that the search says so and DuckDuckGo answers once. A key from [keenable.ai/console](https://keenable.ai/console) is sent as `X-API-Key` to `/v1/search` on the same host and lifts the hourly cap, so the Sentinel shows `api.keenable.ai` either way. Every request carries the header `X-Keenable-Title: Puck`, which the keyless endpoint requires to name the calling app; besides it, only the query and the number of results are sent. Each result's snippet is the start of its page text on one line.

Install WebRouter with `pip install 'nanomuse[webrouter]'`. It needs no key and reads none from the environment. Each search tries these services in order until one answers: Nimble (`sdk.nimbleway.com`), Tavily (`api.tavily.com`), You.com (`api.you.com`), Exa (`mcp.exa.ai`), Parallel (`search.parallel.ai`) and Keenable (`api.keenable.ai`). Each receives the query and the requested number of results. A note above the results names the service that answered.

SpecStream sends the query to `api.specstream.ai/v1/web-search` with the key from [specstream.ai/workspace](https://specstream.ai/workspace) as a Bearer token, on the fast tier with page passages: each result's snippet is the passages of its page closest to the query, on one line, and the page summary when there are none. The `region` goes as `country` and `language`. When the account runs out of credit or hits its spending limit, the tool reports the reason. DuckDuckGo handles one fallback search when fallback is enabled.

AI/ML API runs the `web/search` tool of its [Toolbox](https://docs.aimlapi.com/quickstart/toolbox) through `POST tools.aimlapi.com/v1/tools/run`, with the key from [aimlapi.com/app/keys](https://aimlapi.com/app/keys) (the same key as its models in the own-key catalogue) as a Bearer token. Only the query, the number of results and a cost cap of $0.05 per search are sent; each search is billed to that AI/ML API account. A run that fails, is still running when the wait ends, or runs out of balance falls back to DuckDuckGo once, with the reason. The key goes to `tools.aimlapi.com` only: a redirect is treated as a failure and not followed.

A successful AI/ML API reply must confirm that the run completed and include a result list. An empty list is valid; a missing status or malformed result is a failure, including in the connection test. With fallback disabled, those failures are reported without querying DuckDuckGo. The documented `insufficient_funds` error is reported as a balance problem rather than a refused key.

SearchApi sends your query to `www.searchapi.io/api/v1/search` with `engine=google` and your [SearchApi key](https://www.searchapi.io/) as a Bearer token. The tool returns up to ten results from the first page. It maps `region` to Google's `gl` and `hl` (`cn-zh` becomes `gl=cn` and `hl=zh-cn`) and omits unsupported languages. Results include a title, link and snippet, with the date when available. A `google.com/goto` link keeps its redirect and the snippet names the destination site. The model receives no icons or thumbnails.

The connection test and web search both reject API redirects, unfinished searches and malformed result lists. A completed search with no matches returns an empty result without triggering fallback.

The approval card lists every host that may receive the query. If another provider fails, the default `fallback = true` sends the query to DuckDuckGo once and notes this above the results. If a required key, instance URL or WebRouter installation is missing, only DuckDuckGo receives the query. Set `fallback = false` to stop instead. `nanomuse doctor` reports missing settings.

DuckDuckGo searches, including fallback searches, use only `html.duckduckgo.com`. If the DuckDuckGo engine is unavailable, the search stops. The `region` argument (`cn-zh`, `us-en`) goes to providers that support it. Tavily, Parallel, Keenable and WebRouter take none.

The Sentinel treats a configured search service as a destination you chose. If the provider is not configured, [taint tracking](sentinel.md#taint-tracking) checks the fallback host against your allowlist. Opening a result with `web_fetch` is a separate action, which works as long as the address is the one the search gave.

### Weather

The `weather` tool gives the forecast for a town anywhere in the world and the official warnings where a free source has them. It needs no key and works without the iPhone, so also in a routine in the morning. It only looks something up and never asks.

```toml
[connectors.weather]
enabled = true
units = "auto"                   # auto | metric | imperial; auto is imperial where your screens are in American English
forecast_url = "https://api.open-meteo.com"
geocoding_url = "https://geocoding-api.open-meteo.com"
warnings_de_url = "https://api.brightsky.dev"      # "" leaves the warnings for Germany out
warnings_us_url = "https://api.weather.gov"        # "" leaves the warnings for the USA out
```

| Source | What for | Terms |
| --- | --- | --- |
| [Open-Meteo](https://open-meteo.com/en/terms) | Forecast, and the position of a town (names from [GeoNames](https://www.geonames.org/)) | Data under CC BY 4.0. The public service is for non-commercial use, below 10,000 calls a day. For commercial use enter a server of your own; Open-Meteo is open source |
| [Bright Sky](https://brightsky.dev/) | Warnings of the [German Weather Service](https://www.dwd.de/EN/service/legal_notice/legal_notice.html) (DWD) | Free for every purpose, the DWD has to be named as the source; open source too |
| [US National Weather Service](https://www.weather.gov/documentation/services-web-api) | Warnings for the USA, in English | Open data, free for every purpose |

Each answer names its sources. For any other country it says that no warnings were looked up, and a warning service that does not answer is reported as such, not as "no warnings".

**What goes out.** The name of the town and its middle, rounded to about a kilometre. Streets, house numbers and post codes are taken off first. A street whose name does not show that it is one, such as *Unter den Linden*, can go out when it is written before the town. A bare position is rounded to about ten kilometres. The services see the address of your server, as with any request; Open-Meteo says it keeps its logs for 90 days.

**Without a town** the tool takes the one your iPhone was last in, and says from which day that is. Puck learns it only when it asks the iPhone where you are. It keeps the town, region and country in `weather-place.json` in the data directory, readable by Puck alone, never the address; where the iPhone names no town, the rounded position. Delete the file and it is forgotten.

The language is the reply language, or else that of your screens: the lines come in English, German and Chinese, for other languages Puck translates them.

## `[triggers]`

Triggers are standing instructions that start work when something happens: a mail arrives, a calendar event is about to start, anything at all changes in mail or calendar, a program calls a webhook (see [the app](app.md#triggers)). They are set in chat or under *Upcoming*, not in the config file; this section only tunes how they are watched.

```toml
[triggers]
mail_poll_minutes     = 5    # how often a mailbox is looked at if its server cannot announce new mail
calendar_poll_seconds = 30   # how often a calendar account is asked whether anything changed
watch_wait_seconds    = 20   # how long a `watch` trigger waits for more, so that one run covers it all
hook_min_seconds      = 10   # deliveries to one webhook closer together than this get HTTP 429
```

While a `mail` or `watch` trigger is active, the runtime keeps a connection open to each mailbox (IMAP IDLE), so new mail is noticed at once. Calendar accounts (CalDAV) are asked every `calendar_poll_seconds` with one short request per calendar; calendars by link are compared whenever they are fetched (`refresh_minutes`).

A program that watches something itself, such as a sensor or a parcel service, can report at once by sending JSON to a webhook: `{"title": "…", "text": "…", "key": "…", "private": true}`. Only `text` is needed; the same `key` never fires twice, and `private` marks personal data for [taint tracking](sentinel.md#taint-tracking).

Mail triggers need the [email connector](#email); event triggers need a [calendar](#calendar); `watch` needs either or an iPhone that is signed in to the server, and `phone` needs that iPhone. Triggers live in `<data_dir>/triggers.db`.

### Browser

```toml
[browser]
enabled    = true      # pip install "nanomuse[browser]" && playwright install chromium
backend    = "auto"    # auto | playwright | device; device: the phone's own WebView when a Puck app is connected, Chromium otherwise
profile    = ""        # mobile | desktop | "" (mobile on the phone, desktop on a computer)
headless   = true      # Playwright only; false: with a window, on a virtual screen where there is no desktop
timeout_ms = 30000
```

Logins made in Chromium live in `<workspace>/browser-profile/` (on the server from `server/install.sh` in the data directory) and survive a restart; on the phone they live in the app's WebView. The two backends, the take-over, the logged-in `fetch` and what cannot log in inside a WebView: [browser.md](browser.md).

### Hands on this computer (`[hands]`)

```toml
[hands]
enabled         = false    # the switch is Devices → Hands on this computer in the app
backend         = "auto"   # auto | desktop | pyautogui | xdotool (X11); desktop: an operator beside the runtime (auto takes it when NANOMUSE_OPERATOR_URL is set)
mode            = "auto"   # auto | screen | window; window: one app's window on macOS, events to its process, your mouse untouched; auto = window on macOS once an app is named
coords          = "pixels" # pixels | norm1000; what the model's x, y mean: pixels of the picture it was shown (default), or a 0–1000 grid over it
max_image_width = 1600
settle_s        = 0.6
```

The picture the model sees is the unit: `computer_screen` says its size on the first line and in a closing *Coordinates:* line, and `computer_act` takes `x`, `y` (or a `box`) in it; the runtime maps them to the hands' own pixels once, whatever the display's scale. The picture is the screen capped at `max_image_width`, then snapped to the 28-pixel grid Qwen resizes to, so the model sees exactly what it is pointing at ([gui.md](gui.md#hands-on-the-computer-the-picture-is-the-unit)).

The model, the step cap and the sensitive words are `[gui]`'s. Window mode, the per-app ask (*Let <Muse> use <App>?*, a `computer_app:<id>` grant) and the macOS permissions: [every-device.md](every-device.md#hands-on-this-computer).

### The phone (`[gui]`)

With this on, the agent can look at a connected phone's screen and tap, type and swipe in its apps: the way to reach 12306, 微信 or 支付宝, which have no API. Off by default; the *Phone* card on the Connections screen is the same switch. How it works and what Sentinel does with it: [gui.md](gui.md).

```toml
[gui]
enabled          = false
provider         = "openai"          # the operator's own model; openai | openai_responses | chatgpt | a catalogue id
model            = ""                # empty: automatic (the order below: the relay's hands model, the chat provider's own, or the chat model); whichever it is must take images, the screen is a picture
base_url         = "https://dashscope.aliyuncs.com/compatible-mode/v1"
api_key          = "{{vault:GUI_API_KEY}}"
max_steps        = 0                 # the most one phone_task may take; 0 = no cap
device_timeout_s = 20.0              # how long to wait for the phone to answer
reconnect_grace_s = 30.0             # how long a running task waits for a phone whose connection dropped; 0 = give up at once
sensitive_words  = ["确认支付", "立即付款", "转账", "提交订单", "发送", "删除", "pay now", "place order", "send", "delete"]  # a tap on these asks first; a shortened sample, the default has 22 words
```

`base_url` and `api_key` fall back to `[llm]` when empty. An empty `model` follows one order (the Models contract, 0.1.41): with the relay as the chat model, the model that `/v1/models` recommends for `gui` (the public Cloud currently recommends `qwen3.5-397b-a17b`); with an own provider the catalogue lists with `vision`, that provider's own hands model (`defaults.hands`, `qwen3.8-27b` on Bailian, `glm-4.6v` on Zhipu) on the chat key; with a provider that cannot see (a local server by its catalogue id or host) and an account signed in, the relay's hands model under the account key, the chat model staying where it is; else the chat model, as on a host the catalogue does not list. An explicit `model` always wins. A key is only needed when the operator's `base_url` is a different service. Traces of every phone task go to `<data_dir>/phone-traces/` (the last 200 are kept; `nanomuse phone traces`).

The app layer sets this slot through `PUT /api/connections/gui`, which takes `provider` as `PUT /api/connections/llm` does: a protocol (`openai`, `openai_responses`), `chatgpt`, or a catalogue id such as `bailian`, which brings its endpoint along (`base_url` may stay empty); an id the catalogue lacks, or one whose protocol the runtime does not speak, is 400 with the choices. The answer (and `GET /api/connections` → `gui`) carries `provider` as set, `provider_id` (the catalogue entry a protocol plus URL stands for), `effective_model` and `effective_source` (`gui`, `chat` or `cloud`).

### MCP servers

Anything that speaks the [Model Context Protocol](https://modelcontextprotocol.io) becomes a set of tools named `<server>__<tool>`, each passing through Sentinel with the risk level you assign.

The tools of a service go along with every request, and a service can bring seventy. So the model gets each one in short: its name, the first sentence of its description, and the names, kinds and choices of its fields. Puck checks the fields itself before you are asked and before the service hears of the call. When they do not fit, nothing is done, and the model gets what is wrong together with the whole description, so that it can correct itself. The whole description also follows an error of the service. Some providers can load tools on demand on their side; Puck does not use that, because each does it in another way and a model at home has nothing like it.

```toml
[[mcp.servers]]
name    = "filesystem"
command = "npx"
args    = ["-y", "@modelcontextprotocol/server-filesystem", "./workspace"]
risk    = "moderate"             # safe | moderate | sensitive

[[mcp.servers]]
name               = "calendar"
url                = "http://localhost:8000/mcp"   # streamable HTTP; falls back to SSE
headers            = { Authorization = "Bearer {{vault:CALENDAR_KEY}}" }  # sent with every request to a `url` server
risk               = "sensitive"
egress             = true         # counts as network egress for taint tracking
reads_private_data = true         # taints the conversation when called
connect_timeout_s  = 30           # the handshake (connect, initialize, the tool list); over it the server is skipped
call_timeout_s     = 120          # one call; over it the call fails and the run goes on

# one tool of a server may differ from the server's defaults
[mcp.servers.tools.list_events]
risk               = "moderate"
[mcp.servers.tools.headlines]
public_source      = true         # only public content: its links may be opened
[mcp.servers.tools.delete_event]
risk               = "sensitive"
reads_private_data = false
[mcp.servers.tools.read_diary]
only_when_asked    = true         # only in a run you started yourself in the chat
```

`public_source = true` says that what a tool returns is public: news, a search, a catalogue. After private data was read, an address from its result can then be opened with `web_fetch` ([seen addresses](sentinel.md#seen-addresses)). Set it only for tools that do nothing but read public content, never for one that stores what the agent gives it. The Feed [begins its look for new finds](app.md#feed-discovery) with these tools; every other tool that only reads counts as private there, and except at the level *Independent* it closes the web for the rest of the round. Tools with `risk = "sensitive"` are not used. It is off unless set, for the server or for one tool, and `reads_private_data` wins over it.

<a id="only-when-asked"></a>

`only_when_asked = true` is for what is so personal that Puck should not look at it by itself. For a whole service you choose it in the app, as *Only on request* under [*What Puck uses*](app.md#what-puck-uses). In `config.toml` it can be set for a server, which counts until you choose something in the app, and for one tool, whose own value wins over what the app says, except *Off*. Then:

- The tool runs only when you started the run with a message in the chat or on a call. In goals, routines, reminders, triggers and tasks from another device the server refuses it before it runs, without asking you. They see its name and description, because every run of a chat gets the same tools; a Feed round has a list of its own and does not see it.
- From the question that led to its first use on, the conversation stays where it is. Nothing of it goes by itself into the memory, your interests, ideas, the Feed or check-ins, and a routine that runs in the same chat does not see that part. This part ends by itself: after 60 minutes without a message of yours or a reply to you, your next message begins an ordinary part, and Puck learns from the chat again. A routine in between does not end it, and a restart does not either.
- Once the part is over, Puck no longer has it: the model gets a note in its place and not a word of what it said. You still see it in the chat. When you ask about it again, Puck uses the tool again, and a new such part begins.
- When the agent wants to remember something from that conversation, to save a skill, a goal, a routine, a contact or a post, to write to a connected service, or to hand work to another device or a coding agent, you are asked each time a task does so, at every level.
- It includes `reads_private_data` and switches `public_source` off. The server is not shared with your other devices, and with the setting on the whole server its resources are not offered for the Feed's reviews.

One thing differs between the two ways. With a rule for one tool in `config.toml` nothing of that tool runs by itself. *Only on request* in the app is about reading, so a routine may still send through that service, which you are asked about each time.

The chat itself is kept and synced like any other. Files the agent writes into the workspace and commands it runs are not covered by the question above; the rules for private data hold for them ([taint tracking](sentinel.md#taint-tracking)). A phone app that works without your server does not know the mark. In `nanomuse chat` in the terminal there is no pause: the part lasts until `/reset`.

`egress` left out is read from the address: a `url` on another host sends every argument of a call there, so it counts as egress to that host (taint tracking asks before a call that follows private data, unless the host is on `egress_allowlist`); a `command` or a loopback address does not. Set `egress` to say otherwise. The approval card and the audit log name the tool and the shape of its arguments (a string's length, a list's length, an object's keys), never their values.

`tools` is optional and per tool name (without the `<server>__` prefix); anything not set falls back to the server's values. It is how the phone's own tools get their defaults: on a phone the app's capabilities appear as the server `device` without any configuration, with the per-tool table from `nanomuse/runtime.py`.

A `url` server can take fixed request headers through `headers`. Streamable HTTP and the SSE fallback send them only to the configured scheme, host and port. Leave `Accept`, `Content-Type`, `Last-Event-ID`, `MCP-Protocol-Version` and `MCP-Session-Id` to the transport. A command takes its keys through `env`, for example `env = { AMAP_MAPS_API_KEY = "{{vault:AMAP_KEY}}" }`. Both resolve vault references when connecting. Changing the headers can switch accounts, so select the resources to follow again in Feed.

If the installed Python `mcp` package cannot restrict where headers go, Puck skips that server and asks you to upgrade `mcp`. Servers without headers still work. `nanomuse config show` lists the header names and masks each value unless it is just a vault reference. Removing or replacing a saved server closes its old session, including one restored at startup.

On the Connections page, enter the URL and choose *Add request header*. Enter a value or a single vault reference, optionally preceded by `Bearer`, `Basic` or `Token` and a space. The app stores typed values in the vault under `MCP_<SERVER>_HEADER_<KEY>` for headers and `MCP_<SERVER>_<KEY>` for environment variables (for example `MCP_AMAP_AMAP_MAPS_API_KEY`). A number is appended if a name is already taken. `app-settings.json` keeps references. Removing the server deletes only the entries it created. A reference you enter yourself stays as typed. A plain value in `config.toml` still works, and the Connections page marks it so you can move it.

A server that does not answer is logged and skipped, and the agent starts without its tools; the line in the log names the server and the transport's error with every URL query value masked (`?key=***`) and the vault's secrets redacted, so a refused key does not end up in `logs/`.

Three Chinese services the built-in skills know come as MCP servers, and `config/config.example.toml` has the block for each: 高德地图 (hosted, `AMAP_KEY` in the vault), 12306 (`npx -y 12306-mcp`, no key; trains, query only) and 快递100 (hosted, `KUAIDI100_KEY`; parcels, paid per tracking number).

## `[server]`

```toml
[server]
host             = "127.0.0.1"   # 0.0.0.0 to reach it from your phone on the same network
port             = 8787
auth             = true          # access token required (in the QR code / link)
token            = ""            # empty → generated once, stored in <data_dir>/server_token
approval_timeout = 3600          # seconds an approval card waits before counting as "deny"
cors_origins     = []            # only for the Vite dev server, e.g. ["http://localhost:5173"]
max_upload_mb    = 25            # largest file the app may attach to a message
update_check     = true          # Settings → About says when a newer release is out (the download index, then GitHub Releases; once a day)
start_grace      = 4             # seconds the services may take before the app answers anyway
```

`update_check` asks the download mirror's index (`releases/latest/download/index.json`) and, when that does
not answer, `api.github.com`, for the latest release once a day (sooner on *Check now*; a check
that failed, as when the runtime came up before its network, is tried again after an hour) and shows
the version under *Settings → About* with a link to the release page; nothing is downloaded and
nothing about the install is sent beyond the runtime's version in the request's `User-Agent`. `NANOMUSE_NO_UPDATE_CHECK=1` turns it off too, and a hosted
web session (a runtime started with `NANOMUSE_CLOUD_KEY`) never checks; its operator updates it.

These settings apply to the Python runtime.

## Where things live

| Path | Contents |
|---|---|
| `~/.nanomuse/` (`data_dir`) | everything below |
| `memory.db`, `goals.db` | SQLite |
| `vault.enc`, `vault.key` | encrypted secrets and the key (or `NANOMUSE_VAULT_KEY`) |
| `audit.jsonl` | append-only audit log |
| `usage.jsonl` | tokens and times of each model call, numbers only, at most 4 MB (`nanomuse usage`) |
| `approvals.json` | permissions you granted for 24 hours or always (tool + target, scope, expiry) |
| `app-settings.json` | what was changed in the app's Connections screen, layered over `config.toml` (no secrets, only `{{vault:NAME}}` references) |
| `chatgpt.json` | the ChatGPT sign-in's tokens (mode 0600; `nanomuse chatgpt logout` removes it) |
| `sessions/` | CLI conversation history |
| `skills/<name>/SKILL.md` | your skills (the Agent Skills format); a name that matches a built-in replaces it |
| `threads/`, `profile.json`, `ideas.json`, `server_token`, `logs/` | app state |
| `./workspace` (`agent.workspace`) | files the agent reads and writes; `screenshots/` holds the last 400 screens a phone sent (the phone traces point at them) |
