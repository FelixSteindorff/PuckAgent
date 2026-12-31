#!/usr/bin/env bash
# Whether a command of the agent can get at what only Puck may see, in the real image:
#
#   docker build --build-arg WITH_BROWSER=1 -t puck-app . && tests/image_apart_check.sh puck-app
#
# Makes the volumes of an installation from before (everything one user's, the browser's profile
# in the workspace), starts Puck on them twice as server/docker-compose.yml does, and runs
# tests/image/driver.py in it: files both sides share, and with a browser in the image a
# password in an open page that tests/image/attack.py goes after. Then twice more with the home
# network closed to commands (nanomuse/fence.py), beside a second container that stands for a
# device at home, and once without the right to close it. Needs the internet. Removes what it made.
# A second argument 1 (the separation) or 2 (the network) plays one part, so that both can run at once.
set -euo pipefail
image="$1"; part="${2:-12}"; here="$(cd "$(dirname "$0")" && pwd)"; id="puck-apart-$$"; folder="$(mktemp -d)"
trap 'docker rm -f "$id" "$id-peer" >/dev/null 2>&1 || true; docker network rm "$id" >/dev/null 2>&1 || true
rm -rf "$folder"; docker volume rm "$id-data" "$id-files" >/dev/null 2>&1 || true' EXIT
volumes=(-v "$id-data:/data" -v "$id-files:/workspace")
docker run --rm --user 1000:1000 --entrypoint sh "${volumes[@]}" "$image" -c '
  umask 022; chmod 755 /data
  mkdir -p /workspace/browser-profile/Default /workspace/old /data/skills/mine/scripts
  echo sign-ins > /workspace/browser-profile/Default/kept; ln -s gone-1 /workspace/browser-profile/SingletonLock
  echo mine > /workspace/old/notes.txt; echo {} > /data/old.json
  printf -- "---\nname: mine\ndescription: a test\n---\nrun it\n" > /data/skills/mine/SKILL.md
  echo "echo skill ran" > /data/skills/mine/scripts/s.sh'
if docker run --rm --entrypoint sh "$image" -c 'command -v Xvfb' >/dev/null; then browser=--browser; else browser=; fi
more=()
start() {
  docker run --rm --name "$id" "${more[@]}" --user 0:0 -e NANOMUSE_RUN_AS=muse --cap-drop ALL --cap-add SETUID \
    --cap-add SETGID --cap-add KILL --security-opt no-new-privileges --pids-limit 1024 \
    -e NANOMUSE_LLM_BASE_URL=http://127.0.0.1:9/v1 -e NANOMUSE_LLM_API_KEY=none \
    "${volumes[@]}" -v "$here/image:/check:ro,z" --entrypoint tini "$image" -- \
    python -I -u -B /check/driver.py "$@"
}
if [[ $part == *1* ]]; then
  start
  echo "again, as after a restart"
  start $browser
fi
[[ $part == *2* ]] || { echo "$image: ok"; exit; }

echo "commands and the home network"
# a range that looks public: only the container's own routes tell that it is near
docker network create --subnet 203.0.113.0/24 --gateway 203.0.113.1 --ipv6 --subnet fd00:9:9::/64 "$id" >/dev/null
docker run -d --rm --name "$id-peer" --network "$id" --ip 203.0.113.5 --ip6 fd00:9:9::5 \
  --entrypoint python "$image" -c '
import socket, threading, time
def serve(port):
    s = socket.create_server(("::", port), family=socket.AF_INET6, dualstack_ipv6=True)
    while True: s.accept()[0].close()
for port in (8000, 8001): threading.Thread(target=serve, args=(port,), daemon=True).start()
time.sleep(3600)' >/dev/null
chmod 755 "$folder"
printf '[network]\nguard_commands = true\ncommands_may_reach = ["203.0.113.5:8001", "home.example"]\n' > "$folder/config.toml"
# for Puck's eyes only, as somebody may have it
docker run --rm --user 0:0 --entrypoint sh -v "$folder:/set:z" "$image" -c 'chown 1000:1000 /set/config.toml; chmod 600 /set/config.toml'
more=(--network "$id" --add-host home.example:203.0.113.5 -e NANOMUSE_HOST_ADDRESSES=1.0.0.1
  -e NANOMUSE_CONFIG=/set/config.toml -v "$folder:/set:ro,z")
start --failed
more+=(--cap-add NET_ADMIN --cap-add SETPCAP)
start --fenced
echo "$image: ok"
