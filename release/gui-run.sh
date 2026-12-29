#!/bin/sh
# Runs a command in the logged-in macOS desktop session (gui/<uid> domain).
# Over ssh the login keychain is locked for codesign (errSecInternalComponent);
# a transient LaunchAgent runs where it is unlocked. Prints the output and
# exits with the command's status.
#   release/gui-run.sh "$PWD/release/ios-archive.sh 2"
set -eu
[ "$#" -eq 1 ] || { echo "usage: $0 '<command>'" >&2; exit 2; }
LABEL="puck.gui-run.$$"
DIR=$(mktemp -d /tmp/puck-gui.XXXXXX)
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
printf '%s\n' "$1" > "$DIR/command.sh"
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$LABEL</string>
<key>ProgramArguments</key><array>
<string>/bin/zsh</string><string>-c</string>
<string>/bin/zsh -l "$DIR/command.sh" &gt; "$DIR/log" 2&gt;&amp;1; echo \$? &gt; "$DIR/status"</string>
</array>
<key>RunAtLoad</key><true/>
</dict></plist>
PLIST
cleanup() { launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true; rm -f "$PLIST"; }
trap cleanup EXIT
launchctl bootstrap "gui/$(id -u)" "$PLIST"
touch "$DIR/log"
tail -f "$DIR/log" & TAIL=$!
while [ ! -f "$DIR/status" ]; do sleep 2; done
sleep 1; kill "$TAIL" 2>/dev/null || true
STATUS=$(cat "$DIR/status")
rm -rf "$DIR"
exit "$STATUS"
