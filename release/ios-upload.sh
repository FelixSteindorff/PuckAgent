#!/bin/bash
# Checks the exported app, uploads it to TestFlight and sets the test notes.
# Needs `asc` signed in (~/.asc/config.json) and release.env.
export PATH=/opt/homebrew/bin:$PATH
HERE=$(cd "$(dirname "$0")" && pwd); . "$HERE/release.env" || exit 1
: "${ASC_APP_ID:?}" "${ASC_GROUP:?}"
P=$(python3 "$HERE/../scripts/version.py" package); V=${P%+*}; B=${P#*+}
IPA=$(find "${RELEASE_DIR:-$HOME/puck-release}/ipa" -name '*.ipa' | head -1); [ -n "$IPA" ] || exit 1
K=$(python3 -c "import json,os;print(json.load(open(os.path.expanduser('~/.asc/config.json')))['key_id'])")
I=$(python3 -c "import json,os;print(json.load(open(os.path.expanduser('~/.asc/config.json')))['issuer_id'])")
xcrun altool --validate-app -f "$IPA" -t ios --api-key "$K" --api-issuer "$I" || { echo "END validation failed"; exit 1; }
asc publish testflight --app "$ASC_APP_ID" --ipa "$IPA" --build-number "$B" --group "$ASC_GROUP" --wait
for L in de-DE en-US; do
  A=(--app "$ASC_APP_ID" --build-number "$B" --version "$V" --platform IOS --locale "$L" --whats-new "@file:$HERE/TestFlight/WhatToTest.$L.txt")
  asc builds test-notes update "${A[@]}" >/dev/null 2>&1 || asc builds test-notes create "${A[@]}" >/dev/null
  echo "$L $?"
done
echo "END done"
