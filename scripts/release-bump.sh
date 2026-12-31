#!/usr/bin/env bash
# Puck's next build or version, in every file that carries one (scripts/version.py), and the
# relay's own version when its protocol changed.
#
#   scripts/release-bump.sh build                    # the next build, for a test delivery
#   scripts/release-bump.sh build --for server,ios   # a delivery that leaves out Linux
#   scripts/release-bump.sh version 1.2.0            # a new version, with the next build
#   scripts/release-bump.sh base 1.0.13              # after merging nanoMuse 1.0.13
#   scripts/release-bump.sh relay 0.35.0 0.36.0      # the relay, when it changed
#   scripts/release-bump.sh --check                  # do all files agree?
#
# release/README.md has the whole way from here to the devices.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
  -h|--help|"") sed -n '2,13p' scripts/release-bump.sh | sed 's/^# \{0,1\}//'; exit 0 ;;
  relay) ;;
  *) exec python3 scripts/version.py "$@" ;;
esac

old="${2:-}"; new="${3:-}"
for v in "$old" "$new"; do
  [[ "$v" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "not a version: $v (x.y.z)" >&2; exit 2; }
done
python3 - "$old" "$new" <<'EOF'
import re, sys

old, new = sys.argv[1:]
files = {"cloud/nanomuse_cloud/__init__.py": "__version__", "cloud/pyproject.toml": "version"}
texts = {}
for name, key in files.items():  # both must match before either is written
    texts[name], n = re.subn(rf'(?m)^{key} = "{re.escape(old)}"$', f'{key} = "{new}"', open(name, encoding="utf-8").read())
    if n != 1:
        sys.exit(f"{name}: {n} lines say {old}, expected 1; nothing written")
for name, text in texts.items():
    open(name, "w", encoding="utf-8").write(text)
print(f"relay {old} -> {new}")
EOF
