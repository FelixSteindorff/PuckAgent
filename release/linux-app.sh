#!/usr/bin/env bash
# Builds the Linux app and installs it for the current user, next to earlier versions.
#   release/linux-app.sh                   the build in nanomuse/version.json, e.g. 1.1.0+18
#   release/linux-app.sh --use <name>      go back to an installed version
# A Puck that is running notices the new one and offers to restart.
# Needs Node 22+, pnpm and uv. Your data stays where it is (~/.nanomuse).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; HOME_DIR="${PUCK_APP_DIR:-$HOME/.local/opt/puck}"
use() { ln -sfn "$1" "$HOME_DIR/current"; echo "Active: $1. Restart Puck: a running one says so itself within a minute."; }
if [ "${1:-}" = --use ]; then [ -d "$HOME_DIR/${2:?name missing}" ] || { echo "not installed: $2" >&2; exit 1; }; use "$2"; exit; fi
python3 "$ROOT/scripts/version.py" --check >&2; python3 "$ROOT/scripts/version.py" for linux
NAME="$(python3 "$ROOT/scripts/version.py" package)"
[ -e "$HOME_DIR/$NAME" ] && { echo "$HOME_DIR/$NAME exists already; the next build is scripts/version.py build" >&2; exit 1; }

(cd "$ROOT/harness/dsh-nanomuse" && pnpm install --frozen-lockfile && pnpm typecheck && pnpm build)
# the runtime for the hands, bundled with its own Python
VENV="$(mktemp -d)"; UV_PYTHON_DOWNLOADS=automatic uv venv -q --python 3.12 "$VENV"
(cd "$ROOT" && uv pip install -q --python "$VENV/bin/python" -e ".[hands]" pyinstaller &&
  "$VENV/bin/python" scripts/desktop-app/build-runtime.py --check --target harness/desktop/runtime)
rm -rf "$VENV"
[ -x "$ROOT/harness/desktop/runtime/nanomuse" ] || { echo "the runtime was not built" >&2; exit 1; }
cd "$ROOT/harness/desktop"
npm ci; npm run prepare-dsh; npm run dist:dir
APP="$(ls -d dist/linux*-unpacked | head -1)"
node scripts/smoke.mjs --app "$APP"

mkdir -p "$HOME_DIR" "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/1024x1024/apps"
cp -a "$APP" "$HOME_DIR/$NAME"
cp resources/app-icon.png "$HOME/.local/share/icons/hicolor/1024x1024/apps/puck.png"
# a link of the thin app (linux-preview.sh) goes; writing through it would hit that program
[ ! -L "$HOME/.local/bin/puck" ] || rm -f "$HOME/.local/bin/puck"
cat > "$HOME/.local/bin/puck" <<EOF
#!/bin/sh
# Accessibility on, so that screen readers can read the window.
unset NO_AT_BRIDGE
export ACCESSIBILITY_ENABLED=1
exec "$HOME_DIR/current/nanomuse-desktop" --force-renderer-accessibility "\$@"
EOF
chmod +x "$HOME/.local/bin/puck"
cat > "$HOME/.local/share/applications/puck.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Puck
GenericName=AI assistant
GenericName[de]=KI-Assistent
Exec=$HOME/.local/bin/puck %U
Icon=puck
Terminal=false
Categories=Utility;
StartupWMClass=nanomuse-desktop
EOF
use "$NAME"
