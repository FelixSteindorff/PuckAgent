# Connecting services

Puck gets more useful when it knows your mail and your calendar. This page says for each service what you need and where to enter it. You connect a service once, and it works in every chat and on all your devices.

Mail, calendar and contacts are set up in the **web app** under *Settings → Connections*. Open it once in a browser, also if you otherwise use only the iPhone. On the iPhone *Settings → Connectors* has the [other services](#other-services).

Passwords and keys belong into these fields, never into the chat.

## Mail

**You need:** your mail address and, with most providers, an **app password**. That is an extra password for one program, which you create in your account at the provider.

1. Under *Email* choose your provider. Gmail, iCloud, GMX, WEB.DE, T-Online, mailbox.org, Fastmail and others are filled in. For any other you enter its IMAP and SMTP servers.
2. Enter the address and the app password, then choose *Connect*. Puck tries both directions and says what is wrong if one fails.
3. Add more mailboxes in the same way. Give each a name, such as "Work".

**Afterwards:** "What came in since yesterday that needs an answer?" Puck reads and drafts. It asks before every mail it sends.

**Outlook.com, Hotmail, Live and Microsoft 365:** Microsoft asks other programs for a sign-in on its own page, for private accounts [since September 2024](https://support.microsoft.com/en-us/office/modern-authentication-methods-now-needed-to-continue-syncing-outlook-email-in-non-microsoft-email-apps-c5d65390-9676-4763-b41f-d7986499a90d). For company and school accounts with Microsoft 365 it has [turned the password off as well](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online), and an administrator cannot allow it again. Puck signs in to mailboxes with a password only, so these refuse it. A company's own Exchange server may work: enter its servers by hand.

## Calendar

There are two ways:

- **An account, to read and write.** You need the address and an app password. iCloud, Nextcloud, Fastmail, GMX, WEB.DE and mailbox.org are filled in; any other CalDAV server works by its address. Puck can add, change and delete events. The last changes can be taken back.
- **A private link, to read only.** You need the secret iCal link of the calendar. The page says where Google, Outlook, iCloud and Fastmail have it. An `.ics` file works too.

To let Puck write in a **Google** calendar, use the connector under [Other services](#other-services).

**Afterwards:** "When do I have two free hours this week?" or "Move the dentist to Thursday."

## Contacts

**You need:** a `.vcf` file exported from your phone or computer, or a link to one. Then "write to Anna" finds the right address. Puck does not change your address book. People you tell it about go into a list of its own.

## Messengers {#messengers}

There are two different things.

**Talk to Puck from a chat app.** Puck answers as a bot in Telegram, Feishu, DingTalk or WeCom. You need a bot account there, which you create yourself. In the web app choose *Settings → Chat apps*; the card of each app lists the steps. Whoever writes to the bot first gets a code, and Puck answers only after you have approved it. [Chat apps](channels.md)

**Let Puck write to people from your own account,** on Signal for example. This needs a small service that speaks for that messenger and that you run yourself. Puck does not bring one. Puck asks before every message and names the messenger, the recipient and the whole text. [Messengers](messengers.md) says what such a service has to offer.

## Other services {#other-services}

Both the web app, under *Settings → Connections*, and the iPhone, under *Settings → Connectors*, have a list of services with a search. Examples:

- **Work:** Notion, Todoist, Google Calendar, Linear, Asana
- **Files:** Google Drive, Dropbox, Box
- **Messages and posts:** Gmail, Slack, Discord, Mastodon, Bluesky
- **Development:** GitHub, GitLab, Sentry
- **At home:** Home Assistant, Paperless-ngx, Audiobookshelf, Miniflux

What you need depends on the service, and its page tells you:

- **A sign-in** at the service, in most cases. That is all.
- **An app of your own** at Google, GitHub, Slack, Discord and a few more. You create it there once, the page lists the steps. For Google in the web app, your Puck must have an `https` address with a public name. On the iPhone it works with every server.
- **The address and a key** for what runs at home.

A service you sign in to is connected **for reading only** unless you choose *Also change and send*. Then Puck asks before each step that changes or sends something there.

A service that is not in the list can be added by its address when it offers an **MCP server**, a common way for programs to talk to assistants: [MCP servers](configuration.md#mcp-servers).

## Passwords for web sites

Puck can sign in to web sites with logins from a Bitwarden or Vaultwarden account of its own. You need to answer *yes* to the password vault in the installer. Puck asks before each use and never sees the password. Step by step: [Setting up the vault](../tresor/SETUP.md).

## Web search

Works without setting anything up. If searches fail often, choose another search service under *Settings → Connections → Web search*. Most of them want a key.

## Keep a service to yourself

At the top of *Connections*, and on the iPhone under *Settings → Sources*, you choose for each service and each group when Puck may read it: *Automatically*, *Only on request* or *Off*. Only on request keeps it out of routines, goals and the Feed. Messengers start that way. [What each choice means](app.md#what-puck-uses).

*Disconnect* removes a service from Puck. For an app password or a sign-in, also end the access at the provider.

What Puck may do with all of this, and when it asks: [What Puck can do, and what it may do](what-puck-can-do.md#what-puck-may-do).
