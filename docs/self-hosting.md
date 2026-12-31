# Run Puck yourself

Puck is one agent on your own devices, and nothing in it has to go through a server of ours. **The usual way is `sudo bash server/install.sh`**, which sets up the agent, its web app and the relay together ([server/README.md](../server/README.md)). This page describes the parts one by one, for those who want only some of them.

| | What you run | What it gives you |
|---|---|---|
| [1. No server, your own key](#_1-no-server-your-own-key) | nothing | the app talks to a model provider directly, on that device alone; the iPhone app needs a server |
| [2. Your own relay](#_2-your-own-relay) | Puck Server on a small VPS or a home server | your own accounts, sign-in codes, hub and conversation sync; nothing about your account goes to anybody else |
| [3. A runtime of your own](#_3-a-runtime-of-your-own-for-the-web-app) | the Python runtime in Docker | the web app and the hands on a computer that is always on |

## 1. No server, your own key

Put a key of your own in the app: Alibaba Model Studio (百炼) inside mainland China, OpenRouter or any OpenAI-compatible endpoint elsewhere. The model requests then go from your device directly to that provider. If you are signed in to a server, its relay also handles your account and hub traffic, and the apps upload own-key turns to its account record when recording is enabled. Conversation sync is separate, as described in [privacy.md](privacy.md). [own-key.md](own-key.md) has the steps for every app. Nothing to install, nothing to keep running.

## 2. Your own relay

Puck Server is the relay the devices meet on: sign-in by e-mail or phone, the account's models through one OpenAI-compatible endpoint, the hub the devices meet on, conversation sync, a web console at `/app` and an admin page at `/app/admin/`. It is one Python service and one SQLite file, in this repository under [`cloud/`](../cloud/README.md), and it runs the same on a server of yours.

A relay on a private network (Tailscale, WireGuard, a home LAN), and how to point the runtimes at it, is [private-relay.md](private-relay.md).

### What you need

- **A machine.** A VPS with 1 vCPU and 1 GB of memory is enough for a family; the relay idles at a few tens of megabytes and the model work happens at the provider. Such a server costs on the order of ¥30–60 a month inside mainland China or US$4–6 outside it, from any provider; the relay does not care which. A home server or a spare laptop works for a LAN-only relay.
- **A domain** pointing at the machine (an A record), with ports 80 and 443 reachable. Caddy, which runs next to the relay, fetches and renews the Let's Encrypt certificate on its own. Skip this for a LAN-only relay.
- **A model provider key.** The relay spends *your* money on *your* provider: everyone who signs in on your relay is billed to that key, at the provider's prices, within the limit you set per account (`ALLOWANCE_CNY`, 0 for none; `SIGNUP_OPEN`, `SIGNUP_PER_DOMAIN_DAY`, `SIGNUP_DOMAIN_BLOCK`, members in `ALLOWED_IDENTIFIERS`; [cloud/README.md](../cloud/README.md#settings)). Without a key, sign-in and the hub work and chat does not.
- **Docker** with the compose plugin, and `curl`.

### In one command

```bash
git clone https://github.com/FelixSteindorff/PuckAgent.git && cd PuckAgent
bash scripts/self-host.sh
```

The script asks five things: the domain (or `local`), an e-mail for Let's Encrypt, how sign-in codes go out, the provider's URL and key, the admin password. It writes `cloud/.env` with a fresh random `CLOUD_SECRET`, starts `docker compose`, waits for `/healthz` and prints the console and admin URLs. Running it again keeps the secrets and the accounts and only re-asks, with the current values as defaults. For this machine only, no domain and no TLS:

```bash
bash scripts/self-host.sh --local          # this machine only: http://127.0.0.1:8787, codes in the relay's log
bash scripts/self-host.sh --local --bind 0.0.0.0   # the phones on the same network too: the URLs carry this machine's LAN address
```

With `--bind 0.0.0.0` the relay listens on every interface and the script looks up the machine's LAN address (`192.168.1.20`, say) for `PUBLIC_BASE` and the URLs it prints, since that is the address the phones reach it at; when it cannot find one it says so and falls back to `127.0.0.1`. `--bind` with one address (a Tailscale address, for instance) publishes the port on that address only and uses it as given. Running the script again with another `--bind` moves the URLs along.

By hand instead of the script: `cd cloud && cp .env.example .env`, fill in `CLOUD_DOMAIN`, `PUBLIC_BASE`, `ACME_EMAIL`, `CLOUD_SECRET`, `CLOUD_ADMIN_TOKEN`, `UPSTREAM_KEY` and the sender settings, then `docker compose up -d`; or, without Caddy, `docker compose -f docker-compose.yml -f docker-compose.local.yml up -d`, with `RELAY_BIND=0.0.0.0` (or the machine's address) and `PUBLIC_BASE=http://<that address>:8787` in `cloud/.env` when other machines are to reach it. The relay runs as uid 10001 inside its container, and `cloud/data`, the bind-mounted data directory, must belong to that uid on the host: `mkdir -p data && sudo chown -R 10001:10001 data` before the first start, and once more when upgrading from a relay whose image ran as root (the script does this for you; a relay that cannot write the directory says so at start and stops).

Chat may use a different OpenAI-compatible provider while pictures and clips stay on
Model Studio: put the chat endpoint and key in `UPSTREAM_BASE` / `UPSTREAM_KEY`, and
the Model Studio native endpoint and key in `DASHSCOPE_BASE` / `DASHSCOPE_KEY`.
`DASHSCOPE_KEY` falls back to `UPSTREAM_KEY` when it is empty. If the change replaces
the chat menu, `CLOUD_MODEL_ALIASES` can map ids saved by existing clients to a model
in `CLOUD_MODELS`, for example `{"old-chat-model":"new-chat-model"}`.

### Sign-in codes

After `--local`, the script prints a *Codes* command that starts with `cd cloud &&`. Copy it from the repository root; it includes both compose files used for the local relay.

A code goes out every time someone signs in. `CODE_SENDER` says how:

- `log`: printed to the relay's log only (`cd cloud && docker compose logs relay` shows `verification code for …`). Fine for a family: you read the code out. This is what `--local` uses.
- `smtp`: by e-mail through a mailbox you own (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`). Any mailbox with SMTP works; a free one is enough for a few people.
- `aliyun`: by SMS to mainland China numbers through Alibaba Cloud: 号码认证服务 by default (`ALIYUN_SMS_API=dypns`, its ready-made templates), or 短信服务 with a signed template of your own (`ALIYUN_SMS_API=dysms`); the variables are in `cloud/.env.example`. `both` uses SMTP for addresses and Aliyun for numbers. SMS reaches mainland numbers only; everyone else signs in by e-mail. The sign-in pages speak of phone numbers only with `aliyun` or `both`.

### The admin page

`https://<your domain>/app/admin/` with the admin password (`CLOUD_ADMIN_TOKEN` in `cloud/.env`): the accounts, what each has spent, allowance and membership, the devices on the hub, the relay's own health. The same data is behind `/v1/admin/*` for scripts ([cloud/README.md](../cloud/README.md#operating)).

### Pointing the apps at it

No app has a server built in: each asks for the address of yours. The devices of one account must all point at the same relay; the hub and the conversations live there.

- **Android** (0.1.38). *Use a different server* under the sign-in form takes the relay's address; *Check* asks its `/healthz` and shows the version, *Use this server* keeps the address across launches. `https://` is required outside your own network; plain `http://` is accepted for a private address (`10.x`, `172.16-31.x`, `192.168.x`, `localhost`, a `.local` or `.ts.net` name). Settings → Account shows the server with *Change*, which signs the phone out first ([android.md](android.md)).
- **iPhone / iPad.** The same link on the sign-in sheet, with the same rules.
- **Puck Desktop.** The relay is the `baseURL` of the plugin's cloud row. Add this to `cordis.patch.yml` in the desktop's profile, `~/.nanomuse/desktop/profiles/nanomuse/` (`%USERPROFILE%\.nanomuse\desktop\profiles\nanomuse\` on Windows; `NANOMUSE_DESKTOP_HOME` moves it), and restart the app:

  ```yaml
  - id: nanomuse-cloud
    name: dsh-nanomuse/cloud
    config:
      baseURL: https://cloud.example.com
      deviceName: ''
      statePath: ''
  ```

  Setting `NANOMUSE_CLOUD_URL=https://cloud.example.com` in the environment the app starts in does the same without editing the file ([desktop.md](desktop.md)).
- **The terminal runtime and the hosted web app** (`nanomuse …`, the root `docker-compose.yml`): `NANOMUSE_CLOUD_BASE_URL=https://cloud.example.com` in the environment or `.env`, or `[cloud] base_url` in `config/config.toml` ([configuration.md](configuration.md)).
- **The web console** is the relay's own `/app` (`https://<your domain>/app/`) and needs no pointing.

### Updating

```bash
cd PuckAgent && git pull
bash scripts/self-host.sh        # Enter through the questions; secrets and accounts are kept
# or: cd cloud && docker compose up -d --build
```

The database schema migrates forward on start. Read the release notes before a jump of several versions; the relay's version is in `GET /healthz`.

### Backing up

The relay stores account data in `cloud/data/cloud.db` (SQLite), uses `CLOUD_SECRET` in `cloud/.env`, and keeps recorded media in `MEDIA_DIR` (by default, `blobs/` beside the database). Back up all three to restore the account data and its media. The database is useless without the secret (the identifiers are hashed and encrypted with it, and so is a sign-in code still waiting to be used, which is only six digits), and the secret is useless without the database; back them up together, and never rotate the secret unless you mean to start over:

```bash
cd cloud && docker compose exec -T relay python - > cloud-$(date -u +%Y%m%d).db <<'EOF'
import os, shutil, sqlite3, sys
src = sqlite3.connect("/srv/nanomuse-cloud/data/cloud.db")
dst = sqlite3.connect("/tmp/backup.db")
src.backup(dst)
dst.close(); src.close()
with open("/tmp/backup.db", "rb") as f:
    shutil.copyfileobj(f, sys.stdout.buffer)
os.remove("/tmp/backup.db")
EOF
```

The copy is taken with SQLite's own backup API inside the running container (the image has no `sqlite3` command) and streamed out, so it is consistent while the relay keeps writing and lands as a file of yours, outside the data directory that belongs to uid 10001. A plain `cp data/cloud.db` is not consistent: under WAL the newest writes sit in `cloud.db-wal`, and a copy of the main file alone misses them.

The command above backs up the database. Keep copies of `CLOUD_SECRET` and the files under `MEDIA_DIR` alongside it.

Caddy's certificates live in the `caddy_data` volume and are fetched again if lost.

The scheduled backup in `cloud/deploy/nanomuse-hk/backup.sh` requires Python 3 and
`flock` on the host. Before copying, it checks the space available to an ordinary
user on both the database and backup filesystems. Each needs at least twice the
combined database and WAL size, plus 5 GiB for the running service. Concurrent
runs are refused. A failed capacity check stops the job before copying or
retention cleanup and reports the required and available bytes in the journal.
Provide more space or review recovery points before trying again; the check does
not remove backups and cannot reserve space against other writers. The manual
command above does not run this preflight check.

### What your relay stores

The relay keeps hashed and encrypted identifiers, per-request counts and prices, and the devices on the hub. It keeps no full copy of model requests and replies unless you set `RECORD_TURNS=1`; then it also takes the turns signed-in apps made with their own model keys. In earlier versions the copy was on unless switched off: a relay that never set `RECORD_TURNS` adds nothing to it after the update, and what is there stays until its owner deletes it under *Data controls*. Pictures, audio and clips, those of synced chats too, are stored under `MEDIA_DIR`. The conversation-sync switch controls the separate cross-device chat copy. Nothing is collected to train models. The full list, and what each switch does, is [privacy.md](privacy.md); as the operator you are the one it now describes.

## 3. A runtime of your own, for the web app

The phone and the desktop carry their own agent. The web app does not; it talks to the Python runtime. You can run that runtime on a machine of your own, in Docker, and open the web app on it from any browser:

```bash
cp .env.example .env && $EDITOR .env      # a model key, NANOMUSE_SERVER_TOKEN; NANOMUSE_CLOUD_BASE_URL for your own relay
nanomuse config init                      # or copy config/config.example.toml to config/config.toml
docker compose up -d app                  # the web app on http://<host>:8787, the URL with its token in the logs
```

If your local relay already uses port 8787, put `NANOMUSE_RUNTIME_PORT=8788` in the root `.env` before starting the app, then open it on port 8788. This changes the app's host port only; the container still listens on 8787. See [deployment.md](deployment.md#docker).

The container sees only its data volume and `./workspace`; capabilities are dropped. Keeping it running, a published image for arm64, and reaching it from outside your network are in [deployment.md](deployment.md). The runtime signs in to a relay like any other device (yours, from section 2, if you set `NANOMUSE_CLOUD_BASE_URL`), and then the phone can hand it tasks over the hub like a computer that is always on ([every-device.md](every-device.md)).

### The relay and the runtime in one command

When both live on the same machine, the script starts both and prints their addresses:

```bash
bash scripts/self-host.sh --local --with-runtime                # relay on 8787, web app on 8788
bash scripts/self-host.sh --local --with-runtime --runtime-port 9000   # another port for the web app
```

It writes `config/config.toml` from the example when that file is missing, because the container cannot start without it: a missing host file is mounted as a directory and the start fails with *not a directory*. If that has already happened, check that directory first, then use `sudo rmdir -- config/config.toml` if it is empty and run the script again. It also puts two lines in the root `.env` when they are not there yet: `NANOMUSE_SERVER_TOKEN`, so the web app's link stays the same across restarts, and `NANOMUSE_CLOUD_BASE_URL=http://relay:8787`. It never overwrites a value you set yourself. The relay's own settings stay in `cloud/.env`; back the two files up together.

`http://relay:8787` is the relay's name on the docker network the two containers share. That is why the runtime reaches the relay even under `--local` (where the relay publishes nothing but loopback) and on a server with a domain (where a round trip through the public name would need hairpin NAT on the router). Signing in on the runtime's page is also what gives it a model key: the relay is one more OpenAI-compatible provider to it, within the account's allowance, so the runtime's `.env` needs no key of its own.

To update, `git pull` and run the same command: both images are rebuilt and everything they keep stays put: `cloud/data` for the relay, the `nanomuse-data` volume for the runtime. The script never removes either; a `docker compose down -v` typed by hand at the repository root still deletes the runtime's volume.

The runtime listens on loopback by default, including when the relay has a domain. Its HTTP port is not covered by the relay’s Caddy TLS setup. Use an SSH tunnel or a TLS reverse proxy for remote access; `--local --bind 0.0.0.0` explicitly publishes both ports on the LAN. If the runtime cannot be created, joined to the relay network or started, the script fails and leaves the relay running.

## 4. Calls {#calls}

[Calls with Puck](app.md#calls) need one more container, `puck-voice`. It carries the sound between your device and Puck and notices when a sentence is over. It has no key, keeps nothing and asks nobody on the internet. Without it everything else stays as it is.

**With `server/install.sh`:** run it again and answer *yes* to *Calls*, or `PUCK_VOICE=yes sudo -E bash server/install.sh --yes`. Then choose under *Models* what recognises speech and what reads aloud.

What it needs:

| | |
|---|---|
| Disk | about 0.75 GB for the image |
| Memory | about 65 MB without a call, 125 MB with two; the limit is 1 GB |
| Ports | **UDP 8800 to 8819** on the server, reachable from your devices. A call takes one of them. Nothing else is published |
| Address | the web app over `https`, because browsers give a page no microphone otherwise. The Linux app also works with `http` at home |

At home and over a VPN that is all. From outside without a VPN the UDP ports have to be let through by the router and the firewall. A reverse proxy passes the web app but never the sound. A relay for networks that block UDP (TURN) is not there yet.

**A firewall that keeps containers out of the home network** does not have to be opened for calls, as long as answers may pass. The device speaks first, and what the voice service sends goes back the same way. A call then begins about half a second later, and so does one that goes on after a lost connection. To save that, allow new UDP from the voice container's address with the source ports 8800 to 8819, and nothing else.

The devices look for the sound at the address under which they opened Puck. If a proxy on another machine answers there, or the name does not lead to this server, write the server's own address into `server/.env`, for example `VOICE_ADDRESS=192.168.1.20`. Several addresses or names go with commas. Then run `docker compose up -d` in `server/`.

**With a Compose file of your own:** take the service `voice` from [server/docker-compose.yml](https://github.com/FelixSteindorff/PuckAgent/blob/puck/server/docker-compose.yml) and give Puck's container `NANOMUSE_VOICE_URL=http://voice:8791`. The port range has to be the same inside and outside, and in `net.ipv4.ip_local_port_range`. Do not publish port 8791: it has no password.

**How long an answer takes** depends on the models. `sudo bash server/measure-calls.sh` calls Puck, asks ten made-up questions with Puck's own voice and prints for each when the end of the sentence was noticed, when its words were ready, when the model began and when the first sound came. It shows no key, and it deletes its chat afterwards. It works with a Compose file of your own too and needs nothing else from the folder: it finds the containers by their images, `puck-app` and `puck-voice`. If yours are called something else, name the containers: `sudo APP=my-puck VOICE=my-voice bash measure-calls.sh`.

**To turn it off**, run `install.sh` again and answer *no*.
