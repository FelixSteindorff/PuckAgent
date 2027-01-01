#!/usr/bin/env bash
# The ready server images: builds them, looks inside, and brings them to a registry.
# .github/workflows/release.yml runs these steps; release/README.md says when.
#
#   release/images.sh build            builds app, relay and voice for this processor
#   release/images.sh check            licences are in them, what may not be passed on is not
#   release/images.sh save FILE        puts them into one file; `load FILE` takes them out again
#   release/images.sh upload ARCH…     to the registry as draft-<version>_<build>, for these processors
#   release/images.sh publish          gives the draft its name <version>_<build>; never twice
#   release/images.sh public           whether everybody can download them, without signing in
#
# PUCK_IMAGES is the registry and folder, ghcr.io/felixsteindorff/puckagent unless set.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
say() { printf '%s\n' "$*"; }
die() { printf 'images: %s\n' "$*" >&2; exit 1; }
SERVICES=(app relay voice)
REGISTRY="${PUCK_IMAGES:-ghcr.io/felixsteindorff/puckagent}"
TAG="$(python3 scripts/version.py tag)"
name() { echo "puck-ready-$1:$TAG-$2"; } # service, processor
arch() { docker version --format '{{.Server.Arch}}'; }
digest() { docker buildx imagetools inspect --format '{{.Manifest.Digest}}' "$1" 2>/dev/null; }
# the end of the registry's answer, when it is not simply that there is no such image
exists() {
  local said
  said="$(docker buildx imagetools inspect "$1" 2>&1)" && return 0
  grep -qiE 'not found|manifest unknown|name unknown' <<<"$said" && return 1
  die "no clear answer from the registry about $1: $(tail -n 1 <<<"$said")"
}

build() {
  # only what is in the commit: everybody can look at the source of what we publish
  local changed; changed="$(git status --porcelain -- Dockerfile .dockerignore pyproject.toml README.md LICENSE NOTICE THIRD_PARTY_NOTICES.md nanomuse tresor/puck_proof config cloud voice server/docker-compose.yml release/images)"
  [ -z "$changed" ] || die "these files are not as in the commit: $changed"
  local work cpu s; cpu="$(arch)"; work="$(mktemp -d)"; trap 'rm -rf "$work"' RETURN
  cp LICENSE NOTICE THIRD_PARTY_NOTICES.md release/images/SOURCES.md "$work/"
  say "building for $cpu"
  local pids=()
  docker build --provenance=false --target puck --build-arg WITH_BROWSER=1 -t "puck-plain-app:$TAG" . & pids+=($!)
  docker build --provenance=false -t "puck-plain-relay:$TAG" cloud & pids+=($!)
  docker build --provenance=false -t "puck-plain-voice:$TAG" voice & pids+=($!)
  for s in "${pids[@]}"; do wait "$s" || die "an image could not be built"; done
  for s in "${SERVICES[@]}"; do
    docker run --rm -i --network none --user 0:0 --entrypoint python "puck-plain-$s:$TAG" - list < release/images/inside.py > "$work/packages.txt"
    docker build --provenance=false -f release/images/Dockerfile -t "$(name "$s" "$cpu")" \
      --build-arg BASE="puck-plain-$s:$TAG" --build-arg SERVICE="$s" --build-arg VERSION="$TAG" \
      --build-arg REVISION="$(git rev-parse HEAD)" --build-arg SOURCE="$(bash server/image-source.sh "$s")" "$work"
  done
}

check() {
  local s image bad=0 said
  for s in "${SERVICES[@]}"; do
    image="$(name "$s" "$(arch)")"
    docker run --rm -i --network none --user 0:0 --entrypoint python "$image" - check < release/images/inside.py || bad=1
    [ "$(docker image inspect -f '{{index .Config.Labels "puck.source"}}' "$image")" = "$(bash server/image-source.sh "$s")" ] || { say "$s: the number of the source is wrong"; bad=1; }
    # GPG_KEY is the public key the Docker image of Python was checked with
    said="$(docker image inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$image" | grep -iE '^[^=]*(key|token|secret|password)[^=]*=' | grep -v '^GPG_KEY=' || true)"
    [ -z "$said" ] || { say "$s: looks like a secret: ${said%%=*}"; bad=1; }
    case "$(docker image inspect -f '{{.Config.User}}' "$image")" in ''|root|0|0:*) say "$s: runs as root"; bad=1 ;; esac
    say "$s: $(docker image inspect -f '{{.Size}}' "$image" | awk '{printf "%d MB", $1/1000000}'), looked through"
  done
  docker run --rm --network none "$(name app "$(arch)")" version || bad=1
  [ "$bad" = 0 ] || die "not fit to be published"
}

upload() {
  local s a parts
  [ $# -gt 0 ] || die "for which processors? amd64, arm64"
  for s in "${SERVICES[@]}"; do
    exists "$REGISTRY/$s:$TAG" && die "$REGISTRY/$s:$TAG is published already; nothing was changed"
  done
  for s in "${SERVICES[@]}"; do
    parts=()
    for a in "$@"; do
      docker tag "$(name "$s" "$a")" "$REGISTRY/$s:draft-$TAG-$a"
      docker push -q "$REGISTRY/$s:draft-$TAG-$a"
      parts+=("$REGISTRY/$s:draft-$TAG-$a")
    done
    docker buildx imagetools create -t "$REGISTRY/$s:draft-$TAG" "${parts[@]}"
  done
}

publish() {
  local s draft now
  # first look at all of them, then change something
  for s in "${SERVICES[@]}"; do
    draft="$(digest "$REGISTRY/$s:draft-$TAG")" || die "there is no draft of $s $TAG"
    if exists "$REGISTRY/$s:$TAG"; then
      now="$(digest "$REGISTRY/$s:$TAG")"
      [ "$now" = "$draft" ] || die "$s $TAG is published already, and not from this draft"
    fi
  done
  for s in "${SERVICES[@]}"; do
    docker buildx imagetools create -t "$REGISTRY/$s:$TAG" "$REGISTRY/$s:draft-$TAG"
    say "$REGISTRY/$s:$TAG"
  done
}

public() {
  local s bad=0 nobody; nobody="$(mktemp -d)"
  for s in "${SERVICES[@]}"; do # an empty folder for the settings: nobody is signed in
    DOCKER_CONFIG="$nobody" docker buildx imagetools inspect "$REGISTRY/$s:$TAG" >/dev/null 2>&1 || { say "$REGISTRY/$s:$TAG cannot be downloaded without signing in"; bad=1; }
  done
  rm -rf "$nobody"
  [ "$bad" = 0 ] || die "make the packages public once, see release/README.md; until then install.sh builds by itself"
}

case "${1:-}" in
  build) build ;;
  check) check ;;
  save) images=(); for s in "${SERVICES[@]}"; do images+=("$(name "$s" "$(arch)")"); done; docker save "${images[@]}" | gzip -1 > "${2:?the file}" ;;
  load) gunzip -c "${2:?the file}" | docker load ;;
  upload) shift; upload "$@" ;;
  publish) publish ;;
  public) public ;;
  *) sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'; [ "${1:-}" = --help ] || exit 2 ;;
esac
