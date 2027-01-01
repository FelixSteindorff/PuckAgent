#!/bin/sh
# Builds what the iPhone app links against. Once per clone, and again when android/deps changes.
export PATH=/opt/homebrew/bin:$PATH
L="${TMPDIR:-/tmp}/puck-build_rclone_ios.log"
"$(dirname "$0")/../android/deps/build_rclone_ios.sh" > "$L" 2>&1 || { echo "failed: build_rclone_ios"; tail -15 "$L"; exit 1; }
