#!/usr/bin/env bash
# What Orca would find in the thin app: a throwaway server, a screen of its own (Xvfb), a D-Bus and an
# accessibility bus of its own. Nothing of the person's session is touched. Not a replacement for a
# person with Orca. Needs Xvfb, dbus, at-spi2-core, xdotool and python3 with gi.
#   NANOMUSE_BIN=/path/to/nanomuse bash tests/thin/orca.sh [built app]
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -z "${PUCK_ORCA_INNER:-}" ]; then
  BIN="$(command -v "${NANOMUSE_BIN:-nanomuse}")" || { echo "set NANOMUSE_BIN to a nanomuse runtime" >&2; exit 1; }
  WORK="$(mktemp -d /tmp/po-XXXXXX)"; mkdir -m 700 "$WORK/run"; mkdir "$WORK/home" "$WORK/data" "$WORK/ws" "$WORK/app"
  trap 'rm -rf "$WORK"' EXIT
  # a screen number of its own: two runs of `xvfb-run -a` at once can end up on the same screen
  env -u AT_SPI_BUS_ADDRESS -u WAYLAND_DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u NO_AT_BRIDGE \
    PUCK_ORCA_INNER=1 BIN="$BIN" WORK="$WORK" HOME="$WORK/home" XDG_RUNTIME_DIR="$WORK/run" XDG_CONFIG_HOME="$WORK/home/.config" \
    NANOMUSE_DATA_DIR="$WORK/data" NANOMUSE_WORKSPACE="$WORK/ws" PUCK_PREVIEW_HOME="$WORK/app" PUCK_APP_HOME="$WORK/app" ATSPI_DBUS_IMPLEMENTATION=dbus-daemon \
    LANG=de_DE.UTF-8 LC_ALL=de_DE.UTF-8 LANGUAGE=de \
    xvfb-run -a -n "$((200 + $$ % 700))" dbus-run-session -- bash tests/thin/orca.sh "$@" 2>&1 | { grep --line-buffered -v "dbus-daemon\|xdg-desktop-portal\|control socket\|^$" || true; }
  exit
fi
PORT="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
(cd "$HOME" && exec "$BIN" serve --no-qr --no-auth --host 127.0.0.1 --port "$PORT") >"$WORK/server.log" 2>&1 & SERVER=$!
/usr/libexec/at-spi-bus-launcher --launch-immediately 2>/dev/null &
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
for _ in $(seq 60); do curl -sf "http://127.0.0.1:$PORT/api/health" >/dev/null && break; sleep 0.5; done
# the registry by hand: its activation is blocked in a private session on some systems
BUS="$(gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus --method org.a11y.Bus.GetAddress | sed "s/^('//;s/',)$//")"
DBUS_SESSION_BUS_ADDRESS="$BUS" AT_SPI_BUS_ADDRESS="$BUS" /usr/libexec/at-spi2-registryd 2>/dev/null &
sleep 1
if [ $# -gt 0 ]; then APP=("$1"); else APP=("$(node -p 'require("electron")' | tail -n 1)" out/thin/main.js); fi
APP+=(--ozone-platform=x11)
python3 tests/thin/orca.py online "http://127.0.0.1:$PORT/" "${APP[@]}"
kill "$SERVER"; wait "$SERVER" || true
python3 tests/thin/orca.py offline "http://127.0.0.1:$PORT/" "${APP[@]}"
