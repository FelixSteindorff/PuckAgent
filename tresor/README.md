# Tresor

A container beside Puck that opens a password manager while you approve it and hands out single logins for the site they were saved for. The model never sees a password.

**State:** setting it up, asking, approving and signing in work, in the server's own browser, with the web app on any computer. The iPhone app can approve too, with Face ID or Touch ID; that part has been tried in the simulator only, not yet on a real iPhone ([IPHONE.md](IPHONE.md)).

## How it works

- `bw serve`, Bitwarden's own program, runs inside the container on its loopback address, and only while the vault is open. It has no sign-in of its own, so nothing else can reach it.
- In front of it is the guard (`puck_tresor/`). Puck may ask it for an approval and, with one, for single logins and codes. It cannot open it.
- What you type and see in the web app is sealed in your browser for the guard. Puck passes it on without being able to read or change it, and so does a relay in between: not the master password, not the PIN, not which website it is about.
- Two networks: `tresor-inside` has Puck and the guard and no way out, `tresor-outside` has the guard alone and leads to the Bitwarden server. No port is published.
- Puck signs in to the guard with a key from a file that only root can read. Puck reads it before it becomes an ordinary user and closes its process to others, so a command the model runs cannot get at it.

## Set it up

In small steps, for whoever uses it: [SETUP.md](SETUP.md), [auf Deutsch](SETUP.de.md). With a Compose file of your own: [server/UPGRADE.md](../server/UPGRADE.md). In short:

You need Puck's web app over `https` or on `localhost`. Over plain `http` the browser offers no encryption; the page then says what to do: a domain, or a tunnel with `ssh -L`.

1. In your password manager, make an account for Puck alone. Share one collection with it, read-only, that holds only the logins Puck may use. Leave out your bank and your main mail account: whoever has your mail can reset your other passwords.
2. Run `sudo bash server/install.sh` and answer *yes* to the password vault. Without questions: `PUCK_TRESOR=yes`.
3. Run `sudo bash server/tresor-code.sh`. It shows a code that works once, for ten minutes.
4. In the web app under *Connections*, *Passwords*, type the code. This connects the browser and allows changes for 15 minutes.
5. Sign in with the address of the password manager and the account's e-mail and master password, and choose the collection. Bitwarden mails a code to new devices; with the account's API key (*Security*, *Keys*) none is needed.
6. Add a passkey, a PIN of at least six characters, or both. A passkey needs a name in the address, such as `puck.example.org` or `localhost`.

Every other browser you want to approve in is connected with a code of its own (steps 3 and 4), and so is an iPhone: in the app under *Connectors*, *Passwords*. Everything works with the keyboard and a screen reader, and none of it needs an iPhone.

The code, the PIN and the master password belong into that page only. Puck never asks for them in the chat.

## Approve

Ask Puck in the chat to sign in somewhere. A dialog comes up in every connected browser and on every paired iPhone with the website, Puck's reason and your own last message, and a warning when you did not name the website yourself. You choose for how long at most, and approve with the passkey, the PIN or on the iPhone with Face ID, or refuse. Other devices get a notification that names neither the website nor the reason.

- A yes counts for one task on one website. The next message is a new task.
- After a no, or no answer within ten minutes, Puck cannot ask again for this website in this task.
- One request at a time, ten a day.
- Only a message of yours sets it off: never a routine, a goal, a trigger, another device's task or unattended mode. After Puck read a mail, a file or other private data, you have to have named the website yourself. Puck's Sentinel enforces that, not the model.
- Five wrong PINs block the PIN, also over a restart. A passkey or a paired app still works and lifts the block; so does a new PIN, which takes a code from the server.
- *Approve in the web app* can be switched off at once. Only a paired app can approve then. Switching it on takes a code.
- *Lock now* is on the same page. *History* lists the last 200 events, without any password, PIN or code.
- *Remove* takes a browser, an app or a passkey off the list at once, from every connected browser and without a code: when a phone was stolen, nobody has one at hand. Adding takes a code. The list says when each was last used.
- So somebody with a stolen browser can be a nuisance: see requests, refuse them, lock, switch web approval off and take the others off the list. They cannot approve without the passkey or the PIN, add anything, change the account or the PIN, or switch web approval on again. The history names what was removed and by whom, and a code from the server puts everything right.

## Buying and deleting too

Puck can ask for a proof before it buys something or deletes something of yours for good ([Confirming by hand](../docs/sentinel.md#by-hand)). *Use the PIN and passkeys of the password vault* in Puck's settings lets the ones here count for that. The guard then checks a proof for exactly the text of that step (`/v1/confirm`), counts wrong PINs as always, writes *confirmed* into the history, and opens nothing. For that, Puck may ask which passkeys and phones there are, with their names (`/v1/means`). A yes for a login is none for a purchase, and the other way round: what is signed begins with other words, and a sealed PIN names the text it is for.

## What happens after your yes

Puck opens the sign-in page in its browser on the server, puts the login into the form and sends it, all in one step. A site that asks for the password or a one-time code on a second page gets it there.

- Puck asks the guard for exactly the address the form is on, and looks at it again in the moment of writing. A copy of the site at another address, plain `http`, a form of another site in a frame and the site's form inside another site's page get nothing. Neither does a form that sends to another site or puts the password into the web address.
- It has to be a real password field: visible, changeable, the only one of its form, and not one for a new password.
- Until the form is sent and the field is empty again, the browser reaches this site and no other. A site that goes on to a different address after signing in is opened again afterwards.
- Nobody looks at the page meanwhile: Puck reads nothing from it and takes no picture. The password is taken out of the field right after.
- When a page shows the password or the code in plain text, the model, the chat, the audit and the log get `[hidden]` instead, and there is no picture of that page, also not in the live view.

This works only while the commands Puck runs have a user of their own ([server/README.md](../server/README.md#commands-have-a-user-of-their-own)). Without that a command could read the password out of the browser, so Puck does not ask for a login at all and says why. The container from `server/install.sh` has it switched on. A plain `docker run`, an installation outside Docker and the browser of a phone do not have it: sign in yourself there.

Some sites want more than a login, such as a captcha or a yes in their own app. Then Puck hands you the browser.

## The master password

The guard needs it to open the vault after your yes. It is stored encrypted in the volume `puck_tresor-data`; the key is `server/tresor/guard/key`, outside of it. *Change password or account* replaces it, *Delete the stored password* removes it and signs the account out.

**Do not back up the volume and the key together.** Whoever has both has the logins, without your approval. Best leave `puck_tresor-data` out of the backup: setting it up again takes a few minutes. Another way out is always there: change the password of Puck's account in your password manager, or take the collection away from it.

## Rules

- Locked after every start, after 30 minutes without use and after 120 minutes at the latest. *Lock* works at once, also while something else is running, and ends Bitwarden's program.
- At most 30 logins and codes per approval, refused ones included.
- Only logins of the one collection you chose. Entries in the bin, with *Master password re-prompt* or with a hidden password are not handed out.
- A one-time code comes out as the finished code. Its secret stays in the container.
- The vault is synchronised again at most a minute before something is handed out. If that fails, nothing is.

### Which site a login fits

Only `https`. The port has to agree. A name that browsers would read as an IP address in disguise, a user name in the address and everything unreadable is refused. International names are compared in Punycode.

| In Bitwarden | Here |
|---|---|
| Default, Base domain | The same registrable domain by the [Public Suffix List](https://publicsuffix.org), including its private part: `me.github.io` and `you.github.io` are two sites. IP addresses and local names such as `nas.lan` only match whole. Companies' sister domains (Bitwarden's "equivalent domains") do not count. |
| Host | The same host and port. |
| Starts with | As in Bitwarden, but on the same host only: `https://shop.com` does not fit `https://shop.com.evil.com`. |
| Exact | The same address, letter by letter. |
| Regular expression | Never fits. |
| Never | Forbids that host and everything below it, even when another address of the entry would allow it. |

The default match detection you may have changed in Bitwarden's own apps is not known here; an entry without a setting counts as *Base domain*.

## What it does not protect from

- Whoever is root on the host gets the logins of the collection without any approval, and so does whoever has the volume together with the key file. The password is stored so that a yes of yours can open the vault; that is the price.
- The guard believes Puck about the page that is open. Somebody who has taken over Puck itself can use an approval for the website it was given for at any page address there, and can show you a false web page: the page you approve in comes from Puck's server. A paired iPhone app does not have that second weakness.
- The website itself has the password once it is typed in. A site that scrambles it before showing or sending it on cannot be caught at that.
- Whoever has your unlocked computer and your PIN can approve like you.
- A login that was handed out is known to Puck's process and to the browser it is typed into. Commands of the agent have another user and cannot look into either ([docs/sentinel.md](../docs/sentinel.md#commands-of-their-own-user)). A shop that was broken into gets the password like any other visitor's.
- The key between Puck and the guard crosses Docker's network in plain text. Only root on the host can listen there.

So give Puck a Bitwarden account of its own, share one collection with it, and leave out banking and your main mail account.

## Settings

In `server/.env`, kept by `install.sh`: `TRESOR_IDLE_MINUTES` (30), `TRESOR_MAX_MINUTES` (120), `TRESOR_PER_DAY` (10, by the time zone in `TZ`). After a change: `docker compose up -d` in `server/`.

For a server with a certificate authority of your own, put its certificate into `server/tresor/guard/ca.pem` and run `install.sh` again.

`install.sh` makes `server/tresor/`: `guard/key` (to what is stored), `guard/token` and `app/token` (what Puck signs in with). Only root and the guard's user can read them. If `guard/key` is lost or does not fit the volume, the guard says so and does not start: put it back, or remove the volume and set the vault up again.

To switch the vault off, run `install.sh` and answer *no*. Volume and key stay until you delete them.

## For an app that approves

The iPhone app is such an app ([IPHONE.md](IPHONE.md)). All of it is in `puck_proof/`, which the server uses too (nanomuse/confirm.py), and `puck_tresor/desk.py`; `web/src/tresor.ts`, `PuckTresorSeal.swift` and `tests/person.py` are three clients. `tests/examples.json` has fixed keys and messages with the bytes they must give; the guard, the web app and the iPhone app are tested against it.

- **The way there.** Through the hub, `tresor.status` and `tresor.person` ([docs/hub.md](../docs/hub.md)); in the web app `GET` and `POST /api/tresor`. The status has the guard's `id` and public `key` and whether something is `waiting`.
- **Sealing.** Per message a fresh P-256 key pair. ECDH with the guard's key, then HKDF-SHA256 with the info `puck-tresor-1`, the sender's and the guard's public key (65 bytes each, uncompressed) to 64 bytes: the first 32 seal the message with AES-256-GCM, the last 32 the answer. The message is `{key, nonce, data}` in base64url without padding. The guard takes each one once.
- **Pairing.** The same with the code as the salt (capitals and digits only) and `pair: true`, containing `{call: "pair", name}`. The answer has `client`, which every later message carries. Only the real guard can answer, so the app keeps its `key` from then on and never takes another one from Puck.
- **The key.** Within 15 minutes of the code: `{call: "change", what: "device", name, key}`, a P-256 public key as DER (SPKI). On the iPhone it is in the Secure Enclave, usable with Face ID or Touch ID only.
- **A request.** `{call: "state"}` gives the waiting `request` as a JSON text. The app shows it, and signs `puck-tresor-approve`, a line break, the minutes, a line break and that text word for word: ECDSA with SHA-256, DER. `{call: "decide", id, approve, minutes, proof: {kind: "device", id, signature}}`; a no needs no proof.
- **Removing.** `{call: "remove", kind, id}` with `devices`, `clients` or `passkeys`, without a code. A paired app is one entry in `devices` and one in `clients`, whose `device` is the first one's `id`; removing either removes both. `you` marks the entry of whoever asks.
- **Removed, or a new vault?** `code_needed` comes with `paired`: `false` means this guard has taken the app off its list, `true` that only the 15 minutes are over. A guard that was set up anew cannot read the message at all: `unreadable`.
- **Everything else.** `lock`, `history` and `web_off` need no code; `change` with `account`, `collection`, `pin`, `remove`, `web` or `forget` does. A refusal is `{error: code}`.

## Another password manager

`puck_tresor/provider.py` is all the guard needs from one.

## Bitwarden's program: source and licence

The image downloads Bitwarden CLI 2026.11.2 while it is built, from <https://github.com/bitwarden/clients/releases/tag/cli-v2026.11.2>, and checks it against the SHA-256 in the `Dockerfile` (x86-64 and arm64). It is the `bw-oss` build, without the parts under the Bitwarden License, and is licensed under the [GPL-3.0](https://github.com/bitwarden/clients/blob/main/LICENSE.txt). The other build, `bw-bit`, may not be used in production without an agreement with Bitwarden.

This repository does not contain the program and there is no ready-made image with it. If you pass an image on, the GPL's duties are yours, such as offering the source. Bitwarden is a trademark of Bitwarden Inc., which has nothing to do with this project.

The checksum notices a file that was changed later. It does not notice one that was already bad when the checksum was written down.

## Tests

```sh
cd tresor && pip install -e ".[dev]" && ruff check . && ruff format --check . && mypy && pytest
TRESOR_LIVE=1 pytest tests/live    # with Docker, about a minute
```

The live test starts the service of `server/docker-compose.yml` with a throwaway Vaultwarden and made-up accounts, and removes both.

## Last verified

2026-12-30: Bitwarden CLI 2026.11.2 (x86-64) with Vaultwarden 1.38.0: a code, signing in with the password and with the API key, the collection, a PIN, approving, a login, a one-time code, locking, a restart, deleting the password. In Chromium, against a password manager in memory: setting up, approving with a passkey (a simulated one) and with the PIN by keyboard alone, refusing. Not tested: bitwarden.com and bitwarden.eu, arm64, accounts with two-step login, a real security key, Orca, NVDA and VoiceOver.
