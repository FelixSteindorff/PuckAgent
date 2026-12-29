# Puck server

## Purpose

Runs Puck on one machine: the agent with its web app (`app`) and the relay the phone and the computers sign in to (`relay`). With a domain, `caddy` adds HTTPS.

## Install and update

`sudo bash server/install.sh`. To update: `git pull`, then the same command again. It keeps your answers, keys and data. `--help` lists the variables for an installation without questions.

## Ports

- 8787: web app
- 8790: relay, the server address for the apps
- 80 and 443: only with a domain

Without a domain the connection is plain HTTP. Use that in your own network or over a VPN only, never open to the internet.

## Dependencies

Docker with the compose plugin (installed when missing), a language model with an OpenAI-compatible address, and internet access while building.

## Settings

- `config.toml`: the agent. All options are in `config/config.example.toml`.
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

## Backup

Stop with `docker compose stop`, then save this folder and the volumes `puck_app-data`, `puck_app-files` and `puck_relay-data`.

## Remove

`docker compose down` stops Puck and keeps the data. `docker compose down -v` also deletes all data for good.

## Last verified

2026-12-29 on Debian 13 and Ubuntu 26.04: first installation, web app, signing in a second device, chat through the relay, refusal of an unknown address; on Debian also a second run and a restart of the machine. Not tested yet: a domain with HTTPS, mail for the codes.

## CHANGELOG

- 2026-12-29: First version.
