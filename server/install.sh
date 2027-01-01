#!/usr/bin/env bash
# Puck on a machine of your own: a fresh Debian or Ubuntu VM, 2 cores, 4 GB, 20 GB.
#
#   sudo bash server/install.sh
#
# Asks for your e-mail address, the model provider and, if you have one, a domain; installs Docker
# when it is missing; starts everything; signs the server in to its own relay. Run it again after
# `git pull` to update: it keeps every answer, key and all data. For a released version it downloads
# the ready images; when none fits the files here, it builds them on this machine and says why.
#
# Without questions, for scripts: PUCK_EMAIL, PUCK_LLM_URL, PUCK_LLM_MODEL, PUCK_LLM_KEY,
# PUCK_DOMAIN, PUCK_ADDRESS, PUCK_TRESOR and PUCK_VOICE (yes or no) in the environment and --yes.
# PUCK_BUILD=yes always builds here; PUCK_IMAGES names another place for the ready images.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
YES=0; case "${1:-}" in --yes) YES=1 ;; -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;; "") ;; *) echo "unknown option: $1 (try --help)" >&2; exit 2 ;; esac
say() { printf '%s\n' "$*"; }
die() { printf 'install: %s\n' "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "please run it with sudo"
umask 077

get() { [ -f "$2" ] && sed -n "s/^$1=//p" "$2" | head -1 || true; }
secret() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }
ask() { # VAR question default [silent]
  local answer="" preset="PUCK_$1"
  if [ -n "${!preset:-}" ]; then printf -v "$1" '%s' "${!preset}"; return; fi
  if [ "$YES" = 0 ]; then
    if [ -n "${4:-}" ]; then
      read -rsp "$2$([ -n "$3" ] && echo " [Enter keeps the current one]"): " answer; echo
    else read -rp "$2$([ -n "$3" ] && echo " [$3]"): " answer; fi
  fi
  printf -v "$1" '%s' "${answer:-$3}"
}

if ! docker compose version >/dev/null 2>&1; then
  say "Installing Docker…"
  command -v apt-get >/dev/null || die "Docker with the compose plugin is needed: https://docs.docker.com/engine/install/"
  export DEBIAN_FRONTEND=noninteractive
  apt-get -o DPkg::Lock::Timeout=600 update -qq; apt-get -o DPkg::Lock::Timeout=600 install -y -qq docker.io >/dev/null
  # Debian calls the plugin docker-compose, Ubuntu docker-compose-v2; the builder and the client have packages of their own
  for p in docker-cli docker-buildx docker-compose-v2 docker-compose; do
    docker compose version >/dev/null 2>&1 && [ "$p" != docker-buildx ] && continue
    apt-get -o DPkg::Lock::Timeout=600 install -y -qq "$p" >/dev/null 2>&1 || true
  done
  docker compose version >/dev/null 2>&1 || die "the compose plugin could not be installed: https://docs.docker.com/engine/install/"
fi
command -v curl >/dev/null || apt-get -o DPkg::Lock::Timeout=600 install -y -qq curl >/dev/null

say; say "Your e-mail address: with it you sign in on the phone and the computer. Nothing is sent"
say "to anybody; the sign-in code is printed on this machine unless you set up mail later."
ask EMAIL "E-mail" "$(get EMAIL .env)"
[[ "$EMAIL" == *@*.* ]] || die "an e-mail address is needed"
say; say "The model: any OpenAI-compatible address, such as https://openrouter.ai/api/v1 or your own"
say "Ollama at http://192.168.1.20:11434/v1. More providers can be added in the app later."
ask LLM_URL "Address" "$(get NANOMUSE_LLM_BASE_URL app.env)"
ask LLM_MODEL "Model" "$(get NANOMUSE_LLM_MODEL app.env)"
ask LLM_KEY "Key (empty for a server without one)" "$(get NANOMUSE_LLM_API_KEY app.env)" silent
say; say "A domain, if this machine is reachable from outside: <domain> and server.<domain> must point"
say "here. Leave it empty to use Puck in your own network or over your VPN."
ask DOMAIN "Domain" "$(get DOMAIN .env)"
say; say "The password vault: Puck signs in to websites with logins from a Bitwarden or Vaultwarden"
say "account of its own, each time only after you approve. See tresor/README.md."
case ",$(get COMPOSE_PROFILES .env)," in *,tresor,*) DEFAULT_TRESOR=yes ;; *) DEFAULT_TRESOR=no ;; esac
ask TRESOR "Password vault, yes or no" "$DEFAULT_TRESOR"
case "$TRESOR" in [YyJj1]*) TRESOR=yes ;; *) TRESOR=no ;; esac
say; say "Calls: you talk with Puck as on the phone. Takes about 0.75 GB on the disk and the UDP ports"
say "8800 to 8819. A browser needs https for the microphone, the Linux app does not. See README.md."
case ",$(get COMPOSE_PROFILES .env)," in *,voice,*) DEFAULT_VOICE=yes ;; *) DEFAULT_VOICE=no ;; esac
ask VOICE "Calls, yes or no" "$DEFAULT_VOICE"
case "$VOICE" in [YyJj1]*) VOICE=yes ;; *) VOICE=no ;; esac
DEFAULT_ADDRESS="$(get ADDRESS .env)"; [ -n "$DEFAULT_ADDRESS" ] || DEFAULT_ADDRESS="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')"
ADDRESS="${PUCK_ADDRESS:-$DEFAULT_ADDRESS}"; [ -n "$ADDRESS" ] || die "no network address found; set PUCK_ADDRESS"
APP_PORT="${PUCK_APP_PORT:-$(get APP_PORT .env)}"; APP_PORT="${APP_PORT:-8787}"
RELAY_PORT="${PUCK_RELAY_PORT:-$(get RELAY_PORT .env)}"; RELAY_PORT="${RELAY_PORT:-8790}"
if [ -n "$DOMAIN" ]; then WEB="https://$DOMAIN"; SERVER="https://server.$DOMAIN"; BIND=127.0.0.1; PROFILE=https
else WEB="http://$ADDRESS:$APP_PORT"; SERVER="http://$ADDRESS:$RELAY_PORT"; BIND="$ADDRESS"; PROFILE=; fi
[ "$TRESOR" = no ] || PROFILE="${PROFILE:+$PROFILE,}tresor"
[ "$VOICE" = no ] || PROFILE="${PROFILE:+$PROFILE,}voice"

TOKEN="$(get NANOMUSE_SERVER_TOKEN app.env)"; TOKEN="${TOKEN:-$(secret)}"
GATEWAY="$(get NANOMUSE_GATEWAY_KEY app.env)"; GATEWAY="${GATEWAY:-$(secret)}"
CLOUD_SECRET="$(get CLOUD_SECRET relay.env)"; CLOUD_SECRET="${CLOUD_SECRET:-$(secret)}"
ADMIN="$(get CLOUD_ADMIN_TOKEN relay.env)"; ADMIN="${ADMIN:-$(secret)}"
TRESOR_IDLE="$(get TRESOR_IDLE_MINUTES .env)"; TRESOR_MAX="$(get TRESOR_MAX_MINUTES .env)"; TRESOR_DAY="$(get TRESOR_PER_DAY .env)"
WITH_BROWSER="${PUCK_WITH_BROWSER:-$(get WITH_BROWSER .env)}"; WITH_BROWSER="${WITH_BROWSER:-1}"
VOICE_ADDRESS="${PUCK_VOICE_ADDRESS:-$(get VOICE_ADDRESS .env)}"
ZONE="$(cat /etc/timezone 2>/dev/null || readlink /etc/localtime | sed 's#.*/zoneinfo/##')"

cat > .env <<EOF
EMAIL=$EMAIL
DOMAIN=$DOMAIN
ADDRESS=$ADDRESS
BIND=$BIND
APP_PORT=$APP_PORT
RELAY_PORT=$RELAY_PORT
COMPOSE_PROFILES=$PROFILE
WITH_BROWSER=$WITH_BROWSER
TZ=${ZONE:-UTC}
TRESOR_IDLE_MINUTES=${TRESOR_IDLE:-30}
TRESOR_MAX_MINUTES=${TRESOR_MAX:-120}
TRESOR_PER_DAY=${TRESOR_DAY:-10}
VOICE_ADDRESS=$VOICE_ADDRESS
EOF
cat > app.env <<EOF
TZ=${ZONE:-UTC}
NANOMUSE_SERVER_TOKEN=$TOKEN
NANOMUSE_GATEWAY_KEY=$GATEWAY
NANOMUSE_SHARE_URL=$WEB
NANOMUSE_LLM_PROVIDER=openai
NANOMUSE_LLM_BASE_URL=$LLM_URL
NANOMUSE_LLM_MODEL=$LLM_MODEL
NANOMUSE_LLM_API_KEY=${LLM_KEY:-none}
NANOMUSE_HOST_ADDRESSES=$(ip -o -4 addr show scope global 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | paste -sd, -)
NANOMUSE_VOICE_URL=$([ "$VOICE" = no ] || echo http://voice:8791)
EOF
# Lines of your own below the mark survive an update: mail for the sign-in codes, more accounts.
MARK="# --- yours, kept on every update ---"
OWN="$( [ -f relay.env ] && sed "1,/^$MARK\$/d" relay.env || true)"
[ -n "$OWN" ] || OWN="# CODE_SENDER=smtp
# SMTP_HOST=
# SMTP_PORT=465
# SMTP_USER=
# SMTP_PASSWORD=
# SMTP_FROM=
# Notifications on an iPhone app you built yourself, see README.md:
# APNS_KEY_FILE=/apns/key.p8
# APNS_KEY_ID=
# APNS_TEAM_ID=
# APNS_TOPIC="
cat > relay.env <<EOF
TZ=${ZONE:-UTC}
PUBLIC_BASE=$SERVER
CLOUD_SECRET=$CLOUD_SECRET
CLOUD_ADMIN_TOKEN=$ADMIN
UPSTREAM_BASE=http://app:8787/models/v1
UPSTREAM_KEY=$GATEWAY
UPSTREAM_TIMEOUT_S=600
CLOUD_MODEL_ROLES=1
CLOUD_MODELS=[{"id":"puck","name":"Standard","upstream":"chat","recommended":true,"max_output_tokens":8192,"for":["chat"]}]
CLOUD_ANY_MODEL_MEMBERS=0
CLOUD_CATALOG=0
CLOUD_CATALOG_PROBE=0
CLOUD_MEDIA_ENABLED=0
SIGNUP_OPEN=0
ALLOWED_IDENTIFIERS=$EMAIL
RECORD_TURNS=0
GITHUB_COLLECT=0
CLOUD_GEOIP=0
CODE_SENDER=log
$MARK
$OWN
EOF
[ -f config.toml ] || cp config.toml.example config.toml
mkdir -p apns; chmod 755 apns; [ ! -f apns/key.p8 ] || chown 10001 apns/key.p8; chmod 644 config.toml   # the container's own user reads it; it holds no keys

# The vault's two files: what Puck signs in to it with, and the key to the stored master password.
# Only root and the vault's own user can read them; without its copy Puck knows of no vault.
mkdir -p tresor/app tresor/guard
if [ "$TRESOR" = yes ]; then
  [ -s tresor/guard/key ] || secret > tresor/guard/key
  [ -s tresor/guard/token ] || secret > tresor/guard/token
  cat tresor/guard/token > tresor/app/token
  chown -R 10002 tresor/guard; chmod 500 tresor/guard; chmod 400 tresor/guard/* tresor/app/token
else
  rm -f tresor/app/token
  docker compose --profile tresor rm -sf tresor >/dev/null 2>&1 || true
fi
[ "$VOICE" = yes ] || docker compose --profile voice rm -sf voice >/dev/null 2>&1 || true

# The ready images of a release carry the number of the source they were built from. One is taken only
# when that is the number of the files here (image-source.sh), whatever its name says.
IMAGES="${PUCK_IMAGES:-ghcr.io/felixsteindorff/puckagent}"
TAG="$(sed -n 's/^  "version": "\(.*\)",$/\1/p' ../nanomuse/version.json)_$(sed -n 's/^  "build": \([0-9]*\),$/\1/p' ../nanomuse/version.json)"
fits() { [ "$(docker image inspect -f '{{index .Config.Labels "puck.source"}}' "$1" 2>/dev/null)" = "$2" ]; }
own_files() { # Compose files of your own that may change what is built
  [ -n "${COMPOSE_FILE:-}" ] || compgen -G 'compose.y*ml' >/dev/null || compgen -G 'compose.override.y*ml' >/dev/null ||
    grep -qsE '^[^#]*(build|image)"?[[:space:]]*:' docker-compose.override.y*ml
}
ready() { # app, relay or voice: whether its ready image is here now, under the name in docker-compose.yml
  local name number from="$IMAGES/$1:$TAG" said size
  case "$1" in app) size=370 ;; relay) size=70 ;; *) size=180 ;; esac
  name="$(sed -n "s/^    image: \(puck-$1[^ ]*\)\$/\1/p" docker-compose.yml)"; number="$(bash image-source.sh "$1")"
  [ -n "$name" ] && [ -n "$number" ] || return 1
  if fits "$name" "$number"; then say "  $1: the ready image is here already"; return 0; fi
  # first a look at what it was built from, so that nothing large is downloaded for nothing
  if docker buildx version >/dev/null 2>&1; then
    if ! said="$(timeout 60 docker buildx imagetools inspect --format '{{json .Image}}' "$from" 2>&1)"; then
      if grep -qiE 'not found|manifest unknown|name unknown|denied|unauthorized' <<<"$said"; then say "  $1: there is no ready image of $TAG"
      else say "  $1: the ready images cannot be reached: $(tail -n 1 <<<"${said:-no answer in a minute}")"; fi
      return 1
    fi
    if ! grep -qF "$number" <<<"$said"; then say "  $1: the files here are not those of the ready image $TAG (changed, or between two versions)"; return 1; fi
  fi
  say "  $1: downloading the ready image, about $size MB…"
  if ! said="$(docker pull -q "$from" 2>&1)"; then say "  $1: the download failed: $(tail -n 1 <<<"$said")"; return 1; fi
  if ! fits "$from" "$number"; then
    say "  $1: the files here are not those of the ready image $TAG (changed, or between two versions)"
    docker image rm "$from" >/dev/null 2>&1 || true; return 1
  fi
  if [ "$1" = app ]; then   # the browser is Google's and is not in the image: this machine fetches it
    say "  $1: fetching the browser, about 350 MB…"   # quiet: a screen reader would read every bar
    docker build -q --build-arg "READY=$from" --build-arg WITH_BROWSER=1 -t "$name" .. >/dev/null || { say "  $1: the browser could not be added"; return 1; }
  else docker tag "$from" "$name"; fi
  docker image rm "$from" >/dev/null 2>&1 || true   # only this second name
  fits "$name" "$number"
}

say
if [[ "${PUCK_BUILD:-}" = [YyJj1]* ]] || own_files; then
  say "Building here$([[ "${PUCK_BUILD:-}" = [YyJj1]* ]] || echo ", because a Compose file of yours names images") and starting (the first time takes some minutes)…"
  docker compose up -d --build --remove-orphans
else
  say "Looking for the ready images of Puck $TAG…"
  BUILD=()
  if [ "$WITH_BROWSER" != 1 ]; then say "  app: without the browser there is no ready image"; BUILD+=(app)
  else ready app || BUILD+=(app); fi
  ready relay || BUILD+=(relay)
  [ "$VOICE" = no ] || ready voice || BUILD+=(voice)
  if [ "$TRESOR" = yes ]; then say "  tresor: always built here (tresor/README.md)"; BUILD+=(tresor); fi
  if [ ${#BUILD[@]} -gt 0 ]; then
    say "Building here: ${BUILD[*]} (the first time takes some minutes)…"
    docker compose build "${BUILD[@]}"
  fi
  say "Starting…"
  docker compose up -d --no-build --remove-orphans
fi
wait_for() { for _ in $(seq 90); do curl -fsS --max-time 3 "$1" >/dev/null 2>&1 && return 0; sleep 2; done; docker compose ps; die "$1 does not answer; see: docker compose logs $2"; }
wait_for "http://$BIND:$APP_PORT/api/health" app
wait_for "http://$BIND:$RELAY_PORT/healthz" relay

# The server is one of the account's devices: it signs in with a code from the relay's own log.
api() { curl -fsS --max-time 30 -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" "$@"; }
if ! api "http://$BIND:$APP_PORT/api/cloud" | grep -q '"signed_in": *true'; then
  if grep -q '^CODE_SENDER=\(smtp\|both\)' relay.env; then
    say "Sign the server in once: open the web app, Settings, Account."
  else
    api -X POST -d "{\"identifier\":\"$EMAIL\"}" "http://$BIND:$APP_PORT/api/cloud/code" >/dev/null
    CODE=""; for _ in $(seq 10); do CODE="$(docker compose logs --no-log-prefix --since 2m relay 2>&1 | sed -n 's/.*verification code for .*: *\([0-9]\{4,8\}\).*/\1/p' | tail -1)"; [ -n "$CODE" ] && break; sleep 1; done
    [ -n "$CODE" ] || die "no sign-in code in the relay's log"
    api -X POST -d "{\"identifier\":\"$EMAIL\",\"code\":\"$CODE\"}" "http://$BIND:$APP_PORT/api/cloud/verify" >/dev/null
  fi
fi

say; say "Puck is running."
say
say "Web app, with your key in the link. Keep it to yourself:"
say "  $WEB/#token=$TOKEN"
say "Server address for the iPhone and Linux apps:"
say "  $SERVER"
say "Sign in there with $EMAIL. The code is shown by:"
say "  sudo docker compose -f $PWD/docker-compose.yml logs --since 5m relay | grep code"
if [ "$TRESOR" = yes ]; then
  say "Password vault: open the web app, Connections, Passwords. The code it asks for is shown by:"
  say "  sudo bash $PWD/tresor-code.sh"
fi
