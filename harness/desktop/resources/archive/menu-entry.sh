#!/usr/bin/env bash
# A menu entry for Puck unpacked from the archive, for your user only.
# ./menu-entry.sh adds it, ./menu-entry.sh --remove takes it away.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd -P)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
ENTRY="$DATA/applications/puck-app.desktop"
ICON="$DATA/icons/hicolor/512x512/apps/puck-app.png"

case "${1:-}" in
  "")
    if grep -qsF "$HERE/puck-app" /usr/share/applications/puck-app.desktop; then
      echo "This Puck was installed as a package and has a menu entry already."; exit 0
    fi
    # the characters an Exec line reads as something else
    case "$HERE" in *[\"\`\$\\%]*) echo "Move this folder to a place without \" \` \$ \\ or % in its path first." >&2; exit 1 ;; esac
    mkdir -p "$(dirname "$ENTRY")" "$(dirname "$ICON")"
    cp "$HERE/app-icon.png" "$ICON"
    cat > "$ENTRY" <<EOF
[Desktop Entry]
Type=Application
Name=Puck
GenericName=AI assistant
GenericName[de]=KI-Assistent
Comment=The Puck on your own server, in a window of its own
Comment[de]=Der Puck auf deinem eigenen Server, in einem eigenen Fenster
Exec="$HERE/puck-app"
Icon=puck-app
Terminal=false
Categories=Utility;
StartupWMClass=puck-app
EOF
    echo "Puck is in the menu now. The entry starts $HERE/puck-app." ;;
  --remove) rm -f "$ENTRY" "$ICON"; echo "The menu entry is gone. Puck itself and its settings stay." ;;
  *) sed -n '2,3s/^# //p' "$0"; exit 1 ;;
esac
