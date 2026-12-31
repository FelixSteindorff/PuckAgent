#!/usr/bin/env bash
# Shows a one-time code for the password vault: type it into Puck's web app under Connections,
# Passwords, never into the chat. It is good for ten minutes and is written to no log.
#
#   sudo bash server/tresor-code.sh
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
[ "$(id -u)" = 0 ] || { echo "please run it with sudo" >&2; exit 1; }
exec docker compose exec -T tresor python -m puck_tresor.pair
