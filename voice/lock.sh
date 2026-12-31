#!/bin/sh
# Writes requirements.txt from pyproject.toml. Left out is what Pipecat asks for and nothing here
# uses: numbers as words (docopt has no wheel).
set -eu
cd "$(dirname "$0")"
uv pip compile -q --universal --python-version 3.12 --generate-hashes \
  --default-index https://pypi.org/simple --no-emit-package docopt --no-emit-package num2words \
  --custom-compile-command voice/lock.sh pyproject.toml -o requirements.txt
