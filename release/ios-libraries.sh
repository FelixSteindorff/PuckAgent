#!/bin/sh
# Builds what the iPhone app links against. Once per clone, and again when android/deps changes.
export PATH=/opt/homebrew/opt/llvm/bin:/opt/homebrew/bin:$PATH
export PKG_CONFIG_PATH=/opt/homebrew/opt/libarchive/lib/pkgconfig
cd "$(dirname "$0")/../android" || exit 1
for s in build_lame build_ffmpeg build_ish prepare_alpine_rootfs build_rclone_ios; do
  L="${TMPDIR:-/tmp}/puck-$s.log"; echo "$s $(date +%T)"
  "./deps/$s.sh" > "$L" 2>&1 || { echo "failed: $s"; tail -15 "$L"; exit 1; }
done
