# Puck server

## Purpose

Runs Puck on one machine: the agent with its web app (`app`) and the relay the phone and the computers sign in to (`relay`). With a domain, `caddy` adds HTTPS.

## Install and update

`sudo bash server/install.sh`. To update: `git pull`, then the same command again. It keeps your answers, keys and data. `--help` lists the variables for an installation without questions.

Puck already runs with a Compose file of your own? [UPGRADE.md](UPGRADE.md) moves it in two steps, with a backup and the way back.

### Ready images

A released version comes with images that GitHub built from it, for x64 and arm64. `install.sh` downloads them instead of building, and says for each service what it does. An image carries the number of the source it was made from, and it is taken only when `image-source.sh` finds the same number for the files in this folder. The name alone is never enough.

Built on your machine as before, with the reason in the output:

- something in the files of that service was changed or added, or the checkout is between two versions, as test builds are
- the registry, `ghcr.io`, does not answer or has no image for this version or processor
- the password vault, always: Bitwarden's program comes from Bitwarden ([why](../tresor/README.md#bitwardens-program-source-and-licence))
- the app without its browser (`PUCK_WITH_BROWSER=0`)
- a `docker-compose.override.yml` of yours names an image or a build, or you ask for it: `sudo PUCK_BUILD=yes bash server/install.sh`

The browser is Google's Chrome, which nobody else may pass on. It is not in the image: your machine fetches it, about 350 MB, and adds it to the app. A Compose file of your own, used without `install.sh`, is not touched by any of this.

Licences and where the source of everything inside is: `docker run --rm --entrypoint cat puck-relay:<tag> /usr/share/doc/puck/SOURCES.md`.

### Going back

The images carry version and build, `puck-app:1.1.0_18` for example. The ones from before stay until you remove them (`docker image rm`), so going back is: put the old tag into `docker-compose.yml`, then `docker compose up -d --no-build`. Newer data may not fit an older version, so keep a backup.

## Commands have a user of their own

What the agent runs (commands, Python, programs of connectors) is a user of its own in the container and cannot read Puck's data or its browser ([docs/sentinel.md](../docs/sentinel.md#commands-of-their-own-user)). The first start after the update sets the permissions and moves the browser's sign-ins from the files to the data volume. It says so in the log when something could not be changed. Later starts change nothing.

A workspace of your own folder instead of the volume: files the agent makes there belong to the user id 1500, with the group id 1500 allowed to write.

To go back to a version from before this separation (1.1.0 up to build 22), or to turn it off. The tag is the version you go back to:

```sh
cd server && docker compose stop app
docker run --rm --user 0:0 --entrypoint sh -v puck_app-data:/data -v puck_app-files:/workspace puck-app:1.1.0_18 -c \
  'chown -R 1000:1000 /data /workspace; cd /data && [ ! -d browser-profile ] || { rm -rf /workspace/browser-profile; mv browser-profile /workspace/; }'
```

Then put the old tag into `docker-compose.yml`, or `environment: {NANOMUSE_COMMANDS_AS: ""}` for `app` into a `docker-compose.override.yml`, and `docker compose up -d --no-build`.

## Commands and the home network

In a new installation what the agent runs reaches the internet, but no device in your network, not this machine and not the relay ([docs/sentinel.md](../docs/sentinel.md#commands-and-the-home-network)). Puck itself still reaches the model, your mail server and your connections.

An installation from before stays as it is: commands reach your network, and the log and *Settings → Safety* in the web app say so. To change that, add this to `config.toml`, then run `docker compose restart app`:

```toml
[network]
guard_commands = true
commands_may_reach = []
```

Look first whether something the agent runs needs a device at home. That is also true for connectors and MCP servers with a `command`, which run in the container. Release those by address, such as `["192.168.1.20:8123"]`; names do not work there. With `guard_commands = false` everything stays as it was, and the note is gone.

With the switch on, a command that needs no network gets none at all, and Puck asks less often for it in a chat that holds private data ([docs/sentinel.md](../docs/sentinel.md#commands-without-the-network)). What a command leaves running in the background then ends with the command.

The rules need `NET_ADMIN` and `SETPCAP` in `cap_add`, as in `docker-compose.yml`. Puck gives both up right after the start. Without them no command runs once the switch is on. With `network_mode: host` the rules would be set on the machine itself, for the user id 1500 and the group id 1501 there, and stay until it restarts.

## Ports

- 8787: web app
- 8790: relay, the server address for the apps
- 80 and 443: only with a domain
- 8800 to 8819, UDP: only with calls, on every address of the machine

Without a domain the connection is plain HTTP. Use that in your own network or over a VPN only, never open to the internet.

## Dependencies

Docker with the compose plugin (installed when missing), a language model with an OpenAI-compatible address, and internet access while installing and updating.

## Settings

- `config.toml`: the agent. All options are in `config/config.example.toml`.
- The browser runs with a window on a virtual screen. For the headless one, which takes less memory, add `environment: {NANOMUSE_BROWSER_HEADLESS: "1"}` to `app` in a `docker-compose.override.yml` ([docs](../docs/browser.md#headless-or-with-a-window)).
- `app.env`: model and keys of the app. `.env`: addresses and ports.
- `relay.env`: the relay. Lines below "yours, kept on every update" stay. More accounts: `ALLOWED_IDENTIFIERS=me@example.org,you@example.org`. Mail for the sign-in codes: `CODE_SENDER=smtp` and the `SMTP_` lines.

The three `env` files hold keys. Do not share them and do not commit them.

## Sign-in code

Until mail is set up, the code is in the relay's log: `sudo docker compose -f server/docker-compose.yml logs --since 5m relay | grep code`

## Notifications on the iPhone

Apple only takes notifications from whoever built the app. For an app you built yourself:

1. In your Apple developer account under Keys, make a key for "Apple Push Notifications service" and download the `.p8` file.
2. Save it as `server/apns/key.p8`.
3. In `relay.env`, below "yours", set `APNS_KEY_FILE=/apns/key.p8`, `APNS_KEY_ID`, `APNS_TEAM_ID` and `APNS_TOPIC` (the app's bundle id), and run `install.sh` again.
4. The app asks after you sign in whether the server may notify you. To change it later: Settings, Background & notifications, Notifications from the server.

If the app comes from somebody else, that person's relay can wake the phone: set `PUSH_GATEWAY` to its address. It only learns the phone's token and the kind of message, never a text.

## Passwords

Puck can ask you whether it may use a login from a Bitwarden or Vaultwarden account of its own. Off by default: answer *yes* in `install.sh`, then `sudo bash server/tresor-code.sh` shows the code that the web app asks for under *Connections*, *Passwords*. After your yes it signs in for you in its own browser and never sees the password. This needs [commands with a user of their own](#commands-have-a-user-of-their-own), which is how the server is set up. Step by step: [tresor/SETUP.md](../tresor/SETUP.md), [auf Deutsch](../tresor/SETUP.de.md). Rules and limits: [tresor/README.md](../tresor/README.md).

## Calls

Talking with Puck as on the phone. Off by default: answer *yes* in `install.sh`, then choose under *Models* what recognises speech and what reads aloud. It takes about 0.75 GB for the image, 65 to 125 MB of memory and the UDP ports 8800 to 8819. Addresses, limits and `measure-calls.sh`, which tells how long an answer takes: [docs/self-hosting.md](../docs/self-hosting.md#calls).

## Backup

Stop with `docker compose stop`, then save this folder and the volumes `puck_app-data`, `puck_app-files` and `puck_relay-data`.

With the password vault: leave out the volume `puck_tresor-data`. Together with the key in `server/tresor/` it gives your logins to whoever has the backup.

## Remove

`docker compose down` stops Puck and keeps the data. `docker compose down -v` also deletes all data for good.

## Last verified

2026-12-29 on Debian 13 and Ubuntu 26.04: first installation, web app, signing in a second device, chat through the relay, refusal of an unknown address; on Debian also a second run and a restart of the machine. 2026-12-30 on Fedora 45 with SELinux, in a throwaway folder: all three services start, commands run apart, going back and forward again. There also: commands kept out of the home network, over IPv4, IPv6 and names (`tests/image_apart_check.sh`), and the app and the relay started from this folder's Compose file with it on and off. Not tested yet: a domain with HTTPS, mail for the codes, Podman or Docker without root rights with that rule.

2027-01-01 on a fresh Debian 13 with Docker 26.1, on x64 and, emulated, on arm64: ready images from a registry on the same machine, `ghcr.io` itself not yet. First installation, sign-in, the browser with its window, a second run, changed files, a registry that is away. On x64 also an update from 1.1.0, built there, with calls and the vault, and back to it with answers, keys and data kept. The images of 1.2.0 have been on `ghcr.io` since the same day and answer there without signing in; an installation with them has not been tried.

## CHANGELOG

- 2027-01-01: Ready images for a released version, `image-source.sh`. `PUCK_WITH_BROWSER` is kept on an update.
- 2026-12-31: Calls, `measure-calls.sh`.
- 2026-12-30: Commands stay out of the home network in new installations.
- 2026-12-30: `UPGRADE.md` for installations with a Compose file of their own.
- 2026-12-30: The password vault, `tresor-code.sh`. Commands of the agent with a user of their own. The mounted files are readable where SELinux runs.
- 2026-12-29: First version.
