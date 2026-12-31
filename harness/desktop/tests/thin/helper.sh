#!/usr/bin/env bash
# helper.mjs with a screen, a D-Bus, an accessibility bus, folders and a list of processes of its own.
# Needs the repository's .venv, Xvfb, dbus, at-spi2-core, bubblewrap, xdotool and python3 with gi.
#   bash tests/thin/helper.sh [--app <built app>]
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ -z "${PUCK_HELPER_INNER:-}" ]; then
  WORK="$(mktemp -d /tmp/ph-XXXXXX)"; mkdir -m 700 "$WORK/run"; mkdir "$WORK/home"
  trap 'rm -rf "$WORK"' EXIT
  env -u WAYLAND_DISPLAY -u DBUS_SESSION_BUS_ADDRESS -u AT_SPI_BUS_ADDRESS -u SSH_AUTH_SOCK -u NO_AT_BRIDGE \
    PUCK_HELPER_INNER=1 TMPDIR="$WORK" HOME="$WORK/home" XDG_RUNTIME_DIR="$WORK/run" XDG_CONFIG_HOME="$WORK/home/.config" ATSPI_DBUS_IMPLEMENTATION=dbus-daemon \
    bwrap --dev-bind / / --unshare-pid --proc /proc --die-with-parent \
    xvfb-run -a -n "$((900 + $$ % 700))" dbus-run-session -- bash tests/thin/helper.sh "$@" 2>&1 |
    { grep --line-buffered -v "dbus-daemon\|xdg-desktop-portal\|control socket\|discover_other\|fuse\|^$" || true; }
  exit "${PIPESTATUS[0]}"
fi
/usr/libexec/at-spi-bus-launcher --launch-immediately 2>/dev/null &
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
sleep 1
AT_SPI_BUS_ADDRESS="$(gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus --method org.a11y.Bus.GetAddress | sed "s/^('//;s/',)$//")"
export PUCK_TREE_BUS="$AT_SPI_BUS_ADDRESS"
DBUS_SESSION_BUS_ADDRESS="$AT_SPI_BUS_ADDRESS" /usr/libexec/at-spi2-registryd 2>/dev/null &
sleep 1
# PUCK_WM=marco: with the window manager of a desktop, which has its own mind about the focus
[ -z "${PUCK_WM:-}" ] || { "$PUCK_WM" 2>/dev/null & sleep 1; }
node tests/thin/helper.mjs "$@"
