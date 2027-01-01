#!/usr/bin/env bash
# What a server image is made of, as one number: the same source, the same number.
#
#   bash server/image-source.sh app|relay|voice
#
# release/images.sh writes it into every image it publishes, and install.sh takes a published image
# only when its number is that of the files here. So it is about the files as they lie on the disk,
# your own changes and new files included, not about what Git says. It reads what the Dockerfile
# copies, the Dockerfile, its .dockerignore and the service's build lines in docker-compose.yml.
set -euo pipefail
export LC_ALL=C
cd "$(dirname "${BASH_SOURCE[0]}")/.."
case "${1:-}" in
  app) parts=(Dockerfile .dockerignore pyproject.toml README.md LICENSE nanomuse tresor/puck_proof config/config.example.toml) ;;
  relay) parts=(cloud/Dockerfile cloud/.dockerignore cloud/pyproject.toml cloud/README.md cloud/nanomuse_cloud) ;;
  voice) parts=(voice/Dockerfile voice/.dockerignore voice/requirements.txt voice/puck_voice) ;;
  *) echo "app, relay or voice" >&2; exit 2 ;;
esac
# left out: what the .dockerignore files keep out of the images as well
files() { find "${parts[@]}" \( -name __pycache__ -o -name .pytest_cache -o -name .ruff_cache -o -name .mypy_cache -o -name '*.egg-info' -o -name node_modules -o -name '*.pyc' \) -prune -o "$@"; }
{
  files -type f -print0 | sort -z | xargs -0 sha256sum --
  files -type f -perm -u+x -printf 'x %p\n' | sort
  files -type l -printf 'l %p %l\n' | sort
  sed -n "/^  $1:/,/^    image:/p" server/docker-compose.yml | sed '/^    image:/d'
} | sha256sum | cut -c1-64
