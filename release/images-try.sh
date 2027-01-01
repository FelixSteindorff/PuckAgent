#!/usr/bin/env bash
# Installs Puck with the ready images of this processor, as a person would, from a registry that
# runs here. After `release/images.sh build`, as root, on a THROWAWAY machine only: it installs Puck.
#
# Downloaded and not built, the web app, the relay and the sign-in work, the browser opens its
# window; changed files are built here, and so is everything when the registry is away; answers,
# keys and data stay.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
[ "$(id -u)" = 0 ] || { echo "as root, on a throwaway machine" >&2; exit 2; }
[ ! -e server/.env ] || { echo "Puck is installed here already" >&2; exit 2; }
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0="$PWD"
export PUCK_IMAGES=localhost:5000/puck PUCK_EMAIL=person@example.org PUCK_LLM_URL=http://127.0.0.1:9/v1 PUCK_LLM_MODEL=none PUCK_VOICE=yes
TAG="$(python3 scripts/version.py tag)"
LOG="$(mktemp)"
CHANGED=cloud/nanomuse_cloud/__init__.py
step() { printf '\n=== %s\n' "$*"; }
fail() { printf 'FAILED: %s\n' "$*" >&2; exit 1; }
install() { bash server/install.sh --yes 2>&1 | tee "$LOG" | grep --line-buffered -vE '^#|^ *$|#token='; grep -q '^Puck is running' "$LOG" || fail "not running"; }
said() { grep -qF -- "$1" "$LOG" || fail "install.sh did not say: $1"; }
quiet() { ! grep -qF -- "$1" "$LOG" || fail "install.sh said: $1"; }
number() { docker image inspect -f '{{index .Config.Labels "puck.source"}}' "$1"; }
# all but the machine's addresses: every network Docker makes adds one
kept() { cat server/.env server/app.env server/relay.env server/config.toml | grep -v '^NANOMUSE_HOST_ADDRESSES=' | sha256sum; }
c() { docker compose -f server/docker-compose.yml "$@"; }
signed_in() { curl -fsS -H "Authorization: Bearer $(sed -n 's/^NANOMUSE_SERVER_TOKEN=//p' server/app.env)" "$(sed -n 's/^NANOMUSE_SHARE_URL=//p' server/app.env)/api/cloud" | grep '"signed_in": *true' >/dev/null || fail "not signed in"; }

step "no image published yet"
docker run -d --name puck-try-registry -p 127.0.0.1:5000:5000 registry:2 >/dev/null
for _ in $(seq 30); do curl -fsS http://localhost:5000/v2/ >/dev/null 2>&1 && break; sleep 1; done
release/images.sh upload "$(docker version --format '{{.Server.Arch}}')" >/dev/null
docker buildx imagetools inspect "$PUCK_IMAGES/app:$TAG" >/dev/null 2>&1 && fail "a draft has the name of a release"
release/images.sh publish >/dev/null

step "first installation"
install
for s in app relay voice; do said "$s: downloading the ready image"; done
quiet "Building here"; signed_in
for s in app relay; do [ "$(number "puck-$s:$TAG")" = "$(bash server/image-source.sh $s)" ] || fail "$s has the wrong number"; done
# what runs is what was downloaded, not something with the same name
[ "$(docker inspect -f '{{.Image}}' "$(c ps -q relay)")" = "$(docker image inspect -f '{{.Id}}' "puck-relay:$TAG")" ] || fail "another relay runs"
KEPT="$(kept)"

step "the browser opens its window"
docker run --rm -i --cap-drop ALL --security-opt no-new-privileges:true --entrypoint python "puck-app:$TAG" - <<'PY'
import asyncio
from pathlib import Path

from nanomuse.config import load_settings
from nanomuse.tools.browser_backends import PlaywrightBackend


async def main() -> None:
    settings = load_settings()
    assert settings.browser.enabled
    browser = PlaywrightBackend(Path("/workspace/browser-profile"), headless=settings.browser.headless)
    await browser.ensure()
    print(await browser.evaluate("() => navigator.userAgent"))
    assert await browser.screenshot()
    await browser.close()


asyncio.run(main())
PY

step "again, nothing changed"
install
for s in app relay voice; do said "$s: the ready image is here already"; done
quiet "Building here"; signed_in; [ "$(kept)" = "$KEPT" ] || fail "an answer or a key changed"

step "a change of one's own"
printf '\n# a change\n' >> "$CHANGED"
install
said "relay: the files here are not those of the ready image"; said "Building here: relay ("; quiet "relay: downloading"
[ -z "$(number "puck-relay:$TAG")" ] || fail "a build of one's own carries the number of a ready image"
c exec -T relay sh -c 'tail -n 1 /usr/local/lib/python3.12/site-packages/nanomuse_cloud/__init__.py' | grep -x '# a change' >/dev/null || fail "the change does not run"
signed_in; [ "$(kept)" = "$KEPT" ] || fail "an answer or a key changed"

step "the registry is away"
docker stop puck-try-registry >/dev/null
install
said "relay: the ready images cannot be reached"; said "Building here: relay ("

step "back to the files of the release"
docker start puck-try-registry >/dev/null; git checkout -q -- "$CHANGED"
for _ in $(seq 30); do curl -fsS http://localhost:5000/v2/ >/dev/null 2>&1 && break; sleep 1; done
install
said "relay: downloading the ready image"; quiet "Building here"; signed_in; [ "$(kept)" = "$KEPT" ] || fail "an answer or a key changed"

printf '\nall right\n'
