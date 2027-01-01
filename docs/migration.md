# Migrating from another assistant

You can bring memories, interests and open matters along, then reconnect
the services you use. Puck does not currently import a Muse export ZIP as a complete
account, restore its conversations, or convert its connectors and tags automatically.
Keep the original export while checking what has moved.

## Move in on the server (web app)

Open **Memory → Move in from another assistant** in the web app. Hand over a ZIP of an
OpenClaw workspace, a memory export, up to 200 text files (`.md`, `.txt`, 512 KB each), or
paste what the other assistant wrote about you. *Copy a question for the other assistant*
gives you the text to ask it with.

The background model reads the notes and lists three kinds of things:

- **About you**: facts, preferences, people, routines and rules you set.
- **What matters to you**: interests, with the dated evidence from the notes. A level you had
  confirmed yourself is kept; otherwise it follows from the evidence as usual.
- **Open matters**: become goals, including what they wait for and when to look again.

Nothing is kept until you pick it. What the agent knows already is marked and not picked.
Lines that look like passwords, codes or keys are removed before the model reads anything.
Still, look at the notes first: the text goes to the model provider you set up.

From an OpenClaw workspace it reads `USER.md`, `MEMORY.md`, other notes beside them and the
topic files in `memory/`. It leaves out the assistant's own instructions (`AGENTS.md`,
`SOUL.md`, `TOOLS.md` and the like), daily notes when there is a `MEMORY.md`, and other
folders. The list says how many files were left out. Schedules, skills and credentials are not
moved: set up routines and connectors anew.

## Chats and tool connections

Conversations of another assistant are not turned into chats here. Keep the original archive, and attach a
transcript to a message when Puck should read it.

For each service, look under *Connectors* in the web app for a connection of its own, or enter an MCP
server ([configuration](configuration.md#mcp-servers)). A script that calls a service is not an MCP server
by itself. Enter keys only there, never in the chat.

Coming from Puck's own former desktop app: [what to take along](desktop.md#former-app).
