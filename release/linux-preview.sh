#!/usr/bin/env bash
# Builds the Linux app (docs/desktop.md) and installs it for the current user. It lies beside
# the app from a package and beside the desktop app of before 1.2.0: they share no folder, no file
# and no running process, and what belongs to this one is called puck-preview. The command "puck" is
# added where nobody has it yet.
#   release/linux-preview.sh               build and install what is checked out
#   release/linux-preview.sh --build       only build: harness/desktop/dist/thin/linux-unpacked
#   release/linux-preview.sh --install     install what --build made
#   release/linux-preview.sh --use <name>  go back to an installed version
#   release/linux-preview.sh --remove      take the program away; its settings stay
# Between two deliveries the build number stays the same, so the commit is added to it:
# 1.1.0+23.4276f7975, with .changed when files are not committed. PUCK_PREVIEW_MARK=<word> sets
# another word. Needs Node 22+, Python 3 and uv. Settings: ~/.config/puck-preview.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; HOME_DIR="${PUCK_PREVIEW_APP_DIR:-$HOME/.local/opt/puck-preview}"
APP="$ROOT/harness/desktop/dist/thin/linux-unpacked"
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/puck-preview.desktop"
ENTRY="$HOME/.local/share/applications/puck-preview.desktop"; ICON="$HOME/.local/share/icons/hicolor/512x512/apps/puck-preview.png"
SHORT="$HOME/.local/bin/puck"; PROGRAM="$HOME_DIR/current/puck-preview"
use() { ln -sfn "$1" "$HOME_DIR/current"; echo "Active: $1. It counts from the next start of Puck."; }

mark() {
  if [ -n "${PUCK_PREVIEW_MARK:-}" ]; then echo "$PUCK_PREVIEW_MARK"; return; fi
  git -C "$ROOT" rev-parse --short=9 HEAD 2>/dev/null || return 0
  [ -z "$(git -C "$ROOT" status --porcelain)" ] || echo changed
}

build() {
  python3 "$ROOT/scripts/version.py" --check >&2
  # taken before the build: this is the state that goes in
  MARK="$(mark | paste -sd.)"
  [[ "$MARK" =~ ^[0-9A-Za-z.-]*$ ]] || { echo "PUCK_PREVIEW_MARK: letters, digits, dots and hyphens only" >&2; exit 1; }
  # the helper for steps on this computer, from an environment with nothing else in it
  VENV="$(mktemp -d)"; UV_PYTHON_DOWNLOADS=automatic uv venv -q --python 3.12 "$VENV"
  (cd "$ROOT" && uv pip install -q --python "$VENV/bin/python" . pyinstaller && "$VENV/bin/python" scripts/desktop-app/build-helper.py)
  rm -rf "${VENV:?}"
  cd "$ROOT/harness/desktop"; npm ci; npm run dist:thin -- --dir
  python3 - "$APP/resources/version.json" "$MARK" <<'EOF'
import json, sys
path, mark = sys.argv[1:]
release = json.load(open(path))
if mark:
    release["mark"] = mark
json.dump(release, open(path, "w"), indent=2)
EOF
  echo "Built: $(name), $APP"
}

name() { python3 -c 'import json, sys; v = json.load(open(sys.argv[1])); print("{}+{}".format(v["version"], ".".join(str(v[k]) for k in ("build", "mark") if k in v)))' "$APP/resources/version.json"; }

# "puck" may be the former desktop app, or another program: only a free name is taken
short_name() {
  local other; other="$(command -v puck || true)"
  if [ "$(readlink "$SHORT" || true)" = "$PROGRAM" ]; then return; fi
  if [ -e "$SHORT" ] || [ -L "$SHORT" ] || [ -n "$other" ]; then
    echo "The command puck exists already (${other:-$SHORT}) and stays as it is. This app starts with puck-preview."
  else
    ln -s "$PROGRAM" "$SHORT"
  fi
}

install_app() {
  [ -x "$APP/puck-preview" ] || { echo "nothing built yet: release/linux-preview.sh --build" >&2; exit 1; }
  # the number of what was built, not of the tree as it is now
  NAME="$(name)"
  [ -e "$HOME_DIR/$NAME" ] && { echo "$HOME_DIR/$NAME exists already: this state is installed. To go back to it: release/linux-preview.sh --use $NAME" >&2; exit 1; }
  mkdir -p "$HOME_DIR" "$HOME/.local/bin" "$(dirname "$ENTRY")" "$(dirname "$ICON")"
  cp -a "$APP" "$HOME_DIR/$NAME"
  cp "$ROOT/harness/desktop/resources/icons/512x512.png" "$ICON"
  ln -sfn "$PROGRAM" "$HOME/.local/bin/puck-preview"
  short_name
  cat > "$ENTRY" <<EOF
[Desktop Entry]
Type=Application
Name=Puck
GenericName=AI assistant
GenericName[de]=KI-Assistent
Comment=The Puck on your own server, in a window of its own
Comment[de]=Der Puck auf deinem eigenen Server, in einem eigenen Fenster
Exec="$HOME_DIR/current/puck-preview"
Icon=puck-preview
Terminal=false
Categories=Utility;
StartupWMClass=puck-preview
EOF
  use "$NAME"
}

case "${1:-}" in
  "") build; install_app ;;
  --build) build ;;
  --install) install_app ;;
  --use) [ -d "$HOME_DIR/${2:?name missing}" ] || { echo "not installed: $2" >&2; exit 1; }; use "$2" ;;
  --remove) rm -rf "${HOME_DIR:?}"; rm -f "$ENTRY" "$ICON" "$AUTOSTART" "$HOME/.local/bin/puck-preview"; if [ "$(readlink "$SHORT" || true)" = "$PROGRAM" ]; then rm -f "$SHORT"; fi; echo "Removed. Settings stay in ${XDG_CONFIG_HOME:-$HOME/.config}/puck-preview." ;;
  *) sed -n '2,13s/^# \{0,1\}//p' "$0"; exit 1 ;;
esac
