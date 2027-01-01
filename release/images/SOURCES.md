# Licences and source code of this image

Puck is licensed under the GNU General Public License, version 3 or later: `LICENSE`, `NOTICE` and `THIRD_PARTY_NOTICES.md` in this folder. The image also holds other people's programs, each under its own licence. `packages.txt` lists every one with its exact version.

## Where the source is

- **Puck:** https://github.com/FelixSteindorff/PuckAgent, at the commit in the image's label `org.opencontainers.image.revision`. The `Dockerfile` of the service and `release/images/Dockerfile` there are the build instructions.
- **Debian packages:** unchanged from Debian's section *main*. `packages.txt` names source package and version; the source is at `https://snapshot.debian.org/package/<source package>/<version>/`. The licences are in `/usr/share/doc/<package>/copyright`.
- **Python:** built by the Docker official image `python:3.12-slim` from https://www.python.org/downloads/source/; recipe at https://github.com/docker-library/python.
- **Python packages:** unchanged from https://pypi.org/project/<name>/<version>/, where the source archive or the link to the source is. Their licences are in the `*.dist-info` folders under `/usr/local/lib/python3.12/site-packages`.
- **Node.js and npm** (only the app): unchanged from the Docker official image `node:24-slim`. Source: https://nodejs.org/dist/ and https://github.com/npm/cli. Licences: `/usr/share/doc/nodejs/copyright` and `/usr/local/lib/node_modules/npm/LICENSE`.
- **FFmpeg, x264 and x265** (only the voice service): they come inside the Python package `av`. x264 and x265 are GPL-2.0-or-later, so the whole is passed on under the GPL, version 3. Sources, their exact versions and the build scripts: https://github.com/PyAV-Org/pyav-ffmpeg, where `scripts/pkg.py` names every archive, and https://github.com/PyAV-Org/PyAV.
- **Silero VAD** (MIT, https://github.com/snakers4/silero-vad) and **Smart Turn v3** (BSD-2-Clause, https://github.com/pipecat-ai/smart-turn), the two models of the voice service, come inside the Python package `pipecat-ai`.

If one of these places does not have the source any more, open an issue at https://github.com/FelixSteindorff/PuckAgent/issues.

## What is not in it

- **The browser.** Playwright uses Google's *Chrome for Testing*, which Google does not allow others to pass on. `server/install.sh` fetches it on your machine.
- **Bitwarden's command line program.** The password vault has no published image; it is built on your machine.
- Settings, keys and data. They are on your machine only.
