#!/bin/sh
# Archives the iPhone app and exports it for App Store Connect. No upload.
# Version and build are the ones in nanomuse/version.json (scripts/version.py).
# The app id and the team come from android/src/ios/Configs/Local.xcconfig.
export PATH=/opt/homebrew/bin:$PATH
HERE=$(cd "$(dirname "$0")" && pwd)
[ -f "$HERE/release.env" ] && . "$HERE/release.env"
OUT=${RELEASE_DIR:-$HOME/puck-release}
python3 "$HERE/../scripts/version.py" --check && python3 "$HERE/../scripts/version.py" for ios || exit 1
cd "$HERE/../android/src/ios" || exit 1
TEAM=$(sed -n 's/^DEVELOPMENT_TEAM *= *//p' Configs/Local.xcconfig 2>/dev/null)
[ -n "$TEAM" ] || { echo "Set APP_BUNDLE_ID and DEVELOPMENT_TEAM in Configs/Local.xcconfig first"; exit 1; }
mkdir -p "$OUT"; rm -rf "$OUT/Puck.xcarchive" "$OUT/ipa"
xcodebuild -project Minis.xcodeproj -scheme Minis -configuration Release -destination generic/platform=iOS -derivedDataPath "${DERIVED_DATA:-$OUT/derived}" \
  -archivePath "$OUT/Puck.xcarchive" -skipPackagePluginValidation -skipMacroValidation -allowProvisioningUpdates \
  archive -quiet > "$OUT/archive.log" 2>&1
S=$?; echo "ARCHIVE $S $(date +%T)" >> "$OUT/archive.log"; [ $S = 0 ] || exit $S
cat > "$OUT/ExportOptions.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>method</key><string>app-store-connect</string><key>teamID</key><string>$TEAM</string><key>uploadSymbols</key><true/><key>signingStyle</key><string>automatic</string></dict></plist>
P
xcodebuild -exportArchive -archivePath "$OUT/Puck.xcarchive" -exportOptionsPlist "$OUT/ExportOptions.plist" -exportPath "$OUT/ipa" -allowProvisioningUpdates > "$OUT/export.log" 2>&1
S=$?; echo "EXPORT $S $(date +%T)" >> "$OUT/export.log"; exit $S
