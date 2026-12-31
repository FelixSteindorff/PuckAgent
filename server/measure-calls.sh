#!/usr/bin/env bash
# How long Puck takes to answer on a call, with the models this Puck uses:
#
#   sudo bash server/measure-calls.sh [--turns 10] [--language de|en]
#
# Made-up questions in a chat of their own, which is deleted afterwards. A call that is on ends.
# The key to Puck goes from one container to the other and is not shown.
#
# It finds the two containers by their images, puck-app and puck-voice, whichever Compose file
# started them. Others are named with APP and VOICE: sudo APP=my-puck bash server/measure-calls.sh
set -euo pipefail
running() { docker ps --format '{{.Names}} {{.Image}}' | awk -v image="$1" '{n = split($2, part, "/"); sub(/[:@].*/, "", part[n])} part[n] == image {print $1}'; }
one() { # image, what was named, the variable
  local found="${2:-$(running "$1")}"
  [ -n "$found" ] || { echo "no container of $1 is running; name it with $3=" >&2; exit 1; }
  [ "$(wc -w <<<"$found")" = 1 ] || { echo "more than one container of $1: $(tr '\n' ' ' <<<"$found"); name one with $3=" >&2; exit 1; }
  printf %s "$found"
}
APP="$(one puck-app "${APP:-}" APP)"
VOICE="$(one puck-voice "${VOICE:-}" VOICE)"
# shellcheck disable=SC2016 # the variables are the container's
docker exec "$APP" sh -c 'printf %s "${NANOMUSE_SERVER_TOKEN:-$(cat "${NANOMUSE_DATA_DIR:-/data}/server_token")}"' |
  docker exec -i "$VOICE" python -m puck_voice.measure "http://$APP:8787" "$@"
