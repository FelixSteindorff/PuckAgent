# Moving your own installation

## Purpose

For somebody who runs Puck with a Compose file of their own, not the one `server/install.sh` uses, and comes from a version up to 1.1.0 build 22. (With `install.sh`: `git pull`, then run it again. It does all of this.)

There are two steps, and each works without the other coming after it:

1. **Commands with a user of their own.** What the agent runs can no longer read Puck's keys or its browser.
2. **The password vault** (Tresor). Puck signs in to websites after your approval. It needs step 1.

Do step 1, use Puck for some days, then decide about step 2. Your own Compose file stays as it is: each step is one more file beside it, and one line in `.env` that names it. Going back means shortening that line.

## What is added

| | Step 1 | Step 2 |
|---|---|---|
| User | the container starts as root, and Puck itself goes on as user 1000 as before; commands run as user 1500 | the vault runs as user 10002 |
| Rights | `cap_add: SETUID, SETGID, KILL`; everything else stays dropped | none |
| Network | nothing | `tresor-inside` between Puck and the vault, without a way out; `tresor-outside` for the vault alone |
| Volumes | none new; the browser's sign-ins move from `/workspace` to `/data` | `tresor-data` |
| Key files | none | `tresor/guard/key`, `tresor/guard/token`, `tresor/app/token` |
| Ports | nothing | nothing |

## Before you start

You need a shell on the server with the right to use Docker, a checkout of this repository, and about 4 GB of free disk space. Type all commands in the folder of your own Compose file.

The commands assume that Puck's service is called `app` and that its data is mounted at `/data` and its files at `/workspace`. If your service has another name, use it in the commands and in both files below. This shows what is mounted:

```sh
docker compose config app
```

Look for five things in that output:

- `network_mode`: with `host` step 1 works, step 2 does not. Give the service a normal network first.
- `entrypoint`: remove a line of your own. The image's own start does the separation.
- `read_only: true`: then `/run`, `/tmp`, `/home/muse` and `/home/agent` have to be writable. See [A read-only container](#a-read-only-container).
- `pids_limit`: at least 1024, or none.
- `security_opt`: with `no-new-privileges` there already, leave the `security_opt` line out of `puck-apart.yml` below. Compose 2.26 refuses the same entry in two files (`array items must be unique`); newer versions take it.

Set these for the shell you work in. `REPO` is the folder of the checkout. `SERVICES` are the services you usually start, with a space between them, or nothing for all of them:

```sh
REPO=/opt/puck/src
APP=app
SERVICES=""
```

<!-- run: names -->
```sh
C="$(docker compose ps -aq "$APP")"
OLD=puck-app:before
NEW=puck-app:apart
echo "Puck's container: ${C:?not found, is this the right folder?}"
```

If you open a new shell in between, set them again.

### Keep the old version

The version that runs now gets a name of its own, so that no build can overwrite it:

<!-- run: keep -->
```sh
docker tag "$(docker inspect -f '{{.Image}}' "$C")" "$OLD"
docker image inspect -f 'kept: {{.Id}}' "$OLD"
```

### Build the new version

It takes some minutes, and Puck goes on running. Leave out `--build-arg WITH_BROWSER=1` if yours has no browser.

```sh
docker build --build-arg WITH_BROWSER=1 -t "$NEW" "$REPO"
```

### Save everything

Puck stands still from here to the end of step 1, usually a few minutes. The backup holds your keys and sign-ins: keep it as safe as the server itself.

<!-- run: save -->
```sh
docker compose stop
install -d -m 700 before
cp -a docker-compose.yml before/
[ ! -f .env ] || cp -a .env before/
docker run --rm --user 0:0 --security-opt label=disable --volumes-from "$C":ro \
  -v "$PWD/before:/before" --entrypoint sh "$OLD" -euc '
  umask 077
  tar -czf /before/puck.tar.gz -C / data workspace
  tar -tzf /before/puck.tar.gz | wc -l'
```

The last line is the number of saved files and folders. It must not be 0. If you have an override file, a `config.toml` or other files beside the Compose file, copy them to `before/` too.

## Step 1: commands with a user of their own

Everything in Puck's two folders has to belong to Puck, that is user 1000. The new container has no right to change that by itself. This lists what does not:

<!-- run: owners -->
```sh
docker run --rm --user 0:0 --security-opt label=disable --volumes-from "$C":ro \
  --entrypoint find "$OLD" /data /workspace -xdev ! -user 1000
```

No output: go on. Otherwise this gives those files to Puck. If the workspace is a folder of yours that other people or programs use too, look at the list first:

<!-- run: own -->
```sh
docker run --rm --user 0:0 --security-opt label=disable --volumes-from "$C" \
  --entrypoint find "$OLD" /data /workspace -xdev ! -user 1000 -exec chown -h 1000:1000 {} +
```

Save this as `puck-apart.yml` beside your Compose file:

<!-- file: puck-apart.yml -->
```yaml
# Step 1 of server/UPGRADE.md: commands with a user of their own
services:
  app:
    image: puck-app:apart
    # root only for the first moment, then Puck is the ordinary user "muse" again
    user: "0:0"
    environment:
      NANOMUSE_RUN_AS: muse
    security_opt: ["no-new-privileges:true"]
    cap_drop: [ALL]
    # to become the two users, and to stop what the commands started
    cap_add: [SETUID, SETGID, KILL]
```

Another service with the same image and the same volumes, such as `daemon`, needs the same lines: copy the block and change the name.

Now name the file in `.env`. Three things to change first, if they fit you:

- Your own file has another name, such as `compose.yaml`: write that one.
- You have a `docker-compose.override.yml`: put it between the two names, because Compose no longer finds it by itself.
- `.env` has a `COMPOSE_FILE` line already: add `:puck-apart.yml` at its end by hand instead, and take only that off again when you go back.

<!-- run: step1 -->
```sh
printf '\nCOMPOSE_FILE=docker-compose.yml:puck-apart.yml\n' >> .env
docker compose config -q
docker compose up -d --no-build $SERVICES
```

### Is it right?

<!-- run: check1 -->
```sh
docker compose ps "$APP"
docker compose logs --since 5m "$APP" | grep "commands of their own user" || echo "no complaints"
docker compose exec -T -u muse "$APP" sh -c 'grep ^Uid /proc/[0-9]*/status' | sort -k2n | awk '{print $2}' | uniq -c
```

- The state is `healthy` after about half a minute.
- The second command says `no complaints`. Otherwise it names the files that still belong to somebody else.
- The third one counts processes by user. `0` are the start and the helper, `1000` is Puck.

Then in the chat, ask Puck to run the command `id -u`. The answer has to be **1500**. If it is 1000, the separation is off. Try a website you were signed in to, a file and a connector as well.

### What is different from now on

- `docker compose exec app` is root now, but a root without the right to open Puck's `/data`. Add `-u muse`, in your own scripts and cron lines too: `docker compose exec -u muse app nanomuse --help`.
- If the workspace is a folder of yours: files the agent's commands make belong to user and group 1500. To change them from outside, use `sudo` or join a group with the number 1500.
- Commands no longer see `/data`, except for the programs of connectors and the skills. If a script of yours reads something else there, put a copy into the workspace.
- `pip install --user` and the like go to the agent's own home, `/home/agent`. It is empty again with every new container, as `/home/muse` was.

### If you like: commands stay out of your home network

Not part of the step, and without it commands reach your network as before; the log says so. To keep them on the internet only, add two rights in `puck-apart.yml`. Puck needs them for its first moment and then gives them up:

```yaml
    cap_add: [SETUID, SETGID, KILL, NET_ADMIN, SETPCAP]
```

Then add this to Puck's `config.toml` and start it with `docker compose up -d --no-build`:

```toml
[network]
guard_commands = true
commands_may_reach = []
```

What to look at before, and how to release a device: [README.md](README.md#commands-and-the-home-network). If the machine has a public address, add it to Puck's environment as `NANOMUSE_HOST_ADDRESSES`, with commas between several; `install.sh` does that by itself. Do not use it with `network_mode: host`.

### Back to before step 1

This keeps what was added in the meantime. It gives the files back to user 1000 and puts the browser's sign-ins where the old version looks for them:

<!-- run: back1 -->
```sh
C="$(docker compose ps -aq "$APP")"
docker compose stop
docker run --rm --user 0:0 --security-opt label=disable --volumes-from "$C" --entrypoint sh "$OLD" -c '
  chown -hR 1000:1000 /data /workspace
  if [ -d /data/browser-profile ]; then
    rm -rf /workspace/browser-profile
    mv /data/browser-profile /workspace/browser-profile
  fi'
sed -i '/^COMPOSE_FILE=/d' .env
docker compose up -d --no-build $SERVICES
```

The old Compose file names the old image. If you built the new one under that same name, put `puck-app:before` there. If you had a `COMPOSE_FILE` line before, write it back.

Going forward again later is step 1 from the beginning, with a new backup.

To keep the new version and only switch the separation off, for example to look for an error: do the same, but instead of deleting the `COMPOSE_FILE` line add `NANOMUSE_COMMANDS_AS: ""` under `environment` in `puck-apart.yml`. Puck then signs in nowhere with a saved login.

### If going back does not work either: the backup

This deletes what Puck has now and puts back the state of the backup:

<!-- run: restore -->
```sh
C="$(docker compose ps -aq "$APP")"
docker compose stop
docker run --rm --user 0:0 --security-opt label=disable --volumes-from "$C" \
  -v "$PWD/before:/before:ro" --entrypoint sh "$OLD" -c '
  tar -tzf /before/puck.tar.gz >/dev/null || exit 1
  find /data /workspace -mindepth 1 -xdev -delete
  tar -xzpf /before/puck.tar.gz -C /'
sed -i '/^COMPOSE_FILE=/d' .env
docker compose up -d --no-build $SERVICES
```

## Step 2: the password vault

Only when step 1 is right, that is when `id -u` in the chat says 1500. Puck needs an address with `https`, or a tunnel to `localhost`: over plain `http` a browser cannot encrypt what you type.

Build the vault. It downloads Bitwarden's program from Bitwarden and checks it ([source and licence](../tresor/README.md#bitwardens-program-source-and-licence)). Do not pass the image on:

```sh
docker build -t puck-tresor "$REPO/tresor"
```

Make the key files, as root. `key` opens the stored master password, `token` is what Puck signs in to the vault with:

<!-- run: keys -->
```sh
sudo sh -eu <<'EOF'
umask 077
mkdir -p tresor/guard tresor/app
[ -s tresor/guard/key ] || od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > tresor/guard/key
[ -s tresor/guard/token ] || od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > tresor/guard/token
cat tresor/guard/token > tresor/app/token
chown -R 10002 tresor/guard
chown -R 0 tresor/app
chmod 500 tresor/guard
chmod 400 tresor/guard/* tresor/app/token
EOF
```

If your password manager has a certificate from an authority of your own, copy the authority's certificate to `tresor/guard/ca.pem` before the `chown` lines, or run the block again afterwards.

Save this as `puck-tresor.yml`:

<!-- file: puck-tresor.yml -->
```yaml
# Step 2 of server/UPGRADE.md: the password vault. Needs puck-apart.yml before it
services:
  app:
    # "default" is the network Compose makes by itself. The networks your own file names stay
    networks: [default, tresor-inside]
    volumes: ["./tresor/app:/run/tresor:ro,z"]
  tresor:
    image: puck-tresor
    pull_policy: never
    restart: unless-stopped
    environment:
      TRESOR_IDLE_MINUTES: "30"
      TRESOR_MAX_MINUTES: "120"
      TRESOR_PER_DAY: "10"
      TZ: "UTC"
    networks: [tresor-inside, tresor-outside]
    volumes:
      - tresor-data:/data
      - ./tresor/guard:/run/tresor:ro,z
    read_only: true
    tmpfs: ["/tmp:size=16m,mode=1777"]
    security_opt: ["no-new-privileges:true"]
    cap_drop: [ALL]
    pids_limit: 128
    # both the same: nothing of it is swapped to disk
    mem_limit: 768m
    memswap_limit: 768m
    ulimits: {core: 0}
networks:
  tresor-inside:
    internal: true
  tresor-outside:
volumes:
  tresor-data:
```

Add the file to the line in `.env` and start:

<!-- run: step2 -->
```sh
sed -i '/^COMPOSE_FILE=/s/$/:puck-tresor.yml/' .env
docker compose up -d --no-build $SERVICES
docker compose up -d --no-build tresor
```

### Is it right?

<!-- run: check2 -->
```sh
docker compose ps tresor
docker compose exec -T tresor python -m puck_tresor.pair
```

- The state is `healthy` after about half a minute.
- The second command shows a code. It works once, for ten minutes. Get a new one with the same command whenever a page asks for a *code from the server*. The page itself names `server/tresor-code.sh`, which belongs to `install.sh`; yours is this command.
- In the web app under *Connections* there is now an entry *Passwords*.

How to go on from here, step by step for the person who uses Puck: [tresor/SETUP.md](../tresor/SETUP.md).

### Backup from now on

Leave the volume `tresor-data` and the folder `tresor/` out of your backup, or at least never keep both in the same one. Together they open the logins without your approval. Setting the vault up again takes a few minutes.

### Back to before step 2

Puck forgets nothing but the vault:

<!-- run: back2 -->
```sh
docker compose rm -sf tresor
sed -i '/^COMPOSE_FILE=/s/:puck-tresor.yml$//' .env
docker compose up -d --no-build $SERVICES
```

Volume and keys stay, so step 2 can be switched on again with the line in `.env` alone. To remove the vault for good, first use *Delete the stored password* in the web app, then:

<!-- run: gone2 -->
```sh
docker volume ls -q | grep 'tresor-data$'
sudo rm -r tresor
```

Remove the volume that the first line names with `docker volume rm`. Afterwards take the shared collection away from Puck's account in your password manager.

To go back to before step 1 as well, do this first and [the way back of step 1](#back-to-before-step-1) after it.

## Later: the vault confirms buying and deleting

A newer version can let the vault's PIN, passkeys and phones confirm [buying and deleting for good](../docs/sentinel.md#by-hand). It comes in three parts, and the order counts, because nothing is confirmed by a part that does not know the others:

1. **The vault and Puck, together.** With `install.sh`: `git pull`, then run it again. With files of your own: build both images as above and `docker compose up -d --no-build` for both. The volume `tresor-data` and the key files stay, so every connected browser and phone stays connected. Nothing changes for anybody yet.
2. **The apps.** Update the iPhone app and the Linux app on every device that is to say yes, and connect each once to the vault, with a code.
3. **Switching it on**, in the web app under *Settings*, *Sentinel*. As a trial, have something small deleted for good, such as a test contact, with a yes on every device. That costs nothing, a purchase would.

An app from before this cannot confirm once the vault does. A vault from before this does not offer the switch.

**Back.** Use *No longer use the password vault for this* **before** anything is set back to an older version. Then set up a PIN or Face ID in the same place again, if you want one: what was there before is gone. In the wrong order it goes like this:

- Only the vault is older again: buying and deleting stay locked until it is up to date again.
- Puck is older again: it does not know that the vault was in charge, and a plain yes is enough. Up to date again, it goes on with the vault.
- The vault is gone or lost: `nanomuse confirm reset` in Puck's container, as the user Puck runs as, then restart it. A plain yes is enough until something is set up again.

## A read-only container

With `read_only: true` in your own file, add this to `app` in `puck-apart.yml`:

<!-- file: puck-read-only.yml -->
```yaml
services:
  app:
    tmpfs:
      - /run:mode=755
      - /tmp:mode=1777
      - /home/muse:uid=1000,gid=1000,mode=700
      - /home/agent:uid=1500,gid=1500,mode=2770
```

## When something is wrong

- **The container starts again and again, and the log says `cannot close /data`.** A folder there belongs to another user. Stop it and do the `chown` of step 1.
- **`Operation not permitted` at the start.** `cap_add` is missing, or a later file or your own one sets another `user`. `docker compose config app` shows what counts in the end.
- **`id -u` says 1000.** `NANOMUSE_RUN_AS` or `user: "0:0"` did not arrive, or `NANOMUSE_COMMANDS_AS` is set and empty.
- **Every command fails with `no command runs`.** `guard_commands` is on, and the container lacks `NET_ADMIN` or `SETPCAP`. The message names what is missing.
- **A command or a connector no longer reaches a device at home.** Release its address under `commands_may_reach`.
- **A website wants a new sign-in.** Look whether `/data/browser-profile` is there. The first start moves it; the log says when that failed.
- **No entry *Passwords* in the web app.** `tresor/app/token` is missing or empty, or Puck was not started again after it was made.
- **The vault does not start.** `docker compose logs tresor` says why, for example that `guard/key` does not fit the volume.

## Last verified

2026-12-30 on Fedora 45 with SELinux, from 1.1.0 build 21 to the state after build 22: `tests/image_upgrade_check.py` takes the commands and files out of this page and plays them through on a throwaway installation made from the repository's own `docker-compose.yml`, with a workspace folder, a browser with a cookie, files, a connector's program, a second service and a file that belongs to root. Step 1, back, step 1 again and the backup; step 1 and 2 with a throwaway Vaultwarden, up to an approval with a PIN, and both back. The read-only container was tried by itself.

Not tested: the move to the vault confirming buying and deleting, in containers; another server than one with x86-64, Docker without root rights, Podman, a reverse proxy in front, `NANOMUSE_COMMANDS_AS: ""` in this setting, the optional rule for the home network with `network_mode: host`.
