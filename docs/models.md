# Models: one page for providers and tasks

*Models* is the one place that says which model does what. The choice is kept on
your Puck server and counts for the whole server and every device on it. Web app:
*Settings*, the first card. Linux: *Settings → Models*,
above what is set only on that computer; it asks the server through your account's
relay. iPhone and iPad:
*Settings → Models*; there is nothing beside it that is set only on that phone. A server
from before the page still shows the two choices for chat and background there.

What was set before this page is shown as it is, and nothing has to be entered
again: a sign-in with ChatGPT, addresses of your own, the model of the config file,
a background model, a memory search with an address of its own.

The page begins with chat and background. Below, folded, are *Speech*, *More abilities*
(pictures, videos, using screens) and *Advanced* (stand-in model, memory search, second look
at actions), each with a line that says what is chosen inside. Then come the providers, with
connecting one and the search for local models. When a model in a folded part does not answer,
or is missing from its provider's list, *Needs attention* at the top says so and leads there.
Pictures you send are read by the chat's model; there is no separate choice for that. At the end is
[*Usage*](#usage), folded as well.

## Providers

A provider is a sign-in, a vendor from the catalogue with your key, or a server of
your own by its address. *Connect* asks it for its models and says plainly what is
wrong when that fails: the key was refused, the server cannot be reached, it sends
on to another address.

- *Check* asks for the models again.
- *Change* takes a new name, address or key. With another address the old key is not
  sent along; tasks that use the provider follow it.
- *Remove* first names the tasks that still use it. They go back to the automatic
  choice. The memory search is switched off instead, so that no memory goes anywhere
  you did not choose. The only provider the chat has cannot be removed.

**The lists keep themselves up to date.** The server reads them again when the page is opened,
at most every five minutes and without holding the page up, and once a day by itself. It only reads lists: no
model is asked and nothing is charged. New models can be chosen right away, and Puck never
changes a choice by itself. A provider that cannot be reached keeps its last list, and its row
says so. When a model you use is missing from a list that was read, the page says it and you
get one notification, not one a day and not in your quiet hours. Names you entered by hand stay.
For a ChatGPT sign-in, OpenAI is asked what the plan offers; a short built-in list
stands in until it answers. A Gemini sign-in has a built-in list only.

What stands in the config file is shown, but changed there. Given to a task of its
own, it is copied into the list, with its key in the vault under a name of its own.
A key only ever goes to the address it was given for.

The ChatGPT sign-in works from any device: open the page, sign in, and if the
browser ends on an address that does not load, copy that address into the field.
A Gemini sign-in made on the command line is shown and can be chosen here, but
starts only there.

**What an iPhone kept itself.** After the update the iPhone gives the server the providers it
does not have yet, once. It looks whether they arrived, and only then stops keeping a list of its
own. A provider the server has already stays as it is there, and one that was removed does not come
back. Without the server, or with one from before 1.1.0 build 29, nothing changes and the phone
tries again later. Nothing is deleted by this: *Old providers on this iPhone*, at the end of the
page, names what is left, how each stands on the server and why one was not handed over (a sign-in,
an address only that phone reaches, no key). *Delete these entries and keys* removes them there and
on every device with the same Apple ID, never on the server. The entry is gone when nothing is left.
An iPhone that still runs an older version can bring entries back.

## Tasks

| Task | What it does | When its model does not answer |
|---|---|---|
| Chat | talks with you | the stand-in model |
| Background | Feed, goals, routines, tidying | the stand-in model |
| Stand-in model | answers for chat and background when their own model does not; without a choice it is the config file's | nothing |
| Memory search | finds memories by what they mean | search by words |
| Pictures | pictures you ask for, the avatar | nothing |
| Videos | short clips of the avatar | nothing |
| Using screens | looks at a screen and operates it | nothing |
| Recognising speech | turns a voice message into words | nothing; without a choice there is no button for it |
| Reading aloud | speaks answers with a voice of the server | the voice of the device, where it has one |
| Talking on a call | answers you on a [call](app.md#calls), listed only where the server takes calls | the stand-in model |
| Second look at actions | the [Sentinel's review](sentinel.md), listed only while it is on | nothing |

The stand-in answers only on a server with `[server] share_url` set, as
`server/install.sh` does ([configuration.md](configuration.md)); without it the page does not
list it. A Gemini sign-in and the account's own models cannot stand in.

A task is offered only models made for it. The server's own word counts first (Ollama
and LM Studio say what a model can do), then the model's name. When neither tells, the
model is offered last and marked *fit not known*; *Check* tells more.

Under each choice stands which model does it now, whether it answers and what steps in.
*Check* asks the model for one word. For pictures and videos it only asks the provider
whether it has the model: nothing is made, so nothing is charged.

**Thinking.** Under the chat's model you choose how long it thinks before it answers. Only the
levels the model has are offered, as its provider names them; *Automatic* sends nothing and leaves
it to the provider, and says what that is where it is known. It works with a ChatGPT sign-in too,
with the levels OpenAI lists for the plan. The level goes with the chat alone: the background and the
stand-in think their own way. When you choose a model without the level, it goes back to
*Automatic*. The same happens when the provider refuses the level: Puck asks once more without it, so
the chat goes on, and the level is no longer offered until the server starts again. A provider nobody knows levels of shows no choice, and neither does Claude:
Anthropic's OpenAI-compatible address, which the server uses, ignores them.

**Another model for the memory search** reads all memories in again, with its progress.
If its provider is on the internet, the page says first that the texts of your memories
go there, and changes nothing without your yes. The same question comes when a change elsewhere
would take the memory search along: a memory search left on automatic goes with the
chat's provider, and one on an address of your own follows when you change that address.
There you can also make the change and turn the memory search off. *Read all memories in again* repeats it.

**Kimi.** The suggested model is `kimi-k3`. Moonshot plans to end `kimi-k2.6` in late December 2026
and no longer offers it to accounts made since November 2026
([its list of models](https://platform.kimi.ai/docs/models)). A `kimi-k2.6` you chose is not changed:
it is asked as long as it is your choice, and when it stops answering, the stand-in answers and the
page says so.

### When a model at home does not answer {#from-home-to-the-internet}

What you write to a model at home stays at home. When that model does not answer, Puck does not turn
to one on the internet by itself. Under *Models*, below the chat and the background, one switch
allows it for every device: *When a model at home does not answer, one on the internet may step in.*
It is off at first, also where a stand-in on the internet was chosen before.

The model that is asked first decides. Is it at home, only models at home step in for it, whoever
chose them: the chat's own model, the one for calls, the one for all chats or the stand-in. Is it on
the internet, everything is as before: another one on the internet steps in, or one at home. The same
counts when the provider of a chat's own model at home was removed. Where nobody may step in, the
page says so under the task.

**In the chat** the message then gets no answer but a notice. It says which model at home failed and
why: it does not answer, the request was too long for it, or it refused. It names the one on the
internet that could answer, with two buttons: *Allow this time* sends the message once more, for this
one answer, and *Always allow* turns the switch on and sends it as well. On a call Puck says it in one
sentence; the buttons stand in the chat. The buttons are in the web app, in
the Linux app and on the iPhone; an app without them shows the sentence.

When another model did answer in place of the one that was asked, one line under the answer says so,
whatever way it went: *Answered by A, because B did not answer*. The iPhone shows it for answers to
what was written there, and VoiceOver reads it at the end of the answer.

**In the background** work whose model at home is away waits. Nothing is sent to the internet, and
nothing is lost: a routine, a step of a goal or what a trigger started stands under *Tasks* with
*Waits for its model*, and one notice in the chat says so, not one for every attempt. Puck looks whether
the model answers again, after a minute at first and every half hour later on, also after a restart,
and starts at once when you turn the switch on. A single piece of work waits without a
limit. Of a routine that comes again only the latest time is done, not every one that was missed.
Work that starts more than 15 minutes late is told when it was planned for, so that it does not
report as if it were on time. What had begun goes on where it stopped, and Puck does not repeat by
itself what it had already sent or changed. A question for your yes that it left open stays the only
one for that step: say yes and it is done once, also while the model is away; say no and it is not
asked again. After a restart of the server it is asked anew. Cancel, pause or move a routine, or delete the chat it had
begun in, and the waiting work goes too, with its open questions. A request that the model at home refuses for good, because
it is too long or the model is not there any more, does not wait: it is reported and closed.
Reminders come on time without any model.

**What counts as home:** this machine, the private networks (`10.x`, `172.16` to `172.31`,
`192.168.x`, IPv6 `fc00::/7`), a VPN such as Tailscale (`100.64.0.0/10`), and a name whose addresses
all lie there. Puck looks names up in the background and remembers the answer, so a home server does
not move to the internet because the name server is away for a while. When it is not sure, the
model asked first counts as home and the one that would step in as the internet. Models that Ollama
only passes on (`:cloud`, `-cloud`) count as the internet.

**What it cannot see:** a gateway at home that passes requests on to the internet by its own rules
looks like a model at home. Choose there which models it forwards to.

**Two neighbours of this rule** go their own ways and are not changed by the switch. A memory search
left on automatic goes with the chat's provider; the page asks before that leads to the internet
(above). And the hands that operate a screen use the account's model when the chat's model cannot see
pictures and the account's models are on. Give *Memory search* and *Using screens* a model at home when
they are to stay there.

### A model for one chat

A single chat can have a model of its own: in the chat's menu, *Model for this chat*, on the web, in
the Linux app and on the iPhone. *As under Models* is the start. The choice is kept with the chat on
the server and counts on every device, from the next message on. Only what you write there runs on
it: routines, goals and the Feed keep the background model. If it does not answer, the model chosen
under *Models* answers that message, then the stand-in. Puck says so once, in the chat and as a
notification, and the chat keeps its choice: a server at home may just not have the model loaded. On
a server without a stand-in this counts when the provider's list does not name the model. The thinking level goes with it only when it is the same model as under *Models*.

When its provider is removed or the sign-in ends, the chat uses the choice under *Models* again. Puck says so once in the chat and once as a notification.

For other parts of the server, `svc.chat_models.slot(<chat id>)` is the connection of a chat's own
model, or `None` (`nanomuse/server/chat_models.py`).

### A model for calls

On a call most of the waiting is the time until the model's first word. Under *Speech*, *Talking on
a call* gives calls a model of their own, for example a faster one. *As in the chat* is the start: a
call then uses the model of the chat it is in, or the one chosen for the chat with its thinking level.
The choice counts for what you say on a call, from the next sentence on. What Puck begins beside the
conversation keeps the background model, and what you type in a chat keeps the chat's.

If the model does not answer, that answer is given as in the chat: by the chat's own model or the one
chosen for all chats, then by the stand-in. Puck says so once, as a notification and not in the
conversation, and calls keep their choice: a server at home may just not have the model loaded. On a
server without a stand-in this counts when the provider's list does not name the model. When its
provider is removed or the sign-in ends, calls go as in the chat again, and a notification says so once.

A model that thinks for long before it speaks is a poor choice here. The thinking level applies only
when it is the same model as the chat's.

### Speech

*Recognising speech* and *Reading aloud* are off until something is chosen. Any service with
the open interfaces `/v1/audio/transcriptions` and `/v1/audio/speech` will do: Speaches or
Ollama on a computer of your own, or a vendor with your key. If it is on the internet, the page says first that
what you say, or what Puck says, goes there, and changes nothing without your yes.

- The recogniser gets the recording and the language of the app. It should take WAV files,
  as all of these do.
- For reading aloud there is a voice and a speed. The voices are those the service names for the
  chosen model: at `/v1/audio/voices`, or for Ollama (port 11434) in what it says about the model. A service
  that names none takes the name you write, and an empty choice leaves it to the service.
  The speed is left out where the voice is known to have only one, as with Phonon.
  A speed you chose earlier stays saved for other voices. A voice that refuses it is asked once
  more without it and speaks at its own speed. The page follows a speed that was changed on another device.
- **ElevenLabs** has an interface of its own, for reading aloud only. Connect it like any vendor,
  with your key. The voices are those of your account, by name. They are read when you open the
  choice or enter a key, not before. The speed goes from 0.7 to 1.2.
  Every answer that is read aloud goes there as text: Puck asks before, and the line stays under
  the choice. The key needs the rights to read voices and models and to make speech.
- *Listen to this voice* says a sentence with what is chosen, before you save it. The web app and
  the iPhone have the button.
- Reading aloud wants WAV with 16 bit samples back. It is asked sentence by sentence, so the
  voice begins early. What looks like a password or a code is not read; the voice says that it is in the chat.
- Puck brings no speech model along. Mind their licences: the German weights of Phonon, for
  example, are CC BY-NC 4.0 and not for commercial use.

One more vendor of voices is one class in `nanomuse/speech/vendors.py`: its hosts, how it takes the
key, its models, its voices and how it speaks.

How long recordings stay, and when answers are read aloud, is set under
[Settings → Voice messages](app.md#voice-messages).

*More about the chat model* holds the proxy and how tools are handed over.

## Usage {#usage}

*Usage* says what your server asked of the models, today and in the last seven days: first all
together, then a few sentences for each model and each purpose (the chat, calls, routines, the
Feed, goals, tasks from other devices, using screens, and small work on the side such as titles).
They name

- the answers, and the tokens read and written,
- how much of what was read came from the provider's cache, where the provider says so,
- after how many seconds the first word came and the answer was complete, each as the median,
- how often a model answered in another one's place, and for which,
- how often a request was sent again after a failed try,
- how often no answer came, and why: not reachable, too busy, the key was refused.

Large numbers are rounded to three figures. Only numbers are kept, in `usage.jsonl` on the server:
no text, no title and nothing that says which chat it was. What other devices ask of this server's
models by themselves is not counted, and neither are pictures, videos and speech. The same numbers
are in [`nanomuse usage`](cli.md).

## Find local models

*Search the network for local models* looks for Ollama, LM Studio, oMLX, vLLM and
llama.cpp. It never starts by itself, and the agent has no tool for it.

- It suggests the range in which model servers are connected already, else the server's own
  network. You can enter another private range, at most a `/24` (256 addresses) at once. Public addresses are refused.
- Only the ports 11434, 1234, 8000 and 8080, at most 32 connections at once, with a
  short wait. *Stop the search* ends it.
- One reading question per port, the list of models, without any key. Redirects are not
  followed. A server that wants a key is shown as *Found, needs a key*.
- What is found is only shown. You connect each one yourself.

In Docker the container may not see your home network, or a firewall is in the way. When
the search finds nothing there, the page says so and offers to enter the address. A model
server must also listen on more than its own computer: Ollama with `OLLAMA_HOST=0.0.0.0`,
LM Studio with *Serve on Local Network*.

## For developers

`GET /api/models/page` is the page, `POST /api/models/page` one change (`op`) and the page
afterwards; a refused change is `error {code, detail}` in it. The account's devices reach
the same through the relay at `/v1/me/models/page` ([cloud.md](cloud.md)). Checks, reading
in and the search run on the server; an app asks again while one does.

| `op` | Fields |
|---|---|
| `choose` | `task`, `source` (a provider's id, `""` for automatic, `off` for the memory search), `model`, `consent`, `recall` |
| `check` | `task` or `provider` |
| `connect` | `vendor` and `region`, or `address`, `label`, `models`; `key` |
| `change` | `provider`, `label`, `address`, `key`, `consent`, `recall` |
| `remove` | `provider`, `tasks`: the ones the person was told of; another list than today's is refused as `in_use`; `consent`, `recall` |
| `signin` | nothing to start, `url` for the address the browser ended on, `stop` |
| `recall` | nothing to read in again, `stop` |
| `scan` | `range`, or `stop` |
| `chat` | `proxy`, `tool_mode` |
| `voice` | `voice` (`""` for the service's own), `speed` |
| `standin_internet` | `allow`: whether a model on the internet may step in for one at home |

`choose`, `change` and `remove` are refused with the code `consent` when the texts of the
memories, or what is said, would go to another server on the internet; `detail` names it. The app asks, and
sends the same change again with `consent: true`, or with `recall: "off"` to make it and turn
the memory search off (not for the task `recall` itself).

An app that has words for the two tasks for speech says so, with `?speech=1` and `speech: true`; one
that knows the stand-in model with `standin=1` and `standin: true`. The others do not get them.
`standin_internet` says whether that is allowed, and a task's `standin_held` names the model that would
step in and may not. `reading` is true while the lists are read, a provider's `list` says when that last worked and
why it did not, and a task's `unlisted` that its model is missing there. The interfaces themselves are in `nanomuse/speech/`.

The runtime's part is `nanomuse/server/models_page.py`, `local_models.py` and
`nanomuse/llm/abilities.py`. Page and words are in `web/src/models-page/`. The iPhone's part is `NanoMuseModelsPage.swift` and `NanoMuseServerModels.swift`; its
words are the `modelspage.` keys of `Localizable.xcstrings`, compared by a test too.
`/api/models/roles` and `/v1/me/models/roles` stay for apps from before the page.
