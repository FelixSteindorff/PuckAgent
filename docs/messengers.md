# Messengers: writing to people

Puck can write to somebody by a messenger, from your own account, when a service that speaks for that messenger is connected as an MCP server. Puck does not bring such a service yet. This page says what one has to offer, so that Puck can ask you properly before anything goes out. The bots you talk to Puck with are something else: [Chat apps](channels.md).

You say "Write to Anna on Signal that I will be late". Puck looks up who Anna is, asks you when more than one person or group fits, and then asks whether to send. The question names the messenger and the recipient and has the whole text. How much of the text a notification shows is [your choice](app.md), as with a mail. Every message is asked about, also in Independent, and there is no standing permission.

A message from somebody else is never an order. What Puck reads there can ask for something, but only you can have a message sent.

## What the service offers

Three tools. The names of the fields matter, the rest is up to the service.

`find_recipient` looks a person or a group up. Its answer is structured, and each entry has:

| Field | |
|---|---|
| `recipient_id` | the identifier to send to |
| `name` | the name as people know it. Two with the same name get names that differ, such as "Anna (work)" |
| `service` | the messenger, such as `Signal`, when the service speaks for several |
| `can_send` | `false` when sending to this chat is not allowed; then `why` says so in a plain sentence |

A chat you locked is not in the answer at all. One that may only be read is, with `can_send`, so Puck can say that instead of claiming that there is no such person.

`send_message` sends a text:

| Field | |
|---|---|
| `service`, `name`, `recipient_id` | exactly as found. The service refuses when name and identifier do not belong together |
| `text` | the text |
| `again` | `true` to send a text whose first try ended unclear |
| `request_id` | a number for this one order. Puck fills it in, and the model does not see it |

It answers with a `status`: `sent`, `not_sent` or `unknown`.

`message_status` takes a `request_id` and gives the same `status`.

Tools that **read** messages need a mark, because a name such as `list_chats` proves nothing. The service sets it in the `_meta` of each of them, in its list of tools:

```json
{"name": "read_messages", "_meta": {"puck/source": "messages"}}
```

The marked tools and the three above are then one source under *Private messages*, which Puck reads only when you ask unless you [choose otherwise](app.md#what-puck-uses). Without the mark a reading tool counts with the rest of the service under *Other services*, and is read automatically. Looking up a recipient and the status of a message are part of sending: a routine may do that, and the sending itself is asked about.

A tool of another service that has *message* or *SMS* in its name and says that it sends is read by the usual names of its fields as well. A telephone number is shown as the recipient. An identifier nobody can read means that you answer in the app.

## Nothing goes out twice

The service writes an order down before it sends. The same `request_id` never sends a second time. When the end of a try is not known, because the connection broke or the time ran out, it answers `unknown`, and refuses the same text to the same recipient until `again` is set. Puck tells you that it is not certain, and does not try again by itself. When you want it sent all the same, it goes, and the question says that it may arrive twice.

After a message that did go out, the same text is a new message: two times "ok" on one day are two messages.

## What the service checks itself

Puck asks, the service decides what is possible at all. It checks what a chat allows when it looks people up, and once more right before it sends, because that can change in between. The account's keys stay with the service.
