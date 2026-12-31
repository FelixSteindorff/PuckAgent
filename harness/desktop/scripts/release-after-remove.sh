#!/bin/bash
# The .rpm of a release after it was removed. An update runs this too, after the new version
# has set itself up, with the number of versions left: electron-builder's own script does not look
# at it and takes the command puck-app away with every update.
[ "${1:-0}" = 0 ] || exit 0
if type update-alternatives >/dev/null 2>&1; then
  update-alternatives --remove '${executable}' '/opt/${sanitizedProductName}/${executable}'
else
  rm -f '/usr/bin/${executable}'
fi
exit 0
