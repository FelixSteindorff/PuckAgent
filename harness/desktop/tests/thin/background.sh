#!/usr/bin/env bash
# background.mjs with a screen, a D-Bus, folders and a list of processes of its own, so that neither
# the notifications nor a running Puck of the person take part. Needs Xvfb, dbus, bubblewrap,
# xdotool, zenity and python3 with gi.
#   bash tests/thin/background.sh [--app <built app>]
set -euo pipefail
cd "$(dirname "$0")/../.."
WORK="$(mktemp -d /tmp/pb-XXXXXX)"; mkdir -m 700 "$WORK/run"; mkdir "$WORK/home"
trap 'rm -rf "$WORK"' EXIT
env -u WAYLAND_DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u AT_SPI_BUS_ADDRESS -u SSH_AUTH_SOCK \
  TMPDIR="$WORK" HOME="$WORK/home" XDG_RUNTIME_DIR="$WORK/run" XDG_CONFIG_HOME="$WORK/home/.config" ATSPI_DBUS_IMPLEMENTATION=dbus-daemon \
  bwrap --dev-bind / / --unshare-pid --proc /proc --die-with-parent \
  xvfb-run -a -n "$((200 + $(date +%s) % 700))" dbus-run-session -- node tests/thin/background.mjs "$@" 2>&1 |
  { grep --line-buffered -v "dbus-daemon\|xdg-desktop-portal\|control socket\|discover_other\|fuse\|^$" || true; }
