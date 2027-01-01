# Puck Voice: findings and plan

**State:** the plan is decided. Built so far: stage 1, voice messages in the server, the web app, the Linux app and the iPhone app, and calls in the web app and the Linux app: [the server's side](#the-servers-side-as-built) (2.1) and [the voice service](#the-voice-service-as-built) (2.2). The iPhone is next, and [planned](#calls-on-the-iphone-the-plan-for-2-3), then TURN. The [list for real devices](#to-try-on-real-devices) is still open. What a stage says below is what it is to do; how the built part works stands in [app.md](app.md#calls), [ios.md](ios.md#voice-messages), [models.md](models.md#speech), [hub.md](hub.md#the-accounts-server) and [cloud.md](cloud.md#conversation-sync). Written on 2026-12-30 at commit `ab44518e2` (Puck 1.1.0, build 25), changed on 2026-12-31. Line numbers are of that commit.

The goal is to talk with Puck: first by voice messages, later in calls that can be interrupted and in which Puck goes on working. It has to be fully usable without sight, and it has to work for anybody who runs their own server, with models of their own choice.

Short forms: `ios/` is `android/src/ios/`, `web/` is `web/src/`, `relay/` is `cloud/nanomuse_cloud/`.

## In short

1. **Voice messages come first and need no new service.** The device records, the server has it transcribed and the text is the message. The recording stays beside it for as long as a setting says. iPhone, web and Linux use the same path.
2. **Speech becomes three more tasks on the models page there is**: recognising, reading aloud, calling. No second dialog, no second place on the iPhone.
3. **Calls get a container of their own**, optional like the password vault: Pipecat with a direct WebRTC connection. That is enough for one person's server. LiveKit is the way out if it is not.
4. **1.5 seconds is possible, but the chat model decides it.** Turn detection, recognition and voice take well under a second together with a fast recogniser. A model on one's own computer that has to read a long prompt from the start takes tens of seconds, and today's prompt makes that happen [every new minute](#the-prompt-changes-every-minute).
5. **A call is as free as the chat.** On the level *independent* a clear spoken yes to the question just asked is enough; it is no proof of who said it, and the person accepts that with the level. Buying and deleting for good stay in the app.
6. **Deleting recordings needs something new at the relay.** Today a message can only be deleted whole. There is no way to take its recording away and keep its words.
7. **"Read replies" on the iPhone seems to do nothing since the server answers.** Stage 1 repairs it.

## 1. What there is

### iPhone

| Part | Where | State |
|---|---|---|
| Voice input in the composer | `InlineVoiceInputView`, used in `AIChatView.swift` | works, hidden at first (`NanoMuseVoicePrefs.defaultShowVoiceInput`); the text lands in the field, the sound is thrown away |
| Start and end of speech | `ios/Providers/Voice/VoiceActivityDetector.swift` | works, with Silero and WebRTC's audio processing |
| Recognition and voices | `VoiceProvider.swift`, `VoiceProvider+Vendors.swift`, `VoiceProvider+System.swift` | the system, or a provider **set up on the phone alone**; already speaks `/v1/audio/transcriptions` and `/v1/audio/speech` |
| Playing | `VoiceOutputPlayer.swift`, `VoiceTextSanitizer.swift` | reading one message aloud by hand works |
| **Read replies** | switch in `ios/NanoMuse/NanoMuseShell.swift:1123` | **does nothing in the server's chat.** `AIChatViewModel.swift:2681` returns once the server has answered. Reading starts only at `:5900` and in `AIChatViewModel+SSEStream.swift`, both in the phone's own loop, which no longer runs. Read from the code, not tried on a phone |
| Audio session | `AudioSessionCoordinator.swift` | the one owner of the microphone and the speaker; knows recording and playing, not both at once |
| Action Button | `VoicePromptIntent` | opens voice input, sends nothing by itself |
| Names | `ios/Agent/Speech/` (vocabulary, correction, recorder) | made for Chinese first (pinyin, jieba) and needs a model on the phone |
| Two-finger double tap | `ios/NanoMuse/PuckTresorSheet.swift:64` | used there for *Later*, nowhere else |

The voice panel has few labels for VoiceOver, no announcements and no vibration. There is no CallKit and no WebRTC in the app.

**Kept:** the audio session owner, the detector, the player, the text cleaner. **Moved to the server:** the choice of models. **Removed in 1.2.0:** the voices and recognitions of providers set up on the phone, and the correction with its word lists. It collected nothing and needed a model on the phone.

### Web, Linux

- `web/components/Dictation.tsx` uses the browser's own recognition and puts words into the field. Firefox and Electron do not have it, so the thin Linux app has no voice at all.
- The Linux app already lets its server's page use the microphone, sound only (`harness/desktop/src/navigation.ts:69`).
- Browsers give a page the microphone only over `https` or on the same computer. A server reached over plain `http` in the home network has no recording in a browser. The Linux app treats the one stored home address as safe, so it records there too; tried in Chromium with the same switch.

### Server

- Uploading (`nanomuse/server/api.py:2676`) and sending with files and without text exist. `chat.send` does the same for the phones, with files over the relay ([hub.md](hub.md)).
- There is no kind for sound: `Attachment.kind_of` (`nanomuse/schema.py:280`) calls it *other*, and the model is told to open the file.
- [parity.md](parity.md) item 36 already wishes for reading aloud on the server.

### The calls of 0.1.20

They were taken out in 0.1.22 ([calls.md](calls.md)). They spoke to one provider's model, which knew the person's profile and could use none of Puck's tools. Worth taking over: the opening line, running costs on the screen, the reasons why a call ended, a time limit, and the mark *said on a call* at a message, which the apps still show. The code is not brought back.

## 2. Measurements

Only made-up German sentences, spoken by Piper. No paid calls.

### On a laptop without a graphics card

Four cores (Intel i5-1145G7), with other work running (load 3 to 6), so these are rather slow values. The test files are 2.6, 8.9 and 26.8 seconds long.

| Step | 3 s | 10 s | 30 s |
|---|---|---|---|
| Whisper *small*, 8 bit | 1.4 s, 1 of 8 words wrong | 1.7 s, none wrong | 2.4 s, 12 % wrong |
| Whisper *large-v3-turbo*, 8 bit | 4.6 s, none wrong | 5.1 s, none wrong | 5.9 s, 4 % wrong |
| Is the sentence over (Smart Turn v3.2) | 0.07 s | 0.08 s | |
| File size, WAV 16 kHz mono | 96 kB | 320 kB | 960 kB |

The error rate also counts numbers written as digits and other harmless spellings. One clean synthetic voice says nothing about real speech in a kitchen.

- **Silence:** *large-v3-turbo* turned three seconds of silence into "Vielen Dank.", *small* gave nothing. So nothing goes to a recogniser before a detector has heard speech in it.
- **Voice (Piper, German):** first sound after 0.05 s for "Ich schaue nach.", 0.17 s for a sentence of 63 characters, 0.15 s for the first sentence of a long text.
- **Voice (Phonon 40m German, through Ollama on a computer with Apple silicon, over a VPN):** first sound after 2.6 s when the model was not loaded, after 0.05 to 0.07 s when it was. The whole of 63 characters took about 0.15 s, 182 characters 0.22 s. Loading it pushed another model out of that computer's memory.
- **Smart Turn** took both whole sentences as finished, and both cut off in the middle as unfinished.
- **Size:** aiortc alone 130 MB, Pipecat with WebRTC and Silero 521 MB in 57 packages.

### Known from earlier notes, not measured here

- Cohere Transcribe 2 (8 bit) on a Mac with Apple silicon: 0.29 s on average for a short file, 5.3 % of the words wrong, seven synthetic German files.
- A local chat model of 35B-A3B on the same kind of machine: the first word after 0.35 s when the prompt of about 19,000 tokens was still in its cache, **after 24 to 31 s when it was not**.
- That model server handled one request at a time. A task in the background would then hold up the call.

### Not measured

| What | Why |
|---|---|
| Cohere Transcribe on the home server with 3, 10 and 30 s | the service wants a key that was not given |
| First words of Puck's own model | the same missing access |
| Paid providers | not allowed in this task |

### What that means for the 1.5 seconds

| Part | Own computer, prompt in the cache | Own computer, prompt not in the cache |
|---|---|---|
| Noticing that the sentence is over | 0.3 to 0.5 s | the same |
| Recognising | 0.3 s | the same |
| First words of the model | 0.35 s | 24 to 31 s |
| The rest of the first sentence, at 15 to 24 tokens a second | 0.4 to 0.8 s | the same |
| First sound of the voice | 0.05 to 0.2 s | the same |
| **Together** | **1.4 to 2.2 s** | **about half a minute** |

This is a sum of parts from different machines, not a measured call. The first sentence should therefore be short, and "Ich schaue nach" has to come by itself when nothing is there after one second. It is made ahead of time and needs no model. It must not become a habit: once per turn, and never when the answer is already coming.

### The prompt changes every minute

When this was measured, `nanomuse/prompts.py` wrote date **and minute** into the system prompt, before the memories, the goals and the whole conversation. With every new minute a model server's cache was worthless from there on. For calls the system prompt was therefore made once and frozen, and the time and anything new went to the end. Since then every chat does the same: see [architecture.md](architecture.md) on notes.

## 3. How it fits together

### A voice message

1. The device records and shows and says so. Every device records the same: WAV, 16 kHz, one channel. It is larger than AAC or Opus, but every device plays it, every recogniser takes it, the server can hear whether there is speech in it without a converter, and a file that was cut off is still good. An iPhone cannot play what a browser records as Opus, and Ollama takes only WAV.
2. It uploads the file the way it uploads any file and sends it with the mark `voice`, the length and a `mid`. A repeated send runs once.
3. The server saves the file, has it transcribed and puts the **text** into the chat as the person's message, with the recording attached. A recording that is clearly silent is not sent to the recogniser, which would invent words.
4. When recognising fails, the message stays with *Try again* and *Write it instead*. Nothing is lost and nothing runs with half a sentence.
5. The answer is text as always. If the person wants to hear it, the server makes the sound sentence by sentence. It asks for the next sentence while one plays. The web app gets it directly, the phone in the answer to a hub call, so nothing spoken is stored at the relay.

The chat model never gets the sound, only the words and the hint that they were spoken and that names can be misheard. The person can correct the text of a message; that is then a normal new message.

### A call

```
device  <-- WebRTC, sound -->  voice service  <-- narrow connection -->  Puck's server
                                    |                                   agent, Sentinel,
                          recognition, voice                            memories, tools
```

The voice service knows sound, turns and sentences. It has no tools, no memories and no keys except the one for its connection to Puck's server. Recognition and voice are asked for **through** the server, so addresses and keys stay in one place.

What it needs from the server, and what there is:

| Connection | There today | Missing |
|---|---|---|
| Answer sentence by sentence | `on_text_delta` in `nanomuse/server/webui.py:449` puts every piece on the event bus | a cutter for sentences that leaves out links, tables and code. Not the phones' way: `chat_turns.py` sends the whole text every 0.4 s |
| Stop at once | `stop_thread` (`nanomuse/server/service.py:1216`) | it also drops what waits behind and writes "stopped". A call needs a quiet stop |
| Only what was spoken is remembered | nothing. A cancelled reply is **not in the history at all** (`nanomuse/agent/core.py:976`) | on an interruption the service says how far the sound got, and that part is added as the answer, marked as interrupted |
| Shorter answers while calling | `prompt_addendum` (`core.py:155`), used by the first conversation | an addendum for calls: short sentences, no lists, no Markdown |
| New words during a run | the inbox (`core.py:160`) takes them in between two steps | nothing |
| Hand a task to the background | goals, reminders and routines run without anybody watching; `create_thread` (`service.py:1073`) and a worker per chat exist | a tool `in_background` that starts a run in a chat of its own and **returns at once**. The run is the person's own, with the same rules |
| "It is done" | the push `answer_ready` (`service.py:2504`) | the same as a message into the running call, spoken at the next pause. After hanging up it is the push |
| A question to the person | `ask_approval` (`webui.py:614`), wording in `ask_note.py` and `plain_step.py` | reading it out, see [rights](#5-rights-what-a-voice-may-do) |

**Hanging up stops the voice, not the work.** A run that was under way goes on, and its answer arrives in the chat and as a notification.

The words of a call go into the normal chat, marked as said on a call.

### The server's side, as built

`nanomuse/server/calls.py` holds the call: words in, sentences out. It knows nothing of sound, so the tests play the voice service with text (`tests/test_calls.py`).

- **What was heard is what was said.** Every sentence has a number, and the voice service reports how much of it was played. When the person speaks, a reply is cut to that part, in the chat and in the history the model gets, and a reply nobody heard is taken away. Tool calls and their results stay whole. Until a reply was spoken or cut, it does not go to the other devices, because a message at the relay cannot be changed.
- **Nothing waits for ever.** The hold is only in memory. Hanging up cuts nothing: the whole reply stands in the chat, and if none of it was heard there is a notification. The voice service says every few seconds that it is there, also while nobody speaks. Without a sign of it for 30 seconds, or when it plays nothing for a minute although there is something to play, the call counts as lost and ends in the same way.
- **Words during a run.** While the model still thinks or writes, it begins anew with everything that was said. While a tool works, the words wait for the next step. *Stop* ends the tool too.
- **Questions wait beside the call** and are asked at the next pause, those of the work beside it too. How they are answered stands under [rights](#5-rights-what-a-voice-may-do). A yes in the app or on a notification counts during a call as at any other time, and the call says that it came.
- **Everything goes on meanwhile.** Longer work Puck hands over (`in_background`), and routines, goals and reminders that would begin in the chat of the call, run in chats of their own beside it. What they have to say is told at the next pause, stands in the chat of the call, and is a notification when nobody heard it or the call is over. The work begins with what this conversation has read and what the person allowed and refused in the task, so handing it over is no way around a rule (`nanomuse/sentinel/handover.py`). Puck can hand over eight pieces at a time, so that a model going round in circles does not begin a hundred; routines have no limit.
- **Browser, screen and phone** run only beside the call, because a step there cannot be put aside: it would hold up the conversation. Searching the web and opening a page stay on the call.
- **A run that is already under way** in the chat when the call begins is finished first. It cannot be moved without doing its steps twice.
- **"Aloud?"** is asked once in a call when a very personal answer would be heard without headphones, and not on the level *independent*: who calls wants to hear it.

**The beginning of a request, measured** with a model that only records its requests: 60 turns, a new minute with each, 12 memories, a window of 80 messages. Counted is how much of a request begins exactly like the one before, which is what a model server can keep. A normal chat keeps its beginning the same way now; before, it kept 74.7 % in the median.

| | Normal chat | Call |
|---|---|---|
| Kept from the request before, median | 99.3 % | 99.3 % |
| Kept, worst turn | 76.7 % | 75.5 % |
| To be read anew per turn, median | about 80 tokens | about 90 tokens |
| To be read anew, worst turn | about 2,690 tokens | about 2,920 tokens |

Tokens are characters divided by four. The worst turn is the one where the window moves, twice in these 60. The first turn of a call is read from the start, and how many seconds all this saves depends on the model server.

### The voice service, as built

`voice/` is a container of its own (Compose profile `voice`), `nanomuse/server/call_link.py` its counterpart in the server and `web/src/voice/calling.ts` the device's side. [How to turn it on](self-hosting.md#calls).

- **The server calls the service**, one WebSocket for each call, and asks for recognition and voice itself with what is chosen under *Models*. So the service needs no key, no password and no way into Puck. The protocol stands at the top of `voice/puck_voice/app.py`.
- **From Pipecat only the parts** that carry the sound, notice speech (Silero) and the end of a sentence (Smart Turn v3). Both models come with it and run on the processor. There is no pipeline, because the conversation is the server's.
- **Whose turn it is:** speech for 0.2 seconds holds the voice at once. After 0.25 seconds of silence Smart Turn decides whether the sentence is over, and after 1.6 seconds it is over in any case. If the recogniser finds no words in it, the voice goes on at the same spot.
- **When something takes long:** after 2.5 seconds without a word Puck says "One moment.". The fixed sentences are made once and kept in memory.
- **Nothing is written down.** No file, no recording, no address in the log. The library that runs the models (onnxruntime) reports to its maker by itself; that is switched off, and the container was watched: nothing leaves it.
- **A call takes one UDP port.** Two at once were tried with the real container. A second call ends the first; a second person at the same server is not provided for, because the server belongs to one person.
- **If the service is missing**, the button is not there. If it stops during a call, the call ends within seconds, the answer is in the chat, and once the service is back the next call works.

**A whole call, measured** on 2026-12-31 with `server/measure-calls.sh`: made-up German questions, median and worst in seconds after the end of the sentence. The voice service, the server and the recogniser (Whisper *small*, 8 bit) ran on the laptop of [section 2](#2-measurements) while other work was going on there (load 9 to 20). The voice (Phonon) and the model came from a computer with Apple silicon in the home network, also busy (load 15 to 38).

| | A stand-in for the model, 3 questions | `gpt-oss-20b` in LM Studio, 7 questions |
|---|---|---|
| End of the sentence noticed | 0.50 / 0.51 | 0.50 / 0.66 |
| Words ready | 2.27 / 2.33 | 2.05 / 3.37 |
| First word of the model | 2.68 / 2.74 | 14.46 / 16.31 |
| First sound, "One moment." included | 3.25 / 3.42 | 4.85 / 6.09 |
| First sound of the answer | 3.25 / 3.42 | 15.15 / 17.74 |

- **What Puck adds itself is small:** half a second until the end of a sentence is certain, and about 0.6 seconds from the first word of the model to the first sound, most of it for the voice.
- **The recogniser on a laptop's processor takes 1.5 to 2 seconds.** A fast one in the network brings that down.
- **The model read its 7,500 tokens anew for every question**, in 12 seconds, although 35,146 of 35,147 characters were the same as before. This model server did not keep them. With one that does, the time falls to what is new. Two thirds of the request are the descriptions of the tools.
- **In Chromium**, with the stand-in and the recogniser slowed down by other work, the first sound came 4.1 and 9.1 seconds after the end of a sentence. An interruption silenced the voice 0.4 seconds after its first word.

### Which connection

| | Pipecat, SmallWebRTC | LiveKit, self-hosted |
|---|---|---|
| Parts | one container | server and an agent process |
| Ports | signalling over the `https` there is, sound over UDP | 7880, 7881 TCP, and one UDP port (7882) or a range |
| VPN or home network | direct | direct |
| Mobile network without VPN | needs a TURN server of its own | TURN is built in, also over TLS |
| No UDP possible | only through TURN over TCP or TLS | TCP on 7881, or TURN |
| Licence | BSD-2-Clause | Apache-2.0 |
| Turn detector | Smart Turn, BSD-2-Clause | its own model may be used **only together with LiveKit Agents**, so not here |

**Recommendation: Pipecat with SmallWebRTC.** For one person LiveKit is a second server to look after with no gain in the first case, home network or VPN. Pipecat's documentation recommends SmallWebRTC for self-hosting with few sessions.

Two corrections to the hope that this works everywhere without more:

- The library underneath (aiortc 1.18.1, aioice 0.15.1) makes **UDP candidates only and has no setting for the port range**. A container has to limit the range with `net.ipv4.ip_local_port_range`, and these ports have to be published. A small range of about 20 ports is enough for one person; the exact number is to be tried.
- A reverse proxy passes signalling, never the sound. From a mobile network without VPN either those UDP ports are open or a TURN server stands beside it. TURN over TLS is supported by aiortc. It is a second optional profile (`turn`), not part of the basic installation.

The app talks to one small interface of ours (offer, answer, end, states), not to Pipecat's own protocol. Then LiveKit can take its place without new apps.

**Installation:** `docker compose --profile voice up -d`, the way the vault is switched on. Voice messages work without it.

### Two kinds of call

1. **The chain:** recognition, Puck's normal model, voice. Works with every model and is the default.
2. **A ready speech model.** Puck's agent still does the work: the speech model talks and listens, and hands everything that needs knowledge, memory or a tool to Puck's server. The server holds the key and the connection. The device never talks to the provider.

A provider's own tools and its own MCP connection stay off. They would run at the provider and past the Sentinel.

State of OpenAI, from its documentation on 2026-12-30:

| | `gpt-live-1.2` | `gpt-realtime-2.1` | `gpt-realtime-2.1-mini` |
|---|---|---|---|
| Listens while it speaks | yes | no, but can be interrupted | no, but can be interrupted |
| Own agent behind it | made for it (*client delegation*), speech goes on meanwhile | function calls | function calls |
| Price | $0.05 a minute, $0.02 on standby | $32 in, $64 out for a million audio tokens | $10 and $20 |
| Rough minute | $0.05 plus Puck's model | $0.02 listening, $0.08 speaking, plus the history again with every answer | $0.006 and $0.024, plus the history |
| Longest session | a limit exists, the page gives no number | 60 minutes | 60 minutes |

`gpt-live` fits Puck best: with client delegation the application's own agent is the one that works. One thing has to be tried: the delegation event carries an ID but **not what the person said**, so Puck has to take the words from the transcript.

An API key is needed. A ChatGPT subscription does not cover it. OpenAI says it does not train on API data and keeps logs for abuse checks for up to 30 days. Processing in Europe has to be agreed with its sales team and costs 10 % more.

### Listening and speaking at once, on an own computer

Nothing to build yet. From the model cards:

| | German | Tools | Memory |
|---|---|---|---|
| MiniCPM-o 5.5 | no, speech in Chinese and English | yes | not stated |
| Sophon-Realtime v2 29B, graphics card | understands it; whether it **speaks** it is not clear | yes, 49 % of the test tasks at the first try | 80 GB card |
| The same for Apple silicon | the same | **none** | about 23 GB, first sound after 1.12 s (median, M2 Ultra) |

Without reliable German and tools, neither can replace the chain. The setting *kind of call* leaves room for a third entry.

## 4. Settings: the models page

`nanomuse/server/models_page.py` has a list of tasks, each with a need (`NEEDS`, line 56). Three are added:

| Task | Needs | More to choose |
|---|---|---|
| **Recognise speech** | `hear` | language, or "as in the app" |
| **Read aloud** | `voice` | the voice, speed where the service has it, *Try it* |
| **Talking on a call** | `talk`, or `live` for a ready speech model | the longest call. [How it is chosen](#calls-on-the-models-page) |

- **Free address:** any service that speaks `/v1/audio/transcriptions` or `/v1/audio/speech`, as with chat models. Without a choice the task is off and the page says what is missing.
- **What a model can do:** `nanomuse/llm/abilities.py` hides sound models today (`_OTHER`, line 27). They get the new needs instead.
- **iPhone:** `NanoMuseModelsPage.swift` draws the tasks the server sends, so the same setting appears there. It needs the new words, and the choice of a voice. The phone's own voice settings go once the server's work.
- **Words** for the web and the desktop are in `words.ts`, in four languages.
- **Speech going to the internet:** `_choose` (line 537) already asks before texts go to a provider. The same question says for speech: "What you say goes to OpenAI." For calls it adds the rough price of a minute, with the date of that price.
- **Cost of a call:** limited by its length. At the limit Puck says so and hangs up; the work goes on. A minute before, it warns.

### Which services

These are examples for the documentation. None is a condition.

| | For | Licence | To know |
|---|---|---|---|
| Speaches | both | MIT | runs without a graphics card, faster-whisper and Piper or Kokoro |
| Cohere Transcribe 2 | recognising | Apache-2.0 | 14 languages with German; **takes no list of names**; no words for silence; 25 MB a file |
| Phonon through Ollama | voice | runtime MIT and Apache, **the German weights CC BY-NC 4.0** | not shipped with Puck; not for commercial use; Apple silicon; 4,096 characters, no speed |
| Piper | voice | GPL-3.0 | fast on any computer; each voice has its own licence. For the German voice measured here the card gives the data as CC0 and says nothing about the weights |
| OpenAI | both | a service | `/v1/audio/speech` **ends**: `tts-1` and `gpt-4o-mini-tts` go on 2027-01-06, their successor uses another interface. `whisper-1` and `gpt-4o-transcribe` go on 2027-02-26, followed by `gpt-transcribe` at $0.0045 a minute |

The open interface stays the right one, because the local servers speak it. OpenAI is not proposed as the voice.

Puck ships no speech model. Pipecat (BSD-2-Clause), aiortc (BSD-3-Clause), Smart Turn (BSD-2-Clause) and Silero VAD (MIT) can be used in a GPL-3.0 project.

### Names

1. Where a service takes a hint (Whisper's `prompt`, for example), it gets the names from the address book and a list the person writes. Only a service on an own computer gets the address book without asking; one on the internet only after a yes.
2. Otherwise the model gets the words with the hint that they were spoken. It can look a name up in the contacts.
3. The transcript itself is never changed silently. "Meier" heard as "Maier" in a message to somebody is found by the question before sending.

## 5. Rights: what a voice may do

| | By voice |
|---|---|
| Reading, looking up, notes, reminders | as in the chat |
| Sending, and whatever else a notification may allow | on the level *independent* a clear spoken yes, or the button; on the others the button, once all of a mail was heard |
| Buying, deleting for good (`APP_ONLY`) | in the app. Puck says that the question is there. With a [confirmation](sentinel.md#by-hand) set up: Face ID, passkey or PIN, without hanging up |
| Logins from the vault, codes, passwords | never read aloud, never approved by voice |
| *No* and *stop* | always. A wrong *no* does no harm |

**A call is an ordinary conversation with Puck.** The level the person chose holds on the phone as in the chat, and a call adds no bans of its own. What needs no question in the chat needs none here.

**When does a spoken yes count?** On the level *independent*, when

- it comes right after Puck asked exactly this question, and nothing was said in between;
- it is a yes and nothing besides. "Yes, but on Saturday" is a new wish and goes to the model;
- the step may be allowed outside the app at all.

It holds for that one step as it waits then. Puck says what it wants to do, to whom, and what the Sentinel warns of, and asks. It reads the whole text when asked to.

*What this risks:* the microphone hears the television and other people, and recognising a speaker does not help, because a recording of a voice passes too. In the few seconds after a question somebody else's "yes" can send a mail. The person accepts that with the level. On the two others the yes stays the button, for a mail that was read to its end and for exactly that text. `seen` in `ask_note.py` already ties a yes to what was shown; here it ties it to what was read.

Hanging up leaves a question open in the app. The two-finger double tap is **not** used for the yes. In a call it always hangs up. One gesture with two meanings would one day send a mail to somebody who only wanted to end the call.

**Whose words are they?** `heard` and `vouch` (`nanomuse/sentinel/gate.py`) treat what a person writes as theirs: addresses and websites in it are allowed. For speech:

- Only a recording made in Puck by a signed-in device counts, with the mark `voice`. A sound file that was attached, forwarded, fetched or came through a connected service is somebody else's content, whatever it says.
- A voice message counts like a typed one, with one exception: an **address or website heard for the first time** does not count as named by the person. Misheard letters lead elsewhere. Puck asks or takes it from the contacts.
- In a call no words count as naming an address, because others are heard too.

**What may be read aloud?** Anything from a tool with [`only_when_asked`](configuration.md#only-when-asked) only when the person asked for it in this conversation, **and** headphones are connected, they say yes to "Aloud?", or the level is *independent*. The device knows which output is used. A setting can make headphones a condition for everything. Notifications are never read aloud by Puck itself.

## 6. Recordings and privacy

| Where the recording is | Goes there when |
|---|---|
| the device | until the server has it, then only as a copy that can be fetched again |
| Puck's server, `attachments/voice/` | always |
| the relay | from the iPhone, and with conversation sync to the other devices |
| the recognition service | for the recognition. Puck does not decide what a provider keeps |

**Keep recordings:** not at all, 7 days, **30 days**, 1 year, always. The text stays in every case. *Not at all* means: deleted as soon as the text is there. If recognising failed, the file stays until it works, for 7 days at most.

The sound of calls is **not kept**, whatever the setting says. Only the words are. Other people are heard in calls and have not agreed.

A minute takes about 1.9 MB, so 100 one-minute messages take 190 MB of the 2 GB an account has on the relay. A message is eight minutes at most: a file above 16 MB does not go to the other devices.

### What the relay could not do

- `relay/sync.py:633`: deleting a message empties text and attachments together. There is no way for only the recording to go.
- References to files belong to a conversation and not to a message. A file stays as long as its conversation, so a file nobody shows any more stays too.
- The sync knows name, type, size and hash of an attachment, not its length and not that it is a voice message.

New with stage 1.2:

1. A step in the sync: *the recording of message X is gone*, with a `seq` of its own, so that every device hears of it, also one that was off for weeks. The message then shows "recording deleted".
2. The relay removes the file itself, unless another message still has it.
3. Devices delete their copy when they hear of it. A device that never comes back cannot be reached; signing it out is the way.
4. The account's server decides when the time is up, once an hour, in one place. A shorter time also applies to what is there already, after a question that says how many recordings that is.

5. A recording that no message names, because the app was closed between recording and sending, goes after two days on the server and after seven at the relay.

Backups that the operator makes keep recordings until the backup itself is replaced. The page with the setting says so.

An old client that does not know the new step keeps showing the recording and gets "not there" when it is played. It does not lose the message.

## 7. Using it without sight

This decides whether a stage is finished, not how it looks.

### iPhone

**The button works as in other messengers:**

- **Hold** it to record, **let go** to send. Nothing comes in between, no recognised text to confirm.
- **Slide up** while holding to lock the recording. It then runs without the finger until it is sent or discarded.
- **Slide to the side** to discard it.
- A **tap** starts a locked recording. A tap is over in a moment, so it could only ever send an empty message; and it is the way in for everybody who cannot hold. What is shorter than one second is never sent, and a sound says so.
- **Tap a voice message** in the chat to play it, tap again to pause. No page and no menu comes in between. The recognised words stand below it.

**With VoiceOver:**

- *Double tap and hold* passes the finger through to the button: after three rising tones the touch counts as if VoiceOver were off, including sliding and letting go ([Apple](https://support.apple.com/guide/iphone/iph3e2e2281/ios)). The button therefore works on the raw touches and not with a gesture recogniser of the system, which can need a second hold on top. An Apple engineer names push-to-talk buttons as [the use for it](https://lists.apple.com/archives/accessibility-dev/2011/Dec/msg00015.html). **To be tried on a real iPhone**: sources disagree about how well this works in other apps.
- **Without holding:** a plain double tap, the action *Record hands-free* in the rotor, or the two-finger double tap anywhere in the chat start a locked recording. The button is then called *Send voice message*, so the same double tap in the same place sends, and so does the two-finger double tap.
- **The button stays the same element in the same place** when the recording is locked. In other messengers VoiceOver loses the buttons that appear then ([report](https://applevis.com/forum/ios-ipados/voiceover-not-reading-buttons-whatsapp)).
- **Discard** with the two-finger scrub or the button *Discard*.
- Start, lock, send and discard each have a sound and a vibration of their own.
- **A voice message is one element:** double tap plays, the name says who, how long and the words. *Read the words*, *Try again* and *Delete recording* are in the rotor.

**An interruption is not letting go.** When a phone call comes, the app goes to the background or the system takes the touch away, the recording stops, nothing is sent and nothing is lost: it waits above the message field with *Send* and *Discard*. It is still there after the app was closed.
- **VoiceOver falls silent when recording begins.** The button gets the trait [`startsMediaSession`](https://developer.apple.com/documentation/uikit/uiaccessibilitytraits/startsmediasession), which Apple made for this. No announcement is made while the microphone is open. `setAllowHapticsAndSystemSoundsDuringRecording` allows vibration while recording.
- **Reading aloud:** while VoiceOver is running, Puck does not also announce the text of an answer it reads aloud. A touch on the screen, or starting to record, stops the voice.
- **In a call** the audio session uses `voiceChat`, which removes the echo of what the phone itself plays. Whether that covers VoiceOver's voice is **not documented** and has to be tried. Until then a call says as little as possible through VoiceOver, and headphones are recommended.
- **Hang up** with the two-finger double tap, always, the button or the headphones. The end is a sound of its own.
- **On the lock screen:** a call goes on, with the system's microphone sign. How it is ended there, and why the system's own call screen is proposed now, stands in the [plan for the iPhone](#calls-on-the-iphone-the-plan-for-2-3).

### Web and Linux

- With the mouse and on a touchscreen as on the iPhone: hold, let go, slide up to lock, slide to the side to discard; a click starts a locked recording.
- By keyboard Enter or Space on the button starts and sends, and Alt+R does it from anywhere in the chat. Escape discards. Holding a key is not used: Orca and NVDA often pass on only that it was pressed. In browsers the keys work only while the page is active.
- States go into one polite live region, short, and **not during recording**. There the sounds speak.
- The recording button keeps its place and focus and changes its name: *Record a voice message*, *Send voice message*. No timer is read out.
- Checked with Orca on Linux and NVDA on Windows, both in Firefox and Chrome.

### Everywhere

- **A microphone is never open without a sign.** A sound at the start and at the end, the state as text, and in a call a quiet sign when nobody spoke for a while. After two minutes of silence Puck asks, after three it hangs up.
- Losing the connection has a sound of its own and is said once. Puck tries again for 30 seconds, with the microphone off, and then ends the call.
- Muting is a real stop of the microphone, not only of sending.
- Every sound has its words in the settings, where it can be played.

## Calls on the iPhone: the plan for 2.3

**State:** the plan is accepted (2026-12-31): CallKit from the start, the loudspeaker first, a trial on a real iPhone before the rest. Built: the hub actions and the app's side. On a real iPhone a call has come about and Puck answered, also with its tools; the rest of the [list](#to-try-on-real-devices) has not been tried there. What was only read and not tried on a phone is marked.

### With the system's call screen, or without

CallKit is what makes a call of an app a call for the iPhone. Section 7 left it out at first. Reading on changed that.

| | With CallKit | Without |
|---|---|---|
| A phone call comes in | the system asks: hold, end or decline. The call with Puck has the same rank | the ringing alone takes the sound away. Getting it back in the background fails for some apps ([report](https://developer.apple.com/forums/thread/813278)) |
| Locked | the system's own call screen with *End* and *Mute*, which people with VoiceOver know from the telephone | a Live Activity, to be built and to be found |
| The two-finger double tap | ends a telephone call from anywhere. That it does so here too is **to be tried** | only while Puck is on the screen |
| AirPods | mute by pressing the stem, from iOS 17 and without work of ours ([Apple](https://developer.apple.com/videos/play/wwdc2023/10233/)). That the gesture for ending arrives is **to be tried** | muting only through another interface, no ending |
| Another app plays something | cannot take the sound away | can |
| Against it | the sound may begin only when the system says so, and [some report](https://developer.apple.com/forums/thread/837211) that it sometimes does not. Not allowed in the App Store in China. Whether Apple accepts calls with a program is [left to the review](https://developer.apple.com/forums/thread/808951) | |

**Proposal: with CallKit, and only with it.** Three of the four things that matter without sight, ending from anywhere, the lock screen and a phone call in between, are then done by the system in the way the person knows. Two ways side by side would mean every special case twice.

- Only calls the person starts. Puck does not ring, so no PushKit and no new right from Apple, only the background mode `voip`.
- Calls with Puck stay out of the list of recent calls (`includesCallsInRecents`).
- If the system does not hand over the sound within five seconds, the call ends and says so, instead of being silent.
- **The risk is the App Store, not one's own build.** If a review refuses it, the way out is the audio session alone with a Live Activity. That is a change in one file, because only `PuckCall.swift` knows CallKit.

### What happens when

| | |
|---|---|
| **The phone is locked** | the call goes on. The microphone stays open, with the system's sign. *Buying and deleting for good* wait in the app: Puck says that the iPhone has to be unlocked, and the sheet is there when the app is opened |
| **Side button** | locks the screen. Held to the ear it can end a telephone call; what it does here is to be tried |
| **AirPods come or go** | the sound follows. The phone tells the server at once whether headphones are connected (`output`), because "Aloud?" depends on it. Taken out, the call goes on over the loudspeaker |
| **Loudspeaker or ear** | loudspeaker at first, because the phone lies on the table or in the hand. The choice stands on the system's call screen |
| **A phone call, taken** | the call with Puck is held: microphone off, voice stopped. If the system does not give the sound back within five seconds after that, the call ends and says so. Work goes on. After half a minute the server ends its side as for a lost connection, and the answer is in the chat. When the phone call is over, Puck's comes back by itself, in the same chat, unless another device calls meanwhile. If the system ends it instead, it ends in the usual way |
| **Face ID, a purchase** | the app is inactive for a moment. That is no reason to end or hold a call |
| **A phone call, declined** | nothing changes |
| **Siri, an alarm** | the same as held |
| **Wi-Fi to mobile, VPN on or off** | nothing, if the connection still stands. If for four seconds nothing at all came from there, a sound, then a new offer, as in the web app, for 30 seconds |
| **Puck is closed by swiping** | the call ends within 30 seconds, as when a browser is closed |
| **Without the VPN away from home** | the call does not come about. After ten seconds: "Your server cannot be reached from here. Is the VPN on?" TURN (2.4) changes that |

**VPN.** The phone finds the server under the address in `VOICE_ADDRESS`. A VPN that carries only the home network has to include that address. One developer [saw](https://developer.apple.com/forums/thread/716984) the sound of WebRTC leave by Wi-Fi although a tunnel was up, so this is among the first things to be tried. At home iOS asks once for the local network. Without that permission there is no call at home, and Puck says so and where to change it.

### Without sight

- **The running call is the first thing on every page,** before the menu button: *Hang up*, then *Mute*, then one line with the state. It lies in the app's root, so it is there in the chat, the Feed and the settings alike, and it needs a value above `menu` in `PuckReading`.
- **When the call begins** VoiceOver stands on *Hang up*. The cursor is moved this once and stays where the person puts it while the call lasts. When it ends and the cursor is still in the bar, it goes back to where it was before.
- **When a call ends by itself or never begins** the reason stands above the page until *Close* or the next call. Whoever was at the bar is brought to it a second later, when the sound has changed, or when the phone is unlocked. Whoever was elsewhere, or behind a sheet, stays there and hears it. The server writes to its log at which step it refused a call.
- **The two-finger double tap hangs up,** always. During a call it never starts a voice message; that button is not available then.
- **A sheet that lies over the page** hides the bar. The gesture and the system's call screen still reach the call. The sheets that ask for a yes, a confirmation or a saved login have *Hang up* above them.
- **While a step is confirmed, and while a password is typed** anywhere in the app, the microphone sends nothing, until a second after. VoiceOver reads the sheet and speaks the keys, and that the echo filter takes it out is not certain. On a locked iPhone it is open again. The call does not count as muted, and the server is told that somebody is there (`confirming`), so silence does not end it.
- **States are sounds,** the same as in the web app: connected, lost, over. VoiceOver says nothing during a call that a sound says already, and new answers are not announced while Puck speaks them.
- **A question to be confirmed** puts *Yes, do it* and *No* directly behind *Hang up* and *Mute*, never in front: whoever wants to end the call must not meet a yes there. Both name what they are about as their hint. *No* can also be said.
- **VoiceOver's own voice in the microphone** stays the largest unknown. The audio mode `voiceChat` takes out what the phone plays; whether that covers VoiceOver is not documented. If it does not: over the loudspeaker the microphone is closed while the person moves through the screen, with headphones nothing changes. Decided only after trying it.

### How it is built

**The sound** needs WebRTC. Proposed is the package [stasel/WebRTC](https://github.com/stasel/WebRTC), Google's code built unchanged (BSD 3-Clause, iOS 15 and later), fixed to one version. The download is 44 MB; how much the app grows is measured when it is in. It leaves the audio session to CallKit (`useManualAudio`).

**The signalling** goes over the hub, like the chat, because the phone knows the server only by that way. The server announces new actions, and nothing changes in the relay:

`call.begin`, `call.watch`, `call.again`, `call.output`, `call.yes`, `call.no` and `call.end`. **Built** in `nanomuse/hub/voice_calls.py`, described in [hub.md](hub.md#the-account-s-server).

- They end in the same `CallLink` as the web app's routes. A server without them has no call button on the phone, and an old app does not notice them.
- The sound goes directly from the phone to the server. If the hub is gone for a moment, the call goes on.
- The web app tells the server under which address it was opened. The phone cannot, so without `VOICE_ADDRESS` the server offers the host of `[server] share_url`. That is wrong where a proxy stands on another machine, and the error names the setting.

**Files:**

| New | |
|---|---|
| `NanoMuse/PuckCall.swift` | the call, its states, CallKit |
| `NanoMuse/PuckCallSound.swift` | WebRTC and nothing else |
| `NanoMuse/PuckCallBar.swift` | the bar |
| `NanoMuse/PuckCallConfirm.swift` | buying and deleting during a call: *Hang up* above a sheet, no sound while a secret is typed |
| `nanomuse/hub/voice_calls.py` | the hub actions, built |

| Touched | How much |
|---|---|
| `MinisApp.swift` | one line, the bar above everything |
| `AppDelegate.swift` | one line: the two-finger double tap asks the call first |
| `AudioSessionCoordinator.swift` | one more intent above all others, which leaves switching the session on to CallKit |
| `NanoMuseChrome.swift`, `NanoMuseShell.swift` | the button *Call Puck* in the head of a chat |
| `NanoMuseVoiceButton.swift` | not available during a call |
| `PuckLook.swift` | two values in `PuckReading`, and where the button stands |
| `Info.plist` | `voip`, and the words for the microphone and the local network name calls |

`AIChatView`, the message list and VoiceOver's reader are not touched.

### In which order

1. **A trial of one day on a real iPhone,** in an internal test build, with the build before it as the way back: CallKit, the sound, a bar with *Hang up*. It answers the list below. If CallKit fails there, this plan changes before anything else is built.
2. Hub actions, with tests as for the chat.
3. The call itself, the bar, the words in every language.
4. Interruptions, AirPods, change of network.

The trial in step 1, with VoiceOver on and nothing to look at. The server needs the voice service and the hub actions.

1. At home, without headphones: at the top of the chat *Call Puck*, before *More*, and allow the microphone and the local network. Ask something. While Puck speaks, move one finger through the screen: does Puck stop because it hears VoiceOver? Then a two-finger double tap: is the call over?
2. Call again and lock the iPhone. Speak after five minutes: does Puck still hear and answer? A two-finger double tap while locked: is the call over?
3. With AirPods in: call, speak, press the stem once: muted? Once more: back? Take both out: does it go on over the loudspeaker?
4. Call, and have somebody phone the iPhone. Decline: does Puck go on? A second time accept, talk for a minute, hang up: is Puck back by itself?
5. Outside, on the mobile network with the VPN on: call and speak. Turn on Wi-Fi in the middle, or come home: does it go on after a moment?

Written down for each: worked, did not, and what was heard. If no sound comes at the start, how often in how many calls.

### *Calls* on the models page

**State:** the first two choices are built ([models.md](models.md#a-model-for-calls)). The third, a ready speech model, is not.

One more task, **Talking on a call**, with one list. (*Calls* alone is taken: the page counts requests under that word.)

| Choice | What happens |
|---|---|
| **As in the chat** (the default) | the chain, with the chat's model |
| **Another chat model** | the chain, with a faster model for calls. The most useful part, and it can come first: the time until the model's first word is most of the waiting ([measured](#the-voice-service-as-built)) |
| **A ready speech model** | it listens and speaks, Puck's agent does the work. *Recognise speech* and *Read aloud* are not needed then |

- **No second switch for the kind of call:** the chosen model says which kind it is. In `models_page.py` the task takes models that can `talk` or `live`; `abilities.py` marks the speech models it hides today as `live`, by the same list of names as for the others.
- **Which are offered:** only what Puck can operate, at first OpenAI's `gpt-live` and `gpt-realtime`, and only with an API key. With a ChatGPT sign-in alone the page says that it does not cover calls.
- **The question before it is chosen:** "What you say on a call goes to OpenAI, as sound. A minute costs about 5 cents, as of December 2026, and Puck's model besides."
- **One limit instead of two:** the longest call, 30 minutes for a paid speech model unless changed. With the price of a minute it is the limit for the cost too, and nobody has to count tokens. Puck says so one minute before.
- **When the speech model does not answer,** the call ends and says why. It does not change to the chain by itself, because that would be another voice and another provider than the person agreed to.
- **Where:** the web app (`page.ts`, `words.ts`) and `NanoMuseModelsPage.swift`, which draws what the server sends and needs the words. Four languages.
- **Order:** the first two choices with or before 2.3, because they are small and help every caller. The third is stage 2b.

## Stages

Each stage is delivered and used for a few days before the next.

### 0. Before anything else

- Measure what is missing above: recognition and voice in the home network, the first words of Puck's model, with a permitted access.
- Try on a real iPhone: does *Read replies* do nothing, is VoiceOver heard in a recording, does the two-finger double tap arrive everywhere it should.

*Check:* the table of the 1.5 seconds has measured numbers.

### 1. Voice messages on iPhone, web and Linux

In this order, because each part is of use alone:

- **1.1 Server:** tasks *Recognise speech* and *Read aloud* on the models page, routes for both, the kind `audio`, the mark `voice`, detector before recogniser, rights for transcripts.
- **1.2 Keeping and deleting:** the setting, the step in the sync, the relay's references. **Before the first app sends recordings**, so that none exist that cannot be deleted.
- **1.3 Web and Linux:** record, send, play, read answers aloud. Browser dictation stays for those without a recogniser.
- **1.4 iPhone:** the same, *Read replies* repaired and using the server's voice, the system's voice as a stand-in when the server has none.

*Checks:* a message sent twice runs once; the server restarts while recognising; recogniser off; silence sends nothing; a sound file from a mail gives nobody rights; a recording deleted on one device is gone on the others and at the relay, the text is there; a device that was off for the time; an old client; all of it with VoiceOver, Orca and NVDA without looking.

*Way back:* no choice for *Recognise speech* takes the button away. Messages stay as text.

### 1b. Voice messages on the watch

After [stage 1 of the watch app](watch.md#stages). A watch app may use only HTTPS, which is enough for a recording. Dictation there works without this stage.

### 2. Calls with the chain

- **2.1 Connections in the server**, tried with text and without any sound: quiet stop, only the spoken part in the history, addendum, frozen prompt, work in the background, "it is done".
- **2.2 Voice service** as a container, first in the web app and on Linux.
- **2.3 iPhone**: [the plan](#calls-on-the-iphone-the-plan-for-2-3).
- **2.4 TURN** as an optional profile, for calls without a VPN.

*Checks:* the time from the end of a sentence to the first sound, 20 turns, median and worst; interrupting in the middle and asking what was said last; "look that up" and going on talking; hanging up during a task, the answer comes as a notification; the television says "yes, send it" while Puck asks nothing, and nothing is sent; Wi-Fi to mobile network; a phone call comes in; one hour without growing memory; everything without looking.

*Way back:* stop the container. The button goes, voice messages stay.

### 2b. Calls with a ready speech model

OpenAI first, through the same service. Needs the calls of stage 2, because the interface, the rights and the operation are the same.

*Checks:* the key never reaches a device; the provider's own tools are off; the limit hangs up; Puck's memories and rules apply; the price shown beside the provider's bill.

### 3. Models that listen while they speak, on an own computer

Only watched. Worth trying when a model speaks German, calls tools and fits on a computer people have.

### Not in this plan

- **Android** follows once its chat runs through the server.
- **Real phone calls that Puck takes** are a project of their own. Recording them only with everybody's consent.

The order differs from the first idea in two places: deleting comes before the first recording, and the connections of a call are built and tried without sound, because that is where the difficult part is.

## Biggest risks

1. **The model is too slow.** Then calls feel wrong whatever else is done. Stage 0 measures it, and a call can have a faster chat model of its own.
2. **VoiceOver in the microphone.** Puck would hear it and interrupt itself. Apple does not document it.
3. **Mobile network without VPN.** Needs open UDP ports or TURN, which is more to set up than anything else in Puck.
4. **A local model that does one thing at a time.** Work in the background would hold up the call. Background tasks need a model or a server of their own, which the models page can already choose.
5. **Providers change.** Several of OpenAI's sound models end within two months of this plan.

## Not known yet

- Whether speech from the iPhone's loudspeaker is removed well enough for interrupting without headphones.
- The spoken German of the models under stage 3.
- The licence of the weights of single Piper voices.

## Decisions

Made on 2026-12-31.

1. **Confirming in a call:** changed the same day. A call is as free as the chat: on the level *independent* a clear spoken yes to the question just asked is enough, nothing has to be read out in full, and everything goes on during the call. Buying and deleting for good stay in the app. On the other levels Puck reads aloud what would be sent, then the button *Yes, do it* is under the finger.
2. **Recordings stay 30 days** unless set otherwise, the text always.
3. **The sound of calls is never kept**, only the words.
4. **Very personal things** are read aloud with headphones and on the level *independent*; else over the loudspeaker only after "Aloud?".
5. **Answers are read aloud** only when the person spoke, and not while VoiceOver reads the answer already.
6. **A voice message is sent at once** when the button is let go, and the button works as in other messengers ([section 7](#7-using-it-without-sight)). Before anything goes to somebody else, Puck asks anyway.
7. **Calls away from home** go through a VPN first; without one is a later extra.
8. **A ready speech model** comes after calls with one's own models work, and is off until it is chosen.
9. **The missing measurements** may be made in a home network at a quiet moment.

## To try on real devices

Nothing here has been tried yet. It is the list for the first test build.

- iPhone with VoiceOver: double tap and hold, let go; the same with sliding up and to the side. Does the touch arrive from the start, and does VoiceOver stay silent?
- Is VoiceOver's own voice in the recording, with and without headphones?
- Does the two-finger double tap reach Puck when music was playing before, and while a sheet is open?
- After locking: is the focus still on the button, now called *Send voice message*?
- A phone call, the lock button and the home gesture in the middle of a recording: nothing sent, the recording is still there.
- Headphones, also over Bluetooth, for recording and playing, and a very personal answer with and without them.
- *Read replies* in the chat's menu reads the next answer, and VoiceOver does not say it too.
- The sounds and vibrations: can they be told apart, also with the ring switch on silent?
- Orca with Firefox and with the Linux app, NVDA with Chrome: Enter and Space on the button, the key from anywhere, Escape.

## How this was found

Read in the repository at the commit above, and at `v0.1.21` for the old calls. Measured with Piper (`de_DE-thorsten-medium`), faster-whisper and Pipecat 1.19 on one laptop, three to five runs each, two for *large-v3-turbo*. Services in the home network were only asked what they are and have loaded. No app was started, no phone was tried and nothing was changed. How aiortc and aioice find a way was read in their source.

Sources, read on 2026-12-30:

- **OpenAI:** [prices](https://developers.openai.com/api/docs/pricing), [Live](https://developers.openai.com/api/docs/guides/live), [Realtime](https://developers.openai.com/api/docs/guides/realtime), [costs](https://developers.openai.com/api/docs/guides/realtime-costs), [server controls](https://developers.openai.com/api/docs/guides/realtime-server-controls), [what ends when](https://developers.openai.com/api/docs/deprecations), [your data](https://developers.openai.com/api/docs/guides/your-data), [ChatGPT and API are billed apart](https://help.openai.com/en/articles/9039756-billing-settings-in-chatgpt-vs-platform). The price of a Realtime minute is worked out from 600 tokens a minute heard and 1,200 spoken.
- **Recognition and voice:** [Cohere Transcribe 2](https://huggingface.co/CohereLabs/cohere-transcribe-2.0), [Phonon German](https://huggingface.co/gradium/phonon-40m-de), [speech in Ollama](https://docs.ollama.com/capabilities/speech), [Speaches](https://github.com/speaches-ai/speaches), [Piper](https://github.com/OHF-Voice/piper1-gpl) and [its voices](https://huggingface.co/rhasspy/piper-voices).
- **Calls:** [Pipecat](https://github.com/pipecat-ai/pipecat), [aiortc](https://github.com/aiortc/aiortc), [aioice](https://aioice.readthedocs.io/), [Smart Turn v3](https://huggingface.co/pipecat-ai/smart-turn-v3) with 96.4 % right for German in [its own test](https://huggingface.co/pipecat-ai/smart-turn-v3/raw/main/benchmarks/smart-turn-v3.2-cpu.md), [Silero VAD](https://github.com/snakers4/silero-vad), [LiveKit](https://github.com/livekit/livekit) and [the licence of its models](https://raw.githubusercontent.com/livekit/agents/main/MODEL_LICENSE).
- **Listening while speaking:** [Sophon-Realtime](https://github.com/adventists-ai/sophon-realtime) and [its Apple build](https://huggingface.co/adventists-ai/Sophon-Realtime-v2-29B-MLX), [MiniCPM-o 5.5](https://github.com/OpenBMB/MiniCPM-o).
- **Apple:** [`voiceChat`](https://developer.apple.com/documentation/avfaudio/avaudiosession/mode-swift.struct/voicechat), [the two-finger double tap](https://developer.apple.com/documentation/objectivec/nsobject-swift.class/accessibilityperformmagictap()), [CallKit](https://developer.apple.com/documentation/callkit), [its calls](https://developer.apple.com/documentation/callkit/making-and-receiving-voip-calls), [muting with AirPods](https://developer.apple.com/videos/play/wwdc2023/10233/). The forum posts in the plan for the iPhone are reports of single developers, found by search on 2026-12-31 and not read in full.
